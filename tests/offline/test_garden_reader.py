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
from src.garden_status import LIMIT, readings, save_reading
from src.utils.game_session import GameSession
from src.utils.garden_reader import (LIKE_IMAGES, OcrUnavailable, TEMPLATES,
                                     _growth_percent, parse_tooltip, read_plant)
from src.utils.garden_scan import hovered_plant, scan_hover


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
            image = cv2.copyMakeBorder(image, 50, 35, 90, 90, cv2.BORDER_CONSTANT, value=(30, 125, 48))
            record = read_plant(image)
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

    def test_manual_wait_never_writes_unreadable_or_unfocused_results(self):
        with patch("src.utils.garden_scan.detect_game", return_value=GameSession("closed")) as detect, \
                patch("src.utils.garden_scan.hovered_plant") as capture, \
                patch("src.utils.garden_scan.save_reading") as save, \
                patch("src.utils.garden_scan.time.sleep"):
            self.assertEqual(scan_hover(), "game")
            detect.return_value = GameSession("client", 44)
            self.assertEqual(scan_hover(0), "unreadable")
            capture.assert_not_called()
            save.assert_not_called()
            record = parse_tooltip(SAMPLE)
            capture.side_effect = [None, record]
            self.assertEqual(scan_hover(), "saved")
            save.assert_called_once_with(record)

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
            grab.assert_called_once_with(bbox=(200, 150, 1120, 950), all_screens=True)
            read.assert_not_called()


class GardenRunTests(unittest.TestCase):
    def setUp(self):
        path = TEMPLATES.parents[2] / "src/automation/gardening_automation.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef))
        cls.body = [f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name in
                    ("update_plant_status", "_tracker_data", "_calculate_next_stage")]
        import yaml
        self.env = dict(AutomationBase=object, ActionResult=ActionResult, logger=Mock(), yaml=yaml,
                        time=Mock(), pyautogui=Mock(), detect_game=Mock(), OcrUnavailable=OcrUnavailable,
                        hovered_plant=Mock(), game_area=Mock(return_value=(30, 50, 1200, 800)),
                        save_reading=Mock())
        exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), "exec"), self.env)
        self.bot = self.env["GardeningAutomation"]()
        self.bot._navigate_house_front_and_back_to_garden = Mock(return_value=ActionResult.success_result("ok"))

    def test_automatic_scan_retries_and_saves_observation(self):
        record = parse_tooltip(SAMPLE)
        self.env["hovered_plant"].side_effect = [None, record]
        result = self.bot.update_plant_status()
        self.assertTrue(result.success)
        self.assertEqual(result.data["current_stage"], "young")
        self.assertEqual(result.data["next_stage"], "mature")
        self.assertEqual(result.data["modifiers"]["This house"], 15)
        self.assertEqual(self.env["pyautogui"].moveTo.call_count, 2)
        self.env["save_reading"].assert_called_once_with(record)

    def test_missed_hover_and_missing_ocr_leave_last_scan_alone(self):
        self.env["hovered_plant"].return_value = None
        self.assertFalse(self.bot.update_plant_status().success)
        self.env["hovered_plant"].side_effect = OcrUnavailable()
        self.assertFalse(self.bot.update_plant_status().success)
        self.env["save_reading"].assert_not_called()
