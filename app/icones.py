"""Système d'icônes et symbole de marque (maquettes « Icônes et animation » et « Système de logo »).

Grammaire commune : grille de 24 px, trait de 2 px aux bouts arrondis, têtes rondes. La forme principale
suit la couleur du texte (currentColor) et porte seule le sens ; la menthe n'est qu'un accent :
- classe « m » : trait d'accent ; « mf » : pastille pleine d'accent ;
- classes « x-… » : micro-animation jouée au survol ou au focus de l'élément interactif qui contient
  l'icône (app.css), coupée si la personne a demandé de réduire les animations.

Les icônes sont rendues en SVG en ligne, et non par <use>, pour que l'animation au survol du lien ou du
bouton parent puisse les atteindre. La planche partials/icones.html, générée depuis ce même dictionnaire,
sert de source au script (fonction icone() de app.js).
"""
from markupsafe import Markup, escape

_DOC = '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>'

ICONES = {
    # --- Dessins de la maquette (18 icônes animées) --------------------------------------------------
    "accueil": '<path d="M4 10.5 12 4l8 6.5V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z"/><path class="m x-pop" d="M10 20v-5h4v5"/>',
    "nouvelle-demande": _DOC + '<path class="m x-spin" d="M12 11v6M9 14h6"/>',
    "bebe": '<path d="M4 13h16"/><path d="M4 13a8 8 0 0 0 16 0"/><circle class="m x-bounce" cx="12" cy="8.5" r="2.8"/>',
    "anneaux": '<circle class="x-jl" cx="9" cy="12" r="5.2"/><circle class="m x-jr" cx="15" cy="12" r="5.2"/>',
    "rdv": '<rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M3 10h18M8 3v4M16 3v4"/>'
           '<circle class="mf x-pop" cx="15.5" cy="15.5" r="2"/>',
    "actes": '<path d="M14 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9l4 4v3"/><path d="M8 8h6M8 12h4"/>'
             '<g class="x-stamp"><circle class="m" cx="17" cy="16" r="3.4"/>'
             '<path class="m" d="m15.6 19.2-.7 2.8 2.1-1 2.1 1-.7-2.8"/></g>',
    # Écart assumé : la maquette pose une pastille menthe permanente sur la cloche ; elle se lirait comme
    # « notification non lue ». L'accent passe sur le battant, la pastille reste réservée aux non-lues.
    "cloche": '<g class="x-swing"><path d="M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z"/>'
              '<path class="m" d="M10 20.5a2 2 0 0 0 4 0"/></g>',
    "profil": '<path d="M5 20a7 7 0 0 1 14 0"/><circle class="m x-bounce" cx="12" cy="8.5" r="3.6"/>',
    "recherche": '<g class="x-wig"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>'
                 '<path class="m" d="M8.2 9.4a3.2 3.2 0 0 1 2.8-1.7"/></g>',
    "ok": '<circle cx="12" cy="12" r="9"/><path class="m x-draw" d="m8 12.3 2.7 2.7L16 9.5"/>',
    "alerte": '<g class="x-shake"><path d="M10.3 4.3 2.8 17.5a2 2 0 0 0 1.7 3h15a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/>'
              '<path d="M12 9.5v4"/></g><circle class="mf" cx="12" cy="17" r="1.3"/>',
    "telecharger": '<path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/><path class="m x-drop" d="M12 4v10m-4-4 4 4 4-4"/>',
    "journal": '<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path class="m x-fade" d="M9 9h6"/>'
               '<path class="m x-fade2" d="M9 13h6"/>',
    "bouclier": '<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/><path class="m x-draw" d="m9 12 2 2 4-4"/>',
    "agents": '<circle cx="9" cy="8" r="3"/><path d="M3 19a6 6 0 0 1 12 0"/><g class="x-in">'
              '<circle class="m" cx="16.8" cy="9.5" r="2.5"/><path class="m" d="M15.2 14.4a5 5 0 0 1 6.3 4.6"/></g>',
    "dissolution": '<circle class="x-al" cx="8.5" cy="12" r="5"/><circle class="m x-ar" cx="15.5" cy="12" r="5"/>',
    "attente": '<circle cx="12" cy="12" r="9"/><path class="m x-turn" d="M12 7v5l3 2"/>',
    "sortie": '<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4"/><path class="m x-out" d="m14 8 4 4-4 4m4-4H9"/>',
    # --- Icônes d'interface absentes de la maquette, redessinées dans la même grammaire ---------------
    "demandes": _DOC + '<path class="m x-fade" d="M9 13h6"/><path class="m x-fade2" d="M9 17h4"/>',
    "grille": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect class="m x-pop" x="13.5" y="3.5" width="7" '
              'height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/>'
              '<rect x="13.5" y="13.5" width="7" height="7" rx="1.8"/>',
    "lien": '<path class="x-jl" d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/>'
            '<path class="m x-jr" d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path class="m" d="M12 16.5v-5"/><circle class="mf" cx="12" cy="8" r="1.3"/>',
    "cadenas": '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path class="m" d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "cle": '<circle cx="7.5" cy="15.5" r="4.5"/><path class="m" d="m11 12 9-9m-4 4 3 3m-5-1 2 2"/>',
    "oeil": '<path d="M2.5 12S6 5 12 5s9.5 7 9.5 7-3.5 7-9.5 7-9.5-7-9.5-7z"/><circle class="m x-pop" cx="12" cy="12" r="3"/>',
    "oeil-barre": '<path d="M9.9 4.2A10 10 0 0 1 12 4c6.5 0 10 8 10 8a17 17 0 0 1-2.2 3.2M6.6 6.6A17 17 0 0 0 2 12s3.5 8 '
                  '10 8a9.7 9.7 0 0 0 5.4-1.6"/><path d="M14.1 14.1a3 3 0 1 1-4.2-4.2"/><path class="m" d="M3 3l18 18"/>',
    "copier": '<rect x="9" y="9" width="12" height="12" rx="2.5"/><path class="m" d="M5 15H4.5A1.5 1.5 0 0 1 3 13.5v-9'
              'A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V5"/>',
    "imprimer": '<path d="M7 9V4h10v5"/><rect x="3.5" y="9" width="17" height="8" rx="2.5"/>'
                '<path class="m x-drop" d="M7.5 14h9v6.5h-9z"/>',
    "coeur": '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 '
             '2 8.5c0 2.3 1.5 4 3 5.5l7 7Z"/>',
    "plus": '<path class="x-spin" d="M12 5v14M5 12h14"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "fleche": '<path class="x-out" d="m9 18 6-6-6-6"/>',
    "retour": '<path d="m15 18-6-6 6-6"/>',
}

# Symbole de marque : deux personnes (bras en arc, tête ronde) qui se répondent, sur une grille de 100.
BRAS_1 = "M20.56 67A34 34 0 0 1 74.04 25.96"
BRAS_2 = "M79.44 33A34 34 0 0 1 25.96 74.04"
TETE_1 = (40.04, 41.64)
TETE_2 = (59.96, 58.36)
RAYON_TETE = 10.5
VARIANTES_MARQUE = ("couleur", "blanc", "noir", "pale")


def trace_icone(nom):
    """Contenu SVG d'une icône ; une icône inconnue est une erreur de gabarit, signalée au plus tôt."""
    if nom not in ICONES:
        raise KeyError(f"Icône inconnue : {nom}")
    return Markup(ICONES[nom])


def symbole(variante="couleur", taille=36, classe="", anime=False):
    """Symbole de marque en SVG. « anime » : tracé des bras, apparition des têtes puis demi-tours (logo
    animé de chargement) ; « couleur » sur fond clair, « blanc » sur fond lavande."""
    if variante not in VARIANTES_MARQUE:
        raise ValueError(f"Variante de symbole inconnue : {variante}")
    classes = " ".join(c for c in ("symbole", f"symbole-{variante}", "symbole-anime" if anime else "", classe) if c)
    corps = (f'<path class="bras s1" d="{BRAS_1}"/><circle class="tete s1" cx="{TETE_1[0]}" cy="{TETE_1[1]}" '
             f'r="{RAYON_TETE}"/><path class="bras s2" d="{BRAS_2}"/><circle class="tete s2" cx="{TETE_2[0]}" '
             f'cy="{TETE_2[1]}" r="{RAYON_TETE}"/>')
    if anime:
        corps = f'<g class="rotation-symbole">{corps}</g>'
    return Markup(f'<svg class="{escape(classes)}" width="{int(taille)}" height="{int(taille)}" viewBox="0 0 100 100" '
                  f'aria-hidden="true" focusable="false">{corps}</svg>')
