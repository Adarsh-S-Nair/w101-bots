"""
Generic housing navigation automation module
Handles navigation to housing/castles after game verification
"""
import time
import pyautogui
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import BoundingBox, ElementSearchCriteria, ElementType, DetectionMethod
from src.utils.game_capture import observe_window
from src.utils.crown_shop import ShopBlocked, dismiss_crown_shop
from src.utils import mouse
from src.utils.logger import logger
from src.constants import AssetPaths
from config import config

class HousingNavigationAutomation(AutomationBase):
    """Handles generic navigation to housing/castles in Wizard101"""

    click_speed = 3.0
    
    def __init__(self, ui_detector, house_type="red_barn_farm"):
        super().__init__(ui_detector)
        self.house_type = house_type
    
    def execute(self) -> ActionResult:
        """Execute housing navigation automation workflow"""
        try:
            logger.info("Starting housing navigation automation")
            
            # Check if player is already in the house
            result = self.check_if_already_in_house()
            if not result.success:
                return result
            
            # If we're already in house, handle the house navigation flow
            if result.data and result.data.get('already_in_house', False):
                logger.info("Player is already in house, executing house navigation flow")
                return self.execute_house_navigation_flow()
            
            # Press 'b' key to open housing menu
            result = self.press_b_key()
            if not result.success:
                return result
            
            # Wait for housing navigation to appear and click it
            result = self.wait_and_click_housing_nav()
            if not result.success:
                return result
            
            # Wait for castles to appear and click it
            result = self.wait_and_click_castles()
            if not result.success:
                return result
            
            # Wait for the specified house to appear and click it
            result = self.wait_and_click_house()
            if not result.success:
                return result
            
            # Handle equip/unequip logic for red barn farm
            result = self.handle_equip_unequip()
            if not result.success:
                return result
            
            # Click go home button after confirming red barn farm is equipped
            result = self.click_go_home()
            if not result.success:
                return result
            
            logger.info("Housing navigation automation completed successfully")
            return ActionResult.success_result("Housing navigation automation completed successfully")
            
        except Exception as e:
            return ActionResult.failure_result("Housing navigation automation failed", error=e)
    
    def execute_house_selection_only(self) -> ActionResult:
        """Execute only house selection without navigating to front of house (for farming bot)"""
        try:
            logger.info("Starting house selection only automation")
            
            # Check if player is already in the house
            result = self.check_if_already_in_house()
            if not result.success:
                return result
            
            # If we're already in house, just return success (no need to navigate to front)
            if result.data and result.data.get('already_in_house', False):
                logger.info("Player is already in house, no additional navigation needed")
                return ActionResult.success_result("Player is already in house")
            
            # Press 'b' key to open housing menu
            result = self.press_b_key()
            if not result.success:
                return result
            
            # Wait for housing navigation to appear and click it
            result = self.wait_and_click_housing_nav()
            if not result.success:
                return result
            
            # Wait for castles to appear and click it
            result = self.wait_and_click_castles()
            if not result.success:
                return result
            
            # Wait for the specified house to appear and click it
            result = self.wait_and_click_house()
            if not result.success:
                return result
            
            # Handle equip/unequip logic for red barn farm
            result = self.handle_equip_unequip()
            if not result.success:
                return result
            
            # Click go home button after confirming red barn farm is equipped
            result = self.click_go_home()
            if not result.success:
                return result
            
            logger.info("House selection automation completed successfully")
            return ActionResult.success_result("House selection automation completed successfully")
            
        except Exception as e:
            return ActionResult.failure_result("House selection automation failed", error=e)
    
    def press_b_key(self) -> ActionResult:
        """Press the 'b' key to open housing menu"""
        try:
            logger.info("Pressing 'b' key to open housing menu...")
            
            # Press 'b' key
            pyautogui.press('b')
            
            logger.info("'b' key pressed successfully")
            return ActionResult.success_result("'b' key pressed successfully")
            
        except Exception as e:
            return ActionResult.failure_result("Failed to press 'b' key", error=e)
    
    def _wait_for_housing_menu(self, criteria, key, timeout, interval):
        """Recover a menu key swallowed by a late shop, without toggling an open menu."""
        deadline = time.monotonic() + timeout
        cleared = retry_at = None
        while time.monotonic() < deadline:
            self.check_cancel()
            element = self.ui_detector.find_element(criteria, silent=True)
            if element:
                return ActionResult.success_result("Housing menu ready", data={"element": element})
            if cleared is None:
                cleared = dismiss_crown_shop(self.check_cancel)
                if cleared is not None:
                    # The Backpack may already have opened underneath the shop.
                    retry_at = time.monotonic() + .6
                    deadline = max(deadline, retry_at + 2)
            elif retry_at is not None and time.monotonic() >= retry_at:
                self.check_cancel()
                if not cleared.current():
                    raise ShopBlocked("Wizard101 window unavailable")
                logger.info("Reopening housing menu after Crown Shop")
                pyautogui.press(key)
                retry_at = None
            time.sleep(interval)
        return ActionResult.failure_result("Housing menu not found within timeout")

    def wait_and_click_housing_nav(self, timeout: float = 30.0) -> ActionResult:
        """Wait for housing navigation to appear and click it"""
        try:
            logger.info("Waiting for housing navigation to appear...")
            
            # Define search criteria for housing navigation
            housing_nav_criteria = ElementSearchCriteria(
                name="housing_nav",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.HOUSING_NAV),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Housing navigation button"}
            )
            
            # Wait for the housing navigation to appear
            result = self._wait_for_housing_menu(housing_nav_criteria, "b", timeout, .12)
            
            if not result.success:
                logger.warning("Housing navigation not found within timeout")
                return ActionResult.failure_result("Housing navigation not found within timeout")
            
            logger.info("Housing navigation detected successfully")
            
            # Click the housing navigation button
            click_result = self.click_element(result.data["element"], delay=.06)
            
            if click_result.success:
                logger.info("Housing navigation clicked successfully")
                return ActionResult.success_result("Housing navigation clicked successfully")
            else:
                logger.error("Failed to click housing navigation")
                return ActionResult.failure_result("Failed to click housing navigation")
                
        except ShopBlocked as error:
            logger.warning("%s", error)
            return ActionResult.failure_result(str(error))
        except Exception as e:
            return ActionResult.failure_result("Failed to wait for and click housing navigation", error=e)
    
    def wait_and_click_castles(self, timeout: float = 30.0) -> ActionResult:
        """Wait for castles to appear and click it"""
        try:
            logger.info("Waiting for castles to appear...")
            
            # Define search criteria for castles
            castles_criteria = ElementSearchCriteria(
                name="castles",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.CASTLES),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Castles button"}
            )
            
            # Wait for the castles to appear
            result = self.wait_for_element(castles_criteria, timeout=timeout, check_interval=.12)
            
            if not result.success:
                logger.warning("Castles not found within timeout")
                return ActionResult.failure_result("Castles not found within timeout")
            
            logger.info("Castles detected successfully")
            
            # Click the castles button
            click_result = self.click_element(result.data["element"], delay=.06)
            
            if click_result.success:
                logger.info("Castles clicked successfully")
                return ActionResult.success_result("Castles clicked successfully")
            else:
                logger.error("Failed to click castles")
                return ActionResult.failure_result("Failed to click castles")
                
        except Exception as e:
            return ActionResult.failure_result("Failed to wait for and click castles", error=e)
    
    def wait_and_click_house(self, timeout: float = 30.0) -> ActionResult:
        """Wait for the specified house text to appear and click it"""
        try:
            logger.info(f"Waiting for {self.house_type} text to appear...")
            
            # Get the appropriate template path based on house type
            template_path = self._get_house_template_path()
            if not template_path:
                return ActionResult.failure_result(f"Unknown house type: {self.house_type}")
            
            # Define search criteria for the house with lower confidence threshold
            # to handle background color variations (selected vs unselected state)
            house_criteria = ElementSearchCriteria(
                name=self.house_type,
                element_type=ElementType.TEXT,
                template_path=template_path,
                confidence_threshold=0.6,  # Reduced from 0.8 to handle background color variations
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": f"{self.house_type} text to click on"}
            )
            
            # Wait for the house text to appear
            result = self.wait_for_element(house_criteria, timeout=timeout, check_interval=.12)
            
            if not result.success:
                return result

            logger.info(f"{self.house_type} text detected successfully")
            
            # Click the house text
            click_result = self.click_element(result.data["element"], delay=.06)
            
            if click_result.success:
                logger.info(f"{self.house_type} clicked successfully")
                return ActionResult.success_result(f"{self.house_type} clicked successfully")
            else:
                logger.error(f"Failed to click {self.house_type}")
                return ActionResult.failure_result(f"Failed to click {self.house_type}")
                
        except Exception as e:
            logger.error(f"Failed to wait for and click {self.house_type}: {e}")
            return ActionResult.failure_result(f"Failed to wait for and click {self.house_type}", error=e)
    
    def _get_house_template_path(self) -> str:
        """Get the template path for the specified house type"""
        house_templates = {
            "red_barn_farm": AssetPaths.GameTemplates.RED_BARN_FARM,
            "wysteria_villa": AssetPaths.GameTemplates.WYSTERIA_VILLA
        }
        
        if self.house_type in house_templates:
            return config.get_game_template_path(house_templates[self.house_type])
        
        return None
    
    def test_house_detection(self, confidence_levels: list = [0.8, 0.6, 0.4, 0.2]) -> ActionResult:
        """Test house detection with different confidence levels for debugging"""
        try:
            logger.info(f"Testing {self.house_type} detection with different confidence levels...")
            
            template_path = self._get_house_template_path()
            if not template_path:
                return ActionResult.failure_result(f"Unknown house type: {self.house_type}")
            
            for confidence in confidence_levels:
                logger.info(f"Testing with confidence threshold: {confidence}")
                
                test_criteria = ElementSearchCriteria(
                    name=f"{self.house_type}_test_{confidence}",
                    element_type=ElementType.TEXT,
                    template_path=template_path,
                    confidence_threshold=confidence,
                    detection_methods=[DetectionMethod.TEMPLATE],
                    metadata={"description": f"{self.house_type} test detection at {confidence}"}
                )
                
                # Quick check without waiting
                if self.ui_detector.is_element_present(test_criteria):
                    logger.info(f"✓ {self.house_type} detected with confidence {confidence}")
                    return ActionResult.success_result(f"House detected with confidence {confidence}", data={'confidence': confidence})
                else:
                    logger.info(f"✗ {self.house_type} not detected with confidence {confidence}")
            
            return ActionResult.failure_result(f"{self.house_type} not detected with any confidence level")
            
        except Exception as e:
            logger.error(f"Failed to test house detection: {e}")
            return ActionResult.failure_result("Failed to test house detection", error=e)
    
    def handle_equip_unequip(self, timeout: float = 10.0) -> ActionResult:
        """Handle equip/unequip logic for red barn farm"""
        try:
            logger.info("Checking for equip/unequip status...")
            
            # First check for unequip button (indicates already equipped)
            unequip_criteria = ElementSearchCriteria(
                name="unequip",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.UNEQUIP),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Unequip button indicating red barn farm is equipped"}
            )
            
            equip_criteria = ElementSearchCriteria(
                name="equip",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.EQUIP),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Equip button to equip red barn farm"}
            )
            
            # The selected house can take a few frames to update. Either
            # button can appear late, including when the house is equipped.
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if self.ui_detector.is_element_present(unequip_criteria):
                    logger.info("Red barn farm is already equipped (unequip button found)")
                    return ActionResult.success_result("Red barn farm is already equipped")
                equip = self.ui_detector.find_element(equip_criteria, silent=True)
                if equip:
                    logger.info("Equip button detected successfully")
                    return self.click_element(equip, delay=.06)
                time.sleep(.12)
            return ActionResult.failure_result("Could not confirm house equip status")

        except Exception as e:
            logger.error(f"Failed to handle equip/unequip logic: {e}")
            return ActionResult.failure_result("Failed to handle equip/unequip logic", error=e)
    
    def click_go_home(self, timeout: float = 10.0) -> ActionResult:
        """Click the go home button after confirming red barn farm is equipped"""
        try:
            logger.info("Looking for go home button...")
            
            # Define search criteria for go home button
            go_home_criteria = ElementSearchCriteria(
                name="go_home",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.GO_HOME),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Go home button to return to the game world"}
            )
            
            # Wait for go home button to appear
            result = self.wait_for_element(go_home_criteria, timeout=timeout, check_interval=.12)
            
            if not result.success:
                logger.warning("Go home button not found within timeout")
                return ActionResult.failure_result("Go home button not found - cannot return to game world")
            
            logger.info("Go home button detected successfully")
            
            # Click the go home button
            click_result = self.click_element(result.data["element"], delay=.06)
            
            if not click_result.success:
                logger.error("Failed to click go home button")
                return ActionResult.failure_result("Failed to click go home button")
            
            logger.info("Go home button clicked successfully - waiting for navigation to complete")
            
            # Wait for spellbook to disappear (indicates loading screen)
            result = self.wait_for_spellbook_disappear()
            if not result.success:
                return result
            
            # Wait for spellbook to reappear (indicates successful navigation to house)
            result = self.wait_for_spellbook_reappear()
            if not result.success:
                return result
            
            logger.info("Successfully navigated to house - spellbook reappeared")
            return ActionResult.success_result("Successfully returned to game world and navigated to house")
                
        except Exception as e:
            logger.error(f"Failed to click go home button: {e}")
            return ActionResult.failure_result("Failed to click go home button", error=e)
    
    def wait_for_spellbook_disappear(self, timeout: float = 15.0) -> ActionResult:
        """Wait for spellbook to disappear after clicking go home (indicates loading screen)"""
        try:
            logger.info("Waiting for spellbook to disappear (loading screen)...")
            
            # Define search criteria for spellbook
            spellbook_criteria = ElementSearchCriteria(
                name="spellbook",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.SPELLBOOK),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Spellbook button that should disappear during loading"}
            )
            
            # Wait for spellbook to disappear
            start_time = time.time()
            while time.time() - start_time < timeout:
                if not self.ui_detector.is_element_present(spellbook_criteria):
                    logger.info("Spellbook disappeared - loading screen detected")
                    return ActionResult.success_result("Spellbook disappeared - loading screen detected")
                
                time.sleep(.12)
            
            logger.warning("Spellbook did not disappear within timeout")
            return ActionResult.failure_result("Spellbook did not disappear within timeout - navigation may have failed")
            
        except Exception as e:
            logger.error(f"Failed to wait for spellbook to disappear: {e}")
            return ActionResult.failure_result("Failed to wait for spellbook to disappear", error=e)
    
    def _farm_entrance(self, frame):
        """Confirm actual arrival before starting a timed walk with the book hidden."""
        if self.house_type != "red_barn_farm" or frame is None or frame.area[2:] != (3440, 1440):
            return False
        from src.navigation.garden import entrance, farm_controls
        return farm_controls(frame) and entrance(frame) and frame.current()

    def wait_for_spellbook_reappear(self, timeout: float = 30.0) -> ActionResult:
        """Wait for the world HUD, even when a toast covers the spellbook."""
        try:
            logger.info("Waiting for spellbook to reappear...")
            book = self._button("spellbook", AssetPaths.GameTemplates.SPELLBOOK)
            previous = None

            def ready():
                nonlocal previous
                last, previous = previous, None
                if self.ui_detector.find_element(book, silent=True):
                    return True
                status, frame = observe_window()
                if status == "focused" and self._farm_entrance(frame):
                    previous = (frame.window, frame.area)
                    if last == previous:
                        logger.info("Verified farm HUD and World Gate twice without spellbook")
                        return True
                return False

            result = self.wait_for_condition(ready, timeout=timeout, check_interval=.12,
                                             condition_name="Housing HUD")
            
            if result.success:
                # The HUD returns while the teleport still locks the wizard in
                # place. Do not spend part of the timed walk during that lock.
                logger.info("Housing HUD visible. Allowing 1.5s for the teleport animation.")
                time.sleep(1.5)
                return ActionResult.success_result("Housing HUD visible - navigation to house completed successfully")
            else:
                logger.warning("Housing HUD did not reappear within timeout")
                return ActionResult.failure_result("Could not verify the housing HUD after travel")
            
        except Exception as e:
            logger.error(f"Failed to wait for spellbook to reappear: {e}")
            return ActionResult.failure_result("Failed to wait for spellbook to reappear", error=e)
    
    def check_if_already_in_house(self) -> ActionResult:
        """Check if player is already in the house by looking for place_object image"""
        try:
            logger.info("Checking if player is already in house...")
            
            # Define search criteria for place_object
            place_object_criteria = ElementSearchCriteria(
                name="place_object",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.PLACE_OBJECT),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Place object button indicating player is in house"}
            )
            
            # Check if place_object is present
            if self.ui_detector.is_element_present(place_object_criteria):
                logger.info("Player is already in house (place_object found)")
                return ActionResult.success_result("Player is already in house", data={'already_in_house': True})
            else:
                logger.info("Player is not in house (place_object not found)")
                return ActionResult.success_result("Player is not in house", data={'already_in_house': False})
                
        except Exception as e:
            logger.error(f"Failed to check if already in house: {e}")
            return ActionResult.failure_result("Failed to check if already in house", error=e)
    
    def execute_house_navigation_flow(self) -> ActionResult:
        """Execute the house navigation flow when player is already in house"""
        try:
            started = time.monotonic()
            logger.info("Executing house navigation flow...")
            
            # Press 'h' key to toggle housing menu and look for house_start button
            result = self.toggle_housing_menu_and_find_house_start()
            if not result.success:
                return result
            
            # The prompt that confirmed House Start is already ready to click.
            result = self.click_element(result.data["element"], delay=.025)
            if not result.success:
                return result
            
            # Press 'H' key to close housing menu
            result = self.close_housing_menu()
            if not result.success:
                return result
            
            result = self.wait_for_spellbook_reappear()
            if not result.success:
                return result
            logger.info("House navigation flow completed successfully in %.2fs", time.monotonic()-started)
            return ActionResult.success_result("House navigation flow completed successfully")
            
        except Exception as e:
            logger.error(f"Failed to execute house navigation flow: {e}")
            return ActionResult.failure_result("Failed to execute house navigation flow", error=e)
    
    def click_place_object(self, timeout: float = 10.0) -> ActionResult:
        """Click the place_object button"""
        try:
            logger.info("Clicking place_object button...")
            
            # Define search criteria for place_object
            place_object_criteria = ElementSearchCriteria(
                name="place_object",
                element_type=ElementType.BUTTON,
                template_path=config.get_game_template_path(AssetPaths.GameTemplates.PLACE_OBJECT),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE],
                metadata={"description": "Place object button"}
            )
            
            # Click the place_object button
            result = self.wait_for_element(place_object_criteria, timeout=timeout, check_interval=.12)
            if not result.success:
                return result
            click_result = self.click_element(result.data["element"], delay=.06)
            
            if click_result.success:
                logger.info("Place object button clicked successfully")
                return ActionResult.success_result("Place object button clicked successfully")
            else:
                logger.error("Failed to click place object button")
                return ActionResult.failure_result("Failed to click place object button")
                
        except Exception as e:
            logger.error(f"Failed to click place object button: {e}")
            return ActionResult.failure_result("Failed to click place object button", error=e)
    
    @staticmethod
    def _button(name, image):
        # Both prompts live in the right HUD on the calibrated farm view.
        # Retain the full desktop search for other layouts.
        _, frame = observe_window()
        region = None
        if frame is not None and frame.area == (0, 0, 3440, 1440):
            region = BoundingBox(2580, 360, 860, 1080)
        return ElementSearchCriteria(
            name=name, element_type=ElementType.BUTTON,
            template_path=config.get_game_template_path(image),
            confidence_threshold=.8, detection_methods=[DetectionMethod.TEMPLATE], region=region)

    def toggle_housing_menu_and_find_house_start(self) -> ActionResult:
        """Open housing and return the Outside prompt from the successful click."""
        start = self._button("house_start", AssetPaths.GameTemplates.HOUSE_START)
        outside = self._button("outside_button", AssetPaths.GameTemplates.OUTSIDE_BUTTON)
        for attempt in range(1, 6):
            logger.info("Opening housing menu (attempt %d)", attempt)
            pyautogui.press("h")
            try:
                result = self._wait_for_housing_menu(start, "h", 2, .06)
            except ShopBlocked as error:
                logger.warning("%s", error)
                return ActionResult.failure_result(str(error))
            if result.success:
                return self._click_house_start_with_retry(result.data["element"], start, outside)
        return ActionResult.failure_result("House start button not found after five tries")

    def _click_house_start_with_retry(self, button, start, outside) -> ActionResult:
        """Poll for the prompt during cooldown. Never replay an interrupted click."""
        for attempt in range(1, 4):
            logger.info("Clicking house start button (attempt %d)", attempt)
            clicked = self.click_element(button, delay=.025)
            if not clicked.success:
                return clicked
            # House Start may still be disabled after recent travel. Allow the
            # original cooldown, but take the first positive match immediately.
            result = self.wait_for_element(outside, timeout=6, check_interval=.06)
            if result.success or attempt == 3:
                return result
            # A tooltip can cover the button. Move off it only on a slow path.
            x, y = pyautogui.position()
            mouse.move_to(x, max(0, y-50))
            button = self.ui_detector.find_element(start, silent=True)
            late = self.ui_detector.find_element(outside, silent=True)
            if late:
                return ActionResult.success_result("Outside prompt ready", data={"element": late})
            if not button:
                return ActionResult.failure_result("House start and Outside buttons unavailable")

    def close_housing_menu(self) -> ActionResult:
        """Close housing. The caller waits for the game HUD to return."""
        logger.info("Closing housing menu")
        pyautogui.press("h")
        return ActionResult.success_result("Housing menu close requested")
