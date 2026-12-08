"""Espace citoyen : demandes (BF2, BF3), rendez-vous (BF4), actes (BF6),
situation matrimoniale et justificatifs (BF7, BF8)."""
import calendar
from datetime import date, datetime

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template,
                   request, send_from_directory, url_for)

from ..extensions import db
from ..models import (Acte, AgentEtatCivil, Citoyen, Creneau, Demande,
                      DemandeMariage, DemandeNaissance, Justificatif, Mariage, Personne,
                      RegimeMatrimonial, RendezVous, Sexe, StatutDemande, StatutJustificatif,
                      StatutRdv, TypeJustificatif, AGE_MINIMAL_MARIAGE)
from ..security import role_requis, utilisateur_courant
from ..services import (annuler_rendez_vous, enregistrer_fichier, generer_reference_demande,
                        obtenir_ou_creer_personne, prendre_rendez_vous)
from ..pdf import generer_pdf_acte
from ..services import journaliser, notifier, notifier_agents_autorises
from ..utils import (CENTRE_PAR_DEFAUT, CENTRES, ErreurAcces, ErreurMetier, cni_valide, nettoyer_cni,
                     parse_date, parse_heure, texte)

bp = Blueprint("citoyen", __name__)

LIENS_DECLARANT = ["Père", "Mère", "Autre membre de la famille", "Tuteur légal"]
RANG = {StatutDemande.ENREGISTREE: 0, StatutDemande.RDV_PRIS: 1, StatutDemande.EN_VERIFICATION: 2,
        StatutDemande.VALIDEE: 3, StatutDemande.ACTE_DISPONIBLE: 4}


def _moi():
    return utilisateur_courant()


ENDPOINTS_AUTORISES_EN_ATTENTE = {"citoyen.accueil", "citoyen.profil"}


@bp.before_request
def _suspendre_si_rattachement_en_attente():
    """Tant qu'un agent n'a pas confirmé le rattachement au dossier existant, le compte reste limité."""
    u = utilisateur_courant()
    if isinstance(u, Citoyen) and u.rattachement_en_attente \
            and request.endpoint not in ENDPOINTS_AUTORISES_EN_ATTENTE:
        flash("Votre rattachement est en attente de confirmation par un agent : cette page est "
              "temporairement indisponible.", "info")
        return redirect(url_for("citoyen.accueil"))


def _demande_du_citoyen(demande_id):
    demande = db.session.get(Demande, demande_id)
    if demande is None or demande.citoyen_id != _moi().id:
        abort(404)
    return demande


# ----------------------------------------------------------------------------
# Accueil et suivi des demandes
# ----------------------------------------------------------------------------
@bp.route("/accueil")
@role_requis(Citoyen)
def accueil():
    u = _moi()
    demandes = (Demande.query.filter_by(citoyen_id=u.id)
                .order_by(Demande.date_depot.desc()).limit(4).all())
    toutes = Demande.query.filter_by(citoyen_id=u.id).all()
    rdv_a_venir = (RendezVous.query.join(Demande, RendezVous.demande_id == Demande.id)
                   .join(Creneau, RendezVous.creneau_id == Creneau.id)
                   .filter(Demande.citoyen_id == u.id, Creneau.date >= date.today(),
                           RendezVous.statut.in_([StatutRdv.PLANIFIE, StatutRdv.CONFIRME])).count())
    return render_template("citoyen/accueil.html", demandes=demandes, prochain=_prochain_rdv(u),
                           en_cours=sum(1 for d in toutes if not d.est_terminee), nb_rdv=rdv_a_venir,
                           nb_actes=len(Acte.trouver_actes_disponibles(u))
                           + len(Acte.trouver_actes_disponibles(u, inclure_enfants=True)))


def _prochain_rdv(u):
    return (RendezVous.query
            .join(Demande, RendezVous.demande_id == Demande.id)
            .join(Creneau, RendezVous.creneau_id == Creneau.id)
            .filter(Demande.citoyen_id == u.id,
                    RendezVous.statut.in_([StatutRdv.PLANIFIE, StatutRdv.CONFIRME]),
                    Creneau.date >= date.today())
            .order_by(Creneau.date, Creneau.heure_debut).first())


@bp.route("/demandes")
@role_requis(Citoyen)
def demandes():
    filtre = request.args.get("filtre", "toutes")
    requete = Demande.query.filter_by(citoyen_id=_moi().id)
    toutes = requete.order_by(Demande.date_depot.desc()).all()
    if filtre == "cours":
        liste = [d for d in toutes if not d.est_terminee]
    elif filtre == "terminees":
        liste = [d for d in toutes if d.est_terminee]
    else:
        filtre, liste = "toutes", toutes
    return render_template("citoyen/demandes.html", demandes=liste, filtre=filtre)


def _etapes(d):
    rang = RANG.get(d.statut)
    rdv = d.rendez_vous[0] if d.rendez_vous else None

    def etat(requis):
        if rang is None:
            return "fait"
        return "fait" if rang >= requis else ("courant" if rang == requis - 1 else "avenir")

    etapes = [
        {"titre": "Demande enregistrée", "date": d.date_depot, "etat": "fait", "aide": ""},
        {"titre": "Rendez-vous pris", "date": rdv.date_creation if rdv else None, "etat": etat(1),
         "aide": "Choisissez une date au centre d'état civil" if rang == 0 else ""},
    ]
    if d.statut == StatutDemande.REJETEE:
        etapes.append({"titre": "Dossier rejeté", "date": None, "etat": "rejet", "aide": d.motif_rejet or ""})
        return etapes
    etapes += [
        {"titre": "Formalités vérifiées par l'agent", "date": d.date_formalites, "etat": etat(2),
         "aide": "En attente de votre passage au service" if rang == 1 else ""},
        {"titre": "Dossier validé", "date": d.date_validation, "etat": etat(3),
         "aide": "Votre dossier est examiné par un agent" if rang == 2 else ""},
        {"titre": "Acte disponible", "date": d.date_disponibilite, "etat": etat(4),
         "aide": "L'acte va être rendu disponible" if rang == 3 else ""},
    ]
    return etapes


@bp.route("/demandes/<int:demande_id>")
@role_requis(Citoyen)
def demande_detail(demande_id):
    d = _demande_du_citoyen(demande_id)
    return render_template("citoyen/demande_detail.html", d=d, etapes=_etapes(d), RANG=RANG)


@bp.route("/demandes/nouvelle")
@role_requis(Citoyen)
def nouvelle_demande():
    """Choix du type d'acte demandé (maquette 05)."""
    return render_template("citoyen/nouvelle_demande.html")


# ----------------------------------------------------------------------------
# Nouvelle demande de naissance (5 étapes)
# ----------------------------------------------------------------------------
def _parent_depuis_form(form, prefixe, sexe, obligatoire):
    """Lit un parent saisi au formulaire. Retourne (Personne | None, erreurs)."""
    nom = texte(form.get(f"{prefixe}_nom"), 80).upper()
    prenoms = texte(form.get(f"{prefixe}_prenoms"), 120)
    date_n = parse_date(form.get(f"{prefixe}_date"))
    lieu = texte(form.get(f"{prefixe}_lieu"), 120)
    cni = nettoyer_cni(form.get(f"{prefixe}_cni"))
    libelle = "du père" if prefixe == "pere" else "de la mère"
    if not any([nom, prenoms, form.get(f"{prefixe}_date"), lieu, cni]) and not obligatoire:
        return None
    if not (nom and prenoms and date_n and lieu):
        raise ErreurMetier(f"Renseignez le nom, les prénoms, la date et le lieu de naissance {libelle}.")
    if date_n > date.today():
        raise ErreurMetier(f"La date de naissance {libelle} est invalide.")
    if cni and not cni_valide(cni):
        raise ErreurMetier(f"Le numéro de CNI {libelle} doit contenir 8 à 12 chiffres.")
    return obtenir_ou_creer_personne(cni or None, nom, prenoms, sexe, date_n, lieu)


def _valeurs_naissance_par_defaut(u):
    p = u.personne
    valeurs = {"parent_moi": "1", "centre": CENTRE_PAR_DEFAUT,
               "declarant_lien": "Père" if p.sexe == Sexe.MASCULIN else "Mère"}
    prefixe = "pere" if p.sexe == Sexe.MASCULIN else "mere"
    valeurs.update({f"{prefixe}_nom": p.nom, f"{prefixe}_prenoms": p.prenoms,
                    f"{prefixe}_date": p.date_naissance.isoformat(), f"{prefixe}_lieu": p.lieu_naissance,
                    f"{prefixe}_cni": p.numero_cni or ""})
    return valeurs


@bp.route("/demandes/naissance/nouvelle", methods=["GET", "POST"])
@role_requis(Citoyen)
def nouvelle_naissance():
    u = _moi()
    form, erreur, etape = _valeurs_naissance_par_defaut(u), None, 0
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            demande = _creer_demande_naissance(u, request.form)
            _notifier_depot(u, demande)
            db.session.commit()
            flash(f"Demande enregistrée. Référence : {demande.reference}. L'acte n'est pas encore "
                  "disponible : prenez rendez-vous pour les formalités au service.", "ok")
            return redirect(url_for("citoyen.demande_detail", demande_id=demande.id))
        except ErreurMetier as e:
            db.session.rollback()
            erreur, etape = str(e), 4
    return render_template("citoyen/nouvelle_naissance.html", form=form, erreur=erreur,
                           etape=etape, liens=LIENS_DECLARANT, today=date.today().isoformat())


def _notifier_depot(u, demande):
    notifier(u, "Demande enregistrée",
             f"Votre demande d'acte de {demande.libelle_type.lower()} est enregistrée sous la référence "
             f"{demande.reference}. Prenez rendez-vous pour les formalités au centre.", "SUCCES",
             url_for("citoyen.demande_detail", demande_id=demande.id))


def _creer_demande_naissance(u, form):
    nom = texte(form.get("enfant_nom"), 80).upper()
    prenoms = texte(form.get("enfant_prenoms"), 120)
    sexe_code = form.get("enfant_sexe")
    date_n = parse_date(form.get("enfant_date"))
    heure = parse_heure(form.get("enfant_heure"))
    lieu = texte(form.get("enfant_lieu"), 120)
    if not (nom and prenoms and lieu) or sexe_code not in ("M", "F") or date_n is None or heure is None:
        raise ErreurMetier("Renseignez le nom, les prénoms, le sexe, la date, l'heure et le lieu de naissance "
                           "de l'enfant.")
    if date_n > date.today():
        raise ErreurMetier("La date de naissance de l'enfant ne peut pas être dans le futur.")
    lien = form.get("declarant_lien", "")
    if lien not in LIENS_DECLARANT:
        raise ErreurMetier("Indiquez le lien du déclarant avec l'enfant.")
    centre = form.get("centre", CENTRE_PAR_DEFAUT)
    if centre not in CENTRES:
        raise ErreurMetier("Centre d'état civil invalide.")
    sexe_enfant = Sexe.MASCULIN if sexe_code == "M" else Sexe.FEMININ

    moi_parent = bool(form.get("parent_moi"))
    if moi_parent:
        pere = (u.personne if u.personne.sexe == Sexe.MASCULIN
                else _parent_depuis_form(form, "pere", Sexe.MASCULIN, False))
        mere = u.personne if u.personne.sexe == Sexe.FEMININ else _parent_depuis_form(form, "mere", Sexe.FEMININ, True)
    else:
        pere = _parent_depuis_form(form, "pere", Sexe.MASCULIN, False)
        mere = _parent_depuis_form(form, "mere", Sexe.FEMININ, True)

    # une même demande ne doit pas être déposée deux fois
    doublons = (DemandeNaissance.query.filter(DemandeNaissance.statut != StatutDemande.REJETEE)
                .filter_by(date_naissance_enfant=date_n).all())
    for d in doublons:
        if d.enfant and d.enfant.nom == nom and d.enfant.prenoms.casefold() == prenoms.casefold():
            raise ErreurMetier(f"Une demande existe déjà pour cet enfant (référence {d.reference}).")

    enfant = Personne(nom=nom, prenoms=prenoms, sexe=sexe_enfant, date_naissance=date_n,
                      lieu_naissance=lieu, pere=pere, mere=mere)
    demande = DemandeNaissance(
        reference=generer_reference_demande("naissance"), citoyen=u, enfant=enfant,
        date_naissance_enfant=date_n, heure_naissance=heure, lieu_naissance_enfant=lieu,
        declarant_lien=lien, observations=texte(form.get("observations"), 500), centre=centre)
    db.session.add_all([enfant, demande])
    db.session.flush()
    return demande


# ----------------------------------------------------------------------------
# Nouvelle demande de mariage (4 étapes) avec contrôle de la situation matrimoniale
# ----------------------------------------------------------------------------
def _epoux_depuis_form(form, prefixe, sexe, libelle):
    cni = nettoyer_cni(form.get(f"{prefixe}_cni"))
    nom = texte(form.get(f"{prefixe}_nom"), 80).upper()
    prenoms = texte(form.get(f"{prefixe}_prenoms"), 120)
    date_n = parse_date(form.get(f"{prefixe}_date"))
    lieu = texte(form.get(f"{prefixe}_lieu"), 120)
    if not (nom and prenoms and lieu) or date_n is None:
        raise ErreurMetier(f"Renseignez toutes les informations {libelle}.")
    if date_n > date.today():
        raise ErreurMetier(f"La date de naissance {libelle} est invalide.")
    if not cni_valide(cni):
        raise ErreurMetier(f"Le numéro de CNI {libelle} doit contenir 8 à 12 chiffres.")
    return obtenir_ou_creer_personne(cni, nom, prenoms, sexe, date_n, lieu)


@bp.route("/demandes/mariage/nouvelle", methods=["GET", "POST"])
@role_requis(Citoyen)
def nouvelle_mariage():
    u = _moi()
    p = u.personne
    form = {"centre": CENTRE_PAR_DEFAUT, "regime": "MONOGAMIE"}
    prefixe_moi = "epoux" if p.sexe == Sexe.MASCULIN else "epouse"
    form.update({f"{prefixe_moi}_cni": p.numero_cni or "", f"{prefixe_moi}_nom": p.nom,
                 f"{prefixe_moi}_prenoms": p.prenoms, f"{prefixe_moi}_date": p.date_naissance.isoformat(),
                 f"{prefixe_moi}_lieu": p.lieu_naissance})
    erreur, marche, etape = None, None, 0
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            demande = _creer_demande_mariage(u, request.form)
            _notifier_depot(u, demande)
            db.session.commit()
            flash(f"Demande enregistrée. Référence : {demande.reference}. La situation matrimoniale "
                  "des deux futurs époux a été vérifiée.", "ok")
            return redirect(url_for("citoyen.demande_detail", demande_id=demande.id))
        except ErreurMetier as e:
            db.session.rollback()
            erreur, etape = str(e), 3
            marche = getattr(e, "marche", None)
    return render_template("citoyen/nouvelle_mariage.html", form=form, erreur=erreur, marche=marche,
                           etape=etape, today=date.today().isoformat())


class RefusMatrimonial(ErreurMetier):
    def __init__(self, motif, marche):
        super().__init__(motif)
        self.marche = marche


def _creer_demande_mariage(u, form):
    epoux = _epoux_depuis_form(form, "epoux", Sexe.MASCULIN, "du futur époux")
    epouse = _epoux_depuis_form(form, "epouse", Sexe.FEMININ, "de la future épouse")
    if epoux.id is not None and epoux.id == epouse.id:
        raise ErreurMetier("Les deux futurs époux doivent être deux personnes différentes.")
    # Contrôlé avant la situation matrimoniale : un tiers ne peut pas sonder celle d'autrui.
    if u.personne_id not in (epoux.id, epouse.id):
        raise ErreurMetier("Vous devez être l'un des deux futurs époux pour déposer une demande de mariage. "
                           "Vérifiez votre numéro de CNI.")
    regime_code = form.get("regime", "")
    if regime_code not in RegimeMatrimonial.__members__:
        raise ErreurMetier("Choisissez le régime matrimonial.")
    regime = RegimeMatrimonial[regime_code]
    date_c = parse_date(form.get("date_celebration"))
    if date_c is None or date_c < date.today():
        raise ErreurMetier("La date de célébration prévue doit être aujourd'hui ou dans le futur.")
    centre = form.get("centre", CENTRE_PAR_DEFAUT)
    if centre not in CENTRES:
        raise ErreurMetier("Centre d'état civil invalide.")
    for personne in (epoux, epouse):
        if personne.age_au(date_c) < AGE_MINIMAL_MARIAGE:
            raise ErreurMetier(f"{personne.nom_complet} n'aura pas {AGE_MINIMAL_MARIAGE} ans à la date de "
                               f"célébration : chaque futur époux doit avoir au moins {AGE_MINIMAL_MARIAGE} ans.")

    # Contrôle automatique de la situation matrimoniale avant l'enregistrement (RG5 à RG8)
    for personne in (epoux, epouse):
        autorise, motif, marche = personne.peut_se_marier(regime)
        if not autorise:
            raise RefusMatrimonial(motif, marche)

    demande = DemandeMariage(
        reference=generer_reference_demande("mariage"), citoyen=u, epoux=epoux, epouse=epouse,
        regime=regime, date_celebration=date_c, lieu_celebration=centre, centre=centre)
    db.session.add(demande)
    db.session.flush()
    return demande


# ----------------------------------------------------------------------------
# Rendez-vous (BF4)
# ----------------------------------------------------------------------------
@bp.route("/rendez-vous")
@role_requis(Citoyen)
def rendez_vous():
    u = _moi()
    demandes = Demande.query.filter_by(citoyen_id=u.id).order_by(Demande.date_depot.desc()).all()
    a_venir, passes = [], []
    for d in demandes:
        for r in d.rendez_vous:
            futur = r.est_actif and r.creneau.date >= date.today()
            (a_venir if futur else passes).append(r)
    a_venir.sort(key=lambda r: (r.creneau.date, r.creneau.heure_debut))
    passes.sort(key=lambda r: (r.creneau.date, r.creneau.heure_debut), reverse=True)
    sans_rdv = [d for d in demandes if d.statut == StatutDemande.ENREGISTREE and d.rdv_actif is None]
    return render_template("citoyen/rendez_vous.html", a_venir=a_venir, passes=passes[:6], sans_rdv=sans_rdv)


def _grille_mois(annee, mois, jours_ouverts):
    cal = calendar.Calendar(firstweekday=0)
    semaines = []
    for semaine in cal.monthdatescalendar(annee, mois):
        semaines.append([{"date": d, "dans_mois": d.month == mois, "dispo": d in jours_ouverts}
                         for d in semaine])
    return semaines


@bp.route("/rendez-vous/prendre", methods=["GET", "POST"])
@role_requis(Citoyen)
def prendre_rdv():
    u = _moi()
    demandes_eligibles = [d for d in Demande.query.filter_by(citoyen_id=u.id)
                          .order_by(Demande.date_depot.desc()).all()
                          if d.statut in (StatutDemande.ENREGISTREE, StatutDemande.RDV_PRIS)]
    if request.method == "POST":
        demande = _demande_du_citoyen(request.form.get("demande_id", type=int) or 0)
        creneau = db.session.get(Creneau, request.form.get("creneau_id", type=int) or 0)
        if creneau is None:
            flash("Choisissez un créneau.", "erreur")
            return redirect(url_for("citoyen.prendre_rdv", demande=demande.id))
        try:
            prendre_rendez_vous(demande, creneau)
            db.session.commit()
            flash(f"Rendez-vous confirmé le {creneau.date:%d/%m/%Y} à {creneau.heure_debut:%H:%M}.", "ok")
            return redirect(url_for("citoyen.demande_detail", demande_id=demande.id))
        except ErreurMetier as e:
            db.session.rollback()
            flash(str(e), "erreur")
            return redirect(url_for("citoyen.prendre_rdv", demande=demande.id))

    demande_id = request.args.get("demande", type=int)
    demande = None
    if demande_id:
        demande = _demande_du_citoyen(demande_id)
        if demande not in demandes_eligibles:
            flash("Un rendez-vous ne peut plus être pris pour cette demande.", "erreur")
            return redirect(url_for("citoyen.rendez_vous"))
    elif demandes_eligibles:
        demande = demandes_eligibles[0]
    if demande is None:
        flash("Vous n'avez aucune demande nécessitant un rendez-vous.", "info")
        return redirect(url_for("citoyen.rendez_vous"))

    # calendrier du mois : jours avec au moins un créneau disponible
    mois_param = request.args.get("mois", "")
    try:
        premier = datetime.strptime(mois_param + "-01", "%Y-%m-%d").date()
    except ValueError:
        premier = date.today().replace(day=1)
    dernier = date(premier.year, premier.month, calendar.monthrange(premier.year, premier.month)[1])
    creneaux_mois = Creneau.query.filter(Creneau.date >= premier, Creneau.date <= dernier).all()
    jours_ouverts = {c.date for c in creneaux_mois if c.est_disponible()}
    choisi = parse_date(request.args.get("date"))
    if choisi is None or choisi not in jours_ouverts:
        choisi = min(jours_ouverts) if jours_ouverts else None
    creneaux_jour = (Creneau.query.filter_by(date=choisi).order_by(Creneau.heure_debut).all()
                     if choisi else [])
    prec = (premier.replace(day=1) - date.resolution).replace(day=1)
    suiv = (dernier + date.resolution).replace(day=1)
    return render_template(
        "citoyen/prendre_rdv.html", demande=demande, eligibles=demandes_eligibles,
        premier=premier, semaines=_grille_mois(premier.year, premier.month, jours_ouverts),
        choisi=choisi, creneaux=creneaux_jour, prec=prec, suiv=suiv, aujourdhui=date.today())


@bp.route("/rendez-vous/<int:rdv_id>/annuler", methods=["POST"])
@role_requis(Citoyen)
def annuler_rdv(rdv_id):
    rdv = db.session.get(RendezVous, rdv_id)
    if rdv is None or rdv.demande.citoyen_id != _moi().id or not rdv.est_actif:
        abort(404)
    annuler_rendez_vous(rdv)
    db.session.commit()
    flash("Rendez-vous annulé. Vous pouvez en reprendre un autre.", "info")
    return redirect(url_for("citoyen.rendez_vous"))


# ----------------------------------------------------------------------------
# Actes (BF6) : accès réservé aux personnes concernées (RG3)
# ----------------------------------------------------------------------------
@bp.route("/actes")
@role_requis(Citoyen)
def actes():
    u = _moi()
    onglet = "enfants" if request.args.get("onglet") == "enfants" else "moi"
    mes_actes = Acte.trouver_actes_disponibles(u)
    actes_enfants = Acte.trouver_actes_disponibles(u, inclure_enfants=True)
    # y compris les anciens mariages conservés dans l'historique (RG8)
    liste = mes_actes if onglet == "moi" else actes_enfants
    liste = sorted(liste, key=lambda a: a.date_etablissement, reverse=True)
    return render_template("citoyen/actes.html", liste=liste, onglet=onglet,
                           nb_moi=len(mes_actes), nb_enfants=len(actes_enfants),
                           enfants_majeurs=u.personne.enfants_majeurs() if onglet == "enfants" else [])


def _acte_autorise(acte_id, action):
    """Citoyen concerné (RG3) ou agent d'état civil (cahier, 3.6). L'agent consulte aussi un acte établi
    mais pas encore disponible, pour le relire ; chacune de ses consultations est journalisée (RG12)."""
    u = _moi()
    acte = db.session.get(Acte, acte_id) or abort(404)
    if isinstance(u, AgentEtatCivil):
        journaliser(u, action, acte.numero_acte)
        db.session.commit()
        return acte
    if not acte.disponible:
        abort(404)
    if not acte.concerne(u):
        abort(403)                    # RG3 : ni les actes des autres, ni ceux d'un enfant devenu majeur
    return acte


@bp.route("/actes/<int:acte_id>")
@role_requis(Citoyen, AgentEtatCivil)
def acte_voir(acte_id):
    acte = _acte_autorise(acte_id, "ACTE_CONSULTE")
    if isinstance(_moi(), AgentEtatCivil):
        retour = (url_for("agent.demande", demande_id=acte.demande_id), "Dossier") if acte.demande_id \
            else (url_for("agent.demandes"), "Demandes")
    else:
        retour = (url_for("citoyen.actes"), "Mes actes")
    return render_template("citoyen/acte_voir.html", acte=acte, retour=retour)


@bp.route("/actes/<int:acte_id>/pdf")
@role_requis(Citoyen, AgentEtatCivil)
def acte_pdf(acte_id):
    acte = _acte_autorise(acte_id, "ACTE_TELECHARGE")
    # Produit en mémoire à partir des données à jour (mentions marginales) : une consultation
    # n'écrit ni fichier ni donnée. L'archive est mise à jour par les actions des agents.
    contenu = generer_pdf_acte(acte)
    return Response(contenu, mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{acte.numero_acte}.pdf"'})


# ----------------------------------------------------------------------------
# Profil, situation matrimoniale et justificatifs (BF7, BF8)
# ----------------------------------------------------------------------------
@bp.route("/profil")
@role_requis(Citoyen)
def profil():
    return render_template("citoyen/profil.html")


@bp.route("/profil/situation", methods=["GET", "POST"])
@role_requis(Citoyen)
def situation():
    """Situation matrimoniale et historique des mariages (maquette 11, RG8)."""
    if request.method == "POST":           # dépôt d'un justificatif (adresse conservée)
        return _traiter_depot()
    u = _moi()
    p = u.personne
    mariages = sorted(p.mariages(), key=lambda m: m.date_celebration, reverse=True)
    return render_template("citoyen/situation.html", personne=p, mariages=mariages,
                           en_attente_ids=_mariages_en_attente(u))


@bp.route("/justificatifs", methods=["GET", "POST"])
@role_requis(Citoyen)
def justificatifs():
    """Dépôt en étapes d'un justificatif de décès ou de divorce et suivi des dépôts (BF8)."""
    if request.method == "POST":
        return _traiter_depot()
    return _page_justificatifs()


def _mariages_en_attente(u):
    return {j.mariage_id for j in Justificatif.query.filter_by(deposant_id=u.id, statut=StatutJustificatif.EN_ATTENTE)}


def _page_justificatifs(erreur=None, form=None):
    u = _moi()
    en_attente = _mariages_en_attente(u)
    mariages = [m for m in u.personne.mariages_en_cours() if m.id not in en_attente]
    mes_justificatifs = (Justificatif.query.filter_by(deposant_id=u.id)
                         .order_by(Justificatif.date_depot.desc()).all())
    return render_template("citoyen/justificatifs.html", mariages=mariages, justificatifs=mes_justificatifs,
                           erreur=erreur, form=form or {"mariage_id": request.args.get("mariage", "")},
                           today=date.today().isoformat(), TypeJustificatif=TypeJustificatif)


def _traiter_depot():
    u = _moi()
    try:
        justificatif = _deposer_justificatif(u, request.form, request.files.get("fichier"))
        db.session.flush()
        notifier_agents_autorises(
            "Justificatif à examiner",
            f"{justificatif.type.value} déposé pour le mariage {justificatif.mariage.numero}.",
            url_for("agent.dissolutions"))
        db.session.commit()
        flash("Justificatif déposé. Un agent autorisé va l'examiner.", "ok")
        return redirect(url_for("citoyen.justificatifs"))
    except ErreurMetier as e:
        db.session.rollback()
        # 400 : fichier non conforme ; 403 : mariage d'un tiers ; 200 : autre erreur de saisie (cahier, 3.6)
        return _page_justificatifs(str(e), request.form.to_dict()), e.code_http


def _deposer_justificatif(u, form, fichier):
    mariage = db.session.get(Mariage, form.get("mariage_id", type=int) or 0)
    if mariage is None or u.personne_id not in (mariage.epoux_id, mariage.epouse_id):
        raise ErreurAcces("Mariage introuvable.")      # même réponse pour un mariage inexistant ou d'un tiers
    if not mariage.en_cours:
        raise ErreurMetier("Ce mariage est déjà dissous : aucun justificatif n'est nécessaire.")
    type_code = form.get("type", "")
    if type_code not in TypeJustificatif.__members__:
        raise ErreurMetier("Choisissez le type de justificatif.")
    type_j = TypeJustificatif[type_code]
    date_e = parse_date(form.get("date_evenement"))
    if date_e is None or date_e > date.today():
        raise ErreurMetier("Indiquez la date du décès ou du jugement (pas de date future).")
    if date_e < mariage.date_celebration:
        raise ErreurMetier("La date du décès ou du jugement ne peut pas être antérieure à la célébration "
                           f"du mariage ({mariage.date_celebration:%d/%m/%Y}).")
    if Justificatif.query.filter_by(mariage_id=mariage.id, statut=StatutJustificatif.EN_ATTENTE).first():
        raise ErreurMetier("Un justificatif est déjà en attente de traitement pour ce mariage.")
    nom_stockage, nom_original = enregistrer_fichier(fichier)
    justificatif = Justificatif(
        type=type_j, date_evenement=date_e, reference_piece=texte(form.get("reference_piece"), 60),
        nom_fichier=nom_stockage, nom_original=nom_original, deposant=u, mariage=mariage,
        defunt=mariage.conjoint_de(u.personne) if type_j == TypeJustificatif.DECES else None)
    db.session.add(justificatif)
    return justificatif


@bp.route("/profil/justificatifs/<int:justificatif_id>/fichier")
@role_requis(Citoyen)
def justificatif_fichier(justificatif_id):
    j = db.session.get(Justificatif, justificatif_id)
    if j is None or j.deposant_id != _moi().id:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_DIR"], j.nom_fichier,
                               download_name=j.nom_original, as_attachment=False)
