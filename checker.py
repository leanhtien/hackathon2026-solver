"""Local re-implementation of the official checker rules, for self-validation
before submitting. Mirrors the spec in '02 - De thi IT Hackathon 2026':
  - rigid-transform (rotation + translation only) fit of submitted vertices to
    the original polygon, via mean vertex + complex-number rotation fit
  - in-fabric check with epsilon tolerance
  - pairwise gap (Euclidean distance) check, g=1mm, epsilon tolerance
  - completeness check per set_id (every piece type present with exact quantity)
Conservative by design: anything ambiguous is treated as a violation, so a
solution this checker accepts is safe to submit.
"""
import math
from collections import defaultdict

from shapely.geometry import Polygon, Point
from shapely.strtree import STRtree

from io_utils import load_input, polygon_area

EPS = 1e-6
GAP = 1.0


def fit_polygon(local_vertices, submitted_vertices):
    """local_vertices: (Pi - mean(P)) for the original piece, in the SAME
    order as submitted_vertices. Returns (ok, fitted_vertices, max_residual)."""
    if len(local_vertices) != len(submitted_vertices):
        return False, None, None
    n = len(local_vertices)
    qx = sum(v[0] for v in submitted_vertices) / n
    qy = sum(v[1] for v in submitted_vertices) / n
    # local_vertices are already centered on the original centroid (mean-based,
    # see note below); q_i centered on submitted mean.
    num = 0.0 + 0.0j
    for (px, py), (vx, vy) in zip(local_vertices, submitted_vertices):
        p = complex(px, py)
        q = complex(vx - qx, vy - qy)
        num += p.conjugate() * q
    if abs(num) < 1e-15:
        # Degenerate (e.g. all points coincide) - treat rotation as 0.
        rot = 1.0 + 0.0j
    else:
        rot = num / abs(num)
    fitted = []
    max_res = 0.0
    for (px, py), (vx, vy) in zip(local_vertices, submitted_vertices):
        p = complex(px, py)
        fx = qx + (rot * p).real
        fy = qy + (rot * p).imag
        fitted.append((fx, fy))
        max_res = max(max_res, math.hypot(vx - fx, vy - fy))
    return True, fitted, max_res


def check_solution(input_path, placements):
    """placements: list of dicts as produced by io_utils.write_output's input
    (set_id, piece_id, vertices or center). Returns a report dict."""
    L, W, piece_types = load_input(input_path)
    by_id = {pt.id: pt for pt in piece_types}
    required = {pt.id: pt.quantity for pt in piece_types}
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)

    errors = []
    shapes = []        # list of (shapely_geom, set_id, piece_id, idx)
    bounds_ok = []
    recentered_local = {}
    for pt in piece_types:
        if pt.is_circle:
            continue
        n = len(pt.vertices)
        mx = sum(v[0] for v in pt.vertices) / n
        my = sum(v[1] for v in pt.vertices) / n
        recentered_local[pt.id] = [(x - mx, y - my) for x, y in pt.vertices]

    out_of_bounds_idx = set()
    sets = defaultdict(list)  # set_id -> list of piece_id
    for idx, pl in enumerate(placements):
        sid = pl["set_id"]
        pid = pl["piece_id"]
        sets[sid].append(pid)
        pt = by_id.get(pid)
        if pt is None:
            errors.append(f"[{idx}] unknown piece_id {pid!r}")
            shapes.append((None, sid, pid, idx))
            continue
        if pt.is_circle:
            cx, cy = pl["center"]
            ok_bounds = (cx - pt.radius >= -EPS and cx + pt.radius <= L + EPS and
                         cy - pt.radius >= -EPS and cy + pt.radius <= W + EPS)
            if not ok_bounds:
                errors.append(f"[{idx}] circle {pid} out of fabric bounds")
                out_of_bounds_idx.add(idx)
            geom = Point(cx, cy).buffer(pt.radius, resolution=64)
            shapes.append((geom, sid, pid, idx))
        else:
            verts = pl.get("vertices")
            if verts is None or len(verts) != len(pt.vertices):
                errors.append(f"[{idx}] piece {pid} missing/short vertex list")
                shapes.append((None, sid, pid, idx))
                continue
            ok, fitted, res = fit_polygon(recentered_local[pid], verts)
            if not ok or res > EPS:
                errors.append(f"[{idx}] piece {pid} not a rigid transform of "
                              f"input (residual={res})")
                shapes.append((None, sid, pid, idx))
                continue
            xs = [p[0] for p in fitted]
            ys = [p[1] for p in fitted]
            ok_bounds = (min(xs) >= -EPS and max(xs) <= L + EPS and
                         min(ys) >= -EPS and max(ys) <= W + EPS)
            if not ok_bounds:
                errors.append(f"[{idx}] piece {pid} out of fabric bounds")
                out_of_bounds_idx.add(idx)
            geom = Polygon(fitted)
            if not geom.is_valid:
                geom = geom.buffer(0)
            shapes.append((geom, sid, pid, idx))

    valid_idx = set(i for i, (g, *_r) in enumerate(shapes) if g is not None)
    bad_idx = (set(range(len(shapes))) - valid_idx) | out_of_bounds_idx

    # Gap check via broad-phase (buffer by GAP/2) then exact distance.
    geoms = [shapes[i][0] for i in valid_idx]
    idx_list = [i for i in valid_idx]
    if geoms:
        buffered = [g.buffer(GAP / 2.0 + 1e-9) for g in geoms]
        tree = STRtree(buffered)
        for k in range(len(buffered)):
            i = idx_list[k]
            for jj in tree.query(buffered[k]):
                jj = int(jj)
                if jj <= k:
                    continue  # count each pair once, skip self
                real_j = idx_list[jj]
                d = geoms[k].distance(geoms[jj])
                if d < GAP - EPS:
                    errors.append(f"gap violation between placement {i} and {real_j} "
                                  f"(distance={d:.6f}mm)")
                    bad_idx.add(i)
                    bad_idx.add(real_j)

    # Completeness per set_id, and propagate bad pieces to invalidate the whole set.
    set_ok = {}
    for sid, pids in sets.items():
        counts = defaultdict(int)
        for pid in pids:
            counts[pid] += 1
        complete = (dict(counts) == required)
        set_ok[sid] = complete

    bad_sets = set()
    for i in bad_idx:
        bad_sets.add(shapes[i][1])
    n = sum(1 for sid, ok in set_ok.items() if ok and sid not in bad_sets)

    WA = L * W - n * area_per_set
    usage = (n * area_per_set) / (L * W) if L * W > 0 else 0.0
    return {
        "valid": len(errors) == 0,
        "n": n,
        "WA": WA,
        "usage": usage,
        "errors": errors,
        "set_ok": set_ok,
        "bad_sets": bad_sets,
    }
