# Ordinality and numerosity reporting — restriction protocol, Step 4A

Six PsychoPy tasks share one trial sequence and an optional EyeLink recorder.
Run commands from the repository root with Python 3.11. The pilot environment
versions are in requirements.txt. For a fresh virtual environment, use
`python -m pip install -r requirements.txt`. Validate display timing on the
collection computer before recording participants.

## Configure the display

In [report_config.json](configs/report_config.json), choose screen 0 (default)
or 1 in pyglet enumeration order. Measure the active image width and height in
centimetres, excluding the bezel. Replace screen 0's pilot dimensions if needed.
Screen 1 requires its own screen_size_cm pair before use. Set viewing_distance_cm
for that screen or pass --viewing-distance-cm for one run. For local calibration,
copy the file to configs/lab.local.json and pass --config configs/lab.local.json.

The task reads the selected display's logical desktop resolution before generating
layouts. Fullscreen uses that mode. Windowed demos use window_size_px as an upper
bound. Only the offline --check uses check_resolution_px. Session metadata records
the resolved profile, window and framebuffer sizes, scale and measured refresh.
Use an undistorted display mode with square pixels. Verify physical size on the
actual monitor, especially after changing display scaling. At 60 cm a hexagon
side should measure about 1.98 mm before the outline.

## Run

```sh
python reporting/R_condition1.py --check --seed 41
python reporting/R_condition1.py --participant demo --fullscreen --demo
python reporting/R_condition1.py --participant sub001 --fullscreen
```

| Script | Target |
| --- | --- |
| R_condition1.py | One dot at the requested snake rank |
| R_condition2.py | Dots from the first snake cell through the target rank |
| R_condition3.py | Scattered dots on a grid |
| R_condition4.py | Connected dots on a grid |
| R_condition5.py | Scattered dots on a blank field |
| R_condition6.py | Connected dots on a blank field |

After 10 practice trials, Space begins the formal block and N repeats practice.
Each run has 180 formal trials (9 values × 4 durations × 5 repetitions).
Demo mode uses four formal trials. A 300 ms preview precedes a 50, 100, 200
or 400 ms target, then a 400 ms mask with white grid lines rotated 90 degrees
clockwise and a black dot in every cell. Answer with 1–9 or use left/right
and Space. Escape ends the session. Responses are self-paced.

## Spatial restriction protocol, Step 4A (Step 2)

* Target region: circular, radius 2°, diameter 4°.
* Cell side, cell outline and marker outline all use two-thirds of their
  original angular sizes. Marker radius remains 0.5 times the cell side.
* Snake (C1/2): 30 unique cells forming an induced path on a fixed screen-centred
  hexagonal lattice. Every cell, including its outline, fits the circle.
  The first cell is sampled uniformly from eligible lattice centres within 0.5°
  of the display centre. The path is never recentered after generation.
* Connected dots (C4/6): start sampled from the same central lattice region;
  only successive points occupy adjacent cells. Scatter (C3/5): sample from
  all eligible cells across the circle and reject adjacency. Both dot rules
  require all target dots including outlines to fit the target circle.
* The contextual grid retains whole border cells, including cells extending
  beyond the effective target radius, as in the original protocol. The
  common mask rotates that grid by 90°, white lines and a dot per cell.
* Uniform start sampling is the initial distribution rule. Further matching
  of eccentricity and spatial density is evaluated in Steps 3–4.

The formal protocol fixes the mask duration, target radius and central radius.
The prior command-line switches for mask duration and target radius accept the
protocol values (400 ms and 2°). Run this copy from the restriction directory
to use its own configuration and data folder.

## Step 4A stimulus-bank selection

The fixed central start and region remain 0.5° and 2°. A deterministic
40,000-path bank is generated for the calibrated device, using the existing
randomized DFS and a fixed pool seed. Layout hashes divide the bank into four
disjoint condition partitions (C1/2/4/6). C4/6 draw the first n cells of the
selected legal 30-cell paths; C1 draws only cell n; C2 draws cells 1 through n.
C3/5 retain the scatter rules.

Two selection strategies are available via spatial_optimization.strategy:

* profile_balanced (default): select a rank-independent compact subset based
  on the first nine eccentricities, then balance start position and two
  compactness strata across rank. This reduces preview-only rank information.
* endpoint_matched: allocate central start and desired endpoint slots
  jointly within rank, prioritizing endpoint matching and then prefix mean.
  The corresponding preview-shape cue must be considered before formal use.

Trial data include the selected layout and seed, assigned goal cell where
applicable, actual start and endpoint coordinates, mismatch and profile band.
Session metadata includes the pool seed, candidate hash, partition counts
and selection strategy. For repeated practice only, compact bands may be
supplemented by the next compact unused layouts after exhaustion.

## Recording and checks

For gaze recording install SR Research PyLink, exptools2 and PyYAML in the lab
environment. Add --use-eyelink --fullscreen and optionally --eyelink-settings
configs/eyelink.local.yml. Check calibration and EDF transfer with the tracker.

Each run writes trials.csv and session.json under data/ with an optional EDF.
Use stage=test and trial_status=completed for formal responses. Trial plans
and CSV rows include target_dot_positions_px, start_position_px and
endpoint_position_px. Positions use logical pixels relative to the screen
centre with positive y upwards; the start and endpoint are null for scattered
dots. The session metadata records the actual angular calibration, fixed
lattice, protocol constraints and original mask centres. The snake axial
coordinates now refer to the absolute lattice. Session names include restriction
and the protocol identifier is report-<condition>-restriction-4a-<strategy>. rt_s starts at
mask onset and rt_response_screen_s starts at response onset. Review actual
phase durations and flip_times alongside long_frame_count, which includes
response frames. Keep participant records outside version control.

Run `python -m unittest discover -s tests` for simulated screen selection,
practice decisions, scoring, timing and file output at 60 and 120 Hz, and a
multi-seed check of full formal geometry on two display profiles. Display
and EyeLink hardware require lab validation.
