"""Energy settings, confirmation and forecasts for the desktop observer."""
from dataclasses import replace
import time

from PySide6.QtCore import QObject, Signal

from src.energy import Energy, Gear
from src.utils.character_stats import Balances


class EnergyMonitor(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.path = self.pending = None
        self.pet = self.xp = self.due = self.target = self.route = None
        self.garden_action = self.reading = None
        self.state = Energy()
        self.last_exit = None
        self.gear = Gear()
        self.gear_warning = ""
        self.saved_at = 0
        self.warning = self.error = ""
        self.status = "checking"
        self.skip_pending = False

    def start(self, folder):
        self.path = folder / "energy.json"
        self.last_exit = Balances.load(folder)
        self.state = Energy.load(self.path)
        try:
            self.gear = Gear.load(folder, self.state.cap)
            if self.state.cap:
                self.gear.save(folder)
        except (OSError, TypeError, ValueError):
            self.gear_warning = "Couldn’t read your gear settings."
        else:
            # Keep manual maxima separate from the periodically saved HUD sample.
            self.state = replace(self.state, cap=0)
        self.saved_at = self.state.seen

    def stop(self):
        if self.state.seen != self.saved_at:
            self.store(self.state)

    def update_plan(self, panel, due, action=None, reading=None):
        self.due = due
        self.garden_action = action
        self.reading = reading
        goal = panel.original if panel.original in panel.builds else next(iter(panel.builds), None)
        plan = panel.library.breeding_plan(project=goal) if goal and not panel.read_error else None
        pet = plan.parent.pet if plan and plan.route == "train" else None
        if self.pet != pet:
            self.xp = None
        self.pet = pet
        self.target = plan.target if pet else None
        self.route = plan.route if plan else None

    def snapshot(self):
        return self.for_pet(self.pet, self.target)

    def for_pet(self, pet, target):
        xp = self.xp if pet == self.pet else None
        return self.project(self.due, self.garden_action, pet, xp, target, reading=self.reading)

    def project(self, due, action, pet=None, xp=None, target=None, *, reading=None):
        cap = self.gear.maximum
        warning = self.error or self.warning or self.gear_warning
        if cap and self.state.value > cap:
            warning = warning or "Energy exceeds this maximum. Check your gear selection."
            cap = 0
        projected = replace(self.state, cap=cap).forecast(due, pet, xp, target=target, action=action,
                                                         reading=reading)
        if self.skip_pending:
            projected["live"] = False
        return dict(projected, warning=warning, monitor=self.status,
                    gear=self.gear.active, maximum=self.gear.maximum)

    def record_exit(self, balances, seconds):
        if self.gear.energy and balances.cap != self.gear.energy:
            raise ValueError("Check Ctrl+3 and the Energy gear maximum on Home.")
        gear = replace(self.gear, active="energy", energy=balances.cap)
        state = self.state.observe(balances.energy, balances.seen)
        if seconds and 0 < seconds <= state.rate:
            state = replace(state, anchor=balances.seen - state.rate + seconds)
        gear.save(self.path.parent)
        self.gear = gear
        self.gear_warning = ""
        self.pending = None
        self.skip_pending = False
        self.store(state)
        if self.warning:
            raise OSError(self.warning)
        balances.save(self.path.parent)
        self.last_exit = balances

    def account_for_skip(self, before, cost):
        # Use the observed pre-click balance, never decrement the estimated HUD
        # balance twice. Two fresh readings supersede this provisional debit.
        self.pending = None
        self.skip_pending = True
        self.store(self.state.observe(before-cost, int(time.time())))

    def store(self, state):
        self.state = state
        self.warning = ""
        if self.path:
            try:
                state.save(self.path)
                self.saved_at = state.seen
            except OSError:
                self.warning = "Energy changes couldn’t be saved."

    def configure(self, change):
        if not isinstance(change, dict) or len(change) != 1:
            return
        key, value = next(iter(change.items()))
        if key == "xp":
            if self.pet and self.pet.xp_max and type(value) is int and 0 <= value < self.pet.xp_max:
                self.xp = value
            return
        if key in ("gear", "cap"):
            field = "active" if key == "gear" else self.gear.active
            gear = replace(self.gear, **{field: value})
            try:
                if self.path:
                    gear.save(self.path.parent)
                self.gear = gear
                self.gear_warning = ""
            except OSError:
                self.gear_warning = "Couldn’t save your gear settings."
            return
        if key not in ("enabled", "rate", "reserve", "snack", "plants"):
            return
        state = replace(self.state, **change)
        self.store(state)
        if key == "enabled":
            self.reset()
            self.changed.emit()

    @property
    def enabled(self):
        return self.state.enabled

    def reset(self, status="checking"):
        self.pending = None
        self.error = ""
        self.status = status

    def accept(self, reading, now):
        # Require the same client AND value on successive polls.
        previous, self.pending = self.pending, (reading, now)
        if not reading or not previous or previous[0] != reading or not 0 < now - previous[1] <= 15:
            return
        _, value = reading
        self.skip_pending = False
        state = self.state.observe(value, now)
        if state.value != self.state.value or not self.state.seen or now - self.saved_at >= 60:
            self.store(state)
        else:
            self.state = state
        return True

    @staticmethod
    def sample(frame):
        from src.utils.energy_reader import read_game
        return read_game(frame)

    def receive(self, reading, stamp):
        self.error = ""
        self.status = "confirming" if reading else "hud"
        if self.accept(reading, stamp):
            self.status = "observed"
        return 1.1 if self.status == "confirming" else 5.0

    def failed(self, error):
        self.reset("error")
        self.error = "Energy reader unavailable. Check the game window and Tesseract."
        return 5.0
