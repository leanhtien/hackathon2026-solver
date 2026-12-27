"""Nén toàn tấm để thêm bộ (n+1) bằng công cụ Rust `nplus` (xem NOTES.md, mục 3.3).

Sau khi cluster-DP cho n bộ, ghép sẵn bố cục n+1 bộ từ chính các cụm đó (hợp lệ
nhưng dài hơn L), rồi để bộ tách chồng lấn của sparrow co dần khổ về L. Thành
công -> thêm 1 bộ; còn thời gian thì thử tiếp n+2.

An toàn:
  - Không có file chạy nplus -> bỏ qua (trả về None), production chạy như cũ.
  - nplus tự dừng theo time_limit; tiến trình còn bị giết cứng sau time_limit + 3 s.
  - Kết quả luôn qua checker; không hợp lệ thì bỏ.
"""
import json
import math
import os
import subprocess
import tempfile
import time

from checker import check_solution
from solver_spyrrow import GAP_SAFE, build_items, _dp_assemble

HERE = os.path.dirname(os.path.abspath(__file__))
NPLUS_BIN = os.environ.get("NPLUS_BIN", os.path.join(HERE, "bin", "nplus"))
# bố cục n+1 dài hơn L quá tỉ lệ này thì gần như không thể co kịp -> bỏ qua
NPLUS_MAX_OVER = float(os.environ.get("NPLUS_MAX_OVER", "0.015"))
NPLUS_STEP = float(os.environ.get("NPLUS_STEP", "0.001"))


def available():
    return os.environ.get("RUN_NPLUS", "1") != "0" and os.access(NPLUS_BIN, os.X_OK)


def recover_transform(pt, pl):
    """Từ đỉnh đã đặt suy ra (góc độ, (tx, ty)) theo quy ước Q = R(theta) P + T."""
    if pt.is_circle:
        return 0.0, tuple(pl["center"])
    P, Q = pt.vertices, pl["vertices"]
    best_i, best_len = 0, -1.0
    for i in range(len(P)):
        j = (i + 1) % len(P)
        d = math.hypot(P[j][0] - P[i][0], P[j][1] - P[i][1])
        if d > best_len:
            best_i, best_len = i, d
    i, j = best_i, (best_i + 1) % len(P)
    th = (math.atan2(Q[j][1] - Q[i][1], Q[j][0] - Q[i][0])
          - math.atan2(P[j][1] - P[i][1], P[j][0] - P[i][0]))
    c, s = math.cos(th), math.sin(th)
    tx = Q[0][0] - (c * P[0][0] - s * P[0][1])
    ty = Q[0][1] - (s * P[0][0] + c * P[0][1])
    err = max(math.hypot(c * x - s * y + tx - qx, s * x + c * y + ty - qy)
              for (x, y), (qx, qy) in zip(P, Q))
    if err > 1e-2:
        raise ValueError(f"recover_transform sai số {err}")
    return math.degrees(th), (tx, ty)


def used_length(piece_types, placements):
    by_id = {pt.id: pt for pt in piece_types}
    m = 0.0
    for p in placements:
        pt = by_id[p["piece_id"]]
        m = max(m, p["center"][0] + pt.radius if pt.is_circle else max(x for x, _ in p["vertices"]))
    return m


def _ext_instance(W, piece_types, n_sets):
    from spyrrow import StripPackingInstance, StripPackingConfig
    items = build_items(piece_types, n_sets)
    cfg = StripPackingConfig(total_computation_time=1, min_items_separation=GAP_SAFE)
    inst = StripPackingInstance(name="nplus", strip_height=float(W), items=items)
    return items, json.loads(inst.to_sparrow_json_str(cfg))


def _placements_from_ext(piece_types, items, ext_placed):
    by_id = {pt.id: pt for pt in piece_types}
    id_by_idx = {k: it.id for k, it in enumerate(items)}
    count, out = {}, []
    for pi in ext_placed:
        pid = id_by_idx[pi["item_id"]]
        pt = by_id[pid]
        k = count.get(pid, 0)
        count[pid] = k + 1
        set_id = k // pt.quantity + 1
        deg = pi["transformation"]["rotation"]
        tx, ty = pi["transformation"]["translation"]
        if pt.is_circle:
            out.append({"set_id": set_id, "piece_id": pid, "center": (tx, ty)})
        else:
            th = math.radians(deg)
            c, s = math.cos(th), math.sin(th)
            out.append({"set_id": set_id, "piece_id": pid,
                        "vertices": [(c * x - s * y + tx, s * x + c * y + ty)
                                     for x, y in pt.vertices]})
    return out


def shrink_to(L, W, piece_types, placements, n_sets, start_width, time_limit, seed=1,
              n_workers=None, step=None, extra=None):
    """Co dần bố cục n_sets bộ (hợp lệ, khổ start_width) về L.
    Trả về (placements | None, info)."""
    items, ext_inst = _ext_instance(W, piece_types, n_sets)
    idx_of = {it.id: k for k, it in enumerate(items)}
    placed = []
    for p in placements:
        pt = next(t for t in piece_types if t.id == p["piece_id"])
        deg, (tx, ty) = recover_transform(pt, p)
        placed.append({"item_id": idx_of[pt.id],
                       "transformation": {"rotation": deg, "translation": [tx, ty]}})
    n_par = max(1, int(os.environ.get("NPLUS_PAR", "1")))
    if n_workers is None:
        try:
            ncpu = len(os.sched_getaffinity(0))
        except AttributeError:
            ncpu = os.cpu_count() or 1
        n_workers = max(1, min(12, ncpu // n_par))
    payload = {"instance": ext_inst,
               "solution": {"strip_width": float(start_width),
                            "layout": {"container_id": 0, "placed_items": placed, "density": 0.0},
                            "density": 0.0, "run_time_sec": 0},
               "time_limit": float(time_limit), "seed": int(seed), "n_workers": int(n_workers),
               "target_width": float(L), "shrink_step": float(step or NPLUS_STEP),
               "split": "random"}
    payload.update(extra or json.loads(os.environ.get("NPLUS_EXTRA", "") or "{}"))
    # NPLUS_PAR > 1: chạy song song vài lượt nén với seed khác nhau (các nhân đều rảnh
    # sau khi giải cụm xong); lượt nào lọt L trước thì lấy và dừng các lượt còn lại.
    tmp = tempfile.mkdtemp(prefix="nplus_")
    procs = []
    t = time.time()
    try:
        for i in range(n_par):
            p_in = os.path.join(tmp, f"in{i}.json")
            p_out = os.path.join(tmp, f"out{i}.json")
            payload["seed"] = int(seed) + 1000 * i
            with open(p_in, "w") as f:
                json.dump(payload, f)
            fo = open(p_out, "w")
            env = dict(os.environ)
            env.setdefault("NPLUS_TIME", str(float(time_limit)))  # cho chế độ nén kiểu sparrow
            procs.append((subprocess.Popen([NPLUS_BIN, p_in], stdout=fo, stderr=subprocess.DEVNULL, env=env),
                          fo, p_out))
        hard = t + time_limit + 3.0
        best_fail, done = None, set()
        while len(done) < len(procs) and time.time() < hard:
            for i, (pr, fo, p_out) in enumerate(procs):
                if i in done or pr.poll() is None:
                    continue
                done.add(i)
                fo.close()
                txt = open(p_out).read().strip()
                if pr.returncode != 0 or not txt:
                    continue
                res = json.loads(txt.splitlines()[-1])
                info = {"success": res["success"], "best_width": round(res["best_width"], 1),
                        "secs": round(time.time() - t, 1), "par": n_par, "winner": i}
                if res["success"]:
                    return (_placements_from_ext(piece_types, items,
                                                 res["solution"]["layout"]["placed_items"]), info)
                if best_fail is None or info["best_width"] < best_fail["best_width"]:
                    best_fail = info
            time.sleep(0.05)
        if best_fail is None:
            return None, {"error": "timeout" if len(done) < len(procs) else "no_output",
                          "secs": round(time.time() - t, 1)}
        return None, best_fail
    finally:
        for pr, fo, _ in procs:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
            if not fo.closed:
                fo.close()
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def try_add_sets(L, W, piece_types, input_path, widths, cells, n_now, deadline, log=None):
    """Thử nâng n_now lên n_now+1, n_now+2, ... tới deadline (time.time()).
    Trả về (placements, n, report) của kết quả tốt nhất mới, hoặc None."""
    if not available() or not widths:
        return None
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    nmax = int(L * W / area_per_set) if area_per_set > 0 else 0
    best = None
    target = n_now + 1
    while target <= nmax:
        left = deadline - time.time()
        if left < 4.0:
            break
        pl_t, nt = _dp_assemble(1e12, widths, cells, target)
        if nt != target or not pl_t:
            break
        start_w = max(used_length(piece_types, pl_t), L) + 1.0
        if os.environ.get("RUN_JOINT", "0") != "0":
            # bố cục xuất phát ngắn hơn nhờ nối cụm áp sát (joint.py)
            try:
                from joint import dp_assemble_joint
                pl_j, n_j, _ = dp_assemble_joint(L, W, piece_types, widths, cells, target, limit=None)
                if pl_j is not None and n_j == target:
                    sw = max(used_length(piece_types, pl_j), L) + 1.0
                    if sw < start_w:
                        pl_t, start_w = pl_j, sw
            except Exception:
                pass
        if start_w > L * (1 + NPLUS_MAX_OVER):
            if log is not None:
                log.append({"target": target, "skip_over_pct": round(100 * (start_w / L - 1), 2)})
            break
        try:
            new_pl, info = shrink_to(L, W, piece_types, pl_t, target, start_w, left - 1.5)
        except Exception as e:  # noqa: BLE001 - không bao giờ để bước phụ làm hỏng lời giải chính
            info, new_pl = {"error": repr(e)}, None
        info["target"] = target
        if log is not None:
            log.append(info)
        if new_pl is None:
            break
        rep = check_solution(input_path, new_pl)
        if not (rep["valid"] and rep["n"] >= target):
            info["invalid"] = True
            break
        best = (new_pl, rep["n"], rep)
        target = rep["n"] + 1
        # bộ tiếp theo: dựng lại từ DP (cụm) cho target mới
    return best
