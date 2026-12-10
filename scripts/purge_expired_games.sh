#!/bin/sh
# Script pour purger les parties expirées (RGPD)
# Appelé quotidiennement par cron pour supprimer les données après GAME_RETENTION_DAYS

set -e

# Se placer dans le répertoire de l'application
cd /app

# Exécuter la commande Django de purge
python manage.py purge_games >> /var/log/purge_games.log 2>&1

# Afficher un message dans les logs
echo "$(date) : Purge des parties expirées terminée." >> /var/log/purge_games.log
