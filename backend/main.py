"""
FastAPI application entry point.
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.database import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Initialising database...")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    await init_db()
    logger.info("Database ready. Upload dir: %s", settings.upload_dir)

    # Seed sample data if DB is fresh
    from backend.database import AsyncSessionLocal
    from backend.repositories.vendor_repo import seed_sample_data
    async with AsyncSessionLocal() as db:
        await seed_sample_data(db)

    # Recover any in-flight invoices from a previous crash/restart
    from backend.workflow.processor import recover_unfinished_invoices
    recovered = await recover_unfinished_invoices()
    if recovered:
        logger.info("Recovered %d unfinished invoice(s) on startup.", len(recovered))

    yield
    # Shutdown
    logger.info("Shutting down...")


app = FastAPI(
    title="Invoice Processing System",
    description="AI-powered AP invoice processing with explainable decisions.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
from backend.api.invoices import router as invoices_router
from backend.api.review import router as review_router
from backend.api.dashboard import router as dashboard_router
from backend.api.vendors import router as vendors_router

app.include_router(invoices_router, prefix="/api/v1")
app.include_router(review_router, prefix="/api/v1")
app.include_router(dashboard_router, prefix="/api/v1")
app.include_router(vendors_router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}


# Serve built React frontend in production / Docker when frontend/dist exists
_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    _ASSETS_DIR = _FRONTEND_DIST / "assets"
    if _ASSETS_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="frontend-assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))
