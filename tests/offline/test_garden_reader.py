"""Offline plant observations. No game, desktop capture or live history."""
import ast
from dataclasses import replace
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.core.action_result import ActionResult
from src.garden_auto import next_visit
from src.garden_status import LIMIT, growth_estimate, readings, save_reading
from src.utils.garden_reader import (LIKE_IMAGES, OcrUnavailable, ScanStats, TEMPLATES,
                                     _growth_percent, parse_tooltip, read_plant)
from src.utils.garden_scan import find_seedling, garden_menu_open, hover_points, hovered_plant


SAMPLE = """COUCH POTATOES
PROGRESS TO MATURE:
NEEDS: NONE CURRENTLY
PESTS: NONE CURRENTLY
LIKES: GARDEN GNOMES
LIKES: KING PARSLEY
LIKES: SANDWICH STATION
LIKES: LITTER
LIKES: THIS HOUSE"""


class ReaderTests(unittest.TestCase):
    def test_seedling_to_elder_percent_is_continuous_across_stages(self):
        reading = parse_tooltip(SAMPLE)
        for likes in ((), reading.likes):
            def estimate(stage, progress):
                return growth_estimate(replace(reading, stage=stage, progress=progress, likes=likes))

            self.assertEqual(estimate("Seedling", 0).elder_percent(), 0)
            self.assertEqual(estimate("Seedling", 100).elder_percent(), estimate("Young", 0).elder_percent())
            self.assertEqual(estimate("Young", 100).elder_percent(), estimate("Mature", 0).elder_percent())
            self.assertEqual(estimate("Mature", 100).elder_percent(), 100)
            young = estimate("Young", 0)
            remaining = (29 * (1 - .139) + 216) * young.time_factor * 3600
            self.assertEqual(young.elder_percent(remaining), 6.6)
            self.assertEqual(young.elder_percent(1), 99.99)

    def test_growth_time_combines_likes_dislikes_and_observed_progress(self):
        reading = replace(parse_tooltip(SAMPLE), progress=6)
        estimate = growth_estimate(reading)
        self.assertEqual(estimate.next_stage, "Mature")
        self.assertAlmostEqual(estimate.time_factor, 0.75 * 0.9 * 0.9 * 0.8 * 0.85)
        self.assertAlmostEqual(estimate.hours, 29 * 0.94 * estimate.time_factor)
        self.assertAlmostEqual(estimate.stage_hours, 29 * estimate.time_factor)
        self.assertAlmostEqual(estimate.elder_hours, (29 * 0.94 + 216) * estimate.time_factor)
        self.assertEqual(estimate.suggestions, {"Pixie": 20})
        slowed = growth_estimate(replace(reading, dislikes=("Stinkweed",)))
        self.assertAlmostEqual(slowed.hours, estimate.hours * 1.25)
        self.assertIsNone(growth_estimate(replace(reading, stage="Elder")).hours)
        self.assertIsNone(growth_estimate(replace(reading, condition="Wilting")).hours)

    def test_elder_includes_all_future_stages_without_assuming_suggestions(self):
        reading = replace(parse_tooltip(SAMPLE), stage="Seedling", progress=40, likes=("Litter",))
        estimate = growth_estimate(reading)
        self.assertAlmostEqual(estimate.elder_hours, (13 * 0.60 + 29 + 216) * 0.90)
        self.assertIn("King Parsley", estimate.suggestions)
        self.assertNotIn("Ultra King Parsley", estimate.suggestions)
        self.assertNotIn("Litter", estimate.suggestions)
        for likes in [("King Parsley",), ("Ultra King Parsley",), ("King Parsley", "Ultra King Parsley")]:
            estimate = growth_estimate(replace(reading, likes=likes))
            self.assertAlmostEqual(estimate.time_factor, 0.90)
            self.assertNotIn("King Parsley", estimate.suggestions)
            self.assertNotIn("Ultra King Parsley", estimate.suggestions)
        mature = growth_estimate(replace(reading, stage="Mature"))
        self.assertEqual(mature.elder_hours, mature.hours)
        self.assertIsNone(growth_estimate(replace(reading, stage="Elder")).elder_hours)
        self.assertFalse(growth_estimate(replace(reading, stage="Elder")).suggestions)

    def test_tooltip_observed_fields_and_destination(self):
        record = parse_tooltip(SAMPLE)
        self.assertEqual(record.stage, "Young")
        self.assertEqual(record.needs, ("None currently",))
        self.assertEqual(record.pests, "None currently")
        self.assertEqual(record.likes, ("Garden Gnomes", "King Parsley", "Litter",
                                        "Sandwich Station", "This house"))
        self.assertFalse(record.dislikes)

    def test_different_stages_and_conditions(self):
        for line, expected in (("Progress to Young", "Seedling"), ("Progress to Elder", "Mature"),
                               ("Stage: Elder", "Elder"), ("Mature", "Mature")):
            self.assertEqual(parse_tooltip("Couch Potatoes\n" + line).stage, expected)
        for state in ("Dead", "Wilting", "Ready to harvest"):
            self.assertEqual(parse_tooltip(f"Couch Potatoes\n{state}").condition, state)

    def test_fused_progress_heading_is_a_destination(self):
        for line, expected in (("PROGRESS TOELDER: $=", "Mature"),
                               ("PROGRESSTOMATURE", "Young"),
                               ("PROGRESSTO YOUNG", "Seedling"),
                               ("PROGRESS ... ELDER", None)):
            reading = parse_tooltip(f"Couch Potatoes\n{line}\nNeeds: Water")
            self.assertEqual(reading.stage, expected)

    def test_partial_results_dislikes_and_no_invented_fields(self):
        sample = "Couch Potatoes\nDislikes: Stinkweed\nLikes: Pixie\nNeeds: Water Music\nPests: Rank 2"
        r = parse_tooltip(sample, ("Stinkweed",))
        self.assertEqual(r.likes, ("Pixie",))
        self.assertEqual(r.dislikes, ("Stinkweed",))
        self.assertEqual(r.needs, ("Music", "Water"))
        self.assertEqual(r.pests, "Present")
        self.assertIsNone(r.stage)
        partial = parse_tooltip("Couch Potatoes\nLikes: This house")
        self.assertIsNone(partial.stage)
        self.assertIsNone(partial.pests)
        self.assertFalse(partial.needs)

    def test_music_and_fly_swarm_on_mature_tooltip(self):
        for fields in ("Needs: Music\nPest: Fly Swarm (Rnk 1)",
                       "WEEDS: MUSIC 53\nPEST: FLY SWARM (RINK 1)"):
            reading = parse_tooltip("Couch Potatoes\nProgress to Elder:\n" + fields)
            self.assertEqual(reading.needs, ("Music",))
            self.assertEqual(reading.pests, "Present")
        self.assertIsNone(parse_tooltip("Another Plant\nWEEDS: MUSIC\nPEST: FLY SWARM"))

    def test_unknown_plant_empty_and_ambiguous_text(self):
        for unrelated in ("", "King Parsley\nLikes: Litter", "Couch Potatoes\nunknown",
                          SAMPLE + "\nCouch Potatoes\nDead"):
            self.assertIsNone(parse_tooltip(unrelated))

    def test_growth_requires_a_single_gold_bar_and_green_fill(self):
        panel = np.zeros((100, 400, 3), dtype=np.uint8)
        self.assertIsNone(_growth_percent(panel))
        cv2.rectangle(panel, (110, 20), (350, 48), (25, 212, 220), 3)
        self.assertIsNone(_growth_percent(panel))
        cv2.rectangle(panel, (113, 24), (229, 44), (50, 138, 32), -1)
        self.assertAlmostEqual(_growth_percent(panel), 50, delta=2)
        self.assertIsNone(_growth_percent(np.vstack((panel, panel))))

    def test_empty_tan_track_can_start_timer_only_after_care(self):
        hsv = np.zeros((110, 410, 3), dtype=np.uint8)
        hsv[20:47, 120:355] = (29, 221, 202)
        hsv[24:43, 124:351] = (19, 112, 136)
        def measure():
            return _growth_percent(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))
        self.assertIsNone(measure())  # flat patch
        hsv[33:43, 124:351, 2] = 164
        self.assertEqual(measure(), 0)
        text = SAMPLE.replace("TO MATURE", "TOELDER") + "\nLIKES: PIXIE"
        healthy = replace(parse_tooltip(text), progress=measure())
        self.assertEqual(healthy.stage, "Mature")
        self.assertEqual(len(healthy.likes), 6)
        self.assertAlmostEqual(growth_estimate(healthy).hours, 71.38368)
        self.assertEqual(next_visit(healthy), healthy.observed_at + 24*3600)
        self.assertIsNone(next_visit(replace(healthy, needs=("Music", "Water"), pests="Present")))
        self.assertIsNone(next_visit(replace(healthy, progress=None)))
        hsv[24:43, 164:190] = 0
        self.assertIsNone(measure())  # occluded track

    @unittest.skipUnless(shutil.which("tesseract") or Path(
        r"C:\Program Files\Tesseract-OCR\tesseract.exe").exists(), "Tesseract not installed")
    def test_real_ocr_and_repository_lettering_at_multiple_scales(self):
        panel = np.full((525, 610, 3), (119, 184, 238), dtype=np.uint8)
        for y, text in [(50, "COUCH POTATOES"), (110, "PROGRESS TO ELDER"),
                        (437, "DISLIKES: STINKWEED"), (498, "NEEDS: WATER, MUSIC")]:
            cv2.putText(panel, text, (30, y), cv2.FONT_HERSHEY_DUPLEX, 1.22, (14, 7, 7), 2, cv2.LINE_AA)
        for i, key in enumerate(LIKE_IMAGES):
            image = cv2.imread(str(TEMPLATES / f"likes_{key}.png"))
            h, w = image.shape[:2]
            top = 135 + 44*i
            panel[top:top+h, 30:30+w] = image
        for scale in (1, 0.5):
            image = cv2.resize(panel, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            # Tooltip shown far outside the old 720px cursor crop on an ultrawide client.
            image = cv2.copyMakeBorder(image, 50, 35, 2650, 90, cv2.BORDER_CONSTANT, value=(30, 125, 48))
            stats = ScanStats()
            record = read_plant(image, stats=stats)
            self.assertEqual(stats.frames, 1)
            self.assertGreaterEqual(stats.titles, 1)
            self.assertEqual(record.stage, "Mature")
            self.assertEqual(set(record.likes), set(LIKE_IMAGES.values()))
            self.assertEqual(record.dislikes, ("Stinkweed",))
            self.assertEqual(record.needs, ("Music", "Water"))

    def test_history_is_bounded_and_ignores_malformed_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.json"
            path.write_text('not json')
            self.assertFalse(readings(path))
            path.write_text('[{"observed_at":1,"stage":"private"}, null]')
            self.assertFalse(readings(path))
            record = parse_tooltip(SAMPLE + "\nprivate screen text")
            for i in range(15):
                save_reading(replace(record, observed_at=100 + i), path)
            rows = readings(path)
            self.assertEqual(len(rows), LIMIT)
            self.assertEqual(rows[0].observed_at, 114)
            self.assertNotIn("private", path.read_text())

    def test_images_are_excluded_from_live_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "garden.json"
            path.write_text('[{"observed_at":1,"stage":"Young","source":"image"}]')
            self.assertEqual(readings(path), [])
            with self.assertRaises(ValueError):
                save_reading(replace(parse_tooltip(SAMPLE), source="image"), path)
            save_reading(parse_tooltip(SAMPLE), path)
            self.assertEqual([r.source for r in readings(path)], ["game"])

    def test_menu_detection_uses_only_game_window_at_different_scales(self):
        area = (-1000, 20, 960, 540)
        frame = np.zeros((540, 960, 3), dtype=np.uint8)
        with patch("src.utils.garden_scan.game_area", return_value=area), \
                patch("PIL.ImageGrab.grab", return_value=frame) as grab:
            self.assertFalse(garden_menu_open(None, area))
            grab.assert_called_once_with(bbox=(-1000, 20, -40, 560), all_screens=True)
            for name, scale in (("seeds", 1), ("utility", 0.75), ("seeds", 0.5)):
                frame.fill(0)
                icon = cv2.imread(str(TEMPLATES / f"{name}_gardening_menu.png"))
                icon = cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                h, w = icon.shape[:2]
                frame[30:30+h, 44:44+w] = cv2.cvtColor(icon, cv2.COLOR_BGR2RGB)
                self.assertTrue(garden_menu_open(None, area), (name, scale))

    def test_ultrawide_menu_scan_uses_client_relative_toolbar(self):
        area = (-3440, 20, 3440, 1440)
        frame = np.zeros((480, 1720, 3), dtype=np.uint8)
        tile = cv2.imread(str(TEMPLATES / "seeds_gardening_menu.png"))
        h, w = tile.shape[:2]
        frame[125:125+h, 160:160+w] = cv2.cvtColor(tile, cv2.COLOR_BGR2RGB)
        with patch("src.utils.garden_scan.game_area", return_value=area), \
                patch("PIL.ImageGrab.grab", return_value=frame) as grab:
            self.assertTrue(garden_menu_open(None, area))
            grab.assert_called_once_with(bbox=(-3440, 980, -1720, 1460), all_screens=True)
            self.assertTrue(garden_menu_open(None, area, require_active=True))
            frame[:] = frame * .65
            self.assertTrue(garden_menu_open(None, area))
            with self.assertRaisesRegex(RuntimeError, "dimmed"):
                garden_menu_open(None, area, require_active=True)

    def test_capture_stays_in_client_and_discards_result_after_focus_change(self):
        win = Mock()
        win.GetForegroundWindow.return_value = 42
        win.GetAncestor.return_value = 42
        win.IsIconic.return_value = False
        win.GetClientRect.return_value = (0, 0, 1600, 900)
        win.ClientToScreen.return_value = (200, 150)
        win.GetCursorPos.return_value = (400, 200)
        client = Mock(kind="client")
        client.in_front.return_value = False
        with patch.dict(sys.modules, win32gui=win), patch("PIL.ImageGrab.grab") as grab, \
                patch("src.utils.garden_scan.read_plant") as read:
            self.assertIsNone(hovered_plant(client))
            grab.assert_not_called()
            client.in_front.return_value = True
            grab.side_effect = lambda **kwargs: setattr(client.in_front, "return_value", False)
            self.assertIsNone(hovered_plant(client))
            grab.assert_called_once_with(bbox=(200, 150, 1800, 1050), all_screens=True)
            read.assert_not_called()

    def test_only_tooltip_regions_go_to_ocr_in_game(self):
        empty = np.full((810, 1420, 3), (80, 140, 210), dtype=np.uint8)
        with patch("src.utils.garden_reader._ocr") as ocr:
            stats = ScanStats()
            self.assertIsNone(read_plant(empty, stats=stats))
            self.assertEqual(stats, ScanStats(frames=1))
            ocr.assert_not_called()

    def test_retry_uses_normalized_panel_when_first_ocr_misses_title_or_stage(self):
        frame = np.full((450, 950, 3), (30, 125, 48), dtype=np.uint8)
        frame[80:380, 200:700] = (119, 184, 238)
        cv2.putText(frame, "COUCH POTATOES", (220, 140), cv2.FONT_HERSHEY_DUPLEX, 1.3, (0, 0, 0), 3)
        for first in ("Unreadable title", "Couch Potatoes\nNeeds: Music"):
            with patch("src.utils.garden_reader._ocr", side_effect=[first, SAMPLE]) as ocr:
                stats = ScanStats()
                plant = read_plant(frame, stats=stats)
                self.assertEqual(plant.stage, "Young")
                self.assertEqual(plant.needs, ("None currently",))
                self.assertEqual(ocr.call_args.args[0].shape[1], 640 + 28)
                self.assertEqual(stats, ScanStats(frames=1, panels=1, titles=1))

    def test_planted_position_first_and_all_hover_points_inside_game(self):
        config = {"planted_potato_click": {"x": 2043, "y": 573},
                  "spell_casting": {"target_x": 1750, "target_y": 530}}
        points = list(hover_points((0, 0, 3440, 1440), config))
        self.assertEqual(points[:2], [(2043, 573), (1750, 530)])
        points = list(hover_points((-1800, 75, 1600, 900), config))
        self.assertTrue(points)
        self.assertTrue(all(-1800 < x < -200 and 75 < y < 975 for x, y in points))

    def test_visible_seedling_takes_priority_over_fallback_positions(self):
        area = (-1800, 75, 1600, 900)
        plot = np.zeros((525, 800, 3), dtype=np.uint8)
        icon = cv2.imread(str(TEMPLATES / "planted_couch_potato.png"))
        h, w = icon.shape[:2]
        with patch("src.utils.garden_scan.game_area", return_value=area), \
                patch("PIL.ImageGrab.grab", return_value=plot):
            self.assertIsNone(find_seedling(None, area))
            plot[130:130+h, 230:230+w] = cv2.cvtColor(icon, cv2.COLOR_BGR2RGB)
            point = find_seedling(None, area)
            self.assertEqual(point, (-1400+230+w//2, 225+130+h//2))
            self.assertEqual(next(hover_points(area, {}, point)), point)


class GardenRunTests(unittest.TestCase):
    def setUp(self):
        recovery = patch("src.automation.garden_elder.interrupted_harvest", return_value=False)
        self.pending = recovery.start()
        self.addCleanup(recovery.stop)
        scan_retry = patch("src.automation.garden_mature.pending_final_scan", return_value=False)
        self.scan_retry = scan_retry.start()
        self.addCleanup(scan_retry.stop)
        refresh = patch("src.automation.garden_snacks.refresh_snacks")
        self.snacks = refresh.start()
        self.addCleanup(refresh.stop)
        path = TEMPLATES.parents[2] / "src/automation/gardening_automation.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef))
        cls.body = [f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name in
                    ("execute", "handle_plant_needs", "update_plant_status", "_save_scan", "_tracker_data",
                     "harvest_couch_potatoes", "replant_couch_potatoes")]
        import yaml
        self.env = dict(AutomationBase=object, ActionResult=ActionResult, logger=Mock(), yaml=yaml,
                        time=Mock(), pyautogui=Mock(), mouse=Mock(), detect_game=Mock(),
                        close_gardening_menu=Mock(),
                        OcrUnavailable=OcrUnavailable,
                        hovered_plant=Mock(), game_area=Mock(return_value=(30, 50, 1200, 800)),
                        save_reading=Mock(side_effect=lambda reading: reading),
                        garden_menu_open=Mock(return_value=False), growth_estimate=growth_estimate,
                        ScanStats=ScanStats, hover_points=hover_points, find_seedling=Mock(return_value=None))
        exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), "exec"), self.env)
        self.bot = self.env["GardeningAutomation"]()
        self.bot.manual_gardening = False
        self.env["detect_game"].return_value = Mock(kind="client", pid=101)
        self.bot.garden_config = {}
        self.bot._navigate_house_front_and_back_to_garden = Mock(return_value=ActionResult.success_result("ok"))

    @patch("src.automation.garden_backpack.elder_space", return_value=True)
    def test_run_updates_without_manual_input_after_check_tending_or_replanting(self, space):
        self.bot.garden_config = {"garden_actions": {"elder_harvest": True}}
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        self.bot.harvest_couch_potatoes = Mock(return_value=ok)
        bed = Mock(attempts=1)
        self.bot.replant_couch_potatoes = Mock(return_value=bed)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "garden.json"
            self.env["save_reading"] = lambda r: save_reading(r, path)
            for i, (ready, needs) in enumerate(((False, False), (False, True), (True, False)), 1):
                self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result(
                    "ok", data={"couch_potatoes_ready": ready}))
                self.bot.check_plant_needs = Mock(return_value=ActionResult.success_result(
                    "ok", data={"needs_detected": needs}))
                record = replace(parse_tooltip(SAMPLE), observed_at=i)
                if ready:
                    record = replace(record, stage="Seedling", progress=0)
                    bed.read_seedling.return_value = record
                self.env["hovered_plant"].return_value = record
                self.assertTrue(self.bot.execute().success)
                self.assertEqual(len(readings(path)), i)
                self.assertEqual(self.snacks.called, ready)
                self.assertEqual(readings(path)[0], record)
                self.assertEqual(tracker.update_plant_status.call_count, i)
                self.assertEqual(self.env["close_gardening_menu"].call_count, i)
            self.assertEqual(self.bot.handle_plant_needs.call_count, 2)
            self.assertEqual([c.kwargs["indicator"] for c in self.bot.handle_plant_needs.call_args_list],
                             [False, True])
            self.bot.replant_couch_potatoes.assert_called_once()
            space.assert_called_once_with(self.env["detect_game"].return_value, sell=False)
            self.assertEqual(self.bot.navigate_to_garden.call_count, 3)
            self.bot._navigate_house_front_and_back_to_garden.assert_not_called()

    @patch("src.automation.garden_backpack.elder_space")
    def test_elder_preview_ends_before_harvest_replant_scan_or_exit(self, space):
        from src.automation.seed_preview import Review, ReviewPending
        from src.launcher_activity import parse_event
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        current = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result(
            "ok", data={"couch_potatoes_ready": True}))
        self.bot.harvest_couch_potatoes = Mock()
        self.bot.replant_couch_potatoes = Mock()
        self.bot.update_plant_status = Mock()
        space.return_value = True
        for settings, low in ((current, True), ({"garden_actions": {"elder_harvest": False}}, False), ({}, False),
                              ({"garden_actions": {"elder_harvest": "true"}}, False)):
            with self.subTest(low=low, actions=settings.get("garden_actions", {}).get("elder_harvest")):
                self.bot.garden_config = settings
                space.reset_mock()
                space.side_effect = ReviewPending(Review((("Angel Oak",),), 1), 69) if low else None
                result = self.bot.execute()
                space.assert_called_once_with(self.env["detect_game"].return_value, sell=False)
                self.assertEqual(result.message, "Paused for seed review" if low else "Paused before Elder harvest")
                reason = "seed_review" if low else "elder_review"
                recorded = self.bot.execution_tracker.complete_execution.call_args.kwargs
                self.assertTrue(recorded["success"])
                self.assertEqual(recorded["execution_summary"], {"paused": reason})
                level = "warning" if low else "info"
                msg, *args = getattr(self.env["logger"], level).call_args.args
                event = parse_event(f"[W101:{level.upper()}:gardening_automation:77] " + msg % tuple(args))
                self.assertEqual(event.code, "garden." + reason)
                self.assertEqual(event.level, "warning" if low else "success")
        self.bot.harvest_couch_potatoes.assert_not_called()
        self.bot.replant_couch_potatoes.assert_not_called()
        self.bot.update_plant_status.assert_not_called()

    @patch("src.automation.garden_backpack.elder_space")
    @patch("src.automation.garden_elder.preview_route", return_value=(7, 8))
    def test_manual_route_never_falls_through_to_sale_care_harvest_or_exit(self, preview, space):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        actions = self.bot.garden_config["garden_actions"]
        actions["manual_elder_mode"] = "preview"
        self.assertTrue(actions["elder_harvest"])
        self.bot.manual_gardening = True
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.harvest_couch_potatoes = Mock()
        self.bot.replant_couch_potatoes = Mock()
        self.bot.check_plant_needs = Mock()
        for ready, enough in ((False, True), (True, False), (True, True)):
            space.reset_mock()
            space.return_value = enough
            self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result(
                "ok", data={"couch_potatoes_ready": ready}))
            result = self.bot.execute()
            self.assertTrue(result.success)
            if ready:
                space.assert_called_once_with(self.env["detect_game"].return_value, check_only=True)
            else:
                space.assert_not_called()
            if not (ready and enough):
                preview.assert_not_called()
        preview.assert_called_once_with(self.env["detect_game"].return_value, actions["mature_perimeter"])
        self.bot.check_plant_needs.assert_not_called()
        self.bot.harvest_couch_potatoes.assert_not_called()
        self.bot.replant_couch_potatoes.assert_not_called()
        self.env["save_reading"].assert_not_called()

    @patch("src.automation.garden_inspection.inspect_plot")
    def test_manual_inspection_ends_before_any_plant_actions(self, inspect):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        actions = self.bot.garden_config["garden_actions"]
        actions["manual_elder_mode"] = "inspect"
        self.assertTrue(actions["elder_harvest"])
        self.bot.manual_gardening = True
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock()
        self.assertTrue(self.bot.execute().success)
        inspect.assert_called_once_with(self.env["detect_game"].return_value, 155)
        self.bot.check_couch_potatoes_ready.assert_not_called()
        self.env["save_reading"].assert_not_called()
        recorded = self.bot.execution_tracker.complete_execution.call_args.kwargs
        self.assertEqual(recorded["execution_summary"], {"paused": "inspection"})
        self.assertEqual(recorded["actions_performed"], [])

    @patch("src.automation.garden_inspection.inspect_plot")
    def test_manual_first_seed_always_stops_before_plant_all_or_care(self, inspect):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        self.bot.garden_config["garden_actions"]["manual_elder_mode"] = "plant_one"
        self.bot.manual_gardening = True
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock()
        self.bot.plant_all_seeds = Mock()
        self.bot.replant_couch_potatoes = Mock()
        for planted in (True, False):
            inspect.reset_mock()
            inspect.return_value = planted
            self.assertTrue(self.bot.execute().success)
            inspect.assert_called_once_with(self.env["detect_game"].return_value, 155, plant_one=True)
            recorded = self.bot.execution_tracker.complete_execution.call_args.kwargs
            self.assertEqual(recorded["execution_summary"], {"paused": "plant_one"})
            self.assertEqual(recorded["actions_performed"], ["plant_one"] if planted else [])
        self.assertEqual(self.env["close_gardening_menu"].call_count, 2)
        self.bot.check_couch_potatoes_ready.assert_not_called()
        self.bot.replant_couch_potatoes.assert_not_called()
        self.bot.plant_all_seeds.assert_not_called()
        self.env["save_reading"].assert_not_called()

    @patch("src.automation.garden_inspection.inspect_plot")
    @patch("src.automation.garden_plant_all.plant_remaining")
    def test_manual_plant_all_never_repeats_first_seed_or_continues_to_care(self, plant, inspect):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        self.bot.garden_config["garden_actions"]["manual_elder_mode"] = "plant_all"
        self.bot.manual_gardening = True
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock()
        bed = Mock(attempts=1)
        seedling = replace(parse_tooltip(SAMPLE), stage="Seedling", progress=0)
        for planted, sample in ((False, None), (True, seedling), (True, None),
                                (True, replace(seedling, progress=None))):
            plant.reset_mock()
            bed.reset_mock()
            self.env["save_reading"].reset_mock()
            self.bot.execution_tracker.update_plant_status.reset_mock()
            plant.return_value = bed if planted else False
            bed.read_seedling.return_value = sample
            self.env["close_gardening_menu"].reset_mock()
            self.assertTrue(self.bot.execute().success)
            self.env["close_gardening_menu"].assert_called_once_with(self.env["detect_game"].return_value)
            plant.assert_called_once_with(self.env["detect_game"].return_value, 155)
            recorded = self.bot.execution_tracker.complete_execution.call_args.kwargs
            self.assertEqual(recorded["actions_performed"], ["plant_all"] if planted else [])
            if not planted:
                self.assertEqual(recorded["execution_summary"], {"paused": "plant_all"})
                bed.read_seedling.assert_not_called()
            else:
                bed.read_seedling.assert_called_once()
                self.assertEqual(recorded["execution_summary"]["plant_scan"], "saved" if sample else "missed")
                self.assertNotIn("paused", recorded["execution_summary"])
            if sample:
                self.env["save_reading"].assert_called_once_with(sample)
                data = recorded["plant_data"]
                self.bot.execution_tracker.update_plant_status.assert_called_once_with(data)
                self.assertEqual((data["current_stage"], data["next_stage"]), ("seedling", "young"))
                self.assertAlmostEqual(data["time_to_next_hours"], growth_estimate(sample).hours)
                self.env["logger"].info.assert_any_call("Garden scan saved")
                if sample.progress is None:
                    self.env["logger"].warning.assert_any_call("Plant All seedling timer unavailable")
                else:
                    self.env["logger"].info.assert_any_call("Plant All seedling timer updated")
            else:
                self.env["save_reading"].assert_not_called()
                self.bot.execution_tracker.update_plant_status.assert_not_called()
        inspect.assert_not_called()
        self.bot.check_couch_potatoes_ready.assert_not_called()
        self.env["pyautogui"].press.assert_not_called()

    @patch("src.automation.garden_backpack.elder_space")
    @patch("src.automation.garden_elder.harvest_route", return_value=69)
    def test_manual_elder_pass_requires_verified_space_and_never_replants(self, harvest, space):
        from src.launcher_activity import parse_event
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        actions = self.bot.garden_config["garden_actions"]
        actions["manual_elder_mode"] = "harvest_only"
        actions["elder_harvest"] = False  # Explicit harvest_only can still run independently.
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.harvest_couch_potatoes = Mock()
        self.bot.replant_couch_potatoes = Mock()
        self.bot.check_plant_needs = Mock()
        for manual, ready, enough in ((False, True, True), (True, False, True),
                                      (True, True, False), (True, True, True)):
            self.bot.manual_gardening = manual
            space.reset_mock()
            space.return_value = enough
            self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result(
                "ok", data={"couch_potatoes_ready": ready}))
            self.assertTrue(self.bot.execute().success)
            if manual and ready:
                space.assert_called_once_with(self.env["detect_game"].return_value, check_only=True)
            if not (manual and ready and enough):
                harvest.assert_not_called()
        harvest.assert_called_once_with(self.env["detect_game"].return_value, actions["mature_perimeter"])
        self.snacks.assert_called_once_with(self.env["detect_game"].return_value)
        msg, *args = self.env["logger"].info.call_args.args
        event = parse_event(msg % tuple(args))
        self.assertEqual(event.code, "garden.elder_pass")
        self.assertIn("69 X presses", event.title)
        self.assertIn("before replanting", event.detail)
        self.bot.check_plant_needs.assert_not_called()
        self.bot.harvest_couch_potatoes.assert_not_called()
        self.bot.replant_couch_potatoes.assert_not_called()
        self.env["save_reading"].assert_not_called()

    def prepare_elder(self):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        self.env["time"].time.return_value = 100
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        tracker.update_plant_status.return_value = True
        tracker.complete_execution.return_value = {"saved": True}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result(
            "ok", data={"couch_potatoes_ready": True}))
        return self.env["detect_game"].return_value

    @patch("src.automation.garden_plant_all.plant_remaining")
    @patch("src.automation.garden_inspection.inspect_plot", return_value=True)
    @patch("src.automation.garden_elder.harvest_route", return_value=69)
    @patch("src.automation.garden_backpack.elder_space", return_value=True)
    def test_normal_elder_visit_continues_through_new_seedling(self, space, harvest, inspect, plant):
        client = self.prepare_elder()
        bed = plant.return_value = Mock(attempts=1)
        sample = bed.read_seedling.return_value = replace(
            parse_tooltip(SAMPLE), observed_at=101, stage="Seedling", progress=0,
            needs=("None currently",), pests="None currently", condition=None)
        steps = Mock()
        for name, step in (("ready", self.bot.check_couch_potatoes_ready), ("space", space),
                           ("harvest", harvest), ("snacks", self.snacks),
                           ("navigate", self.bot._navigate_house_front_and_back_to_garden),
                           ("inspect", inspect), ("plant", plant), ("read", bed.read_seedling),
                           ("save", self.env["save_reading"])):
            steps.attach_mock(step, name)
        for manual in (False, True):
            steps.reset_mock()
            self.bot.manual_gardening = manual
            result = self.bot.execute()
            self.assertTrue(result.success, result.error)
            self.assertEqual(result.data, {"garden_complete": True})
            self.assertEqual([c[0] for c in steps.mock_calls],
                             ["ready", "space", "ready", "harvest", "snacks", "navigate", "inspect", "plant", "read", "save"])
            space.assert_called_once_with(client, sell=manual)
            harvest.assert_called_once_with(client, self.bot.garden_config["garden_actions"]["mature_perimeter"],
                                            resume=False)
            inspect.assert_called_once_with(client, 155, plant_one=True, full_cycle=True)
            plant.assert_called_once_with(client, 155)
            self.env["save_reading"].assert_called_once_with(sample)
            record = self.bot.execution_tracker.complete_execution.call_args.kwargs
            self.assertEqual(record["actions_performed"], ["harvest", "replant"])
            self.assertEqual(record["plant_data"]["current_stage"], "seedling")

    @patch("src.automation.garden_inspection.remaining_elders")
    @patch("src.automation.garden_plant_all.plant_remaining")
    @patch("src.automation.garden_inspection.inspect_plot", return_value=True)
    @patch("src.automation.garden_elder.harvest_route")
    def test_replant_retry_rechecks_plot_and_skips_completed_actions(self, harvest, inspect, plant, count):
        client = self.prepare_elder()
        self.bot.check_couch_potatoes_ready.return_value = ActionResult.success_result(
            "cleared", data={"couch_potatoes_ready": False})
        bed = plant.return_value = Mock(attempts=1)
        bed.read_seedling.return_value = replace(parse_tooltip(SAMPLE), observed_at=101,
            stage="Seedling", progress=0, needs=("None currently",), pests="None currently", condition=None)
        for stage, plants in (("replant", 0), ("seeded", 1), ("replant", 1), ("seeded", 0)):
            with self.subTest(stage=stage, plants=plants):
                self.pending.return_value = stage
                count.return_value = plants
                inspect.reset_mock()
                plant.reset_mock()
                result = self.bot.execute()
                if stage == "seeded" and not plants:
                    self.assertFalse(result.success)
                    plant.assert_not_called()
                    inspect.assert_not_called()
                    continue
                self.assertEqual(result.data, {"garden_complete": True})
                if plants:
                    inspect.assert_not_called()
                else:
                    inspect.assert_called_once_with(client, 155, plant_one=True, full_cycle=True)
                plant.assert_called_once_with(client, 155)
        harvest.assert_not_called()
        self.snacks.assert_not_called()
        self.bot._navigate_house_front_and_back_to_garden.assert_not_called()

    @patch("src.automation.garden_inspection.remaining_elders")
    @patch("src.automation.garden_plant_all.plant_remaining")
    @patch("src.automation.garden_inspection.inspect_plot", return_value=True)
    @patch("src.automation.garden_elder.harvest_route", return_value=53)
    @patch("src.automation.garden_backpack.elder_space")
    def test_retry_without_front_prompt_resumes_with_live_counts(self, space, harvest, inspect, plant, count):
        client = self.prepare_elder()
        self.pending.return_value = True
        self.bot.manual_gardening = True
        self.bot.check_couch_potatoes_ready.return_value = ActionResult.success_result(
            "cleared", data={"couch_potatoes_ready": False})
        self.bot.check_plant_needs = Mock()
        bed = plant.return_value = Mock(attempts=1)
        bed.read_seedling.return_value = replace(parse_tooltip(SAMPLE), observed_at=101,
            stage="Seedling", progress=0, needs=("None currently",), pests="None currently", condition=None)
        for remaining, room in ((53, False), (53, True), (0, True)):
            with self.subTest(remaining=remaining, room=room):
                self.snacks.reset_mock()
                for step in (space, harvest, inspect, plant, count, self.bot._navigate_house_front_and_back_to_garden):
                    step.reset_mock()
                count.return_value = remaining
                space.return_value = room
                result = self.bot.execute()
                self.assertEqual(result.success, room)
                self.assertEqual(self.snacks.called, room)
                count.assert_called_once_with(client, 155)
                self.bot.check_plant_needs.assert_not_called()
                if remaining:
                    space.assert_called_once_with(client, remaining=remaining, check_only=True)
                else:
                    space.assert_not_called()
                if room and remaining:
                    harvest.assert_called_once_with(client, self.bot.garden_config["garden_actions"]["mature_perimeter"],
                                                    resume=True)
                    self.bot._navigate_house_front_and_back_to_garden.assert_called_once()
                else:
                    harvest.assert_not_called()
                    self.bot._navigate_house_front_and_back_to_garden.assert_not_called()
                if room:
                    inspect.assert_called_once_with(client, 155, plant_one=True, full_cycle=True)
                    plant.assert_called_once_with(client, 155)
                    self.assertEqual(result.data, {"garden_complete": True})
                else:
                    inspect.assert_not_called()
                    plant.assert_not_called()

    @patch("src.automation.garden_plant_all.plant_remaining")
    @patch("src.automation.garden_inspection.inspect_plot")
    @patch("src.automation.garden_elder.harvest_route")
    @patch("src.automation.garden_backpack.elder_space", return_value=True)
    def test_uncertain_elder_steps_do_not_repeat_or_arm_visit(self, space, harvest, inspect, plant):
        self.prepare_elder()
        bed = Mock(attempts=1)
        bed.read_seedling.return_value = None
        for stop in ("harvest", "first", "remaining", "scan"):
            with self.subTest(stop=stop):
                for step in (harvest, inspect, plant, bed):
                    step.reset_mock()
                harvest.return_value = 0 if stop == "harvest" else 69
                inspect.return_value = stop != "first"
                plant.return_value = None if stop == "remaining" else bed
                result = self.bot.execute()
                self.assertEqual(result.success, stop != "harvest")
                self.assertFalse((result.data or {}).get("garden_complete"))
                harvest.assert_called_once()
                self.assertEqual(inspect.call_count, int(stop != "harvest"))
                self.assertEqual(plant.call_count, int(stop in ("remaining", "scan")))
                self.assertEqual(bed.read_seedling.call_count, int(stop == "scan"))
                self.env["save_reading"].assert_not_called()
                self.bot.execution_tracker.update_plant_status.assert_not_called()

    @patch("src.automation.garden_backpack.elder_space")
    @patch("src.automation.garden_backpack.resume_after_sale", return_value=False)
    def test_manual_sale_requires_verified_return_before_harvesting(self, resume, space):
        from src.automation.seed_sale import SaleResult
        from src.utils.backpack import Backpack
        from src.launcher_activity import parse_event
        client = self.prepare_elder()
        self.bot.manual_gardening = True
        self.bot.harvest_couch_potatoes = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.replant_couch_potatoes = Mock(return_value=None)
        for used in (114, 111):
            space.reset_mock()
            space.return_value = SaleResult(Backpack(187, 180), Backpack(used, 180), 69)
            result = self.bot.execute()
            self.assertEqual(result.message, "Backpack verified after seed sale")
            space.assert_called_once_with(self.env["detect_game"].return_value, sell=True)
            msg, *args = self.env["logger"].warning.call_args.args
            event = parse_event(msg % tuple(args))
            self.assertEqual(event.code, "garden.seed_sale")
            self.assertIn(f"187/180 → {used}/180", event.title)
            self.assertIn(f"{180-used} free", event.title)
            self.assertEqual("3 more" in event.detail, used == 114)
            record = self.bot.execution_tracker.complete_execution.call_args.kwargs
            self.assertEqual(record["actions_performed"], ["seed_sale"])
            self.assertTrue(record["success"])
            self.assertEqual(record["execution_summary"], {"paused": "seed_sale"})
        self.env["save_reading"].assert_not_called()
        self.bot.harvest_couch_potatoes.assert_not_called()
        resume.return_value = True
        space.reset_mock()
        self.bot.execute()
        space.assert_called_once_with(client, sell=True)
        resume.assert_called_with(client, space.return_value)
        self.bot.harvest_couch_potatoes.assert_called_once_with(client, resume=False)
        self.bot.replant_couch_potatoes.assert_called_once_with(client, at_plot=False)

    @patch("src.automation.garden_backpack.elder_space")
    def test_blocked_backpack_or_lost_elder_prompt_prevents_harvest_and_replant(self, space):
        self.bot.garden_config = {"garden_actions": {"elder_harvest": True}}
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        ready = ActionResult.success_result("ok", data={"couch_potatoes_ready": True})
        self.bot.harvest_couch_potatoes = Mock()
        self.bot.replant_couch_potatoes = Mock()
        for available in (False, True):
            space.return_value = available
            self.bot.check_couch_potatoes_ready = Mock(side_effect=[ready, ActionResult.success_result("gone")])
            self.assertFalse(self.bot.execute().success)
            self.assertEqual(self.bot.check_couch_potatoes_ready.call_count, 1 + available)
        self.bot.harvest_couch_potatoes.assert_not_called()
        self.bot.replant_couch_potatoes.assert_not_called()

    @patch("src.automation.garden_plant_all.plant_remaining")
    @patch("src.automation.garden_mature.harvest_mature", return_value=(0, False))
    def test_default_manual_visit_checks_needs_and_saves_a_fresh_scan(self, harvest, plant):
        config = TEMPLATES.parents[2] / "config/garden_config.yaml"
        self.bot.garden_config = self.env["yaml"].safe_load(config.read_text(encoding="utf-8"))
        self.bot.manual_gardening = True
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {"execution_id": "test"}
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        sample = replace(parse_tooltip(SAMPLE), stage="Young", progress=0)
        self.env["hovered_plant"].return_value = sample
        self.assertTrue(self.bot.execute().success)
        plant.assert_not_called()
        self.bot.handle_plant_needs.assert_called_once()
        self.env["save_reading"].assert_called_once_with(sample)
        self.env["close_gardening_menu"].assert_called_once()

    @patch("src.automation.garden_mature.harvest_mature")
    def test_scan_retry_goes_to_plot_and_saves_without_repeating_care_or_harvest(self, harvest):
        self.scan_retry.return_value = True
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "retry"}
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock()
        self.bot.handle_plant_needs = Mock()
        self.env["hovered_plant"].return_value = parse_tooltip(SAMPLE)
        self.assertTrue(self.bot.execute().success)
        self.bot.navigate_to_garden.assert_called_once()
        self.bot.check_couch_potatoes_ready.assert_called_once()
        self.bot.check_plant_needs.assert_not_called()
        self.bot.handle_plant_needs.assert_not_called()
        harvest.assert_not_called()
        self.bot._navigate_house_front_and_back_to_garden.assert_not_called()
        self.env["save_reading"].assert_called_once()
        tracker.update_plant_status.assert_called_once()

    @patch("src.automation.garden_mature.harvest_mature", return_value=(7, True))
    def test_regular_harvest_after_care_returns_for_scan_without_replant(self, harvest):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        ok = ActionResult.success_result("ok", data={"casts": 1})
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        self.bot.update_plant_status = Mock(return_value=ok)
        self.bot.replant_couch_potatoes = Mock()
        self.assertTrue(self.bot.execute().success)
        harvest.assert_called_once()
        self.bot._navigate_house_front_and_back_to_garden.assert_called_once()
        self.bot.update_plant_status.assert_called_once()
        self.bot.replant_couch_potatoes.assert_not_called()
        self.assertEqual(tracker.complete_execution.call_args.kwargs["actions_performed"],
                         ["needs_handling", "mature_harvest"])

    def test_only_a_saved_fresh_healthy_scan_allows_quit(self):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        tracker.update_plant_status.return_value = True
        self.env["time"].time.return_value = 100
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        healthy = replace(parse_tooltip(SAMPLE), observed_at=101, progress=20)
        for reading, saved, allowed in [
                (healthy, True, True), (healthy, False, False),
                (replace(healthy, observed_at=99), True, False),
                (replace(healthy, needs=()), True, False),
                (replace(healthy, progress=None), True, False)]:
            with self.subTest(reading=reading, saved=saved):
                tracker.complete_execution.return_value = {"saved": saved}
                self.bot.update_plant_status = lambda: self.bot._save_scan(reading)
                result = self.bot.execute()
                self.assertTrue(result.success)
                self.assertEqual((result.data or {}).get("garden_complete", False), allowed)

    def test_saved_and_missed_scans_allow_workflow_cleanup(self):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        self.bot.update_plant_status = Mock(side_effect=[ActionResult.failure_result("missed"), ok])
        order = Mock()
        order.attach_mock(self.env["close_gardening_menu"], "close_menu")
        order.attach_mock(tracker.complete_execution, "save")
        for scan in ("missed", "saved"):
            order.reset_mock()
            result = self.bot.execute()
            self.assertTrue(result.success)
            self.assertFalse((result.data or {}).get("stop_input"))
            self.assertFalse((result.data or {}).get("garden_complete"))
            self.assertEqual([c[0] for c in order.mock_calls], ["close_menu", "save"])
            record = tracker.complete_execution.call_args.kwargs
            self.assertTrue(record["success"])
            self.assertEqual(record["execution_summary"]["plant_scan"], scan)

    def test_unconfirmed_close_keeps_visit_and_blocks_auto_quit(self):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        ok = ActionResult.success_result("ok")
        self.bot.navigate_to_garden = Mock(return_value=ok)
        self.bot.check_couch_potatoes_ready = Mock(return_value=ok)
        self.bot.check_plant_needs = Mock(return_value=ok)
        self.bot.handle_plant_needs = Mock(return_value=ok)
        self.bot.update_plant_status = Mock(return_value=ok)
        self.env["close_gardening_menu"].side_effect = RuntimeError("menu still open")
        result = self.bot.execute()
        self.assertTrue(result.success)
        self.assertTrue(result.data["stop_input"])
        self.assertEqual(tracker.complete_execution.call_args.kwargs["execution_summary"]["plant_scan"], "saved")
        self.env["close_gardening_menu"].reset_mock()
        self.bot.update_plant_status.return_value = ActionResult.failure_result("stopped", data={"stop_input": True})
        result = self.bot.execute()
        self.assertTrue(result.success)
        self.assertTrue(result.data["stop_input"])
        self.env["close_gardening_menu"].assert_not_called()

    def test_navigation_failure_closes_menu_before_recording_failure(self):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.failure_result("timed out"))
        order = Mock()
        order.attach_mock(self.env["close_gardening_menu"], "close_menu")
        order.attach_mock(tracker.complete_execution, "save")
        result = self.bot.execute()
        self.assertFalse(result.success)
        self.assertFalse((result.data or {}).get("stop_input"))
        self.assertEqual([c[0] for c in order.mock_calls], ["close_menu", "save"])
        self.assertFalse(tracker.complete_execution.call_args.kwargs["success"])
        self.env["save_reading"].assert_not_called()

    def test_failed_care_keeps_scan_but_fails_run(self):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_plant_needs = Mock(return_value=ActionResult.success_result(
            "ok", data={"needs_detected": True}))
        self.bot.handle_plant_needs = Mock(return_value=ActionResult.failure_result("failed"))
        self.env["hovered_plant"].return_value = parse_tooltip(SAMPLE)
        self.assertFalse(self.bot.execute().success)
        self.env["save_reading"].assert_called_once()
        self.assertFalse(tracker.complete_execution.call_args.kwargs["success"])

    @patch("src.automation.garden_care.tend")
    def test_visual_care_uses_configured_plan_and_stops_input_on_unsafe_aim(self, tend):
        tracker = self.bot.execution_tracker = Mock()
        tracker.start_execution.return_value = {"execution_id": "test"}
        self.bot.garden_config = {"plot_plant_type": "couch_potatoes",
                                  "spell_casting": {"target_x": 123, "target_y": 456}}
        self.bot.navigate_to_garden = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_couch_potatoes_ready = Mock(return_value=ActionResult.success_result("ok"))
        self.bot.check_plant_needs = Mock(return_value=ActionResult.success_result(
            "ok", data={"needs_detected": True}))
        self.bot.update_plant_status = Mock(return_value=ActionResult.success_result("ok"))
        self.assertTrue(self.bot.execute().success)
        self.assertEqual([step["spell"] for step in tend.call_args.args[0]],
                         ["DOWNPOUR", "FLUTE_ENSEMBLE", "GUSTY_WINDS"])
        self.bot.update_plant_status.assert_called_once()
        self.bot.update_plant_status.reset_mock()
        self.env["close_gardening_menu"].reset_mock()
        from src.utils.garden_targeting import GardenObservationError
        tend.side_effect = GardenObservationError("Could not confirm a bed")
        result = self.bot.execute()
        self.assertFalse(result.success)
        self.assertFalse((result.data or {}).get("stop_input"))
        self.env["close_gardening_menu"].assert_called_once()
        self.bot.update_plant_status.assert_not_called()
        self.env["close_gardening_menu"].reset_mock()
        tend.side_effect = RuntimeError("Garden aim unverified")
        result = self.bot.execute()
        self.assertFalse(result.success)
        self.assertTrue(result.data["stop_input"])
        self.env["close_gardening_menu"].assert_not_called()
        self.assertFalse(tracker.complete_execution.call_args.kwargs["success"])
        self.bot.update_plant_status.assert_not_called()
        self.bot._navigate_house_front_and_back_to_garden.assert_not_called()
        self.env["pyautogui"].click.assert_not_called()
        self.env["mouse"].click.assert_not_called()

    def test_open_menu_is_left_open_and_focus_loss_stops_input(self):
        self.env["garden_menu_open"].return_value = True
        self.env["hovered_plant"].return_value = parse_tooltip(SAMPLE)
        self.assertTrue(self.bot.update_plant_status().success)
        self.env["pyautogui"].press.assert_not_called()
        self.env["garden_menu_open"].return_value = False
        area = self.env["game_area"].return_value
        self.env["game_area"].side_effect = [area, None]
        self.assertFalse(self.bot.update_plant_status().success)
        self.env["pyautogui"].press.assert_not_called()
        self.assertEqual(self.env["mouse"].move_to.call_count, 2)
        self.env["save_reading"].assert_called_once()

    def test_automatic_scan_retries_and_saves_observation(self):
        record = parse_tooltip(SAMPLE)
        self.env["hovered_plant"].side_effect = [None, record]
        result = self.bot.update_plant_status()
        self.assertTrue(result.success)
        self.assertEqual(result.data["current_stage"], "young")
        self.assertEqual(result.data["next_stage"], "mature")
        self.assertEqual(result.data["modifiers"]["This house"], 15)
        self.env["pyautogui"].press.assert_called_once_with("g")
        self.assertEqual(self.env["mouse"].move_to.call_count, 2)
        self.env["save_reading"].assert_called_once_with(record)

    def test_settled_mature_scan_supersedes_partial_tooltip(self):
        partial = parse_tooltip("COUCH POTATOES\nLIKES: PIXIE")
        full = replace(parse_tooltip(SAMPLE.replace("TO MATURE", "TOELDER")), progress=0)
        self.env["hovered_plant"].side_effect = [partial, full]
        result = self.bot.update_plant_status()
        self.assertTrue(result.success)
        self.env["save_reading"].assert_called_once_with(full)
        self.assertEqual(result.data["current_stage"], "mature")
        self.assertEqual(result.data["next_stage"], "elder")
        self.assertEqual(result.data["progress"], 0)
        self.assertAlmostEqual(result.data["time_to_next_hours"], 89.2296)

    def test_tracker_uses_same_estimate_and_keeps_elder_schedule(self):
        reading = replace(parse_tooltip(SAMPLE), progress=40)
        self.assertEqual(self.bot._tracker_data(reading)["time_to_next_hours"], growth_estimate(reading).hours)
        self.assertEqual(self.bot._tracker_data(replace(reading, stage="Elder"))["time_to_next_hours"], 0)

    def test_in_place_retry_moves_to_next_plant_after_two_missed_frames(self):
        record = parse_tooltip(SAMPLE)
        self.env["hovered_plant"].side_effect = [None, None, record, None]
        self.assertTrue(self.bot.update_plant_status().success)
        self.assertEqual(self.env["mouse"].move_to.call_count, 4)
        self.bot._navigate_house_front_and_back_to_garden.assert_not_called()
        self.env["save_reading"].assert_called_once_with(record)

    def test_missed_hover_and_missing_ocr_leave_last_scan_alone(self):
        self.env["hovered_plant"].return_value = None
        self.assertFalse(self.bot.update_plant_status().success)
        self.env["hovered_plant"].side_effect = OcrUnavailable()
        self.assertFalse(self.bot.update_plant_status().success)
        self.env["save_reading"].assert_not_called()
