"""Orchestrateur des tours IA : fait parler, voter et agir les agents.

``schedule(game)`` est appelé à chaque polling (``tick``) et après chaque
action humaine. Il regarde la phase en cours et lance, en arrière-plan, le
travail des IA qui n'a pas encore été fait :

- NIGHT_SEER / NIGHT_WITCH : la voyante ou la sorcière IA décide ;
- NIGHT_WOLVES : deux loups IA → le premier choisit, le second s'aligne ;
  loup humain → son compère IA propose une cible dans le canal secret,
  répond à chacun de ses messages, et s'aligne sur son choix (moteur) ;
- toute la journée (aube, débat, vote, résultat) : 1 à 2 IA répondent à
  chaque message du joueur, les joueurs qu'il nomme d'abord ;
- DAY_DEBATE : en plus, salves spontanées de 1 à 2 IA (celles qui ont le
  moins parlé d'abord) ;
- DAY_VOTE : chaque IA vote.

Toutes les écritures passent par les actions validées du moteur : si la phase
a changé entre-temps, l'action est refusée et simplement ignorée. Comme l'état
est en base, un redémarrage du serveur reprend au polling suivant.
"""

import logging
import random
import threading
import time
from contextlib import contextmanager

from datetime import timedelta

from django.conf import settings
from django.db import connections
from django.db.models import Count, Q
from django.utils import timezone

from game.engine import (
    InvalidAction,
    PhaseConflict,
    advance,
    pending_actors,
    submit_message,
    submit_seer_inspection,
    submit_vote,
    submit_witch_decision,
    submit_wolf_target,
)
from game.models import Channel, Game, Message, MessageKind, Phase, Role

from .decisions import decide, over_budget
from .prompts import DecisionType

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_running = set()  # tâches en cours, par clé
_done = set()  # tâches terminées, pour ne jamais les rejouer dans la même phase
_versions = {}  # id de partie → dernière version vue, pour oublier les phases passées
_typing = {}  # id de partie → {id de joueur: nom} des IA qui rédigent un message public
_call_slots = None
_last_call_at = [0.0]


# --------------------------------------------------------------------------- #
#  Réglages                                                                   #
# --------------------------------------------------------------------------- #

def _setting(name, default):
    return getattr(settings, name, default)


def _slots():
    global _call_slots
    if _call_slots is None:
        _call_slots = threading.BoundedSemaphore(_setting("AI_MAX_CONCURRENT_CALLS", 2))
    return _call_slots


def _pause(seconds):
    if seconds > 0 and not _setting("AI_RUN_INLINE", False):
        time.sleep(seconds)


MIN_CALL_INTERVAL = 0.25  # secondes entre deux départs d'appel Mistral


def _decide(game, player, decision_type, **kwargs):
    """Décision IA sous limite de débit : peu d'appels simultanés, légèrement espacés."""
    with _slots():
        if not _setting("AI_RUN_INLINE", False):
            with _lock:
                now = time.monotonic()
                start = max(now, _last_call_at[0] + MIN_CALL_INTERVAL)
                _last_call_at[0] = start
            _pause(start - now)
        return decide(game, player, decision_type, **kwargs)


# --------------------------------------------------------------------------- #
#  Lancement des tâches                                                       #
# --------------------------------------------------------------------------- #

def _launch(key, job, game_id):
    """Lance ``job`` une seule fois par clé ; renvoie False s'il tourne ou a tourné."""
    with _lock:
        if key in _running or key in _done:
            return False
        _running.add(key)

    def run():
        try:
            job(game_id)
        except Exception:
            logger.exception("Tâche IA %s en échec", key)
        finally:
            with _lock:
                _running.discard(key)
                _done.add(key)
        try:
            # Enchaîne : la phase a pu avancer et attendre d'autres IA.
            # La partie a pu être effacée entre-temps (droit à l'effacement).
            game = Game.objects.filter(pk=game_id).first()
            if game is not None:
                schedule(game)
        except Exception:
            logger.exception("Relance de l'orchestrateur impossible après %s", key)
        finally:
            if not _setting("AI_RUN_INLINE", False):
                connections.close_all()  # connexion propre au thread

    if _setting("AI_RUN_INLINE", False):
        run()
    else:
        threading.Thread(target=run, name=f"ia-{key}", daemon=True).start()
    return True


def _is_running(prefix):
    with _lock:
        return any(key.startswith(prefix) for key in _running)


def reset():
    """Oublie les tâches mémorisées (tests)."""
    with _lock:
        _running.clear()
        _done.clear()
        _versions.clear()
        _typing.clear()
        _last_call_at[0] = 0.0


def _phase_key(game, name):
    return f"{game.pk}:{game.version}:{name}"


def _still(game_id, version):
    """Relit la partie ; None si elle a changé de phase ou a été effacée entre-temps."""
    game = Game.objects.filter(pk=game_id).first()
    if game is None or game.version != version or game.is_finished:
        return None
    return game


def _forget_old_tasks(game):
    """Élague le registre ``_done`` : il ne doit pas grossir sans fin sur un serveur
    qui tourne longtemps.

    Au changement de phase, les tâches de la phase passée sont oubliées (leur
    clé contient la version, elles ne pourraient plus être relancées). Les
    réponses au joueur (sans version dans la clé) restent jusqu'à la fin de
    la partie, où tout est oublié.
    """
    prefix = f"{game.pk}:"
    with _lock:
        if game.is_finished:
            _versions.pop(game.pk, None)
            _done.difference_update([key for key in _done if key.startswith(prefix)])
            return
        if _versions.get(game.pk) == game.version:
            return
        _versions[game.pk] = game.version

        def stale(key):
            version = key[len(prefix):].split(":", 1)[0]
            return version.isdigit() and int(version) != game.version

        _done.difference_update([key for key in _done if key.startswith(prefix) and stale(key)])


def schedule(game):
    """Lance le travail IA de la phase en cours qui n'a pas encore été fait."""
    if not _setting("AI_ORCHESTRATOR", True):
        return
    game.refresh_from_db()
    _forget_old_tasks(game)
    if game.is_finished:
        return
    planner = PLANNERS.get(game.phase)
    if planner:
        planner(game)


# --------------------------------------------------------------------------- #
#  Nuit                                                                       #
# --------------------------------------------------------------------------- #

def _pending_ai(game):
    return [p for p in pending_actors(game) if not p.is_human]


def _plan_seer(game):
    if _pending_ai(game):
        _launch(_phase_key(game, "seer"), _seer_job(game.version), game.pk)


def _seer_job(version):
    def job(game_id):
        game = _still(game_id, version)
        for seer in _pending_ai(game) if game else []:
            decision = _decide(game, seer, DecisionType.SEER_INSPECT)
            _safely(submit_seer_inspection, game, seer, decision.target_id)
    return job


def _plan_witch(game):
    if _pending_ai(game):
        _launch(_phase_key(game, "witch"), _witch_job(game.version), game.pk)


def _witch_job(version):
    def job(game_id):
        game = _still(game_id, version)
        for witch in _pending_ai(game) if game else []:
            decision = _decide(game, witch, DecisionType.WITCH_DECISION)
            _safely(
                submit_witch_decision, game, witch,
                heal=decision.heal, kill_target=decision.kill_target_id,
            )
    return job


def _plan_wolves(game):
    wolves = list(game.players.filter(role=Role.WEREWOLF, is_alive=True))
    ai_wolves = [w for w in wolves if not w.is_human]
    if not ai_wolves:
        return
    human_wolf = next((w for w in wolves if w.is_human), None)
    if human_wolf is None:
        if _pending_ai(game):
            _launch(_phase_key(game, "wolves"), _wolves_job(game.version), game.pk)
        return

    # Loup humain : proposition d'ouverture, puis une réponse par message humain.
    _launch(_phase_key(game, "wolf-proposal"), _wolf_talk_job(game.version), game.pk)
    last = (
        game.messages.filter(channel=Channel.WOLVES, author=human_wolf, day_number=game.day_number)
        .order_by("-id")
        .first()
    )
    if last and not _is_running(f"{game.pk}:{game.version}:wolf-"):
        _launch(_phase_key(game, f"wolf-reply-{last.pk}"), _wolf_talk_job(game.version), game.pk)


def _wolves_job(version):
    """Deux loups IA : le premier décide, les autres s'alignent (pas d'appel en plus)."""
    def job(game_id):
        game = _still(game_id, version)
        pending = _pending_ai(game) if game else []
        if not pending:
            return
        leader = pending[0]
        decision = _decide(game, leader, DecisionType.WOLF_TARGET)
        if decision.message:
            _safely(submit_message, game, leader, decision.message, Channel.WOLVES)
        for wolf in pending:
            _safely(submit_wolf_target, game, wolf, decision.target_id)
    return job


def _wolf_talk_job(version):
    """Compère IA d'un loup humain : parle dans le canal secret et propose une cible."""
    def job(game_id):
        game = _still(game_id, version)
        if game is None:
            return
        partner = game.players.filter(role=Role.WEREWOLF, is_alive=True, is_human=False).first()
        if partner is None:
            return
        with _writing(game, partner, Channel.WOLVES):
            decision = _decide(game, partner, DecisionType.WOLF_TARGET)
            if decision.message:
                _safely(submit_message, game, partner, decision.message, Channel.WOLVES)
        # Proposition retenue si l'humain ne choisit pas. S'il a déjà choisi,
        # le moteur a aligné le compère et la phase a avancé : rien à faire.
        if _still(game_id, version):
            _safely(submit_wolf_target, game, partner, decision.target_id)
    return job


# --------------------------------------------------------------------------- #
#  Jour                                                                       #
# --------------------------------------------------------------------------- #

def _debate_messages(game):
    return Message.objects.filter(
        game=game,
        kind=MessageKind.CHAT,
        channel=Channel.PUBLIC,
        day_number=game.day_number,
    )


def typing(game, channel=Channel.PUBLIC):
    """Noms des IA en train de rédiger un message dans ``channel`` (indicateur « … écrit »)."""
    with _lock:
        writers = _typing.get(game.pk, {}).values()
        return sorted(name for name, where in writers if where == channel)


def typing_for(game, viewer):
    """IA qui rédigent un message que ``viewer`` verra, sans fuite de rôle.

    Le jour, la place publique ; la nuit des loups, le canal secret, visible
    des seuls loups (un villageois ne doit pas apprendre qui parle la nuit).
    """
    if game.is_finished:
        return []
    if game.phase in REPLY_PHASES:
        return typing(game, Channel.PUBLIC)
    if game.phase == Phase.NIGHT_WOLVES and viewer.role == Role.WEREWOLF:
        return typing(game, Channel.WOLVES)
    return []


def typing_status(game, viewer):
    """Vrai si une IA rédige un message visible par ``viewer``."""
    return bool(typing_for(game, viewer))


@contextmanager
def _writing(game, player, channel=Channel.PUBLIC):
    """« Nom écrit… » s'affiche le temps de la décision, jusqu'au message (ou à l'échec)."""
    with _lock:
        _typing.setdefault(game.pk, {})[player.pk] = (player.name, channel)
    try:
        yield
    finally:
        with _lock:
            writers = _typing.get(game.pk, {})
            writers.pop(player.pk, None)
            if not writers:
                _typing.pop(game.pk, None)


def pick_speakers(game, count, text="", rng=random):
    """IA vivantes qui prennent la parole : celles nommées dans ``text`` d'abord,
    puis celles qui ont le moins parlé aujourd'hui (toutes si ``count`` est None)."""
    spoken = dict(
        _debate_messages(game).values_list("author").annotate(n=Count("id")).values_list("author", "n")
    )
    candidates = list(game.players.filter(is_alive=True, is_human=False))
    rng.shuffle(candidates)
    named = [p for p in candidates if text and p.name.casefold() in text.casefold()]
    others = sorted((p for p in candidates if p not in named), key=lambda p: spoken.get(p.pk, 0))
    return (named + others)[:count]


# Phases où la place publique est ouverte : le joueur peut y parler, les IA
# lui répondent (le chat reste ouvert jusqu'au résultat du vote).
REPLY_PHASES = (Phase.DAWN, Phase.DAY_DEBATE, Phase.DAY_VOTE, Phase.VOTE_RESULT)


def _still_day(game_id, day):
    """Relit la partie ; None si la journée ``day`` est finie (nuit, fin de partie) ou la partie effacée."""
    game = Game.objects.filter(pk=game_id).first()
    if game is None or game.is_finished or game.day_number != day or game.phase not in REPLY_PHASES:
        return None
    return game


# Une réservation plus ancienne est celle d'un processus mort en cours de
# réponse : un autre peut la reprendre.
REPLY_CLAIM_TIMEOUT = timedelta(seconds=60)


def _claim_reply(message_id):
    """Réserve en base le droit de répondre au message ; False si un autre processus l'a déjà."""
    now = timezone.now()
    free = Q(reply_claimed_at__isnull=True) | Q(reply_claimed_at__lt=now - REPLY_CLAIM_TIMEOUT)
    return Message.objects.filter(free, pk=message_id).update(reply_claimed_at=now) == 1


def _plan_reply(game):
    """Répond au dernier message du joueur de la journée, s'il n'a pas encore de réponse.

    Renvoie True si une réponse est en cours dans ce processus. Une seule
    réponse à la fois : à la fin, ``schedule`` est relancé et répond au
    message suivant s'il y en a eu un. La clé ne dépend pas de la phase : un
    message envoyé juste avant le vote obtient sa réponse pendant le vote.

    Pas de réponse en double : le message est réservé en base avant l'appel
    Mistral (``reply_claimed_at``, contre un autre processus qui répondrait en
    même temps), et les réponses y sont rattachées (``in_reply_to``, contre un
    redémarrage).
    """
    prefix = f"{game.pk}:reply-"
    if _is_running(prefix):
        return True
    last_human = (
        _debate_messages(game).filter(author__is_human=True).select_related("author")
        .order_by("-id").first()
    )
    # Pas de réponse à un joueur éliminé entre-temps (par le vote du jour).
    if last_human is None or not last_human.author.is_alive or last_human.replies.exists():
        return False
    return _launch(f"{prefix}{last_human.pk}", _reply_job(game.day_number, last_human.pk), game.pk)


def _reply_job(day, message_id):
    """1 à 2 IA répondent au message du joueur ; les joueurs nommés d'abord.

    Une IA éliminée pendant la réponse (vote) est remplacée par la suivante.
    """
    def job(game_id):
        game = _still_day(game_id, day)
        reply_to = Message.objects.select_related("author").filter(pk=message_id).first()
        if game is None or reply_to is None or not _claim_reply(message_id):
            return
        wanted = random.choice((1, 2))
        answered = calls = 0
        for speaker in pick_speakers(game, None, reply_to.content):
            # Une tentative de plus que voulu, au plus : pas d'appels en rafale
            # si les publications échouent.
            if answered >= wanted or calls > wanted:
                return
            game = _still_day(game_id, day)
            if game is None:
                return
            if not game.players.filter(pk=speaker.pk, is_alive=True).exists():
                continue
            if calls:
                _pause(_setting("AI_PACING", 0.8))
            calls += 1
            with _writing(game, speaker):
                decision = _decide(game, speaker, DecisionType.DAY_CHAT, reply_to=reply_to)
                posted = _safely(submit_message, game, speaker, decision.message, in_reply_to=reply_to)
            if posted:
                answered += 1
    return job


SALVO_RETRY_SECONDS = 20


def _plan_debate(game):
    # Répondre au joueur passe avant les prises de parole spontanées.
    if _plan_reply(game) or _is_running(f"{game.pk}:{game.version}:debate"):
        return
    if over_budget(game):
        return  # budget épuisé : les IA ne parlent plus que pour répondre
    messages = _debate_messages(game)
    phase_messages = messages.filter(phase=Phase.DAY_DEBATE)
    # Seules les prises de parole spontanées comptent : les réponses au
    # joueur ne doivent pas épuiser la discussion entre IA.
    spontaneous = phase_messages.filter(author__is_human=False, in_reply_to__isnull=True).count()
    max_messages = _setting("AI_DEBATE_MAX_MESSAGES", 8)
    if spontaneous >= max_messages:
        # Si le joueur humain est mort, personne n'attend plus sa prise de parole :
        # on passe directement au vote une fois le débat IA achevé.
        if max_messages > 0 and not game.players.filter(is_human=True, is_alive=True).exists():
            try:
                advance(game, expected_phase=Phase.DAY_DEBATE)
            except PhaseConflict:
                pass
        return
    last = game.messages.filter(day_number=game.day_number).order_by("-id").first()
    gap = _setting("AI_DEBATE_GAP", 4.0)
    if last and (time.time() - last.created_at.timestamp()) < gap:
        return
    # Le créneau de temps dans la clé : une salve qui échoue sans rien écrire
    # (erreur de base passagère…) est retentée au créneau suivant au lieu de
    # figer le débat jusqu'à la fin de la phase.
    slot = int(time.time() // SALVO_RETRY_SECONDS)
    _launch(_phase_key(game, f"debate-salvo-{spontaneous}-{slot}"), _debate_job(game.version), game.pk)


def _debate_job(version):
    """Salve spontanée de 1 à 2 répliques (celles qui ont le moins parlé d'abord)."""
    def job(game_id):
        game = _still(game_id, version)
        if game is None:
            return
        speakers = pick_speakers(game, random.choice((1, 2)))
        for i, speaker in enumerate(speakers):
            if i:
                _pause(_setting("AI_PACING", 0.8))
            game = _still(game_id, version)
            if game is None:
                return
            with _writing(game, speaker):
                decision = _decide(game, speaker, DecisionType.DAY_CHAT)
                _safely(submit_message, game, speaker, decision.message)
    return job


def _plan_vote(game):
    _plan_reply(game)  # le chat reste ouvert pendant le vote
    if _pending_ai(game):
        _launch(_phase_key(game, "votes"), _vote_job(game.version), game.pk)


def _vote_job(version):
    def job(game_id):
        game = _still(game_id, version)
        for voter in _pending_ai(game) if game else []:
            game = _still(game_id, version)
            if game is None:
                return
            decision = _decide(game, voter, DecisionType.DAY_VOTE)
            _safely(submit_vote, game, voter, decision.target_id)
    return job


def _safely(action, *args, **kwargs):
    """Applique une action IA ; un refus (phase déjà passée…) est simplement ignoré."""
    try:
        return action(*args, **kwargs)
    except InvalidAction as error:
        logger.info("Action IA ignorée (%s) : %s", action.__name__, error)
        return None


PLANNERS = {
    Phase.NIGHT_SEER: _plan_seer,
    Phase.NIGHT_WOLVES: _plan_wolves,
    Phase.NIGHT_WITCH: _plan_witch,
    Phase.DAWN: _plan_reply,
    Phase.DAY_DEBATE: _plan_debate,
    Phase.DAY_VOTE: _plan_vote,
    Phase.VOTE_RESULT: _plan_reply,
}

__all__ = ["pick_speakers", "reset", "schedule", "typing", "typing_for", "typing_status"]
