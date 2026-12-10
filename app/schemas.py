from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict


# --------------------------------------------------
# Loss Data Schemas
# --------------------------------------------------

class LossDataResponse(BaseModel):
    id: int
    date: date
    parameter: str
    subparameter: Optional[str] = None
    value: float
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TopParameterResponse(BaseModel):
    parameter: str
    subparameter: str
    value: float
    aggregation_type: str
    record_count: int


class UploadResponse(BaseModel):
    status: str
    message: str
    inserted_records: int


class TopParametersResponse(BaseModel):
    status: str
    parameter: str
    from_date: date
    to_date: date
    requested_count: int
    total_parameters: int
    data: list[TopParameterResponse]


# --------------------------------------------------
# Shift Schemas
# --------------------------------------------------

class ShiftEnum(str, Enum):
    A = "A"
    B = "B"
    C = "C"
    ALL_SHIFT = "ALL_SHIFT"


class ShiftMasterBase(BaseModel):
    shift_a_start: Optional[datetime] = None
    shift_b_start: Optional[datetime] = None
    shift_c_start: Optional[datetime] = None
    shift_a_end: Optional[datetime] = None
    shift_b_end: Optional[datetime] = None
    shift_c_end: Optional[datetime] = None


class ShiftMasterCreate(ShiftMasterBase):
    pass


class ShiftMaster(ShiftMasterBase):
    id: int

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------
# Scan Schemas
# --------------------------------------------------

class ScanRequest(BaseModel):
    qr_code: str
    scan_type: str
    line: str
    station_name: str
    operator_name: Optional[str] = None
    is_replaced: bool = False


class ClearScanRequest(BaseModel):
    line: str
    station_name: str
    operator_name: Optional[str] = None


# --------------------------------------------------
# Traceability Schemas
# --------------------------------------------------

class TraceabilityBase(BaseModel):
    shift: str
    date_: Optional[date] = None
    time_: Optional[datetime] = None
    engine_qr: str
    throttle_qr: Optional[str] = None
    throttle_scan_time: Optional[datetime] = None
    line: str
    station_name: str
    operator_name: str
    status: str
    is_replaced: bool = False


class TraceabilityResponse(TraceabilityBase):
    id: int
    # uuid: str

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------
# Scan Log Schemas
# --------------------------------------------------

class ScanLogBase(BaseModel):
    shift: str
    date_: Optional[date] = None
    time_: Optional[datetime] = None
    line: str
    station_name: str
    operator_name: str
    engine_qr: str
    throttle_qr: Optional[str] = None
    event_type: str


class ScanLogResponse(ScanLogBase):
    id: int
    # uuid: str

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------
# Rework Schema
# --------------------------------------------------

class ReplaceRequest(BaseModel):
    engine_qr: str
    new_throttle_qr: str
    rejection_reason: str
    line: str
    station_name: str = "STATION-1"
    operator_name: Optional[str] = None
