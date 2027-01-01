"""Offline harvest checks. No keyboard, game client or live capture."""
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
import yaml

from src.automation import garden_elder as elder, garden_mature as mature
from src.utils.garden_harvest import draw_preview, elder_prompt, inspect_plot, mature_prompt
from src.utils.garden_reader import TEMPLATES
from src.garden_status import PlantReading
from src.launcher_activity import parse_event


class RegularHarvestTests(unittest.TestCase):
    @patch.object(mature, "local_folder")
    @patch.object(mature, "time")
    def test_pending_scan_requires_recent_completed_sweep_for_this_wizard(self, clock, folder):
        import json
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory

        config = {"plot_plant_type": "couch_potatoes",
                  "garden_actions": {"enabled": True, "mature_harvest": True}}
        now = datetime(2027, 1, 1, 0, 5).timestamp()
        clock.time.return_value = now
        with TemporaryDirectory() as tmp:
            folder.return_value = Path(tmp)

            def record(code, run="failed", ago=0, **fields):
                stamp = datetime.fromtimestamp(now - ago)
                with (Path(tmp) / f"{stamp.date()}.jsonl").open("a") as stream:
                    stream.write(json.dumps(dict(code=code, run=run, time=stamp.isoformat(), **fields)) + "\n")

            record("garden.collect", ago=380)
            record("garden.mature_attempts", run="different", ago=360)
            record("run.end", ago=345, fresh_scan=False)
            self.assertFalse(mature.pending_final_scan(config))
            record("garden.collect", ago=330)
            record("garden.mature_attempts", ago=310)
            record("screen.timeout")
            record("run.end", fresh_scan=False)
            record("run.start", "retry")
            self.assertTrue(mature.pending_final_scan(config))
            with patch.object(mature, "local_folder", return_value=Path(tmp) / "another"):
                self.assertFalse(mature.pending_final_scan(config))
            clock.time.return_value = now + 3600
            self.assertFalse(mature.pending_final_scan(config))
            clock.time.return_value = now
            record("garden.scan.saved", "retry")
            self.assertFalse(mature.pending_final_scan(config))
            record("garden.collect", "next")
            record("garden.mature_attempts", "next")
            record("run.end", "next", fresh_scan=True)
            self.assertFalse(mature.pending_final_scan(config))
            record("garden.collect", "partial")
            record("run.end", "partial", fresh_scan=False)
            self.assertFalse(mature.pending_final_scan(config))

    @patch("win32gui.GetForegroundWindow")
    @patch.object(mature, "GameFrame")
    @patch.object(mature, "travel_state")
    def test_briefly_hidden_hud_requires_fresh_matches_and_persistent_loss_stops(self, travel, frame, window):
        view, wait, reader = Mock(), Mock(), Mock(return_value="elder")
        image = np.zeros((480, 3440, 3), np.uint8)
        frame.return_value.capture.return_value = image
        travel.side_effect = ["loading", "house", "house", "house"]
        reader.side_effect = ["absent", "elder", "elder"]
        self.assertEqual(mature._observe(view, wait, reader), "elder")
        self.assertEqual(frame.call_count, 4)
        reader.reset_mock()
        frame.return_value.capture.return_value = None
        with self.assertRaisesRegex(RuntimeError, "Lost the farm"):
            mature._observe(view, wait, reader)
        reader.assert_not_called()
        view.check.side_effect = [None, RuntimeError("focus lost")]
        with self.assertRaisesRegex(RuntimeError, "focus lost"):
            mature._observe(view, wait, reader)
        self.assertEqual(parse_event("Error in gardening automation: Lost the farm view during the harvest route.").code,
                         "garden.harvest_view")

    def test_requires_title_harvest_action_and_brown_portrait(self):
        hud = np.zeros((480, 3440, 3), np.uint8)

        def insert(name, x, y):
            sample = cv2.imread(str(TEMPLATES / (name + ".png")))
            h, w = sample.shape[:2]
            hud[y:y+h, x:x+w] = sample

        self.assertEqual(mature_prompt(hud), "absent")
        insert("couch_potatoes_title", 1411, 181)
        insert("mature_couch_potatoes", 1331, 239)
        self.assertEqual(mature_prompt(hud), "other")
        insert("harvest_prompt", 1481, 245)
        self.assertEqual(mature_prompt(np.roll(hud, 25, axis=1)), "mature")
        self.assertEqual(elder_prompt(hud), "other")
        insert("elder_couch_potatoes_ready", 1331, 239)
        self.assertEqual(mature_prompt(hud), "other")
        self.assertEqual(elder_prompt(hud), "elder")
        hud[245:311, 1481:2017] = 0
        self.assertEqual(elder_prompt(hud), "other")

    @patch.object(mature, "_key")
    def test_collect_front_then_next_spot_after_gap(self, key):
        wait = Mock()
        route = mature._route([dict(turn=0, forward=.23)])
        frames = ["mature"]*2 + ["absent"]*2 + ["mature"]*2 + ["absent"]*5
        frames += ["mature"]*2 + ["absent"]*4
        self.assertEqual(mature._sweep(route, Mock(side_effect=frames), wait), (3, True))
        self.assertEqual([c.args[1] for c in key.call_args_list], ["x", "x", "w", "x"])
        self.assertIn("3 X presses", parse_event("Regular harvest attempts: 3").title)

    @patch.object(mature, "_key")
    def test_no_movement_for_missing_or_transient_prompt(self, key):
        observe = Mock(side_effect=["mature"] + ["absent"]*4)
        self.assertEqual(mature._sweep([("w", .2, .5, True)], observe, Mock()), (0, False))
        key.assert_not_called()

    @patch.object(mature, "_key")
    def test_ready_tooltip_only_allows_approach(self, key):
        wait = Mock()
        result = mature._sweep([("w", .2, .5, True)], lambda: "absent", wait, inspect_perimeter=True)
        self.assertEqual(result, (0, True))
        key.assert_called_once_with(wait, "w", .2)

    def test_perimeter_reaches_back_with_empty_front(self):
        config = yaml.safe_load((TEMPLATES.parents[2] / "config/garden_config.yaml").read_text(encoding="utf8"))
        route = mature._route(config["garden_actions"]["mature_perimeter"])
        remaining = [0, 2, 7, 5, 7, 2, 0, 0, 0]
        position = 0
        moves = []

        def press(wait, key, duration):
            nonlocal position
            if key == "x":
                self.assertGreater(remaining[position], 0)
                remaining[position] -= 1
            else:
                moves.append(key)
                if key == "w":
                    position += 1

        def side():
            return np.full((10, 10, 3), position * 30, np.uint8)

        def observe():
            return "mature" if remaining[position] else "absent"

        with patch.object(mature, "_key", press):
            result = mature._sweep(route, observe, Mock(), inspect_perimeter=True, side_view=side)
        self.assertEqual(result, (23, True))
        self.assertEqual("".join(moves), "aw dww dw dw dww dw".replace(" ", ""))
        self.assertFalse(any(remaining))

    @patch.object(mature, "_key")
    def test_stalled_walk_stops_before_more_movement(self, key):
        route = mature._route([dict(turn=0, forward=.32), dict(turn=.4, forward=.34)])
        stationary = np.zeros((10, 10, 3), np.uint8)
        with self.assertRaisesRegex(RuntimeError, "movement blocked"):
            mature._sweep(route, lambda: "absent", Mock(), inspect_perimeter=True, side_view=lambda: stationary)
        self.assertEqual(key.call_count, 1)

    def test_invalid_perimeter_rejected(self):
        for legs in ([], [dict(turn=-1, forward=.34)], [dict(turn=0, forward=2)],
                     [dict(turn=.4, forward=.4)] * 9):
            with self.assertRaises(ValueError):
                mature._route(legs)

    @patch.object(mature, "_key")
    def test_changed_prompt_or_missing_focus_stops_immediately(self, key):
        for end in ("other", RuntimeError("focus")):
            with self.assertRaises(RuntimeError):
                mature._sweep([], Mock(side_effect=["mature", end]), Mock())
        key.assert_not_called()

    @patch.object(mature, "_key")
    def test_stuck_banner_is_bounded(self, key):
        with self.assertRaisesRegex(RuntimeError, "did not clear"):
            mature._sweep([], lambda: "mature", Mock())
        self.assertEqual(key.call_count, 80)

    @patch.object(mature, "harvest_space", return_value=True)
    @patch.object(mature, "set_gardening")
    @patch.object(mature, "hovered_plant")
    @patch.object(mature, "guarded_cursor")
    @patch.object(mature, "View")
    @patch.object(mature, "_sweep")
    def test_skip_elder_and_needy_plants_then_close_gardening_for_mature(self, sweep, view, cursor, read, menu, space):
        view.return_value.area = (0, 0, 3440, 1440)
        cursor.return_value = (None, Mock(), Mock())
        config = dict(plot_plant_type="couch_potatoes", garden_actions=dict(
            enabled=True, mature_harvest=True, mature_perimeter=[dict(turn=0, forward=.2)]))
        for reading in (PlantReading(1, "Elder"), PlantReading(1, "Mature", needs=("Water",)),
                        PlantReading(1, "Young"), PlantReading(1, "Mature", pests="Present")):
            read.return_value = reading
            self.assertEqual(mature.harvest_mature(Mock(), config), (0, False))
        menu.assert_not_called()
        space.assert_not_called()
        sweep.assert_not_called()
        read.return_value = PlantReading(1, "Mature", condition="Ready to harvest")
        sweep.return_value = (6, True)
        self.assertEqual(mature.harvest_mature(Mock(), config), (6, True))
        menu.assert_called_once_with(view.return_value, False)
        self.assertTrue(sweep.call_args.kwargs["inspect_perimeter"])
        read.return_value = PlantReading(1, "Mature", needs=("None currently",),
                                         pests="None currently", progress=3)
        mature.harvest_mature(Mock(), config)
        self.assertTrue(sweep.call_args.kwargs["inspect_perimeter"])
        space.return_value = False
        sweep.reset_mock()
        self.assertEqual(mature.harvest_mature(Mock(), config), (0, False))
        sweep.assert_not_called()


class ElderWalkTests(unittest.TestCase):
    @patch.object(elder, "local_folder")
    def test_interrupted_visit_across_midnight_clears_after_replant(self, folder):
        import json
        from datetime import date, timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            folder.return_value = Path(tmp)
            today = date.today()
            def record(code, run="failed", day=today, **fields):
                with (Path(tmp) / f"{day}.jsonl").open("a") as stream:
                    stream.write(json.dumps(dict(code=code, run=run, **fields)) + "\n")
            record("garden.elder_front", "diagnostic")
            self.assertFalse(elder.interrupted_harvest())
            record("garden.harvest", day=today-timedelta(days=1))
            record("garden.elder_front")
            record("garden.elder_stop")
            record("bot.error")
            record("run.end")
            record("run.start", "retry")
            self.assertEqual(elder.interrupted_harvest(), "harvest")
            record("garden.replant", "retry")
            record("garden.first_seed", "retry", level="warning")
            self.assertEqual(elder.interrupted_harvest(), "replant")
            record("garden.first_seed", "retry", level="success")
            record("garden.plant_all_ready", "retry")
            self.assertEqual(elder.interrupted_harvest(), "seeded")
            record("garden.plant_all_step", "retry")
            self.assertFalse(elder.interrupted_harvest())
            record("garden.harvest")
            record("garden.elder_front")
            record("garden.replanted", "retry")
            self.assertFalse(elder.interrupted_harvest())

    def setUp(self):
        path = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.steps = yaml.safe_load(path.read_text(encoding="utf8"))["garden_actions"]["mature_perimeter"]
        self.key = Mock()
        self.observe = Mock(return_value="elder")
        self.side = Mock(side_effect=[np.full((6, 6, 3), i % 2 * 100, np.uint8) for i in range(16)])
        guards = patch.multiple(elder, View=Mock(return_value=Mock(area=(0, 0, 3440, 1440))),
                                guarded_cursor=lambda _: (None, None, Mock()), _key=self.key,
                                _observe=self.observe, _side_view=self.side)
        guards.start()
        self.addCleanup(guards.stop)

    def test_preview_walks_exact_config_and_reports_missed_stop(self):
        # A transient prompt on the first forward leg doesn't count.
        self.observe.side_effect = ["elder"]*5 + ["absent"] + ["elder"]*30
        with self.assertLogs("w101_bot") as logs:
            self.assertEqual(elder.preview_route(None, self.steps), (7, 8))
        keys = [(c.args[1], c.args[2]) for c in self.key.call_args_list]
        self.assertEqual(keys, [step[:2] for step in mature._route(self.steps)])
        self.assertEqual("".join(key for key, _ in keys), "awdwwdwdwdwwdw")
        events = [parse_event(r.getMessage()) for r in logs.records if "walk stop=" in r.getMessage()]
        self.assertEqual([e.level for e in events], ["warning"] + ["info"]*7)
        self.assertIn("aiming for back", events[3].title)
        self.assertIn("aiming for front", events[-1].title)

    def test_invalid_key_rejected_before_first_move(self):
        self.steps[-1]["key"] = "x"
        with self.assertRaises(ValueError):
            elder.preview_route(None, self.steps)
        self.key.assert_not_called()

    def test_live_elder_front_and_perimeter_only_press_after_two_blue_prompts(self):
        self.check_route([16, 14, 0, 8, 13, 0, 8, 10, 0], resume=False)

    def test_retry_skips_cleared_front_and_first_stop(self):
        self.check_route([0, 0, 14, 8, 13, 0, 8, 10, 0], resume=True)

    def check_route(self, remaining, resume):
        expected = sum(remaining)
        position = fresh = 0
        moves = []

        def observe(view, wait, reader):
            nonlocal fresh
            self.assertIs(reader, elder_prompt)
            fresh = fresh + 1 if remaining[position] else 0
            return "elder" if remaining[position] else "absent"

        def press(wait, key, duration):
            nonlocal position, fresh
            if key == "x":
                self.assertGreaterEqual(fresh, 2)
                self.assertGreater(remaining[position], 0)
                remaining[position] -= 1
            else:
                moves.append((key, duration))
                if key == "w":
                    position += 1
            fresh = 0

        self.observe.side_effect = observe
        with patch.object(mature, "_key", press):
            self.assertEqual(elder.harvest_route(None, self.steps, resume=resume), expected)
        self.assertEqual(moves, [step[:2] for step in mature._route(self.steps)])
        self.assertFalse(any(remaining))

    @patch.object(mature, "_key")
    def test_live_elder_stops_on_wrong_prompt_or_lost_focus_before_x(self, key):
        for changed in ("other", "mature", RuntimeError("focus lost")):
            self.observe.side_effect = ["elder"]*3 + [changed]
            with self.assertRaisesRegex(RuntimeError, "prompt changed|focus lost"):
                elder.harvest_route(None, self.steps)
        key.assert_not_called()

    @patch.object(mature, "_key")
    def test_live_elder_blocked_after_front_stops_without_extra_x(self, key):
        self.observe.side_effect = ["elder"]*4 + ["absent"]*12
        self.side.side_effect = None
        self.side.return_value = np.zeros((6, 6, 3), np.uint8)
        with self.assertRaisesRegex(RuntimeError, "blocked at stop 1"):
            elder.harvest_route(None, self.steps)
        self.assertEqual([c.args[1] for c in key.call_args_list], ["x", "a", "w"])

    def test_unconfirmed_start_and_focus_loss_stop_movement(self):
        self.observe.return_value = "absent"
        with self.assertRaisesRegex(RuntimeError, "prompt missing"):
            elder.preview_route(None, self.steps)
        self.key.assert_not_called()
        self.observe.side_effect = ["elder"]*3 + [RuntimeError("focus lost")]
        with self.assertRaisesRegex(RuntimeError, "focus lost"):
            elder.preview_route(None, self.steps)
        self.assertEqual(self.key.call_count, 1)

    def test_camera_stalled_at_first_stop_aborts_route(self):
        self.side.side_effect = None
        self.side.return_value = np.zeros((6, 6, 3), np.uint8)
        with self.assertRaisesRegex(RuntimeError, "blocked at stop 1"):
            elder.preview_route(None, self.steps)
        self.assertEqual(self.key.call_count, 2)


def plot():
    hsv = np.full((720, 1440, 3), (15, 195, 140), np.uint8)
    cv2.ellipse(hsv, (720, 270), (240, 78), 0, 0, 360, (18, 130, 104), -1)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


class HarvestPreviewTests(unittest.TestCase):
    def test_no_candidates_does_not_assert_an_empty_garden(self):
        self.assertEqual(inspect_plot(plot())["status"], "no clear candidates")
        self.assertEqual(inspect_plot(np.zeros_like(plot()))["status"], "plot unclear")
        with self.assertRaises(ValueError):
            inspect_plot(None)

    def test_hud_icon_does_not_count_as_a_plant(self):
        frame = plot()
        icon = cv2.imread(str(TEMPLATES / "elder_couch_potatoes_ready.png"))
        h, w = icon.shape[:2]
        frame[565:565+h, 450:450+w] = icon
        result = inspect_plot(frame)
        self.assertEqual(result["icon"], (450+w//2, 565+h//2))
        self.assertFalse(result["clusters"])

    def test_preview_marks_groups_in_game_coordinates_only_inside_bed(self):
        frame = plot()
        for x in (300, 630, 810):
            cv2.circle(frame, (x, 270), 17, (240, 230, 70), -1)
        original = frame.copy()
        result = inspect_plot(frame)
        self.assertEqual(len(result["clusters"]), 2)
        for x, y, w, h in result["clusters"]:
            self.assertLess(abs(abs(x+w/2-720)-90), 3)
            self.assertLess(abs(y+h/2-270), 3)
        overlay = draw_preview(frame, result)
        self.assertFalse(np.array_equal(overlay, frame))
        np.testing.assert_array_equal(frame, original)
