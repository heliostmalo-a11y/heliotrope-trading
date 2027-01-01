# -*- coding: utf-8 -*-
"""Ichimoku (9, 26, 52) — formule publique. Tenkan (bleu), Kijun (rouge), Senkou A et B (vert / orange).
Les Senkou sont tracés à leur place de calcul (sans décalage vers l'avenir : le graphique n'a pas de bougies futures).
Repère de lecture, pas un conseil."""
NOM = "Ichimoku 9 26 52"
PANNEAU = "graphique"


def _milieu(bars, n):
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            out.append(None)
        else:
            f = bars[i + 1 - n:i + 1]
            out.append((max(b["h"] for b in f) + min(b["l"] for b in f)) / 2)
    return out


def calculer(bars):
    tenkan, kijun, b52 = _milieu(bars, 9), _milieu(bars, 26), _milieu(bars, 52)
    sen_a = [None if t is None or k is None else (t + k) / 2 for t, k in zip(tenkan, kijun)]
    return [{"valeurs": tenkan, "couleur": "#2962ff", "largeur": 1},
            {"valeurs": kijun, "couleur": "#ef5350", "largeur": 1},
            {"valeurs": sen_a, "couleur": "#26a65b", "largeur": 1},
            {"valeurs": b52, "couleur": "#ff9800", "largeur": 1}]
