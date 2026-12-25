"""Hatching cooldown and Guide handoff. No live game or stored accounts."""
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.utils import hatch_slots as slots
from src.utils.game_session import GameSession
from src.utils.pet_menu import Unreadable
from tools import pet_collection as worker


class HatchSlotsTests(unittest.TestCase):
    def test_manual_search_enters_game_then_checks_slot_and_travels_before_searching(self):
        client = GameSession("client", 42)
        for seconds in (0, 350):
            events = []
            with self.subTest(seconds=seconds), \
                    patch.object(worker, "start_training_game", side_effect=lambda *_: events.append("login") or client), \
                    patch.object(worker, "builds_path", return_value=Path("builds.json")), \
                    patch.object(worker, "emit") as emit, \
                    patch("src.utils.partner_search.saved_search", return_value=("goal", "parent", ())), \
                    patch("src.utils.partner_search.KioskGame") as game, \
                    patch("src.utils.kiosk_screen.home", return_value=None), \
                    patch("src.utils.kiosk_screen.catalog", return_value=None), \
                    patch("src.utils.kiosk_screen.comparison", return_value=None), \
                    patch.object(slots, "hatch_cooldown", side_effect=lambda *_: events.append("slot") or seconds), \
                    patch("src.utils.pet_training.reach_pavilion", side_effect=lambda *_: events.append("travel")), \
                    patch("src.utils.partner_search.find_partner", side_effect=lambda *a, **kw: events.append("search") or {}):
                worker.run_partner(dict(hatchGold=45000), Event(), Mock(), start_game=True)
                self.assertEqual(game.call_args.kwargs["expected_session"], client)
                self.assertEqual(emit.call_args_list[0].kwargs["search"]["cooldown"], seconds)
                self.assertEqual(events, ["login", "slot"] + ([] if seconds else ["travel", "search"]))

    def test_ready_requires_the_pet_icon_in_the_same_row(self):
        masks = slots._masks()
        page = np.zeros((1060, 600, 3), np.uint8)

        def ready(y):
            page[y-27:y+23, 205:431, 1:] = masks["ready"][:, :, None]

        ready(285)
        ready(387)
        self.assertIsNone(slots._status(page))
        page[459:519, 487:547] = masks["pet"][:, :, None]
        with patch.object(slots, "_text", return_value="03:50:09") as text:
            self.assertEqual(slots._status(page), 13809)
            for raw in ("", "00:00:00", "SLOT READY", "03:70:03"):
                text.return_value = raw
                with self.assertRaises(Unreadable):
                    slots._status(page)
        ready(489)
        self.assertEqual(slots._status(page), 0)
        page[255:315, 487:547] = masks["pet"][:, :, None]
        with self.assertRaises(Unreadable):
            slots._status(page)

    def test_slot_must_be_stable_before_closing_the_book(self):
        for first, last in [(None, None), (100, 0), (0, 1), (10, 30), (5, 4), (0, 0)]:
            game = Mock()
            with patch.object(slots, "_open_slots", return_value=(Mock(), Mock())), \
                    patch.object(slots, "_status", side_effect=[first, last]), \
                    patch.object(slots, "_book", return_value=None), \
                    patch.object(slots, "_in_world", return_value=True):
                if (first, last) in [(5, 4), (0, 0)]:
                    self.assertEqual(slots.hatch_cooldown(game, Mock()), last)
                    game._tap.assert_called_once_with("c")
                else:
                    with self.assertRaises(Unreadable):
                        slots.hatch_cooldown(game, Mock())
                    game._tap.assert_not_called()

    def test_automatic_search_checks_slot_before_travel_and_only_searches_once(self):
        for cooldown in (13809, 0, Unreadable("timer")):
            with patch("src.utils.partner_search.KioskGame") as game, \
                    patch("src.utils.partner_search.saved_search", return_value=("goal", "parent", ())), \
                    patch("src.utils.partner_search.find_partner", return_value={"child": {"name": "Baby"}}) as find, \
                    patch("src.utils.pet_training._close_pet_book") as close, \
                    patch("src.utils.pet_training.reach_pavilion") as travel, \
                    patch.object(slots, "hatch_cooldown", side_effect=[cooldown]), \
                    patch.object(worker, "builds_path", return_value=Path("builds.json")), \
                    patch.object(worker, "emit") as emit:
                game.return_value.session = GameSession("client", 42)
                args = (dict(afterLevelPid=42, hatchGold=45000), Event(), Mock())
                if isinstance(cooldown, Exception):
                    with self.assertRaises(Unreadable):
                        worker.run_partner(*args)
                else:
                    worker.run_partner(*args)
                self.assertEqual(game.call_args.kwargs["expected_session"], GameSession("client", 42))
                if cooldown:
                    travel.assert_not_called()
                    find.assert_not_called()
                    close.assert_not_called()
                else:
                    travel.assert_called_once()
                    find.assert_called_once()
                    self.assertEqual(find.call_args.kwargs["hatch_gold"], 45000)
                    self.assertEqual(emit.call_args.kwargs["babyClient"], 42)
                    close.assert_called_once()
