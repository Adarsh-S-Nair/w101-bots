"""Shared passive game observation. Workers read pixels, Qt applies results."""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from src.utils.game_capture import observe_window
from src.utils.game_session import passive_client
from src.launcher_backpack import BackpackMonitor
from src.launcher_exit import ExitWorker
from src.launcher_creation import CreationWorker
from src.launcher_deletion import DeletionWorker


@dataclass
class Subscription:
    monitor: QObject
    available: Callable[[], bool]
    due: float = 0
    future: Optional[Future] = None
    discard: bool = False

    @property
    def active(self):
        return self.monitor.enabled and self.available()

    def reset(self, status="checking"):
        self.monitor.reset(status)
        if self.future is not None:
            # A running OCR call can't be cancelled. Keep its slot occupied
            # until it exits so repeated pauses can never queue work behind it.
            self.discard = True
            self.future.cancel()
        self.due = 0


def _read(sample, frame):
    stamp = int(time.time())
    return sample(frame), stamp


def _observe(previous):
    status, frame = observe_window()
    world = None
    if frame:
        # Reuse the energy reader's cached crop. A client alone might still
        # be loading or waiting at character selection.
        try:
            from src.utils.energy_reader import energy_patch, regions
            _, rect = next(regions(frame.width, frame.height))
            pixels = frame.capture(rect)
            if pixels is not None and energy_patch(pixels) is not None:
                world = (frame.session, time.monotonic())
        except Exception:
            pass  # A missing HUD must not interfere with other readers.
    elif status == "background" and previous and passive_client() == previous[0]:
        # Allow time to switch to the launcher without capturing background windows.
        world = previous
    return status, frame, world


class QuestHelper(QObject):
    """Transient HUD text only. Never infer the next quest from combat history."""
    changed = Signal()
    enabled = True

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.reading = None

    @property
    def objective(self):
        if self.reading and time.monotonic()-self.reading[3] < 30:
            return self.reading[2]

    def sample(self, frame):
        import cv2
        from src.utils import quest_reader as read
        if frame.height != 1440 or frame.width not in (3439, 3440):
            return None
        previous = self.reading
        # The interaction prompt moves the helper up by 251 pixels.
        for y in (1312, 1061):
            patch = frame.capture((frame.width//2-640, y, 1280, 37))
            if patch is None:
                return None
            mask = read.caption_mask(patch)
            if cv2.countNonZero(mask) < 100:
                continue
            # A one-digit progress change still counts as a new objective.
            if previous and previous[0] == frame.session and cv2.norm(previous[1], mask, cv2.NORM_INF) == 0:
                line = previous[2]
            else:
                line = read.display_objective(mask)
            if line and frame.current():
                return frame.session, mask, line, time.monotonic()
        return None

    def receive(self, result, stamp):
        previous = self.objective
        self.reading = result
        if previous != self.objective and self.window.desktop and self.window.bot == "questing":
            self.window.desktop.bridge.publish()
        return 1.

    def reset(self, status="checking"):
        # Allow the user to bring the launcher to the foreground.
        if status not in ("background", "checking"):
            self.reading = None

    def failed(self, error):
        self.reading = None
        return 3.


class PatrolMonitor(QObject):
    """Opt-in desktop preview. Only the observer worker reads game pixels."""
    changed = Signal()

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.enabled = self.painting = False
        self.percent = 75
        self.reader = None
        self.issue = ""

    def configure(self, enabled):
        if self.enabled != enabled:
            self.enabled = enabled
            self.reset()
            self.changed.emit()

    def set_radius(self, percent):
        if type(percent) is int and 50 <= percent <= 100 and self.percent != percent:
            self.percent = percent
            self.reset()
            self.changed.emit()

    def reset(self, status="checking"):
        self.reader = None
        if self.painting:
            self.window.vision.dismiss()
            self.painting = False
        if not self.enabled:
            self.issue = ""

    def sample(self, frame):
        if frame.height != 1440 or frame.width not in (3439, 3440):
            return None, None, "Use 3440 × 1440 with normal interface scale."
        from src.navigation.patrol_view import PatrolView
        from src.utils import combat_reader, quest_reader
        from src.utils.game_capture import capture_client
        from src.utils.garden_reentry import spellbook_scale

        if not frame.current():
            return None, None, ""
        # Direct client capture excludes the click-through overlay itself.
        now = time.monotonic()
        # Pack the strided BGR view once for all the OpenCV readers.
        image = capture_client(frame.window, (0, 0, frame.width, frame.height)).copy()
        if (not frame.current() or spellbook_scale(image[1190:, 3160:]) != 1
                or combat_reader.choosing(image) or quest_reader.journal_open(image)
                or quest_reader.dialogue_open(image)):
            return None, None, ""
        reader = self.reader or PatrolView(self.percent)
        sample = reader.measure(image, now)
        if not frame.current():
            return None, None, ""
        sample["client"] = [frame.window, frame.session.pid]
        return reader, sample, ""

    def receive(self, result, stamp):
        if not self.enabled:
            return .35
        reader, sample, self.issue = result
        if reader is not None and reader.percent != self.percent:
            return .01
        if sample is None:
            self.reset()
            return .35
        self.reader = reader
        self.painting = True
        self.window.vision.present(sample)
        return .01

    def failed(self, error):
        self.reset()
        self.issue = "Patrol view unavailable. Retrying…"
        return 1.


class GameObserver(QObject):
    finished = Signal(object)
    window_changed = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._probe)
        self.finished.connect(self._finish, Qt.QueuedConnection)
        self.pool = self.probe = self.identity = None
        self.world = None
        self.readers = []
        self.wizards = getattr(window, "wizards", None)
        if self.wizards:
            # Watch the patcher handoff without changing the user's profile.
            self.subscribe(self.wizards, lambda: not isinstance(window.process, (ExitWorker, DeletionWorker, CreationWorker)))
        self.bind_readers()
        window.debug.worker_changed.connect(self.wake)

    def bind_readers(self):
        # Retire the outgoing profile's in-flight samples. A late OCR result
        # must never get applied to the incoming pet library or wallet.
        for reader in self.readers:
            if reader.monitor is not self.wizards:
                reader.reset()
                reader.monitor.changed.disconnect(self.wake)
        self.readers = [r for r in self.readers if r.monitor is self.wizards]
        window = self.window
        lib = window.pets.library

        def identified():
            return not self.wizards or self.wizards.confirmed

        def idle():
            return identified() and not (lib.worker or window.process or window.debug.worker
                                         or window.widget_preview.isVisible())

        self.quest = QuestHelper(window)
        self.patrols = PatrolMonitor(window)
        self.subscribe(self.patrols, lambda: not (window.process or lib.worker or window.debug.worker
                                                  or window.play_all.active))
        # The live caption belongs to the visible client, even before
        # the Character book has identified the wizard. Never save it.
        if self.wizards:
            self.subscribe(self.quest, lambda: not (window.process or lib.worker or window.debug.worker))
        self.subscribe(window.energy, lambda: identified() and not isinstance(window.process, (ExitWorker, DeletionWorker, CreationWorker)))
        self.subscribe(lib.watch, lambda: idle() and not lib.error)
        self.subscribe(BackpackMonitor(window), idle)
        if hasattr(window, "gear"):
            self.subscribe(window.gear, idle)
        lib.busy.connect(self.wake)

    @property
    def world_session(self):
        if self.world and time.monotonic() - self.world[1] < 30:
            return self.world[0]
        return None

    @property
    def kind(self):
        if self.identity is None:
            return None
        status = self.identity[0]
        return "client" if status in ("background", "focused") else status

    def subscribe(self, monitor, available=lambda: True):
        """Register before start. Only sample(frame) runs off the Qt thread.

        receive(result, timestamp) and failed(error) return the next delay in
        seconds. reset(status) discards any cross-frame confirmation state.
        """
        self.readers.append(Subscription(monitor, available))
        monitor.changed.connect(self.wake)

    def start(self, folder):
        if self.pool is not None:
            return
        self.window.energy.start(folder)
        # One discovery and at most one job per feature. A slow OCR call
        # can neither block another reader nor accumulate a frame backlog.
        self.pool = ThreadPoolExecutor(max_workers=len(self.readers) + 1, thread_name_prefix="game-observer")
        self.wake()

    def stop(self):
        if self.pool is None:
            return
        self.timer.stop()
        pool, self.pool = self.pool, None
        self.probe = self.identity = None
        self.world = None
        for reader in self.readers:
            reader.reset()
            reader.future = None
        pool.shutdown(wait=False, cancel_futures=True)
        self.window.energy.stop()

    def _active(self):
        return self.pool is not None and not (self.window.closing or self.window.reloading
                                              or self.window.overlay.active)

    def resample_energy(self):
        """Discard samples captured while the garden worker was still spending energy."""
        for reader in self.readers:
            if reader.monitor is self.window.energy:
                reader.reset()
        self.wake()

    def wake(self):
        self.timer.stop()
        if self.pool is None:
            return
        deadlines = []
        for reader in self.readers:
            if not self._active() or not reader.active:
                reader.reset()
            elif reader.future is None:
                deadlines.append(reader.due)
        if not any(r.active for r in self.readers):
            self.identity = None
            self.world = None
        if deadlines and self.probe is None:
            self.timer.start(max(0, round(1000 * (min(deadlines) - time.monotonic()))))

    def _ready(self):
        # Coalesce nearby deadlines so subscribers share a window and cache.
        cutoff = time.monotonic() + .04
        return [r for r in self.readers if r.active and r.future is None and r.due <= cutoff]

    def _probe(self):
        if not self._active() or self.probe is not None:
            return
        if not self._ready():
            self.wake()
            return
        self.probe = self.pool.submit(_observe, self.world if self.world_session else None)
        self.probe.add_done_callback(self._notify)

    def _notify(self, future):
        # Runs on a worker. The Qt receiver may have gone away during exit.
        try:
            self.finished.emit(future)
        except RuntimeError:
            pass

    def _dispatch(self, future):
        try:
            status, frame, self.world = future.result()
        except Exception:
            status, frame, self.world = "unknown", None, None
        identity = (status, frame.session.pid, frame.window, frame.area) if frame else (status,)
        if frame and self.wizards:
            self.wizards.focus(frame.session)
        if self.identity != identity:
            # Translating the same client does not change any client-relative
            # readings. Keep the current notice and avoid repeating OCR.
            moved = (frame and self.identity and self.identity[:3] == identity[:3]
                     and self.identity[3][2:] == frame.area[2:])
            self.identity = identity
            if frame and not moved:
                for reader in self.readers:
                    reader.reset()
            self.window_changed.emit(status)
        if frame is None:
            delay = 5 if status == "closed" else 2
            for reader in self.readers:
                if reader.monitor.enabled:
                    reader.reset(status)
                    retry = .25 if reader.monitor is self.patrols and status == "background" else delay
                    reader.due = time.monotonic() + retry
            return
        for reader in self._ready():
            reader.discard = False
            reader.future = self.pool.submit(_read, reader.monitor.sample, frame)
            reader.future.add_done_callback(self._notify)

    @Slot(object)
    def _finish(self, future):
        if self.pool is None:
            return
        if future is self.probe:
            self.probe = None
            if self._active() and any(r.active for r in self.readers):
                self._dispatch(future)
        else:
            reader = next((r for r in self.readers if r.future is future), None)
            if reader is None:
                return
            reader.future = None
            if not reader.discard and self._active() and reader.active:
                try:
                    delay = reader.monitor.receive(*future.result())
                except Exception as exc:
                    delay = reader.monitor.failed(exc)
                reader.due = time.monotonic() + delay
        self.wake()
