"""Build the non-repeating 1024x1024 UKPlace pixel-art floor canvas and minted UKPence coin relief maps.

    ~/.venv/bin/python scripts/wrapped/blender_floor.py \
        "/Users/ogme01/Desktop/UKPlace Wrapped 2026/pixel-art" \
        out/ukplace_floor_1024.png \
        [--coin-svg data/ukpence.svg --coin-out out/]
"""
import argparse
import concurrent.futures
import json
import math
import os
import random
import re
import subprocess
import urllib.request
from collections import deque
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter


def extract_outlined_sprite(img, box, target_size):
    """Extract a pixel-art sprite that has a black outline against a flag / dark-grey background."""
    sub = img.crop(box).copy()
    w, h = sub.size
    padded = Image.new("RGBA", (w + 4, h + 4), sub.getpixel((0, 0)))
    padded.paste(sub, (2, 2))
    sub = padded
    w, h = sub.size

    px = sub.load()
    visited = bytearray(w * h)
    q = deque()

    def is_outline(r, g, b, a):
        return a >= 64 and r < 48 and g < 48 and b < 48

    def is_flag_bg(r, g, b, a):
        if a < 64:
            return True
        if abs(r - g) < 10 and abs(g - b) < 10 and (25 <= r <= 55 or r >= 230):
            return True
        if b > r + 40 and b > 100:
            return True
        if r > b + 60 and r > 150 and g < 110:
            return True
        if r > 200 and g > 140 and b > 160:
            return True
        return False

    seeds = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)] + \
            [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    for sx, sy in seeds:
        idx = sy * w + sx
        if not visited[idx]:
            visited[idx] = 1
            q.append((sx, sy))

    while q:
        x, y = q.popleft()
        r, g, b, a = px[x, y]
        if is_outline(r, g, b, a) or not is_flag_bg(r, g, b, a):
            continue
        px[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx]:
                    visited[nidx] = 1
                    q.append((nx, ny))

    bb = sub.getbbox()
    if bb:
        sub = sub.crop(bb)
    return sub.resize(target_size, Image.Resampling.NEAREST)


def crop_rgba_sprite(im5, box, sz):
    sp = im5.crop(box)
    bb = sp.getbbox()
    if bb:
        sp = sp.crop(bb)
    sp_sm = sp.resize(sz, Image.Resampling.BOX)
    r, g, b, a = sp_sm.split()
    a = a.point(lambda v: 255 if v > 96 else 0)
    return Image.merge("RGBA", (r, g, b, a))


def build_floor(art_dir: Path, out_png: Path, preview_jpg: Path | None = None):
    im1 = Image.open(art_dir / "01-ukplace-flag-corgi.png").convert("RGBA")
    im2 = Image.open(art_dir / "02-ukplace-flag-london.png").convert("RGBA")
    im3 = Image.open(art_dir / "03-underground-map.png").convert("RGBA")
    im4 = Image.open(art_dir / "04-ukplace-bluey-grid.png").convert("RGBA")
    im5 = Image.open(art_dir / "05-raf-vulcan-invincible.png").convert("RGBA")

    W, H = 1024, 1024
    canvas = Image.new("RGBA", (W, H), (6, 9, 22, 255))
    draw = ImageDraw.Draw(canvas)

    occ = [[False] * 128 for _ in range(128)]

    def mark_occ(x, y, w, h, pad=1):
        x0, y0 = max(0, (x // 8) - pad), max(0, (y // 8) - pad)
        x1, y1 = min(128, ((x + w + 7) // 8) + pad), min(128, ((y + h + 7) // 8) + pad)
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                occ[yy][xx] = True

    def is_free(x, y, w, h):
        x0, y0 = x // 8, y // 8
        x1, y1 = (x + w + 7) // 8, (y + h + 7) // 8
        if x0 < 2 or y0 < 2 or x1 > 126 or y1 > 126:
            return False
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                if occ[yy][xx]:
                    return False
        return True

    def place(img, x, y, pad=1):
        canvas.paste(img, (x, y), img)
        mark_occ(x, y, img.width, img.height, pad=pad)

    # Extended London Underground Tube network
    tube_lines = [
        ((220, 14, 70),   [(40, 260), (220, 260), (340, 140), (760, 140), (920, 290), (920, 620)]),
        ((0, 152, 212),   [(160, 960), (160, 740), (290, 610), (290, 220), (430, 80), (880, 80)]),
        ((0, 120, 42),    [(60, 780), (420, 780), (540, 900), (960, 900)]),
        ((155, 0, 86),    [(80, 110), (340, 110), (440, 210), (830, 210), (950, 90)]),
        ((255, 211, 41),  [(860, 40), (860, 420), (740, 540), (740, 820), (620, 940), (120, 940)]),
        ((160, 165, 169), [(512, 30), (512, 260), (780, 260), (960, 440), (960, 780)]),
    ]
    for col, pts in tube_lines:
        for i in range(len(pts) - 1):
            draw.line([pts[i], pts[i + 1]], fill=(*col, 175), width=3)
        for sx, sy in pts[1:-1]:
            draw.rectangle([sx - 3, sy - 3, sx + 3, sy + 3], fill=(10, 12, 24, 255), outline=(240, 244, 255, 220))

    # Full 5 Hero Artworks placed once each in central collage
    im1_sm = im1.resize((208, 104), Image.Resampling.NEAREST)

    im2_crop = im2.crop((0, 0, 735, 502))
    px2 = im2_crop.load()
    for yy in range(im2_crop.height):
        for xx in range(im2_crop.width):
            r, g, b, _ = px2[xx, yy]
            if abs(r - g) < 6 and abs(g - b) < 6 and 28 <= r <= 48:
                px2[xx, yy] = (r, g, b, 0)
    im2_sm = im2_crop.resize((176, 112), Image.Resampling.NEAREST)

    im3_clean = im3.copy()
    px3 = im3_clean.load()
    for yy in range(im3_clean.height):
        for xx in range(im3_clean.width):
            if xx < 290 and yy > 860:
                px3[xx, yy] = (0, 0, 0, 0)
                continue
            r, g, b, _ = px3[xx, yy]
            if abs(r - g) <= 5 and abs(g - b) <= 5 and ((122 <= r <= 135) or (186 <= r <= 198)):
                px3[xx, yy] = (0, 0, 0, 0)
    bb3 = im3_clean.getbbox()
    im3_sm = (im3_clean.crop(bb3) if bb3 else im3_clean).resize((160, 112), Image.Resampling.NEAREST)

    im4_clean = Image.new("RGBA", (72, 38))
    px4i, px4o = im4.load(), im4_clean.load()
    for cy in range(38):
        for cx in range(72):
            r, g, b, _ = px4i[cx * 60 + 52, cy * 60 + 52]
            px4o[cx, cy] = (r, g, b, 255)
    im4_2x = im4_clean.resize((144, 76), Image.Resampling.NEAREST)

    vulcan = crop_rgba_sprite(im5, (460, 460, 1055, 675), (156, 56))
    invincible = crop_rgba_sprite(im5, (710, 845, 1249, 1006), (176, 50))
    harrier = crop_rgba_sprite(im5, (0, 0, 312, 220), (60, 38))
    roundel = crop_rgba_sprite(im5, (322, 0, 442, 118), (40, 40))
    red_arrow_r = crop_rgba_sprite(im5, (310, 480, 465, 560), (42, 22))
    red_arrow_l = red_arrow_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    place(im1_sm, 408, 460, pad=2)
    place(im2_sm, 228, 338, pad=2)
    place(im3_sm, 618, 338, pad=2)
    place(im4_2x, 252, 578, pad=2)
    place(vulcan, 616, 572, pad=2)
    place(invincible, 602, 636, pad=2)

    spitfire_r = extract_outlined_sprite(im1, (408, 40, 496, 106), (38, 24))
    spitfire_l = spitfire_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    corgi_sack = extract_outlined_sprite(im1, (414, 126, 548, 272), (58, 58))
    angel_north = extract_outlined_sprite(im1, (82, 184, 226, 252), (56, 26))
    trains_1 = extract_outlined_sprite(im1, (78, 242, 222, 274), (60, 16))
    trains_2 = extract_outlined_sprite(im1, (224, 212, 410, 274), (72, 26))
    freddie = extract_outlined_sprite(im2, (2, 16, 86, 172), (38, 66))
    uj_heart = extract_outlined_sprite(im1, (100, 12, 134, 44), (16, 16))

    reg_flags = []
    for k in range(8):
        y0 = 28 + k * 27
        reg_flags.append(im1.crop((28, y0, 74, y0 + 23)).resize((28, 15), Image.Resampling.NEAREST))

    def stamp_red_arrows_v(cx, cy, face_right=True):
        jet = red_arrow_r if face_right else red_arrow_l
        dir_x = 1 if face_right else -1
        offsets = [
            (0, 0, (244, 246, 255)),
            (-18 * dir_x, -20, (255, 36, 66)),
            (-18 * dir_x,  20, (43, 108, 255)),
            (-36 * dir_x, -40, (255, 36, 66)),
            (-36 * dir_x,  40, (43, 108, 255)),
        ]
        for dx, dy, scol in offsets:
            tx = cx + dx + (4 if face_right else jet.width - 4)
            ty = cy + dy + jet.height // 2
            draw.line([(tx, ty), (tx - dir_x * 92, ty + int(dy * 0.10))], fill=(*scol, 220), width=2)
        for dx, dy, _ in offsets:
            canvas.paste(jet, (cx + dx, cy + dy), jet)
        mark_occ(cx - (125 if face_right else 50), cy - 45, 180, 115, pad=1)

    def stamp_spitfire_v(cx, cy, face_right=True):
        sp = spitfire_r if face_right else spitfire_l
        dir_x = 1 if face_right else -1
        for dx, dy in [(0, 0), (-22 * dir_x, -20), (-22 * dir_x, 20), (-44 * dir_x, -40), (-44 * dir_x, 40)]:
            canvas.paste(sp, (cx + dx, cy + dy), sp)
        mark_occ(cx - (65 if face_right else 25), cy - 44, 115, 112, pad=1)

    stamp_red_arrows_v(845, 220, face_right=True)
    stamp_red_arrows_v(130, 800, face_right=False)
    stamp_red_arrows_v(820, 820, face_right=True)
    stamp_spitfire_v(155, 180, face_right=True)
    stamp_spitfire_v(865, 510, face_right=False)

    place(trains_1, 355, 760, pad=1)
    place(trains_2, 420, 750, pad=1)
    for px_s, py_s, sz_s in [(434, 740, 4), (442, 732, 5), (452, 724, 6), (484, 738, 4), (492, 729, 5)]:
        draw.rectangle([px_s, py_s, px_s + sz_s, py_s + sz_s], fill=(215, 225, 240, 210))

    curated = [
        (corgi_sack, 480, 210), (corgi_sack, 145, 595), (corgi_sack, 865, 675),
        (freddie, 105, 395), (freddie, 880, 350),
        (angel_north, 475, 295), (angel_north, 485, 680),
        (harrier, 285, 220), (harrier, 745, 165), (harrier, 250, 700),
        (roundel, 485, 120), (roundel, 150, 495), (roundel, 485, 845), (roundel, 740, 745),
        (invincible, 290, 75), (vulcan, 520, 70),
        (trains_2, 640, 880), (trains_1, 560, 890),
    ]
    for sp, x, y in curated:
        if is_free(x, y, sp.width, sp.height):
            place(sp, x, y, pad=1)

    rng = random.Random(2026)
    extras = reg_flags + [uj_heart, uj_heart, spitfire_r, spitfire_l, red_arrow_r, red_arrow_l, angel_north, roundel]
    for _ in range(220):
        sp = rng.choice(extras)
        rx = rng.randint(24, W - sp.width - 24)
        ry = rng.randint(24, H - sp.height - 24)
        if is_free(rx, ry, sp.width, sp.height):
            place(sp, rx, ry, pad=2)

    place_pal = [(255, 69, 0), (255, 214, 53), (0, 204, 120), (54, 144, 234), (180, 74, 192), (255, 56, 129), (244, 246, 255)]
    for _ in range(500):
        rx = rng.randint(12, W - 16)
        ry = rng.randint(12, H - 16)
        if not occ[ry // 8][rx // 8]:
            col = rng.choice(place_pal)
            sz = 2 if rng.random() < 0.35 else 1
            draw.rectangle([rx, ry, rx + sz - 1, ry + sz - 1], fill=(*col, 220))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_png)
    if preview_jpg:
        canvas.convert("RGB").resize((1536, 1536), Image.Resampling.NEAREST).save(preview_jpg, quality=92)
    print(f"wrote {out_png}")


def build_coin_relief(svg_src: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    src = svg_src.read_text()
    m_txt = re.search(r'<path id="g-txt" d="([^"]+)"', src)
    assert m_txt, f"Could not find g-txt in {svg_src}"
    txt_d = m_txt.group(1)

    pearls = []
    for i in range(60):
        a = 2 * math.pi * i / 60.0
        pearls.append(f'<circle cx="{100.0 + math.cos(a) * 79.0:.2f}" cy="{100.0 + math.sin(a) * 79.0:.2f}" r="2.45"/>')

    svg_out = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="1024" height="1024">
  <rect x="0" y="0" width="200" height="200" fill="#000000"/>
  <g fill="#ffffff">{''.join(pearls)}</g>
  <g fill="#ffffff" stroke="#ffffff" stroke-width="0.8" stroke-linejoin="round"><path d="{txt_d}"/></g>
  <g transform="translate(100 111) scale(0.94) translate(-100 -104)">
    <g fill="none" stroke="#ffffff" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="100" cy="57" r="7.2" stroke-width="8.0"/>
      <path d="M100 64.5V150" stroke-width="10.8"/>
      <path d="M78.5 77H121.5" stroke-width="9.4"/>
      <path d="M65.5 119C67.5 139 83.5 151 100 152C116.5 151 132.5 139 134.5 119" stroke-width="9.4"/>
    </g>
    <g fill="#ffffff" stroke="#ffffff" stroke-width="1.2" stroke-linejoin="round">
      <circle cx="78.5" cy="77" r="4.9"/>
      <circle cx="121.5" cy="77" r="4.9"/>
      <path d="M63.5 101.5L75 122Q66.5 117.5 55 123.5Z"/>
      <path d="M136.5 101.5L125 122Q133.5 117.5 145 123.5Z"/>
      <path d="M92.5 148L100 160L107.5 148Z"/>
    </g>
  </g>
</svg>
'''
    svg_path = out_dir / "ukpence_relief.svg"
    svg_path.write_text(svg_out)
    mask_path = out_dir / "ukpence_mask.png"
    rsvg = "/opt/homebrew/bin/rsvg-convert" if os.path.exists("/opt/homebrew/bin/rsvg-convert") else "rsvg-convert"
    subprocess.run([rsvg, "-w", "1024", "-h", "1024", str(svg_path), "-o", str(mask_path)], check=True)
    sharp = Image.open(mask_path).convert("L")
    bevel = sharp.filter(ImageFilter.GaussianBlur(radius=4.5))
    bump = ImageChops.add(sharp.point(lambda p: int(p * 0.45)), bevel.point(lambda p: int(p * 0.65)))
    bump_path = out_dir / "ukpence_bump.png"
    bump.save(bump_path)
    print(f"wrote {mask_path} and {bump_path}")


def build_wall_atlas(wrapped_json: Path, out_atlas: Path, cache_dir: Path, cols=48, rows=24, tile=64):
    """Download/cache custom avatars from wrapped.json['wall'] and pack into a single texture atlas."""
    data = json.loads(wrapped_json.read_text())
    uids = data.get("wall", [])[:cols * rows]
    people = data.get("people", {})
    cache_dir.mkdir(parents=True, exist_ok=True)

    def fetch_one(uid):
        dest = cache_dir / f"{uid}.png"
        if dest.exists() and dest.stat().st_size > 200:
            return uid, dest
        url = people.get(str(uid), {}).get("avatar", "")
        if not url:
            return uid, None
        url_dl = re.sub(r"\?size=\d+", "?size=128", url)
        if "?" not in url_dl:
            url_dl += "?size=128"
        try:
            req = urllib.request.Request(url_dl, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
            im = Image.open(BytesIO(raw)).convert("RGB").resize((tile, tile), Image.Resampling.LANCZOS)
            im.save(dest, "PNG")
            return uid, dest
        except Exception:
            return uid, None

    atlas = Image.new("RGB", (cols * tile, rows * tile), (26, 29, 51))
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as ex:
        for k, (uid, dest) in enumerate(ex.map(fetch_one, uids)):
            if dest and dest.exists():
                try:
                    im = Image.open(dest).convert("RGB")
                    if im.size != (tile, tile):
                        im = im.resize((tile, tile), Image.Resampling.LANCZOS)
                    atlas.paste(im, ((k % cols) * tile, (k // cols) * tile))
                except Exception:
                    pass
    out_atlas.parent.mkdir(parents=True, exist_ok=True)
    atlas.save(out_atlas, "PNG")
    print(f"wrote {out_atlas} ({cols * tile}x{rows * tile}, {len(uids)} members)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("art_dir", nargs="?", type=Path)
    ap.add_argument("out_png", nargs="?", type=Path)
    ap.add_argument("--preview", type=Path, default=None)
    ap.add_argument("--coin-svg", type=Path, default=None)
    ap.add_argument("--coin-out", type=Path, default=None)
    ap.add_argument("--wall-atlas", nargs=3, metavar=("WRAPPED_JSON", "OUT_ATLAS", "CACHE_DIR"), default=None)
    args = ap.parse_args()
    if args.art_dir and args.out_png:
        build_floor(args.art_dir, args.out_png, args.preview)
    if args.coin_svg and args.coin_out:
        build_coin_relief(args.coin_svg, args.coin_out)
    if args.wall_atlas:
        build_wall_atlas(Path(args.wall_atlas[0]), Path(args.wall_atlas[1]), Path(args.wall_atlas[2]))
