"""SQLite persistence helpers for raw Telegram posts."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote


POST_COLUMNS = (
    "channel_id",
    "message_id",
    "channel",
    "date",
    "text",
    "text_clean",
    "views",
    "forwards",
    "grouped_id",
    "edited_at",
    "fetched_at",
)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS posts (
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    channel TEXT NOT NULL,
    date TEXT NOT NULL,
    text TEXT,
    text_clean TEXT,
    views INTEGER,
    forwards INTEGER,
    grouped_id INTEGER,
    edited_at TEXT,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (channel_id, message_id)
)
"""

CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_posts_channel_date
ON posts (channel_id, date)
"""

INSERT_SQL = """
INSERT INTO posts (
    channel_id, message_id, channel, date, text, text_clean,
    views, forwards, grouped_id, edited_at, fetched_at
) VALUES (
    :channel_id, :message_id, :channel, :date, :text, :text_clean,
    :views, :forwards, :grouped_id, :edited_at, :fetched_at
)
ON CONFLICT(channel_id, message_id) DO NOTHING
"""


def connect_db(db_path: str | Path, readonly: bool = False) -> sqlite3.Connection:
    """Open a SQLite connection, creating the parent directory when writable."""
    path_string = str(db_path)
    if readonly:
        path = Path(path_string).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Database file '{path}' not found.")
        uri = f"file:{quote(str(path))}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
    else:
        if path_string != ":memory:":
            path = Path(path_string).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            path_string = str(path)
        connection = sqlite3.connect(path_string)
        connection.execute("PRAGMA journal_mode=WAL")

    connection.row_factory = sqlite3.Row
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    """Create the posts table and its channel/date index if needed."""
    connection.execute(CREATE_TABLE_SQL)
    connection.execute(CREATE_INDEX_SQL)
    connection.commit()


def insert_posts(connection: sqlite3.Connection, posts: Iterable[dict[str, Any]]) -> int:
    """Insert a batch atomically and return the number of newly inserted rows."""
    batch = list(posts)
    if not batch:
        return 0

    before = connection.total_changes
    try:
        connection.executemany(INSERT_SQL, batch)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return connection.total_changes - before


def get_max_message_id(connection: sqlite3.Connection, channel_id: int) -> int | None:
    """Return the greatest stored message ID for a channel, or None."""
    row = connection.execute(
        "SELECT MAX(message_id) AS max_message_id FROM posts WHERE channel_id = ?",
        (channel_id,),
    ).fetchone()
    return row[0] if row is not None else None


def get_min_message_id(connection: sqlite3.Connection, channel_id: int) -> int | None:
    """Return the smallest stored message ID for a channel, or None."""
    row = connection.execute(
        "SELECT MIN(message_id) AS min_message_id FROM posts WHERE channel_id = ?",
        (channel_id,),
    ).fetchone()
    return row[0] if row is not None else None


def get_earliest_date(connection: sqlite3.Connection, channel_id: int) -> str | None:
    """Return the earliest stored post date (ISO 8601 UTC) for a channel, or None."""
    row = connection.execute(
        "SELECT MIN(date) AS earliest_date FROM posts WHERE channel_id = ?",
        (channel_id,),
    ).fetchone()
    return row[0] if row is not None else None


def get_stats(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return per-channel counts, date bounds, and empty-text counts."""
    return connection.execute(
        """
        SELECT
            channel_id,
            channel,
            COUNT(*) AS post_count,
            MIN(date) AS earliest_date,
            MAX(date) AS latest_date,
            SUM(CASE WHEN text IS NULL OR text = '' THEN 1 ELSE 0 END) AS empty_text_count
        FROM posts
        GROUP BY channel_id, channel
        ORDER BY channel
        """
    ).fetchall()
