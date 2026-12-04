from fastapi import FastAPI
from app.database import Base, engine
from app import models
from app.routers.loss_data import router as loss_data_router
from app.routers.rework import router as rework
from app.routers.scan import router as scan
from app.routers.shift import router as shift
from app.routers.dashboard import router as dashboard
from app.routers.traceability import router as traceability




Base.metadata.create_all(bind=engine)


app = FastAPI(
    title="Heat Treatment Machine Loss Management",
    description="Excel-based machine metrics and loss management APIs",
    version="1.0.0"
)
app.include_router(shift)
app.include_router(scan)
app.include_router(traceability)
app.include_router(rework)
app.include_router(dashboard)
app.include_router(loss_data_router)



@app.get("/")
def home():
    return {
        "status": "success",
        "message": "Heat Treatment Machine API is running"
    }

@app.get("/health")
def health():

    try:

        with engine.connect():
            pass

        return {
            "status": "success",
            "database": "connected"
        }

    except Exception as e:

        return {
            "status": "error",
            "database": "disconnected",
            "detail": str(e)
        }