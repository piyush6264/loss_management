from datetime import date

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, func
from app.database import get_db
from app.models import Traceability, ScanLog
from app.schemas import ScanLogResponse, ShiftEnum

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Traceability.id))) or 0
    replacements = db.scalar(
        select(func.count(Traceability.id)).where(Traceability.is_replaced.is_(True))
    ) or 0
    failures = db.scalar(
        select(func.count(ScanLog.id)).where(
            ScanLog.event_type.in_([
                "INVALID_ENGINE_QR", "INVALID_THROTTLE_QR", "DUPLICATE_ENGINE_QR",
                "PARENT_ALREADY_SCANNED", "SEQUENCE_ERROR", "PREFIX_MISMATCH",
                "THROTTLE_ALREADY_USED"
            ])
        )
    ) or 0
    return {
        "total_successful_assemblies": total,
        "total_replacements": replacements,
        "total_failed_scans": failures
    }


@router.get("/logs", response_model=list[ScanLogResponse])
def logs(
    limit: int = Query(100, ge=1, le=1000),
    line: str | None = None,
    station_name: str | None = None,
    shift: ShiftEnum | None = None,
    db: Session = Depends(get_db)
):
    query = select(ScanLog)
    if line:
        query = query.where(ScanLog.line == line)
    if station_name:
        query = query.where(ScanLog.station_name == station_name)
    # Shift filter
    if shift is not None and shift != ShiftEnum.ALL_SHIFT:
        query = query.where(
            func.upper(Traceability.shift) == shift.value.upper()
        )
    return list(db.scalars(query.order_by(desc(ScanLog.id)).limit(limit)))


@router.get("/logs/date-range", response_model=list[ScanLogResponse])
async def get_scan_logs_by_date_range(
    from_date: date = Query(...),
    to_date: date = Query(...),
    shift: ShiftEnum | None = None,
    line: str | None = None,
    station_name: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1),
    db: Session = Depends(get_db)
):
    if from_date > to_date:
        raise HTTPException(
            status_code=400,
            detail="from_date cannot be greater than to_date"
        )

    query = select(ScanLog).where(
        ScanLog.date_.between(from_date, to_date)
    )

    # Shift filter
    if shift is not None and shift != ShiftEnum.ALL_SHIFT:
        query = query.where(
            func.upper(ScanLog.shift) == shift.value.upper()
        )

    # Line filter
    if line:
        query = query.where(
            func.upper(ScanLog.line) == line.strip().upper()
        )

    # Station filter
    if station_name:
        query = query.where(
            func.upper(ScanLog.station_name) == station_name.strip().upper()
        )

    # Ordering and pagination
    query = query.order_by(
        ScanLog.date_.asc(),
        ScanLog.time_.asc(),
        ScanLog.id.asc()
    ).offset((page - 1) * size).limit(size)

    return list(db.scalars(query))
