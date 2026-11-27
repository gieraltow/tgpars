# telegram-channel-exporter

**English** | [Русский](README.ru.md)

A Python command-line tool that exports posts from public Telegram channels into a local SQLite database. It authenticates through a regular user account via Telethon, can resume a download where it left off, and never modifies the original message text.

## Features

- Initial download of the last `days_back` days of channel history.
- Incremental updates on repeated runs.
- Duplicate protection by the `(channel_id, message_id)` pair.
- Keeps media-only posts (their `text` is stored as an empty string).
- Skips Telegram service messages.
- Batched SQLite writes; the current batch is saved on a clean Ctrl+C.
- Per-channel statistics without touching the database.

Texts are stored as-is: links, emoji, whitespace, line breaks and ad fragments are preserved exactly as in the original message. The `text_clean` column is always created as `NULL` and is reserved for a separate processing step.

## Requirements

- Python 3.11 or newer.
- A Telegram account that can read the chosen public channels.
- An API ID and API Hash from [my.telegram.org](https://my.telegram.org).

## Installation

Clone the repository and enter its directory:

```bash
git clone <repository-url>
cd telegram-channel-exporter
```

Create a virtual environment and install the dependencies:

```bash
python -m venv .venv
source .venv/bin/activate       # macOS / Linux
# .venv\Scripts\activate      # Windows

pip install -r requirements.txt
```

## Getting an API ID and API Hash

1. Open [https://my.telegram.org](https://my.telegram.org) and sign in with the phone number linked to your Telegram account.
2. Go to **API development tools**.
3. Create an application. Any reasonable title and short description will do.
4. On the application page, find your `api_id` and `api_hash`.
5. Never publish these values or commit them to Git.

Create a local `.env` from the template:

```bash
cp .env.example .env
```

Fill in `TG_API_ID` and `TG_API_HASH`. `TG_SESSION_NAME` is optional and defaults to `news_session`.

## Configuring channels

Copy the example YAML configuration:

```bash
cp config.example.yaml config.yaml
```

List the public channel usernames under `channels`, without the `@` sign. For example, for `https://t.me/some_channel` use `some_channel`.

`config.yaml` options:

| Option | Default | Description |
|---|---:|---|
| `channels` | — | List of channel usernames without `@` |
| `days_back` | `30` | How many days of history to download |
| `db_path` | `data/posts.sqlite` | Path to the SQLite database |
| `pause_between_channels_sec` | `3` | Pause between channels |
| `pause_between_batches_sec` | `0.5` | Pause after each full batch is written |

`config.yaml` is ignored by Git and must not be committed.

## First run and authorization

Run:

```bash
python -m src.cli fetch
```

On the first run Telethon asks for your phone number and then for the confirmation code sent by Telegram. If two-step verification is enabled, it may also ask for your password. After a successful login Telethon creates a local session file (`news_session.session` by default), so you normally don't need to enter the code again.

The session file grants access to your account: never share or publish it. It is listed in `.gitignore` together with the session journal.

## Commands

Download all channels from `config.yaml`:

```bash
python -m src.cli fetch
```

Download a single channel:

```bash
python -m src.cli fetch --channel some_channel
```

Override the history depth:

```bash
python -m src.cli fetch --days 7
```

Both options can be combined:

```bash
python -m src.cli fetch --channel some_channel --days 14
```

Show statistics for the stored data:

```bash
python -m src.cli stats
```

`stats` opens an existing database in read-only mode and shows, for each channel, the number of posts, the date range and the number of posts with empty text.

## How repeated runs work

The tool always keeps one contiguous range of a channel's messages in the database and extends it in both directions, so an interruption at any moment leaves no gaps:

1. **New posts.** If the channel is already in the database, the tool fetches messages newer than the highest stored `message_id`, walking from oldest to newest.
2. **Older history.** If the earliest stored message is newer than `days_back` days ago (the first download was interrupted, or you increased `days_back`), the tool walks back from the oldest stored message until it reaches the `days_back` boundary.

Inserts rely on the primary key and `ON CONFLICT ... DO NOTHING`, so existing rows are never overwritten (post edits and updated view counts are not picked up).

Data is written in batches of 200 messages per transaction. If the process is interrupted, completed transactions stay in the database, and the batch in progress is flushed on a clean Ctrl+C. The next run continues without creating duplicates.

For short FloodWait delays Telethon sleeps automatically. For longer ones the tool logs the duration, waits for the time Telegram requested plus a small margin, and continues. Temporary network errors are retried a limited number of times; an unavailable channel does not stop the others from being processed.

## The `posts` table

| Column | Type | Purpose |
|---|---|---|
| `channel_id` | INTEGER NOT NULL | Numeric channel ID |
| `message_id` | INTEGER NOT NULL | Message ID within the channel |
| `channel` | TEXT NOT NULL | Channel username without `@` |
| `date` | TEXT NOT NULL | Publication time, ISO 8601 UTC |
| `text` | TEXT | Original text, unchanged; `''` for posts without text |
| `text_clean` | TEXT | Reserved for a separate cleaning step, currently `NULL` |
| `views` | INTEGER | View count at the time of export |
| `forwards` | INTEGER | Forward count at the time of export |
| `grouped_id` | INTEGER | Album ID if the message belongs to an album |
| `edited_at` | TEXT | Last edit time, ISO 8601 UTC |
| `fetched_at` | TEXT NOT NULL | Time the row was fetched by the tool, ISO 8601 UTC |

Primary key: `(channel_id, message_id)`. An index on `(channel_id, date)` is also created. The tool creates no other tables or columns.

## Limitations and notes

- Telegram may rate-limit frequent requests. Avoid running many parallel exports or sharply increasing the request rate without need.
- `views` and `forwards` are a snapshot at export time, not final values: they may change later.
- For unavailable, private or nonexistent channels a warning is printed and the tool moves on to the next channel.
- The tool collects the history available to your user account. A public username alone does not guarantee that every message is accessible.
- Log and CLI messages are currently in Russian.
- **Do not publish exported texts or media publicly without checking the rights and terms of use.** Posts may be protected by copyright and other rights of the channel owners. Use the data in compliance with applicable law and Telegram's terms.

## Project structure

```text
requirements.txt
.gitignore
.env.example
config.example.yaml
src/
  __init__.py
  config.py
  db.py
  converter.py
  fetcher.py
  cli.py
tests/
  test_db.py
  test_converter.py
  test_fetcher.py
README.md       # English
README.ru.md    # Русский
```

## Tests

The tests do not contact Telegram and use an in-memory SQLite database and synthetic messages:

```bash
pytest
```
