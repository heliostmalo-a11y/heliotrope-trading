# -*- coding: utf-8 -*-
"""Supertrend (ATR 10, facteur 3) — suiveur de tendance classique, formule publique (ATR de Wilder).
Vert sous les bougies en tendance haussière, rouge au-dessus en tendance baissière. Repère de lecture, pas un conseil."""
NOM = "Supertrend 10 3"
PANNEAU = "graphique"
PERIODE = 10
FACTEUR = 3.0


def calculer(bars):
    n = len(bars)
    atr, prec, trs = [None] * n, None, []
    for i, b in enumerate(bars):
        tr = b["h"] - b["l"] if prec is None else max(b["h"] - b["l"], abs(b["h"] - prec), abs(b["l"] - prec))
        prec = b["c"]
        trs.append(tr)
        if i + 1 == PERIODE:
            atr[i] = sum(trs) / PERIODE
        elif i + 1 > PERIODE:
            atr[i] = (atr[i - 1] * (PERIODE - 1) + tr) / PERIODE
    haut_f = bas_f = None
    tendance = 1
    hausse, baisse = [None] * n, [None] * n
    for i, b in enumerate(bars):
        if atr[i] is None:
            continue
        mil = (b["h"] + b["l"]) / 2
        haut, bas = mil + FACTEUR * atr[i], mil - FACTEUR * atr[i]
        c_prec = bars[i - 1]["c"]
        haut_f = haut if (haut_f is None or haut < haut_f or c_prec > haut_f) else haut_f
        bas_f = bas if (bas_f is None or bas > bas_f or c_prec < bas_f) else bas_f
        if tendance == 1 and b["c"] < bas_f:
            tendance = -1
        elif tendance == -1 and b["c"] > haut_f:
            tendance = 1
        if tendance == 1:
            hausse[i] = bas_f
        else:
            baisse[i] = haut_f
    return [{"valeurs": hausse, "couleur": "#26a65b", "largeur": 2}, {"valeurs": baisse, "couleur": "#ef5350", "largeur": 2}]
