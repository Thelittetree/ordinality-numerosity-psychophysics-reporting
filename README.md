# Ordinality and Numerosity Reporting

This PsychoPy experiment measures how accurately participants report a position along a path or the number of dots in a brief display. Six conditions vary the arrangement of the dots and the visual context. Each run records behavioural responses and display timing, with optional EyeLink gaze recording.

## Experimental conditions

Each script runs one condition. The correct answer is an integer from 1 to 9. In the two snake conditions, the cell with the dark blue outline marks the start of the path.

| Condition | Target display | Participant reports | Script |
| --- | --- | --- | --- |
| 1 · Ordinality | One black dot in cell *n* of a 30-cell snake | Rank of the marked cell | [R_condition1.py](reporting/R_condition1.py) |
| 2 · Cumulative marker | Black dots in the first *n* cells of the snake | Rank of the last marked cell | [R_condition2.py](reporting/R_condition2.py) |
| 3 · Scattered dots on a grid | Separated dots on a hexagonal grid | Number of dots | [R_condition3.py](reporting/R_condition3.py) |
| 4 · Connected dots on a grid | A chain of adjacent dots on a hexagonal grid | Number of dots | [R_condition4.py](reporting/R_condition4.py) |
| 5 · Scattered dots on a blank field | Separated dots on a grey background | Number of dots | [R_condition5.py](reporting/R_condition5.py) |
| 6 · Connected dots on a blank field | A chain of adjacent dots on a grey background | Number of dots | [R_condition6.py](reporting/R_condition6.py) |

## Installation

Use Python 3.11 in a dedicated environment. Run all commands from the project root, which contains this README, `reporting/`, `configs/` and `requirements.txt`.

```sh
python -m pip install -r requirements.txt
```

For gaze recording, also install SR Research PyLink, exptools2 and PyYAML in the same environment. See [EyeLink recording](#eyelink-recording).

## Display calibration

Edit [configs/report_config.json](configs/report_config.json) or copy it to `configs/lab.local.json` and add `--config configs/lab.local.json` to each command. The supplied dimensions describe a reference display. Measure the active image area and viewing distance at the collection station before testing participants.

| Setting | Meaning |
| --- | --- |
| `screen` | Display index in pyglet, either `0` (default) or `1` |
| `screens.<index>.screen_size_cm` | Active width and height in centimetres, excluding the bezel. Enter both dimensions before using screen 1. |
| `screens.<index>.viewing_distance_cm` | Eye-to-screen distance in centimetres. Use `--viewing-distance-cm` to override it for one run. |
| `check_resolution_px` | Reference width and height for offline checks and image generation |

Live sessions read the selected display's logical resolution and measure its refresh rate. The program converts visual angles to pixels using the display dimensions and viewing distance. Verify physical stimulus size and timing on the collection computer with the intended desktop scaling and fullscreen settings.

## Running a session

Check the trial plan and geometry without opening a window. A fixed seed makes the check reproducible.

```sh
python reporting/R_condition1.py --check --seed 41
```

Run a fullscreen demonstration with 10 practice trials and four test trials, one per target duration.

```sh
python reporting/R_condition1.py --participant demo --fullscreen --demo
```

For data collection, substitute the participant code and choose the script for the required condition.

```sh
python reporting/R_condition1.py --participant sub001 --fullscreen
```

The program generates and records a random seed for each run unless you supply `--seed`. The terminal prints the session directory when the run ends.

### Instructions and responses

The program displays the [condition-specific instructions](reporting/instructions/) while it prepares the practice and test stimuli. Keep all six instruction images with the project when copying it to another computer.

- Wait for **Press [Space] to start practice.** Earlier key presses are ignored.
- After 10 practice trials, press **Space** to begin the test block or **N** to review the instructions and repeat practice.
- Once the response line appears, press **1–9** to submit an answer immediately, or use **Left/Right** to move the red marker and **Space** to confirm.
- Press **Esc** to end a session early. Check the saved session status before analysis.

The red marker starts at a randomly ordered, balanced position. Each number appears exactly 20 times as the starting position in a full test block. A practice block uses each position once and repeats one randomly chosen position. The four demo trials have distinct starting positions.

## Trial design

Each full run contains **180 test trials**. Each of the nine values occurs five times at each of four randomly intermixed target durations, giving 45 trials per duration.

| Phase | Duration | Display |
| --- | --- | --- |
| Preview | 300 ms | Empty snake in conditions 1–2, empty grid in 3–4, blank field in 5–6 |
| Target | 50, 100, 200 or 400 ms | The same background with the condition-specific black dots |
| Backward mask | 400 ms | White hexagonal outlines rotated 90° clockwise about the display centre, with a black dot in every cell |
| Response | Self-paced | Number line from 1 to 9 with a red selection marker |

The program rounds each timed phase to the nearest whole frame at the measured refresh rate and records the actual display flip timestamps. The next trial follows the response without an additional fixation or blank interval.

### Spatial sampling

The target area is a circle of **2° radius** centred on the display. The contextual grid and mask use whole hexagons to cover this circle. Their outer edges can extend beyond the target area.

- **Conditions 1, 2, 4 and 6** share a path generator. The first cell centre lies within 0.5° of the display centre, and the first nine cell centres lie within 1°. The full 30-cell snake, including its outlines, fits inside the 2° circle. Paths cannot branch, revisit cells or touch nonconsecutive cells. Conditions 4 and 6 display only the dots at the first *n* path positions.
- **Conditions 3 and 5** sample across the full target area using the same underlying hexagonal lattice. Selected cells cannot be adjacent.

The default `profile_balanced` strategy generates 40,000 unique candidate paths and assigns disjoint subsets to the four path-based conditions. For each path, the score is the mean squared difference between the eccentricities of the first nine cell centres and the mean eccentricity of all eligible starts. The requested value does not enter the score.

For each start and condition, the generator retains approximately the lowest-scoring 5% of paths, subject to a minimum reserve. It balances starting positions and samples from two score bands for each value. Repeated practice can draw from additional unused paths if a band is exhausted.

## EyeLink recording

Connect the tracker and run in fullscreen mode. Complete calibration and validation on the tracker, then exit setup to begin recording.

```sh
python reporting/R_condition1.py --participant sub001 --fullscreen --use-eyelink
```

The recorder loads the installed exptools2 defaults. To supply lab-specific overrides, add `--eyelink-settings configs/eyelink.local.yml`. Supported settings include `address`, `dot_size` and `options` under `eyetracker`.

Verify calibration, event messages and EDF transfer in a demonstration session before collecting participant data. Match EDF `TRIALID` messages to the behavioural block and trial indices. For example, `b0002_t0003` identifies trial 3 of block 2. `REPORTING_PHASE` messages identify phase transitions.

## Data files

Each run creates a directory named `report-<condition>-masked-<date>-<time>-<id>` under `data/`. Use `--output-dir` to select another parent directory.

| File | Contents |
| --- | --- |
| `session.json` | Participant and condition identifiers, session status, demo flag, display configuration, seeds, trial plans, practice decisions and summaries |
| `trials.csv` | Trial-level stimuli, coordinates, responses, accuracy, response times, frame counts and timing flags |
| `eyelink.edf` | Gaze samples and event messages after successful EyeLink recording and transfer |

For full-run analyses, check the session status, exclude sessions with `demo=true`, and select rows with `stage=test` and `trial_status=completed`. Demo sessions also contain rows labelled `test`.

- `target_dot_positions_px` contains visible dot centres in logical pixels relative to the screen centre. Positive x points right and positive y points up. Start and endpoint coordinates are available for path-based conditions.
- `selection_start` and `selection_final` record the initial and final marker positions. `response_value` and `correct` record the submitted answer and its accuracy.
- `rt_s` measures seconds from target offset (mask onset) to confirmation. `rt_response_screen_s` measures seconds from response-screen onset to confirmation.
- `target_ms` is the requested duration. Compare it with `actual_target_ms` and review `flip_times` when `timing_deviation` is set. The flag indicates at least one frame interval longer than 1.5 times the measured frame period.

Keep participant records and local calibration files outside version control. The supplied [.gitignore](.gitignore) covers the default data and output directories, EDF files, local JSON and YAML overrides with the documented filenames, and Python caches.

## Inspecting a single stimulus

[generate_target.py](generate_target.py) selects one target from a complete trial plan. It saves a PNG and JSON metadata, then displays the target alone in fullscreen mode for the requested frame-rounded duration.

```sh
python generate_target.py --condition 1 --value 9 --duration-ms 5000 \
  --display-radius-deg 2 --start-radius-deg 0.5 --prefix-radius-deg 1 \
  --output outputs/example.png
```

Use `--image-only` for offline rendering and `--show-boundaries` to save a separate annotated image. Offline rendering uses `check_resolution_px` unless you pass `--resolution-px WIDTH HEIGHT`. By default, the tool saves files in `outputs/targets/` and prints their paths.

The preview tool scales cell, outline and dot sizes with `--display-radius-deg`. The start and prefix radii apply to conditions 1, 2, 4 and 6. These preview options leave the saved experiment configuration intact.

## Offline tests

```sh
python -m unittest discover -s tests
```

The tests simulate all six conditions on two display profiles at 60 and 120 Hz. They check stimulus geometry, trial balance, instruction readiness, repeated practice, response scoring and data recording. Validate physical timing and EyeLink operation separately on the collection hardware.
