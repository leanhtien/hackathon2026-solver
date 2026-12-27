# spyrrow 0.10.0 + SPY_POLES

Bản vá nhỏ cho spyrrow 0.10.0 (github.com/PaulDL-RS/spyrrow, commit 32a8866): đọc biến môi trường `SPY_POLES` (6 số: `n1,f1,n2,f2,n3,f3`) để đặt `cde_config.item_surrogate_config.n_pole_limits` của sparrow — ít cực hơn thì kiểm tra va chạm nhanh hơn, bộ tách chạy được nhiều vòng hơn trong cùng thời gian.

Dựng (trên máy chủ):

```bash
git clone https://github.com/PaulDL-RS/spyrrow && cd spyrrow && git checkout 32a8866
git apply /path/to/rust/spyrrow_patch/spy_poles.patch
PYO3_PYTHON=/path/to/venv/bin/python cargo build --release --features pyo3/extension-module
mkdir -p spy_pol/spyrrow && cp <site-packages>/spyrrow/{__init__.py,__init__.pyi,py.typed} spy_pol/spyrrow/
cp target/release/libspyrrow.so spy_pol/spyrrow/spyrrow.cpython-314-x86_64-linux-gnu.so
```

Dùng: `PYTHONPATH=/path/spy_pol SPY_POLES=16,0,4,0.8,2,0.9`. Không đặt `SPY_POLES` thì giống hệt bản PyPI.
