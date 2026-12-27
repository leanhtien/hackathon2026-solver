//! Bộ xếp "trái-dưới trước" trên lưới bit.
//! Mỗi mảnh: thử mọi góc ứng viên, với mỗi góc tìm vị trí có x trái nhất (rồi y thấp
//! nhất) mà mặt nạ không đè lên ô đã chiếm; chọn góc có mép phải nhỏ nhất.
//! Vị trí trái nhất của một mặt nạ chỉ tăng dần khi lưới đầy thêm, nên mỗi mặt nạ
//! nhớ x bắt đầu quét lần trước (chính xác, không bỏ sót).
use serde::Deserialize;

#[derive(Deserialize, Clone)]
pub struct BlfItem {
    pub poly: Vec<[f64; 2]>,
    pub angles: Vec<f64>,
    /// item của instance mà biến thể này đại diện (mặc định = chỉ số của nó). Cho phép một
    /// loại mảnh có nhiều biến thể góc cố định, ví dụ A = θ và B = θ+180° xen kẽ theo mẫu lồng.
    #[serde(default)]
    pub id: Option<usize>,
}

#[derive(Deserialize, Clone)]
pub struct BlfCfg {
    pub items: Vec<BlfItem>,
    pub order: Vec<usize>,
    /// thêm các thứ tự khác để thử song song (lấy bố cục ngắn nhất)
    #[serde(default)]
    pub orders: Vec<Vec<usize>>,
    pub cell: f64,
    #[serde(default)]
    pub cells: Vec<f64>,
    /// tiêu chí chọn góc: 0 = mép phải nhỏ nhất, 1 = mép trái nhỏ nhất, 2 = tâm
    #[serde(default)]
    pub crit: u8,
    #[serde(default)]
    pub crits: Vec<u8>,
    /// các mảnh đã đặt sẵn (item, góc độ, tx, ty): tô vào lưới trước, giữ nguyên vị trí
    #[serde(default)]
    pub fixed: Vec<(usize, f64, f64, f64)>,
    pub infl: f64,
    pub height: f64,
    pub length: f64,
    /// vị trí dọc (ty, mm) định sẵn cho từng phần tử của `order` (null hoặc thiếu = tự do).
    /// Có ys thì chỉ tìm x trái nhất quanh hàng ô đó (±ywin ô): dựng cột theo mẫu lồng.
    #[serde(default)]
    pub ys: Vec<Option<f64>>,
    #[serde(default)]
    pub ywin: usize,
    /// Chế độ kiểm tra chính xác : lưới chỉ để lọc (mặt nạ có thể co vào khi infl < 0),
    /// mỗi vị trí qua lưới phải cách mọi mảnh đã đặt >= exact (mm) theo đa giác thật.
    #[serde(default)]
    pub exact: Option<f64>,
}

struct Mask {
    item: usize,
    angle: f64,
    w: usize,
    h: usize,
    runs: Vec<Vec<(u32, u32)>>,
    bx0: f64,
    by0: f64,
    maxx: f64, // mép phải thật của mảnh (hệ tọa độ mảnh đã xoay)
    poly: Vec<[f64; 2]>, // đa giác đã xoay (hệ tọa độ mảnh)
    bb: [f64; 4],
}

fn rotate(poly: &[[f64; 2]], deg: f64) -> Vec<[f64; 2]> {
    let (s, c) = deg.to_radians().sin_cos();
    poly.iter().map(|p| [c * p[0] - s * p[1], s * p[0] + c * p[1]]).collect()
}

fn inside(poly: &[[f64; 2]], x: f64, y: f64) -> bool {
    let mut ins = false;
    let n = poly.len();
    let mut j = n - 1;
    for i in 0..n {
        let (xi, yi) = (poly[i][0], poly[i][1]);
        let (xj, yj) = (poly[j][0], poly[j][1]);
        if (yi > y) != (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi {
            ins = !ins;
        }
        j = i;
    }
    ins
}

fn dist2_seg(px: f64, py: f64, a: [f64; 2], b: [f64; 2]) -> f64 {
    let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
    let l2 = dx * dx + dy * dy;
    let t = if l2 > 0.0 { (((px - a[0]) * dx + (py - a[1]) * dy) / l2).clamp(0.0, 1.0) } else { 0.0 };
    let (qx, qy) = (a[0] + t * dx - px, a[1] + t * dy - py);
    qx * qx + qy * qy
}

fn make_mask(item: usize, poly: &[[f64; 2]], angle: f64, cell: f64, infl: f64) -> Mask {
    let p = rotate(poly, angle);
    let (mut x0, mut y0, mut x1, mut y1) = (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
    for q in &p {
        x0 = x0.min(q[0]); y0 = y0.min(q[1]); x1 = x1.max(q[0]); y1 = y1.max(q[1]);
    }
    let ip = infl.max(0.0);
    let bx0 = x0 - ip;
    let by0 = y0 - ip;
    let w = ((((x1 + ip) - bx0) / cell).ceil() as usize).max(1);
    let h = ((((y1 + ip) - by0) / cell).ceil() as usize).max(1);
    let r2 = infl * infl;
    let n = p.len();
    let mut runs = Vec::with_capacity(w);
    for i in 0..w {
        let cx = bx0 + (i as f64 + 0.5) * cell;
        let mut col: Vec<(u32, u32)> = vec![];
        let mut start: Option<u32> = None;
        for j in 0..h {
            let cy = by0 + (j as f64 + 0.5) * cell;
            let occ = if infl >= 0.0 {
                inside(&p, cx, cy) || (0..n).any(|k| dist2_seg(cx, cy, p[k], p[(k + 1) % n]) <= r2)
            } else {
                inside(&p, cx, cy) && (0..n).all(|k| dist2_seg(cx, cy, p[k], p[(k + 1) % n]) > r2)
            };
            match (occ, start) {
                (true, None) => start = Some(j as u32),
                (false, Some(s)) => { col.push((s, j as u32 - 1)); start = None; }
                _ => {}
            }
        }
        if let Some(s) = start { col.push((s, h as u32 - 1)); }
        runs.push(col);
    }
    Mask { item, angle, w, h, runs, bx0, by0, maxx: x1, poly: p, bb: [x0, y0, x1, y1] }
}

fn seg_seg_d2(a: [f64; 2], b: [f64; 2], c: [f64; 2], d: [f64; 2]) -> f64 {
    // giao nhau -> 0
    let o = |p: [f64; 2], q: [f64; 2], r: [f64; 2]| (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    let (d1, d2, d3, d4) = (o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b));
    if ((d1 > 0.0) != (d2 > 0.0)) && ((d3 > 0.0) != (d4 > 0.0)) { return 0.0; }
    dist2_seg(a[0], a[1], c, d).min(dist2_seg(b[0], b[1], c, d))
        .min(dist2_seg(c[0], c[1], a, b)).min(dist2_seg(d[0], d[1], a, b))
}

/// Các mảnh đã đặt (đa giác thật) chia theo dải x để tra nhanh.
struct Placed {
    polys: Vec<(Vec<[f64; 2]>, [f64; 4])>,
    buckets: Vec<Vec<usize>>,
    bw: f64,
}

impl Placed {
    fn new(length: f64) -> Self {
        let bw = 50.0;
        Placed { polys: vec![], buckets: vec![vec![]; (length / bw) as usize + 2], bw }
    }
    fn add(&mut self, poly: Vec<[f64; 2]>, bb: [f64; 4]) {
        let k = self.polys.len();
        let b0 = (bb[0] / self.bw).floor().max(0.0) as usize;
        let b1 = ((bb[2] / self.bw).floor().max(0.0) as usize).min(self.buckets.len() - 1);
        for b in b0.min(self.buckets.len() - 1)..=b1 { self.buckets[b].push(k); }
        self.polys.push((poly, bb));
    }
    /// đa giác m.poly dời (tx, ty) có cách mọi mảnh >= d không
    fn ok(&self, m: &Mask, tx: f64, ty: f64, d: f64, height: f64) -> bool {
        let bb = [m.bb[0] + tx, m.bb[1] + ty, m.bb[2] + tx, m.bb[3] + ty];
        let half = d / 2.0;
        if bb[1] < half - 1e-9 || bb[3] > height - half + 1e-9 || bb[0] < half - 1e-9 { return false; }
        let q: Vec<[f64; 2]> = m.poly.iter().map(|p| [p[0] + tx, p[1] + ty]).collect();
        let d2 = d * d;
        let b0 = ((bb[0] - d) / self.bw).floor().max(0.0) as usize;
        let b1 = (((bb[2] + d) / self.bw).floor().max(0.0) as usize).min(self.buckets.len() - 1);
        let mut seen: Vec<usize> = vec![];
        for b in b0.min(self.buckets.len() - 1)..=b1 {
            for &k in &self.buckets[b] {
                if seen.contains(&k) { continue; }
                seen.push(k);
                let (ref r, rb) = self.polys[k];
                if rb[0] > bb[2] + d || rb[2] < bb[0] - d || rb[1] > bb[3] + d || rb[3] < bb[1] - d { continue; }
                if inside(r, q[0][0], q[0][1]) || inside(&q, r[0][0], r[0][1]) { return false; }
                let (nq, nr) = (q.len(), r.len());
                for i in 0..nq {
                    let (a, b) = (q[i], q[(i + 1) % nq]);
                    let (ex0, ex1) = (a[0].min(b[0]) - d, a[0].max(b[0]) + d);
                    let (ey0, ey1) = (a[1].min(b[1]) - d, a[1].max(b[1]) + d);
                    if ex1 < rb[0] || ex0 > rb[2] || ey1 < rb[1] || ey0 > rb[3] { continue; }
                    for j in 0..nr {
                        let (c, e) = (r[j], r[(j + 1) % nr]);
                        if c[0].max(e[0]) < ex0 || c[0].min(e[0]) > ex1 || c[1].max(e[1]) < ey0 || c[1].min(e[1]) > ey1 { continue; }
                        if seg_seg_d2(a, b, c, e) < d2 { return false; }
                    }
                }
            }
        }
        true
    }
}

struct Grid {
    nx: usize,
    ny: usize,
    nw: usize,
    bits: Vec<u64>,
}

impl Grid {
    fn any(&self, x: usize, lo: usize, hi: usize) -> bool {
        // có bit nào trong [lo, hi] của cột x đã bật không
        let base = x * self.nw;
        let (wl, wh) = (lo / 64, hi / 64);
        for wi in wl..=wh {
            let mut m = u64::MAX;
            if wi == wl { m &= u64::MAX << (lo % 64); }
            if wi == wh { let b = hi % 64; m &= if b == 63 { u64::MAX } else { (1u64 << (b + 1)) - 1 }; }
            if self.bits[base + wi] & m != 0 { return true; }
        }
        false
    }
    fn set(&mut self, x: usize, lo: usize, hi: usize) {
        let base = x * self.nw;
        for y in lo..=hi { self.bits[base + y / 64] |= 1u64 << (y % 64); }
    }
    fn fits(&self, m: &Mask, x: usize, y: usize) -> bool {
        for (i, col) in m.runs.iter().enumerate() {
            for &(a, b) in col {
                if self.any(x + i, y + a as usize, y + b as usize) { return false; }
            }
        }
        true
    }
    fn place(&mut self, m: &Mask, x: usize, y: usize) {
        for (i, col) in m.runs.iter().enumerate() {
            for &(a, b) in col { self.set(x + i, y + a as usize, y + b as usize); }
        }
    }
}

/// Trả về (danh sách (item, góc độ, tx, ty), chiều dài dùng thật) hoặc None nếu hết chỗ.
fn build_one(cfg: &BlfCfg) -> Option<(Vec<(usize, f64, f64, f64)>, f64)> {
    let ny = (cfg.height / cfg.cell).floor() as usize;
    let nx = (cfg.length / cfg.cell).ceil() as usize;
    let nw = ny.div_ceil(64);
    let mut g = Grid { nx, ny, nw, bits: vec![0u64; nx * nw] };
    // mặt nạ theo item
    let masks: Vec<Vec<Mask>> = cfg.items.iter().enumerate()
        .map(|(k, it)| it.angles.iter().map(|&a| make_mask(k, &it.poly, a, cfg.cell, cfg.infl)).collect())
        .collect();
    let mut start_x: Vec<Vec<usize>> = masks.iter().map(|v| vec![0usize; v.len()]).collect();
    let mut out = Vec::with_capacity(cfg.order.len() + cfg.fixed.len());
    let mut used = 0.0f64;
    let mut placed = Placed::new(cfg.length + 1000.0);
    // mảnh cố định: phình thêm 1 ô cho chắc (vị trí không khớp lưới)
    for &(it, a, tx, ty) in &cfg.fixed {
        let m = make_mask(it, &cfg.items[it].poly, a, cfg.cell, if cfg.exact.is_some() { cfg.infl } else { cfg.infl + cfg.cell });
        if cfg.exact.is_some() {
            let q: Vec<[f64; 2]> = m.poly.iter().map(|p| [p[0] + tx, p[1] + ty]).collect();
            placed.add(q, [m.bb[0] + tx, m.bb[1] + ty, m.bb[2] + tx, m.bb[3] + ty]);
        }
        let fx = ((m.bx0 + tx) / cfg.cell).floor();
        let fy = ((m.by0 + ty) / cfg.cell).floor();
        for (i, col) in m.runs.iter().enumerate() {
            let x = fx as i64 + i as i64;
            if x < 0 || x as usize >= g.nx { continue; }
            for &(a0, b0) in col {
                let lo = (fy as i64 + a0 as i64).max(0);
                let hi = (fy as i64 + b0 as i64).min(g.ny as i64 - 1);
                if lo <= hi { g.set(x as usize, lo as usize, hi as usize); }
            }
        }
        used = used.max(tx + m.maxx);
        out.push((it, a, tx, ty));
    }
    for (oi, &it) in cfg.order.iter().enumerate() {
        let exact_ok = |m: &Mask, x: usize, y: usize| -> bool {
            match cfg.exact {
                None => true,
                Some(d) => placed.ok(m, x as f64 * cfg.cell - m.bx0, y as f64 * cfg.cell - m.by0, d, cfg.height),
            }
        };
        let mut best: Option<(usize, usize, usize, usize)> = None; // (right, y, mask_idx, x)
        let yfix = cfg.ys.get(oi).copied().flatten();
        for (mi, m) in masks[it].iter().enumerate() {
            if m.h > g.ny || m.w > g.nx { continue; }
            if let Some(ty) = yfix {
                // cột theo mẫu lồng: y cố định (± ywin ô), chỉ tìm x trái nhất
                let yc = ((ty + m.by0) / cfg.cell).round() as i64;
                let lo = (yc - cfg.ywin as i64).max(0) as usize;
                let hi = (yc + cfg.ywin as i64).min((g.ny - m.h) as i64);
                if (hi as i64) < lo as i64 { continue; }
                let mut x = start_x[it][mi];
                let mut found = None;
                'fx: while x + m.w <= g.nx {
                    // thứ tự y: gần yc trước
                    let mut ysr: Vec<usize> = (lo..=hi as usize).collect();
                    ysr.sort_by_key(|&y| (y as i64 - yc).abs());
                    for y in ysr {
                        if g.fits(m, x, y) && exact_ok(m, x, y) { found = Some((x, y)); break 'fx; }
                    }
                    x += 1;
                }
                if let Some((x, y)) = found {
                    let key = ((x + m.w) * 2, y, mi, x);
                    if best.map_or(true, |b| (key.0, key.1) < (b.0, b.1)) { best = Some(key); }
                }
                continue;
            }
            let mut found = None;
            let mut x = start_x[it][mi];
            // không cần quét x mà mép phải đã tệ hơn ứng viên tốt nhất
            let x_cap = match cfg.crit {
                0 => best.map_or(g.nx - m.w, |b| (b.0 / 2 + 1).saturating_sub(m.w).min(g.nx - m.w)),
                1 => best.map_or(g.nx - m.w, |b| (b.0 / 2 + 1).min(g.nx - m.w)),
                _ => best.map_or(g.nx - m.w, |b| ((b.0 + 2).saturating_sub(m.w) / 2).min(g.nx - m.w)),
            };
            'outer: while x <= x_cap {
                for y in 0..=(g.ny - m.h) {
                    if g.fits(m, x, y) && exact_ok(m, x, y) { found = Some((x, y)); break 'outer; }
                }
                x += 1;
            }
            match found {
                Some((x, y)) => {
                    start_x[it][mi] = x;
                    let kx = match cfg.crit { 1 => x * 2, 2 => x * 2 + m.w, _ => (x + m.w) * 2 };
                    let key = (kx, y, mi, x);
                    if best.map_or(true, |b| (key.0, key.1) < (b.0, b.1)) { best = Some(key); }
                }
                None => { start_x[it][mi] = x.min(g.nx); }
            }
        }
        let (_, y, mi, x) = best?;
        let m = &masks[it][mi];
        g.place(m, x, y);
        let tx = x as f64 * cfg.cell - m.bx0;
        let ty = y as f64 * cfg.cell - m.by0;
        if cfg.exact.is_some() {
            let q: Vec<[f64; 2]> = m.poly.iter().map(|p| [p[0] + tx, p[1] + ty]).collect();
            placed.add(q, [m.bb[0] + tx, m.bb[1] + ty, m.bb[2] + tx, m.bb[3] + ty]);
        }
        used = used.max(tx + m.maxx);
        out.push((cfg.items[m.item].id.unwrap_or(m.item), m.angle, tx, ty));
    }
    Some((out, used))
}

/// Thử mọi (thứ tự, cỡ ô) song song, trả về bố cục ngắn nhất.
pub fn build(cfg: &BlfCfg) -> Option<(Vec<(usize, f64, f64, f64)>, f64)> {
    let mut orders = vec![cfg.order.clone()];
    orders.extend(cfg.orders.iter().cloned());
    let mut cells = vec![cfg.cell];
    cells.extend(cfg.cells.iter().cloned());
    let mut crits = vec![cfg.crit];
    crits.extend(cfg.crits.iter().cloned());
    let mut variants = vec![];
    for &cr in &crits {
    for o in &orders {
        for &c in &cells {
            let mut v = cfg.clone();
            if o != &cfg.order { v.ys = vec![]; }
            v.order = o.clone();
            v.cell = c;
            v.infl = cfg.infl - cfg.cell / 2.0 + c / 2.0;
            v.orders = vec![];
            v.cells = vec![];
            v.crit = cr;
            v.crits = vec![];
            variants.push(v);
        }
    }
    }
    let results: Vec<_> = std::thread::scope(|sc| {
        let hs: Vec<_> = variants.iter().map(|v| sc.spawn(move || build_one(v))).collect();
        hs.into_iter().map(|h| h.join().ok().flatten()).collect()
    });
    let n = results.len();
    let best = results.into_iter().flatten().min_by(|a, b| a.1.partial_cmp(&b.1).unwrap());
    if let Some(b) = &best { eprintln!("blf variants={} best_used={:.1}", n, b.1); }
    best
}
