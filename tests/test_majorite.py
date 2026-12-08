"""RG3 (accès d'un parent aux actes de son enfant tant qu'il est mineur) et RG13 (autonomie du citoyen à la
majorité : passage de l'accès PARENT à l'accès TITULAIRE, seuil de majorité paramétrable)."""
import re
import unittest
from datetime import date
from html import unescape

from app.extensions import db
from app.models import (ACCES_PARENT, ACCES_TITULAIRE, Acte, Citoyen, Personne, Rattachement,
                        StatutRattachement, date_majorite)
from tests.outils import connecter, creer_app_test

SANDRINE = {"nom": "NKOU", "prenoms": "Sandrine", "sexe": "F", "date_naissance": "1998-09-09",
            "lieu_naissance": "Douala", "cni": "120000111", "email": "sandrine@mail.cm", "nom_mere": "NKOU"}


def il_y_a(annees, jours=0):
    """Date de naissance d'une personne qui a exactement `annees` ans aujourd'hui, décalée de `jours`."""
    t = date.today()
    try:
        d = t.replace(year=t.year - annees)
    except ValueError:                    # 29 février
        d = date(t.year - annees, 3, 1)
    return date.fromordinal(d.toordinal() + jours)


class BaseMajorite(unittest.TestCase):
    def setUp(self):
        self.app = creer_app_test()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def marie(self):
        """CIT-48213, mère de Léa (née le 11/06/2019)."""
        c = self.app.test_client()
        connecter(c, "CIT-48213", "Citoyen@2026")
        return c

    def lea(self):
        return Personne.query.filter_by(prenoms="Léa").one()

    def acte_lea(self):
        return Acte.query.filter_by(numero_acte="AN-2026-000184").one()

    def naissance_de_lea(self, jour):
        self.lea().date_naissance = jour
        db.session.commit()

    def acces(self, client, acte):
        return (client.get(f"/actes/{acte.id}").status_code, client.get(f"/actes/{acte.id}/pdf").status_code)


class TestAccesParentalRG3(BaseMajorite):
    def test_le_parent_voit_l_acte_de_son_enfant_mineur(self):
        c = self.marie()
        html = c.get("/actes?onglet=enfants").get_data(as_text=True)
        self.assertIn("Mes enfants (1)", html)
        self.assertIn("AN-2026-000184", html)
        self.assertEqual(self.acces(c, self.acte_lea()), (200, 200))
        marie = Citoyen.query.filter_by(login="CIT-48213").one()
        self.assertEqual(self.acte_lea().acces(marie), ACCES_PARENT)

    def test_la_veille_de_la_majorite_l_acces_parental_demeure(self):
        self.naissance_de_lea(il_y_a(18, jours=1))           # 18 ans demain
        self.assertEqual(self.acces(self.marie(), self.acte_lea()), (200, 200))

    def test_le_jour_de_la_majorite_l_acces_parental_cesse(self):
        self.naissance_de_lea(il_y_a(18))                    # 18 ans aujourd'hui
        c = self.marie()
        self.assertEqual(self.acces(c, self.acte_lea()), (403, 403))
        html = unescape(c.get("/actes?onglet=enfants").get_data(as_text=True))
        self.assertIn("Mes enfants (0)", html)
        self.assertNotIn("AN-2026-000184", html)
        self.assertIn("Léa NGO BAYIHA est majeure", html)    # explication, sans lien vers l'acte
        marie = Citoyen.query.filter_by(login="CIT-48213").one()
        self.assertIsNone(self.acte_lea().acces(marie))

    def test_les_freres_et_soeurs_restent_accessibles_selon_leur_propre_age(self):
        lea = self.lea()
        aine = Personne(nom=lea.nom, prenoms="Aîné", sexe=lea.sexe, date_naissance=il_y_a(25),
                        lieu_naissance="Douala", pere=lea.pere, mere=lea.mere)
        db.session.add(aine)
        db.session.commit()
        marie = Citoyen.query.filter_by(login="CIT-48213").one()
        # Léa (7 ans) et Paul Étienne (nouveau-né du jeu de démonstration) restent sous accès parental.
        self.assertEqual({p.prenoms for p in marie.personne.enfants_mineurs()}, {"Léa", "Paul Étienne"})
        self.assertEqual({p.prenoms for p in marie.personne.enfants_majeurs()}, {"Aîné"})

    def test_le_compteur_de_l_accueil_compte_mes_actes_et_ceux_de_mes_enfants(self):
        marie = Citoyen.query.filter_by(login="CIT-48213").one()
        attendu = len(Acte.trouver_actes_disponibles(marie)) + len(
            Acte.trouver_actes_disponibles(marie, inclure_enfants=True))
        html = self.marie().get("/accueil").get_data(as_text=True)
        n = re.search(r'<span class="n">(\d+)</span><span class="l">Actes disponibles', html).group(1)
        self.assertEqual(int(n), attendu)
        self.assertGreater(attendu, 1)


class TestSeuilParametrable(BaseMajorite):
    def test_le_seuil_par_defaut_est_18_ans(self):
        self.assertEqual(self.app.config["AGE_MAJORITE"], 18)
        self.assertEqual(date_majorite(date(2019, 6, 11)), date(2037, 6, 11))

    def test_ne_un_29_fevrier(self):
        self.assertEqual(date_majorite(date(2008, 2, 29)), date(2026, 3, 1))

    def test_un_seuil_abaisse_retire_l_acces_parental(self):
        self.app.config["AGE_MAJORITE"] = 6                    # Léa a 7 ans
        self.assertEqual(self.acces(self.marie(), self.acte_lea()), (403, 403))

    def test_le_seuil_s_applique_a_l_inscription(self):
        self.app.config["AGE_MAJORITE"] = 21
        donnees = {**SANDRINE, "prenoms": "Jeune", "nom_mere": "", "date_naissance": il_y_a(20).isoformat()}
        html = unescape(self.app.test_client().post("/inscription", data=donnees).get_data(as_text=True))
        self.assertIn("au moins 21 ans", html)
        self.assertIsNone(Personne.query.filter_by(prenoms="Jeune").first())

    def test_le_seuil_s_applique_au_rattachement(self):
        self.app.config["AGE_MAJORITE"] = 30                   # Sandrine a 28 ans : elle ne peut pas s'inscrire
        self.app.test_client().post("/inscription", data=SANDRINE)
        self.assertEqual(Rattachement.query.count(), 0)

    def test_configuration_par_variable_d_environnement(self):
        import os
        from app import create_app
        os.environ["AGE_MAJORITE"] = "21"
        try:
            app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "t",
                              "LOG_DIR": self.app.config["LOG_DIR"]})
        finally:
            del os.environ["AGE_MAJORITE"]
        self.assertEqual(app.config["AGE_MAJORITE"], 21)

    def test_un_seuil_invalide_est_refuse(self):
        from app import create_app
        for valeur in ("abc", "0", "-3"):
            with self.assertRaises(ValueError, msg=valeur):
                create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "t",
                            "AGE_MAJORITE": valeur})


class TestPassageParentTitulaireRG13(BaseMajorite):
    """Hélène NKOU, mère de Sandrine (née en 1998), ouvre un compte ; Sandrine relie ensuite le sien."""

    def setUp(self):
        super().setUp()
        helene = Personne.query.filter_by(prenoms="Hélène").one()
        compte = Citoyen(login="CIT-11111", personne=helene, email="helene@mail.cm")
        compte.definir_mot_de_passe("Helene@2026")
        db.session.add(compte)
        db.session.commit()

    def helene(self):
        c = self.app.test_client()
        connecter(c, "CIT-11111", "Helene@2026")
        return c

    def acte_sandrine(self):
        return Acte.query.filter_by(numero_acte="AN-1998-002871").one()

    def rattacher_sandrine(self):
        c = self.app.test_client()
        html = c.post("/inscription", data=SANDRINE).get_data(as_text=True)
        login = re.search(r"CIT-\d{5}", html).group(0)
        r = Rattachement.query.one()
        agent = self.app.test_client()
        connecter(agent, "AGT-2057", "Agent@2026")
        agent.post(f"/agent/rattachements/{r.id}/traiter", data={"decision": "valider", "cni_verifiee": "on"})
        db.session.expire_all()
        self.assertEqual(Rattachement.query.one().statut, StatutRattachement.VALIDE)
        return c, Citoyen.query.filter_by(login=login).one()

    def test_le_titulaire_obtient_l_acces_sans_doublon(self):
        c, sandrine = self.rattacher_sandrine()
        self.assertEqual(Personne.query.filter_by(prenoms="Sandrine").count(), 1)
        self.assertEqual(self.acte_sandrine().acces(sandrine), ACCES_TITULAIRE)
        self.assertEqual(self.acces(c, self.acte_sandrine()), (200, 200))
        self.assertEqual(Acte.query.filter_by(numero_acte="AN-1998-002871").count(), 1)   # aucun nouvel acte

    def test_l_acces_parent_ne_revient_pas_si_le_seuil_est_releve(self):
        """Une fois l'identité liée à un compte titulaire, l'accès PARENT est désactivé définitivement,
        même si le seuil de majorité est ensuite relevé au-delà de l'âge de l'enfant."""
        self.rattacher_sandrine()
        self.app.config["AGE_MAJORITE"] = 30                   # Sandrine (28 ans) redeviendrait « mineure »
        helene = Citoyen.query.filter_by(login="CIT-11111").one()
        self.assertIsNone(self.acte_sandrine().acces(helene))
        self.assertEqual(self.acces(self.helene(), self.acte_sandrine()), (403, 403))

    def test_sans_compte_titulaire_le_seuil_seul_decide(self):
        self.app.config["AGE_MAJORITE"] = 30
        helene = Citoyen.query.filter_by(login="CIT-11111").one()
        self.assertEqual(self.acte_sandrine().acces(helene), ACCES_PARENT)
        self.assertEqual(self.acces(self.helene(), self.acte_sandrine()), (200, 200))

    def test_identite_deja_liee_refusee(self):
        self.rattacher_sandrine()
        html = self.app.test_client().post("/inscription", data={**SANDRINE, "email": "autre@mail.cm"})
        self.assertIn("Un compte existe déjà", unescape(html.get_data(as_text=True)))
        self.assertEqual(Citoyen.query.join(Personne).filter(Personne.prenoms == "Sandrine").count(), 1)


if __name__ == "__main__":
    unittest.main()
