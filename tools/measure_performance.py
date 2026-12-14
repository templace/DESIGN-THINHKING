"""Đo thời gian phản hồi và tỉ lệ chặn nhiễu của prototype, so với specification.

Chạy (trong thư mục prototype/):
    .\\.venv\\Scripts\\python.exe tools\\measure_performance.py            # mặc định 20 lần mỗi ca
    .\\.venv\\Scripts\\python.exe tools\\measure_performance.py --runs 50

Kết quả ghi vào docs/do_luong_hieu_nang.md (ghi đè lần đo trước) và in ra màn hình.
Số liệu là thời gian xử lý của backend đo trong cùng tiến trình (không gồm độ trễ mạng/trình duyệt).
Mỗi lần đo dùng CSDL tạm, đặt lại dữ liệu mẫu trước mỗi lượt để các lượt độc lập nhau.
Hãy chạy lại trên chính laptop dùng để demo và dùng kết quả của lần chạy đó cho báo cáo.
"""

import argparse
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["STATION_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "measure.db")
os.environ["DEMO_EMAIL_TO"] = ""      # không gửi email thật khi đo
os.environ["SMTP_USER"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend import config  # noqa: E402
from backend.database import init_db  # noqa: E402
from backend.main import app  # noqa: E402

config.SMTP_USER = ""
config.DEMO_EMAIL_TO = ""
client = TestClient(app)
MSSV = "20241001"


def reset():
    init_db(config.DB_PATH, force_reset=True)


def timed(fn):
    t0 = time.perf_counter()
    res = fn()
    return (time.perf_counter() - t0) * 1000, res


# ---------------------------------------------------------------- các ca đo thời gian
def case_auth():
    reset()
    ms, r = timed(lambda: client.post("/api/auth/login", json={"identifier": f"CARD-{MSSV}", "method": "CARD"}))
    assert r.status_code == 200, r.text
    return ms


def case_qr_payment_confirm():
    reset()
    r = client.post("/api/borrow/initiate", json={"mssv": MSSV, "payment_method": "QR"})
    oid = r.json()["transaction"]["order_id"]
    ms, r = timed(lambda: client.post("/api/borrow/payment-webhook", json={"order_id": oid, "amount": 5000, "paid_status": "PAID"}))
    assert r.status_code == 200, r.text
    return ms


def case_wallet_open_slot():
    reset()
    ms, r = timed(lambda: client.post("/api/borrow/initiate", json={"mssv": MSSV, "payment_method": "WALLET"}))
    assert r.status_code == 200, r.text
    return ms


def _borrow_and_pickup():
    r = client.post("/api/borrow/initiate", json={"mssv": MSSV, "payment_method": "WALLET"}).json()
    oid, slot, pb = r["transaction"]["order_id"], r["slot"]["slot_id"], r["transaction"]["powerbank_id"]
    client.post("/api/borrow/confirm-pickup", json={"order_id": oid})
    return slot, pb


def case_return():
    reset()
    slot, pb = _borrow_and_pickup()
    ms, r = timed(lambda: client.post("/api/borrow/return", json={
        "mssv": MSSV, "slot_id": slot, "powerbank_id": pb, "measured_soc": 55, "door_closed": True}))
    assert r.status_code == 200, r.text
    return ms


def case_locker_open():
    reset()
    ms, r = timed(lambda: client.post("/api/locker/start", json={"mssv": MSSV, "pin": "2468"}))
    assert r.status_code == 200, r.text
    return ms


def _deposit():
    r = client.post("/api/locker/start", json={"mssv": MSSV, "pin": "2468"}).json()
    code, slot = r["session"]["session_code"], r["slot"]["slot_id"]
    client.post("/api/locker/confirm", json={"session_code": code, "device_connected": True, "door_closed": True})
    return slot


def case_locker_retrieve():
    reset()
    slot = _deposit()
    ms, r = timed(lambda: client.post("/api/locker/retrieve", json={"slot_id": slot, "mssv": MSSV, "pin": "2468"}))
    assert r.status_code == 200, r.text
    return ms


# ---------------------------------------------------------------- các ca nhiễu (đếm số lần bị chặn đúng)
def noise_unknown_card():
    reset()
    return client.post("/api/auth/login", json={"identifier": "BANK-9999", "method": "CARD"}).status_code >= 400


def noise_wrong_amount():
    reset()
    oid = client.post("/api/borrow/initiate", json={"mssv": MSSV, "payment_method": "QR"}).json()["transaction"]["order_id"]
    client.post("/api/borrow/payment-webhook", json={"order_id": oid, "amount": 3000, "paid_status": "PAID"})
    ov = client.get("/api/overview").json()
    tx = next(t for t in ov["borrow_transactions"] if t["order_id"] == oid)
    return tx["status"] != "AWAITING_PICKUP" and tx["status"] != "ACTIVE"


def noise_foreign_object():
    reset()
    slot, _ = _borrow_and_pickup()
    r = client.post("/api/borrow/return", json={
        "mssv": MSSV, "slot_id": slot, "powerbank_id": "VAT-LA-123", "measured_soc": 50, "door_closed": True})
    return r.status_code >= 400


def noise_door_open_return():
    reset()
    slot, pb = _borrow_and_pickup()
    r = client.post("/api/borrow/return", json={
        "mssv": MSSV, "slot_id": slot, "powerbank_id": pb, "measured_soc": 50, "door_closed": False})
    return r.status_code >= 400


def noise_wrong_owner():
    reset()
    slot = _deposit()
    return client.post("/api/locker/retrieve", json={"slot_id": slot, "mssv": "20241002", "pin": "2468"}).status_code >= 400


def noise_wrong_pin():
    reset()
    slot = _deposit()
    return client.post("/api/locker/retrieve", json={"slot_id": slot, "mssv": MSSV, "pin": "1111"}).status_code >= 400


TIMING = [
    ("REQ-01", "Xác thực thẻ SV hợp lệ", case_auth, 1000),
    ("REQ-05", "Xác nhận thanh toán QR (webhook) → mở ngăn", case_qr_payment_confirm, 3000),
    ("REQ-05", "Thanh toán Ví SV → mở ngăn Khu A", case_wallet_open_slot, 3000),
    ("REQ-08", "Ghi nhận trả củ sạc đúng ID", case_return, 2000),
    ("REQ-12", "Cấp & mở ngăn tủ kính Khu B", case_locker_open, 2000),
    ("REQ-13", "Mở tủ kính cho đúng chủ (MSSV + PIN)", case_locker_retrieve, 2000),
]
NOISE = [
    ("REQ-02", "Thẻ lạ (BANK-9999) bị từ chối", noise_unknown_card),
    ("REQ-06", "Chuyển sai số tiền (3.000đ) không mở ngăn", noise_wrong_amount),
    ("REQ-09", "Trả vật lạ không đúng powerbank_id bị từ chối", noise_foreign_object),
    ("REQ-09", "Trả khi cửa chưa đóng bị từ chối", noise_door_open_return),
    ("REQ-13", "SV khác mở tủ kính bị từ chối", noise_wrong_owner),
    ("REQ-13", "Sai PIN bị từ chối", noise_wrong_pin),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=20)
    args = ap.parse_args()
    n = args.runs

    lines = [
        "# Kết quả đo hiệu năng & chống nhiễu (tự động)",
        "",
        f"- **Thời điểm đo:** {datetime.now():%d/%m/%Y %H:%M:%S}",
        f"- **Máy đo:** {platform.platform()} · Python {platform.python_version()} · CPU: {platform.processor() or 'không rõ'}",
        f"- **Số lần lặp mỗi ca:** {n}",
        "- **Cách đo:** gọi API trong cùng tiến trình (FastAPI TestClient), đặt lại dữ liệu mẫu trước mỗi lượt. "
        "Thời gian là xử lý của backend, chưa gồm độ trễ mạng và hiển thị trình duyệt.",
        "- **Lệnh chạy lại:** `.\\.venv\\Scripts\\python.exe tools\\measure_performance.py --runs " + str(n) + "`",
        "",
        "## 1. Thời gian phản hồi",
        "",
        "| Mã YC | Thao tác | Mục tiêu | Trung bình (ms) | Trung vị (ms) | Lớn nhất (ms) | Đạt? |",
        "|---|---|---|---|---|---|---|",
    ]
    for req, name, fn, target in TIMING:
        fn()  # chạy làm nóng 1 lần, không tính
        xs = [fn() for _ in range(n)]
        ok = max(xs) <= target
        lines.append(f"| {req} | {name} | ≤ {target} ms | {statistics.mean(xs):.1f} | {statistics.median(xs):.1f} | "
                     f"{max(xs):.1f} | {'Đạt' if ok else 'KHÔNG ĐẠT'} |")
        print(f"{name}: mean {statistics.mean(xs):.1f} ms, max {max(xs):.1f} ms")

    lines += ["", "## 2. Tỉ lệ chặn đúng các ca nhiễu / gian lận", "",
              "| Mã YC | Ca nhiễu | Mục tiêu | Số lần chặn đúng | Tỉ lệ | Đạt? |", "|---|---|---|---|---|---|"]
    for req, name, fn in NOISE:
        blocked = sum(1 for _ in range(n) if fn())
        rate = blocked / n
        lines.append(f"| {req} | {name} | 100% | {blocked}/{n} | {rate:.0%} | {'Đạt' if rate == 1 else 'KHÔNG ĐẠT'} |")
        print(f"{name}: {blocked}/{n}")

    lines += ["", "> Ghi chú: các yêu cầu về trải nghiệm người dùng (thời gian hoàn tất thao tác ≤ 45 giây, mức hài lòng ≥ 80%) "
              "không đo bằng script này mà đo khi thử nghiệm với người dùng thật (phiếu 3B, ngày 16/12).", ""]
    out = ROOT / "docs" / "do_luong_hieu_nang.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nĐã ghi {out}")


if __name__ == "__main__":
    main()
