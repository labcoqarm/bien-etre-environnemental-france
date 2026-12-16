# Étape 3 : indicateurs par carreau habité de 200 m (eau, parcs et forêts, bruit, zones climatiques)

import json
import sys
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from shapely import force_2d, get_coordinates, make_valid, polygonize, segmentize
from shapely.geometry import LineString, Polygon

sys.path.insert(0, str(Path(__file__).parent))
import config as C

# tronçons où l'on ne marche pas
SANS_PIETON = ["Type autoroutier", "Bretelle", "Bac ou liaison maritime"]
# surfaces d'eau retenues : ni bassins, ni réservoirs, ni mares
EAU_NATURES = ["Ecoulement naturel", "Ecoulement canalisé", "Canal", "Retenue", "Retenue-barrage", "Retenue-bassin portuaire", "Plan d'eau de gravière", "Marais", "Lagune", "Estuaire", "Delta"]
# limites qui coupent un fleuve en travers : ce ne sont pas des rivages
LIMITES_TRANSVERSALES = ["Limite transversale de la mer", "Limite de salure des eaux", "Limite des affaires maritimes"]
# forêts seulement : les petits bois relieraient tout le département en un groupe
FORETS = ["Forêt fermée de feuillus", "Forêt fermée de conifères", "Forêt fermée mixte", "Forêt ouverte"]
# espaces publics végétalisés de la BD TOPO, ajoutés aux parcs d'OpenStreetMap qui n'en recensent qu'une partie
PARCS_BDTOPO = ["Parc", "Square", "Jardin public", "Jardin botanique", "Arboretum"]
# surface minimale d'un groupe de parcs et forêts : 5 ha
VERT_MIN = 50000
# colonnes de Filosofi gardées : habitants, ménages, ménages pauvres, somme des niveaux de vie
FILOSOFI_COLS = ["idcar_200m", "ind", "men", "men_pauv", "ind_snv"]


def gpkg(motif):
    return next(C.BRUT.rglob(motif))


def couche(nom, colonnes, emprise):
    # BD TOPO du département traité : plusieurs départements cohabitent dans donnees/brut
    return pyogrio.read_dataframe(gpkg(f"BDT_*_D{C.DEP.zfill(3)}-ED*.gpkg"), layer=nom, columns=colonnes, bbox=tuple(emprise))


def lire_iris():
    iris = pyogrio.read_dataframe(C.iris_gpkg(), where=f"code_insee LIKE '{C.DEP}%'")
    iris["geometry"] = force_2d(make_valid(iris.geometry.values))
    return iris[["code_iris", "nom_iris", "code_insee", "nom_commune", "type_iris", "geometry"]].to_crs(C.CRS)


def lire_eau(emprise):
    h = couche("surface_hydrographique", ["nature", "persistance"], emprise)
    h = h[h.nature.isin(EAU_NATURES) & (h.persistance == "Permanent")]
    h["geometry"] = make_valid(force_2d(h.geometry.values))
    # les surfaces d'un même plan d'eau ou d'un même fleuve sont réunies avant le seuil de surface
    eau = h.dissolve().explode(index_parts=False)
    return eau[eau.area >= C.EAU_MIN].reset_index(drop=True)


def lire_cote():
    # rivage de la mer (BD TOPO), vide pour un département sans littoral
    els = json.loads((C.BRUT / f"terre_mer_{C.DEP}.json").read_text(encoding="utf-8"))["features"]
    if not els:
        return gpd.GeoSeries([], crs=C.CRS)
    c = gpd.GeoDataFrame.from_features(els, crs=C.CRS)
    c = c[~c.type_de_limite.isin(LIMITES_TRANSVERSALES)]
    return gpd.GeoSeries(force_2d(c.geometry.values), crs=C.CRS)


def parcs_osm():
    els = json.loads((C.BRUT / f"parcs_osm_{C.DEP}.json").read_text(encoding="utf-8"))["elements"]
    polys = []
    for e in els:
        tags = e.get("tags", {})
        if tags.get("access") in ("private", "no"):
            continue
        if e["type"] == "way" and len(e.get("geometry", [])) >= 4:
            polys.append(Polygon([(p["lon"], p["lat"]) for p in e["geometry"]]))
        if e["type"] == "relation":
            lignes = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in e.get("members", []) if m.get("role") == "outer" and len(m.get("geometry", [])) >= 2]
            polys.extend(polygonize(lignes).geoms)
    g = gpd.GeoDataFrame(geometry=polys, crs=4326).to_crs(C.CRS)
    g["geometry"] = make_valid(g.geometry.values)
    return g


def parcs_bdtopo(emprise):
    z = couche("zone_d_activite_ou_d_interet", ["nature", "nature_detaillee"], emprise)
    return z[(z.nature == "Espace public") & z.nature_detaillee.isin(PARCS_BDTOPO)][["geometry"]].reset_index(drop=True)


def lire_forets(emprise, publiques):
    v = couche("zone_de_vegetation", ["nature"], emprise)
    # en Guadeloupe, la BD TOPO ne distingue pas les forêts : toute la végétation y est en « Zone arborée »
    if not v.nature.isin(FORETS).any():
        print(f"  pas de forêt typée dans la BD TOPO du département {C.DEP} : les zones arborées en tiennent lieu")
        v = v[v.nature == "Zone arborée"][["geometry"]]
    else:
        v = v[v.nature.isin(FORETS)][["geometry"]]
    if not publiques:
        return v
    # variante : seules les forêts de l'État et des collectivités (BD TOPO, couche foret_publique)
    p = couche("foret_publique", ["nature"], emprise)
    if len(p) == 0:
        return v.iloc[:0]
    return gpd.clip(v, gpd.GeoSeries(make_valid(force_2d(p.geometry.values)), crs=C.CRS))


def espaces_verts(forets, parcs):
    tout = pd.concat([forets[["geometry"]], parcs[["geometry"]]], ignore_index=True)
    tout["geometry"] = make_valid(force_2d(tout.geometry.values))
    tout = tout[tout.geom_type.isin(["Polygon", "MultiPolygon"])]
    # espaces à moins de 100 m les uns des autres regroupés (tampons qui se touchent)
    tout = tout.reset_index(drop=True)
    tampons = gpd.GeoDataFrame(geometry=tout.buffer(C.TAMPON_GROUPE), crs=C.CRS)
    paires = gpd.sjoin(tampons, tampons, predicate="intersects")
    m = coo_matrix((np.ones(len(paires)), (paires.index.to_numpy(), paires.index_right.to_numpy())), shape=(len(tout), len(tout)))
    tout["groupe"] = connected_components(m, directed=False)[1]
    verts = tout.dissolve(by="groupe")
    return verts[verts.area >= VERT_MIN].reset_index(drop=True)


def reseau_pieton(emprise):
    t = couche("troncon_de_route", ["nature", "etat_de_l_objet", "acces_pieton"], emprise)
    t = t[~t.nature.isin(SANS_PIETON) & (t.etat_de_l_objet == "En service") & (t.acces_pieton.fillna("") != "Impossible")]
    if len(t) == 0:
        raise RuntimeError(f"aucun tronçon de route lu pour le département {C.DEP} : vérifier la BD TOPO dans {C.BRUT}")
    lignes = segmentize(force_2d(t.geometry.values), C.PAS_RESEAU)
    xy, idx = get_coordinates(lignes, return_index=True)
    # sommets arrondis au décimètre pour raccorder les tronçons entre eux
    cle = np.round(xy, 1)
    noeuds, num = np.unique(cle, axis=0, return_inverse=True)
    meme = idx[:-1] == idx[1:]
    a, b = num[:-1][meme], num[1:][meme]
    long = np.hypot(*(xy[1:][meme] - xy[:-1][meme]).T)
    garde = a != b
    a, b, long = a[garde], b[garde], long[garde]
    n = len(noeuds)
    g = coo_matrix((np.r_[long, long], (np.r_[a, b], np.r_[b, a])), shape=(n + 1, n + 1)).tocsr()
    print(f"  réseau piéton : {len(t)} tronçons, {n} nœuds, {len(long) / 1000:.0f} k arcs")
    return noeuds, g


def distance_depuis(noeuds, g, sources):
    # nœud fictif relié à toutes les sources : un seul calcul, jusqu'à 30 min
    n = len(noeuds)
    s = np.unique(sources)
    c = g.tocoo()
    lien = coo_matrix((np.r_[c.data, np.full(len(s), 1e-6)], (np.r_[c.row, np.full(len(s), n)], np.r_[c.col, s])), shape=g.shape)
    d = dijkstra(lien.tocsr(), indices=n, limit=C.VITESSE_MARCHE * C.MINUTES_MAX)
    return d[:n]


def noeuds_proches(noeuds, bords, distance):
    # nœuds à moins de "distance" d'un bord, via des points tous les 10 m
    pts = get_coordinates(segmentize(force_2d(bords.values), 10))
    d, _ = cKDTree(pts).query(noeuds, distance_upper_bound=distance)
    return np.nonzero(np.isfinite(d))[0]


def carreaux_estimes(iris, emprise):
    # sans Filosofi : population légale de chaque commune répartie au prorata des logements de la BD TOPO, puis sommée par carreau de 200 m
    pop = pd.DataFrame(json.loads((C.BRUT / f"population_communes_{C.DEP}.json").read_text(encoding="utf-8"))).set_index("code").population
    b = couche("batiment", ["usage_1", "nombre_de_logements"], emprise)
    w = pd.to_numeric(b.nombre_de_logements, errors="coerce")
    # sans nombre de logements renseigné, un bâtiment résidentiel ou d'usage indifférencié compte pour un logement
    w = w.where(w > 0, np.where(b.usage_1.isin(["Résidentiel", "Indifférencié"]), 1.0, 0.0))
    b = gpd.GeoDataFrame({"w": w.to_numpy()}, geometry=b.geometry.centroid.to_numpy(), crs=C.CRS)
    b = gpd.sjoin(b, iris[["code_iris", "code_insee", "geometry"]], predicate="within").drop(columns="index_right")
    # commune sans aucun logement repéré : tous ses bâtiments comptent pour un
    vide = b.groupby("code_insee").w.transform("sum") == 0
    if vide.any():
        print(f"  communes sans logement repéré, population répartie sur tous les bâtiments : {', '.join(sorted(b.code_insee[vide].unique()))}")
        b.loc[vide, "w"] = 1.0
    b = b[b.w > 0]
    b["ind"] = b.code_insee.map(pop) * b.w / b.groupby("code_insee").w.transform("sum")
    manque = sorted(set(pop.index) - set(b.code_insee))
    if manque:
        print(f"  communes sans logement dans la BD TOPO, population non répartie : {', '.join(manque)}")
    xy = get_coordinates(b.geometry.to_crs(C.GRILLE).values)
    b["x0"], b["y0"] = np.floor(xy[:, 0] / 200) * 200, np.floor(xy[:, 1] / 200) * 200
    # un carreau partagé entre deux IRIS va à celui qui y a le plus d'habitants
    cel = b.groupby(["x0", "y0", "code_iris"]).ind.sum().reset_index().sort_values("ind")
    car = cel.groupby(["x0", "y0"]).agg(ind=("ind", "sum"), code_iris=("code_iris", "last")).reset_index()
    car = car[car.ind > 0]
    car["idcar_200m"] = f"CRS{C.GRILLE}RES200mN" + car.y0.astype(int).astype(str) + "E" + car.x0.astype(int).astype(str)
    # pas de revenus à cette échelle : niveau de vie et pauvreté restent vides
    car["men"], car["men_pauv"], car["ind_snv"] = np.nan, np.nan, np.nan
    centre = gpd.GeoSeries(gpd.points_from_xy(car.x0 + 100, car.y0 + 100), crs=C.GRILLE).to_crs(C.CRS)
    car = gpd.GeoDataFrame(car, geometry=centre.values, crs=C.CRS)
    print(f"  carreaux habités (population estimée sur les logements) : {len(car)}, habitants : {car.ind.sum():.0f}")
    return car.reset_index(drop=True)


def lire_carreaux(iris, emprise):
    if C.DEP in C.SANS_FILOSOFI:
        return carreaux_estimes(iris, emprise)
    # carreaux habités de Filosofi : l'identifiant donne la projection et le coin bas gauche du carreau
    fichiers = [f for f in C.BRUT.rglob("*.csv") if "200m" in f.name.lower()]
    car = pd.concat([pd.read_csv(f, usecols=FILOSOFI_COLS, sep=None, engine="python") for f in fichiers], ignore_index=True)
    # index remis à zéro : les points calculés plus bas sont rattachés aux carreaux par leur rang
    car = car[(car.ind > 0) & car.idcar_200m.str.startswith(f"CRS{C.GRILLE}RES")].reset_index(drop=True)
    coins = car.idcar_200m.str.extract(r"N(\d+)E(\d+)").astype(float)
    car["y0"], car["x0"] = coins[0].to_numpy(), coins[1].to_numpy()
    centre = gpd.GeoSeries(gpd.points_from_xy(car.x0 + 100, car.y0 + 100), crs=C.GRILLE).to_crs(C.CRS)
    car = gpd.GeoDataFrame(car, geometry=centre, crs=C.CRS)
    car = gpd.sjoin(car, iris[["code_iris", "geometry"]], predicate="within").drop(columns="index_right")
    print(f"  carreaux habités : {len(car)}, habitants : {car.ind.sum():.0f}")
    return car.reset_index(drop=True)


def sous_points(car, eau_union):
    # 16 points par carreau (centres des sous-carreaux de 50 m), ceux qui tombent dans l'eau sont retirés
    k = (np.arange(4) + 0.5) * 50
    dx, dy = np.meshgrid(k, k)
    x = (car.x0.to_numpy()[:, None] + dx.ravel()).ravel()
    y = (car.y0.to_numpy()[:, None] + dy.ravel()).ravel()
    num = np.repeat(np.arange(len(car)), 16)
    pts = gpd.GeoSeries(gpd.points_from_xy(x, y), crs=C.GRILLE).to_crs(C.CRS)
    terre = ~pts.intersects(eau_union).to_numpy()
    xy = np.c_[pts.x, pts.y][terre]
    return xy, num[terre]


def acces(xy, num, noeuds, dist, n_car, nom):
    # temps de marche de chaque point en minutes, plafonné à 30
    d_off, plus_proche = cKDTree(noeuds).query(xy)
    t = np.minimum((dist[plus_proche] + d_off) / C.VITESSE_MARCHE, C.MINUTES_MAX)
    total = np.maximum(np.bincount(num, minlength=n_car), 1)
    out = {}
    out[f"pct_{nom}15"] = 100 * np.bincount(num, weights=t <= C.MINUTES, minlength=n_car) / total
    out[f"pct_{nom}10"] = 100 * np.bincount(num, weights=t <= C.MINUTES_COURT, minlength=n_car) / total
    # temps médian des 16 points du carreau
    out[f"t_{nom}_min"] = pd.Series(t).groupby(num).median().reindex(range(n_car)).to_numpy().round(1)
    return out


def dans(xy, zones, colonne=None):
    # pour chaque point, la valeur de la zone qui le contient (la plus forte si plusieurs), NaN hors des zones
    pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(xy[:, 0], xy[:, 1]), crs=C.CRS)
    z = zones.copy()
    z["v"] = 1.0 if colonne is None else z[colonne]
    j = gpd.sjoin(pts, z[["v", "geometry"]], predicate="within").groupby(level=0).v.max()
    out = np.full(len(xy), np.nan)
    out[j.index.to_numpy()] = j.to_numpy()
    return out


def bruit_lyon(xy):
    # carte de l'agglomération : route et fer additionnés en énergie, NaN hors de la carte de la Métropole
    niveaux = []
    for f in ("bruit_lyon_route/GL_Rte_Lden.tif", "bruit_lyon_fer/GL_Fer_Lden.tif"):
        with rasterio.open(C.BRUT / f) as r:
            v = np.array([x[0] for x in r.sample(xy)], dtype="float64")
            v[(v == r.nodata) | ~np.isfinite(v)] = np.nan
            niveaux.append(v)
    couvert = np.isfinite(niveaux[0])
    energie = sum(np.where(np.isfinite(v), 10 ** (v / 10), 0) for v in niveaux)
    return np.where(couvert, 10 * np.log10(np.maximum(energie, 1e-9)), np.nan)


def zones_bruit(f):
    # champ du niveau sonore selon le producteur : LEGENDE, legende ou db_lo (RATP) ; les dates, parfois invalides, ne sont pas lues
    champs = {c.lower(): c for c in pyogrio.read_info(f)["fields"]}
    col = champs.get("legende") or champs.get("db_lo")
    if col is None:
        raise RuntimeError(f"{f.name} : pas de champ de niveau sonore (legende ou db_lo)")
    z = pyogrio.read_dataframe(f, columns=[col]).rename(columns={col: "legende"}).to_crs(C.CRS)
    z["legende"] = pd.to_numeric(z.legende)
    # quelques polygones des cartes de Paris se recoupent eux-mêmes : réparés avant la jointure
    z["geometry"] = make_valid(z.geometry.values)
    return z


def bruit(xy, num, n_car):
    # part à 55 dB ou plus : Cerema et DRIEAT partout (indice), carte d'agglomération en variante
    total = np.maximum(np.bincount(num, minlength=n_car), 1)
    # avions : zones A, B et C des plans d'exposition au bruit, dont la limite extérieure est fixée entre 55 et 57 dB Lden
    peb = gpd.read_file(C.BRUT / "peb_aerodromes.geojson").to_crs(C.CRS)
    avions = np.isfinite(dans(xy, peb))
    print(f"  bruit des avions : {avions.mean() * 100:.1f} % des points dans une zone A, B ou C de plan d'exposition au bruit")
    pct_avions = 100 * np.bincount(num, weights=avions, minlength=n_car) / total
    cartes = sorted((C.BRUT / f"cbs_cerema_{C.DEP}").rglob("N_BRUIT_ZBR_INFRA_*_A_LD_S_*.shp"))
    if not cartes:
        print(f"  pas de carte de bruit routier et ferroviaire pour le département {C.DEP} : bruit non renseigné")
        vide = np.full(n_car, np.nan)
        return vide, vide, np.full(n_car, "aucune"), pct_avions
    z = pd.concat([zones_bruit(f) for f in cartes], ignore_index=True)
    z = z[z.legende >= C.LDEN_SEUIL]
    print(f"  bruit routier et ferroviaire : {len(cartes)} couches, {len(z)} zones à {C.LDEN_SEUIL} dB ou plus")
    expose = np.isfinite(dans(xy, z)) | avions
    complet = expose.copy()
    agglo = np.zeros(len(xy), dtype=bool)
    if C.DEP == "69":
        lyon = bruit_lyon(xy)
        agglo = np.isfinite(lyon)
        complet = np.where(agglo, np.nan_to_num(lyon) >= C.LDEN_SEUIL, expose)
        # bruit des avions (Saint-Exupéry, Bron), dans et hors de la Métropole
        air = gpd.read_file(C.BRUT / "bruit_lyon_air/noi_carto_bruit_noiaerien2022_lden.shp").to_crs(C.CRS)
        complet |= np.nan_to_num(dans(xy, air, "contourmin")) >= C.LDEN_SEUIL
    pct = 100 * np.bincount(num, weights=expose, minlength=n_car) / total
    pct_complet = 100 * np.bincount(num, weights=complet, minlength=n_car) / total
    part_agglo = np.bincount(num, weights=agglo, minlength=n_car) / total
    source = np.where(part_agglo >= 0.5, "agglomeration", "grandes_infrastructures")
    return pct, pct_complet, source, pct_avions


def zones_climatiques(xy, num, n_car, emprise):
    # part du carreau en zones chaudes, NaN hors des aires cartographiées
    fichiers = sorted((C.BRUT / "lcz").rglob("*.shp"))
    if not fichiers:
        return np.full(n_car, np.nan)
    z = pd.concat([pyogrio.read_dataframe(f, columns=["lcz"], bbox=tuple(emprise)).to_crs(C.CRS) for f in fichiers], ignore_index=True)
    z["chaud"] = z.lcz.astype(str).str.strip().isin(C.LCZ_CHAUDES).astype(float)
    v = dans(xy, z, "chaud")
    couvert = np.bincount(num, weights=np.isfinite(v), minlength=n_car)
    chaud = np.bincount(num, weights=np.nan_to_num(v), minlength=n_car)
    n = np.bincount(num, minlength=n_car)
    # un carreau couvert à moins de la moitié n'a pas de valeur
    return np.where(couvert >= 0.5 * n, 100 * chaud / np.maximum(couvert, 1), np.nan)


def main():
    t0 = time.time()
    print(f"Indicateurs, département {C.DEP}")
    iris = lire_iris()
    # marge de 2 km : on marche aussi vers l'eau et les parcs des départements voisins
    emprise = iris.total_bounds + np.array([-2000, -2000, 2000, 2000])

    eau = lire_eau(emprise)
    cote = lire_cote()
    eau_union = eau.union_all()
    print(f"  eau : {len(eau)} surfaces d'au moins {C.EAU_MIN / 1e4:.0f} ha, {len(cote)} tronçons de rivage")
    car = lire_carreaux(iris, emprise)
    if len(car) == 0:
        raise RuntimeError(f"aucun carreau habité dans les IRIS du département {C.DEP} : vérifier les carreaux Filosofi et la projection {C.GRILLE}")
    d = gpd.sjoin_nearest(car[["geometry"]], eau[["geometry"]], distance_col="d").groupby(level=0).d.min()
    if len(cote):
        d = np.minimum(d, gpd.sjoin_nearest(car[["geometry"]], gpd.GeoDataFrame(geometry=cote), distance_col="d").groupby(level=0).d.min())
    car["dist_eau_m"] = d.round(0)
    xy, num = sous_points(car, eau_union)
    n_car = len(car)

    noeuds, g = reseau_pieton(emprise)
    rives = pd.concat([eau.boundary, cote], ignore_index=True)
    src_bleu = noeuds_proches(noeuds, rives, C.ACCES_MAX)
    print(f"  accès à l'eau : {len(src_bleu)} nœuds du réseau à moins de {C.ACCES_MAX} m d'une rive ou du rivage")
    for k, v in acces(xy, num, noeuds, distance_depuis(noeuds, g, src_bleu), n_car, "eau").items():
        car[k] = v

    osm, bdtopo = parcs_osm(), parcs_bdtopo(emprise)
    print(f"  parcs et jardins : {len(osm)} dans OpenStreetMap, {len(bdtopo)} dans la BD TOPO")
    parcs = pd.concat([osm, bdtopo], ignore_index=True)
    verts = espaces_verts(lire_forets(emprise, False), parcs)
    src_vert = noeuds_proches(noeuds, verts.boundary, 25)
    print(f"  parcs et forêts : {len(verts)} groupes, {len(src_vert)} nœuds d'entrée")
    for k, v in acces(xy, num, noeuds, distance_depuis(noeuds, g, src_vert), n_car, "vert").items():
        car[k] = v
    verts_pub = espaces_verts(lire_forets(emprise, True), parcs)
    src_pub = noeuds_proches(noeuds, verts_pub.boundary, 25)
    print(f"  variante forêts publiques et parcs : {len(verts_pub)} groupes, {len(src_pub)} nœuds d'entrée")
    car["pct_vert15_pub"] = acces(xy, num, noeuds, distance_depuis(noeuds, g, src_pub), n_car, "vert")["pct_vert15"]

    car["pct_bruit55"], car["pct_bruit55_agglo"], car["bruit_source"], car["pct_avions"] = bruit(xy, num, n_car)
    car["pct_lcz_chaud"] = zones_climatiques(xy, num, n_car, emprise)

    sortie = C.INTER / f"indicateurs_{C.DEP}.gpkg"
    car.to_file(sortie, layer="carreaux", driver="GPKG")
    iris.to_file(sortie, layer="iris", driver="GPKG")
    eau.to_file(sortie, layer="eau", driver="GPKG")
    verts.to_file(sortie, layer="parcs_forets", driver="GPKG")
    cols = ["dist_eau_m", "pct_eau15", "t_eau_min", "pct_vert15", "pct_vert10", "t_vert_min", "pct_vert15_pub", "pct_bruit55", "pct_bruit55_agglo", "pct_lcz_chaud"]
    print(car[cols].describe().round(1).to_string())
    print(car.bruit_source.value_counts().to_string())
    print(f"Étape 3 terminée en {time.time() - t0:.0f} s : {sortie}")


if __name__ == "__main__":
    main()
