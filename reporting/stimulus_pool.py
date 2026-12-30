"""Balanced whole-run assignment on a common, deterministic snake candidate bank."""
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import math
import random

import numpy as np
from scipy.optimize import linear_sum_assignment

import layouts
import snake_layout
import report_shared as shared

ORDERED = ('O', 'C', 'H', 'K')


@lru_cache(maxsize=3)
def candidate_bank(eligible, starts, count, pool_seed, prefix_cells):
    """Fixed bank conditioned on actual display geometry; disjoint shape partitions."""
    rng = random.Random(pool_seed)
    domains = set(eligible)
    records = {condition: defaultdict(list) for condition in ORDERED}
    seen = set()
    for i in range(count):
        start = starts[i % len(starts)]
        for _ in range(1000):
            seed = rng.getrandbits(32)
            try:
                path = snake_layout.generate(random.Random(seed), domains, start, set(prefix_cells))
            except RuntimeError:
                continue
            digest = layouts.layout_digest(path)
            if digest not in seen:
                break
        else:
            raise RuntimeError('Could not generate the requested unique candidate bank.')
        seen.add(digest)
        condition = ORDERED[int(digest[:16], 16) % len(ORDERED)]
        records[condition][start].append((digest, seed, tuple(path)))
    return records


def balanced_slots(starts, count, rng):
    slots = list(starts) * (count // len(starts))
    slots.extend(rng.sample(starts, count % len(starts)))
    rng.shuffle(slots)
    return slots


def profile_balanced_layouts(config, ranks, rng, used, starts, pool, eccentricities, anchor_mean):
    """Select rank-independent compact profiles, stratified by start and score.

    Both halves of the compact candidate subset contribute one path per central
    start per formal rank. Rank does not enter the profile score or within-band
    sampling. All ranks therefore sample the same preview profile distributions.
    """
    settings=config['spatial_optimization']
    by_rank=defaultdict(list)
    # First allocate the start slots for the entire formal block.
    requests=defaultdict(list)
    for rank,n in sorted(Counter(ranks).items()):
        for slot,start in enumerate(balanced_slots(starts,n,rng)):
            requests[start].append((rank,slot))
    for start,slots in requests.items():
        scored=sorted(pool[start],key=lambda record: (
            sum((eccentricities[cell]-anchor_mean)**2 for cell in record[2][:9])/9,
            record[0]))
        # Keep a reusable common candidate subset per start. Require enough
        # reserve for both bands; the actual radius constraints are unchanged.
        formal_slots = math.ceil(config['trials_per_rank']/len(starts))*len(config['ranks'])
        n=max(2*formal_slots+4, math.ceil(len(scored)*settings['profile_fraction']))
        compact=scored[:n]
        if len(compact)<n:
            raise RuntimeError('Insufficient profile-balanced candidates for central start.')
        cut=len(compact)//2
        bands=[[record for record in group if record[0] not in used]
               for group in (compact[:cut],compact[cut:])]
        # In a full formal block there are two slots per rank/start.
        # Alternate bands within that pair; randomly choose the band for
        # a single practice slot. Assignment of a path within each band is random.
        rank_counts=Counter()
        first_band={rank:rng.randrange(2) for rank,_ in slots}
        for rank,slot in slots:
            band=(first_band[rank]+rank_counts[rank])%2
            rank_counts[rank]+=1
            if bands[band]:
                record=bands[band].pop(rng.randrange(len(bands[band])))
            else:
                # A participant may repeat practice indefinitely. Expand to the
                # next most compact unused candidate only when a band is exhausted.
                record=next((r for r in scored[n:] if r[0] not in used),None)
                if record is None:
                    raise RuntimeError('Profile candidate pool exhausted.')
                band=2
            digest,seed,path=record
            used.add(digest)
            snake_layout.validate(path)
            shared.check_geometry(config,[path],
                                  (config['snake_panel_width_px'],config['snake_panel_height_px']))
            by_rank[rank].append(dict(layout_id='generated-'+digest[:16],layout_seed=seed,
                layout_sha256=digest,layout_coordinates=path,assigned_goal_cell=None,
                endpoint_mismatch_deg=None,profile_band=band))
    for selected in by_rank.values():
        rng.shuffle(selected)
    return [by_rank[rank].pop() for rank in ranks]


def configured_bank(config, eligible, starts):
    settings = config['spatial_optimization']
    profile = config['display_profile']
    side = config['angular_display']['hexagon_side_logical_px']
    sx, sy = [cm/px for px, cm in zip(profile['logical_resolution_px'], profile['screen_size_cm'])]
    def within_prefix(cell):
        x,y = snake_layout.lattice_position(cell, side)
        return math.degrees(math.atan(math.hypot(x*sx,y*sy)/profile['viewing_distance_cm'])) <= settings['prefix_radius_deg']
    prefix_cells = tuple(sorted(c for c in eligible if within_prefix(c)))
    return candidate_bank(tuple(sorted(eligible)), tuple(starts), settings['candidate_count'], settings['pool_seed'], prefix_cells)


def select_layouts(config, condition, ranks, rng, used):
    """Match start and endpoint marginal distributions across rank and condition.

    Each full round assigns every central start to one desired central endpoint.
    Assignment minimizes spatial mismatch, then favors prefix means close to the
    central-anchor mean. Random jitter picks varied candidates among similar paths.
    """
    eligible, starts = layouts.snake_domain(config)
    starts = tuple(starts)
    settings = config['spatial_optimization']
    bank = configured_bank(config, eligible, starts)
    side = config['angular_display']['hexagon_side_logical_px']
    profile = config['display_profile']
    cm_per_px = [cm/px for px, cm in zip(profile['logical_resolution_px'], profile['screen_size_cm'])]
    # Distances in angular units, using the same physical conversion as drawing.
    def position(cell):
        x,y = snake_layout.lattice_position(cell, side)
        x,y = x*cm_per_px[0], y*cm_per_px[1]
        distance = math.hypot(x,y)
        angle = math.degrees(math.atan(distance / profile['viewing_distance_cm']))
        return (x*angle/distance,y*angle/distance) if distance else (0.,0.)

    positions = {cell: position(cell) for cell in eligible}
    eccentricities = {cell: math.hypot(*pos) for cell,pos in positions.items()}
    anchor_mean = sum(eccentricities[cell] for cell in starts)/len(starts)
    # Condition code partitions the shared bank, to avoid repeated complete
    # layouts across these conditions even when the same seed is used.
    pool = bank[condition]
    if settings.get('strategy','endpoint_matched') == 'profile_balanced':
        return profile_balanced_layouts(config,ranks,rng,used,starts,pool,eccentricities,anchor_mean)
    if settings['strategy'] == 'prefix_uniform':
        selected = defaultdict(list)
        available = {start:[r for r in pool[start] if r[0] not in used] for start in starts}
        for rank, count in sorted(Counter(ranks).items()):
            for start in balanced_slots(starts,count,rng):
                choices = available[start]
                if not choices:
                    raise RuntimeError('Prefix candidate pool exhausted.')
                digest,seed,path = choices.pop(rng.randrange(len(choices)))
                used.add(digest)
                snake_layout.validate(path)
                shared.check_geometry(config,[path], (config['snake_panel_width_px'],config['snake_panel_height_px']))
                selected[rank].append(dict(layout_id='generated-'+digest[:16],layout_seed=seed,
                    layout_sha256=digest,layout_coordinates=path,assigned_goal_cell=None,
                    endpoint_mismatch_deg=None,profile_band=None))
        return [selected[rank].pop() for rank in ranks]
    by_rank = {}
    rank_order = sorted(Counter(ranks))
    rng.shuffle(rank_order)
    for rank in rank_order:
        count = ranks.count(rank)
        selected = []
        start_slots = balanced_slots(starts, count, rng)
        goal_slots = balanced_slots(starts, count, rng)
        # A partial practice round may have different random start and goal
        # subsets, including rank 1, where the endpoint is the start.
        for begin in range(0, count, len(starts)):
            # Full formal rounds use one of each central centre on each side.
            size = min(len(starts), count-begin)
            if size == len(starts):
                a,b = list(starts),list(starts)
                rng.shuffle(a); rng.shuffle(b)
            else:
                a=start_slots[begin:begin+size]
                b=goal_slots[begin:begin+size]
                if rank == 1: b=list(a)
            costs = np.full((size,size), np.inf)
            chosen = {}
            for i,start in enumerate(a):
                records = [record for record in pool[start] if record[0] not in used]
                if not records:
                    raise RuntimeError('Central start candidate pool exhausted.')
                endpoints = np.asarray([positions[r[2][rank-1]] for r in records])
                means = np.asarray([sum(eccentricities[cell] for cell in r[2][:rank])/rank for r in records])
                # Prioritize the endpoint position, but use remaining freedom
                # to reduce cumulative/connected dots' mean eccentricity.
                prefix_cost = settings['prefix_weight'] * np.abs(means-anchor_mean)
                jitter = np.asarray([rng.random() * .025 for _ in records])
                for j,goal in enumerate(b):
                    endpoint_distance = np.linalg.norm(endpoints-np.asarray(positions[goal]),axis=1)
                    score = 4*endpoint_distance + prefix_cost + jitter
                    best = int(np.argmin(score))
                    costs[i,j] = score[best]
                    chosen[i,j] = records[best]
            rows,cols = linear_sum_assignment(costs)
            for i,j in zip(rows,cols):
                digest,seed,path = chosen[i,j]
                # Whole rounds have distinct start centres; the partial round
                # samples distinct starts. No selected identity can repeat.
                if digest in used:
                    raise RuntimeError('Unexpected duplicate candidate assignment.')
                used.add(digest)
                snake_layout.validate(path)
                shared.check_geometry(config, [path],
                                      (config['snake_panel_width_px'],config['snake_panel_height_px']))
                selected.append(dict(layout_id='generated-'+digest[:16], layout_seed=seed,
                    layout_sha256=digest, layout_coordinates=path,
                    assigned_goal_cell=b[j], endpoint_mismatch_deg=math.dist(positions[path[rank-1]],positions[b[j]]),
                    profile_band=None))
        rng.shuffle(selected)
        by_rank[rank] = iter(selected)
    return [next(by_rank[rank]) for rank in ranks]


def bank_metadata(config):
    eligible, starts = layouts.snake_domain(config)
    settings = config['spatial_optimization']
    bank = configured_bank(config, eligible, starts)
    records = sorted(record for group in bank.values() for paths in group.values() for record in paths)
    return dict(candidate_count=len(records), pool_seed=settings['pool_seed'],
                bank_sha256=hashlib.sha256(json.dumps(records,separators=(',', ':')).encode()).hexdigest(),
                strategy=settings.get('strategy','endpoint_matched'), profile_fraction=settings.get('profile_fraction'),
                partition_counts={condition:sum(map(len,group.values())) for condition,group in bank.items()},
                central_cells=starts, endpoint_goal=('shared compact first-nine radial profile bands' if settings.get('strategy')=='profile_balanced'
                               else 'uniform paths per balanced central start'),
                prefix_weight=settings['prefix_weight'], endpoint_weight=4, score_jitter_deg=.025,
                prefix_radius_deg=settings['prefix_radius_deg'], candidate_rule='randomized DFS with first nine centres inside prefix radius', condition_partition='normalized layout hash mod 4')
