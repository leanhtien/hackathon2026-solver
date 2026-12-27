import argparse
import os
import time

from io_utils import load_input, write_output
from solver import solve
from checker import check_solution
from postprocess import finalize

try:
    from solver_spyrrow import (search_spyrrow, search_clustered, search_clustered_parallel,
                                 search_spyrrow_multiseed, search_overpack_truncate)
    HAVE_SPYRROW = True
except ImportError:
    HAVE_SPYRROW = False

try:
    import solver_nplus
except ImportError:
    solver_nplus = None


def run_with_spyrrow(L, W, piece_types, input_path, time_budget, t0):
    # Cheap v1 single-pass solve as an absolute-floor safety net - every
    # later strategy below only ever replaces this if it's strictly better,
    # so the final result can never be worse than this floor.
    budget_seed = min(8.0, time_budget * 0.1)
    p_seed, n_seed, _ = solve(L, W, piece_types, time_budget=budget_seed)
    p_seed, r_seed = finalize(input_path, p_seed)
    best_placements, best_n, best_label = p_seed, r_seed["n"], "v1-seed"

    # Cluster + DP: pack small k=1..3-set clusters as tight as spyrrow can
    # in the time given, then combine them end to end via dynamic
    # programming (see solver_spyrrow.search_clustered's docstring - this
    # idea is cross-validated by several independent teams' write-ups for
    # this same contest problem, not just our own guess). Often beats a
    # single full-strip spyrrow call because small clusters converge far
    # tighter in the same wall-clock time than packing all n sets' worth of
    # pieces loose on one long strip.
    remaining = time_budget - (time.time() - t0) - 5.0
    cluster_budget = max(20.0, remaining * 0.55)
    p_cl, n_cl, _ = search_clustered(L, W, piece_types, time_budget=cluster_budget)
    if n_cl > best_n:
        best_placements, best_n, best_label = p_cl, n_cl, "cluster-dp"

    # Whatever time remains: try to push further with a direct full-strip
    # galloping search, starting from (and never regressing below) the best
    # n found so far.
    remaining = time_budget - (time.time() - t0) - 5.0
    if remaining > 15.0:
        p_sp, n_sp, _ = search_spyrrow(L, W, piece_types, time_budget=remaining, start_n=best_n)
        if n_sp > best_n:
            best_placements, best_n, best_label = p_sp, n_sp, "spyrrow"

    return best_placements, best_n, best_label


def run_with_spyrrow_parallel(L, W, piece_types, input_path, time_budget, t0, max_k=3):
    """Like `run_with_spyrrow`, but for a machine with cores to spare
    (see NOTES.md): instead of time-slicing cluster-dp and the full-strip
    galloping search one after another, run them CONCURRENTLY from the
    start, each given close to the full remaining budget - no more
    deciding up front how to split time between strategies. Only makes
    sense where there are enough idle cores that neither strategy's own
    (already-parallel, for cluster-dp) subprocesses meaningfully contend
    with the other's.

    `max_k` is exposed (default 3, matching production) only so experiments
    can try a different cluster-dp fan-out without touching the default -
    see NOTES.md for why this is worth re-testing under this architecture."""
    import concurrent.futures

    # RUN_PLAIN=1: mốc "Sparrow gốc" cho bảng đối chứng. Chỉ dùng spyrrow xếp cả tấm, tìm n
    # lớn nhất bằng tìm kiếm nhảy bậc, bắt đầu từ 70% cận trên theo diện tích (bắt đầu từ 0
    # thì 108 giây chỉ đủ vài lần thử). Không phân cụm, không DP, không nén n+1.
    if os.environ.get("RUN_PLAIN", "0") != "0":
        area_set = sum(pt.area * pt.quantity for pt in piece_types)
        nmax = int(L * W / area_set) if area_set > 0 else 0
        from solver_spyrrow import solve_for_n
        deadline = t0 + time_budget - 3.0
        n = max(1, int(0.72 * nmax))
        best_p, best_n, fail_n = [], 0, None
        while deadline - time.time() > 12.0 and n > best_n and (fail_n is None or n < fail_n):
            left = deadline - time.time()
            per = min(left, max(20.0, left * 0.45))
            p, got = solve_for_n(L, W, piece_types, n, per)
            if got >= n:
                best_p, best_n = p, n
                n = n + 2 if fail_n is None else min(fail_n - 1, n + max(1, (fail_n - n) // 2))
            else:
                if got > best_n:  # spyrrow cắt tại L vẫn giữ được got bộ hoàn chỉnh
                    best_p, best_n = p, got
                fail_n = n
                n = (best_n + n) // 2 if best_n > 0 else max(1, n - 3)
                if n <= best_n:
                    break
        return best_p, best_n, "sparrow-plain"

    budget_seed = min(8.0, time_budget * 0.1)
    # RUN_SEED_PAR=1: lời giải v1 (chỉ để dự phòng) chạy SONG SONG với cụm thay vì chặn
    # 8 giây đầu; cụm có thêm ~8 giây. Chỉ dùng khi không chạy galloping (cần start_n).
    seed_par = os.environ.get("RUN_SEED_PAR", "0") != "0" and os.environ.get("RUN_GALLOP", "1") == "0"
    seed_pool = None
    if seed_par:
        import concurrent.futures as _cf
        seed_pool = _cf.ThreadPoolExecutor(max_workers=1)
        fut_seed = seed_pool.submit(solve, L, W, piece_types, time_budget=budget_seed)
        best_placements, best_n, best_label = [], 0, "none"
    else:
        p_seed, n_seed, _ = solve(L, W, piece_types, time_budget=budget_seed)
        p_seed, r_seed = finalize(input_path, p_seed)
        best_placements, best_n, best_label = p_seed, r_seed["n"], "v1-seed"

    # Bước nén n+1 (solver_nplus, công cụ Rust) chạy SAU cluster-DP, nên dành
    # riêng cho nó RUN_NPLUS_RESERVE giây; không có file chạy nplus thì không dành.
    use_nplus = solver_nplus is not None and solver_nplus.available()
    nplus_reserve = float(os.environ.get("RUN_NPLUS_RESERVE", "28")) if use_nplus else 0.0
    remaining = time_budget - (time.time() - t0) - 5.0 - nplus_reserve
    cells_out = {}
    overpack = float(os.environ.get("RUN_OVERPACK", "0"))  # 0 = leg disabled
    # RUN_GALLOP=0 bỏ nhánh tìm kiếm nhảy bậc để dồn CPU cho cluster-DP;
    # RUN_MAX_K ghi đè số cụm k tối đa.
    use_gallop = os.environ.get("RUN_GALLOP", "1") != "0"
    max_k = int(os.environ.get("RUN_MAX_K", max_k))
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        fut_cluster = pool.submit(search_clustered_parallel, L, W, piece_types,
                                   time_budget=remaining, max_k=max_k, cells_out=cells_out)
        fut_gallop = (pool.submit(search_spyrrow, L, W, piece_types,
                                  time_budget=remaining, start_n=best_n)
                      if use_gallop else None)
        fut_trunc = (pool.submit(search_overpack_truncate, L, W, piece_types,
                                 time_budget=remaining, overpack=overpack)
                     if overpack > 0 else None)
        p_cl, n_cl, _ = fut_cluster.result()
        p_sp, n_sp, _ = fut_gallop.result() if fut_gallop else ([], 0, 0.0)
        p_tr, n_tr, _ = fut_trunc.result() if fut_trunc else ([], 0, 0.0)

    if seed_pool is not None:
        p_seed, n_seed, _ = fut_seed.result()
        seed_pool.shutdown()
        p_seed, r_seed = finalize(input_path, p_seed)
        best_placements, best_n, best_label = p_seed, r_seed["n"], "v1-seed"
    if n_cl > best_n:
        best_placements, best_n, best_label = p_cl, n_cl, "cluster-dp-parallel"
    if n_sp > best_n:
        best_placements, best_n, best_label = p_sp, n_sp, "spyrrow"
    if n_tr > best_n:
        best_placements, best_n, best_label = p_tr, n_tr, "overpack-truncate"

    if use_nplus and cells_out.get("widths"):
        log = []
        got = solver_nplus.try_add_sets(L, W, piece_types, input_path, cells_out["widths"],
                                        cells_out["cells"], best_n,
                                        deadline=t0 + time_budget - 3.0, log=log)
        if os.environ.get("RUN_NPLUS_LOG"):
            print("nplus:", log, flush=True)
        if got is not None and got[1] > best_n:
            best_placements, best_n = got[0], got[1]
            best_label = best_label + "+nplus"

    return best_placements, best_n, best_label


def run_with_spyrrow_multiseed(L, W, piece_types, input_path, time_budget, t0, seeds=(1, 2, 3)):
    """Like `run_with_spyrrow_parallel`, but the galloping-search leg is
    itself a multi-start search across several random seeds run
    concurrently (`search_spyrrow_multiseed`) instead of a single seed=1
    run - trading more CPU cores for a chance at a better local optimum.
    Needs more idle cores than the plain parallel path (cluster-dp's up to
    3 k-threads plus len(seeds) galloping threads, all concurrent)."""
    import concurrent.futures

    budget_seed = min(8.0, time_budget * 0.1)
    p_seed, n_seed, _ = solve(L, W, piece_types, time_budget=budget_seed)
    p_seed, r_seed = finalize(input_path, p_seed)
    best_placements, best_n, best_label = p_seed, r_seed["n"], "v1-seed"

    remaining = time_budget - (time.time() - t0) - 5.0
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_cluster = pool.submit(search_clustered_parallel, L, W, piece_types,
                                   time_budget=remaining)
        fut_gallop = pool.submit(search_spyrrow_multiseed, L, W, piece_types,
                                  time_budget=remaining, start_n=best_n, seeds=seeds)
        p_cl, n_cl, _ = fut_cluster.result()
        p_sp, n_sp, _ = fut_gallop.result()

    if n_cl > best_n:
        best_placements, best_n, best_label = p_cl, n_cl, "cluster-dp-parallel"
    if n_sp > best_n:
        best_placements, best_n, best_label = p_sp, n_sp, "spyrrow-multiseed"

    return best_placements, best_n, best_label


def run_fallback(L, W, piece_types, input_path, time_budget, t0):
    # spyrrow unavailable in this environment (e.g. no matching wheel) -
    # fall back to the from-scratch solvers (see NOTES.md for how these
    # compare; spyrrow should always be preferred when it can be installed).
    from solver import search
    from solver_v4 import search_v4

    budget_v1 = min(30.0, time_budget * 0.3)
    p1, _, _ = search(L, W, piece_types, time_budget=budget_v1)
    p1, r1 = finalize(input_path, p1)

    EXTEND_RESERVE = 15.0
    remaining = time_budget - (time.time() - t0) - EXTEND_RESERVE
    budget_v4 = max(10.0, remaining)
    p4, n4, _ = search_v4(L, W, piece_types, time_budget=budget_v4, input_path=input_path)

    if r1["n"] >= n4:
        base_placements, base_n, base_label, other = p1, r1["n"], "v1", "v4"
    else:
        base_placements, base_n, base_label, other = p4, n4, "v4", "v1"

    from hybrid import extend_with_v1, extend_with_v4
    remaining = min(15.0, time_budget - (time.time() - t0) - 5.0)
    if remaining > 5.0:
        if other == "v4":
            combined, combined_n, _ = extend_with_v4(L, W, piece_types, base_placements,
                                                       base_n, remaining)
        else:
            combined, combined_n, _ = extend_with_v1(L, W, piece_types, base_placements,
                                                       base_n, remaining)
        if combined_n > base_n:
            return combined, combined_n, f"{base_label}+{other}"
    return base_placements, base_n, base_label


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input_json")
    ap.add_argument("output_json")
    ap.add_argument("--time-budget", type=float, default=100.0,
                     help="total wall-clock budget in seconds (spec cap is 120s/set; "
                          "default leaves ~20s headroom for process startup/IO overhead "
                          "not under this script's control)")
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--no-spyrrow", action="store_true",
                     help="force the v1/v4 fallback pipeline even if spyrrow is installed")
    ap.add_argument("--parallel", action="store_true",
                     help="run cluster-dp and galloping search concurrently instead of "
                          "time-sliced (only worth it on a many-core machine - see NOTES.md)")
    ap.add_argument("--multiseed", action="store_true",
                     help="like --parallel, but also runs the galloping search as several "
                          "concurrent random-seed attempts instead of one (needs even more "
                          "idle cores - see NOTES.md)")
    ap.add_argument("--max-k", type=int, default=3,
                     help="cluster-dp fan-out for --parallel (default 3, matching production); "
                          "exposed for experiments - see NOTES.md")
    args = ap.parse_args()

    L, W, piece_types = load_input(args.input_json)
    t0 = time.time()

    if HAVE_SPYRROW and args.multiseed:
        placements, n, label = run_with_spyrrow_multiseed(L, W, piece_types, args.input_json,
                                                             args.time_budget, t0)
    elif HAVE_SPYRROW and args.parallel:
        placements, n, label = run_with_spyrrow_parallel(
            L, W, piece_types, args.input_json, args.time_budget, t0, max_k=args.max_k)
    elif HAVE_SPYRROW and not args.no_spyrrow:
        placements, n, label = run_with_spyrrow(L, W, piece_types, args.input_json,
                                                  args.time_budget, t0)
    else:
        placements, n, label = run_fallback(L, W, piece_types, args.input_json,
                                             args.time_budget, t0)

    placements, report = finalize(args.input_json, placements)
    total_elapsed = time.time() - t0
    write_output(args.output_json, placements)
    print(f"solver={label}  n={report['n']}  total_time={total_elapsed:.2f}s")

    if not args.no_check:
        area_per_set = sum(pt.area * pt.quantity for pt in piece_types)
        print(f"checker: valid={report['valid']} n={report['n']} WA={report['WA']:.1f} "
              f"usage={report['usage']*100:.2f}%  (area_per_set={area_per_set:.1f})")
        if report["errors"]:
            print(f"{len(report['errors'])} error(s), first 10:")
            for e in report["errors"][:10]:
                print("  -", e)


if __name__ == "__main__":
    main()
