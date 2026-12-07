from django.contrib import admin
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from .models import Game, Message, Player


class PlayerInline(admin.TabularInline):
    model = Player
    extra = 0
    fields = (
        "seat",
        "name",
        "is_human",
        "role",
        "personality",
        "is_alive",
        "died_on_day",
        "death_cause",
        "has_life_potion",
        "has_death_potion",
    )


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = (
        "id", "status", "phase", "day_number", "winner", "tokens", "fallbacks", "created_at",
    )
    list_filter = ("status", "phase", "winner")
    search_fields = ("id", "session_key")
    readonly_fields = ("id", "seed", "version", "created_at", "updated_at")
    inlines = [PlayerInline]

    def get_queryset(self, request):
        # Une seule requête pour toute la liste, au lieu d'une par partie.
        return super().get_queryset(request).annotate(
            ai_tokens=Coalesce(Sum("ai_calls__prompt_tokens"), 0)
            + Coalesce(Sum("ai_calls__completion_tokens"), 0),
            ai_fallbacks=Count("ai_calls", filter=Q(ai_calls__used_fallback=True)),
        )

    @admin.display(description="tokens IA", ordering="ai_tokens")
    def tokens(self, game):
        return game.ai_tokens

    @admin.display(description="replis IA", ordering="ai_fallbacks")
    def fallbacks(self, game):
        return game.ai_fallbacks


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ("name", "game", "seat", "is_human", "role", "personality", "is_alive")
    list_filter = ("role", "personality", "is_human", "is_alive")
    search_fields = ("name", "game__id")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "game", "day_number", "phase", "channel", "kind", "author", "content")
    list_filter = ("channel", "kind", "phase")
    search_fields = ("content", "game__id")
