"""Point d'entrée de production (wsgi.py) : refus d'une configuration non sûre, frontal HTTPS."""
import os
import tempfile
import unittest
from unittest import mock

import creer_superadmin
import wsgi
from app.amorcage import (AmorcageImpossible, creer_super_administrateur, poser_referentiel,
                          reinitialiser_mot_de_passe)
from app.extensions import db

CLE = "a" * 64


def _config():
    dossier = tempfile.mkdtemp(prefix="etatcivil-wsgi-")
    return {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "DEMO_MODE": True,
            "UPLOAD_DIR": dossier + "/justificatifs", "ACTES_DIR": dossier + "/actes",
            "OUTBOX_DIR": dossier + "/outbox", "SIGNATURE_CLE": dossier + "/cle_signature.pem",
            "LOG_DIR": dossier + "/logs", "HASH_METHODE": "pbkdf2:sha256:1000",
            "BASE_URL": "https://etatcivil.exemple.cm", "SECRET_KEY": CLE}


class TestVerificationEnvironnement(unittest.TestCase):
    def test_cle_absente_refusee(self):
        with self.assertRaises(wsgi.ConfigurationInvalide):
            wsgi.verifier_environnement({"BASE_URL": "https://x.cm"})

    def test_cle_courte_refusee(self):
        with self.assertRaises(wsgi.ConfigurationInvalide):
            wsgi.verifier_environnement({"SECRET_KEY": "a" * 31, "BASE_URL": "https://x.cm"})

    def test_cle_de_developpement_refusee(self):
        with self.assertRaises(wsgi.ConfigurationInvalide):
            wsgi.verifier_environnement({"SECRET_KEY": wsgi.CLE_DE_DEVELOPPEMENT, "BASE_URL": "https://x.cm"})

    def test_base_url_http_refusee(self):
        with self.assertRaises(wsgi.ConfigurationInvalide):
            wsgi.verifier_environnement({"SECRET_KEY": CLE, "BASE_URL": "http://x.cm"})

    def test_configuration_sure_acceptee(self):
        wsgi.verifier_environnement({"SECRET_KEY": CLE, "BASE_URL": "https://x.cm"})


class TestFabrication(unittest.TestCase):
    def setUp(self):
        environnement = {"SECRET_KEY": CLE, "BASE_URL": "https://etatcivil.exemple.cm"}
        with mock.patch.dict(os.environ, environnement):
            self.app = wsgi.fabriquer(_config())

    def test_demonstration_semee_et_cookie_securise(self):
        from app.models import Utilisateur
        with self.app.app_context():
            self.assertIsNotNone(Utilisateur.query.first())
        self.assertTrue(self.app.config["SESSION_COOKIE_SECURE"])

    def test_protocole_du_frontal_reconnu(self):
        """Derrière Caddy, l'application se sait en https (ProxyFix) : sans cela, le cookie Secure
        et la détection des liens cassés se fonderaient sur un protocole faux."""
        vu = {}

        @self.app.route("/_essai_protocole")
        def essai():
            from flask import request
            vu["schema"], vu["adresse"] = request.scheme, request.remote_addr
            return ""

        self.app.test_client().get("/_essai_protocole", headers={
            "X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(vu, {"schema": "https", "adresse": "203.0.113.7"})


class TestProductionSansDemonstration(unittest.TestCase):
    """DEMO_MODE=0 : ni compte ni donnée de démonstration, mais le référentiel RG11 et un super administrateur."""

    def setUp(self):
        config = _config()
        config["DEMO_MODE"] = False
        config["CSRF_ACTIF"] = False
        environnement = {"SECRET_KEY": CLE, "BASE_URL": "https://etatcivil.exemple.cm"}
        with mock.patch.dict(os.environ, environnement):
            self.app = wsgi.fabriquer(config)
        self.contexte = self.app.app_context()
        self.contexte.push()

    def tearDown(self):
        self.contexte.pop()

    def test_base_vide_sauf_referentiel(self):
        from app.models import Permission, PERMISSION_VALIDER_JUSTIFICATIF, Personne, Utilisateur
        self.assertEqual(Utilisateur.query.count(), 0)
        self.assertEqual(Personne.query.count(), 0)
        self.assertEqual([p.code for p in Permission.query.all()], [PERMISSION_VALIDER_JUSTIFICATIF])
        self.assertEqual(poser_referentiel(), [])          # idempotent

    def test_page_de_connexion_sans_comptes_de_demonstration(self):
        page = self.app.test_client().get("/connexion").get_data(as_text=True)
        for trace in ("ADM-0001", "AGT-2041", "AGT-2057", "CIT-48213", "Admin@2026", "Agent@2026",
                      "Citoyen@2026", "Comptes de démonstration"):
            self.assertNotIn(trace, page)

    def test_super_administrateur_cree_une_seule_fois(self):
        login, mot_de_passe = creer_super_administrateur("essomba", "Paul")
        self.assertRegex(login, r"^ADM-\d{4}$")
        self.assertEqual(len(mot_de_passe), 16)
        with self.assertRaises(AmorcageImpossible):
            creer_super_administrateur("AUTRE", "Personne")
        from app.models import SuperAdministrateur
        admin = SuperAdministrateur.query.one()
        self.assertEqual(admin.nom, "ESSOMBA")
        self.assertTrue(admin.verifier_mot_de_passe(mot_de_passe))
        reponse = self.app.test_client().post("/connexion", data={"login": login, "mot_de_passe": mot_de_passe})
        self.assertEqual(reponse.status_code, 302)

    def test_nom_obligatoire(self):
        with self.assertRaises(AmorcageImpossible):
            creer_super_administrateur(" ", "Paul")

    def test_reinitialisation_du_mot_de_passe(self):
        login, ancien = creer_super_administrateur("ESSOMBA", "Paul")
        from app.models import SuperAdministrateur
        SuperAdministrateur.query.one().desactiver()
        db.session.commit()
        _, nouveau = reinitialiser_mot_de_passe(login.lower())
        admin = SuperAdministrateur.query.one()
        self.assertTrue(admin.verifier_mot_de_passe(nouveau))
        self.assertFalse(admin.verifier_mot_de_passe(ancien))
        self.assertTrue(admin.est_actif)
        with self.assertRaises(AmorcageImpossible):
            reinitialiser_mot_de_passe("ADM-0000")

    def test_commande_usage_incorrect(self):
        self.assertEqual(creer_superadmin.main([]), 2)
        self.assertEqual(creer_superadmin.main(["--inconnu", "x"]), 2)


if __name__ == "__main__":
    unittest.main()
