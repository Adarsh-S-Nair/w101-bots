import unittest
from unittest.mock import patch

import numpy as np

from src.pet_builds import EXAMPLE
from src.utils.pet_reader import PetReading, read_kiosk


class PetReaderTests(unittest.TestCase):
    def setUp(self):
        # A synthetic tab on a blank background. No game assets or Tesseract needed.
        self.frame = np.zeros((1200, 1350, 3), dtype=np.uint8)
        self.frame[420:471, 480:750] = (180, 120, 20)
        self.fields = ["TALENTS 4/5", "STRENGTH INTELLECT AGILITY WILL POWER",
                       "254 249 259 259 248", "FIRE-GIVER\nSPELL-PROOF\nSPELL-DEFYING\nFIRE-DEALER",
                       "EXAMPLE NAME", "ENCHANTED ARMAMENT"]

    def test_comparison_counts_manifested_talents_separately_from_jewel(self):
        with patch("src.utils.pet_reader.recognize", side_effect=self.fields):
            pet, = read_kiosk(self.frame)
        result = pet.compare(EXAMPLE)
        self.assertTrue(result["body_matches"])
        self.assertTrue(result["displayed_values_match_goal_caps"])
        self.assertEqual(result["missing_from_manifested"], ["Pain-Giver", "Mighty"])
        self.assertEqual(result["outside_goal"], ["Spell-Defying"])
        self.assertEqual(result["remaining_talent_slots"], 1)
        self.assertFalse(result["enough_slots_for_goal"])

    def test_still_possible_is_not_a_prediction(self):
        pet = PetReading("Example", EXAMPLE.body, EXAMPLE.caps, EXAMPLE.talents[:3])
        self.assertTrue(pet.compare(EXAMPLE)["enough_slots_for_goal"])
        self.assertEqual(pet.compare(EXAMPLE)["remaining_talent_slots"], 2)

    def test_rejects_inconsistent_readings(self):
        for index, field in ((0, "DERBY 4/5"), (0, "TALENTS 5/5"), (2, "254 249 259 259"),
                             (2, "254 249 2S9 259 248"), (3, "FIRE-GIVER\nMIGHTY\nMIGHTY\nSPELL-PROOF"),
                             (3, "FIRE-GIVER\nUNKNOWN\nMIGHTY\nSPELL-PROOF")):
            fields = self.fields.copy()
            fields[index] = field
            with self.subTest(field=field), patch("src.utils.pet_reader.recognize", side_effect=fields):
                self.assertEqual(read_kiosk(self.frame), [])

    def test_truncated_panel_skips_ocr(self):
        with patch("src.utils.pet_reader.recognize") as ocr:
            self.assertEqual(read_kiosk(self.frame[:650]), [])
            ocr.assert_not_called()
