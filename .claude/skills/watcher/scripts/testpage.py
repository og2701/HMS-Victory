"""Throwaway test pages at https://<name>.t.ogme.dev/, which Cloudflare deletes on its own when their time is up.

A Cloudflare Worker (cloudflare/test-pages/worker.js in the repo) serves the pages from Workers KV. Publishing needs
the key in ~/cabinet_watch/testpages.env on the VM, so like notes.py this prints a script to pipe to the VM:

  python3 testpage.py publish <name> <file_or_folder> [ttl] | run.sh -   upload, prints the URL (replaces <name>)
  python3 testpage.py list | run.sh -                                  live pages and how long each has left
  python3 testpage.py delete <name> | run.sh -                         take a page down now

<name>: a-z, 0-9 and "-", up to 40 chars. ttl: e.g. 30m, 6h, 2d or seconds; default 24h, max 7d, min 1m.
A folder is uploaded whole and served with index.html at /. Every page has its own hostname, so both relative and
root links (/style.css) work. Max 200 files and ~20 MB, which is plenty for a test page.
Pages are public to anyone with the link but marked noindex. Don't put secrets or private data on them."""
import base64
import os
import re
import sys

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
    req["files"] = {p: base64.b64encode(b).decode() for p, b in collect(args[2]).items()}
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
