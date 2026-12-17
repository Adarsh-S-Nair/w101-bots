"""Translate bot output into a small, safe vocabulary for Activity and diagnostics."""
from dataclasses import dataclass
from datetime import datetime
import re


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
    "Reusing open Wizard101 game": ("game.resume", "Using the open game"),
    "Reusing open Wizard101 launcher": ("game.patcher", "Using the open Wizard101 launcher"),
    "Wizard101 launcher already signed in": ("game.signed_in", "Already signed in. Waiting for Play"),
    "Continuing from Wizard101 title screen": ("game.title", "Continuing from the title screen"),
    "Entering selected wizard": ("game.character", "Entering the game with the selected wizard"),
    "Starting login automation": ("game.login", "Checking the Wizard101 login form"),
    "Using verified remembered game username": ("game.remembered", "Using your remembered username"),
    "Login button clicked successfully": ("game.submitted", "Submitted the game login"),
    "Waiting for game to load (enabled play button)": ("game.patch", "Waiting for Play"),
    "Play button clicked successfully - game starting": ("game.play", "Starting the game"),
    "Skipping Wizard101 intro screens": ("game.intro", "Skipping the startup screens"),
    "Title screen detected successfully": ("game.title", "Reached the title screen"),
    "Play button detected - clicking it": ("game.character", "Entering the selected wizard"),
    "Spellbook detected successfully": ("game.ready", "Confirmed the game is open"),
    "Starting housing navigation automation": ("garden.home", "Locating Red Barn Farm"),
    "Player is already in house, executing": ("garden.home_here", "Already at a house"),
    "Starting gardening automation": ("garden.start", "Checking your garden"),
    "Successfully navigated to garden area": ("garden.arrived", "Reached the garden"),
    "Checking if elder couch potatoes are ready": ("garden.elder", "Checking for Elder plants"),
    "No plant needs detected": ("garden.clear", "No care indicator detected"),
    "Reading current garden needs": ("garden.check_needs", "Checking plants for water, music and pests"),
    "Checking garden responsiveness": ("garden.lag", "Waiting for the garden to respond"),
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
    "Garden exit clicked": ("garden.exit", "Closing Wizard101"),
    "Garden client closed": ("garden.closed", "Wizard101 closed"),
    "Couch potatoes harvest completed": ("garden.harvested", "Finished the harvest pass"),
    "Successfully clicked on confirm plant all": ("garden.planted", "Confirmed Plant All"),
    "Starting replanting process": ("garden.replant", "Replanting crops"),
    "Plant needs detected": ("garden.tend", "Tending plants"),
    "Couch potatoes are elder and ready": ("garden.harvest", "Harvesting crops"),
    "Spinning in circle until enemy detected": ("farm.search", "Looking for the next battle"),
    "Starting continuous farming": ("farm.start", "Starting the battle loop"),
}
FAILURES = {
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
    "Multiple Wizard101 sessions detected": ("game.multiple", "Keep only one Wizard101 session open"),
    "Wizard101 window unavailable": ("game.focus", "Bring Wizard101 to the front and try again"),
    "Wizard101 game screen unrecognized": ("game.screen", "Open the game with the spellbook visible"),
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

    if line.startswith("Garden exit incomplete"):
        return event("warning", "garden.exit_incomplete", "Garden saved · Check Wizard101",
                     "Couldn’t confirm the game closed. The visit is complete.")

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
    recovery = re.fullmatch(r"Garden responsive after (\d{1,3}\.\d)s \(\d+ fresh samples\)", line)
    if recovery:
        return event("info", "garden.ready", f"Garden responding again after {recovery[1]}s")
    if line.startswith("Visual garden care stopped: Couldn’t confirm one bed before checking"):
        return event("error", "garden.bed_missing", "Couldn’t locate the bed · No spells selected")
    if line.startswith("Visual garden care stopped: Pointer interrupted before the needs scan"):
        return event("error", "garden.pointer", "Pointer moved before the plant check",
                     "No spells selected. Leave the mouse still during the next run.")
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
