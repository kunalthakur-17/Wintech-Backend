# Media routes: upload, list, and delete real photos.
# Uses Supabase Storage when env vars are configured, otherwise saves to local uploads/.
from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.database import UPLOADS_DIR, get_connection
from app.schemas import MediaFileOut, MediaUploadIn

router = APIRouter(prefix="/api/media", tags=["media"])

ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_BYTES = 8 * 1024 * 1024  # 8 MB

SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    or os.getenv("SUPABASE_KEY")
    or ""
).strip()
SUPABASE_BUCKET = (os.getenv("SUPABASE_STORAGE_BUCKET") or "wintech-media").strip()
USE_SUPABASE_STORAGE = bool(SUPABASE_URL and SUPABASE_KEY)


# Sanitize uploaded filenames, check image extension, and avoid overwriting existing files.
def _safe_filename(raw_name: str, existing_names: set[str] | None = None) -> str:
    base = Path(raw_name).name
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", Path(base).stem).strip("-").lower() or "image"
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: jpg, jpeg, png, webp, gif.",
        )
    candidate = f"{stem}{ext}"
    exists = (
        candidate in existing_names
        if existing_names is not None
        else (UPLOADS_DIR / candidate).exists()
    )
    if exists:
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        candidate = f"{stem}-{ts}{ext}"
    return candidate


def _supabase_request(method: str, path: str, body: bytes | None = None, content_type: str | None = None) -> bytes:
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
    }
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(
        f"{SUPABASE_URL}{path}",
        data=body,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(
            status_code=502,
            detail=f"Supabase storage error ({exc.code}): {detail[:200]}",
        ) from exc


def _supabase_public_url(filename: str) -> str:
    return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{filename}"


# Build a map showing where each image URL is currently used (Logo, Hero, Courses, Gallery).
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
    usage, gallery_ids = _usage_map()
    items: list[MediaFileOut] = []

    # Always include the two bundled seed assets when using Supabase Storage too
    if USE_SUPABASE_STORAGE:
        for seed_name in ("wintech-logo.jpg", "wintech-stage-event.jpg"):
            seed_url = f"/uploads/{seed_name}"
            seed_path = UPLOADS_DIR / seed_name
            size = seed_path.stat().st_size if seed_path.exists() else 0
            items.append(
                MediaFileOut(
                    filename=seed_name,
                    url=seed_url,
                    size_bytes=size,
                    modified_at=datetime.now().isoformat(),
                    used_in=usage.get(seed_url, []),
                    gallery_id=gallery_ids.get(seed_url),
                )
            )

        raw = _supabase_request(
            "POST",
            f"/storage/v1/object/list/{SUPABASE_BUCKET}",
            body=json.dumps({"prefix": "", "limit": 200, "sortBy": {"column": "created_at", "order": "desc"}}).encode(),
            content_type="application/json",
        )
        for obj in json.loads(raw or b"[]"):
            name = obj.get("name") or ""
            if not name or Path(name).suffix.lower() not in ALLOWED_EXTS:
                continue
            url = _supabase_public_url(name)
            meta = obj.get("metadata") or {}
            items.append(
                MediaFileOut(
                    filename=name,
                    url=url,
                    size_bytes=int(meta.get("size") or 0),
                    modified_at=obj.get("updated_at") or obj.get("created_at") or datetime.now().isoformat(),
                    used_in=usage.get(url, []),
                    gallery_id=gallery_ids.get(url),
                )
            )
        return items

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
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

    if USE_SUPABASE_STORAGE:
        filename = _safe_filename(payload.filename, existing_names=set())
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        filename = f"{Path(filename).stem}-{ts}{Path(filename).suffix}"
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        _supabase_request(
            "POST",
            f"/storage/v1/object/{SUPABASE_BUCKET}/{filename}",
            body=content,
            content_type=mime,
        )
        url = _supabase_public_url(filename)
        size_bytes = len(content)
        modified_at = datetime.now().isoformat()
    else:
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        filename = _safe_filename(payload.filename)
        dest = UPLOADS_DIR / filename
        dest.write_bytes(content)
        url = f"/uploads/{filename}"
        stat = dest.stat()
        size_bytes = stat.st_size
        modified_at = datetime.fromtimestamp(stat.st_mtime).isoformat()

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
            row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) AS mx FROM gallery_photos").fetchone()
            max_order = int(row["mx"]) if isinstance(row, dict) else int(row[0])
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

    return MediaFileOut(
        filename=filename,
        url=url,
        size_bytes=size_bytes,
        modified_at=modified_at,
        used_in=used_in,
        gallery_id=gallery_id,
    )


@router.delete("/{filename}", status_code=204)
def delete_media(filename: str) -> None:
    safe_name = Path(filename).name
    if USE_SUPABASE_STORAGE:
        if safe_name in {"wintech-logo.jpg", "wintech-stage-event.jpg"}:
            raise HTTPException(status_code=400, detail="Default seed images cannot be deleted from cloud storage.")
        url = _supabase_public_url(safe_name)
        _supabase_request(
            "DELETE",
            f"/storage/v1/object/{SUPABASE_BUCKET}/{safe_name}",
        )
        with get_connection() as conn:
            conn.execute("DELETE FROM gallery_photos WHERE image_url = ?", (url,))
            conn.commit()
        return

    target = UPLOADS_DIR / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    url = f"/uploads/{safe_name}"
    with get_connection() as conn:
        conn.execute("DELETE FROM gallery_photos WHERE image_url = ?", (url,))
        conn.commit()
    target.unlink()
