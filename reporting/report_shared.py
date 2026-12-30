"""Keyboard input, response scoring, geometry and timing for reporting."""
import json
import math

from snake_layout import CANVAS, RADIUS, centers, gradient

class AbortExperiment(Exception):
    pass



def marked_cells(condition, rank):
    return [rank] if condition == 'O' else list(range(1, rank+1))



class Selection:
    """One new left/right press per step, bounded 1–9; Space confirms once."""
    def __init__(self, onset, start=5):
        self.onset, self.start, self.value = onset, start, start
        self.history = []
        self.confirmed_at = None

    def process(self, stamp, key):
        if stamp < self.onset or self.confirmed_at is not None:
            return
        if key in ('left', 'right'):
            previous = self.value
            self.value = max(1, min(9, self.value+(-1 if key=='left' else 1)))
            self.history.append(dict(timestamp_s=stamp, key=key, previous=previous, selected=self.value))
        elif key=='space':
            self.confirmed_at = stamp

    def score(self, rank, onset, offset):
        stamp = self.confirmed_at
        return dict(response_key='space' if stamp is not None else '',
                    response_value=self.value if stamp is not None else '',
                    response_timestamp_s=stamp if stamp is not None else '',
                    correct=int(self.value==rank) if stamp is not None else '',
                    omission=0 if stamp is not None else '',
                    rt_s=stamp-onset if stamp is not None else '',
                    rt_stimulus_offset_s=stamp-offset if stamp is not None else '',
                    rt_response_window_s=stamp-self.onset if stamp is not None else '',
                    response_mode='arrow_selection_space_confirm', selection_start=self.start,
                    selection_final=self.value, navigation_key_count=len(self.history),
                    selection_change_count=sum(e['previous']!=e['selected'] for e in self.history),
                    minimum_moves_to_correct=abs(rank-self.start), selection_history=json.dumps(self.history),
                    first_navigation_rt_s=self.history[0]['timestamp_s']-self.onset if self.history else '',
                    first_navigation_from_stimulus_s=self.history[0]['timestamp_s']-onset if self.history else '')


def geometry(config, path):
    scale = config['stimulus_px']/CANVAS
    positions = [((x-CANVAS/2)*scale, (CANVAS/2-y)*scale) for x, y in centers(path)]
    vertices = [(scale*RADIUS*math.cos(math.radians(-90+k*60)),
                 -scale*RADIUS*math.sin(math.radians(-90+k*60))) for k in range(6)]
    return positions, vertices, scale


def check_geometry(config, paths, size):
    radius = config.get('display_area_radius_px')
    for layout_id, path in enumerate(paths, 1):
        positions, vertices, scale = geometry(config, path)
        margin = config['cell_outline_logical_px']/2+1
        for x, y in positions:
            for dx, dy in vertices:
                if abs(x+dx)+margin >= size[0]/2 or abs(y+dy)+margin >= size[1]/2:
                    raise ValueError(f'Layout {layout_id} clips the window. Explicitly reduce stimulus_px or enlarge the window.')
                if radius is not None and math.hypot(x+dx, y+dy)+margin >= radius:
                    raise ValueError(f'Layout {layout_id} extends beyond the circular stimulus area.')


class KeyInput:
    """Pyglet key-down events with release tracking to reject held-key repeats.

    Timestamps use core.getTime at event dispatch, in the same clock as flip.
    This is software keyboard timing, not independently calibrated hardware timing.
    """
    def __init__(self, win, clock):
        from pyglet.window import key
        self.clock = clock
        self.queue = []
        self.down = set()
        self.map = {getattr(key, f'_{n}'): str(n) for n in range(1, 10)}
        self.map.update({key.N: 'n', key.SPACE: 'space', key.ESCAPE: 'escape',
                         key.LEFT: 'left', key.RIGHT: 'right'})
        self.handle = win.winHandle
        self.handle.push_handlers(on_key_press=self.press, on_key_release=self.release)

    def press(self, symbol, modifiers):
        if symbol in self.down:
            return True
        self.down.add(symbol)
        name = self.map.get(symbol)
        if name is not None:
            self.queue.append((self.clock(), name))
        return True

    def release(self, symbol, modifiers):
        self.down.discard(symbol)
        return True

    def poll(self):
        self.handle.dispatch_events()
        if any(k == 'escape' for _, k in self.queue):
            raise AbortExperiment('Escape pressed')

    def before(self, boundary):
        # Do not interrupt saving a trial which has already finished at a flip.
        ready = [(t, k) for t, k in self.queue if t < boundary]
        self.queue = [(t, k) for t, k in self.queue if t >= boundary]
        return ready


class Session:

    def save(self):
        temporary = self.path/'session.json.tmp'
        temporary.write_text(json.dumps(self.meta, indent=2))
        temporary.replace(self.path/'session.json')

    def write_trial(self, row):
        row = dict(self.base, **row)
        self.writer.writerow(row)
        self.handle.flush()
        self.rows.append(row)


class Presenter:

    def measure_refresh(self):
        stamps = []
        for _ in range(121):
            self.input.poll()
            self.text.text = 'Measuring display refresh...'
            self.text.draw()
            stamps.append(self.win.flip())
        intervals = sorted(b-a for a,b in zip(stamps[20:], stamps[21:]))
        median = intervals[len(intervals)//2]
        hz = 1/median
        self.session.meta['refresh_measurement'] = dict(intervals_s=intervals, method='median after 20 warmup flips')
        if not 20 <= hz <= 360:
            raise ValueError(f'Implausible measured refresh rate: {hz}')
        return hz

    def page(self, text, wait_keys=('space',), *, background=None, label=None):
        self.input.poll()
        self.input.queue.clear()
        if background is not None:
            background.draw()
        if label is None:
            label = self.text
        label.text = text
        label.draw()
        onset = self.win.flip()
        if wait_keys is None:
            return None
        while True:
            self.input.poll()
            for stamp, key in self.input.queue:
                if stamp >= onset and key in wait_keys:
                    self.input.queue.clear()
                    return key
            self.core.wait(.001)

