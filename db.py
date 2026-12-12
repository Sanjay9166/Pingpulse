"""SQLite helpers for PingPulse."""
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS monitors (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT    NOT NULL,
    url                  TEXT    NOT NULL,
    interval_seconds     INTEGER NOT NULL DEFAULT 60,
    expected_status      INTEGER NOT NULL DEFAULT 200,
    status               TEXT    NOT NULL DEFAULT 'unknown',  -- unknown | up | down
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_checked         REAL,
    created_at           REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS checks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id  INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
    checked_at  REAL    NOT NULL,
    status_code INTEGER,
    response_ms REAL,
    ok          INTEGER NOT NULL,
    error       TEXT
);

CREATE INDEX IF NOT EXISTS idx_checks_monitor_time ON checks(monitor_id, checked_at DESC);
"""


@contextmanager
def connect(db_path):
    """Open a connection, commit on success, always close."""
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path):
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
