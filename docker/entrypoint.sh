#!/bin/sh
# Démarrage du conteneur : crée la base si besoin et applique les migrations
# (manage.py migrate, voir loupgarou/database.py), purge les parties
# expirées (RGPD), puis lance la commande (gunicorn par défaut).
set -e

# Créer un répertoire pour les logs accessible par l'utilisateur courant
mkdir -p /app/logs

# Lancer un processus en arrière-plan pour purger les parties expirées quotidiennement à 3h
# (conformément au RGPD, article 5.1.e)
(
  while true; do
    # Calculer le temps jusqu'à 3h du matin
    now=$(date +%H:%M)
    target="03:00"
    
    # Convertir en secondes depuis minuit
    now_seconds=$(date -d "$now" +%s)
    target_seconds=$(date -d "$target" +%s)
    
    # Si c'est déjà passé 3h, attendre jusqu'au lendemain
    if [ "$now_seconds" -ge "$target_seconds" ]; then
      target_seconds=$((target_seconds + 86400))  # +24h
    fi
    
    # Temps d'attente en secondes
    wait_seconds=$((target_seconds - now_seconds))
    
    # Attendre jusqu'à 3h
    sleep "$wait_seconds"
    
    # Exécuter la purge
    /app/scripts/purge_expired_games.sh
  done
) &

# Appliquer les migrations et purger les parties expirées au démarrage
python manage.py migrate --noinput
python manage.py purge_games

exec "$@"
