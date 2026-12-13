"""Scan a hovered Couch Potato, or test a saved screenshot without saving a reading."""
import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--image", help="Read an image file offline and print recognized fields")
    mode.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--hover", action="store_true", help="Read a visible tooltip for up to 30s")
    args = parser.parse_args()
    if not args.image and sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    if args.desktop:
        from src.launcher_control import DesktopControl
        DesktopControl().start()
    from src.utils.garden_reader import OcrUnavailable, read_plant
    from src.utils.garden_scan import scan_hover
    try:
        if args.image:
            import cv2
            frame = cv2.imread(args.image)
            result = read_plant(frame) if frame is not None else None
            if result:
                result = replace(result, source="image", observed_at=Path(args.image).stat().st_mtime)
            print(json.dumps(asdict(result) if result else None))
            return 0 if result else 1
        print("Garden scan waiting", flush=True)
        outcome = scan_hover()
    except OcrUnavailable:
        outcome = "ocr"
    except (OSError, KeyError):
        outcome = "storage"
    except Exception:
        outcome = "unreadable"
    print("Garden scan " + outcome, flush=True)
    return 0 if outcome == "saved" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(1)
