"""Bộ kiểm thử tự động (pytest) bao phủ toàn bộ 9 kịch bản chức năng, chống nhiễu & bảo mật cho Prototype."""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.database import init_db
from backend.main import app


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_station.db"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    init_db(db_file, force_reset=True)
    yield


client = TestClient(app)


def test_01_auth_two_directions_and_noise_filters():
    # Hướng 1: Thẻ SV hợp lệ -> đo thời gian phản hồi (< 1000ms)
    t0 = time.perf_counter()
    res = client.post("/api/auth/login", json={"identifier": "20241001", "method": "CARD"})
    latency_ms = (time.perf_counter() - t0) * 1000
    assert res.status_code == 200
    assert res.json()["student"]["mssv"] == "20241001"
    assert latency_ms < 1000

    # Chống nhiễu: quẹt lặp < 2s bị debounce
    res_dup = client.post("/api/auth/login", json={"identifier": "20241001", "method": "CARD"})
    assert res_dup.status_code == 429
    assert res_dup.json()["detail"]["code"] == "DEBOUNCE_BLOCKED"

    # Chống nhiễu: thẻ lạ (không đúng định dạng MSSV/CARD)
    res_bad = client.post("/api/auth/login", json={"identifier": "BANK-9999", "method": "CARD"})
    assert res_bad.status_code == 400
    assert res_bad.json()["detail"]["code"] == "INVALID_FORMAT"

    # Hướng 2: OTP Email + khóa tạm sau 5 lần nhập sai
    otp_res = client.post("/api/auth/request-otp", json={"identifier": "20241002"})
    assert otp_res.status_code == 200
    otp = otp_res.json()["otp_preview_for_demo"]

    for _ in range(5):
        bad_otp = client.post(
            "/api/auth/login",
            json={"identifier": "20241002", "method": "OTP", "otp": "000000", "bypass_debounce": True},
        )
        assert bad_otp.status_code == 401

    locked = client.post(
        "/api/auth/login",
        json={"identifier": "20241002", "method": "OTP", "otp": otp, "bypass_debounce": True},
    )
    assert locked.status_code == 429
    assert locked.json()["detail"]["code"] == "AUTH_LOCKED_OUT"


def test_02_direction1_qr_payment_noise_idempotency_and_timeout():
    # Khởi tạo mượn QR -> tự động chọn ngăn pin cao nhất >70% (A01 = 100%)
    init_res = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241001", "payment_method": "QR", "slot_mode": "AUTO"},
    )
    assert init_res.status_code == 200
    order_id = init_res.json()["transaction"]["order_id"]
    assert init_res.json()["transaction"]["slot_id"] == "A01"

    # Nhiễu 1: Chuyển sai số tiền (3.000đ) -> từ chối, không mở ngăn
    wrong = client.post(
        "/api/borrow/payment-webhook",
        json={"order_id": order_id, "amount": 3000, "paid_status": "PAID"},
    )
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "INVALID_PAYMENT_AMOUNT"

    # Thanh toán đúng 5.000đ -> mở ngăn AWAITING_PICKUP
    paid = client.post(
        "/api/borrow/payment-webhook",
        json={"order_id": order_id, "amount": 5000, "paid_status": "PAID"},
    )
    assert paid.status_code == 200
    assert paid.json()["transaction"]["status"] == "AWAITING_PICKUP"

    # Nhiễu 2: Webhook gửi trùng (idempotency)
    dup = client.post(
        "/api/borrow/payment-webhook",
        json={"order_id": order_id, "amount": 5000, "paid_status": "PAID"},
    )
    assert dup.status_code == 200
    assert dup.json()["idempotent_ignored"] is True

    # Test QR timeout > 120s cho SV khác
    init2 = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241002", "payment_method": "QR", "slot_mode": "AUTO"},
    )
    order2 = init2.json()["transaction"]["order_id"]
    client.post("/api/simulator/advance-time", json={"seconds": 130})
    late = client.post(
        "/api/borrow/payment-webhook",
        json={"order_id": order2, "amount": 5000, "paid_status": "PAID"},
    )
    assert late.status_code == 400


def test_03_direction1_wallet_and_pickup_timeout_refund():
    ov0 = client.get("/api/overview").json()
    balance_before = next(s for s in ov0["students"] if s["mssv"] == "20241003")["wallet_balance"]
    init_res = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241003", "payment_method": "WALLET", "slot_mode": "AUTO"},
    )
    assert init_res.status_code == 200
    assert init_res.json()["transaction"]["status"] == "AWAITING_PICKUP"

    # Quá 30s không rút củ sạc -> tự động hủy, đóng khóa & hoàn 5.000đ vào ví
    adv = client.post("/api/simulator/advance-time", json={"seconds": 35})
    assert adv.status_code == 200
    assert adv.json()["checks"]["pickup_expired"] == 1

    ov = client.get("/api/overview").json()
    st = next(s for s in ov["students"] if s["mssv"] == "20241003")
    assert st["wallet_balance"] == balance_before  # đã hoàn đủ 5.000đ


def test_04_direction1_return_foreign_object_and_auto_charge():
    # Mượn bằng Ví SV & rút sạc
    init_res = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241001", "payment_method": "WALLET", "slot_mode": "AUTO"},
    )
    tx = init_res.json()["transaction"]
    client.post("/api/borrow/confirm-pickup", json={"order_id": tx["order_id"]})

    # Nhiễu 1: Trả nhưng chưa đóng cửa
    open_door = client.post(
        "/api/borrow/return",
        json={"mssv": "20241001", "slot_id": "A09", "powerbank_id": tx["powerbank_id"], "measured_soc": 60, "door_closed": False},
    )
    assert open_door.status_code == 400
    assert open_door.json()["detail"]["code"] == "DOOR_NOT_CLOSED"

    # Nhiễu 2: Đặt vật lạ sai powerbank_id
    foreign = client.post(
        "/api/borrow/return",
        json={"mssv": "20241001", "slot_id": "A09", "powerbank_id": "VAT-LA-123", "measured_soc": 60, "door_closed": True},
    )
    assert foreign.status_code == 400
    assert foreign.json()["detail"]["code"] == "FOREIGN_OBJECT_DETECTED"

    # Trả đúng ID với pin 55% (<90%) -> tự động kích hoạt CHARGING
    ok_ret = client.post(
        "/api/borrow/return",
        json={"mssv": "20241001", "slot_id": "A09", "powerbank_id": tx["powerbank_id"], "measured_soc": 55, "door_closed": True},
    )
    assert ok_ret.status_code == 200
    assert ok_ret.json()["auto_charging_triggered"] is True
    assert ok_ret.json()["slot"]["status"] == "CHARGING"

    # Tua nhanh 2 giờ -> pin tăng lên 100% và tự chuyển về READY
    client.post("/api/simulator/advance-time", json={"seconds": 7200})
    ov = client.get("/api/overview").json()
    slot_a09 = next(s for s in ov["slots"] if s["slot_id"] == "A09")
    assert slot_a09["soc"] == 100
    assert slot_a09["status"] == "READY"


def test_05_direction1_early_reminder_and_overdue_email_block():
    init_res = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241004", "payment_method": "WALLET", "slot_mode": "AUTO"},
    )
    tx = init_res.json()["transaction"]
    client.post("/api/borrow/confirm-pickup", json={"order_id": tx["order_id"]})

    # Tua 5h32 -> gửi đúng 1 email nhắc sớm
    r1 = client.post("/api/simulator/advance-time", json={"seconds": 19920}).json()
    assert r1["checks"]["early_reminders"] == 1

    # Tua thêm 35 phút (tổng >6h) -> OVERDUE, gửi đúng 1 email quá hạn & khóa mượn mới
    r2 = client.post("/api/simulator/advance-time", json={"seconds": 2100}).json()
    assert r2["checks"]["overdue_emails"] == 1

    # Tua thêm 1 giờ nữa -> không spam email lần 2
    r3 = client.post("/api/simulator/advance-time", json={"seconds": 3600}).json()
    assert r3["checks"]["overdue_emails"] == 0

    # Thử mượn lượt mới khi đang quá hạn -> bị chặn 403
    blocked = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241004", "payment_method": "WALLET", "slot_mode": "AUTO"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "STUDENT_BLOCKED"


def test_06_direction2_glass_locker_deposit_security_and_retrieve():
    # Mở ngăn tủ kính B01 với mã PIN 4 số
    start = client.post(
        "/api/locker/start",
        json={"mssv": "20241001", "pin": "2468", "preferred_slot_id": "B01"},
    )
    assert start.status_code == 200
    code = start.json()["session"]["session_code"]

    # Nhiễu: quên đóng kín cửa tủ -> báo lỗi DOOR_WARNING, chưa chốt khóa
    door_open = client.post(
        "/api/locker/confirm",
        json={"session_code": code, "device_connected": True, "door_closed": False},
    )
    assert door_open.status_code == 400
    assert door_open.json()["detail"]["code"] == "LOCKER_DOOR_OPEN"

    # Đóng kín cửa & xác nhận thiết bị đang sạc -> CHARGING_IN_LOCKER
    ok_dep = client.post(
        "/api/locker/confirm",
        json={"session_code": code, "device_connected": True, "door_closed": True},
    )
    assert ok_dep.status_code == 200
    assert ok_dep.json()["slot"]["status"] == "CHARGING_IN_LOCKER"

    # Bảo mật 1: Sinh viên khác cố mở ngăn B01 -> từ chối 403
    intruder = client.post(
        "/api/locker/retrieve",
        json={"slot_id": "B01", "mssv": "20241002", "pin": "2468"},
    )
    assert intruder.status_code == 403
    assert intruder.json()["detail"]["code"] == "WRONG_OWNER"

    # Bảo mật 2: Đúng SV nhưng sai PIN -> từ chối 403
    wrong_pin = client.post(
        "/api/locker/retrieve",
        json={"slot_id": "B01", "mssv": "20241001", "pin": "9999"},
    )
    assert wrong_pin.status_code == 403
    assert wrong_pin.json()["detail"]["code"] == "WRONG_PIN"

    # Đúng SV + đúng PIN -> mở tủ trả thiết bị & giải phóng ngăn về EMPTY
    ok_ret = client.post(
        "/api/locker/retrieve",
        json={"slot_id": "B01", "mssv": "20241001", "pin": "2468"},
    )
    assert ok_ret.status_code == 200
    assert ok_ret.json()["slot"]["status"] == "EMPTY"


def test_07_slot_under_70_percent_cannot_be_dispensed():
    # Chỉnh ngăn A01 xuống 65% (<70%) -> thử chọn thủ công phải bị từ chối
    client.post("/api/simulator/set-soc", json={"slot_id": "A01", "soc": 65})
    res = client.post(
        "/api/borrow/initiate",
        json={"mssv": "20241001", "payment_method": "WALLET", "slot_mode": "MANUAL", "preferred_slot_id": "A01"},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "SLOT_NOT_ELIGIBLE"


# --- T7: Nhiều sinh viên thao tác đồng thời không được cấp trùng một ngăn ---
MSSV_LIST = ["20241001", "20241002", "20241003", "20241004", "20241005"]
CONCURRENCY_ROUNDS = 30


def _run_concurrently(fn):
    """Cho 5 luồng gọi cùng lúc (dùng Barrier để xuất phát đồng thời), trả về kết quả/ lỗi của từng luồng."""
    import threading

    barrier = threading.Barrier(len(MSSV_LIST))
    results = [None] * len(MSSV_LIST)

    def worker(i, mssv):
        barrier.wait()
        try:
            results[i] = ("ok", fn(mssv))
        except Exception as exc:  # ghi lại cả lỗi để kiểm tra
            results[i] = ("err", exc)

    threads = [threading.Thread(target=worker, args=(i, m)) for i, m in enumerate(MSSV_LIST)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


def test_08_concurrent_borrow_never_assigns_same_slot():
    from backend import services

    for _ in range(CONCURRENCY_ROUNDS):
        init_db(config.DB_PATH, force_reset=True)
        res = _run_concurrently(lambda m: services.initiate_borrow(m, payment_method="WALLET"))
        errors = [r[1] for r in res if r[0] == "err"]
        assert not errors, f"Có lỗi khi mượn đồng thời: {errors}"
        slots = [r[1]["slot"]["slot_id"] for r in res]
        assert len(set(slots)) == len(slots), f"Cấp trùng ngăn Khu A: {slots}"


def test_09_concurrent_locker_never_assigns_same_slot():
    from backend import services

    for _ in range(CONCURRENCY_ROUNDS):
        init_db(config.DB_PATH, force_reset=True)
        res = _run_concurrently(lambda m: services.start_locker_deposit(m))
        errors = [r[1] for r in res if r[0] == "err"]
        assert not errors, f"Có lỗi khi gửi tủ kính đồng thời: {errors}"
        slots = [r[1]["slot"]["slot_id"] for r in res]
        assert len(set(slots)) == len(slots), f"Cấp trùng ngăn tủ kính Khu B: {slots}"


def test_10_locker_long_stay_reminder_sent_once():
    # Gửi máy vào tủ kính, tua quá 4 giờ -> gửi đúng 1 email nhắc nhận máy (không spam khi tua tiếp)
    start = client.post("/api/locker/start", json={"mssv": "20241001", "pin": "2468"}).json()
    client.post("/api/locker/confirm", json={"session_code": start["session"]["session_code"],
                                              "device_connected": True, "door_closed": True})

    def reminders():
        ov = client.get("/api/overview").json()
        return [e for e in ov["email_logs"] if "Nhắc nhận thiết bị" in e["subject"]]

    client.post("/api/simulator/advance-time", json={"seconds": 3 * 3600})
    assert len(reminders()) == 0          # mới 3 giờ: chưa nhắc
    client.post("/api/simulator/advance-time", json={"seconds": 3600 + 60})
    assert len(reminders()) == 1          # quá 4 giờ: nhắc 1 lần
    client.post("/api/simulator/advance-time", json={"seconds": 2 * 3600})
    assert len(reminders()) == 1          # không gửi lặp
