"""Synthetic Equipment Sets screens. No saved character images or Tesseract needed."""
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

from src.utils import gear_reader as gear


def screen():
    image = np.full((1180, 1600, 3), (90, 110, 125), np.uint8)
    masks = gear._templates()
    image[:39, 651:949][masks["title"] > 0] = 0
    image[996:1069, 1444:1524][masks["close"] > 0] = (0, 0, 255)
    for i, color in enumerate(((91, 108, 214), (0, 0, 66), (175, 90, 60))):
        y = 286+i*78
        image[y-18:y+18, 875:1308] = color
        image[y-10:y+10, 1010:1090] = (255 if i == 2 else 0, 255, 255)
    image[420:450, 456:626] = (255, 255, 0)
    for i in range(9):
        y = 464+i*44
        image[y:y+31, 420:662] = (0, 255, 255)
    return image


class GearTests(unittest.TestCase):
    def test_blue_equipped_row_wins_over_salmon_selection(self):
        names = ("ONE", "TWO", "THREE")
        items = tuple(f"ITEM {i}" for i in range(9))
        for scale in (1, .75):
            image = cv.resize(screen(), None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
            with patch.object(gear, "_lines", side_effect=[names, ("CTRL + 3",), items]):
                page = gear.read_equipment(image)
            self.assertEqual(page, gear.EquipmentPage(names, 3, 3, items))

    def test_stale_or_incomplete_tooltip_cannot_shift_item_slots(self):
        image = screen()
        names = ("ONE", "TWO", "THREE")
        with patch.object(gear, "_lines", side_effect=[names, ("CTRL + 1",)]):
            self.assertFalse(gear.read_equipment(image).items)
        image[816:847, 420:662] = 0
        with patch.object(gear, "_lines", side_effect=[names, ("CTRL + 3",)]):
            self.assertFalse(gear.read_equipment(image).items)

    def test_hover_can_be_different_from_equipped_and_selected(self):
        image = screen()
        image[354:374, 1010:1090] = 255
        image[432:452, 1010:1090] = (0, 255, 255)
        names = ("ONE", "TWO", "THREE")
        items = ("HAT",)*9
        with patch.object(gear, "_lines", side_effect=[names, ("CTRL + 2",), items]):
            self.assertEqual(gear.read_equipment(image), gear.EquipmentPage(names, 3, 2, items))

    def test_reject_unrelated_and_obscured_screens(self):
        image = screen()
        image[1040:1100, 875:1308] = 0
        self.assertIsNone(gear.read_equipment(image))
        self.assertIsNone(gear.read_equipment(np.zeros_like(image)))
