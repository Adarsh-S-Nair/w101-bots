"""Guard the book reads, temporary item-card toggles and return to the world."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
import json
import os
import time

from src import quest_pve as pve
from src.encounters import encounter
from src.enemy_catalog import token
from src.enemy_model import EnemyModel
from src.utils import combat_reader, pve_reader as reader, quest_reader
from src.utils.logger import logger
from src.wizard_profiles import EXPECTED_ENV, data_folder


@dataclass
class Battle:
    spells: dict
    mana: int
    size: int
    wizard: str
    images: dict = None
    model: EnemyModel = None
    enemy: pve.Enemy = None
    deck: pve.Deck = None
    stats: pve.Stats = None
    disabled: tuple = ()
    verified_at: float = 0
    exit_health: int = None
    require_counter: bool = False
    intended: pve.Enemy = None

    def matches(self, enemy):
        return self.reusable() and self.enemy == replace(enemy, pips=self.enemy.pips)

    def surprise(self):
        # Already in combat. Start a fresh observation history for this
        # duel, without carrying a pending damage delta over the boundary.
        model = EnemyModel(data_folder(), self.wizard, self.enemy, self.enemy.zone, self.stats)
        return replace(self, model=model, exit_health=None, require_counter=True)

    def reusable(self):
        return (self.deck is not None and self.stats is not None and self.mana > 0
                and self.wizard == os.getenv(EXPECTED_ENV, self.wizard)
                and 0 <= time.monotonic() - self.verified_at < 180)

    def observe(self, health):
        if self.model and self.model.pending:
            loss = self.model.observe(health)
            # Keep the last forecast intact and refresh only the evidence
            # for the next fight, including the last round of a one-shot win.
            report = last_report(self.wizard)
            if report:
                report["learning"] = self.model.summary()
                try:
                    _save(data_folder() / "quest_battle.json", report)
                except OSError:
                    logger.warning("Quest battle report unavailable")
            if loss:
                logger.info("Quest learned enemy hit")


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    temp.replace(path)


def last_report(key):
    try:
        data = json.loads((data_folder() / "quest_battle.json").read_text(encoding="utf-8"))
        if data.get("wizard") == key and isinstance(data.get("cards"), list):
            return data
    except (OSError, ValueError, AttributeError):
        return None


def _clear_hover(game, slot):
    game.move((game.area[0]+reader.COLUMNS[slot], game.area[1]+1200), seconds=.045)
    game.wait(.055)


def _scan(game, deck):
    # Only the main thread moves the pointer and captures frames. Read the
    # previous tooltip while the game is displaying the next one.
    pending = []
    left, top = game.area[:2]
    with ThreadPoolExecutor(max_workers=1) as pool:
        for i, name in enumerate(deck.items):
            if not name:
                continue
            game.move((left+reader.COLUMNS[i], top+1080), seconds=.05)
            game.wait(.085)
            pending.append((i, name, pool.submit(reader.tooltip, game.frame(), i, name)))
        if pending:
            _clear_hover(game, pending[-1][0])
        variants = []
        for _, name, future in pending:
            reading = future.result()
            if name == "Heartbeat":
                if reading and reading != (90, 245):
                    raise RuntimeError("Quest deck unverified")
            elif reading:
                variants.append(reading)
    if reader.starter(game.frame()) != deck:
        raise RuntimeError("Quest deck changed")
    return replace(deck, variants=tuple(variants))


def _toggle(game, before, after, i):
    point = reader.COLUMNS[i], 1080
    game.combat_click(point, lambda frame: reader.starter(frame) == before, deck=True)
    # A click can take several frames to appear. Never repeat it blindly.
    unchanged = 0
    for attempt in range(8):
        if attempt == 2:
            _clear_hover(game, i)
        game.wait(.045 if attempt < 3 else .09)
        current = reader.starter(game.frame())
        if current == after:
            return True
        if current is not None and current != before:
            break
        unchanged = unchanged + 1 if current == before else 0
    else:
        if unchanged >= 3:
            logger.info(f"Quest item unchanged slot={i+1}")
            return False
    logger.info(f"Quest item verification failed slot={i+1}")
    raise RuntimeError("Quest deck changed")


def _apply(game, path, key, deck, slots):
    # The scan ends on the right. Sweep back once, saving intent before
    # each click for recovery if the process is interrupted.
    ordered = tuple(sorted(slots, reverse=True))
    for n, i in enumerate(ordered):
        applied = ordered[:n]
        attempted = ordered[:n+1]
        _save(path, dict(wizard=key, original=asdict(deck), slots=attempted))
        if not _toggle(game, deck.disable(applied), deck.disable(attempted), i):
            # Only accept a missed click if the entire prior deck is stable.
            # Replan with those exact cards before allowing movement.
            if applied:
                _save(path, dict(wizard=key, original=asdict(deck), slots=applied))
            else:
                path.unlink()
            return applied
    _clear_hover(game, ordered[-1])
    return ordered


def _recover(game, path, key, current, restore):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        original = pve.Deck(tuple(data["original"]["trained"]), tuple(data["original"]["items"]))
        slots = data["slots"]
        if (key != data["wizard"] or not slots or len(original.items) != 8 or
                any(type(i) != int or not 0 <= i < 8 or original.items[i] != reader.ICONS[i][0]
                    for i in slots) or len(set(slots)) != len(slots)):
            raise ValueError
    except (KeyError, TypeError, ValueError, OSError):
        raise RuntimeError("Quest deck changed") from None
    if current == original:
        path.unlink()
        return
    if current == original.disable(slots) and not restore:
        return
    if current == original.disable(slots[:-1]):
        slots.pop()
    elif current != original.disable(slots):
        raise RuntimeError("Quest deck changed")
    while slots:
        _save(path, dict(wizard=key, original=asdict(original), slots=slots))
        i = slots.pop()
        after = original.disable(slots)
        if not _toggle(game, current, after, i):
            raise RuntimeError("Quest deck changed")
        current = after
        if not slots:
            _clear_hover(game, i)
    path.unlink()


def _report(path, key, setup, stats, enemy, model, disabled):
    details = pve.report(setup, stats, enemy)
    details["learning"] = model.summary()
    details["disabled"] = list(disabled)
    _save(path.with_name("quest_battle.json"), dict(details, wizard=key, seen=int(time.time())))
    if enemy.unresolved:
        raise RuntimeError("Quest spells incomplete")
    if not setup.forecast.safe:
        raise RuntimeError("Quest high risk")
    logger.info(f"Quest forecast {details['size']} cards first={details['first']:.4f} "
                f"second={details['second']:.4f} enemy={enemy.name}")


def intercept(battle, frame):
    """An unexpected solo pull can only replace an unstarted encounter."""
    if (not battle.reusable() or not battle.model or battle.model.rounds or battle.intended
            or not battle.enemy.zone or not combat_reader.choosing(frame)):
        return None
    name = combat_reader.opponent_name(frame)
    if not name or name == token(battle.enemy.name):
        return None
    enemy = encounter(f"defeat{name}in{battle.enemy.zone}")
    if (not enemy or token(enemy.name) != name or enemy.zone != battle.enemy.zone
            or enemy.unresolved or not combat_reader.opponent(frame, enemy)):
        return None
    health = combat_reader.world_health(frame)
    if not health or health > battle.stats.health:
        return None
    logger.info("Quest unexpected battle")
    redirected = replace(battle, intended=battle.enemy, enemy=enemy, exit_health=health)
    return _repeat(data_folder() / "quest_toggles.json", redirected, enemy)


def _repeat(path, battle, enemy):
    # Reuse only the setup. New HP, spent mana and the last observed outcome
    # all affect whether the next pull is safe.
    if not battle.matches(enemy) or not battle.exit_health or battle.exit_health > battle.stats.health:
        return None
    logger.info("Quest rechecking forecast")
    stats = replace(battle.stats, health=battle.exit_health, mana=battle.mana)
    model = EnemyModel(path.parent, battle.wizard, enemy, enemy.zone, stats)
    enemy = replace(enemy, pips=max(model.openings()))
    setup = pve.plan(battle.deck, stats, enemy, allow_changes=False, model=model)
    _report(path, battle.wizard, setup, stats, enemy, model, battle.disabled)
    return replace(battle, enemy=enemy, model=model, exit_health=None, require_counter=True)


def prepare(game, objective, *, at_npc=False):
    """Verify new encounters in the book. Keep temporary cards until the NPC."""
    path = data_folder() / "quest_toggles.json"
    # Restore a previous temporary deck even when the next objective is unsupported.
    pending_error = None
    try:
        fighting = encounter(objective, required=True)
    except RuntimeError as exc:
        if not path.exists():
            raise
        pending_error = exc
        fighting = None
    recent = getattr(game, "recent_battle", None)
    if recent and not at_npc and objective.startswith("talkto"):
        return None
    game.recent_battle = None
    previous = getattr(game, "battle", None)
    if (not recent and fighting and previous and previous.matches(fighting)
            and previous.model and not previous.model.rounds):
        # The helper can disappear and return while travelling to the
        # same patrol. No cast or resource change has occurred yet.
        logger.info("Quest continuing prepared hunt")
        return replace(previous, require_counter=True)
    if recent and fighting and recent is previous:
        if recent.intended:
            recent = replace(recent, enemy=recent.intended, intended=None)
        repeated = _repeat(path, recent, fighting)
        if repeated:
            return repeated
    if not fighting and not path.exists():
        return None
    logger.info("Quest checking setup")
    if quest_reader.objective(quest_reader.caption(game.frame())) != objective:
        raise RuntimeError("Quest objective unreadable")
    game.tap("c")
    book = game.frame()
    result = reader.character(book)
    if not result:
        raise RuntimeError("Quest stats unverified")
    wizard, stats = result
    previous = getattr(game, "battle", None) or recent
    if previous and previous.wizard != wizard.key:
        raise RuntimeError("Quest stats unverified")
    if getattr(game, "report_book", None):
        game.report_book(book, wizard)
    game.tap("c")
    world = game.frame()
    if reader.book_open(world) or quest_reader.objective(quest_reader.caption(world)) != objective:
        raise RuntimeError("Quest world unavailable")
    game.tap("p")
    deck = reader.starter(game.frame())
    if not deck:
        raise RuntimeError("Quest deck unverified")
    if path.exists():
        logger.info("Quest checking toggles")
        _recover(game, path, wizard.key, deck, not fighting)
        deck = reader.starter(game.frame())
        if not deck:
            raise RuntimeError("Quest deck unverified")

    battle = None
    if fighting:
        scanned = _scan(game, deck)
        model = EnemyModel(path.parent, wizard.key, fighting, fighting.zone, stats)
        # Stress the highest verified opening. The learned forecast samples
        # all observed openings while retaining the cold-start prior.
        fighting = replace(fighting, pips=max(model.openings()))
        setup = pve.plan(scanned, stats, fighting, allow_changes=not path.exists(), model=model)
        if setup.disabled:
            logger.info("Quest tuning deck")
            applied = _apply(game, path, wizard.key, deck, setup.disabled)
            if len(applied) != len(setup.disabled):
                actual = pve.plan(scanned.disable(applied), stats, fighting, allow_changes=False, model=model)
                setup = replace(actual, before=setup.before, disabled=applied)
        disabled = tuple(deck.items[i] for i in setup.disabled)
        _report(path, wizard.key, setup, stats, fighting, model, disabled)
        final = game.frame()
        if reader.starter(final) != deck.disable(setup.disabled):
            raise RuntimeError("Quest deck changed")
        battle = Battle(setup.deck.spells(stats), stats.mana, len(setup.deck.names), wizard.key,
                        reader.thumbnails(final, setup.deck), model, fighting, deck=setup.deck,
                        stats=stats, disabled=disabled, verified_at=time.monotonic())
    if not reader.deck_open(game.frame()):
        raise RuntimeError("Quest deck changed")
    game.tap("p")
    frame = game.frame()
    if reader.deck_open(frame) or quest_reader.objective(quest_reader.caption(frame)) != objective:
        raise RuntimeError("Quest world unavailable")
    if pending_error:
        raise pending_error
    return battle
