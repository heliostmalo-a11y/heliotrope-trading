"""v78 (lot 5 de l'audit) — calculs clés : calculateur de position, prix des turbos, niveau des indices, journal de
trading, indicateurs, heures de New York, fichiers protégés, journal CSV, autorisation des indicateurs.

Lancer :  python -m unittest discover -s tests -v   (depuis le dossier Calculateur_turbos)
Aucun accès réseau, aucune écriture dans le dossier du logiciel (DOSSIER redirigé vers un dossier temporaire).
"""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest

_PYW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calculateur_turbos.pyw")


def _charger():
    chargeur = importlib.machinery.SourceFileLoader("calculateur_turbos_calculs", _PYW)
    spec = importlib.util.spec_from_loader(chargeur.name, chargeur)
    mod = importlib.util.module_from_spec(spec)
    chargeur.exec_module(mod)
    return mod


ct = _charger()


class _DossierTemporaire(unittest.TestCase):
    """Toute écriture du logiciel (journal d'erreurs, fichiers protégés) va dans un dossier jetable."""

    def setUp(self):
        self._dossier = ct.DOSSIER
        ct.DOSSIER = tempfile.mkdtemp()

    def tearDown(self):
        ct.DOSSIER = self._dossier


# ---------- calculateur de position ----------
TURBO_CALL = {"sens": "CALL", "strike": 7600.0, "barriere": 7600.0, "parite": 100, "decalage": 0.10}


def _plan(**k):
    p = dict(t=TURBO_CALL, entree=8000.0, base=100, sortie=7970.0, cible=8060.0, renforts=[], ecart=0.02, frais=1.0,
             perte_max=100.0, renforts_max=2, coupure=150.0)
    p.update(k)
    return ct.calculer(**p)


class TestPrixTurbo(unittest.TestCase):
    def test_prix_call_et_put(self):
        self.assertAlmostEqual(ct.prix_turbo(8000, 7600, 100, "CALL", 0.1), 4.1)
        self.assertAlmostEqual(ct.prix_turbo(8000, 8400, 100, "PUT", 0.1), 4.1)

    def test_prix_jamais_negatif_au_dela_de_la_barriere(self):
        self.assertEqual(ct.prix_turbo(7500, 7600, 100, "CALL"), 0.0)

    def test_aller_retour_indice_turbo(self):
        for sens, k in (("CALL", 7600.0), ("PUT", 8400.0)):
            px = ct.prix_turbo(8012.5, k, 100, sens, 0.13)
            self.assertAlmostEqual(ct.cac_depuis_turbo(px, k, 100, sens, 0.13), 8012.5)


class TestCalculer(unittest.TestCase):
    def test_perte_et_gain_a_la_main(self):
        r = _plan()
        # achat 100 × (4,00 + 0,10 + 0,02) = 412 € ; sortie 100 × 3,80 = 380 € ; frais 2 ordres × 1 €
        self.assertAlmostEqual(r["cout"], 412.0)
        self.assertAlmostEqual(r["perte"], 380.0 - 412.0 - 2.0)
        self.assertAlmostEqual(r["gain"], 100 * 4.70 - 412.0 - 2.0)
        self.assertAlmostEqual(r["eur_pt"], 1.0)

    def test_plan_refuse_au_dela_de_la_perte_max(self):
        r = _plan(base=500)
        self.assertEqual(r["verdict"][0], "bad")
        self.assertIn("REFUSÉ", r["verdict"][1])

    def test_base_max_respecte_la_perte_max(self):
        r = _plan(base=500)
        self.assertGreater(r["base_max"], 0)
        self.assertLessEqual(-_plan(base=r["base_max"])["perte"], 100.0)

    def test_coupure_avant_la_sortie_n_est_jamais_un_plan_conforme(self):
        # défaut corrigé en v78 : l'alerte rouge « coupure absolue » arrivait APRÈS le verdict « Plan conforme »
        r = _plan(coupure=20.0)
        self.assertTrue(any("coupure absolue" in a[1] for a in r["alertes"]))
        self.assertEqual(r["verdict"][0], "bad")

    def test_sortie_au_dela_de_la_barriere(self):
        r = _plan(sortie=7590.0)
        self.assertTrue(any("barrière" in a[1] for a in r["alertes"] if a[0] == "bad"))

    def test_renfort_au_dela_de_la_sortie(self):
        r = _plan(renforts=[(7960.0, 50)])
        self.assertTrue(any("Renfort 1 au-delà" in a[1] for a in r["alertes"]))

    def test_put_symetrique(self):
        put = dict(TURBO_CALL, sens="PUT", strike=8400.0, barriere=8400.0)
        r = _plan(t=put, sortie=8030.0, cible=7940.0)
        self.assertAlmostEqual(r["perte"], 380.0 - 412.0 - 2.0)


# ---------- prix SG vivants ----------
def _turbo_sg(bid, offer, strike=7593.11, sens="CALL"):
    return {"Bid": bid, "Offer": offer, "Strike": strike, "Parity": "100:1", "PutOrCall": sens}


class TestPrixVivants(unittest.TestCase):
    def test_ecart_coherent_les_deux_prix_sont_lus(self):
        self.assertEqual(ct.prix_vivants(_turbo_sg(3.20, 3.22)), (3.20, 3.22, True))

    def test_achat_sous_la_vente_vente_plus_2_centimes(self):
        # puts SG du 03/11/2026 : prix d'achat en retard, SOUS le prix de vente
        v, a, fiable = ct.prix_vivants(_turbo_sg(4.10, 4.05, 8450.0, "PUT"), 8038.5)
        self.assertEqual((v, round(a, 2), fiable), (4.10, 4.12, False))

    def test_vente_figee_le_cours_officiel_designe_l_achat(self):
        # 30/10/2026 : vente figée à 3,16 €, achat 3,99 €, CAC officiel 7 974 → valeur intrinsèque 3,81 €
        v, a, fiable = ct.prix_vivants(_turbo_sg(3.16, 3.99), 7974.0)
        self.assertEqual(a, 3.99)
        self.assertAlmostEqual(v, 3.97)
        self.assertFalse(fiable)

    def test_achat_en_retard_le_cours_officiel_garde_la_vente(self):
        v, a, _ = ct.prix_vivants(_turbo_sg(3.82, 4.60), 7974.0)
        self.assertEqual(v, 3.82)
        self.assertAlmostEqual(a, 3.84)

    def test_sans_cours_officiel_comportement_d_avant(self):
        self.assertEqual(ct.offre_estimee(_turbo_sg(3.16, 3.99))[0], 3.18)


class TestNiveauImplicite(unittest.TestCase):
    def test_moyenne_des_medianes_calls_et_puts(self):
        prods = [_turbo_sg(3.80, 3.82, 7600.0), _turbo_sg(1.80, 1.82, 7800.0),
                 _turbo_sg(3.80, 3.82, 8364.0, "PUT"), _turbo_sg(1.80, 1.82, 8164.0, "PUT")]
        self.assertAlmostEqual(ct.niveau_implicite(prods), 7982.0)   # calls 7 982, puts 7 982

    def test_dow_converti_en_dollars(self):
        taux = ct.taux_eurusd
        ct.taux_eurusd = lambda: 1.10
        try:
            p = dict(_turbo_sg(10.0, 10.0, 50000.0), AssetId=399, Offer=10.0)
            self.assertAlmostEqual(ct.niveau_implicite([p]), 50000.0 + 10.0 * 100 * 1.10)
        finally:
            ct.taux_eurusd = taux

    def test_parite(self):
        self.assertEqual(ct.sg_parite("100:1"), 100)
        self.assertEqual(ct.sg_parite("illisible"), 100)

    def test_libelle_du_courtier(self):
        f = ct.parser_libelle("SG CAC 40 TURBO ILLIMITÉS BEST CALL BAR 7689.33 STR 7689.33 P 100")
        self.assertEqual((f["indice"], f["sens"], f["barriere"], f["strike"], f["parite"]), ("CAC40", "CALL", 7689.33, 7689.33, 100))


# ---------- journal de trading ----------
def _tx(t, q, net, isin="FR0000000001", produit="SG CAC 40 TURBO CALL", cours=1.0):
    return {"t": t, "isin": isin, "produit": produit, "q": q, "net": net, "frais": 1.0, "cours": cours}


class TestJournal(unittest.TestCase):
    def test_trade_simple_avec_renfort(self):
        tx = [_tx("2026-11-04T10:05:00", 100, -400.0, cours=4.0), _tx("2026-11-04T10:20:00", 50, -190.0, cours=3.8),
              _tx("2026-11-04T11:00:00", -150, 615.0, cours=4.1)]
        trades, ouvertes, _ = ct.trades_depuis(tx)
        self.assertEqual(len(trades), 1)
        self.assertEqual(ouvertes, [])
        t = trades[0]
        self.assertEqual((t["pnl"], t["nb_achats"], t["qmax"], t["sens"], t["indice"]), (25.0, 2, 150, "CALL", "CAC 40"))
        self.assertTrue(t["renfort_baisse"])
        self.assertFalse(t["overnight"])

    def test_position_ouverte(self):
        trades, ouvertes, _ = ct.trades_depuis([_tx("2026-11-04T10:05:00", 100, -400.0)])
        self.assertEqual((len(trades), len(ouvertes)), (0, 1))

    @unittest.expectedFailure
    def test_ligne_d_un_titre_dans_une_position_ouverte(self):
        # défaut connu (lot 3) : une vente partielle d'UN titre est mise à part comme « achat test » ; la position
        # ne revient jamais à zéro et le trade disparaît
        tx = [_tx("2026-11-04T10:05:00", 100, -400.0), _tx("2026-11-04T10:30:00", -1, 4.1), _tx("2026-11-04T11:00:00", -99, 405.0)]
        self.assertEqual(len(ct.trades_depuis(tx)[0]), 1)

    def _trade(self, ouv, pnl, minutes=20):
        o = dt.datetime.fromisoformat(ouv)
        return {"ouv": o, "fer": o + dt.timedelta(minutes=minutes), "pnl": pnl, "renfort_baisse": False, "renfort_soir": False}



    def test_statistiques(self):
        st = ct.stats_trades([{"pnl": 30.0, "frais": 2.0}, {"pnl": -10.0, "frais": 2.0}, {"pnl": -20.0, "frais": 2.0}])
        self.assertEqual(st["n"], 3)
        self.assertAlmostEqual(st["taux"], 100 / 3)
        self.assertAlmostEqual(st["pf"], 1.0)
        self.assertAlmostEqual(st["dd"], -30.0)


# ---------- indicateurs ----------
class TestIndicateurs(unittest.TestCase):
    def test_moyenne_mobile(self):
        self.assertEqual(ct._sma([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])

    def test_rsi_extremes(self):
        self.assertEqual(ct.rsi(list(range(1, 31)))[-1], 100.0)
        self.assertAlmostEqual(ct.rsi(list(range(30, 0, -1)))[-1], 0.0)
        self.assertAlmostEqual(ct.rsi([10, 11] * 15)[-1], 50.0, delta=4)

    def test_bollinger_serie_plate(self):
        bb, mid, hb = ct.bollinger([5.0] * 25)
        self.assertEqual((bb[-1], mid[-1], hb[-1]), (5.0, 5.0, 5.0))
        self.assertIsNone(mid[18])

    def test_pivots_classiques(self):
        p = ct.pivots_classiques(110.0, 90.0, 100.0)
        self.assertEqual((p["P"], p["R1"], p["S1"], p["R2"], p["S2"]), (100.0, 110.0, 90.0, 120.0, 80.0))

    def test_regroupement_5_vers_15_min(self):
        t0 = dt.datetime(2026, 11, 4, 10, 0)
        b = [{"t": t0 + dt.timedelta(minutes=5 * i), "o": 10 + i, "h": 20 + i, "l": 5 - i, "c": 11 + i} for i in range(4)]
        out = ct.agreger(b, 15)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], {"t": t0, "o": 10, "h": 22, "l": 3, "c": 13})


# ---------- heures de New York ----------
class TestHeuresUS(unittest.TestCase):
    def test_semaines_de_decalage(self):
        self.assertEqual(ct.heure_paris_de_ny(dt.date(2026, 10, 30), ct.NY_OUVERTURE), dt.time(14, 30))
        self.assertEqual(ct.heure_paris_de_ny(dt.date(2026, 11, 2), ct.NY_OUVERTURE), dt.time(15, 30))
        self.assertEqual(ct.heure_paris_de_ny(dt.date(2027, 3, 16), ct.NY_STATS), dt.time(13, 30))   # USA à l'heure d'été, pas l'UE
        self.assertEqual(ct.heure_paris_de_ny(dt.date(2027, 7, 1), ct.NY_CLOTURE), dt.time(22, 0))



# ---------- fichiers, journal CSV, indicateurs autorisés ----------
class TestFichiersProteges(_DossierTemporaire):
    def test_fichier_abime_mis_de_cote_et_copie_reprise(self):
        ch = os.path.join(ct.DOSSIER, "reglages.json")
        ct.ecrire_json_sur(ch, {"a": 1}, "essai")
        ct.ecrire_json_sur(ch, {"a": 2}, "essai", copie=True)
        open(ch, "w", encoding="utf-8").write('{"a": ')
        donnees, msg = ct.lire_json_protege(ch, {}, "Réglages")
        self.assertEqual(donnees, {"a": 1})
        self.assertTrue(msg)
        self.assertTrue([f for f in os.listdir(ct.DOSSIER) if ".illisible-" in f])

    def test_fichier_absent_valeur_par_defaut_sans_message(self):
        self.assertEqual(ct.lire_json_protege(os.path.join(ct.DOSSIER, "absent.json"), [], "x"), ([], None))

    def test_ligne_du_journal_csv(self):
        l = ct.ligne_log("alerte", "=CMD();x\ny")
        self.assertEqual(l.count("\n"), 1)
        self.assertEqual(len(l.split(";")), 3)
        self.assertTrue(l.split(";")[2].startswith("'="))


class TestIndicateursAutorises(_DossierTemporaire):
    def setUp(self):
        super().setUp()
        self._ind, self._aut = ct.DOSSIER_INDIC, ct.INDIC_AUTORISES
        ct.DOSSIER_INDIC = os.path.join(ct.DOSSIER, "indicateurs")
        ct.INDIC_AUTORISES = os.path.join(ct.DOSSIER, "indicateurs_autorises.json")
        os.makedirs(ct.DOSSIER_INDIC)
        self.code = b'NOM = "Essai"\nPANNEAU = "dessous"\ndef calculer(bars):\n    return []\n'
        open(os.path.join(ct.DOSSIER_INDIC, "essai.py"), "wb").write(self.code)

    def tearDown(self):
        ct.DOSSIER_INDIC, ct.INDIC_AUTORISES = self._ind, self._aut
        super().tearDown()

    def test_sans_autorisations_rien_n_est_charge(self):
        out = ct.charger_indicateurs()
        self.assertNotIn("Essai", out)
        self.assertEqual(ct.INDIC_EN_ATTENTE, ["essai.py"])
        self.assertFalse(os.path.exists(ct.INDIC_AUTORISES))

    def test_empreinte_autorisee_puis_fichier_modifie(self):
        with open(ct.INDIC_AUTORISES, "w", encoding="utf-8") as f:
            json.dump({"essai.py": ct._empreinte_octets(self.code)}, f)
        self.assertIsNotNone(ct.charger_indicateurs().get("Essai"))
        open(os.path.join(ct.DOSSIER_INDIC, "essai.py"), "ab").write(b"# ajout\n")
        self.assertNotIn("Essai", ct.charger_indicateurs())


# ---------- v80 : archive des bougies et backtest ----------
class TestArchive(_DossierTemporaire):
    def _b(self, t, c):
        return {"t": t, "o": c, "h": c + 1, "l": c - 1, "c": c}

    def test_archivage_par_mois_sans_doublon_et_reparation(self):
        t1, t2 = dt.datetime(2026, 10, 30, 10, 0), dt.datetime(2026, 11, 2, 10, 0)
        self.assertEqual(ct.archiver_bougies("CAC40", "5", [self._b(t1, 8000.0), self._b(t2, 8010.0)]), 2)
        self.assertEqual(sorted(os.listdir(ct.dossier_archive("CAC40"))), ["5_2026-10.json", "5_2026-11.json"])
        self.assertEqual(ct.archiver_bougies("CAC40", "5", [self._b(t1, 7990.0)]), 0)   # même instant : remplacée
        lu = ct.lire_archive("CAC40", "5")
        self.assertEqual([(x["t"], x["c"]) for x in lu], [(t1, 7990.0), (t2, 8010.0)])
        self.assertEqual(len(ct.lire_archive("CAC40", "5", dt.date(2026, 11, 1))), 1)
        self.assertEqual(ct.lire_archive("CAC40", "15"), [])

    def test_fusion_archive_la_bougie_en_memoire_l_emporte(self):
        t = dt.datetime(2026, 11, 2, 10, 0)
        self.assertEqual(ct.fusion_archive([self._b(t, 1.0)], [self._b(t, 2.0)])[0]["c"], 2.0)




# ---------- v82 : stratégies techniques ----------


# ---------- v83 : grand classement ----------


class TestMesurer(unittest.TestCase):
    """v93 — outil Mesurer du Graphique."""

    def test_exemple(self):
        pts, pct = ct.ecart_mesure(7849, 8187)
        self.assertAlmostEqual(pts, 338)
        self.assertAlmostEqual(pct, 4.3063, places=3)

    def test_baisse(self):
        pts, pct = ct.ecart_mesure(8187, 7849)
        self.assertAlmostEqual(pts, -338)
        self.assertAlmostEqual(pct, -4.1285, places=3)

    def test_depart_nul(self):
        self.assertEqual(ct.ecart_mesure(0, 10), (10, 0.0))

    def test_duree(self):
        self.assertEqual(ct.duree_lisible(dt.timedelta(minutes=45)), "45 min")
        self.assertEqual(ct.duree_lisible(dt.timedelta(hours=3)), "3 h")
        self.assertEqual(ct.duree_lisible(dt.timedelta(hours=3, minutes=15)), "3 h 15")
        self.assertEqual(ct.duree_lisible(dt.timedelta(days=2, hours=4)), "2 j 4 h")
        self.assertEqual(ct.duree_lisible(-dt.timedelta(hours=1)), "1 h")


class TestLigneEnBarres(unittest.TestCase):
    """v94 — niveau d'une ligne de tendance compté en barres (comme l'axe du temps du Graphique)."""

    def setUp(self):
        j1 = [dt.datetime(2026, 11, 3, 17, 0) + dt.timedelta(minutes=5 * i) for i in range(6)]    # 17h00 → 17h25
        j2 = [dt.datetime(2026, 11, 4, 9, 0) + dt.timedelta(minutes=5 * i) for i in range(6)]     # 9h00 → 9h25
        self.ts = j1 + j2

    def test_indice_entre_et_apres(self):
        self.assertAlmostEqual(ct.indice_barre(self.ts, self.ts[3]), 3)
        self.assertAlmostEqual(ct.indice_barre(self.ts, self.ts[3] + dt.timedelta(minutes=2, seconds=30)), 3.5)
        self.assertAlmostEqual(ct.indice_barre(self.ts, self.ts[-1] + dt.timedelta(minutes=10)), 13)

    def test_nuit_ne_compte_pas(self):
        # la nuit entre 17h25 et 9h00 ne vaut qu'une barre : une ligne de 1 pt par barre continue sans saut
        n = ct.niveau_ligne(self.ts, self.ts[0], 100.0, self.ts[1], 101.0, self.ts[6])
        self.assertAlmostEqual(n, 106.0)
        n = ct.niveau_ligne(self.ts, self.ts[0], 100.0, self.ts[1], 101.0, self.ts[-1] + dt.timedelta(minutes=5))
        self.assertAlmostEqual(n, 112.0)

    def test_points_confondus(self):
        self.assertEqual(ct.niveau_ligne(self.ts, self.ts[2], 100.0, self.ts[2], 105.0, self.ts[5]), 105.0)


class TestReplay(unittest.TestCase):
    """v95 — Replay : on ne voit que ce qui était connu à l'heure choisie (bougies sources coupées AVANT regroupement)."""

    @staticmethod
    def _serie(debut, minutes, n, base=100.0):
        out = []
        for i in range(n):
            o = base + i
            out.append({"t": debut + dt.timedelta(minutes=minutes * i), "o": o, "h": o + 5, "l": o - 5, "c": o + 1})
        return out

    def setUp(self):
        self.h1 = self._serie(dt.datetime(2026, 11, 4, 9), 60, 9)        # 9h → 17h
        self.m5 = self._serie(dt.datetime(2026, 11, 4, 9), 5, 102)       # 9h00 → 17h25
        jour_yahoo = {"t": dt.datetime(2026, 11, 4, 9), "o": 1.0, "h": 99999.0, "l": 0.5, "c": 2.0}   # séance ENTIÈRE (le futur)
        veille = {"t": dt.datetime(2026, 11, 3, 9), "o": 90.0, "h": 95.0, "l": 85.0, "c": 92.0}
        self.src = {"1h": self.h1, "5m": self.m5, "jours": [veille, jour_yahoo]}

    def test_4h_en_cours_faite_des_seules_bougies_1h_closes(self):
        rt = dt.datetime(2026, 11, 4, 14, 10)   # 4 h 13h-17h en cours : seule la 1 h de 13h est close
        b = ct.bougies_replay("4h", rt, self.src)
        self.assertEqual([x["t"].hour for x in b], [9, 13])
        h13 = self.h1[4]
        self.assertEqual((b[-1]["o"], b[-1]["h"], b[-1]["l"], b[-1]["c"]), (h13["o"], h13["h"], h13["l"], h13["c"]))
        for x in ct.bougies_replay("1h", rt, self.src):
            self.assertLessEqual(ct.fin_bougie(x["t"], "1h"), rt)

    def test_jour_en_cours_jamais_la_bougie_yahoo_entiere(self):
        rt = dt.datetime(2026, 11, 4, 10, 0)
        b = ct.bougies_replay("D", rt, self.src)
        self.assertEqual(len(b), 2)
        self.assertEqual(b[0]["c"], 92.0)   # la veille, complète
        auj = [x for x in self.m5 if x["t"] + dt.timedelta(minutes=5) <= rt]   # 9h00 → 9h55
        self.assertEqual(b[-1]["h"], max(x["h"] for x in auj))
        self.assertEqual(b[-1]["c"], auj[-1]["c"])
        self.assertNotEqual(b[-1]["h"], 99999.0)

    def test_pas_suivant_saute_la_nuit(self):
        mardi = self._serie(dt.datetime(2026, 11, 3, 17, 15), 5, 3)   # 17h15, 17h20, 17h25
        mercredi = self._serie(dt.datetime(2026, 11, 4, 9), 5, 3)
        barres = mardi + mercredi
        rt = dt.datetime(2026, 11, 3, 17, 30)   # clôture de la dernière bougie de mardi
        self.assertEqual(ct.replay_suivant(barres, "5m", rt), dt.datetime(2026, 11, 4, 9, 5))
        self.assertEqual(ct.replay_precedent(barres, "5m", dt.datetime(2026, 11, 4, 9, 5)), rt)
        self.assertIsNone(ct.replay_precedent(barres, "5m", dt.datetime(2026, 11, 3, 17, 20)))

    def test_pas_suivant_s_arrete_au_direct(self):
        barres = self._serie(dt.datetime(2026, 11, 4, 9), 5, 4)
        rt = dt.datetime(2026, 11, 4, 9, 10)
        self.assertIsNone(ct.replay_suivant(barres, "5m", rt, maintenant=dt.datetime(2026, 11, 4, 9, 13)))   # 9h10 pas close
        self.assertEqual(ct.replay_suivant(barres, "5m", rt, maintenant=dt.datetime(2026, 11, 4, 9, 16)), dt.datetime(2026, 11, 4, 9, 15))

    def test_fin_bougie(self):
        self.assertEqual(ct.fin_bougie(dt.datetime(2026, 11, 4, 9), "D"), dt.datetime(2026, 11, 5))
        self.assertEqual(ct.fin_bougie(dt.datetime(2026, 11, 2, 9), "W"), dt.datetime(2026, 11, 9))
        self.assertEqual(ct.fin_bougie(dt.datetime(2026, 12, 1, 9), "M"), dt.datetime(2027, 1, 1))
        self.assertEqual(ct.fin_bougie(dt.datetime(2026, 11, 4, 13), "4h"), dt.datetime(2026, 11, 4, 17))

    def test_trade_entrainement(self):
        self.assertEqual(ct.resultat_simule("achat", 8000.0, 8040.0)[0], 40.0)
        pts, pct = ct.resultat_simule("vente", 8000.0, 8040.0)
        self.assertEqual(pts, -40.0)
        self.assertAlmostEqual(pct, -0.5)


class TestSonnerie(unittest.TestCase):
    """6 nov. : sonnerie d'alerte discrète (volume bas, courte) au lieu du son « Exclamation » de Windows."""

    def test_wav_court_et_doux(self):
        import io
        import struct
        import wave
        with wave.open(io.BytesIO(ct.sonnerie_wav()), "rb") as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth()), (1, 2))
            duree = w.getnframes() / w.getframerate()
            ech = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
        self.assertLess(duree, 0.8)
        self.assertLessEqual(max(abs(x) for x in ech), 0.12 * 32767)   # jamais fort
        self.assertLess(abs(ech[0]), 100)                                 # pas de clic au départ


class TestSonneriesAuChoix(unittest.TestCase):
    """10 nov. (v98) : plusieurs sonneries au choix, de la discrète à l'imposante ; la discrète reste celle par défaut."""

    def _lire(self, nom):
        import io
        import struct
        import wave
        with wave.open(io.BytesIO(ct.sonnerie_wav(nom)), "rb") as w:
            n = w.getnframes()
            return n / w.getframerate(), struct.unpack("<%dh" % n, w.readframes(n))

    def test_defaut_inchange(self):
        self.assertEqual(ct.SONNERIE_DEFAUT, next(iter(ct.SONNERIES)))
        self.assertEqual(ct.sonnerie_wav(), ct.sonnerie_wav(ct.SONNERIE_DEFAUT))
        self.assertEqual(ct.sonnerie_wav("nom inconnu"), ct.sonnerie_wav())   # réglage abîmé : on retombe sur la discrète

    def test_toutes_propres(self):
        self.assertGreaterEqual(len(ct.SONNERIES), 5)
        for nom in ct.SONNERIES:
            duree, ech = self._lire(nom)
            with self.subTest(nom=nom):
                self.assertTrue(0.3 < duree < 2.5)
                self.assertLess(max(abs(x) for x in ech), 0.7 * 32767)   # jamais saturée
                self.assertLess(abs(ech[0]), 100)                        # pas de clic au départ
                self.assertLess(abs(ech[-1]), 400)                       # ni à la fin

    def test_alarme_plus_forte_que_discrete(self):
        import math
        def efficace(nom):
            ech = self._lire(nom)[1]
            return math.sqrt(sum(x * x for x in ech) / len(ech))
        self.assertGreater(efficace("Alarme (forte)"), 5 * efficace(ct.SONNERIE_DEFAUT))



class TestAlerteDureeEtMail(unittest.TestCase):
    """10 nov. (v99) : sonnerie répétée (« Une fois » par défaut) ; e-mail d'alerte sûr."""

    def test_durees(self):
        self.assertEqual(ct.SONNERIE_DUREES[ct.SONNERIE_DUREE_DEFAUT], 0)
        self.assertTrue(all(0 <= v <= 300 for v in ct.SONNERIE_DUREES.values()))

    def test_adresses(self):
        for ok in ("jean@exemple.fr", "a.b-c@sous.domaine.com"):
            self.assertTrue(ct.mail_adresse_valide(ok), ok)
        for ko in ("", "sans-arobase", "a@b", "a b@c.fr", "x@y.fr\r\nBcc: z@w.fr", "a@b.fr,c@d.fr", "x" * 250 + "@a.fr"):
            self.assertFalse(ct.mail_adresse_valide(ko), ko)

    def test_jamais_en_clair(self):
        import smtplib

        class SansTLS:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def ehlo(self): pass
            def has_extn(self, n): return False
            def login(self, *a): raise AssertionError("mot de passe envoyé en clair")
        ancien, smtplib.SMTP = smtplib.SMTP, SansTLS
        try:
            with self.assertRaises(RuntimeError):
                ct.mail_envoyer("a@b.fr", "s", "c", compte=("e@x.fr", "smtp.x.fr", 587, "m"))
        finally:
            smtplib.SMTP = ancien

    def test_erreur_sans_donnee_personnelle(self):
        import smtplib
        txt = ct.mail_erreur_lisible(smtplib.SMTPAuthenticationError(535, b"refus pour secret@exemple.fr"))
        self.assertNotIn("@", txt)

    def test_quota(self):
        import time
        ct._MAIL_ENVOIS[:] = [time.time()] * ct.MAIL_MAX_PAR_HEURE
        self.assertFalse(ct.mail_quota_ok())
        ct._MAIL_ENVOIS[:] = [time.time() - 4000] * ct.MAIL_MAX_PAR_HEURE
        self.assertTrue(ct.mail_quota_ok())
        ct._MAIL_ENVOIS.clear()


class TestPointsAberrants(unittest.TestCase):
    """10 nov. (v106) : point isolé faux de Yahoo (CAC 09/11 17h10 = 8 139,0, clôture du 06/11) corrigé ; le reste intact."""

    @staticmethod
    def _serie(prix, jour=dt.date(2026, 11, 9), debut=dt.time(16, 30), pas=5):
        t0 = dt.datetime.combine(jour, debut)
        out, prec = [], prix[0]
        for i, c in enumerate(prix):
            o = prec
            out.append({"t": t0 + dt.timedelta(minutes=pas * i), "o": o, "h": max(o, c) + 2, "l": min(o, c) - 2, "c": c})
            prec = c
        return out

    def test_point_du_9_novembre(self):
        bars = self._serie([8230, 8234, 8231, 8236, 8238, 8235, 8237, 8236.8, 8236.7, 8237.3, 8236.5])
        bars[8] = {"t": bars[8]["t"], "o": 8139.0, "h": 8237.99, "l": 8139.0, "c": 8236.67}   # tel que publié par Yahoo
        f = ct.filtrer_aberrations(bars)
        self.assertAlmostEqual(f[8]["o"], bars[7]["c"])
        self.assertGreater(f[8]["l"], 8230)
        self.assertAlmostEqual(f[8]["h"], 8237.99)
        self.assertEqual(f[:8], bars[:8])   # rien d'autre ne bouge
        self.assertEqual(bars[8]["o"], 8139.0)   # l'entrée n'est pas modifiée (copie)

    def test_ecart_d_ouverture_garde(self):
        veille = self._serie([8100, 8102, 8101, 8103], jour=dt.date(2026, 11, 6), debut=dt.time(17, 10))
        jour = self._serie([8200, 8204, 8203, 8206], debut=dt.time(9, 0))
        jour[0]["o"] = 8139.0   # 1re bougie du jour : un vrai écart d'ouverture n'est jamais touché
        f = ct.filtrer_aberrations(veille + jour)
        self.assertEqual(f[4]["o"], 8139.0)

    def test_vraie_chute_et_vraie_meche_gardees(self):
        prix = [8230, 8232, 8229, 8231, 8233, 8230, 8228, 8231]
        bars = self._serie(prix + [8180, 8170, 8172])   # chute de 50 pts qui DURE : la clôture suit
        bars[4]["l"] -= 15   # mèche ordinaire (environ 3 amplitudes)
        f = ct.filtrer_aberrations(bars)
        self.assertEqual(f, bars)



class TestSousJacentsRecherche(unittest.TestCase):
    """11 nov. (v108) : critères à l'échelle du sous-jacent, sous-jacent SG d'un actif, liste perso contrôlée."""

    def test_cac_garde_son_reglage(self):
        self.assertEqual(ct.distances_par_defaut("CAC 40", 8333), (300.0, 500.0))
        self.assertEqual(ct.distances_par_defaut("CAC 40", None), (300.0, 500.0))

    def test_autres_indices_a_l_echelle(self):
        self.assertEqual(ct.distances_par_defaut("DAX 40", 26650), (960.0, 1600.0))
        self.assertEqual(ct.distances_par_defaut("Dow Jones", 52290), (1900.0, 3100.0))
        self.assertEqual(ct.distances_par_defaut("Nasdaq-100", 28435), (1000.0, 1700.0))
        self.assertIsNone(ct.distances_par_defaut("LVMH", None))

    def test_arrondi_parlant(self):
        self.assertEqual(ct.arrondi_parlant(21.6), 22)
        self.assertAlmostEqual(ct.arrondi_parlant(0.0393), 0.039)
        self.assertEqual(ct.arrondi_parlant(1599), 1600)
        self.assertEqual(ct.arrondi_parlant(0), 0.0)

    LISTE = [{"id": 112, "nom": "LVMH (Louis Vuitton Moët Hennessy)", "ric": "LVMH.PA"},
             {"id": -5, "nom": "Oil WTI Light Crude Future (Pétrole)", "ric": ""},
             {"id": -4, "nom": "Oil Brent Future (Pétrole)", "ric": ""},
             {"id": 405, "nom": "Apple Inc", "ric": "AAPL.OQ"}]

    def test_sous_jacent_d_un_actif(self):
        x, sur = ct.sous_jacent_sg_pour({"nom": "Apple", "yahoo": "AAPL.OQ", "code": "AAPL"}, self.LISTE)
        self.assertEqual((x["id"], sur), (405, True))
        x, sur = ct.sous_jacent_sg_pour({"nom": "Crude Oil Dec 26", "yahoo": "CL=F", "code": "CL=F"}, self.LISTE)
        self.assertEqual((x["id"], sur), (-5, False))   # nom proche : l utilisateur confirme
        x, _ = ct.sous_jacent_sg_pour({"nom": "DBT", "yahoo": "ALDBT.PA", "code": "ALDBT.PA"}, self.LISTE)
        self.assertIsNone(x)   # rien d'équivalent : on ne choisit pas au hasard (plus de CAC en douce)
        x, _ = ct.sous_jacent_sg_pour({"nom": "Oil", "yahoo": "X", "code": "X"}, self.LISTE)
        self.assertIsNone(x)   # mot trop vague / plusieurs candidats

    def test_liste_perso_controlee(self):
        import tempfile, json as _json
        with tempfile.TemporaryDirectory() as tmp:
            ancien = ct.DOSSIER
            ct.DOSSIER = tmp
            try:
                self.assertEqual(ct.sous_jacents_perso(), [])
                with open(os.path.join(tmp, ct.SOUS_JACENTS_PERSO), "w", encoding="utf-8") as f:
                    _json.dump([{"id": 112, "nom": "LVMH", "ric": "LVMH.PA"}, {"id": "x", "nom": "faux"},
                                {"id": 579, "nom": "CAC 40"}, "n'importe quoi"], f)
                perso = ct.sous_jacents_perso()
                self.assertEqual([x["nom"] for x in perso], ["LVMH"])
                self.assertEqual(perso[0]["lies"], [])
                tous = ct.sous_jacents_tous()
                self.assertEqual(tous["LVMH"], (112, "LVMH.PA"))
                self.assertEqual(tous["CAC 40"], (579, "CAC40"))
            finally:
                ct.DOSSIER = ancien



class TestBollingerGraphique(unittest.TestCase):
    """12 nov. (v109) : réglage des bandes de Bollinger du graphique, contrôlé."""

    def test_reglages_lisibles(self):
        self.assertEqual(ct.bollinger_param("20 2"), (20, 2.0))
        self.assertEqual(ct.bollinger_param("20, 2.5"), (20, 2.5))
        self.assertEqual(ct.bollinger_param("20 2,5"), (20, 2.5))
        self.assertEqual(ct.bollinger_param("10;1,5"), (10, 1.5))
        self.assertEqual(ct.bollinger_param("50"), (50, 2.0))

    def test_reglages_illisibles_ou_hors_bornes(self):
        for txt in ("", "abc", "1 2", "20 0", "20 50", "9999 2", None):
            self.assertEqual(ct.bollinger_param(txt), (20, 2.0), txt)

    def test_bandes_encadrent_la_moyenne(self):
        c = [100 + (i % 7) - 3 for i in range(60)]
        bas, mil, haut = ct.bollinger(c, *ct.bollinger_param("20 2"))
        self.assertIsNone(mil[18])
        for i in range(19, 60):
            self.assertLess(bas[i], mil[i])
            self.assertGreater(haut[i], mil[i])
            self.assertAlmostEqual(haut[i] - mil[i], mil[i] - bas[i])



class TestDecimalesPetitsCours(unittest.TestCase):
    """12 nov. (v109) : DBT (ALDBT.PA) cote 0,047 € — 0,0470 et 0,0476 s'affichaient tous deux « 0,05 »."""

    def test_decimales_prix(self):
        self.assertEqual(ct.decimales_prix(8333.4), 2)
        self.assertEqual(ct.decimales_prix(86.92), 2)
        self.assertEqual(ct.decimales_prix(0.5), 3)
        self.assertEqual(ct.decimales_prix(0.0476), 4)
        self.assertEqual(ct.decimales_prix(0.00123), 5)
        self.assertEqual(ct.decimales_prix(0), 2)
        self.assertEqual(ct.decimales_prix(None), 2)
        self.assertNotEqual("%.*f" % (ct.decimales_prix(0.0470), 0.0470), "%.*f" % (ct.decimales_prix(0.0476), 0.0476))

    def test_decimales_axe(self):
        self.assertEqual(ct.decimales_axe(8000, 8400), 0)    # indices : comme avant
        self.assertEqual(ct.decimales_axe(80, 95), 2)        # pétrole : comme avant
        self.assertEqual(ct.decimales_axe(0.0465, 0.0480), 4)

    def test_prix_fr_petits_cours(self):
        self.assertEqual(ct.App._prix_fr(8195.04), "8\u202f195,0")   # espace fine des milliers, inchangé
        self.assertEqual(ct.App._prix_fr(86.92, 0), "87")
        self.assertEqual(ct.App._prix_fr(0.0476), "0,0476")
        self.assertEqual(ct.App._prix_fr(0.0476, 0), "0,0476")


if __name__ == "__main__":
    unittest.main()
