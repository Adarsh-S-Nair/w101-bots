"""One user-requested pass through the eligible Home actions, on the Qt thread."""
import time

from PySide6.QtCore import QTimer

from src.companion_api import Unavailable
from src.companion_controls import blocked, current_job, start_training
from src.utils.game_session import detect_game


def training_runs(w, energy):
    if (w.energy.route == "train" and energy.get("enabled") and not energy.get("warning")
            and not w.scan_warning and not w.pets.library.error):
        return (energy.get("pet") or {}).get("runsNow") or 0
    return 0


def plan(w, energy, recent):
    return dict(garden=w.dashboard.rows["Gardening"].tone == "warning",
                runs=training_runs(w, energy),
                trivia=recent is not None and not recent.full,
                stage=w.play_all.stage, message=w.play_all.message)


class PlayAll:
    def __init__(self, window):
        self.w = window
        self.timer = QTimer(window, interval=300)
        self.timer.timeout.connect(self.poll)
        self.stage = self.message = ""
        self.session = None
        self.owned = False
        self.cancelled = False

    @property
    def active(self):
        return bool(self.stage)

    def start(self):
        w = self.w
        if current_job(w):
            return
        self.message = blocked(w)
        if self.message:
            return
        w.select("Home")
        steps = plan(w, w.energy.snapshot(), w.recent)
        self.trivia = steps["trivia"]
        self.session = None
        self.owned = self.cancelled = False
        if steps["garden"]:
            self.session = detect_game()
            if self.session.kind not in ("closed", "client"):
                self.message = "Check the Wizard101 window before starting."
                return
            self.stage = "gardening"
            w.select("Gardening")
            w.toggle_run()
            if self.active and not w.process:
                self.abort("Gardening could not start.")
        elif steps["runs"]:
            self.train(steps["runs"])
        elif self.trivia:
            self.last()
        else:
            self.message = "Nothing ready to run."

    def end(self, message=""):
        self.timer.stop()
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
        if (not self.session or (not self.owned and client) or detect_game() != self.session):
            self.abort("Couldn’t verify the game after gardening.")
            return True
        w.select("Home")
        if w.dashboard.rows["Gardening"].tone == "warning":
            self.abort("Check the garden scan before continuing.")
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
        if (not success or self.cancelled or not lib.training_saved or lib.talent_check
                or lib.feeds != self.requested or ((self.owned or lib.quit_after_batch) and not exited)):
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
        if self.trivia and not self.cancelled:
            w.select("Home")
            if w.recent is None:
                self.abort("Couldn’t verify Trivia progress.")
                return True
            if not w.recent.full:
                self.stage = "trivia"
                w.select("Trivia")
                w.toggle_run()
                if self.active and not w.process:
                    self.abort("Trivia could not start.")
                return True
        self.end()
        return False
