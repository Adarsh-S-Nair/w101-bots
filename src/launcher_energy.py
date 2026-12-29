"""Energy settings, confirmation and forecasts for the desktop observer."""
from dataclasses import replace
from itertools import islice
import time

from PySide6.QtCore import QObject, Signal

from src.energy import Energy, Gear
from src.mega_snacks import projected_feeds
from src.pet_builds import pet_energy
from src.snack_balance import last_verified_counts
from src.training_forecast import milestones, recent_gains
from src.utils.character_stats import BackpackReading, Balances


def training_reminder(forecast, current, now):
    """Allow one refill interval to start training before the trainee's cap."""
    if not forecast["pet"].get("runsNow") or not forecast["enabled"]:
        return None
    full = forecast["fullAt"]
    if forecast.get("youngCheck", forecast["due"]) <= (full or now):
        return None  # Recalculate after the earlier garden visit.
    deadline = full - forecast["rate"] if full else None
    return dict(by=deadline if deadline and deadline > now else None,
                fullAt=full, excess=max(0, current - forecast["cap"]),
                soon=not full or full - now <= 3600)


class EnergyMonitor(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.path = self.pending = None
        self.pet = self.xp = self.due = self.target = self.route = None
        self.garden_action = self.reading = None
        self.state = Energy()
        self.last_exit = None
        self.observed_bag = None
        self.gear = Gear()
        self.energy_pet = None
        self.gear_warning = ""
        self.saved_at = 0
        self.warning = self.error = ""
        self.status = "checking"
        self.skip_pending = False

    def start(self, folder):
        self.path = folder / "energy.json"
        self.last_exit = Balances.load(folder)
        self.observed_bag = BackpackReading.load(folder)
        if self.observed_bag and self.last_exit and self.observed_bag.seen <= self.last_exit.seen:
            self.observed_bag = None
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

    def update_plan(self, panel, due, action=None, reading=None, sets=()):
        self.due = due
        self.garden_action = action
        self.reading = reading
        # The saved energy maximum is for Ctrl+3. Its eighth item is the pet,
        # even if the player has already swapped to the training pet.
        self.energy_pet = None
        if len(sets) >= 3:
            name = sets[2]["items"][7].casefold()
            matches = [p for p in panel.library.pets if p.name.casefold() == name]
            if len(matches) == 1:
                self.energy_pet = matches[0]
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
        now = int(time.time())
        state = replace(self.state, cap=cap)
        projected = state.forecast(due, pet, xp, now, target=target, action=action, reading=reading)
        forecast = projected
        if cap and self.gear.active == "energy" and self.energy_pet and projected["pet"]:
            # Losing capacity only discards the overflow. Never deduct the
            # bonus again from a HUD reading already below the new ceiling.
            limit = cap - pet_energy(self.energy_pet) + pet_energy(pet)
            if 0 < limit < cap:
                switched = replace(state, cap=limit, value=min(state.value, limit))
                forecast = switched.forecast(due, pet, xp, now, target=target, action=action, reading=reading)
                projected["pet"] = forecast["pet"]
                projected["pet"].update(available=forecast["current"], cap=limit,
                                        short=forecast.get("short", 0))
                if "spendable" in forecast:
                    projected["spendable"] = forecast["spendable"]
        if self.skip_pending:
            projected["live"] = False
        elif projected["pet"] and not warning:
            projected["pet"]["reminder"] = training_reminder(forecast, projected["current"], now)
            if "spendable" in forecast and self.enabled:
                samples = recent_gains(self.path.parent, pet) if self.path else ()
                counts = last_verified_counts(self.path.parent) if self.path else None
                plan = projected["pet"]
                if counts or samples:
                    # Match the Guide's XP estimate without changing the approved runs or energy.
                    runs = plan["runsNow"]
                    feeds = list(islice(projected_feeds(forecast["snack"], samples, counts), max(runs, 1)))
                    plan["gainNow"] = sum(gain for _, gain in feeds[:runs])
                    if counts:
                        name, gain = feeds[0]
                        plan["nextSnack"] = dict(name=name, xp=gain)
                if reading:
                    plan["milestones"] = milestones(forecast, reading, pet, now, samples, counts)
        return dict(projected, warning=warning, monitor=self.status,
                    gear=self.gear.active, maximum=self.gear.maximum)

    @property
    def backpack(self):
        reading = self.observed_bag or self.last_exit
        return reading.backpack if reading else None

    def wallet(self):
        data = self.last_exit.snapshot() if self.last_exit else {}
        if self.observed_bag:
            bag = self.observed_bag.backpack
            data["backpack"] = dict(used=bag.used, capacity=bag.capacity, status=bag.status)
            data["backpackSeen"] = self.observed_bag.seen
        return data or None

    def record_backpack(self, bag, seen):
        reading = BackpackReading(bag, seen)
        reading.save(self.path.parent)
        self.observed_bag = reading

    def record_book(self, balances, seconds):
        # C shows whichever gear is currently equipped. Preserve both custom
        # maxima and the last backpack count, even on a wizard without an orb.
        if self.last_exit and self.last_exit.seen > balances.seen:
            return
        balances = replace(balances, backpack=self.backpack)
        if self.enabled:
            gear = self.gear
            if gear.energy == balances.cap:
                gear = replace(gear, active="energy")
            elif gear.regular in (0, balances.cap):
                gear = replace(gear, active="regular", regular=balances.cap)
            if gear != self.gear:
                gear.save(self.path.parent)
                self.gear = gear
            self._observe_book(balances, seconds)
        balances.save(self.path.parent)
        self.last_exit = balances

    def record_exit(self, balances, seconds):
        if self.gear.energy and balances.cap != self.gear.energy:
            raise ValueError("Check Ctrl+3 and the Energy gear maximum on Home.")
        gear = replace(self.gear, active="energy", energy=balances.cap)
        gear.save(self.path.parent)
        self.gear = gear
        self.gear_warning = ""
        self._observe_book(balances, seconds)
        if self.warning:
            raise OSError(self.warning)
        balances.save(self.path.parent)
        self.last_exit = balances
        self.observed_bag = None

    def _observe_book(self, balances, seconds):
        state = self.state.observe(balances.energy, balances.seen)
        if balances.energy < balances.cap and seconds and 0 < seconds <= state.rate:
            state = replace(state, anchor=balances.seen - state.rate + seconds, synced=True)
        else:
            state = replace(state, synced=False)
        self.pending = None
        self.skip_pending = False
        self.store(state)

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
        if key == "rate" and state.rate != self.state.rate:
            state = replace(state, anchor=state.seen, synced=False)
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
