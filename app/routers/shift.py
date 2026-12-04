from datetime import datetime, date, timedelta, time
from fastapi import Depends
import logging
from sqlalchemy.orm import Session
from .. import schemas, models
from fastapi import APIRouter, HTTPException
from ..database import SessionLocal

log = logging.getLogger()
log_level = logging.INFO
FORMAT = '%(asctime)-15s %(levelname)-8s %(module)-15s:%(lineno)-8s %(message)s'
logFormatter = logging.Formatter(FORMAT)
log = logging.getLogger("Instruction")
consoleHandler = logging.StreamHandler()
consoleHandler.setFormatter(logFormatter)
log.addHandler(consoleHandler)
log.setLevel(log_level)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


router = APIRouter(tags=["Shift"], prefix="/shift")


##########################--------------------Shift Module-----------------#######################
def validate_shift_times(shift_data: models.ShiftMaster):
    shifts = ['shift_a', 'shift_b', 'shift_c']

    # Check if any shift has the same start and end time, and ensure end time is not less than start time
    for shift in shifts:
        start_time = getattr(shift_data, f"{shift}_start", None)
        end_time = getattr(shift_data, f"{shift}_end", None)
        if start_time and end_time:
            if start_time == end_time:
                raise HTTPException(status_code=400,
                                    detail=f"Start time and end time should not be the same for {shift.capitalize()}.")
            if end_time < start_time:
                raise HTTPException(status_code=400,
                                    detail=f"End time of {shift.capitalize()} cannot be less than its start time.")

    # Ensure that shift_b starts after or at the same time as shift_a ends, and shift_c starts after or at the same time as shift_b ends
    for i in range(1, len(shifts)):
        previous_shift_end = getattr(shift_data, f"{shifts[i - 1]}_end", None)
        current_shift_start = getattr(shift_data, f"{shifts[i]}_start", None)
        if previous_shift_end and current_shift_start:
            if current_shift_start < previous_shift_end:
                raise HTTPException(status_code=400,
                                    detail=f"Start time of {shifts[i].capitalize()} must be greater than or equal to end time of {shifts[i - 1].capitalize()}.")


@router.post("/create_shift", response_model=schemas.ShiftMaster)
async def create_shift_data_new(shift_data: schemas.ShiftMasterBase, db: Session = Depends(get_db)):
    shifts = ['shift_a', 'shift_b', 'shift_c']

    # Retrieve the date from the provided shift data
    current_date = None
    for shift in shifts:
        start_time = getattr(shift_data, f"{shift}_start", None)
        if start_time:
            current_date = start_time.date()
            break  # Stop at the first valid start time

    if not current_date:
        raise HTTPException(status_code=400, detail="No valid shift start times provided.")

    formatted_shift_data = {
        f"{shift}_start": getattr(shift_data, f"{shift}_start", None).strftime("%Y-%m-%d %H:%M:00") if getattr(
            shift_data, f"{shift}_start", None) else None for shift in shifts}
    formatted_shift_data.update({f"{shift}_end": getattr(shift_data, f"{shift}_end", None).strftime(
        "%Y-%m-%d %H:%M:00") if getattr(shift_data, f"{shift}_end", None) else None for shift in shifts})

    # Fetch the last row data for shift_a timings if shift_b_start is provided but shift_a_start is not
    if formatted_shift_data['shift_b_start'] and not formatted_shift_data['shift_a_start']:
        last_shift = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()
        if last_shift:
            formatted_shift_data['shift_a_start'] = last_shift.shift_a_start.strftime("%Y-%m-%d %H:%M:00")
            formatted_shift_data['shift_a_end'] = last_shift.shift_a_end.strftime("%Y-%m-%d %H:%M:00")

            # Check if the timings match
            if (formatted_shift_data['shift_a_start'] == formatted_shift_data['shift_b_start'] and
                    formatted_shift_data['shift_a_end'] == formatted_shift_data['shift_b_end']):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Shift A (start: {formatted_shift_data['shift_a_start']}, end: {formatted_shift_data['shift_a_end']}) "
                        f"and Shift B (start: {formatted_shift_data['shift_b_start']}, end: {formatted_shift_data['shift_b_end']}) "
                        "timings cannot be the same."
                    )
                )

            # Check if shift_b_start is less than shift_a_end
            if formatted_shift_data['shift_b_start'] < formatted_shift_data['shift_a_end']:
                raise HTTPException(status_code=400, detail="Shift B start time must be greater than Shift A end time.")

    # Fetch the last row data for shift_b timings if shift_c_start is provided but shift_b_start is not
    if formatted_shift_data['shift_c_start'] and not formatted_shift_data['shift_b_start']:
        last_shift = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()
        if last_shift:
            formatted_shift_data['shift_b_start'] = last_shift.shift_b_start.strftime("%Y-%m-%d %H:%M:00")
            formatted_shift_data['shift_b_end'] = last_shift.shift_b_end.strftime("%Y-%m-%d %H:%M:00")
            formatted_shift_data['shift_a_start'] = last_shift.shift_a_start.strftime("%Y-%m-%d %H:%M:00")
            formatted_shift_data['shift_a_end'] = last_shift.shift_a_end.strftime("%Y-%m-%d %H:%M:00")

            # Check if the timings match
            if (formatted_shift_data['shift_b_start'] == formatted_shift_data['shift_c_start'] and
                    formatted_shift_data['shift_b_end'] == formatted_shift_data['shift_c_end']):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Shift B (start: {formatted_shift_data['shift_b_start']}, end: {formatted_shift_data['shift_b_end']}) "
                        f"and Shift C (start: {formatted_shift_data['shift_c_start']}, end: {formatted_shift_data['shift_c_end']}) "
                        "timings cannot be the same."
                    )
                )

            # Check if shift_c_start is less than shift_b_end
            if formatted_shift_data['shift_c_start'] < formatted_shift_data['shift_b_end']:
                raise HTTPException(status_code=400,
                                    detail="Shift C start time must be greater than Shift B end time.")

    # Check if start times are in sequence: shift_b_start >= shift_a_end and shift_c_start >= shift_b_end
    if (formatted_shift_data['shift_b_start'] and formatted_shift_data['shift_a_end'] and
            formatted_shift_data['shift_b_start'] < formatted_shift_data['shift_a_end']):
        raise HTTPException(status_code=400,
                            detail="Shift B start time must be greater than or equal to Shift A end time.")

    if (formatted_shift_data['shift_c_start'] and formatted_shift_data['shift_b_end'] and
            formatted_shift_data['shift_c_start'] < formatted_shift_data['shift_b_end']):
        raise HTTPException(status_code=400,
                            detail="Shift C start time must be greater than or equal to Shift B end time.")

    db_shift_data = models.ShiftMaster(**formatted_shift_data)

    # Validate shift times
    validate_shift_times(db_shift_data)

    db.add(db_shift_data)
    db.commit()
    db.refresh(db_shift_data)
    return db_shift_data


@router.get("/get_shift_details_data/")
async def get_shift_details_data(db: Session = Depends(get_db)):
    return await get_shift_details_data_(db)


@router.get("/get_shift_data_/")
async def get_shift_data_(db: Session = Depends(get_db)):
    return await get_shift_data_(db)


@router.get("/get_current_shift_data/")
async def get_current_shift_data(db: Session = Depends(get_db)):
    return await get_current_shift_data_(db)


async def get_current_shift_data_(db: Session = Depends(get_db)):
    current_shift_data = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()

    if not current_shift_data:
        return {"shift": "No_shift_data", "time_": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")}

    now = (datetime.utcnow() + timedelta(hours=5, minutes=30)).time()

    if current_shift_data.shift_a_start and current_shift_data.shift_a_end:
        shiftAStart = current_shift_data.shift_a_start.time()
        shiftAEnd = current_shift_data.shift_a_end.time()
        if shiftAStart <= now < shiftAEnd:
            shift = 'A'
        else:
            shift = None
    else:
        shift = None

    if not shift and current_shift_data.shift_b_start and current_shift_data.shift_b_end:
        shiftBStart = current_shift_data.shift_b_start.time()
        shiftBEnd = current_shift_data.shift_b_end.time()
        if shiftBStart <= now < shiftBEnd:
            shift = 'B'

    if not shift and current_shift_data.shift_c_start and current_shift_data.shift_c_end:
        shiftCStart = current_shift_data.shift_c_start.time()
        shiftCEnd = current_shift_data.shift_c_end.time()
        if shiftCStart <= now or now< shiftCEnd:
            shift = 'C'

    if not shift:
        shift = "No_shift_data"

    time_ = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    # log.info(f"[-] shift : {shift} and time_ : {time_}")
    return {"shift": shift, "time_": time_}


@router.delete("/delete_shift/")
async def delete_shift(shift: str, db: Session = Depends(get_db)):
    # Fetch the last updated row
    current_shift_data = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()
    if not current_shift_data:
        raise HTTPException(status_code=404, detail="No shift data available")

    if shift == 'A':
        current_shift_data.shift_a_start = None
        current_shift_data.shift_a_end = None
        db.commit()
    elif shift == 'B':
        current_shift_data.shift_b_start = None
        current_shift_data.shift_b_end = None
        db.commit()
    elif shift == 'C':
        current_shift_data.shift_c_start = None
        current_shift_data.shift_c_end = None
        db.commit()
    elif shift == 'ALL_SHIFT':
        db.delete(current_shift_data)
        db.commit()
    else:
        raise HTTPException(status_code=400, detail="Invalid shift string")

    return {"detail": f"Shift {shift} data deleted successfully"}


async def get_shift_details_data_(db: Session = Depends(get_db)):
    current_shift_data = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()
    if current_shift_data:
        shift_data = {}

        if current_shift_data.shift_a_start:
            shift_data["shift_a_start"] = current_shift_data.shift_a_start.strftime("%H:%M:%S")
        if current_shift_data.shift_a_end:
            shift_data["shift_a_end"] = current_shift_data.shift_a_end.strftime("%H:%M:%S")
        if current_shift_data.shift_b_start:
            shift_data["shift_b_start"] = current_shift_data.shift_b_start.strftime("%H:%M:%S")
        if current_shift_data.shift_b_end:
            shift_data["shift_b_end"] = current_shift_data.shift_b_end.strftime("%H:%M:%S")
        if current_shift_data.shift_c_start:
            shift_data["shift_c_start"] = current_shift_data.shift_c_start.strftime("%H:%M:%S")
        if current_shift_data.shift_c_end:
            shift_data["shift_c_end"] = current_shift_data.shift_c_end.strftime("%H:%M:%S")

        if shift_data:

            return shift_data
        else:
            return {"message": "No valid shift times available."}
    else:
        return {"message": "No shift data available. Please create shift data."}


async def get_shift_data_(db: Session = Depends(get_db)):
    current_shift_data = db.query(models.ShiftMaster).order_by(models.ShiftMaster.id.desc()).first()
    if current_shift_data:
        shift_data = {}

        if current_shift_data.shift_a_start:
            shift_data["shift_a_start"] = current_shift_data.shift_a_start.strftime("%Y-%m-%d %H:%M:%S")
        if current_shift_data.shift_a_end:
            shift_data["shift_a_end"] = current_shift_data.shift_a_end.strftime("%Y-%m-%d %H:%M:%S")
        if current_shift_data.shift_b_start:
            shift_data["shift_b_start"] = current_shift_data.shift_b_start.strftime("%Y-%m-%d %H:%M:%S")
        if current_shift_data.shift_b_end:
            shift_data["shift_b_end"] = current_shift_data.shift_b_end.strftime("%Y-%m-%d %H:%M:%S")
        if current_shift_data.shift_c_start:
            shift_data["shift_c_start"] = current_shift_data.shift_c_start.strftime("%Y-%m-%d %H:%M:%S")
        if current_shift_data.shift_c_end:
            shift_data["shift_c_end"] = current_shift_data.shift_c_end.strftime("%Y-%m-%d %H:%M:%S")

        if shift_data:
            return shift_data
        else:
            return {"message": "No valid shift times available."}
    else:
        return {"message": "No shift data available. Please create shift data."}


# .............................Current Shift.....................................


async def calculate_adjusted_date(shift_a_start_str: str, time_: datetime) -> date:
    shift_a_start = datetime.strptime(shift_a_start_str, "%H:%M:%S").time()
    adjusted_datetime = time_ - timedelta(
        hours=shift_a_start.hour,
        minutes=shift_a_start.minute
    )
    return adjusted_datetime.date()


async def calculate_gen_adjusted_date(shift_g_start_str: str, time_: datetime) -> date:
    shift_g_start = datetime.strptime(shift_g_start_str, "%H:%M:%S").time()
    adjusted_datetime = time_ - timedelta(
        hours=shift_g_start.hour,
        minutes=shift_g_start.minute
    )
    return adjusted_datetime.date()

async def fetch_shift_data(db: Session):
    try:
        shift_details = await get_shift_details_data_(db=db)
        if not shift_details:
            raise HTTPException(status_code=500, detail="Failed to fetch shift details data")
        return shift_details
    finally:
        db.close()  # Close DB session if you're manually managing it

async def get_shift_(db: Session = Depends(get_db)):
    """Determine the current shift based on API response and time comparison."""
    date_ = datetime.now().date()

    shift_data = await get_shift_details_data_(db)
    if not shift_data:
        log.error("Failed to fetch shift details")
        raise HTTPException(status_code=404, detail="Shift details not found")

    SHIFT_TIMES = {
        'A': (time.fromisoformat(shift_data.get("shift_a_start", "00:00:00")),
              time.fromisoformat(shift_data.get("shift_a_end", "23:59:59"))),
        'B': (time.fromisoformat(shift_data.get("shift_b_start", "00:00:00")),
              time.fromisoformat(shift_data.get("shift_b_end", "23:59:59"))),
        'C': (time.fromisoformat(shift_data.get("shift_c_start", "00:00:00")),
              time.fromisoformat(shift_data.get("shift_c_end", "23:59:59")))
    }

    now = datetime.now().time()
    for shift, (start, end) in SHIFT_TIMES.items():
        if start <= end:
            if start <= now < end:
                return shift
        else:
            if now >= start or now < end:
                return shift

    raise HTTPException(status_code=404, detail="Current time does not fall into any defined shift")

