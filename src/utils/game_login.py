"""Enter the shared account only in the foreground Wizard101 launcher."""
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import time

from src.constants import AssetPaths
from src.utils import mouse
from src.core.element import BoundingBox, Coordinates, DetectionMethod, ElementSearchCriteria, ElementType


class UnverifiedForm(Exception):
    pass


class FieldCheckFailed(UnverifiedForm):
    """Only fixed diagnostic labels may leave the login routine."""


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


def trusted_launcher_pid(pid, path):
    import psutil

    try:
        return trusted_launcher(psutil.Process(pid).exe(), path)
    except (psutil.Error, OSError):
        return False


def launcher_window(path):
    import win32gui
    import win32process

    window = win32gui.GetForegroundWindow()
    if window:
        _, pid = win32process.GetWindowThreadProcessId(window)
        if trusted_launcher_pid(pid, path) and win32gui.GetForegroundWindow() == window:
            return window, pid
    return None


def launcher_region(window):
    import win32gui
    left, top, right, bottom = win32gui.GetWindowRect(window[0])
    if right <= left or bottom <= top:
        raise UnverifiedForm()
    return BoundingBox(left, top, right - left, bottom - top)


class GameLogin:
    def __init__(self, config, detector, window=None):
        self.config = config
        self.detector = detector
        self.window = window or launcher_window(config.LAUNCHER_PATH)

    def in_background(self):
        """Only the same still-open launcher may resume after losing focus."""
        import win32gui
        import win32process
        if not self.window:
            return False
        handle, pid = self.window
        return (win32gui.IsWindow(handle) and win32gui.GetForegroundWindow() != handle
                and win32process.GetWindowThreadProcessId(handle)[1] == pid)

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
        import win32gui

        def verify():
            self.guard()
            if win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) != self.window[0]:
                raise UnverifiedForm()

        verify()
        mouse.click(*point, guard=verify)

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

    def adjacent_username(self, point):
        """Find the gold frame to the left of Password even when a name is remembered."""
        import cv2
        import numpy as np

        self.guard()
        window = launcher_region(self.window)
        # Both controls are 165 x 43 including borders, with 175 px between
        # centers. Allow for the two slightly different password templates.
        x, y = point[0] - 256, point[1] - 21
        if not (window.contains(Coordinates(x - 3, y - 3))
                and window.contains(Coordinates(x + 167, y + 45))):
            return None
        path = self.config.get_launcher_template_path(AssetPaths.LauncherTemplates.USERNAME_FIELD)
        frame = cv2.imread(str(path))
        if frame is None or frame.shape[:2] != (43, 165):
            return None
        area = self.gui.screenshot(region=(x - 3, y - 3, 171, 49))
        pixels = cv2.cvtColor(np.asarray(area), cv2.COLOR_RGB2BGR)
        # Verify the frame independently of the text inside it.
        border = np.ones((43, 165), dtype=np.uint8)
        border[6:-6, 6:-6] = 0
        scores = cv2.matchTemplate(pixels, frame, cv2.TM_CCORR_NORMED, mask=border)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        if not 0.98 <= score <= 1.001:
            return None
        return x - 3 + dx + 82, y - 3 + dy + 21

    def matches_saved_name(self, center, username):
        """Compare only the verified Username field. Never copy or log its text."""
        import cv2
        import numpy as np
        import win32gui
        from src.utils.local_ocr import OcrUnavailable, recognize

        self.guard()
        if win32gui.GetAncestor(win32gui.WindowFromPoint(center), 2) != self.window[0]:
            raise UnverifiedForm()
        crop = self.gui.screenshot(region=(center[0] - 74, center[1] - 13, 148, 26))
        gray = cv2.cvtColor(np.asarray(crop), cv2.COLOR_RGB2GRAY)
        enlarged = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        try:
            for image in (255 - enlarged, cv2.threshold(enlarged, 95, 255, cv2.THRESH_BINARY_INV)[1]):
                if recognize(image, 7).strip().casefold() == username.casefold():
                    return True
        except OcrUnavailable:
            pass
        return False

    def clear_remembered(self, point, adjacent):
        templates = AssetPaths.LauncherTemplates
        if adjacent:
            self.click(adjacent)
        else:
            self.guard()
            self.gui.hotkey("shift", "tab")
        self.guard()
        self.gui.hotkey("ctrl", "a")
        self.guard()
        self.gui.press("backspace")
        self.click(point)
        user = self.locate(templates.USERNAME_FIELD, 0.93)
        if not user and adjacent and self.adjacent_username(point) == adjacent:
            # Some patcher builds ignore Ctrl+A. Clear from both sides of
            # the caret, then check the empty field before entering anything.
            self.click(adjacent)
            for key in ("backspace", "delete"):
                for _ in range(32):
                    self.guard()
                    if tuple(self.gui.position()) != adjacent:
                        raise UnverifiedForm()
                    self.gui.press(key, _pause=False)
                    time.sleep(0.012)
            self.click(point)
            user = self.locate(templates.USERNAME_FIELD, 0.93)
        return user

    def submit(self, username, password):
        import pyautogui
        self.gui = pyautogui
        templates = AssetPaths.LauncherTemplates
        # The wider focused image includes the Remember Username checkbox.
        # Always click inside the left-hand input, never on the checkbox.
        field = self.password_field()
        if not field:
            raise FieldCheckFailed("Game password field not found")
        point = (field.bounding_box.x + 80, field.center.y)
        self.click(point)
        self.prepare_username(point, username)
        focused = self.locate(templates.PASSWORD_FIELD_FOCUSED, 0.84)
        if not focused or not focused.bounding_box.contains(Coordinates(*point)):
            raise FieldCheckFailed("Game password focus unverified")
        # The checkbox can resemble the wide template even when inactive.
        if self.locate(templates.PASSWORD_FIELD, 0.93) or self.locate(templates.USERNAME_FIELD, 0.93):
            raise FieldCheckFailed("Game input placeholder still visible")
        self.write(password, point)
        login = self.locate(templates.LOGIN_BUTTON, 0.9, ElementType.BUTTON)
        if not login:
            raise FieldCheckFailed("Game login button unverified")
        self.click((login.center.x, login.center.y))

    def prepare_username(self, point, username):
        templates = AssetPaths.LauncherTemplates
        user = self.locate(templates.USERNAME_FIELD, 0.93)
        if not user:
            center = self.adjacent_username(point)
            if center and self.matches_saved_name(center, username):
                from src.utils.logger import logger
                logger.info("Using verified remembered game username")
                return
            user = self.clear_remembered(point, center)
        if not user:
            raise FieldCheckFailed("Game username field not empty")
        dx, dy = point[0] - user.center.x, point[1] - user.center.y
        stacked = abs(dx) <= 10 and dy >= 40
        adjacent = abs(dx - 175) <= 5 and abs(dy) <= 4
        if not (stacked or adjacent):
            raise FieldCheckFailed("Game field layout unrecognized")
        user_point = (user.center.x, user.center.y)
        self.click(user_point)
        placeholder = self.locate(templates.PASSWORD_FIELD, 0.93)
        if not placeholder or not placeholder.bounding_box.contains(Coordinates(*point)):
            raise FieldCheckFailed("Game password placeholder unverified")
        self.write(username, user_point)
        self.click(point)
