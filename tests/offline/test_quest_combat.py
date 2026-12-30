"""Offline combat choices. All example spell and enemy values are synthetic."""
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.automation import questing_automation as quest
from src.launcher_activity import parse_event
from tests.offline.encounter_fixtures import SKELETAL_PIRATE, LOST_SOUL, catalog
from src.quest_combat import Attack, Enemy, choose_attack
from src.utils import combat_reader as reader
from tests.offline.test_questing import FakeGame, screen


class CombatChoices(unittest.TestCase):
    def setUp(self):
        self.reliable = Attack("Small hit", 1, 90, (65, 75, 85))
        self.big = Attack("Large hit", 1, 70, (105, 115, 125))
        self.enemy = Enemy("First", 55, 1)

    def test_finish_prefers_accuracy_to_overkill(self):
        move = choose_attack([self.big, self.reliable], 1, 500, [self.enemy])
        self.assertEqual((move.card, move.target), (1, 0))
        self.assertAlmostEqual(move.knockout, .9)
        self.assertAlmostEqual(move.expected_damage, 49.5)

    def test_replans_after_damage_and_counts_partial_rolls(self):
        hand = [self.reliable, self.big]
        self.assertEqual(choose_attack(hand, 1, 500, [Enemy("First", 85, 1)]).card, 1)
        move = choose_attack([self.reliable], 1, 500, [Enemy("First", 75, 1)])
        self.assertAlmostEqual(move.knockout, .6)
        self.assertEqual(choose_attack(hand, 1, 500, [self.enemy]).card, 0)

    def test_affordable_enemy_spell_changes_target_when_lethal(self):
        threat = Attack("Two pip hit", 2, 80, (120, 130))
        def target(pips, health):
            enemies = [self.enemy, Enemy("Second", 75, pips, (threat,))]
            return choose_attack([self.reliable], 1, health, enemies).target

        self.assertIsNone(self.enemy.threat)
        self.assertEqual(target(1, 100), 0)
        self.assertEqual(target(2, 100), 1)
        self.assertEqual(target(2, 500), 0)

    def test_skip_dead_unknown_disabled_and_unaffordable_slots(self):
        enemies = [Enemy("Gone", 0, 1), self.enemy]
        hand = [None, self.reliable, Attack("Free", 0, 100, (20,))]
        move = choose_attack(hand, 0, 500, enemies)
        self.assertEqual((move.card, move.target), (2, 1))
        self.assertIsNone(choose_attack(hand[:2], 0, 500, enemies))
        self.assertIsNone(choose_attack(hand, 1, 0, enemies))
        self.assertIsNone(choose_attack(hand, 1, 500, enemies[:1]))

    def test_when_nothing_can_finish_score_expected_damage_and_save_pips(self):
        enemy = Enemy("Healthy", 200, 1)
        hand = [self.reliable, self.big, Attack("Cheap", 0, 70, self.big.damage)]
        self.assertEqual(choose_attack(hand, 1, 500, [enemy]).card, 2)


def selection():
    frame = screen()
    for name, x, y in (("pass", 1279, 857), ("first_enemy", 145, 52), ("first_player", 2624, 1334)):
        icon = reader._icon(name)
        h, w = icon.shape[:2]
        frame[y:y+h, x:x+w] = icon
    frame[630:810, 1287:1401] = (30, 25, 105)
    frame[695:710, 1324:1364] = (0, 240, 245)
    frame[665:730, 1438:1500] = (210, 170, 50)
    frame[1394:1417, 2694:2717] = 250
    frame[3:26, 211:234] = 250
    return frame


def selected(frame):
    image = frame.copy()
    image[857:915, 1279:1462] = 0
    image[630:633, 1411:1527] = 255
    image[360:478, 1140:1310] = (205, 80, 255)
    return image


class CombatReaderTests(unittest.TestCase):
    def test_only_known_attacks_appear_in_activity(self):
        event = parse_event("Quest playing attack Frost Beetle hp=55 pips=1 enemy=Lost Soul")
        self.assertEqual(event.title, "Casting Frost Beetle on Lost Soul")
        self.assertEqual(event.detail, "55 HP · 1 enemy pip")
        self.assertIsNone(parse_event("Quest playing attack Unknown hp=55 pips=1"))

    def test_starter_hand_preserves_disabled_and_unknown_positions(self):
        frame = selection()
        titles = "Frost Beetle\nImp\nEpic\nMystery\nFireblade\nFire Cat"
        with patch.object(reader, "_text", side_effect=["Lost Soul", "55/55", "500/500"] + [titles]*6):
            turn = reader.read_turn(frame, expected=LOST_SOUL)
        self.assertEqual((turn.health, turn.pips, turn.enemy.health, turn.enemy.pips), (500, 1, 55, 1))
        self.assertEqual(turn.names[:4], ("Frost Beetle", "Imp", "Epic", None))
        self.assertEqual(turn.plan().card, 0)
        self.assertEqual(turn.centers[0], 1469)
        self.assertFalse(reader.choosing(selected(frame)))
        self.assertTrue(reader.same_card(frame, frame.copy(), 1469))
        changed = frame.copy()
        changed[665:730, 1438:1500] = 0
        self.assertFalse(reader.same_card(frame, changed, 1469))

    def test_parallel_hand_reads_preserve_votes_and_reject_changed_opponent(self):
        frame = selection()
        titles = "Frost Beetle\nImp\nEpic\nMystery\nFireblade\nFire Cat"
        with patch.object(reader, "opponent", side_effect=[LOST_SOUL, None]), \
                patch.object(reader, "_hp", return_value=(500, 500)), \
                patch.object(reader, "_text", return_value=titles) as pages, \
                quest.ThreadPoolExecutor(max_workers=4) as pool:
            turn = reader.read_turn(frame, expected=LOST_SOUL, pool=pool)
            self.assertEqual(turn.names[:4], ("Frost Beetle", "Imp", "Epic", None))
            self.assertIsNone(reader.read_turn(frame.copy(), previous=(frame, turn),
                                               expected=LOST_SOUL, pool=pool))
            self.assertEqual(pages.call_count, 6)

    def test_hover_covering_pass_requires_the_verified_art_and_both_badges(self):
        frame = selection()
        x = 1469
        enlarged = frame.copy()
        enlarged[857:915, 1279:1462] = 0
        self.assertFalse(reader.hovered_card(frame, enlarged, x))
        art = np.random.default_rng(1).integers(0, 255, (48, 68, 3), dtype=np.uint8)
        frame[672:720, x-34:x+34] = art
        self.assertFalse(reader.hovered_card(frame, enlarged, x))
        enlarged[630:736, x-75:x+75] = cv2.resize(art, (150, 106))
        self.assertFalse(reader.choosing(enlarged))
        self.assertTrue(reader.hovered_card(frame, enlarged, x))
        enlarged[:150, :440] = 0
        self.assertFalse(reader.hovered_card(frame, enlarged, x))

    def test_unknown_enemy_second_enemy_or_inconsistent_health_fail_closed(self):
        frame = selection()
        for name, hp in (("Lost Soul", "56/55"), ("Lost Soul", "5555"), ("Ghost", "55/55")):
            with patch.object(reader, "_text", side_effect=[name, hp]):
                self.assertIsNone(reader.opponent(frame, LOST_SOUL))
        icon = reader._icon("second_enemy")
        h, w = icon.shape[:2]
        frame[210:210+h, 150:150+w] = icon
        self.assertIsNone(reader.opponent(frame, LOST_SOUL))

    def test_target_requires_rim_highlight_and_instruction(self):
        frame = selected(selection())
        with patch.object(reader, "_text", return_value="highlighted players to select target."):
            self.assertTrue(reader.targeting(frame, 1469))
            self.assertFalse(reader.targeting(frame, 1594))
            frame[360:478, 1140:1310] = 0
            self.assertFalse(reader.targeting(frame, 1469))
        with patch.object(reader, "_text", return_value="to discard."):
            self.assertFalse(reader.targeting(selected(frame), 1469))

    def test_ocr_noise_requires_two_agreeing_reads(self):
        self.assertEqual(reader._name(["fr0stbeetle", "frostbeetie"]), "Frost Beetle")
        self.assertIsNone(reader._name(["firecat", "epic", "unknown"]))
        self.assertIsNone(reader._name(["firecat", "firecat", "imp", "imp"]))


class CombatRunTests(unittest.TestCase):
    def setUp(self):
        self.game = FakeGame()
        self.hand = selection()
        self.enemy = Enemy("Lost Soul", 55, 1)
        self.turn = reader.Turn(500, 1, self.enemy, reader.centers(self.hand),
                                ("Frost Beetle",) + (None,)*5, (True,) + (False,)*5)

    def test_pirate_turn_requires_solo_expected_name_and_maximum_even_after_damage(self):
        with patch.object(reader, "_text", side_effect=["Skeletal Pirate", "15/80", "500/500"]), \
                patch.object(reader, "hand", return_value=self.turn.names):
            turn = reader.read_turn(self.hand, expected=SKELETAL_PIRATE)
        self.assertEqual((turn.enemy.name, turn.enemy.health), ("Skeletal Pirate", 15))
        for name, hp in (("Lost Soul", "55/55"), ("Skeletal Pirate", "15/95"), ("Lost Soul", "55/80")):
            with patch.object(reader, "_text", side_effect=[name, hp]):
                self.assertIsNone(reader.opponent(self.hand, SKELETAL_PIRATE))

    def test_shortened_badge_needs_one_matching_full_name_over_the_first_ring(self):
        plate = np.zeros((35, 330), np.uint8)
        for labels, name, expected in (
                ([(1212, plate)], "SKELETAL PIRATE", True),
                ([(1212, plate)], "SKELETAL PIRATE KING", False),
                ([(1812, plate)], "SKELETAL PIRATE", False),
                ([(1212, plate), (1250, plate)], "SKELETAL PIRATE", False),
                ([], "SKELETAL PIRATE", False)):
            with patch.object(reader, "_nameplates", return_value=labels), \
                    patch.object(reader, "_hp", return_value=(30, 80)), \
                    patch.object(reader, "_text", side_effect=["SKELETAL PIR...", name]):
                self.assertEqual(bool(reader.opponent(self.hand, SKELETAL_PIRATE)), expected)

    def test_external_cursor_enters_game_at_guarded_neutral_point_before_click(self):
        game = Mock(area=(0, 0, 3440, 1440), window=7)
        gui, win = Mock(), Mock()
        win.GetCursorPos.return_value = (1597, -76)
        win.WindowFromPoint.return_value = 7
        with patch.dict("sys.modules", pyautogui=gui, win32gui=win):
            quest.QuestGame.combat_click(game, (1536, 1136), lambda _: True)
        self.assertEqual(game.move.call_args_list[0].args, ((1720, 310),))
        self.assertEqual(game.move.call_args_list[0].kwargs, {"seconds": 0})
        self.assertEqual(game.move.call_args_list[1].args, ((1536, 1136),))
        gui.click.assert_called_once_with(_pause=False)
        gui.reset_mock()
        win.WindowFromPoint.return_value = 99
        with patch.dict("sys.modules", pyautogui=gui, win32gui=win), self.assertRaises(RuntimeError):
            quest.QuestGame.combat_click(game, (1536, 1136), lambda _: True)
        gui.click.assert_not_called()

    def test_single_target_cast_only_once_and_wait_for_hand_to_clear(self):
        game = self.game
        target = selected(self.hand)

        def capture():
            if not game.keys:
                return self.hand
            if len(game.keys) == 1 or game.now < 3:
                return target
            return game.world

        def click(point, verify):
            self.assertTrue(verify(capture()))
            game.keys.append(point)

        game.frame = capture
        game.combat_click = click
        with patch.object(reader, "read_turn", return_value=self.turn), \
                patch.object(reader, "opponent", return_value=self.enemy), \
                patch.object(reader, "time_left", return_value=22), \
                patch.object(reader, "_text", return_value="select target"):
            quest._combat_turn(game, self.hand)
        self.assertEqual(game.keys, [(1469, 711), (1215, 414)])
        self.assertGreaterEqual(game.now, 3.5)

    def test_unreadable_changed_and_expiring_turns_never_click(self):
        for readings, seconds in (([None, None], 25), ([self.turn, None], 29), ([self.turn]*2, 3)):
            with patch.object(reader, "read_turn", side_effect=readings), \
                    patch.object(reader, "time_left", return_value=seconds), \
                    self.assertRaisesRegex(RuntimeError, "Quest combat"):
                quest._combat_turn(self.game, self.hand)
        self.assertEqual(self.game.keys, [])

    def test_deal_and_timer_retry_before_committing_one_attack(self):
        game = self.game
        target = selected(self.hand)
        game.frame = lambda: (self.hand, target, game.world)[len(game.keys)]
        game.combat_click = lambda point, verify: game.keys.append(point)
        dealing = replace(self.turn, names=("Imp",) + (None,)*5)
        with patch.object(reader, "read_turn", side_effect=[dealing, self.turn, self.turn, self.turn]), \
                patch.object(reader, "opponent", return_value=self.enemy), \
                patch.object(reader, "time_left", side_effect=[0, 22, 0, 20]), \
                patch.object(reader, "_text", return_value="select target"):
            quest._combat_turn(game, self.hand)
        self.assertEqual(game.keys, [(1469, 711), (1215, 414)])

    def test_timer_and_card_failures_are_bounded_and_never_click(self):
        for seconds, same, failure in ((0, True, "timer unreadable"), (5, True, "timer low"),
                                       (20, False, "card moved")):
            game = FakeGame()
            game.frame = lambda: self.hand
            game.combat_click = lambda point, verify: self.fail("unsafe click")
            with patch.object(reader, "read_turn", return_value=self.turn) as reads, \
                    patch.object(reader, "time_left", return_value=seconds), \
                    patch.object(reader, "same_card", return_value=same), \
                    self.assertRaisesRegex(RuntimeError, failure):
                quest._combat_turn(game, self.hand)
            self.assertLessEqual(reads.call_count, 6)
            self.assertIsNotNone(parse_event("Quest combat " + failure))

    def test_reuse_titles_only_on_identical_hand_and_always_recheck_enemy(self):
        changed = self.hand.copy()
        changed[650, 1468] ^= 255
        with patch.object(reader, "opponent", return_value=self.enemy) as enemy, \
                patch.object(reader, "_hp", return_value=(500, 500)), \
                patch.object(reader, "hand", return_value=self.turn.names) as titles:
            previous = (self.hand, self.turn)
            reader.read_turn(self.hand.copy(), previous=previous, expected=LOST_SOUL)
            titles.assert_not_called()
            reader.read_turn(changed, previous=previous, expected=LOST_SOUL)
            titles.assert_called_once()
            self.assertEqual(enemy.call_count, 2)

    def test_area_hit_after_dealing_does_not_click_a_target(self):
        game = self.game
        game.frame = lambda: self.hand if not game.keys else game.world
        game.combat_click = lambda point, verify: game.keys.append(point)
        turn = reader.Turn(500, 4, self.enemy, self.turn.centers,
                           ("Meteor Strike",) + (None,)*5, self.turn.enabled)
        with patch.object(reader, "read_turn", side_effect=[None, turn, turn]), \
                patch.object(reader, "time_left", return_value=22):
            quest._combat_turn(game, self.hand)
        self.assertEqual(game.keys, [(1469, 711)])

    def test_never_guess_target_or_reselect_if_highlight_missing(self):
        game = self.game
        game.frame = lambda: self.hand
        game.combat_click = lambda point, verify: game.keys.append(point)
        with patch.object(reader, "read_turn", return_value=self.turn), \
                patch.object(reader, "time_left", return_value=22), \
                self.assertRaisesRegex(RuntimeError, "target unverified"):
            quest._combat_turn(game, self.hand)
        self.assertEqual(game.keys, [(1469, 711)])

    def test_cached_setup_requires_a_readable_matching_card_count(self):
        game = self.game
        game.frame = lambda: self.hand
        game.battle = Mock(spells=quest.ATTACKS, mana=14, size=7, require_counter=True)
        with patch.object(reader, "read_turn", return_value=self.turn):
            for counts in (None, (4, 11)):
                with patch.object(reader, "counter", return_value=counts), \
                        self.assertRaisesRegex(RuntimeError, "unverified|deck changed"):
                    quest._combat_turn(game, self.hand)
        self.assertFalse(game.keys)

    def test_counter_retries_narrow_digits_without_guessing(self):
        with patch.object(reader, "_text", side_effect=["4of i1", "4of 11"]):
            self.assertEqual(reader.counter(self.hand, self.turn.centers), (4, 11))

    def test_sidewalk_approach_turns_then_releases_on_battle_or_lost_paving(self):
        game = self.game
        world = game.frame()
        with patch.object(quest.read, "travel_edge", side_effect=[920, 100]), \
                patch.object(game, "frame", side_effect=[world, self.hand]):
            self.assertTrue(quest._leave_road(game, world))
        self.assertEqual(game.keys, ["d", "w"])
        self.assertFalse(game.forward)
        game.keys.clear()
        with patch.object(quest.read, "travel_edge", side_effect=[-880, None]):
            quest._leave_road(game, world)
        self.assertEqual(game.keys, ["a"])
        with patch.object(quest.read, "travel_edge", return_value=0), \
                patch.object(quest.read, "sidewalk_underfoot", return_value=True):
            self.assertFalse(quest._leave_road(game, world))
        self.assertEqual(game.keys, ["a"])

    def test_visible_pavement_never_means_unbounded_forward_motion(self):
        with patch.object(quest.read, "travel_edge", return_value=0):
            quest._leave_road(self.game, self.game.frame())
        self.assertFalse(self.game.forward)
        self.assertEqual(self.game.keys, ["w"])
        self.assertLess(self.game.now, 2.1)

    def test_return_to_npc_handles_surprise_duel_and_moves_before_reading_helper(self):
        game = self.game
        world = game.frame()
        game.recent_battle = Mock()
        game.recent_battle.surprise.return_value = Mock(enemy=LOST_SOUL)
        observed = []
        with patch.object(game, "frame", side_effect=[self.hand, world, world, world, world]), \
                patch.object(quest, "_combat_turn", side_effect=lambda *_: observed.append("cast")), \
                patch.object(quest, "_return_to_side", side_effect=lambda *_: observed.append("exit") or True), \
                patch.object(quest.read, "objective", side_effect=lambda *_: observed.append("ocr") or "talktozeke"), \
                patch.object(reader, "world_health", return_value=415):
            _, new = quest._next_objective(game, None, "talktozeke", "loading")
        self.assertEqual(new, "talktozeke")
        self.assertEqual(observed, ["cast", "exit", "ocr", "ocr"])
        game.battle.observe.assert_called_once_with(415)
        self.assertEqual(game.recent_battle.exit_health, 415)

    def test_quest_continues_after_second_selection_and_ignores_other_objectives(self):
        catalog(self)
        game = self.game
        world = game.frame()
        for old, attempts in (("defeatlostsoulinunicornway0of2", 2), ("talktozeke", 0)):
            with patch.object(game, "frame", side_effect=[self.hand, self.hand, world, world]), \
                    patch.object(quest, "_combat_turn") as cast, \
                    patch.object(quest, "_return_to_side", return_value=False), \
                    patch.object(quest.read, "objective", return_value="talktoconnelly"):
                _, new = quest._next_objective(game, np.zeros((37, 1280), np.uint8), old, "loading")
            self.assertEqual(cast.call_count, attempts)
            self.assertEqual(new, "talktoconnelly")
