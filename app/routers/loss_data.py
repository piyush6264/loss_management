from datetime import date, datetime
from io import BytesIO
from math import isfinite
from openpyxl import load_workbook
from fastapi import ( APIRouter, Depends, UploadFile, File, HTTPException, Query )
# from sqlalchemy.orm import Session
# from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy import func, case, or_
from app.database import get_db
from app.models import LossData
from app.schemas import ( LossDataResponse, UploadResponse, TopParametersResponse, TopParameterResponse )
router = APIRouter( prefix="/api/v1/loss-data", tags=["TOYO"] )

PERCENTAGE_PARAMETERS = [
    "MACHINE UTILIZATION",
    "OEE",
    "TEEP",
    "AVAILABILITY",
    "PERFORMANCE",
    "QUALITY",
    "CONTRIBUTION %"
]


def is_percentage_parameter(parameter, subparameter=None):

    parameter_name = (parameter or "").strip().upper()

    subparameter_name = (subparameter or "").strip().upper()

    if parameter_name.endswith("%"):
        return True

    if subparameter_name.endswith("%"):
        return True

    if parameter_name in PERCENTAGE_PARAMETERS:
        return True

    return False


def calculate_aggregated_value(records, parameter, subparameter=None):

    values = [
        float(record.value or 0)
        for record in records
    ]

    if not values:

        aggregation_type = ("AVG"if is_percentage_parameter(parameter, subparameter)else "SUM")
        return 0.0, aggregation_type

    if is_percentage_parameter(parameter, subparameter):
        return round(sum(values) / len(values),2), "AVG"

    return round(sum(values),2), "SUM"

PERCENTAGE_PARAMETERS = ["MACHINE UTILIZATION","OEE", "TEEP", "AVAILABILITY","PERFORMANCE","QUALITY","CONTRIBUTION %"]
SUMMARY_NAMES = ["TOTAL MANAGEMENT LOSS %","TOTAL DOWNTIME LOSS %", "TOTAL LOSSES %"]


def get_aggregation_expression():

    parameter_name = func.upper( func.trim(LossData.parameter) )
    subparameter_name = func.upper(func.trim(func.coalesce(LossData.subparameter, "")) )

    is_percentage = or_(
        parameter_name.in_(PERCENTAGE_PARAMETERS),
        func.right(parameter_name, 1) == "%",
        func.right(subparameter_name, 1) == "%"
    )

    aggregation_expression = case(
        ( is_percentage, func.avg(LossData.value) ),
        else_=func.sum(LossData.value)
    )

    aggregation_type = case((is_percentage, "AVG" ), else_="SUM")

    return aggregation_expression, aggregation_type

# =====================================================
# EXCEL PROCESSING FUNCTIONS
# =====================================================
# 1. Convert Excel date into Python date
def parse_excel_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        formats = [ "%d %m %y", "%d-%m-%y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y" ]
        for fmt in formats:
            try:
                return datetime.strptime( value.strip(), fmt ).date()
            except ValueError:
                continue
    return None
# 2. Find date header row
def find_date_header(ws):
    best_row = None
    best_dates = []
    for row in range(1, ws.max_row + 1):
        dates = []
        for col in range(1, ws.max_column + 1):
            parsed_date = parse_excel_date( ws.cell(row, col).value )
            if parsed_date:
                dates.append( (col, parsed_date) )
        if len(dates) > len(best_dates):
            best_row = row
            best_dates = dates
    if not best_row or len(best_dates) < 1:
        raise HTTPException( status_code=400, detail="Date header not found in Excel" )
    return best_row, best_dates
# 3. Convert Excel cell into numeric value
def get_numeric_value(cell):
    value = cell.value
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        if value.endswith("%"):
            value = float( value.replace("%", "").strip() )
        else:
            value = float(value)
    else:
        value = float(value)
        # Excel percentage cells store 10% as 0.10.
        # Convert it into 10.0.
        if "%" in str(cell.number_format):
            value = value * 100
    if not isfinite(value):
        raise ValueError("Invalid numeric value")
    return value
# 4. Identify Management Loss and Down Time sections
def normalize_group(value):
    if value is None:
        return None
    text = str(value).strip().upper()
    text = " ".join(text.split())
    if text in ( "MANAGMENT LOSS", "MANAGEMENT LOSS", "MANAGEMENT LOSSES", "MANAGMENT LOSSES" ):
        return "MANAGMENT LOSS"
    if text in ( "DOWN TIME", "DOWNTIME" ):
        return "DOWN TIME"
    return None
# 5. Identify parameter and subparameter
def get_excel_labels(ws, row, current_group):
    col_a = ws.cell(row, 1).value
    col_b = ws.cell(row, 2).value
    col_a_text = ( str(col_a).strip() if col_a is not None else "" )
    col_b_text = ( str(col_b).strip() if col_b is not None else "" )
    # -------------------------------------
    # MANAGEMENT LOSS / DOWN TIME
    # -------------------------------------
    group = normalize_group(col_a)
    if group:
        current_group = group
        if col_b_text:
            return ( current_group, col_b_text, current_group )
        return None, None, current_group
    # -------------------------------------
    # MERGED CATEGORY CONTINUATION
    # -------------------------------------
    if current_group and col_b_text:
        return ( current_group, col_b_text, current_group )
    # -------------------------------------
    # MACHINE METRICS
    # -------------------------------------
    if col_a_text:
        return ( col_a_text, None, None )
    # -------------------------------------
    # OTHER STANDALONE PARAMETERS
    # -------------------------------------
    if col_b_text:
        return ( col_b_text, None, None )
    return None, None, current_group
# 6. Read and process complete Excel file
async def read_excel_file(file: UploadFile):
    filename = file.filename or ""
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException( status_code=400, detail="Only .xlsx files are supported" )
    contents = await file.read()
    if not contents:
        raise HTTPException( status_code=400, detail="Excel file is empty" )
    try:
        workbook = load_workbook( BytesIO(contents), data_only=True )
        ws = workbook.active
    except Exception as e:
        raise HTTPException( status_code=400, detail=f"Unable to read Excel: {str(e)}" )
    header_row, date_columns = find_date_header(ws)
    records = []
    current_group = None
    # Read all rows after date header
    for row in range( header_row + 1, ws.max_row + 1 ):
        parameter, subparameter, current_group = ( get_excel_labels( ws, row, current_group ) )
        if not parameter:
            continue
        # Read all date columns
        for col, record_date in date_columns:
            cell = ws.cell(row, col)
            try:
                numeric_value = get_numeric_value( cell )
            except Exception as e:
                raise HTTPException( status_code=400, detail=( f"Invalid value at row {row}, " f"column {col}: {str(e)}" ) )
            # Skip only empty cells.
            # Do not skip zero values.
            if numeric_value is None:
                continue
            records.append({
                "date": record_date,
                "parameter": parameter,
                "subparameter": subparameter,
                "value": numeric_value
            })
    if not records:
        raise HTTPException( status_code=400, detail="No valid Excel records found" )
    return records
# =====================================================
# COMMON DATABASE INSERT FUNCTION
# =====================================================
def insert_records(db, records):
    db_records = [
        LossData(
            date=record["date"],
            parameter=record["parameter"],
            subparameter=record["subparameter"],
            value=record["value"]
        )
        for record in records
    ]
    db.add_all(db_records)
    return len(db_records)
# =====================================================
# COMMON DATE VALIDATION
# =====================================================
def validate_date_range(from_date, to_date):
    if from_date > to_date:
        raise HTTPException( status_code=400, detail="from_date cannot be greater than to_date" )
# =====================================================
# 1. UPLOAD EXCEL API
# =====================================================
@router.post( "/upload", response_model=UploadResponse )
async def upload_excel( file: UploadFile = File(...), db: Session = Depends(get_db) ):
    records = await read_excel_file(file)
    try:
        inserted_count = insert_records( db, records )
        db.commit()
        return UploadResponse( status="success", message="Excel uploaded successfully", inserted_records=inserted_count )
    except Exception as e:
        db.rollback()
        raise HTTPException( status_code=500, detail=f"Upload failed: {str(e)}" )
# =====================================================
# 2. UPDATE EXCEL API
# DELETE OLD DATA AND INSERT NEW DATA
# =====================================================
@router.put( "/update", response_model=UploadResponse )
async def update_excel(
    from_date: date = Query(...),
    to_date: date = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    validate_date_range( from_date, to_date )
    records = await read_excel_file(file)
    # Validate uploaded dates
    invalid_records = [ record for record in records if not ( from_date <= record["date"] <= to_date ) ]
    if invalid_records:
        raise HTTPException( status_code=400, detail=( "Excel contains dates outside " "the selected date range" ) )
    try:
        # Delete all old records within date range
        db.query(LossData).filter(
            LossData.date >= from_date,
            LossData.date <= to_date
        ).delete(
            synchronize_session=False
        )
        # Insert updated Excel records
        inserted_count = insert_records( db, records )
        # Commit both operations together
        db.commit()
        return UploadResponse(
            status="success",
            message="Excel data updated successfully",
            inserted_records=inserted_count
        )
    except Exception as e:
        db.rollback()
        raise HTTPException( status_code=500, detail=f"Update failed: {str(e)}" )
# =====================================================
# 3. GET DATA BETWEEN FROM DATE AND TO DATE
# =====================================================
@router.get( "/date-range", response_model=list[LossDataResponse] )

@router.get("/date-range")
def get_data_by_date_range(

    from_date: date = Query(...),

    to_date: date = Query(...),

    parameter: str | None = Query(None),

    subparameter: str | None = Query(None),

    db: Session = Depends(get_db)

):

    validate_date_range(from_date, to_date)

    aggregation_expression, aggregation_type = (
        get_aggregation_expression()
    )

    query = db.query(
        LossData.parameter.label("parameter"),
        LossData.subparameter.label("subparameter"),
        aggregation_expression.label("value"),
        aggregation_type.label("aggregation_type"),
        func.count(LossData.id).label("record_count")
    ).filter(
        LossData.date >= from_date,
        LossData.date <= to_date
    )

    if parameter:
        query = query.filter(
            func.upper(func.trim(LossData.parameter))
            == parameter.strip().upper()
        )

    if subparameter:
        query = query.filter(
            func.upper(func.trim(LossData.subparameter))
            == subparameter.strip().upper()
        )

    results = query.group_by(
        LossData.parameter,
        LossData.subparameter
    ).order_by(
        LossData.parameter.asc(),
        LossData.subparameter.asc().nullsfirst()
    ).all()

    return {
        "status": "success",
        "from_date": from_date,
        "to_date": to_date,
        "data": [
            {
                "parameter": row.parameter,
                "subparameter": row.subparameter,
                "value": round(float(row.value or 0), 2),
                "aggregation_type": row.aggregation_type,
                "record_count": row.record_count
            }
            for row in results
        ]
    }

# =====================================================
# 4. GET DATA FOR SINGLE DATE
# =====================================================
@router.get( "/single-date", response_model=list[LossDataResponse] )
def get_data_by_single_date(
    selected_date: date = Query(...),
    parameter: str | None = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(LossData).filter( LossData.date == selected_date )
    if parameter:
        query = query.filter( func.upper( func.trim(LossData.parameter) ) == parameter.strip().upper() )
    return query.order_by( LossData.parameter.asc(), LossData.subparameter.asc().nullsfirst() ).all()
# =====================================================
# COMMON TOP N PARAMETER FUNCTION
# =====================================================

SUMMARY_NAMES = [
    "TOTAL MANAGEMENT LOSS %",
    "TOTAL DOWNTIME LOSS %",
    "TOTAL LOSSES %"
]



def get_top_parameters(

    parameter_name: str,

    from_date: date,

    to_date: date,

    limit: int,

    db: Session

):

    validate_date_range(from_date, to_date)

    aggregation_expression, aggregation_type = (
        get_aggregation_expression()
    )

    results = db.query(
        LossData.parameter.label("parameter"),
        LossData.subparameter.label("subparameter"),
        aggregation_expression.label("value"),
        aggregation_type.label("aggregation_type"),
        func.count(LossData.id).label("record_count")
    ).filter(
        func.upper(func.trim(LossData.parameter))
        == parameter_name,
        LossData.date >= from_date,
        LossData.date <= to_date,
        LossData.subparameter.isnot(None),
        func.upper(
            func.trim(LossData.subparameter)
        ).notin_(SUMMARY_NAMES)
    ).group_by(
        LossData.parameter,
        LossData.subparameter
    ).order_by(
        aggregation_expression.desc(),
        LossData.subparameter.asc()
    ).limit(limit).all()

    return {
        "status": "success",
        "parameter": parameter_name,
        "from_date": from_date,
        "to_date": to_date,
        "requested_count": limit,
        "total_parameters": len(results),
        "data": [
            {
                "parameter": row.parameter,
                "subparameter": row.subparameter,
                "value": round(float(row.value or 0), 2),
                "aggregation_type": row.aggregation_type,
                "record_count": row.record_count
            }
            for row in results
        ]
    }


# =====================================================
# 5. TOP N MANAGEMENT LOSS
# =====================================================
@router.get( "/top-management-loss", response_model=TopParametersResponse )
def get_top_management_loss(
    from_date: date = Query(...),
    to_date: date = Query(...),
    limit: int = Query(
        5,
        ge=1,
        le=100
    ),
    db: Session = Depends(get_db)
):
    return get_top_parameters(
        parameter_name="MANAGMENT LOSS",
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        db=db
    )
# =====================================================
# 6. TOP N DOWNTIME
# =====================================================
@router.get( "/top-downtime", response_model=TopParametersResponse )
def get_top_downtime(
    from_date: date = Query(...),
    to_date: date = Query(...),
    limit: int = Query(
        5,
        ge=1,
        le=100
    ),
    db: Session = Depends(get_db)
):
    return get_top_parameters( parameter_name="DOWN TIME", from_date=from_date, to_date=to_date, limit=limit, db=db )
# =====================================================
# 7. DELETE DATA BY DATE RANGE
# =====================================================
@router.delete("/date-range")
def delete_data_by_date_range(
    from_date: date = Query(...),
    to_date: date = Query(...),
    db: Session = Depends(get_db)
):
    validate_date_range( from_date, to_date )
    try:
        deleted_count = db.query(
            LossData
        ).filter(
            LossData.date >= from_date,
            LossData.date <= to_date
        ).delete(
            synchronize_session=False
        )
        db.commit()
        return { "status": "success", "message": "Records deleted successfully", "deleted_records": deleted_count }
    except Exception as e:
        db.rollback()
        raise HTTPException( status_code=500, detail=f"Delete failed: {str(e)}" )
# =====================================================
# 8. DELETE SINGLE RECORD
# =====================================================
@router.delete("/{record_id}")
def delete_single_record( record_id: int, db: Session = Depends(get_db) ):
    record = db.query(LossData).filter( LossData.id == record_id ).first()
    if not record:
        raise HTTPException( status_code=404, detail="Record not found" )
    try:
        db.delete(record)
        db.commit()
        return { "status": "success", "message": "Record deleted successfully", "deleted_id": record_id }
    except Exception as e:
        db.rollback()
        raise HTTPException( status_code=500, detail=f"Delete failed: {str(e)}" )


@router.get("/summary")
def get_loss_summary(

    from_date: date,

    to_date: date,

    parameter: str = None,

    subparameter: str = None,

    db: Session = Depends(get_db)

):

    if from_date > to_date:

        raise HTTPException(
            status_code=400,
            detail="from_date cannot be greater than to_date"
        )

    if subparameter and not parameter:

        raise HTTPException(
            status_code=400,
            detail="Parameter is required when subparameter is selected"
        )

    base_query = db.query(LossData).filter(

        LossData.date >= from_date,

        LossData.date <= to_date

    )

    if parameter:

        base_query = base_query.filter(

            func.upper(
                func.trim(LossData.parameter)
            ) == parameter.strip().upper()

        )

    if subparameter:

        base_query = base_query.filter(

            func.upper(
                func.trim(LossData.subparameter)
            ) == subparameter.strip().upper()

        )

    records = base_query.all()

    # -----------------------------------------
    # CASE 1: SPECIFIC SUBPARAMETER
    # -----------------------------------------

    if subparameter:

        total_value, aggregation_type = (
            calculate_aggregated_value(
                records,
                parameter,
                subparameter
            )
        )

        return {

            "status": "success",

            "from_date": from_date,

            "to_date": to_date,

            "parameter": parameter,

            "subparameter": subparameter,

            "total_value": total_value,

            "aggregation_type": aggregation_type,

            "record_count": len(records)

        }

    # -----------------------------------------
    # CASE 2: GROUP RECORDS BY PARAMETER
    # -----------------------------------------

    grouped = {}

    for record in records:

        param_name = record.parameter

        if param_name not in grouped:

            grouped[param_name] = {
                "parameter": param_name,
                "records": [],
                "subparameters": {}
            }

        if record.subparameter:

            sub_name = record.subparameter

            if sub_name not in grouped[param_name]["subparameters"]:

                grouped[param_name]["subparameters"][sub_name] = []

            grouped[param_name]["subparameters"][sub_name].append(
                record
            )

        else:

            grouped[param_name]["records"].append(
                record
            )

    # -----------------------------------------
    # CASE 3: CALCULATE PARAMETER VALUES
    # -----------------------------------------

    parameters = []

    for param in grouped.values():

        param_name = param["parameter"]

        subparameter_results = []

        # Calculate every subparameter separately

        for sub_name, sub_records in param["subparameters"].items():

            value, aggregation_type = (
                calculate_aggregated_value(
                    sub_records,
                    param_name,
                    sub_name
                )
            )

            subparameter_results.append({

                "subparameter": sub_name,

                "total_value": value,

                "aggregation_type": aggregation_type,

                "record_count": len(sub_records)

            })

        # Calculate standalone parameter
        # such as OEE, TEEP and TOTAL PRODUCTION.

        if param["records"]:

            total_value, aggregation_type = (
                calculate_aggregated_value(
                    param["records"],
                    param_name
                )
            )

        else:

            # For Management Loss and Down Time,
            # use their explicit total percentage row
            # as the parent parameter total.

            total_name = None

            if param_name.strip().upper() == "MANAGMENT LOSS":

                total_name = "TOTAL MANAGEMENT LOSS %"

            elif param_name.strip().upper() == "DOWN TIME":

                total_name = "TOTAL DOWNTIME LOSS %"

            total_record = next(
                (
                    item for item in subparameter_results
                    if item["subparameter"].strip().upper() == total_name
                ),
                None
            ) if total_name else None

            if total_record:

                total_value = total_record["total_value"]

                aggregation_type = "AVG"

            else:

                # Fallback: sum individual aggregated
                # subparameter values.

                total_value = round(
                    sum(
                        item["total_value"]
                        for item in subparameter_results
                    ),
                    2
                )

                aggregation_type = "SUM_OF_AGGREGATES"

        parameters.append({

            "parameter": param_name,

            "total_value": total_value,

            "aggregation_type": aggregation_type,

            "subparameters": subparameter_results

        })

    # -----------------------------------------
    # CASE 4: FINAL RESPONSE
    # -----------------------------------------

    return {

        "status": "success",

        "from_date": from_date,

        "to_date": to_date,

        # Different units cannot be added together.
        "total_value": None,

        "parameters": parameters

    }
