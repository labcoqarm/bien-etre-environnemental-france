# Étape 1 : téléchargement des données du département ; un fichier déjà présent n'est pas retéléchargé

import io
import json
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pandas as pd
import py7zr

sys.path.insert(0, str(Path(__file__).parent))
import config as C


def lire(url, data=None):
    req = urllib.request.Request(url, data=data, headers=C.ENTETES)
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()


def telecharger(url, sortie):
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return sortie
    tmp = sortie.with_suffix(sortie.suffix + ".part")
    # une connexion coupée par le serveur peut finir sans erreur : la taille reçue est comparée à celle annoncée, trois essais
    for essai in range(3):
        if essai:
            print(f"  {sortie.name} incomplet ({recu / 1e6:.0f} Mo sur {attendu / 1e6:.0f}), nouvel essai dans 1 min")
            time.sleep(60)
        t0 = time.time()
        req = urllib.request.Request(url, headers=C.ENTETES)
        with urllib.request.urlopen(req, timeout=600) as r, open(tmp, "wb") as f:
            attendu = int(r.headers.get("Content-Length") or 0)
            shutil.copyfileobj(r, f, 1 << 20)
        recu = tmp.stat().st_size
        if not attendu or recu == attendu:
            break
    else:
        raise RuntimeError(f"{sortie.name} incomplet après trois essais : {recu / 1e6:.0f} Mo reçus sur {attendu / 1e6:.0f} Mo")
    tmp.replace(sortie)
    print(f"  {sortie.name} : {sortie.stat().st_size / 1e6:.0f} Mo en {time.time() - t0:.0f} s")
    return sortie


def balise(e, nom):
    # les flux Atom de la Géoplateforme mélangent plusieurs espaces de noms : on compare la fin du nom
    return [x for x in e.iter() if x.tag.split("}")[-1] == nom]


def derniere_edition(produit, filtres, motif=""):
    url = f"{C.GPF}/{produit}?" + urllib.parse.urlencode(filtres)
    editions = []
    while url:
        racine = ET.fromstring(lire(url))
        for e in balise(racine, "entry"):
            titre = balise(e, "title")[0].text
            date = balise(e, "editionDate")[0].text
            if motif in titre:
                editions.append((date, titre))
        suivant = [l.get("href") for l in balise(racine, "link") if l.get("rel") == "next"]
        url = suivant[0] if suivant else None
    if not editions:
        raise RuntimeError(f"aucune édition {produit} pour {filtres}")
    date, titre = max(editions)
    racine = ET.fromstring(lire(f"{C.GPF}/{produit}/{titre}"))
    liens = [l.get("href") for l in balise(racine, "link") if l.get("href", "").endswith(".7z")]
    print(f"  {produit} : édition {date}")
    return titre, liens[0]


def extraire_gpkg(archive, dossier):
    if dossier.exists() and list(dossier.rglob("*.gpkg")):
        return next(dossier.rglob("*.gpkg"))
    with py7zr.SevenZipFile(archive) as z:
        z.extractall(dossier)
    return next(dossier.rglob("*.gpkg"))


def parcs_osm(bbox, sortie):
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return
    sud, ouest, nord, est = bbox
    q = f"""[out:json][timeout:600];
(
  way["leisure"~"^(park|garden)$"]({sud},{ouest},{nord},{est});
  relation["leisure"~"^(park|garden)$"]({sud},{ouest},{nord},{est});
);
out geom;"""
    data = urllib.parse.urlencode({"data": q}).encode()
    # trois tours des serveurs, avec 5 min de pause : les refus Overpass (429, 504) sont souvent passagers
    essais = [(t, s) for t in range(3) for s in C.OVERPASS]
    for t, serveur in essais:
        if t > 0 and serveur == C.OVERPASS[0]:
            print(f"  tour {t + 1} des serveurs Overpass dans 5 min")
            time.sleep(300)
        # repli de source : chaque échec est affiché, arrêt si aucun serveur ne répond
        try:
            brut = lire(serveur, data)
            reponse = json.loads(brut)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            print(f"  Overpass {serveur} indisponible ({str(err)[:120]}), serveur suivant")
            continue
        # une requête coupée par le serveur renvoie un résultat incomplet signalé dans "remark"
        if "error" in reponse.get("remark", ""):
            print(f"  Overpass {serveur} : réponse incomplète ({reponse['remark'][:120]}), serveur suivant")
            continue
        sortie.write_bytes(brut)
        break
    else:
        raise RuntimeError("aucun serveur Overpass n'a répondu après trois tours, relancer plus tard")
    n = len(json.loads(sortie.read_text(encoding="utf-8"))["elements"])
    print(f"  parcs et jardins OSM : {n} objets")


def ressources(jeu):
    return json.loads(lire(f"{C.DATAGOUV}/{jeu}/"))["resources"]


def terre_mer(bornes, sortie):
    # trait de côte de la BD TOPO (WFS de la Géoplateforme), vide sans littoral
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return
    o, s, e, n = bornes
    tout, debut = [], 0
    while True:
        q = {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:limite_terre_mer", "OUTPUTFORMAT": "application/json", "SRSNAME": C.CRS, "BBOX": f"{o},{s},{e},{n},urn:ogc:def:crs:EPSG::{C.CRS[5:]}", "COUNT": 5000, "STARTINDEX": debut}
        page = json.loads(lire(f"{C.WFS}?" + urllib.parse.urlencode(q)))["features"]
        tout += page
        if len(page) < 5000:
            break
        debut += 5000
    sortie.write_text(json.dumps({"type": "FeatureCollection", "features": tout}), encoding="utf-8")
    print(f"  trait de côte : {len(tout)} tronçons")


def bruit_cerema():
    # une archive par département, sans les communes de la Métropole du Grand Paris (lues par bruit_mgp)
    code = C.DEP.zfill(3)
    r = [x for x in ressources(C.CBS_CEREMA) if x["title"] == f"CBS2022 Département {code}.zip"]
    if not r:
        print(f"  pas de carte de bruit du Cerema pour le département {code}")
        return
    z = telecharger(r[0]["url"], C.BRUT / f"cbs_cerema_{C.DEP}.zip")
    with zipfile.ZipFile(z) as f:
        f.extractall(C.BRUT / f"cbs_cerema_{C.DEP}")


def bruit_mgp():
    # communes de la Métropole du Grand Paris (Paris, petite couronne, quelques communes de l'Essonne et du Val-d'Oise)
    if C.DEP not in C.BRUIT_MGP:
        return
    z = telecharger(C.ATOM_MGP.format(C.BRUIT_MGP[C.DEP]), C.BRUT / f"cbs_mgp_{C.DEP}.zip")
    with zipfile.ZipFile(z) as f:
        # seules les zones de bruit Lden de type A servent, les rapports en PDF restent dans l'archive
        noms = [n for n in f.namelist() if "_A_LD_S_" in n and "/documents/" not in n]
        if not any(n.endswith(".shp") for n in noms):
            raise RuntimeError(f"{z.name} : aucune zone de bruit Lden de type A dans l'archive")
        f.extractall(C.BRUT / f"cbs_cerema_{C.DEP}" / "mgp", members=noms)
    print(f"  bruit de la Métropole du Grand Paris : {sum(n.endswith('.shp') for n in noms)} couches (route, fer)")


def peb(sortie):
    # zones A, B et C des plans d'exposition au bruit des aérodromes (DGAC) : le WFS ne donne que les arrêtés, les zones sont lues dans le flux Atom du WMS vecteur
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return
    q = {"SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "LAYERS": "dgac_peb_plan_wmsv", "STYLES": "", "SRS": "EPSG:4326", "BBOX": "-180,-90,180,90", "WIDTH": 4000, "HEIGHT": 2000, "FORMAT": "application/atom+xml"}
    flux = lire(f"{C.WMSV}?" + urllib.parse.urlencode(q)).decode("utf-8")
    zones = []
    for entree in flux.split("<entry>")[1:]:
        attr = dict(re.findall(r'atr-name">([^<]+)</span>:</strong> <span class="atr-value">([^<]*)<', entree))
        if attr.get("zone") not in ("A", "B", "C"):
            continue
        for anneau in re.findall(r"<georss:polygon[^>]*>([^<]+)<", entree):
            v = [float(x) for x in anneau.split()]
            coords = [[v[i + 1], v[i]] for i in range(0, len(v), 2)]
            props = {"zone": attr["zone"], "oaci": attr.get("code_oaci"), "nom": attr.get("nom"), "lden_ext": attr.get("indldenext")}
            zones.append({"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": [coords]}})
    if not zones:
        raise RuntimeError("aucune zone de plan d'exposition au bruit lue : vérifier le flux dgac_peb_plan_wmsv")
    sortie.write_text(json.dumps({"type": "FeatureCollection", "features": zones}), encoding="utf-8")
    print(f"  plans d'exposition au bruit : {len(zones)} zones A, B ou C, {len({z['properties']['oaci'] for z in zones})} aérodromes")


def simple(nom):
    # "Saint-Étienne" devient "saint-etienne", comme dans les noms des archives
    nom = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", nom.lower()).strip("-")


def lcz():
    # zones climatiques locales des aires urbaines du département, couche vecteur seulement
    res = ressources(C.LCZ_CEREMA)
    csv = [x["url"] for x in res if x["title"] == "Couverture LCZ par commune"][0]
    couv = pd.read_csv(io.BytesIO(lire(csv)), sep=";", dtype=str)
    couv = couv[couv.insee_departement == C.DEP]
    aires = sorted({a.strip() for d in couv.detail_couverture_lcz for a in re.findall(r"([^|\[\]=]+?) = [0-9.]+ %", d) if "hors couverture" not in a})
    if not aires:
        print("  pas de zones climatiques locales dans le département")
        return
    for aire in aires:
        r = [x for x in res if re.fullmatch(r"lcz-(spot|sat)-2022-" + simple(aire) + r"\.zip", x["title"])]
        if not r:
            raise RuntimeError(f"archive LCZ introuvable pour l'aire urbaine {aire}")
        z = telecharger(r[0]["url"], C.BRUT / r[0]["title"])
        with zipfile.ZipFile(z) as f:
            for m in f.namelist():
                if m.lower().endswith((".shp", ".shx", ".dbf", ".prj", ".cpg")) and "raster" not in m.lower():
                    f.extract(m, C.BRUT / "lcz")
        print(f"  zones climatiques locales : {aire}")


def population_communes(sortie):
    # population légale des communes, répartie ensuite sur les logements quand il n'y a pas de carreaux Filosofi
    if sortie.exists():
        print(f"  [déjà là] {sortie.name}")
        return
    q = urllib.parse.urlencode({"codeDepartement": C.DEP, "fields": "code,population", "format": "json"})
    communes = json.loads(lire(f"https://geo.api.gouv.fr/communes?{q}"))
    if not communes:
        raise RuntimeError(f"aucune commune renvoyée par geo.api.gouv.fr pour le département {C.DEP}")
    sortie.write_text(json.dumps(communes), encoding="utf-8")
    print(f"  population légale : {len(communes)} communes, {sum(c.get('population') or 0 for c in communes)} habitants")


def main():
    print(f"Téléchargement, département {C.DEP}")

    titre, lien = derniere_edition("CONTOURS-IRIS", {"format": "GPKG", "zone": C.ZONE_IRIS})
    arch = telecharger(lien, C.BRUT / f"{titre}.7z")
    gp_iris = extraire_gpkg(arch, C.BRUT / titre)
    print(f"  IRIS : {gp_iris.name}")

    titre, lien = derniere_edition("BDTOPO", {"format": "GPKG", "zone": "D" + C.DEP.zfill(3)}, "TOUSTHEMES")
    arch = telecharger(lien, C.BRUT / f"{titre}.7z")
    gp_topo = extraire_gpkg(arch, C.BRUT / titre)
    print(f"  BD TOPO : {gp_topo.name}")

    import geopandas as gpd
    iris = gpd.read_file(gp_iris)
    col = [c for c in iris.columns if c.lower() in ("code_insee", "insee_com")][0]
    dep = iris[iris[col].str.startswith(C.DEP)].to_crs(4326)
    o, s, e, n = dep.total_bounds
    parcs_osm((s - 0.02, o - 0.02, n + 0.02, e + 0.02), C.BRUT / f"parcs_osm_{C.DEP}.json")

    # population des carreaux de 200 m (Filosofi 2021) : un seul fichier pour toute la France
    z = telecharger(C.FILOSOFI, C.BRUT / "filosofi2021_carreaux_200m_csv.zip")
    if not list((C.BRUT / "filosofi2021").glob("*.csv")):
        with zipfile.ZipFile(z) as f:
            f.extractall(C.BRUT / "filosofi2021")

    if C.DEP in C.SANS_FILOSOFI:
        population_communes(C.BRUT / f"population_communes_{C.DEP}.json")

    o, s, e, n = dep.to_crs(C.CRS).total_bounds + [-2000, -2000, 2000, 2000]
    terre_mer((o, s, e, n), C.BRUT / f"terre_mer_{C.DEP}.json")
    bruit_cerema()
    bruit_mgp()
    peb(C.BRUT / "peb_aerodromes.geojson")
    lcz()

    if C.DEP == "69":
        for nom, url in C.BRUIT_LYON.items():
            z = telecharger(url, C.BRUT / f"bruit_lyon_{nom}.zip")
            with zipfile.ZipFile(z) as f:
                f.extractall(C.BRUT / f"bruit_lyon_{nom}")
    print("Étape 1 terminée")


if __name__ == "__main__":
    main()
