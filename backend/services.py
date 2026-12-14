"""Xử lý nghiệp vụ lõi cho cả 2 hướng (Mượn củ sạc Khu A & Sạc tại chỗ tủ kính Khu B), chống nhiễu và mô phỏng."""

import re
import secrets
import smtplib
import sqlite3
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional

from . import config
from .database import get_connection, hash_pin


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def get_sim_now(conn: sqlite3.Connection) -> datetime:
    row = conn.execute(
        "SELECT value FROM system_state WHERE key = 'time_offset_seconds'"
    ).fetchone()
    offset = int(row["value"]) if row else 0
    return datetime.now(timezone.utc) + timedelta(seconds=offset)


def log_event(
    conn: sqlite3.Connection,
    event_type: str,
    severity: str,
    direction: str,
    message: str,
    mssv: Optional[str] = None,
    slot_id: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO system_logs (event_type, severity, direction, mssv, slot_id, message, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (event_type, severity, direction, mssv, slot_id, message, get_sim_now(conn).isoformat()),
    )


def send_email_notification(
    conn: sqlite3.Connection,
    mssv: str,
    recipient_email: str,
    subject: str,
    body: str,
) -> Dict[str, Any]:
    delivery_mode = "SIMULATED_LOG"
    if config.DEMO_EMAIL_TO:
        recipient_email = config.DEMO_EMAIL_TO
    # Không gửi SMTP tới tên miền thử nghiệm @example.com (chỉ ghi log để demo).
    if recipient_email.lower().endswith("@example.com"):
        pass
    elif config.SMTP_USER and config.SMTP_PASSWORD:
        try:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = config.SMTP_FROM or config.SMTP_USER
            msg["To"] = recipient_email
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=6) as server:
                server.starttls()
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
            delivery_mode = "SMTP_SENT"
        except Exception as exc:
            delivery_mode = f"SMTP_FALLBACK_LOG ({type(exc).__name__})"

    now_iso = get_sim_now(conn).isoformat()
    conn.execute(
        """
        INSERT INTO email_logs (recipient_email, mssv, subject, body, delivery_mode, sent_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (recipient_email, mssv, subject, body, delivery_mode, now_iso),
    )
    return {
        "recipient_email": recipient_email,
        "subject": subject,
        "delivery_mode": delivery_mode,
        "sent_at": now_iso,
    }


def _row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


# =========================================================================
# 1. XÁC THỰC NGƯỜI DÙNG (2 HƯỚNG + CHỐNG NHIỄU)
# =========================================================================

def request_otp(identifier: str) -> Dict[str, Any]:
    """Hướng 2 xác thực: Tạo mã OTP 6 số gửi về email sinh viên."""
    conn = get_connection()
    try:
        ident = identifier.strip()
        student = conn.execute(
            "SELECT * FROM students WHERE mssv = ? OR card_uid = ?", (ident, ident)
        ).fetchone()
        if not student:
            log_event(conn, "AUTH_INVALID_OTP_TARGET", "WARN", "AUTH", f"Yêu cầu OTP thất bại cho mã không tồn tại: {ident}")
            conn.commit()
            raise ServiceError("INVALID_STUDENT", "Không tìm thấy MSSV/thẻ sinh viên trong hệ thống.", 404)

        otp = f"{secrets.randbelow(900000) + 100000}"
        conn.execute("UPDATE students SET active_otp = ? WHERE mssv = ?", (otp, student["mssv"]))
        send_email_notification(
            conn,
            student["mssv"],
            student["email"],
            "[Trạm Sạc Tự Động] Mã OTP đăng nhập",
            f"Xin chào {student['full_name']} ({student['mssv']}),\nMã OTP xác thực của bạn là: {otp}.\nVui lòng không chia sẻ mã này.",
        )
        log_event(conn, "AUTH_OTP_SENT", "INFO", "AUTH", f"Đã gửi mã OTP đăng nhập cho {student['mssv']}.", mssv=student["mssv"])
        conn.commit()
        return {
            "mssv": student["mssv"],
            "email": student["email"],
            "otp_preview_for_demo": otp,
            "message": f"Đã gửi mã OTP tới {student['email']} (xem thêm trong Email Log).",
        }
    finally:
        conn.close()


def authenticate_user(
    identifier: str,
    method: str = "CARD",
    otp: Optional[str] = None,
    bypass_debounce: bool = False,
) -> Dict[str, Any]:
    """
    Xác thực người dùng:
    - method='CARD': Hướng 1 (quẹt thẻ SV / nhập MSSV trực tiếp tại trạm - dùng được khi ĐT hết pin).
    - method='OTP': Hướng 2 (đăng nhập bằng MSSV + mã OTP gửi qua email trường).
    Chống nhiễu: kiểm tra định dạng, chặn thẻ lạ, debounce 2s, khóa tạm sau 5 lần sai.
    """
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        ident = (identifier or "").strip()

        # Kiểm tra định dạng cơ bản để lọc thẻ lạ (vd: thẻ ngân hàng/thẻ gửi xe)
        valid_mssv = bool(re.fullmatch(r"\d{8}", ident))
        valid_card = bool(re.fullmatch(r"CARD-\d{8}", ident))
        if not (valid_mssv or valid_card):
            log_event(
                conn,
                "NOISE_INVALID_CARD_FORMAT",
                "WARN",
                "AUTH",
                f"Chặn thẻ lạ / sai định dạng MSSV: '{ident}'.",
            )
            conn.commit()
            raise ServiceError(
                "INVALID_FORMAT",
                "Thẻ không hợp lệ hoặc sai định dạng MSSV (yêu cầu 8 chữ số hoặc CARD-XXXXXXXX).",
                400,
            )

        student = conn.execute(
            "SELECT * FROM students WHERE mssv = ? OR card_uid = ?", (ident, ident)
        ).fetchone()
        if not student:
            log_event(conn, "NOISE_UNKNOWN_CARD", "WARN", "AUTH", f"Từ chối thẻ/MSSV không thuộc danh sách trường: '{ident}'.")
            conn.commit()
            raise ServiceError("UNKNOWN_STUDENT", "Thẻ sinh viên không tồn tại trong cơ sở dữ liệu trường.", 404)

        mssv = student["mssv"]

        # Kiểm tra khóa tạm do nhập sai liên tiếp
        lockout_until = _parse_iso(student["lockout_until"])
        if lockout_until and now < lockout_until:
            remain = int((lockout_until - now).total_seconds())
            log_event(conn, "AUTH_LOCKED_OUT", "WARN", "AUTH", f"Tài khoản {mssv} đang bị khóa tạm ({remain}s).", mssv=mssv)
            conn.commit()
            raise ServiceError(
                "AUTH_LOCKED_OUT",
                f"Tài khoản đang bị tạm khóa do nhập sai nhiều lần. Vui lòng thử lại sau {remain} giây.",
                429,
            )

        # Kiểm tra Debounce (chống quẹt lặp liên tiếp < 2s)
        last_auth = _parse_iso(student["last_auth_at"])
        if not bypass_debounce and last_auth is not None:
            elapsed = (now - last_auth).total_seconds()
            if 0 <= elapsed < config.AUTH_DEBOUNCE_SECONDS:
                log_event(
                    conn,
                    "NOISE_AUTH_DEBOUNCE",
                    "WARN",
                    "AUTH",
                    f"Phát hiện quẹt/bấm lặp trong {elapsed:.2f}s (< {config.AUTH_DEBOUNCE_SECONDS}s), bỏ qua tín hiệu nhiễu.",
                    mssv=mssv,
                )
                conn.commit()
                raise ServiceError(
                    "DEBOUNCE_BLOCKED",
                    f"Phát hiện quẹt/nhập lặp quá nhanh ({elapsed:.1f}s). Vui lòng chờ {config.AUTH_DEBOUNCE_SECONDS:.0f} giây.",
                    429,
                )

        # Kiểm tra OTP nếu chọn Hướng 2
        if method.upper() == "OTP":
            if not otp or otp.strip() != (student["active_otp"] or ""):
                failed = student["failed_attempts"] + 1
                lock_iso = None
                if failed >= config.MAX_FAILED_AUTH_ATTEMPTS:
                    lock_iso = (now + timedelta(seconds=config.AUTH_LOCKOUT_SECONDS)).isoformat()
                    log_event(
                        conn,
                        "AUTH_TEMP_LOCKED",
                        "ERROR",
                        "AUTH",
                        f"Khóa tạm {mssv} ({config.AUTH_LOCKOUT_SECONDS}s) do nhập sai OTP {failed} lần.",
                        mssv=mssv,
                    )
                else:
                    log_event(conn, "AUTH_WRONG_OTP", "WARN", "AUTH", f"Sai OTP ({failed}/{config.MAX_FAILED_AUTH_ATTEMPTS}) cho {mssv}.", mssv=mssv)
                conn.execute(
                    "UPDATE students SET failed_attempts = ?, lockout_until = ? WHERE mssv = ?",
                    (failed, lock_iso, mssv),
                )
                conn.commit()
                raise ServiceError(
                    "INVALID_OTP",
                    f"Mã OTP không chính xác (sai {failed}/{config.MAX_FAILED_AUTH_ATTEMPTS} lần).",
                    401,
                )

        # Xác thực thành công -> reset failed_attempts & cập nhật last_auth_at
        conn.execute(
            "UPDATE students SET failed_attempts = 0, lockout_until = NULL, last_auth_at = ?, active_otp = NULL WHERE mssv = ?",
            (now.isoformat(), mssv),
        )
        log_event(conn, "AUTH_SUCCESS", "INFO", "AUTH", f"Xác thực thành công {mssv} ({student['full_name']}) qua {method}.", mssv=mssv)
        conn.commit()

        # Tự động kiểm tra quá hạn trước khi trả trạng thái định tuyến
        run_background_checks()

        # Lấy lại thông tin phiên đang hoạt động của sinh viên (Hướng 1 & Hướng 2)
        student_fresh = _row_to_dict(conn.execute("SELECT * FROM students WHERE mssv = ?", (mssv,)).fetchone())
        active_borrow = _row_to_dict(
            conn.execute(
                """
                SELECT * FROM borrow_transactions
                WHERE mssv = ? AND status IN ('PENDING_PAYMENT', 'AWAITING_PICKUP', 'ACTIVE', 'OVERDUE')
                ORDER BY id DESC LIMIT 1
                """,
                (mssv,),
            ).fetchone()
        )
        active_locker = _row_to_dict(
            conn.execute(
                """
                SELECT * FROM locker_sessions
                WHERE mssv = ? AND status IN ('AWAITING_DEPOSIT', 'CHARGING_IN_LOCKER')
                ORDER BY id DESC LIMIT 1
                """,
                (mssv,),
            ).fetchone()
        )

        return {
            "student": {
                "mssv": student_fresh["mssv"],
                "card_uid": student_fresh["card_uid"],
                "full_name": student_fresh["full_name"],
                "email": student_fresh["email"],
                "wallet_balance": student_fresh["wallet_balance"],
                "is_blocked": bool(student_fresh["is_blocked"]),
            },
            "auth_method": method.upper(),
            "active_borrow": active_borrow,
            "active_locker": active_locker,
            "can_borrow_new": not bool(student_fresh["is_blocked"]) and active_borrow is None,
            "can_use_locker_new": active_locker is None,
        }
    finally:
        conn.close()


# =========================================================================
# 2. HƯỚNG 1: MƯỢN & TRẢ CỦ SẠC DỰ PHÒNG (KHU A)
# =========================================================================

def initiate_borrow(
    mssv: str,
    payment_method: str = "QR",
    slot_mode: str = "AUTO",
    preferred_slot_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Khởi tạo giao dịch mượn củ sạc (Kiểu 1: QR 5.000đ hoặc Kiểu 2: Ví SV; Chọn ngăn AUTO hoặc MANUAL)."""
    run_background_checks()
    conn = get_connection()
    try:
        # Khóa ghi độc quyền: "chọn ngăn + đánh dấu đã cấp" diễn ra trọn vẹn, không để 2 SV cùng nhận 1 ngăn
        # (lỗi phát hiện bởi test T7, xem docs/evidence/T7_truoc_khi_sua.txt).
        conn.execute("BEGIN IMMEDIATE")
        now = get_sim_now(conn)
        student = conn.execute("SELECT * FROM students WHERE mssv = ?", (mssv,)).fetchone()
        if not student:
            raise ServiceError("UNKNOWN_STUDENT", "Không tìm thấy sinh viên.", 404)
        if student["is_blocked"]:
            log_event(conn, "BORROW_BLOCKED_OVERDUE", "WARN", "DIRECTION_1", f"Chặn mượn mới do {mssv} đang có lượt quá hạn chưa trả.", mssv=mssv)
            conn.commit()
            raise ServiceError("STUDENT_BLOCKED", "Tài khoản đang bị tạm khóa quyền mượn do có củ sạc quá hạn chưa trả.", 403)

        existing = conn.execute(
            "SELECT * FROM borrow_transactions WHERE mssv = ? AND status IN ('PENDING_PAYMENT', 'AWAITING_PICKUP', 'ACTIVE', 'OVERDUE')",
            (mssv,),
        ).fetchone()
        if existing:
            raise ServiceError("ALREADY_BORROWING", f"Bạn đang có phiên mượn củ sạc ({existing['order_id']} - trạng thái {existing['status']}).", 409)

        # Lọc ngăn Khu A hợp lệ (status='READY' và SoC > 70%)
        if slot_mode.upper() == "MANUAL" and preferred_slot_id:
            slot = conn.execute(
                "SELECT * FROM slots WHERE slot_id = ? AND zone = 'A'", (preferred_slot_id,)
            ).fetchone()
            if not slot or slot["status"] != "READY" or (slot["soc"] or 0) <= config.MIN_DISPENSE_SOC:
                raise ServiceError(
                    "SLOT_NOT_ELIGIBLE",
                    f"Ngăn {preferred_slot_id} không đủ điều kiện cấp phát (cần trạng thái Sẵn sàng và pin > {config.MIN_DISPENSE_SOC}%).",
                    400,
                )
        else:
            slot = conn.execute(
                """
                SELECT * FROM slots
                WHERE zone = 'A' AND status = 'READY' AND soc > ?
                ORDER BY soc DESC, slot_id ASC
                LIMIT 1
                """,
                (config.MIN_DISPENSE_SOC,),
            ).fetchone()
            if not slot:
                raise ServiceError(
                    "NO_AVAILABLE_POWERBANK",
                    f"Hiện không có củ sạc nào đủ điều kiện (pin > {config.MIN_DISPENSE_SOC}%).",
                    409,
                )

        order_id = f"ORD-{now.strftime('%H%M%S')}-{secrets.token_hex(2).upper()}"
        pm = payment_method.upper()
        if pm not in ("QR", "WALLET"):
            raise ServiceError("INVALID_PAYMENT_METHOD", "Hình thức thanh toán phải là QR hoặc WALLET.", 400)

        if pm == "WALLET":
            if student["wallet_balance"] < config.BORROW_FEE_VND:
                raise ServiceError(
                    "INSUFFICIENT_WALLET",
                    f"Số dư ví sinh viên ({student['wallet_balance']:,}đ) không đủ {config.BORROW_FEE_VND:,}đ. Vui lòng chọn thanh toán QR.",
                    400,
                )
            # Trừ ví ngay & mở ngăn chờ lấy sạc (30s)
            conn.execute(
                "UPDATE students SET wallet_balance = wallet_balance - ? WHERE mssv = ?",
                (config.BORROW_FEE_VND, mssv),
            )
            conn.execute(
                "UPDATE slots SET status = 'AWAITING_PICKUP', door_closed = 0, assigned_mssv = ?, updated_at = ? WHERE slot_id = ?",
                (mssv, now.isoformat(), slot["slot_id"]),
            )
            conn.execute(
                """
                INSERT INTO borrow_transactions (
                    order_id, mssv, slot_id, powerbank_id, payment_method, amount,
                    payment_status, status, created_at, paid_at
                ) VALUES (?, ?, ?, ?, 'WALLET', ?, 'PAID', 'AWAITING_PICKUP', ?, ?)
                """,
                (order_id, mssv, slot["slot_id"], slot["powerbank_id"], config.BORROW_FEE_VND, now.isoformat(), now.isoformat()),
            )
            log_event(
                conn,
                "BORROW_WALLET_PAID",
                "INFO",
                "DIRECTION_1",
                f"{mssv} thanh toán Ví SV 5.000đ thành công ({order_id}). Mở ngăn {slot['slot_id']} (pin {slot['soc']}%), chờ rút trong {config.PICKUP_TIMEOUT_SECONDS}s.",
                mssv=mssv,
                slot_id=slot["slot_id"],
            )
            conn.commit()
            tx = _row_to_dict(conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone())
            return {
                "transaction": tx,
                "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot["slot_id"],)).fetchone()),
                "pickup_timeout_seconds": config.PICKUP_TIMEOUT_SECONDS,
                "message": f"Đã trừ 5.000đ từ Ví SV. Ngăn {slot['slot_id']} đã mở, vui lòng lấy củ sạc trong {config.PICKUP_TIMEOUT_SECONDS} giây.",
            }

        # Kiểu 1: QR thanh toán (chờ webhook trong 120s)
        conn.execute(
            "UPDATE slots SET status = 'RESERVED', assigned_mssv = ?, updated_at = ? WHERE slot_id = ?",
            (mssv, now.isoformat(), slot["slot_id"]),
        )
        conn.execute(
            """
            INSERT INTO borrow_transactions (
                order_id, mssv, slot_id, powerbank_id, payment_method, amount,
                payment_status, status, created_at
            ) VALUES (?, ?, ?, ?, 'QR', ?, 'PENDING', 'PENDING_PAYMENT', ?)
            """,
            (order_id, mssv, slot["slot_id"], slot["powerbank_id"], config.BORROW_FEE_VND, now.isoformat()),
        )
        log_event(
            conn,
            "BORROW_QR_CREATED",
            "INFO",
            "DIRECTION_1",
            f"Tạo mã QR thanh toán {order_id} (5.000đ, timeout {config.PAYMENT_TIMEOUT_SECONDS}s) giữ chỗ ngăn {slot['slot_id']} ({slot['soc']}%).",
            mssv=mssv,
            slot_id=slot["slot_id"],
        )
        conn.commit()
        tx = _row_to_dict(conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone())
        return {
            "transaction": tx,
            "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot["slot_id"],)).fetchone()),
            "qr_payload": f"VIETQR|TRAMSAC_HUST|{order_id}|{config.BORROW_FEE_VND}",
            "payment_timeout_seconds": config.PAYMENT_TIMEOUT_SECONDS,
            "message": f"Vui lòng quét mã QR thanh toán 5.000đ trong {config.PAYMENT_TIMEOUT_SECONDS} giây.",
        }
    finally:
        conn.close()


def process_payment_webhook(order_id: str, amount: int, paid_status: str = "PAID") -> Dict[str, Any]:
    """Xử lý webhook ngân hàng xác nhận thanh toán QR (chống trùng idempotency, sai số tiền, quá hạn 120s)."""
    run_background_checks()
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        tx = conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone()
        if not tx:
            log_event(conn, "NOISE_UNKNOWN_ORDER", "WARN", "DIRECTION_1", f"Webhook gửi order_id không tồn tại: {order_id}.")
            conn.commit()
            raise ServiceError("ORDER_NOT_FOUND", "Không tìm thấy mã đơn hàng.", 404)

        # Idempotency: nếu đã PAID rồi mà webhook gửi lặp
        if tx["payment_status"] == "PAID":
            log_event(
                conn,
                "NOISE_DUPLICATE_WEBHOOK",
                "WARN",
                "DIRECTION_1",
                f"Phát hiện webhook trùng lặp cho {order_id}, bỏ qua để tránh mở ngăn lần 2.",
                mssv=tx["mssv"],
                slot_id=tx["slot_id"],
            )
            conn.commit()
            return {"idempotent_ignored": True, "transaction": _row_to_dict(tx), "message": "Giao dịch đã được xác nhận trước đó (bỏ qua webhook lặp)."}

        if tx["status"] != "PENDING_PAYMENT":
            raise ServiceError("ORDER_NOT_PENDING", f"Đơn hàng {order_id} đã ở trạng thái {tx['status']} (không thể xác nhận thanh toán).", 400)

        # Kiểm tra timeout 120s
        created_at = _parse_iso(tx["created_at"])
        if created_at and (now - created_at).total_seconds() > config.PAYMENT_TIMEOUT_SECONDS:
            conn.execute("UPDATE borrow_transactions SET status = 'CANCELLED_TIMEOUT', payment_status = 'EXPIRED' WHERE order_id = ?", (order_id,))
            conn.execute("UPDATE slots SET status = 'READY', assigned_mssv = NULL, updated_at = ? WHERE slot_id = ?", (now.isoformat(), tx["slot_id"]))
            log_event(conn, "NOISE_PAYMENT_TIMEOUT", "WARN", "DIRECTION_1", f"Đơn {order_id} quá thời hạn {config.PAYMENT_TIMEOUT_SECONDS}s, không mở ngăn.", mssv=tx["mssv"], slot_id=tx["slot_id"])
            conn.commit()
            raise ServiceError("PAYMENT_TIMEOUT", "Giao dịch đã quá thời gian thanh toán 120 giây.", 408)

        # Kiểm tra đúng số tiền 5.000đ
        if paid_status.upper() != "PAID" or int(amount) != config.BORROW_FEE_VND:
            log_event(
                conn,
                "NOISE_WRONG_PAYMENT_AMOUNT",
                "ERROR",
                "DIRECTION_1",
                f"Chặn mở ngăn {tx['slot_id']} do sai số tiền/trạng thái: nhận {amount}đ ({paid_status}), yêu cầu {config.BORROW_FEE_VND}đ.",
                mssv=tx["mssv"],
                slot_id=tx["slot_id"],
            )
            conn.commit()
            raise ServiceError(
                "INVALID_PAYMENT_AMOUNT",
                f"Số tiền giao dịch không hợp lệ (nhận {amount:,}đ, yêu cầu đúng {config.BORROW_FEE_VND:,}đ). Không mở ngăn.",
                400,
            )

        # Thanh toán hợp lệ -> mở khóa ngăn chờ rút củ sạc (30s)
        conn.execute(
            "UPDATE borrow_transactions SET payment_status = 'PAID', status = 'AWAITING_PICKUP', paid_at = ? WHERE order_id = ?",
            (now.isoformat(), order_id),
        )
        conn.execute(
            "UPDATE slots SET status = 'AWAITING_PICKUP', door_closed = 0, updated_at = ? WHERE slot_id = ?",
            (now.isoformat(), tx["slot_id"]),
        )
        log_event(
            conn,
            "BORROW_QR_PAID",
            "INFO",
            "DIRECTION_1",
            f"Xác nhận thanh toán QR {order_id} (5.000đ). Đã mở khóa ngăn {tx['slot_id']}, chờ sinh viên rút sạc trong {config.PICKUP_TIMEOUT_SECONDS}s.",
            mssv=tx["mssv"],
            slot_id=tx["slot_id"],
        )
        conn.commit()
        return {
            "transaction": _row_to_dict(conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone()),
            "pickup_timeout_seconds": config.PICKUP_TIMEOUT_SECONDS,
            "message": f"Thanh toán thành công! Ngăn {tx['slot_id']} đã mở, vui lòng lấy củ sạc trong {config.PICKUP_TIMEOUT_SECONDS} giây.",
        }
    finally:
        conn.close()


def confirm_pickup(order_id: str) -> Dict[str, Any]:
    """Xác nhận cảm biến: sinh viên đã rút củ sạc ra khỏi ngăn Khu A và đóng cửa."""
    run_background_checks()
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        tx = conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone()
        if not tx or tx["status"] != "AWAITING_PICKUP":
            raise ServiceError("NOT_AWAITING_PICKUP", "Không có giao dịch nào đang chờ lấy củ sạc.", 400)

        due_at = now + timedelta(hours=config.MAX_BORROW_HOURS)
        conn.execute(
            "UPDATE borrow_transactions SET status = 'ACTIVE', picked_up_at = ?, due_at = ? WHERE order_id = ?",
            (now.isoformat(), due_at.isoformat(), order_id),
        )
        conn.execute(
            """
            UPDATE slots
            SET status = 'EMPTY', powerbank_id = NULL, soc = NULL, has_object = 0, door_closed = 1, assigned_mssv = NULL, updated_at = ?
            WHERE slot_id = ?
            """,
            (now.isoformat(), tx["slot_id"]),
        )
        student = conn.execute("SELECT * FROM students WHERE mssv = ?", (tx["mssv"],)).fetchone()
        send_email_notification(
            conn,
            tx["mssv"],
            student["email"],
            f"[Trạm Sạc Tự Động] Xác nhận mượn củ sạc {tx['powerbank_id']}",
            f"Xin chào {student['full_name']} ({tx['mssv']}),\n"
            f"Bạn đã mượn thành công củ sạc {tx['powerbank_id']} từ ngăn {tx['slot_id']}.\n"
            f"Thời hạn trả tối đa: {config.MAX_BORROW_HOURS:.0f} giờ (hạn chót: {due_at.astimezone(config.LOCAL_TZ).strftime('%H:%M %d/%m/%Y')}).\n"
            f"Vui lòng trả đúng hạn để tránh bị tạm khóa quyền mượn.",
        )
        log_event(
            conn,
            "BORROW_PICKED_UP",
            "INFO",
            "DIRECTION_1",
            f"{tx['mssv']} đã lấy củ sạc {tx['powerbank_id']} từ ngăn {tx['slot_id']}. Bắt đầu tính giờ (hạn 6h).",
            mssv=tx["mssv"],
            slot_id=tx["slot_id"],
        )
        conn.commit()
        return {
            "transaction": _row_to_dict(conn.execute("SELECT * FROM borrow_transactions WHERE order_id = ?", (order_id,)).fetchone()),
            "message": f"Đã ghi nhận lấy củ sạc {tx['powerbank_id']}. Hạn trả sau {config.MAX_BORROW_HOURS:.0f} giờ.",
        }
    finally:
        conn.close()


def return_powerbank(
    mssv: str,
    slot_id: str,
    powerbank_id: str,
    measured_soc: int,
    door_closed: bool = True,
) -> Dict[str, Any]:
    """Trả củ sạc dự phòng vào ngăn trống Khu A + chống nhiễu đặt vật lạ/cửa hở + tự động sạc bù <90%."""
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        tx = conn.execute(
            "SELECT * FROM borrow_transactions WHERE mssv = ? AND status IN ('ACTIVE', 'OVERDUE') ORDER BY id DESC LIMIT 1",
            (mssv,),
        ).fetchone()
        if not tx:
            raise ServiceError("NO_ACTIVE_BORROW", "Sinh viên không có lượt mượn củ sạc nào đang hoạt động.", 404)

        slot = conn.execute("SELECT * FROM slots WHERE slot_id = ? AND zone = 'A'", (slot_id,)).fetchone()
        if not slot or slot["status"] != "EMPTY":
            log_event(conn, "NOISE_RETURN_OCCUPIED_SLOT", "WARN", "DIRECTION_1", f"Không thể trả vào ngăn {slot_id} (không trống).", mssv=mssv, slot_id=slot_id)
            conn.commit()
            raise ServiceError("SLOT_NOT_EMPTY", f"Ngăn {slot_id} không phải ngăn trống thuộc Khu A.", 400)

        # Chống nhiễu 1: Cửa ngăn chưa đóng kín
        if not door_closed:
            log_event(conn, "NOISE_RETURN_DOOR_OPEN", "WARN", "DIRECTION_1", f"Chưa chốt trả sạc tại {slot_id} do cửa ngăn chưa đóng kín.", mssv=mssv, slot_id=slot_id)
            conn.commit()
            raise ServiceError("DOOR_NOT_CLOSED", "Cửa ngăn chưa đóng kín! Vui lòng đóng cửa ngăn để hoàn tất trả sạc.", 400)

        # Chống nhiễu 2: Đặt vật lạ / không khớp powerbank_id đang mượn
        pb_input = (powerbank_id or "").strip()
        if pb_input != tx["powerbank_id"]:
            log_event(
                conn,
                "NOISE_FOREIGN_OBJECT_RETURN",
                "ERROR",
                "DIRECTION_1",
                f"Cảnh báo vật lạ/sai củ sạc tại {slot_id}: nhận '{pb_input}', kỳ vọng '{tx['powerbank_id']}'. Từ chối xác nhận trả.",
                mssv=mssv,
                slot_id=slot_id,
            )
            conn.commit()
            raise ServiceError(
                "FOREIGN_OBJECT_DETECTED",
                f"Phát hiện vật lạ hoặc sai mã củ sạc (nhận '{pb_input}', yêu cầu đúng '{tx['powerbank_id']}'). Không thể hoàn tất trả!",
                400,
            )

        soc = max(0, min(100, int(measured_soc)))
        new_slot_status = "CHARGING" if soc < config.AUTO_CHARGE_THRESHOLD else "READY"

        conn.execute(
            """
            UPDATE borrow_transactions
            SET status = 'RETURNED', returned_at = ?, return_slot_id = ?, return_soc = ?
            WHERE id = ?
            """,
            (now.isoformat(), slot_id, soc, tx["id"]),
        )
        conn.execute(
            """
            UPDATE slots
            SET status = ?, powerbank_id = ?, soc = ?, has_object = 1, door_closed = 1, assigned_mssv = NULL, updated_at = ?
            WHERE slot_id = ?
            """,
            (new_slot_status, tx["powerbank_id"], soc, now.isoformat(), slot_id),
        )
        # Mở khóa tài khoản nếu trước đó bị khóa do quá hạn
        conn.execute("UPDATE students SET is_blocked = 0 WHERE mssv = ?", (mssv,))

        student = conn.execute("SELECT * FROM students WHERE mssv = ?", (mssv,)).fetchone()
        charge_note = (
            f"Pin hiện tại {soc}% (< {config.AUTO_CHARGE_THRESHOLD}%) -> tự động chuyển chế độ SẠC BỔ SUNG đến 100%."
            if new_slot_status == "CHARGING"
            else f"Pin hiện tại {soc}% (>= {config.AUTO_CHARGE_THRESHOLD}%) -> chuyển ngay trạng thái SẴN SÀNG."
        )
        send_email_notification(
            conn,
            mssv,
            student["email"],
            f"[Trạm Sạc Tự Động] Xác nhận đã trả củ sạc {tx['powerbank_id']}",
            f"Xin chào {student['full_name']} ({mssv}),\n"
            f"Hệ thống đã nhận lại củ sạc {tx['powerbank_id']} tại ngăn {slot_id} (pin còn {soc}%).\n"
            f"Cảm ơn bạn đã sử dụng dịch vụ!",
        )
        log_event(
            conn,
            "BORROW_RETURNED",
            "INFO",
            "DIRECTION_1",
            f"{mssv} trả củ sạc {tx['powerbank_id']} vào {slot_id}. {charge_note}",
            mssv=mssv,
            slot_id=slot_id,
        )
        conn.commit()
        return {
            "transaction": _row_to_dict(conn.execute("SELECT * FROM borrow_transactions WHERE id = ?", (tx["id"],)).fetchone()),
            "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot_id,)).fetchone()),
            "auto_charging_triggered": new_slot_status == "CHARGING",
            "message": f"Trả củ sạc thành công tại ngăn {slot_id}! {charge_note}",
        }
    finally:
        conn.close()


# =========================================================================
# 3. HƯỚNG 2: SẠC THIẾT BỊ TẠI CHỖ TRONG TỦ KÍNH CÓ KHÓA (KHU B)
# =========================================================================

def start_locker_deposit(
    mssv: str,
    pin: Optional[str] = None,
    preferred_slot_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Hướng 2 — Bước 1: Cấp phát ngăn tủ kính trống (Khu B) và mở khóa cho SV đặt máy vào."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")  # chống cấp trùng ngăn khi nhiều SV thao tác đồng thời (test T7)
        now = get_sim_now(conn)
        student = conn.execute("SELECT * FROM students WHERE mssv = ?", (mssv,)).fetchone()
        if not student:
            raise ServiceError("UNKNOWN_STUDENT", "Không tìm thấy sinh viên.", 404)

        active = conn.execute(
            "SELECT * FROM locker_sessions WHERE mssv = ? AND status IN ('AWAITING_DEPOSIT', 'CHARGING_IN_LOCKER')",
            (mssv,),
        ).fetchone()
        if active:
            raise ServiceError("ALREADY_IN_LOCKER", f"Bạn đang sử dụng ngăn tủ kính {active['slot_id']}.", 409)

        if pin is not None and pin.strip() != "":
            if not re.fullmatch(r"\d{4}", pin.strip()):
                raise ServiceError("INVALID_PIN_FORMAT", "Mã PIN bảo vệ phải gồm đúng 4 chữ số.", 400)
            p_hash = hash_pin(pin.strip())
        else:
            p_hash = None

        if preferred_slot_id:
            slot = conn.execute(
                "SELECT * FROM slots WHERE slot_id = ? AND zone = 'B' AND status = 'EMPTY'",
                (preferred_slot_id,),
            ).fetchone()
            if not slot:
                raise ServiceError("LOCKER_NOT_AVAILABLE", f"Ngăn tủ kính {preferred_slot_id} không còn trống.", 400)
        else:
            slot = conn.execute(
                "SELECT * FROM slots WHERE zone = 'B' AND status = 'EMPTY' ORDER BY slot_id ASC LIMIT 1"
            ).fetchone()
            if not slot:
                raise ServiceError("NO_EMPTY_LOCKER", "Hiện tất cả ngăn tủ kính Khu B đều đang có người sử dụng.", 409)

        session_code = f"LCK-{now.strftime('%H%M%S')}-{secrets.token_hex(2).upper()}"
        conn.execute(
            """
            INSERT INTO locker_sessions (session_code, mssv, slot_id, pin_hash, status, started_at)
            VALUES (?, ?, ?, ?, 'AWAITING_DEPOSIT', ?)
            """,
            (session_code, mssv, slot["slot_id"], p_hash, now.isoformat()),
        )
        conn.execute(
            """
            UPDATE slots
            SET status = 'AWAITING_DEPOSIT', door_closed = 0, has_object = 0, assigned_mssv = ?, pin_hash = ?, updated_at = ?
            WHERE slot_id = ?
            """,
            (mssv, p_hash, now.isoformat(), slot["slot_id"]),
        )
        log_event(
            conn,
            "LOCKER_OPENED_FOR_DEPOSIT",
            "INFO",
            "DIRECTION_2",
            f"Mở ngăn tủ kính {slot['slot_id']} cho {mssv} đặt thiết bị sạc (PIN: {'Có' if p_hash else 'Không'}).",
            mssv=mssv,
            slot_id=slot["slot_id"],
        )
        conn.commit()
        return {
            "session": _row_to_dict(conn.execute("SELECT * FROM locker_sessions WHERE session_code = ?", (session_code,)).fetchone()),
            "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot["slot_id"],)).fetchone()),
            "message": f"Ngăn tủ kính {slot['slot_id']} đã mở. Vui lòng cắm dây sạc cho thiết bị và đóng kín cửa để khóa an toàn.",
        }
    finally:
        conn.close()


def confirm_locker_deposit(session_code: str, device_connected: bool = True, door_closed: bool = True) -> Dict[str, Any]:
    """Hướng 2 — Bước 2: Xác nhận thiết bị đã cắm sạc và cửa tủ kính đã đóng kín."""
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        sess = conn.execute("SELECT * FROM locker_sessions WHERE session_code = ?", (session_code,)).fetchone()
        if not sess or sess["status"] != "AWAITING_DEPOSIT":
            raise ServiceError("INVALID_LOCKER_SESSION", "Không có phiên gửi tủ kính nào đang chờ xác nhận.", 400)

        if not device_connected:
            log_event(
                conn,
                "NOISE_LOCKER_NO_DEVICE",
                "WARN",
                "DIRECTION_2",
                f"Ngăn {sess['slot_id']} chưa phát hiện thiết bị cắm sạc.",
                mssv=sess["mssv"],
                slot_id=sess["slot_id"],
            )
            conn.commit()
            raise ServiceError("NO_DEVICE_DETECTED", "Chưa phát hiện thiết bị cắm sạc trong ngăn tủ! Vui lòng kiểm tra lại dây cắm.", 400)

        if not door_closed:
            conn.execute(
                "UPDATE slots SET status = 'DOOR_WARNING', door_closed = 0, has_object = 1, updated_at = ? WHERE slot_id = ?",
                (now.isoformat(), sess["slot_id"]),
            )
            log_event(
                conn,
                "NOISE_LOCKER_DOOR_OPEN",
                "WARN",
                "DIRECTION_2",
                f"Cảnh báo ngăn tủ kính {sess['slot_id']} chưa đóng kín cửa! Chưa chốt khóa an toàn.",
                mssv=sess["mssv"],
                slot_id=sess["slot_id"],
            )
            conn.commit()
            raise ServiceError("LOCKER_DOOR_OPEN", "Cửa tủ kính chưa đóng kín! Vui lòng đẩy kín cửa để hệ thống khóa bảo vệ.", 400)

        conn.execute(
            "UPDATE locker_sessions SET status = 'CHARGING_IN_LOCKER', confirmed_at = ? WHERE session_code = ?",
            (now.isoformat(), session_code),
        )
        conn.execute(
            "UPDATE slots SET status = 'CHARGING_IN_LOCKER', door_closed = 1, has_object = 1, updated_at = ? WHERE slot_id = ?",
            (now.isoformat(), sess["slot_id"]),
        )
        log_event(
            conn,
            "LOCKER_DEPOSIT_CONFIRMED",
            "INFO",
            "DIRECTION_2",
            f"Đã khóa an toàn ngăn tủ kính {sess['slot_id']} cho {sess['mssv']}. Thiết bị đang sạc tại chỗ.",
            mssv=sess["mssv"],
            slot_id=sess["slot_id"],
        )
        conn.commit()
        return {
            "session": _row_to_dict(conn.execute("SELECT * FROM locker_sessions WHERE session_code = ?", (session_code,)).fetchone()),
            "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (sess["slot_id"],)).fetchone()),
            "message": f"Ngăn tủ kính {sess['slot_id']} đã khóa an toàn và đang sạc thiết bị của bạn.",
        }
    finally:
        conn.close()


def retrieve_from_locker(slot_id: str, mssv: str, pin: Optional[str] = None) -> Dict[str, Any]:
    """Hướng 2 — Bước 3: Xác thực đúng chủ sở hữu (MSSV + PIN) để mở ngăn tủ kính lấy thiết bị."""
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        slot = conn.execute("SELECT * FROM slots WHERE slot_id = ? AND zone = 'B'", (slot_id,)).fetchone()
        if not slot or slot["status"] not in ("CHARGING_IN_LOCKER", "DOOR_WARNING"):
            raise ServiceError("LOCKER_EMPTY", f"Ngăn tủ kính {slot_id} hiện không có thiết bị đang gửi.", 400)

        # Kiểm tra chủ sở hữu (chống mở nhầm tủ người khác)
        if slot["assigned_mssv"] != mssv:
            log_event(
                conn,
                "SECURITY_WRONG_LOCKER_OWNER",
                "ERROR",
                "DIRECTION_2",
                f"CHẶN TRUY CẬP TRÁI PHÉP: {mssv} cố mở ngăn tủ kính {slot_id} thuộc về {slot['assigned_mssv']}.",
                mssv=mssv,
                slot_id=slot_id,
            )
            conn.commit()
            raise ServiceError(
                "WRONG_OWNER",
                f"Từ chối mở khóa! Ngăn tủ kính {slot_id} không thuộc về thẻ sinh viên {mssv}.",
                403,
            )

        # Kiểm tra PIN nếu người dùng có đặt PIN
        if slot["pin_hash"]:
            if not pin or hash_pin(pin.strip()) != slot["pin_hash"]:
                log_event(
                    conn,
                    "SECURITY_WRONG_LOCKER_PIN",
                    "ERROR",
                    "DIRECTION_2",
                    f"Từ chối mở ngăn tủ kính {slot_id}: {mssv} nhập sai mã PIN bảo vệ.",
                    mssv=mssv,
                    slot_id=slot_id,
                )
                conn.commit()
                raise ServiceError("WRONG_PIN", "Mã PIN bảo vệ không chính xác! Không thể mở ngăn tủ kính.", 403)

        sess = conn.execute(
            "SELECT * FROM locker_sessions WHERE slot_id = ? AND mssv = ? AND status IN ('AWAITING_DEPOSIT', 'CHARGING_IN_LOCKER') ORDER BY id DESC LIMIT 1",
            (slot_id, mssv),
        ).fetchone()
        if sess:
            conn.execute(
                "UPDATE locker_sessions SET status = 'COMPLETED', ended_at = ? WHERE id = ?",
                (now.isoformat(), sess["id"]),
            )

        conn.execute(
            """
            UPDATE slots
            SET status = 'EMPTY', door_closed = 1, has_object = 0, assigned_mssv = NULL, pin_hash = NULL, updated_at = ?
            WHERE slot_id = ?
            """,
            (now.isoformat(), slot_id),
        )
        log_event(
            conn,
            "LOCKER_RETRIEVED",
            "INFO",
            "DIRECTION_2",
            f"Xác thực đúng chủ sở hữu {mssv}. Đã mở ngăn tủ kính {slot_id} trả thiết bị và giải phóng ngăn.",
            mssv=mssv,
            slot_id=slot_id,
        )
        conn.commit()
        return {
            "slot": _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot_id,)).fetchone()),
            "message": f"Xác thực thành công! Ngăn tủ kính {slot_id} đã mở, vui lòng nhận lại thiết bị của bạn.",
        }
    finally:
        conn.close()


# =========================================================================
# 4. TÁC VỤ NỀN & BỘ GIẢ LẬP (SIMULATOR)
# =========================================================================

def run_background_checks() -> Dict[str, Any]:
    """
    Quét định kỳ:
    - Hủy phiên QR quá 120s chưa thanh toán.
    - Hủy phiên chờ rút củ sạc quá 30s & hoàn phí (nếu thanh toán ví/QR).
    - Kiểm tra mốc nhắc sớm 5h30 & quá hạn >6h (gửi email + khóa mượn mới).
    - Kiểm tra cảnh báo tủ kính gửi quá 4h.
    """
    conn = get_connection()
    summary = {"qr_expired": 0, "pickup_expired": 0, "early_reminders": 0, "overdue_emails": 0, "locker_warnings": 0}
    try:
        now = get_sim_now(conn)

        # 1. Hủy QR timeout > 120s
        pending_qrs = conn.execute("SELECT * FROM borrow_transactions WHERE status = 'PENDING_PAYMENT'").fetchall()
        for tx in pending_qrs:
            created = _parse_iso(tx["created_at"])
            if created and (now - created).total_seconds() > config.PAYMENT_TIMEOUT_SECONDS:
                conn.execute("UPDATE borrow_transactions SET status = 'CANCELLED_TIMEOUT', payment_status = 'EXPIRED' WHERE id = ?", (tx["id"],))
                conn.execute("UPDATE slots SET status = 'READY', assigned_mssv = NULL, updated_at = ? WHERE slot_id = ?", (now.isoformat(), tx["slot_id"]))
                log_event(conn, "QR_EXPIRED", "WARN", "DIRECTION_1", f"Tự động hủy đơn {tx['order_id']} do quá 120s chưa thanh toán.", mssv=tx["mssv"], slot_id=tx["slot_id"])
                summary["qr_expired"] += 1

        # 2. Hủy chờ lấy củ sạc > 30s & hoàn tiền vào ví SV
        awaiting = conn.execute("SELECT * FROM borrow_transactions WHERE status = 'AWAITING_PICKUP'").fetchall()
        for tx in awaiting:
            paid_at = _parse_iso(tx["paid_at"])
            if paid_at and (now - paid_at).total_seconds() > config.PICKUP_TIMEOUT_SECONDS:
                conn.execute("UPDATE borrow_transactions SET status = 'CANCELLED_NO_PICKUP', payment_status = 'REFUNDED' WHERE id = ?", (tx["id"],))
                conn.execute("UPDATE slots SET status = 'READY', door_closed = 1, assigned_mssv = NULL, updated_at = ? WHERE slot_id = ?", (now.isoformat(), tx["slot_id"]))
                conn.execute("UPDATE students SET wallet_balance = wallet_balance + ? WHERE mssv = ?", (tx["amount"], tx["mssv"]))
                log_event(
                    conn,
                    "PICKUP_TIMEOUT_REFUND",
                    "WARN",
                    "DIRECTION_1",
                    f"Quá {config.PICKUP_TIMEOUT_SECONDS}s không rút củ sạc tại {tx['slot_id']} ({tx['order_id']}). Tự đóng khóa & hoàn {tx['amount']:,}đ vào Ví SV.",
                    mssv=tx["mssv"],
                    slot_id=tx["slot_id"],
                )
                summary["pickup_expired"] += 1

        # 3. Kiểm tra mốc 5h30 (nhắc sớm) & > 6h (quá hạn)
        actives = conn.execute("SELECT * FROM borrow_transactions WHERE status IN ('ACTIVE', 'OVERDUE')").fetchall()
        for tx in actives:
            picked = _parse_iso(tx["picked_up_at"])
            if not picked:
                continue
            elapsed_hours = (now - picked).total_seconds() / 3600.0
            student = conn.execute("SELECT * FROM students WHERE mssv = ?", (tx["mssv"],)).fetchone()

            if elapsed_hours >= config.MAX_BORROW_HOURS:
                if tx["status"] != "OVERDUE":
                    conn.execute("UPDATE borrow_transactions SET status = 'OVERDUE' WHERE id = ?", (tx["id"],))
                conn.execute("UPDATE students SET is_blocked = 1 WHERE mssv = ?", (tx["mssv"],))
                if not tx["overdue_reminded"]:
                    send_email_notification(
                        conn,
                        tx["mssv"],
                        student["email"],
                        f"[CẢNH BÁO QUÁ HẠN] Vui lòng trả củ sạc {tx['powerbank_id']}",
                        f"Xin chào {student['full_name']} ({tx['mssv']}),\n"
                        f"Lượt mượn củ sạc {tx['powerbank_id']} (mã đơn {tx['order_id']}) đã QUÁ HẠN {config.MAX_BORROW_HOURS:.0f} giờ (đã mượn {elapsed_hours:.1f} giờ).\n"
                        f"Tài khoản của bạn tạm thời bị khóa quyền mượn mới cho đến khi trả sạc tại trạm.",
                    )
                    conn.execute("UPDATE borrow_transactions SET overdue_reminded = 1 WHERE id = ?", (tx["id"],))
                    log_event(
                        conn,
                        "BORROW_OVERDUE_EMAIL",
                        "ERROR",
                        "DIRECTION_1",
                        f"Lượt mượn {tx['order_id']} của {tx['mssv']} quá hạn ({elapsed_hours:.1f}h). Đã gửi email nhắc & tạm khóa mượn mới.",
                        mssv=tx["mssv"],
                        slot_id=tx["slot_id"],
                    )
                    summary["overdue_emails"] += 1
            elif elapsed_hours >= config.EARLY_REMINDER_HOURS and not tx["early_reminded"]:
                send_email_notification(
                    conn,
                    tx["mssv"],
                    student["email"],
                    f"[Nhắc hạn trả] Củ sạc {tx['powerbank_id']} sắp hết hạn 6 giờ",
                    f"Xin chào {student['full_name']} ({tx['mssv']}),\n"
                    f"Bạn đã mượn củ sạc {tx['powerbank_id']} được {elapsed_hours:.1f} giờ (còn khoảng 30 phút trước mốc 6 giờ).\n"
                    f"Vui lòng sắp xếp trả sạc đúng hạn.",
                )
                conn.execute("UPDATE borrow_transactions SET early_reminded = 1 WHERE id = ?", (tx["id"],))
                log_event(conn, "BORROW_EARLY_REMINDER", "INFO", "DIRECTION_1", f"Đã gửi email nhắc sắp hết hạn (5h30) cho {tx['mssv']}.", mssv=tx["mssv"])
                summary["early_reminders"] += 1

        # 4. Cảnh báo tủ kính gửi quá 4 giờ
        lockers = conn.execute("SELECT * FROM locker_sessions WHERE status = 'CHARGING_IN_LOCKER'").fetchall()
        for lk in lockers:
            confirmed = _parse_iso(lk["confirmed_at"])
            if confirmed and (now - confirmed).total_seconds() / 3600.0 >= config.LOCKER_WARNING_HOURS and not lk["reminded"]:
                student = conn.execute("SELECT * FROM students WHERE mssv = ?", (lk["mssv"],)).fetchone()
                send_email_notification(
                    conn,
                    lk["mssv"],
                    student["email"],
                    f"[Nhắc nhận thiết bị] Máy của bạn đang sạc tại tủ kính {lk['slot_id']}",
                    f"Xin chào {student['full_name']} ({lk['mssv']}),\n"
                    f"Thiết bị của bạn đã được gửi sạc tại ngăn tủ kính {lk['slot_id']} quá {config.LOCKER_WARNING_HOURS:.0f} giờ.\n"
                    f"Vui lòng quay lại nhận máy trước giờ đóng cửa thư viện.",
                )
                conn.execute("UPDATE locker_sessions SET reminded = 1 WHERE id = ?", (lk["id"],))
                log_event(conn, "LOCKER_LONG_STAY_REMINDER", "WARN", "DIRECTION_2", f"Đã gửi email nhắc nhận máy tại tủ kính {lk['slot_id']} cho {lk['mssv']}.", mssv=lk["mssv"], slot_id=lk["slot_id"])
                summary["locker_warnings"] += 1

        conn.commit()
        return summary
    finally:
        conn.close()


def simulate_advance_time(seconds: int) -> Dict[str, Any]:
    """Tua nhanh đồng hồ mô phỏng (và tự động tăng % pin cho các ngăn đang CHARGING)."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM system_state WHERE key = 'time_offset_seconds'").fetchone()
        current_offset = int(row["value"]) if row else 0
        new_offset = current_offset + int(seconds)
        conn.execute(
            "INSERT OR REPLACE INTO system_state(key, value) VALUES ('time_offset_seconds', ?)",
            (str(new_offset),),
        )

        # Mô phỏng tăng % pin cho các ngăn Khu A đang ở trạng thái CHARGING (~25% mỗi giờ)
        if seconds > 0:
            delta_soc = max(1, int((seconds / 3600.0) * 25))
            charging_slots = conn.execute("SELECT * FROM slots WHERE zone = 'A' AND status = 'CHARGING'").fetchall()
            for sl in charging_slots:
                new_soc = min(100, (sl["soc"] or 0) + delta_soc)
                new_status = "READY" if new_soc >= 100 else "CHARGING"
                conn.execute(
                    "UPDATE slots SET soc = ?, status = ?, updated_at = ? WHERE slot_id = ?",
                    (new_soc, new_status, get_sim_now(conn).isoformat(), sl["slot_id"]),
                )
                if new_status == "READY":
                    log_event(conn, "AUTO_CHARGE_COMPLETE", "INFO", "DIRECTION_1", f"Ngăn {sl['slot_id']} ({sl['powerbank_id']}) đã sạc bổ sung đạt 100% -> chuyển READY.", slot_id=sl["slot_id"])

        log_event(conn, "SIM_TIME_ADVANCE", "INFO", "SIMULATOR", f"Tua nhanh thời gian thêm {seconds} giây (tổng offset: {new_offset}s).")
        conn.commit()
    finally:
        conn.close()

    checks = run_background_checks()
    return {"added_seconds": seconds, "checks": checks}


def simulate_set_slot_soc(slot_id: str, soc: int) -> Dict[str, Any]:
    """Chỉnh trực tiếp mức pin SoC của một ngăn Khu A để demo/test."""
    conn = get_connection()
    try:
        slot = conn.execute("SELECT * FROM slots WHERE slot_id = ? AND zone = 'A'", (slot_id,)).fetchone()
        if not slot or not slot["powerbank_id"]:
            raise ServiceError("INVALID_SLOT", "Ngăn Khu A không có củ sạc để chỉnh SoC.", 400)
        soc_clamped = max(0, min(100, int(soc)))
        new_status = "CHARGING" if soc_clamped < config.AUTO_CHARGE_THRESHOLD else "READY"
        conn.execute(
            "UPDATE slots SET soc = ?, status = ?, updated_at = ? WHERE slot_id = ?",
            (soc_clamped, new_status, get_sim_now(conn).isoformat(), slot_id),
        )
        log_event(conn, "SIM_SET_SOC", "INFO", "SIMULATOR", f"Chỉnh pin ngăn {slot_id} thành {soc_clamped}% ({new_status}).", slot_id=slot_id)
        conn.commit()
        return _row_to_dict(conn.execute("SELECT * FROM slots WHERE slot_id = ?", (slot_id,)).fetchone())
    finally:
        conn.close()


def get_station_overview() -> Dict[str, Any]:
    """Lấy toàn bộ trạng thái trạm (18 ngăn, giao dịch, email logs, system logs) cho UI & Admin."""
    run_background_checks()
    conn = get_connection()
    try:
        now = get_sim_now(conn)
        slots = [dict(r) for r in conn.execute("SELECT * FROM slots ORDER BY zone ASC, slot_id ASC").fetchall()]
        students = [
            {
                "mssv": r["mssv"],
                "card_uid": r["card_uid"],
                "full_name": r["full_name"],
                "email": r["email"],
                "wallet_balance": r["wallet_balance"],
                "is_blocked": bool(r["is_blocked"]),
            }
            for r in conn.execute("SELECT * FROM students ORDER BY mssv ASC").fetchall()
        ]
        borrows = [dict(r) for r in conn.execute("SELECT * FROM borrow_transactions ORDER BY id DESC LIMIT 30").fetchall()]
        lockers = [dict(r) for r in conn.execute("SELECT * FROM locker_sessions ORDER BY id DESC LIMIT 30").fetchall()]
        emails = [dict(r) for r in conn.execute("SELECT * FROM email_logs ORDER BY id DESC LIMIT 30").fetchall()]
        logs = [dict(r) for r in conn.execute("SELECT * FROM system_logs ORDER BY id DESC LIMIT 50").fetchall()]

        zone_a = [s for s in slots if s["zone"] == "A"]
        zone_b = [s for s in slots if s["zone"] == "B"]

        return {
            "sim_now": now.isoformat(),
            "parameters": {
                "borrow_fee_vnd": config.BORROW_FEE_VND,
                "min_dispense_soc": config.MIN_DISPENSE_SOC,
                "auto_charge_threshold": config.AUTO_CHARGE_THRESHOLD,
                "max_borrow_hours": config.MAX_BORROW_HOURS,
                "payment_timeout_seconds": config.PAYMENT_TIMEOUT_SECONDS,
                "pickup_timeout_seconds": config.PICKUP_TIMEOUT_SECONDS,
                "locker_warning_hours": config.LOCKER_WARNING_HOURS,
            },
            "stats": {
                "zone_a_total": len(zone_a),
                "zone_a_ready": sum(1 for s in zone_a if s["status"] == "READY" and (s["soc"] or 0) > config.MIN_DISPENSE_SOC),
                "zone_a_charging": sum(1 for s in zone_a if s["status"] == "CHARGING"),
                "zone_a_empty": sum(1 for s in zone_a if s["status"] == "EMPTY"),
                "zone_b_total": len(zone_b),
                "zone_b_empty": sum(1 for s in zone_b if s["status"] == "EMPTY"),
                "zone_b_charging": sum(1 for s in zone_b if s["status"] == "CHARGING_IN_LOCKER"),
            },
            "slots": slots,
            "students": students,
            "borrow_transactions": borrows,
            "locker_sessions": lockers,
            "email_logs": emails,
            "system_logs": logs,
        }
    finally:
        conn.close()
