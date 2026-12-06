"""The Christmas countdown (lib/features/xmas_countdown.py): which slot is due, the sleeps left on the UK clock,
the late window, and never posting a slot twice."""

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytz

import config
from lib.features import xmas_countdown as xc
from lib.features import xmas_countdown_card as card

UTC = dt.timezone.utc


def utc(*a):
    return dt.datetime(*a, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Sleeps left
# ---------------------------------------------------------------------------

def test_sleeps_left():
    assert xc.sleeps_left(dt.date(2026, 12, 6)) == 19
    assert xc.sleeps_left(dt.date(2026, 12, 24)) == 1
    assert xc.sleeps_left(dt.date(2026, 12, 25)) == 0
    assert xc.sleeps_left(dt.date(2026, 12, 1)) == 24


def test_uk_date_not_utc_date():
    # Late evening in New York is already the next day in the UK
    ny = pytz.timezone("America/New_York").localize(dt.datetime(2026, 12, 5, 19, 5))
    assert xc.uk_now(ny).date() == dt.date(2026, 12, 6)
    assert xc.due_slot(ny) == (dt.date(2026, 12, 6), 0)
    # naive is read as UTC
    assert xc.uk_now(dt.datetime(2026, 12, 24, 23, 59, 59)).date() == dt.date(2026, 12, 24)


def test_slot_follows_uk_clock_in_summer_time():
    # The maths goes by the UK clock, not UTC: 23:10 UTC on a BST day is 00:10 UK the next day
    assert xc.uk_now(utc(2026, 7, 1, 23, 10)).date() == dt.date(2026, 7, 2)
    assert xc.due_slot(utc(2026, 7, 1, 23, 10)) is None          # July is not a countdown day
    # in December the UK clock is UTC, so 00:00 UTC is the slot
    assert xc.due_slot(utc(2026, 12, 10, 0, 0)) == (dt.date(2026, 12, 10), 0)
    assert xc.due_slot(utc(2026, 12, 9, 23, 59)) is None


# ---------------------------------------------------------------------------
# Slots
# ---------------------------------------------------------------------------

def test_slots_midnight_and_noon_until_christmas_day():
    assert xc.due_slot(utc(2026, 12, 6, 0, 0, 30)) == (dt.date(2026, 12, 6), 0)
    assert xc.due_slot(utc(2026, 12, 6, 12, 1)) == (dt.date(2026, 12, 6), 12)
    assert xc.due_slot(utc(2026, 12, 24, 12, 0)) == (dt.date(2026, 12, 24), 12)
    assert xc.due_slot(utc(2026, 12, 25, 0, 2)) == (dt.date(2026, 12, 25), 0)
    assert xc.due_slot(utc(2026, 12, 25, 12, 2)) is None          # one post on Christmas Day
    assert xc.due_slot(utc(2026, 12, 26, 0, 2)) is None           # nothing after it
    assert xc.due_slot(utc(2026, 11, 30, 12, 2)) is None


def test_every_slot_in_december():
    slots = [(d, h) for d in range(1, 32) for h in range(24) if xc.is_slot(dt.date(2026, 12, d), h)]
    assert len(slots) == 24 * 2 + 1
    assert slots[-1] == (25, 0)


def test_late_only_within_half_an_hour():
    assert xc.due_slot(utc(2026, 12, 6, 12, 29, 59)) == (dt.date(2026, 12, 6), 12)
    assert xc.due_slot(utc(2026, 12, 6, 12, 30)) is None
    assert xc.due_slot(utc(2026, 12, 6, 15, 0)) is None


def test_no_double_post_of_a_slot():
    now = utc(2026, 12, 6, 0, 5)
    assert xc.due_slot(now, None) == (dt.date(2026, 12, 6), 0)
    assert xc.due_slot(now, "2026-12-06 00:00") is None
    assert xc.due_slot(now, "2026-12-06 12:00") is None           # a later slot done means this one is past
    assert xc.due_slot(now, "2026-12-05 12:00") == (dt.date(2026, 12, 6), 0)
    assert xc.slot_key(dt.date(2026, 12, 6), 0) < xc.slot_key(dt.date(2026, 12, 6), 12) < xc.slot_key(dt.date(2026, 12, 10), 0)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def test_words_and_reminder(monkeypatch):
    monkeypatch.setattr(config, "ADVENT_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "ADVENT_MODE", "live", raising=False)
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [], raising=False)
    monkeypatch.setattr(config, "ADVENT_YEAR", 2026, raising=False)
    d6 = dt.date(2026, 12, 6)
    assert xc.reminder_door(d6) == 6
    assert xc.reminder_door(dt.date(2026, 12, 25)) == 25
    assert xc.message_text(d6) == "19 sleeps till Christmas 🎄"
    assert xc.message_text(dt.date(2026, 12, 24)) == "1 sleep till Christmas 🎄"
    assert xc.message_text(dt.date(2026, 12, 25)).startswith("Merry Christmas")
    # no reminder while the calendar is off or still being tried out
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [1], raising=False)
    assert xc.reminder_door(d6) is None
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [], raising=False)
    monkeypatch.setattr(config, "ADVENT_ENABLED", False, raising=False)
    assert xc.reminder_door(d6) is None


def _stitched(g):
    return {(y, x) for y, row in enumerate(g) for x, c in enumerate(row)
            if card.INNER_TOP <= y < card.INNER_END and c != "c"}


def test_card_knit_fits_the_band():
    assert card.words_for(19) == ("19", "sleeps till", "Christmas")
    assert card.words_for(1) == ("1", "sleep till", "Christmas")
    assert card.words_for(0) == ("25", "Merry", "Christmas")
    for sleeps in (24, 19, 9, 1, 0):
        g = card.countdown_grid(sleeps)
        assert len(g) == card.ROWS and all(len(r) == card.COLS for r in g)
        knitted = _stitched(g)
        assert knitted, sleeps
        # nothing written over the trims or off the sides
        assert min(x for _, x in knitted) >= 2 and max(x for _, x in knitted) <= card.COLS - 3
        assert min(y for y, _ in knitted) >= card.INNER_TOP + 2 and max(y for y, _ in knitted) <= card.INNER_END - 3
    for door in (1, 6, 24, 25):
        knitted = _stitched(card.reminder_grid(door))
        assert min(x for _, x in knitted) >= 2 and max(x for _, x in knitted) <= card.COLS - 3
        assert min(y for y, _ in knitted) >= card.INNER_TOP + 1 and max(y for y, _ in knitted) <= card.INNER_END - 2


def test_gif_frames():
    from io import BytesIO
    from PIL import Image
    with Image.open(BytesIO(card.gif_bytes(19, 6))) as im:
        assert im.format == "GIF" and im.size == (card.COLS * card.S, card.ROWS * card.S)
        assert im.n_frames > 10 and im.info.get("loop") == 0
    with Image.open(BytesIO(card.gif_bytes(19, None))) as im:
        assert im.n_frames == 1
    assert len(card.gif_bytes(0, 25)) < 5_000_000


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------

def _client():
    ch = MagicMock()
    ch.send = AsyncMock()
    client = MagicMock()
    client.get_channel.return_value = ch
    return client, ch


def test_tick_posts_once_and_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JSON_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "XMAS_COUNTDOWN_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "XMAS_COUNTDOWN_CHANNEL", 123, raising=False)
    client, ch = _client()
    with patch.object(card, "gif", AsyncMock(return_value=b"GIF89a")):
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 0, 0, 40))) == "2026-12-06 00:00"
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 0, 1, 40))) is None
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 0, 20))) is None    # a "restart": state comes from disk
        assert ch.send.await_count == 1
        kwargs = ch.send.await_args.kwargs
        assert kwargs["content"] == "19 sleeps till Christmas 🎄"
        assert kwargs["file"].filename == "christmas_countdown_2026-12-06.gif"
        assert kwargs["allowed_mentions"].everyone is False and kwargs["allowed_mentions"].users is False
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 12, 0, 40))) == "2026-12-06 12:00"
        assert ch.send.await_count == 2
    assert xc.load_last() == "2026-12-06 12:00"


def test_tick_skips_when_off_or_too_late(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JSON_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "XMAS_COUNTDOWN_CHANNEL", 123, raising=False)
    client, ch = _client()
    with patch.object(card, "gif", AsyncMock(return_value=b"GIF89a")):
        monkeypatch.setattr(config, "XMAS_COUNTDOWN_ENABLED", False, raising=False)
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 0, 1))) is None
        monkeypatch.setattr(config, "XMAS_COUNTDOWN_ENABLED", True, raising=False)
        assert asyncio.run(xc.tick(client, utc(2026, 12, 6, 0, 45))) is None   # down at midnight: skipped
    ch.send.assert_not_awaited()


def test_failed_send_is_retried_within_the_window(tmp_path, monkeypatch):
    import discord
    monkeypatch.setattr(config, "JSON_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "XMAS_COUNTDOWN_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "XMAS_COUNTDOWN_CHANNEL", 123, raising=False)
    client, ch = _client()
    ch.send.side_effect = [discord.HTTPException(MagicMock(status=500), "boom"), None]
    with patch.object(card, "gif", AsyncMock(return_value=None)):         # no card: the line still goes
        assert asyncio.run(xc.tick(client, utc(2026, 12, 24, 0, 0, 40))) is None
        assert xc.load_last() is None
        assert asyncio.run(xc.tick(client, utc(2026, 12, 24, 0, 1, 40))) == "2026-12-24 00:00"
    assert "file" not in ch.send.await_args.kwargs
