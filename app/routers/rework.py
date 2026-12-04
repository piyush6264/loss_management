from datetime import date, datetime, time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, desc
from app.database import get_db
from app.models import Traceability
from app.schemas import ReplaceRequest, TraceabilityResponse
from app.routers.shift import get_shift_

router = APIRouter(prefix="/api/rework", tags=["Rework"])


# --------------------------------------------------
# GET ALL REWORK (FILTER BY LINE OR STATION)
# --------------------------------------------------

@router.get("/", response_model=list[TraceabilityResponse])
async def list_rework(
    line: str | None = Query(None),
    station_name: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):

    query = select(Traceability).where(
        Traceability.is_replaced.is_(True)
    )

    if line:
        query = query.where(Traceability.line == line)

    if station_name:
        query = query.where(Traceability.station_name == station_name)

    return list(
        db.scalars(
            query.order_by(desc(Traceability.id)).limit(limit)
        )
    )


# --------------------------------------------------
# GET REWORK BETWEEN DATES (ASCENDING)
# --------------------------------------------------

@router.get("/date-range", response_model=list[TraceabilityResponse])
async def list_rework_by_date_range(
    from_date: date = Query(...),
    to_date: date = Query(...),
    db: Session = Depends(get_db)
):

    if from_date > to_date:
        raise HTTPException(400, "from_date cannot be greater than to_date")

    start = datetime.combine(from_date, time.min)
    end = datetime.combine(to_date, time.max)

    query = (
        select(Traceability)
        .where(
            Traceability.is_replaced.is_(True),
            Traceability.date_ >= start,
            Traceability.date_ <= end
        )
        .order_by(
            Traceability.date_.asc(),
            Traceability.time_.asc(),
            Traceability.id.asc()
        )
    )

    return list(db.scalars(query))


# --------------------------------------------------
# REPLACE THROTTLE BODY
# --------------------------------------------------

@router.post("/replace")
async def replace_throttle(payload: ReplaceRequest, db: Session = Depends(get_db)):
    engine_qr = payload.engine_qr.strip()
    new_qr = payload.new_throttle_qr.strip()

    if len(engine_qr) != 11:
        raise HTTPException(400, "Engine QR must contain exactly 11 characters.")
    if len(new_qr) != 8:
        raise HTTPException(400, "Throttle Body QR must contain exactly 8 characters.")
    if engine_qr[:2] != new_qr[:2]:
        raise HTTPException(400, "First two QR characters must match.")

    record = db.scalar(
        select(Traceability)
        .where(
            Traceability.engine_qr == engine_qr,
            Traceability.throttle_qr.isnot(None)
        )
        .order_by(desc(Traceability.id))
        .limit(1)
    )
    if not record:
        raise HTTPException(404, "Engine genealogy record not found.")
    if record.throttle_qr == new_qr:
        raise HTTPException(400, "This Throttle Body is already linked.")

    used = db.scalar(
        select(Traceability).where(
            Traceability.throttle_qr == new_qr,
            Traceability.id != record.id
        )
    )
    if used:
        raise HTTPException(409, "New Throttle Body QR is already linked to another Engine.")

    shift = await get_shift_(db)
    old_qr = record.throttle_qr
    record.throttle_qr = new_qr
    record.status = "REPLACED"
    record.is_replaced = True
    record.line = payload.line
    record.station_name = payload.station_name
    record.shift = shift
    record.operator_name = payload.operator_name or record.operator_name or "Unknown"

    db.commit()
    return {
        "status": "PASS",
        "message": "Throttle Body replaced successfully.",
        "engine_qr": engine_qr,
        "old_throttle_qr": old_qr,
        "new_throttle_qr": new_qr,
        "line": payload.line,
        "station_name": payload.station_name,
        "shift": shift
    }
