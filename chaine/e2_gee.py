# Étape 2 : végétation, arbres et température de surface d'été sur la grille de 200 m (Earth Engine)

import os
import sys
import time
from pathlib import Path

import ee
import numpy as np
import pyogrio
import rasterio
import requests
from rasterio.merge import merge

sys.path.insert(0, str(Path(__file__).parent))
import config as C

# classes WorldCover comptées comme végétation : arbres, arbustes, herbe, zones humides, mangroves, mousses (cultures exclues, on mesure un cadre de vie)
VEGETATION = [10, 20, 30, 90, 95, 100]
# couvert arboré seul, pour l'ombrage
ARBRES = 10
EAU = 80
# grille de l'Insee : carreaux de 200 m alignés sur l'origine (EPSG:3035 en métropole, projection locale outre-mer)
GRILLE = [200, 0, 0, 0, -200, 0]


def emprise_grille():
    iris = pyogrio.read_dataframe(C.iris_gpkg(), where=f"code_insee LIKE '{C.DEP}%'", columns=["code_iris"]).to_crs(C.GRILLE)
    o, s, e, n = iris.total_bounds
    o, s = np.floor([o / 200, s / 200]) * 200 - 400
    e, n = np.ceil([e / 200, n / 200]) * 200 + 400
    return [float(o), float(s), float(e), float(n)]


def tuiles(bornes, pas=40000):
    # Earth Engine refuse les calculs trop grands : on découpe en carrés de 40 ou 20 km, multiples de 200 m
    o, s, e, n = bornes
    for x in np.arange(o, e, pas):
        for y in np.arange(s, n, pas):
            yield [float(x), float(y), float(min(x + pas, e)), float(min(y + pas, n))]


def temperature(img):
    # bits 1, 3 et 4 de QA_PIXEL : nuage dilaté, nuage, ombre de nuage
    ok = img.select("QA_PIXEL").bitwiseAnd(0b11010).eq(0)
    return img.select("ST_B10").multiply(0.00341802).add(149.0 - 273.15).updateMask(ok)


def landsat(zone, annees, nuages, niveaux):
    # Landsat 8 et 9 de niveau 2, mois d'été du département
    ls = ee.ImageCollection([])
    for capteur in ("LC08", "LC09"):
        for n in niveaux:
            ls = ls.merge(ee.ImageCollection(f"LANDSAT/{capteur}/C02/{n}_L2"))
    return ls.filterBounds(zone).filter(ee.Filter.calendarRange(*annees, "year")).filter(ee.Filter.calendarRange(*C.MOIS_ETE, "month")).filter(ee.Filter.lt("CLOUD_COVER", nuages))


def temperature_modis(img):
    # température de surface de jour à 1 km (MODIS Terra, passage vers 10 h 30 comme Landsat), absente sous les nuages
    return img.select("LST_Day_1km").multiply(0.02).subtract(273.15)


def tuile(img, region, i):
    # trois essais espacés de 2 min : les refus d'Earth Engine (quota, délai dépassé) sont souvent passagers, chaque échec est affiché
    for essai in range(3):
        if essai:
            print(f"  tuile {i + 1} : nouvel essai dans 2 min")
            time.sleep(120)
        try:
            url = img.getDownloadURL({"region": region, "crs": f"EPSG:{C.GRILLE}", "crs_transform": GRILLE, "format": "GEO_TIFF"})
            r = requests.get(url, timeout=600)
        except (ee.EEException, requests.RequestException) as err:
            print(f"  tuile {i + 1} : échec ({str(err)[:300]})")
            continue
        if r.status_code == 200:
            return r.content
        # en cas de refus, Earth Engine explique la raison dans le corps de la réponse
        print(f"  tuile {i + 1} : Earth Engine refuse le téléchargement ({r.status_code}) : {r.text[:300]}")
    raise RuntimeError(f"tuile {i + 1} du département {C.DEP} refusée trois fois par Earth Engine")


def main():
    sortie = C.INTER / f"gee_200m_{C.DEP}.tif"
    # raster déjà calculé (relance après une erreur aux étapes suivantes) : pas de nouveau calcul
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return
    # strip : sous Windows, "set EE_PROJECT=nom && ..." garde l'espace avant les &&
    ee.Initialize(project=os.environ["EE_PROJECT"].strip())
    bornes = emprise_grille()
    zone = ee.Geometry.Rectangle(bornes, f"EPSG:{C.GRILLE}", False)

    wc = ee.ImageCollection("ESA/WorldCover/v200").first()
    terre = wc.neq(EAU)
    veg = wc.remap(VEGETATION, [1] * len(VEGETATION), 0).multiply(100).updateMask(terre).rename("part_vert")
    arbres = wc.eq(ARBRES).multiply(100).updateMask(terre).rename("part_arbres")

    ls = landsat(zone, (2020, 2025), 60, ["T1"])
    # replis pour les pixels sans valeur : Landsat élargi (2016-2025, niveau T2, plus de nuages), puis MODIS à 1 km
    ls_large = landsat(zone, (2016, 2025), 80, ["T1", "T2"])
    modis = ee.ImageCollection("MODIS/061/MOD11A2").filterBounds(zone).filter(ee.Filter.calendarRange(2020, 2025, "year")).filter(ee.Filter.calendarRange(*C.MOIS_ETE, "month"))
    print(f"  Landsat : {ls.size().getInfo()} scènes d'été 2020-2025 (mois {C.MOIS_ETE[0]} à {C.MOIS_ETE[1]}), {ls_large.size().getInfo()} pour le repli 2016-2025")
    lst1 = ls.map(temperature).median().rename("lst")
    lst2 = ls_large.map(temperature).median().rename("lst")
    lst3 = modis.map(temperature_modis).median().rename("lst")
    lst = lst1.unmask(lst2).unmask(lst3)
    # source de la température : 1 Landsat 2020-2025, 2 Landsat élargi, 3 MODIS
    source = ee.Image(3).where(lst2.mask(), 2).where(lst1.mask(), 1).updateMask(lst.mask())
    lst = lst.setDefaultProjection(crs=f"EPSG:{C.GRILLE}", scale=30).updateMask(terre).rename("lst_ete")
    source = source.setDefaultProjection(crs=f"EPSG:{C.GRILLE}", scale=30).updateMask(terre).rename("lst_source")

    # moyennes sur chaque carreau de 200 m, eau exclue
    vert200 = veg.reduceResolution(ee.Reducer.mean(), maxPixels=1024).reproject(crs=f"EPSG:{C.GRILLE}", crsTransform=GRILLE)
    lst200 = lst.reduceResolution(ee.Reducer.mean(), maxPixels=1024).reproject(crs=f"EPSG:{C.GRILLE}", crsTransform=GRILLE)
    arbres200 = arbres.reduceResolution(ee.Reducer.mean(), maxPixels=1024).reproject(crs=f"EPSG:{C.GRILLE}", crsTransform=GRILLE)
    # pour la source, la moins bonne du carreau
    source200 = source.reduceResolution(ee.Reducer.max(), maxPixels=1024).reproject(crs=f"EPSG:{C.GRILLE}", crsTransform=GRILLE)
    img = vert200.addBands(lst200).addBands(arbres200).addBands(source200).toFloat()

    morceaux = []
    for i, t in enumerate(tuiles(bornes, C.TUILE_GEE)):
        f = C.INTER / "tuiles" / f"gee_200m_{C.DEP}_tuile{i}.tif"
        f.parent.mkdir(exist_ok=True)
        morceaux.append(f)
        # tuile gardée d'un essai précédent interrompu
        if f.exists():
            print(f"  tuile {i + 1} déjà là")
            continue
        region = ee.Geometry.Rectangle(t, f"EPSG:{C.GRILLE}", False)
        f.write_bytes(tuile(img, region, i))
        print(f"  tuile {i + 1} téléchargée")
    ouverts = [rasterio.open(f) for f in morceaux]
    mosaique, transform = merge(ouverts)
    profil = ouverts[0].profile | {"width": mosaique.shape[2], "height": mosaique.shape[1], "transform": transform}
    for o in ouverts:
        o.close()
    with rasterio.open(sortie, "w", **profil) as d:
        d.write(mosaique)
        # repère de version : les rasters des premières versions comptaient les cultures dans la végétation
        d.update_tags(vegetation="sans cultures", temperature="avec replis")
    src = mosaique[3][np.isfinite(mosaique[1])]
    print(f"  température : {(src == 1).mean() * 100:.1f} % des carreaux en Landsat 2020-2025, {(src == 2).mean() * 100:.1f} % en Landsat élargi, {(src == 3).mean() * 100:.1f} % en MODIS")
    print(f"Étape 2 terminée : {sortie} ({sortie.stat().st_size / 1e6:.1f} Mo)")


if __name__ == "__main__":
    main()
