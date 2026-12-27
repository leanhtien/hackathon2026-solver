"""Nối cụm áp sát theo đường viền thật (thay vì theo khung chữ nhật bao).

Mỗi cụm k bộ (spyrrow giải, nằm trong [0, w_k] x [0, W]) có thể đặt nguyên trạng hoặc
xoay 180° quanh tâm khung. Với mỗi cặp (cụm trước, hướng) -> (cụm sau, hướng), tính
khoảng dịch tối thiểu dx của cụm sau sao cho hai cụm vẫn cách nhau >= 2G.
"""
import math

import shapely
from shapely.affinity import translate

G = 0.53          # mỗi mảnh phình G -> mảnh thật cách nhau >= 1,06 mm
EDGE = 120.0      # chỉ xét mảnh trong dải này sát mép nối


def _piece_poly(pt_by_id, p):
    pt = pt_by_id[p["piece_id"]]
    if "center" in p:
        return shapely.Point(p["center"]).buffer(pt.radius + G, quad_segs=16)
    return shapely.Polygon(p["vertices"]).buffer(G, join_style="mitre")


def oriented(cell, w, W, o):
    """Danh sách placement của cụm theo hướng o (0 hoặc 180)."""
    if o == 0:
        return cell
    out = []
    for p in cell:
        q = dict(p)
        if "center" in p:
            q["center"] = (w - p["center"][0], W - p["center"][1])
        else:
            q["vertices"] = [(w - x, W - y) for x, y in p["vertices"]]
        out.append(q)
    return out


def edge_union(pt_by_id, cell, w, side):
    polys = []
    for p in cell:
        P = _piece_poly(pt_by_id, p)
        x0, _, x1, _ = P.bounds
        if (side == "right" and x1 >= w - EDGE) or (side == "left" and x0 <= EDGE):
            polys.append(P)
    return shapely.union_all(polys)


def min_dx(UA, UB, wA, gap_safe=1.05, tol=0.05):
    """dx nhỏ nhất (cụm sau dịch dx) để UA và UB (đã phình) không chạm nhau."""
    hi = wA + gap_safe
    lo = wA - EDGE + 1.0
    if not translate(UB, lo).intersects(UA):
        return lo
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        if translate(UB, mid).intersects(UA):
            lo = mid
        else:
            hi = mid
    return hi + 0.02


def joint_table(pts, W, widths, cells):
    """saved[(kA, oA, kB, oB)] = số mm tiết kiệm so với nối theo khung (w_A + GAP_SAFE)."""
    by = {pt.id: pt for pt in pts}
    R, Lf = {}, {}
    for k, w in widths.items():
        for o in (0, 180):
            c = oriented(cells[k], w, W, o)
            R[(k, o)] = edge_union(by, c, w, "right")
            Lf[(k, o)] = edge_union(by, c, w, "left")
    out = {}
    for kA, wA in widths.items():
        for oA in (0, 180):
            for kB in widths:
                for oB in (0, 180):
                    dx = min_dx(R[(kA, oA)], Lf[(kB, oB)], wA)
                    out[(kA, oA, kB, oB)] = (wA + 1.05) - dx
    return out


SAVE_CAP = 15.0   # giới hạn số mm tiết kiệm mỗi chỗ nối (an toàn cho cụm không liền kề)
MIN_W = 40.0


def _raw_poly(pt_by_id, p):
    pt = pt_by_id[p["piece_id"]]
    if "center" in p:
        return shapely.Point(p["center"]).buffer(pt.radius, quad_segs=32)
    return shapely.Polygon(p["vertices"])


def dp_assemble_joint(L, W, pts, widths, cells, nmax, limit=None, gap_safe=1.05):
    """Như _dp_assemble nhưng mỗi cụm có thể xoay 180° và nối áp sát theo đường viền.
    Trả về (placements, n, chiều dài dùng) cho n lớn nhất có chiều dài <= limit
    (limit=None: dựng đúng nmax bộ, không giới hạn chiều dài). Lỗi -> (None, 0, inf)."""
    from solver_spyrrow import _offset_and_renumber
    if not widths or min(widths.values()) < MIN_W:
        return None, 0, math.inf
    tab = joint_table(pts, W, widths, cells)
    states = [(k, o) for k in widths for o in (0, 180)]
    INF = math.inf
    E = [dict() for _ in range(nmax + 1)]
    back = [dict() for _ in range(nmax + 1)]
    for n in range(1, nmax + 1):
        for (k, o) in states:
            if k > n:
                continue
            if k == n:
                if widths[k] < E[n].get((k, o), INF):
                    E[n][(k, o)] = widths[k]
                    back[n][(k, o)] = None
                continue
            for s1, e1 in E[n - k].items():
                sv = min(SAVE_CAP, max(0.0, tab[(s1[0], s1[1], k, o)]))
                cand = e1 + gap_safe - sv + widths[k]
                if cand < E[n].get((k, o), INF):
                    E[n][(k, o)] = cand
                    back[n][(k, o)] = s1
    if limit is None:
        n = nmax
    else:
        n = next((m for m in range(nmax, 0, -1) if E[m] and min(E[m].values()) <= limit + 1e-6), 0)
    if n == 0 or not E[n]:
        return None, 0, INF
    s = min(E[n], key=E[n].get)
    end = E[n][s]
    seq = []
    m = n
    while s is not None:
        seq.append(s)
        prev = back[m][s]
        m -= s[0]
        s = prev
    seq.reverse()
    by = {pt.id: pt for pt in pts}
    placements, x, sid = [], 0.0, 0
    prev = None
    prev_edge = None
    for (k, o) in seq:
        if prev is not None:
            sv = min(SAVE_CAP, max(0.0, tab[(prev[0], prev[1], k, o)]))
            x += widths[prev[0]] + gap_safe - sv
        cl = _offset_and_renumber(oriented(cells[k], widths[k], W, o), sid, x)
        # kiểm tra lại khe thật ở chỗ nối (mảnh thật cách nhau >= 1 mm)
        if prev_edge is not None:
            left = [_raw_poly(by, p) for p in cl if _raw_poly(by, p).bounds[0] <= x + EDGE]
            for P in left:
                for Q in prev_edge:
                    if P.distance(Q) < 1.0 + 1e-6:
                        return None, 0, INF
        prev_edge = [_raw_poly(by, p) for p in cl if _raw_poly(by, p).bounds[2] >= x + widths[k] - EDGE]
        placements.extend(cl)
        sid += k
        prev = (k, o)
    return placements, n, end
