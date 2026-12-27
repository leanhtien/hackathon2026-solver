# Hackathon 2026 Solver — Giác sơ đồ rập 2D

> **English summary.** A 2D irregular nesting solver for garment patterns. It has two modes.
> (1) *Fixed sheet:* pack the maximum number of complete sets onto a 6000×1500 mm sheet.
> (2) *Cutting plan:* for a fabric width and a multi-size order, choose markers and layer counts that
> cut the exact order with the least fabric.
> The geometric core is sparrow/spyrrow (MIT), with a custom search layer on top. That layer covers
> cluster packing + dynamic programming, an n+1 insertion step in Rust, and integer programming for
> the cutting plan.
> On 200 sample files it averages **≈ 83.0 % fabric usage, 0 invalid layouts, ≤ 106 s per file**.
> See [NOTES.en.md](NOTES.en.md).

## Tổng quan

Phần mềm có hai chế độ, dùng chung một lõi hình học.

| Chế độ | Đầu vào | Mục tiêu | Giao diện |
|---|---|---|---|
| **Tấm cố định** | Tấm L×W (6000×1500 mm), một bộ rập gồm nhiều loại mảnh | Xếp được nhiều bộ hoàn chỉnh nhất. Xoay tự do, khe ≥ 1 mm | `/` |
| **Kế hoạch cắt** | Khổ vải W, đơn hàng nhiều cỡ, rập từng cỡ | Chọn sơ đồ và số lớp trải sao cho cắt **đúng** số lượng từng cỡ với ít vải nhất. Xoay 0°/180°, được chạm | `/final` |

Mọi kết quả đều qua bộ kiểm tra độc lập trước khi trả về.

## Kết quả

**Tấm cố định.** Máy chủ 24 nhân, ngân sách 108 giây mỗi file, cấu hình như bản đang chạy trên web.

| Tập đo | Tỷ lệ dùng vải | Lời giải sai | Lâu nhất |
|---|---|---|---|
| 100 file (0, 10, …, 990) | 83,28% | 0 | 105,8 s |
| 100 file khác (5, 15, …, 995) | 82,72% | 0 | 106 s |
| **Gộp 200 file** | **≈ 83,0%** | **0** | |

So với chạy thẳng sparrow trên cả tấm (cùng 50 file, cùng thời gian): **+6,4 điểm**, khoảng tin cậy 95% là [+5,6; +7,0].

**Kế hoạch cắt.** Ba đơn hàng thử nghiệm (9–10 cỡ, 986–4.030 sản phẩm), 15 phút mỗi đơn, chế độ hướng tự do:

| | Hiệu suất | Khớp đơn | Hợp lệ |
|---|---|---|---|
| Đơn 1 | 85,30% | ✓ | ✓ |
| Đơn 2 | 86,33% | ✓ | ✓ |
| Đơn 3 | 86,11% | ✓ | ✓ |
| **Gộp** | **86,07%** | | |

## Kiến trúc

### Tấm cố định (`run.py` → `run_with_spyrrow_parallel`)

```
                ┌─ Lưới an toàn: tham lam, vài giây (solver.py) ──────────────┐
file JSON ──────┼─ Cụm k = 1..3 bộ bằng spyrrow (2 seed mỗi k, song song)     ├─► chọn nhiều bộ nhất ─► kiểm tra ─► JSON
                │    └─ quy hoạch động ghép cụm dọc tấm, nối cụm áp sát       │
                └─ Nén thêm 1 bộ (nplus4, Rust): xếp trái-dưới + bộ tách ─────┘
```

1. **Cụm + quy hoạch động.**
   - spyrrow xếp chặt cụm 1, 2, 3 bộ, mỗi cụm chạy trong một tiến trình riêng.
   - Quy hoạch động `D[n] = min(D[n−k] + w_k)` ghép các cụm dọc tấm.
   - Cụm nhỏ hội tụ chặt hơn nhiều so với xếp hàng trăm mảnh cùng lúc. Đây là nguồn lợi chính.
2. **Nối cụm áp sát** (`joint.py`): đẩy các cụm kề nhau sát vào nhau trên đa giác thật.
3. **Nén n+1** (`solver_nplus.py`, `rust/nplus4`):
   - Giữ nguyên bố cục n bộ.
   - Đặt mảnh của bộ thứ n+1 bằng bộ xếp trái-dưới trên lưới bit.
   - Co tấm về L bằng bộ tách chồng lấn của sparrow.
4. **Hạn chót cứng:**
   - Mỗi lần gọi spyrrow chạy trong tiến trình con. Quá giờ thì bị dừng, kết quả cũ vẫn giữ.
   - Kết quả: không file nào vượt 120 giây.

### Kế hoạch cắt (`final_plan.py`)

1. **Hiệu chỉnh:** giác thử 1..N bộ của cỡ giữa, đo hiệu suất theo số bộ.
2. **Sinh sơ đồ ứng viên:** mọi tổ hợp bộ trong cửa sổ tối đa 3 cỡ liền kề. Chiều dài được ước lượng; bỏ sơ đồ vượt bàn cắt.
3. **Lặp:**
   - Quy hoạch nguyên (HiGHS qua `scipy.milp`) chọn sơ đồ và số lớp, ràng buộc *bằng đúng* số đặt từng cỡ.
   - Giác thật các sơ đồ được chọn, cập nhật chiều dài, rồi giải lại.
4. **Nén kỹ** các sơ đồ tốn nhiều vải nhất, giải quy hoạch nguyên lần cuối chỉ trên chiều dài đo thật.
5. **Kiểm tra bằng shapely:**
   - nằm trong khổ, chỉ 0°/180°
   - đủ chi tiết
   - không chồng sâu quá 0,01 mm

## Cấu trúc thư mục

| Đường dẫn | Vai trò |
|---|---|
| `api.py` | Máy chủ FastAPI: `/solve`, `/history`, `/export` (tấm cố định); `/final/start`, `/final/status/{id}` (kế hoạch cắt). Phục vụ giao diện. |
| `run.py` | Điểm vào dòng lệnh và bộ điều phối chế độ tấm cố định. |
| `solver_spyrrow.py` | Bọc spyrrow: cụm + quy hoạch động, tìm kiếm nhảy bậc, tiến trình con có hạn chót. |
| `solver_nplus.py`, `joint.py` | Nén n+1 và nối cụm áp sát. |
| `solver.py`, `solver_v4.py`, `hybrid.py` | Bộ giải dự phòng khi không có spyrrow. |
| `final_plan.py` | Bộ lập kế hoạch cắt (phối cỡ, số lớp, giác, kiểm tra). |
| `checker.py`, `postprocess.py` | Kiểm tra hợp lệ, cắt bỏ phần sai, tính chỉ số. |
| `geometry.py`, `nfp.py`, `io_utils.py`, `history_store.py` | Hình học, đọc/ghi, lịch sử chạy. |
| `frontend/` | `index.html` (tấm cố định, chạy một hoặc nhiều file), `final.html` (kế hoạch cắt). |
| `rust/nplus4/` | Bộ xếp trái-dưới trên lưới bit và bước co n+1 (Rust, dùng sparrow). |
| `rust/spyrrow_patch/`, `rust/sparrow_sep_patch/` | Bản vá hiệu năng cho spyrrow/sparrow. |
| `bench_pinned.py`, `bench_compare.py` | Đo hiệu năng công bằng: ghim nhân CPU, so từng cặp file. |
| `gen_ood_tests.py`, `batch_test_ood.py`, `ood_tests/` | Bộ kiểm thử ngoài phân phối: hình tròn, mảnh lõm sâu, 256 đỉnh, ca không giải được… |
| `deploy/` | Cài đặt lên máy chủ Linux không cần quyền root. |

## Cài đặt và chạy

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Tấm cố định, một file:

```bash
.venv/bin/python run.py input.json output.json --parallel --time-budget 100
```

Kế hoạch cắt, một đơn hàng (giây là tổng thời gian):

```bash
.venv/bin/python final_plan.py order.json out_dir 900
```

Máy chủ web:

```bash
.venv/bin/uvicorn api:app --port 8000
```

Mở `http://localhost:8000` (tấm cố định) hoặc `http://localhost:8000/final` (kế hoạch cắt).

### Cấu hình bản chạy thật

Đặt qua biến môi trường của dịch vụ:

| Biến | Giá trị | Ý nghĩa |
|---|---|---|
| `API_TIME_BUDGET` | 108 | Giây mỗi file (tấm cố định) |
| `SPY_CLUSTER_SEEDS` | 1,2 | Hai seed cho mỗi kích thước cụm, giữ cụm hẹp nhất |
| `SPY_CONCURRENT_SOLVES` | 6 | 6 lần giải song song × 4 luồng |
| `SPY_SIMPL_TOL` | 0.001 | Đơn giản hóa đa giác (chỉ phình ra, luôn an toàn) |
| `SPY_POLES` | 16,0,4,0.8,2,0.9 | Số cực kiểm tra va chạm (cần bản vá `rust/spyrrow_patch`) |
| `NPLUS_BIN`, `NPLUS_MODE` | bin/nplus4, cmpr | Bật bước nén n+1 |
| `RUN_JOINT` | 1 | Bật nối cụm áp sát |
| `RUN_GALLOP` | 0 | Tắt nhánh nhảy bậc để dồn CPU cho cụm |
| `FINAL_CONC`, `FINAL_WORKERS` | 3, 8 | Kế hoạch cắt: 3 lần giác song song × 8 luồng |

## Phương pháp đo

- **Mỗi cấu hình chạy trên nhân CPU riêng** (`taskset`), hai cấu hình chạy cùng lúc và so từng cặp file. spyrrow mặc định chiếm mọi nhân, nên chạy chồng nhiều file sẽ cho số sai lệch.
- **Tách tập dò và tập kiểm.** Tham số được chọn trên một phần file. Kết quả báo cáo đo trên file chưa từng dùng để dò.
- **Báo khoảng tin cậy 95%** bằng bootstrap ghép cặp theo file. Cải tiến nào có khoảng tin cậy chạm 0 thì được ghi là chưa chắc chắn.

Chi tiết các thí nghiệm, kể cả hướng không mang lại lợi ích, nằm trong [NOTES.md](NOTES.md).

## Triển khai

Xem [deploy/README.md](deploy/README.md):
- API chạy bằng `systemd --user` trên máy chủ Linux 24 nhân.
- Ra Internet qua đường hầm ngrok có tên miền cố định.
- Cùng một địa chỉ vừa phục vụ giao diện vừa là API.

## Giấy phép bên thứ ba

- [sparrow](https://github.com/JeroenGar/sparrow) và [jagua-rs](https://github.com/JeroenGar/jagua-rs) (MIT), [spyrrow](https://github.com/PaulDL-RS/spyrrow) (MIT): lõi xếp hình.
- FastAPI, NumPy, SciPy (HiGHS), Shapely: thư viện mã nguồn mở theo giấy phép của từng dự án.
