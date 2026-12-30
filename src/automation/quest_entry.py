"""Guard a command-line Questing start on a specific wizard."""
import os

import cv2

from src.automation.questing_automation import QuestGame, _world
from src.automation.quest_realms import realm_open
from src.utils.game_session import detect_game
from src.wizard_profiles import EXPECTED_ENV, PROFILE_ENV, Profiles
from src.automation.wizard_creation import CreationGame, _selection, _ink, _bright
from src.utils import combat_reader, pve_reader, quest_reader
from src.utils.wizard_reader import _blue, _parse, _text
from src.utils.logger import logger


def _selected(frame, wizard):
    if not _selection(frame):
        return False
    banner = _blue(frame[8:135, 1160:2280])
    found = _parse((banner[:74], banner[81:, 40:1080]), False)
    return bool(found and found.level == wizard.level == 1 and found.key == wizard.key
                and found.name.upper() == wizard.name.upper())


def _tutorial(frame):
    label = _bright(frame[1370:1411, 1360:1656])
    return (cv2.countNonZero(label) >= 500 and _text(label).upper() == "SKIP TUTORIAL"
            and _text(_ink(frame[1120:1174, 1340:2020])).upper() == "TUTORIAL"
            and _text(_bright(frame[1377:1417, 2140:2340])).upper() == "NEXT")


def _skip_prompt(frame):
    return (_text(_ink(frame[557:621, 1360:2070])).upper() == "REALLY SKIP THE TUTORIAL?"
            and _text(_bright(frame[806:846, 1640:1820])).upper() == "YES"
            and _text(_bright(frame[806:846, 1890:2070])).upper() == "NO")


def _wait(game, check, message):
    end = game.clock() + 35
    while game.clock() < end:
        if check(game.frame()):
            return
        game.wait(.25)
    raise RuntimeError(message)


def _enter(game, wizard):
    if not _selected(game.frame(), wizard):
        raise RuntimeError("Expected the new level 1 wizard at selection.")
    logger.info("Entering the selected level 1 wizard")
    CreationGame.click(game, 1720, 1380, lambda f: _selected(f, wizard))
    _wait(game, _tutorial, "Could not confirm the tutorial.")
    logger.info("Skipping the optional tutorial")
    CreationGame.click(game, 1501, 1393, _tutorial)
    _wait(game, _skip_prompt, "Tutorial confirmation not recognized.")
    CreationGame.click(game, 1732, 827, _skip_prompt)
    _wait(game, lambda f: _world(f) and not quest_reader.dialogue_open(f), "Quest world unavailable")
    game.wait(.6)


def targeted_game(profile, pid, enter_new, report_book=None):
    profiles = Profiles()
    if (profile != profiles.active or profile == profiles.owner or profile not in profiles.entries
            or os.getenv(EXPECTED_ENV) != profile or os.getenv(PROFILE_ENV) != profile):
        raise RuntimeError("Wizard identity unverified")
    session = detect_game()
    if session.kind != "client" or session.pid != pid or not session.activate():
        raise RuntimeError("Wizard101 window unavailable")
    game = QuestGame(expected_session=session)
    game.report_book = report_book
    start(game, profiles.entries[profile], enter_new)
    return game


def refresh_book(game):
    """At a bounded stop, snapshot any level or balance changes in the world."""
    frame = game.frame()
    if not _world(frame) or quest_reader.dialogue_open(frame) or pve_reader.book_open(frame):
        return
    game.tap("c")
    frame = game.frame()
    if pve_reader.book_open(frame):
        reading = pve_reader.character(frame)
        if reading:
            game.report_book(frame, reading[0])
        if pve_reader.book_open(game.frame()):
            game.tap("c")


def start(game, wizard, enter_new):
    if game.area[2:] != (3440, 1440):
        raise RuntimeError("Quest resolution unsupported")
    if enter_new:
        _enter(game, wizard)
    frame = game.frame()
    if realm_open(frame):
        game.realms()
        frame = game.frame()
        if realm_open(frame):
            raise RuntimeError("Quest world unavailable")
    if not pve_reader.book_open(frame):
        if not _world(frame) or combat_reader.choosing(frame) or quest_reader.dialogue_open(frame):
            raise RuntimeError("Quest world unavailable")
        game.tap("c")
    first = None
    for _ in range(2):
        frame = game.frame()
        identity = pve_reader.character_identity(frame)
        if (not identity or identity.key != wizard.key or identity.name.upper() != wizard.name.upper()
                or first is not None and identity.level != first.level):
            raise RuntimeError("Wizard identity unverified")
        first = identity
    if game.report_book:
        game.report_book(frame, identity)
    logger.info("Verified %s, level %d %s", wizard.name, identity.level, wizard.school)
    game.tap("c")
