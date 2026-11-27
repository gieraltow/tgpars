from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

from src.converter import message_to_row


def make_message(**overrides):
    values = {
        "id": 42,
        "peer_id": SimpleNamespace(channel_id=777),
        "chat_id": -1000000000777,
        "date": datetime(2026, 3, 1, 15, 30, tzinfo=timezone(timedelta(hours=3))),
        "message": "Synthetic post text",
        "views": 120,
        "forwards": 4,
        "grouped_id": 9001,
        "edit_date": datetime(2026, 3, 1, 16, 0, tzinfo=timezone(timedelta(hours=3))),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_converter_normalizes_dates_to_utc_and_handles_none_text() -> None:
    fetched_at = datetime(2026, 3, 2, 10, 0, tzinfo=timezone(timedelta(hours=2)))
    row = message_to_row(make_message(message=None), "example_channel_one", fetched_at)

    assert row is not None
    assert row["channel_id"] == 777
    assert row["date"] == "2026-03-01T12:30:00+00:00"
    assert row["edited_at"] == "2026-03-01T13:00:00+00:00"
    assert row["fetched_at"] == "2026-03-02T08:00:00+00:00"
    assert row["text"] == ""
    assert row["text_clean"] is None


def test_converter_skips_service_messages() -> None:
    service_message_class = type("MessageService", (), {})
    service_message = service_message_class()

    row = message_to_row(
        service_message,
        "example_channel_one",
        datetime(2026, 3, 2, tzinfo=timezone.utc),
    )

    assert row is None


def test_converter_preserves_text_exactly() -> None:
    original_text = "  Hello, world!\nLink: https://example.test/a?b=1\n🌲🚀\t  "
    row = message_to_row(
        make_message(message=original_text),
        "example_channel_one",
        datetime(2026, 3, 2, tzinfo=timezone.utc),
    )

    assert row is not None
    assert row["text"] == original_text
