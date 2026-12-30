"""Generate unique snake layouts within the calibrated stimulus area."""
import hashlib
import math
import json
import random

import report_shared as shared
import snake_layout

def layout_digest(path):
    # Translation-normalised, ordered coordinates: marker rank and gradient direction matter.
    q0, r0 = path[0]
    normal = [(q-q0, r-r0) for q, r in path]
    return hashlib.sha256(json.dumps(normal, separators=(',', ':')).encode()).hexdigest()


def snake_domain(config):
    _, vertices, scale = shared.geometry(config, [(0, 0)])
    side = shared.RADIUS * scale
    radius = config['display_area_radius_px']
    margin = config['cell_outline_logical_px']/2 + 1
    eligible = set()
    for cell in snake_layout.lattice_cells(side, radius):
        x, y = snake_layout.lattice_position(cell, side)
        if all(math.hypot(x+dx, y+dy)+margin < radius for dx,dy in vertices):
            eligible.add(cell)
    starts = sorted(cell for cell in eligible
                    if math.hypot(*snake_layout.lattice_position(cell, side)) <= config['start_radius_px'])
    if len(eligible) < 30 or not starts:
        raise ValueError('The configured screen geometry cannot fit the restricted snake.')
    return eligible, starts


def sample_layout(rng, config, used, domain):
    eligible, starts = domain
    # Hold the randomly selected start fixed across retries to avoid biasing its
    # distribution toward positions with an easy-to-generate path.
    start = rng.choice(starts)
    for _ in range(1000):
        seed = rng.getrandbits(32)
        try:
            path = snake_layout.generate(random.Random(seed), eligible, start)
        except RuntimeError:
            continue
        snake_layout.validate(path)
        digest = layout_digest(path)
        if digest in used:
            continue
        shared.check_geometry(config, [path],
                              (config['snake_panel_width_px'], config['snake_panel_height_px']))
        used.add(digest)
        return dict(layout_id='generated-'+digest[:16], layout_seed=seed,
                    layout_sha256=digest, layout_coordinates=path)
    raise RuntimeError('Could not generate a unique snake from the selected central start.')
