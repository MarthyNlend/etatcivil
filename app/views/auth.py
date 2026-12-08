"""Connexion, déconnexion et création de compte citoyen (BF1)."""
import hmac
import re
import secrets
from datetime import date

from flask import (Blueprint, Response, flash, redirect, render_template, request,
                   session, url_for)

from ..extensions import db
from ..models import Acte, Citoyen, Personne, Rattachement, Sexe, Utilisateur, seuil_majorite
from ..security import page_accueil_pour, utilisateur_courant
from ..services import envoyer_email_simule
from ..signature import cle_publique_pem, verifier_acte
from ..utils import cni_valide, meme_nom, nettoyer_cni, parse_date, texte

bp = Blueprint("auth", __name__)

# Les 8 comptes du README (cahier des charges, 3.10), dans le même ordre ; tests/test_exploitation.py vérifie
# qu'ils concordent et qu'ils permettent tous de se connecter.
COMPTES_DEMO = [
    ("Citoyenne", "CIT-48213", "Citoyen@2026", "Marie Claire Ngo Bayiha"),
    ("Citoyen bloqué (RG5)", "CIT-30571", "Citoyen@2026", "Jean-Pierre Mbarga"),
    ("Citoyenne mariée (RG6)", "CIT-61004", "Citoyen@2026", "Chantal Ebah"),
    ("Citoyen polygame (RG7)", "CIT-82001", "Citoyen@2026", "Ibrahim Moussa"),
    ("Citoyen libre", "CIT-77001", "Citoyen@2026", "Kevin Tchouni"),
    ("Agent autorisé", "AGT-2041", "Agent@2026", "Thomas Ewane"),
    ("Agent sans permission", "AGT-2057", "Agent@2026", "Nadine Fouda"),
    ("Super administrateur", "ADM-0001", "Admin@2026", "Paul Essomba"),
]


@bp.route("/")
def index():
    user = utilisateur_courant()
    return redirect(page_accueil_pour(user) if user else url_for("auth.connexion"))


@bp.route("/connexion", methods=["GET", "POST"])
def connexion():
    user = utilisateur_courant()
    if user:
        return redirect(page_accueil_pour(user))
    identifiant = ""
    if request.method == "POST":
        identifiant = texte(request.form.get("login"), 30).upper()
        mot_de_passe = request.form.get("mot_de_passe", "")
        candidat = Utilisateur.query.filter_by(login=identifiant).first()
        if candidat is None or not candidat.verifier_mot_de_passe(mot_de_passe):
            flash("Identifiant ou mot de passe incorrect.", "erreur")
        elif not candidat.est_actif:
            flash("Ce compte est inactif : il ne peut plus se connecter. "
                  "Adressez-vous au centre d'état civil.", "erreur")
        else:
            session.clear()
            session["uid"] = candidat.id
            suivant = request.args.get("suivant", "")
            if chemin_interne(suivant):
                return redirect(suivant)
            return redirect(page_accueil_pour(candidat))
        # Authentification refusée (identifiants invalides ou compte inactif) : 401 (cahier, 3.6)
        return render_template("auth/connexion.html", identifiant=identifiant, comptes_demo=COMPTES_DEMO), 401
    return render_template("auth/connexion.html", identifiant=identifiant, comptes_demo=COMPTES_DEMO)


@bp.route("/deconnexion", methods=["POST"])
def deconnexion():
    session.clear()
    flash("Vous êtes déconnecté.", "info")
    return redirect(url_for("auth.connexion"))


def chemin_interne(cible):
    """Vrai pour un chemin local (« /actes ») ; faux pour toute adresse qu'un navigateur pourrait
    interpréter comme un autre site (« //site », « /\\site », caractères de contrôle)."""
    return (cible.startswith("/") and not cible.startswith("//") and "\\" not in cible
            and not any(ord(c) < 32 for c in cible))


def _generer_login_citoyen():
    while True:
        login = f"CIT-{secrets.randbelow(90000) + 10000}"
        if not Utilisateur.query.filter_by(login=login).first():
            return login


def retrouver_dossier_existant(donnees, naissance, sexe):
    """Rattache le compte à une personne déjà enregistrée sans CNI (ex. enfant dont l'acte a été
    établi par un parent). Conditions : identité identique (nom, prénoms, date et lieu de naissance),
    personne majeure, aucun compte existant, et nom de la mère identique à celui du dossier."""
    if not donnees["nom_mere"]:
        return None
    if not Personne(date_naissance=naissance).est_majeur():     # seuil paramétrable (RG13)
        return None
    candidats = Personne.query.filter(Personne.numero_cni.is_(None), Personne.sexe == sexe,
                                      Personne.date_naissance == naissance).all()
    trouves = [p for p in candidats
               if p.compte is None and meme_nom(p.nom, donnees["nom"])
               and meme_nom(p.prenoms, donnees["prenoms"])
               and meme_nom(p.lieu_naissance, donnees["lieu_naissance"])
               and p.mere is not None and meme_nom(p.mere.nom, donnees["nom_mere"])]
    return trouves[0] if len(trouves) == 1 else None


def _lire_inscription(form):
    donnees = {
        "nom": texte(form.get("nom"), 80).upper(),
        "prenoms": texte(form.get("prenoms"), 120),
        "sexe": form.get("sexe", ""),
        "date_naissance": form.get("date_naissance", ""),
        "lieu_naissance": texte(form.get("lieu_naissance"), 120),
        "cni": nettoyer_cni(form.get("cni")),
        "nom_mere": texte(form.get("nom_mere"), 80),
        "telephone": texte(form.get("telephone"), 30),
        "email": texte(form.get("email"), 120).lower(),
    }
    erreurs = {}
    if not donnees["nom"]:
        erreurs["nom"] = "Indiquez votre nom."
    if not donnees["prenoms"]:
        erreurs["prenoms"] = "Indiquez vos prénoms."
    if donnees["sexe"] not in ("M", "F"):
        erreurs["sexe"] = "Indiquez votre sexe."
    naissance = parse_date(donnees["date_naissance"])
    if naissance is None or naissance > date.today():
        erreurs["date_naissance"] = "Indiquez une date de naissance valide."
    elif not Personne(date_naissance=naissance).est_majeur():
        erreurs["date_naissance"] = (f"Il faut avoir au moins {seuil_majorite()} ans pour créer un compte. "
                                     "L'acte d'un enfant mineur se consulte depuis le compte de ses parents.")
    if not donnees["lieu_naissance"]:
        erreurs["lieu_naissance"] = "Indiquez votre lieu de naissance."
    if not cni_valide(donnees["cni"]):
        erreurs["cni"] = "Le numéro de CNI doit contenir 8 à 12 chiffres."
    if donnees["telephone"] and not re.fullmatch(r"\+?[0-9 ]{8,18}", donnees["telephone"]):
        erreurs["telephone"] = "Numéro de téléphone invalide."
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", donnees["email"]):
        erreurs["email"] = "Adresse e-mail invalide."
    return donnees, naissance, erreurs


@bp.route("/inscription", methods=["GET", "POST"])
def inscription():
    if utilisateur_courant():
        return redirect(page_accueil_pour(utilisateur_courant()))
    donnees, erreurs, etape = {}, {}, 0
    if request.method == "POST":
        donnees, naissance, erreurs = _lire_inscription(request.form)
        sexe = Sexe.MASCULIN if donnees["sexe"] == "M" else Sexe.FEMININ
        if not erreurs:
            personne = Personne.query.filter_by(numero_cni=donnees["cni"]).first()
            if personne is not None:
                if personne.compte is not None:
                    erreurs["cni"] = "Un compte existe déjà pour ce numéro de CNI."
                elif not meme_nom(personne.nom, donnees["nom"]) or personne.sexe != sexe:
                    erreurs["cni"] = "Ce numéro de CNI correspond à une autre identité."
        dossier = None
        if not erreurs:
            if personne is None:
                dossier = retrouver_dossier_existant(donnees, naissance, sexe)
            if dossier is not None:
                personne = dossier              # rattachement proposé : confirmé ensuite par un agent
            elif personne is None:
                personne = Personne(numero_cni=donnees["cni"], nom=donnees["nom"],
                                    prenoms=donnees["prenoms"], sexe=sexe,
                                    date_naissance=naissance, lieu_naissance=donnees["lieu_naissance"])
                db.session.add(personne)
            mot_de_passe = Utilisateur.generer_mot_de_passe()       # RG1
            citoyen = Citoyen(login=_generer_login_citoyen(), personne=personne,
                              telephone=donnees["telephone"], email=donnees["email"])
            citoyen.definir_mot_de_passe(mot_de_passe)
            db.session.add(citoyen)
            if dossier is not None:
                db.session.add(Rattachement(citoyen=citoyen, dossier=dossier, cni=donnees["cni"],
                                            nom_mere=donnees["nom_mere"]))
            db.session.commit()
            envoyer_email_simule(
                donnees["email"], "Votre compte - Gestion de l'état civil",
                f"Bonjour {personne.nom_complet},\nIdentifiant : {citoyen.login}\n"
                f"Mot de passe : {mot_de_passe}\nConservez ce mot de passe.")
            session.clear()
            session["uid"] = citoyen.id
            return render_template("auth/identifiants.html", login=citoyen.login,
                                   mot_de_passe=mot_de_passe, email=donnees["email"],
                                   titre="Votre compte est créé", citoyen=True, en_attente=dossier is not None)
        etape = 0
    return render_template("auth/inscription.html", form=donnees, erreurs=erreurs, etape=etape)


@bp.route("/verification/cle-publique.pem")
def cle_publique():
    """Clé publique de l'autorité : permet à un tiers de vérifier une signature hors de l'application."""
    return Response(cle_publique_pem(), mimetype="application/x-pem-file",
                    headers={"Content-Disposition": 'inline; filename="cle-publique-etat-civil.pem"'})


@bp.route("/verification/<numero>", defaults={"jeton": None})
@bp.route("/verification/<numero>/<jeton>")
def verification(numero, jeton):
    """Vérification publique de l'authenticité d'un acte (QR code du PDF, RG15).

    Le numéro d'acte est séquentiel : seul, il permettrait d'énumérer les actes existants. La page
    exige donc aussi le jeton aléatoire imprimé dans le QR code. Le paramètre « e » porte l'empreinte
    SHA-256 du document présenté. Trois résultats : authentique, altéré (200) ou inconnu (404).
    Aucune donnée personnelle n'est affichée : seulement le numéro, le type et les dates."""
    numero = texte(numero, 30)
    acte = None
    if jeton:
        candidat = Acte.query.filter_by(numero_acte=numero, disponible=True).first()
        if candidat is not None and hmac.compare_digest(candidat.jeton_verification, texte(jeton, 32)):
            acte = candidat
    if acte is None:
        return render_template("auth/verification.html", resultat="INCONNU", acte=None, numero=numero), 404
    empreinte = request.args.get("e")
    resultat, explication = verifier_acte(acte, empreinte[:64] if empreinte is not None else None)
    return render_template("auth/verification.html", resultat=resultat, explication=explication,
                           acte=acte, numero=numero)
