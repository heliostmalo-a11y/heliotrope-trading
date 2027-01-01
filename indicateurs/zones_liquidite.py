# -*- coding: utf-8 -*-
"""Zones de liquidité (Smart Liquidity Zones PRO) — traduction Python d'un script Pine.

Script d'origine : « Smart Liquidity Zones PRO », © JustinNorok, licence Mozilla Public License 2.0
(https://mozilla.org/MPL/2.0/). Ce fichier en est une traduction : il reste sous MPL 2.0.

Ce qu'il trace sur le graphique :
- zones de liquidité côté acheteurs (rouge, au-dessus d'un sommet) et côté vendeurs (verte, sous un creux) ;
- EQH / EQL : deux sommets (ou creux) presque égaux ;
- « SSL SWEEP » / « BSL SWEEP » : la mèche perce le dernier creux (sommet) puis la clôture revient dedans ;
- « BULLISH BOS » / « BEARISH BOS » : la clôture franchit le dernier sommet (creux) ;
- BUY / SELL : un sweep suivi d'une bougie de la bonne couleur.
Ce sont des repères de lecture, pas des conseils d'investissement : aucun gain n'est garanti.
"""
NOM = "Zones de liquidité"
PANNEAU = "graphique"

LONGUEUR_PIVOT = 5        # « Swing Length »
PROLONGEMENT = 30         # « Zone Extension » : bougies de prolongement à droite
ZONES_MAX = 30            # « Maximum Zones » par côté
EPAISSEUR_ATR = 0.15      # « Zone Thickness (ATR) »
TOLERANCE_EQ_ATR = 0.10   # « Equal High/Low Tolerance (ATR) »
PERIODE_ATR = 14

ROUGE, VERT, BLEU, ORANGE = "#ef5350", "#26a65b", "#2962ff", "#ff9800"


def _atr(bars, n):
    """ATR de Wilder (lissage RMA), comme ta.atr ; None tant que la période n'est pas atteinte."""
    out, prec, moy = [], None, None
    trs = []
    for i, b in enumerate(bars):
        tr = b["h"] - b["l"] if prec is None else max(b["h"] - b["l"], abs(b["h"] - prec), abs(b["l"] - prec))
        prec = b["c"]
        trs.append(tr)
        if i + 1 < n:
            out.append(None)
        elif i + 1 == n:
            moy = sum(trs) / n
            out.append(moy)
        else:
            moy = (moy * (n - 1) + tr) / n
            out.append(moy)
    return out


def _pivot(bars, i, cle, haut, n):
    """Vrai si la bougie i est le plus haut (haut=True) ou le plus bas de la fenêtre [i-n, i+n]."""
    fen = [b[cle] for b in bars[i - n:i + n + 1]]
    return bars[i][cle] == (max(fen) if haut else min(fen))


def calculer(bars):
    n = LONGUEUR_PIVOT
    atr = _atr(bars, PERIODE_ATR)
    zones_h, zones_b, zones, marques = [], [], [], []
    dern_haut = dern_bas = None
    haut_perce = bas_perce = False
    for t, b in enumerate(bars):
        prec_haut, prec_bas = dern_haut, dern_bas
        i = t - n   # un pivot n'est connu que n bougies après
        if i >= n and atr[i] is not None:
            ep = atr[i] * EPAISSEUR_ATR
            if _pivot(bars, i, "h", True, n):
                ph = bars[i]["h"]
                z = {"i0": i, "i1": t + PROLONGEMENT, "haut": ph + ep, "bas": ph, "couleur": ROUGE, "texte": "BUY-SIDE LIQUIDITY"}
                zones_h.append(z)
                zones.append(z)
                if len(zones_h) > ZONES_MAX:
                    zones.remove(zones_h.pop(0))
                if dern_haut is not None and abs(ph - dern_haut) <= atr[i] * TOLERANCE_EQ_ATR:
                    marques.append({"i": i, "prix": ph, "texte": "EQH", "couleur": ROUGE, "dessus": True})
                dern_haut, haut_perce = ph, False
            if _pivot(bars, i, "l", False, n):
                pl = bars[i]["l"]
                z = {"i0": i, "i1": t + PROLONGEMENT, "haut": pl, "bas": pl - ep, "couleur": VERT, "texte": "SELL-SIDE LIQUIDITY"}
                zones_b.append(z)
                zones.append(z)
                if len(zones_b) > ZONES_MAX:
                    zones.remove(zones_b.pop(0))
                if dern_bas is not None and abs(pl - dern_bas) <= atr[i] * TOLERANCE_EQ_ATR:
                    marques.append({"i": i, "prix": pl, "texte": "EQL", "couleur": VERT, "dessus": False})
                dern_bas, bas_perce = pl, False
        haussier = dern_bas is not None and b["l"] < dern_bas and b["c"] > dern_bas and not bas_perce
        baissier = dern_haut is not None and b["h"] > dern_haut and b["c"] < dern_haut and not haut_perce
        if haussier:
            bas_perce = True
            marques.append({"i": t, "prix": b["l"], "texte": "SSL SWEEP", "couleur": "#00c853", "texte_couleur": "#000000", "dessus": False})
        if baissier:
            haut_perce = True
            marques.append({"i": t, "prix": b["h"], "texte": "BSL SWEEP", "couleur": ROUGE, "dessus": True})
        if t > 0:   # croisement : la clôture passe de l'autre côté du niveau en vigueur à la bougie précédente
            if prec_haut is not None and b["c"] > dern_haut and bars[t - 1]["c"] <= prec_haut:
                marques.append({"i": t, "prix": b["h"], "texte": "BULLISH BOS", "couleur": BLEU, "dessus": True})
            if prec_bas is not None and b["c"] < dern_bas and bars[t - 1]["c"] >= prec_bas:
                marques.append({"i": t, "prix": b["l"], "texte": "BEARISH BOS", "couleur": ORANGE, "dessus": False})
        if haussier and b["c"] > b["o"]:
            marques.append({"i": t, "prix": b["l"], "texte": "BUY", "couleur": "#00c853", "texte_couleur": "#000000", "dessus": False})
        if baissier and b["c"] < b["o"]:
            marques.append({"i": t, "prix": b["h"], "texte": "SELL", "couleur": ROUGE, "dessus": True})
    return [{"zones": zones, "marques": marques}]
