# Ghi chú kỹ thuật

Tài liệu này tóm tắt thiết kế, các thí nghiệm chính và bài học rút ra. Mục đích là để người đọc hiểu vì sao hệ thống được thiết kế như hiện tại. Mọi con số đều đo trên máy chủ Xeon 24 nhân, trừ khi ghi khác.

## 1. Bài toán

**Tấm cố định.** Cho tấm 6000×1500 mm và một bộ rập: nhiều loại đa giác hoặc hình tròn, mỗi loại có số lượng.
- Mục tiêu: xếp nhiều bộ hoàn chỉnh nhất.
- Ràng buộc: mảnh được xoay tự do, cách nhau ≥ 1 mm, được chạm mép tấm.
- Giới hạn 120 giây mỗi file.
- Chỉ số: tỷ lệ dùng vải = n × diện tích bộ / diện tích tấm.

**Kế hoạch cắt.** Cho khổ vải W, đơn hàng nhiều cỡ và rập từng cỡ.
- Mục tiêu: chọn các sơ đồ (mỗi sơ đồ gồm vài bộ thuộc một hoặc nhiều cỡ) và số lớp trải cho mỗi sơ đồ.
- Ràng buộc: tổng số sản phẩm cắt ra bằng đúng số đặt của từng cỡ. Mảnh chỉ xoay 0° hoặc 180°, được chạm nhau (sai số 0,01 mm).
- Chỉ số: hiệu suất = diện tích chi tiết của cả đơn / (W × tổng chiều dài vải).

## 2. Lõi hình học

Lõi là **sparrow** (KU Leuven, MIT), gọi qua gói Python **spyrrow**. sparrow giải bài *strip packing*:
- Cho chiều cao W cố định, xếp hết các mảnh sao cho dải ngắn nhất.
- Cơ chế: cho phép chồng lấn tạm thời rồi tách dần bằng tìm kiếm cục bộ có dẫn hướng.

Trong các thư viện mã nguồn mở đã khảo sát, đây là lõi chặt nhất cho đa giác lõm.

Bài tấm cố định là bài ngược: chiều dài cố định, tối đa số bộ. Vì vậy cần một lớp tìm kiếm bên ngoài. Bài kế hoạch cắt lại dùng đúng dạng strip packing cho từng sơ đồ.

## 3. Thiết kế chế độ tấm cố định

### 3.1 Cụm + quy hoạch động

Xếp thẳng n bộ (hàng trăm mảnh) trên cả tấm hội tụ kém trong 100 giây. Thay vào đó:
- spyrrow xếp **cụm** 1, 2, 3 bộ. Mỗi cụm chạy trong một tiến trình riêng, cho chiều rộng `w_k`.
- Quy hoạch động ghép cụm dọc tấm: `D[n] = min_k D[n−k] + khe + w_k`. Lấy n lớn nhất với `D[n] ≤ L`.

Đây là cải tiến lớn nhất. So với chạy sparrow trên cả tấm, cùng 50 file và cùng 108 giây:

| Cấu hình | Số bộ | Tỷ lệ dùng vải | Chênh (KTC 95%) |
|---|---|---|---|
| sparrow trên cả tấm, tìm n | 844 | 75,40% | — |
| Cụm + quy hoạch động | 912 | 81,01% | +5,61 [+4,79; +6,40] |
| + nén n+1, nối cụm áp sát, chia đều luồng | 920 | 81,76% | +0,75 cộng dồn |

### 3.2 Nối cụm áp sát (`joint.py`)

Quy hoạch động ghép cụm theo hộp bao, nên giữa hai cụm thường còn khe dư. Bước này đẩy các cụm kề nhau sát lại trên đa giác thật, đủ chỗ cho thêm mảnh. Lợi ích: +0,64 điểm trên 50 file.

### 3.3 Nén n+1 (`solver_nplus.py`, `rust/nplus4`)

Sau khi có n bộ hợp lệ, phần còn lại của ngân sách dùng để thử thêm một bộ:
1. Giữ nguyên bố cục n bộ.
2. Đặt các mảnh của bộ thứ n+1 bằng bộ xếp **trái-dưới trên lưới bit**. Lưới chỉ dùng để lọc ứng viên; vị trí cuối được kiểm tra trên đa giác thật.
3. Bố cục lúc này dài hơn tấm một chút. Bộ tách chồng lấn của sparrow **co** dần chiều dài về L, với bước co thích nghi.
4. Lọt thì nhận n+1, không lọt thì giữ n.

### 3.4 Hạn chế thời gian và độ bền

- spyrrow đôi khi chạy quá ngân sách của chính nó (đã gặp một lần treo trên 56 phút). Mọi lần gọi đều nằm trong **tiến trình con có hạn chót cứng**. Quá giờ thì bị dừng, kết quả tốt nhất trước đó vẫn giữ.
- **Lưới an toàn:** một bộ giải tham lam chạy vài giây. Kết quả cuối không bao giờ kém hơn mức này.
- **Bộ kiểm thử ngoài phân phối** (`gen_ood_tests.py`): chỉ hình tròn, mảnh lõm sâu hình sao, 256 đỉnh, tỷ lệ cạnh cực đoan, mảnh gần bằng cả tấm, ca không giải được… Bộ này đã phát hiện và giúp sửa một lỗi crash thật trước khi triển khai.
- Khe dùng thực tế là 1,05 mm. spyrrow tính bằng số thực đơn (float32); một lần trả về khe 0,9995 mm với yêu cầu 1,00 mm.

### 3.5 Tối ưu lõi sparrow/spyrrow

| Thay đổi | Cách đo | Kết quả |
|---|---|---|
| Đơn giản hóa đa giác `SPY_SIMPL_TOL=0,001` (chỉ phình ra nên luôn hợp lệ) | Đo cặp 50 file | +0,54 điểm, KTC [+0,13; +0,98], hơn 8 file kém 1 |
| Giảm số cực kiểm tra va chạm (`SPY_POLES`, bản vá `rust/spyrrow_patch`) | Đo cặp 50 file | +0,30 điểm (920 → 923 bộ), cụm 2 bộ ngắn hơn ~1,5% |
| Bộ tách: hoán đổi thay vì nạp lại, tính tổn thất song song (`rust/sparrow_sep_patch`) | 30 giây, một file | 3.740 → 4.432 vòng tách |
| Dựng lại với LTO + `target-cpu=native` | Cùng số đánh giá | Kết quả trùng khít, nhanh hơn 12–14% |
| Hai seed cho mỗi kích thước cụm, mỗi lần giải 4 luồng | 50 file + 50 file ngoài mẫu | +2 bộ mỗi 50 file, không kém đi |

### 3.6 Kết quả cấu hình hiện tại

| Tập đo (108 giây, 24 nhân) | Tỷ lệ dùng vải | Sai | Lâu nhất |
|---|---|---|---|
| 100 file (0, 10, …, 990) | 83,28% | 0 | 105,8 s |
| 100 file (5, 15, …, 995) | 82,72% | 0 | 106 s |
| **Gộp 200 file** | **≈ 83,0%** | **0** | |

## 4. Thiết kế chế độ kế hoạch cắt (`final_plan.py`)

Bài toán có hai tầng phụ thuộc nhau. Muốn chọn phối cỡ thì cần biết chiều dài sơ đồ. Muốn biết chiều dài thì phải giác. Hệ thống lặp giữa hai tầng:

1. **Hiệu chỉnh:** giác 1..N bộ của cỡ giữa để có đường hiệu suất theo số bộ, eff(n). Dùng để ước lượng chiều dài sơ đồ chưa giác.
2. **Ứng viên:**
   - Mọi tổ hợp n bộ trong cửa sổ tối đa 3 cỡ liền kề, với n ≤ 10.
   - Thường có vài nghìn sơ đồ ứng viên.
   - Loại sơ đồ dài hơn bàn cắt.
3. **Quy hoạch nguyên** (HiGHS):
   - Biến: số lớp `y_m` (nguyên) và biến dùng sơ đồ `z_m` (nhị phân).
   - Ràng buộc: `Σ_m bộ_{m,s} · y_m = đặt_s` cho mọi cỡ s.
   - Mục tiêu: `Σ L_m y_m + phạt · Σ z_m` (phạt nhỏ để tránh sơ đồ vụn).
4. **Giác thật** các sơ đồ được chọn mà chưa giác, chạy song song. Thay ước lượng bằng chiều dài thật, giải lại. Lặp tới khi kế hoạch chỉ gồm sơ đồ đã giác.
5. **Nén kỹ:** dồn thời gian còn lại cho các sơ đồ có `L × số lớp` lớn nhất, rồi giải quy hoạch nguyên lần cuối.
6. **Kiểm tra** bằng shapely, độc lập với lõi xếp:
   - trong khổ, chỉ 0°/180°, đủ chi tiết
   - không có cặp mảnh chồng sâu quá 0,01 mm

Kết quả trên 11 mã hàng của bộ dữ liệu chung kết công khai (15 phút mỗi mã): hiệu suất từ 84,79% đến 91,49%, **gộp 88,68%**. Cả 11 mã cắt đúng đơn và hợp lệ. Bảng chi tiết nằm trong README. Thử thêm trên ba đơn hàng 9–10 cỡ (986–4.030 sản phẩm): gộp 86,07%.

Nhận xét về kế hoạch cắt:
- Sơ đồ tốt nhất thường có 5–8 bộ trộn 2–3 cỡ liền kề. Sơ đồ một cỡ kém hơn 1–2 điểm, vì mảnh cỡ khác nhau lấp khe cho nhau tốt hơn.
- Đơn càng nhiều cỡ thì càng khó. Với 4 cỡ, sơ đồ chủ lực đạt 90–92%. Với 9–10 cỡ, mỗi cỡ có ít sản phẩm hơn nên phải dùng nhiều sơ đồ ngắn, hiệu suất còn khoảng 86%.
- Thời gian giác mỗi sơ đồ còn ngắn (25–45 giây). Đây là chỗ còn nhiều dư địa nhất.

## 5. Các hướng đã thử và không giữ lại

Mỗi hướng dưới đây đều được đo cặp với cấu hình đang chạy, rồi bỏ vì không mang lại lợi ích đủ rõ.

| Hướng | Kết quả |
|---|---|
| Nhiều seed song song khi mỗi lần giải chỉ còn 1 luồng | −1,32 điểm: chia nhỏ luồng làm mỗi lần giải hội tụ kém |
| Mở rộng cụm tới k = 5 bộ | Không hơn k = 3; cụm lớn hội tụ chậm |
| Tăng ngân sách 100 → 112 giây | Hòa; spyrrow có cơ chế tự dừng sớm |
| Nhánh tìm kiếm nhảy bậc (galloping) chạy song song với cụm | Tranh CPU, làm cụm mất bộ; đã tắt |
| Bộ dựng theo hàng (mảnh cùng loại ghép đối đỉnh, chồng hàng theo mật độ) chạy song song với bản chính | Sau các tối ưu lõi, chỉ hơn bản chính ở 5/100 file; bỏ để dồn CPU |
| Cụm tuần hoàn (ô lặp có biên nối vòng) | Ngang bản chính (−0,1% chiều dài/bộ) |
| Ghép cặp mảnh khác loại trong hàng | Luôn thưa hơn xếp hàng riêng từng loại 3–8% |
| Dự báo tỷ lệ dùng vải bằng Random Forest để chọn tham số | Mới ở mức thử khả thi, chưa đủ tin cậy để đưa vào luồng chính |
| Thêm góc thử (8, 12 góc) cho bộ xếp trái-dưới | Chậm hơn, không chặt hơn |

## 6. Bài học

1. **Đo phải công bằng.** spyrrow mặc định dùng mọi nhân cho mỗi lần giải. Vài kết luận ban đầu sai vì CPU quá tải. Từ đó mọi phép so sánh đều ghim nhân và so từng cặp file.
2. **Không chọn tham số trên tập báo cáo.** Tham số được dò trên một phần file, rồi kiểm lại trên phần chưa dùng.
3. **Số "trùng khít" cũng là thông tin.** Nhiều tham số phân pha của sparrow không ảnh hưởng kết quả. Điều đó cho thấy thời gian và tốc độ kiểm tra va chạm mới là đòn bẩy, nên tối ưu lõi (đơn giản hóa, số cực, LTO) đáng làm hơn chỉnh tham số.
4. **Thước đo nhạy giúp sàng nhanh.** So chiều dài cụm (mm/bộ) nhạy hơn nhiều so với đếm số bộ. Một thay đổi hòa về số bộ trên 12 file có thể hiện rõ +0,7% khi đo chiều dài.
5. **Proxy phải chạy đúng điều kiện thật.** Một proxy 4 luồng đánh giá quá cao một thay đổi; đo lại với 12 luồng thì lợi ích biến mất.

## 7. Hướng phát triển

- **Kế hoạch cắt:**
  - Thêm chế độ "mỗi bộ một chiều" và "tất cả một chiều".
  - Chỉnh tay và khóa mảnh rồi giác lại phần còn lại.
  - Xuất JSON và báo cáo đúng mẫu của xưởng.
  - Tăng thời gian nén cho sơ đồ chủ lực.
- **Đổi cỡ trên sơ đồ có sẵn:** dùng bố cục của một sơ đồ tốt làm điểm xuất phát cho tổ hợp cỡ gần nó, thay vì giác lại từ đầu.
- **Tấm cố định:** chọn kiểu hàng theo mặt tiếp giáp giữa hai loại mảnh khác nhau (hiện chỉ xét mật độ khi một loại tự chồng lên chính nó).
