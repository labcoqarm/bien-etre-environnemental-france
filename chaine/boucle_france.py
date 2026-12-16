# Étapes 1 à 4 pour toute la France (métropole et cinq départements d'outre-mer), données brutes supprimées après chaque département réussi

import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config as C

DEPARTEMENTS = [f"{i:02d}" for i in range(1, 96) if i != 20] + ["2A", "2B", "971", "972", "973", "974", "976"]
ETAPES = ["e1_telecharger.py", "e2_gee.py", "e3_indicateurs.py", "e4_agreger.py"]
JOURNAL = C.RESULTATS / "journal_boucle.txt"


def noter(texte):
    ligne = f"{time.strftime('%Y-%m-%d %H:%M')} {texte}"
    print(ligne)
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(ligne + "\n")


def taille(chemin):
    if chemin.is_file():
        return chemin.stat().st_size
    return sum(f.stat().st_size for f in chemin.rglob("*") if f.is_file())


def supprimer(c):
    # Windows bloque parfois un dossier un instant (indexation, antivirus) : seconde tentative après 5 s
    for f in [c] + (list(c.rglob("*")) if c.is_dir() else []):
        os.chmod(f, stat.S_IWRITE | stat.S_IREAD | (stat.S_IEXEC if f.is_dir() else 0))
    for essai in range(2):
        if c.is_dir():
            shutil.rmtree(c, ignore_errors=True)
        elif c.exists():
            c.unlink()
        if not c.exists():
            return
        time.sleep(5)


def nettoyer(dep):
    # ce qui ne sert plus une fois les étapes 3 et 4 faites ; les résultats intermédiaires restent
    code = dep.zfill(3)
    cibles = list(C.BRUT.glob(f"BDTOPO_*_D{code}_*"))
    cibles += list(C.BRUT.glob("lcz-*-2022-*.zip")) + [C.BRUT / "lcz"]
    cibles += [C.BRUT / f"cbs_cerema_{dep}.zip", C.BRUT / f"cbs_cerema_{dep}", C.BRUT / f"cbs_mgp_{dep}.zip"]
    cibles += list((C.INTER / "tuiles").glob(f"gee_200m_{dep}_tuile*.tif"))
    total = 0
    for c in cibles:
        if not c.exists():
            continue
        total += taille(c)
        supprimer(c)
        if c.exists():
            noter(f"{dep} : {c} n'a pas pu être supprimé (fichier ouvert ailleurs ?), à supprimer à la main")
    if total:
        noter(f"{dep} : {total / 1e9:.1f} Go de données brutes supprimés")


def recalcule(dep):
    # fait lors du dernier « tout » : raster de température présent et résultat par IRIS écrit après lui
    t, i = C.INTER / f"gee_200m_{dep}.tif", C.INTER / f"iris_{dep}.gpkg"
    return t.exists() and i.exists() and i.stat().st_mtime > t.stat().st_mtime


def main():
    if "EE_PROJECT" not in os.environ:
        raise RuntimeError("EE_PROJECT n'est pas défini : taper d'abord set EE_PROJECT=nom-de-votre-projet-earth-engine")
    # arguments : tout (tout recalculer), reprendre (finir un « tout » interrompu), ou une liste de départements
    if sys.argv[1:] == ["tout"]:
        a_faire = DEPARTEMENTS
    elif sys.argv[1:] == ["reprendre"]:
        a_faire = [d for d in DEPARTEMENTS if not recalcule(d)]
    else:
        a_faire = sys.argv[1:] or [d for d in DEPARTEMENTS if not (C.INTER / f"iris_{d}.gpkg").exists()]
    noter(f"début : {len(a_faire)} départements à calculer sur {len(DEPARTEMENTS)}")
    echecs = []
    for d in DEPARTEMENTS:
        if d not in a_faire:
            nettoyer(d)
    for d in a_faire:
        t0 = time.time()
        env = os.environ | {"IBE_DEP": d, "PYTHONIOENCODING": "utf-8"}
        ok = True
        for e in ETAPES:
            # sortie affichée et copiée dans resultats/sorties, pour retrouver la cause d'une erreur
            log = C.RESULTATS / "sorties" / f"{d}_{e[:2]}.txt"
            log.parent.mkdir(exist_ok=True)
            with open(log, "w", encoding="utf-8") as f:
                p = subprocess.Popen([sys.executable, "-u", str(Path(__file__).parent / e)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                for ligne in p.stdout:
                    print(ligne, end="")
                    f.write(ligne)
                p.wait()
            if p.returncode != 0:
                noter(f"{d} : ERREUR à l'étape {e}, données gardées, détail dans {log.name}, département suivant")
                ok = False
                echecs.append(d)
                break
        if ok:
            noter(f"{d} : terminé en {(time.time() - t0) / 60:.0f} min")
            nettoyer(d)
    # même critère que reprendre : un ancien iris_XX.gpkg sans raster récent ne compte pas comme fait
    restants = [d for d in DEPARTEMENTS if not recalcule(d)]
    noter(f"fin : {len(DEPARTEMENTS) - len(restants)} départements à jour, en erreur ce passage : {' '.join(echecs) or 'aucun'}, à reprendre : {' '.join(restants) or 'aucun'}")


if __name__ == "__main__":
    main()
