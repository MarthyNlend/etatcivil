# Transposition de l'interface Django vers la version Flask

## Objet

Doter la version Flask des écrans de la version Django (design system « Clean Lavender »), conformes aux
maquettes Claude Design 01 à 20, et corriger son adaptation aux écrans. Le rendu reste côté serveur (Jinja) :
aucune API n'est introduite, toutes les pages fonctionnent sans JavaScript.

## Architecture

| Élément | Rôle |
|---|---|
| `templates/base.html` | document commun : lien d'évitement, planche d'icônes, zone des notifications flottantes, messages du serveur en JSON |
| `templates/app.html` | coquille des espaces connectés ; `bureau` (agent, administrateur) active le menu repliable |
| `templates/public.html`, `public/_cote.html` | pages publiques en deux volets (connexion, inscription, vérification) |
| `navigation.py` | processeur de contexte : liens selon le rôle, lien actif, nombre de notifications non lues |
| `partials/macros.html` | icône, badge `b-<CODE>`, champ avec erreur serveur, liste, refus, en-tête d'étapes, pagination, état vide |
| `static/css/app.css` | CSS Django, puis composants propres à Flask (feuille d'acte, calendrier, planning, interrupteurs…) |
| `static/js/app.js` | adaptation de `core.js` sans API : modale, confirmation, notifications flottantes, `Stepper` avec brouillon, validation à la sortie du champ |

## Messages du serveur

Les messages flash de succès et d'information deviennent des notifications flottantes ; les erreurs restent
affichées dans la page (lisibles sans script). Un refus métier (RG5 à RG7, justificatif) est rendu dans la page
et repris en modale par `app.js` à partir de la variable `modale_refus`.

## Centre de notifications

Modèle `Notification` (destinataire, titre, message, niveau, lien, lue, date) créé par `create_all`. Envois :
demande enregistrée, formalités vérifiées, dossier validé ou rejeté, acte disponible, rendez-vous confirmé ou
annulé, justificatif déposé (aux seuls agents titulaires de `VALIDER_JUSTIFICATIF`, RG11), validé ou rejeté,
mariage dissous, rattachement traité. Un utilisateur ne lit ni ne marque que ses propres notifications.

## Vérification

- `tests/test_interface.py` : chaque écran s'affiche pour son rôle, navigation par rôle, lien actif, envois de
  notifications, cloisonnement, absence de grille en ligne, points de rupture communs, aucune ressource externe.
- Contrôle visuel dans Chrome sans interface à 360, 768 et 1280 px.
