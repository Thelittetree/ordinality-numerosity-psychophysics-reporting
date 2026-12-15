"""EyeLink recording for the masked Reporting task, using its PsychoPy window."""

from pathlib import Path
import sys
import uuid


def load_settings(default_path, override_path, yaml):
    settings = yaml.safe_load(default_path.read_text(encoding='utf-8'))['eyetracker']
    if override_path is not None:
        override = yaml.safe_load(override_path.read_text(encoding='utf-8'))
        if not isinstance(override, dict):
            raise ValueError('EyeLink settings must be a YAML mapping.')
        override = override.get('eyetracker', override)
        if not isinstance(override, dict) or set(override) - {'address', 'dot_size', 'options'}:
            raise ValueError('EyeLink settings accept address, dot_size and options under eyetracker.')
        settings = {**settings, **override,
                    'options': {**settings['options'], **override.get('options', {})}}
    # Explicitly retain gaze samples in the EDF. exptools2 only sets the live-link fields by default.
    settings['options'].setdefault('file_sample_data', 'LEFT,RIGHT,GAZE,AREA,GAZERES,STATUS')
    return settings


class EyeLinkRecording:
    def __init__(self, win, core, session, settings_path):
        self.win, self.core, self.session = win, core, session
        self.settings_path = settings_path
        self.tracker = None
        self.file_open = self.recording = False
        self.trial_id = None
        self.host_file = f'R{uuid.uuid4().hex[:7].upper()}.EDF'
        self.output = session.path / 'eyelink.edf'
        self.meta = {
            'status': 'initializing',
            'host_edf': self.host_file,
            'trial_id_format': 'b{block_index:04d}_t{trial_index:04d}',
            'event_format': 'REPORTING_PHASE <trial_id> <phase>',
        }
        session.meta['eyelink'] = self.meta

    @staticmethod
    def check_result(result, operation):
        if result not in (0, None):
            raise RuntimeError(f'EyeLink {operation} failed (status {result}).')

    def __enter__(self):
        try:
            self.start()
        except BaseException as exc:
            self.__exit__(type(exc), exc, exc.__traceback__)
            raise
        return self

    def start(self):
        try:
            import pylink
            import yaml
            from exptools2.core import eyetracker
            from exptools2.core.eyetracker import PsychopyCustomDisplay
        except ImportError as exc:
            raise RuntimeError('--use-eyelink requires the laboratory Python environment with '
                               'SR Research PyLink and exptools2\'s PsychoPy calibration display.') from exc

        default_path = Path(eyetracker.__file__).resolve().parents[1] / 'data' / 'default_settings.yml'
        settings = load_settings(default_path, self.settings_path, yaml)
        width, height = (int(value) for value in self.win.size)
        profile = self.session.config['display_profile']
        self.win.monitor.setWidth(profile['screen_size_cm'][0])
        self.win.monitor.setDistance(profile['viewing_distance_cm'])
        self.win.monitor.setSizePix((width, height))
        bounds = f'0 0 {width - 1} {height - 1}'
        self.meta.update(settings=settings, exptools2_source=str(eyetracker.__file__),
                         display_size_px=[width, height], sdk_default_settings=str(default_path),
                         settings_override=str(self.settings_path) if self.settings_path else None)

        self.tracker = pylink.EyeLink(settings['address'])
        self.tracker.setOfflineMode()
        self.check_result(self.tracker.openDataFile(self.host_file), 'open EDF')
        self.file_open = True
        self.check_result(self.tracker.sendCommand(f'screen_pixel_coords = {bounds}'), 'set screen bounds')
        for key, value in settings['options'].items():
            if isinstance(value, bool):
                value = 'YES' if value else 'NO'
            self.check_result(self.tracker.sendCommand(f'{key} = {value}'), f'configure {key}')

        self.display = PsychopyCustomDisplay(self.tracker, self.win, {'eyetracker': settings})
        pylink.openGraphicsEx(self.display)
        pylink.flushGetkeyQueue()
        print('EyeLink setup: complete calibration and validation on the tracker, then exit Setup.')
        self.check_result(self.tracker.doTrackerSetup(width, height), 'tracker setup')
        self.check_result(self.tracker.startRecording(1, 1, 0, 0), 'start recording')
        self.recording = True
        self.core.wait(0.05)
        self.send(f'DISPLAY_COORDS {bounds}')
        self.send(f'REPORTING_SESSION {self.session.base["session_id"]}')
        self.meta['status'] = 'recording'
        self.session.save()

    def send(self, message):
        self.check_result(self.tracker.sendMessage(message), f'send {message.split()[0]}')

    def start_trial(self, trial):
        self.check_result(self.tracker.isRecording(), 'recording status')
        trial_id = f'b{trial["block_index"]:04d}_t{trial["trial_index"]:04d}'
        self.send(f'TRIALID {trial_id}')
        self.trial_id = trial_id

    def mark_phase(self, phase):
        self.send(f'REPORTING_PHASE {self.trial_id} {phase}')

    def end_trial(self, result=0):
        self.send(f'TRIAL_RESULT {result}')
        self.trial_id = None

    def __exit__(self, exc_type, exc, traceback):
        if exc is not None:
            self.meta.update(status='interrupted', error=f'{type(exc).__name__}: {exc}')
        try:
            self.close()
        except Exception as cleanup_error:
            self.meta.update(status='error', cleanup_error=str(cleanup_error))
            if exc is None:
                raise
            print(f'EyeLink cleanup failed: {cleanup_error}', file=sys.stderr)

    def close(self):
        if self.tracker is None:
            return
        try:
            if self.recording:
                try:
                    if self.trial_id is not None and self.tracker.isRecording() == 0:
                        self.end_trial(result=1)
                finally:
                    self.tracker.stopRecording()
        finally:
            try:
                if self.file_open:
                    self.tracker.setOfflineMode()
                    self.core.wait(0.5)
                    self.check_result(self.tracker.closeDataFile(), 'close EDF')
                    partial = self.output.with_suffix('.edf.part')
                    size = self.tracker.receiveDataFile(self.host_file, str(partial))
                    if (size is not None and size < 0) or not partial.is_file() or partial.stat().st_size == 0:
                        raise RuntimeError(f'EyeLink EDF transfer failed for tracker file {self.host_file}.')
                    partial.replace(self.output)
                    self.meta['edf'] = self.output.name
                    if self.meta['status'] == 'recording':
                        self.meta['status'] = 'saved'
            finally:
                self.tracker.close()
