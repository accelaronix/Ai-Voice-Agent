import logging
from fastapi import FastAPI

# Suppress repetitive HTTP polling access logs (e.g. GET /leads 200 OK) from the terminal
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

from app.database.db import Base, engine
from app.api.leads import router as leads_router
from app.scheduler.call_scheduler import scheduler
from app.voice.websocket import router as voice_router
from app.api.calls import router as calls_router
from app.api.plivo import router as plivo_router

import app.database.models


Base.metadata.create_all(bind=engine)


app = FastAPI(
    title="AI Voice Agent"
)


app.include_router(leads_router)
app.include_router(calls_router)
app.include_router(voice_router)
app.include_router(plivo_router)

@app.on_event("startup")
def startup_event():
    if not scheduler.running:
        scheduler.start()


import os
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# Ensure recordings directory exists and mount static route
recordings_dir = os.path.join(os.path.dirname(__file__), "recordings")
os.makedirs(recordings_dir, exist_ok=True)
app.mount("/recordings", StaticFiles(directory=recordings_dir), name="recordings")

@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/orangeFinance_dashboard", response_class=HTMLResponse)
@app.get("/orange", response_class=HTMLResponse)
@app.get("/orange-dashboard", response_class=HTMLResponse)
def get_orange_dashboard():
    orange_path = os.path.join(os.path.dirname(__file__), "app", "templates", "orangeFinance_dashboard.html")
    if os.path.exists(orange_path):
        with open(orange_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Orange Finance Dashboard not found</h1>", status_code=404)


# @app.get("/", response_class=HTMLResponse)
# @app.get("/dashboard", response_class=HTMLResponse)
@app.get("/HealthMug", response_class=HTMLResponse)
@app.get("/healthmug", response_class=HTMLResponse)
@app.get("/HealthMug_dashboard", response_class=HTMLResponse)
def get_healthmug_dashboard():
    dashboard_path = os.path.join(os.path.dirname(__file__), "app", "templates", "HealthMug.html")
    if os.path.exists(dashboard_path):
        with open(dashboard_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>HealthMug Dashboard not found</h1>", status_code=404)


@app.get("/snapdeal", response_class=HTMLResponse)
def get_snapdeal_dashboard():
    snapdeal_path = os.path.join(os.path.dirname(__file__), "app", "templates", "dashboard.html")
    if os.path.exists(snapdeal_path):
        with open(snapdeal_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Snapdeal Dashboard not found</h1>", status_code=404)