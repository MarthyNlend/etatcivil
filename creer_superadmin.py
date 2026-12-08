"""Super administrateur de la production.

    python creer_superadmin.py NOM "Prénoms"            crée le compte (un seul)
    python creer_superadmin.py --reinitialiser ADM-1234   nouveau mot de passe

Identifiant et mot de passe sont engendrés (RG1) et affichés UNE SEULE FOIS, ici : ils ne sont
écrits dans aucun fichier ni journal. Sur le serveur : bash deploiement/deployer.sh --superadmin …
"""
import sys

from app.amorcage import AmorcageImpossible, creer_super_administrateur, reinitialiser_mot_de_passe
from wsgi import fabriquer


def main(arguments):
    if len(arguments) == 2 and arguments[0] == "--reinitialiser":
        action, parametres = reinitialiser_mot_de_passe, arguments[1:]
    elif len(arguments) == 2 and not arguments[0].startswith("-"):
        action, parametres = creer_super_administrateur, arguments
    else:
        print(__doc__, file=sys.stderr)
        return 2
    app = fabriquer()
    with app.app_context():
        try:
            login, mot_de_passe = action(*parametres)
        except AmorcageImpossible as e:
            print(f"Refusé : {e}", file=sys.stderr)
            return 1
    print("Super administrateur — notez ces identifiants, ils ne seront plus affichés :")
    print(f"  Identifiant  : {login}")
    print(f"  Mot de passe : {mot_de_passe}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
