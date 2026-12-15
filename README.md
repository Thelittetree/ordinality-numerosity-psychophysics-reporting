# Ordinality and numerosity reporting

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
side should measure about 2.97 mm before the outline.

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
Demo mode uses four formal trials. A 500 ms preview precedes a 50, 100, 200
or 400 ms target, then a 100 ms mask with white grid lines rotated 90 degrees
clockwise and a black dot in every cell. Answer with 1–9 or use left/right
and Space. Escape ends the session. Responses are self-paced.

## Recording and checks

For gaze recording install SR Research PyLink, exptools2 and PyYAML in the lab
environment. Add --use-eyelink --fullscreen and optionally --eyelink-settings
configs/eyelink.local.yml. Check calibration and EDF transfer with the tracker.

Each run writes trials.csv and session.json under data/ with an optional EDF.
Use stage=test and trial_status=completed for formal responses. rt_s starts at
mask onset and rt_response_screen_s starts at response onset. Review actual
phase durations and flip_times alongside long_frame_count, which includes
response frames. Keep participant records outside version control.

Run `python -m unittest discover -s tests` for simulated screen selection,
practice decisions, scoring, timing and file output. The tests mock hardware.
