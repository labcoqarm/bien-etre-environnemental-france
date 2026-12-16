# Étape 4 : valeurs Earth Engine, puis moyennes par IRIS pondérées par la population

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

sys.path.insert(0, str(Path(__file__).parent))
import config as C

# indicateurs bruts moyennés par IRIS
INDICATEURS = ["dist_eau_m", "pct_eau15", "pct_eau10", "t_eau_min", "pct_vert", "pct_vert15", "pct_vert10", "t_vert_min", "pct_vert15_pub", "pct_bruit55", "pct_bruit55_agglo", "lst_ete", "part_arbres", "pct_lcz_chaud"]


def valeurs_gee(car):
    with rasterio.open(C.INTER / f"gee_200m_{C.DEP}.tif") as r:
        lig, col = rasterio.transform.rowcol(r.transform, car.x0 + 100, car.y0 + 100)
        a = r.read()
    # pixels sans donnée écrits -inf par Earth Engine : remis en valeurs manquantes
    a = np.where(np.isfinite(a), a, np.nan)
    car["pct_vert"] = a[0][lig, col]
    car["lst_ete"] = a[1][lig, col]
    car["part_arbres"] = a[2][lig, col]
    return car


def par_iris(car):
    def f(g):
        w = g.ind.to_numpy()
        out = {}
        for c in INDICATEURS:
            x = g[c].to_numpy(dtype=float)
            ok = np.isfinite(x)
            # une valeur d'IRIS exige des données pour au moins la moitié des habitants
            out[c] = np.average(x[ok], weights=w[ok]) if w[ok].sum() >= 0.5 * w.sum() else np.nan
        out["population"] = w.sum()
        out["n_carreaux"] = len(g)
        # niveau de vie et taux de pauvreté (Filosofi) pour l'équité, vides en Guadeloupe, Guyane et Mayotte
        out["niveau_vie"] = g.ind_snv.sum(min_count=1) / w.sum()
        out["taux_pauvrete"] = 100 * g.men_pauv.sum(min_count=1) / max(g.men.sum(), 1e-9)
        out["part_pop_agglo"] = 100 * w[(g.bruit_source == "agglomeration").to_numpy()].sum() / w.sum()
        return pd.Series(out)
    return car.groupby("code_iris")[INDICATEURS + ["ind", "ind_snv", "men", "men_pauv", "bruit_source"]].apply(f)


def main():
    print(f"Agrégation, département {C.DEP}")
    src = C.INTER / f"indicateurs_{C.DEP}.gpkg"
    car = gpd.read_file(src, layer="carreaux")
    iris = gpd.read_file(src, layer="iris")
    car = valeurs_gee(car)
    car["dep"] = C.DEP

    agg = par_iris(car)
    iris = iris.merge(agg, left_on="code_iris", right_index=True, how="left")
    iris["dep"] = C.DEP
    habite = iris.population.fillna(0) > 0
    print(f"  IRIS : {habite.sum()} habités sur {len(iris)}, {car.ind.sum():.0f} habitants")

    iris.to_file(C.INTER / f"iris_{C.DEP}.gpkg", layer="iris", driver="GPKG")
    car.drop(columns="geometry").to_parquet(C.INTER / f"carreaux_{C.DEP}.parquet")
    print(iris.loc[habite, INDICATEURS + ["niveau_vie", "taux_pauvrete"]].describe().round(1).T.to_string())
    print(f"Étape 4 terminée : {C.INTER / f'iris_{C.DEP}.gpkg'}")


if __name__ == "__main__":
    main()
