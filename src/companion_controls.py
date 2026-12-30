"""Access launcher state on the Qt thread. Phone commands are deliberately not shell or UI input."""
from concurrent.futures import Future, TimeoutError
from dataclasses import asdict
import secrets
import time

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication

from src.activity_timeline import load_timeline, preview_path
from src.snack_balance import snack_balance, snack_inventory
from src.companion_api import Unavailable
from src.energy import garden_action, TrainingBudget
from src.garden_auto import desktop_blocker
from src.garden_status import readings
from src.launcher_commands import navigation_blocker, start_navigation
from src.launcher_exit import ExitWorker
from src.launcher_creation import CreationWorker
from src.launcher_deletion import DeletionWorker
from src.pet_strategy import HATCH_GOLD
from src.pet_eggs import EARLY_HATCH_LIMIT
from src.trivia_history import launcher_recent, DAILY_LIMIT
from src.trivia_stats import daily_streak
from src.utils.game_session import detect_game


def current_job(w):
    lib = w.pets.library
    if lib.worker:
        return "Training" if lib.training else "Kiosk" if lib.searching else "Pet scan"
    if isinstance(w.process, CreationWorker):
        return "New wizard"
    if isinstance(w.process, DeletionWorker):
        return "Character review"
    if isinstance(w.process, ExitWorker):
        return "Quit & Exit" if w.process.quit_profile else "Save & Exit"
    if w.process:
        if w.bot == "home":
            return "Start W101"
        return w.bot.title()
    if w.gear.enabled:
        return "Gear scan"
    if getattr(w, "play_all", None) and w.play_all.active:
        return "Play All"
    return ""


def blocked(w, *, from_overlay=False):
    if (w.closing or w.reloading or (w.overlay.active and not from_overlay) or w.debug.worker or w.gear.draft
            or not w.account.isHidden() or not w.debug.isHidden() or QApplication.activeModalWidget()):
        return "Close the open panel or finish setup on your PC."
    if w.pets.build() != w.pets.original:
        return "Save the edited pet goal on your PC first."
    state = desktop_blocker()
    if state == "focus":
        return "Windows is switching windows. Try again in a moment."
    if state not in ("", "active"):
        return "Unlock Windows on your PC first."
    return ""


class Controls(QObject):
    request = Signal(object)

    def __init__(self, window, folder):
        super().__init__(window)
        self.w, self.folder = window, folder
        self.pairing = None
        self.ticket = self.last_job = None
        self.timeline = []
        self.refresh_at = 0
        self.request.connect(self._execute, Qt.QueuedConnection)

    def dispatch(self, route, body, token):
        future = Future()
        self.request.emit((future, route, body, token, self.pairing))
        try:
            return future.result(timeout=5)
        except TimeoutError:
            future.cancel()
            raise Unavailable("Launcher busy. Check the current activity before retrying.") from None

    @Slot(object)
    def _execute(self, request):
        future, route, body, token, pairing = request
        if not future.set_running_or_notify_cancel():
            return
        try:
            if not pairing or self.pairing is not pairing or not pairing.valid(token):
                raise Unavailable("Pair this phone again.")
            if route == "state":
                answer = self.state()
            elif route == "image":
                row = next((r for r in self.timeline if r["id"] == body.get("id") and r.get("preview")), None)
                path = row and preview_path(self.folder, row)
                if not path:
                    raise Unavailable("That targeting image is no longer available.")
                answer = path.read_bytes()
            elif route == "action":
                answer = self.action(body)
            else:
                raise Unavailable("Unknown operation.")
            future.set_result(answer)
        except Exception as exc:
            future.set_exception(exc)

    def _context(self):
        w = self.w
        job = current_job(w)
        # A stop must never apply to a different worker. Invalidate open confirmation sheets too.
        return (job, id(w.process), id(w.pets.library.worker), w.schedule.run, w.schedule.due,
                w.schedule.enabled, w.schedule.quit_after_auto,
                w.pets.original, w.reward_request, w.confirm.isVisible(), w.energy.state.rate,
                w.energy.state.reserve, w.energy.state.plants, w.observer.world_session,
                (w.wizards.profiles.active, w.wizards.detected, w.wizards.status)
                if getattr(w, "wizards", None) and not job else None)

    def state(self):
        w = self.w
        lib = w.pets.library
        job = current_job(w)
        now = time.monotonic()
        context = self._context()
        if not self.ticket or context != self.ticket[1] or now >= self.ticket[2]:
            self.ticket = (secrets.token_urlsafe(20), context, now + 90)
        if self.last_job != job or now >= self.refresh_at:
            self.timeline = load_timeline(self.folder)
            self.last_job, self.refresh_at = job, now + 15
        plant = next(iter(readings()), None)
        w.dashboard.refresh_garden(plant, w.schedule, bool(w.scan_warning), time.time())
        if not job:
            w.energy.update_plan(w.pets, w.dashboard.garden_visit, garden_action(plant, w.scan_warning),
                                 plant, w.gear.saved["sets"])
        energy = w.energy.snapshot()
        try:
            recent = launcher_recent()
        except Exception:
            recent = None
        goal = w.pets.original if w.pets.original in w.pets.builds else None
        plan = lib.breeding_plan(project=goal) if goal and not w.pets.read_error else None
        target = plan.parent.pet.name if plan and plan.parent else None
        egg = lib.egg_action(plan)
        if egg:
            target = egg["name"]
        training = lib._training_id(plan) if plan and plan.route == "train" and not lib.error else None
        garden = w.dashboard.rows["Gardening"]
        game = w.observer.kind or detect_game().kind
        from src.play_all import plan as play_plan
        wizard_block = w.wizards.blocker if getattr(w, "wizards", None) else ""
        run_block = w.wizards.run_blocker if getattr(w, "wizards", None) else ""
        return dict(wizardBlock=run_block, navigationBlock=navigation_blocker(w),
                    objective=w.observer.quest.objective,
                    playAll=play_plan(w, energy, recent), ticket=self.ticket[0], job=job, game=game, blocked=blocked(w) if not job else "",
                    repairs=w.repairs.snapshot() if getattr(w, "repairs", None) else None,
                    canExit=not wizard_block and not job and game == "client" and w.observer.world_session is not None,
                    step=(w.gear.prompt if w.gear.enabled else w.game_monitor.detail.text()) if job else "",
                    prompt=w.confirm.text() if job == "Trivia" and w.confirm.isVisible() else "",
                    profiles=w.wizards.snapshot() if getattr(w, "wizards", None) else None,
                    energy=energy, balances=w.wizards.wallet() if getattr(w, "wizards", None) else w.energy.wallet(),
                    garden=dict(plant=asdict(plant) if plant else None, auto=w.schedule.enabled,
                                snacks=snack_balance(self.folder, w.energy.state.plants, plant),
                                reason=w.schedule.reason, quit=w.schedule.quit_after_auto,
                                warning=bool(w.scan_warning), due=garden.deadline, action=w.dashboard.garden_action,
                                label=garden.caption.text(), urgent=garden.tone == "warning",
                                progress=garden.meter.fraction),
                    trivia=dict(done=len(recent.completed), total=recent.total or DAILY_LIMIT, streak=daily_streak(),
                                reset=recent.next_change if recent.full else None) if recent else None,
                    timeline=self.timeline,
                    gear=[row["name"] for row in w.gear.saved["sets"]],
                    pets=dict(goal=goal.name if goal else "", goals=[b.name for b in w.pets.builds],
                              route=plan.route if plan else "", name=target, train=training,
                              checkId=lib._check_id(plan, goal),
                              talentChecks=[p.name for p in lib.pets if p.key in lib.talent_checks],
                              partner=lib._partner_id(plan, goal) if plan else None, hatchGold=HATCH_GOLD,
                              hatchReady=lib.hatch_ready if lib.hatch_ready > time.time() else None,
                              portrait=lib.training_portrait(w.energy.pet),
                              hatchTimer=lib.hatch_timer(energy["rate"]),
                              retryNote=lib._retry_note(),
                              eggs=lib.egg_inventory(), egg=egg, earlyLimit=EARLY_HATCH_LIMIT,
                              watch=lib.watch.enabled, snacks=snack_inventory(self.folder),
                              collection=[dict(name=p.name, body=p.body, age=p.age, xp=p.experience_label,
                                               talents=p.talents) for p in lib.pets]))

    def action(self, body):
        w = self.w
        lib = w.pets.library
        name, arg = body.get("name"), body.get("value")
        if (not self.ticket or body.get("ticket") != self.ticket[0] or self.ticket[1] != self._context()
                or time.monotonic() >= self.ticket[2]):
            raise Unavailable("The launcher changed. Check the latest status and try again.")
        self.ticket = None
        self.refresh_at = 0
        job = current_job(w)
        if job:
            if name == "stop":
                if w.gear.enabled:
                    w.gear.cancel()
                else:
                    w.stop()
                return {"message": "Stop requested"}
            if name == "ready" and job == "Trivia" and w.confirm.isVisible():
                w.ready()
                return {"message": "Confirmation sent"}
            raise Unavailable("A task is already running.")
        reason = blocked(w)
        if reason:
            raise Unavailable(reason)
        if name == "wizard":
            if (not isinstance(arg, str) or not getattr(w, "wizards", None)
                    or not w.wizards.select(arg)):
                raise Unavailable("Wizard profile unavailable. Refresh and try again.")
            return {"message": "Viewing " + w.wizards.profiles.entries[arg].name}
        if name == "repairs" and type(arg) is bool and getattr(w, "repairs", None):
            w.repairs.configure(arg)
        elif name in ("auto", "quit", "watch") and type(arg) is bool:
            if name == "watch":
                lib.watch.configure(arg)
            elif name == "auto":
                w.toggle_auto(arg)
            elif w.schedule.enabled:
                w.toggle_garden_quit(arg)
            else:
                raise Unavailable("Enable garden auto-run first.")
        elif name == "energy" and isinstance(arg, dict) and len(arg) == 1 and next(iter(arg)) in (
                "enabled", "rate", "reserve", "plants", "snack", "gear", "cap"):
            try:
                w.energy.configure(arg)
            except (ValueError, TypeError):
                raise Unavailable("Check the energy setting.") from None
        elif name == "goal" and isinstance(arg, str) and any(g.name == arg for g in w.pets.builds):
            w.pets.choose_goal(next(g for g in w.pets.builds if g.name == arg))
        else:
            self.start(name, arg)
            if not current_job(w):
                raise Unavailable("Task did not start. Check the launcher.")
            return {"message": current_job(w) + " started"}
        w.refresh_overview()
        return {"message": "Setting updated"}

    def start(self, name, arg):
        w = self.w
        if name == "navigate":
            try:
                start_navigation(w, arg)
            except ValueError as exc:
                raise Unavailable(str(exc)) from None
            return
        if name == "playAll":
            w.play_all.start(arg)
            if not w.play_all.active:
                raise Unavailable(w.play_all.message or "No tasks are ready.")
            return
        if name == "trivia":
            try:
                recent = launcher_recent()
            except Exception:
                raise Unavailable("Trivia progress unavailable.") from None
            if recent.full:
                raise Unavailable("All quizzes are complete. Wait for reset.")
            w.select("Trivia")
            w.toggle_run()
            return
        if getattr(w, "wizards", None) and name != "startGame":
            reason = w.wizards.blocker if name in ("exit", "gear") else w.wizards.run_blocker
            if reason:
                raise Unavailable(reason)
        session = detect_game()
        game = session.kind
        if game in ("unknown", "multiple"):
            raise Unavailable("Check the open Wizard101 windows first.")
        if name in ("exit", "gear") and game != "client":
            raise Unavailable("Open Wizard101 first.")
        if name == "startGame":
            if game not in ("closed", "launcher"):
                raise Unavailable("Wizard101 is already open.")
            w.select("Home")
            w.toggle_run(start_game=True)
        elif name == "exit":
            if session != w.observer.world_session:
                raise Unavailable("Enter the world and show the energy orb first.")
            w.select("Home")
            w.save_exit()
        elif name == "petStep":
            from src.play_all import pet_step, start_pet_step
            step = pet_step(w)
            if not step or step["id"] != arg or not start_pet_step(w, step):
                raise Unavailable("The pet step changed. Refresh the Guide.")
        elif name in ("gardening", "questing"):
            w.select(name.title())
            w.toggle_run()
        elif name == "gear":
            w.select("Gear")
            w.gear.start()
        elif name in ("scan", "train", "preview", "skip", "kiosk", "hatchEgg", "checkTalents"):
            w.select("Pets")
            lib = w.pets.library
            lib.selected = None
            w.pets.switch("Collection" if name == "scan" else "Guide")
            if name == "scan":
                lib.start()
                return
            if name == "hatchEgg":
                if not arg or arg != lib.step.get("eggId"):
                    raise Unavailable("Refresh the Guide and check the saved egg.")
                lib.start(egg_id=arg)
                return
            if name == "checkTalents":
                if not arg or arg != lib.step.get("checkId"):
                    raise Unavailable("The pending pet check changed. Refresh the Guide.")
                lib.start(check_id=arg)
                return
            if name == "kiosk":
                if lib.cooling_down():
                    raise Unavailable("Hatching is still on cooldown.")
                # Older phone pages explicitly promised a search without hatching.
                if (not isinstance(arg, dict) or arg.get("gold") != HATCH_GOLD or not arg.get("id")
                        or arg.get("earlyLimit") != EARLY_HATCH_LIMIT or arg["id"] != lib.step.get("partnerId")):
                    raise Unavailable("Refresh the Guide and check the hatch price.")
                lib.start(partner_id=arg["id"])
                return
            start_training(w, name, arg)
        else:
            raise Unavailable("Unknown action.")


def start_training(w, name, arg, *, garden_session=None, owned=False):
    """Revalidate the selected Guide step and spending limit for either launcher."""
    lib = w.pets.library
    if (not isinstance(arg, dict) or not lib.review or not arg.get("id")
            or arg["id"] != lib.step.get("trainingId")):
        raise Unavailable("The pet recommendation changed. Check the Guide.")
    budget = None
    runs = arg.get("runs") if name == "train" else 1
    if name != "preview":
        forecast = w.energy.for_pet(lib.review, lib.step["target"])
        try:
            budget = TrainingBudget.from_plan(forecast, lib.review, runs)
        except (ValueError, KeyError, TypeError):
            raise Unavailable("Check your available energy and gardening reserve.") from None
        if w.scan_warning or budget.cost != lib.step.get("skipCost"):
            raise Unavailable("Check your garden scan and pet costs first.")
    lib.start(training_id=arg["id"], budget=budget, batch=name == "train", garden_session=garden_session, owned=owned,
              requested_runs=runs if name == "train" else None, skip_once=name == "skip")
