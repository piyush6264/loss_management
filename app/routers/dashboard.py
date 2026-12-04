from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, func
from app.database import get_db
from app.models import Traceability, ScanLog
from app.schemas import ScanLogResponse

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
    shift: str | None = None,
    db: Session = Depends(get_db)
):
    query = select(ScanLog)
    if line:
        query = query.where(ScanLog.line == line)
    if station_name:
        query = query.where(ScanLog.station_name == station_name)
    if shift:
        query = query.where(ScanLog.shift == shift)
    return list(db.scalars(query.order_by(desc(ScanLog.id)).limit(limit)))
