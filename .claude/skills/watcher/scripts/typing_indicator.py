"""Runs on the VM (piped over ssh). argv: start <workshop|cabinet|dm|<channel_id>> [request_id] | stop [request_id].

start keeps Vic 'typing' in that channel for one request (Discord's indicator lasts ~10s per call, so it re-sends
every 8s) in a detached process for up to 10 minutes, or until the ACK comes off or the channel's watch ends. Each request gets its own loop, keyed by the request's message
id, so parallel jobs never cut each other's typing off: stop <request_id> ends that one, a plain stop ends them all.
card.py replies and react.py reactions end the loop for the message they answer. Hits that arrived in the same batch
and channel share one loop (watch.py writes <id>.alias files), so answering any one of them ends it."""
import glob, os, signal, sys
from dotenv import load_dotenv

load_dotenv(".env")
CHANNELS = {"cabinet": "1155637791917613147", "workshop": "1141037835445616640", "dm": "1231209765754110002",
            "testers": "1570063729947844714"}  # workshop = #vic-root (admin only); testers = the new #workshop; dm: Vic and Oggers
DIR = "/tmp/vic_typing"


def resolve(request_id):
    """A hit that shares its batch's loop has <id>.alias naming the loop's request id (see watch.py start_typing)."""
    try:
        return open(f"{DIR}/{request_id}.alias").read().strip() or request_id
    except OSError:
        return request_id


def stop(request_id=None):
    if request_id is None:
        files = glob.glob(f"{DIR}/*.pid") + ["/tmp/vic_typing.pid"]
        for a in glob.glob(f"{DIR}/*.alias"):
            os.remove(a)
    else:
        loop = resolve(request_id)
        files = [f"{DIR}/{loop}.pid"]
        for a in glob.glob(f"{DIR}/*.alias"):  # every hit sharing that loop is answered with it
            try:
                if os.path.basename(a) == f"{request_id}.alias" or open(a).read().strip() == loop:
                    os.remove(a)
            except OSError:
                pass
    for f in files:
        try:
            os.kill(int(open(f).read()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        try:
            os.remove(f)
        except OSError:
            pass


def start(channel="workshop", request_id="manual"):
    stop(request_id)
    cid = CHANNELS.get(channel, channel)
    # A channel nobody is watching has no watch end to stop it (a goodbye after the watch is over), so keep it short.
    # vt_ names come from typing_common.py, which run.sh puts in front of this script.
    vt_start(cid, request_id, 600 if cid in CHANNELS.values() or vt_watched(cid) else 120)


if __name__ == "__main__":
    {"start": start, "stop": stop}[sys.argv[1]](*sys.argv[2:4])
    print("typing", *sys.argv[1:4])
