"""Throwaway test pages at https://<name>.t.ogme.dev/, which Cloudflare deletes on its own when their time is up.

A Cloudflare Worker (cloudflare/test-pages/worker.js in the repo) serves the pages from Workers KV. Publishing needs
the key in ~/cabinet_watch/testpages.env on the VM, so like notes.py this prints a script to pipe to the VM:

  python3 testpage.py publish <name> <file_or_folder> [ttl] | run.sh -   upload, prints the URL (replaces <name>)
  python3 testpage.py list | run.sh -                                  live pages and how long each has left
  python3 testpage.py delete <name> | run.sh -                         take a page down now

<name>: a-z, 0-9 and "-", up to 40 chars. ttl: e.g. 30m, 6h, 2d or seconds; default 24h, max 7d, min 1m.
A folder is uploaded whole and served with index.html at /. Every page has its own hostname, so both relative and
root links (/style.css) work. Max 200 files and ~20 MB, which is plenty for a test page.
Pages are public to anyone with the link but marked noindex. Don't put secrets or private data on them.

Link previews: every HTML file gets Open Graph / Twitter tags so the link unfurls as a card in Discord: title (from
<title> or the first <h1>), description (meta description or first <p>), theme colour (default navy #0b1d3a), and
a 1200x630 screenshot of index.html as the image (_og.png). Tags the page already has are kept, so set your own
og:image / og:description / theme-color in the page to override. A missing viewport meta is added too, and the
publish warns if index.html scrolls sideways at phone width (390px): pages must work on phones and desktop. The screenshot uses Playwright (Node's, else
`uv run --with playwright`); if neither works the card goes out without an image and a warning is printed."""
import base64
import html
import os
import re
import subprocess
import sys
import tempfile

MAX_TTL = 7 * 86400


def ttl_seconds(text):
    m = re.fullmatch(r"(\d+)([smhd]?)", text.strip().lower())
    if not m:
        sys.exit(f"bad ttl {text!r}: use e.g. 30m, 6h, 2d")
    n = int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
    if not 60 <= n <= MAX_TTL:
        sys.exit("ttl must be between 1m and 7d")
    return n


def collect(path):
    if os.path.isfile(path):
        name = os.path.basename(path)
        # A single HTML file becomes the page's index.html.
        return {"index.html" if name.lower().endswith((".html", ".htm")) else name: open(path, "rb").read()}
    if not os.path.isdir(path):
        sys.exit(f"no such file or folder: {path}")
    files = {}
    for root, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            if n.startswith("."):
                continue
            full = os.path.join(root, n)
            files[os.path.relpath(full, path).replace(os.sep, "/")] = open(full, "rb").read()
    if not files:
        sys.exit("folder is empty")
    if len(files) > 200:
        sys.exit("max 200 files")
    return files


THEME = "#0b1d3a"
OG_W, OG_H = 1200, 630

SHOT_JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [src, out, w, h] = process.argv.slice(1);
  let b;
  try { b = await chromium.launch({ channel: 'chrome' }); } catch { b = await chromium.launch(); }
  const pg = await b.newPage({ viewport: { width: +w, height: +h } });
  await pg.goto(src, { waitUntil: 'networkidle', timeout: 20000 }).catch(() => {});
  await pg.waitForTimeout(400);
  await pg.screenshot({ path: out });
  await pg.setViewportSize({ width: 390, height: 844 });
  await pg.waitForTimeout(300);
  console.log('PHONE_WIDTH ' + await pg.evaluate(() => document.documentElement.scrollWidth));
  await b.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""

SHOT_PY = r"""
import sys
from playwright.sync_api import sync_playwright, Error
src, out, w, h = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
with sync_playwright() as p:
    try:
        b = p.chromium.launch(channel="chrome")
    except Error:
        b = p.chromium.launch()
    pg = b.new_page(viewport={"width": w, "height": h})
    try:
        pg.goto(src, wait_until="networkidle", timeout=20000)
    except Error:
        pass
    pg.wait_for_timeout(400)
    pg.screenshot(path=out)
    pg.set_viewport_size({"width": 390, "height": 844})
    pg.wait_for_timeout(300)
    print("PHONE_WIDTH", pg.evaluate("document.documentElement.scrollWidth"))
    b.close()
"""


def screenshot(html_path):
    """1200x630 PNG of the page, or None. Tries Node Playwright, then Python Playwright via uv."""
    src = "file://" + os.path.abspath(html_path)
    out = os.path.join(tempfile.mkdtemp(), "og.png")
    tries = [["node", "-e", SHOT_JS, src, out, str(OG_W), str(OG_H)],
             ["uv", "run", "--no-project", "-q", "--with", "playwright", "python", "-c", SHOT_PY,
              src, out, str(OG_W), str(OG_H)]]
    for cmd in tries:
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=120, cwd=tempfile.gettempdir())
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
            m = re.search(rb"PHONE_WIDTH (\d+)", r.stdout)
            if m and int(m.group(1)) > 392:
                print(f"testpage: WARNING {os.path.basename(html_path)} is {int(m.group(1))}px wide at phone width "
                      "(390px), so it scrolls sideways on mobile. Fix the layout and publish again.", file=sys.stderr)
            return open(out, "rb").read()
    return None


def text_of(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def has_meta(doc, key):
    return re.search(r"<meta[^>]+(?:property|name)\s*=\s*[\"']" + re.escape(key) + r"[\"']", doc, re.I)


def add_preview_tags(doc, name, path, has_image):
    """Add whichever link-preview tags the page is missing."""
    title = re.search(r"<title[^>]*>(.*?)</title>", doc, re.I | re.S)
    title = text_of(title.group(1)) if title else ""
    if not title:
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", doc, re.I | re.S)
        title = text_of(h1.group(1)) if h1 else name.replace("-", " ").title()
    desc = re.search(r"<meta[^>]+name\s*=\s*[\"']description[\"'][^>]*content\s*=\s*[\"']([^\"']*)", doc, re.I)
    desc = html.unescape(desc.group(1)) if desc else ""
    if not desc:
        para = re.search(r"<p[^>]*>(.*?)</p>", doc, re.I | re.S)
        desc = text_of(para.group(1)) if para else ""
    desc = (desc[:197] + "...") if len(desc) > 200 else (desc or "A page from Vic, HMS Victory's bot.")
    url = f"https://{name}.t.ogme.dev/" + ("" if path == "index.html" else path)
    a = lambda v: html.escape(v, quote=True)
    want = [("og:title", "property", title), ("og:description", "property", desc), ("og:url", "property", url),
            ("og:type", "property", "website"), ("og:site_name", "property", "HMS Victory"),
            ("twitter:title", "name", title), ("twitter:description", "name", desc),
            ("theme-color", "name", THEME), ("description", "name", desc)]
    if has_image:
        img = f"https://{name}.t.ogme.dev/_og.png"
        want += [("og:image", "property", img), ("og:image:width", "property", str(OG_W)),
                 ("og:image:height", "property", str(OG_H)), ("twitter:image", "name", img),
                 ("twitter:card", "name", "summary_large_image")]
    else:
        want += [("twitter:card", "name", "summary")]
    tags = [f'<meta {attr}="{k}" content="{a(v)}">' for k, attr, v in want if not has_meta(doc, k)]
    if not re.search(r"<title[^>]*>", doc, re.I):
        tags.insert(0, f"<title>{a(title)}</title>")
    if not has_meta(doc, "viewport"):
        tags.insert(0, '<meta name="viewport" content="width=device-width, initial-scale=1">')
    if not re.search(r"<meta[^>]+charset", doc, re.I):
        tags.insert(0, '<meta charset="utf-8">')
    block = "\n" + "\n".join(tags) + "\n"
    m = re.search(r"<head[^>]*>", doc, re.I)
    if m:
        return doc[:m.end()] + block + doc[m.end():]
    m = re.search(r"<html[^>]*>", doc, re.I) or re.search(r"<!doctype[^>]*>", doc, re.I)
    if m:
        return doc[:m.end()] + block + doc[m.end():]  # no <head> tag: metas here go in the implicit head
    return "<!doctype html>" + block + doc


def with_previews(files, name, source):
    """Add the preview image and tags to every HTML file in the page."""
    pages = [p for p in files if p.lower().endswith((".html", ".htm"))]
    if not pages:
        return files
    index = os.path.join(source, "index.html") if os.path.isdir(source) else source
    own_image = any(has_meta(files[p].decode("utf-8", "replace"), "og:image") for p in pages)
    image = None
    if "_og.png" not in files and not (own_image and len(pages) == 1):
        image = screenshot(index) if os.path.exists(index) else None
        if image:
            files["_og.png"] = image
        else:
            print("testpage: no Playwright here, so the preview card has no image", file=sys.stderr)
    for p in pages:
        doc = files[p].decode("utf-8", "replace")
        files[p] = add_preview_tags(doc, name, p, bool(image) or "_og.png" in files).encode()
    return files


args = sys.argv[1:]
if not args or args[0] not in ("publish", "list", "delete"):
    sys.exit(__doc__)
op = args[0]
req = {"op": op}
if op in ("publish", "delete"):
    if len(args) < 2 or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?", args[1]):
        sys.exit("name: a-z, 0-9 and -, up to 40 chars, not starting or ending with -")
    req["name"] = args[1]
if op == "publish":
    if len(args) not in (3, 4):
        sys.exit("publish takes <name> <file_or_folder> [ttl]")
    req["ttl"] = ttl_seconds(args[3]) if len(args) == 4 else 86400
    files = with_previews(collect(args[2]), req["name"], args[2])
    req["files"] = {p: base64.b64encode(b).decode() for p, b in files.items()}
    size = sum(len(v) for v in req["files"].values())
    if size > 20_000_000:
        sys.exit(f"too big ({size // 1_000_000} MB encoded); keep test pages small")

print(f"""
import json, os, time, urllib.request, urllib.error
R = {req!r}
env = open(os.path.expanduser("~/cabinet_watch/testpages.env")).read()
token = [l.split("=", 1)[1].strip() for l in env.splitlines() if l.startswith("TESTPAGES_TOKEN=")][0]
base = "https://t.ogme.dev/_api/pages"
if R["op"] == "list":
    method, url, body = "GET", base, None
elif R["op"] == "delete":
    method, url, body = "DELETE", base + "/" + R["name"], None
else:
    method, url = "PUT", base + "/" + R["name"]
    body = json.dumps({{"ttl": R["ttl"], "files": R["files"]}}).encode()
q = urllib.request.Request(url, data=body, method=method, headers={{
    "authorization": "Bearer " + token, "content-type": "application/json", "user-agent": "hms-victory-testpage/1"}})
try:
    res = json.load(urllib.request.urlopen(q, timeout=60))
except urllib.error.HTTPError as e:
    raise SystemExit(f"testpage: {{e.code}} {{e.read().decode()[:300]}}")
def left(s):
    return f"{{s // 86400}}d {{s % 86400 // 3600}}h" if s >= 86400 else f"{{s // 3600}}h {{s % 3600 // 60}}m"
if R["op"] == "list":
    pages = res["pages"]
    print("\\n".join(f"{{p['url']}}  {{p.get('files', '?')}} files, {{left(p['expires_in_s'])}} left" for p in pages) or "no live pages")
elif R["op"] == "delete":
    print(f"deleted {{res['deleted']}} ({{res['files']}} files)")
else:
    when = time.strftime("%a %d %b %H:%M UTC", time.gmtime(res["expires"]))
    print(f"{{res['url']}}  ({{res['files']}} files, expires {{when}}, in {{left(res['ttl'])}})")
""")
