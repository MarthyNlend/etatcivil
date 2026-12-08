"""Fonctions utilitaires : conversions, validations de saisie, filtres d'affichage."""
import re
from datetime import date, datetime, time

JOURS = ["Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim."]
JOURS_LONGS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
        "Septembre", "Octobre", "Novembre", "Décembre"]

CENTRES = [
    "Centre d'état civil de Douala 1er",
    "Centre d'état civil de Douala 2e",
    "Centre d'état civil de Douala 3e",
    "Centre d'état civil de Douala 4e",
    "Centre d'état civil de Douala 5e",
    "Centre d'état civil de Yaoundé 1er",
    "Centre d'état civil de Yaoundé 2e",
]
CENTRE_PAR_DEFAUT = CENTRES[0]


class ErreurMetier(Exception):
    """Erreur de règle de gestion, affichable telle quelle à l'utilisateur."""
    code_http = 200          # formulaire réaffiché avec ses erreurs de saisie


class ErreurFichier(ErreurMetier):
    """Fichier déposé non conforme (absent, format, signature, taille) : 400 (cahier des charges, 3.6)."""
    code_http = 400


class ErreurAcces(ErreurMetier):
    """Objet inexistant ou appartenant à un tiers, présenté sans distinction (pas d'énumération) : 403."""
    code_http = 403


def parse_date(valeur):
    try:
        return datetime.strptime((valeur or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_heure(valeur):
    valeur = (valeur or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(valeur, fmt).time()
        except ValueError:
            pass
    return None


def nettoyer_cni(valeur):
    return re.sub(r"[\s.\-]", "", valeur or "")


def cni_valide(cni):
    return bool(re.fullmatch(r"\d{8,12}", cni or ""))


def formater_cni(cni):
    if not cni:
        return "—"
    return cni


def texte(valeur, maxi=120):
    return re.sub(r"\s+", " ", (valeur or "")).strip()[:maxi]


def meme_nom(a, b):
    norm = lambda s: re.sub(r"\s+", " ", (s or "")).strip().casefold()
    return norm(a) == norm(b)


# --- filtres Jinja ---------------------------------------------------------
def date_fr(d):
    return d.strftime("%d/%m/%Y") if d else "—"


def heure_fr(t):
    return t.strftime("%H:%M") if t else "—"


def datetime_fr(dt):
    return dt.strftime("%d/%m/%Y · %H:%M") if dt else "—"


def jour_court(d):
    return JOURS[d.weekday()] if d else ""


def jour_long(d):
    return JOURS_LONGS[d.weekday()] if d else ""


def mois_annee(d):
    return f"{MOIS[d.month - 1]} {d.year}"
