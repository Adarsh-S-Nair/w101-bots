"""Test a screenshot offline without modifying the launcher's garden history."""
import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys

import cv2

from src.utils.garden_reader import OcrUnavailable, read_plant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path, help="Screenshot to read")
    args = parser.parse_args()
    frame = cv2.imread(str(args.image))
    try:
        result = read_plant(frame) if frame is not None else None
    except OcrUnavailable:
        parser.error("Tesseract and English language data are required")
    if result:
        result = replace(result, source="image", observed_at=args.image.stat().st_mtime)
    print(json.dumps(asdict(result) if result else None))
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
