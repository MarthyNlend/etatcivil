"""Génération des actes au format PDF (reportlab) : extrait d'acte d'une page A4."""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from flask import current_app
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from .icones import RAYON_TETE, TETE_1, TETE_2
from .models import ActeNaissance, EtatMariage
from .utils import date_fr, heure_fr

VIOLET = colors.HexColor("#4C2FC9")
VIOLET_CLAIR = colors.HexColor("#EEE9FF")
MENTHE = colors.HexColor("#5EE0A8")          # accent du symbole de marque
ENCRE = colors.HexColor("#14142B")
GRIS = colors.HexColor("#6B6B80")
FILET = colors.HexColor("#D9D5EE")
FOND_LABEL = colors.HexColor("#F4F3FA")

LARGEUR, HAUTEUR = A4
MARGE = 40
UTILE = LARGEUR - 2 * MARGE

ST_LABEL = ParagraphStyle("label", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=GRIS)
ST_VALEUR = ParagraphStyle("valeur", fontName="Helvetica-Bold", fontSize=10.5, leading=13, textColor=ENCRE)
ST_NOTE = ParagraphStyle("note", fontName="Helvetica", fontSize=9.5, leading=13, textColor=ENCRE)
ST_PIED = ParagraphStyle("pied", fontName="Helvetica", fontSize=7.5, leading=10, textColor=GRIS)


def _p(texte, style):
    return Paragraph(escape(str(texte)), style)


def chemin_verification(acte):
    """Chemin de la page publique de vérification : numéro, jeton aléatoire de l'acte et empreinte
    SHA-256 du document imprimé (RG15), qui permet de reconnaître un document altéré ou périmé."""
    chemin = f"/verification/{acte.numero_acte}/{acte.jeton_verification}"
    return f"{chemin}?e={acte.empreinte_sha256}" if acte.empreinte_sha256 else chemin


def url_verification(acte):
    base = current_app.config.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    return base + chemin_verification(acte)


# ----------------------------------------------------------------------------
# Éléments graphiques
# ----------------------------------------------------------------------------
def _filigrane(c):
    c.saveState()
    c.setFillColor(VIOLET)
    c.setFillAlpha(0.05)
    c.setFont("Helvetica-Bold", 62)
    c.translate(LARGEUR / 2, HAUTEUR / 2 - 20)
    c.rotate(38)
    c.drawCentredString(0, 0, "COPIE NUMÉRIQUE")
    c.restoreState()


def _symbole(c, cx, cy, taille):
    """Symbole de marque (app/icones.py), centré en (cx, cy) : deux bras en arc sur un cercle de rayon 34
    et deux têtes, sur une grille de 100. L'axe vertical du PDF est inversé par rapport au SVG."""
    k = taille / 100
    x0, y0 = cx - 50 * k, cy + 50 * k                      # coin haut gauche de la grille

    def point(x, y):
        return x0 + x * k, y0 - y * k
    c.saveState()
    c.setLineCap(1)
    c.setLineWidth(17 * k)
    gauche, bas = point(16, 84)
    droite, haut = point(84, 16)
    for couleur, debut, (tx, ty) in ((VIOLET, 210, TETE_1), (MENTHE, 30, TETE_2)):
        c.setStrokeColor(couleur)
        c.setFillColor(couleur)
        c.arc(gauche, bas, droite, haut, startAng=debut, extent=-165)
        c.circle(*point(tx, ty), RAYON_TETE * k, stroke=0, fill=1)
    c.restoreState()


def _entete(c, centre):
    haut = HAUTEUR - 36
    for x, lignes in ((MARGE + 95, ("RÉPUBLIQUE DU CAMEROUN", "Paix – Travail – Patrie")),
                      (LARGEUR - MARGE - 95, ("REPUBLIC OF CAMEROON", "Peace – Work – Fatherland"))):
        c.setFillColor(ENCRE)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(x, haut - 6, lignes[0])
        c.setFont("Helvetica-Oblique", 8)
        c.drawCentredString(x, haut - 18, lignes[1])
        c.setStrokeColor(VIOLET)
        c.setLineWidth(1)
        c.line(x - 14, haut - 25, x + 14, haut - 25)
    cx = LARGEUR / 2
    _symbole(c, cx, haut - 10, 34)
    c.setFillColor(ENCRE)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(cx, haut - 36, "état civil en ligne")
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 8)
    c.drawCentredString(cx, haut - 46, centre)


def _bandeau(c, y, titre, numero, annee):
    c.setFillColor(VIOLET)
    c.roundRect(MARGE, y - 52, UTILE, 52, 8, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(LARGEUR / 2, y - 24, titre)
    c.setFont("Helvetica", 9.5)
    c.drawCentredString(LARGEUR / 2, y - 41, f"N° {numero}   ·   Registre de l'année {annee}")
    return y - 52


def _titre_section(c, y, texte, x=MARGE, largeur=UTILE):
    c.setFillColor(VIOLET)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y - 9, texte.upper())
    c.setStrokeColor(VIOLET)
    c.setLineWidth(0.8)
    c.line(x, y - 14, x + largeur, y - 14)
    return y - 20


def _tableau(c, x, y, largeur, lignes, col_label=0.36):
    """Tableau « libellé / valeur » ; retourne l'ordonnée sous le tableau."""
    donnees = [[_p(libelle, ST_LABEL), _p(v if v not in (None, "") else "—", ST_VALEUR)] for libelle, v in lignes]
    t = Table(donnees, colWidths=[largeur * col_label, largeur * (1 - col_label)])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), FOND_LABEL),
        ("GRID", (0, 0), (-1, -1), 0.5, FILET),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    _, h = t.wrap(largeur, 0)
    t.drawOn(c, x, y - h)
    return y - h


def _deux_colonnes(c, y, titre_g, lignes_g, titre_d, lignes_d):
    gouttiere = 16
    largeur = (UTILE - gouttiere) / 2
    xg, xd = MARGE, MARGE + largeur + gouttiere
    yg = _titre_section(c, y, titre_g, xg, largeur)
    yd = _titre_section(c, y, titre_d, xd, largeur)
    bas_g = _tableau(c, xg, yg, largeur, lignes_g, 0.34)
    bas_d = _tableau(c, xd, yd, largeur, lignes_d, 0.34)
    return min(bas_g, bas_d)


def _personne_lignes(p):
    if p is None:
        return [("Identité", "Non déclarée")]
    return [("Nom", p.nom), ("Prénoms", p.prenoms), ("Né(e) le", date_fr(p.date_naissance)),
            ("À", p.lieu_naissance)]


def _mentions(c, y, mentions):
    y = _titre_section(c, y, "Mentions marginales")
    contenu = "<br/>".join(f"• {escape(m)}" for m in mentions) if mentions else "Aucune mention marginale."
    p = Paragraph(contenu, ST_NOTE)
    _, h = p.wrap(UTILE - 20, 0)
    c.setFillColor(VIOLET_CLAIR if mentions else FOND_LABEL)
    c.setStrokeColor(FILET)
    c.roundRect(MARGE, y - h - 14, UTILE, h + 14, 6, fill=1, stroke=1)
    p.drawOn(c, MARGE + 10, y - h - 7)
    return y - h - 14


def _signature_et_qr(c, y, acte, lieu, agent):
    y -= 26
    taille = 78
    widget = QrCodeWidget(url_verification(acte))
    x1, y1, x2, y2 = widget.getBounds()
    dessin = Drawing(taille, taille, transform=[taille / (x2 - x1), 0, 0, taille / (y2 - y1), 0, 0])
    dessin.add(widget)
    c.setStrokeColor(FILET)
    c.setFillColor(colors.white)
    c.roundRect(MARGE, y - taille - 12, taille + 12, taille + 12, 6, fill=1, stroke=1)
    renderPDF.draw(dessin, c, MARGE + 6, y - taille - 6)
    c.setFillColor(GRIS)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(MARGE + taille + 22, y - 12, "Vérifier l'authenticité")
    c.setFont("Helvetica", 7.5)
    c.drawString(MARGE + taille + 22, y - 24, "Scannez le code ou ouvrez :")
    c.setFont("Helvetica", 6.5)
    base = current_app.config.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    c.drawString(MARGE + taille + 22, y - 35, base)
    c.drawString(MARGE + taille + 22, y - 44, f"/verification/{acte.numero_acte}/")
    c.drawString(MARGE + taille + 22, y - 53, acte.jeton_verification)
    # RG14 : signature numérique, horodatage UTC et empreinte imprimés sous le QR code
    if acte.signature:
        c.setFont("Helvetica-Bold", 6.5)
        c.drawString(MARGE + taille + 22, y - 65,
                     f"Signé numériquement le {acte.date_signature:%d/%m/%Y à %H:%M:%S} UTC")
        c.setFont("Courier", 6)
        c.drawString(MARGE + taille + 22, y - 74, "SHA-256 " + acte.empreinte_sha256[:32])
        c.drawString(MARGE + taille + 22, y - 82, "        " + acte.empreinte_sha256[32:])
    else:
        c.setFont("Helvetica-Oblique", 6.5)
        c.drawString(MARGE + taille + 22, y - 65, "Acte non encore disponible : pas encore signé.")
    xd = LARGEUR - MARGE - 190
    c.setFillColor(ENCRE)
    c.setFont("Helvetica", 9.5)
    c.drawString(xd, y - 12, f"Fait à {lieu}, le {date_fr(acte.date_etablissement)}")
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(xd, y - 34, "L'Officier d'état civil")
    c.setStrokeColor(FILET)
    c.line(xd, y - 74, xd + 190, y - 74)
    c.setFont("Helvetica", 9)
    c.setFillColor(GRIS)
    c.drawString(xd, y - 86, agent or "Agent d'état civil")
    return y - taille - 12


def _pied(c):
    c.setStrokeColor(FILET)
    c.setLineWidth(0.6)
    c.line(MARGE, 62, LARGEUR - MARGE, 62)
    texte = (f"Document généré le {datetime.now():%d/%m/%Y à %H:%M} par l'application de gestion de l'état civil "
             "(projet académique ENSPD, groupe n°84 GIT/GLO 4). Aucun paiement n'est géré par l'application.")
    p = Paragraph(escape(texte), ST_PIED)
    _, h = p.wrap(UTILE - 60, 0)
    p.drawOn(c, MARGE, 54 - h + 6)
    c.setFont("Helvetica", 7.5)
    c.setFillColor(GRIS)
    c.drawRightString(LARGEUR - MARGE, 48, "Page 1/1")


# ----------------------------------------------------------------------------
# Génération
# ----------------------------------------------------------------------------
def generer_pdf_acte(acte):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"{acte.libelle_type} {acte.numero_acte}")
    c.setAuthor("Application de gestion de l'état civil")
    demande = acte.demande
    centre = demande.centre if demande is not None and demande.centre else "Centre d'état civil de Douala 1er"
    lieu = centre.replace("Centre d'état civil de ", "")
    agent = demande.agent.nom_complet if demande is not None and demande.agent else None
    annee = acte.numero_acte.split("-")[1] if acte.numero_acte.count("-") >= 2 else acte.date_etablissement.year

    _filigrane(c)
    _entete(c, centre)
    if isinstance(acte, ActeNaissance):
        y = _bandeau(c, HAUTEUR - 100, "EXTRAIT D'ACTE DE NAISSANCE", acte.numero_acte, annee) - 18
        e = acte.personne
        heure = f" à {heure_fr(demande.heure_naissance)}" if demande is not None and demande.heure_naissance else ""
        y = _titre_section(c, y, "L'enfant")
        y = _tableau(c, MARGE, y, UTILE, [
            ("Nom", e.nom), ("Prénoms", e.prenoms), ("Sexe", e.sexe.value),
            ("Né(e) le", f"{date_fr(e.date_naissance)}{heure}"), ("Lieu de naissance", e.lieu_naissance)]) - 16
        y = _deux_colonnes(c, y, "Le père", _personne_lignes(e.pere) if e.pere else [("Père", "Non déclaré")],
                           "La mère", _personne_lignes(e.mere)) - 16
        if demande is not None:
            y = _titre_section(c, y, "Déclaration")
            y = _tableau(c, MARGE, y, UTILE, [
                ("Déclarant", getattr(demande, "declarant_lien", None)),
                ("Centre d'état civil", centre), ("Référence de la demande", demande.reference)]) - 16
        mentions = ["Personne enregistrée comme décédée."] if e.est_decede else []
    else:
        m = acte.mariage
        y = _bandeau(c, HAUTEUR - 100, "EXTRAIT D'ACTE DE MARIAGE", acte.numero_acte, annee) - 18
        y = _deux_colonnes(c, y, "L'époux", _personne_lignes(m.epoux), "L'épouse", _personne_lignes(m.epouse)) - 16
        y = _titre_section(c, y, "Le mariage")
        lignes = [("Date de célébration", date_fr(m.date_celebration)), ("Régime matrimonial", m.regime.value),
                  ("État du mariage", m.etat.value)]
        if demande is not None and getattr(demande, "lieu_celebration", None):
            lignes.insert(1, ("Lieu de célébration", demande.lieu_celebration))
        y = _tableau(c, MARGE, y, UTILE, lignes) - 16
        mentions = []
        if m.etat != EtatMariage.EN_COURS and m.date_dissolution:
            mentions.append(f"{m.etat.value} le {date_fr(m.date_dissolution)}.")
    y = _mentions(c, y, mentions) - 6
    _signature_et_qr(c, y, acte, lieu, agent)
    _pied(c)
    c.showPage()
    c.save()
    return buf.getvalue()
