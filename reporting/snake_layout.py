"""纯Python布局与颜色工具；从原型提取，不依赖图像或窗口库。"""
import math

DIRECTIONS = {"E": (1, 0), "W": (-1, 0), "SE": (0, 1), "SW": (-1, 1), "NE": (1, -1), "NW": (0, -1)}
VECTORS = list(DIRECTIONS.values())
RADIUS = 17
CANVAS = 620
COLOR_STOPS = [(40, 40, 145), (0, 163, 220), (52, 218, 190), (0, 133, 56)]

def gradient(t):
    p = min(max(t, 0), 1) * (len(COLOR_STOPS) - 1)
    i = min(int(p), len(COLOR_STOPS) - 2)
    f = p - i
    return tuple(round(a * (1 - f) + b * f)
                 for a, b in zip(COLOR_STOPS[i], COLOR_STOPS[i + 1]))

def neighbors(cell):
    q, r = cell
    return {(q+dq, r+dr) for dq, dr in VECTORS}

def generate(rng):
    """Randomized depth-first search with backtracking and a work limit."""
    for attempt in range(100):
        path = [(0, 0)]
        occupied = set(path)
        budget = [50000]

        def extend():
            budget[0] -= 1
            if budget[0] <= 0:
                return False
            if len(path) == 30:
                return True
            options = sorted(neighbors(path[-1]))
            rng.shuffle(options)
            for q, r in options:
                candidate = (q, r)
                # Same fixed drawing window and cell size for every layout.
                if abs(math.sqrt(3)*(q+r/2)) > 14 or abs(1.5*r) > 14:
                    continue
                if candidate in occupied:
                    continue
                # Exactly one existing neighbor: the preceding ordinal item.
                if neighbors(candidate) & occupied != {path[-1]}:
                    continue
                occupied.add(candidate)
                path.append(candidate)
                if extend():
                    return True
                path.pop()
                occupied.remove(candidate)
            return False

        if extend():
            return path
    raise RuntimeError('Search exhausted; try another seed.')

def validate(path):
    if len(path) != 30 or len(set(path)) != 30:
        raise ValueError('Expected 30 distinct cells')
    for i, cell in enumerate(path):
        touching = {j for j, other in enumerate(path) if other in neighbors(cell)}
        expected = {j for j in (i-1, i+1) if 0 <= j < 30}
        if touching != expected:
            raise ValueError(f'Invalid contact at rank {i+1}')

def centers(path):
    raw = [(math.sqrt(3)*RADIUS*(q+r/2), 1.5*RADIUS*r) for q, r in path]
    # Translate only: never resize individual layouts to fit their bounds.
    cx = (min(x for x, y in raw)+max(x for x, y in raw))/2
    cy = (min(y for x, y in raw)+max(y for x, y in raw))/2
    return [(x-cx+CANVAS/2, y-cy+CANVAS/2) for x, y in raw]
