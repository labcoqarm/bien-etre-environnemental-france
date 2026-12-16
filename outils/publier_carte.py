# Publie la carte (page, seuils et tuiles) sur la branche gh-pages du dépôt, en remplaçant la version précédente

import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

CARTE = Path(__file__).parent / "carte"
FICHIERS = ["index.html", "stats.json", "departements.pmtiles", "communes.pmtiles", "iris.pmtiles", "carreaux.pmtiles"]


def git(*args, dossier):
    subprocess.run(["git", *args], cwd=dossier, check=True)


def main():
    depot = Path(__file__).parent.parent
    adresse = subprocess.run(["git", "remote", "get-url", "origin"], cwd=depot, check=True, capture_output=True, text=True).stdout.strip()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for f in FICHIERS:
            shutil.copy2(CARTE / f, tmp)
        # fichier vide : GitHub Pages sert les fichiers tels quels, sans passer par Jekyll
        (Path(tmp) / ".nojekyll").touch()
        git("init", "-b", "gh-pages", dossier=tmp)
        git("add", ".", dossier=tmp)
        git("commit", "-m", f"Carte du {date.today():%d/%m/%Y}", dossier=tmp)
        # historique d'un seul commit : les anciennes tuiles ne s'accumulent pas sur GitHub
        git("push", "--force", adresse, "gh-pages", dossier=tmp)
    taille = sum((CARTE / f).stat().st_size for f in FICHIERS) / 1e6
    print(f"carte publiée sur la branche gh-pages : {len(FICHIERS)} fichiers, {taille:.0f} Mo")


if __name__ == "__main__":
    main()
