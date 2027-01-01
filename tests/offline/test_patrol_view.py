"""Screen-only patrol ranging and launcher capture, without a game session."""
from importlib.util import find_spec
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.navigation import patrol_view
from src.navigation.camera import FloorCamera
from src.navigation.local_map import Track
from src.navigation.patrol_preview import PatrolMotion, preview
from src.navigation.patrol_territory import Territory
from src.navigation.terrain import BLOCKED, GRASS, PATH, STREET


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
        self.assertEqual(sample["zones"], [(1120, 631, 631, patrol_view.PATROL_RADIUS*.75)])
        self.assertEqual(sample["figures"], [self.outline])
        self.assertTrue(sample["floor"])

    def test_label_alone_and_blocked_ground_are_not_patrols(self):
        self.assertFalse(self.measure([])["zones"])
        self.assertFalse(self.measure(self.outline, BLOCKED)["zones"])

    def test_overlap_needs_both_double_badge_and_two_bodies(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        rank = (1100, 400, 26, 204)
        frame[400:424, 1000:1200] = (0, 0, 235)
        frame[430:449, 1020:1064] = (0, 190, 0)
        frame[470:515, 1076:1090] = (180, 10, 180)
        self.assertFalse(patrol_view._fairies(frame, rank, False))
        frame[475:528, 1103:1119] = (180, 10, 180)
        pair = patrol_view._fairies(frame, rank, False)
        self.assertEqual(len(pair), 2)
        self.assertLess(pair[0][0], pair[1][0])
        frame[430:449, 1044:1064] = 0
        self.assertFalse(patrol_view._fairies(frame, rank, False))


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.camera = FloorCamera()
        self.votes = np.zeros((180, 430, 4), np.float32)
        self.votes[:, :, STREET] = 1

    def predict(self, x, y, velocity=(0., 0.), percent=75):
        u, v = self.camera.pixel(x, y)
        zone = (u, v, v, patrol_view.PATROL_RADIUS*percent/100)
        return preview(self.votes, self.camera, [zone], [velocity], 0, True)

    def test_distant_collision_warns_without_blocking_the_next_stride(self):
        action, path = self.predict(0., 2.7)
        self.assertEqual(action, "Continue · crossing ahead")
        self.assertEqual(set(point[2] for point in path), {0, 1, 2})
        self.assertEqual(path[-1][2], 2)
        self.assertEqual(self.predict(0., 1.25)[0], "Stop")

    def test_incoming_and_departing_patrol_at_the_same_position(self):
        self.assertEqual(self.predict(.98, 1., (-.6, 0.))[0], "Turn left")
        self.assertEqual(self.predict(.98, 1., (.6, 0.))[0], "Continue")
        self.assertEqual(self.predict(0., 1.75, (0., -.6))[0], "Stop")

    def test_radius_is_shared_by_decision_and_drawing(self):
        self.assertEqual(self.predict(0., 1.75, percent=100)[0], "Stop")
        self.assertTrue(self.predict(0., 1.75, percent=75)[0].startswith("Continue"))
        self.assertEqual(patrol_view.PATROL_RADIUS, 1.03)

    def test_no_arrow_or_missing_floor(self):
        self.assertEqual(preview(self.votes, self.camera, [], [], None, False)[0], "Continue")
        self.votes.fill(0)
        self.assertEqual(preview(self.votes, self.camera, [], [], 0, False), ("Check ground", []))

    def test_motion_requires_repeat_observations_and_compensates_for_camera(self):
        motion = PatrolMotion()
        frame = np.zeros((1440, 3440, 3), np.uint8)

        def measure(t, x):
            u, v = self.camera.pixel(x, 1.)
            return motion.measure(frame, self.votes, self.camera, [(u, v, v, .77)], t, True)[0]

        with patch("src.navigation.patrol_preview._register", return_value=(np.eye(2), [-.1, 0.])):
            for i in range(4):
                self.assertEqual(measure(i*.2, 1.-i*.1), (0., 0.))
            self.assertFalse(any(t.confirmed for t in motion.territory.trails.values()))
            self.assertGreater(measure(.8, .75)[0], .09)
            self.assertEqual(measure(2., .8), (0., 0.))

    def test_territory_moves_with_floor_when_label_drops_and_resets_on_bad_alignment(self):
        motion = PatrolMotion()
        self.votes[:, 211:219] = np.eye(4)[BLOCKED]
        frame = np.zeros((1440, 3440, 3), np.uint8)
        with patch("src.navigation.patrol_preview._register", return_value=(np.eye(2), [0., 0.])) as register:
            for i in range(5):
                u, v = self.camera.pixel(.5+i*.15, 2.)
                motion.measure(frame, self.votes, self.camera, [(u, v, v, .77)], i*.2, False)
            area = motion.territory
            self.assertTrue(area.contours(self.camera))
            register.return_value = (np.array([[0., -1.], [1., 0.]]), [.25, .1])
            motion.measure(frame, self.votes, self.camera, [], 1., True)
            np.testing.assert_allclose(next(iter(area.trails.values())).points[0, :2], [-1.75, .6])
            sampled = area.sample(np.array([[.5, -1.75]]), np.array([[2., .6]]))
            self.assertEqual(sampled[0, 0], 0.)
            self.assertGreater(sampled[0, 1], .5)
            register.return_value = None
            motion.measure(frame, self.votes, self.camera, [], 1.2, True)
            self.assertFalse(area.trails)
            self.assertIsNone(area.field)

    def test_shared_surface_marks_the_gap_outside_both_pull_radii(self):
        for surface in (STREET, GRASS):
            self.votes[:] = np.eye(4)[surface]
            area = Territory()
            tracks = [Track(x, 2., 0., radius=.5) for x in (-1.4, 1.4)]
            area.observe(tracks, 0., self.camera, self.votes)
            self.assertEqual(len(area.contours(self.camera)), 1)
            side = np.linspace(-1.4, 1.4, 30)[None, :]
            self.assertGreater(area.sample(side, np.full_like(side, 2.)).min(), .5)
            action, path = preview(self.votes, self.camera, [], [], 0., True, area)
            self.assertEqual(action, "Continue")
            self.assertEqual(max(p[2] for p in path), 1)
            u, v = self.camera.pixel(0., 1.2)
            live = preview(self.votes, self.camera, [(u, v, v, .77)], [(0., 0.)], 0., True, area)
            self.assertEqual(live[0], "Stop")
            area.observe([], .2, self.camera, self.votes)
            self.assertIsNone(area.field)

    def test_preview_prefers_adjacent_clear_path(self):
        self.votes[:, :210] = np.eye(4)[PATH]
        area = Territory()
        area.observe([Track(1., 2., 0., radius=.5)], 0., self.camera, self.votes)
        risk = area.sample(np.array([[-1., 1.]]), np.array([[2., 2.]]))
        self.assertEqual(risk[0, 0], 0.)
        self.assertGreater(risk[0, 1], .5)
        self.assertEqual(preview(self.votes, self.camera, [], [], 12., True)[0], "Turn right")
        self.assertEqual(preview(self.votes, self.camera, [], [], 12., True, area)[0], "Turn left")

    def test_wall_separates_occupied_roads(self):
        self.votes[:, 207:224] = np.eye(4)[BLOCKED]
        area = Territory()
        tracks = [Track(x, 2., 0., radius=.5) for x in (-1., 1.)]
        side = np.array([[-1., 0., 1.]])
        area.observe(tracks[:1], 0., self.camera, self.votes)
        self.assertEqual(area.sample(side, np.full_like(side, 2.))[0, 2], 0.)
        area.observe(tracks, .2, self.camera, self.votes)
        self.assertEqual(len(area.contours(self.camera)), 2)
        self.assertLess(area.sample(side, np.full_like(side, 2.))[0, 1], .35)

    def test_separate_roads_reinforce_independently_then_expire(self):
        self.votes[:, 206:224] = np.eye(4)[PATH]
        area = Territory()
        tracks = [Track(x, 2., 0., radius=.55) for x in (-1., 1.)]
        for i in range(3):
            for track in tracks:
                track.y += .15
            area.observe(tracks, i*.2, self.camera, self.votes)
        side = np.array([[-1., 0., 1.]])
        ahead = np.full_like(side, 2.3)
        initial = area.sample(side, ahead)
        self.assertEqual(initial[0, 1], 0.)
        self.assertGreater(initial[0, 0], .5)
        area.observe([tracks[0]], 4., self.camera, self.votes)
        repeated = area.sample(side, ahead)
        self.assertGreater(repeated[0, 0], initial[0, 0])
        self.assertEqual(repeated[0, 2], initial[0, 2])
        area.observe([], 15., self.camera, self.votes)
        self.assertLess(area.sample(side, ahead)[0, 2], initial[0, 2])
        area.observe([], 23., self.camera, self.votes)
        self.assertFalse(area.trails)
        self.assertFalse(area.contours(self.camera))


@unittest.skipUnless(find_spec("PySide6"), "Install requirements-launcher.txt")
class PatrolMonitorTests(unittest.TestCase):
    def test_previous_radius_cannot_repaint_over_a_new_selection(self):
        from src.launcher_observer import PatrolMonitor
        window = Mock()
        monitor = PatrolMonitor(window)
        monitor.configure(True)
        stale = patrol_view.PatrolView(75)
        monitor.set_radius(50)
        monitor.receive((stale, {"manual": True}, ""), 3)
        window.vision.present.assert_not_called()
        self.assertIsNone(monitor.reader)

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
