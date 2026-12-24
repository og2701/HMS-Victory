"""Advent calendar: 25 windows, 1 to 25 December, one opening each UK day.

A member opens today's window once, in the UK Place Activities app (/advent, lib/activities/
advent_web.py, a 3D calendar), and gets what's behind it: a random 50 to 100 UKPence prize, small
amounts far likelier than big ones, or the day's reward from config.ADVENT_DOOR_REWARDS (the Holly
and Ivy role colour for a couple of days, a gift of UKPence or Shutcoins to give another member, a Vic pass, a face on the server
banner for the day, a choice of Shutcoins or UKPence, their most-reacted message of the year framed in a
gallery, Santa's naughty or nice list, or a seat at Christmas dinner; lib/features/advent_rewards.py). Everything is decided here, on the server; the page only draws it. A window can
only be opened on its own day: earlier days stay shut and later ones stay locked. Opening every
window from config.ADVENT_FIRST_DAY to the 25th earns the Christmas badge (or, with
ADVENT_BADGE_RULE = "christmas", just opening the 25th does). Only ADVENT_ALLOWED_USERS get in
while it's being tried out.

Test mode (config.ADVENT_MODE = "test") pays nothing, gives no role and awards no badge; the reveal
says what would have happened. Operators can move the calendar's day (hidden controls in the
activity), so all 25 windows can be tried on 1 December. Its opens are kept in a separate file, so
they never count live.

PR #54's Components V2 button grid (with a nightly AI picture per window) is still here behind
config.ADVENT_POST_GRID, off by default.

State lives in config.ADVENT_DIR on the VM: state_<mode>.json (message ids, the test day, who
opened which window for how much, rewards, role expiries) and days/day_NN.png + day_NN.json.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import json
import logging
import os
import random
import re
import time
from typing import Optional

import discord
import pytz

import config
from lib.core.file_operations import atomic_write_json, load_json_file

log = logging.getLogger(__name__)

UK = pytz.timezone("Europe/London")
LAST_DAY = 25
ACCENT = 0xC0392B
NO_PINGS = discord.AllowedMentions.none()
MODE_TEST, MODE_LIVE = "test", "live"

# The prize table: (low, high, weight). A tier is picked by weight, then an amount uniformly
# inside it. Oggers, 1 Dec 2026: "put it between 50-100" (the bank is skint), so one flat tier,
# mean 75.
PRIZE_TIERS = (
    (50, 100, 1.0),
)

# The grid's order: real advent calendars scatter their numbers, so this one does too.
# Fixed, so the buttons never move between refreshes.
GRID_ORDER = (
    7, 19, 2, 14, 23,
    11, 4, 25, 9, 16,
    21, 1, 13, 6, 18,
    3, 24, 10, 20, 8,
    15, 12, 22, 5, 17,
)

# Fallback scenes from server lore, used when a day's chat gives the picture nothing to work
# with or the writer fails. Nothing here depicts a real person.
LORE_SCENES = (
    ("A pixel-art Union Jack being defended on a giant snowy r/place canvas by tiny elves with paint buckets",
     "The flag held in 2017, 2022 and 2023. It can hold through Christmas."),
    ("The London Eye drawn in chunky pixels, lit up with fairy lights, with snow falling on a pixel canvas",
     "Yes or no on the London Eye? 1,126 reactions said yes."),
    ("HMS Victory, the old wooden warship, decked out in Christmas lights sailing through a snowy night sea",
     "All hands on deck for Christmas."),
    ("A ginger cat called Susie asleep in a Christmas stocking by a fireplace, a bauble batted under the sofa",
     "Susie has claimed the stocking. Nobody is getting it back."),
    ("A cartoon kitchen on Christmas morning, the oven door hanging off its hinges and a turkey looking relieved",
     "Somebody broke the oven again."),
    ("A little pixel-art battleship wearing a Santa hat guarding a tiny pixel island on a snowy canvas",
     "Operation Belgrano, festive edition."),
    ("A cosy casino table in a log cabin, a pile of golden UKPence coins and a snowman dealer in a bow tie",
     "The house always wins, even at Christmas."),
    ("A worm in a tiny Santa hat lifting a dumbbell made of two Christmas puddings",
     "Worm maxing never takes a day off."),
)

_open_lock = asyncio.Lock()
_picture_locks: dict[int, asyncio.Lock] = {}
_post_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Config (read live so tests can override)
# ---------------------------------------------------------------------------

def enabled() -> bool:
    return bool(getattr(config, "ADVENT_ENABLED", False))


def mode() -> str:
    return MODE_LIVE if getattr(config, "ADVENT_MODE", MODE_TEST) == MODE_LIVE else MODE_TEST


def is_test() -> bool:
    return mode() == MODE_TEST


def channel_id() -> int:
    key = "ADVENT_LIVE_CHANNEL" if mode() == MODE_LIVE else "ADVENT_TEST_CHANNEL"
    return int(getattr(config, key, 0) or 0)


def year() -> int:
    return int(getattr(config, "ADVENT_YEAR", 2026))


def first_day() -> int:
    return max(1, min(LAST_DAY, int(getattr(config, "ADVENT_FIRST_DAY", 1))))


def is_operator(user_id: int) -> bool:
    return int(user_id) in {int(x) for x in getattr(config, "ADVENT_OPERATOR_IDS", set())}


NOT_OPEN = "The advent calendar isn't open yet. It's being wrapped; it'll open to everyone soon."


def allowed(user_id: int) -> bool:
    """Who can see and open the calendar: everyone once ADVENT_ALLOWED_USERS is empty, else only those."""
    people = {int(x) for x in (getattr(config, "ADVENT_ALLOWED_USERS", None) or [])}
    return not people or int(user_id) in people


def grid_on() -> bool:
    """The Components V2 button grid (and its test panel) in ADVENT_TEST/LIVE_CHANNEL. Off while the
    calendar lives in the activity; the daily pictures are only made for the grid."""
    return enabled() and bool(getattr(config, "ADVENT_POST_GRID", False))


def pictures_on() -> bool:
    return grid_on()


def _dir() -> str:
    return getattr(config, "ADVENT_DIR", os.path.join(config.JSON_DATA_DIR, "advent"))


def _state_path(m: Optional[str] = None) -> str:
    return os.path.join(_dir(), f"state_{m or mode()}.json")


def _day_paths(day: int) -> tuple[str, str]:
    base = os.path.join(_dir(), "days", f"day_{day:02d}")
    return base + ".png", base + ".json"


# ---------------------------------------------------------------------------
# Pure rules (tested in tests/test_advent.py)
# ---------------------------------------------------------------------------

def draw_prize(rng: random.Random) -> int:
    """A prize from PRIZE_TIERS: pick a tier by weight, then a whole amount inside it."""
    total = sum(w for _, _, w in PRIZE_TIERS)
    r = rng.random() * total
    for low, high, weight in PRIZE_TIERS:
        if r < weight:
            return rng.randint(low, high)
        r -= weight
    low, high, _ = PRIZE_TIERS[-1]
    return rng.randint(low, high)


def expected_prize() -> float:
    total = sum(w for _, _, w in PRIZE_TIERS)
    return sum(w * (lo + hi) / 2 for lo, hi, w in PRIZE_TIERS) / total


# What can be behind a door (config.ADVENT_DOOR_REWARDS maps day -> kind; lib/features/advent_rewards.py).
DOOR_KINDS = ("ukp", "holly_ivy", "gift", "vic_pass", "banner", "choice", "gift_shutcoins", "museum", "snowball",
              "coal", "krampus", "secret_message", "naughty_nice", "cracker", "dinner")
PAYS_OPENER = {"ukp"}                    # the rolled prize goes to whoever opened it
ROLLS_UKP = PAYS_OPENER | {"gift"}       # a gift rolls a prize too, but it goes to someone else
GIFT_KINDS = {"gift", "gift_shutcoins"}  # the opener gives it to someone else; gift_shutcoins rolls Shutcoins on giving


def door_kind(day: int) -> str:
    """The reward behind window `day`, from config.ADVENT_DOOR_REWARDS (ukp when unset or unknown)."""
    kind = (getattr(config, "ADVENT_DOOR_REWARDS", {}) or {}).get(int(day), "ukp")
    return kind if kind in DOOR_KINDS else "ukp"


def prize_for(kind: str, rng: random.Random) -> int:
    return draw_prize(rng) if kind in ROLLS_UKP else 0


def reward_of(state: dict, user_id: int, day: int) -> dict:
    return dict(state.get("rewards", {}).get(str(user_id), {}).get(str(day)) or {"kind": "ukp"})


def set_reward(state: dict, user_id: int, day: int, **fields) -> dict:
    r = state.setdefault("rewards", {}).setdefault(str(user_id), {}).setdefault(str(day), {"kind": "ukp"})
    r.update(fields)
    return r


def festive_hours(door: Optional[int] = None) -> float:
    """How long a festive door's colour role lasts, in hours: ADVENT_FESTIVE_ROLE_HOURS[door], else
    ADVENT_HOLLY_IVY_DAYS days."""
    hours = getattr(config, "ADVENT_FESTIVE_ROLE_HOURS", {}) or {}
    if door is not None and int(door) in hours:
        return float(hours[int(door)])
    return 24.0 * int(getattr(config, "ADVENT_HOLLY_IVY_DAYS", 2))


def festive_words(door: Optional[int] = None) -> str:
    """'24 hours', '2 days': how long a festive door's role lasts, for the door text."""
    h = festive_hours(door)
    if h >= 48 and h % 24 == 0:
        return f"{int(h // 24)} days"
    h = int(h) if float(h).is_integer() else h
    return f"{h} hour" + ("" if h == 1 else "s")


def holly_expiry(now: dt.datetime, cal_year: int, door: Optional[int] = None) -> dt.datetime:
    """When a festive colour role comes off: festive_hours(door) after opening (ADVENT_FESTIVE_ROLE_HOURS, else
    ADVENT_HOLLY_IVY_DAYS). A door before the holiday colours start (ADVENT_HOLLY_IVY_END, 18 Dec) always comes off
    before them; a door on or after that day (door 20's Tinsel) just gets its time."""
    length = dt.timedelta(hours=festive_hours(door))
    month, day = getattr(config, "ADVENT_HOLLY_IVY_END", (12, 18))
    now = now if now.tzinfo else UK.localize(now)
    if door is not None and int(door) >= day:
        return now + length
    hard_end = UK.localize(dt.datetime(cal_year, month, day)) - dt.timedelta(minutes=1)
    return min(now + length, hard_end)


def add_expiry(state: dict, kind: str, at: float, **fields) -> None:
    state.setdefault("expiries", []).append({"kind": kind, "at": float(at), **fields})


def due_expiries(state: dict, now: float) -> list[dict]:
    return [e for e in state.get("expiries", []) if float(e.get("at", 0)) <= now]


def gift_error(giver_id: int, target) -> Optional[str]:
    """Why a gift can't go to `target` (a member from the user select), or None when it can."""
    if target is None:
        return "Pick someone first."
    if int(target.id) == int(giver_id):
        return "Nice try. The gift has to go to someone else."
    if getattr(target, "bot", False):
        return "Bots don't need presents. Pick a person."
    if getattr(target, "guild", None) is None and not hasattr(target, "joined_at"):
        return "They need to be in the server."
    return None


def calendar_day(now: dt.datetime, cal_year: int) -> int:
    """Today's window by the UK clock: 1..25 in December of cal_year, 0 before the calendar
    starts, 26 once it's over."""
    local = now.astimezone(UK) if now.tzinfo else UK.localize(now)
    if local.year < cal_year or (local.year == cal_year and local.month < 12):
        return 0
    if local.year > cal_year or local.day > LAST_DAY:
        return LAST_DAY + 1
    return local.day


def window_status(window: int, today: int) -> str:
    """'open' (today's), 'locked' (still to come) or 'missed' (its day has gone)."""
    if window == today:
        return "open"
    return "locked" if window > today else "missed"


def opened(state: dict, user_id: int) -> dict:
    """{window: prize} for one member."""
    return {int(k): int(v) for k, v in state.get("opens", {}).get(str(user_id), {}).items()}


def try_open(state: dict, user_id: int, window: int, today: int, rng: random.Random, kind: str = "ukp"):
    """Open a window for a member if the rules allow it, recording it in state.

    Returns (outcome, amount): 'opened' with the new prize, 'already' with the prize they
    got, or 'locked'/'missed'/'closed' with 0. Only 'opened' changes state. `kind` is what's
    behind the door: only the UKP kinds roll a prize (the others record 0)."""
    if not 1 <= window <= LAST_DAY:
        return "closed", 0
    mine = opened(state, user_id)
    if window in mine:
        return "already", mine[window]
    if today < 1 or today > LAST_DAY:
        return ("locked" if today < 1 else "missed"), 0
    status = window_status(window, today)
    if status != "open":
        return status, 0
    amount = prize_for(kind, rng)
    state.setdefault("opens", {}).setdefault(str(user_id), {})[str(window)] = amount
    if kind != "ukp":
        set_reward(state, user_id, window, kind=kind)
    return "opened", amount


def undo_open(state: dict, user_id: int, window: int) -> None:
    state.get("opens", {}).get(str(user_id), {}).pop(str(window), None)
    state.get("rewards", {}).get(str(user_id), {}).pop(str(window), None)


def badge_due(state: dict, user_id: int, rule: str = "all", start: int = 1) -> bool:
    mine = opened(state, user_id)
    if rule == "none" or LAST_DAY not in mine:
        return False
    if rule == "christmas":
        return True
    return all(d in mine for d in range(start, LAST_DAY + 1))


def missing_days(state: dict, user_id: int, start: int = 1) -> list[int]:
    mine = opened(state, user_id)
    return [d for d in range(start, LAST_DAY + 1) if d not in mine]


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def load_state(m: Optional[str] = None) -> dict:
    state = {"calendar_message_id": None, "panel_message_id": None, "test_day": None, "opens": {},
             "rewards": {}, "expiries": []}
    try:
        state.update(load_json_file(_state_path(m)))
    except (OSError, ValueError):
        log.exception("advent: could not read state; starting empty")
    return state


def save_state(state: dict, m: Optional[str] = None) -> None:
    os.makedirs(_dir(), exist_ok=True)
    atomic_write_json(_state_path(m), state, indent=1)


def today_for(state: dict, now: Optional[dt.datetime] = None) -> int:
    """The calendar's day: the real UK date, or in test mode the panel's day when set."""
    if is_test() and state.get("test_day"):
        return int(state["test_day"])
    return calendar_day(now or dt.datetime.now(dt.timezone.utc), year())


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def day_info(day: int) -> Optional[dict]:
    png, meta = _day_paths(day)
    if not os.path.exists(meta):
        return None
    try:
        info = load_json_file(meta)
    except (OSError, ValueError):
        return None
    info["png"] = png if os.path.exists(png) else None
    return info


def _recent_chat(channel: int, hours: int = 24, limit: int = 400) -> list[str]:
    """The last day of a channel from the chronicle: newest first, people only, capped."""
    from lib.chronicle.db import ChronicleDB
    since = int(time.time()) - hours * 3600
    rows = ChronicleDB.fetch_all(
        "SELECT content FROM messages WHERE channel_id = ? AND ts >= ? AND is_bot = 0 "
        "AND deleted_ts IS NULL AND content IS NOT NULL AND content != '' "
        "ORDER BY ts DESC LIMIT ?", (int(channel), since, int(limit)))
    out = []
    for (content,) in rows:
        text = re.sub(r"<a?:\w+:\d+>|<@[!&]?\d+>|<#\d+>|https?://\S+", "", content or "").strip()
        if len(text) >= 3:
            out.append(text[:200])
    out.reverse()
    return out


_WRITER_PROMPT = """You pick the picture behind one window of a UK Discord server's Christmas advent calendar.
You get the last day of the server's #general chat. Find the single funniest or most talked-about specific
thing in it: a topic, food, object, game, news story, argument or running joke that several messages are
about. The picture must be clearly about that thing, put into a festive scene. A generic Christmas scene
(presents by a fire, a tree, a family opening gifts) that could be any day is a failure.
Rules: no real or recognisable people, no usernames, no politicians or celebrities, no text or letters in
the picture. Use cartoon animals, objects, elves, snowmen or generic characters. Nothing rude, cruel or
political. Keep it Christmassy (snow, lights, presents, a tree, a fire).
Answer with JSON only: {"moment": "<what in the chat it's about, a few words>",
"scene": "<one or two sentences describing the picture>",
"caption": "<one short, dry, British line under the picture that someone who was in chat would get, without naming anyone, under 120 characters>"}"""

_STYLE = ("A festive advent calendar illustration, square, warm storybook painting style, soft glowing "
          "Christmas lights, gentle snow. No text, letters, logos or watermarks. No real or recognisable "
          "people: only cartoon animals, objects or generic characters. Scene: ")


def _parse_writer(text: str) -> Optional[tuple[str, str]]:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    scene = str(data.get("scene", "")).strip()
    caption = str(data.get("caption", "")).strip()
    if not scene or not caption:
        return None
    caption = discord.utils.escape_mentions(caption)[:160]
    return scene[:600], caption


async def _write_scene(lines: list[str]) -> Optional[tuple[str, str]]:
    if len(lines) < 20:
        return None
    from lib.core.gemini import gemini_generate
    chat = "\n".join(lines[-350:])
    text, err = await gemini_generate(None, _WRITER_PROMPT, [{"text": chat}],
                                      temperature=0.8, max_output_tokens=400)
    if err:
        log.warning("advent: scene writer failed: %s", err)
        return None
    return _parse_writer(text)


def _lore_scene(day: int) -> tuple[str, str]:
    return LORE_SCENES[(day - 1) % len(LORE_SCENES)]


async def make_picture(day: int, force: bool = False) -> Optional[dict]:
    """Make window `day`'s picture and caption, unless it's already made. Best effort:
    on any failure the window still opens, just without a picture."""
    if not 1 <= day <= LAST_DAY:
        return None
    lock = _picture_locks.setdefault(day, asyncio.Lock())
    async with lock:
        info = day_info(day)
        if info and info.get("png") and not force:
            return info
        source = "chat"
        try:
            lines = await asyncio.to_thread(
                _recent_chat, int(getattr(config, "ADVENT_SOURCE_CHANNEL", config.CHANNELS.GENERAL)))
        except Exception:
            log.exception("advent: chronicle read failed")
            lines = []
        written = await _write_scene(lines)
        if not written:
            source = "lore"
            written = _lore_scene(day)
        scene, caption = written
        png, meta = _day_paths(day)
        os.makedirs(os.path.dirname(png), exist_ok=True)
        try:
            from lib.features.chat_responder import generate_image_openai
            img, _, _ = await asyncio.to_thread(
                generate_image_openai, _STYLE + scene,
                getattr(config, "ADVENT_IMAGE_QUALITY", "medium"), "1024x1024", timeout=180)
            tmp = png + ".tmp"
            with open(tmp, "wb") as f:
                f.write(img)
            os.replace(tmp, png)
        except Exception:
            log.exception("advent: picture generation failed for day %s", day)
        info = {"day": day, "scene": scene, "caption": caption, "source": source,
                "made_at": int(time.time())}
        atomic_write_json(meta, info, indent=1)
        log.info("advent: made day %s (%s)", day, source)
        return day_info(day)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

class WindowButton(discord.ui.DynamicItem[discord.ui.Button], template=r"advent:w:(?P<day>[0-9]{1,2})"):
    def __init__(self, day: int, today: int = 0):
        status = window_status(day, today) if 1 <= today <= LAST_DAY else ("locked" if today < 1 else "missed")
        style = discord.ButtonStyle.success if status == "open" else discord.ButtonStyle.secondary
        emoji = "🎁" if status == "open" else ("🎄" if day == LAST_DAY else None)
        super().__init__(discord.ui.Button(
            label=str(day), style=style, emoji=emoji, custom_id=f"advent:w:{day}"))
        self.day = day

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["day"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await open_window(interaction, self.day)


class PanelButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"advent:t:(?P<act>prev|next|reset|pic|real)"):
    LABELS = {"prev": ("◀ Day back", discord.ButtonStyle.secondary),
              "next": ("Day forward ▶", discord.ButtonStyle.primary),
              "real": ("Back to today", discord.ButtonStyle.secondary),
              "reset": ("Shut my windows", discord.ButtonStyle.danger),
              "pic": ("Remake this day's picture", discord.ButtonStyle.secondary)}

    def __init__(self, act: str):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"advent:t:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await panel_action(interaction, self.act)


def _header(today: int) -> str:
    lines = ["## 🎄 The UK Place Advent Calendar"]
    if 1 <= today <= LAST_DAY:
        lines.append(f"Window **{today}** is open today. Behind it: a picture from the server and a surprise "
                     "(UKPence, a role colour, or a gift to give away).")
    elif today < 1:
        lines.append("The first window opens on 1 December.")
    else:
        lines.append("That's the lot. Merry Christmas.")
    rule = getattr(config, "ADVENT_BADGE_RULE", "all")
    badge = ("" if rule == "none" else " Open every window to the 25th for the Christmas badge." if rule == "all"
             else " Open the 25th for the Christmas badge.")
    lines.append(f"-# One window a day, and missed days stay shut.{badge}")
    if is_test():
        lines.append(f"-# 🧪 Test mode: nothing is paid and no badge is given. Calendar day: {today}")
    return "\n".join(lines)


class CalendarView(discord.ui.LayoutView):
    def __init__(self, today: int):
        super().__init__(timeout=None)
        card = discord.ui.Container(accent_colour=ACCENT)
        card.add_item(discord.ui.TextDisplay(_header(today)))
        for row in range(5):
            card.add_item(discord.ui.ActionRow(
                *(WindowButton(d, today) for d in GRID_ORDER[row * 5:row * 5 + 5])))
        self.add_item(card)


class PanelView(discord.ui.LayoutView):
    def __init__(self, today: int):
        super().__init__(timeout=None)
        card = discord.ui.Container(accent_colour=0x7F8C8D)
        card.add_item(discord.ui.TextDisplay(
            f"### 🧪 Advent test panel\nThe calendar thinks it's **day {today}**. Move it to try any window; "
            "opens here never count live.\n-# Operators only."))
        card.add_item(discord.ui.ActionRow(PanelButton("prev"), PanelButton("next"), PanelButton("real")))
        card.add_item(discord.ui.ActionRow(PanelButton("pic"), PanelButton("reset")))
        self.add_item(card)


def _reveal_embed(day: int, amount: int, outcome: str, info: Optional[dict], extra: str = "",
                  kind: str = "ukp", reward_text: str = ""):
    title = f"🎄 Window {day}" + (" (again)" if outcome == "already" else "")
    lines = []
    if info and info.get("caption"):
        lines.append(f"*{info['caption']}*")
    if kind in PAYS_OPENER:
        if is_test():
            lines.append(f"**{amount:,} UKPence** behind this one. 🧪 Test mode, so nothing was paid.")
        elif outcome == "already":
            lines.append(f"You got **{amount:,} UKPence** from this one.")
        else:
            lines.append(f"**+{amount:,} UKPence** in your pocket.")
    elif is_test():
        lines.append("-# 🧪 Test mode: no roles, UKPence or Shutcoins change hands. This is what you'd get.")
    if reward_text:
        lines.append(reward_text)
    if not (info and info.get("png")):
        lines.append("-# The picture's still being wrapped. Press the window again later to see it.")
    if extra:
        lines.append(extra)
    return discord.Embed(title=title, description="\n".join(lines), colour=ACCENT)


async def _send_reveal(interaction: discord.Interaction, day: int, amount: int, outcome: str, extra: str = "",
                       kind: str = "ukp", reward_text: str = "", image: Optional[bytes] = None):
    """`image`: a picture of the door's own (a museum door's framed message), shown instead of the day's."""
    info = day_info(day)
    embed = _reveal_embed(day, amount, outcome, dict(info or {}, png=True) if image else info, extra, kind,
                          reward_text)
    files = []
    raw = image
    if raw is None and info and info.get("png"):
        with open(info["png"], "rb") as f:
            raw = f.read()
    if raw is not None:
        url = None
        try:
            from lib.core.image_host import host_image
            url = await host_image(interaction.client, io.BytesIO(raw), f"advent_{day:02d}.png")
        except Exception:
            log.exception("advent: image host failed")
        if url:
            embed.set_image(url=url)
        else:
            files = [discord.File(io.BytesIO(raw), f"advent_{day:02d}.png")]
            embed.set_image(url=f"attachment://advent_{day:02d}.png")
    await interaction.followup.send(embed=embed, files=files, ephemeral=True)


def _pay(user_id: int, amount: int, day: int) -> bool:
    from lib.economy.economy_manager import add_bb
    try:
        return bool(add_bb(int(user_id), int(amount), reason=f"Advent calendar: window {day}"))
    except Exception:
        log.exception("advent: payout failed for %s", user_id)
        return False


def refusal_text(outcome: str, day: int, today: int) -> str:
    if outcome == "unpaid":
        return "The bank couldn't cover that one. Your window's still shut, so try again later."
    if outcome == "locked":
        return (f"No peeking. Window {day} opens on {day} December."
                if 1 <= today <= LAST_DAY or today < 1 else "That window's locked.")
    if outcome == "missed" and today > LAST_DAY:
        return "The calendar's finished for the year."
    if outcome == "missed":
        return f"Window {day} is stuck shut: its day was {day} December. Missed days stay shut."
    return "That window doesn't exist."


async def open_door(client, user_id: int, day: int) -> dict:
    """Open window `day` for a member: the rules, the prize, the badge and the door's reward. Shared by the
    activity (lib/activities/advent_web.py) and the Discord button grid. Everything is decided here, on
    the server: the page only shows what this returns.

    Returns {outcome, day, today, kind, amount, text, badge, data}. outcome is 'opened' or 'already' when
    there's something to show, else 'locked' / 'missed' / 'closed' / 'unpaid' with text saying why."""
    uid = int(user_id)
    async with _open_lock:
        # Check, record and pay with no await between, so a double-press can't open twice.
        state = load_state()
        today = today_for(state)
        kind = door_kind(day)
        outcome, amount = try_open(state, uid, day, today, random.SystemRandom(), kind)
        if outcome == "already":
            kind = reward_of(state, uid, day).get("kind", "ukp")
        if outcome == "opened":
            if not is_test() and kind in PAYS_OPENER and not _pay(uid, amount, day):
                outcome = "unpaid"
            else:
                save_state(state)
                log.info("advent[%s]: %s opened %s (%s) for %s", mode(), uid, day, kind, amount)
    result = {"outcome": outcome, "day": day, "today": today, "kind": kind, "amount": amount,
              "text": "", "badge": None, "data": {}, "test": is_test()}
    if outcome not in ("opened", "already"):
        result.update(kind=None, amount=0, text=refusal_text(outcome, day, today))
        return result

    rule = getattr(config, "ADVENT_BADGE_RULE", "all")
    if outcome == "opened" and day == LAST_DAY and rule != "none":
        if badge_due(state, uid, rule, first_day()):
            if is_test():
                result["badge"] = "You'd get the Christmas badge for this. Test mode, so it wasn't given."
            else:
                try:
                    from lib.bot.event_handlers import award_badge_with_notify
                    await award_badge_with_notify(client, uid, config.ADVENT_BADGE_ID)
                    result["badge"] = "Every window opened. The Christmas badge is yours."
                except Exception:
                    log.exception("advent: badge award failed for %s", uid)
        else:
            missed = missing_days(state, uid, first_day())
            shown = ", ".join(map(str, missed[:8])) + ("..." if len(missed) > 8 else "")
            result["badge"] = f"No badge this year: you missed window{'s' if len(missed) > 1 else ''} {shown}."

    if kind != "ukp":
        from lib.features import advent_rewards
        try:
            g = await advent_rewards.grant(client, uid, day, kind, amount, outcome == "already")
        except Exception:
            log.exception("advent: %s reward failed for %s on %s", kind, uid, day)
            g = advent_rewards.Grant("", ok=False)
        if not g.ok and outcome == "opened":
            g = await advent_rewards.fall_back(client, uid, day, kind)
        result["text"], result["data"] = g.text, g.data
    return result


async def open_window(interaction: discord.Interaction, day: int) -> None:
    """A press on the Discord button grid."""
    if not enabled():
        await interaction.response.send_message("The advent calendar is shut.", ephemeral=True)
        return
    if not allowed(interaction.user.id):
        await interaction.response.send_message(NOT_OPEN, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    r = await open_door(interaction.client, interaction.user.id, day)
    if r["outcome"] not in ("opened", "already"):
        await interaction.followup.send(r["text"], ephemeral=True)
        return
    if r["outcome"] == "opened" and day_info(day) is None and pictures_on():
        asyncio.create_task(make_picture(day))
    extra = ("🏅 " if r["badge"] and "No badge" not in r["badge"] else "-# ") + r["badge"] if r["badge"] else ""
    image = None
    if r["kind"] == "museum" and r["data"].get("exhibit"):
        image = await _museum_png(interaction.client, interaction.user.id, day)
    if r["kind"] == "naughty_nice" and "list" in r["data"]:
        image = await _naughty_nice_png(interaction.client, interaction.user.id)
    if r["kind"] == "dinner" and "guests" in r["data"]:
        image = await _dinner_png(interaction.client, interaction.user.id, day)
    await _send_reveal(interaction, day, r["amount"], r["outcome"], extra, r["kind"], r["text"], image)
    if r["kind"] in GIFT_KINDS and not r["data"].get("to"):
        await interaction.followup.send("🎁 Who's getting it?", view=GiftView(interaction.user.id, day),
                                        ephemeral=True)
    if r["kind"] == "choice" and not r["data"].get("picked"):
        await interaction.followup.send("Which one?", view=ChoiceView(interaction.user.id, day), ephemeral=True)
    if r["kind"] == "snowball" and r["data"].get("left"):
        await interaction.followup.send("❄️ Who are you throwing at?",
                                        view=SnowballView(interaction.user.id, day, r["data"]["left"]), ephemeral=True)
    if r["kind"] == "coal" and r["data"].get("left"):
        await interaction.followup.send("🪨 Who's getting the coal?", view=CoalView(interaction.user.id, day),
                                        ephemeral=True)
    if r["kind"] == "secret_message" and r["data"].get("left"):
        await interaction.followup.send("🤫 Who's getting your secret message? Pick them, then write it.",
                                        view=SecretView(interaction.user.id, day), ephemeral=True)
    if r["kind"] == "cracker" and r["data"].get("left"):
        await interaction.followup.send("🎄 Who are you pulling it with?", view=CrackerView(interaction.user.id, day),
                                        ephemeral=True)


async def _museum_png(client, user_id: int, day: int) -> Optional[bytes]:
    """A museum door's framed message (drawn once, then cached), or None if it can't be drawn just now."""
    ex = reward_of(load_state(), user_id, day).get("exhibit")
    if not ex:
        return None
    try:
        from lib.features import advent_museum
        return await advent_museum.render_png(client, user_id, ex, day)
    except Exception:
        log.exception("advent: museum picture failed for %s", user_id)
        return None


async def _naughty_nice_png(client, user_id: int) -> Optional[bytes]:
    """Santa's list with this member's name highlighted, or None if it can't be drawn just now."""
    try:
        from lib.features import advent_naughty_nice
        return await advent_naughty_nice.render_png(client, user_id)
    except Exception:
        log.exception("advent: naughty or nice list failed for %s", user_id)
        return None


async def _dinner_png(client, user_id: int, day: int) -> Optional[bytes]:
    """The Christmas dinner with this member's place card marked, or None if it can't be drawn just now."""
    try:
        from lib.features import advent_dinner
        return await advent_dinner.render_png(client, user_id, day)
    except Exception:
        log.exception("advent: dinner picture failed for %s", user_id)
        return None


class ChoiceView(discord.ui.View):
    """The grid's Shutcoins-or-UKPence picker. The activity has its own."""

    def __init__(self, user_id: int, day: int):
        super().__init__(timeout=600)
        self.user_id, self.day = user_id, day
        for pick, label in (("shutcoins", "1 to 5 Shutcoins"), ("ukp", "50 to 100 UKPence")):
            b = discord.ui.Button(label=label, style=discord.ButtonStyle.primary)
            b.callback = self._make(pick)
            self.add_item(b)

    def _make(self, pick: str):
        async def cb(interaction: discord.Interaction):
            from lib.features import advent_rewards
            try:
                c = await advent_rewards.choose(interaction.client, self.user_id, self.day, pick)
            except advent_rewards.ChoiceError as e:
                await interaction.response.send_message(str(e), ephemeral=True)
                return
            await interaction.response.edit_message(content=c["text"], view=None)
            self.stop()
        return cb


class GiftView(discord.ui.View):
    """The grid's gift picker. The activity has its own."""

    def __init__(self, giver_id: int, day: int):
        super().__init__(timeout=600)
        self.giver_id, self.day = giver_id, day
        self.pick = discord.ui.UserSelect(placeholder="Who gets it?", min_values=1, max_values=1)
        self.pick.callback = self._picked
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction):
        from lib.features import advent_rewards
        target = self.pick.values[0] if self.pick.values else None
        try:
            g = await advent_rewards.send_gift(interaction.client, self.giver_id, target, self.day)
        except advent_rewards.GiftError as e:
            await interaction.response.send_message(str(e), ephemeral=True)
            return
        note = " 🧪 Test mode, so nothing was paid." if g["test"] else ""
        await interaction.response.edit_message(
            content=f"🎁 <@{target.id}> gets **{advent_rewards.gift_words(g)}** from you.{note}", view=None)
        self.stop()


class SnowballView(discord.ui.View):
    """The grid's snowball picker: pick up to the snowballs left. The activity has its own."""

    def __init__(self, thrower_id: int, day: int, left: int):
        super().__init__(timeout=600)
        self.thrower_id, self.day = thrower_id, day
        self.pick = discord.ui.UserSelect(placeholder="Who gets a snowball?", min_values=1, max_values=max(1, left))
        self.pick.callback = self._picked
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction):
        from lib.features import advent_rewards
        lines = []
        for target in self.pick.values:
            try:
                hit = await advent_rewards.throw_snowball(interaction.client, self.thrower_id, target, self.day)
                lines.append(hit["text"])
            except advent_rewards.SnowballError as e:
                lines.append(f"<@{target.id}>: {e}")
        await interaction.response.edit_message(content="\n".join(lines) or "Nobody hit.", view=None)
        self.stop()


class CoalView(discord.ui.View):
    """The grid's coal picker: one member gets the lump. The activity has its own."""

    def __init__(self, giver_id: int, day: int):
        super().__init__(timeout=600)
        self.giver_id, self.day = giver_id, day
        self.pick = discord.ui.UserSelect(placeholder="Who gets the coal?", min_values=1, max_values=1)
        self.pick.callback = self._picked
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction):
        from lib.features import advent_rewards
        target = self.pick.values[0] if self.pick.values else None
        try:
            c = await advent_rewards.give_coal(interaction.client, self.giver_id, target, self.day)
        except advent_rewards.CoalError as e:
            await interaction.response.send_message(str(e), ephemeral=True)
            return
        await interaction.response.edit_message(content=c["text"], view=None)
        self.stop()


class CrackerView(discord.ui.View):
    """The grid's cracker picker: one member to pull it with. The activity has its own (and the snapping cracker)."""

    def __init__(self, opener_id: int, day: int):
        super().__init__(timeout=600)
        self.opener_id, self.day = opener_id, day
        self.pick = discord.ui.UserSelect(placeholder="Who are you pulling it with?", min_values=1, max_values=1)
        self.pick.callback = self._picked
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction):
        from lib.features import advent_cracker
        target = self.pick.values[0] if self.pick.values else None
        try:
            c = await advent_cracker.pull(interaction.client, self.opener_id, target, self.day)
        except advent_cracker.CrackerError as e:
            await interaction.response.send_message(str(e), ephemeral=True)
            return
        await interaction.response.edit_message(content=c["text"], view=None,
                                                allowed_mentions=discord.AllowedMentions.none())
        self.stop()


class SecretModal(discord.ui.Modal):
    """The grid's secret message box, opened once they've picked who it's for."""

    def __init__(self, parent: "SecretView", target):
        from lib.features import advent_secret
        name = getattr(target, "display_name", "them")
        super().__init__(title=f"Secret message to {name}"[:45], timeout=900)
        self.parent, self.target = parent, target
        self.body = discord.ui.TextInput(
            label="Your message (they won't see your name)", style=discord.TextStyle.paragraph,
            max_length=advent_secret.max_chars(), min_length=1, required=True, default=parent.draft or None,
            placeholder="Plain text, no links. Mods can see who sent it if it's reported.")
        self.add_item(self.body)

    async def on_submit(self, interaction: discord.Interaction):
        from lib.features import advent_secret
        self.parent.draft = self.body.value
        try:
            s = await advent_secret.send_secret(interaction.client, self.parent.sender_id, self.target,
                                                self.parent.day, self.body.value)
        except advent_secret.SecretError as e:
            more = " Pick them again to rewrite it." if e.rewrite else ""
            await interaction.response.send_message(f"{e}{more}", ephemeral=True)
            return
        text = s["text"] + (f"\n{s['preview']}" if s["test"] else "")
        try:
            await interaction.response.edit_message(content=text, view=None, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        self.parent.stop()


class SecretView(discord.ui.View):
    """The grid's secret message: pick one member, then write it in a box. The activity has its own."""

    def __init__(self, sender_id: int, day: int):
        super().__init__(timeout=900)
        self.sender_id, self.day, self.draft = sender_id, day, ""
        self.pick = discord.ui.UserSelect(placeholder="Who's it for?", min_values=1, max_values=1)
        self.pick.callback = self._picked
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction):
        from lib.features import advent_secret
        target = self.pick.values[0] if self.pick.values else None
        error = advent_secret.target_error(self.sender_id, target)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        await interaction.response.send_modal(SecretModal(self, target))


async def panel_action(interaction: discord.Interaction, act: str) -> None:
    if not enabled() or not is_test() or not is_operator(interaction.user.id):
        await interaction.response.send_message("Only the calendar's operators can use the test panel.",
                                                ephemeral=True)
        return
    if act == "reset":
        async with _open_lock:
            state = load_state()
            state.get("opens", {}).pop(str(interaction.user.id), None)
            state.get("rewards", {}).pop(str(interaction.user.id), None)
            save_state(state)
        await interaction.response.send_message("Your test windows are all shut again.", ephemeral=True)
        return
    if act == "pic":
        state = load_state()
        today = today_for(state)
        if not 1 <= today <= LAST_DAY:
            await interaction.response.send_message("No window is open on this day.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Making window {today}'s picture from the last day of chat. Takes a minute or two.", ephemeral=True)
        info = await make_picture(today, force=True)
        note = "done" if info and info.get("png") else "the picture failed, so the window opens without one"
        await interaction.followup.send(f"Window {today}: {note}.", ephemeral=True)
        return
    async with _open_lock:
        state = load_state()
        today = today_for(state)
        if act == "real":
            state["test_day"] = None
        else:
            step = 1 if act == "next" else -1
            state["test_day"] = max(1, min(LAST_DAY, (today if 1 <= today <= LAST_DAY else 1) + step))
        save_state(state)
        today = today_for(state)
    await interaction.response.edit_message(view=PanelView(today))
    await refresh(interaction.client)


# ---------------------------------------------------------------------------
# Posting and the daily jobs
# ---------------------------------------------------------------------------

async def _channel(client, cid: int):
    ch = client.get_channel(cid)
    if ch is None:
        try:
            ch = await client.fetch_channel(cid)
        except discord.HTTPException:
            return None
    return ch


async def _upsert(client, key: str, view: discord.ui.LayoutView) -> None:
    cid = channel_id()
    if not cid:
        log.warning("advent: no channel set for %s mode", mode())
        return
    ch = await _channel(client, cid)
    if ch is None:
        log.warning("advent: channel %s not found", cid)
        return
    state = load_state()
    mid = state.get(key)
    if mid:
        try:
            msg = await ch.fetch_message(int(mid))
            await msg.edit(view=view)
            return
        except discord.HTTPException:
            pass
    msg = await ch.send(view=view, allowed_mentions=NO_PINGS)
    async with _open_lock:
        state = load_state()
        state[key] = msg.id
        save_state(state)
    log.info("advent: posted %s %s in %s", key, msg.id, cid)


async def refresh(client) -> None:
    """Post the calendar (and in test mode the panel) once, then keep them up to date."""
    if not grid_on():
        return
    async with _post_lock:
        today = today_for(load_state())
        await _upsert(client, "calendar_message_id", CalendarView(today))
        if is_test():
            await _upsert(client, "panel_message_id", PanelView(today))


async def ensure_calendar(client) -> None:
    """On ready: catch up on any role expiries, then post or redraw the grid (when it's on) and make
    today's picture if it's missing."""
    await expiry_tick(client)
    if not grid_on():
        return
    try:
        await refresh(client)
    except Exception:
        log.exception("advent: could not ensure the calendar")
    today = today_for(load_state())
    if 1 <= today <= LAST_DAY and not (day_info(today) or {}).get("png"):
        asyncio.create_task(make_picture(today))


async def midnight_tick(client) -> None:
    """Just after midnight UK: put the usual server banner back if a banner door's day just ended (or put the
    new day's faces up), and redraw the grid so today's window is the green one."""
    await banner_tick(client)
    if enabled():
        try:
            await refresh(client)
        except Exception:
            log.exception("advent: midnight refresh failed")


async def picture_tick(client) -> None:
    """The night before: make tomorrow's picture from today's chat."""
    if not pictures_on():
        return
    tomorrow = calendar_day(dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1), year())
    if 1 <= tomorrow <= LAST_DAY:
        await make_picture(tomorrow)


BUTTONS = (WindowButton, PanelButton)


async def expiry_tick(client) -> None:
    """Every few minutes (and on boot): take the Holly and Ivy role off whoever's time is up, take Krampus off
    everyone once his day is over, and keep a banner
    door's server banner up to date (or put the usual one back). Runs even with the calendar switched off, so
    nobody keeps a role the calendar gave them and the banner always goes back."""
    try:
        from lib.features.advent_rewards import sweep_expiries
        await sweep_expiries(client)
    except Exception:
        log.exception("advent: expiry sweep failed")
    try:
        from lib.features.advent_rewards import krampus_sweep
        await krampus_sweep(client)
    except Exception:
        log.exception("advent: Krampus sweep failed")
    await banner_tick(client)


async def banner_tick(client) -> None:
    try:
        from lib.features import advent_banner
        await advent_banner.tick(client)
    except Exception:
        log.exception("advent: banner tick failed")


# ---------------------------------------------------------------------------
# What a member sees (the activity's calendar)
# ---------------------------------------------------------------------------

def view_for(user_id: int, now: Optional[dt.datetime] = None) -> dict:
    """The calendar as one member sees it. What's behind a door is only shown once they've opened it."""
    state = load_state()
    today = today_for(state, now)
    mine = opened(state, user_id)
    windows = []
    for day in range(1, LAST_DAY + 1):
        w = {"day": day}
        if day in mine:
            r = reward_of(state, user_id, day)
            w.update(status="opened", kind=r.get("kind", "ukp"), amount=mine[day])
            if r.get("fallback"):
                w["fallback"] = int(r["fallback"])
            if r.get("kind") in GIFT_KINDS:
                w["giftTo"] = str(r["to"]) if r.get("to") else None
                w["giftToName"] = r.get("to_name")
                if r.get("kind") == "gift_shutcoins" and r.get("to"):
                    w["shutcoins"] = int(r.get("shutcoins") or 0)     # rolled when they gave it
            if r.get("until"):
                w["until"] = int(r["until"])
            if r.get("kind") == "holly_ivy" and not r.get("fallback"):
                w["roleName"] = r.get("role_name") or "Holly and Ivy"   # door 2's early records carry no name
                w["roleColours"] = list(r.get("role_colours") or [])
            if r.get("kind") == "vic_pass" and r.get("pass_id"):
                from lib.features.advent_rewards import pass_state
                w["pass"] = pass_state(r["pass_id"])
            elif r.get("kind") == "vic_pass" and r.get("pending") and not r.get("fallback"):
                w["pass"] = "pending"        # not sent yet (DMs shut): opening the door again retries
            if r.get("kind") == "banner" and not r.get("fallback"):
                from lib.features import advent_banner
                w["banner"] = advent_banner.status_for(user_id, day) if not is_test() else "test"
                w["until"] = advent_banner.day_end(day)
            if r.get("kind") == "museum" and r.get("exhibit") and not r.get("fallback"):
                from lib.features.advent_museum import summary
                w["exhibit"] = summary(r["exhibit"], r["exhibit"].get("channel"))   # the picture: /advent/museum/<day>
            if r.get("kind") == "museum" and r.get("empty"):
                w["empty"] = True                                                   # nothing of theirs had a reaction
            if r.get("kind") == "snowball" and not r.get("fallback"):
                from lib.features.advent_rewards import snowball_view
                w.update(snowball_view(r))
            if r.get("kind") == "coal" and not r.get("fallback"):
                from lib.features.advent_rewards import coal_view
                w.update(coal_view(r))
            if r.get("kind") == "krampus" and not r.get("fallback"):
                from lib.features.advent_rewards import krampus_view
                w.update(krampus_view(r, day))
            if r.get("kind") == "naughty_nice" and not r.get("fallback"):
                from lib.features.advent_naughty_nice import view as nn_view
                w.update(nn_view(user_id))                                          # the picture: /advent/naughty-nice/<day>
            if r.get("kind") == "dinner" and not r.get("fallback"):
                from lib.features.advent_dinner import view as dinner_view
                w.update(dinner_view(user_id, day))                                 # the picture: /advent/dinner/<day>
            if r.get("kind") == "secret_message" and not r.get("fallback"):
                from lib.features.advent_secret import secret_view
                w.update(secret_view(r))
            if r.get("kind") == "cracker" and not r.get("fallback"):
                from lib.features.advent_cracker import cracker_view
                w.update(cracker_view(r))
            if r.get("kind") == "choice":
                w["picked"] = r.get("picked")              # None until they choose: shutcoins or ukp
                if r.get("picked") == "shutcoins":
                    w["shutcoins"] = int(r.get("shutcoins") or 0)
        elif 1 <= today <= LAST_DAY:
            w["status"] = "today" if day == today else ("future" if day > today else "missed")
        else:
            w["status"] = "future" if today < 1 else "missed"
        windows.append(w)
    rule = getattr(config, "ADVENT_BADGE_RULE", "all")
    return {
        "game": "advent", "year": year(), "today": today, "firstDay": first_day(), "test": is_test(),
        "operator": is_test() and is_operator(user_id), "windows": windows,
        "badge": {"rule": rule, "due": badge_due(state, user_id, rule, first_day()),
                  "missing": [d for d in missing_days(state, user_id, first_day()) if d < max(today, 1)]},
    }


async def test_action(user_id: int, act: str, day: Optional[int] = None) -> None:
    """The hidden test controls for operators in test mode: set the calendar's day, back to today, or shut
    their own windows. Raises PermissionError for anyone else."""
    if not (is_test() and is_operator(user_id)):
        raise PermissionError("Only the calendar's operators can do that, and only in test mode.")
    async with _open_lock:
        state = load_state()
        if act == "day":
            state["test_day"] = max(1, min(LAST_DAY, int(day or 1)))
        elif act == "real":
            state["test_day"] = None
        elif act == "reset":
            state.get("opens", {}).pop(str(user_id), None)
            state.get("rewards", {}).pop(str(user_id), None)
        else:
            raise ValueError("Unknown test action.")
        save_state(state)
