"""Training preview. Synthetic panels and simulated controls only."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.energy import TrainingBudget
from src.navigation import MapReference, Pose, navigate
from src.navigation.pavilion import GRUMPY_GOBBLERS, dance_prompt, gobblers_prompt
from src.pet_collection import merge_collection
from src.utils.pet_menu import Menu, Unreadable, read_key, training_icons
from src.utils.pet_training import (SkipOffer, TrainingGame, _skip_text, check_offer, equip_target, gobblers_stats,
                                    prepare_training, preview_batch, saved_target, skip_offer, skip_once, verify_pet)
from tests.offline.test_pavilion import SimulatedGame, stamp
from tests.offline.test_pet_strategy import EPIC_LEXIE, LUCKY


def menu(equipped):
    panel = np.zeros((1060, 1200, 3), np.uint8)
    panel[359:397, 35:290, 2] = 185
    icons = training_icons()
    panel[1009:1057, 880:928] = icons["unequip" if equipped else "equip"]
    if equipped:
        panel[158:206, 1144:1192] = icons["badge"]
    return Menu(panel, (55, 34), .75)


def prompt():
    frame = np.full((950, 1440, 3), 210, np.uint8)
    stamp(frame, "gobblers", 408, 639)
    stamp(frame, "play", 516, 703)
    return frame


class TrainingTests(unittest.TestCase):
    def test_skip_hover_ignores_yellow_glow_and_requires_white_price(self):
        yellow = (0, 255, 255)
        white = (255, 255, 255)
        normal = np.full((47, 283, 3), (40, 20, 140), np.uint8)
        hover = np.full_like(normal, (100, 140, 235))
        cv.rectangle(hover, (9, 0), (282, 46), yellow, 2)
        for button, color in ((normal, yellow), (hover, white)):
            cv.putText(button, "SKIP GAME", (16, 37), cv.FONT_HERSHEY_SIMPLEX, 1, color, 3)
            cv.putText(button, "10", (237, 37), cv.FONT_HERSHEY_SIMPLEX, 1, color, 3)
        expected = _skip_text(normal)
        self.assertTrue(expected[:, :221].any() and expected[:, 228:].any())
        np.testing.assert_array_equal(_skip_text(hover), expected)
        hover[:, 228:] = normal[:, 228:]
        self.assertFalse(_skip_text(hover)[:, 228:].any())

    def test_offer_requires_skip_and_matching_prices(self):
        scene = np.full((1200, 1600, 3), 220, np.uint8)
        panel = scene[:685, :533]
        stats = tuple(zip(LUCKY.trained, LUCKY.caps))
        with patch("src.utils.pet_training._gobblers_panel", return_value=(panel, 782, 150, 1)), \
                patch("src.utils.pet_training._stats", return_value=stats), \
                patch("src.utils.pet_training._lines") as ocr:
            ocr.return_value = ["10", "181/218", "Skip Game", "10"]
            self.assertEqual(skip_offer(scene), SkipOffer((782, 1111), 181, 218, 10, stats))
            for fields in (["10", "181/218", "Play", "10"], ["10", "181/218", "Skip Game", "8"],
                           ["10", "181/118", "Skip Game", "10"], ["10", "18I/218", "Skip Game", "10"]):
                ocr.return_value = fields
                with self.assertRaises(Unreadable):
                    skip_offer(scene)

    @patch("src.utils.pet_training.time.time", return_value=1000)
    def test_paid_skip_stops_after_one_mouse_up_even_on_interruption(self, clock):
        budget = TrainingBudget(9, 10, 138, 23500, 450, 181)
        offer = SkipOffer((500, 940), 171, 218, 10, tuple(zip(LUCKY.trained, LUCKY.caps)))
        for interrupted in (False, True):
            game = Mock(area=(25, 50, 1920, 1080))
            charged = Mock()
            with patch("src.utils.pet_training.skip_offer", return_value=offer):
                if interrupted:
                    game._confirm_release.side_effect = RuntimeError("Focus lost")
                    with self.assertRaises(RuntimeError):
                        skip_once(game, LUCKY, budget, Mock(), charged)
                else:
                    skip_once(game, LUCKY, budget, Mock(), charged)
            charged.assert_called_once_with(171, 10)
            game._click_at_cursor.assert_called_once_with((525, 990))
            self.assertEqual(game.method_calls[-1], call._confirm_release("Skip Game"))

    @patch("src.utils.pet_training.time.time", return_value=1000)
    def test_no_click_if_energy_insufficient_or_offer_changes_on_hover(self, clock):
        budget = TrainingBudget(9, 10, 138, 23500, 450, 181)
        offer = SkipOffer((500, 940), 181, 218, 10, tuple(zip(LUCKY.trained, LUCKY.caps)))
        for readings in ([replace(offer, energy=97)], [offer, None], [offer, replace(offer, cost=8)],
                         [offer, replace(offer, point=(501, 940))], [offer, replace(offer, stats=())]):
            game = Mock(area=(25, 50, 1920, 1080))
            charged = Mock()
            with patch("src.utils.pet_training.skip_offer", side_effect=readings), self.assertRaises(Unreadable):
                skip_once(game, LUCKY, budget, Mock(), charged)
            game._click_at_cursor.assert_not_called()
            charged.assert_not_called()

    def test_post_switch_preview_never_clicks_or_accepts_different_stats(self):
        game = Mock()
        budget = TrainingBudget(9, 10, 138, 23500, 450, 181)
        offer = SkipOffer((500, 940), 176, 218, 10, tuple(zip(LUCKY.trained, LUCKY.caps)))
        with patch("src.utils.pet_training.skip_offer", return_value=offer), \
                patch("src.utils.pet_training.time.time", return_value=1000):
            self.assertIn("8 runs", preview_batch(game, LUCKY, budget))
            self.assertEqual(game.method_calls, [call.frame()])
            for other in (None, replace(offer, cost=8), replace(offer, stats=())):
                with self.assertRaises(Unreadable):
                    check_offer(other, LUCKY, budget)

    def test_prompt_and_route_from_dance_game(self):
        self.assertTrue(gobblers_prompt(prompt()))
        self.assertFalse(dance_prompt(prompt()))
        game = SimulatedGame(Pose(491, 618, 160), speed=54)
        def arrived(frame):
            x, y = game.pose.point
            return not game.opened and (x-935)**2 + (y-525)**2 <= 81
        with patch.object(MapReference, "locate", return_value=game):
            navigate(game, replace(GRUMPY_GOBBLERS, arrived=arrived))
        self.assertTrue(arrived(None))
        self.assertEqual(GRUMPY_GOBBLERS.fallback((491, 618))[-1], (935, 525))

    def test_equip_requires_both_markers_and_rechecks_hover(self):
        idle, active = menu(False), menu(True)
        point = idle.control("equip")
        self.assertEqual(point, (733, 809))
        zoom = menu(False)
        zoom.image[1014:1052, 885:923] = cv.resize(idle.image[1016:1050, 887:921], (38, 38))
        self.assertEqual(zoom.control("equip", before_hover=idle), point)
        self.assertTrue(active.equipped())
        with self.assertRaises(Unreadable):
            active.control("equip", before_hover=idle)
        active.image[158:206, 1144:1192] = 0
        with self.assertRaises(Unreadable):
            active.control("equip", before_hover=idle)
        idle.image[1009:1057, 880:928] = 0
        with self.assertRaises(Unreadable):
            idle.control("equip")

    def test_pinned_pet_can_gain_xp_but_must_still_match(self):
        verify_pet(LUCKY, replace(LUCKY, xp=405, trained=(80, 1, 12, 1, 1)))
        maxed = replace(LUCKY, age="Ultra", xp=None, xp_max=None, xp_maxed=True,
                        talents=(*LUCKY.talents, "Fire-Dealer"), pool=())
        with self.assertRaises(Unreadable):
            verify_pet(maxed, maxed)
        for pet in (EPIC_LEXIE, replace(LUCKY, xp=5), replace(LUCKY, xp=None, xp_max=None),
                    replace(LUCKY, caps=EPIC_LEXIE.caps), replace(EPIC_LEXIE, name=LUCKY.name, caps=LUCKY.caps),
                    replace(LUCKY, pool=tuple(reversed(LUCKY.pool)))):
            with self.assertRaises(Unreadable):
                verify_pet(LUCKY, pet)

    def test_already_equipped_no_click(self):
        game = Mock()
        current = menu(True)
        game.read.side_effect = [(current, LUCKY.key), (current, LUCKY)]
        self.assertEqual(equip_target(game, LUCKY, Mock()), LUCKY)
        game.click.assert_not_called()
        game.press_pets.assert_called_once_with()

    def test_search_reuses_first_and_candidate_frames_and_waits_for_page_change(self):
        game = TrainingGame.__new__(TrainingGame)
        first, other, found = menu(False), menu(False), menu(True)
        game.open_talents = Mock(return_value=first)
        game.wait, game.click, game.press_pets = Mock(), Mock(), Mock()
        game.frame = Mock(side_effect=[first, other, found])
        with patch("src.utils.pet_scan.locate", side_effect=lambda frame: frame), \
                patch("src.utils.pet_training.read_key", side_effect=[
                    EPIC_LEXIE.key, EPIC_LEXIE.key, ("other", "other"), LUCKY.key]), \
                patch("src.utils.pet_scan.read_menu", return_value=LUCKY) as full:
            self.assertEqual(equip_target(game, LUCKY, Mock()), LUCKY)
        full.assert_called_once_with(found)
        self.assertEqual(game.click.call_args_list, [call(first, "next", quick=True),
                                                     call(other, "next", quick=True)])
        self.assertEqual(game.frame.call_count, 3)

    def test_header_misread_cannot_equip_a_different_pet(self):
        game = Mock()
        wrong = menu(False)
        game.read.side_effect = [(wrong, LUCKY.key), (wrong, EPIC_LEXIE)]
        with self.assertRaises(Unreadable):
            equip_target(game, LUCKY, Mock())
        game.click.assert_not_called()
        game.press_pets.assert_not_called()

    def test_header_reader_falls_back_to_full_page_on_unclear_text(self):
        page = menu(False)
        with patch("src.utils.pet_menu._lines", return_value=["PRINCESS LUCKY", "ENCHANTED ARMAMENT"]):
            self.assertEqual(read_key(page), LUCKY.key)
        with patch("src.utils.pet_menu._lines", side_effect=Unreadable()), \
                patch("src.utils.pet_menu.read_menu", return_value=LUCKY) as full:
            self.assertEqual(read_key(page), LUCKY.key)
            full.assert_called_once_with(page)

    def test_switch_once_and_stop_after_verified_stats(self):
        game = Mock()
        old, new = menu(True), menu(False)
        game.read.side_effect = [(old, EPIC_LEXIE.key), (new, LUCKY.key), (new, LUCKY),
                                 (new, LUCKY), (menu(True), LUCKY)]
        game.clock.return_value = 0
        game.frame.return_value = prompt()
        with patch("src.utils.pet_training.gobblers_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps))):
            prepare_training(game, LUCKY, Mock(), Mock())
        self.assertEqual(game.click.call_args_list, [call(old, "next", quick=True), call(new, "equip", quick=True)])
        game.interact.assert_called_once_with()
        self.assertEqual([op[0] for op in game.method_calls][-3:], ["interact", "wait", "frame"])

    def test_missing_target_or_ignored_switch_never_opens_game(self):
        for missing in (True, False):
            game = Mock()
            old, new = menu(True), menu(False)
            game.read.side_effect = ([(old, EPIC_LEXIE.key)] * 2 if missing else
                                     [(new, LUCKY.key), (new, LUCKY), (new, LUCKY)])
            game.clock.side_effect = [0, 1, 5]
            with self.assertRaises(Unreadable):
                equip_target(game, LUCKY, Mock())
            self.assertEqual(game.click.call_count, 1)
            game.press_pets.assert_not_called()
            game.interact.assert_not_called()

    def test_prompt_must_return_after_closing_book(self):
        game = Mock()
        game.read.side_effect = [(menu(True), LUCKY.key), (menu(True), LUCKY)]
        game.frame.return_value = np.zeros((480, 640, 3), np.uint8)
        with patch("src.utils.pet_training.navigate"), self.assertRaisesRegex(Unreadable, "prompt"):
            prepare_training(game, LUCKY, Mock(), Mock())
        game.interact.assert_not_called()

    def test_rejects_wrong_stats_and_missing_level_panel(self):
        self.assertIsNone(gobblers_stats(prompt()))
        game = Mock()
        game.frame.return_value = prompt()
        game.read.side_effect = [(menu(True), LUCKY.key), (menu(True), LUCKY)]
        with patch("src.utils.pet_training.gobblers_stats", return_value=tuple(zip(EPIC_LEXIE.trained, EPIC_LEXIE.caps))), \
                self.assertRaisesRegex(Unreadable, "stats"):
            prepare_training(game, LUCKY, Mock(), Mock())
        game.interact.assert_called_once_with()
        game.click.assert_not_called()

    def test_level_selection_uses_all_three_anchors_at_different_scales(self):
        scene = np.full((980, 1600, 3), 220, np.uint8)
        for key, x, y in (("title", 782, 150), ("level", 779, 842), ("strength", 934, 266)):
            mask = training_icons()[key]
            h, w = mask.shape
            top, left = y-h//2, x-w//2
            scene[top:top+h, left:left+w][mask > 0] = 0
        fields = ["MAX (254)", "1/249", "MAX (259)", "MAX (259)", "MAX (250)"]
        with patch("src.utils.pet_training._lines", return_value=fields):
            for scale in (.5, .75, 1, 1.25):
                frame = cv.resize(scene, None, fx=scale, fy=scale)
                self.assertEqual(gobblers_stats(frame), ((254, 254), (1, 249), (259, 259),
                                                         (259, 259), (250, 250)))
            scene[815:865] = 0
            self.assertIsNone(gobblers_stats(scene))

    def test_worker_reports_specific_stop_reason(self):
        from src.utils.garden_cursor import InputStop
        from tools import pet_collection
        args = ["worker", "--live", "--launcher", "--train", json.dumps(asdict(LUCKY))]
        with patch("sys.argv", args), patch.object(pet_collection, "Thread") as listener, \
                patch.object(pet_collection, "emit") as emit, patch("cv2.setNumThreads"), \
                patch("src.utils.pet_training.saved_target", return_value=LUCKY), \
                patch("src.utils.pet_training.TrainingGame") as controls:
            controls.side_effect = InputStop("F8")
            self.assertEqual(pet_collection.main(), 1)
            emit.assert_called_once_with(error="Training stopped.", reason="F8 detected.")
            controls.side_effect = RuntimeError("Training stopped.")
            listener.return_value.start.side_effect = lambda: listener.call_args.kwargs["target"]()
            for value, reason in ((b"S", "Launcher requested a stop."), (b"", "Launcher connection closed.")):
                emit.reset_mock()
                with patch.object(pet_collection.os, "read", return_value=value):
                    self.assertEqual(pet_collection.main(), 1)
                emit.assert_called_once_with(error="Training stopped.", reason=reason)

    def test_worker_rejects_stale_record_before_activating_game(self):
        from tools import pet_collection
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "pet-collection.json")
            merge_collection(path, [LUCKY])
            self.assertEqual(saved_target(path, asdict(LUCKY)), LUCKY)
            args = ["worker", "--live", "--launcher", "--train", json.dumps(asdict(replace(LUCKY, xp=111)))]
            with patch("sys.argv", args), patch.object(pet_collection, "builds_path", return_value=path), \
                    patch.object(pet_collection, "Thread"), patch.object(pet_collection, "emit"), \
                    patch("src.utils.pet_training.TrainingGame") as controls, patch("cv2.setNumThreads"):
                self.assertEqual(pet_collection.main(), 1)
                controls.assert_not_called()
