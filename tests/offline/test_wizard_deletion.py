"""Simulate irreversible input with a recorder only."""
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QLineEdit

from src.automation import wizard_deletion as deletion
from src.launcher_deletion import available, confirmation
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
        monitor.detected = MAIN.key
        self.assertIsNone(available(monitor))
        monitor.detected = ICE.key
        monitor.status = "playing"
        self.assertIsNone(available(monitor))
        self.profiles.owner = ICE.key
        self.assertIsNone(deletion.disposable(self.profiles))
        self.profiles.owner = MAIN.key
        self.profiles.remember(Wizard(ICE.name, ICE.school, 3))
        self.path.write_text('{"name":"Adam IceBlade","school":"Ice","level":3}')
        self.assertIsNone(deletion.disposable(self.profiles))

    def test_native_approval_requires_inventory_and_exact_phrase(self):
        app = QApplication.instance() or QApplication([])
        dialog = confirmation(ICE, np.zeros((1440, 3440, 3), np.uint8))
        self.addCleanup(dialog.deleteLater)
        field = dialog.findChild(QLineEdit)
        check = dialog.findChild(QCheckBox)
        buttons = dialog.findChild(QDialogButtonBox)
        button = next(b for b in buttons.buttons() if buttons.buttonRole(b) == QDialogButtonBox.DestructiveRole)
        field.setText("DELETE Adam IceBlade")
        self.assertFalse(button.isEnabled())
        check.setChecked(True)
        self.assertTrue(button.isEnabled())
        self.assertFalse(button.autoDefault())
        for text in ("DELETE Adam", "DELETE Adam Raven", "DELETE Adam IceBlade ", ""):
            field.setText(text)
            self.assertFalse(button.isEnabled())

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


class Workflow(unittest.TestCase):
    def setUp(self):
        self.session = Mock(kind="client")
        self.game = Mock()
        self.verify = Mock()
        for name, mock in (("detect_game", Mock(return_value=self.session)),
                           ("DeletionGame", Mock(return_value=self.game)), ("_verify", self.verify)):
            context = patch.object(deletion, name, mock)
            context.start()
            self.addCleanup(context.stop)

    def review(self, approve=True):
        return deletion.review_deletion(ICE, self.session, lambda _: approve, lambda: False, lambda: True)

    def test_recheck_before_every_click_and_single_submission(self):
        self.review()
        self.assertEqual([c.args[2] for c in self.verify.call_args_list],
                         ["selection", "selection", "empty", "empty", "ready", "ready"])
        self.assertEqual(self.game.click.call_count, 3)
        self.game.type_word.assert_called_once_with()

    def test_cancel_never_types(self):
        self.review(False)
        self.game.click.assert_called_once()
        self.game.type_word.assert_not_called()

    def test_changed_screen_at_every_stage(self):
        for index, clicks in enumerate((0, 0, 1, 1, 2, 2)):
            self.game.reset_mock()
            self.verify.side_effect = [None]*index + [RuntimeError("changed")]
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.review()
            self.assertEqual(self.game.click.call_count, clicks)

    def test_no_retry_if_submission_uncertain(self):
        self.game.click.side_effect = [None, None, RuntimeError()]
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.review()
        self.assertEqual(self.game.click.call_count, 3)

    def test_expiry_after_last_read_never_submits(self):
        with patch.object(deletion.time, "monotonic", side_effect=[0, 50, 61]):
            with self.assertRaisesRegex(RuntimeError, "expired"):
                self.review()
        self.assertEqual(self.game.click.call_count, 2)

    def test_replaced_client_after_approval(self):
        deletion.detect_game.side_effect = [self.session, Mock(kind="client")]
        with self.assertRaises(RuntimeError):
            self.review()
        self.game.type_word.assert_not_called()
