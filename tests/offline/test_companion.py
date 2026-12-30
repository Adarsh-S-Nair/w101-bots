"""No external services, real bot input, or access to the user's pairing."""
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from src import companion_api as api

ORIGIN = "https://wizard.test"
DEPENDENCIES = all(find_spec(name) for name in ("pywebpush", "qrcode", "waitress"))


class TempPairing(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        if not find_spec("win32crypt"):
            self.mocked("src.companion_api._protect", side_effect=lambda raw, decrypt=False: raw)
        self.path = self.folder / "companion.dat"
        self.pair = api.Pairing(self.path, ORIGIN)

    def mocked(self, target, **options):
        p = patch(target, **options)
        self.addCleanup(p.stop)
        return p.start()


@unittest.skipUnless(DEPENDENCIES, "Install requirements-launcher.txt")
class PairingTests(TempPairing):
    def test_attempt_budget_expiry_and_replacement(self):
        p = self.pair
        code = p.issue()
        for _ in range(5):
            self.assertIsNone(p.pair("wrong"))
        self.assertIsNone(p.pair(code))
        code = p.issue()
        p.expires = time.monotonic() - 1
        self.assertIsNone(p.pair(code))
        code = p.issue()
        first = p.pair(code)
        self.assertTrue(p.valid(first))
        self.assertIsNone(p.pair(code))
        self.assertNotIn(first.encode(), self.path.read_bytes())
        self.assertTrue(api.Pairing(self.path, ORIGIN).valid(first))
        self.assertFalse(api.Pairing(self.path, "https://other.test").valid(first))
        second = p.pair(p.issue())
        self.assertFalse(p.valid(first))
        self.assertTrue(p.valid(second))
        with patch("time.time", return_value=time.time() + api.TTL + 1):
            self.assertFalse(p.valid(second))
        p.revoke()
        self.assertFalse(p.valid(second))
        self.assertFalse(self.path.exists())

    def test_origin_and_request_limits_and_cookie(self):
        dispatch = Mock(return_value={})
        with patch.dict(api.ASSETS, clear=True):
            server = api.PhoneAPI(self.pair, dispatch)
        base = dict(HTTP_HOST="wizard.test", HTTP_ORIGIN=ORIGIN, HTTP_X_WIZARD="1",
                    REQUEST_METHOD="POST", CONTENT_TYPE="application/json", REMOTE_ADDR="127.0.0.1")

        def call(path="/state", body=b"{}", **kwargs):
            respond = Mock()
            server(dict(base, PATH_INFO=path, CONTENT_LENGTH=str(len(body)),
                        **{"wsgi.input": BytesIO(body)}, **kwargs), respond)
            status, headers = respond.call_args.args
            self.headers = dict(headers)
            return int(status.split()[0])

        for key in base:
            self.assertEqual(call(**{key: "other"}), 403)
        for bad in (b"[]", b"not json", b" " * 8193):
            self.assertEqual(call(body=bad), 400)
        for path in ("/state", "/action", "/image", "/alerts"):
            self.assertEqual(call(path), 401)
        dispatch.assert_not_called()
        body = json.dumps({"code": self.pair.issue()}).encode()
        self.assertEqual(call("/pair", body), 200)
        cookie = self.headers["Set-Cookie"]
        for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, cookie)
        base["HTTP_COOKIE"] = cookie.split(";")[0]
        self.assertEqual(call("/unknown"), 404)
        self.assertEqual(call(), 200)
        dispatch.assert_called_once()
        self.pair.revoke()
        self.assertEqual(call(), 401)

    def test_no_arbitrary_push_hosts_or_urls(self):
        keys = dict(auth="a"*22, p256dh="b"*87)
        for url in ("http://fcm.googleapis.com/foo/123456789", "https://127.0.0.1/test/123456789",
                    "https://fcm.googleapis.com.example.com/fcm/send/123456789"):
            self.assertFalse(api.valid_push(dict(endpoint=url, keys=keys)))
        self.assertTrue(api.valid_push(dict(endpoint="https://web.push.apple.com/abcde123456", keys=keys)))

    def test_locked_preview_never_touches_game(self):
        for state in ("locked", "focus"):
            with patch("src.garden_auto.desktop_blocker", return_value=state), \
                    patch("src.utils.game_capture.observe_window") as capture:
                with self.assertRaises(api.Unavailable):
                    api.game_image()
                capture.assert_not_called()

    def test_alert_is_encrypted_and_redirects_are_disabled(self):
        p = self.pair
        token = p.pair(p.issue())
        sub = dict(endpoint="https://web.push.apple.com/abcde123456",
                   keys=dict(auth="A"*22, p256dh=api._public(p.data)))
        p.alerts(token, sub)
        with patch("requests.Session.post", return_value=Mock(status_code=201)) as post:
            api.send_push(sub, api._vapid(p.data), p.origin, "Test message")
            post.assert_called_once()
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertNotIn(b"Test message", post.call_args.kwargs["data"])
        p.alerts(token, None)
        self.assertIsNone(p.data["push"])


@unittest.skipUnless(DEPENDENCIES and find_spec("PySide6"), "Install requirements-launcher.txt")
class CompanionTests(TempPairing):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        if not QApplication.instance():
            QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        from launcher import Launcher
        from src.garden_auto import GardenAuto
        from src.launcher import default_settings
        from src.trivia_history import Recent
        from src.utils.game_session import GameSession
        for mod in ("launcher", "src.companion_controls"):
            self.mocked(mod + ".readings", return_value=[])
            self.mocked(mod + ".launcher_recent", return_value=Recent())
            self.game = self.mocked(mod + ".detect_game", return_value=GameSession("closed"))
        self.lock = self.mocked("src.companion_controls.desktop_blocker", return_value="")
        self.mocked("src.utils.game_ownership._path", return_value=self.folder / "bot-client.json")
        self.mocked("src.launcher_collection.detect_game", return_value=GameSession("closed"))
        self.mocked("src.launcher_pets.builds_path", return_value=self.folder / "builds.json")
        self.mocked("launcher.load_settings", return_value=default_settings())
        self.mocked("launcher.save_settings")
        self.mocked("launcher.start_process", side_effect=AssertionError("No bot processes"))
        self.w = w = Launcher(GardenAuto(self.folder / "gardening"))
        w.auto_timer.stop()
        self.link = w.companion
        self.controls = self.link.controls
        self.addCleanup(w.deleteLater)
        self.addCleanup(self.link.disable)
        self.addCleanup(setattr, w, "process", None)
        w.stop = Mock()
        w.toggle_run = Mock(side_effect=lambda: setattr(w, "process", object()))
        w.save_exit = Mock(side_effect=lambda: setattr(w, "process", object()))

    def test_local_only_pair_command_and_replay(self):
        import requests
        from PySide6.QtTest import QTest
        link = self.link
        with patch.object(link, "_run") as start, patch.dict(api.ASSETS, clear=True):
            link._serve("wizard.test", None)
            self.assertIsNotNone(link.server, link.status)
            start.assert_called_once()
        link.connected()
        uri = "http://127.0.0.1:" + str(link.server.effective_port)
        headers = {"Host": "wizard.test", "Origin": ORIGIN, "X-Wizard": "1"}
        with requests.Session() as session, ThreadPoolExecutor(max_workers=1) as pool:
            session.trust_env = False

            def post(path, **data):
                result = pool.submit(session.post, uri + path, headers=headers, json=data, timeout=7)
                deadline = time.monotonic() + 8
                while not result.done() and time.monotonic() < deadline:
                    QTest.qWait(10)
                return result.result()

            self.assertEqual(post("/state").status_code, 401)
            res = post("/pair", code=self.controls.pairing.issue())
            self.assertEqual(res.status_code, 200)
            headers["Cookie"] = api.COOKIE + "=" + res.cookies[api.COOKIE]
            state = post("/state").json()
            self.assertNotIn("password", str(state).lower())
            self.assertEqual(state["job"], "")
            self.assertEqual(post("/action", name="gardening", ticket=state["ticket"]).status_code, 200)
            self.assertEqual(post("/action", name="gardening", ticket=state["ticket"]).status_code, 409)
            self.w.toggle_run.assert_called_once()
            busy = post("/state").json()
            self.assertEqual(busy["job"], "Gardening")
            self.assertEqual(post("/action", name="stop", ticket=busy["ticket"]).status_code, 200)
            self.w.stop.assert_called_once()
            self.controls.pairing.revoke()
            self.assertEqual(post("/state").status_code, 401)
        link.disable()
        self.assertFalse(link.marker.exists())
        self.assertIsNone(link.controls.pairing)

    def test_locked_changed_busy_and_unlisted_operations(self):
        c = self.controls
        request = dict(ticket=c.state()["ticket"], name="gardening")
        self.lock.return_value = "locked"
        with self.assertRaisesRegex(api.Unavailable, "Unlock"):
            c.action(request)
        self.lock.return_value = ""
        request.update(ticket=c.state()["ticket"])
        self.w.process = object()
        with self.assertRaisesRegex(api.Unavailable, "changed"):
            c.action(request)
        with self.assertRaisesRegex(api.Unavailable, "already running"):
            c.action(dict(ticket=c.state()["ticket"], name="gardening"))
        request = dict(ticket=c.state()["ticket"], name="stop")
        self.w.process = object()
        with self.assertRaisesRegex(api.Unavailable, "changed"):
            c.action(request)
        self.w.process = None
        with self.assertRaisesRegex(api.Unavailable, "Unknown action"):
            c.action(dict(ticket=c.state()["ticket"], name="click"))
        self.w.stop.assert_not_called()
        self.w.toggle_run.assert_not_called()

    def test_phone_starts_questing_directly_and_rejects_legacy_farming_controls(self):
        c = self.controls
        self.assertNotIn("modes", c.state())
        for action in ("farming", "mode"):
            with self.assertRaisesRegex(api.Unavailable, "Unknown action"):
                c.action(dict(ticket=c.state()["ticket"], name=action, arg="Full workflow"))
        self.w.toggle_run.assert_not_called()
        c.action(dict(ticket=c.state()["ticket"], name="questing"))
        self.w.toggle_run.assert_called_once_with()
        self.assertEqual(self.w.bot, "questing")
        self.assertEqual(c.state()["job"], "Questing")

    def test_phone_kiosk_requires_current_pair_and_price_before_search(self):
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.game.return_value = Mock(kind="closed")
        self.w.select("Pets")
        self.w.pets.switch("Goal")
        self.w.pets.save_current()
        lib = self.w.pets.library
        lib.pets = [LEXIE, B, C]
        c = self.controls
        state = c.state()["pets"]
        partner = state["partner"]
        self.assertTrue(partner)
        self.assertEqual(state["hatchGold"], 45000)
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            for stale in (partner, dict(id=partner, gold=45000), dict(id=partner, gold=1), dict(id="changed", gold=45000)):
                with self.assertRaisesRegex(api.Unavailable, "hatch price"):
                    c.action(dict(ticket=c.state()["ticket"], name="kiosk", value=stale))
            process.assert_not_called()
            c.action(dict(ticket=c.state()["ticket"], name="kiosk", value=dict(id=partner, gold=45000, earlyLimit=state['earlyLimit'])))
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertEqual(json.loads(args[args.index("--partner")+1])["hatchGold"], 45000)
            self.assertIn("--start-game", args)
            worker.canReadLine.side_effect = [True, False]
            worker.readLine.return_value = b'{"search":{"hatch":"confirming","gold":45000}}'
            lib.finished(1)
            self.assertEqual(lib.search_result["title"], "Check the hatch")

    def test_phone_saved_egg_action_never_restarts_partner_search(self):
        import time
        from src.pet_eggs import Egg, save_egg
        from tests.offline.test_pet_strategy import EPIC_LEXIE
        self.game.return_value = Mock(kind="closed")
        self.w.select("Pets")
        self.w.pets.switch("Goal")
        self.w.pets.save_current()
        self.w.pets.switch("Guide")
        lib = self.w.pets.library
        lib.pets = [EPIC_LEXIE]
        now = int(time.time())
        egg = Egg("Lil' Tyson", "Otherworldly Egg", EPIC_LEXIE.name, "Young Leo", now, now+3600,
                  goal=lib.goal.name, body=lib.goal.body)
        save_egg(lib.path.with_name("pet-eggs.json"), egg)
        c = self.controls
        p = c.state()["pets"]
        self.assertEqual((p["route"], p["name"], p["egg"]["limit"]), ("egg", egg.name, 24000))
        self.assertIsNone(p["partner"])
        self.assertIsNone(p["train"])
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            with self.assertRaisesRegex(api.Unavailable, "saved egg"):
                c.action(dict(ticket=c.state()["ticket"], name="hatchEgg", value="invalid"))
            process.assert_not_called()
            c.action(dict(ticket=c.state()["ticket"], name="hatchEgg", value=p["egg"]["eggId"]))
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertNotIn("--partner", args)
            self.assertIn("--start-game", args)
            self.assertEqual(json.loads(args[args.index("--egg")+1])["name"], egg.name)
            worker.canReadLine.return_value = False
            lib.finished(1)
            self.assertNotIn("partnerId", lib.step)

    def test_phone_check_only_starts_for_the_current_pending_pet(self):
        from tests.offline.test_level_up import EPIC
        self.w.select("Pets")
        self.w.pets.switch("Goal")
        self.w.pets.save_current()
        lib = self.w.pets.library
        lib.pets = [EPIC]
        lib.talent_checks.add(EPIC.key)
        c = self.controls
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            with self.assertRaisesRegex(api.Unavailable, "pending pet check changed"):
                c.action(dict(ticket=c.state()["ticket"], name="checkTalents", value="stale"))
            process.assert_not_called()
            state = c.state()
            token = state["pets"]["checkId"]
            self.assertTrue(token)
            self.assertIsNone(state["pets"]["train"])
            c.action(dict(ticket=state["ticket"], name="checkTalents", value=token))
            self.assertIn("--check-talents", process.return_value.start.call_args.args[1])
            self.assertEqual(lib.check_target, EPIC)
            process.return_value.canReadLine.return_value = False
            lib.finished(1)
            self.assertIn(EPIC.key, lib.talent_checks)

    def test_play_all_uses_phone_ticket_and_rechecks_what_is_due(self):
        import time
        self.w.schedule.due = time.time() + 3600
        state = self.controls.state()
        self.assertFalse(state["playAll"]["garden"])
        self.assertTrue(state["playAll"]["trivia"])
        self.controls.action(dict(ticket=state["ticket"], name="playAll"))
        self.assertEqual(self.w.bot, "trivia")
        self.w.toggle_run.assert_called_once_with()
        self.assertEqual(self.controls.state()["playAll"]["stage"], "trivia")

    def test_garden_action_tracks_desktop_countdown(self):
        import time
        self.w.schedule.due = int(time.time()) + 3600
        self.assertIsNone(self.controls.state()["garden"]["action"])
        self.w.schedule.due -= 3700
        self.assertEqual(self.controls.state()["garden"]["action"], "Check now")

    def test_phone_start_game_uses_dedicated_job_and_rechecks_client(self):
        from src.utils.game_session import GameSession
        c = self.controls
        self.game.return_value = GameSession("client", 42)
        with self.assertRaises(api.Unavailable):
            c.action(dict(ticket=c.state()["ticket"], name="startGame"))
        self.w.toggle_run.assert_not_called()
        self.game.return_value = GameSession("closed")
        self.w.toggle_run.side_effect = lambda **kw: setattr(self.w, "process", object())
        result = c.action(dict(ticket=c.state()["ticket"], name="startGame"))
        self.assertEqual(result["message"], "Start W101 started")
        self.w.toggle_run.assert_called_once_with(start_game=True)

    def test_save_exit_and_settings(self):
        import time
        from src.utils.game_session import GameSession
        c = self.controls
        c.action(dict(ticket=c.state()["ticket"], name="energy", value={"rate": 600}))
        self.assertEqual(self.w.energy.state.rate, 600)
        with self.assertRaises(api.Unavailable):
            c.action(dict(ticket=c.state()["ticket"], name="energy", value={"rate": -1}))
        with self.assertRaises(api.Unavailable):
            c.action(dict(ticket=c.state()["ticket"], name="exit"))
        self.w.save_exit.assert_not_called()
        self.game.return_value = GameSession("client", 42)
        self.assertFalse(c.state()["canExit"])
        with self.assertRaises(api.Unavailable):
            c.action(dict(ticket=c.state()["ticket"], name="exit"))
        self.w.observer.world = (self.game.return_value, time.monotonic())
        self.assertTrue(c.state()["canExit"])
        c.action(dict(ticket=c.state()["ticket"], name="exit"))
        self.w.save_exit.assert_called_once()

    def test_no_connection_without_sign_in_or_if_service_in_use(self):
        with patch.object(self.link, "_run") as start:
            self.link._identity({"BackendState": "NeedsLogin"})
            self.assertTrue(self.link.login_needed)
            self.link._serve("wizard.test", {"TCP": {"443": {}}})
            start.assert_not_called()
            self.assertFalse(self.link.marker.exists())
