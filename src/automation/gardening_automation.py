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
from src.utils import mouse
from src.utils.logger import logger
from src.constants import AssetPaths
from src.garden_status import growth_estimate, save_reading
from src.utils.game_session import detect_game
from src.utils.garden_exit import close_gardening_menu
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
        self.manual_gardening = False
        self.actions_started = False
    
    def execute(self) -> ActionResult:
        """Execute gardening automation workflow"""
        from src.automation.seed_preview import ReviewPending
        from src.utils.garden_cursor import InputStop, PointerInterrupted
        # Reload tracking data to get the latest info from previous runs
        self.execution_tracker.reload_tracking_data()
        
        # Start tracking execution
        execution_data = self.execution_tracker.start_execution()
        execution_id = execution_data["execution_id"]
        started = time.time()
        self._saved_reading = None
        actions_performed = []
        plant_data = None
        care_failed = False
        client = None
        menu_checked = False
        stop_input = False

        def close_menu():
            nonlocal menu_checked, stop_input
            if menu_checked or stop_input or client is None:
                return
            menu_checked = True
            try:
                close_gardening_menu(client)
            except Exception as error:
                # Preserve the visit even if the window changed or a dialog is up.
                logger.warning("Garden menu close unconfirmed (%s)", type(error).__name__)
                stop_input = True

        def completed(message):
            return ActionResult.success_result(message, data={"stop_input": True} if stop_input else None)

        def pause_for_review(reason, message):
            close_menu()
            # End the visit without recording a completed scan.
            self.execution_tracker.complete_execution(
                execution_id=execution_id, success=True, actions_performed=actions_performed,
                execution_summary={"paused": reason})
            return completed(message)

        def record_visit(status_result, ready):
            nonlocal plant_data, stop_input
            stop_input = bool((status_result.data or {}).get("stop_input"))
            close_menu()
            tracked = False
            if status_result.success and status_result.data:
                plant_data = status_result.data
                tracked = self.execution_tracker.update_plant_status(plant_data)
            if care_failed:
                raise RuntimeError("Garden care failed")
            # A missed reading shouldn't trigger a repeat of harvest or planting.
            record = self.execution_tracker.complete_execution(
                execution_id=execution_id, success=True, plant_data=plant_data,
                actions_performed=actions_performed,
                execution_summary={
                    "actions_count": len(actions_performed),
                    "plant_ready": ready,
                    "plant_scan": "saved" if status_result.success else "missed"
                })
            return tracked is True and record.get("saved") is True
        
        try:
            logger.info("Starting gardening automation")
            client = detect_game()

            # First, navigate to the main garden area
            # Note: Housing navigation is already handled by the modular bot framework
            nav_result = self.navigate_to_garden()
            if not nav_result.success:
                raise RuntimeError("Failed to navigate to garden area")

            self.actions_started = True
            actions = self.garden_config.get("garden_actions", {})
            mode = actions.get("manual_elder_mode")
            # An already harvested bed has no prompt. Inspect before any approach
            # or plant interaction, even when the readings are inconclusive.
            if self.manual_gardening and mode in ("inspect", "plant_one", "plant_all"):
                from src.automation.garden_inspection import inspect_plot
                if actions.get("enabled") is not True or self.garden_config.get("plot_plant_type") != "couch_potatoes":
                    raise RuntimeError("Expected an enabled Couch Potato plot for inspection.")
                if mode == "plant_all":
                    from src.automation.garden_plant_all import plant_remaining
                    planted = plant_remaining(client, actions["empty_house_items"])
                    if not planted:
                        return pause_for_review("plant_all", "Stopped after Plant All check")
                    actions_performed.append("plant_all")
                    status = self.update_plant_status(planted=planted)
                    record_visit(status, False)
                    if status.success:
                        if (status.data and status.data.get("progress") is not None
                                and status.data.get("time_to_next_hours") is not None):
                            logger.info("Plant All seedling timer updated")
                        else:
                            logger.warning("Plant All seedling timer unavailable")
                    return completed("Plant All verified. " + status.message)
                if mode == "plant_one":
                    if inspect_plot(client, actions["empty_house_items"], plant_one=True):
                        actions_performed.append("plant_one")
                    return pause_for_review("plant_one", "Stopped before Plant All")
                inspect_plot(client, actions["empty_house_items"])
                return pause_for_review("inspection", "Garden inspection ended before planting")

            # Check if elder couch potatoes are ready
            readiness_result = self.check_couch_potatoes_ready()
            if not readiness_result.success:
                raise RuntimeError("Failed to check couch potatoes status")

            couch_potatoes_ready = bool(readiness_result.data and readiness_result.data.get('couch_potatoes_ready', False))
            # Manual Elder runs never fall through to care, sale, replant or exit.
            if self.manual_gardening and (mode is not None or actions.get("elder_route_preview") is True):
                from src.automation.garden_backpack import elder_space
                from src.automation.garden_elder import harvest_route, preview_route
                if actions.get("elder_route_preview") is True:
                    mode = "preview"
                if mode not in ("preview", "harvest_only"):
                    raise RuntimeError("Invalid manual Elder mode.")
                if (not couch_potatoes_ready or actions.get("enabled") is not True
                        or self.garden_config.get("plot_plant_type") != "couch_potatoes"):
                    logger.warning("Elder walk skipped without verified Elder plants")
                    return pause_for_review("elder_walk", "Elder route skipped")
                if elder_space(client, check_only=True) is not True:
                    logger.warning("Elder walk skipped without backpack space")
                    return pause_for_review("elder_walk", "Elder route skipped")
                if mode == "harvest_only":
                    presses = harvest_route(client, actions["mature_perimeter"])
                    if presses:
                        actions_performed.append("harvest")
                    logger.info("Elder harvest pass ended presses=%d", presses)
                    return pause_for_review("elder_harvest", "Stopped before replanting")
                hits, stops = preview_route(client, actions["mature_perimeter"])
                actions_performed.append("elder_walk")
                logger.info("Elder walk complete prompts=%d stops=%d", hits, stops)
                return pause_for_review("elder_walk", "Elder route preview complete")
            if couch_potatoes_ready:
                from src.automation.garden_backpack import elder_space
                from src.automation.seed_sale import SaleResult
                sell = (self.manual_gardening and actions.get("enabled") is True
                        and actions.get("sell_seeds") is True)
                space = elder_space(client, sell=sell)
                if isinstance(space, SaleResult):
                    actions_performed.append("seed_sale")
                    logger.warning("Seed sale backpack %d/%d to %d/%d required=%d",
                                   space.before.used, space.before.capacity, space.after.used,
                                   space.after.capacity, space.required)
                    return pause_for_review("seed_sale", "Backpack verified after seed sale")
                if space is not True:
                    raise RuntimeError("Insufficient backpack space for Elder seeds. Harvest paused.")
                if actions.get("elder_harvest") is not True:
                    logger.info("Elder preview complete with sufficient backpack space")
                    return pause_for_review("elder_review", "Paused before Elder harvest")
                confirmed = self.check_couch_potatoes_ready()
                if not confirmed.success or not (confirmed.data or {}).get("couch_potatoes_ready"):
                    raise RuntimeError("Elder prompt missing after Backpack check. Harvest paused.")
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
                if not needs_result.success:
                    care_failed = True
                else:
                    # The HUD indicator is a hint. A swarm on just a few plants
                    # can still be visible even when the icon is absent.
                    indicator = bool((needs_result.data or {}).get("needs_detected"))
                    handle_result = self.handle_plant_needs(indicator=indicator)
                    if handle_result.success:
                        if (handle_result.data or {}).get("casts"):
                            actions_performed.append("needs_handling")
                        from src.automation.garden_mature import harvest_mature
                        attempts, moved = harvest_mature(client, self.garden_config)
                        if attempts:
                            actions_performed.append("mature_harvest")
                        if moved and not self._navigate_house_front_and_back_to_garden().success:
                            raise RuntimeError("Could not return to the plot after regular harvesting.")
                    elif handle_result.data and handle_result.data.get("stop_input"):
                        stop_input = True
                        raise RuntimeError("Garden care failed") from handle_result.error
                    elif handle_result.data and handle_result.data.get("skip_scan"):
                        raise RuntimeError("Garden care failed") from handle_result.error
                    else:
                        care_failed = True

            # Update plant status only after successful navigation/workflow
            logger.info("Updating plant status at end of gardening run...")
            status_result = self.update_plant_status()
            saved = record_visit(status_result, couch_potatoes_ready)
            
            if not status_result.success:
                logger.warning("Gardening finished without a new plant reading")
                return completed("Gardening finished without a new plant reading")
            # Auto-quit needs a fresh, healthy scan that can arm the next visit.
            from src.garden_auto import next_visit
            reading = self._saved_reading
            if (not stop_input and saved and reading
                    and reading.observed_at >= started and next_visit(reading) is not None):
                return ActionResult.success_result("Gardening automation completed successfully",
                                                   data={"garden_complete": True})
            return completed("Gardening automation completed successfully")
        except ReviewPending as review:
            logger.warning("Seed review selected=%d kept=%d short=%d",
                           review.selected, review.kept, review.short)
            return pause_for_review("seed_review", "Paused for seed review")
        except Exception as e:
            if isinstance(e, (InputStop, PointerInterrupted)):
                stop_input = True
            close_menu()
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
            
            return ActionResult.failure_result("Gardening automation failed", error=e,
                                               data={"stop_input": True} if stop_input else None)
    
    def navigate_to_garden(self) -> ActionResult:
        """Navigate to the main garden area"""
        try:
            logger.info("Navigating to garden area...")
            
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
                logger.info("No care icon detected. Checking the bed directly.")
                return ActionResult.success_result("No plant needs detected", data={'needs_detected': False})
                
        except Exception as e:
            logger.error(f"Failed to check plant needs: {e}")
            return ActionResult.failure_result("Failed to check plant needs", error=e)
    
    def handle_plant_needs(self, *, indicator=True) -> ActionResult:
        """Filter configured spells by fresh bed observations and plant tooltips."""
        from src.utils.garden_targeting import GardenObservationError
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

            from src.automation.garden_care import tend
            casts = tend(needs, indicator=indicator)
            return ActionResult.success_result("Current needs checked", data={"casts": casts})
        except GardenObservationError as e:
            # No spell was armed. Skip further plot work, but allow normal cleanup.
            logger.error("Visual garden care stopped: %s", e)
            return ActionResult.failure_result("Failed to read plant needs", error=e,
                                               data={"skip_scan": True})
        except Exception as e:
            # A spell may still be armed, or the user may have taken control.
            # Do not move the pointer for the usual final hover scan.
            logger.error("Visual garden care stopped: %s", e)
            return ActionResult.failure_result("Failed to handle plant needs", error=e,
                                               data={"stop_input": True})

    def _reset_mouse_after_category_click(self):
        """Move mouse up to avoid tooltip/context bubble obstructing spells."""
        try:
            current_x, current_y = pyautogui.position()
            target_y = max(0, current_y - 100)
            logger.info(f"Resetting mouse to avoid tooltip: moving from ({current_x}, {current_y}) to ({current_x}, {target_y})")
            mouse.move_to(current_x, target_y)
            time.sleep(0.3)
        except Exception as move_err:
            logger.warning(f"Failed to reposition mouse after category click: {move_err}")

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
        """Full-cycle caller. Share the verified Elder sweep with manual harvests."""
        from src.automation.garden_elder import harvest_route
        actions = self.garden_config.get("garden_actions", {})
        if not self._is_garden_actions_enabled() or actions.get("elder_harvest") is not True:
            return ActionResult.failure_result("Elder harvest disabled")
        attempts = harvest_route(detect_game(), actions["mature_perimeter"])
        if not attempts:
            return ActionResult.failure_result("No Elder harvest attempts. Stopping before replanting.")
        return ActionResult.success_result("Elder harvest pass finished")
    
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
                
                mouse.click(center_coords.x, center_coords.y, delay=.5)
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
        """Use the same verified Plant All step if the full cycle is enabled."""
        from src.automation.garden_plant_all import plant_remaining
        navigation = self._navigate_house_front_and_back_to_garden()
        if not navigation.success:
            return navigation
        if plant_remaining(detect_game(), self.garden_config["garden_actions"]["empty_house_items"]):
            return ActionResult.success_result("Verified Plant All")
        return ActionResult.failure_result("Could not verify Plant All")

    def _save_scan(self, reading) -> ActionResult:
        try:
            reading = save_reading(reading)
        except OSError:
            logger.warning("Garden scan storage")
            return ActionResult.failure_result("Could not save plant status")
        logger.info("Garden scan saved")
        self._saved_reading = reading
        try:
            data = self._tracker_data(reading)
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
            logger.warning("Growth estimate unavailable")
            data = None
        return ActionResult.success_result("Plant scan saved", data=data)

    def update_plant_status(self, *, planted=None) -> ActionResult:
        """Read the current plot in place. All workflow branches end at the plants."""
        logger.info("Garden scan waiting")
        stats = ScanStats()
        attempts = 0
        menu = False
        try:
            if planted is not None:
                menu = True
                reading = planted.read_seedling(stats)
                attempts = planted.attempts
                if not reading:
                    logger.warning("Garden scan seedling")
                    return ActionResult.failure_result("Could not verify a new Seedling")
                return self._save_scan(reading)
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
                mouse.move_to(px-3, py+2)
                if game_area(session) != area:
                    logger.warning("Garden scan game")
                    return ActionResult.failure_result("Garden window unavailable")
                mouse.move_to(px, py)
                # Sample once as the tooltip appears and again after it settles.
                reading = None
                for delay in (0.75, 0.85):
                    time.sleep(delay)
                    if game_area(session) != area:
                        logger.warning("Garden scan game")
                        return ActionResult.failure_result("Garden window unavailable")
                    sample = hovered_plant(session, stats)
                    if not sample:
                        continue
                    # Give a partial tooltip one more frame. Keep one whole
                    # observation, never combining fields across frames.
                    if reading is None or sample.stage or sample.condition:
                        reading = sample
                    if reading.progress is not None or reading.stage == "Elder" or reading.condition:
                        break
                if reading:
                    return self._save_scan(reading)
        except OcrUnavailable:
            logger.warning("Garden scan ocr")
            return ActionResult.failure_result("Plant reader unavailable")
        except Exception as error:
            logger.warning("Plant scan error (%s)", type(error).__name__)
            logger.warning("Garden scan capture")
            return ActionResult.failure_result("Plant scan interrupted", data={"stop_input": True})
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
        estimate = growth_estimate(reading)
        # The scheduler treats Elder as ready and checks it again in an hour.
        if reading.stage == "Elder":
            data.update(next_stage="elder", time_to_next_hours=0, modifiers=estimate.modifiers)
        elif estimate.next_stage:
            data.update(next_stage=estimate.next_stage.lower(), time_to_next_hours=estimate.hours,
                        modifiers=estimate.modifiers)
        return data
