"""Chain the two solvers: whichever wins the first round becomes the base,
then the OTHER algorithm is given a shot at packing more complete sets into
whatever space is left over. This can only ever add sets on top of a given
base (both `solve`'s `init_heights` and `solve_v4`'s `init_placed_polys`
treat the seed as read-only occupied space new pieces must clear), so it is
a strict quality upgrade over picking just one result, bounded only by the
extra time it costs.
"""
import math

import numpy as np

from geometry import bbox_of
from nfp import circle_as_polygon
from solver import solve as solve_v1
from solver_v4 import solve_v4

GAP = 1.0


def placements_to_polys(piece_types, placements):
    """World-space polygon (list of (x,y)) per placement - used to seed v4's
    NFP obstacle set regardless of which solver produced the placement."""
    by_id = {pt.id: pt for pt in piece_types}
    polys = []
    for p in placements:
        pt = by_id[p["piece_id"]]
        if "center" in p:
            cx, cy = p["center"]
            local = circle_as_polygon(pt.radius)
            polys.append([(cx + lx, cy + ly) for lx, ly in local])
        else:
            polys.append(list(p["vertices"]))
    return polys


def heights_from_placements(L, piece_types, placements):
    """1D skyline seed for v1 from arbitrary (possibly non-rectangular)
    already-placed pieces: each piece's WORLD bbox raises the floor across
    the columns it spans - exactly the invariant v1 already maintains for
    its own placements, so this is safe by the same existing proof."""
    by_id = {pt.id: pt for pt in piece_types}
    # L need not be an integer in the input JSON - see the identical fix in
    # solver.py's solve().
    heights = np.zeros(int(math.ceil(L)), dtype=np.float64)
    for p in placements:
        pt = by_id[p["piece_id"]]
        if "center" in p:
            cx, cy = p["center"]
            r = pt.radius
            x0, y0, x1, y1 = cx - r, cy - r, cx + r, cy + r
        else:
            x0, y0, x1, y1 = bbox_of(p["vertices"])
        c0 = max(0, int(math.floor(x0)))
        c1 = min(L, int(math.ceil(x1)))
        if c1 > c0:
            top = y1 + GAP
            heights[c0:c1] = np.maximum(heights[c0:c1], top)
    return heights


def extend_with_v1(L, W, piece_types, base_placements, base_n, time_budget):
    if time_budget <= 1.0:
        return base_placements, base_n, 0.0
    heights = heights_from_placements(L, piece_types, base_placements)
    order = sorted(range(len(piece_types)), key=lambda i: -piece_types[i].area)
    extra, extra_n, elapsed = solve_v1(L, W, piece_types, time_budget=time_budget,
                                        order=order, init_heights=heights)
    for p in extra:
        p["set_id"] += base_n
    return base_placements + extra, base_n + extra_n, elapsed


def extend_with_v4(L, W, piece_types, base_placements, base_n, time_budget,
                    max_angles=2):
    if time_budget <= 1.0:
        return base_placements, base_n, 0.0
    seed_polys = placements_to_polys(piece_types, base_placements)
    order = sorted(range(len(piece_types)), key=lambda i: -piece_types[i].area)
    extra, extra_n, elapsed = solve_v4(L, W, piece_types, time_budget=time_budget,
                                        order=order, init_placed_polys=seed_polys,
                                        set_id_start=base_n + 1, max_angles=max_angles)
    return base_placements + extra, base_n + extra_n, elapsed
