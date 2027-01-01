"""
Enter game automation module
Handles entering the game from any state (fresh startup or already running)
"""
import os
import time
import cv2
import numpy as np
import pyautogui
from PIL import ImageGrab
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import BoundingBox, ElementSearchCriteria, ElementType, DetectionMethod
from src.utils.game_session import detect_game, game_area
from src.utils.game_ownership import remember_client
from src.utils.wizard_reader import selected_wizard_matches
from src.wizard_profiles import EXPECTED_ENV
from src.utils.crown_shop import ShopBlocked, dismiss_crown_shop
from src.utils.logger import logger
from src.constants import AssetPaths
from config import config

class EnterGameAutomation(AutomationBase):
    """Handles entering Wizard101 game from any state"""
    
    def __init__(self, ui_detector, *, selection_only=False):
        super().__init__(ui_detector)
        self.selection_only = selection_only
        self.startup_session = None
        self.starting_patcher = None
        self.run_wizard = self.report_book = None
        self.report_switch = logger.info
    
    def execute(self) -> ActionResult:
        """Execute enter game automation workflow"""
        self.startup_session = None
        try:
            logger.info("Starting enter game automation")
            
            if self.selection_only:
                return self.wait_and_click_play_button()

            # Use the initial state passed from bot framework
            if self.initial_game_state:
                if self.run_wizard:
                    return self.resume_game(detect_game())
                logger.info("Game is already running - checking for crown shop and spellbook")
                return self._handle_already_running_game()
            else:
                logger.info("Game not running - performing fresh startup")
                return self._handle_fresh_startup()
            
        except Exception as e:
            return ActionResult.failure_result("Enter game automation failed", error=e)
    
    def _enter_profile(self, session, *, already_playing=False):
        from src.automation.wizard_switch import enter_profile
        try:
            enter_profile(session, self.run_wizard, self.check_cancel, self.report_switch, self.report_book,
                          already_playing=already_playing)
        except Exception as exc:
            logger.error("Wizard switch stopped: %s", exc)
            return ActionResult.failure_result("Wizard switch stopped", error=exc)
        return ActionResult.success_result("Launcher wizard verified", data={"verified": True})

    def resume_game(self, session) -> ActionResult:
        """An open client may be loading, at the title, selecting a wizard, or in game."""
        self.startup_session = session
        templates = AssetPaths.GameTemplates

        def marker(name, image):
            return ElementSearchCriteria(
                name=name, element_type=ElementType.IMAGE,
                template_path=config.get_game_template_path(image),
                confidence_threshold=0.8, detection_methods=[DetectionMethod.TEMPLATE])

        book = marker("spellbook", templates.SPELLBOOK)
        title = marker("title_screen", templates.TITLE_SCREEN)
        play = marker("play_button", templates.PLAY_BUTTON)
        title_handled = play_handled = False
        for poll in range(120):
            self.check_cancel()
            if not session.in_front():
                return ActionResult.failure_result("Wizard101 window unavailable")
            if self.ui_detector.find_element(book, silent=True):
                if not session.in_front():
                    return ActionResult.failure_result("Wizard101 window unavailable")
                if self.run_wizard:
                    return self._enter_profile(session, already_playing=poll == 0)
                return self._handle_already_running_game(book_visible=True)
            if not play_handled:
                button = self.ui_detector.find_element(play, silent=True)
                if button:
                    if not session.in_front():
                        return ActionResult.failure_result("Wizard101 window unavailable")
                    if self.run_wizard:
                        return self._enter_profile(session)
                    if not selected_wizard_matches(session):
                        return ActionResult.failure_result("Check the selected wizard against your launcher profile.")
                    logger.info("Entering selected wizard")
                    result = self.click_element(button)
                    if not result.success:
                        return result
                    play_handled = True
                elif not title_handled and self.ui_detector.find_element(title, silent=True):
                    if not session.in_front():
                        return ActionResult.failure_result("Wizard101 window unavailable")
                    logger.info("Continuing from Wizard101 title screen")
                    result = self.press_spacebar()
                    if not result.success:
                        return result
                    title_handled = True
            time.sleep(0.5)
        return ActionResult.failure_result("Wizard101 game screen unrecognized")

    def _handle_already_running_game(self, *, book_visible=False) -> ActionResult:
        """Handle case where game is already running"""
        try:
            if not book_visible:
                result = self.wait_for_spellbook()
                if not result.success:
                    return result
            
            # Check for crown shop and close it if present (only after confirming we're in the game)
            result = self._check_and_close_crown_shop()
            if not result.success:
                return result
            
            logger.info("Successfully entered already running game")
            return ActionResult.success_result("Successfully entered already running game")
            
        except Exception as e:
            return ActionResult.failure_result("Failed to handle already running game", error=e)
    
    def _handle_fresh_startup(self) -> ActionResult:
        """Handle fresh game startup from launcher"""
        try:
            result = self.wait_and_click_play_button()
            if not result.success:
                return result
            if (result.data or {}).get("verified"):
                return result
            if not (result.data or {}).get("book_visible"):
                result = self.wait_for_spellbook()
                if not result.success:
                    return result

            # Check for crown shop and close it if present (only after confirming we're in the game)
            result = self._check_and_close_crown_shop()
            if not result.success:
                return result
            
            logger.info("Successfully completed fresh game startup")
            return ActionResult.success_result("Successfully completed fresh game startup")
            
        except Exception as e:
            return ActionResult.failure_result("Failed to handle fresh startup", error=e)
    
    def _check_and_close_crown_shop(self) -> ActionResult:
        """Allow the startup overlay to arrive after the spellbook."""
        try:
            dismiss_crown_shop(self.check_cancel, session=self.startup_session, polls=6)
            return ActionResult.success_result("Crown Shop clear")
        except ShopBlocked as error:
            logger.warning("%s", error)
            return ActionResult.failure_result(str(error), error=error)

    def press_spacebar(self) -> ActionResult:
        """Press spacebar to proceed from title screen"""
        try:
            logger.info("Pressing spacebar to proceed from title screen...")
            pyautogui.press('space')
            # The character screen is detected by the following wait.
            return ActionResult.success_result("Spacebar pressed successfully")
        except Exception as e:
            logger.error(f"Failed to press spacebar: {e}")
            return ActionResult.failure_result("Failed to press spacebar", error=e)
    
    def _startup_markers(self, area, skip_until):
        """Check the HUD and Play against one frame before deciding whether to tap."""
        x, y, width, height = area
        image = ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True)
        frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)

        def marker(name, image_name, threshold=0.8):
            criteria = ElementSearchCriteria(
                name=name, element_type=ElementType.IMAGE, region=BoundingBox(*area),
                template_path=config.get_game_template_path(image_name),
                confidence_threshold=threshold, detection_methods=[DetectionMethod.TEMPLATE])
            return self.ui_detector.template_matcher.find_in_frame(frame, criteria)

        templates = AssetPaths.GameTemplates
        if marker("spellbook", templates.SPELLBOOK):
            return "in_game", None
        button = marker("play_button", templates.PLAY_BUTTON, 0.7)
        if button:
            return "selection", button
        if time.monotonic() < skip_until or marker("title_screen", templates.TITLE_SCREEN):
            return "advance", None
        return "wait", None

    def wait_and_click_play_button(self, timeout: float = 90.0) -> ActionResult:
        """After patcher Play, skip the intros until character selection is visible."""
        started = time.monotonic()
        session = None
        taps = 0
        # A Space queued during a fade can press Play on the highlighted
        # wizard before the profile check. Only advance a verified title once.
        guarded_selection = self.selection_only or bool(self.run_wizard or os.getenv(EXPECTED_ENV))
        while time.monotonic() - started < timeout:
            self.check_cancel()
            tick = time.monotonic()
            if session is None:
                candidate = detect_game()
                # Remember the child even if its window never gains focus.
                if self.starting_patcher and candidate.kind == "client":
                    if not remember_client(candidate, self.starting_patcher):
                        logger.warning("Could not remember the new Wizard101 client for Play All")
                    self.starting_patcher = None
                area = game_area(candidate)
                if not area or min(area[2:]) <= 0:
                    time.sleep(0.2)
                    continue
                session = candidate
                self.startup_session = session
                skip_until = 0 if guarded_selection else tick + 30.0
                logger.info("Skipping Wizard101 intro screens")
            else:
                area = game_area(session)
                if not area:
                    return ActionResult.failure_result("Wizard101 window unavailable")

            state, button = self._startup_markers(area, skip_until)
            current = game_area(session)
            if not current:
                return ActionResult.failure_result("Wizard101 window unavailable")
            if current != area:
                continue  # Resolution changed while loading. Discard the stale frame.
            if state in ("in_game", "selection") and self.run_wizard and not self.selection_only:
                return self._enter_profile(session)
            if state == "in_game":
                if self.selection_only:
                    return ActionResult.failure_result("Wizard101 is already in the world")
                return ActionResult.success_result("Already in game", data={"book_visible": True})
            if state == "selection":
                if self.selection_only:
                    logger.info("Waiting for wizard selection")
                    return ActionResult.success_result("Character selection ready")
                if not selected_wizard_matches(session):
                    return ActionResult.failure_result("Check the selected wizard against your launcher profile.")
                logger.info("Play button detected - clicking it (%.1fs after launch, %d Space taps)",
                            time.monotonic() - started, taps)
                return self.click_element(button)
            if state == "advance" and (not guarded_selection or not taps):
                pyautogui.press("space")
                taps += 1
            time.sleep(max(0, 0.45 - (time.monotonic() - tick)))

        if session is None:
            return ActionResult.failure_result("Wizard101 window unavailable")
        logger.warning("Play button not found within timeout")
        return ActionResult.failure_result("Play button not found - game may not have loaded")

    def wait_for_spellbook(self, timeout: float = 60.0) -> ActionResult:
        """Wait for spellbook to appear on screen (verify we're in the game)"""
        try:
            logger.info("Waiting for spellbook to appear (indicating we're in the game)...")
            
            # Define search criteria for the spellbook
            spellbook_criteria = ElementSearchCriteria(
                name="spellbook",
                element_type=ElementType.IMAGE,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.SPELLBOOK),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Spellbook icon indicating we are in the game"}
            )
            
            # Wait for the spellbook to appear
            result = self.wait_for_element(spellbook_criteria, timeout=timeout, check_interval=0.5)
            
            if result.success:
                logger.info("Spellbook detected successfully - confirmed we are in the game")
                return ActionResult.success_result("Spellbook detected - game verification successful")
            else:
                logger.warning("Spellbook not found within timeout")
                return ActionResult.failure_result("Spellbook not found - game verification failed")
                
        except Exception as e:
            logger.error(f"Failed to wait for spellbook: {e}")
            return ActionResult.failure_result("Failed to wait for spellbook", error=e)
