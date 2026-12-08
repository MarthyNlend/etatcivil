# Mise en ligne de l'état civil

Serveur partagé (Netcup, ARM64). Un frontal Caddy unique détient les ports
80 et 443 pour toutes les applications ; celle-ci le rejoint par le réseau
Docker `frontal` et ne publie aucun port.

## 1. DNS (une fois)

Chez LWS, écran **« Zone DNS »** — jamais « Sous-domaines », qui écraserait
les enregistrements existants :

| Type | Nom | Valeur | TTL |
|---|---|---|---|
| A | `etatcivil` | `152.53.116.238` | 15 min |

## 2. Première installation (sur le serveur)

Une ligne à la fois : le terminal coupe les lignes longues.

```
git clone -b williamBranche \
  https://github.com/MarthyNlend/etatcivil.git ~/etatcivil
```
```
cd ~/etatcivil
```
```
bash deploiement/regler.sh
```
```
bash deploiement/deployer.sh
```

`regler.sh` écrit `.env` (droits 600) : domaine, `SECRET_KEY` engendrée,
mode démonstration. Relancé, il conserve la clé. Sans démonstration :
`DEMO_MODE=0 bash deploiement/regler.sh`.

`deployer.sh` contrôle `.env`, le DNS et le frontal, construit l'image,
attend que l'application soit saine, dépose `etatcivil.caddy` dans les
sites du frontal et recharge Caddy **sans interruption**.

## 3. Exploitation

| Commande | Rôle |
|---|---|
| `bash deploiement/deployer.sh --etat` | relevé : service, HTTPS, journaux |
| `bash deploiement/deployer.sh --sauvegarde` | archive base + clé + fichiers |
| `bash deploiement/deployer.sh --retirer` | dépublier et arrêter, données gardées |
| `git pull && bash deploiement/deployer.sh` | mettre à jour |

Le code vit dans l'image : après un `git pull`, il faut **reconstruire**
(`deployer.sh`), pas seulement redémarrer.

## 4. Ce qu'il faut savoir

- **La clé de signature des actes** (`instance/cle_signature.pem`) est créée
  au premier démarrage, dans le volume `etatcivil_instance`. La perdre rend
  tous les actes déjà signés invérifiables. **Sauvegardez dès la mise en
  ligne**, puis copiez l'archive hors du serveur : elle contient aussi des
  données personnelles.
- **Le volume** `etatcivil_instance` porte toutes les données. Jamais de
  `docker compose down -v`.
- **Mode démonstration** : les comptes du README ont des mots de passe
  publics. Pour une ouverture réelle : `DEMO_MODE=0`, sur une base vierge.
- **Un seul processus gunicorn** (quatre fils) : SQLite n'admet qu'un
  écrivain, et la mise à niveau du schéma au démarrage n'est pas protégée
  contre des processus concurrents. Pour davantage de charge : PostgreSQL.
- **Aucun journal d'accès**, ni gunicorn ni Caddy : les liens de
  vérification des actes portent un jeton.
- Le démarrage est **refusé** si `SECRET_KEY` fait moins de 32 caractères
  ou si l'adresse publique n'est pas en https (`wsgi.py`).
