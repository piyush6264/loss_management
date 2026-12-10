from sqlalchemy import Column, Integer, String, Date, Float, DateTime, Boolean, Text, JSON, Index, VARCHAR
from datetime import datetime
from sqlalchemy.sql import func
from app.database import Base


class LossData(Base):
    __tablename__ = "loss_data"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False, index=True)
    parameter = Column(String(255), nullable=False, index=True)
    subparameter = Column(String(255), nullable=True)
    value = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class ShiftMaster(Base):
    __tablename__ = "shift_master"

    id = Column(Integer, primary_key=True, )
    shift_a_start = Column(DateTime, default=None, nullable=True)
    shift_b_start = Column(DateTime, default=None, nullable=True)
    shift_c_start = Column(DateTime, default=None, nullable=True)
    shift_a_end = Column(DateTime, default=None, nullable=True)
    shift_b_end = Column(DateTime, default=None, nullable=True)
    shift_c_end = Column(DateTime, default=None, nullable=True)


class Traceability(Base):
    __tablename__ = "traceability"

    id = Column(Integer, primary_key=True)
    uuid = Column(VARCHAR(50),unique=True,nullable=False )
    shift=Column(String(255),nullable=False)
    date_ =Column(Date)
    time_ = Column(DateTime(timezone=False))
    engine_qr = Column(String(255), nullable=False)
    throttle_qr = Column(String(255), nullable=True)
    throttle_scan_time = Column(DateTime, nullable=True)
    line = Column(String(255), nullable=False)
    station_name = Column(String(255), nullable=False)
    operator_name = Column(String(255), nullable=False)
    status = Column(String(255), nullable=False)
    is_replaced = Column(Boolean, nullable=False, default=False)



class ScanLog(Base):
    __tablename__ = "scan_logs"

    id = Column(Integer, primary_key=True)
    uuid = Column(VARCHAR(50),unique=True,nullable=False )
    shift = Column(String(255),nullable=False)
    date_ =Column(Date)
    time_ = Column(DateTime(timezone=False))
    line = Column(String(255), nullable=False)
    station_name = Column(String(255), nullable=False)
    operator_name = Column(String(255), nullable=False)
    engine_qr = Column(String(255), nullable=False)
    throttle_qr = Column(String(255), nullable=True)
    event_type = Column(String(255), nullable=False)


