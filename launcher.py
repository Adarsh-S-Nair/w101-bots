"""Windows desktop launcher. Open with Launch W101.bat or python launcher.py."""
import ctypes
from datetime import datetime
import math
import os
from queue import Empty, Queue
import sys
import time

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QLockFile, QProcess, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout,
                               QLabel, QVBoxLayout, QWidget)

from src.account_settings import AccountSettings
from src.launcher_companion import Companion
from src.launcher import (ROOT, bot_command, load_settings, save_settings,
                          start_process)
from src.launcher_vision import QuestVision
from src.quest_vision import PREFIX as QUEST_VISION
from src.launcher_control import QUEST_BOOK, CAPTCHA_PROMPT, LOGIN_PROMPT, REWARD_PROMPT, SAVE_EXIT_PROMPT
from src.launcher_activity import Event, parse_event
from src.activity_timeline import record_task
from src.run_diagnostics import capture_failure
from src.launcher_feed import ActivityPanel
from src.launcher_dashboard import Dashboard, RunList
from src.launcher_garden import GardenPanel
from src.launcher_garden_debug import GardenDebug
from src.launcher_monitor import GameMonitor, PetNotice, WidgetPreview
from src.widget_position import WidgetPosition
from src.launcher_pets import PetPanel
from src.garden_auto import GardenAuto, desktop_blocker, local_folder, local_time, next_visit
from src.launcher_energy import EnergyMonitor
from src.launcher_exit import ExitWorker
from src.launcher_creation import CreationWorker
from src.launcher_deletion import DeletionWorker, available as disposable_wizard
from src.energy import garden_action
from src.launcher_observer import GameObserver
from src.launcher_wizards import WizardMonitor
from src.wizard_profiles import PROFILE_ENV, Profiles, account_folder
from src.play_all import PlayAll
from src.companion_api import Unavailable
from src.companion_controls import start_training
from src.launcher_gear import GearPanel
from src.launcher_overlay import GameOverlay
from src.garden_status import readings
from src.launcher_progress import RunTimer, TriviaProgress, format_run_time
from src.launcher_theme import GoldFrame, colors_for, stylesheet
from src.launcher_widgets import AutoSwitch, RingButton, Selector, Sidebar, TitleBar, button, pixmap
from src.trivia_history import Recent, launcher_recent
from src.utils.game_session import GameSession, detect_game

TITLE = "W101 Bot Launcher"
BOTS = {"Trivia": "Answer quizzes in Chrome.",
        "Gardening": "Tend, harvest and replant crops.",
        "Questing": "Follow the Quest Helper arrow.",
        "Pets": "Plan a pet goal."}
SECTIONS = ("Home", *BOTS, "Gear")
GARDEN_STATUS = {
    "closed": "Wizard101 is closed. It will open automatically.",
    "launcher": "Wizard101 launcher open. Sign-in will resume there.",
    "client": "Wizard101 is open. Using the current session.",
    "multiple": "Multiple windows detected. Keep one game open.",
    "unknown": "Couldn’t check whether Wizard101 is open.",
}


def restyle(widget, key, value):
    widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class Launcher(QWidget):
    SHADOW_MARGIN = 16

    def __init__(self, schedule=None, profiles=None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(TITLE)
        self.desktop = None
        self.setWindowIcon(QIcon(str(ROOT / "assets/launcher.ico")))
        self.settings = load_settings()
        self.colors = colors_for(self.settings["theme"])
        self.process = None
        self.review_after_start = self.creation_after_start = None
        self.waiting_on_chrome = False
        self.reward_request = None
        self.stopping = self.closing = False
        self.reloading = False
        self.repairs = None
        self.repair_safe = False
        self.reload_key = QShortcut("Ctrl+R", self, activated=self.reload_launcher)
        self.reload_key.setAutoRepeat(False)
        self.pinned = False
        self.scan_warning = ""
        self.garden_menu_warning = ""
        self.garden_exit_session = None
        self.garden_exit_allowed = False
        self.garden_review = None
        self.run_problem = None
        self.schedule = schedule or GardenAuto()
        self.wizards = WizardMonitor(self, profiles) if profiles else None
        self.energy = EnergyMonitor()
        shared = profiles.path.parent if profiles else (self.schedule.folder.parent if self.schedule.folder else None)
        self.auto_timer = QTimer(self, interval=5000)
        self.auto_timer.timeout.connect(self.check_auto)
        self.recent = Recent()
        self.early_run = False
        self.reward_unavailable = False
        self.reset_timer = QTimer(self, interval=1000)
        self.reset_timer.timeout.connect(self.update_reset)
        self.overview_timer = QTimer(self, interval=30000)
        self.overview_timer.timeout.connect(lambda: self.refresh_overview(reuse=True))
        self.game_timer = QTimer(self, interval=3000)
        self.game_timer.timeout.connect(self.refresh_game)
        self.monitor = QTimer(self, interval=60)
        self.monitor.timeout.connect(self.poll)
        if sys.platform == "win32":
            self.hotkey = QTimer(self, interval=30)
            self.hotkey.timeout.connect(self.watch_stop_key)
        else:
            QShortcut("F8", self, activated=self.stop)

        # Keep the effect on a static surface behind the animated WebEngine view.
        self.shadow_surface = QFrame(self, objectName="shadowSurface")
        self.shadow_surface.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shadow = QGraphicsDropShadowEffect(self.shadow_surface)
        self.shadow_surface.setGraphicsEffect(self.shadow)
        self.shell = GoldFrame(self, objectName="shell")
        self.sidebar = Sidebar(SECTIONS, self)
        self.sidebar.selected.connect(self.select)
        self.slide = QVariantAnimation(self, duration=170)
        self.slide.setStartValue(0)
        self.slide.setEndValue(self.sidebar.WIDTH)
        self.slide.setEasingCurve(QEasingCurve.InOutCubic)
        self.slide.valueChanged.connect(self.reveal_sidebar)
        layout = QGridLayout(self.shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.setRowStretch(1, 1)
        self.bar = TitleBar(self)
        layout.addWidget(self.bar, 0, 0)
        self.account = AccountSettings(self.settings["theme"], self.change_theme, self.schedule.folder)
        self.play_all = PlayAll(self)
        self.companion = Companion(self, shared) if shared else None
        if self.companion:
            self.companion.controls.folder = self.schedule.folder.parent
        self.account.mobile.setEnabled(self.companion is not None)
        self.escape = QShortcut("Escape", self, activated=self.escape_panel)
        self.escape.setEnabled(False)
        self.account.hide()
        layout.addWidget(self.account, 1, 0)
        self.home = QWidget(objectName="nativePage")
        layout.addWidget(self.home, 1, 0)
        content = QVBoxLayout(self.home)
        content.setContentsMargins(24, 17, 24, 20)
        content.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(9)
        self.back = RingButton("back", self.go_back, "Back")
        self.back.setToolTip("Back (Esc)")
        header.addWidget(self.back)
        self.heading = QLabel(objectName="heading")
        self.heading.setFixedHeight(34)
        header.addWidget(self.heading)
        header.addStretch()
        self.status = QLabel(objectName="status")
        header.addWidget(self.status)
        self.context = QLabel(objectName="muted")
        header.addWidget(self.context)
        self.history_button = button("historyButton", " History", self.open_history)
        header.addWidget(self.history_button)
        content.addLayout(header)
        self.description = QLabel(objectName="muted")
        content.addWidget(self.description)
        content.addSpacing(20)

        self.dashboard = Dashboard()
        self.dashboard.selected.connect(self.select)
        self.dashboard.expired.connect(lambda: self.refresh_overview(reuse=True))
        content.addWidget(self.dashboard)
        self.history = RunList()
        self.history.resized.connect(self.fit_window)
        content.addWidget(self.history)
        self.pets = PetPanel()
        header.addWidget(self.pets.open)
        self._bind_pets()
        content.addWidget(self.pets)
        self.gear = GearPanel(self.pets.library.path.with_name("gear-sets.json"))
        content.addWidget(self.gear)
        self.debug = GardenDebug()
        self.widget_position = WidgetPosition((shared or self.pets.library.path.parent) / "game-widget.json")
        self.debug.monitor.placement = self.widget_position
        self.widget_preview = WidgetPreview(self.widget_position)
        self.widget_preview.error.connect(self.account.position_error)
        self.widget_preview.finished.connect(lambda: self.account.move_widget.setText("Move widget"))
        self.observer = GameObserver(self)
        self.widget_preview.finished.connect(self.observer.wake)
        self.observer.window_changed.connect(self.refresh_game)
        self.debug.hide()
        content.addWidget(self.debug)
        self.bot_panel = QWidget()
        content.addWidget(self.bot_panel)
        content = QVBoxLayout(self.bot_panel)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.progress = TriviaProgress()
        self.vision = QuestVision()
        self.game_monitor = GameMonitor(self.progress, placement=self.widget_position)
        self.pet_notice = PetNotice(self)
        self.gear.notice.connect(self.pet_notice.notify)
        self.gear.cleared.connect(self.pet_notice.dismiss)
        self.overlay = GameOverlay(self)
        content.addWidget(self.progress)
        self.run_timer = RunTimer()
        content.addWidget(self.run_timer)
        self.last_reward = QLabel(objectName="muted")
        content.addWidget(self.last_reward)
        self.garden = GardenPanel()
        content.addWidget(self.garden)
        self.auto_row = QWidget()
        auto_row = QHBoxLayout(self.auto_row)
        auto_row.setContentsMargins(0, 7, 0, 6)
        auto_row.addWidget(QLabel("Auto-run", objectName="plantCaption"))
        auto_row.addStretch()
        self.auto_note = QLabel(objectName="muted")
        auto_row.addWidget(self.auto_note)
        self.auto_switch = AutoSwitch()
        self.auto_switch.clicked.connect(self.toggle_auto)
        auto_row.addWidget(self.auto_switch)
        content.addWidget(self.auto_row)
        self.quit_row = QWidget()
        quit_row = QHBoxLayout(self.quit_row)
        quit_row.setContentsMargins(0, 0, 0, 6)
        quit_row.addWidget(QLabel("Quit after auto-run", objectName="plantCaption"))
        quit_row.addStretch()
        quit_row.addWidget(QLabel("Only if it opened Wizard101", objectName="muted"))
        self.quit_switch = AutoSwitch()
        self.quit_switch.setAccessibleName("Quit after auto-run")
        self.quit_switch.setToolTip("Use Save & Exit only if Auto-run opened Wizard101 and the visit and scan succeeded.")
        self.quit_switch.clicked.connect(self.toggle_garden_quit)
        quit_row.addWidget(self.quit_switch)
        content.addWidget(self.quit_row)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        content.addSpacing(8)
        content.addWidget(self.hint)
        content.addSpacing(15)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.activity = button("activity", " Activity", self.toggle_log)
        actions.addWidget(self.activity)
        self.debug_button = button("copy", "Debug tools", self.open_debug)
        actions.addWidget(self.debug_button)
        self.mock_log = button("copy", "Mock log", self.open_mock_log)
        self.mock_log.setToolTip("View the latest mock cycle in Debug tools")
        actions.addWidget(self.mock_log)
        actions.addStretch()
        self.confirm = button("confirm", "I’m signed in", self.ready)
        self.confirm.hide()
        self.action = button("launch", "", self.toggle_run)
        self.countdown = QLabel(objectName="countdown")
        self.countdown.setFixedHeight(36)
        self.countdown.hide()
        actions.addWidget(self.countdown)
        for control in (self.confirm, self.action):
            control.setFixedHeight(36)
            actions.addWidget(control)
        content.addLayout(actions)
        self.log = ActivityPanel()
        content.addWidget(self.log)
        self.garden.resized.connect(self.fit_window)
        self.select("Home")
        self.show_auto()
        self.log.hide()
        self.apply_theme()
        QApplication.styleHints().colorSchemeChanged.connect(self.system_theme_changed)
        self.setFocus()

    def _bind_pets(self):
        self.pets.status_changed.connect(self.pet_status)
        self.pets.library.detail_changed.connect(self.pet_status)
        self.pets.resized.connect(self.fit_window)
        self.pets.library.busy.connect(self.pet_scan_busy)
        self.pets.library.training_ready.connect(self.train_verified_pet)
        self.pets.library.progress.connect(self.pet_scan_step)
        self.pets.library.skip_clicked.connect(self.energy.account_for_skip)

    def bind_gear_repairs(self):
        self.gear.scan_started.connect(self.repairs.started)
        self.gear.scan_failed.connect(lambda: self.repairs.finished("gear", "error", "Gear scan did not finish."))

    def switch_wizard(self, folder):
        """Replace wizard-specific state while idle. Keep the desktop and account running."""
        self.energy.stop()
        old_pets, old_gear = self.pets, self.gear
        self.schedule = GardenAuto(folder / "gardening")
        self.account.editor.folder = self.schedule.folder
        self.scan_warning = self.garden_menu_warning = ""
        self.garden_review = self.garden_exit_session = None
        self.garden_exit_allowed = False
        self.energy = EnergyMonitor()
        self.energy.start(folder)
        self.pets = PetPanel()
        self.gear = GearPanel(folder / "gear-sets.json")
        self._bind_pets()
        self.observer.bind_readers()
        for old, new in ((old_pets, self.pets), (old_pets.open, self.pets.open), (old_gear, self.gear)):
            self.home.layout().replaceWidget(old, new)
            new.setVisible(not old.isHidden())
            old.hide()
            old.deleteLater()
        self.pets.recolor(self.colors)
        self.pet_notice.dismiss()
        self.pets.library.watch.notice.connect(self.pet_notice.notify)
        self.pets.library.watch.cleared.connect(self.pet_notice.dismiss)
        self.gear.notice.connect(self.pet_notice.notify)
        self.gear.cleared.connect(self.pet_notice.dismiss)
        if self.repairs:
            self.bind_gear_repairs()
        if self.companion:
            controls = self.companion.controls
            controls.folder = folder
            controls.ticket = None
            controls.timeline = []
            controls.refresh_at = 0
            self.companion.last_due = None
        if self.desktop:
            bridge = self.desktop.bridge
            bridge.timeline = bridge.photo_keys = None
            bridge.offer_training = False
            self.pets.library.busy.connect(bridge.publish)
        self.show_auto()
        if self.bot in ("pets", "gear", "gardening"):
            self.select(self.bot.title())
        self.observer.wake()

    def nativeEvent(self, kind, message):
        if sys.platform == "win32" and kind == b"windows_generic_MSG":
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam == GameOverlay.HOTKEY:  # WM_HOTKEY
                self.overlay.toggle()
                return True, 0
        return super().nativeEvent(kind, message)

    def reload_launcher(self):
        """Reload application code from this checkout without stopping a worker."""
        if self.play_all.active or self.process or self.pets.library.worker or self.debug.worker or self.closing or self.reloading:
            return
        if not self.account.isHidden() and (self.account.username.isModified()
                                            or self.account.password.text() or self.account.confirming):
            self.account.message("Save or clear your edits before reloading.", "warning")
            return
        self.reloading = True
        if not self.close():
            self.reloading = False
            self.observer.wake()

    def restore_reload(self, args):
        """Restore navigation from the old launcher, including legacy overlay arguments."""
        if len(args) not in (3, 7, 10) or args[0] not in SECTIONS:
            return
        self.select(args[0])
        try:
            self.move(int(args[1]), int(args[2]))
            if (self.bot == "pets" and len(args) == 10 and args[7] == "--pet-tab"
                    and args[8] in self.pets.tabs and args[9].startswith("--goal=")):
                goal = args[9].removeprefix("--goal=")
                build = next((b for b in self.pets.builds if b.name == goal), None)
                if build:
                    self.pets.show_build(build)
                if build or not goal:
                    self.pets.switch(args[8])
            self.overlay.restore(args[3:7])
        except (ValueError, OverflowError):
            pass

    def escape_panel(self):
        if not self.debug.isHidden():
            self.close_debug()
        elif not self.account.isHidden():
            self.account.go_back()
        elif self.bar.menu.isChecked():
            self.toggle_sidebar(False)
        elif not self.back.isHidden():
            self.go_back()

    def toggle_sidebar(self, opened):
        self.bar.menu.setChecked(opened)
        self.escape.setEnabled(opened or not self.back.isHidden())
        if opened:
            if self.sidebar.isHidden():
                self.place_sidebar()
                self.sidebar.show()
            self.sidebar.items[self.bot.title()].setFocus()
        else:
            self.bar.menu.setFocus()
            if not self.sidebar.exposed:
                self.reset_sidebar()
                return
        self.slide.setDirection(QAbstractAnimation.Forward if opened else QAbstractAnimation.Backward)
        if self.slide.state() != QAbstractAnimation.Running:
            self.slide.start()

    def place_sidebar(self):
        # At the left screen edge, reveal the drawer over the content, leaving
        # the title bar accessible. The launcher itself stays where it was.
        overlay = self.overlay.active or self.x() < self.screen().availableGeometry().left()
        self.sidebar.place(self.shell.geometry(), self.bar.height(), overlay)

    def moveEvent(self, event):
        super().moveEvent(event)
        if not self.sidebar.isHidden():
            self.place_sidebar()

    def reveal_sidebar(self, width):
        self.sidebar.reveal(width)
        if not width and not self.bar.menu.isChecked():
            self.sidebar.hide()

    def reset_sidebar(self):
        if not self.sidebar.isHidden():
            self.slide.stop()
            self.bar.menu.setChecked(False)
            self.escape.setEnabled(not self.back.isHidden())
            self.reveal_sidebar(0)

    def system_theme_changed(self):
        if self.settings["theme"] == "System":
            self.apply_theme()

    def change_theme(self, theme):
        self.settings["theme"] = theme
        self.apply_theme()
        try:
            save_settings(self.settings)
        except OSError:
            self.account.message("Couldn’t save the theme preference.", "error")

    def apply_theme(self):
        self.colors = colors_for(self.settings["theme"])
        self.shadow.setColor(QColor(self.colors["shadow"]))
        self.setStyleSheet(stylesheet(self.colors))
        self.sidebar.recolor(self.colors)
        self.bar.recolor(self.colors)
        for selector in self.findChildren(Selector):
            selector.recolor(self.colors)
        self.log.recolor(self.colors)
        self.debug.log.recolor(self.colors)
        self.garden.recolor(self.colors)
        self.pets.recolor(self.colors)
        self.dashboard.recolor(self.colors)
        self.history.recolor(self.colors)
        self.history_button.setIcon(QIcon(pixmap("history", self.colors["secondary"], 16)))
        for widget in (self.progress, self.run_timer):
            widget.colors = self.colors
            widget.update()
        if self.account.notice.text():
            self.account.message(self.account.notice.text(), self.account.notice_color)
        self.status_text(*self.current_status)
        self.set_log(not self.log.isHidden())

    def toggle_settings(self):
        if self.process or self.pets.library.worker or not self.debug.isHidden():
            return
        self.reset_sidebar()
        opening = self.account.isHidden()
        if opening:
            self.account.refresh()
        else:
            self.widget_preview.dismiss()
            self.account.reset()
        self.home.setVisible(not opening)
        self.account.setVisible(opening)
        if not opening and not self.history.isHidden():
            self.history.load()
        elif not opening and self.bot == "home":
            self.refresh_overview()
        elif not opening and self.bot == "trivia":
            self.status_text("Ready")
            self.description.setText(BOTS["Trivia"])
            self.refresh_history()
        self.bar.editing(opening)
        self.escape.setEnabled(opening or (not self.desktop and not self.back.isHidden()))
        self.setFocus()
        self.fit_window()

    def open_mock_log(self):
        if self.process or self.bot != "gardening" or not self.debug.isHidden():
            return
        self.open_debug()
        self.debug.cycle.setChecked(True)
        self.debug.toggle_activity()

    def open_debug(self):
        if self.process or self.bot != "gardening":
            return
        self.reset_sidebar()
        self.game_timer.stop()
        self.bar.editing(True)
        self.back.show()
        self.escape.setEnabled(True)
        self.bot_panel.hide()
        self.heading.setText("Debug tools")
        self.description.setText("Gardening   /   Plot center and spell coverage")
        self.status_text("Preview only", "info")
        self.debug.show()
        self.fit_window()

    def close_debug(self):
        self.debug.reset()
        self.debug.hide()
        self.bar.editing(False)
        self.escape.setEnabled(False)
        self.select("Gardening")

    def pet_status(self):
        if self.bot == "pets":
            self.status.setVisible(bool(self.pets.status[0]))
            self.status_text(*self.pets.status)

    def new_wizard(self, request):
        if (self.bot != "home" or self.process or self.pets.library.worker or self.debug.worker
                or self.play_all.active or self.closing or self.reloading):
            return
        session = detect_game()
        if session.kind in ("closed", "launcher"):
            self.toggle_run(start_game=True, creation_request=request)
        else:
            self._start_creation(request, session)

    def _start_creation(self, request, session, *, stream=False):
        self.process = CreationWorker(request, session)
        self.process.step.connect(self.game_monitor.set_step)
        self.process.finished.connect(self.creation_finished)
        self.lock(True)
        self.observer.wake()
        self.game_monitor.present("New wizard", self.colors, self.screen(), stream=stream, creating=request)
        self.hide()
        self.process.start()

    def creation_finished(self):
        worker, self.process = self.process, None
        worker.deleteLater()
        self.lock(False)
        self.observer.wake()
        if self.closing:
            self.close()
            return
        if worker.level == "success":
            self.showMinimized()
        else:
            self.reveal()
        self.game_monitor.show_result("New wizard", worker.message, worker.level, timeout=12000)

    def review_wizard(self, request):
        if (self.bot != "home" or not self.wizards or request.expired()
                or disposable_wizard(self.wizards) != request.target):
            return
        session = detect_game()
        if session.kind in ("closed", "launcher"):
            self.toggle_run(start_game=True, review_request=request)
            return
        self._start_review(request, session)

    def _start_review(self, request, session, *, selection_only=False):
        if session.kind != "client" or request.expired() or request.target != disposable_wizard(self.wizards):
            self.reveal()
            self.game_monitor.show_result("Character review stopped",
                                          "Check the profile and game, then confirm again on Home.", "warning")
            return
        self.process = DeletionWorker(request, session, selection_only=selection_only)
        self.process.step.connect(self.game_monitor.set_step)
        self.process.finished.connect(self.deletion_finished)
        self.lock(True)
        self.observer.wake()
        self.game_monitor.present("Character review", self.colors, self.screen())
        self.hide()
        self.process.start()

    def deletion_finished(self):
        worker, self.process = self.process, None
        worker.deleteLater()
        self.lock(False)
        self.wizards.reset("unknown")
        level = "warning"
        if worker.returned_to_roster:
            profiles = self.wizards.profiles
            try:
                profiles.archive_deleted(worker.request.target)
            except (ValueError, OSError):
                worker.message = "Check the roster. Local profile could not be archived. Do not retry deletion."
            else:
                self.switch_wizard(profiles.bind())
                self.refresh_overview(reuse=True)
                if self.desktop:
                    self.desktop.bridge.publish()
                level = "success"
                worker.message = "Returned to the roster. Archived the local profile and its history."
        self.observer.wake()
        if self.closing:
            self.close()
            return
        self.reveal()
        self.game_monitor.show_result("Character review", worker.message, level, timeout=12000)

    def home_exit_session(self):
        # Shift+Tab pauses the observer. Bind the request to the original
        # client, then let the worker verify the live world after focus returns.
        if self.overlay.active:
            return GameSession("client", self.overlay.game[1]) if self.overlay.game else None
        return self.observer.world_session

    def save_exit(self):
        session = self.home_exit_session()
        if (self.bot != "home" or self.process or self.pets.library.worker or self.debug.worker
                or (self.wizards and self.wizards.exit_blocker)
                or self.closing or self.reloading or not self.energy.path or not session or detect_game() != session):
            self.refresh_game()
            return
        self._start_save_exit("home", session)

    def _start_save_exit(self, source, session=None, *, recovered=False, quit_profile=None):
        if self.process or self.closing or self.reloading or (source != "home" and session is None):
            return
        if self.repairs and source == "home":
            self.repairs.started()
        save_profile = self.wizards.run_target if source == "home" and self.wizards and not quit_profile else None
        self.process = ExitWorker(self.energy, expected_session=session, recovered=recovered,
                                  quit_profile=quit_profile, save_profile=save_profile)
        self.exit_source = source
        self.process.step.connect(self.exit_step)
        self.process.finished.connect(self.exit_finished)
        self.lock(True)
        self.observer.wake()
        if source == "home":
            self.game_monitor.present("Quit & exit" if quit_profile else "Save & exit",
                                      self.colors, self.screen(), wizard=self.run_wizard())
            self.hide()
        else:
            self.exit_step("Starting Save & Exit…")
        self.process.start()

    def exit_step(self, message):
        if self.game_monitor.timer.isActive():
            self.game_monitor.set_step(message)
        if self.exit_source == "pets":
            self.pets.library.record("save_exit.step", message=message)
        elif self.exit_source == "gardening":
            self.schedule.record("save_exit.step", message=message)

    def exit_finished(self):
        worker, self.process = self.process, None
        quit_only = worker.quit_profile is not None
        task = "Quit & Exit" if quit_only else "Save & Exit"
        summary = "Wizard101 closed" if quit_only else "Balances saved · Wizard101 closed"
        if self.wizards and worker.saved and self.energy.last_exit:
            self.wizards.update_crowns(self.energy.last_exit.crowns)
        if worker.error and self.schedule.folder and not worker.isInterruptionRequested():
            capture_failure(self.schedule.folder.parent, "exit")
        if self.repairs and worker.error and self.exit_source == "home" and not worker.isInterruptionRequested():
            self.repairs.finished("exit", "error", "Save & Exit did not finish.")
        if self.companion:
            message = ""
            if self.exit_source == "home":
                message = f"{task} stopped." if worker.error else summary + "."
            if worker.backpack_alert:
                message = f"{message} {worker.backpack_alert}".strip()
            if message:
                self.companion.notify(message)
        if self.schedule.folder and self.exit_source != "pets":
            record_task(self.schedule.folder.parent, "Home", task,
                        "Check" if worker.error else "Done",
                        ("Balances saved · Exit stopped" if worker.saved else "Exit stopped")
                        if worker.error else summary)
            if self.desktop:
                self.desktop.bridge.timeline = None
        worker.deleteLater()
        self.lock(False)
        self.observer.wake()
        if self.exit_source != "home":
            fields = dict(saved=worker.saved, closed=not worker.error)
            if self.exit_source == "gardening":
                self.schedule.record("save_exit.end", **fields)
            else:
                self.pets.library.record("save_exit.end", **fields)
        if self.closing:
            self.close()
            return
        if self.exit_source == "gardening":
            detail = f"Save & Exit stopped. {worker.error}" if worker.error else "Balances saved. Wizard101 closed."
            self.finish("Completed", "warning" if worker.error else "success", detail=detail)
            return
        if self.exit_source == "pets":
            library = self.pets.library
            result = library.result if library.check_target else library.train_result
            if worker.error:
                result.update(level="warning", detail=f"{result['detail']} · Save & Exit stopped. {worker.error}")
            if self.repairs:
                self.repairs.finished("scan" if library.check_target else "train",
                                      "error" if worker.error else result["level"],
                                      "Save & Exit after the pet task did not finish.")
            self._show_pet_result(result, minimize=not worker.error, exited=not worker.error)
            return
        if self.play_all.stage == "saving":
            if worker.error or not worker.saved or self.play_all.cancelled:
                self.play_all.end("Play All stopped at Save & Exit.")
            elif self.play_all.last():
                return
        self.refresh_game()
        self.reveal()
        if worker.error:
            title = "Saved · Exit stopped" if worker.saved else f"{task} stopped"
            self.game_monitor.show_result(title, worker.error, "error")
        else:
            detail = "Energy sync skipped." if quit_only else "Balances saved on Home."
            self.game_monitor.show_result("Wizard101 closed", detail, "success")

    def refresh_pet_energy(self):
        # A new baby or a garden scan can change the plan without a visit to Home.
        reading = next(iter(readings()), None)
        self.dashboard.refresh_garden(reading, self.schedule, bool(self.scan_warning), time.time())
        self.energy.update_plan(self.pets, self.dashboard.garden_visit,
                                garden_action(reading, self.scan_warning), reading, self.gear.saved["sets"])

    def train_verified_pet(self, pet, result):
        lib = self.pets.library
        session = lib.handoff_session
        source = "after_talent_check" if lib.check_target and not lib.following_level else "after_hatch"
        if self.closing or self.reloading or (self.play_all.active and self.play_all.cancelled):
            return
        try:
            if (self.pets.read_error or self.pets.original != lib.goal or self.pets.build() != lib.goal
                    or lib.goal not in self.pets.builds):
                raise Unavailable("Review the saved pet goal.")
            if detect_game() != session:
                raise Unavailable("Wizard101 changed before training.")
            self.refresh_pet_energy()
            forecast = self.energy.snapshot()
            runs = (forecast.get("pet") or {}).get("runsNow")
            if self.energy.pet != pet or self.scan_warning or forecast.get("warning") or not forecast["enabled"]:
                raise Unavailable("Check the Guide, energy planner and garden scan.")
            if runs is None:
                raise Unavailable("Couldn’t confirm the training budget.")
            if not runs:
                raise Unavailable("No energy available after the gardening reserve.")
            owned = lib.exit_session == session
            start_training(self, "train", dict(id=lib.step["trainingId"], runs=runs),
                           garden_session=session, owned=owned)
            if not lib.worker:
                raise Unavailable("Check the Guide before training.")
        except Unavailable as exc:
            result["detail"] += f" Training paused. {exc}"
            lib.record("training_paused", name=pet.name, reason=str(exc))
            return
        if self.play_all.active:
            self.play_all.stage = "training"
            self.play_all.owned = owned
            self.play_all.requested = runs
        lib.record(source, name=pet.name, target=lib.batch_target, runs=runs)
        lib.report_progress(f"{pet.name} verified · Starting training…")

    def pet_scan_busy(self, busy):
        library = self.pets.library
        if self.repairs and busy:
            self.repairs.started()
        if (not busy and (library.training or library.check_target) and library.exit_session and not self.closing
                and not (self.play_all.active and self.play_all.cancelled)):
            session, library.exit_session = library.exit_session, None
            self._start_save_exit("pets", session)
            return
        self.lock(busy)
        if busy:
            label = "Find Partner" if library.searching else library.trainee.name if library.training else "pets"
            visible = self.game_monitor.present(label, self.colors, self.screen(), wizard=self.run_wizard())
            library.record("monitor", visible=visible)
            self.hide()
        elif self.closing:
            self.game_monitor.dismiss()
            self.close()
        else:
            result = (library.search_result if library.searching else
                      library.train_result if library.training else library.result)
            if result["level"] == "error" and not library.canceling:
                capture_failure(library.path.parent, "pets",
                                "train" if library.training else "kiosk" if library.searching else "scan")
            if self.repairs:
                from src.launcher_repair import pet_issue, SENSITIVE
                task = "train" if library.training else "kiosk" if library.searching else "scan"
                batch = library.training and library.batch_limit and not (library.skips or library.feeds)
                arg = dict(id=library.repair_training_id, runs=library.batch_limit) if batch else None
                issue = ("Sensitive account step" if SENSITIVE.search(library.problem or "") else
                         pet_issue(library.problem or ""))
                self.repairs.finished(task, result["level"], issue, arg=arg,
                                      safe=bool(batch and library.repair_safe and not library.canceling and not self.play_all.active))
            minimize = (library.training and result["level"] == "success" or
                        library.searching and library.partners and result["level"] != "error")
            self._show_pet_result(result, minimize=minimize)

    def _show_pet_result(self, result, *, minimize, exited=False):
        if self.companion:
            self.companion.notify("Pet task complete." if result["level"] == "success" else "Check your pet task.")
        if self.play_all.stage == "training" and self.play_all.trained(result["level"] == "success", exited):
            return
        if self.play_all.stage == "pets":
            if result["level"] != "success" or self.play_all.cancelled:
                self.play_all.end("Play All stopped at Pets.")
            elif self.play_all.last():
                return
        if minimize:
            self.showMinimized()
        else:
            self.reveal()
        self.game_monitor.show_result(**result)
        if result["level"] == "error":
            QApplication.alert(self)

    def pet_scan_step(self, message):
        if self.game_monitor.timer.isActive():
            library = self.pets.library
            self.game_monitor.set_step(message if library.training or library.searching else f"{message}\n{len(library.pending)} verified",
                                       "warning" if library.canceling else "active")

    def refresh_overview(self, *, reuse=False):
        if self.process or not self.account.isHidden():
            return
        if not self.history.isHidden():
            if self.history_day != datetime.now().date():
                self.history_day = datetime.now().date()
                self.history.change_week(0)
            return
        if self.bot != "home":
            return
        now = datetime.now()
        self.context.setText(f"{now:%A, %b} {now.day}")
        if not reuse or self.recent is None or (self.recent.next_change and self.recent.next_change <= time.time()):
            try:
                self.recent = launcher_recent()
            except Exception:
                self.recent = None
        records = readings()
        reading = records[0] if records else None
        self.dashboard.refresh(self.recent, self.schedule, reading, self.pets, bool(self.scan_warning))
        self.energy.update_plan(self.pets, self.dashboard.garden_visit,
                                garden_action(reading, self.scan_warning), reading, self.gear.saved["sets"])

    def open_history(self):
        if self.process or self.bot != "trivia":
            return
        self.reset_sidebar()
        self.reset_timer.stop()
        self.game_timer.stop()
        self.bot_panel.hide()
        self.history_button.hide()
        self.status.hide()
        self.description.hide()
        self.heading.setText("Trivia history")
        self.context.setText("This PC")
        self.context.show()
        self.history_day = datetime.now().date()
        self.history.load()
        self.history.show()
        self.back.show()
        self.escape.setEnabled(True)
        self.overview_timer.start()
        self.fit_window()

    def go_back(self):
        if self.process or self.pets.library.worker:
            return
        if not self.debug.isHidden():
            self.close_debug()
        elif not self.history.isHidden():
            self.select("Trivia")
        elif self.bot == "pets" and self.pets.page == "Collection" and self.pets.library.selected is not None:
            self.pets.library.list_pets()
        else:
            self.select("Home")

    def select(self, name, *, preserve_run=False):
        if name not in SECTIONS or self.pets.library.worker:
            return
        if name != "Questing":
            self.observer.patrols.configure(False)
        if self.bar.menu.isChecked():
            self.toggle_sidebar(False)
        self.overview_timer.stop()
        self.history.hide()
        self.back.setVisible(name != "Home")
        self.escape.setEnabled(name != "Home" and not self.desktop)
        entering_pets = name == "Pets" and self.bot != "pets"
        self.bot = name.lower()
        self.heading.setText(name)
        self.sidebar.set_current(name)
        self.dashboard.setVisible(self.bot == "home")
        self.history_button.setVisible(self.bot == "trivia" and not self.process)
        self.status.setVisible(self.bot != "home")
        self.context.setVisible(self.bot == "home")
        self.description.setText(BOTS.get(name, ""))
        bot_page = self.bot not in ("pets", "home", "gear")
        self.description.setVisible(bot_page)
        self.bot_panel.setVisible(bot_page)
        self.pets.setVisible(self.bot == "pets")
        self.pets.open.setVisible(self.bot == "pets")
        self.gear.setVisible(self.bot == "gear")
        if self.bot != "gear":
            self.gear.cancel()
        self.game_timer.stop()
        self.reset_timer.stop()
        if self.bot == "gear":
            self.status_text("Read only")
            self.fit_window()
            return
        if self.bot == "home":
            self.status_text("Ready")
            self.refresh_overview()
            self.refresh_game()
            self.game_timer.start()
            self.overview_timer.start()
            self.fit_window()
            return
        if self.bot == "pets":
            # Reopen the project guide unless the user left a goal in progress.
            if (entering_pets and self.pets.build() == self.pets.original
                    and (self.pets.page != "Guide" or self.pets.library.selected)):
                self.pets.library.selected = None
                self.pets.switch("Guide")
            self.refresh_pet_energy()
            self.pet_status()
            self.fit_window()
            return
        trivia = self.bot == "trivia"
        self.last_reward.hide()
        self.progress.setVisible(trivia)
        self.garden.setVisible(self.bot == "gardening")
        self.debug_button.setVisible(self.bot == "gardening")
        self.mock_log.setVisible(self.bot == "gardening")
        self.auto_row.setVisible(self.bot == "gardening")
        self.quit_row.setVisible(self.bot == "gardening" and self.schedule.enabled)
        self.hint.setVisible(not trivia)
        if not trivia:
            self.run_timer.show_total(0)
        if self.bot == "gardening":
            self.refresh_game()
            self.game_timer.start()
        elif self.bot == "questing":
            self.hint.setText("Follow the Quest Helper arrow.")
        self.hint.setFixedHeight(20)
        self.action.setText("Start Questing" if self.bot == "questing" else f"Launch {name}")
        self.status_text("Ready")
        if self.bot == "gardening":
            self.show_missed_run()

        self.countdown.hide()
        if self.bot != "gardening":
            self.action.show()
        if trivia:
            self.refresh_history(preserve_run)
        self.fit_window()

    def refresh_game(self):
        if self.bot == "home" and not self.process and self.account.isHidden() and self.history.isHidden():
            tile = self.dashboard.rows["Questing"]
            state = self.observer.kind or detect_game().kind
            if state != tile.session:
                tile.session_changed(state)
            return
        if self.bot == "gardening" and not self.process and self.account.isHidden():
            state = self.observer.kind or detect_game().kind
            self.hint.setText(GARDEN_STATUS[state])
            if not self.garden.missed.isHidden():
                self.garden.missed.refresh_time()
            records = readings()
            if records != self.garden.records:
                self.garden.load(records)
                if records and self.scan_warning:
                    self.scan_warning = ""
                    self.description.setText(BOTS["Gardening"])
                    self.status_text("Ready")
            self.dashboard.refresh_garden(next(iter(records), None), self.schedule, bool(self.scan_warning), time.time())
            self.action.setVisible(bool(self.dashboard.garden_action))

    def show_missed_run(self):
        missed = self.garden.missed
        if self.schedule.reason == "expired":
            due = self.schedule.missed_at
            if due is None and self.garden.records:
                # Older launchers discarded the due time on expiry. Reconstruct
                # it only for display, never to schedule an overdue visit.
                previous = next_visit(self.garden.records[0])
                if previous and previous <= time.time():
                    due = previous
            missed.display(due)
            self.status_text("Action needed", "warning")
        elif not missed.isHidden():
            missed.hide()
            if self.current_status[0] == "Action needed":
                self.status_text("Ready")
        self.garden.resize_panel()

    def show_auto(self):
        plan = self.schedule
        self.auto_switch.setChecked(plan.enabled)
        self.quit_row.setVisible(self.bot == "gardening" and plan.enabled)
        self.quit_switch.setChecked(plan.quit_after_auto)
        messages = {
            "off": "Off", "armed": "On · Keep launcher open", "running": "Running",
            "needs_scan": "Paused · Run once for a fresh scan",
            "paused": "Paused · Check Activity and run manually",
            "storage": "Couldn’t save schedule", "expired": "Paused until a fresh scan",
            "locked": "Waiting for Windows to unlock", "active": "Waiting for 1 minute idle",
            "focus": "Waiting for Windows to finish switching windows",
            "busy": "Waiting for launcher", "multiple": "Waiting for one game window",
            "unknown": "Waiting for game detection",
            "wizard": "Open your wizard’s Character book (C) to confirm the garden",
        }
        self.auto_note.setText("Can’t save diagnostics" if plan.log_failed
                               else messages[plan.blocker or plan.reason])
        if plan.due and not self.auto_timer.isActive():
            self.auto_timer.start()
        elif not plan.due:
            self.auto_timer.stop()
        if self.bot == "gardening":
            self.show_missed_run()
        elif self.bot == "home":
            self.refresh_overview(reuse=True)

    def toggle_auto(self, enabled):
        records = readings() if enabled and not self.garden.scan_missed else []
        self.schedule.set_plan(enabled, records[0] if records else None)
        self.show_auto()

    def toggle_garden_quit(self, enabled):
        self.schedule.set_quit_after_auto(enabled)
        self.show_auto()

    def check_auto(self):
        if self.play_all.active:
            return
        plan = self.schedule
        now = time.time()
        if not plan.due:
            return
        if now < plan.due:
            plan.pending(now)
            return
        if now - plan.due > 900:
            plan.set_plan(True, reason="expired")
            self.show_auto()
            return
        records = readings()
        reading = records[0] if records else None
        if not reading or reading.observed_at != plan.observed or next_visit(reading) != plan.due:
            plan.set_plan(True, reading)
            self.show_auto()
            return
        busy = (self.process or self.pets.library.worker or self.closing or self.reloading or self.overlay.active
                or self.observer.patrols.enabled
                or not self.account.isHidden() or not self.debug.isHidden()
                or QApplication.activeModalWidget() is not None)
        blocker = "busy" if busy else desktop_blocker()
        if not blocker:
            state = detect_game().kind
            if state in ("multiple", "unknown"):
                blocker = state
            elif self.wizards and state == "client" and not self.wizards.confirmed:
                blocker = "wizard"
        if blocker:
            if blocker != plan.blocker:
                plan.blocker = blocker
                plan.record("auto.wait", reason=blocker)
                self.show_auto()
            return
        self.select("Gardening")
        self.toggle_run(automatic=True)

    def refresh_history(self, preserve_run=False):
        self.reset_timer.stop()
        try:
            self.recent = launcher_recent()
        except Exception:
            # Storage/provider errors must never expose account data in Activity.
            self.recent = Recent()
            self.log.add(Event("warning", "Couldn’t load local quiz progress", "quiz.storage"))
        recent = self.recent
        count = len(recent.completed)
        self.run_timer.label = "Reward run time" if recent.full else "Total run time"
        self.last_reward.setVisible(bool(recent.last_reward_seconds and not recent.full))
        self.last_reward.setText(f"Last reward run  {format_run_time(recent.last_reward_seconds)}")
        if not preserve_run or count:
            self.run_timer.show_total(recent.elapsed_seconds)
        if recent.full or not preserve_run:
            self.progress.reset(recent.total, count, recent.next_change if recent.full else None)
        self.action.setVisible(not recent.full)
        self.countdown.setVisible(recent.full)
        self.action.setText("Resume Trivia" if count and not recent.full else "Run Trivia")
        if recent.full:
            self.status_text("Completed")
            self.description.setText("Daily quizzes complete. The next reset time is an estimate.")
        else:
            self.description.setText(BOTS["Trivia"])
        if recent.next_change is not None:
            self.reset_timer.start()
            if recent.full:
                self.show_remaining(max(0, math.ceil(recent.next_change - time.time())))

    def update_reset(self):
        if self.process or self.bot != "trivia" or self.recent.next_change is None:
            return
        remaining = math.ceil(self.recent.next_change - time.time())
        if remaining <= 0:
            self.status_text("Ready")
            self.refresh_history()
            self.fit_window()
        elif self.recent.full:
            self.show_remaining(remaining)

    def show_remaining(self, remaining):
        hours, seconds = divmod(remaining, 3600)
        minutes, seconds = divmod(seconds, 60)
        self.countdown.setText(f"Est. reset in  {hours:02}:{minutes:02}:{seconds:02}")

    def status_text(self, text, color="success"):
        self.current_status = text, color
        self.status.setText(f'<span style="color:{self.colors[color]}">●</span> &nbsp;{text}')

    def toggle_log(self):
        self.set_log(self.log.isHidden())

    def set_log(self, visible):
        self.log.setVisible(visible)
        self.activity.setIcon(QIcon(pixmap("up" if visible else "down", self.colors["muted"], 15)))
        self.activity.setAccessibleName("Hide activity" if visible else "Show activity")
        self.fit_window()

    def enable_desktop(self):
        from src.desktop import Desktop
        self.desktop = Desktop(self)
        self.escape.setEnabled(False)
        # Continue the page background under the transparent native title bar.
        self.shell.layout().addWidget(self.desktop, 0, 0, 2, 1)
        self.desktop.stackUnder(self.bar)
        self.bar.menu.hide()
        self.pets.library.busy.connect(self.desktop.bridge.publish)
        self.fit_window()

    def _size_shell(self, width, height, gutter=0):
        pad = self.SHADOW_MARGIN
        if self.overlay.active:
            area = self.overlay.area
            self.setFixedSize(area.size())
            self.move(area.topLeft())
            self.overlay.shade.setGeometry(self.rect())
            self.shell.resize(QSize(width, height).boundedTo(area.size()))
            self.overlay.place_panel()
        else:
            left = max(pad, gutter)
            self.setFixedSize(left + width + pad, height + 2 * pad)
            self.shell.setGeometry(left, pad, width, height)
        self.shadow_surface.setGeometry(self.shell.geometry())
        # Qt's effect parameters are in device pixels.
        self.shadow.setBlurRadius(13 * self.devicePixelRatioF())
        self.shadow.setOffset(0, 3 * self.devicePixelRatioF())

    def fit_window(self):
        # The scrollable settings form shares the current shell, including
        # the compact native fallback when the desktop renderer is unavailable.
        if not self.account.isHidden() and not self.desktop:
            return
        if self.desktop and self.desktop.sync():
            area = self.screen().availableGeometry()
            space = 2 * self.SHADOW_MARGIN
            previous_size = self.size()
            self._size_shell(min(640, area.width() - space), min(560, area.height() - space))
            if self.size() != previous_size and self.isVisible() and not self.overlay.active:
                self.move(max(area.left(), min(self.x(), area.right() - self.width() + 1)),
                          max(area.top(), min(self.y(), area.bottom() - self.height() + 1)))
            return
        if not self.bot_panel.isHidden():
            self.bot_panel.layout().activate()
            self.bot_panel.updateGeometry()
        self.home.layout().activate()
        self.home.updateGeometry()
        self.shell.layout().activate()
        width = 466 if self.debug.isHidden() else min(820, self.screen().availableGeometry().width()-2*self.SHADOW_MARGIN)
        if self.pinned and self.log.isHidden() and self.confirm.isHidden():
            width = min(400, max(344, self.screen().availableGeometry().width() // 4))
        # Keep the translucent native surface stable throughout the slide.
        # Only the drawer moves inside this transparent strip.
        gutter = 0 if self.pinned or self.desktop else self.sidebar.WIDTH
        height = self.shell.sizeHint().height()
        self._size_shell(width, height, gutter)
        if not self.sidebar.isHidden():
            self.place_sidebar()
        if self.isVisible() and not self.overlay.active:
            area = self.screen().availableGeometry()
            if self.geometry().right() > area.right():
                self.move(area.right() - self.width() + 1, self.y())
            if self.geometry().bottom() > area.bottom():
                self.move(self.x(), max(area.top(), area.bottom() - self.height()))

    def pin_monitor(self, enabled):
        """Keep progress visible without taking keyboard focus from the target app."""
        if self.pinned == enabled:
            return
        area = self.screen().availableGeometry()
        if enabled:
            self.saved_position = self.pos()
        self.pinned = enabled
        flags = Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        self.setWindowFlag(flags, enabled)
        self.setAttribute(Qt.WA_ShowWithoutActivating, enabled)
        self.fit_window()
        if enabled:
            self.move(area.right() - self.width() - 11 + self.SHADOW_MARGIN, area.top() + 12 - self.SHADOW_MARGIN)
        else:
            self.move(self.saved_position)
        if enabled:
            self.show()

    def show_trivia_prompt(self):
        """Use an interactive surface only when the user needs a button."""
        self.game_monitor.hide()
        self.pin_monitor(True)

    def resume_trivia_monitor(self):
        if self.pinned:
            self.pin_monitor(False)
            self.hide()
            if self.game_monitor.timer.isActive():
                self.game_monitor.show()

    def run_wizard(self):
        if self.wizards:
            profiles = self.wizards.profiles
            return profiles.entries.get(profiles.active)

    def toggle_run(self, *, automatic=False, start_game=False, review_request=None, creation_request=None,
                   quest_options=None, custom_only=False, stream=False, navigation_runs=None, learned=False):
        if self.bot in ("pets", "gear") or not self.debug.isHidden() or not self.history.isHidden():
            return
        if start_game != (self.bot == "home"):
            return
        if start_game and (self.process or self.pets.library.worker or self.play_all.active or self.closing
                           or self.reloading or automatic or detect_game().kind not in ("closed", "launcher")):
            self.refresh_game()
            return
        if self.process:
            if not automatic:
                self.stop()
            return
        if self.bot in ("gardening", "questing") and self.wizards:
            reason = self.wizards.blocker if automatic or quest_options else self.wizards.run_blocker
            if self.bot == "questing" and navigation_runs is not None and quest_options:
                from src.launcher_commands import navigation_identity_blocker
                reason = navigation_identity_blocker(self.wizards, quest_options[0])
            if reason:
                self.hint.setText(reason)
                return
        self.early_run = False
        self.reward_unavailable = False
        if self.bot == "trivia":
            self.refresh_history()
            self.early_run = self.recent.full
            if self.early_run and self.play_all.stage == "trivia":
                return
            if self.early_run:
                self.countdown.hide()
                self.progress.reset(self.recent.total)
                self.run_timer.label = "Total run time"
                self.run_timer.show_total(0)
            self.reset_timer.stop()
            self.last_reward.hide()
        self.scan_warning = ""
        self.garden_menu_warning = ""
        self.garden_review = None
        self.run_problem = None
        if self.bot == "gardening":
            can_start = self.schedule.begin(automatic)
            self.show_auto()
            if not can_start:
                self.schedule.end("Storage unavailable", None)
                self.show_auto()
                return
            game_state = detect_game().kind
            self.schedule.record("game.detect", state=game_state)
        self.lock(True)
        if self.repairs:
            self.repairs.started()
        self.repair_safe = False
        self.action.show()
        self.action.setText("Stop   F8")
        self.log.start_run()
        self.game_timer.stop()
        label = "Wizard101" if start_game else self.bot.title()
        self.log.add(Event("info", f"Starting {label}", "run.start",
                           detail="Scheduled check" if automatic else "Manual launch"))
        if self.bot == "trivia":
            self.description.setText("Starting Chrome…")
            self.run_timer.start()
        elif self.bot == "gardening":
            self.description.setText("Checking plants and tending your garden…")
            self.garden.show_index(0)
        visible = self.game_monitor.present(
            label if start_game else self.bot, self.colors, self.screen(),
            run_timer=self.run_timer if self.bot == "trivia" else None, stream=stream or quest_options is not None,
            wizard=self.run_wizard() if self.bot in ("questing", "gardening") else None)
        self.hide()
        if not visible:
            self.log.add(Event("warning", "Status panel hidden to keep screenshots clear", "monitor.hidden"))
        self.output = Queue()
        self.garden_exit_session = None
        self.garden_exit_allowed = False
        self.exited_at = None
        self.eof = False
        try:
            command = bot_command("start" if start_game else self.bot)
            if (self.bot in ("gardening", "questing") and not automatic and not quest_options
                    and self.wizards and self.wizards.run_target):
                command.extend(["--run-wizard", self.wizards.run_target])
            if quest_options or custom_only:
                command.append("--custom-only")
            if quest_options:
                profile, pid, enter, steps = quest_options
                command.extend(["--quest-profile", profile, "--quest-pid", str(pid)])
                if enter:
                    command.append("--enter-new")
                if steps:
                    command.extend(["--steps", str(steps)])
                if navigation_runs is not None:
                    command.extend(["--navigation-runs", str(navigation_runs)])
                    if learned:
                        command.append("--learned-navigation")
            if self.early_run:
                command.append("--retry-completed")
            # An unattended retry must never enable manual-only Quick Sell or Elder modes.
            queued = self.bot == "gardening" and self.play_all.stage == "gardening"
            if automatic or queued or (self.bot == "gardening" and self.repairs and self.repairs.phase == "Retrying"):
                command.append("--garden-auto")
                if (queued or (automatic and self.schedule.quit_after_auto)) and game_state == "closed":
                    self.garden_exit_allowed = True
                    command.append("--garden-quit")
            self.process = start_process(command, self.output,
                                         trivia_started=self.run_timer.started)
            self.review_after_start = review_request if start_game else None
            self.creation_after_start = creation_request if start_game else None
            self.observer.wake()
        except OSError as exc:
            self.log.add(Event("error", "Couldn’t start Python", "process.start",
                               detail=f"System error {exc.errno}"))
            self.finish("Launch failed", "error", detail=f"Couldn’t start Python (system error {exc.errno}).")
            return
        self.status_text("Running")
        self.monitor.start()

    def lock(self, busy):
        if busy:
            self.observer.patrols.configure(False)
            self.overlay.leave()
        self.history_button.setVisible(self.bot == "trivia" and not busy)
        self.debug_button.setVisible(not busy and self.bot == "gardening")
        self.mock_log.setVisible(not busy and self.bot == "gardening")
        if busy:
            self.reset_sidebar()
        for widget in (self.back, self.bar.menu, self.bar.settings, self.auto_switch, self.quit_switch):
            widget.setDisabled(busy)
        restyle(self.action, "busy", busy)
        if sys.platform == "win32":
            if busy:
                self.hotkey.start()
            else:
                self.hotkey.stop()

    def trivia_event(self, event):
        self.progress.consume(event)
        self.game_monitor.meters.refresh()
        if event.code == "reward.unavailable":
            self.reward_unavailable = True
        if self.stopping:
            return
        if event.code in ("login.focus_wait", "login.restore_wait"):
            self.waiting_on_chrome = True
            self.status_text("Waiting for Chrome", "warning")
            message = (event.title if event.code == "login.restore_wait"
                       else "Bring the Chrome trivia tab to the front.")
            self.description.setText(message)
            self.game_monitor.set_step(message, "warning")
            if not self.game_monitor.timer.isActive():
                self.show_trivia_prompt()
            QApplication.alert(self)
        elif event.code in ("login.focus_back", "login.finish", "login.verified",
                             "reward.returned", "quiz.open"):
            self.reward_request = None
            self.waiting_on_chrome = False
            self.confirm.hide()
            self.hint.hide()
            self.resume_trivia_monitor()
            self.status_text("Running")
            self.description.setText(event.title)
            self.fit_window()
        elif event.code.startswith("login.check_"):
            self.description.setText("Verifying sign-in…")
            self.hint.setText(event.title)
            self.hint.setFixedHeight(38)
            self.hint.show()
            self.fit_window()
        elif event.code in ("browser.open", "browser.loaded", "login.form", "login.submitted",
                             "quiz.resume", "reward.start", "reward.first", "reward.second"):
            self.description.setText(event.title)
        elif event.code == "quiz.question":
            self.description.setText("Answering questions in Chrome.")
            self.game_monitor.set_step("Answering in Chrome")

    def poll(self):
        for _ in range(80):
            try:
                line = self.output.get_nowait()
            except Empty:
                break
            if line is None:
                self.eof = True
                break
            if line.startswith(QUEST_VISION):
                if self.bot == "questing" and not self.stopping:
                    self.vision.receive(line[len(QUEST_VISION):])
                continue
            if line.startswith(QUEST_BOOK):
                if self.bot in ("questing", "gardening") and self.wizards:
                    self.wizards.quest_book(line[len(QUEST_BOOK):])
                continue
            if line == "[W101:PRE_ACTION_FAILURE]":
                self.repair_safe = True
            elif line in (LOGIN_PROMPT, CAPTCHA_PROMPT):
                if not self.stopping:
                    self.ask_login(captcha=line == CAPTCHA_PROMPT)
            elif line.startswith(SAVE_EXIT_PROMPT + " "):
                pid = line[len(SAVE_EXIT_PROMPT) + 1:]
                if (self.garden_exit_allowed and self.bot == "gardening" and not self.stopping
                        and pid.isascii() and pid.isdecimal() and len(pid) <= 10 and 0 < int(pid) < 2**32):
                    self.garden_exit_session = GameSession("client", int(pid))
                self.garden_exit_allowed = False
            elif line.startswith(REWARD_PROMPT + " "):
                request = line[len(REWARD_PROMPT) + 1:]
                if (self.bot == "trivia" and not self.stopping
                        and request.isascii() and request.isdecimal() and len(request) <= 4):
                    self.ask_reward(request)
            elif line:
                event = parse_event(line)
                if self.bot == "gardening":
                    self.schedule.step(event, line)
                if event:
                    self.log.add(event)
                    if (event.code == "game.character" and self.wizards
                            and self.wizards.profiles.requires_identity):
                        # The worker verified this selection before clicking Play.
                        # The passive poll may have missed the brief banner.
                        self.wizards.entering(detect_game())
                    # Later framework errors often repeat a failure without its
                    # cause. Keep the specific, sanitized Activity event.
                    if event.level in ("error", "warning"):
                        generic = event.code in ("bot.error", "garden.care_failed", "garden.harvest_failed")
                        if (not self.run_problem or self.run_problem.code == "bot.error"
                                or (not generic and (event.level == "error" or self.run_problem.level == "warning"))):
                            self.run_problem = event
                    elif event.level in ("info", "success"):
                        self.run_problem = None
                    if self.game_monitor.timer.isActive() and not self.stopping:
                        step = self.run_problem or event
                        message = step.title
                        if step.detail and step.level in ("error", "warning"):
                            message += "\n" + step.detail
                        self.game_monitor.set_step(message, step.level)
                    if self.bot == "trivia":
                        self.trivia_event(event)
                    elif self.bot == "gardening" and event.code == "garden.menu_unconfirmed":
                        self.garden_menu_warning = event.detail
                    elif self.bot == "gardening" and event.code == "garden.replanted":
                        # The same planting steps end manual diagnostics, but a
                        # full cycle continues through the normal saved scan.
                        self.garden_review = None
                    elif self.bot == "gardening" and event.code in (
                            "garden.seed_review", "garden.elder_review", "garden.seed_sale",
                            "garden.elder_walk", "garden.elder_pass", "garden.inspection", "garden.first_seed",
                            "garden.plant_all"):
                        self.garden_review = event
                    elif self.bot == "gardening" and event.code.startswith("garden.scan"):
                        self.scan_warning = event.title if event.level == "warning" else ""
                        self.description.setText(event.title)
                        if event.code == "garden.scan.saved":
                            self.garden.load(readings())
                        elif self.scan_warning:
                            self.garden.scan_missed = True
                            self.garden.tick()
        code = self.process.poll()
        if code is None:
            if (self.schedule.run and (self.schedule.automatic or self.play_all.stage == "gardening") and not self.stopping
                    and time.monotonic() - self.schedule.started > 1200):
                self.schedule.record("run.timeout")
                self.stop()
            return
        # Chrome or the game can inherit the output handle, delaying EOF.
        self.exited_at = self.exited_at or time.monotonic()
        if not self.eof and time.monotonic() - self.exited_at < 0.5:
            return
        self.monitor.stop()
        self.process.stdin.close()
        self.process = None
        self.observer.wake()
        if self.stopping:
            self.finish("Stopped", "warning")
        elif code:
            problem = self.run_problem
            reason = ("\n".join(filter(None, (problem.title, problem.detail))) if problem else
                      f"The bot exited with code {code}. Check Activity and the local bot log.")
            self.finish(f"Failed (exit {code})", "error", detail=reason)
        elif self.bot == "gardening" and self.garden_review:
            review = self.garden_review
            status = {"garden.seed_review": "Review seeds", "garden.elder_review": "Elder check passed",
                      "garden.seed_sale": "Harvest paused", "garden.elder_walk": review.title,
                      "garden.elder_pass": review.title, "garden.inspection": review.title,
                      "garden.first_seed": review.title, "garden.plant_all": review.title}[review.code]
            color = "warning" if review.code == "garden.seed_sale" else review.level
            detail = review.detail
            if review.code == "garden.plant_all" and self.scan_warning:
                color, detail = "warning", self.scan_warning
            self.finish(status, color, detail=detail)
            if not self.garden_menu_warning:
                self.description.setText(detail)
        else:
            self.finish("Completed")

    def reveal(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def ask_login(self, captcha=False):
        if captcha:
            self.waiting_on_chrome = True
            self.status_text("CAPTCHA", "warning")
            self.hint.setText("Complete the CAPTCHA in Chrome. Leave the tab in front for the next Log in click.")
            self.log.add(Event("warning", "Waiting for you to complete the CAPTCHA", "login.captcha_prompt"))
        else:
            self.status_text("Sign in", "warning")
            self.hint.setText("Check your account in Chrome. Click “I’m signed in” here, then "
                              "focus the trivia tab within 5 seconds.")
            self.confirm.setText("I’m signed in")
            self.log.add(Event("warning", "Waiting for you to sign in", "login.prompt"))
        self.hint.setFixedHeight(38)
        self.hint.show()
        self.confirm.setVisible(not captcha)
        if captcha:
            self.description.setText("Waiting for human verification.")
            self.game_monitor.set_step("Complete the CAPTCHA in Chrome. Keep that tab in front.", "warning")
            if not self.game_monitor.timer.isActive():
                self.show_trivia_prompt()
            QApplication.alert(self)
        else:
            self.show_trivia_prompt()
        self.fit_window()

    def ask_reward(self, request):
        self.reward_request = request
        self.status_text("Check reward", "warning")
        self.description.setText("Waiting for reward confirmation in Chrome.")
        self.hint.setText("Complete any CAPTCHA in Chrome. If you received the reward "
                          "and the launcher is still waiting, click Reward collected.")
        self.hint.setFixedHeight(54)
        self.hint.show()
        self.confirm.setText("Reward collected")
        self.confirm.show()
        self.log.add(Event("warning", "Check your reward in Chrome", "reward.prompt",
                           detail="Waiting for the result screen or your confirmation."))
        self.show_trivia_prompt()
        self.fit_window()
        QApplication.alert(self)

    def send(self, command):
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except OSError:
            self.log.add(Event("error", "Lost contact with the bot", "process.pipe"))
            self.set_log(True)

    def ready(self):
        self.confirm.hide()
        self.resume_trivia_monitor()
        if self.reward_request is not None:
            self.send(f"COLLECTED {self.reward_request}")
            self.reward_request = None
            self.hint.hide()
            self.status_text("Running")
            self.description.setText("Saving quiz progress…")
            self.fit_window()
            return
        self.status_text("Running")
        self.hint.setText("Focus the Chrome trivia tab.")
        self.send("READY")

    def watch_stop_key(self):
        if ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000:
            self.stop()

    def stop(self):
        self.vision.dismiss()
        if self.play_all.active:
            self.play_all.cancelled = True
            if self.play_all.stage == "energy":
                self.play_all.abort("Stopped before training.")
                return
        if isinstance(self.process, (ExitWorker, DeletionWorker, CreationWorker)):
            self.process.requestInterruption()
            return
        if self.pets.library.worker:
            self.pets.library.cancel()
            return
        if self.process and not self.stopping:
            self.stopping = True
            self.confirm.hide()
            self.action.setDisabled(True)
            self.status_text("Stopping", "warning")
            if self.game_monitor.timer.isActive():
                self.game_monitor.set_step("Stopping…", "warning")
            self.send("STOP")

    def finish(self, status, color="success", *, detail=""):
        self.vision.dismiss()
        review, self.review_after_start = self.review_after_start, None
        creation, self.creation_after_start = self.creation_after_start, None
        if (color == "error" and status != "Stopped" and not self.stopping and self.schedule.folder
                and self.bot in ("questing", "gardening", "home")):
            path = capture_failure(self.schedule.folder.parent, self.bot,
                                   self.run_problem.code if self.run_problem else "failed")
            if path:
                self.log.add(Event("info", "Saved local game screenshot", "run.capture", detail=path.name))
        if self.bot == "questing" and self.schedule.folder:
            outcome = "Stopped" if status == "Stopped" else "Failed" if color == "error" else "Done"
            summary = "Quest destination reached" if outcome == "Done" else "Follow quest arrow"
            if outcome == "Failed":
                summary += " · " + (self.run_problem.title if self.run_problem else status)
            record_task(self.schedule.folder.parent, "Questing", "Questing", outcome, summary)
        if self.desktop:
            self.desktop.bridge.history = None
            self.desktop.bridge.timeline = None
        show_result = self.game_monitor.timer.isActive() and status != "Stopped" and not self.closing
        if not show_result:
            self.game_monitor.dismiss()
        session = fresh = None
        if self.schedule.run:
            records = readings() if not self.scan_warning else []
            fresh = records and records[0].observed_at >= self.schedule.wall_start
            self.schedule.end(status, records[0] if records else None)
            self.show_auto()
            session, self.garden_exit_session = self.garden_exit_session, None
            if (session and self.schedule.automatic and self.schedule.quit_after_auto
                    and status == "Completed" and color == "success" and self.schedule.reason == "armed"
                    and not (self.closing or self.stopping or self.garden_menu_warning or self.scan_warning)):
                self._start_save_exit("gardening", session)
                return
        if self.run_timer.started is not None:
            self.run_timer.advance()
            self.run_timer.show_total(self.run_timer.elapsed)
        if self.closing:
            self.close()
            return
        self.stopping = False
        self.waiting_on_chrome = False
        self.reward_request = None
        self.confirm.hide()
        self.pin_monitor(False)
        self.lock(False)
        self.action.setEnabled(True)
        self.select(self.bot.title(), preserve_run=not self.early_run)
        summary = "Run failed" if status.startswith("Failed") else status
        if self.reward_unavailable and color == "success":
            summary, color = "No reward available", "warning"
        if self.scan_warning and color == "success":
            summary, color = "No plant reading", "warning"
            detail = self.scan_warning
            if not self.garden.records:
                self.garden.empty.setText("No plant details saved yet. The next run will check again.")
                self.fit_window()
        if self.bot == "gardening" and self.garden_menu_warning and color != "error" and status != "Stopped":
            color = "warning"
            detail = " ".join(filter(None, (detail, self.garden_menu_warning)))
        self.status_text(summary, color)
        bot = "Wizard101" if self.bot == "home" else self.bot.title()
        if self.bot == "home":
            outcome = "Stopped" if status == "Stopped" else "Failed" if color == "error" else "Done"
            if color == "success":
                summary = "Checking character selection" if review else "Choose your wizard"
            if self.schedule.folder:
                record_task(self.schedule.folder.parent, "Home", "Start W101", outcome, summary)
        elif self.repairs:
            from src.launcher_repair import safe_events
            issue = self.run_problem.title if self.run_problem else summary
            outcome = "warning" if status == "Stopped" or self.garden_review else color
            self.repairs.finished(self.bot, outcome, issue, events=safe_events(self.log.history),
                                  safe=not self.play_all.active and self.repair_safe and not self.early_run and status == "Failed (exit 1)",
                                  automatic=self.bot == "gardening" and getattr(self.schedule, "automatic", False))
        if self.companion:
            self.companion.notify(f"{bot} · {summary}")
        report = f"{status} · {detail}" if status.startswith("Failed") else detail
        self.log.add(Event(color, f"{bot} · {summary}", "run.end", detail=report))
        self.log.recording = False
        self.log.copy.setEnabled(True)
        if self.play_all.stage == "gardening":
            ok = status == "Completed" and color == "success" and fresh and not self.garden_review
            if self.play_all.garden_done(ok, session):
                return
        elif self.play_all.stage == "trivia":
            self.play_all.end("" if color == "success" else "Play All stopped at Trivia.")
        if creation and self.bot == "home" and status == "Completed" and color == "success":
            self.game_monitor.dismiss()
            self._start_creation(creation, detect_game())
            return
        if review and self.bot == "home" and status == "Completed" and color == "success":
            self.game_monitor.dismiss()
            self._start_review(review, detect_game(), selection_only=True)
            return
        if show_result:
            self.game_monitor.show_run_result(bot, summary, detail, color)
        if self.bot == "home" and color == "success":
            # Leave focus on character selection so the user can play immediately.
            self.showMinimized()
            return
        self.reveal()
        if detail and color in ("error", "warning"):
            self.description.setText(detail)

    def closeEvent(self, event):
        if self.play_all.stage == "energy":
            self.play_all.end()
        if self.process or self.pets.library.worker:
            event.ignore()
            self.closing = True
            self.stop()
        elif not self.pets.can_discard():
            self.closing = False
            self.observer.wake()
            event.ignore()
        else:
            self.game_monitor.dismiss()
            if self.reloading:
                position = self.overlay.position if self.overlay.active else self.pos()
                args = [str(ROOT / "launcher.py"), "--reload", self.bot.title(),
                        str(position.x()), str(position.y())]
                if self.repairs and self.repairs.handoff:
                    args.append("--repair=" + self.repairs.handoff)
                if self.overlay.active:
                    handle, pid = self.overlay.game
                    args.extend(["--overlay", str(handle), str(pid), str(int(self.overlay.minimized))])
                    if self.bot == "pets":
                        goal = self.pets.original
                        name = goal.name if goal in self.pets.builds else ""
                        args.extend(["--pet-tab", self.pets.page, f"--goal={name}"])
                launched, pid = QProcess.startDetached(sys.executable, args, str(ROOT))
                if not launched:
                    event.ignore()
                    self.status_text("Reload failed", "error")
                    return
                if self.overlay.active and self.overlay.timer.isActive():
                    ctypes.windll.user32.AllowSetForegroundWindow(pid)
            self.overlay.leave()
            self.overlay.stop()
            self.observer.stop()
            self.widget_preview.dismiss()
            self.debug.reset()
            self.account.reset()
            event.accept()


def main():
    # On reload the old window may still exist. The lock below serializes
    # the handoff even when the new Python process starts immediately.
    reload_args = sys.argv[2:] if sys.argv[1:2] == ["--reload"] else []
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    # Reload can inherit a bot's active key. The launcher lock is always shared.
    os.environ.pop(PROFILE_ENV, None)
    folder = local_folder()
    folder.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(folder / "launcher.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(5000 if reload_args else 0):
        if not reload_args:
            from src.launcher_commands import request
            try:
                request({"task": "show"})
            except (RuntimeError, OSError, ValueError):
                pass
        return
    profiles = Profiles()
    profiles.bind()
    folder = local_folder()
    schedule = GardenAuto(folder)
    if "--enable-garden-auto" in sys.argv:
        records = readings()
        schedule.set_plan(True, records[0] if records else None)
    elif schedule.due:
        records = readings()
        schedule.refresh_mature_visit(records[0] if records else None)
    window = Launcher(schedule, profiles)
    from src.launcher_repair import Repairs
    token = reload_args.pop(3)[9:] if len(reload_args) > 3 and reload_args[3].startswith("--repair=") else ""
    window.repairs = Repairs(window, account_folder(), token)
    window.bind_gear_repairs()
    app.aboutToQuit.connect(window.companion.stop)
    if "--native" not in sys.argv:
        try:
            window.enable_desktop()
            window.observer.start(folder.parent)
            app.aboutToQuit.connect(window.observer.stop)
        except (ImportError, OSError):
            schedule.record("launcher.native", reason="React bundle or Qt WebEngine unavailable")
    if reload_args:
        window.restore_reload(reload_args)
    if sys.platform == "win32":
        from src.launcher_commands import Commands
        try:
            window.commands = Commands(window)
        except OSError:
            schedule.record("launcher.commands_unavailable")
    window.show()
    window.overlay.start()
    schedule.record("launcher.open", pid=os.getpid(), state=schedule.reason, overlay=window.overlay.active,
                    due=local_time(schedule.due) if schedule.due else None,
                    timer_active=window.auto_timer.isActive())
    result = app.exec()
    window.schedule.record("launcher.close", state=window.schedule.reason)
    lock.unlock()
    sys.exit(result)


if __name__ == "__main__":
    main()
