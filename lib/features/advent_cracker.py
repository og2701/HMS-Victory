"""Advent door "cracker": a Christmas cracker the opener pulls with another member (Owen, 17 Dec 2026; door 22).

  - Opening the door hands over one cracker; pull() pulls it. The opener picks who to pull with: any member, not a
    bot, not themself. The pick can wait (like a gift), but the same two people never pull together twice on one
    door's day, whichever of them opened it.
  - A coin flip decides who gets the big end. The winner gets the usual UKP roll (advent.draw_prize, the same as a
    plain "ukp" door), paid then; the loser gets the joke from inside, one of JOKES.
  - The joke: never one either of them has already had out of a cracker, and the least-told one that day where
    there's a choice, so the same groaner doesn't go round the server all day.
  - The door shows the cracker snapping, then who got what (the joke too). The other member gets a DM with their
    half: the UKPence, or the joke. Nothing is posted anywhere and nobody's pinged. Shut DMs just get logged: the
    pull still stands.
  - Test mode pays nobody and DMs nobody: it says what would have happened.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Optional

import discord

import config
from lib.features import advent as adv

log = logging.getLogger(__name__)

NO_PINGS = discord.AllowedMentions.none()
KIND = "cracker"

# The joke inside: (setup, punchline). Classic cracker groaners, family friendly. Appending is safe; records keep the
# index, so don't reorder or remove one once a cracker's been pulled.
JOKES: tuple[tuple[str, str], ...] = (
    ("What do snowmen have for breakfast?", "Snowflakes."),
    ("What do you call a rude reindeer?", "Rude-olph."),
    ("Why did the turkey join the band?", "Because it had the drumsticks."),
    ("What's the most popular wine at Christmas?", "\"I don't like sprouts!\""),
    ("Who hides in the bakery at Christmas?", "A mince spy."),
    ("What do you get if you cross a snowman with a vampire?", "Frostbite."),
    ("Why are Christmas trees so bad at knitting?", "They keep dropping their needles."),
    ("How does a sheep say Merry Christmas?", "Fleece Navidad."),
    ("What do elves learn at school?", "The elf-abet."),
    ("What's every parent's favourite carol?", "Silent Night."),
    ("Why did Santa's helper go to the doctor?", "Low elf esteem."),
    ("What do you call a cat on the beach at Christmas?", "Sandy Claws."),
    ("What did Adam say on 24 December?", "It's Christmas, Eve."),
    ("Why was the snowman rummaging through the carrots?", "He was picking his nose."),
    ("What's green, covered in tinsel and goes ribbit?", "Mistle-toad."),
    ("What do you call a reindeer with no eyes?", "No idea."),
    ("What do you call a reindeer with no eyes and no legs?", "Still no idea."),
    ("How do snowmen get around?", "On an icicle."),
    ("What did one snowman say to the other?", "Can you smell carrots?"),
    ("What kind of motorbike does Santa ride?", "A Holly Davidson."),
    ("Where does Santa keep his money?", "In a snow bank."),
    ("Why does Santa have three gardens?", "So he can hoe, hoe, hoe."),
    ("What did the stamp say to the Christmas card?", "Stick with me and we'll go places."),
    ("What's red, white and goes up and down?", "Santa in a lift."),
    ("Who brings presents to baby sharks?", "Santa Jaws."),
    ("What do angry mice send at Christmas?", "Cross-mouse cards."),
    ("What's the best present you can get?", "A broken drum. You can't beat it."),
    ("Why did the Christmas tree go to the barber?", "It needed a trim."),
    ("What do you call a snowman in July?", "A puddle."),
    ("What does Santa get if he's stuck in a chimney?", "Claus-trophobia."),
    ("What do you get if you eat the Christmas decorations?", "Tinsel-itis."),
    ("What do reindeer hang on their Christmas trees?", "Horn-aments."),
    ("What's a dog's favourite carol?", "Bark the Herald Angels Sing."),
    ("What did the gingerbread man put on his bed?", "A cookie sheet."),
    ("Why didn't the skeleton go to the Christmas party?", "He had no body to go with."),
    ("What do you call someone who doesn't believe in Father Christmas?", "A rebel without a Claus."),
    ("What do you call an elf who sings?", "A wrapper."),
    ("How do you know Santa's good at karate?", "He's got a black belt."),
    ("What do you call a penguin in the desert?", "Lost."),
    ("Why is it so cold at Christmas?", "Because it's in Decem-brrr."),
    ("What did the bauble say to the Christmas tree?", "Stop hanging around."),
    ("Why did the elf push his bed into the fireplace?", "He wanted to sleep like a log."),
)


def joke_text(i: int) -> str:
    setup, punch = JOKES[int(i) % len(JOKES)]
    return f"{setup} {punch}"


# ---------------------------------------------------------------------------
# Pure rules (tested in tests/test_advent.py)
# ---------------------------------------------------------------------------

def coin_flip(rng) -> bool:
    """True when the opener gets the big end."""
    return rng.random() < 0.5


def _pulls(state: dict) -> list[tuple[int, int, int, dict]]:
    """Every cracker pulled so far: (day, opener, partner, its record)."""
    out = []
    for uid, days in (state.get("rewards") or {}).items():
        for d, r in (days or {}).items():
            p = (r or {}).get("pulled") if (r or {}).get("kind") == KIND else None
            if p:
                out.append((int(d), int(uid), int(p["with"]), p))
    return out


def pulled_together(state: dict, day: int, a: int, b: int) -> bool:
    """Whether a and b have already pulled a cracker together on window `day`, whoever opened it."""
    pair = {int(a), int(b)}
    return any(d == int(day) and {o, w} == pair for d, o, w, _ in _pulls(state))


def jokes_seen(state: dict, user_id: int) -> set[int]:
    """Every joke that's come out of a cracker `user_id` pulled, from either end."""
    uid = int(user_id)
    return {int(p["joke"]) for _, o, w, p in _pulls(state) if uid in (o, w) and p.get("joke") is not None}


def jokes_told(state: dict, day: int) -> dict[int, int]:
    """How many times each joke's come out of a cracker on window `day`."""
    told: dict[int, int] = {}
    for d, _, _, p in _pulls(state):
        if d == int(day) and p.get("joke") is not None:
            told[int(p["joke"])] = told.get(int(p["joke"]), 0) + 1
    return told


def pick_joke(seen: set, told: dict, rng, n: Optional[int] = None) -> int:
    """A joke neither of them has had (all of them once they've had the lot), the least told today among those."""
    n = len(JOKES) if n is None else int(n)
    fresh = [i for i in range(n) if i not in seen] or list(range(n))
    low = min(told.get(i, 0) for i in fresh)
    return rng.choice([i for i in fresh if told.get(i, 0) == low])


def target_error(opener_id: int, target) -> Optional[str]:
    if target is None:
        return "Pick someone first."
    if int(target.id) == int(opener_id):
        return "It takes two to pull a cracker. Pick someone else."
    if getattr(target, "bot", False):
        return "Bots haven't got the grip for it. Pick a person."
    if getattr(target, "guild", None) is None and not hasattr(target, "joined_at"):
        return "They need to be in the server."
    return None


# ---------------------------------------------------------------------------
# The door and the pull
# ---------------------------------------------------------------------------

def cracker_view(r: dict) -> dict:
    """A cracker door's record as the page shows it: who it was pulled with, who won, the UKPence and the joke."""
    p = r.get("pulled") or None
    v = {"crackerPulled": bool(p), "left": 0 if p else 1}
    if p:
        setup, punch = JOKES[int(p["joke"]) % len(JOKES)]
        v.update(crackerWith=str(p["with"]), crackerWithName=p.get("name"), crackerWon=bool(p.get("won")),
                 crackerAmount=int(p.get("amount") or 0), crackerJoke=[setup, punch], crackerAt=int(p.get("at") or 0))
    return v


def door_text(v: dict) -> str:
    if not v["crackerPulled"]:
        return ("A Christmas cracker. Pick someone to pull it with: a coin flip decides who gets the big end. The "
                "winner gets UKPence, the loser gets the joke, and they get a DM with their half."
                + (" Test mode, so nobody gets paid or DMed." if adv.is_test() else ""))
    name = discord.utils.escape_markdown(v.get("crackerWithName") or "them")
    setup, punch = v["crackerJoke"]
    joke = f"\"{setup} {punch}\""
    amount = f"{v['crackerAmount']:,} UKPence"
    if v["crackerWon"]:
        return f"💥 You pulled a cracker with {name} and got the big end: **{amount}**. {name} got the joke: {joke}"
    return f"💥 You pulled a cracker with {name} and they got the big end: **{amount}**. You got the joke: {joke}"


async def grant(client, user_id: int, day: int):
    """Opening the door hands over the cracker; pull() pulls it."""
    from lib.features.advent_rewards import Grant
    async with adv._open_lock:
        state = adv.load_state()
        r = adv.reward_of(state, user_id, day)
        if r.get("fallback"):
            return Grant(f"This one gave you {int(r['fallback']):,} UKPence.")
        if "pulled" not in r:
            r = adv.set_reward(state, user_id, day, pulled=None)
            adv.save_state(state)
    v = cracker_view(r)
    return Grant(door_text(v), data=v)


class CrackerError(Exception):
    pass


def _name(client, uid: int) -> str:
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    m = guild.get_member(int(uid)) if guild else None
    return discord.utils.escape_markdown(getattr(m, "display_name", None) or "Someone")


def dm_text(opener_name: str, day: int, won: bool, amount: int, joke: int) -> str:
    """The partner's half, from their side: `won` is whether they got the big end."""
    setup, punch = JOKES[int(joke) % len(JOKES)]
    head = f"🎄 **{opener_name}** pulled a Christmas cracker with you on window {day} of the advent calendar"
    if won:
        return (f"{head}, and you got the big end: **{amount:,} UKPence**, already in your balance. They got the joke. "
                "Merry Christmas.")
    return f"{head}, and they got the big end. You got the joke:\n> {setup}\n> ||{punch}||\n-# Merry Christmas."


async def pull(client, opener_id: int, target, day: int, rng=None, now: Optional[float] = None) -> dict:
    """Pull window `day`'s cracker between `opener_id` and `target` (a guild member): the coin flip, the winner's
    UKPence (live), the loser's joke, the record, and a DM to the target with their half. Raises CrackerError with
    a message to show; nothing is spent unless it went through.

    Returns the door's view plus {to, name, test, text}."""
    error = target_error(opener_id, target)
    if error:
        raise CrackerError(error)
    rng = rng or random.SystemRandom()
    now = time.time() if now is None else now
    live = not adv.is_test()
    tid = int(target.id)
    async with adv._open_lock:                       # check, pay and record with no await between
        state = adv.load_state()
        r = adv.reward_of(state, opener_id, day)
        if day not in adv.opened(state, opener_id) or r.get("kind") != KIND or r.get("fallback"):
            raise CrackerError("That window hasn't got a cracker in it.")
        if r.get("pulled"):
            raise CrackerError("You've already pulled your cracker.")
        if pulled_together(state, day, opener_id, tid):
            raise CrackerError(f"You've already pulled a cracker with {getattr(target, 'display_name', 'them')} "
                               "today. Pick someone else.")
        won = coin_flip(rng)
        amount = adv.draw_prize(rng)
        joke = pick_joke(jokes_seen(state, opener_id) | jokes_seen(state, tid), jokes_told(state, day), rng)
        winner = int(opener_id) if won else tid
        if live:
            from lib.economy.economy_manager import add_bb
            try:
                paid = bool(add_bb(winner, int(amount), reason=f"Advent calendar: cracker, window {day}"))
            except Exception:
                log.exception("advent: cracker payout failed")
                paid = False
            if not paid:
                raise CrackerError("The bank couldn't cover the cracker just now. It's still yours; try again in a bit.")
        rec = {"with": tid, "name": getattr(target, "display_name", None), "won": won, "amount": int(amount),
               "joke": int(joke), "at": int(now)}
        r = adv.set_reward(state, opener_id, day, pulled=rec)
        if won:
            state.setdefault("opens", {}).setdefault(str(opener_id), {})[str(day)] = int(amount)
        adv.save_state(state)
    log.info("advent[%s]: %s pulled a cracker with %s (window %s): %s won %s UKP, joke %s", adv.mode(), opener_id,
             tid, day, winner, amount, joke)
    v = cracker_view(r)
    name = getattr(target, "display_name", None)
    if live:
        try:
            await target.send(dm_text(_name(client, opener_id), day, not won, amount, joke), allowed_mentions=NO_PINGS)
        except (discord.HTTPException, AttributeError):
            log.info("advent: couldn't DM a cracker to %s", tid)
    text = door_text(v)
    if not live:
        text += " Test mode, so nobody was paid or DMed."
    return dict(v, to=str(tid), name=name, test=not live, text=text)
