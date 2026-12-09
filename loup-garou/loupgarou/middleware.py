"""
Middleware pour limiter l'utilisation des tokens Mistral par session et globalement.

Ce middleware vérifie que chaque session respecte les limites suivantes :
- AI_MAX_TOKENS_PER_SESSION : Tokens maximaux par session.
- AI_MAX_GAMES_PER_SESSION : Nombre maximal de parties par session.
- AI_MAX_CONCURRENT_GAMES_PER_SESSION : Nombre maximal de parties simultanées par session.
- AI_MAX_TOKENS_GLOBAL_DAILY : Tokens maximaux par jour pour toute l'application.
"""

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
import datetime
import json


class SessionTokenLimitMiddleware:
    """
    Middleware pour appliquer les limites par session sur les appels à Mistral.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Ignorer les requêtes non liées aux parties (ex: admin, static files)
        if not request.path.startswith('/game/'):
            return self.get_response(request)

        # Créer une session si elle n'existe pas
        if not request.session.session_key:
            request.session.create()

        session_id = request.session.session_key

        # Vérifier et nettoyer les parties actives terminées
        import json
        active_games = json.loads(cache.get(f"session:{session_id}:active_games", "[]"))
        from game.models import Game
        
        # Filtrer les parties actives qui sont toujours en cours
        valid_active_games = []
        for game_id in active_games:
            try:
                game = Game.objects.get(pk=game_id)
                if not game.is_finished:
                    valid_active_games.append(game_id)
            except Game.DoesNotExist:
                pass  # La partie a été supprimée
        
        if valid_active_games != active_games:
            cache.set(f"session:{session_id}:active_games", json.dumps(valid_active_games))
            active_games = valid_active_games

        # Vérifier le nombre de parties par session
        games_count = cache.get(f"session:{session_id}:games_count", 0)
        if games_count >= settings.AI_MAX_GAMES_PER_SESSION:
            return JsonResponse(
                {
                    "error": f"Limite de {settings.AI_MAX_GAMES_PER_SESSION} parties par session atteinte. "
                              "Veuillez fermer votre navigateur et réessayer."
                },
                status=429,
            )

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
        tokens_used = cache.get(f"session:{session_id}:tokens", 0)
        if tokens_used >= settings.AI_MAX_TOKENS_PER_SESSION:
            return JsonResponse(
                {
                    "error": f"Limite de {settings.AI_MAX_TOKENS_PER_SESSION} tokens par session atteinte. "
                              "Veuillez fermer votre navigateur et réessayer."
                },
                status=429,
            )

        # Vérifier la limite globale par jour
        today = datetime.date.today().isoformat()
        global_tokens_key = f"global:{today}:tokens"
        global_tokens = cache.get(global_tokens_key, 0)
        if global_tokens >= settings.AI_MAX_TOKENS_GLOBAL_DAILY:
            return JsonResponse(
                {
                    "error": f"Limite globale quotidienne de {settings.AI_MAX_TOKENS_GLOBAL_DAILY} tokens atteinte. "
                              "Réessayez demain."
                },
                status=503,  # Service Unavailable
            )

        # Ajouter les compteurs à la requête pour utilisation dans les vues
        request.session_tokens_used = tokens_used
        request.session_games_count = games_count
        request.session_active_games = active_games

        response = self.get_response(request)
        return response
