"""Offline fixtures and simulated wizard motion. No keyboard or game access."""
from contextlib import contextmanager
from dataclasses import replace
import math
import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from src.navigation import Destination, MapReference, NavigationGame, Pose, engine, navigate
from src.navigation.pavilion import DANCE, DANCE_GAME, GRUMPY_GOBBLERS, PAVILION, WEST, dance_prompt


def stamp(frame, name, x, y):
    ink = PAVILION.masks[name]
    h, w = ink.shape
    frame[y:y+h, x:x+w][ink > 0] = 0


class PavilionVisionTests(unittest.TestCase):
    def test_map_registration_and_arrow(self):
        frame = np.full((1200, 1650, 3), (134, 190, 221), np.uint8)
        for name, x, y in (("dance", 335, 612), ("cannon", 1000, 310), ("header", 595, 0)):
            stamp(frame, name, x+130, y+44)
        for scale in (.5, .75, 1, 1.25):
            with self.subTest(scale=scale):
                scene = frame.copy()
                # A green map icon next to, but separate from, the arrow.
                cv.circle(scene, (766, 547), 7, (0, 250, 77), -1)
                cv.fillConvexPoly(scene, np.int32([(812, 544), (786, 554), (786, 534)]), (0, 250, 77))
                cv.circle(scene, (785, 544), 7, (255, 255, 255), -1)
                scaled = cv.resize(scene, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
                box = PAVILION.locate(scaled)
                self.assertIsNotNone(box)
                pose = box.read(scaled)
                self.assertIsNotNone(pose)
                self.assertLess(math.dist(pose.point, (665, 500)), 5)
                self.assertLess(abs(engine.delta(pose.heading)), 8)
        box = PAVILION.locate(frame)
        self.assertIsNone(box.read(frame))
        frame[:110] = 0
        self.assertIsNone(PAVILION.locate(frame))
        self.assertIsNone(box.read(frame))

    def test_need_both_title_and_play_instruction(self):
        scene = np.full((950, 1440, 3), (134, 190, 221), np.uint8)
        stamp(scene, "title", 408, 639)
        self.assertFalse(dance_prompt(scene))
        stamp(scene, "play", 516, 703)
        self.assertTrue(dance_prompt(scene))
        scene[630:690] = 0
        self.assertFalse(dance_prompt(scene))


class SimulatedGame:
    def __init__(self, pose, speed=115, turn=150, opened=True):
        self.pose = self.visible = pose
        self.speed, self.turn = speed, turn
        self.opened = opened
        self.keys = []
        self.now = self.next_refresh = 0
        self.walking = None

    def clock(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds
        if self.walking:
            start, pose = self.walking
            angle = math.radians(pose.heading)
            distance = self.speed * (self.now - start)
            self.pose = Pose(round(pose.x + distance * math.cos(angle)),
                             round(pose.y + distance * math.sin(angle)), pose.heading)
        if self.now >= self.next_refresh:
            self.visible = self.pose
            self.next_refresh = self.now + .5

    @contextmanager
    def pressed(self, key):
        assert key == "w" and self.opened
        self.keys.append(key)
        self.walking = self.now, self.pose
        try:
            yield
        finally:
            self.walking = None

    def read(self, frame):
        return self.visible if self.opened else None

    def frame(self):
        return np.zeros((24, 32, 3), np.uint8)

    def hold(self, key, seconds):
        self.keys.append(key)
        if key == "m":
            self.opened = not self.opened
            return
        assert self.opened and key in ("a", "d") and 0 < seconds <= 1.05
        if self.walking:
            self.wait(seconds / 2)
        angle = self.pose.heading + self.turn * seconds * (1 if key == "d" else -1)
        self.pose = Pose(self.pose.x, self.pose.y, round(angle) % 360)
        if self.walking:
            self.walking = self.now, self.pose
            self.wait(seconds / 2)
        else:
            self.wait(seconds)


class ReusableNavigationTests(unittest.TestCase):
    def test_another_map_and_destination_without_pavilion_templates_or_trails(self):
        reference = np.full((420, 760, 3), 215, np.uint8)
        labels = {"west": (50, 70, 110, 50), "east": (550, 100, 120, 50)}
        for name, (x, y, _, _) in labels.items():
            cv.putText(reference, name, (x+8, y+35), cv.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 3)
        area = MapReference.from_image("Test map", reference, labels, (40, 160, 690, 380))
        goal = (470, 240)
        destination = Destination("Gate", area, goal, lambda frame: bool(frame[0, 0, 0] == 255))

        class GateGame(SimulatedGame):
            def frame(self):
                frame = reference.copy()
                if not self.opened:
                    frame[:] = 255 if math.dist(self.pose.point, goal) <= 9 else 0
                    return frame
                x, y = self.visible.point
                triangle = np.int32([(x+17, y), (x-9, y+10), (x-9, y-10)])
                cv.fillConvexPoly(frame, triangle, (0, 250, 77))
                cv.circle(frame, (x-10, y), 7, (255, 255, 255), -1)
                return frame

        game = GateGame(Pose(210, 240, 0), speed=54)
        legs = []
        navigate(game, destination, trace=lambda **step: legs.append(step))
        self.assertEqual(game.keys, ["w", "m"])
        self.assertEqual(legs[0]["area"], "Test map")
        self.assertEqual(legs[0]["destination"], "Gate")
        self.assertEqual(legs[0]["target"], goal)
        recovery = engine.ObstacleRecovery(destination)
        mode, path = recovery.plan(Pose(210, 240, 0), Pose(210, 240, 0), goal)
        self.assertEqual(mode, "bypass")
        self.assertTrue(all(area.contains(point) for point in path))
        self.assertEqual(path[-1], goal)

    def test_invalid_destination_or_trail_is_rejected_before_movement(self):
        with self.assertRaises(ValueError):
            replace(DANCE_GAME, point=(0, 0), trails={})
        with self.assertRaises(ValueError):
            replace(DANCE_GAME, trails={WEST: WEST})
        with self.assertRaises(ValueError):
            replace(DANCE_GAME, trails={WEST: (560, 455)})
        with self.assertRaises(ValueError):
            replace(DANCE_GAME, arrived=None)

    def test_train_worker_uses_the_shared_navigator(self):
        from tools import pet_collection
        with patch("sys.argv", ["pet_collection", "--live", "--dance"]), \
                patch("src.navigation.NavigationGame") as controls, \
                patch("src.navigation.navigate") as run, \
                patch("tools.pet_collection.emit") as emit, patch("cv2.setNumThreads"):
            self.assertEqual(pet_collection.main(), 0)
        self.assertEqual(run.call_args.args, (controls.return_value, DANCE_GAME))
        emit.assert_called_once_with(complete=True)


class NavigatorTests(unittest.TestCase):
    def run_route(self, game, prompt=True, report=None, trace=None, destination=DANCE_GAME):
        def arrived(frame):
            return prompt and not game.opened and math.dist(game.pose.point, destination.point) <= 9

        destination = replace(destination, arrived=arrived)
        with patch.object(MapReference, "locate", lambda area, frame: game if game.opened else None), \
             patch.object(engine, "spellbook_scale", return_value=1):
            navigate(game, destination, report or (lambda message: None), trace or Mock())

    def test_gobblers_crossing_after_stale_marker_is_not_a_second_stall(self):
        game = SimulatedGame(Pose(953, 525, 170), speed=54, turn=140)
        # Replay the last two holds from the failure, then simulate the correction.
        logged = iter([(.36, Pose(952, 524, 179)), (.329, Pose(915, 528, 178))])
        walk = engine._walk

        def replay(game, *args, **kwargs):
            step = next(logged, None)
            if step is None:
                return walk(game, *args, **kwargs)
            seconds, after = step
            with game.pressed("w"):
                game.wait(seconds)
            game.visible = game.pose = after
            return seconds, False

        legs = []
        with patch.object(engine, "_walk", replay):
            self.run_route(game, destination=GRUMPY_GOBBLERS, trace=lambda **step: legs.append(step))
        walks = [step for step in legs if step["key"] == "w"]
        self.assertTrue(walks[0]["blocked"])
        self.assertFalse(walks[1]["blocked"])
        self.assertEqual(walks[1]["adjustments"][0]["action"], "overshoot")
        self.assertLess(walks[2]["seconds"], .329)
        self.assertEqual(game.keys[-1], "m")

    def test_short_gobblers_approach_waits_for_delayed_map_arrow(self):
        class DelayedArrow(SimulatedGame):
            lag_until = 0

            def wait(self, seconds):
                if self.walking:
                    self.lag_until = self.now + seconds + .95
                    self.stale = self.walking[1]
                super().wait(seconds)

            def read(self, frame):
                return self.stale if self.now < self.lag_until else super().read(frame)

        for speed in (54, 115, 215):
            with self.subTest(speed=speed):
                game = DelayedArrow(Pose(915, 528, 180), speed=speed, turn=140)
                legs = []
                self.run_route(game, destination=GRUMPY_GOBBLERS, trace=lambda **step: legs.append(step))
                self.assertFalse(any(step["blocked"] for step in legs))
                self.assertEqual(game.keys[-1], "m")

    def test_stuck_next_to_gobblers_still_stops(self):
        game = SimulatedGame(Pose(952, 524, 179), speed=0)
        with self.assertRaisesRegex(RuntimeError, "No progress"):
            self.run_route(game, destination=GRUMPY_GOBBLERS)
        self.assertEqual(game.keys, ["w", "w"])

    def test_logged_bend_continues_to_next_waypoint(self):
        path = [(564, 534), WEST, DANCE]
        engine._advance(path, Pose(580, 521, 120), shortcut=True, walking=True)
        self.assertEqual(path, [WEST, DANCE])
        # A sharp change still needs a stop before turning.
        engine._advance(path, Pose(553, 585, 85), shortcut=True, walking=True)
        self.assertEqual(path[0], WEST)

    def test_long_direct_approach_steers_without_stopping(self):
        class WithCaptureDelay(SimulatedGame):
            def frame(self):
                self.wait(.12)
                return super().frame()

        game = WithCaptureDelay(Pose(758, 457, 162), speed=54)
        legs = []
        self.run_route(game, trace=lambda **step: legs.append(step))
        walks = [s for s in legs if s["key"] == "w"]
        self.assertLessEqual(len(walks), 3)
        self.assertLess(len(legs), 9)
        self.assertTrue(any(any(a["action"] == "steer" for a in w["adjustments"]) for w in walks))
        self.assertTrue(any(w["seconds"] > 3 for w in walks))
        self.assertEqual(game.keys[-1], "m")

    def test_gobblers_leaves_stairs_before_turning_and_recovers_from_east_rail(self):
        for start in (Pose(855, 588, 237), Pose(885, 570, 316), Pose(809, 570, 195)):
            for speed in (54, 115, 160):
                with self.subTest(start=start, speed=speed):
                    game = SimulatedGame(start, speed=speed)
                    legs = []
                    self.run_route(game, destination=GRUMPY_GOBBLERS, trace=lambda **s: legs.append(s))
                    if start.x == 855:
                        self.assertEqual(game.keys[0], "w")
                    if start.x == 885:
                        self.assertLess(next(s["after"]["x"] for s in legs if s["key"] == "w"), start.x)
                    direct = next(s for s in legs if s["target"] == GRUMPY_GOBBLERS.point)
                    self.assertLess(direct["before"]["y"], 540)
                    self.assertFalse(any(s["blocked"] for s in legs))
                    self.assertEqual(game.keys[-1], "m")

    def test_hatchery_start_aims_straight_at_tent(self):
        game = SimulatedGame(Pose(784, 525, 295), speed=54)
        legs = []
        self.run_route(game, trace=lambda **step: legs.append(step))
        self.assertEqual({s["target"] for s in legs}, {DANCE})
        self.assertEqual({s["route"] for s in legs}, {"direct"})
        self.assertGreater(next(s["seconds"] for s in legs if s["key"] == "w"), 5)
        self.assertEqual(game.keys[-1], "m")

    def test_blocked_partway_through_direct_walk_uses_trail(self):
        class Wall(SimulatedGame):
            def wait(self, seconds):
                if self.walking and self.keys.count("w") == 1 and self.pose.x <= 730:
                    self.walking = self.now + seconds, self.pose
                super().wait(seconds)

        game = Wall(Pose(784, 525, 295), speed=54)
        legs = []
        self.run_route(game, trace=lambda **step: legs.append(step))
        walks = [s for s in legs if s["key"] == "w"]
        self.assertTrue(walks[0]["blocked"])
        self.assertLessEqual(walks[0]["after"]["x"], 730)
        self.assertNotEqual(walks[1]["target"], DANCE)
        self.assertTrue(all(w["route"] == "trail" for w in walks[1:]))
        self.assertEqual(game.keys[-1], "m")

    def test_small_heading_error_does_not_force_a_standing_turn(self):
        game = SimulatedGame(Pose(649, 440, 142), speed=54)
        self.run_route(game)
        self.assertEqual(game.keys[0], "w")

    def test_building_corner_replays_slide_and_routes_around_it(self):
        class Corner(SimulatedGame):
            # Approximate the logged contact at (835, 328). The wizard
            # can slide along either wall, but must clear the corner.
            def solid(self, x, y):
                return (736 < x < 835 and 250 < y < 374 or
                        810 < x < self.edge and 328 < y < 372)

            def wait(self, seconds):
                if self.walking:
                    _, pose = self.walking
                    theta = math.radians(pose.heading)
                    x, y = pose.point
                    steps = max(1, math.ceil(self.speed * seconds))
                    d = self.speed * seconds / steps
                    for _ in range(steps):
                        u, v = x + d*math.cos(theta), y + d*math.sin(theta)
                        if not self.solid(u, y):
                            x = u
                        if not self.solid(x, v):
                            y = v
                    self.walking = self.now + seconds, Pose(round(x), round(y), pose.heading)
                super().wait(seconds)

            def frame(self):
                self.wait(.12)
                return super().frame()

        for edge in (846, 890):
            with self.subTest(edge=edge):
                game = Corner(Pose(836, 286, 146), speed=54)
                game.edge = edge
                legs = []
                self.run_route(game, trace=lambda **step: legs.append(step))
                walks = [leg for leg in legs if leg["key"] == "w"]
                self.assertTrue(walks[0]["blocked"])
                self.assertEqual((walks[0]["after"]["x"], walks[0]["after"]["y"]), (835, 328))
                self.assertEqual(walks[1]["route"], "bypass")
                self.assertGreater(walks[1]["target"][0], 835)
                self.assertEqual(walks[-1]["route"], "direct")
                self.assertEqual(game.keys[-1], "m")

    def test_obstruction_on_mapped_path_can_also_be_bypassed(self):
        recovery = engine.ObstacleRecovery(DANCE_GAME)
        start = Pose(643, 521, 148)
        mode, trail = recovery.plan(start, start, DANCE)
        self.assertEqual(mode, "trail")
        facing = Pose(*start.point, engine._bearing(start, trail[0]))
        mode, path = recovery.plan(facing, facing, trail[0])
        self.assertEqual(mode, "bypass")
        self.assertEqual(path[-1], DANCE)
        self.assertGreater(abs(engine.delta(engine._bearing(facing, path[0])-facing.heading)), 45)

    def test_approach_both_sides_and_different_rates(self):
        for pose in (Pose(677, 485, 158), Pose(565, 536, 63), Pose(1040, 500, 355)):
            for speed, turn in ((65, 80), (125, 155), (215, 240)):
                with self.subTest(pose=pose, speed=speed, turn=turn):
                    game = SimulatedGame(pose, speed, turn, False)
                    self.run_route(game)
                    self.assertEqual(game.keys.count("m"), 2)
                    self.assertEqual(game.keys[-1], "m")

    def test_derby_start_skips_the_plaza_and_holds_forward(self):
        start = Pose(643, 521, 125)
        game = SimulatedGame(start, speed=54)
        with patch.object(game, "read", wraps=game.read) as read:
            self.run_route(game)
        self.assertEqual(game.keys, ["d", "w", "m"])
        self.assertGreater(read.call_count, 8)
        self.assertLess(game.now, 9)

    def test_blocked_shortcut_rejoins_path(self):
        class Blocked(SimulatedGame):
            def wait(self, seconds):
                self.speed = 0 if self.keys.count("w") == 1 else 54
                super().wait(seconds)

        game = Blocked(Pose(643, 521, 125))
        messages = []
        self.run_route(game, report=messages.append)
        self.assertEqual(messages.count("Trying the mapped path…"), 1)
        self.assertEqual(game.keys[-1], "m")

    def test_lost_map_releases_forward_early(self):
        game = SimulatedGame(Pose(643, 521, 148), speed=54)
        with patch.object(game, "read", side_effect=[game.pose, game.pose] + [None]*7), \
                self.assertRaisesRegex(RuntimeError, "arrow"):
            self.run_route(game)
        self.assertIsNone(game.walking)
        self.assertEqual(game.keys, ["w"])
        self.assertLess(math.dist(game.pose.point, (643, 521)), 15)

    def test_nearby_requires_real_prompt(self):
        game = SimulatedGame(Pose(*DANCE, 0))
        with self.assertRaisesRegex(RuntimeError, "prompt"):
            self.run_route(game, False)
        self.assertEqual(game.keys, ["m"])
        self.run_route(game)
        self.assertEqual(game.keys, ["m"])

    def test_stuck_and_lost_marker_stop(self):
        game = SimulatedGame(Pose(544, 595, 156), speed=0)
        legs = []
        with self.assertRaisesRegex(RuntimeError, "No progress"):
            self.run_route(game, trace=lambda **step: legs.append(step))
        walks = [leg for leg in legs if leg["key"] == "w"]
        self.assertTrue(2 <= len(walks) <= 4)
        self.assertTrue(all(leg["blocked"] for leg in walks))
        self.assertEqual(len({leg["target"] for leg in walks}), len(walks))
        self.assertIsNone(game.walking)
        game.keys.clear()
        game.visible = game.pose = None
        with self.assertRaisesRegex(RuntimeError, "arrow"):
            self.run_route(game)
        self.assertFalse(game.keys)

    def test_no_input_without_map_or_hud(self):
        game = SimulatedGame(Pose(680, 490, 0))
        with patch.object(engine, "spellbook_scale", return_value=None), self.assertRaises(RuntimeError):
            navigate(game, DANCE_GAME, Mock())
        self.assertFalse(game.keys)

    def test_interruption_releases_key(self):
        game = object.__new__(NavigationGame)
        game.wait = Mock(side_effect=[None, RuntimeError("Lost focus")])
        api = Mock()
        api.GetAsyncKeyState.return_value = 0
        with patch.dict("sys.modules", win32api=api, win32con=Mock(KEYEVENTF_KEYUP=2)):
            with self.assertRaisesRegex(RuntimeError, "Lost focus"):
                game.hold("w", .1)
            self.assertEqual([c.args[2] for c in api.keybd_event.call_args_list], [0, 2])

    def test_interruption_during_steering_releases_both_keys(self):
        game = object.__new__(NavigationGame)
        game.wait = Mock(side_effect=[None, None, RuntimeError("Lost focus")])
        api = Mock()
        held = set()
        api.GetAsyncKeyState.side_effect = lambda k: 0x8000 if k in held else 0
        api.keybd_event.side_effect = lambda k, scan, up, extra: held.remove(k) if up else held.add(k)
        with patch.dict("sys.modules", win32api=api, win32con=Mock(KEYEVENTF_KEYUP=2)):
            with self.assertRaisesRegex(RuntimeError, "Lost focus"):
                with game.pressed("w"):
                    game.hold("a", .1)
            self.assertFalse(held)
            self.assertFalse(game._forward)
            held.add(ord("W"))
            with self.assertRaisesRegex(RuntimeError, "Release the keyboard"):
                game.hold("a", .1)
            self.assertEqual(held, {ord("W")})
