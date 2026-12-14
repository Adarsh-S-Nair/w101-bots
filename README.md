# W101 Bot Launcher

On Windows, double-click **Launch W101.bat**. The launcher uses the project's
`venv` or `.venv` and opens on **Trivia**. Opening the launcher does not run a bot.
Click the bot name to switch bots. Drag the top bar to move the window.
The window expands when you open **Activity** or need to confirm sign-in.
Click the gear to manage the shared account and choose **Dark**, **Light**
or **System**. Theme changes save immediately. In settings, **×** or **Esc**
returns to the selected bot and clears unsaved credentials.

## Run trivia

1. Click the gear to save your Wizard101 account.
2. Click **Launch Trivia**. The bot starts immediately with automatic sign-in. Keep the trivia tab in front and let the bot control the mouse and keyboard.
3. The bot checks the form and clicks **Log in**. Only a detected CAPTCHA prompts you. Solve it in Chrome and keep the tab in front. When the check clears, the bot activates the second **Log in** button once if needed. If sign-in already succeeded, it skips that button.

The launcher stays visible in the upper right during trivia. Drag the title bar
if it covers part of the page. The ring counts quizzes after the reward flow
is confirmed. The 12 ticks show the current question in green and previous
questions in the foreground color. On the last question the bot looks for
the full **Claim Your Reward** button. After both claim steps, the launcher
looks for **Take Another Quiz**. If that takes a few seconds, it shows
**Check reward** and keeps watching while you complete any CAPTCHA in Chrome.
If the site confirms your reward and the launcher is still waiting, click
**Reward collected**. This records one quiz and continues the batch. If
you are unsure, click **Stop** or press **F8** to leave it unconfirmed.
The terminal version asks you to type `COLLECTED` for manual confirmation.

For manual sign-in, use the command-line option below and follow the terminal prompts.

Both paths require the Windows accessibility adapter. Before opening any quiz,
the bot checks the original Chrome window, exact trivia URL, absence of a
visible challenge and presence of a logout control. Automatic sign-in also
checks the configured account when available. If those checks fail, the bot
stops and shows the reason in Activity. It never solves a CAPTCHA. If a
completed check remains unrecognizable, press F8 and check **Activity**.

Automatic sign-in types your username, presses **Tab**, checks that the
password field has focus and types your password. It pauses 75–115 ms
between characters. Losing focus during typing stops entry immediately.
If Chrome loses focus during verification after **Log in**, bring the
original trivia window back to the front. The bot allows up to two minutes
away from that window and resumes checking without retyping your password.

Press **F8** during a run or click **Stop**.
The bot may take a moment to finish its current action. The launcher returns
to its normal position when the bot exits. **Activity** starts collapsed.
Open it to see the latest steps or diagnose a failure. Stopping leaves the browser and game open.

Trivia can submit answers and attempt to claim rewards. Stay present and review
the site's rules before running it. A completed run does not verify the account
balance. See [the trivia review](TRIVIA_REVIEW.md) for limitations.

## Resume trivia and estimate the next run

Automatic sign-in saves each confirmed quiz immediately, even if a later
quiz fails. **Resume Trivia** skips those quizzes. After a full batch,
the button becomes a countdown. It returns to **Launch Trivia** at zero.
The launcher never starts another run on its own.

**Total run time** adds the time spent running trivia across attempts for
the same account and batch. It includes sign-in and time waiting for you
during a run. It pauses between attempts and stays visible beside the
completed batch until reset. A batch starts with its first confirmed quiz,
including the time spent reaching it. For older runs, the launcher can
recover durations from `bot_tracking/trivia_execution.json` when both
the quiz name and confirmation time match.

[KingsIsle](https://kingsisleblog.com/2020/06/03/freekigames-trivia-quizzes-location-change/)
describes a daily limit of 10 quizzes, with each quiz eligible once per day.
A [Wizard101 administrator](https://www.wizard101.com/forum/halstons-laboratory/trivia-8ad6a416473e3efb01477d4105256ed6)
estimates about 22 hours. The launcher uses that estimate for each quiz
in a partial batch. For a full batch, it waits 22 hours from the last
confirmation so the whole set can be repeated. The website determines
actual eligibility and may reset at a different time.

Progress lives in `%LOCALAPPDATA%\W101 Bot Launcher\trivia.sqlite3`.
It contains a hash of the account name, quiz and attempt identifiers,
UTC timestamps and elapsed seconds.
The launcher clears expired entries when it checks progress, including
after a restart. The countdown only reflects automatic runs on this PC.
Manual sign-in does not establish which saved account to update.

## Manage the shared Wizard101 account

Trivia, Gardening and Farming share one username and password for automatic
sign-in, including runs started from the command line. The launcher keeps
the original Windows Credential Manager entry `W101 Bot Launcher/Trivia`
so an account you already saved works for all three bots. To replace
the saved pair, enter both fields and click **Save account**. The password
field opens empty. Use **Remove** and confirm to delete the launcher’s copy.
These actions do not change your password on the website.

Before the first save, all bots can use the existing environment or
`.env` values. After removal, the bots do not silently switch back to them.
The launcher never edits `.env`, so any existing plaintext password there
remains.
The vault password is never placed in launcher preferences, command arguments,
environment variables, the clipboard or activity reports. Treat other apps
running under your Windows account as trusted. They may access saved credentials.

## Troubleshooting a run

Open **Activity** and select a step for its event code and source location.
After the run, use **Copy details** to share the diagnostic events. The button
stays disabled during automation because the bot uses the clipboard.
The latest run is also saved in `logs/launcher-latest.jsonl`. This report
uses predefined descriptions and excludes raw browser text, credentials,
clipboard content and exception messages. The separate daily Python log
has more detail and may contain local paths. Review it before sharing.

## Other bots

**Gardening** checks whether Wizard101 is open. Click **Launch Gardening**
to start the game, reuse the sign-in window or continue in the current game.
At character selection it uses the selected wizard. In an open game it
waits for the spellbook before navigating to the garden. If multiple game
clients are running, leave only the one you want open. Gardening checks,
tends, harvests or replants crops.

During Gardening and Farming, a compact top-right panel shows the current
step and elapsed time. Clicks pass through to the application behind it.
Use **F8** to stop. The full launcher returns when the run ends. On Windows
the panel requests exclusion from screen captures and stays hidden if
Windows cannot confirm it. Exclusive fullscreen games may cover the panel.
The bot leaves the game's display mode and resolution alone.

When Wizard101 is closed, Gardening and Farming use the official launcher.
If `Wizard101.exe` starts `WizardLauncher.exe`, the bot verifies that the
new executable is in the same installation under `PatchClient\BankA` or
`PatchClient\BankB` and has a valid KingsIsle signature before sending
sign-in input. Windows PowerShell performs this local signature check.
After sign-in, the bot allows up to 15 minutes for updates and checks for
the enabled Play button every half second plus image processing time.
It searches inside the verified launcher window and clicks as soon as
Play is ready. The worker logs a progress message each minute during long
updates. For the fastest start, use an already connected game session.

### Check Couch Potatoes

When starting at Red Barn Farm, the bot uses the outside starting point to
line up its route to the garden. It checks plant status right at the plot,
without another trip to the house for the scan. Keep Wizard101 in front.

The bot looks for a visible seedling, tries the planting and spell positions
from `config/garden_config.yaml`, then searches nearby. It checks each hover
twice and looks for the tooltip anywhere in the game window. Only the
recognized plant details can update the dashboard.

The launcher shows one observed plant per run. The stage beside Couch Potatoes
comes from the last game scan. The large timer estimates time left until Elder.
The percentage and progress bar show how far the plant has come from Seedling
to Elder. The smaller timer below the bar counts down to the next stage
when it comes before Elder. Needs and pests appear together.
“Unknown” means a field was missing or unreadable. Expand **Likes & dislikes**
to see how each item changes stage time. Each percentage applies to the
time left after the preceding effects. **Missing likes** stays visible even
when the list is collapsed. It shows the known likes missing from the scan,
ordered by potential time savings while active. Expand the list for any
dislikes you can remove. Only observed effects count toward the timers.

**Next check** gives the suggested return time in your local time zone.
If you cleared all needs and pests and left the garden, you can usually
wait until the next stage. The suggestion includes a 30-minute cushion
to reduce the chance of arriving early. For example, with 8h 48m left
until Mature, the suggested visit is in 9h 18m. Return then, check for
new needs and pests, and clear them before leaving. The launcher flags
unresolved care first. It samples just one plant, so check the rest of the
garden during your visit too.

The game bar measures the current stage. The launcher weights each stage
by its duration in `config/plant_database.yaml` and applies the detected
effects. With the default durations, 13.9% through Young is about 6.6%
of the full cycle. The percentage advances with the Elder timer, including
while the launcher is closed. Estimates assume conditions stay the same.
[Players report](https://www.wizard101.com/forum/housing-gardening/plant-growth-while-offline-8ad6a42462d7cf7501631257e5442a7b)
that visiting the garden starts the next stage. The launcher pauses the
Elder estimate at that boundary until a fresh scan updates the reading.
Timers are hidden when progress is unreadable or growth has stopped.
Use the arrows to see earlier estimates
as they stood at the time of each reading.

Until the first successful check the panel stays empty. A missed check keeps
the previous reading and timestamp. **No plant reading** means the garden
routine finished without saving fresh details. Activity shows the reason.

Run `python check_plants.py` to see the recommended next check without
opening Wizard101. Use `python check_plants.py --schedule` for the saved
stage and in-game progress. The tracker uses the same cushion for the next
stage. It suggests a retry after six hours if it has no timing data and one
hour if the plant was already due at the scan. These are advisory retry
times. Only a scheduled **Auto-run** starts the bot without a click.

### Gardening Auto-run

Turn on **Auto-run** in Gardening to run at each future **Next check**.
It starts off by default and remembers the switch on this Windows account.
Leave the launcher open or minimized, with the PC awake and Windows unlocked.
There is no Windows task or automatic unlock. Closing the app stops its timer.
Reopening restores a pending visit. The timer works on other bot tabs too.

The launcher waits for a minute of idle time, a free launcher, and an
unlocked desktop. If blocked for more than 15 minutes past the check time,
it pauses. The bot opens Wizard101 with your saved account if needed, or
uses the open session and selected wizard. It uses the keyboard and mouse
and can spend energy, harvest, and replant. Press **F8** to stop a run.
Turn off the switch to cancel future visits.

Each visit is consumed before startup. A successful run with a new, healthy
game scan and a readable growth bar schedules the next visit. A failed or
stopped run, unresolved care, or missing scan pauses the schedule. Check
**Activity**, resolve the issue, and use **Launch Gardening** once to resume.
Auto-run leaves the game open. A disconnected client or a sign-in prompt
that needs your input can prevent the next run.

Daily diagnostic reports live under
`%LOCALAPPDATA%\W101 Bot Launcher\gardening\YYYY-MM-DD.jsonl`.
They record the schedule, hourly timer checks, blocked starts, run IDs,
step timings, recognized errors, scan counters, plant data and outcomes.
They exclude raw process output, credentials, screenshots and raw OCR.
The existing worker log under `logs/` is separate.

The reader uses local Tesseract with English data and the garden reference
images. It saves only the last 12 structured readings for this Windows user
in `%LOCALAPPDATA%\W101 Bot Launcher\garden.json`. Scans are shared across
wizards on this PC. The scanner stores no screenshots or raw OCR text.
To test an image offline without saving it, run
`python -m tools.scan_garden --image "path-to-screenshot.png"`.

### Farming

**Farming** runs battles continuously until stopped. Its run modes are listed below.

| Run mode | What it does |
| --- | --- |
| Full workflow | Starts the game, signs in and runs the bot |
| Already in game | Skips startup and runs the bot in the current game window |
| Game startup only | Starts the game and signs in without running bot tasks |

When game startup requires sign-in, keep the Wizard101 launcher in front.
For the side-by-side form the bot checks a remembered username against
your saved account using local OCR. A match skips username entry. If
the name differs or is unreadable, the bot clears it and verifies the
empty field before entering the saved name. It never logs the username
or saves the crop. While waiting for Play, switching away pauses input
until the same launcher window returns to the foreground. The 15-minute
timeout still applies. Game login supports printable ASCII characters. If the
form cannot be verified, sign in yourself and launch Gardening again.
For Farming, choose **Already in game** after signing in yourself.

The launcher saves the theme and Farming mode in `data/launcher.json`.
Advanced bot settings are in [config](config/README.md).

## Setup and command line

If you already run the bots, install the launcher's Qt dependency in the same
environment with `.\venv\Scripts\python.exe -m pip install -r requirements-launcher.txt`.
For a fresh setup, install Python and Chrome, then run these commands from
PowerShell in the repository.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install pyautogui pyperclip pillow opencv-python numpy pytesseract psutil pyyaml python-dotenv colorama
.\venv\Scripts\python.exe -m pip install -r requirements-launcher.txt
.\venv\Scripts\python.exe -m pip install -r requirements-trivia-auth.txt
.\venv\Scripts\python.exe launcher.py
```

The last install adds the Windows accessibility adapter for trivia.
For game workflows, check the launcher path in `config/config.yaml` or set
`WIZARD101_LAUNCHER_PATH`. Save your account using the gear.
OCR features also use the Tesseract executable.

For direct trivia startup, double-click **run_trivia_bot.bat** or run
`.\venv\Scripts\python.exe main.py --type trivia --custom-only`. Add
`--manual-login` to skip automatic sign-in. For the offline tests, run
`.\venv\Scripts\python.exe -m unittest discover tests/offline`.

### Preview without starting a bot

Run `.\venv\Scripts\python.exe -m tools.preview_launcher` to render the launcher,
settings, progress, countdown and activity panels in both themes to `%TEMP%\w101-preview`.
The command uses synthetic data and hidden Qt widgets. It does not read your
saved account, control the desktop or launch a bot. Optional arguments include
`--bot Gardening`, `--theme Light` and `--output PATH`.
