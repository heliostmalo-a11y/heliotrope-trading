# -*- coding: utf-8 -*-
"""Squeeze Momentum (d'après LazyBear) — panneau sous le graphique.

Lecture :
- histogramme = momentum (régression linéaire 20 du prix vs le milieu du canal) ;
  vert vif = hausse qui accélère, vert foncé = hausse qui ralentit,
  rouge vif = baisse qui accélère, bordeaux = baisse qui ralentit (début de retournement possible) ;
- points sur la ligne zéro : noir = compression (Bollinger 20/2 dans Keltner 20/1,5 -> mouvement en préparation),
  gris = compression qui vient de se libérer, bleu = pas de compression.
- signal testé : achat quand l'histogramme est sous zéro et passe de rouge vif à bordeaux ;
  vente quand il est au-dessus de zéro et passe de vert vif à vert foncé.
"""
import math

NOM = "Squeeze Momentum (LazyBear)"
PANNEAU = "dessous"
LONG = 20      # période Bollinger / Keltner / régression
MULT_BB = 2.0
MULT_KC = 1.5


def _sma(v, n, i):
    return sum(v[i - n + 1:i + 1]) / n


def calculer(bars):
    n = len(bars)
    if n < 2 * LONG:
        return []
    c = [b["c"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, n)]
    ecart = [None] * n
    etat = [None] * n          # "on" compression, "off" libérée, "non" aucune
    for i in range(LONG - 1, n):
        m = _sma(c, LONG, i)
        sd = math.sqrt(sum((x - m) ** 2 for x in c[i - LONG + 1:i + 1]) / LONG)
        rng = _sma(tr, LONG, i)
        bb_h, bb_b = m + MULT_BB * sd, m - MULT_BB * sd
        kc_h, kc_b = m + MULT_KC * rng, m - MULT_KC * rng
        etat[i] = "on" if (bb_b > kc_b and bb_h < kc_h) else "off" if (bb_b < kc_b and bb_h > kc_h) else "non"
        milieu = ((max(h[i - LONG + 1:i + 1]) + min(l[i - LONG + 1:i + 1])) / 2 + m) / 2
        ecart[i] = c[i] - milieu
    val = [None] * n
    xs = list(range(LONG))
    mx = (LONG - 1) / 2
    sxx = sum((x - mx) ** 2 for x in xs)
    for i in range(2 * LONG - 2, n):
        ys = ecart[i - LONG + 1:i + 1]
        my = sum(ys) / LONG
        pente = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        val[i] = my + pente * (LONG - 1 - mx)
    couleurs = []
    for i, v in enumerate(val):
        p = val[i - 1] if i else None
        if v is None:
            couleurs.append(None)
        elif v >= 0:
            couleurs.append("#00c853" if p is None or v > p else "#00796b")
        else:
            couleurs.append("#ff1744" if p is None or v < p else "#880e4f")
    points = [None if e is None else 0 for e in etat]
    coul_pts = [None if e is None else {"on": "#000000", "off": "#9e9e9e", "non": "#2962ff"}[e] for e in etat]
    return [{"valeurs": val, "style": "histogramme", "couleurs": couleurs},
            {"valeurs": points, "style": "points", "couleurs": coul_pts}]
