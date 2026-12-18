"""Launcher worker. Only --live uses desktop input. Send only the pet portrait crop."""
import argparse
from base64 import b64encode
from dataclasses import asdict
import json
import os
import sys
from threading import Event, Thread

from src.pet_builds import builds_path
from src.pet_collection import load_collection, portrait_path
from src.utils.garden_cursor import InputStop
from src.utils.local_ocr import OcrUnavailable
from src.utils.pet_menu import Unreadable
from src.utils.pet_scan import GameBook, import_images, portrait_png, scan_pages


def emit(**data):
    print(json.dumps(data), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--images", nargs="+")
    parser.add_argument("--launcher", action="store_true")
    travel = parser.add_mutually_exclusive_group()
    travel.add_argument("--dance", action="store_true", help="Navigate to the Dance Game only")
    travel.add_argument("--train", metavar="PET", help="Verify the Guide pet at level selection")
    parser.add_argument("--budget", help="Check a training allowance against live energy")
    paid = parser.add_mutually_exclusive_group()
    paid.add_argument("--skip-once", action="store_true", help="Click Skip Game once and stop before feeding")
    paid.add_argument("--batch", action="store_true", help="Skip and feed within the Guide allowance")
    travel.add_argument("--partner", metavar="SEARCH", help="Find a kiosk partner without hatching")
    args = parser.parse_args()
    if args.dance and not args.live:
        parser.error("--dance requires --live")
    if args.train is not None and not (args.live and args.launcher):
        parser.error("--train requires --live and --launcher")
    if args.budget and not args.train:
        parser.error("--budget requires --train")
    if (args.skip_once or args.batch) and not args.budget:
        parser.error("Paid training requires --train and --budget")
    if args.partner is not None and not (args.live and args.launcher):
        parser.error("--partner requires --live and --launcher")
    try:
        stopped = Event()
        stop_reason = ""
        if args.launcher:
            def listen():
                nonlocal stop_reason
                try:
                    stop_reason = ("Launcher requested a stop." if os.read(0, 1)
                                   else "Launcher connection closed.")
                except OSError:
                    stop_reason = "Couldn’t read the launcher stop signal."
                finally:
                    stopped.set()
            Thread(target=listen, daemon=True).start()

        def report(message):
            if stopped.is_set():
                raise RuntimeError("Scan stopped.")
            emit(progress=message)

        if args.partner is not None:
            import cv2
            from src.utils.partner_search import KioskGame, find_partner, saved_search
            cv2.setNumThreads(2)
            search = saved_search(builds_path(), json.loads(args.partner))
            game = KioskGame(stopped.is_set, report=report)
            result = find_partner(game, *search, report=report, trace=lambda **step: emit(search=step))
            emit(partners=result)
        elif args.train is not None:
            import cv2
            from src.energy import TrainingBudget
            from src.utils.pet_training import (TrainingGame, prepare_training, preview_batch, saved_target,
                                                skip_once, train_batch)
            cv2.setNumThreads(2)
            budget = TrainingBudget(**json.loads(args.budget)) if args.budget else None
            target = saved_target(builds_path().with_name("pet-collection.json"), json.loads(args.train))
            game = TrainingGame(stopped.is_set, report=report)
            pet = prepare_training(game, target, report, trace=lambda **step: emit(movement=step))
            def charged(before, cost):
                emit(skip=dict(before=before, cost=cost))

            def verified(current, snack):
                emit(reward=dict(xp=current.xp, trained=current.trained, snack=snack))

            if args.batch:
                emit(trainingSummary=train_batch(game, pet, budget, report, charged, verified))
            elif args.skip_once:
                skip_once(game, pet, budget, report, charged)
            elif budget:
                emit(trainingSummary=preview_batch(game, pet, budget))
        elif args.dance:
            import cv2
            from src.navigation import NavigationGame, navigate
            from src.navigation.pavilion import DANCE_GAME
            cv2.setNumThreads(2)
            game = NavigationGame(stopped.is_set, report=report)
            navigate(game, DANCE_GAME, report=report, trace=lambda **step: emit(movement=step))
        elif args.live:
            path = builds_path().with_name("pet-collection.json")
            known = {p.key: p for p in load_collection(path)} if args.launcher else {}
            book = GameBook(stopped.is_set, report=report)
            book.open_talents(report)
            for pet, menu in scan_pages(book, report, known=known.values()):
                data = dict(pet=asdict(pet))
                if args.launcher and (known.get(pet.key) != pet or not portrait_path(path, pet).is_file()):
                    data["portrait"] = b64encode(portrait_png(menu)).decode("ascii")
                emit(**data)
        else:
            for pet in import_images(args.images, report):
                emit(pet=asdict(pet))
        emit(complete=True)
        return 0
    except OcrUnavailable:
        emit(error="Install Tesseract with English language data to scan pets.")
    except (Unreadable, RuntimeError) as exc:
        message = str(exc)
        if args.dance and message in ("Scan stopped.", "Preview stopped by F8 or mouse button."):
            message = "Navigation stopped."
        if args.partner is not None and (isinstance(exc, InputStop) or stopped.is_set()):
            emit(error="Search stopped.", reason=exc.reason if isinstance(exc, InputStop) else stop_reason)
        elif args.train is not None and (isinstance(exc, InputStop) or message in ("Scan stopped.", "Training stopped.")):
            reason = exc.reason if isinstance(exc, InputStop) else stop_reason
            emit(error="Training stopped.", reason=reason)
        else:
            emit(error=message)
    except Exception as exc:
        emit(error=f"Partner search failed ({type(exc).__name__})." if args.partner is not None else
             f"Training setup failed ({type(exc).__name__})." if args.train is not None else
             f"Navigation failed ({type(exc).__name__})." if args.dance else
             f"Scan stopped ({type(exc).__name__}). Check the page or image and try again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
