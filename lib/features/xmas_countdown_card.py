"""The Christmas countdown card (lib/features/xmas_countdown.py), knitted like the December 2026 server banner.

The banner is a Christmas jumper: a knitted Union Jack in green, red and cream with a cream band across the middle
that says Merry Christmas in blocky knitted letters. This card is the same jumper counting down. The flag fills the
card, the band carries the banner's trim (green pairs, a red row, red drops), and everything in the band is knitted:
the sleeps left as a big number in the banner's two-stitch letter style, and the words beside it in a stitch font
made to match. On Christmas Day the band says 25 and Merry Christmas.

It's an animated GIF (Oggers, 6 Dec 2026: "make it a gif with a reminder to do /advent coming in"): the countdown
holds, then the band is knitted over row by row with "open door N" and a big "/advent", holds, and knits back. With
no reminder (the calendar is off) it's a single frame.

The stitches are the banner's own: data/xmas/stitch_{red,cream,green}.png are the median 12px stitch of each colour
cut from the banner's knit, so nothing is fetched and the VM needs no copy of the banner. Drawn with Pillow alone,
1536x864, 128 by 72 stitches.
"""

from __future__ import annotations

import asyncio
import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
STITCHES = ROOT / "data" / "xmas"

S = 12                    # px a stitch: the banner's own stitch size
COLS, ROWS = 128, 72      # 1536x864
BAND_TOP, BAND_END = 11, 61
INNER_TOP, INNER_END = BAND_TOP + 3, BAND_END - 3   # the band inside its trims: rows 14..57

HOLD_MS = 4000            # each side holds this long
ROW_MS = 45               # one frame per KNIT_STEP rows while the band is knitted over
KNIT_STEP = 2

# Digits in the banner's lettering: 8 stitches wide, 12 tall, strokes two stitches thick (drawn twice the size for
# the number).
DIGITS = {
    "0": [".XXXXXX.", "XXXXXXXX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", ".XXXXXX."],
    "1": ["...XX...", "..XXX...", ".XXXX...", "XX.XX...", "...XX...", "...XX...", "...XX...", "...XX...", "...XX...", "...XX...", "XXXXXXXX", "XXXXXXXX"],
    "2": [".XXXXXX.", "XXXXXXXX", "XX....XX", "......XX", "......XX", ".....XXX", "...XXXX.", ".XXXX...", "XXX.....", "XX......", "XXXXXXXX", "XXXXXXXX"],
    "3": ["XXXXXXX.", "XXXXXXXX", "......XX", "......XX", "......XX", "..XXXXX.", "..XXXXX.", "......XX", "......XX", "......XX", "XXXXXXXX", "XXXXXXX."],
    "4": ["XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", "XXXXXXXX", "......XX", "......XX", "......XX", "......XX", "......XX"],
    "5": ["XXXXXXXX", "XXXXXXXX", "XX......", "XX......", "XXXXXXX.", "XXXXXXXX", "......XX", "......XX", "......XX", "......XX", "XXXXXXXX", "XXXXXXX."],
    "6": [".XXXXXX.", "XXXXXXXX", "XX......", "XX......", "XXXXXXX.", "XXXXXXXX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", ".XXXXXX."],
    "7": ["XXXXXXXX", "XXXXXXXX", "......XX", "......XX", ".....XX.", "....XX..", "...XX...", "...XX...", "...XX...", "...XX...", "...XX...", "...XX..."],
    "8": [".XXXXXX.", "XXXXXXXX", "XX....XX", "XX....XX", "XX....XX", ".XXXXXX.", ".XXXXXX.", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", ".XXXXXX."],
    "9": [".XXXXXX.", "XXXXXXXX", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", ".XXXXXXX", "......XX", "......XX", "......XX", "XXXXXXXX", ".XXXXXX."],
}

# The stitch font for words, same strokes: (rows above the baseline, rows below it). Capitals and tall letters are 11
# rows, small letters 8, and p and y hang 2 below. Digits are the ones above.
_X = ["XXXXX.", "XXXXXX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", "XX..XX"]   # n, and the body of h
GLYPHS = {
    "a": ["XXXXX.", "XXXXXX", "....XX", ".XXXXX", "XXXXXX", "XX..XX", "XXXXXX", ".XXXXX"],
    "d": ["....XX", "....XX", "....XX", ".XXXXX", "XXXXXX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", "XXXXXX", ".XXXXX"],
    "e": [".XXXX.", "XXXXXX", "XX..XX", "XXXXXX", "XXXXXX", "XX....", "XXXXXX", ".XXXXX"],
    "h": ["XX....", "XX....", "XX...."] + _X,
    "i": ["XX", "XX", "..", "XX", "XX", "XX", "XX", "XX", "XX", "XX", "XX"],
    "l": ["XX"] * 11,
    "m": ["XXXXXXXXX.", "XXXXXXXXXX"] + ["XX..XX..XX"] * 6,
    "n": _X,
    "o": [".XXXX.", "XXXXXX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", "XXXXXX", ".XXXX."],
    "p": ["XXXXX.", "XXXXXX", "XX..XX", "XX..XX", "XX..XX", "XXXXXX", "XXXXX.", "XX....", "XX....", "XX...."],
    "r": ["XX.XXX", "XXXXXX", "XXX...", "XX....", "XX....", "XX....", "XX....", "XX...."],
    "s": [".XXXXX", "XXXXXX", "XX....", "XXXXX.", ".XXXXX", "....XX", "XXXXXX", "XXXXX."],
    "t": [".XX..", ".XX..", ".XX..", "XXXXX", "XXXXX", ".XX..", ".XX..", ".XX..", ".XX..", ".XXXX", "..XXX"],
    "v": ["XX..XX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", ".XXXX.", ".XXXX.", "..XX.."],
    "y": ["XX..XX", "XX..XX", "XX..XX", "XX..XX", "XX..XX", "XXXXXX", ".XXXXX", "....XX", "....XX", "XXXXX."],
    "C": [".XXXXX", "XXXXXX", "XX....", "XX....", "XX....", "XX....", "XX....", "XX....", "XX....", "XXXXXX", ".XXXXX"],
    "M": ["XXX....XXX", "XXXX..XXXX", "XX.XXXX.XX", "XX..XX..XX"] + ["XX......XX"] * 7,
    "/": ["....XX", "....XX", "...XX.", "...XX.", "..XX..", "..XX..", "..XX..", ".XX...", ".XX...", "XX....", "XX...."],
}
DESCENDERS = {"p": 2, "y": 2}
DESC_ROWS = 2
GAP, SPACE = 2, 2


def _glyph(ch: str) -> tuple[list[str], int]:
    """(rows, rows below the baseline)."""
    if ch in DIGITS:
        return DIGITS[ch], 0
    return GLYPHS[ch], DESCENDERS.get(ch, 0)


def text_width(text: str, scale: int = 1) -> int:
    w = 0
    for i, ch in enumerate(text):
        w += SPACE if ch == " " else len(_glyph(ch)[0][0])
        if i < len(text) - 1:
            w += GAP
    return w * scale


def _put(g: list, text: str, left: int, baseline: int, colour: str, scale: int = 1) -> None:
    """Knit `text` with its baseline under row `baseline - 1` (rows of a scaled glyph scale with it)."""
    x = left
    for i, ch in enumerate(text):
        if ch == " ":
            x += (SPACE + GAP) * scale
            continue
        rows, below = _glyph(ch)
        top = baseline - (len(rows) - below) * scale
        for j, row in enumerate(rows):
            for k, px in enumerate(row):
                if px != "X":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        yy, xx = top + j * scale + dy, x + k * scale + dx
                        if 0 <= yy < ROWS and 0 <= xx < COLS:
                            g[yy][xx] = colour
        x += (len(rows[0]) + GAP) * scale


# ---------------------------------------------------------------------------
# The knit
# ---------------------------------------------------------------------------

def _trim(g: list, y: int, flip: bool = False) -> None:
    """The banner band's edge: green pairs on cream, a red row, red drops (mirrored for the bottom edge)."""
    rows = [lambda i: "g" if i % 4 < 2 else "c", lambda i: "r", lambda i: "r" if i % 4 == 1 else "c"]
    for j, f in enumerate(rows[::-1] if flip else rows):
        for i in range(COLS):
            g[y + j][i] = f(i)


def _jumper() -> list[list[str]]:
    """The flag with an empty band, one colour letter a stitch (r red, c cream, g green)."""
    g = [["g"] * COLS for _ in range(ROWS)]
    cx, cy, k = (COLS - 1) / 2, (ROWS - 1) / 2, ROWS / COLS
    norm = (1 + k * k) ** .5
    for y in range(ROWS):
        for x in range(COLS):
            dx, dy = x - cx, y - cy
            d = min(abs(dy - k * dx), abs(dy + k * dx)) / norm
            if d < 5.5:
                g[y][x] = "c"
            if d < 2.6:
                g[y][x] = "r"
            if abs(dx) < 10 or abs(dy) < 10:
                g[y][x] = "c"
            if abs(dx) < 6 or abs(dy) < 6:
                g[y][x] = "r"
    for y in range(BAND_TOP, BAND_END):
        g[y] = ["c"] * COLS
    _trim(g, BAND_TOP)
    _trim(g, BAND_END - 3, flip=True)
    return g


def words_for(sleeps: int) -> tuple[str, str, str]:
    """(number, first line, second line) for the countdown side."""
    if sleeps <= 0:
        return "25", "Merry", "Christmas"
    return str(int(sleeps)), ("sleep till" if sleeps == 1 else "sleeps till"), "Christmas"


def countdown_grid(sleeps: int) -> list[list[str]]:
    """The countdown side: the number knitted big, the words beside it, both sitting on one baseline."""
    g = _jumper()
    number, first, second = words_for(sleeps)
    nw = text_width(number, 2)
    ww = max(text_width(first), text_width(second))
    left = (COLS - (nw + 7 + ww)) // 2
    base = INNER_TOP + (INNER_END - INNER_TOP + 27) // 2 + 1      # the words stand 3 rows taller than the number
    _put(g, number, left, base, "r", scale=2)
    _put(g, second, left + nw + 7, base, "r")
    _put(g, first, left + nw + 7, base - 11 - DESC_ROWS - 3, "r")
    return g


def reminder_grid(door: int) -> list[list[str]]:
    """The reminder side: "open door N" over a big green /advent, both centred."""
    g = _jumper()
    line = f"open door {int(door)}"
    big = "/advent"
    block = 11 + DESC_ROWS + 3 + 22                              # line, its descender, a gap, /advent at twice size
    top = INNER_TOP + (INNER_END - INNER_TOP - block + 1) // 2
    _put(g, line, (COLS - text_width(line)) // 2, top + 11, "r")
    _put(g, big, (COLS - text_width(big, 2)) // 2, top + 11 + DESC_ROWS + 3 + 22, "g", scale=2)
    return g


@lru_cache(maxsize=1)
def _tiles() -> dict:
    from PIL import Image
    out = {}
    for key, name in (("r", "red"), ("c", "cream"), ("g", "green")):
        with Image.open(STITCHES / f"stitch_{name}.png") as im:
            out[key] = im.convert("RGB").resize((S, S), Image.BICUBIC) if im.size != (S, S) else im.convert("RGB")
    return out


def knit(g: list[list[str]]):
    from PIL import Image
    tiles = _tiles()
    im = Image.new("RGB", (COLS * S, ROWS * S))
    for y, row in enumerate(g):
        for x, c in enumerate(row):
            im.paste(tiles[c], (x * S, y * S))
    return im


# ---------------------------------------------------------------------------
# The GIF
# ---------------------------------------------------------------------------

def gif_bytes(sleeps: int, door: Optional[int] = None) -> bytes:
    """The card as a GIF: the countdown, and with `door` the reminder knitted in and back out, looping."""
    from PIL import Image
    a = knit(countdown_grid(sleeps))
    if door is None:
        frames, durations = [a.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)], [HOLD_MS]
    else:
        b = knit(reminder_grid(door))
        both = Image.new("RGB", (a.width, a.height * 2))
        both.paste(a, (0, 0))
        both.paste(b, (0, a.height))
        pal = both.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        pa = a.quantize(palette=pal, dither=Image.Dither.NONE)
        pb = b.quantize(palette=pal, dither=Image.Dither.NONE)

        def sweep(src, dst):
            # the band is knitted over a couple of rows at a time, top to bottom, inside its trims
            out = []
            for r in range(INNER_TOP + KNIT_STEP, INNER_END + 1, KNIT_STEP):
                f = src.copy()
                f.paste(dst.crop((0, INNER_TOP * S, dst.width, r * S)), (0, INNER_TOP * S))
                out.append(f)
            return out

        there, back = sweep(pa, pb), sweep(pb, pa)
        frames = [pa] + there[:-1] + [pb] + back[:-1]
        durations = [HOLD_MS] + [ROW_MS] * (len(there) - 1) + [HOLD_MS] + [ROW_MS] * (len(back) - 1)
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0, disposal=1,
                   optimize=False)
    return buf.getvalue()


async def gif(sleeps: int, door: Optional[int] = None) -> Optional[bytes]:
    try:
        return await asyncio.get_running_loop().run_in_executor(None, gif_bytes, sleeps, door)
    except Exception:
        log.warning("xmas countdown: couldn't draw the card", exc_info=True)
        return None
