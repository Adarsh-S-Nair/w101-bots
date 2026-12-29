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
                                      _turn_catalog_page, _wait, saved_search)
from src.utils.pet_kiosk import Comparison, KioskPage
from src.utils.pet_menu import Unreadable
from src.utils.pet_reader import PetReading
from tests.offline.test_pet_kiosk import PAIR, comparison as comparison_frame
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
    def test_browse_hover_white_text_and_tooltip_covering_offer(self):
        masks = screen.masks()
        menu = np.full((500, 950, 3), 160, np.uint8)
        menu[20:66, 316:620] = 255 - masks["home"][:, :, None]
        for name, x, y in (("browse", 348, 195), ("offer", 358, 302), ("manage", 338, 410)):
            h, w = masks[name].shape
            menu[y:y+h, x:x+w][masks[name] != 0] = (0, 255, 255)
        hover = menu.copy()
        hover[195:243, 348:588][masks["browse"] != 0] = 255
        hover[280:350, 175:] = 255
        for scale in (1., .75, .5):
            with self.subTest(scale=scale):
                idle, highlighted = (cv.resize(img, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
                                     for img in (menu, hover))
                page = screen.home(idle)
                game = Mock(area=(0, 0, 950, 500))
                game.frame.side_effect = [np.zeros_like(idle), highlighted]
                KioskGame.choose(game, page, "Browse Pets")
                game._click_at_cursor.assert_called_once_with(page.target("Browse Pets"))
                game._confirm_release.assert_called_once_with("Browse Pets")
        hover[410:458] = 0
        self.assertIsNone(screen.home(hover))

    def test_exclusive_egg_hover_preserves_target_and_requires_catalog(self):
        masks = screen.masks()
        frame = np.full((1100, 1540, 3), 160, np.uint8)
        image = frame[25:, 40:]
        for name, x, y in (("title", 724, 21), ("tome", 306, 734), ("school", 305, 633),
                           ("by_type", 1085, 1001)):
            h, w = masks[name].shape
            region = image[y-h//2:y+h//2, x-w//2:x+w//2]
            region[masks[name] != 0] = (0, 255, 255) if name == "by_type" else 0

        # The first tab is selected. The egg is highlighted but not selected.
        image[65:165, 805:900] = 115
        idle = frame.copy()
        idle[108:172, 860:924] = masks["egg"][:, :, None]
        hover = frame.copy()
        hover[100:180, 852:932] = cv.resize(masks["egg"], (80, 80))[:, :, None]
        hover[193:258, 847:1245] = 255  # Tooltip over the first pet listing.
        for scale in (1., .75, .5):
            with self.subTest(scale=scale):
                normal, enlarged = (cv.resize(f, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
                                    for f in (idle, hover))
                page = screen.catalog(normal)
                self.assertFalse(page.state[0])
                self.assertFalse(screen.catalog(enlarged).state[0])
                game = Mock(area=(30, 40, normal.shape[1], normal.shape[0]))
                game.frame.return_value = enlarged
                KioskGame.choose(game, page, "Exclusive Pets")
                x, y = page.target("Exclusive Pets")
                game._click_at_cursor.assert_called_once_with((30+x, 40+y))
                game._confirm_release.assert_called_once_with("Exclusive Pets")

        missing_school = hover.copy()
        missing_school[630:690, 270:420] = 0
        moved = np.roll(hover, 24, axis=1)
        for invalid in (frame, missing_school, moved):
            game = Mock(area=(0, 0, 1540, 1100))
            game.frame.return_value = invalid
            with self.assertRaises(Unreadable):
                KioskGame.choose(game, screen.catalog(idle), "Exclusive Pets")
            game._click_at_cursor.assert_not_called()

    def test_missing_or_moved_browse_control_blocks_click(self):
        page = screen.Page((0, 0), 1, {"Browse Pets": (448, 200)}, "home")
        for live in (None, replace(page, origin=(0, 100))):
            game = Mock(area=(0, 0, 950, 500))
            with patch.object(screen, "home", return_value=live), self.assertRaises(Unreadable):
                KioskGame.choose(game, page, "Browse Pets")
            game._click_at_cursor.assert_not_called()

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

    def test_back_to_browse_requires_both_arrowheads(self):
        button = np.zeros((80, 80, 3), np.uint8)
        button[:, :, 2] = 175
        page = KioskPage((), (135, -1022))
        arrow = cv.resize(screen.masks()["left"][10:50, 10:50], (32, 32))
        button[24:56, 9:41] = arrow[:, :, None]
        self.assertFalse(screen._back_to_browse(button, page))
        button[24:56, 32:64] = arrow[:, :, None]
        self.assertTrue(screen._back_to_browse(button, page))

    def test_retry_from_comparison_returns_to_catalog_for_tome_check(self):
        game = Mock()
        current = comparison(PAIR.donor)
        catalog = screen.Page((0, 0), 1, {}, (True, True, False, b""))
        with patch.object(screen, "comparison", return_value=current), \
                patch.object(screen, "home", return_value=None), \
                patch.object(screen, "catalog", side_effect=[None, None, catalog, catalog]):
            with self.assertRaisesRegex(Unreadable, "Go back"):
                _open_catalog(game, Mock(), Mock())
            game.choose.assert_not_called()
            current.controls["back to Browse Pets"] = (-95, 1062)
            self.assertIs(_open_catalog(game, Mock(), Mock()), catalog)
            game.choose.assert_called_once_with(current, "back to Browse Pets")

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

    def test_catalog_retries_missed_turn_without_skipping_sparkling_elf(self):
        start = screen.Page((0, 0), 1, {"next page": (1242, 913)}, (True, False, True, b"first"))
        found = replace(start, controls={"Sparkling Elf": (1080, 228)}, state=(True, False, True, b"second"))
        selected = replace(found, controls={**found.controls, "Browse by Type": (1080, 1000)},
                           state=(True, True, True, b"second"))
        game, report = Mock(), Mock()
        # Only the second arrow click registers.
        def catalog(_):
            return [start, start, found, selected][game.choose.call_count]

        ready = comparison(PAIR.donor)
        with patch.object(screen, "catalog", side_effect=catalog), patch.object(screen, "comparison", return_value=ready):
            result = _find_elf(game, start, report)
        self.assertEqual(result.comparison.donor(), PAIR.donor)
        self.assertEqual([c.args[1] for c in game.choose.call_args_list],
                         ["next page", "next page", "Sparkling Elf", "Browse by Type"])
        self.assertEqual(sum("Retrying" in c.args[0] for c in report.call_args_list), 1)

    def test_catalog_late_turn_during_retry_blocks_second_click(self):
        first = screen.Page((0, 0), 1, {"next page": (1242, 913)}, (True, False, True, b"first"))
        second = replace(first, state=(True, False, True, b"second"))
        game = Mock(area=(0, 0, 1920, 1080))
        game.choose.side_effect = lambda page, action: KioskGame.choose(game, page, action)
        # The new list appears under the pointer just before the second click.
        with patch.object(screen, "catalog", side_effect=[first]*13 + [second]):
            with self.assertRaisesRegex(Unreadable, "selection changed"):
                _turn_catalog_page(game, first, "next page", Mock())
        game._click_at_cursor.assert_called_once_with((1242, 913))

    def test_slow_catalog_turn_never_clicks_twice(self):
        page = screen.Page((0, 0), 1, {"previous page": (919, 913)}, (True, False, True, b"second"))
        first = replace(page, controls={"next page": (1242, 913)}, state=(True, False, True, b"first"))
        game = Mock()
        with patch.object(screen, "catalog", side_effect=[page]*10 + [None, first, first]):
            self.assertIs(_turn_catalog_page(game, page, "previous page", Mock()), first)
        game.choose.assert_called_once_with(page, "previous page")

    def test_catalog_retries_are_bounded_and_require_same_page_and_arrow(self):
        page = screen.Page((0, 0), 1, {"next page": (1242, 913)}, (True, False, True, b"first"))
        for live, clicks in ((page, 3), (None, 1), (replace(page, controls={}), 1),
                             (replace(page, origin=(50, 0)), 1),
                             (replace(page, state=(False, False, True, b"other")), 1),
                             (replace(page, state=(True, False, False, b"first")), 1)):
            game = Mock()
            with self.subTest(live=live), patch.object(screen, "catalog", return_value=live):
                with self.assertRaises(Unreadable):
                    _turn_catalog_page(game, page, "next page", Mock())
                self.assertEqual(game.choose.call_count, clicks)

    def test_browse_by_type_parks_cursor_between_panels_after_single_click(self):
        game = Mock(area=(100, 50, 1920, 1080))
        page = screen.Page((200, 100), .75, {"Browse by Type": (1080, 1000)}, (True, True, True, 0))
        with patch.object(screen, "catalog", return_value=page):
            KioskGame.choose(game, page, "Browse by Type")
        game._click_at_cursor.assert_called_once_with((1110, 900))
        game.move.assert_called_with((843, 600), seconds=.06)

    @patch.object(screen, "_red_arrow", return_value=True)
    def test_arrow_tooltip_is_only_ignored_for_the_hovered_control(self, _arrow):
        frame = comparison_frame()
        image = frame[76:, 211:]
        for name, x in (("mine", 73), ("theirs", 1113)):
            mask = screen.masks()[name]
            w = mask.shape[1] // 2
            image[250:294, x-72:x+72] = 0
            image[259:285, x-w:x+w] = mask[:, :, None]
        page = screen.comparison(frame)
        self.assertFalse(page.tooltip)
        for action, start, end in (("next parent", 467, 610), ("next donor", 1109, 1252),
                                   ("previous donor", 610, 780)):
            with self.subTest(action=action):
                hover = frame.copy()
                hover[76+84:76+154, 211+start:211+end] = 255
                live = screen.comparison(hover)
                self.assertEqual(live.tooltip, action)
                self.assertNotEqual(page.state, live.state)
                game = Mock(area=(0, 0, 1600, 1200))
                game.frame.return_value = hover
                KioskGame.choose(game, page, action)
                game._click_at_cursor.assert_called_once_with(page.target(action))
                game.move.assert_called_with((800, 256), seconds=.06)
                game._click_at_cursor.reset_mock()
                # Name, type, stat and talent changes on either side must stop the click.
                for left, stat in ((211, 490), (849, 165)):
                    for x, y in ((200, 10), (220, 100), (stat, 160), (250, 410)):
                        changed = hover.copy()
                        changed[76+y:86+y, left+x:left+x+10] = 150
                        game.frame.return_value = changed
                        with self.assertRaisesRegex(Unreadable, "selection changed"):
                            KioskGame.choose(game, page, action)
                        game._click_at_cursor.assert_not_called()
                # The tooltip alone must never count as a page turn.
                with self.assertRaises(Unreadable):
                    _wait(game, Mock(return_value=live), "another pet", page)

    def test_stale_hover_or_unknown_control_cannot_send_click(self):
        game = Mock(area=(0, 0, 1200, 1000))
        page = comparison(PAIR.donor)
        with patch.object(screen, "comparison", return_value=comparison(replace(PAIR.donor, name="Other"))):
            for action in ("Hatch", "next donor"):
                with self.assertRaises(Unreadable):
                    KioskGame.choose(game, page, action)
        game._click_at_cursor.assert_not_called()

    def test_misread_apostrophe_retries_full_panel_before_paging_to_lexie(self):
        game = Mock()
        page = comparison(PAIR.donor)
        page.comparison = KioskPage((comparison_frame()[76:1099, 211:751],))
        header = ['LIL" SASHA', LEXIE.body]
        full = ["LIL' SASHA", LEXIE.body, "TALENTS 4/5", "FIRE-GIVER", "SPELL-PROOF",
                "SPELL-DEFYING", "ARMOR BREAKER", "MY PET"]
        lexie = comparison(PAIR.donor)
        with patch("src.utils.pet_kiosk._lines", side_effect=[header, full]), \
                patch("src.utils.pet_kiosk._text", return_value="254 249 259 259 250"), \
                patch("src.utils.partner_search._wait", return_value=lexie):
            self.assertEqual(_select_parent(game, page, LEXIE, Mock()), (lexie, PAIR.owned))
            game.choose.assert_called_once_with(page, "next parent")
        with patch("src.utils.pet_kiosk._lines", side_effect=[header, full[:-1] + ["KIOSK PET"]]):
            with self.assertRaisesRegex(Unreadable, "kiosk labels"):
                page.comparison.owned_key()

    def test_parent_mismatch_and_stuck_page_stop(self):
        game = Mock()
        page = comparison(PAIR.donor)
        with self.assertRaisesRegex(Unreadable, "stats or talents"):
            _select_parent(game, page, replace(LEXIE, caps=(255, *LEXIE.caps[1:])), Mock())
        with self.assertRaises(Unreadable):
            _wait(game, Mock(return_value=page), "next donor", page)
        game.choose.assert_not_called()

    def test_identical_young_leos_before_perfect_match(self):
        own = replace(PAIR.owned, talents=("Fire-Giver", "Spell-Proof", "Fire-Dealer", "Armor Breaker"))
        leo = replace(PAIR.donor, talents=("Pain-Giver", "Fire-Dealer", "Mighty", "Armor Breaker",
                                          "Armor Piercer"))
        duplicate = comparison(leo, own)
        better = comparison(PAIR.donor, own)
        other = comparison(replace(leo, name="Other"), own)
        # The first listing can reappear before a run of lookalikes. A late
        # change after two identical frames should still beat the old page.
        game, trace = Mock(), Mock()
        pages = [duplicate, other] + [duplicate]*10 + [better]
        game.frame.side_effect = ([other]*2 + [duplicate]*2 + [duplicate]*4*9 +
                                  [duplicate]*2 + [better]*4)
        with patch.object(screen, "comparison", side_effect=lambda frame: frame):
            result = _scan(game, pages[0], own, EXAMPLE, (LEO,), Mock(), trace)
        self.assertEqual(result["checked"], len(pages))
        self.assertEqual(result["end"], "full coverage and max stats")
        self.assertEqual([r["matches"] for r in result["top"]], [5, 4, 4])
        self.assertEqual(trace.call_count, len(pages))
        self.assertEqual([c.args[1] for c in game.choose.call_args_list], ["next donor"]*(len(pages)-1))

    def test_identical_donors_stop_at_200_positions_and_rank_once(self):
        game = Mock()
        page = comparison(PAIR.donor)
        with patch.object(screen, "comparison", return_value=page):
            result = _scan(game, page, PAIR.owned, EXAMPLE, (), Mock(), Mock())
        self.assertEqual((result["checked"], result["end"]), (200, "scan limit"))
        self.assertEqual(len(result["top"]), 1)
        self.assertEqual([c.args[1] for c in game.choose.call_args_list], ["next donor"]*199)

    def test_return_across_duplicates_to_nearest_best(self):
        game = Mock()
        best = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, talents=("Gold Miner", "Huge Energy")))
        last = replace(bad, controls={"previous donor": (5, 40)})
        game.frame.side_effect = [best]*4 + [bad]*2 + [last]*4 + [bad]*4 + [best]*4
        with patch.object(screen, "comparison", side_effect=lambda frame: frame):
            result = _scan(game, best, PAIR.owned, EXAMPLE, (), Mock(), Mock())
        self.assertEqual((result["checked"], result["end"]), (4, "no next arrow"))
        self.assertEqual([c.args[1] for c in game.choose.call_args_list],
                         ["next donor"]*3 + ["previous donor"]*2)

    def test_repeated_donor_still_requires_clear_panel_and_same_parent(self):
        page = comparison(PAIR.donor)
        changed = comparison(PAIR.donor, replace(PAIR.owned, name="Other"))
        for live, reason in ((None, "next kiosk listing"), (replace(page, tooltip="next donor"),
                              "next kiosk listing"), (changed, "parent changed")):
            game = Mock()
            with patch.object(screen, "comparison", return_value=live), self.assertRaisesRegex(Unreadable, reason):
                _scan(game, page, PAIR.owned, EXAMPLE, (), Mock(), Mock())
            game.choose.assert_called_once_with(page, "next donor")

    def test_repeated_first_listing_does_not_end_scan(self):
        good = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, name="Other", talents=("Gold Miner", "Huge Energy")))
        game = Mock()
        with patch("src.utils.partner_search._wait", side_effect=[good, bad, good, good]):
            result = _scan(game, bad, PAIR.owned, EXAMPLE, (LEO,), Mock(), Mock(), limit=3)
        self.assertEqual(result["checked"], 3)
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

    def test_best_match_repeated_at_limit_needs_no_return_clicks(self):
        good = comparison(PAIR.donor)
        bad = comparison(replace(PAIR.donor, name="Other", talents=("Gold Miner", "Huge Energy")))
        game = Mock()
        with patch("src.utils.partner_search._wait", side_effect=[bad, good, good]):
            result = _scan(game, good, PAIR.owned, EXAMPLE, (), Mock(), Mock(), limit=3)
        self.assertEqual(result["top"][0]["name"], LEO.name)
        self.assertEqual([c.args[1] for c in game.choose.call_args_list], ["next donor", "next donor"])
