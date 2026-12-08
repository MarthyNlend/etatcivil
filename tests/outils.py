"""Outils communs aux tests : application isolée (SQLite en mémoire) avec données de démonstration."""
import tempfile

from app import create_app
from app.extensions import db
from app.seed import seed


def creer_app_test(csrf=False):
    dossier = tempfile.mkdtemp(prefix="etatcivil-test-")
    app = create_app({
        "TESTING": True, "CSRF_ACTIF": csrf, "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "UPLOAD_DIR": dossier + "/justificatifs", "ACTES_DIR": dossier + "/actes",
        "OUTBOX_DIR": dossier + "/outbox", "SIGNATURE_CLE": dossier + "/cle_signature.pem",
        "LOG_DIR": dossier + "/logs",
        "SECRET_KEY": "test", "HASH_METHODE": "pbkdf2:sha256:1000",
    })
    with app.app_context():
        db.create_all()
        seed()
    return app


def connecter(client, login, mot_de_passe):
    return client.post("/connexion", data={"login": login, "mot_de_passe": mot_de_passe})
