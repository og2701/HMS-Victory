"""Advent door "dinner": Christmas dinner (Owen, 24 Dec 2026; door 25). One big pixel-art Christmas dinner with a seat
for everyone who's opened the advent calendar at least once this month ("its xmas day a lot of people might not be on
discord").

  who's there   the guest list is made when the first person opens the door, and kept in the calendar's state: everyone
                who has opened an earlier window in live mode and is still in the server, whoever opened the most first
                (so the regulars get the good table). Someone whose first window is this one takes the next chair.
                Vic hosts, in the middle of the good table behind the turkey. Someone who leaves the server after that
                leaves an empty chair. Test mode makes its own list afresh each time a tester opens the door.
  the seats     18 at the good table with Vic, then another table is pulled up for every 20 more: the kitchen table,
                the ping pong table, the garden table, the pasting table. Seats fill from the middle outwards and
                nobody ever moves. Past MAX_TABLES the rest are counted ("+N more in the kitchen").
  the people    their Discord picture as a 28-pixel head, in a paper crown and a Christmas jumper picked by a hash of
                their id, with their name on a place card.
  the food      everyone brings a dish (DISHES, handed out in seat order), in case anyone asks.
  the picture   drawn on a W-wide grid with PIL alone (no browser) and shown at SCALE times with hard pixels, in the
                other doors' pixel faces. One shared picture is kept in memory until the guest list changes; each
                viewer's copy is that with their own place card in yellow.

No UKPence, no roles, nothing posted.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import math
import os
from collections import OrderedDict
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

import config
from lib.features import advent as adv
from lib.features.advent_naughty_nice import _font, _font_path, clean_name, fit, text_width

log = logging.getLogger(__name__)

KIND = "dinner"
W, SCALE = 480, 3
PITCH = 44                   # between chairs
SIDE = 10                    # chairs along each side of a table
HEAD = 28                    # a head is this many pixels across
TAG_W = 42                   # the widest a place card gets
TOP = 172                    # the first table's top edge
TABLE_H = 190                # from one table's top edge to the next one's
TABLE_D = 66                 # how deep a table top is
FOOT = 127                   # below the last table's top edge
MAX_TABLES = 8
FACES = 400                  # faces kept in memory
VIEWER_CACHE = 48

TABLES = ("the good table", "the kitchen table", "the ping pong table", "the garden table", "the pasting table")

INK = (0x2A, 0x1C, 0x1C)
CARD = (0xF6, 0xEC, 0xD4)
CARD_EDGE = (0xC9, 0xB4, 0x86)
MARKER = (0xFF, 0xD2, 0x3F)
MARKER_EDGE = (0xB8, 0x7A, 0x12)
OUT = (0x24, 0x15, 0x18)      # the outline round people and food
GOLD = (0xF0, 0xCB, 0x62)
CROWNS = (((0xD9, 0x2B, 0x3A), (0x9A, 0x16, 0x28)), ((0xF2, 0xC2, 0x3A), (0xBC, 0x85, 0x1C)),
          ((0x35, 0xA0, 0x4C), (0x1C, 0x6B, 0x33)), ((0x3F, 0x7F, 0xD6), (0x26, 0x55, 0x9C)),
          ((0x9A, 0x55, 0xC4), (0x69, 0x33, 0x8E)), ((0xEE, 0x7B, 0x2D), (0xB3, 0x51, 0x15)),
          ((0xEE, 0x7F, 0xB0), (0xB9, 0x4E, 0x80)))
JUMPERS = (((0xB3, 0x20, 0x2E), (0xF6, 0xEC, 0xD4)), ((0x1F, 0x6B, 0x3A), (0xF6, 0xEC, 0xD4)),
           ((0x24, 0x3F, 0x77), (0xE9, 0xF0, 0xF6)), ((0xE6, 0xDC, 0xC4), (0xB3, 0x20, 0x2E)),
           ((0x5B, 0x2C, 0x5E), (0xF0, 0xCB, 0x62)), ((0x1E, 0x7A, 0x80), (0xF6, 0xEC, 0xD4)),
           ((0x8A, 0x4B, 0x22), (0xF0, 0xCB, 0x62)), ((0x4A, 0x4F, 0x58), (0xD9, 0x2B, 0x3A)))

# ---------------------------------------------------------------------------
# Who's there and where they sit (pure; tested in tests/test_advent_dinner.py)
# ---------------------------------------------------------------------------


def _centre_out(xs: list[int]) -> list[int]:
    return sorted(xs, key=lambda x: (abs(x - W // 2), x))


def _table_seats(table: int) -> list[tuple[str, int]]:
    """A table's chairs in the order they fill, as (side, centre x): the middle first, swapping sides."""
    row = [W // 2 - PITCH * SIDE // 2 + PITCH // 2 + i * PITCH for i in range(SIDE)]
    back = [W // 2 + k * PITCH for k in range(-4, 5) if k] if table == 0 else row     # Vic has the middle one
    back, front = _centre_out(back), _centre_out(row)
    out = []
    for i in range(max(len(back), len(front))):
        out += [("back", back[i])] if i < len(back) else []
        out += [("front", front[i])] if i < len(front) else []
    return out


def seats(tables: int) -> list[dict]:
    return [{"table": t, "side": side, "x": x} for t in range(tables) for side, x in _table_seats(t)]


CAPACITY = len(seats(MAX_TABLES))


def tables_for(n: int) -> int:
    """How many tables n guests need: always the good one, and another once the last chair's gone."""
    first, more = len(_table_seats(0)), len(_table_seats(1))
    return min(MAX_TABLES, 1 + max(0, math.ceil((n - first) / more)))


def _height(tables: int) -> int:
    return TOP + (tables - 1) * TABLE_H + FOOT


def table_name(table: int) -> str:
    if table < len(TABLES):
        return TABLES[table]
    return f"another {TABLES[1 + (table - 1) % (len(TABLES) - 1)].removeprefix('the ')}"


def dish_name(i: int) -> str:
    """What the guest in chair i brought. After everything's been brought once, people bring more of it."""
    name = DISHES[i % len(DISHES)][0]
    return name if i < len(DISHES) else f"more {name.removeprefix('the ').removeprefix('a ')}"


def seating(ids: list[int], user_id: int) -> dict:
    """What the card says about one guest: {table, dish, at, guests}. `at` is where their place card is on the picture,
    as fractions across and down. No table, dish or spot when the chairs ran out."""
    out = {"guests": len(ids)}
    if user_id in ids and ids.index(user_id) < CAPACITY:
        i, n = ids.index(user_id), tables_for(len(ids))
        x, y, _ = _tag_spot(seats(n)[i])
        out.update(table=table_name(seats(n)[i]["table"]), dish=dish_name(i),
                   at=[round(x / W, 3), round(y / _height(n), 3)])
    return out


def regulars(state: dict, day: int) -> list[int]:
    """Everyone who opened a window before this one, in the order they're seated: the most windows first, then
    whoever started earliest."""
    came = []
    for uid, mine in (state.get("opens") or {}).items():
        before = [int(d) for d in mine if int(d) < int(day)]
        if before:
            came.append((-len(before), min(before), int(uid)))
    return [uid for _, _, uid in sorted(came)]


def _seated(state: dict, day: int) -> list[int]:
    return [int(u) for u in (state.get("dinner") or {}).get(str(day)) or []]


def guest_name(member) -> str:
    """Their name in letters the place cards can show. Emoji are left off, and a name with nothing else in it gives
    their username instead."""
    for raw in (getattr(member, "display_name", None), getattr(member, "name", None)):
        s = clean_name(raw)
        s = " ".join("".join(ch for ch in s if _drawn(ch)).split())
        if any(ch.isalnum() for ch in s):
            return s
    return "Guest"


def _drawn(ch: str) -> bool:
    if ch.isascii():
        return ch.isprintable()
    f = _font("tiny", 8)
    if f is None:
        return ch.isalnum()
    blank = f.getmask("\u0378")                     # unassigned, so it draws the "missing" box
    m = f.getmask(ch)
    return ch.isalnum() and (m.size, bytes(m)) != (blank.size, bytes(blank))


def _guild(client):
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    if guild is None:
        raise RuntimeError("the server isn't loaded yet")
    return guild


def guests(client, day: int) -> list[Optional[dict]]:
    """[{id, name, member}] in seat order, None for a chair whose guest has left the server."""
    guild = _guild(client)
    members = [guild.get_member(uid) for uid in _seated(adv.load_state(), day)]
    return [m and {"id": int(m.id), "name": guest_name(m), "member": m} for m in members]


def _pick(uid: int, what: str, n: int) -> int:
    return hashlib.sha256(f"{what}:{uid}".encode()).digest()[0] % n


# ---------------------------------------------------------------------------
# Drawing: small helpers. Everything is plain pixels, nothing antialiased
# ---------------------------------------------------------------------------

def _hex(s: str) -> tuple:
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _shade(c: tuple, f: float) -> tuple:
    return tuple(max(0, min(255, round(v * f))) for v in c)


def _oval(d, cx, cy, rx, ry, fill, outline=OUT):
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=outline)


def _dots(d, pts, col):
    d.point([(int(x), int(y)) for x, y in pts], fill=col)


def _text(d, x, y, s, col):
    f = _font("tiny", 8)
    d.fontmode = "1"
    if f is not None:
        d.text((x, y), s, font=f, fill=col)


def _sprite(d, x, y, rows, pal):
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            if ch in pal:
                d.point((x + rx, y + ry), fill=pal[ch])


# --- the food: each draws a dish about 30 wide and 14 deep, centred on (x, y) ----------------------------------

CHINA, CHINA_LO = _hex("f4f1ea"), _hex("c3c6cc")


def _plate(d, x, y, rx=14, ry=7, fill=CHINA, lo=CHINA_LO):
    _oval(d, x, y + 1, rx, ry, lo)
    _oval(d, x, y, rx, ry, fill)
    d.ellipse([x - rx + 3, y - ry + 2, x + rx - 3, y + ry - 2], outline=lo)


def _bowl(d, x, y, food, col, lo, rx=13):
    """A deep dish seen from above: the food in an oval, the side of the bowl below it."""
    d.rectangle([x - rx + 2, y, x + rx - 2, y + 7], fill=lo, outline=OUT)
    d.rectangle([x - rx + 1, y, x + rx - 1, y + 5], fill=col)
    d.line([x - rx, y, x - rx, y + 4], fill=OUT)
    d.line([x + rx, y, x + rx, y + 4], fill=OUT)
    _oval(d, x, y - 1, rx, 5, col)
    d.ellipse([x - rx + 2, y - 5, x + rx - 2, y + 3], fill=food)


def _balls(d, x, y, col, hi, lo, spots, r=2):
    for dx, dy in spots:
        cx, cy = x + dx, y + dy
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col, outline=lo)
        _dots(d, [(cx - 1, cy - 1)], hi)


HEAP = ((-8, 0), (-3, 1), (3, 1), (8, 0), (-5, -3), (0, -3), (5, -3), (-2, -6), (3, -6))


def _roasties(d, x, y):
    _plate(d, x, y)
    _balls(d, x, y, _hex("e0a340"), _hex("fbe08d"), _hex("9a5d1a"), HEAP)


def _pigs(d, x, y):
    _plate(d, x, y)
    for i, (dx, dy) in enumerate(((-7, -2), (1, -3), (8, -1), (-4, 2), (4, 2))):
        a, b = x + dx - 4, y + dy - 1
        d.rounded_rectangle([a, b, a + 7, b + 3], 1, fill=_hex("a4502c"), outline=_hex("5e2814"))
        for k in (2, 5):
            d.line([a + k, b, a + k, b + 3], fill=_hex("f0a08e"))
            _dots(d, [(a + k, b + 1)], _hex("ffd9cc"))


def _sprouts(d, x, y):
    _bowl(d, x, y, _hex("3f7a2c"), _hex("d9e3ea"), _hex("93a4b3"))
    _balls(d, x, y - 1, _hex("7fbf4a"), _hex("d0f08e"), _hex("35691f"), ((-8, -1), (-3, 1), (3, 1), (8, -1), (-5, -4), (0, -4), (5, -4), (0, -7)))


def _yorkies(d, x, y):
    _plate(d, x, y)
    for dx, dy in ((-8, -1), (8, -1), (0, 1), (-4, -5), (5, -5)):
        _oval(d, x + dx, y + dy, 4, 3, _hex("d98f33"), _hex("8a4d16"))
        d.ellipse([x + dx - 2, y + dy - 1, x + dx + 2, y + dy + 1], fill=_hex("f7d07c"))


def _stuffing(d, x, y):
    _plate(d, x, y)
    _balls(d, x, y, _hex("8d5a2b"), _hex("c99052"), _hex("4d2d12"), HEAP[:7], r=3)
    _dots(d, [(x - 6, y + 1), (x + 1, y + 2), (x + 6, y - 2), (x - 3, y - 4)], _hex("7fbf4a"))


def _gravy(d, x, y):
    _oval(d, x, y + 4, 12, 3, CHINA)
    d.polygon([(x - 13, y - 5), (x + 7, y - 5), (x + 9, y + 1), (x + 4, y + 4), (x - 6, y + 4), (x - 9, y)], fill=CHINA, outline=OUT)
    d.arc([x + 5, y - 6, x + 13, y + 2], 250, 110, fill=OUT)
    d.arc([x + 5, y - 5, x + 12, y + 1], 250, 110, fill=CHINA)
    d.ellipse([x - 9, y - 7, x + 7, y - 3], fill=_hex("6b3714"), outline=OUT)
    d.line([x - 4, y - 5, x + 1, y - 5], fill=_hex("a8632c"))


def _cranberry(d, x, y):
    _bowl(d, x, y, _hex("a80f2a"), _hex("e8f0f4"), _hex("a9bcc8"), rx=10)
    _balls(d, x, y - 1, _hex("d92540"), _hex("ff9aa6"), _hex("7a0a1e"), ((-5, 0), (0, 1), (5, 0), (-2, -3), (3, -3)), r=1)


def _carrots(d, x, y):
    _plate(d, x, y)
    for i, dx in enumerate((-9, -4, 1, 6)):
        c, lo = ((_hex("f08a2a"), _hex("a8500f")) if i % 2 == 0 else (_hex("f3dfa4"), _hex("b3935a")))
        d.polygon([(x + dx, y - 5), (x + dx + 4, y - 5), (x + dx + 5, y + 4), (x + dx + 3, y + 4)], fill=c, outline=lo)
        _dots(d, [(x + dx + 1, y - 6), (x + dx + 2, y - 7), (x + dx + 3, y - 6)], _hex("5da83b"))


def _cabbage(d, x, y):
    _bowl(d, x, y, _hex("6d1f5c"), _hex("e6d9b8"), _hex("a68f5c"))
    for dx, dy in ((-8, -1), (-4, -3), (0, 0), (4, -3), (7, 0), (-3, 1), (2, -1)):
        d.arc([x + dx - 2, y + dy - 2, x + dx + 2, y + dy + 1], 180, 360, fill=_hex("b0509a"))


def _cauli(d, x, y):
    d.rectangle([x - 14, y - 6, x + 14, y + 6], fill=_hex("3a6ea5"), outline=OUT)
    d.rectangle([x - 12, y - 5, x + 12, y + 3], fill=_hex("f2c14e"))
    for dx, dy in ((-8, -2), (-2, -3), (4, -2), (9, -3), (-5, 1), (1, 1), (7, 1)):
        _oval(d, x + dx, y + dy, 2, 2, _hex("fff1c9"), _hex("d69a2e"))
    _dots(d, [(x - 10, y + 1), (x - 3, y), (x + 3, y - 4), (x + 10, y)], _hex("a65c14"))


def _mince(d, x, y):
    _plate(d, x, y)
    for dx, dy in ((-7, 1), (7, 1), (0, -2)):
        _oval(d, x + dx, y + dy, 5, 4, _hex("e2ab5b"), _hex("8a5420"))
        _sprite(d, x + dx - 1, y + dy - 1, (".w.", "www", "w.w"), {"w": _hex("fff4d6")})


def _pudding(d, x, y):
    _plate(d, x, y + 3, 12, 5)
    d.pieslice([x - 9, y - 9, x + 9, y + 9], 180, 360, fill=_hex("4b2414"), outline=OUT)
    d.rectangle([x - 9, y, x + 9, y + 3], fill=_hex("4b2414"))
    d.line([x - 9, y, x - 9, y + 3], fill=OUT); d.line([x + 9, y, x + 9, y + 3], fill=OUT)
    d.polygon([(x - 6, y - 7), (x + 6, y - 7), (x + 8, y - 2), (x + 5, y - 3), (x + 3, y), (x, y - 3), (x - 4, y - 1), (x - 8, y - 2)], fill=_hex("fbf3df"))
    _dots(d, [(x - 5, y + 2), (x + 1, y + 1), (x + 6, y + 2), (x - 2, y + 3)], _hex("9a5a2c"))
    _sprite(d, x - 3, y - 12, (".g.r.g.", "gggrggg", ".g...g."), {"g": _hex("2f9a48"), "r": _hex("e0263c")})


def _trifle(d, x, y):
    d.rectangle([x - 10, y - 5, x + 10, y + 6], fill=_hex("c2203a"), outline=OUT)
    d.rectangle([x - 9, y - 1, x + 9, y + 1], fill=_hex("f6cf5b"))
    d.rectangle([x - 9, y - 4, x + 9, y - 2], fill=_hex("fff6e4"))
    _oval(d, x, y - 6, 10, 3, _hex("fff6e4"))
    _dots(d, [(x - 5, y - 6), (x, y - 7), (x + 5, y - 6), (x, y - 5)], _hex("e0263c"))
    d.line([x - 8, y - 3, x - 8, y + 4], fill=_hex("ffd9de"))


def _cheese(d, x, y):
    d.rounded_rectangle([x - 14, y - 5, x + 14, y + 6], 2, fill=_hex("a86c36"), outline=OUT)
    d.polygon([(x - 11, y + 3), (x - 2, y + 3), (x - 2, y - 4)], fill=_hex("f6c244"), outline=_hex("9c6a12"))
    _dots(d, [(x - 5, y + 1), (x - 4, y - 1)], _hex("c8901f"))
    d.rectangle([x + 1, y - 3, x + 6, y + 2], fill=_hex("eef0e2"), outline=_hex("8f957f"))
    _dots(d, [(x + 3, y - 1), (x + 4, y + 1), (x + 5, y - 2)], _hex("4d7fb0"))
    _balls(d, x + 10, y, _hex("7a3c86"), _hex("cf9bd9"), _hex("44194e"), ((0, -2), (-1, 1), (1, 2)), r=1)


def _yule(d, x, y):
    _plate(d, x, y + 1, 15, 6)
    d.rounded_rectangle([x - 12, y - 5, x + 11, y + 3], 3, fill=_hex("6b3a1e"), outline=OUT)
    for dy in (-3, 0):
        d.line([x - 9, y + dy, x + 4, y + dy], fill=_hex("965a30"))
    _oval(d, x + 9, y - 1, 3, 4, _hex("e9c48f"), OUT)
    _dots(d, [(x + 9, y - 1), (x + 8, y - 2), (x + 10, y)], _hex("6b3a1e"))
    d.line([x - 8, y - 5, x + 3, y - 5], fill=_hex("ffffff"))
    _dots(d, [(x - 6, y - 4), (x - 1, y - 4)], _hex("ffffff"))


def _choc_orange(d, x, y):
    _plate(d, x, y + 2, 13, 5)
    for i, dx in enumerate((-9, -5, 5, 9)):
        d.chord([x + dx - 4, y - 3, x + dx + 4, y + 5], 90 if dx < 0 else 270, 270 if dx < 0 else 90, fill=_hex("5a2c14"), outline=OUT)
    _oval(d, x, y - 1, 6, 6, _hex("f07f1e"))
    _dots(d, [(x - 3, y - 4), (x - 2, y - 4), (x - 3, y - 3)], _hex("ffd08a"))
    d.line([x, y - 7, x, y + 4], fill=_hex("b8540c"))


def _tin(d, x, y):
    d.rectangle([x - 12, y - 1, x + 12, y + 6], fill=_hex("51267a"), outline=OUT)
    _oval(d, x, y - 2, 12, 5, _hex("7a3fae"))
    d.ellipse([x - 10, y - 5, x + 10, y + 1], fill=_hex("35174f"))
    for (dx, dy), c in zip(((-6, -2), (-2, -3), (2, -1), (6, -3), (-3, 0), (6, -1), (1, -4)),
                           ("e0263c", "3fa0e0", "f2c23a", "35a04c", "ee7fb0", "ee7b2d", "d9d9e6")):
        d.rectangle([x + dx - 1, y + dy - 1, x + dx + 1, y + dy], fill=_hex(c))


def _nut_roast(d, x, y):
    _plate(d, x, y + 1)
    d.rounded_rectangle([x - 10, y - 5, x + 9, y + 3], 2, fill=_hex("a9713a"), outline=OUT)
    d.line([x - 8, y - 4, x + 7, y - 4], fill=_hex("d79f5e"))
    for dx in (3, 6):
        d.line([x + dx, y - 4, x + dx, y + 2], fill=_hex("6d4119"))
    _dots(d, [(x - 7, y - 1), (x - 3, y), (x, y - 2), (x - 5, y + 1)], _hex("f0d7a2"))
    _dots(d, [(x - 4, y - 2), (x + 1, y + 1)], _hex("5da83b"))


def _prawns(d, x, y):
    for dx in (-8, 0, 8):
        d.polygon([(x + dx - 4, y - 5), (x + dx + 4, y - 5), (x + dx + 1, y + 2), (x + dx - 1, y + 2)], fill=_hex("f7a9a0"), outline=OUT)
        d.line([x + dx - 3, y - 5, x + dx + 3, y - 5], fill=_hex("86c95a"))
        d.line([x + dx, y + 2, x + dx, y + 5], fill=_hex("cfe0ea"))
        d.line([x + dx - 2, y + 6, x + dx + 2, y + 6], fill=_hex("cfe0ea"))
        d.arc([x + dx - 2, y - 9, x + dx + 3, y - 4], 160, 60, fill=_hex("ff7f6a"))


def _salmon(d, x, y):
    _plate(d, x, y, 15)
    for i, dx in enumerate((-10, -5, 0, 5, 9)):
        d.polygon([(x + dx - 3, y + 3), (x + dx, y - 4), (x + dx + 4, y + 2)], fill=_hex("ff9468"), outline=_hex("c9552c"))
        _dots(d, [(x + dx, y)], _hex("ffd2ba"))
    _oval(d, x + 1, y + 3, 3, 2, _hex("ffe45c"), _hex("c7a019"))


def _soup(d, x, y):
    _bowl(d, x, y, _hex("e8892b"), _hex("8c2f39"), _hex("5d1a24"))
    d.arc([x - 6, y - 4, x + 6, y + 1], 20, 200, fill=_hex("fff1c9"))


def _pasty(d, x, y):
    _plate(d, x, y + 1)
    d.pieslice([x - 11, y - 8, x + 11, y + 11], 180, 360, fill=_hex("dd9d47"), outline=_hex("7d4716"))
    d.line([x - 11, y + 2, x + 11, y + 2], fill=_hex("7d4716"))
    for dx in range(-9, 10, 3):
        d.line([x + dx, y, x + dx, y + 1], fill=_hex("f6cf88"))
    _dots(d, [(x - 3, y - 4), (x, y - 5), (x + 3, y - 4)], _hex("7d4716"))


def _beans(d, x, y):
    _bowl(d, x, y, _hex("d4561b"), _hex("6fb6c9"), _hex("3d7d90"))
    for dx, dy in ((-8, -1), (-4, -3), (-5, 1), (0, -1), (2, 1), (4, -3), (8, -1), (-1, -4)):
        d.line([x + dx - 1, y + dy, x + dx, y + dy], fill=_hex("ffb35c"))


def _crisps(d, x, y):
    _bowl(d, x, y, _hex("c98a1f"), _hex("35a04c"), _hex("1c6b33"))
    for i, (dx, dy) in enumerate(((-8, -1), (-4, -4), (0, -1), (4, -4), (8, -1), (0, -6), (-5, 0), (5, 0))):
        d.ellipse([x + dx - 3, y + dy - 1, x + dx + 2, y + dy + 1], fill=_hex("ffe08a"), outline=_hex("c98a1f"))


def _bread(d, x, y):
    _bowl(d, x, y, _hex("fbf1d8"), _hex("b9543a"), _hex("7d3020"), rx=11)
    _dots(d, [(x - 4, y - 2), (x + 3, y - 1), (x, y - 3), (x + 5, y - 3)], _hex("8a6a3a"))


def _mash(d, x, y):
    _bowl(d, x, y, _hex("f5dc8f"), _hex("e8f0f4"), _hex("a9bcc8"))
    d.pieslice([x - 9, y - 10, x + 9, y + 6], 180, 360, fill=_hex("fbe9ad"), outline=_hex("c9a34c"))
    d.rectangle([x - 2, y - 9, x + 2, y - 6], fill=_hex("ffd23f"), outline=_hex("c98a1f"))


def _pavlova(d, x, y):
    _plate(d, x, y + 2, 14, 5)
    d.rounded_rectangle([x - 11, y - 4, x + 11, y + 3], 3, fill=_hex("fffaf0"), outline=_hex("b9a98c"))
    d.line([x - 9, y + 1, x + 9, y + 1], fill=_hex("e6d9c0"))
    _balls(d, x, y - 5, _hex("e0263c"), _hex("ffaab4"), _hex("8c0f22"), ((-7, 1), (-2, 0), (3, 1), (7, 0)), r=1)
    _dots(d, [(x - 4, y - 4), (x + 5, y - 4)], _hex("35a04c"))


# (what the card calls it, how it's drawn). Handed out in seat order, so the first ones are the essentials.
DISHES = (
    ("the roast potatoes", _roasties), ("the pigs in blankets", _pigs), ("the sprouts", _sprouts), ("the gravy", _gravy),
    ("the Yorkshire puddings", _yorkies), ("the stuffing", _stuffing), ("the carrots and parsnips", _carrots),
    ("the Christmas pudding", _pudding), ("the cranberry sauce", _cranberry), ("the cauliflower cheese", _cauli),
    ("the mince pies", _mince), ("the red cabbage", _cabbage), ("the trifle", _trifle), ("the cheeseboard", _cheese),
    ("the yule log", _yule), ("the nut roast", _nut_roast), ("the prawn cocktails", _prawns), ("the tin of chocolates", _tin),
    ("the mash", _mash), ("the smoked salmon", _salmon), ("the bread sauce", _bread), ("the chocolate orange", _choc_orange),
    ("the pavlova", _pavlova), ("the parsnip soup", _soup), ("a Cornish pasty", _pasty), ("the crisps", _crisps),
    ("a bowl of baked beans", _beans),
)


def _turkey(d, x, y):
    _oval(d, x, y + 4, 24, 9, _hex("9aa3ad"))
    _oval(d, x, y + 3, 24, 9, _hex("dfe5ea"))
    for dx in range(-20, 21, 5):
        _dots(d, [(x + dx, y + 7 + (abs(dx) < 14) * 2), (x + dx + 1, y + 7 + (abs(dx) < 14) * 2)], _hex("4fa03c"))
    _oval(d, x, y - 3, 16, 10, _hex("b9651f"))
    d.ellipse([x - 13, y - 12, x + 9, y + 1], fill=_hex("d5822d"))
    d.ellipse([x - 9, y - 11, x + 2, y - 5], fill=_hex("efab52"))
    d.line([x - 6, y - 10, x - 2, y - 10], fill=_hex("ffdc96"))
    for s in (-1, 1):
        _oval(d, x + s * 14, y + 1, 7, 5, _hex("c87326"))
        d.line([x + s * 19, y - 2, x + s * 24, y - 7], fill=OUT, width=3)
        d.line([x + s * 19, y - 2, x + s * 24, y - 7], fill=_hex("fbf3df"))
        d.rectangle([x + s * 24 - 1, y - 9, x + s * 24 + 1, y - 7], fill=_hex("ffffff"), outline=OUT)


def _setting(d, x, y):
    """An empty place: plate, napkin, knife and fork."""
    _oval(d, x, y, 10, 5, CHINA, CHINA_LO)
    d.ellipse([x - 7, y - 3, x + 7, y + 3], outline=CHINA_LO)
    d.line([x - 14, y - 4, x - 14, y + 4], fill=_hex("8b95a1"))
    d.line([x + 14, y - 4, x + 14, y + 4], fill=_hex("8b95a1"))
    _dots(d, [(x - 15, y - 4), (x - 13, y - 4), (x - 15, y - 3), (x - 13, y - 3)], _hex("8b95a1"))


# --- the room ---------------------------------------------------------------------------------------------------

def _tree(d, x, base):
    d.rectangle([x - 4, base - 10, x + 4, base], fill=_hex("6b3f20"), outline=OUT)
    d.rectangle([x - 11, base - 5, x + 11, base + 5], fill=_hex("a3202e"), outline=OUT)
    d.line([x - 10, base - 1, x + 10, base - 1], fill=GOLD)
    for i, (top, half, h) in enumerate(((base - 94, 15, 24), (base - 78, 23, 27), (base - 59, 31, 28), (base - 38, 38, 29))):
        d.polygon([(x, top), (x + half, top + h), (x - half, top + h)], fill=_hex("1f6b3a"), outline=_hex("0d3a20"))
        d.polygon([(x, top + 2), (x - half + 4, top + h - 2), (x - 3, top + h - 2)], fill=_hex("2d8a4c"))
        for k in range(-half + 2, half - 1, 5):
            _dots(d, [(x + k, top + h + 1), (x + k + 1, top + h + 1)], _hex("0d3a20"))
    baubles = ((-6, -76), (5, -73), (-13, -58), (0, -62), (12, -56), (-20, -38), (-7, -42), (8, -39), (21, -36), (-27, -17), (-13, -20), (2, -23), (15, -19), (28, -16))
    for i, (dx, dy) in enumerate(baubles):
        c = (_hex("e0263c"), GOLD, _hex("5aa9ea"), _hex("ee7fb0"))[i % 4]
        d.rectangle([x + dx - 1, base + dy - 1, x + dx + 1, base + dy + 1], fill=c)
        _dots(d, [(x + dx - 1, base + dy - 1)], _hex("ffffff"))
    _sprite(d, x - 5, base - 103, (".....y.....", "....yyy....", "yyyyywyyyyy", "..yyywyyy..", "...yyyyy...", "..yyy.yyy..", "..y.....y.."),
            {"y": _hex("ffd23f"), "w": _hex("fff6cf")})
    for px, w, h, c, r in ((x - 34, 18, 14, "2b5aa8", "f6ecd4"), (x + 16, 14, 18, "b3202e", "f0cb62"), (x + 32, 16, 11, "35804a", "e0263c")):
        d.rectangle([px, base + 6 - h, px + w, base + 6], fill=_hex(c), outline=OUT)
        d.line([px + w // 2, base + 7 - h, px + w // 2, base + 5], fill=_hex(r))
        d.line([px + 1, base + 6 - h // 2, px + w - 1, base + 6 - h // 2], fill=_hex(r))
        _dots(d, [(px + w // 2 - 2, base + 4 - h), (px + w // 2 + 2, base + 4 - h), (px + w // 2 - 1, base + 5 - h), (px + w // 2 + 1, base + 5 - h)], _hex(r))


def _fireplace(d, x, base):
    brick, mortar = _hex("9c4432"), _hex("6b2a22")
    d.rectangle([x - 40, base - 62, x + 40, base + 2], fill=mortar, outline=OUT)
    for r, y in enumerate(range(base - 61, base + 1, 5)):
        for bx in range(x - 39 - (r % 2) * 5, x + 39, 10):
            a, b = max(x - 39, bx), min(x + 39, bx + 8)
            if b > a:
                d.rectangle([a, y, b, y + 3], fill=brick if (bx * 7 + r * 3) % 5 else _hex("b45a42"))
    d.rectangle([x - 23, base - 38, x + 23, base + 2], fill=_hex("1a0c0c"), outline=OUT)
    for dx, h, w in ((-10, 17, 7), (0, 26, 9), (10, 19, 7)):
        d.polygon([(x + dx - w, base - 4), (x + dx - w + 2, base - 4 - h // 2), (x + dx + 1, base - 4 - h), (x + dx + w - 1, base - 4 - h // 3), (x + dx + w, base - 4)], fill=_hex("e8571c"))
        d.polygon([(x + dx - w + 3, base - 4), (x + dx, base - 4 - h * 2 // 3), (x + dx + w - 3, base - 4)], fill=_hex("ffb52e"))
        d.polygon([(x + dx - 2, base - 4), (x + dx, base - 4 - h // 3), (x + dx + 2, base - 4)], fill=_hex("fff0a8"))
    d.rounded_rectangle([x - 17, base - 6, x + 17, base - 1], 2, fill=_hex("5b3319"), outline=OUT)
    d.rectangle([x - 47, base - 69, x + 47, base - 62], fill=_hex("7d4a26"), outline=OUT)
    d.line([x - 46, base - 68, x + 46, base - 68], fill=_hex("b0743f"))
    for i, dx in enumerate((-33, 31)):
        c = _hex(("c8202e", "2f8a4a")[i])
        d.rectangle([x + dx - 4, base - 62, x + dx + 4, base - 58], fill=_hex("fbf3df"), outline=OUT)
        d.polygon([(x + dx - 3, base - 57), (x + dx + 3, base - 57), (x + dx + 3, base - 45), (x + dx - 8, base - 42), (x + dx - 8, base - 47), (x + dx - 3, base - 49)], fill=c, outline=OUT)
    for dx in (-36, 36):
        d.rectangle([x + dx - 2, base - 82, x + dx + 2, base - 70], fill=_hex("fbf3df"), outline=OUT)
        _sprite(d, x + dx - 1, base - 88, (".y.", "yyy", "ywy", ".y."), {"y": _hex("ffb52e"), "w": _hex("ffffff")})
    d.rounded_rectangle([x - 11, base - 89, x + 11, base - 70], 5, fill=_hex("8a5a2e"), outline=OUT)
    _oval(d, x, base - 80, 7, 7, _hex("fbf3df"))
    d.line([x, base - 80, x, base - 85], fill=INK)
    d.line([x, base - 80, x + 3, base - 80], fill=INK)


def _window(d, x, y):
    d.rectangle([x - 24, y, x + 24, y + 50], fill=_hex("ead9b4"), outline=OUT)
    d.rectangle([x - 20, y + 4, x + 20, y + 46], fill=_hex("142b52"))
    d.ellipse([x + 7, y + 8, x + 14, y + 15], fill=_hex("fff4cf"))
    d.polygon([(x - 20, y + 46), (x - 20, y + 36), (x - 8, y + 32), (x + 6, y + 37), (x + 20, y + 33), (x + 20, y + 46)], fill=_hex("dfe9f4"))
    d.rectangle([x - 14, y + 27, x - 5, y + 35], fill=_hex("5a3224"))
    d.polygon([(x - 16, y + 27), (x - 10, y + 21), (x - 3, y + 27)], fill=_hex("f2f6fb"))
    d.rectangle([x - 11, y + 30, x - 9, y + 32], fill=_hex("ffd23f"))
    for i in range(26):
        h = hashlib.sha256(f"snow{i}".encode()).digest()
        _dots(d, [(x - 19 + h[0] % 39, y + 5 + h[1] % 34)], _hex("ffffff"))
    d.rectangle([x - 1, y + 4, x + 1, y + 46], fill=_hex("ead9b4"))
    d.rectangle([x - 20, y + 23, x + 20, y + 25], fill=_hex("ead9b4"))
    d.rectangle([x - 28, y + 50, x + 28, y + 54], fill=_hex("ead9b4"), outline=OUT)


def _ship(d, x, y):
    """HMS Victory over the wainscot, in a gilt frame."""
    d.rectangle([x - 28, y, x + 28, y + 42], fill=_hex("c08f34"), outline=OUT)
    d.rectangle([x - 26, y + 2, x + 26, y + 40], fill=_hex("f0cb62"))
    d.rectangle([x - 24, y + 4, x + 24, y + 38], fill=_hex("e7b98a"), outline=_hex("7a551a"))
    d.rectangle([x - 23, y + 5, x + 23, y + 14], fill=_hex("9fb9cc"))
    d.rectangle([x - 23, y + 31, x + 23, y + 37], fill=_hex("2f6272"))
    for dx in range(-22, 22, 6):
        d.line([x + dx, y + 33 + (dx // 6) % 2 * 2, x + dx + 2, y + 33 + (dx // 6) % 2 * 2], fill=_hex("8fc0c8"))
    for dx, h in ((-10, 16), (0, 20), (10, 16)):
        d.line([x + dx, y + 27, x + dx, y + 27 - h], fill=_hex("3d2412"))
        for k in range(3):
            w = 4 - (k == 2)
            yy = y + 23 - k * 5 - (2 if dx == 0 else 0)
            d.rectangle([x + dx - w, yy - 3, x + dx + w, yy], fill=_hex("fbf3df"), outline=_hex("b9a98c"))
    d.polygon([(x - 18, y + 25), (x + 17, y + 25), (x + 14, y + 32), (x - 14, y + 32)], fill=_hex("26181a"))
    d.line([x - 16, y + 27, x + 15, y + 27], fill=_hex("f0cb62"))
    d.line([x - 15, y + 30, x + 14, y + 30], fill=_hex("f0cb62"))
    d.line([x + 17, y + 25, x + 22, y + 21], fill=_hex("3d2412"))


def _garland(d):
    """Paper chains swagged across the ceiling, each link its own colour."""
    cols = [c for c, _ in CROWNS]
    i = 0
    for x0, x1, drop in ((0, 160, 15), (160, 320, 11), (320, 480, 15)):
        for x in range(x0, x1, 7):
            t = (x + 3 - x0) / (x1 - x0)
            y = 2 + round(drop * 4 * t * (1 - t))
            c = cols[i % len(cols)]
            d.ellipse([x, y, x + 7, y + 5], outline=c)
            d.line([x + 2, y + 5, x + 5, y + 5], fill=_shade(c, .7))
            i += 1
        d.rectangle([x0 - 1, 0, x0 + 1, 3], fill=GOLD)


def _room(h: int) -> Image.Image:
    img = Image.new("RGB", (W, h), _hex("8a5630"))
    d = ImageDraw.Draw(img)
    wall, wall_lo, wall_hi = _hex("1d4a3c"), _hex("184034"), _hex("28604e")
    d.rectangle([0, 0, W, 84], fill=wall)
    for x in range(0, W, 12):                       # striped paper with a small gilt-green sprig
        d.rectangle([x, 0, x + 5, 84], fill=wall_lo)
        for y in range((x // 12 % 2) * 8 + 4, 84, 16):
            _dots(d, [(x + 8, y), (x + 7, y + 1), (x + 9, y + 1), (x + 8, y + 2), (x + 8, y + 3)], wall_hi)
    d.rectangle([0, 82, W, 104], fill=_hex("4a2a18"))    # wainscot
    d.line([0, 82, W, 82], fill=_hex("8a5a34"))
    d.line([0, 83, W, 83], fill=_hex("6d4225"))
    for x in range(4, W, 34):
        d.rectangle([x, 87, x + 28, 100], fill=_hex("3d2113"), outline=_hex("2b160d"))
        d.line([x, 100, x + 28, 100], fill=_hex("6d4225"))
        d.line([x + 28, 87, x + 28, 100], fill=_hex("6d4225"))
    d.rectangle([0, 103, W, 105], fill=_hex("24120b"))
    for r, y in enumerate(range(106, h, 11)):        # boards
        d.rectangle([0, y, W, y + 10], fill=_hex(("8a5630", "835029", "915c35")[r * 7 % 3]))
        d.line([0, y + 10, W, y + 10], fill=_hex("5f3719"))
        for k in range(4):
            x = (r * 97 + k * 131) % W
            d.line([x, y, x, y + 9], fill=_hex("5f3719"))
            d.line([(x + 40) % W, y + 4, (x + 40) % W + 16, y + 4], fill=_hex("7a4a26"))
    _window(d, 128, 22)
    _ship(d, 352, 30)
    _tree(d, 52, 112)
    _fireplace(d, 428, 106)
    _garland(d)
    return img


def _title(d, year: int):
    f = ImageFont.truetype(os.path.join(os.path.dirname(_font_path("tiny")), "Jacquard12.ttf"), 21)
    d.fontmode = "1"
    for s, y in (("Christmas", 22), ("Dinner", 42)):
        x = W // 2 - round(f.getlength(s) / 2)
        d.text((x + 1, y + 1), s, font=f, fill=_hex("0d2a20"))
        d.text((x, y), s, font=f, fill=GOLD)
    s = f"UK Place, {year}"
    _text(d, W // 2 - round(text_width(s, "tiny", 8) / 2), 66, s, _hex("b9d3b4"))


# --- the tables -------------------------------------------------------------------------------------------------

def _table(d, t: int, y: int):
    x0, x1, y1 = 8, W - 9, y + TABLE_D
    kind = 0 if t == 0 else 1 + (t - 1) % 4
    d.rectangle([x0 + 4, y1 + 14, x1 - 4, y1 + 22], fill=_hex("5a3519"))          # its shadow on the boards
    leg = ("5b3319", "6d4225", "2c3138", "e4e8e2", "a9b1b8")[kind]
    for lx in (x0 + 8, x1 - 14):
        d.rectangle([lx, y1 + 8, lx + 6, y1 + 26], fill=_hex(leg), outline=OUT)
    if kind == 0:                                   # white linen with a holly-red runner
        d.rectangle([x0, y, x1, y1 + 13], fill=_hex("fbf6ea"), outline=OUT)
        d.rectangle([x0 + 1, y1, x1 - 1, y1 + 12], fill=_hex("ddd3bf"))
        for x in range(x0 + 6, x1 - 2, 12):
            d.line([x, y1 + 2, x, y1 + 11], fill=_hex("c5b99f"))
        for x in range(x0 + 1, x1 - 2, 6):          # lace hem
            _dots(d, [(x + 1, y1 + 12), (x + 2, y1 + 12), (x + 3, y1 + 12)], OUT)
        d.rectangle([x0 + 1, y + 25, x1 - 1, y + 37], fill=_hex("b3202e"))
        d.line([x0 + 1, y + 26, x1 - 1, y + 26], fill=GOLD)
        d.line([x0 + 1, y + 36, x1 - 1, y + 36], fill=GOLD)
    elif kind == 1:                                 # the kitchen table, in gingham
        d.rectangle([x0, y, x1, y1 + 10], fill=_hex("f6ecd4"), outline=OUT)
        for gy in range(y + 1, y1 + 9, 6):
            for gx in range(x0 + 1, x1, 6):
                a, b = (gx // 6) % 2, ((gy - y) // 6) % 2
                if a or b:
                    d.rectangle([gx, gy, min(gx + 5, x1 - 1), min(gy + 5, y1 + 9)], fill=_hex("4f8f5f" if a and b else "a9cba6"))
        d.rectangle([x0 + 1, y1, x1 - 1, y1], fill=_hex("35694a"))
    elif kind == 2:                                 # ping pong: blue, white lines, a net
        d.rectangle([x0, y, x1, y1 + 6], fill=_hex("17508a"), outline=OUT)
        d.rectangle([x0 + 1, y1, x1 - 1, y1 + 5], fill=_hex("0e3663"))
        d.rectangle([x0 + 3, y + 3, x1 - 3, y1 - 3], outline=_hex("f2f6fb"))
        d.line([x0 + 3, y + TABLE_D // 2, x1 - 3, y + TABLE_D // 2], fill=_hex("f2f6fb"))
        for ny in range(y - 5, y1 + 1):
            _dots(d, [(W // 2 - 1 + k, ny) for k in range(3) if (ny + k) % 2], _hex("f2f6fb"))
        d.line([W // 2, y - 7, W // 2, y1 + 4], fill=_hex("cfd8e2"))
    elif kind == 3:                                 # white plastic garden table, slatted
        d.rounded_rectangle([x0, y, x1, y1 + 7], 5, fill=_hex("eef1ea"), outline=OUT)
        for sy in range(y + 7, y1, 9):
            d.line([x0 + 4, sy, x1 - 4, sy], fill=_hex("b7c0b4"))
            d.line([x0 + 4, sy + 1, x1 - 4, sy + 1], fill=_hex("d3dad0"))
        d.line([x0 + 4, y1, x1 - 4, y1], fill=_hex("b7c0b4"))
        _oval(d, W // 2, y + TABLE_D // 2, 5, 3, _hex("6b7a6a"))
    else:                                           # a pasting table: bare ply under wrapping paper
        d.rectangle([x0, y, x1, y1 + 6], fill=_hex("d9b27a"), outline=OUT)
        d.rectangle([x0 + 1, y1, x1 - 1, y1 + 5], fill=_hex("a77c45"))
        d.rectangle([x0 + 10, y + 3, x1 - 10, y1 - 3], fill=_hex("c4313f"))
        for r, sy in enumerate(range(y + 8, y1 - 6, 9)):
            for sx in range(x0 + 16 + (r % 2) * 8, x1 - 14, 16):
                _dots(d, [(sx, sy), (sx - 1, sy), (sx + 1, sy), (sx, sy - 1), (sx, sy + 1)], _hex("f6ecd4"))


def _centrepieces(d, t: int, y: int, lit: bool = True):
    """Candles, holly and crackers down the middle of a table, between the two rows of dishes. The page lights its own
    candles, so it asks for them unlit."""
    my = y + 31
    for i, x in enumerate(range(26, W - 20, 22)):
        if abs(x - W // 2) < 30 and t == 0:
            continue
        if i % 4 == 0:
            d.rectangle([x - 3, my + 1, x + 3, my + 3], fill=GOLD, outline=OUT)
            d.rectangle([x - 1, my - 8, x + 1, my + 1], fill=_hex("fbf3df"))
            d.line([x + 1, my - 8, x + 1, my], fill=_hex("d8c9a4"))
            if lit:
                _sprite(d, x - 1, my - 13, (".y.", "yyy", "ywy", ".y."), {"y": _hex("ffb52e"), "w": _hex("ffffff")})
        elif i % 4 == 2:
            _sprite(d, x - 7, my - 3, ("..gg...gg..g...", ".gggg.ggggggg..", "ggGgggrrggGggg.", ".gggggrrgggg...", "..gg...gg..g..."),
                    {"g": _hex("2f9a48"), "G": _hex("1a6330"), "r": _hex("ff3b4e")})
        else:
            c, lo = CROWNS[(i * 3 + t) % len(CROWNS)]
            _sprite(d, x - 8, my - 3, ("c..............c", "cc.yccccccccy.cc", ".ccyccwccwccycc.", ".ccyccccccccycc.", "ll.yllllllllyl.l", "l..............l"),
                    {"c": c, "l": lo, "y": GOLD, "w": _hex("ffffff")})


# --- the people -------------------------------------------------------------------------------------------------

def _head_mask() -> Image.Image:
    m = Image.new("L", (HEAD, HEAD), 0)
    ImageDraw.Draw(m).ellipse([0, 0, HEAD - 1, HEAD - 1], fill=255)
    return m


def _crown(d, x, y, col, lo):
    """A paper crown, its band sitting on y."""
    for k in range(-11, 12):
        peak = 7 - abs((k + 11) % 6 - 3) * 2                      # four points and two half points
        h = 3 + max(0, peak)
        d.line([x + k, y - h, x + k, y], fill=col)
        _dots(d, [(x + k, y - h - 1)], OUT)
    d.line([x - 11, y, x + 11, y], fill=lo)
    d.line([x - 12, y - 4, x - 12, y], fill=OUT)
    d.line([x + 12, y - 4, x + 12, y], fill=OUT)
    for k in (-5, 1, 7):                                          # the folds
        d.line([x + k, y - 3, x + k, y - 1], fill=lo)


def _santa_hat(d, x, y):
    d.polygon([(x - 12, y - 1), (x - 8, y - 9), (x + 2, y - 14), (x + 13, y - 11), (x + 17, y - 3), (x + 12, y - 6), (x + 11, y - 1)],
              fill=_hex("d0202f"), outline=OUT)
    d.line([x - 6, y - 8, x + 1, y - 12], fill=_hex("f0606a"))
    d.rounded_rectangle([x - 14, y - 3, x + 13, y + 2], 2, fill=_hex("fbf7ee"), outline=OUT)
    _oval(d, x + 17, y - 1, 3, 3, _hex("fbf7ee"))


def _body(d, x, y, col, trim, pattern: int):
    """Head-on shoulders in a Christmas jumper, from y down 17 pixels."""
    d.rounded_rectangle([x - 18, y, x + 18, y + 24], 8, fill=col, outline=OUT)
    lo = _shade(col, .72)
    d.line([x - 11, y + 9, x - 11, y + 17], fill=lo)              # sleeves
    d.line([x + 11, y + 9, x + 11, y + 17], fill=lo)
    if pattern == 0:                                              # fair isle bands
        for k in range(-9, 10):
            _dots(d, [(x + k, y + 9 + (k % 2)), (x + k, y + 13)], trim)
    elif pattern == 1:                                            # one big snowflake
        _sprite(d, x - 4, y + 7, ("..t.t.t..", "...ttt...", "t.t.t.t.t", ".ttttttt.", "t.t.t.t.t", "...ttt...", "..t.t.t.."), {"t": trim})
    elif pattern == 2:                                            # stripes
        for k in (8, 11, 14):
            d.line([x - 9, y + k, x + 9, y + k], fill=trim)
    else:                                                         # a tree with a star
        _sprite(d, x - 3, y + 6, ("...y...", "...g...", "..ggg..", "...g...", ".ggggg.", "..ggg..", "ggggggg", "...b..."),
                {"y": GOLD, "g": trim, "b": trim})


def _chair_back(d, x, y, t: int):
    """The back of an empty chair on the far side."""
    c = _hex(("6b3a1c", "7a4a26", "59626c", "cfd6cc", "8b949c")[0 if t == 0 else 1 + (t - 1) % 4])
    d.rounded_rectangle([x - 13, y - 26, x + 13, y + 1], 3, fill=c, outline=OUT)
    d.rectangle([x - 9, y - 21, x + 9, y], fill=_shade(c, .55))
    for k in (-5, 0, 5):
        d.line([x + k, y - 21, x + k, y], fill=c, width=2)


def _chair_front(d, x, y, t: int, legs: bool = True):
    """A near-side chair, seen from behind: y is the top rail."""
    c = _hex(("7a4522", "8a5830", "6a747e", "dfe5dc", "9aa3ab")[0 if t == 0 else 1 + (t - 1) % 4])
    lo = _shade(c, .65)
    for s in (-16, 14):
        d.rectangle([x + s, y + 2, x + s + 2, y + 28], fill=lo, outline=OUT)
    for k in (-9, -3, 3, 9):
        d.line([x + k, y + 5, x + k, y + 18], fill=c, width=2)
    d.rectangle([x - 15, y + 17, x + 15, y + 20], fill=c, outline=OUT)
    d.rounded_rectangle([x - 18, y, x + 18, y + 6], 2, fill=c, outline=OUT)
    d.line([x - 16, y + 1, x + 16, y + 1], fill=_shade(c, 1.3))


def _face(img, d, face, x, top):
    d.ellipse([x - 15, top - 1, x + 14, top + HEAD], fill=OUT)
    f = face if face is not None else _gingerbread()
    img.paste(f, (x - HEAD // 2, top), _head_mask())


def _gingerbread() -> Image.Image:
    """The face someone gets when their picture can't be fetched."""
    img = Image.new("RGB", (HEAD, HEAD), _hex("b06a33"))
    d = ImageDraw.Draw(img)
    for x in (9, 17):
        d.rectangle([x, 11, x + 2, 13], fill=_hex("fbf3df"))
    d.arc([8, 11, 19, 21], 20, 160, fill=_hex("fbf3df"))
    return img


def shrink_face(raw: bytes) -> Image.Image:
    """A Discord picture as a HEAD-sized pixel head (an animated one's first frame)."""
    with Image.open(io.BytesIO(raw)) as im:
        im.seek(0)
        rgba = im.convert("RGBA")
    base = Image.new("RGBA", rgba.size, _hex("e9e2d2") + (255,))
    base.alpha_composite(rgba)
    return base.convert("RGB").resize((HEAD, HEAD), Image.LANCZOS)


def _person(img, d, uid, face, x, top, vic=False):
    """Head at `top`, shoulders below it."""
    if vic:
        _body(d, x, top + HEAD - 5, _hex("1b2a4a"), GOLD, 2)      # the admiral's coat
        _face(img, d, face, x, top)
        _santa_hat(d, x, top + 5)
        return
    col, trim = JUMPERS[_pick(uid, "jumper", len(JUMPERS))]
    _body(d, x, top + HEAD - 5, col, trim, _pick(uid, "pattern", 4))
    _face(img, d, face, x, top)
    _crown(d, x, top + 5, *CROWNS[_pick(uid, "crown", len(CROWNS))])


# --- place cards ------------------------------------------------------------------------------------------------

def tag_lines(name: str) -> list[str]:
    """A name on a place card: one line if it fits, else two, broken at a space, else where a new word starts
    (HadiHolidays, some_name), else in the middle."""
    room = TAG_W - 4
    if text_width(name, "tiny", 8) <= room:
        return [name]
    words, first = name.split(" "), ""
    while words and text_width((first + " " + words[0]).strip(), "tiny", 8) <= room:
        first = (first + " " + words.pop(0)).strip()
    if first:
        return [first, fit(" ".join(words), "tiny", 8, room)]
    fits = [i for i in range(1, len(name)) if text_width(name[:i], "tiny", 8) <= room]
    whole = [i for i in fits if text_width(name[i:], "tiny", 8) <= room]      # both halves fit
    joins = [i for i in whole if name[i - 1] in "_-." or (name[i].isupper() and not name[i - 1].isupper())]
    if joins or whole:
        cut = min(joins or whole, key=lambda i: abs(i - len(name) / 2))
    else:
        cut = max((i for i in fits if i > 2 and name[i - 1] in "_-."), default=fits[-1])
    return [name[:cut], fit(name[cut:], "tiny", 8, room)]


def _tag(d, x, y, name, up: bool, mine: bool = False):
    """A place card centred on x: its bottom edge at y (up) or its top edge there."""
    lines = tag_lines(name)
    w = math.ceil(max(text_width(s, "tiny", 8) for s in lines)) + 5
    h = 8 * len(lines) + 3
    x0, y0 = x - w // 2, y - h if up else y
    d.rectangle([x0, y0 + 1, x0 + w, y0 + h + 1], fill=OUT)
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=MARKER if mine else CARD, outline=MARKER_EDGE if mine else CARD_EDGE)
    for i, s in enumerate(lines):
        _text(d, x0 + 3 + (w - 5 - math.ceil(text_width(s, "tiny", 8))) // 2, y0 + 1 + i * 8, s, INK)


def _tag_spot(seat: dict) -> tuple[int, int, bool]:
    ty = TOP + seat["table"] * TABLE_H
    return (seat["x"], ty - 46, True) if seat["side"] == "back" else (seat["x"], ty + 97, False)


# --- the whole thing --------------------------------------------------------------------------------------------

def draw(people: list, vic_face=None, year: Optional[int] = None) -> Image.Image:
    """The dinner on the grid. people: [{id, name, face}] in seat order, None for an empty chair;
    face is a HEAD-sized image, or None for one that couldn't be fetched."""
    n = tables_for(len(people))
    h = _height(n)
    img = _room(h)
    d = ImageDraw.Draw(img)
    _title(d, int(year or adv.year()))
    chairs = seats(n)
    taken = {i: p for i, p in enumerate(people[:len(chairs)]) if p}
    for t in range(n):
        ty = TOP + t * TABLE_H
        mine = [(i, c) for i, c in enumerate(chairs) if c["table"] == t]
        for i, c in mine:
            if c["side"] == "back":
                if i in taken:
                    _person(img, d, taken[i]["id"], taken[i].get("face"), c["x"], ty - 38)
                else:
                    _chair_back(d, c["x"], ty, t)
        if t == 0:
            _person(img, d, 0, vic_face, W // 2, ty - 38, vic=True)
        _table(d, t, ty)
        _centrepieces(d, t, ty)
        for i, c in mine:
            y = ty + (13 if c["side"] == "back" else 46)
            if i in taken:
                DISHES[i % len(DISHES)][1](d, c["x"], y)
            else:
                _setting(d, c["x"], y - 2)
        if t == 0:
            _turkey(d, W // 2, ty + 19)
        for i, c in mine:
            if c["side"] == "front":
                if i in taken:
                    _person(img, d, taken[i]["id"], taken[i].get("face"), c["x"], ty + 63)
                _chair_front(d, c["x"], ty + 95, t)
        for i, c in mine:
            if i in taken:
                x, y, up = _tag_spot(c)
                _tag(d, x, y, taken[i]["name"], up)
        if t == 0:
            _tag(d, W // 2, ty - 52, "Vic", True)
    more = len(people) - len(chairs)
    if more > 0:
        s = f"+{more:,} more in the kitchen"
        w = math.ceil(text_width(s, "tiny", 8))
        d.rectangle([W // 2 - w // 2 - 4, h - 13, W // 2 + w // 2 + 4, h - 2], fill=CARD, outline=CARD_EDGE)
        _text(d, W // 2 - w // 2, h - 12, s, INK)
    return img


def mark(grid: Image.Image, people: list, user_id: int) -> bytes:
    """The shared picture with this viewer's place card in yellow, at full size as a PNG."""
    img = grid.copy()
    chairs = seats(tables_for(len(people)))
    for p, c in zip(people, chairs):
        if p and p["id"] == int(user_id):
            x, y, up = _tag_spot(c)
            _tag(ImageDraw.Draw(img), x, y, p["name"], up, mine=True)
    out = io.BytesIO()
    img = img.quantize(256, dither=Image.Dither.NONE) if (img.getcolors(256) is not None) else img
    img.resize((img.width * SCALE, img.height * SCALE), Image.NEAREST).save(out, format="PNG")
    return out.getvalue()


# ---------------------------------------------------------------------------
# Faces and caching
# ---------------------------------------------------------------------------

_lock = asyncio.Lock()
_faces: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_shared: "OrderedDict[tuple, Image.Image]" = OrderedDict()       # the latest pictures, by guest list
_viewers: "OrderedDict[tuple, bytes]" = OrderedDict()


def _keep(cache: OrderedDict, key, value, most: int) -> None:
    cache[key] = value
    while len(cache) > most:
        cache.popitem(last=False)


def _face_key(user) -> tuple:
    asset = getattr(user, "display_avatar", None)
    return int(getattr(user, "id", 0) or 0), str(getattr(asset, "url", "") or "")


async def _fetch_face(user, sem: asyncio.Semaphore) -> Optional[Image.Image]:
    """Someone's Discord picture as a head, or None when it can't be fetched just now."""
    key = _face_key(user)
    if key in _faces:
        _faces.move_to_end(key)
        return _faces[key]
    async with sem:
        try:
            asset = user.display_avatar.replace(size=128, format="png", static_format="png")
            raw = await asyncio.wait_for(asset.read(), 10)
            face = await asyncio.to_thread(shrink_face, raw)
        except Exception:
            log.info("advent dinner: no picture for %s", key[0])
            return None
    _keep(_faces, key, face, FACES)
    return face


def table_for(client, day: int) -> tuple[tuple, list, object]:
    """(what the picture depends on, the guests in seat order, Vic)"""
    people = guests(client, day)
    vic = getattr(_guild(client), "me", None) or getattr(client, "user", None)
    return (day, _face_key(vic), tuple(p and (p["name"], _face_key(p["member"])) for p in people)), people, vic


async def fetch_faces(people: list, vic) -> tuple[Optional[Image.Image], bool]:
    """Put a face on everyone sitting down. Returns Vic's, and whether every one of them came."""
    sem = asyncio.Semaphore(8)
    sat = [p for p in people[:CAPACITY] if p]
    faces = await asyncio.gather(_fetch_face(vic, sem), *(_fetch_face(p["member"], sem) for p in sat))
    for p, face in zip(sat, faces[1:]):
        p["face"] = face
    return faces[0], all(f is not None for f in faces)


async def render_png(client, user_id: int, day: int) -> bytes:
    """The dinner as this viewer sees it, with their own place card in yellow."""
    uid = int(user_id)
    async with _lock:
        key, people, vic = table_for(client, day)
        if (key, uid) in _viewers:
            _viewers.move_to_end((key, uid))
            return _viewers[(key, uid)]
        grid, whole = _shared.get(key), True
        if grid is None:
            vic_face, whole = await fetch_faces(people, vic)
            grid = await asyncio.to_thread(draw, people, vic_face)      # one that's missing a face is drawn again next time
            if whole:
                _keep(_shared, key, grid, 2)
        png = await asyncio.to_thread(mark, grid, people, uid)
        if whole:
            _keep(_viewers, (key, uid), png, VIEWER_CACHE)
        return png


# ---------------------------------------------------------------------------
# The door
# ---------------------------------------------------------------------------

def view(user_id: int, day: int) -> dict:
    """What the activity's window shows beside the picture (/advent/dinner/<day>): their table, their dish, where
    their place card is and how many are there."""
    return seating(_seated(adv.load_state(), day), int(user_id))


async def grant(client, user_id: int, day: int):
    """Make the guest list if this is the first look at it, and give them a chair if they haven't got one."""
    from lib.features.advent_rewards import Grant
    uid = int(user_id)
    guild = _guild(client)
    async with adv._open_lock:
        state = adv.load_state()
        ids = _seated(state, day)
        if not ids or adv.is_test():
            members = [guild.get_member(u) for u in regulars(adv.load_state(adv.MODE_LIVE), day)]
            ids = [int(m.id) for m in members if m is not None and not getattr(m, "bot", False)]
        if uid not in ids:
            ids.append(uid)
        if ids != _seated(state, day):
            state.setdefault("dinner", {})[str(day)] = ids
            adv.save_state(state)
    v = view(uid, day)
    text = (f"Merry Christmas. You're at **{v['table']}**, and you brought {v['dish']}." if "table" in v
            else "Merry Christmas. The tables are full, so you're eating in the kitchen.")
    if adv.is_test():
        text += " Test mode, though this door gives nothing either way."
    return Grant(text, data=v)
