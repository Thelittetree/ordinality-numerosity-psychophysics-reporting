"""Simulate display flips and keyboard input without a monitor or tracker."""
import csv
import json
import math
from collections import Counter
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'reporting'))
import masked_reporting as task
import reporting_task as report


class ReportingTest(unittest.TestCase):
    def test_instruction_waits_for_new_space(self):
        presenter = task.Presenter.__new__(task.Presenter)
        presenter.logical_size = (1470, 956)
        presenter.session = SimpleNamespace(condition='O')
        presenter.visual = MagicMock()
        presenter.core = MagicMock()
        presenter.win = MagicMock()
        presenter.win.flip.side_effect = [1.0, 3.0]
        events = iter([[], [(2.0, 'space')], [(2.99, 'space')], [(3.1, 'space')]])
        queue = []
        presenter.input = SimpleNamespace(queue=queue, poll=lambda: queue.extend(next(events)))
        presenter.instruction_page(preparing=True)
        self.assertEqual(presenter.win.flip.call_count, 1)
        presenter.instruction_page(preparing=False)
        presenter.core.wait.assert_called_once()
        self.assertEqual(presenter.instruction_slide.draw.call_count, 2)
        self.assertEqual(presenter.instruction_footer.text, 'Press [Space] to start practice.')

    def test_six_conditions(self):
        for condition in task.LAUNCHERS:
            for screen in (0, 1):
                with self.subTest(condition=condition, screen=screen), tempfile.TemporaryDirectory() as tmp:
                    self.simulate(condition, screen, Path(tmp))

    def simulate(self, condition, screen, folder):
        screens = [SimpleNamespace(width=1470, height=956), SimpleNamespace(width=1920, height=1080)]
        config = report.load_config(ROOT / 'configs/report_config.json')
        config['screen'] = screen
        config['screens']['1']['screen_size_cm'] = [53.12, 29.88]
        path = folder / 'config.json'
        path.write_text(json.dumps(config))
        pyglet = MagicMock()
        pyglet.canvas.get_display.return_value.get_screens.return_value = screens
        psychopy = MagicMock()
        psychopy.__version__ = 'simulation'
        win = psychopy.visual.Window.return_value
        win.size = [screens[screen].width, screens[screen].height]
        win.clientSize = win.frameBufferSize = win.size
        win.getContentScaleFactor.return_value = 1
        hz = (60, 120)[screen]
        ticks = iter(range(10000))
        win.flip.side_effect = lambda: next(ticks) / hz

        initial_draws = {}
        original_draw = task.Presenter.draw
        def observe_draw(presenter, phase, trial):
            if phase == task.RESPONSE:
                key = (trial['block_index'], trial['trial_index'])
                if key not in initial_draws:
                    initial_draws[key] = presenter.selected_value
                    self.assertEqual(presenter.selected_value, trial['selection_start'])
            return original_draw(presenter, phase, trial)

        def respond(presenter, active):
            selector = active['selector']
            if selector:
                trial = active['trial']
                self.assertEqual(selector.start, trial['selection_start'])
                stamp = active['stamps'][task.RESPONSE]
                if trial['trial_index'] % 2:
                    selector.process(stamp, str(trial['rank']))
                elif selector.value != trial['rank']:
                    selector.process(stamp, 'right' if selector.value < trial['rank'] else 'left')
                else:
                    selector.process(stamp, 'space')

        argv = ['test', '--demo', '--fullscreen', '--config', str(path),
                '--output-dir', str(folder), '--seed', '41']
        answers = [None, 'space', 'n', None, 'space', 'space', 'space']
        with (
            patch.dict(sys.modules, {'pyglet': pyglet, 'psychopy': psychopy}),
            patch.object(sys, 'argv', argv),
            patch.object(task.shared, 'KeyInput'),
            patch.object(task.Presenter, 'collect', respond),
            patch.object(task.Presenter, 'draw', observe_draw),
            patch.object(task.Presenter, 'page', side_effect=answers) as page,
        ):
            task.main(condition)
        for index in (0, 3):
            loading, ready = page.call_args_list[index:index+2]
            self.assertEqual(loading.args[0], 'Preparing stimuli, please wait…')
            self.assertIsNone(loading.kwargs['wait_keys'])
            self.assertEqual(ready.args[0], 'Press [Space] to start practice.')
            self.assertEqual(ready.kwargs['wait_keys'], ('space',))
            self.assertIs(loading.kwargs['background'], ready.kwargs['background'])
        self.assertEqual(page.call_args_list[2].args[1], ('space', 'n'))
        self.assertEqual(psychopy.visual.Window.call_args.kwargs['screen'], screen)
        directory = next(folder.glob('report-*'))
        meta = json.loads((directory / 'session.json').read_text())
        self.assertEqual(meta['status'], 'completed')
        self.assertEqual(meta['configuration']['display_profile']['logical_resolution_px'], win.size)
        self.assertEqual(len(meta['practice_decisions']), 2)
        self.assertEqual(meta['configuration']['display_area_radius_deg'], 2)
        self.assertEqual(meta['spatial_constraints']['start_radius_deg'], .5)
        self.assertEqual(meta['timed_phase_frames']['preview'], round(hz*.3))
        self.assertEqual(meta['timed_phase_frames']['mask'], round(hz*.4))
        self.assertEqual(meta['protocol_version'], f'report-{condition}-masked-profile_balanced')
        self.assertEqual(meta['configuration']['spatial_optimization']['prefix_radius_deg'], 1.0)
        self.assertEqual(len({t['selection_start'] for t in meta['formal_plan']}), 4)
        for trial in meta['formal_plan']:
            self.assertTrue(trial['target_dot_positions_px'])
        for plan in meta['practice_plans']:
            self.assertEqual(sorted(Counter(t['selection_start'] for t in plan).values()), [1]*8+[2])
        with (directory / 'trials.csv').open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 24)
        for row in rows:
            self.assertEqual(row['correct'], '1')
            initial = int(row['selection_start'])
            self.assertEqual(initial_draws[(int(row['block_index']), int(row['trial_index']))], initial)
            self.assertEqual(int(row['selection_final']), int(row['rank']))
            self.assertEqual(int(row['minimum_moves_to_correct']), abs(int(row['rank']) - initial))
            if int(row['trial_index']) % 2 == 0:
                self.assertEqual(row['response_key'], 'space')
                self.assertEqual(int(row['navigation_key_count']), abs(int(row['rank']) - initial))
            self.assertEqual(float(row['preview_ms']), 300)
            self.assertEqual(float(row['mask_ms']), 400)
            points = json.loads(row['target_dot_positions_px'])
            self.assertEqual(len(points), 1 if condition == 'O' else int(row['rank']))
            start = json.loads(row['start_position_px'])
            if condition in ('O', 'C', 'H', 'K'):
                self.assertLessEqual(math.hypot(*start), meta['configuration']['start_radius_px'] + 1e-8)
            else:
                self.assertIsNone(start)
            for phase in ('preview', 'target', 'mask'):
                expected = round(hz * float(row[phase + '_ms']) / 1000)
                self.assertEqual(int(row[phase + '_frames']), expected)
                self.assertAlmostEqual(float(row['actual_' + phase + '_ms']), 1000*expected/hz, places=5)

    def test_formal_geometry(self):
        import layouts
        import snake_layout
        base = report.load_config(ROOT / 'configs/report_config.json')
        profiles = [
            (0, [1470, 956], [29.03, 18.87], 60),
            (1, [1920, 1080], [53.12, 29.88], 70),
        ]
        for screen, resolution, cm, distance in profiles:
            base['screen'] = screen
            base['check_resolution_px'] = resolution
            base['screens'][str(screen)] = dict(screen_size_cm=cm, viewing_distance_cm=distance)
            config = report.angular_display_config(report.configure_display(base, True), None)
            grid = task.reference_grid(config)
            task.grid_capture_sizes(config, grid, resolution)
            side = config['angular_display']['hexagon_side_logical_px']
            radius = config['display_area_radius_px']
            dot_radius = side * config['marker_scale'] + config['marker_outline_logical_px']/2
            _, starts = layouts.snake_domain(config)
            snake_starts = {tuple(round(v,8) for v in snake_layout.lattice_position(c,side)) for c in starts}
            grid_starts = {tuple(round(v,8) for v in point) for point in grid
                           if math.hypot(*point) <= config['start_radius_px']}
            self.assertEqual(snake_starts, grid_starts)
            for condition in task.LAUNCHERS:
                for seed in (20261216, 20261217, 20261218):
                    with self.subTest(screen=screen,condition=condition,seed=seed):
                        trials = task.build_plan(seed, condition, config, grid)
                        self.assertEqual(len(trials), 180)
                        self.assertEqual(Counter(t['selection_start'] for t in trials), {n: 20 for n in range(1,10)})
                        copied = [dict(t) for t in trials]
                        task.assign_selection_starts(copied, seed, condition, 'test', 0)
                        self.assertEqual([t['selection_start'] for t in trials], [t['selection_start'] for t in copied])
                        self.assertEqual(Counter((t['rank'],t['target_ms']) for t in trials),
                            {(v,ms):5 for v in range(1,10) for ms in task.TARGET_MS})
                        for t in trials:
                            self.assertEqual(t['preview_ms'],300)
                            self.assertEqual(t['mask_ms'],400)
                            self.assertTrue(all(math.hypot(*p)+dot_radius<=radius+1e-8
                                                for p in t['target_dot_positions_px']))
                            if condition in ('O','C','H','K'):
                                snake_layout.validate(t['layout_coordinates'])
                                centers,verts,_ = task.shared.geometry(config,t['layout_coordinates'])
                                self.assertEqual(len(centers),30)
                                self.assertTrue(all(math.hypot(x+dx,y+dy)+config['cell_outline_logical_px']/2 < radius
                                    for x,y in centers for dx,dy in verts))
                                profile = config['display_profile']
                                sx, sy = [cm/px for px, cm in zip(profile['logical_resolution_px'], profile['screen_size_cm'])]
                                for x,y in centers[:9]:
                                    angle = math.degrees(math.atan(math.hypot(x*sx,y*sy)/profile['viewing_distance_cm']))
                                    self.assertLessEqual(angle, config['spatial_optimization']['prefix_radius_deg'] + 1e-8)
                            if condition in ('O','C','H','K'):
                                self.assertLessEqual(math.hypot(*t['start_position_px']),config['start_radius_px']+1e-8)
                        if condition in ('O','C','H','K'):
                            self.assertEqual({tuple(round(v,8) for v in t['start_position_px']) for t in trials},snake_starts)
                            self.assertEqual(len({t['layout_sha256'] for t in trials}), 180)
                            if len(starts) == 10:
                                self.assertTrue(all(n == 2 for n in Counter((t['rank'], tuple(t['start_position_px'])) for t in trials).values()))
                                self.assertTrue(all(n == 1 for n in Counter((t['rank'], tuple(t['start_position_px']), t['profile_band']) for t in trials).values()))
