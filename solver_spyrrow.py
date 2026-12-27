"""v5 solver: wraps the `spyrrow` / sparrow library (KU Leuven, MIT license,
https://github.com/JeroenGar/sparrow), a purpose-built heuristic for exactly
this kind of 2D irregular nesting problem. It alternates collision-resolution
("exploration") with a compaction ("compression") phase, which is why it
reaches much higher density than our own greedy NFP/bbox placement - neither
v1 nor v4 ever revisit/improve a placement once made.

This module only needs Python 3.11+ (spyrrow has no macOS cp310 wheel on
PyPI) - see solution/.venv312, a dedicated venv with spyrrow + the rest of
our dependencies installed, used to run this file.

Mapping to our problem: spyrrow solves STRIP packing (a fixed strip_height,
minimize the strip's width to fit a given, fixed quantity of every item).
Our problem fixes BOTH sheet dimensions and asks for the max number of
*complete sets* n. We bridge this by fixing strip_height=W and searching
over n (how many copies of every type to demand), accepting n if the
resulting width fits within L - this needs several solve() calls (one per
candidate n), unlike v1/v4 which search over n internally in one pass.

Empirically verified (see NOTES.md): spyrrow's `rotation`+`translation`
convention is exactly our spec's Qi = T + Rot(theta)*Pi, rotating around the
ORIGIN of the shape's own local coordinates (so we pass through the raw
input vertices unchanged, no centroid shift needed), and its two axes map
directly onto ours (Y bounded by strip_height=our W, X is the minimized
width=our L) - translations can be used as (x,y) in our output as-is.
"""
import math
import multiprocessing as mp
import os
import time

from spyrrow import Item, StripPackingInstance, StripPackingConfig

GAP = 1.0
# spyrrow's internal geometry appears to run in single (float32) precision
# (its reported coordinates only carry ~7 significant digits) - a bare 1.0mm
# request can come back a hair short (observed: 0.999465mm, a 0.0005mm
# shortfall). Ask for a bit more than the spec's gap so the real, checked
# distance clears it; postprocess.finalize() still drops anything that
# somehow doesn't, but losing a whole set to a sub-millimeter rounding slip
# is wasteful enough to avoid up front.
GAP_SAFE = GAP + 0.05
CIRCLE_SIDES = 96


def circle_shape(radius, n=CIRCLE_SIDES):
    """Circumscribed n-gon centered at local (0,0) - a conservative (safe)
    stand-in for the circle: true circle subset of this polygon, so any
    separation spyrrow guarantees between polygons also holds for the real
    circles (dist(subset,subset) >= dist(superset,superset))."""
    r = radius / math.cos(math.pi / n)
    return [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def _orientations():
    """SPY_ORIENT: rỗng = xoay tự do (mặc định); "90" = chỉ 0/90/180/270 độ;
    "180" = chỉ 0/180 độ. Giới hạn góc thu nhỏ không gian tìm kiếm, có thể
    giúp spyrrow hội tụ nhanh hơn khi mảnh vốn được cho ở hướng 'đẹp'."""
    v = os.environ.get("SPY_ORIENT", "")
    if v == "90":
        return [0.0, 90.0, 180.0, 270.0]
    if v == "180":
        return [0.0, 180.0]
    return None


def build_items(piece_types, n_sets):
    orient = _orientations()
    items = []
    for pt in piece_types:
        demand = pt.quantity * n_sets
        if demand <= 0:
            continue
        shape = circle_shape(pt.radius) if pt.is_circle else [tuple(v) for v in pt.vertices]
        items.append(Item(id=pt.id, shape=shape, demand=demand, allowed_orientations=orient))
    return items


def _num_workers():
    # spyrrow's own default (None) spawns one collision-detection thread per
    # logical core in EVERY solve() call - with several solves running at
    # once that oversubscribes the CPU badly. "auto" splits the cores this
    # process may use (respects taskset) across SPY_CONCURRENT_SOLVES solves.
    v = os.environ.get("SPY_NUM_WORKERS", "")
    if v == "":
        return None
    if v == "auto":
        try:
            ncpu = len(os.sched_getaffinity(0))
        except AttributeError:
            ncpu = os.cpu_count() or 1
        return max(1, ncpu // int(os.environ.get("SPY_CONCURRENT_SOLVES", "4")))
    return int(v)


def _spyrrow_config(time_budget, seed, kind):
    kind_term = os.environ.get(f"SPY_EARLY_TERM_{kind.upper()}")
    if kind_term is None and kind == "trunc":
        kind_term = "0"  # a single long run: use the whole budget
    early_term = (kind_term if kind_term is not None
                  else os.environ.get("SPY_EARLY_TERM", "1")) != "0"
    simpl = os.environ.get("SPY_SIMPL_TOL", "")
    cfg = StripPackingConfig(total_computation_time=max(1, int(round(time_budget))),
                             min_items_separation=GAP_SAFE,
                             poly_simpl_tolerance=float(simpl) if simpl else None,
                             early_termination=early_term,
                             num_workers=_num_workers(),
                             seed=seed)
    # SPY_ITER / SPY_STRIKE: iter_no_imprv_limit / strike_limit của bộ tách chồng lấn
    # (mặc định sparrow 200 / 3); SPY_EXPL_FRAC: tỉ lệ thời gian pha khám phá (mặc định 0,8).
    # Chỉ áp dụng cho cụm.
    if kind == "cluster":
        if os.environ.get("SPY_ITER"):
            cfg.iter_no_imprv_limit = int(os.environ["SPY_ITER"])
        if os.environ.get("SPY_STRIKE"):
            cfg.strike_limit = int(os.environ["SPY_STRIKE"])
        if os.environ.get("SPY_EXPL_FRAC"):
            fr = float(os.environ["SPY_EXPL_FRAC"])
            tot = max(1, int(round(time_budget)))
            import datetime
            ex = max(1, int(round(tot * fr)))
            cfg.exploration_time = datetime.timedelta(seconds=ex)
            cfg.compression_time = datetime.timedelta(seconds=max(1, tot - ex))
    # SPY_CONCAVITY="0.01,0.01": lấp các khe lõm hẹp (hình chỉ phình ra, không
    # nhỏ đi - an toàn), như công cụ dòng lệnh của sparrow mặc định làm.
    conc = os.environ.get("SPY_CONCAVITY", "")
    if conc:
        a, b = (float(x) for x in conc.split(","))
        cfg.narrow_concavity_cutoff = (a, b)
    return cfg


def _run_spyrrow(W, piece_types, n_sets, time_budget, seed, kind="gallop"):
    """Core spyrrow call shared by every search strategy below: pack exactly
    `n_sets` copies of every piece type into a strip of fixed height W,
    letting spyrrow minimize the strip's width. Returns (width, placements)
    with placements using LOCAL set_id 1..n_sets, untranslated (as spyrrow's
    own (0,0)-anchored strip puts them) - callers translate/renumber as
    needed (search_spyrrow uses them as-is; search_clustered offsets and
    renumbers when laying multiple clusters side by side)."""
    items = build_items(piece_types, n_sets)
    if not items:
        return 0.0, []
    inst = StripPackingInstance(name="", strip_height=float(W), items=items)
    cfg = _spyrrow_config(time_budget, seed, kind)
    sol = inst.solve(cfg)
    per_type = {}
    for p in sol.placed_items:
        per_type.setdefault(p.id, []).append(p)
    placements = []
    for pt in piece_types:
        plist = per_type.get(pt.id, [])
        for idx, p in enumerate(plist):
            set_id = idx // pt.quantity + 1
            if pt.is_circle:
                placements.append({"set_id": set_id, "piece_id": pt.id,
                                    "center": p.translation})
            else:
                theta = math.radians(p.rotation)
                c, s = math.cos(theta), math.sin(theta)
                tx, ty = p.translation
                verts = [(c * x - s * y + tx, s * x + c * y + ty) for x, y in pt.vertices]
                placements.append({"set_id": set_id, "piece_id": pt.id, "vertices": verts})
    return float(sol.width), placements


def _piece_max_x(pl, pt):
    if pt.is_circle:
        return pl["center"][0] + pt.radius
    return max(x for x, _ in pl["vertices"])


def truncate_to_length(placements, piece_types, L):
    """Salvage an over-long layout: keep only pieces lying entirely within
    x <= L and count how many COMPLETE sets they still form. Pieces of one
    type are interchangeable, so set_ids are simply reassigned. Every kept
    pair was already >= GAP_SAFE apart in the original layout, so the
    result stays valid. Returns (placements, n)."""
    by_type = {pt.id: pt for pt in piece_types}
    inside = {pt.id: [] for pt in piece_types}
    for pl in placements:
        pt = by_type[pl["piece_id"]]
        mx = _piece_max_x(pl, pt)
        if mx <= L - 0.01:
            inside[pt.id].append((mx, pl))
    n = min(len(inside[pt.id]) // pt.quantity for pt in piece_types if pt.quantity > 0)
    if n <= 0:
        return [], 0
    out = []
    for pt in piece_types:
        chosen = sorted(inside[pt.id], key=lambda t: t[0])[:n * pt.quantity]
        for idx, (_, pl) in enumerate(chosen):
            q = dict(pl)
            q["set_id"] = idx // pt.quantity + 1
            out.append(q)
    return out, n


def _solve_for_n_worker(L, W, piece_types, n_sets, time_budget, seed, conn):
    """Runs in a subprocess (see `solve_for_n`) - does the actual spyrrow
    call. Never let an exception escape uncaught: the parent is waiting on
    this pipe and must always get an answer (or time out safely).

    Sends (placements, n_got): n_got == n_sets when everything fits; when
    the strip came out longer than L, the layout is truncated at L instead of
    thrown away, and n_got is however many complete sets survive (often
    still > the caller's best when the attempt overshot by a big jump)."""
    try:
        width, placements = _run_spyrrow(W, piece_types, n_sets, time_budget, seed)
        if width <= L + 1e-6:
            conn.send((placements, n_sets))
        elif os.environ.get("SPY_TRUNCATE", "0") != "0":
            conn.send(truncate_to_length(placements, piece_types, L))
        else:
            conn.send(([], 0))
    except Exception:
        conn.send(([], 0))
    finally:
        conn.close()


def _solve_trunc_worker(L, W, piece_types, n_sets, time_budget, seed, conn):
    """For `search_overpack_truncate`: always truncate at L (the layout is
    deliberately over-long), whatever SPY_TRUNCATE says."""
    try:
        width, placements = _run_spyrrow(W, piece_types, n_sets, time_budget, seed, kind="trunc")
        if width <= L + 1e-6:
            conn.send((placements, n_sets))
        else:
            conn.send(truncate_to_length(placements, piece_types, L))
    except Exception:
        conn.send(([], 0))
    finally:
        conn.close()


def search_overpack_truncate(L, W, piece_types, time_budget=90.0, overpack=0.92, seed=7):
    """One long spyrrow run on MORE sets than can fit (overpack * area bound),
    then cut the strip at L and keep the complete sets left of the cut.
    Unlike the galloping search no time is spent on failed attempts: the
    whole budget goes into compacting one layout, and only the sets that
    straddle the cut are lost. Returns (placements, n, elapsed)."""
    start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = int((L * W) / area_per_set) if area_per_set > 0 else 0
    if theoretical_max <= 0:
        return [], 0, 0.0
    n_target = max(1, min(theoretical_max, math.ceil(overpack * theoretical_max)))
    placements, n = _run_in_subprocess(_solve_trunc_worker,
                                       (L, W, piece_types, n_target, time_budget, seed),
                                       time_budget, ([], 0))
    return placements, n, time.time() - start


def _solve_cluster_worker(W, piece_types, k_sets, time_budget, seed, conn):
    """Like `_solve_for_n_worker`, but for `search_clustered`: we want the
    raw achieved width regardless of any sheet length L (there is no L here
    - a cluster is combined with others later), so there is no fits/doesn't
    fit verdict, just (width, placements) or (None, []) on failure/timeout."""
    try:
        # SPY_WORKERS_K="1:0.25,2:0.33,3:1.0": số luồng cho cụm k = tỉ lệ x số nhân được
        # dùng. Cụm lớn chiếm phần lớn chiều dài tấm nên được nhiều sức tính hơn.
        spec = os.environ.get("SPY_WORKERS_K", "")
        if spec:
            fr = dict((int(a), float(b)) for a, b in (x.split(":") for x in spec.split(",")))
            if k_sets in fr:
                try:
                    ncpu = len(os.sched_getaffinity(0))
                except AttributeError:
                    ncpu = os.cpu_count() or 1
                os.environ["SPY_NUM_WORKERS"] = str(max(1, int(round(fr[k_sets] * ncpu))))
        width, placements = _run_spyrrow(W, piece_types, k_sets, time_budget, seed, kind="cluster")
        conn.send((width, placements))
    except Exception:
        conn.send((None, []))
    finally:
        conn.close()


# Testing found spyrrow can, on rare borderline-n instances, run far past its
# own `total_computation_time` (one case: an allotted ~90s call did not
# return for 56+ minutes) - its internal budget is apparently not a hard
# guarantee. Since a submission that overruns the spec's 120s/set cap scores
# the worst possible result (WA=L*W), we never trust that budget alone: every
# call runs in a subprocess with its own hard wall-clock deadline, killed
# outright if it's exceeded.
_MP_CTX = mp.get_context("spawn")
HARD_TIMEOUT_MARGIN = 8.0


def _run_in_subprocess(worker, args, time_budget, default_result):
    """Run `worker(*args, conn)` in its own subprocess with a hard wall-clock
    deadline, regardless of what spyrrow itself does internally (see
    `solve_for_n`'s docstring history in NOTES.md: its own time-budget config
    is not a hard guarantee). Waits on the PIPE, not the process: the child
    can send its answer and still not exit promptly afterward (observed -
    likely a lingering internal thread pool spyrrow spins up), so
    `Process.join()` alone would wrongly treat an already-finished, correct
    result as a timeout."""
    parent_conn, child_conn = _MP_CTX.Pipe(duplex=False)
    proc = _MP_CTX.Process(target=worker, args=(*args, child_conn))
    proc.start()
    child_conn.close()  # only the child should hold the writable end
    deadline = time.time() + time_budget + HARD_TIMEOUT_MARGIN
    try:
        got_result = parent_conn.poll(max(0.0, deadline - time.time()))
        result = parent_conn.recv() if got_result else default_result
    except EOFError:
        result = default_result
    finally:
        parent_conn.close()
    if proc.is_alive():
        proc.terminate()
        proc.join(3.0)
        if proc.is_alive():
            proc.kill()
            proc.join()
    return result


def solve_for_n(L, W, piece_types, n_sets, time_budget, seed=None):
    """Try to pack exactly n_sets complete sets, enforcing a hard wall-clock
    deadline regardless of what spyrrow itself does internally. Returns
    (placements, n_got): n_got == n_sets means it all fit; n_got < n_sets
    means the layout needed more than L and was truncated at L (n_got may be
    0, also on a timeout kill)."""
    return _run_in_subprocess(_solve_for_n_worker, (L, W, piece_types, n_sets, time_budget, seed),
                               time_budget, ([], 0))


def solve_cluster_width(W, piece_types, k_sets, time_budget, seed=None):
    """Pack exactly k_sets complete sets as tightly as possible (no sheet
    length L involved - just minimize the strip width), enforcing the same
    hard wall-clock deadline. Returns (width, placements), or (None, []) on
    failure/timeout."""
    return _run_in_subprocess(_solve_cluster_worker, (W, piece_types, k_sets, time_budget, seed),
                               time_budget, (None, []))


def search_spyrrow(L, W, piece_types, time_budget=90.0, start_n=0, seed=1):
    """Galloping search from `start_n` (a cheap v1 seed, used only as a
    starting point - its placements are NOT needed here): try increasingly
    large forward jumps while they keep succeeding, halve the jump size on
    failure and retry from the last confirmed n. This is deliberately
    monotonic - `best_n` only ever moves up from `start_n`, never resets to
    0 on a bad attempt - because an earlier "jump straight to an estimated
    target, give up entirely if that one attempt doesn't pan out" design
    was found to be too fragile: a close, almost-successful attempt that
    ran just a little over budget threw away ALL progress instead of
    quietly keeping the best n actually confirmed so far. A full `solve()`
    can legitimately need a lot of time to converge on a hard instance
    (observed: ~25s for one file's n=28 but ~90s for its n=29 once the
    gap-safety margin was added), so every attempt gets a real chunk of
    time, not a token one - "doesn't fit yet" can mean "needs more time" as
    much as "is infeasible".

    Returns (placements, n, elapsed) - n > start_n always (or (​[], 0, ...)
    if nothing beat start_n at all), so the caller can safely keep whatever
    it already had whenever this returns n=0."""
    start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = int((L * W) / area_per_set) if area_per_set > 0 else 0
    if theoretical_max <= start_n:
        return [], 0, 0.0

    def remaining():
        return time_budget - (time.time() - start)

    best_placements, best_n = [], start_n
    step = max(2, round(start_n * 0.25)) if start_n > 0 else 2
    n = min(theoretical_max, start_n + step)
    attempt = 0
    while remaining() > 15.0 and n > best_n:
        attempt += 1
        # Later attempts get a growing share of what's left, since the
        # frontier (where it actually matters) tends to need much more time
        # than early, easy jumps.
        per_attempt = min(remaining(), max(25.0, remaining() * 0.7))
        placements, n_got = solve_for_n(L, W, piece_types, n, per_attempt, seed=seed)
        if n_got >= n:
            best_placements, best_n = placements, n
            step = max(1, int(step * 1.5))
            n = min(theoretical_max, n + step)
        else:
            if n_got > best_n:
                best_placements, best_n = placements, n_got
            step = step // 2
            if step < 1:
                break
            n = best_n + step

    if best_n <= start_n:
        return [], 0, time.time() - start
    return best_placements, best_n, time.time() - start


def search_spyrrow_multiseed(L, W, piece_types, time_budget=90.0, start_n=0, seeds=(1, 2, 3)):
    """Like `search_spyrrow`, but runs one independent galloping search per
    seed CONCURRENTLY (each its own chain of subprocess attempts) and keeps
    the best n found across all of them. Different seeds start spyrrow's
    solver from different random initial layouts/rotations, so independent
    runs can converge to different local optima - this is a straightforward
    multi-start strategy, cross-validated by another team's own experiment
    on this same contest problem (see NOTES.md). Only worth it with enough
    idle cores - each seed gets its own close-to-full time_budget, same
    tradeoff as `search_clustered_parallel`.

    Returns (placements, n, elapsed) - same contract as `search_spyrrow`."""
    import concurrent.futures

    best_placements, best_n, best_elapsed = [], start_n, 0.0
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(seeds)) as pool:
        futures = [
            pool.submit(search_spyrrow, L, W, piece_types, time_budget=time_budget,
                        start_n=start_n, seed=s)
            for s in seeds
        ]
        for fut in concurrent.futures.as_completed(futures):
            placements, n, elapsed = fut.result()
            if n > best_n:
                best_placements, best_n, best_elapsed = placements, n, elapsed
    return best_placements, best_n, best_elapsed


def search_clustered_parallel(L, W, piece_types, time_budget=90.0, seed=1, max_k=3, cells_out=None):
    """Same idea as `search_clustered`, but for a machine with cores to
    spare: instead of splitting time_budget across k=1..max_k sequentially
    (each getting only ~time_budget/max_k), launch every k concurrently via
    a thread per k - each thread blocks on its own `solve_cluster_width`
    subprocess call (which releases the GIL while waiting on the pipe), so
    the OS schedules the actual subprocesses on separate cores in true
    parallel. Every k gets close to the FULL time_budget instead of a
    divided share. On a single/dual-core machine this would just contend
    for the same cores and gain nothing (or slow down from oversubscription)
    - only worth using where there are enough idle cores (see NOTES.md).

    Returns (placements, n, elapsed) - same contract as `search_clustered`.
    """
    import concurrent.futures

    start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = int((L * W) / area_per_set) if area_per_set > 0 else 0
    if theoretical_max <= 0:
        return [], 0, 0.0

    max_k = max(1, min(max_k, theoretical_max))
    per_k_budget = max(15.0, time_budget - 5.0)

    # RUN_TWO_PHASE=1: pha 1 giải k=1..max_k trong ~60% thời gian, pha 2 dùng
    # phần còn lại cho các cụm lớn hơn (k=max_k+1, max_k+2) và giải lại k=2
    # với seed khác - thêm "mảnh ghép" độ rộng khác nhau để DP lấp phần lẻ
    # cuối tấm. Không chia nhỏ CPU: mỗi pha chỉ có tối đa 3 lời giải song song.
    if os.environ.get("RUN_TWO_PHASE", "0") != "0":
        return _search_clustered_two_phase(L, W, piece_types, time_budget, seed, max_k,
                                           theoretical_max, start)

    # SPY_CLUSTER_SEEDS="1,2,3": mỗi cụm k được giải song song với nhiều
    # seed, giữ lời giải hẹp nhất (multi-start). Mặc định chỉ dùng `seed`.
    seeds_env = os.environ.get("SPY_CLUSTER_SEEDS", "")
    seeds = [int(s) for s in seeds_env.split(",") if s.strip()] or [seed]

    widths = {}
    cell_placements = {}
    jobs = [(k, s) for k in range(1, max_k + 1) for s in seeds]
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {
            pool.submit(solve_cluster_width, W, piece_types, k, per_k_budget, s): k
            for k, s in jobs
        }
        for fut in concurrent.futures.as_completed(futures):
            k = futures[fut]
            width, placements = fut.result()
            if width is not None and placements and width < widths.get(k, math.inf):
                widths[k] = width
                cell_placements[k] = placements

    if cells_out is not None:
        # cho bước nén n+1 (solver_nplus) dựng lại bố cục n+1 bộ từ chính các cụm này
        cells_out["widths"], cells_out["cells"] = dict(widths), dict(cell_placements)

    if not widths:
        return [], 0, time.time() - start

    D = [math.inf] * (theoretical_max + 1)
    choice = [0] * (theoretical_max + 1)
    D[0] = 0.0
    for n in range(1, theoretical_max + 1):
        for k, w_k in widths.items():
            if k > n or D[n - k] == math.inf:
                continue
            gap = GAP_SAFE if n - k > 0 else 0.0
            cand = D[n - k] + gap + w_k
            if cand < D[n]:
                D[n] = cand
                choice[n] = k

    best_n = 0
    for n in range(theoretical_max, 0, -1):
        if D[n] <= L + 1e-6:
            best_n = n
            break
    if best_n == 0:
        return [], 0, time.time() - start

    ks = []
    n = best_n
    while n > 0:
        k = choice[n]
        ks.append(k)
        n -= k

    placements = []
    x_offset = 0.0
    set_id_offset = 0
    for k in ks:
        placements.extend(_offset_and_renumber(cell_placements[k], set_id_offset, x_offset))
        set_id_offset += k
        x_offset += widths[k] + GAP_SAFE

    # RUN_JOINT=1: thử nối cụm áp sát theo đường viền (xoay 180° nếu lợi) - xem joint.py.
    # Chỉ dùng khi nhờ đó đặt thêm được bộ.
    if os.environ.get("RUN_JOINT", "0") != "0":
        try:
            from joint import dp_assemble_joint
            pl_j, n_j, _ = dp_assemble_joint(L, W, piece_types, widths, cell_placements,
                                             min(theoretical_max, best_n + 2), limit=L)
            if pl_j is not None and n_j > best_n:
                return pl_j, n_j, time.time() - start
        except Exception:
            pass

    return placements, best_n, time.time() - start


def _dp_assemble(L, widths, cell_placements, theoretical_max):
    """DP ghép cụm như trong search_clustered_parallel: D[n] = độ dài nhỏ nhất
    để đặt n bộ. Trả về (placements, n)."""
    D = [math.inf] * (theoretical_max + 1)
    choice = [0] * (theoretical_max + 1)
    D[0] = 0.0
    for n in range(1, theoretical_max + 1):
        for k, w_k in widths.items():
            if k > n or D[n - k] == math.inf:
                continue
            cand = D[n - k] + (GAP_SAFE if n - k > 0 else 0.0) + w_k
            if cand < D[n]:
                D[n], choice[n] = cand, k
    best_n = next((n for n in range(theoretical_max, 0, -1) if D[n] <= L + 1e-6), 0)
    if best_n == 0:
        return [], 0
    placements, x_offset, set_id_offset, n = [], 0.0, 0, best_n
    while n > 0:
        k = choice[n]
        placements.extend(_offset_and_renumber(cell_placements[k], set_id_offset, x_offset))
        set_id_offset += k
        x_offset += widths[k] + GAP_SAFE
        n -= k
    return placements, best_n


def _search_clustered_two_phase(L, W, piece_types, time_budget, seed, max_k,
                                theoretical_max, start):
    import concurrent.futures

    widths, cells = {}, {}

    def run_jobs(jobs, budget):
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futs = {pool.submit(solve_cluster_width, W, piece_types, k, budget, s): k
                    for k, s in jobs}
            for fut in concurrent.futures.as_completed(futs):
                k = futs[fut]
                w, pl = fut.result()
                if w is not None and pl and w < widths.get(k, math.inf):
                    widths[k], cells[k] = w, pl

    frac = float(os.environ.get("RUN_PHASE1_FRAC", "0.6"))
    run_jobs([(k, seed) for k in range(1, max_k + 1)], max(15.0, time_budget * frac))
    remaining = time_budget - (time.time() - start) - 5.0
    if remaining > 12.0:
        jobs = [(k, seed) for k in (max_k + 1, max_k + 2) if k <= theoretical_max]
        jobs.append((min(2, max_k), seed + 100))
        run_jobs(jobs, remaining)
    if not widths:
        return [], 0, time.time() - start
    placements, n = _dp_assemble(L, widths, cells, theoretical_max)
    return placements, n, time.time() - start


def _offset_and_renumber(placements, set_id_offset, x_offset):
    """Shift a cluster's placements (local set_id 1..k, anchored at x=0) to
    sit after `set_id_offset` already-placed sets, starting at `x_offset`
    along the sheet length. Rotation is unaffected - only translate."""
    out = []
    for p in placements:
        new = dict(p)
        new["set_id"] = p["set_id"] + set_id_offset
        if "center" in p:
            cx, cy = p["center"]
            new["center"] = (cx + x_offset, cy)
        else:
            new["vertices"] = [(x + x_offset, y) for x, y in p["vertices"]]
        out.append(new)
    return out


def search_clustered(L, W, piece_types, time_budget=90.0, seed=1, max_k=3):
    """Alternative strategy, cross-validated by several independent teams'
    published approaches to this same contest problem (see NOTES.md): rather
    than asking spyrrow to pack all n sets' worth of pieces in one go (for a
    file with n~20-30, that is 400-900+ loose pieces on a single 6000mm-long
    strip), pack small standalone "clusters" of k=1..max_k complete sets
    (only a few dozen pieces each) as tightly as spyrrow can in the time
    given, then combine copies of those clusters end to end along the sheet
    length via dynamic programming - an exact, instant 1D cutting-stock
    recurrence once the per-cluster widths are known.

    Why this can beat a single full-strip spyrrow call: collision-separation
    pressure in spyrrow's search has to propagate all the way down a long
    strip to compress it fully, and in practice stalls short of the end
    (observed: spyrrow asked for ~24 sets' worth in one go left ~260mm of
    slack at the tail end that a cluster-based layout could reclaim). A
    cluster of a few dozen pieces has far fewer free variables and converges
    tighter in the same wall-clock time; the DP then finds the exact best
    combination of cluster sizes for this file's L, with zero search of its
    own.

    Returns (placements, n, elapsed)."""
    start = time.time()
    area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
    theoretical_max = int((L * W) / area_per_set) if area_per_set > 0 else 0
    if theoretical_max <= 0:
        return [], 0, 0.0

    max_k = max(1, min(max_k, theoretical_max))
    per_k_budget = max(15.0, (time_budget * 0.85) / max_k)

    widths = {}
    cell_placements = {}
    for k in range(1, max_k + 1):
        remaining = time_budget - (time.time() - start)
        if remaining <= 10.0:
            break
        budget = min(remaining - 5.0, per_k_budget)
        width, placements = solve_cluster_width(W, piece_types, k, budget, seed=seed)
        if width is not None and placements:
            widths[k] = width
            cell_placements[k] = placements

    if not widths:
        return [], 0, time.time() - start

    # D[n] = minimal sheet length to pack n sets as a sequence of clusters,
    # each pair of adjacent clusters separated by the same gap margin used
    # within a cluster (clusters are independently laid out within their own
    # [0, width] x [0, W] box, so placing them side by side with >= GAP_SAFE
    # between boxes guarantees >= GAP_SAFE between any pair of pieces from
    # different clusters too - no extra geometry check needed).
    D = [math.inf] * (theoretical_max + 1)
    choice = [0] * (theoretical_max + 1)
    D[0] = 0.0
    for n in range(1, theoretical_max + 1):
        for k, w_k in widths.items():
            if k > n or D[n - k] == math.inf:
                continue
            gap = GAP_SAFE if n - k > 0 else 0.0
            cand = D[n - k] + gap + w_k
            if cand < D[n]:
                D[n] = cand
                choice[n] = k

    best_n = 0
    for n in range(theoretical_max, 0, -1):
        if D[n] <= L + 1e-6:
            best_n = n
            break
    if best_n == 0:
        return [], 0, time.time() - start

    ks = []
    n = best_n
    while n > 0:
        k = choice[n]
        ks.append(k)
        n -= k

    placements = []
    x_offset = 0.0
    set_id_offset = 0
    for k in ks:
        placements.extend(_offset_and_renumber(cell_placements[k], set_id_offset, x_offset))
        set_id_offset += k
        x_offset += widths[k] + GAP_SAFE

    return placements, best_n, time.time() - start
