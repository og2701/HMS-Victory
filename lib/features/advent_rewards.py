"""What's behind an advent door besides UKPence (config.ADVENT_DOOR_REWARDS maps day -> kind).

  ukp        the usual 50-100 prize (paid in advent.open_door)
  holly_ivy  the Holly and Ivy role for ADVENT_HOLLY_IVY_DAYS. The expiry is kept in the state file and
             the scheduler's sweep (advent.expiry_tick) takes the role off again, so a restart never
             strands it. It always comes off before 18 Dec, when the holiday role colours start.
  gift       the rolled prize goes to a member the opener picks (not themself, not a bot). It's paid
             once, when they pick, and announced (no pings) in ADVENT_GIFT_ANNOUNCE_CHANNEL.

Test mode never changes anything: no role, no UKPence. It says what you'd have got.
Both the activity (lib/activities/advent_web.py) and the Discord button grid use these.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field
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


def _role_id() -> int:
    return int(getattr(config, "ADVENT_HOLLY_IVY_ROLE", 0) or 0)


def _guild(client):
    return client.get_guild(config.GUILD_ID) if client is not None else None


async def grant(client, user_id: int, day: int, kind: str, amount: int, already: bool) -> Grant:
    """Hand over (or in test mode describe) the door's reward."""
    if kind == "holly_ivy":
        return await _holly_ivy(client, user_id, day, already)
    if kind == "gift":
        return _gift(user_id, day, amount)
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
# Holly and Ivy
# ---------------------------------------------------------------------------

async def _holly_ivy(client, user_id: int, day: int, already: bool) -> Grant:
    days = int(getattr(config, "ADVENT_HOLLY_IVY_DAYS", 2))
    if adv.is_test():
        return Grant(f"You'd wear the Holly and Ivy role colour for {days} days. Test mode, so no role was given.",
                     data={"days": days})
    if already:
        r = adv.reward_of(adv.load_state(), user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        return Grant("This one gave you the Holly and Ivy role colour.", data={"until": r.get("until")})
    guild = _guild(client)
    role = guild.get_role(_role_id()) if guild else None
    member = guild.get_member(int(user_id)) if guild else None
    if role is None or member is None:
        log.warning("advent: Holly and Ivy role %s or member %s not found", _role_id(), user_id)
        return Grant("", ok=False)
    until = adv.holly_expiry(dt.datetime.now(dt.timezone.utc), adv.year())
    try:
        await member.add_roles(role, reason=f"Advent calendar: window {day}")
    except discord.HTTPException:
        log.exception("advent: could not add Holly and Ivy to %s", user_id)
        return Grant("", ok=False)
    ts = int(until.timestamp())
    async with adv._open_lock:
        state = adv.load_state()
        adv.add_expiry(state, "role", ts, user_id=int(user_id), role_id=role.id, guild_id=guild.id)
        adv.set_reward(state, user_id, day, until=ts)
        adv.save_state(state)
    log.info("advent: Holly and Ivy on %s until %s", user_id, ts)
    return Grant(f"You're wearing the Holly and Ivy role colour for {days} days.", data={"until": ts})


# ---------------------------------------------------------------------------
# Gift a door
# ---------------------------------------------------------------------------

def _gift(user_id: int, day: int, amount: int) -> Grant:
    r = adv.reward_of(adv.load_state(), user_id, day)
    if r.get("to"):
        return Grant(f"You gave this one's {amount:,} UKPence away.", data={"to": str(r["to"]), "amount": amount})
    return Grant(f"{amount:,} UKPence, but it isn't for you: pick a member and it's theirs.",
                 data={"to": None, "amount": amount})


class GiftError(Exception):
    pass


async def send_gift(client, giver_id: int, target, day: int) -> dict:
    """Give window `day`'s prize to `target` (a guild member). Pays once (live), records who got it and
    announces it without pinging. Raises GiftError with a message to show."""
    error = adv.gift_error(giver_id, target)
    if error:
        raise GiftError(error)
    async with adv._open_lock:
        state = adv.load_state()
        mine = adv.opened(state, giver_id)
        r = adv.reward_of(state, giver_id, day)
        if day not in mine or r.get("kind") != "gift":
            raise GiftError("That window hasn't got a gift in it.")
        if r.get("to"):
            raise GiftError("You've already given this one away.")
        amount = mine[day]
        if not adv.is_test():
            from lib.economy.economy_manager import add_bb
            try:
                paid = bool(add_bb(int(target.id), int(amount),
                                   reason=f"Advent calendar gift from {giver_id}: window {day}"))
            except Exception:
                log.exception("advent: gift payout failed")
                paid = False
            if not paid:
                raise GiftError("The bank couldn't cover that gift just now. Try again in a bit.")
        adv.set_reward(state, giver_id, day, to=int(target.id), to_name=getattr(target, "display_name", None))
        adv.save_state(state)
    log.info("advent[%s]: %s gave %s UKP to %s (window %s)", adv.mode(), giver_id, amount, target.id, day)
    if not adv.is_test():
        await _announce_gift(client, giver_id, target, day, amount)
        await _dm_gift(client, giver_id, target, day, amount)
    return {"to": str(target.id), "name": getattr(target, "display_name", None), "amount": amount,
            "test": adv.is_test()}


async def _announce_gift(client, giver_id: int, target, day: int, amount: int) -> None:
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
                      f"**{amount:,} UKPence**. Merry Christmas.", allowed_mentions=NO_PINGS)
    except discord.HTTPException:
        log.exception("advent: could not announce a gift")


async def _dm_gift(client, giver_id: int, target, day: int, amount: int) -> None:
    """Tell the person who got the gift, by DM. Closed DMs or a failure just get logged."""
    guild = _guild(client) if client is not None else None
    giver = guild.get_member(int(giver_id)) if guild else None
    name = discord.utils.escape_markdown(getattr(giver, "display_name", "Someone"))
    try:
        await target.send(f"🎁 **{name}** opened window {day} of the advent calendar and gave the prize to you: "
                          f"**{amount:,} UKPence**. It's already in your balance. Merry Christmas.",
                          allowed_mentions=NO_PINGS)
    except (discord.HTTPException, AttributeError):
        log.info("advent: couldn't DM gift to %s", getattr(target, "id", target))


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
            await member.remove_roles(role, reason="Advent calendar: Holly and Ivy is over")
            log.info("advent: Holly and Ivy off %s", e["user_id"])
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
