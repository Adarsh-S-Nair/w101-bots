"""Find Sparkling Elves for a Guide parent and hatch only a verified perfect pair."""
from dataclasses import asdict

from src.navigation import navigate
from src.navigation.pavilion import HATCHMAKING_KIOSK
from src.pet_builds import load_builds
from src.pet_collection import load_collection
from src.pet_eggs import load_eggs
from src.pet_family import Family
from src.pet_strategy import HATCH_GOLD, rank_partner, search_body
from src.utils.egg_result import record_result, open_backpack
from src.utils.backpack_egg import hatch_and_read
from src.utils.kiosk_hatch import submit_hatch
from src.utils import kiosk_screen as screen
from src.utils.pet_kiosk import Comparison
from src.utils.pet_menu import Unreadable
from src.utils.pet_training import TrainingGame


CATALOG_ARROWS = ("next page", "previous page")


def saved_search(path, request):
    """Revalidate the launcher's snapshots before activating the game."""
    def matches(value, key):
        data = {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(value).items()}
        return data == request[key]

    goals = [g for g in load_builds(path) if matches(g, "goal")]
    pets = [p for p in load_collection(path.with_name("pet-collection.json"))
            if matches(p, "parent")]
    if len(goals) != 1 or len(pets) != 1:
        raise Unreadable("The goal or parent changed. Save the goal and reopen Guide.")
    goal, parent = goals[0], pets[0]
    donors = Family.load(path.with_name("pet-family.json")).donors(goal)
    if search_body(goal, parent, donors) != "Sparkling Elf":
        raise Unreadable("No verified exclusive route for this goal and parent.")
    return goal, parent, donors


class KioskGame(TrainingGame):
    pause_on_motion = False
    stopped_message = "Search stopped."

    def choose(self, page, action):
        # Only browsing arrows on comparison pages. A live re-read after moving
        # catches a changed client screen, a relocated control or a new pet.
        detect = screen.comparison if page.comparison else (
            screen.home if page.state == "home" else screen.catalog)
        point = page.target(action)
        target = tuple(a+b for a, b in zip(self.area, point))
        self.move(target, seconds=.12)
        # One retry for the highlight animation. Never repeat a mouse-down.
        for delay in (.05, .12):
            self.wait(delay)
            live = detect(self.frame())
            if live and action in live.controls:
                break
        else:
            raise Unreadable(f"Couldn’t verify {action} under the pointer.")
        if live.target(action) != point:
            raise Unreadable(f"The kiosk moved before {action}.")
        if page.state != live.state and action not in ("Exclusive Pets", "Sparkling Elf"):
            if (not page.comparison or not live.comparison or live.tooltip != action or
                    page.comparison.signature(hover=action) != live.comparison.signature(hover=action)):
                raise Unreadable(f"The kiosk selection changed before {action}.")
        self._click_at_cursor(target)
        self._confirm_release(action)
        # Move off controls so hover highlights and tooltips never drive paging.
        if page.comparison:
            # Moving straight down from a header arrow can hover the equip
            # badge or portrait. Leave both pets unobscured for the next read.
            x, y = page.origin
            park = (self.area[0] + round(x + 589*page.scale),
                    self.area[1] + round(y + 180*page.scale))
        elif action == "Browse by Type" or action in CATALOG_ARROWS:
            # Let the kiosk process the release before moving off the arrow.
            # Park on the spine, clear of the type button and incoming talents.
            if action in CATALOG_ARROWS:
                self.wait(.12)
            x, y = page.origin
            park = (self.area[0] + round(x + 724*page.scale),
                    self.area[1] + round(y + 600*page.scale))
        else:
            park = (target[0], target[1] + round(65*page.scale))
        self.move(park, seconds=.06)


def _wait(game, detect, label, previous=None, *, repeat_after=None):
    last, stable = None, 0
    for _ in range(18):
        game.wait(.09)
        page = detect(game.frame())
        if not page or page.tooltip:
            last, stable = None, 0
            continue
        stable = stable + 1 if last == page.state else 1
        last = page.state
        if previous is None or page.state != previous.state:
            if stable >= 2:
                return page
        elif repeat_after is not None and stable >= repeat_after:
            # The caller decides whether a stable repeat is a duplicate donor
            # or a catalog page that never turned.
            return page
    raise Unreadable(f"Couldn’t confirm {label}. Check the kiosk and try again.")


def _open_catalog(game, report, trace):
    frame = game.frame()
    catalog = screen.catalog(frame)
    if catalog:
        return catalog
    home = screen.home(frame)
    current = None if home else screen.comparison(frame)
    if current:
        # A retry can start on the previous pair. Recheck Pet Tome
        # eligibility through the catalog before considering any hatch.
        if "back to Browse Pets" not in current.controls:
            raise Unreadable("Go back to Browse Pets so I can verify the Pet Tome first.")
        report("Returning to Browse Pets to check the Pet Tome…")
        game.choose(current, "back to Browse Pets")
        home = _wait(game, lambda f: screen.catalog(f) or screen.home(f), "Browse Pets")
        if home.state != "home":
            return home
    if not home:
        navigate(game, HATCHMAKING_KIOSK, report=report, trace=trace)
        report("Opening the Hatchmaking Kiosk…")
        if not HATCHMAKING_KIOSK.arrived(game.frame()):
            raise Unreadable("The Hatchmaking Kiosk prompt disappeared.")
        game.interact()
        home = _wait(game, screen.home, "Hatchmaking")
    report("Opening Browse Pets…")
    game.choose(home, "Browse Pets")
    return _wait(game, screen.catalog, "Browse Pets")


def _turn_catalog_page(game, page, direction, report):
    """Retry only a verified, unchanged catalog arrow. Never retry a donor click."""
    if direction not in CATALOG_ARROWS or not page.state[0]:
        raise Unreadable("Expected an Exclusive Pets page arrow.")
    target = page.target(direction)
    for attempt in range(3):
        if attempt:
            report(f"Exclusive Pets page unchanged · Retrying {direction} ({attempt}/2)")
        game.choose(page, direction)
        live = _wait(game, screen.catalog, "another Exclusive Pets page", page, repeat_after=12)
        if not live.state[0]:
            raise Unreadable("The kiosk left Exclusive Pets while paging.")
        # Compare the list of names, not the selected pet or Pet Tome status.
        if live.state[3] != page.state[3]:
            return live
        if live.state != page.state or live.target(direction) != target:
            raise Unreadable("The kiosk selection or arrow moved while paging.")
        page = live
    raise Unreadable(f"The {direction} arrow didn’t change the Exclusive Pets page after 3 attempts.")


def _find_elf(game, page, report):
    if not page.state[0]:
        report("Opening Exclusive Pets…")
        game.choose(page, "Exclusive Pets")
        page = _wait(game, screen.catalog, "Exclusive Pets", page)
    # Start from any catalog page. Search forward, then back if necessary.
    direction = "next page"
    for i in range(20):
        if not page.state[0]:
            raise Unreadable("Couldn’t verify the Exclusive Pets tab.")
        if "Sparkling Elf" in page.controls:
            if not page.state[1]:
                game.choose(page, "Sparkling Elf")
                page = _wait(game, screen.catalog, "the Sparkling Elf selection", page)
            if "Browse by Type" not in page.controls:
                raise Unreadable("Couldn’t verify Sparkling Elf is absent from your Pet Tome. Check body eligibility.")
            report("Sparkling Elf · In Pet Tome? No")
            game.choose(page, "Browse by Type")
            return _wait(game, screen.comparison, "the two kiosk Talents panels")
        if direction not in page.controls:
            direction = "previous page"
            if direction not in page.controls:
                break
        report(f"Looking for Sparkling Elf · {i+1} pages checked")
        page = _turn_catalog_page(game, page, direction, report)
    raise Unreadable("Couldn’t find Sparkling Elf in Exclusive Pets.")


def _select_parent(game, page, parent, report):
    seen = set()
    report(f"Finding {parent.name} in My Pet…")
    for _ in range(100):
        key = page.comparison.signature(0)
        if key in seen:
            break
        seen.add(key)
        if page.comparison.owned_key() == parent.key:
            own = page.comparison.owned()
            if ((own.name.casefold(), own.body.casefold()) == parent.key
                    and own.displayed_stats == parent.caps and set(own.talents) == set(parent.talents)):
                return page, own
            raise Unreadable(f"{parent.name}’s stats or talents changed. Rescan this pet.")
        game.choose(page, "next parent")
        page = _wait(game, screen.comparison, "the next owned pet", page)
    raise Unreadable(f"Couldn’t find {parent.name} in My Pet.")


def _scan(game, page, own, goal, donors, report, trace, limit=200, *, hatch_gold=None, egg_path=None):
    owned = page.comparison.signature(0)
    order, results = [], {}
    skipped = 0
    end = "scan limit"
    for index in range(limit):
        signature = page.comparison.signature(0)
        if signature != owned:
            # A one-pixel shift of either tab can change the normalized crop.
            if page.comparison.owned() != own:
                raise Unreadable("The selected parent changed during the search.")
            owned = signature
        # A repeated first pet isn't proof of wraparound. Keep every position
        # for the return trip, even when the visible donor details repeat.
        order.append(page.comparison.signature(1))
        try:
            donor = page.comparison.donor()
        except Unreadable:
            skipped += 1
            report(f"Listing {index+1}/{limit} unreadable · Skipping")
            if skipped >= 3 and not results:
                raise Unreadable("Couldn’t verify Sparkling Elf listings. Check the Talents panels.")
        else:
            if donor.body != "Sparkling Elf":
                raise Unreadable("The kiosk left Sparkling Elf. Search stopped.")
            priority, perfect, row = rank_partner(Comparison(own, donor), goal, donors)
            # Keep the nearest occurrence of each distinct visible candidate.
            repeated = donor in results
            results[donor] = (priority, index, donor, row)
            trace(listing=index+1, repeated=repeated, **row)
            report(f"{index+1}/{limit} · {donor.name} · {row['matches']}/5 · {row['verdict']}"
                   + (" · Same details" if repeated else ""))
            if perfect:
                end = "full coverage and max stats"
                break
        if "next donor" not in page.controls:
            end = "no next arrow"
            break
        if index + 1 < limit:
            game.choose(page, "next donor")
            page = _wait(game, screen.comparison, "the next kiosk listing", page, repeat_after=4)
    if not results:
        raise Unreadable("No readable kiosk pets found.")
    ranked = sorted(results.values(), key=lambda item: item[:2], reverse=True)
    _, best, winner, _ = ranked[0]
    if index != best:
        report(f"Returning to {winner.name}…")
    # Only accept an unchanged frame on the way back where we saw a duplicate.
    for step in range(index-1, best-1, -1):
        game.choose(page, "previous donor")
        page = _wait(game, screen.comparison, "the expected donor", page,
                     repeat_after=4 if order[step] == order[step+1] else None)
        if ((page.comparison.signature(0) != owned and page.comparison.owned() != own)
                or page.comparison.signature(1) != order[step]):
            raise Unreadable("Kiosk order changed while returning. Run Find Partner again.")
    current = _wait(game, screen.comparison, "the final pairing")
    pair = current.comparison.read()
    if pair != Comparison(own, winner):
        raise Unreadable("The final comparison changed. Check both pets.")
    game.wait(0)
    result = dict(parent=own.name, checked=len(order), skipped=skipped, end=end,
                  top=[entry[3] for entry in ranked[:3]])
    if hatch_gold == HATCH_GOLD and rank_partner(pair, goal, donors)[1]:
        if egg_path is not None:
            try:
                load_eggs(egg_path)
            except (OSError, ValueError) as exc:
                raise Unreadable("Check the saved egg inventory before hatching. No gold spent.") from exc
        submit_hatch(game, current, report, trace)
        result["hatchGold"] = HATCH_GOLD
        if egg_path is not None:
            egg = record_result(game, current, own.name, winner.name, egg_path, report, trace,
                                goal=goal, partner=winner)
            open_backpack(game, current, report)
            child, _ = hatch_and_read(game, egg, egg_path, report)
            result["child"] = asdict(child)
            result["eggStatus"] = f"{egg.name} · Baby verified"
    return result


def find_partner(game, goal, parent, donors, report, trace, *, hatch_gold=None, egg_path=None):
    catalog = _open_catalog(game, report, trace)
    page = _find_elf(game, catalog, report)
    page, own = _select_parent(game, page, parent, report)
    report(f"Comparing Sparkling Elves for {own.name}…")
    return _scan(game, page, own, goal, donors, report, trace, hatch_gold=hatch_gold, egg_path=egg_path)
