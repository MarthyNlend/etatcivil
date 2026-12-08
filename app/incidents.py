"""Gestion des incidents applicatifs : toute erreur survenue pendant l'utilisation de l'application est
capturée, regroupée et présentée au super administrateur (espace « Incidents »).

Sources capturées
- SERVEUR : exception non traitée (erreur 500), quelle que soit la page ou le rôle ;
- JOURNAL : toute écriture de niveau ERROR ou CRITICAL dans le journal de l'application (erreur traitée
  par le code mais signalée), avec ou sans pile d'appels ;
- HTTP : réponses d'erreur révélatrices d'un défaut (400 formulaire invalide ou expiré, 403 accès refusé,
  405 méthode non permise, 413 fichier trop volumineux, 404 atteint depuis un lien interne de l'application) ;
- NAVIGATEUR : erreurs JavaScript et promesses rejetées dans les pages, remontées par app.js.

Regroupement : les occurrences d'une même erreur (même origine, même type, même emplacement) forment un
seul incident, avec un compteur et l'historique des 100 dernières occurrences. Un incident résolu qui se
reproduit est rouvert automatiquement (régression) ; un incident ignoré continue de compter sans alerter.
Chaque occurrence reçoit une référence courte (E-7F3K2Q) affichée sur la page d'erreur : l'usager peut la
citer, l'administrateur la retrouver.

Confidentialité : ni corps de requête, ni chaîne de requête, ni chemin réel (qui peut porter un jeton de
vérification) ne sont enregistrés : seul le modèle de route (« /verification/<numero>/<jeton> »).
Les paramètres SQL sont déjà masqués dans les messages (hide_parameters).

Robustesse : l'enregistrement ne doit jamais provoquer d'erreur à son tour. Pendant une requête, les
incidents sont mis en attente puis écrits à la fin de la requête, dans une session indépendante, après
l'annulation de la transaction de la requête (qui serait de toute façon annulée) : aucun verrou SQLite
n'est disputé et aucune écriture de la requête n'est validée par erreur. Un échec d'enregistrement est
seulement signalé dans le journal fichier, par un journaliseur distinct (pas de récursion).
"""
import hashlib
import logging
import os
import re
import secrets
import string
import threading
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app, g, has_app_context, has_request_context, request, session
from sqlalchemy.orm import Session

from .extensions import db

ORIGINES = {"SERVEUR": "Serveur", "JOURNAL": "Journal", "HTTP": "Requête HTTP", "NAVIGATEUR": "Navigateur"}
GRAVITES = {"CRITIQUE": "Critique", "ERREUR": "Erreur", "AVERTISSEMENT": "Avertissement"}
STATUTS = {"OUVERT": "Ouvert", "RESOLU": "Résolu", "IGNORE": "Ignoré"}
# Badges : réemploi des couleurs existantes (macro badge de partials/macros.html)
BADGE_GRAVITE = {"CRITIQUE": "ERREUR", "ERREUR": "ALERTE", "AVERTISSEMENT": "INFO"}
BADGE_STATUT = {"OUVERT": "EN_VERIFICATION", "RESOLU": "SUCCES", "IGNORE": "INFO"}

CODES_HTTP_SURVEILLES = {400: "Requête invalide", 403: "Accès refusé", 405: "Méthode non permise",
                         413: "Fichier trop volumineux", 404: "Lien interne cassé"}
MAX_OCCURRENCES = 100              # historique conservé par incident
MAX_PILE = 20_000                  # caractères
# Signalements des navigateurs : point d'entrée ouvert aux visiteurs non connectés, donc borné côté serveur
# (jamais dans la session : elle est conservée dans un cookie que le client peut rejouer).
QUOTA_NAVIGATEUR = (20, 600)                # par adresse IP : 20 signalements par 10 minutes
PLAFOND_NOUVEAUX_NAVIGATEUR = (30, 3600)    # toutes adresses : 30 nouveaux incidents navigateur par heure
PLAFOND_OCCURRENCES_NAVIGATEUR = (300, 600)  # toutes adresses : 300 occurrences navigateur par 10 minutes
MAX_ADRESSES_SUIVIES = 10_000               # mémoire du quota par adresse
CLE_DEBORDEMENT = "PLAFOND_NAVIGATEUR"
TYPE_DEBORDEMENT = "Signalements en excès"
ALPHABET_REFERENCE = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"

journal_interne = logging.getLogger("etatcivil.incidents")   # hors du journaliseur capturé
_garde = threading.local()


# ----------------------------------------------------------------------------
# Modèle
# ----------------------------------------------------------------------------
class Incident(db.Model):
    """Groupe d'occurrences d'une même erreur (classe technique, hors diagramme de classes)."""

    __tablename__ = "incident"
    id = db.Column(db.Integer, primary_key=True)
    empreinte = db.Column(db.String(64), unique=True, nullable=False)
    origine = db.Column(db.String(12), nullable=False)
    gravite = db.Column(db.String(14), nullable=False)
    type_erreur = db.Column(db.String(120), nullable=False)
    message = db.Column(db.String(500), nullable=False, default="")
    lieu = db.Column(db.String(250), nullable=False, default="")          # fichier:ligne dans fonction
    point_entree = db.Column(db.String(200), nullable=False, default="")   # vue Flask ou modèle de route
    code_http = db.Column(db.Integer)
    pile = db.Column(db.Text, nullable=False, default="")                  # dernière pile d'appels
    occurrences = db.Column(db.Integer, nullable=False, default=0)
    premiere_occurrence = db.Column(db.DateTime, nullable=False, default=datetime.now)
    derniere_occurrence = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    statut = db.Column(db.String(8), nullable=False, default="OUVERT", index=True)
    reouvertures = db.Column(db.Integer, nullable=False, default=0)
    date_traitement = db.Column(db.DateTime)
    traite_par_id = db.Column(db.Integer, db.ForeignKey("utilisateur.id", ondelete="SET NULL"))
    note = db.Column(db.String(500), nullable=False, default="")
    traite_par = db.relationship("Utilisateur")
    liste_occurrences = db.relationship("OccurrenceIncident", back_populates="incident", cascade="all, delete-orphan",
                                        order_by="OccurrenceIncident.id.desc()", lazy="dynamic")

    @property
    def libelle_origine(self):
        return ORIGINES.get(self.origine, self.origine)

    @property
    def libelle_gravite(self):
        return GRAVITES.get(self.gravite, self.gravite)

    @property
    def libelle_statut(self):
        return STATUTS.get(self.statut, self.statut)

    @property
    def badge_gravite(self):
        return BADGE_GRAVITE.get(self.gravite, "INFO")

    @property
    def badge_statut(self):
        return BADGE_STATUT.get(self.statut, "INFO")

    @property
    def code(self):
        return f"INC-{self.id:05d}"


class OccurrenceIncident(db.Model):
    """Une survenue d'un incident : date, référence communiquée à l'usager, contexte de la requête."""

    __tablename__ = "occurrence_incident"
    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incident.id", ondelete="CASCADE"), nullable=False, index=True)
    reference = db.Column(db.String(10), nullable=False, index=True)
    date = db.Column(db.DateTime, nullable=False, default=datetime.now)
    utilisateur_id = db.Column(db.Integer, db.ForeignKey("utilisateur.id", ondelete="SET NULL"))
    role = db.Column(db.String(30), nullable=False, default="Anonyme")
    methode = db.Column(db.String(8), nullable=False, default="")
    route = db.Column(db.String(200), nullable=False, default="")
    navigateur = db.Column(db.String(200), nullable=False, default="")
    message = db.Column(db.String(500), nullable=False, default="")
    incident = db.relationship("Incident", back_populates="liste_occurrences")
    utilisateur = db.relationship("Utilisateur")


# ----------------------------------------------------------------------------
# Description d'une erreur
# ----------------------------------------------------------------------------
def _tronquer(valeur, taille):
    valeur = " ".join(str(valeur or "").split()) if taille <= 500 else str(valeur or "")
    return valeur if len(valeur) <= taille else valeur[: taille - 1] + "…"


def nouvelle_reference():
    return "E-" + "".join(secrets.choice(ALPHABET_REFERENCE) for _ in range(6))


def _contexte_requete():
    """Contexte de la requête en cours, sans donnée sensible."""
    if not has_request_context():
        return {"methode": "", "route": "hors requête", "navigateur": "", "utilisateur_id": None, "role": "Système"}
    regle = request.url_rule.rule if request.url_rule is not None else "route inconnue"
    uid = session.get("uid")
    role = "Anonyme"
    if uid:
        from .security import utilisateur_courant
        try:
            user = utilisateur_courant()
            role = user.role_libelle if user is not None else "Anonyme"
        except Exception:                    # session de base inutilisable : le rôle reste inconnu
            role = "Inconnu"
    return {"methode": request.method, "route": regle, "navigateur": _tronquer(request.user_agent.string, 200),
            "utilisateur_id": uid, "role": role}


def _cadre_applicatif(tb):
    """Dernier cadre de la pile situé dans le code de l'application (sinon le dernier cadre)."""
    cadres = traceback.extract_tb(tb) if tb is not None else []
    if not cadres:
        return None
    propres = [c for c in cadres if "/app/" in c.filename.replace("\\", "/") and "site-packages" not in c.filename]
    return (propres or cadres)[-1]


def _chemin_court(fichier):
    fichier = fichier.replace("\\", "/")
    return "app/" + fichier.split("/app/", 1)[1] if "/app/" in fichier else fichier.rsplit("/", 1)[-1]


def _raccourcir_chemins(pile):
    """Chemins relatifs au projet (« app/views/… ») et aux bibliothèques (« …/flask/app.py ») : la pile
    reste lisible et ne révèle pas l'arborescence du serveur."""
    racine = str(Path(__file__).resolve().parent.parent) + os.sep
    pile = pile.replace(racine, "")
    return re.sub(r'File "[^"]*?[/\\](?:site|dist)-packages[/\\]', 'File "…/', pile)


def decrire_exception(exc_info, message_journal=""):
    type_, valeur, tb = exc_info
    cadre = _cadre_applicatif(tb)
    lieu = f"{_chemin_court(cadre.filename)}:{cadre.lineno} dans {cadre.name}" if cadre else ""
    pile = _raccourcir_chemins("".join(traceback.format_exception(type_, valeur, tb)))
    return {"origine": "SERVEUR", "gravite": "CRITIQUE", "type_erreur": type_.__name__,
            "message": str(valeur) or message_journal, "lieu": lieu,
            "cle": f"{type_.__module__}.{type_.__name__}|{_chemin_court(cadre.filename) if cadre else ''}|"
                   f"{cadre.name if cadre else ''}",
            "pile": pile[-MAX_PILE:]}


def empreinte(origine, cle, point_entree):
    return hashlib.sha256(f"{origine}|{cle}|{point_entree}".encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------
# Enregistrement
# ----------------------------------------------------------------------------
def signaler(description, contexte=None):
    """Point d'entrée unique : met l'incident en attente (pendant une requête) ou l'écrit aussitôt.
    Renvoie la référence de l'occurrence, à afficher à l'usager."""
    try:
        contexte = contexte or _contexte_requete()
        reference = nouvelle_reference()
        evenement = {**description, **contexte, "reference": reference, "date": datetime.now()}
        if has_request_context():
            g.setdefault("incidents_en_attente", []).append(evenement)
            g.reference_incident = getattr(g, "reference_incident", None) or reference
        elif has_app_context():
            _ecrire([evenement])
        return reference
    except Exception:                                    # pragma: no cover (défense en profondeur)
        journal_interne.exception("Incident non enregistré")
        return None


def _ecrire(evenements):
    """Écrit les incidents dans une session indépendante (jamais celle de la requête)."""
    if getattr(_garde, "actif", False) or not evenements:
        return
    _garde.actif = True
    try:
        with Session(db.engine) as s:
            for ev in evenements:
                _ecrire_un(s, ev)
            s.commit()
    except Exception:
        journal_interne.exception("Échec de l'enregistrement de %d incident(s)", len(evenements))
    finally:
        _garde.actif = False


def _ecrire_un(s, ev):
    point_entree = _tronquer(ev.get("point_entree") or ev.get("route", ""), 200)
    cle = ev.get("cle") or f"{ev['type_erreur']}|{ev.get('lieu', '')}"
    emp = empreinte(ev["origine"], cle, point_entree)
    incident = s.query(Incident).filter_by(empreinte=emp).one_or_none()
    nouveau = incident is None
    if nouveau:
        incident = Incident(empreinte=emp, origine=ev["origine"], gravite=ev["gravite"],
                            type_erreur=_tronquer(ev["type_erreur"], 120), point_entree=point_entree,
                            code_http=ev.get("code_http"), premiere_occurrence=ev["date"], occurrences=0)
        s.add(incident)
    reouvert = incident.statut == "RESOLU"
    if reouvert:                                          # régression : l'erreur réapparaît après correction
        incident.statut = "OUVERT"
        incident.reouvertures += 1
    incident.occurrences += 1
    incident.derniere_occurrence = ev["date"]
    incident.message = _tronquer(ev.get("message", ""), 500)
    incident.lieu = _tronquer(ev.get("lieu", ""), 250)
    if ev.get("pile"):
        incident.pile = ev["pile"][-MAX_PILE:]
    s.flush()
    s.add(OccurrenceIncident(incident_id=incident.id, reference=ev["reference"], date=ev["date"],
                             utilisateur_id=ev.get("utilisateur_id"), role=_tronquer(ev.get("role"), 30),
                             methode=ev.get("methode", "")[:8], route=_tronquer(ev.get("route", ""), 200),
                             navigateur=ev.get("navigateur", ""), message=_tronquer(ev.get("message", ""), 500)))
    s.flush()
    anciennes = (s.query(OccurrenceIncident.id).filter_by(incident_id=incident.id)
                 .order_by(OccurrenceIncident.id.desc()).offset(MAX_OCCURRENCES).all())
    if anciennes:
        s.query(OccurrenceIncident).filter(OccurrenceIncident.id.in_([a for (a,) in anciennes])) \
            .delete(synchronize_session=False)
    if (nouveau or reouvert) and incident.gravite != "AVERTISSEMENT":
        _alerter_administrateurs(s, incident, reouvert)


def _alerter_administrateurs(s, incident, reouvert):
    from .models import Notification, SuperAdministrateur
    titre = ("Incident réapparu" if reouvert else "Nouvel incident") + f" : {incident.type_erreur}"
    message = (f"{incident.libelle_gravite} ({incident.libelle_origine}) sur {incident.point_entree or 'une page'}"
               f" : {incident.message or 'sans message'}")
    for admin in s.query(SuperAdministrateur).all():
        if admin.est_actif:
            s.add(Notification(destinataire_id=admin.id, titre=_tronquer(titre, 120), message=_tronquer(message, 500),
                               niveau="ERREUR", lien=f"/admin/incidents/{incident.id}"))


def ecrire_incidents_en_attente(_exc=None):
    """Fin de requête : la transaction de la requête est annulée (elle le serait de toute façon par
    Flask-SQLAlchemy), puis les incidents sont écrits dans une session indépendante."""
    evenements = g.pop("incidents_en_attente", None)
    if not evenements:
        return
    try:
        db.session.rollback()
    except Exception:
        journal_interne.exception("Annulation de la transaction de la requête impossible")
    _ecrire(evenements)


class CaptureIncidents(logging.Handler):
    """Gestionnaire du journal de l'application : toute écriture de niveau ERROR devient un incident."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.capture_incidents = True

    def emit(self, record):
        if getattr(_garde, "actif", False):
            return
        try:
            if record.exc_info and record.exc_info[0] is not None:
                description = decrire_exception(record.exc_info, record.getMessage())
                if not getattr(record, "exception_non_traitee", False):
                    description["origine"] = "JOURNAL"
                    description["gravite"] = "ERREUR"
            else:
                lieu = f"{_chemin_court(record.pathname)}:{record.lineno} dans {record.funcName}"
                description = {"origine": "JOURNAL", "gravite": "CRITIQUE" if record.levelno >= logging.CRITICAL
                               else "ERREUR", "type_erreur": f"Journal {record.levelname}",
                               "message": record.getMessage(), "lieu": lieu,
                               "cle": f"{record.pathname}|{record.funcName}|{record.msg}", "pile": ""}
            signaler(description)
        except Exception:                                # pragma: no cover
            journal_interne.exception("Capture d'incident impossible")


def signaler_http(code, description=""):
    """Erreur HTTP révélatrice d'un défaut. Le 404 n'est retenu que s'il provient d'un lien de
    l'application elle-même (lien cassé), et non d'une adresse saisie ou d'un robot."""
    if code not in CODES_HTTP_SURVEILLES or not has_request_context():
        return None
    if code == 404:
        origine_lien = request.referrer or ""
        if not origine_lien.startswith(request.host_url):
            return None
        contexte = _contexte_requete()
        contexte["route"] = _tronquer(request.path, 200)        # aucune route ne correspond : chemin seul
        return signaler({"origine": "HTTP", "gravite": "AVERTISSEMENT", "type_erreur": "HTTP 404",
                         "message": f"Lien interne cassé (page précédente : {_route_de(origine_lien)})",
                         "lieu": "", "cle": f"404|{request.path}", "code_http": 404}, contexte)
    return signaler({"origine": "HTTP", "gravite": "AVERTISSEMENT", "type_erreur": f"HTTP {code}",
                     "message": description or CODES_HTTP_SURVEILLES[code], "lieu": "",
                     "cle": f"{code}", "code_http": code})


def _route_de(url):
    """Modèle de route d'une adresse de l'application (jamais l'adresse réelle, qui peut porter un jeton)."""
    from urllib.parse import urlsplit
    try:
        chemin = urlsplit(url).path or "/"
        regle, _ = current_app.url_map.bind("localhost").match(chemin, return_rule=True)
        return regle.rule
    except Exception:
        return "page inconnue"


def _quota_adresse_atteint():
    """Fenêtre glissante par adresse IP, tenue en mémoire du processus (verrou : serveurs à fils multiples).

    Avec plusieurs processus, chacun tient sa fenêtre : les plafonds globaux, lus en base, bornent le total."""
    etat = current_app.extensions.setdefault("quota_incidents_navigateur",
                                             {"verrou": threading.Lock(), "fenetres": {}})
    maximum, duree = QUOTA_NAVIGATEUR
    maintenant = datetime.now().timestamp()
    adresse = request.remote_addr or "inconnue"
    with etat["verrou"]:
        fenetres = etat["fenetres"]
        fenetre = [t for t in fenetres.get(adresse, ()) if maintenant - t < duree]
        if len(fenetre) >= maximum:
            fenetres[adresse] = fenetre
            return True
        if adresse not in fenetres and len(fenetres) >= MAX_ADRESSES_SUIVIES:
            for cle in [c for c, ts in fenetres.items() if not ts or maintenant - ts[-1] >= duree]:
                del fenetres[cle]
            if len(fenetres) >= MAX_ADRESSES_SUIVIES:      # saturation par rotation d'adresses : refus
                return True
        fenetres[adresse] = fenetre + [maintenant]
        return False


def _plafond_occurrences_atteint():
    maximum, duree = PLAFOND_OCCURRENCES_NAVIGATEUR
    depuis = datetime.now() - timedelta(seconds=duree)
    return (OccurrenceIncident.query.join(Incident)
            .filter(Incident.origine == "NAVIGATEUR", OccurrenceIncident.date >= depuis)
            .count()) >= maximum


def _plafond_nouveaux_atteint():
    maximum, duree = PLAFOND_NOUVEAUX_NAVIGATEUR
    depuis = datetime.now() - timedelta(seconds=duree)
    return (Incident.query.filter(Incident.origine == "NAVIGATEUR", Incident.premiere_occurrence >= depuis,
                                  Incident.type_erreur != TYPE_DEBORDEMENT)
            .count()) >= maximum


def signaler_navigateur(donnees):
    """Erreur JavaScript remontée par app.js. Données réduites et tronquées.

    Trois bornes, toutes côté serveur : quota par adresse IP ; plafond global d'occurrences ; au-delà de
    PLAFOND_NOUVEAUX_NAVIGATEUR nouveaux incidents par heure, les erreurs inédites sont regroupées dans un
    incident unique « Signalements en excès », qui n'alerte qu'une fois. Une saturation volontaire ne peut
    donc ni noyer les super administrateurs sous les notifications ni faire grossir les tables sans fin."""
    if _quota_adresse_atteint() or _plafond_occurrences_atteint():
        return None
    message = _tronquer(donnees.get("message"), 500)
    source = _tronquer(donnees.get("source"), 200)
    if not message or message == "Script error." or source.startswith(("chrome-extension:", "moz-extension:",
                                                                      "safari-extension:")):
        return None                                          # erreur d'une extension ou d'un autre site
    from urllib.parse import urlsplit
    fichier = urlsplit(source).path.rsplit("/", 1)[-1] if source else ""
    ligne, colonne = _entier(donnees.get("ligne")), _entier(donnees.get("colonne"))
    type_erreur = _tronquer(donnees.get("type") or message.split(":", 1)[0], 120) or "Error"
    contexte = _contexte_requete()
    contexte["route"] = _route_de(_tronquer(donnees.get("page"), 300))
    description = {"origine": "NAVIGATEUR", "gravite": "ERREUR", "type_erreur": type_erreur, "message": message,
                   "lieu": f"{fichier}:{ligne}:{colonne}" if fichier else "",
                   "cle": f"{type_erreur}|{fichier}|{ligne}|{message[:120]}",
                   "point_entree": contexte["route"], "pile": _tronquer(donnees.get("pile"), 4000)}
    deja_connu = Incident.query.filter_by(empreinte=empreinte(
        "NAVIGATEUR", description["cle"], _tronquer(description["point_entree"], 200))).first() is not None
    if not deja_connu and _plafond_nouveaux_atteint():
        description = {"origine": "NAVIGATEUR", "gravite": "ERREUR", "type_erreur": TYPE_DEBORDEMENT,
                       "message": _tronquer(f"Plus de {PLAFOND_NOUVEAUX_NAVIGATEUR[0]} nouvelles erreurs navigateur "
                                            f"en une heure : les suivantes sont regroupées ici (saturation "
                                            f"possible). Dernière reçue : {message}", 500),
                       "lieu": "", "cle": CLE_DEBORDEMENT, "point_entree": "/incidents/navigateur", "pile": ""}
    return signaler(description, contexte)


def _entier(valeur):
    try:
        return max(int(valeur), 0)
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------------------
# Consultation et traitement (espace du super administrateur)
# ----------------------------------------------------------------------------
def statistiques():
    depuis = datetime.now() - timedelta(hours=24)
    return {
        "ouverts": Incident.query.filter_by(statut="OUVERT").count(),
        "critiques": Incident.query.filter_by(statut="OUVERT", gravite="CRITIQUE").count(),
        "occurrences_24h": OccurrenceIncident.query.filter(OccurrenceIncident.date >= depuis).count(),
        "resolus": Incident.query.filter_by(statut="RESOLU").count(),
    }


def nombre_ouverts():
    try:
        return Incident.query.filter_by(statut="OUVERT").count()
    except Exception:
        return 0


def changer_statut(incident, statut, admin, note=""):
    if statut not in STATUTS:
        raise ValueError(statut)
    incident.statut = statut
    incident.note = _tronquer(note, 500)
    incident.date_traitement = datetime.now() if statut != "OUVERT" else None
    incident.traite_par_id = admin.id if statut != "OUVERT" else None


def purger_resolus(avant_jours=0):
    """Supprime les incidents résolus (et leurs occurrences) dont le dernier signalement est plus ancien
    que le délai indiqué. Renvoie le nombre d'incidents supprimés."""
    limite = datetime.now() - timedelta(days=avant_jours)
    anciens = Incident.query.filter(Incident.statut == "RESOLU", Incident.derniere_occurrence <= limite).all()
    for incident in anciens:
        db.session.delete(incident)
    return len(anciens)


def installer(app):
    """Branche la capture sur l'application : journal, fin de requête, contexte des gabarits."""
    for ancien in [h for h in app.logger.handlers if getattr(h, "capture_incidents", False)]:
        app.logger.removeHandler(ancien)
    app.logger.addHandler(CaptureIncidents())
    if app.logger.level == logging.NOTSET or app.logger.level > logging.ERROR:
        app.logger.setLevel(logging.WARNING)
    app.teardown_request(ecrire_incidents_en_attente)
