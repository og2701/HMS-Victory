"""The Ghost of Christmas Past: an advent door (kind "museum") that hangs the opener's own most-reacted message of
the year in a gallery, framed, with a museum label beside it.

  find_exhibit   picks the message: the opener's own, from the calendar year, in a channel everyone can see,
                 not deleted, text only (no pictures, voice notes, files, stickers or bare links), most reactions
                 in total (the chronicle, cross-checked with Discord's own counts).
                 Announcement channels don't count. None when they have nothing with a reaction, and the door
                 says so (it pays nothing).
  render_png     draws it as pixel art: build_html lays the room out on a 400 x 270 grid in three pixel typefaces
                 and shows it at four times the size with hard pixels (emoji alone keep their full detail), and
                 headless Chrome (screenshot_html) takes the picture. The PNG is cached in ADVENT_DIR/museum, so each exhibit is drawn once.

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
GRID_W, GRID_H = 400, 270      # the pixel-art grid the room is laid out on
SCALE = 4                      # each grid pixel is SCALE x SCALE in the PNG (1600 x 1080); only emoji are finer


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
            if not text_only({"content": r[3], "attachments": _attachments(r[4])}):
                continue                               # only words are hung (Owen, 7 Dec 2026)
            emojis = sorted(({"emoji": meta[k][0], "id": meta[k][1], "animated": bool(meta[k][2]), "n": n}
                             for k, n in per[mid].items() if n > 0), key=lambda e: -e["n"])
            out.append({"message_id": mid, "channel_id": r[1], "parent_id": r[2], "content": r[3] or "",
                        "attachments": _attachments(r[4]), "ts": int(r[5]),
                        "total": sum(e["n"] for e in emojis), "emojis": emojis})
            if len(out) >= limit:
                return out
    return out


_ONLY_LINKS = re.compile(r"(?:https?://\S+\s*)+")


def text_only(ex: dict) -> bool:
    """Words and nothing else: no picture, voice note, file or sticker, and not just a link (a GIF by another name)."""
    text = (ex.get("content") or "").strip()
    if not text or ex.get("attachments") or ex.get("stickers"):
        return False
    return not _ONLY_LINKS.fullmatch(text)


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
    """Everyone in the server can read it: not a staff room, not a private thread, not age-restricted, and not an
    announcement channel. A thread the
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
    if is_announcements(ch):
        return False                                    # staff notices aren't anyone's own finest hour (Owen, 7 Dec 2026)
    return bool(ch.permissions_for(guild.default_role).view_channel)


def is_announcements(ch) -> bool:
    """An announcement channel: Discord's own kind, the server's two by id, or anything named like one."""
    import discord
    known = {getattr(config.CHANNELS, "ANNOUNCEMENTS", 0), getattr(config.CHANNELS, "MINOR_ANNOUNCEMENTS", 0)}
    if getattr(ch, "type", None) == discord.ChannelType.news or getattr(ch, "id", None) in known:
        return True
    return "announcement" in str(getattr(ch, "name", "") or "").lower()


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
        shown = fresh or cand
        if not text_only(shown):
            continue                                   # edited into a picture post, a sticker, a bare link
        return shown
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
                           "width": a.width, "height": a.height,
                           "spoiler": bool(getattr(a, "is_spoiler", lambda: False)())}
                          for a in msg.attachments]
    out["stickers"] = bool(getattr(msg, "stickers", None))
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

# The curator's notes: short, dry lines for the label. Each rule below is something true of this message (what it
# says, how it's written, when and where it was posted, how it was received) with a few ways of saying it. A note is
# picked from the rules that fit, by the message's id, so the same message always gets the same line and two
# people rarely get the same one. Lines stay under about 95 characters so the label holds them. Fields: {n}
# reactions, {year}, {time}, {day}, {month}, {top} the leading emoji, {kinds} different emoji, {words}, {channel}.
_LAUGHS = {"\U0001F602", "\U0001F923", "\U0001F606", "\U0001F480", "\U0001F62D", "\U0001F639", "\U0001F605"}
_HEARTS = {"❤️", "❤", "♥️", "♥", "\U0001FA77", "\U0001F495", "\U0001F496", "\U0001F60D",
           "\U0001F970", "\U0001F49C", "\U0001F499", "\U0001F49A", "\U0001F9E1", "\U0001F49B", "\U0001F90D"}
_HYPE = {"\U0001F525", "\U0001F4AF", "\U0001F44F", "\U0001F64C", "\U0001F451", "\U0001F410", "⭐", "\U0001F31F"}
_DOUBT = {"\U0001F928", "\U0001F914", "\U0001F440", "\U0001F9D0", "\U0001F62C", "\U0001F633", "\U0001F480"}
_THUMBS = {"\U0001F44D", "\U0001F44E", "✅", "❌", "\U0001F44C"}
_SOMBRE = {"\U0001F622", "\U0001F61E", "\U0001F97A", "\U0001FAC2", "\U0001F54A\ufe0f", "\U0001F494", "\U0001F614",
           "\U0001F64F", "\U0001F625", "\U0001F63F", "\U0001F56F\ufe0f", "\U0001F5A4"}
_SWEARS = re.compile(r"\b(fuck\w*|shit\w*|bollocks|bloody|wank\w*|twat\w*|arse\w*|bastard\w*|piss\w*|crap|bugger\w*|"
                     r"knob\w*|tosser\w*|bellend\w*|git|sod)\b", re.I)

NOTES = {
    "asked": ["The artist asked for reactions. Unusually, the public obliged.",
              "Commissioned by the artist, who asked for reactions. The public delivered {n}.",
              "A rare case of the artist requesting reactions and receiving them.",
              "The artist requested reactions. The archive records {n}, and no sign of shame.",
              "Made to order: reactions were asked for, and reactions were supplied."],
    "question": ["The work poses a question. The public answered in emoji.",
                 "A question, put to the room. The room replied {n} times and settled nothing.",
                 "Scholars note the question was never answered, only reacted to.",
                 "The artist asked. {n} people responded without, strictly, answering."],
    "small_hours": ["Posted at {time}, when the gallery should have been shut.",
                    "Composed at {time}. The curators have chosen not to ask why.",
                    "A nocturne. Dated {time}, when sensible members were asleep.",
                    "Made at {time}, an hour the artist is understood to keep often.",
                    "Timestamped {time}. Nothing good is posted then, and yet here it hangs."],
    "early": ["Posted at {time}, before most of the server had found the kettle.",
              "An early work, in the literal sense: {time}.",
              "Made at {time}. The artist was up, and wanted everyone to know."],
    "work_hours": ["Posted at {time} on a {day}, presumably on someone else's time.",
                   "Made at {time} on a working {day}. The artist's employer is not credited.",
                   "A {day} piece, dated {time}. Produced, we assume, between meetings.",
                   "Composed during office hours. The gallery passes no comment."],
    "weekend": ["A weekend piece, made on a {day} with nothing better to do.",
                "Posted on a {day}. The artist's plans for the day are not recorded.",
                "{day} work. Leisure, it turns out, suits the artist."],
    "night_out": ["A {day} night piece. The artist was in, and it shows.",
                  "Posted at {time} on a {day}, when others were out.",
                  "{day} evening, {time}. The pub's loss was the gallery's gain."],
    "laughs": ["Received, chiefly, with {top}. Critics consider this a compliment.",
               "The public's verdict was {top}, given freely and at volume.",
               "Met with {top}. The artist insists that was the intention.",
               "Reviews were short. Most of them were {top}.",
               "It got a laugh. The gallery has checked, and it was the intended kind."],
    "hearts": ["Received with {top}. The gallery rarely sees this much sincerity.",
               "A tender work. The public answered with {top} and meant it.",
               "Unusually for this collection, people were nice about it.",
               "Warmly received. The curators were not prepared for that."],
    "hype": ["Received with {top}. The public does not hand those out lightly.",
             "Acclaimed on arrival. The leading review reads, in full, {top}.",
             "The crowd went {top}. The artist has mentioned it since.",
             "An immediate hit, by the standards of the room."],
    "doubt": ["The leading response was {top}. The artist calls it a success regardless.",
              "Received with {top}, which the gallery records without comment.",
              "A divisive work. The public's main contribution was {top}."],
    "thumbs": ["The public voted on it. The leading mark was {top}.",
               "Approved, in the main, by {top}. A committee could not have done better.",
               "Judged rather than admired: the top response was {top}."],
    "house_emoji": ["Received with :{top_name}:, one of the server's own. High praise, locally.",
                    "The leading response was :{top_name}:, which only makes sense here.",
                    "Honoured with :{top_name}:. Visitors from elsewhere will need it explained.",
                    "Answered in the local dialect, chiefly :{top_name}:."],
    "spelled": ["The public replied by spelling it out, one letter at a time.",
                "Its admirers answered in letters. Someone went to real effort.",
                "The reactions spell something. The gallery has chosen not to print it.",
                "Reviewed in block capitals, a letter per reaction."],
    "many_kinds": ["Drew {kinds} different emoji. The public could not agree on what it was.",
                   "{kinds} kinds of reaction. Critics remain split {kinds} ways.",
                   "A work open to interpretation: {kinds} different responses on record.",
                   "The public threw everything at it. {kinds} sorts of emoji stuck."],
    "one_kind": ["Every reaction was {top}. Rarely is the public so united.",
                 "{n} reactions and one opinion: {top}.",
                 "A unanimous reception. The vote was {top}, {n} times."],
    "brief": ["Note the economy of means.",
              "{words} words. The artist saw no need for more, and was right.",
              "A minimalist piece. Everything inessential has been left out, along with much else.",
              "Brevity, taken about as far as it goes.",
              "Small enough to miss. {n} people did not."],
    "one_word": ["A single word. The artist stands by it.",
                 "One word, carefully chosen, or possibly not.",
                 "The whole work is one word long. It got {n} reactions, which is {n} per word."],
    "long": ["A major work. Few read it to the end; many reacted anyway.",
             "At {words} words, the largest piece in the room. Benches are provided.",
             "An epic. The public reacted, which is quicker than reading it.",
             "Shown here in part. The rest is believed to go on in much the same way.",
             "{words} words. The artist had a lot to say and did not stop to check."],
    "shouted": ["Executed entirely in capitals. The artist wished to be heard.",
                "A loud work. Visitors are asked to read it at a distance.",
                "All capitals, all conviction.",
                "The artist's caps lock key is thought to have been on throughout."],
    "lowercase": ["Unpunctuated, as the artist intended. It has not been corrected.",
                  "No capitals and no full stop. The piece simply ends.",
                  "Written in one breath. Conservators were told to leave it alone.",
                  "A free-flowing work, untroubled by grammar."],
    "swearing": ["Contains strong language, which the gallery has decided is load-bearing.",
                 "Robust in its vocabulary. Parental guidance is suggested.",
                 "A frank piece. The language is the artist's own.",
                 "Not suitable for the gift shop."],
    "exclaimed": ["Note the punctuation, applied with some force.",
                  "An excitable work. The exclamation marks are original.",
                  "The artist felt strongly, and marked it accordingly."],
    "ellipsis": ["It trails off. What came next is not recorded.",
                 "The piece ends on three dots, and a great deal left unsaid.",
                 "Unfinished, deliberately, the artist says."],
    "mention": ["A portrait, of sorts: it names another member, who was not asked.",
                "Addressed to someone in particular. Everyone else read it too.",
                "The subject is named in the work. Their reaction is among the {n}.",
                "A dedication piece. The dedicatee's feelings are not on record."],
    "link": ["Mixed media: the work includes a link, which few are thought to have opened.",
             "Includes a link. The reactions suggest the caption did the work.",
             "The artist brought a source. The public reacted to the headline."],
    "numbers": ["Includes figures, which the gallery has not audited.",
                "A work with numbers in it. They have not been checked.",
                "Statistical in places. Sources were not supplied."],
    "only_emoji": ["A wordless piece. The public replied in kind.",
                   "No words at all. {n} people understood it anyway.",
                   "The artist said it with emoji, and was answered with emoji.",
                   "Pure symbol. The meaning is left to the visitor."],
    "laughing_at_self": ["The artist laughs within the work itself, to be safe.",
                         "Includes its own laughter. The public's was added afterwards.",
                         "The artist found it funny first. {n} others came round."],
    "confession": ["A confessional work. The artist tells us more than was asked.",
                   "First-person and unguarded. The gallery admires the nerve.",
                   "Autobiography. The artist is the subject, and not flattered."],
    "sorry": ["An apology, framed. Whether it was accepted is not recorded.",
              "The artist says sorry in it. The public's response was {top}.",
              "Contrition, as a medium."],
    "family": ["A domestic scene. The family have not been told it hangs here.",
               "The artist's relatives appear in the work, without a fee.",
               "Family life, observed at close range."],
    "food_drink": ["A still life, more or less. Refreshments are involved.",
                   "On the theme of food and drink, where the artist is at their strongest.",
                   "Concerns a meal or a drink. The server always turns out for those."],
    "weather": ["A landscape, in that it mentions the weather.",
                "In the great British tradition: a remark about the weather.",
                "The weather features. It usually does."],
    "economy": ["Concerns the server's economy, a subject that never fails to draw a crowd.",
                "A work about money that does not exist. {n} people cared deeply.",
                "On UKPence and its discontents.",
                "Financial in theme. This is not investment advice."],
    "vic": ["Vic is mentioned in the work. Vic has declined to comment on a work Vic is hanging.",
            "The ship's bot appears in it. The gallery declares an interest.",
            "Concerns Vic, who curated this, and has tried to stay impartial."],
    "sport": ["A sporting piece. The result is not what the artist hoped.",
              "On the subject of sport, about which the server is never calm.",
              "Concerns a match. Feelings ran high, as the reactions show."],
    "politics": ["A political work. The gallery takes no side and hung it anyway.",
                 "On affairs of state. The public responded {n} times and nothing changed.",
                 "Topical, at the time. The comment section is not on display."],
    "blockbuster": ["{n} reactions. The gallery has had to widen the doors.",
                    "A blockbuster. {n} people reacted, and there was a queue.",
                    "Among the most-reacted works in the building, at {n}.",
                    "{n} reactions. Timed tickets are advised."],
    "popular": ["{n} reactions: a strong showing by any reasonable standard.",
                "Well attended. {n} people stopped, which for this server is a crowd.",
                "A popular piece. {n} visitors left a mark on it."],
    "modest": ["A quiet success. {n} reactions, each one meant.",
               "{n} reactions. Small, but the artist's best, and so it hangs.",
               "A cult favourite, in that its following numbers {n}.",
               "Not widely seen. Those who saw it reacted, all {n} of them."],
    "single": ["One reaction. The identity of the admirer is known to the gallery.",
               "Its entire reception was a single {top}. It was enough to hang it.",
               "Seen by many, reacted to by one. That one is thanked."],
    "december": ["A seasonal work, made in December and hung without delay.",
                 "Recent. The paint, so to speak, is still wet.",
                 "From this very month. History has not yet had its say."],
    "january": ["An early work, from January, when the year still had promise.",
                "Dated January. The artist peaked early and has been coasting since.",
                "From the first weeks of {year}. Nothing since has topped it."],
    "summer": ["A summer piece, from {month}. The light was better then.",
               "Made in {month}, on what may have been the warm day.",
               "From the artist's {month} period, generally thought their best."],
    "autumn": ["An autumn work, from {month}. The evenings were drawing in.",
               "Dated {month}. The clocks, like the artist, were about to go back.",
               "From {month}, when there was little else to do."],
    "spring": ["A spring piece, from {month}. The artist was full of ideas, and this was one.",
               "Dated {month}. Things were looking up, briefly."],
    "general_room": ["Hung in #{channel}, the busiest room in the building, and still noticed.",
                     "It stood out in #{channel}, where very little does for long.",
                     "Made in #{channel}, in front of everyone."],
    "side_room": ["First shown in #{channel}, a room few visitors find.",
                  "Found in #{channel}, of all places.",
                  "From #{channel}. The gallery had to ask where that was.",
                  "A #{channel} piece, brought out here for a wider audience."],
    "memes": ["From #{channel}, where the competition is stiff and the standards are not.",
              "It held its own in #{channel}. That is harder than it sounds."],
    "casino": ["Made in #{channel}. The house, for once, did not win.",
               "From the casino floor. The artist's balance at the time is not recorded."],
    "general": ["Of everything the artist said in {year}, this is what {n} people stopped for.",
                "Widely considered the artist's finest hour, at least by the artist.",
                "On loan from the artist, who has not been asked whether they want it back.",
                "The artist said a great deal in {year}. This is the part that landed.",
                "Selected from a large body of work, most of it ignored.",
                "The artist's most celebrated piece of {year}. The bar is where it is.",
                "Posted on a {day} in {month}, and not bettered since.",
                "Acquired for the collection at no cost, which seemed fair.",
                "A career high. The artist is encouraged to keep posting all the same.",
                "The gallery makes no claim that it is good. Only that it was the most reacted.",
                "It took the artist a moment to write and the whole of {year} to top. They did not.",
                "Regarded as a turning point, though nobody can say from what to what.",
                "Shown as found. No restoration was attempted.",
                "{n} people reacted. The artist has thanked none of them.",
                "The artist's breakout work. What they broke out of is unclear.",
                "Hung at eye level, so that it cannot be avoided.",
                "Critics were divided. The reaction count was not.",
                "Dated {day}, {time}. The artist has posted since, to less effect.",
                "Believed to be sincere.",
                "The label is longer than the thought that went into the work. It has {n} reactions.",
                "Insured for a nominal sum.",
                "Please do not touch the exhibit. It has been through enough."],
}


_AMBIENT = {"december", "january", "summer", "autumn", "spring", "general_room", "side_room", "popular", "modest"}


def _note_rules(ex: dict) -> list[str]:
    """The names of every rule in NOTES that is true of this message (never "general")."""
    text = (ex.get("content") or "").strip()
    low = text.lower()
    bare = re.sub(r"<a?:\w+:\d+>|https?://\S+|<[@#][!&]?\d+>", " ", text)       # words only
    words = len(bare.split())
    letters = [c for c in bare if c.isalpha()]
    emojis = ex.get("emojis") or []
    top = emojis[0] if emojis else {}
    top_e = top.get("emoji") if not top.get("id") else None
    when = dt.datetime.fromtimestamp(int(ex["ts"]), UK)
    n = int(ex.get("total") or 0)
    channel = str(ex.get("channel") or "").lower()
    out = []

    def has(*needles):
        return any(re.search(rf"\b{w}\b", low) for w in needles)

    if "react" in low:
        out.append("asked")
    if text.endswith("?"):
        out.append("question")
    if when.hour < 5:
        out.append("small_hours")
    elif when.hour < 8:
        out.append("early")
    elif when.weekday() < 5 and 9 <= when.hour < 17:
        out.append("work_hours")
    if when.weekday() >= 5 and 8 <= when.hour < 20:
        out.append("weekend")
    if when.weekday() in (4, 5) and when.hour >= 20:
        out.append("night_out")
    if top_e in _LAUGHS:
        out.append("laughs")
    elif top_e in _HEARTS:
        out.append("hearts")
    elif top_e in _HYPE:
        out.append("hype")
    elif top_e in _DOUBT:
        out.append("doubt")
    elif top_e in _THUMBS:
        out.append("thumbs")
    elif top.get("id") and re.fullmatch(r"\w{2,24}", str(top.get("emoji") or "")):
        out.append("house_emoji")
    if sum(1 for e in emojis if not e.get("id") and re.fullmatch("[\U0001F1E6-\U0001F1FF]", str(e.get("emoji") or ""))) >= 3:
        out.append("spelled")
    if len(emojis) >= 8:
        out.append("many_kinds")
    if len(emojis) == 1 and n >= 4 and top_e:
        out.append("one_kind")
    if _only_emoji(text) or (text and not bare.strip() and "<" in text):
        out.append("only_emoji")
    elif words == 1:
        out.append("one_word")
    elif 0 < words <= 3:
        out.append("brief")
    if words >= 60:
        out.append("long")
    if len(letters) >= 6 and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        out.append("shouted")
    if len(letters) >= 25 and not any(c.isupper() for c in letters) and not re.search(r"[.!?]", bare):
        out.append("lowercase")
    if _SWEARS.search(low):
        out.append("swearing")
    if text.count("!") >= 2:
        out.append("exclaimed")
    if re.search(r"\.\.\.|…", text):
        out.append("ellipsis")
    if re.search(r"<@!?\d+>", text):
        out.append("mention")
    if re.search(r"https?://", text):
        out.append("link")
    if re.search(r"\d+\s?%|£\s?\d|\b\d{3,}\b", bare):
        out.append("numbers")
    if has("lol", "lmao", "lmfao", "haha\\w*", "hehe\\w*", "rofl"):
        out.append("laughing_at_self")
    if re.match(r"(i|i'm|im|i've|ive|my)\b", low) and words >= 6:
        out.append("confession")
    if has("sorry", "apologies", "apologise", "my bad"):
        out.append("sorry")
    if has("mum", "mom", "dad", "nan", "gran", "grandad", "sister", "brother", "wife", "husband", "missus", "kids?"):
        out.append("family")
    if has("tea", "pint", "pints", "pub", "beer", "curry", "kebab", "greggs", "chips", "dinner", "breakfast", "biscuits?",
           "pizza", "sausage roll", "roast", "takeaway", "spoons"):
        out.append("food_drink")
    if has("rain\\w*", "weather", "snow\\w*", "sunny", "heatwave", "freezing", "drizzle"):
        out.append("weather")
    if has("ukp", "ukpence", "shutcoins?", "bonds?", "casino", "jackpot", "tax"):
        out.append("economy")
    if has("vic", "victory"):
        out.append("vic")
    if has("football", "match", "england", "goal", "arsenal", "united", "city", "spurs", "liverpool", "chelsea", "villa",
           "f1", "cricket", "rugby", "var", "penalt\\w+"):
        out.append("sport")
    if has("labour", "tory", "tories", "reform", "starmer", "farage", "election", "parliament", "mp", "government", "brexit"):
        out.append("politics")
    if n >= 50:
        out.append("blockbuster")
    elif n >= 20:
        out.append("popular")
    elif n == 1:
        out.append("single")
    elif n <= 4:
        out.append("modest")
    month = when.month
    out.append({12: "december", 1: "january"}.get(month) or ("summer" if month in (6, 7, 8) else
               "autumn" if month in (9, 10, 11) else "spring" if month in (3, 4, 5) else ""))
    if channel:
        if channel == "general":
            out.append("general_room")
        elif "meme" in channel:
            out.append("memes")
        elif "casino" in channel:
            out.append("casino")
        elif re.fullmatch(r"[\w -]{2,24}", channel):
            out.append("side_room")
    return [r for r in out if r in NOTES]


def _note_fields(ex: dict) -> dict:
    emojis = ex.get("emojis") or []
    top = emojis[0] if emojis else {}
    when = dt.datetime.fromtimestamp(int(ex["ts"]), UK)
    bare = re.sub(r"<a?:\w+:\d+>|https?://\S+|<[@#][!&]?\d+>", " ", ex.get("content") or "")
    fields = {"n": f"{int(ex.get('total') or 0):,}", "year": when.year, "day": when.strftime("%A"), "month": when.strftime("%B"),
              "time": when.strftime("%I:%M %p").lstrip("0").lower(), "top": top.get("emoji") if not top.get("id") else "",
              "top_name": top.get("emoji") or "", "kinds": len(emojis), "words": len(bare.split()),
              "channel": ex.get("channel") or "general"}
    return fields


def curator_notes(ex: dict) -> list[str]:
    """Every line that could go on this message's label, filled in."""
    fields = _note_fields(ex)
    out = []
    for rule in _note_rules(ex) + ["general"]:
        for line in NOTES[rule]:
            if "{top}" in line and not fields["top"]:
                continue                                   # the leading emoji is a server one: no glyph to print
            out.append(line.format(**fields))
    return out


def curator_note(ex: dict) -> str:
    """A short, dry line for the label, the same every time for the same message: a rule that fits it is picked by
    the message's id (the general lines count as one rule, so they still turn up), then one of that rule's lines."""
    text = (ex.get("content") or "").strip()
    pics = [a for a in ex.get("attachments") or [] if is_image(a)]
    others = [a for a in ex.get("attachments") or [] if not is_image(a)]
    # Messages with something attached aren't hung any more, but an old cached exhibit can still be drawn.
    if pics and pics[0].get("spoiler"):
        return "The artist asked that it be kept covered. It drew a crowd anyway."
    if pics and ex.get("image_lost"):
        return "The original image has not survived. Its reputation has."
    if pics and not text:
        return "The artist let the picture do the talking. It was heard."
    if others and not text:
        return ("A moving picture, which a frame can't show. You had to be there." if _kind(others[0]) == "video"
                else "The work itself is kept in the archive. Its reception is on record.")
    emojis = ex.get("emojis") or []
    sad = sum(int(e.get("n") or 0) for e in emojis[:3] if not e.get("id") and e.get("emoji") in _SOMBRE)
    if sad and (emojis[0].get("emoji") in _SOMBRE or sad * 3 >= int(ex.get("total") or 0)):
        return "Received with care. The gallery has nothing to add."      # bad news isn't material
    import hashlib
    seed = int(hashlib.md5(str(int(ex["message_id"])).encode()).hexdigest(), 16)
    fields = _note_fields(ex)
    fits = _note_rules(ex)
    # What the message says and how it landed come first. The season, the room and a middling count are true of
    # nearly everything, so together with the general lines they share a single turn.
    slots = [[r] for r in fits if r not in _AMBIENT] + [[r for r in fits if r in _AMBIENT] + ["general"]]
    for step in range(len(slots)):
        slot = slots[(seed + step) % len(slots)]
        lines = [ln for r in slot for ln in NOTES[r] if fields["top"] or "{top}" not in ln]
        if lines:
            return lines[(seed // 1009) % len(lines)].format(**fields)
    return NOTES["general"][1]


def _kind(att: dict) -> str:
    """What an attachment is, in a word for the label."""
    ct = str(att.get("content_type") or "")
    name = str(att.get("filename") or "").lower()
    if att.get("sticker"):
        return "sticker"
    if att.get("gif") or ct == "image/gif" or name.endswith(".gif"):
        return "GIF"
    if is_image(att):
        return "image"
    if ct.startswith("video/") or name.endswith((".mp4", ".mov", ".webm")):
        return "video"
    if ct.startswith("audio/") or name.endswith((".mp3", ".ogg", ".wav", ".m4a")):
        return "sound"
    return "attachment"


def medium(ex: dict) -> str:
    text = bool((ex.get("content") or "").strip())
    atts = ex.get("attachments") or []
    pics = [a for a in atts if is_image(a)]
    shown = pics or atts
    if not shown:
        return "Text on Discord"
    noun = _kind(shown[0])
    if pics and len(pics) > 1 and noun == "image":
        noun = "images"
    return f"Text and {noun} on Discord" if text else f"{noun[0].upper()}{noun[1:]} on Discord"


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


def _fonts_css() -> str:
    """The three pixel fonts, inlined (data/fonts, all OFL) so the page needs no network for its type."""
    global _FONTS_CSS
    if _FONTS_CSS is None:
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "fonts")
        out = []
        for family, name in (("Jacquard", "Jacquard12.ttf"), ("Jersey", "Jersey10.ttf"), ("Tiny", "Tiny5.ttf")):
            try:
                with open(os.path.join(root, name), "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
                out.append(f"@font-face{{font-family:'{family}';src:url(data:font/ttf;base64,{b64}) format('truetype');}}")
            except OSError:
                log.warning("advent museum: font %s is missing", name)
        _FONTS_CSS = "\n".join(out)
    return _FONTS_CSS


_FONTS_CSS: Optional[str] = None


def _pixel_circle(d: int) -> str:
    """A CSS clip-path polygon for a circle of diameter d with stepped (not smoothed) edges."""
    r = d / 2
    spans = []
    for y in range(d):
        w = int((r * r - (y + 0.5 - r) ** 2) ** 0.5 + 0.5)
        spans.append((int(r) - w, int(r) + w))
    pts = []
    for y, (lo, _) in enumerate(spans):
        pts += [(lo, y), (lo, y + 1)]
    for y in range(d - 1, -1, -1):
        hi = spans[y][1]
        pts += [(hi, y + 1), (hi, y)]
    return "polygon(" + ",".join(f"{x}px {y}px" for x, y in pts) + ")"


_EMOJI_ONLY = re.compile(
    "^(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2190-\u21FF\u2B00-\u2BFF\u2300-\u23FF\u00A9\u00AE\u203C\u2049\u2122\u2139\u3030\u303D\u3297\u3299]"
    "|[\uFE0F\u200D\u20E3\U000E0020-\U000E007F]|[#*0-9]\uFE0F?\u20E3|\\s)+$")


def note_html(ex: dict) -> str:
    """The curator's note for the label. Where it names the leading server emoji, the emoji itself is shown
    (a plain one is already a glyph in the line, which the page draws as a picture like any other)."""
    out = esc(curator_note(ex))
    top = (ex.get("emojis") or [{}])[0]
    if top.get("id") and top.get("emoji"):
        # kept on one line with any full stop or comma after it, so a line never starts with the punctuation
        out = re.sub(re.escape(f":{esc(top['emoji'])}:") + r"([.,]?)",
                     lambda m: f'<span class="nw">{_emoji_html(top)}{m.group(1)}</span>', out)
    return out


def _only_emoji(text: str) -> bool:
    """Nothing but a few emoji: Discord draws those big, and so does the frame."""
    t = (text or "").strip()
    return bool(t) and len(t) <= 24 and bool(_EMOJI_ONLY.match(t)) and not t.isdigit()


def _large_face_has(text: str) -> bool:
    """Whether Jersey 10 (Latin only) can set this. Greek, Cyrillic and the like go in Tiny5, which has them."""
    return not any(0x0370 <= ord(ch) <= 0x1FFF for ch in text or "")


def _fit(size, max_w: int, max_h: int) -> Optional[tuple[int, int]]:
    """A picture's whole-pixel size on the grid, kept inside max_w x max_h."""
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        return None
    if w <= 0 or h <= 0:
        return None
    k = min(max_w / w, max_h / h)
    return max(1, round(w * k)), max(1, round(h * k))


def build_html(ex: dict, *, name: str, avatar: str, channel: str, door: int = 8,
               name_of: Callable = lambda kind, i: None, image: Optional[str] = None,
               member_since: Optional[int] = None, image_size=None) -> str:
    """The gallery wall, as a GRID_W x GRID_H room where one CSS pixel is one pixel of the pixel art, shown at
    SCALE times its size. Emoji are the one thing drawn at full resolution (Owen, 7 Dec 2026). `image` is the message's picture as a data URI (or URL), when there is one
    to show, and `image_size` its (width, height) when known."""
    when = dt.datetime.fromtimestamp(int(ex["ts"]), UK)
    day, hm = when.strftime("%d/%m/%Y"), when.strftime("%H:%M")
    text = clip(ex.get("content") or "")
    body = format_content(text, name_of) if text else ""
    pics = [a for a in ex.get("attachments") or [] if is_image(a)]
    lines = text.count("\n") + 1 if text else 0
    # A long message is set in the small face, and so is one in a script the large face can't draw.
    small = len(text) > 150 or lines >= 5 or not _large_face_has(text) or (bool(pics) and (len(text) > 40 or lines > 2))
    big_emoji = _only_emoji(text) or body.startswith('<div class="jumbo">')
    others = [a for a in ex.get("attachments") or [] if not is_image(a)]
    picture, fit = "", None
    if pics and pics[0].get("spoiler"):
        picture = '<div class="lost">Kept behind a curtain. The artist marked it a spoiler.</div>'
    elif image:
        fit = _fit(image_size, 192, 94 if not text else 60 if big_emoji else 68 if small else 76)
        dims = f' style="width:{fit[0]}px;height:{fit[1]}px"' if fit else ""
        picture = f'<img class="pic" src="{esc(image)}"{dims}>'
        if len(pics) > 1:                                      # one frame, one picture: the rest are counted
            picture = f'<div class="hung">{picture}<span class="more">+{len(pics) - 1}</span></div>'
    elif pics:
        picture = '<div class="lost">The picture that hung here has not survived.</div>'
    elif others:
        mark = '<span class="play"></span>' if _kind(others[0]) == "video" else ""
        picture = f'<div class="file">{mark}<span class="fn">{esc(others[0].get("filename") or "attachment")}</span></div>'
    wide = bool(picture) or small or len(text) > 56 or lines >= 3
    n = int(ex.get("total") or 0)
    tops = [e for e in ex.get("emojis") or [] if e.get("id") or e.get("emoji") not in UNHUNG][:TOP_EMOJIS]
    reacts = "".join(f'<span class="r">{_emoji_html(e)}<span class="rn">{int(e["n"]):,}</span></span>' for e in tops)
    since = f"Member since {member_since}" if member_since else "Member of UK Place"
    work_cls = " ".join(c for c in ("work", "has-pic" if picture else "", "wide" if wide else "") if c)
    work_style = ""
    if image and fit and len(text) <= 40:                      # a tall picture gets a narrower frame, not a bare wall
        work_style = f' style="width:{max(150, fit[0] + 13)}px"'
    if big_emoji and not body.startswith('<div class="jumbo">'):
        body = f'<div class="jumbo">{body}</div>'
    name_cls = "" if _large_face_has(name) else " plainface"
    body_cls = " ".join(c for c in ("body", "small" if small else "", "short" if picture and not big_emoji else "") if c)
    body_html = f'<div class="{body_cls}">{body}</div>' if body else ""
    accession = f"{when.year}.{door}.{int(ex['message_id']) % 10000:04d}"
    reacts_word = "reaction" if n == 1 else "reactions"
    css = _CSS.replace("/*FONTS*/", _fonts_css()).replace("/*CIRCLE*/", _pixel_circle(24))
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
{css}
</style></head>
<body>
<div class="stage"><div class="room">
  <canvas id="wall" width="{GRID_W}" height="{GRID_H}"></canvas>
  <div class="lettering"><div class="t">The Ghost of<br>Christmas Past</div><div class="s">Window {door}. UK Place, {when.year}</div></div>
  <div class="frame" id="frame"><div class="mount"><div class="{work_cls}"{work_style}>
    <div class="row">
      <img class="avatar" src="{esc(avatar)}">
      <div class="msg">
        <div class="head"><span class="who{name_cls}">{esc(name)}</span><span class="when">{esc(day)} {esc(hm)}</span></div>
        {body_html}
      </div>
    </div>
    {picture}
  </div></div></div>
  <div class="label" id="label">
    <div class="artist{name_cls}">{esc(name)}</div>
    <div class="life">{esc(since)}</div>
    <div class="title">Message in #{esc(channel)}, {when.year}</div>
    <div class="medium">{esc(medium(ex))}</div>
    <div class="count">{n:,} {reacts_word}</div>
    <div class="reacts">{reacts}</div>
    <div class="note">{note_html(ex)}</div>
    <div class="acc">Gift of the artist. {accession}</div>
  </div>
  <canvas id="front" width="{GRID_W}" height="{GRID_H}"></canvas>
</div></div>
<script src="https://cdn.jsdelivr.net/npm/@twemoji/api@15.1.0/dist/twemoji.min.js" crossorigin="anonymous"></script>
<script>if (window.twemoji) twemoji.parse(document.body, {{folder: 'svg', ext: '.svg'}});</script>
<script>
{_JS}
</script>
</body></html>
"""


# Everything is on a 400 x 270 grid. Type is three pixel faces at the size where one font unit is one grid pixel:
# Jacquard 12 (21px) for the lettering on the wall, Jersey 10 (18.667px) for names and the message, Tiny5 (8px) for
# the small print. Line heights keep each baseline on a whole pixel. Nothing is smoothed, rounded or blurred.
_CSS = """
/*FONTS*/
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { background: #3a0f16; }
body { font-synthesis: none; -webkit-font-smoothing: none; }
.stage { width: 1600px; height: 1080px; overflow: hidden; }
.room { position: relative; width: 400px; height: 270px; overflow: hidden; background: #5a1a23;
  transform: scale(4); transform-origin: 0 0;
  font-family: 'Tiny', sans-serif; font-size: 8px; line-height: 9px; color: #2a221c; }
canvas { image-rendering: pixelated; }
#wall, #front { position: absolute; left: 0; top: 0; }
#front { z-index: 5; }
.big { font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 12px; }
.lettering { position: absolute; right: 10px; top: 13px; text-align: right; color: #f0d68a; text-shadow: 1px 1px 0 #2b0a10; }
.lettering .t { font-family: 'Jacquard', 'Jersey', serif; font-size: 21px; line-height: 17px; }
.lettering .s { margin-top: 5px; color: #dcb6a2; }

.frame { position: absolute; left: 14px; top: 50px; padding: 11px; }
.mount { background: #e9e0c8; padding: 9px 10px; box-shadow: inset 1px 1px 0 #a99c7c, inset 2px 2px 0 #cfc4a6; }
.work { width: 170px; min-height: 40px; background: #313338; padding: 6px 7px 6px 6px;
  box-shadow: -1px -1px 0 #a99c7c, 1px 1px 0 #fffbea; }
.work.wide { width: 206px; }
.row { display: flex; gap: 6px; }
.avatar { width: 24px; height: 24px; flex-shrink: 0; object-fit: cover; background: #5865f2; clip-path: /*CIRCLE*/;
  image-rendering: pixelated; }
.msg { min-width: 0; flex: 1; }
.head { display: flex; align-items: baseline; gap: 5px; white-space: nowrap; }
.who { font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 12px; color: #f2f3f5;
  overflow: hidden; text-overflow: ellipsis; max-width: 96px; padding-bottom: 3px; margin-bottom: -3px; }
.wide .who { max-width: 118px; }
.head.stack { display: block; }
.head.stack .who { display: block; max-width: 100%; }
.head.stack .when { display: block; }
.when { color: #949ba4; }
.body { margin-top: 1px; color: #dbdee1; font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 14px;
  overflow-wrap: anywhere; max-height: 98px; overflow: hidden; position: relative; }
.body.small { font-family: 'Tiny', sans-serif; font-size: 8px; line-height: 9px; max-height: 99px; }
.body.short { max-height: 28px; }
.body.small.short { max-height: 36px; }
.body .h1, .body .h2, .body .h3 { font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 14px; color: #ffffff; }
.body .sub { font-family: 'Tiny', sans-serif; font-size: 8px; color: #949ba4; }
.body .quote { border-left: 2px solid #4e5058; padding-left: 4px; }
.body strong { font-weight: normal; color: #ffffff; }
.body.small strong { text-shadow: 1px 0 0 #ffffff; letter-spacing: 1px; }
.body em { font-style: normal; }
.body u { text-decoration-thickness: 1px; text-underline-offset: 1px; }
.body s { text-decoration-thickness: 1px; }
.body code { font-family: inherit; background: #1e1f22; padding: 0 2px; }
.body .mention { background: #3c4270; color: #c9cdfb; padding: 0 1px; }
.body .link { color: #4fb4ff; }
.body .spoiler { background: #111214; color: #111214; }
.cemoji, img.emoji { width: 11px; height: 11px; vertical-align: -2px; object-fit: contain; }
.body.small .cemoji, .body.small img.emoji { width: 8px; height: 8px; vertical-align: -1px; }
.jumbo { line-height: 34px; }
.jumbo .cemoji, .jumbo img.emoji { width: 32px; height: 32px; vertical-align: -9px; }
.pic { display: block; margin-top: 5px; max-width: 192px; max-height: 92px; }
.hung { position: relative; width: fit-content; margin-top: 5px; }
.hung .pic { margin-top: 0; }
.more { position: absolute; right: 2px; bottom: 2px; background: #111214; color: #f2f3f5; padding: 1px 3px 1px 2px; }
.file { margin-top: 5px; display: flex; align-items: center; gap: 6px; background: #2b2d31; box-shadow: 0 0 0 1px #1e1f22;
  padding: 7px 7px; color: #dbdee1; }
.file .fn { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.play { flex-shrink: 0; width: 4px; height: 7px; background: #f2f3f5;
  clip-path: polygon(0 0, 1px 0, 1px 1px, 2px 1px, 2px 2px, 3px 2px, 3px 3px, 4px 3px, 4px 4px, 3px 4px, 3px 5px, 2px 5px, 2px 6px, 1px 6px, 1px 7px, 0 7px); }
.lost { margin-top: 5px; padding: 9px 6px; border: 1px dashed #5d6069; color: #949ba4; }

.label { position: absolute; left: 274px; top: 70px; width: 116px; background: #f3ecd8; padding: 7px 8px 6px;
  box-shadow: inset -1px -1px 0 #cdbf9f, inset 1px 1px 0 #fffaea; }
.label .artist { font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 12px; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; padding-bottom: 1px; margin-bottom: 1px; }
.plainface { font-family: 'Tiny', sans-serif !important; font-size: 8px !important; }
.body.cut::after { content: '\\2026'; position: absolute; right: 0; bottom: 0; padding-left: 3px; background: #313338; color: #949ba4; }
.label .life, .label .medium, .label .acc, .label .rn { color: #7a6d58; }
.label .title { margin-top: 6px; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.label .count { margin-top: 6px; font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; line-height: 12px; }
.label .reacts { margin-top: 3px; display: flex; flex-wrap: wrap; gap: 2px 6px; }
.label .r { display: inline-flex; align-items: center; gap: 2px; white-space: nowrap; }
.label img.emoji, .label .cemoji { width: 10px; height: 10px; vertical-align: 0; }
.label .note { margin-top: 6px; }
.label .note .nw { white-space: nowrap; }
.label .acc { margin-top: 6px; }
"""


# The room is painted by hand on two canvases, one pixel at a time, once the frame and the label know their size:
# damask wallpaper lit by the picture light (five reds, 4x4 ordered dither), the gilt frame, panelling and floor
# behind the page; the lamp, the holly and the rope in front of it.
_JS = r"""
(function () {
  var W = 400, H = 270, T = 11, WY = 224, FY = 259;
  var RED = ['#2e080e', '#421018', '#561821', '#6a222a', '#7f2e32', '#96403d'];
  var G0 = '#2e1c08', G1 = '#6e4a17', G2 = '#a97a26', G3 = '#d7a941', G4 = '#f6dd83';
  var D0 = '#170d08', D1 = '#27170e', D2 = '#372114', D3 = '#4d301c';
  var BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];
  var DAMASK = [
    '.......##.......',
    '......#..#......',
    '.....#.##.#.....',
    '....#.####.#....',
    '.....#.##.#.....',
    '......#..#......',
    '.......##.......',
    '................',
    '#..............#',
    '.#............#.',
    '#.#..........#.#',
    '##.#........#.##',
    '#.#..........#.#',
    '.#............#.',
    '#..............#',
    '................'];
  var LEAF = [
    '.....o......o......o.....',
    '....ogo....ogo....ogo....',
    '...ogGgo..ogGgo..ogGgoo..',
    '.oogGGGgoogGGGgoogGGGGgo.',
    'ogGGGGGGGGGGGGGGGGGGGGGgo',
    'ovvvvvvvvvvvvvvvvvvvvvGgo',
    'oggggggggggggggggggggggo.',
    '.ooggggoogggggooggggggo..',
    '...oggo..ogggo..oggggo...',
    '....ogo...ogo....ogo.....',
    '.....o.....o......o......'];
  var BERRY = [
    '.ddd.',
    'dwRrd',
    'dRrrd',
    'drrrd',
    '.ddd.'];
  var INK = {o: '#0d2614', g: '#1f5229', G: '#35793d', v: '#6fae5e', d: '#6b0d16', r: '#c0222d', R: '#e8555a', w: '#ffd9cf'};

  var frame = document.getElementById('frame'), label = document.getElementById('label');
  var wall = document.getElementById('wall').getContext('2d'), front = document.getElementById('front').getContext('2d');

  function rgb(hex) { return [parseInt(hex.substr(1, 2), 16), parseInt(hex.substr(3, 2), 16), parseInt(hex.substr(5, 2), 16)]; }
  function px(ctx, x, y, c) { ctx.fillStyle = c; ctx.fillRect(x, y, 1, 1); }
  function box(ctx, x, y, w, h, c) { if (w > 0 && h > 0) { ctx.fillStyle = c; ctx.fillRect(x, y, w, h); } }
  function sprite(ctx, rows, x, y, flip, turn) {
    for (var r = 0; r < rows.length; r++) for (var c = 0; c < rows[r].length; c++) {
      var ch = rows[r][c];
      if (ch === '.') continue;
      var u = flip ? rows[r].length - 1 - c : c;
      if (turn) px(ctx, x + r, y + u, INK[ch]); else px(ctx, x + u, y + r, INK[ch]);
    }
  }

  function place() {
    // whole pixels everywhere: an even height, then centred in the bay left of the label
    var work = frame.querySelector('.work');
    var who = frame.querySelector('.who'), head = frame.querySelector('.head');
    head.classList.remove('stack');
    if (who.scrollWidth > who.clientWidth) head.classList.add('stack');    // a long name: the date goes under it
    var body = frame.querySelector('.body');
    if (body) {                                                            // never cut a line of text in half
      body.style.maxHeight = ''; body.classList.remove('cut');
      var kids = body.children, last = kids.length ? kids[kids.length - 1] : null;
      if (last && last.offsetTop + last.offsetHeight > body.clientHeight) {
        var limit = body.clientHeight, keep = 0;
        for (var i = 0; i < kids.length; i++) {
          var k = kids[i], end = k.offsetTop + k.offsetHeight;
          if (end <= limit) { keep = end; continue; }
          var lh = parseFloat(getComputedStyle(k).lineHeight) || 9;
          keep = Math.max(keep, k.offsetTop + Math.floor((limit - k.offsetTop) / lh) * lh);
          break;
        }
        if (keep) body.style.maxHeight = keep + 'px';
        body.classList.add('cut');
      }
    }
    work.style.height = '';
    if (work.offsetHeight % 2) work.style.height = (work.offsetHeight + 1) + 'px';
    var fw = frame.offsetWidth, fh = frame.offsetHeight;
    var fx = Math.round((8 + 266 - fw) / 2), fy = Math.max(30, Math.round((34 + 214 - fh) / 2));
    frame.style.left = fx + 'px'; frame.style.top = fy + 'px';
    var lh = label.offsetHeight;
    var ly = Math.max(64, Math.min(Math.round((66 + 220 - lh) / 2), 262 - lh));
    label.style.top = ly + 'px';
    return {fx: fx, fy: fy, fw: fw, fh: fh, lx: label.offsetLeft, ly: ly, lw: label.offsetWidth, lh: lh};
  }

  function paintWall(g) {
    var img = wall.createImageData(W, H), d = img.data;
    var reds = RED.map(rgb), cx = g.fx + g.fw / 2, lampY = g.fy - 9;
    function put(x, y, c) { var i = (y * W + x) * 4; d[i] = c[0]; d[i + 1] = c[1]; d[i + 2] = c[2]; d[i + 3] = 255; }
    var d0 = rgb(D0), d1 = rgb(D1), d2 = rgb(D2), d3 = rgb(D3);
    var f0 = rgb('#24140b'), f1 = rgb('#5a3a20'), f2 = rgb('#6c4727'), f3 = rgb('#7d5530');
    for (var y = 0; y < H; y++) for (var x = 0; x < W; x++) {
      if (y < 5) { put(x, y, y === 4 ? d0 : y === 1 ? d3 : d2); continue; }           // picture rail
      if (y >= FY) {                                                                  // floorboards
        var row = y - FY, c = f2;
        if (row === 0) c = f0;
        else if (row === 6) c = f1;
        else if ((row < 6 && x % 46 === 17) || (row > 6 && x % 46 === 40)) c = f1;
        else if (row === 1 || row === 7) c = f3;
        put(x, y, c); continue;
      }
      if (y >= WY) {                                                                  // panelling
        var r = y - WY, c2 = d2, m = x % 50;
        if (r === 0) c2 = d3; else if (r === 3) c2 = d0;
        else if (r >= FY - WY - 3) c2 = r === FY - WY - 3 ? d0 : d1;
        else if (r >= 8 && r <= FY - WY - 8 && m >= 6 && m <= 43) {
          if (r === 8 || m === 6) c2 = d0;
          else if (r === FY - WY - 8 || m === 43) c2 = d3;
          else c2 = d1;
        }
        put(x, y, c2); continue;
      }
      var v = 1.15, dy = y - lampY;
      if (dy > 0) {                                                                   // the picture light's cone
        var dx = (x - cx) / (34 + dy * 0.8), a = Math.max(0, 1 - dx * dx);
        v += 3.6 * a * Math.sqrt(a) * Math.max(0, 1 - dy / 260);
      }
      var vx = (x - cx) / 230, vy = (y - 110) / 150;
      v -= 0.8 * vx * vx + 0.6 * vy * vy;
      if (y === 5 || y === 6) v -= 1;                                                 // under the rail
      if (x >= g.fx + 3 && x < g.fx + g.fw + 4 && y >= g.fy + 4 && y < g.fy + g.fh + 6) v -= 1.5;    // cast shadows
      if (x >= g.lx + 2 && x < g.lx + g.lw + 3 && y >= g.ly + 2 && y < g.ly + g.lh + 4) v -= 1.4;
      var idx = Math.floor(v + (BAYER[y & 3][x & 3] + 0.5) / 16);
      idx = Math.max(0, Math.min(4, idx));
      if (DAMASK[y & 15][x & 15] === '#') idx += 1;
      put(x, y, reds[idx]);
    }
    wall.putImageData(img, 0, 0);

    // the gilt frame: eleven rings from the outer edge to the lip, lit from the top left
    var lit = [G0, G3, G4, G3, G1, G2, G2, G2, G1, G2, G0], dim = [G0, G2, G2, G1, G0, G2, G2, G1, G0, G4, G1];
    for (var i = 0; i < T; i++) {
      var x0 = g.fx + i, y0 = g.fy + i, w = g.fw - 2 * i, h = g.fh - 2 * i;
      box(wall, x0, y0, w, 1, lit[i]); box(wall, x0, y0, 1, h, lit[i]);
      box(wall, x0, y0 + h - 1, w, 1, dim[i]); box(wall, x0 + w - 1, y0, 1, h, dim[i]);
    }
    for (var bx = g.fx + T + 2; bx < g.fx + g.fw - T - 2; bx += 4) {                   // the beading
      [g.fy + 5, g.fy + g.fh - 7].forEach(function (by) {
        px(wall, bx, by, G4); px(wall, bx + 1, by, G3); px(wall, bx, by + 1, G3); px(wall, bx + 1, by + 1, G1);
      });
    }
    for (var by2 = g.fy + T + 2; by2 < g.fy + g.fh - T - 2; by2 += 4) {
      [g.fx + 5, g.fx + g.fw - 7].forEach(function (bx2) {
        px(wall, bx2, by2, G4); px(wall, bx2 + 1, by2, G3); px(wall, bx2, by2 + 1, G3); px(wall, bx2 + 1, by2 + 1, G1);
      });
    }
    [[g.fx - 1, g.fy - 1], [g.fx + g.fw - T - 1, g.fy - 1], [g.fx - 1, g.fy + g.fh - T - 1], [g.fx + g.fw - T - 1, g.fy + g.fh - T - 1]]
      .forEach(function (p) {                                                         // corner bosses
        var S = T + 2, x = p[0], y = p[1];
        box(wall, x, y, S, S, G0); box(wall, x + 1, y + 1, S - 2, S - 2, G2);
        box(wall, x + 1, y + 1, S - 2, 1, G4); box(wall, x + 1, y + 1, 1, S - 2, G4);
        box(wall, x + 1, y + S - 2, S - 2, 1, G1); box(wall, x + S - 2, y + 1, 1, S - 2, G1);
        for (var k = 0; k < 4; k++) {                                                 // a cut diamond
          box(wall, x + 6 - k, y + 3 + k, 1 + 2 * k, 1, k === 0 ? G4 : G3);
          box(wall, x + 6 - k, y + 9 - k, 1 + 2 * k, 1, G1);
          px(wall, x + 6 - k, y + 3 + k, G4);
        }
        box(wall, x + 3, y + 6, 7, 1, G3); px(wall, x + 3, y + 6, G4); px(wall, x + 9, y + 6, G1);
        px(wall, x + 6, y + 6, G4);
      });
  }

  function paintFront(g) {
    front.clearRect(0, 0, W, H);
    var cx = Math.round(g.fx + g.fw / 2);
    // the picture light: a brass hood on an arm, and the strip of light under it
    box(front, cx - 1, g.fy - 10, 2, 10, G2); box(front, cx - 1, g.fy - 10, 1, 10, G3);
    box(front, cx - 3, g.fy - 1, 6, 2, G1); box(front, cx - 3, g.fy - 1, 6, 1, G3);
    box(front, cx - 28, g.fy - 18, 56, 8, G0);
    front.clearRect(cx - 28, g.fy - 18, 2, 1); front.clearRect(cx + 26, g.fy - 18, 2, 1);
    front.clearRect(cx - 28, g.fy - 17, 1, 1); front.clearRect(cx + 27, g.fy - 17, 1, 1);
    box(front, cx - 26, g.fy - 17, 52, 1, G4); box(front, cx - 27, g.fy - 16, 54, 1, G3);
    box(front, cx - 27, g.fy - 15, 54, 2, G2); box(front, cx - 27, g.fy - 13, 54, 1, G1);
    box(front, cx - 27, g.fy - 12, 54, 1, '#fff3bd'); px(front, cx - 27, g.fy - 12, G1); px(front, cx + 26, g.fy - 12, G1);
    box(front, cx - 22, g.fy - 16, 6, 1, G4);
    // holly on the corner: one leaf along the top, one down the side, three berries
    sprite(front, LEAF, g.fx + 6, g.fy - 5, true, false);
    sprite(front, LEAF, g.fx - 5, g.fy + 6, true, true);
    sprite(front, BERRY, g.fx + 4, g.fy - 3, false, false);
    sprite(front, BERRY, g.fx - 3, g.fy + 3, false, false);
    sprite(front, BERRY, g.fx + 3, g.fy + 3, false, false);
    // the rope: two brass posts on the floor, velvet hanging between them
    var ax = 22, bx = 252, top = 214, ry = top + 8, sag = 15;
    for (var x = ax + 2; x <= bx - 2; x++) {
      var t = (x - ax) / (bx - ax) * 2 - 1, y = Math.round(ry + sag * (1 - t * t));
      px(front, x, y - 1, '#c33a43'); px(front, x, y, '#9a1f2b'); px(front, x, y + 1, '#9a1f2b'); px(front, x, y + 2, '#5a0f18');
      px(front, x, y + 3, '#170d08');
      if (x % 5 === 0) { px(front, x, y, '#5a0f18'); px(front, x + 1, y + 1, '#5a0f18'); }
    }
    [ax, bx].forEach(function (p) {
      box(front, p - 2, top + 5, 5, FY + 3 - top - 5, G2);
      box(front, p - 2, top + 5, 1, FY + 3 - top - 5, G1); box(front, p - 1, top + 5, 1, FY + 3 - top - 5, G4);
      box(front, p + 2, top + 5, 1, FY + 3 - top - 5, G1);
      box(front, p - 3, top + 6, 7, 2, G1); box(front, p - 3, top + 6, 7, 1, G3);       // collar
      box(front, p - 1, top - 2, 3, 7, G0); box(front, p - 2, top - 1, 5, 5, G0); box(front, p - 3, top, 7, 3, G0);  // finial: a ball
      box(front, p - 1, top - 1, 3, 5, G2); box(front, p - 2, top, 5, 3, G2);
      box(front, p - 1, top - 1, 2, 1, G3); box(front, p - 2, top, 1, 2, G3); box(front, p - 1, top, 2, 2, G4);
      box(front, p + 1, top + 2, 2, 1, G1); box(front, p, top + 3, 2, 1, G1);
      box(front, p - 5, FY + 3, 11, 2, G2); box(front, p - 5, FY + 3, 11, 1, G4);       // foot
      box(front, p - 7, FY + 5, 15, 2, G1); box(front, p - 7, FY + 5, 15, 1, G3);
      box(front, p - 7, FY + 7, 15, 1, '#24140b');
    });
  }

  function portrait() {
    // the face is redrawn 24 pixels across, so it sits on the grid like everything but the emoji
    var im = document.querySelector('img.avatar');
    if (!im || !im.complete || !im.naturalWidth) return;
    var c = document.createElement('canvas'), k = Math.min(im.naturalWidth, im.naturalHeight);
    c.width = 24; c.height = 24; c.className = 'avatar';
    var x = c.getContext('2d');
    x.imageSmoothingQuality = 'high';
    try {
      x.drawImage(im, (im.naturalWidth - k) / 2, (im.naturalHeight - k) / 2, k, k, 0, 0, 24, 24);
      im.parentNode.replaceChild(c, im);
    } catch (e) {}
  }
  function draw() { portrait(); var g = place(); paintWall(g); paintFront(g); }
  draw();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);
  window.addEventListener('load', draw);
  Array.prototype.forEach.call(document.images, function (im) { im.addEventListener('load', draw); im.addEventListener('error', draw); });
})();
"""


# ---------------------------------------------------------------------------
# Drawing and caching
# ---------------------------------------------------------------------------

def _museum_dir() -> str:
    return os.path.join(getattr(config, "ADVENT_DIR", os.path.join(config.JSON_DATA_DIR, "advent")), "museum")


def png_path(user_id: int, message_id: int) -> str:
    return os.path.join(_museum_dir(), f"{int(user_id)}_{int(message_id)}.png")


_render_locks: dict = {}


async def _data_uri(client, url: str, max_side: int = 600) -> tuple[Optional[str], Optional[tuple[int, int]]]:
    """A picture as a data URI (shrunk so the page stays small) and its size. (None, None) when it can't be fetched."""
    session = getattr(client, "session", None)
    if session is None or not url:
        return None, None
    try:
        async with session.get(url) as resp:
            if resp.status != 200:
                return None, None
            raw = await resp.read()
    except Exception:
        return None, None

    def shrink():
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.seek(0)
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, (49, 51, 56))         # see-through parts sit on the message's own grey
            flat.paste(im, mask=im.split()[3])
            flat.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            flat.save(buf, format="JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), flat.size
    try:
        return await asyncio.to_thread(shrink)
    except Exception:
        return None, None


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
        image, image_size = None, None
        pics = [a for a in ex.get("attachments") or [] if is_image(a)]
        if pics and not pics[0].get("spoiler"):
            image, image_size = await _data_uri(client, pics[0].get("url"))
            if image is None:
                ex = dict(ex, image_lost=True)
        joined = getattr(member, "joined_at", None)
        page = build_html(ex, name=name, avatar=avatar, channel=channel, door=door, name_of=_namer(client),
                          image=image, image_size=image_size, member_since=joined.year if joined else None)
        buf = await screenshot_html(page, size=(GRID_W * SCALE, GRID_H * SCALE), element_selector=".room")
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
