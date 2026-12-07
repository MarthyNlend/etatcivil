"""Remet la base de démonstration à zéro : python reinitialiser.py"""
import shutil
from pathlib import Path

from app import create_app
from app.schema import reconstruire
from app.seed import seed

app = create_app()
with app.app_context():
    reconstruire()               # tables, évolutions du schéma et déclencheurs RG12
    for dossier in ("actes", "justificatifs", "outbox"):
        shutil.rmtree(Path(app.instance_path) / dossier, ignore_errors=True)
    seed()
    print("Base réinitialisée avec les données de démonstration.")
