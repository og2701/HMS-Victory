"""The watcher's typing loops and ACKs clear themselves (Owen, 23 Dec 2026: four loops and 15 ACKs outlived a #general
watch). Runs the real scripts the way run.sh does, on stdin behind typing_common.py, against a stand-in for Discord."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".claude", "skills", "watcher", "scripts")
GENERAL = "959493057076666380"
WORKSHOP = "1141037835445616640"
ACK = {"me": True, "emoji": {"name": "vic_working"}}
OTHER = {"me": True, "emoji": {"name": "🎉"}}


class Discord(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=None):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body if body is not None else {}).encode())

    def do_POST(self):
        self.server.typing.append(self.path.split("/")[-2])
        self.reply(200)

    def do_DELETE(self):
        m = re.match(r".*/channels/(\d+)/messages/(\d+)/reactions/([^/]+)/@me", self.path)
        cid, mid, emoji = m.groups()
        msg = self.server.messages.get(cid, {}).get(mid)
        if msg:
            msg["reactions"] = [r for r in msg["reactions"] if r["emoji"]["name"] != emoji.split("%3A")[0]]
        self.reply(200 if msg else 404)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        parts = path.split("/channels/")[1].split("/")
        msgs = self.server.messages.get(parts[0])
        if msgs is None:
            return self.reply(404)
        if len(parts) == 1:
            return self.reply(200, {"id": parts[0]})
        if len(parts) == 3:
            return self.reply(200, msgs[parts[2]]) if parts[2] in msgs else self.reply(404)
        q = dict(p.split("=") for p in query.split("&"))
        found = [m for i, m in msgs.items() if int(i) > int(q.get("after", 0)) and int(i) < int(q.get("before", 10 ** 30))]
        self.reply(200, sorted(found, key=lambda m: -int(m["id"]))[:int(q.get("limit", 50))])


@unittest.skipUnless(os.path.isdir("/proc/self"), "the watcher's scripts run on Linux")
class WatcherTypingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.typing = os.path.join(self.dir, "typing")
        os.makedirs(os.path.join(self.dir, "data", "watcher"))
        os.makedirs(self.typing)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Discord)
        self.server.typing, self.server.messages = [], {WORKSHOP: {}, GENERAL: {}, "1570063729947844714": {}}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        with open(os.path.join(self.dir, "dotenv.py"), "w") as f:
            f.write("def load_dotenv(*a): pass\n")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.run_code, "for p in vt_loops(): _o.kill(p, 15)")

    def source(self, *names):
        text = ""
        for name in names:
            with open(os.path.join(SCRIPTS, name)) as f:
                text += f.read() + "\n"
        return (text.replace("https://discord.com", f"http://127.0.0.1:{self.server.server_port}")
                .replace("/tmp/vic_", self.dir + "/vic_").replace(self.dir + "/vic_typing", self.typing)
                .replace("time.sleep(8)", "time.sleep(0.1)"))

    def run_code(self, code, *args, names=("typing_common.py",)):
        r = subprocess.run([sys.executable, "-", *args], input=self.source(*names) + "\n" + code, text=True, cwd=self.dir,
                           capture_output=True, timeout=30, env={**os.environ, "DISCORD_TOKEN": "x", "PYTHONPATH": self.dir})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def script(self, name, *args):
        return self.run_code("", *args, names=("typing_common.py", name))

    def watch(self, ends_in, after="1"):
        with open(os.path.join(self.dir, "data", "watcher", "extra_channels.json"), "w") as f:
            json.dump({"watches": [{"channel_id": GENERAL, "name": "general", "users": ["5"], "request_id": "9",
                                    "expires_at": time.time() + ends_in, "after": after}]}, f)

    def message(self, mid, *reactions, channel=GENERAL):
        self.server.messages[channel][mid] = {"id": mid, "reactions": list(reactions), "content": "hi", "attachments": [],
                                              "author": {"id": "5", "username": "x"}}

    def loops(self, channel=GENERAL):
        return len(json.loads(self.run_code(f"print(_j.dumps(vt_loops({channel!r})))")))

    def assertStops(self, channel=GENERAL):
        for _ in range(30):
            if not self.loops(channel):
                return
            time.sleep(0.1)
        self.fail("still typing")

    def start(self, mid, channel=GENERAL):
        self.script("typing_indicator.py", "start", channel, mid)
        time.sleep(0.6)
        self.assertEqual(self.loops(channel), 1)
        self.assertIn(channel, self.server.typing)

    def test_loop_stops_when_the_watch_runs_out(self):
        self.watch(2)
        self.message("100", ACK)
        self.start("100")
        time.sleep(1.5)
        self.assertStops()
        self.assertEqual(os.listdir(self.typing), [])

    def test_loop_stops_when_the_ack_comes_off(self):
        self.watch(600)
        self.message("100", ACK)
        self.start("100")
        self.message("100", OTHER)
        self.assertStops()

    def test_loop_stops_when_the_request_is_deleted(self):
        self.message("100", ACK, channel=WORKSHOP)
        self.start("100", WORKSHOP)
        del self.server.messages[WORKSHOP]["100"]
        self.assertStops(WORKSHOP)

    def test_loop_carries_on_while_another_hit_in_its_batch_is_open(self):
        self.watch(600)
        self.message("100", ACK)
        self.message("101", ACK)
        self.start("100")
        with open(os.path.join(self.typing, "101.alias"), "w") as f:
            f.write("100")
        # Let a check that listed the aliases before this one existed finish, or it sees only 100, with its ACK gone.
        seen, deadline = len(self.server.typing), time.time() + 10
        while len(self.server.typing) < seen + 2 and time.time() < deadline:
            time.sleep(0.05)
        self.message("100")
        time.sleep(0.6)
        self.assertEqual(self.loops(), 1)
        self.message("101")
        self.assertStops()

    def test_loop_without_an_ack_carries_on(self):
        self.message("100", channel=WORKSHOP)
        self.start("100", WORKSHOP)
        time.sleep(0.5)
        self.assertEqual(self.loops(WORKSHOP), 1)

    def test_ending_a_watch_clears_the_channel_only(self):
        self.watch(600, after="50")
        self.message("40", ACK)  # from before the watch
        for i in range(100, 350):  # more than one page back
            self.message(str(i), *([ACK, OTHER] if i in (100, 349) else []))
        self.message("100", ACK, OTHER)
        self.message("700", ACK, channel=WORKSHOP)
        self.start("349")
        self.start("700", WORKSHOP)
        out = json.loads(self.script("watch_channel.py", "end", GENERAL))
        self.assertEqual(out["cleared"], {GENERAL: {"typing_stopped": 1, "acks_cleared": 2}})
        self.assertStops()
        self.assertEqual(self.server.messages[GENERAL]["100"]["reactions"], [OTHER])
        self.assertEqual(self.server.messages[GENERAL]["40"]["reactions"], [ACK])
        self.assertEqual(self.loops(WORKSHOP), 1)
        self.assertEqual(self.server.messages[WORKSHOP]["700"]["reactions"], [ACK])

    def test_watcher_clears_the_channel_when_a_watch_expires(self):
        self.watch(600)
        self.message("100", ACK)
        self.message("7", channel=WORKSHOP)
        self.start("100")
        self.watch(-1)
        hit = json.loads(self.script("watch.py", "latest"))["hits"][0]
        self.assertEqual((hit["type"], hit["acks_cleared"]), ("watch_expired", 1))
        self.assertStops()
        self.assertEqual(self.server.messages[GENERAL]["100"]["reactions"], [])

    def test_dismiss_takes_the_ack_off_in_a_watched_channel(self):
        self.message("100000000000000100", ACK)
        self.message("100000000000000101", ACK)
        self.script("dismiss.py", "100000000000000100", "100000000000000101", GENERAL)
        self.assertEqual([m["reactions"] for m in self.server.messages[GENERAL].values()], [[], []])

    def test_dismiss_still_defaults_to_vic_root(self):
        self.message("100000000000000100", ACK, channel=WORKSHOP)
        self.message("100000000000000101", ACK, channel=WORKSHOP)
        self.script("dismiss.py", "100000000000000100", "100000000000000101")
        self.assertEqual([m["reactions"] for m in self.server.messages[WORKSHOP].values()], [[], []])

    def test_plain_post_names_typing_left_on(self):
        self.watch(600)
        self.message("100", ACK)
        self.start("100")
        card = os.path.join(self.dir, "card.txt")
        with open(card, "w") as f:
            f.write("accent: 00247D\nhello")
        code = subprocess.run([sys.executable, os.path.join(SCRIPTS, "card.py"), card, "post", GENERAL],
                              capture_output=True, text=True, check=True).stdout
        code = code.replace("https://discord.com", f"http://127.0.0.1:{self.server.server_port}").replace("/tmp/vic_typing", self.typing)
        code = code.replace("json.load(urllib.request.urlopen(r))", "{'id': '1'}")
        self.assertIn(f"R dismiss.py 100 {GENERAL}", self.run_code(code, names=()))


if __name__ == "__main__":
    unittest.main()
