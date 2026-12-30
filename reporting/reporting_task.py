"""Reporting task geometry, trial planning and PsychoPy presentation."""
import gc
import hashlib
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

import layouts
import stimulus_pool
import report_shared as shared

ROOT = Path(__file__).resolve().parent

def load_config(path):
    config = json.loads(Path(path).read_text())
    if config.get('protocol_version') != 6 or config['ranks'] != list(range(1,10)):
        raise ValueError('Use reporting protocol 6 with ranks 1–9.')
    if config['practice_trials'] != 10 or config['trials_per_rank'] != 20:
        raise ValueError('Reporting requires 10 practice trials and 20 formal trials per rank.')
    if any(k in config for k in ('practice_min_correct','practice_max_attempts','layout_ids',
                                 'repetitions_per_rank_layout','fixation_ms','break_after_test_trial')):
        raise ValueError('This protocol has generated layouts, unrestricted SPACE/N practice, and no fixation or break.')
    if config['response_screen_ms'] is not None or config['selection_start'] not in (5, 'balanced_random'):
        raise ValueError('Use a self-paced response line with balanced random start positions.')
    # Apply balanced starting positions even when a local configuration specifies 5.
    config['selection_start'] = 'balanced_random'
    if not 0 < config['marker_scale'] <= 1:
        raise ValueError('Invalid marker scale.')
    if config['snake_display']['area_radius_deg'] != 2 or config['start_radius_deg'] != 0.5:
        raise ValueError('The reporting protocol requires a 2° target radius and 0.5° start radius.')
    if config['preview_ms'] != 300 or config['mask_ms'] != 400:
        raise ValueError('The reporting protocol requires a 300 ms preview and 400 ms mask.')
    optimization = config['spatial_optimization']
    if (optimization['strategy'] not in ('prefix_uniform','profile_balanced')
            or optimization['prefix_radius_deg'] != 1.0
            or not 0 < optimization['profile_fraction'] <= 1
            or optimization['candidate_count'] < 1000
            or optimization['prefix_weight'] < 0):
        raise ValueError('Invalid spatial optimization configuration.')
    return config



def selected_screen(index):
    import pyglet
    screens = pyglet.canvas.get_display().get_screens()
    if index >= len(screens):
        raise ValueError(f'Screen {index} unavailable. Detected {len(screens)} display(s).')
    return screens[index]


def configure_display(config, check=False):
    """Resolve the selected desktop before calculating any stimulus geometry."""
    index = config['screen']
    if type(index) is not int or index not in (0, 1):
        raise ValueError('screen must be 0 or 1.')
    profile = dict(config['screens'][str(index)])
    if not profile.get('screen_size_cm'):
        raise ValueError(f'Set screens.{index}.screen_size_cm to the measured width and height in cm.')
    if check:
        resolution = config['check_resolution_px']
    else:
        screen = selected_screen(index)
        resolution = [screen.width, screen.height]
        print(f'Screen {index}: {screen.width} x {screen.height} logical pixels')
    profile['logical_resolution_px'] = resolution
    return dict(config, display_profile=profile)


def angular_display_config(config, distance_cm, *, radius_deg=None):
    snake = config['snake_display']
    profile = dict(config.get('display_profile', {}))
    distance_cm = profile.get('viewing_distance_cm') if distance_cm is None else distance_cm
    default_radius = snake.get('area_radius_deg')
    angle = default_radius if radius_deg is None else radius_deg
    if angle != 2:
        raise ValueError('The reporting protocol requires a 2° stimulus radius.')
    if (not isinstance(distance_cm, (int,float)) or not math.isfinite(distance_cm) or distance_cm <= 0
            or not isinstance(angle, (int,float)) or not 0 < angle < 90):
        raise ValueError('Viewing distance must be positive and the angular radius must be between 0 and 90 degrees.')
    profile['viewing_distance_cm'] = distance_cm
    for key in ('screen_size_cm', 'logical_resolution_px'):
        dimensions = profile.get(key)
        if not isinstance(dimensions, (list,tuple)) or len(dimensions) != 2 or any(
            not isinstance(side, (int,float)) or not math.isfinite(side) or side <= 0 for side in dimensions
        ):
            raise ValueError(f'{key} must contain a positive width and height.')
    radius_cm = distance_cm * math.tan(math.radians(angle))
    logical_radii = [radius_cm * pixels / cm for pixels, cm in
                     zip(profile['logical_resolution_px'], profile['screen_size_cm'])]
    radius = min(logical_radii)
    diameter = 2 * radius
    angular = dict(profile=profile, radius_deg=angle, radius_cm=radius_cm,
                   render_radius_logical_px=radius)
    rendered = dict(config, snake_panel_width_px=diameter, snake_panel_height_px=diameter,
                    display_area_radius_deg=angle, display_profile=profile, display_area_radius_px=radius,
                    angular_display=angular)
    if diameter >= min(profile['logical_resolution_px']):
        raise ValueError('The circular stimulus area is larger than the configured display.')
    pixels_per_cm = min(pixels / cm for pixels, cm in
                        zip(profile['logical_resolution_px'], profile['screen_size_cm']))
    lengths = {}
    for key in ('hexagon_side_deg', 'hexagon_outline_deg', 'marker_outline_deg'):
        degrees = snake.get(key)
        if not isinstance(degrees, (int,float)) or not 0 < degrees < 90:
            raise ValueError(f'snake_display.{key} must be between 0 and 90 degrees.')
        lengths[key] = 2 * distance_cm * pixels_per_cm * math.tan(math.radians(degrees / 2))
    start_radius = distance_cm * pixels_per_cm * math.tan(math.radians(config['start_radius_deg']))
    rendered['start_radius_px'] = start_radius
    angular.update(start_radius_deg=config['start_radius_deg'], start_radius_logical_px=start_radius)
    side = lengths['hexagon_side_deg']
    rendered.update(stimulus_px=shared.CANVAS * side / shared.RADIUS,
                    cell_outline_logical_px=lengths['hexagon_outline_deg'],
                    marker_outline_logical_px=lengths['marker_outline_deg'])
    angular.update({key: snake[key] for key in lengths}, hexagon_side_logical_px=side)
    return rendered


def seed_for(seed, condition, purpose, attempt=0):
    value = f'report-v4:{seed}:{condition}:{purpose}:{attempt}'
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:4], 'big')


def shuffled_ranks(config, stage, order_rng):
    if stage == 'test':
        ranks = config['ranks']*config['trials_per_rank']
    else:
        ranks = config['ranks']
        repeats, extra = divmod(config['practice_trials'], len(ranks))
        ranks = ranks * repeats + order_rng.sample(ranks, extra)
    order_rng.shuffle(ranks)
    return ranks


def build_plan(seed, condition, config, stage='test', attempt=0, used_layouts=None):
    # A shared seed reproduces the cumulative dot patterns and trial order.
    order_seed = seed_for(seed, condition, stage+'-order', attempt)
    layout_stream_seed = seed_for(seed, condition, stage+'-layouts', attempt)
    ranks = shuffled_ranks(config, stage, random.Random(order_seed))
    layout_rng = random.Random(layout_stream_seed)
    used = used_layouts if used_layouts is not None else set()
    selected = stimulus_pool.select_layouts(config, condition, ranks, layout_rng, used)
    occurrences, trials = Counter(), []
    for index, (rank, layout) in enumerate(zip(ranks, selected, strict=True),1):
        occurrences[rank] += 1
        trials.append(dict(stage=stage, block_index=0, practice_attempt=attempt,
            trial_index=index, rank=rank, rank_occurrence=occurrences[rank], order_seed=order_seed,
            layout_stream_seed=layout_stream_seed, **layout))
    return trials



class Selection(shared.Selection):
    def score(self,rank,onset,offset):
        result = super().score(rank,onset,offset)
        stamp = self.confirmed_at
        result.update(rt_s=stamp-offset if stamp is not None else '',
            rt_stimulus_onset_s=stamp-onset if stamp is not None else '',
            rt_response_screen_s=stamp-self.onset if stamp is not None else '',
            signed_error=self.value-rank if stamp is not None else '',
            absolute_error=abs(self.value-rank) if stamp is not None else '',
            missing_response=int(stamp is None),
            first_navigation_from_offset_s=self.history[0]['timestamp_s']-offset if self.history else '')
        return result


def summarize(rows):
    correct = [r for r in rows if r.get('correct') in (1,'1')]
    rt = [float(r['rt_s']) for r in correct]
    errors = [float(r['signed_error']) for r in rows if r.get('signed_error','') != '']
    return dict(trials=len(rows),correct=len(correct),accuracy=len(correct)/len(rows) if rows else None,
        mean_correct_rt_s=statistics.mean(rt) if rt else None,
        median_correct_rt_s=statistics.median(rt) if rt else None,
        sd_correct_rt_s=statistics.stdev(rt) if len(rt)>1 else None,
        mean_signed_error=statistics.mean(errors) if errors else None,
        mean_absolute_error=statistics.mean(map(abs,errors)) if errors else None)


class Session:
    save = shared.Session.save
    write_trial = shared.Session.write_trial


    def register_trials(self,trials):
        known = {p['layout_id'] for p in self.meta['layouts']}
        for trial in trials:
            if trial['layout_id'] not in known:
                self.meta['layouts'].append({k:trial[k] for k in
                    ['layout_id','layout_seed','layout_sha256','layout_coordinates']})
                known.add(trial['layout_id'])
        self.save()

    def start_block(self,trials):
        index = len(self.meta['blocks'])+1
        for trial in trials:
            trial['block_index'] = index
        self.meta['blocks'].append(dict(block_index=index,stage=trials[0]['stage'],
            practice_attempt=trials[0]['practice_attempt'],planned_trials=len(trials)))
        self.register_trials(trials)

    def finish(self):
        test = [r for r in self.rows if r['stage']=='test' and r['trial_status']=='completed']
        self.meta['test_summary'] = dict(overall=summarize(test),by_rank={str(rank):
            summarize([r for r in test if r['rank']==rank]) for rank in self.config['ranks']})
        self.save()
        if not self.handle.closed:
            self.handle.close()


class Presenter(shared.Presenter):
    def __init__(self,args,config,condition,session):
        from psychopy import visual,core
        self.visual,self.core,self.session = visual,core,session
        screen = selected_screen(config['screen'])
        angular = config.get('angular_display')
        if angular and [screen.width, screen.height] != angular['profile']['logical_resolution_px']:
            raise ValueError(f'Display setting mismatch: detected {screen.width} × {screen.height} logical pixels; '
                             f'expected {angular["profile"]["logical_resolution_px"]}. Check macOS display scaling.')
        available = (screen.width,screen.height) if args.fullscreen else (screen.width-80,screen.height-120)
        scale = min(1.,available[0]/config['window_size_px'][0],available[1]/config['window_size_px'][1])
        size = [screen.width,screen.height] if args.fullscreen else [int(n*scale) for n in config['window_size_px']]
        if angular:
            scale = 1.
        if angular and min(size) <= 2 * config['display_area_radius_px']:
            raise ValueError('The circular stimulus area does not fit the reporting window.')
        self.config = dict(config)
        for key in ('stimulus_px','snake_panel_width_px','snake_panel_height_px'):
            self.config[key] *= scale
        self.win = visual.Window(size=size,screen=config['screen'],fullscr=args.fullscreen,winType='pyglet',units='pix',
            color=config['background_rgb255'],colorSpace='rgb255',waitBlanking=True,checkTiming=False)
        content_scale = self.win.getContentScaleFactor()
        self.logical_size = [float(n)/content_scale for n in self.win.size]
        if angular and any(abs(actual - requested) > 1 for actual, requested in zip(self.logical_size, size)):
            raise ValueError('The reporting window changed size after opening; cannot verify the angular display.')
        for outline in ('cell_outline', 'marker_outline'):
            logical_key = outline + '_logical_px'
            if logical_key in config:
                self.config[outline + '_framebuffer_px'] = config[logical_key] * content_scale
        self.input = shared.KeyInput(self.win,core.getTime)
        self.text = visual.TextStim(self.win,height=25*scale,wrapWidth=self.logical_size[0]-100*scale,
            color='white',font='Arial',autoLog=False)
        prompt = 'Which rank was marked?'
        self.prompt = visual.TextStim(self.win,text=prompt,pos=(0,120*scale),
            height=25*scale,color='white',font='Arial',autoLog=False)
        spacing = min(70*scale,(self.logical_size[0]-120*scale)/8)
        self.scale_x = [(rank-5)*spacing for rank in range(1,10)]
        self.scale_line = visual.Line(self.win,start=(self.scale_x[0],0),end=(self.scale_x[-1],0),
            lineColor='white',lineWidth=2*scale,autoLog=False)
        self.scale_ticks = [visual.Line(self.win,start=(x,-8*scale),end=(x,8*scale),
            lineColor='white',lineWidth=2*scale,autoLog=False) for x in self.scale_x]
        self.scale_labels = [visual.TextStim(self.win,text=str(rank),pos=(x,-42*scale),height=30*scale,
            color='white',font='Arial',autoLog=False) for rank,x in enumerate(self.scale_x,1)]
        self.scale_marker = visual.Circle(self.win,radius=12*scale,edges=128,fillColor=(245,42,47),
            lineColor=(245,42,47),colorSpace='rgb255',autoLog=False)
        # Vector arrows avoid font-dependent missing/line-only arrow glyphs.
        arrow = [(-12,-2),(3,-2),(3,-7),(12,0),(3,7),(3,2),(-12,2)]
        self.help_arrows = [visual.ShapeStim(self.win,vertices=[(d*x*scale,y*scale) for x,y in arrow],
            pos=(x*scale,-115*scale),fillColor='white',lineColor='white',closeShape=True,autoLog=False)
            for d,x in [(-1,-245),(1,-205)]]
        self.scale_help = visual.TextStim(self.win,text='move     SPACE : confirm',pos=(40*scale,-115*scale),
            height=22*scale,color='white',font='Arial',autoLog=False)
        self.selected_value = 5
        self.cache = {}
        self.response_cache = {}
        self.hz = self.measure_refresh()
        session.meta.update(measured_refresh_hz=self.hz,screen_index=config['screen'],
            window_client_size_px=list(map(int,self.win.clientSize)),logical_window_size_px=self.logical_size,
            framebuffer_size_px=list(map(int,self.win.frameBufferSize)),
            content_scale_factor=self.win.getContentScaleFactor(),rendered_configuration=self.config,
            display_fit_scale=scale,python_executable=sys.executable,psychopy_version=__import__('psychopy').__version__,
            fixation_policy='No fixation cross. Uniform background during the post-stimulus blank.',
            response_display='Question above 1–9 line; marker begins at the planned random position; arrows move, SPACE confirms; no minimum duration.')
        session.save()


    def prepare_response_scale(self):
        # Prepare every scale state outside timed trials. Text recoloring and
        # initial glyph/texture uploads otherwise stall the first response frame.
        if not self.response_cache:
            visual = self.visual
            for value in range(1,10):
                self.selected_value=value
                self.win.clearBuffer(); self.draw_response()
                capture=visual.BufferImageStim(self.win,buffer='back',rect=(-1,1,1,-1),
                    stim=[self.prompt,self.scale_line]+self.scale_ticks+self.scale_labels+
                         [self.scale_marker]+self.help_arrows+[self.scale_help],
                    interpolate=False,autoLog=False)
                pixels=capture.image.copy()
                del capture
                image=visual.ImageStim(self.win,image=pixels,units='pix',size=self.logical_size,
                    interpolate=False,autoLog=False)
                self.response_cache[value]=image
                image.draw(); self.win.clearBuffer()
            self.selected_value=5

    def draw(self,phase,trial):
        if phase=='stimulus':
            self.cache[trial['layout_id']].draw()
        elif phase=='response_screen':
            self.response_cache[self.selected_value].draw()

    def draw_response(self):
        self.prompt.draw(); self.scale_line.draw()
        for item in self.scale_ticks+self.help_arrows:
            item.draw()
        for rank,label in enumerate(self.scale_labels,1):
            label.color = 'red' if rank==self.selected_value else 'white'
            label.draw()
        self.scale_marker.pos = (self.scale_x[self.selected_value-1],0)
        self.scale_marker.draw(); self.scale_help.draw()

    def close(self):
        # Release each image exactly once while its own window context is alive.
        getattr(self,'cache',{}).clear()
        getattr(self,'response_cache',{}).clear()
        gc.collect()
        if hasattr(self,'win'):
            self.win.close()

    def collect(self,active):
        self.input.poll()
        received = sorted(self.input.before(float('inf')),key=lambda e:e[0])
        active['events'].extend(received)
        if active['selector'] is not None:
            for stamp,key in received:
                active['selector'].process(stamp,key)

