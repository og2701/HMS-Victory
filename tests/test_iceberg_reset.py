"""1 January: the old iceberg is posted before anything is cleared, once, and nothing new is lost."""
import asyncio
import datetime as dt
import json
import os
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("OPENAI_API_KEY", "test")

from commands.creative.iceberg import add_to_iceberg as iceberg
from lib.features import iceberg_reset as reset

NEW_YEAR = dt.datetime(2027, 1, 1, 0, 0)


@pytest.fixture
def db(monkeypatch, tmp_path):
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("CREATE TABLE iceberg (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, level INTEGER NOT NULL,"
                 " x INTEGER, y INTEGER, color TEXT, rotation INTEGER DEFAULT 0)")
    fake = SimpleNamespace(execute=lambda q, p=(): conn.execute(q, p).rowcount,
                           fetch_all=lambda q, p=(): conn.execute(q, p).fetchall())
    monkeypatch.setattr(reset, "DatabaseManager", fake)
    monkeypatch.setattr(iceberg, "DatabaseManager", fake)
    monkeypatch.setattr(iceberg, "ICEBERG_CACHE_PATH", str(tmp_path / "cache.png"))
    monkeypatch.setattr(reset, "ARCHIVE_DIR", str(tmp_path / "iceberg"))
    for text in ("DPRUK", "Ponzi"):
        add(conn, text)
    return conn


def add(conn, text):
    conn.execute("INSERT INTO iceberg (text, level, x, y, color) VALUES (?, 3, 100, 200, '#ffcc00')", (text,))


def texts(conn):
    return [r[0] for r in conn.execute("SELECT text FROM iceberg ORDER BY id")]


def client(send):
    return SimpleNamespace(get_channel=lambda _id: SimpleNamespace(send=send))


def tick(send, now=NEW_YEAR):
    asyncio.run(reset.new_year_tick(client(send), now))


def test_posts_then_clears_and_keeps_a_copy(db, tmp_path):
    seen = []
    async def send(*_a, **_k):
        seen.append(texts(db))
        return SimpleNamespace(id=5)
    tick(send)
    assert seen == [["DPRUK", "Ponzi"]]  # still full when it was posted
    assert texts(db) == []
    saved = json.loads((tmp_path / "iceberg" / "2026.json").read_text())
    assert [e["text"] for e in saved["entries"]] == ["DPRUK", "Ponzi"] and saved["cleared"]


def test_failed_post_clears_nothing_and_is_retried(db):
    with pytest.raises(RuntimeError):
        tick(AsyncMock(side_effect=RuntimeError("discord down")))
    assert texts(db) == ["DPRUK", "Ponzi"]
    tick(AsyncMock(return_value=SimpleNamespace(id=5)))
    assert texts(db) == []


def test_only_goes_out_once_and_new_entries_stay(db):
    send = AsyncMock(return_value=SimpleNamespace(id=5))
    tick(send)
    add(db, "first of 2027")
    tick(send)
    assert send.await_count == 1 and texts(db) == ["first of 2027"]


def test_does_nothing_on_other_days(db):
    send = AsyncMock()
    tick(send, dt.datetime(2026, 12, 31, 23, 59))
    send.assert_not_awaited()
    assert texts(db) == ["DPRUK", "Ponzi"]
