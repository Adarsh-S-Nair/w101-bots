"""Guarded movement to a verified talk prompt on an already tracked talk objective."""
from src.automation import questing_automation as quest
from src.navigation.ground import load_model
from src.utils import quest_reader as read
from src.utils.logger import logger


class Trial:
    """Expose only movement to the route under test after identity verification."""

    def __init__(self, game, caption):
        self.game = game
        self.caption = caption
        self.wait = game.wait
        self.clock = game.clock
        self.commands = []
        self.reported = None

    def progress(self, distance):
        if (self.reported is None or abs(self.reported-distance) >= 5 or
                (distance <= 10 and distance != self.reported)):
            self.reported = distance
            logger.info("Quest movement remaining=%s", distance)

    def frame(self):
        frame = self.game.frame()
        if not (quest._can_exit(frame) or
                (read.prompt_open(frame) and quest._world(frame) and not quest.combat.choosing(frame))):
            logger.info("Navigation stopped outside unobstructed world view")
            raise RuntimeError("Quest navigation test interrupted")
        if not read.same_caption(self.caption, read.caption(frame)):
            logger.info("Navigation stopped on changed quest caption")
            raise RuntimeError("Quest navigation test interrupted")
        return frame

    def hold(self, key, seconds):
        if key not in ("a", "d"):
            raise RuntimeError("Quest navigation test interrupted")
        self.commands.append((key, round(seconds, 3)))
        self.game.hold(key, seconds)

    def pressed(self, key):
        if key != "w":
            raise RuntimeError("Quest navigation test interrupted")
        self.commands.append(("w", round(self.clock(), 2)))
        return self.game.pressed(key)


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
    try:
        result = quest._follow_objective(trial, caption, objective, stand_off=3)
        if result != "arrived":
            raise RuntimeError("Quest navigation test interrupted")
    finally:
        logger.info("Navigation actions=%s", trial.commands)
    logger.info("Quest movement test finished")
