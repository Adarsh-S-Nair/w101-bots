"""Offline seed sale checks. No game or real clicks."""
import unittest
from itertools import chain, repeat
from unittest.mock import Mock, call, patch

import numpy as np

from src.automation import seed_preview, seed_sale, garden_backpack
from src.utils import quick_sell as qs
from src.utils.backpack import Backpack
from src.utils.garden_recovery import wait_for_responsive_frames
from src.launcher_activity import parse_event


class SellReaderTests(unittest.TestCase):
    def test_idle_and_hover_ink_ignore_gold_glow_and_gray_text(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        button = frame[1082:1125, 1115:1548]
        letters = np.zeros(button.shape[:2], np.uint8)
        letters[7:35, 65:370:2] = 255
        for color, expected in (((0, 255, 255), 73), ((255, 255, 255), 73), ((150,)*3, None)):
            button[letters > 0] = color
            if color[0] == 255:
                button[:2] = (0, 255, 255)
            with self.subTest(color=color), patch.object(qs, "_text", side_effect=lambda mask:
                    "SELL 73 FOR 8760" if np.array_equal(mask, letters) else ""):
                self.assertEqual(qs.selected_count(frame), expected)

    def test_confirmation_rows_require_only_seed_categories_and_matching_totals(self):
        frame = np.full((1440, 3440, 3), 180, np.uint8)
        frame[1077:1112, 1580:1860] = (45, 50, 150)
        for y in qs._ROWS:
            for x in (1745, 1974):
                frame[y-10:y+11, x-8:x+8] = 0
        labels = "\n".join(qs._LABELS)
        numbers = "0 0 0 0 62 7110 11 1650 0 0 0 0 0 0 0 0 73 8760"
        with patch.object(qs, "_text", side_effect=[labels, numbers]):
            self.assertEqual(qs.sale_confirmation(frame), qs.SaleSummary((73, 8760), 11))
        with patch.object(qs, "_text", return_value=labels.replace("FURNITURE", "PETS")):
            self.assertIsNone(qs.sale_confirmation(frame))
        for invalid in ("1 1 " + numbers[4:], numbers.replace("7110", "7000"), numbers.replace("62", "61")):
            with patch.object(qs, "_text", side_effect=[labels, invalid]), self.assertRaises(ValueError):
                qs.sale_confirmation(frame)
        with patch.object(qs, "_text", side_effect=[labels, numbers[:-5]]):
            self.assertIsNone(qs.sale_confirmation(frame))

    def test_only_final_crowns_sale_message_is_recognized(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[855:909, 1618:1846] = qs.references()["yes"][:, :, None]
        warning = ("CONFIRMATION\nYou are selling 11 Crowns Items. Are you\n"
                   "sure you want to sell these Crowns Items?")
        with patch.object(qs, "_text", return_value=warning):
            self.assertEqual(qs.crown_sale_count(frame), 11)
        for text in ("SELECT ALL Would you like to include Crowns Items in the selected items?",
                     warning.replace("selling", "buying"), warning.replace("11", "1I")):
            with patch.object(qs, "_text", return_value=text):
                self.assertIsNone(qs.crown_sale_count(frame))
        frame[855:909, 1618:1846] = 0
        with patch.object(qs, "_text", return_value=warning):
            self.assertIsNone(qs.crown_sale_count(frame))


class SeedSaleTests(unittest.TestCase):
    def setUp(self):
        self.before = Backpack(187, 180)
        self.after = Backpack(114, 180)
        self.last = ("Angel Oak",)*3 + ("Evil Magma Peas",)*5 + ("Pink Dandelion",)
        self.review = seed_preview.Review((("Angel Oak",)*10,)*7 + (self.last,), 73)
        self.ui = Mock(x=0, y=0)
        self.ui.see.return_value = "before"
        self.ui.frame.side_effect = ["hover", "old", "after", "after", "after"]
        readers = patch.multiple(qs, screen=lambda f: None if f in ("dialog", "farm", "crowns") else "seeds",
            same_panel=lambda *args: True, sale_offer=lambda f: (73, 8760),
            confirmation_visible=lambda f: f == "dialog", sale_confirmation=lambda f: qs.SaleSummary((73, 8760), 0),
            crown_sale_count=lambda f: 11 if f == "crowns" else None,
            same_crown_warning=lambda a, b: a == b == "crowns",
            same_confirmation=lambda a, b: a == b == "dialog", back_at_plot=lambda f: f == "farm",
            page_number=lambda f: (8, 8), boxes=lambda f: qs.wanted(self.last),
            seed_names=lambda f, n: self.last, sell_disabled=lambda f: f == "after",
            quick_bag=lambda f: self.after if f == "after" else self.before)
        readers.start()
        self.addCleanup(readers.stop)
        click = patch.object(seed_preview, "click")
        self.click = click.start()
        self.addCleanup(click.stop)
        recovery = patch.object(seed_sale, "wait_for_responsive_frames")
        self.recovery = recovery.start()
        self.addCleanup(recovery.stop)

    def sell(self):
        return seed_sale.sell_once(self.ui, self.before, self.review, 69)

    def simulate_lag(self, frames):
        self.now = 0

        def advance(seconds):
            self.now += seconds

        self.ui.wait.side_effect = advance
        self.recovery.side_effect = lambda capture, wait, clear: wait_for_responsive_frames(
            capture, wait, clear, clock=lambda: self.now)
        self.ui.frame.side_effect = chain(["hover", "dialog", "dialog", "crowns", "crowns"], frames)
        screen = qs.screen
        for name, reader in (
            ("screen", lambda f: None if isinstance(f, np.ndarray) else "book" if f == "book" else screen(f)),
            ("back_at_plot", lambda f: f[0, 0, 0] == 0 if isinstance(f, np.ndarray) else f == "farm"),
            ("sale_confirmation", lambda f: qs.SaleSummary((73, 8760), 11)),
        ):
            override = patch.object(qs, name, reader)
            override.start()
            self.addCleanup(override.stop)

    def test_lingering_warning_then_freeze_delays_reopening_and_reading(self):
        still = np.zeros((80, 80, 3), np.uint8)
        moving = still.copy()
        moving[16:32, 16:32] = 200
        # Moving background behind a dialog, 12 seconds frozen, then steady motion.
        self.simulate_lag([still + 1, moving + 1]*10 + [still]*80 + [still, moving]*8
                          + ["farm", "farm", "book", "book"])
        reopened = []
        with patch.object(seed_sale, "read_backpack", return_value=self.after) as read:
            result = seed_sale.sell_once(self.ui, self.before, self.review, 69,
                                         reopen=lambda: reopened.append(self.now))
        self.assertEqual(len(reopened), 1)
        self.assertGreater(reopened[0], 17)
        self.assertEqual(read.call_args_list, [call("book"), call("book")])
        self.assertEqual(result.after, self.after)
        self.assertEqual(self.click.call_count, 3)

    def test_frozen_after_crowns_times_out_without_opening_reading_or_reselling(self):
        self.simulate_lag(repeat(np.zeros((80, 80, 3), np.uint8)))
        reopen = Mock()
        with patch.object(seed_sale, "read_backpack") as read, patch.object(qs, "quick_bag", wraps=qs.quick_bag) as quick, \
                self.assertLogs("w101_bot", "WARNING") as logs, self.assertRaises(seed_sale.UnverifiedSale):
            seed_sale.sell_once(self.ui, self.before, self.review, 69, reopen=reopen)
        self.assertGreaterEqual(self.now, 65)
        self.assertEqual(parse_event(logs.records[0].getMessage()).code, "garden.sale_timeout")
        reopen.assert_not_called()
        read.assert_not_called()
        self.assertEqual(quick.call_args_list, [call("before"), call("hover")])
        self.assertEqual(self.click.call_count, 3)

    def test_intermediate_counts_logged_but_only_expected_drop_verified(self):
        self.ui.frame.side_effect = ["hover", "dialog", "dialog"] + ["after"]*4
        partial = Backpack(145, 180)
        with patch.object(qs, "quick_bag", side_effect=[self.before, self.before, partial, partial,
                                                       self.after, self.after]), self.assertLogs("w101_bot") as logs:
            self.assertEqual(self.sell().after, self.after)
        self.assertEqual([r.getMessage() for r in logs.records[-2:]],
                         ["Backpack sample after Sell 145/180", "Backpack sample after Sell 114/180"])
        self.click.assert_has_calls([call(), call()])

    def test_fresh_selection_sold_once_waits_for_two_matching_reads(self):
        result = self.sell()
        self.click.assert_called_once_with()
        self.assertEqual(result, seed_sale.SaleResult(self.before, self.after, 69))
        self.assertEqual(result.after.shortfall(69), 3)
        self.assertEqual(self.ui.frame.call_count, 5)
        self.recovery.assert_called_once_with(self.ui.frame, self.ui.wait, seed_sale._sale_clear)

    def test_normal_book_after_sell(self):
        with patch.object(qs, "screen", lambda f: "book" if f == "after" else "seeds"), \
             patch.object(seed_sale, "read_backpack", return_value=self.after) as read:
            self.assertEqual(self.sell().after, self.after)
            self.assertEqual(read.call_count, 2)
        self.click.assert_called_once_with()

    def test_transient_unreadable_hover_rechecks_before_single_click(self):
        self.ui.frame.side_effect = ["transition", "hover", "after", "after", "after"]
        with patch.object(qs, "sale_offer", side_effect=[(73, 8760), None, (73, 8760)]):
            self.assertEqual(self.sell().after, self.after)
        self.click.assert_called_once_with()

    def test_hover_count_must_match_and_changed_count_is_not_retried(self):
        for reads in ([(73, 8760), (74, 8760)], [(73, 8760), (0, 0)], [(73, 8760), None, None, None]):
            self.ui.frame.side_effect = ["hover"]*3
            with self.subTest(reads=reads), patch.object(qs, "sale_offer", side_effect=reads):
                with self.assertRaisesRegex(RuntimeError, "mismatch|unreadable"):
                    self.sell()
            self.click.assert_not_called()

    def test_changed_selection_or_wrong_panel_never_clicks(self):
        for field, value in (("sale_offer", (74, 8760)), ("screen", "gear"), ("quick_bag", self.after),
                             ("page_number", (7,8)), ("boxes", (True,)*9),
                             ("seed_names", ("Angel Oak",)*9), ("same_panel", False)):
            with self.subTest(field=field), patch.object(qs, field, return_value=value):
                self.ui.frame.side_effect = ["hover"]
                with self.assertRaises(RuntimeError):
                    self.sell()
        self.click.assert_not_called()

    def test_protected_and_unrecognized_never_authorize_sale(self):
        for name in (*qs.KEEP, None, "Unverified label"):
            self.review = seed_preview.Review(((name,),), 1)
            with self.assertRaisesRegex(RuntimeError, "inventory"):
                self.sell()
        self.click.assert_not_called()

    def test_custom_list_controls_inventory_and_last_page_verification(self):
        keep = frozenset(("Couch Potatoes", "Angel Oak", "Pink Dandelion"))
        self.last = ("Evil Magma Peas",)*3 + ("Angel Oak",)*5 + ("Pink Dandelion",)
        self.review = seed_preview.Review((("Baby Carrots",)*10,)*7 + (self.last,), 73, keep)
        with self.assertRaisesRegex(RuntimeError, "checkmarks"):
            self.sell()  # Old default checkboxes must not authorize the new selection.
        self.click.assert_not_called()
        with patch.object(qs, "boxes", return_value=(True,)*3 + (False,)*6):
            self.assertEqual(self.sell().after, self.after)
        self.click.assert_called_once_with()

    def test_changed_offer_before_confirmation_stops_first_click(self):
        with patch.object(qs, "sale_offer", side_effect=[(73, 8760), (73, 8750)]):
            with self.assertRaisesRegex(RuntimeError, "gold changed"):
                self.sell()
        self.click.assert_not_called()

    def test_confirmation_then_two_fresh_reads_no_double_confirm(self):
        self.ui.frame.side_effect = ["hover", "old", "dialog", "dialog", "dialog", "old", "after", "after"]
        with self.assertLogs("w101_bot", "INFO") as logs:
            self.assertEqual(self.sell().after, self.after)
        self.assertEqual(self.ui.frame.call_count, 8)
        self.assertEqual(self.ui.move.call_args_list, [call((1124,1115), .18), call((1610,1094), .18)])
        self.assertEqual(self.click.call_count, 2)
        self.assertEqual([parse_event(r.getMessage()).code for r in logs.records],
                         ["garden.selling", "garden.sale_confirm", "garden.sale_wait", "garden.sale_sample"])

    def test_reopen_backpack_once_only_when_dialog_closed_at_plot(self):
        self.ui.frame.side_effect = ["hover", "dialog", "dialog", "dialog", "farm", "farm", "farm",
                                     "after", "after"]
        reopen = Mock()
        with patch.object(qs, "screen", lambda f: "book" if f == "after" else
                          "seeds" if f in ("before", "hover") else None), \
             patch.object(seed_sale, "read_backpack", return_value=self.after):
            result = seed_sale.sell_once(self.ui, self.before, self.review, 69, reopen=reopen)
        self.assertEqual(result.after, self.after)
        reopen.assert_called_once_with()
        self.assertEqual(self.click.call_count, 2)

    def test_crowns_yes_once_then_verify_backpack_despite_lingering_dialog(self):
        self.ui.frame.side_effect = ["hover", "dialog", "dialog", "dialog", "crowns", "crowns",
                                     "crowns", "old", "after", "after"]
        with patch.object(qs, "sale_confirmation", return_value=qs.SaleSummary((73, 8760), 11)), \
                self.assertLogs("w101_bot", "INFO") as logs:
            self.assertEqual(self.sell().after, self.after)
        self.ui.move.assert_called_with((1660, 880), .18)
        self.assertEqual(self.click.call_count, 3)
        self.assertEqual(self.ui.frame.call_count, 10)
        self.assertIn("garden.sale_crowns", [parse_event(r.getMessage()).code for r in logs.records])

    def test_wrong_missing_or_changed_crowns_prompt_never_clicks_yes(self):
        for expected, frames in ((10, ["crowns"]), (11, ["dialog"]*20), (11, ["crowns", "farm"])):
            self.ui.frame.side_effect = ["hover", "dialog", "dialog"] + frames
            self.click.reset_mock()
            summary = qs.SaleSummary((73, 8760), expected)
            with patch.object(qs, "sale_confirmation", return_value=summary), \
                    self.assertLogs("w101_bot", "ERROR"), self.assertRaises(seed_sale.UnverifiedSale):
                self.sell()
            self.assertEqual(self.click.call_count, 2)

    def test_wrong_total_or_changed_confirmation_stops_at_first_click(self):
        for offer, fresh in ((None, "dialog"), ((72,8760), "dialog"), ((73,8750), "dialog"),
                             ((73,8760), "farm")):
            self.ui.frame.side_effect = ["hover", "dialog", fresh]
            self.click.reset_mock()
            summary = qs.SaleSummary(offer, 0) if offer else None
            with self.subTest(offer=offer, fresh=fresh), patch.object(qs, "sale_confirmation", return_value=summary), \
                 self.assertLogs("w101_bot", "ERROR"), self.assertRaises(seed_sale.UnverifiedSale):
                self.sell()
            self.click.assert_called_once_with()

    def test_unverified_results_never_repeat_sell(self):
        for value in (self.before, Backpack(113, 180), Backpack(114, 200), None):
            self.ui.frame.side_effect = ["hover"] + ["after"]*61
            self.after = value
            self.click.reset_mock()
            with self.assertRaises(seed_sale.UnverifiedSale), self.assertLogs("w101_bot", "ERROR") as logs:
                self.sell()
            self.click.assert_called_once_with()
            self.assertEqual(parse_event(logs.records[-1].getMessage()).code, "garden.sale_unverified")

    @patch.object(garden_backpack, "_toggle")
    @patch.object(garden_backpack, "backpack_open", return_value=False)
    @patch.object(garden_backpack, "travel_state", return_value="house")
    @patch.object(garden_backpack, "_confirmed_count")
    @patch.object(garden_backpack, "SeedPreview")
    def test_manual_check_uses_fresh_stage_and_leaves_game_open(self, factory, count, *_):
        location = patch.object(garden_backpack, "local_folder", return_value=None)
        location.start()
        self.addCleanup(location.stop)
        count.return_value = self.before
        factory.return_value = self.ui
        self.ui.stage.return_value = self.review
        frame = Mock(return_value=Mock())
        frame.return_value.__getitem__ = Mock()
        with patch.object(garden_backpack, "load_keep", side_effect=ValueError()), \
                self.assertLogs("w101_bot", "ERROR"), self.assertRaisesRegex(RuntimeError, "keep list"):
            garden_backpack._check(frame, Mock(), Mock(), (0, 0), 69, sell=True)
        factory.assert_not_called()
        with patch.object(garden_backpack, "load_keep", side_effect=[self.review.keep, frozenset()]), \
                self.assertRaisesRegex(RuntimeError, "settings changed"):
            garden_backpack._check(frame, Mock(), Mock(), (0, 0), 69, sell=True)
        self.click.assert_not_called()
        self.ui.reset_mock()
        result = garden_backpack._check(frame, Mock(), Mock(), (0, 0), 69, sell=True)
        self.assertEqual(factory.call_args.kwargs["keep"], self.review.keep)
        self.assertEqual(result.after, self.after)
        self.ui.open.assert_called_once_with(self.before)
        self.ui.stage.assert_called_once_with(self.before)
        self.click.assert_called_once_with()
        self.ui.stage.return_value = seed_preview.Review((qs.KEEP,), 0)
        with self.assertRaises(seed_preview.ReviewPending):
            garden_backpack._check(frame, Mock(), Mock(), (0, 0), 69, sell=True)
        self.click.assert_called_once_with()
