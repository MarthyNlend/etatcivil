"""Application de gestion de l'état civil (Flask).

Trois espaces : citoyen, agent d'état civil, super administrateur.
"""
import os
import secrets
from pathlib import Path

from flask import g, render_template
from werkzeug.exceptions import Forbidden

from . import icones, incidents, utils
from .journalisation import Application, configurer_journalisation
from .extensions import db
from .security import csrf_token, utilisateur_courant, verifier_csrf


NIVEAUX_FLASH = {"ok": "SUCCES", "info": "INFO", "erreur": "ERREUR", "alerte": "ALERTE"}


def _messages_serveur(flashs):
    """Messages flash répartis entre notifications flottantes (succès, information) et messages en page
    (erreurs, qui doivent rester lisibles sans JavaScript et sans délai)."""
    toasts, erreurs = [], []
    for categorie, message in flashs:
        niveau = NIVEAUX_FLASH.get(categorie, "INFO")
        (erreurs if niveau in ("ERREUR", "ALERTE") else toasts).append({"titre": message, "niveau": niveau})
    return {"toasts": toasts, "erreurs": erreurs}


def csp_nonce():
    """Jeton à usage unique autorisant le seul script en ligne de la page (écran de démarrage)."""
    if "csp_nonce" not in g:
        g.csp_nonce = secrets.token_urlsafe(16)
    return g.csp_nonce


def _entetes_securite(reponse):
    """Défense en profondeur contre l'injection de script, l'encadrement et la fuite du référent.

    Aucune ressource tierce : tout est servi par l'application. Les attributs « style » restent permis
    (mise en forme calculée par les gabarits) ; aucun script en ligne n'est exécuté sans le jeton."""
    reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
    reponse.headers.setdefault("X-Frame-Options", "DENY")
    # Le lien de vérification d'un acte porte un jeton : il ne doit jamais partir vers un autre site.
    reponse.headers.setdefault("Referrer-Policy", "same-origin")
    reponse.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    if reponse.mimetype == "text/html":
        reponse.headers.setdefault("Content-Security-Policy", "; ".join([
            "default-src 'self'",
            f"script-src 'self' 'nonce-{csp_nonce()}'",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data:",
            "font-src 'self'",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]))
    return reponse


def _seuil_majorite_valide(valeur):
    """Le seuil de majorité est paramétrable (RG13) : un entier strictement positif, sinon refus au démarrage."""
    try:
        seuil = int(valeur)
    except (TypeError, ValueError):
        raise ValueError(f"AGE_MAJORITE doit être un nombre entier d'années (valeur reçue : {valeur!r}).") from None
    if seuil < 1:
        raise ValueError(f"AGE_MAJORITE doit être strictement positif (valeur reçue : {seuil}).")
    return seuil


def create_app(config=None):
    app = Application(__name__, instance_relative_config=True)
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "cle-de-developpement-a-changer-en-production"),
        SQLALCHEMY_DATABASE_URI="sqlite:///" + (instance / "etatcivil.db").as_posix(),
        # Messages d'erreur SQL sans les valeurs des paramètres (aucune donnée personnelle dans les journaux)
        SQLALCHEMY_ENGINE_OPTIONS={"hide_parameters": True},
        LOG_DIR=os.environ.get("LOG_DIR", str(instance / "logs")),   # journaux applicatifs (3.12)
        MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        UPLOAD_DIR=str(instance / "justificatifs"),   # stockage protégé, hors du dossier static
        ACTES_DIR=str(instance / "actes"),
        OUTBOX_DIR=str(instance / "outbox"),
        DEMO_MODE=os.environ.get("DEMO_MODE", "1") == "1",
        BASE_URL=os.environ.get("BASE_URL", "http://127.0.0.1:5000"),   # adresse encodée dans le QR des actes
        # RG14 : clé privée Ed25519 de l'autorité, hors du dépôt (instance/ est ignoré par Git)
        SIGNATURE_CLE=os.environ.get("SIGNATURE_CLE", str(instance / "cle_signature.pem")),
        # RG3, RG13 : seuil de majorité (inscription, rattachement, fin de l'accès parental)
        AGE_MAJORITE=os.environ.get("AGE_MAJORITE", "18"),
        CSRF_ACTIF=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if config:
        app.config.update(config)
    # Déployée en HTTPS, le cookie de session ne doit jamais circuler en clair.
    app.config.setdefault("SESSION_COOKIE_SECURE", False)
    if str(app.config["BASE_URL"]).startswith("https://"):
        app.config["SESSION_COOKIE_SECURE"] = True
    app.config["AGE_MAJORITE"] = _seuil_majorite_valide(app.config["AGE_MAJORITE"])
    app.config["SQLALCHEMY_ENGINE_OPTIONS"].setdefault("hide_parameters", True)
    configurer_journalisation(app)
    incidents.installer(app)          # toute erreur devient un incident, visible du super administrateur

    db.init_app(app)
    from . import models  # noqa: F401  (enregistre les tables)
    from .schema import mettre_a_niveau
    with app.app_context():
        appliquees = mettre_a_niveau()   # tables manquantes, évolutions du schéma, déclencheurs RG12
        if 2 in appliquees:              # base antérieure à RG14 : signature des actes déjà disponibles
            from .services import signer_actes_existants
            signer_actes_existants()

    app.before_request(verifier_csrf)
    app.after_request(_entetes_securite)
    app.jinja_env.globals.update(csrf_token=csrf_token, csp_nonce=csp_nonce, centres=utils.CENTRES,
                                 trace_icone=icones.trace_icone,
                                 symbole=icones.symbole, ICONES=icones.ICONES)
    for nom, fonction in {
        "date_fr": utils.date_fr, "heure_fr": utils.heure_fr, "datetime_fr": utils.datetime_fr,
        "jour_court": utils.jour_court, "jour_long": utils.jour_long, "mois_annee": utils.mois_annee,
    }.items():
        app.jinja_env.filters[nom] = fonction

    @app.context_processor
    def contexte():
        from flask import get_flashed_messages
        from .navigation import contexte_navigation
        user = utilisateur_courant()
        return {"user": user, "demo_mode": app.config["DEMO_MODE"], **contexte_navigation(user),
                "incidents_ouverts": incidents.nombre_ouverts if user and user.role_libelle == "Super administrateur"
                else (lambda: 0),
                "messages_serveur": lambda: _messages_serveur(get_flashed_messages(with_categories=True))}

    from .views import admin, agent, auth, citoyen, notifications
    from .views import incidents as vues_incidents
    app.register_blueprint(auth.bp)
    app.register_blueprint(vues_incidents.bp)
    app.register_blueprint(notifications.bp)
    app.register_blueprint(citoyen.bp)
    app.register_blueprint(agent.bp, url_prefix="/agent")
    app.register_blueprint(admin.bp, url_prefix="/admin")

    @app.errorhandler(400)
    def erreur_400(e):
        incidents.signaler_http(400)
        return render_template("erreur.html", code=400, titre="Requête invalide",
                               message="Le formulaire a expiré ou est invalide. Rechargez la page et réessayez."), 400

    @app.errorhandler(403)
    def erreur_403(e):
        precis = e.description if e.description != Forbidden.description else None
        incidents.signaler_http(403, precis or "")
        return render_template("erreur.html", code=403, titre="Accès refusé",
                               message=precis or "Vous n'avez pas le droit d'accéder à cette page."), 403

    @app.errorhandler(404)
    def erreur_404(e):
        incidents.signaler_http(404)          # seulement si la page précédente est de l'application
        return render_template("erreur.html", code=404, titre="Page introuvable",
                               message="La page demandée n'existe pas ou n'est pas accessible."), 404

    @app.errorhandler(405)
    def erreur_405(e):
        incidents.signaler_http(405)
        return render_template("erreur.html", code=405, titre="Action impossible",
                               message="Cette action n'est pas permise sur cette page."), 405

    @app.errorhandler(413)
    def erreur_413(e):
        incidents.signaler_http(413)
        return render_template("erreur.html", code=413, titre="Fichier trop volumineux",
                               message="Le fichier dépasse la taille maximale autorisée (5 Mo)."), 413

    @app.errorhandler(500)
    def erreur_500(e):
        # L'erreur est déjà journalisée et mise en attente comme incident (Application.log_exception) ;
        # l'usager ne voit aucun détail technique, seulement la référence à citer.
        db.session.rollback()             # transaction de la requête en échec : la page doit pouvoir se rendre
        return render_template("erreur.html", code=500, titre="Erreur interne", reference=g.get("reference_incident"),
                               message="Une erreur inattendue s'est produite. Réessayez dans quelques instants ; "
                                       "si le problème persiste, signalez-le au centre d'état civil en citant "
                                       "la référence ci-dessous."), 500

    return app
