"""Verify the stuck-circle travel path without accessing the desktop."""
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from src.utils import garden_reentry as travel


class ReentryTests(unittest.TestCase):
    def test_hud_distinguishes_house_cooldown_and_ready(self):
        frame = np.zeros((360, 640, 3), np.uint8)

        def place(name, x, y, brightness=1):
            icon = travel._icon(name, 1)
            h, w = icon.shape[:2]
            frame[y:y+h, x:x+w] = icon*brightness

        self.assertEqual(travel.travel_state(frame), "loading")
        place("spellbook", 530, 240)
        place("go_home", 350, 275, .45)
        self.assertEqual(travel.travel_state(frame), "cooldown")
        place("go_home", 350, 275)
        self.assertEqual(travel.travel_state(frame), "ready")
        place("place_object", 490, 60)
        self.assertEqual(travel.travel_state(frame), "house")

    def setUp(self):
        self.keys, self.wait, self.view = Mock(), Mock(), Mock()
        inputs = patch.dict("sys.modules", pyautogui=self.keys)
        inputs.start()
        self.addCleanup(inputs.stop)
        for name in ("_state", "_walk", "time"):
            stub = patch.object(travel, name)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)
        self.time.monotonic.side_effect = range(1000)

    def run_route(self):
        travel.reenter_farm(self.view, self.wait, Mock())

    def test_waits_for_both_trips_and_cooldown_before_walking(self):
        self._state.side_effect = ["house"]*2 + ["loading"] + ["cooldown"]*3 + [
            "ready", "ready", "loading", "house", "house"]
        self.run_route()
        self.wait.assert_any_call(30)
        self.assertEqual(self.keys.method_calls, [call.press("end", _pause=False),
                                                  call.press("home", _pause=False)])
        self._walk.assert_called_once_with(self.wait)

    def test_failed_departure_never_sends_home_in_house(self):
        self._state.return_value = "house"
        with self.assertRaisesRegex(RuntimeError, "departure"):
            self.run_route()
        self.keys.press.assert_called_once_with("end", _pause=False)
        self._walk.assert_not_called()

    def test_disabled_home_stops_without_sending_home(self):
        self._state.side_effect = ["house"]*2 + ["loading"] + ["cooldown"]*50
        with self.assertRaisesRegex(RuntimeError, "Home available"):
            self.run_route()
        self.keys.press.assert_called_once_with("end", _pause=False)
        self._walk.assert_not_called()

    def test_interrupt_during_cooldown_sends_no_more_keys(self):
        self._state.side_effect = ["house"]*2 + ["loading"] + ["ready"]*2

        def interrupt(seconds):
            if seconds == 30:
                raise KeyboardInterrupt

        self.wait.side_effect = interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_route()
        self.keys.press.assert_called_once_with("end", _pause=False)
        self._walk.assert_not_called()
