#!/bin/sh
# Démarrage du conteneur : crée la base si besoin et applique les migrations
# (manage.py migrate, voir loupgarou/database.py), purge les parties
# expirées (RGPD), puis lance la commande (gunicorn par défaut).
set -e

python manage.py migrate --noinput
python manage.py purge_games

exec "$@"
