"""Guarded movement to a verified talk prompt on an already tracked talk objective."""
from contextlib import contextmanager
import json
import zipfile

import cv2

from src.wizard_profiles import data_folder
from src.automation import questing_automation as quest
from src.navigation.ground import load_model
from src.navigation.passage import RouteLost
from src.utils import quest_reader as read
from src.utils.logger import logger


class Trial:
    """Expose only movement to the route under test after identity verification."""

    def __init__(self, game, caption):
        self.game = game
        self.caption = caption
        self.wait = game.wait
        self.clock = game.clock
        self.prompt = None
        self.check_transition = False
        self.commands = []
        self.reported = None
        self.samples = []
        self.decisions = []
        self.inputs = []
        self.distance = None
        self.current = None
        self.next_sample = 0

    def capture(self):
        if self.current is None or self.index is not None:
            return
        # Downsample only validated game pixels. Keep the bottom HUD masked.
        # The trial deadline bounds the recording. Never evict the start.
        try:
            view = cv2.resize(self.current, (1720, 720), interpolation=cv2.INTER_AREA)
            view[600:] = 0
            ok, pixels = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if ok:
                self.index = len(self.samples)
                self.samples.append((round(self.stamp, 3), self.distance, self.command, pixels.tobytes()))
                self.next_sample = self.stamp+.2
        except cv2.error:
            pass

    def decision(self, frame, sample):
        if frame is self.current:
            self.capture()
            if self.index is not None:
                # The depth preview completes asynchronously on the same
                # sample object. Serialize after forward has been released.
                self.decisions.append((self.index, sample))

    def review(self, arrived):
        self.capture()
        if not self.samples:
            return
        try:
            folder = data_folder() / "navigation"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / ("arrival.zip" if arrived else "interrupted.zip")
            temp = path.with_suffix(".tmp")
            with zipfile.ZipFile(temp, "w") as archive:
                timeline = []
                for i, (stamp, distance, command, pixels) in enumerate(self.samples):
                    name = f"view-{i:03}.jpg"
                    archive.writestr(name, pixels)
                    timeline.append([name, stamp, distance, command])
                report = dict(arrived=arrived, views=timeline, commands=self.commands,
                              inputs=self.inputs, decisions=self.decisions)
                archive.writestr("run.json", json.dumps(report, default=int))
            temp.replace(path)
            logger.info("Navigation review saved views=%s decisions=%s", len(timeline), len(self.decisions))
        except (OSError, ValueError, zipfile.BadZipFile):
            logger.warning("Navigation review unavailable")

    def progress(self, distance):
        self.distance = distance
        if (self.reported is None or abs(self.reported-distance) >= 5 or
                (distance <= 10 and distance != self.reported)):
            self.reported = distance
            logger.info("Quest movement remaining=%s", distance)

    def frame(self):
        frame = self.game.frame()
        stamp = self.clock()
        if not (quest._can_exit(frame) or
                (read.prompt_open(frame) and quest._world(frame) and not quest.combat.choosing(frame))):
            logger.info("Navigation stopped outside unobstructed world view")
            raise RuntimeError("Quest navigation test interrupted")
        prompt = read.prompt_open(frame)
        if not read.same_caption(self.caption, read.caption(frame)):
            # The helper text moves when a talk prompt changes. Release
            # movement first. Only accept a settled frame of the same quest.
            if not self.check_transition and self.prompt is not None and prompt != self.prompt:
                self.check_transition = True
                raise RouteLost("Quest prompt changed during movement")
            expected = read.objective(self.caption) if self.check_transition else None
            current = read.caption(frame)
            if not expected or read.objective(current) != expected:
                logger.info("Navigation stopped on changed quest caption")
                raise RuntimeError("Quest navigation test interrupted")
            self.caption = current
        self.check_transition = False
        self.prompt = prompt
        # Only validated game frames. Keep review I/O outside the movement loop.
        if getattr(self.game, "session", None) is not None:
            # QuestGame returns an owned copy. Several planners can share
            # one classification while considering this exact observation.
            if getattr(self.game, 'owns_captures', False):
                frame.flags.writeable = False
            self.current, self.stamp, self.command = frame, stamp, len(self.commands)
            self.index = None
            if stamp >= self.next_sample:
                self.capture()
            quest.vision.refresh_ground(frame)
        return frame

    def hold(self, key, seconds):
        if key not in ("a", "d"):
            raise RuntimeError("Quest navigation test interrupted")
        self.commands.append((key, round(seconds, 3)))
        start = self.clock()
        try:
            self.game.hold(key, seconds)
        finally:
            self.inputs.append((key, start, self.clock()))

    @contextmanager
    def pressed(self, key):
        if key != "w":
            raise RuntimeError("Quest navigation test interrupted")
        self.commands.append(("w", round(self.clock(), 2)))
        with self.game.pressed(key):
            start = self.clock()
            try:
                yield
            finally:
                self.inputs.append((key, start, self.clock()))


def run_trials(game, runs):
    """One route. The launcher count limits consecutive stalls during detours."""
    game.allowed_keys = ("w", "a", "d")
    frame = game.frame()
    if not quest._can_exit(frame) and not read.prompt_open(frame):
        raise RuntimeError("Quest navigation test interrupted")
    caption = read.caption(frame)
    objective = read.objective(caption)
    if not (objective or "").startswith("talkto"):
        raise RuntimeError("Quest navigation needs talk objective")
    trial = Trial(game, caption)
    model = load_model()
    if model is None:
        raise RuntimeError("Quest depth unavailable")
    trial.ground_model = model
    trial.stall_limit = runs
    logger.info("Quest movement test")
    result = None
    try:
        with quest.vision.record_decisions(trial.decision):
            result = quest._follow_objective(trial, caption, objective, stand_off=3)
        if result != "arrived":
            raise RuntimeError("Quest navigation test interrupted")
    finally:
        logger.info("Navigation actions=%s", trial.commands)
        trial.review(result == "arrived")
    logger.info("Quest movement test finished")
