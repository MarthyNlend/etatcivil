"""Point d'entrée de production (wsgi.py) : refus d'une configuration non sûre, frontal HTTPS."""
import os
import tempfile
import unittest
from unittest import mock

import wsgi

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


if __name__ == "__main__":
    unittest.main()
