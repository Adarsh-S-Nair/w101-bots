"""Short guarded walking trials on an already tracked talk objective."""
from src.automation import questing_automation as quest
from src.navigation.ground import GroundRoute, load_model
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

    def frame(self):
        frame = self.game.frame()
        if not quest._can_exit(frame):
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
    """Do not start Questing, open the journal, change realm, talk, or cast."""
    game.allowed_keys = ("w", "a", "d")
    frame = game.frame()
    if not quest._can_exit(frame):
        raise RuntimeError("Quest navigation test interrupted")
    caption = read.caption(frame)
    if not (read.objective(caption) or "").startswith("talkto"):
        raise RuntimeError("Quest navigation needs talk objective")
    trial = Trial(game, caption)
    model = load_model()
    if model is None:
        raise RuntimeError("Quest depth unavailable")
    route = GroundRoute(model)
    closest = float('inf')
    for run in range(1, runs+1):
        frame = trial.frame()
        distance = read.distance(frame)
        heading = read.heading(frame)
        if distance is None or heading is None:
            raise RuntimeError("Quest navigation test interrupted")
        # Reserve 20 helper units and budget at most 1.25 seconds per leg.
        # A test can end early. It can never hand off to another objective.
        if distance <= 23:
            logger.info("Navigation stand-off distance=%s", distance)
            break
        closest = min(closest, distance)
        logger.info("Quest movement test")
        trial.commands.clear()
        route.crossing.reset()
        route.trace.clear()
        start = trial.clock()
        try:
            turn = route.steer(frame, start, heading)
            if (turn is None and not route.pivot and abs(heading) > route.heading_limit
                    and not route.observing):
                # Like ordinary Questing, inspect the destination from
                # rest. This consumes a trial and never holds forward.
                quest._inspect_heading(trial, route, heading)
                trial.frame()
                logger.info("Navigation trial %d/%d inspected bearing in place", run, runs)
                continue
            # Wait at rest through transient occlusion or a crossing
            # observation. Never carry a movement decision over a gap.
            while turn is None and not route.pivot and trial.clock()-start < 2.2:
                trial.wait(.12)
                frame = trial.frame()
                heading = read.heading(frame)
                if heading is None:
                    raise RuntimeError("Quest navigation test interrupted")
                turn = route.steer(frame, trial.clock(), heading)
                if turn is None and not route.pivot:
                    route.pivot = route.inspect_side(heading)
            if route.pivot:
                trial.hold("d" if route.pivot > 0 else "a", abs(route.pivot)/190)
                trial.wait(.15)
                trial.frame()
                logger.info("Navigation trial %d/%d inspected boundary in place", run, runs)
                route.samples.clear()
                continue
            if turn is None:
                raise RuntimeError("Quest navigation test interrupted")
            crossing = route.crossing.started is not None
            if crossing and route.crossing.approach:
                quest._rejoin_side(trial, route)
                logger.info("Navigation trial %d/%d returned to boundary", run, runs)
                continue
            if crossing:
                limit = min(route.crossing.started+1.25, trial.clock()+(distance-20)/16)
                logger.info("Quest clear crossing")
            else:
                limit = trial.clock() + min(1.15, (distance-20)/16)
            quest._walk(trial, caption, distance, limit, route=route)
            trial.wait(.10)
            final = trial.frame()
            end = read.distance(final)
            logger.info("Navigation trial %d/%d distance=%s -> %s", run, runs, distance, end)
            if crossing:
                scene = model(final)
                if not scene.at_side:
                    raise RuntimeError("Quest navigation test interrupted")
            ceiling = closest+20 if route.detour else distance+3
            if end is None or end > ceiling or not trial.commands:
                raise RuntimeError("Quest navigation test interrupted")
            if end <= 23:
                break
        finally:
            logger.info("Navigation trial %d actions=%s samples=%s",
                        run, trial.commands, list(route.trace))
    logger.info("Quest movement test finished")
