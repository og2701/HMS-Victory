"""Saved daily totals of the messages table, so long-range stats don't read every message.

Counting a year of messages off ``messages`` reads the whole table from a slow disk (over a
minute). Once a night this adds each finished UK day up into two small tables:

    daily_messages   local_day, user_id, channel_id, is_bot -> messages, characters, words, attachments,
                     deleted, edited
    daily_hours      local_day, local_hour, is_bot -> messages

Read the views ``message_days`` and ``message_hours`` rather than the tables: they add the days
not saved yet (today, usually) straight from ``messages``, so they are always complete.

The nightly run redoes any day whose message count differs from what was saved (a backfill or
catch-up added some; the first run finds every day like that) and any day with a message edited
or deleted since, which a trigger on ``messages`` notes in ``daily_stale``.
"""

import sqlite3
import time
from datetime import datetime, timedelta

import pytz

from lib.chronicle.db import ChronicleDB

UK = pytz.timezone("Europe/London")
THROUGH_KEY = "daily_through"    # every day up to and including this one is saved
_PAUSE = 0.02                    # seconds between days, so the bot's own writes and reads get a turn


def refresh(today=None, pause=_PAUSE):
    """Bring the saved totals up to yesterday. Returns how many days were (re)done.

    Blocking, and minutes long the first time: run it off the event loop. It uses its own
    connection and commits a day at a time, so the recorder never waits more than a moment.
    """
    today = today or datetime.now(UK).date()
    ChronicleDB.get_connection()                 # makes sure the tables exist
    conn = sqlite3.connect(ChronicleDB._path, timeout=30)
    try:
        want = dict(conn.execute("SELECT local_day, COUNT(*) FROM messages WHERE local_day IS NOT NULL "
                                 "GROUP BY local_day"))
        have = dict(conn.execute("SELECT local_day, SUM(messages) FROM daily_messages GROUP BY local_day"))
        stale = {day for (day,) in conn.execute("SELECT local_day FROM daily_stale")}
        due = sorted(day for day in want.keys() | have.keys() | stale
                     if day < today.isoformat() and (day in stale or want.get(day) != have.get(day)))
        for day in due:
            with conn:
                conn.execute("DELETE FROM daily_messages WHERE local_day = ?", (day,))
                conn.execute("DELETE FROM daily_hours WHERE local_day = ?", (day,))
                conn.execute("DELETE FROM daily_stale WHERE local_day = ?", (day,))
                conn.execute(
                    "INSERT INTO daily_messages SELECT local_day, user_id, channel_id, is_bot, COUNT(*), "
                    "SUM(char_count), SUM(word_count), SUM(n_attachments), "
                    "SUM(deleted_ts IS NOT NULL), SUM(edited_ts IS NOT NULL) FROM messages WHERE local_day = ? "
                    "GROUP BY user_id, channel_id, is_bot", (day,))
                conn.execute(
                    "INSERT INTO daily_hours SELECT local_day, local_hour, is_bot, COUNT(*) FROM messages "
                    "WHERE local_day = ? GROUP BY local_hour, is_bot", (day,))
            time.sleep(pause)
        with conn:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                         (THROUGH_KEY, (today - timedelta(days=1)).isoformat()))
    finally:
        conn.close()
    return len(due)
