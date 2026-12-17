"""Compare a local kiosk screenshot with saved pet goals, without accessing the game."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

import cv2
import numpy as np

from src.pet_builds import builds_path, load_builds
from src.utils.local_ocr import OcrUnavailable
from src.utils.pet_reader import read_kiosk


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    try:
        frame = cv2.imdecode(np.fromfile(args.image, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            parser.error("Could not open the image.")
        pets = read_kiosk(frame)
        goals = load_builds(builds_path())
    except OcrUnavailable:
        parser.error("Local Tesseract OCR is unavailable.")
    except (OSError, ValueError, cv2.error) as error:
        parser.error(str(error))
    if not pets:
        parser.error("No complete supported kiosk panel found. Include the name, stats and all ten talent rows.")
    print(json.dumps([dict(asdict(p), comparisons=[p.compare(g) for g in goals]) for p in pets], indent=2))


if __name__ == "__main__":
    main()
