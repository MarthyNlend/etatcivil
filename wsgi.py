"""Point d'entrée du serveur de production :  gunicorn "wsgi:fabriquer()"

run.py reste le lancement de développement (serveur intégré de Flask, sans contrôle).
Ici, l'application ne démarre que si sa configuration est digne d'un serveur exposé :

- SECRET_KEY doit être fournie, longue d'au moins 32 caractères, et différente de la clé de
  développement : elle signe le cookie de session, donc l'identité de chaque utilisateur connecté ;
- BASE_URL doit être en https : elle est encodée dans le QR code des actes, et elle rend le cookie
  de session « Secure ».

L'application est fabriquée par une fonction, et non à l'import : gunicorn l'appelle une fois, et
les tests peuvent l'appeler avec leur propre configuration sans toucher à instance/.
"""
import os

from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app
from app.amorcage import poser_referentiel
from app.seed import seed_si_vide

CLE_DE_DEVELOPPEMENT = "cle-de-developpement-a-changer-en-production"
LONGUEUR_MINIMALE_CLE = 32


class ConfigurationInvalide(RuntimeError):
    """Configuration refusée : le serveur ne démarre pas plutôt que de tourner mal protégé."""


def verifier_environnement(environ=None):
    environ = os.environ if environ is None else environ
    cle = environ.get("SECRET_KEY", "")
    if cle == CLE_DE_DEVELOPPEMENT or len(cle) < LONGUEUR_MINIMALE_CLE:
        raise ConfigurationInvalide(
            f"SECRET_KEY absente, trop courte (moins de {LONGUEUR_MINIMALE_CLE} caractères) ou égale à la clé "
            "de développement. Engendrez-la : openssl rand -hex 32")
    if not environ.get("BASE_URL", "").startswith("https://"):
        raise ConfigurationInvalide("BASE_URL doit commencer par https:// (QR code des actes, cookie Secure).")


def fabriquer(config=None):
    verifier_environnement()
    app = create_app(config)
    with app.app_context():
        if app.config["DEMO_MODE"]:
            if seed_si_vide():
                print("Base de démonstration créée (comptes sur la page de connexion).", flush=True)
        else:
            # Production : aucune donnée de démonstration, seulement le référentiel des permissions.
            # Le super administrateur se crée à part : python creer_superadmin.py NOM "Prénoms".
            poser_referentiel()
    # Derrière le frontal Caddy : le protocole d'origine (https) et l'adresse du visiteur arrivent par
    # les en-têtes X-Forwarded-*. Sans cela, l'application se croirait en http, et la détection des
    # liens cassés (incidents.py compare le référent à request.host_url) ne reconnaîtrait jamais ses
    # propres pages. Un seul mandataire, donc une seule valeur prise en compte par en-tête.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    return app
