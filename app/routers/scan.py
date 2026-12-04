import uuid
import pytz

from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import select, desc

from app.database import get_db
from app.models import ScanLog, Traceability
from app.schemas import ScanRequest, ClearScanRequest
from app.routers.shift import (
    get_shift_,
    fetch_shift_data,
    calculate_adjusted_date
)


router = APIRouter(prefix="/api", tags=["Scanning"])

ENGINE_PENDING_STATUS = "ENGINE_SCANNED"
ENGINE_PAIRED_STATUS = "PAIRED"
ENGINE_CLEARED_STATUS = "CLEARED"


# --------------------------------------------------
# GET IST DATE, TIME AND CURRENT SHIFT
# --------------------------------------------------

async def get_scan_datetime(db: Session):

    shift_data = await fetch_shift_data(db)

    shift = await get_shift_(db)

    time_s = datetime.now(pytz.timezone('Asia/Kolkata'))

    production_date = await calculate_adjusted_date(
        shift_data["shift_a_start"],
        time_s
    )

    # Model date_ is DateTime, so store production date at midnight.
    date_ = datetime.combine(
        production_date,
        datetime.min.time()
    )

    return shift, date_, time_s


# --------------------------------------------------
# GET ACTIVE ENGINE ROW
# --------------------------------------------------

async def get_active_engine_record(db: Session, line: str, station_name: str):

    return db.scalar(
        select(Traceability)
        .where(
            Traceability.line == line,
            Traceability.station_name == station_name,
            Traceability.throttle_qr.is_(None),
            Traceability.status == ENGINE_PENDING_STATUS
        )
        .order_by(desc(Traceability.id))
        .limit(1)
    )


async def get_active_engine(db: Session, line: str, station_name: str):

    active = await get_active_engine_record(db, line, station_name)

    return active.engine_qr if active else None


async def get_active_latest_engine(db: Session, line: str, station_name: str):

    return await get_active_engine_record(db, line, station_name)


# --------------------------------------------------
# SAVE FAILED SCAN LOG
# Only failed scans are written to the logs table.
# --------------------------------------------------

def save_log(
    db,
    payload,
    shift,
    event_type,
    engine_qr=None,
    date_=None,
    time_s=None
):

    db.add(ScanLog(
        uuid=str(uuid.uuid4()),
        shift=shift,
        date_=date_,
        time_=time_s,
        line=payload.line,
        station_name=payload.station_name,
        operator_name=payload.operator_name or "Unknown",
        engine_qr=engine_qr or "N/A",
        event_type=event_type
    ))


# --------------------------------------------------
# SCAN API
# --------------------------------------------------

@router.post("/scan")
async def scan_qr(
    payload: ScanRequest,
    db: Session = Depends(get_db)
):

    qr = payload.qr_code.strip()

    # Normalize input without changing validation rules.
    scan_type = payload.scan_type.strip().upper().replace(" ", "_")

    shift, date_, time_s = await get_scan_datetime(db)

    active_record = await get_active_engine_record(
        db,
        payload.line,
        payload.station_name
    )

    active_engine = active_record.engine_qr if active_record else None

    expected_length = 11 if scan_type == "ENGINE" else 8

    # --------------------------------------------------
    # QR LENGTH VALIDATION
    # --------------------------------------------------

    if len(qr) != expected_length:

        code = (
            "INVALID_ENGINE_QR"
            if scan_type == "ENGINE"
            else "INVALID_THROTTLE_QR"
        )

        message = (
            f"{scan_type} QR must contain exactly "
            f"{expected_length} characters."
        )

        save_log(
            db, payload, shift, code,
            active_engine,
            date_=date_, time_s=time_s
        )

        db.commit()

        return {
            "status": "FAIL",
            "error_type": code,
            "message": message
        }

    # --------------------------------------------------
    # ENGINE SCANNING
    # --------------------------------------------------

    if scan_type == "ENGINE":

        # Reject an Engine QR already assembled
        # (Engine + Throttle Body paired row exists).

        assembled_record = db.scalar(
            select(Traceability).where(
                Traceability.engine_qr == qr,
                Traceability.throttle_qr.isnot(None)
            )
        )

        if assembled_record:

            message = (
                "This Engine QR has already been assembled. "
                "Duplicate Engine QR is not allowed."
            )

            save_log(
                db, payload, shift,
                "DUPLICATE_ENGINE_QR",
                qr,
                date_=date_, time_s=time_s
            )

            db.commit()

            return {
                "status": "FAIL",
                "error_type": "DUPLICATE_ENGINE_QR",
                "message": message
            }

        # Reject an Engine QR still waiting at any line/station.

        pending_record = db.scalar(
            select(Traceability).where(
                Traceability.engine_qr == qr,
                Traceability.throttle_qr.is_(None),
                Traceability.status == ENGINE_PENDING_STATUS
            )
        )

        if pending_record:

            message = (
                f"This Engine QR is already active at line "
                f"'{pending_record.line}', "
                f"station '{pending_record.station_name}'."
            )

            save_log(
                db, payload, shift,
                "DUPLICATE_ENGINE_QR",
                qr,
                date_=date_, time_s=time_s
            )

            db.commit()

            return {
                "status": "FAIL",
                "error_type": "DUPLICATE_ENGINE_QR",
                "message": message
            }

        # Check if an Engine is already waiting at this station.

        if active_engine:

            message = (
                "An Engine QR is already waiting at this station. "
                "Scan its Throttle Body or clear it."
            )

            save_log(
                db, payload, shift,
                "PARENT_ALREADY_SCANNED",
                active_engine,
                date_=date_, time_s=time_s
            )

            db.commit()

            return {
                "status": "FAIL",
                "error_type": "PARENT_ALREADY_SCANNED",
                "message": message
            }

        # Store the accepted Engine scan in Traceability.

        db.add(Traceability(
            uuid=str(uuid.uuid4()),
            shift=shift,
            date_=date_,
            time_=time_s,
            engine_qr=qr,
            throttle_qr=None,
            line=payload.line,
            station_name=payload.station_name,
            operator_name=payload.operator_name or "Unknown",
            status=ENGINE_PENDING_STATUS,
            is_replaced=False
        ))

        db.commit()

        return {
            "status": "WAITING",
            "message": "Engine QR accepted. Now scan Throttle Body QR.",
            "engine_qr": qr,
            "line": payload.line,
            "station_name": payload.station_name,
            "shift": shift,
            "next_step": "SCAN_THROTTLE_BODY"
        }

    # --------------------------------------------------
    # THROTTLE BODY SCANNING
    # --------------------------------------------------

    if not active_engine:

        message = "Sequence error: scan Engine QR first."

        save_log(
            db, payload, shift,
            "SEQUENCE_ERROR",
            None,
            date_=date_, time_s=time_s
        )

        db.commit()

        return {
            "status": "FAIL",
            "error_type": "SEQUENCE_ERROR",
            "message": message
        }

    # --------------------------------------------------
    # FIRST TWO CHARACTERS VALIDATION
    # --------------------------------------------------

    if active_engine[:2] != qr[:2]:

        message = (
            "First two characters of Engine and "
            "Throttle Body QR codes must match."
        )

        save_log(
            db, payload, shift,
            "PREFIX_MISMATCH",
            active_engine,
            date_=date_, time_s=time_s
        )

        db.commit()

        return {
            "status": "FAIL",
            "error_type": "PREFIX_MISMATCH",
            "message": message
        }

    # --------------------------------------------------
    # CHECK DUPLICATE THROTTLE BODY QR
    # --------------------------------------------------

    used_child = db.scalar(
        select(Traceability).where(
            Traceability.throttle_qr == qr
        )
    )

    if used_child:

        message = "This Throttle Body QR is already linked to an Engine."

        save_log(
            db, payload, shift,
            "THROTTLE_ALREADY_USED",
            active_engine,
            date_=date_, time_s=time_s
        )

        db.commit()

        return {
            "status": "FAIL",
            "error_type": "THROTTLE_ALREADY_USED",
            "message": message
        }

    # --------------------------------------------------
    # STORE THE ACCEPTED THROTTLE BODY SCAN
    # --------------------------------------------------

    db.add(Traceability(
        uuid=str(uuid.uuid4()),
        shift=shift,
        date_=date_,
        time_=time_s,
        engine_qr=active_engine,
        throttle_qr=qr,
        line=payload.line,
        station_name=payload.station_name,
        operator_name=payload.operator_name or "Unknown",
        status="PASS",
        is_replaced=False
    ))

    # Mark the pending Engine row as paired so it is no longer active.

    if active_record:
        active_record.status = ENGINE_PAIRED_STATUS

    db.commit()

    return {
        "status": "PASS",
        "message": "Engine and Throttle Body paired successfully.",
        "engine_qr": active_engine,
        "throttle_qr": qr,
        "line": payload.line,
        "station_name": payload.station_name,
        "shift": shift,
        "next_step": "SCAN_NEXT_ENGINE"
    }


# --------------------------------------------------
# CLEAR ACTIVE ENGINE SCAN
# --------------------------------------------------

@router.post("/scan/clear")
async def clear_scan(
    payload: ClearScanRequest,
    db: Session = Depends(get_db)
):

    active_record = await get_active_engine_record(
        db,
        payload.line,
        payload.station_name
    )

    if not active_record:

        return {
            "status": "INFO",
            "message": "No active Engine scan found at this line/station."
        }

    active_record.status = ENGINE_CLEARED_STATUS

    db.commit()

    return {
        "status": "PASS",
        "message": "Active scan cleared. Scan a new Engine QR."
    }
