"""
Middleware pour limiter l'utilisation des tokens Mistral.

Ce middleware vérifie les limites suivantes :
- Par session : tokens, nombre de parties, parties simultanées.
- Par IP/utilisateur : tokens par jour.
- Globales : tokens par jour et par mois.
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
        current_month = datetime.date.today().strftime('%Y-%m')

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

        # Vérifier le nombre de parties simultanées par session
        if len(active_games) >= settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION:
            return JsonResponse(
                {
                    "error": f"Limite de {settings.AI_MAX_CONCURRENT_GAMES_PER_SESSION} parties simultanées par session atteinte. "
                              "Terminez une partie avant d'en lancer une nouvelle."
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

        # --- Limites globales ---
        # Limite globale par jour
        global_daily_tokens_key = f"global:{today}:tokens"
        global_daily_tokens = cache.get(global_daily_tokens_key, 0)
        if global_daily_tokens >= settings.AI_MAX_TOKENS_GLOBAL_DAILY:
            return JsonResponse(
                {
                    "error": f"Limite globale quotidienne de {settings.AI_MAX_TOKENS_GLOBAL_DAILY} tokens atteinte. "
                              "Réessayez demain."
                },
                status=503,
            )

        # Limite globale par mois
        global_monthly_tokens_key = f"global:{current_month}:tokens"
        global_monthly_tokens = cache.get(global_monthly_tokens_key, 0)
        if global_monthly_tokens >= settings.AI_MAX_TOKENS_GLOBAL_MONTHLY:
            return JsonResponse(
                {
                    "error": f"Limite globale mensuelle de {settings.AI_MAX_TOKENS_GLOBAL_MONTHLY} tokens atteinte. "
                              "Réessayez le mois prochain."
                },
                status=503,
            )

        return self.get_response(request)
