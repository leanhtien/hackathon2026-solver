"""Paired comparison of two bench_pinned.py runs over the same files.

    python bench_compare.py TAG_A TAG_B
"""
import json
import sys


def load(tag):
    with open(f"/tmp/bench_{tag}.jsonl") as fh:
        return {r["file"]: r for r in map(json.loads, fh)}


def main():
    a_tag, b_tag = sys.argv[1], sys.argv[2]
    a, b = load(a_tag), load(b_tag)
    common = sorted(set(a) & set(b))
    if not common:
        print("no common files yet")
        return
    better = sum(1 for f in common if b[f]["n"] > a[f]["n"])
    worse = sum(1 for f in common if b[f]["n"] < a[f]["n"])
    dn = sum(b[f]["n"] - a[f]["n"] for f in common)
    ua = sum(a[f]["usage"] for f in common) / len(common)
    ub = sum(b[f]["usage"] for f in common) / len(common)
    inv_a = sum(1 for f in common if not a[f]["valid"])
    inv_b = sum(1 for f in common if not b[f]["valid"])
    mt_a = max(a[f]["dt"] for f in common)
    mt_b = max(b[f]["dt"] for f in common)
    print(f"files={len(common)}")
    print(f"  {a_tag:>12}: usage={ua:.2f}%  invalid={inv_a}  max_time={mt_a:.1f}s")
    print(f"  {b_tag:>12}: usage={ub:.2f}%  invalid={inv_b}  max_time={mt_b:.1f}s")
    print(f"  {b_tag} vs {a_tag}: better on {better}, worse on {worse}, "
          f"tie on {len(common) - better - worse}, total delta n = {dn:+d}, "
          f"delta usage = {ub - ua:+.2f}pp")


if __name__ == "__main__":
    main()
