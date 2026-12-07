"""Plafond de tokens par partie et texte brut des réponses refusées."""

from unittest import mock

from django.test import override_settings

from AI_log.models import AICallLog, CallStatus, CallType
from game.ai import decisions, orchestrator
from game.ai.decisions import decide, over_budget
from game.ai.orchestrator import schedule
from game.ai.prompts import DecisionType
from game.engine import submit_message
from game.models import Message, Phase, Role
from game.services.mistral_client import RAW_OUTPUT_MAX_LENGTH

from ..helpers import GameTestCase
from .fakes import answer, fake_client
from .test_orchestrator import OrchestratorTestCase


def spend(game, player, tokens):
    AICallLog.objects.create(
        game=game, player=player, day_number=1, phase=Phase.DAY_DEBATE,
        call_type=CallType.CHAT, model_name="test", prompt_tokens=tokens,
        status=CallStatus.OK,
    )


@override_settings(AI_MAX_TOKENS_PER_GAME=10_000)
class TokenBudgetTests(GameTestCase):
    human_role = Role.VILLAGER

    def setUp(self):
        super().setUp()
        self.set_phase(Phase.DAY_DEBATE)
        self.speaker = next(p for p in self.villagers if not p.is_human)
        decisions._warned_over_budget.clear()
        self.addCleanup(decisions._warned_over_budget.clear)

    def test_under_budget(self):
        spend(self.game, self.speaker, 9_999)
        self.assertFalse(over_budget(self.game))

    def test_budget_reached(self):
        spend(self.game, self.speaker, 10_000)
        self.assertTrue(over_budget(self.game))

    @override_settings(AI_MAX_TOKENS_PER_GAME=0)
    def test_zero_means_no_limit(self):
        spend(self.game, self.speaker, 10_000_000)
        self.assertFalse(over_budget(self.game))

    def test_budget_is_per_game(self):
        from game.engine import create_game

        other = create_game("autre", "Alexandre")
        spend(other, other.players.filter(is_human=False).first(), 50_000)
        self.assertFalse(over_budget(self.game))

    def test_over_budget_falls_back_without_calling_mistral(self):
        spend(self.game, self.speaker, 10_000)
        client, sdk = fake_client(answer("parler", "", "Je réfléchis à voix haute."))
        with self.assertLogs("game.ai.decisions", "WARNING") as logs:
            decision = decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
            decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
        self.assertEqual(sdk.calls, [])
        self.assertTrue(decision.used_fallback)
        self.assertEqual(len(logs.output), 1)  # un seul avertissement par partie
        self.assertIn("budget de 10000 tokens", logs.output[0])


@override_settings(AI_MAX_TOKENS_PER_GAME=10_000)
class BudgetOrchestrationTests(OrchestratorTestCase):
    def setUp(self):
        super().setUp()
        self.go_to(Phase.DAY_DEBATE)
        decisions._warned_over_budget.clear()
        self.addCleanup(decisions._warned_over_budget.clear)
        spend(self.game, next(p for p in self.players if not p.is_human), 10_000)

    def test_no_spontaneous_salvo_once_the_budget_is_spent(self):
        schedule(self.game)
        self.assertFalse(self.game.messages.filter(author__is_human=False).exists())

    def test_player_still_gets_an_answer(self):
        message = submit_message(self.game, self.human, "Vous êtes là ?")
        schedule(self.game)
        self.assertTrue(Message.objects.filter(in_reply_to=message).exists())


class RawOutputTests(GameTestCase):
    human_role = Role.VILLAGER

    def setUp(self):
        super().setUp()
        self.set_phase(Phase.DAY_DEBATE)
        self.speaker = next(p for p in self.villagers if not p.is_human)

    def test_rejected_answer_keeps_its_raw_text(self):
        payload = answer("danser", "", "Je danse.")
        client, _ = fake_client(payload)
        decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
        log = AICallLog.objects.get()
        self.assertEqual(log.status, CallStatus.INVALID_OUTPUT)
        self.assertIn('"action": "danser"', log.raw_output)

    def test_invalid_json_keeps_its_raw_text_truncated(self):
        client, _ = fake_client("pas du json " * 500)
        decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
        log = AICallLog.objects.get()
        self.assertEqual(log.status, CallStatus.INVALID_OUTPUT)
        self.assertTrue(log.raw_output.startswith("pas du json"))
        self.assertEqual(len(log.raw_output), RAW_OUTPUT_MAX_LENGTH)

    def test_accepted_answer_is_not_archived(self):
        client, _ = fake_client(answer("parler", "", "Bonjour à tous."))
        decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
        self.assertEqual(AICallLog.objects.get().raw_output, "")

    def test_network_error_has_no_raw_text(self):
        client, _ = fake_client(error=RuntimeError("panne"))
        decide(self.game, self.speaker, DecisionType.DAY_CHAT, client=client)
        log = AICallLog.objects.get()
        self.assertEqual((log.status, log.raw_output), (CallStatus.ERROR, ""))
