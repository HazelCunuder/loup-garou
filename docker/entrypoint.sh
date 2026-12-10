#!/bin/sh
# Démarrage du conteneur : crée la base si besoin et applique les migrations
# (manage.py migrate, voir loupgarou/database.py), purge les parties
# expirées (RGPD), puis lance la commande (gunicorn par défaut).
set -e

# Lancer le service cron en arrière-plan
service cron start

# Ajouter le cron job pour purger les parties expirées quotidiennement à 3h
# (conformément au RGPD, article 5.1.e)
echo "0 3 * * * /app/scripts/purge_expired_games.sh" | crontab -

# Créer le fichier de log pour la purge
mkdir -p /var/log
 touch /var/log/purge_games.log

# Appliquer les migrations et purger les parties expirées au démarrage
python manage.py migrate --noinput
python manage.py purge_games

exec "$@"
