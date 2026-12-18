"""Reporting tasks with a stimulus preview and a backward mask."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager, nullcontext
import csv
from datetime import datetime
import gc
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import uuid

import reporting_task as report
import stimulus_pool
import report_shared as shared
from snake_layout import COLOR_STOPS, lattice_cells, lattice_position

SCATTER = 'S'
ORDERED_GRID = 'H'
DOTS_ONLY = 'D'
ORDERED_DOTS_ONLY = 'K'
ORDERED_CONDITIONS = (ORDERED_GRID, ORDERED_DOTS_ONLY)
BLANK_PREVIEWS = (DOTS_ONLY, ORDERED_DOTS_ONLY)
GRID_PREVIEWS = (SCATTER, ORDERED_GRID)
GRID_STIMULI = {
    SCATTER: 'scattered_dots_on_hex_grid',
    ORDERED_GRID: 'ordered_dots_on_hex_grid',
    DOTS_ONLY: 'scattered_dots_on_blank_field',
    ORDERED_DOTS_ONLY: 'ordered_dots_on_blank_field',
}
LAUNCHERS = {
    'O': 'R_condition1.py',
    'C': 'R_condition2.py',
    SCATTER: 'R_condition3.py',
    ORDERED_GRID: 'R_condition4.py',
    DOTS_ONLY: 'R_condition5.py',
    ORDERED_DOTS_ONLY: 'R_condition6.py',
}
PROMPTS = {
    'O': 'Where was the dot on the snake?',
    'C': 'What was the last marked position?',
    SCATTER: 'How many target dots appeared?',
    ORDERED_GRID: 'How many target dots appeared?',
    DOTS_ONLY: 'How many target dots appeared?',
    ORDERED_DOTS_ONLY: 'How many target dots appeared?',
}
PREVIEW_MS = 300
MASK_MS = 400
PRACTICE_TRIALS = 10
TARGET_MS = (50, 100, 200, 400)
TIMED_PHASES = ('preview', 'target', 'mask')
RESPONSE = 'response_screen'
DIGITS = tuple(map(str, range(1, 10)))
RESPONSE_KEYS = ('left', 'right', 'space', *DIGITS)
RESPONSE_MODE = 'digit_or_arrow_selection_space_confirm'
GRID_GRADIENT_ANGLES = tuple(range(0, 360, 45))
MASK_OUTLINE_RGB255 = (255, 255, 255)


@contextmanager
def suspend_legacy_cocoa_text_input():
    if sys.platform != 'darwin':
        yield False
        return

    import pyglet
    if pyglet.version != '1.5.27':
        yield False
        return

    from ctypes import CFUNCTYPE, c_void_p, cast
    from pyglet.libs.darwin.cocoapy.runtime import get_selector, objc
    from pyglet.window.cocoa.pyglet_textview import PygletTextView

    # This view interprets text and creates a temporary Cocoa NSArray for each
    # key-down. Our responses use the separate PygletView key-down/up callbacks.
    # Avoid the legacy text path implicated in pyglet issue #447.
    method = objc.class_getInstanceMethod(PygletTextView.ptr, get_selector('keyDown:'))
    if not method:
        yield False
        return
    ignore_key_text = CFUNCTYPE(None, c_void_p, c_void_p, c_void_p)(lambda *_: None)
    original = objc.method_setImplementation(method, cast(ignore_key_text, c_void_p))
    try:
        yield True
    finally:
        objc.method_setImplementation(method, original)


def instructions(condition, *, preparing=False):
    task = {
        'O': "Report the position of the black dot, counting from the beginning of the snake.",
        'C': "Black dots start at the first cell. Report the last marked position, "
             "counting from the beginning of the snake.",
        SCATTER: "Report how many black dots appeared on the grid before the mask.",
        ORDERED_GRID: "Report how many black dots appeared on the grid before the mask.",
        DOTS_ONLY: "Report how many black dots appeared on the blank field before the mask.",
        ORDERED_DOTS_ONLY: "Report how many black dots appeared on the blank field before the mask.",
    }
    if condition in BLANK_PREVIEWS:
        sequence = "You will see a blank screen, then the target dots, then a grid mask with many dots."
    elif condition in GRID_STIMULI:
        sequence = "You will see an empty grid, then the target dots, then a mask with many dots."
    else:
        sequence = (
            "The dark-blue end is the beginning, and the green end is the end.\n\n"
            "You will see the snake alone, then the marked snake, then a grid with many dots."
        )
    start = ('Preparing stimuli… You can read the instructions while you wait.\n'
             if preparing else f'SPACE: begin {PRACTICE_TRIALS} practice trials. ')
    return (
        f"{task[condition]}\n\n{sequence}\n\n"
        "Preview: 300 ms. Target: 50–400 ms. Mask: 400 ms.\n\n"
        "The red marker starts at a randomly selected number on each trial.\n"
        "When the response line appears, press a number from 1 to 9, or use "
        "LEFT / RIGHT to move the selector and SPACE to confirm. Take as long as you need.\n\n"
        f"{start}ESC: stop and save."
    )


def reference_grid(config):
    """Cover the stimulus circle with whole hexagons on a fixed lattice."""
    side = config['stimulus_px'] * shared.RADIUS / shared.CANVAS
    radius = config['display_area_radius_px']
    # Keep whole contextual grid and mask cells that may intersect the target circle.
    return [lattice_position(cell, side) for cell in lattice_cells(side, radius + side)]


def grid_capture_sizes(config, grid, logical_size):
    side = config['stimulus_px'] * shared.RADIUS / shared.CANVAS
    outline = config['cell_outline_logical_px']
    grid_size = (
        2 * math.ceil(max(abs(x) for x, _ in grid) + side + outline),
        2 * math.ceil(max(abs(y) for _, y in grid) + side + outline),
    )
    mask_size = grid_size[::-1]
    if any(needed >= available for needed, available in
           zip(map(max, grid_size, mask_size), logical_size)):
        raise ValueError('The full hexagonal mask does not fit the reporting window.')
    return grid_size, mask_size


def grid_edges(centers, vertices):
    """Return each edge once, including edges shared by two cells."""
    edges = set()
    for x, y in centers:
        corners = [(round(x + dx, 6), round(y + dy, 6)) for dx, dy in vertices]
        for start, end in zip(corners, corners[1:] + corners[:1]):
            edges.add(tuple(sorted((start, end))))
    return sorted(edges)


def rotate_mask_points(points):
    """Rotate centres or vertices 90 degrees clockwise in PsychoPy coordinates."""
    return [(y, -x) for x, y in points]


def grid_gradient_colors(edges, angle_deg):
    """Color each edge by the midpoint's projection along the gradient."""
    angle = math.radians(angle_deg)
    dx, dy = math.cos(angle), math.sin(angle)
    positions = [((a[0] + b[0]) * dx + (a[1] + b[1]) * dy) / 2 for a, b in edges]
    low, high = min(positions), max(positions)
    return [shared.gradient((position - low) / (high - low)) for position in positions]


def scatter_cells(rng, eligible, neighbors, count):
    selected = []
    blocked = set()
    for cell in rng.sample(eligible, len(eligible)):
        if cell not in blocked:
            selected.append(cell)
            blocked.update(neighbors[cell])
            if len(selected) == count:
                break
    return sorted(selected)


def ordered_cells(rng, start, neighbors, count):
    path = [start]
    blocked = set(path)
    while len(path) < count:
        # The next cell may touch the current end but no earlier cell.
        candidates = sorted(neighbors[path[-1]] - blocked)
        if not candidates:
            break
        blocked.update(neighbors[path[-1]])
        path.append(rng.choice(candidates))
    return path


def grid_plan(seed, condition, config, grid, stage, attempt):
    order_seed = report.seed_for(seed, condition, stage + '-order', attempt)
    placement_seed = report.seed_for(seed, condition, stage + '-placement', attempt)
    rng = random.Random(placement_seed)
    counts = report.shuffled_ranks(config, stage, random.Random(order_seed))
    side = config['stimulus_px'] * shared.RADIUS / shared.CANVAS
    dot_outer_radius = side * config['marker_scale'] + config['marker_outline_logical_px'] / 2
    eligible = [i for i, center in enumerate(grid)
                if math.hypot(*center) + dot_outer_radius <= config['display_area_radius_px']]
    if len(eligible) < max(counts):
        raise ValueError('The stimulus area cannot fit the requested target dot counts.')
    # Edge-sharing hexagons are one lattice step apart. Allow for roundoff.
    adjacent_distance = math.sqrt(3) * side * 1.01
    neighbors = {
        i: {j for j in eligible if math.dist(grid[i], grid[j]) <= adjacent_distance}
        for i in eligible
    }

    ordered = condition in ORDERED_CONDITIONS
    # All starts use the same fixed lattice and the same eligible central cells
    # as the snake generator.
    starts = [i for i in eligible if math.hypot(*grid[i]) <= config['start_radius_px']]
    if ordered and not starts:
        raise ValueError('No eligible central start cells.')
    choose_cells = ordered_cells if ordered else scatter_cells
    occurrences, trials = Counter(), []
    for index, count in enumerate(counts, 1):
        start_or_domain = rng.choice(starts) if ordered else eligible
        for _ in range(100):
            selected = choose_cells(rng, start_or_domain, neighbors, count)
            if len(selected) == count:
                break
        else:
            raise ValueError(f'The stimulus area cannot fit the requested arrangement of {count} target dots.')
        occurrences[count] += 1
        trials.append(dict(stage=stage, block_index=0, practice_attempt=attempt,
                           trial_index=index, rank=count, rank_occurrence=occurrences[count],
                           order_seed=order_seed, placement_seed=placement_seed,
                           dot_count=count, target_dot_cells=selected))
    return trials


def assign_selection_starts(trials, seed, condition, stage, attempt):
    """Shuffle an equal-frequency response-start schedule for this block."""
    rng = random.Random(report.seed_for(seed, condition, stage + '-response-start', attempt))
    positions = list(range(1, 10))
    repeats, remainder = divmod(len(trials), len(positions))
    starts = positions * repeats + rng.sample(positions, remainder)
    rng.shuffle(starts)
    for trial, start in zip(trials, starts, strict=True):
        trial['selection_start'] = start


def build_plan(seed, condition, config, grid, stage='test', attempt=0, used_layouts=None):
    if condition in (SCATTER, DOTS_ONLY):
        trials = grid_plan(seed, condition, config, grid, stage, attempt)
    else:
        trials = report.build_plan(seed, condition, config, stage, attempt, used_layouts)
        if condition in ORDERED_CONDITIONS:
            # Convert the selected snake prefix to exactly the same grid cells.
            index_by_cell = {cell:i for i,cell in enumerate(lattice_cells(
                config['angular_display']['hexagon_side_logical_px'],
                config['display_area_radius_px'] + config['angular_display']['hexagon_side_logical_px']))}
            for trial in trials:
                trial['dot_count'] = trial['rank']
                trial['target_dot_cells'] = [index_by_cell[tuple(cell)]
                                              for cell in trial['layout_coordinates'][:trial['rank']]]
    duration_rng = random.Random(report.seed_for(seed, condition, stage + '-duration', attempt))
    if condition in GRID_PREVIEWS:
        # Preserve the pilot's seeded target gradients after removing the mask gradient.
        exclusion_rng = random.Random(report.seed_for(seed, condition, stage + '-mask-angle', attempt))
        beehive_rng = random.Random(report.seed_for(seed, condition, stage + '-beehive-angle', attempt))
    if stage == 'test':
        durations_by_rank = {}
        for rank in config['ranks']:
            durations = list(TARGET_MS) * (config['trials_per_rank'] // len(TARGET_MS))
            duration_rng.shuffle(durations)
            durations_by_rank[rank] = durations
        durations = [durations_by_rank[trial['rank']].pop() for trial in trials]
    else:
        repeats, extra = divmod(len(trials), len(TARGET_MS))
        durations = list(TARGET_MS) * repeats + duration_rng.sample(TARGET_MS, extra)
        duration_rng.shuffle(durations)

    all_mask_cells = list(range(len(grid)))
    for trial, target_ms in zip(trials, durations, strict=True):
        trial.update(preview_ms=PREVIEW_MS, target_ms=target_ms, mask_ms=config['mask_ms'],
                     mask_dot_cells=all_mask_cells.copy())
        if condition in GRID_PREVIEWS:
            excluded_angle = exclusion_rng.choice(GRID_GRADIENT_ANGLES)
            trial['beehive_gradient_angle_deg'] = beehive_rng.choice(
                [angle for angle in GRID_GRADIENT_ANGLES if angle != excluded_angle])
        if condition not in GRID_STIMULI:
            trial['marked_compartments'] = shared.marked_cells(condition, trial['rank'])
            centers = shared.geometry(config, trial['layout_coordinates'])[0]
            points = [centers[rank-1] for rank in trial['marked_compartments']]
            trial['start_position_px'] = centers[0]
            trial['endpoint_position_px'] = centers[trial['rank']-1]
        else:
            points = [grid[i] for i in trial['target_dot_cells']]
            trial['start_position_px'] = points[0] if condition in ORDERED_CONDITIONS else None
            trial['endpoint_position_px'] = points[-1] if condition in ORDERED_CONDITIONS else None
        trial['target_dot_positions_px'] = points
        validate_trial_geometry(condition, config, grid, trial)
    assign_selection_starts(trials, seed, condition, stage, attempt)
    return trials


def validate_trial_geometry(condition, config, grid, trial):
    """Check all hard spatial constraints on the same centres used for drawing."""
    side = config['stimulus_px'] * shared.RADIUS / shared.CANVAS
    dot_radius = side * config['marker_scale'] + config['marker_outline_logical_px']/2
    points = trial['target_dot_positions_px']
    expected_count = 1 if condition == 'O' else trial['rank']
    if len(points) != expected_count or len(set(map(tuple, points))) != expected_count:
        raise ValueError('Invalid visible target dot count.')
    if any(math.hypot(*p) + dot_radius > config['display_area_radius_px'] + 1e-8 for p in points):
        raise ValueError('A target dot extends beyond the stimulus circle.')
    start = trial['start_position_px']
    if condition not in (SCATTER, DOTS_ONLY):
        if start is None or math.hypot(*start) > config['start_radius_px'] + 1e-8:
            raise ValueError('Start lies outside the central region.')
    if condition in GRID_STIMULI:
        for i, first in enumerate(points):
            for j, second in enumerate(points[i+1:], i+1):
                adjacent = math.dist(first, second) <= math.sqrt(3)*side*1.01
                if adjacent != (condition in ORDERED_CONDITIONS and j == i+1):
                    raise ValueError('Invalid adjacency in target dots.')
    else:
        shared.check_geometry(config, [trial['layout_coordinates']],
                              (config['snake_panel_width_px'],config['snake_panel_height_px']))


class Selection(report.Selection):
    def __init__(self, onset, start):
        super().__init__(onset, start)
        self.confirmation_key = ''

    def process(self, stamp, key):
        if stamp < self.onset or self.confirmed_at is not None:
            return
        if key in DIGITS:
            self.value = int(key)
            self.confirmed_at = stamp
        else:
            super().process(stamp, key)
        if self.confirmed_at is not None:
            self.confirmation_key = key

    def score(self, rank, onset, offset):
        result = super().score(rank, onset, offset)
        result.update(response_key=self.confirmation_key, response_mode=RESPONSE_MODE)
        return result


PLAN_FIELDS = (
    'stage', 'block_index', 'practice_attempt', 'trial_index', 'rank', 'rank_occurrence',
    'order_seed', 'layout_stream_seed', 'layout_id', 'layout_seed', 'layout_sha256',
    'layout_coordinates', 'marked_compartments', 'preview_ms', 'target_ms', 'mask_ms', 'mask_dot_cells',
)
GRID_FIELDS = (
    'stage', 'block_index', 'practice_attempt', 'trial_index', 'rank', 'rank_occurrence',
    'order_seed', 'placement_seed', 'dot_count', 'target_dot_cells',
    'preview_ms', 'target_ms', 'mask_ms', 'mask_dot_cells',
)
POSITION_FIELDS = ('target_dot_positions_px', 'start_position_px', 'endpoint_position_px')
TIMING_FIELDS = (
    'preview_onset_s', 'target_onset_s', 'target_offset_s', 'mask_onset_s',
    'response_screen_onset_s', 'trial_end_s', 'actual_response_screen_ms',
    'preview_frames', 'target_frames', 'mask_frames', 'response_screen_frames',
    'actual_preview_ms', 'actual_target_ms', 'actual_mask_ms', 'refresh_hz',
    'long_frame_count', 'timing_deviation', 'flip_times',
)
RESULT_FIELDS = (
    'trial_status', 'response_mode', 'response_key',
    'response_value', 'response_timestamp_s', 'correct', 'signed_error',
    'absolute_error', 'omission', 'missing_response', 'rt_s', 'rt_stimulus_offset_s',
    'rt_stimulus_onset_s', 'rt_response_window_s', 'rt_response_screen_s',
    'selection_start', 'selection_final', 'navigation_key_count', 'selection_change_count',
    'minimum_moves_to_correct', 'selection_history', 'first_navigation_rt_s',
    'first_navigation_from_stimulus_s', 'first_navigation_from_offset_s',
    'key_events', 'premature_responses', 'additional_responses',
)


class Session(report.Session):
    def __init__(self, args, condition, config, seed, grid, trials):
        protocol = f'report-{condition}-restriction-4b-{config["spatial_optimization"]["strategy"]}'
        name = f"report-{condition}-restriction-4b-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
        self.path = args.output_dir / name
        self.path.mkdir(parents=True)
        self.condition, self.config, self.seed = condition, config, seed
        self.base = dict(participant=args.participant, session_id=name, task='reporting',
                         condition=condition, protocol_version=protocol, seed=seed)
        sources = [Path(__file__), report.ROOT / LAUNCHERS[condition],
                   args.config, report.ROOT / 'reporting_task.py',
                   report.ROOT / 'report_shared.py', report.ROOT / 'layouts.py',
                   report.ROOT / 'snake_layout.py', report.ROOT / 'stimulus_pool.py']
        if args.use_eyelink:
            sources.append(report.ROOT / 'reporting_eyelink.py')
        self.meta = dict(
            **self.base, configuration=config, status='preparing', demo=args.demo,
            formal_plan=trials, practice_plans=[], practice_decisions=[], layouts=[], blocks=[],
            reference_grid_centers_px=grid, mask_grid_centers_px=rotate_mask_points(grid),
            spatial_constraints=dict(target_radius_deg=config['display_area_radius_deg'],
                start_radius_deg=config['start_radius_deg'],
                lattice='Fixed screen-centred lattice shared by snakes and grid dots',
                coordinate_units='logical pixels; origin at screen centre; y positive up',
                contextual_grid_policy='Whole cells covering target circle; mask rotated 90 degrees'),
            backward_mask=dict(
                rotation_deg=90, rotation_direction='clockwise', rotation_center_px=(0, 0),
                outline_rgb255=MASK_OUTLINE_RGB255, background_rgb255=config['background_rgb255'],
                dot_rgb255=(0, 0, 0), dot_placement='one centred dot per mask cell',
            ),
            rt_definition='rt_s: confirmation timestamp minus actual target offset (mask onset).',
            response_mode=RESPONSE_MODE, response_deadline_s=None,
            response_start_policy='Seeded shuffled equal-frequency positions 1–9 per block',
            source_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
        )
        if condition in stimulus_pool.ORDERED:
            self.meta['candidate_bank'] = stimulus_pool.bank_metadata(config)
        if condition in GRID_STIMULI:
            self.meta.update(stimulus_type=GRID_STIMULI[condition], grid_cell_index_base=0,
                             target_dot_cells_order='path' if condition in ORDERED_CONDITIONS else 'grid_index')
        angle_fields = ()
        if condition in GRID_PREVIEWS:
            self.meta['beehive_gradient'] = dict(
                phases=['preview', 'target'], color_stops_rgb255=COLOR_STOPS,
                angles_deg=GRID_GRADIENT_ANGLES, angle_convention='0° left to right, 90° bottom to top',
                randomization='One shared direction per trial, with the pilot seed sequence preserved',
            )
            angle_fields = ('beehive_gradient_angle_deg',)
        self.rows = []
        self.handle = (self.path / 'trials.csv').open('w', newline='')
        plan_fields = GRID_FIELDS if condition in GRID_STIMULI else PLAN_FIELDS
        if condition in ORDERED_CONDITIONS:
            plan_fields = tuple(f for f in plan_fields if f != 'placement_seed') + (
                'layout_stream_seed','layout_id','layout_seed','layout_sha256','layout_coordinates')
        if condition in stimulus_pool.ORDERED:
            plan_fields += ('assigned_goal_cell','endpoint_mismatch_deg','profile_band')
        self.writer = csv.DictWriter(self.handle, fieldnames=(
            *self.base, *plan_fields, *angle_fields, *POSITION_FIELDS, *TIMING_FIELDS, *RESULT_FIELDS,
        ))
        self.writer.writeheader()
        self.handle.flush()
        self.register_trials(trials)

    def register_trials(self, trials):
        if self.condition in GRID_STIMULI:
            self.save()
        else:
            super().register_trials(trials)

    def finish(self):
        completed = [row for row in self.rows
                     if row['stage'] == 'test' and row['trial_status'] == 'completed']
        self.meta['test_summary_by_target_ms'] = {
            str(ms): report.summarize([row for row in completed if row['target_ms'] == ms])
            for ms in TARGET_MS
        }
        super().finish()


class Presenter(report.Presenter):
    def __init__(self, args, config, session):
        super().__init__(args, config, session.condition, session)
        self.eyelink = None
        self.mask_image = None
        self.prompt.text = PROMPTS[session.condition]
        self.help_arrows = []
        self.scale_help.text = '1–9: answer     LEFT / RIGHT: move     SPACE: confirm'
        session.meta.update(
            fixation_policy='No fixation cross and no inter-trial interval.',
            response_display='1–9 line. Number key answers directly, or arrows move and SPACE confirms.',
            timed_phase_frames={
                'preview': self.frames(PREVIEW_MS), 'mask': self.frames(config['mask_ms']),
                'target_by_ms': {ms: self.frames(ms) for ms in TARGET_MS},
            },
        )
        session.save()

    def frames(self, milliseconds):
        return max(1, round(milliseconds * self.hz / 1000))

    def capture(self, stimuli, size):
        width, height = (side / screen for side, screen in zip(size, self.logical_size))
        self.win.clearBuffer()
        capture = self.visual.BufferImageStim(
            self.win, buffer='back', rect=(-width, height, width, -height),
            stim=stimuli, interpolate=False, autoLog=False,
        )
        pixels = capture.image.copy()
        del capture
        image = self.visual.ImageStim(
            self.win, image=pixels, units='pix', size=size, interpolate=False, autoLog=False,
        )
        image.draw()
        self.win.clearBuffer()
        return image

    def prepare_trials(self, trials):
        # A repeat practice block replaces only practice textures.
        stages = {trial['stage'] for trial in trials}
        for key in list(self.cache):
            if key[0] in stages:
                del self.cache[key]
        gc.collect()
        self.prepare_response_scale()
        config = self.config
        grid = self.session.meta['reference_grid_centers_px']
        _, vertices, scale = shared.geometry(config, [(0, 0)])
        side = shared.RADIUS * scale
        outline = config['cell_outline_framebuffer_px']
        size = (config['snake_panel_width_px'], config['snake_panel_height_px'])
        grid_size, mask_size = grid_capture_sizes(config, grid, self.logical_size)

        def cell(position, color):
            return self.visual.ShapeStim(
                self.win, vertices=vertices, pos=position, fillColor=(255, 255, 255),
                lineColor=color, colorSpace='rgb255', lineWidth=outline, closeShape=True, autoLog=False,
            )

        def dot(position):
            return self.visual.Circle(
                self.win, pos=position, radius=side * config['marker_scale'], edges=128,
                fillColor=(0, 0, 0), lineColor=(0, 0, 0), colorSpace='rgb255',
                lineWidth=config['marker_outline_framebuffer_px'], autoLog=False,
            )

        def border(start, end, color):
            return self.visual.Line(self.win, start=start, end=end, units='pix',
                                    fillColor=None, lineColor=color, colorSpace='rgb255',
                                    lineWidth=outline, autoLog=False)

        if self.mask_image is None:
            mask_grid = self.session.meta['mask_grid_centers_px']
            mask_edges = grid_edges(mask_grid, rotate_mask_points(vertices))
            borders = [border(start, end, MASK_OUTLINE_RGB255) for start, end in mask_edges]
            self.mask_image = self.capture([*borders, *(dot(pos) for pos in mask_grid)], mask_size)

        grid_bases = {}
        if self.session.condition in GRID_PREVIEWS:
            white_cells = [cell(pos, None) for pos in grid]
            edges = grid_edges(grid, vertices)
            for angle in sorted({trial['beehive_gradient_angle_deg'] for trial in trials}):
                self.input.poll()
                colors = grid_gradient_colors(edges, angle)
                borders = [border(start, end, color)
                           for (start, end), color in zip(edges, colors, strict=True)]
                grid_bases[angle] = self.capture(white_cells + borders, grid_size)
        if self.session.condition in GRID_STIMULI:
            grid_dots = [dot(pos) for pos in grid]
        rendered = self.session.meta.setdefault('rendered_layouts', {})
        for trial in trials:
            self.input.poll()
            stage, index = trial['stage'], trial['trial_index']
            if self.session.condition in GRID_STIMULI:
                target_dots = [grid_dots[i] for i in trial['target_dot_cells']]
                target_base = []
                if self.session.condition in GRID_PREVIEWS:
                    target_grid = grid_bases[trial['beehive_gradient_angle_deg']]
                    self.cache[stage, index, 'preview'] = target_grid
                    target_base.append(target_grid)
                self.cache[stage, index, 'target'] = self.capture(target_base + target_dots, grid_size)
            else:
                centers, _, _ = shared.geometry(config, trial['layout_coordinates'])
                cells = [cell(pos, shared.gradient(i / (len(centers) - 1)))
                         for i, pos in enumerate(centers)]
                self.cache[stage, index, 'preview'] = self.capture(cells, size)
                target_dots = [dot(pos) for pos in trial['target_dot_positions_px']]
                self.cache[stage, index, 'target'] = self.capture(cells + target_dots, size)
                rendered[trial['layout_id']] = dict(cell_centers_px=centers, vertices_local_px=vertices)
        self.session.save()

    def draw(self, phase, trial):
        if phase == 'preview' and self.session.condition in BLANK_PREVIEWS:
            return  # The window's background is the preview.
        if phase == 'mask':
            self.mask_image.draw()
        elif phase in TIMED_PHASES:
            self.cache[trial['stage'], trial['trial_index'], phase].draw()
        elif phase == RESPONSE:
            super().draw(phase, trial)

    def close(self):
        self.mask_image = None
        super().close()

    def flip_phase(self, phase):
        if self.eyelink is not None:
            self.win.callOnFlip(self.eyelink.mark_phase, phase)
        return self.win.flip()

    def block(self, trials):
        active = pending = None
        records = []
        gc_was_enabled = gc.isenabled()
        gc.collect()
        gc.disable()

        def record_boundary(state, end, status='completed'):
            state['events'].extend(self.input.before(end))
            records.append((state, end, status))

        try:
            for trial in trials:
                self.input.poll()
                if self.eyelink is not None:
                    self.eyelink.start_trial(trial)
                self.draw('preview', trial)
                start = self.flip_phase('preview')
                if pending is None:
                    self.input.before(start)
                else:
                    record_boundary(pending, start)
                    pending = None
                active = dict(trial=trial, stamps={'preview': start}, flips=[('preview', start)],
                              events=[], selector=None)
                for phase in TIMED_PHASES:
                    # The first preview frame already marks this trial boundary.
                    for frame in range(int(phase == 'preview'), self.frames(trial[phase + '_ms'])):
                        self.collect(active)
                        self.draw(phase, trial)
                        flip = self.flip_phase(phase) if frame == 0 else self.win.flip()
                        active['flips'].append((phase, flip))
                        if frame == 0:
                            active['stamps'][phase] = flip
                self.selected_value = trial['selection_start']
                self.collect(active)
                self.draw(RESPONSE, trial)
                screen = self.flip_phase(RESPONSE)
                active['stamps'][RESPONSE] = screen
                active['flips'].append((RESPONSE, screen))
                active['selector'] = Selection(screen, self.selected_value)
                while active['selector'].confirmed_at is None:
                    self.collect(active)
                    self.selected_value = active['selector'].value
                    if active['selector'].confirmed_at is None:
                        self.draw(RESPONSE, trial)
                        active['flips'].append((RESPONSE, self.win.flip()))
                pending, active = active, None
                if self.eyelink is not None:
                    self.eyelink.end_trial()
            self.input.poll()
            if pending is not None:
                record_boundary(pending, self.win.flip())
        except BaseException:
            if active is not None:
                record_boundary(active, self.core.getTime(), 'interrupted')
            elif pending is not None:
                record_boundary(pending, self.core.getTime())
            raise
        finally:
            if gc_was_enabled:
                gc.enable()
            for record in records:
                self.complete_row(*record)

    def complete_row(self, active, end, status):
        trial, stamps, flips = (active[key] for key in ('trial', 'stamps', 'flips'))
        target, mask, screen = (stamps.get(phase) for phase in ('target', 'mask', RESPONSE))
        selection = active['selector'] or Selection(float('inf'), trial['selection_start'])
        events = []
        seen_confirmation = False
        for stamp, key in sorted(active['events'], key=lambda event: event[0]):
            if not stamps['preview'] <= stamp < end or key == 'escape':
                continue
            phase = next(name for name, onset in reversed(stamps.items()) if stamp >= onset)
            role = 'ignored_key'
            if key in RESPONSE_KEYS:
                if phase != RESPONSE:
                    role = 'premature'
                elif seen_confirmation:
                    role = 'additional'
                elif key in ('left', 'right'):
                    role = 'navigation'
                elif (stamp, key) == (selection.confirmed_at, selection.confirmation_key):
                    role = 'confirmation'
                    seen_confirmation = True
            events.append(dict(timestamp_s=stamp, key=key, phase=phase, role=role))

        row = dict(trial, trial_status=status,
                   preview_onset_s=stamps['preview'], target_onset_s=target, target_offset_s=mask,
                   mask_onset_s=mask, response_screen_onset_s=screen, trial_end_s=end,
                   actual_response_screen_ms=(end - screen) * 1000 if screen is not None else '',
                   refresh_hz=self.hz, flip_times=json.dumps(flips),
                   key_events=json.dumps(events))
        row.update(selection.score(trial['rank'], target, mask))
        for field in ('layout_coordinates', 'marked_compartments', 'mask_dot_cells', 'target_dot_cells', 'assigned_goal_cell', *POSITION_FIELDS):
            if field in row:
                row[field] = json.dumps(row[field])
        for role in ('premature', 'additional'):
            row[role + '_responses'] = json.dumps([event for event in events if event['role'] == role])
        times = [stamp for _, stamp in flips]
        if status == 'completed':
            times.append(end)
        row['long_frame_count'] = sum(b - a > 1.5 / self.hz for a, b in zip(times, times[1:]))
        row['response_screen_frames'] = sum(name == RESPONSE for name, _ in flips)
        for phase, next_phase in zip(TIMED_PHASES, ('target', 'mask', RESPONSE)):
            row[phase + '_frames'] = sum(name == phase for name, _ in flips)
            row['actual_' + phase + '_ms'] = (
                (stamps[next_phase] - stamps[phase]) * 1000 if next_phase in stamps else ''
            )
        row['timing_deviation'] = int(bool(row['long_frame_count']))
        self.session.write_trial(row)


def practice(presenter, session, used_layouts, formal_trials):
    attempt = 0
    while True:
        attempt += 1
        presenter.page(instructions(session.condition, preparing=True), wait_keys=None)
        trials = build_plan(session.seed, session.condition, session.config,
                            session.meta['reference_grid_centers_px'],
                            'practice', attempt, used_layouts)
        session.meta['practice_plans'].append(trials)
        session.meta['status'] = 'practice'
        session.start_block(trials)
        to_prepare = [*formal_trials, *trials] if attempt == 1 else trials
        presenter.prepare_trials(to_prepare)
        presenter.page(instructions(session.condition))
        presenter.block(trials)
        answer = presenter.page(
            'Do you understand the task?\n\nSPACE: begin formal trials.\n'
            'N: review instructions and practise again.', ('space', 'n'),
        )
        session.meta['practice_decisions'].append(dict(attempt=attempt, answer=answer))
        session.save()
        if answer == 'space':
            return


def main(condition):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--participant', default='preview')
    parser.add_argument('--seed', type=int)
    parser.add_argument('--config', type=Path, default=report.ROOT.parent / 'configs' / 'report_config.json')
    parser.add_argument('--output-dir', type=Path, default=report.ROOT.parent / 'data')
    parser.add_argument('--fullscreen', action='store_true')
    parser.add_argument('--mask-ms', type=float, default=MASK_MS, help='Restriction mask duration (400 ms).')
    parser.add_argument('--viewing-distance-cm', type=float)
    parser.add_argument('--display-area-radius-deg', type=float)
    parser.add_argument('--demo', action='store_true', help='Use four formal trials, one per exposure.')
    parser.add_argument('--check', action='store_true', help='Validate the trial plan without opening a window.')
    parser.add_argument('--use-eyelink', action='store_true',
                        help='Calibrate and record EyeLink gaze to EDF using exptools2 (requires fullscreen).')
    parser.add_argument('--eyelink-settings', type=Path,
                        help='Optional lab YAML overrides for the installed exptools2 EyeLink defaults.')
    args = parser.parse_args()
    if not args.participant.strip():
        parser.error('Participant ID must not be blank.')
    if args.mask_ms != MASK_MS:
        parser.error('Restriction protocol requires a 400 ms mask.')
    if args.use_eyelink and not (args.fullscreen or args.check):
        parser.error('--use-eyelink requires --fullscreen to align gaze and display coordinates.')
    if args.eyelink_settings is not None and not args.use_eyelink:
        parser.error('--eyelink-settings requires --use-eyelink.')
    try:
        config = report.angular_display_config(
            report.configure_display(report.load_config(args.config), args.check),
            args.viewing_distance_cm,
            radius_deg=args.display_area_radius_deg,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if 'cell_outline_logical_px' not in config:
        parser.error('The display configuration must define snake_display.')
    config.update(mask_ms=args.mask_ms, preview_ms=PREVIEW_MS, target_durations_ms=TARGET_MS,
                  practice_trials=PRACTICE_TRIALS)
    seed = args.seed if args.seed is not None else random.SystemRandom().getrandbits(32)
    grid = reference_grid(config)
    try:
        grid_capture_sizes(config, grid, config['display_profile']['logical_resolution_px'])
    except ValueError as exc:
        parser.error(str(exc))
    used_layouts = set()
    try:
        trials = build_plan(seed, condition, config, grid, used_layouts=used_layouts)
    except ValueError as exc:
        parser.error(str(exc))
    if args.check:
        assert len(trials) == 180
        assert Counter((trial['rank'], trial['target_ms']) for trial in trials) == {
            (rank, ms): 5 for rank in config['ranks'] for ms in TARGET_MS
        }
        assert Counter(trial['selection_start'] for trial in trials) == {n: 20 for n in range(1, 10)}
        print('PASS: each response marker start position 1–9 occurs 20 times.')
        if condition in GRID_STIMULI:
            side = config['stimulus_px'] * shared.RADIUS / shared.CANVAS
            adjacent_distance = math.sqrt(3) * side * 1.01
            for trial in trials:
                cells = trial['target_dot_cells']
                assert len(set(cells)) == trial['dot_count'] == trial['rank']
                for i, first in enumerate(cells):
                    for j, second in enumerate(cells[i + 1:], i + 1):
                        adjacent = math.dist(grid[first], grid[second]) <= adjacent_distance
                        assert adjacent == (condition in ORDERED_CONDITIONS and j == i + 1)
            print(f'PASS: 180 grid trials, five per dot count and target duration. Seed: {seed}')
        else:
            assert len(used_layouts) == 180
            print(f'PASS: 180 unique snakes, five trials per rank and target duration. Seed: {seed}')
        practice_trials = build_plan(seed, condition, config, grid, 'practice', 1, used_layouts)
        assert len(practice_trials) == PRACTICE_TRIALS
        assert sorted(Counter(t['selection_start'] for t in practice_trials).values()) == [1]*8 + [2]
        assert {trial['rank'] for trial in practice_trials} == set(config['ranks'])
        assert sorted(Counter(trial['target_ms'] for trial in practice_trials).values()) == [2, 2, 3, 3]
        assert all(trial['mask_dot_cells'] == list(range(len(grid)))
                   for trial in trials + practice_trials)
        print(f'PASS: {PRACTICE_TRIALS} practice trials per attempt.')
        if condition in GRID_PREVIEWS:
            assert all(trial['beehive_gradient_angle_deg'] in GRID_GRADIENT_ANGLES
                       for trial in trials + practice_trials)
            print('PASS: preview and target share the pilot gradient.')
        print(f'{PREVIEW_MS} ms preview → mixed target duration → {args.mask_ms:g} ms mask '
              f'(90° clockwise, white outlines, all {len(grid)} cells marked) → self-paced response.')
        return
    if args.demo:
        # Keep a rank-4 example and preserve the shuffled order of durations.
        example = next(trial for trial in trials if trial['rank'] == 4)
        demos = {example['target_ms']: example}
        for trial in trials:
            demos.setdefault(trial['target_ms'], trial)
        trials = sorted(demos.values(), key=lambda trial: trial['trial_index'])
        for index, trial in enumerate(trials, 1):
            trial['trial_index'] = index
        assign_selection_starts(trials, seed, condition, 'demo', 0)
    session = Session(args, condition, config, seed, grid, trials)
    presenter = Presenter.__new__(Presenter)
    cocoa = ExitStack()
    try:
        session.meta['legacy_cocoa_text_input_suspended'] = cocoa.enter_context(
            suspend_legacy_cocoa_text_input())
        presenter.__init__(args, config, session)
        recording = nullcontext()
        if args.use_eyelink:
            from reporting_eyelink import EyeLinkRecording
            recording = EyeLinkRecording(presenter.win, presenter.core, session, args.eyelink_settings)
        with recording as presenter.eyelink:
            practice(presenter, session, used_layouts, trials)
            session.meta['status'] = 'test'
            session.start_block(trials)
            presenter.block(trials)
        session.meta['status'] = 'completed'
        session.save()
        presenter.page('Finished. Thank you.\n\nSPACE: close. ESC: close.')
    except shared.AbortExperiment:
        if session.meta['status'] != 'completed':
            session.meta['status'] = 'aborted'
    except BaseException as exc:
        session.meta.update(status='error', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        try:
            with cocoa:
                presenter.close()
        finally:
            session.finish()
        print('Results:', session.path)
