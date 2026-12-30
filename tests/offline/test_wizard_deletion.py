"""Simulate irreversible input with a recorder only."""
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.automation import wizard_deletion as deletion
from src.launcher_deletion import DeletionReview, DeletionWorker, available
from src.wizard_profiles import Wizard, Profiles


ICE = Wizard("Adam IceBlade", "Ice", 2)
MAIN = Wizard("Adam Raven", "Fire", 151)


class Protection(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.profiles = Profiles()
        self.profiles.remember(MAIN)
        self.profiles.remember(ICE, select=True)
        self.path = self.profiles.path.with_name("disposable-wizard.json")

    def test_closed_by_default_and_blocks_owner_high_level_or_mismatch(self):
        for data in (None, "{}", "broken", '{"name":"Adam Raven","school":"Fire","level":151}',
                     '{"name":"Adam IceBlade","school":"Ice","level":1}',
                     '{"name":"Adam IceBlade","school":"Fire","level":2}'):
            if data:
                self.path.write_text(data)
            self.assertIsNone(deletion.disposable(self.profiles))
        self.path.write_text('{"name":"Adam IceBlade","school":"Ice","level":2}')
        monitor = Mock(status="selection", detected=ICE.key, profiles=self.profiles)
        monitor.session.kind = "client"
        self.assertEqual(available(monitor), ICE)
        for status in ("playing", "saved", "unconfirmed"):
            monitor.status = status
            monitor.detected = None
            self.assertEqual(available(monitor), ICE)
        monitor.can_switch.return_value = False
        self.assertIsNone(available(monitor))
        self.profiles.owner = ICE.key
        self.assertIsNone(deletion.disposable(self.profiles))
        self.profiles.owner = MAIN.key
        self.profiles.remember(Wizard(ICE.name, ICE.school, 3))
        self.path.write_text('{"name":"Adam IceBlade","school":"Ice","level":3}')
        self.assertIsNone(deletion.disposable(self.profiles))

    def test_archive_preserves_history_and_reuse_is_clean(self):
        self.path.write_text('{"name":"Adam IceBlade","school":"Ice","level":2}')
        folder = self.profiles.folder(ICE.key)
        folder.mkdir(parents=True)
        (folder / "character.json").write_text("old stats")
        dest = self.profiles.archive_deleted(ICE)
        saved = Profiles()
        self.assertEqual(saved.active, MAIN.key)
        self.assertEqual(saved.entries, {MAIN.key: MAIN})
        self.assertFalse(self.path.exists())
        self.assertEqual((dest / ICE.key / "character.json").read_text(), "old stats")
        saved.remember(ICE, select=True)
        self.assertFalse(saved.folder(ICE.key).exists())
        self.assertIsNone(deletion.disposable(saved))

    def test_archive_protects_owner_and_changed_target_and_rolls_back(self):
        self.path.write_text('{"name":"Adam IceBlade","school":"Ice","level":2}')
        for target in (MAIN, Wizard(ICE.name, ICE.school, 1)):
            with self.assertRaises(ValueError):
                self.profiles.archive_deleted(target)
        folder = self.profiles.folder(ICE.key)
        folder.mkdir(parents=True)
        with patch.object(self.profiles, "_save", side_effect=OSError):
            with self.assertRaises(OSError):
                self.profiles.archive_deleted(ICE)
        self.assertTrue(folder.exists())
        self.assertTrue(self.path.exists())
        self.assertEqual(Profiles().entries[ICE.key], ICE)

    def test_confirmation_bound_to_wizard_word_and_dialog(self):
        review = DeletionReview(ICE)
        valid = dict(token=review.token, id=ICE.key, phrase="abracadabra")
        self.assertEqual(review.confirm(valid).target, ICE)
        self.assertEqual(review.confirm(dict(valid, phrase="ABRACADABRA")).target, ICE)
        for bad in (None, ICE.key, {}, dict(valid, id=MAIN.key), dict(valid, token="stale")):
            self.assertIsNone(review.confirm(bad))
        for phrase in (None, True, "", "abracadabr", "ABRACADABRA ", "DELETE Adam IceBlade"):
            self.assertIsNone(review.confirm(dict(valid, phrase=phrase)))
        with patch.object(deletion.time, "monotonic", return_value=review.expires):
            self.assertIsNone(review.confirm(valid))

    def test_worker_keeps_failure_stage_even_with_no_screenshot(self):
        worker = DeletionWorker(deletion.DeletionRequest(ICE, deletion.time.monotonic()+60), Mock())

        def fail(*args, report, **kwargs):
            report("Testing final button")
            raise RuntimeError("Wizard changed")

        with patch("src.launcher_deletion.review_deletion", side_effect=fail), \
                patch("src.launcher_deletion.capture_failure", return_value=None) as capture:
            worker.run()
        capture.assert_called_once_with(self.path.parent / "wizards" / ICE.key,
                                        "deletion", session=worker.session)
        saved = self.path.with_name("wizard-deletion-last.json").read_text()
        self.assertIn("Testing final button", saved)
        self.assertIn("Wizard changed", saved)

    def test_banner_and_full_question_are_independent(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[778:832, 1556:1882, 2] = 80
        for seen in (None, MAIN, Wizard(ICE.name, "Fire", 2), Wizard(ICE.name, "Ice", 1),
                     Wizard("Adam Raven", "Ice", 2), Wizard("Adamiceblade", "Ice", 2)):
            with patch.object(deletion, "_parse", return_value=seen):
                self.assertFalse(deletion._matches(frame, ICE, "empty"))
        with patch.object(deletion, "_parse", return_value=ICE):
            for name in ("Adam Raven", "Adam", "Adam IceBlades", "Adam IceBlade"):
                labels = ["DELETE CHARACTER", f"Are you sure you want to delete {name}?",
                          "To confirm type the word ABRACADABRA and press Delete.", "CANCEL"]
                with patch.object(deletion, "_text", side_effect=labels):
                    self.assertEqual(deletion._matches(frame, ICE, "empty"), name == ICE.name)
        other = frame.copy()
        other[40:55, 1600:1608] = (170, 90, 0)
        self.assertFalse(deletion._unchanged(frame, other, "ready"))


class ReachSelection(unittest.TestCase):
    def setUp(self):
        self.game = Mock()
        self.world = np.zeros((1440, 3440, 3), np.uint8)
        self.book = self.world.copy()
        self.selection = self.world.copy()
        self.selection[1359:1405, 1600:1840] = (0, 255, 255)
        self.selection[20:130, 1600:1840] = (200, 120, 0)
        for name, mock in (("detect_game", Mock(return_value=self.game.session)),
                           ("_world", Mock(return_value=True)),
                           ("_parse", Mock(return_value=ICE)),
                           ("book_open", lambda frame: frame is self.book)):
            context = patch.object(deletion, name, mock)
            context.start()
            self.addCleanup(context.stop)

    def reach(self, *frames, selection_only=False):
        self.game.frame.side_effect = frames
        deletion._reach_selection(self.game, ICE, selection_only, lambda: True, Mock())

    def test_quits_once_after_verifying_character_and_waits_for_banner(self):
        self.reach(self.world, self.book, self.book, self.world, self.world, self.selection)
        self.assertEqual(self.game.character_book.call_count, 2)
        self.game.quit_to_selection.assert_called_once_with()
        self.game.click.assert_not_called()

    def test_already_in_book(self):
        self.reach(self.book, self.book, self.world, self.selection)
        self.game.character_book.assert_called_once_with()
        self.game.quit_to_selection.assert_called_once_with()

    def test_no_navigation_on_selection_or_unexpected_world_after_launch(self):
        self.reach(self.selection)
        self.reach(self.selection, selection_only=True)
        with self.assertRaises(RuntimeError):
            self.reach(self.world, selection_only=True)
        self.game.character_book.assert_not_called()
        self.game.quit_to_selection.assert_not_called()

    def test_never_quit_wrong_or_unreadable_character(self):
        for seen in (MAIN, None, Wizard(ICE.name, "Ice", 1), Wizard(ICE.name, "Storm", 2)):
            deletion._parse.return_value = seen
            with self.assertRaisesRegex(RuntimeError, "mismatch"):
                self.reach(self.world, self.book)
        self.game.quit_to_selection.assert_not_called()

    def test_no_quit_if_session_replaced_or_book_fails_to_open(self):
        with self.assertRaisesRegex(RuntimeError, "open the Character book"):
            self.reach(self.world, self.world)
        deletion.detect_game.return_value = Mock()
        with self.assertRaisesRegex(RuntimeError, "same game"):
            self.reach(self.world, self.book, self.book, self.world)
        self.game.quit_to_selection.assert_not_called()


class ButtonRendering(unittest.TestCase):
    def setUp(self):
        self.game = Mock()
        self.empty = np.zeros((1440, 3440, 3), np.uint8)
        self.yellow = self.empty.copy()
        self.yellow[900:920, 1550:1600] = (0, 255, 255)
        self.white = self.empty.copy()
        self.white[900:920, 1550:1600] = 255

    def test_waits_through_enable_and_hover_animation_without_clicking(self):
        self.game.frame.side_effect = [self.empty, self.yellow, self.yellow, self.yellow, self.white, self.white]
        for hover, expected in ((False, self.yellow), (True, self.white)):
            self.assertIs(deletion._settled_button(self.game, self.empty, hover=hover), expected)
        self.game.click.assert_not_called()

    def test_wrong_prompt_and_disabled_or_unhighlighted_button_abort(self):
        for frame, hover in ((self.empty, False), (self.yellow, True)):
            self.game.frame.return_value = frame
            with self.assertRaisesRegex(RuntimeError, "consistently"):
                deletion._settled_button(self.game, self.empty, hover=hover)
        self.white[548:559, 1840:1860] = 255
        self.game.frame.return_value = self.white
        with self.assertRaisesRegex(RuntimeError, "changed"):
            deletion._settled_button(self.game, self.empty, hover=True)
        self.game.click.assert_not_called()


class Workflow(unittest.TestCase):
    def setUp(self):
        self.session = Mock(kind="client")
        self.game = Mock()
        self.verify = Mock()
        for name, mock in (("_reach_selection", Mock()), ("detect_game", Mock(return_value=self.session)),
                           ("_settled_button", Mock()), ("_returned_wizard", Mock(return_value=Wizard("Other Wizard", "Fire", 10))),
                           ("DeletionGame", Mock(return_value=self.game)), ("_verify", self.verify)):
            context = patch.object(deletion, name, mock)
            context.start()
            self.addCleanup(context.stop)

    def review(self, canceled=False):
        request = deletion.DeletionRequest(ICE, deletion.time.monotonic() + 180)
        return deletion.review_deletion(request, self.session, lambda: canceled, lambda: True)

    def test_recheck_before_every_click_and_single_submission(self):
        self.review()
        self.assertEqual([c.args[2] for c in self.verify.call_args_list],
                         ["selection", "selection", "empty", "empty", "ready", "ready"])
        self.assertEqual(self.game.click.call_count, 3)
        self.game.type_word.assert_called_once_with()

    def test_cancel_never_types(self):
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.review(canceled=True)
        self.session.activate.assert_not_called()
        self.game.click.assert_not_called()
        self.game.type_word.assert_not_called()

    def test_changed_screen_at_every_stage(self):
        for index, clicks in enumerate((0, 0, 1, 1, 2, 2)):
            self.game.reset_mock()
            self.verify.side_effect = [None]*index + [RuntimeError("changed")]
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.review()
            self.assertEqual(self.game.click.call_count, clicks)

    def test_unchanged_or_unstable_roster_is_uncertain(self):
        deletion._returned_wizard.side_effect = [ICE, ICE, None, Wizard("Other", "Fire", 100)] * 4
        with patch.object(deletion, "_same_prompt", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                self.review()
        self.assertEqual(self.game.click.call_count, 3)

    def test_no_retry_if_submission_uncertain(self):
        self.game.click.side_effect = [None, None, RuntimeError()]
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.review()
        self.assertEqual(self.game.click.call_count, 3)

    def test_no_retry_if_prompt_remains_after_click(self):
        deletion._returned_wizard.return_value = None
        with patch.object(deletion, "_same_prompt", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "stayed open"):
                self.review()
        self.assertEqual(self.game.click.call_count, 3)
        self.game.type_word.assert_called_once_with()

    def test_expiry_after_last_read_never_submits(self):
        def reading(*args, **kwargs):
            if self.verify.call_count == 6:
                clock.return_value = 181

        self.verify.side_effect = reading
        with patch.object(deletion.time, "monotonic", return_value=0) as clock:
            with self.assertRaisesRegex(RuntimeError, "expired"):
                self.review()
        self.assertEqual(self.game.click.call_count, 2)

    def test_replaced_client_after_approval(self):
        deletion.detect_game.side_effect = [self.session, self.session, Mock(kind="client")]
        with self.assertRaises(RuntimeError):
            self.review()
        self.game.type_word.assert_not_called()
