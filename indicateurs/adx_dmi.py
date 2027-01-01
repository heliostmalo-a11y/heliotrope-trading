# -*- coding: utf-8 -*-
"""ADX / DMI 14 (Wilder) — formule publique. ADX (noir) = force de la tendance, +DI (vert), -DI (rouge). Repère de lecture, pas un conseil."""
NOM = "ADX DMI 14"
PANNEAU = "dessous"
N = 14


def _lisser(vals):
    """Lissage de Wilder : somme glissante (premier point = somme des N premières valeurs)."""
    out, s = [None] * len(vals), None
    for i, v in enumerate(vals):
        if i < N:
            continue
        s = sum(vals[1:N + 1]) if i == N else s - s / N + v
        out[i] = s
    return out


def calculer(bars):
    n = len(bars)
    tr, pdm, mdm = [0.0] * n, [0.0] * n, [0.0] * n
    for i in range(1, n):
        h, l, hp, lp, cp = bars[i]["h"], bars[i]["l"], bars[i - 1]["h"], bars[i - 1]["l"], bars[i - 1]["c"]
        tr[i] = max(h - l, abs(h - cp), abs(l - cp))
        haut, bas = h - hp, lp - l
        pdm[i] = haut if haut > bas and haut > 0 else 0.0
        mdm[i] = bas if bas > haut and bas > 0 else 0.0
    tr_l, p_l, m_l = _lisser(tr), _lisser(pdm), _lisser(mdm)
    pdi = [None if t is None or t == 0 else 100 * p / t for p, t in zip(p_l, tr_l)]
    mdi = [None if t is None or t == 0 else 100 * m / t for m, t in zip(m_l, tr_l)]
    dx = [None if p is None or m is None or p + m == 0 else 100 * abs(p - m) / (p + m) for p, m in zip(pdi, mdi)]
    adx, prec = [None] * n, None
    valides = [i for i, v in enumerate(dx) if v is not None]
    if len(valides) >= N:
        d0 = valides[N - 1]
        prec = sum(dx[i] for i in valides[:N]) / N
        adx[d0] = prec
        for i in range(d0 + 1, n):
            if dx[i] is None:
                continue
            prec = (prec * (N - 1) + dx[i]) / N
            adx[i] = prec
    return [{"valeurs": adx, "couleur": "#212121", "largeur": 2},
            {"valeurs": pdi, "couleur": "#26a65b", "largeur": 1},
            {"valeurs": mdi, "couleur": "#ef5350", "largeur": 1}]
