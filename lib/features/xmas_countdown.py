"""Christmas countdown: a card in #general at 00:00 and 12:00 UK every day until Christmas Day (Oggers, Dec 2026).

Each post is the knitted card from xmas_countdown_card (the sleeps left till Christmas Day) and one short line. The
midnight post also says that day's advent door is open, while the calendar is live and open to everyone. Christmas
Day gets one Merry Christmas card at midnight and nothing after it.

How it runs: tick() every minute from the scheduler (lib/bot/scheduled_tasks.py). It works out the latest slot
(00:00 or 12:00 UK, 1 to 24 December, plus 00:00 on the 25th) and posts it if it's less than LATE_LIMIT old and later
than the last slot posted. The last slot posted is kept in data/json/xmas_countdown.json, so a restart never posts a
slot twice, and a bot that was down at a slot posts it late only within LATE_LIMIT, otherwise skips it.
XMAS_COUNTDOWN_ENABLED and XMAS_COUNTDOWN_CHANNEL are read at run time.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
from typing import Optional

import discord
import pytz

import config
from lib.core.file_operations import atomic_write_json, load_json_file

log = logging.getLogger(__name__)

UK = pytz.timezone("Europe/London")
SLOT_HOURS = (0, 12)
LATE_LIMIT = dt.timedelta(minutes=30)
NO_PINGS = discord.AllowedMentions.none()

_lock = asyncio.Lock()


def enabled() -> bool:
    return bool(getattr(config, "XMAS_COUNTDOWN_ENABLED", True))


def channel_id() -> int:
    return int(getattr(config, "XMAS_COUNTDOWN_CHANNEL", 0) or 0)


def state_path() -> str:
    return os.path.join(config.JSON_DATA_DIR, "xmas_countdown.json")


# ---------------------------------------------------------------------------
# Pure (tests/test_xmas_countdown.py)
# ---------------------------------------------------------------------------

def uk_now(now: Optional[dt.datetime] = None) -> dt.datetime:
    """`now` (any timezone, naive taken as UTC) on the UK clock."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(UK)


def sleeps_left(day: dt.date) -> int:
    """Sleeps from UK date `day` to Christmas Day that year: 19 on 6 Dec, 1 on Christmas Eve, 0 on the day."""
    return (dt.date(day.year, 12, 25) - day).days


def is_slot(day: dt.date, hour: int) -> bool:
    """A slot that gets a post: 00:00 and 12:00 on 1 to 24 December, and 00:00 on Christmas Day."""
    if day.month != 12 or hour not in SLOT_HOURS:
        return False
    return day.day <= 24 or (day.day == 25 and hour == 0)


def slot_key(day: dt.date, hour: int) -> str:
    """Sorts in time order, so the stored key also says which slots are already done."""
    return f"{day.isoformat()} {hour:02d}:00"


def due_slot(now: Optional[dt.datetime] = None, last: Optional[str] = None) -> Optional[tuple[dt.date, int]]:
    """The slot to post at `now` as (UK date, hour), or None: the latest 00:00 or 12:00 UK that has passed, if it's
    a countdown slot, less than LATE_LIMIT ago, and later than `last` (the last slot posted)."""
    uk = uk_now(now)
    hour = max(h for h in SLOT_HOURS if h <= uk.hour)
    day = uk.date()
    start = UK.localize(dt.datetime(day.year, day.month, day.day, hour))
    if not is_slot(day, hour) or uk - start >= LATE_LIMIT:
        return None
    if last and slot_key(day, hour) <= last:
        return None
    return day, hour


def door_open(day: dt.date) -> bool:
    """Whether the midnight post mentions the advent door: the calendar is on, live, open to everyone, and it's one
    of its days. Read from the advent config only; nothing here changes the calendar."""
    if not getattr(config, "ADVENT_ENABLED", False) or getattr(config, "ADVENT_MODE", "test") != "live":
        return False
    if getattr(config, "ADVENT_ALLOWED_USERS", None):
        return False
    return day.month == 12 and day.year == int(getattr(config, "ADVENT_YEAR", day.year)) and 1 <= day.day <= 25


def card_line(day: dt.date, hour: int) -> Optional[str]:
    """The small line on the card under "till Christmas"."""
    if hour == 0 and door_open(day):
        return "The last advent door is open" if day.day == 25 else f"Door {day.day} of the advent calendar is open"
    if sleeps_left(day) == 1:
        return "It’s Christmas Eve"
    return None


def message_text(day: dt.date) -> str:
    """The one line posted with the card."""
    n = sleeps_left(day)
    if n <= 0:
        return "Merry Christmas, everyone 🎄"
    return f"{n} {'sleep' if n == 1 else 'sleeps'} till Christmas 🎄"


# ---------------------------------------------------------------------------
# State and posting
# ---------------------------------------------------------------------------

def load_last() -> Optional[str]:
    try:
        return (load_json_file(state_path()) or {}).get("last")
    except (OSError, ValueError):
        log.exception("xmas countdown: could not read state")
        return None


def save_last(key: str) -> None:
    atomic_write_json(state_path(), {"last": key, "at": dt.datetime.now(dt.timezone.utc).isoformat()}, indent=1)


async def _channel(client, cid: int):
    ch = client.get_channel(cid)
    if ch is None:
        try:
            ch = await client.fetch_channel(cid)
        except discord.HTTPException:
            return None
    return ch


async def tick(client, now: Optional[dt.datetime] = None) -> Optional[str]:
    """Every minute: post the due slot, if any. Returns the slot key posted."""
    if not enabled() or not channel_id():
        return None
    if due_slot(now) is None:            # the cheap check first: most minutes there's nothing to do
        return None
    async with _lock:
        slot = due_slot(now, load_last())
        if slot is None:
            return None
        day, hour = slot
        key = slot_key(day, hour)
        ch = await _channel(client, channel_id())
        if ch is None:
            log.warning("xmas countdown: channel %s not found", channel_id())
            return None
        from lib.features import xmas_countdown_card as card
        png = await card.png(sleeps_left(day), card_line(day, hour))
        # don't post it if the slot went stale while drawing (or the flag was switched off meanwhile)
        if not enabled() or due_slot(now, load_last()) != slot:
            return None
        kwargs = {"content": message_text(day), "allowed_mentions": NO_PINGS}
        if png:
            import io
            kwargs["file"] = discord.File(io.BytesIO(png), filename=f"christmas_countdown_{day.isoformat()}.png")
        try:
            await ch.send(**kwargs)
        except discord.HTTPException:
            log.exception("xmas countdown: could not post %s", key)
            return None          # not recorded, so the next tick tries again while the slot is still fresh
        save_last(key)
        log.info("xmas countdown: posted %s (%s sleeps)", key, sleeps_left(day))
        return key
