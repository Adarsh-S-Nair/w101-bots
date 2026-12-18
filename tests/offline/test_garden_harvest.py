"""Offline rampart previews only. No keyboard, game client or live capture."""
import unittest

import cv2
import numpy as np

from src.utils.garden_harvest import draw_preview, inspect_plot
from src.utils.garden_reader import TEMPLATES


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
