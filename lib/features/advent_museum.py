"""The Ghost of Christmas Past: an advent door (kind "museum") that hangs the opener's own most-reacted message of
the year in a gallery, framed, with a museum label beside it.

  find_exhibit   picks the message: the opener's own, from the calendar year, in a channel everyone can see,
                 not deleted, most reactions in total (the chronicle, cross-checked with Discord's own counts).
                 None when they have nothing with a reaction, and the door pays UKPence instead.
  render_png     draws it (templates via build_html, headless Chrome via screenshot_html) and caches the PNG in
                 ADVENT_DIR/museum, so each exhibit is drawn once.

The chronicle is read through its own read-only connection (never the recorder's shared one), by indexes only:
reactions(author_id, ts) for the reactions on their messages, reaction_counts by message id, messages by id.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import html
import io
import json
import logging
import os
import re
import sqlite3
from typing import Callable, Optional

import pytz

import config

log = logging.getLogger(__name__)

UK = pytz.timezone("Europe/London")
DISCORD_EPOCH_MS = 1420070400000
CANDIDATES = 25                # how many top messages to try before giving up (deleted, private channel...)
TEXT_LIMIT = 420               # characters of the message shown in the frame
LINE_LIMIT = 9
TOP_EMOJIS = 4                 # reactions listed on the label
# Reactions left off the label (they still count): it hangs in a gallery.
UNHUNG = {"\U0001F346", "\U0001F351", "\U0001F4A6", "\U0001F595", "\U0001F51E"}
W, H = 800, 540                # the design size; drawn at ZOOM for a crisp image
ZOOM = 2


# ---------------------------------------------------------------------------
# Picking the message
# ---------------------------------------------------------------------------

def year_bounds(year: int) -> tuple[int, int]:
    lo = UK.localize(dt.datetime(year, 1, 1)).timestamp()
    hi = UK.localize(dt.datetime(year + 1, 1, 1)).timestamp()
    return int(lo), int(hi)


def snowflake(ts: float) -> int:
    """The smallest Discord id made at epoch second `ts` (ids sort by time)."""
    return (int(ts * 1000) - DISCORD_EPOCH_MS) << 22


def connect(path: Optional[str] = None) -> sqlite3.Connection:
    """Its own read-only connection: ChronicleDB's is shared with the recorder behind a lock."""
    return sqlite3.connect(f"file:{path or config.CHRONICLE_DB_FILE}?mode=ro", uri=True, timeout=10)


def _key(emoji: str, emoji_id) -> str:
    return str(emoji_id) if emoji_id else str(emoji)


def ranked(conn: sqlite3.Connection, user_id: int, year: int, limit: int = CANDIDATES) -> list[dict]:
    """The member's most-reacted messages of `year`, best first (ties: the earlier message).

    Each: {message_id, channel_id, parent_id, content, attachments, ts, total, emojis: [{emoji, id, animated, n}]}.
    A reaction counts once per person per emoji, as Discord shows it: live add/remove events (the last one wins)
    and the backfill's snapshot, or Discord's own per-emoji total where that's higher (people who've since left).
    Only people's messages (no bots), not deleted, sent in that year."""
    lo, hi = year_bounds(year)
    lo_id, hi_id = snowflake(lo), snowflake(hi)
    last: dict = {}          # (message, emoji key, reactor) -> 'add' | 'remove', by event order
    meta: dict = {}          # emoji key -> (emoji, id, animated)
    for mid, reactor, emoji, emoji_id, animated, action in conn.execute(
            "SELECT message_id, user_id, emoji, emoji_id, animated, action FROM reactions "
            "WHERE author_id = ? AND ts >= ? AND message_id >= ? AND message_id < ? ORDER BY id",
            (int(user_id), lo, lo_id, hi_id)):
        k = _key(emoji, emoji_id)
        last[(mid, k, reactor)] = action
        meta.setdefault(k, (emoji, emoji_id, int(animated or 0)))
    per: dict = {}           # message -> {emoji key: n}
    for (mid, k, _), action in last.items():
        if action == "add":
            per.setdefault(mid, {}).setdefault(k, 0)
            per[mid][k] += 1
    if not per:
        return []
    ids = list(per)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for mid, k, emoji, emoji_id, count in conn.execute(
                f"SELECT message_id, emoji_key, emoji, emoji_id, count FROM reaction_counts "
                f"WHERE message_id IN ({','.join('?' * len(chunk))})", chunk):
            meta.setdefault(k, (emoji, emoji_id, 0))
            row = per.setdefault(mid, {})
            row[k] = max(row.get(k, 0), int(count or 0))
    order = sorted(per, key=lambda m: (-sum(per[m].values()), m))
    out = []
    # Walk down the ranking until enough of them are real, live, human messages of theirs.
    for i in range(0, len(order), 50):
        chunk = order[i:i + 50]
        rows = {r[0]: r for r in conn.execute(
            "SELECT message_id, channel_id, parent_id, content, attachments, ts, user_id, is_bot, deleted_ts "
            f"FROM messages WHERE message_id IN ({','.join('?' * len(chunk))})", chunk)}
        for mid in chunk:
            r = rows.get(mid)
            if r is None or int(r[6]) != int(user_id) or r[7] or r[8] or not (lo <= int(r[5]) < hi):
                continue
            emojis = sorted(({"emoji": meta[k][0], "id": meta[k][1], "animated": bool(meta[k][2]), "n": n}
                             for k, n in per[mid].items() if n > 0), key=lambda e: -e["n"])
            out.append({"message_id": mid, "channel_id": r[1], "parent_id": r[2], "content": r[3] or "",
                        "attachments": _attachments(r[4]), "ts": int(r[5]),
                        "total": sum(e["n"] for e in emojis), "emojis": emojis})
            if len(out) >= limit:
                return out
    return out


def _attachments(raw) -> list[dict]:
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [a for a in items if isinstance(a, dict)]


def is_image(att: dict) -> bool:
    ct = str(att.get("content_type") or "")
    name = str(att.get("filename") or "").lower()
    return ct.startswith("image/") or name.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))


def public_channel(client, channel_id: int, parent_id: Optional[int] = None) -> bool:
    """Everyone in the server can read it: not a staff room, not a private thread, not age-restricted. A thread the
    cache doesn't hold (archived) can't be vouched for, so it's skipped and the next message is tried."""
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    if guild is None:
        return False
    ch = guild.get_channel_or_thread(int(channel_id))
    if ch is None:
        return False                                   # gone, or a thread the cache can't vouch for
    import discord
    kind = getattr(ch, "type", None)
    if kind == discord.ChannelType.private_thread:
        return False
    if kind in (discord.ChannelType.public_thread, discord.ChannelType.news_thread):
        ch = getattr(ch, "parent", None)                # a thread is as public as its channel
        if ch is None:
            return False
    try:
        if ch.is_nsfw():
            return False
    except Exception:
        pass
    return bool(ch.permissions_for(guild.default_role).view_channel)


async def find_exhibit(client, user_id: int, year: int, conn_factory: Callable = connect) -> Optional[dict]:
    """The member's exhibit: their most-reacted public message of `year`, refreshed from Discord where it can be
    (current text, reactions and a working link to any picture). None when there's nothing to hang."""
    def query():
        conn = conn_factory()
        try:
            return ranked(conn, user_id, year)
        finally:
            conn.close()
    try:
        found = await asyncio.to_thread(query)
    except Exception:
        log.exception("advent museum: chronicle query failed for %s", user_id)
        return None
    for cand in found:
        if not public_channel(client, cand["channel_id"], cand.get("parent_id")):
            continue
        fresh = await _refresh(client, cand)
        if fresh is False:
            continue                                   # gone from Discord since: try the next one
        return fresh or cand
    return None


async def _refresh(client, cand: dict):
    """Discord's current copy of the message: dict, None when it can't be read just now, False when it's gone."""
    import discord
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    ch = guild.get_channel_or_thread(int(cand["channel_id"])) if guild else None
    if ch is None or not hasattr(ch, "fetch_message"):
        return None
    try:
        msg = await ch.fetch_message(int(cand["message_id"]))
    except discord.NotFound:
        return False
    except Exception:
        log.info("advent museum: couldn't refresh %s", cand["message_id"])
        return None
    out = dict(cand)
    out["content"] = msg.content or ""
    out["attachments"] = [{"url": a.url, "filename": a.filename, "content_type": a.content_type,
                           "width": a.width, "height": a.height} for a in msg.attachments]
    live = []
    for r in msg.reactions:
        e = r.emoji
        if isinstance(e, str):
            live.append({"emoji": e, "id": None, "animated": False, "n": int(r.count)})
        else:
            live.append({"emoji": getattr(e, "name", "") or "", "id": getattr(e, "id", None),
                         "animated": bool(getattr(e, "animated", False)), "n": int(r.count)})
    if live and sum(e["n"] for e in live) >= out["total"]:
        out["emojis"] = sorted(live, key=lambda e: -e["n"])
        out["total"] = sum(e["n"] for e in live)
    return out


def summary(ex: dict, channel: Optional[str] = None) -> dict:
    """What the page and the grid say about an exhibit, without the message itself."""
    return {"messageId": str(ex["message_id"]), "total": int(ex.get("total") or 0), "ts": int(ex["ts"]),
            "date": nice_date(ex["ts"]), "channel": channel,
            "emojis": [{"emoji": e.get("emoji"), "id": str(e["id"]) if e.get("id") else None, "n": int(e["n"])}
                       for e in (ex.get("emojis") or []) if e.get("id") or e.get("emoji") not in UNHUNG][:TOP_EMOJIS]}


def channel_name(client, channel_id: int) -> Optional[str]:
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    ch = guild.get_channel_or_thread(int(channel_id)) if guild else None
    name = getattr(ch, "name", None)
    return name.split("\uff5c")[-1] if name else None     # '💬｜general' -> 'general'


# ---------------------------------------------------------------------------
# The label
# ---------------------------------------------------------------------------

LATE_HOURS = {0, 1, 2, 3, 4}


def curator_note(ex: dict) -> str:
    """A short, dry line for the label, the same every time for the same message. Something about this message
    when there is something to say, else a general line."""
    text = (ex.get("content") or "").strip()
    words = len(text.split())
    top = (ex.get("emojis") or [{}])[0]
    top_e = top.get("emoji") if not top.get("id") else None
    when = dt.datetime.fromtimestamp(int(ex["ts"]), UK)
    pics = [a for a in ex.get("attachments") or [] if is_image(a)]
    n = int(ex.get("total") or 0)
    pick = int(ex["message_id"])
    notes = []
    if pics and ex.get("image_lost"):
        notes.append("The original image has not survived. Its reputation has.")
    elif pics and not text:
        notes.append("The artist let the picture do the talking. It was heard.")
    if "react" in text.lower():
        notes.append(("The artist asked for reactions. Unusually, the public obliged.",
                      f"Commissioned by the artist, who asked for reactions. The public delivered {n:,}.")[pick % 2])
    if text.rstrip().endswith("?"):
        notes.append("The work poses a question. The public answered in emoji.")
    if when.hour in LATE_HOURS:
        notes.append(f"Posted at {when.strftime('%I:%M %p').lstrip('0').lower()}, when the gallery should have been shut.")
    if top_e in ("\U0001F62D", "\U0001F480", "\U0001F602", "\U0001F923"):
        notes.append(f"Received, chiefly, with {top_e}. Critics consider this a compliment.")
    if text and words <= 3 and not pics:
        notes.append("Note the economy of means.")
    if words >= 60:
        notes.append("A major work. Few read it to the end; many reacted anyway.")
    if not notes:
        notes = [
            f"Of everything the artist said in {when.year}, this is what {n:,} people stopped for.",
            "Widely considered the artist's finest hour, at least by the artist.",
            "On loan from the artist, who has not been asked whether they want it back.",
        ]
    return notes[pick % len(notes)]


def medium(ex: dict) -> str:
    text = bool((ex.get("content") or "").strip())
    pics = any(is_image(a) for a in ex.get("attachments") or [])
    other = any(not is_image(a) for a in ex.get("attachments") or [])
    if pics and text:
        return "Text and image on Discord"
    if pics:
        return "Image on Discord"
    if other and text:
        return "Text and attachment on Discord"
    return "Text on Discord"


def nice_date(ts: int) -> str:
    d = dt.datetime.fromtimestamp(int(ts), UK)
    return f"{d.day} {d.strftime('%B %Y')}"


# ---------------------------------------------------------------------------
# The message, as Discord would show it
# ---------------------------------------------------------------------------

def esc(s) -> str:
    return html.escape(str(s), quote=True)


def clip(text: str, limit: int = TEXT_LIMIT, lines: int = LINE_LIMIT) -> str:
    """Cut a long message at a word, never inside a <...> token, and mark the cut."""
    text = (text or "").strip()
    cut = False
    parts = text.split("\n")
    if len(parts) > lines:
        text, cut = "\n".join(parts[:lines]), True
    if len(text) > limit:
        text, cut = text[:limit], True
        open_at = text.rfind("<")
        if open_at > text.rfind(">"):
            text = text[:open_at]
        if " " in text[-40:]:
            text = text[:text.rfind(" ")]
    text = text.rstrip(" ,.;:-\n")
    return text + "…" if cut else text


def emoji_url(emoji_id, animated: bool = False, size: int = 64) -> str:
    return f"https://cdn.discordapp.com/emojis/{int(emoji_id)}.{'gif' if animated else 'png'}?size={size}"


_TOKEN = re.compile(
    r"&lt;(?P<a>a?):(?P<ename>\w{1,32}):(?P<eid>\d{5,25})&gt;"
    r"|&lt;@!?(?P<user>\d{5,25})&gt;"
    r"|&lt;@&amp;(?P<role>\d{5,25})&gt;"
    r"|&lt;#(?P<chan>\d{5,25})&gt;"
    r"|&lt;t:(?P<ts>-?\d{1,12})(?::[a-zA-Z])?&gt;"
    r"|(?P<url>https?://[^\s<]+)")


def _url_label(url: str) -> str:
    u = html.unescape(url)
    m = re.match(r"https?://(?:www\.)?([^/]+)(/[^?#]*)?", u)
    if not m:
        return url
    host, path = m.group(1), (m.group(2) or "").rstrip("/")
    if host.endswith("discord.com") and path.startswith("/channels/"):
        return "a Discord message"
    label = host + path
    return esc(label if len(label) <= 36 else label[:34] + "…")


def _inline(s: str) -> str:
    """Discord's inline markdown on already-escaped text."""
    s = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\|\|(.+?)\|\|", r'<span class="spoiler">\1</span>', s)
    s = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"__(.+?)__", r"<u>\1</u>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", s)
    s = re.sub(r"~~(.+?)~~", r"<s>\1</s>", s)
    return s


def format_content(text: str, name_of: Callable[[str, int], Optional[str]] = lambda kind, i: None) -> str:
    """A message's text as HTML: mentions as names, custom emoji as pictures, links shortened, markdown kept
    simple. name_of(kind, id) names a 'user', 'role' or 'channel' (None: a generic stand-in)."""
    text = re.sub(r"```(?:\w+\n)?", "", text or "")
    out = []
    for raw in text.split("\n"):
        line = esc(raw)
        cls = ""
        m = re.match(r"^(#{1,3}) (.*)$", line)
        if m:
            cls, line = f"h{len(m.group(1))}", m.group(2)
        elif line.startswith("-# "):
            cls, line = "sub", line[3:]
        elif re.match(r"^&gt; ", line):
            cls, line = "quote", line[5:]
        elif re.match(r"^\s*[-*] ", line):
            line = "• " + re.sub(r"^\s*[-*] ", "", line)

        pieces, pos = [], 0
        for t in _TOKEN.finditer(line):
            pieces.append(_inline(line[pos:t.start()]))
            if t.group("eid"):
                pieces.append(f'<img class="cemoji" alt=":{esc(t.group("ename"))}:" '
                              f'src="{emoji_url(t.group("eid"), bool(t.group("a")))}">')
            elif t.group("user"):
                pieces.append(f'<span class="mention">@{esc(name_of("user", int(t.group("user"))) or "someone")}</span>')
            elif t.group("role"):
                pieces.append(f'<span class="mention">@{esc(name_of("role", int(t.group("role"))) or "a role")}</span>')
            elif t.group("chan"):
                pieces.append(f'<span class="mention">#{esc(name_of("channel", int(t.group("chan"))) or "a channel")}</span>')
            elif t.group("ts"):
                try:
                    pieces.append(esc(nice_date(int(t.group("ts")))))
                except (ValueError, OverflowError, OSError):
                    pieces.append(t.group(0))
            else:
                pieces.append(f'<span class="link">{_url_label(t.group("url"))}</span>')
            pos = t.end()
        pieces.append(_inline(line[pos:]))
        body = "".join(pieces)
        out.append(f'<div class="{cls}">{body}</div>' if cls else f"<div>{body or '&nbsp;'}</div>")
    # Only emoji, like Discord: draw them big.
    plain = re.sub(r"<img[^>]*>|\s", "", "".join(out).replace("<div>", "").replace("</div>", ""))
    jumbo = bool(out) and len(out) == 1 and plain == "" and "cemoji" in out[0]
    return ("<div class=\"jumbo\">" if jumbo else "") + "".join(out) + ("</div>" if jumbo else "")


# ---------------------------------------------------------------------------
# The picture
# ---------------------------------------------------------------------------

def _emoji_html(e: dict) -> str:
    if e.get("id"):
        return f'<img class="cemoji" alt=":{esc(e.get("emoji") or "")}:" src="{emoji_url(e["id"], e.get("animated"))}">'
    return f'<span class="uemoji">{esc(e.get("emoji") or "")}</span>'


def build_html(ex: dict, *, name: str, avatar: str, channel: str, door: int = 8,
               name_of: Callable = lambda kind, i: None, image: Optional[str] = None,
               member_since: Optional[int] = None) -> str:
    """The gallery wall. `image` is the message's picture as a data URI (or URL), when there is one to show."""
    when = dt.datetime.fromtimestamp(int(ex["ts"]), UK)
    stamp = when.strftime("%d/%m/%Y %H:%M")
    text = clip(ex.get("content") or "")
    body = format_content(text, name_of) if text else ""
    pics = [a for a in ex.get("attachments") or [] if is_image(a)]
    picture = ""
    if image:
        picture = f'<img class="pic" src="{esc(image)}">'
    elif pics:
        picture = '<div class="lost">The picture that hung here has not survived.</div>'
    size = "long" if len(text) > 200 or text.count("\n") >= 4 else "mid" if len(text) > 90 or "\n" in text else ""
    n = int(ex.get("total") or 0)
    tops = [e for e in ex.get("emojis") or [] if e.get("id") or e.get("emoji") not in UNHUNG][:TOP_EMOJIS]
    reacts = "".join(f'<span class="r">{_emoji_html(e)}<span class="rn">{int(e["n"]):,}</span></span>' for e in tops)
    since = f"Member since {member_since}" if member_since else "Member of UK Place"
    return _TEMPLATE.format(
        W=W, H=H, ZOOM=ZOOM, door=door, year=when.year,
        name=esc(name), avatar=esc(avatar), stamp=esc(stamp), channel=esc(channel),
        body=body, picture=picture, body_cls=size,
        work_cls=" ".join(c for c in ("has-pic" if picture else "", "wide" if size == "long" or picture else "") if c),
        label_top=170,
        date=esc(nice_date(ex["ts"])), medium=esc(medium(ex)), n=f"{n:,}", reacts_word="reaction" if n == 1 else "reactions",
        reacts=reacts, note=esc(curator_note(ex)), since=esc(since),
        accession=f"{when.year}.{door}.{int(ex['message_id']) % 10000:04d}",
    )


_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
@import url('https://fonts.googleapis.com/css2?family=Libre+Caslon+Display&family=Libre+Caslon+Text:ital,wght@0,400;1,400&family=Hanken+Grotesk:wght@400;500;600&family=Noto+Sans+Symbols+2&display=swap');
:root {{
  --wall: #2f4437;          /* Victorian gallery green */
  --skirting: #1c2a21;
  --gilt: #c29d55;
  --gilt-hi: #ead196;
  --gilt-lo: #7a5a26;
  --mount: #ece6d8;
  --label: #f3efe6;
  --ink: #26241f;
  --ink-soft: #5d584d;
  --lettering: #d8cdb2;
  --velvet: #7c1d24;
  --brass: #b8924f;
  --holly: #1f4a2c;
  --berry: #b3202a;
  --chat: #313338;
  --chat-text: #dbdee1;
  --chat-faint: #949ba4;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ background: var(--wall); }}
body {{ zoom: {ZOOM}; -webkit-font-smoothing: antialiased; }}
.room {{ position: relative; z-index: 0; width: {W}px; height: {H}px; overflow: hidden; background: var(--wall);
  font-family: 'Hanken Grotesk', 'Noto Sans Symbols 2', sans-serif; color: var(--ink); }}
.lettering {{ position: absolute; right: 36px; top: 34px; text-align: right; color: var(--lettering); }}
.lettering .t {{ font-family: 'Libre Caslon Display', serif; font-size: 31px; letter-spacing: -0.01em; line-height: 1.04; }}
.lettering .s {{ margin-top: 8px; font-size: 13px; opacity: 0.72; }}
.skirting {{ position: absolute; left: 0; right: 0; bottom: 0; height: 34px; background: var(--skirting); border-top: 3px solid #3c5446; }}
.hang {{ position: absolute; left: 36px; top: 96px; bottom: 96px; width: 470px; display: flex; align-items: center; justify-content: center; }}
/* the one picture light: its glow on the wall */
.wash {{ position: absolute; z-index: -1; left: 50%; top: -250px; width: 640px; height: 500px; margin-left: -320px;
  background: radial-gradient(closest-side, rgba(255,236,196,0.17), rgba(255,236,196,0.06) 60%, rgba(255,236,196,0)); }}
.frame {{ position: relative; padding: 14px; background:
  linear-gradient(135deg, var(--gilt-lo), var(--gilt-hi) 22%, var(--gilt) 45%, var(--gilt-hi) 70%, var(--gilt-lo));
  box-shadow: 0 18px 30px rgba(0,0,0,0.45), 0 3px 6px rgba(0,0,0,0.4); }}
.frame::after {{ content: ""; position: absolute; inset: 6px; border: 2px solid rgba(90,64,22,0.55);
  box-shadow: inset 0 0 0 1px rgba(255,236,180,0.35); pointer-events: none; }}
.light {{ position: absolute; left: 50%; top: -30px; width: 120px; margin-left: -60px; height: 30px; }}
.light .arm {{ position: absolute; left: 57px; top: 8px; width: 6px; height: 22px; background: #8c6d35; }}
.light .hood {{ position: absolute; left: 0; top: 0; width: 120px; height: 12px; border-radius: 6px 6px 10px 10px;
  background: linear-gradient(#d9b874, #8c6d35); box-shadow: 0 2px 3px rgba(0,0,0,0.35); }}
.holly {{ position: absolute; left: -26px; top: -22px; width: 82px; height: 68px; }}
.mount {{ background: var(--mount); padding: 26px 28px; box-shadow: inset 0 2px 5px rgba(0,0,0,0.35); }}
.work {{ width: 370px; min-height: 124px; background: var(--chat); padding: 14px 16px 16px; display: flex; gap: 12px; }}
.work.wide {{ width: 400px; }}
.avatar {{ width: 40px; height: 40px; border-radius: 50%; flex-shrink: 0; object-fit: cover; background: #5865f2; }}
.msg {{ min-width: 0; flex: 1; }}
.head {{ display: flex; align-items: baseline; gap: 8px; white-space: nowrap; }}
.who {{ color: #f2f3f5; font-weight: 600; font-size: 16px; overflow: hidden; text-overflow: ellipsis; max-width: 190px; }}
.when {{ color: var(--chat-faint); font-size: 11px; }}
.body {{ margin-top: 4px; color: var(--chat-text); font-size: 20px; line-height: 1.35; overflow-wrap: anywhere;
  max-height: 240px; overflow: hidden; }}
.body.mid {{ font-size: 16px; line-height: 1.4; }}
.body.long {{ font-size: 14px; line-height: 1.42; }}
.has-pic .body {{ font-size: 15px; max-height: 64px; }}
.body .h1 {{ font-size: 1.4em; font-weight: 600; color: #f2f3f5; line-height: 1.25; margin: 2px 0; }}
.body .h2 {{ font-size: 1.22em; font-weight: 600; color: #f2f3f5; line-height: 1.25; margin: 2px 0; }}
.body .h3 {{ font-size: 1.1em; font-weight: 600; color: #f2f3f5; }}
.body .sub {{ font-size: 0.8em; color: var(--chat-faint); }}
.body .quote {{ border-left: 3px solid #4e5058; padding-left: 9px; }}
.body strong {{ color: #f2f3f5; font-weight: 600; }}
.body code {{ background: #2b2d31; border-radius: 3px; padding: 0 3px; font-size: 0.88em; }}
.body .mention {{ background: rgba(88,101,242,0.3); color: #c9cdfb; border-radius: 3px; padding: 0 2px; font-weight: 500; }}
.body .link {{ color: #00a8fc; }}
.body .spoiler {{ background: #1e1f22; color: #1e1f22; border-radius: 3px; }}
.cemoji {{ width: 1.3em; height: 1.3em; vertical-align: -0.3em; object-fit: contain; }}
.jumbo .cemoji, .jumbo img.emoji {{ width: 52px; height: 52px; }}
img.emoji {{ width: 1.2em; height: 1.2em; vertical-align: -0.22em; }}
.pic {{ display: block; margin-top: 8px; max-width: 100%; max-height: 230px; border-radius: 6px; object-fit: contain; }}
.lost {{ margin-top: 8px; padding: 16px 12px; border: 1px dashed #4e5058; border-radius: 6px; color: var(--chat-faint);
  font-size: 13px; font-style: italic; }}
.label {{ position: absolute; left: 556px; top: {label_top}px; width: 214px; background: var(--label); padding: 15px 16px 13px;
  box-shadow: 0 5px 10px rgba(0,0,0,0.3), 0 1px 2px rgba(0,0,0,0.3); }}
.label .artist {{ font-weight: 600; font-size: 19px; line-height: 1.15; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.label .life {{ font-size: 13px; color: var(--ink-soft); margin-top: 2px; }}
.label .title {{ margin-top: 11px; font-family: 'Libre Caslon Text', serif; font-style: italic; font-size: 16px; line-height: 1.25; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }}
.label .title span {{ font-style: normal; }}
.label .medium {{ font-size: 13px; color: var(--ink-soft); margin-top: 2px; }}
.label .count {{ margin-top: 11px; font-size: 14px; font-weight: 600; }}
.label .reacts {{ margin-top: 4px; display: flex; flex-wrap: wrap; gap: 3px 10px; font-size: 14px; }}
.label .r {{ display: inline-flex; align-items: center; gap: 3px; white-space: nowrap; }}
.label .rn {{ font-variant-numeric: tabular-nums; color: var(--ink-soft); }}
.label img.emoji, .label .cemoji {{ width: 18px; height: 18px; vertical-align: -3px; }}
.label .note {{ margin-top: 11px; font-size: 14px; line-height: 1.38; }}
.label .acc {{ margin-top: 10px; font-size: 11px; color: var(--ink-soft); }}
.rope {{ position: absolute; left: 0; bottom: 0; width: 540px; height: 90px; }}
</style></head>
<body>
<div class="room">
  <div class="lettering"><div class="t">The Ghost of<br>Christmas Past</div><div class="s">Window {door}. The UK Place collection, {year}</div></div>
  <div class="hang"><div class="frame">
    <div class="wash"></div>
    <div class="light"><div class="arm"></div><div class="hood"></div></div>
    <div class="mount"><div class="work {work_cls}">
      <img class="avatar" src="{avatar}">
      <div class="msg">
        <div class="head"><span class="who">{name}</span><span class="when">{stamp}</span></div>
        <div class="body {body_cls}">{body}</div>
        {picture}
      </div>
    </div></div>
    <svg class="holly" viewBox="0 0 96 80">
      <path d="M48 44 C38 30 22 22 4 24 C9 27 8 31 4 33 C10 34 11 38 8 41 C14 41 16 45 14 49 C20 47 24 50 24 54 C30 50 40 48 48 44 Z" fill="var(--holly)"/>
      <path d="M48 44 C38 30 22 22 4 24" fill="none" stroke="#2f6a40" stroke-width="1.2"/>
      <path d="M50 42 C56 28 70 16 88 12 C84 17 86 20 90 23 C84 25 83 29 86 33 C80 32 77 36 78 40 C72 38 68 41 67 45 C62 41 56 41 50 42 Z" fill="#245534"/>
      <path d="M50 42 C56 28 70 16 88 12" fill="none" stroke="#357a4a" stroke-width="1.2"/>
      <circle cx="44" cy="47" r="5.5" fill="var(--berry)"/><circle cx="53" cy="48" r="5.5" fill="var(--berry)"/><circle cx="48" cy="55" r="5.5" fill="var(--berry)"/>
      <circle cx="42.5" cy="45.5" r="1.6" fill="rgba(255,255,255,0.5)"/><circle cx="51.5" cy="46.5" r="1.6" fill="rgba(255,255,255,0.5)"/><circle cx="46.5" cy="53.5" r="1.6" fill="rgba(255,255,255,0.5)"/>
    </svg>
  </div></div>
  <div class="label">
    <div class="artist">{name}</div>
    <div class="life">{since}</div>
    <div class="title">Message in #{channel}, <span>{year}</span></div>
    <div class="medium">{medium}</div>
    <div class="count">{n} {reacts_word}</div>
    <div class="reacts">{reacts}</div>
    <div class="note">{note}</div>
    <div class="acc">Gift of the artist. {accession}</div>
  </div>
  <div class="skirting"></div>
  <svg class="rope" viewBox="0 0 540 90">
    <path d="M 34 34 Q 270 96 506 34" fill="none" stroke="#4a1015" stroke-width="11" stroke-linecap="round"/>
    <path d="M 34 34 Q 270 96 506 34" fill="none" stroke="var(--velvet)" stroke-width="7.5" stroke-linecap="round"/>
    <path d="M 34 32 Q 270 92 506 32" fill="none" stroke="rgba(255,190,190,0.18)" stroke-width="1.6"/>
    <rect x="27" y="28" width="14" height="70" fill="var(--brass)"/><rect x="499" y="28" width="14" height="70" fill="var(--brass)"/>
    <circle cx="34" cy="24" r="10" fill="var(--brass)"/><circle cx="506" cy="24" r="10" fill="var(--brass)"/>
    <circle cx="31" cy="21" r="3.5" fill="rgba(255,240,200,0.45)"/><circle cx="503" cy="21" r="3.5" fill="rgba(255,240,200,0.45)"/>
  </svg>
</div>
<script src="https://cdn.jsdelivr.net/npm/@twemoji/api@15.1.0/dist/twemoji.min.js" crossorigin="anonymous"></script>
<script>if (window.twemoji) twemoji.parse(document.body, {{folder: 'svg', ext: '.svg'}});</script>
</body></html>
"""


# ---------------------------------------------------------------------------
# Drawing and caching
# ---------------------------------------------------------------------------

def _museum_dir() -> str:
    return os.path.join(getattr(config, "ADVENT_DIR", os.path.join(config.JSON_DATA_DIR, "advent")), "museum")


def png_path(user_id: int, message_id: int) -> str:
    return os.path.join(_museum_dir(), f"{int(user_id)}_{int(message_id)}.png")


_render_locks: dict = {}


async def _data_uri(client, url: str, max_side: int = 900) -> Optional[str]:
    """A picture as a data URI, shrunk so the page stays small. None when it can't be fetched."""
    session = getattr(client, "session", None)
    if session is None or not url:
        return None
    try:
        async with session.get(url) as resp:
            if resp.status != 200:
                return None
            raw = await resp.read()
    except Exception:
        return None

    def shrink():
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.seek(0)
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=86)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    try:
        return await asyncio.to_thread(shrink)
    except Exception:
        return None


def _namer(client):
    guild = client.get_guild(config.GUILD_ID) if client is not None else None

    def name_of(kind: str, i: int) -> Optional[str]:
        if guild is None:
            return None
        if kind == "user":
            m = guild.get_member(i)
            return getattr(m, "display_name", None)
        if kind == "role":
            r = guild.get_role(i)
            return getattr(r, "name", None)
        return channel_name(client, i)
    return name_of


async def render_png(client, user_id: int, ex: dict, door: int = 8) -> bytes:
    """The exhibit as a PNG, drawn once and kept in ADVENT_DIR/museum."""
    path = png_path(user_id, ex["message_id"])
    lock = _render_locks.setdefault(path, asyncio.Lock())
    async with lock:
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read()
        guild = client.get_guild(config.GUILD_ID) if client is not None else None
        member = guild.get_member(int(user_id)) if guild else None
        name = getattr(member, "display_name", None) or ex.get("name") or "A member"
        avatar_url = str(getattr(getattr(member, "display_avatar", None), "url", "") or
                         "https://cdn.discordapp.com/embed/avatars/0.png")
        from lib.core.image_processing import get_avatar_data_uri, screenshot_html
        avatar = await get_avatar_data_uri(client, avatar_url)
        channel = channel_name(client, ex["channel_id"]) or ex.get("channel") or "general"
        image = None
        pics = [a for a in ex.get("attachments") or [] if is_image(a)]
        if pics:
            image = await _data_uri(client, pics[0].get("url"))
            if image is None:
                ex = dict(ex, image_lost=True)
        joined = getattr(member, "joined_at", None)
        page = build_html(ex, name=name, avatar=avatar, channel=channel, door=door, name_of=_namer(client),
                          image=image, member_since=joined.year if joined else None)
        buf = await screenshot_html(page, size=(int(W * ZOOM), int(H * ZOOM)), element_selector=".room")
        data = buf.getvalue()
        os.makedirs(_museum_dir(), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        log.info("advent museum: drew %s for %s (%s bytes)", ex["message_id"], user_id, len(data))
        return data


def cached_png(user_id: int, message_id: int) -> Optional[bytes]:
    path = png_path(user_id, message_id)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return f.read()
