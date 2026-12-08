"""Amorçage d'une base de production : le strict nécessaire, sans aucune donnée de démonstration.

- Référentiel des permissions (RG11) : sans la permission VALIDER_JUSTIFICATIF en base, le super
  administrateur ne pourrait l'attribuer à aucun agent, et aucun justificatif ne serait jamais traité.
  Posé à chaque démarrage, sans effet s'il existe déjà.
- Super administrateur : créé par une commande explicite (creer_superadmin.py), jamais au démarrage.
  Identifiant et mot de passe engendrés (RG1), affichés une seule fois, jamais écrits nulle part.
"""
import secrets

from .extensions import db
from .models import PERMISSION_VALIDER_JUSTIFICATIF, Permission, SuperAdministrateur, Utilisateur

PERMISSIONS = {
    PERMISSION_VALIDER_JUSTIFICATIF: "Valider ou rejeter les justificatifs de décès et de divorce",
}
LONGUEUR_MOT_DE_PASSE_ADMIN = 16


class AmorcageImpossible(RuntimeError):
    pass


def poser_referentiel():
    """Crée les permissions manquantes. Idempotent ; rend les codes créés."""
    existants = {p.code for p in Permission.query.all()}
    crees = [code for code in PERMISSIONS if code not in existants]
    for code in crees:
        db.session.add(Permission(code=code, libelle=PERMISSIONS[code]))
    db.session.commit()
    return crees


def _login_libre():
    for _ in range(100):
        login = f"ADM-{secrets.randbelow(9000) + 1000}"
        if not Utilisateur.query.filter_by(login=login).first():
            return login
    raise AmorcageImpossible("Aucun identifiant ADM-xxxx libre.")


def creer_super_administrateur(nom, prenoms):
    """Crée le super administrateur ; refuse s'il en existe déjà un. Rend (login, mot de passe)."""
    nom, prenoms = (nom or "").strip().upper(), (prenoms or "").strip()
    if not nom or not prenoms:
        raise AmorcageImpossible("Le nom et les prénoms sont obligatoires.")
    if SuperAdministrateur.query.first() is not None:
        raise AmorcageImpossible("Un super administrateur existe déjà. Pour un nouveau mot de passe : "
                                 "--reinitialiser <identifiant>.")
    mot_de_passe = Utilisateur.generer_mot_de_passe(LONGUEUR_MOT_DE_PASSE_ADMIN)
    admin = SuperAdministrateur(login=_login_libre(), nom=nom, prenoms=prenoms)
    admin.definir_mot_de_passe(mot_de_passe)
    db.session.add(admin)
    db.session.commit()
    return admin.login, mot_de_passe


def reinitialiser_mot_de_passe(login):
    """Nouveau mot de passe pour un super administrateur (perte du précédent). Le réactive."""
    admin = SuperAdministrateur.query.filter_by(login=(login or "").strip().upper()).first()
    if admin is None:
        raise AmorcageImpossible(f"Aucun super administrateur « {login} ».")
    mot_de_passe = Utilisateur.generer_mot_de_passe(LONGUEUR_MOT_DE_PASSE_ADMIN)
    admin.definir_mot_de_passe(mot_de_passe)
    admin.activer()
    db.session.commit()
    return admin.login, mot_de_passe
