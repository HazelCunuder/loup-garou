"""Tests de bout en bout du plateau (static/game/live.js) dans un vrai navigateur.

Ils pilotent Chromium avec Playwright contre un serveur de test Django.
L'orchestrateur IA reste éteint (comme pour toute la suite) : l'état de la
partie est fixé en base, ce qui rend chaque scénario déterministe.

Prérequis, en plus de requirements.txt :
    pip install -r requirements-dev.txt
    playwright install chromium

Lancement :
    python manage.py test game.tests.e2e        # seulement ces tests
    python manage.py test --exclude-tag e2e     # toute la suite sans eux

Sans Playwright ou sans navigateur, ces tests sont ignorés (pas en échec).
``PLAYWRIGHT_CHROMIUM_EXECUTABLE`` permet d'utiliser un Chromium déjà installé.
"""

import os
from datetime import timedelta
from unittest import SkipTest

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db.models import F
from django.test import override_settings, tag
from django.utils import timezone

from game.ai import orchestrator
from game.engine import submit_wolf_target
from game.models import Game, Message, MessageKind, Phase, Role
from night_time.models import NightAction, NightActionType
from voting.models import Vote

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # dépendance de développement facultative
    sync_playwright = None

TIMEOUT_MS = 10_000  # le plateau interroge l'API toutes les 1,5 s


@tag("e2e")
@override_settings(DEBUG=True)  # menu « Rôle (mode DEBUG) » de l'écran de départ
class BoardTestCase(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise SkipTest("Playwright absent : pip install -r requirements-dev.txt")
        # Playwright (API synchrone) tourne dans une boucle asyncio : Django
        # refuserait sinon les requêtes en base faites depuis le test.
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(
                executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None
            )
        except Exception as error:
            cls.playwright.stop()
            raise SkipTest(f"Chromium indisponible ({error}) : playwright install chromium")
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        expect.set_options(timeout=TIMEOUT_MS)
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 1000})
        self.js_errors = []
        self.page.on("pageerror", lambda error: self.js_errors.append(str(error)))
        self.page.on(
            "console", lambda msg: msg.type == "error" and self.js_errors.append(msg.text)
        )
        self.addCleanup(self.page.close)
        self.addCleanup(orchestrator.reset)

    def tearDown(self):
        self.assertEqual(self.js_errors, [], "erreurs JavaScript sur le plateau")

    # ----- Outils --------------------------------------------------------- #

    def start(self, role="villageois", name="Alexandre"):
        self.page.goto(self.live_server_url + "/")
        self.page.fill("input[name=name]", name)
        self.page.select_option("select[name=role]", role)
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#chat-feed")
        self.game = Game.objects.latest("created_at")
        self.human = self.game.players.get(is_human=True)
        return self.game

    def force(self, phase, day=None):
        """Passe la partie en ``phase`` (nouvelle version, timer lointain) et recharge."""
        fields = dict(
            phase=phase,
            version=F("version") + 1,
            phase_started_at=timezone.now(),
            phase_deadline=timezone.now() + timedelta(minutes=5),
        )
        if day is not None:
            fields["day_number"] = day
        Game.objects.filter(pk=self.game.pk).update(**fields)
        self.game.refresh_from_db()
        self.page.reload()
        self.page.wait_for_selector("#chat-feed")

    def ais(self, **filters):
        return list(self.game.players.filter(is_human=False, **filters).order_by("seat"))

    def seat(self, player):
        return self.page.locator(f'.seat[data-player-id="{player.pk}"]')


class StartAndBoardTests(BoardTestCase):
    def test_start_page_creates_a_game_and_shows_the_board(self):
        self.start()
        expect(self.page.locator("#ai-disclosure")).to_contain_text("IA")
        expect(self.page.locator(".seat")).to_have_count(7)
        expect(self.seat(self.human)).to_contain_text("Villageois")

    def test_other_roles_stay_secret(self):
        self.start()
        for ai in self.ais():
            expect(self.seat(ai)).to_contain_text("Rôle inconnu")

    def test_refresh_keeps_the_game_and_its_messages(self):
        self.start()
        self.force(Phase.DAY_DEBATE)
        self.page.fill("#chat-input", "Je reste dans la partie.")
        self.page.click("#chat-form button[type=submit]")
        expect(self.page.locator("#chat-feed")).to_contain_text("Je reste dans la partie.")
        self.page.reload()
        expect(self.page.locator("#chat-feed")).to_contain_text("Je reste dans la partie.")
        self.assertEqual(Game.objects.count(), 1)


class DayTests(BoardTestCase):
    def test_chat_message_is_posted_and_shown_as_mine(self):
        self.start()
        self.force(Phase.DAY_DEBATE)
        self.page.fill("#chat-input", "Qui a vu quelque chose cette nuit ?")
        self.page.click("#chat-form button[type=submit]")
        mine = self.page.locator("#chat-feed article", has_text="Qui a vu quelque chose")
        expect(mine).to_contain_text("vous")
        self.assertTrue(
            Message.objects.filter(author=self.human, content__startswith="Qui a vu").exists()
        )

    def test_ai_messages_are_labelled_ia(self):
        self.start()
        self.force(Phase.DAY_DEBATE)
        speaker = self.ais()[0]
        Message.objects.create(
            game=self.game, author=speaker, kind=MessageKind.CHAT, content="Je suis innocent.",
            phase=Phase.DAY_DEBATE, day_number=1,
        )
        line = self.page.locator("#chat-feed article", has_text="Je suis innocent.")
        expect(line).to_contain_text(f"{speaker.name} · IA")

    def test_typing_indicator_names_the_ai_that_writes(self):
        self.start()
        self.force(Phase.DAY_DEBATE)
        writer = self.ais()[1]
        with orchestrator._writing(self.game, writer):
            expect(self.page.locator("#chat-typing")).to_be_visible()
            expect(self.page.locator("#chat-typing-text")).to_have_text(f"{writer.name} écrit")
        expect(self.page.locator("#chat-typing")).to_be_hidden()

    def test_skip_debate_moves_to_the_vote(self):
        self.start()
        self.force(Phase.DAY_DEBATE)
        self.page.click("#debate-skip-btn")
        expect(self.page.locator("#vote-panel")).to_be_visible()
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.DAY_VOTE)

    def test_vote_is_cast_and_marked_on_the_seat(self):
        self.start()
        self.force(Phase.DAY_VOTE)
        target = self.ais()[2]
        self.seat(target).locator(".seat-vote-btn").click()
        expect(self.seat(target).locator(".seat-vote-mark")).to_have_text("Votre vote")
        self.assertTrue(Vote.objects.filter(voter=self.human, target=target).exists())

    def test_vote_history_lists_past_ballots(self):
        self.start()
        ais = self.ais()
        Vote.objects.create(game=self.game, day_number=1, voter=self.human, target=ais[0])
        Vote.objects.create(game=self.game, day_number=1, voter=ais[1], target=ais[0])
        Vote.objects.create(game=self.game, day_number=1, voter=ais[2], target=None)
        self.force(Phase.NIGHT_SEER, day=2)
        history = self.page.locator("#votes-history-list")
        expect(history).to_contain_text("Scrutin · Jour 1")
        expect(history).to_contain_text(f"{ais[0].name} (2)")
        expect(history).to_contain_text("Blanc (1)")
        expect(self.page.locator("#votes-history-empty")).to_be_hidden()


class NightTests(BoardTestCase):
    def test_seer_inspects_and_keeps_her_visions_after_a_refresh(self):
        self.start(role="voyante")
        target = self.ais()[0]
        self.page.click("#seer-open-btn")
        self.page.locator("#seer-targets button", has_text=target.name).click()
        self.page.click("#seer-scrutinize-btn")
        expect(self.page.locator("#seer-reveal-name")).to_have_text(target.name)
        self.page.reload()
        expect(self.page.locator("#seer-history")).to_contain_text(target.name)
        self.assertTrue(
            NightAction.objects.filter(
                actor=self.human, target=target, action_type=NightActionType.SEER_INSPECT
            ).exists()
        )

    def test_wolf_selects_a_prey_then_confirms(self):
        self.start(role="loup")
        self.force(Phase.NIGHT_WOLVES)
        prey = self.ais(role=Role.VILLAGER)[0]
        self.page.locator("#wolf-targets button", has_text=prey.name).click()
        expect(self.page.locator("#wolf-confirm-btn")).to_be_enabled()
        # Choisir n'est pas valider : la nuit des loups reste ouverte.
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLVES)
        self.page.click("#wolf-confirm-btn")
        # Le bouton se désactive dès le clic : on attend la réponse du serveur.
        expect(self.page.locator("#live-toast")).to_contain_text("désigné comme proie")
        self.assertTrue(
            NightAction.objects.filter(actor=self.human, target=prey).exists()
        )

    def test_witch_can_cancel_her_choice_before_validating(self):
        self.start(role="sorciere")
        self.force(Phase.NIGHT_WOLVES)
        victim = self.ais(role=Role.VILLAGER)[0]
        for wolf in self.ais(role=Role.WEREWOLF):
            submit_wolf_target(self.game, wolf, victim)  # la phase passe à la sorcière
        self.game.refresh_from_db()
        self.assertEqual(self.game.phase, Phase.NIGHT_WITCH)
        self.page.reload()

        self.page.click("#witch-life-btn")
        self.page.click("#witch-life-confirm-btn")
        expect(self.page.locator("#witch-reset-btn")).to_be_visible()
        expect(self.page.locator("#witch-done-btn")).to_have_text("Valider ma décision")
        expect(self.page.locator("#witch-life-btn")).to_be_disabled()

        self.page.click("#witch-reset-btn")
        expect(self.page.locator("#witch-reset-btn")).to_be_hidden()
        expect(self.page.locator("#witch-life-btn")).to_be_enabled()
        expect(self.page.locator("#witch-done-btn")).to_have_text("Se rendormir sans rien faire")
        self.assertFalse(NightAction.objects.filter(actor=self.human).exists())

    def test_villager_sleeps_without_action_buttons(self):
        self.start(role="villageois")
        expect(self.page.locator("#night-panel-villageois")).to_be_visible()
        expect(self.page.locator("#chat-input")).to_be_disabled()
