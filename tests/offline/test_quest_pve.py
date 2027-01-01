"""Solo PvE planning and reversible Starter Deck edits, without game input."""
from concurrent.futures import Future
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src import quest_pve as pve
from src.automation import quest_preparation as prep
from src.automation import questing_automation as quest
from src.launcher_activity import parse_event
from src.quest_combat import ATTACKS, Enemy
from src.utils import combat_reader, pve_reader as reader
from src.wizard_profiles import Wizard
from tests.offline.encounter_fixtures import LOST_SOUL, SKELETAL_PIRATE, catalog


DECK = pve.Deck(("Frost Beetle",)*3, tuple(i[0] for i in reader.ICONS))
STATS = pve.Stats(500, 15, accuracy=(5,)*8)
QUEST = "defeatlostsoulinunicornway0of2"
PIRATES = "defeatskeletalpirateinunicornway0of2"


class Plans(unittest.TestCase):
    def setUp(self):
        catalog(self)

    def test_exact_opening_and_disabled_item_cards(self):
        self.assertAlmostEqual(pve.draw_chance(11, 1), 7/11)
        self.assertAlmostEqual(pve.draw_chance(11, 4), 329/330)
        self.assertAlmostEqual(pve.opening(DECK, STATS, LOST_SOUL), .9306060606)
        for current in (DECK, DECK.disable([6])):
            plan = pve.plan(current, STATS, LOST_SOUL)
            self.assertTrue(plan.forecast.safe)
            self.assertEqual(plan.deck.trained, current.trained)
            self.assertIn("Heartbeat", plan.deck.items)
            self.assertEqual(len(plan.deck.names), 7)
            self.assertTrue(all(current.items[i] for i in plan.disabled))
            self.assertAlmostEqual(plan.after, .95)
            self.assertFalse(pve.plan(plan.deck, STATS, LOST_SOUL).disabled)
            report = pve.report(plan, STATS, LOST_SOUL)
            self.assertEqual(next(c["effect"] for c in report["cards"] if c["name"] == "Scarab"), "55–95")

    def test_turn_order_is_material_and_unsafe_decks_are_left_alone(self):
        enemy = Enemy("Test", 55, 1, (replace(ATTACKS["Imp"], accuracy=100),))
        weak = replace(STATS, health=1, accuracy=(30,)*8)
        p = pve.plan(DECK, weak, enemy)
        self.assertEqual((p.forecast.first, p.forecast.second), (1, 0))
        self.assertFalse(p.forecast.safe)
        self.assertFalse(p.disabled)
        self.assertFalse(pve.simulate(DECK, replace(STATS, mana=0), LOST_SOUL, trials=5).safe)
        self.assertFalse(pve.simulate(pve.Deck((), ("Heartbeat",)), STATS, LOST_SOUL, trials=5).safe)
        with self.assertRaises(ValueError):
            pve.simulate(DECK, STATS, Enemy("Unknown", 100, 2))

    def test_spending_and_refilling_with_multiple_rounds(self):
        enemy = replace(LOST_SOUL, health=120)
        stats = replace(STATS, accuracy=(30,)*8, resist=(100,)*8)
        deck = pve.Deck(("Frost Beetle",)*8, ())
        forecast = pve.simulate(deck, stats, enemy, trials=10)
        self.assertTrue(forecast.safe)
        self.assertEqual(forecast.rounds, 2)
        self.assertFalse(pve.simulate(deck, replace(stats, mana=1), enemy, trials=10).safe)
        self.assertFalse(pve.simulate(pve.Deck(("Frost Beetle",), ()), stats, enemy, trials=10).safe)
        # A three-pip spell needs two rounds of saving.
        self.assertEqual(pve.simulate(pve.Deck(("Sunbird",), ()), stats, LOST_SOUL, trials=10).rounds, 3)

    def test_tooltip_and_school_modifiers_drive_both_live_and_simulated_policy(self):
        stats = replace(STATS, damage=(0, 100) + (0,)*6)
        deck = replace(DECK, variants=(replace(ATTACKS["Imp"], accuracy=60),))
        spells = deck.spells(stats)
        self.assertEqual(spells["Frost Beetle"].damage[0], 130)
        self.assertEqual(spells["Imp"].accuracy, 65)
        turn = combat_reader.Turn(500, 1, LOST_SOUL, (1, 2, 3),
                                  ("Heartbeat", "Frost Beetle", "Imp"), (True,)*3)
        battle = prep.Battle(spells, 1, 11, "ice-test")
        self.assertEqual(turn.plan(battle).card, 1)
        battle.mana = 0
        self.assertIsNone(turn.plan(battle))
        self.assertLess(pve.opening(deck, stats, LOST_SOUL), pve.opening(DECK, stats, LOST_SOUL))

    def test_character_reads_only_the_pool_line_below_the_mana_icon(self):
        wizard = Wizard("Example", "Ice", 2)
        frame = np.full((1440, 3440, 3), 255, np.uint8)
        frame[527, 1431:1452] = 0  # bottom edge of the mana icon
        frame[542:565, 1192:1315] = 0
        frame[542:565, 1488:1573] = 0
        with patch.object(reader, "book_open", return_value=True), \
                patch.object(reader, "_parse", return_value=wizard), \
                patch.dict(reader.os.environ, {reader.EXPECTED_ENV: wizard.key}), \
                patch.object(reader, "recognize", side_effect=["531/531", "17/17"]) as ocr:
            self.assertEqual(reader.character(frame), (wizard, pve.Stats(531, 17)))
        for call, width in zip(ocr.call_args_list, (123, 85)):
            self.assertEqual(call.args[0].shape, (23*3+40, width*3+40))
            self.assertEqual(call.args[1], 7)

    def test_pool_rejects_impossible_or_incomplete_reads(self):
        mask = np.ones((23, 100), np.uint8)
        for text in ("47/17", "17/", "17/17/17", "0/0"):
            with patch.object(reader, "recognize", return_value=text), self.assertRaises(ValueError):
                reader._pool(mask)
        with self.assertRaises(ValueError):
            reader._pool(mask * 0)

    def test_reader_rejects_partial_numbers_and_red_art(self):
        patch_image = np.zeros((52, 52, 3), np.uint8)
        patch_image[12:42, 22:30, 2] = 240
        self.assertFalse(reader._crossed(patch_image))
        for i in range(52):
            patch_image[i, max(0, i-6):i+7, 2] = 220
            patch_image[i, max(0, 51-i-6):51-i+7, 2] = 220
        self.assertTrue(reader._crossed(patch_image))
        self.assertTrue(reader._crossed(np.roll(patch_image, (2, -2), axis=(0, 1))))
        patch_image[:, :, 2] = 230
        self.assertFalse(reader._crossed(patch_image))
        mask = np.zeros((1440, 3440), np.uint8)
        mask[550:570, 1730:1745] = mask[550:570, 1870:1885] = 255
        with patch.object(reader, "_text", return_value="22\n10"):
            self.assertEqual(reader._row(mask, 560, 250), (22, 0, 10, 0, 0, 0, 0, 0))
        with patch.object(reader, "_text", return_value="22"), self.assertRaises(ValueError):
            reader._row(mask, 560, 250)

    def test_heading_cache_requires_identical_mask(self):
        reader._label.cache_clear()
        self.addCleanup(reader._label.cache_clear)
        patch_image = np.full((40, 300, 3), 200, dtype=np.uint8)
        with patch.object(reader, "_text", side_effect=["STARTER DECK", "OTHER"]) as ocr:
            self.assertEqual(reader._heading(patch_image), "STARTER DECK")
            self.assertEqual(reader._heading(patch_image.copy()), "STARTER DECK")
            patch_image[:, :100] = 0
            self.assertEqual(reader._heading(patch_image), "OTHER")
            self.assertEqual(ocr.call_count, 2)

    def test_missing_and_conflicting_ocr_on_live_hand(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        patch = np.random.default_rng(0).integers(0, 255, (52, 52), dtype=np.uint8)
        frame[670:734, 1418:1482] = cv2.resize(patch, (64, 64))[:, :, None]
        images = {"Scarab": patch}
        self.assertEqual(combat_reader.identify(frame, [1450], [None], images), ("Scarab",))
        self.assertEqual(combat_reader.identify(frame, [1450], ["Imp"], images), (None,))
        images["Other"] = patch
        self.assertEqual(combat_reader.identify(frame, [1450], [None], images), (None,))

    def test_quest_progress_when_only_one_character_changes(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        previous = quest.read.caption(game.frame())
        current = QUEST.replace("0of", "1of")
        with patch.object(quest, "_return_to_side", return_value=False), \
                patch.object(quest.read, "same_caption", return_value=True), \
                patch.object(quest.read, "objective", return_value=current):
            self.assertEqual(quest._next_objective(game, previous, QUEST, "combat")[1], current)

    def test_forecast_event(self):
        event = parse_event("Quest forecast 7 cards first=1.0000 second=0.9940")
        self.assertIn("99.4%", event.detail)
        self.assertIn("7 cards", event.title)


class StreetNavigation(unittest.TestCase):
    def setUp(self):
        catalog(self)

    @staticmethod
    def patrol(name="SKELETAL PIRATE", x=1600):
        image = np.zeros((1440, 3440, 3), np.uint8)
        cv2.putText(image, name, (x, 250), 0, 1, (0, 255, 255), 2)
        cv2.putText(image, "RANK 1", (x+40, 275), 0, .7, (0, 255, 255), 2)
        return image

    def test_faded_yellow_rank_visible_before_takeoff(self):
        frame = self.patrol("LOST SOUL")
        frame[frame[:, :, 1] > 0] = (61, 186, 190)
        self.assertTrue(combat_reader.any_rank(frame))
        frame[256:] = 0
        self.assertFalse(combat_reader.any_rank(frame))

    def test_staggered_patrol_names_touching_inside_a_crowd(self):
        # Two baselines connected through a third overlapping name. The
        # last rank occupies too little of the group for a single label.
        frame = np.zeros((1440, 3440, 3), np.uint8)
        ink = (0, 190, 240)
        for x, y in ((2000, 390), (2170, 412)):
            for i in range(11):
                cv2.rectangle(frame, (x+19*i, y), (x+19*i+11, y+23), ink, -1)
        for i in range(4):
            cv2.rectangle(frame, (2080+i*15, 412), (2088+i*15, 445), ink, -1)
        for i in range(5):
            cv2.rectangle(frame, (2230+i*12, 448), (2236+i*12, 460), ink, -1)
        self.assertTrue(combat_reader.any_rank(frame))
        self.assertFalse(list(combat_reader._nameplates(frame)))
        frame[448:] = 0
        self.assertFalse(combat_reader.any_rank(frame))

    def test_touching_rank_still_blocks_crossing(self):
        image = self.patrol()
        # Two adjacent labels can connect the name to its subtitle.
        cv2.line(image, (1660, 247), (1660, 265), (0, 255, 255), 2)
        cv2.putText(image, "RANK 1", (1800, 275), 0, .7, (0, 255, 255), 2)
        labels = list(combat_reader.patrol_labels(image, wide=True))
        self.assertTrue(labels)
        self.assertLess(labels[0][2].shape[0], 32)
        image[255:] = 0
        cv2.rectangle(image, (1640, 256), (1750, 274), (0, 255, 255), -1)
        self.assertFalse(combat_reader.any_rank(image))

    def test_two_lobed_wisp_with_glow_is_not_a_rank(self):
        image = np.zeros((1440, 3440, 3), np.uint8)
        patch = image[334:392, 2564:2635]
        patch[:] = (130, 130, 250)
        patch[1:20, 10:27] = (0, 0, 250)
        patch[7:28, 42:61] = (0, 0, 250)
        patch[35:52, :43] = (0, 0, 250)
        self.assertFalse(combat_reader.any_rank(image))
        patch[patch[:, :, 0] > 0] = 0
        self.assertTrue(combat_reader.any_rank(image))

    def test_faded_stones_near_feet_preserve_distant_and_saturated_ranks(self):
        image = np.zeros((1440, 3440, 3), np.uint8)
        for y, color, expected in ((810, (87, 174, 217), False), (320, (87, 174, 217), True),
                                   (810, (0, 180, 240), True), (320, (72, 80, 188), False)):
            image.fill(0)
            for x in range(1400, 1510, 18):
                image[y:y+22, x:x+8] = color
                image[y+26:y+36, x:x+6] = color
            self.assertEqual(combat_reader.any_rank(image), expected)

    def test_ornaments_and_molding_are_not_subtitles(self):
        image = np.zeros((1440, 3440, 3), np.uint8)
        gold = (0, 200, 255)
        image[0:40, 1510:1535] = gold
        image[0:40, 1550:1690] = gold
        image[56:62, 1500:1700] = gold
        image[417:449, 1560:1572] = gold
        image[417:449, 1578:1592] = gold
        image[458:470, 1587:1596] = gold
        self.assertFalse(combat_reader.any_rank(image))
        image[458:470, 1560:1574] = gold
        self.assertTrue(combat_reader.any_rank(image))

    def test_red_name_and_elite_rank_joined_by_glow(self):
        # The red lettering and the smaller rank below the name merged
        # in the last approach frame before steering back into a fairy.
        image = np.zeros((1440, 3440, 3), np.uint8)
        patch = image[382:442, 1444:1624]
        for x in range(8, 173, 15):
            patch[1:27, x:x+12] = (0, 0, 250)
        for x in range(48, 166, 12):
            patch[32:51, x:x+9] = (0, 0, 250)
        patch[26:34, 60:72] = (81, 81, 230)
        labels = list(combat_reader.patrol_labels(image, wide=True))
        self.assertEqual(len(labels), 1)
        x, y, label = labels[0]
        self.assertAlmostEqual(x, 1534, delta=8)
        self.assertEqual(y, 383)
        self.assertLess(label.shape[0], 34)
        image[412:] = 0
        self.assertFalse(combat_reader.any_rank(image))

    def test_red_rank_blocks_street_but_a_red_name_alone_is_not_a_patrol(self):
        image = self.patrol("DARK FAIRY")
        image[:, :, 1] = 0
        self.assertTrue(combat_reader.any_rank(image))
        self.assertTrue(combat_reader.patrols(image))
        image[256:] = 0
        self.assertFalse(combat_reader.any_rank(image))

    def test_orange_patrol_still_requires_exact_name_and_rank(self):
        image = self.patrol(x=2330)
        image[:, :, 1] = np.minimum(image[:, :, 1], 165)
        tracker = combat_reader.StreetTracker(SKELETAL_PIRATE)
        with patch.object(combat_reader, "_text", return_value="SKELETAL PIRATE") as text:
            self.assertAlmostEqual(tracker.locate(image), 2465, delta=4)
            image[256:] = 0
            self.assertIsNone(tracker.locate(image))
            text.assert_called_once()

    def test_track_verified_pirate_between_reads_and_stop_at_lost_soul(self):
        tracker = combat_reader.StreetTracker(SKELETAL_PIRATE)
        with patch.object(combat_reader, "_text", return_value="SKELETAL PIRATE") as text:
            x = tracker.locate(self.patrol())
            self.assertAlmostEqual(x, 1735, delta=4)
            for i in range(1, 6):
                self.assertEqual(tracker.locate(self.patrol(x=1600+10*i), x), x+10*i)
            text.assert_called_once()
            self.assertEqual(tracker.locate(self.patrol(), x), x)
            self.assertEqual(text.call_count, 2)
        # This font makes the short label wide enough for either enemy.
        # A fresh read is required when its lettering no longer matches.
        with patch.object(combat_reader, "_text", return_value="LOST SOUL") as text:
            self.assertIsNone(tracker.locate(self.patrol("LOST SOUL"), x))
            self.assertTrue(tracker.blocked)
            text.assert_called_once()
        with patch.object(combat_reader, "_text", return_value="SKELETAL WARRIOR"):
            self.assertIsNone(tracker.locate(self.patrol("SKELETAL WARRIOR"), x))

    def test_pirate_hunt_waits_for_obstruction_then_steers_without_stopping_on_one_miss(self):
        from tests.offline.test_questing import FakeGame
        from tests.offline.test_quest_combat import selection
        game = FakeGame()
        game.battle = True
        road, hand = game.frame(), selection()
        game.frame = lambda: road if game.clock() < .85 else hand
        calls = []

        def locate(tracker, frame, previous=None):
            self.assertEqual(tracker.enemy.name, SKELETAL_PIRATE.name)
            calls.append(game.clock())
            tracker.blocked = len(calls) == 1
            if tracker.blocked:
                self.assertFalse(game.forward)
                return None
            if len(calls) == 2:
                self.assertFalse(game.keys)
                return 2400
            return None if len(calls) == 3 else 1700

        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(combat_reader.StreetTracker, "locate", locate), \
                patch.object(combat_reader.StreetTracker, "confirm", return_value=2400), \
                patch.object(quest.read, "road_edges", return_value=[]):
            self.assertEqual(quest._follow_objective(game, quest.read.caption(road), PIRATES), "loading")
        self.assertGreater(len(calls), 3)
        self.assertEqual(game.keys.count("w"), 1)
        self.assertEqual(game.steering, ["d"])
        self.assertFalse(game.forward)

    def test_centered_sidewalk_continues_past_distant_patrol_without_turning_into_street(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        game.battle = True
        road = game.frame()
        road[720:1090, :1400] = (65, 150, 100)
        road[720:1090, 1400:2040] = (145, 185, 218)
        road[720:1090, 2040:2130] = (45, 149, 200)
        self.assertLess(abs(quest._patrol_edge(road, False)), 160)
        self.assertIsNone(quest._patrol_edge(road, True))
        game.frame = lambda: road if game.clock() < .8 else np.zeros_like(road)

        def locate(tracker, frame, previous=None):
            tracker.blocked = True

        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(combat_reader.StreetTracker, "locate", locate), \
                patch.object(quest.read, "heading", return_value=19), \
                patch.object(quest.read, "distance", return_value=119):
            result = quest._follow_objective(game, quest.read.caption(road), PIRATES)
        self.assertEqual(result, "loading")
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        road[960:1090] = 0
        self.assertIsNone(quest._patrol_edge(road, False))

    def test_unpaved_edge_keeps_clearance_and_rejects_a_painted_line(self):
        frame = np.full((1440, 3440, 3), 100, np.uint8)
        frame[560:1080, 2400:2415] = (170, 110, 55)
        self.assertIsNone(quest.read.travel_edge(frame))
        frame[560:1080, 2400:] = (170, 110, 55)
        offset = quest.read.travel_edge(frame)
        self.assertTrue(350 < offset < 550)
        self.assertAlmostEqual(quest.read.travel_edge(frame[:, ::-1]), -offset, delta=12)
        frame[700:1080] = 100
        self.assertIsNone(quest.read.travel_edge(frame))

    def test_visible_side_guides_travel_before_any_obstruction(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(quest.read, "road_edges", return_value=[quest.read.Edge(1, 620)]), \
                patch.object(quest.read, "heading", return_value=-31), \
                patch.object(quest.read, "distance", return_value=21):
            quest._walk(game, quest.read.caption(game.frame()), 21, .6)
        self.assertIn("d", game.steering)
        self.assertNotIn("a", game.steering)

    def test_green_robe_cannot_be_the_grass_boundary(self):
        road = np.zeros((1440, 3440, 3), np.uint8)
        road[720:1090, 1260:1400] = (45, 149, 200)
        road[720:1090, 1400:2060] = (145, 185, 218)
        road[720:960, 1630:1810] = (65, 150, 100)
        self.assertIsNone(quest._patrol_edge(road, False))
        road[720:1090, 2060:2130] = (65, 150, 100)
        self.assertLess(abs(quest._patrol_edge(road, False)), 160)
        self.assertIsNone(quest._patrol_edge(road, True))

    def test_missing_arrow_only_turns_for_one_search_with_prepared_battle(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        game.battle = True
        with patch.object(combat_reader.StreetTracker, "locate", return_value=None), patch.object(
                quest.read, "heading", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Quest arrow lost"):
                quest._follow_objective(game, quest.read.caption(game.frame()), PIRATES)
        self.assertEqual(game.keys, ["d"]*6)

    def test_patrol_with_no_verified_path_stays_put_and_reports_reason(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        game.battle = True

        def locate(tracker, frame, previous=None):
            tracker.blocked = True

        with patch.object(combat_reader.StreetTracker, "locate", locate), \
                patch.object(quest.read, "sidewalk", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Quest patrol blocked"):
                quest._follow_objective(game, quest.read.caption(game.frame()), PIRATES)
        self.assertLess(game.clock(), 11)
        self.assertEqual(game.keys, [])
        self.assertEqual(parse_event("Quest patrol blocked").code, "quest.blocked")
        msg = "Custom module QuestingAutomation failed: Mouse moved or game took control of the cursor."
        self.assertEqual(parse_event(msg).code, "quest.pointer")

    def test_steer_toward_visible_edge_while_walking_past_unrelated_patrol(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        tracker = combat_reader.StreetTracker(SKELETAL_PIRATE)
        tracker.blocked = True
        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(combat_reader.StreetTracker, "locate", return_value=None), \
                patch.object(quest.read, "road_edges", return_value=[quest.read.Edge(-1, -620)]), \
                patch.object(quest.read, "distance", return_value=20):
            quest._walk(game, quest.read.caption(game.frame()), 20, .6, tracker=tracker)
        self.assertEqual(game.keys.count("w"), 1)
        self.assertIn("a", game.steering)
        self.assertNotIn("d", game.steering)
        self.assertFalse(game.forward)


    def test_mob_overrides_stale_marker_and_releases_forward_on_combat(self):
        from tests.offline.test_questing import FakeGame
        from tests.offline.test_quest_combat import selection
        game = FakeGame()
        game.battle = True
        world, hand = game.frame(), selection()
        game.frame = lambda: world if game.clock() < .18 else hand
        with patch.object(combat_reader.StreetTracker, "confirm", return_value=1587), \
                patch.object(combat_reader.StreetTracker, "locate", return_value=1587), \
                patch.object(quest.read, "distance", return_value=8) as distance:
            result = quest._follow_objective(game, quest.read.caption(world), QUEST)
        self.assertEqual(result, "loading")
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        distance.assert_not_called()

    @staticmethod
    def immediate(fn, *args):
        # Make the OCR result available on the next simulated frame.
        result = Future()
        result.set_result(fn(*args))
        return result

    def test_walk_into_moving_target_without_releasing_forward(self):
        from tests.offline.test_questing import FakeGame
        from tests.offline.test_quest_combat import selection
        game = FakeGame()
        game.battle = True
        world, hand = game.frame(), selection()
        game.frame = lambda: world if game.clock() < 2.6 else hand

        def locate(frame, previous=None):
            if game.clock() < 1.4:
                return None
            return 1950 if game.clock() < 1.9 else 1470

        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(combat_reader.StreetTracker, "confirm", return_value=1950), \
                patch.object(combat_reader.StreetTracker, "locate", side_effect=locate), \
                patch.object(quest.read, "distance", side_effect=lambda _: 35-int(10*game.clock())):
            result = quest._follow_objective(game, quest.read.caption(world), QUEST)
        self.assertEqual(result, "loading")
        self.assertEqual(game.keys.count("w"), 1)
        self.assertIn("a", game.steering)
        self.assertIn("d", game.steering)
        self.assertFalse(game.forward)

    def test_approach_releases_forward_on_missing_or_stale_nameplate(self):
        from tests.offline.test_questing import FakeGame
        for delay in (False, True):
            game = FakeGame()
            with patch.object(combat_reader.StreetTracker, "confirm", return_value=1720), \
                    patch.object(quest.ThreadPoolExecutor, "submit", return_value=Future()) as submit:
                if not delay:
                    submit.return_value.set_result(None)
                quest._approach_mob(game, quest.read.caption(game.frame()), 1720, 120, 0, combat_reader.StreetTracker(LOST_SOUL))
            self.assertEqual(game.keys, ["w"])
            self.assertFalse(game.forward)
            self.assertLess(game.clock(), .6 if delay else .3)

    def test_ordinary_walk_extends_only_while_making_progress(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        with patch.object(quest.ThreadPoolExecutor, "submit", side_effect=self.immediate), \
                patch.object(quest.read, "distance", side_effect=lambda _: 16-int(6*game.clock())):
            quest._walk(game, quest.read.caption(game.frame()), 16, 120)
        self.assertEqual(game.keys, ["w"])
        self.assertGreater(game.clock(), 1.5)
        self.assertLess(game.clock(), 2.3)
        self.assertFalse(game.forward)

    def test_sidewalk_requires_grass_paving_and_curb(self):
        image = np.zeros((1440, 3440, 3), np.uint8)
        image[:, :830] = (65, 150, 100)
        image[:, 830:1340] = (145, 185, 218)
        self.assertIsNone(quest.read.sidewalk(image))
        image[:, 1340:1430] = (45, 149, 200)
        self.assertLess(quest.read.sidewalk(image), 0)
        self.assertGreater(quest.read.sidewalk(image[:, ::-1]), 0)


class Game:
    area = (0, 0, 3440, 1440)

    def __init__(self):
        self.deck = DECK.disable([6])
        self.clicks = []
        self.menu = None

    def tap(self, key):
        self.menu = None if self.menu == key else key

    def frame(self):
        return self.deck if self.menu == "p" else self.menu

    def wait(self, seconds):
        pass

    def move(self, point, seconds):
        pass

    def combat_click(self, point, verify, *, deck=False):
        if not verify(self.frame()):
            raise RuntimeError("Changed")
        i = reader.COLUMNS.index(point[0])
        self.clicks.append(i)
        items = list(self.deck.items)
        items[i] = None if items[i] else DECK.items[i]
        self.deck = replace(self.deck, items=tuple(items))


class Preparation(unittest.TestCase):
    def setUp(self):
        catalog(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.game = Game()
        self.wizard = Wizard("Example", "Ice", 1)
        self.objective = QUEST
        for obj, name, method in (
            (prep, "data_folder", lambda: self.path),
            (reader, "character", lambda f: (self.wizard, STATS) if f == "c" else None),
            (reader, "starter", lambda f: f),
            (reader, "thumbnails", lambda *args: {}),
            (reader, "tooltip", lambda *args: None),
            (reader, "book_open", lambda f: f == "c"),
            (reader, "deck_open", lambda f: isinstance(f, pve.Deck)),
            (prep.quest_reader, "caption", lambda f: f),
            (prep.quest_reader, "objective", lambda f: self.objective),
        ):
            change = patch.object(obj, name, method)
            change.start()
            self.addCleanup(change.stop)

    def test_new_catalog_mob_flows_through_real_preparation(self):
        self.objective = "defeatcopperwispsintinmine0of3"
        battle = prep.prepare(self.game, self.objective)
        self.assertEqual(battle.model.key[1:], ("Copper Wisp", "Tin Mine", 87))
        report = prep.last_report(self.wizard.key)
        self.assertEqual([hit["name"] for hit in report["enemy"]], ["Spark", "Flash"])
        self.assertEqual(report["zone"], "Tin Mine")
        self.assertTrue(report["safe"])

    def test_partial_forecast_without_toggles_or_world_movement(self):
        self.objective = "defeathollowfairiesintinmine"
        with self.assertRaisesRegex(RuntimeError, "spells incomplete"):
            prep.prepare(self.game, self.objective)
        self.assertFalse(self.game.clicks)
        report = prep.last_report(self.wizard.key)
        self.assertFalse(report["safe"])
        self.assertEqual(report["unresolved"], ["Unmodeled Effect"])

    def test_prepare_pirate_with_distinct_model_and_forecast(self):
        self.objective = PIRATES
        with patch("src.enemy_model.lookup", return_value=None) as lookup:
            battle = prep.prepare(self.game, PIRATES)
            lookup.assert_called_once_with("Skeletal Pirate (Creature)")
        self.assertEqual((battle.enemy.name, battle.enemy.health), ("Skeletal Pirate", 80))
        self.assertEqual(battle.model.key[1:], ("Skeletal Pirate", "Unicorn Way", 80))
        report = prep.last_report(self.wizard.key)
        self.assertTrue(report["safe"])
        self.assertEqual((report["opponent"], report["enemyHP"]), ("Skeletal Pirate", 80))
        self.assertIsNone(self.game.menu)
        for message in ("Quest forecast 8 cards first=1.0000 second=0.9900",
                        "Quest playing attack Frost Beetle hp=80 pips=1"):
            self.assertIn("Skeletal Pirate", parse_event(message + " enemy=Skeletal Pirate").title)

    def test_require_known_unfinished_encounter_in_unicorn_way(self):
        self.assertEqual(prep.encounter("defeatskeletalpiratesinunicornway1of3").name, SKELETAL_PIRATE.name)
        self.assertEqual(prep.encounter("defeatskeletalpirateinunicornway").name, SKELETAL_PIRATE.name)
        for text in (None, "defeatskeletalpirateinotherzone0of2", "defeatskeletalpiratekinginunicornway",
                     "defeatskeletalpirateinunicornway2of2", "defeatskeletalpirate", "talktoskeletalpirate"):
            self.assertIsNone(prep.encounter(text))

    def test_prepares_each_fight_and_only_restores_our_changes(self):
        original = self.game.deck
        self.game.battle = prep.prepare(self.game, QUEST)
        self.assertEqual(self.game.battle.size, 7)
        self.assertIsNone(self.game.menu)
        self.assertEqual(len(self.game.clicks), 3)
        self.assertIsNone(prep.last_report("fire-other"))
        self.assertEqual(prep.last_report(self.wizard.key)["size"], 7)
        self.objective = QUEST.replace("0of", "1of")
        self.game.battle = prep.prepare(self.game, self.objective)
        self.assertEqual(len(self.game.clicks), 3)
        self.objective = "talktoexample"
        prep.prepare(self.game, self.objective)
        self.assertNotIn(6, self.game.clicks)
        self.assertEqual(self.game.deck, original)
        self.assertFalse((self.path / "quest_toggles.json").exists())

    def test_unplanned_pull_requires_a_known_solo_opponent_then_resumes_hunt(self):
        self.objective = PIRATES
        hunt = prep.prepare(self.game, PIRATES)
        with patch.object(combat_reader, "choosing", return_value=True), \
                patch.object(combat_reader, "opponent_name", return_value="lostsoul") as name, \
                patch.object(combat_reader, "world_health", return_value=450), \
                patch.object(combat_reader, "opponent", return_value=None) as solo:
            self.assertIsNone(prep.intercept(hunt, None))
            solo.return_value = LOST_SOUL
            name.return_value = "lostsou"
            self.assertIsNone(prep.intercept(hunt, None))
            name.return_value = "lostsoul"
            incidental = prep.intercept(hunt, None)
            self.assertEqual(incidental.enemy.name, "Lost Soul")
            self.assertTrue(incidental.require_counter)
            self.assertIsNone(prep.intercept(incidental, None))
            hunt.model.rounds = 1
            self.assertIsNone(prep.intercept(hunt, None))
        self.game.battle = self.game.recent_battle = incidental
        incidental.exit_health = 390
        with patch.object(self.game, "tap", side_effect=AssertionError("opened book after pull")):
            resumed = prep.prepare(self.game, PIRATES)
        self.assertEqual(resumed.enemy.name, "Skeletal Pirate")
        self.assertIsNone(resumed.intended)
        self.assertEqual(resumed.model.stats.health, 390)

    def test_waypoint_before_first_cast_does_not_reopen_book(self):
        self.game.battle = prep.prepare(self.game, QUEST)
        with patch.object(self.game, "tap", side_effect=AssertionError("opened book on waypoint")):
            continued = prep.prepare(self.game, QUEST)
        self.assertTrue(continued.require_counter)
        self.assertIs(continued.model, self.game.battle.model)
        self.assertFalse(continued.matches(SKELETAL_PIRATE))

    def test_repeat_reuses_verified_deck_but_replans_with_remaining_resources(self):
        battle = prep.prepare(self.game, QUEST)
        self.game.recent_battle = self.game.battle = battle
        battle.mana -= 1
        battle.exit_health = 415
        self.objective = QUEST.replace("0of", "1of")
        with patch.object(self.game, "tap", side_effect=AssertionError("opened book")):
            next_battle = prep.prepare(self.game, self.objective)
        self.assertIsNot(next_battle.model, battle.model)
        self.assertIs(next_battle.images, battle.images)
        report = prep.last_report(self.wizard.key)
        self.assertEqual((report["hp"], report["mana"], report["size"]), (415, 14, 7))
        self.assertTrue(report["disabled"])
        self.assertIsNone(next_battle.exit_health)
        self.assertIsNone(self.game.recent_battle)

    def test_repeat_rejects_unknown_health_new_level_different_enemy_or_stale_scan(self):
        battle = prep.prepare(self.game, QUEST)
        path = self.path / "quest_toggles.json"
        for changed, enemy in ((battle, LOST_SOUL), (replace(battle, exit_health=531), LOST_SOUL),
                               (replace(battle, exit_health=480), SKELETAL_PIRATE),
                               (replace(battle, exit_health=480, verified_at=-200), LOST_SOUL)):
            self.assertIsNone(prep._repeat(path, changed, enemy))

    def test_defer_restore_until_npc_and_keep_recovery_journal(self):
        original = self.game.deck
        self.game.recent_battle = self.game.battle = prep.prepare(self.game, QUEST)
        self.objective = "talktoexample"
        with patch.object(self.game, "tap", side_effect=AssertionError("opened book in street")):
            self.game.battle = prep.prepare(self.game, self.objective)
        self.assertIsNotNone(self.game.recent_battle)
        self.assertTrue((self.path / "quest_toggles.json").exists())
        self.assertNotEqual(self.game.deck, original)
        prep.prepare(self.game, self.objective, at_npc=True)
        self.assertIsNone(self.game.recent_battle)
        self.assertEqual(self.game.deck, original)
        self.assertFalse((self.path / "quest_toggles.json").exists())

    def test_reset_after_third_toggle_resumes_with_a_single_sweep(self):
        self.game.deck = DECK
        path = self.path / "quest_toggles.json"
        prep._save(path, dict(wizard=self.wizard.key, original=asdict(DECK), slots=[6, 3, 0]))
        with patch.object(self.game, "move") as move:
            result = prep.prepare(self.game, QUEST)
            self.assertEqual(result.size, 7)
            self.assertEqual(self.game.clicks, [6, 4, 3, 0])
            self.assertTrue(all(call.args[0][1] >= 1080 for call in move.call_args_list))

    def test_delayed_display_is_polled_without_a_second_click(self):
        self.game.menu = "p"
        before = self.game.deck
        after = before.disable([4])
        with patch.object(self.game, "frame", side_effect=[before, before, None, after]):
            self.assertTrue(prep._toggle(self.game, before, after, 4))
        self.assertEqual(self.game.clicks, [4])

    def test_missed_click_replans_and_only_restores_confirmed_changes(self):
        initial = self.game.deck
        click = self.game.combat_click

        def miss_second(point, verify, *, deck):
            if len(self.game.clicks) == 1:
                self.game.clicks.append(reader.COLUMNS.index(point[0]))
                return
            click(point, verify, deck=deck)

        with patch.object(self.game, "combat_click", side_effect=miss_second):
            result = prep.prepare(self.game, QUEST)
        self.assertEqual(self.game.clicks, [4, 3])
        self.assertEqual(result.size, len(initial.names)-1)
        self.assertIn("Fire Cat", result.spells)
        self.assertNotIn("Blood Bat", result.spells)
        self.objective = "talktoexample"
        prep.prepare(self.game, self.objective)
        self.assertEqual(self.game.clicks, [4, 3, 4])
        self.assertEqual(self.game.deck, initial)

    def test_unrelated_change_stops_instead_of_accepting_a_missed_click(self):
        self.game.menu = "p"
        before = self.game.deck
        with patch.object(self.game, "frame", side_effect=[before, before.disable([3, 4])]), \
                self.assertRaisesRegex(RuntimeError, "deck changed"):
            prep._toggle(self.game, before, before.disable([4]), 4)
        self.assertEqual(self.game.clicks, [4])

    def test_wrong_profile_and_unexpected_edit_block_recovery(self):
        prep.prepare(self.game, QUEST)
        self.objective = "talktoexample"
        original = self.wizard
        self.wizard = Wizard("Other", "Ice", 1)
        with self.assertRaisesRegex(RuntimeError, "deck changed"):
            prep.prepare(self.game, self.objective)
        self.wizard = original
        self.game.menu = None
        self.game.deck = self.game.deck.disable([1])
        with self.assertRaisesRegex(RuntimeError, "deck changed"):
            prep.prepare(self.game, self.objective)
        self.assertEqual(len(self.game.clicks), 3)

    def test_interrupted_click_recovery_never_enables_ignored_slots(self):
        self.game.menu = "p"
        path = self.path / "pending.json"
        original = self.game.deck
        with patch.object(self.game, "combat_click", side_effect=RuntimeError("stop")):
            with self.assertRaisesRegex(RuntimeError, "stop"):
                prep._apply(self.game, path, self.wizard.key, original, (3, 4))
        prep._recover(self.game, path, self.wizard.key, original, True)
        self.assertFalse(self.game.clicks)
        self.assertFalse(path.exists())

    def test_unsupported_defeat_objective_stops_before_walking(self):
        self.objective = "defeatanunknownboss"
        with patch.object(quest, "_start"), patch.object(quest, "_world", return_value=True), \
                patch.object(quest.read, "dialogue_open", return_value=False), \
                patch.object(quest, "_follow_objective") as walk, \
                self.assertRaisesRegex(RuntimeError, "enemy unsupported"):
            quest.follow_quest(self.game)
        walk.assert_not_called()
