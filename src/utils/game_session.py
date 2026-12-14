"""Read-only Wizard101 discovery. Only the worker activates a window on launch."""
from dataclasses import dataclass
import time


def guard_scheduled_input(launcher_path):
    """Only installed in the isolated auto-run worker. Always allow key releases."""
    from functools import wraps
    import pyautogui
    import win32gui
    import win32process
    from src.utils.game_login import launcher_window
    from src.utils.logger import logger

    blocked = False
    session = None

    def allowed(name, args, kwargs):
        nonlocal session
        # Pin each verified process. Only the patcher can hand off to a client.
        if session is None:
            session = detect_game()
        elif session.kind == "launcher" and not session.in_front():
            client = detect_game()
            if client.kind != "client":
                return False
            session = client
        if session.kind == "launcher":
            window = launcher_window(launcher_path)
            if not window or window[1] != session.pid:
                return False
        elif session.kind != "client" or not session.in_front():
            return False
        if name == "click":
            x = args[0] if args else kwargs.get("x")
            y = args[1] if len(args) > 1 else kwargs.get("y")
            point = pyautogui.position() if x is None else (int(x), int(y))
            target = win32gui.WindowFromPoint(tuple(point))
            return bool(target and win32process.GetWindowThreadProcessId(target)[1] == session.pid)
        return True

    def checked(name, action):
        @wraps(action)
        def guarded(*args, **kwargs):
            nonlocal blocked
            try:
                if not blocked and allowed(name, args, kwargs):
                    return action(*args, **kwargs)
            except Exception:
                blocked = True
                raise
            if not blocked:
                logger.error("Scheduled input stopped: Wizard101 lost focus")
            blocked = True
            raise RuntimeError("Wizard101 window unavailable")
        return guarded

    for name in ("click", "moveTo", "press", "keyDown", "hotkey", "write", "typewrite"):
        setattr(pyautogui, name, checked(name, getattr(pyautogui, name)))


@dataclass(frozen=True)
class GameSession:
    kind: str
    pid: int = 0

    def in_front(self):
        import win32gui
        import win32process

        window = win32gui.GetForegroundWindow()
        return bool(window and win32process.GetWindowThreadProcessId(window)[1] == self.pid)

    def activate(self):
        """Restore an existing client, including a minimized or still-loading one."""
        import win32con
        import win32gui
        import win32process

        def collect(window, windows):
            if (win32gui.IsWindowVisible(window) and not win32gui.GetWindow(window, win32con.GW_OWNER)
                    and win32process.GetWindowThreadProcessId(window)[1] == self.pid):
                windows.append(window)

        requested = None
        for _ in range(40):
            if self.in_front():
                return True
            windows = []
            win32gui.EnumWindows(collect, windows)
            if len(windows) == 1 and windows[0] != requested:
                requested = windows[0]
                if win32gui.IsIconic(requested):
                    win32gui.ShowWindow(requested, win32con.SW_RESTORE)
                try:
                    win32gui.SetForegroundWindow(requested)
                except win32gui.error:
                    pass  # Windows may require the user to bring the game forward.
            time.sleep(0.25)
        return False


def detect_game():
    """Prefer the game over its patcher. Never pick an arbitrary account."""
    try:
        import psutil
    except ImportError:
        return GameSession("unknown")
    clients, launchers = [], []
    try:
        for process in psutil.process_iter(["name"]):
            name = (process.info.get("name") or "").casefold().removesuffix(".exe")
            if name in ("wizardgraphicalclient", "wizard101graphicalclient"):
                clients.append(process.pid)
            elif name in ("wizard101", "wizardlauncher"):
                launchers.append(process.pid)
    except (psutil.Error, OSError):
        return GameSession("unknown")
    targets = clients or launchers
    if not targets:
        return GameSession("closed")
    if len(targets) > 1:
        return GameSession("multiple")
    return GameSession("client" if clients else "launcher", targets[0])
