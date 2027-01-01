# -*- coding: utf-8 -*-
"""Canal de Donchian 20 (plus haut / plus bas sur 20 bougies, bleu) et canal de Keltner (EMA 20 ± 2 × ATR 10, violet).
Formules publiques. Repère de lecture, pas un conseil."""
NOM = "Canaux Donchian 20 + Keltner"
PANNEAU = "graphique"


def _ema(vals, n):
    out, k, e = [], 2 / (n + 1), None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def calculer(bars):
    n = len(bars)
    haut = [None if i < 19 else max(b["h"] for b in bars[i - 19:i + 1]) for i in range(n)]
    bas = [None if i < 19 else min(b["l"] for b in bars[i - 19:i + 1]) for i in range(n)]
    mil = [None if h is None else (h + b) / 2 for h, b in zip(haut, bas)]
    tr = [bars[0]["h"] - bars[0]["l"]] + [max(bars[i]["h"] - bars[i]["l"], abs(bars[i]["h"] - bars[i - 1]["c"]),
                                              abs(bars[i]["l"] - bars[i - 1]["c"])) for i in range(1, n)]
    atr = _ema(tr, 10)
    ema = _ema([b["c"] for b in bars], 20)
    kel_h = [None if i < 20 else ema[i] + 2 * atr[i] for i in range(n)]
    kel_b = [None if i < 20 else ema[i] - 2 * atr[i] for i in range(n)]
    return [{"valeurs": haut, "couleur": "#2962ff", "largeur": 1}, {"valeurs": bas, "couleur": "#2962ff", "largeur": 1},
            {"valeurs": mil, "couleur": "#90a4ae", "largeur": 1},
            {"valeurs": kel_h, "couleur": "#8e24aa", "largeur": 1}, {"valeurs": kel_b, "couleur": "#8e24aa", "largeur": 1}]
