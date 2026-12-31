"""Offline tray, selection and replay checks. No game inputs or live data."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.energy import TrainingBudget
from src.utils.garden_cursor import PointerInterrupted
from src.utils.pet_menu import Unreadable
from src.utils.pet_snacks import FEED, SNACKS, Panel, Snack, _badge_counts, _count, choose
from src.utils.pet_training import SkipOffer, TalentCheck, feed_once, resume_selection, train_batch
from tests.offline.test_pet_strategy import LUCKY


def tray(counts, selected=None):
    return tuple(Snack(name, x, n, i == selected)
                 for i, (name, x, n) in enumerate(zip(SNACKS, (132, 341, 556), counts)))


class SnackTests(unittest.TestCase):
    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_movement_before_selection_and_feed_and_during_reward(self, locate, stats):
        before, selected, reward = Mock(), Mock(), Mock()
        before.point.return_value = selected.point.return_value = (341, 800)
        before.snacks.return_value = tray((83, 84, 84))
        before.button.return_value = None
        selected.snacks.return_value = tray((83, 84, 84), 1)
        selected.button.return_value = (979, 1005)
        reward.snack_gain.return_value = 45
        locate.side_effect = [before, before, selected, selected, reward, reward]
        game = Mock(area=(0, 0, 3440, 1440), pause_on_motion=True)
        game.move.side_effect = [PointerInterrupted("card"), None, PointerInterrupted("feed"), None]
        game.frame.side_effect = [Mock()]*4 + [PointerInterrupted("after feed"), Mock(), Mock()]
        updated, snack, _ = feed_once(game, LUCKY, Mock())
        self.assertEqual(updated.xp, LUCKY.xp + 45)
        self.assertEqual(snack.name, "Captain Canteloupe")
        self.assertEqual(game._recover_cursor.call_count, 3)
        self.assertEqual(game._click_at_cursor.call_args_list, [call((341, 800)), call((979, 1005))])

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_changed_stack_during_pause_blocks_selection(self, locate, stats):
        panel = locate.return_value
        panel.button.return_value = None
        panel.point.return_value = (341, 800)
        panel.snacks.side_effect = [tray((83, 84, 84)), tray((83, 83, 84))]
        game = Mock(area=(0, 0, 3440, 1440), pause_on_motion=True)
        game.move.side_effect = [PointerInterrupted("card"), None]
        with self.assertRaisesRegex(Unreadable, "screen changed"):
            feed_once(game, LUCKY, Mock())
        game._click_at_cursor.assert_not_called()

    @patch("src.utils.pet_training._panel_stats")
    @patch("src.utils.pet_training.locate")
    def test_one_paid_skip_ignores_animated_xp_while_stats_and_tray_settle(self, locate, stats):
        pet = replace(LUCKY, xp=556, trained=(320, 1, 260, 260, 250))
        expected = tuple(zip(pet.trained, pet.caps))
        offer = SkipOffer((558, 1005), 218, 218, 10, expected)
        before, selected, reward = Mock(), Mock(), Mock()
        before.xp.side_effect = [(n, 2125) for n in (102, 208, 310, 412, 514)]
        before.snacks.side_effect = [Unreadable("Unreadable badge"), tray((81, 81, 82))]
        before.point.return_value = (556, 800)
        before.button.return_value = None
        selected.snacks.side_effect = [Unreadable("Tray moving"), tray((81, 81, 82), 2)]
        selected.button.return_value = (979, 1005)
        reward.button.return_value = (145, 1005)
        reward.snack_gain.side_effect = [40, 41, 41]
        stats.side_effect = [((297, 320), *expected[1:])] + [expected]*5
        locate.side_effect = [None] + [before]*3 + [selected]*2 + [reward]*3
        game = Mock(area=(0, 0, 3440, 1440))
        report, charged, verified = Mock(), Mock(), Mock()
        with patch("src.utils.pet_training.skip_offer", return_value=offer):
            train_batch(game, pet, TrainingBudget(1, 10, 138, 1000, 450, 218), report, charged, verified)
        charged.assert_called_once_with(218, 10)
        verified.assert_called_once_with(replace(pet, xp=597), "Golden Wheat Bread")
        before.xp.assert_not_called()
        reward.xp.assert_not_called()
        self.assertIn("Strength", str(report.call_args_list))
        self.assertEqual(game._click_at_cursor.call_args_list, [
            call((558, 1005)), call((556, 800)), call((979, 1005)), call((145, 1005))])

    @patch("src.utils.pet_training.locate")
    def test_persistent_wrong_stats_never_selects_food(self, locate):
        game = Mock()
        with patch("src.utils.pet_training._panel_stats", return_value=((22, 320),)*5), \
                self.assertRaisesRegex(Unreadable, "Strength"):
            feed_once(game, LUCKY, Mock())
        self.assertEqual(game.frame.call_count, 5)
        locate.return_value.snacks.assert_not_called()
        game._click_at_cursor.assert_not_called()

    @patch("src.utils.pet_snacks._lines")
    def test_only_read_green_snack_bonus_on_right(self, ocr):
        image = np.zeros((1040, 1120, 3), np.uint8)
        panel = Panel(image, 10, 30, .75)
        image[678:705, 198:246] = (0, 255, 0)
        self.assertIsNone(panel.snack_gain())
        ocr.assert_not_called()
        image[678:705, 313:383] = (0, 255, 0)
        for text, expected in (("+45", 45), ("+ 102", 102), ("45", None), ("+0", None)):
            ocr.return_value = [text]
            self.assertEqual(panel.snack_gain(), expected)
        ocr.side_effect = Unreadable("Moving bonus")
        self.assertIsNone(panel.snack_gain())

    @patch("src.utils.pet_snacks._lines")
    def test_reward_bar_touching_plus_is_excluded_from_green_bonus(self, ocr):
        image = np.zeros((1040, 1120, 3), np.uint8)
        image[688:695, 280:326] = (45, 215, 35)
        image[678:705, 314:383] = (0, 255, 0)
        ocr.return_value = ["+45"]
        self.assertEqual(Panel(image, 0, 0, 1).snack_gain(), 45)
        field, = ocr.call_args.args[0]
        self.assertFalse(field[:, :34].any())
        self.assertTrue(field[:, 34:].any())

    @patch("src.utils.pet_snacks._text", return_value="781/1050")
    @patch("src.utils.pet_menu._text", return_value="7781/1050")
    @patch("src.utils.pet_snacks._lines", return_value=["7781/1050"])
    def test_impossible_xp_retries_at_double_size(self, lines, normal, text):
        panel = Panel(np.zeros((1040, 1120, 3), np.uint8), 0, 0, 1)
        self.assertEqual(panel.xp(), (781, 1050))
        self.assertEqual(text.call_args.args[0].shape, (76, 496))

    def test_focus_loss_interrupts_recheck_without_input(self):
        game = Mock()
        game.frame.side_effect = [object(), RuntimeError("Focus lost")]
        with patch("src.utils.pet_training.locate", side_effect=Unreadable("Unreadable XP")), \
                self.assertRaisesRegex(RuntimeError, "Focus lost"):
            feed_once(game, LUCKY, Mock())
        game._click_at_cursor.assert_not_called()

    def test_balance_largest_stack_then_leftmost(self):
        counts = [50, 51, 51]
        for expected in (1, 2, 0):
            cards = tray(counts)
            self.assertEqual(choose(cards[::-1]), cards[expected])
            counts[expected] -= 1
        self.assertEqual(counts, [49, 50, 50])
        cards = tray((83, 84, 84))
        self.assertEqual(choose(cards).name, "Captain Canteloupe")
        for invalid in (cards[:2], cards[:2]+cards[:1], tray((0, 5, 6)),
                        (*cards[:2], replace(cards[2], name="Other"))):
            with self.assertRaises(Unreadable):
                choose(invalid)

    def test_post_gardening_stacks_converge_then_rotate(self):
        counts = [94, 111, 104]
        for index in [1]*7 + [1, 2]*10 + [0, 1, 2]*2:
            cards = tray(counts)
            self.assertEqual(choose(cards), cards[index])
            counts[index] -= 1
        self.assertEqual(counts, [92, 92, 92])

    def test_compact_ones_stay_separate_after_ocr_upscaling(self):
        # Three 8x16 digit masks from the bread badge, one pixel apart.
        # The first two bases touch after linear interpolation.
        digits = np.unpackbits(np.array([
            [62,254,254,254,62,62,60,60,60,60,60,60,60,255,255,252],
            [30,126,254,254,30,30,30,30,30,30,30,62,62,255,255,124],
            [31,127,255,254,30,30,30,30,30,30,30,30,30,127,127,124],
        ], dtype=np.uint8)[:, :, None], axis=2) * 255
        field = np.zeros((34, 46), np.uint8)
        for i, digit in enumerate(digits):
            field[8:24, 10+9*i:18+9*i] = digit
            enlarged = cv.resize(field, None, fx=2, fy=2)
            self.assertEqual(_count("1" if not i else "11", enlarged), (1, 11, 111)[i])
        # Both grouped and isolated OCR read this exact bread badge as "HI".
        with patch("src.utils.pet_snacks._lines", side_effect=AssertionError("unexpected OCR")):
            self.assertEqual(_badge_counts([enlarged]), [111])
        field[21:23, 18] = 255  # Truly merged digits must not become 11.
        with self.assertRaises(Unreadable):
            _count("11", cv.resize(field, None, fx=2, fy=2))

    def test_tray_reads_mixed_digits_and_checks_partial_matches_against_ocr(self):
        def badge(text):
            field = np.zeros((68, 92), np.uint8)
            left = 46 - 13*len(text)
            for char in text:
                width = 16 if char == "1" else 22
                if char == "?":
                    field[18:50, left:left+width] = 255
                else:
                    field[18:50, left:left+width] = cv.resize(FEED.masks["digits"][int(char)], (width, 32))
                left += 26
            return field

        with patch("src.utils.pet_snacks._lines") as ocr:
            fields = [badge(n) for n in ("105", "116", "111", "23", "47", "89")]
            self.assertEqual(_badge_counts(fields), [105, 116, 111, 23, 47, 89])
            ocr.assert_not_called()
            uncertain = badge("1?6")
            ocr.return_value = ["116"]
            self.assertEqual(_badge_counts([fields[0], uncertain, fields[2]]), [105, 116, 111])
            ocr.assert_called_once_with([uncertain], retry=True)
            for misread in ("16", "115", "216"):
                ocr.return_value = [misread]
                with self.assertRaises(Unreadable):
                    _badge_counts([uncertain])
            with self.assertRaises(Unreadable):
                _badge_counts([badge("01")])

    def test_repeated_ones_require_distinct_matching_digits(self):
        for digits in ("1", "11", "111", "101"):
            field = np.zeros((34, 46), np.uint8)
            for i, char in enumerate(digits):
                x = 16 + (2*i - len(digits) + 1)*7
                cv.putText(field, char, (x, 24), cv.FONT_HERSHEY_SIMPLEX, .65, 255, 2)
            field = cv.resize(field, None, fx=2, fy=2)
            if digits == "101":
                with self.assertRaises(Unreadable):
                    _count("11", field)
            else:
                self.assertEqual(_count(digits[:2], field), int(digits))

    @patch("src.utils.pet_training.locate")
    @patch("psutil.Process")
    def test_pending_feed_only_applies_to_an_open_tray_in_the_original_game(self, process, locate):
        game = Mock()
        pending = dict(paid=100, selection="saved tray")
        locate.return_value = None
        self.assertIsNone(resume_selection(game, pending))
        process.assert_not_called()
        locate.return_value = Mock()
        process.return_value.create_time.return_value = 101
        with self.assertRaisesRegex(Unreadable, "changed"):
            resume_selection(game, pending)
        process.return_value.create_time.return_value = 99
        self.assertEqual(resume_selection(game, pending), pending["selection"])
        game._click_at_cursor.assert_not_called()

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_batch_rechecks_a_dropped_digit_before_picking_bread(self, locate, stats):
        before, selected, reward = Mock(), Mock(), Mock()
        before.button.return_value = None
        before.point.side_effect = lambda x, y: (x, y)
        before.snacks.side_effect = [tray((94, 112, 105)), tray((94, 11, 105)), tray((94, 111, 105))]
        selected.button.return_value = (979, 1005)
        selected.snacks.side_effect = [tray((94, n, 105), 1) for n in (112, 111)]
        reward.snack_gain.return_value = 45
        reward.button.side_effect = {"again": (563, 1005), "finish": (145, 1005)}.get
        locate.side_effect = [before, selected, reward, reward, before, before, selected, reward, reward]
        game = Mock(area=(0, 0, 3440, 1440))
        verified = Mock()
        with patch("src.utils.pet_training.skip_once", return_value=Mock(energy=130, cost=10, cap=218)):
            train_batch(game, LUCKY, TrainingBudget(2, 10, 40, 1000, 450, 130), Mock(), Mock(), verified)
        self.assertEqual([c.args[1] for c in verified.call_args_list], ["Captain Canteloupe"]*2)
        self.assertEqual(game._click_at_cursor.call_args_list.count(call((341, 800))), 2)
        self.assertNotIn(call((556, 800)), game._click_at_cursor.call_args_list)

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_inconsistent_inventory_stops_without_selecting_another_stack(self, locate, stats):
        game = Mock()
        inventory = dict(zip(SNACKS, (94, 111, 105)))
        locate.return_value.snacks.return_value = tray((94, 11, 105))
        with self.assertRaisesRegex(Unreadable, "expected 111"):
            feed_once(game, LUCKY, Mock(), inventory=inventory)
        game._click_at_cursor.assert_not_called()

    @patch("src.utils.pet_snacks._lines", return_value=["83", "84", "84"])
    def test_hover_and_selection_are_distinct(self, ocr):
        image = np.zeros((1040, 1120, 3), np.uint8)
        panel = Panel(image, 10, 30, .75)
        for card in tray((83, 84, 84)):
            hover = card.x == 341
            x, y, w, h = card.x, 711 if hover else 733, 160 if hover else 128, 22 if hover else 18
            mask = cv.resize(FEED.masks[card.name], (w, h), interpolation=cv.INTER_AREA)
            image[y-h//2:y+h//2, x-w//2:x+w//2][mask > 127] = 255
            cx, cy = (x+84, 931) if hover else (x+66, 913)
            image[cy-17:cy+17, cx-23:cx+23] = (60, 250, 255)
        self.assertEqual(panel.snacks(), tray((83, 84, 84)))
        known = tray((83, 84, 84))
        self.assertIsNone(panel.button("feed_pet"))
        image[686:689, 251:431] = 255
        self.assertEqual(panel.snacks(), tray((83, 84, 84), 1))
        ocr.reset_mock()
        self.assertEqual(panel.snacks(known=known), tray((83, 84, 84), 1))
        self.assertFalse(panel.snacks(known=known[::-1]))
        ocr.assert_not_called()
        for color in ((0, 255, 255), (255, 255, 255)):
            image[985:1025, 894:1064][FEED.masks["feed_pet"] != 0] = color
            self.assertEqual(panel.button("feed_pet"), (744, 784))
        ocr.return_value = ["83", "8?", "84"]
        with self.assertRaises(Unreadable):
            panel.snacks()

    def test_badge_ocr_retries_isolated_pixels_without_stripping_symbols(self):
        field = np.zeros((68, 92), np.uint8)
        cv.putText(field, "86", (4, 55), cv.FONT_HERSHEY_SIMPLEX, 2, 255, 4)
        with patch("src.utils.pet_snacks._text", side_effect=["86", "8&6"]) as isolated:
            self.assertEqual(_count("8&6", field), 86)
            isolated.assert_called_once_with(field)
            with self.assertRaises(Unreadable):
                _count("8&6", field)

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_resume_before_selection_rechecks_xp_and_counts_without_buying_another_skip(self, locate, stats):
        before, fresh, selected, reward = Mock(), Mock(), Mock(), Mock()
        for panel in before, fresh:
            panel.xp.return_value = (LUCKY.xp, LUCKY.xp_max)
            panel.snacks.return_value = tray((111, 99, 111))
            panel.button.return_value = None
            panel.point.return_value = (132, 800)
        selected.snacks.return_value = tray((111, 99, 111), 0)
        selected.button.return_value = (979, 1005)
        reward.button.return_value = (145, 1005)
        reward.snack_gain.return_value = 50
        budget = TrainingBudget(1, 10, 40, 2000000000, 600, 120)
        game, charged, verified = Mock(area=(0, 0, 3440, 1440)), Mock(), Mock()
        for count, xp, cards in [(11, LUCKY.xp, tray((111, 99, 111))),
                                 (111, LUCKY.xp+1, tray((111, 99, 111))),
                                 (111, LUCKY.xp, tray((111, 99, 11))),
                                 (111, LUCKY.xp, tray((111, 99, 111), 0))]:
            locate.side_effect = [before, fresh]
            fresh.xp.return_value = (xp, LUCKY.xp_max)
            fresh.snacks.return_value = cards
            with self.assertRaisesRegex(Unreadable, "interrupted round"):
                train_batch(game, LUCKY, budget, Mock(), charged, verified, resume={"Golden Wheat Bread": count})
            game._click_at_cursor.assert_not_called()
        for pending in ({"Golden Wheat Bread": 111}, {}):
            game.reset_mock()
            verified.reset_mock()
            locate.side_effect = [before, before, selected, reward, reward]
            result = train_batch(game, LUCKY, budget, Mock(), charged, verified, resume=pending)
            self.assertIn("0 energy", result)
            charged.assert_not_called()
            verified.assert_called_once_with(replace(LUCKY, xp=LUCKY.xp+50), "Fancy Yogurt")
            self.assertEqual(game._click_at_cursor.call_args_list, [call((132, 800)), call((979, 1005)), call((145, 1005))])

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_resume_requires_same_xp_tray_and_selection_without_another_skip(self, locate, stats):
        choice = "Mega snacks Fancy Yogurt 85 / Captain Canteloupe 86 / Golden Wheat Bread 86 · Selecting Captain Canteloupe"
        panel, reward = Mock(), Mock()
        panel.button.return_value = (979, 1005)
        reward.button.return_value = (145, 1005)
        reward.snack_gain.return_value = 45
        budget = TrainingBudget(1, 10, 40, 2000000000, 600, 120)
        selected = tray((85, 86, 86), 1)
        for cards, xp in [(tray((85, 86, 86), 2), LUCKY.xp), (selected, LUCKY.xp+1),
                          (tray((85, 87, 86), 1), LUCKY.xp), (selected, LUCKY.xp)]:
            game = Mock(area=(0, 0, 3440, 1440))
            charged, verified = Mock(), Mock()
            panel.snacks.return_value = cards
            panel.xp.return_value = (xp, LUCKY.xp_max)
            locate.side_effect = [panel, panel, reward, reward]
            if cards == selected and xp == LUCKY.xp:
                result = train_batch(game, LUCKY, budget, Mock(), charged, verified, resume=choice)
                self.assertIn("0 energy", result)
                verified.assert_called_once_with(replace(LUCKY, xp=xp+45), "Captain Canteloupe")
                self.assertEqual(game._click_at_cursor.call_args_list, [call((979, 1005)), call((145, 1005))])
            else:
                with self.assertRaisesRegex(Unreadable, "interrupted round"):
                    train_batch(game, LUCKY, budget, Mock(), charged, verified, resume=choice)
                game._click_at_cursor.assert_not_called()
            charged.assert_not_called()

    @patch("src.utils.pet_training._panel_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps)))
    @patch("src.utils.pet_training.locate")
    def test_wrong_selection_or_stale_reward_never_reclicks(self, locate, stats):
        for selected in (0, 1):
            panel = Mock()
            panel.xp.return_value = (LUCKY.xp, LUCKY.xp_max)
            panel.point.return_value = (341, 800)
            panel.snacks.return_value = tray((83, 84, 84))
            panel.button.return_value = None
            after = Mock()
            after.snacks.return_value = tray((83, 84, 84), selected)
            after.button.return_value = (979, 1005)
            after.xp.return_value = panel.xp.return_value
            after.snack_gain.return_value = None
            locate.side_effect = [panel] + [after]*32
            game = Mock(area=(0, 0, 1600, 1080))
            with self.assertRaises(Unreadable):
                feed_once(game, LUCKY, Mock())
            self.assertEqual(game._click_at_cursor.call_count, 1 + selected)

    @patch("src.utils.pet_training._panel_stats")
    @patch("src.utils.pet_training.locate")
    def test_level_up_pauses_before_cursor_guard_can_interrupt_reward(self, locate, stats):
        from src.utils.garden_cursor import InputStop, PointerInterrupted
        before, selected = Mock(), Mock()
        before.button.return_value = None
        before.point.return_value = (341, 800)
        before.snacks.return_value = tray((92, 93, 93))
        selected.button.return_value = (979, 1005)
        selected.snacks.return_value = tray((92, 93, 93), 1)
        stats.return_value = tuple(zip(LUCKY.trained, LUCKY.caps))
        for xp, error, expected in [(2094, PointerInterrupted, TalentCheck),
                                    (2060, PointerInterrupted, TalentCheck),
                                    (2003, PointerInterrupted, PointerInterrupted),
                                    (2060, InputStop, InputStop)]:
            game = Mock(area=(0, 0, 3440, 1440))
            game.frame.side_effect = [Mock(), Mock(), error("interrupted")]
            locate.side_effect = [before, selected]
            with self.assertRaises(expected):
                feed_once(game, replace(LUCKY, xp=xp), Mock())
            self.assertEqual(game.frame.call_count, 2 if xp == 2094 else 3)
            self.assertEqual(game._click_at_cursor.call_count, 2)

    def test_reveal_checks_pet_and_next_age_and_only_reads_the_red_row(self):
        from src.utils.pet_snacks import read_reveal
        frame = np.zeros((1040, 1120, 3), np.uint8)
        frame[733:776, 410:830] = (0, 0, 80)
        frame[824:865, 410:830] = (60, 30, 0)
        frame[745:760, 516:700] = (0, 255, 255)
        frame[840:853, 520:585] = (0, 255, 255)
        panel = Panel(frame, 0, 0, 1)
        with patch("src.utils.pet_snacks._text", return_value=f"{LUCKY.name} HAS LEVELED UP TO MEGA!") as title, \
                patch("src.utils.pet_snacks._lines", return_value=["ARMOR PIERCER"]) as read:
            self.assertEqual(read_reveal(frame, panel, LUCKY), "Mega · Armor Piercer")
            self.assertEqual(cv.countNonZero(read.call_args.args[0][0]), 15*184)
            read.return_value = ["A NEW TALENT"]
            self.assertEqual(read_reveal(frame, panel, LUCKY), "Mega · A New Talent")
            title.return_value = "LIL’ TYSON HAS LEVELED UP TO TEEN!"
            baby = replace(LUCKY, name="Lil' Tyson", age="Baby", talents=(), pool=())
            self.assertEqual(read_reveal(frame, panel, baby), "Teen · A New Talent")
            read.reset_mock()
            title.return_value = "OTHER HAS LEVELED UP TO MEGA!"
            self.assertIsNone(read_reveal(frame, panel, LUCKY))
            title.return_value = f"{LUCKY.name} HAS LEVELED UP TO EPIC!"
            self.assertIsNone(read_reveal(frame, panel, LUCKY))
            title.return_value = f"{LUCKY.name} HAS LEVELED UP TO MEGA!"
            frame[733:776] = 0
            self.assertIsNone(read_reveal(frame, panel, LUCKY))
            read.assert_not_called()

    def test_reveal_retries_nikki_at_double_size_but_requires_exact_title(self):
        from src.utils.pet_snacks import read_reveal
        baby = replace(LUCKY, name="Happy Nikki", age="Baby", talents=(), pool=())
        frame = np.zeros((1040, 1120, 3), np.uint8)
        frame[733:776, 410:830] = (0, 0, 80)
        frame[824:865, 410:830] = (60, 30, 0)
        panel = Panel(frame, 0, 0, 1)
        misread = "HAPPY NIKKI! HAS LEVELED UP TO TEEN!"
        with patch("src.utils.pet_snacks._text") as title, \
                patch("src.utils.pet_snacks._lines", return_value=["FIRE- DEALER"]) as read:
            title.side_effect = [misread, "HAPPY NIKKI HAS LEVELED UP TO TEEN!"]
            self.assertEqual(read_reveal(frame, panel, baby), "Teen · Fire-Dealer")
            self.assertEqual([call.args[0].shape for call in title.call_args_list], [(43, 800), (86, 1600)])
            for retry in (misread, "HAPPY NICK HAS LEVELED UP TO TEEN!", "HAPPY NIKKI HAS LEVELED UP TO ADULT!"):
                title.side_effect = [misread, retry]
                self.assertIsNone(read_reveal(frame, panel, baby))
            read.assert_called_once()

    def test_ancient_socket_unlock_reads_only_the_shifted_combat_talent(self):
        from src.utils.pet_snacks import read_reveal
        from tests.offline.test_pet_strategy import LEXIE
        adult = replace(LEXIE, name="Lil' Tyson")
        frame = np.zeros((1040, 1120, 3), np.uint8)
        panel = Panel(frame, 0, 0, 1)
        for y, color, width in [(730, (0, 0, 80), 184), (800, (60, 30, 0), 75), (871, (0, 90, 0), 82)]:
            frame[y-26:y+26, 410:830] = color
            frame[y-10:y+10, 530:530+width] = (0, 255, 255)
        with patch("src.utils.pet_snacks._text", return_value='LIL" TYSON HAS LEVELED UP TO ANCIENT!') as title, \
                patch("src.utils.pet_snacks._lines", return_value=["PAIN-BRINGER"]) as read:
            self.assertEqual(read_reveal(frame, panel, adult), "Ancient · Pain-Bringer")
            self.assertEqual(cv.countNonZero(read.call_args.args[0][0]), 20*184)
            for y in (730, 800, 871):
                missing = frame.copy()
                missing[y-26:y+26] = 0
                self.assertIsNone(read_reveal(missing, panel, adult))
            title.return_value = "LIL’ TYSON HAS LEVELED UP TO EPIC!"
            self.assertIsNone(read_reveal(frame, panel, adult))
            read.assert_called_once()

    @patch("src.utils.pet_training.skip_once")
    @patch("src.utils.pet_training._panel_stats")
    @patch("src.utils.pet_training.locate")
    @patch("src.utils.pet_training.reveal_close", return_value=None)
    def test_hidden_reward_near_mega_never_replays(self, close, locate, stats, skip):
        before, selected = Mock(), Mock()
        before.point.return_value = (341, 800)
        before.button.return_value = None
        before.snacks.return_value = tray((83, 84, 84))
        selected.button.return_value = (979, 1005)
        selected.snacks.return_value = tray((83, 84, 84), 1)
        stats.return_value = tuple(zip(LUCKY.trained, LUCKY.caps))
        for xp, button, expected in [(2081, None, TalentCheck), (2003, None, Unreadable),
                                     (2060, (2190, 1140), TalentCheck)]:
            close.return_value = button
            locate.side_effect = [before, selected] + [None]*30
            game, verified = Mock(area=(0, 0, 1600, 1080)), Mock()
            skip.reset_mock()
            with self.assertRaises(Unreadable) as exc:
                train_batch(game, replace(LUCKY, xp=xp), TrainingBudget(3, 10, 40, 1000, 600, 120),
                            Mock(), Mock(), verified)
            self.assertIs(type(exc.exception), expected)
            if button:
                self.assertEqual(game.frame.call_count, 3)
                self.assertEqual(exc.exception.snack, "Captain Canteloupe")
            self.assertEqual(game._click_at_cursor.call_count, 2)
            skip.assert_called_once()
            verified.assert_not_called()

    @patch("src.utils.pet_training.locate")
    @patch("src.utils.pet_training._panel_stats")
    def test_wait_for_verified_reward_and_stop_at_age_change(self, stats, locate):
        before, selected, reward = Mock(), Mock(), Mock()
        before.xp.return_value = (LUCKY.xp, LUCKY.xp_max)
        before.point.return_value = (341, 800)
        before.button.return_value = None
        before.snacks.return_value = tray((83, 84, 84))
        selected.button.return_value = (979, 1005)
        selected.snacks.return_value = tray((83, 84, 84), 1)
        original = tuple(zip(LUCKY.trained, LUCKY.caps))
        reward.snack_gain.return_value = None
        for xp in (LUCKY.xp+45, LUCKY.xp_max):
            game = Mock(area=(0, 0, 1600, 1080))
            locate.side_effect = [before, selected] + [reward]*10
            reward.xp.side_effect = [Unreadable("Loading")] + [
                (value, LUCKY.xp_max) for value in (0, 50, 110, 150, 180, 239, 275, xp, xp)]
            stats.side_effect = [original] + [((13, 320), *original[1:])]*2
            if xp == LUCKY.xp_max:
                with self.assertRaisesRegex(TalentCheck, "aged up"):
                    feed_once(game, LUCKY, Mock())
            else:
                pet, snack, _ = feed_once(game, LUCKY, Mock())
                self.assertEqual((pet.xp, pet.trained[0], snack.name), (284, 13, "Captain Canteloupe"))
            self.assertEqual(game._click_at_cursor.call_args_list, [call((341, 800)), call((979, 1005))])

        reward.snack_gain.return_value = 45
        locate.side_effect = [before, selected, reward]
        stats.side_effect = [original]
        with self.assertRaisesRegex(TalentCheck, "aged up"):
            feed_once(game, replace(LUCKY, xp=LUCKY.xp_max-43), Mock())

    @patch("src.utils.pet_training.time.time", return_value=1000)
    @patch("src.utils.pet_training.skip_offer")
    @patch("src.utils.pet_training.feed_once")
    def test_replay_reads_live_energy_and_follows_updated_stats(self, feed, read, clock):
        budget = TrainingBudget(9, 10, 138, 23500, 450, 181)
        game = Mock(area=(10, 5, 1920, 1080))
        reward = Mock()
        reward.button.side_effect = {"again": (563, 1005), "finish": (145, 1005)}.get
        pet = LUCKY
        offers, rewards = [], []
        # A lower live balance allows two skips despite the original nine-run plan.
        for energy in (111, 101):
            offer = SkipOffer((558, 1005), energy, 218, 10, tuple(zip(pet.trained, pet.caps)))
            offers.extend([offer, offer])
            pet = replace(pet, xp=pet.xp+45, trained=(pet.trained[0]+12, *pet.trained[1:]))
            rewards.append((pet, tray((83, 84, 84))[1], reward))
        read.side_effect = offers
        feed.side_effect = rewards
        charged, verified = Mock(), Mock()
        result = train_batch(game, LUCKY, budget, Mock(), charged, verified)
        self.assertIn("2 runs", result)
        self.assertEqual(verified.call_count, 2)
        self.assertEqual(charged.call_args_list, [call(111, 10), call(101, 10)])
        self.assertEqual(game._click_at_cursor.call_args_list,
                         [call((568, 1010)), call((573, 1010)), call((568, 1010)), call((155, 1010))])

        game.reset_mock()
        read.side_effect = offers[:2]+[replace(offers[2], energy=95)]
        feed.side_effect = rewards
        with self.assertRaises(Unreadable):
            train_batch(game, LUCKY, budget, Mock(), Mock(), Mock())
        self.assertEqual(game._click_at_cursor.call_args_list, [call((568, 1010)), call((573, 1010))])
