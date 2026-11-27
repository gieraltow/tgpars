"""Command-line entry point for fetching posts and inspecting the database."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from telethon import TelegramClient

from .config import ConfigError, load_config, load_telegram_credentials
from .db import connect_db, get_stats, init_db
from .fetcher import fetch_channels


LOG_FORMAT = "%(asctime)s | %(levelname)s | %(message)s"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Telegram public channel post exporter")
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_parser = subparsers.add_parser("fetch", help="Download posts from configured channels")
    fetch_parser.add_argument("--days", type=int, help="Override the initial history depth in days")
    fetch_parser.add_argument("--channel", help="Fetch only this channel username")

    subparsers.add_parser("stats", help="Show database statistics")
    return parser


async def _run_fetch(
    db_path: str,
    channels: list[str],
    days_back: int,
    pause_between_channels_sec: float,
    pause_between_batches_sec: float,
    credentials: object,
) -> None:
    connection = connect_db(db_path)
    init_db(connection)

    client = TelegramClient(
        credentials.session_name,
        credentials.api_id,
        credentials.api_hash,
        flood_sleep_threshold=120,
        request_retries=1,
        raise_last_call_error=True,
    )
    try:
        await client.start()
        await fetch_channels(
            client=client,
            connection=connection,
            channels=channels,
            days_back=days_back,
            pause_between_channels_sec=pause_between_channels_sec,
            pause_between_batches_sec=pause_between_batches_sec,
        )
    finally:
        await client.disconnect()
        connection.close()


def _run_stats(db_path: str) -> int:
    try:
        connection = connect_db(db_path, readonly=True)
    except FileNotFoundError as error:
        logging.error("%s", error)
        return 1

    try:
        rows = get_stats(connection)
    except Exception as error:
        logging.error("Failed to read database statistics from '%s': %s", db_path, error)
        return 1
    finally:
        connection.close()

    if not rows:
        print("The database has no posts yet.")
        return 0

    print(f"Database: {Path(db_path)}")
    print(
        f"{'Channel':<30} {'Posts':>9} {'Empty text':>13} "
        f"{'Earliest date':>27} {'Latest date':>27}"
    )
    print("-" * 112)
    for row in rows:
        print(
            f"@{row['channel']:<29} {row['post_count']:>9} "
            f"{row['empty_text_count']:>13} "
            f"{(row['earliest_date'] or ''):>27} "
            f"{(row['latest_date'] or ''):>27}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config()
        if args.command == "stats":
            return _run_stats(config.db_path)

        if args.days is not None and args.days < 1:
            parser.error("--days must be an integer greater than zero")

        credentials = load_telegram_credentials()
        channels = [args.channel.lstrip("@").strip()] if args.channel else config.channels
        if not channels or not channels[0]:
            parser.error("A valid channel username was not provided.")

        asyncio.run(
            _run_fetch(
                db_path=config.db_path,
                channels=channels,
                days_back=args.days if args.days is not None else config.days_back,
                pause_between_channels_sec=config.pause_between_channels_sec,
                pause_between_batches_sec=config.pause_between_batches_sec,
                credentials=credentials,
            )
        )
        return 0
    except ConfigError as error:
        logging.error("%s", error)
        return 2
    except KeyboardInterrupt:
        logging.info("Export interrupted by user. Batches already saved remain in the database.")
        return 130
    except Exception as error:
        logging.exception("Command failed: %s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
