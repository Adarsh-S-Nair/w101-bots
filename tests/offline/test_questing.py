"""Offline quest-page recognition and bounded input tests. No game required."""
from contextlib import contextmanager
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src.launcher_activity import parse_event
from src.utils import quest_reader as read


GOLD = (15, 237, 255)
BLUE = (180, 87, 24)


def screen():
    return np.zeros((1440, 3440, 3), np.uint8)


def book(kind, tracked=True, x=1410, y=275):
    image = screen()
    image[190:204, 2110:2240] = GOLD
    image[315:850, 999:1025] = BLUE
    image[y-18:y+19, x-190:x+190] = (0, 0, 105)
    if tracked:
        cv2.circle(image, (x-154, y+60), 24, BLUE, -1)
        cv2.circle(image, (x-154, y+60), 13, GOLD, -1)
    if kind == "finder":
        cv2.circle(image, (1406, 411), 47, (0, 150, 0), -1)
        image[373:431, 1396:1416] = GOLD
    if kind == "main":
        for edge in (x-230, x+230):
            points = []
            for i in range(10):
                radius = 29 if i % 2 == 0 else 14
                points.append((edge+radius*math.sin(i*math.pi/5), y-25-radius*math.cos(i*math.pi/5)))
            cv2.fillPoly(image, [np.array(points, np.int32)], GOLD)
    return image


class QuestVisionTests(unittest.TestCase):
    def test_gate_distance_recovers_three_faded_digits_only_on_agreement(self):
        frame = screen()
        frame[1206:1239, 1665:1775] = (80, 175, 205)
        cv2.putText(frame, "106", (1695, 1231), 0, .85, (75, 125, 130), 2)
        with patch.object(read, "heading", return_value=-12), \
                patch.object(read, "recognize", side_effect=["106", "106", "106", "108"]):
            self.assertEqual(read.distance(frame), 106)
            self.assertIsNone(read.distance(frame))

    def test_pond_and_bright_windows_do_not_open_journal(self):
        image = screen()
        image[190:204, 2110:2240] = GOLD
        image[360:690, 985:1055] = BLUE
        self.assertFalse(read.journal_open(image))

    def test_two_stars_required_in_any_slot_and_marker_is_independent(self):
        for x in (1410, 1990):
            for y in (275, 780):
                image = book("main", False, x, y)
                self.assertEqual(read.journal(image), read.Card("main", x, y, False))
                image[y-68:y+20, x+185:x+280] = 0
                self.assertIsNone(read.journal(image))
        self.assertIsNone(read.journal(screen()))
        self.assertIsNone(read.journal(book("other")))
        self.assertIsNone(read.journal(book("main")[:1080]))
        self.assertIsNone(read.journal(cv2.add(book("main"), book("main", True, 1990))))

    def test_finder_is_never_a_main_quest(self):
        image = book("finder")
        self.assertEqual(read.journal(image), read.Card("finder", 1410, 275, True))
        image[258:293, 1830:2150] = (0, 0, 105)
        self.assertIsNone(read.journal(image))

    def test_new_wizard_journal_without_world_filter(self):
        image = book("finder", False)
        image[180:220, 2060:2295] = 0
        self.assertIsNone(read.journal(image))
        for y in (375, 490, 603, 717, 829):
            cv2.circle(image, (1083, y), 9, GOLD, 3)
        for width in (3439, 3440):
            self.assertEqual(read.journal(image[:, :width]), read.Card("finder", 1410, 275, False))
        image[308:855, 985:1055] = 0
        self.assertFalse(read.journal_open(image))

    def test_arrow_at_every_heading(self):
        frame = screen()
        for angle in range(-180, 180):
            with self.subTest(angle=angle):
                actual = read.heading(hud(frame, angle))
                self.assertIsNotNone(actual)
                self.assertLess(abs((actual-angle+180) % 360-180), 3)

    def test_measured_arrow_and_caption(self):
        frame = screen()
        # Outline from the 3440 x 1440 screenshot with distance 16.
        arrow = [(1646, 1212), (1683, 1211), (1668, 1290), (1786, 1284),
                 (1751, 1209), (1785, 1205), (1712, 1179)]
        cv2.fillPoly(frame, [np.array(arrow, np.int32)], GOLD)
        cv2.putText(frame, "16", (1703, 1231), 0, .85, (0, 0, 0), 2)
        cv2.putText(frame, "Talk To Zeke", (1610, 1337), 0, .85, GOLD, 2)
        self.assertAlmostEqual(read.heading(frame), -4, delta=1)
        self.assertIsNone(read.heading(frame[:1280]))
        with patch.object(read, "recognize", side_effect=["Talk To Zeke", "16"]):
            self.assertEqual(read.objective(read.caption(frame)), "talktozeke")
            self.assertEqual(read.distance(frame), 16)
        frame[1160:1234, 1600:1830] = 0
        self.assertIsNone(read.heading(frame))
        frame[1180:1280, 1680:1760] = GOLD
        self.assertIsNone(read.heading(frame))

    def test_gold_ground_attached_to_arrow_tip(self):
        frame = screen()
        area = frame[1140:1310, 1560:1880]
        cv2.rectangle(area, (10, 76), (100, 96), (15, 180, 213), -1)
        vertices = [[271, 100], [240, 44], [134, 64], [127, 45],
                    [79, 89], [150, 129], [145, 104]]
        cv2.fillPoly(area, [np.array(vertices)], GOLD)
        self.assertIsNone(read._outline(read._yellow(area)))
        self.assertAlmostEqual(read.heading(frame), -103, delta=2)

    def test_two_digits_cannot_trigger_single_digit_arrival(self):
        with patch.object(read, "recognize", return_value="1"):
            self.assertIsNone(read.distance(hud(screen(), 0, 11)))

    def test_faded_single_digit_on_grass_requires_agreement(self):
        frame = hud(screen(), 0, 5)
        area = frame[1206:1239, 1665:1775]
        area[:] = (92, 190, 182)
        cv2.putText(area, "5", (46, 25), 0, .8, (57, 118, 113), 2)
        with patch.object(read, "heading", return_value=-8):
            with patch.object(read, "recognize", side_effect=["5", "5"]):
                self.assertEqual(read.distance(frame), 5)
            with patch.object(read, "recognize", side_effect=["5", "6"]):
                self.assertIsNone(read.distance(frame))

    def test_touching_digits_require_two_ocr_digits(self):
        frame = screen()
        frame[1206:1239, 1665:1775] = GOLD
        ink = frame[1206:1239, 1665:1775]
        ink[6:26, 39:54] = ink[6:26, 56:71] = ink[16:18, 54:56] = 0
        with patch.object(read, "recognize", return_value="48"):
            self.assertEqual(read.distance(frame), 48)
        with patch.object(read, "recognize", return_value="4"):
            self.assertIsNone(read.distance(frame))

    def test_carpet_does_not_change_objective(self):
        frame = screen()
        cv2.putText(frame, "Talk To Zeke", (1610, 1337), 0, .85, GOLD, 2)
        clean = read.caption(frame)
        self.assertGreater(cv2.countNonZero(clean), 150)
        cv2.putText(frame, "kr", (1170, 1337), 0, .85, GOLD, 2)
        self.assertTrue(read.same_caption(clean, read.caption(frame)))
        frame[1312:1349] = 0
        cv2.putText(frame, "Talk To Sybil", (1610, 1337), 0, .85, GOLD, 2)
        self.assertFalse(read.same_caption(clean, read.caption(frame)))

    def test_translucent_arrow_on_gold_trim(self):
        frame = screen()
        frame[1140:1310, 1560:1880] = (30, 37, 102)
        cv2.line(frame, (1560, 1180), (1879, 1320), (40, 170, 195), 20)
        arrow = [(1646, 1210), (1684, 1210), (1662, 1289), (1780, 1287),
                 (1752, 1209), (1790, 1208), (1716, 1179)]
        cv2.fillPoly(frame, [np.array(arrow, np.int32)], (39, 138, 199))
        cv2.putText(frame, "6", (1710, 1231), 0, .85, (20, 73, 105), 2)
        self.assertAlmostEqual(read.heading(frame), -2, delta=2)
        with patch.object(read, "recognize", return_value="6"):
            self.assertEqual(read.distance(frame), 6)

    def test_faint_arrow_across_bright_floor_tiles(self):
        image = screen()
        area = image[1140:1310, 1560:1880]
        area[:] = (98, 106, 130)
        cv2.fillPoly(area, [np.array([(70, 169), (240, 0), (319, 0), (319, 169)])], (153, 190, 205))
        self.assertIsNone(read.heading(image))
        arrow = [(84, 74), (121, 72), (111, 151), (229, 144),
                 (191, 68), (228, 66), (151, 39)]
        tint = np.zeros_like(area)
        cv2.fillPoly(tint, [np.array(arrow)], (0, 25, 25))
        area[:] = cv2.add(area, tint)
        self.assertAlmostEqual(read.heading(image), -5, delta=3)

    def test_faded_arrow_across_moving_carpet_stripes(self):
        image = screen()
        patch = image[1140:1310, 1560:1880]
        # Outline measured at 7 m. The gold stripe remains visible through
        # the translucent face and continues across the edge of the shaft.
        arrow = [(84, 79), (121, 74), (126, 155), (240, 138),
                 (188, 66), (223, 61), (142, 40)]
        face = np.zeros_like(patch)
        cv2.fillPoly(face, [np.array(arrow, np.int32)], (40, 235, 255))
        mask = face[:, :, 2] > 0
        for y in (60, 85, 100, 120, 136):
            with self.subTest(stripe=y):
                patch[:] = (26, 35, 105)
                cv2.line(patch, (0, y-35), (319, y+35), (40, 185, 215), 22)
                cv2.GaussianBlur(patch, (11, 11), 2.5, dst=patch)
                self.assertIsNone(read.heading(image))
                patch[mask] = cv2.addWeighted(patch, .5, face, .5, 0)[mask]
                self.assertAlmostEqual(read.heading(image), -11, delta=3)
                patch[:] = cv2.flip(patch, 1)
                self.assertAlmostEqual(read.heading(image), 11, delta=3)
                patch[:80] = 0
                self.assertIsNone(read.heading(image))

    def test_navigation_reports_arrival_and_surfaces_specific_failure(self):
        event = parse_event("[W101:ERROR:bot_framework:189] Custom module QuestingAutomation failed: "
                            "Quest route unverified")
        self.assertEqual((event.level, event.code), ("error", "quest.route_unknown"))
        self.assertEqual(parse_event("Quest movement policy=hud_live").code, "quest.learned")
        event = parse_event("Quest movement policy=hud_live version=abcde12345")
        self.assertEqual((event.code, event.title), ("quest.learned", "ML navigation abcde12345"))
        self.assertEqual(parse_event("Quest tracker could not confirm the original objective").code,
                         "quest.tracker_lost")
        self.assertEqual(parse_event("Quest movement test finished").code, "quest.navigation_end")
        self.assertEqual(parse_event("Quest movement remaining=62").code, "quest.distance")
        self.assertIsNone(parse_event("Quest movement remaining=62 samples=private"))

    def test_activity_without_raw_ocr(self):
        event = parse_event("[W101:ERROR:bot_framework:186] Custom module QuestingAutomation failed: "
                            "Quest arrow lost")
        self.assertEqual((event.level, event.code), ("error", "quest.arrow"))
        self.assertIn("direction", event.title)
        self.assertEqual(parse_event("Quest following arrow").code, "quest.follow")


def hud(frame, angle, distance=16):
    # A rotating arrow on a tilted plane with a stationary distance label.
    a = np.radians(angle)
    points = []
    for x, f in [(0, 100), (76, 24), (37, 24), (48, -120), (-48, -120), (-37, 24), (-76, 24)]:
        right = x*np.cos(a)+f*np.sin(a)
        ahead = f*np.cos(a)-x*np.sin(a)
        scale = 1/(1+.00155*ahead)
        points.append((round(1720+scale*right), round(1220-.47*scale*ahead)))
    frame[1140:1310, 1560:1880] = 0
    cv2.fillPoly(frame, [np.array(points, np.int32)], (45, 232, 255))
    text = str(distance)
    width = cv2.getTextSize(text, 0, .85, 2)[0][0]
    cv2.putText(frame, text, (1720-width//2, 1231), 0, .85, (0, 0, 0), 2)
    return frame


class FakeGame:
    area = (0, 0, 3440, 1440)

    def __init__(self, kind="main", tracked=True, helper=True):
        self.keys = []
        self.forward = False
        self.steering = []
        self.open = False
        self.now = 0
        self.kind, self.tracked, self.helper = kind, tracked, helper
        self.world = hud(screen(), 0)
        template = cv2.imread(str(Path(__file__).resolve().parents[2] / "assets/templates/game/spellbook.png"))
        h, w = template.shape[:2]
        self.world[1250:1250+h, 3260:3260+w] = template

    def frame(self):
        if self.open:
            return book(self.kind, self.tracked)
        if not self.helper:
            return self.world
        self.world[1316:1333, 1490:1900] = GOLD
        return self.world

    def clock(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds

    def tap(self, key):
        self.keys.append(key)
        self.open = not self.open

    def enable(self):
        self.keys.append("ctrl+t")
        self.helper = not self.helper
        hud(self.world, 0)

    @contextmanager
    def pressed(self, key):
        assert key == "w" and not self.forward
        self.forward = True
        self.keys.append(key)
        try:
            yield
        finally:
            self.forward = False

    def hold(self, key, seconds):
        if self.forward:
            self.steering.append(key)
        assert 0 < seconds <= .65
        self.wait(seconds)
        self.keys.append(key)

    def select(self, card):
        self.keys.append(card.kind)
        self.tracked = True


def talk_prompt():
    image = screen()
    image[1138:1302, 1400:2050] = (115, 170, 205)
    image[1213:1266, 1642:1694] = (209, 211, 213)
    for text, origin in (("Zeke", (1410, 1168)), ("X", (1655, 1240)), ("to Talk", (1845, 1250))):
        cv2.putText(image, text, origin, 0, .8, (0, 0, 0), 2)
    cv2.putText(image, "Talk To Zeke", (1610, 1086), 0, .85, GOLD, 2)
    image[950:959, 1656:1781] = (45, 160, 175)
    image[959:985, 1656:1781] = (45, 125, 150)
    cv2.putText(image, "4", (1710, 979), 0, .85, (30, 60, 85), 2)
    return image


def dialogue(text):
    image = screen()
    image[1110:1375, 1280:2400] = (115, 170, 205)
    image[1385:1434, 2128:2355] = (35, 24, 130)
    cv2.putText(image, "Zeke", (1300, 1160), 0, 1, (0, 0, 0), 3)
    cv2.putText(image, text, (1340, 1250), 0, 1, (0, 0, 0), 3)
    cv2.putText(image, "More", (2180, 1420), 0, 1, GOLD, 3)
    return image


class ConversationTests(unittest.TestCase):
    def setUp(self):
        from src.automation import questing_automation
        self.quest = questing_automation

    def test_prompt_raises_text_arrow_and_distance_together(self):
        frame = talk_prompt()
        self.assertTrue(read.prompt_open(frame))
        self.assertFalse(read.dialogue_open(frame))
        self.assertGreater(cv2.countNonZero(read.caption(frame)), 150)
        self.assertEqual(read.heading(frame), 0)
        with patch.object(read, "recognize", side_effect=["4", "Zeke", "to Talk", "X", "Zeke"]):
            self.assertEqual(read.distance(frame), 4)
            self.assertEqual(read.talk_target(frame, "talktozekeinthecommons"), "zeke")
            self.assertIsNone(read.talk_target(frame, "talktosybil"))

    def test_raised_arrow_over_dark_robe_needs_gold_contrast(self):
        frame = talk_prompt()
        view = frame[889:1059, 1560:1880]
        mask = hud(screen(), -22, 5)[1140:1310, 1560:1880, 2] > 0
        view[:] = (25, 42, 19)
        view[mask] = (35, 115, 102)
        self.assertAlmostEqual(read.heading(frame), -22, delta=2)
        self.assertIsNone(read._faded_heading(view))
        view[mask] = (106, 115, 102)
        self.assertIsNone(read._faded_heading(view, raised=True))

    def test_faint_bobbing_arrow_after_scroll_clears(self):
        frame = screen()
        view = frame[1140:1310, 1560:1880]
        for angle, shift in ((30, 4), (-52, -4), (0, 3), (88, 2), (-131, 0)):
            with self.subTest(angle=angle):
                view[:] = (81, 145, 99)
                mask = hud(screen(), angle, 5)[1140:1310, 1560:1880, 2] > 0
                view[np.roll(mask, shift, axis=0)] += np.array([0, 15, 26], np.uint8)
                self.assertAlmostEqual(read.heading(frame), angle, delta=4)
                view[:] = (81, 145, 99)
                cv2.line(view, (0, 166), (319, 4), (65, 174, 163), 68)
                self.assertIsNone(read.heading(frame, dim=True))

    def test_raised_faded_arrow_straddles_robe_and_grass(self):
        frame = talk_prompt()
        view = frame[889:1059, 1560:1880]
        for angle in (-24, 24, -40, 40):
            with self.subTest(angle=angle):
                view[:] = (81, 145, 99)
                view[:, 108:220] = (25, 42, 19)
                self.assertIsNone(read.heading(frame, dim=True))
                mask = hud(screen(), angle, 7)[1140:1310, 1560:1880, 2] > 0
                view[np.roll(mask, 5, axis=0)] += np.array([0, 68, 84], np.uint8)
                self.assertIsNone(read._faded_heading(view, raised=True))
                self.assertAlmostEqual(read.heading(frame, dim=True), angle, delta=3)
                self.assertAlmostEqual(read.heading(frame, raised=True), angle, delta=3)

    def test_raised_arrow_rotating_across_robe_at_interaction_range(self):
        frame = talk_prompt()
        view = frame[889:1059, 1560:1880]
        # Narrower side projection and taller wings than the normal HUD.
        for angle in (-105, -76, -60, -46, 46, 60, 76, 105):
            with self.subTest(angle=angle):
                view[:] = (79, 143, 105)
                view[:, 110:210] = (29, 55, 21)
                self.assertIsNone(read.heading(frame, dim=True))
                arrow = hud(screen(), angle, 5)[1140:1310, 1560:1880, 2]
                mask = cv2.warpAffine(arrow, np.float32([[.85, 0, 24], [0, 1.1, -8]]),
                                      (320, 170)) > 128
                view[mask] += np.array([0, 52, 75], np.uint8)
                self.assertAlmostEqual(read.heading(frame, dim=True), angle, delta=5)

    def test_peripheral_marker_needs_arrow_agreement_and_unique_badge(self):
        image = talk_prompt()
        image[889:1059, 1560:1880] = hud(screen(), -72, 5)[1140:1310, 1560:1880]
        label = np.zeros((30, 240), np.uint8)
        with patch.object(read, "_friendly_regions", return_value=[(-1100, 580, label)]) as regions:
            self.assertIsNone(read.peripheral_marker(image))
            for x in (740, 980, 2700):
                image[470:575, x-50:x+50] = (0, 0, 235)
                image[475:520, x-25:x+25] = GOLD
            self.assertEqual(read.peripheral_marker(image), -980)
            regions.return_value = [(860, 580, label)]
            self.assertIsNone(read.peripheral_marker(image))
            regions.return_value = [(-1100, 580, label), (-860, 580, label)]
            self.assertIsNone(read.peripheral_marker(image))

    def test_tan_path_is_not_a_conversation_or_interaction(self):
        frame = screen()
        frame[1100:1380, 1250:2420] = (115, 170, 205)
        self.assertFalse(read.dialogue_open(frame))
        self.assertFalse(read.prompt_open(frame))
        frame[1385:1434, 2128:2355] = (35, 24, 130)
        self.assertFalse(read.dialogue_open(frame))
        frame[1195:1290, 2100:2380] = 0
        self.assertFalse(read.prompt_open(frame))

    def test_talk_prompt_over_tan_path_starts_with_x_even_without_distance(self):
        game = FakeGame()
        frame = talk_prompt()
        # The sidewalk fills the space outside the small interaction scroll.
        frame[1100:1380, 2050:2420] = (115, 170, 205)
        frame[1100:1138, 1250:2050] = (115, 170, 205)
        frame[:, 3160:] = game.world[:, 3160:]
        self.assertTrue(read.prompt_open(frame))
        self.assertFalse(read.dialogue_open(frame))
        with patch.object(game, "frame", return_value=frame), \
                patch.object(read, "objective", return_value="talktozeke"), \
                patch.object(read, "recognize", side_effect=["Zeke", "to Talk", "X"] * 2), \
                patch.object(read, "distance", return_value=None), \
                patch.object(self.quest, "_conversation", side_effect=RuntimeError("F8")), \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["x"])

    def test_fast_dialogue_reuses_only_identical_labels(self):
        first, second = dialogue("First page"), dialogue("Second page")
        labels = {}
        with patch.object(read, "recognize", side_effect=["Zeke", "More", "Buy"]) as ocr:
            self.assertEqual(read.dialogue_action(first, "zeke", labels), "more")
            self.assertEqual(read.dialogue_action(second, None, labels), "more")
            self.assertEqual(ocr.call_count, 2)
            second[1395:1404, 2140:2147] = GOLD
            self.assertIsNone(read.dialogue_action(second, None, labels))
            self.assertEqual(ocr.call_count, 3)

    def test_recognized_button_and_speaker_required(self):
        frame = dialogue("First page")
        self.assertFalse(read.prompt_open(frame))
        self.assertTrue(read.dialogue_open(frame))
        with patch.object(read, "recognize", side_effect=["Zeke", "More", "Zeke", "Zeke", "Buy"]):
            self.assertEqual(read.dialogue_action(frame, "zeke"), "more")
            self.assertIsNone(read.dialogue_action(frame, "sybil"))
            self.assertIsNone(read.dialogue_action(frame))

    def test_back_and_more_allowed_but_multiple_choices_pause(self):
        frame = dialogue("First page")
        frame[1385:1434, 1530:1757] = frame[1385:1434, 2128:2355]
        with patch.object(read, "recognize", side_effect=["Zeke", "Back", "More", "Zeke", "Yes", "No"]):
            self.assertEqual(read.dialogue_action(frame), "more")
            self.assertIsNone(read.dialogue_action(frame))

    def test_close_approach_talk_and_advance_once_per_distinct_page(self):
        game = FakeGame()
        prompt, first, second = talk_prompt(), dialogue("First page"), dialogue("Second page")
        prompt[:, 3160:] = game.world[:, 3160:]
        world = game.frame()
        frames = [prompt]*2 + [first]*4 + [second]*2 + [world]*3
        with patch.object(game, "frame", side_effect=frames), \
                patch.object(read, "objective", return_value="talktozeke"), \
                patch.object(read, "talk_target", return_value="zeke"), \
                patch.object(read, "distance", return_value=4), \
                patch.object(read, "dialogue_action", return_value="more"):
            result = self.quest._follow_objective(game, read.caption(prompt), "talktozeke")
        self.assertEqual(result, "talked")
        self.assertEqual(game.keys, ["w", "x", " ", " "])

    def test_prompt_lost_after_approach_never_presses_x(self):
        game = FakeGame()
        with patch.object(read, "talk_target", return_value=None), \
                patch.object(read, "objective", return_value="talktozeke"), \
                patch.object(read, "distance", return_value=4), \
                self.assertRaisesRegex(RuntimeError, "talk unverified"):
            self.quest._talk(game, talk_prompt(), "talktozeke", "zeke")
        self.assertEqual(game.keys, ["w"])

    def test_resume_open_dialogue_and_stop_on_unchanged_page(self):
        game = FakeGame()
        with patch.object(game, "frame", return_value=dialogue("Already open")), \
                patch.object(read, "dialogue_action", return_value="more"), \
                self.assertRaisesRegex(RuntimeError, "dialogue unverified"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, [" "])

    def test_do_not_advance_a_choice_or_a_page_that_changed_during_ocr(self):
        game = FakeGame()
        first, second = dialogue("First page"), dialogue("Second page")
        with patch.object(game, "frame", side_effect=lambda: first if not game.now else second), \
                patch.object(read, "dialogue_action", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "dialogue unverified"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, [])
        with patch.object(game, "frame", side_effect=[first, first, second] + [second]*50), \
                patch.object(read, "dialogue_action", side_effect=["more"] + [None]*50), \
                self.assertRaisesRegex(RuntimeError, "dialogue unverified"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, [])


class QuestRunTests(unittest.TestCase):
    def setUp(self):
        from src.automation import questing_automation as quest
        self.quest = quest
        self.game = FakeGame()
        for name, value in (("objective", "talktozeke"), ("distance", 2)):
            mock = patch.object(read, name, return_value=value)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)

    def follow_until_arrival(self, game):
        with patch.object(self.quest, "_next_objective", side_effect=RuntimeError("F8")) as handoff, \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(handoff.call_args.args[-1], "arrived")

    def test_steers_to_current_objective_without_opening_book_or_interacting(self):
        game = self.game
        game.kind = "other"
        self.distance.side_effect = [16, 6, 3, 3]
        with patch.object(read, "heading", side_effect=[90, 4, -19, -7, 0, 0, 0, 0, 0]):
            self.follow_until_arrival(game)
        self.assertEqual(game.keys, ["d", "w", "a"])
        self.assertEqual(game.steering, ["a"])
        self.assertFalse(game.forward)
        self.objective.assert_called_once()

    def test_open_journal_closed_automatically(self):
        self.game.open = True
        self.follow_until_arrival(self.game)
        self.assertEqual(self.game.keys, ["q"])

    def test_missing_helper_selects_only_verified_card_and_enables_once(self):
        game = FakeGame("main", tracked=False, helper=False)
        game.world[1140:1310, 1560:1880] = 0
        self.follow_until_arrival(game)
        self.assertEqual(game.keys, ["q", "main", "q", "ctrl+t"])
        game = FakeGame("other", helper=False)
        game.world[1140:1310, 1560:1880] = 0
        with self.assertRaisesRegex(RuntimeError, "card unverified"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["q", "q"])

    def test_no_movement_if_caption_or_arrow_unreadable(self):
        self.objective.return_value = None
        with self.assertRaisesRegex(RuntimeError, "objective unreadable"):
            self.quest.follow_quest(self.game)
        self.objective.return_value = "talktozeke"
        self.game.world[1140:1310, 1560:1880] = 0
        with self.assertRaisesRegex(RuntimeError, "arrow lost"):
            self.quest.follow_quest(self.game)
        self.assertEqual(self.game.keys, [])

    def test_changed_objective_confirmed_before_resuming_walk(self):
        game = self.game
        self.distance.return_value = 16
        mask = read.caption(game.frame())
        self.objective.side_effect = lambda current: "talktozeke" if current is mask else "talktosybil"

        def caption(frame):
            if len(game.keys) == 2:
                raise RuntimeError("F8")
            return 255-mask if game.keys else mask

        with patch.object(read, "caption", side_effect=caption), self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["w", "w"])
        self.assertFalse(game.forward)
        self.assertGreaterEqual(game.now, .5)

    def test_spontaneous_dialogue_resumes_same_route_after_two_reads(self):
        game = self.game
        world = game.frame()
        caption = read.caption(world)
        page = dialogue("Welcome")
        with patch.object(self.quest, "_conversation"), patch.object(
                game, "frame", side_effect=[page, page, world, world]):
            reason = self.quest._follow_objective(game, caption, "talktozeke")
            self.assertEqual(reason, "interrupted")
            _, objective = self.quest._next_objective(game, caption, "talktozeke", reason)
            self.assertEqual(objective, "talktozeke")
        self.assertEqual(game.keys, [])

    def test_resume_open_dialogue_then_continue_past_two_minutes(self):
        game = self.game
        world, page, loading = game.frame(), dialogue("Welcome"), screen()
        self.distance.return_value = 10

        def capture():
            if not game.keys:
                return page
            walks = game.keys.count("w")
            if walks == 3:
                raise RuntimeError("F8")
            # Each new zone hides the HUD for 45 seconds.
            return loading if game.now < 45 * (walks + 1) else world

        with patch.object(game, "frame", side_effect=capture), \
                patch.object(read, "dialogue_action", return_value="more"), \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, [" ", "w", "w", "w"])
        self.assertGreater(game.now, 120)
        self.assertFalse(game.forward)

    def test_arrival_waits_for_late_prompt_without_restarting_journal(self):
        game = self.game
        old = game.frame()
        prompt = talk_prompt()
        prompt[:, 3160:] = old[:, 3160:]
        with patch.object(game, "frame", side_effect=lambda: old if game.now < 2 else prompt), \
                patch.object(read, "talk_target", side_effect=lambda f, _: "zeke" if f is prompt else None), \
                patch.object(self.quest, "_conversation", side_effect=RuntimeError("F8")), \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["x"])

    def test_no_next_step_stops_without_repeating_interaction(self):
        game = self.game
        prompt = talk_prompt()
        prompt[:, 3160:] = game.world[:, 3160:]
        with patch.object(game, "frame", return_value=prompt), \
                patch.object(read, "talk_target", return_value="zeke"), \
                patch.object(self.quest, "_conversation"), \
                self.assertRaisesRegex(RuntimeError, "handoff stalled"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["x"])
        self.assertGreaterEqual(game.now, 60)

    def test_loading_during_walk_releases_forward_then_resumes_same_objective(self):
        game = self.game
        world, loading = game.frame(), screen()
        self.distance.return_value = 16

        def capture():
            if len(game.keys) >= 2:
                raise RuntimeError("F8")
            if game.keys and game.now < 5:
                if game.now > .1:
                    self.assertFalse(game.forward)
                return loading
            return world

        with patch.object(game, "frame", side_effect=capture), self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["w", "w"])
        self.assertFalse(game.forward)
        self.assertGreaterEqual(game.now, 5)

    def test_chain_dialogues_across_loading_and_old_prompt_until_stopped(self):
        game = self.game
        start, lingering, destination = talk_prompt(), talk_prompt(), talk_prompt()
        for image in (start, lingering, destination):
            image[:, 3160:] = game.world[:, 3160:]
        for image in (lingering, destination):
            image[1061:1098, 1400:1600] = GOLD
        first, second, loading = dialogue("Welcome"), dialogue("Hello again"), screen()
        old = read.caption(start)
        self.objective.side_effect = lambda m: "talktozeke" if read.same_caption(old, m) else "talktoconnelly"
        self.distance.side_effect = lambda f: 10 if f is lingering else 2

        def capture():
            if game.keys.count(" ") == 2:
                raise RuntimeError("F8")
            if game.keys.count("x") == 2:
                return second
            if " " in game.keys:
                if game.now < 10:
                    return loading
                if game.now < 12:
                    return start
                return destination if "w" in game.keys else lingering
            return first if game.keys else start

        def target(image, objective):
            if image is start and objective == "talktozeke":
                return "zeke"
            if image is destination and objective == "talktoconnelly":
                return "connelly"

        with patch.object(game, "frame", side_effect=capture), \
                patch.object(read, "talk_target", side_effect=target), \
                patch.object(read, "dialogue_action", return_value="more"), \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest.follow_quest(game)
        self.assertEqual(game.keys, ["x", " ", "w", "x", " "])
        self.assertFalse(game.forward)

    def test_one_noisy_read_does_not_fail_or_retarget(self):
        self.objective.side_effect = ["talktozeke", "krtalktozeke"]
        mask = read.caption(self.game.frame())
        with patch.object(read, "caption", side_effect=[mask, mask, 255-mask, mask, mask]):
            self.follow_until_arrival(self.game)
        self.assertEqual(self.game.keys, [])

    def test_continuous_walking_steers_both_ways_and_releases_for_sharp_turn(self):
        caption = read.caption(self.game.frame())
        self.distance.return_value = 16
        with patch.object(read, "heading", side_effect=[15, 5, 0, 0, 0, 0, 0, -22, 0, 60]):
            self.quest._walk(self.game, caption, 20, 120)
        self.assertEqual(self.game.keys, ["w", "d", "a"])
        self.assertEqual(self.game.steering, ["d", "a"])
        self.assertFalse(self.game.forward)

    def test_release_forward_on_input_stop_and_on_arrow_loss(self):
        caption = read.caption(self.game.frame())
        with patch.object(self.game, "frame", side_effect=RuntimeError("F8")), \
                self.assertRaisesRegex(RuntimeError, "F8"):
            self.quest._walk(self.game, caption, 20, 120)
        self.assertFalse(self.game.forward)
        with patch.object(read, "heading", return_value=None):
            self.quest._walk(self.game, caption, 20, 120)
        self.assertFalse(self.game.forward)
        self.assertEqual(self.game.keys, ["w", "w"])

    def test_stalled_or_missing_distance_cannot_walk_forever(self):
        for value in (16, None):
            game = FakeGame()
            self.distance.return_value = value
            with self.assertRaisesRegex(RuntimeError, "stalled"):
                self.quest.follow_quest(game)
            self.assertLessEqual(len(game.keys), 4)

    def test_deadline_during_read_prevents_movement(self):
        with patch.object(self.game, "clock", side_effect=[0, 119, 121]), \
                self.assertRaisesRegex(RuntimeError, "time limit"):
            self.quest.follow_quest(self.game)
        self.assertEqual(self.game.keys, [])

    def test_stalled_heading_cannot_spin_forever(self):
        hud(self.game.world, -90)
        self.distance.return_value = 16
        with self.assertRaisesRegex(RuntimeError, "stalled"):
            self.quest.follow_quest(self.game)
        self.assertEqual(self.game.keys, ["a"]*6)
