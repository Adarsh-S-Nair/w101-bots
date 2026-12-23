"""Replay only synthetic inventory transitions. Never send input to a game."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.automation import garden_backpack as bag_check
from src.automation import seed_preview as preview
from src.launcher_activity import parse_event
from src.utils import quick_sell as qs


class ReaderTests(unittest.TestCase):
    def test_verified_seed_labels_and_lookalikes(self):
        for name, label in qs.labels().items():
            self.assertEqual(qs.identify(np.pad(label, 3)), name)
        names = ("Evil Snow Peas", "Evil Magma Peas", "Dandelion", "Orange Dandelion",
                 "Pink Dandelion", "Couch Potatoes", None)
        self.assertEqual(qs.wanted(names), (True, False, True, True, False, False, False))
        with patch.object(qs, "_text", return_value="COUCH POTAT0ES"):
            self.assertEqual(qs.identify(np.zeros((34,443), np.uint8)), "Couch Potatoes")
        with patch.object(qs, "_text", return_value="AN UNKNOWN ITEM"):
            self.assertIsNone(qs.identify(np.zeros((34,443), np.uint8)))
        with patch.object(qs, "_text", return_value="EVIL MAGMA PEAS"):
            self.assertIsNone(qs.identify(np.zeros((34,443), np.uint8)))
        self.assertEqual(qs.wanted(("Unknown Item", "Couch Potatoes", None), ()), (False,)*3)

    def test_seed_tab_and_exact_crowns_modal_required(self):
        f = np.zeros((1440,3440,3), np.uint8)
        refs = qs.references()
        f[570:623,1585:1850] = refs["select"][:, :, None]
        f[855:909,1618:1846] = refs["yes"][:, :, None]
        f[680:768:2,1346:2091:2] = refs["question"][:, :, None]
        self.assertIsNone(qs.screen(f))
        f[282:427,1932:2057] = refs["dim"][:, :, None]
        self.assertEqual(qs.screen(f), "include")
        f[680:768,1346:2091] = 0
        self.assertIsNone(qs.screen(f))
        self.assertFalse(qs.same_panel(f, f, "include"))

    def test_no_sell_target_even_at_limits(self):
        for name in (*preview.CONTROLS, *range(10)):
            x, y = preview.target(name)
            self.assertFalse(1090 <= x <= 1570 and 1070 <= y <= 1140)
        for invalid in ("sell", -1, 10):
            with self.assertRaises(KeyError):
                preview.target(invalid)

    def test_interrupted_or_wrong_screen_never_clicks(self):
        ui = preview.SeedPreview(Mock(), Mock(), Mock(), (0, 0))
        with patch.object(preview, "click") as click, patch.object(qs, "screen", return_value="gear"):
            with self.assertRaises(RuntimeError):
                ui.press("include", "include", lambda f: True)
            with patch.object(qs, "same_panel", return_value=False):
                with self.assertRaises(RuntimeError):
                    ui.press("gear", "gear", lambda f: True)
            click.assert_not_called()


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.bag = qs.Backpack(187, 180)
        self.pages = [("Angel Oak",)*10 for _ in range(7)] + [("Baby Carrots",)*9]
        self.pages[3] = ("Desparagus",)*2 + ("Evil Magma Peas",)*5 + ("Evil Snow Peas",)*3
        self.pages[5] = ("Ivy League",)*6 + ("Pink Dandelion",) + ("Pink Huckleberries",)*3
        self.checks = [[False]*len(p) for p in self.pages]
        self.number = 0
        self.actions = []
        self.ui = preview.SeedPreview(Mock(), Mock(), Mock(), (0,0))
        self.ui.see = Mock(return_value=np.zeros((1440,3440,3), np.uint8))
        self.ui.press = self.press
        readers = patch.multiple(qs, quick_bag=lambda f: self.bag, match=lambda *a: True,
            screen=lambda f: "include",
            seed_names=lambda f, count: self.pages[self.number],
            boxes=lambda f: tuple(self.checks[self.number]),
            page_number=lambda f: (self.number+1, len(self.pages)),
            selected_count=lambda f: sum(map(sum, self.checks)))
        readers.start()
        self.addCleanup(readers.stop)

    def press(self, action, expected, verify):
        self.assertTrue(verify(self.ui.see(expected)))
        self.actions.append(action)
        if action == "next":
            self.number += 1
        elif action == "prev":
            self.number -= 1
        elif action == "include":
            self.assertEqual(self.actions[-2], "all")
            self.checks = [[True]*len(p) for p in self.pages]
        elif action != "all":
            self.assertTrue(self.checks[self.number][action])
            self.checks[self.number][action] = False

    def test_custom_keep_applies_to_each_page_and_the_review(self):
        self.ui.keep = frozenset(("Couch Potatoes", "Evil Snow Peas", "Baby Carrots"))
        result = self.ui.stage(self.bag)
        self.assertEqual(result.keep, self.ui.keep)
        self.assertEqual(result.selected, 79 - 3 - 9)
        self.assertEqual(self.checks[3], [True]*7 + [False]*3)
        self.assertTrue(self.checks[5][6])
        self.assertFalse(any(self.checks[-1]))

    def test_one_page_never_uses_an_arrow(self):
        for names in (("Angel Oak",), qs.KEEP, ("Angel Oak", *qs.KEEP, None), ("Baby Carrots",)*10):
            with self.subTest(names=names):
                self.pages = [names]
                self.checks = [[False]*len(names)]
                self.actions.clear()
                result = self.ui.stage(self.bag)
                self.assertEqual(result.pages, (names,))
                self.assertEqual(result.selected, sum(qs.wanted(names)))
                self.assertEqual(tuple(self.checks[0]), qs.wanted(names))
                self.assertNotIn("next", self.actions)
                self.assertNotIn("prev", self.actions)

    def test_one_forward_pass_with_duplicate_exclusions(self):
        result = self.ui.stage(self.bag)
        self.assertEqual(result.selected, 73)
        self.assertEqual(self.checks[3], [True]*2 + [False]*5 + [True]*3)
        self.assertFalse(self.checks[5][6])
        self.assertEqual(self.actions[:2], ["all", "include"])
        self.assertEqual(self.actions.count("next"), 7)
        self.assertNotIn("prev", self.actions)
        self.assertEqual(self.actions.count("include"), 1)
        paused = preview.ReviewPending(result, 76)
        self.assertEqual((paused.selected, paused.kept, paused.short), (73,6,3))
        event = parse_event("[W101:WARNING:gardening_automation:151] Seed review selected=73 kept=6 short=3")
        self.assertEqual(event.code, "garden.seed_review")
        self.assertIn("3 more", event.detail)

    def test_unknown_and_couch_potatoes_also_cleared(self):
        self.pages[0] = ("Couch Potatoes", None) + ("Dandelion",)*8
        self.assertEqual(self.ui.stage(self.bag).selected, 71)
        self.assertEqual(self.checks[0][:2], [False, False])

    def test_checked_row_on_later_page_blocks_all(self):
        self.checks[2][1] = True
        with self.assertRaisesRegex(RuntimeError, "unselected"):
            self.ui.stage(self.bag)
        self.assertNotIn("all", self.actions)

    def test_one_page_without_crowns_prompt(self):
        self.pages = [("Angel Oak", "Pink Dandelion")]
        self.checks = [[False, False]]
        def direct(action, *args):
            self.press(action, *args)
            if action == "all":
                self.checks = [[True, True]]
        self.ui.press = direct
        with patch.object(qs, "screen", return_value="seeds"):
            self.assertEqual(self.ui.stage(self.bag).selected, 1)
        self.assertEqual(self.actions, ["all", 1])
        self.assertEqual(self.checks, [[True, False]])

    def test_missed_selection_on_last_page_blocks_review(self):
        def partial(action, *args):
            self.press(action, *args)
            if action == "include":
                self.checks[-1][-1] = False
        self.ui.press = partial
        with self.assertRaisesRegex(RuntimeError, "Expected every seed selected"):
            self.ui.stage(self.bag)

    def test_reverted_uncheck_on_previous_page_fails_final_total(self):
        def revert(action, *args):
            self.press(action, *args)
            if action == "next" and self.number == 4:
                self.checks[3][2] = True
        self.ui.press = revert
        with self.assertRaisesRegex(RuntimeError, "Final Quick Sell totals"):
            self.ui.stage(self.bag)

    def test_missed_uncheck_stops_before_review(self):
        self.ui.press = lambda k, *args: None if isinstance(k, int) else self.press(k, *args)
        with self.assertRaisesRegex(RuntimeError, "checkmarks changed"):
            self.ui.stage(self.bag)

    @patch.object(bag_check, "_toggle")
    @patch.object(bag_check, "travel_state", return_value="house")
    @patch.object(bag_check, "_confirmed_count")
    @patch.object(bag_check, "SeedPreview")
    def test_shortfall_leaves_quick_sell_open(self, factory, count, travel, toggle):
        count.return_value = self.bag
        factory.return_value.stage.return_value = preview.Review(tuple(self.pages), 73)
        with patch.object(bag_check, "local_folder", return_value=None), self.assertRaises(preview.ReviewPending):
            bag_check._check(self.ui.see, Mock(), Mock(), (0,0), 69, preview=True)
        toggle.assert_called_once()
        factory.return_value.open.assert_called_once_with(self.bag)
        factory.return_value.stage.assert_called_once_with(self.bag)
