"""Mise à niveau du schéma d'une base existante, exécutée à chaque démarrage.

`db.create_all()` crée les tables manquantes mais ne modifie jamais une table existante : une base
créée par une version antérieure ne recevrait ni les nouvelles colonnes ni les déclencheurs.
Chaque évolution est donc une étape numérotée, appliquée une seule fois et inscrite dans la table
`schema_version`. Les étapes sont idempotentes : rejouées sur une base déjà à jour, elles ne
changent rien. Ajouter une évolution = ajouter une fonction à ETAPES, sans jamais modifier les
précédentes.
"""
import secrets

from sqlalchemy import inspect, text

from .extensions import db

DECLENCHEURS_JOURNAL = {
    "journal_no_update": "UPDATE",
    "journal_no_delete": "DELETE",
}


def _colonnes(connexion, table):
    return {c["name"] for c in inspect(connexion).get_columns(table)}


def _etape_1_jeton_verification(connexion):
    """Jeton aléatoire des actes (vérification par QR code sans énumération des numéros)."""
    if "jeton_verification" not in _colonnes(connexion, "acte"):
        connexion.execute(text("ALTER TABLE acte ADD COLUMN jeton_verification VARCHAR(32)"))
    ids = connexion.execute(text("SELECT id FROM acte WHERE jeton_verification IS NULL "
                                 "OR jeton_verification = ''")).scalars().all()
    for id_ in ids:
        connexion.execute(text("UPDATE acte SET jeton_verification = :j WHERE id = :id"),
                          {"j": secrets.token_urlsafe(12), "id": id_})
    connexion.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_acte_jeton_verification "
                           "ON acte (jeton_verification)"))


def _etape_2_signature_des_actes(connexion):
    """RG14 : colonnes de la signature numérique. Les actes déjà disponibles sont signés au démarrage
    suivant l'application de cette étape (create_app), une seule fois."""
    existantes = _colonnes(connexion, "acte")
    for nom, type_sql in (("empreinte_sha256", "VARCHAR(64)"), ("signature", "VARCHAR(100)"),
                          ("date_signature", "DATETIME"), ("cle_signature", "VARCHAR(16)")):
        if nom not in existantes:
            connexion.execute(text(f"ALTER TABLE acte ADD COLUMN {nom} {type_sql}"))


ETAPES = [_etape_1_jeton_verification, _etape_2_signature_des_actes]


def _poser_declencheurs_journal(connexion):
    """RG12 au niveau de la base : toute modification ou suppression du journal est refusée."""
    for nom, evenement in DECLENCHEURS_JOURNAL.items():
        connexion.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS {nom} BEFORE {evenement} ON entree_journal "
            "BEGIN SELECT RAISE(ABORT, 'RG12 : journal non modifiable'); END;"))


def mettre_a_niveau():
    """Crée les tables manquantes, applique les étapes en attente et vérifie les déclencheurs.

    Retourne les numéros des étapes appliquées lors de cet appel."""
    appliquees = []
    db.create_all()
    with db.engine.begin() as connexion:
        connexion.execute(text("CREATE TABLE IF NOT EXISTS schema_version "
                               "(version INTEGER PRIMARY KEY, date_application TIMESTAMP "
                               "DEFAULT CURRENT_TIMESTAMP)"))
        faites = set(connexion.execute(text("SELECT version FROM schema_version")).scalars())
        for numero, etape in enumerate(ETAPES, start=1):
            if numero not in faites:
                etape(connexion)
                connexion.execute(text("INSERT INTO schema_version (version) VALUES (:v)"), {"v": numero})
                appliquees.append(numero)
        if connexion.dialect.name == "sqlite":
            _poser_declencheurs_journal(connexion)
    return appliquees


def reconstruire():
    """Supprime toutes les tables puis reconstruit un schéma à jour (utilisé par reinitialiser.py).

    `db.drop_all()` supprime la table du journal et, avec elle, ses déclencheurs : la reconstruction
    passe donc par `mettre_a_niveau()`, qui les pose de nouveau."""
    db.drop_all()
    with db.engine.begin() as connexion:
        connexion.execute(text("DROP TABLE IF EXISTS schema_version"))
    mettre_a_niveau()
