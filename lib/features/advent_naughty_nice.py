"""Advent door "naughty_nice": Santa's list (Owen, 8 Dec 2026; door 24). "a naughty or nice list - which shows everyone
who has opened the advent calendar so far over the month. even if just one day. it should 'randomly' place each
person on either the naughty or nice list".

  who's on it   everyone who has opened at least one window this year in live mode (the live state file), so it grows
                through the day as people open door 24 itself. Test-mode opens never count. Anyone no longer in the
                server, and bots, are left off.
  which list    list_for(): "random" but fixed. A hash of (ADVENT_NAUGHTY_NICE_SALT, the year, their id), so a
                person never flips between looks, and it comes out about half and half. Nothing they did is read:
                it's a joke. move() puts someone on the other list by hand (moves.json), for anyone who
                talks Vic round in chat.
  the picture   a pixel-art scroll in the museum door's style (lib/features/advent_museum.py: the same three pixel
                faces, laid out on a 400-wide grid and shown at SCALE times with hard pixels). Two columns, Naughty
                and Nice, names A to Z. It sizes itself to the list: big type in one column for a handful of
                names, down to small type in three columns a side for a few hundred; past MAX_ROWS rows a side
                the last line says "+N more" (at about 380 names in all).
  caching       one shared picture, kept in ADVENT_DIR/naughty_nice (list.png, list.json with where each name sits).
                It's redrawn when the list has changed and the picture is REFRESH_SECS (ADVENT_NAUGHTY_NICE_REFRESH_SECS,
                5 minutes) old, or straight away (at most once every MIN_GAP seconds) when someone asks who isn't on
                it yet, so a new opener always sees their own name. Each viewer's copy is that picture with their
                name marked with a highlighter and "You're on the nice list" written in the band at the top, done in
                PIL (no browser), kept for a few viewers in memory.

No UKPence, no roles, nothing posted. Test mode changes nothing: the list is still the live one, and a tester who
has never opened a live window sees which list they'd be on.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import logging
import math
import os
import re
import time
import unicodedata
from collections import OrderedDict
from typing import Optional

import config
from lib.features import advent as adv

log = logging.getLogger(__name__)

KIND = "naughty_nice"
NAUGHTY, NICE = "naughty", "nice"
LIST_NAMES = {NAUGHTY: "naughty", NICE: "nice"}

GRID_W = 400                 # the scroll is laid out on a grid this wide, shown at SCALE times
SCALE = 4
MIN_H = 200
NAMES_Y = 104                # where the first name sits
FOOT = 46                    # below the last name: the footnote, the seal and the bottom rod
SIDE_X = {NAUGHTY: 44, NICE: 208}
SIDE_W = 148
NAME_LEN = 32
MIN_GAP = 15                 # a missing viewer can force a redraw at most this often (seconds)
VIEWER_CACHE = 48            # viewers' marked-up copies kept in memory

# (name, face, font size, line height, columns a side, the most rows before moving on to the next)
# Big type in one column reads best and keeps names whole; small type in two columns next (a name cut at about 13
# characters); three columns only for a few hundred (cut at about 9).
TIERS = (
    ("large", "jersey", 18.6667, 13, 1, 30),
    ("small2", "tiny", 8, 10, 2, 50),
    ("small3", "tiny", 8, 10, 3, 64),
)
MAX_ROWS = TIERS[-1][5]

PAPER = (0xEF, 0xE3, 0xC4)
INK = "#2a221c"
INK_RGB = (0x2A, 0x22, 0x1C)
LIST_INK = {NAUGHTY: "#8e1320", NICE: "#1f5a2e"}
MARKER = (0xF6, 0xD8, 0x5A)  # the highlighter on the viewer's own name
BAND_Y, BAND_H = 52, 14      # the strip under the title where the viewer's line is written


# ---------------------------------------------------------------------------
# Who's on it, and which list (pure; tested in tests/test_advent.py)
# ---------------------------------------------------------------------------

def salt() -> str:
    return str(getattr(config, "ADVENT_NAUGHTY_NICE_SALT", "") or "santa")


def refresh_secs() -> int:
    return max(MIN_GAP, int(getattr(config, "ADVENT_NAUGHTY_NICE_REFRESH_SECS", 300) or 300))


def _moves_path() -> str:
    return os.path.join(_nn_dir(), "moves.json")


def moves(cal_year: Optional[int] = None) -> dict:
    """Who Vic has moved by hand this year: {user id: "naughty" or "nice"}. No file, or a bad one, is nobody."""
    try:
        with open(_moves_path(), encoding="utf-8") as f:
            mine = json.load(f).get(str(int(cal_year or adv.year())), {})
        return {uid: m["side"] for uid, m in mine.items() if m.get("side") in LIST_NAMES}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {}


def move(user_id: int, side: str, why: str = "") -> None:
    """Put someone on the other list (Oggers, 24 Dec 2026: people can talk Vic into it). It shows the next time anyone
    opens the door; moving them back to where the hash had them works the same way."""
    if side not in LIST_NAMES:
        raise ValueError(side)
    try:
        with open(_moves_path(), encoding="utf-8") as f:
            years = json.load(f)
    except (OSError, ValueError):
        years = {}
    years.setdefault(str(adv.year()), {})[str(int(user_id))] = {"side": side, "why": why, "at": int(time.time())}
    os.makedirs(_nn_dir(), exist_ok=True)
    tmp = _moves_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(years, f, indent=1)
    os.replace(tmp, _moves_path())


def moved_since(built: float) -> bool:
    try:
        return os.path.getmtime(_moves_path()) > float(built or 0)
    except OSError:
        return False


def list_for(user_id: int, cal_year: Optional[int] = None) -> str:
    """Naughty or nice: where Vic moved them, or else fixed for a person and a year, about half and half, from nothing
    they did."""
    y = int(cal_year or adv.year())
    moved = moves(y).get(str(int(user_id)))
    if moved:
        return moved
    h = hashlib.sha256(f"{salt()}:{y}:{int(user_id)}".encode()).digest()
    return NAUGHTY if h[0] & 1 else NICE


def opener_ids(state: dict) -> list[int]:
    """Everyone with at least one window opened in this (live) state."""
    return sorted(int(uid) for uid, mine in (state.get("opens") or {}).items() if mine)


def _face_has(ch: str, face: str, size: float) -> bool:
    """Whether a pixel face has its own shape for this character, rather than its "missing" box."""
    f = _font(face, size)
    if f is None:
        return True
    shape = lambda c: (f.getmask(c).size, bytes(f.getmask(c)))
    return shape(ch) != shape("\u0378")            # U+0378 is unassigned, so it always draws the box


def drawable(s: str) -> str:
    """A name in characters the scroll can draw. Fancy lettering (the bold gothic, script and full-width alphabets)
    becomes the plain letters it stands for, and stray letters from scripts the pixel faces don't cover are left out;
    both came out as rows of boxes. A name that's all in such a script is kept, for the system fonts to try."""
    s = unicodedata.normalize("NFKC", s)
    kept = "".join(ch for ch in s if ord(ch) < 0x250 or unicodedata.category(ch)[0] not in "LM" or 0xFE00 <= ord(ch) <= 0xFE0F
                   or _face_has(ch, "tiny", 8) or _face_has(ch, "jersey", 18.6667))
    return kept if any(ch.isalnum() for ch in kept) else s


def clean_name(name) -> str:
    """One line, no control characters, only what the scroll can draw, at most NAME_LEN characters."""
    s = "".join(" " if ch.isspace() else ch for ch in drawable(str(name or "")) if ch.isspace() or unicodedata.category(ch)[0] != "C")
    s = " ".join(s.split())
    return s[:NAME_LEN] or "?"


def entries(client, state: Optional[dict] = None, cal_year: Optional[int] = None) -> list[dict]:
    """The list as it stands: [{id, name, side}] for every live opener still in the server (no bots), A to Z."""
    state = state if state is not None else adv.load_state(adv.MODE_LIVE)
    guild = client.get_guild(config.GUILD_ID) if client is not None else None
    if guild is None:
        return []
    out = []
    for uid in opener_ids(state):
        m = guild.get_member(uid)
        if m is None or getattr(m, "bot", False):
            continue
        name = clean_name(getattr(m, "display_name", None) or getattr(m, "name", None))
        out.append({"id": uid, "name": name, "side": list_for(uid, cal_year)})
    out.sort(key=lambda e: (e["name"].casefold(), e["id"]))
    return out


def list_key(es: list[dict]) -> str:
    raw = json.dumps([[e["id"], e["name"], e["side"]] for e in es], ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Layout (pure): which tier, where each name goes
# ---------------------------------------------------------------------------

_FONTS: dict = {}


def _font_path(face: str) -> str:
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "fonts")
    return os.path.join(root, "Jersey10.ttf" if face == "jersey" else "Tiny5.ttf")


def _font(face: str, size: float):
    key = (face, size)
    if key not in _FONTS:
        from PIL import ImageFont
        try:
            _FONTS[key] = ImageFont.truetype(_font_path(face), size)
        except OSError:
            _FONTS[key] = None
    return _FONTS[key]


def large_face_has(text: str) -> bool:
    """Jersey 10 is Latin only: Greek, Cyrillic, Arabic, CJK and the rest go in Tiny5 (as on the museum door).
    Emoji are fine either way (the page draws them as pictures)."""
    def other_script(o: int) -> bool:
        return (0x0370 <= o <= 0x1DFF) or (0x2E80 <= o <= 0xFFEF and not 0xFE00 <= o <= 0xFE0F)
    return not any(other_script(ord(ch)) for ch in text or "")


def text_width(text: str, face: str, size: float) -> float:
    f = _font(face, size)
    if f is None:
        return len(text) * size * 0.5
    try:
        return float(f.getlength(text))
    except Exception:
        return len(text) * size * 0.5


def fit(text: str, face: str, size: float, room: float) -> str:
    """The name, cut with "..." where it won't fit in `room` grid pixels."""
    if text_width(text, face, size) <= room:
        return text
    while text and text_width(text.rstrip() + "...", face, size) > room:
        text = text[:-1]
    return text.rstrip() + "..."


def pick_tier(n_side: int) -> tuple:
    for t in TIERS:
        if math.ceil(max(1, n_side) / t[4]) <= t[5]:
            return t
    return TIERS[-1]


def layout(es: list[dict]) -> dict:
    """Where everything goes, in grid pixels: {tier, height, rows, counts, items: [{id, side, x, y, w, h, text,
    face, size, line, more}]}. Names run down each column, then on to the next. A side with more names than its
    columns hold ends on a "+N more" line, and those names aren't drawn."""
    sides = {NAUGHTY: [e for e in es if e["side"] == NAUGHTY], NICE: [e for e in es if e["side"] == NICE]}
    tier = pick_tier(max(len(v) for v in sides.values()))
    _, face, size, line, cols, max_rows = tier
    col_w = SIDE_W // cols
    room = col_w - 5
    rows = max(1, max(math.ceil(len(v) / cols) for v in sides.values()))
    rows = min(rows, max_rows)
    cap = rows * cols
    items = []
    for side, people in sides.items():
        shown, more = people, 0
        if len(people) > cap:
            shown, more = people[:cap - 1], len(people) - (cap - 1)
        for i, e in enumerate(shown):
            c, r = divmod(i, rows)
            f, s = (face, size) if face == "tiny" or large_face_has(e["name"]) else ("tiny", 8)
            text = fit(e["name"], f, s, room)
            w = min(room, math.ceil(text_width(text, f, s)))
            items.append({"id": e["id"], "side": side, "x": SIDE_X[side] + c * col_w, "y": NAMES_Y + r * line,
                          "w": max(4, w), "h": line, "text": text, "face": f, "size": s, "more": False})
        if more:
            i = len(shown)
            c, r = divmod(i, rows)
            items.append({"id": None, "side": side, "x": SIDE_X[side] + c * col_w, "y": NAMES_Y + r * line,
                          "w": room, "h": line, "text": f"+{more:,} more", "face": face, "size": size, "more": True})
    height = max(MIN_H, NAMES_Y + rows * line + FOOT)
    return {"tier": tier[0], "height": height, "rows": rows, "cols": cols, "col_w": col_w,
            "counts": {k: len(v) for k, v in sides.items()}, "items": items}


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def _seal_circle(d: int) -> str:
    from lib.features.advent_museum import _pixel_circle
    return _pixel_circle(d)


def build_html(es: list[dict], lay: Optional[dict] = None, cal_year: Optional[int] = None) -> str:
    """The scroll as a GRID_W x height page where one CSS pixel is one pixel of the art, shown at SCALE times."""
    from lib.features.advent_museum import _fonts_css
    lay = lay or layout(es)
    y = int(cal_year or adv.year())
    H = lay["height"]
    names = []
    for it in lay["items"]:
        cls = "n " + ("j" if it["face"] == "jersey" else "t") + (" more" if it["more"] else "")
        names.append(f'<div class="{cls}" style="left:{it["x"]}px;top:{it["y"]}px;height:{it["h"]}px;'
                     f'line-height:{it["h"]}px">{esc(it["text"])}</div>')
    counts = lay["counts"]
    word = lambda n: f"{n:,} name{'' if n == 1 else 's'}"
    rule_bottom = NAMES_Y + lay["rows"] * (lay["items"][0]["h"] if lay["items"] else 13) - 2
    css = _CSS.replace("/*FONTS*/", _fonts_css()).replace("/*SEAL*/", _seal_circle(18))
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
{css}
.stage {{ width: {GRID_W * SCALE}px; height: {H * SCALE}px; }}
.sheet {{ height: {H}px; }}
.paper {{ height: {H - 24}px; }}
.rod.b {{ top: {H - 16}px; }}
.divide {{ height: {max(10, rule_bottom - 76)}px; }}
.seal {{ top: {H - 46}px; }}
</style></head>
<body>
<div class="stage"><div class="sheet">
  <div class="paper"></div>
  <div class="rod t"><i></i><b></b></div>
  <div class="rod b"><i></i><b></b></div>
  <div class="title">Santa's List</div>
  <div class="sub">Checked twice. UK Place, {y}</div>
  <div class="band"></div>
  <div class="head naughty">Naughty<span>{word(counts[NAUGHTY])}</span></div>
  <div class="head nice">Nice<span>{word(counts[NICE])}</span></div>
  <div class="divide"></div>
  {''.join(names)}
  <div class="seal"><i></i></div>
</div></div>
<script src="https://cdn.jsdelivr.net/npm/@twemoji/api@15.1.0/dist/twemoji.min.js" crossorigin="anonymous"></script>
<script>if (window.twemoji) twemoji.parse(document.body, {{folder: 'svg', ext: '.svg'}});</script>
</body></html>
"""


# A hanging scroll on a dark pine wall: two turned rods with gilt ends, aged edges, the title in Jacquard 12 (the
# museum's lettering), heads in Jersey 10, names in Jersey 10 or Tiny5 at their one-unit-one-pixel sizes.
_CSS = """
/*FONTS*/
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { background: #10291c; }
body { font-synthesis: none; -webkit-font-smoothing: none; }
.stage { overflow: hidden; }
.sheet { position: relative; width: 400px; overflow: hidden; transform: scale(4); transform-origin: 0 0;
  font-family: 'Tiny', sans-serif; font-size: 8px; line-height: 9px; color: #2a221c;
  background-color: #10291c;
  background-image: linear-gradient(45deg, #0c2216 25%, transparent 25%, transparent 75%, #0c2216 75%),
                    linear-gradient(45deg, #0c2216 25%, transparent 25%, transparent 75%, #0c2216 75%);
  background-size: 2px 2px; background-position: 0 0, 1px 1px; }
.paper { position: absolute; left: 30px; top: 12px; width: 340px; background: #efe3c4;
  box-shadow: inset 1px 0 0 #d9c79c, inset -1px 0 0 #d9c79c, inset 2px 0 0 #e6d6ae, inset -2px 0 0 #e6d6ae,
              inset 0 1px 0 #cdb98a, inset 0 -1px 0 #cdb98a, 2px 2px 0 #081a10; }
.rod { position: absolute; left: 22px; width: 356px; height: 8px; top: 8px; background: #6b4423;
  box-shadow: inset 0 1px 0 #9a6a3a, inset 0 2px 0 #84582e, inset 0 -1px 0 #3d2412, 0 1px 0 #081a10; }
.rod i, .rod b { position: absolute; top: -2px; width: 8px; height: 12px; background: #d7a941;
  box-shadow: inset 0 1px 0 #f6dd83, inset 0 -1px 0 #6e4a17, inset 1px 0 0 #a97a26, inset -1px 0 0 #a97a26; }
.rod i { left: -6px; } .rod b { right: -6px; }
.title { position: absolute; left: 30px; width: 340px; top: 22px; text-align: center; color: #7c1420;
  font-family: 'Jacquard', 'Jersey', serif; font-size: 21px; line-height: 17px; }
.sub { position: absolute; left: 30px; width: 340px; top: 41px; text-align: center; color: #7a6d58; }
.band { position: absolute; left: 60px; width: 280px; top: 52px; height: 14px; }
.head { position: absolute; top: 74px; width: 148px; font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px;
  line-height: 12px; padding-bottom: 3px; border-bottom: 1px solid #cdb98a; }
.head span { display: block; margin-top: 2px; font-family: 'Tiny', sans-serif; font-size: 8px; line-height: 9px; color: #7a6d58; }
.head.naughty { left: 44px; color: #8e1320; }
.head.nice { left: 208px; color: #1f5a2e; }
.divide { position: absolute; left: 199px; top: 76px; width: 1px; background: #d9c79c; }
.n { position: absolute; white-space: nowrap; overflow: hidden; color: #2a221c; }
.n.j { font-family: 'Jersey', 'Tiny', sans-serif; font-size: 18.6667px; }
.n.t { font-family: 'Tiny', sans-serif; font-size: 8px; }
.n.more { color: #7a6d58; }
.n img.emoji { width: 8px; height: 8px; vertical-align: -1px; }
.n.j img.emoji { width: 10px; height: 10px; vertical-align: -1px; }
.seal { position: absolute; left: 330px; width: 18px; height: 18px; background: #9c1c24; clip-path: /*SEAL*/;
  box-shadow: inset 2px 2px 0 #c23a3a, inset -2px -2px 0 #6a1118; text-align: center; }
.seal i { position: absolute; left: 3px; top: 3px; width: 1px; height: 1px; box-shadow: 5px 0px 0 #f0b0a4,6px 0px 0 #f0b0a4,4px 1px 0 #f0b0a4,7px 1px 0 #f0b0a4,5px 2px 0 #f0b0a4,6px 2px 0 #f0b0a4,2px 3px 0 #f0b0a4,3px 3px 0 #f0b0a4,4px 3px 0 #f0b0a4,5px 3px 0 #f0b0a4,6px 3px 0 #f0b0a4,7px 3px 0 #f0b0a4,8px 3px 0 #f0b0a4,9px 3px 0 #f0b0a4,5px 4px 0 #f0b0a4,6px 4px 0 #f0b0a4,5px 5px 0 #f0b0a4,6px 5px 0 #f0b0a4,5px 6px 0 #f0b0a4,6px 6px 0 #f0b0a4,5px 7px 0 #f0b0a4,6px 7px 0 #f0b0a4,1px 8px 0 #f0b0a4,5px 8px 0 #f0b0a4,6px 8px 0 #f0b0a4,10px 8px 0 #f0b0a4,1px 9px 0 #f0b0a4,2px 9px 0 #f0b0a4,5px 9px 0 #f0b0a4,6px 9px 0 #f0b0a4,9px 9px 0 #f0b0a4,10px 9px 0 #f0b0a4,2px 10px 0 #f0b0a4,3px 10px 0 #f0b0a4,4px 10px 0 #f0b0a4,5px 10px 0 #f0b0a4,6px 10px 0 #f0b0a4,7px 10px 0 #f0b0a4,8px 10px 0 #f0b0a4,9px 10px 0 #f0b0a4,4px 11px 0 #f0b0a4,5px 11px 0 #f0b0a4,6px 11px 0 #f0b0a4,7px 11px 0 #f0b0a4; }  /* a pixel anchor */
"""


# ---------------------------------------------------------------------------
# The viewer's copy: their name highlighted, their list written in the band (PIL, no browser)
# ---------------------------------------------------------------------------

def _band_text(img, text_parts: list[tuple[str, tuple]]) -> None:
    """Write [(text, rgb), ...] centred in the band, in Jersey 10 drawn at grid size and scaled up with hard pixels."""
    from PIL import Image, ImageDraw
    f = _font("jersey", 18.6667)
    if f is None:
        return
    full = "".join(t for t, _ in text_parts)
    total = math.ceil(f.getlength(full))
    bw, bh = total + 4, BAND_H + 4
    x0 = (GRID_W - total) // 2
    cx = 0
    for text, rgb in text_parts:
        mask = Image.new("L", (bw, bh), 0)
        d = ImageDraw.Draw(mask)
        d.fontmode = "1"
        d.text((cx, 0), text, font=f, fill=255)
        big = mask.resize((bw * SCALE, bh * SCALE), Image.NEAREST)
        solid = Image.new("RGB", big.size, rgb)
        img.paste(solid, (x0 * SCALE, (BAND_Y - 3) * SCALE), big)
        cx += f.getlength(text)


def mark(base_png: bytes, cell: Optional[list], side: str, listed: bool) -> bytes:
    """The shared picture with one viewer's name highlighted (cell = [x, y, w, h] in grid pixels, None when they
    aren't drawn on it) and their line in the band."""
    from PIL import Image, ImageChops
    with Image.open(io.BytesIO(base_png)) as im:
        img = im.convert("RGB")
    if cell:
        x, y, w, h = (int(v) for v in cell)
        box = ((x - 2) * SCALE, (y + 1) * SCALE, (x + w + 2) * SCALE, (y + h - 1) * SCALE)
        region = img.crop(box)
        diff = ImageChops.difference(region, Image.new("RGB", region.size, PAPER)).convert("L")
        paper = diff.point(lambda v: 255 if v < 40 else 0)
        region.paste(Image.new("RGB", region.size, MARKER), (0, 0), paper)
        img.paste(region, box[:2])
    lead = "You're on the " if listed else "You'd be on the "
    word = LIST_NAMES[side]
    _band_text(img, [(lead, INK_RGB), (word, _hex(LIST_INK[side])), (" list", INK_RGB)])
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=False)
    return out.getvalue()


def _hex(s: str) -> tuple:
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------------------
# Drawing and caching
# ---------------------------------------------------------------------------

def _nn_dir() -> str:
    return os.path.join(adv._dir(), "naughty_nice")


def _paths() -> tuple[str, str]:
    d = _nn_dir()
    return os.path.join(d, "list.png"), os.path.join(d, "list.json")


def _meta() -> Optional[dict]:
    png, meta = _paths()
    if not (os.path.exists(png) and os.path.exists(meta)):
        return None
    try:
        with open(meta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


_lock = asyncio.Lock()
_viewers: "OrderedDict[tuple, bytes]" = OrderedDict()


async def _draw(es: list[dict]) -> dict:
    """Draw the shared picture (headless Chrome) and keep it with where each name sits."""
    from lib.core.image_processing import screenshot_html
    lay = layout(es)
    page = build_html(es, lay)
    buf = await screenshot_html(page, size=(GRID_W * SCALE, min(lay["height"] * SCALE, 2400)), element_selector=".sheet")
    png = buf.getvalue()
    meta = {"key": list_key(es), "built": time.time(), "count": len(es), "tier": lay["tier"],
            "height": lay["height"], "cells": {str(it["id"]): [it["x"], it["y"], it["w"], it["h"]]
                                              for it in lay["items"] if it["id"] is not None}}
    os.makedirs(_nn_dir(), exist_ok=True)
    png_path, meta_path = _paths()
    tmp = png_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(png)
    os.replace(tmp, png_path)
    tmp = meta_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    os.replace(tmp, meta_path)
    _viewers.clear()
    log.info("advent naughty/nice: drew the list (%s names, %s, %s bytes)", len(es), lay["tier"], len(png))
    return meta


def needs_redraw(meta: Optional[dict], key: str, want: Optional[int], ids: set, now: float) -> tuple[bool, float]:
    """(redraw?, seconds to wait first). No picture yet: now. The list changed and the picture is REFRESH_SECS old:
    now. Someone on the list who isn't drawn on it yet asks: as soon as MIN_GAP has passed since the last one."""
    if meta is None:
        return True, 0.0
    if meta.get("key") == key:
        return False, 0.0
    age = now - float(meta.get("built") or 0)
    if want is not None and int(want) in ids and str(int(want)) not in (meta.get("cells") or {}):
        return True, max(0.0, MIN_GAP - age)
    return age >= refresh_secs(), 0.0


async def shared_png(client, want: Optional[int] = None) -> tuple[bytes, dict]:
    """The shared picture and its meta, redrawn first when needs_redraw says so."""
    async with _lock:
        es = entries(client)
        meta = _meta()
        redraw, wait = needs_redraw(meta, list_key(es), want, {e["id"] for e in es}, time.time())
        if meta and not redraw and meta.get("key") != list_key(es) and moved_since(meta.get("built")):
            redraw, wait = True, max(0.0, MIN_GAP - (time.time() - float(meta.get("built") or 0)))  # Vic moved someone
        if redraw and wait > 0:
            await asyncio.sleep(wait)
            es = entries(client)                  # whoever else opened meanwhile goes on too
        if redraw:
            meta = await _draw(es)
        with open(_paths()[0], "rb") as f:
            return f.read(), meta


async def render_png(client, user_id: int) -> bytes:
    """The list as this viewer sees it: their name highlighted (when it's on there) and their list in the band."""
    uid = int(user_id)
    base, meta = await shared_png(client, uid)
    cell = (meta.get("cells") or {}).get(str(uid))
    key = (meta.get("key"), meta.get("built"), uid)
    if key in _viewers:
        _viewers.move_to_end(key)
        return _viewers[key]
    png = await asyncio.to_thread(mark, base, cell, list_for(uid), cell is not None)
    _viewers[key] = png
    while len(_viewers) > VIEWER_CACHE:
        _viewers.popitem(last=False)
    return png


# ---------------------------------------------------------------------------
# The door
# ---------------------------------------------------------------------------

def view(user_id: int) -> dict:
    """What the activity's window shows (the picture comes from /advent/naughty-nice/<day>): their list, and whether
    their name's on it (they've opened a live window; a tester in test mode may not have)."""
    return {"list": list_for(user_id), "listed": int(user_id) in opener_ids(adv.load_state(adv.MODE_LIVE))}


def door_text(user_id: int, listed: bool, count: int) -> str:
    side = list_for(user_id)
    if listed:
        lead = f"Santa's checked his list twice. You're on the **{side}** list."
    else:
        lead = f"Santa's checked his list twice. You'd be on the **{side}** list."
    return lead


async def grant(client, user_id: int, day: int):
    from lib.features.advent_rewards import Grant
    uid = int(user_id)
    es = entries(client)
    listed = any(e["id"] == uid for e in es)
    text = door_text(uid, listed, len(es))
    if adv.is_test():
        text += " Test mode, though this door gives nothing either way."
    return Grant(text, data={"list": list_for(uid), "listed": listed, "count": len(es)})
