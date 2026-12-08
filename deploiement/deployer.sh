#!/usr/bin/env bash
# Mise en service de l'état civil derrière le frontal Caddy partagé.
#
#     bash deploiement/deployer.sh               construire, démarrer, publier
#     bash deploiement/deployer.sh --etat        relevé, sans rien changer
#     bash deploiement/deployer.sh --sauvegarde  archive de la base et de la clé
#     bash deploiement/deployer.sh --retirer     dépublier et arrêter (données gardées)
#     bash deploiement/deployer.sh --superadmin NOM "Prénoms"
#                                                créer le super administrateur
#     bash deploiement/deployer.sh --superadmin --reinitialiser ADM-1234
#                                                nouveau mot de passe
#
# Depuis n'importe où ; idempotent. Ne touche jamais aux autres applications.
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSITION="deploiement/docker-compose.production.yml"
SITES="${FRONTAL_SITES:-$HOME/AppSuivi/sasi-ia/config/proxy/sites}"
SITE="$SITES/etatcivil.caddy"

rouge() { printf '\033[31m%s\033[0m\n' "$*"; }
vert()  { printf '\033[32m%s\033[0m\n' "$*"; }
titre() { printf '\n\033[1m%s\033[0m\n' "$*"; }

composer() { docker compose -f "$COMPOSITION" --env-file .env "$@"; }

# Conteneur du frontal, retrouvé par ses étiquettes compose, pas par son nom.
caddy_id() {
    docker ps -q --filter label=com.docker.compose.project=frontal \
                 --filter label=com.docker.compose.service=caddy | head -n 1
}

recharger_caddy() {
    local id; id=$(caddy_id)
    [ -n "$id" ] || { rouge "  Frontal Caddy introuvable."; exit 1; }
    # reload relit la configuration sans couper les connexions ; une
    # configuration invalide est refusée et l'ancienne reste en service.
    docker exec "$id" caddy reload --config /etc/caddy/Caddyfile
    vert "  frontal rechargé, sans interruption"
}

charger_env() {
    [ -f .env ] || { rouge "Fichier .env absent : bash deploiement/regler.sh"; exit 1; }
    set -a; . ./.env; set +a
}

verifier() {
    titre "Contrôles préalables"
    command -v docker >/dev/null || { rouge "Docker absent."; exit 1; }
    charger_env
    local cle="${SECRET_KEY:-}"
    [ ${#cle} -ge 32 ] || { rouge "SECRET_KEY trop courte."; exit 1; }
    [ -n "${DOMAINE:-}" ] || { rouge "DOMAINE absent de .env."; exit 1; }
    vert "  .env complet — domaine $DOMAINE"

    docker network inspect frontal >/dev/null 2>&1 \
        || { rouge "  Réseau « frontal » absent : le frontal n'est pas en place."; exit 1; }
    [ -d "$SITES" ] || { rouge "  Dossier des sites introuvable : $SITES"; exit 1; }
    [ -n "$(caddy_id)" ] || { rouge "  Le frontal Caddy ne tourne pas."; exit 1; }
    vert "  frontal présent"

    local attendue resolue
    attendue=$(curl -fsS --max-time 10 https://api.ipify.org 2>/dev/null || echo inconnue)
    resolue=$(getent hosts "$DOMAINE" 2>/dev/null | awk '{print $1; exit}')
    if [ -z "$resolue" ]; then
        rouge "  $DOMAINE ne se résout pas : créez l'enregistrement A (Zone DNS)."
        echo  "    Pour passer outre : PASSER_DNS=1 bash $0"
        [ "${PASSER_DNS:-}" = 1 ] || exit 1
    elif [ "$attendue" != inconnue ] && [ "$resolue" != "$attendue" ]; then
        rouge "  $DOMAINE pointe vers $resolue, or cette machine est $attendue."
        [ "${PASSER_DNS:-}" = 1 ] || exit 1
    else
        vert "  $DOMAINE → $resolue, c'est bien cette machine"
    fi
}

demarrer() {
    titre "Construction et démarrage"
    composer up -d --build
    titre "Attente de l'application"
    local id etat essais=0
    id=$(composer ps -q etatcivil)
    until [ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" = healthy ]; do
        essais=$((essais + 1))
        etat=$(docker inspect -f '{{.State.Status}}' "$id")
        if [ "$etat" != running ] || [ "$essais" -gt 30 ]; then
            rouge "  L'application ne répond pas ($etat)."
            composer logs --tail 30 etatcivil
            exit 1
        fi
        sleep 2
    done
    vert "  application prête"
}

publier() {
    titre "Publication sur le frontal"
    sed "s/__DOMAINE__/$DOMAINE/" deploiement/etatcivil.caddy > "$SITE"
    vert "  $SITE écrit"
    recharger_caddy
}

etat() {
    charger_env
    titre "Service"
    composer ps
    titre "Accès public"
    local code
    code=$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' \
                "https://$DOMAINE/connexion" 2>/dev/null || true)
    case "$code" in
        200) vert  "  HTTPS 200 — certificat obtenu, application joignable" ;;
        000) rouge "  Aucune réponse. Le certificat peut demander une minute." ;;
        502|503) rouge "  HTTPS $code — le frontal répond, pas l'application." ;;
        *)   rouge "  HTTPS $code — réponse inattendue" ;;
    esac
    echo "  https://$DOMAINE"
    titre "Derniers journaux"
    composer logs --tail 8 etatcivil 2>/dev/null || true
}

sauvegarder() {
    charger_env
    titre "Sauvegarde"
    local horodatage destination
    horodatage=$(date +%Y%m%d-%H%M%S)
    destination="sauvegardes/etatcivil-$horodatage.tar.gz"
    mkdir -p sauvegardes && chmod 700 sauvegardes
    # Copie cohérente de SQLite par l'API de sauvegarde, jamais par une
    # simple copie du fichier pendant une écriture.
    composer exec -T etatcivil python -c 'import sqlite3
s = sqlite3.connect("instance/etatcivil.db")
d = sqlite3.connect("/tmp/etatcivil.db")
s.backup(d); d.close(); s.close()'
    composer exec -T etatcivil tar czf - --exclude=instance/etatcivil.db \
        -C / tmp/etatcivil.db -C /app instance > "$destination"
    composer exec -T etatcivil rm -f /tmp/etatcivil.db
    chmod 600 "$destination"
    vert "  $destination ($(du -h "$destination" | cut -f1))"
    echo "  Contient la clé de signature et des données personnelles :"
    echo "  copiez-la HORS du serveur, puis effacez-la ici."
}

superadmin() {
    charger_env
    titre "Super administrateur"
    # Identifiants affichés ici seulement : la sortie d'un « exec » ne va pas
    # dans les journaux du conteneur.
    composer exec -T etatcivil python creer_superadmin.py "$@"
}

rappel_superadmin() {
    local n
    n=$(composer exec -T etatcivil python -c 'from wsgi import fabriquer
from app.models import SuperAdministrateur
with fabriquer().app_context(): print(SuperAdministrateur.query.count())' \
        2>/dev/null | tail -n 1)
    if [ "$n" = 0 ]; then
        titre "Aucun super administrateur"
        echo "  bash deploiement/deployer.sh --superadmin NOM \"Prénoms\""
    fi
}

retirer() {
    charger_env
    titre "Retrait"
    if [ -f "$SITE" ]; then
        rm -f "$SITE"
        recharger_caddy
    fi
    composer down          # sans -v : le volume instance est conservé
    vert "  arrêté ; données conservées dans le volume etatcivil_instance"
}

case "${1:-}" in
    "")           verifier; demarrer; publier; etat; rappel_superadmin ;;
    --etat)       etat ;;
    --sauvegarde) sauvegarder ;;
    --retirer)    retirer ;;
    --superadmin) shift; superadmin "$@" ;;
    -h|--help)    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' ;;
    *)            rouge "Argument inconnu : $1"; exit 1 ;;
esac
