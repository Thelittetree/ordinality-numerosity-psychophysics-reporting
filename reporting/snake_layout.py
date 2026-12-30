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

def lattice_position(cell, side):
    """Fixed screen-centred lattice shared by snakes and grid stimuli."""
    q, r = cell
    return (math.sqrt(3) * side * (q + r / 2 + 0.5), -1.5 * side * r)


def lattice_cells(side, radius):
    """All lattice centres within the requested circle, in stable order."""
    rows = math.ceil(radius / (1.5 * side))
    columns = math.ceil(radius / (math.sqrt(3) * side)) + rows + 1
    return [(q, r) for r in range(rows, -rows-1, -1)
            for q in range(-columns, columns+1)
            if math.hypot(*lattice_position((q, r), side)) <= radius]


def generate(rng, eligible, start, prefix_cells=None):
    """Randomized DFS on an absolute lattice; no recentering after generation."""
    path = [start]
    occupied = {start}
    budget = 50000

    def extend():
        nonlocal budget
        budget -= 1
        if budget <= 0:
            return False
        if len(path) == 30:
            return True
        domain = prefix_cells if prefix_cells is not None and len(path) < 9 else eligible
        options = sorted((neighbors(path[-1]) & domain) - occupied)
        rng.shuffle(options)
        for candidate in options:
            if neighbors(candidate) & occupied != {path[-1]}:
                continue
            path.append(candidate)
            occupied.add(candidate)
            if extend():
                return True
            occupied.remove(candidate)
            path.pop()
            if budget <= 0:
                break
        return False

    if not extend():
        raise RuntimeError('Search exhausted for the selected central start.')
    return path


def validate(path):
    if len(path) != 30 or len(set(path)) != 30:
        raise ValueError('Expected 30 distinct cells')
    for i, cell in enumerate(path):
        touching = {j for j, other in enumerate(path) if other in neighbors(cell)}
        expected = {j for j in (i-1, i+1) if 0 <= j < 30}
        if touching != expected:
            raise ValueError(f'Invalid contact at rank {i+1}')

def centers(path):
    # Express the fixed screen-centred positions in the original canvas convention.
    return [(CANVAS/2+x, CANVAS/2-y)
            for x, y in (lattice_position(cell, RADIUS) for cell in path)]
