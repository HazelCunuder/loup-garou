"""
Middleware pour limiter l'utilisation des tokens Mistral.

Ce middleware vérifie les limites suivantes :
- Par session : tokens, parties simultanées (1 max).
- Par IP/utilisateur : tokens par jour.
"""

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
import datetime
import json


class TokenLimitMiddleware:
    """
    Middleware pour appliquer les limites de tokens Mistral.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Ignorer les requêtes non liées aux parties
        if not request.path.startswith('/game/'):
            return self.get_response(request)

        # Créer une session si elle n'existe pas
        if not request.session.session_key:
            request.session.create()

        session_id = request.session.session_key
        ip = request.META.get('REMOTE_ADDR', 'unknown')
        today = datetime.date.today().isoformat()

        # --- Limites par session ---
        # Vérifier et nettoyer les parties actives terminées
        active_games = json.loads(cache.get(f"session:{session_id}:active_games", "[]"))
        from game.models import Game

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
            return JsonResponse(
                {
                    "error": f"Limite de {settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION} partie simultanée par session atteinte. "
                              "Terminez votre partie en cours avant d'en lancer une nouvelle."
                },
                status=429,
            )

        # Vérifier les tokens utilisés par session
        session_tokens = cache.get(f"session:{session_id}:tokens", 0)
        if session_tokens >= settings.AI_MAX_TOKENS_PER_SESSION:
            return JsonResponse(
                {
                    "error": f"Limite de {settings.AI_MAX_TOKENS_PER_SESSION} tokens par session atteinte. "
                              "Veuillez fermer votre navigateur et réessayer."
                },
                status=429,
            )

        # --- Limites par IP/jour ---
        ip_daily_tokens_key = f"ip:{ip}:{today}:tokens"
        ip_daily_tokens = cache.get(ip_daily_tokens_key, 0)
        if ip_daily_tokens >= settings.AI_MAX_TOKENS_PER_IP_DAILY:
            return JsonResponse(
                {
                    "error": f"Limite quotidienne de {settings.AI_MAX_TOKENS_PER_IP_DAILY} tokens par IP atteinte. "
                              "Réessayez demain."
                },
                status=429,
            )

        return self.get_response(request)
