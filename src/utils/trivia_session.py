"""Check the foreground trivia page and hand human verification to the operator."""
import logging
import re
import sys
import time
from urllib.parse import urlparse

from src.utils.foreground_browser import is_chrome_foreground
from src.utils.trivia_auth import label

TRIVIA_URL = "https://www.wizard101.com/game/trivia"
logger = logging.getLogger("w101_bot")
CHALLENGE_TEXT = ("not a robot",
                  "verify you are human", "verify that you are human", "human verification",
                  "security check", "are you a robot", "verify you're human",
                  "cloudflare turnstile", "select all images")


def chrome_handle():
    if sys.platform != "win32" or not is_chrome_foreground():
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    return user32.GetForegroundWindow()


def restore_prompt(handle):
    """Recognize Chrome's native startup bubble from either side of its owner link."""
    if sys.platform != "win32" or not handle:
        return None
    import win32con
    import win32gui
    import win32process

    def owner_of(popup):
        owner = win32gui.GetWindow(popup, win32con.GW_OWNER)
        if (owner and win32gui.IsWindowVisible(popup)
                and win32gui.GetClassName(popup) == "Chrome_WidgetWin_1"
                and win32gui.GetWindowLong(popup, win32con.GWL_STYLE) & win32con.WS_POPUP
                and win32gui.GetClassName(owner) == "Chrome_WidgetWin_1"
                and win32process.GetWindowThreadProcessId(owner)[1]
                == win32process.GetWindowThreadProcessId(popup)[1]
                and win32gui.GetWindowText(popup) == "Restore pages?"):
            return owner

    def collect(popup, matches):
        try:
            if win32gui.GetWindow(popup, win32con.GW_OWNER) == handle and owner_of(popup) == handle:
                matches.append((handle, popup))
        except win32gui.error:
            pass  # A transient window closed during enumeration.

    try:
        owner = owner_of(handle)
        if owner:
            return owner, handle
        matches = []
        win32gui.EnumWindows(collect, matches)
        return matches[0] if matches else None
    except win32gui.error:
        return None


def _restore_close_button(owner, popup):
    """Return only the native X of the crash bubble on the trivia landing page."""
    if trivia_page(_window(owner)) is None:
        return None
    pane = _window(popup)
    info = pane.element_info
    if (info.handle != popup or info.control_type != "Pane" or info.name != "Restore pages?"
            or not pane.is_visible() or not pane.is_enabled()):
        return None
    controls = pane.descendants()
    if (any(c.element_info.control_type == "Document" for c in controls)
            or not any(c.element_info.class_name == "BubbleFrameView" for c in controls)
            or not any(c.element_info.control_type == "Text" and c.is_visible()
                       and c.element_info.name.replace("’", "'") == "Chrome didn't shut down correctly."
                       for c in controls)):
        return None
    buttons = [c for c in controls if c.element_info.control_type == "Button"]
    if (len(buttons) != 2 or any(c.element_info.process_id != info.process_id
                                or not c.is_enabled() or not c.is_visible() for c in buttons)
            or not any(c.element_info.class_name == "MdTextButton" and label(c) == "restore"
                       for c in buttons)):
        return None
    return next((c for c in buttons if c.element_info.class_name == "ImageButton"
                 and label(c) == "close"), None)


def wait_for_login_window(handle, *, initial=False, attempts=240, sleep=time.sleep):
    """Only before typing. Never direct keyboard input to a popup or another window."""
    if not handle:
        return None
    waiting = None
    attempted = False
    requested_close = False
    for attempt in range(attempts):
        prompt = restore_prompt(handle)
        if prompt:
            # Only resolve an initially foreground bubble to its browser.
            # Once fields have been found the original HWND is immutable.
            if initial and attempt == 0:
                handle = prompt[0]
            if not attempted and prompt[0] == handle and chrome_handle() in prompt:
                try:
                    close = _restore_close_button(*prompt)
                    if close is not None:
                        invoke = close.iface_invoke
                        if restore_prompt(handle) == prompt and chrome_handle() in prompt:
                            # An invocation can succeed even if UIA reports an error.
                            # Never try a second click or fall back to a shortcut.
                            attempted = True
                            invoke.Invoke()
                            requested_close = True
                            sleep(.2)
                            continue
                except Exception:
                    pass  # Never log provider text or act on an unrecognized prompt.
            reason = "Waiting for Chrome Restore pages"
        elif chrome_handle() != handle:
            reason = "Waiting for the original Chrome window"
        else:
            if requested_close:
                logger.info("Dismissed Chrome Restore pages")
            if waiting:
                logger.info("Original Chrome window is back")
            return handle
        if reason != waiting:
            logger.warning(reason)
            waiting = reason
        sleep(.5)
    return None


def _top_level(document):
    parent = document.parent()
    for _ in range(32):
        if parent is None or parent.element_info.control_type == "Window":
            return True
        if parent.element_info.control_type == "Document":
            return False
        parent = parent.parent()
    return False


def _in_document(control, document):
    parent = control.parent()
    for _ in range(32):
        if parent is None:
            return False
        if parent.element_info.control_type == "Document":
            return tuple(parent.element_info.runtime_id) == tuple(document.element_info.runtime_id)
        parent = parent.parent()
    return False


def trivia_page(window):
    pages = [doc for doc in window.descendants(control_type="Document")
             if doc.is_visible() and _top_level(doc)]
    if len(pages) == 1 and pages[0].iface_value.CurrentValue == TRIVIA_URL:
        return pages[0]
    return None


def _session_document(control, page):
    """Keep account and sign-out evidence together, even in an embedded site header."""
    parent = control.parent()
    for _ in range(32):
        if parent is None:
            return None
        if parent.element_info.control_type == "Document":
            identity = tuple(parent.element_info.runtime_id)
            if identity == tuple(page.element_info.runtime_id):
                return identity
            url = urlparse(parent.iface_value.CurrentValue)
            if url.scheme == "https" and url.netloc == "www.wizard101.com":
                return identity
            return None
        parent = parent.parent()
    return None


def _account_label(text, username):
    # Chrome sometimes exposes a whole greeting or account link as one name.
    # Match the full account, never a substring in another user's name.
    text = " ".join(text.split())
    return bool(re.fullmatch(
        r"(?:(?:welcome(?: back)?|hello|hi|username|logged in as|signed in as)[,:]?\s+)?"
        + re.escape(username.strip()) + r"[!.]?", text, re.IGNORECASE))


def _action(item):
    # An image or text node may carry the accessible name of an unlabeled link.
    for _ in range(4):
        if item is None or item.element_info.control_type == "Document":
            return None
        if item.element_info.control_type in ("Button", "Hyperlink"):
            return item if item.is_enabled() and item.is_visible() else None
        if item.element_info.control_type == "Image" and item.is_enabled():
            # Some image buttons expose Invoke directly. Inspect availability
            # only. The session check must never activate a sign-out control.
            try:
                if item.iface_invoke is not None:
                    return item
            except Exception as exc:
                if not isinstance(exc, AttributeError) and type(exc).__name__ != "NoPatternInterfaceError":
                    raise
        item = item.parent()
    return None


def page_state(window, username):
    """Inspect labels, not input values. Never click or type into a challenge."""
    page = trivia_page(window)
    if page is None:
        return "wrong_page"
    accounts, logouts = set(), set()
    login = False
    challenge = checked = False
    for item in page.descendants():
        role = item.element_info.control_type
        if role == "Edit" or not item.is_visible():
            continue
        name = label(item).replace("’", "'")
        # Include visible embedded challenge documents, even across origins.
        if (any(term in name for term in CHALLENGE_TEXT)
                or ("captcha" in name and role in ("CheckBox", "Dialog"))
                or "complete the captcha" in name):
            if role == "CheckBox":
                # Read the state the user set. Never click the human check.
                try:
                    if item.get_toggle_state() != 1:
                        return "captcha"
                except Exception:
                    return "captcha"
                checked = True
            elif role == "Dialog" or "select all images" in name or "security check" in name:
                return "captcha"
            else:
                challenge = True
        if role == "Document":
            url = urlparse(item.iface_value.CurrentValue)
            if any(term in (url.netloc + url.path).lower()
                   for term in ("recaptcha", "hcaptcha", "challenges.cloudflare.com")):
                if "/bframe" in url.path:
                    return "captcha"
                # A passive badge alone isn't a prompt. A visible checkbox
                # inside the anchor is checked separately above.
                if not url.path.endswith("/anchor"):
                    challenge = True
        if role not in ("Button", "Hyperlink", "Text", "Image", "Header", "Heading"):
            continue
        action_name = " ".join(name.split()).rstrip("!.").removesuffix(" button")
        if action_name in ("login", "log in", "sign in", "logout", "log out", "sign out", "signout"):
            action = _action(item)
            document = _session_document(action, page) if action is not None else None
            if document is not None:
                if action_name in ("login", "log in", "sign in"):
                    login = True
                else:
                    logouts.add(document)
        elif username and _account_label(item.element_info.name, username):
            document = _session_document(item, page)
            if document is not None:
                accounts.add(document)
    if challenge and not checked:
        return "captcha"
    if login and logouts:
        return "unconfirmed"
    if login:
        return "signed_out"
    # Manual sign-in without a configured username requires operator confirmation
    # as well as a positive logout control on the correct page.
    if logouts and (accounts & logouts or not username):
        return "verified"
    if logouts and not accounts:
        return "account_missing"
    if accounts and not logouts:
        return "logout_missing"
    return "unconfirmed"


def finish_login(window, handle, username):
    """Activate only the post-challenge Login control, without retyping credentials."""
    page = trivia_page(window)
    if page is None or not username:
        return False
    controls = [c for c in page.descendants()
                if c.element_info.control_type in ("Edit", "Button", "Hyperlink")
                and c.is_visible() and c.is_enabled() and _in_document(c, page)]
    users = [c for c in controls if c.element_info.control_type == "Edit"
             and not c.element_info.element.CurrentIsPassword and label(c) == "username"]
    passwords = [c for c in controls if c.element_info.control_type == "Edit"
                 and c.element_info.element.CurrentIsPassword]
    buttons = [c for c in controls if c.element_info.control_type in ("Button", "Hyperlink")
               and label(c) in ("login", "log in")]
    if len(buttons) != 1:
        return False
    if users or passwords:
        if len(users) != 1 or len(passwords) != 1 or users[0].iface_value.CurrentValue != username:
            return False
    elif buttons[0].element_info.control_type != "Button":
        # A standalone Login button can be the second step. A header link isn't.
        return False
    # No credential re-entry, password reads, or interaction with the CAPTCHA.
    invoke = buttons[0].iface_invoke
    if (page_state(window, username) != "signed_out"
            or page.iface_value.CurrentValue != TRIVIA_URL
            or not _in_document(buttons[0], page) or chrome_handle() != handle):
        return False
    invoke.Invoke()
    logger.info("Clicked second Login after CAPTCHA")
    return True


def _window(handle):
    from pywinauto import Desktop
    return Desktop(backend="uia").window(handle=handle).wrapper_object()


def wait_for_session(handle, username, *, allow_submit=False, sleep=time.sleep, attempts=16,
                     focus_attempts=240):
    """Require two consecutive positive checks. Navigation/focus changes reset them."""
    if not handle:
        return "wrong_window"
    previous, state = None, "unconfirmed"
    remaining = attempts
    missed = 0
    while remaining > 0:
        if previous is not None:
            sleep(0.5)
        try:
            if chrome_handle() != handle:
                state = "wrong_window"
            else:
                window = _window(handle)
                state = page_state(window, username)
                if chrome_handle() != handle:
                    state = "wrong_window"
                if allow_submit and state == previous == "signed_out":
                    allow_submit = False
                    if finish_login(window, handle, username):
                        state = "unconfirmed"
        except Exception:
            # UIA provider errors may include sensitive UI text.
            state = "unavailable"
        if allow_submit and state in ("captcha", "wrong_window"):
            # Keep waiting while the user solves it. No input or blind retries.
            previous = state
            continue
        if state == "wrong_window":
            # Focus changes (including browser popups) aren't failed checks.
            # Allow two minutes away from Chrome without switching windows.
            if focus_attempts <= 0:
                return state
            focus_attempts -= 1
            missed += 1
            if missed == 3:
                logger.warning("Waiting for the original Chrome window")
            previous = state
            continue
        if missed:
            if missed >= 3:
                logger.info("Original Chrome window is back")
            # A focus change invalidates any single positive observation.
            remaining = max(remaining, 2)
            missed = 0
        if state != previous:
            logger.info("Trivia session check (%s)", state)
        if state == "captcha" or state == previous == "verified":
            return state
        remaining -= 1
        previous = state
    return "unconfirmed" if state == "verified" else state
