"""Passive identity and profile switching on the launcher's Qt thread."""
import json

from PySide6.QtCore import QObject, Signal

from src.utils.character_stats import Balances
from src.wizard_profiles import Wizard

from src.launcher_energy import EnergyMonitor
from src.utils.wizard_reader import sample_wizard


class WizardMonitor(QObject):
    changed = Signal()
    enabled = True

    def __init__(self, window, profiles):
        super().__init__(window)
        self.window, self.profiles = window, profiles
        self.session = self.signature = self.detected = None
        self.status = "saved"

    @property
    def confirmed(self):
        return (not self.profiles.entries or
                (self.status == "playing" and self.detected == self.profiles.active))

    @property
    def blocker(self):
        if self.detected and self.detected != self.profiles.active:
            other = self.profiles.entries[self.detected]
            return f"Choose {other.name} ({other.school}) on Home to run tasks with this wizard."
        if (self.profiles.requires_identity and not self.detected
                and (self.status == "unconfirmed" or self.window.observer.kind == "client")):
            return "Open the Character book (C) to verify the wizard before running tasks."
        return ""

    @property
    def run_target(self):
        """Only normal game workers can switch. Passive tools still require a match."""
        profiles = self.profiles
        if profiles.requires_identity and profiles.active in profiles.entries:
            return profiles.active

    @property
    def run_blocker(self):
        return "" if self.run_target else self.blocker

    @property
    def exit_blocker(self):
        # Save & Exit can read the book itself, but never switches wizards.
        return self.blocker if self.detected else self.run_blocker

    def snapshot(self):
        return dict(self.profiles.snapshot(), status=self.status, detected=self.detected,
                    canSwitch=self.can_switch())

    def wallet(self):
        data = self.window.energy.wallet() or {}
        if self.profiles.crowns is not None:
            data["crowns"] = self.profiles.crowns
        return data or None

    def update_crowns(self, crowns):
        wizard = self.profiles.entries.get(self.profiles.active)
        if wizard:
            try:
                self.profiles.remember(wizard, crowns)
            except OSError:
                self.profiles.crowns = crowns

    def can_switch(self):
        w = self.window
        return not (w.process or w.play_all.active or w.pets.library.worker or w.debug.worker
                    or w.closing or w.reloading or w.gear.enabled or w.gear.draft
                    or w.pets.build() != w.pets.original or not w.debug.isHidden()
                    or not w.account.editor.isHidden())

    def select(self, key):
        """Change the shared launcher profile without touching character selection."""
        if key not in self.profiles.entries or not self.can_switch():
            return False
        if key != self.profiles.active:
            w = self.window
            self.profiles.remember(self.profiles.entries[key], select=True)
            w.switch_wizard(self.profiles.bind())
            w.refresh_overview(reuse=True)
            if w.desktop:
                w.desktop.bridge.publish()
        return True

    def _observe(self, wizard, reading):
        # A book identifies its own balances even when browsing another wizard.
        profiles = self.profiles
        before = len(profiles.entries)
        profiles.remember(wizard, reading[0].crowns if reading else None)
        if before < 2 and len(profiles.entries) == 2:
            profiles.bind()  # Require selection checks in newly launched workers.
        self.detected = wizard.key
        if reading:
            if wizard.key == profiles.active:
                self.window.energy.record_book(*reading)
            else:
                folder = profiles.folder(wizard.key)
                folder.mkdir(parents=True, exist_ok=True)
                other = EnergyMonitor()
                other.start(folder)
                other.record_book(*reading)
                other.stop()

    def quest_book(self, message):
        """Refresh only the selected wizard. A worker cannot switch profiles."""
        try:
            data = json.loads(message)
            wizard = Wizard(**data["profile"])
            saved = self.profiles.entries.get(self.profiles.active)
            if (not saved or wizard.key != saved.key or wizard.name.upper() != saved.name.upper()
                    or wizard.level < saved.level):
                return
            reading = (Balances(**data["balances"]), data["seconds"]) if data["balances"] else None
            self._observe(wizard, reading)
            self.status = "playing"
            self.window.game_monitor.set_wizard(wizard)
        except (ValueError, KeyError, TypeError, OSError):
            return

    def reset(self, status="checking"):
        if status in ("closed", "launcher", "multiple", "unknown"):
            self.status = "saved"
            self.session = self.signature = self.detected = None

    def focus(self, session):
        if session != self.session:
            self.session, self.signature, self.detected = session, None, None
            self.status = "unconfirmed"

    def entering(self, session):
        if session.kind == "client":
            self.focus(session)
            self.status = "selection"
            self.signature = ("selection",)
            self.detected = self.profiles.active

    def sample(self, frame):
        return sample_wizard(frame, self.signature)

    def receive(self, result, stamp):
        screen, signature, wizard, reading = result
        if screen == "unsupported":
            return 5
        if screen in ("unknown", "loading"):
            return .25
        if screen == "world":
            if self.status == "selection":
                self.status = "playing"
            self.signature = None
            return .42
        if signature == self.signature:
            return .2 if screen == "selection" else .5
        if not wizard:
            self.status = "unconfirmed"
            self.signature = self.detected = None
            return .45
        self._observe(wizard, reading)
        self.status = "selection" if screen == "selection" else "playing"
        self.signature = signature
        if self.window.desktop:
            self.window.desktop.bridge.publish()
        return .2

    def failed(self, error):
        self.status = "unconfirmed"
        self.signature = self.detected = None
        return 2
