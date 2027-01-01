# -*- coding: utf-8 -*-
"""Copie les licences des composants embarqués dans l'installateur (arrêt si l'une manque)."""
import importlib.metadata as md
import pathlib
import shutil
import sys

PAQUETS = ("pillow", "pypdf", "pycryptodome", "certifi", "pyinstaller")


def main(sortie):
    sortie = pathlib.Path(sortie)
    shutil.copy(pathlib.Path(sys.base_prefix) / "LICENSE.txt", sortie / "Python.txt")
    shutil.copy(pathlib.Path(sys.base_prefix) / "tcl" / "tk8.6" / "license.terms", sortie / "Tcl-Tk.txt")
    for paquet in PAQUETS:
        dist = md.distribution(paquet)
        textes = [f for f in dist.files if f.name.upper().startswith(("LICENSE", "COPYING"))]
        if not textes:
            raise SystemExit("licence introuvable : %s" % paquet)
        shutil.copy(dist.locate_file(textes[0]), sortie / ("%s-%s.txt" % (paquet, dist.version)))
    # OpenSSL 3 (fourni avec Python) est sous licence Apache 2.0.
    apache = [f for f in md.distribution("cryptography").files if f.name == "LICENSE.APACHE"]
    shutil.copy(md.distribution("cryptography").locate_file(apache[0]), sortie / "OpenSSL-Apache-2.0.txt")


if __name__ == "__main__":
    main(sys.argv[1])
