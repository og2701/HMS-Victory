"""One-off: give today's festive role holders (Tinsel, door 20) whose own colour role outranks it their own copy
just above it, the way new openers get one since the festive-overlay change. Run once, after that change is
deployed. Dry run by default; pass --apply to make the copies.

For each live, not-yet-due "role" expiry of a festive door role (config.ADVENT_FESTIVE_ROLES) that has no
overlay_id, it calls advent_rewards._expiry_overlay (the same code the door uses) and writes the copy's id onto that
expiry, so the bot's sweep deletes the copy when the role comes off. Frost and Coal are left alone.

The bot writes the same state file from another process, so each write reloads the file first and touches only
the matching expiry, then the script checks again a few seconds later. Every copy it made is listed in
data/json/advent_overlay_backfill.json; if a check says an id went missing, run with --undo to delete those copies.

    run.sh - < scripts/backfill_festive_overlays.py             dry run
    run.sh - --apply < scripts/backfill_festive_overlays.py     make the copies
    run.sh - --undo < scripts/backfill_festive_overlays.py      delete the copies this script made
"""
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.getcwd())

import discord
from dotenv import load_dotenv

load_dotenv()

import config
from lib.features import advent as adv
from lib.features import advent_rewards as ar

APPLY = "--apply" in sys.argv
UNDO = "--undo" in sys.argv
LOG = os.path.join("data", "json", "advent_overlay_backfill.json")


def _festive_ids() -> set:
    return {int(v) for v in (getattr(config, "ADVENT_FESTIVE_ROLES", {}) or {}).values() if v}


def _same(e: dict, uid: int, rid: int, at: float) -> bool:
    return (e.get("kind") == "role" and int(e.get("user_id", 0)) == uid and int(e.get("role_id", 0)) == rid
            and float(e.get("at", 0)) == at)


def _log_made(entry: dict) -> None:
    made = []
    if os.path.exists(LOG):
        with open(LOG) as f:
            made = json.load(f)
    made.append(entry)
    with open(LOG, "w") as f:
        json.dump(made, f, indent=1)


async def backfill(client) -> None:
    guild = client.get_guild(config.GUILD_ID)
    if guild is None:
        print("guild not found")
        return
    now = time.time()
    festive = _festive_ids()
    todo = [e for e in adv.load_state(adv.MODE_LIVE).get("expiries") or []
            if e.get("kind") == "role" and int(e.get("role_id", 0)) in festive
            and not e.get("overlay_id") and float(e.get("at", 0)) > now]
    print(f"{len(todo)} festive role holder(s) without a copy; {'applying' if APPLY else 'dry run'}")
    made = []
    for e in todo:
        uid, rid, at = int(e["user_id"]), int(e["role_id"]), float(e["at"])
        role = guild.get_role(rid)
        member = guild.get_member(uid)
        if role is None or member is None:
            print(f"  {uid}: role or member gone, skipped")
            continue
        if role not in member.roles:
            print(f"  {uid}: not wearing {role.name}, skipped")
            continue
        top = ar._colour_top(member, ar._owned_overlays(adv.load_state(adv.MODE_LIVE)) | {rid})
        me_top = guild.me.top_role.position
        if top is None or top.position < role.position:
            print(f"  {uid} ({member.display_name}): colour is below {role.name}, no copy needed")
            continue
        if top.position + 1 >= me_top:
            print(f"  {uid} ({member.display_name}): colour role {top.name} is above the bot, can't outrank it")
            continue
        if not APPLY:
            print(f"  {uid} ({member.display_name}): would get a {role.name} copy above {top.name}")
            continue
        extra = await ar._expiry_overlay(guild, member, role)
        if not extra:
            print(f"  {uid} ({member.display_name}): copy not made (see the log)")
            continue
        async with adv._open_lock:
            state = adv.load_state(adv.MODE_LIVE)
            hit = False
            for x in state.get("expiries") or []:
                if _same(x, uid, rid, at):
                    x.update(extra)
                    hit = True
            adv.save_state(state, adv.MODE_LIVE)
        _log_made({"user_id": uid, "role_id": rid, "overlay_id": extra["overlay_id"], "at": at})
        made.append((uid, rid, at, extra["overlay_id"]))
        print(f"  {uid} ({member.display_name}): copy {extra['overlay_id']} above {top.name}"
              + ("" if hit else " BUT its expiry was gone; run --undo"))
    if made:
        await asyncio.sleep(5)
        state = adv.load_state(adv.MODE_LIVE)
        lost = [m for m in made if not any(_same(x, m[0], m[1], m[2]) and int(x.get("overlay_id") or 0) == m[3]
                                           for x in state.get("expiries") or [])]
        print(f"made {len(made)}; {len(lost)} not on the state file after the check"
              + (" (the bot wrote over it: run --undo, then again with --apply)" if lost else ""))


async def undo(client) -> None:
    guild = client.get_guild(config.GUILD_ID)
    if guild is None or not os.path.exists(LOG):
        print("nothing to undo")
        return
    with open(LOG) as f:
        made = json.load(f)
    ids = {int(m["overlay_id"]) for m in made}
    for rid in sorted(ids):
        ok = await ar.overlay_off(guild, rid, "Advent calendar: festive overlay backfill undone")
        print(f"  copy {rid}: {'deleted' if ok else 'could not delete'}")
    async with adv._open_lock:
        state = adv.load_state(adv.MODE_LIVE)
        for x in state.get("expiries") or []:
            if int(x.get("overlay_id") or 0) in ids:
                x.pop("overlay_id", None)
        adv.save_state(state, adv.MODE_LIVE)
    os.rename(LOG, LOG + f".undone-{int(time.time())}")


def main() -> None:
    intents = discord.Intents.default()
    intents.members = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready():
        try:
            await (undo(client) if UNDO else backfill(client))
        finally:
            await client.close()

    client.run(os.getenv("DISCORD_TOKEN"), log_handler=None)


if __name__ == "__main__":
    main()
