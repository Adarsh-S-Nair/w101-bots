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
