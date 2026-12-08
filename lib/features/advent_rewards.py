"""What's behind an advent door besides UKPence (config.ADVENT_DOOR_REWARDS maps day -> kind).

  ukp        the usual 50-100 prize (paid in advent.open_door)
  holly_ivy  a festive colour role for ADVENT_HOLLY_IVY_DAYS: the door's own (ADVENT_FESTIVE_ROLES, else
             ADVENT_HOLLY_IVY_ROLE, Holly and Ivy), named and coloured from the server. The expiry is kept in the state file and
             the scheduler's sweep (advent.expiry_tick) takes the role off again, so a restart never
             strands it. It always comes off before 18 Dec, when the holiday role colours start.
  gift       the rolled prize goes to a member the opener picks (not themself, not a bot). It's paid
             once, when they pick, and announced (no pings) in ADVENT_GIFT_ANNOUNCE_CHANNEL.
  vic_pass   a one-time pass to switch Vic on in ADVENT_VIC_PASS_CHANNEL for ADVENT_VIC_PASS_MINUTES, usable for
             ADVENT_VIC_PASS_DAYS. It's the persona pass (lib/features/persona_control.py), DMed with a button,
             from the advent calendar. Shut DMs leave it pending (no pass, no UKPence, nothing posted in the
             channel) until the door is opened again with DMs on. Given once.
  banner     the opener's profile picture goes on the server banner for the rest of that UK day, and the usual
             banner goes back up at midnight (lib/features/advent_banner.py: batched redraws, restore, state).
             No UKPence, unless the banner can't be done (ADVENT_BANNER_ENABLED off, no banner feature), when
             the door falls back to the usual prize.
  gift_shutcoins
             a gift like the one above, but the prize is ADVENT_GIFT_SHUTCOINS (1 to 5) Shutcoins, rolled when
             the opener picks who gets it (nothing is rolled at opening). Same rules, announcement and DM.
  museum     the Ghost of Christmas Past: the opener's own most-reacted message of the year (public channels only),
             hung in a gallery as a framed picture with a museum label (lib/features/advent_museum.py). The message
             is picked and kept at opening; the picture is drawn in the background and cached, and the activity
             fetches it from /advent/museum/<day>. Text-only messages, and not from announcement channels.
             No UKPence. With nothing to hang, the door says so and pays nothing. Test mode picks and draws
             it too (it changes nothing).
  snowball   the opener throws ADVENT_SNOWBALLS (2) snowballs at members they pick (not themself, not a bot, not
             someone already frosted). Each one hit wears ADVENT_FROST_ROLE (Frost) until midnight UK, kept in
             the state file's expiries and swept like the festive roles. Each hit is announced (no pings) in
             ADVENT_GIFT_ANNOUNCE_CHANNEL and DMed to the member hit. No UKPence, unless there's no Frost role,
             when the door falls back to the usual prize.
  coal       a dud door: the opener gives one lump of coal to a member they pick (not themself, not a bot, not
             someone already wearing Coal). They wear ADVENT_COAL_ROLE (Coal) for ADVENT_COAL_HOURS (4), not until
             midnight, kept in the state file's expiries and swept like the rest. Announced (no pings) in
             ADVENT_GIFT_ANNOUNCE_CHANNEL and DMed to them, naming who gave it. No UKPence, unless there's no Coal
             role, when the door falls back to the usual prize.
  choice     the opener picks: ADVENT_CHOICE_SHUTCOINS (1 to 5) Shutcoins or the usual 50 to 100 UKPence,
             rolled when they pick (choose()). Paid once; until they pick it waits, any day.

Test mode never changes anything: no role, no pass, no UKPence. It says what you'd have got.
Both the activity (lib/activities/advent_web.py) and the Discord button grid use these.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Optional

import discord

import config
from lib.features import advent as adv

log = logging.getLogger(__name__)

NO_PINGS = discord.AllowedMentions.none()


@dataclass
class Grant:
    text: str
    ok: bool = True
    data: dict = field(default_factory=dict)


HOLLY_NAME = "Holly and Ivy"


def _role_id(day: int = 0) -> int:
    """The colour role behind a holly_ivy door: ADVENT_FESTIVE_ROLES[day], else ADVENT_HOLLY_IVY_ROLE. A door
    listed with no id yet (None) gives 0: no role, so the door pays UKPence instead."""
    roles = getattr(config, "ADVENT_FESTIVE_ROLES", {}) or {}
    if int(day) in roles:
        return int(roles[int(day)] or 0)
    return int(getattr(config, "ADVENT_HOLLY_IVY_ROLE", 0) or 0)


def role_look(role) -> dict:
    """A role's name and its colours as hex (one, or two or three for a gradient), for the page."""
    cols = []
    for attr in ("colour", "secondary_colour", "tertiary_colour"):
        c = getattr(role, attr, None)
        v = getattr(c, "value", c)
        if isinstance(v, int) and v:
            cols.append(f"#{v:06x}")
    return {"role_name": getattr(role, "name", None) or HOLLY_NAME, "role_colours": cols}


def _guild(client):
    return client.get_guild(config.GUILD_ID) if client is not None else None


async def grant(client, user_id: int, day: int, kind: str, amount: int, already: bool) -> Grant:
    """Hand over (or in test mode describe) the door's reward."""
    if kind == "holly_ivy":
        return await _holly_ivy(client, user_id, day, already)
    if kind == "gift":
        return _gift(user_id, day, amount)
    if kind == "gift_shutcoins":
        return _gift_shutcoins(user_id, day)
    if kind == "vic_pass":
        return await _vic_pass(client, user_id, day, already)
    if kind == "banner":
        return await _banner(client, user_id, day, already)
    if kind == "choice":
        return _choice(user_id, day)
    if kind == "museum":
        return await _museum(client, user_id, day, already)
    if kind == "snowball":
        return await _snowball(client, user_id, day)
    if kind == "coal":
        return await _coal(client, user_id, day)
    return Grant("")


async def fall_back(client, user_id: int, day: int, kind: str) -> Grant:
    """A live reward that couldn't be handed over becomes a UKP prize, so nobody opens an empty door."""
    import random
    amount = adv.draw_prize(random.SystemRandom())
    if adv.is_test():
        return Grant(f"That reward didn't work just now. Live, you'd have got {amount:,} UKPence instead.",
                     data={"fallback": amount})
    if not adv._pay(user_id, amount, day):
        return Grant("That one got stuck in the chimney and the bank couldn't cover a swap. Tell an operator.",
                     ok=False)
    async with adv._open_lock:
        state = adv.load_state()
        state.setdefault("opens", {}).setdefault(str(user_id), {})[str(day)] = amount
        adv.set_reward(state, user_id, day, fallback=amount)
        adv.save_state(state)
    log.info("advent: %s fell back to %s UKP for %s on %s", kind, amount, user_id, day)
    return Grant(f"That one got stuck in the chimney, so here's {amount:,} UKPence instead.",
                 data={"fallback": amount})


# ---------------------------------------------------------------------------
# Holly and Ivy, and the other festive colour roles
# ---------------------------------------------------------------------------

async def _holly_ivy(client, user_id: int, day: int, already: bool) -> Grant:
    """A festive colour role for a couple of days: the door's own role (ADVENT_FESTIVE_ROLES), named and coloured
    from the server, so a later door can give a different one."""
    days = int(getattr(config, "ADVENT_HOLLY_IVY_DAYS", 2))
    guild = _guild(client)
    role = guild.get_role(_role_id(day)) if guild else None
    look = role_look(role) if role is not None else {"role_name": HOLLY_NAME, "role_colours": []}
    if adv.is_test():
        return Grant(f"You'd wear the {look['role_name']} role colour for {days} days. Test mode, so no role was given.",
                     data={"days": days, **look})
    if already:
        r = adv.reward_of(adv.load_state(), user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        name = r.get("role_name") or HOLLY_NAME
        return Grant(f"This one gave you the {name} role colour.",
                     data={"until": r.get("until"), "role_name": name, "role_colours": r.get("role_colours") or []})
    member = guild.get_member(int(user_id)) if guild else None
    if role is None or member is None:
        log.warning("advent: festive role %s or member %s not found", _role_id(day), user_id)
        return Grant("", ok=False)
    until = adv.holly_expiry(dt.datetime.now(dt.timezone.utc), adv.year(), day)
    try:
        await member.add_roles(role, reason=f"Advent calendar: window {day}")
    except discord.HTTPException:
        log.exception("advent: could not add %s to %s", look["role_name"], user_id)
        return Grant("", ok=False)
    ts = int(until.timestamp())
    async with adv._open_lock:
        state = adv.load_state()
        adv.add_expiry(state, "role", ts, user_id=int(user_id), role_id=role.id, guild_id=guild.id)
        adv.set_reward(state, user_id, day, until=ts, role_id=role.id, **look)
        adv.save_state(state)
    log.info("advent: %s on %s until %s", look["role_name"], user_id, ts)
    return Grant(f"You're wearing the {look['role_name']} role colour for {days} days.", data={"until": ts, **look})


# ---------------------------------------------------------------------------
# A pass to switch Vic on
# ---------------------------------------------------------------------------

PASS_GRANTER_NAME = "The advent calendar"     # who the pass says it's from


def _pass_settings() -> tuple:
    channel_id = int(getattr(config, "ADVENT_VIC_PASS_CHANNEL", 0) or config.CHANNELS.GENERAL)
    minutes = int(getattr(config, "ADVENT_VIC_PASS_MINUTES", 5))
    days = int(getattr(config, "ADVENT_VIC_PASS_DAYS", 3))
    return channel_id, minutes, days


def _channel_label(client, channel_id: int) -> str:
    ch = client.get_channel(channel_id) if client is not None else None
    name = getattr(ch, "name", None)
    if name:
        return f"#{name}"
    return "#general" if channel_id == config.CHANNELS.GENERAL else "the chat"


def pass_state(pid) -> Optional[str]:
    """open, used, revoked or expired; None when the pass is unknown (or long forgotten)."""
    try:
        from lib.features import persona_control as pc
        p = pc.load_passes().get(str(pid))
        return pc.pass_status(p) if p else None
    except Exception:
        log.exception("advent: could not read pass %s", pid)
        return None


DMS_SHUT_TEXT = ("Your DMs are shut, so I couldn't send your pass. Turn on DMs from server members and open "
                 "this door again to get it.")
RETRY_TEXT = "Your pass didn't send just now. Open this door again in a bit to get it."
_pass_locks: dict = {}


async def _vic_pass(client, user_id: int, day: int, already: bool) -> Grant:
    """A pass is only ever DMed. Shut DMs leave the door pending (no pass, no UKPence): opening it again,
    any day, tries the DM again, and the pass (with its full 3 days) is made only once a DM gets through."""
    channel_id, minutes, days = _pass_settings()
    what = (f"a one-time pass to switch Vic on in {_channel_label(client, channel_id)} "
            f"for {minutes} minute{'' if minutes == 1 else 's'}")
    if adv.is_test():
        return Grant(f"You'd get {what}, to use any time in the next {days} days. Test mode, so no pass was given.",
                     data={"minutes": minutes, "days": days})
    lock = _pass_locks.setdefault((int(user_id), int(day)), asyncio.Lock())
    async with lock:                       # a double-press can't send two passes
        r = adv.reward_of(adv.load_state(), user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        if r.get("pass_id"):               # one pass per door, however often it's opened
            return Grant(f"This one gave you {what}.",
                         data={"until": r.get("until"), "pass": pass_state(r.get("pass_id"))})
        me = getattr(client, "user", None) if client is not None else None
        guild = _guild(client)
        user = guild.get_member(int(user_id)) if guild else None
        if user is None and client is not None:
            try:
                user = await client.fetch_user(int(user_id))
            except Exception:
                user = None
        if me is None or user is None:
            log.warning("advent: no bot user or member %s for a Vic pass", user_id)
            return await _pass_not_sent(user_id, day, already, RETRY_TEXT)
        granter = SimpleNamespace(id=me.id, display_name=PASS_GRANTER_NAME)
        from lib.features import persona_control as pc
        try:
            pid, p = await pc.give_pass(client, granter, user, channel_id, minutes, ttl=days * 24 * 3600,
                                        channel_fallback=False)
        except discord.Forbidden:
            log.info("advent: %s has DMs shut; Vic pass for window %s is pending", user_id, day)
            return await _pass_pending(user_id, day, DMS_SHUT_TEXT)
        except Exception:
            log.exception("advent: could not give %s a Vic pass", user_id)
            return await _pass_not_sent(user_id, day, already, RETRY_TEXT)
        until = int(float(p["expires_at"]))
        async with adv._open_lock:
            state = adv.load_state()
            rec = adv.set_reward(state, user_id, day, pass_id=pid, until=until)
            rec.pop("pending", None)
            adv.save_state(state)
    log.info("advent: Vic pass %s to %s until %s%s", pid, user_id, until, " (retry)" if already else "")
    return Grant(f"You've got {what}. It's in your DMs: press its button whenever you like in the next {days} days.",
                 data={"until": until, "pass": "open"})


async def _pass_pending(user_id: int, day: int, text: str) -> Grant:
    async with adv._open_lock:
        state = adv.load_state()
        adv.set_reward(state, user_id, day, pending=True)
        adv.save_state(state)
    return Grant(text, data={"pass": "pending"})


async def _pass_not_sent(user_id: int, day: int, already: bool, text: str) -> Grant:
    """Shut DMs aside: a first open falls back to UKPence (open_door does that), a retry stays pending."""
    if not already:
        return Grant("", ok=False)
    return await _pass_pending(user_id, day, text)


# ---------------------------------------------------------------------------
# A face on the server banner
# ---------------------------------------------------------------------------

BANNER_TEXT = {
    "soon": "Your profile picture is going on the server banner for the rest of today. It updates every few minutes.",
    "on": "Your profile picture is on the server banner for the rest of today.",
    "over": "Your profile picture was on the server banner for the day.",
}


async def _banner(client, user_id: int, day: int, already: bool) -> Grant:
    from lib.features import advent_banner as ab
    until = ab.day_end(day)
    if adv.is_test():
        return Grant("Live, your profile picture would go on the server banner for the rest of the day. "
                     "Test mode, so the banner wasn't touched.", data={"banner": "test", "until": until})
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("fallback"):
        return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
    if not already:
        guild = _guild(client)
        if not ab.enabled() or guild is None or "BANNER" not in set(getattr(guild, "features", []) or []):
            log.warning("advent: banner door can't be done (enabled=%s, guild=%s)", ab.enabled(), guild is not None)
            return Grant("", ok=False)
        async with adv._open_lock:
            state = adv.load_state()
            adv.set_reward(state, user_id, day, at=time.time())
            adv.save_state(state)
        ab.kick(client)
    status = ab.status_for(user_id, day)
    return Grant(BANNER_TEXT[status], data={"banner": status, "until": until})


# ---------------------------------------------------------------------------
# The Ghost of Christmas Past: their most-reacted message, framed
# ---------------------------------------------------------------------------

def _museum_text(s: dict) -> str:
    n = int(s.get("total") or 0)
    where = f" in #{s['channel']}" if s.get("channel") else ""
    return (f"Your most-reacted message of {adv.year()} is hanging in the gallery: "
            f"{n:,} reaction{'' if n == 1 else 's'}{where} on {s.get('date')}.")


def _museum_empty_text() -> str:
    return (f"The Ghost of Christmas Past went through everything you said in {adv.year()} and found no message "
            "with a reaction on it. Your frame stays empty this year.")


def museum_draw(client, user_id: int, ex: dict, day: int):
    """Draw (or fetch the cached) picture in the background, so it's ready when the page asks."""
    from lib.features import advent_museum as am

    async def run():
        try:
            await am.render_png(client, user_id, ex, day)
        except Exception:
            log.exception("advent: museum picture failed for %s", user_id)
    return asyncio.create_task(run())


async def _museum(client, user_id: int, day: int, already: bool) -> Grant:
    from lib.features import advent_museum as am
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("fallback"):
        return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
    if r.get("empty"):
        return Grant(_museum_empty_text(), data={"empty": True})
    ex = r.get("exhibit")
    if not ex:
        ex = await am.find_exhibit(client, user_id, adv.year())
        if ex is None:
            # Nothing to hang: the door says so, and pays nothing (Owen, 7 Dec 2026). Kept, so it isn't looked for twice.
            log.info("advent: nothing of %s's to hang (window %s)", user_id, day)
            async with adv._open_lock:
                state = adv.load_state()
                adv.set_reward(state, user_id, day, empty=True)
                adv.save_state(state)
            return Grant(_museum_empty_text(), data={"empty": True})
        ex["channel"] = am.channel_name(client, ex["channel_id"])
        async with adv._open_lock:
            state = adv.load_state()
            adv.set_reward(state, user_id, day, exhibit=ex)
            adv.save_state(state)
        log.info("advent: museum %s for %s: message %s, %s reactions", day, user_id, ex["message_id"], ex["total"])
    museum_draw(client, user_id, ex, day)
    s = am.summary(ex, ex.get("channel"))
    text = _museum_text(s)
    if adv.is_test():
        text += " Test mode, though this door pays nothing either way."
    return Grant(text, data={"exhibit": s})


# ---------------------------------------------------------------------------
# Shutcoins or UKPence, the opener's pick
# ---------------------------------------------------------------------------

CHOICES = ("shutcoins", "ukp")


def _shutcoin_range() -> tuple:
    low, high = getattr(config, "ADVENT_CHOICE_SHUTCOINS", (1, 5))
    return int(low), int(high)


def _choice_text(r: dict) -> str:
    if r.get("picked") == "shutcoins":
        n = int(r.get("shutcoins") or 0)
        return f"You picked Shutcoins and got {n:,} of them."
    if r.get("picked") == "ukp":
        return f"You picked UKPence and got {int(r.get('amount') or 0):,}."
    return ""


def _choice(user_id: int, day: int) -> Grant:
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("picked"):
        return Grant(_choice_text(r), data={"picked": r["picked"], "shutcoins": r.get("shutcoins"),
                                            "amount": r.get("amount")})
    low, high = _shutcoin_range()
    return Grant(f"Your pick: {low} to {high} Shutcoins, or 50 to 100 UKPence.", data={"picked": None})


class ChoiceError(Exception):
    pass


async def choose(client, user_id: int, day: int, pick: str, rng=None) -> dict:
    """The opener of a choice door picks Shutcoins or UKPence. Rolls and pays once (live). Raises ChoiceError
    with a message to show; a failed payment leaves the pick open so they can try again."""
    import random
    if pick not in CHOICES:
        raise ChoiceError("Pick Shutcoins or UKPence.")
    rng = rng or random.SystemRandom()
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, user_id, day)
        if day not in adv.opened(state, user_id) or r.get("kind") != "choice":
            raise ChoiceError("That window hasn't got a choice in it.")
        if r.get("picked"):
            raise ChoiceError("You've already picked.")
        if pick == "shutcoins":
            low, high = _shutcoin_range()
            n = rng.randint(low, high)
            if not adv.is_test():
                from lib.economy.economy_manager import add_shutcoins
                try:
                    add_shutcoins(int(user_id), n, reason=f"Advent calendar: window {day}")
                except Exception:
                    log.exception("advent: shutcoin payout failed for %s", user_id)
                    raise ChoiceError("The Shutcoins didn't go through just now. Try again in a bit.")
            adv.set_reward(state, user_id, day, picked="shutcoins", shutcoins=n)
        else:
            n = adv.draw_prize(rng)
            if not adv.is_test() and not adv._pay(user_id, n, day):
                raise ChoiceError("The bank couldn't cover that just now. Try again in a bit.")
            state.setdefault("opens", {}).setdefault(str(user_id), {})[str(day)] = n
            adv.set_reward(state, user_id, day, picked="ukp", amount=n)
        adv.save_state(state)
        r = adv.reward_of(state, user_id, day)
    log.info("advent[%s]: %s picked %s on window %s: %s", adv.mode(), user_id, pick, day, n)
    text = _choice_text(r) + (" Test mode, so nothing was paid." if adv.is_test() else "")
    return {"picked": pick, "amount": n, "text": text, "test": adv.is_test()}


# ---------------------------------------------------------------------------
# Gift a door
# ---------------------------------------------------------------------------

def _gift(user_id: int, day: int, amount: int) -> Grant:
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("to"):
        return Grant(f"You gave this one's {amount:,} UKPence away.", data={"to": str(r["to"]), "amount": amount})
    return Grant(f"{amount:,} UKPence, but it isn't for you: pick a member and it's theirs.",
                 data={"to": None, "amount": amount})


def _gift_shutcoin_range() -> tuple:
    low, high = getattr(config, "ADVENT_GIFT_SHUTCOINS", (1, 5))
    return int(low), int(high)


def shutcoin_words(n: int) -> str:
    return f"{int(n):,} Shutcoin{'' if int(n) == 1 else 's'}"


def gift_words(g: dict) -> str:
    """What a sent gift was, for a message: '73 UKPence' or '3 Shutcoins'."""
    if g.get("currency") == "shutcoins":
        return shutcoin_words(g.get("amount") or 0)
    return f"{int(g.get('amount') or 0):,} UKPence"


def _gift_shutcoins(user_id: int, day: int) -> Grant:
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("to"):
        n = int(r.get("shutcoins") or 0)
        return Grant(f"You gave this one's {shutcoin_words(n)} away.",
                     data={"to": str(r["to"]), "shutcoins": n, "currency": "shutcoins"})
    low, high = _gift_shutcoin_range()
    return Grant(f"{low} to {high} Shutcoins, but they aren't for you: pick a member and they're theirs.",
                 data={"to": None, "currency": "shutcoins"})


class GiftError(Exception):
    pass


async def send_gift(client, giver_id: int, target, day: int, rng=None) -> dict:
    """Give window `day`'s prize to `target` (a guild member). Pays once (live), records who got it and
    announces it without pinging. A gift door's prize is the UKPence rolled at opening; a gift_shutcoins
    door's is 1 to 5 Shutcoins, rolled now. Raises GiftError with a message to show.

    Returns {to, name, amount, currency ('ukp' or 'shutcoins'), shutcoins (for a Shutcoin gift), test}:
    amount is the UKPence or the Shutcoins given."""
    import random
    error = adv.gift_error(giver_id, target)
    if error:
        raise GiftError(error)
    async with adv._open_lock:
        state = adv.load_state()
        mine = adv.opened(state, giver_id)
        r = adv.reward_of(state, giver_id, day)
        kind = r.get("kind")
        if day not in mine or kind not in adv.GIFT_KINDS:
            raise GiftError("That window hasn't got a gift in it.")
        if r.get("to"):
            raise GiftError("You've already given this one away.")
        reason = f"Advent calendar gift from {giver_id}: window {day}"
        extra = {}
        if kind == "gift_shutcoins":
            low, high = _gift_shutcoin_range()
            amount = (rng or random.SystemRandom()).randint(low, high)
            if not adv.is_test():
                from lib.economy.economy_manager import add_shutcoins
                try:
                    add_shutcoins(int(target.id), int(amount), reason=reason)
                except Exception:
                    log.exception("advent: shutcoin gift payout failed")
                    raise GiftError("The Shutcoins didn't go through just now. Try again in a bit.")
            extra["shutcoins"] = amount
        else:
            amount = mine[day]
            if not adv.is_test():
                from lib.economy.economy_manager import add_bb
                try:
                    paid = bool(add_bb(int(target.id), int(amount), reason=reason))
                except Exception:
                    log.exception("advent: gift payout failed")
                    paid = False
                if not paid:
                    raise GiftError("The bank couldn't cover that gift just now. Try again in a bit.")
        adv.set_reward(state, giver_id, day, to=int(target.id), to_name=getattr(target, "display_name", None),
                       **extra)
        adv.save_state(state)
    g = {"to": str(target.id), "name": getattr(target, "display_name", None), "amount": amount,
         "currency": "shutcoins" if kind == "gift_shutcoins" else "ukp", "test": adv.is_test()}
    if kind == "gift_shutcoins":
        g["shutcoins"] = amount
    what = gift_words(g)
    log.info("advent[%s]: %s gave %s to %s (window %s)", adv.mode(), giver_id, what, target.id, day)
    if not adv.is_test():
        await _announce_gift(client, giver_id, target, day, what)
        await _dm_gift(client, giver_id, target, day, what)
    return g


async def _announce_gift(client, giver_id: int, target, day: int, what: str) -> None:
    cid = int(getattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 0) or 0)
    if not cid or client is None:
        return
    ch = await adv._channel(client, cid)
    if ch is None:
        return
    guild = _guild(client)
    giver = guild.get_member(int(giver_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(giver, "display_name", "Someone"))
    try:
        await ch.send(f"🎁 **{name}** opened advent window {day} and gave it to <@{target.id}>: "
                      f"**{what}**. Merry Christmas.", allowed_mentions=NO_PINGS)
    except discord.HTTPException:
        log.exception("advent: could not announce a gift")


async def _dm_gift(client, giver_id: int, target, day: int, what: str) -> None:
    """Tell the person who got the gift, by DM. Closed DMs or a failure just get logged."""
    guild = _guild(client) if client is not None else None
    giver = guild.get_member(int(giver_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(giver, "display_name", "Someone"))
    try:
        await target.send(f"🎁 **{name}** opened window {day} of the advent calendar and gave the prize to you: "
                          f"**{what}**. It's already in your balance. Merry Christmas.",
                          allowed_mentions=NO_PINGS)
    except (discord.HTTPException, AttributeError):
        log.info("advent: couldn't DM gift to %s", getattr(target, "id", target))


# ---------------------------------------------------------------------------
# Snowball fight: hit members with the Frost role until midnight
# ---------------------------------------------------------------------------

FROST_NAME = "Frost"


def _snowballs() -> int:
    return max(1, int(getattr(config, "ADVENT_SNOWBALLS", 2) or 2))


def _frost_role(client):
    guild = _guild(client)
    rid = int(getattr(config, "ADVENT_FROST_ROLE", 0) or 0)
    return guild.get_role(rid) if guild is not None and rid else None


def midnight_after(now: float) -> int:
    """Epoch seconds of the next midnight UK after `now`: when a snowball's Frost comes off (the rest of the UK
    day it was thrown, whichever day that is)."""
    local = dt.datetime.fromtimestamp(now, dt.timezone.utc).astimezone(adv.UK)
    nxt = local.date() + dt.timedelta(days=1)
    return int(adv.UK.localize(dt.datetime(nxt.year, nxt.month, nxt.day)).timestamp())


def snowball_view(r: dict) -> dict:
    """A snowball door's record as the page shows it: who was hit, how many snowballs are left, the role."""
    hits = [{"to": str(h["to"]), "name": h.get("name")} for h in r.get("hits") or []]
    throws = int(r.get("throws") or _snowballs())
    return {"hits": hits, "throws": throws, "left": max(0, throws - len(hits)),
            "roleName": r.get("role_name") or FROST_NAME, "roleColours": list(r.get("role_colours") or [])}


def _snowball_text(v: dict) -> str:
    names = [discord.utils.escape_markdown(h.get("name") or "someone") for h in v["hits"]]
    left = v["left"]
    balls = f"{left} snowball{'' if left == 1 else 's'}"
    if not names:
        return (f"{balls} to throw. Pick who to hit: they'll wear the {v['roleName']} role colour until midnight."
                + (" Test mode, so nobody gets the role." if adv.is_test() else ""))
    hit = " and ".join(names)
    return f"You hit {hit}." + (f" {balls} left to throw." if left else "")


async def _snowball(client, user_id: int, day: int) -> Grant:
    """Opening the door hands over the snowballs; throw_snowball() does the hitting. No Frost role on the
    server (live) means there's nothing to throw, so the door falls back to UKPence."""
    role = _frost_role(client)
    if role is None and not adv.is_test():
        log.warning("advent: Frost role %s not found", getattr(config, "ADVENT_FROST_ROLE", 0))
        return Grant("", ok=False)
    look = role_look(role) if role is not None else {"role_name": FROST_NAME, "role_colours": []}
    if look["role_name"] == HOLLY_NAME:
        look["role_name"] = FROST_NAME
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        if "throws" not in r:                     # first open: how many, and the role's look for the page
            r = adv.set_reward(state, user_id, day, throws=_snowballs(), hits=[], **look)
            adv.save_state(state)
    v = snowball_view(r)
    return Grant(_snowball_text(v), data=v)


class SnowballError(Exception):
    pass


def snowball_error(thrower_id: int, target) -> Optional[str]:
    if target is None:
        return "Pick someone first."
    if int(target.id) == int(thrower_id):
        return "You can't hit yourself. Pick someone else."
    if getattr(target, "bot", False):
        return "Bots don't feel the cold. Pick a person."
    if getattr(target, "guild", None) is None and not hasattr(target, "joined_at"):
        return "They need to be in the server."
    return None


async def throw_snowball(client, thrower_id: int, target, day: int) -> dict:
    """Hit `target` (a guild member) with one of window `day`'s snowballs: the Frost role until midnight UK
    (live), its expiry in the state file, an announcement without pings and a DM. Raises SnowballError with a
    message to show. Someone already frosted (from anyone) can't be hit again: pick someone else.

    Returns {to, name, left, until, test, text}."""
    error = snowball_error(thrower_id, target)
    if error:
        raise SnowballError(error)
    role = _frost_role(client)
    live = not adv.is_test()
    if live and role is None:
        raise SnowballError("The snow's melted: the Frost role is missing. Tell an operator.")
    if role is not None and role in (getattr(target, "roles", None) or []):
        raise SnowballError(f"{getattr(target, 'display_name', 'They')} is already frosted today. Pick someone else.")
    until = midnight_after(time.time())
    hit = {"to": int(target.id), "name": getattr(target, "display_name", None), "at": int(time.time())}
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, thrower_id, day)
        if day not in adv.opened(state, thrower_id) or r.get("kind") != "snowball" or r.get("fallback"):
            raise SnowballError("That window hasn't got any snowballs in it.")
        v = snowball_view(r)
        if any(h["to"] == str(target.id) for h in v["hits"]):
            raise SnowballError("You've already hit them. Pick someone else.")
        if v["left"] <= 0:
            raise SnowballError("You're out of snowballs.")
        hits = list(r.get("hits") or []) + [hit]          # held now, so a double-press can't throw a third
        adv.set_reward(state, thrower_id, day, hits=hits, throws=v["throws"])
        adv.save_state(state)
    if live:
        try:
            await target.add_roles(role, reason=f"Advent calendar: a snowball from window {day}")
        except discord.HTTPException:
            log.exception("advent: could not frost %s", target.id)
            async with adv._open_lock:                    # give the snowball back
                state = adv.load_state()
                r = adv.reward_of(state, thrower_id, day)
                adv.set_reward(state, thrower_id, day,
                               hits=[h for h in r.get("hits") or [] if int(h["to"]) != int(target.id)])
                adv.save_state(state)
            raise SnowballError("That snowball missed. Try again in a bit.")
        async with adv._open_lock:
            state = adv.load_state()
            adv.add_expiry(state, "role", until, user_id=int(target.id), role_id=role.id,
                           guild_id=getattr(_guild(client), "id", config.GUILD_ID))
            adv.save_state(state)
    left = v["left"] - 1
    name = getattr(target, "display_name", None)
    log.info("advent[%s]: %s hit %s with a snowball (window %s)", adv.mode(), thrower_id, target.id, day)
    if live:
        await _announce_snowball(client, thrower_id, target, day)
        await _dm_snowball(client, thrower_id, target, day)
        text = f"❄️ Hit! {name or 'They'} is wearing Frost until midnight."
    else:
        text = f"❄️ Hit! Live, {name or 'they'} would wear Frost until midnight. Test mode, so no role was given."
    if left:
        text += f" {left} snowball{'' if left == 1 else 's'} left."
    return {"to": str(target.id), "name": name, "left": left, "until": until, "test": not live, "text": text}


async def _announce_snowball(client, thrower_id: int, target, day: int) -> None:
    cid = int(getattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 0) or 0)
    if not cid or client is None:
        return
    ch = await adv._channel(client, cid)
    if ch is None:
        return
    guild = _guild(client)
    thrower = guild.get_member(int(thrower_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(thrower, "display_name", "Someone"))
    try:
        await ch.send(f"❄️ **{name}** opened advent window {day} and hit <@{target.id}> with a snowball. "
                      f"They're frosted until midnight.", allowed_mentions=NO_PINGS)
    except discord.HTTPException:
        log.exception("advent: could not announce a snowball")


async def _dm_snowball(client, thrower_id: int, target, day: int) -> None:
    guild = _guild(client) if client is not None else None
    thrower = guild.get_member(int(thrower_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(thrower, "display_name", "Someone"))
    try:
        await target.send(f"❄️ **{name}** opened window {day} of the advent calendar and hit you with a snowball. "
                          f"You're wearing the Frost role colour until midnight.", allowed_mentions=NO_PINGS)
    except (discord.HTTPException, AttributeError):
        log.info("advent: couldn't DM a snowball to %s", getattr(target, "id", target))


# ---------------------------------------------------------------------------
# Lump of coal: a dud door; the opener gives one member the Coal role for a few hours
# ---------------------------------------------------------------------------

COAL_NAME = "Coal"
COAL_LUMPS = 1                                     # one lump per opener


def coal_hours() -> float:
    return max(0.25, float(getattr(config, "ADVENT_COAL_HOURS", 4) or 4))


def _hours_words() -> str:
    h = coal_hours()
    n = int(h) if float(h).is_integer() else h
    return f"{n} hour{'' if n == 1 else 's'}"


def _coal_role(client):
    guild = _guild(client)
    rid = int(getattr(config, "ADVENT_COAL_ROLE", 0) or 0)
    return guild.get_role(rid) if guild is not None and rid else None


def coal_view(r: dict) -> dict:
    """A coal door's record as the page shows it: who got the lump (and until when), whether it's still to give,
    the role and how long it lasts."""
    hits = [{"to": str(h["to"]), "name": h.get("name"), "until": h.get("until")} for h in r.get("hits") or []]
    throws = int(r.get("throws") or COAL_LUMPS)
    return {"hits": hits, "throws": throws, "left": max(0, throws - len(hits)), "hours": coal_hours(),
            "roleName": r.get("role_name") or COAL_NAME, "roleColours": list(r.get("role_colours") or [])}


def _coal_text(v: dict) -> str:
    if not v["hits"]:
        return (f"A lump of coal. Nothing for you, but you can give it to someone: they'll wear the {v['roleName']} "
                f"role colour for {_hours_words()}." + (" Test mode, so nobody gets the role." if adv.is_test() else ""))
    name = discord.utils.escape_markdown(v["hits"][0].get("name") or "someone")
    return f"You gave your lump of coal to {name}."


async def _coal(client, user_id: int, day: int) -> Grant:
    """Opening the door hands over the lump; give_coal() does the giving. No Coal role on the server (live) means
    there's nothing to give, so the door falls back to UKPence."""
    role = _coal_role(client)
    if role is None and not adv.is_test():
        log.warning("advent: Coal role %s not found", getattr(config, "ADVENT_COAL_ROLE", 0))
        return Grant("", ok=False)
    look = role_look(role) if role is not None else {"role_name": COAL_NAME, "role_colours": []}
    if look["role_name"] == HOLLY_NAME:
        look["role_name"] = COAL_NAME
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        if "throws" not in r:                     # first open: the lump, and the role's look for the page
            r = adv.set_reward(state, user_id, day, throws=COAL_LUMPS, hits=[], **look)
            adv.save_state(state)
    v = coal_view(r)
    return Grant(_coal_text(v), data=v)


class CoalError(Exception):
    pass


def coal_error(giver_id: int, target) -> Optional[str]:
    if target is None:
        return "Pick someone first."
    if int(target.id) == int(giver_id):
        return "You can't give it to yourself. Pick someone else."
    if getattr(target, "bot", False):
        return "Bots have no stocking to put it in. Pick a person."
    if getattr(target, "guild", None) is None and not hasattr(target, "joined_at"):
        return "They need to be in the server."
    return None


async def give_coal(client, giver_id: int, target, day: int) -> dict:
    """Give `target` (a guild member) window `day`'s lump of coal: the Coal role for ADVENT_COAL_HOURS (live), its
    expiry in the state file, an announcement without pings and a DM naming the giver. Raises CoalError with a
    message to show. Someone already wearing Coal (from anyone) can't get another: pick someone else.

    Returns {to, name, left, until, test, text}."""
    error = coal_error(giver_id, target)
    if error:
        raise CoalError(error)
    role = _coal_role(client)
    live = not adv.is_test()
    if live and role is None:
        raise CoalError("The coal's gone up the chimney: the Coal role is missing. Tell an operator.")
    if role is not None and role in (getattr(target, "roles", None) or []):
        raise CoalError(f"{getattr(target, 'display_name', 'They')} already has a lump of coal. Pick someone else.")
    now = time.time()
    until = int(now + coal_hours() * 3600)
    hit = {"to": int(target.id), "name": getattr(target, "display_name", None), "at": int(now), "until": until}
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, giver_id, day)
        if day not in adv.opened(state, giver_id) or r.get("kind") != "coal" or r.get("fallback"):
            raise CoalError("That window hasn't got any coal in it.")
        v = coal_view(r)
        if v["left"] <= 0:
            raise CoalError("You've already given your lump of coal away.")
        hits = list(r.get("hits") or []) + [hit]          # held now, so a double-press can't give a second
        adv.set_reward(state, giver_id, day, hits=hits, throws=v["throws"])
        adv.save_state(state)
    if live:
        try:
            await target.add_roles(role, reason=f"Advent calendar: a lump of coal from window {day}")
        except discord.HTTPException:
            log.exception("advent: could not give coal to %s", target.id)
            async with adv._open_lock:                    # give the lump back
                state = adv.load_state()
                r = adv.reward_of(state, giver_id, day)
                adv.set_reward(state, giver_id, day,
                               hits=[h for h in r.get("hits") or [] if int(h["to"]) != int(target.id)])
                adv.save_state(state)
            raise CoalError("The coal didn't land. Try again in a bit.")
        async with adv._open_lock:
            state = adv.load_state()
            adv.add_expiry(state, "role", until, user_id=int(target.id), role_id=role.id,
                           guild_id=getattr(_guild(client), "id", config.GUILD_ID))
            adv.save_state(state)
    name = getattr(target, "display_name", None)
    hours = _hours_words()
    log.info("advent[%s]: %s gave %s a lump of coal (window %s)", adv.mode(), giver_id, target.id, day)
    if live:
        await _announce_coal(client, giver_id, target, day)
        await _dm_coal(client, giver_id, target, day)
        text = f"🪨 Done. {name or 'They'} is wearing Coal for the next {hours}."
    else:
        text = f"🪨 Done. Live, {name or 'they'} would wear Coal for {hours}. Test mode, so no role was given."
    return {"to": str(target.id), "name": name, "left": v["left"] - 1, "until": until, "test": not live, "text": text}


async def _announce_coal(client, giver_id: int, target, day: int) -> None:
    cid = int(getattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 0) or 0)
    if not cid or client is None:
        return
    ch = await adv._channel(client, cid)
    if ch is None:
        return
    guild = _guild(client)
    giver = guild.get_member(int(giver_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(giver, "display_name", "Someone"))
    try:
        await ch.send(f"🪨 **{name}** opened advent window {day} and gave <@{target.id}> a lump of coal. "
                      f"They're sooty for the next {_hours_words()}.", allowed_mentions=NO_PINGS)
    except discord.HTTPException:
        log.exception("advent: could not announce a lump of coal")


async def _dm_coal(client, giver_id: int, target, day: int) -> None:
    guild = _guild(client) if client is not None else None
    giver = guild.get_member(int(giver_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(giver, "display_name", "Someone"))
    try:
        await target.send(f"🪨 **{name}** opened window {day} of the advent calendar and gave you a lump of coal. "
                          f"You're wearing the Coal role colour for the next {_hours_words()}.",
                          allowed_mentions=NO_PINGS)
    except (discord.HTTPException, AttributeError):
        log.info("advent: couldn't DM a lump of coal to %s", getattr(target, "id", target))


# ---------------------------------------------------------------------------
# Expiries: the scheduler's sweep takes roles off again
# ---------------------------------------------------------------------------

async def _expire(client, e: dict) -> bool:
    """True when the expiry is done (or can never be done)."""
    guild = client.get_guild(int(e.get("guild_id") or config.GUILD_ID))
    if guild is None:
        return False
    if e.get("kind") == "role":
        role = guild.get_role(int(e["role_id"]))
        if role is None:
            return True
        member = guild.get_member(int(e["user_id"]))
        if member is None:
            try:
                member = await guild.fetch_member(int(e["user_id"]))
            except discord.NotFound:
                return True
        if role in member.roles:
            await member.remove_roles(role, reason="Advent calendar: the role colour's time is up")
            log.info("advent: festive role %s off %s", role.id, e["user_id"])
        return True
    return True


async def sweep_expiries(client, now: Optional[float] = None) -> int:
    """Run every due expiry in both modes' state. Returns how many finished."""
    done = 0
    for m in (adv.MODE_LIVE, adv.MODE_TEST):
        async with adv._open_lock:
            due = adv.due_expiries(adv.load_state(m), now or time.time())
        finished = []
        for e in due:
            try:
                ok = await _expire(client, e)
            except Exception:
                log.exception("advent: expiry failed: %s", e)
                ok = False
            if ok:
                finished.append(e)
        if finished:
            async with adv._open_lock:
                state = adv.load_state(m)
                state["expiries"] = [e for e in state.get("expiries", []) if e not in finished]
                adv.save_state(state, m)
            done += len(finished)
    return done
