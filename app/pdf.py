"""Génération des actes au format PDF (reportlab)."""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from .models import ActeMariage, ActeNaissance, EtatMariage
from .utils import date_fr, heure_fr

VIOLET = colors.HexColor("#4C2FC9")
GRIS = colors.HexColor("#555555")


def _ligne(c, y, libelle, valeur, x=60):
    c.setFont("Helvetica", 10)
    c.setFillColor(GRIS)
    c.drawString(x, y, libelle)
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(colors.black)
    c.drawString(x + 170, y, str(valeur or "—"))
    return y - 22


def _titre_section(c, y, texte):
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(VIOLET)
    c.drawString(60, y, texte.upper())
    c.setStrokeColor(VIOLET)
    c.line(60, y - 4, 535, y - 4)
    return y - 26


def _personne(c, y, titre, p):
    y = _titre_section(c, y, titre)
    y = _ligne(c, y, "Nom", p.nom)
    y = _ligne(c, y, "Prénoms", p.prenoms)
    y = _ligne(c, y, "Né(e) le", f"{date_fr(p.date_naissance)} à {p.lieu_naissance}")
    return y - 6


def generer_pdf_acte(acte):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    largeur, hauteur = A4
    c.setTitle(f"{acte.libelle_type} {acte.numero_acte}")
    c.setStrokeColor(VIOLET)
    c.setLineWidth(1.5)
    c.rect(35, 35, largeur - 70, hauteur - 70)

    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(largeur / 2, hauteur - 70, "RÉPUBLIQUE DU CAMEROUN")
    c.setFont("Helvetica", 9)
    c.drawCentredString(largeur / 2, hauteur - 84, "Paix - Travail - Patrie")
    c.setFont("Helvetica-Bold", 17)
    c.setFillColor(VIOLET)
    titre = "EXTRAIT D'ACTE DE NAISSANCE" if isinstance(acte, ActeNaissance) else "EXTRAIT D'ACTE DE MARIAGE"
    c.drawCentredString(largeur / 2, hauteur - 125, titre)
    c.setFont("Helvetica", 10)
    c.setFillColor(GRIS)
    c.drawCentredString(largeur / 2, hauteur - 143, f"N° {acte.numero_acte} - établi le {date_fr(acte.date_etablissement)}")

    y = hauteur - 190
    if isinstance(acte, ActeNaissance):
        enfant = acte.personne
        demande = acte.demande
        y = _titre_section(c, y, "L'enfant")
        y = _ligne(c, y, "Nom", enfant.nom)
        y = _ligne(c, y, "Prénoms", enfant.prenoms)
        y = _ligne(c, y, "Sexe", enfant.sexe.value)
        y = _ligne(c, y, "Date de naissance", date_fr(enfant.date_naissance))
        if demande is not None and demande.heure_naissance:
            y = _ligne(c, y, "Heure de naissance", heure_fr(demande.heure_naissance))
        y = _ligne(c, y, "Lieu de naissance", enfant.lieu_naissance)
        y -= 6
        if enfant.pere:
            y = _personne(c, y, "Le père", enfant.pere)
        if enfant.mere:
            y = _personne(c, y, "La mère", enfant.mere)
        if enfant.est_decede:
            y = _ligne(c, y, "Mention marginale", "Décédé(e)")
    else:
        m = acte.mariage
        y = _personne(c, y, "L'époux", m.epoux)
        y = _personne(c, y, "L'épouse", m.epouse)
        y = _titre_section(c, y, "Le mariage")
        y = _ligne(c, y, "Date de célébration", date_fr(m.date_celebration))
        y = _ligne(c, y, "Régime matrimonial", m.regime.value)
        y = _ligne(c, y, "État du mariage", m.etat.value)
        if m.etat != EtatMariage.EN_COURS and m.date_dissolution:
            y = _ligne(c, y, "Mention marginale", f"{m.etat.value} le {date_fr(m.date_dissolution)}")

    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(GRIS)
    c.drawCentredString(largeur / 2, 60, "Copie générée par l'application de gestion de l'état civil - "
                        "projet académique ENSPD, groupe n°84 GIT/GLO 4.")
    c.drawCentredString(largeur / 2, 49, "Aucun paiement n'est géré par l'application.")
    c.showPage()
    c.save()
    return buf.getvalue()
