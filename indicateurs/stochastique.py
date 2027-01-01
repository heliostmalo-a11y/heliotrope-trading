# -*- coding: utf-8 -*-
"""Stochastique 14, 3, 3 — formule publique. %K (bleu) et %D (orange), zones 80 / 20. Repère de lecture, pas un conseil."""
NOM = "Stochastique 14 3 3"
PANNEAU = "dessous"
NIVEAUX = [80, 20]
BORNES = (0, 100)


def _sma(vals, n):
    out = []
    for i in range(len(vals)):
        f = vals[i + 1 - n:i + 1] if i + 1 >= n else []
        out.append(sum(f) / n if len(f) == n and None not in f else None)
    return out


def calculer(bars):
    brut = []
    for i in range(len(bars)):
        if i < 13:
            brut.append(None)
            continue
        f = bars[i - 13:i + 1]
        h, b = max(x["h"] for x in f), min(x["l"] for x in f)
        brut.append(100 * (bars[i]["c"] - b) / (h - b) if h > b else 50.0)
    k = _sma(brut, 3)
    d = _sma(k, 3)
    return [{"valeurs": k, "couleur": "#2962ff", "largeur": 1}, {"valeurs": d, "couleur": "#ff6d00", "largeur": 1}]


