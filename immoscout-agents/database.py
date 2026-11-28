import sqlite3

DB_PATH = "apartments.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS listings (
            expose_id TEXT PRIMARY KEY,
            title TEXT,
            url TEXT,
            raw_text TEXT,
            image_urls TEXT,
            translated_text TEXT,
            red_flags TEXT,
            photo_verdict TEXT,
            status TEXT DEFAULT 'new',
            draft_message TEXT,
            notified INTEGER DEFAULT 0
        )
    """)
    # Safe migrations if upgrading an existing database
    for col, col_type in [
        ("image_urls", "TEXT"),
        ("photo_verdict", "TEXT"),
        ("notified", "INTEGER DEFAULT 0"),
    ]:
        try:
            c.execute(f"ALTER TABLE listings ADD COLUMN {col} {col_type}")
        except sqlite3.OperationalError:
            pass
    conn.commit()
    conn.close()

def save_new_listing(expose_id: str, title: str, url: str, raw_text: str, image_urls: str = "[]"):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        INSERT OR IGNORE INTO listings (expose_id, title, url, raw_text, image_urls, status)
        VALUES (?, ?, ?, ?, ?, 'new')
    """, (expose_id, title, url, raw_text, image_urls))
    conn.commit()
    conn.close()

def get_listings_by_status(status: str) -> list[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM listings WHERE status = ?", (status,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def update_translation(expose_id: str, translated_text: str, red_flags: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        UPDATE listings
        SET translated_text = ?, red_flags = ?, status = 'translated'
        WHERE expose_id = ?
    """, (translated_text, red_flags, expose_id))
    conn.commit()
    conn.close()

def update_decision(expose_id: str, status: str, draft_message: str = "", photo_verdict: str = ""):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        UPDATE listings
        SET status = ?, draft_message = ?, photo_verdict = ?
        WHERE expose_id = ?
    """, (status, draft_message, photo_verdict, expose_id))
    conn.commit()
    conn.close()

def get_unnotified_shortlisted() -> list[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM listings WHERE status = 'shortlisted' AND (notified IS NULL OR notified = 0)")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def mark_as_notified(expose_ids: list[str]):
    if not expose_ids:
        return
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.executemany("UPDATE listings SET notified = 1 WHERE expose_id = ?", [(i,) for i in expose_ids])
    conn.commit()
    conn.close()
