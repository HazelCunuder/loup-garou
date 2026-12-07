import json
import time
from datetime import timedelta
from unittest import mock

from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from AI_log.models import AICallLog, CallStatus
from game.ai import orchestrator
from game.ai.orchestrator import pick_speakers, schedule, typing_for, typing_status
from game.engine import advance, create_game, submit_message, submit_vote, submit_wolf_target
from game.models import Channel, Game, GameStatus, MessageKind, Phase, Role, Winner
from game.services.game_loop import tick
from night_time.models import NightAction, NightActionType as T
from voting.models import Vote

from game.tests.helpers import GameTestCase
from .fakes import fake_client

INLINE = dict(
    AI_ORCHESTRATOR=True,
    AI_RUN_INLINE=True,
    AI_DEBATE_GAP=0,
    AI_PACING=0,
    AI_DEBATE_MAX_MESSAGES=4,
)


@override_settings(**INLINE)
class OrchestratorTestCase(GameTestCase):
    """Orchestrateur synchrone, IA en repli procédural (aucun appel réseau)."""

    human_role = Role.VILLAGER

    def setUp(self):
        env = mock.patch.dict("os.environ", {"AI_BACKEND": "fake"})
        env.start()
        self.addCleanup(env.stop)
        orchestrator.reset()
        self.addCleanup(orchestrator.reset)
        super().setUp()

    def go_to(self, phase):
        """Avance réellement (annonces, version) jusqu'à ``phase``, sans orchestrateur."""
        with override_settings(AI_ORCHESTRATOR=False):
            while self.game.phase != phase:
                self.game = advance(self.game)
        self.refresh()

    def ai_messages(self, channel=Channel.PUBLIC):
        return self.game.messages.filter(
            kind=MessageKind.CHAT, channel=channel, author__is_human=False
        )


class NightOrchestrationTests(OrchestratorTestCase):
    def test_ai_night_runs_by_itself_until_dawn(self):
        schedule(self.game)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.DAWN)
        self.assertTrue(NightAction.objects.filter(action_type=T.SEER_INSPECT).exists())
        targets = set(
            NightAction.objects.filter(action_type=T.WOLF_TARGET).values_list("target_id", flat=True)
        )
        self.assertEqual(len(targets), 1, "les deux loups IA visent la même cible")
        self.assertTrue(
            NightAction.objects.filter(actor__role=Role.WITCH).exists()
            or not self.witch.is_alive
        )

    def test_nothing_runs_when_disabled(self):
        with override_settings(AI_ORCHESTRATOR=False):
            schedule(self.game)
        self.assertFalse(NightAction.objects.exists())


class HumanSeerTests(OrchestratorTestCase):
    human_role = Role.SEER

    def test_ai_waits_for_the_human_seer(self):
        schedule(self.game)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.NIGHT_SEER)
        self.assertFalse(NightAction.objects.exists())


class HumanWolfTests(OrchestratorTestCase):
    human_role = Role.WEREWOLF

    def setUp(self):
        super().setUp()
        self.go_to(Phase.NIGHT_WOLVES)
        self.partner = next(w for w in self.wolves if not w.is_human)

    def test_partner_proposes_then_answers_each_message(self):
        schedule(self.game)
        self.assertEqual(self.ai_messages(Channel.WOLVES).count(), 1)
        proposal = NightAction.objects.get(actor=self.partner, action_type=T.WOLF_TARGET)
        self.assertNotEqual(proposal.target.role, Role.WEREWOLF)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLVES, "on attend le choix humain")

        submit_message(self.game, self.human, "Et si on mangeait la voyante ?", Channel.WOLVES)
        schedule(self.game)
        self.assertEqual(self.ai_messages(Channel.WOLVES).count(), 2)
        schedule(self.game)  # pas de nouvelle réponse sans nouveau message
        self.assertEqual(self.ai_messages(Channel.WOLVES).count(), 2)

    def test_partner_follows_the_human_choice(self):
        schedule(self.game)
        prey = self.villagers[0]
        submit_wolf_target(self.game, self.human, prey)
        targets = set(
            NightAction.objects.filter(action_type=T.WOLF_TARGET).values_list("target_id", flat=True)
        )
        self.assertEqual(targets, {prey.pk})


class DebateTests(OrchestratorTestCase):
    def setUp(self):
        super().setUp()
        self.go_to(Phase.DAY_DEBATE)

    def test_debate_keeps_going_up_to_the_limit(self):
        schedule(self.game)
        count = self.ai_messages().count()
        self.assertGreaterEqual(count, 4)
        self.assertLessEqual(count, 5)  # une salve de 2 peut déborder d'un message
        self.assertGreater(len(set(self.ai_messages().values_list("author", flat=True))), 2)

    def test_human_message_always_gets_an_answer(self):
        schedule(self.game)
        before = self.ai_messages().count()
        named = next(p for p in self.players if not p.is_human)
        submit_message(self.game, self.human, f"{named.name}, tu étais où cette nuit ?")
        schedule(self.game)
        replies = self.ai_messages().order_by("id")[before:]
        self.assertTrue(replies)
        self.assertEqual(replies[0].author, named)

    def test_silent_gap_is_respected(self):
        with override_settings(AI_DEBATE_GAP=60):
            schedule(self.game)
        self.assertEqual(self.ai_messages().count(), 0)

    def test_pick_speakers_prefers_named_then_quiet_players(self):
        ais = [p for p in self.players if not p.is_human]
        for _ in range(2):
            submit_message(self.game, ais[0], "Je parle beaucoup.")
        speakers = pick_speakers(self.game, 2, f"Et toi {ais[3].name} ?")
        self.assertEqual(speakers[0], ais[3])
        self.assertNotEqual(speakers[1], ais[0])

    def test_speaker_is_typing_while_deciding(self):
        seen = []
        real_decide = orchestrator.decide

        def spy(game, player, decision_type, **kwargs):
            seen.append((player.name, orchestrator.typing(game)))
            return real_decide(game, player, decision_type, **kwargs)

        with mock.patch.object(orchestrator, "decide", side_effect=spy):
            schedule(self.game)
        self.assertTrue(seen)
        for name, typing in seen:
            self.assertEqual(typing, [name])
        self.assertEqual(orchestrator.typing(self.game), [])

    def test_typing_is_cleared_when_the_decision_fails(self):
        with mock.patch.object(orchestrator, "decide", side_effect=RuntimeError("panne")), \
                self.assertLogs("game.ai.orchestrator", "ERROR"):
            schedule(self.game)
        self.assertEqual(orchestrator.typing(self.game), [])

    def test_typing_is_per_game(self):
        ai = next(p for p in self.players if not p.is_human)
        other = create_game("autre-session", "Alexandre")
        with orchestrator._writing(self.game, ai):
            self.assertEqual(orchestrator.typing(self.game), [ai.name])
            self.assertEqual(orchestrator.typing(other), [])
        self.assertEqual(orchestrator.typing(self.game), [])

    def test_replying_speaker_is_typing_too(self):
        seen = []
        real_decide = orchestrator.decide

        def spy(game, player, decision_type, **kwargs):
            if kwargs.get("reply_to"):
                seen.append((player.name, orchestrator.typing(game)))
            return real_decide(game, player, decision_type, **kwargs)

        submit_message(self.game, self.human, "Qui parle ?")
        with mock.patch.object(orchestrator, "decide", side_effect=spy), \
                override_settings(AI_DEBATE_MAX_MESSAGES=0):
            schedule(self.game)
        self.assertTrue(seen)
        self.assertTrue(all(typing == [name] for name, typing in seen))
        self.assertEqual(orchestrator.typing(self.game), [])

    def test_dead_players_never_speak(self):
        ais = [p for p in self.players if not p.is_human]
        self.kill(ais[0])
        schedule(self.game)
        self.assertFalse(self.ai_messages().filter(author=ais[0]).exists())

    def test_dead_human_advances_debate_to_vote_after_ai_messages(self):
        self.kill(self.human)
        schedule(self.game)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.DAY_VOTE)


class TypingStatusTests(OrchestratorTestCase):
    def test_typing_status_respects_phase_and_fog_of_war(self):
        self.go_to(Phase.DAY_DEBATE)
        speaker = next(p for p in self.players if not p.is_human and p.role != Role.WEREWOLF)
        self.assertFalse(typing_status(self.game, self.human))
        with orchestrator._writing(self.game, speaker):
            self.assertTrue(typing_status(self.game, self.human))
            self.assertEqual(typing_for(self.game, self.human), [speaker.name])

        self.go_to(Phase.NIGHT_WOLVES)
        partner = next(w for w in self.wolves if not w.is_human)
        with orchestrator._writing(self.game, partner, Channel.WOLVES):
            # Un villageois ne doit pas apprendre qu'un loup parle la nuit.
            self.assertFalse(typing_status(self.game, self.human))
            self.assertEqual(typing_for(self.game, self.wolves[0]), [partner.name])

    def test_public_writers_are_hidden_at_night_and_wolf_writers_by_day(self):
        self.go_to(Phase.NIGHT_WOLVES)
        speaker = next(p for p in self.players if not p.is_human)
        with orchestrator._writing(self.game, speaker):  # canal public
            self.assertEqual(typing_for(self.game, self.wolves[0]), [])
        self.go_to(Phase.DAY_DEBATE)
        with orchestrator._writing(self.game, speaker, Channel.WOLVES):
            self.assertEqual(typing_for(self.game, self.human), [])


class TaskRegistryTests(OrchestratorTestCase):
    """Le registre des tâches terminées ne grossit pas sans fin."""

    def done(self, game=None):
        prefix = f"{(game or self.game).pk}:"
        return {key for key in orchestrator._done if key.startswith(prefix)}

    def test_tasks_of_past_phases_are_forgotten(self):
        self.go_to(Phase.DAY_DEBATE)
        schedule(self.game)
        old_version = self.game.version
        self.assertTrue(any(k.startswith(f"{self.game.pk}:{old_version}:") for k in self.done()))
        self.go_to(Phase.DAY_VOTE)
        schedule(self.game)
        self.assertFalse(any(k.startswith(f"{self.game.pk}:{old_version}:") for k in self.done()))

    def test_versions_skipped_between_two_polls_are_forgotten_too(self):
        orchestrator._done.update({f"{self.game.pk}:{v}:votes" for v in range(1, 6)})
        orchestrator._versions[self.game.pk] = 1
        Game.objects.filter(pk=self.game.pk).update(version=7)
        schedule(self.game)
        self.assertFalse(any(k.endswith(":votes") for k in self.done()))

    def test_answers_to_the_player_are_kept_until_the_end_of_the_game(self):
        orchestrator._done.add(f"{self.game.pk}:reply-42")
        self.go_to(Phase.DAY_DEBATE)
        schedule(self.game)
        self.assertIn(f"{self.game.pk}:reply-42", self.done())

    def test_a_finished_game_is_forgotten_entirely(self):
        other = create_game("autre-session", "Alexandre")
        orchestrator._done.update({f"{self.game.pk}:reply-1", f"{self.game.pk}:3:votes", f"{other.pk}:2:seer"})
        orchestrator._versions[self.game.pk] = 3
        self.kill(*self.wolves)
        Game.objects.filter(pk=self.game.pk).update(
            phase=Phase.GAME_OVER, status=GameStatus.FINISHED, winner=Winner.VILLAGE
        )
        schedule(self.game)
        self.assertEqual(self.done(), set())
        self.assertNotIn(self.game.pk, orchestrator._versions)
        self.assertEqual(self.done(other), {f"{other.pk}:2:seer"})


class VoteOrchestrationTests(OrchestratorTestCase):
    def setUp(self):
        super().setUp()
        self.go_to(Phase.DAY_VOTE)

    def test_every_ai_votes_once_then_waits_for_the_human(self):
        schedule(self.game)
        schedule(self.game)
        self.assertEqual(Vote.objects.filter(voter__is_human=False).count(), 6)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.DAY_VOTE)
        submit_vote(self.game, self.human, None)
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.VOTE_RESULT)


class StaleJobTests(OrchestratorTestCase):
    def test_refused_action_is_ignored(self):
        self.go_to(Phase.DAY_DEBATE)
        result = orchestrator._safely(submit_vote, self.game, self.seer, None)
        self.assertIsNone(result)


class FullGameTests(OrchestratorTestCase):
    def play(self, until=lambda game: game.is_finished, max_ticks=150):
        """Joue la partie en faisant expirer chaque phase (humain passif)."""
        for _ in range(max_ticks):
            self.game.refresh_from_db()
            if until(self.game):
                return
            Game.objects.filter(pk=self.game.pk).update(
                phase_deadline=timezone.now() - timedelta(seconds=1)
            )
            self.game = tick(self.game)
        self.game.refresh_from_db()

    def test_passive_human_game_reaches_the_end(self):
        self.play()
        self.assertEqual(self.game.phase, Phase.GAME_OVER)
        self.assertIsNotNone(self.game.winner)

    def test_mistral_key_cut_mid_game(self):
        """DoD : clé Mistral coupée en pleine partie → le repli fait continuer le jeu."""
        # Coupure dès le jour 1 : une nuit est passée, et la partie ne peut pas
        # encore être finie (au plus un mort par la sorcière, un par les loups).
        # Pas « au débat » : si le joueur est mort, le débat passe au vote dans
        # le même tick (PR #21) et le test ne le voyait jamais.
        day_phases = (Phase.DAWN, Phase.DAY_DEBATE, Phase.DAY_VOTE, Phase.VOTE_RESULT)
        self.play(until=lambda game: game.phase in day_phases or game.is_finished)
        self.assertFalse(self.game.is_finished, "la partie doit encore être en cours")

        # À partir d'ici, chaque appel Mistral échoue (clé révoquée : 401).
        broken, sdk = fake_client(error=RuntimeError("API error: Status 401 Unauthorized"))
        with mock.patch.dict("os.environ", {"AI_BACKEND": ""}), \
                mock.patch("game.ai.decisions.default_client", return_value=broken):
            self.play()

        self.assertEqual(self.game.phase, Phase.GAME_OVER)
        calls = AICallLog.objects.filter(game=self.game)
        self.assertTrue(calls.exists(), "les IA ont bien tenté d'appeler Mistral")
        self.assertEqual(len(sdk.calls), calls.count())
        self.assertEqual(set(calls.values_list("status", flat=True)), {CallStatus.ERROR})
        self.assertTrue(all(calls.values_list("used_fallback", flat=True)))
        self.assertIn("401", calls.first().error_message)


class ApiTriggersAgentsTests(OrchestratorTestCase):
    def test_human_message_through_the_api_gets_an_answer(self):
        self.client.post(reverse("game:new_game"), {"name": "Alexandre"})
        game = Game.objects.get(pk=self.client.session["game_id"])
        self.game = game
        self.go_to(Phase.DAY_DEBATE)
        with override_settings(AI_DEBATE_MAX_MESSAGES=0):
            self.client.post(
                reverse("game:api_message"),
                json.dumps({"text": "Bonjour à tous !"}),
                content_type="application/json",
            )
        self.assertTrue(self.ai_messages().exists())


@override_settings(AI_ORCHESTRATOR=True, AI_RUN_INLINE=False, AI_PACING=0)
class BackgroundThreadTests(TransactionTestCase):
    """Le vrai mode d'exécution : threads d'arrière-plan avec leur propre connexion."""

    def setUp(self):
        env = mock.patch.dict("os.environ", {"AI_BACKEND": "fake"})
        env.start()
        self.addCleanup(env.stop)
        orchestrator.reset()

    def test_votes_are_cast_in_the_background(self):
        game = create_game("s", "Alexandre", seed=7, human_role=Role.VILLAGER)
        with override_settings(AI_ORCHESTRATOR=False):
            while game.phase != Phase.DAY_VOTE:
                game = advance(game)
        schedule(game)
        # On attend la fin de la tâche dans le registre, sans lire la base :
        # la SQLite en mémoire des tests verrouille les tables au lieu
        # d'attendre (contrairement à la base fichier en mode WAL).
        key = f"{game.pk}:{game.version}:votes"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and (key not in orchestrator._done or orchestrator._running):
            time.sleep(0.05)
        self.assertIn(key, orchestrator._done)
        self.assertEqual(Vote.objects.filter(voter__is_human=False).count(), 6)
