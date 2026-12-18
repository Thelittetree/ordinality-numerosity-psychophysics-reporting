# Ordinality and numerosity reporting — Step 4B2

This standalone Python project contains six PsychoPy reporting tasks and a target-only preview tool. The experiment uses the Step 4B2 stimulus generator validated in Step 5. The six conditions share timing, geometry, behavioral recording and optional EyeLink support.

## Installation

Use Python 3.11 in the lab environment. From this folder, install the reporting dependencies:

```sh
python -m pip install -r requirements.txt
```

EyeLink recording additionally requires the lab's SR Research PyLink, exptools2, and PyYAML installation. Check that the selected Python environment can import these packages and that the tracker is connected before a recording session.

## Display calibration

Edit `configs/report_config.json`. Set `screen` to 0 or 1. Enter each display's active physical width and height in centimetres in `screens.<index>.screen_size_cm`, and set the viewing distance in `screens.<index>.viewing_distance_cm`. The default screen 0 uses the original pilot calibration. Screen 1 must be calibrated before selection; its physical dimensions are intentionally unset. The program reads logical resolution from the selected display and measures refresh rate. `check_resolution_px` is used for offline `--check` and target `--image-only` runs. Fullscreen sessions use the calibrated monitor's desktop mode; verify scaling and physical stimulus size on the collection computer.

A local calibration copy can be saved as `configs/lab.local.json` and passed with `--config configs/lab.local.json`. A session also accepts `--viewing-distance-cm` for a single run.

## Formal reporting experiment

Run commands from this folder:

```sh
python reporting/R_condition1.py --check --seed 41
python reporting/R_condition1.py --participant demo --fullscreen --demo
python reporting/R_condition1.py --participant sub001 --fullscreen
```

| Entry point | Condition |
| --- | --- |
| `reporting/R_condition1.py` | Ordinality: one marker at rank n |
| `reporting/R_condition2.py` | Cumulative marker: first n snake cells |
| `reporting/R_condition3.py` | Scattered dots on a grid |
| `reporting/R_condition4.py` | Connected dots on a grid |
| `reporting/R_condition5.py` | Scattered dots on a blank field |
| `reporting/R_condition6.py` | Connected dots on a blank field |

Each formal run contains 180 trials (9 values × 4 durations × 5 repetitions), following 10 practice trials. Press Space after practice to begin the formal block, or N to repeat practice. Demo mode has four formal trials. Each trial consists of a 300 ms preview, 50/100/200/400 ms target, 400 ms backward mask, and self-paced response. The mask is a white-outline hexagonal grid rotated 90° clockwise, with a black dot in every mask cell. The response marker starts at a seeded, randomly shuffled position from 1 to 9. Each position occurs exactly 20 times in a complete formal run. Practice uses each position once plus one randomly chosen repeat, and demo starts are distinct. The planned position is stored per trial in session.json and trials.csv (`selection_start`). Report with number keys 1–9 or left/right and Space. Escape ends the session.

### Spatial rules

The formal configuration fixes the effective target radius at 2°, the starting-cell centre radius at 0.5°, and the first-nine centre radius at 1°. The original cell, outline and dot proportions use two-thirds of their pre-restriction angular sizes. The full 30-cell snake, including outlines, fits the effective circle. Cells form an induced path, with no branching, duplication, or contact between nonconsecutive cells. The contextual beehive grid and backward mask retain whole cells covering the display area. C3 and C5 use the original scatter generator over the full effective region, rejecting adjacent cells.

C1, C2, C4 and C6 use a deterministic 40,000-unique-path candidate bank on the calibrated lattice. The first nine centres are restricted to 1°, regardless of the eventual target rank. Layout hashes allocate disjoint condition partitions. The default `spatial_optimization.strategy` is `profile_balanced` (Step 4B2). It scores the first nine eccentricities by their mean squared deviation from the mean eligible start eccentricity, retains the lowest approximately 5% per start and condition with a minimum reserve, and balances start slots and two compactness bands for each value. The score does not depend on target rank. C1 draws only cell n; C2, C4 and C6 draw cells 1 through n. Repeated practice may expand beyond the selected compact bands when they are exhausted. The `prefix_uniform` strategy is retained in the source for Step 4B1 comparisons; use `profile_balanced` for the validated Step 4B2 experiment.

## Target-only image and display

`generate_target.py` imports the local `reporting/` modules and reads the monitor fields from the same `configs/report_config.json`. It generates a complete Step 4B2 formal plan and chooses one target at the specified value. It saves a target PNG with a JSON sidecar and presents the target fullscreen for a frame-rounded duration. It has no preview, mask or response phase.

```sh
python generate_target.py --condition 1 --value 9 --duration-ms 5000 \
  --display-radius-deg 2 --start-radius-deg 0.5 --prefix-radius-deg 1
```

The three radius flags are specific to this exploratory target tool. Changing `--display-radius-deg` changes the cell, outline and marker sizes proportionally in angular units. It does not modify the formal configuration. The central-start and prefix restrictions concern C1, C2, C4 and C6. C3/5 remain scattered across the full display radius. Infeasible prefix geometry is reported before candidate generation.

Use `--image-only` for an offline PNG at `check_resolution_px` or `--resolution-px WIDTH HEIGHT`, and `--show-boundaries` to also save a separate annotated PNG. The clean target is displayed without boundary overlays. Images and metadata are saved under `outputs/4b2_targets/` unless `--output` is specified. `--seed` reproduces the example; without it a fresh seed is generated.

## Recording and checks

For optional EyeLink data:

```sh
python reporting/R_condition1.py --participant sub001 --fullscreen --use-eyelink
```

If the lab supplies a custom EyeLink settings file, add `--eyelink-settings configs/eyelink.local.yml`. Verify tracker calibration and EDF transfer in the lab. Each formal run writes `trials.csv` and `session.json` under `data/`, with an EDF when EyeLink is enabled. Data contain actual target coordinates, start and endpoint coordinates, layout identity and seeds, selected profile band, requested and actual phase durations, scores and response times. Coordinates use logical pixels relative to the screen centre, positive y upwards. Use `stage=test` and `trial_status=completed` for completed formal trials. The protocol is `report-<condition>-restriction-4b-profile_balanced`. `rt_s` is measured from mask onset and `rt_response_screen_s` from the response screen onset.

Run the offline test suite:

```sh
python -m unittest discover -s tests
```

It checks six conditions across two simulated screens, timing at 60/120 Hz, practice and response logic, recording, full geometry, prefix radius, trial balance, and layout uniqueness. Step 4B2 passed the independent Step 5 spatial validation. Real monitor timing and EyeLink still require validation on the collection hardware.

Keep participant data and locally calibrated configs out of version control. The supplied `.gitignore` excludes data, generated target images, EDF files, local configs and Python caches. This folder contains no participant records or prior analysis outputs.
