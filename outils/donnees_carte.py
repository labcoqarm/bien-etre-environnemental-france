# Données de la carte interactive : IRIS et carreaux en tuiles vectorielles PMTiles, seuils de couleur et emprises en JSON
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "chaine"))
import config as C

OUT = Path(__file__).resolve().parent / "carte"
VARS = ["ibe", "score_bleu", "score_vert", "score_confort", "dist_eau_m", "t_eau_min", "pct_vert", "t_vert_min", "pct_bruit55", "lst_ete", "part_arbres", "niveau_vie", "taux_pauvrete"]
GARDE = ["code_iris", "nom_iris", "code_insee", "nom_commune", "dep", "population"] + VARS
# décimales gardées dans les tuiles : moins de valeurs distinctes, des tuiles plus légères
DECIMALES = {"score_bleu": 2, "score_vert": 2, "score_confort": 2, "lst_ete": 1}


# seuils fixes pour le bruit : la moitié des habitants n'est pas exposée, des classes par septièmes d'habitants se confondraient à 0
BORNES_FIXES = {"pct_bruit55": [1, 5, 10, 20, 40, 60]}


def bornes(df, v):
    if v in BORNES_FIXES:
        return BORNES_FIXES[v]
    # 6 seuils séparant 7 classes d'environ un septième des habitants chacune
    x = df[[v, "population"]].dropna().sort_values(v)
    cumul = x.population.cumsum() / x.population.sum()
    return [float(x[v].iloc[np.searchsorted(cumul.to_numpy(), k / 7)]) for k in range(1, 7)]


def ecrire(gdf, nom, mini, maxi):
    sortie = OUT / f"{nom}.pmtiles"
    sortie.unlink(missing_ok=True)
    # au-delà du zoom maximal, la carte agrandit les tuiles du dernier niveau au lieu d'en demander d'autres
    options = {"MINZOOM": mini, "MAXZOOM": maxi, "MAX_SIZE": 2000000, "MAX_FEATURES": 500000, "SIMPLIFICATION": 1, "NAME": nom}
    # encodage imposé : sous Windows, pyogrio écrirait sinon les noms en cp1252, et les accents deviendraient des points d'interrogation
    pyogrio.write_dataframe(gdf, sortie, driver="PMTiles", layer=nom, encoding="UTF-8", dataset_options=options)
    print(f"  {sortie.name} : {len(gdf)} objets, {sortie.stat().st_size / 1e6:.1f} Mo")


def sans_interstices(g):
    polys = [shapely.Polygon(p.exterior, [r for r in p.interiors if shapely.Polygon(r).area > 1e6]) for p in getattr(g, "geoms", [g])]
    return shapely.MultiPolygon(polys)


def main():
    tous = gpd.read_file(C.RESULTATS / "ibe_iris.gpkg")
    iris = tous[tous.population.fillna(0) > 0][GARDE + ["geometry"]]
    for v in VARS:
        iris[v] = iris[v].round(DECIMALES.get(v, 0))
    ecrire(iris, "iris", 9, 11)

    # communes des petites échelles : moyenne des IRIS pondérée par les habitants, en Pseudo-Mercator pour couvrir l'outre-mer
    com = iris.to_crs(3857)
    poids = com[VARS].notna().mul(com.population, axis=0)
    somme = com[VARS].mul(com.population, axis=0).groupby(com.code_insee).sum(min_count=1)
    moy = somme / poids.groupby(com.code_insee).sum().replace(0, np.nan)
    geo = com[["code_insee", "geometry"]].dissolve("code_insee")
    geo["geometry"] = geo.simplify(100)
    noms = com.groupby("code_insee")[["nom_commune", "dep"]].first()
    communes = gpd.GeoDataFrame(noms.join(moy).join(com.groupby("code_insee").population.sum()), geometry=geo.geometry, crs=3857).reset_index()
    for v in VARS:
        communes[v] = communes[v].round(DECIMALES.get(v, 0))
    ecrire(communes.to_crs(4326), "communes", 4, 8)

    # limites des départements à partir de tous les IRIS, habités ou non, sans simplification préalable
    deps = tous[["dep", "geometry"]].to_crs(3857).dissolve("dep")
    # on garde les trous de plus de 1 km² (enclaves), les plus petits sont des interstices entre IRIS
    deps["geometry"] = deps.geometry.apply(sans_interstices)
    # chaque limite commune à deux départements n'existe qu'une fois, puis est simplifiée à 50 m
    reseau = shapely.line_merge(shapely.union_all(deps.boundary.values))
    traits = gpd.GeoDataFrame(geometry=[reseau], crs=3857).explode(index_parts=False)
    traits["geometry"] = traits.simplify(50)
    ecrire(traits.to_crs(4326), "departements", 4, 10)

    # chaque fichier garde la projection de sa grille : tout passe en longitude et latitude avant d'être réuni
    car = pd.concat([gpd.read_file(f)[["ind", "score_bleu", "score_vert", "score_confort", "ibe", "geometry"]].to_crs(4326) for f in sorted(C.RESULTATS.glob("ibe_carreaux_*.gpkg"))], ignore_index=True)
    car = gpd.GeoDataFrame(car, crs=4326)
    # mêmes noms de colonnes que la page : v0 indice, v1 à v3 scores sur 100, pop habitants
    car = gpd.GeoDataFrame({"v0": car.ibe.round(0), "v1": (car.score_bleu * 100).round(0), "v2": (car.score_vert * 100).round(0), "v3": (car.score_confort * 100).round(0), "pop": car.ind.round(0)}, geometry=car.geometry, crs=4326)
    ecrire(car, "carreaux", 11, 11)

    emprises = {d: [round(float(x), 3) for x in g.to_crs(4326).total_bounds] for d, g in iris.groupby("dep")}
    stats = {"bornes": {v: bornes(iris, v) for v in VARS}, "fixes": list(BORNES_FIXES), "emprises": emprises}
    (OUT / "stats.json").write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    print(f"  stats.json : seuils de {len(VARS)} variables, emprises de {len(emprises)} départements")


if __name__ == "__main__":
    main()
