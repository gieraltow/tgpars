"""Fetcher resume tests on a fake Telethon client (no network)."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.db import init_db
from src.fetcher import fetch_channels

NOW = datetime.now(timezone.utc)
TOTAL = 600  # 20 posts/day for 30 days
MESSAGES = [
    SimpleNamespace(
        id=i,
        peer_id=SimpleNamespace(channel_id=777),
        date=NOW - timedelta(hours=(TOTAL - i) * 1.2),
        message=f"post {i}",
        views=1,
        forwards=0,
        grouped_id=None,
        edit_date=None,
    )
    for i in range(TOTAL, 0, -1)  # newest -> oldest, like Telegram
]


class FakeClient:
    """Mimics iter_messages: newest->oldest, or oldest->newest with reverse=True
    (offset_id is exclusive in both directions, as in Telethon)."""

    def __init__(self, top: int = TOTAL, die_after: int | None = None) -> None:
        self.top, self.die_after, self.served = top, die_after, 0

    async def get_entity(self, username):
        return SimpleNamespace(id=777)

    async def iter_messages(self, entity, offset_id=0, wait_time=None, reverse=False):
        sequence = [m for m in MESSAGES if m.id <= self.top]
        if reverse:
            sequence.reverse()
        for message in sequence:
            if offset_id and (message.id <= offset_id if reverse else message.id >= offset_id):
                continue
            if self.die_after is not None and self.served >= self.die_after:
                raise OSError("connection lost")
            self.served += 1
            yield message


def run(client, db, days=30):
    asyncio.run(
        fetch_channels(
            client, db, ["chan"], days_back=days,
            pause_between_channels_sec=0, pause_between_batches_sec=0, batch_size=50,
        )
    )


def make_db():
    db = sqlite3.connect(":memory:")
    init_db(db)
    return db


def ids(db):
    return [r[0] for r in db.execute("SELECT message_id FROM posts ORDER BY 1")]


def test_rerun_adds_nothing() -> None:
    db = make_db()
    run(FakeClient(), db)
    run(FakeClient(), db)
    assert ids(db) == list(range(1, TOTAL + 1))


def test_interrupted_first_run_is_backfilled_on_next_run() -> None:
    db = make_db()
    run(FakeClient(die_after=275), db)
    assert 0 < len(ids(db)) < TOTAL
    run(FakeClient(), db)
    assert ids(db) == list(range(1, TOTAL + 1))


def test_wider_window_loads_older_history() -> None:
    db = make_db()
    run(FakeClient(), db, days=10)
    assert len(ids(db)) < TOTAL
    run(FakeClient(), db, days=30)
    assert ids(db) == list(range(1, TOTAL + 1))


def test_interrupted_catch_up_leaves_no_gap() -> None:
    db = make_db()
    run(FakeClient(top=300), db)
    run(FakeClient(die_after=100), db)
    run(FakeClient(), db)
    assert ids(db) == list(range(1, TOTAL + 1))
