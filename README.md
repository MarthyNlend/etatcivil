# Application de gestion de l'état civil

Projet du groupe n°84 (GIT/GLO 4), ENSPD Douala. Application web en **Python (Flask + SQLite)** qui implémente la
version 2 du cahier des charges : demandes d'actes de naissance et de mariage, rendez-vous, validation par
l'administration, consultation et téléchargement des actes en PDF, suivi de la situation matrimoniale,
justificatifs de décès et de divorce, permissions et journaux de traçabilité.

Trois espaces : **citoyen** (adapté au téléphone **et à l'ordinateur**), **agent d'état civil** et **super administrateur**.
L'application ne gère **aucun paiement** (RG4) : les formalités financières se font en présentiel.

## Installation et lancement

Prérequis : Python 3.10 ou plus récent.

```bash
python -m venv venv
venv\Scripts\activate            # Windows   (Linux/macOS : source venv/bin/activate)
pip install -r requirements.txt
python run.py
```

Ouvrir http://127.0.0.1:5000. Au premier lancement, la base `instance/etatcivil.db` est créée avec des
données de démonstration. Pour repartir de zéro : `python reinitialiser.py`.

Aucune ressource externe n'est chargée (polices, icônes, scripts) : la démonstration fonctionne **hors connexion**.

## Interface : téléphone, tablette et ordinateur

L'interface reprend le design system « Clean Lavender » de la version Django et les maquettes Claude Design
(écrans 01 à 20) : police Plus Jakarta Sans servie localement, planche d'icônes SVG, mêmes composants
(cartes, badges de statut, formulaires en étapes, modales, notifications flottantes). Conception d'abord pour
le téléphone, avec deux points de rupture communs :

| Largeur | Citoyen | Agent et super administrateur |
|---|---|---|
| moins de 600 px | barre de navigation en bas, une colonne, tableaux présentés en cartes | menu repliable, tableaux en cartes, planning jour par jour |
| 600 à 839 px | grilles à deux colonnes dans les formulaires | idem |
| 840 px et plus | menu latéral fixe, contenu en deux colonnes, étapes listées à gauche des formulaires | menu latéral fixe, liste et détail côte à côte |

Aucune grille n'est définie par un attribut `style` (un style en ligne l'emporterait sur les requêtes média) :
un test le vérifie. Pour essayer : ouvrir l'application et réduire ou agrandir la fenêtre.

Écrans ajoutés lors de la transposition : choix du type de demande (`/demandes/nouvelle`, maquette 05),
dépôt d'un justificatif en étapes (`/justificatifs`), centre de notifications (`/notifications`, maquette 03,
commun aux trois rôles), fiche des permissions d'un agent (`/admin/agents/<id>/permissions`, maquette 19),
liste et détail des demandes de l'agent (`/agent/demandes?sel=<id>`, maquettes 14 et 14T).

## Comment une personne consulte son propre acte

- **Enfant mineur** : il n'a pas de compte. Ses parents consultent et téléchargent son acte depuis leur compte, onglet
  *Mes actes › Mes enfants* (accès **PARENT**, RG3 : « tant que l'enfant est mineur »). La carte de l'acte indique la
  date de fin de cet accès.
- **À la majorité** (seuil `AGE_MAJORITE`, 18 ans par défaut), l'accès PARENT cesse : l'acte disparaît du compte
  des parents (403 « Accès refusé » par adresse directe) et un encadré leur explique pourquoi. Dès que l'identité est
  liée à un compte, l'accès PARENT est désactivé **définitivement**, même si le seuil est relevé ensuite (RG13).
- **Adulte** : il crée son compte avec sa CNI et renseigne le **nom de sa mère**. Si l'application retrouve un dossier
  correspondant (mêmes nom, prénoms, date et lieu de naissance, personne majeure, dossier sans compte, même nom de mère),
  le compte est créé avec un **rattachement « en attente »**.
- **Accès TITULAIRE** : une fois le rattachement confirmé, le citoyen retrouve ses actes existants, sans doublon de
  personne ni nouvelle demande (RG13).
- **Confirmation par un agent** : le citoyen se présente au guichet avec sa **CNI originale**. L'agent ouvre
  *Rattachements*, compare, coche « J'ai vérifié la CNI originale » puis confirme (la CNI est alors attribuée au dossier
  et les actes apparaissent) ou refuse avec un motif (le dossier reste intact, le compte devient un compte ordinaire).
- **Tant que le rattachement est en attente**, le compte n'a accès qu'à l'accueil et au profil : ni actes, ni nouvelles
  demandes, ni situation matrimoniale. Chaque décision est inscrite dans le journal des agents (RG12).
- Démonstration : inscrire **Sandrine NKOU**, née le 09/09/1998 à Douala, sexe féminin, mère **NKOU**, CNI au choix
  (ex. `120000111`) ; constater le blocage ; se connecter en agent (`AGT-2041` ou `AGT-2057`) › *Rattachements* › confirmer ;
  retourner sur le compte : l'acte `AN-1998-002871` apparaît.
- Cette fonction ajoute une classe `Rattachement` au diagramme de classes de la V2 (à ajouter à vos diagrammes).

## Format des actes

- **PDF** (une page A4) : en-tête bilingue, bandeau de titre, sections (enfant, père, mère, déclaration ou époux,
  épouse, mariage), **mentions marginales** (par exemple « Dissous par divorce le … »), lieu et date, officier d'état
  civil, filigrane « Copie numérique » et **QR code de vérification**.
- **Aperçu à l'écran** (bouton *Voir*) : même présentation que le PDF, avec boutons *Imprimer* et *Télécharger le PDF*.
- **Signature numérique (RG14)** : quand un acte est rendu disponible, son contenu (les rubriques imprimées) est
  mis sous forme canonique, son **empreinte SHA-256** est calculée, puis le message « empreinte | numéro |
  horodatage UTC » est signé avec la **clé privée Ed25519** de l'autorité (`app/signature.py`). L'empreinte et la
  date de signature sont imprimées sous le QR code. Une mention marginale (divorce, décès) entraîne une nouvelle
  signature : l'ancien PDF devient périmé.
- **Vérification d'authenticité (RG15)** : le QR code ouvre `/verification/<numéro>/<jeton>?e=<empreinte>`, une
  page publique à trois verdicts, **sans aucune donnée personnelle** :
  *authentique* ; *altéré* (signature invalide, données modifiées après signature, ou document présenté différent
  de l'acte en vigueur) ; *inconnu* (404). Le jeton aléatoire empêche d'énumérer les actes à partir de leurs
  numéros séquentiels. La clé publique est publiée sur `/verification/cle-publique.pem`. Pour que le QR code
  fonctionne sur un autre appareil, définir `BASE_URL` (par exemple `BASE_URL=http://192.168.1.20:5000`).

## Comptes de démonstration

| Rôle | Identifiant | Mot de passe | Utilité dans la démonstration |
|---|---|---|---|
| Citoyenne | `CIT-48213` | `Citoyen@2026` | Marie Claire Ngo Bayiha : 2 demandes, acte disponible, mariage dissous par divorce |
| Citoyen bloqué | `CIT-30571` | `Citoyen@2026` | Jean-Pierre Mbarga : marié en monogamie, refus RG5 |
| Citoyenne mariée | `CIT-61004` | `Citoyen@2026` | Chantal Ebah, épouse de Jean-Pierre : refus RG6 |
| Citoyen polygame | `CIT-82001` | `Citoyen@2026` | Ibrahim Moussa : 3 mariages en cours, un 4e est possible (RG7) |
| Citoyen libre | `CIT-77001` | `Citoyen@2026` | Kevin Tchouni : sans mariage |
| Agent autorisé | `AGT-2041` | `Agent@2026` | Thomas Ewane : permission de valider les justificatifs |
| Agent sans permission | `AGT-2057` | `Agent@2026` | Nadine Fouda : consultation seule des dissolutions (RG11) |
| Super administrateur | `ADM-0001` | `Admin@2026` | Paul Essomba : comptes agents, permissions, journaux |

Les comptes créés par l'application reçoivent un identifiant et un mot de passe **générés aléatoirement** (RG1).
Le mot de passe n'est affiché qu'une seule fois ; l'envoi par e-mail est simulé (fichiers dans `instance/outbox`).

## Scénario de démonstration (environ 10 minutes)

1. **Citoyenne** (`CIT-48213`) : accueil, prochain rendez-vous, suivi de la demande `NAI-2026-000201`, onglet *Actes*
   (acte de naissance, acte de mariage « dissous par divorce », onglet *Mes enfants*), téléchargement d'un PDF.
2. **Nouvelle demande de naissance** (assistant en 5 étapes) : la référence unique est attribuée, puis
   *Prendre rendez-vous* (calendrier, créneaux barrés lorsqu'ils sont complets).
3. **Blocage RG5** : connectez-vous avec `CIT-30571` et déposez une demande de mariage avec Marie Claire
   (CNI `123456789`, NGO BAYIHA, Marie Claire, 14/03/1996, Douala) : la demande est refusée avec le motif et la marche à suivre.
4. **Justificatif de divorce** : `CIT-30571` › Profil › Situation matrimoniale › déposer
   `exemples/jugement-divorce-exemple.pdf` (type *Divorce*).
5. **Agent sans permission** (`AGT-2057`) › Dissolutions : le bouton de validation est désactivé (RG11).
6. **Agent autorisé** (`AGT-2041`) › Dissolutions : ouvrir le document, cocher la vérification, valider.
   Le mariage passe à *dissous par divorce*, les deux conjoints sont libérés (RG10).
7. Retour sur `CIT-30571` : la même demande de mariage est maintenant acceptée.
8. **Agent** : tableau de bord, recherche par référence, dossier `NAI-2026-000218` → constater les formalités →
   valider → rendre l'acte disponible ; agenda des rendez-vous (ouvrir, fermer un créneau, modifier la capacité).
9. **Décès** : déposer `exemples/certificat-deces-exemple.pdf` (type *Décès du conjoint*) puis le valider :
   le compte du défunt devient inactif et ne peut plus se connecter (RG9).
10. **Super administrateur** : créer un agent (mot de passe généré), attribuer la permission, consulter
    le *journal des agents* et *mes actions* (lecture seule, RG12).
11. **RG3** : un citoyen qui essaie d'ouvrir l'acte d'un autre (adresse `/actes/<n°>`) reçoit « Accès refusé ».
12. **Rattachement d'un adulte à son acte** : créer le compte de Sandrine NKOU, puis la confirmation par un agent (voir ci-dessus).
13. **Format des actes** : *Mes actes* › *Voir* (aperçu), *PDF*, puis scanner le QR code ou suivre le lien
    « Vérifier l'authenticité » de l'aperçu (`/verification/<numéro>/<jeton>`).

## Correspondance avec le cahier des charges et la modélisation

| Besoin / règle | Où dans le code |
|---|---|
| BF1 comptes, mot de passe généré, statut actif/inactif (RG1) | `views/auth.py`, `models.Utilisateur`, `views/admin.py` |
| BF2, BF3 demandes, référence unique (RG2) | `views/citoyen.py`, `services.generer_reference_demande` |
| BF4 rendez-vous et créneaux | `views/citoyen.py`, `views/agent.py`, `models.Creneau`, `models.RendezVous` |
| BF5 vérification et validation | `services.py` (workflow), `views/agent.py` |
| BF6 consultation, PDF, historique des mariages (RG3, RG8) | `views/citoyen.py`, `pdf.py` |
| BF7 situation matrimoniale (RG5 à RG8) | `models.Personne.peut_se_marier` |
| BF8 justificatifs (RG9 à RG11) | `models.Justificatif`, `views/agent.py` |
| BF9 permissions et journaux (RG11, RG12) | `models.Permission`, `models.EntreeJournal*`, `views/admin.py` |
| Diagramme de classes (19 classes, 8 énumérations) | `app/models.py` |

Le journal (RG12) est protégé à **deux niveaux** : l'ORM refuse toute modification ou suppression, et des
déclencheurs SQLite l'interdisent au niveau de la base.

**Évolution du schéma** (`app/schema.py`) : à chaque démarrage, les tables manquantes sont créées, les étapes
de mise à niveau non encore appliquées sont exécutées (table `schema_version`) et les déclencheurs RG12 sont
vérifiés. Une base créée par une version antérieure est donc mise à jour sans perte de données. Toute
évolution du modèle doit ajouter une étape à `ETAPES`, sans modifier les précédentes.

**Numérotation** (RG2) : références et numéros d'actes sont réservés par un compteur (`Compteur`) incrémenté
de façon atomique ; deux dépôts simultanés ne peuvent pas recevoir la même référence.

## Structure

```
app/            models.py · services.py · security.py · navigation.py · pdf.py · seed.py · views/ · templates/ · static/
tests/          93 tests automatisés (règles RG1 à RG12, accès, sécurité, actes, schéma, interface, notifications)
exemples/       justificatifs PDF d'exemple pour la démonstration
run.py          lancement          reinitialiser.py   remise à zéro de la base de démonstration
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Couverture (objectif du cahier des charges : 80 %, branches comprises ; la commande échoue en dessous) :

```bash
pip install -r requirements-dev.txt
python -m coverage run -m unittest discover -s tests
python -m coverage report
```

## Qualité et exploitation (cahier des charges, 3.11 et 3.12)

```bash
python -m flake8                       # style PEP 8 ; convention du projet : 120 caractères (setup.cfg)
pip-audit -r requirements.txt          # vulnérabilités connues des dépendances, avant chaque livraison
```

- **Dépendances figées** : `requirements.txt` fixe la version exacte de chaque paquet, dépendances indirectes
  comprises ; `requirements-dev.txt` ajoute les outils de recette (coverage, flake8, pip-audit).
- **Journaux applicatifs** : `instance/logs/application.log` (rotation : 5 fichiers de 1 Mo), niveau
  avertissement et erreur. Une erreur du serveur y est décrite par la méthode, le nom de la vue, le numéro
  interne de l'utilisateur et la pile d'appels, **sans** chemin complet, chaîne de requête, contenu de formulaire
  ni identifiant ; les paramètres SQL sont masqués. L'utilisateur voit une page 500 sans détail technique.
  Variable `LOG_DIR` pour changer de dossier. Ces journaux techniques sont distincts des journaux métier (RG12).
- **Incidents** (espace du super administrateur, menu « Incidents ») : toute erreur survenue pendant
  l'utilisation est capturée et regroupée par cause (`app/incidents.py`) :
  - exceptions non traitées (500) et toute écriture de niveau erreur dans le journal de l'application ;
  - réponses 400, 403, 405 et 413, ainsi que les 404 atteints depuis un lien de l'application (lien cassé) ;
  - erreurs JavaScript et promesses rejetées dans les navigateurs. Ce point d'entrée est ouvert aux
    visiteurs non connectés ; il est donc borné côté serveur, jamais dans la session, que le client peut rejouer :
    - 20 signalements par adresse IP et par 10 minutes ;
    - 300 occurrences en tout par 10 minutes ;
    - au-delà de 30 nouvelles erreurs par heure, les suivantes sont regroupées dans un incident unique,
      « Signalements en excès », qui n'alerte qu'une fois.

    Derrière un mandataire inverse, l'adresse du client doit être transmise à l'application (voir le
    déploiement), sinon tous les visiteurs partagent le même quota.

  Chaque occurrence reçoit une référence (`E-7F3K2Q`) affichée sur la page d'erreur : l'usager la cite,
  l'administrateur la retrouve par la recherche. Le super administrateur est notifié à la première occurrence
  d'une erreur et à sa réapparition après résolution. Il peut résoudre, ignorer, rouvrir et purger les
  incidents ; chaque action est inscrite dans son journal (RG12). Aucune chaîne de requête, aucun contenu de
  formulaire et aucun chemin réel n'est enregistré, seulement le modèle de route. En démonstration, le bouton
  « Provoquer une erreur d'essai » montre la chaîne complète.

## Sécurité et configuration

Mots de passe hachés (jamais stockés en clair), jeton CSRF sur tous les formulaires, cookies de session `HttpOnly`,
contrôle des rôles sur chaque route, fichiers déposés contrôlés (extension, signature, 5 Mo) et stockés sous un nom
aléatoire hors du dossier public, accès aux actes limité aux personnes concernées et aux agents (chaque
consultation ou téléchargement par un agent est journalisé : `ACTE_CONSULTE`, `ACTE_TELECHARGE`).

En-têtes de sécurité sur chaque réponse (`tests/test_securite.py`) :
- politique de sécurité du contenu :
  - toutes les ressources viennent de l'application, aucune ressource tierce n'est chargée ;
  - un script n'est exécuté que s'il provient de l'application ou porte le jeton à usage unique de la réponse, ce qui bloque un éventuel script injecté ;
  - aucun encadrement de la page par un autre site ;
- `X-Content-Type-Options: nosniff` et `X-Frame-Options: DENY` ;
- `Referrer-Policy: same-origin` : le jeton du lien de vérification d'un acte ne part jamais vers un autre site ;
- cookie de session `Secure` dès que `BASE_URL` commence par `https://`.

Codes de retour conformes au tableau 3.6 du cahier des charges (vérifiés par `tests/test_routes.py`) : connexion
refusée **401** ; dépôt d'un justificatif avec fichier non conforme **400**, sur le mariage d'un tiers **403** ;
traitement d'un justificatif sans la permission RG11 **403** ; création d'un agent **302** puis page des
identifiants affichée une seule fois (non mise en cache) ; un fichier qui dépasse la limite du serveur (6 Mo)
reçoit **413**.

Variables d'environnement : `SECRET_KEY` (obligatoire en production), `DEMO_MODE=0` (désactive les données et
l'encadré des comptes de démonstration), `HOST`, `PORT`, `BASE_URL` (adresse encodée dans le QR code des actes), `AGE_MAJORITE` (seuil de majorité en années, 18 par défaut : inscription, rattachement et fin de l'accès
parental ; une valeur non entière ou nulle est refusée au démarrage ; l'âge minimal du mariage reste fixé à 18 ans),
`SIGNATURE_CLE` (clé privée Ed25519
de signature des actes ; par défaut `instance/cle_signature.pem`, créée au premier lancement avec les droits
0600). **La clé privée ne doit jamais être versionnée** (`instance/` et `*.pem` sont ignorés par Git) ; la
perdre rend les signatures existantes invérifiables, il faut donc la sauvegarder.

## Choix de conception à valider avec l'équipe

- Le dépôt des justificatifs est fait **par le citoyen** et validé par un agent autorisé, conformément au rapport
  d'avancement V2 ; les maquettes Figma montraient aussi un enregistrement direct au guichet par l'agent.
- Le statut `RDV_PRIS` est affiché « Formalités à faire », comme dans les maquettes.
- Les deux futurs époux sont un homme et une femme (RG5 à RG7 raisonnent en époux / épouse).
- Le citoyen qui dépose une demande de mariage doit être **l'un des deux futurs époux** ; ce contrôle précède
  celui de la situation matrimoniale, qu'un tiers ne peut donc pas sonder. Les motifs de refus ne citent pas
  le numéro du mariage en cours.
- **Âge minimal** : 18 ans pour créer un compte et pour chacun des futurs époux à la date de célébration
  (à vérifier avec le Code civil camerounais). Un mariage n'est validé qu'à partir de sa date de célébration.
- **RG5** : un homme dont un mariage en cours relève de la **monogamie** ne peut contracter aucun nouveau
  mariage, même sous le régime de la polygamie, tant que ce mariage n'est pas dissous.
- **RG9** : un justificatif de décès validé dissout **tous** les mariages en cours du défunt (et pas seulement
  celui du déposant) ; les PDF archivés des actes concernés sont régénérés avec la mention marginale.
- La date du décès ou du jugement ne peut pas précéder la célébration du mariage.
- Le téléchargement d'un acte produit le PDF en mémoire à partir des données à jour : une consultation
  n'écrit rien sur le serveur.
- Les notifications (cloche des maquettes) ne figurent pas dans le diagramme de classes : elles ne sont pas implémentées.
- La base SQLite convient à la démonstration ; pour une mise en production, passer à PostgreSQL et à un serveur WSGI.
