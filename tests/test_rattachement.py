"""Un adulte retrouve son acte de naissance : rattachement confirmé par un agent."""
import re
import unittest

from app.extensions import db
from app.models import (Citoyen, EntreeJournalAgent, Personne, Rattachement, StatutRattachement,
                        Utilisateur)
from tests.outils import connecter, creer_app_test

BASE = {"nom": "NKOU", "prenoms": "Sandrine", "sexe": "F", "date_naissance": "1998-09-09",
        "lieu_naissance": "Douala", "cni": "120000111", "email": "sandrine@mail.cm"}


class BaseRattachement(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def inscrire(self, **champs):
        c = self.app.test_client()
        html = c.post("/inscription", data={**BASE, **champs}).get_data(as_text=True)
        login = re.search(r"CIT-\d{5}", html)
        return c, html, (login.group(0) if login else None)

    def agent(self, login="AGT-2057"):          # n'importe quel agent : pas de permission particulière requise
        c = self.app.test_client()
        connecter(c, login, "Agent@2026")
        return c

    def dossier(self):
        return Personne.query.filter_by(prenoms="Sandrine", numero_cni=None).first() or \
            Personne.query.filter_by(prenoms="Sandrine").first()


class TestRattachementEnAttente(BaseRattachement):
    def test_compte_cree_mais_acces_suspendu(self):
        c, html, login = self.inscrire(nom_mere="nkou")
        self.assertIn("Dossier existant retrouvé", html)
        r = Rattachement.query.one()
        self.assertEqual(r.statut, StatutRattachement.EN_ATTENTE)
        self.assertEqual(Personne.query.filter_by(prenoms="Sandrine").count(), 1)    # aucun doublon
        self.assertIsNone(r.dossier.numero_cni)                                      # CNI pas encore attribuée
        self.assertEqual(c.get("/accueil").status_code, 200)
        self.assertIn("Rattachement en attente", c.get("/accueil").get_data(as_text=True))
        self.assertEqual(c.get("/profil").status_code, 200)
        for url in ("/actes", "/demandes/naissance/nouvelle", "/demandes/mariage/nouvelle", "/profil/situation",
                    "/rendez-vous", "/demandes"):
            rep = c.get(url)
            self.assertEqual(rep.status_code, 302, url)
            self.assertTrue(rep.headers["Location"].endswith("/accueil"), url)
        acte_id = db.session.execute(db.text("select id from acte where numero_acte='AN-1998-002871'")).scalar()
        self.assertEqual(c.get(f"/actes/{acte_id}/pdf").status_code, 302)           # même par adresse directe

    def test_pas_de_rattachement_sans_bonnes_informations(self):
        for champs in ({}, {"nom_mere": "DUPONT"}):
            c, html, _ = self.inscrire(**champs, cni=f"1200009{len(champs)}")
            self.assertNotIn("Dossier existant retrouvé", html)
        self.assertEqual(Rattachement.query.count(), 0)
        self.assertEqual(Personne.query.filter_by(prenoms="Sandrine").count(), 3)

    def test_un_mineur_n_est_pas_rattache(self):
        _, html, _ = self.inscrire(nom="NGO BAYIHA", prenoms="Léa", date_naissance="2019-06-11",
                                   nom_mere="NGO BAYIHA", cni="555666777")
        self.assertNotIn("Dossier existant retrouvé", html)
        self.assertEqual(Rattachement.query.count(), 0)

    def test_un_seul_compte_peut_reclamer_le_dossier(self):
        self.inscrire(nom_mere="NKOU")
        _, html, _ = self.inscrire(nom_mere="NKOU", cni="120000222")
        self.assertNotIn("Dossier existant retrouvé", html)
        self.assertEqual(Rattachement.query.count(), 1)


class TestConfirmationParAgent(BaseRattachement):
    def test_validation_par_un_agent(self):
        c, _, login = self.inscrire(nom_mere="NKOU")
        r = Rattachement.query.one()
        agent = self.agent()
        refus = agent.post(f"/agent/rattachements/{r.id}/traiter", data={"decision": "valider"}, follow_redirects=True)
        self.assertIn("vérification de la CNI originale", refus.get_data(as_text=True))   # case obligatoire
        db.session.expire_all()
        self.assertEqual(Rattachement.query.one().statut, StatutRattachement.EN_ATTENTE)
        agent.post(f"/agent/rattachements/{r.id}/traiter", data={"decision": "valider", "cni_verifiee": "on"})
        db.session.expire_all()
        r = Rattachement.query.one()
        self.assertEqual(r.statut, StatutRattachement.VALIDE)
        self.assertEqual(r.dossier.numero_cni, "120000111")
        self.assertEqual(Personne.query.filter_by(prenoms="Sandrine").count(), 1)
        liste = c.get("/actes").get_data(as_text=True)
        self.assertIn("AN-1998-002871", liste)                                           # acte maintenant visible
        self.assertEqual(c.get("/demandes/naissance/nouvelle").status_code, 200)
        self.assertEqual(EntreeJournalAgent.query.filter_by(action="RATTACHEMENT_VALIDE").count(), 1)

    def test_refus_motive(self):
        c, _, login = self.inscrire(nom_mere="NKOU")
        r = Rattachement.query.one()
        agent = self.agent("AGT-2041")
        agent.post(f"/agent/rattachements/{r.id}/traiter", data={"decision": "rejeter", "motif": " "})
        db.session.expire_all()
        self.assertEqual(Rattachement.query.one().statut, StatutRattachement.EN_ATTENTE)   # motif obligatoire
        agent.post(f"/agent/rattachements/{r.id}/traiter",
                   data={"decision": "rejeter", "motif": "La CNI présentée ne correspond pas."})
        db.session.expire_all()
        r = Rattachement.query.one()
        self.assertEqual(r.statut, StatutRattachement.REJETE)
        compte = Citoyen.query.filter_by(login=login).one()
        self.assertNotEqual(compte.personne_id, r.dossier_id)             # le dossier reste intact
        self.assertIsNone(r.dossier.numero_cni)
        self.assertEqual(compte.personne.numero_cni, "120000111")
        self.assertNotIn("AN-1998-002871", c.get("/actes").get_data(as_text=True))
        self.assertIn("La CNI présentée ne correspond pas", c.get("/accueil").get_data(as_text=True))
        self.assertEqual(c.get("/demandes/naissance/nouvelle").status_code, 200)   # compte normal sans lien

    def test_cni_deja_attribuee_a_une_autre_personne(self):
        self.inscrire(nom_mere="NKOU")
        r = Rattachement.query.one()
        db.session.add(Personne(nom="AUTRE", prenoms="Personne", sexe=r.dossier.sexe,
                                date_naissance=r.dossier.date_naissance, lieu_naissance="Douala",
                                numero_cni="120000111"))
        db.session.commit()
        rep = self.agent().post(f"/agent/rattachements/{r.id}/traiter",
                                data={"decision": "valider", "cni_verifiee": "on"}, follow_redirects=True)
        self.assertIn("déjà attribué", rep.get_data(as_text=True))
        db.session.expire_all()
        self.assertEqual(Rattachement.query.one().statut, StatutRattachement.EN_ATTENTE)

    def test_page_agent_et_droits(self):
        self.inscrire(nom_mere="NKOU")
        html = self.agent().get("/agent/rattachements").get_data(as_text=True)
        self.assertIn("120000111", html)
        self.assertIn("AN-1998-002871", html)
        self.assertIn("Hélène NKOU", html)
        citoyen = self.app.test_client()
        connecter(citoyen, "CIT-48213", "Citoyen@2026")
        self.assertEqual(citoyen.get("/agent/rattachements").status_code, 403)
        admin = self.app.test_client()
        connecter(admin, "ADM-0001", "Admin@2026")
        self.assertEqual(admin.get("/agent/rattachements").status_code, 403)

    def test_decision_deja_prise_non_rejouable(self):
        self.inscrire(nom_mere="NKOU")
        r = Rattachement.query.one()
        agent = self.agent()
        agent.post(f"/agent/rattachements/{r.id}/traiter", data={"decision": "valider", "cni_verifiee": "on"})
        rep = agent.post(f"/agent/rattachements/{r.id}/traiter",
                         data={"decision": "rejeter", "motif": "Trop tard"}, follow_redirects=True)
        self.assertIn("déjà été traité", rep.get_data(as_text=True))
        db.session.expire_all()
        self.assertEqual(Rattachement.query.one().statut, StatutRattachement.VALIDE)


class TestParent(unittest.TestCase):
    def test_le_parent_voit_l_acte_de_son_enfant_mineur(self):
        """RG3 : seulement tant que l'enfant est mineur (fin de l'accès : tests/test_majorite.py)."""
        app = creer_app_test()
        c = app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        self.assertIn("Mes enfants (1)", c.get("/actes").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
