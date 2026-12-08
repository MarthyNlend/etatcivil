"""En-têtes de sécurité HTTP et correctifs issus du rapport d'analyse statique (Herozion, 08/12/2026)."""
import re
import unittest
from pathlib import Path

from app.views import agent
from tests.outils import connecter, creer_app_test

RACINE = Path(__file__).resolve().parent.parent


class TestEntetesSecurite(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.client = self.app.test_client()

    def test_politique_de_contenu_sur_les_pages(self):
        r = self.client.get("/connexion")
        csp = r.headers["Content-Security-Policy"]
        for directive in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'",
                          "form-action 'self'", "base-uri 'self'"):
            self.assertIn(directive, csp)
        self.assertNotIn("'unsafe-inline'", csp.split("script-src", 1)[1].split(";", 1)[0])
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertEqual(r.headers["Referrer-Policy"], "same-origin")

    def test_le_script_en_ligne_porte_le_jeton_de_la_politique(self):
        nonces = set()
        for _ in range(2):
            r = self.client.get("/connexion")
            nonce = re.search(r"'nonce-([^']+)'", r.headers["Content-Security-Policy"]).group(1)
            self.assertIn(f'<script nonce="{nonce}">', r.get_data(as_text=True))
            nonces.add(nonce)
        self.assertEqual(len(nonces), 2)                       # un jeton par réponse

    def test_aucun_script_executable_sans_jeton(self):
        connecter(self.client, "CIT-48213", "Citoyen@2026")
        for url in ("/connexion", "/inscription", "/"):
            page = self.client.get(url, follow_redirects=True).get_data(as_text=True)
            for balise in re.findall(r"<script\b[^>]*>", page):
                self.assertTrue("nonce=" in balise or "src=" in balise or "application/json" in balise,
                                f"{url} : {balise}")
            self.assertIsNone(re.search(r"\son[a-z]+=\"", page), url)   # aucun gestionnaire d'événement en ligne

    def test_fichiers_statiques_sans_politique_mais_non_reinterpretables(self):
        r = self.client.get("/static/css/app.css")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Content-Security-Policy", r.headers)
        r.close()

    def test_cookie_securise_en_https(self):
        self.assertFalse(self.app.config["SESSION_COOKIE_SECURE"])
        from app import create_app
        app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "test",
                          "BASE_URL": "https://etatcivil.example", "LOG_DIR": self.app.config["LOG_DIR"],
                          "SIGNATURE_CLE": self.app.config["SIGNATURE_CLE"]})
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])


class TestCorrectifsRapport(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()

    def test_gitignore_exclut_les_secrets(self):
        motifs = (RACINE / ".gitignore").read_text().splitlines()
        for motif in (".env", ".env.*", "!.env.example", "*.pem", "instance/"):
            self.assertIn(motif, motifs)

    def test_motif_de_rejet_borne(self):
        with self.app.test_request_context(method="POST", data={"motif": "x" * 5000}):
            self.assertEqual(len(agent._motif()), agent.MOTIF_MAX)

    def test_retour_limite_a_l_espace_agent(self):
        for cible, attendu in (("/agent/demandes?page=2", "/agent/demandes?page=2"), ("//site.example/agent/", "/d"),
                               ("/agent/\\\\site.example", "/d"), ("https://site.example", "/d")):
            with self.app.test_request_context(method="POST", data={"retour": cible}):
                self.assertEqual(agent._retour("/d"), attendu, cible)

    def test_modale_sans_insertion_html_brute(self):
        js = (RACINE / "app/static/js/app.js").read_text()
        self.assertNotIn("${html}", js)


if __name__ == "__main__":
    unittest.main()
