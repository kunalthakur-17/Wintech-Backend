# Student application routes: submit new inquiries and manage them from the Admin panel.
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.database import get_connection
from app.schemas import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationStats,
    ApplicationStatus,
    ApplicationStatusUpdate,
)

router = APIRouter(prefix="/api/applications", tags=["applications"])


# Convert a raw database row into the API response format.
def _row_to_out(row) -> ApplicationOut:
    return ApplicationOut(
        id=row["id"],
        name=row["name"],
        fathers_name=row["fathers_name"],
        gender=row["gender"],
        phone=row["phone"],
        email=row["email"],
        address=row["address"],
        state=row["state"],
        country=row["country"],
        qualification=row["qualification"],
        applying_for=row["applying_for"],
        status=row["status"],
        notes=row["notes"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


# Save a new student admission inquiry submitted from the website's Apply Online form.
@router.post("", response_model=ApplicationOut, status_code=201)
def create_application(payload: ApplicationCreate) -> ApplicationOut:
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO applications (
                name, fathers_name, gender, phone, email,
                address, state, country, qualification, applying_for,
                status, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?)
            """,
            (
                payload.name,
                payload.fathers_name,
                payload.gender,
                payload.phone,
                payload.email,
                payload.address,
                payload.state,
                payload.country,
                payload.qualification,
                payload.applying_for,
                created_at,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return _row_to_out(row)


# Return total counts grouped by status for the Admin dashboard cards.
@router.get("/stats", response_model=ApplicationStats)
def get_application_stats() -> ApplicationStats:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) as cnt FROM applications GROUP BY status"
        ).fetchall()
    counts = {"pending": 0, "contacted": 0, "enrolled": 0, "archived": 0}
    for r in rows:
        if r["status"] in counts:
            counts[r["status"]] = r["cnt"]
    total = sum(counts.values())
    return ApplicationStats(total=total, **counts)


# List applications with optional status, course, and search text filters.
@router.get("", response_model=list[ApplicationOut])
def list_applications(
    status: Optional[ApplicationStatus] = None,
    search: Optional[str] = Query(default=None, max_length=120),
    course: Optional[str] = Query(default=None, max_length=80),
) -> list[ApplicationOut]:
    query = "SELECT * FROM applications WHERE 1=1"
    params: list[str] = []

    if status and status.strip():
        query += " AND LOWER(status) = LOWER(?)"
        params.append(status.strip())
    if course:
        query += " AND applying_for = ?"
        params.append(course)
    if search and search.strip():
        like = f"%{search.strip()}%"
        query += " AND (name LIKE ? OR phone LIKE ? OR fathers_name LIKE ?)"
        params.extend([like, like, like])

    query += " ORDER BY id DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_out(r) for r in rows]


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: int) -> ApplicationOut:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Application not found")
    return _row_to_out(row)


# Update an application's status (and optional staff notes).
@router.patch("/{application_id}/status", response_model=ApplicationOut)
def update_application_status(
    application_id: int, payload: ApplicationStatusUpdate
) -> ApplicationOut:
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Application not found")

        notes = payload.notes if payload.notes is not None else existing["notes"]
        conn.execute(
            "UPDATE applications SET status = ?, notes = ? WHERE id = ?",
            (payload.status, notes, application_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
    return _row_to_out(row)


# Permanently delete a student application by ID.
@router.delete("/{application_id}", status_code=204)
def delete_application(application_id: int) -> None:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM applications WHERE id = ?", (application_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Application not found")
