"""v119 : fourchette attendue à 5 séances (volatilité lissée, ±1σ). Aucun accès réseau."""
import datetime as dt
import importlib.machinery
import importlib.util
import math
import os
import unittest

_PYW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calculateur_turbos.pyw")
_ch = importlib.machinery.SourceFileLoader("calculateur_turbos_fourchette", _PYW)
_sp = importlib.util.spec_from_loader(_ch.name, _ch)
ct = importlib.util.module_from_spec(_sp)
_ch.exec_module(ct)


def _jours(n, ecart):
    """Cours alternant +ecart / -ecart (rendement journalier de valeur absolue connue)."""
    c, out = 100.0, []
    for i in range(n):
        c *= math.exp(ecart if i % 2 == 0 else -ecart)
        out.append({"t": dt.datetime(2026, 1, 1) + dt.timedelta(days=i), "c": c})
    return out


class TestFourchette(unittest.TestCase):
    def test_largeur_selon_la_volatilite(self):
        bas, haut, pct = ct.fourchette_attendue(_jours(200, 0.01), 100.0)
        self.assertAlmostEqual(pct, 0.01 * math.sqrt(5) * 100, places=2)   # 1 % par jour -> ~2,24 % à 5 jours
        self.assertAlmostEqual(math.log(haut / 100.0), -math.log(bas / 100.0), places=9)

    def test_plus_calme_plus_etroit(self):
        etroit = ct.fourchette_attendue(_jours(200, 0.004), 100.0)[2]
        large = ct.fourchette_attendue(_jours(200, 0.012), 100.0)[2]
        self.assertLess(etroit, large)

    def test_historique_trop_court_ou_prix_absent(self):
        self.assertIsNone(ct.fourchette_attendue(_jours(10, 0.01), 100.0))
        self.assertIsNone(ct.fourchette_attendue(_jours(200, 0.01), None))
        self.assertIsNone(ct.fourchette_attendue(None, 100.0))


if __name__ == "__main__":
    unittest.main()
