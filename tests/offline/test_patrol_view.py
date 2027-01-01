"""Screen-only patrol ranging and launcher capture, without a game session."""
from importlib.util import find_spec
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.navigation import patrol_view
from src.navigation.camera import FloorCamera
from src.navigation.terrain import BLOCKED, STREET


class PatrolViewTests(unittest.TestCase):
    outline = [[1100, 540], [1140, 540], [1140, 630], [1100, 630]]

    def measure(self, outline, terrain=STREET):
        image = np.full((1440, 3440, 3), 145, np.uint8)
        votes = np.zeros((180, 430, 4), np.float32)
        votes[:, :, terrain] = 1
        view = patrol_view.PatrolView()
        view.camera = Mock()
        view.camera.estimate.return_value = FloorCamera()
        with patch.object(patrol_view, "_ranks", return_value=[(1120, 450, 24, 100)]), \
                patch.object(patrol_view, "figure", return_value=(1120, 632, outline)), \
                patch.object(patrol_view, "segment", return_value=votes):
            return view.measure(image, 10.)

    def test_ring_centered_on_visible_feet_with_body_cutout(self):
        sample = self.measure(self.outline)
        self.assertTrue(sample["manual"])
        self.assertEqual(sample["zones"], [(1120, 631, 631, patrol_view.PATROL_RADIUS)])
        self.assertEqual(sample["figures"], [self.outline])
        self.assertTrue(sample["floor"])

    def test_label_alone_and_blocked_ground_are_not_patrols(self):
        self.assertFalse(self.measure([])["zones"])
        self.assertFalse(self.measure(self.outline, BLOCKED)["zones"])


@unittest.skipUnless(find_spec("PySide6"), "Install requirements-launcher.txt")
class PatrolMonitorTests(unittest.TestCase):
    def test_focused_capture_and_late_result_after_toggle_off(self):
        from src.launcher_observer import PatrolMonitor
        from tests.offline.test_pavilion_travel import hud
        window = Mock()
        monitor = PatrolMonitor(window)
        monitor.configure(True)
        frame = Mock(width=3440, height=1440, window=15)
        frame.session.pid = 42
        frame.current.return_value = True
        with patch("src.utils.game_capture.capture_client", return_value=hud()) as capture, \
                patch.object(patrol_view.PatrolView, "measure", return_value={"manual": True}):
            result = monitor.sample(frame)
            monitor.receive(result, 1)
            window.vision.present.assert_called_once_with({"manual": True, "client": [15, 42]})
            frame.current.return_value = False
            monitor.receive(monitor.sample(frame), 2)
            window.vision.dismiss.assert_called_once()
            capture.assert_called_once()
            monitor.configure(False)
            monitor.receive(result, 3)
            window.vision.present.assert_called_once()
