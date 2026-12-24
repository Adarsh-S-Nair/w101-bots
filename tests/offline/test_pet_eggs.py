"""Inventory and result handling use saved text masks and simulated game input."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from src.pet_builds import EXAMPLE
from src.pet_eggs import load_eggs, pending_eggs, save_egg
from src.utils import egg_result as result, kiosk_screen as screen
from src.utils.pet_menu import Unreadable
from src.utils import partner_search as search
from tests.offline.test_partner_search import comparison
from tests.offline.test_pet_kiosk import PAIR
from tests.offline.test_kiosk_hatch import screens, stamp


MESSAGE = "Your Otherworldly Egg was just created!\r\nIts name is Lil’ Tyson."
TIMER = "3 hours 59 minutes 52 seconds."


class EggTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "pet-eggs.json"
        self.egg = result.parse_egg(MESSAGE, TIMER, "Plucky Lexie", "Young Leo", 5000)

    def test_unhatched_egg_keeps_timer_and_parents_until_scan(self):
        self.assertEqual(self.egg.ready, 5000+14392)
        self.assertEqual(self.egg.name, "Lil' Tyson")
        self.assertEqual(self.egg.kind, "Otherworldly Egg")
        save_egg(self.path, self.egg)
        save_egg(self.path, self.egg)
        self.assertEqual(load_eggs(self.path), [self.egg])
        self.assertEqual(pending_eggs(self.path, [self.egg]), [])
        self.assertEqual(pending_eggs(self.path, [SimpleNamespace(name="Other")])[0]["donor"], "Young Leo")

    def test_rejects_unknown_messages_and_preserves_corrupt_inventory(self):
        for text, time in ((MESSAGE, "2 hours 64 minutes 0 seconds."), ("Congratulations!", TIMER),
                           (MESSAGE.replace("Lil’ Tyson", ""), TIMER)):
            with self.assertRaises(Unreadable):
                result.parse_egg(text, time, "A", "B", 5000)
        self.path.write_text("bad")
        with self.assertRaises(ValueError):
            save_egg(self.path, self.egg)
        self.assertEqual(self.path.read_text(), "bad")

    def test_saves_before_close_and_rechecks_the_name(self):
        offer, _, _ = screens()
        page = screen.comparison(offer)
        frame = (offer*.65).astype(np.uint8)
        panel = frame[76:, 211:]
        panel[150:1005, 110:1110] = 165
        stamp(panel, result.masks()["created"], 585, 223, 0)
        stamp(panel, result.masks()["timer"], 584, 823, 0)
        panel[940:994, 1024:1078] = result.masks()["close"][:, :, None]
        changed = frame.copy()
        changed[76+310:76+330, 211+480:211+550] = 0
        game = Mock(area=(0, 0, 1600, 1200))
        def record(final):
            game.frame.side_effect = [frame, frame, final]
            with patch.object(result, "_text", side_effect=[MESSAGE, TIMER]), \
                    patch.object(result.time, "time", return_value=5000):
                return result.record_result(game, page, "Plucky Lexie", "Young Leo", self.path, Mock(), Mock())
        with self.assertRaisesRegex(Unreadable, "changed before closing"):
            record(changed)
        game._click_at_cursor.assert_not_called()
        self.assertEqual(load_eggs(self.path), [self.egg])
        self.assertEqual(record(frame), self.egg)
        game._click_at_cursor.assert_called_once_with((1262, 1043))

    def test_existing_pet_with_same_name_does_not_hide_new_egg(self):
        older = SimpleNamespace(name="LIL’ TYSON")
        saved = save_egg(self.path, self.egg, [older])
        self.assertEqual(saved.existing, 1)
        self.assertEqual(len(pending_eggs(self.path, [older])), 1)
        self.assertEqual(pending_eggs(self.path, [older, self.egg]), [])

    def test_perfect_match_saves_egg_before_opening_bag_and_blocks_corrupt_file(self):
        own = replace(PAIR.owned, talents=("Fire-Giver", "Spell-Proof", "Fire-Dealer", "Armor Breaker"))
        page = comparison(PAIR.donor, own)
        game, report, trace = Mock(), Mock(), Mock()
        def run():
            return search._scan(game, page, own, EXAMPLE, (), report, trace, limit=1,
                                hatch_gold=45000, egg_path=self.path)
        with patch.object(screen, "comparison", return_value=page), \
                patch.object(search, "submit_hatch") as submit, \
                patch.object(search, "record_result", return_value=self.egg) as record, \
                patch.object(search, "open_backpack") as backpack:
            self.path.write_text("broken")
            with self.assertRaisesRegex(Unreadable, "No gold spent"):
                run()
            submit.assert_not_called()
            record.assert_not_called()
            backpack.assert_not_called()
            self.path.write_text("[]")
            self.assertIn(self.egg.name, run()["eggStatus"])
            submit.assert_called_once()
            record.assert_called_once_with(game, page, own.name, PAIR.donor.name, self.path, report, trace)
            backpack.assert_called_once_with(game, page, report)

    def test_catalog_must_stay_in_place_before_closing(self):
        game = Mock(area=(0, 0, 3440, 1440))
        catalog = screen.Page((991, 180), 1, {}, "catalog")
        with patch.object(result, "backpack_open", return_value=False), \
                patch.object(result, "_result", return_value=None), patch.object(result, "_close_at", return_value=True), \
                patch.object(screen, "comparison", return_value=None), \
                patch.object(screen, "catalog", side_effect=[catalog, replace(catalog, origin=(1000, 180))]):
            with self.assertRaisesRegex(Unreadable, "Browse Pets"):
                result.open_backpack(game, catalog, Mock())
        game._click_at_cursor.assert_not_called()
        game._tap.assert_not_called()

    def test_backpack_only_opens_once_after_clear_world(self):
        game = Mock()
        with patch.object(result, "backpack_open", side_effect=[False]*4 + [True]), \
                patch.object(result, "_result", return_value=None), patch.object(result, "hud_energy", return_value=0), \
                patch.object(screen, "comparison", return_value=None), patch.object(screen, "catalog", return_value=None), \
                patch.object(screen, "home", return_value=None):
            result.open_backpack(game, screen.Page((0, 0), 1, {}, None), Mock())
        game._tap.assert_called_once_with("b")
