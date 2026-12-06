"""The Christmas countdown card (lib/features/xmas_countdown.py), knitted like the December 2026 server banner.

The banner is a Christmas jumper: a knitted Union Jack in green, red and cream with a cream band across the middle
that says Merry Christmas in blocky knitted letters. This card is the same jumper counting down. The flag fills the
card, the band carries the banner's trim (green pairs, a red row, red drops), and the sleeps left are knitted into
the band in red in the banner's two-stitch letter style, with the words beside them in Lilita One (the UK Place
advent page's heading face). On Christmas Day the band says 25 and Merry Christmas.

The stitches are the banner's own: data/xmas/stitch_{red,cream,green}.png are the median 12px stitch of each colour
cut from the banner's knit, so nothing is fetched and the VM needs no copy of the banner. The knit is drawn with
Pillow at 24px a stitch, the words go on top as HTML, and lib/core/image_processing.screenshot_html photographs it
(like the Countdown and heist cards) as a 1488x840 PNG.
"""

from __future__ import annotations

import base64
import html
import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "data" / "fonts"
STITCHES = ROOT / "data" / "xmas"

S = 24                  # px a stitch on the card
COLS, ROWS = 62, 35     # 1488x840
BAND_TOP, BAND_END = 8, 27
NUM_TOP = BAND_TOP + 4  # the number's first row, 12 rows tall

# The banner's lettering: 8 stitches wide, 12 tall, strokes two stitches thick.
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
DIGIT_W, DIGIT_GAP = 8, 2

_CSS = """
@font-face{font-family:'Lilita';src:url('file://%(fonts)s/LilitaOne.woff2') format('woff2')}
@font-face{font-family:'XSans';src:url('file://%(fonts)s/Archivo.ttf') format('truetype');font-weight:100 900}
*{margin:0;padding:0;box-sizing:border-box} html,body{background:transparent}
.card{width:%(w)dpx;height:%(h)dpx;position:relative;overflow:hidden;background:#F3E7C8 center/cover no-repeat}
.words{position:absolute;left:%(left)dpx;top:%(top)dpx;height:%(tall)dpx;display:flex;flex-direction:column;justify-content:center;
 color:#A8121C;font-family:Lilita,sans-serif;font-weight:400;line-height:.95}
.words b{display:block;font-weight:400;font-size:128px}
.words span{display:block;font-size:84px}
.words p{font-family:XSans,sans-serif;font-weight:700;font-size:36px;line-height:1.2;margin-top:22px;color:#6E0C14}
"""


def _e(text: str) -> str:
    return html.escape(text or "", quote=True)


# ---------------------------------------------------------------------------
# The knit
# ---------------------------------------------------------------------------

def number_width(text: str) -> int:
    return len(text) * (DIGIT_W + DIGIT_GAP) - DIGIT_GAP


def number_left(text: str) -> int:
    """Where the number starts: a lone digit sits a little further in so the band doesn't look lopsided."""
    return 8 if len(text) > 1 else 11


def _trim(g: list, y: int, flip: bool = False) -> None:
    """The banner band's edge: green pairs on cream, a red row, red drops (mirrored for the bottom edge)."""
    rows = [lambda i: "g" if i % 4 < 2 else "c", lambda i: "r", lambda i: "r" if i % 4 == 1 else "c"]
    for j, f in enumerate(rows[::-1] if flip else rows):
        for i in range(COLS):
            g[y + j][i] = f(i)


def knit_grid(number: str) -> list[list[str]]:
    """The card as stitches, one colour letter each (r red, c cream, g green), rows top to bottom."""
    g = [["g"] * COLS for _ in range(ROWS)]
    cx, cy, k = (COLS - 1) / 2, (ROWS - 1) / 2, ROWS / COLS
    norm = (1 + k * k) ** .5
    for y in range(ROWS):
        for x in range(COLS):
            dx, dy = x - cx, y - cy
            d = min(abs(dy - k * dx), abs(dy + k * dx)) / norm
            if d < 3.4:
                g[y][x] = "c"
            if d < 1.6:
                g[y][x] = "r"
            if abs(dx) < 6 or abs(dy) < 6:
                g[y][x] = "c"
            if abs(dx) < 3.6 or abs(dy) < 3.6:
                g[y][x] = "r"
    for y in range(BAND_TOP, BAND_END):
        g[y] = ["c"] * COLS
    _trim(g, BAND_TOP)
    _trim(g, BAND_END - 3, flip=True)
    x0 = number_left(number)
    for n, ch in enumerate(number):
        for j, row in enumerate(DIGITS[ch]):
            for i, px in enumerate(row):
                if px == "X":
                    g[NUM_TOP + j][x0 + n * (DIGIT_W + DIGIT_GAP) + i] = "r"
    return g


@lru_cache(maxsize=1)
def _tiles() -> dict:
    from PIL import Image
    out = {}
    for key, name in (("r", "red"), ("c", "cream"), ("g", "green")):
        with Image.open(STITCHES / f"stitch_{name}.png") as im:
            out[key] = im.convert("RGB").resize((S, S), Image.BICUBIC)
    return out


def knit_png(number: str) -> bytes:
    from PIL import Image
    tiles = _tiles()
    g = knit_grid(number)
    im = Image.new("RGB", (COLS * S, ROWS * S))
    for y, row in enumerate(g):
        for x, c in enumerate(row):
            im.paste(tiles[c], (x * S, y * S))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# The card
# ---------------------------------------------------------------------------

def page(sleeps: int, line: Optional[str] = None) -> str:
    """The card for `sleeps` sleeps left (0 is Christmas Day). `line` is the small line under the words (the advent
    door, Christmas Eve), or None."""
    if sleeps <= 0:
        number, big, small = "25", "Merry", "Christmas"
    else:
        number, big, small = str(int(sleeps)), ("sleep" if sleeps == 1 else "sleeps"), "till Christmas"
    css = _CSS % {"fonts": FONTS, "w": COLS * S, "h": ROWS * S, "top": NUM_TOP * S, "tall": 12 * S,
                  "left": (number_left(number) + number_width(number) + 3) * S}
    knit = base64.b64encode(knit_png(number)).decode()
    sub = f"<p>{_e(line)}</p>" if line else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>"
            f'<div class="card" style="background-image:url(data:image/png;base64,{knit})">'
            f'<div class="words"><b>{_e(big)}</b><span>{_e(small)}</span>{sub}</div></div></body></html>')


async def png(sleeps: int, line: Optional[str] = None) -> Optional[bytes]:
    try:
        from lib.core.image_processing import screenshot_html
        buf = await screenshot_html(page(sleeps, line), size=(COLS * S + 100, ROWS * S + 100), apply_trim=False,
                                    element_selector=".card")
        return buf.getvalue()
    except Exception:
        log.warning("xmas countdown: couldn't draw the card", exc_info=True)
        return None
