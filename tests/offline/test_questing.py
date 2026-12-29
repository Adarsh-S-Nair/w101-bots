"""Offline quest-page recognition and bounded input tests. No game required."""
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

    def test_hud_requires_separate_objective_and_forward_arrow(self):
        frame = screen()
        frame[1318:1332, 1470:1940] = GOLD
        self.assertTrue(read.tracker(frame))
        self.assertFalse(read.facing_forward(frame))
        frame[1180:1280, 1680:1760] = GOLD
        self.assertTrue(read.facing_forward(frame))
        frame[1180:1270, 1640:1680] = GOLD
        self.assertFalse(read.facing_forward(frame))
        with patch.object(read, "recognize", return_value="Talk To Merle Ambrose in The Commons"):
            self.assertTrue(read.ambrose_target(frame))
        with patch.object(read, "recognize", return_value="Talk To Zeke in The Commons"):
            self.assertFalse(read.ambrose_target(frame))

    def test_dialogue_needs_speaker_and_recognized_action(self):
        frame = screen()
        with patch.object(read, "_read", side_effect=["accept", "other wizard unicornway"]):
            self.assertIsNone(read.dialogue(frame))
        with patch.object(read, "_read", side_effect=["merleambrose", "unicornway"]):
            self.assertIsNone(read.dialogue(frame))
        with patch.object(read, "_read", side_effect=["merleambroseaccept", "unicornway"]):
            self.assertEqual(read.dialogue(frame), ("accept", True))

    def test_failures_have_actionable_activity_without_raw_ocr(self):
        event = parse_event("[W101:ERROR:bot_framework:186] Custom module QuestingAutomation failed: "
                            "Quest dialogue unverified")
        self.assertEqual((event.level, event.code), ("error", "quest.dialogue_unknown"))


class FakeGame:
    area = (0, 0, 3440, 1440)

    def __init__(self, kind, tracked=True, helper=True):
        self.keys = []
        self.open = self.talking = False
        self.kind, self.tracked, self.helper = kind, tracked, helper
        self.world = screen()
        template = cv2.imread(str(Path(__file__).resolve().parents[2] / "assets/templates/game/spellbook.png"))
        h, w = template.shape[:2]
        self.world[1250:1250+h, 3260:3260+w] = template

    def frame(self):
        if self.open:
            return book(self.kind, self.tracked)
        self.world[1316:1333, 1490:1900] = GOLD if self.helper else 0
        return self.world

    def wait(self, seconds):
        pass

    def tap(self, key):
        self.keys.append(key)
        if key == "q":
            self.open = not self.open
        if key == "x":
            self.talking = True
        if key == " ":
            self.kind = "main"

    def enable(self):
        self.keys.append("ctrl+t")
        self.helper = not self.helper

    def hold(self, key, seconds):
        self.keys.append(key)

    def select(self, card):
        self.keys.append(card.kind)
        self.tracked = True


class QuestRunTests(unittest.TestCase):
    def setUp(self):
        from src.automation import questing_automation as quest
        self.quest = quest

    def test_tracked_story_does_not_move_or_toggle_the_helper(self):
        game = FakeGame("main")
        self.quest.first_quest(game)
        self.assertEqual(game.keys, ["q", "q"])

    def test_untracked_story_enables_helper_once_and_selects_main_card(self):
        game = FakeGame("main", tracked=False, helper=False)
        self.quest.first_quest(game)
        self.assertEqual(game.keys, ["q", "q", "ctrl+t", "q", "main", "q"])

    def test_unrecognized_card_or_wrong_target_never_moves(self):
        game = FakeGame("other")
        with self.assertRaisesRegex(RuntimeError, "card unverified"):
            self.quest.first_quest(game)
        self.assertEqual(game.keys, ["q", "q"])
        game = FakeGame("finder")
        with patch.object(read, "ambrose_target", return_value=False), self.assertRaisesRegex(
                RuntimeError, "destination unverified"):
            self.quest.first_quest(game)
        self.assertEqual(game.keys, ["q", "q"])

    def test_first_quest_ends_only_after_the_starred_card_is_verified(self):
        game = FakeGame("finder")
        with patch.object(read, "ambrose_target", side_effect=lambda frame: game.kind == "finder"), \
                patch.object(read, "prompt", side_effect=[False, True, True]), \
                patch.object(read, "facing_forward", return_value=True), \
                patch.object(read, "chamber", return_value=True), \
                patch.object(read, "dialogue", return_value=("accept", True)):
            self.quest.first_quest(game)
        self.assertEqual(game.keys, ["q", "q", "w", "x", " ", "q", "q"])

    def test_unknown_offer_and_stuck_dialogue_are_never_replayed(self):
        game = FakeGame("finder")
        with patch.object(read, "ambrose_target", return_value=True), \
                patch.object(read, "dialogue", return_value=("accept", False)), \
                self.assertRaisesRegex(RuntimeError, "offer unverified"):
            self.quest._conversation(game)
        self.assertEqual(game.keys, [])
        with patch.object(read, "ambrose_target", return_value=True), \
                patch.object(read, "dialogue", return_value=("next", False)), \
                self.assertRaisesRegex(RuntimeError, "dialogue unverified"):
            self.quest._conversation(game)
        self.assertEqual(game.keys, [" "])
