"""Dismiss only the verified Crown Shop in the foreground Wizard101 client."""
import logging
import time

import cv2 as cv

from src.utils import mouse
from src.utils.game_capture import observe_window
from src.utils.garden_reentry import _icon


log = logging.getLogger("w101_bot")


class ShopBlocked(RuntimeError):
    pass


def shop_header(pixels):
    """Return (title visible, close center). A title alone never authorizes input."""
    height, width = pixels.shape[:2]
    for scale in (1, .75, .5, 1.25, .625, .875):
        title = _icon("crown_shop", scale)
        h, w = title.shape[:2]
        if height < h or width // 2 < w:
            continue
        matches = cv.matchTemplate(pixels[:, :width//2], title, cv.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv.minMaxLoc(matches)
        if score < .86:
            continue
        # The red X is on the same row, 1735 UI pixels from the title's left edge.
        # Restrict the match to the header, away from shop items and other dialogs.
        close = _icon("close_crown_shop", scale)
        ch, cw = close.shape[:2]
        left = x + round(1735 * scale) - 16
        top = max(0, y - 12)
        region = pixels[top:y+ch+14, left:left+cw+32]
        if region.shape[0] >= ch and region.shape[1] >= cw:
            matches = cv.matchTemplate(region, close, cv.TM_CCOEFF_NORMED)
            _, score, _, (dx, dy) = cv.minMaxLoc(matches)
            if score >= .82:
                return True, (left + dx + cw//2, top + dy + ch//2)
        return True, None
    return False, None


def _press_close(point, window, check_pointer):
    """Let the game sample the down state, as the Pets book does."""
    import win32api
    import win32con
    import win32gui

    check_pointer()
    if (win32gui.WindowFromPoint(point) != window
            or win32api.GetSystemMetrics(win32con.SM_SWAPBUTTON)):
        raise ShopBlocked("Crown Shop close button unavailable")
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    try:
        time.sleep(.09)
    finally:
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def _options_visible(frame):
    # Recognize the paired Quit and Idle labels. Never click either control.
    from src.utils.garden_exit import control

    pixels = frame.capture((0, 0, frame.width, frame.height))
    if pixels is None:
        raise ShopBlocked("Crown Shop view unavailable")
    return control(cv.cvtColor(pixels, cv.COLOR_BGR2GRAY), "quit") is not None


def dismiss_crown_shop(check_cancel, *, session=None, polls=1):
    """Return the cleared frame after dismissal, or None when no shop appeared."""
    original = None

    def read():
        nonlocal original
        check_cancel()
        _, frame = observe_window()
        if (frame is None or (session and frame.session != session)
                or (original and (frame.window, frame.session, frame.area) != original)):
            raise ShopBlocked("Wizard101 window unavailable")
        original = frame.window, frame.session, frame.area
        strip = frame.capture((0, 0, frame.width, min(frame.height, max(120, frame.height//5))))
        if strip is None:
            raise ShopBlocked("Crown Shop view unavailable")
        visible, target = shop_header(strip)
        return frame, visible, target

    # The shop may arrive after the HUD, or its controls may still be animating.
    for attempt in range(polls):
        if attempt:
            time.sleep(.2)
        frame, visible, target = read()
        if visible:
            break
    else:
        return None

    for _ in range(6):
        if target:
            break
        time.sleep(.15)
        frame, visible, target = read()
    if not target:
        raise ShopBlocked("Crown Shop close button unverified")

    def same_button(point):
        return point is not None and max(abs(a-b) for a, b in zip(point, target)) <= 3

    def verify_close():
        current, _, point = read()
        if not same_button(point) or not current.current():
            raise ShopBlocked("Crown Shop close button changed")
        return current

    point = frame.area[0]+target[0], frame.area[1]+target[1]
    check_pointer = mouse.move_to(*point)
    clicked = False
    # The X can change appearance while the shop loads or the pointer enters it.
    # Give it a moment to settle, but never click a remembered position.
    for attempt in range(5):
        time.sleep(.08 if not attempt else .12)
        current, visible, close = read()
        check_pointer()
        if not current.current():
            raise ShopBlocked("Wizard101 window unavailable")
        if same_button(close):
            log.info("Closing verified Crown Shop")
            _press_close(point, frame.window, check_pointer)
            clicked = True
            break
        if not attempt:
            log.info("Rechecking Crown Shop X after hover: title=%s, expected=%s, found=%s",
                     visible, target, close)
    else:
        if not visible:
            raise ShopBlocked("Crown Shop close button changed")
        # A hover highlight can hide the X or shift its apparent center.
        # Move along the header without clicking. Only a fresh match of the
        # original X off hover permits the normal Escape recovery below.
        log.info("Rechecking Crown Shop close button off hover")
        check_pointer = mouse.move_to(point[0]-100, point[1])
        time.sleep(.15)

    def escape(current):
        import pyautogui

        check_cancel()
        check_pointer()
        if not current.current():
            raise ShopBlocked("Wizard101 window unavailable")
        pyautogui.press("esc")

    def wait_for_close():
        clear = 0
        for _ in range(15):
            time.sleep(.15)
            frame, visible, _ = read()
            clear = 0 if visible else clear + 1
            if clear == 2:
                return frame
        return None

    frame = wait_for_close() if clicked else None
    if frame is None:
        # The hover obscured the X or the game ignored the press. Never
        # click through a closing shop or send Escape on a title alone.
        current = verify_close()
        log.info("Using Escape for verified Crown Shop")
        escape(current)
        frame = wait_for_close()
        if frame is None:
            raise ShopBlocked("Crown Shop still open")
        # Escape can open Options as it dismisses the shop. Only send a
        # second Escape if that menu is actually present and stable.
        if _options_visible(frame):
            time.sleep(.15)
            frame, visible, _ = read()
            if visible or not _options_visible(frame):
                raise ShopBlocked("Crown Shop recovery screen changed")
            log.info("Closing verified Options after shop dismissal")
            escape(frame)
            time.sleep(.5)
            frame, visible, _ = read()
            if visible or _options_visible(frame):
                raise ShopBlocked("Crown Shop recovery did not clear Options")
    log.info("Crown Shop closed and verified")
    return frame
