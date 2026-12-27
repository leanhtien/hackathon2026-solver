"""Bộ lập kế hoạch cắt kiểu đề CHUNG KẾT (khổ W, đơn nhiều cỡ), ghép nhanh từ
lõi spyrrow (sparrow) đã dùng ở vòng loại.

Cách làm:
  1. Hiệu chỉnh: giác thử cỡ giữa với n = 1..8 bộ để có hiệu suất ước lượng eff(n).
  2. Sinh ứng viên sơ đồ: mọi tổ hợp n bộ (n <= NMAX) trong cửa sổ <= 3 cỡ liền kề,
     chiều dài ước lượng = diện tích / (W * eff(n)), bỏ sơ đồ dài quá bàn.
  3. Lặp: quy hoạch nguyên (scipy milp) chọn sơ đồ + số lớp đúng đơn từng cỡ ->
     giác thật các sơ đồ được chọn mà chưa giác -> cập nhật chiều dài thật.
  4. Nén kỹ các sơ đồ tốn nhiều vải nhất, giải ILP cuối chỉ trên sơ đồ đã giác thật.
  5. Kiểm tra lại bằng shapely: trong khổ, chỉ 0/180 độ, chồng lấn sâu <= 0,01 mm.

Chế độ hướng: tự do (mỗi chi tiết 0° hoặc 180°). Chi tiết được chạm nhau.
Chạy:  python final_plan.py file.json out_dir [tổng_giây]
"""
import itertools
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds
from shapely.geometry import Polygon
from shapely import affinity
from shapely.strtree import STRtree
from spyrrow import Item, StripPackingInstance, StripPackingConfig

SEP = 0.002            # mm, tách tối thiểu xin spyrrow (đề cho chạm, sai số 0,01)
LMAX = float(os.environ.get("LMAX", 8000))   # mm, chiều dài bàn
NMAX = int(os.environ.get("NMAX", 10))
CONC = int(os.environ.get("CONC", 2))        # số lần giác song song
WORKERS = int(os.environ.get("WORKERS", 4))  # luồng mỗi lần giác
MARKER_PEN = 300.0     # mm phạt mỗi sơ đồ dùng (tránh sơ đồ vụn)


def area(vs):
    a = 0.0
    for i in range(len(vs)):
        x1, y1 = vs[i]; x2, y2 = vs[(i + 1) % len(vs)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2


class Job:
    def __init__(self, path):
        d = json.load(open(path))
        self.W = float(d["W"]); self.order = {k: int(v) for k, v in d["order"].items()}
        self.sizes = [s for s in self.order]
        self.pieces = {s: [] for s in self.sizes}
        for p in d["pieces"]:
            if p["size"] in self.pieces:
                self.pieces[p["size"]].append(p)
        self.set_area = {s: sum(area(p["vertices"]) * p["quantity"] for p in self.pieces[s])
                         for s in self.sizes}
        self.order_area = sum(self.set_area[s] * self.order[s] for s in self.sizes)
        self.packed = {}   # key(tuple counts) -> (L, placements)
        self.log = []

    def key(self, comp):
        return tuple(comp.get(s, 0) for s in self.sizes)

    def comp_area(self, k):
        return sum(n * self.set_area[s] for s, n in zip(self.sizes, k))

    def pack(self, k, secs, seed=0):
        items = []
        for s, n in zip(self.sizes, k):
            if n == 0:
                continue
            for p in self.pieces[s]:
                items.append(Item(id=f"{s}|{p['id']}", shape=[tuple(v) for v in p["vertices"]],
                                  demand=p["quantity"] * n, allowed_orientations=[0.0, 180.0]))
        inst = StripPackingInstance(name="", strip_height=self.W, items=items)
        cfg = StripPackingConfig(total_computation_time=max(1, int(secs)), min_items_separation=SEP,
                                 early_termination=False, num_workers=WORKERS, seed=seed)
        sol = inst.solve(cfg)
        pl = [(p.id, p.rotation, tuple(p.translation)) for p in sol.placed_items]
        L = float(sol.width)
        old = self.packed.get(k)
        if old is None or L < old[0]:
            self.packed[k] = (L, pl)
        return L


def validate(job, k, L, pl):
    shapes = {f"{s}|{p['id']}": p for s in job.sizes for p in job.pieces[s]}
    polys = []
    cnt = {}
    for pid, rot, (tx, ty) in pl:
        if abs(rot % 180) > 1e-6:
            return f"góc {rot}"
        P = Polygon(shapes[pid]["vertices"])
        P = affinity.rotate(P, rot, origin=(0, 0))
        P = affinity.translate(P, tx, ty)
        minx, miny, maxx, maxy = P.bounds
        if miny < -0.01 or maxy > job.W + 0.01 or minx < -0.01 or maxx > L + 0.01:
            return f"ra ngoài khổ {pid}"
        polys.append(P.buffer(-0.005))
        cnt[pid] = cnt.get(pid, 0) + 1
    for s, n in zip(job.sizes, k):
        for p in job.pieces[s]:
            if cnt.get(f"{s}|{p['id']}", 0) != p["quantity"] * n:
                return f"thiếu {s}|{p['id']}"
    tree = STRtree(polys)
    for i, P in enumerate(polys):
        for j in tree.query(P):
            if j > i and P.intersects(polys[j]) and P.intersection(polys[j]).area > 1e-6:
                return f"chồng {i},{j}"
    return "ok"


def marker_polys(job, pl):
    shapes = {f"{s}|{p['id']}": p for s in job.sizes for p in job.pieces[s]}
    out = []
    for pid, rot, (tx, ty) in pl:
        c, sn = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        vs = [[round(c * x - sn * y + tx, 1), round(sn * x + c * y + ty, 1)]
              for x, y in shapes[pid]["vertices"]]
        out.append({"size": pid.split("|")[0], "piece_id": pid.split("|", 1)[1],
                    "rotation": round(rot) % 360, "vertices": vs})
    return out


def packed_plan(job, cands):
    pc = [k for k in cands if k in job.packed and job.packed[k][0] <= LMAX]
    return solve_ilp(job, pc, [job.packed[k][0] for k in pc], time_limit=10) if pc else None


def solve_ilp(job, cands, lengths, time_limit=30):
    m = len(cands); S = len(job.sizes)
    # biến: y (số lớp, nguyên) | z (dùng sơ đồ, nhị phân)
    c = np.concatenate([np.array(lengths), np.full(m, MARKER_PEN)])
    A_eq = np.zeros((S, 2 * m))
    for j, k in enumerate(cands):
        for i in range(S):
            A_eq[i, j] = k[i]
    b = np.array([job.order[s] for s in job.sizes], float)
    big = max(job.order.values())
    A_link = np.zeros((m, 2 * m))
    for j in range(m):
        A_link[j, j] = 1; A_link[j, m + j] = -big
    cons = [LinearConstraint(A_eq, b, b), LinearConstraint(A_link, -np.inf, 0)]
    integ = np.ones(2 * m)
    ub = np.concatenate([np.full(m, big), np.ones(m)])
    r = milp(c, constraints=cons, integrality=integ, bounds=Bounds(0, ub),
             options={"time_limit": time_limit, "disp": False})
    if r.x is None:
        return None
    y = np.round(r.x[:m]).astype(int)
    return [(cands[j], int(y[j])) for j in range(m) if y[j] > 0]


def main():
    path, out = sys.argv[1], sys.argv[2]
    total = float(sys.argv[3]) if len(sys.argv) > 3 else 900
    t0 = time.time()
    job = Job(path)
    S = len(job.sizes)
    pool = ThreadPoolExecutor(CONC)

    # 1. hiệu chỉnh eff(n) trên cỡ giữa
    mid = S // 2
    eff = {}
    cal = []
    for n in range(1, NMAX + 1):
        k = tuple(n if i == mid else 0 for i in range(S))
        if job.comp_area(k) / (job.W * 0.8) > LMAX:
            break
        cal.append((n, k))
    secs_cal = max(5, min(25, int(total * 0.05)))
    res = list(pool.map(lambda nk: (nk[0], nk[1], job.pack(nk[1], secs_cal)), cal))
    for n, k, L in res:
        eff[n] = job.comp_area(k) / (job.W * L)
    job.log.append(("eff", {n: round(e, 4) for n, e in eff.items()}))
    print("PROGRESS hiệu chỉnh xong, %.0fs" % (time.time() - t0), flush=True)
    nmax = max(eff)

    # 2. ứng viên
    cands = set()
    for n in range(1, nmax + 1):
        for w in range(1, 4):
            for st in range(0, S - w + 1):
                win = list(range(st, st + w))
                for combo in itertools.combinations_with_replacement(win, n):
                    k = [0] * S
                    for i in combo:
                        k[i] += 1
                    k = tuple(k)
                    if job.comp_area(k) / (job.W * eff[n]) <= LMAX:
                        cands.add(k)
    for k in list(job.packed):
        cands.add(k)
    cands = sorted(cands)

    def est(k):
        if k in job.packed:
            return job.packed[k][0]
        n = sum(k)
        return job.comp_area(k) / (job.W * eff[n])

    # 3. vòng lặp ILP <-> giác thật
    rnd = 0
    pack_secs = max(8, min(45, int(total * 0.05)))
    while rnd == 0 or time.time() - t0 < total * 0.6 or packed_plan(job, cands) is None:
        if rnd >= 12:
            break
        rnd += 1
        plan = solve_ilp(job, cands, [est(k) for k in cands])
        todo = [k for k, y in plan if k not in job.packed]
        job.log.append(("round", rnd, len(plan), len(todo)))
        print("PROGRESS vòng %d: giác %d sơ đồ mới, %.0fs" % (rnd, len(todo), time.time() - t0), flush=True)
        if not todo:
            break
        list(pool.map(lambda k: job.pack(k, pack_secs, seed=rnd), todo))
        # lọc sơ đồ vượt bàn
        for k in todo:
            if job.packed[k][0] > LMAX:
                cands.remove(k)

    # 4. nén kỹ các sơ đồ tốn vải nhất
    packed_c = [k for k in cands if k in job.packed]
    plan = solve_ilp(job, packed_c, [job.packed[k][0] for k in packed_c])
    left = total - (time.time() - t0)
    heavy = sorted(plan, key=lambda ky: -job.packed[ky[0]][0] * ky[1])
    print("PROGRESS nén kỹ %d sơ đồ, %.0fs" % (len(heavy), time.time() - t0), flush=True)
    if left > 60 and heavy:
        secs = max(30, int(left * 0.8 / math.ceil(len(heavy) / CONC)))
        list(pool.map(lambda ky: job.pack(ky[0], secs, seed=99), heavy))
        packed_c = [k for k in cands if k in job.packed and job.packed[k][0] <= LMAX]
        plan = solve_ilp(job, packed_c, [job.packed[k][0] for k in packed_c])

    # 5. kết quả + kiểm tra
    fabric = sum(job.packed[k][0] * y for k, y in plan)
    effall = job.order_area / (job.W * fabric)
    cut = {s: sum(k[i] * y for k, y in plan) for i, s in enumerate(job.sizes)}
    markers = []
    allok = True
    for k, y in plan:
        L, pl = job.packed[k]
        v = validate(job, k, L, pl)
        allok &= (v == "ok")
        markers.append({"sets": {s: n for s, n in zip(job.sizes, k) if n},
                        "length_m": round(L / 1000, 3), "layers": y,
                        "eff": round(job.comp_area(k) / (job.W * L), 4), "check": v,
                        "placements": marker_polys(job, pl)})
    markers.sort(key=lambda m: -m["length_m"] * m["layers"])
    rep = {"file": os.path.basename(path), "W": job.W, "order": job.order,
           "cut": cut, "exact": cut == job.order, "valid": allok,
           "n_markers": len(plan), "fabric_m": round(fabric / 1000, 2),
           "efficiency": round(effall, 4), "seconds": round(time.time() - t0, 1),
           "markers": markers, "log": job.log}
    os.makedirs(out, exist_ok=True)
    json.dump(rep, open(os.path.join(out, os.path.basename(path).replace(".json", "_ket_qua.json")), "w"),
              ensure_ascii=False, indent=1)
    print(json.dumps({k: rep[k] for k in ["file", "efficiency", "fabric_m", "n_markers", "exact", "valid", "seconds"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
