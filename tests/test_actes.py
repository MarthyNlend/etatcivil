"""Tests du format des actes (PDF, aperçu HTML) et de la vérification d'authenticité."""
import html as htmllib
import shutil
import subprocess
import tempfile
import unittest

from app.extensions import db
from app.models import Acte
from app.pdf import generer_pdf_acte
from tests.outils import connecter, creer_app_test


def texte_pdf(contenu):
    if not shutil.which("pdftotext"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(contenu)
        f.flush()
        return subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, text=True).stdout


class TestActes(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def acte(self, numero):
        return Acte.query.filter_by(numero_acte=numero).one()

    def test_pdf_naissance(self):
        contenu = generer_pdf_acte(self.acte("AN-2026-000184"))
        self.assertTrue(contenu.startswith(b"%PDF"))
        texte = texte_pdf(contenu)
        if texte:
            for attendu in ("EXTRAIT D'ACTE DE NAISSANCE", "AN-2026-000184", "REPUBLIC OF CAMEROON",
                            "EKWALLA", "Marie Claire", "Aucune mention marginale", "Vérifier l'authenticité"):
                self.assertIn(attendu, texte)

    def test_pdf_mariage_dissous_porte_la_mention_marginale(self):
        texte = texte_pdf(generer_pdf_acte(self.acte("AM-2018-001207")))
        if texte:
            self.assertIn("EXTRAIT D'ACTE DE MARIAGE", texte)
            self.assertIn("Dissous par divorce le 12/09/2023", texte)

    def test_pdf_mariage_en_cours_sans_mention(self):
        texte = texte_pdf(generer_pdf_acte(self.acte("AM-2015-000832")))
        if texte:
            self.assertIn("Aucune mention marginale", texte)

    def test_apercu_html_de_l_acte(self):
        c = self.app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        html = htmllib.unescape(c.get(f"/actes/{self.acte('AM-2018-001207').id}").get_data(as_text=True))
        for attendu in ("EXTRAIT D'ACTE DE MARIAGE", "Mentions marginales", "Dissous par divorce",
                        "Télécharger le PDF", "L'Officier d'état civil"):
            self.assertIn(attendu, html)

    def test_liste_des_actes_avec_pastilles(self):
        c = self.app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        html = c.get("/actes").get_data(as_text=True)
        self.assertIn("Disponible", html)
        self.assertIn("Dissous par divorce", html)
        self.assertIn("Mes enfants (1)", html)

    def test_interface_citoyen_ordinateur(self):
        c = self.app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        html = c.get("/accueil").get_data(as_text=True)
        self.assertIn("nav-laterale", html)             # barre latérale (affichée à partir de 840 px)
        self.assertIn("nav-bas", html)                  # barre du bas (affichée sur mobile)
        self.assertIn('name="viewport"', html)

    def test_verification_publique(self):
        c = self.app.test_client()
        acte = self.acte("AN-2026-000184")
        r = c.get(f"/verification/{acte.numero_acte}/{acte.jeton_verification}")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Acte authentique", html)
        self.assertNotIn("EKWALLA", html)               # aucune donnée personnelle
        self.assertNotIn("Léa", html)
        self.assertEqual(c.get(f"/verification/AN-9999-000000/{acte.jeton_verification}").status_code, 404)

    def test_acte_non_disponible_non_verifiable(self):
        acte = Acte.query.filter_by(disponible=False).first()
        if acte is None:  # le jeu de données n'a que des actes disponibles ou validés
            from app.models import StatutDemande
            from app.models import Demande
            d = Demande.query.filter_by(statut=StatutDemande.VALIDEE).one()
            acte = d.acte
        self.assertFalse(acte.disponible)
        self.assertEqual(self.app.test_client().get(
            f"/verification/{acte.numero_acte}/{acte.jeton_verification}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
