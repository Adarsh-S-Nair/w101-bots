"""
Login automation module
"""
import time

from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import ElementSearchCriteria, ElementType, DetectionMethod
from src.utils.logger import logger
from src.account import credentials, AccountError
from src.utils.game_login import FieldCheckFailed, GameLogin, UnverifiedForm, launcher_region, launcher_window
from src.constants import AssetPaths
from config import config

class LoginAutomation(AutomationBase):
    """Handles Wizard101 login automation"""
    
    def __init__(self, ui_detector):
        super().__init__(ui_detector)
        self.play_pid = None
    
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
        except FieldCheckFailed as exc:
            return ActionResult.failure_result(str(exc))
        except Exception:
            # Input libraries can include keystrokes in their exception messages.
            return ActionResult.failure_result("Game login form unverified")
        logger.info("Login button clicked successfully")
        return ActionResult.success_result("Game login submitted")

    def wait_for_login_completion(self, timeout: float = 60.0) -> ActionResult:
        """A quick update can skip the disabled Play state entirely."""
        result = self.wait_for_condition(self.is_logged_in, timeout=timeout,
                                         check_interval=0.4, condition_name="Game sign-in")
        if not result.success:
            return ActionResult.failure_result("Game sign-in unconfirmed")
        logger.info("Game sign-in verified")
        return result

    def click_play_button(self, timeout=900.0) -> ActionResult:
        """Watch the verified patcher while updates run, including large catch-up patches."""
        try:
            logger.info("Waiting for game to load (enabled play button)...")
            form = GameLogin(config, self.ui_detector, getattr(self, "patch_window", None))
            started = time.monotonic()
            report_at = 60
            waiting = False
            while time.monotonic() - started < timeout:
                self.check_cancel()
                try:
                    play = form.locate(AssetPaths.LauncherTemplates.LAUNCHER_PLAY_BUTTON, 0.8, ElementType.BUTTON)
                    if play:
                        form.click((play.center.x, play.center.y))
                except UnverifiedForm:
                    if not form.in_background():
                        raise
                    if not waiting:
                        logger.info("Waiting for original Wizard101 launcher focus")
                        waiting = True
                    time.sleep(0.5)
                    continue
                if waiting:
                    logger.info("Wizard101 launcher focus restored")
                    waiting = False
                if play:
                    self.play_pid = form.window[1]
                    logger.info("Play button clicked successfully - game starting")
                    return ActionResult.success_result("Play button clicked successfully - game starting")
                if time.monotonic() - started >= report_at:
                    logger.info("Waiting for Wizard101 Play (%d min)", report_at // 60)
                    report_at += 60
                time.sleep(0.5)
            if waiting:
                return ActionResult.failure_result("Wizard101 window unavailable")
            logger.error("Game loading timeout - enabled play button not found")
            return ActionResult.failure_result("Game loading timeout - enabled play button not found")
        except UnverifiedForm:
            return ActionResult.failure_result("Wizard101 window unavailable")
        except Exception as e:
            return ActionResult.failure_result("Failed to wait for and click play button", error=e)
    
    def is_logged_in(self) -> bool:
        window = launcher_window(config.LAUNCHER_PATH)
        if not window:
            return False
        templates = AssetPaths.LauncherTemplates
        for image in (templates.DISABLED_PLAY_BUTTON, templates.LAUNCHER_PLAY_BUTTON):
            criteria = ElementSearchCriteria(
                name="play_button", element_type=ElementType.BUTTON,
                template_path=config.get_launcher_template_path(image),
                confidence_threshold=0.85, detection_methods=[DetectionMethod.TEMPLATE],
                region=launcher_region(window)
            )
            if self.ui_detector.is_element_present(criteria):
                self.patch_window = window
                return True
        return False
