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

The frozen checkpoint completed 953 of these 1,000 episodes. Each layout uses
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
