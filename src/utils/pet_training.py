"""Guide-directed training, using one guarded game window throughout."""
from dataclasses import dataclass
import re
import time

import cv2
import numpy as np

from src.navigation import NavigationGame, navigate
from src.navigation.pavilion import GRUMPY_GOBBLERS
from src.navigation.vision import _candidates, _ink, _near
from src.pet_builds import ATTRIBUTES
from src.pet_collection import AGES, Pet, _conflict, load_collection
from src.utils.pet_menu import (Unreadable, _lines, _number_mask, _read_number, find_panel,
                                read_key, training_icons)
from src.utils.pet_scan import GameBook


class PavilionGame(GameBook, NavigationGame):
    """Shared book, movement and interaction guards for pet destinations."""

    def interact(self):
        import pyautogui
        import win32api
        import win32con
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in
               (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                win32con.VK_LWIN, win32con.VK_RWIN, *map(ord, "XMWASD"))):
            raise RuntimeError("Release the keyboard and try again.")
        self.wait(0)
        pyautogui.press("x", _pause=False)


class TrainingGame(PavilionGame):
    stopped_message = "Training stopped."


def saved_target(path, data):
    target = Pet.decode(data)
    if (AGES[target.age] >= 5 or
            [p for p in load_collection(path) if p.key == target.key] != [target]):
        raise Unreadable("The training target changed. Reopen the Guide and try again.")
    return target


def verify_pet(target, pet):
    if (target.key != pet.key or target.age != pet.age or target.caps != pet.caps
            or AGES[pet.age] >= 5 or _conflict(target, pet) or pet.xp is None or pet.xp >= pet.xp_max
            or ("Unknown" not in (pet.socket, target.socket) and pet.socket != target.socket)):
        raise Unreadable(f"Couldn’t verify {target.name} against the Guide. Rescan this pet.")


def equip_target(game, target, report):
    """Use the direct switch once. The open hand must never receive a click."""
    first = game.open_talents(report)
    report(f"Looking for {target.name}…")
    menu, key = game.read(initial=first, reader=read_key)
    seen = set()
    while key != target.key:
        if key in seen or len(seen) >= 100:
            raise Unreadable(f"Couldn’t find {target.name} in Pets.")
        seen.add(key)
        game.click(menu, "next", quick=True)
        menu, key = game.read(previous=key, reader=read_key, interval=.03)
    report(f"Verifying {target.name} · Page {len(seen) + 1}")
    menu, pet = game.read(initial=menu)
    verify_pet(target, pet)
    if not menu.equipped():
        report(f"Equipping {target.name}…")
        game.click(menu, "equip", quick=True)
        deadline = game.clock() + 4
        while game.clock() < deadline:
            menu, current = game.read(interval=.03)
            verify_pet(pet, current)
            if menu.equipped():
                pet = current
                break
        else:
            raise Unreadable(f"Couldn’t confirm the switch to {target.name}. Check Pets.")
    report(f"{pet.name} equipped · {pet.experience_label}")
    game.press_pets()
    return pet


def _gobblers_panel(frame):
    """Register the title, level selector and strength field at game UI scale."""
    icons = training_icons()
    ink = _ink(frame)
    for s, center in _candidates(ink, icons["title"]):
        score, (x, y) = _near(ink, icons["title"], s, center, 6)
        if score < .53:
            continue
        # The two headers span the panel vertically, independent of screen size.
        score, (u, v) = _near(ink, icons["level"], s, (x - 3*s, y + 692*s), 45*s)
        if score < .68 or abs(u - x) > 10*s:
            continue
        scale = (v - y) / 692
        if abs(scale - s) > .06*s:
            continue
        score, (x, y) = _near(ink, icons["title"], scale, (x, y), 6)
        if score < .70:
            continue
        score, _ = _near(ink, icons["strength"], scale, (x + 152*scale, y + 116*scale), 6)
        if score < .68:
            continue
        left, top = round(x), round(y)
        right, bottom = round(x + 533*scale), round(y + 685*scale)
        if right > frame.shape[1] or bottom > frame.shape[0]:
            continue
        panel = cv2.resize(frame[top:bottom, left:right], (533, 685), interpolation=cv2.INTER_CUBIC)
        return panel, x, y, scale
    return None


def _stats(panel):
    dark = cv2.inRange(panel, (0, 0, 0), (75,) * 3)
    fields = [_number_mask(dark[94+i*93:134+i*93, 290:512]) for i in range(5)]
    return tuple(_read_number(label, text, field)
                 for label, text, field in zip(ATTRIBUTES, _lines(fields), fields))


def gobblers_stats(frame):
    result = _gobblers_panel(frame)
    return _stats(result[0]) if result else None


@dataclass(frozen=True)
class SkipOffer:
    point: tuple
    energy: int
    cap: int
    cost: int
    stats: tuple


def _skip_text(button):
    # Hover turns both the label and price white and lights up a yellow frame.
    # Use the dominant lettering color for both fields, excluding the frame.
    yellow = cv2.inRange(button, (0, 180, 205), (160, 255, 255))
    white = cv2.inRange(button, (205,)*3, (255,)*3)
    return max((yellow, white), key=lambda mask: cv2.countNonZero(mask[5:-5, 14:221]))


def skip_offer(frame):
    result = _gobblers_panel(frame)
    if not result:
        return None
    panel, x, y, scale = result
    # Offsets from the Grumpy Gobblers title. Never use a fixed screen point.
    def crop(left, top, width, height):
        return cv2.warpAffine(frame, np.float32([[scale, 0, x+left*scale], [0, scale, y+top*scale]]),
                              (width, height), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)

    reading = cv2.inRange(crop(-437, 258, 299, 47), (0,)*3, (75,)*3)
    text = _skip_text(crop(-164, 938, 283, 47))
    cost, balance, label, price = _lines([reading[:, :60], reading[:, 129:], text[:, :221], text[:, 228:]])
    pair = re.fullmatch(r"(\d{1,3})/(\d{1,3})", balance.replace(" ", ""))
    if (not pair or label.upper().replace(" ", "") != "SKIPGAME" or cost != price
            or not re.fullmatch("[1-9][0-9]?", cost)):
        raise Unreadable("Couldn’t verify Skip Game, its price and the available energy.")
    value, cap = map(int, pair.groups())
    if not 0 <= value <= cap or not cap:
        raise Unreadable("Invalid Grumpy Gobblers energy reading.")
    return SkipOffer((round(x), round(y+961*scale)), value, cap, int(cost), _stats(panel))


def check_offer(offer, pet, budget, completed=0):
    if offer is None or offer.stats != tuple(zip(pet.trained, pet.caps)):
        raise Unreadable(f"Couldn’t confirm {pet.name} at Grumpy Gobblers.")
    if budget.cost != offer.cost or offer.cost != 2*(AGES[pet.age]+1):
        raise Unreadable("The displayed skip cost doesn’t match the training plan.")
    return budget.remaining(completed, offer.energy, offer.cap, time.time())


def preview_batch(game, pet, budget):
    """Reconcile the Guide allowance with the actual post-switch energy cap."""
    offer = skip_offer(game.frame())
    count = check_offer(offer, pet, budget)
    unit = "run" if count == 1 else "runs"
    return f"{count} {unit} available · {offer.energy}/{offer.cap} energy · {offer.cost} per skip."


def skip_once(game, pet, budget, report, charged):
    """Exactly one paid click. No retries, feeding, or further game input."""
    report("Checking the skip price and garden reserve…")
    offer = skip_offer(game.frame())
    if not check_offer(offer, pet, budget):
        raise Unreadable("No skip available after reserving energy for the garden.")
    target = tuple(a+b for a, b in zip(game.area, offer.point))
    game.move(target, seconds=.12)
    game.wait(.12)
    live = skip_offer(game.frame())
    if live != offer or not check_offer(live, pet, budget):
        raise Unreadable("The skip offer or energy changed. No skip clicked.")
    report(f"Skipping once for {pet.name} · {live.cost} energy")
    game._click_at_cursor(target)
    # Account for a possible charge even if a later check or the worker fails.
    charged(live.energy, live.cost)
    game._confirm_release("Skip Game")


def prepare_training(game, target, report, trace):
    # Travel first so an unreachable destination never changes the equipped pet.
    navigate(game, GRUMPY_GOBBLERS, report=report, trace=trace)
    pet = equip_target(game, target, report)
    report("Checking the Grumpy Gobblers prompt…")
    for _ in range(15):
        game.wait(.12)
        frame = game.frame()
        if find_panel(frame) is None and GRUMPY_GOBBLERS.arrived(frame):
            game.interact()
            break
    else:
        raise Unreadable("The Grumpy Gobblers prompt disappeared. Move closer and try again.")
    report(f"Checking {pet.name}’s stats at level selection…")
    reason = "Couldn’t verify Grumpy Gobblers level selection."
    for _ in range(12):
        game.wait(.15)
        try:
            stats = gobblers_stats(game.frame())
        except Unreadable:
            reason = "Couldn’t read all five stats at level selection."
            continue
        if stats is None:
            continue
        if stats != tuple(zip(pet.trained, pet.caps)):
            raise Unreadable(f"The Grumpy Gobblers stats don’t match {pet.name}. Check the equipped pet.")
        report(f"Verified {pet.name} at Grumpy Gobblers.")
        return pet
    raise Unreadable(reason)
