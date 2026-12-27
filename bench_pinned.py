"""Production-faithful A/B benchmark: files are solved ONE AT A TIME (as the
web API does), pinned to a fixed CPU set via taskset, with solver knobs
passed as environment variables. Run two arms at once on disjoint core
sets (e.g. 0-11 and 12-23) over the same files, then compare per file with
bench_compare.py. Results are appended per file, so partial runs are usable.

    python bench_pinned.py TAG CORES START END [KEY=VAL ...]
    e.g. python bench_pinned.py base 0-11 100 140
         python bench_pinned.py new 12-23 100 140 SPY_NUM_WORKERS=auto SPY_TRUNCATE=1
"""
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, ".venv", "bin", "python")


def main():
    tag, cores, start, end = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    budget = os.environ.get("BENCH_BUDGET", "100")
    extra_env = dict(kv.split("=", 1) for kv in sys.argv[5:])
    env = dict(os.environ, **extra_env)
    files = sorted(glob.glob(os.path.join(HERE, "dataset/train/set_0*.json")))[start:end]
    if os.environ.get("BENCH_FILES"):
        # BENCH_FILES="573-619,215-217": danh sách khoảng chỉ số file (ghi đè start/end)
        allf = sorted(glob.glob(os.path.join(HERE, "dataset/train/set_0*.json")))
        files = []
        for part in os.environ["BENCH_FILES"].split(","):
            a, _, b2 = part.partition("-")
            files += allf[int(a):int(b2 or a) + 1]
    out_path = f"/tmp/bench_{tag}.jsonl"
    open(out_path, "w").close()
    print(f"[{tag}] cores={cores} files={start}..{end} env={extra_env}", flush=True)
    for f in files:
        out = f"/tmp/bench_out_{tag}_{os.path.basename(f)}"
        t0 = time.time()
        res = subprocess.run(["taskset", "-c", cores, PY, "run.py", f, out, "--parallel",
                              "--time-budget", budget],
                             capture_output=True, text=True, cwd=HERE, env=env)
        dt = time.time() - t0
        rec = {"file": os.path.basename(f), "dt": round(dt, 2), "n": 0, "usage": 0.0,
               "valid": False, "label": None}
        for line in res.stdout.splitlines():
            if line.startswith("solver="):
                rec["label"] = line.split()[0].split("=", 1)[1]
            if line.startswith("checker:"):
                rec["valid"] = "valid=True" in line
                rec["n"] = int(line.split(" n=")[1].split()[0])
                rec["usage"] = float(line.split("usage=")[1].split("%")[0])
        with open(out_path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        print(f"[{tag}] {rec['file']} n={rec['n']} usage={rec['usage']:.2f}% "
              f"valid={rec['valid']} {rec['label']} {dt:.1f}s", flush=True)
    open(f"/tmp/bench_{tag}.done", "w").close()


if __name__ == "__main__":
    main()
