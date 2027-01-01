"""Run guarded wizard creation, Questing or Save & Exit on one open client."""
import argparse
import json

from src.automation.wizard_creation import CreationRequest, SCHOOLS
from src.launcher_commands import NAVIGATION_STALL_LIMIT, request


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    tasks = parser.add_subparsers(dest="task", required=True)
    tasks.add_parser("status")
    leave = tasks.add_parser("exit", help="Save the current wizard, Quit to selection and exit Wizard101")
    leave.add_argument("--quit-only", action="store_true",
                       help="Verify the active wizard and exit without gear changes or energy sync")
    create = tasks.add_parser("create", allow_abbrev=False)
    create.add_argument("school", choices=SCHOOLS)
    create.add_argument("parts", nargs=3, metavar="NAME")
    create.add_argument("--style", choices=("A", "B"), default="A")
    create.add_argument("--preset", type=int, default=0)
    create.add_argument("--submit", action="store_true", help="Press Done once after checking the name")
    quest = tasks.add_parser("quest", allow_abbrev=False)
    quest.add_argument("profile", help="Exact active saved profile key")
    quest.add_argument("--enter-new", action="store_true",
                       help="Enter a verified level 1 wizard from selection and skip the tutorial")
    quest.add_argument("--steps", type=int, help="Stop after this many confirmed objective handoffs")
    navigate = tasks.add_parser("navigate", allow_abbrev=False,
                                help="Test movement only on a tracked talk objective")
    navigate.add_argument("profile", help="Exact active non-owner wizard key")
    navigate.add_argument("--learned", action="store_true", default=argparse.SUPPRESS,
                          help="Use the experimental learned movement policy")
    navigate.add_argument("--stall-limit", dest="runs", type=int, choices=range(1, 11), default=NAVIGATION_STALL_LIMIT,
                          help="Maximum consecutive walks without progress on a detour")
    args = parser.parse_args(argv)
    if args.task == "quest" and args.steps is not None and args.steps < 1:
        parser.error("--steps must be positive")
    if args.task == "create":
        creation = CreationRequest.parse({k: v for k, v in vars(args).items() if k != "task"})
        if not creation:
            parser.error("Check the name wheels, style and preset.")
    return args


def main(argv=None):
    args = parse(argv)
    try:
        if args.task == "exit":
            from src.utils.game_session import detect_game
            session = detect_game()
            if session.kind != "client":
                raise RuntimeError("Open one Wizard101 client.")
            args.pid = session.pid
        result = request(vars(args), launch=args.task != "status")
    except (RuntimeError, ValueError, OSError) as exc:
        result = dict(error=str(exc))
    print(json.dumps(result))
    return int("error" in result)


if __name__ == "__main__":
    raise SystemExit(main())
