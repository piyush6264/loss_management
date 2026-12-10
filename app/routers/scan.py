import uuid

from datetime import datetime, timedelta
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, func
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
ENGINE_CLEARED_STATUS = "CLEARED"


# --------------------------------------------------
# GET IST DATE, TIME AND CURRENT SHIFT
# --------------------------------------------------
@router.get("/get_scan_datetime")
async def get_scan_datetime(db: Session = Depends(get_db)):

    shift_data = await fetch_shift_data(db)
    shift = await get_shift_(db)
    time_s = datetime.utcnow() + timedelta(hours=5, minutes=30)
    production_date = await calculate_adjusted_date(shift_data["shift_a_start"],time_s )
    # Model date_ is DateTime, so store production date at midnight.
    date_ = datetime.combine(production_date,datetime.min.time() )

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


async def get_engine_for_throttle(db: Session, throttle_qr: str):
    """Return the Engine QR that this Throttle Body QR is linked to, if any."""

    record = db.scalar(
        select(Traceability)
        .where(func.upper(Traceability.throttle_qr) == throttle_qr)
        .order_by(desc(Traceability.id))
        .limit(1)
    )

    record = db.query(Traceability) \
        .filter(Traceability.throttle_qr.ilike(throttle_qr)) \
        .order_by(Traceability.id.desc()) \
        .first()

    return record.engine_qr.strip().upper() if record and record.engine_qr else None

# --------------------------------------------------
# SAVE FAILED SCAN LOG
# Only failed scans are written to the logs table.
# --------------------------------------------------

def save_log( db, payload,shift,event_type, engine_qr=None, throttle_qr=None, date_=None,time_s=None):

    db.add(ScanLog(
        uuid=str(uuid.uuid4()), shift=shift, date_=date_,time_=time_s,
        line=payload.line,station_name=payload.station_name,operator_name=payload.operator_name or "Unknown",
        engine_qr=engine_qr or "N/A",throttle_qr=throttle_qr,event_type=event_type
    ))


# --------------------------------------------------
# SCAN API
# --------------------------------------------------

@router.post("/scan")
async def scan_qr( payload: ScanRequest, db: Session = Depends(get_db)):

    # QR codes are case-insensitive, so store and compare them in uppercase.
    qr = payload.qr_code.strip().upper()

    # Normalize input without changing validation rules.
    scan_type = payload.scan_type.strip().upper().replace(" ", "_")
    shift, date_, time_s = await get_scan_datetime(db)
    active_record = await get_active_engine_record(db, payload.line,payload.station_name)
    active_engine = ( active_record.engine_qr.strip().upper()
        if active_record and active_record.engine_qr
        else None
    )

    expected_length = 11 if scan_type == "ENGINE" else 8
    # --------------------------------------------------
    # QR LENGTH VALIDATION
    # --------------------------------------------------

    if len(qr) != expected_length:
        code = ( "INVALID_ENGINE_QR" if scan_type == "ENGINE"else "INVALID_THROTTLE_QR")
        message = (f"{scan_type} QR must contain exactly {expected_length} characters." )

        if scan_type == "ENGINE":
            log_engine_qr, log_throttle_qr = qr, None
        else:
            # For a wrong throttle, log the engine it is actually linked to.
            log_engine_qr = (await get_engine_for_throttle(db, qr)) or active_engine
            log_throttle_qr = qr

        save_log(db, payload, shift, code,engine_qr=log_engine_qr,throttle_qr=log_throttle_qr, date_=date_, time_s=time_s)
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
            select(Traceability).where(func.upper(Traceability.engine_qr) == qr,
                                       Traceability.throttle_qr.isnot(None)
            )
        )

        if assembled_record and not payload.is_replaced:
            message = ("This Engine QR has already been assembled. Duplicate Engine QR is not allowed.")
            save_log(db, payload, shift,"DUPLICATE_ENGINE_QR",qr, date_=date_, time_s=time_s)
            db.commit()

            return {
                "status": "FAIL",
                "error_type": "DUPLICATE_ENGINE_QR",
                "message": message
            }

        # Reject an Engine QR still waiting at any line/station.

        pending_record = db.scalar(
            select(Traceability).where(
                func.upper(Traceability.engine_qr) == qr,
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

            save_log(db, payload, shift,"DUPLICATE_ENGINE_QR", qr,  date_=date_, time_s=time_s)
            db.commit()

            return {
                "status": "FAIL",
                "error_type": "DUPLICATE_ENGINE_QR",
                "message": message
            }

        # Check if an Engine is already waiting at this station.

        if active_engine:
            message = ("An Engine QR is already waiting at this station. Scan its Throttle Body or clear it.")
            save_log(db, payload, shift,"PARENT_ALREADY_SCANNED", qr, date_=date_, time_s=time_s)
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
            throttle_scan_time=None,
            line=payload.line,
            station_name=payload.station_name,
            operator_name=payload.operator_name or "Unknown",
            status=ENGINE_PENDING_STATUS,
            is_replaced=payload.is_replaced
        ))

        db.commit()

        return {
            "status": "WAITING",
            "message": "Engine QR accepted. Now scan Throttle Body QR.",
            "engine_qr": qr,
            "line": payload.line,
            "station_name": payload.station_name,
            "shift": shift,
            "is_replaced": payload.is_replaced,
            "next_step": "SCAN_THROTTLE_BODY"
        }

    # --------------------------------------------------
    # THROTTLE BODY SCANNING
    # --------------------------------------------------

    if not active_engine:
        message = "Sequence error: scan Engine QR first."
        engine_for_throttle = (await get_engine_for_throttle(db, qr)) or active_engine
        save_log(db, payload, shift,"SEQUENCE_ERROR", engine_qr=engine_for_throttle, throttle_qr=qr, date_=date_, time_s=time_s)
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
        message = ( "First two characters of Engine and Throttle Body QR codes must match.")
        engine_for_throttle = (await get_engine_for_throttle(db, qr)) or active_engine
        save_log(db, payload, shift,"PREFIX_MISMATCH", engine_qr=engine_for_throttle, throttle_qr=qr, date_=date_, time_s=time_s)
        db.commit()

        return {
            "status": "FAIL",
            "error_type": "PREFIX_MISMATCH",
            "message": message
        }

    # --------------------------------------------------
    # CHECK DUPLICATE THROTTLE BODY QR
    # --------------------------------------------------

    used_child = db.scalar(select(Traceability).where( func.upper(Traceability.throttle_qr) == qr ))

    # if used_child and not payload.is_replaced:
    if used_child:
        message = "This Throttle Body QR is already linked to an Engine."
        # Log the engine this throttle is actually linked to.
        engine_for_throttle = (used_child.engine_qr.strip().upper() if used_child and used_child.engine_qr else None) or active_engine
        save_log(db, payload, shift,"THROTTLE_ALREADY_USED", engine_qr=engine_for_throttle, throttle_qr=qr, date_=date_, time_s=time_s)
        db.commit()

        return {
            "status": "FAIL",
            "error_type": "THROTTLE_ALREADY_USED",
            "message": message
        }

    # --------------------------------------------------
    # COMPLETE THE EXISTING ENGINE ROW WITH THE THROTTLE BODY
    # time_ is the Engine scan time, throttle_scan_time is the Throttle scan time.
    # --------------------------------------------------

    active_record.throttle_qr = qr
    active_record.throttle_scan_time = time_s
    active_record.status = "PASS"
    active_record.is_replaced = payload.is_replaced

    db.commit()

    return {
        "status": "PASS",
        "message": "Engine and Throttle Body paired successfully.",
        "engine_qr": active_engine,
        "throttle_qr": qr,
        "line": payload.line,
        "station_name": payload.station_name,
        "shift": shift,
        "is_replaced": payload.is_replaced,
        "next_step": "SCAN_NEXT_ENGINE"
    }


@router.post("/scan/clear")
async def clear_scan(payload: ClearScanRequest, db: Session = Depends(get_db)):
    active_record = await get_active_engine_record(db, payload.line, payload.station_name)

    if not active_record:
        return {
            "status": "INFO",
            "message": "No active Engine scan found at this line/station."
        }

    try:
        shift, date_, time_s = await get_scan_datetime(db)

        engine_qr = active_record.engine_qr
        record_id = active_record.id

        # Explicitly update Traceability table
        db.query(Traceability).filter( Traceability.id == record_id).update(
            {
                Traceability.status: ENGINE_CLEARED_STATUS
            },
            synchronize_session=False
        )

        # Store clear event in scan_logs
        save_log( db,payload, shift,"ENGINE_CLEARED",engine_qr, date_=date_, time_s=time_s)
        db.commit()

        # Verify database update
        updated_record = db.query(Traceability).filter( Traceability.id == record_id).first()

        return {
            "status": "PASS",
            "message": "Engine scan cleared successfully.",
            "engine_qr": engine_qr,
            "traceability_id": record_id,
            "current_status": updated_record.status
        }

    except Exception:
        db.rollback()
        raise