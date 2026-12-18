"""Inspect a saved Wizard101 frame offline. Never send input or update the garden."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from src.utils.garden_harvest import inspect_plot, draw_preview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path, help="Full game screenshot")
    parser.add_argument("--plot-crop", action="store_true", help="Use a saved garden diagnostic crop")
    parser.add_argument("--output", type=Path, help="New PNG for the annotated preview")
    args = parser.parse_args()
    try:
        frame = cv2.imdecode(np.frombuffer(args.image.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error) as exc:
        parser.error(str(exc))
    if frame is None:
        parser.error("Unreadable game screenshot.")
    result = inspect_plot(frame, cropped=args.plot_crop)
    if args.output:
        if args.output.suffix.lower() != ".png":
            parser.error("Choose a PNG output path.")
        try:
            with args.output.open("xb") as handle:
                handle.write(cv2.imencode(".png", draw_preview(frame, result))[1].tobytes())
        except OSError as exc:
            parser.error(str(exc))
    result["bed_visible"] = bool(result.pop("bed"))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
