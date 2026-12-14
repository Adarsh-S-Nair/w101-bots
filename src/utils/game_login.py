"""Enter the shared account only in the foreground Wizard101 launcher."""
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import time

from src.constants import AssetPaths
from src.core.element import BoundingBox, Coordinates, DetectionMethod, ElementSearchCriteria, ElementType


class UnverifiedForm(Exception):
    pass


@lru_cache(maxsize=4)
def _signed_by_kingsisle(executable, file_id, size, modified_ns):
    """Verify once per patcher build, outside the per-keystroke polling loop."""
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0"
    env = {key: os.environ[key] for key in ("SystemRoot", "TEMP", "TMP", "USERPROFILE")
           if key in os.environ}
    env.update(PSModulePath=str(shell / "Modules"), W101_IMAGE=str(executable))
    check = """
        $ErrorActionPreference = 'Stop'
        $sig = Get-AuthenticodeSignature -LiteralPath $env:W101_IMAGE
        if ($sig.Status -ne 'Valid') { exit 1 }
        $publisher = $sig.SignerCertificate.GetNameInfo('SimpleName', $false)
        if ($publisher -notin @('Kingsisle Entertainment Incorporated', 'KingsIsle Entertainment Inc.')) {
            exit 1
        }
        exit 0
    """
    result = subprocess.run(
        [str(shell / "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", check],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=env, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.returncode == 0


def trusted_launcher(executable, configured):
    """The configured bootstrapper may hand off to either installed patch bank."""
    configured = Path(configured).resolve()
    executable = Path(executable)
    if executable == configured:
        return True
    if configured.name.casefold() != "wizard101.exe":
        return False
    banks = configured.parent / "PatchClient"
    if executable not in (banks / "BankA/WizardLauncher.exe", banks / "BankB/WizardLauncher.exe"):
        return False
    try:
        if executable.resolve(strict=True) != executable:
            return False
        info = executable.stat()
        return _signed_by_kingsisle(executable, info.st_ino, info.st_size, info.st_mtime_ns)
    except (OSError, RuntimeError, KeyError, subprocess.SubprocessError):
        return False


def launcher_window(path):
    import psutil
    import win32gui
    import win32process

    window = win32gui.GetForegroundWindow()
    if window:
        _, pid = win32process.GetWindowThreadProcessId(window)
        try:
            if trusted_launcher(psutil.Process(pid).exe(), path) and win32gui.GetForegroundWindow() == window:
                return window, pid
        except (psutil.Error, OSError):
            return None
    return None


def launcher_region(window):
    import win32gui
    left, top, right, bottom = win32gui.GetWindowRect(window[0])
    if right <= left or bottom <= top:
        raise UnverifiedForm()
    return BoundingBox(left, top, right - left, bottom - top)


class GameLogin:
    def __init__(self, config, detector):
        self.config = config
        self.detector = detector
        self.window = launcher_window(config.LAUNCHER_PATH)

    def guard(self):
        if not self.window or launcher_window(self.config.LAUNCHER_PATH) != self.window:
            raise UnverifiedForm()

    def locate(self, template, threshold, kind=ElementType.INPUT_FIELD):
        self.guard()
        return self.detector.find_element(ElementSearchCriteria(
            name=Path(template).stem, element_type=kind,
            template_path=self.config.get_launcher_template_path(template),
            confidence_threshold=threshold, detection_methods=[DetectionMethod.TEMPLATE],
            region=launcher_region(self.window)
        ), silent=True)

    def click(self, point):
        import pyautogui
        import win32gui
        self.guard()
        if win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) != self.window[0]:
            raise UnverifiedForm()
        pyautogui.click(*point)

    def write(self, value, cursor):
        for char in value:
            self.guard()
            if tuple(self.gui.position()) != cursor:
                raise UnverifiedForm()
            self.gui.write(char, _pause=False)
            time.sleep(0.05)

    def password_field(self):
        templates = AssetPaths.LauncherTemplates
        return (self.locate(templates.PASSWORD_FIELD, 0.93)
                or self.locate(templates.PASSWORD_FIELD_FOCUSED, 0.84))

    def submit(self, username, password):
        import pyautogui
        self.gui = pyautogui
        templates = AssetPaths.LauncherTemplates
        # The wider focused image includes the Remember Username checkbox.
        # Always click inside the left-hand input, never on the checkbox.
        field = self.password_field()
        if not field:
            raise UnverifiedForm()
        point = (field.bounding_box.x + 80, field.center.y)
        self.click(point)
        user = self.locate(templates.USERNAME_FIELD, 0.93)
        if not user:
            # A remembered name hides the placeholder. Clear it and require
            # the empty username template before sending any account data.
            self.guard()
            self.gui.hotkey("shift", "tab")
            self.guard()
            self.gui.hotkey("ctrl", "a")
            self.guard()
            self.gui.press("backspace")
            self.click(point)
            user = self.locate(templates.USERNAME_FIELD, 0.93)
        if not user or user.center.y >= point[1] or abs(user.center.x - point[0]) > 10:
            raise UnverifiedForm()
        user_point = (user.center.x, user.center.y)
        self.click(user_point)
        placeholder = self.locate(templates.PASSWORD_FIELD, 0.93)
        if not placeholder or not placeholder.bounding_box.contains(Coordinates(*point)):
            raise UnverifiedForm()
        self.write(username, user_point)
        self.click(point)
        focused = self.locate(templates.PASSWORD_FIELD_FOCUSED, 0.84)
        if not focused or not focused.bounding_box.contains(Coordinates(*point)):
            raise UnverifiedForm()
        # The checkbox can still resemble the wide focused template when
        # the field is inactive. Both placeholders must have disappeared.
        if self.locate(templates.PASSWORD_FIELD, 0.93) or self.locate(templates.USERNAME_FIELD, 0.93):
            raise UnverifiedForm()
        self.write(password, point)
        login = self.locate(templates.LOGIN_BUTTON, 0.9, ElementType.BUTTON)
        if not login:
            raise UnverifiedForm()
        self.click((login.center.x, login.center.y))
