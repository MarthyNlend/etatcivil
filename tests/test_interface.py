"""Interface transposée de la version Django (maquettes Claude Design) : écrans, navigation,
centre de notifications et règles d'adaptation aux écrans."""
import io
import re
from html import unescape
import unittest
from datetime import date
from pathlib import Path

from app.extensions import db
from app.models import AgentEtatCivil, Citoyen, Demande, DemandeNaissance, Mariage, Notification
from app.services import rendre_disponible, valider_dossier, verifier_formalites
from tests.test_regles import BaseTest

GABARITS = Path(__file__).resolve().parent.parent / "app" / "templates"


class TestEcrans(BaseTest):
    """Chaque écran s'affiche pour son rôle, dans la coquille commune."""

    def verifier(self, client, urls):
        for url in urls:
            r = client.get(url)
            self.assertEqual(r.status_code, 200, url)
            html = r.get_data(as_text=True)
            self.assertIn('class="app', html, url)                 # coquille commune
            self.assertIn('id="i-accueil"', html, url)             # planche d'icônes (source du script)
            self.assertIn('class="symbole symbole-couleur"', html, url)   # logo de la navigation
            self.assertIn('name="viewport"', html, url)

    def test_ecrans_citoyen(self):
        c = self.citoyen()
        demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        acte = DemandeNaissance.query.filter_by(reference="NAI-2026-000184").one().acte
        self.verifier(c, ["/accueil", "/demandes", f"/demandes/{demande.id}", "/demandes/nouvelle",
                          "/demandes/naissance/nouvelle", "/demandes/mariage/nouvelle", "/rendez-vous",
                          f"/rendez-vous/prendre?demande={demande.id}", "/actes", "/actes?onglet=enfants",
                          f"/actes/{acte.id}", "/profil", "/profil/situation", "/justificatifs", "/notifications"])

    def test_ecrans_agent(self):
        a = self.agent()
        demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        self.verifier(a, ["/agent/", "/agent/demandes", f"/agent/demandes?sel={demande.id}",
                          f"/agent/demandes/{demande.id}", "/agent/rendez-vous", "/agent/dissolutions",
                          "/agent/rattachements", "/notifications"])

    def test_ecrans_super_administrateur(self):
        s = self.client("ADM-0001", "Admin@2026")
        agent = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        self.verifier(s, ["/admin/", "/admin/agents", f"/admin/agents/{agent.id}/permissions",
                          "/admin/journal-agents", "/admin/journal-admin", "/notifications"])

    def test_ecrans_publics(self):
        c = self.app.test_client()
        for url in ("/connexion", "/inscription"):
            html = c.get(url).get_data(as_text=True)
            self.assertIn('class="split"', html, url)
            self.assertIn("Plus Jakarta Sans", self.app.test_client().get("/static/css/app.css").get_data(as_text=True))

    def test_choix_du_type_de_demande(self):
        html = self.citoyen().get("/demandes/nouvelle").get_data(as_text=True)
        self.assertIn("/demandes/naissance/nouvelle", html)
        self.assertIn("/demandes/mariage/nouvelle", html)

    def test_page_permissions_d_un_agent(self):
        s = self.client("ADM-0001", "Admin@2026")
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        html = s.get(f"/admin/agents/{nadine.id}/permissions").get_data(as_text=True)
        self.assertIn("VALIDER_JUSTIFICATIF", html)
        self.assertIn(nadine.nom_complet, html)

    def test_liste_et_detail_des_demandes_de_l_agent(self):
        demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        html = self.agent().get(f"/agent/demandes?sel={demande.id}").get_data(as_text=True)
        self.assertIn('aria-selected="true"', html)
        modale = re.search(r'<dialog class="modale modale-detail"[^>]*>(.*?)</dialog>', html, re.S)
        self.assertIsNotNone(modale)                                # détail en modale flottante
        self.assertIn('aria-labelledby="t-sel"', html)
        self.assertIn("data-fermer-modale", modale.group(1))
        self.assertIn(f"/agent/demandes/{demande.id}/formalites", modale.group(1))
        self.assertIn('data-url-fermeture="/agent/demandes"', html)
        self.assertNotIn("panneau-detail", html)
        self.assertNotIn("<dialog", self.agent().get("/agent/demandes").get_data(as_text=True))

    def test_erreur_d_une_action_affichee_dans_la_modale(self):
        demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        r = self.agent().post(f"/agent/demandes/{demande.id}/rejeter",
                              data={"motif": " ", "retour": f"/agent/demandes?sel={demande.id}"}, follow_redirects=True)
        html = unescape(r.get_data(as_text=True))
        modale = re.search(r"<dialog[^>]*>(.*?)</dialog>", html, re.S).group(1)
        self.assertIn("motif du rejet est obligatoire", modale)
        self.assertEqual(html.count("motif du rejet est obligatoire"), 1)   # pas de doublon sous l'arrière-plan


class TestNavigation(BaseTest):
    def liens(self, client, url):
        html = client.get(url).get_data(as_text=True)
        nav = re.search(r'<nav class="nav-laterale".*?</nav>', html, re.S).group(0)
        return re.findall(r'href="([^"]+)"', nav)

    def test_navigation_du_citoyen(self):
        liens = self.liens(self.citoyen(), "/accueil")
        for url in ("/accueil", "/demandes", "/rendez-vous", "/actes", "/profil/situation", "/justificatifs",
                    "/notifications", "/profil"):
            self.assertIn(url, liens)
        html = self.citoyen().get("/accueil").get_data(as_text=True)
        self.assertIn('class="nav-bas"', html)                     # barre du bas sur téléphone

    def test_navigation_de_l_agent(self):
        liens = self.liens(self.agent(), "/agent/")
        for url in ("/agent/", "/agent/demandes", "/agent/rendez-vous", "/agent/dissolutions",
                    "/agent/rattachements", "/notifications"):
            self.assertIn(url, liens)
        html = self.agent().get("/agent/").get_data(as_text=True)
        self.assertIn('class="app bureau"', html)                  # menu repliable
        self.assertIn("btn-menu", html)
        self.assertNotIn('class="nav-bas"', html)

    def test_navigation_du_super_administrateur(self):
        liens = self.liens(self.client("ADM-0001", "Admin@2026"), "/admin/")
        for url in ("/admin/", "/admin/agents", "/admin/journal-agents", "/admin/journal-admin", "/notifications"):
            self.assertIn(url, liens)

    def test_lien_actif_signale(self):
        html = self.citoyen().get("/actes").get_data(as_text=True)
        self.assertRegex(html, r'href="/actes"[^>]*aria-current="page"')


class TestNotifications(BaseTest):
    def citoyen_obj(self, login="CIT-48213"):
        return Citoyen.query.filter_by(login=login).one()

    def test_depot_d_une_demande_notifie_le_citoyen(self):
        avant = Notification.query.filter_by(destinataire_id=self.citoyen_obj("CIT-77001").id).count()
        from tests.test_regles import KEVIN, ROSE, donnees_mariage
        self.citoyen("CIT-77001").post("/demandes/mariage/nouvelle", data=donnees_mariage(KEVIN, ROSE))
        notes = Notification.query.filter_by(destinataire_id=self.citoyen_obj("CIT-77001").id).all()
        self.assertEqual(len(notes), avant + 1)
        self.assertIn("MAR-", notes[-1].message)

    def test_traitement_d_un_dossier_notifie_le_demandeur(self):
        demande = Demande.query.filter_by(reference="NAI-2026-000201").one()
        agent = AgentEtatCivil.query.filter_by(login="AGT-2041").one()
        verifier_formalites(demande, agent)
        valider_dossier(demande, agent)
        rendre_disponible(demande, agent)
        db.session.commit()
        titres = [n.titre for n in Notification.query.filter_by(destinataire_id=demande.citoyen_id)]
        for attendu in ("Formalités vérifiées", "Dossier validé", "Acte disponible"):
            self.assertIn(attendu, titres)

    def test_depot_d_un_justificatif_notifie_les_seuls_agents_autorises(self):
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        self.citoyen("CIT-30571").post("/profil/situation", content_type="multipart/form-data", data={
            "mariage_id": str(m.id), "type": "DIVORCE", "date_evenement": date.today().isoformat(),
            "reference_piece": "REF-1", "fichier": (io.BytesIO(b"%PDF-1.4 test"), "piece.pdf")})
        thomas = AgentEtatCivil.query.filter_by(login="AGT-2041").one()
        nadine = AgentEtatCivil.query.filter_by(login="AGT-2057").one()
        a_examiner = Notification.query.filter_by(titre="Justificatif à examiner")
        self.assertEqual(a_examiner.filter_by(destinataire_id=thomas.id).count(), 1)
        self.assertEqual(a_examiner.filter_by(destinataire_id=nadine.id).count(), 0)

    def test_centre_de_notifications_et_pastille(self):
        moi = self.citoyen_obj()
        db.session.add(Notification(destinataire=moi, titre="Essai", message="Message d'essai", niveau="INFO"))
        db.session.commit()
        c = self.citoyen()
        html = unescape(c.get("/notifications").get_data(as_text=True))
        self.assertIn("Message d'essai", html)
        self.assertIn('class="pastille"', c.get("/accueil").get_data(as_text=True))
        c.post("/notifications/tout-lire")
        db.session.expire_all()
        self.assertEqual(Notification.query.filter_by(destinataire_id=moi.id, lue=False).count(), 0)

    def test_on_ne_lit_pas_les_notifications_d_un_autre(self):
        autre = self.citoyen_obj("CIT-30571")
        n = Notification(destinataire=autre, titre="Privé", message="Confidentiel", niveau="INFO")
        db.session.add(n)
        db.session.commit()
        c = self.citoyen()
        self.assertNotIn("Confidentiel", c.get("/notifications").get_data(as_text=True))
        self.assertEqual(c.post(f"/notifications/{n.id}/lire").status_code, 404)


class TestIdentiteVisuelle(BaseTest):
    """Maquettes « Système de logo » et « Icônes et animation »."""

    def test_icones_en_ligne_et_bicolores(self):
        html = self.citoyen().get("/accueil").get_data(as_text=True)
        self.assertNotIn("<use href=", html)                         # SVG en ligne : animation au survol
        self.assertIn('viewBox="0 0 24 24"', html)
        self.assertIn('class="m x-pop"', html)                       # accent menthe animé (Accueil)
        css = (GABARITS.parent / "static" / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("stroke-width: 2;", css.split("svg.i {", 1)[1].split("}", 1)[0])
        self.assertIn("--menthe: #5ee0a8", css)

    def test_toutes_les_icones_referencees_existent(self):
        from app.icones import ICONES
        noms = set()
        for f in GABARITS.rglob("*.html"):
            noms |= set(re.findall(r"\bi\('([a-z0-9-]+)'", f.read_text(encoding="utf-8")))
        noms |= set(re.findall(r'"([a-z0-9-]+)", "/', (GABARITS.parent / "navigation.py").read_text(encoding="utf-8")))
        js = (GABARITS.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
        noms |= set(re.findall(r'icone\("([a-z0-9-]+)"\)', js)) | {"ok", "info", "alerte", "oeil", "oeil-barre"}
        self.assertEqual(noms - set(ICONES), set())

    def test_icone_inconnue_refusee(self):
        from app.icones import trace_icone
        with self.assertRaises(KeyError):
            trace_icone("inexistante")

    def test_animations_au_survol_et_mouvement_reduit(self):
        css = (GABARITS.parent / "static" / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn(":is(a, button, summary, label):is(:hover, :focus-visible) svg.i .x-pop", css)
        self.assertNotRegex(css, r"(?m)^\.loop|^svg\.i \.x-[a-z]+ \{ animation")    # jamais en boucle permanente
        reduit = css.split("@media (prefers-reduced-motion: reduce) {\n  svg.i *", 1)[1]
        self.assertIn("animation: none !important", reduit.split("\n", 1)[0])
        self.assertIn("symbole-respiration", reduit)

    def test_logo_dans_les_espaces(self):
        public = self.app.test_client().get("/connexion").get_data(as_text=True)
        self.assertIn("symbole-blanc", public)                       # volet lavande
        self.assertIn('état civil<small>en ligne</small>', public)
        agent = self.agent().get("/agent/").get_data(as_text=True)
        self.assertIn("état civil<small>Espace agent</small>", agent)

    def test_ecran_de_demarrage(self):
        html = self.app.test_client().get("/connexion").get_data(as_text=True)
        self.assertIn('id="ecran-demarrage"', html)
        self.assertIn("symbole-anime", html)
        self.assertIn("Chargement de votre espace…", html)
        self.assertIn('sessionStorage.getItem("ec-demarrage")', html)   # une fois par session
        self.assertIn("data-ecran-demarrage", html)                    # connexion lente

    def test_favicon_et_icone_d_application(self):
        import json
        c = self.app.test_client()
        html = c.get("/connexion").get_data(as_text=True)
        for chemin in ("img/symbole.svg", "img/icone-180.png", "manifest.webmanifest"):
            self.assertIn(f"/static/{chemin}", html)
            r = c.get(f"/static/{chemin}")
            self.assertEqual(r.status_code, 200, chemin)
            r.close()
        manifeste = json.loads((GABARITS.parent / "static" / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifeste["background_color"], "#5f3add")
        for icone in manifeste["icons"]:
            self.assertTrue((GABARITS.parent / "static" / icone["src"]).exists(), icone["src"])


class TestPagesPubliques(BaseTest):
    """Maquettes « Nouvelle connexion » : connexion et inscription, ordinateur et téléphone."""

    def page(self, url):
        return unescape(self.app.test_client().get(url).get_data(as_text=True))

    def test_connexion(self):
        html = self.page("/connexion")
        self.assertIn("Bonjour,<br>bon retour !", html)
        self.assertIn('class="art"', html)                                      # panneau lavande
        self.assertIn("Vos actes de naissance et de mariage, suivis en ligne.", html)
        self.assertIn("Nouveau sur la plateforme ?", html)                       # variante téléphone
        self.assertIn("Aucun paiement en ligne", html)
        self.assertEqual(html.count('href="/inscription"'), 2)                   # lien et bouton

    def test_inscription(self):
        html = self.page("/inscription")
        self.assertIn('data-entete="#entete-etapes"', html)                     # étapes dans l'en-tête
        self.assertIn('class="segments"', html)
        self.assertIn("Un compte pour toutes vos démarches d'état civil.", html)
        self.assertIn('aria-label="Retour à la connexion"', html)
        self.assertIn('class="segment"', html)                                  # Femme / Homme
        self.assertRegex(html, r'<input type="radio" name="sexe" value="F" required')

    def test_sans_panneau_ni_en_tete_vides_sur_les_autres_pages(self):
        html = self.page("/verification/AN-0000-000000?e=0")
        self.assertNotIn('<div class="intro">', html)                           # aucun bloc intro vide

    def test_titre_unique(self):
        for url in ("/connexion", "/inscription"):
            self.assertEqual(self.page(url).count("<h1"), 1, url)


class TestIndicateursDeChargement(BaseTest):
    """Le comportement (rouet, double envoi bloqué) est dans app.js ; ces tests en garantissent le câblage."""

    def test_barre_et_annonce_sur_toutes_les_pages(self):
        for c, url in ((self.app.test_client(), "/connexion"), (self.citoyen(), "/accueil"), (self.agent(), "/agent/")):
            html = c.get(url).get_data(as_text=True)
            self.assertIn('class="barre-chargement"', html, url)
            self.assertIn('id="annonce-chargement"', html, url)

    def test_libelles_d_attente_des_actions_principales(self):
        attendus = {"auth/connexion.html": "Connexion…", "auth/inscription.html": "Création du compte…",
                    "citoyen/nouvelle_naissance.html": "Enregistrement de la demande…",
                    "citoyen/nouvelle_mariage.html": "Enregistrement de la demande…",
                    "citoyen/justificatifs.html": "Envoi du document…", "citoyen/prendre_rdv.html": "Réservation…",
                    "agent/_dossier.html": "Signature de l’acte…", "admin/agents.html": "Création du compte…"}
        for gabarit, libelle in attendus.items():
            self.assertIn(f'data-chargement="{libelle}"', (GABARITS / gabarit).read_text(encoding="utf-8"), gabarit)

    def test_les_liens_de_pdf_sont_des_telechargements(self):
        """Sinon la barre de changement de page s'afficherait alors que la page ne change pas."""
        for f in GABARITS.rglob("*.html"):
            for ligne in f.read_text(encoding="utf-8").splitlines():
                if "acte_pdf" in ligne and "<a " in ligne:
                    self.assertIn(" download>", ligne, f.name)

    def test_script_branche(self):
        js = (GABARITS.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
        for fragment in ("initChargement();", "envoiEnCours", "pageshow", 'setAttribute("aria-disabled"'):
            self.assertIn(fragment, js)
        self.assertNotIn("b.disabled = true", js)          # un bouton désactivé ne serait plus transmis


class TestAdaptationAuxEcrans(unittest.TestCase):
    def test_aucune_grille_definie_en_ligne(self):
        """Un attribut style l'emporte sur les requêtes média : la grille ne se replierait plus sur téléphone."""
        fautifs = []
        for f in GABARITS.rglob("*.html"):
            for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r'style="[^"]*(grid-template-columns|min-width:\s*\d{3,}px|width:\s*\d{3,}px)', ligne):
                    fautifs.append(f"{f.relative_to(GABARITS)}:{n}")
        self.assertEqual(fautifs, [])

    def test_points_de_rupture_communs(self):
        css = (GABARITS.parent / "static" / "css" / "app.css").read_text(encoding="utf-8")
        largeurs = set(re.findall(r"@media[^{]*?(?:min|max)-width:\s*(\d+)px", css))
        # 599 et 839 sont les bornes complémentaires de 600 et 840 (requêtes max-width).
        self.assertTrue(largeurs <= {"599", "600", "839", "840", "1200"}, largeurs)

    def test_aucune_ressource_externe(self):
        for f in list(GABARITS.rglob("*.html")) + [GABARITS.parent / "static" / "css" / "app.css"]:
            self.assertNotRegex(f.read_text(encoding="utf-8"), r"(href|src)=\"https?://(?!127\.0\.0\.1)", str(f))


if __name__ == "__main__":
    unittest.main()
