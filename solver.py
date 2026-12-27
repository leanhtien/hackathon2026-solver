"""v1 solver: skyline (shelf) bounding-box nesting.

Heuristic: every piece instance is placed via its axis-aligned bounding box
after rotating to one of a handful of candidate angles (0/90/180/270 plus the
minimal-bounding-rectangle angle and its quarter-turns). Collision avoidance
uses a 1D skyline over the fabric's length L, with every box inflated by the
cutting gap so that any two accepted boxes are guaranteed >= GAP apart. This
never produces an invalid layout, at the cost of not exploiting concave
interlocking between pieces (a v2 improvement, see NOTES.md).
"""
import math
import time

import numpy as np

from geometry import rotate_points, bbox_of, min_area_rect_angles

GAP = 1.0


def candidate_angles_for(piece_type, extra_step_deg=15.0):
    if piece_type.is_circle:
        return [0.0]
    pts = piece_type.local_vertices
    hull_angles, best_angle = min_area_rect_angles(pts)
    base = set()
    for a in (0.0, math.pi / 2, math.pi, 3 * math.pi / 2):
        base.add(a)
    for a in (best_angle, best_angle + math.pi / 2,
              best_angle + math.pi, best_angle + 3 * math.pi / 2):
        base.add(a % (2 * math.pi))
    if extra_step_deg:
        step = math.radians(extra_step_deg)
        k = 0
        while k * step < 2 * math.pi - 1e-9:
            base.add(round(k * step, 9))
            k += 1
    return sorted(base)


class TypeCandidate:
    __slots__ = ("theta", "bw_cols", "bh_inf", "minx", "miny", "rotated_local")

    def __init__(self, theta, bw_cols, bh_inf, minx, miny, rotated_local):
        self.theta = theta
        self.bw_cols = bw_cols
        self.bh_inf = bh_inf
        self.minx = minx
        self.miny = miny
        self.rotated_local = rotated_local


def precompute_candidates(piece_type, L, extra_step_deg=15.0):
    out = []
    for theta in candidate_angles_for(piece_type, extra_step_deg=extra_step_deg):
        if piece_type.is_circle:
            r = piece_type.radius
            bw = bh = 2 * r
            minx = miny = -r
            rotated_local = None
        else:
            rotated_local = rotate_points(piece_type.local_vertices, theta)
            minx, miny, maxx, maxy = bbox_of(rotated_local)
            bw = maxx - minx
            bh = maxy - miny
        bw_cols = int(math.ceil(bw + GAP))
        bh_inf = bh + GAP
        if bw_cols > L:
            continue
        out.append(TypeCandidate(theta, bw_cols, bh_inf, minx, miny, rotated_local))
    # Try the tightest (smallest footprint) angles first - cheap win.
    out.sort(key=lambda c: c.bw_cols * c.bh_inf)
    return out


def best_position(heights, L, cand):
    bw_cols = cand.bw_cols
    if bw_cols > L:
        return None
    windows = np.lib.stride_tricks.sliding_window_view(heights, bw_cols)
    maxes = windows.max(axis=1)
    x0 = int(np.argmin(maxes))
    y0 = float(maxes[x0])
    return x0, y0


def place_instance(heights, L, W, candidates):
    best = None  # (y0, x0, cand)
    for cand in candidates:
        pos = best_position(heights, L, cand)
        if pos is None:
            continue
        x0, y0 = pos
        if y0 + cand.bh_inf > W + 1e-9:
            continue
        key = (y0, cand.bw_cols * cand.bh_inf, x0)
        if best is None or key < best[0]:
            best = (key, x0, y0, cand)
    if best is None:
        return None
    _, x0, y0, cand = best
    heights[x0:x0 + cand.bw_cols] = y0 + cand.bh_inf
    tx = x0 + GAP / 2.0 - cand.minx
    ty = y0 + GAP / 2.0 - cand.miny
    return tx, ty, cand


def solve(L, W, piece_types, time_budget=100.0, order=None, extra_step_deg=15.0,
          start=None, init_heights=None):
    """Round-based: round r attempts to place one MORE complete set (every
    type, in its required quantity, in `order` within the round). Stops at
    the first round where some type can no longer be placed, since every set
    must be fully complete - see spec ("khong duoc xep bo do dang").

    `init_heights`, if given, seeds the skyline with already-occupied space
    (e.g. from a different solver's output) - every new placement still goes
    strictly above it, so this can only ever ADD sets on top of whatever is
    already there, never invalidate it."""
    if start is None:
        start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = (L * W) / area_per_set if area_per_set > 0 else 0
    max_rounds = max(1, int(theoretical_max) + 10)

    if order is None:
        order = sorted(range(len(piece_types)), key=lambda i: -piece_types[i].area)
    cand_cache = [precompute_candidates(pt, L, extra_step_deg=extra_step_deg)
                  for pt in piece_types]
    # L need not be an integer in the input JSON (nothing in the spec
    # guarantees it) - round up so the skyline covers the sheet's full
    # length instead of silently truncating it (or, pre-fix, crashing
    # outright: np.zeros() rejects a non-integer size like 6000.0).
    heights = init_heights.copy() if init_heights is not None \
        else np.zeros(int(math.ceil(L)), dtype=np.float64)
    placed_by_type = [[] for _ in piece_types]  # list of (tx,ty,cand)
    n_complete = 0

    for _round in range(max_rounds):
        round_ok = True
        snapshot_heights = heights.copy()
        snapshot_counts = [len(p) for p in placed_by_type]
        for ti in order:
            pt = piece_types[ti]
            cands = cand_cache[ti]
            if not cands:
                round_ok = False
                break
            for _ in range(pt.quantity):
                if time.time() - start > time_budget:
                    round_ok = False
                    break
                result = place_instance(heights, L, W, cands)
                if result is None:
                    round_ok = False
                    break
                placed_by_type[ti].append(result)
            if not round_ok:
                break
        if not round_ok:
            # Roll back the partially-placed round; it doesn't count.
            heights = snapshot_heights
            for ti in range(len(piece_types)):
                del placed_by_type[ti][snapshot_counts[ti]:]
            break
        n_complete += 1
        if time.time() - start > time_budget:
            break

    placements = []
    set_counters = [0] * len(piece_types)
    for s in range(n_complete):
        set_id = s + 1
        for ti, pt in enumerate(piece_types):
            for _ in range(pt.quantity):
                tx, ty, cand = placed_by_type[ti][set_counters[ti]]
                set_counters[ti] += 1
                if pt.is_circle:
                    placements.append({
                        "set_id": set_id, "piece_id": pt.id,
                        "center": (tx, ty),
                    })
                else:
                    verts = [(x + tx, y + ty) for x, y in cand.rotated_local]
                    placements.append({
                        "set_id": set_id, "piece_id": pt.id,
                        "vertices": verts,
                    })
    elapsed = time.time() - start
    return placements, n_complete, elapsed


def _piece_maxdim(pt):
    if pt.is_circle:
        return 2 * pt.radius
    minx, miny, maxx, maxy = bbox_of(pt.local_vertices)
    return max(maxx - minx, maxy - miny)


def _piece_perimeter(pt):
    if pt.is_circle:
        return 2 * math.pi * pt.radius
    vs = pt.vertices
    n = len(vs)
    return sum(math.hypot(vs[(i + 1) % n][0] - vs[i][0],
                           vs[(i + 1) % n][1] - vs[i][1]) for i in range(n))


def search(L, W, piece_types, time_budget=110.0, seed=12345):
    """Try several type orderings (and random shuffles) within the time
    budget, keep the layout with the highest n."""
    import random

    start = time.time()
    n_types = len(piece_types)
    strategies = [
        sorted(range(n_types), key=lambda i: -piece_types[i].area),
        sorted(range(n_types), key=lambda i: -_piece_maxdim(piece_types[i])),
        sorted(range(n_types), key=lambda i: -_piece_perimeter(piece_types[i])),
        sorted(range(n_types), key=lambda i: -(piece_types[i].area *
                                                piece_types[i].quantity)),
    ]
    rng = random.Random(seed)
    best = None  # (n, placements, elapsed)
    tried = 0
    since_improvement = 0
    while True:
        remaining = time_budget - (time.time() - start)
        if remaining <= 1.0:
            break
        if strategies:
            order = strategies.pop(0)
        else:
            order = list(range(n_types))
            rng.shuffle(order)
        per_attempt_budget = min(remaining, max(5.0, remaining / 4))
        placements, n, elapsed = solve(L, W, piece_types,
                                        time_budget=per_attempt_budget,
                                        order=order, start=time.time())
        tried += 1
        if best is None or n > best[0]:
            best = (n, placements, elapsed)
            since_improvement = 0
        else:
            since_improvement += 1
        # Random restarts have shown clear diminishing returns in testing;
        # stop once a stretch of tries finds nothing better, to keep our own
        # runtime low (the spec's tie-breaker) without giving up quality.
        if tried >= 60 or (not strategies and since_improvement >= 20):
            break
    total_elapsed = time.time() - start
    return best[1], best[0], total_elapsed
