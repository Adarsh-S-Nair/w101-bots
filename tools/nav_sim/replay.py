"""Package actual sensor frames and ground truth for inspection without a server."""
from base64 import b64encode
from dataclasses import asdict
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from .camera import ENEMY
from .trial import DT, run
from .world import generate


PALETTE = np.array([[56, 58, 75], [139, 125, 109], [234, 200, 144], [63, 141, 118],
                    [19, 30, 45], [117, 222, 255], [255, 104, 92]], np.uint8)


def snapshot(ids):
    pixels = PALETTE[np.minimum(ids, ENEMY)]
    return b64encode(cv.imencode(".png", pixels[:, :, ::-1])[1]).decode("ascii")


def write(path, seed, modes, noise, *, layout="district"):
    world = generate(seed, layout)
    data = dict(world=asdict(world), modes={}, dt=DT, noise=noise)
    if world.district:
        from .atlas import paving
        rgb = paving(world, 1024)
        data["ground"] = b64encode(cv.imencode(".jpg", rgb[:, :, ::-1])[1]).decode("ascii")
    for mode in modes:
        frames = []

        def append(world, pos, yaw, now, ids, grid, target):
            local = None
            if grid is not None:
                local = grid.votes.argmax(axis=2)
                local[grid.samples < .65] = 4
            frames.append(dict(pos=pos, yaw=yaw, target=target, camera=snapshot(ids),
                               local=snapshot(local[::-1]) if local is not None else None,
                               ahead=[p.at(now+.55) for p in world.patrols],
                               patrols=[p.at(now) for p in world.patrols]))

        result = run(seed, memory=mode == "memory", noise=noise, record=append, layout=layout)
        data["modes"][mode] = dict(frames=frames, result=asdict(result))
    template = Path(__file__).with_name("replay.html").read_text(encoding="utf8")
    path.write_text(template.replace("/*DATA*/", json.dumps(data, allow_nan=False)), encoding="utf8")


def write_street(path, seed, layout, params, *, bank=None):
    """Compare two live-policy rollouts on the same marked and unmarked street."""
    from src.navigation.hud import model_id
    from src.navigation.horizon import BACK, LIVE_WALK, LIVE_YAW
    from .live import episode
    from .atlas import district_map
    from .streets import HELD_OUT, RESOLUTION, street

    if layout not in HELD_OUT:
        raise ValueError("Choose a held-out street family")
    world = street(seed, layout)
    ground = district_map(world, seed)
    ox, oy = world.origin
    height, width = np.array(world.tiles.shape)/RESOLUTION
    model = model_id(params)
    track = dict(goal=world.goal, extent=[ox, oy, width, height],
                 patrols=[dict(radius=p.radius) for p in world.patrols],
                 loops=list(dict.fromkeys(p.route for p in world.patrols)))
    data = dict(world=track, modes={}, model=model, seed=seed, layout=layout,
                ground=b64encode(cv.imencode(".jpg", ground[:, :, ::-1])[1]).decode("ascii"))
    for name in (layout, layout+"-bare"):
        frames = []

        def record(w, now, pos, yaw, ids, action, heading=None, contacts=(), votes=None):
            keys = "Finished" if votes is None else "Tracker hidden"
            terrain = None
            if votes is not None:
                observed = votes.argmax(axis=-1).astype(np.uint8)
                observed[~votes.any(axis=-1)] = 4
                terrain = snapshot(observed[50:150])
            if action is not None:
                turn = LIVE_YAW[action]
                keys = ("S" if action == BACK else "W" if LIVE_WALK[action] else "")
                keys += "A" if turn < 0 else "D" if turn > 0 else ""
            frames.append(dict(pos=pos, yaw=yaw, time=now, camera=snapshot(ids), keys=keys or "Wait",
                               heading=heading, contacts=contacts, terrain=terrain,
                               ahead=[p.at(now+.55) for p in w.patrols],
                               patrols=[p.at(now) for p in w.patrols]))

        r = episode((seed, name, params), bank=bank, record=record)
        data["modes"][name] = dict(frames=frames, result=dict(
            outcome=r.outcome, seconds=round(r.elapsed, 1), stops=r.stops, switches=r.switches, backsteps=r.backsteps,
            forward=round(100*r.forward_time/r.elapsed, 1),
            side=round(100*r.paved_distance/max(r.travel, 1e-6), 1)))
    template = Path(__file__).with_name("streets.html").read_text(encoding="utf8")
    path.write_text(template.replace("/*DATA*/", json.dumps(data, allow_nan=False)), encoding="utf8")


if __name__ == "__main__":
    import argparse
    from src.navigation.hud import LIVE, weights
    from .recorded import textures
    from .streets import HELD_OUT

    parser = argparse.ArgumentParser(description="Replay one street with and without surface markings.")
    parser.add_argument("--layout", choices=HELD_OUT, default="switchback")
    parser.add_argument("--seed", type=int, default=147810000)
    parser.add_argument("--model", type=Path, default=LIVE)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recordings", type=Path, nargs="+")
    args = parser.parse_args()
    bank = textures(args.recordings, args.seed) if args.recordings else None
    write_street(args.output, args.seed, args.layout, weights(args.model), bank=bank)
