"""Contrat des routes : codes de retour attendus par le cahier des charges V2.1 (section 3.6).

Une classe par ligne du tableau, dans le même ordre."""
import io
from datetime import date, timedelta
from html import unescape

from app.extensions import db
from app.models import (Acte, AgentEtatCivil, Demande, EntreeJournalAgent, Justificatif, Mariage,
                        StatutDemande, StatutJustificatif)
from tests.outils import connecter
from tests.test_regles import KEVIN, ROSE, BaseTest, donnees_mariage


class TestConnexion(BaseTest):                                    # Public : 200, 302, 401
    def test_formulaire(self):
        self.assertEqual(self.app.test_client().get("/connexion").status_code, 200)

    def test_identifiants_valides(self):
        self.assertEqual(connecter(self.app.test_client(), "CIT-48213", "Citoyen@2026").status_code, 302)

    def test_identifiants_invalides(self):
        for login, mdp in (("CIT-48213", "faux"), ("CIT-00000", "Citoyen@2026"), ("", "")):
            r = connecter(self.app.test_client(), login, mdp)
            self.assertEqual(r.status_code, 401, login)
            self.assertIn("incorrect", unescape(r.get_data(as_text=True)))

    def test_compte_inactif(self):
        from app.models import Citoyen
        Citoyen.query.filter_by(login="CIT-48213").one().desactiver()
        db.session.commit()
        r = connecter(self.app.test_client(), "CIT-48213", "Citoyen@2026")
        self.assertEqual(r.status_code, 401)
        self.assertIn("inactif", r.get_data(as_text=True))

    def test_deconnexion(self):
        c = self.citoyen()
        self.assertEqual(c.post("/deconnexion").status_code, 302)
        self.assertEqual(c.get("/accueil").status_code, 302)


class TestDepotDemande(BaseTest):                                  # Citoyen : 302, 200 avec erreurs, 403
    def test_depot_valide(self):
        r = self.citoyen("CIT-77001").post("/demandes/mariage/nouvelle", data=donnees_mariage(KEVIN, ROSE))
        self.assertEqual(r.status_code, 302)

    def test_erreurs_de_saisie(self):
        r = self.citoyen().post("/demandes/naissance/nouvelle", data={"enfant_nom": "", "parent_moi": "1"})
        self.assertEqual(r.status_code, 200)

    def test_reserve_au_citoyen(self):
        for c in (self.agent(), self.client("ADM-0001", "Admin@2026")):
            self.assertEqual(c.post("/demandes/naissance/nouvelle", data={}).status_code, 403)


class TestConsultationActe(BaseTest):                              # Citoyen concerné, agent : 200, 403, 404
    def acte(self, numero="AN-1996-004512"):                      # acte de naissance de Marie (CIT-48213)
        return Acte.query.filter_by(numero_acte=numero).one()

    def test_citoyen_concerne(self):
        a = self.acte()
        self.assertEqual(self.citoyen().get(f"/actes/{a.id}").status_code, 200)

    def test_autre_citoyen(self):
        r = self.citoyen("CIT-77001").get(f"/actes/{self.acte().id}")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Accès refusé", r.get_data(as_text=True))

    def test_acte_inexistant(self):
        self.assertEqual(self.citoyen().get("/actes/999999").status_code, 404)
        self.assertEqual(self.agent().get("/actes/999999").status_code, 404)

    def test_agent(self):
        a = self.acte()
        r = self.agent().get(f"/actes/{a.id}")
        self.assertEqual(r.status_code, 200)
        self.assertIn(a.numero_acte, r.get_data(as_text=True))

    def test_agent_acte_valide_pas_encore_disponible(self):
        """L'agent relit l'acte établi avant de le rendre disponible ; le citoyen, lui, ne le voit pas encore."""
        d = Demande.query.filter_by(statut=StatutDemande.VALIDEE).first()
        self.assertEqual(self.agent().get(f"/actes/{d.acte.id}").status_code, 200)
        c = self.app.test_client()
        connecter(c, d.citoyen.login, "Citoyen@2026")
        self.assertEqual(c.get(f"/actes/{d.acte.id}").status_code, 404)

    def test_consultation_par_un_agent_journalisee(self):
        a = self.acte()
        agent = self.agent()
        agent.get(f"/actes/{a.id}")
        agent.get(f"/actes/{a.id}/pdf")
        actions = [(e.action, e.details) for e in EntreeJournalAgent.query.filter(
            EntreeJournalAgent.action.in_(["ACTE_CONSULTE", "ACTE_TELECHARGE"]))]
        self.assertIn(("ACTE_CONSULTE", a.numero_acte), actions)
        self.assertIn(("ACTE_TELECHARGE", a.numero_acte), actions)

    def test_consultation_par_un_citoyen_non_journalisee(self):
        avant = EntreeJournalAgent.query.count()
        self.citoyen().get(f"/actes/{self.acte().id}")
        self.assertEqual(EntreeJournalAgent.query.count(), avant)

    def test_super_administrateur_sans_acces(self):
        self.assertEqual(self.client("ADM-0001", "Admin@2026").get(f"/actes/{self.acte().id}").status_code, 403)

    def test_lien_depuis_le_dossier_de_l_agent(self):
        d = Demande.query.filter_by(reference="NAI-2026-000184").one()
        html = self.agent().get(f"/agent/demandes/{d.id}").get_data(as_text=True)
        self.assertIn(f'href="/actes/{d.acte.id}"', html)
        self.assertIn(f'href="/actes/{d.acte.id}/pdf"', html)


class TestTelechargementPdf(BaseTest):                            # mêmes droits, réponse PDF
    def test_pdf(self):
        a = Acte.query.filter_by(numero_acte="AN-1996-004512").one()
        for c in (self.citoyen(), self.agent()):
            r = c.get(f"/actes/{a.id}/pdf")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.mimetype, "application/pdf")
        self.assertEqual(self.citoyen("CIT-77001").get(f"/actes/{a.id}/pdf").status_code, 403)
        self.assertEqual(self.citoyen().get("/actes/999999/pdf").status_code, 404)


class TestDepotJustificatif(BaseTest):                             # Citoyen : 302, 400 (fichier), 403
    def deposer(self, client=None, numero="AM-2015-000832", contenu=b"%PDF-1.4 test", nom="jugement.pdf", **champs):
        m = Mariage.query.filter_by(numero=numero).one()
        data = {"mariage_id": str(m.id), "type": "DIVORCE", "date_evenement": date.today().isoformat(),
                "reference_piece": "TGI-3", "fichier": (io.BytesIO(contenu), nom)}
        data.update(champs)
        c = client or self.citoyen("CIT-30571")
        return c.post("/justificatifs", content_type="multipart/form-data", data=data)

    def test_depot_valide(self):
        self.assertEqual(self.deposer().status_code, 302)

    def test_fichier_non_conforme(self):
        for contenu, nom, message in ((b"MZ exe", "virus.exe", "Format non autorisé"),
                                      (b"pas un pdf", "faux.pdf", "ne correspond pas"),
                                      (b"%PDF" + b"0" * (5 * 1024 * 1024), "gros.pdf", "5 Mo"),
                                      (None, "", "Joignez le document")):
            r = self.deposer(contenu=contenu or b"", nom=nom)
            self.assertEqual(r.status_code, 400, nom)
            self.assertIn(message, unescape(r.get_data(as_text=True)), nom)
        self.assertEqual(Justificatif.query.join(Mariage).filter(Mariage.numero == "AM-2015-000832").count(), 0)

    def test_meme_code_sur_l_ancienne_adresse(self):
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        r = self.citoyen("CIT-30571").post("/profil/situation", content_type="multipart/form-data", data={
            "mariage_id": str(m.id), "type": "DIVORCE", "date_evenement": date.today().isoformat(),
            "fichier": (io.BytesIO(b"pas un pdf"), "faux.pdf")})
        self.assertEqual(r.status_code, 400)

    def test_mariage_d_un_tiers(self):
        r = self.deposer(client=self.citoyen("CIT-77001"))
        self.assertEqual(r.status_code, 403)
        self.assertIn("Mariage introuvable", r.get_data(as_text=True))
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        r = self.deposer(client=self.citoyen("CIT-77001"), mariage_id="999999")
        self.assertEqual(r.status_code, 403)                     # même réponse : aucune énumération
        self.assertEqual(Justificatif.query.filter_by(mariage_id=m.id).count(), 0)

    def test_autre_erreur_de_saisie(self):
        demain = (date.today() + timedelta(days=1)).isoformat()
        self.assertEqual(self.deposer(date_evenement=demain).status_code, 200)

    def test_reserve_au_citoyen(self):
        self.assertEqual(self.deposer(client=self.agent()).status_code, 403)


class TestValidationDossier(BaseTest):                             # Agent : 302, 403, 404
    def test_validation_et_mise_a_disposition(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        a = self.agent()
        self.assertEqual(a.post(f"/agent/demandes/{d.id}/formalites", data={"formalites_ok": "on"}).status_code, 302)
        self.assertEqual(a.post(f"/agent/demandes/{d.id}/valider").status_code, 302)
        self.assertEqual(a.post(f"/agent/demandes/{d.id}/disponible").status_code, 302)
        db.session.expire_all()
        self.assertEqual(db.session.get(Demande, d.id).statut, StatutDemande.ACTE_DISPONIBLE)

    def test_demande_inexistante(self):
        for action in ("valider", "disponible"):
            self.assertEqual(self.agent().post(f"/agent/demandes/999999/{action}").status_code, 404)

    def test_reserve_aux_agents(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        for c in (self.citoyen(), self.client("ADM-0001", "Admin@2026")):
            for action in ("valider", "disponible"):
                self.assertEqual(c.post(f"/agent/demandes/{d.id}/{action}").status_code, 403)


class TestTraitementJustificatif(BaseTest):                        # Agent autorisé : 302, 403 (RG11), 404
    def justificatif(self):
        return Justificatif.query.filter_by(statut=StatutJustificatif.EN_ATTENTE).first()

    def test_agent_autorise(self):
        j = self.justificatif()
        r = self.agent("AGT-2041").post(f"/agent/justificatifs/{j.id}/traiter",
                                        data={"decision": "rejeter", "motif": "Illisible"})
        self.assertEqual(r.status_code, 302)

    def test_agent_sans_permission(self):
        j = self.justificatif()
        for decision in ({"decision": "valider", "original_verifie": "1"}, {"decision": "rejeter", "motif": "x"}):
            r = self.agent("AGT-2057").post(f"/agent/justificatifs/{j.id}/traiter", data=decision)
            self.assertEqual(r.status_code, 403, decision)
            self.assertIn("permission", unescape(r.get_data(as_text=True)))
        db.session.expire_all()
        self.assertEqual(db.session.get(Justificatif, j.id).statut, StatutJustificatif.EN_ATTENTE)

    def test_justificatif_inexistant(self):
        self.assertEqual(self.agent().post("/agent/justificatifs/999999/traiter",
                                           data={"decision": "rejeter", "motif": "x"}).status_code, 404)

    def test_reserve_aux_agents(self):
        j = self.justificatif()
        self.assertEqual(self.citoyen().post(f"/agent/justificatifs/{j.id}/traiter",
                                             data={"decision": "rejeter", "motif": "x"}).status_code, 403)


class TestAdministrationDesAgents(BaseTest):                       # Super administrateur : 302, 403
    def admin(self):
        return self.client("ADM-0001", "Admin@2026")

    def test_creation_redirige_vers_les_identifiants_affiches_une_seule_fois(self):
        a = self.admin()
        r = a.post("/admin/agents/nouveau", data={"nom": "Ewodo", "prenoms": "Claire"})
        self.assertEqual(r.status_code, 302)
        page = a.get(r.headers["Location"])
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("no-store", page.headers.get("Cache-Control", ""))
        agent = AgentEtatCivil.query.filter_by(nom="EWODO").one()
        self.assertIn(agent.login, html)
        r2 = a.get(r.headers["Location"])                         # mot de passe jamais réaffiché
        self.assertEqual(r2.status_code, 302)

    def test_attribution_d_une_permission(self):
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        r = self.admin().post(f"/admin/agents/{nadine.id}/permissions", data={"permissions": "VALIDER_JUSTIFICATIF"})
        self.assertEqual(r.status_code, 302)
        db.session.expire_all()
        self.assertTrue(db.session.get(AgentEtatCivil, nadine.id).a_permission("VALIDER_JUSTIFICATIF"))

    def test_reserve_au_super_administrateur(self):
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        for c in (self.agent(), self.citoyen()):
            self.assertEqual(c.post("/admin/agents/nouveau", data={"nom": "X", "prenoms": "Y"}).status_code, 403)
            self.assertEqual(c.post(f"/admin/agents/{nadine.id}/permissions", data={}).status_code, 403)
            self.assertEqual(c.get("/admin/agents/identifiants").status_code, 403)


class TestJournaux(BaseTest):                                       # Super administrateur : 200, 403
    def test_acces(self):
        for url in ("/admin/journal-agents", "/admin/journal-admin"):
            self.assertEqual(self.admin_client().get(url).status_code, 200)
            self.assertEqual(self.agent().get(url).status_code, 403)
            self.assertEqual(self.citoyen().get(url).status_code, 403)

    def admin_client(self):
        return self.client("ADM-0001", "Admin@2026")


class TestVerificationPublique(BaseTest):                          # Public : 200 (trois verdicts), 404
    def test_codes(self):
        a = Acte.query.filter_by(numero_acte="AN-2026-000184").one()
        c = self.app.test_client()
        self.assertEqual(c.get(f"/verification/{a.numero_acte}/{a.jeton_verification}").status_code, 200)
        self.assertEqual(c.get(f"/verification/{a.numero_acte}/{a.jeton_verification}?e={'0' * 64}").status_code, 200)
        self.assertEqual(c.get(f"/verification/{a.numero_acte}/{'x' * 16}").status_code, 404)
