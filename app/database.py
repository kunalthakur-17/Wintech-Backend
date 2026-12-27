# Database setup: uses PostgreSQL when DATABASE_URL is set, otherwise SQLite.
# Also seeds default Wintech India content the first time the app starts.
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

BACKEND_ROOT = Path(__file__).resolve().parent.parent
IS_VERCEL = bool(os.getenv("VERCEL")) or not os.access(BACKEND_ROOT, os.W_OK)
SEED_UPLOADS_DIR = BACKEND_ROOT / "uploads"

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))

# Serverless / Vercel deployment directories are read-only; use /tmp automatically.
DEFAULT_DB = Path("/tmp/wintech.db") if IS_VERCEL else (BACKEND_ROOT / "wintech.db")
DEFAULT_UPLOADS = Path("/tmp/wintech-uploads") if IS_VERCEL else SEED_UPLOADS_DIR

DB_PATH = Path(os.getenv("WINTECH_DB_PATH", DEFAULT_DB))
UPLOADS_DIR = Path(os.getenv("WINTECH_UPLOADS_DIR", DEFAULT_UPLOADS))


class _PgCursorAdapter:
    """Wraps a psycopg cursor so existing sqlite-style `.lastrowid` & `.fetchone()` work identically."""

    def __init__(self, cur: Any, lastrowid: Any = None) -> None:
        self._cur = cur
        self.lastrowid = lastrowid
        self.rowcount = cur.rowcount

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cur.fetchall()


class _PgConnectionAdapter:
    """Thin adapter letting existing `?` parameterized SQL run unchanged on PostgreSQL."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    @staticmethod
    def _translate(sql: str) -> tuple[str, bool]:
        out = sql.replace("?", "%s")
        # Keep LIKE case-insensitive like SQLite
        out = re.sub(r"\bLIKE\b", "ILIKE", out)
        # Translate SQLite INSERT OR IGNORE -> Postgres ON CONFLICT DO NOTHING
        is_ignore = False
        if re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", out, flags=re.IGNORECASE):
            out = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", out, flags=re.IGNORECASE)
            if "ON CONFLICT" not in out.upper():
                out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
            is_ignore = True

        wants_id = (
            not is_ignore
            and bool(re.match(r"^\s*INSERT\s+INTO\b", out, flags=re.IGNORECASE))
            and "RETURNING" not in out.upper()
            and "SITE_SETTINGS" not in out.upper()
        )
        if wants_id:
            out = out.rstrip().rstrip(";") + " RETURNING id"
        return out, wants_id

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _PgCursorAdapter:
        pg_sql, wants_id = self._translate(sql)
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params))
        lastrowid = None
        if wants_id:
            row = cur.fetchone()
            if row:
                lastrowid = row["id"]
        return _PgCursorAdapter(cur, lastrowid=lastrowid)

    def executescript(self, script: str) -> None:
        cur = self._conn.cursor()
        for statement in script.split(";"):
            stmt = statement.strip()
            if not stmt:
                continue
            stmt = stmt.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
            cur.execute(stmt)

    def commit(self) -> None:
        self._conn.commit()


# Copy the two default Wintech India photos into the active uploads folder if missing.
def ensure_seed_uploads() -> None:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    if SEED_UPLOADS_DIR.exists() and UPLOADS_DIR.resolve() != SEED_UPLOADS_DIR.resolve():
        for src in SEED_UPLOADS_DIR.iterdir():
            if src.is_file():
                dest = UPLOADS_DIR / src.name
                if not dest.exists():
                    try:
                        shutil.copy2(src, dest)
                    except OSError:
                        pass


# Open a database connection (Postgres or SQLite) and always close it cleanly.
@contextmanager
def get_connection() -> Iterator[Any]:
    if USE_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        conn = psycopg.connect(url, row_factory=dict_row)
        try:
            yield _PgConnectionAdapter(conn)
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()


DEFAULT_INSTITUTE: dict[str, Any] = {
    "name": "Wintech India",
    "tagline": "Best English Learning Institute in Palampur",
    "hero_headline": "Speak English With Confidence & Clarity",
    "hero_subtitle": (
        "Founded in January 2005 by Mr. Pradeep Jamwal, Wintech India builds a welcoming, "
        "energetic environment for spoken English, grammar, interview preparation, and "
        "personality development in Palampur."
    ),
    "founded_year": 2005,
    "founded_label": "January 2005",
    "founder": "Mr. Pradeep Jamwal",
    "founder_role": "Founder & Managing Director",
    "city": "Palampur",
    "state": "Himachal Pradesh",
    "country": "India",
    "mission": "Build a wonderful environment among the people regarding English.",
    "about_paragraphs": [
        (
            "Wintech India is a dedicated English learning institute founded in January 2005 "
            "by Mr. Pradeep Jamwal, Managing Director, with the mission to build a welcoming "
            "and inspiring environment for learning English."
        ),
        (
            "Situated in Palampur city of Himachal Pradesh, Wintech India has been providing "
            "high-standard language education for over two decades—helping students, job seekers, "
            "and professionals speak English fluently, build lasting confidence, and develop a "
            "positive attitude."
        ),
    ],
    "logo_url": "/uploads/wintech-logo.jpg",
    "hero_image_url": "/uploads/wintech-stage-event.jpg",
    "facebook_url": "https://www.facebook.com/Wintech-India-Palampur-1594246254141179/",
    "intro_video_url": "https://drive.google.com/open?id=1bqLNHj6ZyHT4h33xvT48NAypQ-lu6WKU",
    "prospectus_url": "https://drive.google.com/open?id=1CetyoF4hKNCg-EKwZFP5VjxX3FNsVwc0",
    "prospectus_video_url": "https://drive.google.com/open?id=1uSU2NDmOhstE56Z4qpdwi11lbVoX473j",
    "phone": "",
    "email": "",
    "address": "Palampur, Himachal Pradesh, India",
    "timings": "",
}

DEFAULT_REASONS: list[tuple[str, str]] = [
    (
        "Fluent Spoken English",
        "Structured daily practice designed to help you think and speak naturally in English.",
    ),
    (
        "Confidence Building",
        "A supportive stage environment that helps you overcome hesitation and nervousness.",
    ),
    (
        "Personality Development",
        "Holistic grooming covering body language, communication etiquette, and a positive mindset.",
    ),
    (
        "Interactive Activity Rounds",
        "Hands-on questioning rounds, lecture rounds, group discussions, and mock interviews.",
    ),
    (
        "Interview Readiness",
        "Focused preparation to answer confidently and clear academic or career interviews.",
    ),
    (
        "Broader Knowledge",
        "Sessions that build general awareness, critical thinking, and communication clarity alongside English.",
    ),
    (
        "Equal Opportunity",
        "Every student gets a fair chance to participate in every round, activity, and stage presentation.",
    ),
    (
        "Supportive Faculty",
        "Friendly, dedicated mentors committed to turning good into better and better into best.",
    ),
    (
        "Future-Ready Platform",
        "A practical space to transform yourself and prepare for higher studies and professional life.",
    ),
    (
        "Learn With Enjoyment",
        "Discover your own strengths through celebrations, peer learning, and engaging classroom sessions.",
    ),
]

DEFAULT_SERVICES: list[dict[str, Any]] = [
    {
        "slug": "english-speaking-classes",
        "title": "English Speaking Classes",
        "short_description": "Practical conversation training to speak fluent, natural English with confidence.",
        "description": (
            "Our flagship English speaking program focuses on real-world fluency rather than rote "
            "memorization. Through daily conversations, pronunciation practice, questioning rounds, "
            "and stage lectures, students move past hesitation and start expressing their thoughts "
            "clearly in everyday and professional situations."
        ),
        "highlights": [
            "Daily speaking practice and vocabulary building",
            "Pronunciation, tone, and clarity coaching",
            "Questioning rounds and impromptu lecture rounds",
            "Supportive environment for beginners and intermediate learners",
        ],
        "image_url": "/uploads/wintech-stage-event.jpg",
        "icon": "mic",
    },
    {
        "slug": "grammar-classes",
        "title": "Grammar Classes",
        "short_description": "Clear, structured fundamentals of English grammar for accurate speaking and writing.",
        "description": (
            "Strong grammar gives your English lasting precision. This course breaks down tenses, "
            "sentence structure, parts of speech, prepositions, and common errors into simple, "
            "easy-to-apply lessons so students can speak and write accurately across school, college, "
            "and workplace settings."
        ),
        "highlights": [
            "Core tenses, sentence formation, and voice/narration",
            "Common error correction for spoken and written English",
            "Practical exercises connected directly to daily conversation",
            "Ideal foundation for academic exams and competitive tests",
        ],
        "image_url": None,
        "icon": "book",
    },
    {
        "slug": "interview-preparations",
        "title": "Interview Preparations",
        "short_description": "Mock interviews, group discussions, and confidence strategies to clear job interviews.",
        "description": (
            "Prepare to walk into any interview room calm, articulate, and ready. Students practice "
            "real interview questions, self-introductions, group discussions, and panel interactions "
            "with constructive feedback designed to highlight strengths and eliminate nervousness."
        ),
        "highlights": [
            "One-on-one mock interview rounds with feedback",
            "Crafting confident self-introductions and answers",
            "Structured group discussion (GD) practice",
            "Handling nerves, eye contact, and professional etiquette",
        ],
        "image_url": None,
        "icon": "briefcase",
    },
    {
        "slug": "personality-development",
        "title": "Personality Development",
        "short_description": "Build self-belief, positive attitude, body language, and public speaking presence.",
        "description": (
            "True communication goes beyond words. Our personality development sessions help students "
            "discover their strengths, overcome stage fear, carry confident body language, and cultivate "
            "a positive outlook that shines in classrooms, workplaces, and social gatherings."
        ),
        "highlights": [
            "Public speaking and stage confidence activities",
            "Positive mindset, goal setting, and self-awareness",
            "Body language, posture, and active listening skills",
            "Leadership and teamwork through group activities",
        ],
        "image_url": None,
        "icon": "sparkles",
    },
]

DEFAULT_DEMOS: list[dict[str, Any]] = [
    {
        "title": "Learn Speaking English in This Way",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=RT2pcCASm-4",
        "youtube_id": "RT2pcCASm-4",
        "category": "lesson",
    },
    {
        "title": "Friends, You Know English",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=4R0HEUbqMtc",
        "youtube_id": "4R0HEUbqMtc",
        "category": "lesson",
    },
    {
        "title": "How to Increase Your Memory?",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=d7WubMRDFZw",
        "youtube_id": "d7WubMRDFZw",
        "category": "lesson",
    },
    {
        "title": "Learning English Is Easier Than Hindi",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=F4gNaSDCrNk",
        "youtube_id": "F4gNaSDCrNk",
        "category": "lesson",
    },
    {
        "title": "Do You Know Why You Get Nervous?",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=56halWGhAbk",
        "youtube_id": "56halWGhAbk",
        "category": "lesson",
    },
    {
        "title": "Anyone Can Learn and Speak English",
        "platform": "youtube",
        "url": "https://www.youtube.com/watch?v=BMsFH1zRmmA",
        "youtube_id": "BMsFH1zRmmA",
        "category": "lesson",
    },
    {
        "title": "Amit Kumar Dogra Sharing His Interview Experience",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1928139944085140/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "Friends, I Am Enjoying My Course",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1942864135946054/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "Hello Friends — Student Message",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1946150202284114/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "Best Utilization of My Holidays — Love You Wintech India",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1974684789430655/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "Jerry Goswami Sharing His Course Experience",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1930968647135603/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "I Had a Great Time at Wintech India",
        "platform": "facebook",
        "url": "https://www.facebook.com/1594246254141179/videos/1940709862828148/",
        "youtube_id": None,
        "category": "testimonial",
    },
    {
        "title": "Join Us — Wintech India Invitation",
        "platform": "facebook",
        "url": "https://www.facebook.com/100008686470524/videos/vb.100008686470524/1393638604269009/?type=2&video_source=user_video_tab",
        "youtube_id": None,
        "category": "testimonial",
    },
]

DEFAULT_CELEBRATION_LINKS: list[dict[str, Any]] = [
    {
        "title": "Teacher's Day Celebrations",
        "kind": "function",
        "year_label": "Event Photos",
        "url": "https://www.facebook.com/wintechindiaplp/photos/a.1594256207473517/2241929486039516/?type=3&theater",
    },
    {
        "title": "72nd Independence Day Celebrations",
        "kind": "function",
        "year_label": "Event Video",
        "url": "https://www.facebook.com/1594246254141179/videos/1133223520164537/",
    },
    {
        "title": "Special Award Winner — 2017–2018",
        "kind": "award",
        "year_label": "2017–2018",
        "url": "https://www.facebook.com/1594246254141179/photos/a.1594256207473517/2154139394818526/?type=3&theater",
    },
    {
        "title": "Special Award Winners — 2016–2017",
        "kind": "award",
        "year_label": "2016–2017",
        "url": "https://www.facebook.com/photo.php?fbid=1667577833541750&set=t.100003056050848&type=3&theater",
    },
]

DEFAULT_FRIENDS: list[str] = [
    "Amit Kumar Dogra",
    "Neelam Choudhary",
    "Shivani Verma",
    "Rinu Sapahia",
    "Amit Kumar (Bhuana)",
    "Amit Kumar (Delhi)",
    "Ramneesh Verma",
    "Monika Dogra",
    "Sujata Kapoor",
    "Rakesh Verma",
    "Reeta",
    "Kamini",
    "Jerry Goswami",
    "Akanksha Verma",
    "Suraj Singh Rawat",
    "Indu Verma",
    "Anuradha",
    "Anil Sharma",
    "Desh Raj",
    "Kajal Dhiman",
    "Shanu Katoch",
    "Rishav Minhas",
    "Sanjeev Thakur",
    "Vijay Kaundal",
    "Umesh",
    "Sarika",
    "Hansraj",
    "Anuradha Jasrotia",
    "Navjeet Sunny Singh",
]


def years_active_from(founded_year: int) -> int:
    return max(1, datetime.now().year - founded_year)


# Helper to read the first column from either a dict row (Postgres) or tuple row (SQLite).
def _scalar(row: Any) -> int:
    if isinstance(row, dict):
        return int(next(iter(row.values())))
    return int(row[0])


# Create all database tables if needed and fill them with starter data on first run.
def init_db() -> None:
    if not USE_POSTGRES:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    ensure_seed_uploads()

    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                fathers_name TEXT NOT NULL,
                gender TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT,
                address TEXT NOT NULL,
                state TEXT NOT NULL,
                country TEXT NOT NULL,
                qualification TEXT NOT NULL,
                applying_for TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS site_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                data_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reasons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                detail TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS services (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                short_description TEXT NOT NULL,
                description TEXT NOT NULL,
                highlights_json TEXT NOT NULL,
                image_url TEXT,
                icon TEXT NOT NULL DEFAULT 'mic',
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS demos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                platform TEXT NOT NULL,
                url TEXT NOT NULL,
                youtube_id TEXT,
                category TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS celebration_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                kind TEXT NOT NULL,
                year_label TEXT,
                url TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS friends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS gallery_photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                caption TEXT NOT NULL DEFAULT '',
                image_url TEXT NOT NULL UNIQUE,
                sort_order INTEGER NOT NULL DEFAULT 0
            );
            """
        )

        if not conn.execute("SELECT 1 FROM site_settings WHERE id = 1").fetchone():
            conn.execute(
                "INSERT INTO site_settings (id, data_json, updated_at) VALUES (1, ?, ?)",
                (json.dumps(DEFAULT_INSTITUTE), datetime.now().isoformat()),
            )

        if _scalar(conn.execute("SELECT COUNT(*) FROM reasons").fetchone()) == 0:
            for idx, (title, detail) in enumerate(DEFAULT_REASONS, start=1):
                conn.execute(
                    "INSERT INTO reasons (title, detail, sort_order) VALUES (?, ?, ?)",
                    (title, detail, idx),
                )

        if _scalar(conn.execute("SELECT COUNT(*) FROM services").fetchone()) == 0:
            for idx, s in enumerate(DEFAULT_SERVICES, start=1):
                conn.execute(
                    """
                    INSERT INTO services (
                        slug, title, short_description, description,
                        highlights_json, image_url, icon, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s["slug"],
                        s["title"],
                        s["short_description"],
                        s["description"],
                        json.dumps(s["highlights"]),
                        s["image_url"],
                        s["icon"],
                        idx,
                    ),
                )

        if _scalar(conn.execute("SELECT COUNT(*) FROM demos").fetchone()) == 0:
            for idx, d in enumerate(DEFAULT_DEMOS, start=1):
                conn.execute(
                    """
                    INSERT INTO demos (title, platform, url, youtube_id, category, sort_order)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (d["title"], d["platform"], d["url"], d["youtube_id"], d["category"], idx),
                )

        if _scalar(conn.execute("SELECT COUNT(*) FROM celebration_links").fetchone()) == 0:
            for idx, c in enumerate(DEFAULT_CELEBRATION_LINKS, start=1):
                conn.execute(
                    """
                    INSERT INTO celebration_links (title, kind, year_label, url, sort_order)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (c["title"], c["kind"], c["year_label"], c["url"], idx),
                )

        if _scalar(conn.execute("SELECT COUNT(*) FROM friends").fetchone()) == 0:
            for idx, name in enumerate(DEFAULT_FRIENDS, start=1):
                conn.execute(
                    "INSERT INTO friends (name, sort_order) VALUES (?, ?)",
                    (name, idx),
                )

        if _scalar(conn.execute("SELECT COUNT(*) FROM gallery_photos").fetchone()) == 0:
            defaults = [
                (
                    "Stage Welcome Celebration — Palampur",
                    "Students and faculty celebrating together on stage at Wintech India",
                    "/uploads/wintech-stage-event.jpg",
                    1,
                ),
                (
                    "Official Institute Emblem",
                    "Wintech India English Speaking Institute (Est. 2005)",
                    "/uploads/wintech-logo.jpg",
                    2,
                ),
            ]
            for title, caption, url, order in defaults:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO gallery_photos (title, caption, image_url, sort_order)
                    VALUES (?, ?, ?, ?)
                    """,
                    (title, caption, url, order),
                )

        # Auto-include any local uploaded images in non-Postgres mode
        if not USE_POSTGRES and UPLOADS_DIR.exists():
            allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
            next_order = (
                _scalar(conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM gallery_photos").fetchone())
                + 1
            )
            for path in sorted(UPLOADS_DIR.iterdir(), key=lambda p: p.stat().st_mtime):
                if path.is_file() and path.suffix.lower() in allowed:
                    url = f"/uploads/{path.name}"
                    exists = conn.execute(
                        "SELECT 1 FROM gallery_photos WHERE image_url = ?", (url,)
                    ).fetchone()
                    if not exists:
                        pretty_title = path.stem.replace("-", " ").replace("_", " ").strip().title()
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO gallery_photos (title, caption, image_url, sort_order)
                            VALUES (?, ?, ?, ?)
                            """,
                            (pretty_title, "Wintech India Photo Gallery", url, next_order),
                        )
                        next_order += 1

        conn.commit()
