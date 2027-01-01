"""Rehearse the manual launch handoff without a game or any real input."""
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from src.automation import wizard_switch as switch
from src.wizard_profiles import EXPECTED_ENV, PROFILE_ENV, Profiles, Wizard


class SwitchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.fire = Wizard("Adam Raven", "Fire", 151)
        self.ice = Wizard("Adam Iceblade", "Ice", 3)
        self.profiles = Profiles()
        self.profiles.remember(self.fire)
        self.profiles.remember(self.ice)
        self.profiles.bind()
        self.game = Mock(area=(0, 0, 3440, 1440))

    def test_worker_requires_the_same_profile_and_storage(self):
        self.assertEqual(switch._target(self.fire.key), self.fire)
        for key in (EXPECTED_ENV, PROFILE_ENV):
            with patch.dict(os.environ, {key: self.ice.key}), self.assertRaises(RuntimeError):
                switch._target(self.fire.key)
        self.profiles.remember(self.ice, select=True)
        with self.assertRaises(RuntimeError):
            switch._target(self.fire.key)

    def test_match_requires_name_school_and_no_level_regression(self):
        for wizard in (None, self.ice, Wizard("Adam Raven", "Ice", 151),
                       Wizard("Adam Raven", "Fire", 15), Wizard("AdamRaven", "Fire", 151)):
            self.assertFalse(switch._match(wizard, self.fire))
        self.assertTrue(switch._match(Wizard("Adam Raven", "Fire", 152), self.fire))

    def run_switch(self, selection, readings):
        frame = object()
        self.book = Mock()
        with patch.object(switch, "_selection", side_effect=selection), \
                patch.object(switch, "_world", return_value=True), patch.object(switch, "_ready"), \
                patch.object(switch, "dismiss_crown_shop", return_value=None) as shop, \
                patch.object(switch.pve_reader, "book_open", return_value=False), \
                patch.object(switch, "detect_game", return_value=self.game.session), \
                patch.object(switch, "_identify", side_effect=[(w, frame) for w in readings]), \
                patch.object(switch, "_pick") as pick:
            self.pick = pick
            self.shop = shop
            switch._switch(self.game, self.fire, Mock(), self.book, already_playing=True)
        self.book.assert_called_once_with(frame, self.fire)

    def test_current_wizard_avoids_logout(self):
        self.run_switch([False], [self.fire])
        self.game.quit_to_selection.assert_not_called()
        self.pick.assert_not_called()
        self.assertEqual(self.shop.call_args.kwargs["polls"], 1)

    def test_wrong_wizard_returns_once_then_verifies_the_requested_wizard(self):
        self.run_switch([False, True], [self.ice, self.fire])
        self.game.quit_to_selection.assert_called_once_with()
        self.pick.assert_called_once_with(self.game, self.fire)
        self.assertEqual(self.shop.call_args.kwargs["polls"], 6)

    def test_book_waits_for_the_requested_screen_without_repeating_c(self):
        for opening in (True, False):
            self.game.reset_mock()
            frames = [object(), object()]
            self.game.frame.side_effect = frames
            with patch("src.launcher_exit._press") as press, \
                    patch.object(switch.pve_reader, "book_open", side_effect=[not opening, opening]), \
                    patch.object(switch, "_world", return_value=True):
                self.assertIs(switch.SwitchGame.book(self.game, opening=opening), frames[1])
                press.assert_called_once_with(self.game, "C")
                self.assertEqual(self.game.wait.call_count, 2)

    def test_book_close_requires_world(self):
        with patch("src.launcher_exit._press") as press, \
                patch.object(switch.pve_reader, "book_open", return_value=False), \
                patch.object(switch, "_world", return_value=False), self.assertRaises(RuntimeError):
            switch.SwitchGame.book(self.game)
        press.assert_called_once_with(self.game, "C")

    def test_wrong_wizard_after_play_never_retries_or_publishes_balances(self):
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            self.run_switch([True], [self.ice])
        self.game.quit_to_selection.assert_not_called()
        self.book.assert_not_called()

    def test_unreadable_world_does_not_send_a_key(self):
        with patch.object(switch, "_world", return_value=False), \
                patch.object(switch.pve_reader, "book_open", return_value=False), \
                self.assertRaises(RuntimeError):
            switch._identify(self.game)
        self.game.book.assert_not_called()

    def test_loading_at_handoff_waits_without_input_for_world_or_classroom(self):
        loading = np.zeros((1440, 3440, 3), dtype=np.uint8)
        for screen in ("world", "classroom"):
            with self.subTest(screen=screen):
                self.game.reset_mock()
                ready = loading.copy()
                self.game.frame.side_effect = [loading, loading, ready]
                with patch.object(switch, "_selection", side_effect=lambda f: f is ready and screen == "classroom"), \
                        patch.object(switch, "_world", side_effect=lambda f: f is ready and screen == "world"):
                    self.assertEqual(switch._await_entry(self.game), (screen == "classroom", True))
                self.assertEqual(self.game.wait.call_count, 2)
                self.game.book.assert_not_called()
                self.game.click.assert_not_called()
                self.game.quit_to_selection.assert_not_called()

    def test_loading_timeout_never_attempts_identity_or_input(self):
        with patch.object(switch, "time", Mock(monotonic=Mock(side_effect=[0, 0, 61]))), \
                patch.object(switch, "_selection", return_value=False), \
                patch.object(switch, "_world", return_value=False), \
                patch.object(switch.pve_reader, "book_open", return_value=False), \
                patch.object(switch.combat_reader, "choosing", return_value=False), \
                patch.object(switch.quest_reader, "dialogue_open", return_value=False), \
                patch.object(switch, "shop_header", return_value=(False, None)), \
                patch.object(switch, "_identify") as identify, \
                self.assertRaisesRegex(RuntimeError, "Timed out"):
            self.game.frame.return_value = np.zeros((1, 1, 3), dtype=np.uint8)
            switch._switch(self.game, self.fire, Mock(), Mock())
        identify.assert_not_called()
        self.game.book.assert_not_called()
        self.game.click.assert_not_called()

    def try_seats(self, page, change=False, another_page=False):
        # The frame is a small stand-in for the banner, including a second
        # read after hovering over Play. Click only if the guard accepts it.
        index = 0
        self.clicked = []

        def banner():
            return np.array([index], dtype=np.uint8)

        def click(point, guard):
            nonlocal index
            if point == switch.PLAY and change:
                index = 0
            if not guard(banner()):
                raise RuntimeError("Screen changed")
            self.clicked.append(point)
            if point in switch.SEATS or point == switch.NEXT:
                index += 1

        self.game.click.side_effect = click
        self.game.frame.side_effect = banner
        with patch.object(switch, "_selection", return_value=True), \
                patch.object(switch, "_next_page", return_value=another_page), \
                patch.object(switch, "_labels", return_value=("EXIT", "PLAY")), \
                patch.object(switch, "_text", side_effect=lambda text: text), \
                patch.object(switch, "_banner", side_effect=lambda f: (f, f)), \
                patch.object(switch, "_parse", side_effect=lambda fields, book: page.get(int(fields[0][0]))):
            switch._pick(self.game, self.fire)

    def test_find_by_banner_skips_wrong_school_and_empty_seats(self):
        self.try_seats({0: self.ice, 1: Wizard("Adam Raven", "Ice", 151), 3: self.fire})
        self.assertEqual(self.clicked, [*switch.SEATS[:3], switch.PLAY])

    def test_next_page_must_also_match_before_play(self):
        self.try_seats({0: self.ice, len(switch.SEATS)+1: self.fire}, another_page=True)
        self.assertEqual(self.clicked, [*switch.SEATS, switch.NEXT, switch.PLAY])

    def test_changed_banner_or_absent_wizard_never_plays(self):
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.try_seats({0: self.ice, 1: self.fire}, change=True)
        self.assertNotIn(switch.PLAY, self.clicked)
        with self.assertRaisesRegex(RuntimeError, "Could not find"):
            self.try_seats({0: self.ice})
        self.assertEqual(self.clicked, list(switch.SEATS))
