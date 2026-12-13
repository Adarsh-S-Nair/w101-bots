#!/usr/bin/env python3
"""
Command-line utility to check plant status and automation recommendations
Usage: python check_plants.py [--export-csv] [--schedule]
"""
import argparse
import json
from datetime import datetime
from src.utils.automation_scheduler import AutomationScheduler
from src.utils.logger import logger

def main():
    parser = argparse.ArgumentParser(description="Check plant status and automation recommendations")
    parser.add_argument("--export-csv", action="store_true", help="Export plant schedule to CSV")
    parser.add_argument("--schedule", action="store_true", help="Show detailed plant schedule")
    parser.add_argument("--json", action="store_true", help="Output in JSON format")
    
    args = parser.parse_args()
    
    try:
        scheduler = AutomationScheduler()
        
        if args.schedule:
            # Show detailed schedule
            schedule = scheduler.get_plant_schedule()
            if args.json:
                print(json.dumps(schedule, indent=2))
            else:
                print_plant_schedule(schedule)
        else:
            # Show automation status
            status = scheduler.get_automation_status()
            if args.json:
                print(json.dumps(status, indent=2))
            else:
                print_automation_status(status)
        
        if args.export_csv:
            success = scheduler.export_schedule_csv()
            if success:
                print("\nPlant schedule exported to data/gardening_schedule.csv")
            else:
                print("\nFailed to export CSV")
                
    except Exception as e:
        logger.error(f"Failed to check plants: {e}")
        print(f"Error: {e}")


def print_next_check(data, due):
    if data.get("error"):
        print("Schedule unavailable:", data["error"])
        return
    print("Check now" if due else "Wait for the next check")
    when = data.get("next_run_time")
    if when:
        print("Recommended next check:", datetime.fromisoformat(when).strftime("%Y-%m-%d %H:%M:%S"))


def print_automation_status(status):
    print_next_check(status, status.get("should_run_bot"))
    for recommendation in status.get("recommendations", []):
        print("-", recommendation)


def print_plant_schedule(schedule):
    print_next_check(schedule, schedule.get("should_run_now"))
    history = schedule.get("plant_status_history", [])
    if not history:
        print("No recent plant readings.")
    for plant in history:
        stage = plant.get("current_stage") or "unknown"
        target = plant.get("next_stage")
        progress = plant.get("progress")
        if target and target != stage and progress is not None:
            stage += f" ({progress}% toward {target})"
        print(f"{plant.get('plant_name', 'Plant')} - {stage}")


if __name__ == "__main__":
    main()
