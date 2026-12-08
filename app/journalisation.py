"""Journaux applicatifs (cahier des charges, 3.12) : erreurs du serveur, sans donnée sensible.

À distinguer des journaux métier (EntreeJournalAgent, EntreeJournalAdmin, RG12), conservés en base.

- Fichier instance/logs/application.log (hors du dépôt), avec rotation : 5 fichiers de 1 Mo au plus.
- Niveau WARNING et au-delà : erreurs du serveur (500), avertissements (création de la clé de signature…).
- Une erreur du serveur est décrite par la méthode, le point d'entrée Flask (nom de la vue, jamais le chemin
  ni la chaîne de requête, qui peuvent porter un jeton de vérification), le numéro interne de l'utilisateur
  et la pile d'appels. Ni le corps de la requête, ni les identifiants, ni les noms ne sont écrits.
- Les paramètres des requêtes SQL sont masqués dans les messages d'erreur (hide_parameters), pour qu'une
  violation de contrainte ne recopie pas un nom ou un numéro de CNI dans le journal.
"""
import logging
import os
from logging.handlers import RotatingFileHandler

from flask import Flask, request, session

FORMAT = "%(asctime)s %(levelname)s %(message)s"


class Application(Flask):
    def log_exception(self, exc_info):
        uid = session.get("uid")
        # « exception_non_traitee » : le gestionnaire d'incidents (app/incidents.py) en fait un incident
        # critique d'origine SERVEUR, distinct d'une erreur simplement signalée dans le journal.
        self.logger.error("Erreur serveur : %s %s (utilisateur %s)", request.method,
                          request.endpoint or "point d'entrée inconnu",
                          f"n°{uid}" if uid else "anonyme", exc_info=exc_info, extra={"exception_non_traitee": True})


def configurer_journalisation(app):
    dossier = app.config["LOG_DIR"]
    os.makedirs(dossier, exist_ok=True)
    # Le journaliseur Flask est partagé par toutes les instances de l'application (tests) : on remplace
    # le gestionnaire précédent au lieu d'en empiler un de plus.
    for ancien in [h for h in app.logger.handlers if getattr(h, "journal_etat_civil", False)]:
        app.logger.removeHandler(ancien)
        ancien.close()
    fichier = RotatingFileHandler(os.path.join(dossier, "application.log"), maxBytes=1_000_000, backupCount=5,
                                  encoding="utf-8", delay=True)
    fichier.journal_etat_civil = True
    fichier.setLevel(logging.WARNING)
    fichier.setFormatter(logging.Formatter(FORMAT))
    app.logger.addHandler(fichier)
    if app.logger.level == logging.NOTSET or app.logger.level > logging.WARNING:
        app.logger.setLevel(logging.WARNING)
