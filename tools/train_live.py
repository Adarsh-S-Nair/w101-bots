"""Learn trajectory utilities on procedurally generated training worlds only."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.navigation.hud import CLEARANCE_SIZE, CONTINUITY_SIZE, DRIVE_SIZE, LIVE, LIVE_SIZES, MotionHistory, progress_features, weights
from src.navigation.horizon import BACK, LIVE_WALK, LIVE_YAW
from tools.nav_sim.live import LAYOUTS, episode
from tools.nav_sim.recorded import textures


_bank = None


def init_worker(bank):
    global _bank
    _bank = bank


def simulate(job):
    return episode(job, bank=_bank)


def utility(row):
    reward = {"arrived": 15., "timeout": -4., "collision": -9., "encounter": -12.}[row.outcome]
    return (reward+4*row.progress-.18*row.elapsed-.32*row.street+.15*row.sidewalk
            -.18*row.switches-.42*row.away-.12*row.stationary-6*row.exposure)


def side_utility(row):
    """Score complete journeys. Standing still on a sidewalk earns no credit."""
    share = row.paved_distance/max(row.travel, 1e-6)
    return (utility(row)-.15*row.sidewalk-.65*row.street-1.2*row.entries
            +9*share*(row.outcome == "arrived"))


def pace_utility(row):
    """Compare successful journeys on elapsed time and interruptions."""
    if row.outcome != "arrived":
        return side_utility(row)-20
    return side_utility(row)-.45*row.elapsed-.65*row.stationary-.8*row.backsteps


def steady_utility(row):
    """Count sign changes even across intervening straight or idle frames."""
    if row.outcome != "arrived":
        return side_utility(row)-70
    return pace_utility(row)-1.35*row.switches-1.5*row.backsteps-1.2*row.away


def progress_utility(row):
    if row.outcome != "arrived":
        return side_utility(row)-90
    return pace_utility(row)-1.6*row.backsteps-1.8*row.away-.9*row.stationary


def decisive_utility(row):
    """Rank safe journeys by forward commitment, time and path quality."""
    if row.outcome != "arrived":
        return side_utility(row)-150
    return (pace_utility(row)-5*row.backsteps-3*row.away-1.7*row.stationary
            -1.1*row.switches-1.5*row.entries-.5*row.street)


def boundary_utility(row):
    """Prefer safe outer routes without rewarding any visual floor class."""
    if row.outcome != "arrived":
        return (-220 if row.outcome == "encounter" else -165) + 8*row.progress
    return (50 - 30*row.exposure - 4*row.entries - 2.5*row.street - .7*row.elapsed
            - 1.8*row.switches - 2.2*row.stationary - 4*row.away - 6*row.backsteps)


def continuity_utility(row):
    score = boundary_utility(row)
    if row.outcome != "arrived":
        return score
    return score - 3.*row.stops - 2.5*row.stationary


def drive_utility(row):
    """Charge off-W time, including pivots, and alternating steering on completed routes."""
    if row.outcome != "arrived":
        return 3*boundary_utility(row)
    return (boundary_utility(row) - 9*row.stops - 11*row.stationary
            - 5*row.switches - 7*row.backsteps - 3*row.away - 2*row.elapsed)


def street_utility(row):
    """Reward sustained travel on the physical outer strip even if visually hidden."""
    if row.outcome != "arrived":
        return drive_utility(row)
    share = row.paved_distance/max(row.travel, 1e-6)
    return drive_utility(row) + 70*share - 6*row.entries


def drive_clip(job):
    """Cache one exact set of base trajectory scores per training archive."""
    from tools.replay_policy import policy_steps
    path, base = job
    rows = []
    for _, sample, _, scores, planner in policy_steps(path, base):
        if sample["reset"]:
            motion = MotionHistory()
        heading = sample["heading"]-planner.lead
        features = motion.update(sample["running"], sample["previous"], heading)
        turn = np.clip(LIVE_YAW/34.5, -1., 1.)
        loss = (2.8*(~LIVE_WALK) + .45*abs(turn) + 1.2*(turn*sample["previous"] < 0)
                + .8*progress_features(heading, 0.)[:, 3] + 2*(np.arange(len(turn)) == BACK))
        rows.append((scores, features, loss))
    return tuple(np.stack(values).astype(np.float32) for values in zip(*rows))


def drive_loss(clip, candidates):
    """Batch fixed-view comparisons. Penalize overriding strong base preferences."""
    scores, features, loss = clip
    loss = loss + 1.5*(scores.max(1, keepdims=True)-scores)**2
    rows = np.arange(len(scores))
    result = []
    for block in np.array_split(candidates, max(1, (len(candidates)+63)//64)):
        offsets = block @ features.reshape(-1, 4).T
        actions = (scores-offsets.reshape(-1, *scores.shape)).argmax(2)
        result.extend(loss[rows, actions].mean(1))
    return np.array(result)


def progress_clip(job):
    """Cache the frozen planner's scores and motion features once per archive."""
    from tools.replay_policy import policy_steps
    path, base = job
    rows = []
    for _, sample, _, scores, planner in policy_steps(path, base):
        features = progress_features(sample["heading"]-planner.lead, planner.recent_reverse)
        # Reward progress over both retreating and repeatedly turning in place.
        loss = (features[:, 0] + features[:, 1] + (~LIVE_WALK)*.8
                + .25*features[:, 3] + .4*(sample["previous"]*LIVE_YAW < 0))
        rows.append((scores, features, loss))
    return tuple(map(np.stack, zip(*rows)))


def progress_loss(clip, params):
    scores, features, loss = clip
    actions = (scores-features @ params[23:27]).argmax(1)
    return loss[np.arange(len(actions)), actions].mean()


def replay_motion(job):
    """Measure command churn on fixed training observations, never infer arrival."""
    from tools.replay_policy import policy_steps

    archive, params = job
    total = 0.
    for i, sample, action, _, _ in policy_steps(archive, params):
        turn = LIVE_YAW[action]
        total += (min(1., abs(turn)/34.5) + 2*(turn*sample["previous"] < 0)
                  + 1.5*(not LIVE_WALK[action]) + (action == BACK))
    return total/(i+1)


def evaluate(pool, params, seed, runs, layouts):
    for name in layouts:
        rows = pool.map(simulate, [(seed+j, name, params) for j in range(runs)], chunksize=1)
        print(name, dict(Counter(r.outcome for r in rows)),
              "arrivals without entering street", sum(r.outcome == "arrived" and r.entries == 0 for r in rows),
              "time, street, sidewalk, switches, away, stationary, entries, sidewalk % of travel, backsteps, stops, W %",
              np.mean([[r.elapsed, r.street, r.sidewalk, r.switches, r.away, r.stationary,
                        r.entries, 100*r.paved_distance/max(r.travel, 1e-6), r.backsteps, r.stops,
                        100*r.forward_time/max(r.elapsed, 1e-6)]
                       for r in rows], axis=0).round(2), flush=True)


def train(pool, model, seed, runs, rounds, output, *, sides=False, joint=False,
          pace=False, steady=False, progress=False, decisive=False, boundary=False, passing=False,
          contact=None, continuity=False, drive=False, recordings=()):
    """Paired worlds within each generation. Fresh geometry across generations."""
    rng = np.random.default_rng(seed)
    start = np.r_[model, .70, .06, .035, .2, .25, .75, 1.8, 1.2] if len(model) == 15 else model.copy()
    if len(start) not in LIVE_SIZES:
        raise ValueError("Need terrain or live policy")
    spread = np.array([.45, .42, .22, .24, .62, .52, .65, .5, .16, .08,
                       .28, .10, .26, .22, .65, .12, .75, .7, .85, .85, .85, .9, .9])
    if len(model) in LIVE_SIZES:
        spread *= .55
    if len(model) > 23:
        spread = np.r_[spread, np.zeros(len(model)-23)]
    if drive:
        if len(model) not in (CONTINUITY_SIZE, DRIVE_SIZE) or not recordings:
            raise ValueError("Drive training requires a continuity checkpoint and replay archives")
        base = model[:CONTINUITY_SIZE]
        drive_clips = pool.map(drive_clip, [(p, base) for p in recordings])
        initial = model[CONTINUITY_SIZE:] if len(model) == DRIVE_SIZE else [1., .8, .5, .5]
        start = np.r_[base, initial]
        spread = np.zeros(len(start))
        spread[CONTINUITY_SIZE:] = .85
    elif continuity:
        if len(model) not in (CLEARANCE_SIZE, CONTINUITY_SIZE):
            raise ValueError("Stop training requires a clearance checkpoint")
        if len(model) == CLEARANCE_SIZE:
            start = np.r_[start, .3, 4.]
        spread = np.zeros(len(start))
        spread[-2:] = [.55, .45]
    elif contact is not None:
        if len(model) != 33 or contact.shape != (CLEARANCE_SIZE-34,) or not np.isfinite(contact).all():
            raise ValueError("Need a passing checkpoint and trained contact network")
        start = np.r_[start, 10., contact]
        spread = np.zeros(len(start))
        spread[33] = 1.
    elif passing:
        if len(model) not in (32, 33):
            raise ValueError("Passing training needs a boundary checkpoint")
        if len(model) == 32:
            start = np.r_[start, 5.]
        spread = np.zeros(len(start))
        spread[[5, 12, 16, 19, 21, 22, 27, 28, 30, 31, 32]] = [
            .45, .24, .6, .85, .65, .7, .65, .65, .7, .8, 1.1]
        if len(model) == 33:
            # Joint refinement on tight layouts. Reopen the wall response
            # and support filter after fitting moving-patrol exposure.
            spread *= .6
            spread[[0, 2, 29]] = [.45, .42, .75]
    elif boundary and len(model) == DRIVE_SIZE:
        # Retune geometric boundary response on unmarked streets. Keep the
        # entire motion head, wall network and surface penalties fixed.
        spread[:] = 0.
        spread[[29, 30]] = [.4, 1.3]
    elif boundary:
        if len(model) not in (29, 32):
            raise ValueError("Boundary training needs a decisive or boundary checkpoint")
        if len(model) == 29:
            start = np.r_[start, 2., 2., .85]
            # Search parallel passing independently of contact penalties.
            start[[4, 19, 21]] = [.2, .06, .32]
        # Do not reward sidewalk appearance. Keep street evidence as a
        # secondary feature, with randomized masking during training.
        start[13] = 1.
        spread = np.zeros(len(start))
        spread[[4, 5, 6, 12, 14, 16, 17, 19, 21, 27, 29, 30, 31]] = [
            .65, .55, .55, .28, .6, .45, .55, .85, .75, .55, 1., .95, .9]
    elif decisive:
        if len(model) not in (27, 29):
            raise ValueError("Decisive training needs a progress checkpoint")
        if len(model) == 27:
            # Search from a stronger retreat cost and lower camera-facing bias.
            start = np.r_[start, 6., .5]
            start[[19, 23, 26]] = [.18, 5., .055]
        spread = np.zeros(len(start))
        # Fit turning, visibility, proximity, retreat and goal-relative motion.
        spread[[4, 5, 6, 14, 19, 21, 23, 24, 25, 26, 27, 28]] = [
            .65, .8, .75, .65, 1., .65, .9, .8, .8, .8, 1., 1.]
        if len(model) == 29:
            # A second fit can trade off the motion costs against wall
            # clearance and peak passing risk on more obstructed routes.
            spread[[0, 2, 22]] = [.55, .32, .5]
    elif progress:
        if len(model) not in LIVE_SIZES:
            raise ValueError("Progress training needs a live checkpoint")
        if len(model) == 23:
            start = np.r_[start, .15, .6, .3, .1]
        spread = np.zeros(len(start))
        spread[23:27] = [1.15, 1.1, 1., 1.]
    elif steady:
        if len(model) not in LIVE_SIZES:
            raise ValueError("Steady training needs a live checkpoint")
        # Fit effort, reversals, progress response, turn memory and alignment.
        spread[:] = 0.
        spread[[4, 5, 6, 8, 9, 14, 16, 17]] = [1.55, 1.5, 1.55, .22, .15, 1.2, .65, .9]
    elif pace:
        if len(model) not in LIVE_SIZES:
            raise ValueError("Pace training needs a live checkpoint")
        # Only turn effort, non-forward motion, reversal, history and curvature.
        # Freeze perception, clearance, relative terrain and patrol costs.
        spread[:] = 0.
        spread[[4, 5, 6, 14, 17]] = [.8, 1.4, .75, .75, .8]
    elif joint:
        if len(model) not in LIVE_SIZES:
            raise ValueError("Joint training needs a live checkpoint")
        # Wall cost and decay, street and sidewalk traversal costs.
        spread[:] = 0.
        spread[[0, 2, 12, 13]] = [.72, .50, .47, .47]
    elif sides:
        if len(model) not in LIVE_SIZES:
            raise ValueError("Side training needs a live checkpoint")
        # Refit only the two traversal costs, with symmetric exploration.
        spread[:] = 0.
        spread[12:14] = .9
    mean = start.astype(float)
    mean[:8] = np.log(mean[:8])
    # The neural network after the cost vector contains signed, frozen weights.
    mean[10:34] = np.log(mean[10:34])

    mean[CLEARANCE_SIZE:] = np.log(mean[CLEARANCE_SIZE:])

    def decode(x):
        params = x.astype(np.float32)
        params[:8] = np.exp(x[:8])
        params[10:34] = np.exp(x[10:34])
        params[CLEARANCE_SIZE:] = np.exp(x[CLEARANCE_SIZE:])
        params[15] = min(params[15], 1.)
        return params

    score = side_utility if sides or joint else utility
    if steady or pace:
        score = steady_utility if steady else pace_utility
    if boundary or passing or contact is not None:
        score = boundary_utility
    if boundary and len(model) == DRIVE_SIZE:
        score = street_utility
    if continuity:
        score = continuity_utility
    if drive:
        score = drive_utility
    if decisive:
        score = decisive_utility
    if progress:
        score = progress_utility
        # Preserve swept clearance and lost progress when refitting the
        # four earlier features. Add their contribution once per candidate.
        frozen = model.copy()
        frozen[23:27] = 0.
        clips = pool.map(progress_clip, [(p, frozen) for p in recordings or ()])
    for k in range(rounds):
        population = np.vstack([mean, rng.normal(mean, spread, (7, len(mean)))])
        if drive:
            # Screen 1,024 settings per round. Keep the incumbent, four
            # replay finalists and three unfiltered exploratory candidates.
            draws = rng.normal(mean[-4:], spread[-4:], (1024, 4))
            costs = np.exp(draws).astype(np.float32)
            losses = np.mean([drive_loss(clip, costs) for clip in drive_clips], axis=0)
            population[1:5, -4:] = draws[np.argsort(losses)[:4]]
            print("replay best", losses.min(), "median", np.median(losses), flush=True)
        if drive:
            layouts = ("varied-boulevard", "varied-boulevard", "varied-facing", "varied-boulevard",
                       "varied-flank", "varied-boulevard", "varied-sweep", "varied-frontage")
        elif continuity:
            layouts = ("varied-sweep", "varied-frontage", "varied-training", "crowded",
                       "varied-flank", "varied-facing", "varied-sweep", "varied-avenue")
        elif contact is not None:
            layouts = ("varied-facing", "varied-frontage", "varied-training", "varied-facing",
                       "varied-flank", "varied-sweep", "crowded", "varied-training")
        elif passing and len(model) == 33:
            layouts = ("varied-frontage", "varied-sweep", "varied-training", "varied-flank",
                       "crowded", "varied-training", "varied-sweep", "varied-frontage")
        elif passing:
            layouts = ("varied-sweep", "varied-frontage", "varied-sweep", "crowded",
                       "varied-flank", "varied-training", "varied-sweep", "varied-avenue")
        elif boundary and len(model) == DRIVE_SIZE:
            layouts = ("boulevard-bare", "varied-facing", "boulevard-bare", "varied-boulevard",
                       "varied-sweep", "boulevard-bare", "varied-flank", "boulevard-bare")
        elif boundary:
            layouts = ("varied-flank", "varied-training", "varied-frontage", "varied-avenue",
                       "varied-flank", "crowded", "varied-training")
        elif decisive and len(model) == 29:
            layouts = ("training", "frontage", "training", "avenue", "training", "crowded")
        elif joint or pace or steady or progress or decisive:
            layouts = ("frontage", "avenue", "frontage", "training")
        else:
            layouts = ("avenue" if sides else "training",)
        jobs = [(seed+k*runs+j, layouts[j % len(layouts)], decode(p))
                for p in population for j in range(runs)]
        rows = pool.map(simulate, jobs, chunksize=1)
        scores = np.array(list(map(score, rows))).reshape(len(population), runs)
        if drive:
            costs = np.exp(population[:, -4:]).astype(np.float32)
            losses = np.mean([drive_loss(clip, costs) for clip in drive_clips], axis=0)
            scores -= 90*losses[:, None]
        if progress and clips:
            penalty = [[progress_loss(clip, decode(p)) for clip in clips] for p in population]
            scores -= 32*np.mean(penalty, axis=1, keepdims=True)
        if steady and recordings:
            # Each run gets equal weight regardless of recording length.
            clips = [(path, decode(p)) for p in population for path in recordings]
            motion = np.array(pool.map(replay_motion, clips, chunksize=1)).reshape(len(population), -1)
            scores -= 36*motion.mean(1, keepdims=True)
        elite = population[np.argsort(-scores.mean(1))[:3]]
        mean = .3*mean+.7*elite.mean(0)
        spread = np.maximum(elite.std(0), .81*spread)
        successes = np.array([r.outcome == "arrived" for r in rows]).reshape(scores.shape)
        print(k, successes.sum(1), scores.mean(1).round(2), decode(mean).round(3), flush=True)
        fitted = decode(mean)
        if continuity:
            # Shrink the update toward the previous checkpoint. A full step
            # raised wall contacts on validation, especially during intercepts.
            prior = model[-2:].astype(float) if len(model) == CONTINUITY_SIZE else np.array([0., 2.])
            fitted[-2:] = prior + .25*(fitted[-2:]-prior)
            print("release cost, contact exponent", fitted[-2:], flush=True)
        np.savez_compressed(output, params=fitted)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=11)
    parser.add_argument("--seed", type=int, default=6100000)
    parser.add_argument("--runs", type=int, default=36)
    parser.add_argument("--model", type=Path, default=LIVE)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sides", action="store_true", help="Refit terrain preferences on randomized avenues")
    mode.add_argument("--joint", action="store_true", help="Fit wall clearance and ground costs together")
    mode.add_argument("--pace", action="store_true", help="Fit motion costs with patrol and terrain weights frozen")
    mode.add_argument("--steady", action="store_true", help="Fit progress and motion costs against repeated reversals")
    mode.add_argument("--drive", action="store_true", help="Fit sustained forward motion and steering costs")
    mode.add_argument("--continuity", action="store_true", help="Fit release cost and wall confidence calibration")
    mode.add_argument("--contact", type=Path, help="Fit the cost of predicted forward contact")
    mode.add_argument("--passing", action="store_true", help="Fit continued motion risk near moving patrols")
    mode.add_argument("--boundary", action="store_true", help="Fit geometric edge and group passing costs")
    mode.add_argument("--decisive", action="store_true", help="Learn swept patrol clearance and forward commitment")
    mode.add_argument("--progress", action="store_true", help="Fit retreat history and projected progress costs")
    parser.add_argument("--recordings", nargs="+", type=Path,
                        help="Sample terrain noise and, with --steady or --progress, score recorded observations")
    parser.add_argument("--evaluate", nargs="+", choices=LAYOUTS+("training", "avenue", "frontage"))
    args = parser.parse_args()
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    if not args.evaluate and not args.output:
        parser.error("Training requires --output")
    bank = textures(args.recordings, args.seed) if args.recordings else None
    contact = None
    if args.contact:
        with np.load(args.contact, allow_pickle=False) as data:
            contact = data["params"]
    with Pool(args.workers, initializer=init_worker, initargs=(bank,)) as pool:
        model = weights(args.model)
        if args.evaluate:
            evaluate(pool, model, args.seed, args.runs, args.evaluate)
        else:
            train(pool, model, args.seed, args.runs, args.rounds, args.output,
                  sides=args.sides, joint=args.joint, pace=args.pace, steady=args.steady,
                  recordings=args.recordings, progress=args.progress, decisive=args.decisive,
                  boundary=args.boundary, passing=args.passing,
                  contact=contact, continuity=args.continuity, drive=args.drive)
