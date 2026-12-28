"""v116 : cours en cascade (MarketDataProvider), limites de débit, clés, WebSocket et reconnexion. Aucun accès au réseau."""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from test_calculs import ct


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def source(nom, valeur=None, erreur=None, appels=None):
    def f(sym):
        if appels is not None:
            appels.append(nom)
        if erreur:
            raise erreur
        return ct._cotation(sym, valeur, valeur - 1, nom)
    return nom, f


class _Base(unittest.TestCase):
    def setUp(self):
        self._dossier = ct.DOSSIER
        ct.DOSSIER = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("FINNHUB_API_KEY", None)
        os.environ.pop("TWELVEDATA_API_KEY", None)

    def tearDown(self):
        self._env.stop()
        ct.DOSSIER = self._dossier


class TestCascade(_Base):
    def test_bascule_sur_la_source_suivante_et_pause_de_la_source_en_panne(self):
        h, appels = Horloge(), []
        p = ct.MarketDataProvider(sources=[source("a", erreur=OSError("panne"), appels=appels), source("b", 100.0, appels=appels)], horloge=h)
        c = p.cotation("^FCHI")
        self.assertEqual((c["prix"], c["source"]), (100.0, "b"))
        self.assertEqual(c["variation"], 1.0)
        h.t += 100   # cache expiré, la source « a » est encore en pause (5 min)
        p.cotation("^FCHI")
        self.assertEqual(appels, ["a", "b", "b"])
        h.t += 400   # pause finie : « a » est retentée
        p.cotation("^FCHI")
        self.assertEqual(appels[-2:], ["a", "b"])

    def test_source_indisponible_est_ignoree_sans_pause(self):
        h, appels = Horloge(), []
        p = ct.MarketDataProvider(sources=[source("a", erreur=ct.SourceIndisponible("pas de clé"), appels=appels),
                                           source("b", 5.0, appels=appels)], horloge=h)
        p.cotation("X")
        h.t += 100
        p.cotation("X")
        self.assertEqual(appels, ["a", "b", "a", "b"])

    def test_cache_ttl(self):
        h, appels = Horloge(), []
        p = ct.MarketDataProvider(ttl=30, sources=[source("a", 7.0, appels=appels)], horloge=h)
        p.prix("X")
        h.t += 29
        p.prix("X")
        self.assertEqual(appels, ["a"])
        h.t += 2
        p.prix("X")
        self.assertEqual(appels, ["a", "a"])

    def test_cours_perime_rendu_si_tout_echoue(self):
        h = Horloge()
        etat = {"ok": True}

        def f(sym):
            if etat["ok"]:
                return ct._cotation(sym, 9.0, 8.0, "a")
            raise OSError("panne")
        p = ct.MarketDataProvider(ttl=30, sources=[("a", f)], horloge=h)
        self.assertEqual(p.prix("X"), 9.0)
        etat["ok"] = False
        h.t += 60
        self.assertEqual(p.prix("X"), 9.0)

    def test_prix_cours_leve_oserror_sans_source(self):
        with mock.patch.object(ct, "_COURS", ct.MarketDataProvider(sources=[source("a", erreur=ct.SourceIndisponible("x"))])):
            with self.assertRaises(OSError):
                ct.prix_cours("X")

    def test_source_notee_au_journal_une_fois(self):
        p = ct.MarketDataProvider(ttl=0, sources=[source("a", 1.0)])
        p.prix("X")
        p.prix("X")
        with open(os.path.join(ct.DOSSIER, "veille_log.csv"), encoding="utf-8") as f:
            lignes = [l for l in f if ";cours;" in l]
        self.assertEqual(len(lignes), 1)

    def test_ordre_des_sources_selon_le_symbole(self):
        p = ct.MarketDataProvider()
        self.assertEqual([n for n, _ in p._liste("^FCHI")], ["twelvedata", "yfinance", "yahoo"])
        self.assertEqual([n for n, _ in p._liste("MC.PA")], ["twelvedata", "yfinance", "yahoo"])
        self.assertEqual([n for n, _ in p._liste("AAPL")], ["finnhub", "yfinance", "yahoo"])

    def test_sans_cle_les_sources_a_cle_sont_ignorees(self):
        p = ct.MarketDataProvider()
        with self.assertRaises(ct.SourceIndisponible):
            p._twelve("^FCHI")
        with self.assertRaises(ct.SourceIndisponible):
            p._finnhub_rest("AAPL")


class TestLimiteEtCles(_Base):
    def test_limite_par_minute_et_par_jour(self):
        h = Horloge()
        h.t = 1_800_000_000.0
        lim = ct.LimiteDebit(8, 10, horloge=h)
        self.assertEqual([lim.prendre() for _ in range(9)], [True] * 8 + [False])
        h.t += 61
        self.assertTrue(lim.prendre() and lim.prendre())   # 10 au total aujourd'hui
        self.assertFalse(lim.prendre())
        h.t += 86400
        self.assertTrue(lim.prendre())

    def test_cle_environnement_puis_fichier(self):
        self.assertEqual(ct.cle_cours("TWELVEDATA_API_KEY"), "")
        with open(os.path.join(ct.DOSSIER, "cles_cours.json"), "w", encoding="utf-8") as f:
            json.dump({"TWELVEDATA_API_KEY": "depuis_fichier"}, f)
        self.assertEqual(ct.cle_cours("TWELVEDATA_API_KEY"), "depuis_fichier")
        os.environ["TWELVEDATA_API_KEY"] = "depuis_env"
        self.assertEqual(ct.cle_cours("TWELVEDATA_API_KEY"), "depuis_env")


class TestWebSocket(_Base):
    def test_trames_aller_retour(self):
        for taille in (0, 5, 125, 126, 70000):
            charge = bytes(range(256)) * (taille // 256 + 1)
            charge = charge[:taille]
            t = ct.trame_client(1, charge)
            pos = [0]

            def lire(n):
                out = t[pos[0]:pos[0] + n]
                pos[0] += n
                return out
            op, c, fin = ct.lire_trame(lire)
            self.assertEqual((op, c, fin), (1, charge, True))

    def test_trame_serveur_non_masquee(self):
        t = bytes([0x81, 5]) + b"salut"
        pos = [0]

        def lire(n):
            out = t[pos[0]:pos[0] + n]
            pos[0] += n
            return out
        self.assertEqual(ct.lire_trame(lire), (1, b"salut", True))


class FauxEvenement:
    def __init__(self):
        self.pose, self.attentes = False, []

    def is_set(self):
        return self.pose

    def set(self):
        self.pose = True

    def wait(self, d=None):
        self.attentes.append(d)
        return self.pose


class TestFluxFinnhub(_Base):
    def test_reconnexion_avec_attente_croissante_et_mise_a_jour_du_cache(self):
        os.environ["FINNHUB_API_KEY"] = "cle_de_test"
        p = ct.MarketDataProvider(sources=[])
        essais = []

        class WsOk:
            def __init__(self):
                self.envoyes, self.n = [], 0

            def envoyer(self, t, op=1):
                self.envoyes.append(t)

            def recevoir(self, delai=30):
                self.n += 1
                if self.n == 1:
                    return json.dumps({"type": "trade", "data": [{"s": "AAPL", "p": 190.5, "t": 1}]})
                raise ConnectionError("coupure")

            def fermer(self):
                pass

        def connecter(cle):
            essais.append(cle)
            if len(essais) <= 2:
                raise ConnectionError("réseau coupé")
            return WsOk()
        f = ct.FluxFinnhub(p, connecter)
        ev = f._arret = FauxEvenement()
        f.symboles.add("AAPL")
        orig_wait = ev.wait

        def wait(d=None):
            orig_wait(d)
            if len(essais) >= 4:
                ev.set()
            return ev.pose
        ev.wait = wait
        f.run()
        self.assertEqual(essais[:3], ["cle_de_test"] * 3)
        self.assertEqual(ev.attentes[:4], [1, 2, 1, 1])   # attente doublée à chaque échec, remise à 1 dès qu'un message arrive
        self.assertEqual(p._cache["AAPL"]["prix"], 190.5)
        self.assertEqual(p._cache["AAPL"]["source"], "finnhub-ws")

    def test_sans_cle_aucun_flux(self):
        p = ct.MarketDataProvider(sources=[("a", lambda s: ct._cotation(s, 1.0, None, "a"))])
        p.cotation("AAPL")
        self.assertIsNone(p.flux)


if __name__ == "__main__":
    unittest.main()
