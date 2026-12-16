# Paramètres de la chaîne : dossiers, département traité, seuils de calcul

import os
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
BRUT = RACINE / "donnees" / "brut"
INTER = RACINE / "donnees" / "intermediaire"
RESULTATS = RACINE / "resultats"

# département traité, choisi avec "set IBE_DEP=34" (69 par défaut)
DEP = os.environ.get("IBE_DEP", "69")

# outre-mer : projection locale de l'IGN (aussi celle des carreaux de l'Insee) et zone des contours IRIS
OUTREMER = {"971": ("EPSG:5490", "GLP"), "972": ("EPSG:5490", "MTQ"), "973": ("EPSG:2972", "GUF"), "974": ("EPSG:2975", "REU"), "976": ("EPSG:4471", "MYT")}
CRS = OUTREMER[DEP][0] if DEP in OUTREMER else "EPSG:2154"
ZONE_IRIS = OUTREMER[DEP][1] if DEP in OUTREMER else "FXX"
# sans carreaux Filosofi (Guadeloupe, Guyane, Mayotte) : population légale des communes répartie sur les logements de la BD TOPO
SANS_FILOSOFI = ["971", "973", "976"]
# mois retenus pour la température de surface : l'été austral de La Réunion et de Mayotte est la saison des pluies, trop nuageuse, d'où l'année entière
MOIS_ETE = (1, 12) if DEP in ("974", "976") else (6, 8)
# côté des tuiles Earth Engine (10 km outre-mer, 20 km ailleurs, réglable avec set IBE_TUILE) : les médianes de centaines d'images saturent sa mémoire
TUILE_GEE = int(os.environ.get("IBE_TUILE", 10000 if DEP in OUTREMER else 20000))


def grille(dep):
    # carreaux de 200 m : Lambert européen (EPSG:3035) en métropole, projection locale outre-mer, comme l'Insee
    return int(OUTREMER[dep][0][5:]) if dep in OUTREMER else 3035


GRILLE = grille(DEP)


def iris_gpkg():
    # contours IRIS de la zone traitée : métropole ou un département d'outre-mer
    return next(p for p in BRUT.rglob("iris.gpkg") if f"_{ZONE_IRIS}_" in str(p))


# marche à 5 km/h : 15 minutes = 1 250 m
VITESSE_MARCHE = 5000 / 60
MINUTES = 15
PORTEE = VITESSE_MARCHE * MINUTES
# variante plus courte (perspective du mémoire) et plafond du temps de marche minimal
MINUTES_COURT = 10
MINUTES_MAX = 30

# taille des carreaux pour les parts accessibles (m)
CARREAU = 50
# longueur maximale d'un tronçon du graphe piéton (m)
PAS_RESEAU = 50
# un nœud du réseau à moins de 50 m d'une rive sert d'accès à l'eau
ACCES_MAX = 50
# surfaces d'eau retenues (m²) : on écarte les mares et bassins
EAU_MIN = 10000
# parcs et forêts distants de moins de 100 m regroupés (tampon de 50 m)
TAMPON_GROUPE = 50
# bruit : seuil Lden (dB) au-delà duquel une surface est comptée comme exposée
LDEN_SEUIL = 55

# population des carreaux de 200 m (Insee, Filosofi 2021)
FILOSOFI = "https://www.insee.fr/fr/statistiques/fichier/8735162/Filosofi2021_carreaux_200m_csv.zip"

# zones climatiques locales sujettes à la surchauffe (Cerema) : bâti compact, grands bâtiments bas, industrie
LCZ_CHAUDES = ["1", "2", "3", "8", "10"]
# écrêtage des valeurs extrêmes avant le min-max (centiles)
ECRETAGE = (1, 99)

# Géoplateforme de l'IGN
GPF = "https://data.geopf.fr/telechargement/resource"
WFS = "https://data.geopf.fr/wfs/ows"
WMSV = "https://data.geopf.fr/wms-v/ows"
# jeux data.gouv du Cerema : cartes de bruit par département, zones climatiques locales
DATAGOUV = "https://www.data.gouv.fr/api/1/datasets"
CBS_CEREMA = "cartes-de-bruit-strategiques-des-reseaux-routiers-et-ferroviaires-non-concedes-directive-europeenne-2002-49-ce"
LCZ_CEREMA = "6641c562e5acdb35c0e6051d"
# serveurs Overpass essayés dans l'ordre : le principal renvoie parfois une erreur 502 ou 504 quand il est surchargé
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
ENTETES = {"User-Agent": "ibe-france/1 (projet personnel)"}

# Métropole du Grand Paris, absente des archives du Cerema : cartes des grandes infrastructures publiées par la DRIEAT (data.gouv), même format
ATOM_MGP = "https://atom.geo-ide.developpement-durable.gouv.fr/atomArchive/GetResource?id=fr-120066022-orphan-{}&dataType=datasetAggregate"
BRUIT_MGP = {
    "75": "63989501-bf01-4322-b948-5cd1b8b03e05",
    "92": "9fefedd4-54ef-4693-9e99-ef08280ef134",
    "93": "a87ab20c-d686-4b3a-af87-49b97a8a1f6f",
    "94": "142e9f08-6a20-4cd8-946f-14a9825d54d6",
    "91": "41c9a524-ed75-49f0-8fce-5ff4322d6e02",
    "95": "b5ed8b99-04a5-4cad-82c4-f292cdbe3d70",
}

# carte de bruit complète de l'agglomération de Lyon (variante bruit_agglo)
BRUIT_LYON = {
    "route": "https://download.data.grandlyon.com/files/grandlyon/imagerie/noi2022/ROUTE2022/GL_Rte_Lden.zip",
    "fer": "https://download.data.grandlyon.com/files/grandlyon/imagerie/noi2022/FER2022/GL_Fer_Lden.zip",
    "air": "https://data.grandlyon.com/geoserver/metropole-de-lyon/ows?SERVICE=WFS&VERSION=2.0.0&request=GetFeature&typename=metropole-de-lyon:noi_carto_bruit.noiaerien2022_lden&outputFormat=shape-zip&SRSNAME=EPSG:2154",
}

for _d in (BRUT, INTER, RESULTATS):
    _d.mkdir(parents=True, exist_ok=True)
