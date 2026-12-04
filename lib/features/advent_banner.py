"""Advent banner door: everyone who opens a `banner` door gets their profile picture on the server banner for the
rest of that UK day, and the usual banner goes back up at midnight.

The banner is the server's own banner with the openers' faces on it, in round frames with a thin paper ring and a
soft shadow so they read on any picture. They go where the artwork has room (flag and sky, chosen by eye per banner
in ZONES_BY_HASH), first opener in the best spot, and get smaller as more people open the door.

An animated banner stays animated: one faces layer is drawn with Pillow and ffmpeg lays it on every frame and
re-quantises the GIF (palettegen/paletteuse), stepping down GIF_LADDER (fps, colours) until it's under
ADVENT_BANNER_MAX_BYTES (Discord refused 33MB, took 9.5MB). About a second per encode for the 800x450 Christmas
banner on 2 CPUs. If ffmpeg is missing, fails, or nothing fits, a still of the first frame goes up instead.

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
import math
import os
import time
from typing import Optional

import config
from lib.core.file_operations import atomic_write_json, load_json_file
from lib.features import advent as adv

log = logging.getLogger(__name__)

W, H = 1920, 1080                         # only when the server had no banner: 16:9, over Discord's 960x540 minimum
MAX_FACES = 1500                          # the openers considered; past what fits, the latest are shown
AVATAR_PX = 128

# Victory's navy and the advent page's paper (ukplace-activities src/advent/advent.css)
NAVY = (16, 32, 61)
PAPER = (243, 234, 216)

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
# Drawing: the server's own banner with the openers' faces on it
# ---------------------------------------------------------------------------

# Where faces may go, as (left, top, right, bottom) fractions of the banner, best first. Picked by eye for each
# banner so the faces sit on flag and sky, not on the artwork's people and landmarks or the server name's corner.
ZONES_BY_HASH = {
    # the r/UKPLACE banner (1080x607): piper left, Freddie, guards and Big Ben along the bottom and right,
    # the TARDIS and the London Eye up the middle
    "f3c8e1bd66496e61f9287e3e4ac4b4f0": [
        (0.220, 0.015, 0.440, 0.195),      # flag between the r/UKPLACE logo and the TARDIS
        (0.368, 0.330, 0.500, 0.630),      # the red cross, right of the pipes and above Freddie
        (0.555, 0.000, 0.865, 0.100),      # sky over the London Eye, short of the heart
        (0.000, 0.095, 0.205, 0.185),      # over the map, under the logo, above the piper's hat
        (0.600, 0.195, 0.800, 0.310),      # inside the wheel, under the swimmers' line
        (0.885, 0.110, 0.935, 0.300),      # the gap between the wheel and Big Ben, under the heart
    ],
    # the animated Christmas banner (800x450, 4 Dec 2026): the guard hugging the tree on the left, the moon, two
    # snowmen in the middle, Big Ben on the right, and a sleigh that flies across the top and down to the right
    "a_61313bcec6d92bfb6a8c5184985dd6f9": [
        # Discord's phone app crops this to about 2.6:1, showing only y 80..370 of 450 (Oggers' screenshot,
        # 4 Dec 2026), so every zone sits inside y 95..355 and short of the right edge
        (0.555, 0.215, 0.860, 0.530),      # the Eye and its swimmers, the middle of the banner
        (0.430, 0.310, 0.500, 0.560),      # the red cross between the tree's scarf and the Eye, under the moon
        (0.865, 0.360, 0.910, 0.580),      # the flag between the Eye and Big Ben
    ],
}
# any other banner: a strip along the top (past the server name's corner) and one along the bottom
DEFAULT_ZONES = [(0.24, 0.02, 0.98, 0.16), (0.02, 0.84, 0.98, 0.98), (0.02, 0.18, 0.12, 0.82), (0.88, 0.18, 0.98, 0.82)]
SIZES = (0.070, 0.062, 0.055, 0.048, 0.042, 0.037, 0.032, 0.028, 0.024, 0.021)  # face width, of banner


def zones_for(key: Optional[str]) -> list:
    return ZONES_BY_HASH.get(key or "", DEFAULT_ZONES)


def slots(w: int, h: int, zones: list, d: int) -> list[tuple[int, int]]:
    """Centres for faces of diameter d, hex-packed inside each zone, zone by zone (best zone first). Inside a zone
    the middle fills first, so a few faces sit together rather than strung along an edge."""
    gap = max(3, d // 8)
    step_x, step_y = d + gap, int((d + gap) * 0.87)
    out = []
    for (l, t, r, b) in zones:
        e = (d + 1) // 2
        x0, y0 = math.ceil(l * w) + e, math.ceil(t * h) + e
        x1, y1 = math.floor(r * w) - e, math.floor(b * h) - e
        if x1 < x0 or y1 < y0:
            continue
        zone = []
        cols = (x1 - x0) // step_x + 1
        # rows alternate half a step across (hex packing), the packing centred in the zone as a whole; a zone too
        # narrow for the half step gets a plain column instead, with full-height rows so faces never touch
        half, sy = step_x // 2, step_y
        if (cols - 1) * step_x + half > x1 - x0:
            half, sy = 0, step_x
        rows = (y1 - y0) // sy + 1
        if rows == 1:
            half = 0
        oy = y0 + ((y1 - y0) - (rows - 1) * sy) // 2
        ox = x0 + ((x1 - x0) - (cols - 1) * step_x - half) // 2
        for ri in range(rows):
            shift = half if ri % 2 else 0
            for ci in range(cols):
                zone.append((ox + shift + ci * step_x, oy + ri * sy))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        zone.sort(key=lambda p: ((p[0] - cx) ** 2 + (p[1] - cy) ** 2, p))
        out.extend(zone)
    return out


def layout(n: int, w: int, h: int, zones: list) -> tuple[int, list]:
    """(diameter, centres): the biggest faces that fit n, or the smallest size's slots when n won't fit."""
    for frac in SIZES:
        d = max(16, int(w * frac))
        s = slots(w, h, zones, d)
        if len(s) >= n:
            return d, s[:n]
    d = max(16, int(w * SIZES[-1]))
    return d, slots(w, h, zones, d)


def _round_face(face, d: int, ss: int = 4):
    """The avatar as a circle with a thin paper ring, antialiased by drawing at ss times the size."""
    from PIL import Image, ImageDraw
    big = d * ss
    ring = max(2, d // 18) * ss
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, big - 1, big - 1], fill=255)
    out.paste(Image.new("RGBA", (big, big), PAPER + (255,)), (0, 0), mask)
    inner = big - 2 * ring
    if face is not None:
        f = face.convert("RGB").resize((inner, inner), Image.LANCZOS)
    else:
        f = Image.new("RGB", (inner, inner), NAVY)
    m2 = Image.new("L", (inner, inner), 0)
    ImageDraw.Draw(m2).ellipse([0, 0, inner - 1, inner - 1], fill=255)
    out.paste(f, (ring, ring), m2)
    return out.resize((d, d), Image.LANCZOS)


def background(path: Optional[str]):
    """The banner to draw on: the saved original (an animated one's first frame), or plain navy when there was none."""
    from PIL import Image
    if path and os.path.exists(path):
        with Image.open(path) as im:
            im.seek(0)
            return im.convert("RGB")
    return Image.new("RGB", (W, H), NAVY)


def faces_layer(avatars: list, size: tuple, key: Optional[str] = None):
    """Just the faces (and their soft shadows) on a transparent layer the banner's size, first opener in the best
    spot. The same layer goes on every frame of an animated banner."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d, centres = layout(len(avatars), w, h, zones_for(key))
    if not centres:
        return layer
    shown = avatars[-len(centres):] if len(avatars) > len(centres) else avatars
    # one soft shadow under every face, so they lift off a busy picture
    shadow = Image.new("L", (w, h), 0)
    sd = ImageDraw.Draw(shadow)
    off = max(1, d // 24)
    for (cx, cy) in centres[:len(shown)]:
        r = d // 2
        sd.ellipse([cx - r + off, cy - r + off * 2, cx + r + off, cy + r + off * 2], fill=150)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, d // 14)))
    layer.putalpha(shadow)
    for face, (cx, cy) in zip(shown, centres):
        tile = _round_face(face, d)
        layer.alpha_composite(tile, (cx - d // 2, cy - d // 2))
    return layer


def render(avatars: list, base=None, key: Optional[str] = None):
    """A still banner with the faces on it. `base` is the original banner (PIL; an animated one's first frame)."""
    from PIL import Image
    img = (base if base is not None else Image.new("RGB", (W, H), NAVY)).convert("RGBA")
    img.alpha_composite(faces_layer(avatars, img.size, key))
    return img.convert("RGB")


def encode(img) -> bytes:
    """PNG, or a high-quality JPEG when the PNG is too big to upload comfortably."""
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    if buf.tell() <= max_bytes():
        return buf.getvalue()
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def max_bytes() -> int:
    """Discord turned down a 33MB banner and took a 9.5MB one: stay a little under that."""
    return int(getattr(config, "ADVENT_BANNER_MAX_BYTES", 9_400_000))


# What an animated banner is re-encoded at, best first, until it fits under max_bytes(): (fps, colours).
GIF_LADDER = ((17, 80), (17, 64), (14, 64), (12, 56), (10, 48))
GIF_TIMEOUT = 150                         # seconds per attempt; the VM has 2 CPUs


def is_animated(path: Optional[str]) -> bool:
    return bool(path) and path.lower().endswith(".gif")


async def encode_animated(original: str, layer_png: str, out: str, fps: int, colours: int) -> Optional[int]:
    """The original GIF with the faces layer on every frame, re-quantised by ffmpeg (palettegen/paletteuse).
    Returns the file's size, or None when ffmpeg failed or ran too long."""
    graph = (f"[0:v][1:v]overlay=0:0:format=auto,fps={fps},split[a][b];"
             f"[a]palettegen=max_colors={colours}:stats_mode=diff[p];"
             f"[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
    cmd = ["ffmpeg", "-v", "error", "-y", "-threads", "2", "-i", original, "-i", layer_png,
           "-filter_complex", graph, "-loop", "0", "-f", "gif", out]
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        log.warning("advent banner: no ffmpeg, so a still banner")
        return None
    try:
        _, err = await asyncio.wait_for(proc.communicate(), GIF_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        log.warning("advent banner: ffmpeg took over %ss at %sfps/%s colours", GIF_TIMEOUT, fps, colours)
        return None
    if proc.returncode != 0 or not os.path.exists(out):
        log.warning("advent banner: ffmpeg failed: %s", (err or b"").decode(errors="replace")[-400:])
        return None
    return os.path.getsize(out)


async def build(avatars: list, original: dict) -> tuple[bytes, str]:
    """The banner to upload and what it is ('gif' or 'png'). An animated original stays animated: the faces go on
    every frame, re-encoded down the GIF_LADDER until it fits. If that can't be done, a still of its first frame."""
    path, key = original.get("path"), original.get("hash")
    base = await asyncio.to_thread(background, path)
    if is_animated(path):
        layer = await asyncio.to_thread(faces_layer, avatars, base.size, key)
        work = os.path.join(_dir(), "work")
        os.makedirs(work, exist_ok=True)
        layer_png, out = os.path.join(work, "faces.png"), os.path.join(work, "banner.gif")
        await asyncio.to_thread(layer.save, layer_png)
        for fps, colours in GIF_LADDER:
            started = time.monotonic()
            size = await encode_animated(path, layer_png, out, fps, colours)
            log.info("advent banner: gif at %sfps/%s colours: %s bytes in %.1fs", fps, colours, size,
                     time.monotonic() - started)
            if size is None:
                break
            if size <= max_bytes():
                with open(out, "rb") as f:
                    return f.read(), "gif"
        log.warning("advent banner: no animated banner under %s bytes; putting up a still", max_bytes())
    img = await asyncio.to_thread(render, avatars, base, key)
    return await asyncio.to_thread(encode, img), "png"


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
    # size=4096 gets the native size (the CDN never upscales; with no size it sends a 128px thumbnail)
    url = f"https://cdn.discordapp.com/banners/{guild.id}/{key}.{ext}?size=4096"
    try:
        raw = await client.http.get_from_cdn(url)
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
            raw, fmt = await build(avatars, bs["original"])
        except Exception:
            log.exception("advent banner: could not draw it; trying again next tick")
            return None
        bs.update(applied=True, uploading=True)                  # saved first, so a crash mid-upload still restores
        save(bs)
        try:
            out = await guild.edit(banner=raw, reason=f"Advent calendar: window {active}, {len(ids)} faces ({fmt})")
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
