"""Incidents applicatifs : réception des erreurs du navigateur et espace du super administrateur."""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from ..extensions import db
from ..incidents import (GRAVITES, ORIGINES, STATUTS, Incident, OccurrenceIncident, changer_statut,
                         purger_resolus, signaler_navigateur, statistiques)
from ..models import SuperAdministrateur
from ..security import role_requis, utilisateur_courant
from ..services import journaliser
from ..utils import texte

bp = Blueprint("incidents", __name__)
POUR_PAGE = 20
TAILLE_MAX_SIGNALEMENT = 16 * 1024
DECISIONS = {"resoudre": ("RESOLU", "INCIDENT_RESOLU", "Incident marqué comme résolu."),
             "ignorer": ("IGNORE", "INCIDENT_IGNORE", "Incident ignoré : il continuera d'être compté sans alerte."),
             "rouvrir": ("OUVERT", "INCIDENT_ROUVERT", "Incident rouvert.")}


@bp.route("/incidents/navigateur", methods=["POST"])
def navigateur():
    """Signalement d'une erreur JavaScript (app.js). Toujours 204 : la page ne doit rien en savoir."""
    if (request.content_length or 0) <= TAILLE_MAX_SIGNALEMENT:
        donnees = request.get_json(silent=True)
        if isinstance(donnees, dict):
            signaler_navigateur(donnees)
    return "", 204


@bp.route("/admin/incidents")
@role_requis(SuperAdministrateur)
def liste():
    statut = request.args.get("statut", "OUVERT")
    origine = request.args.get("origine", "")
    gravite = request.args.get("gravite", "")
    recherche = texte(request.args.get("q"), 60)
    requete = Incident.query
    if statut in STATUTS:
        requete = requete.filter(Incident.statut == statut)
    if origine in ORIGINES:
        requete = requete.filter(Incident.origine == origine)
    if gravite in GRAVITES:
        requete = requete.filter(Incident.gravite == gravite)
    if recherche:
        motif = recherche.upper()
        if motif.startswith("E-"):                       # référence communiquée par un usager
            requete = requete.filter(Incident.liste_occurrences.any(OccurrenceIncident.reference == motif))
        elif motif.startswith("INC-") and motif[4:].isdigit():
            requete = requete.filter(Incident.id == int(motif[4:]))
        else:
            requete = requete.filter(or_(Incident.type_erreur.ilike(f"%{recherche}%"),
                                         Incident.message.ilike(f"%{recherche}%"),
                                         Incident.point_entree.ilike(f"%{recherche}%")))
    total = requete.count()
    page = max(request.args.get("page", 1, type=int), 1)
    incidents = (requete.order_by(Incident.derniere_occurrence.desc(), Incident.id.desc())
                 .offset((page - 1) * POUR_PAGE).limit(POUR_PAGE).all())
    if recherche and recherche.upper().startswith("E-") and total == 1 and page == 1:
        return redirect(url_for("incidents.detail", incident_id=incidents[0].id))
    return render_template("admin/incidents.html", incidents=incidents, stats=statistiques(), total=total, page=page,
                           pour_page=POUR_PAGE, statut=statut, origine=origine, gravite=gravite, recherche=recherche,
                           STATUTS=STATUTS, ORIGINES=ORIGINES, GRAVITES=GRAVITES)


@bp.route("/admin/incidents/<int:incident_id>")
@role_requis(SuperAdministrateur)
def detail(incident_id):
    incident = db.session.get(Incident, incident_id) or abort(404)
    occurrences = incident.liste_occurrences.limit(30).all()
    return render_template("admin/incident.html", incident=incident, occurrences=occurrences)


@bp.route("/admin/incidents/<int:incident_id>/statut", methods=["POST"])
@role_requis(SuperAdministrateur)
def traiter(incident_id):
    incident = db.session.get(Incident, incident_id) or abort(404)
    decision = DECISIONS.get(request.form.get("decision"))
    if decision is None:
        abort(400)
    statut, action, message = decision
    admin = utilisateur_courant()
    changer_statut(incident, statut, admin, texte(request.form.get("note"), 500))
    journaliser(admin, action, f"{incident.code} · {incident.type_erreur}")
    db.session.commit()
    flash(message, "ok")
    return redirect(url_for("incidents.detail", incident_id=incident.id))


@bp.route("/admin/incidents/purger", methods=["POST"])
@role_requis(SuperAdministrateur)
def purger():
    nombre = purger_resolus()
    journaliser(utilisateur_courant(), "INCIDENTS_PURGES", f"{nombre} incident(s) résolu(s) supprimé(s)")
    db.session.commit()
    flash(f"{nombre} incident(s) résolu(s) supprimé(s).", "ok")
    return redirect(url_for("incidents.liste", statut="RESOLU"))


@bp.route("/admin/incidents/essai", methods=["POST"])
@role_requis(SuperAdministrateur)
def essai():
    """Démonstration seulement : provoque une vraie erreur serveur pour montrer la chaîne complète."""
    if not current_app.config["DEMO_MODE"]:
        abort(404)
    raise RuntimeError("Incident d'essai déclenché depuis l'espace du super administrateur")
