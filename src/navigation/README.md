# Walking to a destination

For offline steering experiments, see the [seeded 3D simulator](../../tools/nav_sim/README.md).

Use `src.navigation` for travel within a single Wizard101 map. The caller
starts the worker, owns cancellation and decides what to do after arrival.
The navigator returns when it sees the destination's arrival indicator. It
raises `RuntimeError` if it loses the game, cannot verify the map, runs out
of recovery options or cannot confirm arrival. It never presses X.

## Experimental learned movement

The launcher CLI can run the learned controller on a verified non-owner wizard
with a tracked talk objective. Use the 3440×1440 HUD and a launcher running
the updated code. The following command **moves the wizard**.

```powershell
venv/Scripts/python.exe -m tools.wizard navigate ice-adamiceblade --learned
```

The learned trial uses W, A and D and can briefly retreat with S.
It continues past unrelated prompts, checks the talk target twice
and never presses X. The usual identity, interruption and
idle-on-failure guards apply. The learned trial has no scripted route fallback.

Both **Navigate to quest destination** and the **Start Questing** travel
step for a tracked Talk To objective use this same controller. Only full
questing rechecks the speaker and objective and then starts dialogue.
Other objective types keep their own handlers.

The experimental journey controller uses `contact_zoom.xml.gz` for
multi-scale body localization. The original controller keeps using
`contact.xml.gz`. Train the new detector with
`python -m tools.train_patrol bodies.json --generic` on local reviewed
crops. The split is by encounter. Its estimated body bottom is a proxy
for distance, and an occluded or overlapping label can still mislead it.

Publish the tested weights at `assets/navigation/hud_live.npz`. Each new
navigator reads this file once. Running routes keep their loaded weights.
The launcher logs the first ten hex digits of SHA-256 over the little-endian
float32 weights. A change to the planner code alone does not change that ID.

The first 33 weights include costs for reversing, moving away from the objective,
and approaching patrols, including recently observed ones outside the
camera. The planner estimates boundaries from supported obstacle contacts
and scores nearby visible ground separately from collision risk. A paved
path has neutral cost. Forecasting a sustained movement helps distinguish
passing a patrol at constant separation from closing in on one.
The same checkpoint includes a neural network that scores the chance
of hitting a wall with each forward input, plus a learned cost for that
prediction. It uses the current obstacle votes even if the local map
has drifted. Two additional weights tune the cost of releasing W and
how strongly uncertain wall predictions affect the score. This charges
a stop once, while separate costs still apply for time spent waiting.
Four more learned weights use recent time off W, the magnitude of
alternating turns, changes in turn direction and estimated progress while
hesitating. These features observe executed inputs. There is no minimum
hold time, and the planner can still stop when movement looks dangerous.
The [patrol street experiments](../../tools/nav_sim/README.md#patrol-streets)
compare the same geometry with and without visible markings. Use
`python -m tools.replay_policy --stops assets/navigation/hud_live.npz run.zip`
to compare decisions with wall predictions or patrol tracks removed.

Travel still depends on key timing, so the planner can overestimate
movement when the wizard is stuck.

These are estimates. The planner can miss enemies, misjudge walls or get
pulled into a fight. For training and comparisons see
[the live simulator](../../tools/nav_sim/README.md#boundary-and-patrol-training).
Earlier checkpoints remain available for offline comparisons.

The base policy scores 12 actions with three possible continuations each. At each
observation it chooses the highest predicted return among eligible actions.
Inputs describe relative goal direction, terrain along each trajectory and
predicted separation from moving enemies. Training samples new goals,
obstructions, patrol velocities and sensor noise. Each 2.4-second rollout earns
progress toward its goal or a penalty for contact. No map names, waypoints,
absolute positions or scripted routes enter the network.

An optional offline experiment freezes the rollout network and fits a small
linear correction to its scores. It uses the previous executed turn, early
progress away from the goal, alignment, forward motion and predicted
clearance. The search compares whole routes on matched scenes and rewards
arrivals while penalizing encounters, collisions, immediate turn reversals,
movement away from the goal and elapsed time. Live trials do not use
this correction. The stall guard compares
median distances over successive windows with the best window so far.

This is a local controller. It has no long-term map for detours. It relies on
the HUD arrow, rank-label proposals, terrain classifiers, ground projection,
estimated pull distances and short-term tracking. A second forest estimates
the visible lower edge beneath each rank using contrast relative to the sides
and floor. Low-confidence or clipped crops retain a geometric range estimate.
An imminent collision mask excludes forward actions over the first 0.6 seconds.
An enemy with no visible rank can go undetected.

### Offline checks

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
venv/Scripts/python.exe -m tools.train_policy --output candidate.npz
venv/Scripts/python.exe -m tools.tune_policy --output tuned.npz
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 63000
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 63000 --residual tuned.npz
venv/Scripts/python.exe -m tools.replay_policy path/to/arrival.zip
venv/Scripts/python.exe -m tools.replay_policy path/to/arrival.zip --residual tuned.npz
venv/Scripts/python.exe -m tools.train_patrol path/to/bodies.json --generic --output candidate.xml.gz
venv/Scripts/python.exe -m tools.train_patrol path/to/bodies.json --generic --hold-out pirate
```

Training commands can write candidates outside the shipped assets.
Tuning starts from the shipped network with the correction reset to zero.
Evaluation and replay load the shipped models. Use `--residual` to score a
candidate alongside them. Replay restores the preceding turn from recorded
key timestamps. The simulator supplies noisy visible class masks and
estimates contact positions from them.
It skips the real rank and body detectors. Replay uses the saved goal bearing
and actual camera motion because trial archives mask the HUD. Replay cannot
show where different actions would have taken the wizard.

On seeds 41000–41099 per layout with 0.035 noise, the base model gave these results.

| Layout | Controller | Arrived | Patrol encounter | Wall collision | Timed out |
| --- | --- | ---: | ---: | ---: | ---: |
| Crossings | Direct goal | 31 | 33 | 36 | 0 |
| Crossings | Learned | 48 | 7 | 2 | 43 |
| District | Direct goal | 3 | 71 | 26 | 0 |
| District | Learned | 79 | 4 | 10 | 7 |

On 400 matched trials (100 seeds starting at 63000 and 86200 per layout),
the default tuning experiment reduced consecutive opposite turn commands
from 3,219 to 828. Arrivals changed from 263 to 262 and patrol encounters
rose from 27 to 37. The extra encounters ruled out using this candidate in
the game. A reversal here means two adjacent decisions with opposite
nonzero turns. A wait or straight step breaks the pair.

The local body manifest maps a 240×520 crop filename to
`[split, species, lower_edge_y]`. Use `train` or `test`, keep encounters
together, and use `hidden` with row zero for invisible bodies. The shipped
forest used 216 visible and 44 hidden training crops. On separate reviewed
crops, 84/100 visible estimates were accepted within 24 pixels and 2/7 hidden
crops were falsely accepted. In development checks that excluded each species
from training in turn, 27/38 fairies, 30/40 pirates and 16/22 Lost Souls
were within 24 pixels. These checks informed feature selection. They measure
localization after finding a label. To measure generalization, reserve entirely
new areas and encounters before collecting training examples or tuning.

## Temporal navigation experiment (offline only)

Use `--temporal` with the evaluator or saved-camera replay. The launcher and
the live `--learned` trial still use their existing controllers.

- A motion network estimates each patrol's future center and uncertainty
  from up to eight timestamped sightings. Association uses prediction error
  and uncertainty to match each observation at most once. A track survives
  up to 2.4 seconds without a new sighting.
- A rolling local grid remembers blocked terrain for up to six seconds.
  A separate trail stores up to 24 positions for up to 12 seconds. Revisits
  affect predicted returns and never prohibit backtracking.
- A second network scores 180 trajectories over 4.5 seconds. Inputs include
  relative progress, turn history, blocked terrain, predicted separation,
  forecast uncertainty and revisits. Only the first control is selected
  before the next observation. Projection, association, motion primitives,
  training rewards and the 0.6-second emergency collision veto are engineered.
  The learned values rank the remaining options. There are no scripted
  detours, map or species identifiers, absolute coordinates or waypoint lists.

Training generates noisy motion histories and randomized scenes independently
of the simulator. Labels come from simulated progress, contact, near misses,
repeated visits and control changes. No recorded directions or game footage
train these two networks. The pre-existing vision models are unchanged.
Training used CPU PyTorch 2.8.0 and NumPy 1.26. Inference uses NumPy.

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
python -m tools.train_temporal --seed 501
venv/Scripts/python.exe -m tools.evaluate_motion --seed 249000
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 380000 --layouts crossings district slalom
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 380000 --layouts crossings district slalom --temporal
venv/Scripts/python.exe -m tools.replay_policy path/to/interrupted.zip --temporal --trace
```

The training command replaces `assets/navigation/temporal.npz`. Supply
`--output candidate.npz` to keep the shipped weights. Replay prints proposed
controls and track IDs on the original sequence. It cannot simulate what
would have happened after a different turn. The route benchmark uses exact
ego motion and noisy simulated class masks. It cannot establish performance
on unseen game maps or measure real camera drift.

The final training pass used 393,216 histories and 1,179,648 candidate
trajectories from 24,576 scenes. The following runs used fresh seeds
380000–380099 per layout, after model selection on other seeds. Each pair
uses the same start, goal, geometry and patrols. The three layout families
were examined during development. Slalom adds alternating opaque barriers
and diagonal patrols. None of the layout generators supply training data.

| Layout | Controller | Arrived | Encounter | Collision | Timed out |
| --- | --- | ---: | ---: | ---: | ---: |
| Crossings | Base | 48 | 9 | 4 | 39 |
| Crossings | Temporal | 79 | 11 | 2 | 8 |
| District | Base | 70 | 6 | 10 | 14 |
| District | Temporal | 64 | 7 | 6 | 23 |
| Slalom | Base | 20 | 39 | 3 | 38 |
| Slalom | Temporal | 24 | 18 | 12 | 46 |

Immediate turn reversals fell from 2,403 to 1,367. Forward steps facing
more than 90 degrees away from the goal rose from 112 to 249. Fewer turns
alone do not imply better routes. The encounter reduction came from slalom,
where wall collisions and timeouts rose. District arrivals regressed.
Keep the experiment offline pending broader validation.

On 4,096 synthetic elliptical patrols with timing gaps and position noise
(seed 249000), mean position error at 0.9 seconds was 0.376 walking units
versus 0.400 for a four-view linear fit and 0.523 for the last sighting.
At 0.3 seconds the linear fit was better (0.167 versus 0.192). These
measurements use known identities, so they exclude detection and matching
errors.

## Learned rollout controller

`--rollout` selects an experimental controller in the evaluator and archive
replay. This is a hybrid
model-based policy. A neural network forecasts patrol positions and uncertainty.
Monotonic regression estimates contact cost from forecast separation,
uncertainty and wall distance. The same learned return model ranks 1,080
candidate trajectories at each observation, using 12 initial controls and
90 continuations per control. The policy sees no absolute position, seed,
layout label, patrol identity from the simulator, or prewritten route.

The motion primitives, camera projection, history association, local grid,
reward definition, and emergency collision mask are engineered. Bellman
backups over the learned wall costs estimate progress around obstructions.
The planner estimates range by triangulating relative bearings across the
odometry history. Only the simulator supplies exact ego motion. Archived
camera replay estimates travel from the images and uses the target as its
heading reference, so it cannot reproduce the simulator's range precision.
Replay can check detection and tracking, but cannot score different actions.

Training first fits per-step risk and a linear return on 393,216 sampled
rollouts. Two rounds of cross-entropy search optimize the coefficients using
whole simulated episodes. The first uses 720 trials on 72 procedural worlds.
The second uses 1,400 trials on 140 denser worlds. Ten policies see each
world, with new seeds in each generation. The fitting tool constructs its
own worlds. Evaluation geometry stays out of training. An independent
forecast network then trains on 524,288 histories with observation gaps,
perspective noise and direction changes. The chosen history lifetime is
3.3 seconds. An extra crowded-world search regressed on validation before
the association change (117/150 arrivals compared with 129/150), so the
shipped coefficients come from the second round.

To reproduce the weights, use a clean checkout. These commands overwrite
the two experimental assets. Training uses CPU PyTorch 2.8 and NumPy.
The route fitter reads the preceding rollout checkpoint at startup. Each
command is a fresh process. Inference requires no PyTorch.

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
python -m tools.train_rollout
venv/Scripts/python.exe -m tools.fit_routes --output assets/navigation/rollout.npz
venv/Scripts/python.exe -m tools.fit_routes --dense --runs 28 --rounds 5 --seed 610000 --output assets/navigation/rollout.npz
python -m tools.train_coverage --output assets/navigation/coverage.npz
```

To compare the frozen models, use the same camera seeds and noise for each.

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 931000 --layouts crossings district slalom gallery --temporal
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 931000 --layouts crossings district slalom gallery --rollout
venv/Scripts/python.exe -m tools.evaluate_motion --seed 931000 --rollout
venv/Scripts/python.exe -m tools.replay_policy path/to/interrupted.zip --rollout --trace
```

Development used seeds 157200–157239 and model selection used 733300–733349
on crossings, district and slalom. The first benchmark on 890000–890099
included the previously unseen gallery. It rotates the travel axis and places
looping patrols around two islands. That candidate reached 341/400 goals,
including 100/100 in gallery but only 54/100 in slalom. A recorded encounter
then exposed identity switches after a noisy depth reading. The final version
uses the previous network for association and the new network for future
positions. It reached 128/150 validation goals. We retained the original
learned risk scales after alternative calibrations regressed on validation.
The comparison below uses fresh seeds 931000–931099 on all four layouts.
The synthetic sensor provides noisy visible class masks. These results do
not measure transfer to new Wizard101 maps or the accuracy of in-game mob detection.

| Layout | Model | Arrived | Encounter | Collision | Timeout |
| --- | --- | ---: | ---: | ---: | ---: |
| Crossings | Temporal | 78 | 10 | 3 | 9 |
| Crossings | Rollout | 87 | 9 | 1 | 3 |
| District | Temporal | 64 | 7 | 7 | 22 |
| District | Rollout | 93 | 2 | 4 | 1 |
| Slalom | Temporal | 23 | 14 | 13 | 50 |
| Slalom | Rollout | 53 | 12 | 15 | 20 |
| Gallery | Temporal | 76 | 19 | 5 | 0 |
| Gallery | Rollout | 93 | 2 | 2 | 3 |

Total immediate turn reversals dropped from 1,498 to 327. Steps facing
away from the target rose from 218 to 2,309, including 1,399 in slalom.
Those steps include necessary detours as well as backtracking. The slalom
wall collisions and timeouts remain a limitation.

A follow-up experiment trained eight candidates per generation on 72 new
worlds with offset openings, variable spacing, reverse travel and patrols.
This was motivated by the slalom failure. The resulting candidate reached
120/150 validation goals and was discarded. The shipped weights and test
results above are unchanged. To repeat this comparison independently, use
a temporary checkpoint.

```powershell
venv/Scripts/python.exe -m tools.train_detours --output candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --runs 50 --seed 733300 --layouts crossings district slalom --checkpoint candidate.npz
```

At twice the nominal sensor noise (`--noise .07 --seed 979000 --runs 50`
per layout), the selected policy reached 41 crossings, 45 district goals,
22 slalom goals and 49 gallery goals. The higher-noise run used different
worlds, so it is a stress test. It cannot isolate the effect of noise.

## Time-dependent planner (offline only)

`--horizon` runs in the simulator and saved-camera replay.
Horizon reuses Rollout's learned motion
forecast, association model and contact costs. Cross-entropy search fits
eight shared parameters for wall and patrol risk scales and exponents,
turning, waiting, turn reversal and revisits. Eight candidates see the
same 24 worlds per generation. Four generations use 96 distinct randomized
worlds (72 with variable openings, 24 with scattered obstacles) with
sensor noise from .015 to .065. Training uses arrival, failure type, time,
backtracking and turn reversals. It never calls the evaluation layouts.

This is a hybrid controller. Camera geometry, the action library, value
iteration, objective and emergency collision mask are engineered. Only
visible wall bases supported by floor evidence enter the rolling grid.
Unseen space leaves prior observations intact. The planner scores 1,500
possible five-step trajectories and estimates their continuation cost
using a sequence of forecast risk maps up to 4.5 seconds ahead. Each
decision uses local observations, motion history and relative bearing.
There are no area IDs, scripted turns, waypoint lists or route-specific
weights. The simulator provides exact ego motion and noisy semantic
observations. In-game perception and motion estimates can be worse.

To reproduce with the existing rollout and coverage weights, run

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
venv/Scripts/python.exe -m tools.train_horizon --output candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --seed 2380000 --runs 150 --layouts crossings district slalom gallery --rollout
venv/Scripts/python.exe -m tools.evaluate_policy --seed 2380000 --runs 150 --layouts crossings district slalom gallery --horizon candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --seed 2380150 --runs 450 --layouts slalom --horizon
venv/Scripts/python.exe -m tools.evaluate_policy --seed 2742000 --runs 150 --layouts slalom --noise .07 --horizon
venv/Scripts/python.exe -m tools.replay_policy path/to/interrupted.zip --horizon --trace
```

Development included slalom batches starting at 171100, 171150, 171300
and 177600. The layout was familiar during development. The following
150 seeds per layout were reserved for comparison after fitting.

| Layout | Rollout arrivals | Horizon arrivals | Horizon encounters | Horizon collisions | Horizon timeouts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Crossings | 130 | 132 | 18 | 0 | 0 |
| District | 139 | 148 | 2 | 0 | 0 |
| Staggered walls (slalom) | 92 | 140 | 10 | 0 | 0 |
| Gallery | 143 | 139 | 9 | 2 | 0 |

On those 150 slalom routes, Rollout had 31 timeouts and 11 collisions.
With Horizon, steps facing away from the goal fell from 2,003 to 260,
but immediate turn reversals rose from 216 to 411. Repeating Horizon
with unfiltered wall faces yielded 39 arrivals and 89 timeouts. Repeating
with the initial cost parameters and filtered faces yielded 136 arrivals.
These comparisons suggest the wall representation explains much of the
improvement. The new policy still encounters more patrols in crossings
and gallery than Rollout (18 versus 13 and 9 versus 3).

Including another 450 slalom seeds, the fixed checkpoint finished 555/600
(92.5%, Wilson 95% interval 90.1–94.3%) with 43 encounters, two collisions
and no timeouts. The interval describes sampling from this generator.
A separate stress test with different seeds at twice the usual noise
finished 129/150 with 21 encounters. Saved-camera replay can compare
commands on recorded frames only. It cannot validate a changed route.

## HUD controller

The experimental movement-only command selects the terrain-aware version
below with `--learned`. For offline evaluation or replay select `--hud`.
Use `--hud assets/navigation/hud.npz` in the evaluator to run the original
HUD checkpoint. Both versions call the same
`HudPlanner.observe` method with terrain votes, a floor camera, local
patrol detections, arrow bearing, previous turn, estimated travel and
newly completed distance samples. The policy receives no world coordinates,
absolute yaw, exact displacement, map name, seed or scripted route.

Each asynchronous distance read carries its original exposure time.
The pose estimator compares that reading to its historical range prediction
and uses the displacement since exposure to estimate current range. It
accounts for the bearing change due to translation when estimating camera
rotation. Four recent readings provide the signed progress rate. The
on-foot scale assumes about ten quest units and 1.4 camera baselines
per second. Old recordings only store the latest displayed distance, so
replay approximates its timing. New learned trials log the reading
consumed by each decision.

The controller uses Horizon's motion network, contact models, kinematic
paths and time-dependent search. Cross-entropy training updates the
original eight parameters plus four more for range change, its interaction
with recent progress, forecast uncertainty and patrol separation. HUD
ranks all actions by their learned costs. The older binary collision
mask could forbid walking away from an approaching patrol. It remains in
the older models. Launcher checks for interruptions, missing arrows,
combat, stalls and the talk prompt still apply.

Each generation compares eight candidates in 40 fresh worlds. Four
generations use 120 random corridors and 40 worlds with other obstacles,
including dense scenes. The training generator and held-out generators
are separate. All four test layout families were known during development.
The simulator approximates detector output from visible semantic pixels.
It adds missed observations, uncertain stride and range scale, noisy
integer bearings, and delayed distance readings. It does not run the
game's real RGB detection, optical flow, OCR or launcher timing. A fixed
0.3-second simulator tick and 140-tick cap also differ from a live trial.

To reproduce from the shipped Horizon, Rollout and motion weights, run

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
venv/Scripts/python.exe -m tools.train_horizon --hud --runs 40 --rounds 4 --seed 3710000 --workers 7 --output candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --runs 300 --seed 4750000 --layouts crossings district slalom gallery --hud candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --runs 100 --seed 4850000 --noise .07 --layouts crossings district slalom gallery --hud candidate.npz
venv/Scripts/python.exe -m tools.replay_policy path/to/interrupted.zip --hud --trace
```

After development on seeds starting at 345000, the original HUD model was
tested on 300 new seeds per layout with noise .035. A separate batch
used 100 different seeds per layout at .07. The two batches differ in
both seed and noise, so they cannot isolate the effect of noise.

| Layout | Arrivals | Patrol encounters | Wall collisions | Timeouts | Higher-noise arrivals |
| --- | ---: | ---: | ---: | ---: | ---: |
| Crossings | 295/300 | 5 | 0 | 0 | 98/100 |
| District | 299/300 | 1 | 0 | 0 | 98/100 |
| Staggered walls | 297/300 | 3 | 0 | 0 | 97/100 |
| Gallery | 298/300 | 2 | 0 | 0 | 100/100 |

The higher-noise batch had six patrol encounters and one district wall
collision. Real-camera replay still shows substantial disagreement with
the arrow. In a 53-frame archived stall, 15 proposed forward steps faced
more than 90 degrees away. Some may be detours. These are proposals on
the recorded trajectory and give no closed-loop success estimate in game.

### Learning a preference for sidewalks

The original HUD model only used terrain to identify obstructions. The
current model retains street and sidewalk classifier probabilities in a
rolling grid. Evidence expires after six seconds. The planner smooths the
probabilities over the character footprint and applies learned costs to
both the sampled movements and the longer-term route estimate. It can
cross a road, leave a blocked sidewalk or head toward a goal in the street.
No rule chooses left or right. The model also scores changes of direction
against recent turns, including turns separated by straight movement.

Training starts from `hud.npz` with equal terrain costs. It fits street
and sidewalk costs relative to grass, two existing turning costs and one
additional cost for reversing a recent turn. Eight candidates share a
batch of 24 new worlds in each of five rounds. The worlds include winding
avenues with random obstacles, patrol directions, starts and destinations,
plus narrow corridors with no sidewalk. The training objective rewards
arrival and favors less time in the street and fewer direction changes.
Only the scorer sees the ground truth under each step. The policy gets
the visible surface estimates. Unknown ground has neutral cost.

To train a separate candidate and compare with the original HUD checkpoint,
run the following commands.

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
venv/Scripts/python.exe -m tools.train_sidewalks --output candidate.npz
venv/Scripts/python.exe -m tools.train_sidewalks --compare district --runs 200 --seed 5610000 --output candidate.npz
venv/Scripts/python.exe -m tools.evaluate_policy --runs 200 --seed 5610000 --layouts crossings slalom gallery --hud candidate.npz
```

The first training objective favored grass on development routes starting
at seed 5330000. Giving sidewalk time more weight in the training objective
improved sidewalk use. The following comparison used 200 fresh district
seeds after fixing the weights. Ground shares count every 0.3-second tick,
including stationary turns. Immediate reversals count consecutive opposite
turns. Total switches also count changes separated by straight steps.

| District metric | Original HUD | With terrain |
| --- | ---: | ---: |
| Arrivals | 198/200 | 199/200 |
| Patrol encounters | 1 | 0 |
| Wall collisions | 1 | 1 |
| Time on street | 45.9% | 19.1% |
| Time on sidewalk | 35.1% | 69.2% |
| Immediate reversals | 449 | 304 |
| Total switches | 1,973 | 2,248 |
| Total ticks | 10,606 | 11,623 |

The same checkpoint reached 198/200 crossings, 195/200 staggered-wall
goals and 199/200 gallery goals on the other three layouts.
The terrain preference increased travel time and did not eliminate
zigzagging. The encounter counts are too small to infer a reliable change
in combat risk. Replaying the 62 recorded decisions from a failed live
trial still produced 11 forward proposals facing away from the arrow.

## Default movement to a tracked objective

Normal Questing with the model installed and the launcher command `navigate` use [Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small)
on the local CPU. See the root README for installation. The installer
pins the ONNX revision and verifies the weights in the local app cache.
No gameplay images are sent to the model provider.

At the supported 3440×1440 HUD scale, `ground.py` removes the HUD, fits a
ground plane in relative inverse depth and looks for persistent banks on
either side. It tests the ground on both sides of the avatar. The controller
tracks the near side and aims along its projected course. A distant edge
alone cannot start forward motion. The trace includes near and projected
offsets, visible patrols, clearance, far boundary and turn in degrees.

If a nearby side is converging into the corridor but is still outside
the normal tracking tolerance, a return toward that same side needs
four stable observations and an empty view. It lasts about 0.32 seconds
and requires confirmation of the same side after releasing forward.

A crossing decision requires a view toward the objective, a broad boundary
ahead, clear ground, no detected ranked enemies across the view and at
least four stable frames spanning 1.1 seconds. The controller rechecks
clearance and ranks during the crossing, limits time underway and checks
for a nearby side after stopping. A blocked crossing ends the trial.
This estimates visible geometry only. Flat open maps, steep slopes,
occluded enemies and off-camera patrols remain limitations. A boundary
can be scenery inside the map. It does not prove collision or aggro range.

On Unicorn Way talk objectives at 3440×1440, both Questing and Navigate
use the terrain model to track a continuous path. When shade makes the
lane uncertain, they check a brighter copy of the same frame and require
support beside both shoulders. Losing the lane releases forward before
up to two fresh checks. Nearby patrols can veto the advance.
Ordinary Questing retains its depth checks for crossings and sharp turns.

For these talk objectives, both commands also use a rolling local map
during uninterrupted walks. It tracks ground features between frames,
shifts terrain and patrol positions with measured travel, and discounts
old evidence. If travel cannot be measured, the bot drops the map or
brakes when a nearby patrol could have moved into the route. It starts
a fresh map after switching maneuvers.

On broad sheltered ground the controller compares 25 bearings up to
48 degrees either side of the camera. It favors progress toward the
marker, wide connected ground, consistent steering and clearance from
predicted patrols. Current obstacles and street crossings veto the route.
Gentle corrections keep forward held. A sharp turn needs a repeated
direction and a fresh check of terrain, depth and patrols before walking.
On a narrow path the lane supplies the centerline. The rolling estimate
can soften small corrections and checks patrols against both the current
heading and the planned step. A crossing still has its own landing checks.

Small uncertain patches surrounded by floor are repaired before applying
body clearance. Walls, unknown surfaces and explicit hazards retain their
veto. A missing lane fit on paving can be replaced only by a fresh clear
bearing, with continuous support on both shoulders and a depth check.
When the camera is still settling after a turn, a moderate reversal needs
one more observation. A close wall with an exposed verge can trigger a
single look along the verge before any further steps.

The blue overlay shows estimated connected ground near the wizard, including
grass and open street. It can use a recent observation on a similar bearing
to stabilize weak floor evidence. Current obstacles, banks, body clearance
and patrol estimates cut holes in the surface. Only the display can extend
a partial verge behind the robe or estimate a single name's height when
ranks overlap. When two or more recent stationary motion samples agree
on foot position, the display narrows the name-based uncertainty band.
Predicted tracks still exclude ground, and display refinements never
change braking.
A missing steering decision
doesn't clear the ground view. The desktop reveals new floor
over 160 ms and removes unsafe areas immediately. Unrefreshed estimates
fade and expire at 1.25 seconds. The display never authorizes movement.

### Movement-only trials

With the depth model installed, run `python -m tools.wizard navigate <profile>`
for the selected test wizard. The launcher verifies identity first. The
movement worker only permits W, A and D. After a terminal quest
failure, the worker may request idle with Ctrl+D after releasing its keys
and verifying the world view twice. Input stops and lost focus skip this.

Movement-only trials use `arrow.py` for ordinary travel. The quest arrow
provides the destination bearing. A forest in `patrol_body.py` estimates
the bottom of a visible Dark Fairy or Skeletal Pirate below its name.
Other enemies, clipped names and uncertain detections keep the geometry
and motion fallback. A second forest in `steering.py` scores headings
from the marker, path direction, ground texture classes and projected
separation from moving enemies. The marker has more influence on clear
ground. The controller checks running curves and braking independently
and can veto every turn. The trial records contacts without drawing
pull circles. The patrol territory overlay is independent of steering.

At the first stationary patrol encounter outside the final approach,
the trial looks about 48 degrees to either side and back before walking.
It checks two views per flank and retains confirmed off-camera tracks
for up to three seconds from the observation. On an attached sidewalk
the sweep centers on the current view. On open ground it centers on the
quest bearing. Starting or resuming near traffic needs two compatible
safe headings. A continuous running leg still checks each frame.

The following ground and crossing helpers also support specialized
maneuvers and older route modes.

The local random forest in `terrain.py` classifies texture, colour and
gradients as blocked, street, path or grass. `local_map.py` projects the
votes onto a quest-relative grid, accumulating observations at rest.
A* scores progress, exposure and landing width. When leaving a grass
island the planner compares direct routes to paths across the street.
A route needs a straight segment with enough clearance for the wizard.
Only narrow occlusions under the wizard can be filled from surrounding
evidence. A committed crossing measures travel from the launch point.

When the arrow points across a bend, a nearby path must continue along
one shoulder and curve toward the goal in three depth bands. The planner
checks depth clearance before allowing a short detour and checks patrols
while moving. Another detour needs fresh progress. On clear streets and grass,
the planner can steer toward the arrow across the connected ground
only without a fitted lane, an attached path shoulder or visible ranks.
The controller checks fresh terrain, the current heading and depth before
taking this shortcut. It can inspect a connected lateral path while
stationary, and looks back along a lane when starting with the goal behind.
Close camera views can mask matching sleeves on both sides as unknown.
Forest votes can be reused on the same read-only
trial capture. Each new capture gets its own classification.

The planner associates rank labels over time, estimates ground contact
from motion, and checks predicted separation at several walking speeds.
World labels include yellow, orange and red lettering. When a name
touches a rank, the reader checks for separate lines of glyphs and
keeps a merged group wide if it cannot separate the individual ranks.
The base exclusion radius is 1.03 camera-to-wizard ground distances,
plus uncertainty from label width, motion and observation age. It waits
for a stable gap with an extra 150 ms of travel at the fastest modeled
speed to allow for camera motion when starting. It checks depth before
committing and rechecks separation during travel. Optical flow estimates
progress and fresh terrain observations verify arrival. Lost translation
allows one retry toward a newly verified close path. A hazard stop has no
such retry. Ground estimates assume a level view. Zoom, hills, moving
scenery, overlapping labels and unseen patrols can still cause mistakes.

The controller can walk past another talk prompt if the tracked speaker
is visible. If a nearby NPC obscures the middle of the target name, a
unique pair of aligned fragments can guide a short approach. A centered
approach along the visible shoulder needs fresh depth clearance, a clear
lane and no ranked enemies. Floating names are steering hints only.
It verifies the exact talk prompt twice and exits without interacting.
Neither a distance reading nor the end of a walk counts as success.
The movement test allows two minutes plus 0.8 seconds for each starting
distance unit beyond 80, capped at five minutes. Local stall limits still apply.

A live trial records validated game views throughout the route.
It samples at most every 200 ms plus the source frame for each overlay
decision and the last valid view. After key release it replaces
`navigation/arrival.zip` or `navigation/interrupted.zip` in the wizard folder.
The archive contains 1720×720 JPEGs with the bottom HUD masked. In
`run.json`, `decisions` pairs a zero-based `views` index with the computed
route in 3440×1440 coordinates, patrols, goal and steering. A missing
`sent` means the sample wasn't published. `inputs` lists movement intervals
on the same monotonic clock. Names may be visible. Keep archives local.

To update the model, review captured views and label polygons manually.
See `assets/navigation/labels.json` for the nine training views and format.
Each key names an image relative to the manifest. Each class lists polygons
as alternating x and y values in 860×360 coordinates. The original user and
game captures stay local. To fit new data use
`python -m tools.train_terrain <manifest.json> --output <candidate.xml.gz>`.
Training balances all four classes. Promote a reviewed candidate by
replacing `assets/navigation/terrain.xml.gz` before starting a new worker.
There is no automatic retraining from completed or interrupted runs.

### Training the patrol and turn models

Use local manifests and keep whole encounters together when splitting
data. Keep the original archives before another trial overwrites them.
Review the intended direction independently of the bot's recorded
action. A failed approach can still contain good examples.

* `python -m tools.train_patrol crops.json --output bodies.xml.gz` takes
  entries like `{"7.png": ["train", "fairy", 176]}`. Crop 240×520 pixels
  from a 3440×1440 frame, centered horizontally at the detected label
  and starting at its top. Label the visible bottom in crop pixels.
  Classes are `fairy`, `pirate` and `hidden` (bottom 0). Use `test` for
  evaluation. The trainer reports raw vote thresholds before the live
  name-color and geometry checks.
* `python -m tools.train_steering turns.json --output turns.xml.gz` takes
  entries like `{"run.zip": ["train", {"12": -8, "30": 0}]}`. Each key
  inside the archive entry is a view index with a recorded camera and
  goal. Mark the preferred unobstructed heading in degrees, positive
  to the right. The trainer adds recorded tracks and six randomized
  crossings per view. Its utility score combines agreement with the
  reviewed direction and estimated separation under constant velocity.
  The trainer compares the forest alone and the weighted combination
  with the arrow against direct arrow travel. This omits hard collision
  checks and lane memory. It cannot measure live pull rates or completion.

Both tools resolve filenames relative to the manifest. After offline
checks, promote candidates to `assets/navigation/patrol-body.xml.gz`
and `assets/navigation/steering.xml.gz` for a new movement-only worker.

### Commons paving

The base forest often votes blocked on patterned cobblestones. A second
forest in `assets/navigation/paving.xml.gz` shares its 17 texture features.
It shifts a fraction of blocked votes to street only where a connected
patch of confident paving extends beside the wizard. Isolated matches,
the avatar and holes in the patch provide no extra floor evidence. Steering
and patrol checks still run on the resulting terrain.

To refit it, copy `assets/navigation/paving.json` to a local capture folder.
The initial set uses one 1720×720 Commons plaza review frame (`mosaic.jpg`)
and two 3440×1440 Unicorn Way views (`barricade.png` and `sidewalk.png`).
Label mosaic stones as `paving` and other surfaces as `other`. Unlabeled
pixels are ignored. Run
`python -m tools.train_terrain --paving <folder>/paving.json --output <candidate.xml.gz>`.
Check separate streets, walls and obstacles before promoting a candidate.
Repeated stationary views test consistency but count as one scene.

### Boundary tracking

The controller samples local material on each side of the wizard to
track bends against raised ground. It can keep forward held through
a turn on a clear, well-supported strip. If the bank ends close to a
visible talk target, the controller can approach on clear ground after
checking the nameplate, direction, motion and absence of ranks.
A partially obscured name is a steering hint only.

The same steering checks run before and during ordinary travel. A large
correction is done at rest before another observation. After combat the
camera can scan for an exit. Movement requires the crossing checks and
stops when the boundary is reached or confidence is lost. Approaching
a confirmed quest target remains separate from travel.

## Quest Helper travel without installed model

Questing uses `quest_route.Route` while walking to a moving objective.
It tracks which side the outer wall or grass is on, independently of the
current steering angle. The reader prefers paving underfoot. Where no
paving is visible, sustained contrast along a ground boundary provides a
weaker cue. A scenery edge alone cannot establish that the path is walkable.
At the original HUD scale the reader samples 26 rows between the horizon
and the wizard's feet. It fits a line to consistent curb and paving
boundaries. The projected center ahead steers through a bend while the
near center checks whether the wizard is still alongside the paving.
Steering uses a short median filter that clears after a turn. Patrol
clearance is rechecked on the current frame without that delay. A distant
patrol can overlap a continuous strip in projection. A close one blocks it.
When a patrol blocks movement, the log records recent observations as
(time, arrow angle, side, edges, patrols, requested turn). Each edge gives
the side, near offset, projected offset and continuity flag. Patrols give
the offset, label height and estimated ground row in pixels. The ground
row is a conservative image heuristic. It never clears a street crossing
or authorizes pursuit.

Short occlusions preserve direction. Losing the edge near a patrol stops
forward motion. Unobstructed travel without a visible edge can follow the
quest arrow.

The spawn marker is a search area. The bot looks around in place there.
A pursuit starts with an exact ranked name and a second observation of the
same lettering on a clear approach. `Pursuit` estimates lateral movement
between samples, resetting its estimate after a camera turn. A disappearing
label, a different nearby patrol, or a stale observation interrupts pursuit.
The combat reader verifies the opponent separately once a duel starts.

Run `python -m unittest tests.offline.test_quest_route tests.offline.test_quest_pve`
to exercise the route decisions and their integration with the quest loop.

## Use an existing destination

The [Pets worker](../../tools/pet_collection.py) uses this pattern in live mode.
Constructing `NavigationGame` activates the game window. Importing the module
doesn't send input.

```python
from src.navigation import NavigationGame, navigate
from src.navigation.pavilion import DANCE_GAME

def walk_to_dance(stopped, report, trace):
    game = NavigationGame(stopped.is_set, report=report)
    navigate(game, DANCE_GAME, report=report, trace=trace)
```

`report(message)` receives progress text. `trace(**step)` receives the area,
destination, arrow readings, movement, adjustments, route and blockage flag.
Speed estimates and failed directions belong to one run.

## Add a destination

1. Reuse the area's `MapReference`. For a new area, capture a map at the
   original UI scale with the same green arrow style. Choose at least two
   widely separated labels with dark lettering on pale backgrounds. A third
   label such as the area title helps distinguish similar maps.
2. Stand where the game's interaction prompt appears and open the map.
   Read the arrow center using `area.locate(frame).read(frame).point` after
   checking that both calls returned a result. Use this point rather than
   the printed location label. All coordinates are in the reference image.
3. Provide a read-only `arrived(frame)` function that recognizes the specific
   destination from a BGR frame. It runs before opening the map and again
   after closing it near the target. The [Dance Game](pavilion.py) checks
   both the title and the play instruction.
4. Create a `Destination` with the name, area, point and arrival function.
   Optionally provide a mapping of trail points to the next point toward
   the goal. Each chain must end at the goal. Direct movement and side
   detours work without trails.

For example, to prepare a new reference from a local OpenCV screenshot,
supply named label rectangles as `(left, top, width, height)` and use
`(left, top, right, bottom)` for the search region. Include a margin of at
least 28 reference units around possible arrow centers.

```python
from src.navigation import Destination, MapReference

area = MapReference.from_image(area_name, map_frame, label_rectangles, search_region)
destination = Destination(destination_name, area, standing_point, arrived)
```

The reference keeps only binary masks. To ship masks without the full frame,
save them with `numpy.savez_compressed(path, **area.masks)` and construct
`MapReference(area.name, path, area.anchors, area.region)` with a
`pathlib.Path` to the archive. The archive can also contain masks used by
the arrival function.

Run `python -m unittest tests.offline.test_pavilion` for offline checks.
The tests include a second map built from an image, delayed marker updates,
obstacle recovery and key release during interruption. Cross-area travel
and interactions after arrival are outside this module.
