"""Image-selected credential entry and Login submission."""
import logging
import random
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from src.utils.trivia_auth import ChromeLogin, UnsafeLoginState, label
from src.utils.trivia_session import chrome_handle

logger = logging.getLogger("w101_bot")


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
            raise UnsafeLoginState()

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

    def wait_for_field(self, validate):
        # Give the browser time to expose the field or settle keyboard focus.
        for attempt in range(16):
            try:
                return validate()
            except Exception as error:
                if attempt == 15 or not (
                        isinstance(error, UnsafeLoginState)
                        or type(error).__name__ in ('COMError', 'ElementNotAvailable')):
                    raise
                self.sleep(0.1)

    def field_target(self, box, region, password):
        # Convert the template region's center to a screen position.
        x, y, width, height = region
        point = (box.left + x + width // 2, box.top + y + height // 2)
        field_name = 'password' if password else 'username'

        def target():
            self.guard()
            control = self.desktop.from_point(*point)
            if (control.element_info.control_type != 'Edit'
                    or bool(control.element_info.element.CurrentIsPassword) != password):
                raise UnsafeLoginState()
            document_id = self.page_document_id(control)
            # Both credential fields must belong to the same document.
            if self.document_id is not None and document_id != self.document_id:
                raise UnsafeLoginState()
            return control, document_id

        self.stage = f'image_{field_name}_target'
        logger.info('Looking for %s field', field_name)
        control, self.document_id = self.wait_for_field(target)
        return control

    def field(self, control, value, password):
        field_name = 'password' if password else 'username'
        self.stage = f'image_{field_name}_focus'
        element = control.element_info.element

        def validate():
            self.guard()
            if (control.element_info.control_type != 'Edit'
                    or self.page_document_id(control) != self.document_id
                    or bool(element.CurrentIsPassword) != password):
                raise UnsafeLoginState()

        def focus():
            validate()
            self.guard()
            element.SetFocus()

        def focused():
            validate()
            if not element.CurrentHasKeyboardFocus:
                raise UnsafeLoginState()
            self.guard()

        # Only the username receives programmatic focus. The password must
        # receive focus from Tab, on the exact control identified beforehand.
        if not password:
            self.wait_for_field(focus)
        self.wait_for_field(focused)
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

    def run(self, username, password):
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
        box = self.unique(template)
        user_control = self.field_target(box, self.USER, False)
        password_control = self.field_target(box, self.PASSWORD, True)
        self.field(user_control, username, False)
        self.field(password_control, password, True)

        # Confirm the button image is still in the matched form.
        self.stage = 'image_submit_validation'
        x, y, width, height = self.BUTTON
        button = self.unique(template.crop((x, y, x + width, y + height)))
        if abs(button.left - (box.left + x)) > 2 or abs(button.top - (box.top + y)) > 2:
            raise UnsafeLoginState()
        point = (button.left + width // 2, button.top + height // 2)
        # Confirm Windows accessibility identifies the target as Login.
        control = self.desktop.from_point(*point)
        if self.page_document_id(control) != self.document_id or not any(
                item.element_info.control_type in ('Button', 'Hyperlink')
                and label(item) in ('login', 'log in')
                and item.is_enabled() and item.is_visible()
                for item in self.auth.ancestors(control)):
            raise UnsafeLoginState()
        self.guard()
        self.gui.click(*point)
        return {'authenticated': False, 'reason': 'image_login_submitted'}


def try_image_login(username, password, template, handle):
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
        return login.run(username, password)
    except Exception:
        # Report the failed stage without exposing credentials or UI text.
        return {'authenticated': False, 'reason': 'image_login_stopped',
                'failure_stage': login.stage if login is not None else stage,
                'error_category': 'image_or_focus_guard'}
