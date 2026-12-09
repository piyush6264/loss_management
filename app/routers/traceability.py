from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, func
from app.database import get_db
from app.models import Traceability
from app.schemas import TraceabilityResponse,ShiftEnum
from app.routers.scan import get_active_latest_engine

router = APIRouter(prefix="/api/traceability", tags=["Traceability"])


async def get_shift_records(
    db: Session,record_date: date,shift: str):
    start = datetime.combine(record_date, time.min)
    end = datetime.combine(record_date, time.max)

    return list(db.scalars(select(Traceability)
            .where(Traceability.shift == shift, Traceability.date_ >= start,Traceability.date_ <= end )
            .order_by(Traceability.time_.asc(),Traceability.id.asc()))
    )


@router.get("/active_engine", response_model=TraceabilityResponse | None)
async def active_engine(line: str, station_name: str, db: Session = Depends(get_db)):
    return await get_active_latest_engine(db=db, line=line, station_name=station_name)


@router.get("/", response_model=list[TraceabilityResponse])
async def list_records(
    limit: int = Query(100, ge=1, le=1000),
    line: str | None = None,
    station_name: str | None = None,
    shift: ShiftEnum | None = None,
    is_replaced: bool | None = None,
        db: Session = Depends(get_db)
):
    query = select(Traceability)
    if line:
        query = query.where(Traceability.line == line)
    if station_name:
        query = query.where(Traceability.station_name == station_name)
    # Shift filter
    if shift is not None and shift != ShiftEnum.ALL_SHIFT:
        query = query.where(
            func.upper(Traceability.shift) == shift.value.upper()
        )
    # Is Replaced filter
    if is_replaced is not None:
        query = query.where(
            Traceability.is_replaced.is_(is_replaced)
        )

    return list(db.scalars(query.order_by(desc(Traceability.id)).limit(limit)))

#
# @router.get("/date-range", response_model=list[TraceabilityResponse])
# async def list_records_by_date_range(
#     from_date: date = Query(...),
#     to_date: date = Query(...),
#     is_replaced: bool | None = None,
#     db: Session = Depends(get_db)
# ):
#     if from_date > to_date:
#         raise HTTPException(400, "from_date cannot be greater than to_date")
#
#     start = datetime.combine(from_date, time.min)
#     end = datetime.combine(to_date, time.max)
#
#     query = (
#         select(Traceability)
#         .where(
#             Traceability.date_ >= start,
#             Traceability.date_ <= end
#         )
#         .order_by(
#             Traceability.date_.asc(),
#             Traceability.time_.asc(),
#             Traceability.id.asc()
#         )
#     )
#     if is_replaced is not None:
#         query = query.where(Traceability.is_replaced.is_(is_replaced))
#     return list(db.scalars(query))

@router.get("/date-range", response_model=list[TraceabilityResponse])
async def list_records_by_date_range(
    from_date: date = Query(...),
    to_date: date = Query(...),
    is_replaced: bool | None = None,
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

    query = select(Traceability).where(
        Traceability.date_.between(from_date, to_date)
    )

    # Is Replaced filter
    if is_replaced is not None:
        query = query.where(
            Traceability.is_replaced.is_(is_replaced)
        )

    # Shift filter
    if shift is not None and shift != ShiftEnum.ALL_SHIFT:
        query = query.where(
            func.upper(Traceability.shift) == shift.value.upper()
        )

    # Line filter
    if line:
        query = query.where(
            func.upper(Traceability.line) == line.strip().upper()
        )

    # Station filter
    if station_name:
        query = query.where(
            func.upper(Traceability.station_name) == station_name.strip().upper()
        )

    # Ordering and pagination
    query = query.order_by(
        Traceability.date_.asc(),
        Traceability.time_.asc(),
        Traceability.id.asc()
    ).offset((page - 1) * size).limit(size)

    return list(db.scalars(query))


@router.get("/shift-data")
async def get_shift_data(
    record_date: date = Query(..., alias="date"),
    shift: str = Query(...),
    line: str | None = None,
    station_name: str | None = None,
    db: Session = Depends(get_db)
):
    shift = shift.strip().upper()

    if shift not in {"A", "B", "C"}:
        raise HTTPException(400, "Shift must be one of A, B or C.")

    # Previous shift rotation:
    # Shift A -> Shift C of the previous date
    # Shift B -> Shift A of the same date
    # Shift C -> Shift B of the same date
    previous_shift, previous_date = {
        "A": ("C", record_date - timedelta(days=1)),
        "B": ("A", record_date),
        "C": ("B", record_date)
    }[shift]

    current_records = await get_shift_records(db, record_date, shift)
    previous_records = await get_shift_records(db, previous_date, previous_shift)
    # Apply filters to both shifts
    if line:
        current_records = [r for r in current_records if r.line == line]
        previous_records = [r for r in previous_records if r.line == line]

    if station_name:
        current_records = [r for r in current_records if r.station_name == station_name]
        previous_records = [r for r in previous_records if r.station_name == station_name]

    return {
        "date": record_date,
        "shift": shift,
        "current_shift": {
            "shift": shift,
            "date": record_date,
            "records": [
                TraceabilityResponse.model_validate(record, from_attributes=True)
                for record in current_records
            ]
        },
        "previous_shift": {
            "shift": previous_shift,
            "date": previous_date,
            "records": [
                TraceabilityResponse.model_validate(record, from_attributes=True)
                for record in previous_records
            ]
        }
    }


@router.get("/{engine_qr}", response_model=list[TraceabilityResponse])
async def get_record(engine_qr: str, db: Session = Depends(get_db)):
    records = db.scalars(
        select(Traceability)
        .where(func.upper(Traceability.engine_qr) == engine_qr.strip().upper())
        .order_by(desc(Traceability.id))
    ).all()

    if not records:
        raise HTTPException(404, "Traceability record not found.")

    return records