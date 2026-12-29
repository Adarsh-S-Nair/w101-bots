"""Passive identity and profile switching on the launcher's Qt thread."""
from PySide6.QtCore import QObject, Signal

from src.utils.wizard_reader import sample_wizard


class WizardMonitor(QObject):
    changed = Signal()
    enabled = True

    def __init__(self, window, profiles):
        super().__init__(window)
        self.window, self.profiles = window, profiles
        self.session = self.signature = self.pending = None
        self.status = "saved"

    @property
    def confirmed(self):
        return self.status == "playing" or not self.profiles.entries

    def snapshot(self):
        return dict(self.profiles.snapshot(), status=self.status,
                    canSwitch=self.window.observer.kind in ("closed", "launcher") and self.can_switch())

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
        # Browsing saved data is local only. Never drive the game's selection UI.
        if (key in self.profiles.entries and self.snapshot()["canSwitch"]
                and key != self.profiles.active):
            self._apply(self.profiles.entries[key], None, "saved")

    def _apply(self, wizard, reading, status):
        w = self.window
        switched = bool(self.profiles.active and self.profiles.active != wizard.key)
        if switched and not self.can_switch():
            self.status = "pending"
            return False
        self.profiles.remember(wizard, reading[0].crowns if reading else None)
        if switched:
            w.switch_wizard(self.profiles.bind())
        if reading:
            w.energy.record_book(*reading)
        self.status = status
        if w.desktop:
            w.desktop.bridge.publish()
        return True

    def reset(self, status="checking"):
        if status in ("closed", "launcher", "multiple", "unknown"):
            self.status = "saved"
            self.session = self.signature = self.pending = None

    def focus(self, session):
        if session != self.session:
            self.session, self.signature, self.pending = session, None, None
            self.status = "unconfirmed"

    def entering(self, session):
        if session.kind == "client":
            self.focus(session)
            self.status = "selection"
            self.signature = ("selection",)
            self.pending = None

    def sample(self, frame):
        return sample_wizard(frame, self.signature)

    def receive(self, result, stamp):
        screen, signature, wizard, reading = result
        if screen == "unsupported":
            return 5
        if screen in ("unknown", "loading"):
            return .25
        if self.pending and (screen == "world" or self.signature == signature):
            if not self.can_switch():
                return .5
            self._apply(*self.pending)
            self.pending = None
        if screen == "world":
            if self.status == "selection":
                self.status = "playing"
            self.signature = None
            return .42
        if signature == self.signature:
            return .2 if screen == "selection" else .5
        self.pending = None
        if not wizard:
            self.status = "unconfirmed"
            self.signature = None
            return .45
        status = "selection" if screen == "selection" else "playing"
        if not self._apply(wizard, reading, status):
            self.pending = (wizard, reading, status)
        self.signature = signature
        return .2

    def failed(self, error):
        self.status = "unconfirmed"
        self.signature = self.pending = None
        return 2
