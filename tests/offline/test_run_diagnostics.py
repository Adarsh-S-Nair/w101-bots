"""No real desktop access. Only synthetic client pixels."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.run_diagnostics import capture_failure


class FailureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.frame = Mock(width=120, height=50)
        self.frame.session.kind = "client"
        self.frame.area = (-300, 20, 120, 50)
        self.cursor = Mock(return_value=(-278, 42))
        cursor = patch.dict("sys.modules", win32gui=Mock(GetCursorPos=self.cursor))
        cursor.start()
        self.addCleanup(cursor.stop)
        self.frame.capture.return_value = np.full((50, 120, 3), 127, np.uint8)
        observe = patch("src.run_diagnostics.observe_window", return_value=("focused", self.frame))
        self.observe = observe.start()
        self.addCleanup(observe.stop)

    def test_bounded_client_images_per_task(self):
        for _ in range(4):
            path = capture_failure(self.folder, "questing", "quest.enemy")
        self.frame.capture.assert_called_with((0, 0, 120, 50))
        self.assertTrue(path.name.endswith("-quest.enemy.png"))
        self.assertEqual(len(list(path.parent.glob("*.png"))), 3)
        self.assertEqual(set(path.parent.glob("*.json")),
                         {p.with_suffix(".json") for p in path.parent.glob("*.png")})
        np.testing.assert_array_equal(cv2.imread(str(path)), self.frame.capture.return_value)
        garden = capture_failure(self.folder, "gardening", "../../raw text")
        self.assertTrue(garden.name.endswith("-failed.png"))
        self.assertNotEqual(garden.parent, path.parent)

    def test_position_before_and_after_in_image_and_desktop_coordinates(self):
        self.cursor.side_effect = [(-278, 42), (-180, 70)]
        path = capture_failure(self.folder, "deletion", session=self.frame.session)
        data = json.loads(path.with_suffix(".json").read_text())
        self.assertEqual(data["cursorBefore"], dict(screen=[-278, 42], image=[22, 22], inside=True))
        self.assertEqual(data["cursorAfter"], dict(screen=[-180, 70], image=[120, 50], inside=False))
        self.assertEqual([data["width"], data["height"]], [120, 50])

    def test_cursor_unavailable_preserves_image_and_wrong_client_is_skipped(self):
        self.assertIsNone(capture_failure(self.folder, "deletion", session=Mock()))
        self.cursor.assert_not_called()
        self.cursor.side_effect = OSError()
        path = capture_failure(self.folder, "gear")
        self.assertTrue(path.exists())
        self.assertFalse(path.with_suffix(".json").exists())

    def test_closed_unfocused_patcher_and_trivia_are_skipped(self):
        self.assertIsNone(capture_failure(self.folder, "trivia"))
        self.observe.assert_not_called()
        self.frame.session.kind = "launcher"
        self.assertIsNone(capture_failure(self.folder, "home"))
        self.observe.return_value = ("background", None)
        self.assertIsNone(capture_failure(self.folder, "questing"))
        self.frame.capture.assert_not_called()

    def test_no_image_on_focus_change_or_failed_capture(self):
        self.frame.current.return_value = False
        self.assertIsNone(capture_failure(self.folder, "pets"))
        self.frame.capture.side_effect = OSError()
        self.assertIsNone(capture_failure(self.folder, "gear"))
        self.assertFalse(list(self.folder.iterdir()))
