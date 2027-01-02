# Navigation trials

Run from the repo root with the bot's Python environment. The simulator needs
NumPy and OpenCV. It neither starts the game nor sends input. Replays work
locally without a web server.

~~~powershell
venv/Scripts/python.exe -m tools.nav_sim --seed 1098 --runs 1 --mode both --replay logs/district.html
venv/Scripts/python.exe -m tools.nav_sim --seed 1000 --runs 500 --mode both --workers 5 --csv logs/trials.csv
~~~

Each mode runs the same consecutive map seeds. The replay covers the first
seed. Reuse the seed, layout and noise setting to inspect any failure. The
default noise setting of 0.035 drops patches of visible ground and occasional
patrol detections. It also sets the standard deviation of contact jitter in
camera-to-wizard distances. Zero disables those errors. Perspective,
occlusion and small calibration changes still apply.

## Layouts and video

The default district has a winding avenue, a cross street, a raised monument
on a green and a ring road. Groups follow closed routes at a steady speed
measured along the lane. Pairs share a lap time with staggered positions
and different lateral offsets. A separate patrol circles the plaza in the
opposite direction. The routes, spacing and encounter radii are estimates.
Use `--layout crossings` to reproduce the original two-road benchmarks.

An optional spectator camera renders a district run on Windows with
ModernGL, Pillow, an OpenGL 3.3 driver and FFmpeg on PATH. Choose an unused
output filename. The first twelve seconds show the patrols before the run.
The overhead map, patrol trails and range rings are for the viewer only.
The renderer interpolates recorded positions, smooths camera turns and adds
decorative architecture. Its artwork never enters the steering loop.

~~~powershell
venv/Scripts/python.exe -m pip install moderngl==5.12.0 Pillow
venv/Scripts/python.exe -m tools.nav_sim.film logs/district.mp4 --seed 1098
~~~

## What this measures

A seed selects dimensions,
start, destination, camera yaw, visibility, zoom, obstacles, patrol count,
speeds, phase and encounter radii. A pinhole camera renders class IDs at
430 × 180 with depth testing. The foreground wizard can obstruct the view.
The sensor estimates contacts from the bottom of each visible patrol.

The experiment calls the same ground projection, LocalMap integration and
layers, Patrols tracking and passage entry margin used in navigation.
Steering is experimental. It scores straight routes to observed cover,
checks patrol clearance and can compare waiting with moving away from danger
in a crossing. Both modes keep patrol tracks. Reset clears static terrain
after each step. Memory shifts the grid using exact simulated displacement.
Only scoring and replay have access to the true patrol trajectories.

Each step lasts 0.3 seconds. A run ends on entry into a patrol radius,
contact with an expanded obstacle, arrival within 0.32 of the destination
or a 48-second timeout. Collision checks cover the entire step, including
waypoints, loop seams and reversals. Clearance is the smallest distance outside any encounter
radius. A negative value indicates an encounter. A stop is a transition
from motion to rest. Turns count updates of at least 20 degrees. Route
length plus remaining distance is compared with straight-line distance,
a lower bound that ignores obstacles. Summary averages cover arrivals only.

This tests planning in a simplified world. The camera supplies synthetic
class labels before noise. It does not evaluate the live texture classifier,
OCR, depth network, keyboard timing or motion estimation. The world has
level ground and scripted patrols. Simulated success rates do not predict
in-game success rates. Keep evaluation seeds separate from tuning seeds.

## Learned movement with delayed steering

The movement-only launcher trial uses `assets/navigation/hud_live.npz`. This
is a hybrid controller. The action library, camera projection and trajectory
search are programmed. The nameplate classifier, body localizer, motion
forecast and trajectory scoring weights are trained. No route coordinates,
quest name, layout ID or scripted choice of side enters the policy.

Run the separate variable-time benchmark from the repository root.

~~~powershell
venv/Scripts/python.exe -m tools.train_live --evaluate slalom gallery crossings district --seed 8462000 --runs 250
~~~

The checkpoint at `5b44dde` completed 953 of these 1,000 episodes. Each layout uses
the same 250 fresh seed numbers. An arrival requires getting within 0.32
camera baselines before contact with any wall or patrol, within 140 decisions.

| Layout | Arrivals | Patrol contacts | Wall contacts |
| --- | ---: | ---: | ---: |
| Staggered walls | 235 | 12 | 3 |
| Gallery | 238 | 12 | 0 |
| Crossings | 246 | 2 | 2 |
| District | 234 | 9 | 7 |

Training uses other families of random corridors, streets and obstacle fields.
All candidates within a generation face the same examples. Every generation
changes seeds. The four benchmark families were used for development checks,
with final seeds reserved until the last checkpoint was frozen. An earlier
checkpoint reached 179/200 on staggered walls at seed 7834000. Use new seed
ranges for subsequent validation and report all outcomes.

Two pre-combat recordings measured a median 140 ms to issue a command and
239 ms per observation excluding the turn hold. The previous turn accounted
for roughly 68-73% of the change in tracker heading. This estimates combined
camera and tracker response. The benchmark varies timing, turn gain, speed,
camera delay, pitch error, yaw noise, missing contacts and short shared
detection outages. The simulator sweeps W during inference separately from
the motion following the decision. A short S pulse is available after W
is released. Its speed range is an assumption pending in-game measurement.

The simulation supplies noisy synthetic ground classes and visible instance
contacts. It cannot measure raw game image recognition, live keyboard
response, or unseen patrol behavior. Test those separately. These commands
work on local recordings and write training candidates to separate files.

~~~powershell
venv/Scripts/python.exe -m tools.calibrate_controls run.zip --stop 51
venv/Scripts/python.exe -m tools.train_nameplates logs/hybrid-study/patrol --output logs/nameplates.xml.gz
venv/Scripts/python.exe -m tools.train_live --seed 9010000 --runs 36 --rounds 5 --output logs/candidate.npz
venv/Scripts/python.exe -m tools.replay_policy --verify run.zip
~~~

Choose the exclusive stop frame before combat when measuring steering. The
nameplate trainer needs local reviewed crops, bodies.json, rows.json and a
noncombat commons.zip. It mines confusing backgrounds and mixes overlapping
label patches. It proposed a centered label on 88/107 held-out crops before
fusion with the existing detector. This measures localization on positive
crops only. The training backgrounds cannot establish a false-positive rate.

Verification requires a new learned trial archive. It reconstructs the
planner from lossless ground votes, contacts, camera, unrounded heading,
capture time, signed travel, prior controls, delayed HUD reads, reset
boundaries and recorded parameters. It checks each action and score vector
against the installed planner and motion models. Older JPEG archives support
approximate replay with `--hud`. Replaying fixed views cannot show where a
different action would have taken the wizard.

## Joint clearance and sidewalk training

Save the starting checkpoint separately. Split archives by whole session
before training and use fresh scenario seeds for testing. The following
experiment started from the sidewalk model at `ca8e8ca`.

~~~powershell
venv/Scripts/python.exe -m tools.train_live --model baseline.npz --joint --runs 36 --rounds 6 --seed 13120000 --output candidate.npz --recordings first.zip second.zip third.zip
venv/Scripts/python.exe -m tools.train_live --model candidate.npz --runs 100 --seed 14270000 --evaluate frontage promenade district avenue crossings slalom gallery --recordings held-out.zip
venv/Scripts/python.exe -m tools.replay_policy --compare candidate.npz held-out.zip
~~~

Repeat the evaluation command with the baseline for a paired comparison.
`--joint` varies the scale and decay of the wall penalty alongside street
and sidewalk costs. Each generation mixes streets with buildings close to
the curb, varied avenues and the original training layouts. The unknown
weights are fitted from journey outcomes. No game actions supply labels.

`--recordings` samples patches of the terrain classifier's votes and
places them on matching simulated surfaces. The dominant class is only
an estimate. This captures local ambiguity but misses systematic errors
where the classifier confidently labels an entire surface incorrectly.
Compare arrival, collision and encounter counts as well as street entries
and sidewalk distance. On the promenade, the entire route is possible on
one sidewalk. Elsewhere crossings may be necessary.

With 338 training observations and a separate 86-observation recording for
evaluation, the paired test gave the counts below. Each row uses 100 seeds.
These tests add recorded noise to synthetic scenes, so their scores are
separate from the earlier sensor benchmark.

| Layout | Baseline arrivals | Joint arrivals | Joint patrol contacts | Joint wall contacts |
| --- | ---: | ---: | ---: | ---: |
| Frontage | 90 | 87 | 4 | 9 |
| Promenade | 100 | 100 | 0 | 0 |
| District | 89 | 95 | 0 | 5 |
| Avenue | 94 | 95 | 4 | 1 |
| Crossings | 93 | 96 | 2 | 2 |
| Staggered walls | 65 | 76 | 12 | 12 |
| Gallery | 82 | 95 | 4 | 1 |

Promenade arrivals without entering the street rose from 53 to 89.
Across all seven layouts, patrol contacts fell from 59 to 26 and wall
contacts rose from 24 to 30. The baseline also had four timeouts.

### Pace experiments

Use `python -m tools.train_live --pace --model assets/navigation/hud_live.npz --output pace.npz`
with the same training recordings as the joint experiment. This fits five motion
costs while holding wall, terrain and patrol parameters fixed. Evaluation counts
reverse pulses separately from stationary seconds. Compare checkpoints on
identical held-out seeds and recordings. Check contacts and arrivals first,
since a run that fails early can reduce the mean duration.

The first pace experiment used five rounds of 32 worlds (seed 16560000).
Across 80 separate seeds per layout starting at 17635000, arrivals increased
from 503 to 511 out of 560 and patrol contacts dropped from 32 to 27. Mean
backsteps rose from 2.93 to 3.15 and stationary time rose from 2.39 to 2.42
seconds. The live checkpoint stayed unchanged.

### Training for fewer direction changes

`--steady` fits turn effort, stopping, reversal, distance progress, turn history,
heading and curvature costs. It leaves patrol scoring and terrain weights
fixed. Simulated episodes score arrivals, contacts, time, street exposure,
backsteps and switches between left and right across intervening straight steps.

When given `--recordings`, the trainer also replays each candidate on the
archived sensor inputs and penalizes turning, opposing the previous command
and losing forward motion. Each recording gets the same weight. Replay keeps
camera motion and previous commands fixed, so a different action cannot tell
us whether the wizard would have cleared a patrol. Evaluate those outcomes
on separate worlds and keep recent comparison runs out of training.

```powershell
venv/Scripts/python.exe -m tools.train_live --steady --seed 18970000 --runs 28 --rounds 4 --output steady.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --model steady.npz --seed 17635000 --runs 80 --evaluate frontage promenade district avenue crossings slalom gallery --recordings validation.zip
```

The first recorded-motion experiment reduced left/right switches on the two
comparison replays from 85 to 71 and 49 to 33. It also increased backsteps
on the second recording from 22 to 28. Blending it equally with the
simulation-trained candidate improved patrol avoidance but increased wall
contacts. A subsequent joint terrain fit (seed 19430000, four rounds of 32)
gave these results on fresh seeds starting at 20793000 across seven layouts.

| Model | Arrivals / 336 | Patrol contacts | Wall contacts | Mean turn switches |
| --- | ---: | ---: | ---: | ---: |
| Existing live | 314 | 9 | 13 | 8.40 |
| Joint refit | 300 | 12 | 24 | 6.88 |

The live weights were retained. Optimizing switches globally can discourage
a necessary correction at a corner or when a patrol changes direction.

### Retreat and forward progress

`--progress` freezes the 23 existing parameters and learns four additional
action costs. These measure reverse input, repeating a retreat, staying
stationary or reversing after recent backward travel, and velocity projected
onto the tracked objective. The reverse history decays with a two-second time
constant. It uses signed travel between observations, so a suggested retreat
that never ran adds no history. A new planner starts with no recent motion.
The base patrol and wall costs still score every alternative, including escape.

For training, supply a 23-parameter checkpoint to start a fit or a 27-parameter
one to continue it. The fitter caches the original policy scores on training
recordings and re-evaluates the four costs for each candidate. It also scores
closed-loop episodes with moving patrols, including time lost walking away,
standing still and backing up. Keep the evaluation archives separate.

```powershell
venv/Scripts/python.exe -m tools.train_live --progress --model base.npz --seed 21430000 --runs 30 --rounds 4 --output progress.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.replay_policy --compare progress.npz validation.zip
```

The selected checkpoint combines the 23 weights from the pace experiment
with the four progress weights fitted on the previous live model. During
calibration we multiplied the latter by `[0.04, 1, 1, 0.04]` in feature order.
This keeps most of the cost on repeated retreats and leaves the first escape
available. The unscaled fit increased patrol contacts.

We compared candidates on seven layouts with 80 seeds each starting at
17635000 and 60 each starting at 23410000. These are model selection results.

| Model | Arrivals / 980 | Patrol contacts | Wall contacts | Mean backsteps |
| --- | ---: | ---: | ---: | ---: |
| Previous live | 881 | 52 | 47 | 2.83 |
| Pace with retreat history | 886 | 51 | 43 | 1.47 |

On the recorded 595-decision arrival, reverse choices fell from 158 to 43
and forward choices rose from 322 to 410. Pivots and waits rose from 115
to 142. This replay uses the original travel history and cannot predict
how long a new route will take.

### Forward motion and patrol clearance

`--decisive` fits steering, retreat, proximity and camera-facing costs on
randomized routes with an optional bank of terrain noise from older recordings.
The two additional weights measure estimated velocity away from the arrow
(including while W is held) and the increase in proximity at the closest
point along a relative motion segment. The segment starts after the modeled
input delay. Every candidate uses the same tracked patrols, including
recently occluded ones. Only closing the gap adds this extra cost. Parallel
motion still incurs the original planner's contact and terrain costs.

The first fit starts from the 27-weight checkpoint in f82269b. It initializes
the search with a higher reverse cost and a smaller cost for looking away
from patrols. A second fit from 29 weights includes tighter obstacle layouts
and varies wall clearance and peak exposure as well. Both use eight candidates
per generation. Keep the archives used for training separate from validation.

~~~powershell
venv/Scripts/python.exe -m tools.train_live --decisive --model previous.npz --seed 29055000 --runs 32 --rounds 5 --output first.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --decisive --model first.npz --seed 33673000 --runs 36 --rounds 4 --output second.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --model first.npz --seed 37192000 --runs 50 --evaluate frontage promenade district avenue crossings slalom gallery parallel rear --recordings validation.zip
~~~

The `parallel` benchmark puts a patrol in the street beside a clear sidewalk.
The `rear` benchmark starts the wizard facing an approaching patrol with the
goal behind the wizard. Turning toward the goal takes the patrol out of view.
Both are evaluation-only. Simulated terrain votes and detections cannot
measure how well raw image recognition transfers to a new world.

We selected the first fit for patrol avoidance. This table combines 55
worlds per layout starting at 32061500 with 50 starting at 37192000.
Every candidate saw the same 945 evaluation worlds. These are selection
results, so reserve new seeds and new game areas for independent checks.

| Checkpoint | Arrivals | Encounters | Wall collisions | Reverse pulses |
| --- | ---: | ---: | ---: | ---: |
| Previous live | 838 | 43 | 64 | 1420 |
| First fit (selected) | 843 | 38 | 64 | 71 |
| Second fit | 831 | 39 | 75 | 30 |
| Average of the fits | 841 | 42 | 62 | 48 |
| Average of first and previous, zero padding the new terms | 850 | 40 | 55 | 100 |

Parallel arrivals increased from 102 to 105 with zero reverse pulses.
Rear pursuit encounters fell from 24 to 7. Across the original seven
layouts arrivals decreased from 674 to 647 out of 735, including a drop
from 92 to 79 out of 105 on staggered walls. Mean time moving away from
the objective fell from 0.67 to 0.27 seconds across all layouts. On the
74 observations before the duel circle appeared in the interrupted
recording, reverse choices fell from 13 to 4, but stationary choices
increased from 19 to 29. Replaying fixed observations cannot establish
whether a different action would have prevented that duel.

After selection, the two live checkpoints were compared on 30 new seeds per
layout starting at 44076000. Reverse pulses fell from 512 to 36, encounters
from 14 to 13 and arrivals from 236 to 234 of 270. Wall collisions increased
from 20 to 23. The selected fit finished all 30 parallel routes without
reversing. Rear pursuit arrivals rose from 19 to 24, while staggered-wall
arrivals fell from 22 to 16.

## Boundary and patrol training

The 33-weight controller uses a hand-designed trajectory planner with
costs learned by cross-entropy search. Four added weights control support
for projected obstacles, preference for observed ground near boundaries,
exposure to multiple patrols and the cost of sustained closing motion.
The last feature estimates how much closer the chosen velocity would
bring the wizard to each patrol in 1.2 seconds. Parallel motion at
constant separation adds no closing cost. Contact risk still applies.

Training penalizes time and entries into the central road, encounters,
collisions, stops and reversals. Path appearance has neutral traversal
cost. Street evidence is still available when visible. On varied layouts,
half the time the sensor sees grass in place of both road and path.
Other trials can include false obstacle strips at surface transitions.
Ground truth stays unchanged for scoring. The layout generator varies
widths, starting headings, direction, wall positions, posts, patrol
groups and lateral crossings. Recorded terrain patches add correlated
sensor noise. No quest name, route, absolute coordinate or recorded
steering command goes into the fit.

Use the 29-weight checkpoint from 3d7a3b1 as previous.npz. The first
stage uses 28 worlds per generation and the next two use 32. Each
generation evaluates eight candidates on the same worlds. Training
uses three local archives for sensor noise and evaluation uses a
separate archive. Substituting other recordings changes the results.

~~~powershell
venv/Scripts/python.exe -m tools.train_live --boundary --model previous.npz --seed 51632000 --runs 28 --rounds 5 --output edges.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --passing --model edges.npz --seed 63481000 --runs 32 --rounds 4 --output passing.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --passing --model passing.npz --seed 66249000 --runs 32 --rounds 3 --output refined.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --model assets/navigation/hud_live.npz --seed 77134000 --runs 40 --evaluate frontage promenade district avenue crossings slalom gallery parallel rear unmarked pack intercept --recordings validation.zip
~~~

The unmarked layout hides the floor classes on curved roads. Pack
adds parallel patrols and false obstacle strips. Intercept instead
sends a patrol across the wizard's side of the road. These are
evaluation layouts. Development used 32 seeds starting at 56213000.

We selected passing.npz (cf1018671a). On the development runs it
reduced encounters from 31 to 27 but increased wall hits from 11 to
18. The extra refinement had 20 wall hits and only 11 intercept
arrivals compared with 13 for passing.npz.

The following comparison uses 40 fresh seeds per layout starting at
77134000 with the same validation recording for both models. Time and
switch counts are means across all attempts, including failures.

| Measure | Previous | Selected |
| --- | ---: | ---: |
| Arrivals across 480 runs | 419 | 431 |
| Encounters | 37 | 32 |
| Wall hits | 24 | 17 |
| Seconds in road | 1.53 | 1.13 |
| Seconds stopped | 1.95 | 0.86 |
| Turn direction changes | 8.82 | 4.84 |
| Seconds in road on unmarked curves | 7.79 | 4.10 |
| Seconds stopped beside parallel patrol | 1.51 | 0.27 |
| Seconds stopped beside group | 1.87 | 0.48 |

Both parallel and pack finished 40/40 with the selected model.
Intercept arrivals rose from 15 to 21, with 14 encounters still
remaining. Staggered-wall arrivals fell from 32 to 31 and gallery
arrivals from 34 to 32. These trials simulate imperfect observations
and variable latency. They cannot establish performance on game pixels
in a new zone or prove that a route along any boundary is safe.

## Forward contact prediction

When W is held against an obstacle the pose estimator can propagate the
wizard through it. The planner can also miss the base of a low wall
behind the avatar. The new model adds a separate view of the current
frame to score the risk of a forward pulse. It samples a projected
18 by 10 grid of obstacle votes, appends the proposed displacement,
camera lag angle and running state, and feeds them to a 24-unit ReLU
network. Ground type, quest bearing and absolute position are absent.
A learned cost scales squared contact probability. Turning, waiting
and retreat are still scored by the existing planner.

The checkpoint contains 33 previous controller weights, the new cost
and 4,465 signed network parameters. Archive replay saves a full copy
on each reset and reuses it for subsequent samples. Use passing.npz
from the previous section (commit 2b76fb2) and the same terrain archives.

~~~powershell
venv/Scripts/python.exe -m tools.train_clearance --seed 86930000 --scenes 8000 --output contact-net.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --contact contact-net.npz --model passing.npz --seed 88755000 --runs 24 --rounds 3 --output contact-pass.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --model contact-pass.npz --seed 91056000 --runs 32 --evaluate wall flush parallel pack intercept gallery slalom district --recordings validation.zip
~~~

The simulator supplies contact labels by intersecting each proposed
segment with the expanded obstacle footprint. The network detected
83.1% of contacts with 13.5% false positives at a 0.5 threshold on
1,500 separate scenes with corners. Steering uses the continuous score.

The first comparison reused the 40 seeds per layout starting at 77134000
above and added wall and flush. Both start facing a wall beside a patrol.
Flush starts within 0.125 to 0.22 camera baselines of the wall. The
second comparison used 32 new seeds per layout, as in the command above.

| Simulation | Model | Arrivals | Wall hits | Encounters |
| --- | --- | ---: | ---: | ---: |
| 14 layouts | cf1018671a | 479/560 | 49 | 32 |
| 14 layouts | b44948e914 | 515/560 | 12 | 33 |
| 8 layouts | cf1018671a | 202/256 | 39 | 15 |
| 8 layouts | b44948e914 | 233/256 | 4 | 19 |

The flush subset improved from 22 to 71 arrivals across 72 starts.
On the second set, intercept encounters increased from 13 to 17.
The simulator ends an episode on wall contact. It does not reproduce
sliding or prolonged contact. On the 85 fixed observations starting
at sample 71 in the recorded wall stall, forward choices fell from
81 to 1, with 44 pivots and 40 waits. Replay cannot show the next
view after a different action or establish that the wizard got free.

## Stop attribution and continuity training

A wait is one decision without movement or turning. A stop is a transition
from W to a wait, pivot or retreat. A long pause can count as one stop
and many waits. The new checkpoint appends two positive parameters to
the contact model. One charges each stop and the other controls the
exponent on predicted contact probability. The previous defaults were
zero and two. The contact network and earlier movement weights stay frozen.

Use lossless policy archives for attribution. The replay keeps camera
and key history fixed. It separately removes the forward contact score
and the patrol observations, so the reported effects can overlap. Use
`--trace` for individual views. Several release costs can be evaluated
using one set of trajectory scores. Only a new rollout can test what
happens after changing a decision.

~~~powershell
venv/Scripts/python.exe -m tools.replay_policy --stops contact-pass.npz --trace run.zip
venv/Scripts/python.exe -m tools.train_live --continuity --model contact-pass.npz --seed 98331000 --runs 24 --rounds 3 --output continuous.npz --recordings train1.zip train2.zip train3.zip
venv/Scripts/python.exe -m tools.train_live --model continuous.npz --seed 95234000 --runs 32 --evaluate frontage promenade district avenue crossings slalom gallery parallel rear unmarked pack intercept wall flush --recordings validation.zip
~~~

Training penalizes both release count and stationary duration on
successful journeys. A full update raised wall hits from 14 to 30 on
the first 448 routes. The exported model takes a quarter of the fitted
change from the previous weights. Repeat the comparison on both models
with the separate seed 105720000 for the second set.

| First seed | Model | Arrivals | Wall hits | Encounters | Stops per route | Stationary seconds per route |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 95234000 | b44948e914 | 413/448 | 14 | 21 | 1.21 | 1.35 |
| 95234000 | d9731d8d90 | 406/448 | 19 | 23 | 0.96 | 1.22 |
| 105720000 | b44948e914 | 413/448 | 13 | 22 | 1.10 | 1.22 |
| 105720000 | d9731d8d90 | 416/448 | 12 | 20 | 0.82 | 1.10 |

On the interrupted 533-decision recording, releases fell from 78 to 61
and waits from 181 to 158. In the 85-view wall stall, forward choices
rose from one to two. The comparison supports fewer interruptions, with
a small combined loss of arrivals. It does not measure live travel time.

## Patrol streets

The street generator builds connected blocks with random orientation,
width, lengths, turns, building heights and optional greens or statues
between groups. Each block has one to four patrols following a local
32-segment oval. Their swept encounter disks stay inside the central
road. Both outside strips are clear of those disks. This is an assumption
of this experiment, not a guarantee about a live area.

Training uses boulevards with gradual turns. Doglegs and switchbacks have
sharper corners and are reserved for evaluation. Each bare layout reuses
the exact same map and actors but hides the street and sidewalk labels
before sensing. The map view and scoring retain the true outer strips.
Side travel is distance on those strips divided by total distance. W
percentage is time moving forward, including input latency, divided by
elapsed time. The policy has no access to map coordinates, street
boundaries, true patrol routes or the scoring labels.

The drive fit freezes the earlier planner and neural network. It replays
each archive once, then scores 1,024 sets of four motion weights per round
on the saved views in batches. Each clip has equal weight. The replay
loss discourages waiting, turning back and overriding a strong base
preference. Each round simulates the current parameters, four replay
finalists and three other candidates on identical fresh maps. Arrival,
encounters, wall hits, stationary time, W releases and turn reversals
affect selection. The second fit changes only the obstacle support and
edge affinity weights. It uses the physical side travel in the simulator
reward even when the road texture is hidden.

Use the previous live model from e5b99e7 as continuous.npz. The local
training clips in order were the earlier interrupted approach, a successful
arrival and a wall stall. The most recent interrupted approach was
excluded. These recordings are local and are not committed.

~~~powershell
venv/Scripts/python.exe -m tools.train_live --drive --model continuous.npz --seed 134731000 --runs 24 --rounds 3 --output loops.npz --recordings approach.zip arrival.zip stall.zip
venv/Scripts/python.exe -m tools.train_live --boundary --model loops.npz --seed 153290000 --runs 16 --rounds 2 --output bends.npz --recordings approach.zip arrival.zip stall.zip
venv/Scripts/python.exe -m tools.train_live --model bends.npz --seed 147810000 --runs 32 --evaluate dogleg dogleg-bare switchback switchback-bare --recordings validation.zip
venv/Scripts/python.exe -m tools.nav_sim.replay --model bends.npz --seed 147810000 --layout switchback --output streets.html --recordings validation.zip
~~~

The replay opens locally. Select either surface variant and scrub to
inspect actual controller decisions, visible classes before sensor noise
and patrol positions. Omit --recordings for synthetic observations only.

| Comparison | Model | Arrivals | Wall hits | Encounters |
| --- | --- | ---: | ---: | ---: |
| Paired streets | d9731d8d90 | 125/128 | 1 | 2 |
| Paired streets | 65ff64cdc9 | 126/128 | 1 | 1 |
| Earlier 14 layouts, seed 105720000 | d9731d8d90 | 416/448 | 12 | 20 |
| Earlier 14 layouts, seed 105720000 | 65ff64cdc9 | 411/448 | 16 | 21 |

After model selection, 24 new seeds per layout starting at 163248000
produced 92 arrivals in 96 trials. Mean outer-strip travel was 98.7%
with markings and 69.5% without. The two encounters happened on
unmarked switchbacks. These are simulated surface classifications,
with sampled sensor errors and a direct goal bearing. They do not
reproduce every camera angle, real HUD interruption or visual error.
On the reserved recording, 313 of 564 decisions selected W, up from
232. Turn reversals fell from 121 to 75. Replay preserves the original
view sequence, so this cannot establish a live completion rate.

## Long streets and noisy patrol ranges

The live launcher and the street trials both call HudPlanner.observe.
The replay command loads the launcher checkpoint by default and embeds
its ID and both trajectories. Regenerate the HTML after changing weights.
The gold strip, red circles and dashed loops are inspection aids. Only
observations go to the planner. White diamonds show individual detections
before temporal tracking. The terrain panel shows the highest vote per
pixel in the sampled band.

Mews is included in drive and boundary fitting. Terraces and gardens
are held out. Each new district has four to eight blocks, staggered
facades, public squares, side courts and a start alongside a moving
group. The bare twin keeps the geometry and hides road and path labels.
The advanced trials use signed key durations and occasional slow frames.
Near the goal a synthetic translucent arrow passes through the live heading
reader. The simulator supplies the HUD slot, approximates distance OCR
and scores arrival geometrically. It does not run NPC verification.

Camera frames are synthetic class IDs. Recorded textures perturb the
terrain votes. The detector stress test includes duplicated observations
and occasional severe range errors along the same line of sight. The
error frequencies are experimental and do not measure the game's detector.
The simulator still underproduces live retreats. Use saved gameplay to
check predicted foot positions before changing avoidance penalties.

~~~powershell
venv/Scripts/python.exe -m tools.nav_sim.replay --layout terraces --seed 173140000 --output streets.html --recordings validation.zip
venv/Scripts/python.exe -m tools.nav_sim.replay --layout gardens --seed 173140000 --output gardens.html --recordings validation.zip
venv/Scripts/python.exe -m tools.train_live --evaluate terraces terraces-bare gardens gardens-bare --runs 20 --seed 183450000 --workers 10 --recordings validation.zip
~~~

With checkpoint 65ff64cdc9 and terrain samples from the local
hud-live-20270101-194129.zip recording, 61 of 80 runs arrived.
The 40 maps each ran with and without visible edges.

| Layout | Arrivals | Wall hits | Encounters | Mean outer travel |
| --- | ---: | ---: | ---: | ---: |
| Terraces | 15/20 | 4 | 1 | 98.9% |
| Terraces bare | 16/20 | 3 | 1 | 68.3% |
| Gardens | 16/20 | 4 | 0 | 99.7% |
| Gardens bare | 14/20 | 1 | 5 | 81.2% |


## Crowded streets and journey checkpoints

Use the optional ModernGL install above for `--scenic`. Both replays use the
same seed and controller as the trials. The chase view draws the measured
poses on the street geometry. The wizard, opponents and buildings are
procedural spectator art. The arrow uses the noisy heading and the number
shows rounded simulated distance. The policy sees the noisy terrain votes,
estimated contacts and delayed tracker readings. It never sees the 3D
spectator frames, map, other actors' true paths or the outcome labels.

~~~powershell
venv/Scripts/python.exe -m tools.nav_sim.replay --stress --scenic --layout terraces --seed 173140000 --model assets/navigation/hud_journey.npz --output terraces.html --recordings validation.zip
~~~

For an individual trial set `--seed` to its map seed and `--texture-seed`
to the first evaluation seed. The surface selector switches between two
closed-loop runs. Hiding the road and paving leaves identical geometry
and patrol motion. Inputs can diverge as soon as the controller moves.

Stress trials vary spawn orientation through a full turn, use wider sight
lines, simulate noisy, duplicate, merged and missing contact estimates and
include lag and tracker fade. Loop streets have four to eight actors per
block. The camera cuts away walls behind the player. A swept contact
removes the blocked component of motion. Patrols keep moving during a
slide. Stationary pushes and the route time limit can still end a trial.
A clean arrival has zero wall contacts. Leave stress disabled to reproduce
the old first-contact collision criterion.

### Offline fitting

The journey feature vector uses an eight-second history of signed turns,
key travel, estimated displacement and HUD progress. The simulator scores
wasted winding, distance lost even while pressing W, stops, edge travel,
time and encounters. Cross-entropy search fits action costs on matching
random scenes per candidate. The existing wall network stays frozen.
No action is forced and no map-specific turn sequence is stored.

~~~powershell
venv/Scripts/python.exe -m tools.train_journey --study logs/study --workers 10 --seed 266730000 --runs 12 --rounds 4 --cycles 3 --check-runs 20 --recordings train-a.zip train-b.zip --validation-recordings validation.zip
~~~

Use separate local policy archives for training and confirmation.
With `--mine` a training map can appear once more in the next
round if the current mean policy failed and a sibling arrived. At most
one map per four fresh maps gets this extra trial. Development and
confirmation maps are always excluded from the replay queue.
The study uses randomized training families and fresh paired development
maps to keep or reject each candidate. Each cycle has a separate screen
on training families. The final evaluation runs once on all 24 layouts
including the four training-family variants with unseen seeds. Each
layout must exceed 90% individually. With 20 trials this requires 19
arrivals per layout. The resulting counts are sample rates, with no
guarantee for a new game zone. Settings, candidates, best.npz and
results.json stay in the study directory. The launcher remains unchanged.

The optional exposure network learns a probability for every input from
relative predicted track gaps, uncertainty, age and observation counts.
It samples free-space motion at five times up to 1.15 seconds. These
labels are an approximation and ignore walls. The clearance network
scores walls separately. Fit and calibrate on distinct development seeds.

~~~powershell
venv/Scripts/python.exe -m tools.train_exposure --model logs/study/best.npz --seed 295310000 --runs 144 --output logs/exposure.npz --recordings train-a.zip train-b.zip
venv/Scripts/python.exe -m tools.train_exposure --model logs/study/best.npz --calibrate logs/exposure.npz --seed 315010000 --runs 48 --output logs/candidate.npz --recordings train-a.zip train-b.zip
venv/Scripts/python.exe -m tools.train_journey --evaluate --seed 342100000 --runs 20 --model logs/candidate.npz --recordings validation.zip
~~~

`--evaluate` defaults to the 20 held-out layout variants. For a specific
subset name the layouts after the flag. The study and candidate fits never
publish to the launcher. A changed contact detector needs its own real
crop evaluation since the simulated sensor uses synthetic contacts.

### Journey experiment results

The bundled offline candidate `hud_journey.npz` (081d4c04a5) is the
second-cycle winner on a 48-scene paired development comparison.
The third cycle lost on fresh development scenes. The final evaluation
used seeds 266730624 through 266730643 and separate terrain samples
from hud-live-20270101-194129.zip. Mews and boulevard use training
families with new seeds. The other families were excluded from fitting.
Every row needs at least 19 arrivals to pass. Clean arrivals are a subset
of arrivals. The experimental checkpoint failed the release criterion.

| Layout | Arrivals / 20 | Clean | Pulls | Other failures |
| --- | ---: | ---: | ---: | ---: |
| crossings | 20 | 20 | 0 | 0 |
| district | 17 | 14 | 3 | 0 |
| slalom | 20 | 16 | 0 | 0 |
| gallery | 17 | 17 | 3 | 0 |
| promenade | 20 | 20 | 0 | 0 |
| parallel | 20 | 19 | 0 | 0 |
| rear | 19 | 19 | 1 | 0 |
| unmarked | 20 | 20 | 0 | 0 |
| pack | 20 | 18 | 0 | 0 |
| intercept | 8 | 5 | 12 | 0 |
| wall | 20 | 16 | 0 | 0 |
| flush | 20 | 19 | 0 | 0 |
| boulevard | 20 | 14 | 0 | 0 |
| boulevard-bare | 18 | 12 | 2 | 0 |
| dogleg | 19 | 15 | 1 | 0 |
| dogleg-bare | 20 | 15 | 0 | 0 |
| switchback | 20 | 19 | 0 | 0 |
| switchback-bare | 19 | 14 | 1 | 0 |
| mews | 20 | 11 | 0 | 0 |
| mews-bare | 17 | 6 | 3 | 0 |
| terraces | 20 | 8 | 0 | 0 |
| terraces-bare | 13 | 6 | 7 | 0 |
| gardens | 20 | 7 | 0 | 0 |
| gardens-bare | 16 | 5 | 4 | 0 |

The optional exposure head used 96,057 action labels from 144 training
routes. On 36 separate routes its mean squared probability error was
0.0120 versus 0.0128 for a constant predictor. On 48 paired development
routes, the selected policy alone finished 45. Adding exposure costs
of 2, 8 or 32 gave 45, 43 and 43. Calibration kept the policy alone.

On 100 visible held-out body crops both detectors accepted 87 and
localized 84 within 24 pixels. At the same confidence threshold the
multi-scale detector accepted one of seven hidden crops, down from two.
A 180-pixel outlier remained. These results measure image-space
localization. Actual game distances still require calibration.

### Hard example replay results

The next study started from 081d4c04a5. It used seed 365810000,
five cycles, six rounds per cycle, 24 fresh maps per round, and
`--mine --check-runs 40`. It used the same separate recording sets
as the preceding study. Of 6,948 training trials, 468 replayed a
map from the previous round. The first cycle won its paired development
comparison. None of the subsequent four candidates beat it.
The resulting offline model is `assets/navigation/hud_journey_mined.npz`
(e56f063ee2). The launcher continues to load 65ff64cdc9.

Both models ran with stress enabled on seeds 365813024 through
365813063. Rates are descriptive. Marked and bare variants share
geometry, and 40 trials per layout leave substantial sampling error.
The gate requires at least 37 arrivals per row.

| Measure | Launcher | Offline candidate |
| --- | ---: | ---: |
| Arrivals | 909/960 | 897/960 |
| Arrivals without wall contact | 660 | 657 |
| Encounters | 50 | 63 |
| Layouts above 90% | 18/24 | 16/24 |
| Mean stops per run | 4.21 | 3.00 |
| Mean turn reversals | 11.69 | 11.03 |
| Mean fraction moving forward | 85.9% | 88.3% |
| Mean winding loss | 0.152 | 0.088 |
| Mean distance lost in simulator units | 0.774 | 0.205 |

Metrics include incomplete runs. Early encounters can reduce totals such as
stops and turns. The intercept stress test deliberately lets a patrol
reach the edge. Loop street variants keep their physical outer strips safe.

| Layout | Launcher arrivals | Candidate arrivals | Launcher pulls | Candidate pulls |
| --- | ---: | ---: | ---: | ---: |
| crossings | 37 | 38 | 3 | 2 |
| district | 36 | 37 | 4 | 3 |
| slalom | 36 | 35 | 4 | 5 |
| gallery | 39 | 36 | 1 | 4 |
| promenade | 40 | 40 | 0 | 0 |
| parallel | 40 | 40 | 0 | 0 |
| rear | 36 | 40 | 4 | 0 |
| unmarked | 40 | 40 | 0 | 0 |
| pack | 39 | 40 | 1 | 0 |
| intercept | 26 | 26 | 14 | 14 |
| wall | 40 | 40 | 0 | 0 |
| flush | 40 | 40 | 0 | 0 |
| boulevard | 40 | 40 | 0 | 0 |
| boulevard-bare | 40 | 40 | 0 | 0 |
| dogleg | 40 | 40 | 0 | 0 |
| dogleg-bare | 39 | 40 | 1 | 0 |
| switchback | 40 | 39 | 0 | 1 |
| switchback-bare | 40 | 38 | 0 | 2 |
| mews | 40 | 36 | 0 | 4 |
| mews-bare | 35 | 35 | 5 | 5 |
| terraces | 37 | 36 | 2 | 4 |
| terraces-bare | 32 | 32 | 8 | 8 |
| gardens | 40 | 39 | 0 | 1 |
| gardens-bare | 37 | 30 | 3 | 10 |
