# Image de production de l'état civil. Construite sur le serveur (ARM64) :
# toutes les dépendances existent en roues aarch64 pour CPython 3.12
# (vérifié sur PyPI), d'où --only-binary : aucune compilation, ou un échec net.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --gid 10002 etatcivil \
 && useradd --uid 10002 --gid 10002 --no-create-home \
            --shell /usr/sbin/nologin etatcivil

WORKDIR /app
COPY requirements.txt .
RUN pip install --only-binary=:all: -r requirements.txt

COPY app ./app
# reinitialiser.py est exclu à dessein : il efface la base et y verse la
# démonstration. Rien dans l'image ne doit pouvoir le faire en production.
COPY wsgi.py run.py creer_superadmin.py ./

# instance/ : base SQLite, clé de signature, justificatifs, actes, journaux.
# Monté en volume ; à sa création, Docker y recopie ces droits.
RUN mkdir -p instance && chown etatcivil:etatcivil instance
USER etatcivil
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/verification/cle-publique.pem', timeout=4)"]

# Forme exec : gunicorn est le PID 1 et reçoit SIGTERM, donc s'arrête proprement.
# Un seul processus : SQLite n'admet qu'un écrivain, et la mise à niveau du
# schéma et le semis de démonstration au démarrage ne sont pas protégés contre
# des processus concurrents. Quatre fils suffisent à une démonstration.
# Aucun journal d'accès : les liens de vérification portent un jeton.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", \
     "--worker-tmp-dir", "/dev/shm", "--timeout", "60", "--graceful-timeout", "20", \
     "wsgi:fabriquer()"]
