"""Lightweight 2D geometry helpers (no external deps) used by the solver's
fast collision-avoidance path. Exact validation happens separately via
checker.py / Shapely."""
import math


def rotate_points(points, theta):
    c = math.cos(theta)
    s = math.sin(theta)
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def bbox_of(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def convex_hull(points):
    """Andrew's monotone chain. Returns hull in CCW order, no repeated point."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def min_area_rect_angles(points, extra_samples=0):
    """Rotating-calipers angle search: returns the list of candidate angles
    (radians) whose bounding box, over the convex hull, has minimal area,
    one angle per hull edge (standard result: the optimal rectangle is
    always aligned with one hull edge). extra_samples adds a uniform grid of
    additional angles for a bit of robustness on near-circular shapes."""
    hull = convex_hull(points)
    n = len(hull)
    if n < 2:
        return [0.0]
    angles = set()
    best_angle = 0.0
    best_area = None
    for i in range(n):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % n]
        edge_angle = math.atan2(y2 - y1, x2 - x1)
        rot = rotate_points(hull, -edge_angle)
        minx, miny, maxx, maxy = bbox_of(rot)
        area = (maxx - minx) * (maxy - miny)
        if best_area is None or area < best_area:
            best_area = area
            best_angle = edge_angle
        angles.add(edge_angle % math.pi)
    for k in range(extra_samples):
        angles.add((k * math.pi / extra_samples) if extra_samples else 0.0)
    return sorted(angles), best_angle % math.pi
