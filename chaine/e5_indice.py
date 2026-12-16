# Étape 5 : indice (IBE) sur les départements traités, variantes de sensibilité, équité

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import box

sys.path.insert(0, str(Path(__file__).parent))
import config as C

# indice principal comme dans le mémoire : variable, sens (1 : haut favorable), dimension
PRINCIPAL = {
    "dist_eau_m": (-1, "bleu"),
    "pct_eau15": (1, "bleu"),
    "pct_vert": (1, "vert"),
    "pct_vert15": (1, "vert"),
    "pct_bruit55": (-1, "confort"),
    "lst_ete": (-1, "confort"),
}
DIMENSIONS = ["bleu", "vert", "confort"]
POIDS_NATURE = {"bleu": 0.4, "vert": 0.4, "confort": 0.2}


def remplacer(anciens, nouveaux):
    return {k: v for k, v in PRINCIPAL.items() if k not in anciens} | nouveaux


# variantes : variables, normalisation, agrégation des trois dimensions
VARIANTES = {
    "memoire": (PRINCIPAL, "minmax", "egal"),
    "centiles": (PRINCIPAL, "centiles", "egal"),
    "geometrique": (PRINCIPAL, "ecrete", "geometrique"),
    "nature": (PRINCIPAL, "ecrete", "nature"),
    "10min": (remplacer(["pct_eau15", "pct_vert15"], {"pct_eau10": (1, "bleu"), "pct_vert10": (1, "vert")}), "ecrete", "egal"),
    "temps": (remplacer(["pct_eau15", "pct_vert15"], {"t_eau_min": (-1, "bleu"), "t_vert_min": (-1, "vert")}), "ecrete", "egal"),
    "forets_publiques": (remplacer(["pct_vert15"], {"pct_vert15_pub": (1, "vert")}), "ecrete", "egal"),
    "arbres": (PRINCIPAL | {"part_arbres": (1, "confort")}, "ecrete", "egal"),
    "bruit_agglo": (remplacer(["pct_bruit55"], {"pct_bruit55_agglo": (-1, "confort")}), "ecrete", "egal"),
}


def zone(dep):
    # métropole normalisée d'un bloc, chaque département d'outre-mer à part
    return dep if dep.startswith("97") else "metropole"


def normaliser(x, sens, methode):
    if methode == "centiles":
        n = x.rank(pct=True)
    else:
        if methode == "ecrete":
            # valeurs extrêmes ramenées aux 1er et 99e centiles avant le min-max
            x = x.clip(*np.nanpercentile(x, C.ECRETAGE))
        n = (x - x.min()) / (x.max() - x.min())
    return n if sens == 1 else 1 - n


def indice(df, variables, methode, agregation):
    out = pd.DataFrame(index=df.index)
    for v, (sens, _) in variables.items():
        out["n_" + v] = normaliser(df[v], sens, methode)
    for dim in DIMENSIONS:
        cols = ["n_" + v for v, (_, d) in variables.items() if d == dim]
        # moyenne des indicateurs présents : sans carte de bruit, le confort ne repose que sur la chaleur
        out["score_" + dim] = out[cols].mean(axis=1)
    s = out[["score_" + d for d in DIMENSIONS]]
    if agregation == "egal":
        ibe = s.mean(axis=1)
    elif agregation == "nature":
        ibe = sum(s["score_" + d] * p for d, p in POIDS_NATURE.items())
    else:
        # moyenne géométrique : une dimension faible n'est plus compensée (minimum 0,01)
        ibe = np.exp(np.log(s.clip(lower=0.01)).mean(axis=1))
    out["ibe"] = 100 * ibe
    return out


def par_zone(df, *args):
    return pd.concat([indice(g, *args) for _, g in df.groupby("zone")])


def sensibilite(hab):
    lignes = []
    n = hab.groupby("zone").ibe.transform("size")
    for nom, args in VARIANTES.items():
        v = par_zone(hab, *args).ibe
        hab["ibe_" + nom] = v
        rang = v.groupby(hab.zone).rank(ascending=False, method="min")
        ecart = (rang - hab.rang).abs()
        hab["ecart_rang_" + nom] = rang - hab.rang
        lignes.append({
            "variante": nom,
            "rho_spearman": hab[["ibe", "ibe_" + nom]].corr(method="spearman").iloc[0, 1],
            "ecart_score_moyen": (v - hab.ibe).abs().mean(),
            "ecart_rang_median": ecart.median(),
            "pct_iris_plus_10pct_rangs": 100 * (ecart > 0.1 * n).mean(),
            "pct_iris_plus_20pct_rangs": 100 * (ecart > 0.2 * n).mean(),
            "ecart_rang_max": ecart.max(),
        })
    return pd.DataFrame(lignes)


def equite(hab):
    # déciles de niveau de vie des IRIS, pondérés par la population
    lignes = []
    for z, g in hab.groupby("zone"):
        # IRIS sans revenus (pas de carreaux Filosofi) écartés ; zone sautée s'il n'en reste aucun
        g = g[g.niveau_vie.notna()].sort_values("niveau_vie")
        if g.empty:
            continue
        cumul = g.population.cumsum() / g.population.sum()
        g["decile"] = np.clip(np.ceil(cumul * 10), 1, 10).astype(int)
        for d, h in g.groupby("decile"):
            w = h.population
            ligne = {"zone": z, "decile": d, "population": w.sum(), "niveau_vie": np.average(h.niveau_vie, weights=w), "taux_pauvrete": np.average(h.taux_pauvrete, weights=w)}
            for c in ["ibe", "score_bleu", "score_vert", "score_confort"]:
                ligne[c] = np.average(h[c], weights=w)
            lignes.append(ligne)
    return pd.DataFrame(lignes)


def carreaux():
    car = pd.concat([pd.read_parquet(f) for f in sorted(C.INTER.glob("carreaux_*.parquet"))], ignore_index=True)
    # anciens fichiers : valeurs manquantes de température écrites -inf, qui faussaient la normalisation de toute la métropole
    car = car.replace([np.inf, -np.inf], np.nan)
    car["zone"] = car.dep.map(zone)
    car = car.join(par_zone(car, PRINCIPAL, "ecrete", "egal"))
    for dep, g in car.groupby("dep"):
        # le carreau est redessiné à partir de son coin bas gauche
        carres = gpd.GeoSeries([box(x, y, x + 200, y + 200) for x, y in zip(g.x0, g.y0)], index=g.index, crs=C.grille(dep))
        sortie = C.RESULTATS / f"ibe_carreaux_{dep}.gpkg"
        gpd.GeoDataFrame(g, geometry=carres).to_file(sortie, layer="carreaux", driver="GPKG")
    print(f"  carreaux : {len(car)}, un fichier par département dans {C.RESULTATS}")


def main():
    fichiers = sorted(C.INTER.glob("iris_*.gpkg"))
    print(f"Indice, {len(fichiers)} département(s) : {', '.join(f.stem[5:] for f in fichiers)}")
    iris = pd.concat([gpd.read_file(f).to_crs(4326) for f in fichiers], ignore_index=True)
    iris = gpd.GeoDataFrame(iris, geometry="geometry", crs=4326)
    iris["zone"] = iris.dep.map(zone)
    hab = iris[iris.population.fillna(0) > 0].copy()

    hab = hab.join(par_zone(hab, PRINCIPAL, "ecrete", "egal"))
    hab["rang"] = hab.groupby("zone").ibe.rank(ascending=False, method="min")
    sc = hab[["score_" + d for d in DIMENSIONS]]
    # dimension la plus faible et la plus forte de chaque IRIS, à lire avec l'indice global
    hab["dim_faible"] = sc.idxmin(axis=1).str.replace("score_", "")
    hab["dim_forte"] = sc.idxmax(axis=1).str.replace("score_", "")
    sens = sensibilite(hab)
    eq = equite(hab)

    nouvelles = [c for c in hab.columns if c not in iris.columns]
    iris = iris.join(hab[nouvelles])
    iris.to_file(C.RESULTATS / "ibe_iris.gpkg", layer="iris", driver="GPKG")
    iris.drop(columns="geometry").to_csv(C.RESULTATS / "ibe_iris.csv", index=False)
    sens.to_csv(C.RESULTATS / "sensibilite.csv", index=False)
    eq.to_csv(C.RESULTATS / "equite.csv", index=False)
    carreaux()

    print(f"  IRIS habités : {len(hab)}, habitants : {hab.population.sum():.0f}")
    print(hab[["score_bleu", "score_vert", "score_confort", "ibe"]].describe().round(2).to_string())
    print("  Dimension la plus faible :", hab.dim_faible.value_counts().to_dict())
    print("  Corrélations de Spearman entre indicateurs normalisés :")
    print(hab[["n_" + v for v in PRINCIPAL]].corr(method="spearman").round(2).to_string())
    print("  Sensibilité (écarts par rapport à l'indice principal) :")
    print(sens.round(3).to_string(index=False))
    print("  Équité : indice moyen par décile de niveau de vie des IRIS")
    print(eq.round(2).to_string(index=False))
    rho = hab[["ibe", "niveau_vie"]].corr(method="spearman").iloc[0, 1]
    print(f"  rho de Spearman entre l'indice et le niveau de vie : {rho:.3f}")
    lcz = hab.dropna(subset=["pct_lcz_chaud"])
    if len(lcz):
        rho = lcz[["pct_lcz_chaud", "lst_ete"]].corr(method="spearman").iloc[0, 1]
        print(f"  contrôle chaleur : rho entre la part en zones climatiques chaudes (Cerema) et la température de surface = {rho:.3f} ({len(lcz)} IRIS)")
    print(f"Étape 5 terminée : {C.RESULTATS / 'ibe_iris.gpkg'}")


if __name__ == "__main__":
    main()
