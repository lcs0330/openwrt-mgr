"""OpenWrt Manager - FastAPI application entry point."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from core import db
from core.config import DATA_DIR, PORT
from api import actions, backup, devices, monitor, terminal

app = FastAPI(title="OpenWrt Manager", version="1.1.0")

STATIC_DIR = Path(__file__).resolve().parent / "static"

app.include_router(devices.router)
app.include_router(monitor.router)
app.include_router(actions.router)
app.include_router(backup.router)
app.include_router(terminal.router)


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse({"ok": True, "service": "openwrt-mgr", "version": "1.1.0"})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
