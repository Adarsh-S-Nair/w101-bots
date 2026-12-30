"""Guard the book reads, temporary item-card toggles and return to the world."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
import json
import time

from src import quest_pve as pve
from src.encounters import encounter
from src.enemy_model import EnemyModel
from src.utils import pve_reader as reader, quest_reader
from src.utils.logger import logger
from src.wizard_profiles import data_folder


@dataclass
class Battle:
    spells: dict
    mana: int
    size: int
    wizard: str
    images: dict = None
    model: EnemyModel = None
    enemy: pve.Enemy = None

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


def prepare(game, objective):
    """Run before movement, including a fresh scan after each duel."""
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
    previous = getattr(game, "battle", None)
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
        details = pve.report(setup, stats, fighting)
        details["learning"] = model.summary()
        details["disabled"] = [deck.items[i] for i in setup.disabled]
        _save(path.with_name("quest_battle.json"), dict(details, wizard=wizard.key, seen=int(time.time())))
        if fighting.unresolved:
            raise RuntimeError("Quest spells incomplete")
        if not setup.forecast.safe:
            raise RuntimeError("Quest high risk")
        final = game.frame()
        if reader.starter(final) != deck.disable(setup.disabled):
            raise RuntimeError("Quest deck changed")
        logger.info(f"Quest forecast {details['size']} cards first={details['first']:.4f} "
                    f"second={details['second']:.4f} enemy={fighting.name}")
        battle = Battle(setup.deck.spells(stats), stats.mana, len(setup.deck.names), wizard.key,
                        reader.thumbnails(final, setup.deck), model, fighting)
    if not reader.deck_open(game.frame()):
        raise RuntimeError("Quest deck changed")
    game.tap("p")
    frame = game.frame()
    if reader.deck_open(frame) or quest_reader.objective(quest_reader.caption(frame)) != objective:
        raise RuntimeError("Quest world unavailable")
    if pending_error:
        raise pending_error
    return battle
