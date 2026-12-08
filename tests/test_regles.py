"""Tests des besoins fonctionnels et des règles de gestion RG1 à RG12 (V2)."""
import io
import unittest
from datetime import date

from sqlalchemy import text

from app.extensions import db
from app.models import (Citoyen, Demande, DemandeMariage, EntreeJournal, EntreeJournalAgent,
                        EtatMariage, Justificatif, Mariage, Personne, StatutCompte, StatutDemande,
                        StatutJustificatif, Utilisateur)
from app.services import valider_dossier, verifier_formalites
from tests.outils import connecter, creer_app_test

TODAY = date.today().isoformat()


def donnees_mariage(epoux, epouse, regime="MONOGAMIE"):
    d = {"regime": regime, "date_celebration": TODAY, "centre": "Centre d'état civil de Douala 1er"}
    for prefixe, p in (("epoux", epoux), ("epouse", epouse)):
        d[f"{prefixe}_cni"] = p[0]
        d[f"{prefixe}_nom"] = p[1]
        d[f"{prefixe}_prenoms"] = p[2]
        d[f"{prefixe}_date"] = p[3]
        d[f"{prefixe}_lieu"] = p[4]
    return d


JEAN_PIERRE = ("109876543", "MBARGA", "Jean-Pierre", "1988-02-08", "Yaoundé")
CHANTAL = ("114477885", "EBAH", "Chantal", "1990-11-25", "Kribi")
MARIE = ("123456789", "NGO BAYIHA", "Marie Claire", "1996-03-14", "Douala")
KEVIN = ("111223344", "TCHOUNI", "Kevin", "1994-07-21", "Douala")
IBRAHIM = ("100223344", "MOUSSA", "Ibrahim", "1975-04-12", "Garoua")
ROSE = ("111223355", "ATANGANA", "Rose", "1999-12-05", "Yaoundé")
GRACE = ("112334466", "MVONDO", "Grâce", "1995-03-28", "Douala")


class BaseTest(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def client(self, login, mdp):
        c = self.app.test_client()
        connecter(c, login, mdp)
        return c

    def citoyen(self, login="CIT-48213", mdp="Citoyen@2026"):
        return self.client(login, mdp)

    def agent(self, login="AGT-2041"):
        return self.client(login, "Agent@2026")


class TestComptes(BaseTest):                                                       # BF1, RG1
    def test_connexion_par_role(self):
        for login, mdp, cible in [("CIT-48213", "Citoyen@2026", "/accueil"),
                                  ("AGT-2041", "Agent@2026", "/agent/"),
                                  ("ADM-0001", "Admin@2026", "/admin/")]:
            r = connecter(self.app.test_client(), login, mdp)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].endswith(cible), login)

    def test_mauvais_mot_de_passe(self):
        r = connecter(self.app.test_client(), "CIT-48213", "faux")
        self.assertEqual(r.status_code, 401)                          # cahier des charges, 3.6
        self.assertIn("incorrect", r.get_data(as_text=True))

    def test_inscription_genere_un_mot_de_passe_aleatoire(self):          # RG1
        c = self.app.test_client()
        r = c.post("/inscription", data={
            "nom": "Test", "prenoms": "Nouveau Citoyen", "sexe": "M", "date_naissance": "1990-01-01",
            "lieu_naissance": "Douala", "cni": "999 888 777", "telephone": "+237 6 00 00 00 00",
            "email": "nouveau@mail.cm"})
        html = r.get_data(as_text=True)
        self.assertIn("Votre compte est créé", html)
        compte = Citoyen.query.filter(Citoyen.login.like("CIT-%")).order_by(Citoyen.id.desc()).first()
        self.assertEqual(compte.personne.numero_cni, "999888777")
        self.assertNotIn("Nouveau", compte.mot_de_passe_hash)          # haché, jamais en clair
        self.assertTrue(len(Utilisateur.generer_mot_de_passe()) >= 10)
        self.assertNotEqual(Utilisateur.generer_mot_de_passe(), Utilisateur.generer_mot_de_passe())

    def test_cni_deja_utilisee(self):
        r = self.app.test_client().post("/inscription", data={
            "nom": "NGO BAYIHA", "prenoms": "Marie Claire", "sexe": "F", "date_naissance": "1996-03-14",
            "lieu_naissance": "Douala", "cni": "123456789", "email": "x@y.cm"})
        self.assertIn("Un compte existe déjà", r.get_data(as_text=True))

    def test_compte_inactif_ne_peut_pas_se_connecter(self):
        Citoyen.query.filter_by(login="CIT-48213").one().desactiver()
        db.session.commit()
        r = connecter(self.app.test_client(), "CIT-48213", "Citoyen@2026")
        self.assertIn("inactif", r.get_data(as_text=True))

    def test_cloisonnement_des_espaces(self):
        c = self.citoyen()
        self.assertEqual(c.get("/agent/").status_code, 403)
        self.assertEqual(c.get("/admin/").status_code, 403)
        self.assertEqual(self.agent().get("/admin/").status_code, 403)
        self.assertEqual(self.app.test_client().get("/accueil").status_code, 302)


class TestSituationMatrimoniale(BaseTest):                                        # BF7, RG5 à RG8
    def poster(self, client, epoux, epouse, regime="MONOGAMIE"):
        return client.post("/demandes/mariage/nouvelle", data=donnees_mariage(epoux, epouse, regime))

    def test_rg5_homme_monogame_marie_refuse(self):
        avant = Demande.query.count()
        r = self.poster(self.citoyen("CIT-30571"), JEAN_PIERRE, MARIE)
        self.assertEqual(r.status_code, 200)
        self.assertIn("RG5", r.get_data(as_text=True))
        self.assertIn("Marche à suivre", r.get_data(as_text=True))
        self.assertEqual(Demande.query.count(), avant)                 # aucune demande créée

    def test_rg6_femme_mariee_refusee(self):
        avant = Demande.query.count()
        r = self.poster(self.citoyen("CIT-61004"), KEVIN, CHANTAL)
        self.assertIn("RG6", r.get_data(as_text=True))
        self.assertEqual(Demande.query.count(), avant)
        r = self.poster(self.citoyen("CIT-61004"), KEVIN, CHANTAL, "POLYGAMIE")
        self.assertIn("RG6", r.get_data(as_text=True))                  # même en polygamie

    def test_rg7_polygamie_jusqu_a_4_mariages(self):
        ibrahim = Personne.query.filter_by(numero_cni="100223344").one()
        self.assertEqual(len(ibrahim.mariages_en_cours()), 3)
        c = self.citoyen("CIT-82001")
        r = self.poster(c, IBRAHIM, ROSE, "POLYGAMIE")
        self.assertEqual(r.status_code, 302)                            # 3 < 4 : autorisé
        demande = DemandeMariage.query.order_by(Demande.id.desc()).first()
        agent = Personne.query and db.session.get(Utilisateur, Utilisateur.query.filter_by(login="AGT-2041").one().id)
        verifier_formalites(demande, agent)
        valider_dossier(demande, agent)
        db.session.commit()
        self.assertEqual(len(ibrahim.mariages_en_cours()), 4)
        r = self.poster(c, IBRAHIM, GRACE, "POLYGAMIE")                 # 4 mariages : refusé
        self.assertIn("RG7", r.get_data(as_text=True))

    def test_rg5_monogamie_refusee_avec_mariages_en_cours(self):
        r = self.poster(self.citoyen("CIT-82001"), IBRAHIM, ROSE, "MONOGAMIE")
        self.assertIn("RG5", r.get_data(as_text=True))

    def test_mariage_autorise_puis_historique_conserve(self):          # RG8
        r = self.poster(self.citoyen("CIT-77001"), KEVIN, ROSE)
        self.assertEqual(r.status_code, 302)
        marie = Personne.query.filter_by(numero_cni="123456789").one()
        etats = [m.etat for m in marie.mariages()]
        self.assertEqual(etats, [EtatMariage.DISSOUS_DIVORCE])          # l'ancien mariage reste affiché
        self.assertEqual(marie.situation_matrimoniale, "Divorcée".replace("Divorcée", "Divorcé(e)"))

    def test_cni_incoherente_refusee(self):
        faux = ("109876543", "AUTRE NOM", "Jean-Pierre", "1988-02-08", "Yaoundé")
        r = self.poster(self.citoyen("CIT-30571"), faux, MARIE)
        self.assertIn("autre identité", r.get_data(as_text=True))


class TestJustificatifs(BaseTest):                                                # BF8, RG9 à RG11
    def deposer(self, client, mariage, type_, contenu=b"%PDF-1.4 test", nom="piece.pdf"):
        return client.post("/profil/situation", content_type="multipart/form-data", data={
            "mariage_id": str(mariage.id), "type": type_, "date_evenement": TODAY,
            "reference_piece": "REF-1", "fichier": (io.BytesIO(contenu), nom)})

    def mariage_jp(self):
        return Mariage.query.filter_by(numero="AM-2015-000832").one()

    def test_depot_et_validation_deces_rg9(self):
        m = self.mariage_jp()
        r = self.deposer(self.citoyen("CIT-30571"), m, "DECES")
        self.assertEqual(r.status_code, 302)
        j = Justificatif.query.filter_by(mariage_id=m.id, statut=StatutJustificatif.EN_ATTENTE).one()
        self.assertEqual(j.defunt.nom, "EBAH")
        r = self.agent().post(f"/agent/justificatifs/{j.id}/traiter",
                              data={"decision": "valider", "original_verifie": "on"})
        self.assertEqual(r.status_code, 302)
        db.session.expire_all()
        m = self.mariage_jp()
        self.assertEqual(m.etat, EtatMariage.DISSOUS_DECES)             # mariage dissous par décès
        chantal = Personne.query.filter_by(numero_cni="114477885").one()
        self.assertTrue(chantal.est_decede)
        self.assertEqual(chantal.compte.statut, StatutCompte.INACTIF)   # compte du défunt inactif
        self.assertEqual(connecter(self.app.test_client(), "CIT-61004", "Citoyen@2026")
                         .get_data(as_text=True).count("inactif") > 0, True)
        jp = Personne.query.filter_by(numero_cni="109876543").one()
        from app.models import RegimeMatrimonial
        self.assertTrue(jp.peut_se_marier(RegimeMatrimonial.MONOGAMIE)[0])  # libéré
        journal = EntreeJournalAgent.query.filter_by(action="JUSTIFICATIF_VALIDE").count()
        self.assertEqual(journal, 1)

    def test_divorce_rg10_libere_les_deux_conjoints(self):
        m = self.mariage_jp()
        self.deposer(self.citoyen("CIT-61004"), m, "DIVORCE")
        j = Justificatif.query.filter_by(mariage_id=m.id).one()
        self.agent().post(f"/agent/justificatifs/{j.id}/traiter",
                          data={"decision": "valider", "original_verifie": "on"})
        db.session.expire_all()
        self.assertEqual(self.mariage_jp().etat, EtatMariage.DISSOUS_DIVORCE)
        self.assertEqual(Personne.query.filter_by(numero_cni="114477885").one().compte.statut, StatutCompte.ACTIF)
        from app.models import RegimeMatrimonial
        for cni in ("109876543", "114477885"):
            personne = Personne.query.filter_by(numero_cni=cni).one()
            self.assertTrue(personne.peut_se_marier(RegimeMatrimonial.MONOGAMIE)[0])

    def test_rg11_agent_sans_permission_ne_peut_pas_valider(self):
        m = self.mariage_jp()
        self.deposer(self.citoyen("CIT-30571"), m, "DIVORCE")
        j = Justificatif.query.filter_by(mariage_id=m.id).one()
        r = self.agent("AGT-2057").post(f"/agent/justificatifs/{j.id}/traiter",
                                        data={"decision": "valider", "original_verifie": "on"}, follow_redirects=True)
        self.assertIn("permission", r.get_data(as_text=True))
        db.session.expire_all()
        self.assertEqual(self.mariage_jp().etat, EtatMariage.EN_COURS)

    def test_permission_attribuee_par_le_super_admin(self):
        admin = self.client("ADM-0001", "Admin@2026")
        nadine = Utilisateur.query.filter_by(login="AGT-2057").one()
        admin.post(f"/admin/agents/{nadine.id}/permissions", data={"permissions": ["VALIDER_JUSTIFICATIF"]})
        db.session.expire_all()
        m = self.mariage_jp()
        self.deposer(self.citoyen("CIT-30571"), m, "DIVORCE")
        j = Justificatif.query.filter_by(mariage_id=m.id).one()
        self.agent("AGT-2057").post(f"/agent/justificatifs/{j.id}/traiter",
                                    data={"decision": "valider", "original_verifie": "on"})
        db.session.expire_all()
        self.assertEqual(self.mariage_jp().etat, EtatMariage.DISSOUS_DIVORCE)

    def test_rejet_avec_motif_obligatoire(self):
        m = self.mariage_jp()
        self.deposer(self.citoyen("CIT-30571"), m, "DIVORCE")
        j = Justificatif.query.filter_by(mariage_id=m.id).one()
        a = self.agent()
        a.post(f"/agent/justificatifs/{j.id}/traiter", data={"decision": "rejeter", "motif": " "})
        db.session.expire_all()
        self.assertEqual(db.session.get(Justificatif, j.id).statut, StatutJustificatif.EN_ATTENTE)
        a.post(f"/agent/justificatifs/{j.id}/traiter", data={"decision": "rejeter", "motif": "Document illisible"})
        db.session.expire_all()
        j = db.session.get(Justificatif, j.id)
        self.assertEqual((j.statut, j.motif_rejet), (StatutJustificatif.REJETE, "Document illisible"))
        self.assertEqual(self.mariage_jp().etat, EtatMariage.EN_COURS)

    def test_controle_des_fichiers(self):
        m = self.mariage_jp()
        c = self.citoyen("CIT-30571")
        r = self.deposer(c, m, "DIVORCE", b"MZ\x90\x00 exe", "virus.exe")
        self.assertIn("Format non autorisé", r.get_data(as_text=True))
        r = self.deposer(c, m, "DIVORCE", b"pas un pdf", "faux.pdf")
        self.assertIn("ne correspond pas", r.get_data(as_text=True))
        r = self.deposer(c, m, "DIVORCE", b"%PDF" + b"0" * (5 * 1024 * 1024 + 10), "gros.pdf")
        self.assertIn("taille maximale de 5 Mo", r.get_data(as_text=True))   # bornes : tests/test_parcours.py
        self.assertEqual(Justificatif.query.filter_by(mariage_id=m.id).count(), 0)

    def test_un_citoyen_etranger_au_mariage_ne_peut_pas_deposer(self):
        m = self.mariage_jp()
        r = self.deposer(self.citoyen("CIT-77001"), m, "DIVORCE")
        self.assertIn("Mariage introuvable", r.get_data(as_text=True))


class TestJournaux(BaseTest):                                                     # RG12
    def test_entree_non_modifiable_ni_supprimable(self):
        e = EntreeJournal.query.first()
        e.action = "MODIFIEE"
        with self.assertRaises(PermissionError):
            db.session.commit()
        db.session.rollback()
        db.session.delete(EntreeJournal.query.first())
        with self.assertRaises(PermissionError):
            db.session.commit()
        db.session.rollback()

    def test_declencheurs_sqlite(self):
        for sql in ("UPDATE entree_journal SET action='x'", "DELETE FROM entree_journal"):
            with self.assertRaises(Exception) as ctx:
                db.session.execute(text(sql))
                db.session.commit()
            db.session.rollback()
            self.assertIn("RG12", str(ctx.exception))

    def test_actions_agent_tracees(self):
        avant = EntreeJournalAgent.query.count()
        d = Demande.query.filter_by(reference="NAI-2026-000218").one()
        c = self.agent()
        c.post(f"/agent/demandes/{d.id}/formalites", data={"formalites_ok": "on"})
        self.assertEqual(EntreeJournalAgent.query.count(), avant + 1)

    def test_super_admin_journal_propre(self):
        c = self.client("ADM-0001", "Admin@2026")
        c.post("/admin/agents/nouveau", data={"nom": "Test", "prenoms": "Agent"})
        html = c.get("/admin/journal-admin").get_data(as_text=True)
        self.assertIn("COMPTE_AGENT_CREE", html)


class TestParcoursComplet(BaseTest):                                              # BF2 à BF6, RG2, RG3
    def test_naissance_de_la_demande_a_l_acte(self):
        marie = self.citoyen()
        r = marie.post("/demandes/naissance/nouvelle", data={
            "enfant_nom": "NGO BAYIHA", "enfant_prenoms": "Sarah", "enfant_sexe": "F",
            "enfant_date": TODAY, "enfant_heure": "08:15", "enfant_lieu": "Douala", "parent_moi": "1",
            "declarant_lien": "Mère", "centre": "Centre d'état civil de Douala 1er"})
        self.assertEqual(r.status_code, 302)
        d = Demande.query.order_by(Demande.id.desc()).first()
        self.assertRegex(d.reference, r"^NAI-\d{4}-\d{6}$")                  # RG2 : référence unique
        self.assertEqual(d.statut, StatutDemande.ENREGISTREE)
        self.assertEqual(d.enfant.mere.numero_cni, "123456789")              # parent = demandeuse
        # rendez-vous
        from app.models import Creneau
        creneau = next(c for c in Creneau.query.order_by(Creneau.date, Creneau.heure_debut).all() if c.est_disponible())
        r = marie.post("/rendez-vous/prendre", data={"demande_id": d.id, "creneau_id": creneau.id})
        self.assertEqual(r.status_code, 302)
        db.session.expire_all()
        self.assertEqual(db.session.get(Demande, d.id).statut, StatutDemande.RDV_PRIS)
        # acte non disponible avant validation (RG2)
        self.assertNotIn("Sarah", marie.get("/actes?onglet=enfants").get_data(as_text=True))
        # agent : formalités → validation → disponibilité
        agent = self.agent()
        agent.post(f"/agent/demandes/{d.id}/formalites", data={"formalites_ok": "on"})
        agent.post(f"/agent/demandes/{d.id}/valider")
        db.session.expire_all()
        self.assertEqual(db.session.get(Demande, d.id).statut, StatutDemande.VALIDEE)
        self.assertNotIn("Sarah", marie.get("/actes?onglet=enfants").get_data(as_text=True))
        agent.post(f"/agent/demandes/{d.id}/disponible")
        db.session.expire_all()
        d = db.session.get(Demande, d.id)
        self.assertEqual(d.statut, StatutDemande.ACTE_DISPONIBLE)
        self.assertIn("Sarah", marie.get("/actes?onglet=enfants").get_data(as_text=True))
        pdf = marie.get(f"/actes/{d.acte.id}/pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.data.startswith(b"%PDF"))

    def test_sauter_une_etape_est_refuse(self):
        d = Demande.query.filter_by(reference="NAI-2026-000218").one()
        agent = self.agent()
        agent.post(f"/agent/demandes/{d.id}/valider")                       # formalités non constatées
        db.session.expire_all()
        self.assertEqual(db.session.get(Demande, d.id).statut, StatutDemande.ENREGISTREE)

    def test_rg3_acces_aux_actes(self):
        from app.models import Acte
        acte_marie = Acte.query.filter_by(numero_acte="AN-1996-004512").one()
        acte_lea = Acte.query.filter_by(numero_acte="AN-2026-000184").one()
        self.assertEqual(self.citoyen().get(f"/actes/{acte_marie.id}").status_code, 200)
        self.assertEqual(self.citoyen().get(f"/actes/{acte_lea.id}").status_code, 200)   # parent
        autre = self.citoyen("CIT-77001")
        self.assertEqual(autre.get(f"/actes/{acte_marie.id}").status_code, 403)
        self.assertEqual(autre.get(f"/actes/{acte_lea.id}/pdf").status_code, 403)

    def test_historique_des_mariages_dans_les_actes(self):
        html = self.citoyen().get("/actes").get_data(as_text=True)
        self.assertIn("Dissous par divorce", html)

    def test_doublon_de_demande_refuse(self):
        c = self.citoyen()
        data = {"enfant_nom": "NGO BAYIHA", "enfant_prenoms": "Paul Étienne", "enfant_sexe": "M",
                "enfant_date": str(Personne.query.filter_by(prenoms="Paul Étienne").one().date_naissance),
                "enfant_heure": "06:45", "enfant_lieu": "Douala", "parent_moi": "1",
                "declarant_lien": "Mère", "centre": "Centre d'état civil de Douala 1er"}
        r = c.post("/demandes/naissance/nouvelle", data=data)
        self.assertIn("existe déjà", r.get_data(as_text=True))

    def test_creneau_complet_non_reservable(self):
        from app.models import Creneau
        complet = next(c for c in Creneau.query.all() if c.places_restantes == 0 and not c.est_passe)
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        r = self.citoyen().post("/rendez-vous/prendre", data={"demande_id": d.id, "creneau_id": complet.id},
                                follow_redirects=True)
        self.assertIn("plus disponible", r.get_data(as_text=True))

    def test_demande_d_un_autre_citoyen_inaccessible(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        self.assertEqual(self.citoyen("CIT-77001").get(f"/demandes/{d.id}").status_code, 404)

    def test_recherche_par_reference(self):
        html = self.agent().get("/agent/demandes?q=NAI-2026-000201").get_data(as_text=True)
        self.assertIn("NAI-2026-000201", html)
        self.assertNotIn("NAI-2026-000184", html)

    def test_pas_de_paiement(self):                                           # RG4
        html = self.citoyen().get("/accueil").get_data(as_text=True)
        self.assertIn("ne gère aucun paiement", html)


class TestSecurite(unittest.TestCase):
    def test_csrf_actif(self):
        app = creer_app_test(csrf=True)
        c = app.test_client()
        r = c.post("/connexion", data={"login": "CIT-48213", "mot_de_passe": "Citoyen@2026"})
        self.assertEqual(r.status_code, 400)
        html = c.get("/connexion").get_data(as_text=True)
        token = html.split('name="_csrf" value="')[1].split('"')[0]
        r = c.post("/connexion", data={"login": "CIT-48213", "mot_de_passe": "Citoyen@2026", "_csrf": token})
        self.assertEqual(r.status_code, 302)

    def test_deconnexion(self):
        app = creer_app_test()
        c = app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        c.post("/deconnexion")
        self.assertEqual(c.get("/accueil").status_code, 302)


if __name__ == "__main__":
    unittest.main()
