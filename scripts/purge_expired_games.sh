#!/bin/sh
# Script pour purger les parties expirées (RGPD)
# Appelé quotidiennement par cron pour supprimer les données après GAME_RETENTION_DAYS

set -e

# Se placer dans le répertoire de l'application
cd /app

# Exécuter la commande Django de purge et logger dans /app/logs/
python manage.py purge_games >> /app/logs/purge_games.log 2>&1

# Afficher un message dans les logs
echo "$(date) : Purge des parties expirées terminée." >> /app/logs/purge_games.log
