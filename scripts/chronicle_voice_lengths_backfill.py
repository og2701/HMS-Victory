"""Fill in ``messages.voice_secs`` for voice notes recorded before the column existed.

The live recorder now saves every voice note's length (Discord's ``duration_secs`` on
the attachment). Older rows only carry the voice flag, so this re-reads them from
Discord and writes the length in:

    python scripts/chronicle_voice_lengths_backfill.py                    # everything
    python scripts/chronicle_voice_lengths_backfill.py --channel 123 456  # just these
    python scripts/chronicle_voice_lengths_backfill.py --dry-run          # count only

Per channel it walks forward from the oldest note still missing a length, one history
page (100 messages) at a time, so a busy voice-note channel costs one request per page
rather than one per note. Only rows with ``voice_secs IS NULL`` are touched, so it is
safe to rerun and never overwrites what the live hook wrote.

Notes since deleted on Discord can't be re-read. For those it falls back to the length
the transcriber saved in ``voice_note_transcripts`` (database.db), when there is one.

HTTP only: it logs the token in but never opens a gateway session, so the live bot is
undisturbed. Takes the shared chronicle walk lock, like the other backfills.
"""

import argparse
import asyncio
import logging
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from lib.chronicle.db import ChronicleDB  # noqa: E402
from lib.chronicle.walk import RunLock  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("chronicle-voice-lengths")

VOICE_FLAG = 1 << 13      # MessageFlags.voice
PAGE = 100
UPDATE_SQL = "UPDATE messages SET voice_secs = ? WHERE message_id = ? AND voice_secs IS NULL"

_totals = {"filled": 0, "from_transcripts": 0, "missing": 0, "requests": 0, "skipped_channels": 0}


def missing_by_channel(only):
    """{channel_id: [message_id, ...]} of voice notes with no length yet, oldest first."""
    rows = ChronicleDB.fetch_all(
        "SELECT channel_id, message_id FROM messages "
        "WHERE flags & ? AND voice_secs IS NULL ORDER BY channel_id, message_id",
        (VOICE_FLAG,))
    out = {}
    for cid, mid in rows:
        if only and cid not in only:
            continue
        out.setdefault(cid, []).append(mid)
    return out


def duration_of(raw):
    secs = [a.get("duration_secs") for a in raw.get("attachments") or []]
    secs = [s for s in secs if s]
    return round(sum(secs), 2) if secs else None


async def lengths_from_pages(ids, fetch):
    """Walk forward through one channel. ``fetch(after)`` returns the raw page of up to
    100 messages after that id. Returns ({message_id: secs}, [ids Discord didn't give]).

    Each page covers every missing note up to its newest message, so dense channels
    cost one request per hundred messages. A note missing from a page that reaches past
    it has been deleted, and the walk still moves on."""
    found, lost = {}, []
    i = 0
    while i < len(ids):
        page = await fetch(ids[i] - 1)
        if not page:
            lost.extend(ids[i:])
            break
        by_id = {int(m["id"]): m for m in page}
        top = max(by_id)
        while i < len(ids) and ids[i] <= top:
            raw = by_id.get(ids[i])
            secs = duration_of(raw) if raw else None
            if secs is None:
                lost.append(ids[i])
            else:
                found[ids[i]] = secs
            i += 1
    return found, lost


async def walk_channel(http, cid, ids, dry_run):
    async def fetch(after):
        _totals["requests"] += 1
        return await http.logs_from(cid, PAGE, after=after)

    try:
        found, lost = await lengths_from_pages(ids, fetch)
    except (discord.Forbidden, discord.NotFound) as e:
        _totals["skipped_channels"] += 1
        log.info("channel %s unreadable (%s); its %d notes go to the transcript fallback",
                 cid, e.status, len(ids))
        return list(ids)
    if found and not dry_run:
        await asyncio.to_thread(ChronicleDB.executemany, UPDATE_SQL,
                                [(s, m) for m, s in found.items()])
    _totals["filled"] += len(found)
    log.info("channel %s: %d lengths saved, %d not on Discord, %d requests so far",
             cid, len(found), len(lost), _totals["requests"])
    return lost


def transcript_lengths(ids):
    """Lengths the transcriber saved, for notes Discord no longer has."""
    # database.py opens 'database.db' relative to the bot's working dir, the repo root.
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "database.db")
    if not ids or not os.path.exists(path):
        return {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT message_id, seconds FROM voice_note_transcripts "
                            "WHERE seconds IS NOT NULL").fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    wanted = set(ids)
    return {int(m): float(s) for m, s in rows if str(m).isdigit() and int(m) in wanted}


async def run(args):
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        sys.exit("DISCORD_TOKEN missing from the environment/.env")

    started = time.time()
    todo = await asyncio.to_thread(missing_by_channel, set(args.channel or []))
    n = sum(len(v) for v in todo.values())
    log.info("%d voice notes without a length across %d channels", n, len(todo))
    if not n:
        return

    client = discord.Client(intents=discord.Intents.none())
    await client.login(token)            # HTTP only, no gateway
    try:
        gate = asyncio.Semaphore(args.concurrency)

        async def one(cid, ids):
            async with gate:
                return await walk_channel(client.http, cid, ids, args.dry_run)

        lost = [m for part in await asyncio.gather(*(one(c, ids) for c, ids in todo.items()))
                for m in part]
    finally:
        await client.close()

    fallback = await asyncio.to_thread(transcript_lengths, lost)
    if fallback and not args.dry_run:
        await asyncio.to_thread(ChronicleDB.executemany, UPDATE_SQL,
                                [(s, m) for m, s in fallback.items()])
    _totals["from_transcripts"] = len(fallback)
    _totals["missing"] = len(lost) - len(fallback)
    ChronicleDB.checkpoint()
    log.info("done in %.1f min%s: %s", (time.time() - started) / 60,
             " (dry run, nothing written)" if args.dry_run else "", _totals)


def main():
    ap = argparse.ArgumentParser(description="Backfill voice note lengths into chronicle.db")
    ap.add_argument("--channel", nargs="*", type=int, help="only these channel ids")
    ap.add_argument("--concurrency", type=int, default=4, help="channels at once (default 4)")
    ap.add_argument("--dry-run", action="store_true", help="fetch and count, write nothing")
    args = ap.parse_args()
    with RunLock():
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
