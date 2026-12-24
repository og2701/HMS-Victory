"""New Year's Day: post the finished iceberg to community management, then start a blank one.

Runs every few minutes through 1 January, so a bot that was down at midnight still does it. The year's
file holds a copy of every entry and says whether the picture went out: nothing is cleared until it has,
and only the entries in that copy are cleared, so text added after midnight stays on the new iceberg.
"""
import asyncio
import json
import logging
import os
from datetime import datetime

import discord
import pytz

import config
from commands.creative.iceberg import add_to_iceberg as iceberg
from database import DatabaseManager
from lib.core.file_operations import atomic_write_json

logger = logging.getLogger(__name__)

ARCHIVE_DIR = os.path.join(config.JSON_DATA_DIR, "iceberg")


def _all_entries():
    # Not add_to_iceberg's rows: those skip entries that were never given a spot.
    keys = ("id", "text", "level", "x", "y", "color", "rotation")
    rows = DatabaseManager.fetch_all(f"SELECT {', '.join(keys)} FROM iceberg ORDER BY id")
    return [dict(zip(keys, row)) for row in rows or []]


async def new_year_tick(client, now=None):
    now = now or datetime.now(pytz.timezone("Europe/London"))
    if (now.month, now.day) != (1, 1):
        return
    year = now.year - 1
    path = os.path.join(ARCHIVE_DIR, f"{year}.json")

    archive = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            archive = json.load(f)
    if archive and archive.get("cleared"):
        return

    if not (archive and archive.get("message_id")):
        archive = {"year": year, "message_id": None, "cleared": False, "entries": _all_entries()}
        os.makedirs(ARCHIVE_DIR, exist_ok=True)
        atomic_write_json(path, archive)

        channel_id = config.CHANNELS.COMMUNITY_MANAGEMENT
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        await iceberg.render_iceberg_cache()
        message = await channel.send(
            f"The {year} iceberg, final version. A blank one is up for {now.year}.",
            file=discord.File(iceberg.ICEBERG_CACHE_PATH, filename=f"iceberg_{year}.png"))
        archive["message_id"] = message.id
        atomic_write_json(path, archive)

    for entry in archive["entries"]:
        # Ids are never reused (AUTOINCREMENT), so this can't touch anything added since.
        await asyncio.to_thread(DatabaseManager.execute, "DELETE FROM iceberg WHERE id = ?", (entry["id"],))
    await iceberg.render_iceberg_cache()
    archive["cleared"] = True
    atomic_write_json(path, archive)
    logger.info("Iceberg %s posted and cleared (%s entries)", year, len(archive["entries"]))
