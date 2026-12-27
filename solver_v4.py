"""v4 solver: exact No-Fit-Polygon (NFP) nesting via pyclipper's Minkowski
sum, replacing v1's bounding-box approximation with the real piece shape.
Unlike the rejected v3 ("profile skyline"), every collision test here is
true 2D polygon algebra (Minkowski sum / polygon offsetting), not a 1D
column proxy - the geometric safety argument is sound. We still keep a
small extra margin (round-join arc chording under-shoots the true offset by
a sub-mm amount - see nfp.GAP_SAFE) and still run every result through
postprocess.finalize() as a final, independent safety net.

Performance note: computing NFP against every already-placed piece from
scratch for every new instance is O(K^2) over K total placed pieces, which
blew the time budget on real (irregular, many-vertex) data in testing. We
instead keep a PER (piece-type, angle) cumulative forbidden region, updated
incrementally - each already-placed piece's NFP is computed once per
(type, angle) candidate and merged (polygon union) into that candidate's
running cache, so the total work is roughly O(K * distinct candidates)
rather than O(K^2).
"""
import time

import pyclipper as pc

from geometry import rotate_points, bbox_of, convex_hull
from solver import candidate_angles_for, _piece_maxdim, _piece_perimeter
from nfp import inflate, inner_fit_rect, bbox as nfp_bbox
from nfp import circle_as_polygon, GAP_SAFE, nfp_forbidden_regions, to_int, to_float


class RotCandidate:
    """local_poly: the REAL (possibly concave) polygon, used only to build
    the final output vertices. nfp_poly: the convex hull of local_poly, used
    for every collision computation - since nfp_poly superset= local_poly,
    hull-to-hull separation implies real-shape separation (a safe, much
    cheaper stand-in: these garment pieces often have 50-250 vertices but
    hulls of ~15-30, and pairwise NFP/union cost dominated solve time)."""
    __slots__ = ("theta", "local_poly", "nfp_poly", "bbox", "inflated", "is_circle")

    def __init__(self, theta, local_poly, nfp_poly=None, is_circle=False):
        self.theta = theta
        self.local_poly = local_poly
        self.nfp_poly = nfp_poly if nfp_poly is not None else local_poly
        self.bbox = bbox_of(local_poly)
        self.inflated = inflate(self.nfp_poly, GAP_SAFE)
        self.is_circle = is_circle


def precompute_rot_candidates(piece_type, max_angles=3):
    out = []
    if piece_type.is_circle:
        poly = circle_as_polygon(piece_type.radius)
        return [RotCandidate(0.0, poly, is_circle=True)]
    for theta in candidate_angles_for(piece_type, extra_step_deg=15.0):
        rotated = rotate_points(piece_type.local_vertices, theta)
        hull = convex_hull(rotated)
        out.append(RotCandidate(theta, rotated, nfp_poly=hull))
    out.sort(key=lambda c: (c.bbox[2] - c.bbox[0]) * (c.bbox[3] - c.bbox[1]))
    return out[:max_angles]


class NFPCache:
    """Cumulative (unioned) forbidden region, against the growing list of
    placed pieces, for ONE (piece-type, angle) candidate."""

    __slots__ = ("processed", "forbidden")

    def __init__(self):
        self.processed = 0
        self.forbidden = []  # list of int-coordinate polygons (pyclipper fmt)

    def snapshot(self):
        return self.processed, self.forbidden

    def restore(self, snap):
        self.processed, self.forbidden = snap

    def update(self, placed_polys, inflated_local):
        new = placed_polys[self.processed:]
        if not new:
            return
        paths = list(self.forbidden)
        for p in new:
            paths.extend(nfp_forbidden_regions(p, inflated_local))
        if paths:
            pyc = pc.Pyclipper()
            pyc.AddPaths(paths, pc.PT_SUBJECT, True)
            self.forbidden = pyc.Execute(pc.CT_UNION, pc.PFT_NONZERO, pc.PFT_NONZERO)
        self.processed = len(placed_polys)


def _best_point_from_regions(ifp_rect, forbidden_polys):
    clip = pc.Pyclipper()
    clip.AddPath(to_int(ifp_rect), pc.PT_SUBJECT, True)
    if forbidden_polys:
        clip.AddPaths(forbidden_polys, pc.PT_CLIP, True)
        result = clip.Execute(pc.CT_DIFFERENCE, pc.PFT_NONZERO, pc.PFT_NONZERO)
    else:
        result = [to_int(ifp_rect)]
    if not result:
        return None
    best = None
    for poly in result:
        for x, y in poly:
            key = (y, x)
            if best is None or key < best:
                best = key
    if best is None:
        return None
    y, x = best
    from nfp import SCALE
    return x / SCALE, y / SCALE


def place_instance(L, W, placed_polys, rot_candidates, caches):
    best = None
    for ai, cand in enumerate(rot_candidates):
        if cand.inflated is None:
            continue
        ifp = inner_fit_rect(L, W, cand.bbox)
        if ifp is None:
            continue
        cache = caches[ai]
        cache.update(placed_polys, cand.inflated)
        pt = _best_point_from_regions(ifp, cache.forbidden)
        if pt is None:
            continue
        x, y = pt
        key = (y, x)
        if best is None or key < best[0]:
            best = (key, cand, x, y)
    if best is None:
        return None
    _, cand, x, y = best
    nfp_poly = [(px + x, py + y) for px, py in cand.nfp_poly]
    return nfp_poly, cand, x, y


def solve_v4(L, W, piece_types, time_budget=100.0, order=None, start=None,
             max_angles=3, init_placed_polys=None, set_id_start=1):
    """`init_placed_polys`, if given, seeds the NFP forbidden-region caches
    with already-occupied world-space polygons (e.g. from a different
    solver's output) before any new rounds are attempted - new placements
    are still required to clear every one of them by the full gap, so this
    can only ever ADD sets on top of whatever is already there, never
    invalidate it. Returned placements/n/set_id cover only the NEW sets."""
    if start is None:
        start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = (L * W) / area_per_set if area_per_set > 0 else 0
    max_rounds = max(1, int(theoretical_max) + 10)

    if order is None:
        order = sorted(range(len(piece_types)), key=lambda i: -piece_types[i].area)
    rot_cache = [precompute_rot_candidates(pt, max_angles=max_angles) for pt in piece_types]
    nfp_caches = [[NFPCache() for _ in cands] for cands in rot_cache]

    placed_polys = list(init_placed_polys) if init_placed_polys else []
    seed_count = len(placed_polys)
    placed_meta = [(None, None, None, None)] * seed_count
    n_complete = 0

    for _round in range(max_rounds):
        round_ok = True
        snap_n = len(placed_polys)
        cache_snap = [[c.snapshot() for c in caches] for caches in nfp_caches]
        for ti in order:
            pt = piece_types[ti]
            rot_candidates = rot_cache[ti]
            if not rot_candidates:
                round_ok = False
                break
            for _ in range(pt.quantity):
                if time.time() - start > time_budget:
                    round_ok = False
                    break
                result = place_instance(L, W, placed_polys, rot_candidates,
                                         nfp_caches[ti])
                if result is None:
                    round_ok = False
                    break
                poly, cand, x, y = result
                placed_polys.append(poly)
                placed_meta.append((ti, x, y, cand))
            if not round_ok:
                break
        if not round_ok:
            del placed_polys[snap_n:]
            del placed_meta[snap_n:]
            for caches, snaps in zip(nfp_caches, cache_snap):
                for c, s in zip(caches, snaps):
                    c.restore(s)
            break
        n_complete += 1
        if time.time() - start > time_budget:
            break

    placements = []
    idx = seed_count
    for s in range(n_complete):
        set_id = set_id_start + s
        for ti in order:
            pt = piece_types[ti]
            for _ in range(pt.quantity):
                ti2, x, y, cand = placed_meta[idx]
                idx += 1
                assert ti2 == ti
                if cand.is_circle:
                    placements.append({"set_id": set_id, "piece_id": pt.id,
                                        "center": (x, y)})
                else:
                    verts = [(px + x, py + y) for px, py in cand.local_poly]
                    placements.append({"set_id": set_id, "piece_id": pt.id,
                                        "vertices": verts})
    elapsed = time.time() - start
    return placements, n_complete, elapsed


def search_v4(L, W, piece_types, time_budget=110.0, input_path=None):
    """Try a few (max_angles, ordering) configurations within the budget and
    keep whichever gives the highest *checker-validated* n (testing showed
    neither more angles nor any single ordering dominates - it's file
    dependent). Needs input_path to run postprocess.finalize() per attempt;
    without it, falls back to the solver's own (unfiltered) n."""
    from postprocess import finalize as _finalize

    start = time.time()
    n_types = len(piece_types)
    area_order = sorted(range(n_types), key=lambda i: -piece_types[i].area)
    maxdim_order = sorted(range(n_types), key=lambda i: -_piece_maxdim(piece_types[i]))
    perim_order = sorted(range(n_types), key=lambda i: -_piece_perimeter(piece_types[i]))
    qty_order = sorted(range(n_types),
                        key=lambda i: -(piece_types[i].area * piece_types[i].quantity))
    # A full NFP solve needs real time (often 20-60s) to reach its natural
    # plateau, so more configs is only a win if each one still gets a
    # generous share - splitting evenly across many starves all of them.
    # Keep the list short; put the combos that won most often in testing
    # first, since earlier configs get first claim on the budget.
    configs = [
        dict(max_angles=1, order=area_order),
        dict(max_angles=3, order=area_order),
        dict(max_angles=1, order=maxdim_order),
        dict(max_angles=2, order=area_order),
        dict(max_angles=1, order=perim_order),
        dict(max_angles=1, order=qty_order),
    ]
    best = None  # (n, placements)
    for cfg in configs:
        remaining = time_budget - (time.time() - start)
        if remaining <= 2.0:
            break
        placements, n, _ = solve_v4(L, W, piece_types,
                                     time_budget=min(remaining, time_budget / 2),
                                     order=cfg["order"], start=time.time(),
                                     max_angles=cfg["max_angles"])
        if input_path is not None:
            placements, report = _finalize(input_path, placements)
            n = report["n"]
        if best is None or n > best[0]:
            best = (n, placements)
    total_elapsed = time.time() - start
    return best[1], best[0], total_elapsed
