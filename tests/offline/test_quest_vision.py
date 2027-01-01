"""Display checks only. No client, movement or inference."""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication

from src import launcher_vision as display, quest_vision as vision


class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.game = SimpleNamespace(window=101, session=SimpleNamespace(pid=31))
        with patch.dict(os.environ, W101_QUEST_VISION="1"):
            vision.bind(self.game)
        self.addCleanup(vision._view.pool.shutdown)
        self.addCleanup(setattr, vision._view, "client", None)
        self.addCleanup(setattr, display, "_current", None)

    def packet(self):
        view = np.empty(1)
        output = io.StringIO()
        with redirect_stdout(output):
            vision.rank(view, 1300, 320, 200, 30)
            vision.blocked_by(1300)
            vision.route(view, -13, None, 0)
            from src.navigation.terrain import PATH
            votes = np.zeros((180, 430, 4), np.float32)
            votes[70:145, 150:280, PATH] = .9
            fresh = np.empty(1)
            vision.terrain(fresh, votes)
            vision.report(fresh, "Following path", 5, -2)
        return [json.loads(line[len(vision.PREFIX):]) for line in output.getvalue().splitlines()]

    def test_boxes_and_veto_expire_with_the_frame(self):
        stopped, fresh = self.packet()
        self.assertEqual(stopped["action"], "Avoiding patrol")
        self.assertEqual(stopped["boxes"], [[1300, 320, 200, 30, True]])
        self.assertFalse(fresh["boxes"])
        self.assertEqual((fresh["goal"], fresh["steer"]), (5, -2))

    def test_navigation_records_contacts_without_drawing_pull_areas(self):
        from src.navigation.camera import FloorCamera
        output = io.StringIO()
        saved = []
        zones = [(1450, 520, 555, 1.)]
        with redirect_stdout(output), vision.record_decisions(lambda f, s: saved.append(s)), \
                patch.object(vision, "_visible_ground", side_effect=AssertionError):
            vision.report(np.empty(1), "Following quest", 5, 0, zones=zones,
                          ground=np.empty(1), camera=FloorCamera(), running=True)
        shown = json.loads(output.getvalue()[len(vision.PREFIX):])
        self.assertEqual(shown["zones"], [])
        self.assertEqual(saved[0]["zones"], zones)
        self.assertEqual(saved[0]["sent"], shown["sent"])

    def test_only_nearby_connected_terrain_is_shaded(self):
        from src.navigation.terrain import PATH, GRASS
        votes = np.zeros((180, 430, 4), np.float32)
        votes[100:126, 174:195, PATH] = .8
        votes[90:144, 285:400, GRASS] = 1
        from src.navigation.floor_preview import side_floor
        floor = side_floor(votes, [])
        self.assertTrue(floor.any())
        self.assertFalse(floor[:, 200:].any())

    def test_route_stays_on_selected_side_even_if_other_side_is_wider(self):
        from src.navigation.floor_preview import preview
        from src.navigation.terrain import PATH, STREET
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:145, 140:211, PATH] = 1
        votes[70:145, 211:219, STREET] = 1
        votes[70:145, 219:365, PATH] = 1
        for sign in (-1, 1):
            rows = preview(votes, [], None, 0, {}, [], lane=[sign*200, sign*400])
            self.assertGreater(len(rows), 40)
            for y, left, right in rows:
                self.assertLess(left, right)
                if sign < 0:
                    self.assertLessEqual(right, 211*8)
                else:
                    self.assertGreaterEqual(left, 219*8)

    def test_crossing_survey_does_not_flash_departure_patch(self):
        from src.navigation.floor_preview import preview
        from src.navigation.terrain import PATH
        votes = np.zeros((180, 430, 4), np.float32)
        votes[132:145, 155:275, PATH] = 1
        self.assertTrue(preview(votes, [], None, 0, {}, []))
        patrols = SimpleNamespace(tracks=[])
        self.assertFalse(preview(votes, [], patrols, 0, {}, []))
        votes[88:132, 155:275, PATH] = 1
        self.assertTrue(preview(votes, [], patrols, 0, {}, []))

    def test_no_path_across_gap_without_committed_crossing(self):
        from src.navigation.floor_preview import preview, crossing_preview
        from src.navigation.terrain import PATH, STREET
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:145, 155:275, PATH] = 1
        votes[98:104, :, STREET] = 1
        rows = preview(votes, [], None, 0, {}, [])
        self.assertGreaterEqual(rows[-1][0], 104*8)
        self.assertFalse(crossing_preview(0))
        self.assertLess(crossing_preview(2)[-1][0], 98*8)
        votes[104:] = 0
        self.assertFalse(preview(votes, [], None, 0, {}, []))

    def test_history_supports_one_weak_frame_but_never_overrides_a_veto(self):
        from src.navigation.floor_preview import FloorHistory, preview
        from src.navigation.terrain import PATH, STREET, BLOCKED
        strong = np.zeros((180, 430, 4), np.float32)
        strong[70:145, 170:260, PATH] = 1
        weak = strong.copy()
        weak[116:129, 170:260] = (.35, .4, .25, 0)

        def run(votes, at, heading=0, obstacles=()):
            return preview(votes, [], None, heading, {}, obstacles, steer=0,
                           history=history, stamp=at)

        for barrier in (STREET, BLOCKED):
            history = FloorHistory()
            original = run(strong, 1)
            self.assertGreater(len(original), 60)
            self.assertEqual(run(weak, 1.3), original)
            self.assertLess(len(run(weak, 1.5)), 20)
            run(strong, 2)
            self.assertLess(len(run(weak, 2.2, 30)), 20)
            run(strong, 3)
            self.assertLess(len(run(weak, 4)), 20)
            blocked = weak.copy()
            blocked[116:122] = 0
            blocked[116:122, :, barrier] = 1
            run(strong, 5)
            self.assertGreater(run(blocked, 5.2)[-1][0], 960)
            run(strong, 6)
            self.assertGreater(run(weak, 6.2, obstacles=[(1000, 928, 1500, 48)])[-1][0], 960)

    def test_close_camera_needs_an_underfoot_lane_and_a_visible_shoulder(self):
        from src.navigation.floor_preview import preview
        from src.navigation.terrain import PATH, STREET
        votes = np.zeros((180, 430, 4), np.float32)
        votes[82:142, 239:257, PATH] = 1
        bank = [[[2200, 650], [2250, 1080]]]
        relief = np.zeros((182, 298))
        relief[:, 119:179] = 1

        def run(banks=bank, lane=(55, 107)):
            return preview(votes, banks, None, -3, {}, [], lane, 8, foreground=relief)

        self.assertFalse(run(banks=[]))
        self.assertFalse(run(lane=None))
        self.assertFalse(run(lane=(460, 236)))
        rows = run()
        self.assertGreater(len(rows), 45)
        self.assertTrue(all(1450 < a < b < 2100 for _, a, b in rows))
        votes[100:108, :, STREET] = 1
        self.assertGreaterEqual(run()[-1][0], 108*8)
        votes.fill(0)
        self.assertFalse(run())

    def test_route_follows_steering_on_open_floor(self):
        from src.navigation.floor_preview import _corridor
        room = np.ones((180, 430), bool)
        for sign in (-1, 1):
            rows = _corridor(room, None, sign*20)
            _, a, b = rows[-1]
            self.assertGreater(sign*((a+b)/2-1720), 200)
            self.assertLess(b-a, rows[0][2]-rows[0][1])

    def test_preview_shows_only_a_single_continuous_route(self):
        import cv2
        stopped, fresh = self.packet()
        pixels = np.zeros((360, 860, 3), np.uint8)
        display._current = stopped
        display.decorate_preview(pixels, self.game)
        self.assertFalse(pixels.any())
        # Even a packet containing all the old diagnostics paints one shape.
        fresh.update(boxes=[[1300, 320, 200, 30, False]], obstacles=[[128, 600, 80, 160]],
                     checks=[89], tracks=[[[100, 150], [200, 300]]], target=470)
        display._current = fresh
        display.decorate_preview(pixels, self.game)
        mask = pixels.any(axis=2).astype(np.uint8)
        self.assertEqual(cv2.connectedComponents(mask)[0], 2)
        self.assertFalse(mask[:130].any())
        self.assertFalse(mask[:, :300].any())
        for row in mask[mask.any(axis=1)]:
            self.assertEqual(np.count_nonzero(np.diff(np.pad(row, 1))), 2)

    def test_empty_route_hides_and_invalidates_pending_preview(self):
        stopped, fresh = self.packet()
        widget = display.QuestVision()
        self.addCleanup(widget.dismiss)
        gui = SimpleNamespace(GetForegroundWindow=lambda: self.game.window)
        with patch.dict(sys.modules, win32gui=gui), patch.object(widget, "hide") as hide:
            stopped["at"] = fresh["at"]
            stopped["sequence"] = fresh["sequence"]+1
            widget.receive(json.dumps(stopped))
            widget.receive(json.dumps(fresh))
            hide.assert_called_once()
            self.assertFalse(display._current["route"])

    def test_trial_keeps_first_and_last_frames_and_matches_async_path(self):
        import cv2
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        from src.automation import quest_trials as trials
        from src.navigation import terrain
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        game.session = self.game.session
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:145, 150:280, terrain.PATH] = 1
        with TemporaryDirectory() as folder, patch.object(trials, "data_folder", return_value=Path(folder)), \
                patch.object(terrain, "segment", return_value=votes), patch.object(terrain, "MODEL") as model:
            model.is_file.return_value = True
            with vision.record_decisions(trial.decision), redirect_stdout(io.StringIO()):
                trial.frame()
                game.wait(.05)
                with trial.pressed("w"):
                    vision.report(trial.frame(), "Following edge", 5, -2, lane=[-60, -150])
                    game.wait(.1)
                for i in range(101):
                    game.wait(.75)
                    trial.frame()
                game.wait(.05)
                trial.frame()
            trial.review(False)
            with ZipFile(Path(folder)/"navigation/interrupted.zip") as archive:
                data = json.loads(archive.read("run.json"))
                self.assertEqual(len(data["views"]), 104)
                (index, sample), = [pair for pair in data["decisions"]
                                    if pair[1]["action"] != "Observing ground"]
                self.assertEqual(index, 1)
                self.assertTrue(sample["route"])
                self.assertIn("sent", sample)
                self.assertEqual(data["inputs"][0][0], "w")
                pixels = cv2.imdecode(np.frombuffer(archive.read(data["views"][index][0]), np.uint8), 1)
                self.assertEqual(pixels.shape, (720, 1720, 3))
                self.assertFalse(pixels[610:].any())

    def test_depth_only_decision_uses_the_same_route(self):
        from src.navigation import terrain
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:145, 150:280, terrain.PATH] = 1
        output = io.StringIO()
        with redirect_stdout(output), patch.object(terrain, "MODEL") as model, \
                patch.object(terrain, "segment", return_value=votes):
            model.is_file.return_value = True
            vision.report(np.empty(1), "Following edge", 5, -2, lane=[-60, -150])
            vision._view.pending.result(timeout=3)
        packet = json.loads(output.getvalue()[len(vision.PREFIX):])
        self.assertTrue(packet["route"])
        self.assertLess(packet["route"][-1][2], 1720)

    def test_open_road_is_shared_by_overlay_and_steering(self):
        from src.navigation import passage, terrain
        from src.navigation.walkable import walkable, bearing, polygons
        from src.navigation.ground import Scene
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:150, 25:405, terrain.STREET] = 1
        votes[70:150, 28:60] = [0, 0, 1, 0]
        surface = walkable(votes, {})
        self.assertTrue(surface[111, 45])
        self.assertTrue(surface[111, 319])
        self.assertEqual(bearing(surface, 0), 0)
        self.assertIsNotNone(bearing(surface, 18))
        frame = np.empty(1)
        with patch.object(passage.combat, "patrol_labels", return_value=()):
            self.assertEqual(passage._open_steer(frame, votes, 0, None, lambda _: Scene(clearance=True)), 0)
            self.assertIsNone(passage._open_steer(frame, votes, 0, None, lambda _: Scene()))
            grass = votes.copy()
            grass[:, :, terrain.GRASS] = grass[:, :, terrain.STREET]
            grass[:, :, terrain.STREET] = 0
            self.assertEqual(passage._open_steer(frame, grass, 0, None, lambda _: Scene(clearance=True)), 0)
        # A nearer patrol's feet can be much lower than its name suggests.
        approaching = walkable(votes, {1107: (201, 188, 32, False)})
        self.assertFalse(approaching[105, 138])
        self.assertTrue(approaching[105, 319])
        occupied = walkable(votes, {1720: (375, 150, 29, False)})
        self.assertFalse(occupied[112, 215])
        self.assertIsNone(bearing(occupied, 0))
        # The enlarged buffer now reaches the wizard. Don't display a
        # disconnected strip as reachable until the rank moves farther away.
        self.assertFalse(occupied.any())
        occupied = walkable(votes, {1720: (375, 150, 26, False)})
        self.assertFalse(occupied[112, 215])
        self.assertTrue(occupied[112, 61])
        self.assertTrue(polygons(occupied))

    def test_shortened_route_and_veto_take_effect_during_turn(self):
        _, sample = self.packet()
        line = display._line(sample)
        self.assertTrue(line)
        sample["route"] = sample["route"][:10]
        self.assertGreater(display._line(sample)[-1][1], line[-1][1])
        for action in ("Finding landing", "Checking gap", "Avoiding patrol", "Patrol in crossing"):
            self.assertFalse(display._line(dict(sample, action=action)))
        self.assertFalse(display._line(dict(sample, boxes=[[1400, 220, 120, 30, True]])))
        self.assertFalse(display._line(dict(sample, action="Crossing", route=[])))
        self.assertGreater(display._opacity(.95), display._opacity(1.1))
        self.assertEqual(display._opacity(display.LIFETIME), 0)

    def test_short_route_cannot_reverse_a_turn_behind_the_avatar(self):
        # On an obscured left turn the last detectable slice was to the
        # right. A previous right turn must not pull it across center.
        for sign in (-1, 1):
            x = 1720-sign*50
            sample = dict(action="Following path", steer=12*sign,
                          route=[[1128, 1675, 1804], [1040, x-6, x+6]])
            points = display._line(sample)
            self.assertGreater(sign*(points[-1][0]-1720), 0)
            previous = display._line(dict(sample, steer=-12*sign))
            path = display._curve(points, previous, .1)
            self.assertGreater(sign*(path.pointAtPercent(.5).x()-1720), 0)
            self.assertEqual(path.currentPosition().y(), 1040)

    def test_curve_tracks_both_halves_of_a_bend(self):
        from math import sin, pi
        # A straight chord to the endpoint would cut out of the middle.
        for sign in (-1, 1):
            rows = []
            for y in range(1128, 519, -8):
                center = 1720 + sign*125*sin((1128-y)*pi/600)
                rows.append([y, center-35, center+35])
            points = display._line(dict(action="Following edge", steer=sign*14, route=rows))
            self.assertEqual(points[-1][1], rows[-1][0])
            path = display._curve(points)
            for fraction in np.linspace(.01, 1., 100):
                pt = path.pointAtPercent(fraction)
                if pt.y() <= 920:
                    center = 1720 + sign*125*sin((1128-pt.y())*pi/600)
                    self.assertLess(abs(pt.x()-center), 35)

    def test_detached_floor_shortens_guidance_before_the_gap(self):
        rows = [[y, 1680, 1800] for y in range(1128, 800, -8)]
        rows.extend([[y, 2150, 2300] for y in range(800, 600, -8)])
        sample = dict(action="Following path", steer=4, route=rows)
        points = display._line(sample)
        self.assertEqual(points[-1][1], 808)
        earlier = display._line(dict(sample, route=rows[:41]+[[736, 1690, 1780]]))
        self.assertEqual(display._curve(points, earlier, 0).currentPosition().y(), 808)

    def test_straight_maneuvers_stop_at_the_bend(self):
        rows = [[1128, 1640, 1780], [928, 1660, 1860], [920, 1760, 1960]]
        for action in ("Following verge", "Passing obstacle", "Passing speaker", "Crossing"):
            points = display._line(dict(action=action, steer=0, route=rows))
            self.assertEqual(points, [(1720, 1128), (1720, 928)])
            path = display._curve(points, [(1720, 1128), (1732, 928)], .2)
            self.assertEqual(path.currentPosition().x(), 1720)

    def test_ground_refresh_between_decisions(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        with patch("src.utils.quest_reader.heading", return_value=5), patch.object(vision, "report") as report:
            vision._view.last = "Turning", time.monotonic()
            vision.refresh_ground(frame)
            report.assert_not_called()
            vision._view.last = "Turning", time.monotonic()-.45
            vision.refresh_ground(frame)
            report.assert_called_once_with(frame, "Observing ground", 5)

    def test_weak_tile_holes_close_before_clearance_but_walls_and_patrols_remain(self):
        from src.navigation import terrain
        from src.navigation.walkable import walkable
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:150, 20:410, terrain.STREET] = 1
        votes[110:115, 246:253] = [.71, .29, 0, 0]
        votes[110:115, 156:163] = [1, 0, 0, 0]
        votes[100:103, 280:284] = 0
        for preview in (False, True):
            surface = walkable(votes, {}, preview=preview)
            self.assertTrue(surface[112, 249])
            self.assertFalse(surface[112, 160])
            self.assertFalse(surface[101, 282])
            obstacle = walkable(votes, {}, obstacles=[(1968, 880, 56, 40)], preview=preview)
            self.assertFalse(obstacle[112, 249])
            patrol = walkable(votes, {1992: (360, 155, 31, False)}, preview=preview)
            self.assertFalse(patrol[112, 249])

    def test_clipped_robe_can_show_one_shoulder_without_authorizing_forward(self):
        from src.navigation import terrain
        from src.navigation.walkable import bearing, walkable
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:150, :199, terrain.BLOCKED] = 1
        votes[70:150, 231:350, terrain.PATH] = 1
        self.assertTrue(walkable(votes, {}, preview=True)[117, 221])
        control = walkable(votes, {})
        self.assertFalse(control[117, 221])
        self.assertIsNone(bearing(control, 0))

    def test_overlapping_names_use_one_line_for_display_only(self):
        from src.utils import combat_reader as combat
        label = np.zeros((49, 352), np.uint8)
        for x in range(0, 144, 18):
            label[2:24, x:x+10] = 255
            label[23:44, x+150:x+160] = 255
        self.assertEqual(combat._label_height(label), 25)
        with patch.object(combat, "_ranked", return_value=[(1205, 266, label)]):
            frame = np.zeros((1440, 3440, 3), np.uint8)
            [(x, y, original)] = combat.patrol_labels(frame, wide=True)
            self.assertIs(original, label)
            self.assertEqual(vision._view.boxes[x][2], 25)
        label[2:47, :] = 255
        self.assertEqual(combat._label_height(label), 49)

    def test_patrol_ground_paint_remains_visible_with_forward_released(self):
        from src.navigation.arrow import patrol_zone
        from src.navigation.camera import FloorCamera
        from src.navigation.local_map import Patrols
        from src.navigation.terrain import STREET
        frame = np.empty(1)
        output = io.StringIO()
        votes = np.zeros((180, 430, 4), np.float32)
        votes[50:150, 220:, STREET] = 1
        zone = patrol_zone(2229, 524, 28, 259)
        with redirect_stdout(output):
            vision.report(frame, "Checking route", 20, None, patrols=Patrols(), zones=[zone],
                          camera=FloorCamera(), ground=votes)
        sample = json.loads(output.getvalue()[len(vision.PREFIX):])
        self.assertEqual(sample["zones"], [list(zone)])
        self.assertFalse(display._line(sample))
        display._current = sample
        pixels = np.zeros((360, 860, 3), np.uint8)
        display.decorate_preview(pixels, self.game)
        self.assertTrue(pixels[190:201].any())
        self.assertFalse(pixels[:, :438].any())
        self.assertFalse(pixels[:100].any())

    def test_running_line_starts_forward_and_follows_the_steering_arc(self):
        sample = dict(camera=[210, 1020], action="Following quest", running=True, steer=-60)
        points = display._line(sample)
        self.assertEqual(points[0], (1720, 1020))
        self.assertEqual(points[3][0], 1720)
        self.assertLess(points[-1][0], 1550)
        self.assertLess(points[-1][1], points[3][1])

    def test_duplicate_ground_zones_do_not_stack_opacity(self):
        zone = [2229, 724, 724, 1.03]
        samples = []
        for count in (1, 2):
            pixels = np.zeros((360, 860, 3), np.uint8)
            image = display.QImage(pixels.data, 860, 360, pixels.strides[0], display.QImage.Format_BGR888)
            with display.QPainter(image) as painter:
                display._draw(painter, dict(zones=[zone]*count))
            samples.append(pixels)
        self.assertTrue(samples[0].any())
        np.testing.assert_array_equal(*samples)

    def test_shadow_centers_the_ring_below_the_visible_body(self):
        from src.navigation.patrol_projection import figure
        frame = np.full((1440, 3440, 3), 165, np.uint8)
        frame[470:553, 1180:1220] = (35, 15, 55)
        frame[580:594, 1170:1230] = 18
        x, y, body = figure(frame, 1200, 365, 27, 680)
        self.assertAlmostEqual(x, 1200, delta=4)
        self.assertAlmostEqual(y, 587, delta=4)
        self.assertTrue(body)
        self.assertLess(max(p[1] for p in body), y)
        frame[470:553] = 165
        self.assertEqual(figure(frame, 1200, 365, 27, 680), (1200, 680, []))

    def test_paint_excludes_patrol_body_and_sweeps_toward_wizard(self):
        pixels = np.zeros((360, 860, 3), np.uint8)
        image = display.QImage(pixels.data, 860, 360, pixels.strides[0], display.QImage.Format_BGR888)
        body = [[1660, 540], [1780, 540], [1780, 685], [1660, 685]]
        sample = dict(zones=[[1720, 700, 700, 1.03]], figures=[body, body])
        with display.QPainter(image) as painter:
            display._draw(painter, sample)
        self.assertFalse(pixels[140:170, 420:440].any())
        self.assertTrue(pixels[165, 450].any())
        from src.navigation.camera import FloorCamera
        camera = FloorCamera()
        base = display._footprint(camera, 1720, 600, 1.43).boundingRect()
        swept = display._footprint(camera, 1720, 600, 1.43, (0., -.4)).boundingRect()
        self.assertAlmostEqual(base.top(), swept.top())
        self.assertGreater(swept.bottom(), base.bottom())

    def test_floor_projection_foreshortens_and_matches_avoidance_radius(self):
        from src.navigation.camera import FloorCamera
        from src.navigation.local_map import PATROL_RADIUS
        for camera in (FloorCamera(), FloorCamera(210, 1020)):
            for x in (380, 1720, 2380):
                ring = display._footprint(camera, x, 600, PATROL_RADIUS)
                center = camera.ground(x, 600)
                for point in ring:
                    xy = camera.ground(point.x(), point.y())
                    self.assertAlmostEqual(np.linalg.norm(np.subtract(xy, center)), PATROL_RADIUS)
                self.assertLess(ring[16].y(), 600)
                self.assertGreater(ring[48].y(), 600)
            near = display._footprint(camera, 100, camera.feet, PATROL_RADIUS)
            self.assertGreater(near[48].y(), 1440)

    def test_patrol_paint_does_not_reappear_across_a_low_wall(self):
        from src.navigation.camera import FloorCamera
        from src.navigation.terrain import BLOCKED, STREET
        ground = np.zeros((180, 430, 4), np.float32)
        ground[50:150, :, STREET] = 1
        ground[82:86, :, STREET] = 0
        ground[82:86, :, BLOCKED] = 1
        zone = (1240, 600, 650, 1.03)
        camera = FloorCamera()
        mask = np.zeros((1440, 3440), np.uint8)
        contours = vision._visible_ground(ground, camera, mask, [zone], [(0., -.2)])
        import cv2
        cv2.fillPoly(mask, [np.array(poly, np.int32) for poly in contours], 1)
        self.assertTrue(mask[600, 1240])
        self.assertFalse(mask[656:].any())
        self.assertTrue(ground[90, 155, STREET])

    def test_street_estimate_spares_path_but_incoming_patrol_still_warns(self):
        from src.navigation.camera import FloorCamera
        from src.navigation.terrain import STREET, PATH
        camera = FloorCamera()
        ground = np.zeros((180, 430, 4), np.float32)
        ground[:, :235, PATH] = 1
        ground[:, 235:, STREET] = 1
        mask = np.ones(ground.shape[:2], np.uint8)
        zone = (2100, 650, 685, 1.03)
        distant = vision._patrol_ground(mask, camera, [zone], [], ground)
        self.assertTrue(distant[81, 262])
        self.assertFalse(distant[:, :235].any())
        closing = vision._patrol_ground(mask, camera, [zone], [(-.6, -.6)], ground)
        self.assertTrue(closing[:, :235].any())
        self.assertLess(display._lifetime(dict(zones=[zone])), display.LIFETIME)

    def test_occluded_anchor_does_not_paint_an_unrelated_floor_patch(self):
        from src.navigation.camera import FloorCamera
        mask = np.zeros((180, 430), np.uint8)
        mask[86:, :] = 1
        self.assertFalse(vision._patrol_ground(mask, FloorCamera(), [(1240, 600, 700, 1.03)], ()).any())

    def test_preview_only_draws_steering_line_even_with_full_floor(self):
        _, sample = self.packet()
        sample["area"] = [[[100, 610], [3100, 610], [3100, 1190], [100, 1190]]]
        display._current = sample
        pixels = np.zeros((360, 860, 3), np.uint8)
        display.decorate_preview(pixels, self.game)
        self.assertTrue(pixels[210].any())
        self.assertLess(pixels[210].any(axis=1).sum(), 12)
        self.assertFalse(pixels[:, :300].any())
        self.assertFalse(pixels[:, 550:].any())
        for steer in (-15, 15):
            sample.update(route=[], steer=steer)
            self.assertGreater((display._line(sample)[-1][0]-1720)*steer, 0)

    def test_floor_bridges_wizard_but_not_a_wall(self):
        from src.navigation.floor_preview import side_floor
        from src.navigation.terrain import PATH, BLOCKED
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:145, 152:275, PATH] = .9
        votes[82:144, 199:231] = 0
        votes[84:90, :, :] = 0
        votes[84:90, :, BLOCKED] = 1
        floor = side_floor(votes, [])
        self.assertTrue(floor[113, 215])
        self.assertFalse(floor[:90].any())
        votes[:, 231:] = 0
        self.assertFalse(side_floor(votes, [])[113, 215])

    def test_steering_inset_and_hazards_reduce_room(self):
        from src.navigation.floor_preview import _room
        floor = np.zeros((180, 430), bool)
        floor[70:145, 150:280] = True
        free = _room(floor, None, None, {}, [])
        self.assertTrue(free[80, 158])
        self.assertFalse(free[137, 158])
        self.assertTrue(free[137, 215])
        clipped = _room(floor, None, None, {1720: (400, 200, 30, False)}, [(1856, 760, 112, 184)])
        self.assertFalse(clipped[100, 215])
        self.assertFalse(clipped[110, 235])
        self.assertTrue(clipped[137, 215])
        narrow = np.zeros_like(floor)
        narrow[120:140, 205:225] = True
        self.assertFalse(_room(narrow, None, None, {}, []).any())

    def test_distant_street_rank_does_not_truncate_bend(self):
        from src.navigation.floor_preview import preview
        from src.navigation.terrain import PATH, STREET
        votes = np.zeros((180, 430, 4), np.float32)
        for row in range(60, 145):
            bend = max(0, 95-row)*2
            votes[row, :170+bend, STREET] = 1
            votes[row, 170+bend:250+bend, PATH] = 1

        def route(labels):
            return preview(votes, [], None, 0, labels, [], lane=[0, 0])

        distant = route({1560: (380, 104, 26, False)})
        self.assertEqual(distant, route({}))
        self.assertLess(distant[-1][0], 550)
        self.assertGreater(distant[-1][1], 1850)
        # Put the same rank onto the lane, then bring it closer.
        for labels in ({1860: (380, 104, 26, False)}, {1720: (420, 104, 30, False)}):
            self.assertGreater(route(labels)[-1][0], 700)

    def test_observed_feet_refine_preview_only_and_expire(self):
        from src.navigation.local_map import Patrols, Track
        from src.navigation.walkable import walkable
        votes = np.zeros((180, 430, 4), np.float32)
        votes[70:150, 25:405, 1] = 1
        boxes = {1940: (390, 170, 34, False)}
        patrols = Patrols()
        patrols.last = 1.
        patrols.tracks = [Track(.55, 2., 1., count=4)]
        patrols.motion.heading = 0
        def shown(preview=True):
            return walkable(votes, boxes, patrols=patrols, heading=0, preview=preview)
        before = shown()
        patrols.motion.offsets = [(.6, 1940, 390, 34, 5.5)]
        np.testing.assert_array_equal(shown(), before)
        patrols.motion.offsets.append((.94, 1940, 390, 34, 5.6))
        self.assertGreater(shown().sum(), before.sum())
        np.testing.assert_array_equal(shown(False), before)
        patrols.last = 2.
        np.testing.assert_array_equal(shown(), before)

    def test_moving_patrol_trims_steering_room(self):
        from src.navigation.floor_preview import _room
        from src.navigation.local_map import Track
        floor = np.ones((180, 430), bool)
        patrols = SimpleNamespace(last=12., tracks=[Track(-.85, 0., 12., vx=1., count=4)])
        self.assertFalse(_room(floor, patrols, 0, {}, [])[137, 215])

    def test_slow_display_pass_cannot_replace_a_newer_decision(self):
        first, second = self.packet()
        first["at"] = second["at"] - .1
        display._current = second
        widget = display.QuestVision()
        with patch.object(widget, "refresh") as refresh:
            widget.receive(json.dumps(first))
        refresh.assert_not_called()
        self.assertIs(display._current, second)

    def test_preview_requires_a_recent_matching_client(self):
        display._current = self.packet()[1]
        pixels = np.zeros((360, 860, 3), np.uint8)
        self.game.window += 1
        display.decorate_preview(pixels, self.game)
        self.assertFalse(pixels.any())
        self.game.window -= 1
        display.decorate_preview(pixels, self.game)
        self.assertTrue(pixels.any())
        pixels.fill(0)
        display._current["at"] = time.monotonic()-2
        display.decorate_preview(pixels, self.game)
        self.assertFalse(pixels.any())
