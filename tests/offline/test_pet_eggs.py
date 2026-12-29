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
                patch.object(search, "open_backpack") as backpack, \
                patch.object(search, "hatch_and_read", return_value=(self.egg, None)) as hatch:
            self.path.write_text("broken")
            with self.assertRaisesRegex(Unreadable, "No gold spent"):
                run()
            submit.assert_not_called()
            record.assert_not_called()
            backpack.assert_not_called()
            self.path.write_text("[]")
            self.assertIn(self.egg.name, run()["eggStatus"])
            submit.assert_called_once()
            record.assert_called_once_with(game, page, own.name, PAIR.donor.name, self.path, report, trace,
                                           goal=EXAMPLE, partner=PAIR.donor)
            hatch.assert_called_once_with(game, self.egg, self.path, report)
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


    def test_project_tracks_only_verified_goal_and_preserves_distinct_young_leos(self):
        from src.pet_family import Family
        from src.pet_eggs import link_hatches
        from src.pet_strategy import egg_plan
        from tests.offline.test_pet_strategy import EPIC_LEXIE, LEO, GIVER, PROOF, pet
        family = Family().record(EXAMPLE, EPIC_LEXIE, LEO, pet("Remy"), "2026-01-01")
        egg = replace(self.egg, body=EXAMPLE.body, goal=EXAMPLE.name,
                      donor_pool=tuple(GIVER if s == PROOF else s for s in LEO.pool))
        pets = [EPIC_LEXIE, pet("Remy")]
        self.assertEqual(egg_plan([egg], pets, EXAMPLE).route, "egg")
        self.assertIsNone(egg_plan([egg], pets, replace(EXAMPLE, name="Other")))
        self.assertIs(link_hatches(family, [egg], pets), family)
        child = pet("Lil' Tyson")
        pets.append(child)
        after = link_hatches(family, [egg], pets)
        self.assertEqual(len(after.kiosk), 2)
        self.assertEqual(after.kiosk[after.hatches[-1].second], egg.kiosk)
        self.assertIs(link_hatches(after, [egg], pets), after)
        self.assertEqual(egg_plan([egg], pets, EXAMPLE).target, "Epic")
        self.assertIsNone(egg_plan([egg], [EPIC_LEXIE, pet(child.name, "Fire-Boon")], EXAMPLE))

    def test_hatch_confirmation_rechecks_price_and_holds_before_click(self):
        from src.utils import backpack_egg as bag
        egg = save_egg(self.path, replace(self.egg, body=EXAMPLE.body, goal=EXAMPLE.name))
        game = Mock(area=(0, 0, 3440, 1440))
        prompt = np.zeros((1440, 3440, 3), np.uint8)
        prompt[724:786, 1335:2100] = 180
        for x in range(1610, 1810, 20):
            prompt[735:760, x:x+12] = 0
        changed = prompt.copy()
        changed[735:760, 1610:1622] = 180
        with patch.object(bag, "_text", return_value="22341 gold?"), \
                patch.object(bag, "_prompt", return_value=True), \
                patch.object(bag.time, "time", return_value=5020):
            game.frame.side_effect = [prompt, changed]
            with self.assertRaisesRegex(Unreadable, "changed"):
                bag._confirm(game, egg, self.path, prompt, Mock())
            game._click_at_cursor.assert_not_called()
            self.assertEqual(load_eggs(self.path), [egg])
            game.frame.side_effect = [prompt, prompt]
            game._click_at_cursor.side_effect = RuntimeError("Interrupted")
            with self.assertRaisesRegex(RuntimeError, "Interrupted"):
                bag._confirm(game, egg, self.path, prompt, Mock())
            game._click_at_cursor.assert_called_once_with(bag.YES)
            saved, = load_eggs(self.path)
            self.assertEqual(saved.submitted, 22341)
            with self.assertRaisesRegex(Unreadable, "changed"):
                bag.hatch_and_read(game, egg, self.path, Mock())
            game.frame.side_effect = None
            game.frame.return_value = prompt
            with patch.object(bag, "find_panel", return_value=None), \
                    patch.object(bag, "_find_pet", side_effect=Unreadable("Scan pending")):
                with self.assertRaisesRegex(Unreadable, "Scan pending"):
                    bag.hatch_and_read(game, saved, self.path, Mock())
            game._click_at_cursor.assert_called_once()
        for text in ("22341 crowns?", "24001 gold?", "2341 gold?", "gold?"):
            with patch.object(bag, "_text", return_value=text), self.assertRaises(Unreadable):
                bag._price(prompt)

    def test_gray_name_retries_at_double_size_but_needs_an_exact_match(self):
        from src.utils import backpack_egg as bag
        egg = replace(self.egg, name="Happy Nikki")
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[648:670, 1920:2090] = 100
        with patch.object(bag, "_pets", return_value=True), \
                patch.object(bag, "_text", side_effect=["HAPPY NIKKI!", "HAPPY NIKKI"]) as read:
            self.assertEqual(bag.egg_row(frame, egg), 659)
            self.assertEqual([c.args[0].shape for c in read.call_args_list], [(36, 440), (72, 880)])
        with patch.object(bag, "_pets", return_value=True), \
                patch.object(bag, "_text", return_value="HAPPY NIKKI!"), self.assertRaises(Unreadable):
            bag.egg_row(frame, egg)

    def test_search_from_middle_checks_each_page_once_and_selects_on_last(self):
        from src.utils import backpack_egg as bag
        game, report = Mock(), Mock()
        with patch.object(bag, "_page_number", return_value=(2, 4)), \
                patch.object(bag, "_turn_page", side_effect=[1, 2, 3, 4]) as turn, \
                patch.object(bag, "egg_row", side_effect=[None, None, None, 659]) as scan:
            self.assertEqual(bag._find_egg(game, 2, self.egg, report), (4, 659))
            self.assertEqual([c.args[0] for c in scan.call_args_list], [2, 1, 3, 4])
            self.assertEqual([c.args[-1] for c in turn.call_args_list], [-1, 1, 1, 1])
        with patch.object(bag, "_page_number", return_value=(2, 2)), \
                patch.object(bag, "_turn_page", return_value=1) as turn, \
                patch.object(bag, "egg_row", return_value=None), self.assertRaisesRegex(Unreadable, "fee"):
            bag._find_egg(game, 2, self.egg, report)
        turn.assert_called_once_with(game, 2, 2, 2, -1)

    def test_page_turn_requires_arrow_and_expected_counter_without_double_click(self):
        from src.utils import backpack_egg as bag
        game = Mock(area=(0, 0, 3440, 1440))
        frame = np.zeros((1440, 3440, 3), np.uint8)
        game.frame.return_value = frame
        with patch.object(bag, "_pets", return_value=True), \
                patch.object(screen, "_red_arrow", return_value=False) as arrow, \
                patch.object(bag, "_text", return_value="1/2"):
            self.assertIsNone(bag._page_number(frame))
            with self.assertRaisesRegex(Unreadable, "screen changed"):
                bag._turn_page(game, frame, 1, 2, 1)
            game._click_at_cursor.assert_not_called()
            arrow.side_effect = lambda f, x, y, d: d == "right"
            self.assertEqual(bag._page_number(frame), (1, 2))
            with self.assertRaisesRegex(Unreadable, "page turn"):
                bag._turn_page(game, frame, 1, 2, 1)
            game._click_at_cursor.assert_called_once_with(bag.NEXT)
            with patch.object(bag, "_page_number", side_effect=[(2, 3), (1, 2)]):
                arrow.side_effect = lambda f, x, y, d: d == "left"
                self.assertIs(bag._turn_page(game, frame, 2, 2, -1), frame)
            game._click_at_cursor.assert_called_with(bag.PREVIOUS)

    def test_clicks_verified_name_despite_hover_and_rechecks_after_parking(self):
        from src.utils import backpack_egg as bag
        from unittest.mock import call
        game = Mock(area=(70, 20, 3440, 1440))
        before = np.zeros((1440, 3440, 3), np.uint8)
        before[725:761, 1785:2225] = (0, 0, 115)
        before[732:752, 1980:2040] = (0, 255, 255)
        hover = before.copy()
        hover[725:761, 1785:2225] = 255  # Tooltip obscures the name.
        selected = np.zeros_like(before)
        selected[732:752, 1980:2040] = 100
        game.frame.side_effect = [hover, selected]
        with patch.object(bag, "_pets", return_value=True), \
                patch.object(bag, "_text", side_effect=["LIL’ TYSON", "LIL' TYSON"]) as read:
            frame, y, label = bag._select_egg(game, before, self.egg, Mock())
            self.assertTrue(bag._same_selection(frame, y, label))
            self.assertEqual(read.call_count, 2)
        game._click_at_cursor.assert_called_once_with((2070, 763))
        self.assertEqual(game.move.call_args_list,
                         [call((2070, 763), seconds=.12), call((1760, 430), seconds=.1)])

    def test_missing_backpack_or_changed_name_cannot_reach_hatch(self):
        from src.utils import backpack_egg as bag
        before = np.zeros((1440, 3440, 3), np.uint8)
        before[732:752, 1980:2040] = 100
        game = Mock(area=(0, 0, 3440, 1440))
        game.frame.return_value = before
        with patch.object(bag, "_pets", side_effect=[True, True, False]), \
                patch.object(bag, "_icon", return_value=False), \
                patch.object(bag, "_text", return_value=self.egg.name), self.assertRaises(Unreadable):
            bag._select_egg(game, before, self.egg, Mock())
        game._click_at_cursor.assert_not_called()
        with patch.object(bag, "_pets", return_value=True), patch.object(bag, "_icon", return_value=False), \
                patch.object(bag, "_text", side_effect=[self.egg.name, "Other", "Other"]), self.assertRaises(Unreadable):
            bag._select_egg(game, before, self.egg, Mock())
        game._click_at_cursor.assert_called_once_with((2000, 743))

    def test_only_one_matching_gray_row_can_authorize_egg_button(self):
        from src.utils import backpack_egg as bag
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[732:752, 1980:2040] = 100
        with patch.object(bag, "_pets", return_value=True), patch.object(bag, "_text", return_value="LIL’ TYSON"):
            self.assertEqual(bag.egg_row(frame, self.egg), 743)
            with self.assertRaises(Unreadable):
                bag.egg_row(frame, replace(self.egg, name="Tyson"))
            frame[815:835, 1980:2040] = 100
            with self.assertRaises(Unreadable):
                bag.egg_row(frame, self.egg)

    def test_epic_forecast_prices_each_age_and_keeps_first_skip_at_baby_cost(self):
        from src.energy import Energy, Gear
        from src.launcher_energy import EnergyMonitor
        from tests.offline.test_pet_strategy import pet
        monitor = EnergyMonitor()
        monitor.gear = Gear(regular=200)
        monitor.state = Energy().observe(160, 1000)
        baby = replace(pet("Lil' Tyson"), xp_max=125)
        with patch("src.launcher_energy.time.time", return_value=1000):
            plan = monitor.project(90000, "care", baby, target="Epic")["pet"]
        self.assertEqual((plan["target"], plan["nextStage"]), ("Epic", "Teen"))
        self.assertEqual((plan["runsNow"], plan["perFeed"], plan["spendNow"]), (28, 2, 158))
        self.assertEqual(plan["runCosts"][:5], [2, 4, 6, 10, 14])
        self.assertEqual(plan["runCosts"][-1], plan["spendNow"])
        self.assertGreater(plan["count"], plan["runsNow"])
