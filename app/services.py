"""Logique métier : références, workflow des demandes, rendez-vous, journaux, fichiers."""
import os
import secrets
from datetime import date, datetime, timedelta

from flask import current_app
from sqlalchemy import func

from .extensions import db
from .models import (
    ActeMariage, ActeNaissance, AgentEtatCivil, Compteur, Creneau, Demande, DemandeMariage,
    DemandeNaissance, EntreeJournalAdmin, EntreeJournalAgent, EtatMariage, Mariage, Notification,
    PERMISSION_VALIDER_JUSTIFICATIF, Personne, RendezVous, Sexe, StatutDemande, StatutRdv,
)
from .utils import ErreurFichier, ErreurMetier, meme_nom


# ----------------------------------------------------------------------------
# Références et numéros
# ----------------------------------------------------------------------------
def _suivant(colonne, prefixe, annee):
    """Réserve le numéro suivant de façon atomique.

    L'incrément est un UPDATE unique : le verrou d'écriture de la base est pris jusqu'à la fin de la
    transaction, si bien que deux dépôts simultanés ne peuvent pas obtenir le même numéro. Le compteur
    est initialisé, à sa première utilisation, avec le plus grand numéro déjà présent."""
    cle = f"{prefixe}-{annee}"
    motif = cle + "-"
    maj = db.update(Compteur).where(Compteur.cle == cle).values(valeur=Compteur.valeur + 1)
    if db.session.execute(maj).rowcount == 0:
        dernier = db.session.query(func.max(colonne)).filter(colonne.like(motif + "%")).scalar()
        db.session.add(Compteur(cle=cle, valeur=(int(dernier.rsplit("-", 1)[1]) if dernier else 0) + 1))
        db.session.flush()
    valeur = db.session.execute(db.select(Compteur.valeur).where(Compteur.cle == cle)).scalar_one()
    return f"{motif}{valeur:06d}"


def generer_reference_demande(type_demande, annee=None):
    """RG2 : chaque demande reçoit une référence unique (NAI-2026-000201)."""
    prefixe = {"naissance": "NAI", "mariage": "MAR"}[type_demande]
    return _suivant(Demande.reference, prefixe, annee or date.today().year)


def generer_numero_acte(type_acte, annee=None):
    prefixe = {"naissance": "AN", "mariage": "AM"}[type_acte]
    from .models import Acte
    return _suivant(Acte.numero_acte, prefixe, annee or date.today().year)


# ----------------------------------------------------------------------------
# Journaux de traçabilité (RG12)
# ----------------------------------------------------------------------------
def journaliser(utilisateur, action, details=""):
    classe = EntreeJournalAgent if isinstance(utilisateur, AgentEtatCivil) else EntreeJournalAdmin
    db.session.add(classe(auteur=utilisateur, action=action, details=details))


# ----------------------------------------------------------------------------
# Centre de notifications
# ----------------------------------------------------------------------------
def notifier(utilisateur, titre, message, niveau="INFO", lien=None):
    """Ajoute une notification au centre de notifications du destinataire (compte actif seulement)."""
    if utilisateur is None or not utilisateur.est_actif:
        return None
    n = Notification(destinataire=utilisateur, titre=titre, message=message, niveau=niveau, lien=lien)
    db.session.add(n)
    return n


def notifier_agents_autorises(titre, message, lien=None):
    """RG11 : seuls les agents autorisés à valider les justificatifs sont prévenus d'un dépôt."""
    for agent in AgentEtatCivil.query.all():
        if agent.est_actif and agent.a_permission(PERMISSION_VALIDER_JUSTIFICATIF):
            notifier(agent, titre, message, "ALERTE", lien)


def _lien_demande(demande):
    return f"/demandes/{demande.id}"


# ----------------------------------------------------------------------------
# Courriel simulé (mode démonstration : écrit dans instance/outbox)
# ----------------------------------------------------------------------------
def envoyer_email_simule(destinataire, sujet, corps):
    if not destinataire:
        return None
    dossier = current_app.config["OUTBOX_DIR"]
    os.makedirs(dossier, exist_ok=True)
    nom = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.txt"
    chemin = os.path.join(dossier, nom)
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(f"À : {destinataire}\nObjet : {sujet}\n\n{corps}\n")
    return chemin


# ----------------------------------------------------------------------------
# Personnes
# ----------------------------------------------------------------------------
def obtenir_ou_creer_personne(cni, nom, prenoms, sexe, date_naissance, lieu_naissance):
    """Identification unique d'une personne par son numéro de CNI (BF7)."""
    if cni:
        existante = Personne.query.filter_by(numero_cni=cni).first()
        if existante:
            if not meme_nom(existante.nom, nom):
                raise ErreurMetier(
                    f"Le numéro de CNI {cni} correspond à une autre identité que « {nom} ».")
            if existante.sexe != sexe:
                raise ErreurMetier(f"Le numéro de CNI {cni} correspond à une personne de sexe différent.")
            return existante
    p = Personne(numero_cni=cni or None, nom=nom, prenoms=prenoms, sexe=sexe,
                 date_naissance=date_naissance, lieu_naissance=lieu_naissance)
    db.session.add(p)
    return p


# ----------------------------------------------------------------------------
# Workflow d'une demande (BF5)
# ----------------------------------------------------------------------------
def verifier_formalites(demande, agent):
    """L'agent constate que les formalités ont été accomplies en présentiel."""
    if demande.statut not in (StatutDemande.ENREGISTREE, StatutDemande.RDV_PRIS):
        raise ErreurMetier("Les formalités ne peuvent plus être vérifiées à ce stade.")
    demande.changer_statut(StatutDemande.EN_VERIFICATION)
    demande.date_formalites = datetime.now()
    demande.agent = agent
    rdv = demande.rdv_actif
    if rdv:
        rdv.statut = StatutRdv.HONORE
    journaliser(agent, "FORMALITES_VERIFIEES", f"Demande {demande.reference}")
    notifier(demande.citoyen, "Formalités vérifiées",
             f"Les formalités de la demande {demande.reference} ont été constatées au guichet. "
             "Votre dossier est en vérification.", "INFO", _lien_demande(demande))


def valider_dossier(demande, agent):
    """Valide le dossier et établit l'acte (pas encore disponible)."""
    if demande.statut != StatutDemande.EN_VERIFICATION:
        raise ErreurMetier("Le dossier doit d'abord être en vérification (formalités accomplies).")
    annee = date.today().year
    if isinstance(demande, DemandeNaissance):
        acte = ActeNaissance(numero_acte=generer_numero_acte("naissance", annee),
                             date_etablissement=date.today(), personne=demande.enfant,
                             demande=demande)
        db.session.add(acte)
    else:
        if demande.date_celebration and demande.date_celebration > date.today():
            raise ErreurMetier("Le mariage ne peut être validé qu'à partir de sa date de célébration "
                               f"({demande.date_celebration:%d/%m/%Y}).")
        # nouvelle vérification au moment de la validation (protège contre deux demandes simultanées)
        refus = demande.verifier_situation_epoux()
        if refus:
            raise ErreurMetier("Validation impossible : " + refus[0][0])
        numero = generer_numero_acte("mariage", annee)
        mariage = Mariage(numero=numero, regime=demande.regime,
                          date_celebration=demande.date_celebration,
                          epoux=demande.epoux, epouse=demande.epouse,
                          etat=EtatMariage.EN_COURS)
        acte = ActeMariage(numero_acte=numero, date_etablissement=date.today(),
                           mariage=mariage, demande=demande)
        db.session.add_all([mariage, acte])
    demande.changer_statut(StatutDemande.VALIDEE)
    demande.date_validation = datetime.now()
    demande.agent = agent
    db.session.flush()
    ecrire_pdf(acte)
    journaliser(agent, "DOSSIER_VALIDE", f"Demande {demande.reference} · acte {acte.numero_acte}")
    notifier(demande.citoyen, "Dossier validé",
             f"Votre demande {demande.reference} est validée. L'acte sera bientôt disponible.", "SUCCES",
             _lien_demande(demande))
    return acte


def rendre_disponible(demande, agent):
    if demande.statut != StatutDemande.VALIDEE or demande.acte is None:
        raise ErreurMetier("Le dossier doit être validé avant de rendre l'acte disponible.")
    demande.acte.rendre_disponible()
    demande.changer_statut(StatutDemande.ACTE_DISPONIBLE)
    demande.date_disponibilite = datetime.now()
    ecrire_pdf(demande.acte)
    journaliser(agent, "ACTE_DISPONIBLE", f"Demande {demande.reference} · acte {demande.acte.numero_acte}")
    notifier(demande.citoyen, "Acte disponible",
             f"L'acte {demande.acte.numero_acte} est disponible : vous pouvez le consulter et le télécharger.",
             "SUCCES", f"/actes/{demande.acte.id}")


def rejeter_demande(demande, agent, motif):
    if demande.est_terminee or demande.statut == StatutDemande.VALIDEE:
        raise ErreurMetier("Cette demande ne peut plus être rejetée.")
    if not motif or not motif.strip():
        raise ErreurMetier("Le motif du rejet est obligatoire.")
    demande.changer_statut(StatutDemande.REJETEE)
    demande.motif_rejet = motif.strip()
    demande.agent = agent
    for r in demande.rendez_vous:
        if r.est_actif:
            r.annuler()
    journaliser(agent, "DOSSIER_REJETE", f"Demande {demande.reference} · {motif.strip()[:120]}")
    notifier(demande.citoyen, "Demande rejetée", f"Votre demande {demande.reference} est rejetée : {motif.strip()}",
             "ERREUR", _lien_demande(demande))


# ----------------------------------------------------------------------------
# PDF des actes
# ----------------------------------------------------------------------------
def ecrire_pdf(acte):
    """Archive le PDF de l'acte. Un acte disponible est d'abord (re)signé (RG14) : le PDF imprime
    l'empreinte et le QR code la transporte, ils doivent donc correspondre au contenu en vigueur."""
    from .pdf import generer_pdf_acte
    from .signature import signer_acte
    if acte.disponible:
        signer_acte(acte)
    dossier = current_app.config["ACTES_DIR"]
    os.makedirs(dossier, exist_ok=True)
    contenu = generer_pdf_acte(acte)
    chemin = os.path.join(dossier, f"{acte.numero_acte}.pdf")
    with open(chemin, "wb") as f:
        f.write(contenu)
    acte.chemin_pdf = chemin
    return contenu


def signer_actes_existants():
    """Migration RG14 : signe les actes disponibles qui ne l'ont jamais été (appelé une seule fois)."""
    from .models import Acte
    from .signature import signer_acte
    actes = Acte.query.filter(Acte.disponible.is_(True), Acte.signature.is_(None)).all()
    for acte in actes:
        signer_acte(acte)        # le PDF est régénéré à chaque téléchargement : seule la signature manque
    db.session.commit()
    return len(actes)


def actualiser_actes_apres_justificatif(justificatif, dissous):
    """Mentions marginales ajoutées par un justificatif validé : nouvelle signature des actes concernés.

    Divorce ou décès : actes des mariages dissous. Décès : en outre, acte de naissance du défunt
    (mention « décédé(e) »)."""
    from .models import ActeNaissance, TypeJustificatif
    actes = [m.acte for m in dissous if m.acte is not None]
    if justificatif.type == TypeJustificatif.DECES:
        actes += ActeNaissance.query.filter_by(personne_id=justificatif.defunt_id).all()
    for acte in actes:
        ecrire_pdf(acte)
    return actes


# ----------------------------------------------------------------------------
# Rendez-vous (BF4)
# ----------------------------------------------------------------------------
def prendre_rendez_vous(demande, creneau):
    if demande.statut not in (StatutDemande.ENREGISTREE, StatutDemande.RDV_PRIS):
        raise ErreurMetier("Un rendez-vous ne peut plus être pris pour cette demande.")
    if not creneau.est_disponible():
        raise ErreurMetier("Ce créneau n'est plus disponible. Choisissez-en un autre.")
    ancien = demande.rdv_actif
    if ancien:
        ancien.annuler()
    rdv = RendezVous(demande=demande, creneau=creneau, statut=StatutRdv.PLANIFIE)
    rdv.confirmer()
    db.session.add(rdv)
    demande.changer_statut(StatutDemande.RDV_PRIS)
    notifier(demande.citoyen, "Rendez-vous confirmé",
             f"Rendez-vous le {creneau.date:%d/%m/%Y} à {creneau.heure_debut:%H:%M} pour la demande "
             f"{demande.reference}.", "SUCCES", "/rendez-vous")
    return rdv


def annuler_rendez_vous(rdv):
    rdv.annuler()
    demande = rdv.demande
    notifier(demande.citoyen, "Rendez-vous annulé",
             f"Le rendez-vous du {rdv.creneau.date:%d/%m/%Y} à {rdv.creneau.heure_debut:%H:%M} "
             f"(demande {demande.reference}) est annulé.", "INFO", "/rendez-vous")
    if demande.statut == StatutDemande.RDV_PRIS and demande.rdv_actif is None:
        demande.changer_statut(StatutDemande.ENREGISTREE)


def ouvrir_creneaux(date_debut, date_fin, heure_debut, heure_fin, pas, capacite):
    """Crée les créneaux des jours ouvrés entre deux dates (sans doublons)."""
    if date_fin < date_debut or (date_fin - date_debut).days > 92:
        raise ErreurMetier("La période doit être valide et ne pas dépasser 3 mois.")
    if heure_fin <= heure_debut:
        raise ErreurMetier("L'heure de fin doit être postérieure à l'heure de début.")
    if not 15 <= pas <= 120 or not 1 <= capacite <= 20:
        raise ErreurMetier("Durée de créneau (15 à 120 min) ou capacité (1 à 20) invalide.")
    crees = 0
    jour = date_debut
    while jour <= date_fin:
        if jour.weekday() < 5:
            debut = datetime.combine(jour, heure_debut)
            limite = datetime.combine(jour, heure_fin)
            while debut + timedelta(minutes=pas) <= limite:
                fin = debut + timedelta(minutes=pas)
                existe = Creneau.query.filter_by(date=jour, heure_debut=debut.time()).first()
                if not existe:
                    db.session.add(Creneau(date=jour, heure_debut=debut.time(),
                                           heure_fin=fin.time(), capacite=capacite))
                    crees += 1
                debut = fin
        jour += timedelta(days=1)
    return crees


# ----------------------------------------------------------------------------
# Fichiers déposés (justificatifs) : types, taille et stockage protégé
# ----------------------------------------------------------------------------
SIGNATURES = {".pdf": (b"%PDF",), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",)}
TAILLE_MAX_FICHIER = 5 * 1024 * 1024


def enregistrer_fichier(fichier):
    """Valide (extension, signature, taille) puis stocke sous un nom aléatoire.

    Retourne (nom_stockage, nom_original)."""
    if fichier is None or not fichier.filename:
        raise ErreurFichier("Joignez le document scanné (PDF, PNG ou JPG).")
    nom_original = os.path.basename(fichier.filename)[:200]
    ext = os.path.splitext(nom_original)[1].lower()
    if ext not in SIGNATURES:
        raise ErreurFichier("Format non autorisé : utilisez un fichier PDF, PNG ou JPG.")
    contenu = fichier.read(TAILLE_MAX_FICHIER + 1)
    if len(contenu) > TAILLE_MAX_FICHIER:
        raise ErreurFichier("Le fichier dépasse la taille maximale de 5 Mo.")
    if not contenu or not any(contenu.startswith(sig) for sig in SIGNATURES[ext]):
        raise ErreurFichier("Le contenu du fichier ne correspond pas à son format.")
    dossier = current_app.config["UPLOAD_DIR"]
    os.makedirs(dossier, exist_ok=True)
    nom = secrets.token_hex(16) + ext
    with open(os.path.join(dossier, nom), "wb") as f:
        f.write(contenu)
    return nom, nom_original
