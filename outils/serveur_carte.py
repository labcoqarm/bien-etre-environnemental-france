# Serveur local de la carte : comme python -m http.server, avec les requêtes partielles (Range) dont les PMTiles ont besoin
import re
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent / "carte"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000


class Gestionnaire(SimpleHTTPRequestHandler):
    def send_head(self):
        plage = self.headers.get("Range")
        chemin = Path(self.translate_path(self.path))
        if not plage or not chemin.is_file():
            return super().send_head()
        taille = chemin.stat().st_size
        a, b = re.match(r"bytes=(\d*)-(\d*)", plage).groups()
        # "bytes=-N" demande les N derniers octets
        debut = int(a) if a else taille - int(b)
        fin = min(int(b), taille - 1) if a and b else taille - 1
        f = open(chemin, "rb")
        f.seek(debut)
        self.longueur = fin - debut + 1
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(chemin)))
        self.send_header("Content-Range", f"bytes {debut}-{fin}/{taille}")
        self.send_header("Content-Length", str(self.longueur))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        return f

    def copyfile(self, source, sortie):
        if not hasattr(self, "longueur"):
            return super().copyfile(source, sortie)
        sortie.write(source.read(self.longueur))
        del self.longueur


print(f"Carte sur http://localhost:{PORT} (Ctrl+C pour arrêter)")
ThreadingHTTPServer(("", PORT), partial(Gestionnaire, directory=str(DOSSIER))).serve_forever()
