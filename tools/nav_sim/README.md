# Navigation trials

Run from the repo root with the bot's Python environment. The simulator needs
NumPy and OpenCV. It neither starts the game nor sends input. Replays work
locally without a web server.

~~~powershell
venv/Scripts/python.exe -m tools.nav_sim --seed 1008 --runs 1 --mode both --replay logs/crossing.html
venv/Scripts/python.exe -m tools.nav_sim --seed 1000 --runs 500 --mode both --workers 5 --csv logs/trials.csv
~~~

Each mode runs the same consecutive map seeds. The replay covers the first
seed. Reuse a CSV row's seed and noise setting to inspect any failure. The
default noise setting of 0.035 drops patches of visible ground and occasional
patrol detections. It also sets the standard deviation of contact jitter in
camera-to-wizard distances. Zero disables those errors. Perspective,
occlusion and small calibration changes still apply.

## What this measures

Each map has two streets with paths along their edges, grass between them,
solid obstacles and patrols moving back and forth. A seed selects dimensions,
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
patrol reversals. Clearance is the smallest distance outside any encounter
radius. A negative value indicates an encounter. A stop is a transition
from motion to rest. Turns count updates of at least 20 degrees. Route
length plus remaining distance is compared with straight-line distance,
a lower bound that ignores obstacles. Summary averages cover arrivals only.

This tests planning in a simplified world. The camera supplies synthetic
class labels before noise. It does not evaluate the live texture classifier,
OCR, depth network, keyboard timing or motion estimation. The world has
level ground and scripted patrols. Simulated success rates do not predict
in-game success rates. Keep evaluation seeds separate from tuning seeds.
