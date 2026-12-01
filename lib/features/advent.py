"""Advent calendar: 25 windows, 1 to 25 December, one opening each UK day.

A member presses today's window once and gets that day's picture (made the night before
from the last day of #general, or from server lore when chat gives nothing to draw) and a
random prize of 1 to 500 UKPence, small amounts far likelier than big ones. A window can
only be opened on its own day: earlier days stay shut and later ones stay locked. Opening
every window from config.ADVENT_FIRST_DAY to the 25th earns the Christmas badge (or, with
ADVENT_BADGE_RULE = "christmas", just opening the 25th does).

Test mode (config.ADVENT_MODE = "test") posts the calendar in ADVENT_TEST_CHANNEL with an
operator panel that moves the calendar's day back and forward, so all 25 windows and the
badge can be tried on 1 December. It pays nothing and awards no badge; the reveal says what
would have happened. Its opens are kept in a separate file, so they never count live.

State lives in config.ADVENT_DIR on the VM: state_<mode>.json (message ids, the test day,
who opened which window for how much) and days/day_NN.png + day_NN.json (the pictures).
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
# inside it. About 55% of prizes are under 30, 1 in 50 is 300 or more, 1 in 1,000 is the
# full 500, and the mean is about 54.
PRIZE_TIERS = (
    (1, 29, 55.0),
    (30, 74, 27.0),
    (75, 149, 11.0),
    (150, 299, 5.0),
    (300, 399, 1.3),
    (400, 499, 0.6),
    (500, 500, 0.1),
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


def try_open(state: dict, user_id: int, window: int, today: int, rng: random.Random):
    """Open a window for a member if the rules allow it, recording it in state.

    Returns (outcome, amount): 'opened' with the new prize, 'already' with the prize they
    got, or 'locked'/'missed'/'closed' with 0. Only 'opened' changes state."""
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
    amount = draw_prize(rng)
    state.setdefault("opens", {}).setdefault(str(user_id), {})[str(window)] = amount
    return "opened", amount


def undo_open(state: dict, user_id: int, window: int) -> None:
    state.get("opens", {}).get(str(user_id), {}).pop(str(window), None)


def badge_due(state: dict, user_id: int, rule: str = "all", start: int = 1) -> bool:
    mine = opened(state, user_id)
    if LAST_DAY not in mine:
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
    state = {"calendar_message_id": None, "panel_message_id": None, "test_day": None, "opens": {}}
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
        lines.append(f"Window **{today}** is open today. Behind it: a picture from the server and up to "
                     "500 UKPence.")
    elif today < 1:
        lines.append("The first window opens on 1 December.")
    else:
        lines.append("That's the lot. Merry Christmas.")
    rule = getattr(config, "ADVENT_BADGE_RULE", "all")
    badge = ("Open every window to the 25th for the Christmas badge." if rule == "all"
             else "Open the 25th for the Christmas badge.")
    lines.append(f"-# One window a day, and missed days stay shut. {badge}")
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


def _reveal_embed(day: int, amount: int, outcome: str, info: Optional[dict], extra: str = ""):
    title = f"🎄 Window {day}" + (" (again)" if outcome == "already" else "")
    lines = []
    if info and info.get("caption"):
        lines.append(f"*{info['caption']}*")
    if is_test():
        lines.append(f"**{amount:,} UKPence** behind this one. 🧪 Test mode, so nothing was paid.")
    elif outcome == "already":
        lines.append(f"You got **{amount:,} UKPence** from this one.")
    else:
        lines.append(f"**+{amount:,} UKPence** in your pocket.")
    if not (info and info.get("png")):
        lines.append("-# The picture's still being wrapped. Press the window again later to see it.")
    if extra:
        lines.append(extra)
    return discord.Embed(title=title, description="\n".join(lines), colour=ACCENT)


async def _send_reveal(interaction: discord.Interaction, day: int, amount: int, outcome: str, extra: str = ""):
    info = day_info(day)
    embed = _reveal_embed(day, amount, outcome, info, extra)
    files = []
    if info and info.get("png"):
        with open(info["png"], "rb") as f:
            raw = f.read()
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


async def open_window(interaction: discord.Interaction, day: int) -> None:
    if not enabled():
        await interaction.response.send_message("The advent calendar is shut.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    uid = interaction.user.id
    async with _open_lock:
        # Check, record and pay with no await between, so a double-press can't open twice.
        state = load_state()
        today = today_for(state)
        outcome, amount = try_open(state, uid, day, today, random.SystemRandom())
        if outcome == "opened":
            if not is_test() and not _pay(uid, amount, day):
                outcome = "unpaid"
            else:
                save_state(state)
                log.info("advent[%s]: %s opened %s for %s", mode(), uid, day, amount)
    if outcome == "unpaid":
        await interaction.followup.send(
            "The bank couldn't cover that one. Your window's still shut, so try again later.", ephemeral=True)
        return
    if outcome in ("locked", "missed", "closed"):
        if outcome == "locked":
            text = (f"No peeking. Window {day} opens on {day} December."
                    if 1 <= today <= LAST_DAY or today < 1 else "That window's locked.")
        elif today > LAST_DAY:
            text = "The calendar's finished for the year."
        else:
            text = f"Window {day} is stuck shut: its day was {day} December. Missed days stay shut."
        await interaction.followup.send(text, ephemeral=True)
        return

    extra = ""
    if outcome == "opened" and day == LAST_DAY:
        rule = getattr(config, "ADVENT_BADGE_RULE", "all")
        if badge_due(state, uid, rule, first_day()):
            if is_test():
                extra = "🏅 You'd get the Christmas badge for this. 🧪 Test mode, so it wasn't given."
            else:
                try:
                    from lib.bot.event_handlers import award_badge_with_notify
                    await award_badge_with_notify(interaction.client, uid, config.ADVENT_BADGE_ID)
                    extra = "🏅 Every window opened. The Christmas badge is yours."
                except Exception:
                    log.exception("advent: badge award failed for %s", uid)
        else:
            missed = missing_days(state, uid, first_day())
            shown = ", ".join(map(str, missed[:8])) + ("..." if len(missed) > 8 else "")
            extra = f"-# No badge this year: you missed window{'s' if len(missed) > 1 else ''} {shown}."
    if outcome == "opened" and day_info(day) is None:
        asyncio.create_task(make_picture(day))
    await _send_reveal(interaction, day, amount, outcome, extra)


async def panel_action(interaction: discord.Interaction, act: str) -> None:
    if not enabled() or not is_test() or not is_operator(interaction.user.id):
        await interaction.response.send_message("Only the calendar's operators can use the test panel.",
                                                ephemeral=True)
        return
    if act == "reset":
        async with _open_lock:
            state = load_state()
            state.get("opens", {}).pop(str(interaction.user.id), None)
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
    if not enabled():
        return
    async with _post_lock:
        today = today_for(load_state())
        await _upsert(client, "calendar_message_id", CalendarView(today))
        if is_test():
            await _upsert(client, "panel_message_id", PanelView(today))


async def ensure_calendar(client) -> None:
    """On ready: post or redraw the calendar, and make today's picture if it's missing."""
    if not enabled():
        return
    try:
        await refresh(client)
    except Exception:
        log.exception("advent: could not ensure the calendar")
    today = today_for(load_state())
    if 1 <= today <= LAST_DAY and not (day_info(today) or {}).get("png"):
        asyncio.create_task(make_picture(today))


async def midnight_tick(client) -> None:
    """Just after midnight UK: redraw the grid so today's window is the green one."""
    if enabled():
        try:
            await refresh(client)
        except Exception:
            log.exception("advent: midnight refresh failed")


async def picture_tick(client) -> None:
    """The night before: make tomorrow's picture from today's chat."""
    if not enabled():
        return
    tomorrow = calendar_day(dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1), year())
    if 1 <= tomorrow <= LAST_DAY:
        await make_picture(tomorrow)


BUTTONS = (WindowButton, PanelButton)
