"""
Bot execution tracker module for managing bot run times and scheduling
Tracks execution times and calculates next run times for different bot types
"""
import json
import os
from datetime import datetime, timedelta
from typing import Dict, Optional, Any, List
from src.garden_status import stage_check_at
from src.utils.logger import logger
from src.trivia_history import RESET_HOURS


class BotExecutionTracker:
    """Tracks bot execution times and schedules next runs"""
    
    def __init__(self, bot_type: str, tracking_dir: str = "bot_tracking"):
        """
        Initialize the bot execution tracker
        
        Args:
            bot_type: Type of bot (e.g., 'trivia', 'gardening', 'housing')
            tracking_dir: Directory to store tracking files
        """
        self.bot_type = bot_type
        self.tracking_dir = tracking_dir
        self.tracking_file = os.path.join(tracking_dir, f"{bot_type}_execution.json")
        
        # Create tracking directory if it doesn't exist
        os.makedirs(tracking_dir, exist_ok=True)
        
        # Load existing tracking data
        self.tracking_data = self._load_tracking_data()
    
    def _load_tracking_data(self) -> Dict[str, Any]:
        """Load existing tracking data from JSON file"""
        try:
            if os.path.exists(self.tracking_file):
                with open(self.tracking_file, 'r') as f:
                    data = json.load(f)
                    logger.info(f"Loaded tracking data for {self.bot_type} bot")
                    return data
            else:
                logger.info(f"No existing tracking data found for {self.bot_type} bot")
                return {}
        except Exception as e:
            logger.error(f"Error loading tracking data for {self.bot_type} bot: {e}")
            return {}
    
    def reload_tracking_data(self) -> bool:
        """Reload tracking data from file (useful when reusing tracker instance)"""
        try:
            self.tracking_data = self._load_tracking_data()
            logger.info(f"Reloaded tracking data for {self.bot_type} bot")
            return True
        except Exception as e:
            logger.error(f"Error reloading tracking data for {self.bot_type} bot: {e}")
            return False
    
    def _save_tracking_data(self) -> bool:
        """Save tracking data to JSON file"""
        try:
            with open(self.tracking_file, 'w') as f:
                json.dump(self.tracking_data, f, indent=2, default=str)
            logger.info(f"Saved tracking data for {self.bot_type} bot")
            return True
        except Exception as e:
            logger.error(f"Error saving tracking data for {self.bot_type} bot: {e}")
            return False
    
    def start_execution(self, additional_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Record the start of bot execution
        
        Args:
            additional_data: Any additional data to track (e.g., trivia count, plant count)
            
        Returns:
            Dict containing execution info
        """
        start_time = datetime.now()
        execution_id = f"{self.bot_type}_{start_time.strftime('%Y%m%d_%H%M%S')}"
        
        execution_data = {
            "execution_id": execution_id,
            "bot_type": self.bot_type,
            "start_time": start_time,
            "status": "running",
            "additional_data": additional_data or {}
        }
        
        # Preserve previous executions and add the current one
        # Note: We do NOT save to file here - only save on successful completion
        existing_executions = self.tracking_data.get("executions", [])
        # Don't add current execution yet - it will be added when completed
        self.tracking_data["executions"] = existing_executions  # Keep previous executions
        self.tracking_data["last_execution"] = execution_data
        
        logger.info(f"Started {self.bot_type} bot execution: {execution_id} (keeping {len(existing_executions)} previous executions)")
        return execution_data
    
    def complete_execution(self, execution_id: str, success: bool = True, 
                          execution_summary: Optional[Dict[str, Any]] = None,
                          next_run_interval_hours: float = 20.0) -> Dict[str, Any]:
        """
        Record the completion of bot execution and calculate next run time
        
        Args:
            execution_id: ID of the execution to complete
            success: Whether the execution was successful
            execution_summary: Summary of what was accomplished
            next_run_interval_hours: Hours until next run (default 20.0 for trivia)
            
        Returns:
            Dict containing completion info and next run time
        """
        end_time = datetime.now()
        next_run_time = end_time + timedelta(hours=next_run_interval_hours)
        
        # Get the execution record to complete from last_execution
        execution_to_complete = self.tracking_data.get("last_execution")
        
        if not execution_to_complete or execution_to_complete.get("execution_id") != execution_id:
            logger.error(f"Execution ID {execution_id} not found in tracking data or doesn't match last execution")
            return {}
        
        # Complete the execution
        execution_to_complete["end_time"] = end_time
        execution_to_complete["duration_seconds"] = (end_time - execution_to_complete["start_time"]).total_seconds()
        execution_to_complete["duration_formatted"] = str(end_time - execution_to_complete["start_time"]).split('.')[0]  # Remove microseconds
        execution_to_complete["status"] = "completed" if success else "failed"
        execution_to_complete["success"] = success
        execution_to_complete["execution_summary"] = execution_summary or {}
        execution_to_complete["next_run_time"] = next_run_time
        
        # Add completed execution to the list (keeping history)
        existing_executions = self.tracking_data.get("executions", [])
        existing_executions.append(execution_to_complete)
        
        self.tracking_data = {
            "executions": existing_executions,
            "last_execution": execution_to_complete,
            "next_run_time": next_run_time
        }
        
        logger.info(f"Completed execution {execution_id}. Total executions in history: {len(existing_executions)}")
        
        # Only save to file if execution was successful
        if success:
            self._save_tracking_data()
            logger.info(f"Saved tracking data for successful {self.bot_type} bot execution: {execution_id}")
        else:
            logger.info(f"Not saving tracking data for failed {self.bot_type} bot execution: {execution_id}")
        
        completion_info = {
            "execution_id": execution_id,
            "end_time": end_time,
            "next_run_time": next_run_time,
            "success": success,
            "execution_summary": execution_summary or {}
        }
        
        status_text = "completed successfully" if success else "failed"
        logger.info(f"{self.bot_type} bot execution {status_text}: {execution_id}")
        if success:
            logger.info(f"Next {self.bot_type} bot run scheduled for: {next_run_time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        return completion_info
    
    def get_last_execution_info(self) -> Optional[Dict[str, Any]]:
        """Get information about the last execution"""
        return self.tracking_data.get("last_execution")
    
    def get_next_run_time(self) -> Optional[datetime]:
        """Get the next scheduled run time"""
        next_run_str = self.tracking_data.get("next_run_time")
        if next_run_str:
            if isinstance(next_run_str, str):
                return datetime.fromisoformat(next_run_str)
            return next_run_str
        return None
    
    def is_time_to_run(self) -> bool:
        """Check if it's time to run the bot based on the next run time"""
        next_run = self.get_next_run_time()
        if not next_run:
            logger.info(f"No previous {self.bot_type} bot execution found - time to run!")
            return True
        
        current_time = datetime.now()
        is_ready = current_time >= next_run
        
        if is_ready:
            logger.info(f"It's time to run the {self.bot_type} bot (scheduled for {next_run.strftime('%Y-%m-%d %H:%M:%S')})")
        else:
            time_until_next = next_run - current_time
            logger.info(f"{self.bot_type} bot not ready to run yet. Next run in: {str(time_until_next).split('.')[0]}")
        
        return is_ready
    
    def get_execution_history(self, limit: int = 10) -> list:
        """Get recent execution history"""
        executions = self.tracking_data.get("executions", [])
        return executions[-limit:] if limit > 0 else executions
    
    def get_execution_stats(self) -> Dict[str, Any]:
        """Get execution statistics"""
        executions = self.get_execution_history(limit=0)
        
        if not executions:
            return {
                "total_executions": 0,
                "successful_executions": 0,
                "failed_executions": 0,
                "success_rate": 0.0,
                "average_duration_seconds": 0.0
            }
        
        total = len(executions)
        successful = sum(1 for e in executions if e.get("success", False))
        failed = total - successful
        success_rate = (successful / total * 100) if total > 0 else 0.0
        
        # Calculate average duration for completed executions
        completed_executions = [e for e in executions if e.get("duration_seconds") is not None]
        avg_duration = sum(e["duration_seconds"] for e in completed_executions) / len(completed_executions) if completed_executions else 0.0
        
        return {
            "total_executions": total,
            "successful_executions": successful,
            "failed_executions": failed,
            "success_rate": round(success_rate, 2),
            "average_duration_seconds": round(avg_duration, 2),
            "average_duration_formatted": str(timedelta(seconds=int(avg_duration))).split('.')[0]
        }


class TriviaBotTracker(BotExecutionTracker):
    """Summaries of trivia runs. Per-quiz timestamps live in QuizHistory."""
    
    def __init__(self, tracking_dir: str = "bot_tracking", *, practice=False):
        self.practice = practice
        super().__init__("trivia_practice" if practice else "trivia", tracking_dir)
    
    def start_execution(self, additional_data=None):
        # Migrate the older successful-only payload before replacing last_execution.
        previous = self.tracking_data.get("last_execution", {})
        if previous.get("success") and not self.tracking_data.get("next_run_time"):
            previous_next = previous.get("next_run_time")
            self.tracking_data["next_run_time"] = (
                previous_next.get("iso") if isinstance(previous_next, dict) else previous_next)
            self.tracking_data["last_successful_execution"] = previous
        return super().start_execution(additional_data)

    def complete_execution(self, execution_id: str, success: bool = True,
                           trivia_count: int = 0, execution_summary=None):
        """Persist every result, while failed attempts do not reset eligibility."""
        current = self.tracking_data.get("last_execution")
        if not current or current.get("execution_id") != execution_id:
            raise ValueError("Execution ID does not match the active trivia run")
        end = datetime.now()
        start = current.get("start_time")
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
        duration = (end - start).total_seconds() if isinstance(start, datetime) else 0.0
        summary = dict(execution_summary or {})
        summary["trivias_completed"] = trivia_count
        completed = dict(current, end_time=end.isoformat(), duration_seconds=duration,
                         status="completed" if success else "failed", success=success,
                         execution_summary=summary)
        completed["start_time"] = start.isoformat() if isinstance(start, datetime) else start
        history = list(self.tracking_data.get("executions", []))
        if not self.practice and len(history) >= 100:
            from src.trivia_stats import completed_days
            self.tracking_data["completed_days"] = sorted(d.isoformat() for d in completed_days(self.tracking_data))
        history.append(completed)
        self.tracking_data["executions"] = history[-100:]
        self.tracking_data["last_execution"] = completed
        no_new_reward = summary.get("previously_completed") or summary.get("reward_unavailable")
        if success and (trivia_count or not no_new_reward):
            self.tracking_data["last_successful_execution"] = completed
            if not self.practice:
                self.tracking_data["next_run_time"] = (end + timedelta(hours=RESET_HOURS)).isoformat()
        if not self._save_tracking_data():
            raise OSError("Could not persist trivia execution result")
        return {"execution_id": execution_id, "end_time": end,
                "next_run_time": self.get_next_run_time(), "success": success,
                "execution_summary": summary}


class GardeningBotTracker(BotExecutionTracker):
    """Specialized tracker for gardening bot with plant-specific data"""
    
    def __init__(self, tracking_dir: str = "bot_tracking"):
        super().__init__("gardening", tracking_dir)

    def get_next_run_time(self) -> Optional[datetime]:
        """Read the compact gardening record, falling back to older flat schedules."""
        last = self.tracking_data.get("last_execution") or {}
        nested = last.get("next_run_time") if isinstance(last, dict) else None
        for raw in (nested, self.tracking_data.get("next_run_time")):
            if isinstance(raw, dict):
                raw = raw.get("iso")
            if isinstance(raw, str):
                try:
                    raw = datetime.fromisoformat(raw)
                except ValueError:
                    continue
            if isinstance(raw, datetime):
                # The scheduler compares local wall times with datetime.now().
                return raw.astimezone().replace(tzinfo=None) if raw.tzinfo else raw
        return None

    def get_execution_history(self, limit: int = 10) -> list:
        """Current gardening files keep one execution instead of an array."""
        history = super().get_execution_history(limit)
        last = self.tracking_data.get("last_execution")
        if history or not isinstance(last, dict) or last.get("status") == "running":
            return history
        duration = last.get("duration")
        if isinstance(duration, dict) and "duration_seconds" not in last:
            return [dict(last, duration_seconds=duration.get("seconds"))]
        return [last]
    
    def complete_execution(self, execution_id: str, success: bool = True, 
                          plant_data: Optional[Dict[str, Any]] = None, 
                          actions_performed: Optional[List[str]] = None,
                          execution_summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Complete gardening bot execution with gardening-specific data
        
        Args:
            execution_id: ID of the execution to complete
            success: Whether the execution was successful
            plant_data: Current plant status data
            actions_performed: List of actions performed (e.g., ['harvest', 'replant', 'needs_handling'])
            execution_summary: Additional execution summary data
            
        Returns:
            Dict containing completion info and next run time
        """
        summary = execution_summary or {}
        summary["plant_data"] = plant_data or {}
        summary["actions_performed"] = actions_performed or []

        # Gather current execution (started earlier)
        current_exec = self.tracking_data.get("last_execution")
        if not current_exec or current_exec.get("execution_id") != execution_id:
            logger.error(f"Execution ID {execution_id} not found in tracking data or doesn't match last execution")
            return {}

        # A review can succeed without completing a visit. Restore the last
        # saved reading and schedule instead of calculating a new visit time.
        if success and summary.get("paused"):
            logger.info("Gardening paused for %s. Visit history unchanged.", summary["paused"])
            self.reload_tracking_data()
            return {"execution_id": execution_id, "end_time": datetime.now(),
                    "next_run_time": self.get_next_run_time(), "success": True,
                    "status": "paused", "execution_summary": summary}

        # Compute end and next run times
        end_time = datetime.now()
        start_time = current_exec.get("start_time")
        duration_td = (end_time - start_time) if isinstance(start_time, datetime) else None
        duration_seconds = duration_td.total_seconds() if duration_td else 0.0
        duration_formatted = str(duration_td).split('.')[0] if duration_td else "0:00:00"

        # Extract gardening-specific fields
        plant_info = plant_data or {}
        current_stage = plant_info.get("current_stage")
        next_stage = plant_info.get("next_stage")
        time_to_next_hours = plant_info.get("time_to_next_hours")
        if time_to_next_hours is None:
            next_run_time = end_time + timedelta(hours=6)
        elif time_to_next_hours <= 0:
            # Retry an already-ready plant in an hour.
            next_run_time = end_time + timedelta(hours=1)
        else:
            observed_at = plant_info.get("observed_at") or end_time.timestamp()
            next_run_time = datetime.fromtimestamp(stage_check_at(
                observed_at, time_to_next_hours, current_stage, plant_info.get("mature_since")))
        modifiers = plant_info.get("modifiers", {})
        likes_seen = list(plant_info.get("likes", modifiers.keys()))

        # Time to next formatted
        if isinstance(time_to_next_hours, (int, float)) and time_to_next_hours is not None:
            ttn_seconds = int(time_to_next_hours * 3600)
            ttn_td = timedelta(seconds=ttn_seconds)
            time_to_next_formatted = str(ttn_td)
        else:
            time_to_next_formatted = None

        # Build display (12-hour) and ISO strings
        def fmt_display(dt: datetime) -> str:
            return dt.strftime('%Y-%m-%d %I:%M:%S %p')

        def fmt_iso(dt: datetime) -> str:
            return dt.isoformat()

        status = "completed" if success else "failed"
        if success and summary.get("plant_scan") == "missed":
            status = "partial"
        last_execution = {
            "execution_id": execution_id,
            "bot_type": self.bot_type,
            "start_time": {
                "iso": fmt_iso(start_time) if isinstance(start_time, datetime) else str(start_time),
                "display": fmt_display(start_time) if isinstance(start_time, datetime) else str(start_time)
            },
            "end_time": {
                "iso": fmt_iso(end_time),
                "display": fmt_display(end_time)
            },
            "duration": {
                "seconds": duration_seconds,
                "display": duration_formatted
            },
            "likes_seen": likes_seen,
            "dislikes_seen": list(plant_info.get("dislikes", ())),
            "current_stage": current_stage,
            "next_stage": next_stage,
            "time_to_next": {
                "hours": time_to_next_hours,
                "display": time_to_next_formatted
            },
            "next_run_time": {
                "iso": fmt_iso(next_run_time),
                "display": fmt_display(next_run_time)
            },
            "status": status,
            "success": success
        }

        # Also keep the full summary inside last_execution for debugging, if desired
        last_execution["execution_summary"] = summary

        # Only write to disk on success, and overwrite the file with only last_execution
        saved = False
        if success:
            self.tracking_data = {
                "last_execution": last_execution
            }
            saved = self._save_tracking_data()
            if saved:
                logger.info(f"Saved gardening last_execution for {execution_id}")
        else:
            logger.info(f"Not saving tracking data for failed {self.bot_type} bot execution: {execution_id}")

        return {
            "execution_id": execution_id,
            "saved": saved,
            "end_time": end_time,
            "next_run_time": next_run_time,
            "success": success,
            "execution_summary": summary
        }
    
    def update_plant_status(self, plant_status: Dict[str, Any]) -> bool:
        """
        Update plant status in the current execution
        
        Args:
            plant_status: Plant status data to store
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Get the current execution
            current_execution = self.tracking_data.get("last_execution")
            if not current_execution or current_execution.get("status") != "running":
                logger.warning("No active gardening execution to update plant status")
                return False
            
            # Add plant status to execution summary
            if "execution_summary" not in current_execution:
                current_execution["execution_summary"] = {}
            
            if "plant_status_updates" not in current_execution["execution_summary"]:
                current_execution["execution_summary"]["plant_status_updates"] = []
            
            # Add timestamp to plant status
            plant_status_with_timestamp = {
                **plant_status,
                "timestamp": datetime.now().isoformat()
            }
            
            current_execution["execution_summary"]["plant_status_updates"].append(plant_status_with_timestamp)
            
            # Note: We do NOT save to file here - only save on successful completion
            # The plant status will be saved when complete_execution() is called with success=True
            logger.info(f"Updated plant status in memory for {self.bot_type} execution")
            return True
            
        except Exception as e:
            logger.error(f"Failed to update plant status in tracker: {e}")
            return False
    
    def get_plant_status_history(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get recent plant status history from executions
        
        Args:
            limit: Maximum number of status updates to return
            
        Returns:
            List of plant status updates
        """
        try:
            all_updates = []
            
            executions = self.get_execution_history(limit=0)
            logger.debug(f"Found {len(executions)} executions in tracking data")
            
            # Get plant status updates from all executions
            for execution in executions:
                execution_summary = execution.get("execution_summary", {})
                
                # Check for plant_status_updates array (newer format)
                plant_updates = execution_summary.get("plant_status_updates", [])
                if plant_updates:
                    logger.debug(f"Found {len(plant_updates)} plant_status_updates in execution")
                all_updates.extend(plant_updates)
                
                # Also check for plant_data directly (for backward compatibility)
                plant_data = execution_summary.get("plant_data")
                if plant_data and isinstance(plant_data, dict):
                    logger.debug(f"Found plant_data in execution: {plant_data.get('current_stage', 'N/A')}")
                    # Add timestamp if not present
                    if "timestamp" not in plant_data:
                        stamp = execution.get("end_time") or execution.get("start_time", "")
                        if isinstance(stamp, dict):
                            stamp = stamp.get("iso", "")
                        plant_data_with_timestamp = {
                            **plant_data,
                            "timestamp": stamp
                        }
                    else:
                        plant_data_with_timestamp = plant_data
                    all_updates.append(plant_data_with_timestamp)
            
            logger.debug(f"Total plant status updates found: {len(all_updates)}")
            
            # Sort by timestamp (most recent first)
            all_updates.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
            
            return all_updates[:limit] if limit > 0 else all_updates
            
        except Exception as e:
            logger.error(f"Failed to get plant status history: {e}")
            return []
    
    def get_gardening_stats(self) -> Dict[str, Any]:
        """
        Get gardening-specific statistics
        
        Returns:
            Dict containing gardening statistics
        """
        try:
            base_stats = self.get_execution_stats()
            
            # Add gardening-specific stats
            total_harvests = 0
            total_replants = 0
            total_needs_handled = 0
            
            for execution in self.get_execution_history(limit=0):
                actions = execution.get("execution_summary", {}).get("actions_performed", [])
                total_harvests += actions.count("harvest")
                total_replants += actions.count("replant")
                total_needs_handled += actions.count("needs_handling")
            
            gardening_stats = {
                **base_stats,
                "total_harvests": total_harvests,
                "total_replants": total_replants,
                "total_needs_handled": total_needs_handled,
                "average_actions_per_run": (total_harvests + total_replants + total_needs_handled) / max(base_stats["total_executions"], 1)
            }
            
            return gardening_stats
            
        except Exception as e:
            logger.error(f"Failed to get gardening stats: {e}")
            return self.get_execution_stats()
