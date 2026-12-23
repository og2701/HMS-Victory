"""Shared by the other scripts: run.sh puts this file in front of whichever one it pipes to the VM (they arrive on
stdin, so they can't import each other). Standard library only, and names start with vt_ so nothing clashes.

Typing used to outlive the thing it was for: each loop ran blind for 10 minutes unless something killed it, and a watch
that ran out left its loops and ACKs behind (#general, 16 and 23 Dec 2026). Now a loop checks for itself that it's
still wanted, and vt_clear_channel() takes everything off a channel when its watch ends."""
import glob as _g, json as _j, os as _o, signal as _s, subprocess as _sp, sys as _sy, time as _t
import urllib.error as _ue, urllib.parse as _up, urllib.request as _ur

VT_DIR = "/tmp/vic_typing"
VT_ACKS = ("vic_working:1575137733268078672", "hmmnote:1179638366275383297")  # current ACK, and the one before 25 Nov
VT_API = "https://discord.com/api/v10"

# argv: channel id, request id, the typing folder, how long at most. Sends typing every 8s and stops early when:
#  - its pid file is gone or names another loop;
#  - the channel was being watched when it started and that watch has ended or run out;
#  - Vic's ACK was on the request (or another hit sharing the loop) and is now off all of them, or they're deleted.
# A failed Discord read never stops it.
VT_LOOP = r'''
import glob, json, os, sys, time, urllib.error, urllib.request
channel, request, folder, seconds = sys.argv[1:5]
pid_file = f"{folder}/{request}.pid"
ACKS = {"vic_working", "hmmnote"}
def call(path, method="GET"):
    return urllib.request.urlopen(urllib.request.Request("https://discord.com/api/v10/channels/" + channel + path,
        data=b"" if method == "POST" else None, method=method,
        headers={"Authorization": "Bot " + os.environ["DISCORD_TOKEN"], "User-Agent": "DiscordBot (x, 1)"}), timeout=10).read()
def mine():
    try:
        return open(pid_file).read().strip() == str(os.getpid())
    except OSError:
        return False
def watched():
    try:
        ws = json.load(open("data/watcher/extra_channels.json")).get("watches", [])
        return any(str(w.get("channel_id")) == channel and w.get("expires_at", 0) > time.time() for w in ws)
    except FileNotFoundError:
        return False
    except Exception:
        return None
def acked():
    """True or False, or None when Discord couldn't say."""
    ids = [request]
    for a in glob.glob(f"{folder}/*.alias"):
        try:
            if open(a).read().strip() == request:
                ids.append(os.path.basename(a)[:-6])
        except OSError:
            pass
    unsure = False
    for i in ids:
        if not i.isdigit():
            continue
        try:
            if any(r.get("me") and r["emoji"].get("name") in ACKS for r in json.loads(call("/messages/" + i)).get("reactions", [])):
                return True
        except urllib.error.HTTPError as e:
            unsure = unsure or e.code != 404
        except Exception:
            unsure = True
    return None if unsure else False
end = time.time() + int(seconds)
was_watched, was_acked, first = watched(), False, True
while time.time() < end:
    if not first and not mine():  # not on the first pass: the starter may still be writing the file
        break
    if was_watched and watched() is False:
        break
    now_acked = acked()
    if was_acked and now_acked is False:
        break
    was_acked, first = was_acked or bool(now_acked), False
    try:
        call("/typing", "POST")
    except Exception:
        pass
    time.sleep(8)
if mine():
    os.remove(pid_file)
'''


def vt_start(channel, request_id, seconds=600):
    """Start the typing loop for one request. Whoever calls this ends any earlier loop for it first."""
    _o.makedirs(VT_DIR, exist_ok=True)
    p = _sp.Popen([_sy.executable, "-c", VT_LOOP, channel, request_id, VT_DIR, str(seconds)], start_new_session=True,
                  stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
    with open(f"{VT_DIR}/{request_id}.pid", "w") as f:
        f.write(str(p.pid))


def vt_watched(channel):
    try:
        watches = _j.load(open("data/watcher/extra_channels.json")).get("watches", [])
    except (OSError, ValueError, AttributeError):
        return False
    return any(str(w.get("channel_id")) == channel and w.get("expires_at", 0) > _t.time() for w in watches)


def vt_loops(channel=None):
    """Pids of the typing loops really running (in one channel), read from the process list, so a loop whose pid file
    was lost still counts and a stale file naming a reused pid never does."""
    found = []
    for path in _g.glob("/proc/[0-9]*/cmdline"):
        try:
            argv = open(path, "rb").read().decode(errors="replace").split("\0")
        except OSError:
            continue
        if len(argv) > 3 and argv[1] == "-c" and "/typing" in argv[2] and "DISCORD_TOKEN" in argv[2] \
                and channel in (None, argv[3]):
            found.append(int(path.split("/")[2]))
    return found


def vt_prune(max_age=86400):
    """Loops live 10 minutes at most, so day-old files in the typing folder are only litter (and an old .pid could name
    some other process by now)."""
    for f in _g.glob(f"{VT_DIR}/*"):
        try:
            if _t.time() - _o.path.getmtime(f) > max_age:
                _o.remove(f)
        except OSError:
            pass


def vt_api(method, path):
    """One Discord call, waiting out rate limits."""
    for attempt in range(5):
        try:
            return _ur.urlopen(_ur.Request(VT_API + path, method=method, headers={
                "Authorization": "Bot " + _o.environ["DISCORD_TOKEN"], "User-Agent": "DiscordBot (x, 1)"}), timeout=20).read()
        except _ue.HTTPError as e:
            if e.code != 429 or attempt == 4:
                raise
            _t.sleep(float(_j.loads(e.read() or b"{}").get("retry_after", 1)) + 0.2)


def vt_unack(channel, message_id, emoji):
    try:
        vt_api("DELETE", f"/channels/{channel}/messages/{message_id}/reactions/{_up.quote(emoji)}/@me")
        return True
    except (OSError, ValueError):  # URLError and HTTPError are OSErrors; not there, or the message is gone
        return False


def vt_clear_channel(channel, after="0", pages=20):
    """A watch is over: end every typing loop in its channel and take Vic's ACK off every message since `after` (up to
    `pages` hundred messages back). Never raises, so it can't stop a watch from ending."""
    stopped = cleared = 0
    dead = set()
    for pid in vt_loops(channel):
        try:
            _o.kill(pid, _s.SIGTERM)
            dead.add(str(pid))
            stopped += 1
        except OSError:
            pass
    for f in _g.glob(f"{VT_DIR}/*.pid"):
        try:
            if open(f).read().strip() in dead:
                _o.remove(f)
        except OSError:
            pass
    names = {a.split(":")[0]: a for a in VT_ACKS}
    before = ""
    try:
        for _ in range(pages):
            page = _j.loads(vt_api("GET", f"/channels/{channel}/messages?limit=100{before}"))
            for m in page:
                if int(m["id"]) <= int(after or 0):
                    continue
                for r in m.get("reactions", []):
                    if r.get("me") and r["emoji"].get("name") in names:
                        cleared += vt_unack(channel, m["id"], names[r["emoji"]["name"]])
            if len(page) < 100 or int(page[-1]["id"]) <= int(after or 0):
                break
            before = f"&before={page[-1]['id']}"
    except (OSError, ValueError, KeyError) as e:
        print("couldn't clear every ACK in", channel, e, file=_sy.stderr)
    return {"typing_stopped": stopped, "acks_cleared": cleared}
