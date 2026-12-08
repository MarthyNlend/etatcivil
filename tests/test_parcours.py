"""Parcours jusqu'ici sans test : créneaux (F-07), annulation d'un rendez-vous (F-06), envoi simulé des
identifiants (F-01), compte désactivé en cours de session (F-02), plusieurs enfants pour un même parent
(F-03), taille des fichiers déposés (F-12), gestion des comptes agents (F-13) et lecture d'une notification."""
import io
import json
import os
import re
from datetime import date, time, timedelta
from html import unescape

from app.extensions import db
from app.models import (AgentEtatCivil, Citoyen, Creneau, Demande, DemandeNaissance, EntreeJournalAdmin,
                        EntreeJournalAgent, Justificatif, Mariage, Notification, Personne, RendezVous,
                        StatutDemande, StatutRdv, Utilisateur)
from tests.outils import connecter
from tests.test_regles import BaseTest


def lundi_dans(jours):
    """Lundi suivant la date du jour + `jours`, hors de la période des créneaux de démonstration."""
    d = date.today() + timedelta(days=jours)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def texte(reponse):
    """Contenu de la page, plus les messages de succès affichés en notification flottante (JSON échappé)."""
    html = unescape(reponse.get_data(as_text=True))
    bloc = re.search(r'<script type="application/json" id="messages-serveur">(.*?)</script>', html, re.S)
    if bloc:
        html += "\n".join(t["titre"] for t in json.loads(bloc.group(1))["toasts"])
    return html


# ----------------------------------------------------------------------------
# F-07 : ouverture, fermeture et capacité des créneaux (agent)
# ----------------------------------------------------------------------------
class TestCreneaux(BaseTest):
    def ouvrir(self, client=None, **champs):
        lundi = lundi_dans(70)
        donnees = {"date_debut": lundi.isoformat(), "date_fin": (lundi + timedelta(days=6)).isoformat(),
                   "heure_debut": "09:00", "heure_fin": "12:00", "pas": "60", "capacite": "4"}
        donnees.update(champs)
        return (client or self.agent()).post("/agent/creneaux/ouvrir", data=donnees, follow_redirects=True)

    def creneaux_de_la_semaine(self):
        lundi = lundi_dans(70)
        return Creneau.query.filter(Creneau.date >= lundi, Creneau.date <= lundi + timedelta(days=6)).all()

    def test_ouverture_sur_les_seuls_jours_ouvres(self):
        r = self.ouvrir()
        self.assertIn("15 créneau(x) ouvert(s)", texte(r))           # 5 jours ouvrés × 3 créneaux d'une heure
        creneaux = self.creneaux_de_la_semaine()
        self.assertEqual(len(creneaux), 15)
        self.assertTrue(all(c.date.weekday() < 5 for c in creneaux))
        self.assertTrue(all(c.capacite == 4 for c in creneaux))
        self.assertEqual({c.heure_debut for c in creneaux}, {time(9), time(10), time(11)})
        self.assertEqual(EntreeJournalAgent.query.filter_by(action="CRENEAUX_OUVERTS").count(), 1)

    def test_pas_de_doublon_a_la_seconde_ouverture(self):
        self.ouvrir()
        r = self.ouvrir()
        self.assertIn("0 créneau(x) ouvert(s)", texte(r))
        self.assertEqual(len(self.creneaux_de_la_semaine()), 15)

    def test_parametres_invalides(self):
        lundi = lundi_dans(70)
        cas = [
            ({"date_fin": (lundi - timedelta(days=1)).isoformat()}, "période doit être valide"),
            ({"date_fin": (lundi + timedelta(days=120)).isoformat()}, "ne pas dépasser 3 mois"),
            ({"heure_fin": "08:00"}, "heure de fin doit être postérieure"),
            ({"capacite": "25"}, "capacité (1 à 20) invalide"),
            ({"pas": "5"}, "Durée de créneau"),
            ({"heure_debut": ""}, "Renseignez les dates et les heures"),
        ]
        for champs, message in cas:
            self.assertIn(message, texte(self.ouvrir(**champs)), champs)
        self.assertEqual(self.creneaux_de_la_semaine(), [])

    def test_fermeture_et_reouverture(self):
        self.ouvrir()
        c = self.creneaux_de_la_semaine()[0]
        a = self.agent()
        a.post(f"/agent/creneaux/{c.id}/basculer")
        db.session.expire_all()
        self.assertTrue(db.session.get(Creneau, c.id).ferme)
        self.assertFalse(db.session.get(Creneau, c.id).est_disponible())
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        r = self.citoyen().post("/rendez-vous/prendre", data={"demande_id": d.id, "creneau_id": c.id},
                                follow_redirects=True)
        self.assertIn("plus disponible", texte(r))                      # aucune réservation sur un créneau fermé
        a.post(f"/agent/creneaux/{c.id}/basculer")
        db.session.expire_all()
        self.assertTrue(db.session.get(Creneau, c.id).est_disponible())
        actions = [e.action for e in EntreeJournalAgent.query.all()]
        self.assertIn("CRENEAU_FERME", actions)
        self.assertIn("CRENEAU_ROUVERT", actions)

    def test_capacite_bornee_par_les_reservations(self):
        self.ouvrir(capacite="1")
        c = self.creneaux_de_la_semaine()[0]
        a = self.agent()
        a.post(f"/agent/creneaux/{c.id}/capacite", data={"delta": "1"})
        db.session.expire_all()
        self.assertEqual(db.session.get(Creneau, c.id).capacite, 2)
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        self.citoyen().post("/rendez-vous/prendre", data={"demande_id": d.id, "creneau_id": c.id})
        a.post(f"/agent/creneaux/{c.id}/capacite", data={"delta": "-1"})
        a.post(f"/agent/creneaux/{c.id}/capacite", data={"delta": "-1"})      # refusé : 1 réservation
        db.session.expire_all()
        self.assertEqual(db.session.get(Creneau, c.id).capacite, 1)
        c = db.session.get(Creneau, c.id)
        c.capacite = 20
        db.session.commit()
        a.post(f"/agent/creneaux/{c.id}/capacite", data={"delta": "1"})       # refusé : 20 au plus
        db.session.expire_all()
        self.assertEqual(db.session.get(Creneau, c.id).capacite, 20)

    def test_reserve_aux_agents(self):
        r = self.ouvrir(client=self.citoyen())
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.citoyen().post("/agent/creneaux/1/basculer").status_code, 403)
        self.assertEqual(self.agent().post("/agent/creneaux/999999/basculer").status_code, 404)

    def test_presence_constatee(self):
        rdv = RendezVous.query.filter(RendezVous.statut == StatutRdv.CONFIRME).first()
        self.agent().post(f"/agent/rdv/{rdv.id}/honorer")
        db.session.expire_all()
        self.assertEqual(db.session.get(RendezVous, rdv.id).statut, StatutRdv.HONORE)
        self.assertEqual(EntreeJournalAgent.query.filter_by(action="RDV_HONORE").count(), 1)


# ----------------------------------------------------------------------------
# F-06 : prise et annulation d'un rendez-vous (citoyen)
# ----------------------------------------------------------------------------
class TestAnnulationRendezVous(BaseTest):
    def setUp(self):
        super().setUp()
        self.demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        self.creneaux = [c for c in Creneau.query.order_by(Creneau.date, Creneau.heure_debut) if c.est_disponible()]

    def prendre(self, client, creneau):
        return client.post("/rendez-vous/prendre", data={"demande_id": self.demande.id, "creneau_id": creneau.id})

    def test_annulation_libere_la_place_et_remet_la_demande_a_l_etat_enregistre(self):
        c = self.citoyen()
        creneau = self.creneaux[0]
        restantes = creneau.places_restantes
        self.prendre(c, creneau)
        db.session.expire_all()
        rdv = RendezVous.query.filter_by(demande_id=self.demande.id, statut=StatutRdv.CONFIRME).one()
        self.assertEqual(db.session.get(Demande, self.demande.id).statut, StatutDemande.RDV_PRIS)
        self.assertEqual(db.session.get(Creneau, creneau.id).places_restantes, restantes - 1)
        r = c.post(f"/rendez-vous/{rdv.id}/annuler")
        self.assertEqual(r.status_code, 302)
        db.session.expire_all()
        self.assertEqual(db.session.get(RendezVous, rdv.id).statut, StatutRdv.ANNULE)
        self.assertEqual(db.session.get(Demande, self.demande.id).statut, StatutDemande.ENREGISTREE)
        self.assertEqual(db.session.get(Creneau, creneau.id).places_restantes, restantes)
        self.assertEqual(Notification.query.filter_by(destinataire_id=self.demande.citoyen_id,
                                                      titre="Rendez-vous annulé").count(), 1)

    def test_un_nouveau_rendez_vous_remplace_l_ancien(self):
        c = self.citoyen()
        self.prendre(c, self.creneaux[0])
        self.prendre(c, self.creneaux[1])
        db.session.expire_all()
        statuts = {r.creneau_id: r.statut for r in RendezVous.query.filter_by(demande_id=self.demande.id)}
        self.assertEqual(statuts[self.creneaux[0].id], StatutRdv.ANNULE)
        self.assertEqual(statuts[self.creneaux[1].id], StatutRdv.CONFIRME)

    def test_annulation_reservee_au_demandeur_et_non_rejouable(self):
        c = self.citoyen()
        self.prendre(c, self.creneaux[0])
        db.session.expire_all()
        rdv = RendezVous.query.filter_by(demande_id=self.demande.id, statut=StatutRdv.CONFIRME).one()
        self.assertEqual(self.citoyen("CIT-77001").post(f"/rendez-vous/{rdv.id}/annuler").status_code, 404)
        self.assertEqual(c.post(f"/rendez-vous/{rdv.id}/annuler").status_code, 302)
        self.assertEqual(c.post(f"/rendez-vous/{rdv.id}/annuler").status_code, 404)     # déjà annulé

    def test_pas_de_rendez_vous_pour_une_demande_terminee(self):
        terminee = Demande.query.filter_by(reference="NAI-2026-000184").one()        # acte disponible
        r = self.citoyen().get(f"/rendez-vous/prendre?demande={terminee.id}", follow_redirects=True)
        self.assertIn("ne peut plus être pris", texte(r))


# ----------------------------------------------------------------------------
# F-01 : identifiants générés et transmis par message (boîte d'envoi simulée)
# ----------------------------------------------------------------------------
class TestEnvoiDesIdentifiants(BaseTest):
    INSCRIPTION = {"nom": "TCHOUA", "prenoms": "Bernadette", "sexe": "F", "date_naissance": "1990-04-02",
                   "lieu_naissance": "Bafoussam", "cni": "998877665", "email": "bernadette@mail.cm"}

    def messages(self):
        dossier = self.app.config["OUTBOX_DIR"]
        if not os.path.isdir(dossier):
            return []
        return [open(os.path.join(dossier, n), encoding="utf-8").read() for n in sorted(os.listdir(dossier))]

    def test_le_message_contient_les_identifiants_qui_permettent_de_se_connecter(self):
        html = texte(self.app.test_client().post("/inscription", data=self.INSCRIPTION))
        login = re.search(r"CIT-\d{5}", html).group(0)
        messages = self.messages()
        self.assertEqual(len(messages), 1)
        message = messages[0]
        self.assertIn("À : bernadette@mail.cm", message)
        self.assertIn(f"Identifiant : {login}", message)
        mot_de_passe = re.search(r"Mot de passe : (\S+)", message).group(1)
        self.assertIn(mot_de_passe, html)                                # identique à celui affiché
        self.assertGreaterEqual(len(mot_de_passe), 10)
        r = connecter(self.app.test_client(), login, mot_de_passe)
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(Citoyen.query.filter_by(login=login).one().mot_de_passe_hash, mot_de_passe)

    def test_aucun_message_si_l_inscription_echoue(self):
        self.app.test_client().post("/inscription", data={**self.INSCRIPTION, "email": "invalide"})
        self.assertEqual(self.messages(), [])


# ----------------------------------------------------------------------------
# F-02 : compte désactivé pendant une session ouverte
# ----------------------------------------------------------------------------
class TestCompteDesactiveEnCoursDeSession(BaseTest):
    def test_le_citoyen_perd_immediatement_l_acces(self):
        c = self.citoyen()
        self.assertEqual(c.get("/accueil").status_code, 200)
        Citoyen.query.filter_by(login="CIT-48213").one().desactiver()
        db.session.commit()
        r = c.get("/accueil")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/connexion", r.headers["Location"])
        avant = Demande.query.count()
        from tests.test_regles import KEVIN, ROSE, donnees_mariage
        r = c.post("/demandes/mariage/nouvelle", data=donnees_mariage(KEVIN, ROSE))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Demande.query.count(), avant)                  # aucun dépôt possible

    def test_un_agent_desactive_par_l_administrateur_perd_l_acces(self):
        agent = self.agent("AGT-2057")
        self.assertEqual(agent.get("/agent/").status_code, 200)
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        self.client("ADM-0001", "Admin@2026").post(f"/admin/agents/{nadine.id}/statut")
        db.session.expire_all()
        self.assertFalse(db.session.get(AgentEtatCivil, nadine.id).est_actif)
        self.assertEqual(agent.get("/agent/").status_code, 302)
        self.assertIn("inactif", texte(connecter(self.app.test_client(), "AGT-2057", "Agent@2026")))
        self.client("ADM-0001", "Admin@2026").post(f"/admin/agents/{nadine.id}/statut")      # réactivation
        db.session.expire_all()
        self.assertTrue(db.session.get(AgentEtatCivil, nadine.id).est_actif)
        actions = [e.action for e in EntreeJournalAdmin.query.all()]
        self.assertIn("COMPTE_AGENT_DESACTIVE", actions)
        self.assertIn("COMPTE_AGENT_ACTIVE", actions)


# ----------------------------------------------------------------------------
# F-03 : plusieurs enfants pour un même parent
# ----------------------------------------------------------------------------
class TestPlusieursEnfants(BaseTest):
    def declarer(self, client, prenoms, jours):
        return client.post("/demandes/naissance/nouvelle", data={
            "enfant_nom": "NGO BAYIHA", "enfant_prenoms": prenoms, "enfant_sexe": "F",
            "enfant_date": (date.today() - timedelta(days=jours)).isoformat(), "enfant_heure": "10:15",
            "enfant_lieu": "Douala", "parent_moi": "1", "declarant_lien": "Mère",
            "centre": "Centre d'état civil de Douala 1er"})

    def test_deux_nouveaux_enfants_pour_la_meme_mere(self):
        c = self.citoyen()
        marie = Citoyen.query.filter_by(login="CIT-48213").one().personne
        avant = len(marie.enfants)
        self.declarer(c, "Ruth", 3)
        self.declarer(c, "Esther", 3)                                     # jumelles : même date, autres prénoms
        db.session.expire_all()
        enfants = {e.prenoms for e in db.session.get(Personne, marie.id).enfants}
        self.assertEqual(len(enfants), avant + 2)
        self.assertTrue({"Ruth", "Esther", "Léa"} <= enfants)
        references = [d.reference for d in DemandeNaissance.query.join(Personne, DemandeNaissance.enfant)
                      .filter(Personne.prenoms.in_(["Ruth", "Esther"]))]
        self.assertEqual(len(set(references)), 2)                         # une référence unique par enfant (RG2)


# ----------------------------------------------------------------------------
# F-12 : taille maximale des fichiers déposés
# ----------------------------------------------------------------------------
class TestTailleDesFichiers(BaseTest):
    def deposer(self, taille):
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        contenu = b"%PDF-1.4\n" + b"0" * (taille - 9)
        r = self.citoyen("CIT-30571").post("/justificatifs", content_type="multipart/form-data", data={
            "mariage_id": str(m.id), "type": "DIVORCE", "date_evenement": date.today().isoformat(),
            "reference_piece": "TGI-2", "fichier": (io.BytesIO(contenu), "jugement.pdf")})
        return r, Justificatif.query.filter_by(mariage_id=m.id).count()

    def test_exactement_5_mo_accepte(self):
        _, n = self.deposer(5 * 1024 * 1024)
        self.assertEqual(n, 1)

    def test_au_dela_de_5_mo_refuse_par_le_controle_metier(self):
        r, n = self.deposer(5 * 1024 * 1024 + 1)
        self.assertIn("taille maximale de 5 Mo", texte(r))
        self.assertEqual(n, 0)

    def test_requete_demesuree_refusee_par_le_serveur(self):
        r, n = self.deposer(7 * 1024 * 1024)                              # au-delà de MAX_CONTENT_LENGTH
        self.assertEqual(r.status_code, 413)
        self.assertIn("Fichier trop volumineux", texte(r))
        self.assertEqual(n, 0)


# ----------------------------------------------------------------------------
# F-13 : comptes agents créés et réinitialisés par le super administrateur
# ----------------------------------------------------------------------------
class TestComptesAgents(BaseTest):
    def admin(self):
        return self.client("ADM-0001", "Admin@2026")

    def identifiants(self, reponse):
        self.assertEqual(reponse.status_code, 200)               # après redirection (follow_redirects)
        html = texte(reponse)
        codes = re.findall(r"<code>([^<]+)</code>", html)
        return codes[0], codes[1]

    def test_creation_d_un_agent(self):
        avant = EntreeJournalAdmin.query.filter_by(action="COMPTE_AGENT_CREE").count()
        login, mot_de_passe = self.identifiants(
            self.admin().post("/admin/agents/nouveau", data={"nom": "mbarga", "prenoms": "Yves"},
                             follow_redirects=True))
        agent = AgentEtatCivil.query.filter_by(login=login).one()
        self.assertEqual(agent.nom, "MBARGA")
        self.assertTrue(agent.matricule.startswith("MAT-DLA-"))
        self.assertFalse(agent.a_permission("VALIDER_JUSTIFICATIF"))        # aucune permission par défaut
        self.assertEqual(connecter(self.app.test_client(), login, mot_de_passe).status_code, 302)
        self.assertEqual(EntreeJournalAdmin.query.filter_by(action="COMPTE_AGENT_CREE").count(), avant + 1)

    def test_creation_incomplete_refusee(self):
        avant = AgentEtatCivil.query.count()
        r = self.admin().post("/admin/agents/nouveau", data={"nom": "", "prenoms": "Yves"}, follow_redirects=True)
        self.assertIn("Indiquez le nom et les prénoms", texte(r))
        self.assertEqual(AgentEtatCivil.query.count(), avant)

    def test_matricules_distincts(self):
        a = self.admin()
        for prenoms in ("Un", "Deux"):
            a.post("/admin/agents/nouveau", data={"nom": "TEST", "prenoms": prenoms})
        matricules = [x.matricule for x in AgentEtatCivil.query.all()]
        self.assertEqual(len(matricules), len(set(matricules)))

    def test_reinitialisation_du_mot_de_passe(self):
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        _, nouveau = self.identifiants(self.admin().post(f"/admin/agents/{nadine.id}/mot-de-passe",
                                                       follow_redirects=True))
        self.assertIn("incorrect", texte(connecter(self.app.test_client(), "AGT-2057", "Agent@2026")))
        self.assertEqual(connecter(self.app.test_client(), "AGT-2057", nouveau).status_code, 302)
        self.assertEqual(EntreeJournalAdmin.query.filter_by(action="MOT_DE_PASSE_REINITIALISE").count(), 1)

    def test_reserve_au_super_administrateur(self):
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        for c in (self.agent(), self.citoyen()):
            self.assertEqual(c.post("/admin/agents/nouveau", data={"nom": "X", "prenoms": "Y"}).status_code, 403)
            self.assertEqual(c.post(f"/admin/agents/{nadine.id}/mot-de-passe").status_code, 403)


# ----------------------------------------------------------------------------
# Lecture d'une notification : marquée lue, redirection interne uniquement
# ----------------------------------------------------------------------------
class TestLectureNotification(BaseTest):
    def creer(self, lien):
        moi = Utilisateur.query.filter_by(login="CIT-48213").one()
        n = Notification(destinataire=moi, titre="Essai", message="m", niveau="INFO", lien=lien)
        db.session.add(n)
        db.session.commit()
        return n.id

    def test_lecture_puis_redirection_vers_le_lien(self):
        nid = self.creer("/actes")
        r = self.citoyen().post(f"/notifications/{nid}/lire")
        self.assertTrue(r.headers["Location"].endswith("/actes"))
        db.session.expire_all()
        self.assertTrue(db.session.get(Notification, nid).lue)

    def test_lien_externe_ignore(self):
        nid = self.creer("//site-malveillant.example")
        r = self.citoyen().post(f"/notifications/{nid}/lire")
        self.assertTrue(r.headers["Location"].endswith("/notifications"))


# ----------------------------------------------------------------------------
# Rejet motivé d'une demande par un agent
# ----------------------------------------------------------------------------
class TestRejetDemande(BaseTest):
    def demande_avec_rdv(self):
        return next(d for d in Demande.query.all() if d.rdv_actif is not None and not d.est_terminee
                    and d.statut != StatutDemande.VALIDEE)

    def test_rejet_motive_annule_le_rendez_vous_et_informe_le_citoyen(self):
        d = self.demande_avec_rdv()
        rdv_id = d.rdv_actif.id
        self.agent().post(f"/agent/demandes/{d.id}/rejeter", data={"motif": "  Acte de naissance du père illisible  "})
        db.session.expire_all()
        d = db.session.get(Demande, d.id)
        self.assertEqual(d.statut, StatutDemande.REJETEE)
        self.assertEqual(d.motif_rejet, "Acte de naissance du père illisible")
        self.assertEqual(db.session.get(RendezVous, rdv_id).statut, StatutRdv.ANNULE)
        self.assertEqual(EntreeJournalAgent.query.filter(EntreeJournalAgent.action == "DOSSIER_REJETE",
                                                         EntreeJournalAgent.details.contains(d.reference)).count(), 1)
        self.assertEqual(Notification.query.filter_by(destinataire_id=d.citoyen_id, titre="Demande rejetée").count(), 1)
        c = self.app.test_client()
        connecter(c, d.citoyen.login, "Citoyen@2026")
        self.assertIn("Acte de naissance du père illisible", texte(c.get(f"/demandes/{d.id}")))

    def test_motif_obligatoire(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        avant = d.statut
        r = self.agent().post(f"/agent/demandes/{d.id}/rejeter", data={"motif": "   "}, follow_redirects=True)
        self.assertIn("motif du rejet est obligatoire", texte(r))
        db.session.expire_all()
        self.assertEqual(db.session.get(Demande, d.id).statut, avant)

    def test_une_demande_validee_ou_terminee_ne_peut_plus_etre_rejetee(self):
        for statut in (StatutDemande.VALIDEE, StatutDemande.ACTE_DISPONIBLE):
            d = Demande.query.filter_by(statut=statut).first()
            r = self.agent().post(f"/agent/demandes/{d.id}/rejeter", data={"motif": "Erreur"}, follow_redirects=True)
            self.assertIn("ne peut plus être rejetée", texte(r))
            db.session.expire_all()
            self.assertEqual(db.session.get(Demande, d.id).statut, statut)

    def test_reserve_aux_agents(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        self.assertEqual(self.citoyen().post(f"/agent/demandes/{d.id}/rejeter", data={"motif": "x"}).status_code, 403)
