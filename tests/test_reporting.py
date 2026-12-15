"""Simulate display flips and keyboard input without a monitor or tracker."""
import csv
import json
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
    def test_six_conditions(self):
        for index, condition in enumerate(task.LAUNCHERS):
            with self.subTest(condition=condition), tempfile.TemporaryDirectory() as tmp:
                self.simulate(condition, index % 2, Path(tmp))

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

        def respond(presenter, active):
            if active['selector']:
                active['selector'].process(active['stamps'][task.RESPONSE], str(active['trial']['rank']))

        argv = ['test', '--demo', '--fullscreen', '--config', str(path),
                '--output-dir', str(folder), '--seed', '41']
        answers = [None, 'space', 'n', None, 'space', 'space', 'space']
        with (
            patch.dict(sys.modules, {'pyglet': pyglet, 'psychopy': psychopy}),
            patch.object(sys, 'argv', argv),
            patch.object(task.shared, 'KeyInput'),
            patch.object(task.Presenter, 'collect', respond),
            patch.object(task.Presenter, 'page', side_effect=answers) as page,
        ):
            task.main(condition)
        self.assertEqual(page.call_args_list[2].args[1], ('space', 'n'))
        self.assertEqual(psychopy.visual.Window.call_args.kwargs['screen'], screen)
        directory = next(folder.glob('report-*'))
        meta = json.loads((directory / 'session.json').read_text())
        self.assertEqual(meta['status'], 'completed')
        self.assertEqual(meta['configuration']['display_profile']['logical_resolution_px'], win.size)
        self.assertEqual(len(meta['practice_decisions']), 2)
        with (directory / 'trials.csv').open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 24)
        for row in rows:
            self.assertEqual(row['correct'], '1')
            for phase in ('preview', 'target', 'mask'):
                expected = round(hz * float(row[phase + '_ms']) / 1000)
                self.assertEqual(int(row[phase + '_frames']), expected)
