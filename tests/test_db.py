import sqlite3

from src.db import get_max_message_id, init_db, insert_posts


def make_row(message_id: int, channel_id: int = 123) -> dict:
    return {
        "channel_id": channel_id,
        "message_id": message_id,
        "channel": "example_channel_one",
        "date": "2026-01-01T12:00:00+00:00",
        "text": "Synthetic test post",
        "text_clean": None,
        "views": 10,
        "forwards": 2,
        "grouped_id": None,
        "edited_at": None,
        "fetched_at": "2026-01-02T12:00:00+00:00",
    }


def test_duplicate_insert_is_ignored() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        init_db(connection)

        assert insert_posts(connection, [make_row(1)]) == 1
        assert insert_posts(connection, [make_row(1)]) == 0
        count = connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        assert count == 1
    finally:
        connection.close()


def test_get_max_message_id_for_empty_and_populated_channel() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        init_db(connection)
        assert get_max_message_id(connection, 123) is None

        insert_posts(connection, [make_row(5), make_row(12), make_row(3, channel_id=456)])
        assert get_max_message_id(connection, 123) == 12
        assert get_max_message_id(connection, 456) == 3
    finally:
        connection.close()
