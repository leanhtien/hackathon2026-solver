# Triển khai lên máy chủ Linux (không cần sudo)

Mọi bước dưới đây đều không cần quyền root. `setup_server.sh` chạy hoàn toàn bằng user thường:
- venv nằm trong `$HOME`;
- ngrok tải về dạng file chạy sẵn (không qua `apt` hay trình quản lý gói);
- tự khởi động bằng `systemd --user`, hoặc bằng cron + watchdog nếu máy không hỗ trợ systemd.

Chuẩn bị một lần trước khi có SSH:

1. Đăng ký miễn phí tại https://ngrok.com (không cần mua tên miền).
2. Mở https://dashboard.ngrok.com và chép lại:
   - **Authtoken** (thanh bên trái → "Your Authtoken").
   - **Tên miền tĩnh miễn phí được cấp** (thanh bên trái → "Universal Gateway" → "Domains", có dạng `chu-ngau-nhien.ngrok-free.dev`).
     - Tên miền này cố định vĩnh viễn, không đổi khi khởi động lại.
     - Nhờ vậy địa chỉ công khai luôn ổn định. Tunnel miễn phí của Cloudflare thì đổi URL mỗi lần khởi động lại.

Khi đã SSH được vào server:

```
scp setup_server.sh youruser@SERVER_IP:~/
ssh youruser@SERVER_IP
NGROK_AUTHTOKEN=<dán token> NGROK_DOMAIN=<dán tên miền .ngrok-free.dev> bash ~/setup_server.sh
```

Cũng có thể `git clone` repo thẳng trên server thay cho `scp`. Đằng nào script cũng clone/pull `hackathon2026-solver` về `~/hackathon-solver`.

Script cài những gì:
- **Python:** venv + `pip install -r requirements.txt` (có `spyrrow`) trong `~/hackathon-solver/.venv`.
- **ngrok:** tải dạng file chạy sẵn vào `~/.local/bin`.
- **Tự khởi động và tự khởi động lại** cho cả API lẫn tunnel. Script tự chọn một trong hai cách:
  - **Nếu `systemctl --user` dùng được:**
    - Tạo hai user service `hackathon-api` và `hackathon-tunnel` với `Restart=always`.
    - Script thử chạy `loginctl enable-linger $(whoami)` để service vẫn sống sau khi đăng xuất hoặc khởi động lại máy.
    - Nếu lệnh đó bị chặn với tài khoản này, script in ra một dòng lệnh để gửi cho quản trị server. Mọi thứ khác vẫn chạy. Chỉ cần sau mỗi lần khởi động lại máy thì chạy lại `systemctl --user start hackathon-api hackathon-tunnel`, cho tới khi linger được bật.
  - **Nếu không:** dùng script `deploy/start_all.sh` + một dòng crontab của user.
    - Dòng crontab này chạy script mỗi phút để khởi động lại những gì đang tắt, và chạy một lần lúc khởi động máy.
    - Không cần systemd hay root.

**Địa chỉ công khai là `https://<tên-miền>.ngrok-free.dev`**, không phải IP thô của server. `api.py` tự phục vụ giao diện ở `/`, nên một link duy nhất vừa là trang người dùng mở, vừa là API trang đó gọi tới. Không cần host giao diện riêng.

Kiểm tra sau khi cài:
```
curl https://<tên-miền>.ngrok-free.dev/health
```
- Nếu dùng `systemd --user`: `systemctl --user status hackathon-api hackathon-tunnel`.
- Nếu dùng cron: `tail -f ~/hackathon-solver/deploy/logs/*.log`.

Cập nhật code sau này:
- **Cách systemd:**
  ```
  cd ~/hackathon-solver && git pull && .venv/bin/pip install -r requirements.txt -q && systemctl --user restart hackathon-api
  ```
- **Cách cron:** cron watchdog sẽ tự khởi động lại API trong vòng một phút.
  ```
  cd ~/hackathon-solver && git pull && .venv/bin/pip install -r requirements.txt -q && pkill -f "uvicorn api:app"
  ```

**Lưu ý:**
- Cờ ngrok (`--url=`) theo cú pháp agent v3 hiện tại (cuối 2026). Khi đăng nhập dashboard, đối chiếu lại với hướng dẫn "Connect your agent" phòng khi đã thay đổi.
- **Quan trọng:** khi cập nhật code, luôn khởi động lại `hackathon-api`. Các tiến trình con của spyrrow dùng chế độ "spawn", tức là nạp lại module từ đĩa. Nếu chỉ chép code mới vào mà không khởi động lại, tiến trình cha (code cũ) và tiến trình con (code mới) có thể lệch nhau.
