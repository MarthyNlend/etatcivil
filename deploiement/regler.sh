#!/usr/bin/env bash
# Écrit ou complète .env, à la racine du dépôt. Non interactif : rien à saisir.
#
#     bash deploiement/regler.sh                     domaine par défaut
#     bash deploiement/regler.sh etat.exemple.cm     autre domaine
#     DEMO_MODE=0 bash deploiement/regler.sh         sans comptes de démonstration
#
# Relancé, il CONSERVE la SECRET_KEY existante : la changer déconnecterait
# tout le monde. Les autres valeurs existantes servent de défaut.
set -euo pipefail
cd "$(dirname "$0")/.."

DOMAINE_PAR_DEFAUT="etatcivil.the7ing.site"

existant() {    # valeur d'une variable dans le .env actuel, sans guillemets
    [ -f .env ] || return 0
    sed -n "s/^$1=//p" .env | tail -n 1 | tr -d "'\""
}

cle=$(existant SECRET_KEY)
if [ ${#cle} -lt 32 ]; then
    cle=$(openssl rand -hex 32)
    echo "SECRET_KEY engendrée." >&2
else
    echo "SECRET_KEY existante conservée." >&2
fi

domaine="${1:-$(existant DOMAINE)}"
domaine="${domaine:-$DOMAINE_PAR_DEFAUT}"
if ! [[ "$domaine" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]]; then
    echo "Domaine invalide : $domaine" >&2; exit 1
fi

demo="${DEMO_MODE:-$(existant DEMO_MODE)}"
demo="${demo:-1}"
case "$demo" in 0|1) ;; *) echo "DEMO_MODE vaut 0 ou 1." >&2; exit 1;; esac

majorite="$(existant AGE_MAJORITE)"
majorite="${majorite:-18}"

umask 077
provisoire=$(mktemp .env.XXXXXX)
{
    echo "# Réglages de production — jamais dans Git (droits 600)."
    echo "DOMAINE=$domaine"
    echo "SECRET_KEY=$cle"
    echo "# 1 : comptes de démonstration (mots de passe publics). 0 : base vide."
    echo "DEMO_MODE=$demo"
    echo "AGE_MAJORITE=$majorite"
} > "$provisoire"
mv "$provisoire" .env
chmod 600 .env

echo "  .env écrit : domaine $domaine, démonstration $demo" >&2
[ "$demo" = 1 ] && echo "  ATTENTION : comptes de démonstration actifs." >&2
exit 0
