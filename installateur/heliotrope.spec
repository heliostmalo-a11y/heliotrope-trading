# -*- mode: python ; coding: utf-8 -*-
import ast
import glob
import os

ICI = SPECPATH
DEPOT = os.path.dirname(ICI)


def modules_importes(chemin):
    """Modules utilisés par un fichier que PyInstaller n'analyse pas (il est lu à l'exécution)."""
    with open(chemin, encoding="utf-8") as f:
        arbre = ast.parse(f.read())
    noms = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.Import):
            noms.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            noms.add(n.module)
            noms.update("%s.%s" % (n.module, a.name) for a in n.names if n.module in ("tkinter", "PIL"))
    return noms


# yfinance reste facultatif : sans lui, le logiciel lit Yahoo directement.
EXCLUS = ["yfinance", "numpy", "pandas", "scipy", "matplotlib", "cryptography", "cffi", "defusedxml", "pytest",
          "setuptools", "pip"]
sources = [os.path.join(DEPOT, "calculateur_turbos.pyw")] + glob.glob(os.path.join(DEPOT, "indicateurs", "*.py"))
# pycryptodome : lecture des fiches PDF protégées par pypdf.
caches = ["Crypto.Cipher.AES", "Crypto.Cipher.ARC4", "Crypto.Util.Padding"] + sorted(set().union(*map(modules_importes, sources)) - set(EXCLUS))

a = Analysis([os.path.join(ICI, "lanceur.py")], hiddenimports=caches, excludes=EXCLUS)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="HeliotropeTrading", console=False, upx=False,
          icon=os.path.join(DEPOT, "icone_trading.ico"), version=os.path.join(ICI, "version_exe.txt"))
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="HeliotropeTrading")
