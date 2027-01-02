"""Local React renderer. Only allow named launcher actions and display data."""
from base64 import b64encode
from dataclasses import asdict
import json
import time
from secrets import token_urlsafe

from PySide6.QtCore import QFile, QIODevice, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QPainterPath, QRegion
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from src.launcher import ROOT
from src.launcher_commands import navigation_blocker, start_navigation
from src.automation.wizard_creation import CreationRequest
from src.launcher_deletion import DeletionReview, available as disposable_wizard
from src.activity_timeline import load_timeline, preview_path
from src.snack_balance import snack_balance, snack_inventory
from src.energy import TrainingBudget, garden_action
from src.play_all import pet_step, plan as play_plan, start_pet_step, training_runs
from src.launcher_pets import STAT_ICONS
from src.launcher_theme import LIGHT
from src.pet_builds import ATTRIBUTES, BODIES, MAX_CAPS, RULES, bonuses, summary
from src.pet_collection import RARITIES, portrait_path, rank_collection
from src.pet_pool import ORDER
from src.pet_family import Family, Kiosk, kiosk_portrait
from src.trivia_history import DAILY_LIMIT
from src.trivia_stats import daily_streak, load_attempts


def document(title_height=0):
    folder = ROOT / "desktop" / "dist"
    js = (folder / "main.js").read_text(encoding="utf-8")
    css = (folder / "main.css").read_text(encoding="utf-8")
    channel = QFile(":/qtwebchannel/qwebchannel.js")
    if not channel.open(QIODevice.ReadOnly):
        raise OSError("Missing Qt web channel")
    client = bytes(channel.readAll()).decode()
    nonce = token_urlsafe(24)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; font-src data:;
    style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'">
    <style>:root {{--title-height: {title_height}px}}{css}</style></head><body><div id="root"></div>
    <script nonce="{nonce}">{client}</script><script nonce="{nonce}">{js}</script></body></html>"""


class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        return main and url.scheme() == "data" and self.url().isEmpty()

    def createWindow(self, kind):
        return None


def garden_state(w):
    g = w.garden
    state = dict(index=g.index, count=len(g.records), auto=w.schedule.enabled,
                 snacks=snack_balance(w.pets.library.path.parent, w.energy.state.plants,
                                      g.records[0] if g.records else None),
                 quitAfterAuto=w.schedule.quit_after_auto,
                 autoNote=w.auto_note.text(), missed=w.schedule.reason == "expired",
                 missedAt=getattr(g.missed, "missed_at", None), warning=w.scan_warning)
    if g.records:
        g.tick()
        action = garden_action(g.records[0], g.scan_missed)
        if action and not g.index:
            due = g.check_at if g.tone == "success" else None
            if g.tone == "warning" or g.records[0].stage == "Elder" or g.records[0].condition:
                due = time.time()
            state["energy"] = w.energy.project(due, action, reading=g.records[0])
        state.update(stage=g.stage.text(), health=g.health.text(), tone=g.tone,
                     percent=g.growth.percent, elder=g.elder_remaining.text(), note=g.note.text(),
                     stageTime=g.remaining.text(), next=g.next_check.text() if not g.index else "",
                     until=g.until_check.text(), effect=g.counts.text(), likes=g.listing.rows,
                     missing=g.missing.rows, reading=asdict(g.records[g.index]))
    return state


def family_state(lib, ids):
    family = lib.family
    records = family.project(lib.goal)

    def node(pet):
        if isinstance(pet, str):
            visitor = family.kiosk[pet]
            return dict(asdict(visitor), ref=pet, photo=pet, kiosk=True, talents=visitor.talents)
        return dict(asdict(pet), ref=portrait_path(lib.path, pet).stem, photo=ids.get(pet.key))

    return dict(records=[dict(first=node(h.first), second=node(h.second), child=node(h.child),
                              day=h.day, gold=h.gold, screenshot=h.screenshot) for h in records],
                kiosk=[node(k) for k in family.kiosk],
                linked=[ids[h.child.key] for h in family.hatches if h.child.key in ids],
                error=lib.family_error, issue=lib.hatch_error)


def pets_state(w):
    p = w.pets
    lib = p.library
    build = p.build()
    state = dict(tab=p.page, tabs=list(p.tabs), goals=[b.name for b in p.builds], build=asdict(build),
                 original=p.original.name, saved=p.original in p.builds, error=lib.error,
                 canSave=p.save.isEnabled(), total=p.total.toolTip(), note=p.note.text(),
                 results=[r.text() for r in p.results], scan=bool(lib.worker),
                 training=bool(lib.worker and lib.training), trainResult=lib.train_result,
                 autoUpdate=lib.watch.enabled, autoMessage=lib.watch.message,
                 message=lib.note.text(), scanResult=lib.result, valid=lib.goal is not None)
    if p.page == "Goal":
        state.update(bodies=BODIES, talents=sorted(RULES), stats=ATTRIBUTES, max=MAX_CAPS,
                     effects={name: rule.effect for name, rule in RULES.items()})
        return state
    ranked = rank_collection(lib.pets, lib.goal) if lib.goal else []
    entries = {r.pet.key: r for r in ranked}
    state["collection"] = []
    state["eggs"] = lib.egg_inventory()
    ids = {pet.key: i for i, pet in enumerate(lib.pets)}
    members = lib.family.members(lib.goal)
    state["project"] = bool(members)
    if lib.tree:
        state["family"] = family_state(lib, ids)
        plan = lib.breeding_plan()
        state["family"]["suggested"] = ([ids[r.pet.key] for r in plan.pair.members]
                                        if plan and plan.route == "pair" else [])
        state["family"]["canRecord"] = lib.goal in p.builds and not lib.error
    for pet in [r.pet for r in ranked] or lib.pets:
        entry = entries.get(pet.key)
        item = dict(asdict(pet), id=ids[pet.key],
                    selected=pet == lib.selected, experience=pet.experience_label,
                    matches=entry.matches if entry else [], place=entry.place if entry else 0)
        if entry and pet == lib.selected:
            base = pet.base_caps()
            item.update(short=entry.short, uncertain=entry.uncertain,
                        projection=summary(bonuses(base, build.slots), pet.body) if base else "",
                        slots=entry.fit.slots if pet.pool and entry.fit else [])
        state["collection"].append(item)
    if p.page in ("Guide", "Collection"):
        state["snacks"] = snack_inventory(lib.path.parent) if lib.path else None
        state["talentInfo"] = {
            name: dict(effect=RULES[name].effect if name in RULES else None,
                       rarity=ORDER[name][2] if name in ORDER else None)
            for name in {t for pet in lib.pets for t in pet.talents}
        }
        state["rarities"] = RARITIES
    if lib.guide:
        state["guide"] = lib.step
        state["hatchTimer"] = lib.hatch_timer(w.energy.state.rate)
        state["searching"] = bool(lib.worker and lib.searching)
        if lib.step.get("eggId") and lib.saved_egg and lib.search_result:
            state["searchResult"] = lib.search_result
        if (lib.search_id and lib.search_id == lib.step.get("partnerId")
                and not (lib.cooldown and lib.search_result and lib.search_result["level"] == "success")):
            state["searchResult"] = lib.search_result
            if (lib.search_result and lib.search_result["level"] != "error"
                    and lib.complete and not lib.canceling and not lib.problem):
                state["partners"] = lib.partners
        state["button"] = lib.primary.text()
    return state


def home_action(w, name, energy):
    """Offer the same manual actions as the bot pages, when applicable."""
    if name != "Trivia" and getattr(w, "wizards", None) and w.wizards.run_blocker:
        return None
    if name == "Trivia":
        if w.recent is not None and not w.recent.full:
            return "Resume" if w.recent.completed else "Run Trivia"
    elif name == "Gardening":
        return w.dashboard.garden_action
    elif name == "Questing":
        return "Start Questing"
    elif name == "Pets":
        if not w.pets.library.pets and not w.pets.library.error:
            return "Scan collection"
        if training_runs(w, energy):
            return "Train…"
    return None


def home_state(w):
    client = w.overlay.active or w.dashboard.rows["Questing"].session == "client"
    blocked = w.wizards.exit_blocker if w.wizards else ""
    if client and not blocked and not w.home_exit_session():
        blocked = "Return to the world with your energy orb visible, then open the overlay with Shift + Tab."
    result = {"energy": w.energy.snapshot(),
              "canExit": client and not blocked,
              "exitBlock": blocked if client else "",
              "inWorld": client and w.observer.world_session is not None and not (w.wizards and w.wizards.blocker),
              "lastExit": w.energy.wallet()}
    if getattr(w, "wizards", None):
        result["profiles"] = w.wizards.snapshot()
        result["lastExit"] = w.wizards.wallet()
    result["playAll"] = play_plan(w, result["energy"], w.recent)
    for name, row in w.dashboard.rows.items():
        data = dict(status=row.status.text(), value=row.value.text(),
                    action=home_action(w, name, result["energy"]))
        if name == "Pets":
            data.update(status=data["status"].lstrip("· "), count=len(w.pets.library.pets),
                        hatchTimer=w.pets.library.hatch_timer(result["energy"]["rate"]),
                        route=w.energy.route)
            step = result["playAll"]["petStep"]
            if step and not (getattr(w, "wizards", None) and w.wizards.run_blocker):
                data.update(step=step, action=step["label"])
        elif name == "Questing":
            data["session"] = row.session
        elif name == "Trivia":
            data["segments"] = row.meter.segments
            data["streak"] = daily_streak()
        elif name == "Gardening":
            data["stage"] = w.dashboard.garden_stage
        if name != "Pets":
            data["note"] = row.note.text()
        if row.meter:
            data.update(primary=row.primary.text(), caption=row.caption.text(), when=row.when.text(),
                        deadline=row.deadline, fraction=row.meter.fraction, tone=row.tone)
        result[name] = data
    return result


class Bridge(QObject):
    changed = Signal(str)
    portraits = Signal(str)
    icons = Signal(str)

    def __init__(self, window, view):
        super().__init__(view)
        self.w, self.view = window, view
        self.ready = self.dispatching = False
        self.mounted = False
        self.offer_training = False
        self.last = None
        self.photo_keys = None
        self.history = None
        self.activity = None
        self.timeline = None
        self.revision = 0
        self.deletion_review = None

    def snapshot(self):
        w = self.w
        data = dict(page=w.bot, theme="light" if w.colors == LIGHT else "dark",
                    status=w.current_status, revision=self.revision)
        if getattr(w, "wizards", None):
            data["wizardId"] = w.wizards.profiles.active
            data["wizardBlock"] = w.wizards.blocker if w.bot == "gear" else w.wizards.run_blocker
        if w.bot != "home":
            self.deletion_review = None
            self.timeline = None
        if w.bot == "home":
            data["home"] = home_state(w)
            target = disposable_wizard(w.wizards) if getattr(w, "wizards", None) else None
            if target:
                data["deletableWizard"] = target.key
            review = self.deletion_review
            if review and review.target == target and time.monotonic() < review.expires:
                data["deletionToken"] = review.token
            else:
                self.deletion_review = None
            if self.timeline is None:
                folder = w.schedule.folder
                self.timeline = load_timeline(folder.parent if folder else None)
            data["home"]["timeline"] = self.timeline
        elif w.bot == "gear":
            data["gear"] = w.gear.snapshot()
        elif w.bot == "pets":
            data["pets"] = pets_state(w)
            guide = data["pets"].get("guide")
            if guide and guide.get("trainingId"):
                energy = w.energy.for_pet(w.pets.library.review, guide["target"])
                data["pets"]["energy"] = energy
                data["pets"]["trainingWarning"] = w.scan_warning or energy.get("warning")
                data["pets"]["offerTraining"] = self.offer_training
            self.send_portraits()
        else:
            if self.activity is None or self.activity[0] != tuple(w.log.history):
                self.activity = (tuple(w.log.history), [json.loads(line) for line in reversed(w.log.history)])
            data.update(action=None if w.action.isHidden() else w.action.text(),
                        hint=w.hint.text(), description=w.description.text(),
                        activity=self.activity[1])
            if w.bot == "gardening":
                data["garden"] = garden_state(w)
            elif w.bot == "questing":
                data["objective"] = w.observer.quest.objective
                data["navigationBlock"] = navigation_blocker(w)
                data["patrolOverlay"] = w.observer.patrols.enabled
                data["patrolRadius"] = w.observer.patrols.percent
                data["patrolIssue"] = w.observer.patrols.issue
            elif w.bot == "trivia":
                r = w.recent
                if self.history is None:
                    attempts, warning = load_attempts()
                    self.history = dict(runs=[dict(asdict(a), started=a.started.isoformat()) for a in attempts],
                                        warning=warning)
                data["trivia"] = dict(self.history, done=len(r.completed), total=r.total or DAILY_LIMIT,
                                      streak=daily_streak(),
                                      reset=r.next_change if r.full else None, elapsed=w.run_timer.elapsed,
                                      last=r.last_reward_seconds)
        if data.get("wizardBlock") and w.bot in ("gardening", "questing"):
            data.update(action=None, hint=data["wizardBlock"])
        return data

    @Slot(str, result=str)
    def gardenPreview(self, key):
        """Only the existing last-care image for a matching failed visit."""
        folder = self.w.schedule.folder
        if self.w.bot == "home" and folder:
            item = next((r for r in self.timeline or () if r["id"] == key and r.get("preview")), None)
            path = item and preview_path(folder.parent, item)
            if path:
                try:
                    return "data:image/png;base64," + b64encode(path.read_bytes()).decode("ascii")
                except OSError:
                    pass
        return ""

    def send_portraits(self):
        lib = self.w.pets.library
        if self.photo_keys is lib.pets:
            return
        photos = {}
        paths = [(i, portrait_path(lib.path, pet)) for i, pet in enumerate(lib.pets)]
        paths.extend((key, kiosk_portrait(lib.family_path, key)) for key in lib.family.kiosk)
        for i, path in paths:
            try:
                raw = path.read_bytes()
                if raw.startswith(b"\x89PNG") and len(raw) < 512000:
                    photos[i] = "data:image/png;base64," + b64encode(raw).decode()
            except OSError:
                pass
        self.photo_keys = lib.pets
        self.portraits.emit(json.dumps(photos))

    def publish(self):
        if not self.ready or self.view.isHidden() or self.w.process or self.dispatching:
            return
        payload = json.dumps(self.snapshot(), ensure_ascii=False)
        if self.last != payload:
            self.last = payload
            self.changed.emit(payload)

    @Slot()
    def connectUI(self):
        self.deletion_review = None
        self.last = self.photo_keys = None
        self.ready = True
        icons = {}
        for effect in {rule.effect for rule in RULES.values()}:
            name = STAT_ICONS.get(effect, effect.lower().replace(" ", "_"))
            try:
                raw = (ROOT / "assets" / "pet_stats" / (name + ".png")).read_bytes()
                icons[effect] = "data:image/png;base64," + b64encode(raw).decode()
            except OSError:
                continue
        self.icons.emit(json.dumps(icons))
        self.publish()

    @Slot()
    def rendered(self):
        self.mounted = True

    @Slot()
    def displayError(self):
        self.view.fallback()

    @Slot(str, str)
    def command(self, action, raw):
        w = self.w
        limit = 12000 if action == "gearSave" and w.bot == "gear" else 2048
        if (not self.ready or self.view.isHidden() or self.dispatching or len(raw) > limit or
                w.process or w.closing or w.reloading or not w.account.isHidden() or not w.debug.isHidden()):
            return
        self.dispatching = True
        try:
            # Any command consumes the pending dialog, including cancel or navigation.
            review, self.deletion_review = self.deletion_review, None
            arg = json.loads(raw)
            self.offer_training = False
            if w.pets.library.worker:
                if action == "scanStop":
                    w.stop()
            elif w.play_all.active:
                return
            elif action == "reload":
                w.reload_launcher()
            elif w.bot == "home" and action == "wizard" and isinstance(arg, str) and w.wizards:
                w.wizards.select(arg)
            elif w.bot == "home" and action == "createWizard":
                request = CreationRequest.parse(arg)
                if request:
                    w.new_wizard(request)
            elif w.bot == "home" and action == "beginWizardDeletion" and w.wizards:
                target = disposable_wizard(w.wizards)
                if target and target.key == arg:
                    self.deletion_review = DeletionReview(target)
            elif w.bot == "home" and action == "confirmWizardDeletion" and review:
                request = review.confirm(arg)
                if request:
                    w.review_wizard(request)
            elif w.bot == "home" and action == "energy":
                w.energy.configure(arg)
            elif w.bot == "home" and action == "saveExit":
                w.save_exit()
            elif w.bot == "home" and action == "startGame":
                w.toggle_run(start_game=True)
            elif w.bot == "home" and action == "playAll":
                self.history = None
                # Validate while the launcher is still visible. lock(True) leaves
                # the overlay when the first worker is ready to take over.
                w.play_all.start(arg, from_overlay=w.overlay.active)
            elif w.bot == "home" and action == "quickPet" and isinstance(arg, str):
                w.refresh_overview()
                step = pet_step(w)
                if step and step["id"] == arg:
                    self.history = None
                    start_pet_step(w, step)
            elif w.bot == "home" and action == "quickRun" and arg in ("Gardening", "Trivia", "Pets", "Questing"):
                w.refresh_overview()
                w.refresh_game()
                if not home_action(w, arg, w.energy.snapshot()):
                    return
                self.history = None
                self.offer_training = arg == "Pets" and bool(w.pets.library.pets)
                w.select(arg)
                if arg == "Pets" and not self.offer_training and w.bot == "pets":
                    w.pets.switch("Collection")
                    w.pets.library.start()
                elif arg != "Pets" and w.bot == arg.lower():
                    w.toggle_run()
            elif action == "select" and arg in ("Home", "Trivia", "Gardening", "Questing", "Pets", "Gear"):
                self.history = None
                w.select(arg)
            elif w.bot == "gear" and action == "gearScan":
                w.gear.start()
                if w.gear.enabled:
                    w.overlay.leave()
            elif w.bot == "gear" and action == "gearStop":
                w.gear.cancel()
            elif w.bot == "gear" and action == "gearSave":
                w.gear.save(arg)
            elif w.bot == "gear" and action == "gearDiscard":
                w.gear.discard()
            elif action == "patrolOverlay" and w.bot == "questing" and type(arg) is bool:
                w.observer.patrols.configure(arg)
            elif action == "patrolRadius" and w.bot == "questing":
                w.observer.patrols.set_radius(arg)
            elif action == "navigate" and w.bot == "questing" and isinstance(arg, str):
                # Keep the overlay visible for errors. lock(True) closes
                # it only once the selected wizard and client pass preflight.
                try:
                    start_navigation(w, arg, from_overlay=w.overlay.active)
                except ValueError as exc:
                    w.status_text(str(exc), "error")
            elif (action == "run" and arg == w.bot and w.bot in ("trivia", "gardening", "questing")
                  and not w.action.isHidden()):
                self.history = None
                w.toggle_run()
            elif action == "copy":
                w.log.copy_details()
            elif action == "clear":
                w.log.clear()
            elif w.bot == "gardening":
                if action == "auto" and type(arg) is bool:
                    w.toggle_auto(arg)
                elif action == "gardenQuit" and type(arg) is bool:
                    w.toggle_garden_quit(arg)
                elif action == "reading" and type(arg) is int and 0 <= arg < len(w.garden.records):
                    w.garden.show_index(arg)
                elif action == "debug":
                    w.open_debug()
                elif action == "mockLog":
                    w.open_mock_log()
            elif w.bot == "pets":
                self.pet_action(action, arg)
        except (ValueError, TypeError, IndexError):
            return
        finally:
            self.dispatching = False
            self.publish()

    def pet_action(self, action, arg):
        p = self.w.pets
        lib = p.library
        batch = action == "trainBatch"
        if batch:
            if not isinstance(arg, dict) or type(arg.get("runs")) is not int or arg["runs"] < 1:
                return
            requested, arg = arg["runs"], arg.get("id")
        if action == "tab" and arg in p.tabs:
            lib.hatch_error = ""
            p.switch(arg)
        elif action == "petAuto" and p.page == "Collection" and type(arg) is bool:
            lib.watch.configure(arg)
        elif action == "recordHatch" and lib.tree and p.page == "Family tree":
            if lib.family_error or lib.error or not lib.goal or lib.goal not in p.builds:
                return
            try:
                self.record_hatch(lib, arg)
            except (ValueError, OSError) as exc:
                lib.hatch_error = str(exc) if isinstance(exc, ValueError) else "Couldn’t save the hatch."
            else:
                lib.hatch_error = ""
                self.photo_keys = None
                lib.render()
        elif action == "goal" and type(arg) is int and 0 <= arg < len(p.builds):
            p.choose_goal(p.builds[arg])
            self.revision += 1
        elif action == "new":
            p.new()
            self.revision += 1
        elif action == "pet" and p.page in ("Collection", "Guide") and type(arg) is int and 0 <= arg < len(lib.pets):
            if p.page == "Guide":
                p.switch("Collection")
            lib.detail(lib.pets[arg])
        elif action == "collectionPlan" and p.page == "Guide":
            lib.selected = None
            lib.render()
        elif action == "back":
            lib.list_pets()
        elif action == "hatchEgg" and lib.guide and p.page == "Guide" and isinstance(arg, str):
            lib.start(egg_id=arg)
        elif action == "checkTalents" and lib.guide and p.page == "Guide" and isinstance(arg, str):
            lib.start(check_id=arg)
        elif action == "guide" and lib.guide and p.page == "Guide" and not lib.step.get("eggId"):
            lib.primary_action()
        elif action in ("train", "skipOnce", "trainBatch") and p.page == "Guide" and isinstance(arg, str):
            paid = action != "train"
            budget = None
            if lib.review and lib.step.get("trainingId") == arg:
                forecast = self.w.energy.for_pet(lib.review, lib.step.get("target"))
                runs = (forecast.get("pet") or {}).get("runsNow")
                if runs and forecast.get("enabled") and not forecast.get("warning"):
                    budget = TrainingBudget.from_plan(forecast, lib.review, min(requested, runs) if batch else runs)
            if paid and (not budget or budget.cost != lib.step.get("skipCost") or self.w.scan_warning):
                lib.train_result = dict(level="error", title="Skip unavailable",
                                        detail="Recheck the Guide and garden allowance. No energy spent.")
                return
            lib.start(training_id=arg, budget=budget, skip_once=action == "skipOnce", batch=batch,
                      requested_runs=requested if batch else None)
        elif action == "findPartner" and p.page == "Guide" and isinstance(arg, str):
            lib.start(partner_id=arg)
        elif action == "scan" and p.page == "Collection" and not lib.selected:
            lib.start()
        elif p.page == "Goal":
            if action == "save":
                p.save_current()
            elif action == "delete":
                p.delete()
            elif action == "max":
                p.fill_caps()
            elif action == "edit" and isinstance(arg, list) and len(arg) == 2:
                key, value = arg
                if type(key) is not int or not isinstance(value, str) or len(value) > 60:
                    return
                if key == 0:
                    p.name.setText(value)
                elif 1 <= key <= 7:
                    ([p.body] + p.choices)[key-1].setEditText(value)
                elif 8 <= key < 13 and value.isdecimal():
                    p.caps[key-8].setValue(min(int(value), MAX_CAPS[key-8]))
                return
            self.revision += 1

    @staticmethod
    def record_hatch(lib, data):
        def owned(index):
            if type(index) is not int or not 0 <= index < len(lib.pets):
                raise ValueError("Choose a scanned pet.")
            return lib.pets[index]

        if not isinstance(data, dict) or data.get("goal") != lib.goal.name or not isinstance(data.get("day"), str):
            raise ValueError("Check the goal and date.")
        second = data.get("second")
        if isinstance(second, dict):
            second = Kiosk(second.get("name"), second.get("body"))
        elif not isinstance(second, str):
            second = owned(second)
        if Family.load(lib.family_path) != lib.family:
            raise ValueError("The family changed. Reload the launcher before saving.")
        updated = lib.family.record(lib.goal, owned(data.get("first")), second,
                                    owned(data.get("child")), data["day"], data.get("gold"))
        updated.save(lib.family_path)
        lib.family = updated


class Desktop(QWebEngineView):
    """Embedded local document. Native dialogs, game monitors and F8 stay in Qt."""
    def __init__(self, window):
        html = document(window.bar.height())
        super().__init__(window.shell)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setAcceptDrops(False)
        profile = QWebEngineProfile(self)
        page = Page(profile, self)
        self.setPage(page)
        for option in ("LocalContentCanAccessRemoteUrls", "LocalContentCanAccessFileUrls",
                       "JavascriptCanOpenWindows", "LocalStorageEnabled", "AllowRunningInsecureContent"):
            page.settings().setAttribute(getattr(QWebEngineSettings, option), False)
        self.channel = QWebChannel(self)
        self.bridge = Bridge(window, self)
        self.channel.registerObject("launcher", self.bridge)
        page.setWebChannel(self.channel)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.renderProcessTerminated.connect(self.fallback)
        QTimer.singleShot(12000, self, self.check_ready)
        page.setHtml(html)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # The web surface fills all four corners inside the native gold rim.
        mask = QPainterPath()
        mask.addRoundedRect(0, 0, self.width(), self.height(), 12, 12)
        self.setMask(QRegion(mask.toFillPolygon().toPolygon()))

    def poll(self):
        w = self.bridge.w
        if self.isVisible() and (w.bot != "pets" or w.pets.library.worker or w.pets.page == "Guide"):
            self.bridge.publish()

    def check_ready(self):
        if not self.bridge.mounted and not self.isHidden():
            self.fallback()

    def fallback(self, *_):
        self.timer.stop()
        self.bridge.ready = False
        self.hide()
        w = self.bridge.w
        w.observer.stop()
        w.desktop = None
        w.bar.menu.show()
        w.escape.setEnabled(not w.account.isHidden() or not w.back.isHidden())
        w.home.setVisible(w.account.isHidden())
        w.fit_window()

    def sync(self):
        w = self.bridge.w
        native = w.pinned or not w.debug.isHidden()
        active = not native and w.account.isHidden()
        w.home.setVisible(native and w.account.isHidden())
        self.setVisible(active)
        if active:
            self.page().setBackgroundColor(QColor(w.colors["surface"]))
            QTimer.singleShot(0, self.bridge.publish)
        # Settings is native but uses the same shell geometry as the web pages.
        return not native
