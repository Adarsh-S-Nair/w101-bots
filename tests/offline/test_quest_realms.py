"""Exercise the realm gate without sending input."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.automation import quest_realms as realms, questing_automation as quest


class Realms(unittest.TestCase):
    def setUp(self):
        self.page = np.zeros((1440, 3440, 3), np.uint8)
        self.game = Mock(area=(0, 0, 3440, 1440))
        self.game.frame.return_value = self.page

    def test_requires_exact_perfect_and_readable_name(self):
        for text in ("full", "normal", "crowded", "perfectly", ""):
            with patch.object(realms, "_read", side_effect=["wu", text]):
                self.assertIsNone(realms._row(self.page, 652))
        with patch.object(realms, "_read", side_effect=["wu", "perfect"]):
            self.assertEqual(realms._row(self.page, 652), "wu")

    def test_excludes_current_and_greyed_rows(self):
        self.page[640:662, 1460:1500] = 255
        self.page[704:726, 1460:1500] = 255
        with patch.object(realms, "_row", side_effect=["old", "new"]):
            self.assertEqual(list(realms._options(self.page, "old")), [("new", 716)])

    def test_keep_existing_perfect_realm_without_selection_or_cooldown(self):
        with patch.object(realms, "current", return_value="wu"), \
                patch.object(realms, "_page", return_value=(1, 2)), \
                patch.object(realms, "_current_row", side_effect=[None, 716]), \
                patch.object(realms, "_visit", side_effect=[1, 2]) as visit, \
                patch.object(realms, "_row", return_value="wu") as row, \
                patch.object(realms, "realm_open", return_value=False), \
                patch.object(realms, "_cooldown", side_effect=AssertionError("unnecessary switch")):
            realms.choose_realm(self.game, lambda _: True)
        self.assertEqual(visit.call_count, 2)
        self.assertEqual(row.call_count, 2)
        self.game.combat_click.assert_not_called()
        self.assertEqual(self.game.realms.call_count, 2)

    def test_current_population_must_be_stable_and_busy_realm_still_switches(self):
        with patch.object(realms, "current", return_value="wu"), \
                patch.object(realms, "_page", return_value=(1, 1)), \
                patch.object(realms, "_current_row", return_value=652), \
                patch.object(realms, "_row", side_effect=["wu", None, None]), \
                patch.object(realms, "_options", return_value=[("new", 720)]):
            with self.assertRaisesRegex(RuntimeError, "realm changed"):
                realms._find(self.game, "wu")
            self.assertEqual(realms._find(self.game, "wu"), ("new", 720))

    def test_yellow_countdown_on_disabled_button(self):
        self.page[1185:1229, 1195:1580] = 90
        self.assertFalse(realms._cooldown(self.page))
        self.page[1190:1210, 1350:1400] = (0, 255, 255)
        self.assertTrue(realms._cooldown(self.page))

    def test_no_available_realm_does_not_travel(self):
        with patch.object(realms, "_page", return_value=(1, 1)), patch.object(
                realms, "current", return_value="old"):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                realms.choose_realm(self.game, lambda frame: True)
        self.game.combat_click.assert_not_called()

    def test_empty_arrival_panel_waits_for_two_matching_names_without_reclicking(self):
        self.game.clock.return_value = 0
        with patch.object(realms, "_find", return_value=("new", 652)), \
                patch.object(realms, "_ready", return_value=True), \
                patch.object(realms, "realm_open", return_value=False), \
                patch.object(realms, "current", side_effect=["old", None, None, "new", None, "new"]):
            realms.choose_realm(self.game, lambda frame: True)
        self.assertEqual(self.game.combat_click.call_count, 2)
        self.assertEqual(self.game.realms.call_count, 3)

    def test_mismatched_arrival_never_restarts_switch(self):
        self.game.clock.return_value = 0
        with patch.object(realms, "_find", return_value=("new", 652)), patch.object(
                realms, "_ready", return_value=True), patch.object(
                realms, "current", side_effect=["old", "new", "wrong"]):
            with self.assertRaisesRegex(RuntimeError, "switch unverified"):
                realms.choose_realm(self.game, lambda frame: True)
        self.assertEqual(self.game.combat_click.call_count, 2)

    def test_route_stays_blocked_on_realm_error(self):
        with patch.object(quest, "_world", return_value=True), patch.object(
                quest, "choose_realm", side_effect=RuntimeError("changed")), patch.object(
                quest, "follow_quest") as follow:
            with self.assertRaisesRegex(RuntimeError, "changed"):
                quest.start_questing(self.game)
            follow.assert_not_called()
