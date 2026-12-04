"""Runs on the VM (piped over ssh). argv: [workshop|testers|cabinet|<channel_id>] [limit] [--keep <id> ...]

Lists messages in a channel that still carry Vic's ACK reaction (default: #vic-root, last 50 messages). Run it at the
end of every turn that handled hits: anything it prints that Vic isn't still working on is a stray ACK, and the last
line is the dismiss.py call that clears them. Ids after --keep (jobs still running) are left out.
Oggers, 4 Dec 2026: ACKs were left on banter Vic had decided not to answer."""
import json, os, subprocess, sys, urllib.request
from dotenv import load_dotenv

load_dotenv(".env")
CHANNELS = {"cabinet": "1155637791917613147", "workshop": "1141037835445616640", "testers": "1570063729947844714"}
ACK_NAMES = {"vic_working", "hmmnote"}

args = sys.argv[1:]
keep = set(args[args.index("--keep") + 1:]) if "--keep" in args else set()
args = args[:args.index("--keep")] if "--keep" in args else args
channel = next((CHANNELS.get(a, a) for a in args if a in CHANNELS or len(a) >= 17), CHANNELS["workshop"])
limit = next((int(a) for a in args if a.isdigit() and len(a) < 4), 50)

req = urllib.request.Request(f"https://discord.com/api/v10/channels/{channel}/messages?limit={min(limit, 100)}",
                             headers={"Authorization": "Bot " + os.environ["DISCORD_TOKEN"], "User-Agent": "DiscordBot (x, 1)"})
stray = []
for m in json.loads(urllib.request.urlopen(req, timeout=20).read()):
    if any(r.get("me") and r["emoji"].get("name") in ACK_NAMES for r in m.get("reactions", [])) and m["id"] not in keep:
        stray.append(m["id"])
        print(m["id"], m["author"]["username"], "|", m["content"][:70].replace("\n", " "))
if not stray:
    print("no stray ACKs")
else:
    print("clear with: R dismiss.py", *stray, channel)
