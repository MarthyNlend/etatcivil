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
git clone -b main \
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
```
bash deploiement/deployer.sh --superadmin NOM "Prénoms"
```

`regler.sh` écrit `.env` (droits 600) : domaine, `SECRET_KEY` engendrée,
et `DEMO_MODE=0` : **aucune donnée de démonstration**, ni comptes ni
encadré sur la page de connexion. Relancé, il conserve la clé.

La base démarre vide, avec le seul référentiel des permissions (RG11).
`--superadmin` crée **l'unique** super administrateur : identifiant
`ADM-xxxx` et mot de passe de 16 caractères engendrés, **affichés une
seule fois** dans le terminal, écrits nulle part. Mot de passe perdu :

```
bash deploiement/deployer.sh --superadmin --reinitialiser ADM-1234
```

Ensuite, depuis l'interface : le super administrateur crée les agents et
leur attribue la permission de valider les justificatifs ; les agents
ouvrent les créneaux de rendez-vous dans leur agenda.

`deployer.sh` contrôle `.env`, le DNS et le frontal, construit l'image,
attend que l'application soit saine, dépose `etatcivil.caddy` dans les
sites du frontal et recharge Caddy **sans interruption**.

## 3. Exploitation

| Commande | Rôle |
|---|---|
| `bash deploiement/deployer.sh --etat` | relevé : service, HTTPS, journaux |
| `bash deploiement/deployer.sh --sauvegarde` | archive base + clé + fichiers |
| `bash deploiement/deployer.sh --retirer` | dépublier et arrêter, données gardées |
| `bash deploiement/deployer.sh --superadmin …` | créer ou réinitialiser le super administrateur |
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
- **Jamais de démonstration en ligne** : `DEMO_MODE=1` verserait les
  comptes du README, aux mots de passe publics. `reinitialiser.py`, qui
  efface la base, n'est volontairement pas dans l'image.
- **Un seul processus gunicorn** (quatre fils) : SQLite n'admet qu'un
  écrivain, et la mise à niveau du schéma au démarrage n'est pas protégée
  contre des processus concurrents. Pour davantage de charge : PostgreSQL.
- **Aucun journal d'accès**, ni gunicorn ni Caddy : les liens de
  vérification des actes portent un jeton.
- Le démarrage est **refusé** si `SECRET_KEY` fait moins de 32 caractères
  ou si l'adresse publique n'est pas en https (`wsgi.py`).
