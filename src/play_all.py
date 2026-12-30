"""One user-requested pass through the eligible Home actions, on the Qt thread."""
import time

from PySide6.QtCore import QTimer

from src.companion_api import Unavailable
from src.companion_controls import blocked, current_job, start_training
from src.pet_eggs import EARLY_HATCH_LIMIT
from src.pet_strategy import HATCH_GOLD
from src.utils.game_session import detect_game
from src.utils.game_ownership import remembered_client


def training_runs(w, energy):
    if (w.energy.route == "train" and energy.get("enabled") and not energy.get("warning")
            and not w.scan_warning and not w.pets.library.error):
        return (energy.get("pet") or {}).get("runsNow") or 0
    return 0


def pet_step(w):
    """Only expose the saved project's next step, never a secondary breeding option."""
    panel = w.pets
    lib = panel.library
    goal = panel.original
    if (lib.error or panel.read_error or goal not in panel.builds or panel.build() != goal
            or w.energy.route not in ("kiosk", "egg", "verify")):
        return None
    guide = lib.breeding_plan(project=goal)
    if not guide or guide.route != w.energy.route:
        return None
    egg = lib.egg_action(guide)
    if egg:
        limit = egg["limit"]
        hint = f"Hatch for up to {limit:,} gold." if limit else "Verify the baby."
        return dict(kind="egg", id=egg["eggId"], label="Hatch egg" if limit else "Check pet",
                    name=egg["name"], hint=hint + " Automatically train a match within the energy budget.")
    check = lib._check_id(guide, goal)
    if check:
        return dict(kind="verify", id=check, label="Check talents", name=guide.parent.pet.name,
                    hint=lib._retry_note())
    if guide.route == "kiosk" and not lib.cooling_down():
        partner = lib._partner_id(guide, goal)
        if partner:
            return dict(kind="kiosk", id=partner, label="Find Partner", name=guide.parent.pet.name,
                        hint=f"Auto-hatch a perfect match for {HATCH_GOLD:,} gold, "
                             f"plus up to {EARLY_HATCH_LIMIT:,} to hatch early. "
                             "Automatically train a match within the energy budget.")


def start_pet_step(w, step):
    w.select("Pets")
    lib = w.pets.library
    lib.selected = None
    w.pets.switch("Guide")
    if step != pet_step(w):
        return False
    key = {"kiosk": "partner_id", "egg": "egg_id", "verify": "check_id"}[step["kind"]]
    lib.start(**{key: step["id"]})
    return bool(lib.worker)


def plan(w, energy, recent):
    return dict(garden=w.dashboard.rows["Gardening"].tone == "warning",
                runs=training_runs(w, energy),
                petStep=pet_step(w),
                trivia=recent is not None and not recent.full,
                stage=w.play_all.stage, message=w.play_all.message)


class PlayAll:
    def __init__(self, window):
        self.w = window
        self.timer = QTimer(window, interval=300)
        self.timer.timeout.connect(self.poll)
        self.stage = self.message = ""
        self.session = None
        self.pending_pet = None
        self.owned = False
        self.cancelled = False

    @property
    def active(self):
        return bool(self.stage)

    def start(self, pet_id=None, *, from_overlay=False):
        w = self.w
        if current_job(w):
            return
        w.schedule.record("play_all.request", overlay=from_overlay)
        try:
            self._start(pet_id, from_overlay)
        except Exception as exc:
            # Never retry a launch whose worker may already have started.
            w.schedule.record("play_all.error", stage=self.stage, error=type(exc).__name__)
            if w.process or w.pets.library.worker:
                raise
            self.abort("Play All couldn’t start. Check the launcher log and try again.")
        if self.active:
            w.schedule.record("play_all.started", stage=self.stage, widget=w.game_monitor.isVisible())
        else:
            self.message = self.message or "Nothing ready to run."
            w.schedule.record("play_all.stopped", reason=self.message)

    def _start(self, pet_id, from_overlay):
        w = self.w
        self.message = blocked(w, from_overlay=from_overlay)
        if self.message:
            return
        w.select("Home")
        steps = plan(w, w.energy.snapshot(), w.recent)
        if (getattr(w, "wizards", None) and w.wizards.run_blocker
                and (steps["garden"] or steps["runs"] or steps["petStep"])):
            self.message = w.wizards.run_blocker
            return
        self.pending_pet = steps["petStep"]
        if pet_id != (self.pending_pet or {}).get("id"):
            self.message = "The pet step changed. Review Home and try again."
            return
        self.trivia = steps["trivia"]
        self.session = None
        self.owned = self.cancelled = False
        if steps["garden"]:
            self.session = detect_game()
            if self.session.kind not in ("closed", "client", "launcher"):
                self.message = "Check the Wizard101 window before starting."
                return
            self.stage = "gardening"
            w.select("Gardening")
            w.toggle_run()
            if self.active and not w.process:
                self.abort("Gardening could not start.")
        elif steps["runs"]:
            self.train(steps["runs"])
        elif self.pending_pet or self.trivia:
            self.last()
        else:
            self.message = "Nothing ready to run."

    def end(self, message=""):
        self.timer.stop()
        self.pending_pet = None
        self.stage = ""
        self.message = message
        self.session = None
        self.owned = False

    def abort(self, message):
        self.end(message)
        w = self.w
        w.lock(False)
        w.select("Home")
        w.reveal()
        if w.game_monitor.timer.isActive():
            w.game_monitor.show_result("Play All stopped", message, "warning")
        if w.companion:
            w.companion.notify(message)

    def garden_done(self, success, client):
        if not success or self.cancelled:
            self.end("Play All stopped at Gardening.")
            return False
        w = self.w
        self.owned = self.session.kind == "closed"
        if self.owned:
            self.session = client
        elif self.session.kind == "launcher":
            self.session = detect_game()
            if self.session.kind != "client":
                self.abort("Couldn’t confirm Wizard101 after sign-in.")
                return True
        if (not self.session or (not self.owned and client) or detect_game() != self.session):
            self.abort("Couldn’t verify the game after gardening.")
            return True
        w.select("Home")
        if w.dashboard.rows["Gardening"].tone == "warning":
            self.abort("Check the garden scan before continuing.")
        elif self.pending_pet and self.pending_pet != pet_step(w):
            self.abort("The pet step changed during gardening. Review the Guide.")
        elif w.energy.route == "train" and w.energy.enabled:
            self.stage = "energy"
            w.lock(True)
            w.game_monitor.set_step("Play All · Checking energy after gardening…")
            self.deadline = time.monotonic() + 20
            w.observer.resample_energy()
            self.timer.start()
        else:
            return self.after_game()
        return True

    def poll(self):
        w = self.w
        if self.stage != "energy":
            return
        if time.monotonic() >= self.deadline:
            self.abort("Couldn’t confirm energy after gardening. Check the energy orb.")
            return
        if w.energy.status != "observed" or not w.energy.pending:
            return
        self.timer.stop()
        w.lock(False)
        if w.energy.pending[0][0] != self.session.pid:
            self.abort("Wizard101 changed during the energy check.")
            return
        w.refresh_overview()
        energy = w.energy.snapshot()
        if energy.get("warning") or w.dashboard.rows["Gardening"].tone == "warning":
            self.abort("Check energy and the gardening reserve before training.")
            return
        runs = training_runs(w, energy)
        if runs:
            self.train(runs)
        elif "spendable" not in energy and w.energy.route == "train":
            self.abort("Couldn’t verify the training budget. Check the energy planner.")
        elif not self.after_game():
            w.reveal()
            w.game_monitor.show_result("Play All complete", "Garden checked. No training runs ready.", "success")

    def train(self, runs):
        w = self.w
        lib = w.pets.library
        self.stage = "training"
        self.requested = runs
        goal = w.pets.original
        guide = lib.breeding_plan(project=goal) if goal and goal in w.pets.builds else None
        if not guide or guide.route != "train":
            self.abort("Check the training goal in Pets.")
            return
        session = detect_game()
        if session.kind in ("unknown", "multiple") or (self.session and session != self.session):
            self.abort("Check the Wizard101 window before training.")
            return
        w.select("Pets")
        lib.selected = None
        w.pets.switch("Guide")
        try:
            start_training(w, "train", dict(id=lib._training_id(guide), runs=runs),
                           garden_session=self.session, owned=self.owned)
        except Unavailable as exc:
            self.abort(str(exc))
            return
        if not lib.worker and self.stage == "training":
            self.abort("Training couldn’t start. Check the Guide.")

    def trained(self, success, exited):
        lib = self.w.pets.library
        if (not success or self.cancelled or not lib.batch_complete
                or lib.batch_limit != self.requested or ((self.owned or lib.quit_after_batch) and not exited)):
            self.end("Play All stopped after pet training.")
            return False
        return self.last()

    def after_game(self):
        if self.owned:
            self.stage = "saving"
            self.w._start_save_exit("home", self.session)
            return True
        return self.last()

    def last(self):
        w = self.w
        if self.pending_pet and not self.cancelled:
            step, self.pending_pet = self.pending_pet, None
            self.stage = "pets"
            if not start_pet_step(w, step):
                self.abort("The pet step changed. Check the Guide.")
            return True
        if self.trivia and not self.cancelled:
            w.select("Home")
            if w.recent is None:
                self.abort("Couldn’t verify Trivia progress.")
                return True
            if not w.recent.full:
                # A previous worker may have started the game and failed before
                # handing it back. This also covers a Trivia-only retry.
                try:
                    client = remembered_client()
                except RuntimeError as exc:
                    self.abort(str(exc))
                    return True
                if client:
                    if self.session and not self.owned and self.session != client:
                        self.abort("Wizard101 changed before Save & Exit.")
                        return True
                    self.stage = "saving"
                    w._start_save_exit("home", client, recovered=True)
                    if self.active and not w.process:
                        self.abort("Save & Exit could not start.")
                    return True
                self.stage = "trivia"
                w.select("Trivia")
                w.toggle_run()
                if self.active and not w.process:
                    self.abort("Trivia could not start.")
                return True
        self.end()
        return False
