"""Vic's server avatar shows which Vic is on: green with "T1", blue with "T2", red with "T3".

Owen, 18 Dec 2026: "when t1, t2 or t3 vic is activated can its profile pic switch to green tint (t1) with T1
lettering in the centre, blue tint t2, red tint t3, lettering for all".

All three Vics post as the same account, so this process picks the picture for all of them. It sets the bot's
per-server avatar (PATCH /guilds/{id}/members/@me), which leaves the global avatar alone; clearing it (avatar=None)
shows the normal global avatar again. The tinted pictures are made from the global avatar, frame by frame when it
is animated, with the tier's label on a plate in the middle, and cached in data/vic_avatar/ by the avatar's hash.

What counts as "on", in this order when more than one is (the first wins):
  T3  the hand-run watcher has a watch running in one of VIC_TIER_AVATAR_T3_CHANNELS (#general), the "come on in
      general" ask. Its standing #vic-root / #bot-workshop cover and the all-day advent-thread watch don't count
      (Owen, 18 Dec 2026). watcher_channels.active_watches already ignores expired watches and a stale heartbeat.
  T1  the persona bot is on in that server (persona_control.persona_live: running, a channel not "off").
  T2  Vic's own responder (a tag, or live chat) answered someone in the last VIC_TIER_AVATAR_T2_HOLD_SECS. T2 is
      always on, so it's blue only while it's being spoken to (Owen, 19 Dec 2026), not for live chat merely being on.
Nothing on: the normal avatar.

Discord limits how fast an avatar can change, so a change waits at least VIC_TIER_AVATAR_MIN_GAP_SECS after the
last one (a quick flip and back never uploads), and a refusal backs off for retry_after or ten minutes. The tier
that's showing is kept in data/json/vic_avatar.json, so a restart doesn't upload it again.
"""

import asyncio
import hashlib
import io
import logging
import os
import time
from typing import Dict, Optional, Tuple

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageSequence

import config
from lib.core.file_operations import atomic_write_json, load_json_file

logger = logging.getLogger(__name__)

ENABLED = getattr(config, "VIC_TIER_AVATAR_ENABLED", True)
T2_HOLD_SECS = float(getattr(config, "VIC_TIER_AVATAR_T2_HOLD_SECS", 180))
MIN_GAP_SECS = float(getattr(config, "VIC_TIER_AVATAR_MIN_GAP_SECS", 60))
T3_CHANNELS = {int(c) for c in getattr(config, "VIC_TIER_AVATAR_T3_CHANNELS", ())}
POLL_SECS = 15.0
BACKOFF_SECS = 600.0
MAX_UPLOAD_BYTES = 9_500_000  # Discord turns avatars past about 10 MB away

CACHE_DIR = os.path.join(config.DATA_DIR, "vic_avatar")
STATE_FILE = os.path.join(config.JSON_DATA_DIR, "vic_avatar.json")
FONT_PATH = os.path.join(config.DATA_DIR, "fonts", "PressStart2P.ttf")

# tier: (label, mid tone, shadow/plate tone, highlight tone)
TIERS: Dict[str, Tuple[str, tuple, tuple, tuple]] = {
    "t1": ("T1", (40, 200, 70), (4, 40, 12), (200, 255, 210)),
    "t2": ("T2", (40, 120, 255), (4, 16, 60), (205, 225, 255)),
    "t3": ("T3", (235, 40, 40), (60, 4, 4), (255, 210, 210)),
}
TINT_STRENGTH = 0.7

_t2_last: float = 0.0
_wake = asyncio.Event()
_task: Optional[asyncio.Task] = None


# ---------------------------------------------------------------- pictures

def label_layer(tier: str, size: int) -> Image.Image:
    """The tier's label in the pixel font on a solid plate, centred, on a clear square of ``size``."""
    text, mid, dark, light = TIERS[tier]
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fs = max(8, int(size * 0.30) // 8 * 8)  # Press Start 2P is drawn on an 8 px grid: keep it crisp
    font = ImageFont.truetype(FONT_PATH, fs)
    d = ImageDraw.Draw(layer)
    bb = d.textbbox((0, 0), text, font=font)
    x = (size - (bb[2] - bb[0])) // 2 - bb[0]
    y = (size - (bb[3] - bb[1])) // 2 - bb[1]
    pad, shadow = fs // 3, max(2, fs // 8)
    d.rectangle((x + bb[0] - pad, y + bb[1] - pad, x + bb[2] + pad, y + bb[3] + pad),
                fill=dark + (255,), outline=light + (255,), width=max(2, fs // 16))
    d.text((x + shadow, y + shadow), text, font=font, fill=mid + (255,))
    d.text((x, y), text, font=font, fill=(255, 255, 255, 255))
    return layer


def _tint(frame: Image.Image, tier: str) -> Image.Image:
    _, mid, dark, light = TIERS[tier]
    rgb = frame.convert("RGB")
    toned = ImageOps.colorize(ImageOps.grayscale(rgb), black=dark, white=light, mid=mid)
    return Image.blend(rgb, toned, TINT_STRENGTH).convert("RGBA")


def render(base: bytes, tier: str, animated: bool = True) -> Tuple[bytes, str]:
    """The tinted, labelled avatar as (bytes, "gif" or "png"). Animated bases stay animated unless asked not to."""
    src = Image.open(io.BytesIO(base))
    size = min(src.size)
    label = label_layer(tier, size)

    def one(frame: Image.Image) -> Image.Image:
        frame = ImageOps.fit(frame.convert("RGBA"), (size, size))
        out = _tint(frame, tier)
        out.alpha_composite(label)
        return out

    if animated and getattr(src, "is_animated", False):
        frames, durations = [], []
        for frame in ImageSequence.Iterator(src):
            frames.append(one(frame).convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT))
            durations.append(frame.info.get("duration", src.info.get("duration", 100)))
        buf = io.BytesIO()
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durations,
                       loop=0, disposal=1)
        return buf.getvalue(), "gif"
    src.seek(0)
    buf = io.BytesIO()
    one(src).save(buf, "PNG")
    return buf.getvalue(), "png"


def _cache_path(key: str, tier: str, ext: str) -> str:
    return os.path.join(CACHE_DIR, f"{key}_{tier}.{ext}")


async def _base_avatar(client: discord.Client) -> Tuple[bytes, str]:
    """The global avatar's bytes (the animated GIF when it is one) and a cache key for it."""
    asset = client.user.avatar or client.user.default_avatar
    if asset.is_animated():
        asset = asset.with_format("gif")
    else:
        asset = asset.with_format("png")
    data = await asset.with_size(512).read()
    return data, asset.key or hashlib.sha1(data).hexdigest()[:16]


async def tier_picture(client: discord.Client, tier: str) -> bytes:
    """The picture for ``tier``, from the cache or made now (off the loop: an animated one takes a while)."""
    base, key = await _base_avatar(client)
    for ext in ("gif", "png"):
        path = _cache_path(key, tier, ext)
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read()
    data, ext = await asyncio.to_thread(render, base, tier)
    if len(data) > MAX_UPLOAD_BYTES:
        logger.info("vic avatar: animated %s came to %d bytes, using a still", tier, len(data))
        data, ext = await asyncio.to_thread(render, base, tier, False)
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(_cache_path(key, tier, ext), "wb") as f:
        f.write(data)
    return data


# ---------------------------------------------------------------- which Vic is on

def note_t2_reply() -> None:
    """Vic's own responder (T2) is answering someone now."""
    global _t2_last
    _t2_last = time.time()
    _wake.set()


def nudge() -> None:
    """Something that changes which Vic is on just happened: look again now rather than at the next poll."""
    _wake.set()


def _watch_guilds(client: discord.Client) -> set:
    from lib.features.watcher_channels import active_watches
    out = set()
    for w in active_watches():
        try:
            cid = int(w.get("channel_id"))
        except (TypeError, ValueError):
            continue
        if cid not in T3_CHANNELS:
            continue
        channel = client.get_channel(cid)
        guild = getattr(channel, "guild", None)
        if guild is not None:
            out.add(guild.id)
    return out


def desired_tier(client: discord.Client, guild_id: int, now: Optional[float] = None) -> Optional[str]:
    now = time.time() if now is None else now
    if guild_id in _watch_guilds(client):
        return "t3"
    from lib.features.persona_control import persona_live
    if persona_live(guild_id):
        return "t1"
    if now - _t2_last < T2_HOLD_SECS:
        return "t2"
    return None


# ---------------------------------------------------------------- applying it

def _load_state() -> dict:
    try:
        data = load_json_file(STATE_FILE)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


async def apply(client: discord.Client, guild: discord.Guild, tier: Optional[str]) -> None:
    """Show ``tier``'s picture in ``guild`` (None: back to the normal avatar). Raises discord.HTTPException."""
    avatar = await tier_picture(client, tier) if tier else None
    await guild.me.edit(avatar=avatar, reason=f"Vic tier avatar: {tier or 'normal'}")


async def run(client: discord.Client) -> None:
    await client.wait_until_ready()
    state = _load_state()
    guilds = state.setdefault("guilds", {})
    not_before: Dict[str, float] = {}
    while not client.is_closed():
        try:
            _wake.clear()
            now = time.time()
            for guild in [client.get_guild(int(config.GUILD_ID))]:
                if guild is None or guild.me is None:
                    continue
                gid = str(guild.id)
                shown = guilds.get(gid, {})
                want = desired_tier(client, guild.id, now)
                if want == shown.get("tier"):
                    continue
                if now < max(not_before.get(gid, 0.0), float(shown.get("at", 0)) + MIN_GAP_SECS):
                    continue
                try:
                    await apply(client, guild, want)
                except discord.HTTPException as e:
                    wait = float(getattr(e, "retry_after", 0) or 0) or BACKOFF_SECS
                    not_before[gid] = time.time() + wait
                    logger.warning("vic avatar: couldn't switch to %s (%s %s); trying again in %.0fs",
                                   want or "normal", e.status, e.text, wait)
                    continue
                guilds[gid] = {"tier": want, "at": time.time()}
                atomic_write_json(STATE_FILE, state)
                logger.info("vic avatar: now %s in %s", want or "normal", guild.name)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("vic avatar: loop error")
        try:
            await asyncio.wait_for(_wake.wait(), timeout=POLL_SECS)
        except asyncio.TimeoutError:
            pass


def start(client: discord.Client) -> None:
    global _task
    if not ENABLED or (_task and not _task.done()):
        return
    _task = asyncio.create_task(run(client))
