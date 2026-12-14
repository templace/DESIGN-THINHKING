# Trạm Hỗ Trợ Sạc Đa Năng Tự Động Tại Trường Đại Học (Prototype 2 Hướng)

Hệ thống phần mềm + mô phỏng 18 ngăn phục vụ sinh viên tại thư viện và khu tự học, tích hợp đồng thời **2 hướng sử dụng**:
- **Hướng 1 — Mượn củ sạc dự phòng mang đi (Khu A: `A01`–`A10`):** Pin 20.000 mAh, chỉ cấp phát `> 70%`, thanh toán QR `5.000đ` (`timeout 120s`) hoặc Ví SV, đếm ngược rút sạc `30s`, trả sạc chống vật lạ & tự động sạc bù `< 90% -> 100%`, nhắc email sớm (`5h30`) và cảnh báo quá hạn (`> 6h`).
- **Hướng 2 — Sạc thiết bị tại chỗ trong tủ kính có khóa (Khu B: `B01`–`B08`):** Gửi điện thoại/máy tính bảng vào ngăn tủ kính trống có sẵn dây sạc, khóa bảo vệ theo thẻ SV + mã PIN 4 số (tùy chọn), kiểm tra đóng kín cửa, chỉ mở lại đúng ngăn cho chủ sở hữu.

## Cấu trúc thư mục

```text
prototype/
├── backend/
│   ├── config.py        # Tham số kỹ thuật (70%, 90%, 120s, 30s, 6h, SMTP)
│   ├── database.py      # SQLite schema & dữ liệu mẫu 18 ngăn (10 Khu A + 8 Khu B)
│   ├── services.py      # Nghiệp vụ 2 hướng, chống nhiễu, bảo mật & mô phỏng
│   └── main.py          # FastAPI REST API + phục vụ Frontend
├── frontend/
│   ├── index.html       # Kiosk UI + Sơ đồ 18 ngăn + Bảng Giả lập + Admin
│   ├── styles.css
│   └── app.js
├── tests/
│   └── test_system.py   # 10 test tự động (pytest), gồm test thao tác đồng thời
├── tools/
│   └── measure_performance.py  # Đo thời gian phản hồi & tỉ lệ chặn nhiễu → docs/do_luong_hieu_nang.md
├── docs/
│   ├── architecture_and_flowcharts.md
│   ├── test_results.md        # Truy vết yêu cầu → test, DO–CHECK–REVISE
│   ├── do_luong_hieu_nang.md  # Số đo tự động
│   └── evidence/              # Log bằng chứng kiểm thử
├── .env.example
└── requirements.txt
```

## Hướng dẫn cài đặt & chạy Demo

```powershell
git clone https://github.com/templace/DESIGN-THINHKING.git
cd DESIGN-THINHKING
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload
```

Sau khi chạy, mở trình duyệt truy cập: **http://127.0.0.1:8000**

- **Tài khoản sinh viên mẫu:** `20241001` đến `20241005` (hoặc thẻ `CARD-20241001` .. `CARD-20241005`), mỗi ví có sẵn 50.000đ. Nút **↻ Reset dữ liệu mẫu** đưa mọi thứ về trạng thái ban đầu.
- **Chạy kiểm thử tự động:**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Đo thời gian phản hồi & tỉ lệ chặn nhiễu** (ghi kết quả vào `docs/do_luong_hieu_nang.md`):
  ```powershell
  .\.venv\Scripts\python.exe tools\measure_performance.py --runs 20
  ```
- **Gửi email thật khi demo (tùy chọn):** sao chép `.env.example` thành `.env`, điền `SMTP_USER`, `SMTP_PASSWORD` (Gmail **App Password**, không phải mật khẩu Gmail) và `DEMO_EMAIL_TO` (hộp thư sẽ nhận mọi email demo). File `.env` đã nằm trong `.gitignore`, **không đưa lên GitHub**. Nếu không cấu hình, toàn bộ nội dung email vẫn hiển thị trong tab **Admin Dashboard → Nhật ký Email**. Email mẫu `@example.com` không bao giờ được gửi thật.

## Nhóm thực hiện (5 thành viên)

*(Cập nhật: số nhóm, tên nhóm, họ tên và phần việc của từng thành viên.)*
