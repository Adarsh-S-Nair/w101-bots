"""Enter the shared account only in the foreground Wizard101 launcher."""
from pathlib import Path
import time

from src.constants import AssetPaths
from src.core.element import BoundingBox, Coordinates, DetectionMethod, ElementSearchCriteria, ElementType


class UnverifiedForm(Exception):
    pass


def launcher_window(path):
    import psutil
    import win32gui
    import win32process

    window = win32gui.GetForegroundWindow()
    if window:
        _, pid = win32process.GetWindowThreadProcessId(window)
        try:
            if Path(psutil.Process(pid).exe()) == Path(path).resolve():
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
