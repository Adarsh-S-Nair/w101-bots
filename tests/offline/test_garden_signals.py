"""Check visual evidence in the detected bed without desktop or game access."""
import unittest

import cv2
import numpy as np

from src.garden_aim import Bed
from src.utils.garden_reader import TEMPLATES
from src.utils.garden_signals import Signals, confirmed_spells, observe


class GardenSignalsTests(unittest.TestCase):
    def sample(self, dx):
        frame = np.full((700, 1600, 3), 116, np.uint8)
        note = cv2.imread(str(TEMPLATES / "need_music.png"))
        for x in (370, 800):
            frame[60:60+note.shape[0], x:x+note.shape[1]] = note
        for x in (260+dx, 600-dx, 850+dx):
            cv2.circle(frame, (x, 301), 8, (15, 30, 50), -1)
            cv2.circle(frame, (x, 301), 5, (75, 120, 150), -1)
            for offset in (-4, 4):
                cv2.circle(frame, (x+offset, 289), 3, (250, 250, 250), -1)
        return frame

    def test_notes_and_moving_flies_at_different_scales(self):
        for scale in (1, .75, .5):
            bed = Bed(None, (round(700*scale), round(440*scale)), round(1150*scale), round(360*scale))
            samples = [observe(cv2.resize(self.sample(dx), None, fx=scale, fy=scale), bed)
                       for dx in (0, 25)]
            self.assertEqual(confirmed_spells(samples), {"flute_ensemble", "gusty_winds"})

    def test_isolated_static_or_out_of_bed_matches_cannot_trigger_care(self):
        static = Signals(1, ((50, 20), (150, 60)))
        self.assertFalse(confirmed_spells([static, static, Signals(3, ((250, 20),))]))
        frame = self.sample(0)
        off_bed = np.full((700, 3000, 3), 116, np.uint8)
        off_bed[:, 1400:] = frame
        self.assertEqual(observe(off_bed, Bed(None, (700, 440), 1150, 360)), Signals(0, ()))
