"""SQLite storage for Discord player links."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DB_PATH = Path(
    os.getenv("DATABASE_PATH", Path(__file__).resolve().parent / "linked_tags.db")
).expanduser()


@contextmanager
def _db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def db_init() -> None:
    with _db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS ranked_posts (
                guild INTEGER PRIMARY KEY, channel INTEGER NOT NULL,
                tags TEXT NOT NULL, timing TEXT NOT NULL, zone TEXT NOT NULL,
                due INTEGER, revision INTEGER NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS linked_tags (
                discord_id INTEGER PRIMARY KEY,
                bs_tag     TEXT NOT NULL,
                linked_at  TEXT NOT NULL
            )
        """)


def db_get(discord_id: int) -> str | None:
    with _db() as con:
        row = con.execute(
            "SELECT bs_tag FROM linked_tags WHERE discord_id = ?", (discord_id,)
        ).fetchone()
    return row["bs_tag"] if row else None


def db_set(discord_id: int, tag: str) -> None:
    with _db() as con:
        con.execute(
            "INSERT OR REPLACE INTO linked_tags VALUES (?, ?, ?)",
            (discord_id, tag, datetime.now(timezone.utc).isoformat()),
        )


def db_delete(discord_id: int) -> bool:
    with _db() as con:
        return (
            con.execute(
                "DELETE FROM linked_tags WHERE discord_id = ?", (discord_id,)
            ).rowcount
            > 0
        )
