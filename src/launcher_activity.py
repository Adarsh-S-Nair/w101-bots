"""Translate bot output into a small, safe vocabulary for Activity and diagnostics."""
from dataclasses import dataclass
from datetime import datetime
import re

from src.quest_combat import ATTACKS


@dataclass(frozen=True)
class Event:
    level: str
    title: str
    code: str
    source: str = "launcher"
    detail: str = ""


@dataclass(frozen=True)
class ProgressEvent(Event):
    number: int = 0
    total: int = 0


# Never pass arbitrary stdout, UI text, answers, file paths or exceptions to
# the activity feed or the copyable report. The original file logger is separate.
STEPS = {
    "Entering the selected level 1 wizard": ("quest.enter", "Entering the selected level 1 wizard"),
    "Skipping the optional tutorial": ("quest.tutorial", "Skipping the tutorial"),
    "Quest reached map edge": ("quest.edge", "Reached a visible boundary after combat"),
    "Quest following map edge": ("quest.edge", "Following a visible boundary past a patrol"),
    "Quest returning to edge": ("quest.rejoin", "Moving back toward the nearby edge"),
    "Quest following refuge": ("quest.refuge", "Following clear ground toward the far edge"),
    "Quest following mapped path": ("quest.path", "Steering along a clear path"),
    "Quest clearing inside corner": ("quest.corner", "Following the path around an obstacle"),
    "Quest passing unrelated speaker": ("quest.pass_npc", "Walking past another character"),
    "Quest mapping passage": ("quest.map_passage", "Mapping a route across open ground"),
    "Quest waiting for gap": ("quest.gap", "Checking where patrols will cross the route"),
    "Quest crossing to waypoint": ("quest.waypoint", "Crossing to the next clear area"),
    "Quest reached waypoint": ("quest.landed", "Verified the landing"),
    "Quest checking ground": ("quest.check_ground", "Checking the route and nearby patrols"),
    "Quest clear crossing": ("quest.crossing", "Crossing after a clear view of the far side"),
    "Quest movement policy=hud_live": ("quest.learned", "Following Quest Helper with the live ML model"),
    "Quest helper temporarily obscured": ("quest.rechecking", "Rechecking the tracked quest"),
    "Quest helper recovered": ("quest.recovered", "Quest confirmed · Resuming navigation"),
    "Quest movement test finished": ("quest.navigation_end", "Verified the tracked talk prompt"),
    "Quest movement test": ("quest.navigation", "Testing movement only · No quest interactions"),
    "Quest approaching visible speaker": ("quest.speaker", "Walking toward the quest speaker"),
    "Quest step limit reached": ("quest.limit", "Completed the requested quest steps"),
    "Quest scanning for patrol": ("quest.scan", "Looking around for the quest enemy"),
    "Quest checking realms": ("quest.realms", "Checking the current realm population"),
    "Quest staying in Perfect realm": ("quest.stay", "Current realm is Perfect · Staying here"),
    "Quest quiet realm verified": ("quest.quiet", "Verified arrival in the selected realm"),
    "Quest journal check": ("quest.journal", "Checking the quest journal"),
    "Quest helper enable": ("quest.helper", "Turning on Quest Helper"),
    "Quest waiting for patrol": ("quest.patrol", "Waiting for a clear path past another patrol"),
    "Quest passing patrol on sidewalk": ("quest.sidewalk", "Following the sidewalk past another patrol"),
    "Quest following arrow": ("quest.follow", "Following the quest arrow"),
    "Quest starting dialogue": ("quest.talk", "Starting conversation"),
    "Quest reading dialogue": ("quest.dialogue", "Advancing dialogue"),
    "Quest dialogue complete": ("quest.dialogue_done", "Conversation finished"),
    "Quest waiting for helper": ("quest.wait", "Waiting for the next quest step"),
    "Quest learned enemy hit": ("quest.learning", "Recorded incoming enemy damage"),
    "Quest leaving battle area": ("quest.exit_road", "Heading for the edge after battle"),
    "Quest continuing prepared hunt": ("quest.continue_hunt", "Continuing to the enemy with the verified deck"),
    "Quest rechecking forecast": ("quest.repeat", "Checking the next fight with the verified deck"),
    "Quest unexpected battle": ("quest.pulled", "Checking a surprise battle on the way back"),
    "Quest checking setup": ("quest.setup", "Reading character stats and Starter Deck"),
    "Quest checking toggles": ("quest.toggles", "Checking temporary item cards"),
    "Quest tuning deck": ("quest.prune", "Improving the opening hand"),
    "Quest checking hand": ("quest.hand", "Checking spells and pips"),
    "Quest combat danger": ("quest.danger", "Low health · A hit could defeat you"),
    "Quest destination reached": ("quest.arrived", "Quest destination reached"),
    "Opening Chrome browser": ("browser.open", "Opening Chrome"),
    "W101 Logo found": ("browser.loaded", "Trivia page loaded"),
    "Dismissed Chrome Restore pages": ("login.restore_closed", "Closed Chrome’s restore prompt"),
    "Looking for username field": ("login.form", "Checking the sign-in form"),
    "Rechecking trivia login fields": ("login.retry", "Checking the sign-in fields again"),
    "Checking username field for focus click": ("login.focus_click", "Focusing the username field"),
    "Clicked first Login": ("login.submitted", "Submitted the login form"),
    "Original Chrome window is back": ("login.focus_back", "Chrome is back. Checking sign-in"),
    "Checking sign-in after confirmation": ("login.recheck", "Checking the trivia tab again"),
    "Clicked second Login after CAPTCHA": ("login.finish", "Clicked Log in after the CAPTCHA"),
    "Starting reward claiming process": ("reward.start", "Checking the quiz reward"),
    "Clicked first reward button": ("reward.first", "First claim sent"),
    "Clicked second reward button": ("reward.second", "Checking for reward confirmation"),
    "Trivia reward limit reached": ("reward.limit", "No more reward quizzes today"),
    "Requested trivia tab close": ("browser.close", "Closing the trivia tab"),
    "Skipped trivia tab close": ("browser.kept", "Couldn’t verify the tab for closing"),
    "Trivia reward limit unreadable": ("reward.limit_unknown", "Couldn’t read the daily reward limit"),
    "Starting launcher automation": ("game.start", "Opening Wizard101"),
    "Requested Wizard101 launcher focus": ("game.activate", "Bringing the Wizard101 launcher forward"),
    "Reusing open Wizard101 game": ("game.resume", "Using the open game"),
    "Reusing open Wizard101 launcher": ("game.patcher", "Using the open Wizard101 launcher"),
    "Wizard101 launcher already signed in": ("game.signed_in", "Already signed in. Waiting for Play"),
    "Continuing from Wizard101 title screen": ("game.title", "Continuing from the title screen"),
    "Verifying launcher wizard": ("game.identity", "Checking the Character book"),
    "Waiting for character selection or world": ("game.loading_wizard", "Waiting for character selection or the world to load"),
    "Returning to character selection": ("game.switch", "Returning to character selection"),
    "Finding launcher wizard": ("game.choose", "Finding the selected wizard"),
    "Launcher wizard verified": ("game.verified", "Wizard verified"),
    "Entering selected wizard": ("game.character", "Entering the game with the selected wizard"),
    "Starting login automation": ("game.login", "Checking the Wizard101 login form"),
    "Using verified remembered game username": ("game.remembered", "Using your remembered username"),
    "Login button clicked successfully": ("game.submitted", "Submitted the game login"),
    "Waiting for game to load (enabled play button)": ("game.patch", "Waiting for Play"),
    "Play button clicked successfully - game starting": ("game.play", "Starting the game"),
    "Skipping Wizard101 intro screens": ("game.intro", "Skipping the startup screens"),
    "Waiting for wizard selection": ("game.selection", "Choose your wizard"),
    "Title screen detected successfully": ("game.title", "Reached the title screen"),
    "Play button detected - clicking it": ("game.character", "Entering the selected wizard"),
    "Spellbook detected successfully": ("game.ready", "Confirmed the game is open"),
    "Closing verified Crown Shop": ("game.shop", "Closing the Crown Shop"),
    "Using Escape for verified Crown Shop": ("game.shop_escape", "The shop stayed open. Trying Escape"),
    "Closing verified Options after shop dismissal": ("game.shop_options", "Closing the Options menu"),
    "Crown Shop closed and verified": ("game.shop_clear", "Confirmed the Crown Shop closed"),
    "Reopening housing menu after Crown Shop": ("garden.menu_retry", "Reopening the housing menu"),
    "Starting housing navigation automation": ("garden.home", "Locating Red Barn Farm"),
    "Player is already in house, executing": ("garden.home_here", "Already at a house"),
    "Starting gardening automation": ("garden.start", "Checking your garden"),
    "Portal faded after turning. Checking for the garden deck.": ("garden.portal_faded", "Checking for the deck after the portal faded"),
    "Comparing both sides of the deck": ("garden.deck", "Checking the landing and distance to the plot"),
    "Successfully navigated to garden area": ("garden.arrived", "Reached the garden"),
    "Checking if elder couch potatoes are ready": ("garden.elder", "Checking for Elder plants"),
    "Checking backpack before harvest": ("garden.backpack_check", "Checking backpack space"),
    "Inspecting Quick Sell seed pages": ("garden.seed_check", "Checking seeds in Quick Sell"),
    "Regular harvest skipped because the backpack is full": ("garden.mature_full", "Backpack full · Skipped regular harvest"),
    "No plant needs detected": ("garden.clear", "No care indicator detected"),
    "Reading current garden needs": ("garden.check_needs", "Checking plants for water, music and pests"),
    "Garden view changed. Rechecking plant needs": ("garden.resample", "Waiting for the garden view to settle"),
    "Checking for regular Couch Potatoes harvest": ("garden.mature", "Checking for a Mature harvest"),
    "Collecting regular Couch Potatoes across the plot": ("garden.collect", "Checking the plot perimeter"),
    "Resuming final garden scan": ("garden.resume_scan", "Resuming the final plant check"),
    "Waiting for garden spell animation": ("garden.animation", "Waiting for the spell animation to finish"),
    "Checking garden responsiveness": ("garden.lag", "Waiting for the garden to respond"),
    "Previewing Elder route without harvesting": ("garden.walk_start", "Testing the plot perimeter · No harvesting"),
    "Collecting Elder Couch Potatoes at the front": ("garden.elder_front", "Harvesting Elders at the front"),
    "Checking interrupted Elder harvest": ("garden.recovery", "Checking plants and seeds after interrupted harvest"),
    "Resuming Elder perimeter": ("garden.resume", "Checking the plot for remaining Elders"),
    "Waiting for harvest controls": ("garden.harvest_wait", "Waiting for farm controls to reappear"),
    "Collecting elder Couch Potatoes across the plot": ("garden.elder_sweep", "Harvesting around the perimeter"),
    "Waiting for Quick Sell recovery": ("garden.sale_wait", "Waiting for Wizard101 to respond after Quick Sell"),
    "Reopening backpack after Quick Sell": ("garden.sale_reopen", "Opening the backpack to verify the sale"),
    "Selecting spell 'DOWNPOUR'": ("garden.water", "Selecting Downpour"),
    "Selecting spell 'FLUTE_ENSEMBLE'": ("garden.music", "Selecting Flute Ensemble"),
    "Selecting spell 'GUSTY_WINDS'": ("garden.pests", "Selecting Gusty Winds"),
    "Garden aim verified": ("garden.aim", "Targeting circle steady · Visible edges covered"),
    "Garden aim retry: preview=left": ("garden.aim_retry", "Pointer reached the bed · Circle on the left"),
    "Garden aim retry: preview=right": ("garden.aim_retry", "Pointer reached the bed · Circle on the right"),
    "Garden reopening toolbar": ("garden.menu_retry", "Circle stuck · Reopening Gardening"),
    "Garden leaving house": ("garden.leave_retry", "Circle still stuck · Leaving for the common area"),
    "Garden waiting for Home": ("garden.home_wait", "Waiting for Home to become available"),
    "Garden returning home": ("garden.home_retry", "Returning to the garden to retry the spell"),
    "Casting spell with left click": ("garden.cast", "Attempting to cast the spell"),
    "Garden targeting circle cleared": ("garden.cleared", "Targeting circle cleared"),
    "Garden quit clicked": ("garden.quit", "Returning to character selection"),
    "Gardening menu closed with G": ("garden.menu_closed", "Gardening menu closed"),
    "Garden visit saved. Leaving Wizard101 open.": ("garden.open", "Visit saved · Wizard101 left open"),
    "Garden exit clicked": ("garden.exit", "Closing Wizard101"),
    "Garden client closed": ("garden.closed", "Wizard101 closed"),
    "Seed sale verified before Elder harvest": ("garden.sale_verified", "Backpack space verified · Checking Elder plants"),
    "Successfully clicked on confirm plant all": ("garden.planted", "Confirmed Plant All"),
    "Checking interrupted center planting": ("garden.resume", "Checking the center sprout before Plant All"),
    "Starting replanting process": ("garden.replant", "Replanting crops"),
    "Plant needs detected": ("garden.tend", "Tending plants"),
    "Couch potatoes are elder and ready": ("garden.harvest", "Harvesting crops"),
    "Spinning in circle until enemy detected": ("farm.search", "Looking for the next battle"),
    "Starting continuous farming": ("farm.start", "Starting the battle loop"),
}
FAILURES = {
    "Quest resolution unsupported": ("quest.size", "Use 3440 × 1440 with the original interface scale"),
    "Quest world unavailable": ("quest.world", "Close open menus and leave the spellbook visible"),
    "Quest realms unverified": ("quest.realm_page", "Could not read the Realms menu"),
    "Quest quiet realm unavailable": ("quest.realm_busy", "No available Perfect realm found"),
    "Wizard switch stopped": ("game.switch_failed", "Couldn’t verify the selected wizard. Check the game screen."),
    "Quest realm selection unverified": ("quest.realm_row", "Check the selected realm and switch timer"),
    "Quest realm changed": ("quest.realm_change", "Realm list changed during selection"),
    "Quest realm switch unverified": ("quest.realm_arrival", "Could not confirm the new realm"),
    "Quest card unverified": ("quest.card", "Open All Worlds quests and check for a starred quest or Quest Finder"),
    "Quest journal changed": ("quest.changed", "The journal changed before selection"),
    "Quest tracking unverified": ("quest.tracker", "Couldn’t verify Quest Helper and the tracked quest"),
    "Quest objective unreadable": ("quest.objective", "Couldn’t read the Quest Helper objective"),
    "Quest handoff stalled": ("quest.handoff", "No next quest step detected. Check Quest Helper or finish the current step manually."),
    "Quest stats unverified": ("quest.stats", "Check the active wizard and Character stats page"),
    "Quest deck unverified": ("quest.deck", "Couldn’t confirm the Starter Deck and wand cards"),
    "Quest deck changed": ("quest.deck_changed", "Review the deck and item card toggles before continuing"),
    "Quest enemy unsupported": ("quest.enemy", "No matching enemy and location in the local guide"),
    "Quest enemy ambiguous": ("quest.ambiguous", "Multiple matches for this enemy and location"),
    "Quest catalog unavailable": ("quest.catalog", "Enemy guide unreadable or missing. Refresh the local wiki."),
    "Quest enemy incomplete": ("quest.incomplete", "Missing enemy health or usable attacks"),
    "Quest spells incomplete": ("quest.spells", "Partial estimate only. Check missing spells in Questing."),
    "Quest special encounter": ("quest.special", "This fight needs boss, minion or special mechanics"),
    "Quest high risk": ("quest.risk", "Low simulated win rate · Check health, mana and deck"),
    "Quest combat unverified": ("quest.battle", "Couldn’t verify the expected solo fight"),
    "Quest no attack": ("quest.hand_unknown", "No recognized playable attack in hand"),
    "Quest combat unstable": ("quest.unstable", "Could not confirm two matching reads of the combat turn"),
    "Quest combat timer low": ("quest.time_low", "Too little time left to cast safely"),
    "Quest combat timer unreadable": ("quest.timer", "Could not read the turn timer"),
    "Quest combat card moved": ("quest.card_moved", "The selected card or hand position changed"),
    "Quest combat changed": ("quest.turn", "Check the hand or turn timer before continuing"),
    "Quest target unverified": ("quest.target", "Couldn’t verify the highlighted enemy"),
    "Quest talk unverified": ("quest.talk_unknown", "Couldn’t match the talk prompt to the quest"),
    "Quest dialogue unverified": ("quest.dialogue_unknown", "Check the conversation for a choice or a stalled page"),
    "Quest arrow lost": ("quest.arrow", "Couldn’t read the quest arrow direction"),
    "Quest patrol missing": ("quest.no_patrol", "No clear approach to the quest enemy after looking around"),
    "Quest stopped by input": ("quest.input", "Questing stopped after F8 or a mouse click"),
    "Quest route unverified - no landing": ("quest.no_landing", "No nearby path or clear place to finish crossing"),
    "Quest route unverified - patrol": ("quest.crossing_blocked", "An enemy is blocking the crossing"),
    "Quest route unverified - repeat": ("quest.repeat", "Stopped before turning back to a blocked path"),
    "Quest adjacent path unverified": ("quest.adjacent_path", "Could not confirm the path beside the wizard after turning"),
    "Quest route unverified": ("quest.route_unknown", "Could not verify a clear path to the objective"),
    "Quest terrain unavailable": ("quest.terrain", "Could not load the terrain classifier"),
    "Quest passage blocked": ("quest.passage_blocked", "Could not confirm a clear route to the landing"),
    "Quest crossing interrupted by patrol": ("quest.patrol_stop", "Stopped during the crossing because a patrol was too close"),
    "Quest waypoint unverified": ("quest.landing_lost", "Stopped before confirming the landing"),
    "Quest depth unavailable": ("quest.depth_missing", "Install the local navigation model before testing"),
    "Quest tracker could not confirm": ("quest.tracker_lost", "Couldn’t verify the original Quest Helper text"),
    "Quest learned navigation stalled": ("quest.learned_stall", "Stopped after no progress toward the marker"),
    "Quest learned observation unavailable": ("quest.arrow_lost", "Lost sight of the Quest Helper arrow"),
    "Quest learned navigation timed out": ("quest.learned_timeout", "Navigation reached the four-minute limit"),
    "Quest final approach unverified": ("quest.approach_stop", "Couldn’t confirm the final approach to the NPC"),
    "Quest navigation test interrupted": ("quest.navigation_stop", "Movement stopped at a scene change or obstacle"),
    "Quest navigation needs talk objective": ("quest.navigation_objective", "Track a talk objective before testing"),
    "Quest battle exit unverified": ("quest.exit_unverified", "Could not verify a clear edge after battle"),
    "Quest patrol blocked": ("quest.blocked", "No clear sidewalk past another patrol for 10 seconds"),
    "QuestingAutomation failed: Mouse moved or game took control of the cursor": (
        "quest.pointer", "Questing stopped because the pointer moved unexpectedly"),
    "Quest stalled": ("quest.stalled", "No progress toward the quest destination"),
    "Quest time limit": ("quest.timeout", "No quest progress for two minutes"),
    "Quest OCR unavailable": ("quest.ocr", "Check the Tesseract installation"),
    "Lost the farm view during the harvest route": (
        "garden.harvest_view", "Lost sight of the farm controls · Restart Gardening to check the plot"),
    "Cannot verify remaining Elder plants and seeds": (
        "garden.recovery_mismatch", "Couldn’t match house items to Couch Potato seeds · Check the plot"),
    "No Elder harvest attempts": ("garden.harvest_empty", "No confirmed Elders found · Replanting paused"),
    "Error in gardening automation: Could not confirm the farm during inspection": (
        "garden.view_lost", "Couldn’t verify the farm view. Check the game window and any open menus."),
    "Error in gardening automation: Wizard101 lost focus or the window changed": (
        "garden.focus", "Wizard101 lost focus or the window moved. Keep the game in front."),
    "Error in gardening automation: Mouse moved or game took control of the cursor": (
        "garden.pointer", "Pointer moved unexpectedly. Check the plot before trying again."),
    "Error in gardening automation: Couldn’t confirm the Gardening menu opened": (
        "garden.menu_missing", "The Gardening menu didn’t open. Check the game and try again."),
    "Elder prompt missing after Backpack check": ("garden.elder_missing", "Elder prompt disappeared · Harvest paused"),
    "Scheduled input stopped": ("garden.focus", "Stopped because Wizard101 lost focus"),
    "Garden care failed": ("garden.care_failed", "Plant care failed. Check the garden before resuming"),
    "Harvest incomplete": ("garden.harvest_failed", "Harvest incomplete. Check the plot before replanting"),
    "Game loading timeout": ("game.patch_timeout", "Timed out waiting for the launcher to finish updating"),
    "Title screen not found within timeout": ("game.title_timeout", "The game title screen did not appear"),
    "Play button not found within timeout": ("game.play_timeout", "The wizard selection screen did not appear"),
    "Spellbook not found within timeout": ("game.book_timeout", "Couldn’t confirm entry into the game"),
    "Wizard101 launcher not found": ("game.install", "Check your Wizard101 installation path"),
    "Wizard101 account unavailable": ("login.storage", "Check your saved account in Settings"),
    "Game password field not found": ("game.password_missing", "Couldn’t find the Password field"),
    "Game username field not empty": ("game.username_clear", "Couldn’t confirm an empty Username field"),
    "Game field layout unrecognized": ("game.layout", "The launcher’s sign-in fields moved"),
    "Game password placeholder unverified": ("game.password_position", "Couldn’t verify the Password field position"),
    "Game password focus unverified": ("game.password_focus", "Couldn’t confirm focus in Password"),
    "Game input placeholder still visible": ("game.placeholder", "Sign-in stopped before typing the password"),
    "Game login button unverified": ("game.submit_missing", "Couldn’t verify the Log In button"),
    "Game login form unverified": ("game.form", "Keep the Wizard101 login window in front"),
    "Wizard101 launcher not detected": ("game.launch_timeout", "The Wizard101 launcher did not appear"),
    "Wizard101 launcher identity unverified": ("game.identity", "Couldn’t verify the Wizard101 launcher"),
    "Multiple Wizard101 sessions detected": ("game.multiple", "Keep only one Wizard101 session open"),
    "Wizard101 window unavailable": ("game.focus", "Bring Wizard101 to the front and try again"),
    "Wizard101 game screen unrecognized": ("game.screen", "Open the game with the spellbook visible"),
    "Crown Shop": ("game.shop_blocked", "Couldn’t confirm the Crown Shop closed. Check the game and retry."),
    "Game sign-in unconfirmed": ("game.unconfirmed", "Check sign-in in the Wizard101 launcher"),
    "Unsupported game login characters": ("game.characters", "Check the saved account characters"),
    "No module named": ("setup.package", "A Python package is missing"),
    "Failed to open Chrome": ("browser.open_failed", "Chrome could not open"),
    "Original trivia window unavailable": ("browser.focus_lost", "Bring the trivia window back before resuming"),
    "W101 Logo not found": ("browser.logo", "Couldn’t recognize the trivia page"),
    "Trivia database is empty": ("quiz.database", "No quizzes were loaded"),
    "Quiz page not recognized": ("quiz.banner", "Check the quiz page in Chrome"),
    "Unknown or ambiguous question": ("quiz.unknown", "No unique answer in the database"),
    "Question empty or unchanged": ("quiz.unchanged", "The question didn’t change"),
    "Answer option not found": ("quiz.option", "Couldn’t match the answer on screen"),
    "Answer transition unconfirmed": ("quiz.transition", "The next question didn’t appear"),
    "Reward flow not confirmed": ("reward.unconfirmed", "Check the reward screen in Chrome"),
    "First reward button not confirmed": ("reward.first_missing", "Couldn’t find the first reward button"),
    "Second reward button not confirmed": ("reward.second_missing", "Check the second claim step in Chrome"),
    "Could not access local quiz history": ("quiz.storage", "Couldn’t read or save local quiz progress"),
    "Sign-in could not be verified": ("login.blocked", "Couldn’t verify sign-in. No quizzes started"),
}
SCAN = {
    "waiting": ("info", "Looking for Couch Potatoes in Wizard101."),
    "saved": ("success", "Couch Potatoes updated."),
    "game": ("warning", "No new reading. The game window was unavailable."),
    "ocr": ("warning", "No new reading. Check Tesseract and its English data."),
    "storage": ("warning", "Couldn’t save the plant scan on this PC."),
    "capture": ("warning", "No new reading. Couldn’t capture the game window."),
    "menu": ("warning", "No new reading. Gardening controls weren’t detected."),
    "missing": ("warning", "No new reading. No plant tooltip appeared."),
    "unreadable": ("warning", "No new reading. Couldn’t read the plant details."),
    "seedling": ("warning", "Couldn’t verify a new Couch Potato Seedling. Previous reading kept."),
}
SESSION = {
    "missing_local_credentials": "Add a Wizard101 account in Settings.",
    "unsupported_credential_characters": "Check your account details in Settings.",
    "chrome_not_foreground": "Chrome wasn’t in front during sign-in.",
    "wrong_page": "Open the exact Wizard101 trivia page.",
    "wrong_window": "Focus the original Chrome window.",
    "captcha": "Human verification is still visible.",
    "signed_out": "The site still shows Login.",
    "unavailable": "Chrome accessibility information wasn’t available.",
    "unconfirmed": "The signed-in account and logout control weren’t verified.",
    "account_missing": "Log out is visible. Check the account name in Chrome.",
    "logout_missing": "Account found. Waiting for the Log out control.",
}


def parse_event(line):
    match = re.match(r"^\[W101:(INFO|WARNING|ERROR|CRITICAL):([a-z_]{1,48}):(\d{1,6})\] (.*)", line)
    level, source = "INFO", "process"
    if match:
        level, module, number, line = match.groups()
        source = f"{module}.py:{number}"

    def event(kind, code, title, detail=""):
        return Event(kind, title, code, source, detail)

    name = r"([a-zA-Z0-9][a-zA-Z0-9 '.,()-]{0,89})"
    model = re.fullmatch(r"Quest movement policy=hud_live version=([a-f0-9]{10})", line)
    if model:
        return event("info", "quest.learned", f"ML navigation {model[1]}", "Following Quest Helper")
    distance = re.fullmatch(r"Quest movement remaining=([0-9]{1,5})", line)
    if distance:
        return event("info", "quest.distance", f"Quest marker · {distance[1]} units away")
    approach = re.fullmatch("Quest approaching " + name, line)
    if approach:
        return event("info", "quest.approach", f"Following a visible {approach[1]} into battle")
    opponent = "(?: enemy=" + name + ")?"
    forecast = re.fullmatch(r"Quest forecast (\d{1,2}) cards first=([01]\.\d{4}) second=([01]\.\d{4})" + opponent, line)
    if forecast:
        return event("info", "quest.forecast", f"{forecast[4] or 'Battle'} simulation · {forecast[1]} cards",
                     f"Win estimates · Going first {float(forecast[2]):.1%} · Going second {float(forecast[3]):.1%}")
    attack = re.fullmatch(r"Quest playing attack ([A-Za-z ]+) hp=(\d{1,6}) pips=([0-7])" + opponent, line)
    if attack and attack[1] in ATTACKS:
        return event("info", "quest.attack", f"Casting {attack[1]}" + (f" on {attack[4]}" if attack[4] else ""),
                     f"{attack[2]} HP · {attack[3]} enemy pip" + ("" if attack[3] == "1" else "s"))
    remaining = re.fullmatch(r"Elder recovery remaining=(\d{1,3})", line)
    if remaining:
        return event("info", "garden.remaining", f"Resuming harvest · {remaining[1]} plants left"
                     if int(remaining[1]) else "All seeds recovered · Checking the empty bed")
    bag = re.fullmatch(r"Garden backpack (\d{1,3})/([1-9]\d{1,2}) required=([1-9]\d{0,2})", line)
    if bag:
        used, limit, needed = map(int, bag.groups())
        space = f"{limit-used} free" if used <= limit else f"{used-limit} over limit"
        title = f"Backpack {used}/{limit} · {space}"
        if used + needed > limit:
            return event("warning", "garden.space_low", title,
                         f"Clear {used+needed-limit} items to leave {needed} free before harvesting.")
        return event("info", "garden.space", title)
    selling = re.fullmatch(r"Selling seeds selected=([1-9]\d{0,2}) kept=(\d{1,3})", line)
    if selling:
        return event("info", "garden.selling", f"Quick Sell · {selling[1]} selected · {selling[2]} kept")
    confirming = re.fullmatch(r"Confirming seed sale selected=([1-9]\d{0,2}) gold=([1-9]\d{0,8})", line)
    if confirming:
        return event("info", "garden.sale_confirm", f"Confirming {confirming[1]} seeds for {int(confirming[2]):,} gold")
    crowns = re.fullmatch(r"Confirming seed sale Crowns items=([1-9]\d{0,2})", line)
    if crowns:
        return event("info", "garden.sale_crowns", f"Confirming Crowns items · {crowns[1]} selected")
    sale = re.fullmatch(r"Seed sale backpack (\d{1,3})/([1-9]\d{1,2}) to (\d{1,3})/([1-9]\d{1,2}) required=([1-9]\d{0,2})", line)
    if sale:
        old, limit, used, capacity, needed = map(int, sale.groups())
        if limit != capacity or old <= used:
            return None
        free = capacity - used
        space = f"{free} free" if free >= 0 else f"{-free} over limit"
        short = max(0, needed - free)
        detail = f"Sold {old-used} seeds. {space.capitalize()}."
        if short:
            detail += f" Clear {short} more for {needed} slots."
        return event("warning" if short else "info", "garden.seed_sale",
                     f"Backpack {old}/{limit} → {used}/{capacity} · {space}", detail + " Harvest paused.")
    sample = re.fullmatch(r"Backpack sample after Sell (\d{1,3})/([1-9]\d{1,2})", line)
    if sample:
        return event("info", "garden.sale_sample", f"Checking backpack · {sample[1]}/{sample[2]}")
    if line == "Quick Sell recovery timed out before backpack verification":
        return event("warning", "garden.sale_timeout", "Game didn’t recover · Backpack check skipped")
    if line == "No readable backpack count after Quick Sell":
        return event("warning", "garden.sale_unreadable", "Couldn’t read the backpack after Quick Sell")
    if line == "Seed sale outcome unverified":
        return event("error", "garden.sale_unverified", "Check Quick Sell · Sale unverified",
                     "Check the backpack and any game prompt before retrying. Harvest stopped.")
    inspection = re.fullmatch(
        r"(?:Garden inspection|First seed check) empty=(True|False) seeds=(None|\d{1,3}) target=([1-9]\d{0,2}) "
        r"energy=(None|\d{1,3}) cost=([1-9]\d{0,3})", line)
    if inspection:
        empty, seeds, target, energy, cost = inspection.groups()
        enough = (empty == "True" and seeds != "None" and int(seeds) >= int(target)
                  and energy != "None" and int(energy) >= int(cost))
        plot = "Plot looks empty" if empty == "True" else "Empty plot unconfirmed"
        count = f"{seeds}/{target} seeds" if seeds != "None" else "Seeds unverified"
        power = f"{energy} energy available" if energy != "None" else "Energy unverified"
        if line.startswith("First seed check"):
            action = "Checking the center for one seed." if enough else "Stopped before planting."
            return event("info" if enough else "warning", "garden.first_seed", f"{plot} · {count}",
                         f"{power}, {cost} needed. {action}")
        return event("success" if enough else "warning", "garden.inspection", f"{plot} · {count}",
                     f"Couch Potatoes · {power}, {cost} needed. Planting is disabled.")
    planted = re.fullmatch(r"First seed verified items=(\d{1,3}/\d{1,3}) seeds=(\d{1,3})", line)
    if planted:
        return event("success", "garden.first_seed", "One Couch Potato planted",
                     f"{planted[2]} seeds left for Plant All · House items {planted[1]}.")
    if line == "First seed full plot check failed":
        return event("warning", "garden.first_seed", "Full plot unverified",
                     "Check the exact seed count and available house space. No seed planted.")
    if line == "Elder replant verified":
        return event("success", "garden.replanted", "Plot replanted · Checking a new Seedling")
    if line == "First seed controls changed":
        return event("warning", "garden.first_seed", "Planting skipped",
                     "Couldn’t verify the seed stack and empty bed again.")
    if line == "First seed aim changed":
        return event("warning", "garden.first_seed", "Couldn’t verify the bed · No soil click",
                     "Run Gardening again to recheck the plot and seeds before planting.")
    if line == "First seed placement clicked":
        return event("info", "garden.first_seed", "Waiting for the seed and house counts to update")
    missed = re.fullmatch(
        r"First seed placement unconfirmed items=(None|\d{1,3}/\d{1,3}) seeds=(None|\d{1,3}) "
        r"expected=(\d{1,3}/\d{1,3}) remaining=(\d{1,3})", line)
    if missed:
        items, seeds, expected, remaining = missed.groups()
        observed = f"{seeds} seeds" if seeds != "None" else "seed count unreadable"
        house = f"house items {items}" if items != "None" else "house count unreadable"
        return event("warning", "garden.first_seed", "First planting unconfirmed",
                     f"Couldn’t verify {remaining} seeds and {expected} twice. "
                     f"Last check showed {observed}, {house}. Check the soil before retrying.")
    if line == "First seed placement unconfirmed":
        return event("warning", "garden.first_seed", "First planting unconfirmed",
                     "Check the soil and seed count. No second click or Plant All.")
    ready = re.fullmatch(r"Plant All ready items=(\d{1,3}/\d{1,3}) seeds=(\d{1,3}) energy=(\d{1,3})", line)
    if ready:
        return event("info", "garden.plant_all_ready", f"{ready[2]} seeds · Checking the planted Couch Potato")
    if line == "Plant All target clicked":
        return event("info", "garden.plant_all_step", "Checking the Plant All question")
    if line == "Plant All confirmed":
        return event("info", "garden.plant_all_step", "Plant All confirmed · Waiting for house items")
    check = re.fullmatch(
        r"Plant All check stopped items=(None|\d{1,3}/\d{1,3}) seeds=(None|\d{1,3}) energy=(None|\d{1,3}) "
        r"expected=(\d{1,3}) remaining=(\d{1,3}) cost=(\d{1,3})", line)
    if check:
        items, seeds, energy = ("unreadable" if n == "None" else n for n in check.groups()[:3])
        return event("warning", "garden.plant_all", "Plant All skipped",
                     f"Need {check[4]} house items with room for {check[5]} seeds and {check[6]} energy. "
                     f"Last read was {items}, {seeds} seeds and {energy} energy.")
    if line.startswith("Plant All stopped "):
        reasons = {
            "spell": "Couldn’t find Plant All in Utility Spells.",
            "sprout": "Couldn’t find a single sprout near the bed center.",
            "tooltip": "Couldn’t verify a healthy Couch Potato sprout from its tooltip.",
            "changed": "The bed, plant or counters changed before spell selection.",
            "aim": "The view moved. Cancel the selected spell before continuing.",
            "question": "Couldn’t verify the planting question and quantity. Check the dialog in game.",
            "missing": "No confirmation button detected. Check the plot before retrying.",
        }
        reason = reasons.get(line[len("Plant All stopped "):])
        if reason:
            return event("warning", "garden.plant_all", "Plant All stopped", reason)
    result = re.fullmatch(r"Plant All verified items=(\d{1,3}/\d{1,3}) planted=(\d{1,3})", line)
    if result:
        return event("success", "garden.plant_all", f"Plant All · {result[2]} more planted",
                     f"House items reached {result[1]} twice. Checking a new sprout.")
    if line == "Plant All seedling timer updated":
        return event("success", "garden.plant_all", "Plant All · Seedling",
                     "Growth timer updated from a new Couch Potato. Stopped before care.")
    if line == "Plant All seedling timer unavailable":
        return event("warning", "garden.plant_all", "Plant All · Seedling saved",
                     "Couldn’t verify the growth timer. Stopped before care.")
    missed = re.fullmatch(r"Plant All unconfirmed items=(None|\d{1,3}/\d{1,3}) expected=(\d{1,3}/\d{1,3})", line)
    if missed:
        seen = "unreadable" if missed[1] == "None" else missed[1]
        return event("warning", "garden.plant_all", "Plant All result unconfirmed",
                     f"Expected {missed[2]} house items twice. Last read was {seen}. No retry.")
    if line == "Elder preview complete with sufficient backpack space":
        return event("success", "garden.elder_review", "Elder plants ready · Backpack has room",
                     "Elder harvesting is disabled. Nothing was sold, harvested or replanted.")
    stop = re.fullmatch(r"Elder walk stop=(\d{1,2}) total=(\d{1,2}) prompt=(True|False)", line)
    if stop:
        visible = stop[3] == "True"
        label = "Elder prompt visible" if visible else "Elder prompt unconfirmed"
        targets = ("front left", "left", "back left", "back", "back right", "right", "front right", "front")
        target = ""
        if int(stop[2]) == len(targets) and 1 <= int(stop[1]) <= len(targets):
            target = f" · aiming for {targets[int(stop[1])-1]}"
        return event("info" if visible else "warning", "garden.walk_stop",
                     f"Stop {stop[1]}/{stop[2]}{target} · {label}")
    walk = re.fullmatch(r"Elder walk complete prompts=(\d{1,2}) stops=([1-9]\d?)", line)
    if walk:
        return event("success" if walk[1] == walk[2] else "warning", "garden.elder_walk",
                     f"Elder prompt at {walk[1]}/{walk[2]} stops",
                     "Movement only. No X presses, sales or planting. Stops can reach the same plant.")
    presses = re.fullmatch(r"Elder harvest stop (\d{1,2}): (\d{1,2}) X presses", line)
    if presses:
        where = "Starting point" if presses[1] == "0" else f"Perimeter stop {presses[1]}"
        return event("info", "garden.elder_stop", f"{where} · {presses[2]} X presses")
    if line == "Checking mega snack inventory":
        return event("info", "garden.snacks", "Checking mega snacks")
    stock = re.fullmatch(r"Verified mega snacks total=(\d{1,4})", line)
    if stock:
        return event("success", "garden.snacks_verified", f"Mega snacks · {stock[1]} in stock")
    if line == "Mega snack inventory unchanged":
        return event("warning", "garden.snacks_pending", "Waiting for a fresh snack count")
    completed = re.fullmatch(r"Elder harvest completed presses=(\d{1,2})", line)
    if completed:
        return event("info", "garden.harvested", f"Elder harvest · {completed[1]} X presses",
                     "Checking the plot before replanting. Presses count attempts only.")
    finished = re.fullmatch(r"Elder harvest pass ended presses=(\d{1,2})", line)
    if finished:
        return event("info" if int(finished[1]) else "warning", "garden.elder_pass",
                     f"Elder pass · {finished[1]} X presses",
                     "Stopped before replanting. Check the plot for remaining plants. Presses count attempts only.")
    if line in ("Elder walk skipped without verified Elder plants", "Elder walk skipped without backpack space"):
        why = "Elder plants unconfirmed" if "plants" in line else "Not enough backpack space"
        return event("warning", "garden.elder_walk", "Route skipped", why + ". No selling or harvesting.")
    blocked = re.fullmatch(r"Error in gardening automation: Elder movement blocked at stop (\d{1,2})\.", line)
    if blocked:
        return event("error", "garden.walk_blocked", f"Movement unconfirmed at stop {blocked[1]}",
                     "The camera barely changed after moving forward. Check for an obstacle.")
    review = re.fullmatch(r"Seed review selected=(\d{1,3}) kept=(\d{1,3}) short=(\d{1,4})", line)
    if review:
        short = int(review[3])
        extra = f" You’d still need to clear {short} more." if short else ""
        return event("warning", "garden.seed_review",
                     f"Quick Sell · {review[1]} selected · {review[2]} unchecked",
                     f"Review in Wizard101. Nothing sold or harvested.{extra}")
    if line == "Failed to navigate to garden: No stable match on both sides of the deck. Stopped in place.":
        return event("error", "garden.deck_missing", "Couldn’t verify the garden deck",
                     "Stopped before checking plants or opening the backpack.")
    if line == "Failed to navigate to garden: Lost sight of the portal while riding.":
        return event("error", "garden.portal_lost", "Lost the portal on approach",
                     "Stopped before confirming the crossing.")
    if line == "Garden backpack check interrupted":
        return event("error", "garden.backpack_failed", "Backpack check interrupted · Harvest stopped",
                     "Discard any unverified Quick Sell selection before retrying.")
    if line == "Error in gardening automation: Sell label unreadable while hovering.":
        return event("error", "garden.sell_unreadable", "Couldn’t read Sell while hovering",
                     "Sell was not clicked. Discard the Quick Sell selection before retrying.")
    if line == "Quick Sell settings unreadable":
        return event("error", "garden.sale_settings", "Quick Sell paused",
                     "Review and save the seed keep list in Settings → Quick Sell.")
    if line.startswith("Error in gardening automation: Insufficient backpack space for Elder seeds"):
        return event("warning", "garden.elder_full", "Backpack space needed · Elder harvest paused",
                     "Check your protected seeds in Settings → Quick Sell before clearing space.")

    if line.startswith("Garden menu close unconfirmed"):
        return event("warning", "garden.menu_unconfirmed", "Check the Gardening menu",
                     "Couldn’t confirm Gardening closed. Wizard101 was left open.")
    if line.startswith("Garden exit incomplete"):
        return event("warning", "garden.exit_incomplete", "Check Wizard101",
                     "Couldn’t confirm the game closed after Auto-run.")

    if line.startswith("Visible garden signals: "):
        signals = {"flute_ensemble": "Music notes", "gusty_winds": "Fly swarm",
                   "flute_ensemble,gusty_winds": "Music notes and a fly swarm"}
        label = signals.get(line.removeprefix("Visible garden signals: "))
        if label:
            return event("info", "garden.signals", f"{label} detected across the bed")
    if line.startswith("Garden care plan: "):
        names = {"downpour": "Downpour", "flute_ensemble": "Flute Ensemble", "gusty_winds": "Gusty Winds"}
        spells = line.removeprefix("Garden care plan: ").split(",")
        if spells == ["none"]:
            return event("info", "garden.plan", "No matching care needed · Skipping spells")
        if all(spell in names for spell in spells):
            return event("info", "garden.plan", "Planned care · " + ", ".join(names[s] for s in spells))
    regular = re.fullmatch(r"Regular harvest attempts: (\d{1,2})", line)
    if regular:
        title = "No regular harvest prompt" if regular[1] == "0" else f"Regular harvest · {regular[1]} X presses"
        return event("info", "garden.mature_attempts", title)
    recovery = re.fullmatch(r"Garden responsive after (\d{1,3}\.\d)s \(\d+ fresh samples\)", line)
    if recovery:
        return event("info", "garden.ready", f"Garden responding again after {recovery[1]}s")
    if line.startswith("Visual garden care stopped: Couldn’t confirm one bed before checking"):
        return event("error", "garden.bed_missing", "Couldn’t locate the bed · No spells selected")
    if line.startswith("Visual garden care stopped: Pointer interrupted before the needs scan"):
        return event("error", "garden.pointer", "Pointer moved before the plant check",
                     "No spells selected. Leave the mouse still during the next run.")
    if line.startswith("Visual garden care stopped: Garden moved during needs check"):
        return event("error", "garden.unsteady", "Garden view kept changing · No spells selected")
    if line.startswith("Visual garden care stopped: Could not read plant needs"):
        return event("error", "garden.needs_unknown", "Couldn’t read plant needs · No spells selected")
    if line.startswith("Visual garden care stopped: Garden recovery not confirmed"):
        return event("error", "garden.lag_timeout", "Couldn’t confirm the game recovered · Stopped after casting")
    if line.startswith("Visual garden care stopped: Wizard101 lost focus or the window changed"):
        return event("error", "garden.focus", "Wizard101 lost focus or its window changed",
                     "Keep the game in front. Press G if a targeting circle is still active.")
    side = re.fullmatch(r"Visual garden care stopped: Garden aim unverified\. Circle on the (left|right)\. No cast issued\.", line)
    if side:
        return event("error", "garden.aim_off_center", f"Circle on the {side[1]} · No cast issued",
                     "Press G to cancel. Check whether the circle follows your mouse before retrying.")
    if line.startswith("Visual garden care stopped: Garden aim unverified"):
        return event("error", "garden.aim_unverified", "Couldn’t confirm the targeting circle · No cast issued",
                     "Press G if targeting is still active.")
    if line.startswith("Visual garden care stopped: Garden aim changed"):
        return event("error", "garden.aim_changed", "Couldn’t verify the final circle · No cast issued",
                     "Press G if targeting is still active.")
    if line.startswith("Visual garden care stopped:") and "before selecting " in line:
        spell = line.rsplit("before selecting ", 1)[1].rstrip(".")
        if spell in ("Downpour", "Flute Ensemble", "Gusty Winds"):
            return event("error", "garden.bed_missing", "Couldn’t confirm the full garden bed",
                         f"Stopped before selecting {spell}. Check that the entire bed is visible.")
    if line.startswith("Visual garden care stopped:"):
        return event("error", "garden.aim_stop", "Care stopped · Check the game before retrying",
                     "Press G if a targeting circle is still active. Earlier spells may have used energy.")
    lag = re.fullmatch(r"Waiting (40|5) seconds for garden lag", line)
    if lag:
        return event("info", "garden.lag", f"Waiting {lag[1]} seconds for the game to catch up")
    if line.startswith("Trivia sign-in verified"):
        return event("success", "login.verified", "Signed in to Wizard101")
    key = line.removeprefix("Garden scan ")
    if key != line and key in SCAN:
        kind, title = SCAN[key]
        return event(kind, "garden.scan." + key, title)
    metrics = re.fullmatch(r"Plant scan metrics: menu=(True|False) attempts=(\d{1,3}) "
                           r"frames=(\d{1,3}) panels=(\d{1,3}) titles=(\d{1,3})", line)
    if metrics and metrics[5] == "0":
        return event("info", "garden.diagnostics", f"Checked {metrics[2]} garden positions",
                     f"Menu detected={metrics[1]}, frames={metrics[3]}, panels={metrics[4]}, "
                     f"Couch Potatoes titles={metrics[5]}")
    check = re.fullmatch(r"Trivia session check \((unconfirmed|account_missing|logout_missing|unavailable|wrong_page)\)", line)
    if check:
        title = ("Looking for your username and the Log out button."
                 if check[1] == "unconfirmed" else SESSION[check[1]])
        return event("info", "login.check_" + check[1], title)
    if line == "Waiting for Chrome Restore pages":
        return event("warning", "login.restore_wait", "Check Chrome’s Restore pages prompt",
                     "Resolve the prompt and return to the original trivia tab to continue.")
    if line == "Waiting for the original Chrome window":
        return event("warning", "login.focus_wait", "Waiting for the original Chrome window",
                     "Bring the original trivia window to the front to continue.")
    if line.startswith("Game sign-in verified"):
        return event("success", "game.verified", "Signed in to the game launcher")
    if line == "Waiting for original Wizard101 launcher focus":
        return event("warning", "game.focus_wait", "Bring Wizard101 back to the front to resume")
    if line == "Wizard101 launcher focus restored":
        return event("info", "game.focus_back", "Wizard101 is back · Checking for Play")
    patch_wait = re.fullmatch(r"Waiting for Wizard101 Play \((\d{1,2}) min\)", line)
    if patch_wait:
        return event("info", "game.patch_wait", f"Waiting for Play · {patch_wait[1]} min")
    if line in ("Resuming a verified trivia selection", "Resuming a verified final trivia selection"):
        return event("info", "quiz.checked", "Answer already selected", "Verifying the selection and button.")
    resumed = re.fullmatch(r"Submitted resumed trivia results after ([1-9]|1[01]) questions", line)
    if resumed:
        return event("info", "quiz.results", "Submitted the last answer on a resumed quiz",
                     f"Questions seen this attempt · {resumed[1]}. Waiting for the reward page.")
    match_time = re.fullmatch(r"Trivia match: visible=([1-9]\d*) match_ms=(\d{1,6})", line)
    if match_time:
        return event("info", "quiz.match", f"Answer found in {match_time[2]} ms",
                     f"Choices visible when the match appeared · {match_time[1]}")
    timing = re.fullmatch(r"Trivia selection: scans=(\d{1,4}) scan_ms=(\d{1,6}) ready_ms=(\d{1,6})", line)
    if timing:
        return event("info", "quiz.read", f"Button ready {timing[3]} ms after answer click",
                     f"Final scan {timing[2]} ms · {timing[1]} total scan{'s' if timing[1] != '1' else ''}")
    stopped = re.search(r"Trivia reader stopped \(([a-z]+)\)", line)
    if stopped:
        reason = {
            "window": "The original Chrome window lost focus.",
            "page": "The quiz address changed. Check the active tab.",
            "transition": "Chrome didn\u2019t finish loading the next quiz page.",
            "challenge": "A verification prompt needs your attention.",
            "provider": "Chrome accessibility data was unavailable.",
            "incomplete": "Couldn’t verify the answer choices and the question button.",
            "ambiguous": "The answer choices weren’t unique.",
            "unknown": "No unique match in the question database.",
            "missing": "The expected answer wasn’t among the visible choices.",
            "selection": "Chrome didn’t confirm the matched choice was selected.",
            "stale": "The previous question was still on screen.",
            "unstable": "The question or click target changed.",
        }.get(stopped[1], "Couldn’t verify this question.")
        return event("error", "quiz.reader", "Trivia stopped before submitting", reason)
    if line == "Checking for rewards before the estimated reset":
        return event("info", "reward.early", "Checking for rewards early",
                     "The saved batch stays in place until a new reward is confirmed.")
    if line == "Trivia site says come back tomorrow":
        return event("warning", "reward.unavailable", "No reward available",
                     "The site says to come back tomorrow. No reward recorded for this quiz.")
    if line == "Reward confirmed by user":
        return event("success", "reward.manual", "You confirmed the reward")
    if line.startswith("Reward flow completed"):
        return event("success", "reward.returned", "Quiz finished", "Currency balance not verified.")
    selection = re.fullmatch(r"Answer selection (empty|spans multiple lines) at option (first|second|third|fourth)", line)
    if selection:
        title = "No answer text selected" if selection[1] == "empty" else "Selected more than one line"
        return event("warning", "quiz.selection", title,
                     f"Check Chrome zoom and the {selection[2]} answer position.")
    if line.startswith("Automatic sign-in stopped:"):
        stage = re.search(r"stage=([a-z_]+) category=([a-z_]+)$", line)
        detail = ""
        if stage and stage[1].startswith("image_") and stage[2] == "image_or_focus_guard":
            detail = f"{stage[1]} · {stage[2]}"
        title = "Couldn’t verify the login form"
        if stage and stage[1] == "image_username_focus":
            title = "Couldn’t focus the username field"
        elif stage and stage[1] == "image_password_focus":
            title = "Couldn’t confirm password field focus"
        elif stage and stage[1] == "image_password_entry":
            title = "Password entry stopped before Log in"
        if stage:
            detail = {
                "chrome_not_foreground": "The original Chrome window lost focus. Keep it in front.",
                "keyboard_focus_missing": "Chrome didn’t confirm where keyboard input would go.",
                "form_changed": "The page or sign-in fields changed during the check.",
                "control_unavailable": "Chrome stopped reporting the sign-in fields.",
            }.get(stage[2], detail)
        return event("warning", "login.form_check", title, detail)
    state = re.fullmatch(r"(Waiting for manual sign-in|Sign-in verification stopped) \(([a-z_]+)\)", line)
    if state and state[2] in SESSION:
        return event("warning", "login." + state[2], SESSION[state[2]])
    number = re.fullmatch(r"Reading trivia question (\d{1,2})", line)
    if number and 1 <= int(number[1]) <= 12:
        return ProgressEvent("info", f"Reading question {number[1]} of 12", "quiz.question",
                             source, number=int(number[1]), total=12)
    battle = re.fullmatch(r"=== BATTLE #(\d+) ===", line)
    if battle:
        return event("info", "farm.battle", f"Battle {battle[1]}")
    quiz = re.fullmatch(r"Opening quiz (\d{1,4}) of (\d{1,4})", line)
    if quiz and 1 <= int(quiz[1]) <= int(quiz[2]):
        return ProgressEvent("info", f"Opening quiz {quiz[1]} of {quiz[2]}", "quiz.open",
                             source, number=int(quiz[1]), total=int(quiz[2]))
    plan = re.fullmatch(r"Loaded (\d{1,4}) trivia quizzes", line)
    if plan and int(plan[1]):
        return ProgressEvent("info", f"{plan[1]} quizzes loaded", "quiz.plan",
                             source, total=int(plan[1]))
    resumed = re.fullmatch(r"Resuming trivia with (\d{1,4}) of (\d{1,4}) complete", line)
    if resumed and 0 < int(resumed[1]) <= int(resumed[2]):
        return ProgressEvent("info", f"{resumed[1]} of {resumed[2]} quizzes already complete",
                             "quiz.resume", source, number=int(resumed[1]), total=int(resumed[2]))
    for prefix, (code, title) in STEPS.items():
        if line.startswith(prefix):
            return event("info", code, title)
    for phrase, (code, title) in FAILURES.items():
        if phrase in line:
            detail = "Nothing submitted. Check page layout and zoom." if code == "quiz.option" else ""
            return event("error", code, title, detail)
    if line.startswith(("Bot execution failed:", "Custom module execution failed at:")):
        return None  # The launcher displays the process outcome separately.
    if level in ("ERROR", "CRITICAL") or line.startswith("Traceback ("):
        return event("error", "bot.error", "An automation step failed",
                     "Check the local bot log at the time shown.")
    if level == "WARNING" and "timeout" in line.lower():
        return event("warning", "screen.timeout", "A screen element took too long to appear")
    return None


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")
