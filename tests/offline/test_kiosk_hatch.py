"""Paid kiosk clicks with synthetic panels and a simulated mouse only."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, call, patch

import numpy as np

from src.pet_builds import EXAMPLE
from src.utils import kiosk_hatch as hatch, kiosk_screen as screen
from src.utils.partner_search import _scan
from src.utils.pet_menu import Unreadable
from tests.offline.test_partner_search import comparison
from tests.offline.test_pet_kiosk import PAIR, comparison as comparison_frame


def stamp(image, mask, x, y, color):
    h, w = mask.shape
    image[y-h//2:y+h//2, x-w//2:x+w//2][mask != 0] = color


def screens():
    offer = comparison_frame()
    image = offer[76:, 211:]
    for name, x in (("mine", 73), ("theirs", 1113)):
        image[250:294, x-72:x+72] = 0
        stamp(image, screen.masks()[name], x, 272, 255)
    for dx in (0, 638):
        image[12:30, dx+100:dx+350] = 200
        image[920:945, dx+110:dx+340] = (0, 255, 255)
    for name, x, y in (("cost", 88, 1070), ("price", 268, 1070), ("hatch", 478, 1071)):
        stamp(image, hatch.masks()[name], x, y, (0, 255, 255))
    prompt = (offer*.65).astype(np.uint8)
    image = prompt[76:, 211:]
    image[380:690, 180:990] = 170
    for name, x, y in (("title", 586, 429), ("question", 586, 535),
                       ("amount", 611, 582), ("gold", 717, 583)):
        stamp(image, hatch.masks()[name], x, y, 0)
    for name, x in (("yes", 601), ("no", 850)):
        stamp(image, hatch.masks()[name], x, 714, (0, 255, 255))
    alert = (offer*.65).astype(np.uint8)
    image = alert[76:, 211:]
    image[326:780, 170:1000] = 170
    stamp(image, hatch.masks()["exclusive_title"], 584, 380, 0)
    stamp(image, hatch.masks()["exclusive_warning"], 586, 558, 0)
    for name, x in (("yes", 601), ("no", 850)):
        stamp(image, hatch.masks()[name], x, 762, (0, 255, 255))
    return offer, prompt, alert


class HatchTests(TestCase):
    def setUp(self):
        self.offer, self.prompt, self.alert = screens()
        self.page = screen.comparison(self.offer)
        self.game = Mock(area=(100, 50, 1600, 1200))
        self.trace = Mock()

    def submit(self, frames, reads=("45000", "pets for 45000 gold?")):
        self.game.frame.side_effect = frames
        with patch.object(hatch, "_text", side_effect=reads):
            hatch.submit_hatch(self.game, self.page, Mock(), self.trace)

    def test_paid_clicks_once_each_with_hover_and_delayed_dialog(self):
        a, b = self.offer, self.prompt
        highlights = []
        for frame, x, y in ((a, 478, 1071), (b, 601, 714)):
            hover = frame.copy()
            region = hover[76+y-22:76+y+22, 211+x-75:211+x+75]
            region[region[:, :, 1] == 255] = 255
            highlights.append(hover)
        self.submit([a, highlights[0], a, b, highlights[1], b] + [a]*10)
        self.assertEqual(self.game._click_at_cursor.call_args_list, [call((789, 1197)), call((912, 840))])
        self.trace.assert_called_with(hatch="submitted", gold=45000)

    def test_delayed_exclusive_alert_clicks_lower_yes_once_then_waits_for_close(self):
        a, b, c = self.offer, self.prompt, self.alert
        hover = c.copy()
        region = hover[76+742:76+782, 211+565:211+635]
        region[region[:, :, 1] == 255] = 255
        self.submit([a, a, b, b, b] + [a]*5 + [c, hover, c, c, a, a, a])
        self.assertEqual(self.game._click_at_cursor.call_args_list,
                         [call((789, 1197)), call((912, 840)), call((912, 888))])
        self.assertEqual([c.kwargs["hatch"] for c in self.trace.call_args_list],
                         ["confirming", "exclusive_confirming", "exclusive_confirmed", "submitted"])

    def test_exclusive_alert_needs_original_gold_prompt_first(self):
        with self.assertRaisesRegex(Unreadable, "Hatchmaking prompt"):
            self.submit([self.offer]*2 + [self.alert]*18)
        self.game._click_at_cursor.assert_called_once()
        self.trace.assert_not_called()

    def test_changed_exclusive_alert_blocks_second_yes(self):
        a, b, c = self.offer, self.prompt, self.alert
        for area in (np.s_[345:415, 325:845], np.s_[450:665, 205:965], np.s_[740:782, 560:640],
                     np.s_[740:782, 810:890], np.s_[1050:1092, 303:322], np.s_[10:33, 735:995],
                     np.s_[805:1019, 661:1101]):
            with self.subTest(area=area):
                changed = c.copy()
                changed[76:, 211:][area] = 0
                self.game.reset_mock()
                with self.assertRaisesRegex(Unreadable, "Alert changed"):
                    self.submit([a, a, b, b, c, changed])
                self.assertEqual(self.game._click_at_cursor.call_count, 2)
                self.trace.assert_called_once_with(hatch="confirming", gold=45000)
                self.trace.reset_mock()

    def test_unclear_or_stuck_exclusive_alert_never_retries_or_reports_submission(self):
        a, b, c = self.offer, self.prompt, self.alert
        unknown = c.copy()
        unknown[76+345:76+665, 211+205:211+965] = 170
        for frames, clicks in (([unknown]*20, 2), ([c]*22, 3)):
            self.game.reset_mock()
            self.trace.reset_mock()
            with self.assertRaises(Unreadable):
                self.submit([a, a, b, b] + frames)
            self.assertEqual(self.game._click_at_cursor.call_count, clicks)
            self.assertNotIn(call(hatch="submitted", gold=45000), self.trace.call_args_list)

    def test_wrong_price_changed_donor_or_disabled_button_blocks_hatch(self):
        a = self.offer
        for area in (np.s_[1050:1092, 200:340], np.s_[1040:1100, 390:560], np.s_[390:410, 740:810]):
            changed = a.copy()
            changed[76:, 211:][area] = 0
            with self.assertRaises(Unreadable):
                self.submit([a, changed])
        with self.assertRaises(Unreadable):
            self.submit([a], ["45001"])
        self.game._click_at_cursor.assert_not_called()

    def test_wrong_currency_changed_confirmation_or_missing_dialog_blocks_yes(self):
        a, b = self.offer, self.prompt
        for area in (np.s_[405:454, 400:770], np.s_[560:605, 550:670], np.s_[694:734, 565:635],
                     np.s_[694:734, 815:885], np.s_[10:33, 735:995]):
            changed = b.copy()
            changed[76:, 211:][area] = 0
            self.game.reset_mock()
            with self.assertRaises(Unreadable):
                self.submit([a, a, b, changed])
            self.game._click_at_cursor.assert_called_once()
        for frames, text in (([a]*20, ""), ([a, a, b], "pets for 45000 crowns?")):
            self.game.reset_mock()
            with self.assertRaises(Unreadable):
                self.submit(frames, ["45000", text])
            self.game._click_at_cursor.assert_called_once()
        self.trace.assert_not_called()

    def test_stuck_confirmation_never_retries_yes(self):
        with self.assertRaisesRegex(Unreadable, "clicked once"):
            self.submit([self.offer]*2 + [self.prompt]*22)
        self.assertEqual(self.game._click_at_cursor.call_count, 2)

    def test_only_perfect_verified_match_with_explicit_price_can_hatch(self):
        perfect = replace(PAIR.owned, talents=("Fire-Giver", "Spell-Proof", "Fire-Dealer", "Armor Breaker"))
        for own, budget, allowed in ((PAIR.owned, 45000, False), (perfect, None, False),
                                     (perfect, 50000, False), (perfect, 45000, True)):
            page = comparison(PAIR.donor, own)
            with patch.object(screen, "comparison", return_value=page), \
                    patch("src.utils.partner_search.submit_hatch") as submit:
                result = _scan(self.game, page, own, EXAMPLE, (), Mock(), self.trace, limit=1, hatch_gold=budget)
                self.assertEqual(submit.call_count, int(allowed))
                self.assertEqual(result.get("hatchGold"), 45000 if allowed else None)
