"""Advent calendar: a staff stats card at the end of each day (Oggers, 1 Dec 2026: "until the end of the
calendar at the end of each day post stats in this channel of how many/who opened for that day").

At 23:55 UK from 1 to 25 December (lib/bot/scheduled_tasks.py) this posts one card to
config.ADVENT_STATS_CHANNEL: how many people opened that day's door and who (display names, nothing
pings), what was behind it, the UKPence (or Shutcoins) it paid out, the gifts given or Holly and Ivy roles handed out,
and how many different people have opened a door so far. Only live-mode opens count.

Each posted day is recorded in the live state file (stats_posted), so a restart never posts a day twice.
A day missed because the bot was down at 23:55 is posted late the next night.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

import discord

import config
from lib.features import advent as adv

log = logging.getLogger(__name__)

NAME_CAP = 40            # names listed before "+N more"
NAME_LEN = 32
KIND_LABELS = {"ukp": "🪙 UKPence", "holly_ivy": "🌿 a festive role colour", "gift": "🎁 a gift to give away",
               "vic_pass": "🎟️ a pass to switch Vic on", "banner": "🖼️ their face on the server banner",
               "choice": "🪙 Shutcoins or UKPence, their pick", "gift_shutcoins": "🎁 Shutcoins to give away",
               "museum": "🖼️ their most-reacted message, framed",
               "snowball": "❄️ snowballs to throw", "coal": "🪨 a lump of coal to give someone",
               "krampus": "😈 Krampus, to pass on by replying",
               "secret_message": "🤫 a secret message to send someone",
               "naughty_nice": "📜 Santa's naughty or nice list",
               "dinner": "🍽️ Christmas dinner",
               "cracker": "🎄 a Christmas cracker to pull with someone"}


def stats_on() -> bool:
    return bool(getattr(config, "ADVENT_STATS_ENABLED", False)) and stats_channel() != 0


def stats_channel() -> int:
    return int(getattr(config, "ADVENT_STATS_CHANNEL", 0) or 0)


# ---------------------------------------------------------------------------
# Pure (tested in tests/test_advent.py)
# ---------------------------------------------------------------------------

def stats_day(now: dt.datetime) -> Optional[int]:
    """The calendar day to report at `now` (UK clock), or None outside 1 to 25 December."""
    day = adv.calendar_day(now, adv.year())
    return day if 1 <= day <= adv.LAST_DAY else None


def days_to_post(state: dict, today: int) -> list[int]:
    """Today, plus yesterday when its post was missed (the bot was down at 23:55). Never a day twice."""
    posted = {int(d) for d in state.get("stats_posted", [])}
    return [d for d in (today - 1, today) if 1 <= d <= adv.LAST_DAY and d not in posted]


def day_stats(state: dict, day: int) -> dict:
    """Who opened window `day` and what it paid, from a (live) state."""
    openers, paid, gifts_given, gifts_open, holly, fallbacks, passes, pending = [], 0, 0, 0, 0, 0, 0, 0
    banner, picked_coins, picked_ukp, unpicked, shutcoins, frosted = 0, 0, 0, 0, 0, 0
    coaled, coal_open = 0, 0
    secrets_sent, secrets_open = 0, 0
    crackers, crackers_open, cracker_wins = 0, 0, 0
    framed = 0
    naughty, nice = 0, 0
    role_name = None
    kinds = set()
    for uid, mine in state.get("opens", {}).items():
        if str(day) not in mine:
            continue
        amount = int(mine[str(day)])
        openers.append(int(uid))
        r = adv.reward_of(state, int(uid), day)
        kind = r.get("kind", "ukp")
        kinds.add(kind)
        if r.get("fallback"):
            fallbacks += 1
            paid += amount
        elif kind == "gift":
            if r.get("to"):
                gifts_given += 1
                paid += amount
            else:
                gifts_open += 1
        elif kind == "gift_shutcoins":
            if r.get("to"):
                gifts_given += 1
                shutcoins += int(r.get("shutcoins") or 0)
            else:
                gifts_open += 1
        elif kind == "holly_ivy":
            holly += 1
            role_name = role_name or r.get("role_name")
        elif kind == "banner":
            banner += 1
        elif kind == "choice":
            if r.get("picked") == "shutcoins":
                picked_coins += 1
                shutcoins += int(r.get("shutcoins") or 0)
            elif r.get("picked") == "ukp":
                picked_ukp += 1
                paid += amount
            else:
                unpicked += 1
        elif kind == "museum":
            framed += 1 if r.get("exhibit") else 0
        elif kind == "snowball":
            frosted += len(r.get("hits") or [])
        elif kind == "coal":
            if r.get("hits"):
                coaled += len(r["hits"])
            else:
                coal_open += 1
        elif kind == "secret_message":
            from lib.features.advent_secret import sends_of
            n = len(sends_of(r))
            if n:
                secrets_sent += n   # counted, never read: the text lives only in the private log
            else:
                secrets_open += 1
        elif kind == "cracker":
            p = r.get("pulled")
            if p:
                crackers += 1
                cracker_wins += 1 if p.get("won") else 0
                paid += int(p.get("amount") or 0)     # paid to whoever got the big end, opener or not
            else:
                crackers_open += 1
        elif kind == "naughty_nice":
            from lib.features.advent_naughty_nice import NAUGHTY, list_for
            if list_for(int(uid)) == NAUGHTY:
                naughty += 1
            else:
                nice += 1
        elif kind == "krampus":
            pass                    # passes are counted below, from the day's record
        elif kind == "vic_pass":
            if r.get("pass_id"):
                passes += 1
            else:
                pending += 1        # DMs shut: not sent yet
        else:
            paid += amount
    unique = sum(1 for mine in state.get("opens", {}).values() if any(int(d) <= day for d in mine))
    k_passes = list(((state.get("krampus") or {}).get(str(day)) or {}).get("passes") or [])
    # what was behind the door as the openers got it (the table could change later), else the table's say
    kind = adv.door_kind(day) if not kinds or adv.door_kind(day) in kinds else min(kinds)
    return {"day": day, "kind": kind, "openers": openers, "count": len(openers), "paid": paid,
            "gifts_given": gifts_given, "gifts_open": gifts_open, "holly": holly, "fallbacks": fallbacks,
            "passes": passes, "passes_pending": pending, "banner": banner, "role_name": role_name,
            "picked_shutcoins": picked_coins, "picked_ukp": picked_ukp, "unpicked": unpicked, "shutcoins": shutcoins,
            "framed": framed, "frosted": frosted, "coaled": coaled, "coal_open": coal_open, "unique": unique,
            "secrets_sent": secrets_sent, "secrets_open": secrets_open, "crackers": crackers,
            "crackers_open": crackers_open, "cracker_wins": cracker_wins, "naughty": naughty, "nice": nice,
            "krampus_passes": len(k_passes), "krampus_passers": len({int(p.get("from", 0)) for p in k_passes})}


def _clean(name: str) -> str:
    name = " ".join(str(name).split())[:NAME_LEN] or "?"
    return discord.utils.escape_markdown(discord.utils.escape_mentions(name))


def stats_text(s: dict, names: dict, late: bool = False) -> str:
    """The card's text. `names` maps user id -> display name (a missing one shows as a mention, which the
    send never pings)."""
    n = s["count"]
    lines = [f"### 🎄 Advent day {s['day']}" + (" (posted late)" if late else ""),
             f"**{n:,} {'person' if n == 1 else 'people'}** opened {'that day' if late else 'today'}'s door "
             f"({KIND_LABELS.get(s['kind'], s['kind'])})."]
    paid = f"**{s['paid']:,} UKPence** paid out"
    if s["kind"] == "gift":
        bits = [f"**{s['gifts_given']:,}** gift{'' if s['gifts_given'] == 1 else 's'} given ({s['paid']:,} UKPence)"]
        if s["gifts_open"]:
            bits.append(f"{s['gifts_open']:,} not given yet")
        lines.append(", ".join(bits) + ".")
    elif s["kind"] == "gift_shutcoins":
        bits = [f"**{s['gifts_given']:,}** gift{'' if s['gifts_given'] == 1 else 's'} given "
                f"({s['shutcoins']:,} Shutcoin{'' if s['shutcoins'] == 1 else 's'})"]
        if s["gifts_open"]:
            bits.append(f"{s['gifts_open']:,} not given yet")
        lines.append(", ".join(bits) + ".")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "holly_ivy":
        lines.append(f"{s.get('role_name') or 'Holly and Ivy'} given to **{s['holly']:,}**.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "banner":
        lines.append(f"**{s.get('banner', 0):,}** face{'' if s.get('banner') == 1 else 's'} on the server banner.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "choice":
        bits = [f"**{s['picked_shutcoins']:,}** took Shutcoins ({s['shutcoins']:,} in all)",
                f"**{s['picked_ukp']:,}** took UKPence ({s['paid']:,})"]
        if s["unpicked"]:
            bits.append(f"{s['unpicked']:,} haven't picked yet")
        lines.append(", ".join(bits) + ".")
    elif s["kind"] == "museum":
        lines.append(f"**{s.get('framed', 0):,}** message{'' if s.get('framed') == 1 else 's'} hung in the gallery.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "snowball":
        lines.append(f"**{s.get('frosted', 0):,}** snowball{'' if s.get('frosted') == 1 else 's'} hit, "
                     "each one Frost until midnight.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "coal":
        hours = getattr(config, "ADVENT_COAL_HOURS", 4)
        lines.append(f"**{s.get('coaled', 0):,}** lump{'' if s.get('coaled') == 1 else 's'} of coal given, "
                     f"each one Coal for {hours} hours"
                     + (f", {s['coal_open']:,} not given yet." if s.get("coal_open") else "."))
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "secret_message":
        n_sent = s.get("secrets_sent", 0)
        lines.append(f"**{n_sent:,}** secret message{'' if n_sent == 1 else 's'} sent"
                     + (f", {s['secrets_open']:,} not sent yet." if s.get("secrets_open") else "."))
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "cracker":
        n_c = s.get("crackers", 0)
        lines.append(f"**{n_c:,}** cracker{'' if n_c == 1 else 's'} pulled ({s.get('cracker_wins', 0):,} won by "
                     "whoever opened the door)" + (f", {s['crackers_open']:,} not pulled yet." if s.get("crackers_open") else "."))
        lines.append(paid + ".")
    elif s["kind"] == "naughty_nice":
        lines.append(f"Of them, Santa put **{s.get('nice', 0):,}** on the nice list and **{s.get('naughty', 0):,}** "
                     "on the naughty list.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "dinner":
        lines.append(f"**{s['count'] - s['fallbacks']:,}** came to Christmas dinner.")
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "krampus":
        n_pass, who = s.get("krampus_passes", 0), s.get("krampus_passers", 0)
        lines.append(f"Krampus was passed on **{n_pass:,}** time{'' if n_pass == 1 else 's'}"
                     + (f" by {who:,} {'person' if who == 1 else 'different people'}." if n_pass else "."))
        if s["paid"]:
            lines.append(paid + ".")
    elif s["kind"] == "vic_pass":
        lines.append(f"Passes to switch Vic on given to **{s.get('passes', 0):,}**"
                     + (f", {s['passes_pending']:,} waiting on DMs being turned on." if s.get("passes_pending") else "."))
        if s["paid"]:
            lines.append(paid + ".")
    else:
        avg = f" (avg {s['paid'] / n:.0f})" if n else ""
        lines.append(paid + avg + ".")
    if s["fallbacks"]:
        lines.append(f"-# {s['fallbacks']:,} got UKPence instead because the reward failed (counted above).")
    lines.append(f"Different people who've opened a door so far: **{s['unique']:,}**.")
    if s["openers"]:
        shown = sorted((_clean(names.get(u) or f"<@{u}>") for u in s["openers"]), key=str.casefold)
        listed = ", ".join(shown[:NAME_CAP])
        if len(shown) > NAME_CAP:
            listed += f" +{len(shown) - NAME_CAP:,} more"
        lines.append(f"**Who:** {listed}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The nightly job
# ---------------------------------------------------------------------------

def _names(client, ids: list[int]) -> dict:
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    out = {}
    for uid in ids:
        m = guild.get_member(uid) if guild else None
        if m is None and client is not None:
            m = client.get_user(uid)
        if m is not None:
            out[uid] = getattr(m, "display_name", None) or getattr(m, "name", None)
    return out


class StatsCard(discord.ui.LayoutView):
    def __init__(self, text: str):
        super().__init__(timeout=None)
        card = discord.ui.Container(accent_colour=adv.ACCENT)
        card.add_item(discord.ui.TextDisplay(text[:3900]))
        self.add_item(card)


async def stats_tick(client, now: Optional[dt.datetime] = None) -> list[int]:
    """23:55 UK, 1 to 25 Dec: post the day's stats (and yesterday's, if it was missed). Returns the days posted."""
    if not (adv.enabled() and stats_on() and adv.mode() == adv.MODE_LIVE):
        return []
    today = stats_day(now or dt.datetime.now(dt.timezone.utc))
    if today is None:
        return []
    ch = await adv._channel(client, stats_channel())
    if ch is None:
        log.warning("advent stats: channel %s not found", stats_channel())
        return []
    done = []
    for day in days_to_post(adv.load_state(adv.MODE_LIVE), today):
        state = adv.load_state(adv.MODE_LIVE)
        if day in {int(d) for d in state.get("stats_posted", [])}:
            continue
        s = day_stats(state, day)
        text = stats_text(s, _names(client, s["openers"]), late=day != today)
        try:
            await ch.send(view=StatsCard(text), allowed_mentions=adv.NO_PINGS)
        except discord.HTTPException:
            log.exception("advent stats: could not post day %s", day)
            continue
        async with adv._open_lock:
            state = adv.load_state(adv.MODE_LIVE)
            state["stats_posted"] = sorted({int(d) for d in state.get("stats_posted", [])} | {day})
            adv.save_state(state, adv.MODE_LIVE)
        log.info("advent stats: posted day %s (%s openers)", day, s["count"])
        done.append(day)
    return done
