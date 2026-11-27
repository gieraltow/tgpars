"""Telegram channel history downloader with resumable SQLite batches."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from telethon.errors import FloodWaitError, RpcCallFailError, ServerError

from .converter import message_to_row
from .db import get_earliest_date, get_max_message_id, get_min_message_id, insert_posts

logger = logging.getLogger(__name__)

BATCH_SIZE = 200
MAX_NETWORK_ATTEMPTS = 3
FLOOD_WAIT_MARGIN_SEC = 1
NETWORK_ERRORS = (OSError, asyncio.TimeoutError, ServerError, RpcCallFailError)


@dataclass
class ChannelStats:
    channel: str
    channel_id: int | None = None
    scanned: int = 0
    inserted: int = 0
    skipped_service: int = 0
    pause_seconds: float = 0.0
    status: str = "ok"


@dataclass
class FetchSummary:
    channels: list[ChannelStats] = field(default_factory=list)
    interrupted: bool = False

    @property
    def scanned(self) -> int:
        return sum(item.scanned for item in self.channels)

    @property
    def inserted(self) -> int:
        return sum(item.inserted for item in self.channels)

    @property
    def skipped_service(self) -> int:
        return sum(item.skipped_service for item in self.channels)

    @property
    def pause_seconds(self) -> float:
        return sum(item.pause_seconds for item in self.channels)


async def _tracked_sleep(seconds: float, stats: ChannelStats, reason: str) -> None:
    if seconds <= 0:
        return
    logger.info("Channel %s: sleeping %.1f s (%s).", stats.channel, seconds, reason)
    started_at = time.monotonic()
    try:
        await asyncio.sleep(seconds)
    finally:
        stats.pause_seconds += time.monotonic() - started_at


def _is_network_error(error: BaseException) -> bool:
    return isinstance(error, NETWORK_ERRORS)


async def _get_entity_with_retries(client: Any, username: str, stats: ChannelStats) -> Any | None:
    attempt = 0
    while attempt < MAX_NETWORK_ATTEMPTS:
        try:
            return await client.get_entity(username)
        except FloodWaitError as error:
            wait_seconds = float(error.seconds) + FLOOD_WAIT_MARGIN_SEC
            logger.warning(
                "Telegram rate-limited the request for %s. Waiting %.1f s.",
                username,
                wait_seconds,
            )
            await _tracked_sleep(wait_seconds, stats, "FloodWait")
        except Exception as error:
            if not _is_network_error(error):
                logger.warning("Channel @%s is unavailable: %s", username, error)
                return None
            attempt += 1
            if attempt >= MAX_NETWORK_ATTEMPTS:
                logger.warning(
                    "Could not resolve channel @%s after %d attempts: %s",
                    username,
                    attempt,
                    error,
                )
                return None
            delay = float(2 ** (attempt - 1))
            logger.warning(
                "Network error while resolving @%s (%d/%d): %s. Retrying in %.1f s.",
                username,
                attempt,
                MAX_NETWORK_ATTEMPTS,
                error,
                delay,
            )
            await _tracked_sleep(delay, stats, "network retry")
    return None


async def _scan(
    client: Any,
    connection: Any,
    entity: Any,
    username: str,
    stats: ChannelStats,
    *,
    reverse: bool,
    start_offset: int,
    cutoff: datetime | None,
    pause_between_batches_sec: float,
    batch_size: int,
) -> bool:
    """Scan one direction of a channel's history and persist it in batches.

    reverse=True walks oldest -> newest starting after ``start_offset``;
    reverse=False walks newest -> oldest starting before ``start_offset``
    (0 means from the very top) and stops at ``cutoff``. Walking in one
    direction keeps the stored message-id range contiguous even if the run
    is interrupted. Returns True if the scan completed, False if it was
    aborted by errors.
    """
    batch: list[dict[str, Any]] = []
    last_seen_message_id = start_offset
    network_failures = 0
    completed = False

    def flush_batch() -> None:
        if not batch:
            return
        stats.inserted += insert_posts(connection, batch)
        batch.clear()

    try:
        while True:
            iterator_kwargs: dict[str, Any] = {"wait_time": 1, "reverse": reverse}
            if last_seen_message_id:
                iterator_kwargs["offset_id"] = last_seen_message_id

            try:
                async for message in client.iter_messages(entity, **iterator_kwargs):
                    stats.scanned += 1
                    last_seen_message_id = int(message.id)
                    network_failures = 0

                    message_date = getattr(message, "date", None)
                    if cutoff is not None and message_date is not None:
                        if message_date.tzinfo is None:
                            message_date = message_date.replace(tzinfo=timezone.utc)
                        if message_date.astimezone(timezone.utc) < cutoff:
                            break

                    row = message_to_row(
                        message,
                        channel=username,
                        fetched_at=datetime.now(timezone.utc),
                    )
                    if row is None:
                        stats.skipped_service += 1
                        continue

                    batch.append(row)
                    if len(batch) >= batch_size:
                        flush_batch()
                        await _tracked_sleep(
                            pause_between_batches_sec,
                            stats,
                            "between batches",
                        )

                completed = True
                break
            except FloodWaitError as error:
                wait_seconds = float(error.seconds) + FLOOD_WAIT_MARGIN_SEC
                logger.warning(
                    "FloodWait for @%s: waiting %.1f s; resuming from message_id=%s.",
                    username,
                    wait_seconds,
                    last_seen_message_id or "start",
                )
                await _tracked_sleep(wait_seconds, stats, "FloodWait")
                continue
            except Exception as error:
                if not _is_network_error(error):
                    logger.warning("Error while reading @%s: %s", username, error)
                    stats.status = "partial"
                    break

                network_failures += 1
                if network_failures >= MAX_NETWORK_ATTEMPTS:
                    logger.warning(
                        "Skipping @%s after %d network errors: %s",
                        username,
                        network_failures,
                        error,
                    )
                    stats.status = "partial"
                    break

                delay = float(2 ** (network_failures - 1))
                logger.warning(
                    "Network error while reading @%s (%d/%d): %s. "
                    "Retrying from message_id=%s in %.1f s.",
                    username,
                    network_failures,
                    MAX_NETWORK_ATTEMPTS,
                    error,
                    last_seen_message_id or "start",
                    delay,
                )
                await _tracked_sleep(delay, stats, "network retry")
    finally:
        flush_batch()
    return completed


def _history_reaches_cutoff(earliest_date: str | None, cutoff: datetime) -> bool:
    """True if the oldest stored post is already at or before the cutoff."""
    if earliest_date is None:
        return False
    earliest = datetime.fromisoformat(earliest_date)
    if earliest.tzinfo is None:
        earliest = earliest.replace(tzinfo=timezone.utc)
    return earliest <= cutoff


async def _fetch_channel(
    client: Any,
    connection: Any,
    username: str,
    days_back: int,
    pause_between_batches_sec: float,
    batch_size: int,
    stats: ChannelStats,
) -> None:
    entity = await _get_entity_with_retries(client, username, stats)
    if entity is None:
        stats.status = "unavailable"
        return

    stats.channel_id = int(entity.id)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    max_message_id = get_max_message_id(connection, stats.channel_id)
    min_message_id = get_min_message_id(connection, stats.channel_id)
    earliest_date = get_earliest_date(connection, stats.channel_id)
    common = {
        "pause_between_batches_sec": pause_between_batches_sec,
        "batch_size": batch_size,
    }

    # Pass 1: posts newer than what we already have, oldest -> newest, so the
    # stored id range only ever grows without holes.
    if max_message_id is not None:
        logger.info("Channel @%s: fetching new messages after id=%d.", username, max_message_id)
        finished = await _scan(
            client, connection, entity, username, stats,
            reverse=True, start_offset=max_message_id, cutoff=None, **common,
        )
        if not finished:
            return

    # Pass 2: older history, newest -> oldest, until the cutoff. Skipped when
    # the stored history already reaches back far enough.
    if min_message_id is None or not _history_reaches_cutoff(earliest_date, cutoff):
        if min_message_id is not None:
            logger.info(
                "Channel @%s: backfilling older history below id=%d.", username, min_message_id
            )
        await _scan(
            client, connection, entity, username, stats,
            reverse=False, start_offset=min_message_id or 0, cutoff=cutoff, **common,
        )


def _log_channel_stats(stats: ChannelStats) -> None:
    logger.info(
        "Channel @%s: scanned=%d, inserted=%d, service skipped=%d, "
        "paused=%.1f s, status=%s.",
        stats.channel,
        stats.scanned,
        stats.inserted,
        stats.skipped_service,
        stats.pause_seconds,
        stats.status,
    )


async def fetch_channels(
    client: Any,
    connection: Any,
    channels: list[str],
    days_back: int = 30,
    pause_between_channels_sec: float = 3.0,
    pause_between_batches_sec: float = 0.5,
    batch_size: int = BATCH_SIZE,
) -> FetchSummary:
    """Fetch configured public channels and persist posts in bounded batches."""
    summary = FetchSummary()

    try:
        for index, username in enumerate(channels):
            stats = ChannelStats(channel=username)
            summary.channels.append(stats)
            try:
                await _fetch_channel(
                    client=client,
                    connection=connection,
                    username=username,
                    days_back=days_back,
                    pause_between_batches_sec=pause_between_batches_sec,
                    batch_size=batch_size,
                    stats=stats,
                )
            except asyncio.CancelledError:
                summary.interrupted = True
                stats.status = "interrupted"
                logger.info("Stop requested. The current batch has been saved.")
                _log_channel_stats(stats)
                break
            except Exception:
                stats.status = "error"
                logger.exception("Unexpected error while processing @%s.", username)

            if index < len(channels) - 1 and pause_between_channels_sec > 0:
                await _tracked_sleep(
                    pause_between_channels_sec,
                    stats,
                    "between channels",
                )
            _log_channel_stats(stats)
    except asyncio.CancelledError:
        summary.interrupted = True
        logger.info("Stop requested during a pause. Data already saved is intact.")
        if summary.channels:
            _log_channel_stats(summary.channels[-1])

    logger.info(
        "Total: scanned=%d, inserted=%d, service skipped=%d, paused=%.1f s.%s",
        summary.scanned,
        summary.inserted,
        summary.skipped_service,
        summary.pause_seconds,
        " (stopped by user)" if summary.interrupted else "",
    )
    return summary
