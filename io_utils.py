"""Read/write the JSON formats defined by the IT Hackathon 2026 problem statement."""
import json
import math


class PieceType:
    __slots__ = ("id", "quantity", "vertices", "radius", "area", "centroid",
                 "local_vertices")

    def __init__(self, id_, quantity, vertices=None, radius=None):
        self.id = id_
        self.quantity = quantity
        self.radius = radius
        if vertices is not None:
            self.vertices = [(float(x), float(y)) for x, y in vertices]
            self.area = polygon_area(self.vertices)
            self.centroid = polygon_centroid(self.vertices, self.area)
            gx, gy = self.centroid
            self.local_vertices = [(x - gx, y - gy) for x, y in self.vertices]
        else:
            self.vertices = None
            self.area = math.pi * radius * radius
            self.centroid = (0.0, 0.0)
            self.local_vertices = None

    @property
    def is_circle(self):
        return self.radius is not None


def polygon_area(vertices):
    """Signed area via the shoelace formula (positive for CCW)."""
    n = len(vertices)
    s = 0.0
    for i in range(n):
        x1, y1 = vertices[i]
        x2, y2 = vertices[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def polygon_centroid(vertices, signed_area=None):
    if signed_area is None:
        signed_area = polygon_area(vertices)
    if abs(signed_area) < 1e-12:
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        return (sum(xs) / len(xs), sum(ys) / len(ys))
    n = len(vertices)
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x1, y1 = vertices[i]
        x2, y2 = vertices[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    factor = 1.0 / (6.0 * signed_area)
    return (cx * factor, cy * factor)


def load_input(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    L = data["L"]
    W = data["W"]
    pieces = []
    for p in data["pieces"]:
        if "vertices" in p:
            pieces.append(PieceType(p["id"], p["quantity"], vertices=p["vertices"]))
        else:
            pieces.append(PieceType(p["id"], p["quantity"], radius=p["radius"]))
    return L, W, pieces


def write_output(path, placements):
    """placements: list of dicts with keys set_id, piece_id, and either
    vertices (list of [x,y]) or center ([x,y])."""
    out = {"placements": []}
    for pl in placements:
        entry = {"set_id": pl["set_id"], "piece_id": pl["piece_id"]}
        if "vertices" in pl:
            entry["vertices"] = [[round(x, 9), round(y, 9)] for x, y in pl["vertices"]]
        else:
            cx, cy = pl["center"]
            entry["center"] = [round(cx, 9), round(cy, 9)]
        out["placements"].append(entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f)
