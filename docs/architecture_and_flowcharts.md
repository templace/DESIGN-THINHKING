# THIẾT KẾ SƠ ĐỒ KHỐI, ĐƯỜNG TÍN HIỆU, FLOWCHART & THAM SỐ HỆ THỐNG

*(Tài liệu phục vụ mục **Diagram design & Detail Block Design** — 4/20 điểm trong sheet `Evaluation`)*

## 1. Sơ đồ khối tổng thể & Đường tín hiệu

```mermaid
flowchart LR
    subgraph UI["Khối Giao diện Người dùng (Kiosk Web UI)"]
        A1["Xác thực 2 hướng\n(Thẻ SV/MSSV | OTP)"]
        A2["Chọn 2 Hướng\n(Mượn củ sạc | Tủ kính)"]
        A3["Sơ đồ 18 ngăn\n(Khu A + Khu B)"]
    end

    subgraph SIM["Khối Giả lập Phần cứng & Nhiễu"]
        S1["Tín hiệu cảm biến\n(Cửa, Vật lạ, SoC %)"]
        S2["Webhook Thanh toán\n& Tua nhanh đồng hồ"]
    end

    subgraph BE["Khối Xử lý Trung tâm (FastAPI Backend)"]
        B1["Bộ lọc nhiễu & Xác thực\n(Format, Debounce 2s, Lockout 5x)"]
        B2["Engine Hướng 1 (Khu A)\n(Thanh toán, Chọn ngăn >70%, Sạc bù <90%)"]
        B3["Engine Hướng 2 (Khu B)\n(Gán MSSV+PIN, Kiểm tra đóng cửa)"]
        B4["Tác vụ nền\n(Timeout 120s/30s, Quá hạn 6h)"]
    end

    subgraph DATA["Khối Lưu trữ & Thông báo"]
        D1[("SQLite DB\n(18 ngăn, giao dịch, logs)")]
        D2["Dịch vụ Email\n(SMTP / Email Log)"]
    end

    UI <-->|"HTTP JSON (REST API)"| BE
    SIM -->|"Tín hiệu mô phỏng & nhiễu"| BE
    BE <-->|"SQL Read/Write"| D1
    B4 -->|"Cảnh báo 5h30 / >6h"| D2
    B2 -->|"Biên nhận mượn/trả"| D2
```

---

## 2. Flowchart Thuật toán Xử lý 2 Hướng

```mermaid
flowchart TD
    Start(["Sinh viên đến trạm"]) --> Auth["Xác thực (Thẻ SV/MSSV hoặc OTP)"]
    Auth --> Valid{"Hợp lệ & không nhiễu\n(Format, Debounce, Lockout)?"}
    Valid -- "Không" --> Reject["Từ chối & Ghi System Log"] --> Start
    Valid -- "Có" --> Route{"Chọn Hướng sử dụng"}

    Route -- "Hướng 1: Mượn củ sạc (Khu A)" --> CheckBlock{"Bị khóa quá hạn?"}
    CheckBlock -- "Có" --> BlockMsg["Yêu cầu trả củ sạc quá hạn trước"]
    CheckBlock -- "Không" --> Pay["Chọn thanh toán\n(QR 5.000đ / Ví SV)"]
    Pay --> Paid{"Xác nhận đúng 5.000đ\ntrong 120s?"}
    Paid -- "Không" --> CancelPay["Hủy phiên, không mở ngăn"]
    Paid -- "Có" --> PickSlot["Lọc ngăn Khu A có SoC > 70%\n& Mở 01 ngăn (đếm ngược 30s)"]
    PickSlot --> Took{"Đã rút sạc\ntrong 30s?"}
    Took -- "Không" --> Refund["Đóng khóa & Hoàn tiền vào Ví"]
    Took -- "Có" --> Active1["Bắt đầu tính hạn 6h\n(Nhắc 5h30, Quá hạn >6h gửi Email)"]
    Active1 --> Ret1["Trả vào ngăn trống Khu A\n(Khớp powerbank_id + Cửa đóng)"]
    Ret1 --> ChargeCheck{"SoC < 90%?"}
    ChargeCheck -- "Có" --> Charging["Chuyển CHARGING -> 100% -> READY"]
    ChargeCheck -- "Không" --> Ready["Chuyển READY ngay"]

    Route -- "Hướng 2: Sạc tại chỗ Tủ kính (Khu B)" --> PickB["Chọn ngăn tủ kính trống\n& Đặt PIN 4 số (tùy chọn)"]
    PickB --> Deposit["Mở tủ -> Cắm thiết bị -> Đóng cửa"]
    Deposit --> DoorOk{"Cửa đóng kín &\ncó thiết bị?"}
    DoorOk -- "Không" --> WarnDoor["Cảnh báo DOOR_WARNING"]
    DoorOk -- "Có" --> Locked["Khóa an toàn (CHARGING_IN_LOCKER)\n(Nhắc email nếu gửi > 4h)"]
    Locked --> Retrieve["Quay lại xác thực MSSV + PIN"]
    Retrieve --> OwnerOk{"Đúng chủ sở hữu\n& đúng PIN?"}
    OwnerOk -- "Không" --> Deny["Chặn 403 & Ghi log bảo mật"]
    OwnerOk -- "Có" --> Release["Mở đúng ngăn & Giải phóng EMPTY"]
```

---

## 3. Giải thích các Tham số Kỹ thuật (Parameters)

| Tham số | Giá trị | Ý nghĩa đối với tính năng đề xuất |
|---|---|---|
| `BORROW_FEE_VND` | `5.000 VNĐ` | Mức phí cố định mỗi lượt mượn củ sạc Hướng 1; đối chiếu nghiêm ngặt khi nhận webhook ngân hàng để chống chuyển thiếu tiền. |
| `MIN_DISPENSE_SOC` | `> 70%` | Đảm bảo sinh viên luôn nhận được củ sạc đủ năng lượng sử dụng ngay, tránh phàn nàn về pin yếu. |
| `AUTO_CHARGE_THRESHOLD` | `< 90%` | Ngưỡng tự động kích hoạt sạc bù lên `100%` sau khi trả, tối ưu vòng đời pin (tránh sạc nhồi liên tục khi pin vẫn đầy `>= 90%`). |
| `PAYMENT_TIMEOUT_SECONDS` | `120 giây` | Giới hạn giữ chỗ ngăn Khu A khi chờ thanh toán QR; hết giờ tự giải phóng ngăn để người khác sử dụng. |
| `PICKUP_TIMEOUT_SECONDS` | `30 giây` | Giới hạn chờ rút củ sạc sau khi mở khóa; quá hạn tự đóng khóa và hoàn tiền vào Ví SV, tránh thất thoát. |
| `MAX_BORROW_HOURS` / `EARLY_REMINDER_HOURS` | `6.0h` / `5.5h` | Đảm bảo luân chuyển củ sạc trong ngày học tại thư viện; nhắc trước 30 phút và gửi email + tạm khóa mượn mới nếu quá `6h`. |
| `LOCKER_WARNING_HOURS` | `4.0h` | Nhắc sinh viên quay lại nhận thiết bị trong tủ kính Khu B, tránh để quên qua giờ đóng cửa thư viện. |
| `AUTH_DEBOUNCE_SECONDS` | `2.0 giây` | Lọc nhiễu tín hiệu quẹt thẻ / bấm nút lặp liên tiếp gây tạo nhiều phiên trùng. |
| `MAX_FAILED_AUTH_ATTEMPTS` | `5 lần` | Khóa tạm `60 giây` để chống dò mã OTP / thao tác bất thường. |
