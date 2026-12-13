"""
Login automation module
"""
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import ElementSearchCriteria, ElementType, DetectionMethod
from src.utils.logger import logger
from src.account import credentials, AccountError
from src.utils.game_login import GameLogin, launcher_window
from src.constants import AssetPaths
from config import config

class LoginAutomation(AutomationBase):
    """Handles Wizard101 login automation"""
    
    def __init__(self, ui_detector):
        super().__init__(ui_detector)
    
    def execute(self) -> ActionResult:
        """Execute login automation workflow"""
        try:
            logger.info("Starting login automation")
            
            # Check if game is already running based on initial state
            if self.initial_game_state:
                logger.info("Game is already running - skipping login automation")
                return ActionResult.success_result("Game already running - login automation skipped")
            
            result = self.submit_login()
            if not result.success:
                return result

            # Wait for login to complete
            result = self.wait_for_login_completion()
            if not result.success:
                return result
            
            # Click the play button to start the game
            result = self.click_play_button()
            if not result.success:
                return result
            
            return ActionResult.success_result("Login automation completed successfully")
            
        except Exception as e:
            return ActionResult.failure_result("Login automation failed", error=e)
    
    def submit_login(self) -> ActionResult:
        """Use the same account as browser sign-in, including remembered usernames."""
        try:
            username, password = credentials(config)
        except AccountError:
            return ActionResult.failure_result("Wizard101 account unavailable")
        if not username or not password:
            return ActionResult.failure_result("Wizard101 account unavailable")
        if not all(value.isascii() and value.isprintable() for value in (username, password)):
            return ActionResult.failure_result("Unsupported game login characters")
        try:
            GameLogin(config, self.ui_detector).submit(username, password)
        except Exception:
            # Input libraries can include keystrokes in their exception messages.
            return ActionResult.failure_result("Game login form unverified")
        logger.info("Login button clicked successfully")
        return ActionResult.success_result("Game login submitted")

    def wait_for_login_completion(self, timeout: float = 60.0) -> ActionResult:
        """A quick update can skip the disabled Play state entirely."""
        result = self.wait_for_condition(self.is_logged_in, timeout=timeout,
                                         check_interval=1.0, condition_name="Game sign-in")
        if not result.success:
            return ActionResult.failure_result("Game sign-in unconfirmed")
        logger.info("Game sign-in verified")
        return result

    def click_play_button(self) -> ActionResult:
        """Wait for game to load and click the play button"""
        try:
            logger.info("Waiting for game to load (enabled play button)...")
            
            # Define enabled play button search criteria
            play_button_criteria = ElementSearchCriteria(
                name="play_button",
                element_type=ElementType.BUTTON,
                template_path=config.get_launcher_template_path(AssetPaths.LauncherTemplates.LAUNCHER_PLAY_BUTTON),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Enabled play button indicating game is loaded"}
            )
            
            # Wait for enabled play button to appear (game loaded) - up to 5 minutes
            result = self.wait_for_element(play_button_criteria, timeout=300.0, check_interval=5.0)
            
            if not result.success:
                logger.error("Game loading timeout - enabled play button not found")
                return ActionResult.failure_result("Game loading timeout - enabled play button not found")
            
            logger.info("Game loaded successfully - enabled play button found")
            
            # Now click the play button
            click_result = self.find_and_click(play_button_criteria, wait_time=1.0, retries=3)
            
            if click_result.success:
                logger.info("Play button clicked successfully - game starting")
                return ActionResult.success_result("Play button clicked successfully - game starting")
            else:
                logger.error("Failed to click play button")
                return ActionResult.failure_result("Failed to click play button")
                
        except Exception as e:
            return ActionResult.failure_result("Failed to wait for and click play button", error=e)
    
    def is_logged_in(self) -> bool:
        if not launcher_window(config.LAUNCHER_PATH):
            return False
        templates = AssetPaths.LauncherTemplates
        for image in (templates.DISABLED_PLAY_BUTTON, templates.LAUNCHER_PLAY_BUTTON):
            criteria = ElementSearchCriteria(
                name="play_button", element_type=ElementType.BUTTON,
                template_path=config.get_launcher_template_path(image),
                confidence_threshold=0.85, detection_methods=[DetectionMethod.TEMPLATE]
            )
            if self.ui_detector.is_element_present(criteria):
                return True
        return False
