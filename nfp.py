"""Exact No-Fit-Polygon (NFP) primitives built on pyclipper's Minkowski sum
and polygon offsetting. This replaces the flawed v3 "profile" approximation:
every operation here is exact polygon algebra (not a 1D/column proxy), so
the geometric safety argument actually holds. We still keep a small extra
safety margin (round-join arc chording can under-shoot the true offset by a
sub-mm amount) and still re-verify everything with checker.py afterwards -
belt and suspenders.
"""
import math

import pyclipper as pc

SCALE = 100000.0          # pyclipper needs integer coordinates
ARC_TOL = 0.02 * SCALE     # max chord deviation for round joins, in scaled units
GAP = 1.0
GAP_SAFE = GAP + 0.1       # extra margin to absorb arc-chording error


def to_int(poly):
    return [(int(round(x * SCALE)), int(round(y * SCALE))) for x, y in poly]


def to_float(poly):
    return [(x / SCALE, y / SCALE) for x, y in poly]


def negate(poly):
    return [(-x, -y) for x, y in poly]


def bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def circle_as_polygon(radius, n=64):
    """Circumscribed regular n-gon (strictly contains the true circle), so
    using it as the fixed/placed shape in an NFP never under-estimates the
    forbidden region."""
    r = radius / math.cos(math.pi / n)
    return [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def inflate(poly_float, dist):
    """Offset a polygon outward by `dist` (round join), returning float
    coords. dist should already include any desired safety margin."""
    pco = pc.PyclipperOffset()
    pco.ArcTolerance = ARC_TOL
    pco.AddPath(to_int(poly_float), pc.JT_ROUND, pc.ET_CLOSEDPOLYGON)
    res = pco.Execute(dist * SCALE)
    if not res:
        return None
    # Pick the largest-area result (offsetting a simple polygon outward
    # should yield one piece, but be defensive).
    best = max(res, key=lambda p: abs(_signed_area_int(p)))
    return to_float(best)


def _signed_area_int(poly):
    s = 0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def nfp_forbidden_regions(placed_poly, inflated_moving_local):
    """NFP(placed_poly, moving) = placed_poly (+) (-moving). Clipper's
    MinkowskiSum sweep can emit tiny spurious extra loops alongside the real
    region (observed: ~1mm artifacts next to a ~200mm main shape) - a known
    quirk also worked around the same way by other NFP-based nesters (e.g.
    SVGnest): keep only the largest-area piece."""
    neg = negate(inflated_moving_local)
    polys = pc.MinkowskiSum(to_int(placed_poly), to_int(neg), True)
    if not polys:
        return []
    main = max(polys, key=lambda p: abs(_signed_area_int(p)))
    return [main]


# pyclipper rounds to integer units of 1/SCALE mm, and boolean ops can
# accumulate a few units of error - shrink the sheet by a hair so a piece
# that just grazes this inset is still comfortably inside the checker's
# (much stricter, 1e-6mm) exact bound, never outside it.
BOUNDS_MARGIN = 2.0 / SCALE * 10


def inner_fit_rect(L, W, moving_local_bbox):
    """Valid region (as an axis-aligned rect) for the REFERENCE POINT of a
    piece whose own (non-inflated) bbox, relative to that reference point,
    is moving_local_bbox. None if the piece cannot fit at all."""
    bx0, by0, bx1, by1 = moving_local_bbox
    lo_x, hi_x = -bx0 + BOUNDS_MARGIN, L - bx1 - BOUNDS_MARGIN
    lo_y, hi_y = -by0 + BOUNDS_MARGIN, W - by1 - BOUNDS_MARGIN
    if hi_x < lo_x - 1e-9 or hi_y < lo_y - 1e-9:
        return None
    return [(lo_x, lo_y), (hi_x, lo_y), (hi_x, hi_y), (lo_x, hi_y)]


def best_feasible_point(ifp_rect, placed_polys, inflated_moving_local,
                         moving_bbox_local):
    """Returns the bottom-left-most point of IFP minus union(NFPs), or None
    if infeasible. placed_polys: list of exact (non-inflated) polygons
    already on the sheet."""
    mbx0, mby0, mbx1, mby1 = moving_bbox_local
    nfp_bbox_dx = (-mbx1, -mbx0)   # (-moving).bbox x-range relative component
    nfp_bbox_dy = (-mby1, -mby0)
    ifp_x0 = min(p[0] for p in ifp_rect)
    ifp_x1 = max(p[0] for p in ifp_rect)
    ifp_y0 = min(p[1] for p in ifp_rect)
    ifp_y1 = max(p[1] for p in ifp_rect)

    clip = pc.Pyclipper()
    clip.AddPath(to_int(ifp_rect), pc.PT_SUBJECT, True)
    any_clip = False
    for placed in placed_polys:
        px0, py0, px1, py1 = bbox(placed)
        # bbox(NFP) = bbox(placed) + bbox(-moving) (Minkowski sum bbox identity)
        nx0, nx1 = px0 + nfp_bbox_dx[0], px1 + nfp_bbox_dx[1]
        ny0, ny1 = py0 + nfp_bbox_dy[0], py1 + nfp_bbox_dy[1]
        if nx1 < ifp_x0 or nx0 > ifp_x1 or ny1 < ifp_y0 or ny0 > ifp_y1:
            continue  # cannot possibly intersect the IFP rectangle
        for poly in nfp_forbidden_regions(placed, inflated_moving_local):
            if len(poly) >= 3:
                clip.AddPath(poly, pc.PT_CLIP, True)
                any_clip = True
    if any_clip:
        result = clip.Execute(pc.CT_DIFFERENCE, pc.PFT_NONZERO, pc.PFT_NONZERO)
    else:
        result = [to_int(ifp_rect)]
    if not result:
        return None
    best = None
    for poly in result:
        for x, y in poly:
            xf, yf = x / SCALE, y / SCALE
            key = (yf, xf)
            if best is None or key < best:
                best = key
    if best is None:
        return None
    y, x = best
    return x, y
