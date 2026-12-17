#!/usr/bin/env python3
"""Generate and optionally display one Step 4B2 target; no experiment phases.

The local Step 4B2 planner is reused with explicitly calibrated preview-only
geometry. The experimental configuration and source code are never edited.
"""
import argparse
import json
import math
from pathlib import Path
import random
import secrets
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCE = ROOT
DEFAULT_MONITOR_CONFIG = ROOT / 'configs/report_config.json'
CONDITIONS = ('O', 'C', 'S', 'H', 'D', 'K')
ORDERED = ('O', 'C', 'H', 'K')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--condition', type=int, choices=range(1, 7), required=True)
    parser.add_argument('--value', '--rank', type=int, choices=range(1, 10), default=5,
                        help='Target rank or dot count (default: 5).')
    parser.add_argument('--duration-ms', '--duration', type=float, default=400,
                        help='Target presentation time; rounded to whole refresh frames.')
    parser.add_argument('--display-radius-deg', '--area-radius', type=float, default=2,
                        help='Stimulus region radius. All cell and marker sizes scale with this radius.')
    parser.add_argument('--start-radius-deg', '--start-radius', type=float, default=0.5,
                        help='Central start-cell centre radius (conditions 1, 2, 4, 6).')
    parser.add_argument('--prefix-radius-deg', '--prefix-radius', type=float, default=1,
                        help='Radius of all first-nine centres (conditions 1, 2, 4, 6).')
    parser.add_argument('--source-root', type=Path, default=DEFAULT_SOURCE,
                        help='Step 4B2 code folder containing reporting/ and configs/.')
    parser.add_argument('--config', type=Path, help='Monitor configuration JSON (default: project configs/report_config.json).')
    parser.add_argument('--screen', type=int, choices=[0, 1], help='Screen index, default from config.')
    parser.add_argument('--screen-size-cm', type=float, nargs=2, metavar=('WIDTH', 'HEIGHT'))
    parser.add_argument('--viewing-distance-cm', type=float)
    parser.add_argument('--resolution-px', type=int, nargs=2, metavar=('WIDTH', 'HEIGHT'),
                        help='Offline image resolution; live display reads the selected monitor.')
    parser.add_argument('--seed', type=int, help='Trial seed; omitted means random.')
    parser.add_argument('--image-only', action='store_true', help='Save the PNG without opening a PsychoPy window.')
    parser.add_argument('--show-boundaries', action='store_true',
                        help='Save an additional annotated PNG with 0.5/1/2° (or requested) boundaries; live target stays clean.')
    parser.add_argument('--output', type=Path, help='Path of target PNG. Default: outputs/4b2_targets/.')
    return parser.parse_args()


def configured_geometry(args, base, resolution):
    """Use the same visual-angle conversion as the formal planner, with flexible radii."""
    area, start, prefix = args.display_radius_deg, args.start_radius_deg, args.prefix_radius_deg
    if not all(math.isfinite(v) for v in (area, start, prefix, args.duration_ms)):
        raise ValueError('Radii and duration must be finite.')
    if not 0 < start <= prefix <= area < 90:
        raise ValueError('Require 0 < start radius <= prefix radius <= display radius < 90 degrees.')
    if args.duration_ms <= 0:
        raise ValueError('Duration must be positive.')
    screen = base['screen'] if args.screen is None else args.screen
    profile = dict(base['screens'][str(screen)])
    if args.screen_size_cm is not None:
        profile['screen_size_cm'] = args.screen_size_cm
    if args.viewing_distance_cm is not None:
        profile['viewing_distance_cm'] = args.viewing_distance_cm
    profile['logical_resolution_px'] = list(resolution)
    physical = profile.get('screen_size_cm')
    distance = profile.get('viewing_distance_cm')
    if (not physical or len(physical) != 2 or not all(math.isfinite(x) and x > 0 for x in physical)
            or distance is None or not math.isfinite(distance) or distance <= 0
            or min(resolution) <= 0):
        raise ValueError('Set positive monitor width, height, viewing distance and resolution.')
    pixels_per_cm = min(px / cm for px, cm in zip(resolution, physical))
    radius_cm = distance * math.tan(math.radians(area))
    radius_px = radius_cm * pixels_per_cm
    if 2 * radius_px >= min(resolution):
        raise ValueError('The requested display area does not fit the screen.')
    # Scale the existing calibrated Step 4B2 angular cell and line dimensions.
    dimensions = dict(base['snake_display'])
    ratio = area / dimensions['area_radius_deg']
    for key in ('hexagon_side_deg', 'hexagon_outline_deg', 'marker_outline_deg'):
        dimensions[key] *= ratio
    dimensions['area_radius_deg'] = area
    lengths_px = {key: 2 * distance * pixels_per_cm * math.tan(math.radians(dimensions[key] / 2))
                  for key in ('hexagon_side_deg', 'hexagon_outline_deg', 'marker_outline_deg')}
    start_px = distance * pixels_per_cm * math.tan(math.radians(start))
    optimization = dict(base['spatial_optimization'], strategy='profile_balanced', prefix_radius_deg=prefix)
    from snake_layout import CANVAS, RADIUS
    angular = dict(profile=profile, radius_deg=area, radius_cm=radius_cm,
                   render_radius_logical_px=radius_px, start_radius_deg=start,
                   start_radius_logical_px=start_px,
                   hexagon_side_logical_px=lengths_px['hexagon_side_deg'],
                   **{key: dimensions[key] for key in lengths_px})
    return dict(base, screen=screen, screen_size_cm=physical, display_profile=profile,
                snake_display=dimensions, spatial_optimization=optimization,
                start_radius_deg=start, start_radius_px=start_px,
                display_area_radius_deg=area, display_area_radius_px=radius_px,
                snake_panel_width_px=2 * radius_px, snake_panel_height_px=2 * radius_px,
                stimulus_px=CANVAS * lengths_px['hexagon_side_deg'] / RADIUS,
                cell_outline_logical_px=lengths_px['hexagon_outline_deg'],
                marker_outline_logical_px=lengths_px['marker_outline_deg'], angular_display=angular)


def check_prefix_feasibility(config):
    """Reject geometrically impossible prefixes before starting a 40,000-path bank."""
    import layouts
    import snake_layout
    eligible, starts = layouts.snake_domain(config)
    profile = config['display_profile']
    side = config['angular_display']['hexagon_side_logical_px']
    sx, sy = [cm / px for px, cm in zip(profile['logical_resolution_px'], profile['screen_size_cm'])]
    distance = profile['viewing_distance_cm']
    prefix_radius = config['spatial_optimization']['prefix_radius_deg']
    def inside(cell):
        x, y = snake_layout.lattice_position(cell, side)
        return math.degrees(math.atan(math.hypot(x*sx, y*sy) / distance)) <= prefix_radius
    domain = {cell for cell in eligible if inside(cell)}
    if len(domain) < 9 or not set(starts) <= domain:
        raise ValueError('The requested prefix region cannot contain all nine legal cell centres.')
    def extend(path, occupied):
        if len(path) == 9:
            return True
        for cell in snake_layout.neighbors(path[-1]) & domain - occupied:
            if snake_layout.neighbors(cell) & occupied == {path[-1]}:
                if extend(path + [cell], occupied | {cell}):
                    return True
        return False
    for start in starts:
        if not extend([start], {start}):
            raise ValueError('At least one legal central start cannot produce a nine-cell induced path. '
                             'Increase the prefix radius or reduce the display radius / cell size.')


def target_plan(config, condition, value, seed):
    import masked_reporting as task
    import report_shared as shared
    grid = task.reference_grid(config)
    if condition in ORDERED:
        check_prefix_feasibility(config)
    if condition in task.GRID_PREVIEWS:
        # Only the target grid needs to fit for this preview; check its actual footprint.
        side = config['angular_display']['hexagon_side_logical_px']
        margin = side + config['cell_outline_logical_px']
        size = config['display_profile']['logical_resolution_px']
        if any(2 * (max(abs(p[i]) for p in grid) + margin) >= size[i] for i in range(2)):
            raise ValueError('The full contextual grid does not fit the screen.')
    # Generate a complete formal block, retaining Step 4B2 start/profile balance.
    # Choose one already-planned trial at the requested value without extra screening.
    trials = task.build_plan(seed, condition, config, grid, used_layouts=set())
    trial = random.Random(seed ^ 0x4B2).choice([p for p in trials if p['rank'] == value])
    task.validate_trial_geometry(condition, config, grid, trial)
    return grid, trial


def draw_target(config, condition, grid, trial, boundaries=False):
    from PIL import Image, ImageDraw
    import masked_reporting as task
    import report_shared as shared
    width, height = config['display_profile']['logical_resolution_px']
    supersample = 3
    ss = supersample
    canvas = Image.new('RGB', (width * ss, height * ss), tuple(config['background_rgb255']))
    draw = ImageDraw.Draw(canvas)
    _, vertices, scale = shared.geometry(config, [(0, 0)])
    side = shared.RADIUS * scale
    outline = max(1, round(config['cell_outline_logical_px'] * ss))
    def xy(position):
        return ((width/2 + position[0])*ss, (height/2 - position[1])*ss)
    def polygon(center):
        x, y = center
        return [xy((x+dx, y+dy)) for dx, dy in vertices]
    if condition in ('O', 'C'):
        centers, _, _ = shared.geometry(config, trial['layout_coordinates'])
        for i, center in enumerate(centers):
            corners = polygon(center)
            draw.polygon(corners, fill='white')
            draw.line(corners + [corners[0]], fill=shared.gradient(i/(len(centers)-1)), width=outline, joint='curve')
    elif condition in task.GRID_PREVIEWS:
        for center in grid:
            draw.polygon(polygon(center), fill='white')
        edges = task.grid_edges(grid, vertices)
        colors = task.grid_gradient_colors(edges, trial['beehive_gradient_angle_deg'])
        for (start, end), color in zip(edges, colors, strict=True):
            draw.line([xy(start), xy(end)], fill=color, width=outline)
    dot_radius = (side * config['marker_scale'] + config['marker_outline_logical_px']/2)*ss
    for point in trial['target_dot_positions_px']:
        x, y = xy(point)
        draw.ellipse((x-dot_radius, y-dot_radius, x+dot_radius, y+dot_radius), fill='black')
    if boundaries:
        profile = config['display_profile']
        pixels_per_cm = min(px/cm for px, cm in zip(profile['logical_resolution_px'], profile['screen_size_cm']))
        for radius, color in [(config['display_area_radius_deg'], (235, 35, 45)),
                              (config['spatial_optimization']['prefix_radius_deg'], (10, 120, 185)),
                              (config['start_radius_deg'], (235, 180, 35))]:
            radius_px = profile['viewing_distance_cm']*pixels_per_cm*math.tan(math.radians(radius))
            bounds = ((width/2-radius_px)*ss, (height/2-radius_px)*ss,
                      (width/2+radius_px)*ss, (height/2+radius_px)*ss)
            for angle in range(0, 360, 12):
                draw.arc(bounds, angle, angle+7, fill=color, width=2*ss)
    return canvas.resize((width, height), Image.Resampling.LANCZOS)


def display_target(config, png, duration_ms):
    from psychopy import visual, core, event
    size = config['display_profile']['logical_resolution_px']
    win = visual.Window(size=size, screen=config['screen'], fullscr=True, winType='pyglet',
                        units='pix', color=config['background_rgb255'], colorSpace='rgb255',
                        waitBlanking=True, checkTiming=False)
    try:
        actual = [n/win.getContentScaleFactor() for n in win.size]
        if any(abs(a-b)>1 for a,b in zip(actual,size)):
            raise ValueError('The actual window resolution differs from the calibrated resolution.')
        hz = win.getActualFrameRate(nIdentical=20, nMaxFrames=120, nWarmUpFrames=10)
        if not hz or not math.isfinite(hz) or hz<=0:
            raise RuntimeError('Could not measure a stable display refresh rate.')
        frames = max(1, round(duration_ms * hz / 1000))
        target = visual.ImageStim(win, image=str(png), units='pix', size=size,
                                  interpolate=False, autoLog=False)
        # Upload the image before the timed flips. Clear the back buffer to avoid
        # displaying the preloaded target during a warm-up flip.
        target.draw()
        win.clearBuffer()
        win.flip()
        event.clearEvents()
        onsets = []
        for _ in range(frames):
            if 'escape' in event.getKeys(keyList=['escape']):
                break
            target.draw()
            onsets.append(win.flip())
        offset = win.flip()
        actual_ms = (offset-onsets[0])*1000 if onsets and offset is not None else None
        return dict(measured_refresh_hz=hz, requested_frames=frames, displayed_frames=len(onsets),
                    actual_target_ms=actual_ms, nominal_frame_duration_ms=frames/hz*1000,
                    target_flip_times=onsets, target_offset_flip=offset)
    finally:
        win.close()


def main():
    args = parse_args()
    source = args.source_root.resolve()
    if not (source/'reporting/stimulus_pool.py').is_file():
        raise ValueError('Step 4B2 source not found; supply --source-root pointing to its code folder.')
    sys.path.insert(0, str(source/'reporting'))
    import reporting_task as report
    # Preserve the 4B2 generation/visual parameters, using only the monitor
    # calibration fields from the user’s project configuration.
    base = json.loads((source/'configs/report_config.json').read_text())
    config_file = (args.config or DEFAULT_MONITOR_CONFIG).resolve()
    monitor_config = json.loads(config_file.read_text())
    for key in ('screen', 'screens', 'check_resolution_px'):
        if key in monitor_config:
            base[key] = monitor_config[key]
    # An offline render uses a declared calibration, a live target reads the display.
    screen = base['screen'] if args.screen is None else args.screen
    if args.image_only:
        resolution = args.resolution_px or base['check_resolution_px']
    else:
        if args.resolution_px:
            raise ValueError('--resolution-px is available only with --image-only.')
        display = report.selected_screen(screen)
        resolution = [display.width, display.height]
    config = configured_geometry(args, base, resolution)
    profile = config['display_profile']
    print(f'Monitor config: {config_file}\nScreen {screen}: {resolution[0]} x {resolution[1]} logical px, '
          f'{profile["screen_size_cm"][0]} x {profile["screen_size_cm"][1]} cm, '
          f'viewing distance {profile["viewing_distance_cm"]} cm.', flush=True)
    condition = CONDITIONS[args.condition-1]
    seed = args.seed if args.seed is not None else secrets.randbits(32)
    print(f'Generating C{args.condition}, value {args.value}, seed {seed}...', flush=True)
    grid, trial = target_plan(config, condition, args.value, seed)
    print('Layout and target geometry verified.', flush=True)
    out = args.output or ROOT/'outputs/4b2_targets'/f'C{args.condition}_value{args.value}_seed{seed}_{datetime.now():%Y%m%d_%H%M%S_%f}.png'
    out = out.resolve()
    if out.suffix.lower() != '.png':
        raise ValueError('--output must be a PNG path.')
    out.parent.mkdir(parents=True, exist_ok=True)
    draw_target(config, condition, grid, trial).save(out)
    if args.show_boundaries:
        draw_target(config, condition, grid, trial, boundaries=True).save(out.with_name(out.stem+'_boundaries.png'))
    metadata = dict(condition=args.condition, value=args.value, seed=seed, requested_target_ms=args.duration_ms,
                    configuration=config, monitor_config_path=str(config_file), trial=trial, image=str(out), rendering='Pillow supersampled target with formal Step 4B2 geometry',
                    timing=None)
    sidecar = out.with_suffix('.json')
    sidecar.write_text(json.dumps(metadata, indent=2))
    if not args.image_only:
        metadata['timing'] = display_target(config, out, args.duration_ms)
        sidecar.write_text(json.dumps(metadata, indent=2))
        print('Timing:', metadata['timing'])
    print(f'Target: {out}\nMetadata: {sidecar}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError) as error:
        sys.exit(f'Error: {error}')
