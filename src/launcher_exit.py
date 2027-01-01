"""The only Wizard101 shutdown sequence. Qt confirms persistence before Quit."""
from dataclasses import replace
import time
import psutil

from PySide6.QtCore import QThread, Qt, Signal, Slot

from src.utils.backpack import FRAME_SHAPE, backpack_open, read_backpack
from src.utils.character_stats import BOOK, hud_energy, read_balances
from src.utils.focused_game import FocusedGame
from src.utils.game_session import detect_game
from src.utils.game_ownership import forget_client, remembered_client
from src.utils.garden_exit import locate_control
from src.utils.garden_scan import garden_menu_open
from src.utils.local_ocr import OcrUnavailable
from src.utils.wizard_reader import book_matches


def _press(game, key, *, ctrl=False):
    import win32api
    import win32con

    keys = (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
            win32con.VK_LWIN, win32con.VK_RWIN, ord("3"), ord("C"), ord("B"))
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in keys):
        raise RuntimeError("Release the keyboard and try again.")
    held = []
    try:
        for vk in ([win32con.VK_CONTROL, ord(key)] if ctrl else [ord(key)]):
            game.wait(0)
            scan = win32api.MapVirtualKey(vk, 0)
            win32api.keybd_event(vk, scan, 0, 0)
            held.append((vk, scan))
            game.wait(.06)
    finally:
        for vk, scan in reversed(held):
            win32api.keybd_event(vk, scan, win32con.KEYEVENTF_KEYUP, 0)


def _close_book(game, key="C"):
    _press(game, key)
    for _ in range(5):
        game.wait(.22)
        frame = game.frame()
        if not backpack_open(frame) and not BOOK.locate(frame) and hud_energy(frame) is not None:
            return
    raise RuntimeError("Couldn’t confirm the book closed.")


def _check_backpack(game):
    """Only toggle B. Never select an item or enter the garden's sale flow."""
    _press(game, "B")
    previous = None
    verified = None
    for _ in range(6):
        game.wait(.18)
        try:
            current = read_backpack(game.frame())
        except OcrUnavailable:
            # Close the bag after a timeout. The mandatory character read
            # will still stop the exit if OCR remains unavailable.
            break
        if current is not None and current == previous:
            verified = current
            break
        previous = current
    # A missed shortcut must not reopen the bag. Character stats still
    # require their own verified screen and HUD before we can save or quit.
    if backpack_open(game.frame()):
        _close_book(game, "B")
    return verified


def _confirmed_balances(game, rate=600, profile=None):
    previous = None
    for attempt in range(6):
        game.wait(.2)
        frame = game.frame()
        reading = read_balances(frame, int(time.time()))
        if reading and previous:
            balances, seconds = reading
            before, old_seconds = previous
            if replace(before, seen=balances.seen) == balances:
                if not book_matches(frame, profile):
                    raise RuntimeError("Wizard changed. Open C to sync your profile before saving.")
                if balances.energy == balances.cap:
                    return balances, None
                # Compare absolute deadlines. At a rollover the book can
                # briefly show 10:01 or 0:00. Let it settle and verify again.
                if (seconds and old_seconds and 0 < seconds <= rate and seconds <= old_seconds
                        and abs((balances.seen + seconds) - (before.seen + old_seconds)) <= 1):
                    return balances, seconds
                if attempt == 5:
                    return balances, None
        previous = reading
    raise RuntimeError("Couldn’t verify energy, gold and Crowns. Check the character page.")


def _click_control(game, action, timeout):
    import pyautogui
    import win32gui

    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        game.wait(.12)
        point = locate_control(game, action)
        if point and point == previous:
            break
        previous = point
    else:
        raise RuntimeError(f"Could not verify {action}")

    # When starting on another monitor a glide would target intermediate
    # windows. Enter the verified client in one guarded, click-free move.
    x, y, width, height = game.area
    px, py = win32gui.GetCursorPos()
    if x <= px < x+width and y <= py < y+height:
        game.move(point)
    else:
        game.move(point, seconds=0)
    game.wait(.06)
    if locate_control(game, action) != point:
        raise RuntimeError(f"{action} changed before the click")
    game.wait(0)
    window = win32gui.WindowFromPoint(point)
    if not window or win32gui.GetAncestor(window, 2) != win32gui.GetForegroundWindow():
        raise RuntimeError("Button obscured")
    pyautogui.click(button="left", _pause=False)


def save_and_exit(game, save, report, *, rate=600, profile=None):
    if garden_menu_open(game.session, game.area):
        raise RuntimeError("Gardening is still open.")
    if locate_control(game, "exit"):
        raise RuntimeError("Unexpected character selection screen.")
    frame = game.frame()
    if hud_energy(frame) is None:
        raise RuntimeError("Enter the world with the energy orb and spellbook visible.")
    if backpack_open(frame):
        _close_book(game, "B")
        frame = game.frame()
    if profile:
        # The overlay may open before passive identification. Check the
        # Character page before Ctrl+3, then verify it again with the balances.
        report("Verifying the selected wizard…")
        if not BOOK.locate(frame):
            _press(game, "C")
            for _ in range(10):
                game.wait(.18)
                frame = game.frame()
                if BOOK.locate(frame):
                    break
            else:
                raise RuntimeError("Couldn’t open the Character book. Wizard101 left open.")
        if not book_matches(frame, profile):
            raise RuntimeError("Couldn’t verify the selected wizard. Check the profile on Home.")
        _close_book(game)
    elif BOOK.locate(frame):
        _close_book(game)
    report("Equipping energy gear with Ctrl+3…")
    _press(game, "3", ctrl=True)
    game.wait(.65)
    bag = None
    if frame.shape == FRAME_SHAPE:
        report("Checking backpack space…")
        bag = _check_backpack(game)
    _press(game, "C")
    report("Checking energy, refill timer, gold and Crowns…")
    balances, seconds = _confirmed_balances(game, rate, profile)
    if bag is not None:
        balances = replace(balances, backpack=bag)
    game.wait(0)
    save(balances, seconds)
    report("Saved. Closing Wizard101…")
    game.wait(0)
    _close_book(game)
    _quit_and_exit(game)


def _quit_verified(game, profile):
    """Explicit CLI logout for wizards without a readable energy orb."""
    from src.automation.wizard_switch import _identify, _world
    from src.utils.pve_reader import book_open

    if game.area[2:] != (3440, 1440) or garden_menu_open(game.session, game.area):
        raise RuntimeError("Return to the world at 3440 x 1440 before quitting.")
    if locate_control(game, "quit"):
        import pyautogui
        game.wait(0)
        pyautogui.press("esc", _pause=False)
        game.wait(.5)
        if locate_control(game, "quit"):
            raise RuntimeError("Close Options before verifying the wizard.")
    game.report("Verifying the current wizard…")
    wizard, _ = _identify(game)
    if not profile or wizard.key != profile:
        raise RuntimeError("Current wizard does not match the active profile. Skipped exit.")
    game.book()
    frame = game.frame()
    if book_open(frame) or not _world(frame):
        raise RuntimeError("Could not confirm return to the world. Skipped exit.")
    game.report("Quitting to character selection and closing Wizard101…")
    _quit_and_exit(game)


def _quit_and_exit(game):
    if detect_game() != game.session:
        raise RuntimeError("Wizard101 session changed. Skipped exit.")
    import pyautogui
    game.wait(0)
    pyautogui.press("esc")
    _click_control(game, "quit", 8)
    _click_control(game, "exit", 45)
    deadline = time.monotonic() + 12
    while psutil.pid_exists(game.session.pid):
        if time.monotonic() >= deadline:
            raise RuntimeError("Client still open after Exit")
        time.sleep(.25)
    forget_client(game.session)


class ExitWorker(QThread):
    step = Signal(str)
    reading = Signal(object, object)

    def __init__(self, energy, *, expected_session=None, recovered=False, quit_profile=None, save_profile=None):
        super().__init__()
        self.energy = energy
        self.expected_session = expected_session
        self.recovered = recovered
        self.quit_profile = quit_profile
        self.save_profile = save_profile
        self.saved = False
        self.backpack_alert = ""
        self.error = ""
        # The main thread must finish writing the snapshot before any quit input.
        self.reading.connect(self._record, Qt.BlockingQueuedConnection)

    @Slot(object, object)
    def _record(self, balances, seconds):
        previous = self.energy.backpack
        try:
            self.energy.record_exit(balances, seconds)
        except ValueError as exc:
            self.error = str(exc)
        except OSError:
            self.error = "Couldn’t save the readings locally. Check file permissions."
        else:
            self.saved = True
            bag = balances.backpack
            if bag:
                self.backpack_alert = bag.alert(previous)

    def _save(self, balances, seconds):
        self.reading.emit(balances, seconds)
        if not self.saved:
            raise RuntimeError(self.error or "Couldn’t save the readings.")

    def run(self):
        try:
            if self.quit_profile is not None:
                from src.automation.wizard_switch import SwitchGame
                if not self.expected_session or self.recovered:
                    raise RuntimeError("Quit requires an explicit foreground client.")
                game = SwitchGame(self.isInterruptionRequested, report=self.step.emit,
                                  expected_session=self.expected_session)
                _quit_verified(game, self.quit_profile)
                return
            if not self.energy.path:
                raise RuntimeError("Energy storage unavailable. Wizard101 left open.")
            if self.recovered:
                if not self.expected_session or remembered_client() != self.expected_session:
                    raise RuntimeError("The saved Wizard101 session changed. Skipped Save & Exit.")
                if self.isInterruptionRequested() or not self.expected_session.activate():
                    raise RuntimeError("Couldn’t bring the saved Wizard101 game forward.")
            game = FocusedGame(self.isInterruptionRequested, report=self.step.emit,
                               expected_session=self.expected_session)
            if self.recovered:
                # A reused training worker may have just clicked Finish.
                from src.utils.pet_snacks import FEED, REWARD, locate
                for _ in range(30):
                    game.wait(.2)
                    frame = game.frame()
                    if hud_energy(frame) is not None and not locate(frame, REWARD) and not locate(frame, FEED):
                        break
                else:
                    raise RuntimeError("Return to the world before Save & Exit.")
                if remembered_client() != game.session:
                    raise RuntimeError("The saved Wizard101 session changed. Skipped Save & Exit.")
            save_and_exit(game, self._save, self.step.emit, rate=self.energy.state.rate, profile=self.save_profile)
        except OcrUnavailable:
            self.error = "Check your Tesseract installation and retry."
        except RuntimeError as exc:
            self.error = str(exc) or "Couldn’t verify the game window."
        except Exception:
            self.error = "Couldn’t complete the exit. Check Wizard101."
