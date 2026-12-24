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


def dismiss_crown_shop(check_cancel, *, session=None, polls=1):
    """Return the cleared frame after one close, or None when no shop appeared."""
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

    def guard():
        current, _, point = read()
        if not point or max(abs(a-b) for a, b in zip(point, target)) > 3 or not current.current():
            raise ShopBlocked("Crown Shop close button changed")

    log.info("Closing verified Crown Shop")
    mouse.click(frame.area[0]+target[0], frame.area[1]+target[1], guard=guard)
    clear = 0
    for _ in range(15):
        time.sleep(.15)
        frame, visible, _ = read()
        clear = 0 if visible else clear + 1
        if clear == 2:
            log.info("Crown Shop closed and verified")
            return frame
    raise ShopBlocked("Crown Shop still open")
