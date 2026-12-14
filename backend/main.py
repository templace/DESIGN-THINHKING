"""FastAPI application cho Prototype Trạm Hỗ Trợ Sạc Đa Năng Tự Động (2 Hướng)."""

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, services
from .database import init_db

app = FastAPI(
    title="Trạm Hỗ Trợ Sạc Đa Năng Tự Động (2 Hướng)",
    description="Prototype phần mềm & mô phỏng 18 ngăn (Khu A: Mượn củ sạc mang đi | Khu B: Sạc tại chỗ trong tủ kính có khóa).",
    version="1.0.0",
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except services.ServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


# --- Request Schemas ---

class OtpRequest(BaseModel):
    identifier: str


class AuthRequest(BaseModel):
    identifier: str
    method: str = "CARD"
    otp: Optional[str] = None
    bypass_debounce: bool = False


class BorrowInitRequest(BaseModel):
    mssv: str
    payment_method: str = "QR"
    slot_mode: str = "AUTO"
    preferred_slot_id: Optional[str] = None


class PaymentWebhookRequest(BaseModel):
    order_id: str
    amount: int
    paid_status: str = "PAID"


class PickupConfirmRequest(BaseModel):
    order_id: str


class ReturnPowerbankRequest(BaseModel):
    mssv: str
    slot_id: str
    powerbank_id: str
    measured_soc: int
    door_closed: bool = True


class LockerStartRequest(BaseModel):
    mssv: str
    pin: Optional[str] = None
    preferred_slot_id: Optional[str] = None


class LockerConfirmRequest(BaseModel):
    session_code: str
    device_connected: bool = True
    door_closed: bool = True


class LockerRetrieveRequest(BaseModel):
    slot_id: str
    mssv: str
    pin: Optional[str] = None


class TimeAdvanceRequest(BaseModel):
    seconds: int


class SetSocRequest(BaseModel):
    slot_id: str
    soc: int


# --- API Endpoints ---

@app.get("/api/health")
def health():
    return {"status": "ok", "db": str(config.DB_PATH)}


@app.get("/api/overview")
def overview():
    return _handle(services.get_station_overview)


@app.post("/api/auth/request-otp")
def api_request_otp(req: OtpRequest):
    return _handle(services.request_otp, req.identifier)


@app.post("/api/auth/login")
def api_login(req: AuthRequest):
    return _handle(services.authenticate_user, req.identifier, req.method, req.otp, req.bypass_debounce)


@app.post("/api/borrow/initiate")
def api_borrow_initiate(req: BorrowInitRequest):
    return _handle(services.initiate_borrow, req.mssv, req.payment_method, req.slot_mode, req.preferred_slot_id)


@app.post("/api/borrow/payment-webhook")
def api_payment_webhook(req: PaymentWebhookRequest):
    return _handle(services.process_payment_webhook, req.order_id, req.amount, req.paid_status)


@app.post("/api/borrow/confirm-pickup")
def api_confirm_pickup(req: PickupConfirmRequest):
    return _handle(services.confirm_pickup, req.order_id)


@app.post("/api/borrow/return")
def api_return_powerbank(req: ReturnPowerbankRequest):
    return _handle(services.return_powerbank, req.mssv, req.slot_id, req.powerbank_id, req.measured_soc, req.door_closed)


@app.post("/api/locker/start")
def api_locker_start(req: LockerStartRequest):
    return _handle(services.start_locker_deposit, req.mssv, req.pin, req.preferred_slot_id)


@app.post("/api/locker/confirm")
def api_locker_confirm(req: LockerConfirmRequest):
    return _handle(services.confirm_locker_deposit, req.session_code, req.device_connected, req.door_closed)


@app.post("/api/locker/retrieve")
def api_locker_retrieve(req: LockerRetrieveRequest):
    return _handle(services.retrieve_from_locker, req.slot_id, req.mssv, req.pin)


@app.post("/api/simulator/advance-time")
def api_sim_advance_time(req: TimeAdvanceRequest):
    return _handle(services.simulate_advance_time, req.seconds)


@app.post("/api/simulator/set-soc")
def api_sim_set_soc(req: SetSocRequest):
    return _handle(services.simulate_set_slot_soc, req.slot_id, req.soc)


@app.post("/api/simulator/reset")
def api_sim_reset():
    init_db(force_reset=True)
    return {"message": "Đã đặt lại toàn bộ dữ liệu mẫu 18 ngăn thành công."}


# --- Serve Frontend ---
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
