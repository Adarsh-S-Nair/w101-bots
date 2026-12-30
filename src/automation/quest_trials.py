"""Short guarded walking trials on an already tracked talk objective."""
from src.automation import questing_automation as quest
from src.navigation.quest_route import Route
from src.utils import combat_reader as combat, quest_reader as read
from src.utils.logger import logger


class Trial:
    """Expose only movement to the route under test after identity verification."""

    def __init__(self, game, caption):
        self.game = game
        self.caption = caption
        self.wait = game.wait
        self.clock = game.clock
        self.commands = []

    def frame(self):
        frame = self.game.frame()
        if (not quest._can_exit(frame) or combat.choosing(frame)
                or not read.same_caption(self.caption, read.caption(frame))):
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
    """Do not start Questing, open the journal, change realm, talk, or cast."""
    game.allowed_keys = ("w", "a", "d")
    frame = game.frame()
    if not quest._can_exit(frame):
        raise RuntimeError("Quest navigation test interrupted")
    caption = read.caption(frame)
    if not (read.objective(caption) or "").startswith("talkto"):
        raise RuntimeError("Quest navigation needs talk objective")
    trial = Trial(game, caption)
    route = Route()
    for run in range(1, runs+1):
        frame = trial.frame()
        distance = read.distance(frame)
        heading = read.heading(frame)
        if distance is None or heading is None:
            raise RuntimeError("Quest navigation test interrupted")
        # Reserve 20 helper units and budget at most 1.4 seconds per leg.
        # A test can end early. It can never hand off to another objective.
        if distance <= 23:
            logger.info("Navigation stand-off distance=%s", distance)
            break
        logger.info("Quest movement test")
        trial.commands.clear()
        start = trial.clock()
        limit = start + min(1.4, (distance-20)/16)
        try:
            turn = route.steer(frame, start, heading)
            side = read.flank(frame) if not route.strip and distance > 45 else None
            if side and combat.patrols(frame):
                trial.hold("d" if side > 0 else "a", min(.32, abs(side)/3800))
                route = Route()
            elif abs(heading) > quest.MOVING_TURN_LIMIT:
                trial.hold("d" if heading > 0 else "a", min(.45, .80*abs(heading)/150))
                route = Route()
            elif turn is None:
                curb = read.crossing(frame)
                if route.pivot:
                    trial.hold("d" if route.pivot > 0 else "a", abs(route.pivot)/150)
                elif curb and distance >= 45 and not route.strip:
                    quest._toward_curb(trial, frame, curb, limit)
                else:
                    raise RuntimeError("Quest navigation test interrupted")
            else:
                quest._walk(trial, caption, distance, limit, route=route)
            trial.wait(.10)
            end = read.distance(trial.frame())
            logger.info("Navigation trial %d/%d distance=%s -> %s", run, runs, distance, end)
            if end is None or end > distance+3 or not trial.commands:
                raise RuntimeError("Quest navigation test interrupted")
            if end <= 23:
                break
        finally:
            logger.info("Navigation trial %d actions=%s samples=%s",
                        run, trial.commands, list(route.trace))
    logger.info("Quest movement test finished")
