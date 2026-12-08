"""Navigation selon le rôle (reprise de apps/web/context_processors.py, version Django).

Chaque entrée : (libellé, adresse, icône de la planche, préfixe qui la rend active)."""
from flask import request, url_for

from .models import AgentEtatCivil, Citoyen, Notification, PERMISSION_VALIDER_JUSTIFICATIF, SuperAdministrateur


def _citoyen():
    bas = [("Accueil", url_for("citoyen.accueil"), "accueil", "/accueil"),
           ("Demandes", url_for("citoyen.demandes"), "demandes", "/demandes"),
           ("Rendez-vous", url_for("citoyen.rendez_vous"), "rdv", "/rendez-vous"),
           ("Actes", url_for("citoyen.actes"), "actes", "/actes")]
    laterale = bas + [
        ("Situation matrimoniale", url_for("citoyen.situation"), "anneaux", "/profil/situation"),
        ("Justificatifs", url_for("citoyen.justificatifs"), "dissolution", "/justificatifs"),
        ("Notifications", url_for("notifications.centre"), "cloche", "/notifications"),
        ("Mon profil", url_for("citoyen.profil"), "profil", "/profil")]
    bas = bas + [("Alertes", url_for("notifications.centre"), "cloche", "/notifications")]
    return laterale, bas, "Espace citoyen"


def _agent(user):
    laterale = [("Tableau de bord", url_for("agent.tableau"), "grille", "/agent/="),
                ("Demandes", url_for("agent.demandes"), "demandes", "/agent/demandes"),
                ("Rendez-vous", url_for("agent.rendez_vous"), "rdv", "/agent/rendez-vous"),
                ("Justificatifs" if user.a_permission(PERMISSION_VALIDER_JUSTIFICATIF) else "Dissolutions",
                 url_for("agent.dissolutions"), "dissolution", "/agent/dissolutions"),
                ("Rattachements", url_for("agent.rattachements"), "lien", "/agent/rattachements"),
                ("Notifications", url_for("notifications.centre"), "cloche", "/notifications")]
    return laterale, [], "Espace agent"


def _admin():
    laterale = [("Tableau de bord", url_for("admin.tableau"), "grille", "/admin/="),
                ("Comptes agents", url_for("admin.agents"), "agents", "/admin/agents"),
                ("Journal des agents", url_for("admin.journal_agents"), "journal", "/admin/journal-agents"),
                ("Mes actions", url_for("admin.journal_admin"), "bouclier", "/admin/journal-admin"),
                ("Incidents", url_for("incidents.liste"), "alerte", "/admin/incidents"),
                ("Notifications", url_for("notifications.centre"), "cloche", "/notifications")]
    return laterale, [], "Super administrateur"


def _active(prefixe, chemin):
    """« /x/= » : égalité stricte ; « /profil » ne doit pas couvrir « /profil/situation »."""
    if prefixe.endswith("="):
        return chemin == prefixe[:-1]
    if prefixe == "/profil":
        return chemin == "/profil"
    return chemin == prefixe or chemin.startswith(prefixe + "/")


def contexte_navigation(user):
    if user is None:
        return {"bureau": False, "nav_laterale": [], "nav_bas": [], "non_lues": 0, "nom_espace": ""}
    if isinstance(user, Citoyen):
        laterale, bas, espace = _citoyen()
    elif isinstance(user, AgentEtatCivil):
        laterale, bas, espace = _agent(user)
    elif isinstance(user, SuperAdministrateur):
        laterale, bas, espace = _admin()
    else:
        laterale, bas, espace = [], [], ""
    chemin = request.path

    def marquer(liste):
        return [{"libelle": libelle, "url": url, "icone": icone, "actif": _active(prefixe, chemin)}
                for libelle, url, icone, prefixe in liste]

    return {"bureau": not isinstance(user, Citoyen), "nav_laterale": marquer(laterale), "nav_bas": marquer(bas),
            "non_lues": Notification.non_lues(user), "nom_espace": espace}
