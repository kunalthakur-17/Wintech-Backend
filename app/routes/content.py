# CMS routes: public GET endpoints for the website and CRUD endpoints for the Admin panel.
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, HTTPException

from app.database import UPLOADS_DIR, _scalar, get_connection, years_active_from
from app.schemas import (
    AdminSummaryOut,
    CelebrationLinkIn,
    CelebrationLinkOut,
    CelebrationsOut,
    DemoVideoIn,
    DemoVideoOut,
    FriendIn,
    FriendOut,
    GalleryPhotoIn,
    GalleryPhotoOut,
    InstituteInfoOut,
    InstituteSettingsUpdate,
    ReasonIn,
    ReasonOut,
    ServiceIn,
    ServiceOut,
)

router = APIRouter(prefix="/api", tags=["content"])


# Pull the short video ID out of standard YouTube, youtu.be, embed, or Shorts links.
def _extract_youtube_id(url: str, provided: Optional[str]) -> Optional[str]:
    if provided and provided.strip():
        return provided.strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if "youtu.be" in host:
        return parsed.path.lstrip("/").split("/")[0] or None
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]
        m = re.search(r"/(embed|shorts)/([A-Za-z0-9_-]+)", parsed.path)
        if m:
            return m.group(2)
    return None


# Convert a database row into a ServiceOut object (parses highlights JSON into a list).
def _load_service_row(row) -> ServiceOut:
    return ServiceOut(
        id=row["id"],
        slug=row["slug"],
        title=row["title"],
        short_description=row["short_description"],
        description=row["description"],
        highlights=json.loads(row["highlights_json"]),
        image_url=row["image_url"] or None,
        icon=row["icon"],
        sort_order=row["sort_order"],
    )


# ========================
# INSTITUTE & SETTINGS
# ========================

@router.get("/institute", response_model=InstituteInfoOut)
def get_institute() -> InstituteInfoOut:
    with get_connection() as conn:
        row = conn.execute("SELECT data_json FROM site_settings WHERE id = 1").fetchone()
        data = json.loads(row["data_json"])
        reason_rows = conn.execute(
            "SELECT * FROM reasons ORDER BY sort_order ASC, id ASC"
        ).fetchall()

    reasons = [
        ReasonOut(id=r["id"], title=r["title"], detail=r["detail"], sort_order=r["sort_order"])
        for r in reason_rows
    ]
    return InstituteInfoOut(
        **data,
        years_active=years_active_from(int(data.get("founded_year", 2005))),
        reasons_to_join=reasons,
    )


@router.put("/institute", response_model=InstituteInfoOut)
def update_institute(payload: InstituteSettingsUpdate) -> InstituteInfoOut:
    cleaned_paras = [p.strip() for p in payload.about_paragraphs if p.strip()]
    if not cleaned_paras:
        raise HTTPException(status_code=400, detail="At least one About paragraph is required.")
    data = payload.model_dump()
    data["about_paragraphs"] = cleaned_paras

    with get_connection() as conn:
        conn.execute(
            "UPDATE site_settings SET data_json = ?, updated_at = ? WHERE id = 1",
            (json.dumps(data), datetime.now().isoformat()),
        )
        conn.commit()
    return get_institute()


# ========================
# REASONS TO JOIN
# ========================

@router.get("/reasons", response_model=list[ReasonOut])
def list_reasons() -> list[ReasonOut]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM reasons ORDER BY sort_order ASC, id ASC").fetchall()
    return [ReasonOut(**dict(r)) for r in rows]


@router.post("/reasons", response_model=ReasonOut, status_code=201)
def create_reason(payload: ReasonIn) -> ReasonOut:
    with get_connection() as conn:
        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM reasons").fetchone())
            sort_order = max_order + 1
        cur = conn.execute(
            "INSERT INTO reasons (title, detail, sort_order) VALUES (?, ?, ?)",
            (payload.title.strip(), payload.detail.strip(), sort_order),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM reasons WHERE id = ?", (cur.lastrowid,)).fetchone()
    return ReasonOut(**dict(row))


@router.put("/reasons/{reason_id}", response_model=ReasonOut)
def update_reason(reason_id: int, payload: ReasonIn) -> ReasonOut:
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM reasons WHERE id = ?", (reason_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Reason not found")
        conn.execute(
            "UPDATE reasons SET title = ?, detail = ?, sort_order = ? WHERE id = ?",
            (payload.title.strip(), payload.detail.strip(), payload.sort_order, reason_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM reasons WHERE id = ?", (reason_id,)).fetchone()
    return ReasonOut(**dict(row))


@router.delete("/reasons/{reason_id}", status_code=204)
def delete_reason(reason_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM reasons WHERE id = ?", (reason_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Reason not found")


# ========================
# SERVICES / COURSES
# ========================

@router.get("/services", response_model=list[ServiceOut])
def list_services() -> list[ServiceOut]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM services ORDER BY sort_order ASC, id ASC").fetchall()
    return [_load_service_row(r) for r in rows]


@router.get("/services/{slug}", response_model=ServiceOut)
def get_service(slug: str) -> ServiceOut:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM services WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Service not found")
    return _load_service_row(row)


@router.post("/services", response_model=ServiceOut, status_code=201)
def create_service(payload: ServiceIn) -> ServiceOut:
    highlights = [h.strip() for h in payload.highlights if h.strip()]
    with get_connection() as conn:
        dup = conn.execute("SELECT id FROM services WHERE slug = ?", (payload.slug,)).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail="A course with that URL slug already exists.")
        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM services").fetchone())
            sort_order = max_order + 1
        cur = conn.execute(
            """
            INSERT INTO services (
                slug, title, short_description, description,
                highlights_json, image_url, icon, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.slug.strip(),
                payload.title.strip(),
                payload.short_description.strip(),
                payload.description.strip(),
                json.dumps(highlights),
                (payload.image_url or "").strip() or None,
                payload.icon,
                sort_order,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM services WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _load_service_row(row)


@router.put("/services/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, payload: ServiceIn) -> ServiceOut:
    highlights = [h.strip() for h in payload.highlights if h.strip()]
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM services WHERE id = ?", (service_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Service not found")
        dup = conn.execute(
            "SELECT id FROM services WHERE slug = ? AND id != ?", (payload.slug, service_id)
        ).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail="Another course already uses that URL slug.")
        conn.execute(
            """
            UPDATE services
            SET slug = ?, title = ?, short_description = ?, description = ?,
                highlights_json = ?, image_url = ?, icon = ?, sort_order = ?
            WHERE id = ?
            """,
            (
                payload.slug.strip(),
                payload.title.strip(),
                payload.short_description.strip(),
                payload.description.strip(),
                json.dumps(highlights),
                (payload.image_url or "").strip() or None,
                payload.icon,
                payload.sort_order,
                service_id,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
    return _load_service_row(row)


@router.delete("/services/{service_id}", status_code=204)
def delete_service(service_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM services WHERE id = ?", (service_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Service not found")


# ========================
# DEMO VIDEOS
# ========================

@router.get("/demos", response_model=list[DemoVideoOut])
def list_demos(category: str | None = None) -> list[DemoVideoOut]:
    with get_connection() as conn:
        if category and category.strip():
            rows = conn.execute(
                "SELECT * FROM demos WHERE LOWER(category) = LOWER(?) ORDER BY sort_order ASC, id ASC",
                (category.strip(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM demos ORDER BY sort_order ASC, id ASC").fetchall()
    return [DemoVideoOut(**dict(r)) for r in rows]


@router.post("/demos", response_model=DemoVideoOut, status_code=201)
def create_demo(payload: DemoVideoIn) -> DemoVideoOut:
    platform_norm = payload.platform.strip().lower()
    yt_id = (
        _extract_youtube_id(payload.url, payload.youtube_id)
        if platform_norm == "youtube"
        else None
    )
    with get_connection() as conn:
        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM demos").fetchone())
            sort_order = max_order + 1
        cur = conn.execute(
            """
            INSERT INTO demos (title, platform, url, youtube_id, category, sort_order)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.platform,
                payload.url.strip(),
                yt_id,
                payload.category,
                sort_order,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM demos WHERE id = ?", (cur.lastrowid,)).fetchone()
    return DemoVideoOut(**dict(row))


@router.put("/demos/{demo_id}", response_model=DemoVideoOut)
def update_demo(demo_id: int, payload: DemoVideoIn) -> DemoVideoOut:
    platform_norm = payload.platform.strip().lower()
    yt_id = (
        _extract_youtube_id(payload.url, payload.youtube_id)
        if platform_norm == "youtube"
        else None
    )
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM demos WHERE id = ?", (demo_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Demo video not found")
        conn.execute(
            """
            UPDATE demos
            SET title = ?, platform = ?, url = ?, youtube_id = ?, category = ?, sort_order = ?
            WHERE id = ?
            """,
            (
                payload.title.strip(),
                payload.platform,
                payload.url.strip(),
                yt_id,
                payload.category,
                payload.sort_order,
                demo_id,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM demos WHERE id = ?", (demo_id,)).fetchone()
    return DemoVideoOut(**dict(row))


@router.delete("/demos/{demo_id}", status_code=204)
def delete_demo(demo_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM demos WHERE id = ?", (demo_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Demo video not found")


# ========================
# CELEBRATIONS & FRIENDS
# ========================

@router.get("/celebrations", response_model=CelebrationsOut)
def get_celebrations() -> CelebrationsOut:
    with get_connection() as conn:
        link_rows = conn.execute(
            "SELECT * FROM celebration_links ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        friend_rows = conn.execute(
            "SELECT * FROM friends ORDER BY sort_order ASC, id ASC"
        ).fetchall()

    items = [CelebrationLinkOut(**dict(r)) for r in link_rows]
    functions = [x for x in items if x.kind.strip().lower() == "function"]
    awards = [x for x in items if x.kind.strip().lower() == "award"]
    friend_items = [FriendOut(**dict(r)) for r in friend_rows]
    return CelebrationsOut(
        functions=functions,
        awards=awards,
        items=items,
        friends=[f.name for f in friend_items],
        friend_items=friend_items,
    )


@router.post("/celebrations/links", response_model=CelebrationLinkOut, status_code=201)
def create_celebration_link(payload: CelebrationLinkIn) -> CelebrationLinkOut:
    with get_connection() as conn:
        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM celebration_links"
            ).fetchone())
            sort_order = max_order + 1
        cur = conn.execute(
            """
            INSERT INTO celebration_links (title, kind, year_label, url, sort_order)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.kind,
                (payload.year_label or "").strip(),
                payload.url.strip(),
                sort_order,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM celebration_links WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return CelebrationLinkOut(**dict(row))


@router.put("/celebrations/links/{link_id}", response_model=CelebrationLinkOut)
def update_celebration_link(link_id: int, payload: CelebrationLinkIn) -> CelebrationLinkOut:
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM celebration_links WHERE id = ?", (link_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Celebration item not found")
        conn.execute(
            """
            UPDATE celebration_links
            SET title = ?, kind = ?, year_label = ?, url = ?, sort_order = ?
            WHERE id = ?
            """,
            (
                payload.title.strip(),
                payload.kind,
                (payload.year_label or "").strip(),
                payload.url.strip(),
                payload.sort_order,
                link_id,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM celebration_links WHERE id = ?", (link_id,)
        ).fetchone()
    return CelebrationLinkOut(**dict(row))


@router.delete("/celebrations/links/{link_id}", status_code=204)
def delete_celebration_link(link_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM celebration_links WHERE id = ?", (link_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Celebration item not found")


@router.post("/celebrations/friends", response_model=FriendOut, status_code=201)
def create_friend(payload: FriendIn) -> FriendOut:
    with get_connection() as conn:
        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM friends"
            ).fetchone())
            sort_order = max_order + 1
        cur = conn.execute(
            "INSERT INTO friends (name, sort_order) VALUES (?, ?)",
            (payload.name.strip(), sort_order),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM friends WHERE id = ?", (cur.lastrowid,)).fetchone()
    return FriendOut(**dict(row))


@router.put("/celebrations/friends/{friend_id}", response_model=FriendOut)
def update_friend(friend_id: int, payload: FriendIn) -> FriendOut:
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM friends WHERE id = ?", (friend_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Friend not found")
        conn.execute(
            "UPDATE friends SET name = ?, sort_order = ? WHERE id = ?",
            (payload.name.strip(), payload.sort_order, friend_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM friends WHERE id = ?", (friend_id,)).fetchone()
    return FriendOut(**dict(row))


@router.delete("/celebrations/friends/{friend_id}", status_code=204)
def delete_friend(friend_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM friends WHERE id = ?", (friend_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Friend not found")


# ========================
# GALLERY PHOTOS
# ========================

@router.get("/gallery", response_model=list[GalleryPhotoOut])
def list_gallery_photos() -> list[GalleryPhotoOut]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM gallery_photos ORDER BY sort_order ASC, id ASC"
        ).fetchall()
    return [GalleryPhotoOut(**dict(r)) for r in rows]


@router.post("/gallery", response_model=GalleryPhotoOut, status_code=201)
def create_gallery_photo(payload: GalleryPhotoIn) -> GalleryPhotoOut:
    url = payload.image_url.strip()
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM gallery_photos WHERE image_url = ?", (url,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE gallery_photos SET title = ?, caption = ?, sort_order = ? WHERE id = ?",
                (
                    payload.title.strip(),
                    (payload.caption or "").strip(),
                    payload.sort_order or existing["sort_order"],
                    existing["id"],
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM gallery_photos WHERE id = ?", (existing["id"],)
            ).fetchone()
            return GalleryPhotoOut(**dict(row))

        sort_order = payload.sort_order
        if sort_order == 0:
            max_order = _scalar(conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM gallery_photos"
            ).fetchone())
            sort_order = max_order + 1

        cur = conn.execute(
            "INSERT INTO gallery_photos (title, caption, image_url, sort_order) VALUES (?, ?, ?, ?)",
            (payload.title.strip(), (payload.caption or "").strip(), url, sort_order),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM gallery_photos WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return GalleryPhotoOut(**dict(row))


@router.put("/gallery/{photo_id}", response_model=GalleryPhotoOut)
def update_gallery_photo(photo_id: int, payload: GalleryPhotoIn) -> GalleryPhotoOut:
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM gallery_photos WHERE id = ?", (photo_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Gallery photo not found")
        conn.execute(
            """
            UPDATE gallery_photos
            SET title = ?, caption = ?, image_url = ?, sort_order = ?
            WHERE id = ?
            """,
            (
                payload.title.strip(),
                (payload.caption or "").strip(),
                payload.image_url.strip(),
                payload.sort_order,
                photo_id,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM gallery_photos WHERE id = ?", (photo_id,)
        ).fetchone()
    return GalleryPhotoOut(**dict(row))


@router.delete("/gallery/{photo_id}", status_code=204)
def delete_gallery_photo(photo_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM gallery_photos WHERE id = ?", (photo_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Gallery photo not found")


# ========================
# ADMIN SUMMARY
# ========================

@router.get("/admin/summary", response_model=AdminSummaryOut)
def get_admin_summary() -> AdminSummaryOut:
    with get_connection() as conn:
        app_total = _scalar(conn.execute("SELECT COUNT(*) FROM applications").fetchone())
        app_pending = _scalar(conn.execute(
            "SELECT COUNT(*) FROM applications WHERE status = 'pending'"
        ).fetchone())
        services_count = _scalar(conn.execute("SELECT COUNT(*) FROM services").fetchone())
        reasons_count = _scalar(conn.execute("SELECT COUNT(*) FROM reasons").fetchone())
        demos_count = _scalar(conn.execute("SELECT COUNT(*) FROM demos").fetchone())
        celebrations_count = _scalar(conn.execute("SELECT COUNT(*) FROM celebration_links").fetchone())
        friends_count = _scalar(conn.execute("SELECT COUNT(*) FROM friends").fetchone())
        gallery_count = _scalar(conn.execute("SELECT COUNT(*) FROM gallery_photos").fetchone())

    from app.routes.media import USE_SUPABASE_STORAGE, list_media

    if USE_SUPABASE_STORAGE:
        try:
            media_count = len(list_media())
        except Exception:
            media_count = gallery_count
    else:
        media_count = (
            len([p for p in UPLOADS_DIR.iterdir() if p.is_file()]) if UPLOADS_DIR.exists() else 0
        )
    return AdminSummaryOut(
        applications_total=app_total,
        applications_pending=app_pending,
        services_count=services_count,
        reasons_count=reasons_count,
        demos_count=demos_count,
        celebrations_count=celebrations_count,
        friends_count=friends_count,
        media_count=media_count,
        gallery_count=gallery_count,
    )
