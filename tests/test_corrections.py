"""Tests de non-régression des défauts corrigés (revue du 07/12/2026)."""
import html as htmllib
import io
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta

from app import create_app
from app.extensions import db
from app.models import (Acte, AgentEtatCivil, Citoyen, Demande, DemandeMariage, EtatMariage,
                        Justificatif, Mariage, Personne, StatutDemande, TypeJustificatif, Utilisateur)
from app.pdf import url_verification
from app.services import generer_numero_acte, generer_reference_demande, valider_dossier
from app.utils import ErreurMetier
from tests.outils import connecter
from tests.test_regles import (BaseTest, CHANTAL, IBRAHIM, JEAN_PIERRE, KEVIN, MARIE, ROSE,
                               donnees_mariage)


def il_y_a(annees):
    aujourd_hui = date.today()
    try:
        return aujourd_hui.replace(year=aujourd_hui.year - annees)
    except ValueError:                       # 29 février
        return aujourd_hui.replace(year=aujourd_hui.year - annees, day=28)


class TestControleMatrimonial(BaseTest):
    def poster(self, client, epoux, epouse, regime="MONOGAMIE"):
        return client.post("/demandes/mariage/nouvelle", data=donnees_mariage(epoux, epouse, regime))

    def test_rg5_mariage_monogame_en_cours_bloque_meme_en_polygamie(self):
        avant = Demande.query.count()
        r = self.poster(self.citoyen("CIT-30571"), JEAN_PIERRE, MARIE, "POLYGAMIE")
        self.assertIn("RG5", r.get_data(as_text=True))
        self.assertEqual(Demande.query.count(), avant)

    def test_rg7_toujours_possible_si_tous_les_mariages_sont_polygames(self):
        r = self.poster(self.citoyen("CIT-82001"), IBRAHIM, ROSE, "POLYGAMIE")
        self.assertEqual(r.status_code, 302)

    def test_le_demandeur_doit_etre_l_un_des_epoux(self):
        avant = Demande.query.count()
        r = self.poster(self.citoyen("CIT-77001"), JEAN_PIERRE, MARIE)
        html = htmllib.unescape(r.get_data(as_text=True))
        self.assertIn("l'un des deux futurs époux", html)
        self.assertNotIn("RG5", html)                      # aucune information sur la situation d'un tiers
        self.assertNotIn("AM-2015-000832", html)
        self.assertEqual(Demande.query.count(), avant)

    def test_le_motif_de_refus_ne_divulgue_pas_le_numero_du_mariage_d_un_tiers(self):
        html = self.poster(self.citoyen("CIT-77001"), KEVIN, CHANTAL).get_data(as_text=True)
        self.assertIn("RG6", html)
        self.assertNotIn("AM-2015-000832", html)

    def test_age_minimal_des_futurs_epoux(self):
        mineure = ("130000001", "ESSAMA", "Clarisse", il_y_a(16).isoformat(), "Douala")
        avant = Demande.query.count()
        html = self.poster(self.citoyen("CIT-77001"), KEVIN, mineure).get_data(as_text=True)
        self.assertIn("18 ans", html)
        self.assertEqual(Demande.query.count(), avant)

    def test_validation_impossible_avant_la_date_de_celebration(self):
        demande = DemandeMariage.query.filter_by(reference="MAR-2026-000412").one()
        self.assertGreater(demande.date_celebration, date.today())
        agent = AgentEtatCivil.query.filter_by(login="AGT-2041").one()
        with self.assertRaises(ErreurMetier):
            valider_dossier(demande, agent)
        db.session.rollback()
        self.assertEqual(db.session.get(Demande, demande.id).statut, StatutDemande.EN_VERIFICATION)
        self.assertIsNone(Mariage.query.filter_by(epoux_id=demande.epoux_id, epouse_id=demande.epouse_id).first())


class TestInscription(BaseTest):
    def test_un_mineur_ne_peut_pas_creer_de_compte(self):
        avant = Citoyen.query.count()
        html = self.app.test_client().post("/inscription", data={
            "nom": "Jeune", "prenoms": "Mineur", "sexe": "M", "date_naissance": il_y_a(15).isoformat(),
            "lieu_naissance": "Douala", "cni": "130000002", "email": "mineur@mail.cm"}).get_data(as_text=True)
        self.assertIn("18 ans", html)
        self.assertEqual(Citoyen.query.count(), avant)


class TestDeces(BaseTest):
    def test_rg9_le_deces_dissout_tous_les_mariages_en_cours_du_defunt(self):
        ibrahim = Personne.query.filter_by(numero_cni="100223344").one()
        mariages = ibrahim.mariages_en_cours()
        self.assertEqual(len(mariages), 3)
        deposant = Citoyen.query.filter_by(login="CIT-77001").one()
        j = Justificatif(type=TypeJustificatif.DECES, date_evenement=date.today() - timedelta(days=3),
                         nom_fichier="x.pdf", deposant=deposant, mariage=mariages[0], defunt=ibrahim)
        db.session.add(j)
        j.valider(AgentEtatCivil.query.filter_by(login="AGT-2041").one())
        db.session.commit()
        self.assertEqual(ibrahim.mariages_en_cours(), [])
        for m in ibrahim.mariages():
            self.assertEqual((m.etat, m.date_dissolution), (EtatMariage.DISSOUS_DECES, j.date_evenement))

    def test_date_evenement_anterieure_au_mariage_refusee(self):
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        r = self.citoyen("CIT-30571").post("/profil/situation", content_type="multipart/form-data", data={
            "mariage_id": str(m.id), "type": "DIVORCE", "date_evenement": "2010-01-01",
            "reference_piece": "REF-1", "fichier": (io.BytesIO(b"%PDF-1.4 test"), "piece.pdf")})
        self.assertIn("antérieure à la célébration", r.get_data(as_text=True))
        self.assertEqual(Justificatif.query.filter_by(mariage_id=m.id).count(), 0)

    def test_la_validation_met_a_jour_le_pdf_archive(self):
        m = Mariage.query.filter_by(numero="AM-2015-000832").one()
        j = Justificatif(type=TypeJustificatif.DIVORCE, date_evenement=date.today(), nom_fichier="x.pdf",
                         deposant=Citoyen.query.filter_by(login="CIT-30571").one(), mariage=m)
        db.session.add(j)
        db.session.commit()
        self.agent().post(f"/agent/justificatifs/{j.id}/traiter",
                          data={"decision": "valider", "original_verifie": "on"})
        db.session.expire_all()
        acte = Acte.query.filter_by(numero_acte="AM-2015-000832").one()
        self.assertIsNotNone(acte.chemin_pdf)
        self.assertTrue(os.path.exists(acte.chemin_pdf))


class TestNumerotation(BaseTest):
    def test_deux_references_reservees_successivement_sont_distinctes(self):
        self.assertNotEqual(generer_reference_demande("naissance"), generer_reference_demande("naissance"))
        self.assertNotEqual(generer_reference_demande("mariage"), generer_reference_demande("mariage"))

    def test_la_numerotation_reprend_apres_les_donnees_existantes(self):
        prefixe = f"NAI-{date.today().year}-"
        existantes = [d.reference for d in Demande.query.all() if d.reference.startswith(prefixe)]
        dernier = max((int(r.rsplit("-", 1)[1]) for r in existantes), default=0)
        self.assertEqual(generer_reference_demande("naissance"), f"{prefixe}{dernier + 1:06d}")

    def test_deux_numeros_d_acte_reserves_successivement_sont_distincts(self):
        self.assertNotEqual(generer_numero_acte("naissance"), generer_numero_acte("naissance"))


class TestVerificationEtTelechargement(BaseTest):
    def acte(self, numero="AN-2026-000184"):
        return Acte.query.filter_by(numero_acte=numero).one()

    def test_le_numero_seul_ne_suffit_pas(self):
        c = self.app.test_client()
        self.assertEqual(c.get("/verification/AN-2026-000184").status_code, 404)

    def test_numero_et_jeton_confirment_l_acte(self):
        acte = self.acte()
        self.assertTrue(acte.jeton_verification and len(acte.jeton_verification) >= 16)
        c = self.app.test_client()
        r = c.get(f"/verification/{acte.numero_acte}/{acte.jeton_verification}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Acte authentique", r.get_data(as_text=True))
        self.assertEqual(c.get(f"/verification/{acte.numero_acte}/{'0' * 16}").status_code, 404)

    def test_les_jetons_sont_distincts(self):
        jetons = [a.jeton_verification for a in Acte.query.all()]
        self.assertEqual(len(jetons), len(set(jetons)))

    def test_le_qr_code_encode_le_jeton(self):
        acte = self.acte()
        self.assertTrue(url_verification(acte).endswith(
            f"/verification/{acte.numero_acte}/{acte.jeton_verification}?e={acte.empreinte_sha256}"))

    def test_le_telechargement_n_ecrit_rien(self):
        acte = self.acte("AM-2015-000832")
        c = self.citoyen("CIT-30571")
        r = c.get(f"/actes/{acte.id}/pdf")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data.startswith(b"%PDF"))
        self.assertFalse(os.path.exists(os.path.join(self.app.config["ACTES_DIR"], "AM-2015-000832.pdf")))
        db.session.expire_all()
        self.assertIsNone(self.acte("AM-2015-000832").chemin_pdf)


class TestRedirection(BaseTest):
    def test_redirection_externe_refusee_apres_connexion(self):
        for cible in ("//exemple.com", "/\\exemple.com", "/\\/exemple.com"):
            r = self.app.test_client().post(f"/connexion?suivant={cible}",
                                            data={"login": "CIT-48213", "mot_de_passe": "Citoyen@2026"})
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].endswith("/accueil"), cible)


class TestMiseANiveauDuSchema(unittest.TestCase):
    """Une base existante reçoit les évolutions du schéma et les déclencheurs RG12 au démarrage."""

    def setUp(self):
        self.dossier = tempfile.mkdtemp(prefix="etatcivil-schema-")
        self.chemin = os.path.join(self.dossier, "base.db")

    def app(self):
        app = create_app({
            "TESTING": True, "CSRF_ACTIF": False, "SECRET_KEY": "test", "HASH_METHODE": "pbkdf2:sha256:1000",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + self.chemin,
            "UPLOAD_DIR": self.dossier + "/j", "ACTES_DIR": self.dossier + "/a", "OUTBOX_DIR": self.dossier + "/o",
            "SIGNATURE_CLE": self.dossier + "/cle.pem",
        })
        with app.app_context():
            db.engine.dispose()
        return app

    def executer(self, sql):
        con = sqlite3.connect(self.chemin)
        try:
            resultat = con.execute(sql).fetchall()
            con.commit()
            return resultat
        finally:
            con.close()

    def test_declencheurs_restaures(self):
        self.app()
        self.executer("DROP TRIGGER journal_no_update")
        self.app()
        noms = {n for (n,) in self.executer("SELECT name FROM sqlite_master WHERE type='trigger'")}
        self.assertTrue({"journal_no_update", "journal_no_delete"} <= noms)

    def test_colonne_jeton_ajoutee_et_renseignee(self):
        self.app()
        self.executer("INSERT INTO acte (numero_acte, type, date_etablissement, disponible, jeton_verification) "
                      "VALUES ('AN-2000-000001', 'naissance', '2000-01-01', 1, 'x')")
        # Simule une base créée avant l'ajout de la colonne (DROP COLUMN est refusé sur une colonne UNIQUE).
        colonnes = ", ".join(c[1] for c in self.executer("PRAGMA table_info(acte)") if c[1] != "jeton_verification")
        self.executer(f"CREATE TABLE acte_ancienne AS SELECT {colonnes} FROM acte")
        self.executer("DROP TABLE acte")
        self.executer("ALTER TABLE acte_ancienne RENAME TO acte")
        self.executer("DELETE FROM schema_version")
        self.app()
        colonnes = {c[1] for c in self.executer("PRAGMA table_info(acte)")}
        self.assertIn("jeton_verification", colonnes)
        (jeton,), = self.executer("SELECT jeton_verification FROM acte WHERE numero_acte='AN-2000-000001'")
        self.assertTrue(jeton and len(jeton) >= 16)

    def _base_anterieure_a_rg14(self):
        """Base créée avant RG14 : acte disponible, sans les colonnes de signature."""
        self.app()
        self.executer("INSERT INTO acte (numero_acte, type, date_etablissement, disponible, jeton_verification) "
                      "VALUES ('AN-2000-000002', 'naissance', '2000-01-01', 1, 'jeton-ancien-0002')")
        retirees = {"empreinte_sha256", "signature", "date_signature", "cle_signature"}
        colonnes = ", ".join(c[1] for c in self.executer("PRAGMA table_info(acte)") if c[1] not in retirees)
        self.executer(f"CREATE TABLE acte_ancienne AS SELECT {colonnes} FROM acte")
        self.executer("DROP TABLE acte")
        self.executer("ALTER TABLE acte_ancienne RENAME TO acte")
        self.executer("DELETE FROM schema_version WHERE version = 2")

    def test_migration_rg14_signe_les_actes_deja_disponibles(self):
        self._base_anterieure_a_rg14()
        self.app()
        (empreinte, signature), = self.executer(
            "SELECT empreinte_sha256, signature FROM acte WHERE numero_acte='AN-2000-000002'")
        self.assertRegex(empreinte, r"^[0-9a-f]{64}$")
        self.assertTrue(signature)

    def test_une_signature_effacee_n_est_jamais_regeneree_automatiquement(self):
        """Sinon, effacer la signature d'un acte falsifié suffirait à le faire signer au redémarrage."""
        self._base_anterieure_a_rg14()
        self.app()
        self.executer("UPDATE acte SET signature = NULL WHERE numero_acte='AN-2000-000002'")
        self.app()
        (signature,), = self.executer("SELECT signature FROM acte WHERE numero_acte='AN-2000-000002'")
        self.assertIsNone(signature)

    def test_la_reinitialisation_repose_les_declencheurs(self):
        from app.schema import reconstruire
        app = self.app()
        with app.app_context():
            reconstruire()
            db.engine.dispose()
        noms = {n for (n,) in self.executer("SELECT name FROM sqlite_master WHERE type='trigger'")}
        self.assertTrue({"journal_no_update", "journal_no_delete"} <= noms)


if __name__ == "__main__":
    unittest.main()
