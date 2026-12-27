# nplus4

Bước nén n+1 cho chế độ tấm cố định:
- giữ bố cục n bộ;
- đặt các mảnh của bộ thứ n+1 bằng bộ xếp trái-dưới trên lưới bit (`src/blf.rs`);
- co chiều dài về L bằng bộ tách chồng lấn của sparrow, với bước co thích nghi (`NPLUS_STEP0`, `NPLUS_FAIL_LIM`).

Python gọi bước này qua `solver_nplus.py`, đường dẫn file chạy đặt ở `NPLUS_BIN`.

## Dựng

```bash
git clone https://github.com/JeroenGar/sparrow ../sparrow
# trong ../sparrow/src/optimizer/explore.rs: đổi `fn disrupt_solution` thành `pub fn disrupt_solution`
# (tùy chọn) áp bản vá ../sparrow_sep_patch/separator_speedup.diff
CARGO_PROFILE_RELEASE_LTO=fat CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1 \
RUSTFLAGS="-C target-cpu=native" cargo build --release
```
