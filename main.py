"""
Wizard101 Modular Bot - Main Entry Point
Supports different automation types: gardening, fishing, pvp, etc.
"""
import sys
import os
import argparse
from pathlib import Path

# Add src directory to path
sys.path.append(str(Path(__file__).parent / "src"))

from src.core.modular_bot import ModularBot
from src.utils.logger import logger

def safe_input(prompt="Press Enter to exit..."):
    """Safely handle input with fallback for non-interactive environments"""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        # Handle cases where stdin is not available or user interrupts
        print()  # Add a newline for clean output
        return None

def before_actions(kind, modules):
    expected = {"gardening": ["HousingNavigationAutomation", "GardeningAutomation"],
                "trivia": ["TriviaAutomation"], "farming": ["FarmingAutomation"]}
    if [type(m).__name__ for m in modules] != expected.get(kind):
        return False
    last = modules[-1]
    if kind == "gardening":
        actions = last.garden_config.get("garden_actions", {})
        if actions.get("manual_elder_mode") or actions.get("elder_route_preview"):
            return False
    return getattr(last, "actions_started", None) is False


def main():
    """Main function to run the bot"""
    # Config has already resolved legacy environment settings for this worker.
    for key in ("WIZARD101_PASSWORD", "WIZARD101_USERNAME"):
        os.environ.pop(key, None)
    # Log the process ID
    pid = os.getpid()
    logger.info(f"Bot started with PID: {pid}")
    
    parser = argparse.ArgumentParser(description="Wizard101 Modular Bot")
    parser.add_argument(
        "--type", 
        default="gardening",
        choices=["gardening", "trivia", "farming", "questing", "start"],
        help="Type of automation to run (default: gardening)"
    )
    parser.add_argument(
        "--core-only",
        action="store_true",
        help="Run only core workflow (launcher, login, game startup)"
    )
    parser.add_argument(
        "--custom-only",
        action="store_true",
        help="Run only custom modules for the specified automation type"
    )
    parser.add_argument(
        "--list-types",
        action="store_true",
        help="List available automation types and exit"
    )
    
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--garden-auto", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--garden-quit", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--retry-completed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--manual-login", action="store_true",
                        help="Sign in to trivia in Chrome yourself")
    parser.add_argument("--run-wizard", help=argparse.SUPPRESS)
    parser.add_argument("--quest-profile", help=argparse.SUPPRESS)
    parser.add_argument("--quest-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--enter-new", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--steps", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--navigation-runs", type=int, choices=range(1, 11), help=argparse.SUPPRESS)
    parser.add_argument("--learned-navigation", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run_wizard is not None and (not args.run_wizard or not args.desktop or args.quest_profile
                                       or args.type not in ("gardening", "questing")):
        parser.error("Invalid launcher wizard request.")
    if args.learned_navigation and args.navigation_runs is None:
        parser.error("--learned-navigation requires a movement trial")
    if args.navigation_runs is not None and (not args.quest_profile or args.enter_new or args.steps is not None):
        parser.error("Use tools.wizard navigate for movement tests.")
    if any((args.quest_profile is not None, args.quest_pid is not None, args.enter_new, args.steps is not None)):
        if not (args.desktop and args.type == "questing" and args.custom_only and not args.core_only
                and args.quest_profile and args.quest_pid and (args.steps is None or args.steps > 0)):
            parser.error("Use tools.wizard quest for a targeted start.")
    if args.garden_auto and (not args.desktop or args.type != "gardening"):
        parser.error("--garden-auto requires desktop Gardening")
    if args.garden_quit and (not args.garden_auto or args.custom_only or args.core_only):
        parser.error("--garden-quit requires a complete Gardening auto-run")
    if args.manual_login and args.type != "trivia":
        parser.error("--manual-login is only available for trivia")
    if args.retry_completed and (not args.desktop or args.type != "trivia" or args.manual_login):
        parser.error("--retry-completed requires desktop Trivia with a saved account")
    
    try:
        # List available types if requested
        if args.list_types:
            bot = ModularBot("gardening")  # Create temporary bot to access registry
            types = bot.get_available_automation_types()
            print("Available automation types:")
            for automation_type in types:
                info = bot.get_automation_info() if automation_type == "gardening" else bot.registry.get_automation_info(automation_type)
                print(f"  - {automation_type}: {info.get('module_count', 0)} modules")
            return 0
        
        if sys.platform == "win32" and not args.desktop:
            from src.launcher_commands import request
            if args.type != "farming" and not args.core_only and not args.manual_login:
                name = "startGame" if args.type == "start" else args.type
                reply = request(dict(task="run", name=name, custom=args.custom_only), launch=True)
                print(reply)
                return int("error" in reply)
            # Standalone maintenance modes have no equivalent desktop action.
            # Share the launcher lock so they cannot drive a second session.
            from PySide6.QtCore import QLockFile
            from src.wizard_profiles import account_folder
            folder = account_folder() / "gardening"
            folder.mkdir(parents=True, exist_ok=True)
            standalone = QLockFile(str(folder / "launcher.lock"))
            standalone.setStaleLockTime(0)
            if not standalone.tryLock(0):
                parser.error("Close the launcher before using standalone mode.")

        if args.desktop:
            import logging
            from src.launcher_control import DesktopControl, SAVE_EXIT_PROMPT
            for handler in logger.handlers:
                if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
                    handler.setFormatter(logging.Formatter(
                        "[W101:%(levelname)s:%(module)s:%(lineno)d] %(message)s"))
            control = DesktopControl()
            control.start()

        if args.garden_auto or args.type == "start":
            from config import config
            from src.utils.game_session import guard_scheduled_input
            guard_scheduled_input(config.LAUNCHER_PATH)

        if args.type == "start":
            from src.core.bot_framework import BotFramework
            result = BotFramework("start").run_core_workflow()
            if not result.success:
                logger.error("Wizard101 startup failed: %s", result.message)
                return 1
            return 0

        # Create and run the bot
        bot = ModularBot(args.type)
        if args.desktop and args.type == "questing":
            from src.launcher_control import report_book
            bot.framework.custom_modules[0].report_book = report_book
        if args.run_wizard:
            from src.launcher_control import report_book
            enter = bot.framework.core_modules[-1]
            enter.run_wizard = args.run_wizard
            enter.report_book = report_book
            if args.custom_only:
                from src.utils.game_session import detect_game
                session = detect_game()
                if session.kind != "client" or not session.activate() or not enter.resume_game(session).success:
                    logger.error("Wizard switch stopped before custom tasks")
                    return 1
        if args.quest_profile:
            bot.framework.custom_modules[0].navigation_runs = args.navigation_runs
            bot.framework.custom_modules[0].learned_navigation = args.learned_navigation
            bot.framework.custom_modules[0].entry = (args.quest_profile, args.quest_pid,
                                                     args.enter_new, args.steps)
        if args.garden_quit:
            bot.framework.quit_after_gardening = True
        if (args.type == "gardening" and args.desktop and not args.garden_auto
                and not args.custom_only and not args.core_only):
            from src.automation.gardening_automation import GardeningAutomation
            for module in bot.framework.custom_modules:
                if isinstance(module, GardeningAutomation):
                    module.manual_gardening = True
        if args.type == "trivia":
            from src.automation.trivia_automation import TriviaAutomation
            for module in bot.framework.custom_modules:
                if isinstance(module, TriviaAutomation):
                    module.manual_login = args.manual_login
                    module.retry_completed = args.retry_completed
                    if args.desktop:
                        module.confirm_login = control.confirm_login
                        module.notify_captcha = control.notify_captcha
                        module.confirm_reward = control.confirm_reward
        
        # Run based on arguments
        if args.core_only:
            logger.info(f"Running core workflow only for {args.type} bot...")
            result = bot.run_core_only()
        elif args.custom_only:
            logger.info(f"Running custom modules only for {args.type} bot...")
            result = bot.run_custom_only()
        else:
            logger.info(f"Running complete {args.type} bot workflow...")
            result = bot.run()
        
        if result.success:
            logger.info("Bot execution completed successfully!")
            if args.garden_quit and (result.data or {}).get("save_exit_pid"):
                print(SAVE_EXIT_PROMPT, result.data["save_exit_pid"], flush=True)
            safe_input("Press Enter to exit...")
            return 0
        else:
            logger.error(f"Bot execution failed: {result.message}")
            if result.error:
                logger.error(f"Error details: {result.error}")
            # Only a controlled pre-action failure can authorize a replay.
            # Crashes, missing workers and unknown workflows fail closed.
            if (args.desktop and not args.core_only and not args.manual_login and not args.retry_completed
                    and (not args.custom_only or args.type == "trivia")
                    and before_actions(args.type, bot.framework.custom_modules)):
                print("[W101:PRE_ACTION_FAILURE]", flush=True)
            safe_input("Press Enter to exit...")
            return 1
        
    except KeyboardInterrupt:
        logger.info("Bot execution interrupted by user")
        return 0
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        safe_input("Press Enter to exit...")
        return 1

if __name__ == "__main__":
    sys.exit(main())
