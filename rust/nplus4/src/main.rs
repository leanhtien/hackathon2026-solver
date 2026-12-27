//! nplus: nhận một sơ đồ (có thể chồng lấn) trên tấm có khổ CỐ ĐỊNH, dùng bộ
//! tách chồng lấn của sparrow (GLS) để gỡ hết chồng lấn mà KHÔNG nới khổ.
//! Dùng để thử nhét thêm 1 bộ vào sơ đồ n bộ đã có.
mod blf;
use std::{env, fs, time::Duration};

use jagua_rs::io::import::Importer;
use jagua_rs::probs::spp::entities::{SPProblem, SPSolution};
use jagua_rs::probs::spp::io::ext_repr::{ExtSPInstance, ExtSPSolution};
use jagua_rs::probs::spp::io::{export, import_instance, import_solution};
use rand::SeedableRng;
use rand::rngs::Xoshiro256PlusPlus;
use rand_distr::{Distribution, Normal};
use serde::Deserialize;
use sparrow::EPOCH;
use sparrow::config::DEFAULT_SPARROW_CONFIG;
use sparrow::optimizer::explore::disrupt_solution;
use sparrow::optimizer::separator::Separator;
use sparrow::util::listener::DummySolListener;
use sparrow::util::terminator::{BasicTerminator, Terminator};

#[derive(Deserialize)]
struct Input {
    instance: ExtSPInstance,
    #[serde(default)]
    solution: Option<ExtSPSolution>,
    /// Nếu có: dựng bố cục ban đầu bằng bộ xếp trái-dưới trên lưới bit
    #[serde(default)]
    blf: Option<blf::BlfCfg>,
    time_limit: f64,
    seed: u64,
    n_workers: usize,
    /// Nếu có: chế độ CO DẦN. Lời giải đầu vào phải hợp lệ (không chồng lấn);
    /// co khổ từng bước `shrink_step` (tỉ lệ) cho tới khi <= target_width.
    #[serde(default)]
    target_width: Option<f32>,
    #[serde(default)]
    shrink_step: Option<f32>,
    #[serde(default)]
    iter_limit: Option<usize>,
    #[serde(default)]
    strike_limit: Option<usize>,
    /// "center" (mặc định của sparrow) hoặc "random": vị trí cắt khi co khổ
    #[serde(default)]
    split: Option<String>,
}

fn main() -> anyhow::Result<()> {
    let path = env::args().nth(1).expect("usage: nplus input.json");
    let inp: Input = serde_json::from_str(&fs::read_to_string(&path)?)?;
    let cfg = DEFAULT_SPARROW_CONFIG;
    // giống production (spyrrow): tắt đơn giản hóa đa giác và lấp khe lõm
    // NPLUS_SIMPL: đơn giản hóa đa giác (chỉ nới ra ngoài, tỉ lệ diện tích tối đa) để va chạm nhanh hơn;
    // NPLUS_NCC="a,b": lấp khe lõm hẹp. Mặc định tắt cả hai như production.
    let simpl: Option<f32> = std::env::var("NPLUS_SIMPL").ok().and_then(|v| v.parse().ok());
    let ncc: Option<(f32, f32)> = std::env::var("NPLUS_NCC").ok().and_then(|v| {
        let p: Vec<f32> = v.split(',').filter_map(|x| x.trim().parse().ok()).collect();
        if p.len() == 2 { Some((p[0], p[1])) } else { None }
    });
    let importer = Importer::new(cfg.cde_config, simpl, ncc);
    let instance = import_instance(&importer, &inp.instance)?;
    let t_blf = std::time::Instant::now();
    let (ext_sol, blf_width) = match (&inp.solution, &inp.blf) {
        (Some(s), _) => (s.clone(), None),
        (None, Some(cfg)) => {
            let (pl, used) = match blf::build(cfg) {
                Some(r) => r,
                None => {
                    println!("{}", serde_json::json!({"success": false, "error": "blf_failed"}));
                    return Ok(());
                }
            };
            let placed: Vec<_> = pl.iter().map(|(it, a, tx, ty)| serde_json::json!({
                "item_id": it, "transformation": {"rotation": a, "translation": [tx, ty]}})).collect();
            let v = serde_json::json!({"strip_width": used + 1.0,
                "layout": {"container_id": 0, "placed_items": placed, "density": 0.0},
                "density": 0.0, "run_time_sec": 0});
            (serde_json::from_value::<ExtSPSolution>(v)?, Some(used))
        }
        _ => anyhow::bail!("need solution or blf"),
    };
    let blf_secs = t_blf.elapsed().as_secs_f64();
    eprintln!("blf_width={:?} blf_secs={:.2}", blf_width, blf_secs);
    let sol = import_solution(&instance, &ext_sol)?;
    let mut prob = SPProblem::new(instance.clone())?;
    prob.restore(&sol);

    let mut sep_cfg = cfg.expl_cfg.separator_config;
    sep_cfg.n_workers = inp.n_workers.max(1);
    sep_cfg.log_level = log::Level::Debug;
    if let Some(v) = inp.iter_limit { sep_cfg.iter_no_imprv_limit = v; }
    if let Some(v) = inp.strike_limit { sep_cfg.strike_limit = v; }
    // số mẫu mỗi lần dịch mảnh (mặc định sparrow 50/25/3): ít mẫu hơn thì mỗi vòng nhanh hơn
    let envu = |k: &str| std::env::var(k).ok().and_then(|v| v.parse::<usize>().ok());
    if let Some(v) = envu("NPLUS_NCS") { sep_cfg.sample_config.n_container_samples = v; }
    if let Some(v) = envu("NPLUS_NFS") { sep_cfg.sample_config.n_focussed_samples = v; }
    if let Some(v) = envu("NPLUS_NCD") { sep_cfg.sample_config.n_coord_descents = v; }
    let random_split = inp.split.as_deref() == Some("random");
    let mut rng = Xoshiro256PlusPlus::seed_from_u64(inp.seed);
    let mut sep = Separator::new(prob, Xoshiro256PlusPlus::seed_from_u64(inp.seed ^ 0x9E37), sep_cfg);
    let mut term = BasicTerminator::new();
    term.new_timeout(Duration::from_secs_f64(inp.time_limit));
    let mut listener = DummySolListener;

    eprintln!("initial_loss={} n_items={} width={}", sep.ct.get_total_loss(), sep.prob.layout().placed_items().len(), sep.prob.strip_width());
    if let Some(target) = inp.target_width {
        return shrink_mode(sep, &mut term, &mut listener, &mut rng, target, inp.shrink_step.unwrap_or(0.003), &cfg, random_split, blf_width, blf_secs);
    }

    let mut pool: Vec<(SPSolution, f32)> = vec![];
    let mut best: Option<(SPSolution, f32)> = None;
    let mut attempts = 0usize;
    let mut success = false;
    let normal = Normal::new(0.0f32, cfg.expl_cfg.solution_pool_distribution_stddev).unwrap();
    while !term.kill() {
        let (s, ct) = sep.separate(&term, &mut listener);
        let loss = ct.get_total_loss();
        attempts += 1;
        if best.as_ref().map_or(true, |b| loss < b.1) {
            best = Some((s.clone(), loss));
        }
        if loss == 0.0 {
            success = true;
            break;
        }
        let idx = pool.partition_point(|(_, l)| *l < loss);
        pool.insert(idx, (s, loss));
        let sample = normal.sample(&mut rng).abs().min(0.999);
        let sel = (sample * pool.len() as f32) as usize;
        let chosen = pool[sel].0.clone();
        sep.rollback(&chosen, None);
        disrupt_solution(&mut sep, &cfg.expl_cfg);
    }
    let (bsol, bloss) = best.expect("no separation attempt ran");
    let ext = export(&bsol, *EPOCH);
    let out = serde_json::json!({
        "success": success,
        "loss": bloss,
        "attempts": attempts,
        "solution": ext,
    });
    println!("{}", serde_json::to_string(&out)?);
    Ok(())
}

fn shrink_mode(
    mut sep: Separator,
    term: &mut BasicTerminator,
    listener: &mut DummySolListener,
    rng: &mut Xoshiro256PlusPlus,
    target: f32,
    step: f32,
    cfg: &sparrow::config::SparrowConfig,
    random_split: bool,
    blf_width: Option<f64>,
    blf_secs: f64,
) -> anyhow::Result<()> {
    use rand::RngExt;
    let normal = Normal::new(0.0f32, cfg.expl_cfg.solution_pool_distribution_stddev).unwrap();
    let start_width = sep.prob.strip_width();
    let mut best_feasible: SPSolution = sep.prob.save();
    let mut best_width = start_width;
    let mut cur = start_width;
    let mut pool: Vec<(SPSolution, f32)> = vec![];
    let mut attempts = 0usize;
    let mut steps_ok = 0usize;
    // bước đầu: co một bước
    // bước co thích nghi: bắt đầu lớn (NPLUS_STEP0, mặc định 4*step), thất bại liên tiếp
    // `fail_lim` lần thì quay về lời giải hợp lệ tốt nhất và chia đôi bước (tối thiểu step)
    let step0: f32 = std::env::var("NPLUS_STEP0").ok().and_then(|v| v.parse().ok()).unwrap_or(step * 4.0);
    let fail_lim: usize = std::env::var("NPLUS_FAIL_LIM").ok().and_then(|v| v.parse().ok()).unwrap_or(4);
    let mut step_cur = step0.max(step);
    let mut fails = 0usize;
    let cmpr_mode = std::env::var("NPLUS_MODE").map(|v| v == "cmpr").unwrap_or(false);
    let cmpr_min: f32 = std::env::var("NPLUS_CMPR_MIN").ok().and_then(|v| v.parse().ok()).unwrap_or(0.0001);
    let time_total: f32 = std::env::var("NPLUS_TIME").ok().and_then(|v| v.parse().ok()).unwrap_or(30.0);
    let t_start = std::time::Instant::now();
    let mut trace: Vec<(f32, f32)> = vec![];
    let next = |w: f32, st: f32| -> f32 { (w * (1.0 - st)).max(target) };
    // bố cục xuất phát (từ bộ xếp trái-dưới) có thể còn chồng nhẹ theo thước đo của sparrow:
    // gỡ ở chiều rộng xuất phát trước; chưa gỡ được thì nới 0,3% rồi thử lại
    if sep.ct.get_total_loss() > 0.0 {
        let mut ok = false;
        while !term.kill() {
            let (s, ct) = sep.separate(term, listener);
            attempts += 1;
            if ct.get_total_loss() == 0.0 {
                best_feasible = s.clone();
                best_width = cur;
                ok = true;
                break;
            }
            let nw = cur * 1.003;
            sep.change_strip_width(nw, None)?;
            cur = nw;
        }
        eprintln!("start_fix ok={} width={}", ok, cur);
        if !ok {
            best_width = f32::MAX;
        }
    }
    if cur > target && best_width < f32::MAX {
        let nw = next(cur, step_cur);
        let sp = if random_split { Some(rng.random_range(0.05f32..0.95) * cur) } else { None };
        sep.change_strip_width(nw, sp)?;
        cur = nw;
    }
    while !term.kill() {
        let (s, ct) = sep.separate(term, listener);
        let loss = ct.get_total_loss();
        attempts += 1;
        if loss == 0.0 {
            steps_ok += 1;
            if cur < best_width {
                best_width = cur;
                best_feasible = s.clone();
                trace.push((t_start.elapsed().as_secs_f32(), cur));
            }
            if cur <= target {
                break;
            }
            let nw = next(cur, step_cur);
            let sp = if random_split { Some(rng.random_range(0.05f32..0.95) * cur) } else { None };
            sep.change_strip_width(nw, sp)?;
            cur = nw;
            pool.clear();
            fails = 0;
        } else if cmpr_mode {
            // kiểu pha nén của sparrow: quay về lời giải hợp lệ tốt nhất, cắt ngẫu nhiên mới,
            // bước co giảm dần theo thời gian từ step_cur xuống cmpr_min
            let r = (t_start.elapsed().as_secs_f32() / time_total).min(1.0);
            let st = step_cur + r * (cmpr_min - step_cur);
            sep.change_strip_width(best_width, None)?;
            sep.rollback(&best_feasible, None);
            let nw = next(best_width, st);
            let sp = Some(rng.random_range(0.0f32..1.0) * best_width);
            sep.change_strip_width(nw, sp)?;
            cur = nw;
        } else if step_cur > step * 1.01 && { fails += 1; fails >= fail_lim } {
            // bước quá lớn: quay về lời giải hợp lệ tốt nhất, co nhỏ hơn
            step_cur = (step_cur * 0.5).max(step);
            fails = 0;
            pool.clear();
            sep.change_strip_width(best_width, None)?;
            sep.rollback(&best_feasible, None);
            let nw = next(best_width, step_cur);
            let sp = if random_split { Some(rng.random_range(0.05f32..0.95) * best_width) } else { None };
            sep.change_strip_width(nw, sp)?;
            cur = nw;
        } else {
            let idx = pool.partition_point(|(_, l)| *l < loss);
            pool.insert(idx, (s, loss));
            let sample = normal.sample(rng).abs().min(0.999);
            let sel = (sample * pool.len() as f32) as usize;
            let chosen = pool[sel].0.clone();
            sep.rollback(&chosen, None);
            disrupt_solution(&mut sep, &cfg.expl_cfg);
        }
    }
    let success = best_width <= target;
    let ext = export(&best_feasible, *EPOCH);
    let out = serde_json::json!({
        "success": success,
        "start_width": start_width,
        "best_width": best_width,
        "trace": trace,
        "attempts": attempts,
        "steps_ok": steps_ok,
        "blf_width": blf_width,
        "blf_secs": blf_secs,
        "solution": ext,
    });
    println!("{}", serde_json::to_string(&out)?);
    Ok(())
}
