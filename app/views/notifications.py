"""Centre de notifications (maquette 03), commun aux trois rôles."""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from ..extensions import db
from ..models import AgentEtatCivil, Citoyen, Notification, SuperAdministrateur
from ..security import role_requis, utilisateur_courant
from .auth import chemin_interne

bp = Blueprint("notifications", __name__)
TOUS_LES_ROLES = (Citoyen, AgentEtatCivil, SuperAdministrateur)


def _miennes():
    return Notification.query.filter_by(destinataire_id=utilisateur_courant().id)


@bp.route("/notifications")
@role_requis(*TOUS_LES_ROLES)
def centre():
    filtre = "non-lues" if request.args.get("filtre") == "non-lues" else "toutes"
    requete = _miennes()
    if filtre == "non-lues":
        requete = requete.filter_by(lue=False)
    notes = requete.order_by(Notification.date.desc(), Notification.id.desc()).limit(100).all()
    return render_template("notifications.html", notes=notes, filtre=filtre)


@bp.route("/notifications/tout-lire", methods=["POST"])
@role_requis(*TOUS_LES_ROLES)
def tout_lire():
    _miennes().filter_by(lue=False).update({"lue": True})
    db.session.commit()
    return redirect(url_for("notifications.centre"))


@bp.route("/notifications/<int:notification_id>/lire", methods=["POST"])
@role_requis(*TOUS_LES_ROLES)
def lire(notification_id):
    n = _miennes().filter_by(id=notification_id).first() or abort(404)
    n.lue = True
    db.session.commit()
    cible = n.lien or ""
    return redirect(cible if chemin_interne(cible) else url_for("notifications.centre"))
