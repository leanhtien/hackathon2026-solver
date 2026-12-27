import glob
import subprocess
import time

TIME_BUDGET = "60"
files = sorted(glob.glob("ood_tests/*.json"))

invalid = 0
t_start = time.time()
for i, f in enumerate(files):
    out = f"/tmp/ood_out_{i}.json"
    t0 = time.time()
    res = subprocess.run(
        [".venv312/bin/python", "run.py", f, out, "--time-budget", TIME_BUDGET],
        capture_output=True, text=True,
    )
    dt = time.time() - t0
    lines = res.stdout.splitlines()
    line1 = lines[0] if lines else "NO OUTPUT"
    line2 = lines[1] if len(lines) > 1 else ""
    status = "CRASH" if res.returncode != 0 else ("OK" if "valid=True" in line2 else "INVALID/EMPTY")
    print(f"[{i}/{len(files)}] {f} ({dt:.1f}s) [{status}]: {line1}")
    print(f"    {line2}")
    if status == "CRASH":
        invalid += 1
        print("    STDERR (last 2000 chars):", res.stderr[-2000:])
    elif status == "INVALID/EMPTY":
        # n=0 is fine for the deliberately-unsolvable case; flag anything
        # else that isn't valid=True.
        if "valid=True" not in line2 and "n=0" not in line2:
            invalid += 1

print(f"\nDone {len(files)} files in {time.time()-t_start:.1f}s, problems={invalid}")
