"""
Core bot framework for Wizard101 automations
Handles common functionality: launcher, login, and game startup
"""
from typing import List, Optional, Dict, Any
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.detection.ui_detector import UIDetector
from src.automation.launcher import LauncherAutomation
from src.automation.login import LoginAutomation
from src.automation.enter_game_automation import EnterGameAutomation
from src.utils.logger import logger
from src.utils.process_utils import ProcessUtils
from src.utils.game_session import detect_game
from src.utils.game_login import launcher_window
from config import config

class BotFramework:
    """Core bot framework that handles common startup functionality"""
    
    def __init__(self, bot_type: str = "gardening"):
        self.bot_type = bot_type
        self.quit_after_gardening = False
        self.started_client = None
        self.ui_detector = UIDetector()
        self.core_modules: List[AutomationBase] = []
        self.custom_modules: List[AutomationBase] = []
        
        # Initialize core modules based on bot type
        self._initialize_core_modules()
        
        logger.info(f"Bot Framework initialized for {bot_type} bot")
    
    def _initialize_core_modules(self):
        """Initialize core automation modules based on bot type"""
        if self.bot_type == "trivia":
            # Trivia bots don't need game launcher/login modules
            self.core_modules = []
            logger.info("Trivia bot: No core modules needed")
        else:
            # Game-based bots need launcher, login, and game entry
            self.core_modules = [
                LauncherAutomation(self.ui_detector),
                LoginAutomation(self.ui_detector),
                EnterGameAutomation(self.ui_detector, selection_only=self.bot_type == "start"),
            ]
            logger.info(f"Initialized {len(self.core_modules)} core automation modules")
    
    def add_custom_module(self, module: AutomationBase):
        """Add a custom automation module"""
        self.custom_modules.append(module)
        logger.info(f"Added custom module: {module.name}")
    
    def add_custom_modules(self, modules: List[AutomationBase]):
        """Add multiple custom automation modules"""
        for module in modules:
            self.add_custom_module(module)
    
    def _resume_game(self, session) -> ActionResult:
        launcher, login, enter = self.core_modules
        if session.kind == "multiple":
            return ActionResult.failure_result("Multiple Wizard101 sessions detected")
        if session.kind == "unknown" or not session.activate():
            return ActionResult.failure_result("Wizard101 window unavailable")
        if session.kind == "client":
            logger.info("Reusing open Wizard101 game")
            return enter.resume_game(session)

        # A patcher may already be signed in. Require the configured
        # executable before using either the login form or Play.
        window = launcher_window(config.LAUNCHER_PATH)
        if not window or window[1] != session.pid:
            return ActionResult.failure_result("Game login form unverified")
        logger.info("Reusing open Wizard101 launcher")
        ready = launcher.wait_for_launcher(signed_in=login.is_logged_in)
        if not ready.success:
            return ready
        if (ready.data or {}).get("signed_in"):
            logger.info("Wizard101 launcher already signed in")
            result = login.click_play_button()
        else:
            result = login.execute()
        if not result.success:
            return result
        enter.set_initial_state(False)
        enter.starting_patcher = None
        return enter.execute()

    def run_core_workflow(self) -> ActionResult:
        """Run the core workflow (launcher, login, enter game)"""
        try:
            logger.info("=" * 50)
            logger.info("Starting Core Bot Workflow...")
            logger.info("=" * 50)
            
            # An existing game session and browser-only runs need no game launcher.
            self.started_client = None
            track_startup = self.bot_type in ("gardening", "training", "farming", "questing")
            if track_startup or self.bot_type == "start":
                # Recheck at launch. The game may have changed since the UI preview.
                session = detect_game()
                if self.bot_type == "start" and session.kind == "client":
                    return ActionResult.failure_result("Wizard101 is already open")
                if session.kind != "closed":
                    config.setup_directories()
                    result = self._resume_game(session)
                    if not result.success:
                        logger.error("%s startup failed: %s", self.bot_type.capitalize(), result.message)
                    return result
                game_already_running = False
                previous_launcher = self.core_modules[0].launcher_process
            else:
                game_already_running = bool(self.core_modules) and ProcessUtils.is_wizard101_running()
            if self.core_modules and not game_already_running:
                config.validate_config()
            config.setup_directories()
            
            logger.info("Configuration validated successfully")
            
            # Check initial state once at the beginning
            logger.info(f"Initial game state: {'Already running' if game_already_running else 'Fresh startup required'}")
            
            # Execute core modules in sequence based on initial state
            for i, module in enumerate(self.core_modules):
                module.check_cancel()
                logger.info(f"Executing core module {i + 1}/{len(self.core_modules)}: {module.name}")
                
                # Pass the initial state to the module
                if hasattr(module, 'set_initial_state'):
                    module.set_initial_state(game_already_running)
                if track_startup and module is self.core_modules[-1]:
                    # Only a fresh patcher can grant ownership. Its Play window
                    # can belong to a different PID than the bootstrapper.
                    launched = self.core_modules[0].launcher_process
                    fresh = launched is not None and launched is not previous_launcher
                    module.starting_patcher = self.core_modules[1].play_pid if fresh else None
                
                result = module.execute()
                
                if not result.success:
                    logger.error(f"Core module {module.name} failed: {result.message}")
                    if result.error:
                        logger.error(f"Error details: {result.error}")
                    return ActionResult.failure_result(
                        f"Core workflow failed at module: {module.name}",
                        error=result.error,
                        data={"failed_module": module.name, "module_index": i}
                    )
                
                # Check if module was skipped (e.g., game already running)
                if "skipped" in result.message.lower():
                    logger.info(f"Core module {module.name} was skipped: {result.message}")
                else:
                    logger.info(f"Core module {module.name} completed successfully")
            
            # Reusing a patcher (including one opened during startup) grants no exit permission.
            if track_startup:
                launched = self.core_modules[0].launcher_process
                if (launched is not None and launched is not previous_launcher
                        and not (result.data or {}).get("shop_unconfirmed")):
                    self.started_client = self.core_modules[-1].startup_session
            logger.info("Core workflow completed successfully!")
            return ActionResult.success_result("Core workflow completed successfully")
            
        except Exception as e:
            logger.error(f"Unexpected error during core workflow: {e}")
            return ActionResult.failure_result("Unexpected error during core workflow", error=e)
    
    def run_custom_modules(self) -> ActionResult:
        """Run all custom automation modules"""
        if not self.custom_modules:
            logger.info("No custom modules to execute")
            return ActionResult.success_result("No custom modules to execute")
        
        try:
            logger.info("=" * 50)
            logger.info("Starting Custom Modules...")
            logger.info("=" * 50)
            
            allow_exit = True
            for i, module in enumerate(self.custom_modules):
                logger.info(f"Executing custom module {i + 1}/{len(self.custom_modules)}: {module.name}")
                
                result = module.execute()
                if (result.data or {}).get("stop_input"):
                    allow_exit = False
                
                if not result.success:
                    logger.error(f"Custom module {module.name} failed: {result.message}")
                    if result.error:
                        logger.error(f"Error details: {result.error}")
                    return ActionResult.failure_result(
                        f"Custom module execution failed at: {module.name}",
                        error=result.error,
                        data={"failed_module": module.name, "module_index": i}
                    )
                
                logger.info(f"Custom module {module.name} completed successfully")
            
            logger.info("All custom modules completed successfully!")
            # The final garden module can also return success for a review pause or missed scan.
            complete = allow_exit and (result.data or {}).get("garden_complete") is True
            return ActionResult.success_result("All custom modules completed successfully",
                                               data={"garden_complete": True} if complete else None)
            
        except Exception as e:
            logger.error(f"Unexpected error during custom module execution: {e}")
            return ActionResult.failure_result("Unexpected error during custom module execution", error=e)
    
    def run_complete_workflow(self) -> ActionResult:
        """Run the complete workflow (core + custom modules)"""
        try:
            # Run core workflow first
            core_result = self.run_core_workflow()
            if not core_result.success:
                return core_result
            
            # Run custom modules
            custom_result = self.run_custom_modules()
            if not custom_result.success:
                return custom_result
            
            client = self.started_client
            data = None
            if (self.bot_type == "gardening" and self.quit_after_gardening and client is not None
                    and (custom_result.data or {}).get("garden_complete") is True
                    and client.kind == "client" and detect_game() == client):
                # Only the desktop launcher can persist balances and perform Save & Exit.
                data = {"save_exit_pid": client.pid}
            logger.info("Complete workflow finished successfully!")
            return ActionResult.success_result("Complete workflow finished successfully", data=data)

        except Exception as e:
            logger.error(f"Unexpected error during complete workflow: {e}")
            return ActionResult.failure_result("Unexpected error during complete workflow", error=e)
    
    def get_available_modules(self) -> Dict[str, List[str]]:
        """Get list of available automation modules by category"""
        return {
            "core": [module.name for module in self.core_modules],
            "custom": [module.name for module in self.custom_modules]
        }
    
    def get_module_status(self) -> Dict[str, Any]:
        """Get status of all modules"""
        status = {
            "core_modules": {},
            "custom_modules": {}
        }
        
        for i, module in enumerate(self.core_modules):
            status["core_modules"][module.name] = {
                "index": i,
                "class": module.__class__.__name__,
                "type": "core"
            }
        
        for i, module in enumerate(self.custom_modules):
            status["custom_modules"][module.name] = {
                "index": i,
                "class": module.__class__.__name__,
                "type": "custom"
            }
        
        return status
