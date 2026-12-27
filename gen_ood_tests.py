"""Generate synthetic "out-of-distribution" test files: piece characteristics
the spec explicitly allows (3-256 vertices, circles, up to 30 types/40 pieces
per set) but that are NOT present in the 1000-file training set (several
other teams independently reported this training set has no circles, and
the spec itself warns the real grading set may use different contours).
This is a robustness/generalization check, not a performance benchmark -
the goal is "does the solver crash or badly misbehave on shapes it has
never seen", not "maximize usage%".
"""
import json
import math
import os

OUT_DIR = "ood_tests"
L, W = 6000.0, 1500.0


def write(name, pieces):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, name)
    with open(path, "w") as f:
        json.dump({"L": L, "W": W, "pieces": pieces}, f)
    print("wrote", path)


def regular_polygon(cx, cy, r, n, rot=0.0):
    return [[cx + r * math.cos(rot + 2 * math.pi * k / n),
             cy + r * math.sin(rot + 2 * math.pi * k / n)] for k in range(n)]


def star(cx, cy, r_out, r_in, points):
    verts = []
    for k in range(points * 2):
        r = r_out if k % 2 == 0 else r_in
        ang = math.pi * k / points
        verts.append([cx + r * math.cos(ang), cy + r * math.sin(ang)])
    return verts


def comb(width, height, n_teeth, tooth_depth):
    """A rectangle with deep narrow slots cut into one long edge - tests
    nesting small pieces into hooks/slots."""
    verts = [[0.0, 0.0]]
    slot_w = width / (2 * n_teeth)
    for i in range(n_teeth):
        x0 = (2 * i + 0.5) * slot_w
        x1 = (2 * i + 1.5) * slot_w
        verts.append([x0, 0.0])
        verts.append([x0, tooth_depth])
        verts.append([x1, tooth_depth])
        verts.append([x1, 0.0])
    verts.append([width, 0.0])
    verts.append([width, height])
    verts.append([0.0, height])
    return verts


# 1. Circles only.
write("ood_01_circles_only.json", [
    {"id": "c_small", "quantity": 4, "radius": 40.0},
    {"id": "c_med", "quantity": 2, "radius": 90.0},
])

# 2. Circles mixed with concave polygons in the same set.
write("ood_02_circles_mixed.json", [
    {"id": "circle", "quantity": 3, "radius": 60.0},
    {"id": "star", "quantity": 2, "vertices": star(0, 0, 120, 50, 5)},
    {"id": "rect", "quantity": 1, "vertices": [[0, 0], [200, 0], [200, 80], [0, 80]]},
])

# 3. Max vertex count (256) - near-circular polygon, plus a tiny filler.
write("ood_03_max_vertices_256.json", [
    {"id": "p256", "quantity": 2, "vertices": regular_polygon(0, 0, 150, 256)},
    {"id": "filler", "quantity": 4, "vertices": [[0, 0], [30, 0], [30, 30], [0, 30]]},
])

# 4. Extreme aspect ratio - a piece almost as long as the whole sheet.
write("ood_04_extreme_aspect.json", [
    {"id": "long_strip", "quantity": 1, "vertices": [[0, 0], [5800, 0], [5800, 15], [0, 15]]},
    {"id": "small_sq", "quantity": 3, "vertices": [[0, 0], [40, 0], [40, 40], [0, 40]]},
])

# 5. Max type/piece-count limits: 30 types, 40 pieces/set total.
tiny_pieces = []
remaining = 40
for i in range(30):
    qty = 1 if i < 20 else 2  # 20*1 + 10*2 = 40
    remaining -= qty
    side = 15 + (i % 5) * 3
    tiny_pieces.append({"id": f"tiny{i}", "quantity": qty,
                         "vertices": [[0, 0], [side, 0], [side, side], [0, side]]})
assert sum(p["quantity"] for p in tiny_pieces) == 40
write("ood_05_max_types_and_count.json", tiny_pieces)

# 6. Deeply concave star shapes only (stress concave nesting).
write("ood_06_deep_concave_star.json", [
    {"id": "star10", "quantity": 3, "vertices": star(0, 0, 180, 30, 10)},
])

# 7. Minimum vertex count - pure triangles.
write("ood_07_triangles.json", [
    {"id": "tri_a", "quantity": 4, "vertices": [[0, 0], [100, 0], [50, 90]]},
    {"id": "tri_b", "quantity": 4, "vertices": [[0, 0], [70, 0], [35, 120]]},
])

# 8. A single piece type whose copy nearly fills the whole sheet (only ~1
# set fits at all).
write("ood_08_near_full_sheet.json", [
    {"id": "huge", "quantity": 1,
     "vertices": [[0, 0], [5990, 0], [5990, 1490], [0, 1490]]},
])

# 9. Unsolvable - combined pieces exceed sheet area even for 1 set, solver
# must correctly report n=0 (empty placements), not crash.
write("ood_09_unsolvable.json", [
    {"id": "big_a", "quantity": 2, "vertices": [[0, 0], [4000, 0], [4000, 1400], [0, 1400]]},
    {"id": "big_b", "quantity": 1, "vertices": [[0, 0], [3000, 0], [3000, 1400], [0, 1400]]},
])

# 10. Comb/teeth shape - narrow deep slots meant to receive small pieces,
# combined with tiny pieces sized to fit the slots.
write("ood_10_comb_and_fillers.json", [
    {"id": "comb", "quantity": 2, "vertices": comb(400, 150, 4, 100)},
    {"id": "filler", "quantity": 8, "vertices": [[0, 0], [35, 0], [35, 80], [0, 80]]},
])

print("done")
