# Kết quả đo hiệu năng & chống nhiễu (tự động)

- **Thời điểm đo:** 14/12/2026 21:00:39
- **Máy đo:** Windows-11-10.0.26300-SP0 · Python 3.13.12 · CPU: Intel64 Family 6 Model 186 Stepping 2, GenuineIntel
- **Số lần lặp mỗi ca:** 20
- **Cách đo:** gọi API trong cùng tiến trình (FastAPI TestClient), đặt lại dữ liệu mẫu trước mỗi lượt. Thời gian là xử lý của backend, chưa gồm độ trễ mạng và hiển thị trình duyệt.
- **Lệnh chạy lại:** `.\.venv\Scripts\python.exe tools\measure_performance.py --runs 20`

## 1. Thời gian phản hồi

| Mã YC | Thao tác | Mục tiêu | Trung bình (ms) | Trung vị (ms) | Lớn nhất (ms) | Đạt? |
|---|---|---|---|---|---|---|
| REQ-01 | Xác thực thẻ SV hợp lệ | ≤ 1000 ms | 36.5 | 28.2 | 77.5 | Đạt |
| REQ-05 | Xác nhận thanh toán QR (webhook) → mở ngăn | ≤ 3000 ms | 45.5 | 25.1 | 430.3 | Đạt |
| REQ-05 | Thanh toán Ví SV → mở ngăn Khu A | ≤ 3000 ms | 24.8 | 24.7 | 39.1 | Đạt |
| REQ-08 | Ghi nhận trả củ sạc đúng ID | ≤ 2000 ms | 20.5 | 18.9 | 54.1 | Đạt |
| REQ-12 | Cấp & mở ngăn tủ kính Khu B | ≤ 2000 ms | 20.5 | 18.3 | 46.4 | Đạt |
| REQ-13 | Mở tủ kính cho đúng chủ (MSSV + PIN) | ≤ 2000 ms | 20.1 | 18.1 | 54.3 | Đạt |

## 2. Tỉ lệ chặn đúng các ca nhiễu / gian lận

| Mã YC | Ca nhiễu | Mục tiêu | Số lần chặn đúng | Tỉ lệ | Đạt? |
|---|---|---|---|---|---|
| REQ-02 | Thẻ lạ (BANK-9999) bị từ chối | 100% | 20/20 | 100% | Đạt |
| REQ-06 | Chuyển sai số tiền (3.000đ) không mở ngăn | 100% | 20/20 | 100% | Đạt |
| REQ-09 | Trả vật lạ không đúng powerbank_id bị từ chối | 100% | 20/20 | 100% | Đạt |
| REQ-09 | Trả khi cửa chưa đóng bị từ chối | 100% | 20/20 | 100% | Đạt |
| REQ-13 | SV khác mở tủ kính bị từ chối | 100% | 20/20 | 100% | Đạt |
| REQ-13 | Sai PIN bị từ chối | 100% | 20/20 | 100% | Đạt |

> Ghi chú: các yêu cầu về trải nghiệm người dùng (thời gian hoàn tất thao tác ≤ 45 giây, mức hài lòng ≥ 80%) không đo bằng script này mà đo khi thử nghiệm với người dùng thật (phiếu 3B, ngày 16/12).
