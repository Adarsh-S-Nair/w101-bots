"""Simulated level-up controls. Never open Wizard101 or send real input."""
from dataclasses import asdict, replace
import json
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.energy import TrainingBudget
from src.pet_collection import learned_talent
from src.utils.game_session import GameSession
from src.utils.garden_cursor import PointerInterrupted
from src.utils.pet_menu import Unreadable
from src.utils.pet_snacks import Panel, reveal_close
from src.utils.pet_training import TalentCheck, verify_level_up
from tests.offline.test_pet_strategy import LUCKY
from tools import pet_collection as worker


EPIC = replace(LUCKY, xp=2094)
MEGA = replace(EPIC, age="Mega", xp=0, xp_max=2250, socket="Empty",
               talents=(*EPIC.talents, "Armor Piercer"), pool=(*EPIC.pool[:-1], "Armor Piercer"))
RESULT = "Mega · Armor Piercer"


class LevelUpTests(unittest.TestCase):
    def test_close_requires_red_diagonals_and_dark_gaps(self):
        frame = np.zeros((1040, 1120, 3), np.uint8)
        cv2.circle(frame, (1030, 940), 40, (0, 0, 200), -1)
        self.assertIsNone(reveal_close(frame, Panel(None, 0, 0, 1)))
        frame[:] = 0
        for sign in (-1, 1):
            cv2.line(frame, (1010, 940+18*sign), (1050, 940-18*sign), (0, 0, 220), 12)
        for s in (1, .6):
            scaled = cv2.resize(frame, None, fx=s, fy=s)
            self.assertEqual(reveal_close(scaled, Panel(None, 0, 0, s)), (1030*s, 940*s))

    def test_new_age_requires_matching_identity_xp_and_pool(self):
        self.assertEqual(learned_talent(EPIC, MEGA), RESULT)
        for invalid in (EPIC, replace(MEGA, age="Ultra"), replace(MEGA, name="Other"),
                        replace(MEGA, pool=()), replace(MEGA, xp=None, xp_max=None),
                        replace(MEGA, pool=MEGA.pool[::-1])):
            with self.assertRaises(ValueError):
                learned_talent(EPIC, invalid)

    def setUp(self):
        self.client = GameSession("client", 42)
        self.game = Mock(session=self.client, area=(8, 10, 3440, 1440))
        self.panel = Panel(None, 1160, 200, 1)
        self.normal, self.expanded = Mock(expanded=False), Mock(expanded=True)
        self.normal.equipped.return_value = self.expanded.equipped.return_value = True
        self.compact = replace(MEGA, pool=())
        self.full = replace(MEGA, socket="Unknown")
        self.game.read.side_effect = [(self.normal, EPIC.key), (self.normal, self.compact),
                                      (self.expanded, self.full)]
        self.read = self.mock("pet_training.read_reveal", RESULT)
        self.find = self.mock("pet_training.find_reveal", None)
        self.close = self.mock("pet_training.reveal_close", (2190, 1140))
        self.reward = Mock()
        self.reward.button.return_value = (1305, 1205)
        self.locate = self.mock("pet_training.locate", None)
        self.locate.side_effect = [self.reward, self.reward, None, None]
        self.mock("pet_training.find_panel", None)
        self.mock("character_stats.hud_energy", 0)

    def mock(self, name, result):
        item = patch("src.utils." + name, return_value=result)
        self.addCleanup(item.stop)
        return item.start()

    def scan(self):
        return verify_level_up(self.game, EPIC, self.panel, Mock(), Mock())

    def test_expanded_first_reads_normal_too(self):
        self.game.read.side_effect = [(self.expanded, EPIC.key), (self.expanded, self.full),
                                      (self.normal, self.compact)]
        self.assertEqual(self.scan(), MEGA)
        self.game.click.assert_called_once_with(self.expanded, "toggle")
        self.game.read.assert_called_with(expanded=False)
        self.game.press_pets.assert_called_once_with()

    def test_motion_before_and_after_closing_verified_pet_preserves_level_up(self):
        self.game.pause_on_motion = True
        self.game.press_pets.side_effect = [PointerInterrupted("before key"), None]
        self.game.frame.side_effect = [Mock()]*6 + [PointerInterrupted("after key"), Mock()]
        with patch("src.utils.pet_training.find_panel", side_effect=[None, self.expanded, None]), \
                patch("src.utils.pet_training.read_key", return_value=MEGA.key):
            self.assertEqual(self.scan(), MEGA)
        self.assertEqual(self.game._recover_cursor.call_count, 2)
        self.assertEqual(self.game.press_pets.call_count, 2)
        self.assertEqual(self.game._click_at_cursor.call_count, 2)

    def test_changed_pet_during_pause_prevents_close(self):
        self.game.pause_on_motion = True
        self.game.press_pets.side_effect = PointerInterrupted("before key")
        with patch("src.utils.pet_training.find_panel", side_effect=[None, self.expanded]), \
                patch("src.utils.pet_training.read_key", return_value="Other"), \
                self.assertRaisesRegex(Unreadable, "Pets page changed"):
            self.scan()
        self.game.press_pets.assert_called_once_with()

    def test_no_click_on_missing_x_or_changed_reveal(self):
        self.close.return_value = None
        with self.assertRaises(Unreadable):
            self.scan()
        self.close.return_value = (2190, 1140)
        self.read.side_effect = [RESULT, None]
        with self.assertRaises(Unreadable):
            self.scan()
        self.game._click_at_cursor.assert_not_called()

    def test_delayed_popup_reanchors_and_rechecks_before_automatic_talent_scan(self):
        popup = Panel(None, 1162, 202, .997)
        self.find.side_effect = [None, popup]
        self.read.side_effect = lambda frame, box, pet: RESULT if box is popup else None
        self.assertEqual(self.scan(), MEGA)
        self.assertEqual([c.args[1] for c in self.read.call_args_list],
                         [self.panel, self.panel, popup, popup])
        self.assertEqual(self.game._click_at_cursor.call_args_list,
                         [call((2198, 1150)), call((1313, 1215))])
        self.game.click.assert_called_once_with(self.normal, "toggle")
        self.game.press_pets.assert_called_once_with()

    def test_reanchored_popup_changed_during_hover_does_not_click(self):
        self.find.return_value = Panel(None, 1162, 202, .997)
        self.read.side_effect = [None, RESULT, "Mega · Fire-Dealer"]
        with self.assertRaises(Unreadable):
            self.scan()
        self.game._click_at_cursor.assert_not_called()

    def test_no_replay_after_missing_finish(self):
        self.locate.side_effect = None
        with self.assertRaises(Unreadable):
            self.scan()
        self.game._click_at_cursor.assert_called_once_with((2198, 1150))
        self.game.open_talents.assert_not_called()

    def test_talent_disagreement_leaves_book_open(self):
        self.read.return_value = "Mega · Fire-Dealer"
        with self.assertRaises(Unreadable):
            self.scan()
        self.game.press_pets.assert_not_called()

    def test_unlisted_talent_requires_the_same_name_in_both_views(self):
        talent = "A New Talent"
        self.read.return_value = f"Mega · {talent}"
        updated = replace(MEGA, talents=(*EPIC.talents, talent), pool=(*EPIC.pool[:-1], talent))
        self.game.read.side_effect = [(self.normal, EPIC.key), (self.normal, replace(updated, pool=())),
                                      (self.expanded, replace(updated, socket="Unknown"))]
        self.assertEqual(self.scan(), updated)

    def test_reward_going_away_during_hover_prevents_finish(self):
        self.locate.side_effect = [self.reward, None]
        with self.assertRaises(Unreadable):
            self.scan()
        self.game._click_at_cursor.assert_called_once_with((2198, 1150))
        self.game.open_talents.assert_not_called()

    def test_guide_check_reads_both_views_without_equipping_or_feeding(self):
        from src.utils.pet_training import check_talents
        with patch("src.utils.pet_training.find_reveal", return_value=None):
            self.assertEqual(check_talents(self.game, EPIC, Mock()), MEGA)
        self.game.click.assert_called_once_with(self.normal, "toggle")
        self.game._click_at_cursor.assert_not_called()
        self.game.press_pets.assert_not_called()

    def test_guide_check_resumes_matching_popup_only(self):
        from src.utils.pet_training import check_talents
        with patch("src.utils.pet_training.find_reveal", return_value=self.panel):
            self.read.return_value = None
            with self.assertRaises(Unreadable):
                check_talents(self.game, EPIC, Mock())
            self.game._click_at_cursor.assert_not_called()
            self.read.return_value = RESULT
            self.assertEqual(check_talents(self.game, EPIC, Mock()), MEGA)
        self.assertEqual(self.game._click_at_cursor.call_count, 2)
        self.game.press_pets.assert_not_called()

    def test_recover_reveal_position_without_the_original_feed_tray(self):
        from src.utils.pet_snacks import find_reveal
        frame = np.zeros((1440, 3440, 3), np.uint8)
        for sign in (-1, 1):
            cv2.line(frame, (2169, 1140+18*sign), (2211, 1140-18*sign), (0, 0, 220), 12)
        for scale in (1, .75, .6):
            image = cv2.resize(frame, None, fx=scale, fy=scale)
            panel = find_reveal(image)
            self.assertIsNotNone(panel)
            x, y = reveal_close(image, panel)
            self.assertAlmostEqual(x, 2190*scale, delta=2)
            self.assertAlmostEqual(y, 1140*scale, delta=2)
        self.assertIsNone(find_reveal(frame[:, 250:]))

    def test_two_views_must_agree(self):
        self.game.read.side_effect = [(self.normal, EPIC.key), (self.normal, self.compact),
                                      (self.expanded, replace(self.full, xp=100))]
        with self.assertRaises(Unreadable):
            self.scan()
        self.game.press_pets.assert_not_called()

    def test_pending_worker_never_trains_and_only_offers_its_own_game_for_exit(self):
        args = ["worker", "--live", "--launcher", "--check-talents", json.dumps(asdict(EPIC))]
        self.mock("pet_training.saved_target", EPIC)
        self.mock("pet_training.TrainingGame", self.game)
        train = self.mock("pet_training.prepare_training", None)
        check = self.mock("pet_training.check_talents", MEGA)
        for owned in (True, False):
            with patch("sys.argv", args + (["--start-game"] if owned else [])), \
                    patch.object(worker, "Thread"), patch.object(worker, "emit") as emit, \
                    patch.object(worker, "start_training_game", return_value=self.client) as startup, \
                    patch.object(worker, "detect_game", return_value=self.client), patch("cv2.setNumThreads"):
                self.assertEqual(worker.main(), 0)
                self.assertEqual(startup.called, owned)
                self.assertEqual(check.call_args.kwargs["close_book"], owned)
                train.assert_not_called()
                emit.assert_any_call(pet=asdict(MEGA))
                self.assertEqual(emit.call_args.kwargs, dict(complete=True, saveExitPid=42)
                                 if owned else dict(complete=True))

    def test_worker_ends_current_batch_on_verified_level_up(self):
        args = ["worker", "--live", "--launcher", "--start-game", "--train", json.dumps(asdict(EPIC)),
                "--budget", json.dumps(asdict(TrainingBudget(2, 10, 40, 2000000000, 600, 120))),
                "--batch", "--quit-after-batch"]
        check = TalentCheck(panel=self.panel, snack="Fancy Yogurt")
        self.mock("pet_training.saved_target", EPIC)
        self.mock("pet_training.TrainingGame", self.game)
        self.mock("pet_training.prepare_training", EPIC)
        # Saving diagnostic images is not required for live verification.
        self.mock("pet_training.capture_reveal", 0)
        skip = self.mock("pet_training.skip_once", None)
        skip.side_effect = lambda game, pet, budget, report, charged, **kw: charged(120, 10)
        self.mock("pet_training.feed_once", None).side_effect = check
        with patch("sys.argv", args), patch.object(worker, "Thread"), patch.object(worker, "emit") as emit, \
                patch.object(worker, "start_training_game", return_value=self.client), \
                patch.object(worker, "detect_game", return_value=self.client), \
                patch("src.utils.pet_snacks.locate", return_value=None), patch("cv2.setNumThreads"):
            self.assertEqual(worker.main(), 0, emit.call_args_list)
        skip.assert_called_once()
        self.assertEqual(self.game._click_at_cursor.call_args_list, [call((2198, 1150)), call((1313, 1215))])
        self.game.click.assert_called_once_with(self.normal, "toggle")
        emit.assert_any_call(revealPreview=RESULT)
        emit.assert_any_call(levelUp=asdict(MEGA), snack="Fancy Yogurt")
        emit.assert_called_with(complete=True, saveExitPid=42)
