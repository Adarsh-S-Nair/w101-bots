"""Wait for sustained fresh frames while preserving the caller's input guards."""
import logging
import time

import cv2
import numpy as np

log = logging.getLogger("w101_bot")


class RecoveryTimeout(RuntimeError):
    """The game did not resume rendering steadily within the allowed time."""


def wait_for_responsive_frames(capture, wait, is_clear, *, timeout=65, start=None, clock=time.monotonic):
    """Require a clear view and two seconds of consistent motion before further input."""
    if start is None:
        start = clock()
    last = next_sample = clock()
    previous = None
    fresh = 0
    samples = 0
    next_report = last + 5
    steady_since = None
    while clock() - start < timeout:
        # Capture time counts toward the sampling interval on large displays.
        wait(max(.025, next_sample - clock()))
        next_sample = clock() + .15
        frame = capture()
        now = clock()
        if now - start >= timeout:
            break
        # Duplicate frames cannot prove recovery, and camera cuts reset the check.
        current = frame[::4, ::4]
        change = (np.mean(cv2.absdiff(previous, current).max(axis=2) > 10)
                  if previous is not None else 0)
        clear = is_clear(frame)
        samples += 1
        if clear and now - last <= .45 and .0008 <= change <= .36:
            if steady_since is None:
                steady_since = now
            fresh += 1
            elapsed = now - steady_since
            if elapsed >= 2 and fresh >= 8 and (fresh-1)/elapsed >= 3.5:
                log.info("Garden responsive after %.1fs (%d fresh samples)", now-start, fresh)
                return
        else:
            fresh = 0
            steady_since = None
        if now >= next_report:
            log.info("Garden recovery elapsed=%.1fs samples=%d clear=%s consecutive=%d "
                     "interval=%.3fs changed=%.4f", now-start, samples, clear, fresh, now-last, change)
            next_report = now + 5
        previous = current if clear else None
        last = now
    raise RecoveryTimeout("Garden recovery not confirmed. No further clicks.")
