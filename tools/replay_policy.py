"""Inspect learned decisions on saved game cameras. No game input or route scoring."""
import argparse
from collections import Counter
import json
from pathlib import Path
import zipfile
import zlib

import cv2 as cv
import numpy as np

from src.navigation.learned import LearnedNavigator
from src.navigation.camera import FloorCamera
from src.navigation.hud import LIVE_SIZES, HudPlanner, weights
from src.navigation.horizon import BACK, BACK_SPEED, LIVE_WALK, LIVE_YAW
from src.navigation.temporal import CENTER
from tools.evaluate_policy import load_residual


def policy_steps(path, params=None, *, omit_patrols=False):
    """Keep recorded sensors, camera motion and executed keys fixed."""
    planner = None
    with zipfile.ZipFile(path) as archive:
        samples = json.loads(archive.read("run.json")).get("policy")
        if not samples:
            raise ValueError("No lossless policy inputs. Legacy JPEG replay is approximate.")
        for i, s in enumerate(samples):
            if s["reset"]:
                planner = HudPlanner(np.asarray(s["params"], np.float32) if params is None else params)
            if planner is None:
                raise ValueError("Missing initial policy state")
            raw = zlib.decompress(archive.read(s["votes"]))
            votes = np.frombuffer(raw, "<f4").reshape(180, 430, 4)
            planner.running = s["running"]
            action, _, scores = planner.observe(
                votes, FloorCamera(*s["camera"]), s["heading"], [] if omit_patrols else s["contacts"],
                s["now"], s["previous"], s["travel"], s["reading"])
            yield i, s, action, scores, planner


def verify(path):
    """Re-execute every recorded input, even if a visual report was skipped."""
    for i, s, action, scores, _ in policy_steps(path):
        if action != s["action"] or not np.allclose(scores, s["scores"], rtol=1e-6, atol=1e-6):
            raise ValueError(f"Policy mismatch at observation {i}, view {s['view']}")
    return i+1


def stop_report(path, params, penalties=(), *, trace=False):
    """Rescore releases on fixed observations. Changes can overlap across inputs."""
    from src.navigation.hud import CLEARANCE_SIZE, CONTINUITY_SIZE, DRIVE_SIZE

    if len(params) not in (CLEARANCE_SIZE, CONTINUITY_SIZE, DRIVE_SIZE):
        raise ValueError("Stop attribution needs a clearance model")
    scores, held, views = [], [], []
    for _, sample, _, values, _ in policy_steps(path, params):
        scores.append(values)
        held.append(sample["running"])
        views.append(sample["view"])
    scores = np.stack(scores)
    held = np.array(held)
    release = held[:, None] & ~LIVE_WALK
    chosen = scores.argmax(1)
    waits = (~LIVE_WALK[chosen]) & (LIVE_YAW[chosen] == 0) & (chosen != BACK)
    stopped = held & ~LIVE_WALK[chosen]
    report = dict(samples=len(chosen), releases=int(stopped.sum()), waits=int(waits.sum()),
                  pivots=int(((~LIVE_WALK[chosen]) & (LIVE_YAW[chosen] != 0)).sum()),
                  retreats=int((chosen == BACK).sum()))
    # Only the last-stage release cost changes. Reuse all trajectory scores.
    current = params[CLEARANCE_SIZE] if len(params) >= CONTINUITY_SIZE else 0.
    for cost in penalties:
        action = (scores+(current-cost)*release).argmax(1)
        report[f"releases_at_{cost:g}"] = int((held & ~LIVE_WALK[action]).sum())
    no_contact = params.copy()
    no_contact[33] = 0.
    alternatives = {}
    for name, model, omit in (("contact", no_contact, False), ("patrols", params, True)):
        actions = np.array([a for _, _, a, _, _ in policy_steps(path, model, omit_patrols=omit)])
        alternatives[name] = LIVE_WALK[actions]
        report[f"waits_to_forward_without_{name}"] = int((waits & LIVE_WALK[actions]).sum())
        report[f"releases_to_forward_without_{name}"] = int((stopped & LIVE_WALK[actions]).sum())
    if trace:
        for i in np.flatnonzero(waits | stopped):
            factors = [name for name, forward in alternatives.items() if forward[i]]
            kind = "wait" if waits[i] else "retreat" if chosen[i] == BACK else "pivot"
            reason = "would advance without " + " or ".join(factors) if factors else "no single cause identified"
            print("view", views[i], kind, reason)
    return report


def compare(path, params):
    """Measure action sensitivity and estimated ground on the *recorded* route only."""
    if len(params) not in LIVE_SIZES:
        raise ValueError("Comparison needs a live checkpoint")
    neutral = params.copy()
    neutral[12:14] = params[12:14].mean()
    report = Counter()
    last = None
    last_turn = 0.
    for actual, ablated in zip(policy_steps(path, params), policy_steps(path, neutral)):
        _, s, action, _, planner = actual
        report["observations"] += 1
        report["changed_from_recording"] += int(action != s["action"])
        report["affected_by_terrain_preference"] += int(action != ablated[2])
        if last is not None and not s["reset"]:
            dt = s["now"]-last
            report["recorded_seconds"] += dt
            report["recorded_no_travel_seconds"] += dt*(s["travel"] == 0)
            # The avatar occludes the feet. Use the last observations of
            # this position, counting stale/absent evidence as unknown.
            mem = planner.memory
            if s["now"]-mem.seen[CENTER, CENTER] <= 6.:
                road, path_vote = mem.floor[CENTER, CENTER]
                report["estimated_street_seconds"] += float(road)*dt
                report["estimated_sidewalk_seconds"] += float(path_vote)*dt
            else:
                report["unknown_ground_seconds"] += dt
        last = s["now"]
        if s["reset"]:
            last_turn = 0.
        turn = LIVE_YAW[action]
        report["turn_switches"] += int(turn*last_turn < 0)
        if turn:
            last_turn = turn
        report["opposes_recorded_turn"] += int(turn*s["previous"] < 0)
        report["straight_forward_choices"] += int(LIVE_WALK[action] and turn == 0)
        report["forward_choices"] += int(LIVE_WALK[action])
        report["retreat_choices"] += int(action == BACK)
    return {k: round(v, 2) for k, v in report.items()}


def replay(path, limit=None, *, residual=None, temporal=False, rollout=False, horizon=False, hud=False, trace=False):
    navigator = LearnedNavigator(residual=residual, temporal=temporal, rollout=rollout, horizon=horizon, hud=hud)
    counts = Counter()
    with zipfile.ZipFile(path) as archive:
        run = json.loads(archive.read("run.json"))
        decisions = dict(run["decisions"])
        retreats = [(a, b) for key, a, b in run["inputs"] if key == "s"]
        walks = [(a, b) for key, a, b in run["inputs"] if key == "w"]
        turns = [(a, min(34.5, 150*(b-a))*(-1 if key == "a" else 1))
                 for key, a, b in run["inputs"] if key in ("a", "d")]
        last_distance = last_read = None
        for i, (name, stamp, distance, _) in enumerate(run["views"]):
            # Trial captures mask the HUD. Recover only the relative goal
            # and actual input history. The next command is held out.
            heading = decisions.get(i, {}).get("goal")
            if heading is None:
                continue
            jpg = np.frombuffer(archive.read(name), np.uint8)
            frame = cv.resize(cv.imdecode(jpg, cv.IMREAD_COLOR), (3440, 1440))
            moving = any(a <= stamp <= b for a, b in walks)
            previous = 0
            if i:
                last = run["views"][i-1][1]
                previous = next((turn for at, turn in reversed(turns) if last <= at < stamp), 0)
            reading = None
            if hud and distance is not None:
                # Older archives store the last displayed distance on every view.
                if distance != last_distance or stamp-last_read >= .75:
                    reading = (run["views"][max(i-1, 0)][1], distance)
                    last_distance, last_read = distance, stamp
            if hud and "hud_reading" in decisions[i]:
                reading = decisions[i]["hud_reading"]
            if hud:
                start = navigator.last if navigator.last is not None else stamp
                forward_time = sum(max(0., min(b, stamp)-max(a, start)) for a, b in walks)
                back_time = sum(max(0., min(b, stamp)-max(a, start)) for a, b in retreats)
                navigator.walk_seconds = forward_time-BACK_SPEED*back_time
            advance, yaw = navigator.step(frame, stamp, heading, moving,
                                          previous_turn=previous, reading=reading)
            action = "back" if navigator.reverse else "move" if advance else "pivot" if yaw else "wait"
            if trace:
                ids = navigator.planner.ids if navigator.planner else None
                print(i, action, yaw, "track IDs", ids)
            counts["reversals"] += int(previous*yaw < 0)
            counts["walking_away"] += int(advance and abs(heading) > 90)
            counts[action] += 1
            counts["frames"] += 1
            counts["with_tracks"] += bool(navigator.patrols.tracks)
            if limit and counts["frames"] >= limit:
                break
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--limit", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--residual", type=load_residual)
    mode.add_argument("--temporal", action="store_true")
    mode.add_argument("--rollout", action="store_true")
    mode.add_argument("--horizon", action="store_true")
    mode.add_argument("--hud", action="store_true")
    mode.add_argument("--verify", action="store_true", help="Require recorded actions and scores to reproduce")
    mode.add_argument("--stops", type=Path, help="Attribute waits and sweep release costs on a fixed replay")
    mode.add_argument("--compare", type=Path, help="Compare a live model with equal street/sidewalk costs")
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    for path in args.archives:
        if args.stops:
            print(path.name, stop_report(path, weights(args.stops), (0., .25, .5, 1.), trace=args.trace))
            continue
        if args.compare:
            print(path.name, compare(path, weights(args.compare)))
            continue
        if args.verify:
            print(path.name, verify(path), "verified")
            continue
        print(path.name, replay(path, args.limit, residual=args.residual,
                                temporal=args.temporal, rollout=args.rollout, horizon=args.horizon, hud=args.hud,
                                trace=args.trace), flush=True)
