"""Point d'entrée : python run.py  →  http://127.0.0.1:5000"""
import os

from app import create_app
from app.seed import seed_si_vide

app = create_app()

with app.app_context():
    if app.config["DEMO_MODE"] and seed_si_vide():
        print("Base de démonstration créée (comptes sur la page de connexion).")

if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")),
            debug=os.environ.get("FLASK_DEBUG", "0") == "1")
