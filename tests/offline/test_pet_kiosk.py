"""Kiosk comparison, visible talent fit and stale-page handling without game I/O."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.pet_builds import EXAMPLE
from src.pet_strategy import best_hatch
from src.utils.pet_kiosk import Comparison, KioskPage, find_comparison
from src.utils.pet_reader import PetReading, derby_tabs, read_kiosk
from src.utils.pet_watch import PageReader, visible_menu
from tests.offline.test_pet_strategy import LEO, LEXIE


PAIR = Comparison(PetReading(LEXIE.name, LEXIE.body, LEXIE.caps, LEXIE.talents),
                  PetReading(LEO.name, LEO.body, (320, 250, 260, 260, 250), LEO.talents))


def comparison():
    frame = np.zeros((1200, 1600, 3), np.uint8)
    for i, left in enumerate((211, 849)):
        side = frame[76:1099, left:left+540]
        side[324:375, 270:] = (180, 100, 40)
        side[330:370, 10:158] = (0, 255, 255)
        side[80:137, 75:465] = (0, 0, 75)
        side[250:294, 400 if i else 0:540 if i else 140] = 255
        for j in range(5 if i else 2):
            side[386+j*66:418+j*66, 70:200] = (0, 255, 255)
    return frame


class KioskTests(TestCase):
    def test_full_screen_ignores_blue_nameplate_but_rejects_two_valid_pairs(self):
        def detect(frame):
            def capture(rect):
                x, y, w, h = rect
                return frame[y:y+h, x:x+w]
            return find_comparison(derby_tabs(frame, book=True), *frame.shape[1::-1], capture)

        image = comparison()
        image[396:420, 32:159] = (180, 100, 40)
        self.assertEqual(len(list(derby_tabs(image, book=True))), 3)
        self.assertEqual(detect(image).origin, (211, 76))
        self.assertIsNone(detect(np.hstack((image, image))))
        image[400:451, 1119:1389] = 0
        self.assertIsNone(detect(image))

    def test_shared_strip_at_multiple_scales_and_reject_missing_label(self):
        for scale in (1, .75, .5):
            image = cv2.resize(comparison(), None, fx=scale, fy=scale)
            def capture(rect):
                x, y, width, height = rect
                return image[y:y+height, x:x+width]
            self.assertIsInstance(visible_menu(*image.shape[1::-1], capture), KioskPage)
            image[:round(375*scale), round(1200*scale):] = 0
            self.assertIsNone(visible_menu(*image.shape[1::-1], capture))

    def test_read_mirrored_panels_check_roles_and_counts(self):
        left = ["PLUCKY LEXIE", LEXIE.body, "TALENTS 2/5", *LEXIE.talents, "MY PET"]
        right = ["YOUNG LEO", LEO.body, "TALENTS 5/5", *LEO.talents, "K10SK PET"]
        with patch("src.utils.pet_kiosk._lines", side_effect=[left, right]), \
                patch("src.utils.pet_kiosk._text", side_effect=["254 249 259 259 250", "320 250 260 260 250"]):
            self.assertEqual(read_kiosk(comparison()), [PAIR.owned, PAIR.donor])
        page = KioskPage((comparison()[:1023, :540],)*2)
        for index, value in ((-1, "MY PET"), (2, "TALENTS 4/5")):
            bad = right.copy()
            bad[index] = value
            with patch("src.utils.pet_kiosk._lines", side_effect=[left, bad]), \
                    patch("src.utils.pet_kiosk._text", return_value="254 249 259 259 250"):
                with self.assertRaises(ValueError):
                    page.read()

    def test_split_my_pet_label_requires_independent_confirmation(self):
        page = KioskPage((comparison()[76:1099, 211:751],))
        fields = ["PLUCKY LEXIE", LEXIE.body, "TALENTS 2/5", *LEXIE.talents, "MAY PET"]
        with patch("src.utils.pet_kiosk._lines", return_value=fields), \
                patch("src.utils.pet_kiosk._text", side_effect=["MAY PET", "MY PET", "254 249 259 259 250"]):
            with self.assertRaisesRegex(ValueError, "kiosk labels"):
                page.owned()
            self.assertEqual(page.owned(), PAIR.owned)

    def test_change_during_ocr_discards_old_pair_and_idle_read_is_not_repeated(self):
        panel = np.zeros((1023, 540, 3), np.uint8)
        page = KioskPage((panel, panel.copy()))
        reader, game = PageReader(), Mock()
        with patch("src.utils.pet_watch.visible_menu", return_value=page) as visible, \
                patch.object(page, "read", return_value=PAIR) as ocr:
            self.assertIsNone(reader.observe(game))
            self.assertIsNone(reader.observe(game))
            page.panels[1][10:20, 200:220] = 255
            self.assertIsNone(reader.observe(game))
            self.assertIsNone(reader.observe(game))
            panel[165:223, 12:100] = 255  # portrait animation
            self.assertEqual(reader.observe(game), PAIR)
            self.assertIsNone(reader.observe(game))
            self.assertEqual(ocr.call_count, 2)
            visible.return_value = None
            self.assertIsNone(reader.observe(game))
            self.assertIsNone(reader.last)

    def test_all_goals_and_flexible_jewel_are_considered(self):
        other = replace(EXAMPLE, body="Dapper Corgi", name="Other")
        fit = best_hatch(PAIR, [other, EXAMPLE])
        self.assertEqual((fit.goal, fit.verdict), (EXAMPLE.name, "Good hatch"))
        self.assertIn("Armor Breaker", fit.reason)
        self.assertEqual(best_hatch(PAIR, [other]).verdict, "Skip")
        self.assertIsNone(best_hatch(PAIR, []))

    def test_off_goal_and_low_or_uncertain_stats_are_flagged(self):
        for change, expected in [
            (dict(talents=(*LEO.talents[:-1], "Armor Piercer")), "Keep looking"),
            (dict(talents=LEXIE.talents), "Skip"),
            (dict(displayed_stats=(250,)*5), "Check stats"),
        ]:
            pair = replace(PAIR, donor=replace(PAIR.donor, **change))
            self.assertEqual(best_hatch(pair, [EXAMPLE]).verdict, expected)
        weak = Comparison(replace(PAIR.owned, displayed_stats=(100,)*5),
                          replace(PAIR.donor, displayed_stats=(300, 100, 100, 100, 100)))
        self.assertEqual(best_hatch(weak, [EXAMPLE]).verdict, "Keep looking")
