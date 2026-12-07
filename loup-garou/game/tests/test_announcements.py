from AI_log.models import AICallLog, CallStatus, CallType
from game.engine import advance
from game.engine.announcements import ai_usage
from game.models import Channel, MessageKind, Phase

from .helpers import GameTestCase


class AnnouncementTests(GameTestCase):
    def test_game_start_is_announced(self):
        first = self.game.messages.get()
        self.assertEqual(first.kind, MessageKind.ANNOUNCEMENT)
        self.assertIsNone(first.author)
        self.assertEqual(first.channel, Channel.PUBLIC)
        self.assertIn("Nuit 1", first.content)

    def test_each_day_phase_is_announced(self):
        self.set_phase(Phase.DAWN)
        advance(self.game)
        self.assertIn("débat est ouvert", self.last_announcement())
        advance(self.game)
        self.assertIn("Place au vote", self.last_announcement())

    def test_nightfall_is_announced_once_with_the_new_day(self):
        self.set_phase(Phase.VOTE_RESULT)
        game = advance(self.game)
        message = game.messages.last()
        self.assertEqual((message.content, message.day_number), ("Nuit 2. Le village s'endort…", 2))
        count = len(self.announcements())
        advance(game)  # voyante → loups : pas de nouvelle annonce
        self.assertEqual(len(self.announcements()), count)

    def test_game_over_names_the_winner(self):
        self.kill(*self.wolves)
        advance(self.game)
        self.assertIn("Victoire du village", self.last_announcement())

    def test_wolves_victory_is_announced(self):
        self.kill(*self.non_wolves[:3])
        advance(self.game)
        self.assertIn("Victoire des loups-garous", self.last_announcement())


class AIUsageTests(GameTestCase):
    def log_call(self, status=CallStatus.OK, prompt=0, completion=0):
        return AICallLog.objects.create(
            game=self.game,
            player=next(p for p in self.players if not p.is_human),
            day_number=1,
            phase=Phase.DAY_DEBATE,
            call_type=CallType.CHAT,
            model_name="test",
            prompt_tokens=prompt,
            completion_tokens=completion,
            status=status,
            used_fallback=status != CallStatus.OK,
        )

    def test_usage_without_calls(self):
        self.assertEqual(ai_usage(self.game), {"calls": 0, "tokens": 0, "fallbacks": 0})

    def test_usage_sums_tokens_and_counts_fallbacks(self):
        self.log_call(prompt=1000, completion=50)
        self.log_call(prompt=1200, completion=40)
        self.log_call(status=CallStatus.TIMEOUT)
        self.assertEqual(ai_usage(self.game), {"calls": 3, "tokens": 2290, "fallbacks": 1})

    def test_game_over_logs_the_ai_usage(self):
        self.log_call(prompt=1000, completion=50)
        self.log_call(status=CallStatus.ERROR)
        self.kill(*self.wolves)
        with self.assertLogs("game.engine.announcements", "INFO") as logs:
            advance(self.game)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("2 appels IA, 1050 tokens, 1 replis", logs.output[0])

    def test_usage_is_only_logged_at_game_over(self):
        self.set_phase(Phase.DAWN)
        with self.assertNoLogs("game.engine.announcements", "INFO"):
            advance(self.game)
