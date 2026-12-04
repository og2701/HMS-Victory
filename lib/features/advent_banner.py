"""Advent banner door: everyone who opens a `banner` door gets their profile picture on the server banner for the
rest of that UK day, and the usual banner goes back up at midnight.

The banner is drawn as a wall of advent windows over Victory's navy: each opener's face fills a window, the windows
nobody has filled yet stay shut (a lighter door with a brass knob), and a pixel snowdrift runs along the bottom. It
grows as people open the door.

How it runs (all from the scheduler, so a restart only delays it):
  tick()      every few minutes (advent.expiry_tick) and just after midnight (advent.midnight_tick). On a banner
              day it redraws and uploads the banner when there are new faces and the last upload is at least
              ADVENT_BANNER_EVERY_MINS old. When the banner day is over (or ADVENT_BANNER_ENABLED is switched off)
              it puts the original banner back.
  kick()      after an open, so the first faces don't wait for the next tick (same rate limit).

Before the first change the server's current banner is downloaded at full size and kept on disk
(ADVENT_DIR/banner/original_<hash>.<ext>), and that file is what goes back up. Our own state lives in
ADVENT_DIR/banner_live.json (separate from the calendar's state file). If someone changes the banner by hand while
ours is up, we stop touching it, and the restore leaves theirs alone.

Test mode never touches the real banner.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import logging
import os
import random
import time
from typing import Optional

import config
from lib.core.file_operations import atomic_write_json, load_json_file
from lib.features import advent as adv

log = logging.getLogger(__name__)

W, H = 1920, 1080                         # 16:9, twice Discord's 960x540 minimum
MIN_WINDOWS = 40                          # an early banner still reads as a calendar, mostly shut doors
MAX_FACES = 1500                          # past this, the latest openers (a 1920x1080 wall can't hold more)
AVATAR_PX = 128

# Victory's navy, the advent page's paper, postbox red and brass (ukplace-activities src/advent/advent.css)
NAVY = (16, 32, 61)
NAVY_DOOR = (27, 48, 88)
NAVY_DOOR_EDGE = (22, 40, 74)
PAPER = (243, 234, 216)
SNOW_SHADE = (207, 216, 230)
BRASS = (217, 180, 90)

_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Config and files
# ---------------------------------------------------------------------------

def enabled() -> bool:
    return bool(getattr(config, "ADVENT_BANNER_ENABLED", True))


def gap_secs() -> int:
    return max(60, int(float(getattr(config, "ADVENT_BANNER_EVERY_MINS", 5)) * 60))


def _dir() -> str:
    return os.path.join(adv._dir(), "banner")


def _state_path() -> str:
    return os.path.join(adv._dir(), "banner_live.json")


def load() -> dict:
    try:
        return load_json_file(_state_path()) or {}
    except (OSError, ValueError):
        log.exception("advent banner: could not read state")
        return {}


def save(bs: dict) -> None:
    atomic_write_json(_state_path(), bs, indent=1)


def day_end(day: int) -> int:
    """Epoch seconds when window `day`'s UK day ends (midnight UK going into the next day)."""
    start = adv.UK.localize(dt.datetime(adv.year(), 12, int(day)))
    return int((adv.UK.normalize(start + dt.timedelta(days=1))).timestamp())


# ---------------------------------------------------------------------------
# Who's on it
# ---------------------------------------------------------------------------

def faces(state: dict, day: int) -> list[int]:
    """Everyone who opened banner window `day` (not those who got UKPence instead), first opener first."""
    rows = []
    for uid, mine in state.get("opens", {}).items():
        if str(day) not in mine:
            continue
        r = adv.reward_of(state, int(uid), day)
        if r.get("kind") != "banner" or r.get("fallback"):
            continue
        rows.append((float(r.get("at") or 0), int(uid)))
    rows.sort()
    return [uid for _, uid in rows][-MAX_FACES:]


def status_for(user_id: int, day: int, now: Optional[float] = None, bs: Optional[dict] = None) -> str:
    """What the page says about this member's face: on (it's up), soon (waiting for the next redraw) or over."""
    bs = load() if bs is None else bs
    now = time.time() if now is None else now
    if now >= day_end(day) or (bs.get("day") == day and bs.get("restored")):
        return "over"
    if bs.get("day") == day and int(user_id) in {int(u) for u in bs.get("shown", [])}:
        return "on"
    return "soon"


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def layout(n: int, w: int = W, h: int = H, gap_ratio: float = 0.1) -> tuple[int, int, int, int]:
    """(cols, rows, cell, gap): the biggest square windows that fit at least max(n, MIN_WINDOWS) into w x h."""
    want = max(int(n), MIN_WINDOWS)
    lo, hi = 4, min(w, h)
    best = (1, 1, 4, 1)
    while lo <= hi:
        cell = (lo + hi) // 2
        gap = max(2, round(cell * gap_ratio))
        cols, rows = (w + gap) // (cell + gap), (h + gap) // (cell + gap)
        if cols * rows >= want:
            best, lo = (cols, rows, cell, gap), cell + 1
        else:
            hi = cell - 1
    return best


def render(avatars: list, day: int = 5):
    """The banner as a PIL image. `avatars` are PIL images (or None for one that wouldn't load), first opener first."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), NAVY)
    g = ImageDraw.Draw(img)
    rng = random.Random(f"advent-banner-{adv.year()}-{day}")
    px = 8                                                   # one "pixel" of the pixel-art bits

    # the snowdrift: a stepped pixel ridge along the bottom, in two shades
    drift_h = 96
    top = H - drift_h
    heights, y = [], 0.5
    for _ in range(W // px + 1):
        y = min(1.0, max(0.15, y + rng.uniform(-0.18, 0.18)))
        heights.append(y)
    for i, k in enumerate(heights):
        x = i * px
        ridge = top + int((1 - k) * (drift_h - 2 * px)) // px * px
        g.rectangle([x, ridge, x + px - 1, H], fill=PAPER)
        g.rectangle([x, ridge, x + px - 1, ridge + px - 1], fill=SNOW_SHADE if i % 3 else PAPER)

    # falling snow in the margins (drawn first, so the windows sit over it)
    for _ in range(260):
        sx, sy = rng.randrange(0, W // px) * px, rng.randrange(0, top // px) * px
        g.rectangle([sx, sy, sx + px // 2 - 1, sy + px // 2 - 1], fill=SNOW_SHADE)

    # the windows, inside a margin, above the drift
    margin = 40
    area_w, area_h = W - 2 * margin, top - margin - px * 2
    cols, rows, cell, gap = layout(len(avatars), area_w, area_h)
    grid_w, grid_h = cols * cell + (cols - 1) * gap, rows * cell + (rows - 1) * gap
    ox, oy = (W - grid_w) // 2, margin + (area_h - grid_h) // 2
    slots = list(range(cols * rows))
    random.Random(f"advent-banner-slots-{day}-{cols}x{rows}").shuffle(slots)   # filled in a scattered order
    filled = {slots[i]: a for i, a in enumerate(avatars[:len(slots)])}
    knob = max(2, cell // 14)
    edge = max(1, cell // 24)
    for s in range(cols * rows):
        r, c = divmod(s, cols)
        x, y = ox + c * (cell + gap), oy + r * (cell + gap)
        face = filled.get(s)
        if s in filled and face is not None:
            img.paste(face.convert("RGB").resize((cell, cell), Image.LANCZOS), (x, y))
        elif s in filled:
            g.rectangle([x, y, x + cell - 1, y + cell - 1], fill=SNOW_SHADE)
        else:
            g.rectangle([x, y, x + cell - 1, y + cell - 1], fill=NAVY_DOOR_EDGE)
            g.rectangle([x + edge, y + edge, x + cell - 1 - edge, y + cell - 1 - edge], fill=NAVY_DOOR)
            kx, ky = x + cell - edge - knob * 3, y + cell // 2 - knob // 2
            g.rectangle([kx, ky, kx + knob - 1, ky + knob - 1], fill=BRASS)
    return img


def encode(img) -> bytes:
    """PNG, or a high-quality JPEG when the PNG is too big to upload comfortably."""
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    if buf.tell() <= 7 * 1024 * 1024:
        return buf.getvalue()
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Talking to Discord
# ---------------------------------------------------------------------------

def _avatar_path(uid: int) -> str:
    return os.path.join(_dir(), "avatars", f"{int(uid)}.png")


async def _avatar(client, guild, uid: int):
    """A member's face as a PIL image, from the disk cache when we've fetched it already today."""
    from PIL import Image
    path = _avatar_path(uid)
    if not os.path.exists(path):
        user = guild.get_member(int(uid)) if guild else None
        if user is None:
            try:
                user = await client.fetch_user(int(uid))
            except Exception:
                return None
        try:
            raw = await user.display_avatar.replace(size=AVATAR_PX, format="png", static_format="png").read()
        except Exception:
            try:
                raw = await user.display_avatar.with_size(AVATAR_PX).read()
            except Exception:
                log.info("advent banner: no avatar for %s", uid)
                return None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
    try:
        with Image.open(path) as im:
            im.seek(0)
            return im.convert("RGB")
    except Exception:
        log.info("advent banner: unreadable avatar for %s", uid)
        return None


async def _avatars(client, guild, ids: list[int]) -> list:
    sem = asyncio.Semaphore(8)

    async def one(uid):
        async with sem:
            return await _avatar(client, guild, uid)

    return list(await asyncio.gather(*(one(u) for u in ids)))


def _banner_hash(guild) -> Optional[str]:
    b = getattr(guild, "banner", None)
    return getattr(b, "key", None) if b is not None else None


async def _fresh_guild(client):
    """The guild as Discord has it now (the banner hash in the cache can lag an edit)."""
    try:
        return await client.fetch_guild(int(config.GUILD_ID))
    except Exception:
        return client.get_guild(int(config.GUILD_ID))


async def save_original(client, guild) -> dict:
    """Download the banner that's up now at full size and keep it. Returns the record to store."""
    key = _banner_hash(guild)
    if key is None:
        return {"hash": None, "path": None, "saved_at": int(time.time())}
    ext = "gif" if key.startswith("a_") else "png"
    raw = None
    url = f"https://cdn.discordapp.com/banners/{guild.id}/{key}.{ext}"
    try:
        raw = await client.http.get_from_cdn(url)                 # no size: the full-size original
    except Exception:
        log.warning("advent banner: full-size download failed, trying 4096", exc_info=True)
    if not raw:
        raw = await guild.banner.with_size(4096).read()
    os.makedirs(_dir(), exist_ok=True)
    path = os.path.join(_dir(), f"original_{key}.{ext}")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, path)
    log.info("advent banner: saved the original banner %s (%s bytes) to %s", key, len(raw), path)
    return {"hash": key, "path": path, "bytes": len(raw), "saved_at": int(time.time())}


async def _restore(client, bs: dict) -> None:
    """Put the original banner back, unless someone has put up one of their own since ours."""
    guild = await _fresh_guild(client)
    if guild is None:
        return
    now_hash = _banner_hash(guild)
    orig = bs.get("original") or {}
    if not bs.get("uploading") and bs.get("set_hash") and now_hash != bs["set_hash"]:
        log.warning("advent banner: banner is %s, not ours (%s); leaving it", now_hash, bs.get("set_hash"))
        bs.update(restored=True, restored_at=int(time.time()), restore_note="left alone: changed by hand")
        save(bs)
        return
    if orig.get("path"):
        with open(orig["path"], "rb") as f:
            raw = f.read()
    else:
        raw = None                                               # there was no banner before
    await guild.edit(banner=raw, reason=f"Advent calendar: window {bs.get('day')} is over, usual banner back")
    bs.update(restored=True, restored_at=int(time.time()))
    save(bs)
    log.info("advent banner: original banner back up (%s)", orig.get("hash"))


def _active_day(now: float) -> Optional[int]:
    today = adv.calendar_day(dt.datetime.fromtimestamp(now, dt.timezone.utc), adv.year())
    if enabled() and 1 <= today <= adv.LAST_DAY and adv.door_kind(today) == "banner":
        return today
    return None


async def tick(client, now: Optional[float] = None) -> Optional[str]:
    """Redraw, upload or restore as due. Returns what it did ('set', 'restored') or None. Live mode only."""
    if adv.mode() != adv.MODE_LIVE or client is None:
        return None
    async with _lock:
        now = time.time() if now is None else now
        bs = load()
        active = _active_day(now)
        ours_up = bool(bs.get("applied")) and not bs.get("restored")
        if ours_up and (active is None or bs.get("day") != active or bs.get("stopped")):
            if bs.get("stopped"):
                return None
            try:
                await _restore(client, bs)
                return "restored"
            except Exception:
                log.exception("advent banner: restore failed; trying again next tick")
                return None
        if active is None:
            return None
        if bs.get("day") != active:
            bs = {"day": active}                                  # a new banner day: save that day's original
        if bs.get("stopped") or bs.get("restored"):
            return None
        state = adv.load_state(adv.MODE_LIVE)
        ids = faces(state, active)
        if not ids or ids == [int(u) for u in bs.get("shown", [])]:
            return None
        if now - float(bs.get("last_set") or 0) < gap_secs() - 20:
            return None
        guild = await _fresh_guild(client)
        if guild is None:
            return None
        if "BANNER" not in set(getattr(guild, "features", []) or []):
            log.warning("advent banner: the server can't have a banner; not changing it")
            return None
        now_hash = _banner_hash(guild)
        if bs.get("uploading"):              # the last upload's answer was lost: what's up now is ours
            bs.update(uploading=False, set_hash=now_hash)
        if bs.get("set_hash") and now_hash != bs["set_hash"]:
            log.warning("advent banner: banner changed by hand (%s); not touching it again today", now_hash)
            bs.update(stopped=True, stopped_at=int(now))
            save(bs)
            return None
        try:
            if "original" not in bs:
                bs["original"] = await save_original(client, guild)
                save(bs)
            avatars = await _avatars(client, client.get_guild(int(config.GUILD_ID)) or guild, ids)
            img = await asyncio.to_thread(render, avatars, active)
            raw = await asyncio.to_thread(encode, img)
        except Exception:
            log.exception("advent banner: could not draw it; trying again next tick")
            return None
        bs.update(applied=True, uploading=True)                  # saved first, so a crash mid-upload still restores
        save(bs)
        try:
            out = await guild.edit(banner=raw, reason=f"Advent calendar: window {active}, {len(ids)} faces")
        except Exception:
            log.exception("advent banner: upload failed; trying again next tick")
            return None
        set_hash = _banner_hash(out) if out is not None else None
        if set_hash is None:
            set_hash = _banner_hash(await _fresh_guild(client))
        bs.update(uploading=False, shown=ids, last_set=int(now), set_hash=set_hash)
        save(bs)
        log.info("advent banner: %s faces up for window %s", len(ids), active)
        return "set"


def kick(client) -> None:
    """Run a tick soon (after an open), so the first faces don't wait for the scheduler."""
    if client is None or adv.mode() != adv.MODE_LIVE:
        return
    bs = load()
    if time.time() - float(bs.get("last_set") or 0) < gap_secs() - 20:
        return
    try:
        asyncio.get_running_loop().create_task(tick(client))
    except RuntimeError:
        pass
