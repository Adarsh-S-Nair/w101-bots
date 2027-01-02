"""One local command per connection. All starts run on the launcher's Qt thread."""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from src.companion_api import Unavailable
from src.launcher import ROOT
from src.wizard_profiles import account_folder

MAX_SIZE = 2048
NAVIGATION_STALL_LIMIT = 8


def endpoint():
    key = hashlib.sha256(str(account_folder()).casefold().encode()).hexdigest()[:20]
    return "w101-launcher-" + key


def request(body, *, launch=False):
    app = QCoreApplication.instance() or QCoreApplication([])
    connection = QLocalSocket()
    connection.connectToServer(endpoint())
    if not connection.waitForConnected(500):
        if not launch:
            raise RuntimeError("Launcher unavailable.")
        python = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen([str(python if python.exists() else sys.executable), "launcher.py"],
                         cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            time.sleep(.2)
            connection.abort()
            connection.connectToServer(endpoint())
            if connection.waitForConnected(300):
                break
        else:
            raise RuntimeError("Launcher unavailable. Check the desktop app.")
    # Never resend a command after writing, even if the acknowledgement is lost.
    connection.write(json.dumps(body).encode() + b"\n")
    connection.flush()
    deadline = time.monotonic() + 6
    while not connection.canReadLine():
        if time.monotonic() >= deadline or not connection.waitForReadyRead(6000):
            raise RuntimeError("No reply. Check launcher status before retrying.")
    return json.loads(bytes(connection.readLine(MAX_SIZE)))


def select_new(monitor, session, profile):
    """An explicit --enter-new can arrive before the passive roster refresh."""
    from src.utils.game_capture import observe_window
    from src.utils.wizard_reader import sample_wizard

    if not session.activate():
        return False
    _, frame = observe_window()
    if not frame or frame.session != session:
        return False
    result = sample_wizard(frame)
    screen, signature, wizard, _ = result
    if screen != "selection" or not wizard or wizard.key != profile or wizard.level != 1:
        return False
    _, check = observe_window()
    if (not check or check.session != session
            or sample_wizard(check, signature)[:2] != ("selection", signature)):
        return False
    monitor.focus(session)
    monitor.receive(result, int(time.time()))
    return (monitor.detected == profile and monitor.status == "selection"
            and monitor.profiles.entries[profile].level == 1 and monitor.select(profile))


def navigation_identity_blocker(monitor, profile):
    """Only a targeted movement worker may verify an unknown wizard on startup."""
    profiles = monitor.profiles
    if not profile or profile != profiles.active or profile not in profiles.entries:
        return "Choose this wizard on Home first."
    if not profiles.owner or profile == profiles.owner:
        return "Choose a non-owner wizard on Home."
    if monitor.detected and monitor.detected != profile:
        return monitor.blocker or "Choose the wizard currently in game on Home."
    if monitor.status == "selection":
        return "Enter the world before navigating."
    return ""


def navigation_blocker(w):
    """Explain why movement-only navigation is unavailable in either app."""
    monitor = getattr(w, "wizards", None)
    if not monitor or not monitor.profiles.active:
        return "Choose a wizard on Home first."
    reason = navigation_identity_blocker(monitor, monitor.profiles.active)
    if reason:
        return reason
    # Passive observation can pause during a focus change. Use the live
    # client check in dispatch at click time, even with a stale observer.
    if not monitor.can_switch():
        return "Finish the current task first."
    return ""


def start_navigation(w, profile, *, from_overlay=False):
    # Bind to the profile displayed when the button was clicked. Dispatch
    # checks the current selection and client again before starting.
    return dispatch(w, dict(task="navigate", profile=profile, runs=NAVIGATION_STALL_LIMIT, learned=True),
                    from_overlay=from_overlay)


def dispatch(w, body, *, from_overlay=False):
    from src.companion_controls import blocked, current_job
    from src.automation.wizard_creation import CreationRequest
    from src.utils.game_session import detect_game

    if not isinstance(body, dict):
        raise ValueError("Invalid command.")
    job = current_job(w)
    if body in ({"task": "status"}, {"task": "show"}):
        monitor = w.game_monitor
        if body["task"] == "show":
            if job and monitor.timer.isActive():
                # A foreground window would interrupt a guarded game worker.
                monitor.show()
                monitor.raise_()
            elif not job:
                w.reveal()
        queue = getattr(w, "play_all", None)
        return dict(job=job, step=monitor.detail.text() if job else "",
                    playAll=queue.message if queue and not job else "",
                    widget=bool(job and monitor.isVisible()), profile=w.wizards.profiles.active,
                    vision=bool(job and getattr(w, "vision", None) and w.vision.isVisible()))
    if job:
        raise ValueError(f"{job} is already running.")
    reason = blocked(w, from_overlay=from_overlay)
    if reason or not w.wizards.can_switch():
        raise ValueError(reason or "Launcher is busy.")
    task = body.get("task")
    if (task == "exit" and set(body) == {"task", "pid", "quit_only"}
            and type(body["pid"]) is int and type(body["quit_only"]) is bool):
        session = detect_game()
        if session.kind != "client" or session.pid != body["pid"]:
            raise ValueError("Wizard101 session changed. Skipped Save & Exit.")
        if body["quit_only"]:
            monitor = w.wizards
            profile = monitor.profiles.active
            if (not profile or profile not in monitor.profiles.entries
                    or monitor.detected and monitor.detected != profile):
                raise ValueError("Choose the wizard currently in game on Home.")
            if not session.in_front():
                raise ValueError("Bring Wizard101 forward first.")
            w.select("Home")
            w._start_save_exit("home", session, quit_profile=profile)
        else:
            if w.wizards.blocker:
                raise ValueError(w.wizards.blocker)
            if session != w.observer.world_session or not session.in_front():
                raise ValueError("Bring the wizard into the world with the energy orb visible.")
            w.select("Home")
            w.save_exit()
    elif task == "run" and set(body) == {"task", "name", "custom"} and type(body["custom"]) is bool:
        name = body["name"]
        if name in ("questing", "gardening"):
            if w.wizards.run_blocker:
                raise ValueError(w.wizards.run_blocker)
            kind = detect_game().kind
            if kind in ("multiple", "unknown") or (body["custom"] and kind != "client"):
                raise ValueError("Check the open Wizard101 windows first.")
            w.select(name.title())
            w.toggle_run(custom_only=body["custom"], stream=name == "questing")
        elif name in ("trivia", "startGame"):
            w.companion.controls.start(name, None)
        else:
            raise ValueError("Unknown task.")
    elif task == "create":
        creation = CreationRequest.parse({k: v for k, v in body.items() if k != "task"})
        if not creation or not creation.parts:
            raise ValueError("Check the name wheels, school, style and preset.")
        session = detect_game()
        if session.kind != "client":
            raise ValueError("Open one Wizard101 client at character selection.")
        w.select("Home")
        w._start_creation(creation, session, stream=True)
    elif ((task == "quest" and set(body) == {"task", "profile", "steps", "enter_new"})
          or (task == "navigate" and set(body) - {"learned"} == {"task", "profile", "runs"}
              and type(body.get("learned", False)) is bool)):
        profile, steps, enter = body["profile"], body.get("steps"), body.get("enter_new", False)
        runs = body.get("runs")
        if task == "navigate" and (type(runs) is not int or not 1 <= runs <= 10):
            raise ValueError("Choose a detour stall limit from 1 to 10.")
        if type(enter) is not bool or (steps is not None and (type(steps) is not int or steps < 1)):
            raise ValueError("Invalid quest options.")
        session = detect_game()
        if session.kind != "client":
            raise ValueError("Open one Wizard101 client.")
        if from_overlay and (not w.overlay.active or w.overlay.game[1] != session.pid):
            raise ValueError("Wizard101 session changed. Reopen the overlay.")
        monitor = w.wizards
        profiles = monitor.profiles
        if not isinstance(profile, str) or not profiles.owner or profile == profiles.owner:
            raise ValueError("Choose a non-owner wizard.")
        if enter and not select_new(monitor, session, profile):
            raise ValueError("Select the requested level 1 wizard in game.")
        if profile not in profiles.entries:
            raise ValueError("Unknown wizard profile.")
        if task == "navigate":
            reason = navigation_identity_blocker(monitor, profile)
            if reason:
                raise ValueError(reason)
        elif profile != profiles.active or monitor.blocker:
            raise ValueError(monitor.blocker or "Choose this wizard on Home first.")
        w.select("Questing")
        options = (profile, session.pid, enter, steps)
        if task == "navigate":
            w.toggle_run(quest_options=options, navigation_runs=runs,
                         **({"learned": True} if body.get("learned") else {}))
        else:
            w.toggle_run(quest_options=options)
    else:
        raise ValueError("Unknown command.")
    job = current_job(w)
    if not job:
        raise ValueError("Task did not start. Check the launcher.")
    return dict(job=job, started=True)


class Commands(QLocalServer):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setSocketOptions(QLocalServer.UserAccessOption)
        self.newConnection.connect(self.accept_commands)
        if not self.listen(endpoint()):
            raise OSError(self.errorString())

    def accept_commands(self):
        while self.hasPendingConnections():
            socket = self.nextPendingConnection()
            socket.setReadBufferSize(MAX_SIZE)
            socket.disconnected.connect(socket.deleteLater)
            QTimer.singleShot(8000, socket, socket.abort)
            socket.readyRead.connect(self.receive)
            if socket.bytesAvailable():
                self.reply(socket)

    def receive(self):
        self.reply(self.sender())

    def reply(self, socket):
        if not socket.canReadLine() and socket.bytesAvailable() < MAX_SIZE:
            return
        socket.readyRead.disconnect(self.receive)
        try:
            if socket.bytesAvailable() >= MAX_SIZE:
                raise ValueError("Command too long.")
            body = json.loads(bytes(socket.readLine()))
            result = dispatch(self.window, body)
        except (ValueError, Unavailable) as exc:
            result = dict(error=str(exc)[:240])
        except Exception as exc:
            result = dict(error=f"Launcher could not accept request ({type(exc).__name__}).")
        socket.write(json.dumps(result).encode() + b"\n")
        socket.disconnectFromServer()
