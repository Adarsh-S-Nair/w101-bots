"""Launcher-side repair coordinator. Workers return data, never Qt actions."""
from dataclasses import asdict
import json
from queue import Queue
import re
import secrets
from threading import Thread
import time

from PySide6.QtCore import QTimer

from src import repair
from src.companion_controls import blocked, current_job
from src.garden_auto import desktop_blocker
from src.utils.game_session import detect_game

FINAL = {"Recovered", "Review", "Cancelled"}
SENSITIVE = re.compile(r"password|username|sign.in|captcha|account|credential|purchase|\blocked\b|"
                       r"focus|identity|verification|unsafe|stopped by|input blocked|pointer moved", re.I)


def safe_events(history):
    events = []
    for row in list(history)[-16:]:
        try:
            event = json.loads(row)
            if event["code"] not in ("run.start", "run.end"):
                events.append({key: str(event[key])[:120] for key in ("level", "code", "title", "source")
                               if key in event})
        except (TypeError, ValueError, KeyError):
            continue
    return events


def pet_issue(message):
    # Never forward pet names, OCR output or exception text.
    for key, label in (("exclusive pets under the pointer", "Kiosk could not verify the Exclusive Pets tab on hover"),
                       ("crown shop", "Crown Shop did not close"), ("social", "Social menu failed"),
                       ("go to player", "Go to Player failed"), ("pavilion", "Pet Pavilion travel failed"),
                       ("loading", "Loading screen was not confirmed"), ("arrival", "Arrival was not confirmed"),
                       ("spellbook", "Spellbook not detected"), ("equip", "Pet equipment check failed"),
                       ("world", "World travel failed"), ("snack", "Snack selection failed"),
                       ("energy", "Energy check failed"), ("experience", "Experience check failed")):
        if key in message.lower():
            return label
    return "Pet task could not finish"


class Repairs:
    def __init__(self, window, folder, token=""):
        self.w = window
        self.path = folder / "repairs.json"
        self.handoff = ""
        self.queue = Queue()
        self.enabled, self.history, self.plan = False, [], None
        self.timer = QTimer()
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.tick)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.enabled = data.get("enabled") is True
            self.history = data.get("history", [])[:12]
            self.plan = data.get("plan")
            if self.plan:
                if (self.enabled and token and self.phase == "Restarting"
                        and secrets.compare_digest(token, self.plan.get("token", ""))):
                    self.plan.pop("token")
                    self.event("Ready", "Launcher restarted. Checking the session and run settings.")
                    self.timer.start()
                else:
                    self.stop("Launcher interrupted. No replay on a normal startup.")
        except FileNotFoundError:
            pass
        except Exception:
            self.enabled, self.history, self.plan = False, [], None

    @property
    def phase(self):
        return self.history[0]["phase"] if self.history else ""

    def snapshot(self):
        return dict(enabled=self.enabled, busy=bool(self.plan), history=self.history)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(self.snapshot(), plan=self.plan)), encoding="utf-8")
        tmp.replace(self.path)

    def configure(self, enabled):
        self.enabled = enabled
        if self.plan and not enabled and self.phase not in ("Retrying", "Publishing"):
            self.stop("Automatic repairs turned off.", "Cancelled")
        else:
            self.save()

    def event(self, phase, message):
        item = self.history[0]
        item["phase"] = phase
        item["steps"].append(dict(at=int(time.time()), phase=phase, text=message))
        if phase in FINAL:
            self.plan = None
            self.timer.stop()
        self.save()

    def stop(self, message, phase="Review"):
        if self.plan.get("installed") and self.phase != "Publishing":
            try:
                repair.undo(self.plan["change"])
                message += " Original wait restored."
            except Exception:
                message += " Check the file on the PC. Automatic rollback was unsafe."
                phase = "Review"
        self.event(phase, message)

    def started(self):
        # A user or scheduler starting another run supersedes a pending repair.
        if self.plan and self.phase not in ("Retrying", "Publishing"):
            try:
                self.stop("Another task started. Pending replay cancelled.", "Cancelled")
            except Exception:
                self.enabled = False

    def worker(self, work):
        key = self.history[0]["id"]
        def send(phase, value):
            self.queue.put((key, phase, value))

        def run():
            try:
                work(send)
            except repair.Review as exc:
                send("Review", str(exc))
            except Exception:
                send("Review", "Repair worker could not finish. Check Codex and Git on the PC.")
        Thread(target=run, daemon=True, name="wizard-repair").start()

    def context(self):
        w = self.w
        state = w.energy.state
        return [w.settings["farming"], w.schedule.enabled, w.schedule.quit_after_auto,
                w.schedule.due, w.schedule.reason, state.rate, state.reserve, state.plants]

    def finished(self, task, level, issue, *, safe=False, automatic=False, arg=None, events=None):
        try:
            if self.plan and self.phase == "Retrying" and self.plan["task"] == task:
                if level != "success":
                    self.stop("The retry did not finish cleanly. No more attempts.")
                elif self.plan.get("installed"):
                    change = self.plan["change"]
                    self.event("Publishing", "Replay passed. Saving the tested fix to GitHub.")
                    self.worker(lambda send: send("Recovered", "Published fix " + repair.publish(change)))
                else:
                    self.event("Recovered", "Retry completed. No files changed.")
                return
            if not self.enabled or level != "error" or self.plan or self.w.closing:
                return
            session = detect_game()
            sensitive = SENSITIVE.search(issue) or any(
                (e["code"].startswith("login.") or SENSITIVE.search(e["title"]))
                for e in events or [] if e["level"] in ("error", "warning"))
            allowed = bool(safe and not sensitive and session.kind in ("closed", "client")
                           and task in ("gardening", "trivia", "farming", "train"))
            self.plan = dict(task=task, automatic=automatic, arg=arg, session=asdict(session),
                             context=self.context(), expires=time.time()+900)
            label = "Scheduled gardening" if automatic else repair.TASKS[task]
            self.history.insert(0, dict(id=secrets.token_hex(8), task=label, at=int(time.time()), steps=[]))
            del self.history[12:]
            self.event("Reported", issue[:160])
            if sensitive:
                self.stop("Sensitive step. No screenshot or report sent to Codex.")
                return
            report = dict(task=task, issue=issue[:160], replayAllowed=allowed, events=events or [])
            photo = repair.game_crop() if allowed and task != "trivia" and session.kind == "client" else None
            self.event("Diagnosing", "Codex is checking the failed step" +
                       (" and a cropped game panel." if photo else " using the run report."))
            self.timer.start()
            self.worker(lambda send: send("prepared", repair.prepare(report, photo, send)))
        except Exception:
            self.abort()

    def abort(self):
        try:
            if self.plan:
                self.stop("Recovery stopped. Check the launcher on the PC.")
        except Exception:
            self.timer.stop()
            self.enabled = False
            self.plan = None

    def tick(self):
        try:
            while self.plan and not self.queue.empty():
                key, phase, value = self.queue.get_nowait()
                if self.history[0]["id"] != key:
                    continue
                if phase == "prepared":
                    self.plan["change"] = value
                    self.event("Waiting", "Waiting for an unlocked PC and one minute without input.")
                elif phase == "Review":
                    self.stop(value)
                else:
                    self.event(phase, value)
            if not self.plan or self.phase in ("Retrying", "Publishing", "Restarting"):
                return
            if time.time() >= self.plan["expires"]:
                self.stop("The 15-minute recovery window expired.")
                return
            if self.phase in ("Waiting", "Ready"):
                self.advance()
        except repair.Review as exc:
            self.stop(str(exc))
        except Exception:
            self.abort()

    def advance(self):
        w, plan = self.w, self.plan
        if current_job(w) or blocked(w) or desktop_blocker() or not w.history.isHidden():
            return
        if (not self.enabled or self.context() != plan["context"] or asdict(detect_game()) != plan["session"]
                or (plan["automatic"] and not w.schedule.enabled)):
            self.stop("The game session, energy settings or schedule changed.")
            return
        change = plan["change"]
        if self.phase == "Waiting" and change:
            repair.install(plan["task"], change)
            plan["installed"] = True
            self.handoff = plan["token"] = secrets.token_hex(16)
            self.event("Restarting", "Fix installed. Restarting the launcher before one retry.")
            w.reload_launcher()
            if not w.reloading:
                self.handoff = ""
                self.stop("The launcher could not restart.")
            return
        if change:
            repair.validate(change)
        # Persist consumption BEFORE the worker starts. Restarting cannot duplicate a batch.
        self.event("Retrying", "Retrying once with the original run settings.")
        if plan["automatic"]:
            w.select("Gardening")
            w.toggle_run(automatic=True)
        else:
            controls = w.companion.controls
            if plan["task"] == "train":
                controls.state()  # refresh the energy plan, including the gardening reserve
            controls.start(plan["task"], plan["arg"])
        if self.plan and self.phase == "Retrying" and not current_job(w):
            self.stop("The launcher could not confirm a safe start.")
