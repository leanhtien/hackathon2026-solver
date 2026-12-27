"""Máy chủ web FastAPI.

Tấm cố định: /solve, /history, /export. Bọc đúng các hàm mà run.py dùng
(run_with_spyrrow_parallel, run_fallback, finalize), nên kết quả qua web và qua
dòng lệnh giống hệt nhau.
Kế hoạch cắt: /final (giao diện), /final/start, /final/status/{id}. Chạy
final_plan.py trong tiến trình con, mỗi lần một việc.

Chạy ở máy:  uvicorn api:app --reload --port 8000
Máy chủ:     uvicorn api:app --host 0.0.0.0 --port 8000

Giao diện (frontend/) được phục vụ ngay ở "/", nên một địa chỉ vừa là trang web
vừa là API (cùng gốc, không cần CORS; CORS vẫn bật cho lúc phát triển ở cổng khác).
"""
import csv
import io
import json
import math
import os
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

import history_store
from io_utils import load_input, write_output
from postprocess import finalize
from run import run_fallback, run_with_spyrrow_parallel, HAVE_SPYRROW

# Spec hard cap is 120s/set; keep the same ~20s safety margin run.py's CLI
# default uses, since this request-handling path adds its own (small, but
# nonzero) JSON parse/temp-file overhead on top.
TIME_BUDGET = float(os.environ.get("API_TIME_BUDGET", "100"))

_FRONTEND_PATH = os.path.join(os.path.dirname(__file__), "frontend", "index.html")

# Each /solve call spawns its own heavy subprocess chain (see
# solver_spyrrow.py); on a borrowed server of unknown/modest specs, two
# overlapping solves (e.g. a user opening two tabs, or a double-click) would
# halve the CPU each one gets instead of refusing either. Serializing
# requests behind one lock means a second caller simply waits its turn -
# slower, never wrong, and never starves the server.
_solve_lock = threading.Lock()

app = FastAPI(title="IT Hackathon 2026 - nesting solver")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return FileResponse(_FRONTEND_PATH)


@app.get("/health")
def health():
    return {"status": "ok", "have_spyrrow": HAVE_SPYRROW}


@app.post("/solve")
def solve_endpoint(input_json: dict, request: Request):
    """input_json: the problem file's own JSON ({"L":..,"W":..,"pieces":[...]}).
    Returns: {"placements": [...], "n": int, "valid": bool, "usage": float,
    "solver": str, "elapsed_s": float, "history_id": str}.

    Every call is also appended to history_store (history.jsonl on disk) so
    the run history survives across browser profiles/devices - it used to
    live only in the browser's own localStorage."""
    # The page URI-encodes the name (HTTP headers can't carry raw non-Latin-1
    # text, e.g. Vietnamese file names).
    filename = unquote(request.headers.get("x-input-filename") or "") or None
    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "input.json")
        out_path = os.path.join(tmpdir, "output.json")
        with open(in_path, "w", encoding="utf-8") as f:
            json.dump(input_json, f)

        try:
            L, W, piece_types = load_input(in_path)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid input JSON: {e}")

        with _solve_lock:
            t0 = time.time()
            if HAVE_SPYRROW:
                placements, _, label = run_with_spyrrow_parallel(L, W, piece_types,
                                                                 in_path, TIME_BUDGET, t0)
            else:
                placements, _, label = run_fallback(L, W, piece_types, in_path,
                                                      TIME_BUDGET, t0)

            placements, report = finalize(in_path, placements)
            write_output(out_path, placements)
            with open(out_path, encoding="utf-8") as f:
                output = json.load(f)
            elapsed_s = round(time.time() - t0, 2)

            area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
            n_max_by_area = int(math.floor(L * W / area_per_set)) if area_per_set > 0 else 0

            record = {
                "id": str(uuid.uuid4()),
                "ts": time.time(),
                "ts_iso": datetime.now().isoformat(timespec="seconds"),
                "filename": filename,
                "L": L, "W": W,
                "num_piece_types": len(piece_types),
                "total_pieces_per_set": sum(pt.quantity for pt in piece_types),
                "area_per_set_mm2": round(area_per_set, 1),
                "n": report["n"],
                "n_max_by_area": n_max_by_area,
                "waste_area_mm2": round(report["WA"], 1),
                "usage": report["usage"],
                "valid": report["valid"],
                "solver": label,
                "elapsed_s": elapsed_s,
                "placements": output["placements"],
            }
            history_store.append(record)

            return {
                "placements": output["placements"],
                "n": report["n"],
                "n_max_by_area": n_max_by_area,
                "waste_area_mm2": round(report["WA"], 1),
                "valid": report["valid"],
                "usage": report["usage"],
                "solver": label,
                "elapsed_s": elapsed_s,
                "history_id": record["id"],
            }


@app.get("/history")
def get_history(limit: int = 200):
    return {"history": history_store.read_all(limit=limit)}


@app.delete("/history")
def delete_history():
    history_store.clear()
    return {"status": "cleared"}


@app.post("/export")
def export_results(body: dict):
    """body: {"ids": [history_id, ...]}. Returns a zip with one output JSON
    per run (outputs/<input name>_output.json, same format as run.py writes)
    plus summary.csv - lets a tester running a whole folder of files through
    the page download everything at once."""
    ids = [i for i in body.get("ids", []) if isinstance(i, str)]
    records = history_store.get_many(ids)
    if not records:
        raise HTTPException(status_code=404, detail="No matching results")

    buf = io.BytesIO()
    used = set()
    table = io.StringIO()
    writer = csv.writer(table)
    writer.writerow(["file", "n", "n_max_by_area", "n_over_nmax_pct", "usage_pct", "valid",
                     "waste_area_m2", "solver", "elapsed_s", "L", "W"])
    sum_n = sum_nmax = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, r in enumerate(records, 1):
            base = os.path.splitext(os.path.basename(r.get("filename") or f"input_{i}"))[0]
            name, k = f"{base}_output.json", 2
            while name in used:
                name, k = f"{base}_output_{k}.json", k + 1
            used.add(name)
            zf.writestr(f"outputs/{name}", json.dumps({"placements": r["placements"]}))
            nmax = r.get("n_max_by_area") or 0
            sum_n += r["n"]
            sum_nmax += nmax
            writer.writerow([r.get("filename") or name, r["n"], nmax,
                             f"{100 * r['n'] / nmax:.2f}" if nmax else "",
                             f"{100 * r['usage']:.2f}", r["valid"],
                             f"{r['waste_area_mm2'] / 1e6:.4f}", r["solver"], r["elapsed_s"],
                             r["L"], r["W"]])
        mean_usage = sum(r["usage"] for r in records) / len(records)
        writer.writerow(["TOTAL", sum_n, sum_nmax,
                         f"{100 * sum_n / sum_nmax:.2f}" if sum_nmax else "",
                         f"{100 * mean_usage:.2f}",
                         f"{sum(1 for r in records if r['valid'])}/{len(records)}",
                         "", "", "", "", ""])
        # BOM so Excel opens the UTF-8 CSV correctly
        zf.writestr("summary.csv", "\ufeff" + table.getvalue())
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="ket_qua.zip"'})


# ---------------------------------------------------------------------------
# Chế độ CHUNG KẾT: đề dạng {"W", "order", "pieces"} (khổ vải, đơn nhiều cỡ).
# Chạy final_plan.py trong tiến trình con, mỗi lần một việc (giữ trọn CPU).
# ---------------------------------------------------------------------------
import subprocess
import sys

_FINAL_PAGE = os.path.join(os.path.dirname(__file__), "frontend", "final.html")
_FINAL_SCRIPT = os.path.join(os.path.dirname(__file__), "final_plan.py")
_final_jobs = {}
_final_lock = threading.Lock()


def _run_final(job_id, in_path, out_dir, seconds):
    job = _final_jobs[job_id]
    with _final_lock:
        job["status"] = "running"
        job["started"] = time.time()
        env = dict(os.environ, CONC=os.environ.get("FINAL_CONC", "3"),
                   WORKERS=os.environ.get("FINAL_WORKERS", "8"),
                   LMAX=str(job["lmax"]))
        proc = subprocess.Popen([sys.executable, _FINAL_SCRIPT, in_path, out_dir, str(seconds)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        for line in proc.stdout:
            if line.startswith("PROGRESS"):
                job["progress"] = line[len("PROGRESS"):].strip()
        proc.wait()
        res = [f for f in os.listdir(out_dir) if f.endswith("_ket_qua.json")]
        if proc.returncode == 0 and res:
            with open(os.path.join(out_dir, res[0]), encoding="utf-8") as f:
                job["result"] = json.load(f)
            job["status"] = "done"
        else:
            job["status"] = "error"
        job["finished"] = time.time()


@app.get("/final")
def final_page():
    return FileResponse(_FINAL_PAGE)


@app.post("/final/start")
def final_start(body: dict):
    data = body.get("input") or {}
    if not all(k in data for k in ("W", "order", "pieces")):
        raise HTTPException(status_code=400, detail="File phải có W, order, pieces (đề chung kết).")
    seconds = int(min(max(int(body.get("seconds", 300)), 60), 1800))
    lmax = float(min(max(float(body.get("lmax_mm", 8000)), 2000), 30000))
    job_id = uuid.uuid4().hex[:10]
    d = tempfile.mkdtemp(prefix="final_")
    name = os.path.basename(str(body.get("filename") or "don_hang.json")).replace("/", "_") or "don_hang.json"
    if not name.endswith(".json"):
        name += ".json"
    in_path = os.path.join(d, name)
    with open(in_path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    waiting = sum(1 for j in _final_jobs.values() if j["status"] in ("queued", "running"))
    _final_jobs[job_id] = {"status": "queued", "seconds": seconds, "lmax": lmax, "file": name,
                           "created": time.time(), "progress": "", "ahead": waiting}
    threading.Thread(target=_run_final, args=(job_id, in_path, d, seconds), daemon=True).start()
    return {"job_id": job_id, "ahead": waiting}


@app.get("/final/status/{job_id}")
def final_status(job_id: str):
    j = _final_jobs.get(job_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy việc")
    out = {k: v for k, v in j.items() if k != "result"}
    if j.get("started") and j["status"] == "running":
        out["elapsed"] = round(time.time() - j["started"])
    if j["status"] == "done":
        out["result"] = j["result"]
    return out
