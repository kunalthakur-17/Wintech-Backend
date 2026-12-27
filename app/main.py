# Main FastAPI app: sets up database, CORS permissions, static uploads, and API routes.
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.database import UPLOADS_DIR, ensure_seed_uploads, init_db
from app.routes import applications, content, media


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


# Ensure DB and seed uploads are ready even in serverless environments where
# ASGI lifespan hooks may run lazily.
ensure_seed_uploads()
init_db()


app = FastAPI(
    title="Wintech India CMS & Admissions API",
    description="Shared FastAPI backend serving the main Wintech India website and Admin CMS.",
    version="2.0.0",
    lifespan=lifespan,
)

# Read allowed frontend URLs from env vars so Vercel and localhost can call the API.
raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174,"
        "https://wintech-website.vercel.app,"
        "https://wintech-admin-lmqr.vercel.app"
    ),
)
origins = [o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip()]
# Always keep the deployed website and admin origins allowed.
for required_origin in (
    "https://wintech-website.vercel.app",
    "https://wintech-admin-lmqr.vercel.app",
):
    if required_origin not in origins and "*" not in origins:
        origins.append(required_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve local uploaded photos at /uploads/<filename>.
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

# Connect all API route groups (content CMS, student applications, and media uploads).
app.include_router(content.router)
app.include_router(applications.router)
app.include_router(media.router)


# Simple health endpoint to verify the backend server is running.
@app.get("/api/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "wintech-india-api", "version": "2.0.0"}
