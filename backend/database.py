"""Quản lý cơ sở dữ liệu SQLite và khởi tạo dữ liệu mẫu cho 18 ngăn (Khu A + Khu B)."""

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_pin(pin: str) -> str:
    return hashlib.sha256(f"station_pin_salt:{pin}".encode("utf-8")).hexdigest()


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or config.DB_PATH
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[Path] = None, force_reset: bool = False) -> None:
    path = db_path or config.DB_PATH
    if force_reset and path.exists():
        path.unlink()

    conn = get_connection(path)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS system_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS students (
            mssv TEXT PRIMARY KEY,
            card_uid TEXT UNIQUE NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            wallet_balance INTEGER NOT NULL DEFAULT 20000,
            is_blocked INTEGER NOT NULL DEFAULT 0,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            lockout_until TEXT,
            last_auth_at TEXT,
            active_otp TEXT
        );

        CREATE TABLE IF NOT EXISTS slots (
            slot_id TEXT PRIMARY KEY,
            zone TEXT NOT NULL CHECK (zone IN ('A', 'B')),
            status TEXT NOT NULL,
            powerbank_id TEXT,
            soc INTEGER,
            door_closed INTEGER NOT NULL DEFAULT 1,
            has_object INTEGER NOT NULL DEFAULT 0,
            cable_types TEXT NOT NULL DEFAULT 'USB-C, Lightning, Micro USB',
            assigned_mssv TEXT,
            pin_hash TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS borrow_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT UNIQUE NOT NULL,
            mssv TEXT NOT NULL,
            slot_id TEXT NOT NULL,
            powerbank_id TEXT NOT NULL,
            payment_method TEXT NOT NULL CHECK (payment_method IN ('QR', 'WALLET')),
            amount INTEGER NOT NULL,
            payment_status TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            paid_at TEXT,
            picked_up_at TEXT,
            due_at TEXT,
            returned_at TEXT,
            return_slot_id TEXT,
            return_soc INTEGER,
            early_reminded INTEGER NOT NULL DEFAULT 0,
            overdue_reminded INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (mssv) REFERENCES students(mssv)
        );

        CREATE TABLE IF NOT EXISTS locker_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_code TEXT UNIQUE NOT NULL,
            mssv TEXT NOT NULL,
            slot_id TEXT NOT NULL,
            pin_hash TEXT,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            confirmed_at TEXT,
            ended_at TEXT,
            reminded INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (mssv) REFERENCES students(mssv)
        );

        CREATE TABLE IF NOT EXISTS email_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recipient_email TEXT NOT NULL,
            mssv TEXT NOT NULL,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            delivery_mode TEXT NOT NULL,
            sent_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS system_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            direction TEXT NOT NULL,
            mssv TEXT,
            slot_id TEXT,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    # Seed chỉ khi bảng students còn trống
    count = cur.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    if count == 0:
        now = utc_now_iso()
        cur.execute(
            "INSERT OR REPLACE INTO system_state(key, value) VALUES ('time_offset_seconds', '0')"
        )

        # Dữ liệu mẫu sinh viên (tên & email giả lập; @example.com là tên miền dành riêng cho thử nghiệm,
        # không gửi tới người thật). Muốn nhận email thật khi demo: đặt DEMO_EMAIL_TO trong file .env.
        # Ví đủ 50.000đ (10 lượt mượn) để mọi tài khoản đều làm được nhiệm vụ thử nghiệm người dùng.
        students = [
            ("20241001", "CARD-20241001", "Nguyễn Minh Quân", "sv20241001@example.com", 50000),
            ("20241002", "CARD-20241002", "Trần Thu Hà", "sv20241002@example.com", 50000),
            ("20241003", "CARD-20241003", "Lê Hoàng Nam", "sv20241003@example.com", 50000),
            ("20241004", "CARD-20241004", "Phạm Gia Linh", "sv20241004@example.com", 50000),
            ("20241005", "CARD-20241005", "Vũ Đức Anh", "sv20241005@example.com", 50000),
        ]
        cur.executemany(
            """
            INSERT INTO students (mssv, card_uid, full_name, email, wallet_balance)
            VALUES (?, ?, ?, ?, ?)
            """,
            students,
        )

        # Khu A: 10 ngăn củ sạc dự phòng (A01..A10)
        # Có sẵn pin đầy (>70%), pin đang sạc (<90%), và 2 ngăn trống để test trả sạc
        zone_a_slots = [
            ("A01", "A", "READY", "PB-001", 100, 1, 1),
            ("A02", "A", "READY", "PB-002", 96, 1, 1),
            ("A03", "A", "READY", "PB-003", 88, 1, 1),
            ("A04", "A", "READY", "PB-004", 75, 1, 1),
            ("A05", "A", "CHARGING", "PB-005", 62, 1, 1),
            ("A06", "A", "CHARGING", "PB-006", 45, 1, 1),
            ("A07", "A", "READY", "PB-007", 92, 1, 1),
            ("A08", "A", "READY", "PB-008", 81, 1, 1),
            ("A09", "A", "EMPTY", None, None, 1, 0),
            ("A10", "A", "EMPTY", None, None, 1, 0),
        ]
        cur.executemany(
            """
            INSERT INTO slots (slot_id, zone, status, powerbank_id, soc, door_closed, has_object, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now) for row in zone_a_slots],
        )

        # Khu B: 8 ngăn tủ kính sạc tại chỗ (B01..B08) -> tổng 18 ngăn (đúng khoảng 15–20 ngăn)
        zone_b_slots = [
            ("B01", "B", "EMPTY", None, None, 1, 0),
            ("B02", "B", "EMPTY", None, None, 1, 0),
            ("B03", "B", "EMPTY", None, None, 1, 0),
            ("B04", "B", "EMPTY", None, None, 1, 0),
            ("B05", "B", "EMPTY", None, None, 1, 0),
            ("B06", "B", "EMPTY", None, None, 1, 0),
            ("B07", "B", "EMPTY", None, None, 1, 0),
            ("B08", "B", "EMPTY", None, None, 1, 0),
        ]
        cur.executemany(
            """
            INSERT INTO slots (slot_id, zone, status, powerbank_id, soc, door_closed, has_object, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now) for row in zone_b_slots],
        )

        cur.execute(
            """
            INSERT INTO system_logs (event_type, severity, direction, message, created_at)
            VALUES ('SYSTEM_INIT', 'INFO', 'SYSTEM', 'Khởi tạo trạm 18 ngăn (10 ngăn Khu A mượn sạc + 8 ngăn Khu B tủ kính sạc tại chỗ).', ?)
            """,
            (now,),
        )

    conn.commit()
    conn.close()
