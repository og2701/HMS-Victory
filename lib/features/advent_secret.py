"""Advent door "secret_message": the opener picks one member and writes them a short message, and Vic DMs it to
them anonymously (Owen, 8 Dec 2026; door 18).

  - ADVENT_SECRET_PER_PERSON messages per opener (3 since Oggers' 18 Dec ask; was one). Opening the door gives
    them; send_secret() spends one each time. r["sends"] lists every one sent, r["sent"] is the latest. It can be sent any time until
    the advent ends (midnight UK at the end of the 25th, send_until()).
  - Plain text, one paragraph, at most ADVENT_SECRET_MAX_CHARS (300). Mentions are neutralised (and the DM is
    sent with no pings at all), links and invites are refused, markdown is escaped.
  - The abuse filter (check_text): the server's own hate-speech filter first (lib/core/moderation_text.py, the
    one that times people out in chat), then OpenAI's moderation endpoint for hate, threats, harassment and
    self-harm. The endpoint failing refuses the message (fail closed) and asks them to try again.
  - Not to themself, not to a bot, only to a member. Shut DMs mean it wasn't delivered: nothing is spent and
    they can pick someone else.
  - Every message sent, refused by the filter or undeliverable is logged privately (ADVENT_DIR/secret_messages.jsonl
    on the VM, gitignored) with who sent it, who to, when and the text, so it can be checked on the VM
    if someone complains (Owen: no command, just ask in the project). Nothing is announced; the stats card only counts them.
  - Test mode runs the same checks but DMs nobody: it says what would have been sent.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import time
from typing import Optional

import discord

import config
from lib.features import advent as adv

log = logging.getLogger(__name__)

NO_PINGS = discord.AllowedMentions.none()
KIND = "secret_message"
LOG_NAME = "secret_messages.jsonl"


def max_chars() -> int:
    return max(20, int(getattr(config, "ADVENT_SECRET_MAX_CHARS", 300) or 300))


def per_person() -> int:
    return max(1, int(getattr(config, "ADVENT_SECRET_PER_PERSON", 1) or 1))


def sends_of(r: dict) -> list:
    """Every message sent from this door, oldest first (records from before "sends" only have "sent")."""
    sends = r.get("sends")
    if sends is None:
        sends = [r["sent"]] if r.get("sent") else []
    return list(sends)


def send_until(cal_year: Optional[int] = None) -> int:
    """Epoch seconds when an unsent secret message lapses: midnight UK at the end of the advent (the 25th)."""
    y = int(cal_year or adv.year())
    return int(adv.UK.localize(dt.datetime(y, 12, adv.LAST_DAY) + dt.timedelta(days=1)).timestamp())


# ---------------------------------------------------------------------------
# The text: tidy it, then check it (pure, apart from the moderation call)
# ---------------------------------------------------------------------------

_LINK = re.compile(
    r"(?:https?://|www\.|discord(?:app)?\.(?:gg|com/invite|me)|\.gg/|dsc\.gg"
    r"|\b[a-z0-9-]+\.(?:com|net|org|gg|io|co|uk|me|ly|xyz|tv|app|dev|link|site|info|biz|ru|tk|gl|to|be|cc)\b(?:/|\b))",
    re.IGNORECASE,
)
_USER_MENTION = re.compile(r"<@!?\d+>")
_ROLE_MENTION = re.compile(r"<@&\d+>")
_CHANNEL_MENTION = re.compile(r"<#\d+>")
_SLASH_MENTION = re.compile(r"</[\w -]+:\d+>")
_TIMESTAMP = re.compile(r"<t:-?\d+(?::[tTdDfFR])?>")


def tidy(text: str) -> str:
    """One plain paragraph: whitespace collapsed, mention syntax neutralised, markdown escaped, so it reads as
    typed and can't ping, format a header or hide a spoiler."""
    t = " ".join(str(text or "").split())
    t = _USER_MENTION.sub("@someone", t)
    t = _ROLE_MENTION.sub("@role", t)
    t = _CHANNEL_MENTION.sub("#channel", t)
    t = _SLASH_MENTION.sub("/command", t)
    t = _TIMESTAMP.sub("", t).strip()
    t = discord.utils.escape_mentions(t)                 # @everyone / @here can't ping (the send pings nobody anyway)
    t = discord.utils.escape_markdown(t)
    if t[:1] in "#->":                                  # a header, -# small text or a quote at the start
        t = "\\" + t
    return t


class SecretError(Exception):
    """A message to show the sender. `rewrite` is True when they should change the text (not the person)."""

    def __init__(self, message: str, rewrite: bool = False):
        super().__init__(message)
        self.rewrite = rewrite


REJECTED = "That message can't be sent: it looks like it could hurt someone. Rewrite it and try again."
SELF_HARM = ("That message can't be sent. If something's going on, please talk to someone you trust, or a "
             "moderator. Rewrite it and try again.")


def shape_error(text: str) -> Optional[str]:
    """Why the raw text can't be sent before any filtering: empty, too long, or a link."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return "Write something first."
    if len(raw) > max_chars():
        return f"That's {len(raw)} characters. Keep it to {max_chars()}."
    if _LINK.search(raw):
        return "No links or invites in secret messages. Take it out and try again."
    return None


# OpenAI moderation categories that stop a secret message. Plain "harassment" (rude, not threatening) only stops it
# above ADVENT_SECRET_HARASSMENT_SCORE, so a bit of banter gets through and a nasty one doesn't.
_ALL_BLOCK = ("hate", "hate/threatening", "harassment/threatening", "violence", "self-harm",
              "self-harm/intent", "self-harm/instructions", "sexual/minors")


def block_categories() -> tuple:
    """The moderation categories that refuse a message (ADVENT_SECRET_BLOCK, default all of them)."""
    return tuple(getattr(config, "ADVENT_SECRET_BLOCK", _ALL_BLOCK))
SELF_HARM_CATEGORIES = ("self-harm", "self-harm/intent", "self-harm/instructions")


class ModerationUnavailable(Exception):
    pass


async def _openai_moderation(text: str) -> dict:
    """{category: (flagged, score)} from OpenAI's moderation endpoint (the repo's OPENAI_TOKEN). Raises
    ModerationUnavailable when it can't answer."""
    key = os.getenv("OPENAI_TOKEN") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise ModerationUnavailable("no OpenAI key")
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=key, max_retries=1, timeout=15.0)
        resp = await client.moderations.create(model="omni-moderation-latest", input=text)
        res = resp.results[0]
        cats = res.categories.model_dump(by_alias=True)
        scores = res.category_scores.model_dump(by_alias=True)
        return {k: (bool(cats.get(k)), float(scores.get(k) or 0.0)) for k in set(cats) | set(scores)}
    except Exception as e:
        log.warning("advent: secret message moderation failed: %s", e.__class__.__name__)
        raise ModerationUnavailable(str(e)) from e


def moderation_verdict(result: dict) -> Optional[str]:
    """The blocked category from a moderation result ({category: (flagged, score)}), or None when it's fine."""
    blocks = block_categories()
    for cat in SELF_HARM_CATEGORIES + blocks:
        if cat not in blocks:
            continue
        flagged, _ = result.get(cat, (False, 0.0))
        if flagged:
            return cat
    limit = getattr(config, "ADVENT_SECRET_HARASSMENT_SCORE", 0.85)
    _, harass = result.get("harassment", (False, 0.0))
    if limit is not None and harass >= float(limit):      # None: rude banter always gets through (Oggers, 18 Dec)
        return "harassment"
    return None


async def check_text(text: str, moderate=None) -> tuple[str, Optional[str]]:
    """(the tidied text, why it was blocked or None). Raises SecretError for a shape problem (empty, too long,
    links) or when the checker can't answer (fail closed). `moderate` stands in for the OpenAI call in tests."""
    problem = shape_error(text)
    if problem:
        raise SecretError(problem, rewrite=True)
    raw = " ".join(str(text).split())
    from lib.core.moderation_text import find_blocked_moderation_match
    match = find_blocked_moderation_match(raw) if getattr(config, "ADVENT_SECRET_SERVER_FILTER", True) else None
    if match is not None:
        return tidy(raw), f"filter: {match.label}"
    try:
        result = await (moderate or _openai_moderation)(raw)
    except ModerationUnavailable:
        raise SecretError("The message checker isn't answering just now, so nothing was sent. Try again in a "
                          "minute.")
    cat = moderation_verdict(result)
    return tidy(raw), (f"moderation: {cat}" if cat else None)


# ---------------------------------------------------------------------------
# The private log (ADVENT_DIR/secret_messages.jsonl): for the operators, never shown anywhere public
# ---------------------------------------------------------------------------

def log_path() -> str:
    return os.path.join(adv._dir(), LOG_NAME)


def write_log(status: str, sender: int, to: int, day: int, text: str, reason: Optional[str] = None,
              now: Optional[float] = None) -> dict:
    """Append one entry: status is sent, test, rejected or undelivered."""
    e = {"at": int(now if now is not None else time.time()), "mode": adv.mode(), "day": int(day), "status": status,
         "from": int(sender), "to": int(to), "text": str(text)}
    if reason:
        e["reason"] = reason
    os.makedirs(os.path.dirname(log_path()), exist_ok=True)
    with open(log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    try:
        os.chmod(log_path(), 0o600)
    except OSError:
        pass
    return e


def read_log() -> list[dict]:
    try:
        with open(log_path(), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def lookup(user_id: int, limit: int = 10) -> list[dict]:
    """The latest entries sent by or to `user_id`, newest first."""
    uid = int(user_id)
    hits = [e for e in read_log() if int(e.get("from", 0)) == uid or int(e.get("to", 0)) == uid]
    return sorted(hits, key=lambda e: e.get("at", 0), reverse=True)[:limit]


def lookup_text(user_id: int, entries: list[dict]) -> str:
    """A readable summary of lookup(), for whoever checks the log on the VM."""
    if not entries:
        return f"No advent secret messages from or to <@{int(user_id)}>."
    lines = [f"**Advent secret messages from or to <@{int(user_id)}>** (newest first, private log)"]
    for e in entries:
        status = e.get("status", "?") + (f" ({e['reason']})" if e.get("reason") else "")
        lines.append(f"<t:{int(e.get('at', 0))}:f> · <@{e.get('from')}> → <@{e.get('to')}> · {status}"
                     + (" · test" if e.get("mode") == "test" else ""))
        lines.append(f"> {e.get('text', '')}")
    out = "\n".join(lines)
    return out if len(out) <= 1900 else out[:1890] + "\n..."


# ---------------------------------------------------------------------------
# The door and the send
# ---------------------------------------------------------------------------

def secret_view(r: dict) -> dict:
    """A secret_message door's record as the page shows it (never the text)."""
    sends, cap = sends_of(r), per_person()
    sent = sends[-1] if sends else None
    left = max(0, cap - len(sends))
    # secretSent means none left, so the page keeps offering the box until every message is spent
    return {"secretSent": left == 0, "secretTo": str(sent["to"]) if sent else None,
            "secretToName": sent.get("name") if sent else None, "secretAt": int(sent["at"]) if sent else None,
            "secretMax": max_chars(), "secretUntil": int(r.get("until") or send_until()),
            "secretCount": len(sends), "secretPer": cap, "left": left}


def door_text(v: dict) -> str:
    cap, n = v.get("secretPer", 1), v.get("secretCount", 1 if v["secretSent"] else 0)
    if v["secretSent"]:
        if cap > 1:
            return f"You sent all {cap} of your secret messages."
        name = discord.utils.escape_markdown(v.get("secretToName") or "someone")
        return f"You sent your secret message to {name}."
    if n:
        left = cap - n
        return (f"You've sent {n} of {cap} secret messages. {left} left: pick another member and write them up to "
                f"{v['secretMax']} characters." + (" Test mode, so nothing gets sent." if adv.is_test() else ""))
    many = f"{cap} secret messages. Pick a member for each" if cap > 1 else "A secret message. Pick one member"
    return (f"{many} and write them up to "
            f"{v['secretMax']} characters: Vic DMs it to them without your name. It's anonymous to them, but the "
            "mods can see who sent it if it's reported." + (" Test mode, so nothing gets sent." if adv.is_test() else ""))


async def grant(client, user_id: int, day: int):
    """Opening the door gives the one message; send_secret() sends it."""
    from lib.features.advent_rewards import Grant
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        if "until" not in r:
            r = adv.set_reward(state, user_id, day, until=send_until(), sent=None)
            adv.save_state(state)
    v = secret_view(r)
    return Grant(door_text(v), data=v)


def _all_sent() -> str:
    return "You've already sent your secret message." if per_person() == 1 else \
        f"You've already sent all {per_person()} of your secret messages."


def target_error(sender_id: int, target) -> Optional[str]:
    if target is None:
        return "Pick someone first."
    if int(target.id) == int(sender_id):
        return "You can't send one to yourself. Pick someone else."
    if getattr(target, "bot", False):
        return "Bots don't read their DMs. Pick a person."
    if getattr(target, "guild", None) is None and not hasattr(target, "joined_at"):
        return "They need to be in the server."
    return None


def dm_text(day: int, text: str) -> str:
    return (f"🤫 Someone opened window {day} of the advent calendar and sent you a secret message:\n> {text}\n"
            "-# You can't reply to this. Sent anonymously through the advent calendar.")


async def send_secret(client, sender_id: int, target, day: int, text: str, moderate=None,
                      now: Optional[float] = None) -> dict:
    """Send window `day`'s secret message from `sender_id` to `target` (a guild member). Raises SecretError with a
    message to show; nothing is spent unless it was delivered (or, in test mode, would have been).

    Returns {to, name, test, text, preview}."""
    error = target_error(sender_id, target)
    if error:
        raise SecretError(error)
    now = time.time() if now is None else now
    state = adv.load_state()
    r = adv.reward_of(state, sender_id, day)
    if day not in adv.opened(state, sender_id) or r.get("kind") != KIND or r.get("fallback"):
        raise SecretError("That window hasn't got a secret message in it.")
    if len(sends_of(r)) >= per_person():
        raise SecretError(_all_sent())
    if now >= int(r.get("until") or send_until()):
        raise SecretError("The advent's over, so the secret message can't be sent any more.")

    clean, blocked = await check_text(text, moderate)
    if blocked:
        write_log("rejected", sender_id, target.id, day, " ".join(str(text).split()), blocked, now)
        log.info("advent[%s]: secret message from %s refused (%s)", adv.mode(), sender_id, blocked)
        raise SecretError(SELF_HARM if blocked.endswith(SELF_HARM_CATEGORIES) else REJECTED, rewrite=True)

    name = getattr(target, "display_name", None)
    sent = {"to": int(target.id), "name": name, "at": int(now)}
    async with adv._open_lock:                          # held now, so a double-press can't send two
        state = adv.load_state()
        r = adv.reward_of(state, sender_id, day)
        sends = sends_of(r)
        if len(sends) >= per_person():
            raise SecretError(_all_sent())
        adv.set_reward(state, sender_id, day, sent=sent, sends=sends + [sent], until=int(r.get("until") or send_until()))
        adv.save_state(state)

    body = dm_text(day, clean)
    if adv.is_test():
        write_log("test", sender_id, target.id, day, clean, None, now)
        log.info("advent[test]: %s would have sent %s a secret message (window %s)", sender_id, target.id, day)
        return {"to": str(target.id), "name": name, "test": True, "preview": body,
                "text": f"🤫 Live, {name or 'they'} would get this from Vic, without your name. Test mode, so nothing "
                        "was sent."}
    try:
        await target.send(body, allowed_mentions=NO_PINGS)
    except (discord.HTTPException, AttributeError) as e:
        async with adv._open_lock:                      # not delivered: give the message back
            state = adv.load_state()
            sends = [x for x in sends_of(adv.reward_of(state, sender_id, day)) if x != sent]
            adv.set_reward(state, sender_id, day, sends=sends, sent=sends[-1] if sends else None)
            adv.save_state(state)
        write_log("undelivered", sender_id, target.id, day, clean, e.__class__.__name__, now)
        log.info("advent: secret message to %s not delivered (%s)", target.id, e.__class__.__name__)
        if isinstance(e, discord.Forbidden):
            raise SecretError(f"{name or 'They'} doesn't take DMs from Vic, so it couldn't be delivered. Your "
                              "message is still yours: pick someone else.")
        raise SecretError("That didn't go through. Your message is still yours; try again in a bit.")
    write_log("sent", sender_id, target.id, day, clean, None, now)
    log.info("advent[live]: %s sent %s a secret message (window %s)", sender_id, target.id, day)
    return {"to": str(target.id), "name": name, "test": False, "preview": body,
            "text": f"🤫 Sent. {name or 'They'} got it from Vic, without your name."}
