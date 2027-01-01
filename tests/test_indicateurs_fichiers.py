"""Les indicateurs-fichiers du dossier indicateurs/ : chargeables, une valeur par bougie, aucune erreur sur série courte ou plate."""
import importlib.util
import math
import os
import random
import unittest

DOSSIER_INDIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "indicateurs")
FICHIERS = ("zones_liquidite", "supertrend", "ichimoku", "stochastique", "adx_dmi", "canaux_donchian_keltner")


def _charger(nom):
    spec = importlib.util.spec_from_file_location(nom, os.path.join(DOSSIER_INDIC, nom + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _bougies(n, plat=False):
    random.seed(7)
    p, out = 100.0, []
    for i in range(n):
        o = p
        p = o if plat else o + random.gauss(0, 1) + math.sin(i / 15)
        out.append({"t": i, "o": o, "h": max(o, p) + (0 if plat else abs(random.gauss(0, .5))),
                    "l": min(o, p) - (0 if plat else abs(random.gauss(0, .5))), "c": p})
    return out


class TestIndicateursFichiers(unittest.TestCase):
    def test_une_valeur_par_bougie(self):
        for nom in FICHIERS:
            m = _charger(nom)
            for n in (600, 1, 5, 40):
                for plat in (False, True):
                    res = m.calculer(_bougies(n, plat))
                    for c in res:
                        if "valeurs" in c:
                            self.assertEqual(len(c["valeurs"]), n, "%s n=%d" % (nom, n))

    def test_zones_et_marques_bien_formees(self):
        res = _charger("zones_liquidite").calculer(_bougies(600))[0]
        self.assertTrue(res["zones"] and res["marques"])
        for z in res["zones"]:
            self.assertLess(z["bas"], z["haut"])
            self.assertLess(z["i0"], z["i1"])
        self.assertLessEqual(len(res["zones"]), 60)   # 30 par côté au plus


if __name__ == "__main__":
    unittest.main()
