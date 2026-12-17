"""Kiosk search, routing and stop guards. No desktop input."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from src.navigation.pavilion import HATCHMAKING_KIOSK, KIOSK, PAVILION
from src.pet_builds import EXAMPLE, save_builds
from src.pet_strategy import rank_partner, search_body
from src.utils import kiosk_screen as screen
from src.utils.partner_search import (KioskGame, _find_elf, _open_catalog, _scan, _select_parent,
                                      _wait, saved_search)
from src.utils.pet_kiosk import Comparison
from src.utils.pet_menu import Unreadable
from src.utils.pet_reader import PetReading
from tests.offline.test_pet_kiosk import PAIR
from tests.offline.test_pet_strategy import LEXIE, LEO, LUCKY


def reading(pet):
    return PetReading(pet.name, pet.body, pet.caps, pet.talents)


def comparison(donor, parent=PAIR.owned):
    pair = Comparison(parent, donor)
    obj = Mock()
    obj.signature.side_effect = (parent, donor).__getitem__
    obj.owned_key.return_value = (parent.name.casefold(), parent.body.casefold())
    obj.owned.return_value = parent
    obj.donor.return_value = donor
    obj.read.return_value = pair
    return screen.Page((0, 0), 1, {"next donor": (80, 40), "previous donor": (5, 40)}, pair, obj)


class SearchTests(TestCase):
    def test_prompt_requires_both_masks_and_trails_end_at_registered_point(self):
        for scale in (1, .75, .5):
            frame = np.full((600, 1280, 3), 255, np.uint8)
            for name, x, y in (("kiosk", 454, 432), ("interact", 652, 516)):
                mask = PAVILION.masks[name]
                h, w = mask.shape
                frame[y-h//2:y+h//2, x-w//2:x+w//2] = 255-mask[:, :, None]
                sample = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
                self.assertEqual(HATCHMAKING_KIOSK.arrived(sample), name == "interact")
        for point in HATCHMAKING_KIOSK.trails:
            self.assertEqual(HATCHMAKING_KIOSK.fallback(point)[-1], KIOSK)

    def test_action_requires_relevant_saved_goal_and_unchanged_parent(self):
        self.assertEqual(search_body(EXAMPLE, LUCKY, ()), LEO.body)
        self.assertIsNone(search_body(replace(EXAMPLE, body="Dapper Corgi"), LUCKY, ()))
        other = replace(EXAMPLE, talents=("Ice-Dealer", "Ice-Giver", *EXAMPLE.talents[2:]))
        self.assertIsNone(search_body(other, LUCKY, ()))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "pet-builds.json"
            save_builds(path, [EXAMPLE])
            path.with_name("pet-collection.json").write_text(json.dumps([asdict(LUCKY)]))
            request = json.loads(json.dumps(dict(goal=asdict(EXAMPLE), parent=asdict(LUCKY))))
            self.assertEqual(saved_search(path, request)[:2], (EXAMPLE, LUCKY))
            request["parent"]["xp"] += 5
            with self.assertRaises(Unreadable):
                saved_search(path, request)

    def test_lucky_prefers_complete_coverage_and_normalizes_mighty(self):
        pair = Comparison(reading(LUCKY), PAIR.donor)
        score, perfect, row = rank_partner(pair, EXAMPLE, (LEO,))
        self.assertTrue(perfect)
        self.assertEqual(row["caps"], (255, 250, 260, 260, 250))
        self.assertEqual(row["matches"], 5)
        self.assertIn("Fire-Dealer", row["reason"])
        for donor in (replace(PAIR.donor, talents=(*PAIR.donor.talents[:-1], "Armor Piercer")),
                      replace(PAIR.donor, displayed_stats=(319, 250, 260, 260, 250))):
            worse, optimum, _ = rank_partner(Comparison(pair.owned, donor), EXAMPLE, (LEO,))
            self.assertLess(worse, score)
            self.assertFalse(optimum)

    def test_lost_interaction_prompt_never_presses_x(self):
        game = Mock()
        with patch("src.utils.partner_search.navigate"), patch.object(screen, "home", return_value=None), \
                patch.object(screen, "catalog", return_value=None), patch.object(screen, "comparison", return_value=None), \
                patch("src.utils.partner_search.HATCHMAKING_KIOSK") as kiosk:
            kiosk.arrived.return_value = False
            with self.assertRaisesRegex(Unreadable, "disappeared"):
                _open_catalog(game, Mock(), Mock())
            game.interact.assert_not_called()
            game.choose.assert_not_called()

    def test_catalog_requires_absent_tome_and_verified_selection(self):
        page = screen.Page((0, 0), 1, {"Sparkling Elf": (1, 1)}, (True, True, False, 0))
        game = Mock()
        with self.assertRaisesRegex(Unreadable, "Pet Tome"):
            _find_elf(game, page, Mock())
        game.choose.assert_not_called()
        page.controls["Browse by Type"] = (5, 10)
        page.state = (True, True, True, 0)
        first = screen.Page((0, 0), 1, {"Exclusive Pets": (2, 2)}, (False, False, False, 1))
        second = screen.Page((0, 0), 1, {"next page": (3, 3)}, (True, False, False, 2))
        third = screen.Page((0, 0), 1, {"Sparkling Elf": (1, 1)}, (True, False, False, 3))
        with patch("src.utils.partner_search._wait", side_effect=[second, third, page, "ready"]):
            self.assertEqual(_find_elf(game, first, Mock()), "ready")
        self.assertEqual([c.args[1] for c in game.choose.call_args_list],
                         ["Exclusive Pets", "next page", "Sparkling Elf", "Browse by Type"])

    def test_stale_hover_or_unknown_control_cannot_send_click(self):
        game = Mock(area=(0, 0, 1200, 1000))
        page = comparison(PAIR.donor)
        with patch.object(screen, "comparison", return_value=comparison(replace(PAIR.donor, name="Other"))):
            for action in ("Hatch", "next donor"):
                with self.assertRaises(Unreadable):
                    KioskGame.choose(game, page, action)
        game._click_at_cursor.assert_not_called()

    def test_parent_mismatch_and_stuck_page_stop(self):
        game = Mock()
        page = comparison(PAIR.donor)
        with self.assertRaisesRegex(Unreadable, "stats or talents"):
            _select_parent(game, page, replace(LEXIE, caps=(255, *LEXIE.caps[1:])), Mock())
        with self.assertRaises(Unreadable):
            _wait(game, Mock(return_value=page), "next donor", page)
        game.choose.assert_not_called()

    def test_scan_wraps_ranks_returns_and_verifies(self):
        good = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, name="Other", talents=("Gold Miner", "Huge Energy")))
        game = Mock()
        with patch("src.utils.partner_search._wait", side_effect=[good, bad, good, good]):
            result = _scan(game, bad, PAIR.owned, EXAMPLE, (LEO,), Mock(), Mock())
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["top"][0]["name"], LEO.name)
        self.assertEqual([c.args[1] for c in game.choose.call_args_list],
                         ["next donor", "next donor", "previous donor"])

    def test_final_read_and_return_order_cannot_silently_change(self):
        good = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, name="Other", talents=("Gold Miner", "Huge Energy")))
        game = Mock()
        with patch("src.utils.partner_search._wait", side_effect=[bad, bad]):
            with self.assertRaisesRegex(Unreadable, "order changed"):
                _scan(game, good, PAIR.owned, EXAMPLE, (), Mock(), Mock(), limit=2)
        with patch("src.utils.partner_search._wait", return_value=bad):
            with self.assertRaisesRegex(Unreadable, "final comparison"):
                _scan(game, good, PAIR.owned, EXAMPLE, (), Mock(), Mock(), limit=1)

    def test_wrapped_first_place_needs_no_return_clicks(self):
        good = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, name="Other", talents=("Gold Miner", "Huge Energy")))
        game = Mock()
        with patch("src.utils.partner_search._wait", side_effect=[bad, good, good]):
            result = _scan(game, good, PAIR.owned, EXAMPLE, (), Mock(), Mock())
        self.assertEqual(result["top"][0]["name"], LEO.name)
        self.assertEqual([c.args[1] for c in game.choose.call_args_list], ["next donor", "next donor"])
