"""Bounded scan of the Pets book. No hatching, feeding, equipping or inventory edits."""
from dataclasses import replace
import math
import time

import cv2
import numpy as np

from src.utils.focused_game import FocusedGame
from src.utils.garden_cursor import InputStop, PointerInterrupted, guarded_cursor
from src.utils.garden_reentry import spellbook_scale
from src.utils.pet_menu import Unreadable, find_panel, locate, portrait_png, read_menu


def _same_reading(left, right):
    if not left.has_xp or not right.has_xp:
        left = replace(left, xp=right.xp, xp_max=right.xp_max, xp_maxed=right.xp_maxed)
    return left == right


def combine(normal, expanded):
    if (not expanded.pool or normal.pool or set(expanded.talents) != set(normal.talents) or
            not _same_reading(replace(expanded, pool=(), socket=normal.socket, talents=normal.talents), normal)):
        raise Unreadable("The two views show different pets. Reopen the Pets page.")
    if not normal.has_xp:
        normal = replace(normal, xp=expanded.xp, xp_max=expanded.xp_max, xp_maxed=expanded.xp_maxed)
    return replace(normal, pool=expanded.pool)


def import_images(paths, report):
    records = {}
    for i, path in enumerate(paths):
        report(f"Reading screenshot {i+1} of {len(paths)}")
        frame = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise Unreadable(f"Image {i+1} could not be opened.")
        try:
            pet = read_menu(locate(frame))
        except ValueError as exc:
            raise Unreadable(f"Image {i+1} · {exc}") from exc
        prior = records.get(pet.key)
        if prior and prior != pet:
            pet = combine(prior, pet) if pet.pool else combine(pet, prior)
        records[pet.key] = pet
    return list(records.values())


def scan(view, report, limit=100, *, known=()):
    for pet, _ in scan_pages(view, report, limit, known=known):
        yield pet


def _read_views(view, report, menu, pet, prior, *, require_both=False):
    """Return the merged record and the actual page left on screen for Next."""
    if menu.expanded and not require_both:
        if pet.socket != "Unknown":
            return pet, menu, pet
        if prior and prior.socket != "Unknown" and prior.matches_full_view(pet):
            return replace(pet, socket=prior.socket), menu, pet
    step = "Checking jewel socket" if menu.expanded else "Reading Full Talent View"
    report(f"{pet.name} · {step}…")
    view.click(menu, "toggle")
    other_menu, other = view.read(expanded=not menu.expanded)
    combined = combine(other, pet) if menu.expanded else combine(pet, other)
    return combined, other_menu, other


def scan_pages(view, report, limit=100, *, known=()):
    """Read the visible side first, switching at most once per new pet."""
    seen = set()
    saved = {pet.key: pet for pet in known}
    report("Reading the first pet…")
    menu, current = view.read()
    started_full = menu.expanded
    first = current
    first_record = None
    while True:
        if menu.expanded != bool(current.pool):
            raise Unreadable("Couldn’t confirm the current talent view.")
        if current.key in seen:
            if len(seen) < 2 or current.key != first.key:
                raise Unreadable("The next pet is ambiguous. Check for duplicate names or a stuck arrow.")
            if current.pool and current.pool != first_record.pool:
                raise Unreadable("The first pet's talent pool changed. Check for duplicate names.")
            if menu.expanded != started_full:
                # Confirm the wrap across views before restoring the original
                # page. This is the only restoration during the entire scan.
                if started_full:
                    combine(current, first)
                else:
                    combine(first, current)
                report("Restoring the original talent view…")
                view.click(menu, "toggle")
                _, current = view.read(expanded=started_full)
            if not _same_reading(current, first):
                raise Unreadable("The first pet changed. Check for duplicate names.")
            return
        if len(seen) >= limit:
            raise Unreadable("Scan limit reached. Review the pets already read.")
        pet, menu, visible = _read_views(view, report, menu, current, saved.get(current.key))
        if not seen:
            first_record = pet
        seen.add(pet.key)
        yield pet, menu
        report(f"{pet.name} · Moving to the next pet…")
        view.click(menu, "next")
        report("Checking the next page…")
        menu, current = view.read(expanded=menu.expanded, previous=visible)


class GameBook(FocusedGame):
    stopped_message = "Scan stopped."

    def __init__(self, canceled=lambda: False, *, report=lambda message: None, expected_session=None):
        super().__init__(canceled, report=report, expected_session=expected_session)
        self.recoveries = 0
        self.recovered_on_page = False

    def _recover_cursor(self, error, stage):
        """Reacquire only an idle pointer still inside the original game."""
        import win32gui
        self.check()
        shift = f" by {round(math.hypot(*error.delta))} px" if error.delta else ""
        reason = f"Pointer shifted{shift} {stage}."
        if not self.pause_on_motion and (self.recovered_on_page or self.recoveries >= 3):
            raise RuntimeError(f"{reason} Repeated movement stopped the scan.") from error
        self.report(f"{reason} Waiting for the mouse to settle…")
        while True:
            self._wait_for_cursor(self.report, recovering=True)
            point, move, wait = guarded_cursor(self)
            x, y, w, h = self.area
            if (not (x <= point[0] < x+w and y <= point[1] < y+h) or
                    win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) != self.window):
                raise RuntimeError("The pointer left Wizard101. Stopped.") from error
            try:
                wait(0)
                break
            except PointerInterrupted:
                if not self.pause_on_motion:
                    raise
        self.move, self.wait = move, wait
        self.recovered_on_page = True
        self.recoveries += 1
        self.report("Mouse settled. Checking the game again…")

    def open_talents(self, report):
        """Prepare the first page only. Never retoggle Pets during a slow load or OCR retry."""
        report("Checking the Pets panel…")
        deadline = time.monotonic() + 5
        opened = selected = False
        hud_frames = 0
        delay = 0
        reason = "Enter the world and leave the spellbook visible, then scan again."
        while time.monotonic() < deadline:
            try:
                if delay:
                    self.wait(delay)
                frame = self.frame()
            except PointerInterrupted as exc:
                # The game can reposition the pointer as the book appears.
                # Keep both input flags so recovery only repeats observation.
                if not opened and not self.pause_on_motion:
                    raise
                self._recover_cursor(exc, "while opening Pets")
                deadline = time.monotonic() + 5
                hud_frames = 0
                continue
            delay = .12
            menu = find_panel(frame)
            if menu is not None:
                if menu.tab == "talents":
                    return menu
                # Seeing the book even once rules out using its toggle shortcut.
                opened = True
                reason = "Couldn’t confirm Talents. Select it in Pets and scan again."
                if menu.tab == "derby" and not selected:
                    report("Selecting Talents…")
                    self.click(menu, "talents")
                    selected = True
                    if self.pause_on_motion:
                        deadline = time.monotonic() + 5
            elif not opened:
                h, w = frame.shape[:2]
                hud = spellbook_scale(frame[2*h//3:, 2*w//3:])
                hud_frames = hud_frames + 1 if hud else 0
                if hud_frames >= 2:
                    report("Opening Pets…")
                    try:
                        self.press_pets()
                    except PointerInterrupted as exc:
                        # The shortcut's guard runs before sending the key.
                        if not self.pause_on_motion:
                            raise
                        self._recover_cursor(exc, "before opening Pets")
                        deadline = time.monotonic() + 5
                        hud_frames = 0
                        continue
                    opened = True
                    reason = "Pets didn’t open. Close chat or other menus and try again."
        raise Unreadable(reason)

    def press_pets(self):
        import pyautogui
        import win32api
        import win32con
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in
               (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                win32con.VK_LWIN, win32con.VK_RWIN, ord("I"))):
            raise RuntimeError("Release the keyboard and scan again.")
        self.wait(0)
        pyautogui.press("i", _pause=False)

    def read(self, expanded=None, previous=None, *, initial=None, reader=None, interval=.15):
        """Reuse a verified page when available. Retries always capture a fresh frame."""
        end = time.monotonic() + 4
        reason = "The Pets page didn’t change. Check the arrow and try again."
        while time.monotonic() < end:
            try:
                if initial is not None:
                    menu, initial = initial, None
                    self.wait(0)
                else:
                    self.wait(interval)
                    menu = locate(self.frame())
                if expanded is not None and menu.expanded != expanded:
                    reason = "The talent view didn’t change. Leave the full Pets page visible."
                    continue
                reading = (reader or read_menu)(menu)
                if reading != previous:
                    self.recovered_on_page = False
                    return menu, reading
            except PointerInterrupted as exc:
                self._recover_cursor(exc, "while reading the page")
                end = time.monotonic() + 4
            except Unreadable as exc:
                reason = str(exc)
        raise Unreadable(reason)

    def verify_hover(self, menu, action, point):
        # A frame partway through the zoom may match neither icon. Resample once
        # only if the book and pet stayed put. Never retry the click itself.
        for delay in (.045, .12):
            self.wait(delay)
            live = find_panel(self.frame())
            if live is None or live.origin != menu.origin or live.scale != menu.scale:
                raise Unreadable("The Pets panel moved or was covered. Leave the whole book visible.")
            if (live.expanded != menu.expanded or
                    cv2.absdiff(menu.image[70:120, 725:1128], live.image[70:120, 725:1128]).mean() > 6):
                raise Unreadable("The pet or talent view changed before the click.")
            if action == "equip":
                for region in (np.s_[157:207, 742:1130], np.s_[222:342, 805:1195],
                               np.s_[424:850, 958:1182], np.s_[414:738, 55:490]):
                    if cv2.absdiff(menu.image[region], live.image[region]).mean() > 2:
                        raise Unreadable("The selected pet changed before equipping.")
            try:
                current = live.control(action, before_hover=menu)
            except Unreadable as exc:
                reason = str(exc)
                continue
            if current != point:
                raise Unreadable("The control moved before the click.")
            return
        raise Unreadable(reason)

    def _confirm_release(self, action):
        """Right after our own mouse-up, wait in place for Windows to show left-up."""
        started = time.monotonic()
        delayed = False
        while True:
            try:
                self.wait(0)
                break
            except InputStop as exc:
                if exc.control != InputStop.LEFT:
                    raise
                if time.monotonic() - started >= .06:
                    raise InputStop(InputStop.LEFT, reason=f"Left mouse button still down after {action} click.") from exc
                delayed = True
                time.sleep(.005)
            except PointerInterrupted as exc:
                if not self.pause_on_motion:
                    raise
                self._recover_cursor(exc, f"after the {action} click")
                return
        if delayed:
            ms = round((time.monotonic() - started) * 1000)
            self.report(f"Mouse release confirmed after {ms} ms · {action}")

    def _click_at_cursor(self, target):
        import win32api
        import win32con
        import win32gui
        self.wait(0)
        if win32gui.GetAncestor(win32gui.WindowFromPoint(target), 2) != self.window:
            raise RuntimeError("Another window covers the control.")
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        try:
            time.sleep(.055)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)

    def click(self, menu, action, *, quick=False):
        point = menu.control(action)
        target = tuple(a + b for a, b in zip(self.area, point))
        # Only the approach can be retried. Recheck the original pet, view,
        # control and exact endpoint before the single mouse-down below.
        while True:
            try:
                self.move(target, seconds=.12 if quick else None)
                self.verify_hover(menu, action, point)
                # The last pointer check is inside this call, before mouse-down.
                self._click_at_cursor(target)
                break
            except PointerInterrupted as exc:
                self._recover_cursor(exc, f"before the {action} click")
        # Leave the hover area before reading. For a header search, stay just
        # above the arrow instead of crossing the book between every page.
        nearby = quick and action == "next"
        x, y = (1174, 32) if nearby else (575, 612)
        try:
            self._confirm_release(action)
            self.move((self.area[0] + round(menu.origin[0] + x*menu.scale),
                       self.area[1] + round(menu.origin[1] + y*menu.scale)),
                      seconds=.06 if nearby else .12 if quick else None)
        except PointerInterrupted as exc:
            # Mouse-up was already sent. The caller must confirm the page
            # change before any further input, even if the click was ignored.
            self._recover_cursor(exc, f"after the {action} click")
