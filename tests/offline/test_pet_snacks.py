"""Offline tray, selection and replay checks. No game inputs or live data."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.energy import TrainingBudget
from src.utils.pet_menu import Unreadable
from src.utils.pet_snacks import FEED, SNACKS, Panel, Snack, choose
from src.utils.pet_training import SkipOffer, feed_once, train_batch
from tests.offline.test_pet_strategy import LUCKY


def tray(counts, selected=None):
    return tuple(Snack(name, x, n, i == selected)
                 for i, (name, x, n) in enumerate(zip(SNACKS, (132, 341, 556), counts)))


class SnackTests(unittest.TestCase):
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
        self.assertIsNone(panel.button("feed_pet"))
        image[686:689, 251:431] = 255
        self.assertEqual(panel.snacks(), tray((83, 84, 84), 1))
        for color in ((0, 255, 255), (255, 255, 255)):
            image[985:1025, 894:1064][FEED.masks["feed_pet"] != 0] = color
            self.assertEqual(panel.button("feed_pet"), (744, 784))
        ocr.return_value = ["83", "8?", "84"]
        with self.assertRaises(Unreadable):
            panel.snacks()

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
            locate.side_effect = [panel] + [after]*16
            game = Mock(area=(0, 0, 1600, 1080))
            with self.assertRaises(Unreadable):
                feed_once(game, LUCKY, Mock())
            self.assertEqual(game._click_at_cursor.call_count, 1 + selected)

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
        for xp in (LUCKY.xp+45, LUCKY.xp_max):
            game = Mock(area=(0, 0, 1600, 1080))
            locate.side_effect = [before, selected, reward, reward]
            reward.xp.side_effect = [before.xp.return_value, (xp, LUCKY.xp_max)]
            stats.side_effect = [original, ((13, 320), *original[1:])]
            if xp == LUCKY.xp_max:
                with self.assertRaisesRegex(Unreadable, "aged up"):
                    feed_once(game, LUCKY, Mock())
            else:
                pet, snack, _ = feed_once(game, LUCKY, Mock())
                self.assertEqual((pet.xp, pet.trained[0], snack.name), (284, 13, "Captain Canteloupe"))
            self.assertEqual(game._click_at_cursor.call_args_list, [call((341, 800)), call((979, 1005))])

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
