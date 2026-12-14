"""Cấu hình và các tham số kỹ thuật cốt lõi của hệ thống Trạm Sạc Đa Năng."""

import os
from datetime import timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Nạp biến từ file .env (KEY=VALUE) nếu có. Không ghi đè biến môi trường đã đặt sẵn."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")

# Múi giờ hiển thị cho người dùng (Việt Nam, UTC+7). CSDL vẫn lưu thời gian theo UTC.
LOCAL_TZ = timezone(timedelta(hours=7))
DB_PATH = Path(os.getenv("STATION_DB_PATH", str(BASE_DIR / "station.db")))

# --- Tham số nghiệp vụ Hướng 1 (Mượn củ sạc dự phòng - Khu A) ---
BORROW_FEE_VND = 5000          # Phí mượn mỗi lượt (VNĐ)
MIN_DISPENSE_SOC = 70          # Chỉ cấp phát pin có dung lượng > 70%
AUTO_CHARGE_THRESHOLD = 90     # Pin trả về < 90% tự động sạc bù lên 100%
MAX_BORROW_HOURS = 6.0         # Thời hạn mượn tối đa (giờ)
EARLY_REMINDER_HOURS = 5.5     # Nhắc sớm trước hạn 30 phút (5h30)
PAYMENT_TIMEOUT_SECONDS = 120  # Thời gian chờ xác nhận thanh toán QR (giây)
PICKUP_TIMEOUT_SECONDS = 30    # Thời gian chờ rút củ sạc sau khi mở ngăn (giây)

# --- Tham số nghiệp vụ Hướng 2 (Sạc tại chỗ trong tủ kính - Khu B) ---
LOCKER_WARNING_HOURS = 4.0     # Cảnh báo nếu gửi thiết bị trong tủ kính quá 4 giờ

# --- Tham số chống nhiễu Xác thực ---
AUTH_DEBOUNCE_SECONDS = 2.0    # Chống quẹt/nhập lặp liên tiếp (giây)
MAX_FAILED_AUTH_ATTEMPTS = 5   # Khóa tạm sau 5 lần nhập sai liên tiếp
AUTH_LOCKOUT_SECONDS = 60      # Thời gian khóa tạm (giây)

# --- Cấu hình SMTP gửi Email thật (tùy chọn qua biến môi trường) ---
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")  # để trống = dùng SMTP_USER làm người gửi
# Khi demo: chuyển MỌI email tới địa chỉ này (vd. email của thành viên nhóm) thay vì email trong CSDL mẫu.
DEMO_EMAIL_TO = os.getenv("DEMO_EMAIL_TO", "")
