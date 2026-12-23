"""Mock startup and travel checks with no game access or desktop input."""
import logging
import unittest
from unittest.mock import Mock, call, patch

from tools import garden_route as route
from tools import garden_cycle
from src.utils.garden_targeting import locate_bed


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.framework = Mock()
        self.housing = Mock()
        self.housing.execute.return_value.data = None
        self.movement = Mock()
        self.client = Mock(kind="client")
        self.progress = route.StartupProgress()
        for name in ("send", "View", "detect_game", "set_gardening"):
            stub = patch.object(route, name)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)

    def travel(self, initial):
        self.detect_game.side_effect = [initial, self.client]
        return route.travel(self.framework, self.housing, self.movement, self.progress)

    def test_closed_game_launcher_and_open_client(self):
        for kind in ("closed", "launcher", "client"):
            with self.subTest(kind=kind):
                for obj in (self.framework, self.housing, self.movement, self.set_gardening):
                    obj.reset_mock()
                initial = Mock(kind=kind)
                view = self.travel(initial)
                self.assertEqual(initial.activate.called, kind == "client")
                self.framework.run_core_workflow.assert_called_once_with()
                self.framework.run_complete_workflow.assert_not_called()
                self.framework.run_custom_modules.assert_not_called()
                self.housing.execute.assert_called_once_with()
                self.movement.navigate_to_garden.assert_called_once_with()
                expected = [call(view, True)]
                if kind == "client":
                    expected.insert(0, call(view, False))
                self.assertEqual(self.set_gardening.call_args_list, expected)

    def test_failed_login_cannot_reach_housing(self):
        self.framework.run_core_workflow.return_value.success = False
        self.progress.emit(logging.makeLogRecord({"msg": "Wizard101 account unavailable"}))
        with self.assertRaisesRegex(RuntimeError, "saved account"):
            self.travel(Mock(kind="closed"))
        self.housing.execute.assert_not_called()
        self.movement.navigate_to_garden.assert_not_called()

    def test_failed_travel_stops_before_walking(self):
        self.housing.execute.return_value.success = False
        with self.assertRaisesRegex(RuntimeError, "entrance"):
            self.travel(Mock(kind="closed"))
        self.movement.navigate_to_garden.assert_not_called()

    def test_portal_failure_reaches_launcher_without_exposing_unknown_errors(self):
        from src.navigation.garden import GardenRouteError
        walk = self.movement.navigate_to_garden.return_value
        walk.success = False
        for error, expected in [(GardenRouteError("Hidden blue portal"), "blue portal"),
                                (RuntimeError("private"), "interrupted")]:
            walk.error = error
            with self.assertRaisesRegex(RuntimeError, expected) as raised:
                self.travel(Mock(kind="closed"))
            self.assertNotIn("private", str(raised.exception))
        self.set_gardening.assert_not_called()

    @patch("tools.garden_cycle.send")
    @patch("src.utils.garden_targeting.find_bed")
    def test_missed_bed_retries_after_opening_gardening_without_second_trip(self, find_bed, send):
        view = self.travel(Mock(kind="client"))
        self.set_gardening.assert_called_with(view, True)
        view.capture.assert_not_called()
        view.capture.side_effect = ["loading", "settled"]
        bed = Mock(center=(100, 200))
        find_bed.side_effect = [None, bed]
        wait = Mock()
        self.assertEqual(locate_bed(view, wait, "downpour", send=send), ("settled", bed))
        self.assertEqual(wait.call_args_list, [call(0), call(.45)])
        self.assertEqual(self.housing.method_calls, [call.execute()])
        self.movement.navigate_to_garden.assert_called_once()

    @patch("tools.garden_cycle.send")
    @patch("src.utils.garden_targeting.find_bed", return_value=None)
    def test_five_misses_stop_without_reopening_inventory_or_selecting_a_spell(self, find_bed, send):
        view = self.travel(Mock(kind="client"))
        menu = Mock()
        with self.assertRaisesRegex(RuntimeError, "Stopped in place"):
            garden_cycle.rehearse(view, menu, Mock(), None, garden_cycle.care_steps(), True)
        self.assertEqual(view.capture.call_count, 5)
        menu.open_page.assert_not_called()
        menu.select.assert_not_called()
        self.housing.execute.assert_called_once_with()
        self.movement.navigate_to_garden.assert_called_once()

    def test_random_turn_uses_only_one_key_and_no_extra_pause(self):
        view, wait, keyboard = Mock(), Mock(), Mock()
        with patch.dict("sys.modules", pyautogui=keyboard), patch.object(
                route.random, "randint", return_value=10) as duration:
            result = route.turn(view, wait)
        duration.assert_called_once_with(8, 12)
        self.assertIn(result["key"], ("A", "D"))
        self.assertEqual(result["ms"], 10)
        keyboard.keyDown.assert_called_once_with(result["key"].lower(), _pause=False)
        keyboard.keyUp.assert_called_once_with(result["key"].lower(), _pause=False)
        wait.assert_any_call(result["ms"]/1000)
        self.set_gardening.assert_called_once_with(view, True)

    def test_stop_during_turn_releases_key_without_reopening(self):
        view, keyboard = Mock(), Mock()
        wait = Mock(side_effect=[None, KeyboardInterrupt])
        with patch.dict("sys.modules", pyautogui=keyboard), self.assertRaises(KeyboardInterrupt):
            route.turn(view, wait)
        self.assertEqual(keyboard.keyDown.call_args, keyboard.keyUp.call_args)
        keyboard.keyUp.assert_called_once()
        self.set_gardening.assert_not_called()

    def test_progress_only_reports_known_events(self):
        self.progress.emit(logging.makeLogRecord({"msg": "private custom message"}))
        self.send.assert_not_called()
        self.progress.emit(logging.makeLogRecord({"msg": "Starting login automation"}))
        self.send.assert_called_once_with(step="Getting ready", detail="Checking the Wizard101 login form")
