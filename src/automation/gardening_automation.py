"""
Gardening automation module
Handles red barn farm equipping and gardening-specific tasks
"""
import time
import yaml
import pyautogui
from src.core.automation_base import AutomationBase
from src.core.action_result import ActionResult
from src.core.element import ElementSearchCriteria, ElementType, DetectionMethod
from src.utils.logger import logger
from src.constants import AssetPaths
from src.garden_status import save_reading
from src.utils.game_session import detect_game
from src.utils.garden_reader import OcrUnavailable, ScanStats
from src.utils.garden_scan import find_seedling, game_area, garden_menu_open, hover_points, hovered_plant
from config import config
from src.automation.movement_automation import MovementAutomation
from src.utils.bot_execution_tracker import GardeningBotTracker

class GardeningAutomation(AutomationBase):
    """Handles gardening-specific automation tasks in Wizard101"""
    
    def __init__(self, ui_detector):
        super().__init__(ui_detector)
        self.movement_automation = MovementAutomation(ui_detector)
        self.garden_config = self._load_garden_config()
        self.execution_tracker = GardeningBotTracker()
    
    def execute(self) -> ActionResult:
        """Execute gardening automation workflow"""
        # Reload tracking data to get the latest info from previous runs
        self.execution_tracker.reload_tracking_data()
        
        # Start tracking execution
        execution_data = self.execution_tracker.start_execution()
        execution_id = execution_data["execution_id"]
        actions_performed = []
        plant_data = None
        
        try:
            logger.info("Starting gardening automation")

            # First, navigate to the main garden area
            # Note: Housing navigation is already handled by the modular bot framework
            nav_result = self.navigate_to_garden()
            if not nav_result.success:
                raise RuntimeError("Failed to navigate to garden area")

            # Check if elder couch potatoes are ready
            readiness_result = self.check_couch_potatoes_ready()
            if not readiness_result.success:
                raise RuntimeError("Failed to check couch potatoes status")

            couch_potatoes_ready = bool(readiness_result.data and readiness_result.data.get('couch_potatoes_ready', False))
            if couch_potatoes_ready:
                # Harvest and replant flow
                logger.info("Couch potatoes are elder and ready! Starting harvest and replant cycle...")
                harvest_result = self.harvest_couch_potatoes()
                if not harvest_result.success:
                    raise RuntimeError("Harvest failed")
                actions_performed.append("harvest")

                logger.info("Starting replanting process...")
                replant_result = self.replant_couch_potatoes()
                if not replant_result.success:
                    raise RuntimeError("Replanting failed")
                actions_performed.append("replant")
            else:
                # Not ready: check for needs and handle them if present
                logger.info("Couch potatoes not ready. Checking for plant needs...")
                needs_result = self.check_plant_needs()
                if needs_result.success and needs_result.data and needs_result.data.get('needs_detected', False):
                    logger.info("Plant needs detected! Handling needs...")
                    handle_result = self.handle_plant_needs()
                    if handle_result.success:
                        actions_performed.append("needs_handling")
                else:
                    logger.info("No plant needs detected")

            # Update plant status only after successful navigation/workflow
            logger.info("Updating plant status at end of gardening run...")
            status_result = self.update_plant_status()
            if status_result.success and status_result.data:
                plant_data = status_result.data
                # Update plant status in tracker
                self.execution_tracker.update_plant_status(plant_data)
            # A missed reading shouldn't trigger a repeat of harvest or planting.
            self.execution_tracker.complete_execution(
                execution_id=execution_id,
                success=True,
                plant_data=plant_data,
                actions_performed=actions_performed,
                execution_summary={
                    "actions_count": len(actions_performed),
                    "plant_ready": couch_potatoes_ready,
                    "plant_scan": "saved" if status_result.success else "missed"
                }
            )
            
            if not status_result.success:
                logger.warning("Gardening finished without a new plant reading")
                return ActionResult.success_result("Gardening finished without a new plant reading")
            return ActionResult.success_result("Gardening automation completed successfully")
        except Exception as e:
            logger.error(f"Error in gardening automation: {e}")
            
            # Complete execution tracking with failure
            self.execution_tracker.complete_execution(
                execution_id=execution_id,
                success=False,
                plant_data=plant_data,
                actions_performed=actions_performed,
                execution_summary={
                    "error": str(e),
                    "actions_count": len(actions_performed)
                }
            )
            
            return ActionResult.failure_result("Gardening automation failed", error=e)
    
    def navigate_to_garden(self) -> ActionResult:
        """Navigate to the main garden area"""
        try:
            logger.info("Navigating to garden area...")
            
            # Wait 1.5 seconds after housing navigation (handled by modular bot)
            logger.info("Waiting 1.5 seconds after housing navigation...")
            time.sleep(1.5)
            
            # Use movement automation to navigate to garden
            result = self.movement_automation.navigate_to_garden()
            if not result.success:
                return result
            
            logger.info("Successfully navigated to garden area")
            
            
            return ActionResult.success_result("Successfully navigated to garden area")
            
        except Exception as e:
            logger.error(f"Failed to navigate to garden: {e}")
            return ActionResult.failure_result("Failed to navigate to garden", error=e)
    
    def get_movement_automation(self) -> MovementAutomation:
        """Get the movement automation instance for external use"""
        return self.movement_automation
    
    def is_time_to_run(self) -> bool:
        """Check if it's time to run the gardening bot based on the schedule"""
        return self.execution_tracker.is_time_to_run()
    
    def get_next_run_time(self):
        """Get the next scheduled run time for the gardening bot"""
        return self.execution_tracker.get_next_run_time()
    
    def get_execution_stats(self):
        """Get gardening bot execution statistics"""
        return self.execution_tracker.get_gardening_stats()
    
    def get_execution_history(self, limit: int = 10):
        """Get recent gardening bot execution history"""
        return self.execution_tracker.get_execution_history(limit)
    
    def get_plant_status_history(self, limit: int = 10):
        """Get recent plant status history"""
        return self.execution_tracker.get_plant_status_history(limit)
    
    def check_couch_potatoes_ready(self) -> ActionResult:
        """Check if elder couch potatoes are ready for harvest"""
        try:
            logger.info("Checking if elder couch potatoes are ready...")
            
            # Define search criteria for elder couch potatoes ready
            couch_potatoes_criteria = ElementSearchCriteria(
                name="elder_couch_potatoes_ready",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.ELDER_COUCH_POTATOES_READY),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Elder couch potatoes ready indicator"}
            )
            
            # Check if elder couch potatoes ready image is present
            if self.ui_detector.is_element_present(couch_potatoes_criteria):
                logger.info("The couch potatoes are ready! (Not harvesting yet)")
                return ActionResult.success_result("Elder couch potatoes are ready", data={'couch_potatoes_ready': True})
            else:
                logger.info("Couch potatoes are not ready yet")
                return ActionResult.success_result("Couch potatoes are not ready yet", data={'couch_potatoes_ready': False})
                
        except Exception as e:
            logger.error(f"Failed to check couch potatoes status: {e}")
            return ActionResult.failure_result("Failed to check couch potatoes status", error=e)
    
    def check_plant_needs(self) -> ActionResult:
        """Check if plants have needs that require attention"""
        try:
            logger.info("Checking if plants have needs...")
            
            # Define search criteria for plants have needs indicator
            needs_criteria = ElementSearchCriteria(
                name="plants_have_needs",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.PLANTS_HAVE_NEEDS),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Plants have needs indicator"}
            )
            
            # Check if plants have needs image is present
            if self.ui_detector.is_element_present(needs_criteria):
                logger.info("Plants have needs detected!")
                return ActionResult.success_result("Plants have needs detected", data={'needs_detected': True})
            else:
                logger.info("No plant needs detected")
                return ActionResult.success_result("No plant needs detected", data={'needs_detected': False})
                
        except Exception as e:
            logger.error(f"Failed to check plant needs: {e}")
            return ActionResult.failure_result("Failed to check plant needs", error=e)
    
    def handle_plant_needs(self) -> ActionResult:
        """Handle plant needs based on configured plot plant type and plant database steps.
        This opens the gardening menu, selects the category, then selects the spell, and returns without casting.
        """
        try:
            # Determine plant type from garden config
            plot_plant_type = (self.garden_config or {}).get('plot_plant_type')
            if not plot_plant_type:
                logger.warning("plot_plant_type not set in config/garden_config.yaml")
                return ActionResult.failure_result("plot_plant_type not set in config/garden_config.yaml")

            # Use the lowercase key directly (must match plant_database keys)
            plant_key = str(plot_plant_type).strip()

            # Load plant database
            with open('config/plant_database.yaml', 'r', encoding='utf-8') as file:
                plant_db = yaml.safe_load(file) or {}
            plant_data = (plant_db.get('plants') or {}).get(plant_key)
            if not plant_data:
                logger.warning(f"Plant '{plant_key}' not found in config/plant_database.yaml")
                return ActionResult.failure_result(f"Plant '{plant_key}' not found in config/plant_database.yaml")

            needs = ((plant_data.get('needs_handling') or {}).get('steps')) or []
            if not needs:
                logger.info("No needs_handling steps configured for this plant")
                return ActionResult.success_result("No needs to handle")

            # Execute each needs step in sequence
            for index, step in enumerate(needs):
                is_last_step = index == (len(needs) - 1)

                # Open the gardening menu at the beginning of each step
                open_result = self._toggle_gardening_menu()
                if not open_result.success:
                    return open_result

                category_const = step.get('category')
                spell_const = step.get('spell')
                if not category_const or not spell_const:
                    return ActionResult.failure_result("Invalid needs_handling step; missing category or spell")

                # Resolve constants to template filenames in AssetPaths.GardeningTemplates
                category_filename = getattr(AssetPaths.GardeningTemplates, category_const, None)
                spell_filename = getattr(AssetPaths.GardeningTemplates, spell_const, None)
                if not category_filename or not spell_filename:
                    return ActionResult.failure_result("Category or spell constant not found in AssetPaths.GardeningTemplates")

                # Find and click the category
                select_category_result = self._select_gardening_category(category_const, category_filename)
                if not select_category_result.success:
                    return select_category_result

                # Reset mouse after category click to avoid tooltip
                self._reset_mouse_after_category_click()

                # Find and click the spell with pagination
                select_spell_result = self._select_spell_with_pagination(spell_const, spell_filename)
                if not select_spell_result.success:
                    return select_spell_result

                # Move mouse to configured coordinates and wait (for testing)
                # First spell waits longer (40s), subsequent spells wait shorter (5s)
                is_first_spell = (index == 0)
                self._position_mouse_for_spell_casting(is_first_spell=is_first_spell)

                # Close the gardening menu after each step (except the last one)
                if not is_last_step:
                    logger.info("Step completed. Closing gardening menu...")
                    close_result = self._toggle_gardening_menu()
                    if not close_result.success:
                        logger.warning("Failed to close gardening menu, but continuing...")
                    
                    logger.info("Navigating back to the front of the house and then back to garden before next step...")
                    nav_result = self._navigate_house_front_and_back_to_garden()
                    if not nav_result.success:
                        return nav_result

            logger.info("All needs steps processed. Stopping here (not casting yet).")
            return ActionResult.success_result("All needs steps processed")

        except Exception as e:
            logger.error(f"Failed to handle plant needs: {e}")
            return ActionResult.failure_result("Failed to handle plant needs", error=e)

    def _toggle_gardening_menu(self) -> ActionResult:
        """Toggle the gardening menu by pressing 'g' and waiting briefly."""
        try:
            logger.info("Toggling gardening menu...")
            pyautogui.press('g')
            time.sleep(1.0)
            return ActionResult.success_result("Gardening menu toggled")
        except Exception as e:
            logger.error(f"Failed to toggle gardening menu: {e}")
            return ActionResult.failure_result("Failed to toggle gardening menu", error=e)

    def _select_gardening_category(self, category_const: str, category_filename: str) -> ActionResult:
        """Find and click a gardening category by constant/filename."""
        try:
            logger.info(f"Selecting category '{category_const}'...")
            category_criteria = ElementSearchCriteria(
                name=f"{category_const.lower()}",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(category_filename),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": f"Category {category_const}"}
            )
            category_element = self.ui_detector.find_element(category_criteria)
            if not category_element:
                return ActionResult.failure_result(f"Category '{category_const}' not found on screen")
            click_result = self.click_element(category_element)
            if not click_result.success:
                return ActionResult.failure_result(f"Failed to click category '{category_const}'")
            time.sleep(1.0)
            return ActionResult.success_result("Category selected")
        except Exception as e:
            logger.error(f"Failed to select gardening category: {e}")
            return ActionResult.failure_result("Failed to select gardening category", error=e)

    def _reset_mouse_after_category_click(self):
        """Move mouse up to avoid tooltip/context bubble obstructing spells."""
        try:
            current_x, current_y = pyautogui.position()
            target_y = max(0, current_y - 100)
            logger.info(f"Resetting mouse to avoid tooltip: moving from ({current_x}, {current_y}) to ({current_x}, {target_y})")
            pyautogui.moveTo(current_x, target_y)
            time.sleep(0.3)
        except Exception as move_err:
            logger.warning(f"Failed to reposition mouse after category click: {move_err}")

    def _select_spell_with_pagination(self, spell_const: str, spell_filename: str) -> ActionResult:
        """Find and click the spell. If not present, paginate right until found or no more pages."""
        try:
            logger.info(f"Selecting spell '{spell_const}' with pagination if needed...")
            arrow_criteria = ElementSearchCriteria(
                name="gardening_menu_right_arrow",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.GARDENING_MENU_RIGHT_ARROW),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Gardening menu right arrow for pagination"}
            )

            while True:
                spell_criteria = ElementSearchCriteria(
                    name=f"{spell_const.lower()}",
                    element_type=ElementType.IMAGE,
                    template_path=config.get_gardening_template_path(spell_filename),
                    confidence_threshold=0.8,
                    detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                    metadata={"description": f"Spell {spell_const}"}
                )
                spell_element = self.ui_detector.find_element(spell_criteria)
                if spell_element:
                    click_result = self.click_element(spell_element)
                    if not click_result.success:
                        return ActionResult.failure_result(f"Failed to click spell '{spell_const}'")
                    return ActionResult.success_result("Spell selected")

                # Not found; check if there's a next page
                right_arrow = self.ui_detector.find_element(arrow_criteria)
                if not right_arrow:
                    return ActionResult.failure_result(f"Spell '{spell_const}' not found and no more pages available")

                # Click the right arrow to go to the next page
                logger.info("Spell not found on this page. Clicking right arrow to paginate...")
                arrow_click = self.click_element(right_arrow)
                if not arrow_click.success:
                    return ActionResult.failure_result("Failed to click gardening menu right arrow")
                time.sleep(0.5)
        except Exception as e:
            logger.error(f"Failed during spell selection: {e}")
            return ActionResult.failure_result("Failed during spell selection", error=e)

    def _position_mouse_for_spell_casting(self, is_first_spell: bool = False):
        """Move mouse to configured coordinates, click to cast, then wait for post-cast lag."""
        try:
            spell_config = self.garden_config.get('spell_casting', {})
            target_x = spell_config.get('target_x', 960)  # Default to center
            target_y = spell_config.get('target_y', 540)  # Default to center
            wait_time = spell_config.get('wait_after_positioning', 60)
            
            # Use 40 seconds for first spell, 5 seconds for subsequent spells
            wait_after_cast = 40 if is_first_spell else 5
            
            logger.info(f"Moving mouse naturally to spell casting position at ({target_x}, {target_y}) and waiting {wait_time} seconds before casting...")
            # Move mouse naturally over 1 second instead of teleporting
            pyautogui.moveTo(target_x, target_y, duration=5.0)
            time.sleep(wait_time)
            
            # Click to cast the spell
            logger.info("Casting spell with left click...")
            pyautogui.click(button='left')
            
            # Wait after casting to allow for game lag/animation
            logger.info(f"Waiting {wait_after_cast} seconds after casting to allow for animations/lag...")
            time.sleep(wait_after_cast)
            logger.info("Finished post-cast wait")
        except Exception as e:
            logger.warning(f"Failed to position mouse for spell casting: {e}")

    def _load_garden_config(self) -> dict:
        """Load garden configuration from garden_config.yaml"""
        try:
            with open('config/garden_config.yaml', 'r', encoding='utf-8') as file:
                return yaml.safe_load(file) or {}
        except FileNotFoundError:
            logger.warning("config/garden_config.yaml not found, using default configuration")
            return {}
        except yaml.YAMLError as e:
            logger.error(f"Error parsing config/garden_config.yaml: {e}")
            return {}
    
    def _is_garden_actions_enabled(self) -> bool:
        """Check if garden actions are enabled in the garden config"""
        actions_config = self.garden_config.get('garden_actions', {})
        return actions_config.get('enabled', False)
    
    def harvest_couch_potatoes(self) -> ActionResult:
        """Harvest elder couch potatoes using the configured garden actions"""
        try:
            logger.info("Starting couch potatoes harvest...")
            
            if not self._is_garden_actions_enabled():
                logger.warning("Garden actions disabled, cannot harvest")
                return ActionResult.failure_result("Garden actions disabled")
            
            actions_config = self.garden_config.get('garden_actions', {})
            actions = actions_config.get('actions', [])
            
            if not actions:
                logger.warning("No garden actions configured")
                return ActionResult.failure_result("No garden actions configured")
            
            # Execute each action in sequence
            for i, action in enumerate(actions):
                key = action.get('key', 'space')
                duration = action.get('duration', 0.1)
                wait_after = action.get('wait_after', 0.5)
                should_harvest = action.get('harvest', False)
                
                logger.info(f"Harvest action {i+1}/{len(actions)}: pressing '{key}' for {duration}s")
                
                # Press the key for the specified duration
                if duration > 0:
                    try:
                        pyautogui.keyDown(key)
                        time.sleep(duration)
                    finally:
                        pyautogui.keyUp(key)
                else:
                    pyautogui.press(key)
                
                # Wait after the action
                if wait_after > 0:
                    time.sleep(wait_after)
                
                # Perform harvesting if requested
                if should_harvest:
                    logger.info("Harvesting requested after this action")
                    harvest_result = self._harvest_until_complete()
                    if not harvest_result.success:
                        logger.warning("Harvesting failed, but continuing with next action")
            
            logger.info("Couch potatoes harvest completed successfully")
            return ActionResult.success_result("Couch potatoes harvest completed successfully")
            
        except Exception as e:
            logger.error(f"Failed to harvest couch potatoes: {e}")
            return ActionResult.failure_result("Failed to harvest couch potatoes", error=e)
    
    def _harvest_until_complete(self) -> ActionResult:
        """Harvest plants by pressing 'x' repeatedly until elder_couch_potatoes_ready is no longer visible"""
        try:
            logger.info("Starting harvest until complete...")
            
            max_attempts = 50  # Prevent infinite loop
            attempts = 0
            consecutive_not_visible = 0
            required_consecutive = 5  # Must not be visible for 0.5 seconds (5 * 0.1s)
            
            while attempts < max_attempts:
                attempts += 1
                
                # Check if elder_couch_potatoes_ready is visible
                if self._is_elder_couch_potatoes_visible():
                    logger.info(f"Elder couch potatoes still visible (attempt {attempts}), pressing 'x' to harvest")
                    
                    # Press 'x' to harvest
                    pyautogui.press('x')
                    time.sleep(0.3)  # Wait a bit for harvest action
                    
                    consecutive_not_visible = 0  # Reset counter
                else:
                    consecutive_not_visible += 1
                    logger.info(f"Elder couch potatoes not visible ({consecutive_not_visible}/{required_consecutive})")
                    
                    # If we haven't seen the plant for enough consecutive checks, we're done
                    if consecutive_not_visible >= required_consecutive:
                        logger.info("Harvest complete - elder couch potatoes no longer visible for 0.5+ seconds")
                        return ActionResult.success_result("Harvest completed successfully")
                    
                    time.sleep(0.1)  # Short wait before next check
            
            logger.warning(f"Harvest incomplete - reached maximum attempts ({max_attempts})")
            return ActionResult.failure_result("Harvest incomplete - reached maximum attempts")
            
        except Exception as e:
            logger.error(f"Failed to harvest until complete: {e}")
            return ActionResult.failure_result("Failed to harvest until complete", error=e)
    
    def _is_elder_couch_potatoes_visible(self) -> bool:
        """Check if elder_couch_potatoes_ready image is visible on screen"""
        try:
            plant_criteria = ElementSearchCriteria(
                name="elder_couch_potatoes_ready",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path("elder_couch_potatoes_ready.png"),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Elder couch potatoes ready detection"}
            )
            
            return self.ui_detector.is_element_present(plant_criteria)
            
        except Exception as e:
            logger.error(f"Failed to check if elder couch potatoes are visible: {e}")
            return False
    
    def _navigate_to_house_start(self) -> ActionResult:
        """Navigate back to the start of the house using housing navigation"""
        try:
            logger.info("Navigating back to house start...")
            
            # Import housing navigation here to avoid circular imports
            from src.automation.housing_navigation import HousingNavigationAutomation
            
            # Create housing navigation instance
            housing_nav = HousingNavigationAutomation(self.ui_detector)
            
            # Execute the house navigation flow (which handles being already in house)
            result = housing_nav.execute()
            
            if result.success:
                logger.info("Successfully navigated back to house start")
                return ActionResult.success_result("Successfully navigated back to house start")
            else:
                logger.error(f"Failed to navigate to house start: {result.message}")
                return ActionResult.failure_result(f"Failed to navigate to house start: {result.message}")
                
        except Exception as e:
            logger.error(f"Failed to navigate to house start: {e}")
            return ActionResult.failure_result("Failed to navigate to house start", error=e)
    
    def _navigate_to_garden(self) -> ActionResult:
        """Navigate back to the garden using movement automation"""
        try:
            logger.info("Navigating back to garden...")
            
            # Use movement automation to navigate to garden
            result = self.movement_automation.navigate_to_garden()
            
            if result.success:
                logger.info("Successfully navigated back to garden")
                return ActionResult.success_result("Successfully navigated back to garden")
            else:
                logger.error(f"Failed to navigate to garden: {result.message}")
                return ActionResult.failure_result(f"Failed to navigate to garden: {result.message}")
                
        except Exception as e:
            logger.error(f"Failed to navigate to garden: {e}")
            return ActionResult.failure_result("Failed to navigate to garden", error=e)
    
    def _navigate_house_front_and_back_to_garden(self) -> ActionResult:
        """Navigate to house front and then back to garden - reusable pattern for gardening operations"""
        try:
            logger.info("Navigating to house front and back to garden...")
            
            # Step 1: Navigate to house start
            logger.info("Step 1: Navigating to house start...")
            house_nav_result = self._navigate_to_house_start()
            if not house_nav_result.success:
                logger.warning("Failed to navigate to house start")
                return ActionResult.failure_result("Failed to navigate to house start")
            
            # Wait 1.5 seconds after navigating to house start
            logger.info("Waiting 1.5 seconds after house navigation...")
            time.sleep(1.5)
            
            # Step 2: Navigate back to garden
            logger.info("Step 2: Navigating back to garden...")
            garden_nav_result = self._navigate_to_garden()
            if not garden_nav_result.success:
                logger.warning("Failed to navigate back to garden")
                return ActionResult.failure_result("Failed to navigate back to garden")
            
            logger.info("Successfully completed house front to garden navigation")
            return ActionResult.success_result("Successfully completed house front to garden navigation")
            
        except Exception as e:
            logger.error(f"Failed to navigate house front and back to garden: {e}")
            return ActionResult.failure_result("Failed to navigate house front and back to garden", error=e)
    
    def replant_couch_potatoes(self) -> ActionResult:
        """Replant elder couch potatoes after harvesting"""
        try:
            logger.info("Starting replanting process for elder couch potatoes...")
            
            # Step 1: Plant the first seed
            logger.info("Step 1: Planting first seed...")
            first_seed_result = self.plant_first_seed()
            if not first_seed_result.success:
                return first_seed_result
            
            # Step 2: Plant all remaining seeds
            logger.info("Step 2: Planting all remaining seeds...")
            plant_all_result = self.plant_all_seeds()
            if not plant_all_result.success:
                return plant_all_result
            
            logger.info("Replanting process completed successfully!")
            logger.info("All couch potato seeds have been planted")
            
            return ActionResult.success_result("Replanting process completed successfully - all seeds planted")
            
        except Exception as e:
            logger.error(f"Failed to replant couch potatoes: {e}")
            return ActionResult.failure_result("Failed to replant couch potatoes", error=e)
    
    def plant_first_seed(self) -> ActionResult:
        """Plant the first couch potato seed"""
        try:
            logger.info("Starting first seed planting process...")
            
            # Navigate to house front and back to garden
            nav_result = self._navigate_house_front_and_back_to_garden()
            if not nav_result.success:
                logger.warning("Failed to navigate to house front and back to garden")
                return ActionResult.failure_result("Failed to navigate to house front and back to garden")
            
            # Press 'g' to open the gardening menu
            logger.info("Opening gardening menu...")
            pyautogui.press('g')
            time.sleep(1.0)  # Wait for menu to open
            
            # Look for the seeds gardening menu and click on it
            logger.info("Looking for seeds gardening menu...")
            seeds_menu_criteria = ElementSearchCriteria(
                name="seeds_gardening_menu",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.SEEDS_GARDENING_MENU),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Seeds gardening menu button"}
            )
            
            # Find and click the seeds menu
            seeds_menu_element = self.ui_detector.find_element(seeds_menu_criteria)
            if seeds_menu_element:
                logger.info("Found seeds gardening menu, clicking on it...")
                click_result = self.click_element(seeds_menu_element)
                if click_result.success:
                    logger.info("Successfully clicked on seeds gardening menu")
                    time.sleep(1.0)  # Wait for seeds menu to open
                    
                    # Reset mouse after category click to avoid tooltip
                    self._reset_mouse_after_category_click()
                else:
                    logger.warning("Failed to click on seeds gardening menu")
                    return ActionResult.failure_result("Failed to click on seeds gardening menu")
            else:
                logger.warning("Could not find seeds gardening menu")
                return ActionResult.failure_result("Could not find seeds gardening menu")
            
            # Now look for and click on the couch potatoes gardening menu
            logger.info("Looking for couch potatoes gardening menu...")
            couch_potatoes_menu_criteria = ElementSearchCriteria(
                name="couch_potatoes_gardening_menu",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.COUCH_POTATOES_GARDENING_MENU),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Couch potatoes gardening menu button"}
            )
            
            # Find and click the couch potatoes menu
            couch_potatoes_menu_element = self.ui_detector.find_element(couch_potatoes_menu_criteria)
            if couch_potatoes_menu_element:
                logger.info("Found couch potatoes gardening menu, clicking on it...")
                click_result = self.click_element(couch_potatoes_menu_element)
                if click_result.success:
                    logger.info("Successfully clicked on couch potatoes gardening menu")
                    time.sleep(1.0)  # Wait for couch potatoes menu to open
                else:
                    logger.warning("Failed to click on couch potatoes gardening menu")
                    return ActionResult.failure_result("Failed to click on couch potatoes gardening menu")
            else:
                logger.warning("Could not find couch potatoes gardening menu")
                return ActionResult.failure_result("Could not find couch potatoes gardening menu")
            
            # Now look for the plant first seed location
            logger.info("Looking for plant first seed location...")
            plant_first_seed_criteria = ElementSearchCriteria(
                name="plant_first_seed",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.PLANT_FIRST_SEED),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Plant first seed location"}
            )
            
            # Find the plant first seed location
            plant_first_seed_element = self.ui_detector.find_element(plant_first_seed_criteria)
            if plant_first_seed_element:
                logger.info("Found plant first seed location, moving mouse there...")
                
                # Get the center coordinates of the element
                center_coords = plant_first_seed_element.center
                
                logger.info(f"Moving mouse to plant first seed location at ({center_coords.x}, {center_coords.y})")
                
                # Move mouse to the location and click to plant
                pyautogui.moveTo(center_coords.x, center_coords.y)
                time.sleep(0.5)  # Brief pause after moving mouse
                
                logger.info("Mouse positioned at plant first seed location, clicking to plant...")
                
                # Click to plant the couch potato
                pyautogui.click(center_coords.x, center_coords.y)
                time.sleep(1.0)  # Wait for planting action to complete
                
                logger.info("Successfully planted first couch potato seed")
                return ActionResult.success_result("First seed planted successfully")
            else:
                logger.warning("Could not find plant first seed location")
                return ActionResult.failure_result("Could not find plant first seed location")
                
        except Exception as e:
            logger.error(f"Failed to plant first seed: {e}")
            return ActionResult.failure_result("Failed to plant first seed", error=e)
    
    def plant_all_seeds(self) -> ActionResult:
        """Plant all remaining seeds using the plant_all spell"""
        try:
            logger.info("Starting plant all seeds process...")
            
            # Reset mouse position and wait for game to stabilize
            logger.info("Resetting mouse position and waiting 3 seconds...")
            self._reset_mouse_after_category_click()
            time.sleep(3.0)
            
            # Navigate to house front and back to garden for planting remaining seeds
            nav_result = self._navigate_house_front_and_back_to_garden()
            if not nav_result.success:
                logger.warning("Failed to navigate to house front and back to garden")
                return ActionResult.failure_result("Failed to navigate to house front and back to garden")
            
            
            # Press 'g' to open the gardening menu again
            logger.info("Opening gardening menu again...")
            pyautogui.press('g')
            time.sleep(1.0)  # Wait for menu to open
            
            # Look for and click on the utility gardening menu
            logger.info("Looking for utility gardening menu...")
            utility_menu_criteria = ElementSearchCriteria(
                name="utility_gardening_menu",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.UTILITY_GARDENING_MENU),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Utility gardening menu button"}
            )
            
            # Find and click the utility menu
            utility_menu_element = self.ui_detector.find_element(utility_menu_criteria)
            if utility_menu_element:
                logger.info("Found utility gardening menu, clicking on it...")
                click_result = self.click_element(utility_menu_element)
                if click_result.success:
                    logger.info("Successfully clicked on utility gardening menu")
                    time.sleep(1.0)  # Wait for utility menu to open
                else:
                    logger.warning("Failed to click on utility gardening menu")
                    return ActionResult.failure_result("Failed to click on utility gardening menu")
            else:
                logger.warning("Could not find utility gardening menu")
                return ActionResult.failure_result("Could not find utility gardening menu")
            
            # Now look for and click on the plant_all spell
            logger.info("Looking for plant_all spell...")
            plant_all_criteria = ElementSearchCriteria(
                name="plant_all",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.PLANT_ALL),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Plant all spell button"}
            )
            
            # Find and click the plant_all spell
            plant_all_element = self.ui_detector.find_element(plant_all_criteria)
            if plant_all_element:
                logger.info("Found plant_all spell, clicking on it...")
                click_result = self.click_element(plant_all_element)
                if click_result.success:
                    logger.info("Successfully clicked on plant_all spell")
                    time.sleep(2.0)  # Wait for plant_all spell to complete
                else:
                    logger.warning("Failed to click on plant_all spell")
                    return ActionResult.failure_result("Failed to click on plant_all spell")
            else:
                logger.warning("Could not find plant_all spell")
                return ActionResult.failure_result("Could not find plant_all spell")
            
            # Get configured coordinates for planted potato click
            potato_config = self.garden_config.get('planted_potato_click', {})
            click_x = potato_config.get('x', 960)  # Default to center
            click_y = potato_config.get('y', 540)  # Default to center
            
            logger.info(f"Moving mouse to planted couch potato at configured coordinates ({click_x}, {click_y})...")
            
            # Move mouse to the configured position
            pyautogui.moveTo(click_x, click_y)
            time.sleep(0.2)  # Brief pause
            
            # Wiggle the mouse slightly to ensure cursor locks onto the plant
            wiggle_result = self._wiggle_mouse(click_x, click_y)
            if not wiggle_result.success:
                logger.warning("Mouse wiggle failed, but continuing with click")
            
            logger.info("Mouse positioned and wiggled, clicking on planted couch potato...")
            pyautogui.click(click_x, click_y)
            time.sleep(1.0)  # Wait for action to complete
            
            logger.info("Successfully clicked on planted couch potato")
            
            # Finally, look for and click on the confirm plant all button
            logger.info("Looking for confirm plant all button...")
            confirm_plant_all_criteria = ElementSearchCriteria(
                name="confirm_plant_all",
                element_type=ElementType.IMAGE,
                template_path=config.get_gardening_template_path(AssetPaths.GardeningTemplates.CONFIRM_PLANT_ALL),
                confidence_threshold=0.8,
                detection_methods=[DetectionMethod.TEMPLATE, DetectionMethod.VISUAL],
                metadata={"description": "Confirm plant all button"}
            )
            
            # Find and click the confirm plant all button
            confirm_plant_all_element = self.ui_detector.find_element(confirm_plant_all_criteria)
            if confirm_plant_all_element:
                logger.info("Found confirm plant all button, clicking on it...")
                click_result = self.click_element(confirm_plant_all_element)
                if click_result.success:
                    logger.info("Successfully clicked on confirm plant all button")
                    time.sleep(2.0)  # Wait for confirmation to complete
                else:
                    logger.warning("Failed to click on confirm plant all button")
                    return ActionResult.failure_result("Failed to click on confirm plant all button")
            else:
                logger.warning("Could not find confirm plant all button")
                return ActionResult.failure_result("Could not find confirm plant all button")
            
            logger.info("Plant all seeds process completed successfully")
            return ActionResult.success_result("Plant all seeds process completed successfully")
            
        except Exception as e:
            logger.error(f"Failed to plant all seeds: {e}")
            return ActionResult.failure_result("Failed to plant all seeds", error=e)
    
    def update_plant_status(self) -> ActionResult:
        """Read the current plot in place. All workflow branches end at the plants."""
        logger.info("Garden scan waiting")
        stats = ScanStats()
        attempts = 0
        menu = False
        try:
            session = detect_game()
            area = game_area(session)
            if not area:
                logger.warning("Garden scan game")
                return ActionResult.failure_result("Garden window unavailable")
            menu = garden_menu_open(session, area)
            if not menu:
                if game_area(session) != area:
                    logger.warning("Garden scan game")
                    return ActionResult.failure_result("Garden window unavailable")
                pyautogui.press("g")
                time.sleep(1)
                menu = garden_menu_open(session, area)
            seedling = find_seedling(session, area)
            for px, py in hover_points(area, self.garden_config, seedling):
                attempts += 1
                # A small final movement triggers hover when the pointer already
                # sits on the target after casting a spell or planting a seed.
                if game_area(session) != area:
                    logger.warning("Garden scan game")
                    return ActionResult.failure_result("Garden window unavailable")
                pyautogui.moveTo(px-3, py+2)
                if game_area(session) != area:
                    logger.warning("Garden scan game")
                    return ActionResult.failure_result("Garden window unavailable")
                pyautogui.moveTo(px, py)
                # Sample once as the tooltip appears and again after it settles.
                for delay in (0.75, 0.85):
                    time.sleep(delay)
                    if game_area(session) != area:
                        logger.warning("Garden scan game")
                        return ActionResult.failure_result("Garden window unavailable")
                    reading = hovered_plant(session, stats)
                    if reading:
                        break
                if reading:
                    try:
                        save_reading(reading)
                    except OSError:
                        logger.warning("Garden scan storage")
                        return ActionResult.failure_result("Could not save plant status")
                    logger.info("Garden scan saved")
                    try:
                        data = self._tracker_data(reading)
                    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
                        logger.warning("Growth estimate unavailable")
                        data = None
                    return ActionResult.success_result("Plant scan saved", data=data)
        except OcrUnavailable:
            logger.warning("Garden scan ocr")
            return ActionResult.failure_result("Plant reader unavailable")
        except Exception as error:
            logger.warning("Plant scan error (%s)", type(error).__name__)
            logger.warning("Garden scan capture")
            return ActionResult.failure_result("Plant scan interrupted")
        finally:
            logger.info("Plant scan metrics: menu=%s attempts=%d frames=%d panels=%d titles=%d",
                        menu, attempts, stats.frames, stats.panels, stats.titles)
        if not stats.frames:
            logger.warning("Garden scan capture")
        elif not stats.panels and not menu:
            logger.warning("Garden scan menu")
        elif not stats.panels:
            logger.warning("Garden scan missing")
        else:
            logger.warning("Garden scan unreadable")
        return ActionResult.failure_result("No readable Couch Potatoes tooltip")

    def _tracker_data(self, reading):
        """Keep scheduling estimates separate from the visible plant state."""
        from dataclasses import asdict
        data = dict(asdict(reading), plant_name="Couch Potatoes",
                    current_stage=reading.stage.lower() if reading.stage else None)
        if not reading.stage or reading.condition in ("Wilting", "Dead"):
            return data
        with open("config/plant_database.yaml", encoding="utf-8") as file:
            plant = yaml.safe_load(file)["plants"]["couch_potatoes"]
        # All configured liked houses use the same bonus. Keep the visible
        # "This house" label instead of assigning a particular house name.
        aliases = {"This house": "Red Barn Farm", "Garden Gnomes": "Tropical Garden Gnome"}
        modifiers = {}
        for item in (*reading.likes, *reading.dislikes):
            for percent, names in plant["growth_modifiers"].items():
                if aliases.get(item, item) in names:
                    value = float(percent.rstrip("%"))
                    if (value < 0) == (item in reading.dislikes):
                        modifiers[item] = value
        next_stage, duration = self._calculate_next_stage(
            data["current_stage"], plant["stages"], modifiers)
        if duration and reading.progress is not None:
            duration *= 1 - reading.progress / 100
        data.update(next_stage=next_stage, time_to_next_hours=duration, modifiers=modifiers)
        return data

    def _wiggle_mouse(self, x: int, y: int) -> ActionResult:
        """Wiggle the mouse slightly to ensure cursor locks onto a plant or element"""
        try:
            logger.info(f"Wiggling mouse at position ({x}, {y}) to lock onto element...")
            
            # Wiggle the mouse slightly in a pattern to ensure cursor locks onto the plant
            pyautogui.moveTo(x + 2, y + 1)  # Move slightly right and down
            time.sleep(0.1)
            pyautogui.moveTo(x - 2, y - 1)  # Move slightly left and up
            time.sleep(0.1)
            pyautogui.moveTo(x + 1, y - 2)  # Move slightly right and up
            time.sleep(0.1)
            pyautogui.moveTo(x - 1, y + 2)  # Move slightly left and down
            time.sleep(0.1)
            pyautogui.moveTo(x, y)  # Return to center
            time.sleep(0.2)  # Brief pause after wiggling
            
            logger.info("Mouse wiggle completed successfully")
            return ActionResult.success_result("Mouse wiggle completed successfully")
            
        except Exception as e:
            logger.error(f"Failed to wiggle mouse: {e}")
            return ActionResult.failure_result("Failed to wiggle mouse", error=e)

    def _calculate_next_stage(self, current_stage: str, stages: dict, modifiers: dict) -> tuple:
        """Calculate next stage and time to reach it"""
        stage_order = ['seedling', 'young', 'mature', 'elder']
        
        try:
            current_index = stage_order.index(current_stage)
            if current_index >= len(stage_order) - 1:
                return 'elder', 0  # Already at final stage
            
            next_stage = stage_order[current_index + 1]
            
            # Get base time for current stage to next stage
            stage_key = f"{current_stage}_to_{next_stage}"
            base_time = stages.get(stage_key, 0)
            
            # Apply modifiers multiplicatively (positive modifiers make growth faster = less time)
            # Each modifier reduces time by its percentage
            modified_time = base_time
            for item, percent in modifiers.items():
                # Apply each modifier: reduce time by the percentage
                modified_time = modified_time * (1 - percent / 100)
            
            return next_stage, modified_time
            
        except (ValueError, KeyError) as e:
            logger.error(f"Failed to calculate next stage: {e}")
            return None, 0
