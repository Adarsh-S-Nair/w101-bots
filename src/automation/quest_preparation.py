"""Guard the book reads, temporary item-card toggles and return to the world."""
from dataclasses import asdict, dataclass, replace
import json
import re
import time

from src import quest_pve as pve
from src.utils import pve_reader as reader, quest_reader
from src.utils.logger import logger
from src.wizard_profiles import data_folder


SOULS = re.compile(r"defeatlostsoulinunicornway[01]of2")


@dataclass
class Battle:
    spells: dict
    mana: int
    size: int
    wizard: str
    images: dict = None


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


def _scan(game, deck):
    variants = []
    left, top = game.area[:2]
    for i, name in enumerate(deck.items):
        if not name:
            continue
        game.move((left+reader.COLUMNS[i], top+1080), seconds=.12)
        game.wait(.22)
        reading = reader.tooltip(game.frame(), i, name)
        if name == "Heartbeat":
            if reading and reading != (90, 245):
                raise RuntimeError("Quest deck unverified")
        elif reading:
            variants.append(reading)
    game.move((left+1720, top+310), seconds=.15)
    game.wait(.2)
    if reader.starter(game.frame()) != deck:
        raise RuntimeError("Quest deck changed")
    return replace(deck, variants=tuple(variants))


def _toggle(game, before, after, i):
    point = reader.COLUMNS[i], 1080
    game.combat_click(point, lambda frame: reader.starter(frame) == before)
    game.wait(.25)
    if reader.starter(game.frame()) != after:
        raise RuntimeError("Quest deck changed")


def _apply(game, path, key, deck, slots):
    # Write intent before each click. If stopped mid-click, recovery accepts
    # only the exact before or after state of that particular transition.
    for n, i in enumerate(slots):
        _save(path, dict(wizard=key, original=asdict(deck), slots=slots[:n+1]))
        _toggle(game, deck.disable(slots[:n]), deck.disable(slots[:n+1]), i)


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
        _toggle(game, current, after, i)
        current = after
    path.unlink()


def prepare(game, objective):
    """Run before movement, including a fresh scan after each duel."""
    fighting = SOULS.fullmatch(objective)
    path = data_folder() / "quest_toggles.json"
    if not fighting and not path.exists():
        return None
    logger.info("Quest checking setup")
    if quest_reader.objective(quest_reader.caption(game.frame())) != objective:
        raise RuntimeError("Quest objective unreadable")
    game.tap("c")
    result = reader.character(game.frame())
    if not result:
        raise RuntimeError("Quest stats unverified")
    wizard, stats = result
    previous = getattr(game, "battle", None)
    if previous and previous.wizard != wizard.key:
        raise RuntimeError("Quest stats unverified")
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
        setup = pve.plan(scanned, stats, allow_changes=not path.exists())
        if setup.disabled:
            logger.info("Quest tuning deck")
            _apply(game, path, wizard.key, deck, setup.disabled)
        details = pve.report(setup, stats)
        details["disabled"] = [deck.items[i] for i in setup.disabled]
        _save(path.with_name("quest_battle.json"), dict(details, wizard=wizard.key, seen=int(time.time())))
        if not setup.forecast.safe:
            raise RuntimeError("Quest high risk")
        final = game.frame()
        if reader.starter(final) != deck.disable(setup.disabled):
            raise RuntimeError("Quest deck changed")
        logger.info(f"Quest forecast {details['size']} cards first={details['first']:.4f} second={details['second']:.4f}")
        battle = Battle(setup.deck.spells(stats), stats.mana, len(setup.deck.names), wizard.key,
                        reader.thumbnails(final, setup.deck))
    if not reader.deck_open(game.frame()):
        raise RuntimeError("Quest deck changed")
    game.tap("p")
    frame = game.frame()
    if reader.deck_open(frame) or quest_reader.objective(quest_reader.caption(frame)) != objective:
        raise RuntimeError("Quest world unavailable")
    return battle
