# Bản vá tăng tốc bộ tách chồng lấn của sparrow

Áp lên mã nguồn sparrow (`git apply separator_speedup.diff`) trước khi dựng `nplus4`.

- **Hoán đổi thay vì nạp lại:**
  - Mỗi vòng, bản chính hoán đổi (`std::mem::swap`) với worker tốt nhất, thay vì nạp lại cả bố cục và nhân bản bộ theo dõi va chạm.
  - `SPARROW_SEP_RESTORE=1` trả về cách cũ.
- **Tính tổng tổn thất song song:** mỗi worker tự cộng phần của mình, thay vì luồng chính quét ma trận n² nhiều lần mỗi vòng.
- **Dừng sớm (`SPARROW_QUOTA`, mặc định tắt):** khi đủ tỷ lệ worker xong một lượt, các worker còn lại dừng.
- **Đo thời gian:** `SPARROW_PROF=1` in thời gian từng phần.

Kết quả: một file, 30 giây, số vòng tách tăng từ 3.740 lên 4.432; phần chọn worker giảm từ 7,1 s xuống gần 0.
