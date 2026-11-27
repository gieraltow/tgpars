"""Pure conversion from Telethon messages to database-ready dictionaries."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

try:
    from telethon.tl.types import MessageService
except ImportError:  # Keep the pure converter importable in lightweight test environments.
    MessageService = None


def _is_service_message(message: Any) -> bool:
    """Identify Telegram service messages without relying on network state."""
    is_telethon_service = MessageService is not None and isinstance(message, MessageService)
    return is_telethon_service or type(message).__name__ == "MessageService"


def _to_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def message_to_row(
    message: Any,
    channel: str,
    fetched_at: datetime,
) -> dict[str, Any] | None:
    """Convert a regular Telethon message into a posts row.

    Service messages are intentionally excluded. Message text is otherwise
    preserved exactly, including whitespace, links, punctuation, and emoji.
    """
    if _is_service_message(message):
        return None

    message_text = getattr(message, "message", None)
    return {
        "channel_id": int(message.peer_id.channel_id)
        if getattr(message, "peer_id", None) is not None
        and getattr(message.peer_id, "channel_id", None) is not None
        else int(message.chat_id),
        "message_id": int(message.id),
        "channel": channel,
        "date": _to_utc_iso(message.date),
        "text": "" if message_text is None else message_text,
        "text_clean": None,
        "views": getattr(message, "views", None),
        "forwards": getattr(message, "forwards", None),
        "grouped_id": getattr(message, "grouped_id", None),
        "edited_at": _to_utc_iso(getattr(message, "edit_date", None)),
        "fetched_at": _to_utc_iso(fetched_at),
    }
