"""Active Members: a role holding whoever has been about lately, for pings that don't need @everyone.

It has no permissions, no colour and sits at the bottom of the list. Someone is active if
they posted, or joined a voice channel, on ACTIVE_ROLE_MIN_DAYS different UK days in the last
ACTIVE_ROLE_WINDOW_DAYS. Days rather than messages, so one busy evening doesn't count as
being a regular and somebody quiet who keeps coming back does.

The sweep reads the chronicle and only touches members whose answer has changed, so running
it again after a restart costs nothing. The role belongs to the bot: put on or taken off by
hand, it goes back to matching the rule on the next run.
"""

import asyncio
import logging
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

import config
from config import CHRONICLE_DB_FILE, GUILD_ID, ROLES

logger = logging.getLogger(__name__)

UK = ZoneInfo("Europe/London")
_sweep_lock = asyncio.Lock()


def active_ids(member_ids, now, path=None):
    """The members out of ``member_ids`` who count as active at ``now`` (epoch seconds)."""
    since = int(now) - config.ACTIVE_ROLE_WINDOW_DAYS * 86400
    # Its own read-only connection, so on_message never waits behind this read.
    conn = sqlite3.connect(f"file:{path or CHRONICLE_DB_FILE}?mode=ro", uri=True, timeout=10)
    try:
        days = {}
        # Member by member, touching only user_id and ts: that is answered from
        # idx_messages_user_ts alone (about 5s for the server). One query over the whole
        # window has to read every message row and takes well over a minute.
        for uid in member_ids:
            days[uid] = {datetime.fromtimestamp(ts, UK).date() for (ts,) in conn.execute(
                "SELECT ts FROM messages WHERE user_id = ? AND ts >= ?", (uid, since))}
        for uid, ts in conn.execute(
                "SELECT user_id, ts FROM voice_events WHERE ts >= ? AND action IN ('join', 'move')",
                (since,)):
            if uid in days:
                days[uid].add(datetime.fromtimestamp(ts, UK).date())
    finally:
        conn.close()
    return {uid for uid, seen in days.items() if len(seen) >= config.ACTIVE_ROLE_MIN_DAYS}


async def sweep(client):
    """Bring the role in line with who has been active."""
    if not config.ACTIVE_ROLE_ENABLED:
        return
    async with _sweep_lock:
        try:
            await _sweep(client)
        except Exception:
            logger.error("Active role sweep failed", exc_info=True)


async def _sweep(client):
    guild = client.get_guild(GUILD_ID)
    role = guild.get_role(ROLES.ACTIVE) if guild else None
    if role is None:
        logger.warning("Active role sweep: no guild or no Active Members role")
        return
    people = [m.id for m in guild.members if not m.bot]
    active = await asyncio.to_thread(active_ids, people, time.time())
    if not active:
        # Nobody at all means the history is missing or empty, not that the server died.
        logger.warning("Active role sweep: nobody came back as active, leaving the role alone")
        return

    holders = {m.id for m in role.members}
    added = removed = 0
    for uid in (active - holders) | (holders - active):
        member = guild.get_member(uid)
        if member is None:
            continue
        try:
            if uid in active:
                await member.add_roles(role, reason="Active in the last few months")
                added += 1
            else:
                await member.remove_roles(role, reason="Not active in the last few months")
                removed += 1
        except discord.HTTPException:
            logger.warning("Active role: could not update %s", uid, exc_info=True)
    logger.info("Active role sweep: %d active, %d added, %d removed", len(active), added, removed)
