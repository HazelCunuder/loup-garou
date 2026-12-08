"""Audit FUN-03 : deux actions simultanées d'un même joueur (double clic,
onglet dupliqué) ne doivent jamais produire d'erreur 500.

La course est simulée : la seconde requête a lu « pas encore agi » avant que
la première n'écrive. La contrainte unique de la base refuse alors la ligne
en double ; le moteur doit traduire ce refus en ``InvalidAction`` (HTTP 400).
"""

from unittest import mock

from django.test import Client, TestCase, override_settings

from game.engine import InvalidAction, submit_seer_inspection, submit_vote
from game.models import Game, Phase, Player, Role
from night_time.models import NightAction, NightActionType
from voting.models import Vote

from .helpers import GameTestCase


def stale_exists_check(manager_path):
    """Fait croire au contrôle « déjà agi » qu'aucune action n'existe encore."""
    patcher = mock.patch(f"game.engine.actions.{manager_path}.filter")
    flt = patcher.start()
    flt.return_value.exists.return_value = False
    return patcher


class ConcurrentVoteTests(GameTestCase):
    def test_second_concurrent_vote_is_refused_cleanly(self):
        self.set_phase(Phase.DAY_VOTE)
        target = self.villagers[0] if self.human != self.villagers[0] else self.villagers[1]
        Vote.objects.create(game=self.game, day_number=1, voter=self.human, target=target)
        patcher = stale_exists_check("Vote.objects")
        try:
            with self.assertRaisesMessage(InvalidAction, "déjà voté"):
                submit_vote(self.game, self.human, target)
        finally:
            patcher.stop()
        self.assertEqual(Vote.objects.filter(voter=self.human).count(), 1)


class ConcurrentSeerTests(GameTestCase):
    human_role = Role.SEER

    def test_second_concurrent_inspection_is_refused_cleanly(self):
        self.set_phase(Phase.NIGHT_SEER)
        target = self.wolves[0]
        NightAction.objects.create(
            game=self.game, night_number=1, actor=self.human,
            action_type=NightActionType.SEER_INSPECT, target=target, revealed_role=target.role,
        )
        patcher = stale_exists_check("NightAction.objects")
        try:
            with self.assertRaisesMessage(InvalidAction, "déjà sondé"):
                submit_seer_inspection(self.game, self.human, target)
        finally:
            patcher.stop()


class PlayerRowLockTests(GameTestCase):
    """Les actions verrouillent la ligne du joueur : deux requêtes du même joueur
    sont traitées l'une après l'autre (contrôle « déjà agi » compris)."""

    def test_actions_lock_the_player_row(self):
        self.set_phase(Phase.DAY_VOTE)
        with mock.patch(
            "game.engine.actions.Player.objects.select_for_update",
            wraps=Player.objects.select_for_update,
        ) as lock:
            submit_vote(self.game, self.human, None)
        lock.assert_called()


@override_settings(AI_ORCHESTRATOR=False)
class ConcurrentVoteApiTests(TestCase):
    def test_double_vote_returns_400_not_500(self):
        client = Client(raise_request_exception=False)
        client.post("/partie/nouvelle", {"name": "Alex"})
        game = Game.objects.get(session_key=client.cookies["sessionid"].value)
        Game.objects.filter(pk=game.pk).update(phase=Phase.DAY_VOTE)
        human = game.players.get(is_human=True)
        Vote.objects.create(game=game, day_number=1, voter=human, target=None)
        patcher = stale_exists_check("Vote.objects")
        try:
            response = client.post("/api/partie/vote", {"target_id": None}, content_type="application/json")
        finally:
            patcher.stop()
        self.assertEqual(response.status_code, 400)
        self.assertIn("déjà voté", response.json()["error"])
