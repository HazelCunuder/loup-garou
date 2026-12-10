# Image de production du Loup-Garou : Django servi par gunicorn, fichiers
# statiques par WhiteNoise. La base PostgreSQL est un service séparé
# (voir docker-compose.yml) ; la base est créée et migrée au démarrage.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dépendances d'abord : cette couche reste en cache tant que
# requirements.txt ne change pas.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY loup-garou/ ./
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY scripts/ /app/scripts/

# Installer cron pour la purge automatique des parties expirées (RGPD)
RUN apt-get update && apt-get install -y cron && rm -rf /var/lib/apt/lists/*

# Fichiers statiques versionnés et compressés, rassemblés une fois pour
# toutes au build. La clé factice ne sert qu'à charger les réglages.
ENV DEBUG=0 STATIC_MANIFEST=1
RUN SECRET_KEY=collectstatic-build-only DEBUG=1 python manage.py collectstatic --noinput \
    && useradd --create-home --uid 1000 loupgarou \
    && chown -R loupgarou /app \
    && mkdir -p /app/logs && chown loupgarou:loupgarou /app/logs

USER loupgarou
EXPOSE 8000

ENTRYPOINT ["entrypoint.sh"]
# Un seul worker : l'orchestrateur des IA coordonne ses tâches en mémoire.
# Les threads absorbent le polling (une requête / 1,5 s par joueur) pendant
# que les appels Mistral tournent en arrière-plan.
CMD ["gunicorn", "loupgarou.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "1", "--threads", "8", \
     "--timeout", "60", \
     "--access-logfile", "-"]
