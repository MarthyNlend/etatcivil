"""RG14 (signature numérique et horodatage des actes) et RG15 (QR code et vérification publique)."""
import io
import os
import re
import stat
import unittest
from datetime import date
from html import unescape
from urllib.parse import urlparse

from sqlalchemy import text

from app.extensions import db
from app.models import (Acte, ActeMariage, ActeNaissance, AgentEtatCivil, Demande, Justificatif, Mariage,
                        StatutJustificatif)
from app.pdf import generer_pdf_acte, url_verification
from app.services import rendre_disponible, valider_dossier, verifier_formalites
from app.signature import empreinte_du_contenu, verifier_acte
from tests.outils import connecter, creer_app_test
from tests.test_actes import texte_pdf


class BaseSignature(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def acte(self, numero):
        return Acte.query.filter_by(numero_acte=numero).one()

    def agent(self, login="AGT-2041"):
        return AgentEtatCivil.query.filter_by(login=login).one()

    def verifier_url(self, acte, empreinte=None):
        """Chemin publié dans le QR code (avec l'empreinte), ou variante avec une autre empreinte."""
        url = urlparse(url_verification(acte))
        chemin = url.path + ("?" + url.query if url.query else "")
        if empreinte is not None:
            chemin = re.sub(r"e=[0-9a-f]+", f"e={empreinte}", chemin)
        r = self.app.test_client().get(chemin)
        return r.status_code, unescape(r.get_data(as_text=True))

    def falsifier(self, sql, **params):
        """Modification directe de la base, hors application : ce que la signature doit révéler."""
        db.session.execute(text(sql), params)
        db.session.commit()
        db.session.expire_all()


class TestSignatureRG14(BaseSignature):
    def test_un_acte_rendu_disponible_est_signe_et_horodate(self):
        d = Demande.query.filter_by(reference="NAI-2026-000197").one()          # dossier validé
        self.assertIsNone(d.acte.signature)                                     # pas encore disponible
        rendre_disponible(d, self.agent())
        db.session.commit()
        a = d.acte
        self.assertRegex(a.empreinte_sha256, r"^[0-9a-f]{64}$")
        self.assertTrue(a.signature)
        self.assertIsNotNone(a.date_signature)
        self.assertTrue(a.cle_signature)
        self.assertEqual(verifier_acte(a)[0], "AUTHENTIQUE")

    def test_un_acte_valide_mais_pas_encore_disponible_n_est_pas_signe(self):
        d = Demande.query.filter_by(reference="NAI-2026-000201").one()
        verifier_formalites(d, self.agent())
        valider_dossier(d, self.agent())
        db.session.commit()
        self.assertIsNone(d.acte.signature)
        self.assertIsNone(d.acte.empreinte_sha256)

    def test_les_actes_de_demonstration_disponibles_sont_signes(self):
        for a in Acte.query.filter_by(disponible=True):
            self.assertEqual(verifier_acte(a)[0], "AUTHENTIQUE", a.numero_acte)

    def test_l_empreinte_est_le_sha256_du_contenu_imprime(self):
        a = self.acte("AN-2026-000184")
        self.assertEqual(a.empreinte_sha256, empreinte_du_contenu(a))
        prenoms_avant = a.personne.prenoms
        a.personne.prenoms = "Autre"
        self.assertNotEqual(a.empreinte_sha256, empreinte_du_contenu(a))
        a.personne.prenoms = prenoms_avant

    def test_la_cle_privee_est_hors_du_depot_et_protegee(self):
        chemin = self.app.config["SIGNATURE_CLE"]
        self.assertTrue(os.path.isfile(chemin))
        self.assertEqual(stat.S_IMODE(os.stat(chemin).st_mode), 0o600)
        racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        gitignore = open(os.path.join(racine, ".gitignore"), encoding="utf-8").read()
        self.assertIn("instance/", gitignore)                                   # clé par défaut : instance/
        self.assertIn("*.pem", gitignore)

    def test_la_cle_publique_est_publiee_jamais_la_cle_privee(self):
        r = self.app.test_client().get("/verification/cle-publique.pem")
        self.assertEqual(r.status_code, 200)
        contenu = r.get_data(as_text=True)
        self.assertIn("BEGIN PUBLIC KEY", contenu)
        self.assertNotIn("PRIVATE", contenu)


class TestVerificationRG15(BaseSignature):
    def test_le_qr_code_porte_l_empreinte(self):
        a = self.acte("AN-2026-000184")
        self.assertIn(f"e={a.empreinte_sha256}", url_verification(a))

    def test_acte_authentique(self):
        code, html = self.verifier_url(self.acte("AN-2026-000184"))
        self.assertEqual(code, 200)
        self.assertIn("Acte authentique", html)

    def test_donnees_modifiees_apres_signature(self):
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE personne SET prenoms = 'Lucie' WHERE id = :id", id=a.personne_id)
        code, html = self.verifier_url(self.acte("AN-2026-000184"))
        self.assertEqual(code, 200)
        self.assertIn("Acte altéré", html)

    def test_signature_falsifiee(self):
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE acte SET signature = :s WHERE id = :id", s="A" * len(a.signature), id=a.id)
        code, html = self.verifier_url(self.acte("AN-2026-000184"))
        self.assertEqual(code, 200)
        self.assertIn("Acte altéré", html)

    def test_horodatage_couvert_par_la_signature(self):
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE acte SET date_signature = '2020-01-01 00:00:00.000000' WHERE id = :id", id=a.id)
        code, html = self.verifier_url(self.acte("AN-2026-000184"))
        self.assertIn("Acte altéré", html)

    def test_empreinte_et_signature_recalculees_par_un_tiers_sans_la_cle(self):
        """Recalculer l'empreinte sans la clé privée ne suffit pas : la signature ne correspond plus."""
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE personne SET prenoms = 'Lucie' WHERE id = :id", id=a.personne_id)
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE acte SET empreinte_sha256 = :e WHERE id = :id", e=empreinte_du_contenu(a), id=a.id)
        self.assertEqual(verifier_acte(self.acte("AN-2026-000184"))[0], "ALTERE")

    def test_acte_disponible_jamais_signe(self):
        a = self.acte("AN-2026-000184")
        self.falsifier("UPDATE acte SET signature = NULL WHERE id = :id", id=a.id)
        code, html = self.verifier_url(self.acte("AN-2026-000184"))
        self.assertEqual(code, 200)
        self.assertIn("Acte altéré", html)
        self.assertIn("ne porte pas de signature valide", html)

    def test_acte_signe_par_une_autre_cle(self):
        """Signature valide mais produite par une clé qui n'est pas celle de l'autorité."""
        from app import signature
        a = self.acte("AN-2026-000184")
        self.app.config["SIGNATURE_CLE"] = self.app.config["SIGNATURE_CLE"] + ".autre"
        signature.signer_acte(a)                        # clé pirate créée et utilisée
        db.session.commit()
        self.app.config["SIGNATURE_CLE"] = self.app.config["SIGNATURE_CLE"][:-len(".autre")]
        resultat, explication = verifier_acte(self.acte("AN-2026-000184"))
        self.assertEqual(resultat, "ALTERE")
        self.assertIn("clé de l'autorité", explication)

    def test_document_presente_different_de_l_acte_enregistre(self):
        code, html = self.verifier_url(self.acte("AN-2026-000184"), empreinte="0" * 64)
        self.assertEqual(code, 200)
        self.assertIn("Acte altéré", html)

    def test_acte_inconnu(self):
        a = self.acte("AN-2026-000184")
        r = self.app.test_client().get(f"/verification/AN-9999-000000/{a.jeton_verification}?e={a.empreinte_sha256}")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Acte inconnu", unescape(r.get_data(as_text=True)))

    def test_aucune_donnee_personnelle_quel_que_soit_le_resultat(self):
        a = self.acte("AN-2026-000184")
        for empreinte in (None, "0" * 64):
            _, html = self.verifier_url(a, empreinte)
            for donnee in ("NGO BAYIHA", "Léa", "EKWALLA", "Douala", "06:45"):
                self.assertNotIn(donnee, html)

    def test_le_pdf_imprime_l_empreinte_et_la_date_de_signature(self):
        a = self.acte("AN-2026-000184")
        texte = texte_pdf(generer_pdf_acte(a))
        if texte is None:
            self.skipTest("pdftotext absent")
        self.assertIn(a.empreinte_sha256[:32], re.sub(r"\s", "", texte))
        self.assertIn("Signé numériquement", texte)


class TestNouvelleSignatureApresMention(BaseSignature):
    def valider_justificatif(self, numero_mariage):
        j = (Justificatif.query.join(Mariage).filter(Mariage.numero == numero_mariage,
                                                     Justificatif.statut == StatutJustificatif.EN_ATTENTE).one())
        c = self.app.test_client()
        connecter(c, "AGT-2041", "Agent@2026")
        r = c.post(f"/agent/justificatifs/{j.id}/traiter", data={"decision": "valider", "original_verifie": "1"})
        self.assertEqual(r.status_code, 302)
        db.session.expire_all()

    def test_divorce_l_acte_de_mariage_est_signe_de_nouveau(self):
        a = ActeMariage.query.join(Mariage).filter(Mariage.numero == "AM-2015-000832").one()
        ancienne = a.empreinte_sha256
        c = self.app.test_client()
        connecter(c, "CIT-30571", "Citoyen@2026")
        c.post("/justificatifs", content_type="multipart/form-data", data={
            "mariage_id": str(a.mariage_id), "type": "DIVORCE", "date_evenement": date.today().isoformat(),
            "reference_piece": "TGI-1", "fichier": (io.BytesIO(b"%PDF-1.4 test"), "jugement.pdf")})
        self.valider_justificatif("AM-2015-000832")
        a = db.session.get(ActeMariage, a.id)
        self.assertNotEqual(a.empreinte_sha256, ancienne)                       # mention marginale ajoutée
        self.assertEqual(verifier_acte(a)[0], "AUTHENTIQUE")
        self.assertEqual(verifier_acte(a, empreinte_presentee=ancienne)[0], "ALTERE")   # ancien PDF périmé

    def test_deces_l_acte_de_naissance_du_defunt_est_signe_de_nouveau(self):
        j = Justificatif.query.join(Mariage).filter(Mariage.numero == "AM-2012-000905").one()
        defunt = j.defunt
        from app.services import ecrire_pdf
        a = ActeNaissance(numero_acte="AN-1990-000777", personne=defunt, date_etablissement=date(1990, 1, 5),
                          disponible=True)
        db.session.add(a)
        db.session.flush()
        ecrire_pdf(a)
        db.session.commit()
        ancienne = a.empreinte_sha256
        self.valider_justificatif("AM-2012-000905")
        a = db.session.get(ActeNaissance, a.id)
        self.assertNotEqual(a.empreinte_sha256, ancienne)                       # mention « décédée »
        self.assertEqual(verifier_acte(a)[0], "AUTHENTIQUE")


if __name__ == "__main__":
    unittest.main()
