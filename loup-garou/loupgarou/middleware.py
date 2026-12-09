"""
Middleware pour limiter l'utilisation des tokens Mistral.

Ce middleware vérifie les limites suivantes :
- Par session : tokens, parties simultanées (1 max).
- Par IP/utilisateur : tokens par jour.
"""

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
import datetime
import json


class TokenLimitMiddleware:
    """
    Middleware pour appliquer les limites de tokens Mistral.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Ignorer les requêtes non liées aux parties ou au debug
        if not (request.path.startswith('/game/') or request.path.startswith('/partie/') or request.path.startswith('/debug/')):
            return self.get_response(request)

        # Routes à exclure des vérifications de limite (pour permettre l'abandon, le rafraîchissement, etc.)
        excluded_paths = [
            '/partie/quitter',  # Permettre d'abandonner une partie
            '/api/partie/etat',  # Permettre de rafraîchir l'état de la partie
            '/api/partie/message',  # Permettre d'envoyer des messages
            '/api/partie/vote',  # Permettre de voter
            '/api/partie/debat/passer',  # Permettre de passer son tour
            '/api/partie/nuit',  # Permettre les actions de nuit
            '/debug/tokens/',  # Permettre d'afficher les compteurs de tokens
        ]
        
        # Si la requête est dans les routes exclues, ne pas appliquer les limites
        if any(request.path.startswith(path) for path in excluded_paths):
            # Créer une session si elle n'existe pas (pour stocker l'IP)
            if not request.session.session_key:
                request.session.create()
            session_id = request.session.session_key
            ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', 'unknown')).split(',')[0].strip()
            cache.set(f"session:{session_id}:ip", ip, timeout=86400)  # 24h
            import logging
            logger = logging.getLogger(__name__)
            logger.debug(f"DEBUG middleware: Excluded path {request.path} - session_id={session_id}, ip={ip}")
            return self.get_response(request)

        # Créer une session si elle n'existe pas
        if not request.session.session_key:
            request.session.create()

        session_id = request.session.session_key
        # Récupérer l'IP (en tenant compte des proxies comme Docker/Nginx)
        ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', 'unknown')).split(',')[0].strip()
        today = datetime.date.today().isoformat()
        
        # Stocker l'IP dans le cache avec la clé de session pour y accéder plus tard
        cache.set(f"session:{session_id}:ip", ip, timeout=86400)  # 24h
        from game.models import Game

        # --- Nettoyage des parties terminées pour cette IP ---
        ip_active_games = json.loads(cache.get(f"ip:{ip}:active_games", "[]"))
        valid_ip_active_games = []
        for game_id in ip_active_games:
            try:
                game = Game.objects.get(pk=game_id)
                if not game.is_finished:
                    valid_ip_active_games.append(game_id)
            except Game.DoesNotExist:
                pass

        if valid_ip_active_games != ip_active_games:
            cache.set(f"ip:{ip}:active_games", json.dumps(valid_ip_active_games))
            ip_active_games = valid_ip_active_games

        # Bloquer si une partie est déjà en cours depuis cette IP
        if len(ip_active_games) >= settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION:
            return render(
                request,
                "game/error.html",
                {"error": "Une partie est déjà en cours depuis cette IP. Terminez-la avant d'en lancer une nouvelle."},
                status=429,
            )

        # --- Limites par session ---
        # Vérifier et nettoyer les parties actives terminées (session)
        active_games = json.loads(cache.get(f"session:{session_id}:active_games", "[]"))

        valid_active_games = []
        for game_id in active_games:
            try:
                game = Game.objects.get(pk=game_id)
                if not game.is_finished:
                    valid_active_games.append(game_id)
            except Game.DoesNotExist:
                pass

        if valid_active_games != active_games:
            cache.set(f"session:{session_id}:active_games", json.dumps(valid_active_games))
            active_games = valid_active_games

        # Vérifier le nombre de parties simultanées par session (1 max = pas de simultané)
        if len(active_games) >= settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION:
            return render(
                request,
                "game/error.html",
                {"error": f"Limite de {settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION} partie simultanée par session atteinte. Terminez votre partie en cours avant d'en lancer une nouvelle."},
                status=429,
            )

        # Vérifier les tokens utilisés par session
        session_tokens = cache.get(f"session:{session_id}:tokens", 0)
        if session_tokens >= settings.AI_MAX_TOKENS_PER_SESSION:
            return render(
                request,
                "game/error.html",
                {"error": f"Limite de {settings.AI_MAX_TOKENS_PER_SESSION} tokens par session atteinte. Veuillez fermer votre navigateur et réessayer."},
                status=429,
            )

        # --- Limites par IP/jour ---
        ip_daily_tokens_key = f"ip:{ip}:{today}:tokens"
        ip_daily_tokens = cache.get(ip_daily_tokens_key, 0)
        if ip_daily_tokens >= settings.AI_MAX_TOKENS_PER_IP_DAILY:
            return render(
                request,
                "game/error.html",
                {"error": f"Limite quotidienne de {settings.AI_MAX_TOKENS_PER_IP_DAILY} tokens par IP atteinte. Réessayez demain."},
                status=429,
            )

        # --- Budget global/jour ---
        global_daily_tokens_key = f"global:{today}:tokens"
        global_daily_tokens = cache.get(global_daily_tokens_key, 0)
        if global_daily_tokens >= settings.AI_MAX_TOKENS_PER_DAY:
            return render(
                request,
                "game/error.html",
                {"error": f"Budget global quotidien de {settings.AI_MAX_TOKENS_PER_DAY} tokens atteint. Réessayez demain."},
                status=429,
            )

        return self.get_response(request)
