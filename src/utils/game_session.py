"""Read-only Wizard101 discovery. Only the worker activates a window on launch."""
from dataclasses import dataclass
import time

CLIENT_NAMES = ("wizardgraphicalclient", "wizard101graphicalclient")
LAUNCHER_NAMES = ("wizard101", "wizardlauncher")


def guard_scheduled_input(launcher_path, *, check_cancel=None):
    """For isolated workers only. Always allow key releases."""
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
                if check_cancel is not None:
                    check_cancel()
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

    def request_foreground(self, requested, *, via_shell=False):
        """Ask once per visible window. The caller must still verify foreground ownership."""
        import win32con
        import win32gui
        import win32process

        def collect(window, windows):
            if (win32gui.IsWindowVisible(window) and not win32gui.GetWindow(window, win32con.GW_OWNER)
                    and win32process.GetWindowThreadProcessId(window)[1] == self.pid):
                windows.append(window)

        windows = []
        win32gui.EnumWindows(collect, windows)
        if len(windows) != 1 or windows[0] in requested:
            return False
        window = windows[0]
        requested.add(window)
        try:
            if win32gui.IsIconic(window):
                win32gui.ShowWindow(window, win32con.SW_RESTORE)
            if via_shell:
                # Resolve by numeric PID only, never a partial window title.
                _activate_client_pid(self.pid)
            else:
                win32gui.SetForegroundWindow(window)
        except win32gui.error:
            pass  # Windows may require the user to bring the game forward.
        return True

    def activate(self):
        """Restore an existing client, including a minimized or still-loading one."""
        requested = set()
        first_request = None
        for poll in range(40):
            if self.in_front():
                return True
            # Retry only during client startup. Keep patcher activation single-shot
            # and never reclaim focus from a running task's input guard.
            elapsed = poll-first_request if first_request is not None else 0
            retry = self.kind == "client" and elapsed in (2, 8)
            if retry:
                if detect_game() != self:
                    return False
                requested.clear()
            sent = self.request_foreground(requested, via_shell=retry and elapsed == 2)
            if sent and first_request is None:
                first_request = poll
            time.sleep(0.25)
        return self.in_front()


def _activate_client_pid(pid):
    """Ask the desktop shell once. Only in_front() can confirm success."""
    try:
        import pythoncom
        from win32com.client import Dispatch
    except ImportError:
        return
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        try:
            Dispatch("WScript.Shell").AppActivate(int(pid))
        finally:
            pythoncom.CoUninitialize()
    except (pythoncom.com_error, OSError, AttributeError):
        # Shell automation can be unavailable. The native retry still runs.
        pass


def game_area(session):
    """Return desktop bounds of the foreground game client, excluding its frame."""
    import win32gui
    if session.kind != "client" or not session.in_front():
        return None
    handle = win32gui.GetForegroundWindow()
    if not handle or win32gui.IsIconic(handle) or not session.in_front():
        return None
    _, _, width, height = win32gui.GetClientRect(handle)
    x, y = win32gui.ClientToScreen(handle, (0, 0))
    return x, y, width, height


def passive_client():
    """Use one Windows snapshot for frequent polls instead of opening every process."""
    import win32ts

    rows = win32ts.WTSEnumerateProcesses(win32ts.WTS_CURRENT_SERVER_HANDLE, 1, 0)
    return _classify((pid, name) for _, pid, name, _ in rows)


def _classify(processes):
    clients, launchers = [], []
    for pid, name in processes:
        name = (name or "").casefold().removesuffix(".exe")
        if name in CLIENT_NAMES:
            clients.append(pid)
        elif name in LAUNCHER_NAMES:
            launchers.append(pid)
    targets = clients or launchers
    if not targets:
        return GameSession("closed")
    if len(targets) > 1:
        return GameSession("multiple")
    return GameSession("client" if clients else "launcher", targets[0])


def detect_game():
    """Prefer the game over its patcher. Never pick an arbitrary account."""
    # Take a fresh snapshot at every guard. Avoid opening each process
    # individually, but double-check absence before launching another client.
    try:
        session = passive_client()
        if session.kind != "closed":
            return session
    except Exception:  # Optional pywin32 raises its own error type, outside OSError.
        pass
    try:
        import psutil
    except ImportError:
        return GameSession("unknown")
    try:
        return _classify((p.pid, p.info.get("name")) for p in psutil.process_iter(["name"]))
    except (psutil.Error, OSError):
        return GameSession("unknown")
