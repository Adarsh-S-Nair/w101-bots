# Testing garden aim

## Guided launcher test

Open **Gardening → Debug tools**.
**Fast preview** uses smooth, curved strokes with travel time based on distance
(up to 1.6 seconds for aiming). Checks begin immediately on arrival and
run back-to-back until two readings agree or the lag timeout expires.
If the circle is missing from three checks or stuck far from the bed,
the pointer makes one short sweep back to the center without clicking.
After a correction it waits for the ring to move before confirming stability.
Turn it off to compare with the original five-second move.
Both speeds check for a stable ring and allow a correction. The
single-spell duration includes the approach, checks, correction and return
to the icon, excluding the time you spend selecting a spell.

### Full cycle

Leave **Full cycle** on and choose **Start mock cycle**. Leave the keyboard
and mouse free. The test opens or reuses Wizard101, signs in if needed,
enters the selected wizard, travels to Red Barn Farm, walks from the entrance
and opens Gardening. Like the normal bot it can equip Red Barn Farm. If
you're already playing, start where home travel is available.
From Ravenwood, the initial trip can open the backpack to select the farm.
The house marker alone cannot distinguish the farm from a dorm or another
house. If starting at a different property, leave it first. After the walk,
the mock opens Gardening and checks up to five frames for the bed. If the
view remains unclear, it stops in place without another home teleport.

The tool uses the bottom toolbar to select
Downpour, Flute Ensemble and Gusty Winds in the configured care order.
It finds the bed again for each preview and right-clicks over it to cancel.
When mature couches hide the soil, the detector starts with the side rims
and fits the front curve where soil meets the deck. It keeps the original
estimate if the curve lacks support on either side. The log records the
measured horizontal and vertical change in `front_rim_shift` for each frame.
When the couches hide part of the circle, the mock can track visible arcs
on both sides and confirm their disappearance over two consecutive frames.
The result still says **Coverage unknown**. This check cannot authorize a
live cast. A lingering or shifted circle stops the mock before another
selection. On a cancellation timeout, the latest crop is saved locally as
`after-cancel.png` for troubleshooting.
After confirming the ring disappeared, it keeps Gardening open and taps
A or D once for 8–12 ms to approximate the small shift after a live cast.
The exact shift depends on frame timing. It only reopens the toolbar if the game closed it.
If a displaced circle stays stuck through the pointer sweep, the full cycle
closes and reopens Gardening to retry that spell. A second failure can trigger
one trip through the common area and back per run. The mock log shows the
Home cooldown and return walk. The single-spell aim test never starts travel.
After the last cancellation it checks a plant tooltip and closes Gardening. Mock
results stay separate from live care history and the Auto-run schedule.
It skips casting, harvesting and planting, including for Elder plants.
Hold **F8** to stop. Cancel any remaining targeting yourself if interrupted.

**Gardening → Mock log** shows the latest mock attempt, even if it stopped before the
first preview. Select a step for details or use **Copy details** after the
worker exits. Starting another mock replaces the local `activity.jsonl`
in the last-cycle folder. **Last result** opens the most recent saved
previews, which can be from an earlier attempt if this one stopped early.
If all five bed checks fail, the worker saves the last plot crop locally
as `missed-bed.png` in that folder for offline diagnosis. The next mock
clears that crop when it reaches the garden. After navigating to a spell,
the worker checks for two matching views of the bed before selecting it.
If the view changes during targeting, it saves `before-selection.png` and
`changed-view.png` locally and stops. Press **G** if targeting is still active.

Use **Next spell** to see each measurement and **Show plot** to compare it
with the view before selection. The results show the turn key, requested
duration and measured change in the bed center. Total time includes startup,
travel, aiming and cancellation. Individual durations measure aiming through the final
ring check. **Last result** reads the most recent full or partial sequence
from `%LOCALAPPDATA%\W101 Bot Launcher\gardening\probes\last-cycle`.
The rehearsal cannot reproduce the load of a real cast. Leave Debug
tools to resume Auto-run.

### Single spell

Stand facing the whole bed with wooden planks visible on both sides.
Turn **Full cycle** off and choose **Start aim test**.

1. In the game, open Gardening with no spell selected. Move off the plants
   to dismiss tooltips. Tap **Left Shift** to locate the bed.
2. After the first beep, select Downpour yourself. Leave the pointer on its
   icon. Tap **Left Shift** again and let go of the mouse.
3. The tool moves the pointer, measures the blue ring, and may make
   one small horizontal correction. It returns the pointer to the starting
   position on success. Hold **F8** to stop. Never click the plot.
4. After the final beep or an interruption, cancel targeting yourself.
   Return to the launcher to compare **Show plot** and **Show preview**.
   Return to **Gardening** when finished so Auto-run can resume.

The cross marks the bed center. The gold outline estimates the bed and
green dashes trace the fitted ring only near visible arcs. Positive margins
indicate extra space in screen pixels. Negative margins suggest a shortfall.
The far margin estimates the smallest gap along the back half of the outline.
It requires a stable circle with visible evidence across the back arc.
Hidden edges stay unverified, even if all three previews cancel successfully.
These estimates cannot confirm individual plants were reached. They do not
modify live casting coordinates.

**Last result** reads the most recent annotated pair and measurements from
`%LOCALAPPDATA%\W101 Bot Launcher\gardening\probes\last-aim`.
The next completed test replaces them. The crops can include in-game names.

## Standalone diagnostics

Run either command from the project folder. Both use the cast point in
`config/garden_config.yaml`. Neither starts the bot, changes Auto-run, or
sends a click or keystroke.

## Compare aim without casting

Use this only when no bot is running or about to start. Stand in the
usual spot facing the plot. Keep other windows off the game.

```powershell
.\venv\Scripts\python.exe -m tools.garden_probe preview
```

1. Within 90 seconds, bring the game forward, open Gardening and select an
   area spell once. Leave the cursor on the spell icon. Tap **Left Shift**.
2. Keep your hands off the mouse. The tool moves the cursor to the target
   three times, then returns to the icon. Hold **F8** to stop early.
   The tool cannot block your own clicks or verify a spell is selected.
3. Cancel targeting in the game after the test, including if interrupted.
   The terminal prints the path to a sheet of 12 cropped images under
   `%LOCALAPPDATA%\W101 Bot Launcher\gardening\probes`. They stay there
   until you delete them.

Compare the highlighted plants and circle to the last image in the first
row. The cross marks the configured pointer destination. Each row shows
arrival, then about 0.5, 1.5 and 3 seconds later. The rows compare a
five-second approach, a one-second approach, and a one-second approach
with a small movement away and back. Discard results if the circle disappears,
the view changes or the reference aim is wrong. This tests ordinary aiming,
without the load of applying a real spell.

## Measure view shifts during a regular visit

```powershell
.\venv\Scripts\python.exe -m tools.garden_probe watch
```

Start this before a normal Gardening run. The observer waits up to 15 minutes
and prints estimates in the terminal. It uses the worker log to sample the
plot at the start of aiming and at the end of each post-cast wait. It saves
no images. **Ctrl+C** stops only the observer.

Positive pixel shifts are right and down. Compare shifts for the same spell
across visits. The reset numbers show how repeatable the starting view is.
`None` means the frames were identical or the matches were inconclusive.
The offsets describe the apparent movement of the plot on screen. They
cannot distinguish a camera turn from character movement, prove coverage,
or establish how soon after casting the client became responsive.
