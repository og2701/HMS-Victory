"""The Christmas dinner (advent_dinner.py), taken apart so the activity can bring it to life.

scene() gives the page everything it needs to draw the dinner itself: one sprite sheet, holding the empty room, each
table laid but with nobody at it, and every head, jumper, crown, dish and chair, and a list of who sits where. The page
(ukplace-activities, src/advent/dinner.ts) moves the parts about and puts the words in the bubbles. The parts are drawn
by the same code as the still picture, so the two match, and the still is what someone sees if this can't be had.
"""

from __future__ import annotations

import asyncio
import base64
import io
import math

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from lib.features import advent_dinner as dn
from lib.features import advent_dinner_props as props
from lib.features.advent_cracker import JOKES

STRIP_UP, STRIP_H = 20, 114              # a table's picture starts this far above its top edge
TREE, FIRE, WINDOW, CLOCK = (52, 112), (428, 106), (128, 22), (428, 26)       # where dn._room puts them
LIGHTS = ((-6, -76), (5, -73), (-13, -58), (0, -62), (12, -56), (-20, -38), (-7, -42), (8, -39), (21, -36), (-27, -17),
          (-13, -20), (2, -23), (15, -19), (28, -16))

_CAT = {"g": dn._hex("b9bcc4"), "d": dn._hex("747783"), "w": dn._hex("f4f1ea"), "o": dn.OUT, "e": dn._hex("7fbf4a"),
        "p": dn._hex("ee9aa6")}
CAT = {
    "cat0": ("...............o.o..", "o.............ogogo.", "oo............ogggo.", ".oo..........oggegeo", ".ogooooooooooogggwpo",
             "..oggdggdggdggggwwo.", "...ogggdggdgggggwo..", "...oggggggggggwwo...", "...ogwwwwwwwwggo....", "...ogo.ogo.ogoogo...",
             "...owo..owo.owoowo..", "....o....o...o..o..."),
    "cat1": ("...............o.o..", "..............ogogo.", "o.............ogggo.", "oo...........oggegeo", ".ogooooooooooogggwpo",
             "..oggdggdggdggggwwo.", "...ogggdggdgggggwo..", "...oggggggggggwwo...", "...ogwwwwwwwwggo....", "....ogoogo.ogogo....",
             "....owowo...owowo...", ".....o.o.....o.o...."),
    "catsit": (".....o...o..", "....ogo.ogo.", "....ogggggo.", "....ogegego.", "....owwpwwo.", ".....owwwo..", "....oggwwgo.",
               "...ogdgwwgo.", "...oggdwwgo.", "o..ogdgwwgo.", "ogoogggwwgo.", ".oooowwowwo.", "....oo.oo..."),
}
_GLASS = {"o": dn.OUT, "r": dn._hex("a3182f"), "h": dn._hex("d9485a"), "g": dn._hex("dbe8ef")}
_BITS = {"o": dn.OUT, "r": dn._hex("d92b3a"), "R": dn._hex("9a1628"), "y": dn._hex("ffd23f"), "w": dn._hex("fffdf6"),
         "g": dn._hex("7fbf4a"), "G": dn._hex("35691f"), "l": dn._hex("d0f08e"), "b": dn._hex("a4502c"), "p": dn._hex("f0a08e"),
         "k": dn._hex("3a3f4b"), "s": dn._hex("8fb7d9"), "n": dn._hex("5b3319"), "u": dn._hex("3f7fd6"), "U": dn._hex("26559c"),
         "m": dn._hex("1c6b33"), "M": dn._hex("35a04c")}
BITS = {
    "sprout": (".ooo.", "ogGgo", "olggo", "ogGgo", ".ooo."),
    "sausage": (".oooooo.", "obpbbpbo", "obpbbpbo", ".oooooo."),
    "note": ("...oooo", "...oyyo", "...oooo", "...oo..", ".oooo..", "oyyyo..", "oyyyo..", ".ooo..."),
    "heart": (".oo.oo.", "orrorro", "orwrrro", "orrrrro", ".orrro.", "..oro..", "...o..."),
    "sleigh": ("n.n.n.n.....rr", "nnnnnnn....rwr", ".nnnnnnuuurrrr", "n.n.n.n...rrrr", "..........yyyy"),
    "camera": ("...oooo....", "ooookkooooo", "okkkkkkkyko", "okkkooookko", "okkossosoko", "okkossssoko", "okkkooookko", "ooooooooooo"),
    "gift0": ("...oo.oo...", "..oyyoyyo..", "ooooyyyoooo", "orrrryrrrro", "oRRRRyRRRRo", "ooooooooooo", "orrrryrrrro", "orrrryrrrro", "oRRRRyRRRRo", "ooooooooooo"),
    "gift1": ("...oo.oo...", "..owwowwo..", "oooowwwoooo", "ouuuuwuuuuo", "oUUUUwUUUUo", "ooooooooooo", "ouuuuwuuuuo", "ouuuuwuuuuo", "oUUUUwUUUUo", "ooooooooooo"),
    "gift2": ("...oo.oo...", "..orrorro..", "oooorrroooo", "oMMMMrMMMMo", "ommmmrmmmmo", "ooooooooooo", "oMMMMrMMMMo", "oMMMMrMMMMo", "ommmmrmmmmo", "ooooooooooo"),
    "socks": (".oooo.oooo.", ".orro.orro.", ".owwo.owwo.", ".orro.orro.", ".owwo.owwo.", "oorrooorro.", "orrrorrrro.", ".ooo.ooooo."),
}
GLASS = ("ogggggo", "ogggggo", "ohrrrro", "ohrrrro", ".orrro.", "..ogo..", "..ogo..", ".oggggo")


def _sheet(parts: dict) -> tuple[Image.Image, dict]:
    """Pack the parts into one image as wide as the picture: {name: [x, y, w, h]} says where each one is."""
    at, x, y, row = {}, 0, 0, 0
    for name, im in sorted(parts.items(), key=lambda kv: -kv[1].height):
        if x + im.width > dn.W:
            x, y, row = 0, y + row, 0
        at[name] = [x, y, im.width, im.height]
        x, row = x + im.width, max(row, im.height)
    out = Image.new("RGBA", (dn.W, y + row), (0, 0, 0, 0))
    for name, (px, py, _, _) in at.items():
        out.paste(parts[name], (px, py))
    return out, at


def _part(w: int, h: int, paint) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    paint(im, ImageDraw.Draw(im))
    return im


def _bang(im, d):
    pts = []
    for i in range(20):
        r = 1 if i % 2 == 0 else .62
        a = i * math.pi / 10 - math.pi / 2
        pts.append((27 + 26 * r * math.cos(a), 17 + 16 * r * math.sin(a)))
    d.polygon(pts, fill=dn._hex("ffd23f"), outline=dn._hex("c8202e"))
    dn._text(d, 27 - round(dn.text_width("BANG!", "tiny", 8) / 2), 12, "BANG!", dn._hex("a3182f"))


def _cracker_half(d, c, lo, left: bool):
    rows = ("c.......", "cc.ycccc", ".ccyccwc", ".ccycccc", "ll.yllll", "l.......")
    dn._sprite(d, 0, 0, rows if left else [r[::-1] for r in rows], {"c": c, "l": lo, "y": dn.GOLD, "w": dn._hex("ffffff")})


def _glyphs(text: str) -> dict:
    """Every letter the names and the bubbles need, as (picture, how far along the next one starts)."""
    f = dn._font("tiny", 8)
    out = {}
    for ch in sorted(set(text) | {chr(c) for c in range(32, 127)}):
        adv = round(f.getlength(ch))
        out[ch] = (_part(max(1, adv + 1), 11, lambda im, d, ch=ch: dn._text(d, 0, 0, ch, dn.INK)), adv)
    return out


def _bite(dish: Image.Image) -> str:
    """A dish's own colour, for the bit on someone's fork: the commonest strong colour in it."""
    seen: dict = {}
    for r, g, b, a in dish.getdata():
        if a and max(r, g, b) - min(r, g, b) > 60:
            seen[(r, g, b)] = seen.get((r, g, b), 0) + 1
    return "#%02x%02x%02x" % max(seen, key=seen.get) if seen else "#e0a340"


def scene(people: list, vic_face, year=None) -> dict:
    """The dinner in parts, the same for everyone. people is what advent_dinner.draw() takes: [{id, name, face}], None for
    an empty chair."""
    n = dn.tables_for(len(people))
    h = dn._height(n)
    room = dn._room(h).convert("RGBA")
    dn._title(ImageDraw.Draw(room), int(year or dn.adv.year()))
    parts = {"room": room}
    tables = []
    for t in range(n):
        ty = dn.TOP + t * dn.TABLE_H

        def laid(im, d, t=t):
            dn._table(d, t, STRIP_UP)
            dn._centrepieces(d, t, STRIP_UP, lit=False)
            if t == 0:
                dn._turkey(d, dn.W // 2, STRIP_UP + 19)
        parts[f"table{t}"] = _part(dn.W, STRIP_H, laid)
        kind = 0 if t == 0 else 1 + (t - 1) % 4
        parts[f"back{kind}"] = _part(28, 29, lambda im, d, t=t: dn._chair_back(d, 13, 27, t))
        parts[f"front{kind}"] = _part(37, 30, lambda im, d, t=t: dn._chair_front(d, 18, 0, t))
        tables.append({"y": ty, "kind": kind,
                       "candles": [x for i, x in enumerate(range(26, dn.W - 20, 22))
                                   if i % 4 == 0 and not (t == 0 and abs(x - dn.W // 2) < 30)]})

    def head(face):
        if face is not None:             # small faces go soft, and these get looked at close up
            face = ImageEnhance.Color(face.filter(ImageFilter.UnsharpMask(.8, 80, 0))).enhance(1.12)
        return _part(30, 30, lambda im, d: dn._face(im, d, face, 15, 1))

    def body(col, trim, pattern):
        return _part(37, 25, lambda im, d: dn._body(d, 18, 0, col, trim, pattern))

    parts["head"], parts["body"] = head(vic_face), body(dn._hex("1b2a4a"), dn.GOLD, 2)
    parts["hat"] = _part(36, 18, lambda im, d: dn._santa_hat(d, 14, 14))
    for i, (c, lo) in enumerate(dn.CROWNS):
        parts[f"crown{i}"] = _part(25, 10, lambda im, d, c=c, lo=lo: dn._crown(d, 12, 9, c, lo))
        parts[f"left{i}"] = _part(8, 6, lambda im, d, c=c, lo=lo: _cracker_half(d, c, lo, True))
        parts[f"right{i}"] = _part(8, 6, lambda im, d, c=c, lo=lo: _cracker_half(d, c, lo, False))
    parts["setting"] = _part(32, 14, lambda im, d: dn._setting(d, 16, 6))
    parts["glass"] = _part(7, 8, lambda im, d: dn._sprite(d, 0, 0, GLASS, _GLASS))
    parts["bang"] = _part(55, 35, _bang)
    parts["log"] = _part(35, 7, lambda im, d: d.rounded_rectangle([0, 0, 34, 5], 2, fill=dn._hex("5b3319"), outline=dn.OUT))
    parts["pudding"] = _part(36, 30, lambda im, d: dn._pudding(d, 18, 17))
    for name, rows in BITS.items():
        parts[name] = _part(len(rows[0]), len(rows), lambda im, d, rows=rows: dn._sprite(d, 0, 0, rows, _BITS))
    for name, rows in CAT.items():
        parts[name] = _part(len(rows[0]), len(rows), lambda im, d, rows=rows: dn._sprite(d, 0, 0, rows, _CAT))

    paint = {k: dn._hex(v) for k, v in props.COLOURS.items()}
    for name, rows in props.PROPS.items():
        parts[name] = _part(max(map(len, rows)), len(rows), lambda im, d, rows=rows: dn._sprite(d, 0, 0, rows, paint))
    for coat, (g, d_, w) in props.COATS.items():
        look = {**_CAT, "g": dn._hex(g), "d": dn._hex(d_), "w": dn._hex(w)}
        for name, rows in CAT.items():
            parts[f"{name}.{coat}"] = _part(len(rows[0]), len(rows), lambda im, d, rows=rows, look=look: dn._sprite(d, 0, 0, rows, look))

    who, said, words = props.cast([p and p["id"] for p in people[:len(dn.seats(n))]])
    guests, bites = [], {}
    for i, (p, c) in enumerate(zip(people, dn.seats(n))):
        g = {"table": c["table"], "side": c["side"], "x": c["x"]}
        if p:
            j, pat = dn._pick(p["id"], "jumper", len(dn.JUMPERS)), dn._pick(p["id"], "pattern", 4)
            col, trim = dn.JUMPERS[j]
            dish = i % len(dn.DISHES)
            if f"dish{dish}" not in parts:
                parts[f"dish{dish}"] = _part(36, 30, lambda im, d: dn.DISHES[dish][1](d, 18, 17))
                bites[dish] = _bite(parts[f"dish{dish}"])
            parts[f"head{i}"] = head(p.get("face"))
            parts[f"body{j}.{pat}"] = body(col, trim, pat)
            g.update(head=f"head{i}", body=f"body{j}.{pat}", crown=dn._pick(p["id"], "crown", len(dn.CROWNS)),
                     sleeve="#%02x%02x%02x" % col, cuff="#%02x%02x%02x" % trim, tag=dn.tag_lines(p["name"]),
                     dish=dish, brought=dn.DISHES[dish][0], bite=bites[dish])
            if who[i]:
                g["who"] = who[i]
        guests.append(g)

    letters = _glyphs(words + "".join("".join(g.get("tag", ())) for g in guests))
    parts.update({f"ch{ord(ch)}": im for ch, (im, _) in letters.items()})
    sheet, at = _sheet(parts)
    out = io.BytesIO()
    sheet.save(out, format="PNG")
    more = len(people) - len(guests)
    return {"w": dn.W, "h": h, "strip": STRIP_UP, "tables": tables, "guests": guests, "pairs": said, "at": at,
            "adv": {ch: a for ch, (_, a) in letters.items()},
            "more": max(0, more), "jokes": [list(j) for j in JOKES],
            "lights": [[TREE[0] + x, TREE[1] + y] for x, y in LIGHTS], "fire": [FIRE[0] - 22, FIRE[1] - 37],
            "window": [WINDOW[0] - 20, WINDOW[1] + 4], "clock": list(CLOCK),
            "sheet": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()}


_latest: dict = {}                       # the last scene made: {key, scene}


async def render(client, user_id: int, day: int) -> dict:
    """The dinner in parts for one viewer. `me` is which guest they are, so the page can turn their place card yellow."""
    async with dn._lock:
        key, people, vic = dn.table_for(client, day)
        made = _latest.get("scene") if _latest.get("key") == key else None
        if made is None:
            vic_face, whole = await dn.fetch_faces(people, vic)
            made = await asyncio.to_thread(scene, people, vic_face)
            if whole:                    # one that's missing a face is made again next time
                _latest.update(key=key, scene=made)
    ids = [p and p["id"] for p in people[:len(made["guests"])]]
    return {**made, "me": ids.index(int(user_id)) if int(user_id) in ids else -1}
