# -*- coding: utf-8 -*-
"""Lance calculateur_turbos.pyw, posé à côté de l'exécutable, avec le Python embarqué.

Le programme reste un fichier lisible : il retrouve ainsi son numéro de version,
ses icônes et son dossier « indicateurs » exactement comme depuis le dépôt.
"""
import os
import runpy
import sys

PROGRAMME = "calculateur_turbos.pyw"


def ajouter_certificats():
    """Un Windows neuf n'a pas encore tous les certificats racine : sans cette liste, des cours sont refusés.

    Elle complète le magasin de Windows, elle ne le remplace pas.
    """
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())


def main():
    ajouter_certificats()
    racine = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    chemin = os.path.join(racine, PROGRAMME)
    if not os.path.isfile(chemin):
        from tkinter import Tk, messagebox
        Tk().withdraw()
        messagebox.showerror("Héliotrope Trading Marché", "Fichier manquant :\n%s\n\nRéinstallez le logiciel." % chemin)
        sys.exit(1)
    runpy.run_path(chemin, run_name="__main__")


if __name__ == "__main__":
    main()
