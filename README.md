# W101 Bot Launcher

On Windows, double-click **Launch W101.bat**. The launcher uses the project's
`venv` or `.venv` and opens on **Home**. Selecting a dashboard row opens its
section without starting a bot. Gardening Auto-run keeps its existing schedule.
Use the left navigation to switch between **Home**, **Trivia**, **Gardening**,
**Questing**, **Pets** and **Gear**. Drag the top bar to move the window. The main screens
use React inside Qt WebEngine. Everything loads from the local build without a
web server. Windows account settings, garden debug tools, compact monitors
and interactive sign-in prompts stay in Qt. Credentials never enter React.
Click the gear to manage the shared account and choose **Dark**, **Light**
or **System**. Theme changes save immediately. In settings, **×** or **Esc**
returns to the selected bot and clears unsaved credentials.

On **Home** in the desktop launcher or phone companion, choose the wizard name
above the energy reading to switch saved profiles. The choice is shared by both
apps and persists after restarts. The first wizard discovered initializes the
profile. After that, only you change it. To add a wizard or refresh a portrait,
open the Character book (**C**) while the game is in focus.

Choosing a profile only changes what you see in the apps. With multiple saved
wizards, starting **Gardening**, **Questing**, a pet task or **Play All** uses
that profile for game tasks. If another wizard is in the world, the bot checks
the Character book, uses **Quit** to return to the classroom, finds the selected
name and school, clicks **Play**, then verifies the book again. Leave the game
in the open world outside combat and dialogue, or at character selection
(3440 × 1440, normal interface scale). An unreadable or missing wizard stops the run.

Trivia is browser-only. Scheduled runs, movement-only tests, gear and Save & Exit
keep their existing identity checks and do not switch characters. Shared Crowns
stay visible across profiles. Finish running jobs or save edits before switching.

### Preview a new wizard

On desktop **Home**, open the wizard name dropdown and choose **New wizard**.
Use a free slot on the existing account. Start at character selection or with the game closed. This flow is
calibrated for English at 3440 x 1440. Choose the school, Style A or B, and
optionally a numbered appearance preset. The default keeps the game's preset.

Pick a first name, prefix and suffix, or leave all three on Random. The lists
in `assets/wizard-names.json` are an alphabetical snapshot of the installed
English (en-US) human character name tables. First names depend on style.
The launcher offers nonempty parts for custom names. Wizard101 still decides
which combinations it accepts. The bot uses the highlighted row and its
neighbors to calculate the shorter way around each list, including empty
surname slots. It rechecks position after at most 15 clicks.

**Preview in game** stops before Done. At the English name picker, previewing
a specific name again changes only the name. Check the appearance and school
in game. To submit automatically, explicitly check **Press Done automatically**
before starting from character selection. The worker checks the highlighted
parts against the name banner and clicks Done at most once. Verify the outcome
in game. Creation never deletes a wizard or switches saved profiles.

Keep the mouse still. F8 stops the worker. The most recent stage and result
are in `%LOCALAPPDATA%\W101 Bot Launcher\wizard-creation-last.json`. When the
game can be captured safely, failures also save a game image and cursor
metadata under `failures\creation` there.

### Review a disposable wizard

The desktop launcher can delete one explicitly designated level 1 or 2 test
wizard. This is **off by default**. The original profile is always protected.
To opt in, put a single JSON object such as
`{"name":"Example Frost","school":"Ice","level":2}` in
`%LOCALAPPDATA%\W101 Bot Launcher\disposable-wizard.json`. Remove the file to
disable the action. The name, school and level must match the active saved
profile and the live wizard (3440 x 1440).

Move anything valuable off that wizard first. On desktop Home, select the
test profile and click **Delete wizard** at the bottom of Overview. Check the
portrait, full name, school and level. Type `ABRACADABRA` and click **Delete
permanently** within 60 seconds, or cancel to leave the game untouched.
This authorizes one attempt for that wizard, valid for three minutes.

If the game is closed, the launcher uses Start W101. In the world, it checks
the Character book before using Quit to return to character selection. It
checks the highlighted wizard twice and opens the game's blank prompt.
The launcher verifies the name on that prompt, fills in the word and checks
the wizard and button again before submitting. There is no second launcher
confirmation. A different wizard, fight, dialogue or unreadable screen stops
the process. The bot never guesses a seat or clicks Play.
F8, focus loss during input or a mismatched screen stops the attempt.
The last stage and result are kept in `wizard-deletion-last.json` in the
launcher data folder. Failed checks also use the local failure capture below.
Cancel any remaining prompt in the game. Check the result there before
continuing. When two consecutive reads show the roster with a different
wizard selected, the launcher removes the deleted profile from both selectors
and returns to the original profile. This is a screen check, not a server
receipt. An uncertain result leaves the saved roster intact. History and the
opt-in file move to `archived-wizards` so reusing a name starts fresh.
No scheduled job, retry,
phone control or Questing run can approve deletion.

With one windowed or borderless Wizard101 client focused and the launcher idle,
press **Shift+Tab** to open the launcher over the dimmed game. Press it again or
click the dimmed area to return. Drag the launcher title bar to move it within
the game, or double-click the bar to center it. The overlay remembers its own
position separately from the desktop window and small widget. Starting a bot
also closes the overlay.
Another program using the same shortcut or exclusive fullscreen can prevent it
from opening.

Hold **Ctrl** in Wizard101 and drag a live widget. Release the mouse to save.
Pet notices, scans, Gardening and Questing share the position relative to the
game window. Release Ctrl to resume click-through. Trivia keeps its separate
top-right position. When no widget is showing, **Settings → In-game widget →
Move widget** opens a preview. Right-click the preview to cancel or use
**Reset** for the default position partway down the right edge.

Press **Ctrl+R** with the idle launcher focused to reload the latest files
saved in this project, including the compiled React bundle. The launcher returns
to the same section and window position. From the overlay, **Ctrl+R** reopens
the overlay over the same visible Wizard101 window, including the active Pets
tab and saved goal. If that game closes, is minimized or can’t be identified,
the launcher opens normally. A regular launch still opens on Home.
Reload leaves running bots and debug sessions alone. Save or
clear account edits first. The shortcut does not pull changes from GitHub.

## Wizard Companion

Use Safari or Chrome on your phone to check energy, upcoming garden visits,
pet training forecasts, the last verified snack tray, Trivia and the activity
journal. You can launch or stop tasks, adjust energy settings, switch pet goals,
manage garden Auto-run and use the launcher's regular **Save & Exit**. Opening
a failed entry lets you review the task before starting another run.

1. Install the updated launcher requirements and run the React build once
   using [Setup and command line](#setup-and-command-line). Sign in to
   [Tailscale for Windows](https://tailscale.com/download/windows) on the PC.
   Your phone only needs a browser.
2. In the idle launcher, open **Settings → Phone access → Enable**. If prompted,
   choose **Allow HTTPS** and approve [Tailscale Funnel](https://tailscale.com/kb/1223/funnel)
   for this PC. The launcher leaves existing Tailscale web services alone.
3. Scan the QR code with the phone camera and tap **Pair this phone**.
   You can also open the displayed HTTPS address and type the ten digits.
   Choose **Pair phone** or **New code** for a fresh code. Each code expires
   after five minutes or five attempts. Keep the QR and code private.
4. Close Settings on the PC. Leave the launcher running, Windows awake and
   the desktop unlocked for game controls. Anyone physically at an unlocked
   PC can use it. Try the phone on cellular data before heading out.

**Access and privacy.** Phone access starts off. Enabling it publishes the
pairing page on the internet. The local server listens only on loopback.
Status, history, game images and commands require a paired browser. Pairing
lasts 30 days and replaces the previous browser. Windows protects the saved
pairing on the PC. Use **Turn off & unpair** on the PC to revoke it and stop
the connection. Closing the launcher stops the connection until the next
launch. If Tailscale is signed out, reconnect it and try again in Phone access.

**Game** shows a preview of the foreground Wizard101 client on request,
refreshed every three seconds while visible. There is no general remote
desktop or credential editor. Sign-in prompts, CAPTCHA, hovering over gear
sets and reviewing scans can still require the PC. Manual runs can take over
the mouse and keyboard and spend energy. Stop requests cannot undo actions
already taken. If a connection drops, check Activity before retrying.

**Optional notifications.** Enable **Settings → Run alerts** on the phone
for task results and upcoming scheduled garden visits. On iPhone, use
**Add to Home Screen** and open the installed app before enabling alerts.
If it asks to pair, use a new code from the PC. Notification delivery
depends on browser support, permissions and a connected launcher.

### Codex repairs

Open **Activity → Repairs** on a paired phone. The switch is off on a new
installation. Turn it on to investigate future failures. The journal shows
the last 12 reports, checks, retry outcomes and any published fix. It adds
no push alerts. Normal run alerts keep their existing setting.

Each eligible failure starts a separate read-only Codex CLI session using
the PC's Codex sign-in and usage allowance. It gets filtered activity,
short snippets of eligible waits and, when available, a temporary crop of
the focused in-world game panel. The crop can include visible player names.
The launcher never attaches the full desktop, browser or raw log. Recognized
account and verification problems stay local.

Codex can recommend review, a transient retry, or one of a fixed list of
longer UI waits. The launcher tests changes in a temporary copy, requires
a clean master branch, then restarts with a one-use handoff. It waits for
one minute of inactivity on an unlocked PC and abandons recovery after
15 minutes. Starting another task or disabling repairs cancels a pending
retry. A normal restart never starts a recovery run.

Only a confirmed pre-action failure can retry, once. The retry can use the
mouse and keyboard and spend the original task's energy. Pet training
rechecks the target and gardening reserve. Gardening retries use scheduled
input checks and skip manual Quick Sell. A failed retry leaves the game
open and restores the original wait if the file is still unchanged. After
a successful retry the launcher commits only the tested file and pushes to
origin/master when the branch is in sync. Check **Needs review** for
unverified results, partial work or a Git problem.

## Save & exit

Every game exit uses the same sequence, including scheduled Gardening and
completed training batches. For a manual exit, close chat and other menus
with one wizard in the world, then click **Save & exit** on **Home**.
On desktop, look beside **Recent activity**. The button stays visible while
the game is open. The **Shift + Tab** overlay can start the check even
when the last orb reading has expired or the wizard still needs to sync.
The launcher checks the live game after returning focus. When wizard identity
is required, it checks the Character book against the selected profile before
changing gear and again before saving. A mismatch leaves the game open.
Outside the overlay, the desktop and phone require a visible energy orb
within the last 30 seconds. Bring the game forward to refresh it.
Leave the mouse still. The launcher equips the Gardening set and its saved
pet with **Ctrl+3**, releases Ctrl, checks backpack space with **B** on
the calibrated 3440 × 1440 layout, then opens character stats
with **C**. It checks two readings of energy, gold and Crowns against each
other, checks energy against the orb and verifies your Energy gear maximum
if configured. The first verified reading sets an unknown maximum.

On desktop and mobile, Home shows Energy alongside the last saved Gold,
Crowns and Backpack count. Hover over Backpack on desktop for free slots
and the save time. The count turns amber at 90% and red at or above capacity.
With Run alerts enabled, your phone gets a warning when the backpack enters
either range. Open **Backpack** in the game to refresh the count without
exiting. Hover over Gold for its cap. Gardening still checks live space
before harvesting.
The launcher uses the refill countdown when readable.
It writes the numbers to `character.json` alongside the energy settings,
closes the book, then uses **Esc → Quit → Exit**. If verification or saving
fails, it stops before quitting. Press **F8** to stop. If quitting fails
after the save, the snapshot remains on Home.

## Background observation

Energy and Pets share a single observer in the React launcher. Each has its
own switch. The observer stops when both are off. When the game is closed it
checks again after about five seconds. When the game is in the background it
checks again after about two seconds. Only one focused, visible game client
can supply screen regions. The observer sends no mouse or keyboard input.

With either Energy or Pets monitoring enabled, opening **Backpack** during
manual play also updates Home on desktop and mobile. On the calibrated
3440 × 1440 layout, keep the Backpack title and counter visible for a
moment. The launcher verifies two matching counts, then watches for changes
until you close the page. It saves only the numbers and their time in
`backpack.json`. This works before your first Save & Exit and leaves the
Gold, Crowns and energy readings alone. Closing the page or switching away
before confirmation leaves the last reading intact. Save & Exit still does
its own check and shows a dash if the count cannot be verified.

Readers due together share a window check and reuse identical regions within
that pass. The observer keeps at most one read in progress per feature. A slow
pet read leaves energy monitoring available. Pets checks about every 750 ms
during play and every 250 ms on a visible Talents page. Text recognition runs
only after the page settles. The pet reader pauses during manual collection
scans, bot runs and gardening diagnostics. Energy can still read the garden HUD.

## Energy

Click the energy orb at the top of **Home** to pause monitoring
or set your energy maximum, regeneration rate, garden budget and next snack.
Hover over the orb for its status. Choose **Regular gear** or **Energy gear**
next to **Maximum energy** and enter the corresponding total from your character
menu. Switch the preset when you change gear. **Save & exit** selects Energy gear automatically.
The liquid represents the fraction of the selected maximum. If the maximum is
unknown or lower than the reading, only the number is shown.
The React launcher checks about every five seconds
while it is open, including when minimized. It samples only the lower-left and
upper-center HUD regions of a single foreground Wizard101 client. It sends no
input, saves no captures, and requires two matching readings from the same
process. Numeric readings, times and settings stay in `energy.json` and
`energy-gear.json` under `%LOCALAPPDATA%\W101 Bot Launcher`. This tracks one wizard at a time.
Switching characters can replace the reading. Check your maximum after changing
gear. The rate starts at 7m 30s per point. Switch to 10m when membership ends.

Forecasts assume no spending after the last reading. The lightning bolt next to
the Gardening timer shows the planned energy cost. Gardening and the energy
orb show the projected balance or shortfall. The one-day Mature check uses the care
budget (40 by default). When the next visit is the Elder check or harvest,
the planner reserves 2 energy per seed (138 for 69 Couch Potatoes).
For a care alert with complete needs and pest information, the planner estimates
one area cast per observed need (15 each for water and music, 10 for pests).
A single plant may not represent the entire plot. For a healthy Seedling,
the launcher still checks for needs at Young and reserves the care budget
for the estimated Mature visit. The Young scan updates that estimate.
Any detected needs take priority immediately. Future or incomplete care
checks use the editable care budget, initially 40. Change the plant count or
care budget in the orb.

**Runs now** on Home and in the Guide counts complete training rounds you
can pay for now while leaving enough energy for planned care or replanting.
On your phone, tap the play button next to **Pet training** to choose how
many runs to start and review the energy cost. Tapping the row opens the
full guide. The PC checks the pet and budget again when you confirm.
Open the energy orb to see the cost of those runs and the predicted balance at
the visit. The forecast counts whole refill ticks after spending, respects the
selected gear maximum and stops at the recommended age. A shortfall means
zero runs. Missing energy, maximum or visit information hides the estimate.
Check your gear preset after changing pets and refresh the HUD after spending.

The small clock on the Pets row recommends starting training one refill
interval before the training pet's energy cap. Hover for the local deadline.
It turns gold in the last hour. If switching pets would already cost energy,
the clock shows the amount at risk instead. The reminder stays hidden when
the garden check comes first, no runs fit the budget, or monitoring is off.
It never starts training.

When the Guide recommends training, Home and the Guide show when you could
have enough energy for the next age. Expand the Guide estimate for the first
run, XP per snack and projected gardening costs. The energy orb shows the full
Guide target if it spans several ages. These are estimates for manual batches.
They assume you train as energy becomes available, have snacks and spend no
other energy. Travel and feeding time are extra.

The estimate uses up to 20 recent verified normal snack gains for each pet
name and body, stored locally in `pet-training-xp.json`. A matching successful
training report can supply the initial sample. Without samples it uses the
40, 45 and 50 XP rotation in Energy settings. The paid run limit and XP preview
still use the configured rotation. Edit XP for the session or rescan the collection.

## Home and Trivia history

**Up next** shows the next estimated event when the queue is empty. Expand it
on desktop or phone to see garden visits and their energy needs, upcoming pet
training and age estimates, hatching cooldowns and Trivia resets in time order.
Selecting an event opens its page. These estimates don't start any bots.

The flame beside **Trivia** shows consecutive local days with a completed
ten-quiz reward batch on this PC, across accounts. Finishing a resumed batch
counts once on the day that final run started. Practice runs don't count.
The flame lights up when today's batch is complete. Yesterday's streak stays
visible until midnight while you finish today's quizzes. The initial count uses
the saved history. As old runs roll off, the tracker keeps their completion dates.

**Play All** on desktop and phone runs one pass through the activities shown on
Home. It checks a due garden first, then trains the Guide pet with the available
energy after the gardening reserve. It checks the orb again after gardening,
so the number of training runs can change. Unfinished Trivia runs last in Chrome
and can pause for sign-in or a CAPTCHA. Questing runs separately from its own tab or the Overview play button.

Play All remembers the game the bot opened across failed runs and launcher
restarts. Before Trivia, even on a Trivia-only retry, it checks the process ID
and start time and completes **Save & Exit** for that same game. A failed save
or exit stops the queue. A game you opened yourself stays open. After each verified
level-up, the Guide decides whether to continue training the same pet within
the original budget. An unverified level-up, a failed
step or a stop request ends the queue. Use **F8** on the PC or
**Stop** on the phone. Review the game before starting another run.

Each gem on Home represents one trivia quiz. The Gardening vine fills with
estimated progress toward Elder. When the current Mature timer reaches 100%,
Home and Gardening show the Elder artwork and **Elder (est.)** until a visit
confirms the stage. Earlier scans keep their recorded artwork. Questing shows the current Quest Helper objective.

When the Guide recommends training, the pet's saved portrait moves along the
Home XP bar as its current XP changes. The gold stripes on desktop show the
estimated gain from available runs. If the collection has no portrait, the
bar still works. During training, check **Up next** or the Guide for the
hatching cooldown.

**Pets → Guide** shows the last verified total in the basket. Open it for
Fancy Yogurt, Captain Canteloupe and Golden Wheat Bread counts, or expand
**Mega snacks** on the phone. Each verified feed updates `mega-snacks.json`.
After an Elder pass on the calibrated 3440×1440 farm layout, the bot opens
Pet Snacks, returns to page one and looks for those three names in every
card position. It stops when all three counts agree across two readings.
It closes the book before replanting. If a count is missing or unclear,
the previous inventory stays visible as last seen until the next check.

**Gardening → Mega snack balance** compares estimated Couch Potatoes production
with verified training feeds over up to 14 days. After one day it shows a
daily surplus or shortfall and the estimated snacks used per crop. The early
estimate covers less than one crop. Manual feeds are missing from the rate.
The tray comparison shows the change between the first and last recorded
tray totals in the window, including gains or spending outside the bots.

Until two Elder harvests are logged in that window, the estimate assumes one
mega snack per plant, your configured plant count and the latest growth
modifiers. After that it uses the time between Elder passes, including extra
time if the next harvest is overdue. It groups retries within 24 hours and
caps attempts at the plot size. An attempt doesn't confirm a drop. Mature
harvests and previews don't count. The launcher keeps recent batch counts
and tray totals in `snack-history.jsonl` so the Activity limit won't erase them.
These estimates never change training or gardening decisions.

Open **Recent activity** on Home to see the next garden visit, Trivia reset
and pet training estimate when available. Select a run to see its details or
use **Issues** to find failures, stops and results that need review. Garden
energy is estimated from cast attempts. Harvest counts are attempts, and
snack counts come from verified feeds. A failed aim check can show the local
targeting image while its timestamp still matches the run.

The timeline shows up to 100 results, ten at a time. It reads existing Trivia
history, the 14 most recent gardening report files and the latest pet reports.
The launcher keeps up to 100 additional local summaries in
`%LOCALAPPDATA%\W101 Bot Launcher\activity.jsonl` for replaced pet reports,
Questing, gear scans and Save & Exit. Previously overwritten pet reports
cannot be recovered. Viewing the timeline never starts a bot.

The energy orb shows the time until full at the selected regeneration rate,
assuming no spending. Click it to see the Guide's training cost and finish estimate.
When the cost exceeds the orb maximum, the countdown estimates the earliest
finish across refills. Train before the orb fills to keep regeneration going.
The forecast assumes current plant likes and growth rates continue, budgets
care at Mature, one follow-up and replanting each cycle. It recalculates after new readings. If a
garden deadline cannot be covered, the Guide withholds the estimate.

Open **Trivia** and select **History**. The top arrows
move through seven-day periods. Scroll through the runs in that week.
Select a row for details and press **Esc** to return.

The chart counts newly recorded quizzes by local start date, including partial
runs. The estimate uses 10 crowns per quiz and cannot verify your account
balance. Run time sums the individual worker durations, including failed
attempts. The Trivia page separately shows time for the current batch,
including launcher startup and retries. History covers up to 100 saved
attempts across accounts in this installation's `bot_tracking/trivia_execution.json`.
Practice runs are excluded. A manual reward missing from this file will
also be missing from the chart.

## Plan a pet

Open **Pets** to edit the Fire example or choose **New goal**. Type a pet body,
enter the five base caps before talents such as Mighty, then choose five
target talents and optionally the talent granted by a jewel. Check jewel
availability in game. Custom talent names are saved and marked uncalculated.

**Bonus** shows the fully trained value for each talent. If a value falls
short, the row turns amber and shows the maximum with perfect base stats.
Hover over a bonus for the unrounded estimates.
The Wizard101 stat icons from [Wizard's Companion](https://nerothon.github.io/tools/pets/statistics-calculator/)
are bundled in `assets/pet_stats` for offline use. Wizard101 artwork belongs to KingsIsle Entertainment.
Totals add the displayed values, omit mixed-school totals for the same stat,
and include the Dapper Corgi's 8 energy. Other body effects are excluded.
The estimates use the [Wizard's Companion formulas](https://nerothon.github.io/tools/pets/statistics-calculator/)
and [Final Bastion stat boosts](https://finalbastion.com/wizard101-guides/w101-pet-guides/how-important-are-selfish-talents/).

**Save goal** writes to `%LOCALAPPDATA%\W101 Bot Launcher\pet-builds.json`
on this PC. Editing a saved goal updates that entry when saved. Choose
**New goal** to start another goal. The dropdown beside **Pets** switches
between saved goals on every tab. Collection updates the ranking and talent
dots immediately. Open a pet before switching to compare that same pet against
another goal. Guide picks a next step for the newly selected goal.

### Train a pet

Open **Pets → Guide** and check the goal and pet. Train can open Wizard101
and sign in with your saved account. If you're already in the world, close
chat and menus or leave the Pet Pavilion map open.
**Train [pet name]** appears only for a training recommendation. Leave the
keyboard and mouse free. **F8** stops training. The widget shows progress.

* **Preview only** equips the pet and stops at level selection without spending energy.
* **Skip only** pays for one skip and leaves the snack choice to you.
* **Train once** skips, feeds one mega snack, checks the reward and clicks Finish.
* **Train up to N** repeats with Play Again. The displayed count and energy
  cost are upper limits. Each skip requires enough live energy to preserve
  the planned garden visit. A skip counts against energy even if feeding fails.

Train once and Train up to N use **Save & Exit** only if Train opened Wizard101
from a closed state, finished the approved batch or reached a verified stopping point,
returned to the world and saved progress. Existing games and patchers,
Preview, Skip only, other early stops and failures stay open.

All training modes check for Grumpy Gobblers and the Pet Pavilion map first.
Outside housing, Train looks for a Pet Pavilion location in **Social → Friendly
Players**. It checks the selected row again before clicking **Go to Player**
once, then waits for the loading screen. If it can't identify Wizard City
in the first two pages, it tries Home once. At a house it uses the World Gate
prompt or returns to **House Start → Outside** and checks for the gate behind
the starting point. Train can resume from **Teleport Where?** or the **Spiral Map**.
It pages back to Wizard City, checks for the green tick on its tree icon,
then clicks **Go to World**. It leaves the equipped house unchanged.
The route needs a reachable gate, an available Wizard City destination
and a friendly player in the Pavilion. It stops if it can't verify the route.
Try **Preview only** first. You can also enter the Pavilion manually and retry.

Friendly Players can land you inside the Hatchery. Its Pavilion map has no
green player arrow. At 3440 × 1440 with normal UI scale, Train checks for
Doctor Purreau or the Hatchery Scroll, then follows the yellow Quest Helper
arrow until loading starts. Once aligned, Train holds **W** through a
complete arrow fade, even if the arch moves out of view. It releases **W**
when loading starts. The exit attempt times out after 10 seconds. A retry
at the door can start from the visible arch alone if the quest text is
still present. Keep a quest outside the Hatchery tracked.
Train tries this exit once and checks the outdoor map again before equipping
a pet. You can retry from the open Pavilion map.

Outdoors, Train opens the map with **M** if needed. From the Hatchery patio
it follows the stairs out onto the lawn before turning toward Grumpy Gobblers.
It watches the player arrow while holding **W** and steers as it walks.
If progress stalls, it tries a mapped path that leads away from the blockage
or turns to one side, checks for movement and aims back at the tent.
It remembers blocked directions during the run and stops if it runs out of
alternatives. The movement log labels each leg as direct, trail or bypass.
At the **Grumpy Gobblers** prompt, it opens Pets, checks the recommended pet
against the collection and uses Equip once if needed. It verifies the equipped
badge and the Unequip control, closes Pets and checks the prompt again before
pressing **X**. It compares all five displayed stat pairs with the pet it just read.
During pet training and talent checks, moving the mouse pauses the trainer.
Leave it still inside Wizard101 for 0.6 seconds to resume. The trainer checks
the screen again before continuing and never repeats a completed skip or feed.
F8, mouse clicks, loss of focus or settling outside the game still stop the run.
On the walk to Grumpy Gobblers the trainer releases the movement keys and
checks the map again after the pause. Travel between areas and kiosk purchases
retain their separate input checks.

Automatic feeding reads the visible quantities of Fancy Yogurt, Captain
Canteloupe and Golden Wheat Bread. It selects the largest stack, breaking
ties from left to right. After each verified reward it expects only the
chosen stack to drop by one. It rechecks unexpected counts before selecting
another snack. For counts like 11 and 111 it separates and compares the
individual digits on the badge. Each batch starts with a fresh reading so
gardening drops are included. A new skip can start feeding while the XP
total on **Feed Your Pet** is still animating.
After feeding, the trainer checks the green snack bonus and stats twice
before saving progress. If it cannot read the bonus, it checks for a stable
XP gain on **Feeding Reward**. It stops if it cannot verify all three stacks, the
selection, or the reward. Check the game before restarting an interrupted
run. Verified XP and stats update the collection.

Overview and the Guide predict each feed from the last verified stack counts
and tray order. They use the pet's latest normal XP gain for each snack,
or its base XP until the pet has tried it. After a recorded Elder harvest
or when counts are unavailable, the forecast uses the pet's recent average
or the rotation in Energy settings until it verifies a new inventory. Each
successful book scan or verified feed refreshes the
prediction. The forecast does not increase the approved training budget.

If training stops on a count mismatch after paying for a skip, leave **Feed
Your Pet** open and restart training for the same pet within an hour. The
Guide checks the game session, stats, XP and disputed quantity, then reads
the unselected tray again before choosing a snack. That round uses the
previous skip. A round interrupted after selecting a snack must still show
the original selection and quantities. The Guide never retries a Feed Pet
click from the previous run.

**Automatic level-ups.** The trainer checks the pet name, next age, red
combat talent row and close button on the live popup. If the tray alignment
misreads the text, it locates the popup by its own red X and retries on
fresh frames. It still requires the exact name and next age. Saved screenshots
are optional diagnostics. The blue row is a Derby ability.
It closes the popup, chooses **Finish** and checks the same
equipped pet in both normal and Full Talent View. The new talent must agree
with the popup and the previous collection. The launcher saves the new age,
XP, stats and ten-slot pool, records the talent in Activity and refreshes the
Guide. If the Guide still recommends training that same pet, the trainer
returns to Grumpy Gobblers and checks the new skip price and garden reserve.
It stops at the original target age, the first off-goal talent, or the run
or energy limit, whichever comes first. Bonus XP can raise the skip price
earlier than expected, so the batch may finish with fewer runs.

If verification fails, the game stays open. The launcher keeps the skip
charge, earlier verified rewards and a reminder that survives restarts.
Choose **View pet** on the pending Guide step on desktop or phone to
check that pet again. It can finish a matching level-up popup or open Pets
and read both talent views. It spends no energy and never changes which
pet is equipped during the check. It leaves your existing game open. If
it starts a closed game, it uses **Save & Exit** after a successful save.
You can also use **Scan collection**. The launcher keeps up to three
game-only images locally in
`%LOCALAPPDATA%\W101 Bot Launcher\pet-level-up` for troubleshooting.
Use **Save & Exit** on Home to restore the energy set and its pet before
closing Wizard101.

The route uses the paths drawn on the English Pavilion map. Obstacles or
an obscured marker can interrupt it. If it stops, try starting on the open
path near Grumpy Gobblers. The latest movement log is in
`%LOCALAPPDATA%\W101 Bot Launcher\pet-train-latest.jsonl`.

The [shared navigator](src/navigation/README.md) handles movement inside one
area. The [Pet Pavilion definition](src/navigation/pavilion.py) supplies the
map and separate arrival checks for Grumpy Gobblers, the Dance Game and the
Hatchmaking Kiosk.

### Find a kiosk partner

In **Pets → Guide**, check the named parent and select **Find Partner**.
This first route searches Sparkling Elf for a saved Fire build or a project
with a matching previous Sparkling Elf donor. The parent must be Adult or
older and already have the goal body. A search is optional even when the
Guide still recommends training. Leave the keyboard and mouse free. **F8** stops it.

Start in the Pet Pavilion with chat closed, the Pavilion map open, or the
Hatchmaking or Browse Pets menu open. If you’re already comparing pets, go
back to Browse Pets first. The worker verifies the interaction prompt before
pressing **X**, browses Exclusive Pets by type, and requires **In Pet Tome? No**
for Sparkling Elf. If a catalog page stays unchanged, it rechecks the arrow and
retries up to twice. It uses the left panel to select the parent and checks its
name, body, displayed stats and talents before paging through donors on the right.

The Guide shows up to three distinct matches for the selected goal. The search
checks up to 200 listing positions, including the first. It can stop early at
five matching talents with max base stats and full combined coverage including
the planned jewel, or when the forward arrow is unavailable. Identical listings
count toward the limit even if they look like the first pet again. Unreadable
listings are excluded from the ranking. The bot returns to the most recent
occurrence of the best match and verifies the pair, even for a **Skip** verdict.
**Find Partner automatically spends 45,000 gold on a perfect match.** It requires
a **Good hatch** verdict, five matches, max base stats and full combined coverage.
It verifies the final pair and price, clicks **Hatch** once, then checks the
Hatchmaking question, gold amount and both pets before clicking **Yes** once.
If the **Exclusive Pet Alert** follows, the bot rechecks the warning, pair and
price before clicking the second **Yes** once. The warning means the egg cannot
give you the exclusive pet type. A different price or unclear prompt stops the
run. A partial match stays on screen.

After submission, Find Partner waits for the egg creation notice. It saves the
name, egg type, parents and natural hatch time to `pet-eggs.json` before
closing the notice and kiosk and opening the Backpack. On the 3440 × 1440 layout
the bot selects Backpack → Pets and checks the visible names. It retries
unclear gray egg names at twice the size. If the egg is missing, it searches
the other pages using the page counter and arrows. It verifies the selected
name and green egg button. **Hatch Egg Now costs up to 24,000
additional gold.** The bot checks the question, currency and fee before
clicking Yes once. It stops for ambiguous names, unexpected prompts or higher fees.

A saved egg replaces Find Partner in its project. **Hatch egg** on desktop or
phone resumes from the open game without paying for another kiosk pairing.
If a confirmation is already open, the bot cancels it to check the hidden name.
After a payment attempt or an expired timer, **Check pet** only scans.
If verification fails, leave the game open and use Check pet or Scan collection.

The bot reads both talent views before saving the baby. The Guide links the
child to the recorded pair, keeps the parent as backup, and recommends training
a suitable child toward Epic. Training can span several ages in one batch.
The search leaves Wizard101 open.
The latest log is in `%LOCALAPPDATA%\W101 Bot Launcher\pet-kiosk-latest.jsonl`.

### Scan a pet collection

**Pets → Collection → Auto-update** is on by default in the desktop launcher.
With Wizard101 focused, open **Pets** with **I** or the book and pause on the
English Talents page for about two seconds. Use the arrows normally. The
launcher checks for a stable page, adds new pets and refreshes compatible
training progress, including the Home energy estimate. It sends no input and
doesn't listen to keys or clicks. It skips Derby, unreadable XP and pages you
flip through quickly, and pauses during a bot run or manual scan.

While Auto-update is on, a small click-through notice in
the game shows when a pet is being checked, added or updated. An unchanged
pet gets a brief confirmation. Leave both **Talents** panels visible on the
kiosk comparison screen to see the best match across saved goals. The
verdict stays until you change the pair, leave the screen or switch apps.
The notice needs the same Windows capture exclusion support as the run widget.

The comparison checks for the goal body on either side, looks at visible
talents (including a planned jewel talent) and checks projected bonuses
using the higher normalized caps from the pair. A good match means the
donor adds something and the pair shows at least five distinct goal talents
with no visible off-goal talents. Body return and hidden talents are still
uncertain. The passive comparison notice never adds the donor, records a
hatch or spends gold. Only **Find Partner** can submit a kiosk hatch.

The regular view shows the socket. Full Talent View shows the ten ordered
slots. Auto-update reads whichever view you choose, keeping the last known
jewel when hidden. After a new talent appears in regular view, open Full
Talent View to verify its slot. Use **Scan collection** to check both views
and visit every pet automatically.

Enter the world with one Wizard101 character, outside combat, with chat closed.
In the launcher select **Pets → Collection → Scan collection** and leave the
keyboard and mouse free. After activating the game, the scanner waits for the
pointer to stay still for 0.2 seconds (up to 4 seconds), then checks for Pets.
If the book is closed and the spellbook icon is visible, it presses **I** once.
If Derby is selected, it switches to Talents. Either the regular or full
English Talents view works. The scanner reads the visible view first, switches
at most once per pet, then advances directly from that view. When the first
pet returns, it restores the starting view if needed. **F8** stops the scan.
If the pointer shifts briefly, the scanner waits for it to settle inside
Wizard101 and checks the panel again. It never repeats a sent click. It can
recover once per page and up to three times per scan. Sustained movement,
mouse buttons, focus loss, unreadable pets or a stuck arrow can stop it.
Verified pets from a partial run are retained. Unreadable
XP alone does not stop the scan. The launcher keeps the last known XP for the
same age or shows “XP unavailable” and logs which readings were missed.
The in-game widget shows the current step, elapsed time and verified count.
If Windows cannot hide it from game captures, only the final notice appears.
The result stays in Collection until the next scan or launcher restart.
The most recent scan log is `%LOCALAPPDATA%\W101 Bot Launcher\pet-scan-latest.jsonl`.
The scanner only clicks Talents, the talent-view toggle and next-pet arrow. It never
hatches, trains, equips, deletes or spends resources.

Scanning requires Tesseract with English data. Full Talent View shows all ten
slots in order. Hidden slots show rarity only. A jewel shown as a sixth
talent in the regular view is recorded separately from natural talents.
The scanner reads Full Talent View for every pet. It can stay there if the
socket is visibly locked or a saved socket has a matching name, body, age,
XP, five trained stats, five caps, learned talents and all ten ordered slots.
Otherwise it checks the socket in regular view. If you change a jewel without
changing those fields, start the scan on that pet in regular view to refresh
its socket. Review the readings before making a hatch decision.

The collection lives in `%LOCALAPPDATA%\W101 Bot Launcher\pet-collection.json`.
Live launcher scans save a small portrait crop in the adjacent `pet-portraits`
folder. Full screenshots are never saved. Pets missing from later scans stay
in the collection. Name and body locate a candidate across this PC. Compatible
training progress updates that entry. A conflicting reading leaves the saved
pet and portrait intact and is flagged in the scan log. Other verified pets
can still be saved. Give pets of the same body distinct names because the
book doesn't show a unique ID.

### Choose a parent

**Collection** shows pets with the selected goal's body first, then sorts by
the most matching natural talents and fewest off-goal talents. A naturally
learned talent counts even if you planned to socket it. A matching jewel
can break a tie but never adds a natural talent dot. The gallery checks for
known stat shortfalls and compares open slots when all tied pets have usable
full scans. Green dots match the goal, red falls outside it and gray is
unrevealed. Hover for rank and counts, or select a portrait for full details.

**Guide** compares the active goal with visible natural talents and projected
bonuses at full training. It shows one next step. Select a pet in **Collection** and
choose **View guide** for an individual comparison. Open **Collection** again
to clear that selection. The planned jewel can manifest naturally. In that
case the remaining talent becomes the suggested jewel at Mega. An equipped
jewel never counts as a natural talent. The guide favors
eligible parents whose caps can reach the goal bonuses. Equal
results share a rank. When every tied pet has a comparable ten-slot scan,
the guide checks how many missing goal talents could fit at the same time.
It favors fewer conflicts, with equal possibilities still tied. Until then,
a complete scan only affects the display order within a tie.

The slot check uses rarity and relative display order from the community
[Project O table](https://finalbastion.com/w101-pet-talent-calculator/).
It tests distinct slots and the known talents around them. Only a subset of
talents has order data. Unsupported missing talents or inconsistent scans
disable the comparison. A possible slot never counts as a confirmed talent.

### Family tree

**Pets → Family tree** shows the selected goal's hatches. Pick an offspring
from the dropdown, then select a portrait to see the stat caps and talent
pool. **View hatch** follows a parent back another generation. The offspring
uses its current scan when available. Parent data stays as it was when
recorded. A kiosk portrait can appear on multiple branches without adding
the kiosk pet to Collection.

After hatching in the game, scan the collection and choose **Record hatch**.
Check the suggested parents, choose the offspring and date, and optionally
enter the gold cost. For a kiosk parent, reuse a saved entry or enter its name
and body. Saving records a relationship locally. It never clicks Hatch or
spends gold. A scan alone cannot confirm the parents.

Hatches are kept in `%LOCALAPPDATA%\W101 Bot Launcher\pet-family.json`,
separately from scans. The goal name identifies a project. Owned pets are
matched by name and body across rescans. Use distinct pet names for each body.

### Plan the next hatch

**Pets → Guide** recalculates from the selected goal and the last saved scans.
The Guide considers recorded family members and pets of the desired body
whose revealed natural talents all match, even without a recorded hatch.
Unlinked babies with no revealed talent stay outside an existing project.
Goals without records use the whole collection. The guide never infers
parentage from a match. Rescan after manual training. The guide cannot see unscanned
changes or tell which pets have moved out of the book.

* Start with two Adults of the goal body whose caps can reach the goal bonuses
  and whose revealed talents all match. With one good parent, the guide can
  suggest a kiosk search or training a new pet to Adult.
* A recorded kiosk parent with five distinct matching natural talents and a
  prior hatch that kept the goal body lets you protect just one verified pet
  at your highest successful stage. The guide protects the parent with the
  fewest known talent pool conflicts, then favors a confirmed pool and higher
  base caps. Ties favor the longer recorded family line within this goal.
  With two matching Epics, keep the stronger parent at Epic and train the
  other toward Mega if its pool permits. With one Epic, train a promising
  younger pet or hatch the Epic with the kiosk parent to rebuild. Among
  trainees the guide considers possible slots matching revealed donor talents.
  These are clues only. Check the donor's availability and the game's body
  warnings before a new hatch.
* An Ancient or Epic scanned in Full Talent View can be a trainee with a
  hidden socket if the visible caps look sufficient and a verified backup
  is available. Check regular view to confirm the socket. An unknown socket
  cannot qualify a pet as the protected parent or confirm a finished build.
* Otherwise, keep a pair available while training another pet. The guide
  prefers more advanced parents, then complementary talents, compatible hidden
  slots and good caps. It labels unconfirmed talents. When both pools can be
  checked, a pair must have room for the missing talents across the two pools.
  A pet with an unwanted talent can help start a line but never counts as a
  protected backup.
* With an Ancient and two Adults, for example, the guide can recommend training
  one Adult to Ancient while keeping the other Adult and the Ancient as backups.
  If that pet learns an unwanted talent, stop training and rescan. The guide
  excludes it from the backup pair and looks for another candidate or hatch.
* Repeat for Epic and Mega. Five matching natural talents complete the
  breeding goal. Check the availability and requirements of the remaining jewel.

Select a backup to inspect it. **View guide** explains its role and **Collection
plan** returns to the overall recommendation. These are resource-saving
heuristics. The app does not predict inheritance, hatch pets
or spend snacks automatically.

For a read-only comparison, run `python -m tools.pet_scan "kiosk.png"` in the
project environment with Tesseract installed. Use a local screenshot with the
whole kiosk panel and Talents selected. The prototype reports readable panels
separately and compares them with saved goals. Check the displayed numbers
against the pet menu before treating them as base caps. The comparison counts
only manifested talents and keeps the planned jewel separate. It cannot reveal
hidden talents or predict inheritance. It does not control the game or save scans.

## Run trivia

1. Click the gear to save your Wizard101 account.
2. Click **Run Trivia**. The bot starts immediately with automatic sign-in. Keep the trivia tab in front and let the bot control the mouse and keyboard.
3. The bot checks the form and clicks **Log in**. Only a detected CAPTCHA prompts you. Solve it in Chrome and keep the tab in front. When the check clears, the bot activates the second **Log in** button once if needed. If sign-in already succeeded, it skips that button.

The compact top-right panel shows the current question, completed quizzes
in this session and elapsed time. It passes clicks through to Chrome. Press
**F8** to stop. If Chrome is behind another window during startup, bring
the trivia tab forward within two minutes. The full launcher returns for
manual confirmation and at the end of the run. The session count advances
when a reward is confirmed.
On the last question the reward run looks for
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

Before entering credentials, Trivia checks for Chrome's **Restore pages?**
prompt after an unclean shutdown. It closes that prompt with its native X
only after verifying the original browser, the trivia page, the crash message
and both controls. This dismisses the offer to restore your previous tabs.
If you want to recover them, choose **Restore** before starting Trivia.
An unrecognized prompt gets no clicks. If Chrome loses focus during the
username check, return to the original trivia window within two minutes.

During automatic startup, Trivia can close one **Adblock Plus** update tab
at `https://adblockplus.org/whats-new` using that tab's native Close button.
It checks the original Trivia tab and address before resuming. If the update
interrupted typing, the bot checks the original fields again before starting
entry over. If both fields were complete, it rechecks the Login button.
After submission it only verifies the session. Other tabs stay open.

If Chrome doesn't focus the username field, the bot checks the form and
both fields again in the original window and document. If needed, it clicks
the verified username field once and waits for keyboard focus. This recovery
is available only before typing starts.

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
**Run Trivia** stays available beside the estimated reset countdown.
Click it to run early and try claiming any rewards the site offers.
The first confirmed reward starts a fresh batch. Until then, the prior
batch and its timer stay intact. The launcher does not start trivia on its own.

**Total run time** adds the time spent running trivia across attempts for
the same account and batch. It includes sign-in and time waiting for you
during a run. It pauses between attempts and stays visible beside the
completed batch until reset. A batch starts with its first confirmed quiz,
including the time spent reaching it. For older runs, the launcher can
recover durations from `bot_tracking/trivia_execution.json` when both
the quiz name and confirmation time match.

Trivia reads questions and choices through Windows UI Automation in Chrome.
After each submission it looks for the current quiz document again. As
soon as the matching answer and its checkbox appear, the bot moves to
the checkbox and verifies the match again before clicking. It checks for
**Next Question** or **Get My Results** every 25 ms between scans. The
pointer moves on the first scan with an enabled question button and a
unique, correct selection. The reader checks the visible checkbox labels
without assuming a fixed answer count. On reopening a quiz, the bot can reuse an already
checked answer that matches the database. The bot verifies the selection
and the button under the pointer again before clicking. These quiz moves
take half the usual glide time. Activity shows the time to find the
answer and the remaining wait after clicking. Only confirmed rewards
advance the saved batch. Blue marks the active question and quiz in the
widget and launcher. Questions turn green after submission. The quiz
stays blue until its reward is confirmed.

After saving each confirmed quiz, the bot checks the reward page for the
number of quizzes still eligible for Crowns. At zero it stops and closes
the original trivia tab if Chrome is still in front and the tab and quiz
address are verified. Other tabs stay open. If the trivia tab is the last
one in its window, closing it also closes that window.

[KingsIsle](https://kingsisleblog.com/2020/06/03/freekigames-trivia-quizzes-location-change/)
describes a daily limit of 10 quizzes, with each quiz eligible once per day.
A [Wizard101 administrator](https://www.wizard101.com/forum/halstons-laboratory/trivia-8ad6a416473e3efb01477d4105256ed6)
estimated about 22 hours. Rewards have been observed earlier, so the
launcher uses a [player-reported 20-hour estimate](https://www.reddit.com/r/Wizard101/comments/19a6goj/)
for each quiz in a partial batch and counts from the last confirmation
for a full batch. The site determines actual eligibility. You can still
run early.

Progress lives in `%LOCALAPPDATA%\W101 Bot Launcher\trivia.sqlite3`.
It contains a hash of the account name, quiz and attempt identifiers,
UTC timestamps and elapsed seconds.
The launcher clears expired entries when it checks progress, including
after a restart. The countdown only reflects automatic runs on this PC.
Manual sign-in does not establish which saved account to update.

## Manage the shared Wizard101 account

Trivia, Gardening and Questing share one username and password for automatic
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
stays disabled during automation.
The latest run is also saved in `logs/launcher-latest.jsonl`. This report
uses predefined descriptions and excludes raw browser text, credentials,
clipboard content and exception messages. The separate daily Python log
has more detail and may contain local paths. Review it before sharing.

## Other bots

**Gardening** checks whether Wizard101 is open. Click **Launch Gardening**
to start the game, reuse the sign-in window or continue in the current game.
At character selection it uses the selected wizard. In an open game it
waits for the spellbook before navigating to the garden. If multiple game
clients are running, leave only the one you want open.

Normal Gardening visits continue from the Elder check through harvest and
replanting in one run. This applies to **Launch Gardening**, **Play All**
and scheduled visits. Auto-run controls when visits start. The bot checks
Backpack space and confirms the live Elder prompt before collecting around
the plot. An elapsed growth timer alone cannot trigger a harvest.

If harvesting stops midway, run Gardening again. The launcher checks the
last seven days of activity for an unfinished Elder harvest. It compares
the live house item count with the recovered seed stack twice. If those
counts agree, the bot checks Backpack space for the remaining plants and
walks the perimeter from the front, even if the front row is clear. It
presses X only on confirmed Elder prompts. With all seeds recovered, it
skips the walk and checks the bed for replanting. Recovery pauses if the
counts disagree or the Backpack needs clearing.

If replanting pauses before the soil click, use **Launch Gardening** or
**Play All** again on the same wizard. The bot rechecks the plot, seeds
and energy. It waits for two matching views of the bed before placing the
center seed. If it cannot verify alignment, it saves a game screenshot
when possible and stops without clicking the soil. If the center seed is
already planted, recovery checks the remaining stack and the sprout
before using **Plant All**. It does not retry a recorded Plant All cast.

For the 69-plant setup, the bot returns to the bed and checks for bare soil,
155 house items, room for 69 more, exactly 69 Couch Potato seeds and at
least 138 energy. It plants the center seed and verifies 156 house items
and 68 seeds left. It then checks the sprout, remaining energy and quantity
before confirming **Plant All** once. After two readings of 224 house items,
it scans a new Seedling to restart the growth timer. A verified empty growth
bar counts as 0%. If only the stage is readable, the launcher saves it
without a countdown. A missed scan preserves the previous reading. Check
the plot before retrying if a planting result was unclear.

### Quick Sell

Open **Settings → Quick Sell → Edit keep list**. Check the seeds you want
to keep in your Backpack, then choose **Save list**. Search by name or
choose **Kept only** to review your choices. Back discards edits. **Restore
defaults** selects Evil Magma Peas, Pink Dandelion and Couch Potatoes again.
Save to apply the reset.

Quick Sell only handles seeds. Couch Potatoes and unrecognized items stay
protected. The preview and manual Elder sale use the same list, saved under
`%LOCALAPPDATA%\W101 Bot Launcher\gardening\quick-sell.json`. If it cannot
be read, review and save the list before retrying. Editing this list does
not enable sales or change Auto-run. Only a manual Gardening launch can
sell surplus seeds. After a verified sale it continues only if there is
enough space and the bot can confirm it is back at the plot.

### Manual planting checks

Leave `manual_elder_mode` set to `null` in `config/garden_config.yaml` for
the full cycle. For diagnostics, `preview` walks the route, `harvest_only`
stops after collecting, `inspect` checks the empty bed, `plant_one` places
only the center seed and `plant_all` resumes from one planted seed. These
overrides apply only to manual visits. Check `empty_house_items` with the
bed empty if you change decorations.

During Gardening and Questing, a compact in-game panel shows the current
step and elapsed time. Clicks pass through to the application behind it.
Use **F8** to stop. The full launcher returns when the run ends. The widget
shows the result for six seconds, or ten seconds for warnings and failures.
Activity keeps the result and any available explanation. On Windows
the panel requests exclusion from screen captures and stays hidden if
Windows cannot confirm it. Exclusive fullscreen games may cover the panel.
The bot leaves the game's display mode and resolution alone.

The bots share curved pointer motion for clicks and hovers. Each approach
varies the bend and eases into the exact target. Distance sets the usual
travel time, up to 0.30 seconds. Garden spell aiming keeps its slower,
shallower motion. Keep the target window in front and the mouse still while a
bot is moving. A change of focus or unexpected pointer movement interrupts
the approach before the click.

When Wizard101 is closed, Gardening and Questing use the official launcher.
If `Wizard101.exe` starts `WizardLauncher.exe`, the bot verifies that the
new executable is in the same installation under `PatchClient\BankA` or
`PatchClient\BankB` and has a valid KingsIsle signature before sending
sign-in input. Windows PowerShell performs this local signature check.
After sign-in, the bot allows up to 15 minutes for updates and checks for
the enabled Play button every half second plus image processing time.
It searches inside the verified launcher window and clicks as soon as
Play is ready. The worker logs a progress message each minute during long
updates. For the fastest start, use an already connected game session.

On a fresh launch, keep the game in front. The bot taps Space about twice
a second to skip the KingsIsle logo and Wizard101 title screen. It stops
when it sees character selection or the in-game spellbook, and stops the
run if the game loses focus during the skip. After 30 seconds it only
taps on a recognized title screen. The bot log records the time from
launcher Play to character selection and how many taps it sent.

### Preview an Elder harvest from a screenshot

From the garden stopping point, take a full game screenshot with the plot visible. Run
`python -m tools.preview_harvest --image "garden.png" --output "preview.png"`
with a new output filename. Add `--plot-crop` for a saved garden diagnostic
that omits the game controls.

Gold outlines the estimated soil. Green boxes mark groups of cyan pixels
that could be Elder plants. A pink circle marks the harvest icon if visible.
Check the groups against plant tooltips. A missing icon or box cannot confirm
that the garden is empty. This experiment uses saved images only and leaves
the live harvest routine, garden history and schedule alone.

### Check Couch Potatoes

After the spellbook appears, the bot watches for the Crown Shop and checks
again if the housing menu is missing. It verifies the shop title and red X
before holding the mouse button briefly and releasing it. If the shop stays
open, the bot verifies the X again and tries Escape once. It sends a second
Escape only if it confirms the Options menu opened. If the housing menu is
already visible underneath, the bot continues without toggling it again.

When starting at Red Barn Farm, the bot uses the outside starting point to
line up its route to the garden. It clicks House Start and Outside as soon
as each button is detected. On the 3440×1440 primary display it searches
the right side of the game for these prompts. Once the spellbook appears it allows another
1.5 seconds for the teleport animation. Both manual and scheduled visits
then follow `go_to_garden` in [garden_config.yaml](config/garden_config.yaml).
With the default `garden_navigation: timed`, the bot follows the listed keys
and waits in seconds without looking for a portal. The last forward hold
ends before the stationary wait so the wizard stops moving while the farm
loads. Adjust the walk for your mount and plot layout.
If `align_to_saved_deck` is enabled and a local stop calibration exists,
the bot then checks both sides of the deck and makes small corrections.
It stops if it can't verify the landing. Without a calibration it uses
only the timed route. Set `align_to_saved_deck: false` to ignore a saved stop.
For a farm with a blue portal and a calibrated deck, the
[optional visual route](tools/garden_probe.md) is available with
`garden_navigation: visual`.
It checks plant status right at the plot without another trip to the house.
Keep Wizard101 in front and leave the mouse still during the run.

Before care, manual and scheduled runs check the bed even when the general
care icon is missing. The bot watches three views of the bed before it
hovers over three spots to read Couch Potatoes tooltips. Multiple music
notes in at least two views can trigger Flute Ensemble. Multiple fly
matches in at least two views must also change position to trigger Gusty
Winds. Activity shows the visual evidence and the resulting spell plan.

A tooltip reporting music or pests also qualifies the corresponding spell.
A clear plant never cancels evidence from another spot. Downpour requires
an explicit Water reading. Each spell runs at most once per visit, and the
bot never assumes an unreadable field means a spell is needed. Hidden or
isolated pests can still escape detection. The dashboard describes the
single plant sampled at the end of the visit.
**Debug tools → Full cycle** still previews the entire configured plan.

Each care spell gets a fresh bed measurement and a stable targeting circle.
The stroke from a spell icon to the bed takes up to 1.6 seconds. If the
circle stays far off center or cannot be measured, the pointer makes one
short, slower sweep back to the center without clicking or reselecting.
If the same displaced circle persists through the sweep, live care and the
full mock cycle close and reopen Gardening and retry that spell. If it sticks
again, they can make one round trip per run. End takes the wizard to the
common area. After confirming arrival, the bot waits 30 seconds and checks
for an active Home button before pressing Home. It checks for the housing
controls, repeats the configured walk, and finds the plot again. A missing
bed, unclear preview, or unconfirmed cast does not trigger travel.
The live bot waits for two consistent, covered previews and clicks once when
the visible edges look covered. If mature Couch Potatoes hide the soil, the
bot looks for a single group of blue couches and orange heads, then checks
for exposed soil against the wooden deck on both sides and at the front.
The gold outline in this case estimates the bed under the plants.
Raised soil can hide the rear of the circle.
After each live cast the bot stays still for eight seconds, then requires
at least two seconds of steady game updates with the targeting circle gone.
After Downpour, visible rain streaks restart that two-second check. F8 stays
active throughout. A frozen scene cannot pass. The bot stops if it cannot
confirm recovery within 65 seconds of the cast. Mock previews skip this wait.
Between spells it keeps Gardening open and rechecks the bed. If the game
closed the toolbar, the bot opens it again. An uncertain aim stops care
without a fixed-coordinate retry. Press **G**
if targeting remains active and check the garden before retrying.

Normal visits also check for a regular **Mature** Couch Potatoes harvest
after successful care. On the calibrated 3440×1440 farm, the bot closes
Gardening and checks the front of the plot. It presses **X** only after
two matches of the plant name, brown portrait and Harvest prompt. A healthy
Mature tooltip, a ready Mature tooltip or a confirmed front harvest starts
an eight-stop clockwise loop around the center items. This lets a retry
reach the back even when the front plants are on cooldown. The mounted
route uses turn and forward times in `garden_actions.mature_perimeter` in
`config/garden_config.yaml`. After each forward move the bot checks for a
change in the view on either side and stops if it appears stuck. This check
cannot verify exact position. The bot returns via House Start for
the final scan. Activity counts X presses, which cannot confirm the number
of plants collected. The sweep stops at 80 presses or 90 seconds. Regular
harvesting never replants. Set `garden_actions.mature_harvest` to `false`
to skip it. Mock cycles never perform this sweep.

For the status scan the bot looks for a visible seedling, tries the planting and legacy spell positions
from `config/garden_config.yaml`, then searches nearby. It checks each hover
twice and looks for the tooltip anywhere in the game window. Only the
recognized plant details can update the dashboard.

At the end of a gardening visit or review, the bot presses **G** if the
Gardening menu is open and checks that it closed before proceeding.
If a dialog blocks it or the game loses focus, the bot skips quitting.
Manual visits leave Wizard101 open. With **Auto-run** enabled, you can
turn on **Quit after auto-run**. It defaults to off. Only a scheduled visit
that opened Wizard101 from a closed state can quit that same client.
It requires a successful visit and a fresh, healthy scan saved with the next
check available. Failures, pauses, missed scans and existing games or patchers
leave Wizard101 open. Keep the game in front until
the run finishes. The bot verifies **Quit** and **Exit** and never forces
the game closed.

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
The first Mature scan starts a single 24-hour timer for needs, pests and
regular harvests. Earlier rescans keep that deadline. If the estimated Elder
check comes first, the launcher skips the extra visit. After a healthy scan
at or beyond the 24-hour mark, the next visit is the estimated Elder check.
This follows a [player-reported workaround](https://www.reddit.com/r/Wizard101/comments/1mswlk5/)
for plots that stall after reaching Mature. Only stage checks include a 30-minute cushion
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
Auto-run leaves the game open by default. A disconnected client or a sign-in prompt
that needs your input can prevent the next run.

Daily diagnostic reports live under
`%LOCALAPPDATA%\W101 Bot Launcher\gardening\YYYY-MM-DD.jsonl`.
They record the schedule, hourly timer checks, blocked starts, run IDs,
step timings, recognized errors, scan counters, plant data and outcomes.
They exclude raw process output, credentials, screenshots and raw OCR.
The existing worker log under `logs/` is separate.
For a failed bed, camera or preview check, the worker can also keep the
latest game plot crops for that check under
`%LOCALAPPDATA%\W101 Bot Launcher\gardening\probes\last-care`.
These local images can show character names and are separate from **Copy details**.

The reader uses local Tesseract with English data and the garden reference
images. It saves only the last 12 structured readings for this Windows user
in the selected profile's `garden.json`. The first wizard uses
`%LOCALAPPDATA%\W101 Bot Launcher` and additional wizards use its `wizards` subfolders. The scanner stores no screenshots or raw OCR text.
To test an image offline without saving it, run
`python -m tools.scan_garden --image "path-to-screenshot.png"`.

### Local failure screenshots

If a launcher game task fails, the launcher tries to save the focused Wizard101
client before showing the error. Check the profile's `failures` folder for the
three latest PNGs per task. Filenames include the UTC time and a short event code.
When available, the matching JSON file records cursor coordinates immediately
before and after capture. Each pair is [x, y] in desktop pixels and relative to
the image's top left, with an indicator for whether the pointer was inside.
The game view can include names and chat. This local history does not upload
anything. It skips manual stops, Trivia, the sign-in launcher, and unavailable or
unfocused clients. The first wizard uses `%LOCALAPPDATA%\W101 Bot Launcher`
and other profiles use the corresponding subfolder under `wizards`.

### Questing

Open **Questing** directly from the desktop sidebar, the phone’s bottom tabs or the Overview row.
The page reads the visible Quest Helper line while the game has focus. It keeps
that text for up to 30 seconds when you switch to the launcher. Return to the
game with the helper visible to refresh it.

For manual testing, turn on **Patrol Overlay** on the desktop Questing page.
Return to the game (Shift+Tab from the in-game launcher) and move normally.
This click-through view only reads the screen. It needs no tracked quest and
never steers, clicks or starts a bot. Use 3440 × 1440 at normal interface scale.

**Orange ground** marks the estimated patrol area to avoid. A sighting shades
the nearby stretch of connected road, path or grass under the mob, including
the gaps between patrols on that surface. Walls and changes of terrain limit
the shading. The preview prefers a clear detour but can still suggest crossing
when there is no better route. A predicted imminent pull takes priority.

After at least three consistent sightings of a moving patrol, its area can
stay marked for up to 18 seconds even if the mob leaves view. The local map
follows the camera and resets on loss of tracking or game focus, on a radius
change, or when you turn the overlay off. No map is saved to disk.

Distance labels measure modeled pull radii. **1.0×** is the estimated edge,
**2.0×** is twice that distance. Gold turns orange below 1.5× and red at or
inside 1.0×. **Preview radius** defaults to 75% of the original estimate.
It adjusts distance labels and live collision predictions. Terrain determines
the orange area's size. These settings never change automatic Questing.

The banner shows what the preview would do. With a readable quest arrow it
uses that bearing and nearby paths. Otherwise it previews walking forward.
The projected line is green for clear, amber for a close pass or patrol territory and ends in red
at a predicted pull. Dashes keep it visible behind your wizard. A distant
crossing warns without stopping the next clear step. **Check ground** means
there is no confirmed open stride. Short gold arrows show a patrol's estimated
next second of motion after repeated observations. Crowds, camera turns and
occlusion can hide patrols or shift estimates. These are uncalibrated predictions.
The overlay pauses when the game loses focus. Use **Hide Patrol Overlay**,
leave the Questing page or start a task to turn it off.

Choose **Navigate to Quest Destination** for a tracked **Talk To** objective on
the selected non-owner wizard. Navigation checks the Character book twice before
moving and stops at the matching prompt. It can open the book itself. A different
detected wizard blocks the run.

Both buttons use the live learned movement model (`assets/navigation/hud_live.npz`)
for **Talk To** objectives. The model uses the Quest Helper arrow, recent movement,
terrain and patrol observations. The status panel identifies the live ML model.
For a movement-only demo, use **Navigate to Quest Destination**. It verifies
the matching prompt, closes the last gap until the arrow disappears and stops
without pressing **X**. If the helper briefly disappears during a prompt change,
movement pauses for up to two seconds while the same objective is verified.

Choose **Start Questing** for normal quest progress
including interactions. If the launcher needs to identify the wizard for full
Questing, open the Character book with **C** first.
Play All skips Questing. Use the English game at 3440 × 1440 with the original interface scale.

After reaching a **Talk To** target, full Questing checks the objective and
speaker again before pressing **X**. It can also resume from an open conversation. It presses **Space** once
per recognized dialogue page, including a standard Accept button. After dialogue, arrival or a
zone change it waits for Quest Helper, confirms the objective on two frames and keeps going.
There is no quest count or overall time limit. Press **F8** to stop.

Before following the arrow, Questing checks Realms once per run. It shuffles
the pages and chooses a random available **Perfect** row on the first page
with a match. It checks the highlighted row and travel button, waits out
any switch cooldown before selecting, and verifies the destination twice
before moving. An unreadable list or failed switch stops the run. Perfect
is a population category. Other players and active duels can still be present.

If the helper is missing at startup, the bot checks the journal for a unique starred quest or a
lone Quest Finder card and can enable the helper. A visible objective takes priority, including a
tracked side quest. Movement stops if the arrow is lost, progress stalls or the game loses focus.
The bot waits up to one minute for the next step.

**Experimental solo PvE** looks up the complete creature name and zone in the
installed enemy guide when the helper shows a defeat objective. An updated guide
can add an eligible encounter without a code change or restart. Questing accepts
singular and common plural names and disambiguates wiki titles such as
`(Creature)` and `(Spell)`. A missing, ambiguous or completed objective cannot
start a fight.
Start outside battle with the objective visible. Questing can close an open Character
or Spell Deck page. Before approaching each fight it checks the active wizard, current
HP and mana, school damage, resist and accuracy, then reads the Starter Deck and hovers
active wand cards. The supported layout has 14 trained slots with Frost Beetle copies
and the eight starter wand cards. Crossed-out items stay disabled.

The combat planner checks opening draw and knockout odds, damage ranges,
fizzle chances and possible enemy hits in the background.
The model samples 1,500 duels per turn order with shuffled draws, refills, pip and mana
costs, misses and direct attacks. It also tests strong immediate attacks and,
when applicable, saving pips for a stronger spell. Every tested win rate must
reach 99% before moving. Unreadable
tooltips on recognized icons use catalog estimates. The model omits criticals, power pip
bonuses, cheats and other special effects.

The **Enemy guide** ships with a versioned [offline catalog](assets/enemy-wiki.json).
New installations can search it and plan fights without downloading anything.
The importer extracts structured facts and revision IDs from public creature and
spell infoboxes by [Wizard101 Wiki contributors](https://wizard101.fandom.com/wiki/Category:Creatures)
([CC BY-SA](https://www.fandom.com/licensing)). From the repository root, use

- `python -m tools.enemy_wiki --show "Lost Soul"` to inspect the active entry.
- `python -m tools.enemy_wiki --refresh` to refresh the local copy in
  `%LOCALAPPDATA%\W101 Bot Launcher\enemy-wiki.json`. This leaves the checkout unchanged.
- `python -m tools.enemy_wiki --refresh-baseline` to fetch the public data into
  `assets/enemy-wiki.json` for review and commit. This leaves local imports and
  per-wizard combat history untouched.

The launcher and quest bot use the newest valid import by its embedded UTC
timestamp. The repository wins ties. An absent or invalid local file falls
back to the bundled snapshot. No personal fight history is included.

The planner checks whether the guide has enough data to simulate a solo fight.
It reads the listed spells' school, cost, accuracy and damage range. It can
fill missing fields from known starter spells. It estimates evenly spaced damage
rolls and treats a listed natural hit as an all-pip attack at 100% accuracy.
The historical wiki can be outdated. Corrections in
[src/encounter_corrections.json](src/encounter_corrections.json) apply only to
a specific wiki page, revision and location. The live HUD must still agree on
the name and maximum HP before the bot plays a card.

If an entry has some usable attacks and some missing or unsupported effects,
Questing records a **partial estimate** with the omissions and stops before
tuning the deck or walking to the enemy. Missing HP, no usable hits, bosses,
listed minions and special mechanics block automatic engagement. Enemy armor,
resistances, cheats and unlisted abilities may be absent from the source.

The enemy hand is hidden. Questing starts with the listed direct hits and a
lower initial weight for a natural hit. The first confirmed turn of a fight
records the opening pip count, even on a one-shot victory. Future simulations
sample past openings plus one baseline one-pip observation. Stress checks use
the highest observed opening. Estimates of attack choice are conditional on an
affordable direct hit. The simulation can also save pips for a stronger attack.

Questing compares verified HP before and after a round, including a final check on
return to the street. It matches damage against affordable rolls after resistance,
splits ambiguous matches and keeps unexplained hits separate. Unchanged HP gives
no evidence of a pass or fizzle. Counts persist locally in `enemy-history.sqlite3`
by wizard, enemy, zone, maximum HP, pip count and opening versus later rounds.
More observations shift future estimates, with less weight for different contexts
and a correction for accuracy. Simulated fights never train the model.

Questing compares subsets of active item attacks and can temporarily turn some off
when the opening knockout chance improves by at least one percentage point and
neither simulated win rate falls. It keeps a full opening hand, leaves trained cards
and Heartbeat alone, and checks each toggle before and after clicking. It restores
its changes on the next objective. **F8** stops input immediately. After an interruption,
restart Questing on the same wizard to resume or restore from the saved toggle record.
If the layout or wizard changed, check the item row before continuing.

For other objectives, Questing can use the optional depth model to follow ground
boundaries and checks for a clear route back to the side after combat.
It can turn in place to reacquire the boundary. Open crossings require
multiple clear views. If an edge or crossing cannot be verified, movement
stops. This is experimental. A bank can be an obstacle within the map,
and moving or hidden enemies can still pull the wizard into a duel.
Without the depth model, those objectives retain the older paving and colour
reader. Learned Talk To navigation runs independently of the depth model.

In combat it requires a single matching enemy. It reads the hand and pips again
each round and confirms the
target highlight before clicking. Leave the mouse still. Other defeat objectives,
multiple enemies, unfamiliar decks and unclear targets stop the run. Healing,
bosses and general deck construction are outside this first combat model.

When game startup requires sign-in, keep the Wizard101 launcher in front.
For the side-by-side form the bot checks a remembered username against
your saved account using local OCR. A match skips username entry. If
the name differs or is unreadable, the bot clears it and verifies the
empty field before entering the saved name. It never logs the username
or saves the crop. While waiting for Play, switching away pauses input
until the same launcher window returns to the foreground. The 15-minute
timeout still applies. Game login supports printable ASCII characters. If the
form cannot be verified, sign in yourself and launch Gardening again.

The launcher saves the theme in `data/launcher.json`.
Advanced bot settings are in [config](config/README.md).

## Setup and command line

For an existing installation, run the launcher requirements and React build
steps below once. For a fresh setup install Python, Chrome and Node.js with
npm, then run these commands from PowerShell in the repository.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install pyautogui pyperclip pillow opencv-python numpy pytesseract psutil pyyaml python-dotenv colorama
.\venv\Scripts\python.exe -m pip install -r requirements-launcher.txt
.\venv\Scripts\python.exe -m pip install -r requirements-trivia-auth.txt
Push-Location desktop
npm.cmd ci
npm.cmd run build
Pop-Location
.\venv\Scripts\python.exe launcher.py
```

The build produces both desktop and phone bundles. During UI development,
run `npm.cmd run watch` in `desktop` for the launcher and `npm.cmd run phone`
after mobile changes. Use Ctrl+R after the bundle updates.
Normal launches do not require Node.js. If the bundle
or Qt WebEngine is missing, the native launcher remains available. You can
also start it explicitly with `.\venv\Scripts\python.exe launcher.py --native`.
For an offscreen React smoke test, run `.\venv\Scripts\python.exe -m tools.preview_desktop`.
Add `--hover` to check pointer feedback and capture hover previews without moving
the desktop cursor. Use `--theme Light` to check the light theme.
This uses a fake worker and schedule, sample run history and local pet data.
Previews go into `%TEMP%\w101-preview`.

The trivia requirements add the Windows accessibility adapter.
For game workflows, check the launcher path in `config/config.yaml` or set
`WIZARD101_LAUNCHER_PATH`. Save your account using the gear.
OCR features also use the Tesseract executable.

Windows command-line starts for Questing, Gardening, Trivia and Start W101 go
through the desktop launcher. A start returns when the launcher accepts the
job. The launcher opens if needed and rejects overlapping starts. Reopening
it during a game run raises the activity widget without taking game focus.
Use F8 to stop. Farming, core-only and manual-login modes run separately
and require the launcher to be closed.

With one open 3440 x 1440 client, use these examples individually.

~~~powershell
.\venv\Scripts\python.exe -m tools.wizard status
.\venv\Scripts\python.exe -m tools.wizard create Ice Adam Ice Blade --style A
.\venv\Scripts\python.exe -m tools.wizard quest ice-adamiceblade --steps 4
.\venv\Scripts\python.exe -m tools.wizard navigate ice-adamiceblade --learned
~~~

Use `navigate` with a tracked talk objective for a single movement-only run.
The launcher verifies the active non-owner wizard via the character book.
Use `--learned` to match the launcher buttons. This permits forward, turns
and brief backward steps with a four-minute limit per leg. Press **F8** to stop.
The movement-only worker never initiates dialogue, switches realms or fights.

Omitting `--learned` selects the older depth trial. For that trial, install
the optional vision runtime and checksum-verified depth model once.

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-navigation.txt
.\venv\Scripts\python.exe -m tools.quest_depth
```

The older trial follows terrain boundaries with
depth and locally sampled ground appearance. A crossing needs a visible
landing and repeated clear observations without detected enemies. Forward
motion continues while the route stays clear and the distance decreases.
Only two matching readings of the target's talk prompt count as arrival. A blocked path,
loss of the tracked objective, a stall or the two-minute deadline fails
the run. The optional `--stall-limit` sets the consecutive non-progress
budget on a detour (default 8). Logs include distances and steering samples.
The test stops at the prompt or on a scene change. It does not talk,
turn in quests, switch realms or play a battle. A moving enemy can still pull
the wizard into a duel, which needs manual attention.

Creation previews by default. Add `--submit` to press Done once after verifying
the name. For a new level 1 wizard at character selection, add `--enter-new`
to Questing to select the matching non-owner profile, enter and skip the
tutorial. Otherwise start with the matching profile selected in the world.
The step limit counts objective handoffs, including transitions and dialogue.
The local command channel has no deletion command.

For direct trivia startup, double-click **run_trivia_bot.bat** or run
`.\venv\Scripts\python.exe main.py --type trivia --custom-only`. Add
`--manual-login` to skip automatic sign-in. For the offline tests, run
`.\venv\Scripts\python.exe -m unittest discover tests/offline`.

### Preview without starting a bot

Run `.\venv\Scripts\python.exe -m tools.preview_launcher` to render the launcher,
settings, progress, countdown and activity panels in both themes to `%TEMP%\w101-preview`.
The command uses synthetic data and hidden Qt widgets. It does not read your
saved account, control the desktop or launch a bot. Optional arguments include
`--bot Home` for the dashboard and Trivia history, `--bot Gardening`,
`--theme Light` and `--output PATH`.
