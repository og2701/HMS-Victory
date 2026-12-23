"""Runs on the VM (piped over ssh). argv: message_id [message_id ...] [workshop|testers|cabinet|dm|<channel_id>].

For hits that turn out not to be for Vic (people talking to each other): takes Vic's ACK reaction off and ends the
typing that the watcher started for them, so a message Vic isn't answering shows no sign of Vic (Owen, 25 Nov 2026).
Hits from one batch share a typing loop (watch.py writes <id>.alias files); the loop is only ended once every hit in
it has been dismissed or answered, so a real request in the same batch keeps its "typing"."""
import glob, os, signal, sys
from dotenv import load_dotenv

load_dotenv(".env")
CHANNELS = {"cabinet": "1155637791917613147", "workshop": "1141037835445616640", "dm": "1231209765754110002",
            "testers": "1570063729947844714"}
DIR = "/tmp/vic_typing"


def hit_channel(mid):
    """The channel watch.py saw this message in, if it started typing for it."""
    try:
        return open(f"{DIR}/{mid}.meta").read().split("\t")[0]
    except OSError:
        return None


def is_channel(a):
    """Channel and message ids look alike, so a last argument that isn't a known hit is looked up."""
    if a in CHANNELS.values():
        return True
    if hit_channel(a):
        return False
    try:
        vt_api("GET", f"/channels/{a}")  # typing_common.py, which run.sh puts in front of this script
        return True
    except OSError:
        return False


args = sys.argv[1:]
channel = next((CHANNELS[a] for a in args if a in CHANNELS), None)
ids = [a for a in args if a.isdigit()]
if channel is None and ids and is_channel(ids[-1]):  # a watched channel such as #general is given by its id
    channel = ids.pop()


def loop_of(mid):
    try:
        return open(f"{DIR}/{mid}.alias").read().strip() or mid
    except OSError:
        return mid


for mid in ids:
    for emoji in VT_ACKS:
        vt_unack(channel or hit_channel(mid) or CHANNELS["workshop"], mid, emoji)
    loop = loop_of(mid)
    os.makedirs(DIR, exist_ok=True)
    open(f"{DIR}/{mid}.dismissed", "w").close()
    members = {loop} | {os.path.basename(a)[:-6] for a in glob.glob(f"{DIR}/*.alias")
                        if open(a).read().strip() == loop}
    live = [m for m in members if not os.path.exists(f"{DIR}/{m}.dismissed")]
    if not live:
        try:
            os.kill(int(open(f"{DIR}/{loop}.pid").read()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        for f in [f"{DIR}/{loop}.pid"] + [f"{DIR}/{m}.alias" for m in members] + [f"{DIR}/{m}.dismissed" for m in members]:
            try:
                os.remove(f)
            except OSError:
                pass
    print("dismissed", mid, "typing stopped" if not live else f"typing kept for {len(live)} other request(s)")
