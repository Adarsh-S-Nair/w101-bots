"""Training preview. Synthetic panels and simulated controls only."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.energy import TrainingBudget
from src.navigation import MapReference, Pose, navigate
from src.navigation.pavilion import GRUMPY_GOBBLERS, dance_prompt, gobblers_prompt
from src.pet_collection import merge_collection
from src.utils.game_session import GameSession
from src.utils.garden_cursor import PointerInterrupted
from src.utils.pet_menu import Menu, Unreadable, read_key, training_icons
from src.utils.pet_training import (SkipOffer, TrainingGame, _skip_text, check_offer, equip_target, gobblers_stats,
                                    prepare_training, preview_batch, saved_target, skip_offer, skip_once, verify_pet)
from tests.offline.test_pavilion import SimulatedGame, stamp
from tests.offline.test_pet_strategy import EPIC_LEXIE, LUCKY
from tools import pet_collection as worker


class TrainingSessionTests(unittest.TestCase):
    def test_reveal_capture_stops_if_the_game_changes(self):
        from src.utils.pet_training import capture_reveal
        game = Mock(session=GameSession("client", 42), window=5)
        frame = Mock(session=game.session, window=game.window, width=80, height=45)
        frame.capture.return_value = np.zeros((45, 80, 3), np.uint8)
        other = Mock(session=GameSession("client", 44), window=6)
        with TemporaryDirectory() as tmp, patch("src.utils.game_capture.observe_window",
                side_effect=[("focused", frame), ("focused", other)]):
            with self.assertRaisesRegex(Unreadable, "Wizard101 changed"):
                capture_reveal(game, Path(tmp))
            self.assertEqual(len(list(Path(tmp).glob("*.png"))), 1)
            other.capture.assert_not_called()

    def test_reveal_capture_never_swallows_a_stop_request(self):
        from src.utils.garden_cursor import InputStop
        from src.utils.pet_training import capture_reveal
        game = Mock()
        game.wait.side_effect = InputStop("F8")
        with self.assertRaises(InputStop):
            capture_reveal(game, Mock())

    def test_reveal_diagnostics_can_fail_without_losing_live_checks(self):
        from src.utils.pet_training import capture_reveal
        game = Mock(session=GameSession("client", 42), window=5)
        frame = Mock(session=game.session, window=game.window, width=80, height=45)
        frame.capture.return_value = np.zeros((45, 80, 3), np.uint8)
        folder = Mock()
        folder.mkdir.side_effect = OSError("no storage")
        with patch("src.utils.game_capture.observe_window", return_value=("focused", frame)):
            self.assertEqual(capture_reveal(game, folder), 0)
        self.assertEqual(frame.current.call_count, 3)

    def test_reveal_bypasses_quit_even_if_screenshot_fails(self):
        from src.utils.pet_training import TalentCheck
        args = ["worker", "--live", "--launcher", "--start-game", "--train", json.dumps(asdict(LUCKY)),
                "--budget", json.dumps(asdict(TrainingBudget(1, 10, 40, 2000000000, 600, 120))),
                "--batch", "--quit-after-batch"]
        with patch("sys.argv", args), patch.object(worker, "Thread"), patch.object(worker, "emit") as emit, \
                patch.object(worker, "start_training_game", return_value=None), \
                patch.object(worker, "finish_training") as finish, patch("cv2.setNumThreads"), \
                patch("src.utils.pet_training.saved_target", return_value=LUCKY), \
                patch("src.utils.pet_training.TrainingGame"), \
                patch("src.utils.pet_training.prepare_training", return_value=LUCKY), \
                patch("src.utils.pet_training.train_batch", side_effect=TalentCheck()), \
                patch("src.utils.pet_training.capture_reveal", side_effect=OSError()):
            self.assertEqual(worker.main(), 0)
            finish.assert_not_called()
            emit.assert_any_call(talentCheck=True)
            emit.assert_any_call(complete=True, revealFrames=0)

    def test_worker_only_requests_exit_for_finished_paid_batch(self):
        client = GameSession("client", 42)
        args = ["worker", "--live", "--launcher", "--start-game", "--train", json.dumps(asdict(LUCKY)),
                "--budget", json.dumps(asdict(TrainingBudget(1, 10, 40, 2000000000, 600, 120)))]
        def batch(game, pet, budget, report, charged, verified):
            charged(120, 10)
            verified(pet, "Fancy Yogurt")
            return "1 run"
        for flags, status in [([], 0), (["--skip-once"], 0), (["--batch"], 0),
                              (["--batch", "--quit-after-batch"], 1),
                              (["--batch", "--quit-after-batch"], 0)]:
            with self.subTest(flags=flags, status=status), patch("sys.argv", args + flags), patch.object(
                    worker, "Thread"), patch.object(worker, "emit"), patch.object(
                    worker, "start_training_game", return_value=client), patch.object(
                    worker, "finish_training") as finish, patch("cv2.setNumThreads"), patch(
                    "src.utils.pet_training.saved_target", return_value=LUCKY), patch(
                    "src.utils.pet_training.TrainingGame", return_value=Mock(session=client)), patch(
                    "src.utils.pet_training.prepare_training", return_value=LUCKY), patch(
                    "src.utils.pet_training.preview_batch"), patch("src.utils.pet_training.skip_once"), patch(
                    "src.utils.pet_training.train_batch", side_effect=RuntimeError("failed") if status else batch):
                self.assertEqual(worker.main(), status)
                if "--quit-after-batch" in flags and not status:
                    self.assertEqual(finish.call_args.args[1:4], (client, 1, 1))
                else:
                    finish.assert_not_called()

    def test_existing_client_is_never_owned_and_ambiguous_start_stops(self):
        with patch.object(worker, "detect_game", side_effect=[GameSession("client", 42), GameSession("multiple")]), \
                patch.object(worker, "GameBook") as book, patch("src.utils.character_stats.hud_energy", return_value=0):
            book.return_value.session = GameSession("client", 42)
            self.assertIsNone(worker.start_training_game(Event(), Mock()))
            with self.assertRaisesRegex(RuntimeError, "single Wizard101"):
                worker.start_training_game(Event(), Mock())

    def test_pending_reveal_is_preserved_when_the_hud_is_dimmed(self):
        client = GameSession("client", 42)
        with patch.object(worker, "detect_game", return_value=client), \
                patch.object(worker, "GameBook") as book, \
                patch("src.utils.character_stats.hud_energy", return_value=None), \
                patch("src.utils.pet_menu.find_panel", return_value=None), \
                patch("src.utils.pet_snacks.find_reveal", return_value=Mock()):
            book.return_value.session = client
            self.assertIsNone(worker.start_training_game(Event(), Mock()))

    def test_handoff_requires_ownership_complete_rewards_finish_and_same_session(self):
        client, other = GameSession("client", 42), GameSession("client", 43)
        for owned, count, hud, current, expected in [
                (None, 2, 10, client, None),
                (other, 2, 10, client, None),
                (client, 1, 10, client, None),
                (client, 2, None, client, "Finish"),
                (client, 2, 10, other, "changed"),
                (client, 2, 0, client, 42)]:
            game = Mock(session=client)
            with self.subTest(expected=expected, owned=owned, count=count), patch.object(
                    worker, "detect_game", return_value=current), patch(
                    "src.utils.character_stats.hud_energy", return_value=hud), patch(
                    "src.utils.pet_snacks.locate", return_value=None):
                if isinstance(expected, str):
                    with self.assertRaisesRegex(RuntimeError, expected):
                        worker.finish_training(game, owned, count, 2, Mock())
                else:
                    self.assertEqual(worker.finish_training(game, owned, count, 2, Mock()), expected)
                if expected is None:
                    game.frame.assert_not_called()

    def test_pause_after_finish_rechecks_world_before_offering_exit(self):
        client = GameSession("client", 42)
        game = Mock(session=client, pause_on_motion=True)
        game.wait.side_effect = [None, PointerInterrupted("shift"), None, None]
        with patch.object(worker, "detect_game", return_value=client), \
                patch("src.utils.character_stats.hud_energy", return_value=10), \
                patch("src.utils.pet_snacks.locate", return_value=None):
            self.assertEqual(worker.finish_training(game, client, 1, 1, Mock()), 42)
        self.assertEqual(game.frame.call_count, 2)
        game._recover_cursor.assert_called_once()

    def test_stop_after_finish_prevents_exit(self):
        client = GameSession("client", 42)
        game = Mock(session=client)
        game.wait.side_effect = RuntimeError("Training stopped.")
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            worker.finish_training(game, client, 1, 1, Mock())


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
    def test_missing_grouped_ocr_line_retries_crops_in_order(self):
        from src.utils.pet_menu import _lines
        fields = [np.full((28, 50), n, np.uint8) for n in (1, 2, 3)]
        with patch("src.utils.pet_menu._text", side_effect=["EPIC\n4/5", "EPIC", "284/2125", "4/5"]):
            self.assertEqual(_lines(fields, retry=True), ["EPIC", "284/2125", "4/5"])
        for bad in ("", "284/2125\n4/5"):
            with patch("src.utils.pet_menu._text", side_effect=["EPIC\n4/5", "EPIC", bad]):
                with self.assertRaisesRegex(Unreadable, "row 2"):
                    _lines(fields, retry=True)

    def test_training_clears_hover_and_reads_fresh_first_page(self):
        game = TrainingGame.__new__(TrainingGame)
        game.area = (100, 200, 3440, 1440)
        game.move, game.wait, game.frame = Mock(), Mock(), Mock()
        first, fresh = menu(True), menu(True)
        with patch("src.utils.pet_scan.GameBook.open_talents", return_value=first), \
                patch("src.utils.pet_training.find_panel", return_value=fresh) as find:
            self.assertIs(game.open_talents(Mock()), fresh)
        game.move.assert_called_once_with((586, 693), seconds=.12)
        find.assert_called_once_with(game.frame.return_value)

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

    def test_skip_price_excludes_orb_fragment_without_clipping_digits(self):
        scene = np.zeros((1200, 1600, 3), np.uint8)
        button = scene[1088:1135, 618:901]
        stats = tuple(zip(LUCKY.trained, LUCKY.caps))
        with patch("src.utils.pet_training._gobblers_panel", return_value=(scene, 782, 150, 1)), \
                patch("src.utils.pet_training._stats", return_value=stats), \
                patch("src.utils.pet_training._lines") as ocr:
            for price in ("2", "4", "6", "8", "10"):
                for color in ((0, 255, 255), (255, 255, 255)):
                    button[:] = 0
                    cv.putText(button, "SKIP GAME", (16, 37), cv.FONT_HERSHEY_SIMPLEX, 1, color, 3)
                    cv.putText(button, price, (237, 37), cv.FONT_HERSHEY_SIMPLEX, 1, color, 3)
                    expected = _skip_text(button)[:, 228:]
                    button[12:17, -2:] = color  # Sliver beside the 2 in the Baby offer.
                    ocr.return_value = [price, "11/218", "Skip Game", price]
                    self.assertEqual(skip_offer(scene).cost, int(price))
                    np.testing.assert_array_equal(ocr.call_args.args[0][-1], expected)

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
    def test_resume_skip_only_after_rechecking_the_offer(self, clock):
        budget = TrainingBudget(9, 10, 138, 23500, 450, 181)
        offer = SkipOffer((500, 940), 171, 218, 10, tuple(zip(LUCKY.trained, LUCKY.caps)))
        for live in (offer, replace(offer, cost=8)):
            game = Mock(area=(25, 50, 1920, 1080), pause_on_motion=True)
            game.move.side_effect = [PointerInterrupted("shift"), None]
            charged = Mock()
            with patch("src.utils.pet_training.skip_offer", side_effect=[offer, live]):
                if live == offer:
                    skip_once(game, LUCKY, budget, Mock(), charged)
                    charged.assert_called_once_with(171, 10)
                    game._click_at_cursor.assert_called_once_with((525, 990))
                else:
                    with self.assertRaises(Unreadable):
                        skip_once(game, LUCKY, budget, Mock(), charged)
                    charged.assert_not_called()
                    game._click_at_cursor.assert_not_called()
            game._recover_cursor.assert_called_once()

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

    def test_walk_releases_forward_before_pausing_and_relocates(self):
        class InterruptedWalk(SimulatedGame):
            pause_on_motion = True
            resumed = False

            def wait(self, seconds):
                super().wait(seconds)
                if self.walking and not self.resumed:
                    raise PointerInterrupted("mid-walk")

            def _recover_cursor(self, error, stage):
                self.walking_at_pause = self.walking
                self.resumed = True
                self.wait(.6)

        game = InterruptedWalk(Pose(491, 618, 160), speed=54)
        def arrived(frame):
            x, y = game.pose.point
            return not game.opened and (x-935)**2 + (y-525)**2 <= 81

        with patch.object(MapReference, "locate", return_value=game) as locate, \
                patch("src.utils.pet_training.GRUMPY_GOBBLERS", replace(GRUMPY_GOBBLERS, arrived=arrived)), \
                patch("src.utils.pet_training.find_panel", return_value=None), \
                patch("src.utils.pet_training.reach_pavilion") as travel, \
                patch("src.utils.pet_training.equip_target", return_value=LUCKY) as equip, \
                patch("src.utils.pet_training.enter_gobblers"):
            prepare_training(game, LUCKY, Mock(), Mock())
        self.assertIsNone(game.walking_at_pause)
        self.assertGreaterEqual(locate.call_count, 2)
        self.assertTrue(arrived(None))
        travel.assert_called_once()
        equip.assert_called_once()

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

    def test_equip_waits_for_badge_and_footer_without_clicking_again(self):
        game = Mock()
        before, changing, after = menu(False), menu(True), menu(True)
        changing.image[158:206, 1144:1192] = 0
        game.read.side_effect = [(before, LUCKY.key), (before, LUCKY),
                                 (changing, LUCKY), (after, LUCKY)]
        game.clock.side_effect = [0, 1, 2]
        self.assertEqual(equip_target(game, LUCKY, Mock()), LUCKY)
        game.click.assert_called_once_with(before, "equip", quick=True)
        game.press_pets.assert_called_once_with()

    def test_unconfirmed_switch_times_out_or_stops_on_pet_change(self):
        for current, reason in ((LUCKY, "confirm the switch"), (EPIC_LEXIE, "verify")):
            game = Mock()
            before, changing = menu(False), menu(True)
            changing.image[1009:1057, 880:928] = training_icons()["equip"]
            game.read.side_effect = [(before, LUCKY.key), (before, LUCKY),
                                     (changing, LUCKY), (changing, current)]
            game.clock.side_effect = [0, 1, 2, 5]
            with self.assertRaisesRegex(Unreadable, reason):
                equip_target(game, LUCKY, Mock())
            game.click.assert_called_once_with(before, "equip", quick=True)
            game.press_pets.assert_not_called()

    def test_retry_with_pets_open_checks_location_and_skips_existing_equip(self):
        game = Mock()
        page = menu(True)
        game.frame.return_value = prompt()
        game.read.side_effect = [(page, LUCKY.key), (page, LUCKY)]
        with patch("src.utils.pet_training.find_panel", side_effect=[page, page, None, None]), \
                patch("src.utils.pet_training.gobblers_stats", return_value=tuple(zip(LUCKY.trained, LUCKY.caps))):
            self.assertEqual(prepare_training(game, LUCKY, Mock(), Mock()), LUCKY)
        self.assertEqual(game.press_pets.call_count, 2)
        game.click.assert_not_called()
        game.interact.assert_called_once_with()

    def test_stuck_pets_book_blocks_travel(self):
        game = Mock()
        with patch("src.utils.pet_training.find_panel", return_value=menu(True)), \
                patch("src.utils.pet_training.reach_pavilion") as travel, \
                self.assertRaisesRegex(Unreadable, "close"):
            prepare_training(game, LUCKY, Mock(), Mock())
        game.press_pets.assert_called_once_with()
        travel.assert_not_called()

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
        args = ["worker", "--live", "--launcher", "--start-game", "--train", json.dumps(asdict(LUCKY))]
        with patch("sys.argv", args), patch.object(pet_collection, "Thread") as listener, \
                patch.object(pet_collection, "start_training_game", return_value=None), \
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
            args = ["worker", "--live", "--launcher", "--start-game", "--train", json.dumps(asdict(replace(LUCKY, xp=111)))]
            with patch("sys.argv", args), patch.object(pet_collection, "builds_path", return_value=path), \
                    patch.object(pet_collection, "start_training_game") as startup, \
                    patch.object(pet_collection, "Thread"), patch.object(pet_collection, "emit"), \
                    patch("src.utils.pet_training.TrainingGame") as controls, patch("cv2.setNumThreads"):
                self.assertEqual(pet_collection.main(), 1)
                startup.assert_not_called()
                controls.assert_not_called()
