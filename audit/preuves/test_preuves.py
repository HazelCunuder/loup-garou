"""Preuves reproductibles du rapport d'audit (jour 1).

Chaque test PASSE tant que le défaut décrit existe : il documente le
comportement constaté, il ne le valide pas. Une fois le défaut corrigé, le
test correspondant échoue et doit être retourné en test de non-régression.

Lancement, depuis le dossier ``loup-garou/`` :

    PYTHONPATH=../audit DATABASE_URL=sqlite:///audit.sqlite3 \
        python manage.py test preuves -v 2

Mesures de tokens : ``pip install mistral-common`` (tokenizer Tekken officiel,
hors ligne) ; sans lui, estimation à 1 token pour 3,5 caractères.
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

from django.db import IntegrityError, connection
from django.test import Client, TestCase, override_settings

from game.ai import orchestrator
from game.ai.decisions import decide
from game.ai.prompts import DecisionType
from game.engine import advance, skip_debate, submit_message
from game.models import Game, Phase, Player, Role
from game.tests.ai.fakes import answer, fake_client
from game.tests.helpers import GameTestCase
from voting.models import Vote

PROJECT_DIR = Path(__file__).resolve().parents[2] / "loup-garou"

try:
    from mistral_common.tokens.tokenizers.mistral import MistralTokenizer

    _TEKKEN = MistralTokenizer.v3(is_tekken=True).instruct_tokenizer.tokenizer

    def count_tokens(text):
        return len(_TEKKEN.encode(text, bos=False, eos=False))
except ImportError:  # pragma: no cover
    def count_tokens(text):
        return round(len(text) / 3.5)


# --------------------------------------------------------------------------- #
#  SEC — configuration                                                        #
# --------------------------------------------------------------------------- #

class SEC01ConfigurationFailOpen(TestCase):
    """Sans variable d'environnement, l'application démarre en DEBUG et accepte tous les hôtes."""

    def test_defaults_without_env(self):
        env = {k: v for k, v in os.environ.items() if k not in ("DEBUG", "ALLOWED_HOSTS", "SECRET_KEY")}
        env["DATABASE_URL"] = "sqlite:///unused.sqlite3"
        code = (
            "import django, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','loupgarou.settings');"
            "from django.conf import settings; print(settings.DEBUG, settings.ALLOWED_HOSTS)"
        )
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=PROJECT_DIR, env=env,
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        print(f"\n[SEC-01] Réglages par défaut sans .env : DEBUG, ALLOWED_HOSTS = {out}")
        self.assertEqual(out, "True ['*']")


class SEC02SessionKeyStoredInClear(TestCase):
    """L'identifiant de session (cookie d'authentification) est recopié en clair dans Game."""

    def test_session_cookie_equals_game_column(self):
        client = Client()
        client.post("/partie/nouvelle", {"name": "Alex"})
        cookie = client.cookies["sessionid"].value
        game = Game.objects.get()
        print(f"\n[SEC-02] cookie sessionid = {cookie[:8]}…  Game.session_key = {game.session_key[:8]}…")
        self.assertEqual(game.session_key, cookie)


# --------------------------------------------------------------------------- #
#  COST — absence de limite globale                                           #
# --------------------------------------------------------------------------- #

class COST01UnlimitedGames(TestCase):
    """Aucune limite de débit : un client crée autant de parties (et de budgets IA) qu'il veut."""

    def test_hundred_games_in_a_row(self):
        statuses = []
        for _ in range(50):
            client = Client()  # nouveau navigateur = nouvelle session
            statuses.append(client.post("/partie/nouvelle", {"name": "Bot"}).status_code)
        same = Client()
        for _ in range(50):
            statuses.append(same.post("/partie/nouvelle", {"name": "Bot"}).status_code)
        print(
            f"\n[COST-01] 100 créations de partie : codes HTTP {sorted(set(statuses))}, "
            f"{Game.objects.count()} parties en base, "
            f"budget IA cumulé théorique = {Game.objects.count()} × 300 000 tokens"
        )
        self.assertEqual(Game.objects.count(), 100)
        self.assertNotIn(429, statuses)


# --------------------------------------------------------------------------- #
#  FUN — règles et fuites d'information                                       #
# --------------------------------------------------------------------------- #

class FUN01DeadHumanCanSkipDebate(GameTestCase):
    """Un joueur humain mort peut encore clore le débat des vivants."""

    def test_dead_human_skips(self):
        self.kill(self.human)
        self.set_phase(Phase.DAY_DEBATE)
        updated = skip_debate(self.game, self.human)
        print(f"\n[FUN-01] humain mort ({not self.human.is_alive=}) → phase {updated.phase}")
        self.assertEqual(updated.phase, Phase.DAY_VOTE)

    def test_dead_human_skips_via_api(self):
        client = Client()
        client.post("/partie/nouvelle", {"name": "Alex"})
        game = Game.objects.get(session_key=client.cookies["sessionid"].value)
        human = game.players.get(is_human=True)
        Player.objects.filter(pk=human.pk).update(is_alive=False, died_on_day=1, death_cause="VOTE")
        Game.objects.filter(pk=game.pk).update(phase=Phase.DAY_DEBATE)
        with override_settings(AI_ORCHESTRATOR=False):
            response = client.post("/api/partie/debat/passer", content_type="application/json")
        print(f"\n[FUN-01] API, humain mort : HTTP {response.status_code} {response.json()}")
        self.assertEqual(response.status_code, 200)


class FUN02SkippedWitchPhaseLeaksPotions(GameTestCase):
    """La phase « Nuit · sorcière » disparaît quand la sorcière (vivante) n'a plus de potion :
    un villageois apprend ainsi une information secrète."""

    human_role = Role.VILLAGER

    def test_phase_sequence_reveals_empty_potions(self):
        Player.objects.filter(pk=self.witch.pk).update(has_life_potion=False, has_death_potion=False)
        self.set_phase(Phase.NIGHT_WOLVES)
        game = advance(self.game, expected_phase=Phase.NIGHT_WOLVES)
        self.witch.refresh_from_db()
        print(
            f"\n[FUN-02] sorcière vivante={self.witch.is_alive}, sans potion : "
            f"NIGHT_WOLVES → {game.phase} (NIGHT_WITCH sautée, visible par le villageois)"
        )
        self.assertTrue(self.witch.is_alive)
        self.assertIn(game.phase, (Phase.DAY_DEBATE, Phase.DAWN, Phase.GAME_OVER))


class FUN03RaceOnVoteGives500(GameTestCase):
    """Deux votes simultanés : le contrôle « déjà voté » n'est pas verrouillé, la contrainte
    unique lève IntegrityError, non traduite en 400 (→ HTTP 500)."""

    def test_integrity_error_escapes_engine(self):
        from game.engine import submit_vote

        self.set_phase(Phase.DAY_VOTE)
        target = next(p for p in self.players if p.pk != self.human.pk)
        Vote.objects.create(game=self.game, day_number=1, voter=self.human, target=target)
        # Simule la seconde requête concurrente : elle a lu « pas encore voté »
        # avant que la première n'écrive.
        with mock.patch("game.engine.actions.Vote.objects.filter") as flt:
            flt.return_value.exists.return_value = False
            with self.assertRaises(IntegrityError):
                submit_vote(self.game, self.human, target)
        print("\n[FUN-03] second vote concurrent → IntegrityError non gérée (HTTP 500)")


# --------------------------------------------------------------------------- #
#  PERF — polling et tokens                                                   #
# --------------------------------------------------------------------------- #

@override_settings(AI_ORCHESTRATOR=False)
class PERF01QueriesPerPoll(TestCase):
    """Mesure de référence (pas un défaut) : requêtes SQL et octets d'un polling."""

    def test_queries(self):
        client = Client()
        client.post("/partie/nouvelle", {"name": "Alex"})
        game = Game.objects.get()
        for i in range(40):  # milieu de partie : une quarantaine de messages
            Game.objects.filter(pk=game.pk).update(phase=Phase.DAY_DEBATE)
            submit_message(game, game.players.get(is_human=True), f"message {i}")

        def count(url):
            seen = []

            def wrapper(execute, sql, params, many, context):
                seen.append(sql)
                return execute(sql, params, many, context)

            with connection.execute_wrapper(wrapper):
                response = client.get(url)
            return seen, response

        full, _ = count("/api/partie/etat")
        last = game.messages.order_by("-id").first().pk
        delta, small = count(f"/api/partie/etat?since={last}")
        big = client.get("/api/partie/etat")
        print(
            f"\n[PERF-01] requêtes SQL par polling : {len(full)} (état complet), "
            f"{len(delta)} (incrémental) ; réponse {len(big.content)} o (complète) / "
            f"{len(small.content)} o (incrémentale)"
        )
        self.assertLess(len(delta), 15)


class PERF02PromptTokens(GameTestCase):
    """Taille des prompts envoyés à Mistral, par type de décision (tokenizer Tekken)."""

    human_role = Role.VILLAGER

    def _measure(self, player, decision_type, payload, **kwargs):
        client, sdk = fake_client(payload)
        decide(self.game, player, decision_type, client=client, **kwargs)
        messages = sdk.calls[-1]["messages"]
        system, user = messages[0]["content"], messages[1]["content"]
        return count_tokens(system), count_tokens(user)

    def test_prompt_sizes(self):
        self.set_phase(Phase.DAY_DEBATE)
        ais = [p for p in self.players if not p.is_human]
        for i in range(12):
            author = self.human if i % 3 == 0 else ais[i % len(ais)]
            submit_message(
                self.game, author,
                f"Je trouve que {ais[(i + 1) % len(ais)].name} est bien silencieux ce matin, non ?",
            )
        speaker = next(p for p in ais if p.role == Role.VILLAGER)
        target = next(p for p in ais if p.pk != speaker.pk).name
        rows = {
            "DAY_CHAT": self._measure(speaker, DecisionType.DAY_CHAT, answer("parler", target, "Je doute.")),
        }
        self.set_phase(Phase.DAY_VOTE)
        rows["DAY_VOTE"] = self._measure(speaker, DecisionType.DAY_VOTE, answer("voter", target, "Lui."))
        self.set_phase(Phase.NIGHT_SEER)
        rows["SEER_INSPECT"] = self._measure(self.seer, DecisionType.SEER_INSPECT, answer("sonder", target))
        self.set_phase(Phase.NIGHT_WITCH)
        rows["WITCH_DECISION"] = self._measure(self.witch, DecisionType.WITCH_DECISION, answer("rien"))
        self.set_phase(Phase.NIGHT_WOLVES)
        prey = next(p for p in self.non_wolves if p.pk != self.wolves[0].pk).name
        rows["WOLF_TARGET"] = self._measure(
            self.wolves[0], DecisionType.WOLF_TARGET, answer("devorer", prey, "On y va.")
        )

        print("\n[PERF-02] tokens d'entrée par appel (système / contexte / total) :")
        for name, (system, user) in rows.items():
            print(f"  {name:<15} {system:>5} / {user:>5} / {system + user:>5}  ({system / (system + user):.0%} fixe)")
        mean = sum(s + u for s, u in rows.values()) / len(rows)
        print(f"  moyenne : {mean:.0f} tokens d'entrée par appel")
        self.assertGreater(mean, 0)


class PERF03GlobalCallSemaphore(TestCase):
    """Le sémaphore d'appels IA est global au serveur : 2 appels à la fois, toutes parties confondues."""

    def test_calls_are_serialised_across_games(self):
        orchestrator._call_slots = None
        with override_settings(AI_MAX_CONCURRENT_CALLS=2, AI_RUN_INLINE=False), \
                mock.patch.object(orchestrator, "decide", side_effect=lambda *a, **k: time.sleep(0.5)):
            started = time.monotonic()
            threads = [
                threading.Thread(target=orchestrator._decide, args=(None, None, None)) for _ in range(10)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            elapsed = time.monotonic() - started
        orchestrator._call_slots = None
        print(
            f"\n[PERF-03] 10 appels IA de 0,5 s issus de 10 parties différentes : {elapsed:.1f} s "
            "(≈ 10 × 0,5 / 2) — la latence croît linéairement avec le nombre de joueurs connectés"
        )
        self.assertGreater(elapsed, 2.4)


@override_settings(AI_ORCHESTRATOR=False)
class PERF04PageWeight(TestCase):
    """Mesure de la page de jeu : HTML rendu + Tailwind « Play » compilé dans le navigateur."""

    def test_weight(self):
        client = Client()
        client.post("/partie/nouvelle", {"name": "Alex"})
        html = client.get("/").content
        tailwind = (PROJECT_DIR / "static" / "vendor" / "tailwind-play.js").stat().st_size
        live = (PROJECT_DIR / "static" / "game" / "live.js").stat().st_size
        print(
            f"\n[PERF-04] HTML du plateau : {len(html) / 1024:.0f} Ko ; "
            f"tailwind-play.js : {tailwind / 1024:.0f} Ko ; live.js : {live / 1024:.0f} Ko"
        )
        self.assertGreater(tailwind, 300_000)


# --------------------------------------------------------------------------- #
#  RGPD — mentions                                                            #
# --------------------------------------------------------------------------- #

class RGPD01IncompleteNotice(TestCase):
    """Avec la configuration par défaut, la page Confidentialité n'offre aucun contact
    pour exercer ses droits, et le site n'a pas de mentions légales."""

    def test_defaults(self):
        html = Client().get("/confidentialite").content.decode()
        legal = Client().get("/mentions-legales").status_code
        print(
            f"\n[RGPD-01] lien mailto présent : {'mailto:' in html} ; "
            f"/mentions-legales → HTTP {legal}"
        )
        self.assertNotIn("mailto:", html)
        self.assertEqual(legal, 404)
