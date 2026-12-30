"""Display checks only. No client, movement or inference."""
import io
import json
import os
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
            vision.report(np.empty(1), "Following path", 5, -2)
        return [json.loads(line[len(vision.PREFIX):]) for line in output.getvalue().splitlines()]

    def test_boxes_and_veto_expire_with_the_frame(self):
        stopped, fresh = self.packet()
        self.assertEqual(stopped["action"], "Avoiding patrol")
        self.assertEqual(stopped["boxes"], [[1300, 320, 200, 30, True]])
        self.assertFalse(fresh["boxes"])
        self.assertEqual((fresh["goal"], fresh["steer"]), (5, -2))

    def test_only_nearby_connected_terrain_is_shaded(self):
        from src.navigation.terrain import PATH, GRASS
        votes = np.zeros((180, 430, 4), np.float32)
        votes[100:126, 174:195, PATH] = .8
        votes[90:144, 285:400, GRASS] = 1
        from src.navigation.floor_preview import preview
        outlines, _ = preview(votes, [], None, None, {}, [])
        self.assertEqual(len(outlines), 1)
        self.assertLess(max(x for x, _ in outlines[0]), 200*8)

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
        display._current = self.packet()[0]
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
