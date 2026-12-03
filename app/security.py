"""Authentification, contrôle des rôles et protection CSRF."""
import hmac
import secrets
from functools import wraps

from flask import abort, current_app, redirect, request, session, url_for

from .extensions import db
from .models import AgentEtatCivil, Citoyen, SuperAdministrateur, Utilisateur


def utilisateur_courant():
    cle = "etatcivil.utilisateur"           # mémorisé pour la durée d'une seule requête
    if cle in request.environ:
        return request.environ[cle]
    uid = session.get("uid")
    user = db.session.get(Utilisateur, uid) if uid else None
    if user is not None and not user.est_actif:   # un compte inactif ne peut plus agir
        session.clear()
        user = None
    request.environ[cle] = user
    return user


def page_accueil_pour(user):
    if isinstance(user, Citoyen):
        return url_for("citoyen.accueil")
    if isinstance(user, AgentEtatCivil):
        return url_for("agent.tableau")
    if isinstance(user, SuperAdministrateur):
        return url_for("admin.tableau")
    return url_for("auth.connexion")


def role_requis(*classes):
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(*args, **kwargs):
            user = utilisateur_courant()
            if user is None:
                return redirect(url_for("auth.connexion", suivant=request.path))
            if not isinstance(user, classes):
                abort(403)
            return vue(*args, **kwargs)
        return enveloppe
    return decorateur


# --- CSRF -------------------------------------------------------------------
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def verifier_csrf():
    if not current_app.config.get("CSRF_ACTIF", True):
        return
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        envoye = request.form.get("_csrf") or request.headers.get("X-CSRF-Token") or ""
        attendu = session.get("_csrf", "")
        if not envoye or not attendu or not hmac.compare_digest(envoye, attendu):
            abort(400)
