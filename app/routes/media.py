from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.database import UPLOADS_DIR, get_connection
from app.schemas import MediaFileOut, MediaUploadIn

router = APIRouter(prefix="/api/media", tags=["media"])

ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_BYTES = 8 * 1024 * 1024  # 8 MB


def _safe_filename(raw_name: str) -> str:
    base = Path(raw_name).name
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", Path(base).stem).strip("-").lower() or "image"
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: jpg, jpeg, png, webp, gif.",
        )
    candidate = f"{stem}{ext}"
    if (UPLOADS_DIR / candidate).exists():
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        candidate = f"{stem}-{ts}{ext}"
    return candidate


def _usage_map() -> tuple[dict[str, list[str]], dict[str, int]]:
    usage: dict[str, list[str]] = {}
    gallery_ids: dict[str, int] = {}

    def add(url: str | None, label: str) -> None:
        if not url:
            return
        usage.setdefault(url, []).append(label)

    with get_connection() as conn:
        settings_row = conn.execute("SELECT data_json FROM site_settings WHERE id = 1").fetchone()
        if settings_row:
            data = json.loads(settings_row["data_json"])
            add(data.get("logo_url"), "Logo")
            add(data.get("hero_image_url"), "Hero Photo")

        for svc in conn.execute("SELECT title, image_url FROM services").fetchall():
            add(svc["image_url"], f"Course: {svc['title']}")

        for g in conn.execute("SELECT id, image_url FROM gallery_photos").fetchall():
            add(g["image_url"], "Website Gallery")
            gallery_ids[g["image_url"]] = g["id"]

    return usage, gallery_ids


@router.get("", response_model=list[MediaFileOut])
def list_media() -> list[MediaFileOut]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    usage, gallery_ids = _usage_map()
    items: list[MediaFileOut] = []
    for path in sorted(UPLOADS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if path.is_file() and path.suffix.lower() in ALLOWED_EXTS:
            stat = path.stat()
            url = f"/uploads/{path.name}"
            items.append(
                MediaFileOut(
                    filename=path.name,
                    url=url,
                    size_bytes=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    used_in=usage.get(url, []),
                    gallery_id=gallery_ids.get(url),
                )
            )
    return items


@router.post("/upload", response_model=MediaFileOut, status_code=201)
def upload_media(payload: MediaUploadIn) -> MediaFileOut:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    raw = payload.data_base64.strip()
    if "," in raw and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]

    try:
        content = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 image payload.") from exc

    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 8 MB limit.")

    filename = _safe_filename(payload.filename)
    dest = UPLOADS_DIR / filename
    dest.write_bytes(content)
    url = f"/uploads/{filename}"
    gallery_id = None
    used_in: list[str] = []

    if payload.add_to_gallery:
        pretty_title = (
            payload.title.strip()
            if payload.title and payload.title.strip()
            else Path(payload.filename).stem.replace("-", " ").replace("_", " ").strip().title()
        )
        caption = (payload.caption or "Wintech India Photo Gallery").strip()
        with get_connection() as conn:
            max_order = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM gallery_photos"
            ).fetchone()[0]
            cur = conn.execute(
                """
                INSERT INTO gallery_photos (title, caption, image_url, sort_order)
                VALUES (?, ?, ?, ?)
                """,
                (pretty_title, caption, url, max_order + 1),
            )
            conn.commit()
            gallery_id = cur.lastrowid
            used_in = ["Website Gallery"]

    stat = dest.stat()
    return MediaFileOut(
        filename=filename,
        url=url,
        size_bytes=stat.st_size,
        modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat(),
        used_in=used_in,
        gallery_id=gallery_id,
    )


@router.delete("/{filename}", status_code=204)
def delete_media(filename: str) -> None:
    safe_name = Path(filename).name
    target = UPLOADS_DIR / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    url = f"/uploads/{safe_name}"
    with get_connection() as conn:
        conn.execute("DELETE FROM gallery_photos WHERE image_url = ?", (url,))
        conn.commit()
    target.unlink()
