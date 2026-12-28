# -*- coding: utf-8 -*-
"""MACD 12 26 9 — exemple d'indicateur pour l'onglet Graphique (modèle pour écrire ses propres indicateurs).

Règles d'un fichier d'indicateur :
- NOM : nom affiché dans le menu « ƒx Indicateurs »
- PANNEAU : "graphique" (tracé sur les bougies) ou "dessous" (panneau sous le graphique)
- calculer(bars) : bars = liste de bougies {"t", "o", "h", "l", "c"} de la plus ancienne à la plus récente ;
  renvoie une liste de courbes {"valeurs": [une valeur ou None par bougie], "couleur": "#rrggbb", "largeur": 1,
  "style": "ligne" ou "histogramme"}.
"""
NOM = "MACD 12 26 9"
PANNEAU = "dessous"


def _ema(vals, n):
    out, k, e = [], 2 / (n + 1), None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def calculer(bars):
    c = [b["c"] for b in bars]
    macd = [a - b for a, b in zip(_ema(c, 12), _ema(c, 26))]
    signal = _ema(macd, 9)
    hist = [m - s for m, s in zip(macd, signal)]
    debut = 26   # valeurs instables au début : non affichées
    masque = lambda L: [None if i < debut else v for i, v in enumerate(L)]
    return [{"valeurs": masque(hist), "style": "histogramme"},
            {"valeurs": masque(macd), "couleur": "#2962ff", "largeur": 2},
            {"valeurs": masque(signal), "couleur": "#ff6d00", "largeur": 1}]
