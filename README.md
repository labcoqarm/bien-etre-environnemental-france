# Indice de bien-être environnemental potentiel, France entière

Ce projet calcule, pour chaque quartier habité de France (IRIS) et chaque carreau habité de 200 m, un indice de bien-être environnemental potentiel : proximité de l'eau, accès à pied aux parcs et aux forêts, calme et fraîcheur. Il reprend la méthode d'un mémoire de géomatique sur le canton de Genève (De Franchi, 2026) et l'étend aux 96 départements de la métropole et aux 5 départements d'outre-mer, avec des données nationales ouvertes.

L'indice est « potentiel » parce qu'il décrit l'environnement autour du logement ; il ne dit rien de l'usage qu'en font les habitants ni de leur ressenti.

Projet personnel, décembre 2026.

## Résultats du calcul de décembre 2026

L'indice couvre 49 249 IRIS habités, soit 64,7 millions d'habitants. En métropole, sa moyenne pondérée par la population est de 64,1 sur 100.

Les Bouches-du-Rhône ont la moyenne départementale la plus basse (53,2), suivies du Vaucluse (54,2), du Rhône (54,9), des Pyrénées-Orientales (55,7) et du Val-d'Oise (56,7) ; Paris est à 57,3. En haut du classement, la Creuse (79,7) a trois points d'avance sur la Corrèze (76,7), devant l'Ariège (76,0), la Lozère et les Vosges (75,6).

L'eau manque plus souvent que le reste : c'est la dimension la plus faible dans 56,6 % des IRIS de métropole, loin devant le confort (26,0 %) et la végétation (17,5 %).

Entre IRIS de métropole, la corrélation de rang entre l'indice et le niveau de vie est de -0,07. L'écart se concentre en bas de l'échelle : classés selon le niveau de vie de leur IRIS, les 10 % d'habitants les plus modestes ont un indice moyen de 59,4, et les neuf autres déciles sont entre 63,2 (les plus aisés) et 65,8 (le quatrième).

Changer les choix de calcul bouge peu le classement des IRIS. Sur neuf variantes, la corrélation de rang avec l'indice principal va de 0,85 (forêts publiques et parcs seulement) à 0,999 (cartes de bruit de la Métropole de Lyon en plus), et le détail est dans `resultats/sensibilite.csv`.

Chaque département d'outre-mer est normalisé à part : un indice de 70 à La Réunion et un indice de 70 dans la Creuse ne se comparent pas.

## Indicateurs

| Dimension | Indicateur | Sens | Source |
|---|---|---|---|
| Eau | distance du carreau à l'eau ou à la mer | plus court, mieux | BD TOPO (surfaces d'eau d'au moins 1 ha, rivage) |
| Eau | part du carreau à moins de 15 min à pied d'une rive | plus haut, mieux | BD TOPO, réseau piéton |
| Végétation | part végétalisée du carreau (cultures exclues) | plus haut, mieux | ESA WorldCover 2021 |
| Végétation | part du carreau à moins de 15 min à pied d'un parc ou d'une forêt | plus haut, mieux | OpenStreetMap et BD TOPO (parcs, squares, jardins publics), BD TOPO (forêts) |
| Confort | part du carreau exposée à 55 dB Lden ou plus (routes, voies ferrées, aérodromes) | plus bas, mieux | Cerema, DRIEAT pour la Métropole du Grand Paris, plans d'exposition au bruit |
| Confort | température de surface d'été | plus bas, mieux | Landsat 8 et 9, 2020-2025, avec replis (voir plus bas) |

Là où Landsat 2020-2025 n'a aucune image exploitable (nuages, bande sans données le long du méridien de Greenwich), la température vient d'un repli : Landsat 2016-2025 avec plus d'images acceptées, puis MODIS à 1 km. La quatrième bande des rasters de l'étape 2 indique la source de chaque carreau.

Les temps de marche sont calculés sur le réseau des tronçons de la BD TOPO (autoroutes et bretelles exclues), à 5 km/h, depuis 16 points par carreau. Les parcs et forêts distants de moins de 100 m sont regroupés, et seuls les groupes d'au moins 5 ha comptent.

Chaque indicateur est ramené entre 0 et 1 après écrêtage aux 1er et 99e centiles, orienté pour que 1 soit favorable. Les trois dimensions sont des moyennes de leurs indicateurs, et l'indice est la moyenne des trois dimensions, sur 100. Les indicateurs des carreaux sont agrégés par IRIS en pondérant par les habitants.

## Différences avec le mémoire

| Mémoire (Genève) | Ici (France) |
|---|---|
| Température physiologique équivalente (PET) à 14 h | température de surface Landsat, médiane des étés 2020-2025 (année entière à La Réunion et à Mayotte, trop nuageuses en été) |
| Bruit routier diurne | bruit Lden des routes et voies ferrées (Cerema) et zones A, B et C des plans d'exposition au bruit des aérodromes |
| Cartographie des milieux et cadastre forestier | ESA WorldCover 2021 à 10 m |
| Isochrones sous QGIS | plus courts chemins sur le réseau piéton (Dijkstra) |
| Normalisation min-max | min-max après écrêtage aux 1er et 99e centiles (le min-max simple reste une variante) |
| 475 sous-secteurs statistiques | carreaux habités de 200 m de l'Insee, restitués par IRIS |

## La carte

La carte interactive est en ligne : https://labcoqarm.github.io/bien-etre-environnemental-france/. Elle affiche l'indice et ses indicateurs par commune, par IRIS puis par carreau en zoomant.

Les tuiles (environ 110 Mo) ne sont pas sur la branche `main`. `outils/publier_carte.py` les publie avec la page sur la branche `gh-pages`, en remplaçant la version précédente pour que les anciennes tuiles ne s'accumulent pas. Pour ouvrir la carte en local :

```
python outils\donnees_carte.py
python outils\serveur_carte.py
```

puis ouvrir `http://localhost:8000` dans un navigateur. Le serveur fourni gère les requêtes partielles dont les fichiers PMTiles ont besoin, ce que `python -m http.server` ne fait pas.

## Relancer la chaîne de calcul

La chaîne est en Python (geopandas, rasterio, scipy, earthengine-api). L'étape 2 demande un projet Google Earth Engine.

```
set EE_PROJECT=nom-de-votre-projet-earth-engine
python chaine\boucle_france.py
python chaine\e5_indice.py
```

`boucle_france.py` enchaîne les étapes 1 à 4 département par département et supprime les données brutes après chaque département réussi. Un département seul se calcule avec `set IBE_DEP=34` puis les scripts `e1` à `e4`. La France entière a demandé environ 35 heures de calcul.

`chaine/config.py` réunit les dossiers, les seuils et les adresses des sources. Les scripts suivent l'ordre de leurs numéros : `e1_telecharger.py` télécharge les données d'un département, `e2_gee.py` calcule la végétation et la température de surface sur la grille de 200 m avec Earth Engine, `e3_indicateurs.py` produit les indicateurs par carreau (eau, parcs et forêts, bruit), `e4_agreger.py` les agrège par IRIS et `e5_indice.py` normalise, calcule l'indice, ses variantes et l'analyse d'équité. Dans `outils/`, `donnees_carte.py` prépare les fichiers de la carte, `serveur_carte.py` la sert en local et `publier_carte.py` la publie sur la branche `gh-pages`.

Les résultats complets par carreau (environ 1 Go) ne sont pas dans le dépôt ; ceux par IRIS sont dans `resultats/ibe_iris.csv`.

## Limites

Les cartes de bruit stratégiques ne couvrent que les grandes infrastructures : routes de plus de 3 millions de véhicules par an, grandes voies ferrées et aérodromes. Le bruit des petites rues manque donc, comme celui des autoroutes concédées, que les cartes du Cerema laissent de côté. La température est celle de la surface du sol et des toits vue par Landsat, qui diffère de la température de l'air.

La population vient des carreaux Filosofi 2021 et compte les personnes des ménages fiscaux, en général un peu moins nombreuses que la population légale. Sous 11 ménages, l'Insee répartit les valeurs d'un groupe de carreaux voisins au prorata de leur population, d'où des effectifs à décimale : l'IRIS de Minerve a 99,5 habitants, arrondis à 100 sur la carte. En Guadeloupe, en Guyane et à Mayotte, où l'Insee ne publie pas de carreaux, la population légale de chaque commune est répartie sur les logements de la BD TOPO, et l'analyse d'équité n'y est pas faite faute de revenus.

Les parcs viennent d'OpenStreetMap et de la BD TOPO, où les petits jardins de quartier sont inégalement recensés d'une ville à l'autre.

## Sources et licences

- De Franchi, A. (2026). Construction d'un indice spatial de bien-être environnemental potentiel dans le canton de Genève : accessibilité aux espaces bleus et verts, bruit routier et contrainte thermique. Mémoire de certificat complémentaire en géomatique, Université de Genève. https://ise.unige.ch/geomrapport/rapports/DEFRANCHI-Anastasia-Memoire-Geomatique-IBE.pdf
- Insee, Filosofi 2021, carreaux de 200 m, et populations légales des communes (via geo.api.gouv.fr), Licence Ouverte 2.0.
- IGN, CONTOURS-IRIS 2026, BD TOPO et fond Plan IGN, Licence Ouverte 2.0.
- Cerema, cartes de bruit stratégiques des réseaux routiers et ferroviaires non concédés (2022) et zones climatiques locales, Licence Ouverte 2.0.
- DRIEAT Île-de-France, cartes de bruit stratégiques des grandes infrastructures dans la Métropole du Grand Paris (2022), via data.gouv.fr, Licence Ouverte 2.0.
- DGAC, plans d'exposition au bruit des aérodromes, via la Géoplateforme de l'IGN (licence non précisée).
- Métropole de Lyon, cartes de bruit de l'agglomération 2022 (variante de sensibilité), Licence Ouverte 2.0.
- ESA WorldCover 2021 v200, licence CC BY 4.0.
- USGS, Landsat 8 et 9 Collection 2 niveau 2, domaine public, et NASA, MODIS MOD11A2 v6.1, domaine public.
- OpenStreetMap, parcs et jardins, licence ODbL, © les contributeurs d'OpenStreetMap.
- MapLibre GL JS et PMTiles (licences BSD).
