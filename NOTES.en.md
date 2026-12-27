# Technical notes

This document summarises the design, the main experiments and the lessons learned. Unless stated otherwise, all numbers were measured on a 24-core Xeon server. The Vietnamese version is [NOTES.md](NOTES.md).

## 1. Problems

**Fixed sheet.** Pack the maximum number of complete garment sets onto a 6000×1500 mm sheet.
- Each set has several polygon or circle piece types, each with a quantity.
- Free rotation; a gap of at least 1 mm between pieces.
- At most 120 s per file.
- Metric: n × set area / sheet area.

**Cutting plan.** Input: a fabric width W, a multi-size order and the patterns for each size.
- Choose markers (each holds a few sets of one or more sizes) and a layer count for each marker.
- Constraint: the total cut matches the order exactly, size by size.
- Rotation 0°/180° only; touching is allowed (0.01 mm tolerance).
- Metric: area of all pieces / (W × total fabric length).

## 2. Geometric core

The core is **sparrow** (KU Leuven, MIT), used through the **spyrrow** Python package. It solves strip packing: it lets pieces overlap temporarily, then separates them with guided local search. Among the open-source options we surveyed, it was the tightest for concave polygons.

The fixed-sheet task is the inverse problem (fixed length, maximise sets), so it needs an outer search layer. The cutting-plan task uses strip packing directly for each marker.

## 3. Fixed-sheet mode

1. **Clusters + dynamic programming.**
   - spyrrow packs clusters of 1, 2 and 3 sets in separate processes.
   - A 1-D DP, `D[n] = min_k D[n−k] + gap + w_k`, tiles the clusters along the sheet.
   - On 50 files with the same time budget, this beats running sparrow on the whole sheet by **+5.6 points** (75.40% → 81.01%).
2. **Joint compaction:** pushes adjacent clusters together on the true polygons (+0.64).
3. **n+1 insertion (`rust/nplus4`):**
   - Keep the n-set layout.
   - Place the pieces of set n+1 with a bottom-left fill on a bit grid. The grid only filters candidates; final positions are checked exactly.
   - Shrink back to length L with sparrow's separator.
4. **Robustness:**
   - Every spyrrow call runs in a subprocess with a hard deadline.
   - A greedy safety net guarantees a valid baseline.
   - An out-of-distribution test suite (circles only, deep stars, 256-vertex pieces, unsolvable cases) caught and fixed a real crash.
5. **Core optimisations:**

   | Change | Effect |
   |---|---|
   | Polygon simplification 0.001 (only inflates, so always safe) | +0.54 pts, 95% CI [+0.13, +0.98] |
   | Fewer collision poles (patch in `rust/spyrrow_patch`) | +0.30 pts |
   | Separator speed-up (`rust/sparrow_sep_patch`) | 3,740 → 4,432 separation rounds in 30 s |
   | LTO + `target-cpu=native` | Identical results, 12–14% faster |
   | Two seeds per cluster size | +2 sets per 50 files, no regressions |

**Current configuration (108 s, 24 cores):**

| Sample | Fabric usage |
|---|---|
| 100 files (0, 10, …, 990) | 83.28% |
| 100 other files (5, 15, …, 995) | 82.72% |
| **All 200 files** | **≈ 83.0%** |

There were 0 invalid layouts, and the longest run took 106 s.

## 4. Cutting-plan mode (`final_plan.py`)

1. **Calibrate:** measure efficiency vs. number of sets, eff(n), on the middle size.
2. **Enumerate candidate markers** (all combinations within windows of up to 3 adjacent sizes, n ≤ 10). Their length is estimated as area / (W·eff(n)).
3. **Solve an integer program (HiGHS):**
   - Variables: integer layers `y_m` and binary marker usage `z_m`.
   - Constraint: `Σ_m sets_{m,s} · y_m = order_s` for every size.
   - Objective: minimise `Σ L_m y_m + penalty · Σ z_m`.
4. **Iterate:** nest the selected markers for real, in parallel, replace the estimates with measured lengths and re-solve.
5. **Final pass:** compress the markers with the largest `L × layers`, then run the last integer program on measured lengths only.
6. **Validate independently with Shapely:**
   - inside the fabric width
   - 0°/180° only
   - complete sets
   - no pair of pieces overlapping by more than 0.01 mm

**Results.** On the 11 orders of the public final-round dataset (15 min each), efficiency ranged from 84.79% to 91.49%, **88.68% pooled**. Every plan cuts the order exactly and passes validation. On three orders with 9–10 sizes (986–4,030 garments) the pooled efficiency was 86.07%: more sizes mean fewer garments per size, so the plan needs more short markers. The main headroom is per-marker packing time (25–45 s each).

## 5. Tried and not kept

| Idea | Result |
|---|---|
| Many single-threaded seeds | −1.32 pts |
| Clusters up to k = 5 | No gain over k = 3 |
| Longer time budget | No gain |
| Galloping search in parallel with the clusters | Competes for CPU and loses sets |
| Row-based builder run alongside the main solver | Only won 5/100 files after the core optimisations |
| Periodic clusters | On par with the main solver |
| Mixed-type row pairs | 3–8% less dense than same-type rows |
| Random-forest parameter predictor | Not reliable enough to use |

## 6. Lessons

- **Benchmark fairly.** Pin cores and compare paired per-file results. spyrrow uses every core by default, so overlapping runs mislead.
- **Tune on one split and report on another.**
- **Use sensitive metrics to screen ideas.** Cluster length in mm per set reveals changes that set counts hide.
- **Run proxies under production conditions.** A 4-thread proxy overstated a gain that vanished at 12 threads.
