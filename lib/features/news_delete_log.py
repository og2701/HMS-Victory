"""Full delete log for the news forum (Oggers, 1 Dec 2026).

Anything removed from the news forum (NEWSFEED_FORUM_ID) is written out in full to the
bot delete-log thread (CHANNELS.BOT_DELETE_LOGS):

- a whole post (forum thread) deleted: title, author, when it was opened, its tags, the
  opening message with its files, and every reply the chronicle kept;
- one message deleted inside a post: author, text, files, embeds, a link to the post;
- a bulk delete inside a post: every message that can still be recovered.

Each one says who did it where the audit log knows. Discord only writes a message_delete
entry when someone removes SOMEONE ELSE's message, so no entry means the author did it.

Everything runs off the raw events, so a message the cache has lost is still logged:
its content comes from the chronicle (kept forever, bots included) or failing that the
30-day message archive. Vic's own posts here are logged by this module, not by the
generic "Bot Message Deleted" path, so nothing is logged twice; Vic tidying up its own
messages (no audit entry) is left out, as it is everywhere else.
"""

import asyncio
import io
import json
import logging
from datetime import datetime, timedelta, timezone

import aiohttp
import discord

import config
from config import CHANNELS

log = logging.getLogger(__name__)

NO_PINGS = discord.AllowedMentions.none()
MAX_FILES = 10                      # Discord's per-message attachment limit
MAX_FILE_BYTES = 8 * 1024 * 1024    # re-upload only what fits comfortably
MAX_EMBED_PAGES = 10
PAGE_LIMIT = 3900                   # embed description cap is 4096
COLOR = discord.Color.dark_red()


def enabled() -> bool:
    return bool(getattr(config, "NEWS_DELETE_LOG_ENABLED", False)) and bool(
        getattr(config, "NEWSFEED_FORUM_ID", 0))


def is_news_channel(channel) -> bool:
    """A post (thread) in the news forum."""
    return channel is not None and getattr(channel, "parent_id", None) == config.NEWSFEED_FORUM_ID


def is_news_message(message) -> bool:
    """For on_bot_message_delete: this module owns deletes in the news forum."""
    return enabled() and is_news_channel(getattr(message, "channel", None))


# ------------------------------------------------------------------------ lookups

def _chronicle_rows(sql, params):
    try:
        from lib.chronicle.db import ChronicleDB
        return ChronicleDB.fetch_all(sql, params) or []
    except Exception:
        log.debug("chronicle lookup failed", exc_info=True)
        return []


_CHRONICLE_COLS = "message_id, channel_id, parent_id, user_id, is_bot, content, ts, attachments, n_embeds"


def _from_chronicle(row):
    mid, cid, parent, uid, is_bot, content, ts, atts, n_embeds = row
    try:
        attachments = json.loads(atts) if atts else []
    except Exception:
        attachments = []
    return {"id": int(mid), "channel_id": int(cid), "parent_id": parent, "author_id": int(uid),
            "author_bot": bool(is_bot), "content": content or "", "ts": int(ts) if ts else None,
            "attachments": [dict(a, obj=None) for a in attachments], "embeds": [],
            "n_embeds": int(n_embeds or 0), "source": "chronicle"}


def _from_archive(row):
    try:
        urls = json.loads(row["attachments"]) if row.get("attachments") else []
    except Exception:
        urls = []
    return {"id": int(row["message_id"]), "channel_id": int(row["channel_id"]), "parent_id": None,
            "author_id": int(row["user_id"]), "author_bot": False, "content": row.get("content") or "",
            "ts": int(row["ts"]) if row.get("ts") else None,
            "attachments": [{"url": u, "filename": u.rsplit("/", 1)[-1].split("?")[0], "size": None,
                             "content_type": None, "obj": None} for u in urls],
            "embeds": [], "n_embeds": 0, "source": "archive"}


def _embed_lines(embeds):
    lines = []
    for em in embeds or []:
        bits = [b for b in (getattr(em, "title", None), getattr(em, "description", None)) if b]
        bits += [f"{f.name}: {f.value}" for f in (getattr(em, "fields", None) or [])[:3]]
        url = getattr(em, "url", None)
        if url:
            bits.append(url)
        if bits:
            lines.append(" | ".join(str(b) for b in bits)[:300])
        elif getattr(em, "image", None) or getattr(em, "thumbnail", None):
            lines.append("(image embed)")
    return lines


def _from_message(message):
    created = getattr(message, "created_at", None)
    return {"id": message.id, "channel_id": message.channel.id,
            "parent_id": getattr(message.channel, "parent_id", None),
            "author_id": message.author.id, "author_bot": bool(getattr(message.author, "bot", False)),
            "content": message.content or "", "ts": int(created.timestamp()) if created else None,
            "attachments": [{"url": a.url, "filename": a.filename, "size": a.size,
                             "content_type": a.content_type, "obj": a} for a in message.attachments],
            "embeds": _embed_lines(message.embeds), "n_embeds": len(message.embeds or []),
            "source": "cache"}


def recover(message_ids, cached=None):
    """{id: record} for whichever of these messages can still be read: the cache first,
    then the chronicle, then the 30-day archive."""
    found = {}
    for msg in cached or []:
        if msg is not None:
            found[msg.id] = _from_message(msg)
    missing = [int(m) for m in message_ids if int(m) not in found]
    for i in range(0, len(missing), 500):
        chunk = missing[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for row in _chronicle_rows(f"SELECT {_CHRONICLE_COLS} FROM messages WHERE message_id IN ({ph})",
                                   tuple(chunk)):
            rec = _from_chronicle(row)
            found[rec["id"]] = rec
    missing = [m for m in missing if m not in found]
    if missing:
        try:
            from lib.features.message_archive import fetch_archived
            for row in fetch_archived(missing):
                rec = _from_archive(row)
                found[rec["id"]] = rec
        except Exception:
            log.debug("archive lookup failed", exc_info=True)
    return found


def thread_replies(thread_id, client=None):
    """Every message the bot saw in a post, oldest first (cache merged over the chronicle)."""
    recs = {}
    for row in _chronicle_rows(f"SELECT {_CHRONICLE_COLS} FROM messages WHERE channel_id = ? ORDER BY ts",
                               (int(thread_id),)):
        rec = _from_chronicle(row)
        recs[rec["id"]] = rec
    for msg in getattr(client, "cached_messages", None) or []:
        if getattr(msg.channel, "id", None) == int(thread_id):
            recs[msg.id] = _from_message(msg)
    return sorted(recs.values(), key=lambda r: (r["ts"] or 0, r["id"]))


def _newsfeed_record(thread_id):
    """What the news poster remembers of a post it opened (title, tags), if anything."""
    try:
        from lib.features.newsfeed import load_state
        for rec in load_state().get("threads", []):
            if str(rec.get("id")) == str(thread_id):
                return rec
    except Exception:
        log.debug("newsfeed state lookup failed", exc_info=True)
    return None


def _known_news_thread(client, channel_id, cached_message=None, rec=None) -> bool:
    if cached_message is not None and is_news_channel(cached_message.channel):
        return True
    channel = client.get_channel(int(channel_id)) if client else None
    if channel is not None:
        return is_news_channel(channel)
    if rec and rec.get("parent_id") is not None:
        return int(rec["parent_id"]) == config.NEWSFEED_FORUM_ID
    rows = _chronicle_rows("SELECT parent_id FROM messages WHERE channel_id = ? AND parent_id IS NOT NULL "
                           "ORDER BY ts DESC LIMIT 1", (int(channel_id),))
    if rows:
        return int(rows[0][0]) == config.NEWSFEED_FORUM_ID
    return _newsfeed_record(channel_id) is not None


# ---------------------------------------------------------------------- audit log

def _id_of(obj):
    return getattr(obj, "id", None)


async def find_deleter(guild, action, *, target_id=None, channel_id=None, wait=1.5, window=20):
    """The user behind a fresh audit entry of this kind, or None.

    message_delete: target is the author, extra.channel the channel. thread_delete: target
    is the thread. message_bulk_delete: target is the channel. The entry lands a moment
    after the event (hence the wait), and Discord folds repeats into an old entry with a
    count (hence the freshness window).
    """
    if guild is None:
        return None
    try:
        if wait:
            await asyncio.sleep(wait)
        cutoff = discord.utils.utcnow() - timedelta(seconds=window)
        async for entry in guild.audit_logs(action=action, limit=10):
            if entry.created_at < cutoff:
                break
            if target_id is not None and _id_of(entry.target) != int(target_id):
                continue
            if channel_id is not None and _id_of(getattr(entry.extra, "channel", None)) != int(channel_id):
                continue
            return entry.user
    except discord.Forbidden:
        log.debug("No audit log access, cannot attribute the news delete")
    except Exception:
        log.debug("news delete attribution failed", exc_info=True)
    return None


def _deleter_text(deleter, author_id=None):
    if deleter is not None:
        return f"{deleter.mention} ({deleter.id})"
    if author_id is not None:
        return "the author, most likely (no audit log entry)"
    return "unknown (no audit log entry)"


# --------------------------------------------------------------------- formatting

def _when(ts):
    return f"<t:{int(ts)}:f>" if ts else "unknown"


def _who(author_id):
    return f"<@{author_id}> ({author_id})" if author_id else "unknown"


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _attachment_lines(rec, rehosted=()):
    lines = []
    for a in rec["attachments"]:
        name = discord.utils.escape_markdown(a.get("filename") or "file")
        if name in rehosted:
            lines.append(f"{name} (re-uploaded below)")
        else:
            lines.append(f"[{name}]({a.get('url')})" if a.get("url") else name)
    return lines


def _embeds_text(rec):
    if rec["embeds"]:
        return "\n".join(f"- {_clip(e, 200)}" for e in rec["embeds"][:5])
    if rec["n_embeds"]:
        return f"{rec['n_embeds']} embed(s), their text wasn't kept"
    return None


def transcript_line(rec):
    content = (rec["content"] or "").strip()
    if not content and rec["attachments"]:
        content = "(attachment only)"
    elif not content and rec["n_embeds"]:
        content = "(embed only)"
    line = f"{_when(rec['ts'])} <@{rec['author_id']}>: {content}"
    for a in rec["attachments"][:5]:
        line += f"\n-# 📎 {a.get('url') or a.get('filename')}"
    for e in rec["embeds"][:2]:
        line += f"\n-# 🔗 {_clip(e, 200)}"
    return line


def paginate(header, lines, limit=PAGE_LIMIT):
    """Chunk into embed-sized pages; one over-long line is hard-split rather than lost."""
    pages, cur = [], header or ""
    for line in lines:
        for piece in (line[i:i + limit] for i in range(0, len(line), limit)) if line else [""]:
            if cur and len(cur) + 1 + len(piece) > limit:
                pages.append(cur)
                cur = piece
            else:
                cur = piece if not cur else f"{cur}\n{piece}"
    if cur:
        pages.append(cur)
    return pages or [""]


# ------------------------------------------------------------------------ re-upload

async def _download(url, limit=MAX_FILE_BYTES):
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.content.read(limit + 1)
                return data if len(data) <= limit else None
    except Exception:
        log.debug("could not download %s", url, exc_info=True)
        return None


async def rehost(recs, client=None, budget=MAX_FILES):
    """Files to re-upload for these messages, best effort: Discord drops a deleted
    message's files from its CDN soon after, so the cached proxy copy is tried first,
    then the image-cache channel's copy, then the original link."""
    files, names = [], set()
    image_cache = getattr(client, "image_cache", None) or {}
    for rec in recs:
        for a in rec["attachments"]:
            if len(files) >= budget:
                return files, names
            if a.get("size") and a["size"] > MAX_FILE_BYTES:
                continue
            data = None
            obj = a.get("obj")
            if obj is not None:
                try:
                    data = await obj.read(use_cached=True)
                except Exception:
                    data = None
            if data is None:
                for url in (image_cache.get(rec["id"], {}).get(a.get("url")), a.get("url")):
                    if url:
                        data = await _download(url)
                        if data is not None:
                            break
            if data is None or len(data) > MAX_FILE_BYTES:
                continue
            name = a.get("filename") or "file"
            files.append(discord.File(io.BytesIO(data), filename=name))
            names.add(discord.utils.escape_markdown(name))
    return files, names


# -------------------------------------------------------------------------- sending

async def _log_channel(client):
    from lib.bot.event_handlers import _get_channel
    return await _get_channel(client, CHANNELS.BOT_DELETE_LOGS) or client.get_channel(CHANNELS.LOGS)


async def _send_pages(channel, title, pages, footer=None, files=None):
    shown = pages[:MAX_EMBED_PAGES]
    for i, desc in enumerate(shown):
        embed = discord.Embed(title=title if i == 0 else f"{title} (cont. {i + 1})", description=desc, color=COLOR)
        if footer and i == len(shown) - 1:
            embed.set_footer(text=footer)
        kwargs = {"files": files} if files and i == len(shown) - 1 else {}
        await channel.send(embed=embed, allowed_mentions=NO_PINGS, **kwargs)
    if len(pages) > MAX_EMBED_PAGES:
        await channel.send(embed=discord.Embed(
            title=f"{title} (truncated)", color=COLOR,
            description=f"...and {len(pages) - MAX_EMBED_PAGES} more pages not shown."),
            allowed_mentions=NO_PINGS)


def _post_link(guild_id, thread_id, message_id=None):
    base = f"https://discord.com/channels/{guild_id}/{thread_id}"
    return f"{base}/{message_id}" if message_id else base


def _thread_label(client, thread_id):
    thread = client.get_channel(int(thread_id)) if client else None
    name = getattr(thread, "name", None)
    if not name:
        rec = _newsfeed_record(thread_id)
        name = rec.get("title") if rec else None
    return f"<#{thread_id}>" + (f" ({discord.utils.escape_markdown(name)})" if name else "")


# -------------------------------------------------------------------------- handlers

async def handle_raw_message_delete(client, payload) -> None:
    """One message deleted inside a news post."""
    if not enabled():
        return
    try:
        cached = payload.cached_message
        rec = recover([payload.message_id], [cached] if cached is not None else None).get(payload.message_id)
        if not _known_news_thread(client, payload.channel_id, cached, rec):
            return
        guild = client.get_guild(payload.guild_id) if payload.guild_id else None
        author_id = rec["author_id"] if rec else None
        deleter = await find_deleter(guild, discord.AuditLogAction.message_delete,
                                     target_id=author_id, channel_id=payload.channel_id)
        me = getattr(client, "user", None)
        if rec and me and author_id == me.id and deleter is None:
            return      # Vic tidying up its own message
        channel = await _log_channel(client)
        if channel is None:
            return
        starter = int(payload.message_id) == int(payload.channel_id)
        title = "News Post Opening Message Deleted" if starter else "News Message Deleted"
        where = _thread_label(client, payload.channel_id)
        if rec is None:
            desc = (f"A message in {where} was deleted by {_deleter_text(deleter)}.\n\n"
                    "Its content was not cached, in the chronicle or in the archive.")
            files, rehosted = [], set()
        else:
            files, rehosted = await rehost([rec], client)
            desc = (f"A message from {_who(author_id)} in {where} was deleted by "
                    f"{_deleter_text(deleter, author_id)}.\n\n>>> "
                    + (_clip(rec["content"], 3000) if rec["content"] else "*(no text)*"))
        embed = discord.Embed(title=title, description=desc, color=COLOR)
        gid = payload.guild_id or getattr(guild, "id", 0)
        embed.add_field(name="Post", value=f"[Jump to post]({_post_link(gid, payload.channel_id)})")
        if rec is not None:
            embed.add_field(name="Sent", value=_when(rec["ts"]))
            atts = _attachment_lines(rec, rehosted)
            if atts:
                embed.add_field(name="Attachments", value=_clip("\n".join(atts), 1024), inline=False)
            em = _embeds_text(rec)
            if em:
                embed.add_field(name="Embeds", value=_clip(em, 1024), inline=False)
        embed.set_footer(text=f"Message ID {payload.message_id}"
                              + (f" · from the {rec['source']}" if rec and rec["source"] != "cache" else ""))
        if files:
            await channel.send(embed=embed, files=files, allowed_mentions=NO_PINGS)
        else:
            await channel.send(embed=embed, allowed_mentions=NO_PINGS)
    except Exception:
        log.error("Failed to log a deleted news message", exc_info=True)


async def handle_raw_bulk_delete(client, payload) -> None:
    """A purge inside a news post."""
    if not enabled():
        return
    try:
        cached = list(getattr(payload, "cached_messages", None) or [])
        recs = recover(payload.message_ids, cached)
        any_rec = next(iter(recs.values()), None)
        if not _known_news_thread(client, payload.channel_id, cached[0] if cached else None, any_rec):
            return
        guild = client.get_guild(payload.guild_id) if payload.guild_id else None
        deleter = await find_deleter(guild, discord.AuditLogAction.message_bulk_delete,
                                     target_id=payload.channel_id)
        channel = await _log_channel(client)
        if channel is None:
            return
        ordered = sorted(recs.values(), key=lambda r: (r["ts"] or 0, r["id"]))
        n = len(payload.message_ids)
        header = (f"**{n}** messages bulk-deleted in {_thread_label(client, payload.channel_id)} by "
                  f"{_deleter_text(deleter)}.\n[Jump to post]"
                  f"({_post_link(payload.guild_id or 0, payload.channel_id)})")
        missing = n - len(ordered)
        if missing > 0:
            header += f"\n-# {missing} message(s) could not be recovered."
        files, _ = await rehost(ordered, client)
        await _send_pages(channel, "News Messages Bulk Deleted", paginate(header, map(transcript_line, ordered)),
                          footer=f"Post ID {payload.channel_id}", files=files)
    except Exception:
        log.error("Failed to log a news bulk delete", exc_info=True)


async def handle_raw_thread_delete(client, payload) -> None:
    """A whole news post deleted: everything known about it, then its replies."""
    if not enabled() or getattr(payload, "parent_id", None) != config.NEWSFEED_FORUM_ID:
        return
    try:
        thread_id = int(payload.thread_id)
        thread = getattr(payload, "thread", None)
        state_rec = _newsfeed_record(thread_id) or {}
        guild = client.get_guild(payload.guild_id) if payload.guild_id else None
        deleter = await find_deleter(guild, discord.AuditLogAction.thread_delete, target_id=thread_id)
        channel = await _log_channel(client)
        if channel is None:
            return

        msgs = thread_replies(thread_id, client)
        starter_cached = getattr(thread, "starter_message", None) if thread is not None else None
        if starter_cached is None:
            getter = getattr(getattr(client, "_connection", None), "_get_message", None)
            starter_cached = getter(thread_id) if getter else None
        starter = (_from_message(starter_cached) if starter_cached is not None
                   else next((m for m in msgs if m["id"] == thread_id), None))
        if starter is None:
            starter = recover([thread_id]).get(thread_id)
        replies = [m for m in msgs if m["id"] != thread_id]

        title = getattr(thread, "name", None) or state_rec.get("title") or "unknown title"
        owner_id = getattr(thread, "owner_id", None) or (starter or {}).get("author_id")
        tags = [t.name for t in getattr(thread, "applied_tags", None) or []] or list(state_rec.get("tags") or [])
        created = discord.utils.snowflake_time(thread_id)
        count = getattr(thread, "message_count", None)

        desc = (f"**{discord.utils.escape_markdown(title)}**\n"
                f"Post by {_who(owner_id)}, opened {_when(created.timestamp())}, deleted by "
                f"{_deleter_text(deleter)}.")
        if starter is not None:
            desc += "\n\n>>> " + (_clip(starter["content"], 2800) if starter["content"] else "*(no text)*")
        else:
            desc += "\n\nThe opening message was not cached, in the chronicle or in the archive."
        files, rehosted = await rehost([starter] if starter else [], client)
        embed = discord.Embed(title="News Post Deleted", description=desc, color=COLOR)
        embed.add_field(name="Tags", value=", ".join(tags) if tags else "none")
        embed.add_field(name="Replies", value=str(len(replies)) + (f" known of {count}" if count is not None
                                                                     and count != len(replies) else ""))
        if state_rec.get("url"):
            embed.add_field(name="Story", value=_clip(state_rec["url"], 1024), inline=False)
        if starter is not None:
            atts = _attachment_lines(starter, rehosted)
            if atts:
                embed.add_field(name="Attachments", value=_clip("\n".join(atts), 1024), inline=False)
            em = _embeds_text(starter)
            if em:
                embed.add_field(name="Embeds", value=_clip(em, 1024), inline=False)
        embed.set_footer(text=f"Post ID {thread_id}")
        if files:
            await channel.send(embed=embed, files=files, allowed_mentions=NO_PINGS)
        else:
            await channel.send(embed=embed, allowed_mentions=NO_PINGS)
        if replies:
            reply_files, _ = await rehost(replies, client)
            await _send_pages(channel, "News Post Deleted: replies",
                              paginate(f"Replies in **{discord.utils.escape_markdown(title)}**, oldest first:",
                                       map(transcript_line, replies)),
                              footer=f"Post ID {thread_id}", files=reply_files)
    except Exception:
        log.error("Failed to log a deleted news post", exc_info=True)
