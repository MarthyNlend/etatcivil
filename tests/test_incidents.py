"""Gestion des incidents : capture de toutes les erreurs survenues pendant l'utilisation et espace réservé
au super administrateur (app/incidents.py, app/views/incidents.py)."""
import re
import unittest
from unittest import mock

from app import incidents
from app.extensions import db
from app.incidents import Incident, OccurrenceIncident
from app.models import Citoyen, EntreeJournalAdmin, Notification
from tests.outils import connecter, creer_app_test


class BaseIncidents(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.app.config["PROPAGATE_EXCEPTIONS"] = False            # comportement de production

        @self.app.route("/essai-panne")
        def essai_panne():
            raise ZeroDivisionError("division par zéro simulée")

        @self.app.route("/essai-ecriture-puis-panne", methods=["POST"])
        def essai_ecriture_puis_panne():
            citoyen = Citoyen.query.filter_by(login="CIT-48213").one()
            citoyen.email = "modifie@exemple.cm"
            db.session.flush()                                      # écriture en cours dans la transaction
            raise RuntimeError("panne après écriture")

        @self.app.route("/essai-journal")
        def essai_journal():
            self.app.logger.error("Envoi du courriel impossible : %s", "délai dépassé")
            return "traité"

        @self.app.route("/essai-exception-traitee")
        def essai_exception_traitee():
            try:
                int("abc")
            except ValueError:
                self.app.logger.exception("Conversion impossible")
            return "traité"

        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def client(self, login=None, mot_de_passe=None):
        c = self.app.test_client()
        if login:
            connecter(c, login, mot_de_passe)
        return c

    def admin(self):
        return self.client("ADM-0001", "Admin@2026")

    def incidents(self, **filtres):
        db.session.expire_all()
        return Incident.query.filter_by(**filtres).all()


class TestCaptureServeur(BaseIncidents):
    def test_exception_non_traitee(self):
        r = self.client().get("/essai-panne")
        self.assertEqual(r.status_code, 500)
        html = r.get_data(as_text=True)
        reference = re.search(r"<code>(E-[A-Z0-9]{6})</code>", html).group(1)
        self.assertNotIn("division par zéro", html)                  # aucun détail technique pour l'usager
        (x,) = self.incidents()
        self.assertEqual((x.origine, x.gravite, x.type_erreur), ("SERVEUR", "CRITIQUE", "ZeroDivisionError"))
        self.assertIn("division par zéro simulée", x.message)
        self.assertIn("Traceback", x.pile)
        self.assertIn('File "tests/test_incidents.py"', x.pile)              # chemins relatifs au projet
        self.assertIn('File "…/flask/app.py"', x.pile)
        self.assertNotIn("/home/", x.pile)
        self.assertEqual(x.point_entree, "/essai-panne")
        self.assertEqual(x.liste_occurrences.one().reference, reference)

    def test_occurrences_regroupees(self):
        c = self.client("CIT-48213", "Citoyen@2026")
        for _ in range(3):
            c.get("/essai-panne")
        (x,) = self.incidents()
        self.assertEqual(x.occurrences, 3)
        self.assertEqual(x.liste_occurrences.count(), 3)
        self.assertEqual({o.role for o in x.liste_occurrences}, {"Citoyen"})
        self.assertEqual(len({o.reference for o in x.liste_occurrences}), 3)

    def test_la_transaction_de_la_requete_n_est_pas_validee(self):
        self.client().post("/essai-ecriture-puis-panne")
        db.session.expire_all()
        self.assertNotEqual(Citoyen.query.filter_by(login="CIT-48213").one().email, "modifie@exemple.cm")
        self.assertEqual(len(self.incidents(type_erreur="RuntimeError")), 1)

    def test_erreur_signalee_dans_le_journal(self):
        self.assertEqual(self.client().get("/essai-journal").status_code, 200)
        (x,) = self.incidents()
        self.assertEqual((x.origine, x.gravite), ("JOURNAL", "ERREUR"))
        self.assertIn("délai dépassé", x.message)
        self.assertIn("essai_journal", x.lieu)

    def test_exception_traitee_mais_journalisee(self):
        self.client().get("/essai-exception-traitee")
        (x,) = self.incidents()
        self.assertEqual((x.origine, x.type_erreur), ("JOURNAL", "ValueError"))
        self.assertIn("Traceback", x.pile)

    def test_un_echec_d_enregistrement_ne_casse_pas_la_page(self):
        with mock.patch.object(incidents, "_ecrire_un", side_effect=RuntimeError("base indisponible")):
            with self.assertLogs("etatcivil.incidents", level="ERROR"):
                r = self.client().get("/essai-panne")
        self.assertEqual(r.status_code, 500)
        self.assertIn("Erreur interne", r.get_data(as_text=True))

    def test_historique_borne(self):
        with mock.patch.object(incidents, "MAX_OCCURRENCES", 3):
            c = self.client()
            for _ in range(5):
                c.get("/essai-panne")
        (x,) = self.incidents()
        self.assertEqual(x.occurrences, 5)
        self.assertEqual(x.liste_occurrences.count(), 3)


class TestCaptureHttp(BaseIncidents):
    def test_acces_refuse(self):
        self.client("CIT-48213", "Citoyen@2026").get("/admin/")
        (x,) = self.incidents()
        self.assertEqual((x.origine, x.gravite, x.code_http), ("HTTP", "AVERTISSEMENT", 403))

    def test_404_retenu_seulement_depuis_un_lien_interne(self):
        c = self.client()
        c.get("/page-inexistante")                                              # adresse saisie, robot
        c.get("/page-inexistante", headers={"Referer": "https://autre-site.example/"})
        self.assertEqual(self.incidents(), [])
        c.get("/lien-casse", headers={"Referer": "http://localhost/connexion"})
        (x,) = self.incidents()
        self.assertEqual((x.code_http, x.point_entree), (404, "/lien-casse"))
        self.assertIn("/connexion", x.message)

    def test_les_avertissements_n_alertent_pas(self):
        avant = Notification.query.count()
        self.client("CIT-48213", "Citoyen@2026").get("/admin/")
        self.assertEqual(Notification.query.count(), avant)

    def test_connexion_refusee_n_est_pas_un_incident(self):
        self.client().post("/connexion", data={"login": "CIT-48213", "mot_de_passe": "faux"})
        self.assertEqual(self.incidents(), [])


class TestCaptureNavigateur(BaseIncidents):
    SIGNALEMENT = {"message": "TypeError: x is undefined", "source": "http://localhost/static/js/app.js",
                   "ligne": 42, "colonne": 7, "type": "TypeError", "pile": "f@app.js:42:7",
                   "page": "/verification/AN-2026-000184/JETON-SECRET"}

    def test_erreur_javascript(self):
        r = self.client().post("/incidents/navigateur", json=self.SIGNALEMENT)
        self.assertEqual(r.status_code, 204)
        (x,) = self.incidents()
        self.assertEqual((x.origine, x.gravite, x.type_erreur), ("NAVIGATEUR", "ERREUR", "TypeError"))
        self.assertEqual(x.lieu, "app.js:42:7")
        self.assertEqual(x.point_entree, "/verification/<numero>/<jeton>")    # modèle de route, jamais le jeton
        self.assertNotIn("JETON-SECRET", x.point_entree + x.message + x.pile + x.liste_occurrences.one().route)

    def test_extensions_et_scripts_tiers_ignores(self):
        c = self.client()
        c.post("/incidents/navigateur", json={**self.SIGNALEMENT, "source": "chrome-extension://abc/x.js"})
        c.post("/incidents/navigateur", json={**self.SIGNALEMENT, "message": "Script error."})
        self.assertEqual(self.incidents(), [])

    def envoyer(self, n, adresse="198.51.100.7", client=None):
        """Signalement inédit (message distinct : la déduplication ne joue pas)."""
        return (client or self.client()).post("/incidents/navigateur", environ_base={"REMOTE_ADDR": adresse},
                                              json={**self.SIGNALEMENT, "message": f"TypeError: x{n}", "ligne": n})

    def notifications(self):
        db.session.expire_all()
        return Notification.query.filter(Notification.lien.like("/admin/incidents/%")).count()

    def test_quota_par_adresse(self):
        c = self.client()
        for n in range(25):
            self.envoyer(n, client=c)
        self.assertEqual(sum(x.occurrences for x in self.incidents()), incidents.QUOTA_NAVIGATEUR[0])
        self.envoyer(99, adresse="203.0.113.9")                     # une autre adresse garde son propre quota
        self.assertEqual(sum(x.occurrences for x in self.incidents()), incidents.QUOTA_NAVIGATEUR[0] + 1)

    def test_rejeu_du_cookie_de_session_sans_effet(self):
        """Contournement signalé : rejouer le cookie initial (ou ouvrir une session neuve) remettait le
        compteur à zéro, puisque la session Flask est conservée côté navigateur."""
        c = self.client()
        c.get("/connexion")
        cookie = c.get_cookie("session")
        for n in range(60):
            if cookie is not None:
                c.set_cookie("session", cookie.value)
            self.envoyer(n, client=c)
        for n in range(100, 110):
            self.envoyer(n)                                         # session neuve à chaque envoi
        self.assertEqual(len(self.incidents()), incidents.QUOTA_NAVIGATEUR[0])

    def test_rotation_d_adresses_bornee_par_le_plafond_global(self):
        """Adresse et message différents à chaque envoi : au-delà du plafond horaire, un seul incident de
        débordement, et une seule alerte de plus pour les super administrateurs."""
        plafond = 5
        with mock.patch.object(incidents, "PLAFOND_NOUVEAUX_NAVIGATEUR", (plafond, 3600)):
            par_incident = None
            for n in range(40):
                self.envoyer(n, adresse=f"10.0.{n // 250}.{n % 250}")
                if n == 0:
                    par_incident = self.notifications()
        tous = self.incidents()
        self.assertEqual(len(tous), plafond + 1)
        (debordement,) = [x for x in tous if x.type_erreur == incidents.TYPE_DEBORDEMENT]
        self.assertEqual(debordement.occurrences, 40 - plafond)
        self.assertIn("TypeError: x39", debordement.message)
        self.assertEqual(self.notifications(), par_incident * (plafond + 1))

    def test_erreur_deja_connue_comptee_meme_plafond_atteint(self):
        self.envoyer(0)
        with mock.patch.object(incidents, "PLAFOND_NOUVEAUX_NAVIGATEUR", (1, 3600)):
            self.envoyer(0, adresse="203.0.113.9")
        (x,) = self.incidents()
        self.assertEqual(x.occurrences, 2)

    def test_plafond_global_d_occurrences(self):
        with mock.patch.object(incidents, "PLAFOND_OCCURRENCES_NAVIGATEUR", (8, 600)):
            for n in range(15):
                self.envoyer(n % 3, adresse=f"10.1.0.{n}")
        self.assertEqual(sum(x.occurrences for x in self.incidents()), 8)

    def test_memoire_du_quota_bornee(self):
        with mock.patch.object(incidents, "MAX_ADRESSES_SUIVIES", 3):
            for n in range(5):
                self.envoyer(n, adresse=f"10.2.0.{n}")
        self.assertEqual(len(self.incidents()), 3)
        self.assertLessEqual(len(self.app.extensions["quota_incidents_navigateur"]["fenetres"]), 3)

    def test_signalement_invalide_ou_trop_volumineux(self):
        c = self.client()
        self.assertEqual(c.post("/incidents/navigateur", data="pas du JSON").status_code, 204)
        trop_long = {**self.SIGNALEMENT, "pile": "x" * 20000}
        self.assertEqual(c.post("/incidents/navigateur", json=trop_long).status_code, 204)
        self.assertEqual(self.incidents(), [])

    def test_jeton_csrf_exige(self):
        app = creer_app_test(csrf=True)
        r = app.test_client().post("/incidents/navigateur", json=self.SIGNALEMENT)
        self.assertEqual(r.status_code, 400)

    def test_script_branche(self):
        from pathlib import Path
        racine = Path(__file__).resolve().parent.parent / "app"
        js = (racine / "static" / "js" / "app.js").read_text(encoding="utf-8")
        for fragment in ('addEventListener("error"', 'addEventListener("unhandledrejection"', "/incidents/navigateur",
                         "X-CSRF-Token", "location.pathname"):
            self.assertIn(fragment, js)
        self.assertIn('name="csrf-token"', (racine / "templates" / "base.html").read_text(encoding="utf-8"))


class TestEspaceSuperAdministrateur(BaseIncidents):
    def provoquer(self, n=1):
        c = self.client()
        for _ in range(n):
            c.get("/essai-panne")
        return self.incidents()[0]

    def test_reserve_au_super_administrateur(self):
        x = self.provoquer()
        for url in ("/admin/incidents", f"/admin/incidents/{x.id}"):
            self.assertEqual(self.client("CIT-48213", "Citoyen@2026").get(url).status_code, 403, url)
            self.assertEqual(self.client("AGT-2041", "Agent@2026").get(url).status_code, 403, url)
            self.assertEqual(self.client().get(url).status_code, 302, url)
            self.assertEqual(self.admin().get(url).status_code, 200, url)
        r = self.client("AGT-2041", "Agent@2026").post(f"/admin/incidents/{x.id}/statut", data={"decision": "resoudre"})
        self.assertEqual(r.status_code, 403)

    def test_liste_detail_et_navigation(self):
        x = self.provoquer(2)
        c = self.admin()
        liste = c.get("/admin/incidents").get_data(as_text=True)
        self.assertIn(x.code, liste)
        self.assertIn("ZeroDivisionError", liste)
        detail = c.get(f"/admin/incidents/{x.id}").get_data(as_text=True)
        self.assertIn("Pile d'appels", detail)
        self.assertIn(x.liste_occurrences.first().reference, detail)
        accueil = c.get("/admin/").get_data(as_text=True)
        self.assertIn('href="/admin/incidents"', accueil)
        self.assertIn("1 incident(s) ouvert(s)", accueil)                     # pastille de navigation

    def test_alerte_aux_super_administrateurs(self):
        x = self.provoquer()
        n = Notification.query.filter(Notification.lien == f"/admin/incidents/{x.id}").one()
        self.assertEqual(n.niveau, "ERREUR")
        self.provoquer()                                                       # même incident : pas de nouvelle alerte
        self.assertEqual(Notification.query.filter(Notification.lien == f"/admin/incidents/{x.id}").count(), 1)

    def test_recherche_par_reference(self):
        x = self.provoquer()
        reference = x.liste_occurrences.one().reference
        r = self.admin().get(f"/admin/incidents?statut=TOUS&q={reference.lower()}")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith(f"/admin/incidents/{x.id}"))

    def test_resolution_regression_et_journal(self):
        x = self.provoquer()
        c = self.admin()
        c.post(f"/admin/incidents/{x.id}/statut", data={"decision": "resoudre", "note": "Correctif livré"})
        (x,) = self.incidents()
        self.assertEqual((x.statut, x.note), ("RESOLU", "Correctif livré"))
        self.assertTrue(EntreeJournalAdmin.query.filter_by(action="INCIDENT_RESOLU").count())
        self.provoquer()                                                       # l'erreur réapparaît
        (x,) = self.incidents()
        self.assertEqual((x.statut, x.reouvertures), ("OUVERT", 1))
        self.assertEqual(Notification.query.filter(Notification.titre.like("Incident réapparu%")).count(), 1)

    def test_incident_ignore_compte_sans_alerter(self):
        x = self.provoquer()
        self.admin().post(f"/admin/incidents/{x.id}/statut", data={"decision": "ignorer"})
        avant = Notification.query.count()
        self.provoquer()
        (x,) = self.incidents()
        self.assertEqual((x.statut, x.occurrences), ("IGNORE", 2))
        self.assertEqual(Notification.query.count(), avant)

    def test_decision_inconnue_refusee(self):
        x = self.provoquer()
        self.assertEqual(self.admin().post(f"/admin/incidents/{x.id}/statut", data={"decision": "x"}).status_code, 400)

    def test_purge_des_incidents_resolus(self):
        x = self.provoquer()
        c = self.admin()
        c.post(f"/admin/incidents/{x.id}/statut", data={"decision": "resoudre"})
        c.post("/admin/incidents/purger")
        self.assertEqual(self.incidents(), [])
        self.assertEqual(OccurrenceIncident.query.count(), 0)
        self.assertTrue(EntreeJournalAdmin.query.filter_by(action="INCIDENTS_PURGES").count())

    def test_erreur_d_essai_en_demonstration_seulement(self):
        self.assertEqual(self.admin().post("/admin/incidents/essai").status_code, 500)
        self.assertEqual(len(self.incidents(type_erreur="RuntimeError")), 1)
        self.app.config["DEMO_MODE"] = False
        self.assertEqual(self.admin().post("/admin/incidents/essai").status_code, 404)
        self.assertNotIn("Provoquer une erreur", self.admin().get("/admin/incidents").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
