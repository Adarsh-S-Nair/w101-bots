"""
Trivia automation module for Wizard101 trivia bot
Handles browser navigation and trivia-specific tasks
"""
import subprocess
import sys
import time
import pyautogui
import yaml
import os
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import ElementSearchCriteria, ElementType, DetectionMethod
from src.utils import mouse
from src.utils.logger import logger
from src.utils.screenshot import ScreenshotManager
from src.utils.bot_execution_tracker import TriviaBotTracker
from config import config
from src.constants import AssetPaths, AutomationConstants
from src.utils.trivia_reader import ChromeQuiz, ReadError, quiz_url, wait_for_question
from src.utils.trivia_results import AdblockRecovery, finish_reward_tab, pending_quiz, remember_tab
from src.utils.trivia_session import chrome_handle, wait_for_login_window, wait_for_session
from src.account import credentials, AccountError
from src.trivia_history import DAILY_LIMIT, HistoryError, QuizHistory
from src.utils.trivia_image_auth import try_image_login

# UI Element Configuration
# Defines template paths and interaction parameters for all trivia elements
UI_ELEMENTS = {
    "W101_LOGO": {
        "name": "W101 Logo",
        "template": AssetPaths.TriviaTemplates.W101_LOGO,
        "timeout": 20.0
    },
    "LOGIN_BUTTON": {
        "name": "Login Button",
        "template": AssetPaths.TriviaTemplates.LOGIN_BUTTON,
        "timeout": 5.0,
        "confidence": AutomationConstants.TRIVIA_CONFIDENCE_THRESHOLD
    },
    "TRIVIA_BANNER": {
        "name": "Trivia Banner",
        "template": AssetPaths.TriviaTemplates.TRIVIA_BANNER,
        "timeout": 1.5,
        "confidence": AutomationConstants.TRIVIA_CONFIDENCE_THRESHOLD
    },
    "CLAIM_REWARD_1": {
        "name": "Claim Your Reward Button",
        "confidence": 0.90,
        "template": AssetPaths.TriviaTemplates.CLAIM_YOUR_REWARD_BUTTON,
        "timeout": 15.0,
        "post_click_delay": 0.0
    },
    "CLAIM_REWARD_2": {
        "name": "Second Claim Your Reward Button",
        "confidence": 0.90,
        "template": AssetPaths.TriviaTemplates.SECOND_CLAIM_YOUR_REWARD_BUTTON,
        "timeout": 15.0,
        "post_click_delay": 0.0
    },
    "TAKE_ANOTHER_QUIZ": {
        "name": "Take Another Quiz Button",
        "template": AssetPaths.TriviaTemplates.TAKE_ANOTHER_QUIZ_BUTTON
    },
    "COME_BACK": {
        "name": "Come Back Tomorrow",
        "template": "come_back_tomorrow.png",
        "confidence": .9,
    },
    "GOOGLE_SEARCH_ICON": {
        "name": "Google Search Icon",
        "template": AssetPaths.TriviaTemplates.GOOGLE_SEARCH_ICON,
        "timeout": 20.0
    }
}


class TriviaAutomation(AutomationBase):
    """Automation module for Wizard101 trivia bot"""

    manual_login = False
    trivia_window = None
    trivia_tab_id = None
    startup = None
    retry_completed = False
    QUIZ_MOUSE_SPEED = 2.0

    def confirm_login(self) -> bool:
        """Require explicit operator confirmation before checking the foreground tab."""
        if not sys.stdin or not sys.stdin.isatty():
            return False
        print("\nSign in yourself in Chrome at https://www.wizard101.com/game/trivia.")
        print("Confirm your intended account is visibly signed in and the trivia page is ready.")
        print("Then return here and type READY. After Enter, you have 5 seconds to focus that Chrome tab.")
        print("Do not type a username or password here. Any other response cancels.")
        try:
            return input("Confirmation: ").strip() == "READY"
        except EOFError:
            return False

    def __init__(self, ui_detector):
        super().__init__(ui_detector)
        self.name = "Trivia Automation"
        self.actions_started = False
        self.screenshot_manager = ScreenshotManager()
        self.trivia_database = self._load_trivia_database()
        self.execution_tracker = TriviaBotTracker()
        self.quiz_history = None
        self.current_question_count = 0
    
    def is_time_to_run(self) -> bool:
        """Check the estimated trivia schedule."""
        return self.execution_tracker.is_time_to_run()
    
    def get_next_run_time(self):
        """Get the next scheduled run time for the trivia bot"""
        return self.execution_tracker.get_next_run_time()
    
    def get_execution_stats(self):
        """Get trivia bot execution statistics"""
        return self.execution_tracker.get_execution_stats()
    
    def get_execution_history(self, limit: int = 10):
        """Get recent trivia bot execution history"""
        return self.execution_tracker.get_execution_history(limit)
    
    def _interact_with_element(self, element_key: str, action: str = "wait", **kwargs) -> ActionResult:
        """
        Generic method to interact with UI elements defined in UI_ELEMENTS configuration.
        
        Args:
            element_key: Key in UI_ELEMENTS dictionary
            action: "wait", "click", "wait_disappear", or "check" (single silent check)
            **kwargs: Overrides for configuration values (timeout, etc.)
        """
        if element_key not in UI_ELEMENTS:
            return ActionResult.failure_result(f"Unknown element key: {element_key}")

        config_data = UI_ELEMENTS[element_key]
        name = config_data.get("name", element_key)
        template = config_data.get("template")
        timeout = kwargs.get("timeout", config_data.get("timeout", 15.0))
        confidence = kwargs.get("confidence", config_data.get("confidence", AutomationConstants.TRIVIA_CONFIDENCE_THRESHOLD))
        
        # Create search criteria
        criteria = ElementSearchCriteria(
            name=name,
            element_type=ElementType.BUTTON if action != "wait_disappear" else ElementType.IMAGE,
            template_path=config.get_trivia_template_path(template),
            confidence_threshold=confidence,
            detection_methods=[DetectionMethod.TEMPLATE]
        )
        
        if action == "check":
            if self.ui_detector.find_element(criteria, silent=True):
                return ActionResult.success_result(f"{name} found")
            return ActionResult.failure_result(f"{name} absent")

        if action == "wait_disappear":
            logger.info(f"Waiting for {name} to disappear...")
            return self.wait_for_element_to_disappear(criteria, timeout=timeout, check_interval=0.1)
            
        logger.info(f"Waiting for {name} to appear...")
        result = self.wait_for_element(criteria, timeout=timeout, check_interval=0.1)
        
        if not result.success:
            logger.warning(f"{name} did not appear within timeout period")
            return ActionResult.failure_result(f"{name} not found within timeout")
            
        logger.info(f"{name} found")
        
        if action == "click":
            click_result = self.find_and_click(criteria, wait_time=0.2, retries=2)
            if click_result.success:
                post_delay = kwargs.get("post_click_delay", config_data.get("post_click_delay", 0.2))
                if post_delay > 0:
                    time.sleep(post_delay)
                return ActionResult.success_result(f"{name} clicked successfully")
            else:
                logger.error(f"Failed to click {name}")
                return ActionResult.failure_result(f"Failed to click {name}")
                
        return ActionResult.success_result(f"{name} found")

    def execute(self) -> ActionResult:
        """Run once, stopping on uncertain state and always finalizing tracking."""
        # On Windows the monotonic clock is shared across processes. Include
        # Python startup when launched from the desktop, too.
        started = time.monotonic()
        try:
            launch = float(os.environ.pop("W101_TRIVIA_STARTED", ""))
            if 0 <= launch <= started:
                started = launch
        except ValueError:
            pass
        execution_id = self.execution_tracker.start_execution()["execution_id"]
        completed, skipped, recent = set(), set(), frozenset()
        history = None
        replace_due = None
        unavailable = False

        def checkpoint():
            if history and (completed or recent) and len(recent) < total:
                try:
                    history.record_time(execution_id, time.monotonic() - started)
                except HistoryError:
                    logger.warning("Could not save trivia run time")

        outcome = ActionResult.failure_result("Run interrupted before completion")
        try:
            total = min(DAILY_LIMIT, len(self.trivia_database))
            logger.info("Loaded %d trivia quizzes", total)
            self.startup = AdblockRecovery()
            for step in (self._open_chrome, self._wait_for_w101_logo, self._handle_login_if_needed):
                if step == self._handle_login_if_needed:
                    self.actions_started = True
                outcome = step()
                if not outcome.success:
                    return outcome
            if not self.trivia_database:
                outcome = ActionResult.failure_result("Trivia database is empty")
                return outcome
            if self.quiz_history:
                history = self.quiz_history
                batch = history.recent()
                if self.retry_completed and batch.full:
                    replace_due = batch.next_change
                    logger.info("Checking for rewards before the estimated reset")
                else:
                    recent = batch.completed
                if recent:
                    logger.info("Resuming trivia with %d of %d complete", len(recent), total)
            for _ in range(total - len(recent)):
                outcome = self._find_and_complete_single_trivia(completed | recent, skipped)
                if not outcome.success:
                    return outcome
                if (outcome.data or {}).get("reward_unavailable"):
                    unavailable = True
                    logger.info("Trivia site says come back tomorrow")
                    break
                if (outcome.data or {}).get("exhausted"):
                    break
                name = (outcome.data or {}).get("trivia_name")
                if not name or name in completed or name in recent:
                    outcome = ActionResult.failure_result("No new verified quiz result; stopping")
                    return outcome
                if history:
                    if replace_due is not None:
                        history.record(name, replace_batch_due=replace_due)
                        replace_due = None
                    else:
                        history.record(name)
                completed.add(name)
                checkpoint()
                logger.info("Reward flow completed; currency balance was not independently verified")
                if finish_reward_tab(self.trivia_window, self.trivia_tab_id, self.trivia_database[name]):
                    break
            outcome = ActionResult.success_result(
                "No reward available" if unavailable else
                f"Finished: {len(completed)} quiz flows confirmed, {len(skipped)} already unavailable",
                data={"completed_trivias": sorted(completed), "skipped_trivias": sorted(skipped)})
            return outcome
        except (KeyboardInterrupt, SystemExit):
            outcome = ActionResult.failure_result("Trivia run interrupted")
            raise
        except HistoryError:
            outcome = ActionResult.failure_result("Could not access local quiz history")
            return outcome
        except Exception as error:
            logger.error("Trivia run stopped (%s)", type(error).__name__)
            outcome = ActionResult.failure_result("Trivia run stopped due to an unexpected error")
            return outcome
        finally:
            checkpoint()
            self.execution_tracker.complete_execution(
                execution_id=execution_id, success=outcome.success,
                trivia_count=len(completed),
                execution_summary={"message": outcome.message,
                                   "mode": "reward",
                                   "reward_unavailable": unavailable,
                                   "previously_completed": len(recent),
                                   "completed_trivias_list": sorted(completed),
                                   "skipped_trivias": len(skipped)})

    def _open_chrome(self) -> ActionResult:
        """Open Chrome browser and navigate to main trivia page directly"""
        try:
            logger.info("Opening Chrome browser...")
            
            # Common Chrome paths on Windows
            chrome_paths = [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe")
            ]
            
            found_chrome_path = None
            for path in chrome_paths:
                if os.path.exists(path):
                    found_chrome_path = path
                    break
            
            # Target URL
            target_url = "https://www.wizard101.com/game/trivia"
            
            # Method 1: Use full path if found - DIRECT NAVIGATION
            if found_chrome_path:
                try:
                    logger.info(f"Found Chrome at {found_chrome_path}")
                    # Use subprocess.Popen with the executable directly AND the URL
                    subprocess.Popen([found_chrome_path, target_url])
                    logger.info(f"Chrome opened with found executable navigating to {target_url}")
                except Exception as e:
                    logger.error(f"Failed to open Chrome with found path: {e}")
                    return ActionResult.failure_result(f"Failed to open Chrome: {e}", error=e)
            else:
                # Fallback: Try 'start' command with URL if we can't find Chrome executable
                # This lets Windows handle the default browser (which hopefully is Chrome or handles the site)
                try:
                    logger.info("Chrome executable not found in common locations, trying system default browser...")
                    subprocess.Popen(f'start {target_url}', shell=True)
                    logger.info("Opened default browser with start command")
                except Exception as e:
                    logger.error(f"Failed to open default browser: {e}")
                    return ActionResult.failure_result(f"Could not open browser: {e}")
            
            # Wait for browser to open and load
            logger.info("Waiting for browser to initialize...")
            time.sleep(0.5)
            
            return ActionResult.success_result("Browser opened successfully")
            
        except Exception as e:
            logger.error(f"Error opening browser: {e}")
            return ActionResult.failure_result(f"Failed to open browser: {e}", error=e)
    
    def _navigate_to_trivia(self, trivia_name: str = None) -> ActionResult:
        """Navigate to a specific trivia page or the main trivia page"""
        try:
            if trivia_name:
                logger.info(f"Navigating to {trivia_name} trivia page...")
                trivia_data = self.trivia_database.get(trivia_name)
                if not trivia_data:
                    return ActionResult.failure_result(f"Trivia {trivia_name} not found in database")
                
                url_path = trivia_data.get('url_path')
                if not url_path:
                    return ActionResult.failure_result(f"No url_path found for trivia {trivia_name}")
                
                trivia_url = f"https://www.wizard101.com/quiz/trivia/game/{url_path}"
            else:
                logger.info("Navigating to main trivia page...")
                # Default to KingsIsle trivia if no specific trivia requested
                trivia_url = "https://www.wizard101.com/quiz/trivia/game/kingsisle-trivia"
            
            # Take a screenshot of current state
            screenshot = self.screenshot_manager.take_screenshot()
            if screenshot is not None:
                self.screenshot_manager.save_screenshot(screenshot, "chrome_before_navigation")
            
            # Use pyautogui to navigate to the URL
            import pyautogui
            
            # Click on address bar (Ctrl+L)
            if self.trivia_window and chrome_handle() != self.trivia_window:
                return ActionResult.failure_result("Original trivia window unavailable")
            pyautogui.hotkey('ctrl', 'l')
            time.sleep(0.1)
            
            # Type the URL
            pyautogui.write(trivia_url)
            time.sleep(0.1)
            
            # Press Enter to navigate
            pyautogui.press('enter')
            
            logger.info(f"Navigated to: {trivia_url}")
            
            # Wait for page to load and take screenshot
            time.sleep(1.0)
            screenshot = self.screenshot_manager.take_screenshot()
            if screenshot is not None:
                self.screenshot_manager.save_screenshot(screenshot, "trivia_page_loaded")
            
            return ActionResult.success_result(f"Successfully navigated to {trivia_name or 'main trivia'} page")
            
        except Exception as e:
            logger.error(f"Error navigating to trivia page: {e}")
            return ActionResult.failure_result(f"Failed to navigate to trivia page: {e}", error=e)
    
    def _wait_for_w101_logo(self) -> ActionResult:
        result = self._interact_with_element("W101_LOGO", action="wait")
        if not result.success and not self.manual_login and self.startup.recover(chrome_handle()):
            return self._interact_with_element("W101_LOGO", action="wait")
        return result
    
    def notify_captcha(self):
        print("Complete the CAPTCHA in Chrome. Keep the trivia tab in front. "
              "The bot will finish login when the check clears.", flush=True)

    def _wait_for_chrome(self, handle=None):
        """Never type just because the logo is visible behind another window."""
        logger.warning("Waiting for the original Chrome window")
        for _ in range(240):
            current = chrome_handle()
            if current and (handle is None or current == handle):
                logger.info("Original Chrome window is back")
                return current
            time.sleep(.5)
        return None

    def _handle_login_if_needed(self) -> ActionResult:
        """Only manual mode requests READY. Automatic mode waits on Chrome itself."""
        handle = chrome_handle()
        if self.manual_login:
            if not self.confirm_login():
                return ActionResult.failure_result("Manual sign-in canceled")
            time.sleep(5)
            logger.info("Checking sign-in after confirmation")
            state = wait_for_session(handle, None)
            source = "operator_confirmation"
        else:
            if not handle:
                handle = self._wait_for_chrome()
            if handle:
                handle = wait_for_login_window(handle, initial=True)
            if not handle:
                logger.warning("Sign-in verification stopped (chrome_not_foreground)")
                return ActionResult.failure_result("Original trivia window unavailable",
                                                   data={"authenticated": False})
            recovery = self.startup or AdblockRecovery()
            tab_id = remember_tab(handle)
            if recovery.restored and recovery.tab_id != tab_id:
                return ActionResult.failure_result("Original Trivia tab unavailable")
            recovery.tab_id = tab_id
            try:
                username, password = credentials(config)
            except AccountError as error:
                logger.error("Wizard101 account unavailable")
                return ActionResult.failure_result(str(error))
            try:
                template = config.get_trivia_template_path("login_field.png")
                auth = try_image_login(username, password, template, handle, recovery=recovery)
                # Only this preflight result guarantees no input was sent.
                # Generic focus loss during typing must never restart sign-in.
                if auth["reason"] == "chrome_not_foreground" and wait_for_login_window(handle):
                    auth = try_image_login(username, password, template, handle, recovery=recovery)
            finally:
                del password
            source = auth["reason"]
            if "failure_stage" in auth:
                logger.warning("Automatic sign-in stopped: stage=%s category=%s",
                               auth["failure_stage"], auth["error_category"])

            def check_session(**options):
                if recovery.attempted and not recovery.restored:
                    return "wrong_page"
                state = wait_for_session(handle, username, **options)
                if state == "wrong_page" and recovery.recover(handle):
                    # A login click may have reached the site. Verify only.
                    return wait_for_session(handle, username)
                return state

            if source == "image_login_submitted":
                logger.info("Clicked first Login")
                state = check_session()
                if state == "captcha":
                    logger.info("Waiting for manual sign-in (captcha)")
                    self.notify_captcha()
                    state = check_session(allow_submit=True)
            elif source == "image_login_stopped" and auth.get("failure_stage") == "image_form_discovery":
                # The form can be absent when this account is already signed in.
                state = check_session()
            else:
                state = source

        if state == "verified":
            tab_id = remember_tab(handle)
            if not self.manual_login and recovery.restored and tab_id != recovery.tab_id:
                return ActionResult.failure_result("Original Trivia tab unavailable")
            self.trivia_window = handle
            self.trivia_tab_id = tab_id
            self.quiz_history = None if self.manual_login else QuizHistory(username, self.trivia_database)
            logger.info("Trivia sign-in verified")
            return ActionResult.success_result(
                "Confirmed account and trivia page", data={"authenticated": True,
                "authentication_source": source, "url_verified": True})
        logger.warning("Sign-in verification stopped (%s)", state)
        return ActionResult.failure_result(
            "Sign-in could not be verified on the trivia page. No quizzes started.",
            data={"authenticated": False, "reason": state})

    def _load_trivia_database(self) -> dict:
        """Load trivia database from YAML file"""
        try:
            trivia_db_path = "config/trivia_database.yaml"
            if not os.path.exists(trivia_db_path):
                logger.warning(f"Trivia database file not found: {trivia_db_path}")
                return {}
            
            with open(trivia_db_path, encoding="utf-8") as file:
                data = yaml.safe_load(file)
                return data.get('trivias', {})
                
        except Exception as e:
            logger.error(f"Error loading trivia database: {e}")
            return {}
    
    def _find_and_complete_single_trivia(self, completed_trivias: set, skipped_trivias: set) -> ActionResult:
        """Never interpret missing UI, errors, or human checks as completed quizzes."""
        for name in self.trivia_database:
            if name in completed_trivias or name in skipped_trivias:
                continue
            # Confirmation may have come from outside Chrome. Do not send
            # navigation keys to the launcher or another foreground window.
            if self.trivia_window and chrome_handle() != self.trivia_window:
                logger.warning("Waiting for the original Chrome window")
                for _ in range(120):
                    time.sleep(0.5)
                    if chrome_handle() == self.trivia_window:
                        break
                else:
                    return ActionResult.failure_result("Original trivia window unavailable")
            logger.info("Opening quiz %d of %d", len(completed_trivias) + 1,
                        min(DAILY_LIMIT, len(self.trivia_database)))
            result = self._navigate_to_trivia(name)
            if not result.success:
                return result
            result = self._interact_with_element("TRIVIA_BANNER", action="wait")
            if not result.success:
                return ActionResult.failure_result(
                    "Quiz page not recognized. Check login, page layout, or human verification; stopped",
                    data={"needs_human": True, "trivia_name": name})
            result = self._complete_single_trivia(name)
            if not result.success and (result.data or {}).get("changed_after_next"):
                # Once per quiz, only between questions. Never retry a click,
                # results submission or claim. The original stays unfinished.
                pending = {key: quiz for key, quiz in self.trivia_database.items()
                           if key not in completed_trivias and key not in skipped_trivias}
                active = pending_quiz(self.trivia_window, self.trivia_tab_id, pending)
                if active is not None and active != name:
                    logger.info("Quiz changed after Next. Rechecking verified pending quiz: %s", active)
                    name = active
                    result = self._complete_single_trivia(name)
            if not result.success or (result.data or {}).get("reward_unavailable"):
                return result
            return ActionResult.success_result("Quiz flow confirmed", data={"trivia_name": name})
        return ActionResult.success_result("All configured quizzes processed", data={"exhausted": True})

    def _complete_single_trivia(self, trivia_name: str) -> ActionResult:
        """Read via UIA, confirm each selection and claim only after Get My Results."""
        quiz = self.trivia_database.get(trivia_name)
        if not quiz or not quiz.get("questions") or not quiz.get("url_path"):
            return ActionResult.failure_result("Trivia reader stopped (unknown)")
        previous = None
        try:
            reader = ChromeQuiz(self.trivia_window, quiz_url(quiz))
            for number in range(1, 13):
                self.current_question_count = number
                logger.info("Reading trivia question %d", number)
                try:
                    match, _, _, match_ms = wait_for_question(
                        reader, quiz["questions"], previous, number)
                except ReadError as error:
                    if previous and str(error) == "page":
                        return ActionResult.failure_result(
                            "Trivia reader stopped (page)", data={"changed_after_next": True})
                    raise

                def check_target():
                    reader.verify_target(match, quiz["questions"], previous, number)

                if match.already_checked:
                    logger.info("Resuming a verified trivia selection")
                else:
                    mouse.click(*match.target, guard=check_target, delay=0,
                                speed=self.QUIZ_MOUSE_SPEED, pause_after=False)
                    logger.info("Trivia match: visible=%d match_ms=%d", len(match.choices), match_ms)
                question, scans, scan_ms, ready_ms = wait_for_question(
                    reader, quiz["questions"], previous, number, selected=match)
                # The selection scan already located Next or Get My Results.
                # Use that exact button and verify it again after the glide.
                x, y = question.button_center
                mouse.click(x, y, guard=lambda: reader.verify_submit(question, x, y),
                            delay=0, speed=self.QUIZ_MOUSE_SPEED, pause_after=False)
                if not match.already_checked:
                    logger.info("Trivia selection: scans=%d scan_ms=%d ready_ms=%d",
                                scans, scan_ms, ready_ms)
                if question.final:
                    if number < 12:
                        logger.info("Submitted resumed trivia results after %d questions", number)
                    break
                previous = question.text
            else:
                return ActionResult.failure_result("Trivia reader stopped (incomplete)")
        except ReadError as error:
            return ActionResult.failure_result(f"Trivia reader stopped ({error})")
        except Exception as error:
            # UIA exceptions can include names of controls or private page text.
            logger.warning("Trivia reader exception (%s)", type(error).__name__)
            return ActionResult.failure_result("Trivia reader stopped (provider)")
        return self._handle_reward_claiming()

    def confirm_reward(self, visible):
        """Terminal fallback. The desktop supplies its own interruptible prompt."""
        if not sys.stdin or not sys.stdin.isatty():
            return None
        print("Check the reward in Chrome and complete any CAPTCHA yourself.")
        try:
            reply = input("Only after receiving the reward, type COLLECTED. Anything else stops: ")
        except EOFError:
            return None
        return "manual" if reply.strip() == "COLLECTED" else None

    def _reward_confirmation(self):
        def visible():
            if self.trivia_window and chrome_handle() != self.trivia_window:
                return False
            return self._interact_with_element("TAKE_ANOTHER_QUIZ", action="check").success

        # Slow pages, verification and a different final screen all look like
        # a missing button. Never retry a claim or infer credit from its absence.
        for _ in range(10):
            if visible():
                return "screen"
            time.sleep(0.4)
        return self.confirm_reward(visible)

    def _handle_reward_claiming(self) -> ActionResult:
        """Handle the reward claiming process after trivia completion"""
        try:
            logger.info("Starting reward claiming process...")
            
            # Wait for and click the first claim reward button
            result = self._interact_with_element("CLAIM_REWARD_1", action="click")
            if not result.success:
                if (self.trivia_window and chrome_handle() == self.trivia_window
                        and self._interact_with_element("COME_BACK", action="check").success):
                    return ActionResult.success_result("No reward available", data={"reward_unavailable": True})
                return ActionResult.failure_result("First reward button not confirmed")
            logger.info("Clicked first reward button")
            
            # Wait for and click the second claim reward button
            result = self._interact_with_element("CLAIM_REWARD_2", action="click")
            if not result.success:
                return ActionResult.failure_result("Second reward button not confirmed")
            logger.info("Clicked second reward button")
            
            confirmation = self._reward_confirmation()
            if confirmation not in ("screen", "manual"):
                return ActionResult.failure_result(
                    "Reward flow not confirmed. Complete any human verification manually; stopped",
                    data={"needs_human": True, "reward_verified": False})
            if confirmation == "manual":
                logger.info("Reward confirmed by user")
            return ActionResult.success_result("Reward flow completed; balance unverified", data={
                "reward_flow_confirmed": True, "reward_balance_verified": False,
                "confirmation": confirmation})
            
        except Exception as e:
            logger.error(f"Error in reward claiming process: {e}")
            return ActionResult.failure_result(f"Reward claiming failed: {e}", error=e)
