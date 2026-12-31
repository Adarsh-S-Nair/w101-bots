"""Launcher worker. Only --live uses desktop input. Send only the pet portrait crop."""
import argparse
from base64 import b64encode
from contextlib import redirect_stdout
from dataclasses import asdict
import json
import os
from queue import Empty, Queue
import sys
from threading import Event, Thread
import time

from src.wizard_profiles import EXPECTED_ENV
from src.pet_builds import builds_path
from src.pet_collection import learned_talent, load_collection, portrait_path
from src.utils.game_session import GameSession, detect_game
from src.utils.garden_cursor import InputStop
from src.utils.local_ocr import OcrUnavailable
from src.utils.pet_menu import Unreadable
from src.utils.pet_scan import GameBook, import_images, portrait_png, scan_pages


def emit(**data):
    print(json.dumps(data), flush=True)


def start_training_game(stopped, report):
    """Enter the world for a pet task. Only a newly launched game can be owned."""
    initial = detect_game()
    target = os.getenv(EXPECTED_ENV)
    if initial.kind == "client" and not target:
        # Preserve open books and kiosk screens. A client process alone may
        # still be loading, at the title screen or selecting a wizard.
        from src.utils.character_stats import hud_energy
        from src.utils.pet_menu import find_panel
        from src.utils.pet_snacks import find_reveal
        book = GameBook(stopped.is_set, report=report)
        if book.session != initial:
            raise RuntimeError("Wizard101 changed before the pet task.")
        frame = book.frame()
        if hud_energy(frame) is not None or find_panel(frame) is not None or find_reveal(frame) is not None:
            return None
    if initial.kind not in ("closed", "launcher", "client"):
        raise RuntimeError("Couldn’t identify a single Wizard101 session.")
    report("Opening Wizard101 and signing in…" if initial.kind == "closed"
           else "Continuing from the Wizard101 launcher…" if initial.kind == "launcher"
           else "Entering the world in Wizard101…")
    import win32api
    import win32con
    done = Event()

    def watch_f8():
        while not done.wait(.03):
            if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
                stopped.set()
                return

    def check_cancel():
        if stopped.is_set():
            raise RuntimeError("Pet task stopped.")

    Thread(target=watch_f8, daemon=True).start()
    try:
        # Keep stdout exclusively for the launcher's JSON messages.
        output = sys.stdout
        with redirect_stdout(sys.stderr):
            from config import config
            from src.core.bot_framework import BotFramework
            from src.utils.game_session import guard_scheduled_input
            check_cancel()
            guard_scheduled_input(config.LAUNCHER_PATH, check_cancel=check_cancel)
            startup = BotFramework("training")
            if target:
                def progress(message):
                    with redirect_stdout(output):
                        report(message)

                enter = startup.core_modules[-1]
                enter.run_wizard = target
                enter.report_switch = progress
            for module in startup.core_modules:
                module.check_cancel = check_cancel
            result = startup.run_core_workflow()
            check_cancel()
            if not result.success:
                from src.utils.crown_shop import ShopBlocked
                if isinstance(result.error, ShopBlocked):
                    raise RuntimeError("Couldn’t confirm the Crown Shop closed. Check Wizard101 and retry.")
                raise RuntimeError("Wizard101 startup failed. Check the launcher and sign-in settings.")
            return startup.started_client if initial.kind == "closed" else None
    finally:
        done.set()


def finish_training(game, started, verified_runs, requested, report, *, leveled=False):
    """Only a completed allowance or a verified stopping point can offer Save & Exit."""
    if (started is None or started != game.session or not 0 < verified_runs <= requested
            or (verified_runs < requested and not leveled)):
        return
    from src.utils.character_stats import hud_energy
    from src.utils.pet_snacks import REWARD, locate
    from src.utils.pet_training import training_frame, training_wait

    report("Verifying Finish and saving training progress…")
    for _ in range(30):
        frame = training_frame(game, .2)
        if hud_energy(frame) is not None and locate(frame, REWARD) is None and training_wait(game):
            break
    else:
        raise RuntimeError("Rewards verified, but couldn’t confirm Finish. Check Wizard101.")
    if started.kind != "client" or detect_game() != started:
        raise RuntimeError("Wizard101 session changed. Skipped exit.")
    return started.pid


def run_partner(request, stopped, report, *, start_game=False):
    from src.utils import kiosk_screen
    from src.utils.partner_search import KioskGame, find_partner, saved_search
    from src.utils.hatch_slots import hatch_cooldown
    from src.utils.pet_training import _close_pet_book, reach_pavilion

    path = builds_path()
    search = saved_search(path, request)
    pid = request.get("afterLevelPid")
    expected = GameSession("client", pid) if pid is not None else None
    # A level-up handoff is bound to the original client and must never relaunch.
    if start_game and pid is None:
        expected = start_training_game(stopped, report)
    game = KioskGame(stopped.is_set, report=report, expected_session=expected)
    at_kiosk = False
    if pid is None:
        frame = game.frame()
        at_kiosk = kiosk_screen.home(frame) or kiosk_screen.catalog(frame) or kiosk_screen.comparison(frame)
    if not at_kiosk:
        seconds = hatch_cooldown(game, report)
        emit(search=dict(cooldown=seconds, checkedAt=int(time.time())))
        if seconds:
            return
        report("Hatching slot ready · Heading to the kiosk…")
        reach_pavilion(game, report)
    if saved_search(path, request) != search:
        raise Unreadable("The Guide changed during travel. No hatch attempted.")
    result = find_partner(game, *search, report=report, trace=lambda **step: emit(search=step),
                          hatch_gold=request.get("hatchGold"), egg_path=path.with_name("pet-eggs.json"))
    emit(partners=result, **({"babyClient": game.session.pid} if result.get("child") else {}))
    if pid is not None and result.get("child"):
        _close_pet_book(game)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--images", nargs="+")
    parser.add_argument("--launcher", action="store_true")
    travel = parser.add_mutually_exclusive_group()
    travel.add_argument("--dance", action="store_true", help="Navigate to the Dance Game only")
    travel.add_argument("--check-talents", metavar="PET", help="Read both talent views for one pending pet")
    travel.add_argument("--train", metavar="PET", help="Verify the Guide pet at level selection")
    parser.add_argument("--run-wizard", help=argparse.SUPPRESS)
    parser.add_argument("--start-game", action="store_true", help="Enter Wizard101 for a live launcher task")
    parser.add_argument("--garden-client", "--handoff-client", type=int,
                        help="Require the same client as the preceding task")
    parser.add_argument("--budget", help="Check a training allowance against live energy")
    parser.add_argument("--pending-feed", help="Check the previous interrupted snack selection")
    paid = parser.add_mutually_exclusive_group()
    paid.add_argument("--skip-once", action="store_true", help="Click Skip Game once and stop before feeding")
    paid.add_argument("--batch", action="store_true", help="Skip and feed within the Guide allowance")
    parser.add_argument("--quit-after-batch", action="store_true", help="Exit only after a full, saved batch")
    travel.add_argument("--egg", metavar="EGG", help="Hatch or verify one saved egg without visiting the kiosk")
    travel.add_argument("--partner", metavar="SEARCH", help="Search the kiosk with the Guide’s hatch budget")
    args = parser.parse_args()
    if args.run_wizard is not None and (not args.start_game or not args.run_wizard
                                        or args.run_wizard != os.getenv(EXPECTED_ENV)):
        parser.error("Launcher profile changed. Start the task again.")
    if args.dance and not args.live:
        parser.error("--dance requires --live")
    if args.train is not None and not (args.live and args.launcher):
        parser.error("--train requires --live and --launcher")
    if args.budget and not args.train:
        parser.error("--budget requires --train")
    if args.pending_feed and not args.batch:
        parser.error("--pending-feed requires --batch")
    if (args.skip_once or args.batch) and not args.budget:
        parser.error("Paid training requires --train and --budget")
    if args.check_talents is not None and not (args.live and args.launcher):
        parser.error("--check-talents requires --live and --launcher")
    if args.start_game and (not args.live or not args.launcher or args.dance):
        parser.error("--start-game requires a live launcher pet task")
    if args.quit_after_batch and not (args.batch and args.start_game):
        parser.error("--quit-after-batch requires --batch and --start-game")
    if args.egg is not None and not (args.live and args.launcher):
        parser.error("--egg requires --live and --launcher")
    if args.partner is not None and not (args.live and args.launcher):
        parser.error("--partner requires --live and --launcher")
    preparing = False
    try:
        stopped = Event()
        exit_pid = None
        stop_reason = ""
        decisions = Queue()
        if args.launcher:
            def listen():
                nonlocal stop_reason
                try:
                    while True:
                        command = os.read(0, 1)
                        if command not in (b"G", b"D"):
                            break
                        decisions.put(command)
                    stop_reason = ("Launcher requested a stop." if command
                                   else "Launcher connection closed.")
                except OSError:
                    stop_reason = "Couldn’t read the launcher stop signal."
                finally:
                    stopped.set()
                    decisions.put(None)
            Thread(target=listen, daemon=True).start()

        def report(message):
            if stopped.is_set():
                raise RuntimeError("Scan stopped.")
            emit(progress=message)

        if args.partner is not None:
            import cv2
            cv2.setNumThreads(2)
            run_partner(json.loads(args.partner), stopped, report, start_game=args.start_game)
        elif args.egg is not None:
            from src.pet_eggs import load_eggs, name_key
            from src.utils.backpack_egg import hatch_and_read
            from src.utils.pet_training import PavilionGame
            path = builds_path().with_name("pet-eggs.json")
            matches = [e for e in load_eggs(path) if json.dumps(asdict(e)) == args.egg]
            if len(matches) != 1 or any(name_key(p.name) == name_key(matches[0].name)
                                         for p in load_collection(path.with_name("pet-collection.json"))):
                raise Unreadable("Egg changed. Refresh the Guide before trying again.")
            started = start_training_game(stopped, report) if args.start_game else None
            game = PavilionGame(stopped.is_set, report=report, expected_session=started)
            child, menu = hatch_and_read(game, matches[0], path, report)
            emit(pet=asdict(child), portrait=b64encode(portrait_png(menu)).decode("ascii"),
                 babyClient=game.session.pid)
        elif args.check_talents is not None:
            import cv2
            from src.utils.pet_training import TrainingGame, check_talents, saved_target, training_wait

            cv2.setNumThreads(2)
            target = saved_target(builds_path().with_name("pet-collection.json"),
                                  json.loads(args.check_talents), checking=True)
            started = start_training_game(stopped, report) if args.start_game else None
            game = TrainingGame(stopped.is_set, report=report)
            if started and game.session != started:
                raise RuntimeError("Wizard101 changed before the talent check.")
            report(f"Checking {target.name} in Wizard101…")
            current = check_talents(game, target, report, close_book=bool(started))
            training_wait(game)
            if started:
                if detect_game() != started:
                    raise RuntimeError("Wizard101 changed during the talent check.")
                exit_pid = started.pid
            emit(pet=asdict(current))
            if current.age != target.age:
                emit(levelClient=game.session.pid)
        elif args.train is not None:
            import cv2
            from src.energy import TrainingBudget
            from src.utils.pet_training import (TalentCheck, TrainingGame, capture_reveal, enter_gobblers, prepare_training,
                                                preview_batch, resume_selection, saved_target, skip_once, train_batch,
                                                verify_level_up)
            cv2.setNumThreads(2)
            budget = TrainingBudget(**json.loads(args.budget)) if args.budget else None
            target = saved_target(builds_path().with_name("pet-collection.json"), json.loads(args.train))
            if args.garden_client is not None:
                client = detect_game()
                if client.kind != "client" or client.pid != args.garden_client:
                    raise RuntimeError("Wizard101 changed before training.")
                started = client if args.quit_after_batch else None
            else:
                started = start_training_game(stopped, report) if args.start_game else None
            game = TrainingGame(stopped.is_set, report=report)
            expected = client if args.garden_client is not None else started
            if expected is not None and game.session != expected:
                raise RuntimeError("Wizard101 session changed before training.")
            resume = resume_selection(game, json.loads(args.pending_feed)) if args.pending_feed else None
            if resume is not None:
                pet = target
                emit(resumedFeed=True)
            else:
                preparing = True
                pet = prepare_training(game, target, report, trace=lambda **step: emit(movement=step))
                preparing = False
            verified_runs = 0
            spent = 0
            balance = budget.available if resume is not None else 0

            def charged(before, cost):
                nonlocal spent, balance
                spent += cost
                balance = before - cost
                emit(skip=dict(before=before, cost=cost))

            def verified(current, snack):
                nonlocal verified_runs, pet
                pet = current
                emit(reward=dict(xp=current.xp, trained=current.trained, snack=snack))
                verified_runs += 1

            if args.batch:
                leveled = False
                reveals = []
                while True:
                    start = verified_runs
                    try:
                        summary = train_batch(game, pet, budget, report, charged, verified,
                                              **({"resume": resume} if resume is not None else {}))
                        break
                    except TalentCheck as check:
                        resume = None
                        emit(talentCheck=True)
                        report(f"{pet.name} may have leveled up. Saving the reveal…")
                        count = 0
                        folder = builds_path().parent / "pet-level-up"
                        try:
                            count = capture_reveal(game, folder)
                        except (OSError, cv2.error):
                            pass
                        if count != 3 or check.panel is None or not check.snack:
                            emit(complete=True, revealFrames=count)
                            return 0
                        emit(revealFrames=count)
                        updated = verify_level_up(game, pet, check.panel, report,
                                                  lambda result: emit(revealPreview=result))
                        snack = check.snack
                    verified_runs += 1
                    reveals.append(learned_talent(pet, updated))
                    remaining = budget.after_level(verified_runs - start, balance, time.time())
                    if not remaining:
                        emit(levelUp=asdict(updated), snack=snack)
                        leveled = True
                        break
                    # No new paid input until the launcher saves the reading and runs the Guide.
                    emit(levelUp=asdict(updated), snack=snack, nextRuns=remaining.runs)
                    try:
                        decision = decisions.get(timeout=15)
                    except Empty:
                        raise Unreadable("No response from the Guide. Training paused.") from None
                    if stopped.is_set() or decision is None:
                        raise RuntimeError("Training stopped.")
                    if decision != b"G":
                        leveled = True
                        break
                    pet, budget = updated, remaining
                    report(f"{reveals[-1]} · Continuing {pet.name} at {budget.cost} energy per run.")
                    enter_gobblers(game, pet, report)
                if reveals:
                    runs = "1 run" if verified_runs == 1 else f"{verified_runs} runs"
                    summary = " · ".join([*reveals, runs, f"{spent} energy", "Guide updated"])
                emit(trainingSummary=summary)
                if leveled and isinstance(game.session, GameSession):
                    emit(levelClient=game.session.pid)
                if args.quit_after_batch:
                    exit_pid = finish_training(game, started, verified_runs, start + budget.runs, report,
                                               leveled=leveled)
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
            started = start_training_game(stopped, report) if args.start_game else None
            book = GameBook(stopped.is_set, report=report, expected_session=started)
            book.open_talents(report)
            for pet, menu in scan_pages(book, report, known=known.values()):
                data = dict(pet=asdict(pet))
                if args.launcher and (known.get(pet.key) != pet or not portrait_path(path, pet).is_file()):
                    data["portrait"] = b64encode(portrait_png(menu)).decode("ascii")
                emit(**data)
        else:
            for pet in import_images(args.images, report):
                emit(pet=asdict(pet))
        if exit_pid:
            emit(complete=True, saveExitPid=exit_pid)
        else:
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
            emit(error=message, **({"beforeTraining": True} if preparing else {}))
    except Exception as exc:
        emit(error=f"Partner search failed ({type(exc).__name__})." if args.partner is not None else
             f"Training setup failed ({type(exc).__name__})." if args.train is not None else
             f"Navigation failed ({type(exc).__name__})." if args.dance else
             f"Scan stopped ({type(exc).__name__}). Check the page or image and try again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
