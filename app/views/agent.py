"""Espace de l'agent d'état civil : demandes (BF5), rendez-vous (BF4), justificatifs (BF8)."""
from datetime import date, timedelta

from flask import (Blueprint, abort, current_app, flash, redirect, render_template, request,
                   send_from_directory, url_for)
from ..extensions import db
from ..models import (ActeNaissance, AgentEtatCivil, Creneau, Demande, Justificatif, PERMISSION_VALIDER_JUSTIFICATIF,
                      Rattachement, RendezVous, StatutDemande, StatutJustificatif, StatutRattachement,
                      StatutRdv)
from ..security import role_requis, utilisateur_courant
from ..services import (ErreurMetier, actualiser_actes_apres_justificatif, journaliser, notifier, ouvrir_creneaux,
                        rejeter_demande, rendre_disponible, valider_dossier, verifier_formalites)
from ..utils import parse_date, parse_heure, texte
from .auth import chemin_interne

bp = Blueprint("agent", __name__)
POUR_PAGE = 10
MOTIF_MAX = 400          # comme l'attribut maxlength des formulaires de rejet


def _agent():
    return utilisateur_courant()


def _motif():
    """Motif de rejet saisi par l'agent, borné : il est notifié au citoyen et journalisé."""
    return (request.form.get("motif") or "")[:MOTIF_MAX]


def _retour(defaut):
    cible = request.form.get("retour", "")
    return cible if cible.startswith("/agent/") and chemin_interne(cible) else defaut


# ----------------------------------------------------------------------------
# Tableau de bord
# ----------------------------------------------------------------------------
@bp.route("/")
@role_requis(AgentEtatCivil)
def tableau():
    compte = {s: Demande.query.filter_by(statut=s).count() for s in StatutDemande}
    rdv_jour = (RendezVous.query
                .join(Creneau, RendezVous.creneau_id == Creneau.id)
                .filter(Creneau.date == date.today(), RendezVous.statut != StatutRdv.ANNULE)
                .order_by(Creneau.heure_debut).all())
    dernieres = Demande.query.order_by(Demande.date_depot.desc()).limit(6).all()
    en_attente = Justificatif.query.filter_by(statut=StatutJustificatif.EN_ATTENTE).count()
    rattachements = Rattachement.query.filter_by(statut=StatutRattachement.EN_ATTENTE).count()
    return render_template("agent/tableau.html", compte=compte, rdv_jour=rdv_jour,
                           dernieres=dernieres, en_attente=en_attente, StatutDemande=StatutDemande,
                           aujourdhui=date.today(), rattachements=rattachements)


# ----------------------------------------------------------------------------
# Demandes : consulter, rechercher par référence, traiter
# ----------------------------------------------------------------------------
@bp.route("/demandes")
@role_requis(AgentEtatCivil)
def demandes():
    q = texte(request.args.get("q"), 40).upper()
    statut_code = request.args.get("statut", "")
    type_code = request.args.get("type", "")
    requete = Demande.query
    if q:
        requete = requete.filter(Demande.reference.like(f"%{q}%"))
    if statut_code in StatutDemande.__members__:
        requete = requete.filter(Demande.statut == StatutDemande[statut_code])
    if type_code in ("naissance", "mariage"):
        requete = requete.filter(Demande.type == type_code)
    total = requete.count()
    page = max(request.args.get("page", 1, type=int), 1)
    liste = (requete.order_by(Demande.date_depot.desc())
             .offset((page - 1) * POUR_PAGE).limit(POUR_PAGE).all())
    compte = {s: Demande.query.filter_by(statut=s).count() for s in StatutDemande}
    # Maquette 14 : liste et détail côte à côte sur ordinateur (?sel=<id>) ; sur téléphone, le
    # détail occupe l'écran et la liste est masquée par la feuille de style.
    sel = db.session.get(Demande, request.args.get("sel", type=int) or 0)
    return render_template("agent/demandes.html", demandes=liste, q=q, statut=statut_code,
                           type_demande=type_code, page=page, total=total, pour_page=POUR_PAGE,
                           compte=compte, StatutDemande=StatutDemande, sel=sel)


@bp.route("/demandes/<int:demande_id>")
@role_requis(AgentEtatCivil)
def demande(demande_id):
    d = db.session.get(Demande, demande_id) or abort(404)
    return render_template("agent/demande.html", d=d, StatutDemande=StatutDemande)


def _action_demande(demande_id, action, message):
    d = db.session.get(Demande, demande_id) or abort(404)
    try:
        action(d, _agent())
        db.session.commit()
        flash(message.format(ref=d.reference), "ok")
    except ErreurMetier as e:
        db.session.rollback()
        flash(str(e), "erreur")
    return redirect(_retour(url_for("agent.demande", demande_id=demande_id)))


@bp.route("/demandes/<int:demande_id>/formalites", methods=["POST"])
@role_requis(AgentEtatCivil)
def formalites(demande_id):
    if not request.form.get("formalites_ok"):
        flash("Cochez la case pour confirmer que les formalités administratives et financières "
              "ont été accomplies en présentiel.", "erreur")
        return redirect(_retour(url_for("agent.demande", demande_id=demande_id)))
    return _action_demande(demande_id, verifier_formalites,
                           "Formalités vérifiées pour la demande {ref}.")


@bp.route("/demandes/<int:demande_id>/valider", methods=["POST"])
@role_requis(AgentEtatCivil)
def valider(demande_id):
    return _action_demande(demande_id, lambda d, a: valider_dossier(d, a),
                           "Dossier {ref} validé : l'acte est établi.")


@bp.route("/demandes/<int:demande_id>/disponible", methods=["POST"])
@role_requis(AgentEtatCivil)
def disponible(demande_id):
    return _action_demande(demande_id, rendre_disponible,
                           "L'acte de la demande {ref} est maintenant disponible pour le citoyen.")


@bp.route("/demandes/<int:demande_id>/rejeter", methods=["POST"])
@role_requis(AgentEtatCivil)
def rejeter(demande_id):
    motif = _motif()
    return _action_demande(demande_id, lambda d, a: rejeter_demande(d, a, motif),
                           "La demande {ref} a été rejetée.")


# ----------------------------------------------------------------------------
# Rendez-vous et disponibilités (BF4)
# ----------------------------------------------------------------------------
@bp.route("/rendez-vous")
@role_requis(AgentEtatCivil)
def rendez_vous():
    base = parse_date(request.args.get("semaine")) or date.today()
    lundi = base - timedelta(days=base.weekday())
    jours = [lundi + timedelta(days=i) for i in range(5)]
    creneaux = Creneau.query.filter(Creneau.date >= jours[0], Creneau.date <= jours[-1]).all()
    heures = sorted({c.heure_debut for c in creneaux})
    grille = {(c.date, c.heure_debut): c for c in creneaux}
    jour = parse_date(request.args.get("jour"))
    if jour not in jours:
        jour = date.today() if date.today() in jours else jours[0]
    du_jour = sorted((c for c in creneaux if c.date == jour), key=lambda c: c.heure_debut)
    return render_template("agent/rendez_vous.html", jours=jours, heures=heures, grille=grille,
                           jour=jour, du_jour=du_jour, lundi=lundi,
                           precedente=lundi - timedelta(days=7), suivante=lundi + timedelta(days=7),
                           aujourdhui=date.today(), StatutRdv=StatutRdv)


@bp.route("/creneaux/ouvrir", methods=["POST"])
@role_requis(AgentEtatCivil)
def creneaux_ouvrir():
    f = request.form
    d1, d2 = parse_date(f.get("date_debut")), parse_date(f.get("date_fin") or f.get("date_debut"))
    h1, h2 = parse_heure(f.get("heure_debut")), parse_heure(f.get("heure_fin"))
    if not (d1 and d2 and h1 and h2):
        flash("Renseignez les dates et les heures.", "erreur")
        return redirect(_retour(url_for("agent.rendez_vous")))
    try:
        crees = ouvrir_creneaux(d1, d2, h1, h2, f.get("pas", 30, type=int), f.get("capacite", 3, type=int))
        journaliser(_agent(), "CRENEAUX_OUVERTS",
                    f"{crees} créneau(x) du {d1:%d/%m/%Y} au {d2:%d/%m/%Y}")
        db.session.commit()
        flash(f"{crees} créneau(x) ouvert(s).", "ok")
    except ErreurMetier as e:
        db.session.rollback()
        flash(str(e), "erreur")
    return redirect(_retour(url_for("agent.rendez_vous", semaine=d1.isoformat())))


@bp.route("/creneaux/<int:creneau_id>/basculer", methods=["POST"])
@role_requis(AgentEtatCivil)
def creneau_basculer(creneau_id):
    c = db.session.get(Creneau, creneau_id) or abort(404)
    c.ferme = not c.ferme
    journaliser(_agent(), "CRENEAU_FERME" if c.ferme else "CRENEAU_ROUVERT",
                f"{c.date:%d/%m/%Y} {c.heure_debut:%H:%M}")
    db.session.commit()
    flash("Créneau fermé : plus aucune réservation possible." if c.ferme else "Créneau rouvert.", "info")
    return redirect(_retour(url_for("agent.rendez_vous")))


@bp.route("/creneaux/<int:creneau_id>/capacite", methods=["POST"])
@role_requis(AgentEtatCivil)
def creneau_capacite(creneau_id):
    c = db.session.get(Creneau, creneau_id) or abort(404)
    delta = 1 if request.form.get("delta", type=int, default=1) > 0 else -1
    nouvelle = c.capacite + delta
    if nouvelle < max(c.places_prises, 1) or nouvelle > 20:
        flash("Capacité impossible : elle doit couvrir les réservations existantes (1 à 20).", "erreur")
    else:
        c.capacite = nouvelle
        journaliser(_agent(), "CAPACITE_MODIFIEE",
                    f"{c.date:%d/%m/%Y} {c.heure_debut:%H:%M} : {nouvelle} place(s)")
        db.session.commit()
    return redirect(_retour(url_for("agent.rendez_vous")))


@bp.route("/rdv/<int:rdv_id>/honorer", methods=["POST"])
@role_requis(AgentEtatCivil)
def rdv_honorer(rdv_id):
    r = db.session.get(RendezVous, rdv_id) or abort(404)
    if r.est_actif:
        r.statut = StatutRdv.HONORE
        journaliser(_agent(), "RDV_HONORE", f"Demande {r.demande.reference}")
        db.session.commit()
        flash("Citoyen marqué comme présent.", "ok")
    return redirect(_retour(url_for("agent.rendez_vous")))


# ----------------------------------------------------------------------------
# Dissolutions : justificatifs de décès et de divorce (BF8, RG9 à RG11)
# ----------------------------------------------------------------------------
@bp.route("/dissolutions")
@role_requis(AgentEtatCivil)
def dissolutions():
    q = "".join(ch for ch in request.args.get("q", "") if ch.isalnum() or ch in " -").strip()
    liste = Justificatif.query.order_by(Justificatif.date_depot.desc()).all()
    if q:
        bas = q.casefold().replace(" ", "")

        def correspond(j):
            champs = [j.mariage.numero, j.mariage.epoux.nom_complet, j.mariage.epouse.nom_complet,
                      j.mariage.epoux.numero_cni or "", j.mariage.epouse.numero_cni or ""]
            return any(bas in c.casefold().replace(" ", "") for c in champs)
        liste = [j for j in liste if correspond(j)]
    en_attente = [j for j in liste if j.statut == StatutJustificatif.EN_ATTENTE]
    traites = [j for j in liste if j.statut != StatutJustificatif.EN_ATTENTE]
    return render_template("agent/dissolutions.html", en_attente=en_attente, traites=traites, q=q,
                           autorise=_agent().a_permission(PERMISSION_VALIDER_JUSTIFICATIF))


@bp.route("/justificatifs/<int:justificatif_id>/traiter", methods=["POST"])
@role_requis(AgentEtatCivil)
def justificatif_traiter(justificatif_id):
    j = db.session.get(Justificatif, justificatif_id) or abort(404)
    agent = _agent()
    if not agent.a_permission(PERMISSION_VALIDER_JUSTIFICATIF):
        abort(403, "Vous n'avez pas la permission de traiter les justificatifs : le super administrateur "
                   "doit vous l'attribuer (RG11).")
    decision = request.form.get("decision")
    try:
        if decision == "valider":
            if not request.form.get("original_verifie"):
                raise ErreurMetier("Cochez la case pour confirmer la vérification du document.")
            dissous = j.valider(agent)
            actualiser_actes_apres_justificatif(j, dissous)   # mentions marginales : nouvelle signature (RG14)
            journaliser(agent, "JUSTIFICATIF_VALIDE",
                        f"{j.type.name} · mariage(s) {', '.join(m.numero for m in dissous)} → {j.mariage.etat.value}")
            for m in dissous:
                for personne in m.conjoints:
                    notifier(personne.compte, "Mariage dissous",
                             f"Le mariage {m.numero} est {m.etat.value.lower()} : "
                             "la situation matrimoniale est mise à jour.",
                             "INFO", url_for("citoyen.situation"))
            message = "Justificatif validé : le mariage est dissous et les conjoints sont libérés du blocage."
        elif decision == "rejeter":
            j.rejeter(agent, _motif())
            journaliser(agent, "JUSTIFICATIF_REJETE", f"{j.type.name} · mariage {j.mariage.numero}")
            notifier(j.deposant, "Justificatif rejeté", f"Votre justificatif pour le mariage {j.mariage.numero} "
                     f"est rejeté : {j.motif_rejet}", "ERREUR", url_for("citoyen.justificatifs"))
            message = "Justificatif rejeté. Le motif sera visible par le citoyen."
        else:
            abort(400)
        db.session.commit()
        flash(message, "ok")
    except (ErreurMetier, ValueError) as e:
        db.session.rollback()
        flash(str(e), "erreur")
    return redirect(url_for("agent.dissolutions"))


@bp.route("/justificatifs/<int:justificatif_id>/fichier")
@role_requis(AgentEtatCivil)
def justificatif_fichier(justificatif_id):
    j = db.session.get(Justificatif, justificatif_id) or abort(404)
    return send_from_directory(current_app.config["UPLOAD_DIR"], j.nom_fichier,
                               download_name=j.nom_original, as_attachment=False)


# ----------------------------------------------------------------------------
# Rattachements : confirmation, au guichet, du lien entre un compte et un dossier existant
# ----------------------------------------------------------------------------
@bp.route("/rattachements")
@role_requis(AgentEtatCivil)
def rattachements():
    en_attente = (Rattachement.query.filter_by(statut=StatutRattachement.EN_ATTENTE)
                  .order_by(Rattachement.date_demande).all())
    traites = (Rattachement.query.filter(Rattachement.statut != StatutRattachement.EN_ATTENTE)
               .order_by(Rattachement.date_traitement.desc()).limit(20).all())
    actes = {r.dossier_id: ActeNaissance.query.filter_by(personne_id=r.dossier_id).all()
             for r in en_attente}
    return render_template("agent/rattachements.html", en_attente=en_attente, traites=traites, actes=actes)


@bp.route("/rattachements/<int:rattachement_id>/traiter", methods=["POST"])
@role_requis(AgentEtatCivil)
def rattachement_traiter(rattachement_id):
    r = db.session.get(Rattachement, rattachement_id) or abort(404)
    agent = _agent()
    decision = request.form.get("decision")
    try:
        if decision == "valider":
            if not request.form.get("cni_verifiee"):
                raise ErreurMetier("Cochez la case pour confirmer la vérification de la CNI originale.")
            r.valider(agent)
            journaliser(agent, "RATTACHEMENT_VALIDE", f"{r.citoyen.login} ↔ dossier de {r.dossier.nom_complet}")
            notifier(r.citoyen, "Rattachement confirmé", "Votre compte est relié à votre dossier : "
                     "vos actes sont maintenant accessibles.", "SUCCES", url_for("citoyen.actes"))
            message = "Rattachement confirmé : le citoyen accède maintenant à son dossier et à ses actes."
        elif decision == "rejeter":
            r.rejeter(agent, _motif())
            journaliser(agent, "RATTACHEMENT_REJETE", f"{r.citoyen.login} · {r.motif_rejet[:100]}")
            notifier(r.citoyen, "Rattachement refusé", f"Motif : {r.motif_rejet}", "ERREUR", url_for("citoyen.profil"))
            message = "Rattachement refusé. Le motif sera visible par le citoyen."
        else:
            abort(400)
        db.session.commit()
        flash(message, "ok")
    except (ErreurMetier, ValueError) as e:
        db.session.rollback()
        flash(str(e), "erreur")
    return redirect(url_for("agent.rattachements"))
