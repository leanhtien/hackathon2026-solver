"""Universal safety net: run the exact checker and drop any set_id involved
in ANY violation, no matter which heuristic produced the placements. This
means a heuristic's approximations can only cost us some sets (lost
potential n), never an invalid submission."""
from checker import check_solution


def finalize(input_path, placements):
    report = check_solution(input_path, placements)
    if not report["bad_sets"]:
        return placements, report
    bad = report["bad_sets"]
    filtered = [p for p in placements if p["set_id"] not in bad]
    report2 = check_solution(input_path, filtered)
    assert report2["valid"], report2["errors"]
    return filtered, report2
