"""Données de démonstration (dates relatives à aujourd'hui, pour une démo toujours vivante).

Comptes : voir le README ou l'encadré « Comptes de démonstration » de la page de connexion.
"""
import os
import secrets
from datetime import date, datetime, time, timedelta
from io import BytesIO

from flask import current_app
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from .extensions import db
from .models import (Acte, ActeMariage, ActeNaissance, AgentEtatCivil, Citoyen, Creneau, Demande,
                     DemandeMariage, DemandeNaissance, EntreeJournalAdmin, EntreeJournalAgent,
                     EtatMariage, Justificatif, Mariage, Permission, Personne, RegimeMatrimonial,
                     RendezVous, Sexe, StatutDemande, StatutJustificatif, StatutRdv,
                     SuperAdministrateur, TypeJustificatif, Utilisateur,
                     PERMISSION_VALIDER_JUSTIFICATIF)
from .services import ecrire_pdf, ouvrir_creneaux
from .signature import signer_acte

MDP_CITOYEN = "Citoyen@2026"
MDP_AGENT = "Agent@2026"
MDP_ADMIN = "Admin@2026"
CENTRE = "Centre d'état civil de Douala 1er"
M, F = Sexe.MASCULIN, Sexe.FEMININ


def _jours(n):
    return datetime.now() - timedelta(days=n)


def _prochain_jour_ouvre(depuis):
    d = depuis
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _pdf_exemple(titre):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(60, 760, titre)
    c.setFont("Helvetica", 11)
    c.drawString(60, 735, "Document scanné d'exemple (données de démonstration).")
    c.showPage()
    c.save()
    nom = secrets.token_hex(16) + ".pdf"
    dossier = current_app.config["UPLOAD_DIR"]
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, nom), "wb") as f:
        f.write(buf.getvalue())
    return nom


def seed_si_vide():
    if Utilisateur.query.first() is None:
        seed()
        return True
    return False


def seed():
    today = date.today()

    # ---------------- permissions, super administrateur, agents ----------------
    permission = Permission(code=PERMISSION_VALIDER_JUSTIFICATIF,
                            libelle="Valider ou rejeter les justificatifs de décès et de divorce")
    db.session.add(permission)

    admin = SuperAdministrateur(login="ADM-0001", nom="ESSOMBA", prenoms="Paul")
    admin.definir_mot_de_passe(MDP_ADMIN)
    thomas = AgentEtatCivil(login="AGT-2041", matricule="MAT-DLA-0001", nom="EWANE", prenoms="Thomas")
    thomas.definir_mot_de_passe(MDP_AGENT)
    thomas.permissions = [permission]
    nadine = AgentEtatCivil(login="AGT-2057", matricule="MAT-DLA-0002", nom="FOUDA", prenoms="Nadine")
    nadine.definir_mot_de_passe(MDP_AGENT)
    db.session.add_all([admin, thomas, nadine])

    # ---------------- personnes ----------------
    def personne(nom, prenoms, sexe, naissance, lieu, cni=None, pere=None, mere=None, decede=False):
        p = Personne(nom=nom, prenoms=prenoms, sexe=sexe, date_naissance=naissance,
                     lieu_naissance=lieu, numero_cni=cni, pere=pere, mere=mere, est_decede=decede)
        db.session.add(p)
        return p

    def citoyen(login, p, tel, email):
        c = Citoyen(login=login, personne=p, telephone=tel, email=email)
        c.definir_mot_de_passe(MDP_CITOYEN)
        db.session.add(c)
        return c

    etienne = personne("NGO", "Étienne", M, date(1965, 1, 20), "Douala")
    adele = personne("BAYIHA", "Adèle", F, date(1970, 8, 3), "Bafoussam")
    marie = personne("NGO BAYIHA", "Marie Claire", F, date(1996, 3, 14), "Douala", "123456789", etienne, adele)
    samuel = personne("EKWALLA", "Samuel", M, date(1992, 5, 2), "Douala", "108112233")
    jean_pierre = personne("MBARGA", "Jean-Pierre", M, date(1988, 2, 8), "Yaoundé", "109876543")
    chantal = personne("EBAH", "Chantal", F, date(1990, 11, 25), "Kribi", "114477885")
    lea = personne("NGO BAYIHA", "Léa", F, date(2019, 6, 11), "Douala", pere=samuel, mere=marie)
    paul = personne("NGO BAYIHA", "Paul Étienne", M, today - timedelta(days=29), "Hôpital Laquintinie, Douala", mere=marie)
    ibrahim = personne("MOUSSA", "Ibrahim", M, date(1975, 4, 12), "Garoua", "100223344")
    aicha = personne("BELLO", "Aïcha", F, date(1980, 1, 9), "Garoua", "100555101")
    fatima = personne("HAMADOU", "Fatima", F, date(1984, 6, 30), "Maroua", "100555102")
    zeinab = personne("ABDOU", "Zeinab", F, date(1990, 9, 17), "Ngaoundéré", "100555103")
    kevin = personne("TCHOUNI", "Kevin", M, date(1994, 7, 21), "Douala", "111223344")
    rose = personne("ATANGANA", "Rose", F, date(1999, 12, 5), "Yaoundé", "111223355")
    herve = personne("NKOULOU", "Hervé", M, date(1991, 10, 10), "Edéa", "112334455")
    grace = personne("MVONDO", "Grâce", F, date(1995, 3, 28), "Douala", "112334466")
    joseph = personne("KAMGA", "Joseph", M, date(1985, 2, 14), "Bafang", "113445566")
    beatrice = personne("NJOYA", "Béatrice", F, date(1987, 9, 1), "Foumban", "113445577")
    pauline = personne("ESSOMBA", "Pauline", F, date(1993, 5, 19), "Douala", "114556677")

    helene = personne("NKOU", "Hélène", F, date(1970, 5, 17), "Douala")
    sandrine = personne("NKOU", "Sandrine", F, date(1998, 9, 9), "Douala", mere=helene)   # adulte sans compte ni CNI
    db.session.add(ActeNaissance(numero_acte="AN-1998-002871", date_etablissement=date(1998, 9, 15),
                                 personne=sandrine, disponible=True))

    c_marie = citoyen("CIT-48213", marie, "+237 6 77 12 34 56", "mc.ngobayiha@mail.cm")
    c_jp = citoyen("CIT-30571", jean_pierre, "+237 6 99 01 02 03", "jp.mbarga@mail.cm")
    c_chantal = citoyen("CIT-61004", chantal, "+237 6 55 44 33 22", "chantal.ebah@mail.cm")
    c_ibrahim = citoyen("CIT-82001", ibrahim, "+237 6 70 11 22 33", "ibrahim.moussa@mail.cm")
    c_kevin = citoyen("CIT-77001", kevin, "+237 6 71 22 33 44", "kevin.tchouni@mail.cm")
    c_rose = citoyen("CIT-40118", rose, "+237 6 72 33 44 55", "rose.atangana@mail.cm")
    c_herve = citoyen("CIT-60812", herve, "+237 6 73 44 55 66", "herve.nkoulou@mail.cm")
    c_joseph = citoyen("CIT-90331", joseph, "+237 6 74 55 66 77", "joseph.kamga@mail.cm")
    c_pauline = citoyen("CIT-70245", pauline, "+237 6 75 66 77 88", "pauline.essomba@mail.cm")
    db.session.flush()

    # ---------------- mariages historiques (jamais supprimés, RG8) ----------------
    def mariage(numero, epoux, epouse, celebration, regime, etat=EtatMariage.EN_COURS, dissolution=None):
        m = Mariage(numero=numero, epoux=epoux, epouse=epouse, date_celebration=celebration,
                    regime=regime, etat=etat, date_dissolution=dissolution)
        a = ActeMariage(numero_acte=numero, date_etablissement=celebration, mariage=m, disponible=True)
        db.session.add_all([m, a])
        return m

    m_marie = mariage("AM-2018-001207", samuel, marie, date(2018, 7, 14), RegimeMatrimonial.MONOGAMIE,
                      EtatMariage.DISSOUS_DIVORCE, date(2023, 9, 12))
    m_jp = mariage("AM-2015-000832", jean_pierre, chantal, date(2015, 4, 11), RegimeMatrimonial.MONOGAMIE)
    mariage("AM-2004-000311", ibrahim, aicha, date(2004, 2, 21), RegimeMatrimonial.POLYGAMIE)
    mariage("AM-2009-000677", ibrahim, fatima, date(2009, 8, 15), RegimeMatrimonial.POLYGAMIE)
    mariage("AM-2014-000451", ibrahim, zeinab, date(2014, 12, 6), RegimeMatrimonial.POLYGAMIE)
    m_joseph = mariage("AM-2012-000905", joseph, beatrice, date(2012, 5, 26), RegimeMatrimonial.MONOGAMIE)
    db.session.flush()

    # ---------------- acte de naissance de Marie Claire (sans demande : acte historique) ----------------
    db.session.add(ActeNaissance(numero_acte="AN-1996-004512", date_etablissement=date(1996, 3, 20),
                                 personne=marie, disponible=True))

    # ---------------- créneaux de rendez-vous ----------------
    debut = today - timedelta(days=7)
    fin = today + timedelta(days=60)
    ouvrir_creneaux(debut, fin, time(8, 30), time(11, 30), 30, 3)
    ouvrir_creneaux(debut, fin, time(14, 0), time(15, 0), 30, 3)
    db.session.flush()

    jour_rdv = _prochain_jour_ouvre(today if datetime.now().time() < time(8, 0) else today + timedelta(days=1))

    def creneau(jour, h, mn):
        return Creneau.query.filter_by(date=jour, heure_debut=time(h, mn)).first()

    # ---------------- demandes ----------------
    def naissance(ref, citoyen_, enfant, statut, depose_il_y_a, jour_heure=None, motif=None, observations=None):
        d = DemandeNaissance(
            reference=ref, citoyen=citoyen_, enfant=enfant, statut=statut,
            date_depot=_jours(depose_il_y_a), date_naissance_enfant=enfant.date_naissance,
            heure_naissance=time(6, 45), lieu_naissance_enfant=enfant.lieu_naissance,
            declarant_lien="Mère" if citoyen_.personne.sexe == F else "Père", centre=CENTRE,
            motif_rejet=motif, observations=observations)
        db.session.add(d)
        db.session.flush()
        if statut not in (StatutDemande.ENREGISTREE, StatutDemande.RDV_PRIS, StatutDemande.REJETEE):
            d.date_formalites = _jours(depose_il_y_a - 2)
            d.agent = thomas
        if statut in (StatutDemande.VALIDEE, StatutDemande.ACTE_DISPONIBLE):
            d.date_validation = _jours(max(depose_il_y_a - 4, 0))
            acte = ActeNaissance(numero_acte=f"AN-{today.year}-{ref[-6:]}", personne=enfant, demande=d,
                                 date_etablissement=d.date_validation.date(),
                                 disponible=statut == StatutDemande.ACTE_DISPONIBLE)
            db.session.add(acte)
            db.session.flush()
            if statut == StatutDemande.ACTE_DISPONIBLE:
                d.date_disponibilite = _jours(max(depose_il_y_a - 6, 0))
            ecrire_pdf(acte)
        if statut == StatutDemande.REJETEE:
            d.agent = thomas
        if jour_heure:
            c = creneau(*jour_heure)
            rdv = RendezVous(demande=d, creneau=c, statut=StatutRdv.CONFIRME,
                             date_creation=_jours(max(depose_il_y_a - 1, 0)))
            db.session.add(rdv)
        return d

    def mariage_demande(ref, citoyen_, epoux, epouse, regime, statut, depose_il_y_a, jour_heure=None):
        d = DemandeMariage(reference=ref, citoyen=citoyen_, epoux=epoux, epouse=epouse, regime=regime,
                           statut=statut, date_depot=_jours(depose_il_y_a),
                           date_celebration=today + timedelta(days=30), lieu_celebration=CENTRE, centre=CENTRE)
        db.session.add(d)
        db.session.flush()
        if statut == StatutDemande.EN_VERIFICATION:
            d.date_formalites = _jours(1)
            d.agent = thomas
        if jour_heure:
            c = creneau(*jour_heure)
            db.session.add(RendezVous(demande=d, creneau=c, statut=StatutRdv.CONFIRME,
                                      date_creation=_jours(max(depose_il_y_a - 1, 0))))
        return d

    naissance("NAI-2026-000184", c_marie, lea, StatutDemande.ACTE_DISPONIBLE, 20)
    naissance("NAI-2026-000201", c_marie, paul, StatutDemande.RDV_PRIS, 8,
              (jour_rdv, 9, 30))
    enfant_joseph = personne("KAMGA", "Ludovic", M, today - timedelta(days=40), "Douala", pere=joseph, mere=beatrice)
    enfant_pauline = personne("ESSOMBA", "Brice", M, today - timedelta(days=55), "Douala", mere=pauline)
    enfant_rose = personne("ATANGANA", "Amina", F, today - timedelta(days=12), "Yaoundé", mere=rose)
    naissance("NAI-2026-000197", c_joseph, enfant_joseph, StatutDemande.VALIDEE, 14)
    naissance("NAI-2026-000179", c_pauline, enfant_pauline, StatutDemande.REJETEE, 30,
              motif="Le certificat de naissance de l'hôpital n'a pas été présenté au guichet.")
    naissance("NAI-2026-000218", c_rose, enfant_rose, StatutDemande.ENREGISTREE, 2)
    mariage_demande("MAR-2026-000412", c_kevin, kevin, rose, RegimeMatrimonial.MONOGAMIE,
                    StatutDemande.EN_VERIFICATION, 9, (jour_rdv, 10, 0))
    mariage_demande("MAR-2026-000421", c_herve, herve, grace, RegimeMatrimonial.MONOGAMIE,
                    StatutDemande.RDV_PRIS, 5, (jour_rdv, 11, 0))
    c_plein = creneau(jour_rdv, 11, 0)
    c_plein.capacite = 1                                           # créneau complet (démonstration)

    # ---------------- justificatifs (BF8) ----------------
    j_valide = Justificatif(
        type=TypeJustificatif.DIVORCE, date_depot=datetime(2023, 9, 14, 10, 0), date_evenement=date(2023, 9, 12),
        reference_piece="TGI-DLA-2023-0971", nom_fichier=_pdf_exemple("Jugement de divorce (exemple)"),
        nom_original="jugement-divorce.pdf", statut=StatutJustificatif.VALIDE, deposant=c_marie,
        mariage=m_marie, agent=thomas, date_traitement=datetime(2023, 9, 20, 9, 30))
    j_attente = Justificatif(
        type=TypeJustificatif.DECES, date_depot=_jours(1), date_evenement=today - timedelta(days=20),
        reference_piece="CD-2026-5532", nom_fichier=_pdf_exemple("Certificat de décès (exemple)"),
        nom_original="certificat-deces.pdf", statut=StatutJustificatif.EN_ATTENTE, deposant=c_joseph,
        mariage=m_joseph, defunt=beatrice)
    db.session.add_all([j_valide, j_attente])

    # ---------------- journaux (RG12) ----------------
    db.session.add_all([
        EntreeJournalAdmin(auteur=admin, action="COMPTE_AGENT_CREE", details="AGT-2041 · Thomas EWANE",
                           horodatage=_jours(40)),
        EntreeJournalAdmin(auteur=admin, action="PERMISSIONS_MODIFIEES",
                           details="AGT-2041 : VALIDER_JUSTIFICATIF", horodatage=_jours(40)),
        EntreeJournalAdmin(auteur=admin, action="COMPTE_AGENT_CREE", details="AGT-2057 · Nadine FOUDA",
                           horodatage=_jours(39)),
        EntreeJournalAgent(auteur=thomas, action="FORMALITES_VERIFIEES", details="Demande NAI-2026-000184",
                           horodatage=_jours(18)),
        EntreeJournalAgent(auteur=thomas, action="DOSSIER_VALIDE",
                           details=f"Demande NAI-2026-000184 · acte AN-{today.year}-000184", horodatage=_jours(16)),
        EntreeJournalAgent(auteur=thomas, action="ACTE_DISPONIBLE", details="Demande NAI-2026-000184",
                           horodatage=_jours(14)),
        EntreeJournalAgent(auteur=thomas, action="DOSSIER_REJETE", details="Demande NAI-2026-000179",
                           horodatage=_jours(25)),
        EntreeJournalAgent(auteur=thomas, action="FORMALITES_VERIFIEES", details="Demande MAR-2026-000412",
                           horodatage=_jours(1)),
    ])
    # RG14 : les actes historiques de démonstration sont créés disponibles ; ils sont signés comme
    # tout acte rendu disponible, une fois toutes les données (mentions, décès) en place.
    db.session.flush()
    for acte in Acte.query.filter(Acte.disponible.is_(True), Acte.signature.is_(None)).all():
        signer_acte(acte)
    db.session.commit()
