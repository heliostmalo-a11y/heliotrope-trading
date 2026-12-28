"""v75 — cours direct du CAC 40 vérifié et bougies réparées (défaut du 30/10/2026 : prix SG figés).

Lancer :  python -m unittest discover -s tests -v   (depuis le dossier Calculateur_turbos)
Aucun accès réseau, aucune écriture dans le dossier du logiciel (DOSSIER redirigé vers un dossier temporaire).
"""
import datetime as dt
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

_PYW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calculateur_turbos.pyw")


def _charger():
    chargeur = importlib.machinery.SourceFileLoader("calculateur_turbos_teste", _PYW)
    spec = importlib.util.spec_from_loader(chargeur.name, chargeur)
    mod = importlib.util.module_from_spec(spec)
    chargeur.exec_module(mod)
    return mod


ct = _charger()
CAC = 579
VENDREDI_15H = dt.datetime(2026, 10, 30, 15, 0, 0)

# Niveaux SG réellement renvoyés le 30/10/2026 de 14h30 à 15h (prix figés : le jeu de turbos filtrés change, d'où ±0,3 pt)
SG_FIGES = [7978.20908425, 7978.2543855, 7977.954223, 7977.9407627, 7978.24092525, 7978.20908425]
# Bougie 5 min de 14h10 construite par le Veilleur sur le prix de vente figé, et la vraie (Yahoo)
VIVANTE_FAUSSE = {"t": dt.datetime(2026, 10, 30, 14, 10), "o": 7893.21, "h": 7893.25, "l": 7893.21, "c": 7893.25}
YAHOO_VRAIE = {"t": dt.datetime(2026, 10, 30, 14, 10), "o": 7976.0, "h": 7980.3, "l": 7976.0, "c": 7980.23}


class TestChoisirNiveau(unittest.TestCase):
    def test_sg_fige_reference_fraiche_affiche_la_reference(self):
        v, src, detail = ct.choisir_niveau(7978.21, 600, True, 7971.5, 55)
        self.assertEqual((v, src), (7971.5, "abcbourse"))
        self.assertIn("figés", detail)

    def test_cotation_fraiche_prime_sur_sg_vivant(self):
        # v77 : 03/11/2026 16h14, SG 8 046 à 8 050 pour un CAC réel à 8 040 (sous l'ancien seuil de 15 pts)
        v, src, detail = ct.choisir_niveau(8050.6, 10, True, 8039.96, 55)
        self.assertEqual((v, src), (8039.96, "abcbourse"))
        self.assertIn("cours officiel", detail)

    def test_sans_cotation_fraiche_sg_vivant_sert_de_secours(self):
        self.assertEqual(ct.choisir_niveau(7972.3, 10, True, 7971.5, ct.REF_FRAICHE_S + 1)[:2], (7972.3, "SG"))
        self.assertEqual(ct.choisir_niveau(7972.3, 10, True, None, None)[:2], (7972.3, "SG"))

    def test_sg_fige_sans_reference_fraiche_rien_n_est_affiche(self):
        self.assertEqual(ct.choisir_niveau(7978.21, 600, True, 7971.5, ct.REF_FRAICHE_S + 1)[:2], (None, "figé"))
        self.assertEqual(ct.choisir_niveau(7978.21, 600, True, None, None)[:2], (None, "figé"))

    def test_ecart_de_80_pts_ecarte_sg_meme_s_il_bouge(self):
        self.assertEqual(ct.choisir_niveau(7893.2, 5, True, 7974.0, 30)[:2], (7974.0, "abcbourse"))

    def test_hors_seance_un_niveau_immobile_reste_affiche(self):
        self.assertEqual(ct.choisir_niveau(7970.0, 3600, False, None, None)[:2], (7970.0, "SG"))

    def test_indices_sans_cotation_horodatee_restent_sur_sg(self):
        # DAX, Dow, Nasdaq : pas de cotation gratuite en direct connue (Boursorama : 15 min de retard)
        self.assertEqual(ct.choisir_niveau(24030.0, 5, True, None, None, ech=3.2)[:2], (24030.0, "SG"))


class TestNiveauDirect(unittest.TestCase):
    """Le cas réel : lectures toutes les 15 s, niveau SG figé à ±0,3 pt, CAC réel qui bouge."""

    def setUp(self):
        self._sg, self._ref, self._dossier = ct.niveau_sg, ct.reference_horodatee, ct.DOSSIER
        ct.DOSSIER = tempfile.mkdtemp()
        ct._SUIVI_SG.clear()
        ct.ETAT_NIVEAU.clear()

    def tearDown(self):
        ct.niveau_sg, ct.reference_horodatee, ct.DOSSIER = self._sg, self._ref, self._dossier
        ct._SUIVI_SG.clear()
        ct.ETAT_NIVEAU.clear()

    def _lectures(self, sg_valeurs, ref_valeurs, pas_s=15):
        sorties = []
        for i, (sg, ref) in enumerate(zip(sg_valeurs, ref_valeurs)):
            t = VENDREDI_15H + dt.timedelta(seconds=i * pas_s)
            ct.niveau_sg = lambda aid, v=sg: v
            ct.reference_horodatee = lambda aid, v=ref, t=t: (v, t - dt.timedelta(seconds=40)) if v else (None, None)
            sorties.append((ct.niveau_direct(CAC, maintenant=t), ct.ETAT_NIVEAU[CAC]["source"]))
        return sorties

    def test_flux_sg_fige_bascule_sur_la_cotation_en_moins_de_3_min(self):
        n = 16   # 4 min de lectures
        sg = [SG_FIGES[i % len(SG_FIGES)] for i in range(n)]
        ref = [7971.5 + (i % 5) * 1.7 for i in range(n)]     # le vrai CAC bouge de quelques points
        sorties = self._lectures(sg, ref)
        figee_apres = int(ct.SG_FIGE_S // 15) + 1
        for v, src in sorties[figee_apres:]:
            self.assertEqual(src, "abcbourse")
            self.assertLess(abs(v - 7975), 5)
        self.assertNotIn(7978.20908425, [v for v, _ in sorties[figee_apres:]])

    def test_flux_sg_fige_sans_cotation_rien_n_est_affiche(self):
        sorties = self._lectures([SG_FIGES[i % 6] for i in range(16)], [None] * 16)
        self.assertEqual(sorties[-1], (None, "figé"))
        self.assertIn("figés", ct.ETAT_NIVEAU[CAC]["detail"])

    def test_flux_sg_vivant_la_cotation_reste_la_source(self):
        sg = [7970.0 + i * 0.8 for i in range(16)]
        sorties = self._lectures(sg, [x - 6.0 for x in sg])   # SG 6 pts trop haut, comme le 03/11/2026
        self.assertTrue(all(src == "abcbourse" for _, src in sorties))
        self.assertAlmostEqual(sorties[-1][0], sg[-1] - 6.0)

    def test_demarrage_sur_un_flux_deja_fige_affiche_la_cotation_des_la_1re_lecture(self):
        # 14h58 le 30/10 : SG 7 978,21 (figé), CAC réel 7 970,84 — à 7,4 pts, sous le seuil d'écart de 15 pts
        sorties = self._lectures([7978.20908425, 7978.2543855, 7977.954223], [7970.84, 7971.5, 7971.5])
        self.assertEqual([src for _, src in sorties], ["abcbourse"] * 3)
        self.assertEqual(sorties[0][0], 7970.84)

    def test_demarrage_sans_cotation_garde_le_comportement_d_avant(self):
        self.assertEqual(self._lectures([7978.21], [None]), [(7978.21, "SG")])

    def test_sg_injoignable(self):
        def panne(aid):
            raise OSError("HTTP 429")
        ct.niveau_sg = panne
        ct.reference_horodatee = lambda aid: (7971.5, VENDREDI_15H - dt.timedelta(seconds=30))
        self.assertEqual(ct.niveau_direct(CAC, maintenant=VENDREDI_15H), 7971.5)
        ct.reference_horodatee = lambda aid: (None, None)
        with self.assertRaises(OSError):   # comme avant : le Veilleur affiche « lecture impossible »
            ct.niveau_direct(CAC, maintenant=VENDREDI_15H)

    def test_mention_de_la_source_affichee(self):
        self._lectures([SG_FIGES[i % 6] for i in range(16)], [7971.5] * 16)
        self.assertIn("abcbourse", ct.mention_source(CAC))
        ct.ETAT_NIVEAU[CAC] = {"source": "SG", "detail": "", "t": VENDREDI_15H}
        self.assertEqual(ct.mention_source(CAC), "")


class TestCotationAbc(unittest.TestCase):
    def test_extrait_reel_de_la_page(self):
        txt = '<span id="lastcx">7&#xA0;971,50 </span> ... <span id="lastTrade">30/10/2026 - 14:59:00</span>'
        self.assertEqual(ct.lire_cotation_abc(txt), (7971.5, dt.datetime(2026, 10, 30, 14, 59, 0)))

    def test_page_sans_cotation(self):
        self.assertEqual(ct.lire_cotation_abc("<html>maintenance</html>"), (None, None))


class TestCotationYahoo(unittest.TestCase):
    """v79 : Dow Jones et Nasdaq-100 sur la cotation Yahoo (03/11/2026 21h40 : ^DJI 51 716 horodaté à la seconde,
    turbos SG 51 758, soit +42 pts)."""

    def test_reponse_reelle(self):
        txt = '{"chart": {"result": [{"meta": {"regularMarketPrice": 51716.18, "regularMarketTime": %d}}]}}' % int(
            dt.datetime(2026, 11, 3, 21, 40, 26).timestamp())
        self.assertEqual(ct.lire_cotation_yahoo(txt), (51716.18, dt.datetime(2026, 11, 3, 21, 40, 26)))

    def test_reponse_illisible(self):
        self.assertEqual(ct.lire_cotation_yahoo("<html>Too Many Requests</html>"), (None, None))
        self.assertEqual(ct.lire_cotation_yahoo('{"chart": {"result": null}}'), (None, None))

    def test_dow_et_nasdaq_ont_une_cotation_le_dax_non(self):
        self.assertEqual(ct.nom_reference(399), "Yahoo")
        self.assertEqual(ct.nom_reference(315), "Yahoo")
        self.assertNotIn(389, ct.REFERENCES_HORODATEES)

    def test_dow_sg_42_pts_trop_haut_la_cotation_prime(self):
        v, src, _ = ct.choisir_niveau(51758.6, 10, True, 51716.18, 3, ech=6.6, nom_ref="Yahoo")
        self.assertEqual((v, src), (51716.18, "Yahoo"))

    def test_mention_de_la_source(self):
        ct.ETAT_NIVEAU[399] = {"source": "Yahoo", "detail": "cours officiel", "t": VENDREDI_15H}
        try:
            self.assertIn("cotation Yahoo", ct.mention_source(399))
        finally:
            ct.ETAT_NIVEAU.pop(399, None)


class TestIG(unittest.TestCase):
    """v86 : cours à la seconde par l'API d'IG — échanges simulés, aucun compte réel, aucun accès réseau."""

    def setUp(self):
        self._etat = dict(ct.IG_ETAT)
        self._req, self._ids, self._ref = ct._ig_requete, ct.ig_identifiants, ct.reference_horodatee
        ct.IG_ETAT.update(actif=True, cst=None, xst=None, epics={}, prix={}, suivi={}, bloque=None, lu=0.0, relecture=3.0)
        self._dossier, ct.DOSSIER = ct.DOSSIER, tempfile.mkdtemp()   # un journal d'erreur éventuel n'écrit jamais chez Hélio
        ct.ig_identifiants = lambda: ("demo_user", "CLE", "MDP")
        self.appels = []
        self.prix = {"CS.D.FRANCE.CASH.IP": (8190.0, 8191.0)}

        def faux(methode, chemin, version, corps=None, cle=None):
            self.appels.append((methode, chemin.split("?")[0]))
            if chemin == "/session":
                return {}, {"CST": "c", "X-SECURITY-TOKEN": "x"}
            if chemin.startswith("/markets?searchTerm") and "Germany" in chemin:
                return {"markets": [{"epic": "IX.D.DAX.IFD.IP", "instrumentName": "Germany 40", "expiry": "-", "instrumentType": "INDICES"}]}, {}
            if chemin.startswith("/markets?searchTerm"):
                return {"markets": [{"epic": "IX.D.CAC.MARS.IP", "instrumentName": "France 40", "expiry": "MAR-27", "instrumentType": "INDICES"},
                                    {"epic": "CS.D.FRANCE.CASH.IP", "instrumentName": "France 40", "expiry": "-", "instrumentType": "INDICES"}]}, {}
            if chemin == "/operations/application":
                return [{"allowanceAccountOverall": 30}], {}
            if "Germany" in chemin:
                return {"markets": []}, {}
            return {"marketDetails": [{"instrument": {"epic": e}, "snapshot": {"bid": b_, "offer": o, "marketStatus": "TRADEABLE"}}
                                      for e, (b_, o) in self.prix.items()]}, {}
        ct._ig_requete = faux

    def tearDown(self):
        ct.IG_ETAT.clear()
        ct.IG_ETAT.update(self._etat)
        ct._ig_requete, ct.ig_identifiants, ct.reference_horodatee = self._req, self._ids, self._ref
        ct.ETAT_NIVEAU.clear()
        ct.DOSSIER = self._dossier

    def test_marche_cash_choisi_et_limite_respectee(self):
        self.assertAlmostEqual(ct.ig_niveau(CAC, VENDREDI_15H), 8190.5)
        self.assertEqual(ct.IG_ETAT["epics"][CAC], "CS.D.FRANCE.CASH.IP")
        self.assertEqual(ct.IG_ETAT["epics"][389], "IX.D.DAX.IFD.IP")
        self.assertEqual(ct.IG_ETAT["relecture"], 3.0)   # 30 appels / min − 5 de marge = 2,4 s → plancher de 3 s

    def test_une_seule_requete_dans_le_delai(self):
        ct.ig_niveau(CAC, VENDREDI_15H)
        n = len(self.appels)
        ct.ig_niveau(CAC, VENDREDI_15H)
        self.assertEqual(len(self.appels), n)

    def test_ig_inactif_ou_bloque(self):
        ct.IG_ETAT["actif"] = False
        self.assertIsNone(ct.ig_niveau(CAC, VENDREDI_15H))
        ct.IG_ETAT.update(actif=True, bloque="refus")
        self.assertIsNone(ct.ig_niveau(CAC, VENDREDI_15H))
        self.assertIsNone(ct.ig_niveau(399, VENDREDI_15H))   # Dow : pas de marché IG configuré

    def test_identifiants_refuses_bloquent_les_essais(self):
        import urllib.error

        def refus(*a, **k):
            raise urllib.error.HTTPError("https://demo-api.ig.com", 401, "Unauthorized", {}, None)
        ct._ig_requete = refus
        with self.assertRaises(urllib.error.HTTPError):
            ct.ig_connexion()
        self.assertIn("refusée", ct.IG_ETAT["bloque"])

    def test_prix_fige_ecarte_en_seance(self):
        self.assertIsNotNone(ct.ig_niveau(CAC, VENDREDI_15H))
        ct.IG_ETAT["lu"] = 0.0
        self.assertIsNone(ct.ig_niveau(CAC, VENDREDI_15H + dt.timedelta(seconds=ct.IG_FIGE_S + 5)))

    def test_niveau_direct_ig_prime_controle_par_le_cours_officiel(self):
        ct.reference_horodatee = lambda aid: (8189.0, VENDREDI_15H - dt.timedelta(seconds=40))
        self.assertAlmostEqual(ct.niveau_direct(CAC, maintenant=VENDREDI_15H), 8190.5)
        self.assertEqual(ct.ETAT_NIVEAU[CAC]["source"], "IG")
        self.assertIn("cotation IG", ct.mention_source(CAC))

    def test_ig_trop_loin_du_cours_officiel_ecarte(self):
        self.prix["CS.D.FRANCE.CASH.IP"] = (8290.0, 8291.0)   # 100 pts au-dessus : erreur de marché
        ct.niveau_sg = lambda aid: None
        ct.reference_horodatee = lambda aid: (8189.0, VENDREDI_15H - dt.timedelta(seconds=40))
        try:
            self.assertEqual(ct.niveau_direct(CAC, maintenant=VENDREDI_15H), 8189.0)
            self.assertEqual(ct.ETAT_NIVEAU[CAC]["source"], "abcbourse")
        finally:
            ct.niveau_sg = TestIG._sg_origine


TestIG._sg_origine = ct.niveau_sg


class TestTrous(unittest.TestCase):
    """v87 : logiciel relancé à 17h10 le 04/11/2026 — bougies 16h55-17h05 absentes, bougie 15 min de 17h00 commencée à 17h10."""

    def _b(self, h, m, o=8200.0, c=8201.0):
        return {"t": dt.datetime(2026, 11, 4, h, m), "o": o, "h": max(o, c) + 1, "l": min(o, c) - 1, "c": c}

    def test_bougie_en_cours_reparee_et_pas_en_double(self):
        courante = self._b(17, 0, o=8214.4, c=8213.0)          # ouverture fausse : prix de 17h10
        histo = [self._b(16, 45), self._b(17, 0, o=8202.0, c=8206.0)]
        reste = ct.reparer_courante(courante, histo)
        self.assertEqual(courante["o"], 8202.0)
        self.assertEqual(courante["l"], 8201.0)
        self.assertEqual([b["t"].time() for b in reste], [dt.time(16, 45)])

    def test_sans_bougie_en_cours(self):
        histo = [self._b(16, 45)]
        self.assertEqual(ct.reparer_courante(None, histo), histo)

    def test_rattrapage_jusqu_a_45_min_apres_la_cloture(self):
        mer = dt.date(2026, 11, 4)
        self.assertTrue(ct.rattrapage_utile(CAC, dt.datetime.combine(mer, dt.time(17, 50))))
        self.assertFalse(ct.rattrapage_utile(CAC, dt.datetime.combine(mer, dt.time(18, 20))))
        self.assertFalse(ct.rattrapage_utile(CAC, dt.datetime.combine(mer, dt.time(8, 50))))
        self.assertTrue(ct.rattrapage_utile(399, dt.datetime.combine(mer, dt.time(22, 30))))   # Dow : clôture 22h
        self.assertFalse(ct.rattrapage_utile(CAC, dt.datetime(2026, 11, 7, 12, 0)))            # samedi

    def test_bougie_commencee_avant_le_lancement_marquee_partielle(self):
        bg = ct.Bougies(15)
        bg.ajouter(dt.datetime(2026, 11, 4, 17, 25, 3), 8192.1)       # lancé à 17h25 : bougie de 17h15 déjà entamée
        self.assertTrue(bg.courante.get("partielle"))
        bg2 = ct.Bougies(15)
        bg2.ajouter(dt.datetime(2026, 11, 4, 17, 15, 12), 8213.0)     # 1er cours 12 s après le début : bougie complète
        self.assertNotIn("partielle", bg2.courante)

    def test_historique_remplace_une_bougie_partielle(self):
        part = dict(self._b(17, 15, o=8192.1, c=8192.5), partielle=True)
        yahoo = [self._b(17, 0), self._b(17, 15, o=8213.0, c=8200.0)]   # sa dernière bougie = 17h15
        res = ct.fusion_bougies([part], yahoo)
        self.assertEqual(res[-1]["o"], 8213.0)
        self.assertNotIn("partielle", res[-1])
        courante = dict(part)
        ct.reparer_courante(courante, yahoo)
        self.assertNotIn("partielle", courante)

    def test_enchere_de_cloture_rattachee_a_la_derniere_bougie(self):
        # 04/11/2026 : dernière cotation continue 8 204,2 ; enchère de 17h30 → clôture officielle 8 193,11
        bars = [self._b(17, 0, o=8207.4, c=8213.8), self._b(17, 15, o=8212.2, c=8204.2),
                {"t": dt.datetime(2026, 11, 4, 17, 30), "o": 8193.11, "h": 8193.11, "l": 8193.11, "c": 8193.11},
                {"t": dt.datetime(2026, 11, 5, 9, 0), "o": 8190.0, "h": 8195.0, "l": 8185.0, "c": 8192.0}]
        res = ct.replier_fixing(bars)
        self.assertEqual([b["t"].strftime("%d %H:%M") for b in res], ["04 17:00", "04 17:15", "05 09:00"])
        self.assertEqual((res[1]["c"], res[1]["l"]), (8193.11, 8193.11))   # le plus bas descend à celui de l'enchère
        self.assertEqual(res[1]["o"], 8212.2)

    def test_cloture_officielle_appliquee_a_la_derniere_bougie(self):
        j3, j4 = dt.date(2026, 11, 3), dt.date(2026, 11, 4)
        bars = [dict(self._b(17, 0), t=dt.datetime(2026, 11, 3, 17, 15), c=8030.07, l=8029.0), self._b(9, 0),
                self._b(17, 15, o=8212.2, c=8204.2)]
        res = ct.appliquer_clotures(bars, {j3: 8020.31, j4: 8193.11})
        self.assertEqual((res[0]["c"], res[0]["l"]), (8020.31, 8020.31))
        self.assertEqual(res[1]["c"], bars[1]["c"])          # 9h00 : pas la dernière bougie de la séance
        self.assertEqual(res[2]["c"], 8193.11)
        self.assertEqual(ct.appliquer_clotures(bars, {}), bars)

    def test_trous_dans_la_seance_seulement(self):
        bars = [self._b(16, 45), self._b(16, 50), self._b(17, 10), self._b(17, 15)]
        self.assertEqual(ct.trous_intraday(bars, 5), [(2, 15)])
        veille_et_jour = [dict(self._b(17, 25), t=dt.datetime(2026, 11, 3, 17, 25)), self._b(9, 0)]
        self.assertEqual(ct.trous_intraday(veille_et_jour, 5), [])   # nuit : pas un trou
        self.assertEqual(ct.trous_intraday(bars, 240), [])


class TestSeance(unittest.TestCase):
    def test_cac(self):
        self.assertTrue(ct.en_seance_indice(CAC, VENDREDI_15H))
        self.assertFalse(ct.en_seance_indice(CAC, dt.datetime(2026, 10, 30, 18, 0)))
        self.assertFalse(ct.en_seance_indice(CAC, dt.datetime(2026, 10, 31, 15, 0)))   # samedi

    def test_dow_semaine_du_decalage_horaire(self):
        # 30/10/2026 : Paris à l'heure d'hiver, New York encore à l'heure d'été → Wall Street ouvre à 14h30
        self.assertTrue(ct.en_seance_indice(399, dt.datetime(2026, 10, 30, 14, 45)))
        self.assertFalse(ct.en_seance_indice(399, dt.datetime(2026, 10, 30, 14, 15)))


class TestFusionBougies(unittest.TestCase):
    def test_bougie_fausse_reparee_par_yahoo(self):
        suivante = {"t": dt.datetime(2026, 10, 30, 14, 15), "o": 7980, "h": 7981, "l": 7978, "c": 7979}
        res = ct.fusion_bougies([VIVANTE_FAUSSE], [YAHOO_VRAIE, suivante])
        self.assertEqual(res[0]["c"], 7980.23)

    def test_derniere_bougie_yahoo_en_formation_ne_remplace_pas_le_direct(self):
        vivante = {"t": dt.datetime(2026, 10, 30, 14, 45), "o": 7985, "h": 7990, "l": 7970, "c": 7971}
        partielle = {"t": dt.datetime(2026, 10, 30, 14, 45), "o": 7985, "h": 7986, "l": 7984, "c": 7985}
        self.assertEqual(ct.fusion_bougies([vivante], [YAHOO_VRAIE, partielle])[-1]["c"], 7971)

    def test_bougies_sans_equivalent_yahoo_gardees(self):
        seule = {"t": dt.datetime(2026, 10, 30, 14, 50), "o": 1, "h": 2, "l": 0.5, "c": 1.5}
        res = ct.fusion_bougies([seule], [YAHOO_VRAIE])
        self.assertEqual([b["t"] for b in res], [YAHOO_VRAIE["t"], seule["t"]])

    def test_derniere_yahoo_comble_un_trou(self):
        self.assertEqual(ct.fusion_bougies([], [YAHOO_VRAIE]), [YAHOO_VRAIE])


if __name__ == "__main__":
    unittest.main()
