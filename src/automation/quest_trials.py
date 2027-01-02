"""Guarded movement to a verified talk prompt on an already tracked talk objective."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
from statistics import median
import zipfile
import zlib

import cv2
import numpy as np

from src.wizard_profiles import data_folder
from src.automation import questing_automation as quest
from src.navigation.ground import load_model
from src.navigation.horizon import BACK_SECONDS, BACK_SPEED
from src.navigation.passage import RouteLost
from src.utils import quest_reader as read
from src.utils.logger import logger


class _ZoneChange(Exception):
    """Unwind the movement context before inspecting a possible loading screen."""


class Trial:
    """Expose only movement to the route under test after identity verification."""

    def __init__(self, game, caption):
        self.game = game
        self.caption = caption
        self.wait = game.wait
        self.clock = game.clock
        self.prompt = None
        self.check_transition = False
        self.caption_lost_at = None
        self.next_caption_ocr = 0.
        self.expected_objective = None
        self.tracker_raised = None
        self.commands = []
        self.reported = None
        self.samples = []
        self.decisions = []
        self.inputs = []
        self.distance = None
        self.current = self.index = None
        self.next_sample = 0
        self.learned = False
        self.full_quest = False
        self.arrival_speaker = None
        self.hud_reading = None
        self.observations = []
        self.walk_start = None

    def record_step(self, votes, sample):
        self.capture()
        sample["view"] = self.index
        sample["votes"] = f"policy/{len(self.observations):04}.f32.z"
        self.observations.append((sample, zlib.compress(votes.astype("<f4", copy=False).tobytes(), 1)))

    def walking_time(self, start, end):
        """Signed W-equivalent seconds between camera exposures, including partial pulses."""
        if start is None:
            return 0.
        seconds = sum(max(0., min(end, b)-max(start, a)) for k, a, b in self.inputs if k == "w")
        seconds -= BACK_SPEED*sum(max(0., min(end, b)-max(start, a)) for k, a, b in self.inputs if k == "s")
        if self.walk_start is not None:
            seconds += max(0., end-max(start, self.walk_start))
        return seconds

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
                if self.learned:
                    sample["hud_reading"] = self.hud_reading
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
                if self.observations:
                    report["policy"] = []
                    for sample, blob in self.observations:
                        archive.writestr(sample["votes"], blob)
                        report["policy"].append(sample)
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

    def _recover_caption(self, frame, prompt, current, stamp):
        # The X glyph and helper do not necessarily move together. Accept
        # the original text in either slot, never the identity of the NPC.
        alternate = read.caption(frame, raised=not prompt)
        if read.same_caption(self.caption, alternate):
            self.tracker_raised = not prompt
            return
        if self.caption_lost_at is None:
            self.caption_lost_at = stamp
            self.next_caption_ocr = stamp + .24
            self.check_transition = True
            logger.info("Quest helper temporarily obscured, pausing movement")
        elapsed = stamp-self.caption_lost_at
        if stamp >= self.next_caption_ocr:
            self.next_caption_ocr = stamp + .25
            for raised, mask in ((prompt, current), (not prompt, alternate)):
                if self.expected_objective and read.objective(mask) == self.expected_objective:
                    self.tracker_raised = raised if raised != prompt else None
                    return
        if elapsed >= 2.:
            raise RuntimeError("Quest tracker could not confirm the original objective")
        raise RouteLost("Quest helper settling")

    def frame(self):
        frame = self.game.frame()
        stamp = self.clock()
        if not quest._can_exit(frame, allow_prompt=True):
            if self.full_quest and (read.dialogue_open(frame) or quest.combat.choosing(frame)):
                # Hand back to the normal quest loop with movement released.
                raise _ZoneChange
            if (self.current is not None and self.commands and not self.prompt
                    and frame.shape == self.current.shape
                    and quest.spellbook_scale(frame[1190:, 3160:]) is None
                    and not quest.combat.choosing(frame) and not read.dialogue_open(frame)
                    and not quest.combat.any_rank(self.current)):
                raise _ZoneChange
            logger.info("Navigation stopped outside unobstructed world view")
            raise RuntimeError("Quest navigation test interrupted")
        prompt = read.prompt_open(frame)
        current = read.caption(frame, raised=prompt)
        self.tracker_raised = None
        matches = read.same_caption(self.caption, current)
        if self.learned and not matches:
            self._recover_caption(frame, prompt, current, stamp)
        elif not matches:
            # The helper text moves when a talk prompt changes. Release
            # movement first. Only accept a settled frame of the same quest.
            if not self.check_transition and self.prompt is not None and prompt != self.prompt:
                self.check_transition = True
                raise RouteLost("Quest prompt changed during movement")
            expected = read.objective(self.caption) if self.check_transition else None
            if not expected or read.objective(current) != expected:
                logger.info("Navigation stopped on changed quest caption")
                raise RuntimeError("Quest navigation test interrupted")
            self.caption = current
        if self.caption_lost_at is not None:
            logger.info("Quest helper recovered after %.2fs", stamp-self.caption_lost_at)
            self.caption_lost_at = None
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
            # Arrow steering reports its own ground and patrol decisions.
            # Don't race it with an extra depth pass during movement.
            if not self.commands and not self.learned:
                quest.vision.refresh_ground(frame)
        return frame

    def wait_for_world(self):
        """Require two settled views of the same tracked quest after travel."""
        deadline = self.clock() + 20
        settled = 0
        while self.clock() < deadline:
            self.wait(.2)
            frame = self.game.frame()
            if quest.combat.choosing(frame) or read.dialogue_open(frame):
                break
            if not quest._world(frame):
                settled = 0
                continue
            if not quest._can_exit(frame, allow_prompt=self.learned):
                break
            if (read.same_caption(self.caption, read.caption(frame))
                    and read.heading(frame) is not None and read.distance(frame) is not None):
                settled += 1
                if settled == 2:
                    self.current = None
                    self.reported = self.distance = None
                    self.caption_lost_at = None
                    self.check_transition = False
                    logger.info("Navigation verified quest after zone change")
                    return
            else:
                settled = 0
        raise RuntimeError("Quest navigation test interrupted")

    def enter_gate(self, frame, angle):
        """Follow a fading, aligned arrow into a dark passage until HUD loss."""
        if (self.prompt or (angle is not None and abs(angle) > 36)
                or frame[1206:1239, 1665:1775, 1].max() >= 250 or quest.combat.any_rank(frame)):
            return False
        if angle is None:
            # At the threshold even the digits disappear. Only finish a
            # known approach through a single wide, dark tunnel opening.
            if self.distance is None or not 95 <= self.distance <= 125:
                return False
            dark = (frame[380:560].max(axis=2) < 45).mean(axis=0) > .8
            runs = cv2.connectedComponentsWithStats(dark[None, :].astype(np.uint8))[2][1:]
            openings = [x+w/2 for x, _, w, _, _ in runs if 350 <= w <= 1450]
            if len(openings) != 1 or abs(openings[0]-1720) > 640:
                return False
            angle = (openings[0]-1720)/20
        center = 1720 + round(angle*20)
        if (frame[380:560, center-160:center+160].max(axis=2) < 70).mean() < .80:
            return False
        if abs(angle) > 18:
            # Face the opening before walking and verify it again.
            self.hold("d" if angle > 0 else "a", abs(angle)/150)
            self.wait(.15)
            return True
        logger.info("Navigation approaching zone gate")
        end = self.clock() + 2.5
        with self.pressed("w"):
            if abs(angle) > 6:
                self.hold("d" if angle > 0 else "a", abs(angle)/150)
            while self.clock() < end:
                self.wait(.05)
                view = self.frame()
                heading = read.heading(view, dim=True)
                if self.prompt or quest.combat.any_rank(view) or (heading is not None and abs(heading) > 25):
                    return True
        raise RuntimeError("Quest route unverified")

    def hold(self, key, seconds):
        retreat = self.learned and key == "s" and seconds == BACK_SECONDS and self.walk_start is None
        if key not in ("a", "d") and not retreat:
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
            self.walk_start = start
            try:
                yield
            finally:
                self.walk_start = None
                self.inputs.append((key, start, self.clock()))


def _finish_straight(game, frame, speaker, objective):
    """Close the last gap after two matching talk reads, without using X."""
    title = read.prompt_title_ink(frame)
    # Limit the final hold to about one talk range on foot. Release on
    # the first missing arrow, before any slow OCR or confirmation wait.
    deadline = game.clock() + 1.2
    with ExitStack() as keys:
        walking = False
        while True:
            if (getattr(game, "tracker_raised", None) is False or not read.prompt_open(frame)
                    or read.prompt_title_ink(frame) != title):
                return False
            heading = read.heading(frame, dim=True)
            if heading is None:
                keys.close()
                walking = False
                game.wait(.08)
                frame = game.frame()
                if getattr(game, "tracker_raised", None) is False or read.talk_target(frame, objective) != speaker:
                    return False
                if read.heading(frame, dim=True) is None:
                    return True
                continue
            if game.clock() >= deadline or abs(heading) >= 90 or quest._exit_hazard(frame):
                raise RuntimeError("Quest final approach unverified")
            if not walking:
                keys.enter_context(game.pressed("w"))
                walking = True
            game.wait(.035)
            frame = game.frame()


def _follow_learned(game, objective):
    """The learned HUD controller chooses actions within the trial guards."""
    from src.navigation.learned import LearnedNavigator

    game.expected_objective = objective
    navigator = LearnedNavigator(hud=True)
    navigator.record_step = game.record_step
    logger.info("Quest movement policy=hud_live version=%s", navigator.model_id)
    start = last_valid = next_read = game.clock()
    progress_check = start + 3
    pending = reference = reading = None
    exposure = None
    distances = []
    stalls = 0
    candidate = None
    moving = False
    previous_turn = 0
    # One distance OCR job and one terrain job at most. Release W before
    # waiting for either worker on errors.
    with ThreadPoolExecutor(max_workers=2) as pool, ExitStack() as keys:
        while game.clock() < start + 240:
            stamp = game.clock()
            try:
                frame = game.frame()
            except RouteLost:
                keys.close()
                candidate = None
                moving = False
                previous_turn = 0
                if not game.check_transition:
                    raise
                game.wait(.08)
                continue
            # Nearby objects and NPCs share the same scroll. Keep W and the
            # raised tracker on unrelated titles, even across scroll swaps.
            speaker = None
            if (game.tracker_raised is None and read.prompt_open(frame)
                    and not read.unrelated_prompt(frame, objective)):
                keys.close()
                moving = False
                previous_turn = 0
                speaker = read.talk_target(frame, objective)
            if speaker:
                if speaker == candidate:
                    try:
                        finished = _finish_straight(game, frame, speaker, objective)
                    except RouteLost:
                        if not game.check_transition:
                            raise
                        finished = False
                    if finished:
                        game.arrival_speaker = speaker
                        logger.info("Navigation verified %s and cleared tracker arrow", speaker)
                        return "arrived"
                    candidate = None
                    continue
                candidate = speaker
                game.wait(.14)
                continue
            candidate = None
            if pending is not None and pending.done():
                distance = pending.result()
                pending = None
                if distance is not None:
                    reading = (exposure, distance)
                    game.progress(distance)
                    distances.append(distance)
                    if stamp >= progress_check and len(distances) >= 3:
                        # Avoid locking the best distance to one bad OCR read.
                        current = median(distances)
                        distances.clear()
                        stalls = stalls + 1 if reference is not None and current >= reference else 0
                        if stalls >= game.stall_limit:
                            raise RuntimeError("Quest learned navigation stalled")
                        # Returning to an already reached distance isn't progress.
                        reference = current if reference is None else min(reference, current)
                        progress_check = stamp + 3
            layout = {} if game.tracker_raised is None else {"raised": game.tracker_raised}
            if pending is None and stamp >= next_read:
                exposure = stamp
                pending = pool.submit(read.distance, frame, **layout)
                next_read = stamp + .75
            heading = read.heading(frame, dim=True, **layout)
            if heading is not None:
                game.hud_reading = reading
                navigator.walk_seconds = game.walking_time(navigator.last, stamp)
                forward, yaw = navigator.step(frame, stamp, heading, moving,
                                              previous_turn=previous_turn, reading=reading, vision_pool=pool)
                reading = None
            if heading is None or game.clock()-stamp > .4:
                keys.close()
                moving = False
                previous_turn = 0
                if game.clock()-last_valid > 3:
                    raise RuntimeError("Quest learned observation unavailable")
                game.wait(.08)
                continue
            last_valid = game.clock()
            if forward != moving:
                if forward:
                    keys.enter_context(game.pressed("w"))
                else:
                    keys.close()
                moving = forward
            if navigator.reverse:
                game.hold("s", BACK_SECONDS)
            elif yaw:
                game.hold("d" if yaw > 0 else "a", min(34.5, abs(yaw))/150)
            previous_turn = yaw
            game.wait(.05)
    raise RuntimeError("Quest learned navigation timed out")


def follow_talk(game, caption, objective):
    """Full questing owns dialogue and zone handoff. The planner can only move."""
    trial = Trial(game, caption)
    trial.learned = trial.full_quest = True
    trial.stall_limit = 8
    saved = game.allowed_keys
    game.allowed_keys = ("w", "a", "d", "s")
    arrived = False
    try:
        with quest.vision.record_decisions(trial.decision):
            try:
                arrived = _follow_learned(trial, objective) == "arrived"
            except _ZoneChange:
                return "loading"
    finally:
        game.allowed_keys = saved
        trial.review(arrived)
    # Movement has stopped. Revalidate the speaker and quest on a fresh
    # frame, then let the normal dialogue handler do its own final check.
    frame = game.frame()
    if (not arrived or not trial.arrival_speaker or not quest._can_exit(frame, allow_prompt=True)
            or read.objective(read.caption(frame)) != objective
            or read.talk_target(frame, objective) != trial.arrival_speaker):
        raise RuntimeError("Quest talk unverified")
    quest._talk(game, frame, objective, trial.arrival_speaker)
    return "talked"


def run_trials(game, runs, *, learned=False):
    """One route. The launcher count limits consecutive stalls during detours."""
    game.allowed_keys = ("w", "a", "d", "s") if learned else ("w", "a", "d")
    frame = game.frame()
    if not quest._can_exit(frame, allow_prompt=True):
        raise RuntimeError("Quest navigation test interrupted")
    caption = read.caption(frame)
    objective = read.objective(caption)
    if not (objective or "").startswith("talkto"):
        raise RuntimeError("Quest navigation needs talk objective")
    trial = Trial(game, caption)
    trial.learned = learned
    if not learned:
        model = load_model()
        if model is None:
            raise RuntimeError("Quest depth unavailable")
        trial.ground_model = model
    trial.stall_limit = runs
    logger.info("Quest movement test learned=%s", learned)
    result = None
    try:
        with quest.vision.record_decisions(trial.decision):
            for leg in range(2):
                try:
                    if learned:
                        result = _follow_learned(trial, objective)
                    else:
                        result = quest._follow_objective(trial, caption, objective, stand_off=3)
                    break
                except _ZoneChange:
                    if leg:
                        break
                    trial.wait_for_world()
        if result != "arrived":
            raise RuntimeError("Quest navigation test interrupted")
    finally:
        logger.info("Navigation actions=%s", trial.commands)
        trial.review(result == "arrived")
    logger.info("Quest movement test finished")
