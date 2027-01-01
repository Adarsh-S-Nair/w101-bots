"""Guide-directed training, using one guarded game window throughout."""
from dataclasses import dataclass, replace
import re
import time

import cv2
import numpy as np

from src.navigation import NavigationGame, navigate
from src.navigation.engine import MissingPlayerMarker
from src.navigation.pavilion import GRUMPY_GOBBLERS
from src.navigation.pavilion_travel import leave_hatchery, reach_pavilion
from src.navigation.vision import _candidates, _ink, _near
from src.pet_builds import ATTRIBUTES
from src.pet_collection import AGES, Pet, _conflict, check_talent_reading, learned_talent, load_collection
from src.utils.garden_cursor import PointerInterrupted
from src.utils.pet_menu import (Unreadable, _lines, _number_mask, _read_number, find_panel,
                                read_key, training_icons)
from src.utils.pet_scan import GameBook, _read_views
from src.utils.pet_snacks import FEED, REWARD, SNACKS, choose, find_reveal, locate, read_reveal, reveal_close


class TalentCheck(Unreadable):
    """Never replay a feed. Require a verified reveal before another skip."""

    def __init__(self, message="Pet may have aged up. Check Talents.", *, panel=None, snack=None):
        super().__init__(message)
        self.panel = panel
        self.snack = snack


def _pause(game, error, stage):
    # Kiosk and Backpack also use some of these helpers. They keep their
    # own stop rules, especially around purchases.
    if getattr(game, "pause_on_motion", False) is not True:
        raise error
    game._recover_cursor(error, stage)


def training_wait(game, delay=0):
    """Return false after a pause so callers can discard stale observations."""
    try:
        game.wait(delay)
    except PointerInterrupted as exc:
        _pause(game, exc, "during training")
        return False
    return True


def training_frame(game, delay=0):
    """Retry observation only. Never replay the input that led to this screen."""
    while True:
        try:
            if delay:
                game.wait(delay)
            return game.frame()
        except PointerInterrupted as exc:
            _pause(game, exc, "while checking the training screen")


def capture_reveal(game, folder):
    """Observe only the same foreground game. No desktop fallback or further input."""
    from src.utils.game_capture import observe_window

    saved = 0
    for delay in (0, .8, 1.6):
        training_wait(game, delay)
        _, frame = observe_window()
        if not frame or frame.session != game.session or frame.window != game.window:
            raise Unreadable("Wizard101 changed during the level-up.")
        pixels = frame.capture((0, 0, frame.width, frame.height))
        if not frame.current():
            raise Unreadable("Wizard101 lost focus during the level-up.")
        if pixels is None:
            continue
        try:
            ok, data = cv2.imencode(".png", pixels)
            if ok:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"reveal-{saved+1}.png").write_bytes(data.tobytes())
                saved += 1
        except (OSError, cv2.error):
            # Diagnostics are optional. Only live observations authorize input.
            continue
    return saved


class PavilionGame(GameBook, NavigationGame):
    """Shared book, movement and interaction guards for pet destinations."""

    def interact(self):
        self._tap("x")

    def _tap(self, key):
        import pyautogui
        import win32api
        import win32con
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in
               (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                win32con.VK_LWIN, win32con.VK_RWIN, win32con.VK_HOME, *map(ord, "BCHXMWASD"))):
            raise RuntimeError("Release the keyboard and try again.")
        self.wait(0)
        pyautogui.press(key, _pause=False)


class TrainingGame(PavilionGame):
    stopped_message = "Training stopped."
    pause_on_motion = True
    allowed_keys = NavigationGame.allowed_keys + ("s", "h")

    def home(self):
        self._tap("home")

    def open_talents(self, report):
        menu = super().open_talents(report)

        def fresh_page():
            live = find_panel(training_frame(self))
            if (live is None or live.tab != "talents" or
                    live.origin != menu.origin or live.scale != menu.scale):
                raise Unreadable("The Pets panel changed. Leave Talents visible and try again.")
            return live

        # Clear tooltips before reading the first pet. Only retry the move
        # after the same book is visible again, never the Pets shortcut.
        x, y = menu.origin
        target = (self.area[0] + x + round(575 * menu.scale),
                  self.area[1] + y + round(612 * menu.scale))
        while True:
            try:
                self.move(target, seconds=.12)
                self.wait(.15)
                return fresh_page()
            except PointerInterrupted as exc:
                self._recover_cursor(exc, "while clearing the first pet’s tooltips")
                fresh_page()


def saved_target(path, data, *, checking=False):
    target = Pet.decode(data)
    if ((not checking and AGES[target.age] >= 5) or
            [p for p in load_collection(path) if p.key == target.key] != [target]):
        raise Unreadable("The training target changed. Reopen the Guide and try again.")
    return target


def verify_pet(target, pet):
    if (target.key != pet.key or target.age != pet.age or target.caps != pet.caps
            or AGES[pet.age] >= 5 or _conflict(target, pet) or pet.xp is None or pet.xp >= pet.xp_max
            or ("Unknown" not in (pet.socket, target.socket) and pet.socket != target.socket)):
        raise Unreadable(f"Couldn’t verify {target.name} against the Guide. Rescan this pet.")


def _find_pet(game, target, report):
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
    return game.read(initial=menu)


def equip_target(game, target, report):
    """Use the direct switch once. The open hand must never receive a click."""
    menu, pet = _find_pet(game, target, report)
    verify_pet(target, pet)
    if not menu.equipped():
        report(f"Equipping {target.name}…")
        game.click(menu, "equip", quick=True)
        deadline = game.clock() + 4
        waiting = False
        while game.clock() < deadline:
            menu, current = game.read(interval=.03)
            verify_pet(pet, current)
            # The badge and footer can change on different frames. Re-read
            # both without ever clicking the newly exposed Unequip button.
            try:
                equipped = menu.equipped()
            except Unreadable:
                if not waiting:
                    report(f"Waiting for {target.name}’s equipment icons to agree…")
                    waiting = True
                continue
            if equipped:
                pet = current
                break
        else:
            raise Unreadable(f"Couldn’t confirm the switch to {target.name}. Check Pets.")
    report(f"{pet.name} equipped · {pet.experience_label}")
    _dismiss_pets(game, pet)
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
    # A single-digit price shifts the energy orb left. Its edge can read as
    # punctuation ("2:"). Remove thin edge fragments before comparing prices.
    price_mask = _number_mask(text[:, 228:])
    cost, balance, label, price = _lines([reading[:, :60], reading[:, 129:], text[:, :221], price_mask])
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
    offer = skip_offer(training_frame(game))
    count = check_offer(offer, pet, budget)
    unit = "run" if count == 1 else "runs"
    return f"{count} {unit} available · {offer.energy}/{offer.cap} energy · {offer.cost} per skip."


def skip_once(game, pet, budget, report, charged, *, completed=0):
    """Recheck after interrupted approaches. Never retry a paid click."""
    report("Checking the skip price and garden reserve…")
    offer = _wait_for(game, skip_offer, "Couldn’t find the Grumpy Gobblers skip offer.")
    if not check_offer(offer, pet, budget, completed):
        raise Unreadable("No skip available after reserving energy for the garden.")
    target = tuple(a+b for a, b in zip(game.area, offer.point))
    while True:
        try:
            game.move(target, seconds=.12)
            game.wait(.12)
            live = skip_offer(game.frame())
            if live != offer or not check_offer(live, pet, budget, completed):
                raise Unreadable("The skip offer or energy changed. No skip clicked.")
            report(f"Skipping once for {pet.name} · {live.cost} energy")
            game._click_at_cursor(target)
            break
        except PointerInterrupted as exc:
            _pause(game, exc, "before Skip Game")
    # Account for a possible charge even if a later check or the worker fails.
    charged(live.energy, live.cost)
    game._confirm_release("Skip Game")
    return live


def _wait_for(game, read, message, *, retry_report=None, attempts=15):
    """Poll fresh frames. Only feeding transitions opt into retrying unreadable data."""
    failures = 0
    reason = message
    for attempt in range(attempts):
        frame = training_frame(game, .12 if attempt else 0)
        try:
            value = read(frame)
        except Unreadable as exc:
            failures += 1
            if retry_report is None or failures >= 5:
                raise
            reason = str(exc)
            retry_report(f"Rechecking the feeding screen · {reason}")
            value = None
        if value is not None:
            return value
    raise Unreadable(reason)


def _click(game, point, action, *, verify=None, recheck=None):
    if point is None:
        raise Unreadable(f"Couldn’t confirm {action}.")
    target = tuple(a+b for a, b in zip(game.area, point))
    while True:
        try:
            game.move(target, seconds=.09)
            if verify is not None and not verify(game.frame()):
                raise Unreadable(f"The screen changed before {action}. Check Wizard101.")
            # PointerInterrupted can only be raised before mouse-down here.
            game._click_at_cursor(target)
            break
        except PointerInterrupted as exc:
            if verify is None and recheck is None:
                raise
            _pause(game, exc, f"before {action}")
            verify = recheck or verify
    game._confirm_release(action)


def _in_world(frame):
    from src.utils.character_stats import hud_energy

    if hud_energy(frame) is not None and locate(frame, REWARD) is None and find_panel(frame) is None:
        return True


def _dismiss_pets(game, pet=None):
    while True:
        try:
            game.press_pets()
            return
        except PointerInterrupted as exc:
            # press_pets checks the pointer before sending I. After the key
            # is sent only the caller's world observation may be retried.
            _pause(game, exc, "before closing Pets")
            live = find_panel(training_frame(game))
            if live is None or (pet and read_key(live) != pet.key):
                raise Unreadable("The Pets page changed while training was paused.")


def _close_pet_book(game, pet=None):
    _dismiss_pets(game, pet)
    _wait_for(game, _in_world, "Couldn’t confirm Pets closed after the scan.", attempts=30)


def check_talents(game, pet, report, *, close_book=False):
    """Resolve a pending Guide check without a skip, feed or equipment change."""
    panel = find_reveal(training_frame(game))
    if panel is not None:
        return verify_level_up(game, pet, panel, report, report, close_book=close_book)
    menu, first = _find_pet(game, pet, report)
    if first.key != pet.key:
        raise Unreadable(f"Couldn’t verify {pet.name} in Pets.")
    current, _, _ = _read_views(game, report, menu, first, None, require_both=True)
    try:
        check_talent_reading(pet, current)
    except ValueError as exc:
        raise Unreadable(str(exc)) from exc
    if close_book:
        _close_pet_book(game, current)
    return current


def verify_level_up(game, pet, panel, report, preview, *, close_book=True):
    """Dismiss only a matching live reveal, then reconcile the equipped pet in both views."""
    def read_popup(frame):
        # The popup can render a couple of pixels off the snack tray grid.
        # Re-anchor to its X before giving up on the exact name and age.
        point = reveal_close(frame, panel)
        if point:
            result = read_reveal(frame, panel, pet)
            if result:
                return panel, point, result
        popup = find_reveal(frame)
        if popup is not None and (popup.left, popup.top, popup.scale) != (panel.left, panel.top, panel.scale):
            result = read_reveal(frame, popup, pet)
            if result:
                return popup, reveal_close(frame, popup), result

    report(f"Checking {pet.name}’s level-up and new talent…")
    popup, point, result = _wait_for(
        game, read_popup, "Couldn’t verify the level-up, pet name and new talent.", attempts=6)
    preview(result)
    report(f"{pet.name} · {result} · Checking the reward…")
    _click(game, point, "Close level-up",
           verify=lambda live: read_reveal(live, popup, pet) == result)

    def finish(frame):
        reward = locate(frame, REWARD)
        return reward.button("finish") if reward else None

    point = _wait_for(game, finish, "Couldn’t confirm Finish after the level-up.", attempts=30)
    _click(game, point, "Finish", verify=lambda live: finish(live) == point)

    _wait_for(game, _in_world, "Couldn’t verify the return from feeding.", attempts=30)
    menu, first = _find_pet(game, pet, report)
    if first.key != pet.key or first.age != tuple(AGES)[AGES[pet.age]+1] or not menu.equipped():
        raise Unreadable("Couldn’t verify the equipped pet and its new age.")
    updated, other, _ = _read_views(game, report, menu, first, None, require_both=True)
    try:
        learned = learned_talent(pet, updated)
    except ValueError as exc:
        raise Unreadable(str(exc)) from exc
    if not other.equipped() or learned != result:
        raise Unreadable("The talent views didn’t confirm the level-up reward.")
    report(f"Verified {pet.name} · {result} · {updated.experience_label}")
    if close_book:
        _close_pet_book(game, updated)
    return updated


def _panel_stats(panel):
    return _stats(panel.image[43:728, 558:1091])


def resume_selection(game, pending):
    """Only recover a paid skip in a client that was already running at the time."""
    if locate(training_frame(game), FEED) is None:
        return None
    import psutil
    try:
        started = psutil.Process(game.session.pid).create_time()
    except (psutil.Error, OSError) as exc:
        raise Unreadable("Couldn’t verify the interrupted training session.") from exc
    if not started <= pending["paid"] <= time.time():
        raise Unreadable("Wizard101 changed since the last skip. Check the feeding screen.")
    return pending["selection"]


def feed_once(game, pet, report, *, inventory=None, resume=None):
    def ready_tray(frame):
        # XP counts up from zero on every skip. The stats and tray identify
        # the ready screen even while that unrelated animation is running.
        panel = locate(frame, FEED)
        if panel is None:
            return None
        stats = _panel_stats(panel)
        if len(stats) != len(ATTRIBUTES):
            raise Unreadable(f"Couldn’t read all five stats for {pet.name}.")
        for label, actual, expected in zip(ATTRIBUTES, stats, zip(pet.trained, pet.caps)):
            if actual != expected:
                raise Unreadable(f"{pet.name} {label} shows {actual[0]}/{actual[1]}, "
                                 f"expected {expected[0]}/{expected[1]}.")
        tray = panel.snacks()
        best = choose(tray)
        if inventory:
            for card in tray:
                expected = inventory[card.name]
                if card.count != expected:
                    raise Unreadable(f"{card.name} shows {card.count}, expected {expected} after the last feed.")
        return panel, tray, best

    panel, tray, best = _wait_for(game, ready_tray, "Couldn’t find Feed Your Pet.", retry_report=report)
    counts = " / ".join(f"{s.name} {s.count}" for s in tray)
    choice = f"Mega snacks {counts} · Selecting {best.name}"
    expected = tuple(replace(s, selected=s == best) for s in tray)

    def same_tray(frame, cards, button):
        live = ready_tray(frame)
        return (live is not None and live[1] == cards and live[0].button("feed_pet") == button
                and live[0].point(best.x, 800) == panel.point(best.x, 800))

    if isinstance(resume, str):
        if (choice != resume or tray != expected or not panel.button("feed_pet")
                or panel.xp() != (pet.xp, pet.xp_max)):
            raise Unreadable("The selected snack or XP changed. Check the interrupted round.")
        report(f"Resuming {pet.name}’s paid round · {best.name}")
    else:
        if panel.button("feed_pet") or any(s.selected for s in tray):
            raise Unreadable("A snack was already selected. Check the tray.")
        if resume is not None:
            # The previous skip stopped at the count check with no card
            # selected. Verify the saved XP and two independent live trays.
            current = {s.name: s.count for s in tray}
            if (not isinstance(resume, dict) or not resume.items() <= current.items()
                    or panel.xp() != (pet.xp, pet.xp_max)):
                raise Unreadable("The snack counts or XP changed. Check the interrupted round.")
            panel, fresh, _ = _wait_for(game, ready_tray, "Couldn’t verify the interrupted round.")
            if fresh != tray or panel.button("feed_pet") or panel.xp() != (pet.xp, pet.xp_max):
                raise Unreadable("The snack tray or XP changed. Check the interrupted round.")
            report(f"Resuming {pet.name}’s paid round · {best.name}")
        report(choice)
        _click(game, panel.point(best.x, 800), best.name,
               recheck=lambda frame: same_tray(frame, tray, None))

    def selection(frame):
        current = locate(frame, FEED)
        button = current.button("feed_pet") if current else None
        if not button:
            return None
        # A hover enlarges the card. Only the selected card has a white outline.
        return button if current.snacks(known=tray) == expected else None

    feed = _wait_for(game, selection, f"Couldn’t confirm {best.name} was selected.", retry_report=report)
    report(f"Feeding {best.name} to {pet.name}…")
    _click(game, feed, "Feed Pet", recheck=lambda frame: same_tray(frame, expected, feed))

    # Accept liked/loved bonuses and double XP only when visible on the reward.
    gains = {factor * (SNACKS[best.name] + bonus) for factor in (1, 2) for bonus in range(3)}
    # A level-up covers the reward. Hand off immediately when even base XP suffices.
    if pet.xp + min(gains) >= pet.xp_max:
        raise TalentCheck(panel=panel, snack=best.name)
    previous = None

    def settled_reward(frame):
        nonlocal previous
        last, previous = previous, None
        reward = locate(frame, REWARD)
        if reward is None or not reward.button("finish"):
            # Bonus XP can also bring up the modal. Switch to live verification
            # as soon as its X appears instead of waiting for the covered reward.
            if pet.xp + max(gains) >= pet.xp_max and reveal_close(frame, panel):
                return None, None
            return None
        gain = reward.snack_gain()
        if gain not in gains:
            # Some UI scales obscure the green bonus. A moving total is a
            # pending reward, never a reason to click Feed Pet or Skip again.
            try:
                xp, cap = reward.xp()
            except Unreadable:
                return None
            if cap != pet.xp_max or xp == cap:
                return reward, None
            gain = xp - pet.xp
            if gain not in gains:
                return None
        if pet.xp + gain >= pet.xp_max:
            return reward, None
        trained, caps = zip(*_panel_stats(reward))
        if (caps != pet.caps
                or any(not 0 <= new-old <= 20 for old, new in zip(pet.trained, trained))):
            raise Unreadable("Feed Pet clicked. Couldn’t verify the reward stats.")
        # A +40 can be a frame on the way to +41. Save only stable readings.
        previous = (gain, trained)
        if previous != last:
            return None
        return reward, replace(pet, xp=pet.xp + gain, trained=trained)

    try:
        reward, updated = _wait_for(game, settled_reward,
                                    "Feed Pet clicked. Check the reward or new talent before continuing.",
                                    retry_report=report, attempts=30)
    except (Unreadable, PointerInterrupted) as exc:
        # The reveal may cover the entire reward, including Finish. Only treat
        # this as a possible level-up when this particular snack could reach it.
        if pet.xp + max(gains) >= pet.xp_max:
            if isinstance(exc, PointerInterrupted):
                raise TalentCheck() from exc
            raise TalentCheck(panel=panel, snack=best.name) from exc
        raise
    if updated is None:
        raise TalentCheck(panel=panel, snack=best.name)
    # Only a confirmed reward consumes a snack. Track names because the
    # tray can change order, and start fresh after each training batch.
    if inventory is not None:
        inventory.update({s.name: s.count for s in tray})
        inventory[best.name] -= 1
    return updated, best, reward


def train_batch(game, pet, budget, report, charged, verified, *, resume=None):
    """Follow one verified pet until the requested limit, reserve or a new talent."""
    start = pet.xp
    inventory = {}
    for completed in range(budget.runs):
        report(f"{pet.name} · Run {completed+1} of up to {budget.runs}")
        if resume is not None and not completed:
            pet, snack, reward = feed_once(game, pet, report, inventory=inventory, resume=resume)
            remaining = budget.runs - 1
        else:
            offer = skip_once(game, pet, budget, report, charged, completed=completed)
            pet, snack, reward = feed_once(game, pet, report, inventory=inventory)
            remaining = budget.remaining(completed + 1, offer.energy-offer.cost, offer.cap, time.time())
        verified(pet, snack.name)
        report(f"{snack.name} · {pet.experience_label}")
        count = completed + 1
        done = not remaining or snack.count == 1
        button = "finish" if done else "again"
        point = reward.button(button)

        def same_reward(frame):
            live = locate(frame, REWARD)
            return (live is not None and live.button(button) == point
                    and _panel_stats(live) == tuple(zip(pet.trained, pet.caps)))

        _click(game, point, "Finish" if done else "Play Again", recheck=same_reward)
        if done:
            break
    spent = (count - (resume is not None)) * budget.cost
    return f"{count} run{'s' if count != 1 else ''} · +{pet.xp-start} XP · {spent} energy"


def prepare_training(game, target, report, trace):
    # A stopped equipment check can leave Pets covering the game prompt.
    if find_panel(training_frame(game)) is not None:
        report("Closing Pets to check your location…")
        _dismiss_pets(game)
        for _ in range(15):
            if find_panel(training_frame(game, .12)) is None:
                training_wait(game, .3)
                break
        else:
            raise Unreadable("Pets didn’t close. Close it and retry training.")
    # Travel first so an unreachable destination never changes the equipped pet.
    reach_pavilion(game, report)
    checked_hatchery = False
    while True:
        try:
            try:
                navigate(game, GRUMPY_GOBBLERS, report=report, trace=trace)
                break
            except MissingPlayerMarker:
                if checked_hatchery or not leave_hatchery(game, report):
                    raise
                checked_hatchery = True
        except PointerInterrupted as exc:
            # Unwind the walk first so every movement key is up. Navigate
            # checks the prompt or locates us on the map from scratch.
            _pause(game, exc, "while walking to Grumpy Gobblers")
    pet = equip_target(game, target, report)
    return enter_gobblers(game, pet, report)


def enter_gobblers(game, pet, report):
    """After a reveal we're already equipped at the game. Recheck the prompt and stats."""
    report("Checking the Grumpy Gobblers prompt…")
    for _ in range(15):
        frame = training_frame(game, .12)
        if find_panel(frame) is None and GRUMPY_GOBBLERS.arrived(frame):
            try:
                game.interact()
            except PointerInterrupted as exc:
                _pause(game, exc, "before opening Grumpy Gobblers")
                continue
            break
    else:
        raise Unreadable("The Grumpy Gobblers prompt disappeared. Move closer and try again.")
    report(f"Checking {pet.name}’s stats at level selection…")
    reason = "Couldn’t verify Grumpy Gobblers level selection."
    for _ in range(12):
        try:
            stats = gobblers_stats(training_frame(game, .15))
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
