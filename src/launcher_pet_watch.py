"""Apply verified observations to the local collection on the Qt thread."""
from PySide6.QtCore import QObject, Signal

from src.pet_collection import merge_collection, portrait_path, save_portrait
from src.pet_strategy import best_hatch


class PetMonitor(QObject):
    changed = Signal()
    notice = Signal(str, str, str, int)
    cleared = Signal()

    def __init__(self, library):
        super().__init__(library)
        self.library = library
        self.disabled = library.path.with_name("pet-auto-update.off")
        self.enabled = not self.disabled.exists()
        self.hold = False
        self.message = ""
        self.reader = None
        self.page = None

    def reset(self, status=None):
        self.reader = None
        self._clear()

    def _clear(self):
        if self.page is not None:
            self.page = None
            self.cleared.emit()

    def configure(self, enabled):
        try:
            if enabled:
                self.disabled.unlink(missing_ok=True)
            else:
                self.disabled.parent.mkdir(parents=True, exist_ok=True)
                self.disabled.touch()
            self.message = ""
        except OSError:
            self.message = "Couldn’t save the auto-update setting."
        self.enabled = enabled
        self.reset()
        self.changed.emit()

    def accept(self, pet, portrait):
        lib = self.library
        if lib.worker or lib.error or not self.enabled or not pet.has_xp:
            return False
        conflicts = {}
        merged = merge_collection(lib.path, [pet], conflicts=conflicts)
        if conflicts:
            self.message = f"{pet.name} unchanged · {conflicts[pet.key]}."
            self.notice.emit("Pet unchanged", self.message, "warning", 4500)
            return False
        previous = next((p for p in lib.pets if p.key == pet.key), None)
        confirmed = lib.confirm_talents(previous, pet)
        changed = lib.pets != merged or bool(confirmed)
        added = not any(p.key == pet.key for p in lib.pets)
        if changed:
            lib.pets = merged
            lib.sync_hatches()
            if lib.selected:
                lib.selected = next((p for p in merged if p.key == lib.selected.key), None)
        detail = confirmed or f"{pet.name} · {pet.experience_label}"
        if portrait and (added or not portrait_path(lib.path, pet).exists()):
            try:
                save_portrait(lib.path, pet, portrait)
            except OSError:
                detail += " · Portrait unavailable"
            else:
                if not changed:
                    lib.pets = merged  # Refresh the desktop portrait cache.
                changed = True
        action = "Added" if added else "Updated" if changed else "Checked"
        self.message = f"{action} {detail}"
        title = "Added to collection" if added else "Pet updated" if changed else "Up to date"
        self.notice.emit(title, detail, "success" if changed else "muted", 3500 if changed else 1400)
        return changed

    def sample(self, frame):
        if self.hold:
            return None
        from src.utils.pet_watch import PageReader
        reader = self.reader or PageReader()
        return reader, reader.observe(frame)

    def _compare(self, pair):
        fit = best_hatch(pair, self.library.window().pets.builds)
        if fit is None:
            self.notice.emit("No saved goals", "Save a goal in Pets to compare this pair.", "muted", 4000)
            return
        names = f"{pair.owned.name} × {pair.donor.name}"
        level = "success" if fit.verdict == "Good hatch" else "warning"
        self.notice.emit(fit.verdict, f"{names}\n{fit.goal} · {fit.reason}", level, 0)

    def receive(self, result, stamp):
        if result is None:
            return .25
        from src.utils.pet_kiosk import Comparison
        self.reader, reading = result
        if self.reader.last is None:
            self._clear()
            return .75
        if self.page != self.reader.last:
            self.page = self.reader.last
            if self.reader.kiosk:
                self.notice.emit("Comparing pets…", "Checking your saved goals", "active", 6000)
            else:
                self.notice.emit("Checking pet…", "Looking for changes in your collection", "active", 6000)
        if isinstance(reading, Comparison):
            self._compare(reading)
        elif reading:
            previous = self.message
            changed = self.accept(*reading)
            self._refresh(changed, previous)
        return .04 if self.reader.pending else .25

    def failed(self, error):
        previous = self.message
        if self.reader and self.reader.attempts == 1 and isinstance(error, ValueError):
            return .25
        if self.reader and self.reader.kiosk:
            self.notice.emit("Comparison unavailable", "Keep both Talents panels visible and try again.",
                             "warning", 4000)
            return .75
        if isinstance(error, ValueError):
            self.message = "Couldn’t verify the pet. Try Scan collection."
        elif isinstance(error, OSError):
            self.message = "Couldn’t read the game window or save the pet."
        else:
            self.message = "Auto-update unavailable. Check the game window and Tesseract."
        if self.page:
            self.notice.emit("Pet check incomplete", self.message, "warning", 4000)
        self._refresh(False, previous)
        return .75 if isinstance(error, ValueError) else 3.0

    def _refresh(self, changed, previous):
        lib = self.library
        w = lib.window()
        if changed:
            if w.pets.page != "Goal":
                lib.render()
            w.refresh_overview(reuse=True)
        if w.desktop and (changed or previous != self.message):
            if changed:
                w.desktop.bridge.timeline = None
            w.desktop.bridge.publish()
