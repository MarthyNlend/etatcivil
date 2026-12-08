"""Modèle du domaine : implémentation du diagramme de classes (V2).

19 classes : Utilisateur, Citoyen, AgentEtatCivil, SuperAdministrateur, Permission,
Personne, Mariage, Demande, DemandeNaissance, DemandeMariage, Acte, ActeNaissance,
ActeMariage, RendezVous, Creneau, Justificatif, EntreeJournal, EntreeJournalAgent,
EntreeJournalAdmin  +  8 énumérations.
"""
import enum
import secrets
import string
from datetime import date, datetime

from flask import current_app
from sqlalchemy import event, or_
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


# ----------------------------------------------------------------------------
# Énumérations (la valeur est le libellé affiché)
# ----------------------------------------------------------------------------
class StatutCompte(enum.Enum):
    ACTIF = "Actif"
    INACTIF = "Inactif"


class Sexe(enum.Enum):
    MASCULIN = "Masculin"
    FEMININ = "Féminin"


class RegimeMatrimonial(enum.Enum):
    MONOGAMIE = "Monogamie"
    POLYGAMIE = "Polygamie"


class EtatMariage(enum.Enum):
    EN_COURS = "En cours"
    DISSOUS_DIVORCE = "Dissous par divorce"
    DISSOUS_DECES = "Dissous par décès"


class StatutDemande(enum.Enum):
    ENREGISTREE = "Enregistrée"
    RDV_PRIS = "Formalités à faire"
    EN_VERIFICATION = "En vérification"
    VALIDEE = "Validée"
    REJETEE = "Rejetée"
    ACTE_DISPONIBLE = "Acte disponible"


class StatutRdv(enum.Enum):
    PLANIFIE = "Planifié"
    CONFIRME = "Confirmé"
    ANNULE = "Annulé"
    HONORE = "Honoré"


class StatutRattachement(enum.Enum):
    EN_ATTENTE = "En attente"
    VALIDE = "Validé"
    REJETE = "Rejeté"


class TypeJustificatif(enum.Enum):
    DECES = "Décès d'un conjoint"
    DIVORCE = "Divorce"


class StatutJustificatif(enum.Enum):
    EN_ATTENTE = "En attente"
    VALIDE = "Validé"
    REJETE = "Rejeté"


STATUT_CLASSE = {
    StatutDemande.ENREGISTREE: "chip-info",
    StatutDemande.RDV_PRIS: "chip-warn",
    StatutDemande.EN_VERIFICATION: "chip-blue",
    StatutDemande.VALIDEE: "chip-ok",
    StatutDemande.ACTE_DISPONIBLE: "chip-ok",
    StatutDemande.REJETEE: "chip-bad",
    StatutRattachement.EN_ATTENTE: "chip-warn",
    StatutRattachement.VALIDE: "chip-ok",
    StatutRattachement.REJETE: "chip-bad",
    StatutJustificatif.EN_ATTENTE: "chip-warn",
    StatutJustificatif.VALIDE: "chip-ok",
    StatutJustificatif.REJETE: "chip-bad",
    EtatMariage.EN_COURS: "chip-ok",
    EtatMariage.DISSOUS_DIVORCE: "chip-neutral",
    EtatMariage.DISSOUS_DECES: "chip-neutral",
    StatutRdv.PLANIFIE: "chip-info",
    StatutRdv.CONFIRME: "chip-blue",
    StatutRdv.ANNULE: "chip-bad",
    StatutRdv.HONORE: "chip-ok",
    StatutCompte.ACTIF: "chip-ok",
    StatutCompte.INACTIF: "chip-bad",
}

PERMISSION_VALIDER_JUSTIFICATIF = "VALIDER_JUSTIFICATIF"
MAX_MARIAGES_POLYGAMIE = 4
AGE_MINIMAL_MARIAGE = 18  # âge minimal de chaque futur époux, distinct du seuil de majorité

# RG3, RG13 : nature du droit d'accès d'un citoyen à un acte
ACCES_TITULAIRE = "TITULAIRE"   # l'acte concerne le citoyen lui-même (naissance, mariage)
ACCES_PARENT = "PARENT"         # acte de naissance d'un enfant mineur sans compte titulaire


def seuil_majorite():
    """Seuil de majorité en années, paramétrable par AGE_MAJORITE (18 par défaut)."""
    return current_app.config.get("AGE_MAJORITE", 18)


def date_majorite(date_naissance, seuil=None):
    """Date à laquelle une personne née le `date_naissance` atteint la majorité.
    Une personne née un 29 février est majeure le 1er mars des années non bissextiles."""
    annee = date_naissance.year + (seuil if seuil is not None else seuil_majorite())
    try:
        return date_naissance.replace(year=annee)
    except ValueError:
        return date(annee, 3, 1)


def generer_jeton():
    """Jeton de vérification d'un acte : 96 bits aléatoires, 16 caractères."""
    return secrets.token_urlsafe(12)


# ----------------------------------------------------------------------------
# Identité civile
# ----------------------------------------------------------------------------
class Personne(db.Model):
    """Identité civile, distincte du compte de connexion (un enfant ou un futur
    époux peut exister sans compte)."""

    __tablename__ = "personne"
    id = db.Column(db.Integer, primary_key=True)
    numero_cni = db.Column(db.String(30), unique=True)
    nom = db.Column(db.String(80), nullable=False)
    prenoms = db.Column(db.String(120), nullable=False)
    sexe = db.Column(db.Enum(Sexe), nullable=False)
    date_naissance = db.Column(db.Date, nullable=False)
    lieu_naissance = db.Column(db.String(120), nullable=False)
    est_decede = db.Column(db.Boolean, nullable=False, default=False)
    pere_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    mere_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    pere = db.relationship("Personne", remote_side=[id], foreign_keys=[pere_id])
    mere = db.relationship("Personne", remote_side=[id], foreign_keys=[mere_id])

    @property
    def nom_complet(self):
        return f"{self.prenoms} {self.nom}"

    def age_au(self, jour):
        """Âge révolu à la date indiquée."""
        n = self.date_naissance
        return jour.year - n.year - ((jour.month, jour.day) < (n.month, n.day))

    @property
    def enfants(self):
        return (Personne.query
                .filter(or_(Personne.pere_id == self.id, Personne.mere_id == self.id))
                .order_by(Personne.date_naissance).all())

    @property
    def date_majorite(self):
        return date_majorite(self.date_naissance)

    def est_majeur(self, jour=None):
        return (jour or date.today()) >= self.date_majorite

    @property
    def a_un_compte_titulaire(self):
        """RG13 : l'identité est liée à un compte (inscription directe ou rattachement). L'accès PARENT
        est alors désactivé définitivement, quel que soit le seuil de majorité en vigueur."""
        return self.compte is not None

    def est_sous_acces_parental(self):
        """RG3 : un parent accède aux actes de l'enfant tant que celui-ci est mineur et n'a pas de compte."""
        return not self.est_majeur() and not self.a_un_compte_titulaire

    def enfants_mineurs(self):
        return [e for e in self.enfants if e.est_sous_acces_parental()]

    def enfants_majeurs(self):
        """Enfants dont l'accès est passé au titulaire (majorité atteinte ou compte lié)."""
        return [e for e in self.enfants if not e.est_sous_acces_parental()]

    def mariages(self):
        return (Mariage.query
                .filter(or_(Mariage.epoux_id == self.id, Mariage.epouse_id == self.id))
                .order_by(Mariage.date_celebration).all())

    def mariages_en_cours(self):
        return [m for m in self.mariages() if m.etat == EtatMariage.EN_COURS]

    @property
    def situation_matrimoniale(self):
        """Attribut dérivé : calculé à partir des mariages, jamais stocké."""
        mariages = self.mariages()
        en_cours = [m for m in mariages if m.etat == EtatMariage.EN_COURS]
        if en_cours:
            n = len(en_cours)
            return "Marié(e)" if n == 1 else f"Marié(e) · {n} mariages en cours"
        if any(m.etat == EtatMariage.DISSOUS_DIVORCE for m in mariages):
            return "Divorcé(e)"
        if any(m.etat == EtatMariage.DISSOUS_DECES for m in mariages):
            return "Veuf / veuve"
        return "Célibataire"

    def peut_se_marier(self, regime):
        """Applique RG5, RG6 et RG7.

        Retourne (autorise, motif, marche_a_suivre)."""
        if self.est_decede:
            return False, f"{self.nom_complet} est enregistré(e) comme décédé(e).", \
                "Vérifiez le numéro de CNI saisi."
        en_cours = self.mariages_en_cours()
        marche = ("Le mariage en cours doit d'abord être dissous : le conjoint survivant "
                  "dépose un justificatif de décès, ou l'un des conjoints un justificatif de "
                  "divorce (Profil › Situation matrimoniale), validé par un agent autorisé.")
        # Le numéro du mariage en cours n'est pas cité : il concerne éventuellement un tiers.
        if self.sexe == Sexe.FEMININ:  # RG6
            if en_cours:
                return False, (f"{self.nom_complet} a un mariage en cours. "
                               "Une femme ne peut pas déposer une nouvelle demande de mariage "
                               "tant que son mariage n'est pas dissous (RG6)."), marche
            return True, None, None
        if regime == RegimeMatrimonial.MONOGAMIE:  # RG5
            if en_cours:
                return False, (f"{self.nom_complet} a un mariage en cours. "
                               "Avec le régime de la monogamie, une nouvelle demande de mariage "
                               "est impossible (RG5)."), marche
            return True, None, None
        if any(m.regime == RegimeMatrimonial.MONOGAMIE for m in en_cours):  # RG5
            return False, (f"{self.nom_complet} a un mariage en cours contracté sous le régime de la "
                           "monogamie : aucun nouveau mariage n'est possible, même en polygamie, "
                           "tant qu'il n'est pas dissous (RG5)."), marche
        # polygamie, RG7
        if len(en_cours) >= MAX_MARIAGES_POLYGAMIE:
            return False, (f"{self.nom_complet} compte déjà {len(en_cours)} mariages en cours : "
                           f"le maximum autorisé est de {MAX_MARIAGES_POLYGAMIE} (RG7)."), \
                "Un des mariages en cours doit d'abord être dissous."
        return True, None, None


class Mariage(db.Model):
    """Un mariage n'est jamais supprimé (RG8) : seul son état évolue."""

    __tablename__ = "mariage"
    id = db.Column(db.Integer, primary_key=True)
    numero = db.Column(db.String(30), unique=True, nullable=False)
    regime = db.Column(db.Enum(RegimeMatrimonial), nullable=False)
    date_celebration = db.Column(db.Date, nullable=False)
    etat = db.Column(db.Enum(EtatMariage), nullable=False, default=EtatMariage.EN_COURS)
    date_dissolution = db.Column(db.Date)
    epoux_id = db.Column(db.Integer, db.ForeignKey("personne.id"), nullable=False)
    epouse_id = db.Column(db.Integer, db.ForeignKey("personne.id"), nullable=False)
    epoux = db.relationship("Personne", foreign_keys=[epoux_id])
    epouse = db.relationship("Personne", foreign_keys=[epouse_id])

    @property
    def conjoints(self):
        return [self.epoux, self.epouse]

    def conjoint_de(self, personne):
        return self.epouse if personne.id == self.epoux_id else self.epoux

    @property
    def en_cours(self):
        return self.etat == EtatMariage.EN_COURS

    @property
    def classe_etat(self):
        return STATUT_CLASSE[self.etat]

    def dissoudre(self, etat, date_dissolution):
        self.etat = etat
        self.date_dissolution = date_dissolution


# ----------------------------------------------------------------------------
# Utilisateurs
# ----------------------------------------------------------------------------
agent_permission = db.Table(
    "agent_permission",
    db.Column("agent_id", db.Integer, db.ForeignKey("agent_etat_civil.id"), primary_key=True),
    db.Column("permission_id", db.Integer, db.ForeignKey("permission.id"), primary_key=True),
)


class Permission(db.Model):
    __tablename__ = "permission"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(60), unique=True, nullable=False)
    libelle = db.Column(db.String(200), nullable=False)


class Utilisateur(db.Model):
    __tablename__ = "utilisateur"
    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(30), unique=True, nullable=False)
    mot_de_passe_hash = db.Column(db.String(255), nullable=False)
    statut = db.Column(db.Enum(StatutCompte), nullable=False, default=StatutCompte.ACTIF)
    date_creation = db.Column(db.DateTime, nullable=False, default=datetime.now)
    type = db.Column(db.String(20), nullable=False)
    __mapper_args__ = {"polymorphic_on": type, "polymorphic_identity": "utilisateur"}

    role_libelle = "Utilisateur"

    @staticmethod
    def generer_mot_de_passe(longueur=10):
        """RG1 : le mot de passe est généré aléatoirement par le système."""
        alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "lI1O0o")
        while True:
            mdp = "".join(secrets.choice(alphabet) for _ in range(longueur))
            if (any(c.islower() for c in mdp) and any(c.isupper() for c in mdp)
                    and any(c.isdigit() for c in mdp)):
                return mdp

    def definir_mot_de_passe(self, mot_de_passe):
        methode = current_app.config.get("HASH_METHODE", "scrypt")
        self.mot_de_passe_hash = generate_password_hash(mot_de_passe, method=methode)

    def verifier_mot_de_passe(self, mot_de_passe):
        return check_password_hash(self.mot_de_passe_hash, mot_de_passe)

    @property
    def est_actif(self):
        return self.statut == StatutCompte.ACTIF

    @property
    def classe_statut(self):
        return STATUT_CLASSE[self.statut]

    def desactiver(self):
        self.statut = StatutCompte.INACTIF

    def activer(self):
        self.statut = StatutCompte.ACTIF


class Citoyen(Utilisateur):
    __tablename__ = "citoyen"
    id = db.Column(db.Integer, db.ForeignKey("utilisateur.id"), primary_key=True)
    telephone = db.Column(db.String(30))
    email = db.Column(db.String(120))
    personne_id = db.Column(db.Integer, db.ForeignKey("personne.id"), unique=True, nullable=False)
    personne = db.relationship("Personne", backref=db.backref("compte", uselist=False))
    __mapper_args__ = {"polymorphic_identity": "citoyen"}
    role_libelle = "Citoyen"

    @property
    def nom_complet(self):
        return self.personne.nom_complet

    @property
    def initiales(self):
        return (self.personne.prenoms[:1] + self.personne.nom[:1]).upper()

    @property
    def rattachement_en_attente(self):
        """Tant qu'un agent n'a pas confirmé le rattachement, l'accès au dossier existant est suspendu."""
        return self.rattachement is not None and self.rattachement.statut == StatutRattachement.EN_ATTENTE

    @property
    def cni_affichee(self):
        if self.personne.numero_cni:
            return self.personne.numero_cni
        return self.rattachement.cni if self.rattachement else None


class AgentEtatCivil(Utilisateur):
    __tablename__ = "agent_etat_civil"
    id = db.Column(db.Integer, db.ForeignKey("utilisateur.id"), primary_key=True)
    matricule = db.Column(db.String(30), unique=True, nullable=False)
    nom = db.Column(db.String(80), nullable=False)
    prenoms = db.Column(db.String(120), nullable=False)
    permissions = db.relationship("Permission", secondary=agent_permission, lazy="selectin")
    __mapper_args__ = {"polymorphic_identity": "agent"}
    role_libelle = "Agent d'état civil"

    @property
    def nom_complet(self):
        return f"{self.prenoms} {self.nom}"

    @property
    def initiales(self):
        return (self.prenoms[:1] + self.nom[:1]).upper()

    def a_permission(self, code):
        return any(p.code == code for p in self.permissions)


class SuperAdministrateur(Utilisateur):
    __tablename__ = "super_administrateur"
    id = db.Column(db.Integer, db.ForeignKey("utilisateur.id"), primary_key=True)
    nom = db.Column(db.String(80), nullable=False)
    prenoms = db.Column(db.String(120), nullable=False)
    __mapper_args__ = {"polymorphic_identity": "super_admin"}
    role_libelle = "Super administrateur"

    @property
    def nom_complet(self):
        return f"{self.prenoms} {self.nom}"

    @property
    def initiales(self):
        return (self.prenoms[:1] + self.nom[:1]).upper()


# ----------------------------------------------------------------------------
# Demandes, rendez-vous, actes
# ----------------------------------------------------------------------------
class Demande(db.Model):
    __tablename__ = "demande"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(30), unique=True, nullable=False)
    type = db.Column(db.String(20), nullable=False)
    statut = db.Column(db.Enum(StatutDemande), nullable=False, default=StatutDemande.ENREGISTREE)
    date_depot = db.Column(db.DateTime, nullable=False, default=datetime.now)
    date_formalites = db.Column(db.DateTime)
    date_validation = db.Column(db.DateTime)
    date_disponibilite = db.Column(db.DateTime)
    motif_rejet = db.Column(db.Text)
    centre = db.Column(db.String(120))
    citoyen_id = db.Column(db.Integer, db.ForeignKey("citoyen.id"), nullable=False)
    agent_id = db.Column(db.Integer, db.ForeignKey("agent_etat_civil.id"))
    citoyen = db.relationship("Citoyen", foreign_keys=[citoyen_id], backref="demandes")
    agent = db.relationship("AgentEtatCivil", foreign_keys=[agent_id])
    # Le rendez-vous est une composition de la demande
    rendez_vous = db.relationship("RendezVous", backref="demande", cascade="all, delete-orphan",
                                  order_by="RendezVous.id")
    acte = db.relationship("Acte", uselist=False, backref="demande")
    __mapper_args__ = {"polymorphic_on": type, "polymorphic_identity": "demande"}

    libelle_type = "Demande"

    @property
    def classe_statut(self):
        return STATUT_CLASSE[self.statut]

    @property
    def rdv_actif(self):
        actifs = [r for r in self.rendez_vous if r.est_actif]
        return actifs[-1] if actifs else None

    @property
    def est_terminee(self):
        return self.statut in (StatutDemande.ACTE_DISPONIBLE, StatutDemande.REJETEE)

    def changer_statut(self, nouveau):
        self.statut = nouveau


class DemandeNaissance(Demande):
    enfant_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    enfant = db.relationship("Personne", foreign_keys=[enfant_id])
    date_naissance_enfant = db.Column(db.Date)
    heure_naissance = db.Column(db.Time)
    lieu_naissance_enfant = db.Column(db.String(120))
    declarant_lien = db.Column(db.String(60))
    observations = db.Column(db.Text)
    __mapper_args__ = {"polymorphic_identity": "naissance"}
    libelle_type = "Naissance"

    @property
    def intitule(self):
        return self.enfant.nom_complet if self.enfant else "—"


class DemandeMariage(Demande):
    epoux_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    epouse_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    epoux = db.relationship("Personne", foreign_keys=[epoux_id])
    epouse = db.relationship("Personne", foreign_keys=[epouse_id])
    regime = db.Column(db.Enum(RegimeMatrimonial))
    date_celebration = db.Column(db.Date)
    lieu_celebration = db.Column(db.String(120))
    __mapper_args__ = {"polymorphic_identity": "mariage"}
    libelle_type = "Mariage"

    @property
    def intitule(self):
        if not self.epoux:
            return "—"
        return (f"{self.epoux.prenoms.split()[0]} {self.epoux.nom} et "
                f"{self.epouse.prenoms.split()[0]} {self.epouse.nom}")

    def verifier_situation_epoux(self):
        """Retourne la liste des refus (RG5 à RG7) pour les deux futurs époux."""
        refus = []
        for p in (self.epoux, self.epouse):
            ok, motif, marche = p.peut_se_marier(self.regime)
            if not ok:
                refus.append((motif, marche))
        return refus


class Acte(db.Model):
    __tablename__ = "acte"
    id = db.Column(db.Integer, primary_key=True)
    numero_acte = db.Column(db.String(30), unique=True, nullable=False)
    type = db.Column(db.String(20), nullable=False)
    date_etablissement = db.Column(db.Date, nullable=False)
    chemin_pdf = db.Column(db.String(255))
    disponible = db.Column(db.Boolean, nullable=False, default=False)
    # Jeton aléatoire encodé dans le QR code : le numéro seul (séquentiel) ne permet pas la vérification.
    jeton_verification = db.Column(db.String(32), unique=True, nullable=False, default=generer_jeton)
    # RG14 : empreinte SHA-256 du contenu, signature Ed25519 et horodatage UTC (voir signature.py)
    empreinte_sha256 = db.Column(db.String(64))
    signature = db.Column(db.String(100))
    date_signature = db.Column(db.DateTime)
    cle_signature = db.Column(db.String(16))
    demande_id = db.Column(db.Integer, db.ForeignKey("demande.id"), unique=True)
    __mapper_args__ = {"polymorphic_on": type, "polymorphic_identity": "acte"}

    libelle_type = "Acte"

    def rendre_disponible(self):
        self.disponible = True

    def acces(self, citoyen):
        """RG3, RG13 : ACCES_TITULAIRE, ACCES_PARENT, ou None si le citoyen n'a aucun droit sur l'acte."""
        raise NotImplementedError

    def concerne(self, citoyen):
        return self.acces(citoyen) is not None

    @staticmethod
    def trouver_actes_disponibles(citoyen, inclure_enfants=False):
        """Actes disponibles du citoyen (accès TITULAIRE) ou, avec inclure_enfants, ceux de ses enfants
        encore sous accès parental (accès PARENT, RG3)."""
        p = citoyen.personne
        if not inclure_enfants:
            resultat = ActeNaissance.query.filter_by(personne_id=p.id, disponible=True).all()
            for m in p.mariages():
                if m.acte is not None and m.acte.disponible:
                    resultat.append(m.acte)
            return resultat
        ids = [e.id for e in p.enfants_mineurs()]
        if not ids:
            return []
        return ActeNaissance.query.filter(
            ActeNaissance.personne_id.in_(ids), ActeNaissance.disponible.is_(True)).all()


class ActeNaissance(Acte):
    personne_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    personne = db.relationship("Personne", foreign_keys=[personne_id])
    __mapper_args__ = {"polymorphic_identity": "naissance"}
    libelle_type = "Acte de naissance"

    @property
    def intitule(self):
        return self.personne.nom_complet

    def acces(self, citoyen):
        p = citoyen.personne
        if self.personne_id == p.id:
            return ACCES_TITULAIRE
        enfant = self.personne
        if enfant is not None and p.id in (enfant.pere_id, enfant.mere_id) and enfant.est_sous_acces_parental():
            return ACCES_PARENT
        return None


class ActeMariage(Acte):
    mariage_id = db.Column(db.Integer, db.ForeignKey("mariage.id"))
    mariage = db.relationship("Mariage", backref=db.backref("acte", uselist=False))
    __mapper_args__ = {"polymorphic_identity": "mariage"}
    libelle_type = "Acte de mariage"

    @property
    def intitule(self):
        return f"{self.mariage.epoux.nom_complet} et {self.mariage.epouse.nom_complet}"

    def acces(self, citoyen):
        return ACCES_TITULAIRE if citoyen.personne_id in (self.mariage.epoux_id, self.mariage.epouse_id) else None


# ----------------------------------------------------------------------------
# Rendez-vous
# ----------------------------------------------------------------------------
class Creneau(db.Model):
    __tablename__ = "creneau"
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, nullable=False)
    heure_debut = db.Column(db.Time, nullable=False)
    heure_fin = db.Column(db.Time, nullable=False)
    capacite = db.Column(db.Integer, nullable=False, default=3)
    ferme = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (db.UniqueConstraint("date", "heure_debut", name="uq_creneau"),)
    rendez_vous = db.relationship("RendezVous", backref="creneau")

    @property
    def places_prises(self):
        return sum(1 for r in self.rendez_vous if r.statut != StatutRdv.ANNULE)

    @property
    def places_restantes(self):
        return max(self.capacite - self.places_prises, 0)

    @property
    def est_passe(self):
        return datetime.combine(self.date, self.heure_debut) < datetime.now()

    def est_disponible(self):
        return not self.ferme and self.places_restantes > 0 and not self.est_passe


class RendezVous(db.Model):
    __tablename__ = "rendez_vous"
    id = db.Column(db.Integer, primary_key=True)
    demande_id = db.Column(db.Integer, db.ForeignKey("demande.id"), nullable=False)
    creneau_id = db.Column(db.Integer, db.ForeignKey("creneau.id"), nullable=False)
    statut = db.Column(db.Enum(StatutRdv), nullable=False, default=StatutRdv.PLANIFIE)
    date_creation = db.Column(db.DateTime, nullable=False, default=datetime.now)

    def confirmer(self):
        self.statut = StatutRdv.CONFIRME

    def annuler(self):
        self.statut = StatutRdv.ANNULE

    @property
    def est_actif(self):
        return self.statut in (StatutRdv.PLANIFIE, StatutRdv.CONFIRME)

    @property
    def classe_statut(self):
        return STATUT_CLASSE[self.statut]


# ----------------------------------------------------------------------------
# Justificatifs de décès et de divorce
# ----------------------------------------------------------------------------
class Justificatif(db.Model):
    __tablename__ = "justificatif"
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.Enum(TypeJustificatif), nullable=False)
    date_depot = db.Column(db.DateTime, nullable=False, default=datetime.now)
    date_evenement = db.Column(db.Date, nullable=False)      # date du décès ou du jugement
    reference_piece = db.Column(db.String(60))               # n° du certificat ou du jugement
    nom_fichier = db.Column(db.String(120), nullable=False)  # nom de stockage (aléatoire)
    nom_original = db.Column(db.String(200))
    statut = db.Column(db.Enum(StatutJustificatif), nullable=False,
                       default=StatutJustificatif.EN_ATTENTE)
    motif_rejet = db.Column(db.Text)
    date_traitement = db.Column(db.DateTime)
    deposant_id = db.Column(db.Integer, db.ForeignKey("citoyen.id"), nullable=False)
    mariage_id = db.Column(db.Integer, db.ForeignKey("mariage.id"), nullable=False)
    defunt_id = db.Column(db.Integer, db.ForeignKey("personne.id"))
    agent_id = db.Column(db.Integer, db.ForeignKey("agent_etat_civil.id"))
    deposant = db.relationship("Citoyen", foreign_keys=[deposant_id], backref="justificatifs")
    mariage = db.relationship("Mariage", backref="justificatifs")
    defunt = db.relationship("Personne", foreign_keys=[defunt_id])
    agent = db.relationship("AgentEtatCivil", foreign_keys=[agent_id])

    @property
    def classe_statut(self):
        return STATUT_CLASSE[self.statut]

    def valider(self, agent):
        """RG9, RG10 (effets) et RG11 (permission requise)."""
        if not agent.a_permission(PERMISSION_VALIDER_JUSTIFICATIF):
            raise PermissionError("Vous n'avez pas la permission de valider les justificatifs (RG11).")
        if self.statut != StatutJustificatif.EN_ATTENTE:
            raise ValueError("Ce justificatif a déjà été traité.")
        mariage = self.mariage
        if not mariage.en_cours:
            raise ValueError("Ce mariage est déjà dissous.")
        if self.type == TypeJustificatif.DECES:
            defunt = self.defunt
            defunt.est_decede = True
            if defunt.compte is not None:
                defunt.compte.desactiver()                                      # RG9
            dissous = defunt.mariages_en_cours()     # RG9 : tous les mariages en cours du défunt
            for m in dissous:
                m.dissoudre(EtatMariage.DISSOUS_DECES, self.date_evenement)
        else:
            mariage.dissoudre(EtatMariage.DISSOUS_DIVORCE, self.date_evenement)  # RG10
            dissous = [mariage]
        self.statut = StatutJustificatif.VALIDE
        self.agent = agent
        self.date_traitement = datetime.now()
        return dissous

    def rejeter(self, agent, motif):
        if not agent.a_permission(PERMISSION_VALIDER_JUSTIFICATIF):
            raise PermissionError("Vous n'avez pas la permission de traiter les justificatifs (RG11).")
        if self.statut != StatutJustificatif.EN_ATTENTE:
            raise ValueError("Ce justificatif a déjà été traité.")
        if not motif or not motif.strip():
            raise ValueError("Le motif du rejet est obligatoire.")
        self.statut = StatutJustificatif.REJETE
        self.motif_rejet = motif.strip()
        self.agent = agent
        self.date_traitement = datetime.now()


# ----------------------------------------------------------------------------
# Rattachement d'un compte adulte à son dossier d'état civil existant (confirmé par un agent)
# ----------------------------------------------------------------------------
class Rattachement(db.Model):
    __tablename__ = "rattachement"
    id = db.Column(db.Integer, primary_key=True)
    citoyen_id = db.Column(db.Integer, db.ForeignKey("citoyen.id"), unique=True, nullable=False)
    dossier_id = db.Column(db.Integer, db.ForeignKey("personne.id"), nullable=False)
    cni = db.Column(db.String(30), nullable=False)            # CNI déclarée, attribuée à la validation
    nom_mere = db.Column(db.String(80))
    statut = db.Column(db.Enum(StatutRattachement), nullable=False, default=StatutRattachement.EN_ATTENTE)
    date_demande = db.Column(db.DateTime, nullable=False, default=datetime.now)
    date_traitement = db.Column(db.DateTime)
    motif_rejet = db.Column(db.Text)
    agent_id = db.Column(db.Integer, db.ForeignKey("agent_etat_civil.id"))
    citoyen = db.relationship("Citoyen", backref=db.backref("rattachement", uselist=False))
    dossier = db.relationship("Personne", foreign_keys=[dossier_id])
    agent = db.relationship("AgentEtatCivil", foreign_keys=[agent_id])

    @property
    def classe_statut(self):
        return STATUT_CLASSE[self.statut]

    def _verifier_en_attente(self):
        if self.statut != StatutRattachement.EN_ATTENTE:
            raise ValueError("Ce rattachement a déjà été traité.")

    def valider(self, agent):
        """L'agent a vérifié la CNI originale : le dossier existant devient celui du citoyen."""
        self._verifier_en_attente()
        autre = Personne.query.filter(Personne.numero_cni == self.cni,
                                      Personne.id != self.dossier_id).first()
        if autre is not None:
            raise ValueError("Ce numéro de CNI est déjà attribué à une autre personne.")
        self.dossier.numero_cni = self.cni
        self.statut = StatutRattachement.VALIDE
        self.agent = agent
        self.date_traitement = datetime.now()

    def rejeter(self, agent, motif):
        """Le dossier reste intact ; le compte conserve une identité distincte, sans accès à l'acte."""
        self._verifier_en_attente()
        if not motif or not motif.strip():
            raise ValueError("Le motif du rejet est obligatoire.")
        d = self.dossier
        nouvelle = Personne(numero_cni=self.cni, nom=d.nom, prenoms=d.prenoms, sexe=d.sexe,
                            date_naissance=d.date_naissance, lieu_naissance=d.lieu_naissance)
        db.session.add(nouvelle)
        db.session.flush()
        self.citoyen.personne = nouvelle
        self.statut = StatutRattachement.REJETE
        self.motif_rejet = motif.strip()
        self.agent = agent
        self.date_traitement = datetime.now()


# ----------------------------------------------------------------------------
# Journaux de traçabilité (RG12 : non modifiables, non supprimables)
# ----------------------------------------------------------------------------
class EntreeJournal(db.Model):
    __tablename__ = "entree_journal"
    id = db.Column(db.Integer, primary_key=True)
    horodatage = db.Column(db.DateTime, nullable=False, default=datetime.now)
    action = db.Column(db.String(60), nullable=False)
    details = db.Column(db.Text)
    auteur_id = db.Column(db.Integer, db.ForeignKey("utilisateur.id"), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    auteur = db.relationship("Utilisateur")
    __mapper_args__ = {"polymorphic_on": type, "polymorphic_identity": "entree"}


class EntreeJournalAgent(EntreeJournal):
    __mapper_args__ = {"polymorphic_identity": "agent"}


class EntreeJournalAdmin(EntreeJournal):
    __mapper_args__ = {"polymorphic_identity": "admin"}


@event.listens_for(EntreeJournal, "before_update", propagate=True)
def _journal_interdit_modification(mapper, connection, target):
    raise PermissionError("RG12 : une entrée de journal ne peut pas être modifiée.")


@event.listens_for(EntreeJournal, "before_delete", propagate=True)
def _journal_interdit_suppression(mapper, connection, target):
    raise PermissionError("RG12 : une entrée de journal ne peut pas être supprimée.")


# Les déclencheurs SQLite qui doublent cette protection sont posés à chaque démarrage par
# app/schema.py, y compris sur une base créée par une version antérieure.


# ----------------------------------------------------------------------------
# Classes techniques (hors diagramme)
# ----------------------------------------------------------------------------
class Compteur(db.Model):
    """Dernière valeur attribuée par préfixe et par année (NAI-2026, AN-2026…) : numérotation atomique (RG2)."""

    __tablename__ = "compteur"
    cle = db.Column(db.String(20), primary_key=True)
    valeur = db.Column(db.Integer, nullable=False)


class Notification(db.Model):
    """Centre de notifications (maquette 03) : classe technique hors diagramme, comme dans la version Django."""

    __tablename__ = "notification"
    id = db.Column(db.Integer, primary_key=True)
    destinataire_id = db.Column(db.Integer, db.ForeignKey("utilisateur.id"), nullable=False, index=True)
    titre = db.Column(db.String(120), nullable=False)
    message = db.Column(db.Text, nullable=False)
    niveau = db.Column(db.String(6), nullable=False, default="INFO")      # SUCCES, INFO, ALERTE, ERREUR
    lien = db.Column(db.String(200))
    lue = db.Column(db.Boolean, nullable=False, default=False)
    date = db.Column(db.DateTime, nullable=False, default=datetime.now)
    destinataire = db.relationship("Utilisateur")

    @staticmethod
    def non_lues(utilisateur):
        return Notification.query.filter_by(destinataire_id=utilisateur.id, lue=False).count()
