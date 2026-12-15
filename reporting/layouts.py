"""Generate unique snake layouts within the calibrated stimulus area."""
import hashlib
import json
import random

import report_shared as shared
import snake_layout

def layout_digest(path):
    # Translation-normalised, ordered coordinates: marker rank and gradient direction matter.
    q0, r0 = path[0]
    normal = [(q-q0, r-r0) for q, r in path]
    return hashlib.sha256(json.dumps(normal, separators=(',', ':')).encode()).hexdigest()


def sample_layout(rng, config, used):
    for _ in range(1000):
        seed = rng.getrandbits(32)
        path = snake_layout.generate(random.Random(seed))
        snake_layout.validate(path)
        digest = layout_digest(path)
        if digest in used:
            continue
        try:
            shared.check_geometry(config, [path],
                                  (config['snake_panel_width_px'], config['snake_panel_height_px']))
        except ValueError:
            continue
        used.add(digest)
        return dict(layout_id='generated-'+digest[:16], layout_seed=seed,
                    layout_sha256=digest, layout_coordinates=path)
    raise RuntimeError('Could not generate a new valid layout fitting the stimulus panel.')


