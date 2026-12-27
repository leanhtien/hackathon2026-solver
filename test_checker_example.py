import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from checker import check_solution

input_json = {
    "L": 6000, "W": 1500,
    "pieces": [
        {"id": "R1", "quantity": 2, "vertices": [[0, 0], [60, 0], [60, 80], [0, 80]]},
        {"id": "C1", "quantity": 1, "radius": 50},
    ],
}
tmp_in = "/tmp/_example_input.json"
with open(tmp_in, "w") as f:
    json.dump(input_json, f)

placements_n1 = [
    {"set_id": 1, "piece_id": "R1", "vertices": [[0, 0], [60, 0], [60, 80], [0, 80]]},
    {"set_id": 1, "piece_id": "R1", "vertices": [[180, 0], [180, 60], [100, 60], [100, 0]]},
    {"set_id": 1, "piece_id": "C1", "center": [260, 50]},
]
report = check_solution(tmp_in, placements_n1)
print("n=1 example ->", {k: v for k, v in report.items() if k != "errors"})
if report["errors"]:
    print("errors:", report["errors"])
assert report["valid"], report["errors"]
assert report["n"] == 1, report

placements_n2 = placements_n1 + [
    {"set_id": 2, "piece_id": "R1", "vertices": [[400, 0], [460, 0], [460, 80], [400, 80]]},
    {"set_id": 2, "piece_id": "R1", "vertices": [[580, 0], [580, 60], [500, 60], [500, 0]]},
    {"set_id": 2, "piece_id": "C1", "center": [660, 50]},
]
report2 = check_solution(tmp_in, placements_n2)
print("n=2 example ->", {k: v for k, v in report2.items() if k != "errors"})
if report2["errors"]:
    print("errors:", report2["errors"])
assert report2["valid"], report2["errors"]
assert report2["n"] == 2, report2

# Sanity: deliberately overlapping pieces should be rejected.
bad = [
    {"set_id": 1, "piece_id": "R1", "vertices": [[0, 0], [60, 0], [60, 80], [0, 80]]},
    {"set_id": 1, "piece_id": "R1", "vertices": [[10, 0], [70, 0], [70, 80], [10, 80]]},
    {"set_id": 1, "piece_id": "C1", "center": [260, 50]},
]
report3 = check_solution(tmp_in, bad)
print("overlap example ->", {k: v for k, v in report3.items() if k != "errors"})
assert report3["n"] == 0, report3

print("ALL OK")
