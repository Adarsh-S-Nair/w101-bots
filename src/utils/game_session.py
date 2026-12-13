"""Read-only Wizard101 discovery. Only the worker activates a window on launch."""
from dataclasses import dataclass
import time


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
            elif name == "wizard101":
                launchers.append(process.pid)
    except (psutil.Error, OSError):
        return GameSession("unknown")
    targets = clients or launchers
    if not targets:
        return GameSession("closed")
    if len(targets) > 1:
        return GameSession("multiple")
    return GameSession("client" if clients else "launcher", targets[0])
