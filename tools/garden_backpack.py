"""Run only the pre-harvest Backpack check. No harvesting or selling."""
import logging

from src.automation.garden_backpack import elder_space
from src.automation.seed_preview import ReviewPending
from tools.garden_stop import wait_for_start


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    print("Backpack preview only. No selling or harvesting.")
    print("Stand at Red Barn Farm with all menus closed and other bots stopped.")
    try:
        session, _ = wait_for_start()
        if elder_space(session):
            print("Enough space for the plot. Quick Sell skipped.")
        else:
            print("Not enough backpack space. No selection made.")
    except ReviewPending as review:
        print(f"Review in Quick Sell: {review.selected} selected, {review.kept} unchecked.")
        if review.short:
            print(f"You'd still need to clear {review.short} more items.")
    except Exception as error:
        print(f"Preview stopped: {error}")
        print("Discard any incomplete selection. Nothing was sold.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
