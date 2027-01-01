# -*- coding: utf-8 -*-

"""
Héliotrope Trading Marché — v122 : calculateur de position sur turbos, veilleur de niveaux, zones de liquidité, graphique.
Aide à la décision, aucune recommandation d'investissement, aucun ordre passé. Python 3.8+, bibliothèque standard uniquement.
"""
import bisect
import copy
import json
import sys
import os
import re
import shutil
import zipfile
import urllib.request
import urllib.error
import urllib.parse
import statistics
import math
import threading
import queue
import time
import types
import datetime as dt
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import tkinter.font as tkfont


DOSSIER_FIXE = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "HeliotropeTrading")
os.makedirs(DOSSIER_FIXE, exist_ok=True)
DOSSIER = DOSSIER_FIXE if os.path.isdir(DOSSIER_FIXE) else os.path.dirname(os.path.abspath(__file__))
DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(DOSSIER, "turbos.json")
REGLAGES = os.path.join(DOSSIER, "reglages.json")



TAILLE_MAX_REPONSE = 25 * 1024 * 1024
_urlopen_origine = urllib.request.urlopen


class _ReponseLimitee:
    def __init__(self, r):
        self._r = r

    def read(self, n=-1):
        if n is None or n < 0:
            data = self._r.read(TAILLE_MAX_REPONSE + 1)
            if len(data) > TAILLE_MAX_REPONSE:
                raise ValueError("réponse trop volumineuse (> %d Mo), refusée" % (TAILLE_MAX_REPONSE // 1048576))
            return data
        return self._r.read(n)

    def __getattr__(self, nom):
        return getattr(self._r, nom)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._r.close()
        return False


HOTES_LOCAUX = ("localhost", "127.0.0.1", "::1")


def _controler_adresse(adr):
    p = urllib.parse.urlsplit(adr)
    if p.scheme == "http" and p.hostname not in HOTES_LOCAUX:
        raise ValueError("connexion non chiffrée refusée : %s" % p.hostname)
    if p.scheme not in ("https", "http"):
        raise ValueError("protocole refusé : %s" % p.scheme)


class _RedirectionSure(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _controler_adresse(newurl)
        if urllib.parse.urlsplit(newurl).hostname in HOTES_LOCAUX and urllib.parse.urlsplit(req.full_url).hostname not in HOTES_LOCAUX:
            raise ValueError("redirection vers ce PC refusée")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


urllib.request.install_opener(urllib.request.build_opener(_RedirectionSure))


def urlopen_sur(url, *a, **k):
    _controler_adresse(url.full_url if isinstance(url, urllib.request.Request) else str(url))
    k.setdefault("timeout", 20)
    r = _urlopen_origine(url, *a, **k)
    taille = r.headers.get("Content-Length") if getattr(r, "headers", None) else None
    if taille and taille.isdigit() and int(taille) > TAILLE_MAX_REPONSE:
        r.close()
        raise ValueError("réponse trop volumineuse, refusée")
    return _ReponseLimitee(r)


urllib.request.urlopen = urlopen_sur


def ouvrir_lien_sur(url):
    url = (url or "").strip()
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.netloc or any(ch in url for ch in "\r\n\t\"<>"):
        messagebox.showwarning("Lien bloqué", "Ce lien n'est pas une adresse web et n'a pas été ouvert :\n%s" % url[:200])
        return False
    import webbrowser
    webbrowser.open(url)
    return True


def sans_formule(txt):
    txt = str(txt or "")
    return "'" + txt if txt[:1] in ("=", "+", "-", "@", "\t", "\r") else txt


def ligne_log(tag, txt):
    propre = sans_formule(str(txt).replace(";", ",").replace("\r", " ").replace("\n", " "))
    return "%s;%s;%s\n" % (dt.datetime.now().isoformat(timespec="seconds"), tag, propre)


def journal_erreur(contexte, ex):
    import traceback
    pile = traceback.extract_tb(getattr(ex, "__traceback__", None))[-1:] if getattr(ex, "__traceback__", None) else []
    lieu = " (%s, l.%d)" % (pile[0].name, pile[0].lineno) if pile else ""
    try:
        with open(os.path.join(DOSSIER, "veille_log.csv"), "a", encoding="utf-8") as f:
            f.write("%s;erreur;%s : %s %s%s\n" % (dt.datetime.now().isoformat(timespec="seconds"), contexte, type(ex).__name__,
                                                  sans_formule(str(ex).replace(";", ",")[:200]), lieu))
    except OSError:
        pass


SONNERIE_VOLUME = 0.10
SONNERIE_NOTES = ((1046.5, 0.16), (1568.0, 0.34))
_SONNERIE_ECHANT = 22050





SONNERIE_DEFAUT = "Discrète (ding-dong)"
SONNERIES = {
    SONNERIE_DEFAUT: (SONNERIE_VOLUME, tuple((f, d, 9.0, "doux") for f, d in SONNERIE_NOTES)),
    "Clochette": (0.24, ((1760.0, 0.11, 14.0, "cloche"), (1760.0, 0.11, 14.0, "cloche"), (2093.0, 0.40, 7.0, "cloche"))),
    "Carillon": (0.28, ((784.0, 0.20, 5.0, "cloche"), (988.0, 0.20, 5.0, "cloche"), (1175.0, 0.20, 5.0, "cloche"),
                        (1568.0, 0.70, 3.5, "cloche"))),
    "Gong": (0.55, ((196.0, 1.80, 1.6, "cloche"),)),
    "Bip bip bip": (0.32, ((1000.0, 0.12, 0.0, "bip"), (0, 0.08, 0.0, ""), (1000.0, 0.12, 0.0, "bip"), (0, 0.08, 0.0, ""),
                           (1000.0, 0.12, 0.0, "bip"))),
    "Alarme (forte)": (0.60, ((880.0, 0.18, 0.0, "bip"), (660.0, 0.18, 0.0, "bip")) * 4),
}
_TIMBRE_CLOCHE = ((1.0, 1.0), (2.0, 0.5), (2.76, 0.35), (5.4, 0.2))
_SONNERIE_CACHE = {}

SONNERIE_DUREES = {"Une fois": 0, "10 s": 10, "30 s": 30, "1 min": 60, "2 min": 120, "5 min": 300}
SONNERIE_DUREE_DEFAUT = "Une fois"
SONNERIE_PAUSE_S = 0.6
_SONNERIE_ETAT = {"gen": 0, "fin": 0.0}
_VARS_PARTAGEES = {}


def var_partagee(cle, fabrique):
    if cle not in _VARS_PARTAGEES:
        _VARS_PARTAGEES[cle] = fabrique()
    return _VARS_PARTAGEES[cle]


def sonnerie_choix_var():
    return var_partagee("sonnerie", lambda: tk.StringVar(value=SONNERIE_DEFAUT))


def _var_lue(cle, defaut, permises):
    try:
        v = _VARS_PARTAGEES[cle].get() if cle in _VARS_PARTAGEES else defaut
    except (tk.TclError, RuntimeError):
        v = defaut
    return v if v in permises else defaut


def _sonnerie_choisie():
    return _var_lue("sonnerie", SONNERIE_DEFAUT, SONNERIES)


CADRE_ALERTE_MARGE = 16
CADRE_ALERTE_DUREE_DEFAUT = 60


def zone_ecran_principal():
    try:
        import ctypes.wintypes
        r = ctypes.wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            return r.left, r.top, r.right, r.bottom
    except Exception as ex:
        journal_erreur("zone de l'écran principal", ex)
    return None


def sonnerie_en_cours():
    return _SONNERIE_ETAT["fin"] > time.time()


def sonnerie_arreter():
    _SONNERIE_ETAT["gen"] += 1
    _SONNERIE_ETAT["fin"] = 0.0
    try:
        import winsound
        winsound.PlaySound(None, 0)
    except Exception as ex:
        journal_erreur("arrêt de la sonnerie", ex)


def sonnerie_wav(nom=SONNERIE_DEFAUT):
    nom = nom if nom in SONNERIES else SONNERIE_DEFAUT
    if nom not in _SONNERIE_CACHE:
        _SONNERIE_CACHE[nom] = _sonnerie_fabriquer(*SONNERIES[nom])
    return _SONNERIE_CACHE[nom]


def _sonnerie_fabriquer(volume, notes):
    import io
    import struct
    import wave
    trames = bytearray()
    for freq, duree, amorti, timbre in notes:
        n = int(_SONNERIE_ECHANT * duree)
        if not freq:
            trames += b"\x00\x00" * n
            continue
        partiels = _TIMBRE_CLOCHE if timbre == "cloche" else ((1.0, 1.0), (3.0, 0.25)) if timbre == "bip" else ((1.0, 1.0),)
        norme = sum(a for _, a in partiels)
        for i in range(n):
            t = i / _SONNERIE_ECHANT
            attaque = min(1.0, i / (0.005 * _SONNERIE_ECHANT))
            if timbre != "doux":
                attaque = min(attaque, (n - i) / (0.010 * _SONNERIE_ECHANT))
            v = sum(a * math.exp(-t * amorti * (1 + k)) * math.sin(2 * math.pi * freq * r * t)
                    for k, (r, a) in enumerate(partiels)) / norme
            trames += struct.pack("<h", int(volume * attaque * v * 32767))
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_SONNERIE_ECHANT)
        w.writeframes(bytes(trames))
    return tampon.getvalue()


def sonnerie_discrete(nom=None, repeter=True):
    nom = nom if nom in SONNERIES else _sonnerie_choisie()
    duree = SONNERIE_DUREES[_var_lue("sonnerie_duree", SONNERIE_DUREE_DEFAUT, SONNERIE_DUREES)] if repeter else 0
    _SONNERIE_ETAT["gen"] += 1
    gen = _SONNERIE_ETAT["gen"]
    _SONNERIE_ETAT["fin"] = time.time() + duree if duree else 0.0

    def _jouer():
        try:
            import winsound
            while True:
                winsound.PlaySound(sonnerie_wav(nom), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
                if not duree:
                    break
                time.sleep(SONNERIE_PAUSE_S)
                if _SONNERIE_ETAT["gen"] != gen or time.time() >= _SONNERIE_ETAT["fin"]:
                    break
        except Exception as ex:
            journal_erreur("sonnerie", ex)
        if _SONNERIE_ETAT["gen"] == gen:
            _SONNERIE_ETAT["fin"] = 0.0
    threading.Thread(target=_jouer, daemon=True).start()


def ecrire_json_sur(chemin, donnees, contexte, copie=False, **kw):
    try:
        if copie and os.path.exists(chemin):
            shutil.copyfile(chemin, chemin + ".bak")
        ecrire_json_atomique(chemin, donnees, **kw)
        return True
    except OSError as ex:
        journal_erreur(contexte, ex)
        return False


def lire_json_protege(chemin, defaut, contexte):
    if not os.path.exists(chemin):
        return defaut, None
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f), None
    except (OSError, ValueError) as ex:
        journal_erreur("lecture de %s" % os.path.basename(chemin), ex)
    cote = chemin + ".illisible-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        os.replace(chemin, cote)
    except OSError as ex:
        journal_erreur("mise de côté de %s" % os.path.basename(chemin), ex)
        cote = None
    nom = os.path.basename(chemin)
    garde = (" Le fichier abîmé est gardé : %s." % os.path.basename(cote)) if cote else ""
    try:
        with open(chemin + ".bak", encoding="utf-8") as f:
            return json.load(f), "%s (%s) était illisible : la copie de sécurité %s.bak a été reprise.%s" % (contexte, nom, nom, garde)
    except (OSError, ValueError):
        return defaut, "%s (%s) était illisible et sans copie de sécurité : valeurs par défaut.%s" % (contexte, nom, garde)


def ecrire_json_atomique(chemin, donnees, **kw):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(donnees, f, **kw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)

LIBELLE_RE = re.compile(
    r"(?P<sj>CAC 40|DOW JONES[^T]*|NASDAQ-100[^T]*|DAX[^T]*)?\s*TURBO.*?(?P<sens>CALL|PUT)\s+"
    r"BAR\s+(?P<bar>[\d.,]+)\s+STR\s+(?P<str>[\d.,]+)(?:\s+P\s+(?P<par>\d+))?",
    re.IGNORECASE,
)



def charger_ref():
    try:
        with open(REF, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def sauver_ref(ref):
    if os.path.exists(REF):
        shutil.copy(REF, REF + ".bak")
    ecrire_json_atomique(REF, ref, ensure_ascii=False, indent=2)


def parser_libelle(lib):
    m = LIBELLE_RE.search(lib.replace("\n", " "))
    if not m:
        return None
    f = lambda s: float(s.replace(",", "."))
    sj = (m.group("sj") or "").strip().upper()
    indice = "CAC40" if "CAC" in sj else "DJ" if "DOW" in sj else "NAS100" if "NASDAQ" in sj else "DAX" if "DAX" in sj else "?"
    return {
        "indice": indice,
        "sens": m.group("sens").upper(),
        "barriere": f(m.group("bar")),
        "strike": f(m.group("str")),
        "parite": int(m.group("par") or 100),
        "libelle": " ".join(lib.split()),
    }


def lire_xlsx(chemin):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(chemin) as z:
        if sum(i.file_size for i in z.infolist()) > 200 * 1024 * 1024:
            raise ValueError("fichier Excel anormalement volumineux une fois décompressé : refusé")
        partages = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                partages.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        feuille = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
        lignes = []
        for row in ET.fromstring(z.read(feuille)).iter("{%s}row" % ns["m"]):
            vals = {}
            for c in row.findall("m:c", ns):
                col = re.match(r"[A-Z]+", c.get("r")).group()
                v = c.find("m:v", ns)
                if v is None:
                    is_ = c.find("m:is", ns)
                    txt = "".join(t.text or "" for t in is_.iter("{%s}t" % ns["m"])) if is_ is not None else ""
                else:
                    txt = partages[int(v.text)] if c.get("t") == "s" else v.text
                vals[col] = txt
            lignes.append(vals)
        return lignes



FICHIER_JOURNAL = "journal_transactions.json"
FICHIER_NOTES = "journal_notes.json"


def _num(x):
    try:
        return float(str(x).replace("\u202f", "").replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def lire_transactions(chemin):
    if chemin.lower().endswith(".csv"):
        import csv
        brut = open(chemin, encoding="utf-8-sig").read()
        sep = ";" if brut.count(";") > brut.count(",") else ","
        rows = list(csv.reader(brut.splitlines(), delimiter=sep))
        entete, data = rows[0], rows[1:]
        lignes = [dict(zip(range(len(entete)), r)) for r in data]
        noms = {i: (h or "").strip().lower() for i, h in enumerate(entete)}
    else:
        x = lire_xlsx(chemin)
        if not x:
            return []
        noms = {k: (v or "").strip().lower() for k, v in x[0].items()}
        lignes = x[1:]

    def col(*mots, exclure=()):
        for k, v in noms.items():
            if all(m in v for m in mots) and not any(e in v for e in exclure):
                return k
        return None
    c_date, c_heure, c_prod, c_isin = col("date"), col("heure"), col("produit"), col("isin")
    c_q, c_cours = col("quantit"), col("cours")
    c_net = col("montant n") or col("total") or col("montant eur")
    c_frais, c_id = col("frais", "courtage") or col("frais", exclure=("conversion",)), col("ordre")
    out, prec = [], None
    for l in lignes:
        d, prod = (l.get(c_date) or "").strip(), (l.get(c_prod) or "").strip()
        if not d:
            if prec is not None and prod:
                prec["produit"] += " " + prod
            continue
        try:
            if re.fullmatch(r"\d+(\.\d+)?", d):
                jour = dt.date(1899, 12, 30) + dt.timedelta(days=int(float(d)))
            else:
                jour = dt.datetime.strptime(d.replace("/", "-"), "%d-%m-%Y").date()
            h = (l.get(c_heure) or "00:00").strip()
            if re.fullmatch(r"0?\.\d+", h):
                m_ = round(float(h) * 1440)
                h = "%02d:%02d" % (m_ // 60, m_ % 60)
            quand = dt.datetime.combine(jour, dt.datetime.strptime(h[:5], "%H:%M").time())
        except ValueError:
            continue
        q, net = _num(l.get(c_q)), _num(l.get(c_net))
        if q is None or net is None:
            continue
        t = {"t": quand.isoformat(), "produit": prod, "isin": (l.get(c_isin) or "").strip(), "q": q,
             "cours": _num(l.get(c_cours)) or 0.0, "net": net, "frais": _num(l.get(c_frais)) or 0.0,
             "id": (l.get(c_id) or "").strip() or "%s|%s|%s|%s" % (quand.isoformat(), l.get(c_isin), q, net)}
        out.append(t)
        prec = t
    return out


def trades_depuis(transactions):
    tx = sorted(transactions, key=lambda x: x["t"])
    pos, trades, techniques = {}, [], 0.0
    for x in tx:
        if abs(x["q"]) == 1:
            techniques += x["net"]
            continue
        k = x["isin"] or x["produit"]
        p = pos.get(k)
        if not p or p["q"] == 0:
            lib = x["produit"].upper()
            indice = "CAC 40" if "CAC 40" in lib else "DAX" if "DAX" in lib else "Dow Jones" if "DOW" in lib else \
                "Nasdaq-100" if "NASDAQ" in lib else lib[:22]
            p = pos[k] = {"produit": x["produit"], "isin": x["isin"], "indice": indice,
                          "sens": "CALL" if "CALL" in lib else "PUT" if "PUT" in lib else ("ACHAT" if x["q"] > 0 else "VENTE"),
                          "q": 0, "ouv": x["t"], "net": 0.0, "frais": 0.0, "achats": [], "engage": 0.0, "qmax": 0}
        p["q"] += x["q"]
        p["net"] += x["net"]
        p["frais"] += x["frais"]
        if x["q"] > 0:
            p["achats"].append((x["t"], x["cours"], x["q"]))
            p["engage"] += -x["net"] if x["net"] < 0 else x["q"] * x["cours"]
        p["qmax"] = max(p["qmax"], p["q"])
        if abs(p["q"]) < 1e-9:
            ouv, fer = dt.datetime.fromisoformat(p["ouv"]), dt.datetime.fromisoformat(x["t"])
            ach = p["achats"]
            baisse = any(ach[i][1] < min(a[1] for a in ach[:i]) - 1e-9 for i in range(1, len(ach)))
            soir = any(dt.datetime.fromisoformat(a[0]).time() >= dt.time(17, 30) for a in ach[1:])
            trades.append({"ouv": ouv, "fer": fer, "indice": p["indice"], "sens": p["sens"], "isin": p["isin"],
                           "produit": p["produit"], "nb_achats": len(ach), "qmax": p["qmax"], "engage": round(p["engage"], 2),
                           "pnl": round(p["net"], 2), "pct": round(p["net"] / p["engage"] * 100, 2) if p["engage"] else 0.0,
                           "frais": round(p["frais"], 2), "overnight": ouv.date() != fer.date(),
                           "duree": int((fer - ouv).total_seconds() // 60), "renfort_baisse": baisse, "renfort_soir": soir})
            pos[k] = None
    ouvertes = [v for v in pos.values() if v and abs(v["q"]) > 1e-9]
    return trades, ouvertes, techniques


def controle_regles(trades, perte_max=100.0):
    for t in trades:
        t["regles"] = ["perte > %.0f €" % perte_max] if t["pnl"] < -perte_max else []
    return trades


def stats_trades(trades):
    if not trades:
        return {}
    g = [t["pnl"] for t in trades if t["pnl"] > 0]
    p = [t["pnl"] for t in trades if t["pnl"] <= 0]
    cum, pic, dd = 0.0, 0.0, 0.0
    for t in trades:
        cum += t["pnl"]
        pic = max(pic, cum)
        dd = min(dd, cum - pic)
    return {"n": len(trades), "net": sum(t["pnl"] for t in trades), "taux": len(g) / len(trades) * 100,
            "gain_moy": sum(g) / len(g) if g else 0.0, "perte_moy": sum(p) / len(p) if p else 0.0,
            "esperance": sum(t["pnl"] for t in trades) / len(trades), "discipline": sum(1 for t in trades if not t.get("regles")) / len(trades) * 100,
            "pire": min(t["pnl"] for t in trades), "dd": dd, "frais": sum(t["frais"] for t in trades),
            "pf": sum(g) / -sum(p) if p and sum(p) else None}


def importer_transactions(chemin, ref):
    lignes = lire_xlsx(chemin)
    if not lignes:
        return 0
    entete = lignes[0]
    col_prod = next((k for k, v in entete.items() if (v or "").strip().lower() == "produit"), "C")
    col_isin = next((k for k, v in entete.items() if "isin" in (v or "").lower()), "D")
    ajout, precedent = 0, None
    for l in lignes[1:]:
        lib, isin = (l.get(col_prod) or "").strip(), (l.get(col_isin) or "").strip()
        if not isin and precedent and lib:
            precedent[1] += " " + lib
            lib, isin = precedent
        info = parser_libelle(lib) if lib else None
        if isin and info:
            if isin not in ref or ref[isin].get("incomplet"):
                ajout += 1
            ref[isin] = info
        elif re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin) and isin not in ref:
            ref[isin] = {"incomplet": True, "libelle": lib}
            ajout += 1
        precedent = [lib, isin] if isin else None
    return ajout


RE_ISIN = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b")


def sg_isin_depuis_mnemo(code):
    d = sg_get("Products", {"code": code.upper()})
    return d.get("Isin") if d else None



SG_API = "https://sgbourse.fr/EmcWebApi/api/"
SG_TURBOS_BEST = 47
SG_ACTIF = 65
SOUS_JACENTS = {"CAC 40": (579, "CAC40"), "DAX 40": (389, "DAX"), "Dow Jones": (399, "DJ"), "Nasdaq-100": (315, "NAS100")}
CODE_INDICE = {v[0]: v[1] for v in SOUS_JACENTS.values()}


def sg_get(chemin, params=None, timeout=15):
    url = SG_API + chemin + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 (calculateur turbos)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


SG_RECHERCHE_TIMEOUT_S = 30


def sg_liste(asset_id, sens):
    params = {"productClassificationId": SG_TURBOS_BEST, "assetId": asset_id,
              "CallPutRadio": "Call" if sens == "CALL" else "Put", "PageNum": 1, "PageSize": 1000}
    try:
        d = sg_get("ProductSearch/Search", params, timeout=SG_RECHERCHE_TIMEOUT_S)
    except (TimeoutError, urllib.error.URLError) as e:
        journal_erreur("recherche SG (1er essai)", e)
        d = sg_get("ProductSearch/Search", params, timeout=SG_RECHERCHE_TIMEOUT_S)
    return d.get("Products") or []







SOUS_JACENTS_PERSO = "sous_jacents_perso.json"
DIST_DEFAUT_CAC = (300.0, 500.0)
DIST_DEFAUT_PCT = (0.036, 0.060)
SG_LISTE_CACHE_S = 6 * 3600
_SG_BEST = {"t": 0.0, "v": None}
MOTS_VIDES_SJ = {"inc", "corp", "corporation", "group", "groupe", "future", "futures", "the", "and", "index", "indice", "ltd",
                 "plc", "holding", "holdings", "company", "société", "dec", "jan", "feb", "mar", "apr", "may", "jun", "jul",
                 "aug", "sep", "oct", "nov", "light", "nyse", "nasdaq", "adr"}


def arrondi_parlant(v):
    if not v or v <= 0:
        return 0.0
    mag = 10 ** (math.floor(math.log10(v)) - 1)
    return round(round(v / mag) * mag, 10)


def distances_par_defaut(nom_sj, niveau):
    if nom_sj == "CAC 40":
        return DIST_DEFAUT_CAC
    if not niveau or niveau <= 0:
        return None
    return tuple(arrondi_parlant(niveau * x) for x in DIST_DEFAUT_PCT)


def sg_sous_jacents_best():
    if _SG_BEST["v"] is None or time.time() - _SG_BEST["t"] > SG_LISTE_CACHE_S:
        d = sg_get("ProductSearch/Assets", {"productClassificationId": SG_TURBOS_BEST})
        out = [{"id": x["Id"], "nom": str(x["Name"]).strip()[:80], "ric": str(x.get("Ric") or "")[:30]}
               for x in (d if isinstance(d, list) else []) if isinstance(x, dict) and isinstance(x.get("Id"), int) and x.get("Name")]
        _SG_BEST.update(t=time.time(), v=sorted(out, key=lambda x: x["nom"].lower()))
    return _SG_BEST["v"]


def _mots_sj(txt):
    return {m for m in re.findall(r"[a-zà-ÿ]{3,}", str(txt).lower()) if m not in MOTS_VIDES_SJ}


def sous_jacent_sg_pour(ind, liste):
    sym = str(ind.get("yahoo") or ind.get("code") or "").upper()
    for x in liste:
        if sym and x["ric"].upper() == sym:
            return x, True
    mots = _mots_sj(ind.get("nom", ""))
    notes = sorted(((len(mots & _mots_sj(x["nom"])), i) for i, x in enumerate(liste)), reverse=True) if mots else []
    if notes and notes[0][0] > 0 and (len(notes) == 1 or notes[1][0] < notes[0][0]):
        return liste[notes[0][1]], False
    return None, False


def sous_jacents_perso():
    try:
        with open(os.path.join(DOSSIER, SOUS_JACENTS_PERSO), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"id": x["id"], "nom": str(x["nom"])[:80], "ric": str(x.get("ric") or "")[:30],
             "lies": [str(c)[:30] for c in (x.get("lies") if isinstance(x.get("lies"), list) else [])][:50]}
            for x in (d if isinstance(d, list) else [])
            if isinstance(x, dict) and isinstance(x.get("id"), int) and x.get("nom") and x["nom"] not in SOUS_JACENTS]


def sous_jacents_perso_sauver(liste):
    ecrire_json_atomique(os.path.join(DOSSIER, SOUS_JACENTS_PERSO), liste, ensure_ascii=False, indent=1)


def sous_jacents_tous():
    d = dict(SOUS_JACENTS)
    for x in sous_jacents_perso():
        d.setdefault(x["nom"], (x["id"], x["ric"]))
    return d


SJ_AJOUTER = "＋ Ajouter un sous-jacent…"






BNP_BASE = "https://www.produitsdebourse.bnpparibas.fr"
BNP_SOUS_JACENTS = {"CAC 40": 255, "DAX 40": 108, "Dow Jones": 960, "Nasdaq-100": 584}
BNP_PAR_CODE = {"CAC40": 255, "DAX": 108, "DJ": 960, "NAS100": 584}
_bnp_session = {}


def _bnp_ouvrir(chemin):
    import http.cookiejar
    if "op" not in _bnp_session:


        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _RedirectionSure)
        op.addheaders = [("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), ("Accept-Language", "fr-FR,fr;q=0.9")]
        _bnp_session["op"] = op
    op = _bnp_session["op"]
    with op.open(BNP_BASE + chemin, timeout=20) as r:
        url, txt = r.geturl(), _ReponseLimitee(r).read().decode("utf-8", "replace")
    if "/avertissement" in url:
        if urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(BNP_BASE).hostname:
            raise RuntimeError("avertissement BNP servi par un autre site : refusé")
        raise RuntimeError("BNP : le site demande d'accepter son avertissement ; le logiciel ne l'accepte pas à ta place")
    return txt


def _bnp_nombre(txt):
    t = (txt or "").replace("\xa0", "").replace(" ", "").replace(" ", "").replace("%", "").replace(",", ".").strip()
    try:
        return float(t)
    except ValueError:
        return None


def _bnp_page(u, sens, page):
    import html as _html
    cat = "Turbo Infini BEST Call" if sens == "CALL" else "Turbo Infini BEST Put"
    txt = _bnp_ouvrir("/products/?" + urllib.parse.urlencode({"u": u, "cat": cat, "s": 40, "p": page}))
    nb = re.search(r"([\d\s \xa0]+)\s*Résultats", txt)
    total = int(re.sub(r"\D", "", nb.group(1))) if nb else 0
    table = re.search(r"<table.*?</table>", txt, re.S)
    if not table:
        return [], total
    nettoie = lambda c: _html.unescape(re.sub(r"<[^>]+>", " ", c)).replace("\xa0", " ").split()
    entetes = [" ".join(nettoie(h)).upper() for h in re.findall(r"<th[^>]*>(.*?)</th>", table.group(0), re.S)]
    idx = lambda mot: next((i for i, h in enumerate(entetes) if h.startswith(mot)), None)
    i_code, i_str, i_bar, i_sj, i_lev, i_par, i_ach, i_ven = (idx(m) for m in ("MNÉMO", "PRIX D'EXERCICE", "BD", "COURS DU S-J",
                                                                             "LEVIER", "PARITÉ", "ACHAT", "VENTE"))
    out = []
    for ligne in re.findall(r'<tr class="table__row">(.*?)</tr>', table.group(0), re.S):
        isin = re.search(r"/products/([A-Z]{2}[A-Z0-9]{9}\d)/", ligne)
        cel = [" ".join(nettoie(c)) for c in re.findall(r"<td[^>]*>(.*?)</td>", ligne, re.S)]
        if not isin or len(cel) <= max(x for x in (i_str, i_bar, i_ach, i_ven) if x is not None):
            continue
        val = lambda i: _bnp_nombre(cel[i]) if i is not None else None
        bid, off = val(i_ach), val(i_ven)
        out.append({"Isin": isin.group(1), "Code": cel[i_code] if i_code is not None else "", "PutOrCall": sens,
                    "Strike": val(i_str), "Barrier": val(i_bar) or val(i_str), "CurrentLeverage": val(i_lev) or 0,
                    "Parity": str(int(val(i_par) or 100)), "Bid": bid or 0, "Offer": off or 0, "NiveauSJ": val(i_sj),
                    "Status": SG_ACTIF if off else 0, "Emetteur": "BNP"})
    return out, total


def bnp_liste(u, sens, asset_sg=None):
    if asset_sg is None:
        asset_sg = next((SOUS_JACENTS[n][0] for n, b in BNP_SOUS_JACENTS.items() if b == u), None)
    prods = bnp_liste_brute(u, sens)
    for p in prods:
        p["AssetId"] = asset_sg
    return prods


def bnp_liste_brute(u, sens):
    prods, total = _bnp_page(u, sens, 1)
    page = 2
    while len(prods) < total and page <= 30:
        p, _ = _bnp_page(u, sens, page)
        if not p:
            break
        prods += p
        page += 1
    return prods


def est_bnp(isin):
    return str(isin or "").upper().startswith("FRBNPP")


def sg_parite(txt):
    try:
        return int(float(str(txt).split(":")[0]))
    except (ValueError, TypeError):
        return 100


def sg_vers_fiche(p):
    return {"indice": CODE_INDICE.get(p.get("AssetId"), p.get("AssetName", "?")), "sens": str(p.get("PutOrCall", "")).upper(),
            "barriere": round(float(p.get("Barrier") or p.get("Strike")), 4), "strike": round(float(p.get("Strike")), 4),
            "parite": sg_parite(p.get("Parity")),
            "libelle": ("BNP Turbo Infini BEST %s %s (produitsdebourse.bnpparibas.fr)" % (CODE_INDICE.get(p.get("AssetId"), ""), str(p.get("PutOrCall", "")).upper())
                        if p.get("Emetteur") == "BNP" else "SG " + str(p.get("Name") or p.get("AssetName", "")) + " (sgbourse.fr)"),
            "emetteur": p.get("Emetteur", "SG"),
            "code": p.get("Code"), "maj": __import__("datetime").date.today().isoformat()}


def sg_fiche_isin(isin):
    base = sg_get("Products/" + isin)
    if not base or base.get("Status") != SG_ACTIF:
        return None, base
    for sens in ("CALL", "PUT"):
        for p in sg_liste(base["AssetId"], sens):
            if p.get("Isin") == isin:
                return sg_vers_fiche(p), p
    return None, base


ECART_TYPIQUE_SG = 0.02


def prix_vivants(p, niveau=None):
    bid, off = float(p.get("Bid") or 0), float(p.get("Offer") or 0)
    if bid > 0 and 0 < off - bid <= max(0.05, 0.03 * bid):
        return bid, off, True
    if bid > 0 and off > bid and niveau and float(p.get("Strike") or 0) > 0:
        i = prix_turbo(niveau, float(p["Strike"]), sg_parite(p.get("Parity")), str(p.get("PutOrCall")).upper())
        if abs(off - i) < abs(bid - i):
            return max(off - ECART_TYPIQUE_SG, 0.0), off, False
    if bid > 0:
        return bid, bid + ECART_TYPIQUE_SG, False
    return 0.0, off, False


def offre_estimee(p, niveau=None):
    return prix_vivants(p, niveau)[1:]


SG_INDICES_USD = ("399", "315")
EURUSD_CACHE_S = 300
_EURUSD = {"t": 0.0, "v": None}


def taux_eurusd():
    if _EURUSD["v"] is None or time.time() - _EURUSD["t"] > EURUSD_CACHE_S:
        try:
            v = prix_cours("EURUSD=X")
        except Exception as e:
            journal_erreur("taux EUR/USD", e)
            v = None
        if v:
            _EURUSD.update(t=time.time(), v=v)
    return _EURUSD["v"]


def _change_sg(produits):
    p0 = produits[0]
    usd = str(p0.get("AssetId")) in SG_INDICES_USD or str(p0.get("AssetCurrency")).upper() == "USD"
    return taux_eurusd() if usd and str(p0.get("Currency") or "EUR").upper() == "EUR" else 1.0


def niveau_implicite(produits):
    if not produits:
        return None
    change = _change_sg(produits)
    if not change:
        return None
    cotes = []
    for sens in ("CALL", "PUT"):
        L = [p for p in produits if str(p.get("PutOrCall")).upper() == sens]
        champ = "Offer" if any(float(p.get("Offer") or 0) > 0 for p in L) else "Bid"
        vals = []
        for p in L:
            px = float(p.get(champ) or 0)
            if px <= 0:
                continue
            par, k = sg_parite(p.get("Parity")), float(p.get("Strike"))
            vals.append(k + px * par * change if sens == "CALL" else k - px * par * change)
        if vals:
            cotes.append(statistics.median(vals))
    return sum(cotes) / len(cotes) if cotes else None


def historique_cac():
    req = urllib.request.Request("https://www.abcbourse.com/cotation/PX1p", headers={"User-Agent": "Mozilla/5.0 (calculateur turbos)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        txt = r.read().decode("utf-8", "replace")
    n = lambda x: float(re.sub(r"[^\d,.-]", "", x).replace(",", "."))
    out = []
    for m in re.finditer(r'<td data-sort="(\d{8})">[^<]*</td>\s*<td[^>]*>([^<]+)</td>\s*<td[^>]*>([^<]+)</td>\s*<td[^>]*>([^<]+)</td>'
                         r'\s*<td[^>]*>[^<]*</td>\s*<td[^>]*>([^<]+)</td>', txt):
        try:
            out.append({"date": dt.datetime.strptime(m.group(1), "%Y%m%d").date(), "o": n(m.group(2)), "h": n(m.group(3)),
                        "l": n(m.group(4)), "c": n(m.group(5))})
        except ValueError:
            pass
    return out


def perf_cac():
    req = urllib.request.Request("https://www.abcbourse.com/cotation/PX1p", headers={"User-Agent": "Mozilla/5.0 (calculateur turbos)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        txt = r.read().decode("utf-8", "replace")
    out = {}
    for nom in ("1 semaine", "1 mois", "1er janvier", "1 an"):
        m = re.search(r"<td>\s*%s\s*</td>.*?<td[^>]*>\s*(-?[\d,.]+)\s*%%\s*</td>\s*</tr>" % re.escape(nom), txt, re.S)
        if m:
            out[nom] = float(m.group(1).replace(",", "."))
    return out



def niveau_sg(asset_id, lev_max=25):
    filtre = lambda L: [p for p in L if 0 < float(p.get("CurrentLeverage") or 0) <= lev_max]
    return niveau_implicite(filtre(sg_liste(asset_id, "CALL")) + filtre(sg_liste(asset_id, "PUT")))


def niveau_cac_sg():
    return niveau_sg(579)








SG_FIGE_S = 120
SG_FIGE_BANDE = 0.5
REF_RELECTURE_S = 5

REF_FRAICHE_S = 180
ABC_CAC_URL = "https://www.abcbourse.com/cotation/PX1p"
YAHOO_COTATION_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=1m&range=1d"

_SUIVI_SG = {}
_REF_CACHE = {}
ETAT_NIVEAU = {}


def en_seance_indice(asset_id, t):
    if t.weekday() >= 5:
        return False
    if CODE_INDICE.get(asset_id) in SEANCE_EUROPE_CODES:
        return SEANCE_EUROPE[0] <= t.time() < SEANCE_EUROPE[1]
    return heure_paris_de_ny(t.date(), NY_OUVERTURE) <= t.time() < heure_paris_de_ny(t.date(), NY_CLOTURE)


def lire_cotation_abc(txt):
    import html as _html
    m = re.search(r'id="lastcx">([^<]+)<', txt)
    h = re.search(r'id="lastTrade">\s*(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}:\d{2}(?::\d{2})?)', txt)
    if not m or not h:
        return None, None
    v = _bnp_nombre(_html.unescape(m.group(1)))
    fmt = "%d/%m/%Y %H:%M:%S" if h.group(2).count(":") == 2 else "%d/%m/%Y %H:%M"
    try:
        t = dt.datetime.strptime("%s %s" % (h.group(1), h.group(2)), fmt)
    except ValueError:
        return None, None
    return (v, t) if v else (None, None)


def lire_cotation_yahoo(txt):
    try:
        m = json.loads(txt)["chart"]["result"][0]["meta"]
        v, t = float(m["regularMarketPrice"]), dt.datetime.fromtimestamp(int(m["regularMarketTime"]))
    except (ValueError, KeyError, IndexError, TypeError):
        return None, None
    return (v, t) if v > 0 else (None, None)






REFERENCES_HORODATEES = {
    579: ("abcbourse", ABC_CAC_URL, lire_cotation_abc),
    399: ("Yahoo", YAHOO_COTATION_URL % "%5EDJI", lire_cotation_yahoo),
    315: ("Yahoo", YAHOO_COTATION_URL % "%5ENDX", lire_cotation_yahoo)}


def nom_reference(asset_id):
    return (REFERENCES_HORODATEES.get(asset_id) or ("cotation",))[0]


def reference_horodatee(asset_id):
    if asset_id not in REFERENCES_HORODATEES:
        return None, None
    _nom, url, lecteur = REFERENCES_HORODATEES[asset_id]
    c = _REF_CACHE.get(asset_id)
    if c and time.time() - c["lu"] < REF_RELECTURE_S:
        return c["v"], c["t"]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (calculateur turbos)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            v, t = lecteur(r.read().decode("utf-8", "replace"))
    except Exception as e:
        if not c or c["v"] is not None:
            journal_erreur("cotation de référence", e)
        v, t = None, None
    _REF_CACHE[asset_id] = {"lu": time.time(), "v": v, "t": t}
    return v, t


def choisir_niveau(sg, sg_immobile_s, en_seance, ref, ref_age_s, ech=1.0, sg_prouve=True, nom_ref="abcbourse"):
    ref_fraiche = ref is not None and ref_age_s is not None and ref_age_s <= REF_FRAICHE_S
    sg_fige = sg is not None and en_seance and sg_immobile_s > SG_FIGE_S
    if ref_fraiche:
        if sg is None:
            return ref, nom_ref, "cours officiel, turbos SG illisibles"
        return ref, nom_ref, "cours officiel%s" % (", prix SG figés" if sg_fige else "")
    if sg is not None and not sg_fige:
        return sg, "SG", ""
    return None, "figé", "prix SG figés depuis %d min" % (sg_immobile_s // 60) if sg_fige else "turbos SG illisibles"






IG_URL = ""
IG_MARCHES = {579: "France 40", 389: "Germany 40"}
IG_RELECTURE_S = 3.0
IG_PRIX_AGE_MAX_S = 30
IG_FIGE_S = 90
IG_ECART_MAX = 25.0
IG_PAUSE_ERREUR_S = 60
IG_COFFRE = ""
IG_ETAT = {"actif": False, "cst": None, "xst": None, "cle": None, "epics": {}, "lu": 0.0, "relecture": IG_RELECTURE_S, "prix": {},
           "suivi": {}, "bloque": None, "message": ""}
_IG_VERROU = threading.Lock()


def _coffre_api():
    import ctypes
    import ctypes.wintypes as wt

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR), ("Comment", wt.LPWSTR),
                    ("LastWritten", wt.FILETIME), ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR)]
    return ctypes, CREDENTIAL, ctypes.WinDLL("advapi32", use_last_error=True)


def coffre_ecrire(cible, utilisateur, secret):
    ctypes, CREDENTIAL, adv = _coffre_api()
    octets = secret.encode("utf-8")
    blob = (ctypes.c_ubyte * len(octets)).from_buffer_copy(octets)
    c = CREDENTIAL(Type=1, TargetName=cible, CredentialBlobSize=len(octets),
                   CredentialBlob=ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte)), Persist=2, UserName=utilisateur)
    if not adv.CredWriteW(ctypes.byref(c), 0):
        raise OSError("coffre Windows : écriture refusée (code %d)" % ctypes.get_last_error())


def coffre_lire(cible):
    ctypes, CREDENTIAL, adv = _coffre_api()
    pc = ctypes.POINTER(CREDENTIAL)()
    if not adv.CredReadW(cible, 1, 0, ctypes.byref(pc)):
        return None
    try:
        c = pc.contents
        return c.UserName, bytes(c.CredentialBlob[:c.CredentialBlobSize]).decode("utf-8")
    finally:
        adv.CredFree(pc)


def coffre_effacer(cible):
    ctypes, _C, adv = _coffre_api()
    return bool(adv.CredDeleteW(cible, 1, 0))





MAIL_SERVEURS = {"Gmail (mot de passe d'application)": ("smtp.gmail.com", 465), "Autre (serveur SMTP de ta messagerie)": ("", 465)}
MAIL_MAX_PAR_HEURE = 20
MAIL_DELAI_S = 20
_MAIL_ENVOIS = []
_MAIL_MOTIF = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


def mail_adresse_valide(adresse):
    return bool(adresse) and len(adresse) <= 254 and _MAIL_MOTIF.match(adresse) is not None


def _mail_coffre():
    return NOM_LOGICIEL + "/E-mail"


def mail_compte():
    try:
        lu = coffre_lire(_mail_coffre())
        if not lu:
            return None
        d = json.loads(lu[1])
        return lu[0], d["serveur"], int(d["port"]), d["mdp"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def mail_envoyer(dest, sujet, corps, compte=None):
    import smtplib
    import ssl
    from email.message import EmailMessage
    compte = compte or mail_compte()
    if not compte:
        raise RuntimeError("aucun compte d'envoi enregistré")
    adresse, serveur, port, mdp = compte
    if not mail_adresse_valide(dest) or not mail_adresse_valide(adresse):
        raise ValueError("adresse e-mail invalide")
    msg = EmailMessage()
    msg["From"], msg["To"] = adresse, dest
    msg["Subject"] = " ".join(str(sujet).split())[:150]
    msg.set_content(corps)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(serveur, port, timeout=MAIL_DELAI_S, context=ctx) as s:
            s.login(adresse, mdp)
            s.send_message(msg)
    else:
        with smtplib.SMTP(serveur, port, timeout=MAIL_DELAI_S) as s:
            s.ehlo()
            if not s.has_extn("starttls"):
                raise RuntimeError("le serveur n'offre pas de connexion chiffrée : envoi refusé")
            s.starttls(context=ctx)
            s.ehlo()
            s.login(adresse, mdp)
            s.send_message(msg)


def mail_quota_ok():
    maintenant = time.time()
    _MAIL_ENVOIS[:] = [t for t in _MAIL_ENVOIS if maintenant - t < 3600]
    return len(_MAIL_ENVOIS) < MAIL_MAX_PAR_HEURE


def mail_erreur_lisible(ex):
    import smtplib
    import socket
    if isinstance(ex, smtplib.SMTPAuthenticationError):
        return "identifiants refusés par le serveur (pour Gmail : mot de passe d'application, pas le mot de passe habituel)"
    if isinstance(ex, smtplib.SMTPRecipientsRefused):
        return "adresse du destinataire refusée par le serveur"
    if isinstance(ex, (socket.gaierror, ConnectionError, TimeoutError, socket.timeout)):
        return "serveur injoignable (nom, port ou connexion Internet)"
    if isinstance(ex, (ValueError, RuntimeError)):
        return str(ex)
    return "échec de l'envoi (%s)" % type(ex).__name__


def ig_identifiants():
    lu = coffre_lire(IG_COFFRE)
    if not lu:
        return None
    try:
        d = json.loads(lu[1])
        return lu[0], d["cle"], d["mdp"]
    except (ValueError, KeyError, TypeError):
        return None


def _ig_requete(methode, chemin, version, corps=None, cle=None):
    ent = {"X-IG-API-KEY": cle or IG_ETAT.get("cle") or "", "Version": str(version),
           "Content-Type": "application/json; charset=UTF-8", "Accept": "application/json; charset=UTF-8"}
    if IG_ETAT["cst"]:
        ent.update({"CST": IG_ETAT["cst"], "X-SECURITY-TOKEN": IG_ETAT["xst"]})
    req = urllib.request.Request(IG_URL + chemin, method=methode, headers=ent,
                                 data=json.dumps(corps).encode("utf-8") if corps is not None else None)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8") or "{}"), r.headers


def ig_choisir_epic(marches, nom):
    cash = [m for m in marches if str(m.get("expiry")) in ("-", "DFB") and m.get("instrumentType") == "INDICES"]
    for liste in ([m for m in cash if m.get("instrumentName") == nom], [m for m in cash if nom in str(m.get("instrumentName"))]):
        if liste:
            return liste[0]["epic"]
    return None


def ig_connexion():
    ids = ig_identifiants()
    if not ids:
        raise RuntimeError("identifiants IG absents (Configuration › Identifiants IG)")
    ident, cle, mdp = ids
    IG_ETAT.update(cst=None, xst=None)
    try:
        _d, ent = _ig_requete("POST", "/session", 2, {"identifier": ident, "password": mdp}, cle=cle)
    except urllib.error.HTTPError as ex:
        if ex.code in (400, 401, 403):
            IG_ETAT["bloque"] = "connexion IG refusée (HTTP %d) : vérifie l'identifiant, le mot de passe et la clé du compte DÉMO" % ex.code
        raise
    IG_ETAT.update(cst=ent.get("CST"), xst=ent.get("X-SECURITY-TOKEN"), cle=cle)
    if not IG_ETAT["cst"]:
        raise RuntimeError("IG n'a pas renvoyé de jeton de session")
    for aid, nom in IG_MARCHES.items():
        if aid not in IG_ETAT["epics"]:
            d, _e = _ig_requete("GET", "/markets?" + urllib.parse.urlencode({"searchTerm": nom}), 1)
            epic = ig_choisir_epic(d.get("markets") or [], nom)
            if epic:
                IG_ETAT["epics"][aid] = epic
    try:
        d, _e = _ig_requete("GET", "/operations/application", 1)
        appli = d[0] if isinstance(d, list) and d else d
        quota = int(appli.get("allowanceAccountOverall") or 0)
        if quota > 5:
            IG_ETAT["relecture"] = max(IG_RELECTURE_S, 60.0 / (quota - 5))
    except Exception as ex:
        journal_erreur("IG (limite d'appels)", ex)


def ig_lire_tous():
    if not IG_ETAT["cst"]:
        ig_connexion()
    epics = {e: aid for aid, e in IG_ETAT["epics"].items()}
    if not epics:
        raise RuntimeError("aucun marché IG trouvé (France 40 / Germany 40)")
    try:
        d, _e = _ig_requete("GET", "/markets?" + urllib.parse.urlencode({"epics": ",".join(epics)}), 2)
    except urllib.error.HTTPError as ex:
        if ex.code != 401:
            raise
        ig_connexion()
        d, _e = _ig_requete("GET", "/markets?" + urllib.parse.urlencode({"epics": ",".join(epics)}), 2)
    for m in d.get("marketDetails") or []:
        aid = epics.get((m.get("instrument") or {}).get("epic"))
        snap = m.get("snapshot") or {}
        bid, off = snap.get("bid"), snap.get("offer")
        if aid is not None and bid and off:
            IG_ETAT["prix"][aid] = ((float(bid) + float(off)) / 2, time.time(), snap.get("marketStatus"))


def ig_niveau(asset_id, maintenant=None):
    if not IG_ETAT["actif"] or IG_ETAT["bloque"] or asset_id not in IG_MARCHES:
        return None
    maintenant = maintenant or dt.datetime.now()
    with _IG_VERROU:
        if time.time() - IG_ETAT["lu"] >= IG_ETAT["relecture"]:
            IG_ETAT["lu"] = time.time()
            try:
                ig_lire_tous()
                IG_ETAT["message"] = ""
            except Exception as ex:
                IG_ETAT["lu"] = time.time() + IG_PAUSE_ERREUR_S - IG_ETAT["relecture"]
                IG_ETAT["message"] = "IG indisponible (%s)" % type(ex).__name__
                journal_erreur("IG", ex)
        p = IG_ETAT["prix"].get(asset_id)
    if not p or time.time() - p[1] > IG_PRIX_AGE_MAX_S or p[2] not in ("TRADEABLE", "EDITS_ONLY"):
        return None
    suivi = IG_ETAT["suivi"].get(asset_id)
    if suivi is None or suivi["v"] != p[0]:
        suivi = IG_ETAT["suivi"][asset_id] = {"v": p[0], "depuis": maintenant}
    if en_seance_indice(asset_id, maintenant) and (maintenant - suivi["depuis"]).total_seconds() > IG_FIGE_S:
        return None
    return p[0]


def niveau_direct(asset_id, ech=None, maintenant=None):
    maintenant = maintenant or dt.datetime.now()
    if ech is None:
        ech = next((float(i["ech"]) for i in INDICES if i["aid"] == asset_id), 1.0)
    ig = ig_niveau(asset_id, maintenant)
    if ig is not None:
        ref, ref_t = reference_horodatee(asset_id)
        age = (maintenant - ref_t).total_seconds() if ref_t else None
        frais_ref = ref is not None and age is not None and age <= REF_FRAICHE_S
        if not frais_ref or abs(ig - ref) <= IG_ECART_MAX * ech:
            ETAT_NIVEAU[asset_id] = {"source": "IG", "t": maintenant, "detail": "à la seconde" + (
                ", %+.1f pts / cours officiel de %s" % (ig - ref, ref_t.strftime("%H:%M")) if frais_ref else "")}
            return ig
    erreur = None
    try:
        sg = niveau_sg(asset_id)
    except Exception as e:
        sg, erreur = None, e
    immobile, prouve = 0.0, False
    if sg is not None:
        suivi = _SUIVI_SG.get(asset_id)
        if suivi is None or abs(sg - suivi["v"]) > SG_FIGE_BANDE * ech:
            suivi = _SUIVI_SG[asset_id] = {"v": sg, "depuis": maintenant, "a_bouge": suivi is not None}
        immobile, prouve = (maintenant - suivi["depuis"]).total_seconds(), suivi["a_bouge"]
    ref, ref_t = reference_horodatee(asset_id)
    age = (maintenant - ref_t).total_seconds() if ref_t else None
    v, source, detail = choisir_niveau(sg, immobile, en_seance_indice(asset_id, maintenant), ref, age, ech, prouve,
                                       nom_reference(asset_id))
    ETAT_NIVEAU[asset_id] = {"source": source, "detail": detail, "t": maintenant}
    if v is None and erreur is not None:
        raise erreur
    return v


SOURCES_LIB = {"abcbourse": "cotation officielle (abcbourse)", "Yahoo": "cotation officielle (Yahoo)", "IG": "IG, à la seconde",
               "SG": "turbos SG (secours)", "figé": "cours figé, rien d'affiché"}


def source_lib(asset_id):
    if not asset_id:
        return "Yahoo (différé)"
    e = ETAT_NIVEAU.get(asset_id) or {}
    return SOURCES_LIB.get(e.get("source"), "en attente du premier cours")


def mention_source(asset_id):
    e = ETAT_NIVEAU.get(asset_id) or {}
    return "  · cotation %s (%s)" % (e["source"], e["detail"]) if e.get("source") not in (None, "SG", "figé") else ""



INDICES = [
    {"code": "CAC40", "nom": "CAC 40", "aid": 579, "yahoo": "^FCHI", "bougies": "bougies_cac.json", "couleur": "#1f5fbf", "ech": 1.0},
    {"code": "DAX", "nom": "DAX 40", "aid": 389, "yahoo": "^GDAXI", "bougies": "bougies_dax.json", "couleur": "#c62828", "ech": 3.2},
    {"code": "DJ", "nom": "Dow Jones", "aid": 399, "yahoo": "^DJI", "bougies": "bougies_dj.json", "couleur": "#0f8b8d", "ech": 6.6},
    {"code": "NAS100", "nom": "Nasdaq-100", "aid": 315, "yahoo": "^NDX", "bougies": "bougies_nas100.json", "couleur": "#6a3fb5", "ech": 3.2}]


def recherche_yahoo(q):
    url = "https://query2.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode({"q": q, "quotesCount": 20, "newsCount": 0, "lang": "fr-FR"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    out = []
    for x in d.get("quotes", []):
        if not x.get("symbol"):
            continue
        out.append({"symbole": x["symbol"], "nom": x.get("shortname") or x.get("longname") or x["symbol"],
                    "place": x.get("exchDisp") or x.get("exchange", ""), "type": x.get("typeDisp") or x.get("quoteType", "")})
    return out


def prix_yahoo(code):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=1m" % urllib.parse.quote(code)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        meta = json.loads(r.read().decode("utf-8"))["chart"]["result"][0]["meta"]
    v = meta.get("regularMarketPrice")
    return float(v) if v else None



COURS_TTL_S = 30
COURS_DELAI_S = 4
COURS_PAUSE_S = 300
COURS_FLUX_MAX = 50

TWELVE_SYMBOLES = {"^FCHI": "PX1", "^GDAXI": "DAX", "^GSPC": "SPX", "^IXIC": "IXIC", "^DJI": "DJI", "^NDX": "NDX",
                   "^FTSE": "FTSE", "^N225": "N225", "EURUSD=X": "EUR/USD"}


class SourceIndisponible(Exception):
    pass


def cle_cours(nom):
    v = os.environ.get(nom, "").strip()
    if v:
        return v
    try:
        with open(os.path.join(DOSSIER, "cles_cours.json"), encoding="utf-8") as f:
            return str(json.load(f).get(nom, "")).strip()
    except (OSError, ValueError, AttributeError):
        return ""


class LimiteDebit:

    def __init__(self, par_minute, par_jour=None, horloge=time.time):
        self.par_minute, self.par_jour, self._h = par_minute, par_jour, horloge
        self._appels, self._jour, self._n_jour = [], None, 0
        self._v = threading.Lock()

    def prendre(self):
        with self._v:
            t = self._h()
            self._appels = [a for a in self._appels if t - a < 60]
            jour = dt.date.fromtimestamp(t)
            if jour != self._jour:
                self._jour, self._n_jour = jour, 0
            if len(self._appels) >= self.par_minute or (self.par_jour and self._n_jour >= self.par_jour):
                return False
            self._appels.append(t)
            self._n_jour += 1
            return True


def _json_url(url, entetes=None, delai=COURS_DELAI_S):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "Mozilla/5.0"}, **(entetes or {})))
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read().decode("utf-8"))


def _avec_delai(fonction, delai):
    res = {}

    def cible():
        try:
            res["v"] = fonction()
        except Exception as ex:
            res["e"] = ex
    f = threading.Thread(target=cible, daemon=True)
    f.start()
    f.join(delai)
    if f.is_alive():
        raise TimeoutError("source trop lente")
    if "e" in res:
        raise res["e"]
    return res["v"]


def _cotation(symbole, prix, precedent, source):
    prix = float(prix)
    var = pct = None
    if precedent:
        var, pct = prix - float(precedent), (prix / float(precedent) - 1) * 100
    return {"symbole": symbole, "prix": prix, "prec": float(precedent) if precedent else None, "variation": var,
            "variation_pct": pct, "source": source, "t": time.time()}


def _est_action_us(symbole):
    return bool(re.fullmatch(r"[A-Z]{1,5}", symbole))



def lire_trame(lire):
    b0, b1 = lire(2)
    n = b1 & 0x7F
    if n == 126:
        n = int.from_bytes(lire(2), "big")
    elif n == 127:
        n = int.from_bytes(lire(8), "big")
    if n > 1 << 20:
        raise ConnectionError("trame WebSocket démesurée")
    masque = lire(4) if b1 & 0x80 else None
    charge = lire(n) if n else b""
    if masque:
        charge = bytes(c ^ masque[i % 4] for i, c in enumerate(charge))
    return b0 & 0x0F, charge, bool(b0 & 0x80)


def trame_client(opcode, charge):
    n, masque = len(charge), os.urandom(4)
    tete = bytes([0x80 | opcode])
    if n < 126:
        tete += bytes([0x80 | n])
    elif n < 65536:
        tete += bytes([0x80 | 126]) + n.to_bytes(2, "big")
    else:
        tete += bytes([0x80 | 127]) + n.to_bytes(8, "big")
    return tete + masque + bytes(c ^ masque[i % 4] for i, c in enumerate(charge))


class _WsMini:
    GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, hote, chemin, delai=10):
        import base64, hashlib, socket, ssl
        brut = socket.create_connection((hote, 443), timeout=delai)
        self.s = ssl.create_default_context().wrap_socket(brut, server_hostname=hote)
        cle = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (chemin, hote, cle)).encode())
        tete = b""
        while b"\r\n\r\n" not in tete:
            b = self.s.recv(1024)
            if not b or len(tete) > 16384:
                raise ConnectionError("poignée de main WebSocket interrompue")
            tete += b
        entete, _, self._reste = tete.partition(b"\r\n\r\n")
        lignes = entete.decode("latin-1").split("\r\n")
        if " 101 " not in lignes[0]:
            raise ConnectionError("WebSocket refusé : %s" % lignes[0][:40])
        attendu = base64.b64encode(hashlib.sha1((cle + self.GUID).encode()).digest()).decode()
        if not any(l.lower().startswith("sec-websocket-accept:") and l.split(":", 1)[1].strip() == attendu for l in lignes[1:]):
            raise ConnectionError("réponse WebSocket invalide")

    def _lire(self, n):
        out = b""
        while len(out) < n:
            if self._reste:
                pris, self._reste = self._reste[:n - len(out)], self._reste[n - len(out):]
            else:
                pris = self.s.recv(n - len(out))
                if not pris:
                    raise ConnectionError("connexion fermée")
            out += pris
        return out

    def envoyer(self, texte, opcode=1):
        self.s.sendall(trame_client(opcode, texte.encode("utf-8") if isinstance(texte, str) else texte))

    def recevoir(self, delai=30):
        self.s.settimeout(delai)
        morceaux = b""
        while True:
            try:
                op, charge, fin = lire_trame(self._lire)
            except TimeoutError:
                self.envoyer(b"", 9)
                return None
            if op == 9:
                self.envoyer(charge, 10)
            elif op == 8:
                raise ConnectionError("fermeture demandée par le serveur")
            elif op in (0, 1, 2):
                morceaux += charge
                if fin:
                    return morceaux.decode("utf-8", "replace")

    def fermer(self):
        try:
            self.s.close()
        except OSError:
            pass


class FluxFinnhub(threading.Thread):

    def __init__(self, fournisseur, connecter=None):
        super().__init__(daemon=True, name="flux-finnhub")
        self.f, self.symboles, self._arret = fournisseur, set(), threading.Event()
        self._ws, self._v = None, threading.Lock()
        self._connecter = connecter or (lambda cle: _WsMini("ws.finnhub.io", "/?token=" + urllib.parse.quote(cle)))
        self.connexions = 0

    def suivre(self, symbole):
        with self._v:
            if symbole in self.symboles or len(self.symboles) >= COURS_FLUX_MAX:
                return
            self.symboles.add(symbole)
            ws = self._ws
        if ws:
            try:
                ws.envoyer(json.dumps({"type": "subscribe", "symbol": symbole}))
            except OSError:
                pass

    def arreter(self):
        self._arret.set()
        if self._ws:
            self._ws.fermer()

    def run(self):
        attente = 1
        while not self._arret.is_set():
            cle = cle_cours("FINNHUB_API_KEY")
            if not cle:
                self._arret.wait(60)
                continue
            try:
                ws = self._connecter(cle)
                with self._v:
                    self._ws, a_suivre = ws, list(self.symboles)
                self.connexions += 1
                for s in a_suivre:
                    ws.envoyer(json.dumps({"type": "subscribe", "symbol": s}))
                while not self._arret.is_set():
                    msg = ws.recevoir()
                    if msg is None:
                        continue
                    attente = 1
                    d = json.loads(msg)
                    if d.get("type") == "trade":
                        for tr in d.get("data") or []:
                            self.f.maj_flux(tr.get("s"), tr.get("p"))
            except Exception as ex:
                if not self._arret.is_set():
                    journal_erreur("flux Finnhub (reconnexion dans %d s)" % attente, ex)
            finally:
                with self._v:
                    ws, self._ws = self._ws, None
                if ws:
                    ws.fermer()
            self._arret.wait(attente)
            attente = min(attente * 2, 60)


class MarketDataProvider:

    def __init__(self, ttl=COURS_TTL_S, delai=COURS_DELAI_S, sources=None, horloge=time.time):
        self.ttl, self.delai, self._h = ttl, delai, horloge
        self._cache, self._pause, self._v = {}, {}, threading.Lock()
        self.derniere_source = {}
        self.limites = {"twelvedata": LimiteDebit(8, 800), "finnhub": LimiteDebit(55)}
        self.flux = None
        self._sources = sources
        self.demarrer_flux = True


    def _twelve(self, sym):
        cle = cle_cours("TWELVEDATA_API_KEY")
        if not cle:
            raise SourceIndisponible("pas de clé Twelve Data")
        if not self.limites["twelvedata"].prendre():
            raise SourceIndisponible("quota Twelve Data atteint")
        p = {"symbol": TWELVE_SYMBOLES.get(sym, sym)}
        if sym.endswith(".PA"):
            p = {"symbol": sym[:-3], "mic_code": "XPAR"}
        d = _json_url("https://api.twelvedata.com/quote?" + urllib.parse.urlencode(p), {"Authorization": "apikey " + cle}, self.delai)
        if d.get("status") == "error" or "close" not in d:
            if d.get("code") == 429:
                self._pause[("twelvedata", "*")] = self._h() + 60
            raise SourceIndisponible("Twelve Data : %s" % str(d.get("message", "pas de cours"))[:80])
        return _cotation(sym, d["close"], d.get("previous_close"), "twelvedata")

    def _finnhub_rest(self, sym):
        cle = cle_cours("FINNHUB_API_KEY")
        if not cle or not _est_action_us(sym):
            raise SourceIndisponible("Finnhub : pas de clé ou pas une action US")
        if not self.limites["finnhub"].prendre():
            raise SourceIndisponible("quota Finnhub atteint")
        d = _json_url("https://finnhub.io/api/v1/quote?" + urllib.parse.urlencode({"symbol": sym}), {"X-Finnhub-Token": cle}, self.delai)
        if not d.get("c"):
            raise SourceIndisponible("Finnhub : symbole inconnu")
        return _cotation(sym, d["c"], d.get("pc"), "finnhub")

    def _yfinance(self, sym):
        try:
            import yfinance
        except ImportError:
            raise SourceIndisponible("yfinance non installé")

        def lire():
            fi = yfinance.Ticker(sym).fast_info
            return fi["last_price"], fi["previous_close"]
        prix, prec = _avec_delai(lire, self.delai)
        if not prix:
            raise SourceIndisponible("yfinance : pas de cours")
        return _cotation(sym, prix, prec, "yfinance")

    def _yahoo(self, sym):
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=1m" % urllib.parse.quote(sym)
        meta = _json_url(url, None, self.delai)["chart"]["result"][0]["meta"]
        if not meta.get("regularMarketPrice"):
            raise SourceIndisponible("Yahoo : pas de cours")
        return _cotation(sym, meta["regularMarketPrice"], meta.get("chartPreviousClose") or meta.get("previousClose"), "yahoo")

    def _liste(self, sym):
        if self._sources is not None:
            return self._sources
        if _est_action_us(sym):
            return [("finnhub", self._finnhub_rest), ("yfinance", self._yfinance), ("yahoo", self._yahoo)]
        return [("twelvedata", self._twelve), ("yfinance", self._yfinance), ("yahoo", self._yahoo)]


    def maj_flux(self, sym, prix):
        if not sym or not prix:
            return
        with self._v:
            prec = (self._cache.get(sym) or {}).get("prec")
            self._cache[sym] = dict(_cotation(sym, prix, prec, "finnhub-ws"), t=self._h())

    def _suivre_flux(self, sym):
        if not self.demarrer_flux or not cle_cours("FINNHUB_API_KEY"):
            return
        if self.flux is None:
            self.flux = FluxFinnhub(self)
            self.flux.start()
        self.flux.suivre(sym)


    def cotation(self, symbole):
        sym = symbole.strip()
        if _est_action_us(sym):
            self._suivre_flux(sym)
        with self._v:
            c = self._cache.get(sym)
        if c and self._h() - c["t"] < self.ttl:
            return c
        for nom, source in self._liste(sym):
            if self._pause.get((nom, sym), 0) > self._h() or self._pause.get((nom, "*"), 0) > self._h():
                continue
            try:
                c = source(sym)
            except SourceIndisponible:
                continue
            except Exception as ex:
                self._pause[(nom, sym)] = self._h() + COURS_PAUSE_S
                journal_erreur("cours %s via %s" % (sym, nom), ex)
                continue
            c["t"] = self._h()
            with self._v:
                self._cache[sym] = c
            if self.derniere_source.get(sym) != nom:
                self.derniere_source[sym] = nom
                try:
                    with open(os.path.join(DOSSIER, "veille_log.csv"), "a", encoding="utf-8") as f:
                        f.write(ligne_log("cours", "%s : source %s" % (sym, nom)))
                except OSError:
                    pass
            return c
        return c

    def prix(self, symbole):
        c = self.cotation(symbole)
        return c["prix"] if c else None


_COURS = MarketDataProvider()


def prix_cours(code):
    v = _COURS.prix(code)
    if v is None:
        raise OSError("aucune source de cours ne répond pour %s" % code)
    return v


def historique_indice(code):
    return [{"date": x["t"].date(), "o": x["o"], "h": x["h"], "l": x["l"], "c": x["c"]}
            for x in reversed(historique_yahoo("1d", code))]


def perf_indice(code):
    j = historique_yahoo("1d", code)
    if not j:
        return {}
    der, d0 = j[-1]["c"], j[-1]["t"].date()
    def avant(jours=None, date=None):
        lim = date or (d0 - dt.timedelta(days=jours))
        prec = [x for x in j if x["t"].date() <= lim]
        return prec[-1]["c"] if prec else None
    out = {}
    for nom, ref in (("1 semaine", avant(7)), ("1 mois", avant(30)), ("1er janvier", avant(date=dt.date(d0.year - 1, 12, 31))), ("1 an", avant(365))):
        if ref:
            out[nom] = (der / ref - 1) * 100
    return out




RECAP_ACTIFS = [("CAC 40", 579, "^FCHI"), ("DAX 40", 389, "^GDAXI"), ("Dow Jones", 399, "^DJI"), ("Nasdaq-100", 315, "^NDX")]


def veille_yahoo(code):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5d&interval=1d" % urllib.parse.quote(code)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        res = json.loads(r.read().decode("utf-8"))["chart"]["result"][0]
    q, ts, meta = res["indicators"]["quote"][0], res.get("timestamp") or [], res.get("meta", {})
    jours = [(dt.datetime.fromtimestamp(t).date(), q["high"][i], q["low"][i], q["close"][i]) for i, t in enumerate(ts)
             if None not in (q["high"][i], q["low"][i], q["close"][i])]
    prec = [j for j in jours if j[0] < dt.date.today()]
    auj = [j for j in jours if j[0] == dt.date.today()]
    out = {"h": prec[-1][1], "l": prec[-1][2], "c": prec[-1][3]} if prec else {}
    if auj:
        out.update(hj=auj[-1][1], bj=auj[-1][2])
    if not out.get("c") and meta.get("chartPreviousClose"):
        out["c"] = meta["chartPreviousClose"]
    return out


MAX_BOUGIES = 1500


def historique_intraday(code, intervalle, portee=None):
    portee = portee or {"1m": "5d", "5m": "5d", "15m": "1mo", "60m": "3mo"}[intervalle]
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?" % urllib.parse.quote(code) + urllib.parse.urlencode({"range": portee, "interval": intervalle})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.loads(r.read().decode("utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(res.get("timestamp") or []):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        out.append({"t": dt.datetime.fromtimestamp(ts).replace(second=0, microsecond=0), "o": o, "h": h, "l": l, "c": c})
    return filtrer_aberrations(out)









ABERRANT_FOIS_AMPLITUDE = 7.0
ABERRANT_PCT_MIN = 0.0025


def filtrer_aberrations(bars):
    if len(bars) < 3:
        return list(bars)
    amp = [b["h"] - b["l"] for b in bars if b["h"] > b["l"]]
    med = statistics.median(amp) if amp else 0.0
    out = []
    for i, b in enumerate(bars):
        b = dict(b)
        prec = out[-1] if out and out[-1]["t"].date() == b["t"].date() else None
        suiv = bars[i + 1] if i + 1 < len(bars) and bars[i + 1]["t"].date() == b["t"].date() else None
        if prec is not None:
            k = max(ABERRANT_FOIS_AMPLITUDE * med, ABERRANT_PCT_MIN * abs(b["c"]))
            if abs(b["o"] - prec["c"]) > k and abs(b["o"] - b["c"]) > k:
                b["o"] = prec["c"]
            if all(r - b["l"] > k for r in [min(b["o"], b["c"]), prec["c"]] + ([suiv["o"]] if suiv else [])):
                b["l"] = min(b["o"], b["c"])
            if all(b["h"] - r > k for r in [max(b["o"], b["c"]), prec["c"]] + ([suiv["o"]] if suiv else [])):
                b["h"] = max(b["o"], b["c"])
            b["h"], b["l"] = max(b["h"], b["o"], b["c"]), min(b["l"], b["o"], b["c"])
        out.append(b)
    return out


RATTRAPAGE_MS = 5 * 60 * 1000
UT_MINUTES = {"3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
RATTRAPAGE_APRES_CLOTURE = dt.timedelta(minutes=45)


def rattrapage_utile(asset_id, maintenant):
    if maintenant.weekday() >= 5:
        return False
    if CODE_INDICE.get(asset_id) in SEANCE_EUROPE_CODES:
        debut, fin = SEANCE_EUROPE
    else:
        debut, fin = heure_paris_de_ny(maintenant.date(), NY_OUVERTURE), heure_paris_de_ny(maintenant.date(), NY_CLOTURE)
    fin_rattrapage = (dt.datetime.combine(maintenant.date(), fin) + RATTRAPAGE_APRES_CLOTURE).time()
    return debut <= maintenant.time() <= fin_rattrapage


CLOTURE_FIXING = (dt.time(17, 30), dt.time(17, 40))


def replier_fixing(bars):
    out = []
    for b in sorted(bars, key=lambda x: x["t"]):
        p_ = out[-1] if out else None
        if (CLOTURE_FIXING[0] <= b["t"].time() < CLOTURE_FIXING[1] and p_ is not None and p_["t"].date() == b["t"].date()
                and p_["t"].time() < SEANCE_EUROPE[1]):
            out[-1] = dict(p_, h=max(p_["h"], b["h"]), l=min(p_["l"], b["l"]), c=b["c"])
            continue
        out.append(b)
    return out


CLOTURE_PUBLIEE = dt.time(17, 38)


def appliquer_clotures(bars, clotures):
    if not clotures:
        return bars
    dernieres = {}
    for i, b in enumerate(bars):
        if b["t"].time() < SEANCE_EUROPE[1]:
            dernieres[b["t"].date()] = i
    out = list(bars)
    for jour, i in dernieres.items():
        c = clotures.get(jour)
        if c:
            b = out[i]
            out[i] = dict(b, c=c, h=max(b["h"], c), l=min(b["l"], c))
    return out


def reparer_courante(courante, histo):
    if not courante:
        return histo
    for b in histo:
        if b["t"] == courante["t"]:
            courante["o"] = b["o"]
            courante["h"], courante["l"] = max(courante["h"], b["h"]), min(courante["l"], b["l"])
            courante.pop("partielle", None)
    return [b for b in histo if b["t"] < courante["t"]]


TROUS_PEU_LIQUIDE = 0.05


def trous_intraday(bars, minutes):
    if not minutes or minutes >= 240:
        return []
    return [(i, int((bars[i]["t"] - bars[i - 1]["t"]).total_seconds() // 60) - minutes) for i in range(1, len(bars))
            if bars[i]["t"].date() == bars[i - 1]["t"].date() and (bars[i]["t"] - bars[i - 1]["t"]).total_seconds() > minutes * 60 * 1.5]


def fusion_bougies(vivantes, histo):
    d = {b["t"]: b for b in vivantes}
    if histo:
        derniere = max(b["t"] for b in histo)
        d.update({b["t"]: b for b in histo if b["t"] != derniere or b["t"] not in d or d[b["t"]].get("partielle")})
    return sorted(d.values(), key=lambda b: b["t"])[-MAX_BOUGIES:]




ARCHIVE_UNITES = ("5", "15")
YAHOO_ARCHIVE_PORTEE = "60d"


def dossier_archive(code):
    return os.path.join(DOSSIER, "archive_bougies", re.sub(r"[^A-Za-z0-9_-]", "_", code).lower())


def archiver_bougies(code, unite, bougies):
    par_mois = {}
    for b in bougies:
        par_mois.setdefault(b["t"].strftime("%Y-%m"), []).append(b)
    ajouts = 0
    for mois, liste in par_mois.items():
        ch = os.path.join(dossier_archive(code), "%s_%s.json" % (unite, mois))
        existant, _msg = lire_json_protege(ch, [], "Archive %s %s min %s" % (code, unite, mois))
        d = {x["t"]: x for x in existant if isinstance(x, dict) and "t" in x}
        avant = dict(d)
        for b in liste:
            d[b["t"].isoformat()] = {"t": b["t"].isoformat(), "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
        if d != avant:
            ajouts += len(d.keys() - avant.keys())
            try:
                os.makedirs(os.path.dirname(ch), exist_ok=True)
            except OSError as ex:
                journal_erreur("archive %s" % code, ex)
                continue
            ecrire_json_sur(ch, [d[k] for k in sorted(d)], "archive %s" % code)
    return ajouts


def lire_archive(code, unite, depuis=None):
    dos = dossier_archive(code)
    try:
        noms = sorted(f for f in os.listdir(dos) if f.startswith(unite + "_") and f.endswith(".json"))
    except OSError:
        return []
    out = []
    for f in noms:
        if depuis and f[len(unite) + 1:-5] < depuis.strftime("%Y-%m"):
            continue
        liste, _msg = lire_json_protege(os.path.join(dos, f), [], "Archive %s" % f)
        for x in liste:
            try:
                t = dt.datetime.fromisoformat(x["t"])
                b = {"t": t, "o": float(x["o"]), "h": float(x["h"]), "l": float(x["l"]), "c": float(x["c"])}
            except (KeyError, TypeError, ValueError):
                continue
            if depuis is None or t.date() >= depuis:
                out.append(b)
    out.sort(key=lambda x: x["t"])
    return out


def fusion_archive(archive, vivantes):
    d = {b["t"]: b for b in archive}
    d.update({b["t"]: b for b in vivantes})
    return [d[k] for k in sorted(d)]


def amorcer_archive(ind, maintenant=None):
    maintenant = maintenant or dt.datetime.now()
    n = 0
    for unite in ARCHIVE_UNITES:
        m = int(unite)
        b = agreger(historique_intraday(ind["yahoo"], unite + "m", YAHOO_ARCHIVE_PORTEE), m)
        b = [x for x in b if x["t"] + dt.timedelta(minutes=m) <= maintenant]
        if ind["code"] in SEANCE_EUROPE_CODES:
            b = [x for x in replier_fixing(b) if x["t"].weekday() < 5 and SEANCE_EUROPE[0] <= x["t"].time() < SEANCE_EUROPE[1]]
        n += archiver_bougies(ind["code"], unite, b)
    return n


def heikin_ashi(bars):
    out = []
    for b in bars:
        c = (b["o"] + b["h"] + b["l"] + b["c"]) / 4
        o = (out[-1]["o"] + out[-1]["c"]) / 2 if out else (b["o"] + b["c"]) / 2
        out.append({"t": b["t"], "o": o, "c": c, "h": max(b["h"], o, c), "l": min(b["l"], o, c)})
    return out


TYPES_GRAPHIQUE = ["Bougies", "Barres", "Ligne", "Aire", "Heikin Ashi"]


def zigzag_profondeur(bars, profondeur=12, deviation=0.05, backstep=2):
    n = len(bars)
    if n < profondeur + 2:
        return []
    hi_map, lo_map = [0.0] * n, [0.0] * n
    der_b = der_h = None
    for i in range(profondeur - 1, n):
        fen = bars[i - profondeur + 1:i + 1]
        v = min(x["l"] for x in fen)
        if v == der_b:
            v = None
        else:
            der_b = v
            if bars[i]["l"] - v > deviation:
                v = None
            else:
                for k in range(1, backstep + 1):
                    if i - k >= 0 and lo_map[i - k] and lo_map[i - k] > v:
                        lo_map[i - k] = 0.0
        lo_map[i] = v if v is not None and bars[i]["l"] == v else 0.0
        v = max(x["h"] for x in fen)
        if v == der_h:
            v = None
        else:
            der_h = v
            if v - bars[i]["h"] > deviation:
                v = None
            else:
                for k in range(1, backstep + 1):
                    if i - k >= 0 and hi_map[i - k] and hi_map[i - k] < v:
                        hi_map[i - k] = 0.0
        hi_map[i] = v if v is not None and bars[i]["h"] == v else 0.0
    zz, cherche, ih, ib = {}, 0, None, None
    for i in range(n):
        if cherche == 0:
            if hi_map[i]:
                ih, cherche, zz[i] = i, -1, "H"
            elif lo_map[i]:
                ib, cherche, zz[i] = i, 1, "B"
        elif cherche == 1:
            if lo_map[i] and lo_map[i] < bars[ib]["l"] and not hi_map[i]:
                zz.pop(ib, None)
                ib, zz[i] = i, "B"
            if hi_map[i] and zz.get(i) != "B":
                ih, cherche, zz[i] = i, -1, "H"
        else:
            if hi_map[i] and hi_map[i] > bars[ih]["h"] and not lo_map[i]:
                zz.pop(ih, None)
                ih, zz[i] = i, "H"
            if lo_map[i] and zz.get(i) != "H":
                ib, cherche, zz[i] = i, 1, "B"
    return [((bars[i]["h"] if t == "H" else bars[i]["l"]), bars[i]["t"], t) for i, t in sorted(zz.items())]


def structure_marche(bars, seuil, zz_ld=None):
    if len(bars) < 3:
        return []
    pos = {b["t"]: i for i, b in enumerate(bars)}
    out, dern_h, dern_b = [], None, None
    pts = zigzag_profondeur(bars, *zz_ld) if zz_ld else pivots_zigzag(bars, seuil)
    for prix, t, typ in pts:
        i = pos.get(t)
        if i is None:
            continue
        if typ == "H":
            lab = "HH" if dern_h is None or prix > dern_h else "LH"
            dern_h = prix
        else:
            lab = "LL" if dern_b is None or prix < dern_b else "HL"
            dern_b = prix
        out.append((i, prix, typ, lab))
    return out






DOSSIER_INDIC = os.path.join(DOSSIER_APP, "indicateurs")


INDIC_AUTORISES = os.path.join(DOSSIER, "indicateurs_autorises.json")
INDIC_EN_ATTENTE = []


def _empreinte_octets(code):
    import hashlib
    return hashlib.sha256(code).hexdigest()


def _empreinte(ch):
    with open(ch, "rb") as f:
        return _empreinte_octets(f.read())


def _indic_autorises():
    d, _msg = lire_json_protege(INDIC_AUTORISES, {}, "Indicateurs autorisés")
    return d if isinstance(d, dict) else {}


def charger_indicateurs():
    out = {}
    INDIC_EN_ATTENTE.clear()
    if not os.path.isdir(DOSSIER_INDIC):
        return out
    autorises = _indic_autorises()
    for f in sorted(os.listdir(DOSSIER_INDIC)):
        if not f.endswith(".py") or f.startswith("_"):
            continue
        ch = os.path.join(DOSSIER_INDIC, f)
        try:
            with open(ch, "rb") as fh:
                code = fh.read()
        except OSError:
            continue
        if autorises.get(f) != _empreinte_octets(code):
            INDIC_EN_ATTENTE.append(f)
            out["🔒 %s (nouveau ou modifié : à autoriser)" % f] = None
            continue
        try:
            m = types.ModuleType("indic_" + f[:-3])
            m.__file__ = ch
            exec(compile(code, ch, "exec"), m.__dict__)
            out[getattr(m, "NOM", f[:-3])] = m
        except Exception as e:
            out["⚠ %s (erreur : %s)" % (f, str(e)[:40])] = None
    return out


INDIC_SURS_EN_REPLAY = ("SMA 50", "SMA 200", "Structure HH/HL/LH/LL", "Fond de structure", "RSI 14 + moyenne")
INDIC_BASE = ["SMA 50", "SMA 200", "Bandes de Bollinger", "Structure HH/HL/LH/LL", "Fond de structure", "Pivots du jour", "RSI 14 + moyenne"]
NOM_LOGICIEL = "Héliotrope Trading Marché"
GITHUB_CONCEPTEUR = "https://github.com/heliostmalo-a11y/heliotrope-trading"
FORUM_URL = ((GITHUB_CONCEPTEUR.rstrip("/") + ("" if GITHUB_CONCEPTEUR.rstrip("/").endswith("heliotrope-trading") else "/heliotrope-trading"))
             + "/discussions") if GITHUB_CONCEPTEUR else ""
DON_URL = "https://helioman.fr/don.php" if GITHUB_CONCEPTEUR else ""
CONDITIONS_UTILISATION = """LICENCE ET CONDITIONS D'UTILISATION
• Héliotrope Trading Marché est un logiciel GRATUIT : son utilisation est gratuite à 100 %, pour TOUTES les fonctions, sans abonnement, sans achat intégré et sans publicité.
• Il est destiné EXCLUSIVEMENT AUX PARTICULIERS, pour un usage personnel et non commercial. Toute utilisation professionnelle ou commerciale, revente, location ou mise à disposition payante est interdite sans l'accord écrit du concepteur.
• Le logiciel est fourni « tel quel », sans garantie de fonctionnement, d'exactitude ou de disponibilité des données, ni de résultat. Le concepteur ne peut être tenu responsable des décisions prises ni des pertes subies.
• Les données de marché proviennent de services tiers (Yahoo Finance, Twelve Data, Finnhub, yfinance, SG, BNP Paribas, abcbourse.fr, flux RSS, Forex Factory, BLS), souvent en différé ; leurs propres conditions d'utilisation s'appliquent (usage personnel).
• Les cours affichés sont INDICATIFS : le logiciel ne reçoit pas les cours Euronext en temps réel (licence payante). Les sources gratuites sont différées (jusqu'à 15 min) ou publiées à la minute ; un écart avec votre courtier est normal, et seul le cours de votre courtier fait foi pour passer un ordre.
• Twelve Data et Finnhub demandent une clé d'API personnelle et gratuite, que vous obtenez vous-même auprès d'eux et dont vous respectez les conditions. Elle reste sur votre PC (variable d'environnement ou fichier cles_cours.json), n'est jamais incluse dans le logiciel et n'est envoyée qu'au service concerné.
• Licence PolyForm Noncommercial 1.0.0 (fichier LICENSE du dépôt) : usage personnel gratuit, vente interdite.

AVERTISSEMENT FINANCIER
• Aide à la décision, PAS un conseil en investissement : le logiciel ne fournit aucune recommandation personnalisée et ne passe aucun ordre.
• Les produits à effet de levier (turbos, CFD…) sont complexes et risqués : vous pouvez perdre tout le capital investi. N'engagez que des sommes que vous pouvez vous permettre de perdre.
• Les résultats passés, y compris les tests historiques (backtests), ne préjugent pas des résultats futurs.

DONNÉES PERSONNELLES (RGPD)
• Aucune donnée n'est collectée par le concepteur : pas de compte, pas de serveur, pas de cookie, pas de mesure d'audience, pas de télémétrie, pas de publicité.
• Tout reste sur votre PC, dans le dossier du logiciel (réglages, journal de trading, dessins, alertes) : vous en êtes le seul détenteur.
• Les sources de marché interrogées voient l'adresse IP du PC, comme pour tout site web ; aucune donnée personnelle ne leur est envoyée. La traduction des actualités se fait sur le PC (Ollama), rien ne sort.
• Vos droits (accès, portabilité, effacement) s'exercent directement dans le logiciel : bouton « Confidentialité, données et crédits » → Voir mes données / Exporter (.zip) / Effacer mes données. Le journal des alertes est conservé 90 jours par défaut (réglable).
• Sécurité : connexions chiffrées (HTTPS), liens des actualités ouverts seulement s'ils sont des adresses web, indicateurs ajoutés exécutés seulement après votre autorisation.
• En cas de question : profil GitHub ci-dessus. Réclamation possible auprès de la CNIL (www.cnil.fr).
"""
G_AUTO_CHOIX = {"Arrêt": 0, "15 s": 15, "30 s": 30, "1 min": 60, "5 min": 300}
RUBAN_FOND = "#e3dfe9"
RUBAN_PALIERS = ((12, True), (8, True), (4, True), (4, False), (1, False))
RUBAN_ICONE_PX = 22
RUBAN_BORD_PX = 20
GRILLE_COUL_THEME = {"Légère": "#ece4d3", "Moyenne": "#d8cbb0", "Forte": "#b9a882"}
GRILLE_COUL_CLASSIQUE = {"Légère": "#f0f3fa", "Moyenne": "#dde2ec", "Forte": "#b8bfcc"}
PERIODES = {"1J": dt.timedelta(days=1), "5J": dt.timedelta(days=7), "1M": dt.timedelta(days=31), "3M": dt.timedelta(days=92),
            "6M": dt.timedelta(days=183), "1A": dt.timedelta(days=366)}


UT_DE_PERIODE = {"1J": "5m", "5J": "15m", "1M": "30m", "3M": "1h", "6M": "D", "1A": "D"}


def pastille_ronde(coul, d=14):
    img = tk.PhotoImage(width=d, height=d)
    r = d / 2.0 - 0.5
    for y in range(d):
        for x in range(d):
            dedans = sum(1 for sy in range(4) for sx in range(4)
                         if (x + (sx + 0.5) / 4 - d / 2.0) ** 2 + (y + (sy + 0.5) / 4 - d / 2.0) ** 2 <= r * r)
            if dedans >= 8:
                img.put(coul, (x, y))
            else:
                img.transparency_set(x, y, True)
    return img


def icone_onglet(nom, coul, d=14):
    g = [[False] * d for _ in range(d)]

    def R(x0, y0, x1, y1, v=True):
        for yy in range(max(y0, 0), min(y1, d - 1) + 1):
            for xx in range(max(x0, 0), min(x1, d - 1) + 1):
                g[yy][xx] = v

    def C(cx, cy, r0, r1, v=True):
        for yy in range(d):
            for xx in range(d):
                if r0 <= math.hypot(xx - cx, yy - cy) <= r1:
                    g[yy][xx] = v
    if nom == "bougies":
        R(2, 1, 2, 12); R(1, 4, 3, 9); R(6, 0, 6, 10); R(5, 2, 7, 6); R(10, 3, 10, 13); R(9, 6, 11, 11)
    elif nom == "recap":
        R(0, 0, 5, 5); R(8, 0, 13, 5); R(0, 8, 5, 13); R(8, 8, 13, 13)
    elif nom == "graph":
        R(0, 0, 1, 13); R(0, 12, 13, 13)
        for px, py in [(3, 9), (4, 8), (5, 7), (6, 6), (7, 7), (8, 8), (9, 6), (10, 4), (11, 3), (12, 2)]:
            R(px, py, px, py + 1)
    elif nom == "journal":
        R(2, 0, 11, 13)
        for yy in (3, 6, 9):
            R(4, yy, 9, yy, False)
    elif nom == "signal":
        R(1, 9, 3, 13); R(5, 6, 7, 13); R(9, 2, 11, 13)
    elif nom == "news":
        R(0, 1, 13, 12); R(2, 3, 5, 6, False)
        for xs, xe, yy in ((7, 11, 3), (7, 11, 5), (2, 11, 8), (2, 11, 10)):
            R(xs, yy, xe, yy, False)
    elif nom == "info":
        C(6.5, 6.5, 5.2, 6.9); R(6, 3, 7, 4); R(6, 6, 7, 10)
    elif nom == "calc":
        R(1, 0, 12, 13); R(3, 2, 10, 4, False)
        for xx in (3, 6, 9):
            for yy in (6, 9):
                R(xx, yy, xx + 1, yy + 1, False)
    elif nom == "cible":
        C(6.5, 6.5, 5.0, 6.9); C(6.5, 6.5, 2.0, 3.0); C(6.5, 6.5, 0, 0.9)
    elif nom == "oeil":
        for yy in range(d):
            for xx in range(d):
                if ((xx - 6.5) / 6.8) ** 2 + ((yy - 6.5) / 4.0) ** 2 <= 1:
                    g[yy][xx] = True
        C(6.5, 6.5, 0, 2.6, False); C(6.5, 6.5, 0, 1.3)
    elif nom == "goutte":
        C(6.5, 9, 0, 4.2)
        for yy in range(1, 6):
            R(int(6.5 - (yy - 0.5) * 0.9), yy, int(6.5 + (yy - 0.5) * 0.9), yy)
    elif nom == "roue":
        C(6.5, 6.5, 0, 4.0)
        for px, py in [(6, 0), (6, 12), (0, 6), (12, 6), (2, 2), (10, 2), (2, 10), (10, 10)]:
            R(px, py, px + 1, py + 1)
        R(6, 0, 7, 3); R(6, 10, 7, 13); R(0, 6, 3, 7); R(10, 6, 13, 7)
        C(6.5, 6.5, 0, 1.8, False)
    else:
        C(6.5, 6.5, 0, 6.5)
    img = tk.PhotoImage(width=d, height=d)
    for yy in range(d):
        for xx in range(d):
            if g[yy][xx]:
                img.put(coul, (xx, yy))
            else:
                img.transparency_set(xx, yy, True)
    return img


BOUGIE_DEBUT_MANQUE_S = 90


class Bougies:
    def __init__(self, minutes):
        self.m, self.liste, self.courante = minutes, [], None

    def ajouter(self, t, prix):
        debut = t.replace(second=0, microsecond=0, minute=(t.minute // self.m) * self.m)
        fermee = None
        if self.courante and self.courante["t"] != debut:
            fermee = self.courante
            self.liste.append(fermee)
            self.liste = self.liste[-MAX_BOUGIES:]
            self.courante = None
        if not self.courante:
            self.courante = {"t": debut, "o": prix, "h": prix, "l": prix, "c": prix}
            if (t - debut).total_seconds() > BOUGIE_DEBUT_MANQUE_S:
                self.courante["partielle"] = True
        else:
            c = self.courante
            c["h"], c["l"], c["c"] = max(c["h"], prix), min(c["l"], prix), prix
        return fermee


def agreger(bougies, minutes):
    out = []
    for b in sorted(bougies, key=lambda x: x["t"]):
        t = b["t"]
        if minutes < 60:
            debut = t.replace(second=0, microsecond=0, minute=0) + dt.timedelta(minutes=(t.minute // minutes) * minutes)
        elif minutes == 60 or t.hour < 9:
            debut = t.replace(second=0, microsecond=0, minute=0)
        else:
            nh = minutes // 60
            debut = t.replace(second=0, microsecond=0, minute=0, hour=9 + ((t.hour - 9) // nh) * nh)
        if out and out[-1]["t"] == debut:
            o = out[-1]
            o["h"], o["l"], o["c"] = max(o["h"], b["h"]), min(o["l"], b["l"]), b["c"]
        else:
            out.append({"t": debut, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    return out



UT_GRAPHIQUE = ["3m", "5m", "15m", "30m", "1h", "4h", "D", "W", "M"]
UT_ANCIENNES = {"5 min": "5m", "15 min": "15m", "1 h": "1h"}


def historique_yahoo(intervalle="1d", code="^FCHI"):
    portee = {"1d": "2y", "1wk": "10y", "1mo": "20y"}[intervalle]
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?" % urllib.parse.quote(code) + urllib.parse.urlencode({"range": portee, "interval": intervalle})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        res = json.loads(r.read().decode("utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(res.get("timestamp") or []):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        out.append({"t": dt.datetime.fromtimestamp(ts).replace(hour=9, minute=0, second=0), "o": o, "h": h, "l": l, "c": c})
    return out


FOURCHETTE_JOURS = 5
FOURCHETTE_LAMBDA = 0.94
FOURCHETTE_MIN_JOURS = 30


def fourchette_attendue(jours, prix, horizon=FOURCHETTE_JOURS):
    cl = [b["c"] for b in sorted(jours or [], key=lambda x: x["t"]) if b.get("c")]
    if prix is None or prix <= 0 or len(cl) < FOURCHETTE_MIN_JOURS + 1:
        return None
    var = None
    for a, b in zip(cl, cl[1:]):
        r2 = math.log(b / a) ** 2
        var = r2 if var is None else FOURCHETTE_LAMBDA * var + (1 - FOURCHETTE_LAMBDA) * r2
    sigma = math.sqrt(var * horizon)
    return prix * math.exp(-sigma), prix * math.exp(sigma), sigma * 100


def agreger_jours(jours, unite):
    out = []
    for b in sorted(jours, key=lambda x: x["t"]):
        d = b["t"].date()
        debut = d - dt.timedelta(days=d.weekday()) if unite == "W" else d.replace(day=1)
        t = dt.datetime.combine(debut, dt.time(9))
        if out and out[-1]["t"] == t:
            o = out[-1]
            o["h"], o["l"], o["c"] = max(o["h"], b["h"]), min(o["l"], b["l"]), b["c"]
        else:
            out.append({"t": t, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    return out





def decimales_prix(v):
    v = abs(v or 0)
    if v >= 1 or v == 0:
        return 2
    return min(6, max(2, 2 - math.floor(math.log10(v))))


def decimales_axe(lo, hi, nb=8):
    ecart = abs(hi - lo)
    if ecart > 40:
        return 0
    if ecart <= 0:
        return decimales_prix(hi)
    return min(6, max(2, -math.floor(math.log10(ecart / max(nb, 1)))))


def graduations(lo, hi, nb=8):
    brut = max(hi - lo, 1e-6) / nb
    p = 10 ** int(("%e" % brut).split("e")[1])
    for m in (1, 2, 2.5, 5, 10):
        if brut <= m * p:
            pas = m * p
            break
    v = (int(lo / pas) + 1) * pas
    out = []
    while v < hi:
        out.append(v)
        v += pas
    return out



def _sma(x, n):
    return [None if i < n - 1 or any(v is None for v in x[i - n + 1:i + 1]) else sum(x[i - n + 1:i + 1]) / n for i in range(len(x))]


def rsi(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    g = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
    p = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
    ag, ap = sum(g[:n]) / n, sum(p[:n]) / n
    for i in range(n, len(closes)):
        if i > n:
            ag, ap = (ag * (n - 1) + g[i - 1]) / n, (ap * (n - 1) + p[i - 1]) / n
        out[i] = 100.0 if ap == 0 else 100 - 100 / (1 + ag / ap)
    return out


def stochastique(b, n=14, lk=3, ld=3):
    brut = []
    for i in range(len(b)):
        if i < n - 1:
            brut.append(None)
            continue
        hh, ll = max(x["h"] for x in b[i - n + 1:i + 1]), min(x["l"] for x in b[i - n + 1:i + 1])
        brut.append(50.0 if hh == ll else (b[i]["c"] - ll) / (hh - ll) * 100)
    k = _sma(brut, lk)
    return k, _sma(k, ld)



ALIGN_NOMS = ["Tendance jour", "Territoire", "Dow", "Squeeze", "Stoch.", "RSI"]
ALIGN_SEUIL = 5


def squeeze_mom(b, n=20):
    c, h, l = [x["c"] for x in b], [x["h"] for x in b], [x["l"] for x in b]
    ecart = [None] * len(b)
    for i in range(n - 1, len(b)):
        m = sum(c[i - n + 1:i + 1]) / n
        ecart[i] = c[i] - ((max(h[i - n + 1:i + 1]) + min(l[i - n + 1:i + 1])) / 2 + m) / 2
    mx = (n - 1) / 2
    sxx = sum((x - mx) ** 2 for x in range(n))
    out = [None] * len(b)
    for i in range(2 * n - 2, len(b)):
        ys = ecart[i - n + 1:i + 1]
        my = sum(ys) / n
        out[i] = my + sum((x - mx) * (y - my) for x, y in zip(range(n), ys)) / sxx * (n - 1 - mx)
    return out


def votes_alignement(b, jours=None, partenaire=None, intraday=True):
    n = len(b)
    c = [x["c"] for x in b]

    tend = {}
    jl = sorted(jours or [], key=lambda x: x["t"])
    jc = [x["c"] for x in jl]
    jm = _sma(jc, 20)
    for k in range(1, len(jl) + 1):
        j = k - 1
        t = 0
        if jm[j] is not None and j >= 5 and jm[j - 5] is not None:
            t = 1 if (jc[j] > jm[j] and jm[j] > jm[j - 5]) else -1 if (jc[j] < jm[j] and jm[j] < jm[j - 5]) else 0
        d_suiv = jl[k]["t"].date() if k < len(jl) else dt.date(2100, 1, 1)
        tend[(jl[j]["t"].date(), d_suiv)] = t
    def tend_du(d):
        for (d0, d1), t in tend.items():
            if d0 < d <= d1:
                return t
        return 0
    cache_t = {}

    veille, cv, jour = [None] * n, None, None
    for i, x in enumerate(b):
        if x["t"].date() != jour:
            cv, jour = (c[i - 1] if i else None), x["t"].date()
        veille[i] = cv

    pt, pc = [x["t"] for x in (partenaire or [])], [x["c"] for x in (partenaire or [])]
    pe, e_ = [], None
    for v in pc:
        e_ = v if e_ is None else v * (2 / 21) + e_ * (19 / 21)
        pe.append(e_)
    mom = squeeze_mom(b)
    k_, d_ = stochastique(b)
    r = rsi(c, 14)
    rm = _sma(r, 14)
    m20 = _sma(c, 20)
    out, jp = [], -1
    for i, x in enumerate(b):
        d = x["t"].date()
        if d not in cache_t:
            cache_t[d] = tend_du(d)
        v_t = cache_t[d]
        v_j = 0
        if intraday and veille[i]:
            e = (c[i] - veille[i]) / veille[i] * 100
            v_j = 1 if e > 0.1 else -1 if e < -0.1 else 0
        elif not intraday and m20[i] is not None:
            v_j = 1 if c[i] > m20[i] else -1 if c[i] < m20[i] else 0
        while jp + 1 < len(pt) and pt[jp + 1] <= x["t"]:
            jp += 1
        v_d = 0 if jp < 0 or jp < 19 else (1 if pc[jp] > pe[jp] else -1)
        v_q = 0 if i == 0 or mom[i] is None or mom[i - 1] is None else (1 if mom[i] > mom[i - 1] else -1 if mom[i] < mom[i - 1] else 0)
        v_s = 0 if k_[i] is None or d_[i] is None else (1 if k_[i] > d_[i] else -1 if k_[i] < d_[i] else 0)
        v_r = 0 if r[i] is None or rm[i] is None else (1 if r[i] > rm[i] else -1 if r[i] < rm[i] else 0)
        out.append([v_t, v_j, v_d, v_q, v_s, v_r])
    return out


def bollinger(closes, n=20, m=2.0):
    mid = _sma(closes, n)
    hb, bb = [], []
    for i in range(len(closes)):
        if mid[i] is None:
            hb.append(None); bb.append(None)
            continue
        w = closes[i - n + 1:i + 1]
        sd = (sum((v - mid[i]) ** 2 for v in w) / n) ** 0.5
        hb.append(mid[i] + m * sd); bb.append(mid[i] - m * sd)
    return bb, mid, hb




BB_DEFAUT = (20, 2.0)
BB_COULEUR, BB_COULEUR_MILIEU = "#2962ff", "#ff6d00"
BB_FOND_PART = 0.10


def bollinger_param(txt):
    try:
        morceaux = str(txt).replace(";", " ").replace(",", " ").split()
        if len(morceaux) == 3:
            morceaux = [morceaux[0], morceaux[1] + "." + morceaux[2]]
        n, m = int(float(morceaux[0])), float(morceaux[1]) if len(morceaux) > 1 else BB_DEFAUT[1]
    except (ValueError, IndexError):
        return BB_DEFAUT
    return (n, m) if 2 <= n <= 500 and 0.1 <= m <= 10 else BB_DEFAUT


def squeeze_momentum(b, n=20, mult_bb=2.0, mult_kc=1.5):
    c = [x["c"] for x in b]
    val, sqz = [None] * len(b), [None] * len(b)
    bb, mid, hb = bollinger(c, n, mult_bb)
    tr = [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - c[i - 1]), abs(b[i]["l"] - c[i - 1])) for i in range(1, len(b))]
    rma = _sma(tr, n)
    delta = [None] * len(b)
    for i in range(len(b)):
        if i < n - 1:
            continue
        hh, ll = max(x["h"] for x in b[i - n + 1:i + 1]), min(x["l"] for x in b[i - n + 1:i + 1])
        delta[i] = c[i] - ((hh + ll) / 2 + mid[i]) / 2
        if rma[i] is not None:
            sqz[i] = bb[i] > mid[i] - mult_kc * rma[i] and hb[i] < mid[i] + mult_kc * rma[i]
    for i in range(len(b)):
        w = delta[i - n + 1:i + 1] if i >= n - 1 else []
        if len(w) == n and all(v is not None for v in w):
            xm, ym = (n - 1) / 2, sum(w) / n
            pente = sum((j - xm) * (w[j] - ym) for j in range(n)) / sum((j - xm) ** 2 for j in range(n))
            val[i] = ym + pente * (n - 1 - xm)
    return val, sqz


def indice_barre(ts, t):
    import bisect
    pas_t = ((ts[-1] - ts[-2]) if len(ts) > 1 else dt.timedelta(minutes=5)).total_seconds() or 300
    if t <= ts[0]:
        return (t - ts[0]).total_seconds() / pas_t
    if t >= ts[-1]:
        return len(ts) - 1 + (t - ts[-1]).total_seconds() / pas_t
    k = bisect.bisect_right(ts, t) - 1
    seg = (ts[k + 1] - ts[k]).total_seconds() or pas_t
    return k + (t - ts[k]).total_seconds() / seg


def niveau_ligne(ts, t1, p1, t2, p2, t):
    i1, i2 = indice_barre(ts, t1), indice_barre(ts, t2)
    if abs(i2 - i1) < 1e-9:
        return p2
    return p1 + (p2 - p1) * (indice_barre(ts, t) - i1) / (i2 - i1)


def ecart_mesure(p1, p2):
    pts = p2 - p1
    return pts, (pts / p1 * 100.0 if p1 else 0.0)


def duree_lisible(td):
    m = int(abs(td.total_seconds()) // 60)
    j, h, mi = m // 1440, (m % 1440) // 60, m % 60
    if j:
        return "%d j %d h" % (j, h) if h else "%d j" % j
    if h:
        return "%d h %02d" % (h, mi) if mi else "%d h" % h
    return "%d min" % mi


def fin_bougie(t, ut):
    if ut in UT_MINUTES:
        return t + dt.timedelta(minutes=UT_MINUTES[ut])
    d = t.date()
    if ut == "D":
        d = d + dt.timedelta(days=1)
    elif ut == "W":
        d = d - dt.timedelta(days=d.weekday()) + dt.timedelta(days=7)
    else:
        d = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    return dt.datetime.combine(d, dt.time(0))


def bougies_replay(ut, rt, src):
    def closes(cle, mn):
        return [dict(b) for b in (src.get(cle) or []) if b["t"] + dt.timedelta(minutes=mn) <= rt]
    if ut in ("3m", "5m", "15m", "1h"):
        return closes(ut, UT_MINUTES[ut])
    if ut == "30m":
        return agreger(closes("15m", 15), 30)
    if ut == "4h":
        return agreger(closes("1h", 60), 240)
    jours = [dict(b) for b in (src.get("jours") or []) if b["t"].date() < rt.date()]
    auj = [b for b in closes("5m", 5) if b["t"].date() == rt.date()]
    if auj:
        jours.append({"t": dt.datetime.combine(rt.date(), dt.time(9)), "o": auj[0]["o"], "h": max(x["h"] for x in auj),
                      "l": min(x["l"] for x in auj), "c": auj[-1]["c"]})
    return jours if ut == "D" else agreger_jours(jours, ut)


def replay_suivant(barres, ut, rt, maintenant=None):
    for b in barres:
        f = fin_bougie(b["t"], ut)
        if f > rt:
            return None if (maintenant is not None and f > maintenant) else f
    return None


def replay_precedent(barres, ut, rt):
    prec = None
    for b in barres:
        f = fin_bougie(b["t"], ut)
        if f >= rt:
            break
        prec = f
    return prec


def resultat_simule(sens, entree, cours):
    pts = (cours - entree) if sens == "achat" else (entree - cours)
    return pts, (pts / entree * 100.0 if entree else 0.0)


def pivots_classiques(h, l, c):
    p = (h + l + c) / 3
    return {"R3": h + 2 * (p - l), "R2": p + (h - l), "R1": 2 * p - l, "P": p, "S1": 2 * p - h, "S2": p - (h - l), "S3": l - 2 * (h - p)}


def confluence(b, pivot, niveaux):
    if len(b) < 40:
        return None
    c = [x["c"] for x in b]
    r = rsi(c); rs = _sma(r, 14)
    k, d = stochastique(b)
    val, sqz = squeeze_momentum(b)
    bb, mid, hb = bollinger(c)
    i = len(b) - 1
    if None in (r[i], rs[i], k[i], d[i], val[i], val[i - 1], bb[i]):
        return None
    prix = c[i]
    sous = [n for n in niveaux if n <= prix]; sur = [n for n in niveaux if n >= prix]
    supp = max(sous) if sous else None; resi = min(sur) if sur else None
    a = [("Stochastique survente qui se retourne (%%K %.0f, %%D %.0f)" % (k[i], d[i]), k[i] < 35 and k[i] > d[i]),
         ("Squeeze Momentum qui se redresse (%.1f > %.1f)" % (val[i], val[i - 1]), val[i] > val[i - 1]),
         ("RSI au-dessus de sa moyenne (%.1f / %.1f)" % (r[i], rs[i]), r[i] > rs[i]),
         ("Prix tient le pivot ou un support (%.1f)" % prix, (pivot is not None and prix >= pivot) or (supp is not None and prix - supp <= 5))]
    v = [("Stochastique surachat qui se retourne (%%K %.0f, %%D %.0f)" % (k[i], d[i]), k[i] > 65 and k[i] < d[i]),
         ("Squeeze Momentum qui faiblit (%.1f < %.1f)" % (val[i], val[i - 1]), val[i] < val[i - 1]),
         ("RSI sous sa moyenne (%.1f / %.1f)" % (r[i], rs[i]), r[i] < rs[i]),
         ("Prix sous le pivot ou une résistance (%.1f)" % prix, (pivot is not None and prix <= pivot) or (resi is not None and resi - prix <= 5))]
    bol = ""
    if b[i - 1]["l"] <= bb[i - 1] and prix > bb[i]:
        bol = "achat"
    elif b[i - 1]["h"] >= hb[i - 1] and prix < hb[i]:
        bol = "vente"
    return {"achat": a, "vente": v, "sa": sum(x[1] for x in a), "sv": sum(x[1] for x in v), "rsi": r[i], "rsi_sma": rs[i],
            "k": k[i], "d": d[i], "sqz": val[i], "sqz_on": sqz[i], "bb": (bb[i], mid[i], hb[i]), "bol": bol}



URL_AGENDA = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
URL_RSS = [("BFM Bourse", "https://www.tradingsat.com/rssbourse.xml"),
           ("Yahoo Finance", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EFCHI&region=FR&lang=fr-FR"),
           ("Investing.com", "https://fr.investing.com/rss/news_25.rss"),
           ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss"),
           ("Bloomberg Éco", "https://feeds.bloomberg.com/economics/news.rss"),
           ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
           ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories")]
TRAD_EVT = {"FOMC Meeting Minutes": "Compte rendu de la Fed (FOMC)", "Crude Oil Inventories": "Stocks de pétrole US",
            "Unemployment Claims": "Inscriptions au chômage US", "Non-Farm Employment Change": "Emplois non agricoles US (NFP)",
            "CPI m/m": "Inflation (CPI) m/m", "CPI y/y": "Inflation (CPI) a/a", "Core CPI m/m": "Inflation sous-jacente m/m",
            "Federal Funds Rate": "Taux directeur Fed", "Main Refinancing Rate": "Taux directeur BCE", "ISM Services PMI": "ISM services US",
            "ISM Manufacturing PMI": "ISM industrie US", "Retail Sales m/m": "Ventes au détail", "President Trump Speaks": "Discours du président Trump",
            "10-y Bond Auction": "Adjudication 10 ans", "30-y Bond Auction": "Adjudication 30 ans", "Prelim UoM Consumer Sentiment": "Confiance Michigan (prélim.)",
            "ECB President Lagarde Speaks": "Discours de Lagarde (BCE)", "FOMC Statement": "Communiqué Fed", "FOMC Press Conference": "Conférence Fed",
            "German Industrial Production m/m": "Production industrielle allemande", "French Trade Balance": "Balance commerciale France",
            "Consumer Credit m/m": "Crédit à la consommation US", "Final Services PMI": "PMI services (final)", "Flash Manufacturing PMI": "PMI industrie (flash)"}
MOTS_CLES_NEWS = ("cac", "bourse de paris", "taux", "pétrole", "wall street", "fed", "bce", "inflation", "europe", "marché", "obligat", "spread",
                  "stocks", "oil", "treasury", "yield", "ecb", "tariff", "iran", "dow", "nasdaq", "s&p", "france", "powell", "lagarde")



MOTS_ACTIF = {
    "CAC40": ("cac", "paris", "france", "français", "french", "euronext", "oat", "bce", "ecb", "lagarde", "zone euro", "eurozone", "europe",
              "totalenergies", "total ", "lvmh", "bnp", "société générale", "societe generale", "axa", "sanofi", "airbus", "safran", "l'oréal",
              "l'oreal", "hermès", "hermes", "kering", "renault", "stellantis", "schneider", "michelin", "danone", "orange", "vinci", "engie",
              "capgemini", "dassault", "thales", "pernod", "carrefour", "saint-gobain", "bouygues", "crédit agricole", "credit agricole"),
    "DAX": ("dax", "allemagne", "allemand", "germany", "german", "francfort", "frankfurt", "bund", "bundesbank", "berlin", "merz", "ifo",
            "zew", "bce", "ecb", "zone euro", "eurozone", "europe", "sap", "siemens", "mercedes", "bmw", "volkswagen", "porsche", "allianz",
            "deutsche bank", "deutsche telekom", "bayer", "basf", "adidas", "infineon", "rheinmetall", "lufthansa", "munich re", "e.on", "rwe"),
    "DJ": ("dow", "wall street", "fed", "powell", "treasury", "trésor", "taux us", "us stocks", "s&p", "jobs", "payrolls", "inflation",
           "cpi", "boeing", "goldman", "jpmorgan", "caterpillar", "unitedhealth", "home depot", "mcdonald", "visa", "chevron", "walmart",
           "coca-cola", "disney", "ibm", "american express", "3m", "honeywell", "salesforce", "travelers"),
    "NAS100": ("nasdaq", "tech", "wall street", "fed", "powell", "treasury", "apple", "microsoft", "nvidia", "amazon", "alphabet", "google",
               "meta", "tesla", "broadcom", "netflix", "amd", "intel", "openai", "intelligence artificielle", " ia ", " ai ", "semiconductor",
               "semi-conducteur", "chip", "puce", "micron", "qualcomm", "palantir")}
PAYS_ACTIF = {"CAC40": ("EUR", "USD", "All"), "DAX": ("EUR", "USD", "All"), "DJ": ("USD", "All"), "NAS100": ("USD", "All")}


def mots_actif(ind):
    if ind["code"] in MOTS_ACTIF:
        return MOTS_ACTIF[ind["code"]]
    mots = {ind["yahoo"].split(".")[0].lower()}
    nom = re.sub(r"\b(se|sa|act\.?a?|inc\.?|corp\.?|plc|ag|nv|group|groupe)\b", " ", ind["nom"].lower())
    mots |= {m for m in re.split(r"[^a-zà-ÿ0-9&'-]+", nom) if len(m) >= 3}
    return tuple(mots)


def pays_actif(ind):
    if ind["code"] in PAYS_ACTIF:
        return PAYS_ACTIF[ind["code"]]
    code = ind.get("yahoo", "")
    return ("EUR", "USD", "All") if "." in code else ("USD", "All")


def agenda_du_jour(jour=None):
    req = urllib.request.Request(URL_AGENDA, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        evts = json.loads(r.read().decode("utf-8"))
    jour = jour or dt.date.today()
    out = []
    for e in evts:
        try:
            t = dt.datetime.fromisoformat(e["date"]).astimezone().replace(tzinfo=None)
        except (KeyError, ValueError):
            continue
        if t.date() != jour or e.get("country") not in ("USD", "EUR", "All"):
            continue
        out.append({"t": t, "pays": e.get("country"), "impact": e.get("impact", ""), "titre": TRAD_EVT.get(e.get("title"), e.get("title")),
                    "prev": e.get("forecast", ""), "avant": e.get("previous", ""), "pub": (e.get("actual") or "").strip(),
                    "titre_en": e.get("title", "")})
    if jour.weekday() < 5:
        out.append({"t": dt.datetime.combine(jour, heure_paris_de_ny(jour, NY_OUVERTURE)), "pays": "USD", "impact": "Medium",
                    "titre": "Ouverture de Wall Street", "prev": "", "avant": "", "pub": "", "titre_en": ""})
    if any(e["pays"] == "USD" and not e["pub"] and e["t"] <= dt.datetime.now() for e in out):
        try:
            bls = bls_derniers(jour)
        except Exception:
            bls = {}
        for e in out:
            cle = BLS_EVT.get(e["titre_en"])
            if cle and not e["pub"] and cle in bls and e["t"] <= dt.datetime.now():
                e["pub"] = bls[cle]
    return sorted(out, key=lambda x: x["t"])



URL_BLS = "https://www.bls.gov/feed/bls_latest.rss"
BLS_EVT = {"CPI m/m": "Consumer Price Index (CPI)", "PPI m/m": "Producer Price Index - Final Demand",
           "Non-Farm Employment Change": "Payroll Employment", "Unemployment Rate": "Unemployment Rate",
           "Average Hourly Earnings m/m": "Average Hourly Earnings"}
FAMILLES_EVT = (("inflation", ("cpi", "ppi", "pce", "inflation", "price")),
                ("chomage", ("unemployment", "claims", "chômage")),
                ("activite", ("employment", "payroll", "retail", "sales", "pmi", "ism", "gdp", "production", "sentiment", "confidence",
                              "earnings", "durable", "housing", "home")))


def bls_derniers(jour=None):
    import email.utils
    import html
    jour = jour or dt.date.today()
    req = urllib.request.Request(URL_BLS, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        racine = ET.fromstring(r.read())
    it = racine.find(".//item")
    if it is None:
        return {}
    try:
        quand = email.utils.parsedate_to_datetime((it.findtext("pubDate") or "").strip()).astimezone().date()
    except (TypeError, ValueError):
        return {}
    if quand != jour:
        return {}
    out = {}
    for nom, val in re.findall(r"<p>\s*([^<:]+):.*?class=\"data\">([^<]+)</span>", html.unescape(it.findtext("description") or ""), re.S):
        v = re.sub(r"\(p\)", "", val.split(" in ")[0]).strip()
        if "," in v and "%" not in v:
            try:
                v = "%dK" % round(float(v.replace(",", "").replace("+", "")) / 1000)
            except ValueError:
                pass
        out[nom.strip()] = v
    return out


def _nombre_stat(txt):
    m = re.search(r"-?\d+(?:[.,]\d+)?", (txt or "").replace(" ", ""))
    return float(m.group().replace(",", ".")) if m else None


def lecture_stat(e):
    pub, prev = _nombre_stat(e.get("pub")), _nombre_stat(e.get("prev"))
    if pub is None:
        return "", ""
    if prev is None:
        return "neutre", "publié : lire la réaction du Dow (15 min)"
    t = (e.get("titre_en") or e.get("titre") or "").lower()
    fam = next((f for f, mots in FAMILLES_EVT if any(m in t for m in mots)), "")
    if abs(pub - prev) < 1e-9:
        return "neutre", "conforme → peu d'effet attendu"
    fort = pub > prev
    if fam == "inflation":
        return ("baisse", "plus fort que prévu → taux en hausse → plutôt baissier (prudence calls)") if fort else \
               ("hausse", "plus faible que prévu → taux en baisse → plutôt haussier")
    if fam == "chomage":
        return ("neutre", "chômage plus haut que prévu → à confirmer sur le Dow") if fort else \
               ("neutre", "chômage plus bas que prévu → à confirmer sur le Dow")
    if fam == "activite":
        return ("neutre", "plus fort que prévu → à confirmer sur le Dow") if fort else \
               ("neutre", "plus faible que prévu → à confirmer sur le Dow")
    return "neutre", ("plus fort" if fort else "plus faible") + " que prévu → lire la réaction du Dow (15 min)"


def titres_rss(jour=None, flux=None):
    import email.utils
    import html
    jour = jour or dt.date.today()
    out = []
    for source, url in (flux or URL_RSS):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                racine = ET.fromstring(r.read())
        except Exception:
            continue
        for it in racine.iter("item"):
            titre = html.unescape((it.findtext("title") or "").strip())
            lien = (it.findtext("link") or "").strip()
            brut = (it.findtext("pubDate") or "").strip()
            try:
                t = email.utils.parsedate_to_datetime(brut).astimezone().replace(tzinfo=None)
            except (TypeError, ValueError):
                try:
                    t = dt.datetime.fromisoformat(brut[:19]).replace(tzinfo=dt.timezone.utc).astimezone().replace(tzinfo=None)
                except ValueError:
                    continue
            if t.date() == jour:
                out.append({"t": t, "source": source, "titre": titre, "lien": lien,
                            "cle": any(m in titre.lower() for m in MOTS_CLES_NEWS)})
    return sorted(out, key=lambda x: x["t"], reverse=True)



MODE_CONF5 = "15 min + conf. 5 min"
UT_SIGNAUX = ["5 min", "15 min", "1 h", "5 et 15 min"]


def confirme_5min(sens, b1, b2):
    if sens == "achat":
        return b1["c"] > b1["o"] and b2["c"] > b2["o"]
    return b1["c"] < b1["o"] and b2["c"] < b2["o"]



SEANCE_EUROPE = (dt.time(9, 0), dt.time(17, 30))
SEANCE_EUROPE_CODES = ("CAC40", "DAX")
COURS_AGE_MAX = 90
REGLAGES_AUTO_MS = 60_000



NY_STATS = dt.time(8, 30)
NY_OUVERTURE = dt.time(9, 30)
NY_CLOTURE = dt.time(16, 0)
NY_FENETRE_OUVERTURE = (dt.time(9, 15), dt.time(9, 45))
ECART_PARIS_NY = 6


def _dimanche(annee, mois, rang):
    if rang > 0:
        d = dt.date(annee, mois, 1)
        return d + dt.timedelta(days=(6 - d.weekday()) % 7 + 7 * (rang - 1))
    fin = dt.date(annee + mois // 12, mois % 12 + 1, 1) - dt.timedelta(days=1)
    return fin - dt.timedelta(days=(fin.weekday() + 1) % 7)


def heure_paris_de_ny(jour, h):
    a = jour.year
    ete_ue = _dimanche(a, 3, -1) <= jour < _dimanche(a, 10, -1)
    ete_us = _dimanche(a, 3, 2) <= jour < _dimanche(a, 11, 1)
    ecart = ECART_PARIS_NY - (1 if ete_ue != ete_us else 0)
    return (dt.datetime.combine(jour, h) + dt.timedelta(hours=ecart)).time()


def fenetre_ouverture_us(jour):
    return tuple(heure_paris_de_ny(jour, h) for h in NY_FENETRE_OUVERTURE)




SOURCES_EN = ("Bloomberg", "Bloomberg Éco", "CNBC", "MarketWatch")
OLLAMA_URL = "http://localhost:11434"
OLLAMA_PREFERES = ("mistral", "qwen", "llama3", "gemma", "phi")
FICHIER_TRAD = "news_traductions.json"
_MOTS_EN = re.compile(r"\b(the|and|of|to|in|on|for|as|with|stocks?|shares?|says|after|amid|over|from|its|is|are|will|how|why|what)\b", re.I)


def titre_anglais(n):
    if n.get("source") in SOURCES_EN:
        return True
    return len(_MOTS_EN.findall(n.get("titre", ""))) >= 3


def ollama_modele(prefere=""):
    with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=5) as r:
        noms = [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    if not noms:
        raise RuntimeError("aucun modèle installé dans Ollama")
    if prefere:
        for n in noms:
            if n == prefere or n.split(":")[0] == prefere.split(":")[0]:
                return n
    for p in OLLAMA_PREFERES:
        for n in noms:
            if n.lower().startswith(p):
                return n
    return noms[0]


def ollama_traduire(titre, modele):
    consigne = ("Traduis en français ce titre d'actualité financière. Garde les noms propres, les tickers et les chiffres. "
                "Termes usuels : futures = contrats à terme, yields = rendements, Treasuries = bons du Trésor US, "
                "stocks = actions / Bourse, Fed = Fed. Réponds UNIQUEMENT par la traduction, sur une ligne, sans guillemets.\n\n" + titre)
    corps = json.dumps({"model": modele, "prompt": consigne, "stream": False,
                        "options": {"temperature": 0.1, "num_predict": 120}}).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=corps, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        rep = json.loads(r.read().decode("utf-8")).get("response", "")
    rep = re.sub(r"<think>.*?</think>", "", rep, flags=re.S).strip()
    lignes = [l.strip() for l in rep.splitlines() if l.strip()]
    if not lignes:
        raise RuntimeError("réponse vide")
    rep = lignes[0].strip(" \"'«»“”")
    rep = re.sub(r"^(traduction|titre)\s*:\s*", "", rep, flags=re.I)
    return rep or titre



def _pente(vals):
    n = len(vals)
    if n < 3:
        return 0.0
    xm, ym = (n - 1) / 2, sum(vals) / n
    return sum((i - xm) * (v - ym) for i, v in enumerate(vals)) / sum((i - xm) ** 2 for i in range(n))


def regime_marche(prix, veille, pivot, b5, ecart10=None, ech=1.0):
    comp = []
    cl = lambda x: max(-1.0, min(1.0, x))
    if veille:
        var = (prix / veille - 1) * 100
        comp.append(("Variation vs veille", cl(var / 1.0), 20, "%+.2f %%" % var))
    if pivot:
        rng = max(pivot["R1"] - pivot["P"], 1)
        comp.append(("Position vs pivot", cl((prix - pivot["P"]) / rng / 1.5), 20, "%+.0f pts (P %.0f)" % (prix - pivot["P"], pivot["P"])))
    if ecart10 is not None:
        comp.append(("Écart d'ouverture", cl(ecart10 / 0.4), 15, "%+.2f %%" % ecart10))
    if b5 and len(b5) >= 4:
        c = [x["c"] for x in b5]
        pt = _pente(c[-6:])
        comp.append(("Élan 5 min (pente)", cl(pt / (6.0 * ech)), 15, "%+.1f pts / bougie" % pt))
        hs, bs = swings(b5[-40:], 2, 2)
        if len(hs) >= 2 and len(bs) >= 2:
            s_h = 1 if hs[-1][0] > hs[-2][0] else -1
            s_b = 1 if bs[-1][0] > bs[-2][0] else -1
            txt = {(1, 1): "sommets et creux montants", (-1, -1): "sommets et creux descendants"}.get((s_h, s_b), "structure mixte")
            comp.append(("Structure 5 min", (s_h + s_b) / 2, 15, txt))
        if len(c) >= 30:
            r = rsi(c)
            rs = _sma(r, 14)
            if r[-1] is not None:
                comp.append(("RSI 5 min", cl((r[-1] - 50) / 25), 10, "%.0f%s" % (r[-1], " (> sa moyenne)" if rs[-1] and r[-1] > rs[-1] else " (< sa moyenne)" if rs[-1] else "")))
            k, d = stochastique(b5)
            if k[-1] is not None and d[-1] is not None:
                comp.append(("Stochastique 5 min", cl((k[-1] - d[-1]) / 20), 5, "%%K %.0f / %%D %.0f" % (k[-1], d[-1])))
    poids = sum(c[2] for c in comp) or 1
    score = 100 * sum(c[1] * c[2] for c in comp) / poids
    return score, comp


def libelle_regime(score):
    for seuil, txt, coul in ((-60, "TRÈS BAISSIER", "#8c1d17"), (-25, "BAISSIER", "#b3261e"), (-8, "LÉGÈREMENT BAISSIER", "#d9534f"),
                             (8, "NEUTRE / RANGE", "#5d6b66"), (25, "LÉGÈREMENT HAUSSIER", "#4caf50"), (60, "HAUSSIER", "#1f7a3a")):
        if score < seuil:
            return txt, coul
    return "TRÈS HAUSSIER", "#165c2b"



def swings(b, gauche=2, droite=2):
    hauts, bas = [], []
    for i in range(gauche, len(b) - droite):
        fen = b[i - gauche:i + droite + 1]
        if b[i]["h"] == max(x["h"] for x in fen):
            hauts.append((b[i]["h"], b[i]["t"]))
        if b[i]["l"] == min(x["l"] for x in fen):
            bas.append((b[i]["l"], b[i]["t"]))
    return hauts, bas



def pivots_zigzag(b, seuil):
    if len(b) < 3:
        return []
    piv, sens = [], 0
    ext_h, ext_l = (b[0]["h"], b[0]["t"]), (b[0]["l"], b[0]["t"])
    for x in b[1:]:
        if x["h"] > ext_h[0]:
            ext_h = (x["h"], x["t"])
        if x["l"] < ext_l[0]:
            ext_l = (x["l"], x["t"])
        if sens >= 0 and ext_h[0] - x["l"] >= seuil and ext_h[1] <= x["t"]:
            if sens == 0 or not piv or piv[-1][2] != "H":
                piv.append((ext_h[0], ext_h[1], "H"))
            sens, ext_l = -1, (x["l"], x["t"])
        elif sens <= 0 and x["h"] - ext_l[0] >= seuil and ext_l[1] <= x["t"]:
            if sens == 0 or not piv or piv[-1][2] != "B":
                piv.append((ext_l[0], ext_l[1], "B"))
            sens, ext_h = 1, (x["h"], x["t"])

    fin = ext_h if sens > 0 else ext_l
    piv.append((fin[0], fin[1], "H" if sens > 0 else "B"))
    out = []
    for p in piv:
        if out and out[-1][2] == p[2]:
            if (p[2] == "H" and p[0] > out[-1][0]) or (p[2] == "B" and p[0] < out[-1][0]):
                out[-1] = p
        else:
            out.append(p)
    return out


def _proj_abc(z, a, haus):
    sens = -1 if haus else 1
    A = z + sens * 0.382 * abs(z - a)
    B = A - sens * 0.618 * abs(A - z)
    C = B + sens * abs(A - z)
    return [("A", A), ("B", B), ("C", C)]


def elliott(b, seuil=20.0):
    pv_tous = pivots_zigzag(b, seuil)

    for k in range(0, 4):
        pv = pv_tous[:len(pv_tous) - k] if k else pv_tous
        res = _elliott_compter(pv)
        if res:
            if k:
                res["titre"] += "  [dernier comptage valide, %d pivot%s plus tôt : la structure actuelle ne se compte pas encore]" % (k, "s" if k > 1 else "")
                res["projection"] = None
                res["ancien"] = k
            return res
    return None


def _elliott_compter(pv):
    if len(pv) < 4:
        return None
    L = lambda a, c: abs(c[0] - a[0])
    def impulsion(p):
        haus = p[1][0] > p[0][0]
        d = 1 if haus else -1
        w = [L(p[i], p[i + 1]) for i in range(5)]
        ok = (d * (p[2][0] - p[0][0]) > 0 and d * (p[3][0] - p[1][0]) > 0 and d * (p[5][0] - p[3][0]) > 0
              and w[2] >= min(w[0], w[4]) and d * (p[4][0] - p[1][0]) > 0)
        return ok, haus

    if len(pv) >= 6:
        p = pv[-6:]
        ok, haus = impulsion(p)
        if ok:
            a, z = p[0][0], p[5][0]
            ret = lambda f: z - f * (z - a)
            d = 1 if haus else -1
            return {"titre": "Impulsion %s : vague 5 en cours ou finie (le dernier point n'est pas encore confirmé) → ensuite correction A-B-C"
                             % ("haussière" if haus else "baissière"),
                    "points": list(zip(p, ["0", "1", "2", "3", "4", "5"])), "sens_suite": "baisse" if haus else "hausse",
                    "cibles": [(p[4][0] + d * L(p[0], p[1]), "fin de 5 si 5 = 1"), (ret(0.382), "correction 38,2 %"),
                               (ret(0.5), "correction 50 %"), (ret(0.618), "correction 61,8 %")],
                    "projection": _proj_abc(z, a, haus),
                    "suite": "puis reprise de la %s tant que C reste %s %.0f (61,8 %%)" % ("hausse" if haus else "baisse",
                                                                                         "au-dessus de" if haus else "sous", ret(0.618)),
                    "invalidation": (z, "nouveau %s au-delà du point 5 (la 5 s'allonge, correction pas encore commencée)"
                                     % ("plus haut" if haus else "plus bas"))}

    p = pv[-4:]
    haus = p[1][0] > p[0][0]
    d = 1 if haus else -1
    w1, w3 = L(p[0], p[1]), L(p[2], p[3])
    if d * (p[2][0] - p[0][0]) > 0 and d * (p[3][0] - p[1][0]) > 0 and w3 >= w1 * 0.9:
        x3 = p[3][0]
        return {"titre": "Vague 3 %s en cours ou terminée → vague 4 (repli) puis 5" % ("haussière" if haus else "baissière"),
                "points": list(zip(p, ["0", "1", "2", "3"])), "sens_suite": "hausse" if haus else "baisse",
                "cibles": [(p[2][0] + d * 1.618 * w1, "vague 3 = 1,618 × vague 1"), (x3 - d * 0.382 * w3, "vague 4 : repli 38,2 % de la 3"),
                           (x3 - d * 0.382 * w3 + d * w1, "vague 5 ≈ vague 1 depuis la 4")],
                "projection": [("4", x3 - d * 0.382 * w3), ("5", x3 - d * 0.382 * w3 + d * w1)],
                "suite": "puis correction A-B-C après la 5",
                "invalidation": (p[1][0], "vague 4 sous le sommet de la 1" if haus else "vague 4 au-dessus du creux de la 1")}

    a0, a1, b1, c1 = p
    sensA = 1 if a1[0] > a0[0] else -1
    if sensA * (b1[0] - a1[0]) < 0 and abs(b1[0] - a1[0]) < L(a0, a1):
        lgA = L(a0, a1)
        return {"titre": "Correction A-B-C %s : vague C en cours" % ("haussière" if sensA > 0 else "baissière"),
                "points": list(zip(p, ["", "A", "B", "C"])), "sens_suite": "hausse" if sensA > 0 else "baisse",
                "cibles": [(b1[0] + sensA * lgA, "C = A"), (b1[0] + sensA * 1.618 * lgA, "C = 1,618 × A")],
                "projection": [("C", b1[0] + sensA * lgA)],
                "suite": "puis reprise de la tendance précédente (%s)" % ("baisse" if sensA > 0 else "hausse"),
                "invalidation": (a0[0], "retour au-delà du départ de A")}
    return None


def zones_liquidite(prix, b15, b5_jour, ref, tolerance=3.0, portee=250.0):
    brut = []
    for cle, nom, poids in (("pdh", "Plus haut veille", 3), ("pdl", "Plus bas veille", 3), ("pdc", "Clôture veille", 2),
                            ("pwh", "Plus haut semaine", 3), ("pwl", "Plus bas semaine", 3)):
        if ref.get(cle):
            brut.append((ref[cle], nom, poids, 1))
    if ref.get("pdh") and ref.get("pdl") and ref.get("pdc"):
        for k, v in pivots_classiques(ref["pdh"], ref["pdl"], ref["pdc"]).items():
            brut.append((v, "Pivot %s" % k, 2 if k in ("P", "R1", "S1") else 1, 1))
    if b5_jour:
        hj, lj = max(x["h"] for x in b5_jour), min(x["l"] for x in b5_jour)
        brut += [(hj, "Plus haut du jour", 2, 1), (lj, "Plus bas du jour", 2, 1)]
        ouv = b5_jour[0]["o"]
        if ref.get("pdl") and ouv < ref["pdl"]:
            brut.append((ref["pdl"], "Haut de la fenêtre (gap baissier)", 2, 1))
        if ref.get("pdh") and ouv > ref["pdh"]:
            brut.append((ref["pdh"], "Bas de la fenêtre (gap haussier)", 2, 1))
    hs, bs = swings(b15[-120:]) if b15 else ([], [])
    for groupe, nom in ((hs, "Sommet"), (bs, "Creux")):
        pris = [False] * len(groupe)
        for i, (v, _) in enumerate(groupe):
            if pris[i]:
                continue
            amas = [j for j in range(len(groupe)) if not pris[j] and abs(groupe[j][0] - v) <= tolerance]
            for j in amas:
                pris[j] = True
            moy = sum(groupe[j][0] for j in amas) / len(amas)
            if len(amas) >= 2:
                brut.append((moy, "%ss égaux (%d touches)" % (nom, len(amas)), 2 + len(amas), len(amas)))
            else:
                brut.append((moy, "%s 15 min" % nom, 1, 1))
    base = int(prix // 50) * 50
    for k in range(-6, 7):
        r = base + 50 * k
        brut.append((float(r), "Chiffre rond", 2 if r % 100 == 0 else 1, 1))
    brut = [x for x in brut if abs(x[0] - prix) <= portee]

    brut.sort(key=lambda x: x[0])
    zones = []
    for niv, typ, poids, tch in brut:
        if zones and abs(zones[-1]["niveau"] - niv) <= tolerance:
            z = zones[-1]
            z["types"].append(typ); z["force"] += poids; z["touches"] += tch
            z["niveau"] = (z["niveau"] * (len(z["types"]) - 1) + niv) / len(z["types"])
        else:
            zones.append({"niveau": niv, "types": [typ], "force": poids, "touches": tch})
    for z in zones:
        z["cote"] = "dessus" if z["niveau"] > prix else "dessous"
        z["balayee"] = False
        if b5_jour:
            n = z["niveau"]
            if z["cote"] == "dessous":
                z["balayee"] = any(x["l"] < n - 1 for x in b5_jour) and prix > n
            else:
                z["balayee"] = any(x["h"] > n + 1 for x in b5_jour) and prix < n

        z["atteint"], z["heure"] = False, None
        for x in b5_jour:
            if x["l"] - 0.5 <= z["niveau"] <= x["h"] + 0.5:
                z["atteint"] = True
                if not x.get("synth"):
                    z["heure"] = x["t"]
                    break
    return zones


AMPLITUDES_CAC = ""


def proba_atteinte(niveau, prix, haut_j, bas_j, amplitudes, biais_haussier=0.5):
    if not amplitudes:
        return None
    srt = sorted(amplitudes)
    med, p80 = srt[len(srt) // 2], srt[int(0.8 * (len(srt) - 1))]
    if niveau >= prix:
        dist, poids = niveau - prix, biais_haussier
        typ = max(bas_j + med, haut_j + 0.25 * med) - prix
        fort = max(bas_j + p80, haut_j + 0.5 * med) - prix
    else:
        dist, poids = prix - niveau, 1 - biais_haussier
        typ = prix - min(haut_j - med, bas_j - 0.25 * med)
        fort = prix - min(haut_j - p80, bas_j - 0.5 * med)
    typ, fort = max(typ, 1.0), max(fort, typ + 1.0)

    pts = [(0, 0.9), (typ, 0.5), (fort, 0.15), (1.5 * fort, 0.0)]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if dist <= x1:
            p = y0 + (y1 - y0) * (dist - x0) / max(x1 - x0, 1e-9)
            break
    else:
        p = 0.0
    return max(0.0, min(0.95, p * (0.6 + 0.8 * poids)))


def profil_volume(bougies, pas=5.0, n=3):
    hist = {}
    for x in bougies:
        v = x.get("v")
        if not v:
            continue
        cle = round(((x["h"] + x["l"] + x["c"]) / 3) / pas) * pas
        hist[cle] = hist.get(cle, 0) + v
    return sorted(hist.items(), key=lambda kv: -kv[1])[:n]


def figures(b, prec, niveaux, meche_min=6.0, proximite=8.0):
    o, h, l, c = b["o"], b["h"], b["l"], b["c"]
    corps = abs(c - o)
    haut, bas = h - max(o, c), min(o, c) - l
    rng = max(h - l, 0.01)
    res = []

    touches_bas = [n for n in niveaux if l - proximite <= n <= max(o, c) + proximite / 2]
    touches_haut = [n for n in niveaux if min(o, c) - proximite / 2 <= n <= h + proximite]
    nb = min(touches_bas, key=lambda n: abs(n - l)) if touches_bas else None
    nh = min(touches_haut, key=lambda n: abs(n - h)) if touches_haut else None
    if nb is not None and bas >= max(corps, meche_min) and (c - l) / rng >= 0.5:
        res.append(("achat", "Mèche de rachat forte sur %.0f (mèche %.0f pts, clôture %.1f)%s" %
                    (nb, bas, c, " — clôture au-dessus du niveau" if c > nb else " — encore sous le niveau")))
    if nh is not None and haut >= max(corps, meche_min) and (h - c) / rng >= 0.5:
        res.append(("vente", "Mèche de rejet forte sur %.0f (mèche %.0f pts, clôture %.1f)%s" %
                    (nh, haut, c, " — clôture sous le niveau" if c < nh else " — encore au-dessus du niveau")))
    if prec:
        po, pc = prec["o"], prec["c"]
        if pc < po and c > o and o <= pc and c >= po:
            res.append(("achat", "Avalement haussier (corps vert englobe le rouge) à %.1f" % c))
        if pc > po and c < o and o >= pc and c <= po:
            res.append(("vente", "Avalement baissier (corps rouge englobe le vert) à %.1f" % c))
        if pc < po and c > o and c > (po + pc) / 2 and c < po and o <= pc:
            res.append(("achat", "Ligne pénétrante (clôture au-dessus du milieu de la rouge) à %.1f" % c))
        if pc > po and c < o and c < (po + pc) / 2 and c > po and o >= pc:
            res.append(("vente", "Nuage noir (clôture sous le milieu de la verte) à %.1f" % c))
        for n in niveaux:
            if pc < n <= c:
                res.append(("info", "Clôture AU-DESSUS de %.0f (%.1f)" % (n, c)))
            elif pc > n >= c:
                res.append(("info", "Clôture SOUS %.0f (%.1f)" % (n, c)))
    return res



def texte_pdf(chemin):
    try:
        import pypdf
        return "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(chemin).pages)
    except ImportError:
        pass
    import zlib
    data = open(chemin, "rb").read()
    morceaux = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        brut = m.group(1)
        try:
            brut = zlib.decompress(brut)
        except zlib.error:
            pass
        for t in re.findall(rb"\[(.*?)\]\s*TJ|\((.*?)(?<!\\)\)\s*Tj", brut, re.S):
            seg = t[0] or t[1]
            if t[0]:
                seg = b"".join(re.findall(rb"\((.*?)(?<!\\)\)", seg, re.S))
            morceaux.append(seg.decode("latin-1", "ignore"))
        if b"ET" in brut:
            morceaux.append("\n")
    return " ".join(morceaux)


def _nombre(txt):
    txt = txt.strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "")
    if "," in txt and "." in txt:
        txt = txt.replace(".", "").replace(",", ".") if txt.rfind(",") > txt.rfind(".") else txt.replace(",", "")
    else:
        txt = txt.replace(",", ".")
    return float(txt)


def extraire_caracteristiques(texte):
    t = " ".join(texte.split())
    res = {}
    m = re.search(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b", t)
    if m:
        res["isin"] = m.group(1)
    num = r"([0-9][0-9 .,\u202f\xa0]*[0-9])"
    def cherche(motifs):
        for mo in motifs:
            x = re.search(mo + r"[^0-9]{0,60}?" + num, t, re.I)
            if x:
                try:
                    return _nombre(x.group(1))
                except ValueError:
                    pass
        return None
    res["strike"] = cherche([r"prix d.exercice", r"niveau d.exercice", r"strike", r"basispreis"])
    res["barriere"] = cherche([r"barri[eè]re d[ée]sactivante", r"barri[eè]re", r"knock[- ]?out[- ]?barri\w*", r"barrier"])
    par = cherche([r"parit[ée]", r"bezugsverh(?:a|ä|ae)ltnis", r"ratio", r"multiplier"])
    if par:
        res["parite"] = int(round(1 / par)) if par < 1 else int(round(par))
    n_call = len(re.findall(r"\bcall\b|haussier|\blong\b", t, re.I))
    n_put = len(re.findall(r"\bput\b|baissier|\bshort\b", t, re.I))
    if n_call or n_put:
        res["sens"] = "CALL" if n_call >= n_put else "PUT"
    for nom, code in (("CAC 40", "CAC40"), ("DAX", "DAX"), ("NASDAQ", "NAS100"), ("DOW JONES", "DJ"), ("S&P 500", "SP500")):
        if nom.lower() in t.lower():
            res["indice"] = code
            break
    if res.get("barriere") and not res.get("strike"):
        res["strike"] = res["barriere"]
    if res.get("strike") and not res.get("barriere"):
        res["barriere"] = res["strike"]
    return res











DECALAGE_DEFAUT = 0.16


def prix_turbo(cac, strike, parite, sens, decalage=0.0):
    v = (cac - strike) / parite if sens == "CALL" else (strike - cac) / parite
    return max(v + decalage, 0.0)


def cac_depuis_turbo(prix, strike, parite, sens, decalage=0.0):
    return strike + (prix - decalage) * parite if sens == "CALL" else strike - (prix - decalage) * parite


def mesurer_decalage(prix, cac, strike, parite, sens):
    return prix - ((cac - strike) / parite if sens == "CALL" else (strike - cac) / parite)


def decalage_de(t):
    d = t.get("decalage")
    return DECALAGE_DEFAUT if d is None else d


def calculer(t, entree, base, sortie, cible, renforts, ecart, frais, perte_max, renforts_max, coupure=150.0):
    sens, K, P = t["sens"], t["strike"], t["parite"]
    dec = decalage_de(t)
    d = 1 if sens == "CALL" else -1
    alertes = []
    if d * (entree - t["barriere"]) <= 0:
        alertes.append(("bad", "Entrée au-delà de la barrière (%.2f) : le turbo est désactivé à ce niveau." % t["barriere"]))
    elif d * (sortie - t["barriere"]) <= 0:
        alertes.append(("bad", "Niveau de sortie au-delà de la barrière (%.2f) : le turbo serait désactivé avant." % t["barriere"]))
    if d * (entree - sortie) <= 0:
        alertes.append(("bad", "Le niveau de sortie doit être %s l'entrée." % ("sous" if sens == "CALL" else "au-dessus de")))
    for i, (lvl, q) in enumerate(renforts, 1):
        if d * (lvl - entree) > 0:
            alertes.append(("warn", "Renfort %d au-dessus de l'entrée : ce n'est plus un renfort en baisse." % i))
        if d * (lvl - sortie) <= 0:
            alertes.append(("bad", "Renfort %d au-delà du niveau de sortie : il ne doit jamais être exécuté." % i))
    if len(renforts) > renforts_max:
        alertes.append(("bad", "%d renforts prévus pour %d autorisés." % (len(renforts), renforts_max)))

    px_sortie = prix_turbo(sortie, K, P, sens, dec)
    qte = cout = ordres = 0
    paliers = []
    for i, (lvl, q) in enumerate([(entree, base)] + list(renforts)):
        if q <= 0:
            continue
        p = prix_turbo(lvl, K, P, sens, dec) + ecart
        qte += q
        cout += p * q
        ordres += 1
        perte = px_sortie * qte - cout - frais * (ordres + 1)
        paliers.append(("Base" if i == 0 else "+R%d" % i, lvl, p, qte, perte))
    if not qte:
        return None
    pru = cout / qte
    perte = paliers[-1][4]
    gain = prix_turbo(cible, K, P, sens, dec) * qte - cout - frais * (ordres + 1)
    dist_bar = abs(sortie - t["barriere"])
    if dist_bar < 100:
        alertes.append(("bad", "Sortie à %d pts de la barrière : une mèche peut désactiver le turbo." % dist_bar))
    elif dist_bar < 200:
        alertes.append(("warn", "Barrière à %d pts de la sortie : pas de position la nuit." % dist_bar))
    if perte < 0 and 0 < gain / -perte < 1:
        alertes.append(("warn", "Ratio gain/perte %.2f : l'objectif rapporte moins que la sortie ne coûte." % (gain / -perte)))


    c_r = sum((prix_turbo(l, K, P, sens, dec) + ecart) * q for l, q in renforts if q > 0)
    q_r = sum(q for _, q in renforts if q > 0)
    n_r = sum(1 for _, q in renforts if q > 0)
    par_base = prix_turbo(entree, K, P, sens, dec) + ecart - px_sortie
    perte_r = c_r - px_sortie * q_r + frais * (n_r + 2)
    base_max = int((perte_max - perte_r) / par_base // 10 * 10) if par_base > 0 else 0


    px_coupure = max((cout + frais * (ordres + 1) - coupure) / qte, 0.0)
    niveau_coupure = cac_depuis_turbo(px_coupure, K, P, sens, dec)
    if d * (niveau_coupure - sortie) > 0:
        alertes.append(("bad", "La coupure absolue (%.0f €) serait atteinte à %.1f, avant ton niveau de sortie." % (coupure, niveau_coupure)))
    if -perte > perte_max:
        verdict = ("bad", "PLAN REFUSÉ : %.2f € si la sortie est touchée (max %.0f €). Base max : %s."
                   % (perte, -perte_max, base_max if base_max > 0 else "aucune"))
    elif any(a[0] == "bad" for a in alertes):
        verdict = ("bad", "Plan à corriger : une règle est enfreinte (voir alertes).")
    elif alertes:
        verdict = ("warn", "Plan acceptable avec réserves. Perte max %.2f € / %.0f €." % (perte, -perte_max))
    else:
        verdict = ("ok", "Plan conforme. Perte max %.2f € / %.0f €. Sortie totale au niveau prévu, sans discussion." % (perte, -perte_max))
    return {
        "niveau_coupure": niveau_coupure,
        "qte": qte, "cout": cout, "pru": pru, "eur_pt": qte / P, "perte": perte, "gain": gain,
        "levier": entree / ((prix_turbo(entree, K, P, sens, dec) + ecart) * P) if prix_turbo(entree, K, P, sens, dec) + ecart > 0 else 0,
        "point_mort": cac_depuis_turbo(pru, K, P, sens, dec), "dist_bar": dist_bar, "paliers": paliers,
        "alertes": alertes, "verdict": verdict, "base_max": base_max, "px_sortie": px_sortie,
    }


COULEURS_BOUTONS = {"bleu": ("#1f5fbf", "#174a96"), "vert": ("#1f7a3a", "#165c2b"), "rouge": ("#b3261e", "#8c1d17"),
                    "orange": ("#c26a00", "#9a5400"), "gris": ("#5d6b66", "#47524e"), "violet": ("#6a3fb5", "#52308e")}



THEME = ["Héliotrope"]
PALETTES = {
    "Classique": {"fond": "#ffffff", "grille": "#f0f3fa", "texte": "#131722", "axe": "#6a6d78", "hausse": "#26a69a", "baisse": "#ef5350",
                  "croix": "#9598a1", "bord": "#e0e3eb", "accent": "#2962ff", "accent_clair": "#dbe4ff", "or": "#2962ff", "sma200": "#000000",
                  "creuses": False, "barre": "#f3f5f4", "barre_actif": "#dfe2e8", "barre_txt": "#434651", "barre_txt_actif": "#131722"},
    "Héliotrope": {"fond": "#fbf8f1", "grille": "#ece4d3", "texte": "#2b2238", "axe": "#8a8295", "hausse": "#2f7d5b", "baisse": "#b5483c",
                   "croix": "#9a90a8", "bord": "#e4dccb", "accent": "#7b5ea7", "accent_clair": "#e9e1f3", "or": "#d4a62a", "sma200": "#7b5ea7",
                   "creuses": False, "barre": "#3b2f55", "barre_actif": "#d4a62a", "barre_txt": "#f3e9d2", "barre_txt_actif": "#3b2f55"},

    "Net": {"fond": "#ffffff", "grille": "#f0f3fa", "texte": "#131722", "axe": "#6a6d78", "hausse": "#089981", "baisse": "#f23645",
                    "croix": "#9598a1", "bord": "#e0e3eb", "accent": "#2962ff", "accent_clair": "#dbe4ff", "or": "#2962ff", "sma200": "#000000",
                    "creuses": False, "tv": True, "barre": "#f3f5f4", "barre_actif": "#dfe2e8", "barre_txt": "#434651", "barre_txt_actif": "#131722"},
    "Nuit": {"fond": "#131722", "grille": "#1e222d", "texte": "#d1d4dc", "axe": "#787b86", "hausse": "#26a69a", "baisse": "#ef5350",
                           "croix": "#787b86", "bord": "#2a2e39", "accent": "#2962ff", "accent_clair": "#1c2a52", "or": "#2962ff", "sma200": "#d1d4dc",
                           "creuses": False, "tv": True, "barre": "#1e222d", "barre_actif": "#2a2e39", "barre_txt": "#b2b5be", "barre_txt_actif": "#ffffff"}}
LIB_UT = {"3m": "3 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 h", "4h": "4 h", "D": "Jour", "W": "Sem.", "M": "Mois",
          "1J": "1 jour", "5J": "Semaine", "1M": "1 mois", "3M": "3 mois", "6M": "6 mois", "1A": "1 an"}
LIB_UT_COURT = {"D": "J", "W": "S", "M": "M"}
LIB_STRUCT = {"HH": "SH", "LH": "SB", "HL": "CH", "LL": "CB"}


def palette():
    return PALETTES.get(THEME[0], PALETTES["Héliotrope"])


THEMES_ANCIENS = {}






NUIT = {"fond": "#16181f", "fond2": "#1f222b", "champ": "#262a35", "texte": "#d8d9de", "texte2": "#9a9cab",
        "bord": "#343846", "selection": "#45386b", "ruban": "#101217", "ruban_survol": "#262a35", "onglet_txt": "#c9b8f0"}
NUIT_OPTIONS_FOND = ("background", "activebackground", "highlightbackground", "troughcolor", "selectcolor")
NUIT_OPTIONS_TEXTE = ("foreground", "activeforeground", "insertbackground", "disabledforeground", "highlightcolor")
NUIT_INTERVALLE_MS = 1500


def _hex(r, g, b):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v * 255)))) for v in (r, g, b))


class ModeNuit:

    def __init__(self, app):
        self.app = app
        self.actif = False
        self.origines = {}
        self.memo = {}
        self.theme_ttk_jour = ttk.Style(app).theme_use()
        self.souris_appuyee = False
        app.bind_all("<ButtonPress>", lambda e: setattr(self, "souris_appuyee", True), add="+")
        app.bind_all("<ButtonRelease>", lambda e: setattr(self, "souris_appuyee", False), add="+")


    def convertir(self, couleur, role):
        cle = (couleur, role)
        if cle in self.memo:
            return self.memo[cle]
        try:
            r, g, b = (v / 65535 for v in self.app.winfo_rgb(couleur))
        except tk.TclError:
            self.memo[cle] = couleur
            return couleur
        import colorsys
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        res = couleur
        if role == "fond" and couleur.lower() == RUBAN_FOND:
            res = NUIT["ruban"]
        elif (role == "fond" and l > 0.55) or (role == "aplat" and l > 0.8):
            res = _hex(*colorsys.hls_to_rgb(h, 0.08 + (1 - l) * 0.5, min(s, 0.25)))
        elif role == "texte" and l < 0.45:
            res = _hex(*colorsys.hls_to_rgb(h, 0.92 - l * 0.6, min(s, 0.6)))
        self.memo[cle] = res
        return res


    def _widgets(self, w):
        yield w
        for c in w.winfo_children():
            yield from self._widgets(c)

    def _recolorer(self, w):
        chemin = str(w)
        orig = self.origines.setdefault(chemin, {})
        for role, options in (("fond", NUIT_OPTIONS_FOND), ("texte", NUIT_OPTIONS_TEXTE)):
            for opt in options:
                try:
                    val = str(w.cget(opt))
                except (tk.TclError, ValueError):
                    continue
                if not val.startswith("#") and not val.isalpha():
                    continue
                nuit = self.convertir(val, role)
                if nuit != val:
                    if orig.get(opt, (None, None))[1] != val:
                        orig[opt] = (val, nuit)
                    try:
                        w.configure(**{opt: nuit})
                    except tk.TclError:
                        pass
        self._recolorer_etiquettes(w)

    def _recolorer_etiquettes(self, w):
        cls = w.winfo_class()
        if cls not in ("Treeview", "Text"):
            return
        try:
            noms = w.tk.splitlist(w.tk.call(w, "tag", "names"))
        except tk.TclError:
            return
        orig = self.origines.setdefault(str(w) + "#tags", {})
        for tag in noms:
            for opt, role in (("foreground", "texte"), ("background", "fond")):
                try:
                    val = str(w.tag_cget(tag, opt) if cls == "Text" else w.tag_configure(tag, opt))
                except tk.TclError:
                    continue
                if not val.startswith("#"):
                    continue
                nuit = self.convertir(val, role)
                if nuit != val:
                    if orig.get((tag, opt), (None, None))[1] != val:
                        orig[(tag, opt)] = (val, nuit)
                    w.tag_configure(tag, **{opt: nuit})

    def _tout_recolorer(self):
        if not self.actif:
            return
        if self.souris_appuyee:
            self.app.after(300, self._tout_recolorer)
            return
        try:
            for w in self._widgets(self.app):
                self._recolorer(w)
                if isinstance(w, tk.Toplevel):
                    self._barre_titre(w, True)
        except tk.TclError:
            pass
        self.app.after(NUIT_INTERVALLE_MS, self._tout_recolorer)


    def _canevas(self, actif):
        if actif and not hasattr(tk.Canvas, "_create_jour"):
            mn = self
            tk.Canvas._create_jour, tk.Canvas._configure_jour = tk.Canvas._create, tk.Canvas.configure

            def convertir_options(kw, texte):


                theme = {str(v).lower() for v in palette().values()} - {"#ffffff"}
                for opt in ("fill", "outline", "activefill"):
                    val = kw.get(opt)
                    if opt == "outline" and isinstance(val, str) and val.lower() in ("#ffffff", "white"):
                        continue
                    if isinstance(val, str) and val.startswith("#") and (texte or val.lower() not in theme):
                        kw[opt] = mn.convertir(val, "texte" if texte and opt != "outline" else "aplat")

            def _create(cv, itemType, args, kw):
                if args and isinstance(args[-1], dict):
                    args, kw = args[:-1], dict(args[-1], **kw)
                kw = dict(kw)
                convertir_options(kw, itemType == "text")
                return tk.Canvas._create_jour(cv, itemType, args, kw)

            def configure(cv, cnf=None, **kw):
                for opt in ("bg", "background"):
                    if isinstance(kw.get(opt), str):
                        kw[opt] = mn.convertir(kw[opt], "fond")
                return tk.Canvas._configure_jour(cv, cnf, **kw)
            tk.Canvas._create, tk.Canvas.configure, tk.Canvas.config = _create, configure, configure
        elif not actif and hasattr(tk.Canvas, "_create_jour"):
            tk.Canvas._create = tk.Canvas._create_jour
            tk.Canvas.configure = tk.Canvas.config = tk.Canvas._configure_jour
            del tk.Canvas._create_jour, tk.Canvas._configure_jour


    def _styles_nuit(self):
        s = ttk.Style(self.app)
        s.theme_use("clam")
        N = NUIT
        s.configure(".", background=N["fond"], foreground=N["texte"], fieldbackground=N["champ"], bordercolor=N["bord"],
                    lightcolor=N["fond2"], darkcolor=N["fond"], troughcolor=N["fond2"], selectbackground=N["selection"],
                    selectforeground="#ffffff", insertcolor=N["texte"], arrowcolor=N["texte"], focuscolor=N["bord"])
        s.map(".", background=[("disabled", N["fond"]), ("active", N["champ"])], foreground=[("disabled", N["texte2"])])
        s.configure("TButton", background=N["fond2"])
        for cls in ("TCheckbutton", "TRadiobutton"):
            s.configure(cls, indicatorbackground=N["champ"], indicatorforeground=N["onglet_txt"])
            s.map(cls, indicatorbackground=[("pressed", N["bord"]), ("selected", N["champ"])])
        s.configure("TEntry", fieldbackground=N["champ"], foreground=N["texte"])
        s.configure("TCombobox", fieldbackground=N["champ"], foreground=N["texte"], background=N["fond2"])
        s.map("TCombobox", fieldbackground=[("readonly", N["champ"])], foreground=[("readonly", N["texte"])],
              selectbackground=[("readonly", N["champ"])], selectforeground=[("readonly", N["texte"])])
        s.configure("Treeview", background=N["fond2"], fieldbackground=N["fond2"], foreground=N["texte"])
        s.map("Treeview", background=[("selected", N["selection"])], foreground=[("selected", "#ffffff")])
        s.configure("Treeview.Heading", background=N["champ"], foreground=N["texte"])
        s.map("Treeview.Heading", background=[("active", N["bord"])])
        s.configure("TLabelframe.Label", foreground=N["onglet_txt"])
        s.configure("TNotebook", background=N["fond"])
        s.configure("TNotebook.Tab", background=N["fond2"], foreground=N["texte2"])
        s.map("TNotebook.Tab", background=[("selected", N["fond"])], foreground=[("selected", N["onglet_txt"])])
        s.configure("Big.TLabel", font=("Segoe UI", 11, "bold"))
        self.app._style_ruban()
        s.configure("Ruban.TNotebook", background=N["ruban"])
        s.configure("Ruban.TNotebook.Tab", background=N["ruban"], foreground=N["texte2"])
        s.map("Ruban.TNotebook.Tab", background=[("selected", N["fond"]), ("active", N["ruban_survol"])],
              foreground=[("selected", N["onglet_txt"])])

        for cle, val in (("*Background", N["fond"]), ("*Foreground", N["texte"]), ("*Text.Background", N["fond2"]),
                         ("*Listbox.Background", N["champ"]), ("*Menu.Background", N["fond2"]), ("*Menu.Foreground", N["texte"]),
                         ("*Menu.activeBackground", N["selection"]), ("*TCombobox*Listbox.Background", N["champ"]),
                         ("*TCombobox*Listbox.Foreground", N["texte"]), ("*selectBackground", N["selection"])):
            self.app.option_add(cle, val)

    def _styles_jour(self):
        self.app.option_clear()
        ttk.Style(self.app).theme_use(self.theme_ttk_jour)

    def _barre_titre(self, fenetre, sombre):
        if os.name != "nt":
            return
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(fenetre.winfo_id())
            val = ctypes.c_int(1 if sombre else 0)
            if getattr(fenetre, "_nuit_titre", None) == sombre:
                return
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
            fenetre._nuit_titre = sombre
            fenetre.wm_attributes("-alpha", 0.99)
            fenetre.after(30, lambda: fenetre.wm_attributes("-alpha", 1.0))
        except Exception:
            pass


    def appliquer(self, nuit):
        app = self.app
        if nuit == self.actif:
            return
        self.actif = nuit
        if nuit:
            if app.cfg["theme"].get() != "Nuit":
                app.cfg["theme_jour"].set(app.cfg["theme"].get())
            app.cfg["theme"].set("Nuit")
            self._styles_nuit()
            self._canevas(True)
            self._barre_titre(app, True)
            self._tout_recolorer()
        else:
            app.cfg["theme"].set(app.cfg["theme_jour"].get() if app.cfg["theme_jour"].get() in PALETTES else "Héliotrope")
            self._styles_jour()
            self._canevas(False)
            self._barre_titre(app, False)
            for chemin, opts in list(self.origines.items()):
                nom, _, tags = chemin.partition("#")
                try:
                    w = app.nametowidget(nom)
                except KeyError:
                    continue
                for opt, (orig, nuit_) in opts.items():
                    try:
                        if tags:
                            w.tag_configure(opt[0], **{opt[1]: orig})
                        elif str(w.cget(opt)) == nuit_:
                            w.configure(**{opt: orig})
                    except tk.TclError:
                        pass
                if isinstance(w, tk.Toplevel):
                    self._barre_titre(w, False)
            self.origines.clear()
        app.cfg["mode_nuit"].set(nuit)
        THEME[0] = app.cfg["theme"].get()
        app._redessiner_graphiques()




DONNEES_PERSO = [

    ("reglages.json", "Réglages", "capital, plan de trade, niveaux, turbos suivis, actifs ajoutés, préférences, "
     "favoris de fenêtre (indicateurs et dessins), alertes de prix", "jusqu'à effacement"),
    ("journal_transactions.json, journal_notes.json", "Journal de trading", "transactions importées du courtier, commentaires", "jusqu'à effacement"),
    ("turbos.json", "Référentiel", "turbos consultés ou tradés (ISIN, barrière)", "jusqu'à effacement"),
    ("sous_jacents_perso.json", "Recherche de turbos", "sous-jacents SG ajoutés à la main (nom, code SG), aucune donnée personnelle",
     "jusqu'à « Retirer » ou effacement"),
    ("veille_log.csv", "Journal des alertes", "alertes et messages du veilleur, erreurs du logiciel (type, fonction, ligne)",
     "purgé automatiquement (durée réglable)"),
    ("bougies_*.json, recap_series.json, archive_bougies/", "Cours", "bougies et cours lus (données de marché)",
     "1 500 bougies max / séance du jour ; archive du backtest sans limite (effaçable)"),
    ("dessins.json", "Dessins", "lignes et zones tracées sur les graphiques", "jusqu'à effacement"),
    ("news_traductions.json", "Cache", "titres d'actualité et leur traduction (Ollama, local)", "2 000 titres max"),
    ("coffre de Windows (« <nom du logiciel>/E-mail ») + reglages.json (mail_dest)", "E-mail des alertes",
     "adresse d'envoi, serveur et mot de passe (coffre, chiffrés par Windows) ; adresse du destinataire (réglages). "
     "Envoyés seulement au serveur d'e-mail choisi, en connexion chiffrée ; jamais écrits dans le journal",
     "jusqu'à « Effacer le compte » / adresse vidée"),
    ("*.bak, *.illisible-date", "Copies de sécurité", "version précédente des réglages, du journal et du référentiel ; "
     "fichier abîmé mis de côté", "jusqu'à effacement (effacées avec le fichier d'origine)"),
    ("indicateurs_autorises.json", "Sécurité", "empreintes des indicateurs que tu as autorisés (aucune donnée personnelle)",
     "jusqu'à effacement")]
SERVICES_EXTERNES = ("Sources de marché interrogées (adresse IP du PC visible par elles, aucune donnée personnelle envoyée) : "
                     "sgbourse.fr et produitsdebourse.bnpparibas.fr (prix des turbos), Yahoo Finance (cours, historiques, recherche), "
                     "Twelve Data et Finnhub (cours ; seulement si vous fournissez une clé d'API, envoyée à ce service seul avec le symbole demandé), "
                     "abcbourse.fr (veille du CAC), flux RSS d'actualité, agenda Forex Factory, chiffres officiels US du BLS (bls.gov). Traduction : Ollama sur ce PC (rien ne sort). "
                     "Aucun cookie publicitaire, aucune mesure d'audience, aucun compte.")


def purger_log(jours):
    ch = os.path.join(DOSSIER, "veille_log.csv")
    try:
        lim = (dt.datetime.now() - dt.timedelta(days=jours)).isoformat()
        with open(ch, encoding="utf-8") as f:
            lignes = f.readlines()
        garde = [l for l in lignes if l[:19] >= lim[:19]]
        if len(garde) != len(lignes):
            with open(ch + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(garde)
            os.replace(ch + ".tmp", ch)
        return len(lignes) - len(garde)
    except OSError:
        return 0


def _avec_copies(motif):
    return [motif, motif + ".bak*", motif + ".illisible-*"]


class barre_unites(tk.Frame):
    def __init__(self, parent, unites, lire, choisir, side="left", vertical=False, court=False, textes=None, taille=10):
        super().__init__(parent, bg=couleurs_barre()["fond"], padx=1, pady=2)
        self.lire, self.choisir, self.btn, self.taille = lire, choisir, {}, taille
        for u in unites:
            txt = LIB_UT.get(u, u) if THEME[0] == "Héliotrope" else u
            if court:
                txt = LIB_UT_COURT.get(u, u)
            if textes and u in textes:
                txt = textes[u]

            b = pastille(self, txt, lambda u=u: (self.choisir(u), self.rafraichir()), allume=lambda u=u: self.lire() == u,
                         police=("Segoe UI", taille))
            if vertical:
                b.pack(side="top", fill="x", pady=1)
            else:
                b.pack(side="left", padx=0)
            self.btn[u] = b
        self.pack(side=side, padx=6)
        self.rafraichir()

    def rafraichir(self):
        self.config(bg=couleurs_barre()["fond"])
        for b in self.btn.values():
            b.rafraichir()





ICONE_UNITES = 22.0
_ICONES_CACHE = {}


def _icone_formes(nom):
    F = []

    def L(x0, y0, x1, y1, w=1.4, a=1.0, c=None):
        F.append(("l", x0, y0, x1, y1, w, a, c))

    def P(pts, w=1.4, ferme=False, a=1.0, c=None):
        for (xa, ya), (xb, yb) in zip(pts, pts[1:] + (pts[:1] if ferme else [])):
            L(xa, ya, xb, yb, w, a, c)

    def C(cx, cy, r, w=1.3, a=1.0):
        F.append(("c", cx, cy, r, w, a, None))

    def D(cx, cy, r, a=1.0, c=None):
        F.append(("d", cx, cy, r, 0, a, c))

    def A(x0, y0, x1, y1, a=1.0, c=None):
        F.append(("f", x0, y0, x1, y1, a, c))

    def R(x0, y0, x1, y1, w=1.3, a=1.0):
        P([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], w, True, a)

    def T(x0, y0, x1, y1, plein=2.2, vide=1.8, w=1.2, a=1.0):
        lg = math.hypot(x1 - x0, y1 - y0)
        s = 0.0
        while s < lg:
            e = min(s + plein, lg)
            L(x0 + (x1 - x0) * s / lg, y0 + (y1 - y0) * s / lg, x0 + (x1 - x0) * e / lg, y0 + (y1 - y0) * e / lg, w, a)
            s = e + vide

    def fleche(x0, y0, x1, y1, w=1.3):
        L(x0, y0, x1, y1, w)
        ang, lg = math.atan2(y1 - y0, x1 - x0), 3.2
        for d_ in (2.5, -2.5):
            L(x1, y1, x1 - lg * math.cos(ang + d_ * 0.3), y1 - lg * math.sin(ang + d_ * 0.3), w)

    def crayon(dx=0.0, dy=0.0):
        P([(4.5 + dx, 15.5 + dy), (13.5 + dx, 6.5 + dy), (15.5 + dx, 8.5 + dy), (6.5 + dx, 17.5 + dy)], 1.2, True)
        P([(4.5 + dx, 15.5 + dy), (3.6 + dx, 18.4 + dy), (6.5 + dx, 17.5 + dy)], 1.2)
    if nom == "↖":
        P([(6, 3), (6, 17.5), (9.6, 14.2), (12.2, 19.5), (14.6, 18.4), (12, 13.2), (16.8, 13.2)], 1.3, True)
    elif nom == "╱ Tendance":
        L(5.4, 16.6, 16.6, 5.4); C(4, 18, 2); C(18, 4, 2)
    elif nom == "→ Rayon":
        C(4.5, 11, 2); fleche(6.5, 11, 19.5, 11)
    elif nom == "— Horizontale":
        L(2, 11, 8.6, 11); L(13.4, 11, 20, 11); C(11, 11, 2.4)
    elif nom == "│ Verticale":
        L(11, 2, 11, 8.6); L(11, 13.4, 11, 20); C(11, 11, 2.4)
    elif nom == "Fibo":
        L(7, 4, 20, 4, 1.2); L(2.5, 9, 20, 9, 1.2); L(2.5, 13.5, 20, 13.5, 1.2); L(7, 18, 20, 18, 1.2); C(4.2, 4, 1.8); C(4.2, 18, 1.8)
    elif nom == "Extension de Fibonacci":
        P([(3, 19), (7, 9), (11, 14)], 1.2); D(3, 19, 1.5); D(7, 9, 1.5); D(11, 14, 1.5)
        for yy in (4, 8, 12):
            L(13.5, yy, 20, yy, 1.2)
    elif nom == "Canal de Fibonacci":
        L(2.5, 12.5, 12.5, 2.5, 1.3); T(5.5, 16.5, 16.5, 5.5); L(9.5, 19.5, 19.5, 9.5, 1.3); D(2.5, 12.5, 1.4); D(12.5, 2.5, 1.4)
    elif nom == "Fuseau horaire de Fibonacci":
        for xx in (3, 5, 7.5, 11, 17.5):
            L(xx, 4, xx, 19, 1.2)
        D(3, 4, 1.4)
    elif nom == "Éventail de Fibonacci":
        for yy in (3, 8, 12.5, 16.5):
            L(3, 19, 19.5, yy, 1.1)
        T(19.5, 3, 19.5, 19, 1.6, 1.6, 1.0); D(3, 19, 1.6)
    elif nom == "Boîte de Gann":
        R(3, 3, 19, 19, 1.3)
        for v in (8.3, 13.7):
            L(3, v, 19, v, 0.9, 0.7); L(v, 3, v, 19, 0.9, 0.7)
        L(3, 19, 19, 3, 1.0, 0.85)
    elif nom == "Éventail de Gann":
        for xx, yy in ((19.5, 3), (19.5, 9), (19.5, 14), (14, 2.5), (8.5, 2.5)):
            L(3, 19, xx, yy, 1.1)
        D(3, 19, 1.6)
    elif nom == "▭ Zone":
        A(3, 6, 19, 16, 0.16); R(3, 6, 19, 16, 1.3); D(3, 6, 1.6); D(19, 16, 1.6)
    elif nom in ("Position longue", "Position courte"):
        haut, bas = ("#089981", "#f23645") if nom == "Position longue" else ("#f23645", "#089981")
        A(4, 3, 18, 11, 0.30, haut); A(4, 11, 18, 19, 0.30, bas); R(4, 3, 18, 19, 1.1); L(4, 11, 18, 11, 1.5)
        if nom == "Position longue":
            fleche(11, 9.5, 11, 4.6, 1.2)
        else:
            fleche(11, 12.5, 11, 17.4, 1.2)
    elif nom == "Plage de prix":
        L(5, 3, 17, 3, 1.3); L(5, 19, 17, 19, 1.3); fleche(11, 11, 11, 5); fleche(11, 11, 11, 17)
    elif nom == "Plage de dates":
        L(3, 5, 3, 17, 1.3); L(19, 5, 19, 17, 1.3); fleche(11, 11, 5, 11); fleche(11, 11, 17, 11)
    elif nom == "Mesurer":
        P([(2, 15), (15, 2), (20, 7), (7, 20)], 1.3, True)
        for i, t in enumerate((0.2, 0.35, 0.5, 0.65, 0.8)):
            x_, y_ = 2 + 13 * t, 15 - 13 * t
            lg = 4.0 if i % 2 == 0 else 2.4
            L(x_, y_, x_ + lg * 0.707, y_ + lg * 0.707, 1.1)
    elif nom == "aimant":
        L(5.5, 4, 5.5, 10.5, 2.6); L(16.5, 4, 16.5, 10.5, 2.6)
        pts = [(11 + 5.5 * math.cos(math.pi * k / 10), 10.5 + 5.5 * math.sin(math.pi * k / 10)) for k in range(11)]
        P(pts, 2.6)
        A(3.9, 2.6, 7.1, 5.2, 1.0, "#f23645"); A(14.9, 2.6, 18.1, 5.2, 1.0, "#2962ff")
    elif nom == "garder":
        crayon(-1, -2)
        R(13, 14, 19.5, 19.5, 1.1)
        P([(14.5 + 1.75 * (1 + math.cos(math.pi + math.pi * k / 8)), 14 - 1.9 * math.sin(math.pi * k / 8)) for k in range(9)], 1.1)
    elif nom in ("oeil", "oeil_barre"):
        P([(11 + 8.5 * math.cos(2 * math.pi * k / 24), 11 + 4.8 * math.sin(2 * math.pi * k / 24)) for k in range(24)], 1.3, True)
        C(11, 11, 2.6); D(11, 11, 1.1)
        if nom == "oeil_barre":
            L(4, 18, 18, 4, 1.5)
    elif nom == "corbeille":
        L(4, 6, 18, 6, 1.3); P([(9, 6), (9, 3.6), (13, 3.6), (13, 6)], 1.2)
        P([(6, 6), (7, 19), (15, 19), (16, 6)], 1.3); L(9.5, 9, 9.5, 16, 1.0); L(12.5, 9, 12.5, 16, 1.0)
    elif nom == "Motif XABCD":
        P([(2, 15), (6, 5), (10, 12), (15, 4), (20, 16)], 1.2)
        for p_ in ((2, 15), (6, 5), (10, 12), (15, 4), (20, 16)):
            D(*p_, 1.3)
    elif nom == "Motif ABCD":
        P([(3, 16), (8, 5), (13, 12), (19, 3)], 1.2)
        for p_ in ((3, 16), (8, 5), (13, 12), (19, 3)):
            D(*p_, 1.3)
    elif nom == "Tête et épaules":
        P([(2, 17), (5, 10), (8, 14), (11, 4), (14, 14), (17, 10), (20, 17)], 1.2); T(4, 14, 18, 14, 1.6, 1.4, 1.0)
    elif nom == "Elliott impulsion":
        P([(2, 18), (6, 11), (9, 14), (14, 5), (17, 9), (20, 3)], 1.2)
        for p_ in ((6, 11), (9, 14), (14, 5), (17, 9), (20, 3)):
            D(*p_, 1.2)
    elif nom == "Elliott correction":
        P([(3, 4), (9, 15), (13, 9), (19, 19)], 1.2)
        for p_ in ((9, 15), (13, 9), (19, 19)):
            D(*p_, 1.2)
    elif nom == "Lignes cycliques":
        for xx in (3, 8, 13, 18):
            L(xx, 4, xx, 18, 1.2)
        L(3, 18.5, 8, 18.5, 1.6)
    elif nom == "Cycles de temps":
        for x0_ in (2, 8, 14):
            P([(x0_ + 3 + 3 * math.cos(math.pi * k / 8), 15 - 4 * math.sin(math.pi * k / 8)) for k in range(9)], 1.2)
        L(2, 15.5, 20, 15.5, 1.0, 0.6)
    elif nom == "Ligne sinusoïdale":
        P([(2 + t_, 11 - 5.5 * math.sin(t_ / 18.0 * 3 * math.pi)) for t_ in [i * 0.75 for i in range(25)]], 1.4)
    elif nom == "Flèche":
        fleche(4.5, 17.5, 17.5, 4.5, 1.4); D(4.5, 17.5, 1.5)
    elif nom == "Marqueur fléché":
        P([(5, 16), (12.5, 8.5), (10.5, 6.5), (17.5, 4.5), (15.5, 11.5), (13.5, 9.5), (6, 17)], 1.2, True)
    elif nom == "Flèche vers le haut":
        P([(11, 3), (18, 10), (14, 10), (14, 19), (8, 19), (8, 10), (4, 10)], 1.3, True)
    elif nom == "Flèche vers le bas":
        P([(11, 19), (18, 12), (14, 12), (14, 3), (8, 3), (8, 12), (4, 12)], 1.3, True)
    elif nom == "Cercle":
        C(11, 11, 7.5, 1.3); D(11, 11, 1.3)
    elif nom == "Ellipse":
        P([(11 + 8.5 * math.cos(2 * math.pi * k / 24), 11 + 5.5 * math.sin(2 * math.pi * k / 24)) for k in range(24)], 1.3, True)
    elif nom == "Triangle":
        P([(4, 17), (11, 4.5), (18, 17)], 1.3, True); D(4, 17, 1.4); D(11, 4.5, 1.4); D(18, 17, 1.4)
    elif nom == "Texte":
        L(5, 5, 17, 5, 1.7); L(11, 5, 11, 18, 1.7); L(8.5, 18, 13.5, 18, 1.3)
    elif nom == "Note":
        R(4, 3, 18, 13, 1.2); L(7, 6.5, 15, 6.5, 1.0); L(7, 9.5, 13, 9.5, 1.0); L(11, 13, 11, 17, 1.2); D(11, 18.5, 1.6)
    elif nom == "Étiquette de prix":
        P([(3, 8), (15, 8), (19.5, 11), (15, 14), (3, 14)], 1.3, True); D(6.5, 11, 1.1)
    elif nom == "Drapeau":
        L(6, 3, 6, 19.5, 1.4); P([(6, 4), (17.5, 7), (6, 10.5)], 1.3, True)
    elif nom == "cloche":
        P([(6, 15), (6.4, 9.5), (8, 6.2), (11, 4.8), (14, 6.2), (15.6, 9.5), (16, 15)], 1.3)
        L(4.5, 15.5, 17.5, 15.5, 1.3); L(11, 3, 11, 4.8, 1.3); P([(9.2, 17.4), (11, 18.9), (12.8, 17.4)], 1.3)
    elif nom == "replay":
        P([(11, 6), (4, 11), (11, 16)], 1.3, True); P([(18, 6), (11, 11), (18, 16)], 1.3, True)
    elif nom in ("annuler", "retablir"):
        s_ = 1 if nom == "annuler" else -1
        X = lambda v: v if s_ > 0 else 22 - v
        P([(X(11 + 5.5 * math.cos(math.pi * k / 10)), 12 - 5.5 * math.sin(math.pi * k / 10)) for k in range(11)], 1.4)
        L(X(5.5), 12.4, X(3.2), 9.6, 1.4); L(X(5.5), 12.4, X(8.2), 10.1, 1.4); L(X(16.5), 12, X(16.5), 17.5, 1.4)
    elif nom == "vue":
        for (a_, b_, c_) in (((4, 9), (4, 4), (9, 4)), ((13, 4), (18, 4), (18, 9)), ((4, 13), (4, 18), (9, 18)), ((18, 13), (18, 18), (13, 18))):
            P([a_, b_, c_], 1.4)
    elif nom == "actualiser":
        P([(11 + 6 * math.cos(math.radians(a_)), 11 + 6 * math.sin(math.radians(a_))) for a_ in range(30, 331, 20)], 1.4)
        xe, ye = 11 + 6 * math.cos(math.radians(330)), 11 + 6 * math.sin(math.radians(330))
        L(xe, ye, xe + 0.6, ye - 4.2, 1.4); L(xe, ye, xe - 4, ye - 1.2, 1.4)
    elif nom == "etoile":
        P([(11 + (7.5 if k % 2 == 0 else 3.2) * math.cos(math.radians(-90 + 36 * k)),
            11.6 + (7.5 if k % 2 == 0 else 3.2) * math.sin(math.radians(-90 + 36 * k))) for k in range(10)], 1.2, True)
    elif nom == "plus":
        L(11, 5, 11, 17, 1.5); L(5, 11, 17, 11, 1.5)
    elif nom == "loupe":
        C(9.5, 9.5, 5, 1.4); L(13.3, 13.3, 18, 18, 1.8)
    elif nom == "reglages":
        C(11, 11, 2.6, 1.3); C(11, 11, 5.6, 1.3)
        for k in range(8):
            a_ = math.pi * k / 4
            L(11 + 5.6 * math.cos(a_), 11 + 5.6 * math.sin(a_), 11 + 7.8 * math.cos(a_), 11 + 7.8 * math.sin(a_), 2.0)
    elif nom == "croix":
        L(6, 6, 16, 16, 1.4); L(16, 6, 6, 16, 1.4)
    elif nom == "chevron_bas":
        P([(7, 9), (11, 13), (15, 9)], 1.6)
    elif nom == "chevron_droite":
        P([(9, 7), (13, 11), (9, 15)], 1.6)
    elif nom == "chevron_haut":
        P([(7, 13), (11, 9), (15, 13)], 1.6)
    elif nom.startswith("couleur:"):
        crayon(0, -2.5)
        A(3, 17.5, 19, 20.5, 1.0, nom.split(":", 1)[1])
    elif nom.startswith("largeur:"):
        n_ = nom.split(":", 1)[1]
        for i, (yy, ww) in enumerate(((5, 1.0), (10, 2.0), (16, 3.2))):
            L(3, yy, 19, yy, ww, 1.0 if str(i + 1) == n_ or (n_ == "4" and i == 2) else 0.35)
    elif nom.startswith("trait:"):
        st = nom.split(":", 1)[1]
        if st == "tirets":
            T(2.5, 11, 19.5, 11, 4.0, 2.4, 1.8)
        elif st == "pointillés":
            for xx in (3.5, 7.5, 11.5, 15.5, 19):
                D(xx, 11, 1.1)
        else:
            L(2.5, 11, 19.5, 11, 1.8)
    return F


def _rvb(c):
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def icone_trait(nom, couleur, fond, taille):
    cle = (nom, couleur, fond, taille)
    if cle in _ICONES_CACHE:
        return _ICONES_CACHE[cle]
    formes = _icone_formes(nom)
    if not formes:
        return None
    try:
        bg, fg = _rvb(fond), _rvb(couleur)
        formes = [f[:-1] + (_rvb(f[-1]) if f[-1] else fg,) for f in formes]
    except (ValueError, IndexError):
        return None
    k = taille / ICONE_UNITES
    lignes = []
    for py in range(taille):
        y = (py + 0.5) / k
        ligne = []
        for px in range(taille):
            x = (px + 0.5) / k
            r, g, b = bg
            for f in formes:
                if f[0] == "l":
                    _, x0, y0, x1, y1, w, a, cc = f
                    lx, ly = x1 - x0, y1 - y0
                    u = max(0.0, min(1.0, ((x - x0) * lx + (y - y0) * ly) / max(lx * lx + ly * ly, 1e-9)))
                    cov = (w / 2 - math.hypot(x0 + u * lx - x, y0 + u * ly - y)) * k + 0.5
                elif f[0] == "c":
                    _, cx, cy, rr, w, a, cc = f
                    cov = (w / 2 - abs(math.hypot(x - cx, y - cy) - rr)) * k + 0.5
                elif f[0] == "d":
                    _, cx, cy, rr, _w, a, cc = f
                    cov = (rr - math.hypot(x - cx, y - cy)) * k + 0.5
                else:
                    _, x0, y0, x1, y1, a, cc = f
                    cov = -max(x0 - x, x - x1, y0 - y, y - y1) * k + 0.5
                if cov <= 0:
                    continue
                al = min(cov, 1.0) * a
                r, g, b = r + (cc[0] - r) * al, g + (cc[1] - g) * al, b + (cc[2] - b) * al
            ligne.append("#%02x%02x%02x" % (int(r), int(g), int(b)))
        lignes.append("{" + " ".join(ligne) + "}")
    img = tk.PhotoImage(width=taille, height=taille)
    img.put(" ".join(lignes))
    _ICONES_CACHE[cle] = img
    return img


def icone_taille(widget, base=22):
    try:
        return max(base, int(round(base * float(widget.tk.call("tk", "scaling")) / (96 / 72))))
    except (tk.TclError, ValueError):
        return base


def couleurs_colonne():
    P = palette()
    sombre = sum(_rvb(P["fond"])) < 3 * 128
    return {"fond": P["fond"], "icone": P["texte"], "survol": P["grille"], "actif_fond": P["accent_clair"],
            "actif_icone": "#9db4ff" if sombre else P["accent"], "bord": P["bord"]}


def _hex_couleur(c):
    if isinstance(c, str) and c.startswith("#") and len(c) == 7:
        return c
    try:
        r, g, b = (v // 257 for v in tk._default_root.winfo_rgb(c))
        return "#%02x%02x%02x" % (r, g, b)
    except (tk.TclError, AttributeError):
        return "#f0f0f0"


def _melange(c1, c2, a):
    (r1, g1, b1), (r2, g2, b2) = _rvb(_hex_couleur(c1)), _rvb(_hex_couleur(c2))
    return "#%02x%02x%02x" % (round(r1 + (r2 - r1) * a), round(g1 + (g2 - g1) * a), round(b1 + (b2 - b1) * a))


def couleurs_barre():
    P = palette()
    try:
        fond = _hex_couleur(ttk.Style().lookup("TFrame", "background") or "#f0f0f0")
    except tk.TclError:
        fond = "#f0f0f0"
    sombre = sum(_rvb(fond)) < 3 * 128
    texte = "#d1d4dc" if sombre else P["texte"] if sum(_rvb(P["texte"])) < 3 * 128 else "#2b2238"
    return {"fond": fond, "texte": texte, "survol": _melange(fond, texte, 0.09),
            "actif_fond": _melange(fond, "#9db4ff" if sombre else P["accent"], 0.22 if sombre else 0.16),
            "actif_texte": "#c9d6ff" if sombre else P["accent"], "bord": _melange(fond, texte, 0.20)}


_PASTILLES = {}


def pastille_img(l, h, coul, fond):
    cle = (l, h, coul, fond)
    if cle in _PASTILLES:
        return _PASTILLES[cle]
    (rf, gf, bf), (rc, gc, bc) = _rvb(fond), _rvb(coul)
    r_ = h / 2.0
    lignes = []
    for py in range(h):
        ligne = []
        for px in range(l):
            x, y = px + 0.5, py + 0.5
            qx = max(abs(x - l / 2.0) - (l / 2.0 - r_), 0.0)
            qy = max(abs(y - h / 2.0) - (h / 2.0 - r_), 0.0)
            a = max(0.0, min(1.0, r_ - math.hypot(qx, qy) + 0.5))
            ligne.append("#%02x%02x%02x" % (int(rf + (rc - rf) * a), int(gf + (gc - gf) * a), int(bf + (bc - bf) * a)))
        lignes.append("{" + " ".join(ligne) + "}")
    img = tk.PhotoImage(width=l, height=h)
    img.put(" ".join(lignes))
    _PASTILLES[cle] = img
    return img


_POLICES = {}


def _police(famille, taille, gras):
    cle = (famille, taille, gras)
    if cle not in _POLICES:
        _POLICES[cle] = tkfont.Font(family=famille, size=taille, weight="bold" if gras else "normal")
    return _POLICES[cle]


class pastille(tk.Canvas):

    def __init__(self, parent, texte, commande, bulle="", app=None, allume=None, icone=None, police=("Segoe UI", 10), fleche=False):
        super().__init__(parent, highlightthickness=0, bd=0, cursor="hand2")
        self.texte_, self.commande, self.bulle, self.app, self.allume = texte, commande, bulle, app, allume
        self.icone, self.police, self.fleche, self._survol, self._imgs = icone, police, fleche, False, []
        self.px = icone_taille(parent, 16) if icone else 0
        self.bind("<Enter>", lambda e: self._etat(True))
        self.bind("<Leave>", lambda e: self._etat(False))
        self.bind("<ButtonRelease-1>", self._clic)
        self.rafraichir()

    def _etat(self, survol):
        self._survol = survol
        self.rafraichir()
        if self.bulle and self.app is not None:
            self.app._g_bulle(self if survol else None, self.bulle)

    def _clic(self, e):
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height() and self.commande:
            if self.bulle and self.app is not None:
                self.app._g_bulle(None, "")
            self.commande()

    def texte(self, t):
        self.texte_ = t
        self.rafraichir()

    def rafraichir(self):
        c = couleurs_barre()
        on = bool(self.allume and self.allume())
        fond_p = c["actif_fond"] if on else (c["survol"] if self._survol else c["fond"])
        coul = c["actif_texte"] if on else c["texte"]
        f_gras = _police(self.police[0], self.police[1], True)
        f = f_gras if on else _police(self.police[0], self.police[1], False)
        txt = self.texte_ + (" ▾" if self.fleche else "")
        h = f_gras.metrics("linespace") + 9
        pad = 9 if txt else 6
        w = pad * 2 + (self.px if self.icone else 0) + (5 if self.icone and txt else 0) + (f_gras.measure(txt) if txt else 0)
        w = max(w, h)
        self.config(width=w, height=h, bg=c["fond"])
        self.delete("all")
        self._imgs = []
        if fond_p != c["fond"]:
            img = pastille_img(w, h, fond_p, c["fond"])
            self._imgs.append(img)
            self.create_image(0, 0, anchor="nw", image=img)
        x = pad if txt else (w - self.px) / 2
        if self.icone:
            ic = icone_trait(self.icone() if callable(self.icone) else self.icone, coul, fond_p, self.px)
            if ic is not None:
                self._imgs.append(ic)
                self.create_image(x, h / 2, anchor="w", image=ic)
            x += self.px + 5
        if txt:
            self.create_text(x, h / 2, anchor="w", text=txt, fill=coul, font=f)


class barre_groupes(tk.Frame):

    def __init__(self, parent, groupes, lire, choisir, icones, noms, bulles, montrer_bulle, taille=14):
        P = palette()
        super().__init__(parent, bg=P["barre"], padx=3, pady=2)
        self.lire, self.choisir, self.icones, self.noms, self.bulles = lire, choisir, icones, noms, bulles
        self.montrer_bulle, self.taille = montrer_bulle, taille
        self.px, self._imgs, self._survole = icone_taille(parent), {}, None
        self.groupes = {cle: (titre, sections) for cle, titre, sections in groupes}
        self.btn, self.fleches, self.courant, self.lignes = {}, {}, {}, {}
        for cle, titre, sections in groupes:
            outils = self.outils(cle)
            self.courant[cle] = outils[0]
            ligne = tk.Frame(self, bg=P["barre"])
            ligne.pack(side="top", fill="x", pady=1)
            b = tk.Label(ligne, font=("Segoe UI", taille), padx=5, pady=2, cursor="hand2", anchor="center")
            b.pack(side="left", fill="x", expand=True)
            b.bind("<Button-1>", lambda e, c=cle: self._choisir(self.courant[c]))
            if len(outils) > 1:
                b.bind("<ButtonRelease-3>", lambda e, c=cle: self.menu(c))
                f = tk.Label(ligne, text="›", font=("Segoe UI", 10, "bold"), padx=1, cursor="hand2")
                f.pack(side="left", fill="y")
                f.bind("<Button-1>", lambda e, c=cle: self.menu(c))
                f.bind("<Enter>", lambda e, c=cle, f=f: (self._survoler(c), self.montrer_bulle(f, "%s : autres outils" % self.groupes[c][0])))
                f.bind("<Leave>", lambda e: (self.montrer_bulle(None, ""), self._survoler(None)))
                self.fleches[cle] = f
            b.bind("<Enter>", lambda e, c=cle, b=b: (self._survoler(c), self.montrer_bulle(b, self._bulle(c))))
            b.bind("<Leave>", lambda e: (self.montrer_bulle(None, ""), self._survoler(None)))
            self.btn[cle], self.lignes[cle] = b, ligne
        self.pack(side="top", padx=2)
        self.rafraichir()

    def outils(self, cle):
        return [o for _, liste in self.groupes[cle][1] for o in liste]

    def _survoler(self, cle):
        self._survole = cle
        self.rafraichir()

    def _bulle(self, cle):
        o = self.courant[cle]
        txt = self.bulles.get(o, self.noms.get(o, o))
        return txt + ("\n› ou clic droit : %s" % ", ".join(self.noms.get(x, x) for x in self.outils(cle) if x != o)
                      if len(self.outils(cle)) > 1 else "")

    def _choisir(self, outil):
        self.montrer_bulle(None, "")
        self.choisir(outil)
        self.rafraichir()

    def menu(self, cle):
        c, actif = couleurs_colonne(), self.lire()
        self.montrer_bulle(None, "")
        m = tk.Menu(self, tearoff=0, bg=c["fond"], fg=c["icone"], activebackground=c["actif_fond"],
                    activeforeground=c["icone"], disabledforeground="#8a8295", font=("Segoe UI", 10))
        for i, (section, liste) in enumerate(self.groupes[cle][1]):
            if i:
                m.add_separator()
            if section:
                m.add_command(label=section.upper(), state="disabled", font=("Segoe UI", 8, "bold"))
            for o in liste:
                img = icone_trait(o, c["actif_icone"] if o == actif else c["icone"], c["fond"], self.px)
                if img is not None:
                    m.add_command(label="  %s%s" % (self.noms.get(o, o), "   ✓" if o == actif else ""), image=img, compound="left",
                                  command=lambda o=o: self._choisir(o))
                else:
                    m.add_command(label="%s  %s   %s" % ("✓" if o == actif else "   ", self.icones.get(o, o), self.noms.get(o, o)),
                                  command=lambda o=o: self._choisir(o))
        ligne = self.lignes[cle]
        try:
            m.tk_popup(ligne.winfo_rootx() + ligne.winfo_width() + 2, ligne.winfo_rooty())
        finally:
            m.grab_release()

    def rafraichir(self):
        actif, c = self.lire(), couleurs_colonne()
        self.configure(bg=c["fond"])
        try:
            self.master.configure(bg=c["fond"], highlightthickness=1, highlightbackground=c["bord"])
        except tk.TclError:
            pass
        for cle, b in self.btn.items():
            if actif in self.outils(cle):
                self.courant[cle] = actif
            on = self.courant[cle] == actif
            fond = c["actif_fond"] if on else (c["survol"] if self._survole == cle else c["fond"])
            coul = c["actif_icone"] if on else c["icone"]
            img = icone_trait(self.courant[cle], coul, fond, self.px)
            if img is not None:
                self._imgs[cle] = img
                b.config(image=img, text="", bg=fond, padx=4, pady=3)
            else:
                b.config(image="", text=self.icones.get(self.courant[cle], "?"), bg=fond, fg=coul,
                         font=("Segoe UI Symbol", self.taille, "bold" if on else "normal"))
            self.lignes[cle].config(bg=c["fond"])
            if cle in self.fleches:
                self.fleches[cle].config(bg=fond, fg=c["icone"])


def bouton(parent, texte, commande, couleur="bleu", **kw):
    fond, actif = COULEURS_BOUTONS[couleur]
    return tk.Button(parent, text=texte, command=commande, bg=fond, fg="white", activebackground=actif, activeforeground="white",
                     relief="flat", bd=0, padx=10, pady=4, cursor="hand2", font=("Segoe UI", 9, "bold"), **kw)


class bouton_plat(tk.Label):

    def __init__(self, parent, texte, commande, bulle="", app=None, allume=None, police=("Segoe UI", 10), icone=None):
        super().__init__(parent, text=texte, cursor="hand2", padx=8, pady=3, font=police)
        self.commande, self.bulle, self.app, self.allume, self._survol = commande, bulle, app, allume, False
        self.icone, self._img = icone, None
        self.px = icone_taille(parent) if icone else 0
        self.bind("<Enter>", self._entrer)
        self.bind("<Leave>", self._sortir)
        self.bind("<ButtonRelease-1>", self._clic)
        self.rafraichir()

    def _infobulle(self, montrer):
        if self.bulle and self.app is not None:
            self.app._g_bulle(self if montrer else None, self.bulle)

    def _entrer(self, _e):
        self._survol = True
        self.rafraichir()
        self._infobulle(True)

    def _sortir(self, _e):
        self._survol = False
        self.rafraichir()
        self._infobulle(False)

    def _clic(self, e):
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self._infobulle(False)
            self.commande()

    def rafraichir(self):
        if self.icone:
            c = couleurs_colonne()
            on = bool(self.allume and self.allume())
            fond = c["actif_fond"] if on else (c["survol"] if self._survol else c["fond"])
            coul = c["actif_icone"] if on else c["icone"]
            img = icone_trait(self.icone() if callable(self.icone) else self.icone, coul, fond, self.px)
            self.config(bg=fond, fg=coul, activebackground=fond)
            if img is not None:
                self._img = img
                self.config(image=img, text="")
            return
        P = palette()
        vif = self._survol or bool(self.allume and self.allume())
        self.config(bg=P["barre_actif"] if vif else P["barre"], fg=P["barre_txt_actif"] if vif else P["barre_txt"],
                    activebackground=P["barre_actif"])


class bande_plate(tk.Frame):

    def __init__(self, parent):
        super().__init__(parent, padx=3, pady=2)
        self.seps = []
        self.rafraichir()

    def ajouter(self, b):
        b.pack(side="left", padx=1)
        return b

    def separer(self):
        s = tk.Frame(self, width=1)
        s.pack(side="left", fill="y", padx=6, pady=7)
        self.seps.append(s)
        self.rafraichir()

    def rafraichir(self):
        c = couleurs_barre()
        self.config(bg=c["fond"])
        for s in self.seps:
            s.config(bg=c["bord"])



class Poste:
    ind = INDICES[0]

    def _redessiner_graphiques(self):
        app = self.__dict__.get("app", self)
        for w in [app] + list(app.espaces.values()):
            try:
                w._tdb_dessiner() if w is not app else (app._g_dessiner(), app._recap_dessiner())
            except Exception:
                pass
        pile = [app]
        while pile:
            w = pile.pop()
            if isinstance(w, (barre_unites, barre_groupes)):
                w.configure(bg=palette()["barre"])
                w.rafraichir()
            elif isinstance(w, (bouton_plat, bande_plate, pastille)):
                w.rafraichir()
            pile.extend(w.winfo_children())
        if hasattr(app, "_g_fav_maj"):
            app._g_fav_maj()

    def _changer_theme(self):
        THEME[0] = self.cfg["theme"].get()
        self.__dict__.get("app", self)._redessiner_graphiques()
        messagebox.showinfo("Thème", "Thème « %s » appliqué aux graphiques.\nLes barres de boutons prendront ses couleurs au prochain lancement." % THEME[0])


    def _rgpd_fichiers(self):
        import glob
        motifs = ["reglages.json", "journal_transactions.json", "journal_notes.json", "turbos.json", "veille_log.csv",
                  "bougies_*.json", "recap_series.json", "dessins.json", "news_traductions.json"]
        return sorted({f for m in motifs for c in _avec_copies(m) for f in glob.glob(os.path.join(DOSSIER, c))})

    def _rgpd_voir(self):
        lignes = ["Registre des données d'Héliotrope Trading Marché (stockées uniquement sur ce PC) :\n"]
        for fichiers, cat, contenu, duree in DONNEES_PERSO:
            lignes.append("• %s — %s : %s (conservation : %s)" % (cat, fichiers, contenu, duree))
        tailles = sum(os.path.getsize(f) for f in self._rgpd_fichiers())
        lignes.append("\nDossier : %s\nTaille actuelle : %.0f Ko\n\n%s" % (DOSSIER, tailles / 1024, SERVICES_EXTERNES))
        messagebox.showinfo("Mes données", "\n".join(lignes))

    def _rgpd_exporter(self):
        ch = filedialog.asksaveasfilename(title="Exporter mes données", defaultextension=".zip",
                                          initialfile="heliotrope_mes_donnees_%s.zip" % dt.date.today().isoformat(), filetypes=[("Archive", "*.zip")])
        if not ch:
            return
        with zipfile.ZipFile(ch, "w", zipfile.ZIP_DEFLATED) as z:
            for f in self._rgpd_fichiers():
                z.write(f, os.path.basename(f))
        messagebox.showinfo("Mes données", "Export terminé :\n" + ch)

    def _rgpd_effacer(self):
        d = tk.Toplevel(self)
        d.title("Effacer mes données")
        d.transient(self.winfo_toplevel())
        ttk.Label(d, text="Choisis ce qu'il faut effacer (définitif) :", padding=10).pack(anchor="w")
        choix = {"journal": ("Journal de trading (transactions, commentaires)", ["journal_transactions.json", "journal_notes.json"]),
                 "log": ("Journal des alertes du veilleur", ["veille_log.csv"]),
                 "dessins": ("Dessins sur les graphiques", ["dessins.json"]),
                 "cache": ("Caches (traductions, cours du Récap)", ["news_traductions.json", "recap_series.json"]),
                 "bougies": ("Bougies enregistrées (rechargées depuis Yahoo au démarrage) et archive du backtest",
                             ["bougies_*.json", os.path.join("archive_bougies", "*", "*.json")]),
                 "turbos": ("Référentiel des turbos", ["turbos.json"])}
        vars_ = {}
        for k, (lib, _) in choix.items():
            vars_[k] = tk.BooleanVar(value=k in ("log", "cache"))
            ttk.Checkbutton(d, text=lib, variable=vars_[k], padding=(14, 2)).pack(anchor="w")
        ttk.Label(d, text="Les réglages (capital, plan…) se remettent à zéro en supprimant reglages.json, logiciel fermé.",
                  foreground="#5d6b66", padding=10, wraplength=420).pack(anchor="w")

        def go():
            import glob
            cibles = [k for k, v in vars_.items() if v.get()]
            if not cibles or not messagebox.askyesno("Effacer", "Effacer définitivement : %s ?" % ", ".join(choix[k][0] for k in cibles), parent=d):
                return
            app = self.__dict__.get("app", self)
            n = 0
            for k in cibles:
                for m in choix[k][1]:
                    for f in {f for c in _avec_copies(m) for f in glob.glob(os.path.join(DOSSIER, c))}:
                        try:
                            os.remove(f)
                            n += 1
                        except OSError:
                            pass
            if "journal" in cibles and hasattr(app, "j_tx"):
                app.j_tx, app.j_notes = [], {}
                app.journal_afficher()
            if "dessins" in cibles and hasattr(app, "g_dessins"):
                app.g_dessins = {}
            if "cache" in cibles:
                app.n_trad = {}
                for v in getattr(app, "r_data", {}).values():
                    v["serie"] = []
            if "turbos" in cibles:
                app.ref.clear()
            d.destroy()
            messagebox.showinfo("Effacer", "%d fichier(s) effacé(s)." % n)
        bouton(d, "Effacer", go, "rouge").pack(pady=10)

    def _news_redessiner(self):
        a = self.__dict__.get("app", self)
        a._news_afficher(getattr(a, "n_evts", []), getattr(a, "n_tous", []))

    def _niveau(self):
        return niveau_direct(self.ind["aid"], self._ech()) if self.ind.get("aid") else prix_cours(self.ind["yahoo"])

    def _ech(self):
        return float(self.ind.get("ech") or 1.0)

    def _est_cac(self):
        return self.ind["code"] == "CAC40"

    def maj_veille_auto(self):
        def lire():
            try:
                h = historique_cac() if self._est_cac() else historique_indice(self.ind["yahoo"])
            except Exception as e:
                h, err = None, str(e)
            else:
                err = None
            self.after(0, lambda: fin(h, err))
        def fin(h, err):
            if not h:
                self._w_log("Veille non mise à jour (source injoignable%s) : vérifie haut / bas / clôture de la veille." % (" : " + err if err else ""), "err")
                return
            auj = dt.date.today()
            passees = [x for x in h if x["date"] < auj]
            if not passees:
                return
            v = passees[0]
            self.w_vars["veille"].set("%.2f" % v["c"]); self.w_vars["hveille"].set("%.2f" % v["h"]); self.w_vars["bveille"].set("%.2f" % v["l"])
            lundi = auj - dt.timedelta(days=auj.weekday())
            sem = [x for x in h if lundi - dt.timedelta(days=7) <= x["date"] < lundi]
            if sem:
                self.l_vars["pwh"].set("%.2f" % max(x["h"] for x in sem)); self.l_vars["pwl"].set("%.2f" % min(x["l"] for x in sem))
            ampl = [x["h"] - x["l"] for x in passees[:20]]
            if len(ampl) >= 10:
                self.l_vars["ampl"].set(" ".join("%.0f" % a for a in ampl))
            self._w_log("Veille du %s chargée : haut %.2f · bas %.2f · clôture %.2f%s" % (
                v["date"].strftime("%d/%m"), v["h"], v["l"], v["c"],
                (" · semaine précédente %.0f / %.0f" % (max(x["h"] for x in sem), min(x["l"] for x in sem))) if sem else ""))
            self.w_maj_confluence()
            if self.w_dernier:
                self.tdb_actualiser(self.w_dernier)
        threading.Thread(target=lire, daemon=True).start()

    def _demarrage_auto(self):
        if self.cfg["veille_auto"].get():
            self.maj_veille_auto()
        if self.cfg["auto_veille"].get() and not self.w_actif:
            self.veille_basculer()
        self.after(200, self._tdb_dessiner)

    def _champ(self, parent, cle, label, defaut, r, c, w=10):
        lb = ttk.Label(parent, text=label)
        lb.grid(row=r, column=c, sticky="w", padx=4, pady=2)
        self.lab[cle] = lb
        var = tk.StringVar(value=str(defaut))
        e = ttk.Entry(parent, textvariable=var, width=w)
        e.grid(row=r, column=c + 1, sticky="w", padx=4, pady=2)
        var.trace_add("write", lambda *a: self.calc())
        self.v[cle] = var
        return e

    def _ui(self):
        style = ttk.Style(self)
        style.configure("Big.TLabel", font=("Segoe UI", 11, "bold"))
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)


        outils = self.app.outils
        onglet = ttk.Frame(outils["calc"]["pile"])
        self.page_calc = onglet
        self.onglet_sg = ttk.Frame(outils["sg"]["pile"], padding=10)
        self._ui_recherche(self.onglet_sg)


        self.onglet_veille = ttk.Frame(outils["veille"]["pile"], padding=10)
        self._ui_veilleur(self.onglet_veille)
        self.onglet_liq = ttk.Frame(outils["liq"]["pile"], padding=10)
        self.onglet_tdb = ttk.Frame(self.app.g_bandeau_pile)
        self._ui_tdb(self.onglet_tdb)
        self._ui_liquidite(self.onglet_liq)
        self.onglet_cfg = ttk.Frame(outils["cfg"]["pile"], padding=10)
        self._couleurs_onglets(onglet)
        gauche = ttk.Frame(onglet, padding=10)
        gauche.pack(side="left", fill="y")
        droite = ttk.Frame(onglet, padding=10)
        droite.pack(side="left", fill="both", expand=True)

        f = ttk.LabelFrame(gauche, text="Turbo", padding=8)
        f.pack(fill="x")
        ttk.Label(f, text="Mnémo ou ISIN").grid(row=0, column=0, sticky="w")
        self.isin = tk.StringVar(value="")
        e = ttk.Combobox(f, textvariable=self.isin, width=44, postcommand=self._liste)
        e.grid(row=0, column=1, sticky="w", padx=4)
        e.bind("<Return>", lambda ev: self.chercher())
        e.bind("<<ComboboxSelected>>", lambda ev: self.chercher())
        self.combo = e
        bouton(f, "OK", self.chercher, "bleu", width=4).grid(row=0, column=2, padx=4)
        self.info = ttk.Label(f, text="", wraplength=330, foreground="#0f6b5a")
        self.info.grid(row=1, column=0, columnspan=3, sticky="w", pady=4)
        b = ttk.Frame(f)
        b.grid(row=2, column=0, columnspan=3, sticky="w")
        bouton(b, "Importer Transactions / Portfolio (.xlsx)", self.importer, "gris").pack(side="left", padx=2)
        bouton(b, "Coller un libellé", self.coller, "gris").pack(side="left", padx=2)
        b2 = ttk.Frame(f)
        b2.grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        bouton(b2, "Importer le PDF du turbo", self.importer_pdf, "gris").pack(side="left", padx=2)
        bouton(b2, "Ajouter / modifier", lambda: self.fiche(), "violet").pack(side="left", padx=2)
        bouton(b2, "Supprimer ce turbo", self.supprimer, "rouge").pack(side="left", padx=2)
        b3 = ttk.Frame(f)
        b3.grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 0))
        bouton(b3, "Mettre à jour mes turbos (SG)", self.maj_sg, "bleu").pack(side="left", padx=2)
        bouton(b3, "Effacer les turbos désactivés", self.effacer_desactives, "rouge").pack(side="left", padx=2)

        p = ttk.LabelFrame(gauche, text="Plan du trade", padding=8)
        p.pack(fill="x", pady=8)
        self.mode = tk.StringVar(value="turbo")
        m = ttk.Frame(p)
        m.grid(row=8, column=0, columnspan=4, sticky="w", pady=(0, 4))
        ttk.Label(m, text="Je saisis les niveaux en :").pack(side="left")
        ttk.Radiobutton(m, text="prix du turbo (€)", variable=self.mode, value="turbo",
                        command=self._mode).pack(side="left", padx=4)
        ttk.Radiobutton(m, text="points d'indice", variable=self.mode, value="indice",
                        command=self._mode).pack(side="left", padx=4)
        m.grid(row=0)
        self._champ(p, "entree", "Entrée", "", 1, 0)
        self._champ(p, "base", "Quantité de base", "", 1, 2)
        self._champ(p, "sortie", "Sortie (stop)", "", 2, 0)
        self._champ(p, "cible", "Objectif", "", 2, 2)
        self._champ(p, "pmax", "Perte max plan (€)", 100, 3, 0)
        self._champ(p, "coupe", "Coupure absolue (€)", 150, 3, 2)
        self._champ(p, "nmax", "Renforts max", 3, 7, 0)
        self._champ(p, "capital", "Capital (€)", 10000, 7, 2)
        self._champ(p, "ecart", "Écart achat/vente (€)", 0.01, 10, 0)
        self._champ(p, "frais", "Frais / ordre (€)", 0.5, 10, 2)
        ttk.Label(p, text="Recalage du strike (dividendes, financement) :", foreground="#5d6b66").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._champ(p, "px_lu", "Prix turbo actuel", "", 5, 0)
        self._champ(p, "cac_lu", "Indice au même instant", "", 5, 2)
        bouton(p, "↻ Mettre à jour le prix (SG)", self.maj_prix_turbo, "bleu").grid(row=4, column=2, columnspan=2, sticky="e", padx=4, pady=(8, 0))
        self.cac_lu = ttk.Label(p, text="", foreground="#0f6b5a", wraplength=330)
        self.cac_lu.grid(row=6, column=0, columnspan=4, sticky="w")

        r = ttk.LabelFrame(gauche, text="Renforts (niveau ; quantité)", padding=8)
        self.cadre_renf = r
        r.pack(fill="x")
        self.renf = []
        for i in range(6):
            ttk.Label(r, text="R%d" % (i + 1)).grid(row=i, column=0, padx=2)
            lv, qv = tk.StringVar(), tk.StringVar()
            ttk.Entry(r, textvariable=lv, width=10).grid(row=i, column=1, padx=2, pady=1)
            ttk.Entry(r, textvariable=qv, width=8).grid(row=i, column=2, padx=2, pady=1)
            lv.trace_add("write", lambda *a: self.calc())
            qv.trace_add("write", lambda *a: self.calc())
            self.renf.append((lv, qv))
        for (lv, qv), (l, q) in zip(self.renf, []):
            lv.set(l); qv.set(q)

        self.verdict = tk.Label(droite, text="", font=("Segoe UI", 12, "bold"), anchor="w",
                                justify="left", wraplength=540, padx=10, pady=10)
        self.verdict.pack(fill="x")
        tk_b = ttk.Frame(droite)
        tk_b.pack(fill="x", pady=(4, 0))
        bouton(tk_b, "Copier le ticket d'ordre", self.copier_ticket, "orange").pack(side="left")
        ttk.Label(tk_b, text="à recopier toi-même chez ton courtier (aucun ordre n'est passé par l'outil)",
                  foreground="#5d6b66").pack(side="left", padx=8)
        k = ttk.Frame(droite, padding=(0, 8))
        k.pack(fill="x")
        self.kpi = {}
        for i, (cle, lab) in enumerate([("perte", "Perte si sortie touchée"), ("gain", "Gain à l'objectif"),
                                        ("pru", "PRU turbo"), ("pm", "Point mort indice"), ("qte", "Quantité totale"),
                                        ("ept", "€ par point"), ("cap", "Capital engagé"), ("bar", "Distance barrière"),
                                        ("bmax", "Base max (perte max)"), ("coupe", "Coupure absolue à"), ("ptcap", "Perte max / capital"), ("levier", "Levier à l'entrée")]):
            ttk.Label(k, text=lab).grid(row=i // 3 * 2, column=i % 3, sticky="w", padx=8)
            lb = ttk.Label(k, text="—", style="Big.TLabel")
            lb.grid(row=i // 3 * 2 + 1, column=i % 3, sticky="w", padx=8, pady=(0, 8))
            self.kpi[cle] = lb
        ttk.Label(droite, text="Perte à la sortie, palier par palier").pack(anchor="w")
        self.tab = ttk.Treeview(droite, columns=("niv", "px", "qte", "perte"), show="tree headings", height=7)
        for c, t in zip(("#0", "niv", "px", "qte", "perte"), ("Palier", "Niveau indice", "Prix turbo", "Qté cumulée", "Perte si sortie")):
            self.tab.heading(c, text=t)
            self.tab.column(c, width=100, anchor="e" if c != "#0" else "w")
        self.tab.pack(fill="x")
        ttk.Label(droite, text="Alertes").pack(anchor="w", pady=(8, 0))
        self.alertes = tk.Text(droite, height=7, wrap="word", relief="flat", font=("Segoe UI", 10))
        self.alertes.pack(fill="both", expand=True)
        self.alertes.tag_configure("bad", foreground="#b3261e")
        self.alertes.tag_configure("warn", foreground="#9a5b00")
        ttk.Label(droite, text="Aide à la décision, pas un conseil financier. Aucun ordre n'est passé.",
                  foreground="#5d6b66").pack(anchor="w")
        self._ui_config(self.onglet_cfg)


    COULEURS_ONGLETS = [("Calculateur", "#1f5fbf"), ("Chercher", "#0f8b8d"), ("Veilleur", "#c62828"), ("Liquidité", "#6a3fb5"),
                        ("News", "#c26a00"), ("Tableau", "#1f7a3a"), ("Configuration", "#5d6b66")]

    def _couleurs_onglets(self, onglet_calc):
        self._img_onglets = []
        pages = [onglet_calc, self.onglet_sg, self.onglet_veille, self.onglet_liq, self.onglet_tdb, self.onglet_cfg]
        coul_ = [c for n, c in self.COULEURS_ONGLETS if n != "News"]
        for page, coul, nom_ic in zip(pages, coul_, ("calc", "cible", "oeil", "goutte", "recap", "roue")):
            img = icone_onglet(nom_ic, coul)
            self._img_onglets.append(img)
            try:
                self.nb.tab(page, image=img, compound="left")
            except tk.TclError:
                pass
            tk.Frame(page, bg=coul, height=2).place(x=0, y=0, relwidth=1)

    def _cfg_init(self):
        self.cfg = {"auto_veille": tk.BooleanVar(value=True), "popup": tk.BooleanVar(value=True), "popup_s": tk.StringVar(value="60"),
                    "nb_bougies": tk.StringVar(value="60"), "g_pivots": tk.BooleanVar(value=True), "g_liq": tk.BooleanVar(value=True),
                    "g_interv": tk.BooleanVar(value=False), "sans_scenario_v44": tk.BooleanVar(value=False), "elliott_graph_v59": tk.BooleanVar(value=False), "squeeze_v61": tk.BooleanVar(value=False), "jauge_v62": tk.BooleanVar(value=False), "jauge_ut": tk.StringVar(value="auto"), "g_dessins_vis": tk.BooleanVar(value=True), "g_auto": tk.StringVar(value="1 min"), "g_grille": tk.BooleanVar(value=True), "g_grille_h": tk.BooleanVar(value=True),
                    "g_grille_v": tk.BooleanVar(value=True), "g_grille_dens": tk.StringVar(value="Normale"),
                    "g_grille_force": tk.StringVar(value="Moyenne"), "g_grille_style": tk.StringVar(value="Pointillés"), "rappels": tk.BooleanVar(value=False),
                    "veille_auto": tk.BooleanVar(value=True), "g_elliott": tk.BooleanVar(value=True), "elliott_seuil": tk.StringVar(value="20"),
                    "news_cles": tk.BooleanVar(value=False),

                    "tab_ut": tk.StringVar(value="5 min"), "trad": tk.BooleanVar(value=True), "trad_modele": tk.StringVar(value=""),
                    "conf_v37": tk.BooleanVar(value=False), "recap_type": tk.StringVar(value="Bougies"),

                    "recap_ut": tk.StringVar(value="5m"), "g_actif": tk.StringVar(value="CAC 40"), "g_ut": tk.StringVar(value="5m"),
                    "g_type": tk.StringVar(value="Bougies"), "g_per": tk.StringVar(value="5J"),
                    "g_ind": tk.StringVar(value="SMA 50|SMA 200|Structure HH/HL/LH/LL|Fond de structure|RSI 14 + moyenne"), "g_favoris": tk.StringVar(value="{}"), "g_alertes": tk.StringVar(value="[]"),
                    "zz_param": tk.StringVar(value="12 5 2"), "bb_param": tk.StringVar(value="20 2"), "theme": tk.StringVar(value="Héliotrope"), "theme_jour": tk.StringVar(value="Héliotrope"), "mode_nuit": tk.BooleanVar(value=False),
                    "rgpd_log_jours": tk.StringVar(value="90"), "ig_actif": tk.BooleanVar(value=False),
                    "g_ind_masques": tk.StringVar(value=""), "g_drapeaux": tk.StringVar(value="{}"),
                    "g_drap_filtre": tk.StringVar(value=""), "g_groupes_fermes": tk.StringVar(value=""),
                    "recap_masques": tk.StringVar(value=""),
                    "g_epure": tk.BooleanVar(value=False),
                    "g_leg_v102": tk.BooleanVar(value=True), "g_leg_repliee": tk.BooleanVar(value=False),
                    "g_leg_autres": tk.BooleanVar(value=False),
                    "g_mi_detail": tk.BooleanVar(value=False),
                    "g_fiche_vis": tk.BooleanVar(value=True), "sonnerie": sonnerie_choix_var(),
                    "sonnerie_duree": var_partagee("sonnerie_duree", lambda: tk.StringVar(value=SONNERIE_DUREE_DEFAUT)),
                    "mail_actif": var_partagee("mail_actif", lambda: tk.BooleanVar(value=False)),
                    "mail_dest": var_partagee("mail_dest", lambda: tk.StringVar(value=""))}



    def _ui_config(self, o):
        ttk.Label(o, text="Configuration", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(6, 8))
        cols = ttk.Frame(o)
        cols.pack(fill="x")
        v = ttk.LabelFrame(cols, text="Veille et alertes", padding=10)
        v.pack(side="left", fill="y", padx=(0, 12))
        ttk.Checkbutton(v, text="Démarrer la veille automatiquement à l'ouverture", variable=self.cfg["auto_veille"]).grid(row=0, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Checkbutton(v, text="Remplir seul la veille, la semaine et les amplitudes (abcbourse.fr)", variable=self.cfg["veille_auto"]).grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Label(v, text="Unité de temps des signaux :").grid(row=1, column=0, sticky="w", pady=(8, 2))
        fu = ttk.Frame(v)
        fu.grid(row=2, column=0, columnspan=2, sticky="w")
        for i, val in enumerate(UT_SIGNAUX):
            ttk.Radiobutton(fu, text=val, variable=self.w_ut, value=val).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 10))
        ttk.Label(v, text="Lecture du cours toutes les (s)").grid(row=3, column=0, sticky="w", pady=(8, 2))
        ttk.Entry(v, textvariable=self.w_vars["freq"], width=6).grid(row=3, column=1, sticky="w", pady=(8, 2))
        ttk.Label(v, text="Mèche mini des figures (pts)").grid(row=4, column=0, sticky="w", pady=2)
        ttk.Entry(v, textvariable=self.w_vars["meche"], width=6).grid(row=4, column=1, sticky="w", pady=2)
        ttk.Checkbutton(v, text="Son", variable=self.w_son).grid(row=5, column=0, sticky="w", pady=(8, 2))
        ttk.Checkbutton(v, text="Petit cadre d'alerte (bas droite, écran principal)", variable=self.cfg["popup"]).grid(row=6, column=0, sticky="w", pady=2)
        ttk.Checkbutton(v, text="News : seulement les titres ★ (marchés, taux, pétrole, Fed/BCE…)", variable=self.cfg["news_cles"],
                        command=lambda: self._news_redessiner()).grid(row=9, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Label(v, text="Fermeture auto du cadre d'alerte (s)").grid(row=7, column=0, sticky="w", pady=2)
        ttk.Entry(v, textvariable=self.cfg["popup_s"], width=6).grid(row=7, column=1, sticky="w", pady=2)
        ttk.Checkbutton(v, text="Traduire en français les titres anglais (Ollama, sur ce PC)", variable=self.cfg["trad"],
                        command=lambda: self._news_redessiner()).grid(row=10, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Label(v, text="Modèle Ollama (vide = automatique)").grid(row=11, column=0, sticky="w", pady=2)
        ttk.Entry(v, textvariable=self.cfg["trad_modele"], width=14).grid(row=11, column=1, sticky="w", pady=2)
        ttk.Label(v, text="« 15 min + conf. 5 min » : un signal 15 min n'est validé que si les 2 bougies 5 min\n"
                          "suivantes clôturent dans son sens (2 vertes pour un achat, 2 rouges pour une vente).",
                  foreground="#5d6b66", justify="left").grid(row=12, column=0, columnspan=2, sticky="w", pady=(8, 0))

        g = ttk.LabelFrame(cols, text="Graphique (Tableau de bord)", padding=10)
        g.pack(side="left", fill="y")
        ttk.Label(g, text="Unité de temps des bougies :").grid(row=0, column=0, sticky="w", pady=2)
        fg = ttk.Frame(g)
        fg.grid(row=1, column=0, columnspan=2, sticky="w")
        for val in UT_GRAPHIQUE:
            ttk.Radiobutton(fg, text=val, variable=self.t_ut, value=val, command=lambda: self._tdb_choisir(self._tdb_ut())).pack(side="left", padx=(0, 6))
        ttk.Label(g, text="Nombre de bougies affichées").grid(row=2, column=0, sticky="w", pady=(8, 2))
        e = ttk.Entry(g, textvariable=self.cfg["nb_bougies"], width=6)
        e.grid(row=2, column=1, sticky="w", pady=(8, 2))
        e.bind("<FocusOut>", lambda ev: self._tdb_dessiner())
        e.bind("<Return>", lambda ev: self._tdb_dessiner())
        for i, (k, txt) in enumerate((("g_pivots", "Afficher les pivots"), ("g_liq", "Afficher les zones de liquidité"),
                                      ("g_interv", "Afficher les zones du scénario (achat / vente, objectifs, invalidation)"),
                                      ("g_elliott", "Afficher les vagues d'Elliott (comptées en 15 min, indicatif)"))):
            ttk.Checkbutton(g, text=txt, variable=self.cfg[k], command=self._tdb_dessiner).grid(row=3 + i, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Label(g, text="Elliott : mouvement mini d'une vague (pts)").grid(row=7, column=0, sticky="w", pady=(8, 2))
        ee = ttk.Entry(g, textvariable=self.cfg["elliott_seuil"], width=6)
        ee.grid(row=7, column=1, sticky="w", pady=(8, 2))
        ee.bind("<Return>", lambda ev: self.tdb_actualiser() if self.w_dernier else None)
        ttk.Label(g, text="Thème des graphiques :").grid(row=8, column=0, sticky="w", pady=(10, 2))
        cth = ttk.Combobox(g, textvariable=self.cfg["theme"], values=list(PALETTES), width=12, state="readonly")
        cth.grid(row=8, column=1, sticky="w", pady=(10, 2))
        cth.bind("<<ComboboxSelected>>", lambda e: self._changer_theme())
        ttk.Checkbutton(g, text="Mode nuit (toute la fenêtre ; aussi en haut à droite)", variable=self.cfg["mode_nuit"],
                        command=lambda: self.__dict__.get("app", self).nuit.appliquer(self.cfg["mode_nuit"].get())
                        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 2))
        p = ttk.LabelFrame(cols, text="Plan du trade (limites)", padding=10)
        p.pack(side="left", fill="y", padx=(12, 0))
        for i, (k, txt) in enumerate((("pmax", "Perte max du plan (€)"), ("coupe", "Coupure absolue (€)"), ("nmax", "Renforts max"),
                                      ("capital", "Capital (€)"), ("frais", "Frais par ordre (€)"), ("ecart", "Écart achat/vente (€)"))):
            ttk.Label(p, text=txt).grid(row=i, column=0, sticky="w", pady=2)
            ttk.Entry(p, textvariable=self.v[k], width=8).grid(row=i, column=1, sticky="w", padx=(8, 0), pady=2)
        ttk.Checkbutton(p, text="Afficher les messages de rappel\n(plan conforme, règles du jour)", variable=self.cfg["rappels"],
                        command=lambda: (self.calc(), self.tdb_actualiser() if self.w_dernier else None)).grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 2))
        self._ui_sonneries(o)
        ttk.Label(o, text="Les réglages sont enregistrés à la fermeture du logiciel et repris à l'ouverture. "
                          "L'unité de temps des signaux est aussi modifiable dans l'onglet Veilleur, celle du graphique dans le Tableau de bord.",
                  foreground="#5d6b66", wraplength=900, justify="left").pack(anchor="w", pady=(12, 0))

    SONNERIES_AIDE = {"Discrète (ding-dong)": "très douce, deux notes", "Clochette": "petite cloche claire",
                      "Carillon": "quatre notes, bien audible", "Gong": "grave et long",
                      "Bip bip bip": "trois bips nets", "Alarme (forte)": "deux tons répétés, impossible à rater"}

    def _ui_sonneries(self, o):
        s = ttk.LabelFrame(o, text="Sonnerie des alertes (prix franchi, niveaux du Veilleur)", padding=10)
        s.pack(anchor="w", pady=(12, 0))
        var = self.cfg["sonnerie"]

        def choisir():
            sonnerie_discrete(var.get(), repeter=False)
            sauver = getattr(self.winfo_toplevel(), "sauver_reglages", None)
            if sauver is not None:
                self.after_idle(sauver)

        for i, nom in enumerate(SONNERIES):
            ligne, col = i // 2, (i % 2) * 3
            ttk.Radiobutton(s, text=nom, variable=var, value=nom, command=choisir).grid(row=ligne, column=col, sticky="w", pady=2)
            ttk.Button(s, text="▶ Écouter", width=10, command=lambda n=nom: sonnerie_discrete(n, repeter=False)).grid(
                row=ligne, column=col + 1, sticky="w", padx=(6, 0), pady=2)
            ttk.Label(s, text=self.SONNERIES_AIDE.get(nom, ""), foreground="#5d6b66").grid(
                row=ligne, column=col + 2, sticky="w", padx=(6, 24), pady=2)
        fd = ttk.Frame(s)
        fd.grid(row=3, column=0, columnspan=6, sticky="w", pady=(10, 0))
        ttk.Label(fd, text="Durée de la sonnerie d'une alerte :").pack(side="left")
        cd = ttk.Combobox(fd, textvariable=self.cfg["sonnerie_duree"], values=list(SONNERIE_DUREES), width=9, state="readonly")
        cd.pack(side="left", padx=6)
        cd.bind("<<ComboboxSelected>>", lambda e: self._sauver_tout_de_suite())
        ttk.Label(fd, text="(répétée jusqu'à la fin ; un bandeau « 🔕 Arrêter » apparaît en bas à droite)",
                  foreground="#5d6b66").pack(side="left")
        ttk.Label(s, text="Le volume général reste celui de Windows. Couper le son du Veilleur : case « Son » ci-dessus.",
                  foreground="#5d6b66").grid(row=4, column=0, columnspan=6, sticky="w", pady=(8, 0))
        self._ui_mail(o)

    def _sauver_tout_de_suite(self):
        sauver = getattr(self.winfo_toplevel(), "sauver_reglages", None)
        if sauver is not None:
            self.after_idle(sauver)

    def _sonnerie_bandeau(self):
        if not sonnerie_en_cours():
            return
        app = self.winfo_toplevel()
        t = app.__dict__.get("_son_bandeau")
        if t is not None and t.winfo_exists():
            return
        t = tk.Toplevel(app)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        f = tk.Frame(t, bg="#ff9800", padx=12, pady=8)
        f.pack()
        tk.Label(f, text="🔔 Alerte : la sonnerie tourne", bg="#ff9800", fg="white", font=("Segoe UI", 10, "bold")).pack(side="left")
        bouton(f, "🔕 Arrêter", lambda: (sonnerie_arreter(), t.destroy()), "rouge").pack(side="left", padx=(12, 0))
        t.update_idletasks()
        t.geometry("+%d+%d" % (t.winfo_screenwidth() - t.winfo_reqwidth() - 24, t.winfo_screenheight() - t.winfo_reqheight() - 70))
        app._son_bandeau = t

        def suivre():
            if t.winfo_exists():
                if sonnerie_en_cours():
                    t.after(400, suivre)
                else:
                    t.destroy()
        suivre()

    def _cadre_alerte(self, txt, couleur="#c26a00"):
        app = self.winfo_toplevel()
        cfg = getattr(app, "cfg", None) or {}
        if "popup" in cfg and not cfg["popup"].get():
            return None
        try:
            duree = max(int(float(cfg["popup_s"].get().replace(",", "."))), 5)
        except (KeyError, ValueError):
            duree = CADRE_ALERTE_DUREE_DEFAUT
        empiles = [c for c in app.__dict__.get("_cadres_alerte", []) if c.winfo_exists()]
        t = tk.Toplevel(app)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        bord = tk.Frame(t, bg=couleur, padx=2, pady=2)
        bord.pack()
        f = tk.Frame(bord, bg="white", padx=12, pady=8)
        f.pack()
        tk.Label(f, text=txt, bg="white", fg=couleur, font=("Segoe UI", 11, "bold"), wraplength=380, justify="left").pack(side="left")
        tk.Label(f, text="✕", bg="white", fg="#777", font=("Segoe UI", 10)).pack(side="left", anchor="n", padx=(12, 0))
        for w_ in (t, bord, f) + tuple(f.winfo_children()):
            w_.bind("<Button-1>", lambda e: t.destroy())
            w_.configure(cursor="hand2")
        t.update_idletasks()
        zone = zone_ecran_principal() or (0, 0, t.winfo_screenwidth(), t.winfo_screenheight() - 48)
        bas = zone[3] - CADRE_ALERTE_MARGE
        son = app.__dict__.get("_son_bandeau")
        if son is not None and son.winfo_exists():
            bas = min(bas, son.winfo_rooty() - 8)
        for c in empiles:
            bas -= c.winfo_height() + 8
        t.geometry("+%d+%d" % (zone[2] - t.winfo_reqwidth() - CADRE_ALERTE_MARGE, max(zone[1], bas - t.winfo_reqheight())))
        t.deiconify()
        empiles.append(t)
        app._cadres_alerte = empiles
        t.after(duree * 1000, lambda: t.winfo_exists() and t.destroy())
        return t

    def _ui_mail(self, o):
        m = ttk.LabelFrame(o, text="E-mail à chaque alerte de prix", padding=10)
        m.pack(anchor="w", pady=(12, 0))
        ttk.Checkbutton(m, text="Envoyer un e-mail automatiquement quand une alerte de prix se déclenche",
                        variable=self.cfg["mail_actif"], command=self._sauver_tout_de_suite).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(m, text="Envoyer à :").grid(row=1, column=0, sticky="w", pady=(6, 2))
        e = ttk.Entry(m, textvariable=self.cfg["mail_dest"], width=34)
        e.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 2))
        e.bind("<FocusOut>", lambda ev: self._sauver_tout_de_suite())
        ttk.Button(m, text="Compte d'envoi…", command=self._mail_dialogue).grid(row=1, column=2, sticky="w", padx=4, pady=(6, 2))
        ttk.Button(m, text="✉ Envoyer un e-mail d'essai", command=self._mail_essai).grid(row=1, column=3, sticky="w", padx=4, pady=(6, 2))
        self.mail_etat = ttk.Label(m, text=self._mail_resume(), foreground="#5d6b66", wraplength=760, justify="left")
        self.mail_etat.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))

    def _mail_resume(self):
        c = mail_compte()
        return ("Compte d'envoi : %s (%s). " % (c[0], c[1]) if c else "Aucun compte d'envoi : clique « Compte d'envoi… ». ") + \
            "Au plus %d e-mails par heure. Le mot de passe est rangé dans le coffre de Windows." % MAIL_MAX_PAR_HEURE

    def _mail_etat_maj(self, texte, couleur="#5d6b66"):
        for e in [self] + list(getattr(self.winfo_toplevel(), "espaces", {}).values()):
            lab = e.__dict__.get("mail_etat")
            if lab is not None and lab.winfo_exists():
                lab.config(text=texte, foreground=couleur)

    def _mail_en_fond(self, dest, sujet, corps, fini):
        res = []

        def _envoi():
            try:
                mail_envoyer(dest, sujet, corps)
                res.append(None)
            except Exception as ex:
                res.append(ex)
        threading.Thread(target=_envoi, daemon=True).start()

        def attendre():
            if res:
                fini(res[0])
            else:
                self.after(300, attendre)
        self.after(300, attendre)

    def _mail_essai(self):
        dest = self.cfg["mail_dest"].get().strip()
        if not mail_adresse_valide(dest):
            self._mail_etat_maj("Adresse « Envoyer à » invalide (exemple : prenom@exemple.fr).", "#b3261e")
            return
        if not mail_compte():
            self._mail_etat_maj("Enregistre d'abord le compte d'envoi (« Compte d'envoi… »).", "#b3261e")
            return
        self._mail_etat_maj("Envoi de l'e-mail d'essai…")
        self._mail_en_fond(dest, "%s : e-mail d'essai" % NOM_LOGICIEL,
                           "Ceci est un essai : les alertes de prix arriveront ainsi.\n\n%s" % NOM_LOGICIEL,
                           lambda ex: self._mail_etat_maj("✔ E-mail d'essai envoyé : regarde la boîte de réception (et les indésirables)."
                                                          if ex is None else "✖ " + mail_erreur_lisible(ex),
                                                          "#1f7a3a" if ex is None else "#b3261e"))

    def _mail_alerte(self, txt):
        if not self.cfg["mail_actif"].get():
            return
        dest = self.cfg["mail_dest"].get().strip()
        if not mail_adresse_valide(dest) or not mail_compte():
            self._mail_etat_maj("✖ E-mail d'alerte non envoyé : adresse ou compte d'envoi manquant.", "#b3261e")
            return
        if not mail_quota_ok():
            journal_erreur("e-mail d'alerte", RuntimeError("plus de %d e-mails dans l'heure : envoi suspendu" % MAIL_MAX_PAR_HEURE))
            return
        _MAIL_ENVOIS.append(time.time())
        heure = dt.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        def fini(ex):
            if ex is None:
                self._mail_etat_maj("✔ Dernier e-mail d'alerte envoyé à %s." % heure[11:16], "#1f7a3a")
            else:
                msg = mail_erreur_lisible(ex)
                self._mail_etat_maj("✖ E-mail d'alerte de %s non envoyé : %s" % (heure[11:16], msg), "#b3261e")
                journal_erreur("e-mail d'alerte", RuntimeError(msg))
        self._mail_en_fond(dest, txt, "%s\n\nAlerte déclenchée le %s.\n\n%s" % (txt, heure, NOM_LOGICIEL), fini)

    def _mail_dialogue(self):
        d = tk.Toplevel(self)
        d.title("Compte d'envoi des e-mails")
        d.transient(self.winfo_toplevel())
        d.resizable(False, False)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        c = mail_compte()
        type_ = next((k for k, (sv, _) in MAIL_SERVEURS.items() if c and sv and sv == c[1]), list(MAIL_SERVEURS)[-1] if c else list(MAIL_SERVEURS)[0])
        v = {"type": tk.StringVar(value=type_), "adresse": tk.StringVar(value=c[0] if c else ""),
             "serveur": tk.StringVar(value=c[1] if c else MAIL_SERVEURS[type_][0]),
             "port": tk.StringVar(value=str(c[2]) if c else str(MAIL_SERVEURS[type_][1])), "mdp": tk.StringVar()}
        ttk.Label(f, wraplength=470, justify="left", text=(
            "Ce compte ENVOIE les e-mails d'alerte (il peut être le même que le destinataire).\n"
            "Gmail : active la validation en 2 étapes, puis crée un « mot de passe d'application » "
            "(Compte Google › Sécurité › Mots de passe des applications) et colle-le ici — pas ton mot de passe habituel.\n"
            "Autre messagerie : serveur SMTP et port donnés par ton hébergeur (465 = SSL ; 587 = STARTTLS).")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        cb = ttk.Combobox(f, textvariable=v["type"], values=list(MAIL_SERVEURS), width=36, state="readonly")

        def type_choisi(_e=None):
            sv, pt = MAIL_SERVEURS[v["type"].get()]
            if sv:
                v["serveur"].set(sv)
            v["port"].set(str(pt))
        cb.bind("<<ComboboxSelected>>", type_choisi)
        lignes = (("Messagerie", cb), ("Adresse d'envoi", ttk.Entry(f, textvariable=v["adresse"], width=38)),
                  ("Mot de passe", ttk.Entry(f, textvariable=v["mdp"], width=38, show="•")),
                  ("Serveur SMTP", ttk.Entry(f, textvariable=v["serveur"], width=38)),
                  ("Port", ttk.Entry(f, textvariable=v["port"], width=8)))
        for i, (lib, w_) in enumerate(lignes, 1):
            ttk.Label(f, text=lib).grid(row=i, column=0, sticky="w", pady=3)
            w_.grid(row=i, column=1, sticky="w", padx=(8, 0), pady=3)
        etat = ttk.Label(f, text="Mot de passe vide = garder celui déjà enregistré." if c else "", foreground="#5d6b66",
                         wraplength=470, justify="left")
        etat.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def enregistrer():
            adresse, serveur = v["adresse"].get().strip(), v["serveur"].get().strip()
            mdp = v["mdp"].get() or (c[3] if c else "")
            try:
                port = int(v["port"].get())
            except ValueError:
                port = 0
            if not mail_adresse_valide(adresse):
                etat.config(text="Adresse d'envoi invalide.", foreground="#b3261e")
                return
            if not re.match(r"^[A-Za-z0-9.-]{3,253}$", serveur) or port not in (465, 587):
                etat.config(text="Serveur SMTP ou port invalide (port 465 ou 587).", foreground="#b3261e")
                return
            if not mdp:
                etat.config(text="Saisis le mot de passe.", foreground="#b3261e")
                return
            try:
                coffre_ecrire(_mail_coffre(), adresse, json.dumps({"serveur": serveur, "port": port, "mdp": mdp}))
            except OSError as ex:
                etat.config(text="Coffre de Windows : %s" % ex, foreground="#b3261e")
                return
            self._mail_etat_maj(self._mail_resume())
            d.destroy()

        def effacer():
            coffre_effacer(_mail_coffre())
            self._mail_etat_maj(self._mail_resume())
            d.destroy()
        b = ttk.Frame(f)
        b.grid(row=7, column=0, columnspan=2, sticky="e", pady=(10, 0))
        if c:
            bouton(b, "Effacer le compte", effacer, "rouge").pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=6)
        bouton(b, "Enregistrer", enregistrer, "vert").pack(side="left")
        d.bind("<Escape>", lambda e: d.destroy())
        return d

    def _mode(self, convertir=True):
        turbo = self.mode.get() == "turbo"
        prec = getattr(self, "_mode_prec", None)
        if convertir and prec is not None and prec != self.mode.get() and self.turbo:

            t = self.turbo
            def conv(x):
                v = float(str(x).replace(",", "."))
                return ("%.2f" % prix_turbo(v, t["strike"], t["parite"], t["sens"], decalage_de(t))) if turbo else \
                       ("%.1f" % cac_depuis_turbo(v, t["strike"], t["parite"], t["sens"], decalage_de(t)))
            for k in ("entree", "sortie", "cible"):
                try:
                    self.v[k].set(conv(self.v[k].get()))
                except ValueError:
                    pass
            for lv, _ in self.renf:
                try:
                    if lv.get().strip():
                        lv.set(conv(lv.get()))
                except ValueError:
                    pass
        self._mode_prec = self.mode.get()
        u = "prix turbo €" if turbo else "indice"
        self.lab["entree"].config(text="Entrée (%s)" % u)
        self.lab["sortie"].config(text="Sortie / stop (%s)" % u)
        self.lab["cible"].config(text="Objectif (%s)" % u)
        self.cadre_renf.config(text="Renforts (%s ; quantité)" % u)
        self.lab["ecart"].config(text="Écart achat/vente (€)" + (" — ignoré" if turbo else ""))
        self.calc()


    def _libelle_court(self, isin):
        t = self.ref.get(isin, {})
        if t.get("incomplet"):
            return "—  ·  %s  ·  à compléter (%s)" % (isin, t.get("libelle", "")[:28])
        if t.get("desactive"):
            return "%s  ·  %s  ·  DÉSACTIVÉ %s %s" % (t.get("code") or "—", isin, t.get("indice", "?"), t.get("sens", "?"))
        return "%s  ·  %s  ·  %s %s barrière %s" % (t.get("code") or "—", isin, t.get("indice", "?"), t.get("sens", "?"), t.get("barriere", "?"))

    def _liste(self):
        ordre = sorted(self.ref, key=lambda i: (self.ref[i].get("incomplet", False), self.ref[i].get("indice", ""),
                                                self.ref[i].get("sens", ""), self.ref[i].get("barriere", 0)))
        self.combo["values"] = [self._libelle_court(i) for i in ordre]

    def chercher(self):
        brut = self.isin.get().strip()
        isin = self._isin_courant()
        if isin and not RE_ISIN.fullmatch(isin) and re.fullmatch(r"[A-Z0-9]{4,6}", isin):

            try:
                self.winfo_toplevel().config(cursor="watch"); self.update()
                trouve = sg_isin_depuis_mnemo(isin)
            except Exception:
                trouve = None
            finally:
                self.winfo_toplevel().config(cursor="")
            if trouve:
                isin = trouve
        t = self.ref.get(isin)
        if t and t.get("incomplet"):
            self.turbo = None
            self.info.config(text="Libellé incomplet pour %s : clique sur « Coller un libellé » une fois." % isin, foreground="#b3261e")
            self.calc()
            return
        if t:
            if brut != self._libelle_court(isin):
                self.isin.set(self._libelle_court(isin))
            self.turbo = t
            self.info.config(text="Mnémo %s · %s %s · barrière %s · strike %s · parité %s%s"
                             % (t.get("code") or "—", t["indice"], t["sens"], t["barriere"], t["strike"], t["parite"],
                                "  —  DÉSACTIVÉ chez SG : à effacer" if t.get("desactive") else
                                ("  (%s du %s)" % ("BNP" if t.get("emetteur") == "BNP" else "SG", t["maj"]) if t.get("maj") else "")),
                             foreground="#b3261e" if t.get("desactive") else "#0f6b5a")
        elif re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
            self.turbo = None
            try:
                self.winfo_toplevel().config(cursor="watch"); self.update()
                fiche, brut_sg = sg_fiche_isin(isin)
            except Exception as e:
                fiche, brut_sg = None, None
                self.info.config(text="Référence inconnue et site SG injoignable (%s). Importe ou colle le libellé." % e, foreground="#b3261e")
            finally:
                self.winfo_toplevel().config(cursor="")
            if fiche:
                self.ref[isin] = fiche
                sauver_ref(self.ref)
                return self.chercher()
            if brut_sg is not None:
                self.info.config(text="%s est désactivé ou n'est plus coté chez SG." % isin if brut_sg else "%s introuvable chez SG." % isin,
                                 foreground="#b3261e")
        else:
            self.turbo = None
            self.info.config(text="Référence inconnue. Choisis un turbo dans la liste ou tape un ISIN complet.", foreground="#b3261e")
        self.calc()

    def importer(self):
        ch = filedialog.askopenfilename(title="Export Transactions du courtier", filetypes=[("Excel", "*.xlsx")])
        if not ch:
            return
        try:
            n = importer_transactions(ch, self.ref)
            sauver_ref(self.ref)
            messagebox.showinfo("Import", "%d nouveau(x) turbo(s). Référentiel : %d turbos." % (n, len(self.ref)))
            self.chercher()
        except Exception as e:
            messagebox.showerror("Import", "Lecture impossible : %s" % e)

    def coller(self):
        w = tk.Toplevel(self)
        w.title("Libellé du turbo")
        ttk.Label(w, text="Colle le libellé (ex. SG CAC 40 TURBO ILLIMITÉS BEST CALL BAR 7689.33 STR 7689.33 P 100)").pack(padx=8, pady=4)
        txt = tk.Text(w, height=3, width=70)
        txt.pack(padx=8)

        def ok():
            info = parser_libelle(txt.get("1.0", "end"))
            isin = self._isin_courant()
            if not info or not isin:
                messagebox.showerror("Libellé", "Saisis l'ISIN puis un libellé contenant CALL/PUT, BAR, STR et P.", parent=w)
                return
            self.ref[isin] = info
            sauver_ref(self.ref)
            w.destroy()
            self.chercher()
        ttk.Button(w, text="Enregistrer", command=ok).pack(pady=6)

    def _isin_courant(self):
        brut = self.isin.get().strip().upper()
        m = RE_ISIN.search(brut)
        if m:
            return m.group(1)
        mot = brut.split()[0] if brut else ""
        for isin, t in self.ref.items():
            if (t.get("code") or "").upper() == mot:
                return isin
        return mot

    def importer_pdf(self):
        ch = filedialog.askopenfilename(title="PDF du turbo (DIC, fiche produit, termsheet)", filetypes=[("PDF", "*.pdf")])
        if ch:
            self.importer_pdf_fichier(ch)

    def importer_pdf_fichier(self, ch):
        try:
            txt = texte_pdf(ch)
        except Exception as e:
            messagebox.showerror("PDF", "Lecture impossible : %s" % e)
            return
        info = extraire_caracteristiques(txt)
        if not info.get("strike") and not info.get("barriere"):
            try:
                import pypdf
                manque = False
            except ImportError:
                manque = True
            if manque and messagebox.askyesno("PDF", "Pour lire ce PDF il faut le module pypdf (gratuit).\nL'installer maintenant ?"):
                import subprocess, sys
                try:
                    subprocess.run([sys.executable, "-m", "pip", "install", "--user", "pypdf"], check=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=180)
                    return self.importer_pdf_fichier(ch)
                except Exception as e:
                    messagebox.showerror("PDF", "Installation impossible : %s\nCommande à lancer : py -m pip install pypdf" % e)
            messagebox.showwarning("PDF", "Je n'ai pas trouvé la barrière ni le strike dans ce PDF.\n"
                                   "Si le PDF est une image ou très protégé, installe pypdf (commande : py -m pip install pypdf) "
                                   "ou saisis les valeurs à la main.")
        self.fiche(info, source="PDF : " + os.path.basename(ch))

    def fiche(self, info=None, source="Saisie manuelle"):
        isin0 = (info or {}).get("isin") or self._isin_courant()
        base = dict(self.ref.get(isin0, {})) if isin0 in self.ref and not self.ref[isin0].get("incomplet") else {}
        base.update({k: v for k, v in (info or {}).items() if v not in (None, "")})
        w = tk.Toplevel(self)
        w.title("Fiche turbo — vérifie avant d'enregistrer")
        ttk.Label(w, text=source, foreground="#5d6b66").grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 4))
        champs = [("isin", "ISIN", isin0), ("indice", "Sous-jacent (CAC40, DAX, NAS100, DJ…)", base.get("indice", "CAC40")),
                  ("sens", "Sens (CALL / PUT)", base.get("sens", "CALL")), ("barriere", "Barrière", base.get("barriere", "")),
                  ("strike", "Strike", base.get("strike", "")), ("parite", "Parité", base.get("parite", 100))]
        vars_ = {}
        for i, (k, lab, val) in enumerate(champs, 1):
            ttk.Label(w, text=lab).grid(row=i, column=0, sticky="w", padx=8, pady=2)
            vars_[k] = tk.StringVar(value=str(val))
            ttk.Entry(w, textvariable=vars_[k], width=22).grid(row=i, column=1, sticky="w", padx=8, pady=2)

        def ok():
            try:
                isin = vars_["isin"].get().strip().upper()
                if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
                    raise ValueError("ISIN invalide (12 caractères, ex. DE000XX00000)")
                sens = vars_["sens"].get().strip().upper()
                if sens not in ("CALL", "PUT"):
                    raise ValueError("Sens : CALL ou PUT")
                rec = {"indice": vars_["indice"].get().strip().upper() or "?", "sens": sens,
                       "barriere": _nombre(vars_["barriere"].get()), "strike": _nombre(vars_["strike"].get()),
                       "parite": int(_nombre(vars_["parite"].get())), "libelle": source}
            except ValueError as e:
                messagebox.showerror("Fiche turbo", "Valeur incorrecte : %s" % e, parent=w)
                return
            self.ref[isin] = rec
            sauver_ref(self.ref)
            w.destroy()
            self.isin.set(isin)
            self.chercher()
        bb = ttk.Frame(w)
        bb.grid(row=len(champs) + 1, column=0, columnspan=2, pady=8)
        ttk.Button(bb, text="Enregistrer", command=ok).pack(side="left", padx=4)
        ttk.Button(bb, text="Annuler", command=w.destroy).pack(side="left", padx=4)

    def maj_sg(self, silencieux=False):
        actifs, desact, erreurs = 0, [], 0
        self.winfo_toplevel().config(cursor="watch"); self.update()
        cache = {}
        try:
            for isin in list(self.ref):
                if est_bnp(isin):
                    t0 = self.ref[isin]
                    u = BNP_PAR_CODE.get(t0.get("indice"))
                    if not u:
                        continue
                    try:
                        cle = ("bnp", u, t0.get("sens", "CALL"))
                        if cle not in cache:
                            cache[cle] = bnp_liste(u, t0.get("sens", "CALL"))
                    except Exception:
                        erreurs += 1
                        continue
                    trouve = next((p for p in cache[cle] if p.get("Isin") == isin and p.get("Status") == SG_ACTIF), None)
                    if trouve:
                        fiche = sg_vers_fiche(trouve)
                        if t0.get("decalage") is not None:
                            fiche["decalage"] = t0["decalage"]
                        self.ref[isin] = fiche
                        actifs += 1
                    else:
                        self.ref[isin]["desactive"] = True
                        desact.append(isin)
                    continue
                try:
                    base = sg_get("Products/" + isin)
                except Exception:
                    erreurs += 1
                    continue
                if not base or base.get("Status") != SG_ACTIF:
                    self.ref[isin]["desactive"] = True
                    desact.append(isin)
                    continue
                trouve = None
                for sens in ("CALL", "PUT"):
                    cle = (base["AssetId"], sens)
                    if cle not in cache:
                        cache[cle] = sg_liste(*cle)
                    trouve = next((p for p in cache[cle] if p.get("Isin") == isin), None)
                    if trouve:
                        break
                if trouve:
                    fiche = sg_vers_fiche(trouve)
                    try:
                        if base["AssetId"] == 579 and float(trouve.get("Bid") or 0) > 0:
                            if "niv_cac" not in cache:
                                cache["niv_cac"] = niveau_direct(579)
                            if cache["niv_cac"]:
                                fiche["decalage"] = round(mesurer_decalage(prix_vivants(trouve, cache["niv_cac"])[0], cache["niv_cac"], fiche["strike"],
                                                                           fiche["parite"], fiche["sens"]), 3)
                    except Exception:
                        pass
                    self.ref[isin] = fiche
                    actifs += 1
                else:
                    self.ref[isin]["desactive"] = True
                    desact.append(isin)
            sauver_ref(self.ref)
        finally:
            self.winfo_toplevel().config(cursor="")
        self._liste()
        if not silencieux:
            msg = "%d turbo(s) mis à jour.\n%d désactivé(s) : %s" % (actifs, len(desact), ", ".join(desact) or "aucun")
            if erreurs:
                msg += "\n%d erreur(s) réseau." % erreurs
            if desact and messagebox.askyesno("Mise à jour SG", msg + "\n\nEffacer les turbos désactivés de la liste ?"):
                self.effacer_desactives(confirmer=False)
            elif not desact:
                messagebox.showinfo("Mise à jour SG", msg)
        self.chercher()

    def effacer_desactives(self, confirmer=True):
        liste = [i for i, t in self.ref.items() if t.get("desactive")]
        if not liste:
            if confirmer and messagebox.askyesno("Turbos désactivés", "Aucun turbo marqué désactivé.\nVérifier maintenant auprès de SG ?"):
                self.maj_sg()
            return
        if confirmer and not messagebox.askyesno("Turbos désactivés", "Effacer %d turbo(s) désactivé(s) ?\n%s\n(une sauvegarde est gardée)"
                                                 % (len(liste), "\n".join(liste))):
            return
        for i in liste:
            del self.ref[i]
        sauver_ref(self.ref)
        self._liste()
        if self._isin_courant() in liste:
            self.isin.set("")
            self.turbo = None
        self.info.config(text="%d turbo(s) désactivé(s) effacé(s)." % len(liste), foreground="#5d6b66")
        self.calc()


    def _ui_veilleur(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        self.w_vars = {}
        for i, (k, lab, val, w) in enumerate([("niveaux", "Mes niveaux (séparés par des espaces)", "", 38),
                                              ("veille", "Clôture veille", "", 9),
                                              ("hveille", "Haut veille", "", 9),
                                              ("bveille", "Bas veille", "", 9),
                                              ("freq", "Lecture toutes les (s)", "15", 5),
                                              ("meche", "Mèche mini (pts)", "6", 5)]):
            ttk.Label(h, text=lab).grid(row=i // 3, column=2 * (i % 3), sticky="w", padx=4, pady=2)
            self.w_vars[k] = tk.StringVar(value=val)
            ttk.Entry(h, textvariable=self.w_vars[k], width=w).grid(row=i // 3, column=2 * (i % 3) + 1, sticky="w", padx=4)
        self.w_btn = bouton(h, "▶ Démarrer la veille", self.veille_basculer, "vert")
        self.w_btn.grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=6)
        self.w_son = tk.BooleanVar(value=True)
        ttk.Checkbutton(h, text="Son", variable=self.w_son).grid(row=2, column=2, sticky="w")
        self.w_ut = tk.StringVar(value="15 min")
        fu = ttk.Frame(h)
        fu.grid(row=2, column=6, columnspan=2, sticky="w", padx=4)
        ttk.Label(fu, text="Signaux sur :").pack(side="left")
        ttk.Combobox(fu, textvariable=self.w_ut, values=UT_SIGNAUX, width=19, state="readonly").pack(side="left", padx=4)
        bouton(h, "Importer un historique (CSV)", self.w_importer_csv, "gris").grid(row=2, column=3, columnspan=3, sticky="w", padx=4)
        self.w_prix = tk.Label(o, text="%s : —" % self.ind["nom"], font=("Segoe UI", 20, "bold"), anchor="w")
        self.w_prix.pack(fill="x", pady=(4, 0))
        self.w_etat = ttk.Label(o, text="Veille arrêtée. Source : prix des turbos SG (CAC déduit des calls et puts, écart ~1-2 pts avec Euronext), "
                                       "pendant les heures de cotation.", foreground="#5d6b66")
        self.w_etat.pack(anchor="w")
        self.w_conf = tk.Label(o, text="Confluence 15 min : en attente d'historique (40 bougies 15 min, ou importe un CSV).",
                               anchor="w", justify="left", font=("Consolas", 10), bg="#f3f5f4", padx=8, pady=6, wraplength=1150)

        cadre = tk.PanedWindow(o, orient="horizontal", sashwidth=8, sashrelief="raised", bg="#c9d3cf")
        cadre.pack(fill="both", expand=True, pady=6)
        g = ttk.Frame(cadre)
        cadre.add(g, stretch="never", minsize=150)

        tb = ttk.Frame(g)
        tb.pack(fill="x")
        ttk.Label(tb, text="Bougies :").pack(side="left")
        self.w_tab_btn = barre_unites(tb, ["5m", "15m"], lambda: {"5 min": "5m", "15 min": "15m"}.get(self.cfg["tab_ut"].get(), "5m"),
                                      lambda u: (self.cfg["tab_ut"].set({"5m": "5 min", "15m": "15 min"}[u]), self._w_remplir_table()))
        self.w_b5 = ttk.Treeview(g, columns=("h", "o", "hi", "lo", "c", "s"), show="headings", height=16)
        for c_, t_, w_ in zip(("h", "o", "hi", "lo", "c", "s"), ("Heure", "Ouv.", "Haut", "Bas", "Clôt.", "Signal"), (84, 62, 62, 62, 62, 110)):
            self.w_b5.heading(c_, text=t_)
            self.w_b5.column(c_, width=w_, anchor="e" if c_ != "s" else "w")
        self.w_b5.tag_configure("v", foreground="#1f7a3a")
        self.w_b5.tag_configure("r", foreground="#b3261e")
        self.w_b5.pack(fill="both", expand=True)
        self.w_signal_bougie = {}
        self.w_attente = []
        d = ttk.Frame(cadre)
        cadre.add(d, stretch="always", minsize=200)
        ttk.Label(d, text="Alertes (niveaux franchis, figures sur bougies 5 et 15 min fermées)").pack(anchor="w")
        self.w_log = tk.Text(d, height=18, wrap="word", font=("Segoe UI", 10))
        self.w_log.pack(fill="both", expand=True)
        for tag, col in (("achat", "#1f7a3a"), ("vente", "#b3261e"), ("info", "#1f4fbf"), ("err", "#9a5b00")):
            self.w_log.tag_configure(tag, foreground=col)
        ttk.Label(o, text="Le veilleur prévient, il ne décide pas : vérifie sur tes graphiques. "
                          "Aucun ordre n'est passé.", foreground="#5d6b66").pack(anchor="w")
        self.w_actif, self.w_q, self.w_dernier = False, queue.Queue(), None
        self.w_b5m, self.w_b15m, self.w_b60m = Bougies(5), Bougies(15), Bougies(60)
        self.w_b3m = Bougies(3)
        self._w_charger_bougies()
        self._w_remplir_table()
        self.after(300, self.w_maj_confluence)

    def _w_remplir_table(self):
        if not hasattr(self, "w_b5"):
            return
        bg = self.w_b15m if self.cfg["tab_ut"].get() == "15 min" else self.w_b5m
        self.w_b5.delete(*self.w_b5.get_children())
        for x in bg.liste[-120:]:
            self._w_ligne_table(x, "end_top")
        if hasattr(self, "w_tab_btn"):
            self.w_tab_btn.rafraichir()

    def _w_ligne_table(self, x, ou="top"):
        cle = (self.cfg["tab_ut"].get(), x["t"])
        vals = (x["t"].strftime("%H:%M") if x["t"].date() == dt.date.today() else x["t"].strftime("%d/%m %H:%M"),
                "%.1f" % x["o"], "%.1f" % x["h"], "%.1f" % x["l"], "%.1f" % x["c"], self.w_signal_bougie.get(cle, ""))
        self.w_b5.insert("", 0, iid=None, values=vals, tags=("v" if x["c"] >= x["o"] else "r",))

    def _w_marquer(self, unite, t, txt):
        cle = (unite, t)
        if txt in self.w_signal_bougie.get(cle, ""):
            return
        self.w_signal_bougie[cle] = (self.w_signal_bougie.get(cle, "") + " " + txt).strip()
        if self.cfg["tab_ut"].get() == unite:
            for iid in self.w_b5.get_children()[:30]:
                v = list(self.w_b5.item(iid, "values"))
                if v and v[0] in (t.strftime("%H:%M"), t.strftime("%d/%m %H:%M")):
                    v[5] = self.w_signal_bougie[cle]
                    self.w_b5.item(iid, values=v)
                    break

    def _w_signal15(self, sens, txt, fermee):
        if self.w_ut.get() != MODE_CONF5 or sens not in ("achat", "vente"):
            self._w_log(txt, sens, sens in ("achat", "vente"))
            return
        fin = fermee["t"] + dt.timedelta(minutes=15)
        for a in self.w_attente:
            if a["sens"] == sens and a["fin"] == fin:
                a["txt"].append(txt)
                break
        else:
            self.w_attente.append({"sens": sens, "fin": fin, "txt": [txt], "b5": []})
        self._w_log("%s — en attente de confirmation : 2 bougies 5 min %s (%s et %s)" % (
            txt, "VERTES" if sens == "achat" else "ROUGES", fin.strftime("%H:%M"), (fin + dt.timedelta(minutes=5)).strftime("%H:%M")), "info")
        self._w_marquer("15 min", fermee["t"], "%s ?" % ("▲" if sens == "achat" else "▼"))

    def _w_confirmer(self, b5):
        reste = []
        for a in self.w_attente:
            if b5["t"] < a["fin"]:
                reste.append(a)
                continue
            a["b5"].append(b5)
            ok_sens = b5["c"] > b5["o"] if a["sens"] == "achat" else b5["c"] < b5["o"]
            fleche = "▲" if a["sens"] == "achat" else "▼"
            if not ok_sens:
                self._w_log("Signal 15 min %s de %s ANNULÉ : bougie 5 min de %s %s (%s)" % (
                    a["sens"].upper(), (a["fin"] - dt.timedelta(minutes=15)).strftime("%H:%M"), b5["t"].strftime("%H:%M"),
                    "rouge ou neutre" if a["sens"] == "achat" else "verte ou neutre", " · ".join(a["txt"])), "info")
                self._w_marquer("5 min", b5["t"], "✘ %s annulé" % fleche)
            elif len(a["b5"]) >= 2 and confirme_5min(a["sens"], a["b5"][0], a["b5"][1]):
                self._w_log("✔ Signal 15 min %s CONFIRMÉ par 2 bougies 5 min (%s et %s, clôture %.1f) — %s. "
                            "" % (
                                a["sens"].upper(), a["b5"][0]["t"].strftime("%H:%M"), b5["t"].strftime("%H:%M"), b5["c"], " · ".join(a["txt"])),
                            a["sens"], True)
                self._w_marquer("5 min", b5["t"], "✔ %s confirmé" % fleche)
            else:
                self._w_marquer("5 min", b5["t"], "%s 1/2" % fleche)
                reste.append(a)
        self.w_attente = reste


    def _w_charger_bougies(self):
        d, msg = lire_json_protege(os.path.join(DOSSIER, self.ind["bougies"]), {}, "Bougies %s" % self.ind["nom"])
        if msg:
            self.__dict__["_msg_donnees"] = msg
        try:
            for cle, bg in (("3", self.w_b3m), ("5", self.w_b5m), ("15", self.w_b15m), ("60", self.w_b60m)):
                bg.liste = [dict(x, t=dt.datetime.fromisoformat(x["t"])) for x in d.get(cle, [])][-MAX_BOUGIES:]
        except (ValueError, KeyError, TypeError, AttributeError) as ex:
            journal_erreur("bougies %s" % self.ind["nom"], ex)
        if not self.w_b60m.liste and self.w_b15m.liste:
            self.w_b60m.liste = agreger(self.w_b15m.liste, 60)[-300:]

    def _w_nettoyer_bougies(self):
        for bg in (self.w_b3m, self.w_b5m, self.w_b15m, self.w_b60m):
            bg.liste = filtrer_aberrations(sorted(bg.liste, key=lambda x: x["t"]))
        h = {b["t"]: b for b in self.w_b60m.liste}
        for bg in (self.w_b3m, self.w_b5m, self.w_b15m):
            bg.liste = [b for b in bg.liste
                        if not (b["o"] == b["h"] == b["l"] == b["c"])
                        and not (b["t"] in h and all(abs(b[k] - h[b["t"]][k]) < 1e-6 for k in "ohlc"))]
        if self._seance_europe():
            clotures = self._clotures_officielles()
            for bg in (self.w_b3m, self.w_b5m, self.w_b15m, self.w_b60m):
                bg.liste = appliquer_clotures([b for b in replier_fixing(bg.liste) if not self._hors_seance(b["t"])], clotures)

    def _clotures_officielles(self):
        auj = dt.date.today()
        out = {x["t"].date(): x["c"] for x in getattr(self, "_t_jours", []) or [] if x["t"].date() < auj and x.get("c")}
        maintenant = dt.datetime.now()
        c = _REF_CACHE.get(self.ind.get("aid")) or {}
        if maintenant.time() >= CLOTURE_PUBLIEE and c.get("v") and c.get("t") and c["t"].date() == auj and c["t"].time() >= CLOTURE_PUBLIEE:
            out[auj] = c["v"]
        return out

    def _seance_europe(self):
        return self.ind["code"] in SEANCE_EUROPE_CODES

    def _hors_seance(self, t):
        return self._seance_europe() and (t.weekday() >= 5 or not SEANCE_EUROPE[0] <= t.time() < SEANCE_EUROPE[1])

    def _w_sauver_bougies(self):
        try:
            self._w_nettoyer_bougies()
            d = {cle: [dict(x, t=x["t"].isoformat()) for x in bg.liste[-MAX_BOUGIES:]]
                 for cle, bg in (("3", self.w_b3m), ("5", self.w_b5m), ("15", self.w_b15m), ("60", self.w_b60m))}
            ecrire_json_sur(os.path.join(DOSSIER, self.ind["bougies"]), d, "bougies %s" % self.ind["nom"])
            for unite, bg in (("5", self.w_b5m), ("15", self.w_b15m)):
                archiver_bougies(self.ind["code"], unite, bg.liste)
        except (KeyError, TypeError, AttributeError) as ex:
            journal_erreur("bougies %s" % self.ind["nom"], ex)

    def w_importer_csv(self):
        ch = filedialog.askopenfilename(title="Historique CSV (time, open, high, low, close)", filetypes=[("CSV", "*.csv")])
        if not ch:
            return
        try:
            import csv
            lignes = list(csv.DictReader(open(ch, encoding="utf-8-sig")))
            b = []
            for r in lignes:
                r = {k.strip().lower(): v for k, v in r.items()}
                tv = r.get("time") or r.get("datetime") or r.get("date")
                t = dt.datetime.fromtimestamp(int(float(tv))) if tv.replace(".", "").isdigit() else dt.datetime.fromisoformat(tv.replace("Z", "")[:19])
                d_ = {"t": t.replace(tzinfo=None), "o": float(r["open"]), "h": float(r["high"]), "l": float(r["low"]), "c": float(r["close"])}
                try:
                    if r.get("volume") not in (None, "", "NaN"):
                        d_["v"] = float(r["volume"])
                except ValueError:
                    pass
                b.append(d_)
            b.sort(key=lambda x: x["t"])
            pas = statistics.median([(b[i + 1]["t"] - b[i]["t"]).total_seconds() / 60 for i in range(min(len(b) - 1, 50))])
            cible = self.w_b60m if pas >= 45 else self.w_b15m if pas >= 10 else self.w_b5m
            cible.liste = b[-300:]
            if cible is self.w_b15m:
                self.w_b60m.liste = agreger(b, 60)[-300:]
            self._w_sauver_bougies()
            self._w_log("Historique importé : %d bougies de %.0f min." % (len(b), pas))
            self.w_maj_confluence()
        except Exception as e:
            messagebox.showerror("Import CSV", "Lecture impossible : %s\nColonnes attendues : time, open, high, low, close." % e)

    def w_maj_confluence(self, alerter=False, fermee=None):
        try:
            h_, b_, c_ = (float(self.w_vars[k].get().replace(",", ".")) for k in ("hveille", "bveille", "veille"))
            pv = pivots_classiques(h_, b_, c_)
        except ValueError:
            pv = None
        bougies = self.w_b15m.liste + ([self.w_b15m.courante] if self.w_b15m.courante else [])
        res = confluence(bougies, pv["P"] if pv else None, self._w_niveaux())
        ptxt = ("Pivots : " + "  ".join("%s %.0f" % (k, pv[k]) for k in ("S3", "S2", "S1", "P", "R1", "R2", "R3"))) if pv else ""
        if not res:
            self.w_conf.config(text="Confluence 15 min : historique insuffisant (%d/40 bougies 15 min). Importe un CSV 15 min "
                                    "pour l'avoir tout de suite.\n%s" % (len(bougies), ptxt), fg="#5d6b66")
            self._conf_graph = (["Indicateurs 15 min : %d/40 bougies" % len(bougies)], "#5d6b66")
            return
        bb = res["bb"]
        lignes = ["Confluence 15 min   ACHAT %d/4   |   VENTE %d/4      RSI %.1f (moy %.1f)  Stoch %.0f/%.0f  Squeeze %.1f %s"
                  % (res["sa"], res["sv"], res["rsi"], res["rsi_sma"], res["k"], res["d"], res["sqz"], "(compression)" if res["sqz_on"] else ""),
                  "Bollinger 20/2 : bas %.1f  milieu %.1f  haut %.1f%s" % (bb[0], bb[1], bb[2],
                  {"achat": "   → réintégration par le BAS", "vente": "   → réintégration par le HAUT"}.get(res["bol"], "")),
                  ptxt]
        for nom, cr in (("Achat", res["achat"]), ("Vente", res["vente"])):
            lignes.append(nom + " : " + " · ".join(("✔ " if ok else "✘ ") + txt for txt, ok in cr))
        coul = "#1f7a3a" if res["sa"] >= 3 and res["sa"] > res["sv"] else "#b3261e" if res["sv"] >= 3 and res["sv"] > res["sa"] else "#15211d"
        self.w_conf.config(text="\n".join(lignes), fg=coul)
        self._conf_graph = (["Confluence 15 min  ACHAT %d/4 | VENTE %d/4" % (res["sa"], res["sv"]),
                             "RSI %.0f (moy %.0f)  Stoch %.0f/%.0f  Squeeze %.1f" % (res["rsi"], res["rsi_sma"], res["k"], res["d"], res["sqz"]),
                             "Bollinger %.0f / %.0f / %.0f" % (bb[0], bb[1], bb[2])], coul)
        self._tdb_dessiner()
        if False:

            envoi = (lambda s, txt: self._w_signal15(s, txt, fermee)) if fermee else (lambda s, txt: self._w_log(txt, s, True))
            for cote, score in (("achat", res["sa"]), ("vente", res["sv"])):
                if score >= 3:
                    envoi(cote, "Confluence 15 min %s %d/4" % (cote.upper(), score))
            if res["bol"]:
                envoi(res["bol"], "Bollinger 15 min : réintégration par le %s" % ("BAS" if res["bol"] == "achat" else "HAUT"))

    def _etat_veille(self, prix=None):
        actif = self.w_actif
        if not hasattr(self, "w_badge"):
            self.w_badge = tk.Label(self, text="", bg="#c62828", fg="white", font=("Segoe UI", 9, "bold"),
                                    padx=10, pady=2, cursor="hand2")
            self.w_badge.bind("<Button-1>", lambda e: self.app._actif_choisir(self, ouvrir="veille"))
        if actif:
            self.w_badge.config(text="● veille active · %s" % self.ind["nom"] + ("  %.1f" % prix if prix else ""))

            self.w_badge.place(relx=1.0, rely=1.0, x=-8, y=-4, anchor="se")
            self.w_badge.lift()
        else:
            self.w_badge.place_forget()
        if prix is None:
            self._icone(veille=actif)

    def _w_niveaux(self):
        out = []
        for x in self.w_vars["niveaux"].get().replace(",", " ").replace(";", " ").split():
            try:
                out.append(float(x))
            except ValueError:
                pass
        return sorted(out)

    def _w_log(self, txt, tag="info", alerte=False):
        self.w_log.insert("1.0", "%s  %s\n" % (dt.datetime.now().strftime("%H:%M:%S"), txt), tag)
        if alerte:
            self._derniere_alerte = "%s : %s" % (dt.datetime.now().strftime("%H:%M"), txt[:90])
        if alerte:
            if self.w_son.get():
                sonnerie_discrete()
                self._sonnerie_bandeau()
        if alerte:
            self._cadre_alerte("[%s] %s" % (self.ind["nom"], txt), {"achat": "#1f7a3a", "vente": "#b3261e"}.get(tag, "#1f4fbf"))
        try:
            with open(os.path.join(DOSSIER, "veille_log.csv"), "a", encoding="utf-8") as f:
                f.write(ligne_log(tag, txt))
        except OSError:
            pass

    def veille_basculer(self):
        self.w_actif = not self.w_actif
        self.w_btn.config(text="■ Arrêter la veille" if self.w_actif else "▶ Démarrer la veille",
                          bg=COULEURS_BOUTONS["rouge" if self.w_actif else "vert"][0],
                          activebackground=COULEURS_BOUTONS["rouge" if self.w_actif else "vert"][1])
        self._etat_veille()
        if self.w_actif:
            self._w_log("Veille démarrée. Niveaux : %s" % ", ".join("%.0f" % n for n in self._w_niveaux()))
            threading.Thread(target=self._w_boucle, daemon=True).start()
            self.after(500, self._w_lire_q)
        else:
            self._w_log("Veille arrêtée.")

    def _w_boucle(self):
        while self.w_actif:
            try:
                self.w_q.put(("prix", dt.datetime.now(), self._niveau()))
            except Exception as e:
                self.w_q.put(("err", dt.datetime.now(), str(e)))
            try:
                freq = max(float(self.w_vars["freq"].get()), 5)
            except ValueError:
                freq = 15
            time.sleep(freq)

    def _w_lire_q(self):
        try:
            while not self.w_q.empty():
                typ, t, val = self.w_q.get()
                if typ == "err":
                    self.w_etat.config(text="Lecture impossible (%s) — nouvel essai au prochain cycle." % val, foreground="#b3261e")
                elif val is None:
                    e = ETAT_NIVEAU.get(self.ind.get("aid")) or {}
                    if e.get("source") == "figé":
                        self.w_dernier = None
                        self.w_etat.config(text="⚠ Cours figé (%s), aucune cotation fraîche — rien n'est affiché ni enregistré."
                                           % e.get("detail", ""), foreground="#b3261e")
                    else:
                        self.w_etat.config(text="Pas de prix (marché fermé ou cotation suspendue).", foreground="#9a5b00")
                else:
                    self.w_traiter(t, float(val))
        except Exception as ex:
            journal_erreur("veille %s" % self.ind["nom"], ex)
            self.w_etat.config(text="⚠ Erreur de traitement (%s) — détail dans veille_log.csv ; la veille continue." % type(ex).__name__,
                               foreground="#b3261e")
        finally:
            if self.w_actif:
                self.after(500, self._w_lire_q)

    def w_traiter(self, t, prix):
        niveaux = self._w_niveaux()
        try:
            veille = float(self.w_vars["veille"].get().replace(",", "."))
            var = "  (%+.2f %% vs veille)" % ((prix / veille - 1) * 100)
        except (ValueError, ZeroDivisionError):
            var = ""
        self.w_prix.config(text="%s ≈ %.1f%s%s" % (self.ind["nom"], prix, var, mention_source(self.ind.get("aid"))))
        self._etat_veille(prix)
        self.w_etat.config(text="Dernière lecture %s" % t.strftime("%H:%M:%S"), foreground="#5d6b66")

        if not hasattr(self, "w_cote"):
            self.w_cote, self.w_silence = {}, {}
        for n in niveaux:
            cote = 1 if prix >= n + 1.5 else -1 if prix <= n - 1.5 else self.w_cote.get(n, 0)
            avant = self.w_cote.get(n)
            if avant is not None and avant != 0 and cote != 0 and cote != avant:
                if (t - self.w_silence.get(n, dt.datetime.min)).total_seconds() >= 300:
                    self._w_log("Niveau %.0f franchi à la %s (%.1f)" % (n, "HAUSSE" if cote > 0 else "BAISSE", prix), "info", True)
                    self.w_silence[n] = t
            if cote != 0:
                self.w_cote[n] = cote
        self.w_dernier, self.w_dernier_t = prix, dt.datetime.now()
        if hasattr(self, "t_lbl") and (getattr(self, "_t_maj", None) is None or (t - self._t_maj).total_seconds() >= 30):
            self._t_maj = t
            self.tdb_actualiser(prix)
        if self._hors_seance(t):
            return
        try:
            mm = float(self.w_vars["meche"].get())
        except ValueError:
            mm = 6.0
        ut = self.w_ut.get()
        ut_figures = {"5 min": (5,), "15 min": (15,), MODE_CONF5: (15,), "1 h": (60,), "5 et 15 min": (5, 15)}.get(ut, (15,))
        ut_balayage = {"5 min": 5, "15 min": 15, MODE_CONF5: 15, "1 h": 60, "5 et 15 min": 5}.get(ut, 15)
        if self.w_b3m.ajouter(t, prix):
            pass
        for bg, nom, mmin in ((self.w_b5m, "5 min", mm), (self.w_b15m, "15 min", mm * 1.5), (self.w_b60m, "1 h", mm * 2.5)):
            fermee = bg.ajouter(t, prix)
            if fermee:
                self._w_sauver_bougies()
                if bg is self.w_b5m:
                    self.liq_actualiser(prix)
                if bg.m == ut_balayage:
                    self._liq_balayages(fermee)
                if bg is self.w_b15m:
                    self.w_maj_confluence(alerter=True, fermee=fermee)
                    if False:
                        try:
                            ec = (fermee["c"] / float(self.w_vars["veille"].get().replace(",", ".")) - 1) * 100
                            terr = "HAUSSIER" if ec > 0.1 else "BAISSIER" if ec < -0.1 else "NEUTRE"
                            self.t_vars["ec10"].set("%.2f" % ec)
                            self._w_log("Écart : %+.2f %% vs clôture veille → territoire %s%s" %
                                        (ec, terr, " (fiable, ≥ 0,2 %)" if abs(ec) >= 0.2 else ""), "info", True)
                        except (ValueError, ZeroDivisionError):
                            pass

                if (bg is self.w_b5m and self.cfg["tab_ut"].get() == "5 min") or (bg is self.w_b15m and self.cfg["tab_ut"].get() == "15 min"):
                    self._w_ligne_table(fermee)
                if bg is self.w_b5m and self.w_attente:
                    self._w_confirmer(fermee)
                prec = bg.liste[-2] if len(bg.liste) >= 2 else None
                if bg.m in ut_figures:
                    for tag, txt in figures(fermee, prec, niveaux, meche_min=mmin, proximite=8.0 * self._ech()):
                        txt_ = "[%s %s] %s" % (nom, fermee["t"].strftime("%H:%M"), txt)
                        if bg is self.w_b15m:
                            self._w_signal15(tag, txt_, fermee)
                        else:
                            self._w_log(txt_, tag, tag != "info")


    FICHIER_RECAP = "recap_series.json"

    def _ui_recap(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x", pady=(6, 0))
        ttk.Label(h, text="Récap des indices suivis", font=("Segoe UI", 14, "bold")).pack(side="left")
        bouton(h, "↻ Actualiser", lambda: self._recap_lancer(force=True), "bleu").pack(side="left", padx=12)

        self.r_mb_choix = ttk.Menubutton(h, text="")
        self.r_menu_choix = tk.Menu(self.r_mb_choix, tearoff=0, postcommand=self._recap_menu_choix)
        self.r_mb_choix["menu"] = self.r_menu_choix
        self.r_mb_choix.pack(side="left", padx=(0, 4))
        if getattr(self, "AJOUT_ACTIF", False):
            bouton(h, "＋ Ajouter", self.ajouter_dialogue, "vert").pack(side="left", padx=(0, 12))
        ttk.Label(h, text="Affichage :").pack(side="left")
        cbr = ttk.Combobox(h, textvariable=self.cfg["recap_type"], values=TYPES_GRAPHIQUE, width=11, state="readonly")
        cbr.pack(side="left", padx=(4, 12))
        cbr.bind("<<ComboboxSelected>>", lambda e: self._recap_dessiner())
        self.r_barre_ut = barre_unites(h, UT_GRAPHIQUE, lambda: self.cfg["recap_ut"].get(),
                                       lambda u: (self.cfg["recap_ut"].set(u), self._recap_dessiner()))
        self.r_etat = ttk.Label(h, text="Lecture toutes les 20 s (8h-22h, jours de semaine).", foreground="#5d6b66")
        self.r_etat.pack(side="left")
        cols = (("actif", "Actif", 110, "w"), ("cours", "Cours", 90, "e"), ("heure", "Heure", 70, "center"), ("var", "Var. pts", 80, "e"),
                ("varp", "Var. %", 70, "e"), ("haut", "Haut j.", 85, "e"), ("bas", "Bas j.", 85, "e"), ("pivot", "Pivot", 80, "e"),
                ("vsp", "vs pivot", 165, "w"), ("alerte", "Dernière alerte", 330, "w"), ("src", "Source", 110, "w"))
        self.r_tab = ttk.Treeview(o, columns=[c[0] for c in cols], show="headings", height=5)
        for c_, t_, w_, a_ in cols:
            self.r_tab.heading(c_, text=t_, command=lambda c_=c_: self._recap_trier(c_))
            self.r_tab.column(c_, width=w_, anchor=a_)
        self.r_tab.tag_configure("hausse", foreground="#1f7a3a")
        self.r_tab.tag_configure("baisse", foreground="#b3261e")
        self.r_tab.pack(fill="x", pady=(8, 4))
        self.r_tab.bind("<Double-1>", self._recap_ouvrir)
        self.r_tab.bind("<ButtonRelease-3>", self._recap_menu)
        ttk.Label(o, text="Dernières bougies de chaque actif dans l'unité choisie (historique Yahoo + direct ; pointillé = clôture de la veille)",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 2))
        self.r_cv = tk.Canvas(o, height=230, bg="#ffffff", highlightthickness=1, highlightbackground="#e0e3eb")
        self.r_cv.pack(fill="both", expand=True)
        self.r_cv.bind("<Configure>", lambda e: self._recap_dessiner())
        ttk.Label(o, text="Cours : cotation officielle (CAC 40 : abcbourse ; Dow Jones, Nasdaq-100 : Yahoo), turbos SG en secours ; "
                          "haut / bas du jour et veille : historique Yahoo. Double-clic sur une ligne = Graphique de l'actif. Clic sur un titre "
                          "de colonne = tri. « Indices affichés » : cocher / décocher ce que montre le Récap (un indice masqué reste suivi ailleurs). "
                          "« ＋ Ajouter » : rechercher un actif à suivre. Clic droit sur une ligne = ouvrir / masquer. "
                          "● = veille active.", foreground="#5d6b66", wraplength=1150, justify="left").pack(anchor="w", pady=(4, 0))
        self.r_data = {}
        for nom, _, _ in self._recap_actifs():
            self._recap_entree(nom)
        try:
            with open(os.path.join(DOSSIER, self.FICHIER_RECAP), encoding="utf-8") as f:
                d = json.load(f)
            for nom, serie in d.items():
                if nom in self.r_data:
                    self.r_data[nom]["serie"] = [(dt.datetime.fromisoformat(t), v) for t, v in serie
                                                 if dt.datetime.fromisoformat(t).date() == dt.date.today()]
        except (OSError, ValueError):
            pass
        self.r_q, self.r_cours, self.rc_tri = queue.Queue(), False, ("actif", False)
        self._r_veille_t = None
        self.after(800, self._recap_boucle)

    def _recap_actifs(self):
        return [(e.ind["nom"], e.ind.get("aid"), e.ind["yahoo"]) for e in self.espaces.values()]

    def _recap_masques(self):
        return {x for x in self.cfg["recap_masques"].get().split("|") if x}

    def _recap_affiches(self):
        masques = self._recap_masques()
        return [a for a in self._recap_actifs() if a[0] not in masques]

    def _recap_masquer(self, nom, masquer=True):
        masques = self._recap_masques()
        (masques.add if masquer else masques.discard)(nom)
        self.cfg["recap_masques"].set("|".join(sorted(masques)))
        self.sauver_reglages()
        self._recap_afficher()

    def _recap_tout_afficher(self):
        self.cfg["recap_masques"].set("")
        self.sauver_reglages()
        self._recap_afficher()

    def _recap_choix_libelle(self):
        n, total = len(self._recap_affiches()), len(self._recap_actifs())
        if getattr(self, "r_mb_choix", None) is not None:
            self.r_mb_choix.config(text="☰ Indices affichés (%d/%d)" % (n, total))

    def _recap_menu_choix(self):
        m, masques = self.r_menu_choix, self._recap_masques()
        m.delete(0, "end")
        m.add_command(label="Indices affichés dans le Récap", state="disabled")
        self.r_choix_vars = {}
        for nom, _, _ in self._recap_actifs():
            v = tk.BooleanVar(value=nom not in masques)
            self.r_choix_vars[nom] = v
            m.add_checkbutton(label="   " + nom, variable=v, command=lambda nom=nom, v=v: self._recap_masquer(nom, not v.get()))
        m.add_separator()
        m.add_command(label="Tout afficher", command=self._recap_tout_afficher, state="normal" if masques else "disabled")
        if getattr(self, "AJOUT_ACTIF", False):
            m.add_command(label="＋ Ajouter un actif…", command=self.ajouter_dialogue)

    def _recap_entree(self, nom):
        return self.r_data.setdefault(nom, {"serie": [], "veille": {}, "alerte": "", "cote": {}})

    def _recap_sauver(self):
        ecrire_json_sur(os.path.join(DOSSIER, self.FICHIER_RECAP),
                        {n: [(t.isoformat(), v) for t, v in d["serie"][-3000:]] for n, d in self.r_data.items()}, "Récap")

    def _recap_lancer(self, force=False):
        if self.r_cours:
            return
        maintenant = dt.datetime.now()
        if not force and (maintenant.weekday() >= 5 or not dt.time(7, 55) <= maintenant.time() <= dt.time(22, 5)):
            self.r_etat.config(text="Hors séance (lecture 8h-22h, jours de semaine). « Actualiser » pour forcer.")
            return
        self.r_cours = True
        veille = force or self._r_veille_t is None or (maintenant - self._r_veille_t).total_seconds() > 1800
        en_direct = {e.ind["nom"]: e.w_dernier for e in self.espaces.values() if e.w_actif and e.w_dernier}

        actifs = self._recap_actifs()

        def tache():
            res = {}
            for nom, aid, code in actifs:
                try:
                    res[nom] = en_direct.get(nom) or (niveau_direct(aid) if aid else prix_cours(code))
                except Exception:
                    res[nom] = None
            vy = {}
            if veille:
                for nom, aid, code in actifs:
                    try:
                        vy[nom] = veille_yahoo(code)
                    except Exception:
                        pass
                    try:
                        vy.setdefault(nom, {})["ytd"] = perf_indice(code).get("1er janvier")
                    except Exception:
                        pass
            self.r_q.put((dt.datetime.now(), res, vy))
        threading.Thread(target=tache, daemon=True).start()

    def _recap_boucle(self):
        try:
            self._recap_tour()
        except Exception as ex:
            journal_erreur("Récap", ex)
            self.r_etat.config(text="⚠ Erreur dans le Récap (%s) — détail dans veille_log.csv ; la lecture continue." % type(ex).__name__)
        finally:
            self.after(1000, self._recap_boucle)

    def _recap_tour(self):
        while not self.r_q.empty():
            t, res, vy = self.r_q.get()
            self.r_cours = False
            if vy:
                self._r_veille_t = t
            for nom, v in vy.items():
                if nom in self.r_data:
                    ancien = self.r_data[nom]["veille"]
                    self.r_data[nom]["veille"] = dict(ancien, **{k: x for k, x in v.items() if x is not None})
            for nom, prix in res.items():
                if prix and nom in self.r_data:
                    serie = self.r_data[nom]["serie"]
                    if serie and serie[-1][0].date() != t.date():
                        serie.clear()
                    serie.append((t, float(prix)))
                    self._recap_alertes(nom, float(prix), t)
            ok = sum(1 for v in res.values() if v)
            self.r_etat.config(text="Dernière lecture %s — %d/%d actifs lus%s." % (
                t.strftime("%H:%M:%S"), ok, len(res), "" if ok else " (marché fermé ou source injoignable)"))
            self._recap_afficher()
        if getattr(self, "_r_der", None) is None or (dt.datetime.now() - self._r_der).total_seconds() >= 20:
            self._r_der = dt.datetime.now()
            self._recap_lancer()

    def _recap_veille(self, nom):
        e = self._espace_nom(nom)
        if e is not None:
            try:
                return {k: float(e.w_vars[c].get().replace(",", ".")) for k, c in (("h", "hveille"), ("l", "bveille"), ("c", "veille"))}
            except (ValueError, KeyError):
                pass
        return self._recap_entree(nom)["veille"]

    def _recap_alertes(self, nom, prix, t):
        v = self._recap_veille(nom)
        if not all(k in v for k in ("h", "l", "c")):
            return
        pv = pivots_classiques(v["h"], v["l"], v["c"])
        niv = {"pivot": pv["P"], "R1": pv["R1"], "S1": pv["S1"], "haut veille": v["h"], "bas veille": v["l"], "clôture veille": v["c"]}
        cote = self.r_data[nom]["cote"]
        for lab, n in niv.items():
            c = 1 if prix > n else -1
            if lab in cote and cote[lab] != c:
                self.r_data[nom]["alerte"] = "%s : %s %.0f franchi à la %s" % (t.strftime("%H:%M"), lab, n, "hausse" if c > 0 else "baisse")
            cote[lab] = c

    def _recap_lignes(self):
        out = []
        for nom, aid, _ in self._recap_actifs():
            d = self._recap_entree(nom)
            v = self._recap_veille(nom)
            if not d["serie"]:
                out.append({"nom": nom, "vide": True, "src": source_lib(aid)})
                continue
            t, prix = d["serie"][-1]
            vals = [x for _, x in d["serie"]]
            haut = max(vals + ([v["hj"]] if v.get("hj") else []))
            bas = min(vals + ([v["bj"]] if v.get("bj") else []))
            cl = v.get("c")
            pv = pivots_classiques(v["h"], v["l"], v["c"])["P"] if all(k in v for k in ("h", "l", "c")) else None
            alerte = d["alerte"]
            e = self._espace_nom(nom)
            if e is not None and e.__dict__.get("_derniere_alerte"):
                alerte = e.__dict__["_derniere_alerte"]
            out.append({"nom": nom, "prix": prix, "t": t, "var": prix - cl if cl else None, "varp": (prix / cl - 1) * 100 if cl else None,
                        "haut": haut, "bas": bas, "pivot": pv, "alerte": alerte, "src": source_lib(aid)})
        return out

    def _recap_afficher(self):
        affiches = {a[0] for a in self._recap_affiches()}
        lignes = [l for l in self._recap_lignes() if l["nom"] in affiches]
        self.r_tab.config(height=max(1, min(len(lignes), 12)))
        self._recap_choix_libelle()
        col, inv = self.rc_tri
        if col != "actif":
            cle = {"cours": "prix", "var": "var", "varp": "varp", "haut": "haut", "bas": "bas", "pivot": "pivot"}.get(col, "varp")
            lignes.sort(key=lambda l: (l.get(cle) is None, l.get(cle) or 0), reverse=inv)
        self.r_tab.delete(*self.r_tab.get_children())
        f = lambda x, fmt="%.1f": (fmt % x) if x is not None else "—"
        for l in lignes:
            if l.get("vide"):
                self.r_tab.insert("", "end", iid=l["nom"], values=(l["nom"], "—", "", "", "", "", "", "", "", "en attente de la 1re lecture",
                                                                   l["src"]))
                continue
            vsp = ("au-dessus (%+.0f pts)" if l["prix"] >= l["pivot"] else "en dessous (%+.0f pts)") % (l["prix"] - l["pivot"]) if l["pivot"] else "—"
            tag = () if l["var"] is None else ("hausse",) if l["var"] >= 0 else ("baisse",)
            dp_ = 1 if l["prix"] >= 100 else decimales_prix(l["prix"])
            fp_, fv_ = "%%.%df" % dp_, "%%+.%df" % dp_
            self.r_tab.insert("", "end", iid=l["nom"], tags=tag, values=(
                l["nom"], f(l["prix"], fp_), l["t"].strftime("%H:%M:%S"), f(l["var"], fv_), f(l["varp"], "%+.2f %%"), f(l["haut"], fp_), f(l["bas"], fp_),
                f(l["pivot"], "%.0f"), vsp, l["alerte"] or "—", l["src"]))
        self._recap_dessiner()

    def _recap_trier(self, col):
        c, inv = self.rc_tri
        self.rc_tri = (col, not inv if c == col else True)
        self._recap_afficher()

    def _recap_ouvrir(self, _e=None):
        sel = self.r_tab.selection()
        if not sel:
            return
        e = self._espace_nom(sel[0])
        if e is not None:
            self._g_choisir(e.ind["nom"])
            self.nb.select(self.onglet_graph)

    def _recap_menu(self, e):
        iid = self.r_tab.identify_row(e.y)
        if not iid:
            return
        self.r_tab.selection_set(iid)
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="Ouvrir %s" % iid, command=self._recap_ouvrir)
        m.add_command(label="Masquer %s du Récap" % iid, command=lambda: self._recap_masquer(iid))
        esp = self._espace_nom(iid)
        if esp is not None and esp.ind.get("perso"):
            m.add_command(label="Retirer %s du logiciel…" % iid, command=lambda: self.retirer_actif(esp))
        masques = [n for n, _, _ in self._recap_actifs() if n in self._recap_masques()]
        if masques:
            mr = tk.Menu(m, tearoff=0)
            for n in masques:
                mr.add_command(label=n, command=lambda n=n: self._recap_masquer(n, False))
            m.add_cascade(label="Réafficher", menu=mr)
        m.add_separator()
        m.add_command(label="+ Ajouter un actif…", command=self.ajouter_dialogue)
        m.tk_popup(e.x_root, e.y_root)

    RECAP_C = {"fond": "#eef1f6", "carte": "#ffffff", "bord": "#d6dbe4", "texte": "#131722", "doux": "#6a6d78", "grille": "#eef0f4",
               "hausse": "#089981", "baisse": "#f23645", "neutre": "#787b86", "jauge": "#e3e7ee"}

    @staticmethod
    def _prix_fr(v, dec=1):
        if v and abs(v) < 1:
            dec = max(dec, decimales_prix(v))
        return ("{:,.%df}" % dec).format(v).replace(",", " ").replace(".", ",")

    @staticmethod
    def _arrondi(cv, x0, y0, x1, y1, r, **kw):
        p = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return cv.create_polygon(p, smooth=True, **kw)

    def _recap_dessiner(self):
        cv = getattr(self, "r_cv", None)
        if cv is None:
            return
        cv.delete("all")
        C = self.RECAP_C
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 300)
        actifs = self._recap_affiches()
        lw = W / max(len(actifs), 1)
        if not actifs:
            cv.config(bg=C["fond"])
            cv.create_text(W / 2, H / 2, fill=C["doux"], font=("Segoe UI", 11),
                           text="Aucun indice affiché — « ☰ Indices affichés » pour en cocher, « ＋ Ajouter » pour en suivre un nouveau.")
            return
        ut = self.cfg["recap_ut"].get() if self.cfg["recap_ut"].get() in UT_GRAPHIQUE else "5m"
        typ = self.cfg["recap_type"].get()
        if getattr(self, "r_barre_ut", None):
            self.r_barre_ut.rafraichir()
        cv.config(bg=C["fond"])
        lignes = {l_["nom"]: l_ for l_ in self._recap_lignes()}
        for i, (nom, aid, _) in enumerate(actifs):
            g0, g1, haut_c, bas_c = i * lw + 6, (i + 1) * lw - 6, 6, H - 6
            x0, x1 = g0 + 14, g1 - 14
            e = self._espace_nom(nom)
            coul_ind = (e.ind.get("couleur") if e is not None else None) or C["neutre"]
            self._arrondi(cv, g0, haut_c, g1, bas_c, 12, fill=C["carte"], outline=C["bord"])
            cv.create_rectangle(g0 + 12, haut_c, g1 - 12, haut_c + 4, fill=coul_ind, outline="")
            l_ = lignes.get(nom, {})
            if e is not None and ut in ("D", "W", "M") and not getattr(e, "_t_jours", None):
                e._tdb_charger_jours()
            bars = (e._tdb_bougies(ut) if e is not None else [])[-50:]
            serie = self._recap_entree(nom)["serie"]
            if serie and bars and serie[-1][0] > bars[-1]["t"]:
                dern = serie[-1][1]
            elif bars:
                dern = bars[-1]["c"]
            else:
                dern = serie[-1][1] if serie else None
            cl = self._recap_veille(nom).get("c")

            cv.create_oval(x0, haut_c + 13, x0 + 10, haut_c + 23, fill=coul_ind, outline="")
            cv.create_text(x0 + 16, haut_c + 18, anchor="w", text=nom, font=("Segoe UI", 12, "bold"), fill=C["texte"])
            et = ETAT_NIVEAU.get(aid) if aid else None
            src = et["source"] if et and et.get("source") not in (None, "figé") else (l_.get("src") or "")
            heure = (et or {}).get("t") or l_.get("t")
            cv.create_text(x1, haut_c + 18, anchor="e", font=("Segoe UI", 8), fill=C["doux"],
                           text="%s · %s · %s" % (ut, src, heure.strftime("%H:%M:%S")) if heure else "%s · %s" % (ut, src))
            if dern is None:
                cv.create_text((x0 + x1) / 2, H / 2, text="en attente du premier cours", fill=C["doux"], font=("Segoe UI", 10))
                continue

            hausse = cl is None or dern >= cl
            coul = C["hausse"] if hausse else C["baisse"]
            cv.create_text(x0, haut_c + 52, anchor="w", text=self._prix_fr(dern), font=("Segoe UI", 22, "bold"), fill=C["texte"])
            if cl:
                txt = ("%s pts   %s %%" % (("%+.1f" % (dern - cl)).replace(".", ","), ("%+.2f" % ((dern / cl - 1) * 100)).replace(".", ","))
                       ).replace("-", "−")
                it = cv.create_text(x1 - 10, haut_c + 52, anchor="e", text=txt, font=("Segoe UI", 11, "bold"), fill="#ffffff")
                bx = cv.bbox(it)
                fond = self._arrondi(cv, bx[0] - 10, bx[1] - 5, bx[2] + 10, bx[3] + 5, 8, fill=coul, outline="")
                cv.tag_lower(fond, it)

            auj = [b for b in (e._tdb_bougies("5m") if e is not None else []) if b["t"].date() == dt.date.today()]
            ouv = auj[0]["o"] if auj else None
            hj = max([b["h"] for b in auj] + [dern]) if auj else l_.get("haut")
            bj = min([b["l"] for b in auj] + [dern]) if auj else l_.get("bas")
            reperes = [("Ouverture", ouv), ("Plus haut", hj), ("Plus bas", bj), ("Veille", cl), ("Pivot", l_.get("pivot"))]
            reperes = [(lib, v) for lib, v in reperes if v]
            if reperes:
                larg = (x1 - x0) / len(reperes)
                for k, (lib, v) in enumerate(reperes):
                    xk = x0 + larg * k
                    cv.create_text(xk, haut_c + 84, anchor="w", text=lib, font=("Segoe UI", 8), fill=C["doux"])
                    cv.create_text(xk, haut_c + 100, anchor="w", text=self._prix_fr(v), font=("Segoe UI", 10, "bold"), fill=C["texte"])

            hj = max([b["h"] for b in auj] + [dern]) if auj else l_.get("haut")
            bj = min([b["l"] for b in auj] + [dern]) if auj else l_.get("bas")
            yj = haut_c + 124
            if hj and bj and hj > bj:
                cv.create_line(x0, yj, x1, yj, fill=C["jauge"], width=6, capstyle="round")
                xp = x0 + (min(max(dern, bj), hj) - bj) / (hj - bj) * (x1 - x0)
                cv.create_line(x0, yj, xp, yj, fill=coul, width=6, capstyle="round")
                cv.create_oval(xp - 6, yj - 6, xp + 6, yj + 6, fill="#ffffff", outline=coul, width=2)
                cv.create_text(x0, yj + 14, anchor="w", text="séance : du plus bas", font=("Segoe UI", 7), fill=C["doux"])
                cv.create_text(x1, yj + 14, anchor="e", text="au plus haut", font=("Segoe UI", 7), fill=C["doux"])
            ytd = self.r_data.get(nom, {}).get("veille", {}).get("ytd")
            if ytd is not None:
                cv.create_text((x0 + x1) / 2, yj + 14, anchor="center", font=("Segoe UI", 8, "bold"),
                               fill=C["hausse"] if ytd >= 0 else C["baisse"],
                               text=("depuis le 1er janvier %+.2f %%" % ytd).replace(".", ",").replace("-", "−"))

            cx0, cx1, cy0, cy1 = x0, x1 - 52, haut_c + 154, bas_c - 26
            cv.create_line(g0 + 1, cy0 - 10, g1 - 1, cy0 - 10, fill=C["bord"])
            if not bars or cy1 - cy0 < 60:
                cv.create_text((x0 + x1) / 2, (cy0 + cy1) / 2, text="en attente de bougies", fill=C["doux"], font=("Segoe UI", 9))
                continue
            vals = [x["h"] for x in bars] + [x["l"] for x in bars]
            lo, hi = min(vals), max(vals)
            m = max((hi - lo) * 0.08, 1e-6)
            lo, hi = lo - m, hi + m
            Y = lambda v: cy0 + (hi - v) / (hi - lo) * (cy1 - cy0)
            pas_axe = (hi - lo) / 4
            for k in range(5):
                v = lo + pas_axe * k
                cv.create_line(cx0, Y(v), cx1, Y(v), fill=C["grille"])
                cv.create_text(cx1 + 6, Y(v), anchor="w", text=self._prix_fr(v, 0), font=("Segoe UI", 8), fill=C["doux"])
            if cl and ut not in ("D", "W", "M"):
                if lo <= cl <= hi:
                    cv.create_line(cx0, Y(cl), cx1, Y(cl), fill=C["neutre"], dash=(4, 3))
                    cv.create_text(cx0 + 4, Y(cl) - 2, anchor="sw", text="veille %s" % self._prix_fr(cl), font=("Segoe UI", 7), fill=C["neutre"])
                else:
                    yb = cy1 - 2 if cl < lo else cy0 + 2
                    cv.create_text(cx0 + 4, yb, anchor="sw" if cl < lo else "nw", font=("Segoe UI", 7), fill=C["neutre"],
                                   text="veille %s %s" % (self._prix_fr(cl), "↓" if cl < lo else "↑"))
            pas_ = (cx1 - cx0) / max(len(bars), 1)
            self._dessiner_serie(cv, bars, lambda k: cx0 + pas_ * (k + 0.5), Y, pas_, cy1, typ)
            yd = Y(min(max(dern, lo), hi))
            cv.create_line(cx0, yd, cx1, yd, fill=coul, dash=(1, 3))
            it = cv.create_text(cx1 + 6, yd, anchor="w", text=self._prix_fr(dern, 0), font=("Segoe UI", 8, "bold"), fill="#ffffff")
            bx = cv.bbox(it)
            fond = cv.create_rectangle(bx[0] - 3, bx[1] - 1, bx[2] + 3, bx[3] + 1, fill=coul, outline="")
            cv.tag_lower(fond, it)
            fmt_t = "%m/%Y" if ut == "M" else "%d/%m/%y" if ut in ("D", "W") else "%d/%m" if ut == "4h" else "%H:%M"
            for k in (0, len(bars) // 2, len(bars) - 1):
                cv.create_text(cx0 + pas_ * (k + 0.5), cy1 + 12, text=bars[k]["t"].strftime(fmt_t), font=("Segoe UI", 8), fill=C["doux"])


    def _ui_journal(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        ttk.Label(h, text="Journal de trading", font=("Segoe UI", 14, "bold")).pack(side="left")
        bouton(h, "Importer un export (Excel / CSV)", self.journal_importer, "bleu").pack(side="left", padx=10)
        bouton(h, "Exporter en CSV", self.journal_exporter, "gris").pack(side="left")
        ttk.Label(h, text="  Période :").pack(side="left")
        self.j_per = tk.StringVar(value="Tout")
        cb = ttk.Combobox(h, textvariable=self.j_per, values=["Tout", "Aujourd'hui", "7 jours", "30 jours", "Cette année"], width=12, state="readonly")
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.journal_afficher())
        ttk.Label(h, text="  Perte max par trade (€) :").pack(side="left")
        self.j_pmax = tk.StringVar(value="100")
        ep = ttk.Entry(h, textvariable=self.j_pmax, width=6)
        ep.pack(side="left")
        ep.bind("<Return>", lambda e: self.journal_afficher())
        self.j_etat = ttk.Label(o, text="", foreground="#5d6b66")
        self.j_etat.pack(anchor="w", pady=(4, 0))
        self.j_cartes = ttk.Frame(o)
        self.j_cartes.pack(fill="x", pady=6)
        corps = tk.PanedWindow(o, orient="vertical", sashwidth=6, sashrelief="raised", bg="#c9d3cf")
        corps.pack(fill="both", expand=True)
        haut = ttk.Frame(corps)
        cols = (("date", "Date", 80), ("h", "Ouv.", 50), ("hf", "Ferm.", 85), ("ind", "Indice", 90), ("sens", "Sens", 50),
                ("ach", "Achats", 55), ("eng", "Engagé €", 80), ("pnl", "Résultat €", 85), ("pct", "%", 60), ("dur", "Durée", 65),
                ("on", "Nuit", 40), ("reg", "Règles", 260), ("com", "Commentaire", 200))
        self.j_tab = ttk.Treeview(haut, columns=[c[0] for c in cols], show="headings")
        for c_, t_, w_ in cols:
            self.j_tab.heading(c_, text=t_)
            self.j_tab.column(c_, width=w_, anchor="w" if c_ in ("ind", "reg", "com") else "e")
        sb = ttk.Scrollbar(haut, orient="vertical", command=self.j_tab.yview)
        self.j_tab.configure(yscrollcommand=sb.set)
        self.j_tab.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.j_tab.tag_configure("g", foreground="#089981")
        self.j_tab.tag_configure("p", foreground="#f23645")
        self.j_tab.tag_configure("hors", background="#fff4e5")
        self.j_tab.bind("<Double-1>", self.journal_commenter)
        self.j_cv = tk.Canvas(corps, bg="#ffffff", highlightthickness=0, height=170)
        self.j_cv.bind("<Configure>", lambda e: self._journal_courbe())
        corps.add(haut, stretch="always", minsize=150)
        corps.add(self.j_cv, stretch="never", minsize=80)
        ttk.Label(o, text="Exports « Transactions » du courtier (.xlsx ou .csv) : les imports successifs se cumulent sans doublon (n° d'ordre). "
                          "Un trade = de la position nulle au retour à zéro sur un même produit. Double-clic = commentaire. "
                          "Fond orangé = règle enfreinte. Données gardées sur ce PC uniquement (pas dans Git).",
                  foreground="#5d6b66", wraplength=1200, justify="left").pack(anchor="w", pady=(4, 0))
        self.j_tx, self.j_notes = [], {}
        for nom, attr, defaut in ((FICHIER_JOURNAL, "j_tx", []), (FICHIER_NOTES, "j_notes", {})):
            val, msg = lire_json_protege(os.path.join(DOSSIER, nom), defaut, "Journal de trading")
            setattr(self, attr, val if isinstance(val, type(defaut)) else defaut)
            if msg:
                self.__dict__["_msg_donnees"] = msg
        self.journal_afficher()

    def _journal_sauver(self):
        for nom, val in ((FICHIER_JOURNAL, self.j_tx), (FICHIER_NOTES, self.j_notes)):
            ecrire_json_sur(os.path.join(DOSSIER, nom), val, "journal de trading", copie=True, ensure_ascii=False)

    def journal_importer(self):
        chs = filedialog.askopenfilenames(title="Export Transactions du courtier", filetypes=[("Excel ou CSV", "*.xlsx *.csv"), ("Tous", "*.*")])
        if not chs:
            return
        connus, ajout, err = {x["id"] for x in self.j_tx}, 0, []
        for ch in chs:
            try:
                for x in lire_transactions(ch):
                    if x["id"] not in connus:
                        self.j_tx.append(x)
                        connus.add(x["id"])
                        ajout += 1
            except Exception as e:
                err.append("%s : %s" % (os.path.basename(ch), str(e)[:60]))
        try:
            for ch in chs:
                if ch.lower().endswith(".xlsx"):
                    importer_transactions(ch, self.ref)
            sauver_ref(self.ref)
        except Exception:
            pass
        self._journal_sauver()
        self.journal_afficher()
        messagebox.showinfo("Journal", "%d nouvelle(s) transaction(s) importée(s)%s." % (ajout, ("\n" + "\n".join(err)) if err else ""))

    def _journal_trades(self):
        try:
            pmax = float(self.j_pmax.get().replace(",", "."))
        except ValueError:
            pmax = 100.0
        trades, ouvertes, tech = trades_depuis(self.j_tx)
        controle_regles(trades, pmax)
        per, auj = self.j_per.get(), dt.date.today()
        lim = {"Aujourd'hui": auj, "7 jours": auj - dt.timedelta(days=7), "30 jours": auj - dt.timedelta(days=30),
               "Cette année": dt.date(auj.year, 1, 1)}.get(per)
        if lim:
            trades = [t for t in trades if t["ouv"].date() >= lim]
        return trades, ouvertes, tech

    def journal_afficher(self):
        trades, ouvertes, tech = self._journal_trades()
        self.j_tab.delete(*self.j_tab.get_children())
        for i, t in enumerate(reversed(trades)):
            cle = "%s|%s" % (t["ouv"].isoformat(), t["isin"])
            tags = ("g" if t["pnl"] > 0 else "p",) + (("hors",) if t["regles"] else ())
            self.j_tab.insert("", "end", iid=cle, tags=tags, values=(
                t["ouv"].strftime("%d/%m/%y"), t["ouv"].strftime("%H:%M"),
                t["fer"].strftime("%H:%M") if not t["overnight"] else t["fer"].strftime("%d/%m %H:%M"),
                t["indice"], t["sens"], t["nb_achats"], "%.0f" % t["engage"], "%+.2f" % t["pnl"], "%+.1f" % t["pct"],
                "%dh%02d" % divmod(t["duree"], 60), "oui" if t["overnight"] else "", " · ".join(t["regles"]) or "OK",
                self.j_notes.get(cle, "")))
        for w in self.j_cartes.winfo_children():
            w.destroy()
        st = stats_trades(trades)
        cartes = [("Trades", "%d" % st.get("n", 0), "#131722"),
                  ("Résultat net", "%+.2f €" % st.get("net", 0), "#089981" if st.get("net", 0) >= 0 else "#f23645"),
                  ("Taux de réussite", "%.0f %%" % st.get("taux", 0), "#131722"),
                  ("Gain moyen / perte moy.", "%+.0f / %+.0f €" % (st.get("gain_moy", 0), st.get("perte_moy", 0)), "#131722"),
                  ("Espérance / trade", "%+.2f €" % st.get("esperance", 0), "#089981" if st.get("esperance", 0) >= 0 else "#f23645"),
                  ("Discipline", "%.0f %%" % st.get("discipline", 0), "#089981" if st.get("discipline", 0) >= 90 else "#f23645"),
                  ("Pire trade / creux max", "%+.0f / %+.0f €" % (st.get("pire", 0), st.get("dd", 0)), "#f23645"),
                  ("Frais", "%.2f €" % st.get("frais", 0), "#6a6d78")]
        for i, (titre, val, coul) in enumerate(cartes):
            f = tk.Frame(self.j_cartes, bg="#f5f6f8", padx=10, pady=6, highlightthickness=1, highlightbackground="#d1d4dc")
            f.grid(row=0, column=i, sticky="nsew", padx=3)
            self.j_cartes.columnconfigure(i, weight=1)
            tk.Label(f, text=titre, bg="#f5f6f8", fg="#6a6d78", font=("Segoe UI", 8)).pack(anchor="w")
            tk.Label(f, text=val, bg="#f5f6f8", fg=coul, font=("Segoe UI", 13, "bold")).pack(anchor="w")
        msg = "%d transaction(s) en mémoire · %d trade(s) affiché(s)" % (len(self.j_tx), len(trades))
        if ouvertes:
            msg += " · %d position(s) encore ouverte(s) : %s" % (len(ouvertes), ", ".join("%s %s (%+.0f)" % (o["indice"], o["sens"], o["q"]) for o in ouvertes))
        if tech:
            msg += " · lignes d'un seul titre écartées : %+.2f €" % tech
        self.j_etat.config(text=msg if self.j_tx else "Aucun trade : clique sur « Importer un export » (fichier Transactions de ton courtier).")
        self._j_affiches = trades
        self._journal_courbe()

    def _journal_courbe(self):
        cv = self.j_cv
        cv.delete("all")
        trades = getattr(self, "_j_affiches", [])
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 80)
        if not trades:
            cv.create_text(W / 2, H / 2, text="Courbe des gains : importe tes transactions", fill="#9598a1", font=("Segoe UI", 10))
            return
        cum, pts = 0.0, [0.0]
        for t in trades:
            cum += t["pnl"]
            pts.append(cum)
        lo, hi = min(pts + [0]), max(pts + [0])
        m = max((hi - lo) * 0.1, 1)
        lo, hi = lo - m, hi + m
        Y = lambda v: 18 + (hi - v) / (hi - lo) * (H - 30)
        X = lambda i: 50 + i / max(len(pts) - 1, 1) * (W - 70)
        cv.create_line(50, Y(0), W - 20, Y(0), fill="#9598a1", dash=(3, 3))
        cv.create_text(46, Y(0), text="0 €", anchor="e", fill="#6a6d78", font=("Segoe UI", 8))
        for i in range(1, len(pts)):
            cv.create_line(X(i - 1), Y(pts[i - 1]), X(i), Y(pts[i]), fill="#089981" if pts[i] >= 0 else "#f23645", width=2)
        for i, t in enumerate(trades, 1):
            if t["regles"]:
                cv.create_oval(X(i) - 3, Y(pts[i]) - 3, X(i) + 3, Y(pts[i]) + 3, outline="#ff9800", width=2)
        cv.create_text(54, 4, text="Gains cumulés : %+.2f € sur %d trades (cercle orange = règle enfreinte)" % (cum, len(trades)),
                       anchor="nw", fill="#131722", font=("Segoe UI", 9, "bold"))

    def journal_commenter(self, _e=None):
        sel = self.j_tab.selection()
        if not sel:
            return
        from tkinter import simpledialog
        v = simpledialog.askstring("Commentaire", "Setup, signaux, émotion, leçon…", initialvalue=self.j_notes.get(sel[0], ""), parent=self)
        if v is not None:
            self.j_notes[sel[0]] = v.strip()
            self._journal_sauver()
            self.journal_afficher()

    def journal_exporter(self):
        trades = getattr(self, "_j_affiches", [])
        if not trades:
            return
        ch = filedialog.asksaveasfilename(title="Exporter le journal", defaultextension=".csv", initialfile="journal_trading.csv",
                                          filetypes=[("CSV (Excel)", "*.csv")])
        if not ch:
            return
        import csv
        with open(ch, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["date", "heure", "fermeture", "indice", "sens", "achats", "engage_eur", "resultat_eur", "resultat_pct",
                        "duree_min", "overnight", "regle_respectee", "commentaire"])
            for t in trades:
                cle = "%s|%s" % (t["ouv"].isoformat(), t["isin"])
                w.writerow([t["ouv"].strftime("%Y-%m-%d"), t["ouv"].strftime("%H:%M"), t["fer"].strftime("%Y-%m-%d %H:%M"), t["indice"],
                            t["sens"], t["nb_achats"], ("%.2f" % t["engage"]).replace(".", ","), ("%.2f" % t["pnl"]).replace(".", ","),
                            ("%.2f" % t["pct"]).replace(".", ","), t["duree"], "OUI" if t["overnight"] else "NON",
                            "OUI" if not t["regles"] else "NON — " + ", ".join(t["regles"]), sans_formule(self.j_notes.get(cle, ""))])
        messagebox.showinfo("Journal", "Journal exporté :\n" + ch)




    def _ui_graph(self, o):

        barre = ttk.Frame(o)
        barre.pack(fill="x")
        pastille(barre, "", lambda: self.g_cb.focus_set(), "Chercher un actif : tape « cac », « dax »… puis Entrée", self,
                 icone="loupe").pack(side="left", padx=(0, 2))
        self.g_cb = ttk.Combobox(barre, textvariable=self.cfg["g_actif"], width=16,
                                 postcommand=lambda: self.g_cb.config(values=[e.ind["nom"] for e in self.espaces.values()]))
        self.g_cb.pack(side="left", padx=(0, 4))
        self.g_cb.bind("<<ComboboxSelected>>", lambda e: self._g_choisir(self.cfg["g_actif"].get()))
        self.g_cb.bind("<Return>", lambda e: self._g_symbole_saisi())
        self.g_barre_ut = barre_unites(barre, UT_GRAPHIQUE, lambda: self.cfg["g_ut"].get(),
                                       lambda u: (self.cfg["g_ut"].set(u), setattr(self, "g_nb", None), self._g_dessiner()), court=True)

        self.g_mb_per = pastille(barre, "", lambda: self._poster_menu(self.g_mb_per, m_per), "Période affichée", self,
                                 fleche=True)
        m_per = tk.Menu(self.g_mb_per, tearoff=0)
        m_per.add_command(label="Période affichée", state="disabled")
        for p_ in PERIODES:
            m_per.add_radiobutton(label="   " + LIB_UT.get(p_, p_), value=p_, variable=self.cfg["g_per"],
                                  command=lambda p_=p_: self._g_choisir_periode(p_))
        self.g_mb_per.pack(side="left", padx=(0, 8))
        maj_per = lambda: self.g_mb_per.texte("%s" % LIB_UT.get(self.cfg["g_per"].get(), "Période"))
        self.g_barre_per = types.SimpleNamespace(rafraichir=maj_per)
        maj_per()
        cbt = ttk.Combobox(barre, textvariable=self.cfg["g_type"], values=TYPES_GRAPHIQUE, width=11, state="readonly")
        cbt.pack(side="left", padx=4)
        cbt.bind("<<ComboboxSelected>>", lambda e: self._g_dessiner())
        self.g_mb = pastille(barre, "ƒx  Indicateurs", lambda: self._poster_menu(self.g_mb, self.g_menu),
                             "Choisir les indicateurs", self, fleche=True)
        self.g_mb.pack(side="left", padx=(8, 4))
        self.g_menu = tk.Menu(self.g_mb, tearoff=0)
        self._g_menu_indic()
        self._g_barre_favoris(barre)

        bande = bande_plate(barre)
        bande.pack(side="left", padx=(8, 4))
        sym = ("Segoe UI Symbol", 11)

        bande.ajouter(pastille(bande, "Alerte", self._g_alerte_dialogue, "Créer une alerte de prix\n(clic droit dans le graphique = alerte au prix pointé)",
                               self, icone="cloche"))
        self.g_btn_replay = bande.ajouter(pastille(bande, "Replay", self._rp_bouton,
                                                   "Revoir le marché bougie par bougie depuis une bougie choisie", self,
                                                   allume=lambda: getattr(self, "_g_replay", None) is not None, icone="replay"))
        bande.separer()
        bande.ajouter(pastille(bande, "", self._g_annuler, "Annuler le dernier changement de dessin (Ctrl+Z)", self, icone="annuler"))
        bande.ajouter(pastille(bande, "", self._g_retablir, "Rétablir (Ctrl+Y)", self, icone="retablir"))
        bande.separer()
        self.g_btn_vue = bande.ajouter(pastille(bande, "Vue", self._g_menu_vue_ouvrir,
                                                "Vue d'origine (Alt+R), zoom, défilement, échelle des prix", self, icone="vue", fleche=True))
        bande.ajouter(pastille(bande, "", self._g_actualiser, "Actualiser maintenant (cours en direct + historique)", self, icone="actualiser"))
        self._g_menu_vue_creer()

        self.g_mb_auto = pastille(barre, "", lambda: self._poster_menu(self.g_mb_auto, m_auto),
                                  "Actualisation automatique du graphique", self, fleche=True)
        self.g_mb_auto.pack(side="left", padx=2)
        m_auto = tk.Menu(self.g_mb_auto, tearoff=0)
        m_auto.add_command(label="Actualisation automatique", state="disabled")
        for c_ in G_AUTO_CHOIX:
            m_auto.add_radiobutton(label="   " + c_, value=c_, variable=self.cfg["g_auto"], command=self._g_auto_libelle)
        self._g_menu_plus(barre)
        self.g_auto_lbl = ttk.Label(barre, text="", foreground="#6a6d78")
        self.g_auto_lbl.pack(side="left", padx=(4, 0))
        self._g_auto_libelle()
        self._g_auto_dernier, self._g_auto_yahoo = time.time(), time.time()
        self.after(5000, self._g_auto_actu)
        self.after(5000, self._g_alertes_verifier)

        try:
            with open(os.path.join(DOSSIER, "dessins.json"), encoding="utf-8") as f:
                self.g_dessins = json.load(f)
        except (OSError, ValueError):
            self.g_dessins = {}
        self._g_hist_dernier, self._g_hist_annul, self._g_hist_retab = json.dumps(self.g_dessins, ensure_ascii=False), [], []
        self._g_en_cours, self._g_dd, self._g_sel = None, None, None
        zone = ttk.Frame(o)
        zone.pack(fill="both", expand=True, pady=(6, 0))
        self.g_zone = zone
        self._g_replay = None
        self._rp_barre_creer(o)

        cote = tk.Frame(zone, bg=couleurs_colonne()["fond"])
        cote.pack(side="left", fill="y", padx=(0, 4))
        self.g_outil = tk.StringVar(value="↖")

        self.g_barre_outil = barre_groupes(cote, self.GROUPES_OUTILS, lambda: self.g_outil.get(), self._g_choisir_outil,
                                           self.ICONES_OUTILS, self.NOMS_OUTILS, self.BULLES_OUTILS, self._g_bulle, taille=14)
        self._g_barre_style(cote, vertical=True)

        self.g_btn_oeil = bouton_plat(cote, "", lambda: self._g_oeil(not self.cfg["g_dessins_vis"].get()),
                                      "Masquer / afficher tous les dessins", self,
                                      allume=lambda: not self.cfg["g_dessins_vis"].get(), police=("Segoe UI Symbol", 12),
                                      icone=lambda: "oeil" if self.cfg["g_dessins_vis"].get() else "oeil_barre")
        self.g_btn_oeil.pack(side="top", fill="x", padx=4, pady=(10, 2))
        self._g_oeil(self.cfg["g_dessins_vis"].get(), redessiner=False)
        b_eff = bouton_plat(cote, "🗑", self._g_effacer_tout, "Effacer tous les dessins de cet actif", self, police=("Segoe UI Symbol", 12),
                            icone="corbeille")
        b_eff.pack(side="top", fill="x", padx=4, pady=2)
        corps = tk.PanedWindow(zone, orient="horizontal", sashwidth=6, sashrelief="raised", bg="#c9d3cf")
        corps.pack(side="left", fill="both", expand=True)
        gauche = tk.PanedWindow(corps, orient="vertical", sashwidth=6, sashrelief="raised", bg="#c9d3cf")
        self.g_cv = tk.Canvas(gauche, bg="#ffffff", highlightthickness=0, cursor="crosshair")
        self.g_bas = tk.Canvas(gauche, bg="#ffffff", highlightthickness=0, height=150)
        gauche.add(self.g_cv, stretch="always", minsize=200)
        gauche.add(self.g_bas, stretch="never", minsize=60)
        self.g_gauche = gauche
        if self.cfg["g_epure"].get():
            gauche.forget(self.g_bas)
        droite = ttk.Frame(corps)
        corps.add(gauche, stretch="always", minsize=400)
        corps.add(droite, stretch="never", minsize=260, width=340)
        actions = ttk.Frame(droite)
        actions.pack(fill="x", pady=(0, 4))
        bouton(actions, "＋ Ajouter un actif", self.ajouter_dialogue, "bleu").pack(side="left", padx=(0, 4))
        bouton(actions, "✕ Retirer", lambda: self._espace_nom(self.cfg["g_actif"].get()) and self.retirer_actif(
            self._espace_nom(self.cfg["g_actif"].get())), "gris").pack(side="left")

        self.g_drap_barre = ttk.Frame(droite)
        self.g_drap_barre.pack(fill="x", pady=(0, 2))
        self._g_drap_barre_maj()
        st = ttk.Style(self)
        st.configure("Liste.Treeview", font=("Segoe UI Semibold", 11), rowheight=27, indent=4)
        st.configure("Liste.Treeview.Heading", font=("Segoe UI", 10, "bold"))
        self.g_tab = ttk.Treeview(droite, columns=("der", "chg", "chgp"), show="tree headings", height=14, style="Liste.Treeview")
        self.g_tab.heading("#0", text="Symbole", anchor="w")
        self.g_tab.column("#0", width=128, minwidth=100, anchor="w", stretch=True)
        for c_, t_, w_ in (("der", "Dernier", 78), ("chg", "Var", 70), ("chgp", "Var %", 66)):
            self.g_tab.heading(c_, text=t_)
            self.g_tab.column(c_, width=w_, minwidth=w_, anchor="e", stretch=False)
        self.g_tab.tag_configure("hausse", foreground=palette()["hausse"])
        self.g_tab.tag_configure("baisse", foreground=palette()["baisse"])
        self.g_tab.tag_configure("actif", background=palette()["accent_clair"])
        self.g_tab.tag_configure("groupe", foreground="#787b86", font=("Segoe UI", 9, "bold"))
        self.g_tab.pack(fill="x")
        self.g_liste_maj = ttk.Label(droite, text="", foreground="#5d6b66", font=("Segoe UI", 9))
        self.g_liste_maj.pack(anchor="w", pady=(3, 0))
        self.g_tab.bind("<<TreeviewSelect>>", self._g_liste_choix)
        self.g_tab.bind("<ButtonRelease-3>", self._g_liste_menu)
        self.g_tab.bind("<<TreeviewOpen>>", lambda e: self._g_groupe_bascule(False))
        self.g_tab.bind("<<TreeviewClose>>", lambda e: self._g_groupe_bascule(True))
        self.g_fiche_btn = ttk.Label(droite, text="", cursor="hand2", foreground="#5d6b66")
        self.g_fiche_btn.pack(anchor="w", pady=(6, 0))
        self.g_fiche_btn.bind("<Button-1>", lambda e: self._g_fiche_bascule())
        self.g_fiche = tk.Canvas(droite, bg="#ffffff", highlightthickness=0, height=315)
        self._g_fiche_bascule(init=True)
        for w in (self.g_cv, self.g_bas):
            w.bind("<Configure>", lambda e: self._g_dessiner())
        self.g_cv.bind("<Motion>", self._g_croix)
        self.g_cv.bind("<Leave>", lambda e: self._g_croix(None))
        self.g_cv.bind("<MouseWheel>", self._g_molette)
        self.g_cv.bind("<Button-4>", self._g_molette)
        self.g_cv.bind("<Button-5>", self._g_molette)
        self.g_cv.bind("<Double-Button-1>", self._g_double)
        self.g_cv.bind("<B1-Motion>", self._g_glisser)
        self.g_cv.bind("<ButtonRelease-1>", self._g_relache)
        self.g_cv.bind("<ButtonPress-1>", self._g_clic)
        self.g_cv.bind("<ButtonRelease-3>", self._g_gomme)
        self.g_cv.bind("<Escape>", self._g_echap)
        self.g_cv.bind("<Shift-Button-1>", lambda ev: self._g_zone(ev) == "graphique" and self._g_mesure_clic(ev))
        self.g_cv.bind("<Left>", lambda e: self._g_decaler(+1))
        self.g_cv.bind("<Right>", lambda e: self._g_decaler(-1))
        self.g_cv.bind("<Home>", lambda e: self._g_centrer())
        self.g_cv.bind("<Delete>", lambda e: self._g_supprimer())
        self.g_cv.bind("<BackSpace>", lambda e: self._g_supprimer())
        self.g_cv.bind("<Control-z>", self._g_annuler)
        self.g_cv.bind("<Control-y>", self._g_retablir)
        self.g_cv.bind("<Control-c>", lambda e: self._g_copier())
        self.g_cv.bind("<Control-v>", lambda e: self._g_coller())
        self.g_cv.bind("<Control-d>", lambda e: self._g_sel_k() is not None and self._g_dupliquer(self._g_sel_k()))
        self.g_cv.bind("<Shift-Right>", lambda e: self._rp_actif() and self._rp_pas(+1))
        self.g_cv.bind("<Shift-Left>", lambda e: self._rp_actif() and self._rp_pas(-1))
        self.g_cv.bind("<space>", lambda e: self._rp_actif() and self._rp_lecture())
        self.g_nb, self.g_echv, self.g_offv, self.g_decal, self._g_drag = None, 1.0, 0.0, 0, None
        self.after(1500, self._g_boucle)


    FAVORIS_MAX = 12
    FAVORI_NOM_MAX = 16
    FAVORI_NOM_AFFICHE = 10
    CONDITIONS_ALERTE = {"croise": "franchit (dans un sens ou l'autre)", "dessus": "passe au-dessus de", "dessous": "passe au-dessous de"}
    ALERTE_PRIX_MAX = 10_000_000
    HISTORIQUE_DESSINS_MAX = 50

    def _g_choisir_periode(self, per):
        self.cfg["g_per"].set(per)
        self.cfg["g_ut"].set(UT_DE_PERIODE.get(per, self.cfg["g_ut"].get()))
        self.g_barre_ut.rafraichir()
        self.g_barre_per.rafraichir()
        self.g_nb = None
        self._g_dessiner()

    def _g_menu_plus(self, parent):
        LIB_UT.setdefault("auto", "= graph.")
        mb = pastille(parent, "⋯", lambda: self._poster_menu(mb, m), "Plus : image, jauge, légende, grille, alertes, aide", self)
        mb.pack(side="left", padx=2)
        m = tk.Menu(mb, tearoff=0)
        m.add_command(label="📷 Enregistrer une image du graphique", command=self._g_capture)
        m.add_separator()
        mj = tk.Menu(m, tearoff=0)
        for u in ["auto"] + UT_GRAPHIQUE:
            mj.add_radiobutton(label="Même unité que le graphique" if u == "auto" else LIB_UT.get(u, u), value=u,
                               variable=self.cfg["jauge_ut"], command=self._g_dessiner)
        m.add_cascade(label="Jauge d'alignement : unité", menu=mj)
        m.add_command(label="ⓘ Légende des repères", command=self._g_legende_symboles)
        mg_ = tk.Menu(m, tearoff=0)
        redess = lambda *a: self._g_dessiner()
        mg_.add_checkbutton(label="Afficher la grille", variable=self.cfg["g_grille"], command=redess)
        mg_.add_separator()
        mg_.add_checkbutton(label="Lignes horizontales (prix)", variable=self.cfg["g_grille_h"], command=redess)
        mg_.add_checkbutton(label="Lignes verticales (temps)", variable=self.cfg["g_grille_v"], command=redess)
        for titre_, var_, choix_ in (("Écartement", "g_grille_dens", ("Fine", "Normale", "Large")),
                                     ("Intensité", "g_grille_force", ("Légère", "Moyenne", "Forte")),
                                     ("Trait", "g_grille_style", ("Pointillés", "Plein"))):
            mg_.add_separator()
            mg_.add_command(label=titre_, state="disabled")
            for c_ in choix_:
                mg_.add_radiobutton(label="   " + c_, value=c_, variable=self.cfg[var_], command=redess)
        m.add_cascade(label="▦ Grille", menu=mg_)
        m.add_separator()
        m.add_command(label="🔔 Gérer les alertes…", command=self._g_alerte_dialogue)
        m.add_command(label="Aide : dessins, favoris, alertes, raccourcis…", command=self._g_aide)

    def _g_menu_vue_creer(self):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="⟲ Vue d'origine", accelerator="Alt+R", command=self._g_vue_origine)
        m.add_command(label="↕ Échelle des prix automatique", accelerator="double-clic sur l'échelle", command=self._g_auto)
        m.add_checkbutton(label="✨ Épuré : bougies seules", accelerator="Alt+E", variable=self.cfg["g_epure"],
                          command=self._g_epure_appliquer)
        m.add_separator()
        m.add_command(label="＋ Zoom avant", accelerator="molette vers le haut", command=lambda: self._g_zoom(True))
        m.add_command(label="－ Zoom arrière", accelerator="molette vers le bas", command=lambda: self._g_zoom(False))
        m.add_separator()
        m.add_command(label="◀ Remonter dans le temps", accelerator="flèche gauche", command=lambda: self._g_decaler(+1))
        m.add_command(label="Centrer sur la dernière bougie", accelerator="Origine", command=self._g_centrer)
        m.add_command(label="▶ Avancer", accelerator="flèche droite", command=lambda: self._g_decaler(-1))
        self.g_menu_vue = m
        self.bind("<Alt-r>", self._g_vue_raccourci)
        self.bind("<Alt-R>", self._g_vue_raccourci)
        self.bind("<Alt-e>", self._g_epure_raccourci)
        self.bind("<Alt-E>", self._g_epure_raccourci)

    def _g_epure_raccourci(self, _e=None):
        if self.nb.select() == str(self.onglet_graph):
            self._g_epure_basculer()
            return "break"

    def _g_epure_basculer(self):
        self.cfg["g_epure"].set(not self.cfg["g_epure"].get())
        self._g_epure_appliquer()

    def _g_epure_appliquer(self):
        epure, g = self.cfg["g_epure"].get(), getattr(self, "g_gauche", None)
        if g is not None:
            dedans = str(self.g_bas) in [str(p) for p in g.panes()]
            if epure and dedans:
                g.forget(self.g_bas)
            elif not epure and not dedans:
                g.add(self.g_bas, stretch="never", minsize=60, height=150)
        self.sauver_reglages()
        self._g_dessiner()

    def _poster_menu(self, w, m):
        try:
            m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height() + 2)
        finally:
            m.grab_release()

    def _g_menu_vue_ouvrir(self):
        b = self.g_btn_vue
        try:
            self.g_menu_vue.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            self.g_menu_vue.grab_release()

    def _g_vue_raccourci(self, _e=None):
        if self.nb.select() == str(self.onglet_graph):
            self._g_vue_origine()
            return "break"

    def _g_vue_origine(self):
        per = getattr(self, "_g_per_origine", None)
        if not self.cfg["g_per"].get() and per in PERIODES:
            self.cfg["g_per"].set(per)
            self.g_barre_per.rafraichir()
        self.g_nb, self.g_echv, self.g_offv = None, 1.0, 0.0
        self.g_decal = -self.RP_VIDE if self._rp_actif() else 0
        self._g_dessiner()

    def _g_per_oublier(self):
        per = self.cfg["g_per"].get()
        if per:
            self._g_per_origine = per
        self.cfg["g_per"].set("")
        self.g_barre_per.rafraichir()

    def _g_nb_affiche(self):
        geo = getattr(self, "_g_geo", None)
        return (geo.get("nb") or len(geo["bars"])) if geo else 120

    def _g_zoom(self, avant):
        n0 = self._g_nb_affiche()
        self.g_nb = max(15, min(MAX_BOUGIES, int(n0 / 1.15) if avant else int(n0 * 1.15) + 1))
        self._g_per_oublier()
        self._g_dessiner()

    def _g_aide(self):
        messagebox.showinfo("Graphique — aide", (
            "Favoris ★ : ＋ enregistre la fenêtre affichée sous un nom court (action, unité, période, indicateurs, dessins). "
            "Un clic sur un favori rouvre cette fenêtre ; clic droit : mettre à jour, renommer, déplacer, supprimer. "
            "Les dessins rétablis remplacent ceux de l'action (↶ pour revenir en arrière).\n\n"
            "🔔 Déplacer une alerte : attraper sa ligne orange (ou son étiquette sur l'échelle des prix) et la glisser ; "
            "clic droit dessus = ⚙ Paramètres (prix, condition, message, active) ou la supprimer.\n"
            "🔔 Sonnerie au choix (de discrète à alarme forte, ▶ Écouter), durée (une fois … 5 min, bandeau 🔕 Arrêter) "
            "et e-mail automatique : Configuration › Sonnerie des alertes / E-mail à chaque alerte de prix.\n"
            "🔔 Alerte : un prix, une condition (franchit / au-dessus / au-dessous) ; le cours est relu toutes les 5 s. "
            "L'alerte sonne une fois, ouvre une fenêtre, puis se désactive. Clic droit dans le graphique = alerte au prix pointé.\n\n"
            "Dessins (colonne de gauche) : cliquer-glisser, ou 1 clic puis 2e clic · clic sur un dessin = le sélectionner, "
            "tirer ses poignées ou le déplacer · clic droit = couleur, épaisseur, supprimer · Suppr = effacer · Échap = annuler.\n"
            "↶ / ↷ (ou Ctrl+Z / Ctrl+Y) : annuler / rétablir le dernier changement de dessin.\n"
            "Dessin sélectionné : barre flottante (couleur, épaisseur, style, 🔔 alerte, 🔒 verrou, masquer, cloner, supprimer, ⋯). "
            "Clic droit sur un dessin : Paramètres (prix exacts), ordre d'affichage, cloner (Ctrl+D), copier (Ctrl+C) puis coller "
            "(Ctrl+V, même sur un autre actif), verrouiller, masquer. Clic droit dans le vide : coller, afficher les dessins masqués.\n"
            "🔔 sur une ligne : horizontale = alerte à son prix ; tendance = l'alerte suit la ligne prolongée vers la droite, "
            "dans l'unité affichée. L'alerte garde la ligne telle qu'elle était : si tu déplaces la ligne, recrée l'alerte.\n\n"
            "Légende des indicateurs : « ▾ Indicateurs · n » replie / déplie tout ; « + n » montre les indicateurs sans valeur ; "
            "masquer / réglages / retirer apparaissent au survol d'une ligne ; « Tout masquer » = Alt+E.\n"
            "Outils en groupes (colonne de gauche) : clic sur l'icône = dernier outil du groupe ; flèche › ou clic droit = "
            "menu du groupe (Lignes, Fibonacci et Gann, Formes, Prédiction et mesure).\n"
            "Motifs, Elliott et cycles : XABCD (5 clics), ABCD (4), tête et épaules (7), vagues d'Elliott 1-2-3-4-5 (6 clics) et A-B-C (4), "
            "lignes cycliques, cycles de temps, sinusoïde (2 clics) ; rapports de Fibonacci écrits sur les motifs.\n"
            "Formes et flèches : flèche, marqueur fléché, flèches haut / bas (1 clic), rectangle, cercle, ellipse, triangle (3 clics). "
            "Texte et annotations : texte, note, étiquette de prix, drapeau (1 clic) ; le texte se modifie dans Paramètres.\n"
            "Fibonacci et Gann : extension et canal = 3 clics (A, B, puis C) ; fuseau horaire, éventail, boîte et éventail de "
            "Gann = 2 clics. Chaque point se déplace par sa poignée.\n"
            "⇡ ⇣ Position longue / courte : clic sur l'entrée, glisser jusqu'à l'objectif ; stop symétrique, réglable par sa "
            "poignée ; points, % et ratio gain / risque affichés. ↕ Plage de prix, ↔ Plage de dates.\n"
            "📏 Mesurer (ou Maj + clic sur le graphique) : 1er clic = départ, 2e clic = arrivée (ou cliquer-glisser) ; "
            "affiche l'écart en points et en %, le nombre de barres et la durée. Clic suivant ou Échap = effacer.\n\n"
            "✨ Épuré (Alt+E, menu ƒx Indicateurs ou ⤢ Vue) : bougies seules ; les indicateurs restent cochés et reviennent "
            "au 2e appui.\n\n"
            "⤢ Vue : ⟲ Vue d'origine (Alt+R) annule le zoom, l'étirement des prix et le défilement, et remet la période "
            "choisie avant le zoom ; aussi zoom avant / arrière, défilement et échelle des prix automatique.\n\n"
            "⏪ Replay : clique sur la bougie de départ (glisser = remonter le temps avant de choisir), puis ▶ Lecture (Espace) "
            "ou pas à pas : ▶| (Maj + →) et ◀ (Maj + ←). Le graphique ne montre que ce qui était connu à cette heure-là : "
            "une bougie 4 h ou du jour en cours n'est faite que des bougies déjà closes. Unité et actif se changent sans quitter "
            "le Replay (même heure). ▲ Achat / ▼ Vente / ✕ Clôturer = trade d'entraînement compté en points (rien n'est passé ni "
            "enregistré). Les indicateurs qui liraient la suite (pivots du jour…) sont masqués pendant le Replay et cités sur le "
            "bandeau violet. La liste des actifs "
            "et le titre restent en direct. ✕ Quitter le Replay = retour au direct.\n\n"
            "Liste des actifs (à droite) : clic droit = drapeau de couleur, Veilleur, retirer ; la rangée de drapeaux filtre la liste ; "
            "les sections INDICES / ACTIONS et la fiche de l'actif se replient.\n\n"
            "Molette = zoom · glisser = remonter le temps · tirer l'échelle de prix / l'axe du temps = étirer · A = échelle auto."))


    def _g_favoris(self):
        try:
            d = json.loads(self.cfg["g_favoris"].get() or "[]")
        except ValueError:
            return []
        if isinstance(d, dict):
            d = [dict(v, nom=v.get("nom") or k) for k, v in d.items() if isinstance(v, dict) and v.get("ind")]
        return [f for f in d if isinstance(f, dict) and f.get("nom")] if isinstance(d, list) else []

    def _g_favoris_ecrire(self, favs):
        self.cfg["g_favoris"].set(json.dumps(favs, ensure_ascii=False))
        self._g_fav_maj()
        self.sauver_reglages()

    def _g_fav_etat(self, dessins=True):
        etat = {"actif": self.cfg["g_actif"].get(), "ut": self.cfg["g_ut"].get(), "per": self.cfg["g_per"].get(),
                "type": self.cfg["g_type"].get(), "ind": self.cfg["g_ind"].get(), "zz": self.cfg["zz_param"].get()}
        e = self._espace_nom(etat["actif"])
        if dessins and e is not None:
            etat["dessins"] = copy.deepcopy(self.g_dessins.get(e.ind["code"], []))
        return etat

    def _g_barre_favoris(self, parent):
        self.g_fav_cadre = tk.Frame(parent, bg=couleurs_barre()["fond"], padx=3, pady=2)
        self.g_fav_cadre.pack(side="left", padx=(4, 0))
        self._g_fav_maj()

    def _g_fav_maj(self):
        f = getattr(self, "g_fav_cadre", None)
        if f is None:
            return
        self._g_bulle(None, "")
        P, favs, cur = palette(), self._g_favoris(), self._g_fav_etat(dessins=False)
        cb = couleurs_barre()
        f.config(bg=cb["fond"])
        for w in f.winfo_children():
            w.destroy()
        et = icone_trait("etoile", cb["texte"], cb["fond"], icone_taille(f, 16))
        lab = tk.Label(f, image=et, bg=cb["fond"])
        lab.image = et
        lab.pack(side="left", padx=(2, 3))
        for i, fav in enumerate(favs):
            actif = all(fav.get(k) == cur[k] for k in ("actif", "ut", "ind"))
            if len(fav["nom"]) <= 2:
                b = tk.Canvas(f, width=26, height=26, bg=cb["fond"], highlightthickness=0, cursor="hand2")
                if actif:
                    im_ = pastille_img(24, 24, cb["actif_fond"], cb["fond"])
                    b.create_image(1, 1, anchor="nw", image=im_)
                    b.image = im_
                else:
                    b.create_oval(2, 2, 24, 24, fill=cb["fond"], outline=cb["bord"])
                b.create_text(13, 13, text=fav["nom"], fill=cb["actif_texte"] if actif else cb["texte"], font=("Segoe UI", 8, "bold"))
            else:
                b = tk.Label(f, text=fav["nom"][:self.FAVORI_NOM_AFFICHE], font=("Segoe UI", 9, "bold"), cursor="hand2", padx=6, pady=2,
                             bg=cb["actif_fond"] if actif else cb["fond"], fg=cb["actif_texte"] if actif else cb["texte"])
            b.pack(side="left", padx=1)
            b.bind("<Button-1>", lambda e, i=i: self._g_fav_appliquer(i))
            b.bind("<ButtonRelease-3>", lambda e, i=i: self._g_fav_menu(e, i))
            b.bind("<Enter>", lambda e, fav=fav: self._g_bulle(e.widget, self._g_fav_texte(fav)))
            b.bind("<Leave>", lambda e: self._g_bulle(None, ""))
        if len(favs) < self.FAVORIS_MAX:
            plus = pastille(f, "", self._g_fav_creer, "Enregistrer la fenêtre affichée comme favori\n"
                                                      "(action, unité, période, indicateurs, dessins)", self, icone="plus")
            plus.pack(side="left", padx=(3, 1))

    def _g_fav_resume(self, fav):
        noms = [x for x in fav.get("ind", "").split("|") if x]
        return "%s · %s%s\n• %s\n✎ %d dessin(s)" % (
            fav.get("actif", "?"), LIB_UT_COURT.get(fav.get("ut"), fav.get("ut", "")),
            " · " + LIB_UT.get(fav["per"], fav["per"]) if fav.get("per") else "",
            "\n• ".join(noms) or "aucun indicateur", len(fav.get("dessins", [])))

    def _g_fav_texte(self, fav):
        return "%s\n%s\n(clic droit : mettre à jour, renommer, déplacer, supprimer)" % (fav["nom"], self._g_fav_resume(fav))

    def _g_fav_creer(self):
        from tkinter import simpledialog
        favs = self._g_favoris()
        etat = self._g_fav_etat()
        nom = simpledialog.askstring("Nouveau favori", "Nom court du favori — 1 ou 2 caractères = pastille ronde (ex. « V », « 5 »), "
                                     "sinon un nom (ex. « RSI+MACD ») :\n\nIl gardera :\n%s"
                                     % self._g_fav_resume(etat), parent=self)
        nom = (nom or "").strip()[:self.FAVORI_NOM_MAX]
        if not nom:
            return
        k = next((i for i, f in enumerate(favs) if f["nom"] == nom), None)
        if k is not None:
            if not messagebox.askyesno("Favori « %s »" % nom, "Ce nom existe déjà.\nLe remplacer par la fenêtre affichée ?"):
                return
            favs[k] = dict(etat, nom=nom)
        else:
            favs.append(dict(etat, nom=nom))
        self._g_favoris_ecrire(favs)

    def _g_fav_appliquer(self, i):
        favs = self._g_favoris()
        if not 0 <= i < len(favs):
            return
        fav = favs[i]
        if self._espace_nom(fav.get("actif", "")) is not None and fav["actif"] != self.cfg["g_actif"].get():
            self._g_choisir(fav["actif"])
        for cle, var in (("ut", "g_ut"), ("per", "g_per"), ("type", "g_type"), ("ind", "g_ind"), ("zz", "zz_param")):
            if fav.get(cle) is not None:
                self.cfg[var].set(fav[cle])
        e = self._espace_nom(self.cfg["g_actif"].get())
        if "dessins" in fav and e is not None and fav.get("actif") == e.ind["nom"]:
            self.g_dessins[e.ind["code"]] = copy.deepcopy(fav["dessins"])
            self._g_sel = None
            self._g_dessins_sauver()
        self._g_menu_indic()
        self.g_barre_ut.rafraichir()
        self.g_barre_per.rafraichir()
        self.g_nb = None
        self._g_dessiner()
        self._g_fav_maj()

    def _g_fav_menu(self, ev, i):
        favs = self._g_favoris()
        if not 0 <= i < len(favs):
            return
        nom = favs[i]["nom"]
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="Mettre à jour « %s » avec la fenêtre affichée" % nom, command=lambda: self._g_fav_mettre_a_jour(i))
        m.add_command(label="Renommer…", command=lambda: self._g_fav_renommer(i))
        if i > 0:
            m.add_command(label="◀ Déplacer à gauche", command=lambda: self._g_fav_deplacer(i, -1))
        if i < len(favs) - 1:
            m.add_command(label="▶ Déplacer à droite", command=lambda: self._g_fav_deplacer(i, +1))
        m.add_separator()
        m.add_command(label="Supprimer « %s »" % nom, command=lambda: self._g_fav_supprimer(i))
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def _g_fav_mettre_a_jour(self, i):
        favs = self._g_favoris()
        favs[i] = dict(self._g_fav_etat(), nom=favs[i]["nom"])
        self._g_favoris_ecrire(favs)

    def _g_fav_renommer(self, i):
        from tkinter import simpledialog
        favs = self._g_favoris()
        nom = simpledialog.askstring("Renommer le favori", "Nouveau nom :", initialvalue=favs[i]["nom"], parent=self)
        nom = (nom or "").strip()[:self.FAVORI_NOM_MAX]
        if nom:
            favs[i]["nom"] = nom
            self._g_favoris_ecrire(favs)

    def _g_fav_deplacer(self, i, sens):
        favs = self._g_favoris()
        j = i + sens
        if 0 <= j < len(favs):
            favs[i], favs[j] = favs[j], favs[i]
            self._g_favoris_ecrire(favs)

    def _g_fav_supprimer(self, i):
        favs = self._g_favoris()
        if messagebox.askyesno("Supprimer le favori", "Supprimer le favori « %s » ?\n(la fenêtre affichée n'est pas touchée)" % favs[i]["nom"]):
            del favs[i]
            self._g_favoris_ecrire(favs)

    def _g_bulle(self, w, texte):
        ancienne = getattr(self, "_g_bulle_fen", None)
        if ancienne is not None:
            ancienne.destroy()
            self._g_bulle_fen = None
        if w is None or not texte:
            return
        b = tk.Toplevel(self)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        tk.Label(b, text=texte, justify="left", bg="#fffbe6", fg="#2b2238", relief="solid", bd=1, padx=6, pady=4,
                 font=("Segoe UI", 9)).pack()
        b.geometry("+%d+%d" % (w.winfo_rootx(), w.winfo_rooty() + w.winfo_height() + 4))
        self._g_bulle_fen = b


    def _g_alertes(self):
        try:
            liste = json.loads(self.cfg["g_alertes"].get() or "[]")
        except ValueError:
            return []
        return [a for a in liste if isinstance(a, dict) and "prix" in a and "actif" in a] if isinstance(liste, list) else []

    def _g_alertes_ecrire(self, liste):
        self.cfg["g_alertes"].set(json.dumps(liste, ensure_ascii=False))
        self.sauver_reglages()

    def _g_prix_actif(self, nom, age_max=None):
        maintenant = dt.datetime.now()
        e = self._espace_nom(nom)
        if e is not None and e.w_actif and e.w_dernier:
            t = e.__dict__.get("w_dernier_t")
            if age_max is None or (t and (maintenant - t).total_seconds() <= age_max):
                return float(e.w_dernier)
        for l in self._recap_lignes():
            if l["nom"] == nom and l.get("prix"):
                if age_max is None or (l.get("t") and (maintenant - l["t"]).total_seconds() <= age_max):
                    return float(l["prix"])
        return None

    def _g_alerte_creer(self, nom, prix, cond="croise", msg=""):
        liste = self._g_alertes()
        liste.append({"id": "%.6f" % time.time(), "actif": nom, "prix": round(float(prix), 4), "cond": cond, "msg": msg.strip()[:120],
                      "active": True, "cree": dt.datetime.now().isoformat(timespec="seconds")})
        self._g_alertes_ecrire(liste)
        self._g_dessiner()

    def _g_alertes_verifier(self):
        try:
            liste, change, cache = self._g_alertes(), False, {}
            prec = self.__dict__.setdefault("_g_alerte_prec", {})
            fige = self.__dict__.setdefault("_g_alerte_fige", set())
            fige.clear()
            for a in liste:
                if not a.get("active"):
                    continue
                if a["actif"] not in cache:
                    cache[a["actif"]] = self._g_prix_actif(a["actif"], age_max=COURS_AGE_MAX)
                p = cache[a["actif"]]
                if p is None:
                    e = self._espace_nom(a["actif"])
                    if e is not None and self._g_ouvert(e):
                        fige.add(a["actif"])
                    continue
                niveau = self._g_niveau_alerte(a)
                if niveau is None:
                    continue
                avant = prec.get(a["id"])
                prec[a["id"]] = (p, niveau)
                if avant is None or avant[0] == p:
                    continue
                p_av, n_av = avant
                if a.get("cond") == "dessus":
                    franchi = p_av < n_av and p >= niveau
                elif a.get("cond") == "dessous":
                    franchi = p_av > n_av and p <= niveau
                else:
                    franchi = (p_av - n_av) * (p - niveau) <= 0
                if franchi:
                    a["active"], a["declenchee"] = False, dt.datetime.now().isoformat(timespec="seconds")
                    change = True
                    self._g_alerte_sonner(a, p)
            if change:
                self._g_alertes_ecrire(liste)
                self._g_dessiner()
        except Exception as ex:
            journal_erreur("alertes de prix", ex)
        self.after(5000, self._g_alertes_verifier)

    ALERTE_PRISE_PX = 5

    def _g_alerte_sous(self, ev):
        geo = getattr(self, "_g_geo", None)
        if not geo or not (geo["mg"] <= ev.x <= geo["W"]) or not (geo["mh"] <= ev.y <= geo["H"] - geo["mb"]):
            return None
        meilleure, ecart = None, self.ALERTE_PRISE_PX + 1
        for a in self._g_alertes():
            if a.get("ligne") or not a.get("active") or a["actif"] != geo["nom"] or not a.get("id"):
                continue
            d = abs(self._g_p_vers_y(float(a["prix"])) - ev.y)
            if d < ecart:
                meilleure, ecart = a, d
        return meilleure

    def _g_alerte_prendre(self, ev):
        a = self._g_alerte_sous(ev)
        if a is None:
            return False
        self._g_al_dd = {"id": a["id"], "y": ev.y, "prix": float(a["prix"]), "prix0": float(a["prix"])}
        self.g_cv.config(cursor="sb_v_double_arrow")
        return True

    def _g_alerte_glisser(self, ev):
        self._g_al_dd["prix"] = self._g_y_vers_p(ev.y)
        self._g_dessiner()

    def _g_alerte_poser(self, ev):
        dd, self._g_al_dd = self._g_al_dd, None
        if abs(ev.y - dd["y"]) < 3:
            self._g_dessiner()
            return
        liste = self._g_alertes()
        for a in liste:
            if a.get("id") == dd["id"]:
                a["prix"] = round(float(dd["prix"]), 4)
                a["deplacee"] = dt.datetime.now().isoformat(timespec="seconds")
        self.__dict__.setdefault("_g_alerte_prec", {}).pop(dd["id"], None)
        self._g_alertes_ecrire(liste)
        self._g_dessiner()

    def _g_alerte_parametres(self, ident):
        a = next((x for x in self._g_alertes() if x.get("id") == ident), None)
        if a is None:
            return
        d = tk.Toplevel(self)
        d.title("Paramètres de l'alerte — %s" % a["actif"])
        d.transient(self)
        d.resizable(False, False)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        v_prix = tk.StringVar(value=self._prix_fr(float(a["prix"]), 2).replace(" ", "").replace("\u202f", "").replace("\xa0", ""))
        v_cond = tk.StringVar(value=self.CONDITIONS_ALERTE.get(a.get("cond"), self.CONDITIONS_ALERTE["croise"]))
        v_msg = tk.StringVar(value=a.get("msg", ""))
        v_active = tk.BooleanVar(value=bool(a.get("active")))
        ttk.Label(f, text="Actif").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Label(f, text=a["actif"], font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Condition").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Combobox(f, textvariable=v_cond, values=list(self.CONDITIONS_ALERTE.values()), width=33, state="readonly").grid(
            row=1, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Prix").grid(row=2, column=0, sticky="w", pady=3)
        ent = ttk.Entry(f, textvariable=v_prix, width=14)
        ent.grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Message (facultatif)").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Entry(f, textvariable=v_msg, width=40).grid(row=3, column=1, sticky="w", pady=3)
        ttk.Checkbutton(f, text="Active (décochée : l'alerte reste enregistrée mais ne sonne plus)", variable=v_active).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 3))
        son = ttk.Frame(f)
        son.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(son, text="Sonnerie : %s (à changer dans Configuration)" % _sonnerie_choisie(), foreground="#5d6b66").pack(side="left")
        ttk.Button(son, text="▶ Écouter", command=lambda: sonnerie_discrete(repeter=False)).pack(side="left", padx=(8, 0))
        etat = ttk.Label(f, text="", foreground="#b3261e")
        etat.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def valider(_e=None):
            try:
                p = float(v_prix.get().replace(" ", "").replace("\u202f", "").replace("\xa0", "").replace(",", "."))
            except ValueError:
                p = 0
            if not 0 < p < self.ALERTE_PRIX_MAX:
                etat.config(text="Prix invalide : saisis un nombre, par exemple 7950 ou 7950,5.")
                return
            liste = self._g_alertes()
            for x in liste:
                if x.get("id") == ident:
                    x["prix"] = round(p, 4)
                    x["cond"] = next((k for k, v in self.CONDITIONS_ALERTE.items() if v == v_cond.get()), "croise")
                    x["msg"] = v_msg.get().strip()[:120]
                    if v_active.get() and not x.get("active"):
                        x.pop("declenchee", None)
                    x["active"] = bool(v_active.get())
            self.__dict__.setdefault("_g_alerte_prec", {}).pop(ident, None)
            self._g_alertes_ecrire(liste)
            self._g_dessiner()
            d.destroy()

        b = ttk.Frame(f)
        b.grid(row=7, column=0, columnspan=2, sticky="e", pady=(10, 0))
        bouton(b, "Supprimer", lambda: (self._g_alerte_supprimer(ident), d.destroy()), "rouge").pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=6)
        bouton(b, "Enregistrer", valider, "vert").pack(side="left")
        ent.bind("<Return>", valider)
        d.bind("<Escape>", lambda e: d.destroy())
        ent.focus_set()
        ent.select_range(0, "end")
        return d

    def _g_alerte_supprimer(self, ident):
        self._g_alertes_ecrire([a for a in self._g_alertes() if a.get("id") != ident])
        self._g_dessiner()

    def _g_niveau_alerte(self, a, quand=None):
        L = a.get("ligne")
        if not L:
            return float(a["prix"])
        e = self._espace_nom(a["actif"])
        tout = e._tdb_bougies(L.get("ut", "5m")) if e is not None else None
        if not tout:
            return None
        try:
            iso = dt.datetime.fromisoformat
            return niveau_ligne([b_["t"] for b_ in tout], iso(L["t1"]), float(L["p1"]), iso(L["t2"]), float(L["p2"]),
                                quand or dt.datetime.now())
        except (KeyError, ValueError, TypeError):
            return None

    def _g_alerte_texte(self, a, p=None):
        if a.get("ligne"):
            n = self._g_niveau_alerte(a)
            return "%s croise sa ligne de tendance (%s, niveau %s)%s%s" % (
                a["actif"], a["ligne"].get("ut", ""), "%.2f" % n if n is not None else "?",
                " (cours %.2f)" % p if p is not None else "", " — " + a["msg"] if a.get("msg") else "")
        return "%s %s %.2f%s%s" % (a["actif"], self.CONDITIONS_ALERTE.get(a.get("cond"), "franchit"), float(a["prix"]),
                                    " (cours %.2f)" % p if p is not None else "", " — " + a["msg"] if a.get("msg") else "")

    def _g_alerte_sonner(self, a, p):
        txt = "🔔 " + self._g_alerte_texte(a, p)
        e = self._espace_nom(a["actif"])
        if e is not None:
            e.__dict__["_derniere_alerte"] = "%s : %s" % (dt.datetime.now().strftime("%H:%M"), txt[:90])
        sonnerie_discrete()
        self._sonnerie_bandeau()
        self._cadre_alerte(txt)
        self._mail_alerte(txt)
        try:
            with open(os.path.join(DOSSIER, "veille_log.csv"), "a", encoding="utf-8") as f:
                f.write(ligne_log("alerte", txt))
        except OSError as ex:
            journal_erreur("journal des alertes", ex)

    def _g_alerte_dialogue(self, prix=None):
        nom = self.cfg["g_actif"].get()
        if prix is None:
            geo = getattr(self, "_g_geo", None)
            prix = self._g_prix_actif(nom) or (geo["bars"][-1]["c"] if geo and geo.get("bars") else None)
        d = tk.Toplevel(self)
        d.title("Alertes de prix")
        d.transient(self)
        d.geometry("720x430")
        h = ttk.Frame(d, padding=10)
        h.pack(fill="x")
        v_actif = tk.StringVar(value=nom)
        v_cond = tk.StringVar(value=self.CONDITIONS_ALERTE["croise"])
        v_prix = tk.StringVar(value=("%.2f" % prix) if prix else "")
        v_msg = tk.StringVar()
        ttk.Combobox(h, textvariable=v_actif, values=[e.ind["nom"] for e in self.espaces.values()], width=16,
                     state="readonly").grid(row=0, column=0, sticky="w")
        ttk.Combobox(h, textvariable=v_cond, values=list(self.CONDITIONS_ALERTE.values()), width=33,
                     state="readonly").grid(row=0, column=1, sticky="w", padx=4)
        ent = ttk.Entry(h, textvariable=v_prix, width=12)
        ent.grid(row=0, column=2, sticky="w", padx=4)
        ttk.Label(h, text="Message (facultatif) :").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(h, textvariable=v_msg, width=48).grid(row=1, column=1, columnspan=3, sticky="w", padx=4, pady=(6, 0))
        etat = ttk.Label(d, text="Le cours est relu toutes les 5 s (en direct si la veille de l'actif tourne, sinon le cours du Récap). "
                                 "Une alerte sonne une fois puis se désactive.", foreground="#6a6d78", wraplength=680, padding=(10, 0))
        etat.pack(anchor="w")
        tv = ttk.Treeview(d, columns=("actif", "cond", "prix", "etat", "msg"), show="headings", height=9)
        for c_, t_, w_ in (("actif", "Actif", 110), ("cond", "Condition", 190), ("prix", "Prix", 80), ("etat", "État", 130),
                           ("msg", "Message", 170)):
            tv.heading(c_, text=t_)
            tv.column(c_, width=w_, anchor="w")
        tv.pack(fill="both", expand=True, padx=10, pady=6)

        def remplir():
            tv.delete(*tv.get_children())
            for a in self._g_alertes():
                tv.insert("", "end", iid=a["id"], values=(
                    a["actif"], "croise la ligne de tendance" if a.get("ligne") else self.CONDITIONS_ALERTE.get(a.get("cond"), ""),
                    ("ligne %s" % a["ligne"].get("ut", "")) if a.get("ligne") else "%.2f" % float(a["prix"]),
                    "active" if a.get("active") else "déclenchée à " + a.get("declenchee", "")[11:16], a.get("msg", "")))

        def creer():
            try:
                p = float(v_prix.get().replace(" ", "").replace(",", "."))
            except ValueError:
                p = 0
            if not 0 < p < self.ALERTE_PRIX_MAX:
                etat.config(text="Prix invalide : saisis un nombre, par exemple 7950 ou 7950,5.", foreground="#b3261e")
                return
            cond = next((k for k, v in self.CONDITIONS_ALERTE.items() if v == v_cond.get()), "croise")
            self._g_alerte_creer(v_actif.get(), p, cond, v_msg.get())
            etat.config(text="Alerte créée : %s." % self._g_alerte_texte(self._g_alertes()[-1]), foreground="#1f7a3a")
            remplir()

        def modifier(supprimer):
            ids = set(tv.selection())
            liste = self._g_alertes()
            if supprimer:
                liste = [a for a in liste if a["id"] not in ids]
            else:
                for a in liste:
                    if a["id"] in ids:
                        a["active"] = True
                        a.pop("declenchee", None)
                        self.__dict__.get("_g_alerte_prec", {}).pop(a["id"], None)
            self._g_alertes_ecrire(liste)
            remplir()
            self._g_dessiner()
        bouton(h, "🔔 Créer l'alerte", creer, "orange").grid(row=0, column=3, sticky="w", padx=(8, 0))
        b = ttk.Frame(d, padding=(10, 0, 10, 10))
        b.pack(fill="x")
        bouton(b, "Supprimer la sélection", lambda: modifier(True), "rouge").pack(side="left")
        bouton(b, "Réactiver la sélection", lambda: modifier(False), "vert").pack(side="left", padx=6)
        ent.bind("<Return>", lambda e: creer())
        ent.focus_set()
        ent.select_range(0, "end")
        remplir()

    def _g_tracer_alertes(self, cv, nom, y, lo, hi, x0, x1):
        dd = getattr(self, "_g_al_dd", None)
        for a in self._g_alertes():
            p = float(dd["prix"]) if dd and dd["id"] == a.get("id") else float(a["prix"])
            if a.get("ligne"):
                continue
            if a.get("active") and a["actif"] == nom and lo <= p <= hi:
                fige = nom in self.__dict__.get("_g_alerte_fige", ())
                cv.create_line(x0, y(p), x1, y(p), fill="#ff9800", dash=(6, 4), width=2 if dd and dd["id"] == a.get("id") else 1)
                cv.create_rectangle(x1 + 1, y(p) - 8, x1 + 74, y(p) + 8, fill="#b3261e" if fige else "#ff9800", outline="")
                cv.create_text(x1 + 4, y(p), text="🔔 " + (("%.1f" % p) if p >= 1000 else ("%.*f" % (decimales_prix(p), p))), anchor="w",
                               fill="#ffffff", font=("Segoe UI", 8, "bold"))
                if fige:
                    cv.create_text(x1 - 6, y(p) - 4, anchor="se", fill="#b3261e", font=("Segoe UI", 8, "bold"),
                                   text="⚠ alerte en pause : aucun cours reçu depuis plus de %d s" % COURS_AGE_MAX)


    def _g_annuler(self, _e=None):
        if not self._g_hist_annul:
            self.bell()
            return
        self._g_hist_retab.append(self._g_hist_dernier)
        self._g_hist_dernier = self._g_hist_annul.pop()
        self._g_hist_appliquer()

    def _g_retablir(self, _e=None):
        if not self._g_hist_retab:
            self.bell()
            return
        self._g_hist_annul.append(self._g_hist_dernier)
        self._g_hist_dernier = self._g_hist_retab.pop()
        self._g_hist_appliquer()

    def _g_hist_appliquer(self):
        self.g_dessins = json.loads(self._g_hist_dernier)
        self._g_sel, self._g_en_cours = None, None
        self._g_dessins_sauver(historique=False)
        self._g_barre_style_maj()
        self._g_dessiner()

    def _g_auto_libelle(self):
        v = self.cfg["g_auto"].get()
        self.g_mb_auto.texte("⟳ %s" % v)

    def _g_auto_actu(self):
        try:
            sec = G_AUTO_CHOIX.get(self.cfg["g_auto"].get(), 0)
            visible = self.nb.select() == str(self.onglet_graph)
            maintenant = time.time()
            if sec and visible and maintenant - self._g_auto_dernier >= sec and not getattr(self, "_g_drag", None) \
                    and not getattr(self, "_g_en_cours", None):
                self._g_auto_dernier = maintenant
                self._recap_lancer()
                if maintenant - self._g_auto_yahoo >= 300:
                    self._g_auto_yahoo = maintenant
                    e = self._espace_nom(self.cfg["g_actif"].get())
                    if e is not None:
                        e.charger_historique()
                self.g_auto_lbl.config(text="maj %s" % dt.datetime.now().strftime("%H:%M:%S"))
            elif not sec:
                self.g_auto_lbl.config(text="")
            self._g_liste_maj_heure()
        except Exception as ex:
            journal_erreur("actualisation automatique", ex)
        self.after(5000, self._g_auto_actu)

    def _g_actualiser(self):
        e = self._espace_nom(self.cfg["g_actif"].get())
        self._recap_lancer(force=True)
        if e is not None:
            e.charger_historique()
            e._tdb_charger_jours(forcer=True)
            if hasattr(e, "maj_veille_auto"):
                e.maj_veille_auto()
        self.g_nb = None
        self._g_dessiner()
        self._g_liste()
        for k in range(1, 6):
            self.after(1500 * k, lambda: (self._g_dessiner(), self._g_liste()))

    def _g_menu_indic(self):
        self.g_externes = charger_indicateurs()
        actifs = set(self.cfg["g_ind"].get().split("|"))
        self.g_ind_vars = {}
        self.g_menu.delete(0, "end")
        self.g_menu.add_checkbutton(label="✨ Épuré : bougies seules", accelerator="Alt+E", variable=self.cfg["g_epure"],
                                    command=self._g_epure_appliquer)
        self.g_menu.add_command(label="☐ Tout décocher", command=self._g_tout_decocher)
        self.g_menu.add_separator()
        for nom in INDIC_BASE + list(self.g_externes):
            v = tk.BooleanVar(value=nom in actifs)
            self.g_ind_vars[nom] = v
            self.g_menu.add_checkbutton(label=nom, variable=v, command=self._g_indic_maj,
                                        state="normal" if (nom in INDIC_BASE or self.g_externes.get(nom)) else "disabled")
            if nom == INDIC_BASE[-1]:
                self.g_menu.add_separator()
        self.g_menu.add_separator()
        if INDIC_EN_ATTENTE:
            self.g_menu.add_command(label="🔒 Autoriser les indicateurs nouveaux ou modifiés (%d)…" % len(INDIC_EN_ATTENTE),
                                    command=self._g_autoriser_indic)
        self.g_menu.add_command(label="↻ Relire le dossier indicateurs/", command=lambda: (self._g_menu_indic(), self._g_dessiner()))
        self.g_menu.add_command(label="Ouvrir le dossier indicateurs/", command=self._g_ouvrir_dossier)
        self.g_menu.add_command(label="Réglages de la structure (profondeur, déviation, backstep)…", command=self._g_reglage_zz)

    def _g_autoriser_indic(self):
        autorises = _indic_autorises()
        for f in list(INDIC_EN_ATTENTE):
            ch = os.path.join(DOSSIER_INDIC, f)
            try:
                with open(ch, "rb") as fh:
                    code = fh.read()
            except OSError:
                continue
            debut, emp = code[:600].decode("utf-8", "replace"), _empreinte_octets(code)
            if messagebox.askyesno("Autoriser un indicateur",
                                   "Fichier : %s\nModifié le : %s\n\nUn indicateur est du code Python exécuté avec tes droits.\n"
                                   "N'autorise que les fichiers que tu as créés ou fait créer (assistant, traduction Pine).\n\n"
                                   "Début du fichier :\n%s\n\nAutoriser ce fichier ?" %
                                   (f, dt.datetime.fromtimestamp(os.path.getmtime(ch)).strftime("%d/%m/%Y %H:%M"), debut[:400]),
                                   icon="warning", parent=self):
                autorises[f] = emp
        try:
            ecrire_json_atomique(INDIC_AUTORISES, autorises, indent=2)
        except OSError as ex:
            messagebox.showerror("Indicateurs", "Enregistrement impossible : %s" % ex)
        self._g_menu_indic()
        self._g_dessiner()

    def _g_reglage_zz(self):
        from tkinter import simpledialog
        v = simpledialog.askstring("Structure", "Profondeur, déviation (ticks), backstep :\n"
                                   "(vide = seuil en points)", initialvalue=self.cfg["zz_param"].get(), parent=self)
        if v is not None:
            self.cfg["zz_param"].set(v.strip())
            self._g_dessiner()

    def _g_reglage_bb(self):
        from tkinter import simpledialog
        v = simpledialog.askstring("Bandes de Bollinger", "Période et écart (nombre d'écarts-types), ex. « 20 2 » ou « 20 2,5 » :",
                                   initialvalue=self.cfg["bb_param"].get(), parent=self)
        if v is None:
            return
        n, m = bollinger_param(v)
        self.cfg["bb_param"].set("%d %g" % (n, m))
        self.sauver_reglages()
        self._g_dessiner()

    def _g_ouvrir_dossier(self):
        os.makedirs(os.path.join(DOSSIER_INDIC, "pine"), exist_ok=True)
        try:
            os.startfile(DOSSIER_INDIC)
        except Exception:
            messagebox.showinfo("Indicateurs", DOSSIER_INDIC)

    def _g_tout_decocher(self):
        for v in self.g_ind_vars.values():
            v.set(False)
        self.cfg["g_ind_masques"].set("")
        self._g_indic_maj()

    def _g_indic_maj(self):
        self.cfg["g_ind"].set("|".join(n for n, v in self.g_ind_vars.items() if v.get()))
        self._g_fav_maj()
        self._g_dessiner()

    def _g_actif(self, nom):
        if self.cfg["g_epure"].get():
            return False
        return self.g_ind_vars.get(nom) is not None and self.g_ind_vars[nom].get() and nom not in self._g_masques()

    def _g_masques(self):
        return {x for x in self.cfg["g_ind_masques"].get().split("|") if x}

    def _g_ind_masquer(self, nom):
        m = self._g_masques()
        m ^= {nom}
        self.cfg["g_ind_masques"].set("|".join(sorted(m)))
        self._g_dessiner()

    def _g_ind_retirer(self, nom):
        if nom in self.g_ind_vars:
            self.g_ind_vars[nom].set(False)
            self.cfg["g_ind_masques"].set("|".join(sorted(self._g_masques() - {nom})))
            self._g_indic_maj()

    REGLAGES_INDIC = {"Structure HH/HL/LH/LL": "_g_reglage_zz", "Fond de structure": "_g_reglage_zz", "Bandes de Bollinger": "_g_reglage_bb"}

    def _g_legende_indic(self, cv, tout, i1, mg, mh, T, erreurs):
        if self.cfg["g_epure"].get():
            it = cv.create_text(mg + 10, mh + 10, anchor="w", font=("Segoe UI", 9), fill=T["axe"], tags=("legui",),
                                text="Épuré : bougies seules (indicateurs cochés gardés)")
            t_ = cv.create_text(cv.bbox(it)[2] + 10, mh + 10, anchor="w", font=("Segoe UI", 9, "underline"), fill=T["texte"],
                                text="Réafficher les indicateurs (Alt+E)", tags=("legui",))
            cv.tag_bind(t_, "<Button-1>", lambda e: self._g_epure_basculer())
            cv.tag_bind(t_, "<Enter>", lambda e: cv.config(cursor="hand2"))
            cv.tag_bind(t_, "<Leave>", lambda e: cv.config(cursor="crosshair"))
            return
        if self.cfg["g_leg_v102"].get():
            self._g_legende_v102(cv, tout, i1, mg, mh, T, erreurs)
            return
        coches = [n for n, v in self.g_ind_vars.items() if v.get()]
        masques = self._g_masques()
        closes = [x["c"] for x in tout]
        k = max(0, min(len(tout) - 1, i1 - 1))
        couleurs = {"SMA 50": T["or"] if THEME[0] == "Héliotrope" else "#2962ff", "SMA 200": T["sma200"], "RSI 14 + moyenne": "#7e57c2",
                    "Bandes de Bollinger": BB_COULEUR}
        valeurs = {}
        if "SMA 50" in coches:
            valeurs["SMA 50"] = _sma(closes, 50)[k]
        if "SMA 200" in coches:
            valeurs["SMA 200"] = _sma(closes, 200)[k]
        if "RSI 14 + moyenne" in coches:
            valeurs["RSI 14 + moyenne"] = rsi(closes, 14)[k]
        if "Bandes de Bollinger" in coches:
            valeurs["Bandes de Bollinger"] = bollinger(closes, *bollinger_param(self.cfg["bb_param"].get()))[1][k]
        y = mh + 10
        for nom in coches:
            cache = nom in masques
            v = valeurs.get(nom)
            txt = nom + ("   %s" % (("%.*f" % (decimales_prix(v), v)) if v < 1000 else self._prix_fr(v, 2)) if v is not None else "")
            it = cv.create_text(mg + 10, y, anchor="w", text=txt, font=("Segoe UI", 9),
                                fill=T["axe"] if cache else couleurs.get(nom, T["texte"]), tags=("legui",))
            x = cv.bbox(it)[2] + 8
            actions = [("👁" if not cache else "◌", lambda n=nom: self._g_ind_masquer(n), "Masquer" if not cache else "Afficher")]
            if nom in self.REGLAGES_INDIC:
                actions.append(("⚙", getattr(self, self.REGLAGES_INDIC[nom]), "Réglages"))
            actions.append(("✕", lambda n=nom: self._g_ind_retirer(n), "Retirer"))
            for sym, action, _bulle in actions:
                t_ = cv.create_text(x, y, anchor="w", text=sym, fill=T["axe"], font=("Segoe UI Symbol", 9), tags=("legui",))
                cv.tag_bind(t_, "<Button-1>", lambda e, a=action: a())
                cv.tag_bind(t_, "<Enter>", lambda e: cv.config(cursor="hand2"))
                cv.tag_bind(t_, "<Leave>", lambda e: cv.config(cursor="crosshair"))
                x = cv.bbox(t_)[2] + 6
            fond = cv.create_rectangle(mg + 6, y - 9, x, y + 9, fill=T["fond"], outline="", tags=("legui",))
            cv.tag_lower(fond, it)
            y += 19
        for err in erreurs:
            cv.create_text(mg + 10, y, anchor="w", text=err, fill="#f23645", font=("Segoe UI", 8))
            y += 15

    def _g_legende_v102(self, cv, tout, i1, mg, mh, T, erreurs):
        coches = [n for n, v in self.g_ind_vars.items() if v.get()]
        masques = self._g_masques()
        closes = [x["c"] for x in tout]
        k = max(0, min(len(tout) - 1, i1 - 1))
        couleurs = {"SMA 50": T["or"] if THEME[0] == "Héliotrope" else "#2962ff", "SMA 200": T["sma200"], "RSI 14 + moyenne": "#7e57c2",
                    "Bandes de Bollinger": BB_COULEUR}
        valeurs = {}
        if "SMA 50" in coches:
            valeurs["SMA 50"] = _sma(closes, 50)[k]
        if "SMA 200" in coches:
            valeurs["SMA 200"] = _sma(closes, 200)[k]
        if "RSI 14 + moyenne" in coches:
            valeurs["RSI 14 + moyenne"] = rsi(closes, 14)[k]
        if "Bandes de Bollinger" in coches:
            valeurs["Bandes de Bollinger"] = bollinger(closes, *bollinger_param(self.cfg["bb_param"].get()))[1][k]
        fond = T["fond"]
        pan, surv = self._g_mixer(T["texte"], fond, 0.05), self._g_mixer(T["texte"], fond, 0.11)
        px = icone_taille(cv, 14)
        repliee, ouverts = self.cfg["g_leg_repliee"].get(), self.cfg["g_leg_autres"].get()

        def basculer(cle):
            self.cfg[cle].set(not self.cfg[cle].get())
            self.sauver_reglages()
            self._g_dessiner()

        def ligne_indic(nom):
            cache, v = nom in masques, valeurs.get(nom)
            txt = nom + ("   %s" % (("%.*f" % (decimales_prix(v), v)) if v < 1000 else self._prix_fr(v, 2)) if v is not None else "")
            actions = [("oeil_barre" if cache else "oeil", lambda n=nom: self._g_ind_masquer(n))]
            if nom in self.REGLAGES_INDIC:
                actions.append(("reglages", getattr(self, self.REGLAGES_INDIC[nom])))
            actions.append(("croix", lambda n=nom: self._g_ind_retirer(n)))
            return (txt, T["axe"] if cache else couleurs.get(nom, T["texte"]), False, None, None, actions)
        avec = [n for n in coches if n in valeurs]
        autres = [n for n in coches if n not in valeurs]
        lignes = [("Indicateurs · %d" % len(coches), T["texte"], True, "chevron_droite" if repliee else "chevron_bas",
                   lambda: basculer("g_leg_repliee"), [])]
        if not repliee:
            lignes += [ligne_indic(n) for n in avec + (autres if ouverts else [])]
            if autres and ouverts:
                lignes.append(("Regrouper", T["axe"], False, "chevron_haut", lambda: basculer("g_leg_autres"), []))
            elif autres:
                noms = ", ".join(n.split(" (")[0].split(" ")[0] for n in autres[:4]) + ("…" if len(autres) > 4 else "")
                lignes.append(("+ %d   %s" % (len(autres), noms), T["axe"], False, "chevron_bas", lambda: basculer("g_leg_autres"), []))
            if coches:
                lignes.append(("Tout masquer   Alt+E", T["axe"], False, "oeil_barre", self._g_epure_basculer, []))
        self._g_leg_imgs, items = [], []
        y = mh + 12
        for idx, (txt, coul, gras, ic, clic, actions) in enumerate(lignes):
            tag = "legl%d" % idx
            r = cv.create_rectangle(0, 0, 0, 0, fill=pan, outline="", tags=("legui", tag, "legfond"))
            x = mg + 12
            base = []
            if ic:
                img = icone_trait(ic, coul, pan, px)
                if img is not None:
                    self._g_leg_imgs.append(img)
                    base.append((cv.create_image(x, y, anchor="w", image=img, tags=("legui", tag)), ic, coul))
                    x += px + 4
            t_ = cv.create_text(x, y, anchor="w", text=txt, fill=coul, font=("Segoe UI", 9, "bold" if gras else "normal"), tags=("legui", tag))
            x = cv.bbox(t_)[2] + 10
            for icn, action in actions:
                img = icone_trait(icn, T["axe"], surv, px)
                if img is None:
                    continue
                self._g_leg_imgs.append(img)
                a_ = cv.create_image(x, y, anchor="w", image=img, state="hidden", tags=("legui", tag, tag + "a"))
                cv.tag_bind(a_, "<Button-1>", lambda e, f_=action: f_())
                x += px + 5
            items.append((r, tag, y, x, clic, base))
            y += 20
        if not items:
            return
        droite = max(it_[3] for it_ in items) + 4

        def survol(r, tag, base, oui):
            cv.itemconfig(r, fill=surv if oui else pan)
            cv.itemconfig(tag + "a", state="normal" if oui else "hidden")
            for i_, icn, coul in base:
                img = icone_trait(icn, coul, surv if oui else pan, px)
                self._g_leg_imgs.append(img)
                cv.itemconfig(i_, image=img)
            cv.config(cursor="hand2" if oui else "crosshair")
        for r, tag, yy, _x, clic, base in items:
            cv.coords(r, mg + 6, yy - 10, droite, yy + 10)
            cv.tag_bind(tag, "<Enter>", lambda e, r=r, tag=tag, b=base: survol(r, tag, b, True))
            cv.tag_bind(tag, "<Leave>", lambda e, r=r, tag=tag, b=base: survol(r, tag, b, False))
            if clic:
                cv.tag_bind(tag, "<Button-1>", lambda e, c=clic: c())
        self._arrondi(cv, mg + 2, mh + 1, droite + 4, y - 7, 9, fill=pan, outline="", tags=("legui", "legfond"))
        cv.tag_lower("legfond")
        for k_ in cv.find_overlapping(mg + 2, mh + 1, droite + 4, y - 7):
            if cv.type(k_) == "text" and "legui" not in cv.gettags(k_):
                bx_ = cv.bbox(k_)
                if bx_ and bx_[0] <= mg + 80:
                    cv.move(k_, droite + 12 - bx_[0], 0)
        for err in erreurs:
            cv.create_text(mg + 10, y + 4, anchor="w", text=err, fill="#f23645", font=("Segoe UI", 8))
            y += 15

    def _recap_ouvrir_nom(self, nom):
        e = self._espace_nom(nom)
        if e is not None:
            self._g_choisir(e.ind["nom"])
            self.nb.select(self.onglet_graph)

    def _g_symbole_saisi(self):
        txt = self.cfg["g_actif"].get().strip().lower()
        if not txt:
            return
        cands = [e for e in self.espaces.values()
                 if txt in (e.ind["nom"].lower(), e.ind["code"].lower(), str(e.ind.get("yahoo", "")).lower())]
        cands = cands or [e for e in self.espaces.values() if e.ind["nom"].lower().startswith(txt) or e.ind["code"].lower().startswith(txt)]
        cands = cands or [e for e in self.espaces.values() if txt in e.ind["nom"].lower()]
        if cands:
            self._g_choisir(cands[0].ind["nom"])
        elif messagebox.askyesno("Actif", "« %s » n'est pas dans ta liste.\nLe rechercher pour l'ajouter ?" % txt, parent=self):
            self.ajouter_dialogue()

    def _g_choisir(self, nom):
        if self._espace_nom(nom) is None:
            return
        self.cfg["g_actif"].set(nom)
        self.g_nb, self.g_echv, self.g_offv, self.g_decal = None, 1.0, 0.0, (-self.RP_VIDE if self._rp_actif() else 0)
        self._g_en_cours, self._g_dd, self._g_sel = None, None, None
        self._actif_sync(self._espace_nom(nom))
        self._g_dessiner()
        self._g_liste()

    def _g_molette(self, e):


        self._g_zoom((getattr(e, "delta", 0) > 0) or getattr(e, "num", 0) == 4)

    def _g_boucle(self):
        try:
            if self.nb.select() == str(self.onglet_graph):
                self._g_dessiner()
                self._g_liste()
        except Exception as ex:
            journal_erreur("dessin du Graphique", ex)
            self.g_auto_lbl.config(text="⚠ graphique non actualisé (%s)" % type(ex).__name__)
        self.after(3000, self._g_boucle)


    DRAPEAUX = [("Rouge", "#f23645"), ("Bleu", "#2962ff"), ("Vert", "#089981"), ("Orange", "#ff9800"), ("Violet", "#9c27b0"),
                ("Turquoise", "#00acc1"), ("Rose", "#e91e63")]
    GROUPES = (("grp_ind", "INDICES"), ("grp_act", "ACTIONS ET AUTRES"))

    def _g_drapeaux(self):
        try:
            d = json.loads(self.cfg["g_drapeaux"].get() or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def _g_drapeau_img(self, coul):
        cache = self.__dict__.setdefault("_g_drap_imgs", {})
        if coul not in cache:
            img = tk.PhotoImage(width=14, height=14)
            if coul:
                img.put("#5d6b66", to=(2, 1, 3, 13))
                img.put(coul, to=(3, 1, 12, 8))
            cache[coul] = img
        return cache[coul]

    def _g_drap_barre_maj(self):
        f = self.g_drap_barre
        for w in f.winfo_children():
            w.destroy()
        filtre = self.cfg["g_drap_filtre"].get()
        t = ttk.Label(f, text="Tous", cursor="hand2", font=("Segoe UI", 9, "bold" if not filtre else "normal"))
        t.pack(side="left", padx=(2, 8))
        t.bind("<Button-1>", lambda e: self._g_drap_filtrer(""))
        for nom_c, coul in self.DRAPEAUX:
            lab = tk.Label(f, image=self._g_drapeau_img(coul), cursor="hand2", bd=1,
                           relief="solid" if filtre == coul else "flat", bg="#ffffff")
            lab.pack(side="left", padx=2)
            lab.bind("<Button-1>", lambda e, c=coul: self._g_drap_filtrer(c))
            lab.bind("<Enter>", lambda e, n=nom_c: self._g_bulle(e.widget, "N'afficher que les actifs au drapeau %s" % n.lower()))
            lab.bind("<Leave>", lambda e: self._g_bulle(None, ""))

    def _g_drap_filtrer(self, coul):
        self.cfg["g_drap_filtre"].set("" if self.cfg["g_drap_filtre"].get() == coul else coul)
        self._g_drap_barre_maj()
        self._g_liste()

    def _g_drapeau_poser(self, nom, coul):
        d = self._g_drapeaux()
        if coul:
            d[nom] = coul
        else:
            d.pop(nom, None)
        self.cfg["g_drapeaux"].set(json.dumps(d, ensure_ascii=False))
        self._g_liste()

    def _g_liste_choix(self, _e=None):
        sel = self.g_tab.selection()
        if sel and self._espace_nom(sel[0]) is not None and sel[0] != self.cfg["g_actif"].get():
            self._g_choisir(sel[0])

    def _g_liste_menu(self, ev):
        nom = self.g_tab.identify_row(ev.y)
        e = self._espace_nom(nom)
        if e is None:
            return
        m = tk.Menu(self, tearoff=0)
        m.add_command(label=nom, state="disabled")
        sous = tk.Menu(m, tearoff=0)
        for nom_c, coul in self.DRAPEAUX:
            sous.add_command(label="   " + nom_c, image=self._g_drapeau_img(coul), compound="left",
                             command=lambda c=coul: self._g_drapeau_poser(nom, c))
        sous.add_separator()
        sous.add_command(label="   Enlever le drapeau", command=lambda: self._g_drapeau_poser(nom, None))
        m.add_cascade(label="Drapeau", menu=sous)
        m.add_command(label="Ouvrir le Veilleur", command=lambda: self._actif_choisir(e, ouvrir="veille"))
        m.add_separator()
        m.add_command(label="Retirer de la liste", command=lambda: self.retirer_actif(e))
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def _g_groupe(self, e):
        code = str(e.ind.get("yahoo") or "")
        return "grp_ind" if not e.ind.get("perso") or code.startswith("^") else "grp_act"

    def _g_groupe_bascule(self, fermer):
        foc = self.g_tab.focus()
        if foc not in dict(self.GROUPES):
            return
        fermes = {x for x in self.cfg["g_groupes_fermes"].get().split("|") if x}
        fermes = fermes | {foc} if fermer else fermes - {foc}
        self.cfg["g_groupes_fermes"].set("|".join(sorted(fermes)))

    def _g_fiche_bascule(self, init=False):
        if not init:
            self.cfg["g_fiche_vis"].set(not self.cfg["g_fiche_vis"].get())
        vis = self.cfg["g_fiche_vis"].get()
        self.g_fiche_btn.config(text=("▾ Fiche de l'actif" if vis else "▸ Fiche de l'actif"))
        if vis:
            self.g_fiche.pack(fill="both", expand=True, pady=(2, 0))
        else:
            self.g_fiche.pack_forget()

    def _g_liste(self):
        sel = self.cfg["g_actif"].get()
        lignes = {l["nom"]: l for l in self._recap_lignes()}
        drap, filtre = self._g_drapeaux(), self.cfg["g_drap_filtre"].get()
        fermes = {x for x in self.cfg["g_groupes_fermes"].get().split("|") if x}
        self.g_tab.delete(*self.g_tab.get_children())
        for gid, titre in self.GROUPES:
            membres = [e for e in self.espaces.values() if self._g_groupe(e) == gid and (not filtre or drap.get(e.ind["nom"]) == filtre)]
            if not membres:
                continue
            self.g_tab.insert("", "end", iid=gid, text=titre, open=gid not in fermes, tags=("groupe",))
            for e in membres:
                l = lignes.get(e.ind["nom"], {})
                prix = l.get("prix")
                tags = (() if l.get("var") is None else ("hausse",) if l["var"] >= 0 else ("baisse",)) + (("actif",) if e.ind["nom"] == sel else ())
                f = (lambda v: self._prix_fr(v, max(3 if v < 10 else 2, decimales_prix(v))))
                self.g_tab.insert(gid, "end", iid=e.ind["nom"], tags=tags, image=self._g_drapeau_img(drap.get(e.ind["nom"])),
                                  text=" " + e.ind["nom"] + ("  ●" if e.w_actif else ""), values=(
                                      f(prix) if prix else "—", ("%+.*f" % (decimales_prix(prix), l["var"])).replace(".", ",") if l.get("var") is not None else "",
                                      ("%+.2f %%" % l["varp"]).replace(".", ",") if l.get("varp") is not None else ""))
        if self.g_tab.exists(sel):
            self.g_tab.selection_set(sel)
        self._g_fiche(lignes.get(sel, {}))
        self._g_liste_maj_heure()

    def _g_liste_maj_heure(self):
        lab = getattr(self, "g_liste_maj", None)
        if lab is None:
            return
        heures = [l["t"] for l in self._recap_lignes() if l.get("t")]
        if not heures:
            lab.config(text="Cours : en attente de la 1re lecture", foreground="#5d6b66")
            return
        t = max(heures)
        age = (dt.datetime.now() - t).total_seconds()
        txt = "Cours mis à jour à %s" % t.strftime("%H:%M:%S")
        if age >= 120:
            txt += "  (il y a %s)" % duree_lisible(dt.timedelta(seconds=age))
        lab.config(text=txt, foreground="#9a5b00" if age >= 120 else "#5d6b66")

    def _g_ouvert(self, e):
        now = dt.datetime.now()
        if now.weekday() >= 5:
            return False
        code = e.ind.get("yahoo", "")
        us = e.ind["code"] in ("DJ", "NAS100") or ("." not in code and not code.startswith("^"))
        if us:
            debut, fin = heure_paris_de_ny(now.date(), NY_OUVERTURE), heure_paris_de_ny(now.date(), NY_CLOTURE)
        else:
            debut, fin = SEANCE_EUROPE
        return debut <= now.time() <= fin

    def _g_fiche(self, l):
        cv = self.g_fiche
        cv.delete("all")
        e = self._espace_nom(self.cfg["g_actif"].get())
        if e is None:
            return
        W = max(cv.winfo_width(), 260)
        cv.create_text(10, 10, text=e.ind["nom"], anchor="nw", font=("Segoe UI", 12, "bold"), fill="#131722")
        cv.create_text(10, 32, text="%s · %s" % (e.ind.get("yahoo", ""), source_lib(e.ind.get("aid"))),
                       anchor="nw", font=("Segoe UI", 8), fill="#6a6d78")
        prix = l.get("prix")
        if prix is None:
            cv.create_text(10, 60, text="en attente de cours", anchor="nw", fill="#6a6d78")
            return
        coul = "#089981" if (l.get("var") or 0) >= 0 else "#f23645"
        dec = decimales_prix(prix)
        cv.create_text(10, 52, text="%.*f" % (dec, prix), anchor="nw", font=("Segoe UI", 22, "bold"), fill="#131722")
        if l.get("var") is not None:
            cv.create_text(12, 90, text="%+.*f  (%+.2f%%)" % (dec, l["var"], l["varp"]), anchor="nw", font=("Segoe UI", 11, "bold"), fill=coul)
        ouvert = self._g_ouvert(e)
        cv.create_oval(10, 118, 18, 126, fill="#089981" if ouvert else "#9598a1", outline="")
        cv.create_text(24, 122, text="Marché ouvert" if ouvert else "Marché fermé", anchor="w", font=("Segoe UI", 9),
                       fill="#089981" if ouvert else "#6a6d78")
        if l.get("t"):
            cv.create_text(W - 10, 122, text="cours de %s" % l["t"].strftime("%H:%M:%S"), anchor="e", font=("Segoe UI", 9), fill="#6a6d78")

        def plage(y, titre, bas, haut, val):
            cv.create_text(W / 2, y, text=titre, font=("Segoe UI", 8), fill="#6a6d78")
            cv.create_text(10, y, text="%.*f" % (dec, bas), anchor="w", font=("Segoe UI", 9), fill="#131722")
            cv.create_text(W - 10, y, text="%.*f" % (dec, haut), anchor="e", font=("Segoe UI", 9), fill="#131722")
            cv.create_line(10, y + 14, W - 10, y + 14, fill="#e0e3eb", width=4)
            if haut > bas:
                x = 10 + (min(max(val, bas), haut) - bas) / (haut - bas) * (W - 20)
                cv.create_polygon(x, y + 10, x - 5, y + 20, x + 5, y + 20, fill="#131722")
        if l.get("bas") and l.get("haut"):
            plage(148, "PLAGE INTRA-JOUR", l["bas"], l["haut"], prix)
        jours = getattr(e, "_t_jours", None)
        if not jours:
            e._tdb_charger_jours()
        else:
            an = [x for x in jours if x["t"] >= dt.datetime.now() - dt.timedelta(days=365)]
            if an:
                plage(190, "52 SEMAINES", min(x["l"] for x in an), max(x["h"] for x in an), prix)
        ytd = self.r_data.get(e.ind["nom"], {}).get("veille", {}).get("ytd")
        if ytd is not None:
            cv.create_text(10, 230, text="Depuis le 1er janvier : %+.2f %%" % ytd, anchor="nw", font=("Segoe UI", 9, "bold"),
                           fill="#089981" if ytd >= 0 else "#f23645")
        fo = fourchette_attendue(jours, prix) if jours else None
        if fo:
            cv.create_text(10, 254, text="DANS 5 SÉANCES, le cours devrait rester entre :", anchor="nw", font=("Segoe UI", 8), fill="#6a6d78")
            cv.create_text(10, 270, text="%.*f  et  %.*f" % (dec, fo[0], dec, fo[1]), anchor="nw",
                           font=("Segoe UI", 11, "bold"), fill="#7b5ea7")
            cv.create_text(10, 292, text="7 fois sur 10 environ (±%.1f %%). Ne dit pas si ça monte ou baisse." % fo[2], anchor="nw",
                           font=("Segoe UI", 8), fill="#6a6d78")

    def _g_dessiner(self):
        cv = getattr(self, "g_cv", None)
        e = self._espace_nom(self.cfg["g_actif"].get())
        if cv is None:
            return
        if e is None and self.espaces:
            e = next(iter(self.espaces.values()))
            self.cfg["g_actif"].set(e.ind["nom"])
        cv.delete("all")
        self.g_bas.delete("all")
        T = self.TV
        cv.config(bg=T["fond"])
        self.g_bas.config(bg=T["fond"])
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 200)
        mg, md, mh, mb = 4, 78, 26, 20
        for b_ in (getattr(self, "g_barre_ut", None), getattr(self, "g_barre_per", None)):
            if b_:
                b_.rafraichir()
        if e is None:
            return
        ut = self.cfg["g_ut"].get() if self.cfg["g_ut"].get() in UT_GRAPHIQUE else "5m"
        if ut in ("D", "W", "M") and not getattr(e, "_t_jours", None):
            e._tdb_charger_jours()
        rp = self._rp_t()
        tout = e._tdb_bougies(ut) if rp is None else e._tdb_bougies(ut, jusqua=rp)
        if not tout and rp is not None:
            cv.create_text(W / 2, H / 2, fill=T["axe"], font=("Segoe UI", 10),
                           text="Replay : aucune bougie %s connue le %s (historique trop court) — change d'unité ou de départ"
                           % (ut, rp.strftime("%d/%m/%y %H:%M")))
            self._g_geo = None
            self._rp_maj()
            return
        if not tout:
            cv.create_text(W / 2, H / 2, text="%s · %s : en attente de bougies (historique Yahoo ou veille)" % (e.ind["nom"], ut),
                           fill=T["axe"], font=("Segoe UI", 10))
            self._g_geo = None
            return
        per = self.cfg["g_per"].get()
        if self.g_nb:
            nb = self.g_nb
        elif per in PERIODES:
            nb = max(10, sum(1 for x in tout if x["t"] >= tout[-1]["t"] - PERIODES[per]))
        else:
            nb = 150
        decal_brut = int(getattr(self, "g_decal", 0))

        vide = min(max(-decal_brut, 0), max(int(nb * 0.8), nb - 3))
        decal = min(max(decal_brut, 0), max(len(tout) - 3, 0))
        self.g_decal = decal if decal_brut >= 0 else -vide
        i1 = len(tout) - decal
        i0 = max(0, i1 - (nb - vide))
        bars = tout[i0:i1]
        n = len(bars)
        closes = [x["c"] for x in tout]
        courbes = []
        if self._g_actif("SMA 50"):
            courbes.append((_sma(closes, 50)[i0:i1], T["or"] if THEME[0] == "Héliotrope" else "#2962ff", 2 if THEME[0] == "Héliotrope" else 1))
        if self._g_actif("SMA 200"):
            courbes.append((_sma(closes, 200)[i0:i1], T["sma200"], 3))
        bb_bande = None
        if self._g_actif("Bandes de Bollinger"):
            n_bb, m_bb = bollinger_param(self.cfg["bb_param"].get())
            bas_bb, mil_bb, haut_bb = bollinger(closes, n_bb, m_bb)
            bb_bande = (haut_bb[i0:i1], bas_bb[i0:i1])
            courbes += [(haut_bb[i0:i1], BB_COULEUR, 1), (bas_bb[i0:i1], BB_COULEUR, 1), (mil_bb[i0:i1], BB_COULEUR_MILIEU, 1)]
        bas_panneaux, ext, deco_ext = [], [], []
        for nom, m in (getattr(self, "g_externes", {}) or {}).items():
            if m is None or not self._g_actif(nom):
                continue
            try:
                res = m.calculer(tout)
            except Exception as ex:
                res = []
                ext.append("%s : erreur (%s)" % (nom, str(ex)[:40]))
            if getattr(m, "PANNEAU", "graphique") == "dessous":
                bas_panneaux.append((nom, [dict(c, valeurs=c["valeurs"][i0:i1]) for c in res if "valeurs" in c],
                                     list(getattr(m, "NIVEAUX", [])), getattr(m, "BORNES", None)))
            else:
                for c in res:
                    if "valeurs" in c:
                        courbes.append((c["valeurs"][i0:i1], c.get("couleur", "#9c27b0"), c.get("largeur", 1)))

                    deco_ext += [("z", z) for z in c.get("zones", [])] + [("m", mq) for mq in c.get("marques", [])]
        if self._g_actif("RSI 14 + moyenne"):
            r = rsi(closes, 14)
            bas_panneaux.insert(0, ("RSI 14", [{"valeurs": r[i0:i1], "couleur": "#7e57c2", "largeur": 2},
                                               {"valeurs": _sma(r, 14)[i0:i1], "couleur": "#f7a21b", "largeur": 1}], [70, 30], (0, 100)))
        vals = [x["h"] for x in bars] + [x["l"] for x in bars]
        for v_, _, _ in courbes:
            vals += [x for x in v_ if x is not None]
        lo, hi = min(vals), max(vals)
        marge = max((hi - lo) * 0.05, 1e-6)
        lo, hi = lo - marge, hi + marge
        echv, offv = getattr(self, "g_echv", 1.0), getattr(self, "g_offv", 0.0)
        if echv != 1.0 or offv:
            mid, demi = (lo + hi) / 2 + offv, (hi - lo) / 2 / echv
            lo, hi = mid - demi, mid + demi
        y = lambda v: mh + (hi - v) / max(hi - lo, 1e-9) * (H - mh - mb)

        ell = None
        if self._g_actif("Vagues d'Elliott (15 min)") and ut not in ("D", "W", "M") and rp is None:
            try:
                ell = e._elliott_calc()
            except Exception:
                ell = None
        res_ell = 140 if (ell and ell.get("projection") and not decal) else 30
        pas = (W - mg - md - res_ell) / max(n + vide, 1)
        cx_ = lambda i: mg + 5 + pas * (i + 0.5)

        try:
            seuil = max(float(self.cfg["elliott_seuil"].get().replace(",", ".")), 1) * e._ech() * {"3m": 0.6, "5m": 0.8, "15m": 1, "30m": 1.3,
                                                                                                 "1h": 1.7, "4h": 3, "D": 6, "W": 12, "M": 25}[ut]
        except (ValueError, KeyError):
            seuil = 20 * e._ech()
        zz_ld = None
        try:
            zz_ld = tuple(float(v) for v in self.cfg["zz_param"].get().replace(",", ".").split())[:3]
            zz_ld = (int(zz_ld[0]), zz_ld[1] * (0.01 if e.ind.get("aid") or e._ech() > 0.05 else 0.0001), int(zz_ld[2]))
        except (ValueError, IndexError):
            zz_ld = None
        piv = [(i - i0, pr, ty, lab) for i, pr, ty, lab in structure_marche(tout, seuil, zz_ld) if i0 - 1 <= i < i1] \
            if (self._g_actif("Structure HH/HL/LH/LL") or self._g_actif("Fond de structure")) else []
        if self._g_actif("Fond de structure") and piv:
            jambes = piv + [(n - 1, bars[-1]["c"], "H" if piv[-1][2] == "B" else "B", "")]
            for (a_, pa, ta, _), (b_, pb, tb, _) in zip(jambes, jambes[1:]):
                xa, xb = max(cx_(a_), mg), min(cx_(b_), W - md)
                if xb > xa:
                    if THEME[0] == "Héliotrope":
                        cv.create_rectangle(xa, H - mb - 9, xb, H - mb - 2, fill="#cfe5d9" if pb > pa else "#f0d0cb", outline="")
                    else:
                        cv.create_rectangle(xa, mh, xb, H - mb, fill="#d7f5e9" if pb > pa else "#fde3e3", outline="")
        if THEME[0] == "Héliotrope":
            cv.create_text(W - md - 12, H - mb - 16, text=NOM_LOGICIEL, anchor="se", fill="#efe7d6", font=("Segoe UI", 20, "bold"))

        gr_on = self.cfg["g_grille"].get()
        gr_pas = {"Fine": 25, "Normale": 45, "Large": 80}.get(self.cfg["g_grille_dens"].get(), 45)
        gr_coul = (GRILLE_COUL_THEME if THEME[0] == "Héliotrope" else GRILLE_COUL_CLASSIQUE).get(self.cfg["g_grille_force"].get(), T["grille"])
        gr_tir = (2, 4) if self.cfg["g_grille_style"].get() == "Pointillés" else None
        if gr_on and self.cfg["g_grille_h"].get():
            for v in graduations(lo, hi, max(3, int((H - mh - mb) / gr_pas))):
                cv.create_line(mg, y(v), W - md, y(v), fill=gr_coul, dash=gr_tir)
        if gr_on and self.cfg["g_grille_v"].get() and n:
            pas_v = max(1, int(gr_pas * 1.8 / max(pas, 1)))
            for i in range(0, n, pas_v):
                cv.create_line(cx_(i), mh, cx_(i), H - mb, fill=gr_coul, dash=gr_tir)
        dec_axe = decimales_axe(lo, hi)
        for v in graduations(lo, hi, max(4, int((H - mh - mb) / 45))):
            cv.create_text(W - md + 6, y(v), text="%.*f" % (dec_axe, v), anchor="w", fill=T["axe"], font=("Segoe UI", 8))
        cv.create_line(W - md, 0, W - md, H - mb, fill=T["bord"])
        etiq = max(1, int(80 / max(pas, 1)))
        for i in range(0, n, etiq):
            t = bars[i]["t"]
            txt = t.strftime("%m/%y") if ut == "M" else t.strftime("%d/%m") if ut in ("D", "W") or (i and t.date() != bars[i - etiq]["t"].date()) \
                else t.strftime("%H:%M")
            cv.create_text(cx_(i), H - mb / 2, text=txt, fill=T["axe"], font=("Segoe UI", 8))
        if self._g_actif("Pivots du jour") and ut not in ("D", "W", "M") and rp is None:
            try:
                pv = pivots_classiques(*(float(e.w_vars[k].get().replace(",", ".")) for k in ("hveille", "bveille", "veille")))
                for k_ in ("S2", "S1", "P", "R1", "R2"):
                    if lo <= pv[k_] <= hi:
                        cv.create_line(mg, y(pv[k_]), W - md, y(pv[k_]), fill="#9598a1", dash=(2, 4))
                        cv.create_text(mg + 4, y(pv[k_]) - 7, text="Pivot %s  %.0f" % (k_, pv[k_]), anchor="w", fill="#9598a1",
                                       font=("Segoe UI", 8))
            except (ValueError, KeyError):
                pass
        self._g_geo = {"mg": mg, "md": md, "mh": mh, "mb": mb, "W": W, "H": H, "pas": pas, "lo": lo, "hi": hi, "bars": bars, "ut": ut, "nom": e.ind["nom"],
                       "nb": nb}
        self.after_idle(self._g_mesure_tracer)
        self.after_idle(self._g_apres_trace)
        self._g_tracer_dessins(cv, e, y, "zone")
        if bb_bande:
            fond_bb = self._g_mixer(BB_COULEUR, T["fond"], BB_FOND_PART)
            troncon = []
            for i, (h_, b_) in enumerate(list(zip(*bb_bande)) + [(None, None)]):
                if h_ is None or b_ is None:
                    if len(troncon) >= 2:
                        cv.create_polygon(*[c for i_, h2, _b in troncon for c in (cx_(i_), y(h2))],
                                          *[c for i_, _h, b2 in reversed(troncon) for c in (cx_(i_), y(b2))],
                                          fill=fond_bb, outline="", tags=("bb_fond",))
                    troncon = []
                    continue
                troncon.append((i, h_, b_))
        self._dessiner_serie(cv, bars, cx_, y, pas, H - mb, self.cfg["g_type"].get())
        trous = trous_intraday(bars, UT_MINUTES.get(ut))
        if len(trous) > TROUS_PEU_LIQUIDE * max(len(bars), 1):


            cv.create_text(W - md - 8, H - mb - 6, anchor="se", fill="#9a5b00", font=("Segoe UI", 8),
                           text="Peu d'échanges : %d période%s sans transaction (pas de bougie), non marquées une à une" % (
                               len(trous), "s" if len(trous) > 1 else ""))
            trous = []
        for i, manque in trous:
            xg = (cx_(i - 1) + cx_(i)) / 2
            if mg < xg < W - md:
                cv.create_line(xg, mh, xg, H - mb, fill="#9a5b00", dash=(1, 3))
                cv.create_text(xg, mh + 4, anchor="n", fill="#9a5b00", font=("Segoe UI", 7),
                               text="%d min\nmanquantes" % manque)
        if bars and lo <= bars[-1]["c"] <= hi:
            dp = bars[-1]["c"]
            cp = T["hausse"] if bars[-1]["c"] >= bars[-1]["o"] else T["baisse"]
            cv.create_line(mg, y(dp), W - md, y(dp), fill=cp, dash=(2, 3))
            cv.create_rectangle(W - md + 1, y(dp) - 8, W - 1, y(dp) + 8, fill=cp, outline="")
            cv.create_text(W - md + 5, y(dp), text="%.*f" % (decimales_axe(lo, hi) if hi - lo > 40 else max(decimales_axe(lo, hi), decimales_prix(dp)), dp), anchor="w",
                           fill="#ffffff", font=("Segoe UI", 8, "bold"))
        fo = fourchette_attendue(getattr(e, "_t_jours", None), bars[-1]["c"]) if bars else None
        if fo:
            for niv, nom_, coin in ((fo[1], "HAUT", "n"), (fo[0], "BAS", "s")):
                if lo <= niv <= hi:
                    cv.create_line(mg, y(niv), W - md, y(niv), fill="#7b5ea7", dash=(6, 4), width=2)
                    cv.create_text(mg + 8, y(niv) + (-9 if coin == "n" else 9), anchor="w", fill="#7b5ea7", font=("Segoe UI", 8, "bold"),
                                   text="%s probable dans 5 séances : %.0f" % (nom_, niv))
                else:
                    haut_ = niv > hi
                    cv.create_text(mg + 8, y(hi) + 12 if haut_ else y(lo) - 10, anchor="w", fill="#7b5ea7", font=("Segoe UI", 8, "bold"),
                                   text="%s %s probable dans 5 séances : %.0f (hors du cadre)" % ("▲" if haut_ else "▼", nom_, niv))
        self._g_tracer_alertes(cv, e.ind["nom"], y, lo, hi, mg, W - md)
        self._g_tracer_dessins(cv, e, y, "ligne")
        for v_, coul, larg in courbes:
            pts = []
            for i, x in enumerate(v_):
                if x is None:
                    if len(pts) >= 4:
                        cv.create_line(*pts, fill=coul, width=larg)
                    pts = []
                    continue
                pts += [cx_(i), y(x)]
            if len(pts) >= 4:
                cv.create_line(*pts, fill=coul, width=larg, smooth=False)
        self._g_tracer_deco_ext(cv, deco_ext, i0, i1, cx_, y, lo, hi, mg, W - md, mh, H - mb)
        if self._g_actif("Structure HH/HL/LH/LL") and piv and THEME[0] == "Héliotrope":

            for (a_, pa, ta, _), (b_, pb, tb, _) in zip(piv, piv[1:]):
                cv.create_line(cx_(a_), y(pa), cx_(b_), y(pb), fill=T["hausse"] if pb > pa else T["baisse"], width=1.5, dash=(5, 3))
            for i, pr, ty, lab in piv:
                if i < 0:
                    continue
                x_, y_ = cx_(i), y(pr)
                c_ = T["accent"] if ty == "H" else T["or"]
                yb = y_ - 17 if ty == "H" else y_ + 17
                cv.create_oval(x_ - 12, yb - 12, x_ + 12, yb + 12, fill=T["fond"], outline=c_, width=2)
                cv.create_text(x_, yb, text=LIB_STRUCT.get(lab, lab), fill=c_ if ty == "H" else "#9a7414", font=("Segoe UI", 8, "bold"))
        elif self._g_actif("Structure HH/HL/LH/LL") and piv:
            for (a_, pa, ta, _), (b_, pb, tb, _) in zip(piv, piv[1:]):
                cv.create_line(cx_(a_), y(pa), cx_(b_), y(pb), fill="#22c55e" if pb > pa else "#ef4444", width=2)
            for i, pr, ty, lab in piv:
                if i < 0:
                    continue
                x_, y_ = cx_(i), y(pr)
                haut_ = ty == "H"
                fond = "#f05252" if lab in ("HH", "LH") else "#26c281"
                yb = y_ - 22 if haut_ else y_ + 22
                cv.create_rectangle(x_ - 15, yb - 9, x_ + 15, yb + 9, fill=fond, outline="")
                cv.create_polygon(x_ - 5, yb + (9 if haut_ else -9), x_ + 5, yb + (9 if haut_ else -9), x_, y_ + (-3 if haut_ else 3), fill=fond)
                cv.create_text(x_, yb, text=lab, fill="#ffffff", font=("Segoe UI", 8, "bold"))

        if not ell and rp is None and self._g_actif("Vagues d'Elliott (15 min)"):
            cv.create_text(W - md - 6, H - mb - 20, anchor="se", fill="#8a5a00", font=("Segoe UI", 8),
                           text="Elliott : affiché en intraday seulement (3 min … 4 h)" if ut in ("D", "W", "M")
                           else "Elliott 15 min : pas de comptage valide pour l'instant (structure en cours)")
        if ell:
            ce = "#8a5a00"
            prec = None
            for pt, lab in ell.get("points", []):
                if pt[1] < bars[0]["t"] or pt[1] > bars[-1]["t"] + dt.timedelta(minutes=15):
                    prec = None
                    continue
                i = min(range(n), key=lambda k: abs((bars[k]["t"] - pt[1]).total_seconds()))
                cx, cy = cx_(i), y(pt[0])
                if prec:
                    cv.create_line(prec[0], prec[1], cx, cy, fill=ce, width=1, dash=(3, 2))
                prec = (cx, cy)
                if lab:
                    cv.create_text(cx, cy - 10 if pt[2] == "H" else cy + 10, text=lab, fill=ce, font=("Segoe UI", 9, "bold"))
            if ell.get("projection") and prec and not decal:
                x_, y_ = cx_(n - 1), prec[1]
                pas_p = (res_ell - 22) / (len(ell["projection"]) + 0.5)
                for k_, (lab_, v_) in enumerate(ell["projection"], 1):
                    nx, ny = cx_(n - 1) + pas * 0.5 + pas_p * k_, y(min(max(v_, lo), hi))
                    cv.create_line(x_, y_, nx, ny, fill=ce, width=2, dash=(6, 3), arrow="last" if k_ == len(ell["projection"]) else None)
                    hors = " ↑ hors écran" if v_ > hi else " ↓ hors écran" if v_ < lo else ""
                    dessus = (k_ % 2 == 1) == (ell.get("sens_suite") == "hausse")
                    if v_ > hi or v_ < lo:
                        dessus = v_ < lo

                    cv.create_text(nx, ny - 8 if dessus else ny + 8, anchor="s" if dessus else "n", justify="center",
                                   text="cible %s ?\n%s%s" % (lab_, self._prix_fr(v_, 0), hors), fill=ce, font=("Segoe UI", 8, "bold"))
                    x_, y_ = nx, ny
            projetes = [v_ for _, v_ in (ell.get("projection") or [])] if not decal else []
            for v_, txt_ in ell.get("cibles", []):
                if lo <= v_ <= hi:
                    cv.create_line(mg, y(v_), W - md, y(v_), fill=ce, dash=(1, 3))
                    if any(abs(v_ - p_) < 0.5 for p_ in projetes):
                        continue

                    cv.create_text(mg + 4, y(v_) - 7, text="Elliott : %s  %s" % (txt_, self._prix_fr(v_, 0)), anchor="w", fill=ce,
                                   font=("Segoe UI", 8))
            if ell.get("titre"):
                cv.create_text(W - md - 6, H - mb - 20, text="Elliott 15 min (indicatif) : %s" % ell["titre"], anchor="se", fill=ce, font=("Segoe UI", 8))
        self._g_jauge_cadre = None
        if self._g_actif("Jauge d'alignement (6 signaux)") and rp is None:
            try:
                self._g_alignement(cv, e, tout, i0, i1, cx_, y, W, md, mh, T, ut)
            except Exception as ex_:
                cv.create_text(W - md - 10, mh + 6, text="Jauge d'alignement : erreur (%s)" % str(ex_)[:60], anchor="ne", fill="#c62828", font=("Segoe UI", 8))
        jb, mb_ = self._g_jauge_cadre, cv.bbox("mi_pastille")
        if jb and mb_ and mb_[2] > jb[0] and mb_[1] < jb[3]:
            cv.move("mi_pastille", 0, jb[3] + 8 - mb_[1])
        cv.tag_raise("mi_pastille")
        if echv != 1.0 or offv:
            self._axes_reecrire(cv, T, W, H, mg, md, mh, mb, lo, hi, bars, ut, cx_, pas)
        dern = tout[-1]
        cp = T["hausse"] if dern["c"] >= dern["o"] else T["baisse"]
        if THEME[0] == "Héliotrope":
            cp = T["or"]
        if lo <= dern["c"] <= hi:
            yp = y(dern["c"])
            cv.create_line(mg, yp, W - md, yp, fill=cp, dash=(2, 3))
            cv.create_rectangle(W - md + 1, yp - 9, W - 1, yp + 9, fill=cp, outline="")
            cv.create_text(W - md + 5, yp, text=("%.1f" % dern["c"]) if dern["c"] > 100 else ("%.*f" % (max(3, decimales_prix(dern["c"])), dern["c"])), anchor="w",
                           fill="white", font=("Segoe UI", 8, "bold"))
        self._g_legende_indic(cv, tout, i1, mg, mh, T, ext)
        self._g_geo = {"mg": mg, "md": md, "mh": mh, "mb": mb, "W": W, "H": H, "pas": pas, "lo": lo, "hi": hi, "bars": bars, "ut": ut, "nom": e.ind["nom"],
                       "nb": nb}
        self.after_idle(self._g_mesure_tracer)
        self.after_idle(self._g_apres_trace)
        manuel = echv != 1.0 or offv
        cv.create_rectangle(W - md + 4, H - mb + 2, W - md + 24, H - 2, fill=T["or"] if manuel else T["fond"], outline=T["bord"])
        cv.create_text(W - md + 14, H - mb / 2 + 1, text="A", fill=T["texte"], font=("Segoe UI", 8, "bold"))
        if decal:
            cv.create_text(W - md - 8, H - mb - 6, text="◀ %d bougies en arrière — double-clic sur l'axe du temps = direct" % decal,
                           anchor="se", fill=T["axe"], font=("Segoe UI", 8))
        self._rp_tracer(cv, y, lo, hi, W, H, mg, md, mb)
        self._g_legende(bars[-1])
        self._g_panneaux(bas_panneaux, n, cx_)

    def _axes_reecrire(self, cv, T, W, H, mg, md, mh, mb, lo, hi, bars, ut, cx_, pas):
        for r_ in ((0, 0, W, mh), (0, H - mb, W, H), (W - md, 0, W, H)):
            cv.create_rectangle(*r_, fill=T["fond"], outline="")
        cv.create_line(W - md, 0, W - md, H - mb, fill=T["bord"])
        cv.create_line(mg, H - mb, W - md, H - mb, fill=T["bord"])
        for v in graduations(lo, hi, max(4, int((H - mh - mb) / 45))):
            cv.create_text(W - md + 6, mh + (hi - v) / max(hi - lo, 1e-9) * (H - mh - mb), text="%.*f" % (decimales_axe(lo, hi), v),
                           anchor="w", fill=T["axe"], font=("Segoe UI", 8))
        n = len(bars)
        etiq = max(1, int(80 / max(pas, 1)))
        for i in range(0, n, etiq):
            t = bars[i]["t"]
            txt = t.strftime("%m/%y") if ut == "M" else t.strftime("%d/%m") if ut in ("D", "W") or (i and t.date() != bars[i - etiq]["t"].date()) \
                else t.strftime("%H:%M")
            cv.create_text(cx_(i), H - mb / 2, text=txt, fill=T["axe"], font=("Segoe UI", 8))

    def _g_panneaux(self, panneaux, n, cx_):
        cv = self.g_bas
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 60)
        md = 78
        if not panneaux:
            cv.create_text(W / 2, H / 2, text="Aucun indicateur en panneau (RSI, MACD… : menu ƒx Indicateurs)", fill="#9598a1", font=("Segoe UI", 9))
            return
        hb = H / len(panneaux)
        for k, pan in enumerate(panneaux):
            nom, series = pan[0], pan[1]
            niveaux = pan[2] if len(pan) > 2 else []
            borne = pan[3] if len(pan) > 3 else None
            y0, y1 = k * hb + 4, (k + 1) * hb - 4
            vals = [v for c in series for v in c["valeurs"] if v is not None] + list(niveaux)
            if borne:
                lo, hi = borne
            elif vals:
                lo, hi = min(vals), max(vals)
            else:
                continue
            if hi - lo < 1e-9:
                hi = lo + 1
            Y = lambda v: y0 + (hi - v) / (hi - lo) * (y1 - y0)
            if k:
                cv.create_line(0, y0 - 4, W, y0 - 4, fill="#e0e3eb")
            cv.create_line(W - md, y0, W - md, y1, fill="#e0e3eb")
            for nv in niveaux:
                cv.create_line(4, Y(nv), W - md, Y(nv), fill="#b2b5be", dash=(3, 3))
                cv.create_text(W - md + 5, Y(nv), text="%g" % nv, anchor="w", fill="#787b86", font=("Segoe UI", 7))
            dernier = None
            for c in series:
                cl = c.get("couleurs") if isinstance(c.get("couleurs"), list) else None
                coul_i = lambda i, defaut: (cl[i] if cl and i < len(cl) and isinstance(cl[i], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", cl[i]) else defaut)
                if c.get("style") == "histogramme":
                    zero = Y(0) if lo <= 0 <= hi else y1
                    for i, v in enumerate(c["valeurs"]):
                        if v is not None:
                            cv.create_line(cx_(i), zero, cx_(i), Y(v), fill=coul_i(i, "#26a69a" if v >= 0 else "#ef5350"), width=max(1, int(W / max(n, 1) * 0.5)))
                    continue
                if c.get("style") == "points":
                    r_ = max(1.5, min(3, W / max(n, 1) * 0.3))
                    for i, v in enumerate(c["valeurs"]):
                        if v is not None:
                            cv.create_oval(cx_(i) - r_, Y(v) - r_, cx_(i) + r_, Y(v) + r_, fill=coul_i(i, "#2962ff"), outline="")
                    continue
                pts = []
                for i, v in enumerate(c["valeurs"]):
                    if v is not None:
                        pts += [cx_(i), Y(v)]
                        dernier = v if dernier is None or c is series[0] else dernier
                if len(pts) >= 4:
                    cv.create_line(*pts, fill=c.get("couleur", "#7e57c2"), width=c.get("largeur", 1))
            vs = [v for v in series[0]["valeurs"] if v is not None] if series else []
            cv.create_text(8, y0 + 2, text="%s  %s" % (nom, ("%.2f" % vs[-1]) if vs else ""), anchor="nw", fill="#131722", font=("Segoe UI", 8, "bold"))


    def _g_x_vers_t(self, x):
        geo = self._g_geo
        bars, pas = geo["bars"], geo["pas"]
        i = (x - geo["mg"] - 5) / pas - 0.5
        pas_t = (bars[-1]["t"] - bars[-2]["t"]) if len(bars) > 1 else dt.timedelta(minutes=5)
        if i <= 0:
            return bars[0]["t"] + pas_t * i
        if i >= len(bars) - 1:
            return bars[-1]["t"] + pas_t * (i - len(bars) + 1)
        k = int(math.floor(i))
        return bars[k]["t"] + (bars[k + 1]["t"] - bars[k]["t"]) * (i - k)

    def _g_t_vers_x(self, t):
        import bisect
        geo = self._g_geo
        bars, pas = geo["bars"], geo["pas"]
        if geo.get("_ts") is None or geo.get("_ts_n") != id(bars):
            geo["_ts"], geo["_ts_n"] = [b_["t"] for b_ in bars], id(bars)
        return geo["mg"] + 5 + pas * (indice_barre(geo["_ts"], t) + 0.5)

    def _g_y_vers_p(self, yy):
        geo = self._g_geo
        return geo["hi"] - (yy - geo["mh"]) / max(geo["H"] - geo["mh"] - geo["mb"], 1) * (geo["hi"] - geo["lo"])

    def _g_p_vers_y(self, p):
        geo = self._g_geo
        return geo["mh"] + (geo["hi"] - p) / max(geo["hi"] - geo["lo"], 1e-9) * (geo["H"] - geo["mh"] - geo["mb"])

    def _g_point(self, x, yy):
        geo = self._g_geo
        if getattr(self, "g_aimant", None) is not None and self.g_aimant.get() and geo["bars"]:
            bars = geo["bars"]
            i = int(round((x - geo["mg"] - 5) / geo["pas"] - 0.5))
            if 0 <= i < len(bars):
                b = bars[i]
                p = min((b["o"], b["h"], b["l"], b["c"]), key=lambda v: abs(self._g_p_vers_y(v) - yy))
                if abs(self._g_p_vers_y(p) - yy) <= 30:
                    return b["t"], p
                return b["t"], self._g_y_vers_p(yy)
        return self._g_x_vers_t(x), self._g_y_vers_p(yy)

    def _g_zone(self, ev):
        geo = getattr(self, "_g_geo", None)
        if not geo:
            return None
        if ev.x > geo["W"] - geo["md"] and ev.y > geo["H"] - geo["mb"]:
            return "auto"
        if ev.x > geo["W"] - geo["md"]:
            return "prix"
        if ev.y > geo["H"] - geo["mb"]:
            return "temps"
        return "graphique"

    def _g_auto(self):
        self.g_echv, self.g_offv = 1.0, 0.0
        self._g_dessiner()


    OUTILS_DESSIN = {"— Horizontale": ("h", 1), "→ Rayon": ("rh", 1), "│ Verticale": ("v", 1), "╱ Tendance": ("o", 2),
                     "▭ Zone": ("z", 2), "Fibo": ("f", 2),

                     "Position longue": ("pl", 2), "Position courte": ("pc", 2), "Plage de prix": ("pp", 2), "Plage de dates": ("pd", 2),

                     "Extension de Fibonacci": ("fe", 3), "Canal de Fibonacci": ("fk", 3), "Fuseau horaire de Fibonacci": ("fz", 2),
                     "Éventail de Fibonacci": ("fv", 2), "Boîte de Gann": ("gb", 2), "Éventail de Gann": ("gf", 2),

                     "Flèche": ("fl", 2), "Marqueur fléché": ("fm", 2), "Flèche vers le haut": ("fh", 1), "Flèche vers le bas": ("fb", 1),
                     "Cercle": ("ce", 2), "Ellipse": ("el", 2), "Triangle": ("tr", 3),
                     "Texte": ("tx", 1), "Note": ("no", 1), "Étiquette de prix": ("ep", 1), "Drapeau": ("dr", 1),

                     "Motif XABCD": ("mx", 5), "Motif ABCD": ("ma", 4), "Tête et épaules": ("te", 7),
                     "Elliott impulsion": ("ei", 6), "Elliott correction": ("ec", 4),
                     "Lignes cycliques": ("cl", 2), "Cycles de temps": ("ct", 2), "Ligne sinusoïdale": ("si", 2)}
    ICONES_OUTILS = {"↖": "↖", "— Horizontale": "—", "→ Rayon": "⟶", "│ Verticale": "│", "╱ Tendance": "╱", "▭ Zone": "▭", "Fibo": "ϕ", "Mesurer": "📏",
                     "Position longue": "⇡", "Position courte": "⇣", "Plage de prix": "↕", "Plage de dates": "↔",
                     "Extension de Fibonacci": "⇗", "Canal de Fibonacci": "▱", "Fuseau horaire de Fibonacci": "┆",
                     "Éventail de Fibonacci": "⋰", "Boîte de Gann": "⊞", "Éventail de Gann": "∠",
                     "Flèche": "↗", "Marqueur fléché": "➚", "Flèche vers le haut": "⇧", "Flèche vers le bas": "⇩", "Cercle": "○",
                     "Ellipse": "⬭", "Triangle": "△", "Texte": "T", "Note": "✎", "Étiquette de prix": "⌂", "Drapeau": "⚑",
                     "Motif XABCD": "W", "Motif ABCD": "N", "Tête et épaules": "⋀", "Elliott impulsion": "5", "Elliott correction": "C",
                     "Lignes cycliques": "┊", "Cycles de temps": "◠", "Ligne sinusoïdale": "∿"}
    NOMS_OUTILS = {"↖": "Sélection", "— Horizontale": "Ligne horizontale", "→ Rayon": "Rayon horizontal", "│ Verticale": "Ligne verticale",
                   "╱ Tendance": "Ligne de tendance", "▭ Zone": "Rectangle (zone)", "Fibo": "Retracement de Fibonacci",
                   "Mesurer": "Plage de date et de prix", "Position longue": "Position longue (achat)",
                   "Position courte": "Position courte (vente)", "Plage de prix": "Plage de prix", "Plage de dates": "Plage de dates",
                   "Extension de Fibonacci": "Extension de Fibonacci", "Canal de Fibonacci": "Canal de Fibonacci",
                   "Fuseau horaire de Fibonacci": "Fuseau horaire de Fibonacci", "Éventail de Fibonacci": "Éventail de Fibonacci",
                   "Boîte de Gann": "Boîte de Gann", "Éventail de Gann": "Éventail de Gann",
                   "Flèche": "Flèche", "Marqueur fléché": "Marqueur fléché", "Flèche vers le haut": "Flèche vers le haut",
                   "Flèche vers le bas": "Flèche vers le bas", "Cercle": "Cercle", "Ellipse": "Ellipse", "Triangle": "Triangle",
                   "Texte": "Texte", "Note": "Note", "Étiquette de prix": "Étiquette de prix", "Drapeau": "Drapeau",
                   "Motif XABCD": "Motif XABCD", "Motif ABCD": "Motif ABCD", "Tête et épaules": "Tête et épaules",
                   "Elliott impulsion": "Vague d'impulsion d'Elliott (1·2·3·4·5)", "Elliott correction": "Vague de correction d'Elliott (A·B·C)",
                   "Lignes cycliques": "Lignes cycliques", "Cycles de temps": "Cycles de temps", "Ligne sinusoïdale": "Ligne sinusoïdale"}
    BULLES_OUTILS = {"↖": "Sélection : déplacer, régler ou supprimer un dessin", "— Horizontale": "Ligne horizontale",
                     "→ Rayon": "Rayon horizontal (vers la droite)", "│ Verticale": "Ligne verticale", "╱ Tendance": "Ligne de tendance",
                     "▭ Zone": "Zone (rectangle)", "Fibo": "Retracements de Fibonacci",
                     "Mesurer": "Plage de date et de prix : écart en points et en %, barres et durée\nRaccourci : Maj + clic sur le graphique",
                     "Position longue": "Position longue : clic sur l'entrée, glisser jusqu'à l'objectif\n(stop symétrique, réglable par sa poignée)",
                     "Position courte": "Position courte : clic sur l'entrée, glisser jusqu'à l'objectif\n(stop symétrique, réglable par sa poignée)",
                     "Plage de prix": "Plage de prix : écart en points et en % entre deux prix",
                     "Plage de dates": "Plage de dates : nombre de barres et durée entre deux instants",
                     "Extension de Fibonacci": "Extension de Fibonacci (3 clics) : début et fin du mouvement (A, B),\n"
                                               "puis le point de départ de l'extension (C) ; niveaux 0,618 … 2,618",
                     "Canal de Fibonacci": "Canal de Fibonacci (3 clics) : deux points de la ligne de base,\npuis la largeur du canal",
                     "Fuseau horaire de Fibonacci": "Fuseau horaire (2 clics) : la 1re unité de temps ;\n"
                                                    "verticales aux nombres de Fibonacci (1, 2, 3, 5, 8, 13…)",
                     "Éventail de Fibonacci": "Éventail de Fibonacci (2 clics) : début et fin du mouvement ;\nrayons 38,2 %, 50 %, 61,8 %",
                     "Boîte de Gann": "Boîte de Gann (2 clics) : coins opposés ;\nquadrillage 25 / 38,2 / 50 / 61,8 / 75 % et diagonales",
                     "Éventail de Gann": "Éventail de Gann (2 clics) : départ, puis la pente 1x1 ;\nangles 1x8 … 8x1",
                     "Flèche": "Flèche : du départ à la pointe (glisser ou 2 clics)", "Marqueur fléché": "Marqueur fléché : grosse flèche pleine",
                     "Flèche vers le haut": "Flèche vers le haut (1 clic) : repère d'achat", "Flèche vers le bas": "Flèche vers le bas (1 clic) : repère de vente",
                     "Cercle": "Cercle : centre, puis le rayon", "Ellipse": "Ellipse : coins opposés", "Triangle": "Triangle (3 clics)",
                     "Texte": "Texte (1 clic, puis taper le texte) ; taille = épaisseur", "Note": "Note (1 clic) : texte dans une bulle épinglée",
                     "Étiquette de prix": "Étiquette de prix (1 clic) : le prix du point", "Drapeau": "Drapeau (1 clic) : marquer un instant",
                     "Motif XABCD": "Motif XABCD (5 clics : X, A, B, C, D) ;\nrapports AB/XA, BC/AB, CD/BC, AD/XA affichés",
                     "Motif ABCD": "Motif ABCD (4 clics) ; rapports BC/AB et CD/BC affichés",
                     "Tête et épaules": "Tête et épaules (7 clics : départ, épaule, creux, tête, creux, épaule, fin) ;\nligne de cou prolongée",
                     "Elliott impulsion": "Vague d'impulsion (6 clics : départ puis sommets 1 à 5)",
                     "Elliott correction": "Vague de correction (4 clics : départ puis A, B, C)",
                     "Lignes cycliques": "Lignes cycliques (2 clics) : la 1re période ; verticales à intervalles égaux",
                     "Cycles de temps": "Cycles de temps (2 clics) : la 1re période et la hauteur ; arcs répétés",
                     "Ligne sinusoïdale": "Ligne sinusoïdale (2 clics) : un sommet puis le creux suivant"}

    GROUPES_OUTILS = [("curseur", "Sélection", [(None, ["↖"])]),
                      ("lignes", "Lignes", [("Lignes", ["╱ Tendance", "→ Rayon", "— Horizontale", "│ Verticale"])]),
                      ("fibo", "Fibonacci et Gann", [("Fibonacci", ["Fibo", "Extension de Fibonacci", "Canal de Fibonacci",
                                                                  "Fuseau horaire de Fibonacci", "Éventail de Fibonacci"]),
                                                    ("Gann", ["Boîte de Gann", "Éventail de Gann"])]),
                      ("formes", "Formes et flèches", [("Flèches", ["Flèche", "Marqueur fléché", "Flèche vers le haut", "Flèche vers le bas"]),
                                                      ("Formes", ["▭ Zone", "Cercle", "Ellipse", "Triangle"])]),
                      ("annotations", "Texte et annotations", [("Annotations", ["Texte", "Note", "Étiquette de prix", "Drapeau"])]),
                      ("motifs", "Motifs, Elliott et cycles", [("Motifs", ["Motif XABCD", "Motif ABCD", "Tête et épaules"]),
                                                               ("Vagues d'Elliott", ["Elliott impulsion", "Elliott correction"]),
                                                               ("Cycles", ["Lignes cycliques", "Cycles de temps", "Ligne sinusoïdale"])]),
                      ("mesure", "Prédiction et mesure", [("Positions", ["Position longue", "Position courte"]),
                                                          ("Mesureurs", ["Plage de prix", "Plage de dates"])]),


                      ("regle", "Mesurer", [(None, ["Mesurer"])])]
    POSITION_LARGEUR_MIN_PX = 120
    POSITION_DEFAUT = 0.005

    TYPES_LOT_B = ("fe", "fk", "fz", "fv", "gb", "gf")

    TYPES_LOT_C = ("fl", "fm", "fh", "fb", "ce", "el", "tr", "tx", "no", "ep", "dr")
    TYPES_TEXTE_C = ("tx", "no")
    COULEURS_FLECHES = {"fh": "#089981", "fb": "#f23645"}

    TYPES_LOT_D = ("mx", "ma", "te", "ei", "ec", "cl", "ct", "si")
    ETIQUETTES_D = {"mx": ("X", "A", "B", "C", "D"), "ma": ("A", "B", "C", "D"), "ei": ("", "1", "2", "3", "4", "5"),
                    "ec": ("", "A", "B", "C"), "te": ("", "Épaule", "", "Tête", "", "Épaule", "")}
    CYCLES_MAX = 60
    NIVEAUX_EXTENSION = (0, 0.382, 0.618, 1, 1.272, 1.618, 2, 2.618)
    NIVEAUX_CANAL = (0, 0.382, 0.5, 0.618, 1, 1.618)
    NOMBRES_FUSEAU = (0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144)
    NIVEAUX_EVENTAIL = (0, 0.382, 0.5, 0.618)
    NIVEAUX_BOITE_GANN = (0.25, 0.382, 0.5, 0.618, 0.75)
    ANGLES_GANN = ((8, "8x1"), (4, "4x1"), (3, "3x1"), (2, "2x1"), (1, "1x1"), (1 / 2, "1x2"), (1 / 3, "1x3"), (1 / 4, "1x4"),
                   (1 / 8, "1x8"))
    COULEURS_DESSIN = [("Violet", "#7b5ea7"), ("Bleu", "#2962ff"), ("Rouge", "#f23645"), ("Vert", "#089981"), ("Orange", "#ff9800"),
                       ("Or", "#d4a62a"), ("Turquoise", "#00acc1"), ("Rose", "#e91e63"), ("Gris", "#787b86"), ("Noir", "#131722")]
    TRAITS_DESSIN = {"plein": None, "tirets": (8, 4), "pointillés": (2, 3)}
    ICONES_TRAITS = {"plein": "━", "tirets": "╍", "pointillés": "┅"}
    NIVEAUX_FIBO = (0, 0.236, 0.382, 0.5, 0.618, 0.786, 1)

    def _g_style(self):
        st = self.g_dessins.setdefault("_style", {})
        st.setdefault("couleur", "#7b5ea7")
        st.setdefault("largeur", 2)
        st.setdefault("trait", "plein")
        return st

    def _g_liste_dessins(self):
        e = self._espace_nom(self.cfg["g_actif"].get())
        return (e.ind["code"], self.g_dessins.setdefault(e.ind["code"], [])) if e is not None else (None, [])

    def _g_choisir_outil(self, u):
        self.g_outil.set(u)
        self._g_en_cours = None
        self.g_cv.config(cursor="crosshair" if u == "↖" else "pencil")
        self._g_apercu()

    def _g_glisser(self, ev):
        geo = getattr(self, "_g_geo", None)
        if geo and getattr(self, "_g_al_dd", None):
            self._g_alerte_glisser(ev)
            return
        if geo and self._g_mesure_suivre(ev):
            return
        if geo and getattr(self, "_g_en_cours", None):
            self._g_maj_en_cours(ev)
            return
        if geo and getattr(self, "_g_dd", None):
            self._g_deplacer(ev)
            return
        d = getattr(self, "_g_drag", None)
        if not d or not geo:
            return
        dx, dy = ev.x - d["x"], ev.y - d["y"]
        if d["zone"] == "prix":
            self.g_echv = max(0.1, min(25.0, d["echv"] * math.exp(-dy / 120.0)))
        elif d["zone"] == "temps":
            self.g_nb = max(10, min(MAX_BOUGIES, int(d["nb"] * math.exp(-dx / 160.0))))
            self._g_per_oublier()
        else:
            self.g_decal = max(-100000, int(d["decal"] + dx / max(geo["pas"], 0.5)))
            if self.g_echv != 1.0 or d["offv"]:
                self.g_offv = d["offv"] + dy / max(geo["H"] - geo["mh"] - geo["mb"], 1) * (d["hi"] - d["lo"])
        self._g_dessiner()

    def _g_double(self, ev):
        z = self._g_zone(ev)
        if z == "prix":
            self._g_auto()
        elif z == "temps":
            self.g_decal, self.g_nb = 0, None
            self._g_dessiner()
        elif self.g_outil.get() == "↖":
            touche = self._g_toucher(ev.x, ev.y) if getattr(self, "_g_geo", None) else None
            if touche:
                self._g_menu_dessin(ev, touche[0])
            else:
                self._recap_ouvrir_nom(self.cfg["g_actif"].get())

    def _g_clic(self, ev):
        if "legui" in self.g_cv.gettags("current"):
            return
        geo_ = getattr(self, "_g_geo", None)
        if self._rp_choix() and geo_ and geo_["bars"] and self._g_zone(ev) == "graphique":
            self.g_cv.focus_set()
            self._g_replay["appui"] = (ev.x, ev.y)
            self._g_drag = {"zone": "graphique", "x": ev.x, "y": ev.y, "echv": getattr(self, "g_echv", 1.0),
                            "offv": getattr(self, "g_offv", 0.0), "nb": len(geo_["bars"]), "decal": getattr(self, "g_decal", 0),
                            "lo": geo_["lo"], "hi": geo_["hi"]}
            return
        """Clic gauche : outil de dessin = poser le 1er point (glisser ou 2e clic pour finir) ; curseur = sélectionner / déplacer
        un dessin, sinon faire défiler le graphique."""
        outil, geo = self.g_outil.get(), getattr(self, "_g_geo", None)
        z = self._g_zone(ev)
        self.g_cv.focus_set()
        if (outil == "↖" or z == "prix") and not getattr(self, "_g_en_cours", None) and self._g_alerte_prendre(ev):
            return
        if z == "auto":
            self._g_auto()
            return
        if not geo or not geo["bars"]:
            return
        if z in ("prix", "temps") or (outil == "↖" and not self._g_clic_curseur(ev)):
            self._g_drag = {"zone": z, "x": ev.x, "y": ev.y, "echv": getattr(self, "g_echv", 1.0), "offv": getattr(self, "g_offv", 0.0),
                            "nb": self._g_nb_affiche(), "decal": getattr(self, "g_decal", 0), "lo": geo["lo"], "hi": geo["hi"]}
            return
        if outil == "↖":
            return
        if outil == "Mesurer":
            self._g_mesure_clic(ev)
            return
        if not self.cfg["g_dessins_vis"].get():
            self._g_oeil(True)
        typ, nb_points = self.OUTILS_DESSIN[outil]
        t, prix = self._g_point(ev.x, ev.y)
        if getattr(self, "_g_en_cours", None):
            d_ = self._g_en_cours
            k_ = d_.get("_k", 2)
            d_.update({"t%d" % k_: t, "p%d" % k_: prix})
            if k_ < d_["_n"]:
                d_["_k"] = k_ + 1
                d_.update({"t%d" % (k_ + 1): t, "p%d" % (k_ + 1): prix})
                self._g_ignorer_relache = True
                self._g_apercu()
                return
            self._g_finir()
            self._g_ignorer_relache = True
            return
        st = self._g_style()
        self._g_en_cours = {"type": typ, "t1": t, "p1": prix, "t2": t, "p2": prix, "couleur": st["couleur"], "largeur": st["largeur"],
                            "trait": st["trait"], "_n": nb_points}
        if typ == "o":
            self._g_en_cours["prolonge"] = False
        if typ in ("pl", "pc"):
            self._g_en_cours["stop"] = prix
        for i_ in range(3, nb_points + 1):
            self._g_en_cours.update({"t%d" % i_: t, "p%d" % i_: prix})
        if typ in self.COULEURS_FLECHES:
            self._g_en_cours["couleur"] = self.COULEURS_FLECHES[typ]
        self._g_appui = (ev.x, ev.y)
        self._g_ignorer_relache = False
        self._g_apercu()

    def _g_relache(self, ev):
        r = getattr(self, "_g_replay", None)
        if r and r.get("choix") and r.get("appui"):
            ax, ay = r.pop("appui")
            self._g_drag = None
            if abs(ev.x - ax) + abs(ev.y - ay) <= 6:
                self._rp_poser(ev)
            return
        self._g_drag = None
        if getattr(self, "_g_al_dd", None):
            self._g_alerte_poser(ev)
            return
        m = getattr(self, "_g_mes", None)
        if m and not m["fini"] and m.get("appui"):
            ax, ay = m.pop("appui")
            if abs(ev.x - ax) + abs(ev.y - ay) > 6:
                self._g_mesure_finir(ev)
            return
        if getattr(self, "_g_ignorer_relache", False):
            self._g_ignorer_relache = False
            return
        if getattr(self, "_g_dd", None):
            self._g_dd = None
            self._g_dessins_sauver()
            self._g_dessiner()
            return
        d = getattr(self, "_g_en_cours", None)
        if d:
            ax, ay = getattr(self, "_g_appui", (ev.x, ev.y))
            if d["_n"] >= 3 and d.get("_k", 2) == 2 and abs(ev.x - ax) + abs(ev.y - ay) > 6:
                d["_k"] = 3
                for i_ in range(3, d["_n"] + 1):
                    d.update({"t%d" % i_: d["t2"], "p%d" % i_: d["p2"]})
                self._g_apercu()
                return
            if d["_n"] == 1 or abs(ev.x - ax) + abs(ev.y - ay) > 6:
                self._g_finir()


    def _g_maj_en_cours(self, ev):
        d = self._g_en_cours
        t, p = self._g_point(ev.x, ev.y)
        if d["_n"] == 1:
            d.update(t1=t, p1=p, t2=t, p2=p)
        else:
            for i_ in range(d.get("_k", 2), d["_n"] + 1):
                d.update({"t%d" % i_: t, "p%d" % i_: p})
        if d["type"] in ("pl", "pc"):
            d["stop"] = d["p1"] - (d["p2"] - d["p1"])
        self._g_apercu()

    def _g_finir(self):
        d, self._g_en_cours = self._g_en_cours, None
        if not d:
            return
        if d["type"] in self.TYPES_TEXTE_C:
            from tkinter import simpledialog
            txt = simpledialog.askstring("Texte" if d["type"] == "tx" else "Note", "Texte à afficher :", parent=self)
            if not txt or not txt.strip():
                self._g_dessiner()
                return
            d["texte"] = txt.strip()[:300]
        enr = {"type": d["type"], "p1": round(d["p1"], 4), "couleur": d["couleur"], "largeur": d["largeur"], "trait": d["trait"]}
        if d.get("texte"):
            enr["texte"] = d["texte"]
        if d["type"] != "h":
            enr["t1"] = d["t1"].isoformat()
        if d["_n"] >= 2:
            enr.update(t2=d["t2"].isoformat(), p2=round(d["p2"], 4))
        for i_ in range(3, d["_n"] + 1):
            enr.update({"t%d" % i_: d["t%d" % i_].isoformat(), "p%d" % i_: round(d["p%d" % i_], 4)})
        if "prolonge" in d:
            enr["prolonge"] = d["prolonge"]
        if d["type"] in ("pl", "pc"):
            sens = 1 if d["type"] == "pl" else -1
            if abs(d["p2"] - d["p1"]) < 1e-9 or (d["p2"] - d["p1"]) * sens < 0:
                ecart = abs(d["p2"] - d["p1"]) or abs(d["p1"]) * self.POSITION_DEFAUT
                enr["p2"] = round(d["p1"] + sens * ecart, 4)
                d["stop"] = d["p1"] - sens * ecart
            enr["stop"] = round(d["stop"], 4)
        code, liste = self._g_liste_dessins()
        if code is None:
            return
        liste.append(enr)
        self._g_sel = (code, len(liste) - 1)
        if not (getattr(self, "g_garder", None) is not None and self.g_garder.get()):
            self.g_outil.set("↖")
            self.g_barre_outil.rafraichir()
        self._g_dessins_sauver()
        self._g_dessiner()


    def _g_ecran(self, d):
        geo = self._g_geo
        x0, x1 = geo["mg"], geo["W"] - geo["md"]
        tconv = lambda v: v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(v)
        ya = self._g_p_vers_y(d["p1"])
        xa = self._g_t_vers_x(tconv(d["t1"])) if d.get("t1") is not None else x0
        if d["type"] in ("h", "rh", "v") or d.get("t2") is None:
            return xa, ya, None, None
        return xa, ya, self._g_t_vers_x(tconv(d["t2"])), self._g_p_vers_y(d["p2"])

    def _g_toucher(self, x, y):
        code, liste = self._g_liste_dessins()
        if not liste or not getattr(self, "_g_geo", None):
            return None
        geo = self._g_geo
        x1 = geo["W"] - geo["md"]
        meilleur, dmin = None, 7.0
        for k in range(len(liste) - 1, -1, -1):
            d = liste[k]
            if d.get("cache", False):
                continue
            try:
                xa, ya, xb, yb = self._g_ecran(d)
            except (KeyError, ValueError, TypeError):
                continue
            typ = d["type"]
            if typ == "h":
                dist = abs(y - ya)
                part = "corps"
            elif typ == "rh":
                dist, part = (abs(y - ya) if x >= xa - 4 else 99.0), "corps"
                if math.hypot(x - xa, y - ya) <= 8:
                    dist, part = 0.0, "p1"
            elif typ == "v":
                dist, part = abs(x - xa), "corps"
            elif typ in self.TYPES_LOT_D:
                for pt, (px, py) in self._g_poignees_d(d):
                    if math.hypot(x - px, y - py) <= 8:
                        return k, pt
                dist, part = self._g_distance_d(d, x, y), "corps"
            elif typ in self.TYPES_LOT_C:
                for pt, (px, py) in self._g_poignees_c(d):
                    if math.hypot(x - px, y - py) <= 8:
                        return k, pt
                dist, part = self._g_distance_c(d, x, y), "corps"
            elif typ in self.TYPES_LOT_B:
                for pt, (px, py) in self._g_poignees_b(d):
                    if math.hypot(x - px, y - py) <= 8:
                        return k, pt
                dist, part = self._g_distance_b(d, x, y), "corps"
            elif typ in ("pp", "pd", "pl", "pc"):
                for pt, (px, py) in self._g_poignees_mesure(d, xa, ya, xb, yb):
                    if math.hypot(x - px, y - py) <= 8:
                        return k, pt
                gx0, gx1, gy0, gy1 = self._g_cadre_mesure(d, xa, ya, xb, yb)
                dist, part = (0.0 if gx0 <= x <= gx1 and gy0 - 4 <= y <= gy1 + 4 else 99.0), "corps"
            else:
                for pt, (px, py) in (("p1", (xa, ya)), ("p2", (xb, yb))):
                    if math.hypot(x - px, y - py) <= 8:
                        return k, pt
                if typ == "z" or typ == "f":
                    gx0, gx1 = min(xa, xb), max(xa, xb) if typ == "z" else x1
                    gy0, gy1 = min(ya, yb), max(ya, yb)
                    dedans = gx0 <= x <= gx1 and gy0 - 4 <= y <= gy1 + 4
                    dist = 0.0 if dedans and typ == "z" else 99.0
                    if typ == "f" and gx0 <= x <= gx1:
                        dist = min(abs(y - (ya + (yb - ya) * (1 - n))) for n in self.NIVEAUX_FIBO)
                else:
                    lx, ly = xb - xa, yb - ya
                    fin = 1e9 if d.get("prolonge") else 1.0
                    u = max(0.0, min(fin, ((x - xa) * lx + (y - ya) * ly) / max(lx * lx + ly * ly, 1e-9)))
                    dist = math.hypot(xa + u * lx - x, ya + u * ly - y)
                part = "corps"
            if dist < dmin:
                meilleur, dmin = (k, part), dist
        return meilleur

    def _g_clic_curseur(self, ev):
        m_ = getattr(self, "_g_mes", None)
        if m_ and m_.get("fini") and any("mesure" in self.g_cv.gettags(i_) for i_ in self.g_cv.find_overlapping(ev.x - 2, ev.y - 2, ev.x + 2, ev.y + 2)):
            self._g_mes = None
            self._g_mesure_tracer()
            return True
        if not self.cfg["g_dessins_vis"].get():
            return False
        touche = self._g_toucher(ev.x, ev.y)
        code, liste = self._g_liste_dessins()
        if not touche:
            if getattr(self, "_g_sel", None):
                self._g_sel = None
                self._g_dessiner()
            return False
        k, part = touche
        self._g_sel = (code, k)
        if liste[k].get("verrou", False):
            self._g_dd = None
            self._g_dessiner()
            return True
        self._g_dd = {"k": k, "part": part, "x": ev.x, "y": ev.y, "orig": dict(liste[k]), "ecran": self._g_ecran(liste[k])}
        self._g_dessiner()
        return True

    def _g_deplacer(self, ev):
        dd = self._g_dd
        code, liste = self._g_liste_dessins()
        if not (0 <= dd["k"] < len(liste)):
            self._g_dd = None
            return
        d, o = liste[dd["k"]], dd["orig"]
        xa, ya, xb, yb = dd["ecran"]
        dx, dy = ev.x - dd["x"], ev.y - dd["y"]
        if dd["part"] == "ps":
            d["stop"] = round(self._g_point(ev.x, ev.y)[1], 4)
            self._g_apercu()
            return
        if dd["part"][:1] == "p" and dd["part"][1:].isdigit():
            t, p = self._g_point(ev.x, ev.y)
            d["t" + dd["part"][1]], d["p" + dd["part"][1]] = t.isoformat(), round(p, 4)
        else:
            d["p1"] = round(self._g_y_vers_p(ya + dy), 4)
            if d["type"] != "h":
                d["t1"] = self._g_x_vers_t(xa + dx).isoformat()
            if xb is not None:
                d["t2"] = self._g_x_vers_t(xb + dx).isoformat()
                d["p2"] = round(self._g_y_vers_p(yb + dy), 4)
            if d["type"] == "v":
                d["p1"] = o["p1"]
            for i_ in range(3, 10):
                if "t%d" % i_ not in o:
                    break
                ti_ = o["t%d" % i_]
                xi_ = self._g_t_vers_x(dt.datetime.fromisoformat(ti_) if isinstance(ti_, str) else ti_)
                d["t%d" % i_] = self._g_x_vers_t(xi_ + dx).isoformat()
                d["p%d" % i_] = round(self._g_y_vers_p(self._g_p_vers_y(o["p%d" % i_]) + dy), 4)
            if "stop" in o:
                d["stop"] = round(o["stop"] + (d["p1"] - o["p1"]), 4)
        self._g_apercu()


    def _g_mixer(self, c, fond, a=0.18):
        try:
            r1, g1, b1 = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
            r2, g2, b2 = int(fond[1:3], 16), int(fond[3:5], 16), int(fond[5:7], 16)
            return "#%02x%02x%02x" % (round(r2 + (r1 - r2) * a), round(g2 + (g1 - g2) * a), round(b2 + (b1 - b2) * a))
        except (ValueError, TypeError, IndexError):
            return self.TV["accent_clair"]

    def _g_tracer_un(self, cv, d, couche, tag="", sel=False):
        geo = self._g_geo
        x0, x1, yh, yb_ = geo["mg"], geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        coul = d.get("couleur") or self.TV["accent"]
        larg = int(d.get("largeur", 2))
        trait = self.TRAITS_DESSIN.get(d.get("trait", "plein"))
        try:
            xa, ya, xb, yb = self._g_ecran(d)
        except (KeyError, ValueError, TypeError):
            return
        typ = d["type"]
        etiq = lambda p: ("%.1f" % p) if p > 100 else ("%.*f" % (max(3, decimales_prix(p)), p))
        poignees = []
        kw = {"fill": coul, "width": larg, "tags": tag}
        if trait:
            kw["dash"] = trait
        if typ in ("h", "rh"):
            if couche == "ligne" and yh <= ya <= yb_:
                cv.create_line(max(xa, x0) if typ == "rh" else x0, ya, x1, ya, **kw)
                cv.create_rectangle(x1 + 1, ya - 9, geo["W"] - 1, ya + 9, fill=coul, outline="", tags=tag)
                cv.create_text(x1 + 5, ya, text=etiq(d["p1"]), anchor="w", fill="white", font=("Segoe UI", 8, "bold"), tags=tag)
                poignees = [(xa, ya)] if typ == "rh" else [((x0 + x1) / 2, ya)]
        elif typ == "v":
            if couche == "ligne" and x0 <= xa <= x1:
                cv.create_line(xa, yh, xa, yb_, **kw)
                t = dt.datetime.fromisoformat(d["t1"]) if isinstance(d["t1"], str) else d["t1"]
                lt = t.strftime("%d/%m %H:%M") if geo["ut"] not in ("D", "W", "M") else t.strftime("%d/%m/%y")
                cv.create_rectangle(xa - 40, yb_ + 1, xa + 40, geo["H"] - 1, fill=coul, outline="", tags=tag)
                cv.create_text(xa, yb_ + geo["mb"] / 2, text=lt, fill="white", font=("Segoe UI", 8, "bold"), tags=tag)
                poignees = [(xa, (yh + yb_) / 2)]
        elif typ == "z":
            gx0, gx1 = max(min(xa, xb), x0), min(max(xa, xb), x1)
            if couche == "zone" and gx1 > gx0 and tag != "apercu":
                cv.create_rectangle(gx0, min(ya, yb), gx1, max(ya, yb), fill=self._g_mixer(coul, self.TV["fond"]), outline="", tags=tag)
            if couche == "ligne" and gx1 > gx0:
                kw2 = dict(kw, outline=coul)
                kw2.pop("fill")
                cv.create_rectangle(gx0, min(ya, yb), gx1, max(ya, yb), **kw2)
            poignees = [(xa, ya), (xb, yb)]
        elif typ == "f":
            if couche == "ligne":
                gx0, gx1 = max(min(xa, xb), x0), x1
                for n in self.NIVEAUX_FIBO:
                    p = d["p2"] + (d["p1"] - d["p2"]) * n
                    yy = self._g_p_vers_y(p)
                    if yh <= yy <= yb_ and gx1 > gx0:
                        fort = n in (0.5, 0.618)
                        cv.create_line(gx0, yy, gx1, yy, fill=coul, width=larg if fort else 1, dash=trait, tags=tag)
                        cv.create_text(gx0 + 4, yy - 7, text="%s  %s" % (("%g" % n).replace(".", ","), etiq(p)), anchor="w", fill=coul,
                                       font=("Segoe UI", 8, "bold" if fort else "normal"), tags=tag)
                cv.create_line(xa, ya, xb, yb, fill=coul, width=1, dash=(2, 3), tags=tag)
            poignees = [(xa, ya), (xb, yb)]
        elif typ in ("pp", "pd", "pl", "pc"):
            poignees = self._g_tracer_mesure(cv, d, couche, tag, xa, ya, xb, yb, coul, larg)
        elif typ in self.TYPES_LOT_B:
            poignees = self._g_tracer_b(cv, d, couche, tag, coul, larg, trait)
        elif typ in self.TYPES_LOT_C:
            poignees = self._g_tracer_c(cv, d, couche, tag, coul, larg, trait)
        elif typ in self.TYPES_LOT_D:
            poignees = self._g_tracer_d(cv, d, couche, tag, coul, larg, trait)
        else:
            if couche == "ligne":
                cv.create_line(xa, ya, xb, yb, **kw)
                if xb != xa and d.get("prolonge", True):
                    pente = (yb - ya) / (xb - xa)
                    xd = x1 if xb > xa else x0


                    cv.create_line(xb, yb, xd, yb + pente * (xd - xb), **kw)
            poignees = [(xa, ya), (xb, yb)]
        if couche == "ligne" and (sel or tag == "apercu"):
            for px, py in poignees:
                if d.get("verrou", False):
                    cv.create_oval(px - 3, py - 3, px + 3, py + 3, fill=coul, outline="", tags=tag)
                else:
                    cv.create_rectangle(px - 4, py - 4, px + 4, py + 4, fill=self.TV["fond"], outline=coul, width=2, tags=tag)
            if d.get("verrou", False) and poignees:
                cv.create_text(poignees[0][0] + 8, poignees[0][1] - 8, text="🔒", anchor="sw", font=("Segoe UI Emoji", 10), tags=tag)



    def _g_pts_d(self, d):
        tconv = lambda v: v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(v)
        pts, i = [], 1
        while d.get("t%d" % i) is not None and d.get("p%d" % i) is not None and i <= 9:
            pts.append((self._g_t_vers_x(tconv(d["t%d" % i])), self._g_p_vers_y(d["p%d" % i])))
            i += 1
        return pts

    def _g_poignees_d(self, d):
        return [("p%d" % (i + 1), p_) for i, p_ in enumerate(self._g_pts_d(d))]

    @staticmethod
    def _ratio_txt(a, b):
        if abs(b) < 1e-9:
            return ""
        return ("%.3f" % (abs(a) / abs(b))).rstrip("0").rstrip(".").replace(".", ",")

    def _g_geom_d(self, d):
        geo = self._g_geo
        x0e, x1e, yh, yb_ = geo["mg"], geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        typ, pts = d["type"], self._g_pts_d(d)
        g = {"segs": [], "remplis": [], "etiquettes": [], "rapports": [], "arcs": []}
        if not pts:
            return g
        prix = [d.get("p%d" % (i + 1)) for i in range(len(pts))]
        if typ in ("mx", "ma", "te", "ei", "ec"):
            for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
                g["segs"].append((xa, ya, xb, yb, "plein"))
            noms = self.ETIQUETTES_D.get(typ, ())
            for i, (x_, y_) in enumerate(pts):
                lib = noms[i] if i < len(noms) else ""
                if not lib:
                    continue
                voisins = [pts[j][1] for j in (i - 1, i + 1) if 0 <= j < len(pts)]
                haut = not voisins or y_ <= sum(voisins) / len(voisins)
                g["etiquettes"].append((x_, y_ - 14 if haut else y_ + 14, lib, typ in ("ei", "ec"), "center"))
        if typ == "mx" and len(pts) == 5:
            X, A, B, C, D = pts
            g["remplis"] += [[X, A, B], [B, C, D]]
            for (p_, q_), (u, v) in (((X, B), (1, 0)), ((A, C), (2, 1)), ((B, D), (3, 2)), ((X, D), (4, 1))):
                g["segs"].append((p_[0], p_[1], q_[0], q_[1], "guide"))
            r_ = [(self._ratio_txt(prix[1] - prix[2], prix[0] - prix[1]), X, B), (self._ratio_txt(prix[2] - prix[3], prix[1] - prix[2]), A, C),
                  (self._ratio_txt(prix[3] - prix[4], prix[2] - prix[3]), B, D), (self._ratio_txt(prix[1] - prix[4], prix[0] - prix[1]), X, D)]
            g["rapports"] += [((p_[0] + q_[0]) / 2, (p_[1] + q_[1]) / 2, t_) for t_, p_, q_ in r_ if t_]
        elif typ == "ma" and len(pts) == 4:
            A, B, C, D = pts
            g["segs"] += [(A[0], A[1], C[0], C[1], "guide"), (B[0], B[1], D[0], D[1], "guide")]
            for t_, p_, q_ in ((self._ratio_txt(prix[1] - prix[2], prix[0] - prix[1]), A, C), (self._ratio_txt(prix[2] - prix[3], prix[1] - prix[2]), B, D)):
                if t_:
                    g["rapports"].append(((p_[0] + q_[0]) / 2, (p_[1] + q_[1]) / 2, t_))
        elif typ == "te" and len(pts) == 7:
            g["remplis"].append(pts[1:6])
            (xa, ya), (xb, yb) = pts[2], pts[4]
            if abs(xb - xa) > 1e-6:
                pente = (yb - ya) / (xb - xa)
                xd, xf = max(x0e, pts[0][0]), min(x1e, pts[6][0] + (pts[6][0] - pts[0][0]) * 0.3)
                g["segs"].append((xd, ya + pente * (xd - xa), xf, ya + pente * (xf - xa), "guide"))
        elif typ in ("cl", "ct", "si") and len(pts) >= 2:
            (xa, ya), (xb, yb) = pts[0], pts[1]
            per = xb - xa
            if abs(per) >= 3:
                if typ == "cl":
                    for k in range(self.CYCLES_MAX + 1):
                        x_ = xa + k * per
                        if (per > 0 and x_ > x1e) or (per < 0 and x_ < x0e):
                            break
                        if x0e <= x_ <= x1e:
                            g["segs"].append((x_, yh, x_, yb_, "plein" if k in (0, 1) else "fin"))
                elif typ == "ct":
                    h_ = max(abs(yb - ya), 12)
                    for k in range(self.CYCLES_MAX):
                        xg = xa + k * per
                        if (per > 0 and xg > x1e) or (per < 0 and xg < x0e):
                            break
                        g["arcs"].append((min(xg, xg + per), ya - h_, max(xg, xg + per), ya + h_))
                else:
                    amp, ym = (yb - ya) / 2.0, (ya + yb) / 2.0
                    x_, prec = x0e, None
                    while x_ <= x1e:
                        y_ = ym - amp * math.cos(math.pi * (x_ - xa) / per)
                        if prec:
                            g["segs"].append((prec[0], prec[1], x_, y_, "plein"))
                        prec = (x_, y_)
                        x_ += 4
        return g

    def _g_distance_d(self, d, x, y):
        g = self._g_geom_d(d)
        best = 99.0
        segs = [s[:4] for s in g["segs"]]
        for x0, y0, x1, y1 in g["arcs"]:
            cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
            pa = [(cx + rx * math.cos(math.pi * k / 12), cy - ry * math.sin(math.pi * k / 12)) for k in range(13)]
            segs += [(a[0], a[1], b[0], b[1]) for a, b in zip(pa, pa[1:])]
        for x0, y0, x1, y1 in segs:
            lx, ly = x1 - x0, y1 - y0
            u = max(0.0, min(1.0, ((x - x0) * lx + (y - y0) * ly) / max(lx * lx + ly * ly, 1e-9)))
            best = min(best, math.hypot(x0 + u * lx - x, y0 + u * ly - y))
        return best

    def _g_tracer_d(self, cv, d, couche, tag, coul, larg, trait):
        T = self.TV
        g = self._g_geom_d(d)
        if couche == "zone" and tag != "apercu":
            for poly in g["remplis"]:
                if len(poly) >= 3:
                    cv.create_polygon(*[v for p_ in poly for v in p_], fill=self._g_mixer(coul, T["fond"], 0.14), outline="", tags=tag)
        if couche != "ligne":
            return [p_ for _, p_ in self._g_poignees_d(d)]
        for x0, y0, x1, y1, style in g["segs"]:
            if style == "guide":
                cv.create_line(x0, y0, x1, y1, fill=coul, width=1, dash=(4, 3), tags=tag)
            elif style == "fin":
                cv.create_line(x0, y0, x1, y1, fill=coul, width=1, dash=trait, tags=tag)
            else:
                kw = {"fill": coul, "width": larg, "tags": tag}
                if trait:
                    kw["dash"] = trait
                cv.create_line(x0, y0, x1, y1, **kw)
        for x0, y0, x1, y1 in g["arcs"]:
            kw = {"outline": coul, "width": larg, "style": "arc", "start": 0, "extent": 180, "tags": tag}
            if trait:
                kw["dash"] = trait
            cv.create_arc(x0, y0, x1, y1, **kw)
        for x_, y_, t_ in g["rapports"]:
            it = cv.create_text(x_, y_, text=t_, fill=coul, font=("Segoe UI", 8, "bold"), tags=tag)
            bx = cv.bbox(it)
            f_ = self._arrondi(cv, bx[0] - 4, bx[1] - 1, bx[2] + 4, bx[3] + 1, 4, fill=T["fond"], outline=coul, tags=tag)
            cv.tag_raise(it, f_)
        for x_, y_, t_, rond, _a in g["etiquettes"]:
            if rond:
                cv.create_oval(x_ - 9, y_ - 9, x_ + 9, y_ + 9, fill=T["fond"], outline=coul, width=1.5, tags=tag)
                cv.create_text(x_, y_, text=t_, fill=coul, font=("Segoe UI", 9, "bold"), tags=tag)
            else:
                cv.create_text(x_, y_, text=t_, fill=coul, font=("Segoe UI", 9, "bold"), tags=tag)
        return [p_ for _, p_ in self._g_poignees_d(d)]


    def _g_pts_c(self, d):
        tconv = lambda v: v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(v)
        pts = [(self._g_t_vers_x(tconv(d["t1"])), self._g_p_vers_y(d["p1"]))]
        for i in ("2", "3"):
            if d.get("t" + i) is not None and d.get("p" + i) is not None:
                pts.append((self._g_t_vers_x(tconv(d["t" + i])), self._g_p_vers_y(d["p" + i])))
        return pts

    def _g_geom_c(self, d):
        typ, pts = d["type"], self._g_pts_c(d)
        (xa, ya) = pts[0]
        xb, yb = pts[1] if len(pts) > 1 else (xa, ya)
        g = {"poignees": [("p1", (xa, ya))], "segs": [], "textes": []}
        T = self.TV
        if typ in ("fl", "fm", "ce", "el"):
            g["poignees"].append(("p2", (xb, yb)))
        if typ == "fl":
            g["segs"] = [(xa, ya, xb, yb)]
        elif typ == "fm":
            lg = max(math.hypot(xb - xa, yb - ya), 1e-6)
            ux, uy = (xb - xa) / lg, (yb - ya) / lg
            nx, ny = -uy, ux
            tete = min(16.0, lg * 0.6)
            bx_, by_ = xb - ux * tete, yb - uy * tete
            g["poly"] = [(xa + nx * 4, ya + ny * 4), (bx_ + nx * 4, by_ + ny * 4), (bx_ + nx * 10, by_ + ny * 10), (xb, yb),
                         (bx_ - nx * 10, by_ - ny * 10), (bx_ - nx * 4, by_ - ny * 4), (xa - nx * 4, ya - ny * 4)]
            g["segs"] = [(xa, ya, xb, yb)]
        elif typ in ("fh", "fb"):
            s = 1 if typ == "fh" else -1
            g["poly"] = [(xa, ya), (xa + 9, ya + 10 * s), (xa + 3.5, ya + 10 * s), (xa + 3.5, ya + 22 * s), (xa - 3.5, ya + 22 * s),
                         (xa - 3.5, ya + 10 * s), (xa - 9, ya + 10 * s)]
        elif typ == "ce":
            r_ = math.hypot(xb - xa, yb - ya)
            g["ovale"] = (xa - r_, ya - r_, xa + r_, ya + r_)
        elif typ == "el":
            g["ovale"] = (min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb))
        elif typ == "tr":
            g["poly"] = pts[:3] if len(pts) >= 3 else pts + [pts[-1]] * (3 - len(pts))
            g["poignees"] = [("p%d" % (i + 1), p_) for i, p_ in enumerate(pts[:3])]
        elif typ == "tx":
            f = _police("Segoe UI", 9 + 2 * int(d.get("largeur", 2)), False)
            lignes = str(d.get("texte", "")).split("\n")
            w_ = max(f.measure(l_) for l_ in lignes) if lignes else 0
            h_ = f.metrics("linespace") * len(lignes)
            g["cadre"] = (xa, ya - h_, xa + w_, ya)
            g["textes"] = [(xa, ya, "sw", d.get("texte", ""), d.get("couleur") or T["texte"], f)]
        elif typ == "no":
            f = _police("Segoe UI", 9, False)
            txt = str(d.get("texte", ""))
            w_ = f.measure(txt) + 16
            h_ = f.metrics("linespace") + 10
            g["boite"] = (xa - 10, ya - 14 - h_, xa - 10 + w_, ya - 14)
            g["segs"] = [(xa, ya, xa, ya - 14)]
            g["cadre"] = (xa - 10, ya - 14 - h_, xa - 10 + w_, ya + 4)
            g["textes"] = [(xa - 2, ya - 14 - h_ / 2, "w", txt, T["texte"], f)]
        elif typ == "ep":
            f = _police("Segoe UI", 9, True)
            txt = self._prix_fr(d["p1"], 1 if abs(d["p1"]) > 100 else 3)
            w_ = f.measure(txt) + 12
            g["poly"] = [(xa, ya), (xa + 8, ya - 10), (xa + 8 + w_, ya - 10), (xa + 8 + w_, ya + 10), (xa + 8, ya + 10)]
            g["textes"] = [(xa + 13, ya, "w", txt, "#ffffff", f)]
        elif typ == "dr":
            g["segs"] = [(xa, ya, xa, ya - 26)]
            g["poly"] = [(xa, ya - 26), (xa + 18, ya - 21), (xa, ya - 15)]
            g["cadre"] = (xa - 3, ya - 27, xa + 19, ya + 2)
        return g

    def _g_poignees_c(self, d):
        return self._g_geom_c(d)["poignees"]

    def _g_distance_c(self, d, x, y):
        g = self._g_geom_c(d)
        best = 99.0
        cad = g.get("cadre") or g.get("boite")
        if cad and cad[0] - 3 <= x <= cad[2] + 3 and cad[1] - 3 <= y <= cad[3] + 3:
            return 0.0
        if g.get("ovale"):
            x0, y0, x1, y1 = g["ovale"]
            rx, ry = max((x1 - x0) / 2, 1), max((y1 - y0) / 2, 1)
            if ((x - (x0 + x1) / 2) / rx) ** 2 + ((y - (y0 + y1) / 2) / ry) ** 2 <= 1.0:
                return 0.0
        poly = g.get("poly")
        if poly and len(poly) >= 3:
            dedans, j = False, len(poly) - 1
            for i, (xi, yi) in enumerate(poly):
                xj, yj = poly[j]
                if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
                    dedans = not dedans
                j = i
            if dedans:
                return 0.0
        for x0, y0, x1, y1 in g["segs"]:
            lx, ly = x1 - x0, y1 - y0
            u = max(0.0, min(1.0, ((x - x0) * lx + (y - y0) * ly) / max(lx * lx + ly * ly, 1e-9)))
            best = min(best, math.hypot(x0 + u * lx - x, y0 + u * ly - y))
        return best

    def _g_tracer_c(self, cv, d, couche, tag, coul, larg, trait):
        T = self.TV
        g = self._g_geom_c(d)
        typ = d["type"]
        clair = self._g_mixer(coul, T["fond"], 0.16)
        if couche == "zone" and tag != "apercu":
            if g.get("ovale"):
                cv.create_oval(*g["ovale"], fill=clair, outline="", tags=tag)
            elif typ == "tr" and g.get("poly"):
                cv.create_polygon(*[v for p_ in g["poly"] for v in p_], fill=clair, outline="", tags=tag)
        if couche != "ligne":
            return [p_ for _, p_ in g["poignees"]]
        kw = {"width": larg, "tags": tag}
        if trait:
            kw["dash"] = trait
        if typ == "fl":
            x0, y0, x1, y1 = g["segs"][0]
            cv.create_line(x0, y0, x1, y1, fill=coul, arrow="last", arrowshape=(10 + 2 * larg, 12 + 2 * larg, 4 + larg), **kw)
        elif typ in ("fm", "fh", "fb", "ep"):
            cv.create_polygon(*[v for p_ in g["poly"] for v in p_], fill=coul, outline="", tags=tag)
        elif typ == "dr":
            x0, y0, x1, y1 = g["segs"][0]
            cv.create_line(x0, y0, x1, y1, fill=coul, width=2, tags=tag)
            cv.create_polygon(*[v for p_ in g["poly"] for v in p_], fill=coul, outline="", tags=tag)
        elif typ in ("ce", "el"):
            cv.create_oval(*g["ovale"], outline=coul, **kw)
        elif typ == "tr":
            cv.create_polygon(*[v for p_ in g["poly"] for v in p_], fill="", outline=coul, **kw)
        elif typ == "no":
            x0, y0, x1, y1 = g["segs"][0]
            cv.create_line(x0, y0, x1, y1, fill=coul, width=1, tags=tag)
            cv.create_oval(x0 - 3, y0 - 3, x0 + 3, y0 + 3, fill=coul, outline="", tags=tag)
            self._arrondi(cv, *g["boite"], 6, fill=self._g_mixer(coul, T["fond"], 0.14), outline=coul, tags=tag)
        for x_, y_, ancre, txt, c_, f in g["textes"]:
            cv.create_text(x_, y_, anchor=ancre, text=txt, fill=c_, font=f, tags=tag)
        return [p_ for _, p_ in g["poignees"]]


    def _g_pts_b(self, d):
        tconv = lambda v: v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(v)
        pts = []
        for i in ("1", "2", "3"):
            t_, p_ = d.get("t" + i, d.get("t2")), d.get("p" + i, d.get("p2"))
            pts.append((self._g_t_vers_x(tconv(t_)), self._g_p_vers_y(p_)))
        return pts

    def _g_poignees_b(self, d):
        (xa, ya), (xb, yb), (xc, yc) = self._g_pts_b(d)
        return [("p1", (xa, ya)), ("p2", (xb, yb))] + ([("p3", (xc, yc))] if d["type"] in ("fe", "fk") else [])

    def _g_rayon_bord(self, xa, ya, dx, dy):
        geo = self._g_geo
        x0, x1, yh, yb_ = geo["mg"], geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        ts = []
        if dx > 1e-9:
            ts.append((x1 - xa) / dx)
        elif dx < -1e-9:
            ts.append((x0 - xa) / dx)
        if dy > 1e-9:
            ts.append((yb_ - ya) / dy)
        elif dy < -1e-9:
            ts.append((yh - ya) / dy)
        t = min([v for v in ts if v > 0] or [0])
        return xa + dx * t, ya + dy * t

    def _g_geom_b(self, d):
        geo = self._g_geo
        x0e, x1e, yh, yb_ = geo["mg"], geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        (xa, ya), (xb, yb), (xc, yc) = self._g_pts_b(d)
        typ, segs = d["type"], []
        dec = 1 if abs(d["p1"]) > 100 else 3
        nb = lambda v: ("%g" % v).replace(".", ",")
        if typ == "fe":
            segs += [(xa, ya, xb, yb, False, None, "guide"), (xb, yb, xc, yc, False, None, "guide")]
            pa, pb, pc = d["p1"], d["p2"], d.get("p3", d["p2"])
            for k in self.NIVEAUX_EXTENSION:
                p_ = pc + (pb - pa) * k
                y_ = self._g_p_vers_y(p_)
                segs.append((min(xc, x1e), y_, x1e, y_, k in (1, 1.618), "%s  %s" % (nb(k), self._prix_fr(p_, dec)), "debut"))
        elif typ == "fk":
            pente = (yb - ya) / (xb - xa) if abs(xb - xa) > 1e-6 else 0.0
            ecart = yc - (ya + pente * (xc - xa))
            xf = x1e if xb >= xa else x0e
            for k in self.NIVEAUX_CANAL:
                y0_ = ya + k * ecart
                segs.append((xa, y0_, xf, y0_ + pente * (xf - xa), k in (0, 1), nb(k), "debut"))
        elif typ == "fz":
            unite = xb - xa
            if abs(unite) >= 2:
                for n in self.NOMBRES_FUSEAU:
                    x_ = xa + n * unite
                    if x0e <= x_ <= x1e:
                        segs.append((x_, yh, x_, yb_, n in (0, 1), str(n), "haut"))
        elif typ == "fv":
            for k in self.NIVEAUX_EVENTAIL:
                ty = yb + (ya - yb) * k
                xe, ye = self._g_rayon_bord(xa, ya, xb - xa, ty - ya)
                segs.append((xa, ya, xe, ye, k == 0, nb(k) if k else "1", "fin"))
            segs.append((xb, ya, xb, yb, False, None, "guide"))
        elif typ == "gb":
            gx0, gx1, gy0, gy1 = min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb)
            segs += [(gx0, gy0, gx1, gy0, True, None, ""), (gx0, gy1, gx1, gy1, True, None, ""),
                     (gx0, gy0, gx0, gy1, True, None, ""), (gx1, gy0, gx1, gy1, True, None, ""),
                     (xa, ya, xb, yb, False, None, "guide"), (xa, yb, xb, ya, False, None, "guide")]
            for k in self.NIVEAUX_BOITE_GANN:
                y_ = ya + (yb - ya) * k
                p_ = d["p1"] + (d["p2"] - d["p1"]) * k
                segs.append((gx0, y_, gx1, y_, False, "%s  %s" % (nb(k), self._prix_fr(p_, dec)), "fin"))
                x_ = xa + (xb - xa) * k
                segs.append((x_, gy0, x_, gy1, False, None, ""))
        elif typ == "gf":
            dx, dy = xb - xa, yb - ya
            if abs(dx) >= 2:
                for r, lib in self.ANGLES_GANN:
                    xe, ye = self._g_rayon_bord(xa, ya, dx, dy * r)
                    segs.append((xa, ya, xe, ye, r == 1, lib, "fin"))
        return segs

    def _g_distance_b(self, d, x, y):
        best = 99.0
        if d["type"] == "gb":
            (xa, ya), (xb, yb), _ = self._g_pts_b(d)
            if min(xa, xb) <= x <= max(xa, xb) and min(ya, yb) - 4 <= y <= max(ya, yb) + 4:
                return 0.0
        for x0_, y0_, x1_, y1_, *_ in self._g_geom_b(d):
            lx, ly = x1_ - x0_, y1_ - y0_
            u = max(0.0, min(1.0, ((x - x0_) * lx + (y - y0_) * ly) / max(lx * lx + ly * ly, 1e-9)))
            best = min(best, math.hypot(x0_ + u * lx - x, y0_ + u * ly - y))
        return best

    def _g_tracer_b(self, cv, d, couche, tag, coul, larg, trait):
        if couche == "zone" and d["type"] == "gb" and tag != "apercu":
            (xa, ya), (xb, yb), _ = self._g_pts_b(d)
            cv.create_rectangle(min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb), fill=self._g_mixer(coul, self.TV["fond"], 0.10),
                                outline="", tags=tag)
        if couche == "ligne":
            for x0_, y0_, x1_, y1_, fort, lib, ou in self._g_geom_b(d):
                if ou == "guide":
                    cv.create_line(x0_, y0_, x1_, y1_, fill=coul, width=1, dash=(2, 3), tags=tag)
                    continue
                kw_ = {"fill": coul, "width": larg if fort else 1, "tags": tag}
                if trait:
                    kw_["dash"] = trait
                cv.create_line(x0_, y0_, x1_, y1_, **kw_)
                if lib:
                    pos = {"fin": (x1_ - 4, y1_ - 7, "e"), "debut": (x0_ + 4, y0_ - 7, "w"), "haut": (x0_ + 3, y0_ + 8, "w")}[ou]
                    cv.create_text(pos[0], pos[1], text=lib, anchor=pos[2], fill=coul, font=("Segoe UI", 8, "bold" if fort else "normal"),
                                   tags=tag)
        return [pt for _, pt in self._g_poignees_b(d)]

    def _g_cadre_mesure(self, d, xa, ya, xb, yb):
        if d["type"] in ("pl", "pc"):
            gx1 = max(xb, xa + self.POSITION_LARGEUR_MIN_PX)
            ys = self._g_p_vers_y(d.get("stop", d["p1"]))
            return xa, gx1, min(ya, yb, ys), max(ya, yb, ys)
        return min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb)

    def _g_poignees_mesure(self, d, xa, ya, xb, yb):
        if d["type"] in ("pl", "pc"):
            gx1 = max(xb, xa + self.POSITION_LARGEUR_MIN_PX)
            return [("p1", (xa, ya)), ("p2", (gx1, yb)), ("ps", (gx1, self._g_p_vers_y(d.get("stop", d["p1"]))))]
        return [("p1", (xa, ya)), ("p2", (xb, yb))]

    def _g_bloc_texte(self, cv, x, y, texte, fond, anchor, tag):
        t_ = cv.create_text(x, y, text=texte, fill="white", font=("Segoe UI Semibold", 9), anchor=anchor, justify="center", tags=tag)
        bx = cv.bbox(t_)
        if bx:
            f_ = self._arrondi(cv, bx[0] - 6, bx[1] - 3, bx[2] + 6, bx[3] + 3, 5, fill=fond, outline="", tags=tag)
            cv.tag_raise(t_, f_)

    def _g_ecart_txt(self, p1, p2, sens=1):
        pts, pct = ecart_mesure(p1, p2)
        pts, pct = pts * sens, pct * sens
        dec = 1 if max(abs(p1), abs(p2)) > 100 else 3
        return "%s%s pts (%s %%)" % ("+" if pts >= 0 else "−", self._prix_fr(abs(pts), dec),
                                     ("%+.2f" % pct).replace(".", ",").replace("-", "−"))

    def _g_tracer_mesure(self, cv, d, couche, tag, xa, ya, xb, yb, coul, larg):
        geo = self._g_geo
        fond = self.TV["fond"]
        typ = d["type"]
        gx0, gx1, gy0, gy1 = self._g_cadre_mesure(d, xa, ya, xb, yb)
        dec = 1 if abs(d["p1"]) > 100 else 3
        if typ in ("pl", "pc"):
            sens = 1 if typ == "pl" else -1
            stop = d.get("stop", d["p1"])
            ys = self._g_p_vers_y(stop)
            vert, rouge = "#089981", "#f23645"
            if couche == "zone":
                cv.create_rectangle(gx0, min(ya, yb), gx1, max(ya, yb), fill=self._g_mixer(vert, fond, 0.28), outline="", tags=tag)
                cv.create_rectangle(gx0, min(ya, ys), gx1, max(ya, ys), fill=self._g_mixer(rouge, fond, 0.28), outline="", tags=tag)
            if couche == "ligne":
                cv.create_line(gx0, ya, gx1, ya, fill=coul, width=larg, tags=tag)
                cv.create_line(gx0, yb, gx1, yb, fill=vert, width=1, tags=tag)
                cv.create_line(gx0, ys, gx1, ys, fill=rouge, width=1, tags=tag)
                gain, risque = (d["p2"] - d["p1"]) * sens, (d["p1"] - stop) * sens
                ratio = ("%.2f" % (gain / risque)).replace(".", ",") if risque > 0 else "—"
                xm = (gx0 + gx1) / 2
                cote_obj = "s" if yb < ya else "n"
                self._g_bloc_texte(cv, xm, yb - 4 if cote_obj == "s" else yb + 4,
                                   "Objectif %s  ·  %s" % (self._prix_fr(d["p2"], dec), self._g_ecart_txt(d["p1"], d["p2"], sens)),
                                   vert, cote_obj, tag)
                self._g_bloc_texte(cv, xm, ys + 4 if cote_obj == "s" else ys - 4,
                                   "Stop %s  ·  %s" % (self._prix_fr(stop, dec), self._g_ecart_txt(d["p1"], stop, sens)),
                                   rouge, "n" if cote_obj == "s" else "s", tag)
                self._g_bloc_texte(cv, xm, ya, "%s %s  ·  ratio %s" % ("Achat" if sens > 0 else "Vente",
                                                                       self._prix_fr(d["p1"], dec), ratio), "#5d6b66", "center", tag)
            return [pt for _, pt in self._g_poignees_mesure(d, xa, ya, xb, yb)]
        hausse = d["p2"] >= d["p1"] if typ == "pp" else xb >= xa
        c_ = "#2962ff" if hausse else "#f23645"
        if couche == "zone" and tag != "apercu":
            cv.create_rectangle(gx0, gy0, gx1, gy1, fill=self._g_mixer(c_, fond, 0.22), outline="", tags=tag)
        if couche == "ligne":
            cv.create_rectangle(gx0, gy0, gx1, gy1, outline=c_, width=1, tags=tag)
            if typ == "pp":
                xm = (gx0 + gx1) / 2
                if abs(yb - ya) > 4:
                    cv.create_line(xm, ya, xm, yb, fill=c_, width=2, arrow="last", tags=tag)
                self._g_bloc_texte(cv, xm, gy0 - 6 if hausse else gy1 + 6,
                                   "%s → %s\n%s" % (self._prix_fr(d["p1"], dec), self._prix_fr(d["p2"], dec), self._g_ecart_txt(d["p1"], d["p2"])),
                                   c_, "s" if hausse else "n", tag)
            else:
                ym = (gy0 + gy1) / 2
                if abs(xb - xa) > 4:
                    cv.create_line(xa, ym, xb, ym, fill=c_, width=2, arrow="last", tags=tag)
                t1, t2 = (dt.datetime.fromisoformat(v) if isinstance(v, str) else v for v in (d["t1"], d["t2"]))
                nb = int(round((xb - xa) / max(geo["pas"], 0.5)))
                self._g_bloc_texte(cv, (gx0 + gx1) / 2, gy1 + 6, "%d barre%s  ·  %s" % (nb, "s" if abs(nb) > 1 else "", duree_lisible(t2 - t1)),
                                   c_, "n", tag)
        return [(xa, ya), (xb, yb)]

    def _g_tracer_dessins(self, cv, e, y, couche):
        sel = getattr(self, "_g_sel", None)
        dd = getattr(self, "_g_dd", None)
        if not self.cfg["g_dessins_vis"].get():
            if couche == "ligne":
                self.after_idle(self._g_apercu)
            return
        for k, d in enumerate(self.g_dessins.get(e.ind["code"], [])):
            if (dd and dd["k"] == k) or d.get("cache", False):
                continue
            self._g_tracer_un(cv, d, couche, sel=bool(sel and sel == (e.ind["code"], k)))
        if couche == "ligne":
            self.after_idle(self._g_apercu)

    def _g_apercu(self):
        cv = getattr(self, "g_cv", None)
        if cv is None:
            return
        cv.delete("apercu")
        if not getattr(self, "_g_geo", None):
            return
        d = getattr(self, "_g_en_cours", None)
        dd = getattr(self, "_g_dd", None)
        if dd:
            code, liste = self._g_liste_dessins()
            d = liste[dd["k"]] if 0 <= dd["k"] < len(liste) else None
        if d:
            self._g_tracer_un(cv, d, "zone", tag="apercu")
            self._g_tracer_un(cv, d, "ligne", tag="apercu")
            cv.tag_raise("croix")
        if getattr(self, "_g_en_cours", None):
            geo = self._g_geo
            it = cv.create_text(geo["mg"] + 10, geo["H"] - geo["mb"] - 8, anchor="sw", tags="apercu", fill="#ffffff",
                                font=("Segoe UI", 9, "bold"),
                                text="Tracé en cours : 2e clic pour le finir — Échap ou clic droit pour l'annuler")
            fond = cv.create_rectangle(cv.bbox(it), fill="#7b5ea7", outline="", tags="apercu")
            cv.tag_lower(fond, it)
        self._g_barre_flot_maj()


    def _g_gomme(self, ev):
        if getattr(self, "_g_en_cours", None):
            self._g_en_cours = None
            self._g_apercu()
            return
        if not getattr(self, "_g_geo", None):
            return
        al = self._g_alerte_sous(ev)
        if al is not None:
            m = tk.Menu(self.g_cv, tearoff=0)
            m.add_command(label="🔔 %s" % self._g_alerte_texte(al), state="disabled")
            m.add_command(label="Déplacer : glisser la ligne orange (ou son étiquette)", state="disabled")
            m.add_separator()
            m.add_command(label="⚙ Paramètres…", command=lambda: self._g_alerte_parametres(al["id"]))
            m.add_command(label="Supprimer cette alerte", command=lambda: self._g_alerte_supprimer(al["id"]))
            m.add_command(label="Gérer les alertes…", command=self._g_alerte_dialogue)
            try:
                m.tk_popup(ev.x_root, ev.y_root)
            finally:
                m.grab_release()
            return
        touche = self._g_toucher(ev.x, ev.y)
        if touche:
            code, _ = self._g_liste_dessins()
            self._g_sel = (code, touche[0])
            self._g_dessiner()
            self._g_menu_dessin(ev, touche[0])
        elif self._g_zone(ev) == "graphique":
            prix = self._g_point(ev.x, ev.y)[1]
            nom = self.cfg["g_actif"].get()
            m = tk.Menu(self.g_cv, tearoff=0)
            m.add_command(label="🔔 Alerte quand %s franchit %.2f" % (nom, prix), command=lambda: self._g_alerte_creer(nom, prix))
            m.add_command(label="🔔 Alerte à ce prix (choisir la condition)…", command=lambda: self._g_alerte_dialogue(prix))
            if getattr(self, "_g_presse", None):
                m.add_separator()
                m.add_command(label="Coller le dessin   (Ctrl+V)", command=self._g_coller)
            nb_caches = sum(1 for d_ in self._g_liste_dessins()[1] if d_.get("cache", False))
            if nb_caches:
                m.add_separator()
                m.add_command(label="Afficher les dessins masqués (%d)" % nb_caches, command=self._g_afficher_caches)
            try:
                m.tk_popup(ev.x_root, ev.y_root)
            finally:
                m.grab_release()

    def _g_menu_dessin(self, ev, k):
        code, liste = self._g_liste_dessins()
        if not (0 <= k < len(liste)):
            return
        d = liste[k]
        m = tk.Menu(self.g_cv, tearoff=0)
        m.add_command(label="Paramètres…", command=lambda: self._g_parametres(k))
        m.add_separator()
        mc = tk.Menu(m, tearoff=0)
        for nom, c in self.COULEURS_DESSIN:
            mc.add_command(label="■■■  " + nom, foreground=c, activeforeground=c, command=lambda c=c: self._g_appliquer("couleur", c, k))
        mc.add_separator()
        mc.add_command(label="Autre couleur…", command=lambda: self._g_autre_couleur(k))
        m.add_cascade(label="Couleur", menu=mc)
        me = tk.Menu(m, tearoff=0)
        for n in (1, 2, 3, 4):
            me.add_command(label=("● " if d.get("largeur", 2) == n else "   ") + "%d px" % n, command=lambda n=n: self._g_appliquer("largeur", n, k))
        m.add_cascade(label="Épaisseur", menu=me)
        ms = tk.Menu(m, tearoff=0)
        for n in self.TRAITS_DESSIN:
            ms.add_command(label=("● " if d.get("trait", "plein") == n else "   ") + n, command=lambda n=n: self._g_appliquer("trait", n, k))
        m.add_cascade(label="Style du trait", menu=ms)
        if d["type"] == "o":
            m.add_command(label=("✔ " if d.get("prolonge", True) else "    ") + "Prolonger vers la droite",
                          command=lambda: self._g_appliquer("prolonge", not d.get("prolonge", True), k))
        m.add_separator()
        if d["type"] in ("h", "rh", "o"):
            m.add_command(label="🔔 Ajouter une alerte sur cette ligne", command=lambda: self._g_alerte_dessin(k))
        mo = tk.Menu(m, tearoff=0)
        for lib, ou in (("Mettre au premier plan", "premier"), ("Avancer d'un cran", "avancer"), ("Reculer d'un cran", "reculer"),
                        ("Mettre à l'arrière-plan", "arriere")):
            mo.add_command(label=lib, command=lambda ou=ou: self._g_ordre(k, ou))
        m.add_cascade(label="Ordre d'affichage", menu=mo)
        m.add_command(label="Cloner   (Ctrl+D)", command=lambda: self._g_dupliquer(k))
        m.add_command(label="Copier   (Ctrl+C)", command=lambda: self._g_copier(k))
        m.add_separator()
        verrou = d.get("verrou", False)
        m.add_command(label="🔓 Déverrouiller" if verrou else "🔒 Verrouiller", command=lambda: self._g_basculer(k, "verrou"))
        m.add_command(label="Masquer", command=lambda: self._g_basculer(k, "cache"))
        m.add_separator()
        m.add_command(label="Supprimer   (Suppr)", command=lambda: self._g_supprimer(k))
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def _g_appliquer(self, cle, val, k=None):
        code, liste = self._g_liste_dessins()
        if k is None:
            sel = getattr(self, "_g_sel", None)
            k = sel[1] if sel and sel[0] == code else None
        if k is not None and 0 <= k < len(liste):
            liste[k][cle] = val
        if cle != "prolonge":
            self._g_style()[cle] = val
        self._g_barre_style_maj()
        self._g_dessins_sauver()
        self._g_dessiner()

    def _g_autre_couleur(self, k=None):
        from tkinter import colorchooser
        c = colorchooser.askcolor(color=self._g_style()["couleur"], title="Couleur du dessin")[1]
        if c:
            self._g_appliquer("couleur", c, k)

    CLES_PRIX_DESSIN = ("p1", "p2", "p3", "p4", "p5", "p6", "p7", "stop")

    def _g_decaler_prix(self, d, dec):
        for c_ in self.CLES_PRIX_DESSIN:
            if c_ in d:
                d[c_] = round(d[c_] + dec, 4)

    def _g_dupliquer(self, k):
        code, liste = self._g_liste_dessins()
        if 0 <= k < len(liste):
            d = dict(liste[k])
            pas_p = (self._g_geo["hi"] - self._g_geo["lo"]) * 0.03 if getattr(self, "_g_geo", None) else 0
            self._g_decaler_prix(d, pas_p)
            liste.append(d)
            self._g_sel = (code, len(liste) - 1)
            self._g_dessins_sauver()
            self._g_dessiner()

    def _g_supprimer(self, k=None):
        code, liste = self._g_liste_dessins()
        if k is None:
            sel = getattr(self, "_g_sel", None)
            k = sel[1] if sel and sel[0] == code else None
            if k is not None and 0 <= k < len(liste) and liste[k].get("verrou", False):
                self.bell()
                return
            if k is None and getattr(self, "_g_mes", None):
                self._g_mes = None
                self._g_mesure_tracer()
                return
        if k is not None and 0 <= k < len(liste):
            del liste[k]
            self._g_sel, self._g_dd = None, None
            self._g_dessins_sauver()
            self._g_dessiner()


    def _g_sel_k(self):
        code, liste = self._g_liste_dessins()
        sel = getattr(self, "_g_sel", None)
        return sel[1] if sel and sel[0] == code and 0 <= sel[1] < len(liste) else None

    def _g_ordre(self, k, ou):
        code, liste = self._g_liste_dessins()
        if not (0 <= k < len(liste)):
            return
        n = {"premier": len(liste) - 1, "avancer": min(k + 1, len(liste) - 1), "reculer": max(k - 1, 0), "arriere": 0}[ou]
        liste.insert(n, liste.pop(k))
        self._g_sel = (code, n)
        self._g_dessins_sauver()
        self._g_dessiner()

    def _g_basculer(self, k, cle):
        code, liste = self._g_liste_dessins()
        if not (0 <= k < len(liste)):
            return
        d = liste[k]
        if d.get(cle, False):
            d.pop(cle, None)
        else:
            d[cle] = True
        if cle == "cache":
            self._g_sel, self._g_dd = None, None
        self._g_dessins_sauver()
        self._g_dessiner()

    def _g_afficher_caches(self):
        code, liste = self._g_liste_dessins()
        for d in liste:
            d.pop("cache", None)
        self._g_dessins_sauver()
        self._g_dessiner()

    def _g_copier(self, k=None):
        code, liste = self._g_liste_dessins()
        k = self._g_sel_k() if k is None else k
        if k is not None and 0 <= k < len(liste):
            self._g_presse = {"d": json.loads(json.dumps(liste[k])), "code": code}

    def _g_coller(self):
        pr = getattr(self, "_g_presse", None)
        code, liste = self._g_liste_dessins()
        geo = getattr(self, "_g_geo", None)
        if not pr or code is None or not geo:
            return
        d = json.loads(json.dumps(pr["d"]))
        d.pop("verrou", None)
        d.pop("cache", None)
        lo, hi = geo["lo"], geo["hi"]
        prix = [d[c_] for c_ in self.CLES_PRIX_DESSIN if c_ in d]
        if min(prix) > hi or max(prix) < lo:
            dec = (lo + hi) / 2 - sum(prix) / len(prix)
        else:
            dec = (hi - lo) * 0.03 if pr["code"] == code else 0.0
        self._g_decaler_prix(d, dec)
        liste.append(d)
        self._g_sel = (code, len(liste) - 1)
        self._g_dessins_sauver()
        self._g_dessiner()

    def _g_parametres(self, k):
        code, liste = self._g_liste_dessins()
        if not (0 <= k < len(liste)):
            return
        d = liste[k]
        f = tk.Toplevel(self)
        f.title("Paramètres du dessin")
        f.transient(self)
        f.resizable(False, False)
        cadre = ttk.Frame(f, padding=12)
        cadre.pack(fill="both")
        champs = {}
        lignes = [("p1", "Prix 1" if "p2" in d else "Prix")] + ([("p2", "Prix 2")] if "p2" in d else [])
        if d["type"] == "v":
            lignes = []
        for i, (cle, lib) in enumerate(lignes):
            ttk.Label(cadre, text=lib).grid(row=i, column=0, sticky="w", pady=3)
            v = tk.StringVar(value=("%.2f" % d[cle]).replace(".", ","))
            ttk.Entry(cadre, textvariable=v, width=12).grid(row=i, column=1, sticky="w", padx=8)
            champs[cle] = v
        r = len(lignes)
        v_texte = None
        if "texte" in d:
            ttk.Label(cadre, text="Texte").grid(row=r, column=0, sticky="w", pady=3)
            v_texte = tk.StringVar(value=d["texte"])
            ttk.Entry(cadre, textvariable=v_texte, width=34).grid(row=r, column=1, sticky="w", padx=8)
            r += 1
        coul = tk.StringVar(value=d.get("couleur") or self._g_style()["couleur"])
        pastille = tk.Label(cadre, text="      ", bg=coul.get(), relief="solid", bd=1, cursor="hand2")
        ttk.Label(cadre, text="Couleur").grid(row=r, column=0, sticky="w", pady=3)
        pastille.grid(row=r, column=1, sticky="w", padx=8)

        def choisir_couleur(_e=None):
            from tkinter import colorchooser
            c = colorchooser.askcolor(color=coul.get(), title="Couleur du dessin", parent=f)[1]
            if c:
                coul.set(c)
                pastille.config(bg=c)
        pastille.bind("<Button-1>", choisir_couleur)
        larg = tk.StringVar(value="%d px" % int(d.get("largeur", 2)))
        ttk.Label(cadre, text="Épaisseur").grid(row=r + 1, column=0, sticky="w", pady=3)
        ttk.Combobox(cadre, textvariable=larg, values=["1 px", "2 px", "3 px", "4 px"], state="readonly", width=8).grid(
            row=r + 1, column=1, sticky="w", padx=8)
        trait = tk.StringVar(value=d.get("trait", "plein"))
        ttk.Label(cadre, text="Style du trait").grid(row=r + 2, column=0, sticky="w", pady=3)
        ttk.Combobox(cadre, textvariable=trait, values=list(self.TRAITS_DESSIN), state="readonly", width=10).grid(
            row=r + 2, column=1, sticky="w", padx=8)
        erreur = ttk.Label(cadre, text="", foreground="#b3261e")
        erreur.grid(row=r + 3, column=0, columnspan=2, sticky="w")

        def valider():
            nouv = {}
            for cle, v in champs.items():
                try:
                    x = float(v.get().replace(" ", "").replace("\u202f", "").replace(",", "."))
                except ValueError:
                    erreur.config(text="Prix illisible : %s" % v.get()[:20])
                    return
                if not (x > 0 and math.isfinite(x)):
                    erreur.config(text="Le prix doit être positif.")
                    return
                nouv[cle] = round(x, 4)
            d.update(nouv)
            if v_texte is not None and v_texte.get().strip():
                d["texte"] = v_texte.get().strip()[:300]
            d["couleur"], d["largeur"], d["trait"] = coul.get(), int(larg.get().split()[0]), trait.get()
            self._g_dessins_sauver()
            self._g_dessiner()
            f.destroy()
        b = ttk.Frame(cadre)
        b.grid(row=r + 4, column=0, columnspan=2, pady=(8, 0), sticky="e")
        ttk.Button(b, text="Annuler", command=f.destroy).pack(side="right")
        ttk.Button(b, text="OK", command=valider).pack(side="right", padx=6)
        f.bind("<Return>", lambda e: valider())
        f.bind("<Escape>", lambda e: f.destroy())
        self._g_param_fen = f

    def _g_alerte_dessin(self, k):
        code, liste = self._g_liste_dessins()
        e = self._espace_nom(self.cfg["g_actif"].get())
        if not (0 <= k < len(liste)) or e is None:
            return
        d = liste[k]
        if d["type"] in ("h", "rh"):
            self._g_alerte_creer(e.ind["nom"], d["p1"], msg="ligne horizontale")
            return
        if d["type"] != "o":
            return
        ut = self.cfg["g_ut"].get() if self.cfg["g_ut"].get() in UT_GRAPHIQUE else "5m"
        iso = lambda v: v if isinstance(v, str) else v.isoformat()
        a = {"id": "%.6f" % time.time(), "actif": e.ind["nom"], "prix": 0.0, "cond": "croise", "msg": "",
             "active": True, "cree": dt.datetime.now().isoformat(timespec="seconds"),
             "ligne": {"t1": iso(d["t1"]), "p1": d["p1"], "t2": iso(d["t2"]), "p2": d["p2"], "ut": ut}}
        n = self._g_niveau_alerte(a)
        if n is None:
            return
        a["prix"] = round(n, 4)
        self._g_alertes_ecrire(self._g_alertes() + [a])
        self._g_dessiner()

    def _g_alertes_lignes_tracer(self):
        cv, geo = getattr(self, "g_cv", None), getattr(self, "_g_geo", None)
        if cv is None:
            return
        cv.delete("alerteligne")
        if not geo or not geo["bars"]:
            return
        ut = self.cfg["g_ut"].get() if self.cfg["g_ut"].get() in UT_GRAPHIQUE else "5m"
        x0, x1 = geo["mg"], geo["W"] - geo["md"]
        for a in self._g_alertes():
            L = a.get("ligne")
            if not (L and a.get("active") and a["actif"] == geo["nom"] and L.get("ut") == ut):
                continue
            try:
                t1, t2 = dt.datetime.fromisoformat(L["t1"]), dt.datetime.fromisoformat(L["t2"])
                xa, ya = self._g_t_vers_x(t1), self._g_p_vers_y(L["p1"])
                xb, yb = self._g_t_vers_x(t2), self._g_p_vers_y(L["p2"])
            except (KeyError, ValueError, TypeError):
                continue
            if abs(xb - xa) < 1e-6:
                continue
            pente = (yb - ya) / (xb - xa)
            xd = max(xa, x0)
            cv.create_line(xd, ya + pente * (xd - xa), x1, ya + pente * (x1 - xa), fill="#ff9800", dash=(6, 4), width=2,
                           tags="alerteligne")
            n = self._g_niveau_alerte(a)
            if n is not None and geo["lo"] <= n <= geo["hi"]:
                yn = self._g_p_vers_y(n)
                cv.create_rectangle(x1 + 1, yn - 8, x1 + 74, yn + 8, fill="#ff9800", outline="", tags="alerteligne")
                cv.create_text(x1 + 4, yn, text="🔔 %.1f" % n, anchor="w", fill="#ffffff", font=("Segoe UI", 8, "bold"),
                               tags="alerteligne")
        cv.tag_raise("croix")

    def _g_apres_trace(self):
        self._g_alertes_lignes_tracer()
        self._g_barre_flot_maj()

    def _g_barre_flot_maj(self):
        cv = getattr(self, "g_cv", None)
        if cv is None:
            return
        barre = getattr(self, "g_barre_flot", None)
        k, geo = self._g_sel_k(), getattr(self, "_g_geo", None)
        code, liste = self._g_liste_dessins()
        ok = (k is not None and geo is not None and self.cfg["g_dessins_vis"].get() and not getattr(self, "_g_dd", None)
              and not getattr(self, "_g_en_cours", None) and not liste[k].get("cache", False))
        if not ok:
            if barre is not None:
                barre.place_forget()
            return
        d = liste[k]
        cle = (code, k, d["type"], d.get("verrou", False), d.get("couleur"), d.get("largeur"), d.get("trait"))
        if barre is None or getattr(self, "_g_barre_flot_cle", None) != cle:
            if barre is not None:
                barre.destroy()
            barre = self.g_barre_flot = tk.Frame(cv, bg="#ffffff", highlightthickness=1, highlightbackground="#c9ccd6")
            self._g_barre_flot_cle = cle

            def bt(texte, cmd, bulle, **kw):
                b = tk.Label(barre, text=texte, bg=kw.pop("bg", "#ffffff"), cursor="hand2", padx=6, pady=3,
                             font=kw.pop("font", ("Segoe UI Emoji", 11)), **kw)
                b.pack(side="left", padx=1, pady=1)
                b.bind("<Button-1>", lambda e: cmd(e))
                b.bind("<Enter>", lambda e: (e.widget.config(bg="#eef1f7") if e.widget.cget("bg") == "#ffffff" else None,
                                             self._g_bulle(e.widget, bulle)))
                b.bind("<Leave>", lambda e: (e.widget.config(bg="#ffffff") if e.widget.cget("bg") == "#eef1f7" else None,
                                             self._g_bulle(None, "")))
                return b
            bt("   ", lambda e: self._g_menu_couleurs(e), "Couleur", bg=d.get("couleur") or self._g_style()["couleur"],
               relief="solid", bd=1, font=("Segoe UI", 8))
            bt("%d px" % int(d.get("largeur", 2)), lambda e: self._g_flot_menu(e, "largeur"), "Épaisseur", font=("Segoe UI", 9, "bold"))
            bt({"plein": "━", "tirets": "╍", "pointillés": "┈"}.get(d.get("trait", "plein"), "━"), lambda e: self._g_flot_menu(e, "trait"),
               "Style du trait", font=("Segoe UI Symbol", 11))
            if d["type"] in ("h", "rh", "o"):
                bt("🔔", lambda e: self._g_alerte_dessin(self._g_sel_k()), "Ajouter une alerte sur cette ligne")
            bt("🔒" if d.get("verrou", False) else "🔓", lambda e: self._g_basculer(self._g_sel_k(), "verrou"),
               "Déverrouiller" if d.get("verrou", False) else "Verrouiller (empêche de le déplacer)")
            bt("🙈", lambda e: self._g_basculer(self._g_sel_k(), "cache"), "Masquer ce dessin (clic droit dans le vide pour le réafficher)")
            bt("⧉", lambda e: self._g_dupliquer(self._g_sel_k()), "Cloner (Ctrl+D)", font=("Segoe UI Symbol", 11))
            bt("🗑", lambda e: self._g_supprimer(self._g_sel_k()), "Supprimer")
            bt("⋯", lambda e: self._g_menu_dessin(e, self._g_sel_k()), "Plus : paramètres, ordre, copier…", font=("Segoe UI", 11, "bold"))
        try:
            xa, ya, xb, yb = self._g_ecran(d)
        except (KeyError, ValueError, TypeError):
            barre.place_forget()
            return
        barre.update_idletasks()
        lb, hb = barre.winfo_reqwidth(), barre.winfo_reqheight()
        x0, x1, yh, yb_ = geo["mg"], geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        if d["type"] == "h":
            xa = (x0 + x1) / 2 - lb / 2
        elif d["type"] == "v":
            ya = yh + 40
        haut = min(ya, yb) if yb is not None else ya
        y = haut - hb - 14
        if y < yh + 2:
            y = (max(ya, yb) if yb is not None else ya) + 14
        x = min(xa, xb) if xb is not None else xa
        x = max(x0 + 4, min(x1 - lb - 4, x))
        y = max(yh + 2, min(yb_ - hb - 2, y))
        barre.place(x=int(x), y=int(y))
        barre.lift()

    def _g_flot_menu(self, ev, cle):
        m = tk.Menu(self.g_cv, tearoff=0)
        valeurs = (1, 2, 3, 4) if cle == "largeur" else list(self.TRAITS_DESSIN)
        for v in valeurs:
            m.add_command(label=("%d px" % v) if cle == "largeur" else v, command=lambda v=v: self._g_appliquer(cle, v))
        try:
            m.tk_popup(ev.x_root, ev.y_root + 14)
        finally:
            m.grab_release()


    def _g_mesure_clic(self, ev):
        m = getattr(self, "_g_mes", None)
        if m is not None and not m["fini"]:
            self._g_mesure_finir(ev)
            return
        if m is not None:
            self._g_mes = None
        else:
            t, p = self._g_point(ev.x, ev.y)
            self._g_mes = {"t1": t, "p1": p, "t2": t, "p2": p, "fini": False, "appui": (ev.x, ev.y), "nom": self._g_geo["nom"]}
        self._g_mesure_tracer()

    def _g_mesure_suivre(self, ev):
        m = getattr(self, "_g_mes", None)
        if not m or m["fini"] or not getattr(self, "_g_geo", None):
            return False
        m["t2"], m["p2"] = self._g_point(ev.x, ev.y)
        self._g_mesure_tracer()
        return True

    def _g_mesure_finir(self, ev):
        m = self._g_mes
        m["t2"], m["p2"] = self._g_point(ev.x, ev.y)
        m["fini"] = True
        m.pop("appui", None)
        if self.g_outil.get() == "Mesurer" and not (getattr(self, "g_garder", None) is not None and self.g_garder.get()):
            self.g_outil.set("↖")
            self.g_barre_outil.rafraichir()
        self._g_mesure_tracer()

    def _g_mesure_tracer(self):
        cv = getattr(self, "g_cv", None)
        if cv is None:
            return
        cv.delete("mesure")
        m, geo = getattr(self, "_g_mes", None), getattr(self, "_g_geo", None)
        if not m or not geo or not geo["bars"]:
            return
        if m.get("nom") != geo["nom"]:
            self._g_mes = None
            return
        x1, y1 = self._g_t_vers_x(m["t1"]), self._g_p_vers_y(m["p1"])
        x2, y2 = self._g_t_vers_x(m["t2"]), self._g_p_vers_y(m["p2"])
        pts, pct = ecart_mesure(m["p1"], m["p2"])
        coul, fond = ("#2962ff", "#9db4ff") if pts >= 0 else ("#f23645", "#f9a8b0")
        cv.create_rectangle(x1, y1, x2, y2, fill=fond, outline=coul, stipple="gray25", tags="mesure")
        xm, ym = (x1 + x2) / 2, (y1 + y2) / 2
        if abs(y2 - y1) > 4:
            cv.create_line(xm, y1, xm, y2, fill=coul, width=2, arrow="last", tags="mesure")
        if abs(x2 - x1) > 4:
            cv.create_line(x1, ym, x2, ym, fill=coul, width=2, arrow="last", tags="mesure")
        nb = int(round((x2 - x1) / max(geo["pas"], 0.5)))
        dec = 1 if max(abs(m["p1"]), abs(m["p2"])) > 100 else 3
        l0 = "%s → %s" % (self._prix_fr(m["p1"], dec), self._prix_fr(m["p2"], dec))
        l1 = "%s%s  (%s %%)" % ("+" if pts >= 0 else "−", self._prix_fr(abs(pts), dec), ("%+.2f" % pct).replace(".", ",").replace("-", "−"))
        l2 = "%d barre%s, %s" % (nb, "s" if abs(nb) > 1 else "", duree_lisible(m["t2"] - m["t1"]))
        bord = min(y1, y2) - 10 if pts >= 0 else max(y1, y2) + 10
        yt = max(geo["mh"] + 60, bord) if pts >= 0 else min(geo["H"] - geo["mb"] - 60, bord)
        tx = cv.create_text(xm, yt, text=l0 + "\n" + l1 + "\n" + l2, justify="center", fill="white",
                            font=("Segoe UI Semibold", 10), anchor="s" if pts >= 0 else "n", tags="mesure")
        bx = cv.bbox(tx)
        if bx:
            fd = self._arrondi(cv, bx[0] - 8, bx[1] - 4, bx[2] + 8, bx[3] + 4, 6, fill=coul, outline="", tags="mesure")
            cv.tag_raise(tx, fd)
        cv.tag_raise("croix")


    RP_VITESSES = {"0,5 bougie / s": 2000, "1 bougie / s": 1000, "2 bougies / s": 500, "4 bougies / s": 250, "10 bougies / s": 100}
    RP_VIDE = 10
    RP_FOND = "#efe6fb"
    JOURS_COURTS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")

    def _rp_actif(self):
        return bool(getattr(self, "_g_replay", None))

    def _rp_choix(self):
        r = getattr(self, "_g_replay", None)
        return bool(r and r.get("choix"))

    def _rp_t(self):
        r = getattr(self, "_g_replay", None)
        return r["t"] if r and not r.get("choix") and r.get("t") else None

    def _rp_barre_creer(self, o):
        f = self.g_rp_barre = tk.Frame(o, bg=self.RP_FOND)
        tk.Label(f, text="⏪ REPLAY", bg=self.RP_FOND, fg="#6a3fb5", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(8, 6))

        def bt(txt, cmd, coul, bulle, side="left"):
            b = bouton(f, txt, cmd, coul)
            b.pack(side=side, padx=2, pady=3)
            b.bind("<Enter>", lambda e: self._g_bulle(e.widget, bulle), add="+")
            b.bind("<Leave>", lambda e: self._g_bulle(None, ""), add="+")
            return b
        bt("📍 Départ", self._rp_choisir, "violet", "Choisir une autre bougie de départ (clic sur le graphique)")
        bt("◀", lambda: self._rp_pas(-1), "gris", "Reculer d'une bougie (Maj + ←)")
        self.g_rp_lect = bt("▶ Lecture", self._rp_lecture, "vert", "Lecture / pause (Espace)")
        bt("▶|", lambda: self._rp_pas(+1), "gris", "Avancer d'une bougie (Maj + →)")
        self.g_rp_vit = tk.StringVar(value="1 bougie / s")
        ttk.Combobox(f, textvariable=self.g_rp_vit, values=list(self.RP_VITESSES), width=14, state="readonly").pack(side="left", padx=6)
        self.g_rp_heure = tk.Label(f, text="", bg=self.RP_FOND, fg="#131722", font=("Segoe UI", 10, "bold"))
        self.g_rp_heure.pack(side="left", padx=6)
        bt("✕ Quitter le Replay", self._rp_quitter, "orange", "Revenir au direct", side="right")
        self.g_rp_pos = tk.Label(f, text="", bg=self.RP_FOND, font=("Segoe UI", 10))
        self.g_rp_pos.pack(side="right", padx=6)
        bt("✕ Clôturer", self._rp_cloturer, "gris", "Fermer le trade d'entraînement au cours affiché", side="right")
        bt("▼ Vente", lambda: self._rp_ouvrir("vente"), "rouge", "Trade d'entraînement : vendre au cours affiché (rien n'est passé)", side="right")
        bt("▲ Achat", lambda: self._rp_ouvrir("achat"), "vert", "Trade d'entraînement : acheter au cours affiché (rien n'est passé)", side="right")

    def _rp_heure_txt(self, t):
        return "%s %s" % (self.JOURS_COURTS[t.weekday()], t.strftime("%d/%m/%y %H:%M"))

    def _rp_bouton(self):
        if self.nb.select() != str(self.onglet_graph):
            self.nb.select(self.onglet_graph)
        self._rp_choisir()

    def _rp_choisir(self):
        self._rp_pause()
        r = getattr(self, "_g_replay", None) or {"t": None, "lecture": False, "after": None, "pos": None, "trades": []}
        r["choix"], r["fin"] = True, False
        self._g_replay = r
        self._g_en_cours, self._g_dd, self._g_mes, self._g_sel = None, None, None, None
        self.g_outil.set("↖")
        self.g_barre_outil.rafraichir()
        self._rp_maj()
        self._g_dessiner()
        self.g_cv.focus_set()

    def _rp_annuler_choix(self):
        r = self._g_replay
        if r and r.get("t"):
            r["choix"] = False
            r.pop("appui", None)
            self._rp_maj()
            self._g_dessiner()
        else:
            self._rp_quitter()

    def _rp_poser(self, ev):
        geo = getattr(self, "_g_geo", None)
        if not geo or not geo["bars"]:
            return
        i = max(0, min(len(geo["bars"]) - 1, int((ev.x - geo["mg"] - 5) / geo["pas"])))
        t = fin_bougie(geo["bars"][i]["t"], geo["ut"])
        if t > dt.datetime.now():
            self.bell()
            return
        self._rp_aller(t)

    def _rp_aller(self, t):
        r = self._g_replay
        r.update(t=t, choix=False, fin=False)
        r.pop("appui", None)
        self.g_decal = -self.RP_VIDE
        self._rp_maj()
        self._g_dessiner()

    def _rp_pas(self, sens):
        r = getattr(self, "_g_replay", None)
        if not r or r.get("choix") or not r.get("t"):
            return False
        e = self._espace_nom(self.cfg["g_actif"].get())
        if e is None:
            return False
        ut = self.cfg["g_ut"].get() if self.cfg["g_ut"].get() in UT_GRAPHIQUE else "5m"
        barres = e._tdb_bougies(ut)
        if sens > 0:
            nt = replay_suivant(barres, ut, r["t"], dt.datetime.now())
            if nt is None:
                self._rp_pause()
                r["fin"] = True
                self._rp_maj()
                self.bell()
                return False
        else:
            nt = replay_precedent(barres, ut, r["t"])
            if nt is None:
                self.bell()
                return False
        r["t"], r["fin"] = nt, False
        self._rp_maj()
        self._g_dessiner()
        return True

    def _rp_lecture(self):
        r = getattr(self, "_g_replay", None)
        if not r or r.get("choix") or not r.get("t"):
            return
        if r.get("lecture"):
            self._rp_pause()
            return
        r["lecture"] = True
        self._rp_maj()
        self._rp_tic()

    def _rp_tic(self):
        r = getattr(self, "_g_replay", None)
        if not r:
            return
        r["after"] = None
        if not r.get("lecture"):
            return
        if self._rp_pas(+1) and r.get("lecture"):
            r["after"] = self.after(self.RP_VITESSES.get(self.g_rp_vit.get(), 1000), self._rp_tic)

    def _rp_pause(self):
        r = getattr(self, "_g_replay", None)
        if not r:
            return
        if r.get("after"):
            try:
                self.after_cancel(r["after"])
            except tk.TclError:
                pass
        r["after"], r["lecture"] = None, False
        self._rp_maj()

    def _rp_quitter(self):
        self._rp_pause()
        self._g_replay = None
        self.g_decal = 0
        self._rp_maj()
        self._g_dessiner()

    def _rp_cours(self, nom):
        r, e = self._g_replay, self._espace_nom(nom)
        if not r or not r.get("t") or e is None:
            return None
        b = e._tdb_bougies("5m", jusqua=r["t"])
        if b:
            return b[-1]["c"]
        geo = getattr(self, "_g_geo", None)
        return geo["bars"][-1]["c"] if geo and geo["bars"] and geo["nom"] == nom else None

    def _rp_ouvrir(self, sens):
        r = getattr(self, "_g_replay", None)
        if not r or r.get("choix") or not r.get("t"):
            return
        if r.get("pos"):
            self.bell()
            return
        nom = self.cfg["g_actif"].get()
        c = self._rp_cours(nom)
        if c is None:
            self.bell()
            return
        r["pos"] = {"sens": sens, "entree": c, "actif": nom, "t": r["t"]}
        self._rp_maj()
        self._g_dessiner()

    def _rp_cloturer(self):
        r = getattr(self, "_g_replay", None)
        if not r or not r.get("pos"):
            return
        p = r["pos"]
        c = self._rp_cours(p["actif"])
        if c is None:
            self.bell()
            return
        r["trades"].append(resultat_simule(p["sens"], p["entree"], c)[0])
        r["pos"] = None
        self._rp_maj()
        self._g_dessiner()

    def _rp_maj(self):
        if getattr(self, "g_btn_replay", None) is not None:
            self.g_btn_replay.rafraichir()
        f = getattr(self, "g_rp_barre", None)
        if f is None:
            return
        r = getattr(self, "_g_replay", None)
        if not r:
            if f.winfo_ismapped():
                f.pack_forget()
            return
        if not f.winfo_ismapped():
            f.pack(fill="x", pady=(4, 0), before=self.g_zone)
        if r.get("choix"):
            txt = "Clique sur la bougie de départ"
        elif r.get("fin"):
            txt = "%s — fin : c'est le direct" % self._rp_heure_txt(r["t"])
        else:
            txt = self._rp_heure_txt(r["t"])
        self.g_rp_heure.config(text=txt)
        self.g_rp_lect.config(text="⏸ Pause" if r.get("lecture") else "▶ Lecture")
        morceaux = []
        p = r.get("pos")
        if p:
            c = self._rp_cours(p["actif"])
            if c is not None:
                pts, pct = resultat_simule(p["sens"], p["entree"], c)
                morceaux.append("%s %s %s → %+.1f pts (%+.2f %%)" % ("Achat" if p["sens"] == "achat" else "Vente", p["actif"],
                                                                      self._prix_fr(p["entree"], 1), pts, pct))
        if r.get("trades"):
            tr = r["trades"]
            morceaux.append("Bilan : %d trade%s, %+.1f pts" % (len(tr), "s" if len(tr) > 1 else "", sum(tr)))
        self.g_rp_pos.config(text=("   ·   ".join(morceaux)).replace(".", ","))

    def _rp_survol(self, cx, geo):
        cv = self.g_cv
        x = cx + geo["pas"] / 2
        x1, y0, y1 = geo["W"] - geo["md"], geo["mh"], geo["H"] - geo["mb"]
        if x < x1:
            cv.create_rectangle(x, y0, x1, y1, fill="#6a3fb5", stipple="gray12", outline="", tags="croix")
        cv.create_line(x, y0, x, y1, fill="#6a3fb5", width=2, tags="croix")
        cv.create_text(x + (6 if x < (geo["mg"] + x1) / 2 else -6), y0 + 8, anchor="nw" if x < (geo["mg"] + x1) / 2 else "ne",
                       text="Départ du Replay ici : clic", fill="#6a3fb5", font=("Segoe UI", 9, "bold"), tags="croix")

    def _rp_tracer(self, cv, y, lo, hi, W, H, mg, md, mb):
        r = getattr(self, "_g_replay", None)
        if not r:
            return
        if r.get("choix"):
            lignes = ["⏪ REPLAY — clique sur la bougie de départ (glisser = faire défiler · Échap = annuler)"]
        else:
            lignes = ["⏪ REPLAY · %s · cours passés — la liste et le titre restent en direct" % self._rp_heure_txt(r["t"])]
            masques = [n for n in INDIC_BASE if n not in INDIC_SURS_EN_REPLAY and self._g_actif(n)]
            if masques:
                lignes.append("Masqués pendant le Replay (ils liraient la suite) : " + ", ".join(masques))
        k = cv.create_text((mg + W - md) / 2, H - mb - 26, anchor="s", text="\n".join(lignes), justify="center", fill="white",
                           font=("Segoe UI", 9, "bold"), tags="replay")
        b = cv.bbox(k)
        if b:
            cv.tag_lower(cv.create_rectangle(b[0] - 10, b[1] - 3, b[2] + 10, b[3] + 3, fill="#6a3fb5", outline="", tags="replay"), k)
        p = r.get("pos")
        if p and not r.get("choix") and p["actif"] == self.cfg["g_actif"].get() and lo <= p["entree"] <= hi:
            c_ = "#089981" if p["sens"] == "achat" else "#f23645"
            yp = y(p["entree"])
            cv.create_line(mg, yp, W - md, yp, fill=c_, width=2, dash=(6, 3), tags="replay")
            cours = self._rp_cours(p["actif"])
            pts = resultat_simule(p["sens"], p["entree"], cours)[0] if cours is not None else 0.0
            cv.create_text(mg + 8, yp - 3, anchor="sw", fill=c_, font=("Segoe UI", 9, "bold"), tags="replay",
                           text=("%s %s · %+.1f pts" % ("Achat" if p["sens"] == "achat" else "Vente", self._prix_fr(p["entree"], 1), pts)).replace(".", ","))

    def _g_echap(self, ev=None):
        if self._rp_choix():
            self._rp_annuler_choix()
            return
        self._g_en_cours, self._g_dd, self._g_sel, self._g_mes = None, None, None, None
        self.g_outil.set("↖")
        self.g_barre_outil.rafraichir()
        self.g_cv.config(cursor="crosshair")
        self._g_dessiner()

    def _g_barre_style(self, parent, vertical=False):
        if vertical:
            place = lambda w, **kw: w.pack(side="top", fill="x", padx=4, pady=2)
        else:
            place = lambda w, **kw: w.pack(side="left", **kw)
        self.g_pastille = tk.Label(parent, text="   ", relief="solid", bd=1, cursor="hand2")
        place(self.g_pastille, padx=(8, 2), ipady=1)
        self.g_pastille.bind("<Button-1>", lambda ev: self._g_menu_couleurs(ev))
        self.g_aimant = tk.BooleanVar(value=bool(self._g_style().get("aimant", False)))
        self.g_garder = tk.BooleanVar(value=False)
        if vertical:
            self.g_pastille.pack_forget()
            self.g_pastille = bouton_plat(parent, "", lambda: self._g_menu_couleurs(types.SimpleNamespace(
                x_root=self.g_pastille.winfo_rootx() + self.g_pastille.winfo_width() + 2, y_root=self.g_pastille.winfo_rooty() - 12)),
                "Couleur des dessins", self, icone=lambda: "couleur:" + self._g_style()["couleur"])
            place(self.g_pastille)

            def menu_sous(w, valeurs, libelle, cle):
                m = tk.Menu(w, tearoff=0)
                for v in valeurs:
                    m.add_command(label=libelle(v), command=lambda v=v: self._g_appliquer(cle, v))
                try:
                    m.tk_popup(w.winfo_rootx() + w.winfo_width() + 2, w.winfo_rooty())
                finally:
                    m.grab_release()
            police = ("Segoe UI Symbol", 11)
            self.g_mb_larg = bouton_plat(parent, "2", lambda: menu_sous(self.g_mb_larg, (1, 2, 3, 4), lambda n: "%d px" % n, "largeur"),
                                         "Épaisseur du trait", self, police=("Segoe UI", 9, "bold"),
                                         icone=lambda: "largeur:%d" % int(self._g_style()["largeur"]))
            self.g_mb_trait = bouton_plat(parent, "━", lambda: menu_sous(self.g_mb_trait, list(self.TRAITS_DESSIN),
                                                                        lambda n: "%s   %s" % (self.ICONES_TRAITS[n], n), "trait"),
                                          "Style du trait (plein, tirets, pointillés)", self, police=police,
                                          icone=lambda: "trait:" + self._g_style()["trait"])

            def basculer(var, cle=None):
                var.set(not var.get())
                if cle:
                    self._g_style()[cle] = var.get()
                    self._g_dessins_sauver()
                self._g_barre_style_maj()
            self.g_btn_aimant = bouton_plat(parent, "🧲", lambda: basculer(self.g_aimant, "aimant"),
                                            "Aimant : les points se collent au haut / bas / ouverture / clôture des bougies",
                                            self, allume=self.g_aimant.get, police=police, icone="aimant")
            self.g_btn_garder = bouton_plat(parent, "📌", lambda: basculer(self.g_garder),
                                            "Garder l'outil : enchaîner plusieurs dessins sans revenir à la flèche",
                                            self, allume=self.g_garder.get, police=police, icone="garder")
            for w_ in (self.g_mb_larg, self.g_mb_trait, self.g_btn_aimant, self.g_btn_garder):
                w_.config(padx=2)
                place(w_)
            self._g_barre_style_maj()
            return
        self.g_mb_larg = ttk.Menubutton(parent, text="2 px", width=5)
        ml = tk.Menu(self.g_mb_larg, tearoff=0)
        for n in (1, 2, 3, 4):
            ml.add_command(label="%d px" % n, command=lambda n=n: self._g_appliquer("largeur", n))
        self.g_mb_larg["menu"] = ml
        place(self.g_mb_larg, padx=2)
        self.g_mb_trait = ttk.Menubutton(parent, text="plein", width=9)
        mt = tk.Menu(self.g_mb_trait, tearoff=0)
        for n in self.TRAITS_DESSIN:
            mt.add_command(label=n, command=lambda n=n: self._g_appliquer("trait", n))
        self.g_mb_trait["menu"] = mt
        place(self.g_mb_trait, padx=2)
        place(ttk.Checkbutton(parent, text="Aimant", variable=self.g_aimant,
                              command=lambda: (self._g_style().__setitem__("aimant", self.g_aimant.get()), self._g_dessins_sauver())),
              padx=(8, 2))
        place(ttk.Checkbutton(parent, text="Garder l'outil", variable=self.g_garder), padx=2)
        self._g_barre_style_maj()

    def _g_barre_style_maj(self):
        st = self._g_style()
        if getattr(self, "g_pastille", None) is not None:
            if isinstance(self.g_pastille, bouton_plat):
                self.g_pastille.rafraichir()
            else:
                self.g_pastille.config(bg=st["couleur"])
            if isinstance(self.g_mb_larg, bouton_plat):
                for w_ in (self.g_mb_larg, self.g_mb_trait, getattr(self, "g_btn_aimant", None), getattr(self, "g_btn_garder", None)):
                    if w_ is not None:
                        w_.rafraichir()
            else:
                self.g_mb_larg.config(text="%d px" % st["largeur"])
                self.g_mb_trait.config(text=st["trait"])

    def _g_menu_couleurs(self, ev):
        m = tk.Menu(self.g_cv, tearoff=0)
        for nom, c in self.COULEURS_DESSIN:
            m.add_command(label="■■■  " + nom, foreground=c, activeforeground=c, command=lambda c=c: self._g_appliquer("couleur", c))
        m.add_separator()
        m.add_command(label="Autre couleur…", command=self._g_autre_couleur)
        try:
            m.tk_popup(ev.x_root, ev.y_root + 12)
        finally:
            m.grab_release()

    def _g_oeil(self, visible, redessiner=True):
        self.cfg["g_dessins_vis"].set(bool(visible))
        b = getattr(self, "g_btn_oeil", None)
        if b is not None and isinstance(b, bouton_plat):
            b.rafraichir()
        elif b is not None:
            fond, actif = COULEURS_BOUTONS["bleu" if visible else "gris"]
            b.config(text="👁" if visible else "👁 ✕", bg=fond, activebackground=actif, font=("Segoe UI Symbol", 12))
        if not visible:
            self._g_sel, self._g_dd = None, None
        if redessiner:
            self._g_dessiner()

    def _g_effacer_tout(self):
        e = self._espace_nom(self.cfg["g_actif"].get())
        if e is not None and self.g_dessins.get(e.ind["code"]) and messagebox.askyesno("Dessins", "Effacer tous les dessins de %s ?" % e.ind["nom"]):
            self.g_dessins[e.ind["code"]] = []
            self._g_sel = None
            self._g_dessins_sauver()
            self._g_dessiner()

    def _g_dessins_sauver(self, historique=True):
        etat = json.dumps(self.g_dessins, ensure_ascii=False)
        if historique and etat != self._g_hist_dernier:
            self._g_hist_annul.append(self._g_hist_dernier)
            del self._g_hist_annul[:-self.HISTORIQUE_DESSINS_MAX]
            self._g_hist_retab.clear()
            self._g_hist_dernier = etat
        try:
            ecrire_json_atomique(os.path.join(DOSSIER, "dessins.json"), self.g_dessins, ensure_ascii=False)
        except OSError as ex:
            journal_erreur("enregistrement des dessins", ex)

    def _g_legende_symboles(self):
        if getattr(self, "_g_leg_fen", None) is not None and self._g_leg_fen.winfo_exists():
            self._g_leg_fen.lift()
            return
        T = self.TV
        d = tk.Toplevel(self)
        self._g_leg_fen = d
        d.title(NOM_LOGICIEL + " — légende des repères du graphique")
        d.transient(self)
        import tkinter.font as tkfont
        k_ = max(1.0, tkfont.Font(family="Segoe UI", size=7, weight="bold").measure("▼ Squeeze") / 46.0)
        lignes = [
            ("titre", "Structure du marché (sommets et creux)"),
            ("rond", ("SH", T["accent"]), "Sommet plus Haut que le précédent : la hausse se prolonge"),
            ("rond", ("SB", T["accent"]), "Sommet plus Bas que le précédent : la hausse s'essouffle"),
            ("rond", ("CH", T["or"]), "Creux plus Haut que le précédent : les acheteurs défendent plus haut (haussier)"),
            ("rond", ("CB", T["or"]), "Creux plus Bas que le précédent : la baisse se prolonge"),
            ("texte", "En thème Classique : HH = SH, LH = SB, HL = CH, LL = CB (noms anglais usuels)"),
            ("titre", "Jauge d'alignement (6 signaux)"),
            ("plein", ("A5", "#1f9d55"), "Achat : 5 signaux sur 6 alignés à la hausse (A6 = les 6)"),
            ("plein", ("V5", "#c62828"), "Vente : 5 signaux sur 6 alignés à la baisse (V6 = les 6)"),
            ("texte", "Signaux : tendance journalière, territoire (vs clôture de la veille ; en Jour/Sem./Mois : prix vs SMA 20), "
                      "Dow (ou CAC si on regarde le Dow), Squeeze, stochastique, RSI vs sa moyenne. "
                      "Unité de la jauge : barre « Jauge d'alignement » (« = graph. » = même unité que le graphique). "
                      ""),
            ("titre", "Vagues d'Elliott (comptées en 15 min, indicatif)"),
            ("lettre", ("1 2 3 4 5", "#8a5a00"), "Vagues de l'impulsion (1, 3, 5 dans le sens de la tendance ; 2 et 4 = corrections)"),
            ("lettre", ("A B C", "#8a5a00"), "Correction en trois temps après une impulsion"),
            ("lettre", ("C? 7845", "#8a5a00"), "Projection : prochaine vague probable et son niveau (flèche pointillée à droite)"),
            ("ligne", ("Elliott 7845", "#8a5a00", (1, 3)), "Cible d'Elliott (ligne pointillée marron)"),
            ("titre", "Niveaux et courbes"),
            ("ligne", ("R1  P  S1", T["axe"], (3, 3)), "Pivots classiques du jour : P = pivot, R1-R3 résistances, S1-S3 supports"),
            ("ligne", ("SMA 50", T["or"], None), "Moyenne mobile 50 bougies (or)"),
            ("ligne", ("SMA 200", T["sma200"], None), "Moyenne mobile 200 bougies (violet)"),
            ("ligne", ("Dernier prix", T["or"], (2, 3)), "Dernier cours (étiquette dorée sur l'échelle de droite)"),
            ("titre", "Panneau Squeeze Momentum (sous le graphique)"),
            ("barre", "#00c853", "Hausse qui accélère"), ("barre", "#00796b", "Hausse qui ralentit"),
            ("barre", "#ff1744", "Baisse qui accélère"), ("barre", "#880e4f", "Baisse qui ralentit (début de retournement possible)"),
            ("point", "#000000", "Compression (marché qui se resserre : mouvement en préparation)"),
            ("point", "#9e9e9e", "Compression qui vient de se libérer"), ("point", "#2962ff", "Pas de compression"),
        ]
        hl = 26 * k_
        cv = tk.Canvas(d, width=int(760 * k_), height=int(hl * len(lignes) + 20 * k_), bg=T["fond"], highlightthickness=0)
        cv.pack(fill="both", expand=True)
        y_ = 12 * k_
        xs, xt = 18 * k_, 150 * k_
        for l in lignes:
            typ = l[0]
            if typ == "titre":
                cv.create_text(xs, y_ + 6 * k_, text=l[1], anchor="w", fill=T["texte"], font=("Segoe UI", 10, "bold"))
            elif typ == "texte":
                it = cv.create_text(xt, y_ - 4 * k_, text=l[1], anchor="nw", fill=T["axe"], font=("Segoe UI", 8), width=int(590 * k_))
                y_ = cv.bbox(it)[3] + 10 * k_
                continue
            else:
                cx, cy = xs + 50 * k_, y_ + 6 * k_
                if typ == "rond":
                    (lab, c_) = l[1]
                    cv.create_oval(cx - 12 * k_, cy - 11 * k_, cx + 12 * k_, cy + 11 * k_, fill=T["fond"], outline=c_, width=2)
                    cv.create_text(cx, cy, text=lab, fill=c_, font=("Segoe UI", 8, "bold"))
                elif typ == "plein":
                    (lab, c_) = l[1]
                    cv.create_oval(cx - 12 * k_, cy - 10 * k_, cx + 12 * k_, cy + 10 * k_, fill=c_, outline="white")
                    cv.create_text(cx, cy, text=lab, fill="white", font=("Segoe UI", 8, "bold"))
                elif typ == "lettre":
                    (lab, c_) = l[1]
                    cv.create_text(cx, cy, text=lab, fill=c_, font=("Segoe UI", 9, "bold"))
                elif typ == "ligne":
                    (lab, c_, tirets) = l[1]
                    cv.create_line(xs, cy + 7 * k_, xs + 110 * k_, cy + 7 * k_, fill=c_, width=2, dash=tirets or "")
                    cv.create_text(cx, cy - 3 * k_, text=lab, fill=c_, font=("Segoe UI", 8))
                elif typ == "barre":
                    for j in range(5):
                        cv.create_rectangle(cx - 20 * k_ + j * 9 * k_, cy - (4 + 2 * j) * k_, cx - 14 * k_ + j * 9 * k_, cy + 8 * k_,
                                            fill=l[1], outline="")
                elif typ == "point":
                    cv.create_oval(cx - 4 * k_, cy - 4 * k_, cx + 4 * k_, cy + 4 * k_, fill=l[1], outline="")
                txt = l[2] if typ not in ("barre", "point") else l[2]
                cv.create_text(xt, cy, text=txt, anchor="w", fill=T["texte"], font=("Segoe UI", 9), width=int(590 * k_))
            y_ += hl
        cv.config(height=int(y_ + 12 * k_))
        bouton(d, "Fermer", d.destroy, "gris").pack(anchor="e", padx=10, pady=8)

    def _g_alignement(self, cv, e, tout, i0, i1, cx_, y, W, md, mh, T, ut):
        if not getattr(e, "_t_jours", None):
            e._tdb_charger_jours()
        nom_p = "CAC 40" if e.ind["nom"] == "Dow Jones" else "Dow Jones"
        p = self._espace_nom(nom_p)

        uj = self.cfg["jauge_ut"].get() if "jauge_ut" in self.cfg else "auto"
        uj = ut if uj not in UT_GRAPHIQUE else uj
        meme = uj == ut
        if uj in ("D", "W", "M") and p is not None and not getattr(p, "_t_jours", None):
            p._tdb_charger_jours()
        try:
            pb = p._tdb_bougies(uj) if p is not None and p is not e else []
        except Exception:
            pb = []
        if meme:
            d0 = max(0, i0 - 120)
            serie = tout[d0:i1]
        else:
            try:
                serie = e._tdb_bougies(uj)[-400:]
            except Exception:
                serie = []
            if self.g_decal and serie:
                serie = [x for x in serie if x["t"] <= tout[i1 - 1]["t"]]
            d0 = 0
        votes = votes_alignement(serie, getattr(e, "_t_jours", []), pb, intraday=uj not in ("D", "W", "M"))
        if not votes:
            cv.create_text(W - md - 10, mh + 6, text="Jauge %s : en attente des bougies %s…" % (LIB_UT.get(uj, uj), LIB_UT.get(uj, uj)),
                           anchor="ne", fill=T["axe"], font=("Segoe UI", 9))
            return
        import tkinter.font as tkfont
        k_ = max(1.0, tkfont.Font(family="Segoe UI", size=7, weight="bold").measure("▼ Squeeze") / 46.0)
        prec = 0
        for k in (range(i0 - d0, len(votes)) if meme else ()):
            v = votes[k]
            na, nv = v.count(1), v.count(-1)
            sens = 1 if na >= ALIGN_SEUIL else -1 if nv >= ALIGN_SEUIL else 0
            if sens and sens != prec and k - (i0 - d0) >= 0:
                bar = tout[d0 + k]
                x = cx_(k - (i0 - d0))
                if sens == 1:
                    yy, coul, txt = y(bar["l"]) + 17 * k_, "#1f9d55", "A%d" % na
                else:
                    yy, coul, txt = y(bar["h"]) - 17 * k_, "#c62828", "V%d" % nv
                cv.create_oval(x - 11 * k_, yy - 9 * k_, x + 11 * k_, yy + 9 * k_, fill=coul, outline="white", width=1.5)
                cv.create_text(x, yy, text=txt, fill="white", font=("Segoe UI", 8, "bold"))
            prec = sens

        v = votes[-1]
        na, nv = v.count(1), v.count(-1)
        lib_u = LIB_UT.get(uj, uj)
        if na > nv:
            titre, coul_t = "Alignement ACHAT %d/6 · %s" % (na, lib_u), "#1f7a3a"
        elif nv > na:
            titre, coul_t = "Alignement VENTE %d/6 · %s" % (nv, lib_u), "#b3261e"
        else:
            titre, coul_t = "Alignement neutre · %s" % lib_u, T["axe"]
        lg, ht = 300 * k_, 64 * k_
        x1 = W - md - 10
        x0, y0 = x1 - lg, mh + 4
        cv.create_rectangle(x0, y0, x1, y0 + ht, fill=T["fond"], outline=T["bord"])
        self._g_jauge_cadre = (x0, y0, x1, y0 + ht)
        cv.create_text(x0 + 8 * k_, y0 + 4 * k_, text=titre, anchor="nw", fill=coul_t, font=("Segoe UI", 10, "bold"))
        if max(na, nv) >= ALIGN_SEUIL:
            cv.create_text(x1 - 6 * k_, y0 + 6 * k_, text="● signal", anchor="ne", fill=coul_t, font=("Segoe UI", 8, "bold"))
        courts = ["Tend. j", "Territ." if uj not in ("D", "W", "M") else "SMA 20", "Dow" if nom_p == "Dow Jones" else "CAC",
                  "Squeeze", "Stoch.", "RSI"]
        lp = (lg - 16 * k_) / 6
        for k, (nm, vv) in enumerate(zip(courts, v)):
            px = x0 + 8 * k_ + k * lp
            f_ = "#cdebd6" if vv == 1 else "#f6d2cf" if vv == -1 else "#e7e5ea"
            t_ = "#1f7a3a" if vv == 1 else "#b3261e" if vv == -1 else "#77737e"
            cv.create_rectangle(px, y0 + 26 * k_, px + lp - 3 * k_, y0 + 42 * k_, fill=f_, outline="")
            cv.create_text(px + (lp - 3 * k_) / 2, y0 + 34 * k_, text=("▲ " if vv == 1 else "▼ " if vv == -1 else "") + nm, fill=t_,
                           font=("Segoe UI", 7, "bold"))

        gx0, gx1, gy = x0 + 8 * k_, x1 - 8 * k_, y0 + 52 * k_
        for s in range(-6, 7):
            sx0 = gx0 + (s + 6) * (gx1 - gx0) / 13
            sx1 = gx0 + (s + 7) * (gx1 - gx0) / 13 - 1
            cs = "#c62828" if s <= -ALIGN_SEUIL else "#ef9a9a" if s < 0 else "#a5d6a7" if 0 < s < ALIGN_SEUIL else "#1f9d55" if s > 0 else "#bdbdbd"
            cv.create_rectangle(sx0, gy, sx1, gy + 6 * k_, fill=cs, outline="")
        sc = na - nv
        px = gx0 + (sc + 6.5) * (gx1 - gx0) / 13
        cv.create_polygon(px - 5 * k_, gy - 5 * k_, px + 5 * k_, gy - 5 * k_, px, gy + 1, fill=T["texte"])

    def _g_legende(self, b):
        cv, geo = self.g_cv, getattr(self, "_g_geo", None)
        cv.delete("legende")
        if not geo or not b:
            return
        T = self.TV
        i_ = cv.create_text(geo["mg"] + 6, 6, text="%s · %s" % (geo["nom"], geo["ut"]), anchor="nw", fill=T["texte"],
                            font=("Segoe UI", 10, "bold"), tags="legende")
        x = cv.bbox(i_)[2] + 12
        coul = T["hausse"] if b["c"] >= b["o"] else T["baisse"]
        dec_ = 1 if b["c"] >= 1000 else decimales_prix(b["c"])
        f = lambda v: "%.*f" % (dec_, v)
        h_ = THEME[0] == "Héliotrope"
        for lab, val in ((("Ouv." if h_ else "O"), f(b["o"])), (("Haut" if h_ else "H"), f(b["h"])), (("Bas" if h_ else "B"), f(b["l"])),
                         (("Clôt." if h_ else "C"), f(b["c"])),
                         ("", "%+.*f (%+.2f%%)" % (dec_ if dec_ > 1 else 2, b["c"] - b["o"], (b["c"] - b["o"]) / b["o"] * 100 if b["o"] else 0))):
            if lab:
                i_ = cv.create_text(x, 7, text=lab, anchor="nw", fill=T["axe"], font=("Segoe UI", 9), tags="legende")
                x = cv.bbox(i_)[2] + 3
            i_ = cv.create_text(x, 7, text=val, anchor="nw", fill=coul, font=("Segoe UI", 9), tags="legende")
            x = cv.bbox(i_)[2] + 10

    def _g_croix(self, ev):
        cv, geo = self.g_cv, getattr(self, "_g_geo", None)
        cv.delete("croix")
        if not geo:
            return
        if ev is not None:
            self._g_mesure_suivre(ev)
        if ev is not None and getattr(self, "_g_en_cours", None) and not getattr(self, "_g_dd", None):
            self._g_maj_en_cours(ev)
        if ev is not None and not getattr(self, "_g_drag", None) and not getattr(self, "_g_dd", None):
            z = self._g_zone(ev)
            sur_dessin = z == "graphique" and self.g_outil.get() == "↖" and self._g_toucher(ev.x, ev.y)
            sur_alerte = z == "graphique" and self.g_outil.get() == "↖" and self._g_alerte_sous(ev) is not None
            cv.config(cursor="sb_v_double_arrow" if z == "prix" or sur_alerte else "sb_h_double_arrow" if z == "temps" else
                      "hand2" if z == "auto" else "fleur" if sur_dessin else ("crosshair" if self.g_outil.get() == "↖" else "pencil"))
        if ev is None or not (geo["mg"] <= ev.x <= geo["W"] - geo["md"] and geo["mh"] <= ev.y <= geo["H"] - geo["mb"]):
            self._g_legende(geo["bars"][-1])
            return
        i = max(0, min(len(geo["bars"]) - 1, int((ev.x - geo["mg"] - 5) / geo["pas"])))
        cx = geo["mg"] + 5 + geo["pas"] * (i + 0.5)
        v = geo["hi"] - (ev.y - geo["mh"]) / max(geo["H"] - geo["mh"] - geo["mb"], 1) * (geo["hi"] - geo["lo"])
        cv.create_line(geo["mg"], ev.y, geo["W"] - geo["md"], ev.y, fill="#9598a1", dash=(4, 4), tags="croix")
        cv.create_line(cx, geo["mh"], cx, geo["H"] - geo["mb"], fill="#9598a1", dash=(4, 4), tags="croix")
        cv.create_rectangle(geo["W"] - geo["md"] + 1, ev.y - 9, geo["W"] - 1, ev.y + 9, fill="#131722", outline="", tags="croix")
        cv.create_text(geo["W"] - geo["md"] + 5, ev.y, text=("%.1f" % v) if v > 100 else ("%.3f" % v), anchor="w", fill="white",
                       font=("Segoe UI", 8, "bold"), tags="croix")
        b = geo["bars"][i]
        lt = b["t"].strftime("%d/%m/%y %H:%M") if geo["ut"] not in ("D", "W", "M") else b["t"].strftime("%d/%m/%y")
        cv.create_rectangle(cx - 48, geo["H"] - geo["mb"] + 1, cx + 48, geo["H"] - 1, fill="#131722", outline="", tags="croix")
        cv.create_text(cx, geo["H"] - geo["mb"] / 2, text=lt, fill="white", font=("Segoe UI", 8, "bold"), tags="croix")
        if self._rp_choix():
            self._rp_survol(cx, geo)
        self._g_legende(b)


    def _ui_news(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        self.n_etat = ttk.Label(h, text="Mise à jour automatique toutes les 5 minutes.", foreground="#5d6b66")
        self.n_etat.pack(side="left")
        self.n_proch = tk.Label(o, text="", font=("Segoe UI", 12, "bold"), anchor="w", fg="#c26a00")
        self.n_proch.pack(fill="x", pady=(6, 2))
        ttk.Label(o, text="Agenda économique du jour (États-Unis et zone euro, heure de Paris)", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.n_agenda = ttk.Treeview(o, columns=("h", "pays", "impact", "titre", "prev", "pub", "avant", "lect"), show="headings", height=9)
        for c_, t_, w_ in (("h", "Heure", 55), ("pays", "Pays", 45), ("impact", "Impact", 70), ("titre", "Événement", 300),
                           ("prev", "Prévision", 75), ("pub", "Publié", 75), ("avant", "Précédent", 75), ("lect", "Lecture probable", 520)):
            self.n_agenda.heading(c_, text=t_)
            self.n_agenda.column(c_, width=w_, anchor="w")
        self.n_agenda.tag_configure("High", foreground="#b3261e", font=("Segoe UI", 9, "bold"))
        self.n_agenda.tag_configure("Medium", foreground="#c26a00")
        self.n_agenda.tag_configure("Low", foreground="#5d6b66")
        self.n_agenda.tag_configure("passe", background="#eeeeee")
        self.n_agenda.tag_configure("lec_baisse", background="#fbe3e1")
        self.n_agenda.tag_configure("lec_hausse", background="#dff3e4")
        self.n_agenda.pack(fill="x")
        ttk.Label(o, text="Titres du jour (double-clic pour ouvrir l'article) — ★ = concerne le marché", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 0))
        self.n_titres = ttk.Treeview(o, columns=("h", "src", "titre"), show="headings", height=14)
        for c_, t_, w_ in (("h", "Heure", 60), ("src", "Source", 90), ("titre", "Titre", 900)):
            self.n_titres.heading(c_, text=t_)
            self.n_titres.column(c_, width=w_, anchor="w")
        self.n_titres.tag_configure("cle", foreground="#1f5fbf", font=("Segoe UI", 9, "bold"))
        self.n_titres.pack(fill="both", expand=True)
        self.n_titres.bind("<Double-1>", self._news_ouvrir)

        self.n_orig, self.n_bulle = {}, None
        self.n_titres.bind("<Motion>", self._news_bulle)
        self.n_titres.bind("<Leave>", lambda e: self._news_bulle(None))
        self.n_trad, self.n_trad_actif, self.n_trad_pause, self.n_trad_msg = {}, False, None, ""
        try:
            with open(os.path.join(DOSSIER, FICHIER_TRAD), encoding="utf-8") as f:
                self.n_trad = json.load(f)
        except (OSError, ValueError):
            pass
        ttk.Label(o, text="Règle : pas d'entrée dans les 15 min avant un événement « High » ou « Medium » US/zone euro. "
                          "Sources : agenda Forex Factory (faireconomy.media), chiffres publiés BLS (bls.gov) ; titres BFM Bourse, Yahoo Finance, Investing.com, Bloomberg, CNBC, MarketWatch.", foreground="#5d6b66").pack(anchor="w", pady=(4, 0))
        self.n_liens, self.n_evts, self.n_prevenus = {}, [], set()
        self.n_q = queue.Queue()
        self.after(1000, self._news_boucle)

    def news_actualiser(self):
        self.n_etat.config(text="Chargement…")
        actifs = [(e.ind["code"], e.ind["nom"], e.ind["yahoo"]) for e in getattr(self, "espaces", {}).values()]

        def tache():

            try:
                agenda = agenda_du_jour()
            except Exception:
                agenda = getattr(self, "n_evts", [])
            try:
                titres = titres_rss()
            except Exception:
                titres = []
            par_actif = {}
            for code, nom, yh in actifs:
                try:
                    par_actif[code] = titres_rss(flux=[("Yahoo · %s" % nom, "https://feeds.finance.yahoo.com/rss/2.0/headline?" +
                                                       urllib.parse.urlencode({"s": yh, "region": "FR", "lang": "fr-FR"}))])
                except Exception:
                    par_actif[code] = []
            self.n_par_actif = par_actif
            if not agenda and not titres:
                self.n_q.put(("err", "agenda et titres injoignables, nouvel essai dans 5 min", None))
            else:
                self.n_q.put(("ok", agenda, titres))
        threading.Thread(target=tache, daemon=True).start()

    def _news_boucle(self):
        try:
            self._news_tour()
        except Exception as ex:
            journal_erreur("News", ex)
        finally:
            self.after(2000, self._news_boucle)

    def _news_tour(self):
        while not self.n_q.empty():
            r = self.n_q.get()
            if r[0] == "err":
                self.n_etat.config(text="News indisponibles (%s)" % r[1])
            elif r[0] == "trad":
                self.n_trad_msg = r[1] or ""
                self._news_afficher(self.n_evts, getattr(self, "n_tous", []))
            elif r[0] == "trad_fin":
                self.n_trad_actif = False
                self.n_trad_msg = r[1] or ""
                self._news_trad_sauver()
                self._news_afficher(self.n_evts, getattr(self, "n_tous", []))
            else:
                self._news_afficher(r[1], r[2])
        maintenant = dt.datetime.now()
        attente = any(e["impact"] == "High" and not e.get("pub") and e.get("titre_en") and
                      dt.timedelta(minutes=1) <= maintenant - e["t"] <= dt.timedelta(minutes=12) for e in getattr(self, "n_evts", []))
        if getattr(self, "_n_der", None) is None or (maintenant - self._n_der).total_seconds() > (60 if attente else 300):
            self._n_der = maintenant
            self.news_actualiser()
        self._news_rappels()

    def _news_afficher(self, agenda, titres):
        self.n_evts = agenda
        maintenant = dt.datetime.now()
        self.n_agenda.delete(*self.n_agenda.get_children())
        for e in agenda:
            sens, phrase = lecture_stat(e)
            tags = (e["impact"],) + (("passe",) if e["t"] < maintenant else ()) + (("lec_" + sens,) if sens in ("baisse", "hausse") else ())
            self.n_agenda.insert("", "end", values=(e["t"].strftime("%H:%M"), e["pays"], {"High": "● FORT", "Medium": "● moyen", "Low": "faible"}.get(e["impact"], e["impact"]),
                                                     e["titre"], e["prev"], e.get("pub", ""), e["avant"], phrase), tags=tags)
        self.n_tous = titres
        if getattr(self, "cfg", None) and self.cfg["news_cles"].get():
            titres = [n for n in titres if n["cle"]]
        self.n_titres.delete(*self.n_titres.get_children())
        self.n_liens, self.n_orig = {}, {}
        traduire = bool(getattr(self, "cfg", None) and self.cfg["trad"].get())
        manquants = []
        for i, n in enumerate(titres):
            iid = "n%d" % i
            self.n_liens[iid] = n["lien"]
            titre = n["titre"]
            if traduire and titre_anglais(n):
                fr = self.n_trad.get(titre)
                if fr:
                    self.n_orig[iid] = titre
                    titre = fr
                else:
                    manquants.append(n["titre"])
                    titre = "[EN] " + titre
            self.n_titres.insert("", "end", iid=iid, values=(n["t"].strftime("%H:%M"), n["source"], ("★ " if n["cle"] else "") + titre),
                                 tags=("cle",) if n["cle"] else ())
        etat = "Mise à jour automatique toutes les 5 min — dernière à %s · %d événements, %d titres." % (maintenant.strftime("%H:%M"), len(agenda), len(titres))
        if traduire:
            etat += "  ·  " + (self.n_trad_msg or ("traduction en cours (%d titres)…" % len(manquants) if manquants else "titres anglais traduits (survol = original)"))
        self.n_etat.config(text=etat)
        for e in getattr(self, "espaces", {}).values():
            try:
                e._news_actif_afficher()
            except Exception:
                pass
        if traduire and manquants:
            self._news_traduire(manquants)
        self._news_rappels()

    def _news_traduire(self, titres):
        if self.n_trad_actif or (self.n_trad_pause and dt.datetime.now() < self.n_trad_pause):
            return
        self.n_trad_actif = True
        prefere = self.cfg["trad_modele"].get().strip()

        def tache():
            try:
                modele = ollama_modele(prefere)
            except Exception as e:
                self.n_trad_pause = dt.datetime.now() + dt.timedelta(minutes=5)
                self.n_q.put(("trad_fin", "traduction indisponible : Ollama ne répond pas (%s) — nouvel essai dans 5 min" % str(e)[:60], None))
                return
            faits = 0
            for titre in titres[:60]:
                try:
                    self.n_trad[titre] = ollama_traduire(titre, modele)
                    faits += 1
                except Exception as e:
                    self.n_trad_pause = dt.datetime.now() + dt.timedelta(minutes=5)
                    self.n_q.put(("trad_fin", "traduction interrompue (%s) — nouvel essai dans 5 min" % str(e)[:60], None))
                    return
                if faits % 5 == 0:
                    self.n_q.put(("trad", "traduction en cours avec %s : %d/%d…" % (modele, faits, min(len(titres), 60)), None))
            self.n_q.put(("trad_fin", "titres anglais traduits par %s (survol = original)" % modele, None))
        threading.Thread(target=tache, daemon=True).start()

    def _news_trad_sauver(self):
        ecrire_json_sur(os.path.join(DOSSIER, FICHIER_TRAD), dict(list(self.n_trad.items())[-2000:]), "traductions",
                        ensure_ascii=False)

    def _news_bulle(self, e):
        iid = self.n_titres.identify_row(e.y) if e is not None else None
        orig = self.n_orig.get(iid) if iid else None
        if not orig:
            if self.n_bulle is not None:
                self.n_bulle.destroy()
                self.n_bulle = None
            return
        if self.n_bulle is None:
            self.n_bulle = tk.Toplevel(self)
            self.n_bulle.wm_overrideredirect(True)
            self.n_bulle.attributes("-topmost", True)
            tk.Label(self.n_bulle, text="", bg="#fffbe6", fg="#15211d", font=("Segoe UI", 9), relief="solid", bd=1,
                     padx=6, pady=3, wraplength=700, justify="left").pack()
        lab = self.n_bulle.winfo_children()[0]
        if lab.cget("text") != "Original : " + orig:
            lab.config(text="Original : " + orig)
        self.n_bulle.geometry("+%d+%d" % (e.x_root + 14, e.y_root + 16))

    def _news_rappels(self):
        maintenant = dt.datetime.now()

        recents = [e for e in self.n_evts if e["impact"] in ("High", "Medium") and e.get("titre_en") and
             maintenant - dt.timedelta(minutes=15) <= e["t"] <= maintenant]
        if recents:
            t0 = max(e["t"] for e in recents)
            groupe = [e for e in recents if e["t"] == t0]
            fin = t0 + dt.timedelta(minutes=15)
            bouts, lectures = [], []
            for e in groupe:
                sens, phrase = lecture_stat(e)
                if phrase and phrase not in lectures:
                    lectures.append(phrase)
                bouts.append("%s %s (prévu %s)" % (e["titre"], e["pub"], e["prev"] or "—") if e.get("pub") else "%s : chiffre pas encore reçu" % e["titre"])
            texte = " · ".join(bouts) + ((" → " + " / ".join(lectures)) if lectures else "")
            cle = ("pub", t0)
            if lectures and cle not in self.n_prevenus:
                self.n_prevenus.add(cle)
                self._w_log("PUBLIÉ %s : %s. Pas d'entrée avant %s, lire le recalibrage sur le Dow." %
                            (t0.strftime("%H:%M"), texte, fin.strftime("%H:%M")), "info", True, pays=groupe[0]["pays"])
            self.n_proch.config(text="PUBLIÉ à %s — %s\n⚠ PAS D'ENTRÉE avant %s : lire le recalibrage sur le Dow (15 min)." %
                                (t0.strftime("%H:%M"), texte, fin.strftime("%H:%M")),
                                fg="#b3261e", justify="left", wraplength=1400)
            return
        a_venir = [e for e in self.n_evts if e["t"] >= maintenant - dt.timedelta(minutes=1) and e["impact"] in ("High", "Medium")]
        if a_venir:
            e = a_venir[0]
            mn = int((e["t"] - maintenant).total_seconds() // 60)
            h_ = mn // 60
            reste = ("%d h %02d min" % (h_, mn % 60)) if h_ else ("%d min" % max(mn, 0))
            self.n_proch.config(text="Prochain événement important : %s %s (%s, prévu %s) — dans %s%s" %
                                (e["t"].strftime("%H:%M"), e["titre"], e["pays"], e["prev"] or "—", reste,
                                 ("\n⚠ PAS D'ENTRÉE de %s à %s (15 min avant / 15 min après)" %
                                  (e["t"].strftime("%H:%M"), (e["t"] + dt.timedelta(minutes=15)).strftime("%H:%M"))) if mn <= 15 else ""),
                                fg="#b3261e" if mn <= 15 else "#c26a00", justify="left", wraplength=1400)
            cle = (e["titre"], e["t"])
            if mn <= 15 and cle not in self.n_prevenus:
                self.n_prevenus.add(cle)
                self._w_log("Dans %d min : %s (%s, impact %s) — pas de nouvelle entrée avant la publication." %
                            (max(mn, 0), e["titre"], e["pays"], e["impact"]), "info", True, pays=e["pays"])
        else:
            self.n_proch.config(text="Plus d'événement important aujourd'hui.", fg="#1f7a3a")

    def _news_ouvrir(self, _e=None):
        sel = self.n_titres.selection()
        if sel and self.n_liens.get(sel[0]):
            ouvrir_lien_sur(self.n_liens[sel[0]])


    def _ui_tdb(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        self.t_vars = {"ec10": tk.StringVar(value="")}
        bouton(h, "↻ Actualiser", lambda: self.tdb_actualiser(), "bleu").pack(side="left", padx=10)
        ttk.Label(h, text="Mise à jour automatique toutes les 30 s quand la veille est démarrée.", foreground="#5d6b66").pack(side="left")

        self.t_lbl = tk.Label(o, text="Démarre la veille (onglet Veilleur) ou clique sur Actualiser.", font=("Segoe UI", 11, "bold"),
                              fg="white", bg="#5d6b66", pady=2)
        self.t_lbl.pack(fill="x", pady=(2, 1))
        self.t_jauge = tk.Canvas(o, height=20, bg="#f3f5f4", highlightthickness=0)
        self.t_jauge.pack(fill="x")

        self.t_score_vis = tk.BooleanVar(value=False)
        self.t_score_cadre = ttk.Frame(o)

        def basculer_score():
            if self.t_score_vis.get():
                self.t_score_cadre.pack(fill="x", pady=(2, 4))
                self.t_comp.pack(in_=self.t_score_cadre, fill="x")
            else:
                self.t_score_cadre.pack_forget()
        ttk.Checkbutton(h, text="Ce qui compose le score", variable=self.t_score_vis, command=basculer_score).pack(side="right")

        corps = tk.PanedWindow(o, orient="horizontal", sashwidth=8, sashrelief="raised", bg="#c9d3cf")
        gauche = tk.PanedWindow(corps, orient="vertical", sashwidth=8, sashrelief="raised", bg="#c9d3cf")
        g = ttk.Frame(gauche)
        g2 = ttk.Frame(gauche)
        gauche.add(g, stretch="always", minsize=150)
        gauche.add(g2, stretch="never", minsize=60)
        tg = ttk.Frame(g)
        tg.pack(fill="x")

        self.t_ut = tk.StringVar(value="15m")
        self.t_barre = barre_unites(tg, UT_GRAPHIQUE, self._tdb_ut, self._tdb_choisir)

        self.t_type = tk.StringVar(value="Bougies")
        cbt = ttk.Combobox(tg, textvariable=self.t_type, values=TYPES_GRAPHIQUE, width=11, state="readonly")
        cbt.pack(side="left", padx=(6, 0))
        cbt.bind("<<ComboboxSelected>>", lambda e: self._tdb_dessiner())

        self.t_periode = tk.StringVar(value="5J")
        self.t_barre_per = barre_unites(tg, list(PERIODES), lambda: self.t_periode.get(),
                                        self._tdb_choisir_periode)
        ttk.Label(tg, text="molette = zoom · glisser = remonter le temps · double-clic = direct", foreground="#6a6d78").pack(side="left", padx=8)
        self.t_graph = tk.Canvas(g, width=760, height=360, bg="#ffffff", highlightthickness=1, highlightbackground="#e0e3eb", cursor="crosshair")
        self.t_graph.pack(fill="both", expand=True)
        self.t_graph.bind("<Configure>", lambda e: self._tdb_dessiner())
        self.t_graph.bind("<Motion>", self._tdb_croix)
        self.t_graph.bind("<Leave>", lambda e: self._tdb_croix(None))
        self.t_graph.bind("<MouseWheel>", self._tdb_molette)
        self.t_graph.bind("<Button-4>", self._tdb_molette)
        self.t_graph.bind("<Button-5>", self._tdb_molette)
        self.t_graph.bind("<ButtonPress-1>", lambda e: self._tdb_glisser(e, debut=True))
        self.t_graph.bind("<B1-Motion>", self._tdb_glisser)
        self.t_graph.bind("<Double-Button-1>", self._tdb_direct)
        ttk.Label(g2, text="Ce qui compose le score", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(6, 0))
        self.t_comp = ttk.Treeview(o, columns=("nom", "val", "txt"), show="headings", height=6)
        for c_, t_, w_ in (("nom", "Indicateur", 170), ("val", "Sens", 90), ("txt", "Valeur", 210)):
            self.t_comp.heading(c_, text=t_)
            self.t_comp.column(c_, width=w_, anchor="w")
        self.t_comp.tag_configure("h", foreground="#1f7a3a")
        self.t_comp.tag_configure("b", foreground="#b3261e")
        d = ttk.Frame(corps)
        corps.add(gauche, stretch="always", minsize=300)

        ttk.Label(d, text="Plan d'intervention intraday (idées, à confirmer sur tes graphiques)", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.t_plan = tk.Text(d, height=30, width=52, wrap="word", font=("Segoe UI", 10), relief="flat")
        self.t_plan.pack(fill="both", expand=True)
        for tag, col in (("titre", "#15211d"), ("vente", "#b3261e"), ("achat", "#1f7a3a"), ("info", "#1f5fbf"), ("alerte", "#c26a00")):
            self.t_plan.tag_configure(tag, foreground=col)
        self.t_plan.tag_configure("titre", font=("Segoe UI", 10, "bold"))

    def tdb_actualiser(self, prix=None):
        if prix is None:
            prix = self.w_dernier
        if prix is None:
            try:
                self.winfo_toplevel().config(cursor="watch"); self.update()
                prix = self._niveau()
            except Exception:
                prix = None
            finally:
                self.winfo_toplevel().config(cursor="")
        if prix is None:
            self.t_lbl.config(text="Prix indisponible (marché fermé ?)", bg="#5d6b66")
            return
        self.liq_actualiser(prix)
        ref = self._liq_ref()
        pv = pivots_classiques(ref["pdh"], ref["pdl"], ref["pdc"]) if ref.get("pdh") and ref.get("pdl") and ref.get("pdc") else None
        try:
            ec10 = float(self.t_vars["ec10"].get().replace(",", "."))
        except ValueError:
            ec10 = None
        b5 = self.w_b5m.liste + ([self.w_b5m.courante] if self.w_b5m.courante else [])
        score, comp = regime_marche(prix, ref.get("pdc"), pv, b5, ec10, self._ech())
        txt, coul = libelle_regime(score)
        source = (ETAT_NIVEAU.get(self.ind.get("aid")) or {}).get("source")
        src = " (%s)" % source if source not in (None, "SG", "figé") else ""
        pdc = ref.get("pdc")
        var = ("   %s pts (%s %%)" % (("%+.1f" % (prix - pdc)).replace(".", ","), ("%+.2f" % ((prix / pdc - 1) * 100)).replace(".", ","))
               ).replace("-", "−") if pdc else ""
        self.t_lbl.config(text="%s   (%+.0f / 100)   %s ≈ %.1f%s%s   %s" % (txt, score, self.ind["nom"], prix, src, var,
                                                                          dt.datetime.now().strftime("%H:%M:%S")), bg=coul)

        cv = self.t_jauge
        cv.delete("all")
        cv.update_idletasks()
        w = max(cv.winfo_width(), 600)

        X = lambda v: (max(-100, min(100, v)) + 100) / 200 * w
        bornes = (-100, -60, -25, -8, 8, 25, 60, 100)
        for (a_, b_), c in zip(zip(bornes, bornes[1:]), ("#8c1d17", "#b3261e", "#d9534f", "#9aa5a1", "#4caf50", "#1f7a3a", "#165c2b")):
            cv.create_rectangle(X(a_), 4, X(b_), 11, fill=c, width=0)
        for v in bornes[1:-1]:
            cv.create_text(X(v), 16, text="%+d" % v, fill="#6a6d78", font=("Segoe UI", 7))
        x = X(score)
        cv.create_polygon(x - 6, 0, x + 6, 0, x, 8, fill="#15211d")
        cv.create_line(x, 0, x, 13, width=2, fill="#15211d")
        self.t_comp.delete(*self.t_comp.get_children())
        for nom, v, pw, t_ in comp:
            sens = "▲ haussier" if v > 0.15 else "▼ baissier" if v < -0.15 else "= neutre"
            self.t_comp.insert("", "end", values=(nom, sens, t_), tags=("h" if v > 0.15 else "b" if v < -0.15 else "",))
        self._tdb_perf()

        zs = self.l_zones
        dessus = sorted([z for z in zs if z["cote"] == "dessus" and z["niveau"] - prix >= 5], key=lambda z: z["niveau"])
        dessous = sorted([z for z in zs if z["cote"] == "dessous" and prix - z["niveau"] >= 5], key=lambda z: -z["niveau"])

        proches_h = [z for z in dessus if z["niveau"] - prix <= 50]
        proches_b = [z for z in dessous if prix - z["niveau"] <= 50]
        res = max(proches_h, key=lambda z: z["force"], default=dessus[0] if dessus else None)
        sup = max(proches_b, key=lambda z: z["force"], default=dessous[0] if dessous else None)
        aim_b = max([z for z in dessous if not z.get("balayee") and not z.get("atteint")], key=lambda z: z["force"] * (z.get("proba") or 0), default=None)
        aim_h = max([z for z in dessus if not z.get("balayee") and not z.get("atteint")], key=lambda z: z["force"] * (z.get("proba") or 0), default=None)
        self._t_dessin = {"prix": prix, "pivot": pv, "score": score, "res": res, "sup": sup, "aim_b": aim_b, "aim_h": aim_h,
                          "zones": [z for z in self.l_zones if abs(z["niveau"] - prix) <= 120]}
        self._tdb_dessiner()
        T = self.t_plan
        T.delete("1.0", "end")
        def L(t_, tag="info"):
            T.insert("end", t_ + "\n", tag)
        nz = lambda z: ("%.0f (%s%s)" % (z["niveau"], " + ".join(z["types"][:2]),
                                          ", déjà percé → sert de résistance" if z.get("balayee") and z["cote"] == "dessus" else
                                          ", déjà percé → sert de support" if z.get("balayee") and z["cote"] == "dessous" else "")) if z else "—"
        maintenant = dt.datetime.now().time()
        for e in getattr(self, "n_evts", []):
            mn = (e["t"] - dt.datetime.now()).total_seconds() / 60
            if e["impact"] in ("High", "Medium") and -15 <= mn <= 90:
                L("⚠ %s à %s (%s, impact %s)%s%s" % (e["titre"], e["t"].strftime("%H:%M"), e["pays"], e["impact"],
                                                      (" — publié %s (prévu %s) : %s" % (e["pub"], e["prev"] or "—", lecture_stat(e)[1])) if e.get("pub") else "",
                                                      " — pas d'entrée maintenant" if -15 <= mn <= 15 else ""), "alerte")
        if score <= -25:
            L("\nScénario privilégié : VENTE (put) sur rebond", "titre")
            L("• Zone de vente : %s — attendre une figure de rejet (étoile filante, nuage noir, avalement baissier) + 2 bougies 5 min rouges." % nz(res), "vente")
            L("• Objectifs : %s%s." % (nz(sup), (", puis " + nz(aim_b)) if aim_b and aim_b is not sup else ""), "vente")
            if res:
                L("• Invalidation : clôture 15 min au-dessus de %.0f." % (res["niveau"] + 8 * self._ech()), "vente")
            L("• Ne pas vendre en plein élan sous la bande basse ni juste au-dessus d'une poche de stops (risque de balayage puis rebond).", "info")
            if aim_b:
                L("\nIdée contre-tendance (taille ÷ 2) : ACHAT (call) seulement après balayage de %s puis clôture revenue au-dessus,"
                  " 3 bougies 5 min vertes ou cassure du dernier sommet. Objectif limité au premier niveau au-dessus." % nz(aim_b), "achat")
        elif score >= 25:
            L("\nScénario privilégié : ACHAT (call) sur repli", "titre")
            L("• Zone d'achat : %s — attendre une figure de rachat (marteau, ligne pénétrante, avalement haussier) + 2 bougies 5 min vertes." % nz(sup), "achat")
            L("• Objectifs : %s%s." % (nz(res), (", puis " + nz(aim_h)) if aim_h and aim_h is not res else ""), "achat")
            if sup:
                L("• Invalidation : clôture 15 min sous %.0f." % (sup["niveau"] - 8 * self._ech()), "achat")
            if aim_h:
                L("\nIdée contre-tendance (taille ÷ 2) : VENTE (put) seulement après balayage de %s puis clôture revenue en dessous,"
                  " 3 bougies 5 min rouges ou cassure du dernier creux." % nz(aim_h), "vente")
        else:
            L("\nScénario privilégié : RANGE — patience", "titre")
            L("• Borne haute : %s   |   borne basse : %s" % (nz(res), nz(sup)), "info")
            L("• Vendre près de la borne haute sur rejet, acheter près de la borne basse sur rachat, ou attendre la sortie du range (clôture 15 min au-delà).", "info")
        ell = self._elliott_calc()
        if ell:
            L("\nVagues d'Elliott (15 min, indicatif) : %s" % ell["titre"], "titre")
            L("• Points : " + "  ".join("%s %.0f" % (lab, pt[0]) for pt, lab in ell["points"] if lab), "info")
            L("• Cibles : " + " · ".join("%.0f (%s)" % c for c in ell["cibles"]), "achat" if ell["sens_suite"] == "hausse" else "vente")
            if ell.get("projection"):
                L("• Projection : " + " → ".join("%s ≈ %.0f" % pr for pr in ell["projection"]) + ", " + ell.get("suite", ""),
                  "achat" if ell["sens_suite"] == "hausse" else "vente")
            if ell.get("invalidation"):
                L("• Comptage invalidé si %s (%.0f)." % (ell["invalidation"][1], ell["invalidation"][0]), "info")
        try:
            srt = sorted(float(x) for x in self.l_vars["ampl"].get().split())
            med = srt[len(srt) // 2]
            hj, bj = float(self.l_vars["hjour"].get()), float(self.l_vars["bjour"].get())
            L("\nAmplitude : %.0f pts faits sur %.0f habituels → baisse max probable ≈ %.0f, hausse max probable ≈ %.0f."
              % (hj - bj, med, hj - max(med, hj - bj), bj + max(med, hj - bj)), "info")
        except (ValueError, KeyError, IndexError):
            pass


    def _tdb_perf(self):
        cache = getattr(self, "_perf", None)
        if (cache is None or (dt.datetime.now() - cache[0]).total_seconds() > 3600) and not getattr(self, "_perf_encours", False):
            self._perf_encours = True
            def lire():
                try:
                    d = perf_cac() if self._est_cac() else perf_indice(self.ind["yahoo"])
                except Exception:
                    d = None
                def fin():
                    self._perf_encours = False
                    if d:
                        self._perf = (dt.datetime.now(), d)
                        self._tdb_perf()
                self.after(0, fin)
            threading.Thread(target=lire, daemon=True).start()
        if not cache:
            return
        for iid in [i for i in self.t_comp.get_children() if str(i).startswith("perf_")]:
            self.t_comp.delete(iid)
        for nom, lib in (("1 semaine", "Variation sur 1 semaine"), ("1 mois", "Variation sur 1 mois"),
                         ("1er janvier", "Variation depuis le 1er janvier"), ("1 an", "Variation sur 1 an")):
            v = cache[1].get(nom)
            if v is None:
                continue
            self.t_comp.insert("", "end", iid="perf_" + nom, values=(lib, "▲ gain" if v > 0 else "▼ perte" if v < 0 else "= stable", "%+.2f %%" % v),
                               tags=("h" if v > 0 else "b" if v < 0 else "",))

    def _elliott_calc(self):
        if not self.cfg["g_elliott"].get():
            return None
        src = self.w_b15m
        b = (src.liste + ([src.courante] if src.courante else []))[-150:]
        try:
            seuil = max(float(self.cfg["elliott_seuil"].get().replace(",", ".")), 5) * self._ech()
        except ValueError:
            seuil = 20.0 * self._ech()
        try:
            self._ell = elliott(b, seuil)
        except Exception:
            self._ell = None
        return self._ell


    @property
    def TV(self):
        return palette()

    def _tdb_ut(self):
        u = self.t_ut.get() if getattr(self, "t_ut", None) is not None else "15m"
        u = UT_ANCIENNES.get(u, u)
        return u if u in UT_GRAPHIQUE else "15m"

    def _tdb_choisir(self, u):
        self.t_ut.set(u)
        self._t_decal = 0
        if u in ("D", "W", "M"):
            self._tdb_charger_jours()
        self._tdb_dessiner()

    def _tdb_choisir_periode(self, per):
        self.t_periode.set(per)
        self._t_decal = 0
        ut = UT_DE_PERIODE.get(per)
        if ut and ut != self._tdb_ut():
            self._tdb_choisir(ut)
            self.t_barre.rafraichir()
        else:
            self._tdb_dessiner()

    def _tdb_charger_jours(self, forcer=False):
        der = getattr(self, "_t_jours_t", None)
        if getattr(self, "_t_jours_cours", False) or (not forcer and der and (dt.datetime.now() - der).total_seconds() < 1800):
            return
        self._t_jours_cours = True
        self._t_jours_res = None

        def tache():
            try:
                jours, src = historique_yahoo("1d", self.ind["yahoo"]), "Yahoo Finance"
            except Exception:
                try:
                    jours = [{"t": dt.datetime.combine(x["date"], dt.time(9)), "o": x["o"], "h": x["h"], "l": x["l"], "c": x["c"]}
                             for x in reversed(historique_cac() if self._est_cac() else [])]
                    src = "abcbourse.fr (6 mois max)"
                except Exception:
                    jours, src = [], ""
            self._t_jours_res = (jours, src)
        threading.Thread(target=tache, daemon=True).start()

        def attendre():
            res = getattr(self, "_t_jours_res", None)
            if res is None:
                self.after(400, attendre)
                return
            self._t_jours_res = None
            self._t_jours_cours = False
            if res[0]:
                self._t_jours, self._t_jours_src, self._t_jours_t = res[0], res[1], dt.datetime.now()
            else:
                self._t_jours_src = "historique journalier injoignable"
                self._t_jours_t = dt.datetime.now()
            self._tdb_dessiner()
        self.after(400, attendre)

    def _tdb_bougies(self, ut, jusqua=None):
        vivant = lambda bg: bg.liste + ([dict(bg.courante)] if bg.courante else [])
        if jusqua is not None:
            return bougies_replay(ut, jusqua, {"3m": vivant(self.w_b3m), "5m": vivant(self.w_b5m), "15m": vivant(self.w_b15m),
                                               "1h": vivant(self.w_b60m), "jours": getattr(self, "_t_jours", [])})
        if ut in ("3m", "5m", "15m", "1h"):
            return vivant({"3m": self.w_b3m, "5m": self.w_b5m, "15m": self.w_b15m, "1h": self.w_b60m}[ut])
        if ut == "30m":
            return agreger(vivant(self.w_b15m), 30)
        if ut == "4h":
            return agreger(vivant(self.w_b60m), 240)
        jours = [dict(x) for x in getattr(self, "_t_jours", [])]
        auj = [x for x in vivant(self.w_b5m) if x["t"].date() == dt.date.today()]
        if auj:
            b = {"t": dt.datetime.combine(dt.date.today(), dt.time(9)), "o": auj[0]["o"], "h": max(x["h"] for x in auj),
                 "l": min(x["l"] for x in auj), "c": auj[-1]["c"]}
            jours = [x for x in jours if x["t"].date() != dt.date.today()] + [b]
        return jours if ut == "D" else agreger_jours(jours, ut)

    def _dessiner_serie(self, cv, bars, cx_, y, pas, y_bas, type_):
        T = self.TV
        if not bars:
            return
        if type_ == "Heikin Ashi":
            bars = heikin_ashi(bars)
        if type_ in ("Ligne", "Aire"):
            pts = []
            for i, x in enumerate(bars):
                pts += [cx_(i), y(x["c"])]
            coul = T["accent"]
            if type_ == "Aire" and len(pts) >= 4:
                cv.create_polygon(*(pts + [pts[-2], y_bas, pts[0], y_bas]), fill=T["accent_clair"], outline="")
            if len(pts) >= 4:
                cv.create_line(*pts, fill=coul, width=2)
            return
        tv = T.get("tv", False)
        lg = max(1, pas * (0.8 if tv else 0.7))
        for i, x in enumerate(bars):
            coul = T["hausse"] if x["c"] >= x["o"] else T["baisse"]
            if x.get("partielle"):
                coul = "#a3a8b4"
            cx = cx_(i)
            if tv and type_ in ("Bougies", "Heikin Ashi"):
                cx = round(cx) + 0.5
                demi = max(0, int(lg / 2))
                y1, y2 = round(y(max(x["o"], x["c"]))), round(y(min(x["o"], x["c"])))
                cv.create_line(cx, round(y(x["h"])), cx, round(y(x["l"])), fill=coul)
                cv.create_rectangle(cx - demi, y1, cx + demi, max(y2, y1 + 1), fill=coul, outline=coul)
                continue
            if type_ == "Barres":
                cv.create_line(cx, y(x["h"]), cx, y(x["l"]), fill=coul, width=max(1, int(pas * 0.15)))
                cv.create_line(cx - lg / 2, y(x["o"]), cx, y(x["o"]), fill=coul, width=max(1, int(pas * 0.15)))
                cv.create_line(cx, y(x["c"]), cx + lg / 2, y(x["c"]), fill=coul, width=max(1, int(pas * 0.15)))
                continue
            y1, y2 = y(max(x["o"], x["c"])), y(min(x["o"], x["c"]))
            if T["creuses"] and x["c"] >= x["o"] and lg >= 3:

                cv.create_line(cx, y(x["h"]), cx, y1, fill=coul)
                cv.create_line(cx, max(y2, y1 + 1), cx, y(x["l"]), fill=coul)
                cv.create_rectangle(cx - lg / 2, y1, cx + lg / 2, max(y2, y1 + 1), fill=T["fond"], outline=coul, width=1.4)
            else:
                cv.create_line(cx, y(x["h"]), cx, y(x["l"]), fill=coul)
                cv.create_rectangle(cx - lg / 2, y1, cx + lg / 2, max(y2, y1 + 1), fill=coul, outline=coul)

    def _tdb_molette(self, e):
        try:
            nb = int(float(self.cfg["nb_bougies"].get()))
        except ValueError:
            nb = 60
        haut = (getattr(e, "delta", 0) > 0) or getattr(e, "num", 0) == 4
        nb = max(15, min(300, int(nb / 1.15) if haut else int(nb * 1.15) + 1))
        self.cfg["nb_bougies"].set(str(nb))
        if getattr(self, "t_periode", None) is not None:
            try:
                geo = getattr(self, "_t_geo", None)
                if self.t_periode.get() in PERIODES and geo:
                    n0 = len(geo["bars"])
                    nb = max(15, min(1500, int(n0 / 1.15) if haut else int(n0 * 1.15) + 1))
                    self.cfg["nb_bougies"].set(str(min(nb, 300)))
                self.t_periode.set("")
                self.t_barre_per.rafraichir()
            except Exception:
                pass
        self._tdb_dessiner()

    def _tdb_glisser(self, e, debut=False):
        geo = getattr(self, "_t_geo", None)
        if debut or not geo:
            zone = "graphique"
            if geo and e.x > geo["W"] - geo["md"]:
                zone = "prix"
            elif geo and e.y > geo["H"] - geo["mb"]:
                zone = "temps"
            self._t_glisse = (e.x, getattr(self, "_t_decal", 0))
            self._t_drag = {"zone": zone, "x": e.x, "y": e.y, "echv": getattr(self, "_t_echv", 1.0), "offv": getattr(self, "_t_offv", 0.0),
                            "nb": len(geo["bars"]) if geo else 60, "lo": geo["lo"] if geo else 0, "hi": geo["hi"] if geo else 1}
            return
        d = getattr(self, "_t_drag", None) or {"zone": "graphique", "x": e.x, "y": e.y, "echv": 1.0, "offv": 0.0, "nb": 60, "lo": 0, "hi": 1}
        dx, dy = e.x - d["x"], e.y - d["y"]
        if d["zone"] == "prix":
            self._t_echv = max(0.1, min(25.0, d["echv"] * math.exp(-dy / 120.0)))
        elif d["zone"] == "temps":
            self.cfg["nb_bougies"].set(str(max(10, min(300, int(d["nb"] * math.exp(-dx / 160.0))))))
            if getattr(self, "t_periode", None) is not None:
                self.t_periode.set("")
                self.t_barre_per.rafraichir()
        else:
            x0, d0 = getattr(self, "_t_glisse", (e.x, 0))
            self._t_decal = max(0, int(d0 + (e.x - x0) / max(geo["pas"], 1)))
            if getattr(self, "_t_echv", 1.0) != 1.0 or d["offv"]:
                self._t_offv = d["offv"] + dy / max(geo["H"] - geo["mh"] - geo["mb"], 1) * (d["hi"] - d["lo"])
        self._tdb_dessiner()

    def _tdb_direct(self, _e=None):
        self._t_decal, self._t_echv, self._t_offv = 0, 1.0, 0.0
        self._tdb_dessiner()

    def _tdb_croix(self, e=None):
        cv, geo = self.t_graph, getattr(self, "_t_geo", None)
        cv.delete("croix")
        if not geo or not geo["bars"]:
            return
        if e is None or not (geo["mg"] <= e.x <= geo["W"] - geo["md"] and geo["mh"] <= e.y <= geo["H"] - geo["mb"]):
            self._tdb_legende(geo["bars"][-1])
            return
        T = self.TV
        x, y_ = e.x, e.y
        i = max(0, min(len(geo["bars"]) - 1, int((x - geo["mg"] - 5) / geo["pas"])))
        cx = geo["mg"] + 5 + geo["pas"] * (i + 0.5)
        v = geo["hi"] - (y_ - geo["mh"]) / max(geo["H"] - geo["mh"] - geo["mb"], 1) * (geo["hi"] - geo["lo"])
        cv.create_line(geo["mg"], y_, geo["W"] - geo["md"], y_, fill=T["croix"], dash=(4, 4), tags="croix")
        cv.create_line(cx, geo["mh"], cx, geo["H"] - geo["mb"], fill=T["croix"], dash=(4, 4), tags="croix")
        cv.create_rectangle(geo["W"] - geo["md"] + 1, y_ - 9, geo["W"] - geo["md"] + 62, y_ + 9, fill="#131722", outline="", tags="croix")
        cv.create_text(geo["W"] - geo["md"] + 5, y_, text="%.1f" % v, anchor="w", fill="white", font=("Segoe UI", 8, "bold"), tags="croix")
        b = geo["bars"][i]
        lt = b["t"].strftime("%d/%m/%y %H:%M") if geo["ut"] not in ("D", "W", "M") else b["t"].strftime("%d/%m/%y")
        cv.create_rectangle(cx - 48, geo["H"] - geo["mb"] + 1, cx + 48, geo["H"] - 1, fill="#131722", outline="", tags="croix")
        cv.create_text(cx, geo["H"] - geo["mb"] / 2, text=lt, fill="white", font=("Segoe UI", 8, "bold"), tags="croix")
        self._tdb_legende(b)

    def _tdb_legende(self, b):
        cv, geo = self.t_graph, getattr(self, "_t_geo", None)
        cv.delete("legende")
        if not geo:
            return
        T = self.TV
        x = geo["mg"] + 6
        i_ = cv.create_text(x, 5, text="%s · %s" % (self.ind["nom"], geo["ut"]), anchor="nw", fill=T["texte"], font=("Segoe UI", 9, "bold"), tags="legende")
        if not b:
            return
        coul = T["hausse"] if b["c"] >= b["o"] else T["baisse"]
        var = (b["c"] - b["o"]) / b["o"] * 100 if b["o"] else 0
        x = cv.bbox(i_)[2] + 12
        for lab, val in (("O", "%.1f" % b["o"]), ("H", "%.1f" % b["h"]), ("L", "%.1f" % b["l"]), ("C", "%.1f" % b["c"]),
                         ("", "%+.1f (%+.2f%%)" % (b["c"] - b["o"], var))):
            if lab:
                i_ = cv.create_text(x, 5, text=lab, anchor="nw", fill=T["axe"], font=("Segoe UI", 9), tags="legende")
                x = cv.bbox(i_)[2] + 3
            i_ = cv.create_text(x, 5, text=val, anchor="nw", fill=coul, font=("Segoe UI", 9), tags="legende")
            x = cv.bbox(i_)[2] + 10

    def _tdb_dessiner(self):
        cv = getattr(self, "t_graph", None)
        info = getattr(self, "_t_dessin", None)
        if cv is None:
            return
        T = self.TV
        cv.delete("all")
        cv.config(bg=T["fond"])
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 250)
        mg, md, mh, mb = 4, 185, 24, 20
        ut = self._tdb_ut()
        if hasattr(self, "t_barre"):
            self.t_barre.rafraichir()
        intraday = ut not in ("D", "W", "M")
        if not intraday and not getattr(self, "_t_jours", None):
            self._tdb_charger_jours()
        cfg = getattr(self, "cfg", None)
        try:
            nb = min(max(int(float(cfg["nb_bougies"].get())), 10), 300) if cfg else 60
        except ValueError:
            nb = 60
        voir = (lambda k: cfg[k].get()) if cfg else (lambda k: True)
        tout = self._tdb_bougies(ut)
        decal = min(getattr(self, "_t_decal", 0), max(len(tout) - 10, 0))
        self._t_decal = decal
        per = getattr(self, "t_periode", None) and self.t_periode.get()
        if per in PERIODES and tout:
            debut = tout[-1]["t"] - PERIODES[per]
            nb = max(10, sum(1 for x in tout if x["t"] >= debut))
        b5 = tout[max(0, len(tout) - nb - decal):len(tout) - decal] if decal else tout[-nb:]
        prix = info["prix"] if info else (tout[-1]["c"] if tout else None)
        if prix is None or not b5:
            cv.create_text(W / 2, H / 2, text="Bougies %s : en attente des premières lectures de la veille%s" %
                           (ut, "" if intraday else " (historique en cours de chargement…)"), fill=T["axe"], font=("Segoe UI", 10))
            self._t_geo = None
            return
        score = info["score"] if info else 0
        haussier, baissier = score >= 25, score <= -25
        E = self._ech()
        niveaux, bandes = [], []
        pv = info["pivot"] if info else None
        if pv and voir("g_pivots"):
            for k in ("S3", "S2", "S1", "P", "R1", "R2", "R3"):
                niveaux.append((pv[k], "Pivot %s %.0f" % (k, pv[k]), "#9aa5a1", (4, 3)))
        if info and intraday:
            for z in info["zones"]:
                if z["force"] >= 3 and voir("g_liq"):
                    niveaux.append((z["niveau"], "Liquidité %.0f" % z["niveau"], "#6a3fb5", (2, 4)))
            res, sup, ab, ah = info["res"], info["sup"], info["aim_b"], info["aim_h"]
            if baissier and res:
                bandes.append((res["niveau"] - 3 * E, res["niveau"] + 3 * E, "#fbe0e0", "ZONE DE VENTE %.0f" % res["niveau"], "#b3261e"))
                niveaux.append((res["niveau"] + 8 * E, "Invalidation %.0f" % (res["niveau"] + 8 * E), "#b3261e", (6, 3)))
                for z in (sup, ab):
                    if z:
                        niveaux.append((z["niveau"], "Objectif %.0f" % z["niveau"], "#c26a00", ()))
                if ab:
                    bandes.append((ab["niveau"] - 3 * E, ab["niveau"] + 3 * E, "#e3f4ec", "achat contre-tendance %.0f" % ab["niveau"], "#1f7a3a"))
            elif haussier and sup:
                bandes.append((sup["niveau"] - 3 * E, sup["niveau"] + 3 * E, "#dcf1e6", "ZONE D'ACHAT %.0f" % sup["niveau"], "#1f7a3a"))
                niveaux.append((sup["niveau"] - 8 * E, "Invalidation %.0f" % (sup["niveau"] - 8 * E), "#1f7a3a", (6, 3)))
                for z in (res, ah):
                    if z:
                        niveaux.append((z["niveau"], "Objectif %.0f" % z["niveau"], "#c26a00", ()))
                if ah:
                    bandes.append((ah["niveau"] - 3 * E, ah["niveau"] + 3 * E, "#fdeeee", "vente contre-tendance %.0f" % ah["niveau"], "#b3261e"))
            else:
                for z, txt, c1, c2 in ((res, "borne haute", "#fdeeee", "#b3261e"), (sup, "borne basse", "#e3f4ec", "#1f7a3a")):
                    if z:
                        bandes.append((z["niveau"] - 3 * E, z["niveau"] + 3 * E, c1, "%s %.0f" % (txt, z["niveau"]), c2))
            if not voir("g_interv"):
                bandes = []
                niveaux = [n_ for n_ in niveaux if n_[2] not in ("#b3261e", "#1f7a3a", "#c26a00")]
        ell = self._elliott_calc() if (voir("g_elliott") and intraday and info and not decal) else None

        vals = [x["h"] for x in b5] + [x["l"] for x in b5] + ([prix] if not decal else [])
        if intraday and not decal:
            vals += [b[0] for b in bandes] + [b[1] for b in bandes] + [n_[0] for n_ in niveaux if n_[2] in ("#b3261e", "#1f7a3a", "#c26a00")]
            vals += [v for _, v in ((ell or {}).get("projection") or [])]
        marge = max((max(vals) - min(vals)) * 0.06, 4)
        lo, hi = min(vals) - marge, max(vals) + marge
        echv, offv = getattr(self, "_t_echv", 1.0), getattr(self, "_t_offv", 0.0)
        if echv != 1.0 or offv:
            mid, demi = (lo + hi) / 2 + offv, (hi - lo) / 2 / echv
            lo, hi = mid - demi, mid + demi
        niveaux = [n_ for n_ in niveaux if lo <= n_[0] <= hi]
        y = lambda v: mh + (hi - v) / max(hi - lo, 1e-6) * (H - mh - mb)

        for v in graduations(lo, hi, max(4, int((H - mh - mb) / 45))):
            cv.create_line(mg, y(v), W - md, y(v), fill=T["grille"])
            cv.create_text(W - md + 6, y(v), text=("%.0f" % v) if hi - lo > 40 else ("%.1f" % v), anchor="w", fill=T["axe"], font=("Segoe UI", 8))
        cv.create_line(W - md, 0, W - md, H - mb, fill=T["bord"])
        cv.create_line(mg, H - mb, W - md, H - mb, fill=T["bord"])
        n = len(b5)
        proj = (ell or {}).get("projection")
        reserve = (W - mg - md) * 0.18 if proj else (W - mg - md) * 0.04
        pas = (W - mg - md - 10 - reserve) / max(n, 1)
        cx_ = lambda i: mg + 5 + pas * (i + 0.5)

        etiq = max(1, int(70 / max(pas, 1)))
        for i in range(0, n, etiq):
            t = b5[i]["t"]
            cv.create_line(cx_(i), mh, cx_(i), H - mb, fill=T["grille"])
            if ut == "M":
                txt = t.strftime("%m/%y")
            elif ut in ("D", "W"):
                txt = t.strftime("%d/%m/%y") if (i == 0 or t.year != b5[i - etiq]["t"].year) else t.strftime("%d/%m")
            else:
                txt = t.strftime("%d/%m") if (i > 0 and t.date() != b5[i - etiq]["t"].date()) else t.strftime("%H:%M")
            cv.create_text(cx_(i), H - mb / 2, text=txt, fill=T["axe"], font=("Segoe UI", 8))

        for a, b, fond, txt, coul in bandes:
            cv.create_rectangle(mg, y(b), W - md, y(a), fill=fond, outline="")
            cv.create_text(mg + 6, y(b) + 2, text=txt, anchor="nw", fill=coul, font=("Segoe UI", 8, "bold"))
        deja = []
        for v, txt, coul, dash in sorted(niveaux, key=lambda n_: n_[0]):
            yy = y(v)
            cv.create_line(mg, yy, W - md, yy, fill=coul, dash=dash or None, width=1)
            if all(abs(yy - d) > 11 for d in deja):
                cv.create_text(W - md + 66, yy, text=txt, anchor="w", fill=coul, font=("Segoe UI", 8))
                deja.append(yy)

        self._dessiner_serie(cv, b5, cx_, y, pas, H - mb, getattr(self, "t_type", None) and self.t_type.get() or "Bougies")

        if ell:
            prec = None
            for pt, lab in ell["points"]:
                if pt[1] < b5[0]["t"]:
                    continue
                i = min(range(n), key=lambda k: abs((b5[k]["t"] - pt[1]).total_seconds()))
                cx, cy = cx_(i), y(pt[0])
                if prec:
                    cv.create_line(prec[0], prec[1], cx, cy, fill="#8a5a00", width=1, dash=(3, 2))
                prec = (cx, cy)
                if lab:
                    cv.create_text(cx, cy - 9 if pt[2] == "H" else cy + 9, text=lab, fill="#8a5a00", font=("Segoe UI", 9, "bold"))
            if ell.get("projection") and prec:
                x_, y_ = cx_(n - 1), prec[1]
                pas_p = reserve / (len(ell["projection"]) + 0.5)
                for k_, (lab_, v_) in enumerate(ell["projection"], 1):
                    nx, ny = mg + 5 + pas * n + pas_p * k_, y(min(max(v_, lo), hi))
                    cv.create_line(x_, y_, nx, ny, fill="#8a5a00", width=2, dash=(6, 3), arrow="last" if k_ == len(ell["projection"]) else None)
                    cv.create_text(nx, ny - 10 if (k_ % 2 == 1) == (ell["sens_suite"] == "hausse") else ny + 10,
                                   text="%s? %.0f" % (lab_, v_), fill="#8a5a00", font=("Segoe UI", 8, "bold"))
                    x_, y_ = nx, ny
            for v_, txt_ in ell["cibles"]:
                if lo <= v_ <= hi:
                    cv.create_line(mg, y(v_), W - md, y(v_), fill="#8a5a00", dash=(1, 3))
                    cv.create_text(W - md + 66, y(v_), text="Elliott %.0f" % v_, anchor="w", fill="#8a5a00", font=("Segoe UI", 8))

        conf = getattr(self, "_conf_graph", None)
        if conf and intraday:
            lignes_c, coul_c = conf
            for i, l_ in enumerate(lignes_c):
                it = cv.create_text(W - md - 6, mh + 2 + i * 13, text=l_, anchor="ne", fill=coul_c, font=("Consolas", 8))
                fond = cv.create_rectangle(cv.bbox(it), fill=T["fond"], outline="")
                cv.tag_lower(fond, it)
        if echv != 1.0 or offv:
            self._axes_reecrire(cv, T, W, H, mg, md, mh, mb, lo, hi, b5, ut, cx_, pas)

        if lo <= prix <= hi:
            yp = y(prix)
            dern = tout[-1]
            cp = T["hausse"] if dern["c"] >= dern["o"] else T["baisse"]
            cv.create_line(mg, yp, W - md, yp, fill=cp, dash=(2, 3))
            cv.create_rectangle(W - md + 1, yp - 9, W - md + 62, yp + 9, fill=cp, outline="")
            cv.create_text(W - md + 5, yp, text="%.1f" % prix, anchor="w", fill="white", font=("Segoe UI", 8, "bold"))
        if decal:
            cv.create_text(W - md - 6, H - mb - 4, text="◀ %d bougies en arrière — double-clic pour revenir au direct" % decal,
                           anchor="se", fill=T["axe"], font=("Segoe UI", 8))
        if not intraday:
            cv.create_text(W - md - 6, H - mb - 18, text="Source : %s" % getattr(self, "_t_jours_src", "chargement…"),
                           anchor="se", fill=T["axe"], font=("Segoe UI", 7))
        self._t_geo = {"mg": mg, "md": md, "mh": mh, "mb": mb, "W": W, "H": H, "pas": pas, "lo": lo, "hi": hi, "bars": b5, "ut": ut}
        self._tdb_legende(b5[-1])


    def _ui_liquidite(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        self.l_vars = {}
        for i, (k, lab, val) in enumerate([("pwh", "Plus haut semaine", ""), ("pwl", "Plus bas semaine", ""),
                                           ("hjour", "Plus haut du jour", ""), ("bjour", "Plus bas du jour", ""),
                                           ("tol", "Tolérance (pts)", "3"), ("portee", "Portée (pts)", "200")]):
            ttk.Label(h, text=lab).grid(row=i // 4, column=2 * (i % 4), sticky="w", padx=4, pady=2)
            self.l_vars[k] = tk.StringVar(value=val)
            ttk.Entry(h, textvariable=self.l_vars[k], width=9).grid(row=i // 4, column=2 * (i % 4) + 1, sticky="w", padx=4)
        ttk.Label(h, text="Amplitudes récentes (pts)").grid(row=2, column=0, sticky="w", padx=4)
        self.l_vars["ampl"] = tk.StringVar(value=AMPLITUDES_CAC)
        ttk.Entry(h, textvariable=self.l_vars["ampl"], width=70).grid(row=2, column=1, columnspan=5, sticky="w", padx=4)
        bouton(h, "↻ Actualiser la carte", self.liq_actualiser, "bleu").grid(row=0, column=8, rowspan=2, padx=8)
        ttk.Label(o, text="Plus haut / bas / clôture de la veille et bougies : repris de l'onglet Veilleur (démarre la veille ou importe un CSV "
                          "pour avoir sommets, creux et plus haut / bas du jour).", foreground="#5d6b66", wraplength=1150).pack(anchor="w", pady=(4, 2))
        self.l_prix = tk.Label(o, text="Prix : —", font=("Segoe UI", 14, "bold"), anchor="w")
        self.l_synthese = tk.Label(o, text="", font=("Consolas", 10), anchor="w", justify="left", bg="#f3f5f4", padx=8, pady=6, wraplength=1150)
        self.l_prix.pack(fill="x")
        self.l_synthese.pack(fill="x", pady=(2, 0))
        cols = ("niveau", "dist", "force", "proba", "stops", "etat", "types")
        titres = ("Niveau", "Distance", "Force", "Proba auj.", "Stops probables", "État", "Pourquoi")
        largeurs = (75, 70, 65, 80, 250, 190, 420)
        self.l_tabs = {}
        for cote, titre in (("dessus", "AU-DESSUS du prix : stops des vendeurs (cibles d'un balayage haussier)"),
                            ("dessous", "EN DESSOUS du prix : stops des acheteurs (cibles d'un balayage baissier)")):
            ttk.Label(o, text=titre, font=("Segoe UI", 10, "bold"),
                      foreground="#b3261e" if cote == "dessus" else "#1f7a3a").pack(anchor="w", pady=(8, 2))
            tv = ttk.Treeview(o, columns=cols, show="headings", height=7)
            for c, t, w in zip(cols, titres, largeurs):
                tv.heading(c, text=t)
                tv.column(c, width=w, anchor="w" if c in ("stops", "etat", "types") else "e")
            tv.tag_configure("fort", background="#fbe7e5" if cote == "dessus" else "#e5f3e8")
            tv.tag_configure("balayee", foreground="#5d6b66")
            tv.tag_configure("aimant", background="#fbf1cf", font=("Segoe UI", 9, "bold"))
            tv.pack(fill="x")
            self.l_tabs[cote] = tv
        self.l_vol = ttk.Label(o, text="", foreground="#6a3fb5")
        self.l_vol.pack(anchor="w", pady=(6, 0))
        ttk.Label(o, text="Lecture : le marché va souvent chercher la zone la plus FORTE et la plus PROCHE, puis repart une fois les stops "
                          "déclenchés (balayage + reprise). Aide à la décision, pas un conseil.", foreground="#5d6b66",
                  wraplength=1150).pack(anchor="w", pady=(6, 0))
        self.l_zones = []

    def _liq_ref(self):
        def f(d, k):
            try:
                return float(d[k].get().replace(",", "."))
            except (ValueError, KeyError):
                return None
        return {"pdh": f(self.w_vars, "hveille"), "pdl": f(self.w_vars, "bveille"), "pdc": f(self.w_vars, "veille"),
                "pwh": f(self.l_vars, "pwh"), "pwl": f(self.l_vars, "pwl")}

    def liq_actualiser(self, prix=None):
        if prix is None:
            prix = self.w_dernier
        if prix is None:
            try:
                self.winfo_toplevel().config(cursor="watch"); self.update()
                prix = self._niveau()
            except Exception as e:
                self.l_prix.config(text="Prix indisponible (%s)" % e)
                return
            finally:
                self.winfo_toplevel().config(cursor="")
        if prix is None:
            self.l_prix.config(text="Prix indisponible (marché fermé ?)")
            return
        auj = dt.date.today()
        b5 = self.w_b5m.liste + ([self.w_b5m.courante] if self.w_b5m.courante else [])
        b5_jour = [x for x in b5 if x["t"].date() == auj]
        b15 = self.w_b15m.liste + ([self.w_b15m.courante] if self.w_b15m.courante else [])
        try:
            tol, portee = float(self.l_vars["tol"].get()), float(self.l_vars["portee"].get())
        except ValueError:
            tol, portee = 3.0, 200.0

        def fv(k):
            try:
                return float(self.l_vars[k].get().replace(",", "."))
            except ValueError:
                return None
        hs = [x for x in [fv("hjour"), prix] + [b["h"] for b in b5_jour] if x]
        bs = [x for x in [fv("bjour"), prix] + [b["l"] for b in b5_jour] if x]
        haut_j, bas_j = max(hs), min(bs)
        if fv("hjour") is None or haut_j > fv("hjour"):
            self.l_vars["hjour"].set("%.2f" % haut_j)
        if fv("bjour") is None or bas_j < fv("bjour"):
            self.l_vars["bjour"].set("%.2f" % bas_j)
        b5_eff = b5_jour + [{"t": dt.datetime.now(), "o": prix, "h": haut_j, "l": bas_j, "c": prix, "synth": True}]
        ref = self._liq_ref()
        self.l_zones = zones_liquidite(prix, b15, b5_eff, ref, tol, portee)
        self.l_prix.config(text="Prix %s ≈ %.1f   (%s)" % (self.ind["nom"], prix, dt.datetime.now().strftime("%H:%M:%S")))

        try:
            ampl = [float(x) for x in self.l_vars["ampl"].get().replace(",", " ").split()]
        except ValueError:
            ampl = []
        pv = pivots_classiques(ref["pdh"], ref["pdl"], ref["pdc"]) if ref.get("pdh") and ref.get("pdl") and ref.get("pdc") else None
        biais = 0.5
        lignes = []
        if pv:
            ec = prix - pv["P"]
            biais = 0.6 if ec > 0 else 0.4
            if abs(ec) > (pv["R1"] - pv["P"]):
                biais = 0.7 if ec > 0 else 0.3
            lignes.append("Pivot du jour P %.0f  |  R1 %.0f  R2 %.0f  R3 %.0f  |  S1 %.0f  S2 %.0f  S3 %.0f" %
                          (pv["P"], pv["R1"], pv["R2"], pv["R3"], pv["S1"], pv["S2"], pv["S3"]))
            zone_piv = ("au-dessus de R1" if prix > pv["R1"] else "entre P et R1" if prix > pv["P"] else
                        "entre S1 et P" if prix > pv["S1"] else "entre S2 et S1" if prix > pv["S2"] else "sous S2")
            lignes.append("Prix %.0f %s (%+.0f pts vs pivot) → biais %s" % (prix, zone_piv, ec,
                          "HAUSSIER" if biais > 0.5 else "BAISSIER"))
        if ampl:
            srt = sorted(ampl)
            med, p80 = srt[len(srt) // 2], srt[int(0.8 * (len(srt) - 1))]
            fait = haut_j - bas_j
            lignes.append("Amplitude habituelle : médiane %.0f pts, forte journée %.0f pts. Déjà faite aujourd'hui : %.0f pts (%.0f %%) [haut %.1f / bas %.1f]"
                          % (med, p80, fait, 100 * fait / med, haut_j, bas_j))
            lignes.append("MAX HAUSSE probable ≈ %.0f (journée forte : %.0f)   |   MAX BAISSE probable ≈ %.0f (journée forte : %.0f)"
                          % (bas_j + max(med, fait), bas_j + max(p80, fait), haut_j - max(med, fait), haut_j - max(p80, fait)))
        aimants = {}
        for z in self.l_zones:
            deja = z["balayee"] or z.get("atteint")
            z["proba"] = proba_atteinte(z["niveau"], prix, haut_j, bas_j, ampl, biais) if not deja else None
            score = z["force"] * (z["proba"] if z["proba"] is not None else 0)
            if not deja and (z["cote"] not in aimants or score > aimants[z["cote"]][0]):
                aimants[z["cote"]] = (score, z)
        if aimants:
            lignes.append("AIMANT PRINCIPAL  ↑ %s   |   ↓ %s" % tuple(
                ("%.0f (%+.0f pts, %s)" % (aimants[c][1]["niveau"], aimants[c][1]["niveau"] - prix, " + ".join(aimants[c][1]["types"][:2])))
                if c in aimants else "—" for c in ("dessus", "dessous")))
        lignes.append("Probabilités = estimation statistique simple (amplitudes récentes + position vs pivot), pas une mesure.")
        self.l_synthese.config(text="\n".join(lignes))
        for cote, tv in self.l_tabs.items():
            tv.delete(*tv.get_children())
            zs = sorted([z for z in self.l_zones if z["cote"] == cote], key=lambda z: abs(z["niveau"] - prix))[:10]
            for z in zs:
                stops = ("stops d'achat juste au-dessus de %.0f" % (z["niveau"] + 2)) if cote == "dessus" else \
                        ("stops de vente juste sous %.0f" % (z["niveau"] - 2))
                principal = cote in aimants and aimants[cote][1] is z
                quand = ("à %s" % z["heure"].strftime("%H:%M")) if z.get("heure") else "(avant la veille)"
                etat = (("✔ ATTEINT %s, rejeté" % quand if cote == "dessus" else "✔ ATTEINT %s, repris" % quand) if z["balayee"] else
                        ("✔ ATTEINT %s" % quand) if z.get("atteint") else
                        "AIMANT PRINCIPAL" if principal else
                        "intacte — aimant fort" if z["force"] >= 5 else "intacte")
                tags = (("aimant",) if principal else ("fort",) if z["force"] >= 5 else ()) + \
                       (("balayee",) if z["balayee"] or z.get("atteint") else ())
                pr = "—" if z.get("proba") is None else "%.0f %%" % (100 * z["proba"])
                tv.insert("", "end", values=("%.1f" % z["niveau"], "%+.0f" % (z["niveau"] - prix), "★" * min(5, max(1, round(z["force"] / 2))),
                                             pr, stops, etat, " + ".join(z["types"])), tags=tags)
        vol = profil_volume(b15)
        self.l_vol.config(text=("Profil de volume (CSV importé) — prix les plus échangés : " + ", ".join("%.0f" % k for k, _ in vol)) if vol
                          else "Profil de volume : importe un CSV avec la colonne « Volume » pour l'afficher.")

    def _liq_balayages(self, fermee):
        for z in self.l_zones:
            if z["force"] < 4:
                continue
            n = z["niveau"]

            if fermee["o"] > n and fermee["l"] < n - 1 and fermee["c"] > n:
                self._w_log("BALAYAGE + REPRISE de %.0f (%s) : stops vendus puis rachat — piste d'achat à confirmer"
                            % (n, " + ".join(z["types"][:2])), "achat", True)
            elif fermee["o"] < n and fermee["h"] > n + 1 and fermee["c"] < n:
                self._w_log("BALAYAGE + REJET de %.0f (%s) : stops achetés puis vente — piste de vente à confirmer"
                            % (n, " + ".join(z["types"][:2])), "vente", True)


    def _ui_recherche(self, o):
        h = ttk.Frame(o)
        h.pack(fill="x")
        ttk.Label(h, text="Sous-jacent").grid(row=0, column=0, sticky="w", padx=4)

        self.r_sj_propre = self._r_sj_de_l_actif()
        self.r_sj = tk.StringVar(value=self.r_sj_propre or "")
        self.r_sj_prec = self.r_sj.get()
        self.r_crit = {}
        self.r_combo = ttk.Combobox(h, textvariable=self.r_sj, width=26, state="readonly")
        self.r_combo.grid(row=0, column=1, padx=4)
        self._r_combo_valeurs()
        self.r_combo.bind("<<ComboboxSelected>>", lambda e: self._r_sj_change())
        self.r_sens = tk.StringVar(value="CALL")
        ttk.Radiobutton(h, text="Call", variable=self.r_sens, value="CALL").grid(row=0, column=2, padx=4)
        ttk.Radiobutton(h, text="Put", variable=self.r_sens, value="PUT").grid(row=0, column=3, padx=4)
        self.r_vars = {}
        for i, (k, lab, val) in enumerate([("dmin", "Distance barrière min (pts)", 300), ("dmax", "max (pts)", 500),
                                           ("lmax", "Levier max", 30), ("smax", "Écart achat/vente max (%)", 2.0)]):
            ttk.Label(h, text=lab).grid(row=1, column=2 * i, sticky="w", padx=4, pady=6)
            self.r_vars[k] = tk.StringVar(value=str(val))
            if k in ("dmin", "dmax") and self.r_sj.get() != "CAC 40":
                self.r_vars[k].set("auto")
            ttk.Entry(h, textvariable=self.r_vars[k], width=7).grid(row=1, column=2 * i + 1, sticky="w", padx=4)
        bouton(h, "Chercher les meilleurs turbos", self.rechercher, "bleu").grid(row=0, column=4, columnspan=2, padx=8)
        ttk.Label(h, text="Classer par").grid(row=0, column=6, sticky="e", padx=4)
        self.r_tri = tk.StringVar(value="Milieu de ma zone")
        ttk.Combobox(h, textvariable=self.r_tri, state="readonly", width=24,
                     values=["Barrière la plus éloignée", "Milieu de ma zone", "Écart achat/vente le plus faible"]).grid(row=0, column=7, sticky="w")
        ttk.Label(h, text="Émetteur").grid(row=1, column=8, sticky="e", padx=(12, 4))
        self.r_em = tk.StringVar(value="SG + BNP")
        ttk.Combobox(h, textvariable=self.r_em, state="readonly", width=12, values=["SG", "BNP Paribas", "SG + BNP"]).grid(row=1, column=9, sticky="w")
        self.r_info = ttk.Label(o, text="Données sgbourse.fr et produitsdebourse.bnpparibas.fr (prix achat/vente en direct pendant les heures de cotation).",
                                foreground="#5d6b66", wraplength=1100)
        self.r_info.pack(anchor="w", pady=(6, 4))
        cols = ("rang", "em", "code", "isin", "barriere", "dist", "levier", "achat", "vente", "ecart", "ept")
        titres = ("#", "Émetteur", "MNÉMO", "ISIN", "Barrière / strike", "Distance (pts)", "Levier", "Achat (offre)", "Vente (bid)", "Écart %", "€/pt pour 100 €")
        self.r_tab = ttk.Treeview(o, columns=cols, show="headings", height=18)
        for c, t in zip(cols, titres):
            self.r_tab.heading(c, text=t, command=lambda c=c: self._trier(c))
            self.r_tab.column(c, width={"isin": 130, "code": 90}.get(c, 105), anchor="e" if c not in ("isin", "code") else "w")
        self.r_tab.column("rang", width=40)
        self.r_tab.column("em", width=70, anchor="w")
        self.r_tab.tag_configure("top", background="#cfeedd")
        self.r_tab.tag_configure("bon", background="#fbf1cf")
        self.r_tab.tag_configure("mien", foreground="#1f4fbf", font=("Segoe UI", 9, "bold"))
        lg = ttk.Frame(o)
        lg.pack(fill="x", pady=(0, 4))
        for coul, txt in (("#cfeedd", "★ meilleurs compromis selon tes critères"), ("#fbf1cf", "bons candidats"),
                          (None, "texte bleu gras = turbo déjà dans ta liste")):
            tk.Label(lg, text="  " + txt + "  ", bg=coul or lg.winfo_toplevel().cget("bg"),
                     fg="#1f4fbf" if coul is None else "#15211d").pack(side="left", padx=4)
        self.r_tab.pack(fill="both", expand=True)
        self.r_tab.bind("<Double-1>", lambda e: self.utiliser_selection())
        bb = ttk.Frame(o)
        bb.pack(fill="x", pady=6)
        bouton(bb, "➜ Utiliser dans le calculateur", self.utiliser_selection, "vert").pack(side="left", padx=4)
        bouton(bb, "+ Ajouter à ma liste", lambda: self.utiliser_selection(ouvrir=False), "violet").pack(side="left", padx=4)
        bouton(bb, "Copier l'ISIN", self.copier_isin_selection, "orange").pack(side="left", padx=4)
        ttk.Label(bb, text="Classement selon ton choix (par défaut : barrière la plus éloignée, la plus sûre). "
                           "Surlignage = calcul selon tes critères, pas un conseil.", foreground="#5d6b66").pack(side="left", padx=12)
        self.r_produits = {}

    def _rf(self, k, d):
        try:
            return float(self.r_vars[k].get().replace(",", "."))
        except ValueError:
            return d


    def _r_sj_de_l_actif(self):
        if self.ind["nom"] in SOUS_JACENTS:
            return self.ind["nom"]
        sym = str(self.ind.get("yahoo") or "").upper()
        for x in sous_jacents_perso():
            if self.ind["code"] in x["lies"] or (sym and x["ric"].upper() == sym):
                return x["nom"]
        return ""

    def _r_combo_valeurs(self):
        self.r_combo["values"] = list(sous_jacents_tous()) + [SJ_AJOUTER]

    def _r_sj_change(self):
        nouveau, ancien = self.r_sj.get(), self.r_sj_prec
        if nouveau == SJ_AJOUTER:
            self.r_sj.set(ancien)
            self.app.sj_ajouter_dialogue(self)
            return
        if ancien and ancien != nouveau:
            self.r_crit[ancien] = (self.r_vars["dmin"].get(), self.r_vars["dmax"].get())
        if nouveau != ancien:
            dmin, dmax = self.r_crit.get(nouveau) or (("%g" % DIST_DEFAUT_CAC[0], "%g" % DIST_DEFAUT_CAC[1]) if nouveau == "CAC 40" else ("auto", "auto"))
            self.r_vars["dmin"].set(dmin); self.r_vars["dmax"].set(dmax)
        self.r_sj_prec = nouveau

    def r_sj_choisir(self, nom):
        self._r_combo_valeurs()
        self.r_sj.set(nom)
        self._r_sj_change()

    def _r_sj_trouver(self):
        try:
            liste = sg_sous_jacents_best()
        except Exception as e:
            self.r_info.config(text="Liste des sous-jacents SG injoignable (%s) : choisis un sous-jacent dans la liste." % str(e)[:60],
                               foreground="#b3261e")
            return False
        x, sur = sous_jacent_sg_pour(self.ind, liste)
        if x is not None and (sur or messagebox.askyesno("Sous-jacent", "Chercher les turbos SG sur « %s » pour %s ?" % (x["nom"], self.ind["nom"]),
                                                         parent=self)):
            self.r_sj_propre = self.app.sj_ajouter(x, espace=self, lier=True)
            return True
        self.r_info.config(text="Pas de sous-jacent SG connu pour %s : choisis-en un dans la liste, ou « %s »." % (self.ind["nom"], SJ_AJOUTER),
                           foreground="#b3261e")
        return False

    def rechercher(self):
        if not self.r_sj.get() and not self._r_sj_trouver():
            return
        tous = sous_jacents_tous()
        if self.r_sj.get() not in tous:
            self.r_info.config(text="« %s » n'est plus dans ta liste : choisis un sous-jacent." % self.r_sj.get(), foreground="#b3261e")
            return
        asset, _ = tous[self.r_sj.get()]
        sens = self.r_sens.get()
        em = self.r_em.get() if hasattr(self, "r_em") else "SG"
        prods, erreurs = [], []
        try:
            self.winfo_toplevel().config(cursor="watch"); self.update()
            if em in ("SG", "SG + BNP"):
                try:
                    prods += sg_liste(asset, sens)
                except Exception as e:
                    erreurs.append("SG : %s" % e)
            if em in ("BNP Paribas", "SG + BNP") and self.r_sj.get() not in BNP_SOUS_JACENTS:
                if em == "BNP Paribas":
                    erreurs.append("BNP : seulement CAC, DAX, Dow et Nasdaq (choisis « SG »)")
            elif em in ("BNP Paribas", "SG + BNP"):
                try:
                    lb = bnp_liste(BNP_SOUS_JACENTS[self.r_sj.get()], sens, asset)
                    if not lb:
                        erreurs.append("BNP : aucune ligne lue sur produitsdebourse.bnpparibas.fr")
                    prods += lb
                except Exception as e:
                    erreurs.append("BNP : %s" % e)
                if erreurs:
                    try:
                        with open(os.path.join(DOSSIER, "veille_log.csv"), "a", encoding="utf-8") as f:
                            f.write(ligne_log("err", "Recherche turbos " + " · ".join(erreurs)))
                    except OSError:
                        pass
        finally:
            self.winfo_toplevel().config(cursor="")
        if erreurs and not prods:
            self.r_info.config(text="Site injoignable — " + " · ".join(erreurs), foreground="#b3261e")
            return
        sg_prods = [p for p in prods if p.get("Emetteur") != "BNP"]
        try:
            if asset == 579:
                niveau = niveau_direct(579)
            elif sg_prods:
                niveau = niveau_implicite([p for p in sg_prods if 0 < float(p.get("CurrentLeverage") or 0) <= 25])
            else:
                niveau = None
        except Exception:
            niveau = niveau_implicite(sg_prods) if sg_prods else None
        if not niveau:
            sj = [p["NiveauSJ"] for p in prods if p.get("NiveauSJ")]
            niveau = statistics.median(sj) if sj else None
        self.r_niveau = niveau
        echelle = ""
        if "auto" in (self.r_vars["dmin"].get().strip().lower(), self.r_vars["dmax"].get().strip().lower()):
            dd = distances_par_defaut(self.r_sj.get(), niveau)
            if dd:
                self.r_vars["dmin"].set("%g" % dd[0]); self.r_vars["dmax"].set("%g" % dd[1])
                echelle = " Distances mises à l'échelle de %s : %g à %g pts (≈ 3,6 à 6 %% du cours, comme 300-500 pts sur le CAC)." % (
                    self.r_sj.get(), dd[0], dd[1])
        dmin, dmax, lmax, smax = self._rf("dmin", 0), self._rf("dmax", 1e9), self._rf("lmax", 1e9), self._rf("smax", 100)
        dispo = []
        lignes = []
        for p in prods:
            if p.get("Status") not in (None, SG_ACTIF):
                continue
            bid = float(p.get("Bid") or 0)
            off, fiable = offre_estimee(p, niveau)
            bar, lev, par = float(p.get("Barrier") or p.get("Strike")), float(p.get("CurrentLeverage") or 0), sg_parite(p.get("Parity"))
            dist = (niveau - bar if sens == "CALL" else bar - niveau) if niveau else None
            if dist is not None and dist > 0:
                dispo.append((dist, lev))
            ecart = (off - bid) / off * 100 if off > 0 and fiable else None
            if dist is None or dist < dmin or dist > dmax or (lev and lev > lmax) or (ecart is not None and ecart > smax):
                continue
            ept = 100 / off / par if off > 0 else 0
            centre, demi = (dmin + dmax) / 2, max((dmax - dmin) / 2, 1)
            pen_ecart = (ecart if ecart is not None else smax / 2) / max(smax, 0.1)
            tri = self.r_tri.get()
            if tri.startswith("Barrière"):

                note = -(dist - dmin) / max(dmax - dmin, 1) + 0.3 * pen_ecart
            elif tri.startswith("Milieu"):
                note = pen_ecart + 0.7 * abs(dist - centre) / demi
            else:
                note = pen_ecart + 0.1 * abs(dist - centre) / demi
            lignes.append((note, ecart if ecart is not None else 99, p, dist, lev, bid, off, ept))
        lignes.sort(key=lambda x: x[0])
        self.r_tab.delete(*self.r_tab.get_children())
        self.r_produits = {}
        for i, (_, ec, p, dist, lev, bid, off, ept) in enumerate(lignes, 1):
            self.r_produits[p["Isin"]] = p
            tags = ("top",) if i <= 3 else ("bon",) if i <= 8 else ()
            if p["Isin"] in self.ref:
                tags += ("mien",)
            self.r_tab.insert("", "end", iid=p["Isin"], tags=tags, values=("★ %d" % i if i <= 3 else i, p.get("Emetteur", "SG"), p.get("Code", ""), p["Isin"], "%.2f" % float(p.get("Barrier") or p.get("Strike")),
                              "%.0f" % dist, "x %.1f" % lev if lev else "—", ("%.2f" if offre_estimee(p, niveau)[1] else "≈%.2f") % off if off else "—", "%.2f" % bid if bid else "—",
                              "%.1f" % ec if ec < 99 else "—", "%.2f" % ept))
        nb_bnp = sum(1 for p in prods if p.get("Emetteur") == "BNP")
        txt = "%d turbo(s) %s %s cotés (SG %d · BNP %d) · %d dans tes critères." % (len(prods), sens, self.r_sj.get(), len(prods) - nb_bnp, nb_bnp, len(lignes))
        txt += echelle
        if not lignes and dispo:
            ds, ls = [d_ for d_, _l in dispo], [l_ for _d, l_ in dispo if l_]
            txt += " Aucun dans tes critères : barrières cotées de %s à %s pts de distance%s." % (
                "%g" % arrondi_parlant(min(ds)), "%g" % arrondi_parlant(max(ds)),
                (", leviers de %.0f à %.0f" % (min(ls), max(ls))) if ls else "")
        if erreurs:
            txt += " ⚠ " + " · ".join(erreurs) + "."
        if any(not offre_estimee(p, niveau)[1] for p in sg_prods[:50]):
            txt += " Un prix SG est en retard sur le marché : « ≈ » = prix d'achat estimé, vérifie le prix réel chez ton courtier."
        txt += " Niveau estimé du sous-jacent ≈ %.1f." % niveau if niveau else " Prix indisponibles (marché fermé ?) : distance non calculable."
        self.r_info.config(text=txt, foreground="#0f6b5a")

    def _trier(self, col):
        lignes = [(self.r_tab.set(k, col), k) for k in self.r_tab.get_children("")]
        def cle(v):
            try:
                return (0, float(v[0].replace("x", "").replace("★", "").strip()), "")
            except ValueError:
                return (1, 0.0, v[0])
        inverse = getattr(self, "_tri_inv", False)
        lignes.sort(key=cle, reverse=inverse)
        self._tri_inv = not inverse
        for i, (_, k) in enumerate(lignes):
            self.r_tab.move(k, "", i)

    def copier_isin_selection(self):
        sel = self.r_tab.selection()
        if not sel:
            messagebox.showinfo("Recherche", "Sélectionne d'abord un turbo dans le tableau.")
            return
        self.clipboard_clear()
        self.clipboard_append(sel[0])
        self.r_info.config(text="ISIN %s copié : colle-le dans la recherche de ton courtier (Ctrl+V)." % sel[0], foreground="#c26a00")

    def utiliser_selection(self, ouvrir=True):
        sel = self.r_tab.selection()
        if not sel:
            messagebox.showinfo("Recherche", "Sélectionne d'abord un turbo dans le tableau.")
            return
        sj = self.r_sj.get()
        if sj not in SOUS_JACENTS and sj != self.r_sj_propre:
            messagebox.showinfo("Recherche", "Ce turbo porte sur « %s », pas sur %s : le calculateur le compterait sur le mauvais cours.\n\n"
                                "Ajoute d'abord cet actif (« ＋ Ajouter un actif » dans la liste du Graphique), puis cherche ses turbos "
                                "depuis lui. « Copier l'ISIN » reste possible." % (sj, self.ind["nom"]), parent=self)
            return
        p = self.r_produits[sel[0]]
        fiche = sg_vers_fiche(p)
        vente = prix_vivants(p, getattr(self, "r_niveau", None))[0]
        if getattr(self, "r_niveau", None) and vente > 0:
            fiche["decalage"] = round(mesurer_decalage(vente, self.r_niveau, fiche["strike"], fiche["parite"], fiche["sens"]), 3)
        self.ref[p["Isin"]] = fiche
        sauver_ref(self.ref)
        self._liste()
        if ouvrir:
            self.mode.set("turbo"); self._mode()
            self.isin.set(p["Isin"]); self.chercher()
            off = offre_estimee(p, getattr(self, "r_niveau", None))[0]
            if off > 0:

                ancien = self._f("entree", off)
                ecart_stop, ecart_obj = ancien - self._f("sortie", ancien - 0.2), self._f("cible", ancien + 0.3) - ancien
                if not (0 < ecart_stop < 0.6 * ancien) or not (0 < ecart_obj < 2 * ancien):
                    ecart_stop, ecart_obj = 0.20, 0.30
                delta = off - ancien
                self.v["entree"].set("%.2f" % off)
                self.v["sortie"].set("%.2f" % max(off - ecart_stop, 0.01))
                self.v["cible"].set("%.2f" % (off + ecart_obj))
                for lv, qv in self.renf:
                    try:
                        nv = float(lv.get().replace(",", ".")) + delta
                        if nv <= self._f("sortie", 0) or nv > off * 1.5:
                            lv.set(""); qv.set("")
                        else:
                            lv.set("%.2f" % nv)
                    except ValueError:
                        pass
            self.app._outil_montrer("calc", self)
        else:
            messagebox.showinfo("Recherche", "%s ajouté à ta liste." % p["Isin"])

    def maj_prix_turbo(self):
        isin = self._isin_courant()
        if not self.turbo or not RE_ISIN.fullmatch(isin or ""):
            messagebox.showinfo("Prix SG", "Choisis d'abord un turbo.")
            return
        if est_bnp(isin):
            return self._maj_prix_bnp(isin)
        try:
            self.winfo_toplevel().config(cursor="watch"); self.update()
            base = sg_get("Products/" + isin)
            if not base or base.get("Status") != SG_ACTIF:
                messagebox.showwarning("Prix SG", "%s n'est plus coté (désactivé ?)." % isin)
                return
            asset, sens = base["AssetId"], self.turbo.get("sens", "CALL")
            prods = sg_liste(asset, sens)
            p = next((x for x in prods if x.get("Isin") == isin), None)
            if not p or not float(p.get("Bid") or 0):
                messagebox.showinfo("Prix SG", "Pas de prix pour l'instant (marché fermé ?).")
                return
            if asset == 579:
                niveau = niveau_direct(579)
            else:
                autre = sg_liste(asset, "PUT" if sens == "CALL" else "CALL")
                f = lambda L: [x for x in L if 0 < float(x.get("CurrentLeverage") or 0) <= 25]
                niveau = niveau_implicite(f(prods) + f(autre))
            vente, prix, fiable = prix_vivants(p, niveau)
            self.v["px_lu"].set("%.2f" % vente)
            if niveau:
                self.v["cac_lu"].set("%.1f" % niveau)
            self.ref[isin].update(sg_vers_fiche(p))
            if niveau:
                self.ref[isin]["decalage"] = round(mesurer_decalage(vente, niveau, self.ref[isin]["strike"],
                                                                    self.ref[isin]["parite"], self.ref[isin]["sens"]), 3)
            sauver_ref(self.ref)
            self.turbo = self.ref[isin]
            self.info.config(text="Prix SG %s : vente %.2f € · achat %s%.2f € · indice ≈ %s" %
                             (dt.datetime.now().strftime("%H:%M:%S"), vente, "" if fiable else "≈", prix,
                              "%.1f" % niveau if niveau else "?"), foreground="#1f5fbf")
            self.calc()
        except Exception as e:
            messagebox.showerror("Prix SG", "Site SG injoignable : %s" % e)
        finally:
            self.winfo_toplevel().config(cursor="")

    def _maj_prix_bnp(self, isin):
        t = self.turbo
        u = BNP_PAR_CODE.get(t.get("indice"))
        try:
            self.winfo_toplevel().config(cursor="watch"); self.update()
            p = next((x for x in bnp_liste(u, t.get("sens", "CALL")) if x.get("Isin") == isin), None) if u else None
            if not p or p.get("Status") != SG_ACTIF:
                messagebox.showwarning("Prix BNP", "%s n'est plus coté (désactivé ?) ou introuvable chez BNP." % isin)
                return
            if not p.get("Bid"):
                messagebox.showinfo("Prix BNP", "Pas de prix pour l'instant (marché fermé ?).")
                return
            try:
                niveau = niveau_direct(579) if u == 255 else p.get("NiveauSJ")
            except Exception:
                niveau = p.get("NiveauSJ")
            niveau = niveau or p.get("NiveauSJ")
            self.v["px_lu"].set("%.2f" % float(p["Bid"]))
            if niveau:
                self.v["cac_lu"].set("%.1f" % niveau)
            self.ref[isin].update(sg_vers_fiche(p))
            if niveau:
                self.ref[isin]["decalage"] = round(mesurer_decalage(float(p["Bid"]), niveau, self.ref[isin]["strike"],
                                                                    self.ref[isin]["parite"], self.ref[isin]["sens"]), 3)
            sauver_ref(self.ref)
            self.turbo = self.ref[isin]
            self.info.config(text="Prix BNP %s : vente %.2f € · achat %.2f € · indice ≈ %s" %
                             (dt.datetime.now().strftime("%H:%M:%S"), float(p["Bid"]), float(p.get("Offer") or 0),
                              "%.1f" % niveau if niveau else "?"), foreground="#1f5fbf")
            self.calc()
        except Exception as e:
            messagebox.showerror("Prix BNP", "Site BNP injoignable : %s" % e)
        finally:
            self.winfo_toplevel().config(cursor="")

    def copier_ticket(self):
        if not self.turbo:
            messagebox.showinfo("Ticket", "Choisis d'abord un turbo.")
            return
        isin = self._isin_courant()
        t = self.turbo
        def u_(x):
            try:
                v = float(str(x).replace(",", "."))
            except ValueError:
                return str(x)
            if self.mode.get() == "indice":
                return "%.2f € (indice %s)" % (prix_turbo(v, t["strike"], t["parite"], t["sens"], decalage_de(t)), x)
            return "%.2f €" % v
        lignes = ["TICKET (à saisir manuellement chez ton courtier)",
                  "ISIN à taper : %s   (mnémo SG %s — %s %s, barrière %s)" % (isin, self.turbo.get("code") or "—", self.turbo.get("indice"), self.turbo.get("sens"), self.turbo.get("barriere")),
                  "Achat : %s turbos — ordre à cours limité %s" % (self.v["base"].get(), u_(self.v["entree"].get())),
                  "Stop (vente) : %s   |   Objectif : %s" % (u_(self.v["sortie"].get()), u_(self.v["cible"].get()))]
        for i, (lv, qv) in enumerate(self.renf, 1):
            if lv.get().strip() and qv.get().strip():
                lignes.append("Renfort %d : %s turbos à %s" % (i, qv.get(), u_(lv.get())))
        if self.verdict.cget("text"):
            lignes.append("Verdict : " + self.verdict.cget("text"))
        txt = "\n".join(lignes)
        self.clipboard_clear()
        self.clipboard_append(txt)
        messagebox.showinfo("Ticket copié", txt + "\n\n(Copié dans le presse-papiers.)")

    def supprimer(self):
        isin = self._isin_courant()
        if isin not in self.ref:
            messagebox.showinfo("Supprimer", "Choisis d'abord un turbo de la liste.")
            return
        if not messagebox.askyesno("Supprimer", "Retirer %s de la liste ?\n(turbo désactivé ou vendu — une sauvegarde est gardée)" % isin):
            return
        del self.ref[isin]
        sauver_ref(self.ref)
        self.isin.set("")
        self.turbo = None
        self._liste()
        self.info.config(text="%s retiré de la liste." % isin, foreground="#5d6b66")
        self.calc()


    def _f(self, cle, defaut=0.0):
        try:
            return float(self.v[cle].get().replace(",", "."))
        except (ValueError, KeyError):
            return defaut

    _icone_nom = None

    def _icone(self, veille=False):
        nom = "icone_veille" if veille else "icone_trading"
        if Poste._icone_nom == nom:
            return
        ico, png = os.path.join(DOSSIER_APP, nom + ".ico"), os.path.join(DOSSIER_APP, nom + "_256.png")
        try:
            if os.name == "nt" and os.path.exists(ico):
                self.iconbitmap(default=ico)
            if os.path.exists(png):
                self._img_icone = tk.PhotoImage(file=png)
                self.iconphoto(True, self._img_icone)
            icone_fenetre(int(self.winfo_toplevel().wm_frame(), 16), ico)
            Poste._icone_nom = nom
        except Exception:
            pass

    def _vider(self):
        for lb in self.kpi.values():
            lb.config(text="—")
        self.tab.delete(*self.tab.get_children())
        self.alertes.delete("1.0", "end")

    def calc(self):
        if not hasattr(self, "alertes"):
            return
        self._vider()
        if not self.turbo:
            self.verdict.config(text="Choisis un turbo dans la liste (ou tape son ISIN puis OK).", bg="#fbf0dc", fg="#9a5b00")
            return
        t = dict(self.turbo)
        px, cac = self._f("px_lu", 0), self._f("cac_lu", 0)
        if px > 0 and cac > 0:
            t["decalage"] = mesurer_decalage(px, cac, t["strike"], t["parite"], t["sens"])
            self.cac_lu.config(text="Décalage SG mesuré : %+.2f € (≈ %+.0f pts d'indice) — conversions indice ↔ turbo corrigées."
                               % (t["decalage"], t["decalage"] * t["parite"]))
        elif px > 0:
            self.cac_lu.config(text="Indice estimé ≈ %.1f (décalage SG par défaut %.2f €). Saisis aussi l'indice pour le mesurer."
                               % cac_depuis_turbo(px, t["strike"], t["parite"], t["sens"], decalage_de(t)))
        else:
            src = "mesuré" if self.turbo.get("decalage") is not None else "par défaut"
            self.cac_lu.config(text="Décalage SG %s : %+.2f € (≈ %+.0f pts)%s"
                               % (src, decalage_de(t), decalage_de(t) * t["parite"],
                                  "." if src == "mesuré" else ". Clique sur « Mettre à jour le prix (SG) » pour le mesurer."))
        renforts = []
        for lv, qv in self.renf:
            try:
                l, q = float(lv.get().replace(",", ".")), float(qv.get().replace(",", "."))
                if q > 0:
                    renforts.append((l, q))
            except ValueError:
                pass
        if self._f("entree") <= 0 or self._f("sortie") <= 0 or self._f("base") <= 0:
            self.verdict.config(text="Saisie incomplète : renseigne l'entrée, la quantité de base et le niveau de sortie (nombres).",
                                bg="#fbf0dc", fg="#9a5b00")
            return
        entree, sortie, cible, ecart = self._f("entree"), self._f("sortie"), self._f("cible"), self._f("ecart")
        if self.mode.get() == "turbo":

            conv = lambda x: cac_depuis_turbo(x, t["strike"], t["parite"], t["sens"], decalage_de(t))
            entree, sortie, cible = conv(entree), conv(sortie), conv(cible)
            renforts = [(conv(l), q) for l, q in renforts]
            ecart = 0.0
            self.cac_lu.config(text=self.cac_lu.cget("text") + "\nSaisie en prix turbo : 0,01 € de turbo = %.0f point(s) d'indice. "
                               "Stop à %.0f pts sous l'entrée, objectif à %.0f pts." % (t["parite"] / 100, abs(entree - sortie), abs(cible - entree)))
        d = 1 if t["sens"] == "CALL" else -1
        if d * (entree - t["barriere"]) <= 0:
            self.verdict.config(text="Turbo désactivé à ce niveau : l'entrée est au-delà de la barrière (%.2f). Choisis un autre turbo ou retire-le (« Supprimer ce turbo »)."
                                % t["barriere"], bg="#fbe7e5", fg="#b3261e")
            return
        res = calculer(t, entree, self._f("base"), sortie, cible, renforts,
                       ecart, self._f("frais"), self._f("pmax", 100), int(self._f("nmax", 3)), self._f("coupe", 150))
        if not res:
            return
        if res["levier"] > 60:
            res["alertes"].append(("warn", "Levier x %.0f : turbo proche de sa barrière, chaque point contre toi pèse lourd." % res["levier"]))
        cap_dispo = self._f("capital", 0)
        if cap_dispo and res["cout"] > cap_dispo:
            res["alertes"].append(("bad", "Capital engagé (%.0f €) supérieur au capital disponible (%.0f €) : l'ordre ne passera pas en entier."
                                   % (res["cout"], cap_dispo)))
            if res["verdict"][0] != "bad":
                res["verdict"] = ("bad", "Plan à corriger : capital insuffisant pour tous les renforts.")
        couleurs = {"ok": ("#e5f3e8", "#1f7a3a"), "warn": ("#fbf0dc", "#9a5b00"), "bad": ("#fbe7e5", "#b3261e")}
        bg, fg = couleurs[res["verdict"][0]]
        if res["verdict"][0] == "ok" and not self.cfg["rappels"].get():
            self.verdict.config(text="", bg=self.winfo_toplevel().cget("bg"))
        else:
            self.verdict.config(text=res["verdict"][1], bg=bg, fg=fg)
        e = lambda x: ("%+.2f €" % x).replace(".", ",")
        self.kpi["perte"].config(text=e(res["perte"]))
        self.kpi["gain"].config(text=e(res["gain"]))
        self.kpi["pru"].config(text="%.3f €" % res["pru"])
        self.kpi["pm"].config(text="%.1f" % res["point_mort"])
        self.kpi["qte"].config(text="%d" % res["qte"])
        self.kpi["ept"].config(text="%.2f €" % res["eur_pt"])
        self.kpi["cap"].config(text="%.2f €" % res["cout"])
        self.kpi["bar"].config(text="%d pts" % res["dist_bar"])
        if self.mode.get() == "turbo":
            self.kpi["coupe"].config(text="%.2f € turbo" % prix_turbo(res["niveau_coupure"], t["strike"], t["parite"], t["sens"], decalage_de(t)))
            self.tab.heading("niv", text="Équiv. indice")
        else:
            self.kpi["coupe"].config(text="%.1f" % res["niveau_coupure"])
            self.tab.heading("niv", text="Niveau indice")
        cap = self._f("capital", 10000)
        recale = self._f("px_lu", 0) > 0 and self._f("cac_lu", 0) > 0
        self.kpi["levier"].config(text="x %.1f%s" % (res["levier"], "" if recale or self.mode.get() == "indice" else " (≈)"))
        self.kpi["ptcap"].config(text="%.1f %% / %.1f %%" % (100 * self._f("pmax", 100) / cap, 100 * self._f("coupe", 150) / cap) if cap else "—")
        self.kpi["bmax"].config(text=("%d turbos" % res["base_max"]) if res["base_max"] > 0 else "aucune")
        self.tab.delete(*self.tab.get_children())
        for lab, lvl, p, q, perte in res["paliers"]:
            self.tab.insert("", "end", text=lab, values=("%.1f" % lvl, "%.3f" % p, "%d" % q, e(perte)))
        self.alertes.delete("1.0", "end")
        if not res["alertes"]:
            self.alertes.insert("end", "Aucune alerte.")
        for niv, msg in res["alertes"]:
            self.alertes.insert("end", "• " + msg + "\n", niv)


    def _charger_reglages(self, r=None):
        try:
            if r is None:
                raise ValueError("aucun réglage")
            self.isin.set(r.get("isin", self.isin.get()))
            self.mode.set(r.get("mode", "indice"))
            vr = r.get("veilleur", {})
            if vr.get("unite_signaux"):
                self.w_ut.set(vr["unite_signaux"])
            if "periode" in vr and (vr["periode"] in PERIODES or vr["periode"] == ""):
                self.t_periode.set(vr["periode"])
            if vr.get("type_graphique") in TYPES_GRAPHIQUE:
                self.t_type.set(vr["type_graphique"])
            if vr.get("unite_graphique"):
                self.t_ut.set(UT_ANCIENNES.get(vr["unite_graphique"], vr["unite_graphique"]))

            if False:
                self.w_ut.set(MODE_CONF5)
            self.cfg["conf_v37"].set(True)
            if "son" in vr:
                self.w_son.set(bool(vr["son"]))
            for k, val in r.get("config", {}).items():
                if k in self.cfg:
                    self.cfg[k].set(val)
            for grp, cible in (("veilleur", getattr(self, "w_vars", {})), ("liquidite", getattr(self, "l_vars", {}))):
                for k, val in r.get(grp, {}).items():
                    if k in cible:
                        cible[k].set(val)
            rech = r.get("recherche", {})


            sj_save = rech.get("sj")
            if isinstance(rech.get("crit"), dict):
                self.r_crit.update({str(n): tuple(map(str, v))[:2] for n, v in rech["crit"].items() if isinstance(v, (list, tuple)) and len(v) == 2})
            if sj_save and sj_save != self.r_sj.get() and sj_save in sous_jacents_tous():
                self.r_sj.set(sj_save); self.r_sj_prec = sj_save
            sj_save = sj_save or "CAC 40"
            for k, val in rech.items():
                if k == "tri":
                    self.r_tri.set(val)
                elif k == "emetteur":
                    self.r_em.set(val)
                elif k in ("dmin", "dmax"):
                    if sj_save == self.r_sj.get():
                        self.r_vars[k].set(val)
                elif k in self.r_vars:
                    self.r_vars[k].set(val)
            for k, val in r.get("champs", {}).items():
                if k in self.v:
                    self.v[k].set(val)
            for (lv, qv), (l, q) in zip(self.renf, r.get("renforts", [])):
                lv.set(l); qv.set(q)
        except (OSError, ValueError):
            pass
        self.chercher()

    def _reglages_espace(self):
        return {"isin": self.isin.get(), "mode": self.mode.get(),
                "recherche": dict({k: v.get() for k, v in self.r_vars.items()}, tri=self.r_tri.get(), emetteur=self.r_em.get(),
                                  sj=self.r_sj.get(), crit={n: list(v) for n, v in self.r_crit.items()}),
                "veilleur": dict({k: v.get() for k, v in self.w_vars.items()}, unite_signaux=self.w_ut.get(), unite_graphique=self.t_ut.get(), type_graphique=self.t_type.get(), periode=self.t_periode.get(),
                                 son=self.w_son.get()),
                "liquidite": {k: v.get() for k, v in self.l_vars.items() if k not in ("hjour", "bjour")},
                "champs": {k: v.get() for k, v in self.v.items()},
                "renforts": [(lv.get(), qv.get()) for lv, qv in self.renf]}


class Espace(Poste, ttk.Frame):
    def __init__(self, app, parent, ind, reglages):
        ttk.Frame.__init__(self, parent)
        self.app, self.ind = app, ind
        self.ref = app.ref
        self.turbo = None
        self.v = {}
        self.lab = {}
        self._ui()
        if not self._est_cac():
            for k in ("niveaux", "veille", "hveille", "bveille"):
                self.w_vars[k].set("")
            for k in ("pwh", "pwl", "ampl"):
                if k in self.l_vars:
                    self.l_vars[k].set("")

            E = self._ech()
            fmt = lambda v: ("%.0f" % v) if v >= 10 else ("%.2f" % v)
            self.w_vars["meche"].set(fmt(6 * E))
            if "tol" in self.l_vars:
                self.l_vars["tol"].set(fmt(3 * E)); self.l_vars["portee"].set(fmt(200 * E))
        self._ui_news_actif()
        self._charger_reglages(reglages)
        self._w_remplir_table()
        self._mode_prec = None
        self._mode(convertir=False)
        self.calc()


    def _ui_news_actif(self):
        o = ttk.Frame(self.app.outils["news_actif"]["pile"], padding=8)
        self.onglet_news_actif = o
        self.na_etat = ttk.Label(o, text="", foreground="#5d6b66")
        self.na_etat.pack(anchor="w", pady=(6, 2))
        ttk.Label(o, text="Agenda du jour qui concerne %s (heure de Paris)" % self.ind["nom"], font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.na_agenda = ttk.Treeview(o, columns=("h", "pays", "impact", "titre", "prev", "pub", "avant", "lect"), show="headings", height=6)
        for c_, t_, w_ in (("h", "Heure", 55), ("pays", "Pays", 45), ("impact", "Impact", 70), ("titre", "Événement", 300),
                           ("prev", "Prévision", 75), ("pub", "Publié", 75), ("avant", "Précédent", 75), ("lect", "Lecture probable", 520)):
            self.na_agenda.heading(c_, text=t_)
            self.na_agenda.column(c_, width=w_, anchor="w")
        for tag, coul in (("High", "#b3261e"), ("Medium", "#c26a00"), ("Low", "#5d6b66")):
            self.na_agenda.tag_configure(tag, foreground=coul)
        self.na_agenda.tag_configure("lec_baisse", background="#fbe3e1")
        self.na_agenda.tag_configure("lec_hausse", background="#dff3e4")
        self.na_agenda.tag_configure("passe", background="#eeeeee")
        self.na_agenda.pack(fill="x")
        ttk.Label(o, text="Titres sur %s (double-clic = ouvrir l'article ; ★ = concerne le marché ; ● = nouveau)" % self.ind["nom"],
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 0))
        self.na_titres = ttk.Treeview(o, columns=("h", "src", "titre"), show="headings")
        for c_, t_, w_ in (("h", "Heure", 60), ("src", "Source", 130), ("titre", "Titre", 900)):
            self.na_titres.heading(c_, text=t_)
            self.na_titres.column(c_, width=w_, anchor="w")
        self.na_titres.tag_configure("cle", foreground="#1f5fbf", font=("Segoe UI", 9, "bold"))
        self.na_titres.tag_configure("nouveau", background="#fff6dc")
        self.na_titres.pack(fill="both", expand=True)
        self.na_titres.bind("<Double-1>", self._news_actif_ouvrir)
        ttk.Label(o, text="Filtre : mots-clés de l'actif (indice, pays, banque centrale, grandes valeurs) + flux Yahoo dédié. "
                          "Les flux sont lus une seule fois pour tout le logiciel (toutes les 5 min).",
                  foreground="#5d6b66").pack(anchor="w", pady=(4, 0))
        self.na_liens, self.na_vus, self.na_nouveaux = {}, set(), 0
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._news_actif_vu(), add=True)

    def _news_actif_titres(self):
        app = self.app
        mots = mots_actif(self.ind)
        trad = getattr(app, "n_trad", {})
        vus, out = set(), []
        for n in list(getattr(app, "n_par_actif", {}).get(self.ind["code"], [])) + list(getattr(app, "n_tous", [])):
            texte = (n["titre"] + " " + trad.get(n["titre"], "")).lower()
            dedie = n["source"].startswith("Yahoo · ")
            if not dedie and not any(m in " %s " % texte for m in mots):
                continue
            cle = n["titre"].strip().lower()
            if cle in vus:
                continue
            vus.add(cle)
            out.append(n)
        return sorted(out, key=lambda x: x["t"], reverse=True)

    def _news_actif_afficher(self):
        app = self.app
        pays = pays_actif(self.ind)
        maintenant = dt.datetime.now()
        self.na_agenda.delete(*self.na_agenda.get_children())
        for ev in getattr(app, "n_evts", []):
            if ev["pays"] not in pays:
                continue
            sens, phrase = lecture_stat(ev)
            tags = (ev["impact"],) + (("passe",) if ev["t"] < maintenant else ()) + (("lec_" + sens,) if sens in ("baisse", "hausse") else ())
            self.na_agenda.insert("", "end", values=(ev["t"].strftime("%H:%M"), ev["pays"],
                                                     {"High": "● FORT", "Medium": "● moyen", "Low": "faible"}.get(ev["impact"], ev["impact"]),
                                                     ev["titre"], ev["prev"], ev.get("pub", ""), ev["avant"], phrase), tags=tags)
        titres = self._news_actif_titres()
        traduire = bool(app.cfg["trad"].get())
        trad = getattr(app, "n_trad", {})
        self.na_titres.delete(*self.na_titres.get_children())
        self.na_liens = {}
        visible = self.app._outil_visible("news_actif", self)
        nouveaux = 0
        for i, n in enumerate(titres):
            iid = "a%d" % i
            self.na_liens[iid] = n["lien"]
            titre = trad.get(n["titre"], n["titre"]) if traduire and titre_anglais(n) else n["titre"]
            neuf = n["titre"] not in self.na_vus
            if neuf and not visible:
                nouveaux += 1
            tags = (("cle",) if n["cle"] else ()) + (("nouveau",) if neuf and self.na_vus else ())
            self.na_titres.insert("", "end", iid=iid, tags=tags, values=(
                n["t"].strftime("%H:%M"), n["source"].replace("Yahoo · ", "Yahoo "), ("● " if neuf and self.na_vus else "") +
                ("★ " if n["cle"] else "") + titre))
        premier = not self.na_vus
        if visible or premier:
            self.na_vus |= {n["titre"] for n in titres}
            nouveaux = 0
        self.na_nouveaux = nouveaux
        self.app._outil_compteur("news_actif", self, nouveaux)
        self.na_etat.config(text="%d titre(s) sur %s aujourd'hui · %d événement(s) à l'agenda · mise à jour %s" % (
            len(titres), self.ind["nom"], len(self.na_agenda.get_children()), maintenant.strftime("%H:%M")))

    def _news_actif_vu(self):
        try:
            if self.app._outil_visible("news_actif", self):
                self.na_vus |= {n["titre"] for n in self._news_actif_titres()}
                self.na_nouveaux = 0
                self.app._outil_compteur("news_actif", self, 0)
        except Exception:
            pass

    def _news_actif_ouvrir(self, _e=None):
        sel = self.na_titres.selection()
        if sel and self.na_liens.get(sel[0]):
            ouvrir_lien_sur(self.na_liens[sel[0]])

    def __getattr__(self, k):
        app = self.__dict__.get("app")
        if app is None or k.startswith("__"):
            raise AttributeError(k)
        return getattr(app, k)

    def _demarrage_auto(self):
        if self.cfg["veille_auto"].get():
            self.maj_veille_auto()
        self.charger_historique()
        if self._seance_europe():
            self._tdb_charger_jours()
        self.after(RATTRAPAGE_MS, self._w_rattrapage)
        if self._est_cac() and self.cfg["auto_veille"].get() and not self.w_actif:
            self.veille_basculer()
        self.after(200, self._tdb_dessiner)

    def _etat_veille(self, prix=None):
        Poste._etat_veille(self, prix)
        self.app._onglets_etat()

    def _w_rattrapage(self):
        try:
            maintenant = dt.datetime.now()
            if self.w_actif and (rattrapage_utile(self.ind["aid"], maintenant) if self.ind.get("aid") else True):
                self.charger_historique(silencieux=True)
        except Exception as ex:
            journal_erreur("rattrapage %s" % self.ind["nom"], ex)
        self.after(RATTRAPAGE_MS, self._w_rattrapage)

    def charger_historique(self, silencieux=False):
        q = queue.Queue()

        def tache():
            res = {}
            for iv in ("1m", "5m", "15m", "60m"):
                try:
                    res[iv] = historique_intraday(self.ind["yahoo"], iv)
                except Exception:
                    res[iv] = []
            q.put(res)
        threading.Thread(target=tache, daemon=True).start()

        def fin():
            if q.empty():
                self.after(300, fin)
                return
            res = q.get()
            n = 0


            if res["5m"]:
                res["5m"] = agreger(res["5m"], 5)
            if res["15m"]:
                res["15m"] = agreger(res["15m"], 15)
            if res["60m"] or res["15m"]:
                exact = agreger(res["15m"], 60) if res["15m"] else []
                debut = exact[0]["t"] if exact else None
                ancien = [b for b in agreger(res["60m"], 60) if debut is None or b["t"] < debut] if res["60m"] else []
                res["60m"] = ancien + exact
            for iv, bg in (("5m", self.w_b5m), ("15m", self.w_b15m), ("60m", self.w_b60m)):
                if res[iv]:
                    histo = reparer_courante(bg.courante, res[iv])
                    bg.liste = fusion_bougies([b for b in bg.liste if b["t"].minute % bg.m == 0 or bg.m == 60], histo)
                    n += len(res[iv])
            if res["1m"]:
                self.w_b3m.liste = fusion_bougies(self.w_b3m.liste, reparer_courante(self.w_b3m.courante, agreger(res["1m"], 3)))
            if n:
                self._w_sauver_bougies()
                self._w_remplir_table()
                self.w_maj_confluence()
                self._tdb_dessiner()
                if not silencieux:
                    self._w_log("Historique Yahoo chargé : %d bougies 5 min, %d en 15 min, %d en 1 h (différé ~15 min, complété en direct par la veille)."
                                % (len(res["5m"]), len(res["15m"]), len(res["60m"])))
            elif silencieux:
                pass
            else:
                self._w_log("Historique Yahoo indisponible pour %s : le graphique se construit avec la veille." % self.ind["nom"], "err")
        self.after(300, fin)


class App(Poste, tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title(NOM_LOGICIEL + " — CAC 40 · DAX · Dow · Nasdaq")
        self._icone()
        self.geometry("1260x760")
        self.minsize(1100, 680)
        self.ref = charger_ref()
        regl, msg_regl = lire_json_protege(REGLAGES, {}, "Réglages")
        if not isinstance(regl, dict):
            regl = {}
        if "indices" not in regl and regl:
            regl = {"config": regl.get("config", {}), "indices": {"CAC40": regl}}
        self._cfg_init()
        for k, val in regl.get("config", {}).items():
            if k in self.cfg:
                self.cfg[k].set(val)
        for k in ("theme", "theme_jour"):
            self.cfg[k].set(THEMES_ANCIENS.get(self.cfg[k].get(), self.cfg[k].get()))
        THEME[0] = self.cfg["theme"].get() if self.cfg["theme"].get() in PALETTES else "Héliotrope"
        try:
            purger_log(max(int(float(self.cfg["rgpd_log_jours"].get())), 1))
        except ValueError:
            purger_log(90)
        self.nb = ttk.Notebook(self, style=self._style_ruban())
        self.nb.pack(fill="both", expand=True)
        self.nb.bind("<ButtonPress-1>", self._croix_appui, True)
        self.nb.bind("<ButtonRelease-1>", self._croix_relache)
        self.nb.bind("<Motion>", self._croix_survol)
        self._regl_indices = regl.get("indices", {})
        self.masques = list(regl.get("masques", []))
        style = ttk.Style(self)
        style.configure("Big.TLabel", font=("Segoe UI", 11, "bold"))
        self._img_onglets = []
        self.onglet_recap = ttk.Frame(self.nb, padding=10)
        self.nb.add(self.onglet_recap, text="  Récap  ")
        self._pastille(self.onglet_recap, "#b8860b")
        self.espaces = {}
        self.onglet_graph = ttk.Frame(self.nb, padding=6)
        self.nb.add(self.onglet_graph, text="  Graphique  ")
        self._pastille(self.onglet_graph, "#7b5ea7")
        self.g_bandeau_pile = ttk.Frame(self.onglet_graph)
        self.g_bandeau_pile.pack(fill="x")
        self.outils = {}
        for cle, titre, ic, coul in (("veille", "Veilleur", "oeil", "#c62828"), ("liq", "Liquidité", "goutte", "#6a3fb5"),
                                     ("news_actif", "News de l'actif", "news", "#c26a00"),
                                     ("calc", "Calculateur", "calc", "#1f5fbf"), ("sg", "Chercher un turbo", "cible", "#0f8b8d")):
            self._outil_ui(cle, titre, ic, coul)
        self.onglet_journal = ttk.Frame(self.nb, padding=8)
        self.nb.add(self.onglet_journal, text="  Journal  ")
        self._pastille(self.onglet_journal, "#8e24aa")
        self.onglet_news = ttk.Frame(self.nb, padding=10)
        self.nb.add(self.onglet_news, text="  News  ")
        self._pastille(self.onglet_news, "#c26a00")
        self._outil_ui("cfg", "Configuration", "roue", "#5d6b66")
        self.onglet_forum = None
        if FORUM_URL:
            self.onglet_forum = ttk.Frame(self.nb, padding=20)
            self.nb.add(self.onglet_forum, text="  Forum  ")
            self._pastille(self.onglet_forum, "#1f7a3a")
        self.onglet_don = None
        if DON_URL:
            self.onglet_don = ttk.Frame(self.nb, padding=20)
            self.nb.add(self.onglet_don, text="  Soutenir  ")
            self._pastille(self.onglet_don, "#c2185b")
        self.onglet_info = ttk.Frame(self.nb, padding=20)
        self.nb.add(self.onglet_info, text="  Info  ")
        self._pastille(self.onglet_info, "#8a8295")
        self.onglet_plus = None
        for ind in [i for i in INDICES if i["code"] not in self.masques] + regl.get("perso", []):
            self._creer_espace(ind, dict(regl.get("indices", {}).get(ind["code"], {}), config=regl.get("config", {})))
        self._onglet_prec = self.onglet_recap
        self.nb.bind("<<NotebookTabChanged>>", self._onglet_change)
        THEME[0] = self.cfg["theme"].get() if self.cfg["theme"].get() in PALETTES else "Héliotrope"
        if not regl.get("config", {}).get("sans_scenario_v44"):
            self.cfg["g_interv"].set(False)
        self.cfg["sans_scenario_v44"].set(True)
        if not regl.get("config", {}).get("elliott_graph_v59"):
            inds = [x for x in self.cfg["g_ind"].get().split("|") if x]
            if "Vagues d'Elliott (15 min)" not in inds:
                self.cfg["g_ind"].set("|".join(inds + ["Vagues d'Elliott (15 min)"]))
        self.cfg["elliott_graph_v59"].set(True)
        if not regl.get("config", {}).get("squeeze_v61"):
            inds = [x for x in self.cfg["g_ind"].get().split("|") if x]
            if "Squeeze Momentum (LazyBear)" not in inds:
                self.cfg["g_ind"].set("|".join(inds + ["Squeeze Momentum (LazyBear)"]))
        self.cfg["squeeze_v61"].set(True)
        if not regl.get("config", {}).get("jauge_v62"):
            inds = [x for x in self.cfg["g_ind"].get().split("|") if x]
            if "Jauge d'alignement (6 signaux)" not in inds:
                self.cfg["g_ind"].set("|".join(inds + ["Jauge d'alignement (6 signaux)"]))
        self.cfg["jauge_v62"].set(True)
        self._ui_news(self.onglet_news)
        self._ui_recap(self.onglet_recap)
        self._ui_graph(self.onglet_graph)
        self._ui_journal(self.onglet_journal)
        self.after(3000, self._titre_maj)
        self._ui_info(self.onglet_info)
        if self.onglet_forum is not None:
            self._ui_forum(self.onglet_forum)
        if self.onglet_don is not None:
            self._ui_don(self.onglet_don)
        e0 = self._espace_nom(self.cfg["g_actif"].get()) or next(iter(self.espaces.values()), None)
        if e0 is not None:
            self._actif_sync(e0)
        self.nb.select(self.onglet_recap)
        self.protocol("WM_DELETE_WINDOW", self.fermer)
        self.protocol("WM_SAVE_YOURSELF", self.sauver_reglages)
        self.after(REGLAGES_AUTO_MS, self._reglages_auto)
        msgs = [m for m in [msg_regl] + [getattr(self, "_msg_donnees", None)]
                + [e.__dict__.get("_msg_donnees") for e in self.espaces.values()] if m]
        if msgs:
            self.after(2000, lambda: messagebox.showwarning("Données", "\n\n".join(msgs)))

        coin = tk.Frame(self, bg=RUBAN_FOND)
        coin.place(relx=1.0, x=-8, y=4, anchor="ne")

        self.nuit = ModeNuit(self)


        nuit_lbl = tk.Label(coin, font=("Segoe UI Symbol", 15), cursor="hand2", bg=RUBAN_FOND, padx=4)
        nuit_lbl.pack(side="left", padx=(0, 10))
        maj_nuit_lbl = lambda: nuit_lbl.config(text="☀" if self.nuit.actif else "☾", bg=coin.cget("bg"),
                                               fg="#f5c518" if self.nuit.actif else "#6b4fa8")
        nuit_bulle = lambda: "Passer en mode jour" if self.nuit.actif else "Passer en mode nuit"
        nuit_lbl.bind("<Enter>", lambda e: self._g_bulle(nuit_lbl, nuit_bulle()))
        nuit_lbl.bind("<Leave>", lambda e: self._g_bulle(None, ""))
        nuit_lbl.bind("<Button-1>", lambda e: (self.nuit.appliquer(not self.nuit.actif), maj_nuit_lbl(), self._g_bulle(None, "")))
        self.cfg["mode_nuit"].trace_add("write", lambda *a: maj_nuit_lbl())
        maj_nuit_lbl()
        lien = tk.Label(coin, text="ⓘ Confidentialité", font=("Segoe UI", 8), fg="#8a8295", cursor="hand2", bg=RUBAN_FOND)
        lien.pack(side="left")
        lien.bind("<Button-1>", lambda e: self._confidentialite())
        lien.bind("<Enter>", lambda e: lien.config(fg="#7b5ea7", font=("Segoe UI", 8, "underline")))
        lien.bind("<Leave>", lambda e: lien.config(fg="#8a8295", font=("Segoe UI", 8)))
        self.ruban_coin, self.ruban_lien, self._ruban_etat = coin, lien, None
        self.nb.bind("<Configure>", lambda e: self._ruban_ajuster(), add=True)
        self.after_idle(self._ruban_ajuster)
        if self.cfg["mode_nuit"].get():
            self.after(50, lambda: (self.nuit.appliquer(True), maj_nuit_lbl()))
        for i, e in enumerate(self.espaces.values()):
            self.after(1500 + 2500 * i, e._demarrage_auto)

    def _g_decaler(self, sens):
        geo = getattr(self, "_g_geo", None)
        pas = max(1, (len(geo["bars"]) + max(-int(getattr(self, "g_decal", 0)), 0)) // 5) if geo else 5
        self.g_decal = int(getattr(self, "g_decal", 0)) + sens * pas
        self._g_dessiner()

    def _g_centrer(self):
        geo = getattr(self, "_g_geo", None)
        if not geo:
            return
        total = len(geo["bars"]) + max(-int(getattr(self, "g_decal", 0)), 0)
        self.g_decal = -(max(total, 6) // 2)
        self._g_dessiner()

    def _g_capture(self):
        dossier = os.path.join(DOSSIER, "captures")
        os.makedirs(dossier, exist_ok=True)
        nom = "%s_%s" % (self.cfg["g_actif"].get().replace(" ", "_"), dt.datetime.now().strftime("%Y-%m-%d_%H%M%S"))
        cv = self.g_cv
        self.update_idletasks()
        try:
            from PIL import ImageGrab
            x, y = cv.winfo_rootx(), cv.winfo_rooty()
            ch = os.path.join(dossier, nom + ".png")
            ImageGrab.grab(bbox=(x, y, x + cv.winfo_width(), y + cv.winfo_height())).save(ch)
        except Exception:
            ch = os.path.join(dossier, nom + ".ps")
            cv.postscript(file=ch, colormode="color")
        messagebox.showinfo("Image", "Graphique enregistré :\n%s" % ch)

    def _creer_espace(self, ind, reglages):
        e = Espace(self, self.nb, ind, reglages)
        self.espaces[ind["code"]] = e
        self._outil_inscrire(e)
        return e

    def _onglet_change(self, _e=None):
        if self.onglet_plus is not None and self.nb.select() == str(self.onglet_plus):
            self.nb.select(self._onglet_prec)
            self.after(50, self.ajouter_dialogue)
        else:
            self._onglet_prec = self.nb.select()

    def ajouter_dialogue(self):
        d = tk.Toplevel(self)
        d.title("Ajouter une action, un indice, une devise…")
        d.geometry("760x460")
        d.transient(self)
        h = ttk.Frame(d, padding=10)
        h.pack(fill="x")
        ttk.Label(h, text="Nom ou code :").pack(side="left")
        q = tk.StringVar()
        ent = ttk.Entry(h, textvariable=q, width=40)
        ent.pack(side="left", padx=6)
        ent.focus_set()
        etat = ttk.Label(d, text="Ex. : LVMH, TotalEnergies, Apple, Nikkei, or, pétrole, EUR/USD, bitcoin…", foreground="#5d6b66", padding=(10, 0))
        etat.pack(anchor="w")
        if self.masques:
            fm = ttk.Frame(d, padding=(10, 4))
            fm.pack(fill="x")
            ttk.Label(fm, text="Indices retirés (temps réel SG) :").pack(side="left")
            for code in self.masques:
                ind = next((i for i in INDICES if i["code"] == code), None)
                if ind:
                    bouton(fm, "↺ " + ind["nom"], lambda c=code: self._reafficher(c, d), "vert").pack(side="left", padx=4)
        tv = ttk.Treeview(d, columns=("sym", "nom", "place", "type"), show="headings", height=14)
        for c_, t_, w_ in (("sym", "Code", 110), ("nom", "Nom", 330), ("place", "Place", 140), ("type", "Type", 120)):
            tv.heading(c_, text=t_)
            tv.column(c_, width=w_, anchor="w")
        tv.pack(fill="both", expand=True, padx=10, pady=6)
        resq, res = queue.Queue(), {}

        def chercher(_e=None):
            txt = q.get().strip()
            if len(txt) < 2:
                etat.config(text="Tape au moins 2 caractères.", foreground="#b3261e")
                return
            etat.config(text="Recherche de « %s »…" % txt, foreground="#5d6b66")
            threading.Thread(target=lambda: resq.put(self._essai(recherche_yahoo, txt)), daemon=True).start()
            attendre()

        def attendre():
            if resq.empty():
                if d.winfo_exists():
                    d.after(200, attendre)
                return
            ok, val = resq.get()
            tv.delete(*tv.get_children())
            res.clear()
            if not ok:
                etat.config(text="Recherche impossible (%s)." % val, foreground="#b3261e")
                return
            for i, x in enumerate(val):
                iid = "r%d" % i
                res[iid] = x
                deja = any(e.ind["yahoo"] == x["symbole"] for e in self.espaces.values())
                tv.insert("", "end", iid=iid, values=(x["symbole"], x["nom"] + ("   (déjà suivi)" if deja else ""), x["place"], x["type"]))
            etat.config(text="%d résultat(s). Double-clic ou « Ajouter » pour suivre. Cours Yahoo, souvent différé de 15 min." % len(val),
                        foreground="#5d6b66")

        def ajouter(_e=None):
            sel = tv.selection()
            if not sel:
                etat.config(text="Choisis une ligne.", foreground="#b3261e")
                return
            x = res[sel[0]]
            if any(e.ind["yahoo"] == x["symbole"] for e in self.espaces.values()):
                etat.config(text="%s est déjà dans l'arbre." % x["nom"], foreground="#b3261e")
                return
            etat.config(text="Lecture du cours de %s…" % x["nom"], foreground="#5d6b66")
            threading.Thread(target=lambda: resq.put(("prix", self._essai(prix_yahoo, x["symbole"]), x)), daemon=True).start()
            attendre_prix()

        def attendre_prix():
            if resq.empty():
                if d.winfo_exists():
                    d.after(200, attendre_prix)
                return
            _, (ok, prix), x = resq.get()
            if not ok or not prix:
                etat.config(text="Pas de cours pour %s (%s)." % (x["symbole"], prix if not ok else "vide"), foreground="#b3261e")
                return
            sym = x["symbole"]
            ind = {"code": sym, "nom": x["nom"][:22], "aid": None, "yahoo": sym, "perso": True, "couleur": "#5d6b66",
                   "bougies": "bougies_%s.json" % re.sub(r"[^A-Za-z0-9]", "_", sym), "ech": max(prix / 7750.0, 0.0001)}
            e = self._creer_espace(ind, {"config": {k: v.get() for k, v in self.cfg.items()}})
            self._recap_entree(ind["nom"])
            self._g_choisir(e.ind["nom"])
            self.nb.select(self.onglet_graph)
            e._demarrage_auto()
            self._recap_lancer(force=True)
            d.destroy()

        ent.bind("<Return>", chercher)
        bouton(h, "Chercher", chercher, "bleu").pack(side="left", padx=4)
        bouton(h, "Ajouter", ajouter, "vert").pack(side="left", padx=4)
        tv.bind("<Double-1>", ajouter)


    def sj_ajouter(self, x, espace=None, lier=False):
        liste = sous_jacents_perso()
        if x["nom"] not in SOUS_JACENTS and all(y["id"] != x["id"] for y in liste):
            liste.append({"id": x["id"], "nom": x["nom"], "ric": x["ric"], "lies": []})
        for y in liste:
            if lier and espace is not None and y["id"] == x["id"] and espace.ind["code"] not in y["lies"]:
                y["lies"].append(espace.ind["code"])
        if x["nom"] not in SOUS_JACENTS:
            sous_jacents_perso_sauver(liste)
        nom = next((n for n, v in SOUS_JACENTS.items() if v[0] == x["id"]), None) or \
            next((y["nom"] for y in sous_jacents_perso() if y["id"] == x["id"]), x["nom"])
        for e in self.espaces.values():
            if hasattr(e, "r_combo"):
                e._r_combo_valeurs()
        if espace is not None:
            espace.r_sj_choisir(nom)
        return nom

    def sj_retirer(self, nom):
        sous_jacents_perso_sauver([y for y in sous_jacents_perso() if y["nom"] != nom])
        for e in self.espaces.values():
            if hasattr(e, "r_combo"):
                e._r_combo_valeurs()
                if e.r_sj.get() == nom:
                    e.r_sj_choisir(e.r_sj_propre if e.r_sj_propre in sous_jacents_tous() else "")

    def sj_ajouter_dialogue(self, espace):
        d = tk.Toplevel(self)
        d.title("Ajouter un sous-jacent (turbos SG)")
        d.geometry("620x480")
        d.transient(self)
        h = ttk.Frame(d, padding=10)
        h.pack(fill="x")
        ttk.Label(h, text="Filtrer :").pack(side="left")
        q = tk.StringVar()
        ent = ttk.Entry(h, textvariable=q, width=34)
        ent.pack(side="left", padx=6)
        ent.focus_set()
        etat = ttk.Label(d, text="Lecture de la liste SG…", foreground="#5d6b66", padding=(10, 0))
        etat.pack(anchor="w")
        tv = ttk.Treeview(d, columns=("nom", "code", "suivi"), show="headings", height=16)
        for c_, t_, w_ in (("nom", "Sous-jacent", 360), ("code", "Code", 110), ("suivi", "", 90)):
            tv.heading(c_, text=t_)
            tv.column(c_, width=w_, anchor="w")
        tv.pack(fill="both", expand=True, padx=10, pady=6)
        resq, data = queue.Queue(), {"liste": []}

        def remplir(*_):
            txt = q.get().strip().lower()
            perso = {y["id"] for y in sous_jacents_perso()} | {v[0] for v in SOUS_JACENTS.values()}
            tv.delete(*tv.get_children())
            n = 0
            for x in data["liste"]:
                if txt and txt not in x["nom"].lower() and txt not in x["ric"].lower():
                    continue
                tv.insert("", "end", iid=str(x["id"]), values=(x["nom"], x["ric"], "✓ dans ta liste" if x["id"] in perso else ""))
                n += 1
            if data["liste"]:
                etat.config(text="%d sous-jacent(s) à turbos BEST chez SG%s. Double-clic ou « Ajouter » pour l'ajouter à ta liste." % (
                    n, " pour « %s »" % txt if txt else ""), foreground="#5d6b66")

        def attendre():
            if resq.empty():
                if d.winfo_exists():
                    d.after(200, attendre)
                return
            ok, val = resq.get()
            if not ok:
                etat.config(text="Liste SG injoignable (%s)." % val, foreground="#b3261e")
                return
            data["liste"] = val
            remplir()

        def choisi():
            sel = tv.selection()
            if not sel:
                etat.config(text="Choisis une ligne.", foreground="#b3261e")
                return None
            return next((x for x in data["liste"] if str(x["id"]) == sel[0]), None)

        def ajouter(_e=None):
            x = choisi()
            if x is None:
                return
            try:
                self.sj_ajouter(x, espace=espace)
            except OSError as ex:
                journal_erreur("ajout d'un sous-jacent", ex)
                etat.config(text="Enregistrement impossible (%s)." % type(ex).__name__, foreground="#b3261e")
                return
            d.destroy()

        def retirer():
            x = choisi()
            if x is None:
                return
            if x["nom"] in SOUS_JACENTS or all(y["id"] != x["id"] for y in sous_jacents_perso()):
                etat.config(text="« %s » n'est pas un sous-jacent ajouté à la main." % x["nom"], foreground="#b3261e")
                return
            nom = next(y["nom"] for y in sous_jacents_perso() if y["id"] == x["id"])
            self.sj_retirer(nom)
            remplir()

        q.trace_add("write", remplir)
        ent.bind("<Return>", ajouter)
        tv.bind("<Double-1>", ajouter)
        bouton(h, "Ajouter", ajouter, "vert").pack(side="left", padx=4)
        bouton(h, "Retirer", retirer, "orange").pack(side="left", padx=4)
        threading.Thread(target=lambda: resq.put(self._essai(sg_sous_jacents_best)), daemon=True).start()
        attendre()
        return d

    AJOUT_ACTIF = True

    @staticmethod
    def _essai(f, *a):
        try:
            return True, f(*a)
        except Exception as e:
            return False, str(e)[:80]


    def _croix_cible(self, e):
        try:
            if not self.nb.identify(e.x, e.y):
                return None
            idx = self.nb.index("@%d,%d" % (e.x, e.y))
        except tk.TclError:
            return None
        page = self.nb.nametowidget(self.nb.tabs()[idx])
        esp = next((x for x in self.espaces.values() if x is page), None)
        if esp is None:
            return None
        droite = e.x
        while droite < self.nb.winfo_width():
            try:
                if not self.nb.identify(droite + 2, e.y) or self.nb.index("@%d,%d" % (droite + 2, e.y)) != idx:
                    break
            except tk.TclError:
                break
            droite += 2
        return esp if droite - e.x <= 20 else None

    def _croix_appui(self, e):
        self._croix_esp = self._croix_cible(e)
        if self._croix_esp is not None:
            return "break"

    def _croix_relache(self, e):
        esp, self._croix_esp = getattr(self, "_croix_esp", None), None
        if esp is not None and self._croix_cible(e) is esp:
            self.retirer_actif(esp)

    def _croix_survol(self, e):
        self.nb.config(cursor="hand2" if self._croix_cible(e) is not None else "")

    def _reafficher(self, code, dlg=None):
        ind = next((i for i in INDICES if i["code"] == code), None)
        if ind is None or code in self.espaces:
            return
        self.masques = [m for m in self.masques if m != code]
        e = self._creer_espace(ind, dict(self._regl_indices.get(code, {}), config={k: v.get() for k, v in self.cfg.items()}))
        self._recap_entree(ind["nom"])
        self._g_choisir(e.ind["nom"])
        self.nb.select(self.onglet_graph)
        e._demarrage_auto()
        if dlg is not None:
            dlg.destroy()

    def retirer_actif(self, e):
        base = not e.ind.get("perso")
        if not messagebox.askyesno("Retirer", "Retirer %s de l'arbre ?\n%s" % (e.ind["nom"], (
                "Indice de base : il sera masqué et pourra être réaffiché depuis « + Ajouter »." if base else
                "Ses bougies restent dans le dossier ; tu pourras le rechercher à nouveau avec « + Ajouter »."))):
            return
        try:
            self._regl_indices[e.ind["code"]] = e._reglages_espace()
        except Exception:
            pass
        if base and e.ind["code"] not in self.masques:
            self.masques.append(e.ind["code"])
        e.w_actif = False
        self.espaces.pop(e.ind["code"], None)
        self.r_data.pop(e.ind["nom"], None)
        masques_ = self._recap_masques() - {e.ind["nom"]}
        self.cfg["recap_masques"].set("|".join(sorted(masques_)))
        self._outil_retirer(e)
        for page in (getattr(e, "onglet_tdb", None),):
            if page is not None:
                page.destroy()
        e.destroy()
        reste = self._espace_nom(self.cfg["g_actif"].get()) or next(iter(self.espaces.values()), None)
        if reste is not None:
            self._g_choisir(reste.ind["nom"])
        self._recap_afficher()

    def _style_ruban(self):
        s = ttk.Style(self)
        page = s.lookup("TFrame", "background") or "#f0f0f0"
        try:
            s.element_create("Ruban.tab", "from", "default")
            s.element_create("Ruban.client", "from", "default")
        except tk.TclError:
            pass
        s.layout("Ruban.TNotebook", [("Ruban.client", {"sticky": "nswe"})])
        s.layout("Ruban.TNotebook.Tab", [("Ruban.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [("Notebook.label", {"side": "top", "sticky": ""})]})]})])
        s.configure("Ruban.TNotebook", background=RUBAN_FOND, borderwidth=0, tabmargins=(6, 5, 6, 0))
        s.configure("Ruban.TNotebook.Tab", background=RUBAN_FOND, foreground="#4a4652", borderwidth=0, padding=(12, 6))
        s.map("Ruban.TNotebook.Tab", background=[("selected", page), ("active", "#d6d0df")], foreground=[("selected", "#5b3f8c")])
        return "Ruban.TNotebook"


    def _ruban_ajuster(self):
        largeur = self.nb.winfo_width()
        if largeur < 50:
            return
        police = tkfont.nametofont("TkDefaultFont")
        onglets = self.nb.tabs()
        contenu = sum(police.measure(self.nb.tab(o, "text")) + RUBAN_ICONE_PX for o in onglets)
        place_lien = self.ruban_lien.winfo_reqwidth()
        place_lune = sum(w.winfo_reqwidth() + 10 for w in self.ruban_coin.winfo_children() if w is not self.ruban_lien)
        for marge, avec_lien in RUBAN_PALIERS:
            reserve = place_lune + (place_lien if avec_lien else 0) + RUBAN_BORD_PX
            if contenu + 2 * marge * len(onglets) + reserve <= largeur:
                break
        etat = (marge, avec_lien, reserve)
        if etat == self._ruban_etat:
            return
        self._ruban_etat = etat
        s = ttk.Style(self)
        s.configure("Ruban.TNotebook", tabmargins=(6, 5, reserve, 0))
        s.configure("Ruban.TNotebook.Tab", padding=(marge, 6))
        if avec_lien:
            self.ruban_lien.pack(side="left")
        else:
            self.ruban_lien.pack_forget()

    def _ui_forum(self, page):
        f = ttk.Frame(page)
        f.pack(anchor="nw", fill="x")
        ttk.Label(f, text="Forum", font=("Segoe UI", 20, "bold"), foreground="#3b2f55").pack(anchor="w")
        ttk.Label(f, text="Poser une question, proposer une idée, signaler un défaut, montrer ce que tu en fais.",
                  foreground="#6a6d78").pack(anchor="w", pady=(0, 14))
        bouton(f, "Ouvrir le forum", lambda: ouvrir_lien_sur(FORUM_URL), "vert").pack(anchor="w")
        lien = tk.Label(f, text=FORUM_URL.replace("https://", ""), fg="#7b5ea7", cursor="hand2", font=("Segoe UI", 10, "underline"))
        lien.pack(anchor="w", pady=(10, 14))
        lien.bind("<Button-1>", lambda e: ouvrir_lien_sur(FORUM_URL))
        ttk.Label(f, text="Le forum est hébergé par GitHub : il faut un compte GitHub gratuit pour écrire, et ce que tu publies est PUBLIC. "
                          "N'y mets jamais de mot de passe, de clé d'API, ni tes trades ou ton journal.",
                  wraplength=640, justify="left", foreground="#b3261e").pack(anchor="w")

    def _g_tracer_deco_ext(self, cv, deco, i0, i1, cx_, y, lo, hi, x_min, x_max, y_min, y_max):
        for genre, d in deco:
            try:
                if genre == "z":
                    a, b = d["i0"], d["i1"]
                    if b < i0 or a >= i1 + 200 or d["haut"] < lo or d["bas"] > hi:
                        continue
                    xa, xb = max(cx_(a - i0), x_min), min(cx_(b - i0), x_max)
                    ya, yb = max(y(d["haut"]), y_min), min(y(d["bas"]), y_max)
                    if xb <= xa or yb <= ya:
                        continue
                    coul = d.get("couleur", "#9e9e9e")
                    cv.create_rectangle(xa, ya, xb, yb, fill=coul, outline=coul, stipple="gray25")
                    if d.get("texte") and yb - ya >= 9:
                        cv.create_text(xa + 3, (ya + yb) / 2, anchor="w", text=d["texte"], fill=coul, font=("Segoe UI", 7))
                else:
                    k = d["i"]
                    if not (i0 <= k < i1) or not (lo <= d["prix"] <= hi):
                        continue
                    x_, y_ = cx_(k - i0), y(d["prix"])
                    dessus = d.get("dessus", True)
                    t_ = cv.create_text(x_, y_ - 12 if dessus else y_ + 12, text=d["texte"], fill=d.get("texte_couleur", "#ffffff"),
                                        font=("Segoe UI", 7, "bold"))
                    bx = cv.bbox(t_)
                    r_ = cv.create_rectangle(bx[0] - 3, bx[1] - 1, bx[2] + 3, bx[3] + 1, fill=d.get("couleur", "#2962ff"), outline="")
                    cv.tag_lower(r_, t_)
            except (KeyError, TypeError, ValueError):
                continue

    def _ui_don(self, page):
        f = ttk.Frame(page)
        f.pack(anchor="nw", fill="x")
        ttk.Label(f, text="Soutenir le logiciel", font=("Segoe UI", 20, "bold"), foreground="#3b2f55").pack(anchor="w")
        ttk.Label(f, text="Le logiciel est gratuit et le restera. S'il te sert, tu peux faire un don libre (1 € minimum).",
                  foreground="#6a6d78").pack(anchor="w", pady=(0, 14))
        bouton(f, "Faire un don", lambda: ouvrir_lien_sur(DON_URL), "vert").pack(anchor="w")
        lien = tk.Label(f, text=DON_URL.replace("https://", ""), fg="#7b5ea7", cursor="hand2", font=("Segoe UI", 10, "underline"))
        lien.pack(anchor="w", pady=(10, 14))
        lien.bind("<Button-1>", lambda e: ouvrir_lien_sur(DON_URL))
        ttk.Label(f, text="Le paiement se fait sur une page web sécurisée, hors du logiciel. Le don ne débloque aucune fonction "
                          "et n'est pas un conseil ni une garantie de gain.",
                  wraplength=640, justify="left", foreground="#6a6d78").pack(anchor="w")

    def _ui_info(self, page):
        try:
            version = open(os.path.abspath(__file__), encoding="utf-8").read(400).split("—")[1].split(":")[0].strip()
        except Exception:
            version = ""
        f = ttk.Frame(page)
        f.pack(anchor="nw", fill="x")
        ttk.Label(f, text=NOM_LOGICIEL, font=("Segoe UI", 20, "bold"), foreground="#3b2f55").pack(anchor="w")
        ttk.Label(f, text="Logiciel de trading intraday — %s" % version, foreground="#6a6d78").pack(anchor="w", pady=(0, 14))
        ttk.Label(f, text="Concepteur", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text="Logiciel libre d'accès, gratuit, non destiné à la vente.",
                  wraplength=640, justify="left").pack(anchor="w", pady=(2, 10))
        ttk.Label(f, text="Contact", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        lien = tk.Label(f, text=GITHUB_CONCEPTEUR.replace("https://", ""), fg="#7b5ea7", cursor="hand2", font=("Segoe UI", 10, "underline"))
        lien.pack(anchor="w", pady=(2, 2))
        lien.bind("<Button-1>", lambda e: ouvrir_lien_sur(GITHUB_CONCEPTEUR))
        ttk.Label(f, text="Pour une question ou un bug : ouvrir une « issue » ou un message depuis le profil GitHub.",
                  foreground="#6a6d78").pack(anchor="w", pady=(0, 14))
        ttk.Label(f, text="Logiciel gratuit à 100 % — toutes les fonctions — réservé aux particuliers (usage personnel)",
                  font=("Segoe UI", 10, "bold"), foreground="#1f7a3a").pack(anchor="w", pady=(0, 6))

        cadre = ttk.Frame(f)
        cadre.pack(anchor="w", fill="x", pady=(0, 10))
        tx = tk.Text(cadre, height=18, width=110, wrap="word", font=("Segoe UI", 9), relief="flat", bg="#fbf8f1", padx=10, pady=8)
        sb = ttk.Scrollbar(cadre, orient="vertical", command=tx.yview)
        tx.configure(yscrollcommand=sb.set)
        tx.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        tx.tag_configure("titre", font=("Segoe UI", 10, "bold"), foreground="#3b2f55", spacing1=6, spacing3=2)
        for ligne in CONDITIONS_UTILISATION.splitlines():
            tx.insert("end", ligne + "\n", "titre" if ligne and not ligne.startswith("•") else ())
        tx.configure(state="disabled")
        bouton(f, "Confidentialité, données et crédits…", self._confidentialite, "gris").pack(anchor="w")

    def _confidentialite(self):
        d = tk.Toplevel(self)
        d.title(NOM_LOGICIEL + " — confidentialité et informations")
        d.transient(self)
        d.resizable(False, False)
        f = ttk.Frame(d, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=NOM_LOGICIEL, font=("Segoe UI", 16, "bold"), foreground="#3b2f55").pack(anchor="w")
        ttk.Label(f, text="Logiciel de trading intraday — %s" % (open(os.path.abspath(__file__), encoding="utf-8").read(400)
                                                                          .split("—")[1].split(":")[0].strip() if True else ""),
                  foreground="#6a6d78").pack(anchor="w")
        ttk.Label(f, text="Aide à la décision, pas un conseil financier. Le logiciel ne passe aucun ordre.", foreground="#b5483c").pack(anchor="w", pady=(2, 10))
        ttk.Label(f, text="Données personnelles (RGPD)", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text="Toutes tes données restent sur ce PC, dans le dossier du logiciel : pas de compte, pas de cloud, pas de "
                          "publicité ni de mesure d'audience, aucune donnée personnelle envoyée.\n" + SERVICES_EXTERNES,
                  wraplength=620, justify="left").pack(anchor="w", pady=(2, 8))
        l = ttk.Frame(f)
        l.pack(anchor="w", pady=4)
        ttk.Label(l, text="Conserver le journal des alertes (jours) :").pack(side="left")
        ttk.Entry(l, textvariable=self.cfg["rgpd_log_jours"], width=6).pack(side="left", padx=6)
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=(6, 12))
        bouton(b, "Voir mes données", self._rgpd_voir, "bleu").pack(side="left", padx=(0, 6))
        bouton(b, "Exporter mes données (.zip)", self._rgpd_exporter, "gris").pack(side="left", padx=6)
        bouton(b, "Effacer mes données…", self._rgpd_effacer, "rouge").pack(side="left", padx=6)
        bouton(b, "Ouvrir le dossier", lambda: os.startfile(DOSSIER) if os.name == "nt" else None, "gris").pack(side="left", padx=6)
        ttk.Label(f, text="Crédits", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text="Indicateurs recalculés en Python d'après leurs méthodes publiques : RSI, stochastique, Bollinger, Squeeze Momentum "
                          "(d'après LazyBear), ZigZag profondeur/déviation/backstep (algorithme MetaTrader, repris par ZigZag++ [LD]). "
                          "Données : SG, BNP Paribas, Yahoo Finance, Twelve Data, Finnhub, abcbourse.fr, flux RSS, Forex Factory — usage personnel uniquement ; cours indicatifs, souvent différés.\n"
                          "Détail : fichiers CONFIDENTIALITE.md et CHANGELOG.md du dossier.",
                  wraplength=620, justify="left", foreground="#5d6b66").pack(anchor="w", pady=(2, 10))
        bouton(f, "Fermer", d.destroy, "gris").pack(anchor="e")


    OUTIL_AIDE = {"veille": "Veille de l'actif choisi (● = veille en marche).", "liq": "Zones de liquidité de l'actif choisi.",
                  "news_actif": "Agenda et titres qui concernent l'actif choisi.",
                  "calc": "Calculateur du turbo de l'indice choisi.", "sg": "Recherche des turbos SG / BNP, à partir de l'indice choisi.",
                  "cfg": "Réglages communs à tout le logiciel, et réglages de veille de l'indice choisi."}

    def _outil_ui(self, cle, titre, ic, coul):
        o = ttk.Frame(self.nb)
        self.nb.add(o, text="  %s  " % titre)
        img = icone_onglet(ic, coul)
        self._img_onglets.append(img)
        self.nb.tab(o, image=img, compound="left")
        tk.Frame(o, bg=coul, height=2).pack(fill="x")
        barre = ttk.Frame(o, padding=(10, 6, 10, 0))
        barre.pack(fill="x")
        ttk.Label(barre, text="Indice :", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
        boutons = ttk.Frame(barre)
        boutons.pack(side="left")
        ttk.Label(barre, text=self.OUTIL_AIDE.get(cle, ""), foreground="#5d6b66").pack(side="left", padx=14)
        pile = ttk.Frame(o)
        pile.pack(fill="both", expand=True)
        self.outils[cle] = {"onglet": o, "pile": pile, "boutons": boutons, "coul": coul, "actif": None, "titre": titre}

    OUTIL_PAGES = {"calc": "page_calc", "sg": "onglet_sg", "cfg": "onglet_cfg", "veille": "onglet_veille", "liq": "onglet_liq",
                   "news_actif": "onglet_news_actif"}

    def _outil_page(self, cle, e):
        return getattr(e, self.OUTIL_PAGES.get(cle, ""), None)

    def _actif_sync(self, e):
        if e is None:
            return
        pile = getattr(self, "g_bandeau_pile", None)
        if pile is not None:
            for f in pile.winfo_children():
                f.pack_forget()
            if getattr(e, "onglet_tdb", None) is not None:
                e.onglet_tdb.pack(fill="x")
        for cle in self.outils:
            self._outil_montrer(cle, e, ouvrir=False)

    def _actif_choisir(self, e, ouvrir=None):
        if self.cfg["g_actif"].get() != e.ind["nom"] and hasattr(self, "g_cv"):
            self._g_choisir(e.ind["nom"])
        else:
            self._actif_sync(e)
        if ouvrir in self.outils:
            self.nb.select(self.outils[ouvrir]["onglet"])
        elif ouvrir == "graph":
            self.nb.select(self.onglet_graph)

    def _outil_visible(self, cle, e):
        o = self.outils.get(cle)
        return bool(o) and str(self.nb.select()) == str(o["onglet"]) and o["actif"] == e.ind["code"]

    def _outil_compteur(self, cle, e, n):
        o = self.outils.get(cle)
        if o and o["actif"] == e.ind["code"]:
            titre = o.get("titre", "")
            self.nb.tab(o["onglet"], text="  %s (%d)  " % (titre, n) if n else "  %s  " % titre)

    def _outil_boutons(self, cle):
        o = self.outils[cle]



        etat = [(code, e.ind["nom"], bool(e.w_actif), o["actif"] == code) for code, e in self.espaces.items()]
        if o.get("boutons_etat") == etat and len(o["boutons"].winfo_children()) == len(etat):
            return
        o["boutons_etat"] = etat
        for w in o["boutons"].winfo_children():
            w.destroy()
        for code, e in self.espaces.items():
            choisi = o["actif"] == code
            tk.Button(o["boutons"], text=e.ind["nom"] + ("  ●" if e.w_actif else ""), relief="sunken" if choisi else "raised", bd=1, padx=10,
                      bg=o["coul"] if choisi else "#f3f5f8", fg="#ffffff" if choisi else "#131722",
                      activebackground=o["coul"], font=("Segoe UI", 9, "bold" if choisi else "normal"),
                      command=lambda e_=e: self._actif_choisir(e_)).pack(side="left", padx=2)

    def _outil_montrer(self, cle, e, ouvrir=True):
        o = self.outils[cle]
        for f in o["pile"].winfo_children():
            f.pack_forget()
        page = self._outil_page(cle, e)
        if page is not None:
            page.pack(fill="both", expand=True)
        o["actif"] = e.ind["code"]
        self._outil_boutons(cle)
        if ouvrir:
            self.nb.select(o["onglet"])

    def _outil_inscrire(self, e):
        for cle, o in self.outils.items():
            if o["actif"] is None or o["actif"] not in self.espaces:
                self._outil_montrer(cle, e, ouvrir=False)
            else:
                self._outil_boutons(cle)

    def _outil_retirer(self, e):
        for cle, o in self.outils.items():
            page = self._outil_page(cle, e)
            if page is not None:
                page.destroy()
            if o["actif"] == e.ind["code"]:
                o["actif"] = None
                reste = next(iter(self.espaces.values()), None)
                if reste is not None:
                    self._outil_montrer(cle, reste, ouvrir=False)
                    continue
            self._outil_boutons(cle)

    def _pastille(self, page, coul):
        noms = {id(getattr(self, "onglet_recap", None)): "recap", id(getattr(self, "onglet_graph", None)): "graph",
                id(getattr(self, "onglet_journal", None)): "journal",
                id(getattr(self, "onglet_news", None)): "news", id(getattr(self, "onglet_info", None)): "info",
                id(getattr(self, "onglet_forum", None)): "info", id(getattr(self, "onglet_don", None)): "info"}
        img = icone_onglet(noms.get(id(page), "bougies"), coul)
        self._img_onglets.append(img)
        self.nb.tab(page, image=img, compound="left")

    def _onglets_etat(self):
        for cle in self.outils:
            self._outil_boutons(cle)
        Poste._icone(self, veille=any(e.w_actif for e in self.espaces.values()))

    def _icone(self, veille=False):
        Poste._icone(self, veille)

    def _w_log(self, txt, tag="info", alerte=False, pays=None):
        tous = list(self.espaces.values())
        if pays:
            tous = [e for e in tous if pays in pays_actif(e.ind)]
        cibles = [e for e in tous if e.w_actif] or tous[:1]
        for i, e in enumerate(cibles):
            e._w_log(txt, tag, alerte and i == 0)

    TITRE_NOMS = {"CAC 40": "CAC 40", "DAX 40": "DAX", "Dow Jones": "Dow", "Nasdaq-100": "Nasdaq"}
    TITRE_MAJ_MS = 5000

    def _titre_maj(self):
        try:
            maintenant, morceaux = dt.datetime.now(), []
            for l_ in self._recap_lignes():
                court = self.TITRE_NOMS.get(l_["nom"])
                if not court or l_.get("vide") or l_.get("var") is None:
                    continue
                prix, cloture = l_["prix"], l_["prix"] - l_["var"]
                e = self._espace_nom(l_["nom"])
                t = e.__dict__.get("w_dernier_t") if e is not None else None
                if t and e.__dict__.get("w_dernier") and (maintenant - t).total_seconds() <= COURS_AGE_MAX:
                    prix = e.__dict__["w_dernier"]
                if cloture:
                    morceaux.append("%s %s %%" % (court, ("%+.2f" % ((prix / cloture - 1) * 100)).replace(".", ",").replace("-", "−")))
            self.title(NOM_LOGICIEL + " — " + ("   ".join(morceaux) if morceaux else "CAC 40 · DAX · Dow · Nasdaq"))
        except Exception as ex:
            journal_erreur("barre de titre", ex)
        self.after(self.TITRE_MAJ_MS, self._titre_maj)

    def _espace_nom(self, nom):
        return next((e for e in self.espaces.values() if e.ind["nom"] == nom), None)

    def sauver_reglages(self):
        regl = {"config": {k: v.get() for k, v in self.cfg.items()}, "indices": {},
                "perso": [e.ind for e in self.espaces.values() if e.ind.get("perso")], "masques": self.masques}
        for code in self.masques:
            if code in self._regl_indices:
                regl["indices"][code] = self._regl_indices[code]
        for code, e in self.espaces.items():
            try:
                regl["indices"][code] = e._reglages_espace()
                self._regl_indices[code] = regl["indices"][code]
            except Exception as ex:
                journal_erreur("réglages %s" % e.ind["nom"], ex)
                if code in self._regl_indices:
                    regl["indices"][code] = self._regl_indices[code]
        return ecrire_json_sur(REGLAGES, regl, "réglages", copie=True, ensure_ascii=False, indent=2)

    def _reglages_auto(self):
        try:
            self.sauver_reglages()
        except Exception as ex:
            journal_erreur("enregistrement automatique des réglages", ex)
        finally:
            self.after(REGLAGES_AUTO_MS, self._reglages_auto)

    def fermer(self):
        for e in self.espaces.values():
            e.w_actif = False
        self.sauver_reglages()
        self._recap_sauver()
        self.destroy()

    def report_callback_exception(self, exc, val, tb):
        journal_erreur("interface", val)


_ICONES_FENETRE = []


def icone_fenetre(hwnd, ico):
    if os.name != "nt" or not os.path.exists(ico):
        return False
    try:
        import ctypes
        import ctypes.wintypes as w
        u = ctypes.windll.user32
        u.LoadImageW.restype = w.HANDLE
        u.LoadImageW.argtypes = [w.HANDLE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
        u.SendMessageW.restype = ctypes.c_void_p
        u.SendMessageW.argtypes = [w.HWND, w.UINT, ctypes.c_void_p, ctypes.c_void_p]
        u.DestroyIcon.argtypes = [w.HANDLE]
        anciennes, nouvelles = list(_ICONES_FENETRE), []
        for grande, (mx, my) in ((1, (11, 12)), (0, (49, 50))):
            h = u.LoadImageW(None, ico, 1, u.GetSystemMetrics(mx), u.GetSystemMetrics(my), 0x10)
            if not h:
                continue
            u.SendMessageW(hwnd, 0x80, grande, h)
            nouvelles.append(h)
        if not nouvelles:
            return False
        _ICONES_FENETRE[:] = nouvelles
        for h in anciennes:
            u.DestroyIcon(h)
        return True
    except Exception as ex:
        journal_erreur("icône de la fenêtre", ex)
        return False


_VERROU_INSTANCE = None


def nom_instance(dossier=None):
    import hashlib
    d = os.path.normcase(os.path.abspath(dossier or DOSSIER))
    return "Heliotrope_" + hashlib.sha1(d.encode("utf-8")).hexdigest()[:16]


def deja_ouvert():
    global _VERROU_INSTANCE
    if os.name != "nt":
        return False
    try:
        import ctypes
        import ctypes.wintypes as w
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = w.HANDLE
        k.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
        nom = nom_instance()
        _VERROU_INSTANCE = k.CreateMutexW(None, False, nom)
        if ctypes.get_last_error() != 183:
            return False
        u = ctypes.windll.user32
        u.GetPropW.restype = w.HANDLE
        u.GetPropW.argtypes = [w.HWND, w.LPCWSTR]
        trouvees = []

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def voir(hwnd, _):
            if u.GetPropW(hwnd, nom):
                trouvees.append(hwnd)
            return True

        u.EnumWindows(voir, 0)
        for hwnd in trouvees[:1]:
            u.ShowWindow(hwnd, 9 if u.IsIconic(hwnd) else 5)
            u.SetForegroundWindow(hwnd)
        return True
    except Exception as ex:
        journal_erreur("exemplaire unique", ex)
        return False


def marquer_fenetre(app):
    if os.name != "nt":
        return
    try:
        import ctypes
        import ctypes.wintypes as w
        u = ctypes.windll.user32
        u.SetPropW.argtypes = [w.HWND, w.LPCWSTR, w.HANDLE]
        u.SetPropW(int(app.wm_frame(), 16), nom_instance(), 1)
    except Exception as ex:
        journal_erreur("exemplaire unique (étiquette)", ex)


def raccourci_bureau():
    if os.name != "nt":
        return
    bureau = os.path.join(os.path.expanduser("~"), "Desktop")
    lnk = os.path.join(bureau, NOM_LOGICIEL + ".lnk")
    ancien_lnk = os.path.join(bureau, "Héliotrope.lnk")
    if os.path.exists(ancien_lnk) and not os.path.exists(lnk):
        try:
            os.replace(ancien_lnk, lnk)
        except OSError:
            pass
    ico = os.path.join(DOSSIER_APP, "icone_trading.ico")
    if os.path.exists(lnk) or not os.path.exists(ico):
        return
    exe = sys.executable
    if exe.lower().endswith("python.exe") and os.path.exists(exe[:-10] + "pythonw.exe"):
        exe = exe[:-10] + "pythonw.exe"
    script = os.path.join(DOSSIER_APP, "calculateur_turbos.pyw")
    q = lambda x: x.replace("'", "''")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';$s.Arguments='\"%s\"';"
          "$s.WorkingDirectory='%s';$s.IconLocation='%s,0';$s.Description='Héliotrope Trading Marché ';$s.Save()"
          % (q(lnk), q(exe), q(script), q(DOSSIER_APP), q(ico)))
    try:
        import subprocess
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=30)
    except Exception:
        pass


if __name__ == "__main__":
    threading.excepthook = lambda a: journal_erreur("tâche de fond %s" % getattr(a.thread, "name", ""), a.exc_value)
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Heliotrope.Trading")
        except Exception:
            pass
    if deja_ouvert():
        sys.exit(0)
    raccourci_bureau()
    _app = App()
    _app.after(300, lambda: marquer_fenetre(_app))

    def _icone_reposer():
        Poste._icone_nom = None
        _app._onglets_etat()

    _app.after(1500, _icone_reposer)
    _app.mainloop()
