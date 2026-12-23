"""Image-selected credential entry and Login submission."""
import logging
import random
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from src.utils import mouse
from src.utils.trivia_auth import (ChromeLogin, DocumentAncestorUnavailable, DocumentNotFound,
                                   DocumentUrlUnavailable, UnsafeLoginState, label)
from src.utils.trivia_session import chrome_handle, wait_for_login_window

logger = logging.getLogger("w101_bot")


class ChromeNotForeground(UnsafeLoginState):
    pass


class KeyboardFocusMissing(UnsafeLoginState):
    pass


class FormChanged(UnsafeLoginState):
    pass


def failure_category(error):
    # Only fixed labels may reach the logs. Provider errors can contain UI text.
    if isinstance(error, ChromeNotForeground):
        return "chrome_not_foreground"
    if isinstance(error, KeyboardFocusMissing):
        return "keyboard_focus_missing"
    if isinstance(error, FormChanged):
        return "form_changed"
    if (isinstance(error, (DocumentAncestorUnavailable, DocumentNotFound, DocumentUrlUnavailable))
            or type(error).__name__ in ("COMError", "ElementNotAvailable")):
        return "control_unavailable"
    return "image_or_focus_guard"


def is_trivia_page_url(value):
    if not isinstance(value, str):
        return False
    url = urlparse(value.strip())
    return (url.scheme == "https" and url.netloc == "www.wizard101.com"
            and url.path == "/game/trivia" and not url.query and not url.fragment)


def type_character(character):
    """Send literal Unicode key events, including punctuation, without a key-string parser."""
    from pywinauto.keyboard import KeyAction
    # Windows keyboard input uses UTF-16 units, including pairs for non-BMP text.
    data = character.encode('utf-16-le')
    for i in range(0, len(data), 2):
        KeyAction(chr(int.from_bytes(data[i:i + 2], 'little'))).run()


class ImageLogin:
    # Regions are (left, top, width, height) relative to the login template.
    USER = (54, 75, 118, 23)
    PASSWORD = (54, 103, 118, 23)
    BUTTON = (35, 131, 149, 23)
    KEY_INTERVAL_SECONDS = (0.075, 0.115)

    def __init__(self, gui, desktop, window, foreground_matches, template, sleep=time.sleep):
        self.gui, self.desktop = gui, desktop
        self.foreground_matches = foreground_matches
        self.template, self.sleep = template, sleep
        self.stage = 'image_form_discovery'
        self.document_id = None
        self.auth = ChromeLogin(window, foreground_matches, sleep)

    def guard(self):
        if not self.foreground_matches():
            raise ChromeNotForeground()

    def unique(self, template):
        self.guard()
        # Require exactly one on-screen match before using its coordinates.
        try:
            boxes = list(self.gui.locateAllOnScreen(template, confidence=0.98))
        except self.gui.ImageNotFoundException:
            boxes = []
        if len(boxes) != 1:
            raise UnsafeLoginState()
        return boxes[0]

    def page_document_id(self, control):
        """Verify the containing tab through its accessibility tree."""
        document = self.auth.document(control)
        # Walk past embedded documents to check the tab's URL.
        top_document = document
        ancestor = document.parent()
        while ancestor is not None and ancestor.element_info.control_type != 'Window':
            if ancestor.element_info.control_type == 'Document':
                top_document = ancestor
            ancestor = ancestor.parent()
        if not is_trivia_page_url(top_document.iface_value.CurrentValue):
            raise UnsafeLoginState()
        return tuple(document.element_info.runtime_id)

    def wait_for_field(self, validate, attempts=16):
        # Give the browser time to expose the field or settle keyboard focus.
        for attempt in range(attempts):
            try:
                return validate()
            except FormChanged:
                raise
            except Exception as error:
                if attempt == attempts - 1 or not (
                        isinstance(error, UnsafeLoginState)
                        or type(error).__name__ in ('COMError', 'ElementNotAvailable')):
                    raise
                self.sleep(0.1)

    @staticmethod
    def center(box, region):
        x, y, width, height = region
        return box.left + x + width // 2, box.top + y + height // 2

    def validate_field(self, control, password):
        self.guard()
        if (control.element_info.control_type != 'Edit'
                or bool(control.element_info.element.CurrentIsPassword) != password):
            raise UnsafeLoginState()
        document_id = self.page_document_id(control)
        if not document_id or (self.document_id is not None and document_id != self.document_id):
            raise FormChanged()
        self.guard()
        return document_id

    def field_target(self, box, region, password):
        point = self.center(box, region)
        field_name = 'password' if password else 'username'

        def target():
            self.guard()
            control = self.desktop.from_point(*point)
            return control, self.validate_field(control, password)

        self.stage = f'image_{field_name}_target'
        logger.info('Looking for %s field', field_name)
        control, self.document_id = self.wait_for_field(target)
        return control

    def check_focus(self, control, password):
        self.validate_field(control, password)
        if not control.element_info.element.CurrentHasKeyboardFocus:
            raise KeyboardFocusMissing()
        self.guard()

    def click_username(self, box, user_control, password_control):
        # Chrome may ignore SetFocus. Recheck both hit targets after moving
        # the pointer and before clicking, including their exact UIA identities.
        def verify():
            self.guard()
            for region, expected, secret in ((self.USER, user_control, False),
                                             (self.PASSWORD, password_control, True)):
                current = self.desktop.from_point(*self.center(box, region))
                self.validate_field(current, secret)
                identity = tuple(expected.element_info.runtime_id)
                if (not identity or identity != tuple(current.element_info.runtime_id)
                        or not current.is_visible() or not current.is_enabled()):
                    raise FormChanged()
            self.guard()

        verify()
        mouse.click(*self.center(box, self.USER), gui=self.gui, guard=verify)

    def request_username_focus(self, user):
        self.validate_field(user, False)
        try:
            user.element_info.element.SetFocus()
        except Exception as error:
            # A rejected focus request can leave an otherwise valid control
            # readable. Only a fresh, positive keyboard-focus check can succeed.
            if type(error).__name__ != "COMError":
                raise
            self.check_focus(user, False)
            return
        self.wait_for_field(lambda: self.check_focus(user, False), attempts=9)

    def prepare_fields(self, template):
        """Resolve ordinary username focus problems before sending any keys."""
        for attempt in range(2):
            if attempt:
                # Never reactivate a window or reset the original document ID.
                if not wait_for_login_window(self.auth.window.handle, sleep=self.sleep):
                    raise ChromeNotForeground()
                self.guard()
            box = self.unique(template)
            user = self.field_target(box, self.USER, False)
            password = self.field_target(box, self.PASSWORD, True)
            self.stage = 'image_username_focus'
            try:
                self.request_username_focus(user)
            except Exception as error:
                reason = failure_category(error)
                if not attempt and reason in ("keyboard_focus_missing", "control_unavailable",
                                             "chrome_not_foreground"):
                    logger.info("Rechecking trivia login fields after %s", reason)
                    continue
                if not isinstance(error, KeyboardFocusMissing):
                    raise
                logger.info("Checking username field for focus click")
                self.click_username(box, user, password)
                self.wait_for_field(lambda: self.check_focus(user, False), attempts=31)
            return box, user, password

    def field(self, control, value, password):
        field_name = 'password' if password else 'username'
        self.stage = f'image_{field_name}_focus'

        def focused():
            self.check_focus(control, password)

        # Only Tab may focus the previously identified password control.
        if password:
            self.wait_for_field(focused)
        else:
            focused()
        self.stage = f'image_{field_name}_entry'
        logger.info("Entering password" if password else "Entering username")
        # Use the value pattern only for its read-only flag.
        try:
            pattern = control.iface_value
        except Exception as exc:
            if not isinstance(exc, AttributeError) and type(exc).__name__ != 'NoPatternInterfaceError':
                raise
            pattern = None
        if pattern is not None and pattern.CurrentIsReadOnly:
            raise UnsafeLoginState()
        focused()
        self.gui.hotkey('ctrl', 'a', _pause=False)
        # Recheck the destination before typing each character.
        for index, character in enumerate(value):
            if index:
                self.sleep(random.uniform(*self.KEY_INTERVAL_SECONDS))
            focused()
            type_character(character)
        if not password:
            self.stage = 'image_password_focus'
            self.sleep(random.uniform(0.12, 0.18))
            focused()
            self.gui.press('tab', _pause=False)
            self.sleep(random.uniform(0.10, 0.16))
        else:
            focused()

    def run(self, username, password, recovery=None):
        if not username or not password:
            return {'authenticated': False, 'reason': 'missing_local_credentials'}
        if not (username + password).isprintable():
            return {'authenticated': False, 'reason': 'unsupported_credential_characters'}
        self.guard()
        from PIL import Image
        with Image.open(self.template) as source:
            template = source.copy()
        # The calibrated field regions depend on this image size.
        if template.size != (223, 182):
            raise UnsafeLoginState()
        box = None
        try:
            box, user_control, password_control = self.prepare_fields(template)
            self.field(user_control, username, False)
            self.field(password_control, password, True)
            self.submit(template, box)
        except Exception as error:
            # Never repeat a possible submission. An ordinary focus loss or
            # changed document is still terminal, even at the same URL.
            if (self.stage == 'image_submit_click' or recovery is None or isinstance(error, FormChanged)
                    or type(error).__name__ == 'FailSafeException'
                    or not recovery.recover(self.auth.window.handle)):
                raise
            if self.stage != 'image_submit_validation':
                if box is None:
                    box, user_control, password_control = self.prepare_fields(template)
                else:
                    # Partly filled fields no longer match the blank template.
                    # Require the original form and both exact targets again.
                    self.click_username(box, user_control, password_control)
                    self.wait_for_field(lambda: self.check_focus(user_control, False))
                self.field(user_control, username, False)
                self.field(password_control, password, True)
            self.submit(template, box)
        return {'authenticated': False, 'reason': 'image_login_submitted'}

    def submit(self, template, box):
        # Confirm the button image is still in the matched form.
        self.stage = 'image_submit_validation'
        x, y, width, height = self.BUTTON
        button = self.unique(template.crop((x, y, x + width, y + height)))
        if abs(button.left - (box.left + x)) > 2 or abs(button.top - (box.top + y)) > 2:
            raise UnsafeLoginState()
        point = (button.left + width // 2, button.top + height // 2)

        def verify_submit():
            self.guard()
            control = self.desktop.from_point(*point)
            if self.page_document_id(control) != self.document_id or not any(
                    item.element_info.control_type in ('Button', 'Hyperlink')
                    and label(item) in ('login', 'log in')
                    and item.is_enabled() and item.is_visible()
                    for item in self.auth.ancestors(control)):
                raise UnsafeLoginState()
            self.guard()

        def before_click():
            verify_submit()
            self.stage = 'image_submit_click'

        verify_submit()
        mouse.click(*point, gui=self.gui, guard=before_click)


def try_image_login(username, password, template, handle, *, recovery=None):
    stage = 'image_accessibility_setup'
    login = None
    try:
        if sys.platform != 'win32' or not handle or chrome_handle() != handle:
            return {'authenticated': False, 'reason': 'chrome_not_foreground'}
        import pyautogui
        from pywinauto import Desktop
        # Keep sign-in and post-click verification bound to the same window.
        desktop = Desktop(backend='uia')
        window = desktop.window(handle=handle).wrapper_object()
        login = ImageLogin(pyautogui, desktop, window,
                           lambda: chrome_handle() == handle,
                           Path(template))
        return login.run(username, password, recovery)
    except Exception as error:
        # Report the failed stage without exposing credentials or UI text.
        return {'authenticated': False, 'reason': 'image_login_stopped',
                'failure_stage': login.stage if login is not None else stage,
                'error_category': failure_category(error)}
