"""Espace du super administrateur : comptes des agents, permissions, journaux (BF9)."""
import secrets

from flask import (Blueprint, abort, flash, make_response, redirect, render_template, request, session,
                   url_for)

from ..extensions import db
from ..incidents import statistiques as statistiques_incidents
from ..models import (AgentEtatCivil, Citoyen, Demande, EntreeJournal, EntreeJournalAdmin,
                      EntreeJournalAgent, Justificatif, Permission, StatutJustificatif,
                      SuperAdministrateur, Utilisateur)
from ..security import role_requis, utilisateur_courant
from ..services import journaliser
from ..utils import texte

bp = Blueprint("admin", __name__)
POUR_PAGE = 15


def _admin():
    return utilisateur_courant()


@bp.route("/")
@role_requis(SuperAdministrateur)
def tableau():
    stats = {
        "agents": AgentEtatCivil.query.count(),
        "agents_actifs": sum(1 for a in AgentEtatCivil.query.all() if a.est_actif),
        "citoyens": Citoyen.query.count(),
        "demandes": Demande.query.count(),
        "justificatifs": Justificatif.query.filter_by(statut=StatutJustificatif.EN_ATTENTE).count(),
        **{f"incidents_{k}": v for k, v in statistiques_incidents().items()},
    }
    recentes = EntreeJournalAgent.query.order_by(EntreeJournal.id.desc()).limit(6).all()
    mes_actions = (EntreeJournalAdmin.query.filter_by(auteur_id=_admin().id)
                   .order_by(EntreeJournal.id.desc()).limit(4).all())
    return render_template("admin/tableau.html", stats=stats, recentes=recentes, mes_actions=mes_actions)


# ----------------------------------------------------------------------------
# Agents et permissions
# ----------------------------------------------------------------------------
@bp.route("/agents")
@role_requis(SuperAdministrateur)
def agents():
    return render_template("admin/agents.html",
                           agents=AgentEtatCivil.query.order_by(AgentEtatCivil.nom).all(),
                           permissions=Permission.query.order_by(Permission.code).all())


def _login_agent():
    while True:
        login = f"AGT-{secrets.randbelow(9000) + 1000}"
        if not Utilisateur.query.filter_by(login=login).first():
            return login


@bp.route("/agents/nouveau", methods=["POST"])
@role_requis(SuperAdministrateur)
def agent_creer():
    nom = texte(request.form.get("nom"), 80).upper()
    prenoms = texte(request.form.get("prenoms"), 120)
    if not nom or not prenoms:
        flash("Indiquez le nom et les prénoms de l'agent.", "erreur")
        return redirect(url_for("admin.agents"))
    n = AgentEtatCivil.query.count() + 1
    matricule = f"MAT-DLA-{n:04d}"
    while AgentEtatCivil.query.filter_by(matricule=matricule).first():
        n += 1
        matricule = f"MAT-DLA-{n:04d}"
    mot_de_passe = Utilisateur.generer_mot_de_passe()          # RG1
    agent = AgentEtatCivil(login=_login_agent(), matricule=matricule, nom=nom, prenoms=prenoms)
    agent.definir_mot_de_passe(mot_de_passe)
    db.session.add(agent)
    journaliser(_admin(), "COMPTE_AGENT_CREE", f"{agent.login} · {agent.nom_complet}")
    db.session.commit()
    return _rediriger_vers_identifiants(agent, mot_de_passe, f"Compte créé pour {agent.nom_complet}")


def _rediriger_vers_identifiants(agent, mot_de_passe, titre):
    """Après/Redirection/Lecture : le POST répond 302 (cahier, 3.6) et un rafraîchissement ne recrée rien.
    Le mot de passe transite une seule fois par la session (cookie signé, HttpOnly) et en est retiré
    dès son affichage."""
    session["identifiants_agent"] = {"login": agent.login, "mot_de_passe": mot_de_passe, "titre": titre}
    return redirect(url_for("admin.identifiants"))


@bp.route("/agents/identifiants")
@role_requis(SuperAdministrateur)
def identifiants():
    donnees = session.pop("identifiants_agent", None)
    if donnees is None:
        flash("Les identifiants ne sont affichés qu'une seule fois. Réinitialisez le mot de passe au besoin.", "info")
        return redirect(url_for("admin.agents"))
    reponse = make_response(render_template("auth/identifiants.html", email=None, citoyen=False, **donnees))
    reponse.headers["Cache-Control"] = "no-store"
    return reponse


@bp.route("/agents/<int:agent_id>/permissions", methods=["GET", "POST"])
@role_requis(SuperAdministrateur)
def agent_permissions(agent_id):
    """Fiche d'un agent et de ses permissions (maquette 19)."""
    agent = db.session.get(AgentEtatCivil, agent_id) or abort(404)
    if request.method == "GET":
        historique = (EntreeJournalAdmin.query.filter(EntreeJournal.details.like(f"{agent.login}%"))
                      .order_by(EntreeJournal.id.desc()).limit(8).all())
        actions = (EntreeJournalAgent.query.filter_by(auteur_id=agent.id)
                   .order_by(EntreeJournal.id.desc()).limit(5).all())
        return render_template("admin/permissions.html", agent=agent, historique=historique, actions=actions,
                               permissions=Permission.query.order_by(Permission.code).all())
    codes = set(request.form.getlist("permissions"))
    agent.permissions = Permission.query.filter(Permission.code.in_(codes)).all() if codes else []
    journaliser(_admin(), "PERMISSIONS_MODIFIEES",
                f"{agent.login} : {', '.join(sorted(codes)) or 'aucune permission'}")
    db.session.commit()
    flash(f"Permissions de {agent.nom_complet} mises à jour.", "ok")
    return redirect(url_for("admin.agent_permissions", agent_id=agent.id))


@bp.route("/agents/<int:agent_id>/statut", methods=["POST"])
@role_requis(SuperAdministrateur)
def agent_statut(agent_id):
    agent = db.session.get(AgentEtatCivil, agent_id) or abort(404)
    if agent.est_actif:
        agent.desactiver()
        journaliser(_admin(), "COMPTE_AGENT_DESACTIVE", agent.login)
        flash(f"Le compte de {agent.nom_complet} est désactivé : il ne peut plus se connecter.", "info")
    else:
        agent.activer()
        journaliser(_admin(), "COMPTE_AGENT_ACTIVE", agent.login)
        flash(f"Le compte de {agent.nom_complet} est réactivé.", "ok")
    db.session.commit()
    return redirect(url_for("admin.agents"))


@bp.route("/agents/<int:agent_id>/mot-de-passe", methods=["POST"])
@role_requis(SuperAdministrateur)
def agent_mot_de_passe(agent_id):
    agent = db.session.get(AgentEtatCivil, agent_id) or abort(404)
    mot_de_passe = Utilisateur.generer_mot_de_passe()
    agent.definir_mot_de_passe(mot_de_passe)
    journaliser(_admin(), "MOT_DE_PASSE_REINITIALISE", agent.login)
    db.session.commit()
    return _rediriger_vers_identifiants(agent, mot_de_passe, f"Nouveau mot de passe de {agent.nom_complet}")


# ----------------------------------------------------------------------------
# Journaux (lecture seule, RG12)
# ----------------------------------------------------------------------------
@bp.route("/journal-agents")
@role_requis(SuperAdministrateur)
def journal_agents():
    agent_id = request.args.get("agent", type=int)
    action = texte(request.args.get("action"), 60)
    requete = EntreeJournalAgent.query
    if agent_id:
        requete = requete.filter(EntreeJournal.auteur_id == agent_id)
    if action:
        requete = requete.filter(EntreeJournal.action == action)
    total = requete.count()
    page = max(request.args.get("page", 1, type=int), 1)
    entrees = (requete.order_by(EntreeJournal.id.desc())
               .offset((page - 1) * POUR_PAGE).limit(POUR_PAGE).all())
    actions = [a for (a,) in db.session.query(EntreeJournal.action)
               .filter(EntreeJournal.type == "agent").distinct().order_by(EntreeJournal.action)]
    return render_template("admin/journal.html", entrees=entrees, titre="Journal des agents",
                           agents=AgentEtatCivil.query.order_by(AgentEtatCivil.nom).all(),
                           agent_id=agent_id, action=action, actions=actions, page=page,
                           total=total, pour_page=POUR_PAGE, endpoint="admin.journal_agents", filtrable=True)


@bp.route("/journal-admin")
@role_requis(SuperAdministrateur)
def journal_admin():
    requete = EntreeJournalAdmin.query.filter_by(auteur_id=_admin().id)
    total = requete.count()
    page = max(request.args.get("page", 1, type=int), 1)
    entrees = (requete.order_by(EntreeJournal.id.desc())
               .offset((page - 1) * POUR_PAGE).limit(POUR_PAGE).all())
    return render_template("admin/journal.html", entrees=entrees, titre="Journal de mes actions",
                           agents=[], agent_id=None, action="", actions=[], page=page, total=total,
                           pour_page=POUR_PAGE, endpoint="admin.journal_admin", filtrable=False)
