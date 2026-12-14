# KIỂM THỬ (VERIFICATION): TRUY VẾT YÊU CẦU → TEST → KẾT QUẢ

*Phục vụ mục 3.5 "Phát triển & Kiểm thử – verification" và bảng truy vết ở mục 3.1 của báo cáo cuối kỳ.*

- **Môi trường:** Python 3.13.12, FastAPI + SQLite, pytest 9.2.0. Mỗi test dùng một CSDL tạm riêng.
- **Lệnh chạy:** `.\.venv\Scripts\python.exe -m pytest -v` (trong thư mục `prototype/`)
- **Kết quả lần chạy gần nhất (14/12/2026):** **10/10 test PASSED**.
- **Số đo thời gian và tỉ lệ chặn nhiễu:** xem [do_luong_hieu_nang.md](do_luong_hieu_nang.md), sinh bởi `tools/measure_performance.py`.

> Khi chạy lại trên laptop demo, cập nhật ngày và kết quả ở trên cho đúng với lần chạy đó.

---

## 1. Bảng truy vết: Nhu cầu → Yêu cầu → Test

Cột **Nhu cầu** để trống, nhóm điền sau khi có danh sách nhu cầu người dùng từ phỏng vấn (báo cáo giữa kỳ, mục 2.2). Mỗi yêu cầu phải gắn với ít nhất một nhu cầu.

| Mã YC | Yêu cầu (đo lường được) | Loại | Nhu cầu | Kiểm chứng bằng | Kết quả |
|---|---|---|---|---|---|
| REQ-01 | Xác thực SV (thẻ SV / MSSV / OTP email) trước mọi giao dịch; phản hồi ≤ 1 s | Chức năng + phi chức năng | | test_01; đo thời gian | Đạt |
| REQ-02 | Từ chối 100% thẻ lạ, sai định dạng; bỏ qua quẹt lặp < 2 s; khóa tạm sau 5 lần sai | Chống nhiễu | | test_01; đo tỉ lệ chặn | Đạt |
| REQ-03 | Sau xác thực, hiển thị rõ 2 hướng (hoặc Trả sạc / Lấy máy nếu đang có phiên) | Chức năng (giao diện) | | Thủ công + thử nghiệm người dùng (3A/3B) | Chờ 16/12 |
| REQ-04 | Chỉ cấp củ sạc có pin > 70%, tự động chọn ngăn pin cao nhất | Chức năng | | test_02, test_07 | Đạt |
| REQ-05 | Thu 5.000đ (QR hoặc Ví SV) trước khi mở ngăn; xác nhận ≤ 3 s | Chức năng + phi chức năng | | test_02, test_03; đo thời gian | Đạt |
| REQ-06 | Không mở ngăn khi chuyển sai tiền, webhook trùng, hoặc quá 120 s chưa thanh toán | Chống gian lận | | test_02; đo tỉ lệ chặn | Đạt |
| REQ-07 | Quá 30 s không rút củ sạc → khóa lại ngăn, hoàn tiền | Chức năng | | test_03 | Đạt |
| REQ-08 | Ghi nhận trả đúng `powerbank_id` khi cửa đã đóng; phản hồi ≤ 2 s | Chức năng + phi chức năng | | test_04; đo thời gian | Đạt |
| REQ-09 | Từ chối 100% vật lạ (sai ID) và trả khi cửa chưa đóng | Chống gian lận | | test_04; đo tỉ lệ chặn | Đạt |
| REQ-10 | Pin trả về < 90% → tự sạc bù lên 100% rồi chuyển Sẵn sàng | Chức năng | | test_04 | Đạt |
| REQ-11 | Nhắc email lúc 5h30; quá 6 h gửi đúng 1 email quá hạn và khóa mượn mới | Chức năng | | test_05 | Đạt |
| REQ-12 | Cấp ngăn tủ kính trống gắn với MSSV (+ PIN 4 số); chỉ khóa khi cửa đã đóng; ≤ 2 s | Chức năng + phi chức năng | | test_06; đo thời gian | Đạt |
| REQ-13 | Chỉ mở đúng ngăn cho đúng chủ; từ chối 100% sai người / sai PIN | An toàn | | test_06; đo tỉ lệ chặn | Đạt |
| REQ-14 | Nhiều SV thao tác đồng thời không bao giờ bị cấp trùng một ngăn | An toàn | | test_08, test_09 | Đạt (sau 1 vòng sửa, xem mục 3) |
| REQ-15 | Gửi máy trong tủ kính quá 4 h → gửi 1 email nhắc nhận máy | Chức năng | | test_10 | Đạt |
| REQ-16 | Người dùng mới hoàn tất mỗi thao tác ≤ 45 s; ≥ 80% hài lòng | Phi chức năng (UX) | | Thử nghiệm người dùng (3A/3B) | Chờ 16/12 |
| REQ-17 | Hiển thị trạng thái 18 ngăn bằng màu; ghi log mọi ca nhiễu / lỗi | Chức năng (giao diện) | | Thủ công (ảnh chụp màn hình) | Chờ kiểm tra |

---

## 2. Chi tiết các test tự động (`tests/test_system.py`)

| # | Test | Mã YC | Kịch bản và tiêu chí đạt | Kết quả |
|---|---|---|---|---|
| 1 | `test_01_auth_two_directions_and_noise_filters` | REQ-01, 02 | Thẻ SV hợp lệ → 200; quẹt lặp < 2 s → 429; thẻ lạ `BANK-9999` → từ chối; OTP email; khóa tạm sau 5 lần sai | PASS |
| 2 | `test_02_direction1_qr_payment_noise_idempotency_and_timeout` | REQ-04, 05, 06 | Tự chọn ngăn pin cao nhất (A01 = 100%); chuyển 3.000đ → không mở; 5.000đ → mở; webhook lặp bị bỏ qua; quá 120 s → hủy đơn | PASS |
| 3 | `test_03_direction1_wallet_and_pickup_timeout_refund` | REQ-05, 07 | Ví SV trừ 5.000đ; quá 30 s không rút → khóa lại, số dư ví trở về như trước | PASS |
| 4 | `test_04_direction1_return_foreign_object_and_auto_charge` | REQ-08, 09, 10 | Cửa hở → từ chối; vật lạ → từ chối; trả đúng ID với 55% → CHARGING → tua 2 h → 100% READY | PASS |
| 5 | `test_05_direction1_early_reminder_and_overdue_email_block` | REQ-11 | Tua 5h32 → 1 email nhắc; tua > 6 h → 1 email quá hạn, không gửi lặp; mượn mới → 403 | PASS |
| 6 | `test_06_direction2_glass_locker_deposit_security_and_retrieve` | REQ-12, 13 | Tủ B01 + PIN 2468: cửa hở → cảnh báo; SV khác → 403; sai PIN → 403; đúng chủ → mở, ngăn về EMPTY | PASS |
| 7 | `test_07_slot_under_70_percent_cannot_be_dispensed` | REQ-04 | A01 chỉnh còn 65% → chọn thủ công bị từ chối `SLOT_NOT_ELIGIBLE` | PASS |
| 8 | `test_08_concurrent_borrow_never_assigns_same_slot` | REQ-14 | 5 SV mượn sạc cùng lúc, lặp 30 vòng → 5 ngăn Khu A khác nhau | PASS |
| 9 | `test_09_concurrent_locker_never_assigns_same_slot` | REQ-14 | 5 SV gửi tủ kính cùng lúc, lặp 30 vòng → 5 ngăn Khu B khác nhau | PASS |
| 10 | `test_10_locker_long_stay_reminder_sent_once` | REQ-15 | Gửi máy, tua 3 h → chưa nhắc; > 4 h → đúng 1 email; tua tiếp → không gửi lặp | PASS |

---

## 3. Vòng lặp DO – CHECK – REVISE

### Vòng 1: cấp trùng ngăn khi nhiều người thao tác đồng thời (REQ-14), ngày 14/12/2026

| Bước | Nội dung |
|---|---|
| **DO** | Viết thêm test_08 và test_09: 5 luồng cùng gọi "mượn sạc" / "gửi tủ kính" tại cùng một thời điểm (dùng Barrier), lặp 30 vòng. |
| **CHECK** | **Không đạt.** 2 test thất bại: cả 5 SV cùng được cấp ngăn B01; ở Khu A cũng bị cấp trùng (vd. A01, A01, A02, A02). Bằng chứng: [evidence/T7_truoc_khi_sua.txt](evidence/T7_truoc_khi_sua.txt). Nguyên nhân: hàm cấp phát đọc "ngăn trống" rồi mới ghi "đã cấp" trong hai bước tách rời; hai yêu cầu đến cùng lúc đều đọc thấy cùng một ngăn trống. 7 test cũ chỉ thử từng người một nên không phát hiện được. |
| **REVISE** | Thêm `BEGIN IMMEDIATE` (khóa ghi độc quyền của SQLite) ở đầu `initiate_borrow` và `start_locker_deposit` trong `backend/services.py`, để bước "chọn ngăn + đánh dấu đã cấp" chạy trọn vẹn trước khi yêu cầu khác được vào. |
| **CHECK lại** | **Đạt.** Chạy lặp 5 lần × 2 test × 30 vòng × 5 SV: không có lần cấp trùng nào. Bằng chứng: [evidence/T7_sau_khi_sua.txt](evidence/T7_sau_khi_sua.txt). Toàn bộ 10 test vẫn đạt. |

### Vòng 2: thử nghiệm người dùng ngày 16/12 (REQ-16)

*Điền sau ngày 16/12 từ trang tổng hợp phiếu 3B: vấn đề quan sát được ở ca 1 → đã sửa gì giữa 2 ca → kết quả đo lại ở ca 2.*

---

## 4. Các sửa đổi khác ngày 14/12/2026 (chuẩn bị demo)

| Vấn đề | Sửa |
|---|---|
| Tài khoản mẫu 20241005 có ví 0đ, 20241003 chỉ có 5.000đ → người thử nghiệm dùng các tài khoản này không mượn được bằng Ví SV | Nạp 50.000đ cho cả 5 tài khoản mẫu (`backend/database.py`) |
| Email mẫu có dạng `...@sis.hust.edu.vn`, có thể trùng email người thật khi bật SMTP | Đổi sang `sv2024100x@example.com` (tên miền dành riêng cho thử nghiệm, không gửi thật); thêm `DEMO_EMAIL_TO` để chuyển mọi email tới hộp thư của nhóm khi demo |
| File `.env` không được đọc (không có code nạp), nên cấu hình SMTP trong README không có tác dụng | Thêm hàm nạp `.env` trong `backend/config.py` |
| Hạn trả trong email hiển thị theo giờ UTC (chậm 7 tiếng) | Hiển thị theo giờ Việt Nam (UTC+7) |

---

## 5. Hạn chế còn lại

- Thời gian đo là thời gian xử lý của backend trên máy phát triển, chưa gồm mạng và trình duyệt. Thời gian thao tác thực tế của người dùng được đo riêng trong thử nghiệm người dùng (REQ-16).
- Phần cứng (khóa điện từ, đầu đọc thẻ, cảm biến cửa, đo SoC) đang được mô phỏng bằng Bảng giả lập; khi làm thật cần kiểm thử lại với tín hiệu nhiễu thực tế.
