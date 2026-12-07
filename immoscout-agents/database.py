import sqlite3

DB_PATH = "apartments.db"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = _connect()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS listings (
            expose_id TEXT PRIMARY KEY,
            title TEXT,
            url TEXT,
            raw_text TEXT,
            status TEXT DEFAULT 'new',
            decision_reason TEXT,
            draft_message TEXT,
            notified INTEGER DEFAULT 0
        )
    """)
    # Older databases called this column "photo_verdict"
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(listings)")]
    if "photo_verdict" in columns and "decision_reason" not in columns:
        conn.execute("ALTER TABLE listings RENAME COLUMN photo_verdict TO decision_reason")
    conn.commit()
    conn.close()


def save_new_listing(expose_id: str, title: str, url: str, raw_text: str):
    conn = _connect()
    conn.execute(
        "INSERT OR IGNORE INTO listings (expose_id, title, url, raw_text, status) VALUES (?, ?, ?, ?, 'new')",
        (expose_id, title, url, raw_text),
    )
    conn.commit()
    conn.close()


def get_listing(expose_id: str) -> dict | None:
    conn = _connect()
    row = conn.execute("SELECT * FROM listings WHERE expose_id = ?", (str(expose_id),)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_listings_by_status(status: str) -> list[dict]:
    conn = _connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM listings WHERE status = ?", (status,))]
    conn.close()
    return rows


def update_decision(expose_id: str, status: str, draft_message: str = "", decision_reason: str = ""):
    conn = _connect()
    conn.execute(
        "UPDATE listings SET status = ?, draft_message = ?, decision_reason = ? WHERE expose_id = ?",
        (status, draft_message, decision_reason, str(expose_id)),
    )
    conn.commit()
    conn.close()


def get_unnotified_shortlisted() -> list[dict]:
    conn = _connect()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM listings WHERE status = 'shortlisted' AND (notified IS NULL OR notified = 0)"
    )]
    conn.close()
    return rows


def mark_as_notified(expose_ids: list[str]):
    conn = _connect()
    conn.executemany("UPDATE listings SET notified = 1 WHERE expose_id = ?", [(i,) for i in expose_ids])
    conn.commit()
    conn.close()
