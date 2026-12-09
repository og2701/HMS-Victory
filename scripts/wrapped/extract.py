"""Turn the bot's data into wrapped.json: every number, name and list the Wrapped video shows.

    python3 scripts/wrapped/extract.py --data DIR --out wrapped.json [--since 2026-01-01] [--until 2027-01-01]

DIR is what pull.sh writes. Dates are UK calendar days and --until is exclusive; it defaults to today,
so a run in October covers the year so far. Comparisons with last year use the same stretch of dates a
year earlier, except "the day we passed last year", which is against last year's whole total.

Bots are left out of every chat stat. Stats refer to people by id; the "people" map at the end carries
the name and avatar of everyone the video shows. Anyone who couldn't be named (they've left, and pull.sh
wasn't given their id) is listed in DIR/unresolved.txt for a second pull.

Pure stdlib, read-only, and nothing here talks to Discord.
"""
import argparse
import bisect
import json
import math
import random
import re
import sqlite3
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
VOICE_NOTE = 1 << 13  # MessageFlags.is_voice_message
TEST_ACCOUNTS = {818885214189256714}
EXCLUDED_PAIRS = {
    frozenset((355962189175324674, 447010711936303115)),
}
HMS_VICTORY = 1171842947440967770  # the bot
DEVELOPER = 404634271861571584  # who builds it: its updates, and its no-reason server changes, are theirs  # the developer's test account, kept off the bot's own leaderboards too
PERSONAL_MIN, VIDEO_MIN = 10, 50  # messages this year for a personal card, and for a personal video
REGULAR = 10_000  # messages needed for the "share of your messages" awards, so they go to people everyone knows
LAUGH_REACTS = {"😂", "🤣", "😆", "💀", "😭", "😹"}
HEARTS = {"❤️", "♥️", "🩷", "💖", "💗", "💕", "💞", "💓", "😍", "🥰", "🫶", "💘", "💝", "❣️", "🧡", "💛", "💚", "💙",
          "💜", "🤍", "🖤", "🤎", "❤️‍🔥"}

# Days worth a caption on the calendar, checked against what people were saying that day. Days inside
# the Big Brother run are captioned with the day of the show automatically; anything else that isn't
# here gets its busiest channel instead.
MOMENTS = {
    "2026-05-08": "Local election results",
    "2026-07-15": "England v Argentina",
    "2026-08-14": "Everyone's phone got the emergency alert",
}

GAMES = {
    "mines": "Mines", "higherlower": "Higher-Lower", "roulette": "Roulette", "blackjack": "Blackjack",
    "slots": "Slots", "blockade": "Blockade Run", "chest": "Chest", "glass": "Glass Bridge",
    "reddog": "Red Dog", "tcp": "Three Card Poker", "penalty": "Penalty Shootout", "plinko": "Plinko",
    "darts": "Darts", "pennyfalls": "Penny Falls", "videopoker": "Video Poker",
}
# lib/activities/kart_card.py TRACK_NAMES, copied so this script runs without the bot's imports.
TRACKS = {"village": "Little Puddleton", "silverstone": "Silverstone", "wobbling": "Much Wobbling",
          "clanking": "Great Clanking", "wallop": "Nether Wallop", "rainbow": "Rainbow Road",
          "beach": "Pleasure Beach"}
SHOP = {"lucky_dip": "Lucky Dip", "shutcoin": "Shutcoin", "vip_case": "VIP Case",
        "custom_emoji_sticker": "Custom emoji", "roast_access": "Roast pass"}

BRITISH = {"innit", "mate", "proper", "cheers", "bruv", "bloody", "quid", "cuppa", "knackered", "gutted",
           "chuffed", "blimey", "cheeky", "bollocks", "brew", "lad", "lads", "init", "fortnight", "skint",
           "minging", "naff", "peckish", "bants", "wanker", "arse", "dodgy", "faff", "gobsmacked", "rubbish"}
SORRY = re.compile(r"\b(sorry|soz|apologies|my bad)\b")
DRY = re.compile(r"^(ok|okay|k|kk|ye|yea|yeah|ya|yep|yh|sure|fair|true|mhm|cool|nice)[.!]*$")
GIF = re.compile(r"(tenor\.com|giphy\.com|\.gif\b)", re.I)
JAB = re.compile(r"\b(shut up|stfu|shush|idiot|clown|loser|bozo|cope|seethe|ratio|dumbass|muppet|melt|nonce|div|pillock|"
                 r"you'?re wrong|ur wrong|nobody cares|no one cares)\b")
PEACE = re.compile(r"\b(calm down|chill out|calm it|cool it|guys stop|stop arguing|stop fighting|be nice|relax guys|everyone calm)\b")
LAUGH_ONLY = re.compile(r"^(lol+|lmao+|lmfao+|haha+|ha(ha)+|xd+|😭+|💀+|😂+|🤣+)$")
GOODNIGHT = re.compile(r"^(good ?night|gn|g'?night|nighty? ?night|night night|night all|night guys|night everyone|nini)\b"
                       r"|\b(off to bed|going to bed|going to sleep|off to sleep)\b")
# Swears, by the word they come from. "arse" leaves Arsenal alone.
SWEARS = {"fuck": r"f+u+c+k+\w*|motherfuck\w*|fck\w*|ffs", "shit": r"shit\w*|shite|bullshit\w*", "piss": r"piss\w*",
          "bollocks": r"bollock\w*", "bloody": r"bloody", "wanker": r"wank\w*", "twat": r"twat\w*", "bastard": r"bastard\w*",
          "prick": r"prick\w*", "dick": r"dick\w*", "bellend": r"bellend\w*", "cunt": r"cunt\w*", "arse": r"arse(?!nal)\w*|ass|asshole\w*",
          "crap": r"crap\w*"}
SWEAR = re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in SWEARS.items()) + r")\b")
# Poo, the ways people actually spell it ("poopja" is a pun on a member's name). Pooh, pookie and dump mean other things.
POO = re.compile(r"\b(poo+s?|poo+ps?|poo+ped|poo+ping|poo+py|poo+ey|poo+ed|poo+ing|poo+pers?|poo+pies?|poo+poo+|(?:pee)+poo+(?:poo+)?|"
                 r"poopja|doo+doo+|dookie|dooky|sharts?|sharted|sharting|turds?)\b|💩")
LAUGHS = {"lol": r"\blol\b", "lmao": r"\blmao\b", "lmfao": r"\blmfao\b", "haha": r"\bha(ha)+h?\b",
          "💀": "💀", "😭": "😭", "😂": "😂"}

STOP = set("""a about above after again against all also am an and any are aren't as at be because been before
being below between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down
during each few for from further get gets got had hadn't has hasn't have haven't having he he'd he'll he's
her here here's hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its
itself just let's like me more most mustn't my myself no nor not now of off on once only or other ought our
ours ourselves out over own same shan't she she'd she'll she's should shouldn't so some such than that
that's the their theirs them themselves then there there's these they they'd they'll they're they've this
those through to too under until up very was wasn't we we'd we'll we're we've were weren't what what's when
when's where where's which while who who's whom why why's will with won't would wouldn't you you'd you'll
you're you've your yours yourself yourselves im dont thats yeah yes yea yeh ye nah na ok okay oh ah lol lmao
lmfao haha one two would could really think know going gonna want wanna said say says thing things people
time make made see well even still back way much many good also us get got go goes went need never
always actually literally probably maybe something someone anyone everyone nothing anything everything
though thought sure right didnt doesnt isnt wasnt cant wont youre theyre ive id ill hes shes whats theres
lot lots day days today yesterday tomorrow new old first last next mean means look looks looking come
coming came take took give gave tell told guy guys man bro dude u ur r tho rn idk tbh imo ngl omg wtf
ya yo hey hi hello thanks thank pls please y n bit little big great best better bad worse worst""".split())

# Kept out of anything that prints words on screen.
SLURS = re.compile(r"(nig+(?:er|a|ah|uh)s?|f+a+g+(?:ot|got)?s?|retard(?:ed|s)?|tran+(?:y|ie)s?|paki?s?|"
                   r"chink|spic|kike|coon|wog|gyp(?:sy|o)|tard|dyke|kys)$")

URL = re.compile(r"https?://\S+")
TOKEN_NOISE = re.compile(r"<a?:\w+:\d+>|<[@#][!&]?\d+>|<t:\d+(?::\w)?>")
WORD = re.compile(r"[a-z][a-z']{2,}")
CUSTOM_EMOJI = re.compile(r"<(a?):(\w+):(\d+)>")


def fmt_n(n):
    return f"{int(n):,}"


def day_bounds(since, until):
    lo = datetime.combine(since, datetime.min.time(), UK).timestamp()
    hi = datetime.combine(until, datetime.min.time(), UK).timestamp()
    return int(lo), int(hi)


def year_ago(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year - 1, day=28)


class Extract:
    def __init__(self, data, since, until, hof_picks=None):
        self.data = Path(data)
        picks = json.loads(Path(hof_picks).read_text()) if hof_picks else None
        # The picks file is either a list of slides, or {"slides": [...], "interludes": [{"after", "id"}]}.
        self.hof_picks = picks.get("slides") if isinstance(picks, dict) else picks
        self.interlude_picks = picks.get("interludes", []) if isinstance(picks, dict) else []
        # ... and "iceberg": the stories behind some /iceberg entries, [{"entry", "story", "quote", "count"}].
        self.iceberg_picks = picks.get("iceberg", []) if isinstance(picks, dict) else []
        # ... and "shipwright_crew": the other people who've worked on the bot, in order, as the Shipwright's runners-up.
        self.shipwright_crew = picks.get("shipwright_crew", []) if isinstance(picks, dict) else []
        # ... and "finale": messages where people said what the server means to them, [{"id", "text"}], for the end.
        self.finale_picks = picks.get("finale", []) if isinstance(picks, dict) else []
        self.since, self.until = since, until
        self.lo, self.hi = day_bounds(since, until)
        self.plo, self.phi = day_bounds(year_ago(since), year_ago(until))
        self.yo_lo, self.yo_hi = day_bounds(date(since.year - 1, 1, 1), date(since.year, 1, 1))
        self.ch = sqlite3.connect(f"file:{self.data / 'chronicle.db'}?mode=ro", uri=True)
        self.db = sqlite3.connect(f"file:{self.data / 'database.db'}?mode=ro", uri=True)
        self.discord = json.loads((self.data / "discord.json").read_text())
        self.bots = {r[0] for r in self.ch.execute("SELECT DISTINCT user_id FROM messages WHERE is_bot = 1")}
        self.bots |= {int(k) for k, v in self.discord["people"].items() if v.get("bot")}
        self.bots |= TEST_ACCOUNTS  # counted like a bot: never shown, never in a total
        # Only people still in the server are named anywhere; their messages still count in the totals.
        self.members = {int(k) for k, v in self.discord["people"].items() if v.get("member") and not v.get("bot")} - self.bots
        self.featured = set()
        self.extra_people = {}  # people who have left but are named on purpose, by the picks file
        self.out = {}
        self.bb_start, self.bb_end = self.big_brother_dates()

    def big_brother_dates(self):
        try:
            state = dict(self.q("SELECT key, value FROM bb_state", db=self.db))
            end = self.q("SELECT MAX(closed_at) FROM bb_rounds", db=self.db)[0][0]
        except sqlite3.OperationalError:
            return None, None
        start = int(state.get("game_started_at") or 0)
        day = lambda t: datetime.fromtimestamp(t, UK).date().isoformat()
        return (day(start) if start else None), (day(end) if end else None)

    # ------------------------------------------------------------------ helpers
    def who(self, uid):
        uid = int(uid)
        self.featured.add(uid)
        return str(uid)

    def human(self, uid):
        return uid is not None and int(uid) not in self.bots

    def q(self, sql, params=(), db=None):
        return (db or self.ch).execute(sql, params).fetchall()

    def announcing(self, cid):
        """An announcement channel (announcements, directives, voting): posts there are news, not chat."""
        return (self.discord["channels"].get(str(cid)) or {}).get("type") == 5

    def channel_name(self, cid):
        c = self.discord["channels"].get(str(cid))
        return c["name"] if c else None

    # ------------------------------------------------------------------ chat, one pass
    def shown(self, uid):
        """People the video may name: current members of the server, never bots."""
        return uid is not None and int(uid) in self.members

    def pair_blocked(self, a, b):
        return a is not None and b is not None and frozenset((int(a), int(b))) in EXCLUDED_PAIRS

    # ------------------------------------------------------------------ chat, one pass
    def scan_messages(self):
        """One pass over the year's human messages for everything per-person, per-pair and per-word."""
        per = defaultdict(lambda: Counter())
        days_active = defaultdict(set)
        day_counts = defaultdict(Counter)
        hours = defaultdict(lambda: [0] * 24)
        channels_seen = defaultdict(Counter)
        pairs = Counter()
        night_pairs = Counter()
        months = defaultdict(Counter)
        day_words = defaultdict(Counter)
        laughs = Counter()
        chain, argument = {}, {}
        replied_by = defaultdict(set)
        weekday = {}
        first = []
        longest = None
        # goodnights, checked at the end against each person's later messages; replies to other people,
        # checked against reactions for ratios
        goodnights, sent_at = defaultdict(list), defaultdict(list)
        first_text = {}
        human_replies = []
        jabs = Counter()
        swear_words, swear_by = Counter(), Counter()
        poo_month, poo_day = Counter(), Counter()
        rows = self.ch.execute(
            "SELECT message_id, user_id, content, local_day, local_hour, char_count, word_count, n_attachments, "
            "flags, edited_ts, COALESCE(parent_id, channel_id), msg_type, reply_to, reply_to_user, ts, stickers, attachments "
            "FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 ORDER BY ts", (self.lo, self.hi))
        for (mid, uid, content, day, hour, chars, words, atts, flags, edited, chan, mtype, rto_msg, rto, ts,
             stickers, att_json) in rows:
            c = per[uid]
            text = content or ""
            low = text.lower()
            c["msgs"] += 1
            c["chars"] += chars
            c["words"] += words
            if atts:
                c["files"] += 1
            if stickers and stickers not in ("[]", ""):
                c["stickers"] += 1
            if GIF.search(text) or (att_json and GIF.search(att_json)):
                c["gifs"] += 1
            elif "http" in low:
                c["links"] += 1
            if flags & VOICE_NOTE:
                c["voice"] += 1
            if edited:
                c["edited"] += 1
            letters = [ch for ch in text if ch.isalpha()]
            if len(letters) >= 6 and all(ch.isupper() for ch in letters):
                c["caps"] += 1
            if "?" in text:
                c["questions"] += 1
            if SORRY.search(low):
                c["sorry"] += 1
            bare = low.strip()
            if DRY.match(bare):
                c["dry"] += 1
            if LAUGH_ONLY.match(bare):
                c["laugh_only"] += 1
            if PEACE.search(low):
                c["peace"] += 1
            sw = [m.lastgroup for m in SWEAR.finditer(low)]
            if sw:
                swear_words.update(sw)
                swear_by.update((w, uid) for w in sw)
                c["swears"] += len(sw)
                c["swear_msgs"] += 1
            if POO.search(low):
                c["poo"] += 1
                poo_month[day[:7]] += 1
                poo_day[day] += 1
            if len(bare) <= 40 and GOODNIGHT.search(bare):
                goodnights[uid].append(ts)
            sent_at[uid].append(ts)
            if uid not in first_text and text.strip() and not URL.search(text) and len(text) <= 220 and not self.announcing(chan):
                first_text[uid] = (text, day)
            if hour is not None:
                hours[uid][hour] += 1
                if 1 <= hour < 5:
                    c["night"] += 1
                if 5 <= hour < 8:
                    c["early"] += 1
                if 12 <= hour < 14:
                    c["lunch"] += 1
            if day not in weekday:
                weekday[day] = date.fromisoformat(day).weekday()
            if weekday[day] >= 5:
                c["weekend"] += 1
            days_active[uid].add(day)
            day_counts[uid][day] += 1
            channels_seen[uid][chan] += 1
            if rto is not None and rto != uid and (mtype == "reply" or mtype is None):
                c["replies"] += 1
                if int(rto) in self.bots:
                    c["bot_replies"] += 1
                else:
                    human_replies.append((mid, uid, rto_msg))
                    if JAB.search(low):
                        jabs[(uid, rto)] += 1
                    pairs[(uid, rto)] += 1
                    k = (min(uid, rto), max(uid, rto))
                    if hour is not None and 1 <= hour < 5:
                        night_pairs[k] += 1
                    replied_by[rto_msg].add(uid)
                    # an argument: a reply to a reply to a reply, the same two people taking turns
                    prev = chain.get(rto_msg)
                    run = prev[1] + 1 if prev and prev[0] == k and prev[2] == rto else 2
                    chain[mid] = (k, run, uid)
                    if run > argument.get(k, (0,))[0]:
                        argument[k] = (run, day)
            for name, pat in LAUGHS.items():
                if re.search(pat, low):
                    laughs[name] += 1
            clean = TOKEN_NOISE.sub(" ", URL.sub(" ", low))
            toks = [w.strip("'") for w in WORD.findall(clean)]
            toks = [w for w in toks if len(w) >= 3 and w not in STOP and not SLURS.match(w)]
            months[day[:7]].update(toks)
            day_words[day].update(set(toks))
            c["british"] += sum(1 for w in toks if w in BRITISH)
            if len(first) < 6 and text.strip() and self.shown(uid):
                first.append({"user": uid, "text": text[:140], "ts": ts})
            if self.shown(uid) and (longest is None or chars > longest[0]):
                longest = (chars, uid, day, mid)
        # A fake goodnight: still posting half an hour later, the same night (within four hours).
        for uid, times in goodnights.items():
            later = sent_at[uid]
            for t in times:
                i = bisect.bisect_left(later, t + 1800)
                if i < len(later) and later[i] < t + 4 * 3600:
                    per[uid]["fake_gn"] += 1
        self.human_replies = human_replies
        self.first_text = first_text
        self.jabs = jabs
        self.swear_words, self.swear_by = swear_words, swear_by
        self.poo_month, self.poo_day = poo_month, poo_day
        # Everything below ranks people, so only people who can be shown take part. Totals elsewhere are
        # counted straight from the database and still include everyone.
        keep = lambda u: self.shown(u)
        self.per = {u: c for u, c in per.items() if keep(u)}
        self.days_active = {u: v for u, v in days_active.items() if keep(u)}
        self.day_counts = {u: v for u, v in day_counts.items() if keep(u)}
        self.hours = {u: v for u, v in hours.items() if keep(u)}
        self.channels_seen = {u: v for u, v in channels_seen.items() if keep(u)}
        self.pairs = Counter({p: n for p, n in pairs.items() if keep(p[0]) and keep(p[1])})
        self.night_pairs = Counter({p: n for p, n in night_pairs.items() if keep(p[0]) and keep(p[1])})
        self.argument = {p: v for p, v in argument.items() if keep(p[0]) and keep(p[1])}
        self.replied_by = replied_by
        self.months_words, self.day_words, self.laughs = months, day_words, laughs
        self.first_msgs, self.longest = first, longest

    # ------------------------------------------------------------------ sections
    def numbers(self):
        def totals(lo, hi):
            r = self.q("SELECT COUNT(*), COUNT(DISTINCT user_id), COALESCE(SUM(word_count),0), "
                       "COALESCE(SUM(n_attachments > 0),0), COALESCE(SUM((flags & ?) != 0),0) "
                       "FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0", (VOICE_NOTE, lo, hi))[0]
            return dict(zip(("messages", "people", "words", "files", "voice_notes"), r))

        def reactions(lo, hi):
            # Reactions people put on messages sent in the window, as they stand: every add the history
            # holds, less any taken off since. Counted by the message's date for both years, so they
            # compare like for like, and bots' reactions never count.
            n = 0
            for u, k in self.q("SELECT r.user_id, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) FROM reactions r "
                               "JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? "
                               "GROUP BY r.user_id", (lo, hi)):
                if self.human(u):
                    n += k
            return n
        now, prev = totals(self.lo, self.hi), totals(self.plo, self.phi)
        now["reactions"], prev["reactions"] = reactions(self.lo, self.hi), reactions(self.plo, self.phi)
        self.out["numbers"] = {"now": now, "prev": prev}

    # ------------------------------------------------------------------ awards
    def awards(self):
        per = self.per
        regulars = [u for u, c in per.items() if c["msgs"] >= REGULAR]

        def best(key, pool=None, rate=False, minimum=1, reverse=True):
            pool = pool if pool is not None else per.keys()
            scored = []
            for u in pool:
                c = per[u]
                v = c[key] / c["msgs"] if rate else c[key]
                if c[key] >= minimum:
                    scored.append((v, c[key], u))
            scored.sort(reverse=reverse)
            return scored[:3]

        out = []

        def award(key, title, line, ranked, fmt):
            ranked = [r for r in ranked if self.shown(r[2])]
            if not ranked:
                return
            v, raw, u = ranked[0]
            out.append({"key": key, "title": title, "line": line if isinstance(line, str) else line(v, raw, u),
                        "user": self.who(u), "value": fmt(v, raw, u), "runners": [self.who(r[2]) for r in ranked[1:3]]})

        def counted(counter):
            return [(v, v, u) for u, v in counter.most_common(12) if self.shown(u)][:3]

        pct = lambda v, raw, u: f"{v * 100:.0f}%"
        num = lambda v, raw, u: f"{int(raw):,}"

        award("night_owl", "Night Owl", "of their messages sent between 1am and 5am", best("night", regulars, rate=True), pct)
        award("early_bird", "Early Bird", "of their messages sent before 8am", best("early", regulars, rate=True), pct)
        award("lunch", "Lunch Break", "of their messages sent between 12 and 2pm", best("lunch", regulars, rate=True), pct)
        award("weekend", "Weekend Warrior", "of their messages sent on a Saturday or Sunday", best("weekend", regulars, rate=True), pct)
        one_day = sorted(((max(d.values()), 0, u) for u, d in self.day_counts.items()), reverse=True)[:3]
        top_day = lambda u: max(self.day_counts[u].items(), key=lambda kv: kv[1])[0]
        award("one_day", "One-Day Wonder", lambda v, r, u: f"messages in a single day, on {self.long_day(top_day(u))}",
              one_day, lambda v, r, u: f"{v:,}")
        waffle = sorted(((per[u]["words"] / per[u]["msgs"], 0, u) for u in regulars), reverse=True)[:3]
        award("waffler", "The Waffler", "words per message, on average", waffle, lambda v, r, u: f"{v:.1f}")
        silent = sorted(((per[u]["chars"] / per[u]["msgs"], 0, u) for u in regulars))[:3]
        award("silent", "Short and Sweet", "characters per message, on average", silent, lambda v, r, u: f"{v:.0f}")
        award("shouter", "The Shouter", "of their messages in ALL CAPS", best("caps", regulars, rate=True), pct)
        award("nosey", "Nosey Parker", "of their messages were questions", best("questions", regulars, rate=True), pct)
        award("apologist", "The Apologist", "apologies", best("sorry"), num)
        award("british", "Most British", "innits, mates, quids and cheers", best("british"), num)
        award("perfectionist", "The Perfectionist", "of their messages edited after sending",
              best("edited", regulars, rate=True), pct)
        award("media", "Media Mogul", "messages with a file or picture", best("files"), num)
        award("gif", "GIF Machine", "GIFs sent", best("gifs"), num)
        award("voice", "Voice Note Royalty", "voice notes", best("voice"), num)
        award("sticker", "Sticker Fiend", "stickers sent", best("stickers"), num)
        award("replier", "The Replier", "replies sent", best("replies"), num)
        award("bot_friend", "The Bot's Best Friend", "replies to HMS Victory", best("bot_replies"), num)

        tourist = sorted(((len(v), 0, u) for u, v in self.channels_seen.items()), reverse=True)[:3]
        award("tourist", "The Tourist", "different channels posted in", tourist, lambda v, r, u: f"{v}")
        committed = sorted(((len(v), 0, u) for u, v in self.days_active.items()), reverse=True)[:3]
        n_days = (self.until - self.since).days
        award("committed", "The Committed", f"of {n_days} days with a message", committed, lambda v, r, u: f"{v}")

        partners = defaultdict(set)
        for (a, b), n in self.pairs.items():
            if n >= 3:
                partners[a].add(b)
                partners[b].add(a)
        glue = sorted(((len(s), 0, u) for u, s in partners.items()), reverse=True)[:3]
        award("glue", "The Glue", "different people they traded replies with", glue, lambda v, r, u: f"{v}")

        # Reactions, from people, on messages sent this year.
        given, got, laughs, hearts, memes, own = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
        for reactor, author, emoji, has_file, n in self.q(
                "SELECT r.user_id, r.author_id, r.emoji, m.n_attachments > 0, COUNT(*) FROM reactions r "
                "JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? AND r.action = 'add' "
                "GROUP BY 1, 2, 3, 4", (self.lo, self.hi)):
            if not self.human(reactor):
                continue
            if author == reactor:
                own[reactor] += n
                continue
            given[reactor] += n
            if self.human(author):
                got[author] += n
                if emoji in LAUGH_REACTS or any(s in emoji.lower() for s in ("kek", "laugh", "lmao", "lol")):
                    laughs[author] += n
                if emoji in HEARTS:
                    hearts[author] += n
                if has_file:
                    memes[author] += n
        award("hype", "Hype Machine", "reactions given", counted(given), num)
        award("crowd", "Crowd Pleaser", "reactions received", counted(got), num)
        award("comedian", "The Comedian", "laughing reactions on their messages", counted(laughs), num)
        award("heartthrob", "Heartthrob", "hearts on their messages", counted(hearts), num)
        award("meme", "Meme Lord", "reactions on the pictures and clips they posted", counted(memes), num)
        award("own_fan", "Own Biggest Fan", "reactions on their own messages", counted(own), num)
        award("fake_gn", "The Fake Goodnight", "goodnights, then still typing half an hour later", best("fake_gn"), num)
        award("dry", "The Dry Texter", "messages that were just \"ok\", \"yeah\" or \"fair\"", best("dry"), num)
        award("laugh_only", "The Laugh Track", "messages that were just \"lol\" or 😭", best("laugh_only"), num)
        # A ratio: a reply with more reactions than the message it answered (five at least), from
        # people other than the two involved, as the reactions stand now.
        score = Counter()
        for mid, reactor, author, n in self.q(
                "SELECT r.message_id, r.user_id, r.author_id, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) FROM reactions r "
                "JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? - 86400 AND m.ts < ? GROUP BY 1, 2, 3",
                (self.lo, self.hi)):
            if self.human(reactor) and reactor != author and n > 0:
                score[mid] += 1
        ratios = Counter(uid for mid, uid, parent in self.human_replies if score[mid] >= 5 and score[mid] > score[parent])
        award("ratio", "Ratio King", "replies with more reactions than the message they answered", counted(ratios), num)

        sent_m, got_m, self.mention_pairs = Counter(), Counter(), Counter()
        for author, target, n in self.q(
                "SELECT user_id, target_id, COUNT(*) FROM mentions WHERE ts >= ? AND ts < ? AND kind = 'user' "
                "GROUP BY user_id, target_id", (self.lo, self.hi)):
            if self.human(author) and self.human(target) and author != target:
                sent_m[author] += n
                got_m[target] += n
                if self.shown(author) and self.shown(target):
                    self.mention_pairs[(min(author, target), max(author, target))] += n
        award("celeb", "Local Celeb", "times @mentioned", counted(got_m), num)
        award("gossip", "The Gossip", "@mentions of other people", counted(sent_m), num)
        emo = Counter()
        for u, n in self.q("SELECT user_id, SUM(n) FROM emoji_uses WHERE ts >= ? AND ts < ? GROUP BY user_id",
                           (self.lo, self.hi)):
            if self.human(u):
                emo[u] = n
        award("emoji", "Emoji Artist", "emoji used", counted(emo), num)

        gaps = defaultdict(list)
        for u, gap in self.q(
                "SELECT m.user_id, m.ts - p.ts FROM messages m JOIN messages p ON p.message_id = m.reply_to "
                "WHERE m.ts >= ? AND m.ts < ? AND m.is_bot = 0 AND (m.msg_type = 'reply' OR m.msg_type IS NULL) "
                "AND p.user_id != m.user_id AND p.is_bot = 0", (self.lo, self.hi)):
            if gap >= 0 and u in per:
                gaps[u].append(gap)
        fast = sorted((statistics.median(g), 0, u) for u, g in gaps.items() if len(g) >= 1000)[:3]
        award("fastest", "Fastest Fingers", "seconds to reply, typically", fast, lambda v, r, u: f"{v:.0f}")

        starters, killers = self.conversations()
        award("starter", "Conversation Starter", "quiet channels they brought back to life", counted(starters), num)
        kill_rate = sorted(((killers[u] / per[u]["msgs"] * 1000, killers[u], u) for u in regulars if killers[u]),
                           reverse=True)[:3]
        award("killer", "Conversation Killer", "last words before two hours of daytime silence", kill_rate,
              lambda v, r, u: f"{int(r):,}")

        hof = Counter()
        for mid in self.hof_ids():
            row = self.q("SELECT user_id, ts FROM messages WHERE message_id = ?", (mid,))
            if row and self.lo <= row[0][1] < self.hi and self.shown(row[0][0]):
                hof[row[0][0]] += 1
        award("hall_of_famer", "Hall of Famer", "messages in the Hall of Fame", counted(hof), num)

        def ledger(pattern):
            c = Counter()
            for u, n in self.q("SELECT user_id, COUNT(*) FROM user_transactions WHERE ts >= ? AND ts < ? AND reason LIKE ? "
                               "GROUP BY user_id", (self.lo, self.hi, pattern), db=self.db):
                c[int(u)] = n
            return c
        award("welcomer", "The Welcomer", "new members welcomed", counted(ledger("Welcomed a new member%")), num)
        award("wordle", "Wordle Wizard", "HMS Wordles solved", counted(ledger("HMS Wordle solve%")), num)
        award("bump", "Bump Champion", "server bumps on DISBOARD", counted(ledger("DISBOARD bump reward%")), num)
        award("tree", "Tree Hugger", "times they watered the tree", counted(ledger("Tree watering reward%")), num)
        award("oracle", "The Oracle", "predictions called right", counted(ledger("Prediction win:%")), num)
        roasted = Counter({int(u): n for u, n in self.q("SELECT user_id, count FROM roast_targets", db=self.db)})
        award("roasted", "Most Roasted", "times on the end of /roast", counted(roasted), num)

        before = dict(self.q("SELECT user_id, COUNT(*) FROM messages WHERE ts < ? AND is_bot = 0 GROUP BY user_id",
                             (self.lo,)))
        prev_window = dict(self.q("SELECT user_id, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                                  "GROUP BY user_id", (self.plo, self.phi)))
        rookies = sorted(((per[u]["msgs"], u) for u in per if before.get(u, 0) < 100 and self.shown(u)), reverse=True)[:12]
        glow = sorted(((per[u]["msgs"] - prev_window.get(u, 0), u) for u in per
                       if prev_window.get(u, 0) >= 100 and self.shown(u)), reverse=True)[:6]
        award("rookie", "Rookie of the Year", "messages since their first ever", [(n, n, u) for n, u in rookies[:5]], num)
        award("glowup", "Glow-up of the Year", "more messages than the same stretch last year",
              [(n, n, u) for n, u in glow[:5]], lambda v, r, u: f"+{int(v):,}")

        self.drama(award, counted, num, out)
        self.staff(award, counted, num)
        self.out["awards"] = out
        self.out["rookies"] = [{"user": self.who(u), "n": n, "first": min(self.days_active[u]), "before": before.get(u, 0)}
                               for n, u in rookies[:12]]
        self.out["glowups"] = [{"user": self.who(u), "n": per[u]["msgs"], "prev": prev_window.get(u, 0)}
                               for _, u in glow[:6]]

    def drama(self, award, counted, num, out):
        """The drama page: two people who argue all the time and talk all the time, the biggest simp, the regular
        nobody answers, the peacemaker, AutoMod's favourite and the nickname changer."""
        name = lambda u: self.discord["people"].get(str(u), {}).get("name", "someone")
        # Frenemies: insults traded both ways (three at least each way), among people who never stop talking.
        jab = self.jabs
        duos = sorted(((jab[(a, b)] + jab[(b, a)], a, b) for (a, b) in {tuple(sorted(k)) for k in jab}
                       if min(jab[(a, b)], jab[(b, a)]) >= 3 and self.shown(a) and self.shown(b) and not self.pair_blocked(a, b)), reverse=True)
        if duos:
            n, a, b = duos[0]
            talk = self.pairs[(a, b)] + self.pairs[(b, a)]
            out.append({"key": "frenemies", "title": "Frenemies", "a": self.who(a), "b": self.who(b), "value": f"{n:,}",
                        "line": f"of their {talk:,} replies to each other were \"shut up\", \"idiot\" or \"clown\"",
                        "runners": []})
        hearts = Counter()
        for reactor, author, n in self.q(
                "SELECT r.user_id, r.author_id, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) FROM reactions r JOIN messages m "
                "ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? AND r.emoji IN (%s) GROUP BY 1, 2"
                % ",".join("?" * len(HEARTS)), (self.lo, self.hi, *HEARTS)):
            if n > 0 and reactor != author and self.shown(reactor) and self.shown(author) and not self.pair_blocked(reactor, author):
                hearts[(reactor, author)] = n
        simps = [(n, n, a) for (a, b), n in hearts.most_common(3)]
        target = {a: b for (a, b), _ in hearts.most_common(3)}
        award("simp", "Biggest Simp", lambda v, r, u: f"hearts on {name(target[u])}'s messages", simps, num)
        # Shouting into the void: the regular whose messages most often got no reply and no reaction.
        reacted = {m for (m,) in self.q(
            "SELECT r.message_id FROM reactions r JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? "
            "AND r.user_id != r.author_id GROUP BY 1 HAVING SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) > 0",
            (self.lo, self.hi))}
        regulars = {u for u, c in self.per.items() if c["msgs"] >= REGULAR}
        unheard = Counter()
        for mid, u in self.q("SELECT message_id, user_id FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0", (self.lo, self.hi)):
            if u in regulars and mid not in self.replied_by and mid not in reacted:
                unheard[u] += 1
        void = sorted(((unheard[u] / self.per[u]["msgs"], unheard[u], u) for u in regulars), reverse=True)[:3]
        award("void", "Shouting into the Void", "of their messages got no reply and no reaction", void,
              lambda v, r, u: f"{v * 100:.0f}%")
        award("peacemaker", "The Peacemaker", "times they said \"calm down\", \"chill out\" or \"guys stop\"",
              [(c["peace"], c["peace"], u) for u, c in sorted(self.per.items(), key=lambda kv: -kv[1]["peace"])[:3]
               if c["peace"]], num)
        blocked = Counter(u for (u,) in self.q("SELECT user_id FROM audit_log WHERE action = 'automod_block_message' "
                                                "AND ts >= ? AND ts < ?", (self.lo, self.hi)))
        award("automod", "AutoMod's Favourite", "messages blocked by AutoMod", counted(blocked), num)
        nicks = Counter(u for (u,) in self.q("SELECT user_id FROM member_events WHERE action = 'nick' AND ts >= ? AND ts < ?",
                                             (self.lo, self.hi)))
        award("identity", "Identity Crisis", "nickname changes", counted(nicks), num)

    def staff(self, award, counted, num):
        """The staff page. Mod cases and tickets come from Wick's and Ticket Tool's logs (mod_logs.json, the
        whole year); server changes from the audit log, which starts in August; the Shipwright from the
        bot's own history."""
        try:
            logs = json.loads((self.data / "mod_logs.json").read_text())
        except FileNotFoundError:
            return
        usernames = {k: int(v) for k, v in logs["usernames"].items()}
        cases, night, tickets = Counter(), Counter(), Counter()
        for m in logs["logs"]:
            t = datetime.fromisoformat(m["ts"]).timestamp()
            if not (self.lo <= t < self.hi) or not m["embeds"]:
                continue
            f = {x["name"].rstrip(":"): x["value"] for x in m["embeds"][0].get("fields") or []}
            if m["bot"] == "wick" and "Case" in f and "Moderator" in f:
                mod = re.search(r"`([^`]+)`", f["Moderator"])
                uid = usernames.get(mod.group(1)) if mod else None
                if uid and self.human(uid):
                    cases[uid] += 1
                    if datetime.fromtimestamp(t, UK).hour < 6:
                        night[uid] += 1
            elif m["bot"] == "ticket-tool" and "Ticket Owner" in f:
                owner = re.search(r"\d{15,}", f["Ticket Owner"])
                # everyone who spoke in the ticket apart from whoever opened it
                for _, uid in re.findall(r"(\d+) - <@!?(\d+)>", f.get("Users in transcript", "")):
                    if not (owner and uid == owner.group(0)) and self.human(int(uid)):
                        tickets[int(uid)] += 1
        jobs = Counter({u: cases[u] + tickets[u] for u in set(cases) | set(tickets)})
        msgs = lambda u: self.per[u]["msgs"] if u in self.per else 0
        award("hardest", "Hardest Worker", lambda v, r, u: f"mod cases and tickets ({cases[u]:,} and {tickets[u]:,})",
              counted(jobs), num)
        lowkey = sorted(((jobs[u] / max(msgs(u), 1), jobs[u], u) for u in jobs if jobs[u] >= 50 and self.shown(u)), reverse=True)
        award("lowkey", "Low-key Hardest Worker", lambda v, r, u: f"cases and tickets, and only {msgs(u):,} messages all year",
              lowkey[:3], num)
        award("ticket_hero", "Ticket Hero", "tickets worked", counted(tickets), num)
        award("night_shift", "Night Shift", "mod cases between midnight and 6am", counted(night), num)

        # The Shipwright: every update to the bot this year, wherever it was committed, and what it went on to say.
        since, until = (datetime.fromtimestamp(x, UK).isoformat() for x in (self.lo, self.hi))
        try:
            updates = int(subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), "rev-list", "--count",
                                          "--no-merges", "--all", f"--since={since}", f"--until={until}"],
                                         capture_output=True, text=True, check=True).stdout)
        except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
            updates = 0
        said = self.q("SELECT COUNT(*) FROM messages WHERE user_id = ? AND ts >= ? AND ts < ?", (HMS_VICTORY, self.lo, self.hi))[0][0]
        if updates:
            award("shipwright", "The Shipwright", f"updates to HMS Victory, which sent {said:,} messages this year",
                  [(updates, updates, DEVELOPER)] + [(0, 0, int(u)) for u in self.shipwright_crew], num)

        # Server Architect: changes to channels, permissions, roles and the server's settings, by hand or through
        # HMS Victory. The bot's own changes count for whoever its reason names, or for its developer when it
        # gives none (their scripts); Big Brother, raid lockdowns and the Halloween icons run themselves.
        built_kinds = ("channel_", "overwrite_", "role_", "guild_update", "automod_rule", "onboarding_", "emoji_", "sticker_")
        built = Counter()
        for act, uid, reason in self.q("SELECT action, user_id, reason FROM audit_log WHERE ts >= ? AND ts < ?",
                                       (self.lo, self.hi)):
            if not act.startswith(built_kinds):
                continue
            if uid == HMS_VICTORY:
                r = (reason or "").strip()
                if r.startswith(("Big Brother", "Anti-raid", "Halloween")):
                    continue
                named = re.search(r"\b(?:by|at) ([\w.]+?)(?:'s request)?$", r)
                uid = usernames.get(named.group(1)) if named else DEVELOPER
            if uid and self.human(uid):
                built[uid] += 1
        award("architect", "Server Architect", "changes to the server", counted(built), num)

    def personal(self):
        """Every member's own Wrapped, for the personal card and video: their numbers, when and where they
        talk, their people, their habits, what they won, and who they are (the habit they do most compared
        with everyone else). Current members with PERSONAL_MIN messages; a video from VIDEO_MIN."""
        per = self.per
        ranked = sorted(per, key=lambda u: -per[u]["msgs"])
        rank = {u: i + 1 for i, u in enumerate(ranked)}
        prev = dict(self.q("SELECT user_id, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                           "GROUP BY user_id", (self.plo, self.phi)))
        known = self.discord["people"]

        def ref(u, n):
            p = known.get(str(u), {})
            return {"user": str(u), "name": p.get("name", "someone"), "avatar": p.get("avatar"), "n": n}

        # reactions people put on each other's messages, as they stand
        got, laughs, hearts, fans, gave, heart_pairs, laugh_pairs = (Counter() for _ in range(7))
        for reactor, author, emoji, n in self.q(
                "SELECT r.user_id, r.author_id, r.emoji, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) FROM reactions r "
                "JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? GROUP BY 1, 2, 3",
                (self.lo, self.hi)):
            if n <= 0 or reactor == author or not self.human(reactor) or not self.human(author):
                continue
            got[author] += n
            gave[reactor] += n
            fans[(reactor, author)] += n
            if emoji in LAUGH_REACTS or any(k in emoji.lower() for k in ("kek", "laugh", "lmao", "lol")):
                laughs[author] += n
                laugh_pairs[(reactor, author)] += n
            if emoji in HEARTS:
                hearts[author] += n
                heart_pairs[(reactor, author)] += n
        emoji = defaultdict(Counter)
        for u, e, eid, n in self.q("SELECT user_id, emoji, emoji_id, SUM(n) FROM emoji_uses WHERE ts >= ? AND ts < ? "
                                   "GROUP BY 1, 2, 3", (self.lo, self.hi)):
            emoji[u][(e, eid)] += n
        medals = defaultdict(Counter)
        try:
            for u, tier in self.q("SELECT ub.user_id, b.rarity FROM user_badges ub JOIN badges b ON b.id = ub.badge_id "
                                  "WHERE ub.awarded_at >= ? AND ub.awarded_at < ?", (self.lo, self.hi), db=self.db):
                medals[int(u)][tier] += 1
        except sqlite3.OperationalError:
            pass
        casino = {}
        try:
            for u, n, net, best in self.q("SELECT user_id, COUNT(*), SUM(net), MAX(net) FROM casino_results "
                                          "WHERE timestamp >= ? AND timestamp < ? GROUP BY 1", (self.lo, self.hi), db=self.db):
                casino[int(u)] = {"games": n, "net": net, "best": max(best, 0)}
        except sqlite3.OperationalError:
            pass
        hof = Counter()
        for mid in self.hof_ids():
            r = self.q("SELECT user_id, ts FROM messages WHERE message_id = ?", (mid,))
            if r and self.lo <= r[0][1] < self.hi:
                hof[r[0][0]] += 1
        won = defaultdict(list)
        for a in self.out.get("awards", []):
            for u in (a.get("user"), a.get("a"), a.get("b")):
                if u:
                    won[int(u)].append(a)
        outs, ins = defaultdict(Counter), defaultdict(Counter)
        for (a, b), n in self.pairs.items():
            outs[a][b] += n
            ins[b][a] += n
        top_swear = {}
        for (w, u), n in self.swear_by.items():
            if n > top_swear.get(u, ("", 0))[1]:
                top_swear[u] = (w, n)

        def streak(days):
            ds = sorted(date.fromisoformat(d) for d in days)
            best = run = 1
            for a, b in zip(ds, ds[1:]):
                run = run + 1 if (b - a).days == 1 else 1
                best = max(best, run)
            return best if ds else 0

        # Who you are: the habit you're most unusual at, against everyone with VIDEO_MIN messages.
        # Word the line by how unusual they are ("more X than Y% of us"), per year-end notes.
        personas = [("night", "THE NIGHT OWL", "more late-night messages than {b}% of us", "night_owl"),
                    ("early", "THE EARLY BIRD", "more early mornings than {b}% of us", "early_bird"),
                    ("weekend", "THE WEEKENDER", "more weekend messages than {b}% of us", "weekend"),
                    ("questions", "THE CURIOUS ONE", "more questions asked than {b}% of us", "nosey"),
                    ("caps", "THE SHOUTER", "more ALL CAPS messages than {b}% of us", "shouter"),
                    ("laugh_only", "THE LAUGH TRACK", "more pure-laugh replies than {b}% of us", "comedian"),
                    ("dry", "THE DRY TEXTER", "more dry one-word replies than {b}% of us", "waffler"),
                    ("swear_msgs", "THE POTTY MOUTH", "more swearing than {b}% of us", "hype"),
                    ("files", "THE PHOTOGRAPHER", "more pictures & files than {b}% of us", "media"),
                    ("gifs", "THE GIF MACHINE", "more GIFs than {b}% of us", "meme"),
                    ("stickers", "THE STICKER FIEND", "more stickers than {b}% of us", "sticker"),
                    ("replies", "THE REPLY GUY", "more direct replies than {b}% of us", "glue"),
                    ("poo", "THE POO ENTHUSIAST", "more mentions of poo than {b}% of us", "emoji")]
        base = [u for u in per if per[u]["msgs"] >= VIDEO_MIN]
        rates = {k: sorted(per[u][k] / per[u]["msgs"] for u in base) for k, _, _, _ in personas}

        # Who you are, most impressive first: an award you won in the main video; then a top-20 place in the
        # whole server for something; then the habit you're most unusual at.
        favourite = ["shipwright", "architect", "hardest", "lowkey", "ticket_hero", "night_shift", "comedian", "heartthrob",
                     "celeb", "hall_of_famer", "crowd", "meme", "hype", "glue", "starter", "night_owl", "early_bird",
                     "committed", "one_day", "rookie", "glowup"]
        order = {k: i for i, k in enumerate(favourite)}
        boasts = [("laughs", "THE COMEDIAN", "laughs on your messages", "comedian"),
                  ("hearts", "THE HEARTTHROB", "hearts on your messages", "heartthrob"),
                  ("reacts", "THE CROWD PLEASER", "reactions on your messages", "crowd"),
                  ("hof", "THE HALL OF FAMER", "messages in the Hall of Fame", "hall_of_famer"),
                  ("streak", "THE EVER-PRESENT", "days in a row", "committed"),
                  ("night", "THE NIGHT OWL", "messages between 1am and 5am", "night_owl"),
                  ("early", "THE EARLY BIRD", "messages before 8am", "early_bird"),
                  ("stickers", "THE STICKER FIEND", "stickers", "sticker"),
                  ("gifs", "THE GIF MACHINE", "GIFs", "meme"),
                  ("voice", "THE VOICE", "voice notes", "voice"),
                  ("files", "THE PHOTOGRAPHER", "pictures and files", "media"),
                  ("swears", "THE POTTY MOUTH", "swears", "hype"),
                  ("poo", "THE POO ENTHUSIAST", "mentions of poo", "emoji"),
                  ("questions", "THE CURIOUS ONE", "questions", "nosey"),
                  ("caps", "THE SHOUTER", "messages in ALL CAPS", "shouter"),
                  ("replies", "THE REPLY GUY", "replies", "glue")]
        streaks = {u: streak(self.day_counts.get(u, {})) for u in per if per[u]["msgs"] >= PERSONAL_MIN}
        value = lambda u, k: {"laughs": laughs[u], "hearts": hearts[u], "reacts": got[u], "hof": hof[u],
                              "streak": streaks.get(u, 0)}.get(k, per[u][k])
        board = {k: sorted((value(u, k) for u in streaks), reverse=True) for k, _, _, _ in boasts}

        # Your circle: eleven ways someone can matter to you; each person gets the five that stand out most for
        # them (their strongest against what's typical for that kind across everyone with a video).
        pings = Counter()
        for a, b, n in self.q("SELECT user_id, target_id, COUNT(*) FROM mentions WHERE ts >= ? AND ts < ? AND kind = 'user' "
                              "GROUP BY 1, 2", (self.lo, self.hi)):
            if a != b and self.shown(a) and self.shown(b):
                pings[(a, b)] += n
        shuts = Counter()
        top = self.q("SELECT emoji_id, COUNT(*) n FROM reactions WHERE lower(emoji) = 'shut' AND emoji_id IS NOT NULL "
                     "GROUP BY 1 ORDER BY n DESC LIMIT 1")
        if top:
            for a, b, n in self.q("SELECT r.user_id, r.author_id, COUNT(*) FROM reactions r JOIN messages m ON m.message_id = r.message_id "
                                  "WHERE m.ts >= ? AND m.ts < ? AND r.action = 'add' AND r.emoji_id = ? GROUP BY 1, 2",
                                  (self.lo, self.hi, top[0][0])):
                if a != b and self.human(a):
                    shuts[(a, b)] += n
        index = defaultdict(lambda: defaultdict(Counter))  # index[u][angle][other] = n
        for angle, pairs, towards in (("fan", fans, True), ("react", fans, False), ("pinged_by", pings, True),
                                      ("pings", pings, False), ("hearts", heart_pairs, True), ("laughs", laugh_pairs, True),
                                      ("shut", shuts, True), ("you_reply", self.pairs, False), ("reply_you", self.pairs, True)):
            for (a, b), n in pairs.items():
                if towards:
                    index[b][angle][a] += n
                else:
                    index[a][angle][b] += n
        for (a, b), n in self.night_pairs.items():
            index[a]["night"][b] += n
            index[b]["night"][a] += n
        for (a, b), n in self.jabs.items():
            index[a]["rival"][b] += n
            index[b]["rival"][a] += n
        angles = ["fan", "react", "pinged_by", "pings", "night", "rival", "hearts", "laughs", "shut", "you_reply", "reply_you"]
        video = [u for u in per if per[u]["msgs"] >= VIDEO_MIN]
        typical = {a: max(statistics.median([max(index[u][a].values(), default=0) for u in video] or [1]), 1) for a in angles}

        def circle(u):
            # each kind's top person (people can come up more than once), the five that stand out most
            options = []
            for a in angles:
                other, n = next(((o, n) for o, n in index[u][a].most_common(6) if self.shown(o) and not self.pair_blocked(u, o)), (None, 0))
                if other and n >= 3:
                    options.append((n / typical[a], a, other, n))
            return [{"k": a, **ref(other, n)} for _, a, other, n in sorted(options, reverse=True)[:5]]

        # Your biggest hits: your three most-reacted messages with words in them, outside announcement channels (no links, not too long), as the reactions
        # stand, from people other than you.
        msg_reacts, msg_total, msg_author = defaultdict(Counter), Counter(), {}
        for mid, reactor, author, e, eid, n in self.q(
                "SELECT r.message_id, r.user_id, r.author_id, r.emoji, r.emoji_id, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) "
                "FROM reactions r JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? GROUP BY 1, 2, 4, 5",
                (self.lo, self.hi)):
            if n > 0 and reactor != author and self.human(reactor):
                msg_reacts[mid][(e, eid)] += n
                msg_total[mid] += n
                msg_author[mid] = author
        by_author = defaultdict(list)
        for mid, n in msg_total.items():
            by_author[msg_author[mid]].append((n, mid))

        def hits(u):
            out = []
            for n, mid in sorted(by_author.get(u, []), reverse=True)[:20]:
                row = self.q("SELECT content, local_day, COALESCE(parent_id, channel_id) FROM messages WHERE message_id = ?", (mid,))
                if (row and row[0][0] and row[0][0].strip() and not URL.search(row[0][0]) and len(row[0][0]) <= 160
                        and not self.announcing(row[0][2])):
                    out.append({"text": row[0][0], "day": row[0][1], "n": n,
                                "reactions": [{"e": e, "id": str(i) if i else None, "n": k} for (e, i), k in msg_reacts[mid].most_common(4)]})
                    if len(out) == 3:
                        break
            return out

        # Highlights: the stats each person stands out for most, against everyone with a card, so the vibe
        # scene and the card show what's actually notable about them (poo only for the people who bring it up).
        spots = ["laughs", "hearts", "reacts", "given", "swears", "poo", "gifs", "stickers", "voice", "files", "questions",
                 "caps", "hof", "badges", "casino"]

        def spot(u, k):
            if k == "given":
                return gave[u]
            if k == "badges":
                return sum(medals[u].values())
            if k == "casino":
                return (casino.get(u) or {}).get("games", 0)
            return value(u, k)
        spot_board = {k: sorted(spot(u, k) for u in streaks) for k in spots}

        def highlights(u):
            out = []
            for k in spots:
                n = spot(u, k)
                if n >= 3:
                    out.append((bisect.bisect_left(spot_board[k], n) / len(spot_board[k]), n, k))
            return [{"k": k, "n": n, "pct": round(p * 100)} for p, n, k in sorted(out, reverse=True)[:6]]

        def persona(u, c):
            mine = sorted(won.get(u, []), key=lambda a: order.get(a["key"], len(order)))
            if mine:
                a = mine[0]
                line = re.sub(r"\btheir\b", "your", re.sub(r"\bthey\b", "you", f"{a['value']} {a['line']}"))
                return {"title": a["title"].upper(), "line": line, "icon": a.get("icon") or a["key"]}
            best = None
            for k, title, label, ic in boasts:
                n = value(u, k)
                if n < 10:
                    continue
                place = bisect.bisect_left([-x for x in board[k]], -n) + 1
                if place <= 20 and (not best or place < best[0]):
                    best = (place, title, label, n, ic)
            if best:
                place, title, label, n, ic = best
                return {"title": title,
                        "line": (f"No one had more: {fmt_n(n)} {label}" if place == 1
                                 else f"#{place} in the server: {fmt_n(n)} {label}"),
                        "icon": ic}
            return habit(c)

        def habit(c):
            best = None
            for k, title, line, ic in personas:
                if c[k] < 5:
                    continue
                rate = c[k] / c["msgs"]
                beat = bisect.bisect_left(rates[k], rate) / max(len(rates[k]), 1)
                if beat >= 0.6 and (not best or (beat, rate) > best[:2]):
                    best = (beat, rate, k, title, line, ic)
            if not best:
                return {"title": "THE ALL-ROUNDER", "line": "a bit of everything, all year", "icon": "celeb"}
            beat, rate, k, title, line, ic = best
            b = min(99, max(60, int(beat * 100)))
            return {"title": title, "line": line.format(b=b, n=c[k]), "beat": b, "icon": ic}

        # Signature Words (server-lift vocabulary) + Longest Message in a single pass over 2026 human messages.
        STOP_WORDS = {
            "that", "this", "with", "have", "from", "they", "what", "your", "just", "like", "dont", "been", "were",
            "will", "about", "there", "their", "would", "could", "should", "really", "think", "know", "when", "then",
            "them", "into", "only", "some", "very", "much", "more", "also", "here", "well", "good", "yeah", "okay",
            "still", "because", "going", "actually", "literally", "though", "something", "someone", "anyone", "everyone",
            "nothing", "everything", "make", "made", "mean", "feel", "want", "need", "look", "even", "back", "over",
            "after", "before", "time", "people", "thing", "things", "right", "never", "always", "where", "which",
            "while", "being", "than", "other", "same", "wait", "said", "getting", "doing", "trying", "saying", "coming",
            "having", "making", "taking", "seeing", "knowing", "looking", "thinking", "didnt", "cant", "wont", "isnt",
            "wasnt", "arent", "werent", "doesnt", "havent", "hadnt", "couldnt", "wouldnt", "shouldnt", "youre", "thats",
            "theres", "theyre", "whats", "lets", "gonna", "wanna", "gotta", "kinda", "sorta", "dunno", "prolly",
            "maybe", "probably", "pretty", "quite", "rather", "almost", "already", "might", "must", "shall", "used",
            "work", "working", "works", "worked", "year", "years", "today", "tomorrow", "yesterday", "tonight",
            "morning", "night", "week", "month", "days", "hours", "hour", "mins", "minutes", "first", "last", "next",
            "soon", "later", "once", "ever", "many", "most", "such", "both", "each", "every", "either", "neither",
            "none", "plus", "basically", "honestly", "seriously", "definitely", "totally", "obviously", "apparently",
            "generally", "usually", "especially", "although", "unless", "until", "since", "during", "without", "within",
            "through", "between", "among", "around", "against", "under", "above", "below", "down", "away", "again",
            "further", "true", "false", "real", "nice", "cool", "great", "best", "better", "worse", "worst", "hard",
            "easy", "long", "high", "little", "small", "large", "sure", "fine", "fair", "alright", "lmao", "lmfao",
            "rofl", "haha", "hahaha", "hahahaha", "hehe", "tmrw", "smth", "smthn", "bout", "wut", "yall", "nope",
            "yeah", "yep", "yup", "fuck", "shit", "bitch", "damn", "hell", "crap", "arse", "dick", "cock", "piss",
            "twat", "wank", "cunt", "https", "http", "tenor", "giphy", "view", "discord", "discordapp", "html", "webp",
            "attachment", "attachments", "media", "channel", "server", "thread", "message", "give", "gave", "take",
            "took", "come", "came", "knew", "tell", "told", "find", "found", "keep", "kept", "start", "started", "stop",
            "stopped", "seem", "seems", "call", "called", "play", "played", "playing", "read", "write", "post", "posted",
            "send", "sent", "watch", "watched", "looked", "seen", "felt", "love", "hate", "hope", "wish", "help",
            "tried", "guess", "meant", "remember", "forget", "forgot", "hear", "heard", "talk", "talking", "talked",
            "listen", "live", "living", "turn", "turned", "move", "moved", "open", "close", "closed", "show", "shown",
            "check", "checked", "wrong", "left", "home", "house", "room", "hand", "head", "face", "name", "part",
            "place", "point", "case", "fact", "idea", "sort", "kind", "type", "stuff", "half", "full", "whole", "done",
            "went", "gone", "does", "need", "needs", "want", "wants", "gets", "makes", "goes",
        }
        TOK_STRIP = re.compile(r"https?://\S+|<a?:\w+:\d+>|<[@#][!&]?\d+>")
        TOK_WORD = re.compile(r"[a-z]{4,}")
        SEASON_STOP = STOP_WORDS | {
            "test", "please", "thank", "thanks", "sorry", "hello", "doing", "using", "found", "still", "might", "every",
        }
        active_set = {u for u in ranked if per[u]["msgs"] >= PERSONAL_MIN}
        twin_pool = [u for u in ranked if per[u]["msgs"] >= VIDEO_MIN and self.shown(u)]
        word_msgs = defaultdict(Counter)
        srv_word_msgs = Counter()
        total_human_msgs = 0
        longest_msg = {}
        excl = Counter()
        ellip = Counter()
        q_msgs = defaultdict(lambda: [0, 0, 0, 0])
        q_words = defaultdict(lambda: [Counter(), Counter(), Counter(), Counter()])
        for uid, txt, lday in self.q(
                "SELECT user_id, content, local_day FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                "AND content IS NOT NULL AND length(content) >= 4", (self.lo, self.hi)):
            total_human_msgs += 1
            cleaned = TOK_STRIP.sub(" ", txt.lower().replace("'", ""))
            if uid in active_set:
                plain_len = len(TOK_STRIP.sub("", txt).strip())
                if plain_len > longest_msg.get(uid, (0, ""))[0]:
                    longest_msg[uid] = (plain_len, lday)
                if "!" in txt:
                    excl[uid] += 1
                if "..." in txt:
                    ellip[uid] += 1
                q_idx = (int(lday[5:7]) - 1) // 3 if lday else 0
                q_msgs[uid][q_idx] += 1
            uniq = {w for w in TOK_WORD.findall(cleaned) if w not in STOP_WORDS}
            if not uniq:
                continue
            for w in uniq:
                srv_word_msgs[w] += 1
                if uid in active_set:
                    word_msgs[uid][w] += 1
                    if w not in SEASON_STOP:
                        q_words[uid][q_idx][w] += 1

        total_human_msgs = max(total_human_msgs, 1)

        def word_scores_for(u, min_cnt=5, min_srv=12, min_lift=1.8):
            m_u = max(per[u]["msgs"], 1)
            scored = []
            for w, cnt in word_msgs[u].items():
                scnt = srv_word_msgs[w]
                if cnt < min_cnt or scnt < min_srv:
                    continue
                s_rate = scnt / total_human_msgs
                if s_rate > 0.12:
                    continue
                lift = (cnt / m_u) / s_rate
                if lift < min_lift:
                    continue
                scored.append((lift * math.log1p(cnt), w, cnt, lift))
            scored.sort(reverse=True)
            return scored

        def top_words_for(u):
            scored = word_scores_for(u, min_cnt=5, min_srv=12, min_lift=1.8)
            if len(scored) < 8:
                seen = {w for _, w, _, _ in scored}
                for item in word_scores_for(u, min_cnt=3, min_srv=6, min_lift=1.2):
                    if item[1] not in seen:
                        scored.append(item)
                        seen.add(item[1])
            return [{"w": w, "n": cnt, "lift": round(lift, 1)} for _, w, cnt, lift in scored[:8]]

        # Server Life DB helpers (loaded ahead of Server Twin so 10-signal matching can use released games & bots).
        def safe_q(sql, params=()):
            try:
                return self.q(sql, params, db=self.db)
            except sqlite3.OperationalError:
                return []

        wallets = {}
        rich_rows = safe_q("SELECT user_id, balance FROM ukpence WHERE balance > 0 ORDER BY balance DESC")
        for idx_r, (uid_s, bal) in enumerate(rich_rows, 1):
            try:
                wallets[int(uid_s)] = (int(bal), idx_r)
            except ValueError:
                pass

        bb_status = {}
        for uid_s, st in safe_q("SELECT user_id, status FROM bb_housemates WHERE joined_at >= ? AND joined_at < ?", (self.lo, self.hi)):
            bb_status[int(uid_s)] = st
        bb_msgs = Counter({int(u): n for u, n in safe_q("SELECT user_id, COUNT(*) FROM bb_messages WHERE at >= ? AND at < ? GROUP BY 1", (self.lo, self.hi))})
        bb_diary = Counter({int(u): n for u, n in safe_q("SELECT user_id, COUNT(*) FROM bb_diary WHERE created_at >= ? AND created_at < ? GROUP BY 1", (self.lo, self.hi))})

        roasts = Counter({int(u): n for u, n in safe_q("SELECT target_id, COUNT(*) FROM recent_roasts WHERE target_id IS NOT NULL AND created_at >= ? AND created_at < ? GROUP BY 1", (self.lo, self.hi)) if u})
        glazes = Counter({int(u): n for u, n in safe_q("SELECT target_id, COUNT(*) FROM recent_glazes WHERE target_id IS NOT NULL AND created_at >= ? AND created_at < ? GROUP BY 1", (self.lo, self.hi)) if u})
        shuts_got = Counter({int(u): n for u, n in safe_q("SELECT user_id, count FROM shut_counts WHERE count > 0") if str(u).isdigit()})

        wordle_s = {int(u): (n, s or 0) for u, n, s in safe_q("SELECT user_id, COUNT(*), SUM(solved) FROM wordle_results WHERE opened_at >= ? AND opened_at < ? GROUP BY 1", (self.lo, self.hi))}
        xword_s = {int(u): (n, s or 0) for u, n, s in safe_q("SELECT user_id, COUNT(*), SUM(solved) FROM crossword_results WHERE opened_at >= ? AND opened_at < ? GROUP BY 1", (self.lo, self.hi))}
        kart_s = {int(u): (n, w or 0) for u, n, w in safe_q(
            "SELECT kr.user_id, COUNT(*), SUM(CASE WHEN kr.place = 1 THEN 1 ELSE 0 END) "
            "FROM kart_results kr JOIN kart_races k ON k.id = kr.race_id "
            "WHERE kr.user_id IS NOT NULL AND k.ended >= ? AND k.ended < ? GROUP BY 1", (self.lo, self.hi))}
        spit_s = {int(u): (best or 0, n) for u, best, n in safe_q("SELECT user_id, MAX(score), COUNT(*) FROM spitfire_runs WHERE started >= ? AND started < ? GROUP BY 1", (self.lo, self.hi))}
        paper_s = {int(u): (best or 0, n) for u, best, n in safe_q("SELECT user_id, MAX(score), COUNT(*) FROM paperboy_runs WHERE started >= ? AND started < ? GROUP BY 1", (self.lo, self.hi))}
        climb_s = {int(u): (best or 0, n) for u, best, n in safe_q("SELECT user_id, MAX(height), COUNT(*) FROM climb_runs WHERE started >= ? AND started < ? GROUP BY 1", (self.lo, self.hi))}
        guessr_s = {int(u): (d, pts or 0) for u, d, pts in safe_q("SELECT user_id, COUNT(DISTINCT date), COALESCE(SUM(score), 0) FROM guessr_guesses WHERE at >= ? AND at < ? GROUP BY 1", (self.lo, self.hi))}
        pvp_w, pvp_l = Counter(), Counter()
        for w_id, l_id in safe_q("SELECT winner_id, loser_id FROM pvp_results WHERE outcome = 'win' AND timestamp >= ? AND timestamp < ?", (self.lo, self.hi)):
            if w_id:
                pvp_w[int(w_id)] += 1
            if l_id:
                pvp_l[int(l_id)] += 1

        # Additional chronicle signals for 10-signal Server Twin & Your Quirks / Your 2026 Eras.
        react_taste = defaultdict(Counter)
        react_given_ns = defaultdict(Counter)
        react_got_ns = defaultdict(Counter)
        for u, author_id, e, eid, n in self.q(
                "SELECT user_id, author_id, emoji, emoji_id, COUNT(*) FROM reactions "
                "WHERE ts >= ? AND ts < ? AND action = 'add' GROUP BY 1, 2, 3, 4", (self.lo, self.hi)):
            if u in active_set:
                react_taste[u][(e, eid)] += n
                if author_id != u:
                    react_given_ns[u][(e, eid)] += n
            if author_id in active_set and author_id != u:
                react_got_ns[author_id][(e, eid)] += n

        # Non-bot-channel monologues & turn burstiness (consecutive messages within 60s in the same channel).
        mono_skip_kw = ("casino", "bot", "spam", "count", "command", "arcade", "log")
        skip_ch_ids = set()
        for u_ch_map in (self.channels_seen or {}).values():
            for cid in u_ch_map:
                if cid not in skip_ch_ids and any(k in (self.channel_name(cid) or "").lower() for k in mono_skip_kw):
                    skip_ch_ids.add(cid)

        last_ch = last_u = None
        last_ts = run_len = 0
        run_day = ""
        max_mono = {}
        turns = Counter()
        turn_msgs = Counter()
        for cid, uid, ts, lday in self.q(
                "SELECT COALESCE(parent_id, channel_id), user_id, ts, local_day FROM messages "
                "WHERE ts >= ? AND ts < ? AND is_bot = 0 ORDER BY 1, ts", (self.lo, self.hi)):
            if cid in skip_ch_ids or any(k in (self.channel_name(cid) or "").lower() for k in mono_skip_kw):
                skip_ch_ids.add(cid)
                if last_u in active_set and run_len:
                    turns[last_u] += 1
                    turn_msgs[last_u] += run_len
                    if run_len > max_mono.get(last_u, (0, "", None))[0]:
                        max_mono[last_u] = (run_len, run_day, self.channel_name(last_ch) or "a channel")
                last_ch = last_u = None
                run_len = 0
                continue
            if cid == last_ch and uid == last_u and (ts - last_ts) <= 60:
                run_len += 1
            else:
                if last_u in active_set and run_len:
                    turns[last_u] += 1
                    turn_msgs[last_u] += run_len
                    if run_len > max_mono.get(last_u, (0, "", None))[0]:
                        max_mono[last_u] = (run_len, run_day, self.channel_name(last_ch) or "a channel")
                run_len = 1
                run_day = lday
            last_ch, last_u, last_ts = cid, uid, ts
        if last_u in active_set and run_len:
            turns[last_u] += 1
            turn_msgs[last_u] += run_len
            if run_len > max_mono.get(last_u, (0, "", None))[0]:
                max_mono[last_u] = (run_len, run_day, self.channel_name(last_ch) or "a channel")

        burst_avg = {u: round(turn_msgs[u] / max(turns[u], 1), 2) for u in active_set}

        # Median reply speed & deleted messages
        reply_spds = defaultdict(list)
        for uid, diff in self.q(
                "SELECT m.user_id, m.ts - p.ts FROM messages m JOIN messages p ON m.reply_to = p.message_id "
                "WHERE m.ts >= ? AND m.ts < ? AND m.is_bot = 0 AND m.ts >= p.ts AND (m.ts - p.ts) <= 3600",
                (self.lo, self.hi)):
            if uid in active_set:
                reply_spds[uid].append(diff)
        reply_med, reply_n = {}, {}
        for u, spds in reply_spds.items():
            spds.sort()
            reply_med[u] = int(spds[len(spds) // 2])
            reply_n[u] = len(spds)
        med_pool_vals = sorted(reply_med[u] for u in twin_pool if u in reply_med)
        reply_faster_pct = {}
        if med_pool_vals:
            for u, med in reply_med.items():
                slower = sum(1 for v_m in med_pool_vals if v_m > med)
                reply_faster_pct[u] = min(99, max(1, round(slower * 100 / len(med_pool_vals))))

        deleted_cnt = Counter({
            u: n for u, n in self.q(
                "SELECT user_id, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 AND deleted_ts IS NOT NULL GROUP BY 1",
                (self.lo, self.hi)) if u in active_set
        })

        TONE_SPECS = (
            ("ellip", 'ELLIPSES "..."', lambda u: ellip[u], "trailing-off messages"),
            ("excl", 'EXCLAMATIONS "!"', lambda u: excl[u], "excited messages"),
            ("sorry", '"SORRY"s', lambda u: per[u]["sorry"], "apologies sent"),
            ("caps", "ALL CAPS", lambda u: per[u]["caps"], "full-volume messages"),
        )
        tone_rates = {
            k: sorted(fn(u) / max(per[u]["msgs"], 1) for u in twin_pool)
            for k, _, fn, _ in TONE_SPECS
        }

        def quirks_for(u):
            c = per[u]
            m_tot = max(c["msgs"], 1)
            mono = max_mono.get(u)
            rg = react_given_ns[u].most_common(1)
            rr = react_got_ns[u].most_common(1)
            best_tone = None
            for k, lb, fn, sub in TONE_SPECS:
                cnt = fn(u)
                if cnt < 5:
                    continue
                pct_rank = bisect.bisect_left(tone_rates[k], cnt / m_tot) / max(len(tone_rates[k]), 1)
                if not best_tone or (pct_rank, cnt) > (best_tone[0], best_tone[1]):
                    pct_v = cnt * 100 / m_tot
                    pct_s = f"{pct_v:.1f}%" if pct_v < 10 else f"{round(pct_v)}%"
                    best_tone = (pct_rank, cnt, lb, f"{pct_s} of msgs · {sub}")
            lg = laughs[u]
            return {
                "mono": {"n": mono[0], "day": mono[1], "ch": mono[2].split("｜")[-1]} if (mono and mono[0] >= 3) else None,
                "burst": burst_avg.get(u, 1.0),
                "reply_sec": reply_med.get(u),
                "reply_n": reply_n.get(u, 0),
                "reply_faster_pct": reply_faster_pct.get(u),
                "edits": c["edited"],
                "edit_pct": round(c["edited"] * 100 / m_tot, 1),
                "deleted": deleted_cnt.get(u, 0),
                "tone": best_tone and {"label": best_tone[2], "n": best_tone[1], "sub": best_tone[3]},
                "react_given": rg and {"e": rg[0][0][0], "id": str(rg[0][0][1]) if rg[0][0][1] else None, "n": rg[0][1]} or None,
                "react_got": rr and {"e": rr[0][0][0], "id": str(rr[0][0][1]) if rr[0][0][1] else None, "n": rr[0][1]} or None,
                "laugh_every": round(c["msgs"] / lg) if lg >= 10 else None,
            }

        # Nickname Eras & Seasonal Word Eras
        nick_hist = defaultdict(list)
        for u, det_json in self.q(
                "SELECT user_id, detail FROM member_events WHERE action = 'nick' AND ts >= ? AND ts < ? ORDER BY ts",
                (self.lo, self.hi)):
            if u not in active_set or not det_json:
                continue
            try:
                nk = json.loads(det_json).get("new")
            except (ValueError, TypeError):
                continue
            if nk and (not nick_hist[u] or nick_hist[u][-1].lower() != nk.lower()):
                nick_hist[u].append(nk)

        QUARTERS = (("WINTER", "JAN - MAR"), ("SPRING", "APR - JUN"), ("SUMMER", "JUL - SEP"), ("AUTUMN", "OCT - DEC"))

        def eras_for(u):
            m_tot = max(per[u]["msgs"], 1)
            seasons = []
            used_w = set()
            qm_list = q_msgs[u]
            qw_list = q_words[u]
            for q_idx, (qlab, qspan) in enumerate(QUARTERS):
                qm = qm_list[q_idx]
                if qm < 15:
                    continue
                best = None
                for min_c in (5, 3):
                    for w, cnt in qw_list[q_idx].items():
                        if cnt < min_c or w in used_w:
                            continue
                        yr_cnt = word_msgs[u][w]
                        if yr_cnt < min_c:
                            continue
                        sc = ((cnt / qm) / (yr_cnt / m_tot)) * math.log1p(cnt)
                        if not best or sc > best[0]:
                            best = (sc, w, cnt)
                    if best:
                        break
                if best:
                    used_w.add(best[1])
                    seasons.append({"q": qlab, "span": qspan, "msgs": qm, "w": best[1], "n": best[2]})
            nks = nick_hist.get(u, [])
            if len(nks) <= 4:
                nk_samples = nks
            else:
                idxs = sorted({0, (len(nks) - 1) // 3, (2 * (len(nks) - 1)) // 3, len(nks) - 1})
                nk_samples = [nks[i] for i in idxs]
            return {"seasons": seasons, "nick_changes": len(nks), "nicks": nk_samples}

        BLOCKED_CMD_WORDS = ("county", "counties", "dex", "catch", "spawn", "admin", "test", "debug")
        cmd_uses = defaultdict(Counter)
        for u, cname, n in self.q("SELECT user_id, name, COUNT(*) FROM interactions WHERE ts >= ? AND ts < ? AND kind = 'command' AND name IS NOT NULL GROUP BY 1, 2", (self.lo, self.hi)):
            if u in active_set and not any(b in cname.lower() for b in BLOCKED_CMD_WORDS):
                cmd_uses[u][cname.lower()] += n

        voice_ch = defaultdict(Counter)
        for u, ch_id, n in self.q("SELECT user_id, channel_id, COUNT(*) FROM voice_events WHERE ts >= ? AND ts < ? AND channel_id IS NOT NULL GROUP BY 1, 2", (self.lo, self.hi)):
            if u in active_set:
                voice_ch[u][ch_id] += n

        circle_map = defaultdict(Counter)
        for u in active_set:
            for other, n in outs[u].items():
                if self.shown(other) and other != u:
                    circle_map[u][other] += n * 1.5
        for (a, b), n in pings.items():
            if a in active_set and b != a and self.shown(b):
                circle_map[a][b] += n * 1.0
        for (reactor, author), n in fans.items():
            if reactor in active_set and author != reactor and self.shown(author):
                circle_map[reactor][author] += n * 0.5

        # 20-Signal Behavioural Server Twin:
        #   Timing (5): 24h clock, weekdays, seasons, exact days, reply speed
        #   Writing (7): msg length, burstiness, reply habit, edits, questions, tone/caps, swear & banter
        #   Expression (4): lift vocab, media mix, typed emojis, reaction taste
        #   Social (4): channels, social circle, give/get react balance, games & voice
        def l2_dict(pairs):
            d = dict(pairs)
            norm = math.sqrt(sum(v * v for v in d.values())) or 1.0
            return {k: v / norm for k, v in d.items()}

        def l2_list(vals):
            norm = math.sqrt(sum(x * x for x in vals)) or 1.0
            return [x / norm for x in vals]

        def vocab_vec(u):
            m_u = max(per[u]["msgs"], 1)
            scored = []
            for w, cnt in word_msgs[u].items():
                scnt = srv_word_msgs[w]
                if cnt < 3 or scnt < 5:
                    continue
                s_rate = scnt / total_human_msgs
                if s_rate > 0.25:
                    continue
                lift = (cnt / m_u) / s_rate
                if lift < 0.8:
                    continue
                scored.append((math.log1p(cnt) * math.sqrt(lift), w))
            scored.sort(reverse=True)
            return l2_dict((w, sc) for sc, w in scored[:350])

        def hour_vec(u):
            return l2_list(self.hours.get(u, [0] * 24))

        def weekday_vec(u):
            d_arr = [0] * 7
            for ds, n in self.day_counts.get(u, {}).items():
                d_arr[date.fromisoformat(ds).weekday()] += n
            return l2_list(d_arr)

        def month_vec(u):
            m_arr = [0] * 12
            for ds, n in self.day_counts.get(u, {}).items():
                m_arr[int(ds[5:7]) - 1] += n
            return l2_list(m_arr)

        def day_vec(u):
            return l2_dict(self.day_counts.get(u, {}).items())

        def chan_vec(u):
            return l2_dict(self.channels_seen.get(u, Counter()).most_common(15))

        def emoji_vec(u):
            return l2_dict((k, math.sqrt(n)) for k, n in emoji.get(u, Counter()).most_common(30))

        def react_vec(u):
            return l2_dict((k, math.sqrt(n)) for k, n in react_taste.get(u, Counter()).most_common(30))

        def server_life_vec(u):
            feats = []
            if u in wordle_s and wordle_s[u][0] > 0:
                feats.append(("wordle", math.log1p(wordle_s[u][0])))
            if u in xword_s and xword_s[u][0] > 0:
                feats.append(("xword", math.log1p(xword_s[u][0])))
            if u in kart_s and kart_s[u][0] > 0:
                feats.append(("kart", math.log1p(kart_s[u][0])))
            if u in spit_s and spit_s[u][1] > 0:
                feats.append(("spitfire", math.log1p(spit_s[u][1])))
            if u in paper_s and paper_s[u][1] > 0:
                feats.append(("paperboy", math.log1p(paper_s[u][1])))
            if u in climb_s and climb_s[u][1] > 0:
                feats.append(("climb", math.log1p(climb_s[u][1])))
            if u in guessr_s and guessr_s[u][0] > 0:
                feats.append(("guessr", math.log1p(guessr_s[u][0])))
            if pvp_w[u] + pvp_l[u] > 0:
                feats.append(("pvp", math.log1p(pvp_w[u] + pvp_l[u])))
            if u in casino and casino[u]["games"] > 0:
                feats.append(("casino", math.log1p(casino[u]["games"])))
            if u in bb_status and bb_msgs[u] > 0:
                feats.append(("bb", math.log1p(bb_msgs[u])))
            if roasts[u] > 0:
                feats.append(("roasts", math.log1p(roasts[u])))
            if glazes[u] > 0:
                feats.append(("glazes", math.log1p(glazes[u])))
            if per[u]["voice"] > 0:
                feats.append(("voice_notes", math.log1p(per[u]["voice"])))
            for cname, cnt in cmd_uses.get(u, Counter()).most_common(10):
                feats.append(("cmd:" + cname, math.log1p(cnt)))
            for ch_id, cnt in voice_ch.get(u, Counter()).most_common(10):
                feats.append(("vc:" + str(ch_id), math.log1p(cnt)))
            return l2_dict(feats) if feats else {}

        med_default = med_pool_vals[len(med_pool_vals) // 2] if med_pool_vals else 40
        SCALAR_SPECS = (
            ("reply_speed", "REPLY SPEED", "spd", lambda u, c, m: math.log1p(reply_med.get(u, med_default))),  # 0
            ("msg_len", "WORDS / MSG", "dec", lambda u, c, m: c["words"] / m),                              # 1
            ("burst", "BURSTINESS", "xdec", lambda u, c, m: burst_avg.get(u, 1.0)),                         # 2
            ("replies", "REPLIES", "pct", lambda u, c, m: c["replies"] / m),                                # 3
            ("edits", "EDITS", "pct", lambda u, c, m: c["edited"] / m),                                     # 4
            ("questions", "QUESTIONS", "pct", lambda u, c, m: c["questions"] / m),                          # 5
            ("excl", "EXCLAMATIONS", "pct", lambda u, c, m: excl[u] / m),                                   # 6
            ("ellip", "ELLIPSES", "pct", lambda u, c, m: ellip[u] / m),                                     # 7
            ("caps", "ALL CAPS", "pct", lambda u, c, m: c["caps"] / m),                                     # 8
            ("sorry", "SORRYs", "pct", lambda u, c, m: c["sorry"] / m),                                     # 9
            ("swear_msgs", "SWEARS", "pct", lambda u, c, m: c["swear_msgs"] / m),                           # 10
            ("laugh_only", "LAUGHS", "pct", lambda u, c, m: c["laugh_only"] / m),                           # 11
            ("dry", "DRY REPLIES", "pct", lambda u, c, m: c["dry"] / m),                                    # 12
            ("files", "PHOTOS", "pct", lambda u, c, m: c["files"] / m),                                     # 13
            ("gifs", "GIFS", "pct", lambda u, c, m: c["gifs"] / m),                                         # 14
            ("stickers", "STICKERS", "pct", lambda u, c, m: c["stickers"] / m),                             # 15
            ("links", "LINKS", "pct", lambda u, c, m: c["links"] / m),                                      # 16
            ("react_gave", "REACTS GIVEN", "pct", lambda u, c, m: gave[u] / m),                             # 17
            ("react_got", "REACTS GOT", "pct", lambda u, c, m: got[u] / m),                                 # 18
            ("night", "LATE NIGHT", "pct", lambda u, c, m: c["night"] / m),                                 # 19
            ("weekend", "WEEKENDS", "pct", lambda u, c, m: c["weekend"] / m),                               # 20
        )

        def raw_scalars(u):
            c = per[u]
            m = max(c["msgs"], 1)
            return [fn(u, c, m) for _, _, _, fn in SCALAR_SPECS]

        sc_raw_pool = {u: raw_scalars(u) for u in twin_pool}
        n_tp = max(len(twin_pool), 1)
        sc_mean = [sum(sc_raw_pool[u][i] for u in twin_pool) / n_tp for i in range(len(SCALAR_SPECS))]
        sc_std = [
            max(math.sqrt(sum((sc_raw_pool[u][i] - sc_mean[i]) ** 2 for u in twin_pool) / n_tp), 1e-6)
            for i in range(len(SCALAR_SPECS))
        ]

        def scalar_data(u):
            r = sc_raw_pool[u] if u in sc_raw_pool else raw_scalars(u)
            zs = [max(-3.0, min(3.0, (r[i] - sc_mean[i]) / sc_std[i])) for i in range(len(SCALAR_SPECS))]
            return (zs, r)

        pool_w = {u: vocab_vec(u) for u in twin_pool}
        pool_h = {u: hour_vec(u) for u in twin_pool}
        pool_dow = {u: weekday_vec(u) for u in twin_pool}
        pool_mo = {u: month_vec(u) for u in twin_pool}
        pool_day = {u: day_vec(u) for u in twin_pool}
        pool_ch = {u: chan_vec(u) for u in twin_pool}
        pool_em = {u: emoji_vec(u) for u in twin_pool}
        pool_rx = {u: react_vec(u) for u in twin_pool}
        pool_sl = {u: server_life_vec(u) for u in twin_pool}
        pool_sc = {u: scalar_data(u) for u in twin_pool}

        def dot_d(a, b):
            return sum(a[k] * b[k] for k in (a.keys() & b.keys()))

        def dot_l(a, b):
            return sum(x * y for x, y in zip(a, b))

        def circle_sim(u, v):
            cu = {k: val for k, val in circle_map.get(u, {}).items() if k != v}
            cv = {k: val for k, val in circle_map.get(v, {}).items() if k != u}
            if not cu or not cv:
                return 0.0, None
            nu = math.sqrt(sum(x * x for x in cu.values())) or 1.0
            nv = math.sqrt(sum(x * x for x in cv.values())) or 1.0
            common = cu.keys() & cv.keys()
            if not common:
                return 0.0, None
            c_cos = sum((cu[k] / nu) * (cv[k] / nv) for k in common)
            mutual_candidates = [
                (min(cu[k], cv[k]), k) for k in common
                if cu[k] >= 5 and cv[k] >= 5 and not self.pair_blocked(u, k) and not self.pair_blocked(v, k)
            ]
            best_m = max(mutual_candidates)[1] if mutual_candidates else None
            return min(1.0, math.sqrt(max(0.0, c_cos)) * 1.25), best_m

        def fmt_trait_val(u, idx_s, val, fkind):
            if fkind == "spd":
                sec = reply_med.get(u, med_default)
                return f"{sec}s" if sec < 60 else f"{sec // 60}m {sec % 60}s"
            if fkind == "dec":
                return f"{val:.1f}"
            if fkind == "xdec":
                return f"{val:.2f}×"
            pct_v = val * 100
            return f"{pct_v:.1f}%" if pct_v < 10 else f"{round(pct_v)}%"

        SIGNAL_SPECS = (
            ("clock", "24H CLOCK", "time", 0.09),
            ("weekday", "WEEKDAYS", "time", 0.04),
            ("months", "SEASONS", "time", 0.04),
            ("days", "SAME DAYS", "time", 0.05),
            ("reply_speed", "REPLY SPEED", "time", 0.04),
            ("msg_len", "MSG LENGTH", "write", 0.05),
            ("burst", "BURSTINESS", "write", 0.04),
            ("replies", "REPLY HABIT", "write", 0.05),
            ("edits", "EDIT HABIT", "write", 0.03),
            ("questions", "QUESTIONS", "write", 0.04),
            ("tone", "TONE & CAPS", "write", 0.04),
            ("banter", "SWEAR & BANTER", "write", 0.04),
            ("vocab", "VOCABULARY", "expr", 0.10),
            ("media", "MEDIA MIX", "expr", 0.04),
            ("emoji", "TYPED EMOJIS", "expr", 0.05),
            ("reacts", "REACTION TASTE", "expr", 0.06),
            ("channels", "CHANNELS", "social", 0.07),
            ("circle", "SOCIAL CIRCLE", "social", 0.06),
            ("react_bal", "GIVE / GET REACTS", "social", 0.03),
            ("server_life", "GAMES & VOICE", "social", 0.04),
        )

        def pair_metrics(u, v):
            wu = pool_w[u] if u in pool_w else vocab_vec(u)
            hu = pool_h[u] if u in pool_h else hour_vec(u)
            dwu = pool_dow[u] if u in pool_dow else weekday_vec(u)
            mou = pool_mo[u] if u in pool_mo else month_vec(u)
            dyu = pool_day[u] if u in pool_day else day_vec(u)
            chu = pool_ch[u] if u in pool_ch else chan_vec(u)
            emu = pool_em[u] if u in pool_em else emoji_vec(u)
            rxu = pool_rx[u] if u in pool_rx else react_vec(u)
            slu = pool_sl[u] if u in pool_sl else server_life_vec(u)
            zu = pool_sc[u][0] if u in pool_sc else scalar_data(u)[0]

            wv = pool_w[v] if v in pool_w else vocab_vec(v)
            hv = pool_h[v] if v in pool_h else hour_vec(v)
            dwv = pool_dow[v] if v in pool_dow else weekday_vec(v)
            mov = pool_mo[v] if v in pool_mo else month_vec(v)
            dyv = pool_day[v] if v in pool_day else day_vec(v)
            chv = pool_ch[v] if v in pool_ch else chan_vec(v)
            emv = pool_em[v] if v in pool_em else emoji_vec(v)
            rxv = pool_rx[v] if v in pool_rx else react_vec(v)
            slv = pool_sl[v] if v in pool_sl else server_life_vec(v)
            zv = pool_sc[v][0] if v in pool_sc else scalar_data(v)[0]

            s1 = lambda idx: math.exp(-0.55 * abs(zu[idx] - zv[idx]))
            s_grp = lambda idxs: math.exp(-0.45 * math.sqrt(sum((zu[i] - zv[i]) ** 2 for i in idxs) / len(idxs)))

            ci_sim, mutual_id = circle_sim(u, v)
            sv = {
                "clock": max(0.0, dot_l(hu, hv)),
                "weekday": max(0.0, dot_l(dwu, dwv)),
                "months": max(0.0, dot_l(mou, mov)),
                "days": max(0.0, dot_d(dyu, dyv)),
                "reply_speed": s1(0) if (u in reply_med and v in reply_med) else None,
                "msg_len": s1(1),
                "burst": s1(2),
                "replies": s1(3),
                "edits": s1(4),
                "questions": s1(5),
                "tone": s_grp((6, 7, 8, 9)),
                "banter": s_grp((10, 11, 12)),
                "vocab": min(1.0, math.sqrt(max(0.0, dot_d(wu, wv))) * 1.45),
                "media": s_grp((13, 14, 15, 16)),
                "emoji": min(1.0, math.sqrt(max(0.0, dot_d(emu, emv))) * 1.15),
                "reacts": min(1.0, math.sqrt(max(0.0, dot_d(rxu, rxv))) * 1.15),
                "channels": max(0.0, dot_d(chu, chv)),
                "circle": ci_sim,
                "react_bal": s_grp((17, 18)),
                "server_life": max(0.0, dot_d(slu, slv)) if (slu or slv) else None,
            }

            w_tot = 0.0
            num = 0.0
            for k, _, _, wt in SIGNAL_SPECS:
                val = sv[k]
                if val is not None:
                    w_tot += wt
                    num += wt * val
            sim = num / w_tot if w_tot else 0.0
            return (sim, sv, mutual_id)

        # Direct-interaction weights & per-user ranks across twin_pool so matching
        # prioritises real chatmates without changing the 20 behavioural similarity scores.
        pool_set = set(twin_pool)
        dir_talk = defaultdict(Counter)
        for u_t in twin_pool:
            for v_t, n in outs[u_t].items():
                if v_t in pool_set and v_t != u_t:
                    dir_talk[u_t][v_t] += 1.5 * n
        for (a, b), n in pings.items():
            if a in pool_set and b in pool_set and a != b:
                dir_talk[a][b] += 1.0 * n
        for (a, b), n in fans.items():
            if a in pool_set and b in pool_set and a != b:
                dir_talk[a][b] += 0.35 * n

        sym_talk = defaultdict(Counter)
        for u_t in twin_pool:
            for v_t, val in dir_talk[u_t].items():
                sym_talk[u_t][v_t] += val
                sym_talk[v_t][u_t] += val

        talk_rank = {
            u_t: {v_t: idx + 1 for idx, (v_t, _) in enumerate(sym_talk[u_t].most_common())}
            for u_t in twin_pool
        }

        def twin_edge_key(sim, u_a, u_b):
            if u_a in pool_set and u_b in pool_set:
                d_ab, d_ba = dir_talk[u_a][u_b], dir_talk[u_b][u_a]
                ru, rv = talk_rank[u_a].get(u_b, 999), talk_rank[u_b].get(u_a, 999)
            else:
                d_ab = 1.5 * outs[u_a][u_b] + 1.0 * pings.get((u_a, u_b), 0) + 0.35 * fans.get((u_a, u_b), 0)
                d_ba = 1.5 * outs[u_b][u_a] + 1.0 * pings.get((u_b, u_a), 0) + 0.35 * fans.get((u_b, u_a), 0)
                ru = rv = 999
            talk = d_ab + d_ba
            min_d = min(d_ab, d_ba)
            bi_rp = outs[u_a][u_b] + outs[u_b][u_a] + pings.get((u_a, u_b), 0) + pings.get((u_b, u_a), 0)
            fam = min(1.0, math.log1p(talk) / math.log1p(300))
            if min_d >= 4.0 and bi_rp >= 6 and ((ru <= 25 and rv <= 25) or talk >= 80):
                return (3, sim + 0.08 * fam)
            if min_d >= 1.5 and talk >= 6.0:
                return (2, sim + 0.08 * fam)
            if talk >= 1.0:
                return (1, sim + 0.08 * fam)
            return (0, sim)

        # Symmetric 1-to-1 mutual twin matching across twin_pool:
        # greedy interaction-tiered edges lock in mutual pairs so twin(A) == B iff twin(B) == A,
        # without locking zero-interaction strangers into mutual pairs.
        all_pairs = []
        for idx_i, u_a in enumerate(twin_pool):
            for u_b in twin_pool[idx_i + 1:]:
                if self.pair_blocked(u_a, u_b):
                    continue
                m_ab = pair_metrics(u_a, u_b)
                if m_ab[0] > 0.25:
                    ek = twin_edge_key(m_ab[0], u_a, u_b)
                    if ek[0] >= 1:
                        all_pairs.append((ek, u_a, u_b, m_ab))
        all_pairs.sort(key=lambda x: x[0], reverse=True)
        mutual_pair = {}
        for _, u_a, u_b, m_ab in all_pairs:
            if u_a not in mutual_pair and u_b not in mutual_pair:
                mutual_pair[u_a] = (u_b, m_ab, True)
                mutual_pair[u_b] = (u_a, m_ab, True)

        TRAIT_INDICES = (0, 1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 14, 15, 16, 19, 20)

        def twin_for(u):
            if not twin_pool:
                return None
            wu = pool_w[u] if u in pool_w else vocab_vec(u)
            hu = pool_h[u] if u in pool_h else hour_vec(u)
            chu = pool_ch[u] if u in pool_ch else chan_vec(u)
            emu = pool_em[u] if u in pool_em else emoji_vec(u)
            rxu = pool_rx[u] if u in pool_rx else react_vec(u)
            zu, ru = pool_sc[u] if u in pool_sc else scalar_data(u)

            if u in mutual_pair:
                v, m_uv, is_mutual = mutual_pair[u]
            else:
                best = None
                for cand_v in twin_pool:
                    if cand_v == u or self.pair_blocked(u, cand_v):
                        continue
                    m_cand = pair_metrics(u, cand_v)
                    if m_cand[0] <= 0.25:
                        continue
                    ek = twin_edge_key(m_cand[0], u, cand_v)
                    if not best or ek > best[0]:
                        best = (ek, cand_v, m_cand)
                if not best:
                    return None
                v, m_uv, is_mutual = best[1], best[2], False

            sim, sv, mutual_id = m_uv
            wv = pool_w[v]
            shared_w = sorted(
                ((wu[w] * wv[w], w) for w in (wu.keys() & wv.keys()) if word_msgs[u][w] >= 3 and word_msgs[v][w] >= 3),
                reverse=True,
            )
            if len(shared_w) < 3:
                seen_sw = {w for _, w in shared_w}
                extra = []
                for w in (word_msgs[u].keys() & word_msgs[v].keys()):
                    if w in seen_sw or word_msgs[u][w] < 5 or word_msgs[v][w] < 5:
                        continue
                    s_rate = srv_word_msgs[w] / total_human_msgs
                    if s_rate > 0.12:
                        continue
                    sc = min(word_msgs[u][w], word_msgs[v][w]) / max(srv_word_msgs[w], 1)
                    extra.append((sc, w))
                extra.sort(reverse=True)
                shared_w.extend(extra[:3 - len(shared_w)])
            shared_h = max(range(24), key=lambda h: hu[h] * pool_h[v][h])
            chv = pool_ch[v]
            shared_ch_id = max((chu.keys() & chv.keys()), key=lambda c: chu[c] * chv[c], default=None)
            emv = pool_em[v]
            shared_em_k = max((emu.keys() & emv.keys()), key=lambda e: emu[e] * emv[e], default=None)
            if not shared_em_k:
                rxv = pool_rx[v]
                shared_em_k = max((rxu.keys() & rxv.keys()), key=lambda e: rxu[e] * rxv[e], default=None)

            # Top 3 concrete chat-style traits that u and v share cleanly.
            zv, rv = pool_sc[v]
            trait_cands = []
            for idx_s in TRAIT_INDICES:
                _, label, fkind, _ = SCALAR_SPECS[idx_s]
                if fkind == "spd":
                    if u not in reply_med or v not in reply_med:
                        continue
                elif fkind == "dec":
                    if ru[idx_s] < 1.0 and rv[idx_s] < 1.0:
                        continue
                elif fkind == "pct":
                    if ru[idx_s] < 0.005 and rv[idx_s] < 0.005:
                        continue
                z_u, z_v = zu[idx_s], zv[idx_s]
                same_side = (1.0 + 0.35 * min(abs(z_u), abs(z_v))) if z_u * z_v > 0 else 0.75
                sc = (1.0 / (0.25 + abs(z_u - z_v))) * same_side
                trait_cands.append((sc, label, fmt_trait_val(u, idx_s, ru[idx_s], fkind), fmt_trait_val(v, idx_s, rv[idx_s], fkind)))
            trait_cands.sort(reverse=True)
            style_traits = [{"label": lb, "you": yv, "them": tv} for _, lb, yv, tv in trait_cands[:3]]

            breakdown = [
                {"k": k, "label": lb, "cat": cat, "pct": round(sv[k] * 100) if sv[k] is not None else None}
                for k, lb, cat, _ in SIGNAL_SPECS
            ]

            mutual_name = known.get(str(mutual_id), {}).get("name") if mutual_id else None
            score = max(1, min(99, round(sim * 100)))
            return {
                **ref(v, score),
                "score": score,
                "signals": len(SIGNAL_SPECS),
                "mutual_twin": is_mutual,
                "breakdown": breakdown,
                "style_traits": style_traits,
                "words": [w for _, w in shared_w[:3]],
                "channel": (self.channel_name(shared_ch_id) or "").split("｜")[-1] if shared_ch_id else None,
                "emoji": {"e": shared_em_k[0], "id": str(shared_em_k[1]) if shared_em_k[1] else None} if shared_em_k else None,
                "mutual": mutual_name,
                "hour": shared_h,
            }

        # Rank boards for picking each person's 4 standout arcade highlights cleanly.
        arc_boards = {
            "wordle": sorted((v[1], v[0]) for v in wordle_s.values()),
            "xword": sorted(v[1] for v in xword_s.values()),
            "kart": sorted((v[1], v[0]) for v in kart_s.values()),
            "spitfire": sorted(v[0] for v in spit_s.values()),
            "paperboy": sorted(v[0] for v in paper_s.values()),
            "climb": sorted(v[0] for v in climb_s.values()),
            "guessr": sorted((v[0], v[1]) for v in guessr_s.values()),
            "pvp": sorted((pvp_w[u] + pvp_l[u]) for u in (pvp_w.keys() | pvp_l.keys())),
            "casino": sorted(v["games"] for v in casino.values()),
        }

        def arc_pct(key, val):
            b = arc_boards[key]
            return (bisect.bisect_left(b, val) + 1) / len(b) if b else 0.0

        def life_for(u):
            cands = []
            if u in wordle_s and wordle_s[u][0] > 0:
                n, s = wordle_s[u]
                cands.append((arc_pct("wordle", (s, n)), s, {"k": "wordle", "label": "WORDLE", "val": f"{s}/{n}", "sub": "puzzles solved"}))
            if u in xword_s and xword_s[u][0] > 0:
                n, s = xword_s[u]
                cands.append((arc_pct("xword", s), s, {"k": "xword", "label": "CROSSWORD", "val": fmt_n(s), "sub": f"clues · {n} boards"}))
            if u in kart_s and kart_s[u][0] > 0:
                n, w = kart_s[u]
                cands.append((arc_pct("kart", (w, n)), n, {"k": "kart", "label": "KART RACING", "val": f"{w} wins" if w else f"{n} races", "sub": f"{n} races run" if w else "best effort"}))
            if u in spit_s and spit_s[u][0] > 0:
                best, n = spit_s[u]
                cands.append((arc_pct("spitfire", best), n, {"k": "spitfire", "label": "SPITFIRE", "val": fmt_n(best), "sub": f"best score · {n} runs"}))
            if u in paper_s and paper_s[u][0] > 0:
                best, n = paper_s[u]
                cands.append((arc_pct("paperboy", best), n, {"k": "paperboy", "label": "PAPERBOY", "val": fmt_n(best), "sub": f"best run · {n} rounds"}))
            if u in climb_s and climb_s[u][0] > 0:
                best, n = climb_s[u]
                cands.append((arc_pct("climb", best), n, {"k": "climb", "label": "CLIMB", "val": f"{fmt_n(best)}m", "sub": f"peak height · {n} runs"}))
            if u in guessr_s and guessr_s[u][0] > 0:
                d, pts = guessr_s[u]
                cands.append((arc_pct("guessr", (d, pts)), d, {"k": "guessr", "label": "UK GUESSR", "val": f"{d} days", "sub": f"{fmt_n(pts)} pts total"}))
            if pvp_w[u] + pvp_l[u] > 0:
                w, l = pvp_w[u], pvp_l[u]
                cands.append((arc_pct("pvp", w + l), w + l, {"k": "pvp", "label": "PVP ARENA", "val": f"{w}-{l}", "sub": f"{round(w * 100 / max(w + l, 1))}% win rate"}))
            if u in casino and casino[u]["games"] >= 5:
                cs = casino[u]
                cands.append((arc_pct("casino", cs["games"]) * 0.85, cs["games"], {"k": "casino", "label": "CASINO", "val": f"{fmt_n(cs['games'])} hands", "sub": f"net {cs['net']:+,}p"}))
            cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
            arcade = [item for _, _, item in cands[:4]]
            wallet = wallets.get(u)
            bb_st = bb_status.get(u)
            bb_m = bb_msgs.get(u, 0)
            bb_d = bb_diary.get(u, 0)
            bb = {"status": bb_st, "msgs": bb_m, "diary": bb_d} if bb_st else None
            r_cnt, g_cnt, s_cnt = roasts.get(u, 0), glazes.get(u, 0), shuts_got.get(u, 0)
            if not (wallet or bb or arcade or r_cnt or g_cnt or s_cnt):
                return None
            return {
                "wallet": {"bal": wallet[0], "rank": wallet[1]} if wallet else None,
                "bb": bb,
                "arcade": arcade,
                "roasts": r_cnt,
                "glazes": g_cnt,
                "shuts": s_cnt,
            }

        def most(counter, n_min=1):
            return max(counter.items(), key=lambda kv: kv[1], default=(None, 0))

        DOW_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        people = {}
        for u in ranked:
            c = per[u]
            if c["msgs"] < PERSONAL_MIN:
                break
            p = known.get(str(u), {})
            days = self.day_counts.get(u, {})
            months_arr = [0] * 12
            dow_arr = [0] * 7
            for ds, n in days.items():
                months_arr[int(ds[5:7]) - 1] += n
                dow_arr[date.fromisoformat(ds).weekday()] += n
            busy = max(days.items(), key=lambda kv: kv[1]) if days else None
            top_dow = DOW_NAMES[max(range(7), key=lambda d: dow_arr[d])] if days else None
            hrs = self.hours.get(u, [0] * 24)
            mate = max(((min(n, ins[u].get(x, 0)), x) for x, n in outs[u].items()
                        if self.shown(x) and not self.pair_blocked(u, x)), default=(0, None))
            you_reply = max(((x, n) for x, n in outs[u].items() if not self.pair_blocked(u, x)), key=lambda kv: kv[1], default=(None, 0))
            reply_you = max(((x, n) for x, n in ins[u].items() if not self.pair_blocked(u, x)), key=lambda kv: kv[1], default=(None, 0))
            fan = max(((n, a) for (a, b), n in fans.items() if b == u and self.shown(a) and not self.pair_blocked(u, a)), default=(0, None))
            top_e = emoji[u].most_common(1)
            sw = top_swear.get(u)
            lm = longest_msg.get(u)
            m_tot = max(c["msgs"], 1)
            people[str(u)] = {
                "name": p.get("name", "you"), "avatar": p.get("avatar"), "video": c["msgs"] >= VIDEO_MIN,
                "msgs": c["msgs"], "rank": rank[u], "of": len(per), "prev": prev.get(u, 0), "words": c["words"],
                "months": months_arr, "top_words": top_words_for(u), "twin": twin_for(u),
                "days": len(days), "streak": streak(days), "busiest": busy and {"day": busy[0], "n": busy[1]},
                "top_dow": top_dow,
                "longest": lm and {"chars": lm[0], "day": lm[1]},
                "style": {
                    "wpm": round(c["words"] / m_tot, 1),
                    "reply_pct": round(c["replies"] * 100 / m_tot),
                    "q_pct": round(c["questions"] * 100 / m_tot),
                },
                "hours": hrs, "peak": max(range(24), key=lambda h: hrs[h]),
                "channels": [{"name": (self.channel_name(ch) or "a channel").split("｜")[-1], "n": n}
                             for ch, n in self.channels_seen.get(u, Counter()).most_common(3)],
                "mate": ref(mate[1], mate[0]) if mate[1] and mate[0] >= 5 else None,
                "you_reply": ref(*you_reply) if you_reply[0] else None,
                "reply_you": ref(*reply_you) if reply_you[0] else None,
                "fan": ref(fan[1], fan[0]) if fan[1] else None,
                "emoji": {"e": top_e[0][0][0], "id": str(top_e[0][0][1]) if top_e[0][0][1] else None, "n": top_e[0][1]} if top_e else None,
                "reacts": got[u], "laughs": laughs[u], "hearts": hearts[u],
                "swears": c["swears"], "top_swear": sw and {"w": re.sub(r"[aeiou]", "*", sw[0], count=1), "n": sw[1]},
                "poo": c["poo"], "gifs": c["gifs"], "stickers": c["stickers"], "voice": c["voice"],
                "awards": [a["title"] for a in won.get(u, [])],
                "award_icons": {a["title"]: a.get("icon") or a["key"] for a in won.get(u, [])},
                "medals": {k.lower(): medals[u][k] for k in ("Gold", "Silver", "Bronze", "Secret")},
                "hof": hof[u], "casino": casino.get(u), "persona": persona(u, c), "highlights": highlights(u),
                "quirks": quirks_for(u), "eras": eras_for(u),
                "life": life_for(u),
                "hits": hits(u) if c["msgs"] >= VIDEO_MIN else [],
                "circle": circle(u),
                "first": self.first_text.get(u) and {"text": self.first_text[u][0], "day": self.first_text[u][1]},
            }
        last_day = self.until - timedelta(days=1)
        return {"meta": {"since": self.since.isoformat(), "until": last_day.isoformat(), "year": self.since.year,
                         "full_year": self.until >= date(self.since.year + 1, 1, 1)},
                "people": people}

    def long_day(self, iso):
        d = date.fromisoformat(iso)
        return f"{d.day} {d.strftime('%B')}"

    def conversations(self):
        """One pass in channel order: who restarts quiet channels, who has the last word before they go quiet,
        which two people post straight after each other the most, and the busiest ten minutes anywhere."""
        starters, killers, self.tag_team = Counter(), Counter(), Counter()
        best_crowd = (0, None, None)
        rows = self.ch.execute(
            "SELECT COALESCE(parent_id, channel_id), user_id, ts, local_hour FROM messages WHERE ts >= ? AND ts < ? "
            "AND is_bot = 0 ORDER BY 1, ts", (self.lo, self.hi))
        chan, seq = None, []

        def flush(chan, seq):
            nonlocal best_crowd
            window, inside = Counter(), 0
            for i, (u, ts, hour) in enumerate(seq):
                gap_before = ts - seq[i - 1][1] if i else 10 ** 9
                if gap_before >= 45 * 60:
                    later = [s for s in seq[i + 1:i + 40] if s[1] - ts <= 15 * 60 and s[0] != u]
                    if len(later) >= 6 and len({s[0] for s in later}) >= 2:
                        starters[u] += 1
                if i + 1 < len(seq) and seq[i + 1][1] - ts >= 2 * 3600 and hour is not None and 11 <= hour < 21:
                    killers[u] += 1
                if i and seq[i - 1][0] != u and gap_before <= 60:
                    a, b = seq[i - 1][0], u
                    self.tag_team[(min(a, b), max(a, b))] += 1
                # ten-minute sliding window of different people talking
                window[u] += 1
                while seq[inside][1] < ts - 600:
                    window[seq[inside][0]] -= 1
                    if not window[seq[inside][0]]:
                        del window[seq[inside][0]]
                    inside += 1
                if len(window) > best_crowd[0]:
                    best_crowd = (len(window), chan, ts)
        for c, u, ts, hour in rows:
            if c != chan:
                flush(chan, seq)
                chan, seq = c, []
            seq.append((u, ts, hour))
        flush(chan, seq)
        self.tag_team = Counter({p: n for p, n in self.tag_team.items() if self.shown(p[0]) and self.shown(p[1])})
        self.busiest = best_crowd
        return (Counter({u: n for u, n in starters.items() if self.shown(u)}),
                Counter({u: n for u, n in killers.items() if self.shown(u)}))

    # ------------------------------------------------------------------ people
    def people_chapter(self):
        pairs = self.pairs
        got = Counter()
        from_whom = defaultdict(set)
        for (a, b), n in pairs.items():
            got[b] += n
            from_whom[b].add(a)
        replied = [{"user": self.who(u), "n": n, "from": len(from_whom[u])} for u, n in got.most_common(5)]
        both = Counter()
        for (a, b), n in pairs.items():
            both[(min(a, b), max(a, b))] += n
        self.both = both
        duos = [{"a": self.who(a), "b": self.who(b), "n": n, "ab": pairs[(a, b)], "ba": pairs[(b, a)]}
                for (a, b), n in both.most_common(10) if not self.pair_blocked(a, b)][:5]
        one_way = sorted(((n / (pairs.get((b, a), 0) + 1), a, b, n) for (a, b), n in pairs.items()
                          if n >= 200 and not self.pair_blocked(a, b)), reverse=True)[:3]

        fans = Counter()
        emoji_dir = defaultdict(Counter)
        for reactor, author, emoji, eid, n in self.q(
                "SELECT r.user_id, r.author_id, r.emoji, r.emoji_id, COUNT(*) FROM reactions r JOIN messages m "
                "ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? AND r.action = 'add' GROUP BY 1, 2, 3, 4",
                (self.lo, self.hi)):
            if reactor == author or not (self.shown(reactor) and self.shown(author)) or self.pair_blocked(reactor, author):
                continue
            fans[(reactor, author)] += n
            emoji_dir[(emoji, eid)][(reactor, author)] += n
        mates = sorted(((min(n, fans.get((b, a), 0)), a, b) for (a, b), n in fans.items() if a < b), reverse=True)[:3]

        # Reaction duos: for each emoji, the two people who traded it most, counting only what went both
        # ways (the smaller direction), so one person spamming another doesn't count as a duo.
        rduos = []
        for (emoji, eid), d in emoji_dir.items():
            pick = max(((min(n, d.get((b, a), 0)), a, b) for (a, b), n in d.items() if a < b), default=None)
            if pick and pick[0] >= 5:
                k, a, b = pick
                rduos.append((k, emoji, eid, a, b, d[(a, b)], d.get((b, a), 0)))
        rduos.sort(reverse=True)

        self.out["social"] = {
            "replied": replied,
            "duos": duos,
            "one_way": [{"from": self.who(a), "to": self.who(b), "n": n, "back": pairs.get((b, a), 0)}
                        for _, a, b, n in one_way],
            "fans": [{"from": self.who(a), "to": self.who(b), "n": n} for (a, b), n in fans.most_common(3)],
            "mates": [{"a": self.who(a), "b": self.who(b), "ab": fans[(a, b)], "ba": fans.get((b, a), 0)}
                      for _, a, b in mates],
            "reaction_duos": [{"e": e, "id": str(i) if i else None, "a": self.who(a), "b": self.who(b), "ab": ab, "ba": ba}
                              for _, e, i, a, b, ab, ba in rduos[:18]],
        }
        self.out["duo_awards"] = self.duo_awards()
        self.out["trio"] = self.trio()
        self.out["squads"] = self.squads()
        self.out["crowds"] = self.crowds()
        self.out["shut"] = self.shut()
        self.out["network"] = self.network()

    def duo_awards(self):
        out = []

        def duo(key, title, line, scores, fmt=lambda v: f"{v:,}", minimum=1):
            ranked = sorted(((v, p) for p, v in scores.items() if v >= minimum and not self.pair_blocked(p[0], p[1])), reverse=True)
            if not ranked:
                return
            v, (a, b) = ranked[0]
            out.append({"key": key, "title": title, "line": line if isinstance(line, str) else line(a, b),
                        "a": self.who(a), "b": self.who(b), "value": fmt(v)})
        arg = {p: v[0] for p, v in self.argument.items()}
        duo("argument", "The Longest Argument",
            lambda a, b: f"replies straight back and forth, on {self.long_day(self.argument[(a, b)][1])}", arg)
        duo("tag_team", "Tag Team", "times one posted straight after the other", self.tag_team)
        duo("night_shift", "Night Shift Partners", "replies to each other between 1am and 5am", self.night_pairs)
        regs = [u for u, h in self.hours.items() if sum(h) >= 5000]

        def corr(a, b):
            x, y = self.hours[a], self.hours[b]
            mx, my = sum(x) / 24, sum(y) / 24
            num = sum((i - mx) * (j - my) for i, j in zip(x, y))
            den = math.sqrt(sum((i - mx) ** 2 for i in x) * sum((j - my) ** 2 for j in y)) or 1
            return num / den
        same = {(min(a, b), max(a, b)): corr(a, b) for i, a in enumerate(regs) for b in regs[i + 1:]}
        duo("same_schedule", "Same Schedule", "alike, hour by hour, across the whole year", same,
            fmt=lambda v: f"{v * 100:.0f}%", minimum=0)
        duo("ping_pong", "Ping Pong", "@mentions of each other", self.mention_pairs)
        pay = Counter()
        for a, b, n in self.q("SELECT payer_id, recipient_id, SUM(amount) FROM pay_transfers WHERE timestamp >= ? "
                              "AND timestamp < ? GROUP BY 1, 2", (self.lo, self.hi), db=self.db):
            a, b = int(a), int(b)
            if self.shown(a) and self.shown(b):
                pay[(min(a, b), max(a, b))] += n
        duo("business", "Business Partners", "UKPence passed back and forth with /pay", pay)
        pvp = Counter()
        for w, l in self.q("SELECT winner_id, loser_id FROM pvp_results WHERE timestamp >= ? AND timestamp < ?",
                           (self.lo, self.hi), db=self.db):
            if w and l and self.shown(int(w)) and self.shown(int(l)):
                pvp[(min(int(w), int(l)), max(int(w), int(l)))] += 1
        duo("rivals", "Arch-Rivals", "head-to-head games against each other", pvp, minimum=10)
        return out

    def trio(self):
        """The strongest triangle: three people who all reply to each other, scored by the weakest of the three."""
        weight = Counter()
        for (a, b), n in self.both.items():
            weight[a] += n
            weight[b] += n
        top = [u for u, _ in weight.most_common(80)]
        best = None
        for i, a in enumerate(top):
            for j in range(i + 1, len(top)):
                b = top[j]
                ab = self.both.get((min(a, b), max(a, b)), 0)
                if ab < 300 or (best and ab <= best[0]) or self.pair_blocked(a, b):
                    continue
                for c in top[j + 1:]:
                    if self.pair_blocked(a, c) or self.pair_blocked(b, c):
                        continue
                    w = min(ab, self.both.get((min(a, c), max(a, c)), 0), self.both.get((min(b, c), max(b, c)), 0))
                    if not best or w > best[0]:
                        best = (w, a, b, c)
        if not best:
            return None
        w, a, b, c = best
        k = lambda x, y: self.both.get((min(x, y), max(x, y)), 0)
        return {"people": [self.who(a), self.who(b), self.who(c)], "min": w,
                "pairs": [k(a, b), k(b, c), k(a, c)], "total": k(a, b) + k(b, c) + k(a, c)}

    def squads(self):
        """Friend groups: communities in the reply graph of the 150 busiest repliers, found by modularity, each
        named after the channel its members use far more than everyone else does (or the night, if that's
        what sets them apart)."""
        weight = Counter()
        for (a, b), n in self.both.items():
            weight[a] += n
            weight[b] += n
        nodes = [u for u, _ in weight.most_common(150)]
        idx = set(nodes)
        adj = defaultdict(Counter)
        for (a, b), n in self.both.items():
            if a in idx and b in idx and n >= 20:
                adj[a][b] += n
                adj[b][a] += n
        m2 = sum(sum(v.values()) for v in adj.values()) or 1
        deg = {u: sum(adj[u].values()) for u in nodes}
        comm = {u: u for u in nodes}
        tot = Counter({u: deg[u] for u in nodes})
        for _ in range(20):
            moved = False
            for u in sorted(nodes, key=lambda x: -deg[x]):
                cu = comm[u]
                links = Counter()
                for v, w in adj[u].items():
                    links[comm[v]] += w
                tot[cu] -= deg[u]
                best_c, best_gain = cu, links[cu] - tot[cu] * deg[u] / m2
                for c, w in links.items():
                    gain = w - tot[c] * deg[u] / m2
                    if gain > best_gain + 1e-9:
                        best_c, best_gain = c, gain
                tot[best_c] += deg[u]
                if best_c != cu:
                    comm[u] = best_c
                    moved = True
            if not moved:
                break
        groups = defaultdict(list)
        for u in nodes:
            groups[comm[u]].append(u)
        server_chan = Counter()
        for u, chans in self.channels_seen.items():
            server_chan.update(chans)
        server_total = sum(server_chan.values()) or 1
        night_all = sum(c["night"] for c in self.per.values()) / max(sum(c["msgs"] for c in self.per.values()), 1)
        out, used_labels = [], set()
        for members in sorted(groups.values(), key=lambda g: -sum(weight[u] for u in g)):
            if len(members) < 4:
                continue
            chans = Counter()
            for u in members:
                chans.update(self.channels_seen.get(u, {}))
            total = sum(chans.values()) or 1
            lift = sorted(((chans[c] / total) / (server_chan[c] / server_total), c) for c in chans
                          if chans[c] >= 300 and chans[c] / total >= 0.05)
            night = sum(self.per[u]["night"] for u in members if u in self.per) / max(sum(self.per[u]["msgs"] for u in members if u in self.per), 1)
            label = None
            if night > night_all * 1.8 and "The Night Crew" not in used_labels:
                label, why = "The Night Crew", "busiest after midnight"
            if not label:
                for ratio, c in reversed(lift):
                    if ratio < 1.35:
                        break
                    ch = (self.channel_name(c) or "a channel").split("｜")[-1]
                    cand = f"The #{ch} lot"
                    if cand not in used_labels:
                        label, why = cand, f"live in #{ch}"
                        break
            if not label:
                for c, _ in chans.most_common():
                    ch = (self.channel_name(c) or "").split("｜")[-1]
                    if ch and f"The #{ch} lot" not in used_labels:
                        label, why = f"The #{ch} lot", f"keep #{ch} going"
                        break
            if not label:
                label, why = f"Squad #{len(out) + 1}", "thick as thieves"
            used_labels.add(label)
            faces = sorted(members, key=lambda u: -weight[u])
            out.append({"name": label, "why": why, "size": len(members), "people": [self.who(u) for u in faces[:6]]})
            if len(out) == 4:
                break
        return out

    def crowds(self):
        """The message the most different people replied to, and the busiest ten minutes anywhere."""
        best = None
        for mid, users in sorted(self.replied_by.items(), key=lambda kv: -len(kv[1]))[:40]:
            row = self.q("SELECT user_id, content, local_day, COALESCE(parent_id, channel_id) FROM messages WHERE message_id = ?", (mid,))
            if not row or not self.shown(row[0][0]) or not row[0][1]:
                continue
            uid, content, day, chan = row[0]
            if len(content) > 220 or URL.search(content):
                continue
            best = {"user": self.who(uid), "text": self.render_text(content), "day": day, "people": len(users),
                    "channel": (self.channel_name(chan) or "").split("｜")[-1]}
            break
        n, chan, ts = self.busiest
        busiest = None
        if n:
            when = datetime.fromtimestamp(ts - 600, UK)  # the ten minutes ending at ts
            words = Counter()
            for (content,) in self.q("SELECT content FROM messages WHERE COALESCE(parent_id, channel_id) = ? AND ts BETWEEN ? AND ? "
                                     "AND is_bot = 0", (chan, ts - 600, ts)):
                clean = TOKEN_NOISE.sub(" ", URL.sub(" ", (content or "").lower()))
                words.update(w for w in WORD.findall(clean) if w not in STOP and not SLURS.match(w))
            busiest = {"people": n, "channel": (self.channel_name(chan) or "").split("｜")[-1],
                       "day": when.date().isoformat(), "time": when.strftime("%H:%M"),
                       "caption": self.caption_for(when.date().isoformat()),
                       "words": [w for w, _ in words.most_common(4)]}
        return {"pile_on": best, "busiest": busiest}

    def shut(self):
        """The :Shut: reaction times its author out. Who got shut, who did the shutting, and the two who shut
        each other most, from this year's reactions; plus each person's all-time timeout count and the
        shutcoins bought."""
        top = self.q("SELECT emoji_id, COUNT(*) n FROM reactions WHERE lower(emoji) = 'shut' AND emoji_id IS NOT NULL "
                     "GROUP BY 1 ORDER BY n DESC LIMIT 1")
        if not top:
            return None
        eid = top[0][0]
        got, gave, pair = Counter(), Counter(), Counter()
        total = 0
        for reactor, author, n in self.q(
                "SELECT r.user_id, r.author_id, COUNT(*) FROM reactions r JOIN messages m ON m.message_id = r.message_id "
                "WHERE m.ts >= ? AND m.ts < ? AND r.action = 'add' AND r.emoji_id = ? GROUP BY 1, 2", (self.lo, self.hi, eid)):
            if not self.human(reactor) or reactor == author:
                continue
            total += n
            if self.shown(author):
                got[author] += n
            if self.shown(reactor):
                gave[reactor] += n
            if self.shown(author) and self.shown(reactor):
                pair[(reactor, author)] += n
        mutual = sorted(((min(n, pair.get((b, a), 0)), a, b) for (a, b), n in pair.items() if a < b), reverse=True)
        timeouts = {int(u): n for u, n in self.q("SELECT user_id, count FROM shut_counts", db=self.db)}
        coins = self.q("SELECT COALESCE(SUM(quantity), 0) FROM shop_purchases WHERE item_id = 'shutcoin' AND purchase_time >= ? "
                       "AND purchase_time < ?", (self.lo, self.hi), db=self.db)[0][0]
        rivals = None
        if mutual and mutual[0][0] >= 3:
            _, a, b = mutual[0]
            rivals = {"a": self.who(a), "b": self.who(b), "ab": pair[(a, b)], "ba": pair.get((b, a), 0)}
        return {
            "emoji_id": str(eid), "total": total, "coins": coins,
            "most_shut": [{"user": self.who(u), "n": n, "timeouts": timeouts.get(u, 0)} for u, n in got.most_common(3)],
            "shutters": [{"user": self.who(u), "n": n} for u, n in gave.most_common(3)],
            "rivals": rivals,
        }

    def caption_for(self, d):
        if d in MOMENTS:
            return MOMENTS[d]
        if self.bb_start and self.bb_start <= d <= (self.bb_end or d):
            return f"Big Brother, day {(date.fromisoformat(d) - date.fromisoformat(self.bb_start)).days + 1}"
        return None

    def network(self, size=16):
        """The ring of the busiest repliers and the replies between them; the player lays it out."""
        weight = Counter()
        for (a, b), n in self.both.items():
            weight[a] += n
            weight[b] += n
        nodes = [u for u, _ in weight.most_common(size)]
        idx = {u: i for i, u in enumerate(nodes)}
        edges = [(idx[a], idx[b], n) for (a, b), n in self.both.most_common() if a in idx and b in idx and n >= 60][:40]
        return {"nodes": [{"user": self.who(u), "w": weight[u]} for u in nodes], "edges": edges}

    def scan_last_year_words(self):
        prev = Counter()
        laughs = Counter()
        self.prev_swears = self.prev_poo = 0
        rows = self.ch.execute("SELECT content, ts FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0",
                               (self.yo_lo, self.yo_hi))
        n_window = 0
        for content, ts in rows:
            low = (content or "").lower()
            clean = TOKEN_NOISE.sub(" ", URL.sub(" ", low))
            prev.update(w.strip("'") for w in WORD.findall(clean))
            if self.plo <= ts < self.phi:
                n_window += 1
                for name, pat in LAUGHS.items():
                    if re.search(pat, low):
                        laughs[name] += 1
                self.prev_swears += len(SWEAR.findall(low))
                self.prev_poo += bool(POO.search(low))
        self.prev_words, self.prev_laughs, self.prev_n = prev, laughs, n_window

    # ------------------------------------------------------------------ sections
    def race(self):
        """Cumulative messages this year against last year, and the day this year passed last year's total."""
        def per_day(lo, hi):
            return self.q("SELECT local_day, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                          "GROUP BY local_day ORDER BY local_day", (lo, hi))
        this = per_day(self.lo, self.hi)
        last = per_day(self.yo_lo, self.yo_hi)
        last_total = sum(n for _, n in last)
        run, passed = 0, None
        for d, n in this:
            run += n
            if passed is None and run >= last_total:
                passed = d
        self.out["race"] = {"this": [n for _, n in this], "last": [n for _, n in last],
                            "this_start": this[0][0] if this else None, "last_total": last_total,
                            "passed_on": passed, "this_total": run}

    def calendar(self):
        days = self.q("SELECT local_day, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                      "GROUP BY local_day ORDER BY local_day", (self.lo, self.hi))
        top = sorted(days, key=lambda r: -r[1])[:6]
        captions = []
        year_df = Counter()
        for d in self.day_words.values():
            year_df.update(d)
        n_days = max(len(self.day_words), 1)
        for d, n in top:
            chan = self.q("SELECT COALESCE(parent_id, channel_id) c, COUNT(*) k FROM messages WHERE local_day = ? "
                          "AND is_bot = 0 GROUP BY c ORDER BY k DESC LIMIT 1", (d,))
            words = self.day_words.get(d, Counter())
            spikes = sorted(((cnt / (year_df[w] / n_days + 1), w) for w, cnt in words.items() if cnt >= 25),
                            reverse=True)[:5]
            caption = MOMENTS.get(d)
            if not caption and self.bb_start and self.bb_start <= d <= (self.bb_end or d):
                caption = f"Big Brother, day {(date.fromisoformat(d) - date.fromisoformat(self.bb_start)).days + 1}"
            captions.append({"day": d, "n": n, "caption": caption,
                             "channel": self.channel_name(chan[0][0]) if chan else None,
                             "words": [w for _, w in spikes]})
        months = self.q("SELECT substr(local_day, 1, 7) m, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? "
                        "AND is_bot = 0 GROUP BY m ORDER BY m", (self.lo, self.hi))
        prev_months = self.q("SELECT substr(local_day, 1, 7) m, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? "
                             "AND is_bot = 0 GROUP BY m ORDER BY m", (self.yo_lo, self.yo_hi))
        hours = dict(self.q("SELECT local_hour, COUNT(*) FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                            "GROUP BY local_hour", (self.lo, self.hi)))
        weekdays = Counter()
        for d, n in days:
            weekdays[date.fromisoformat(d).weekday()] += n
        self.out["calendar"] = {
            "days": [[d, n] for d, n in days], "top": captions,
            "months": [[m, n] for m, n in months], "prev_months": [[m, n] for m, n in prev_months],
            "hours": [hours.get(h, 0) for h in range(24)],
            "weekdays": [weekdays.get(i, 0) for i in range(7)],
        }

    def channels(self):
        def ranked(lo, hi):
            return self.q("SELECT COALESCE(parent_id, channel_id) c, COUNT(*) n FROM messages WHERE ts >= ? AND ts < ? "
                          "AND is_bot = 0 GROUP BY c ORDER BY n DESC", (lo, hi))
        now, prev = ranked(self.lo, self.hi), ranked(self.plo, self.phi)
        prev_rank = {c: i + 1 for i, (c, _) in enumerate(prev)}
        prev_n = dict(prev)
        rows = []
        for i, (c, n) in enumerate(now[:10]):
            rows.append({"name": self.channel_name(c) or "deleted-channel", "n": n, "rank": i + 1,
                         "prev_rank": prev_rank.get(c), "prev_n": prev_n.get(c, 0)})
        # Risers: grew the most against the same stretch last year, among channels that matter now.
        risers = sorted(((n / (prev_n.get(c, 0) + 50), c, n) for c, n in now[:40] if n >= 3000 and prev_n.get(c, 0)),
                        reverse=True)[:3]
        born = [(c, n) for c, n in now[:40] if n >= 3000 and not prev_n.get(c)]
        self.out["channels"] = {"top": rows, "count": len(now),
                                "risers": [{"name": self.channel_name(c) or "deleted-channel", "n": n,
                                            "prev": prev_n.get(c, 0)} for _, c, n in risers],
                                "born": [{"name": self.channel_name(c) or "deleted-channel", "n": n} for c, n in born]}

    # ------------------------------------------------------------------ awards
    # ------------------------------------------------------------------ people
    # ------------------------------------------------------------------ hall of fame and words
    def render_text(self, text):
        """Mentions and channel links to names; custom emoji kept as tokens the player draws."""
        def user(m):
            uid = int(m.group(1))
            p = self.discord["people"].get(str(uid))
            return "@" + (p["name"] if p else "someone")
        text = re.sub(r"<@!?(\d+)>", user, text)
        text = re.sub(r"<#(\d+)>", lambda m: "#" + (self.channel_name(m.group(1)) or "channel"), text)
        text = re.sub(r"<@&\d+>", "@role", text)
        return text

    def hof_ids(self):
        try:
            return [int(x) for x in json.loads((self.data / "hall_of_fame.json").read_text())]
        except FileNotFoundError:
            return []

    def hof_message(self, mid):
        row = self.q("SELECT user_id, content, ts, local_day FROM messages WHERE message_id = ?", (mid,))
        if not row:
            return None
        uid, content, ts, day = row[0]
        if not (self.lo <= ts < self.hi) or not content or not self.shown(uid) or URL.search(content) or len(content) > 220:
            return None
        reacts = Counter()
        for e, eid, u, act in self.q("SELECT emoji, emoji_id, user_id, action FROM reactions WHERE message_id = ?", (mid,)):
            if self.human(u):
                reacts[(e, eid)] += 1 if act == "add" else -1
        laughs = sum(n for (e, _), n in reacts.items() if n > 0 and (e in LAUGH_REACTS or "kek" in e.lower() or "laugh" in e.lower()))
        return {"id": str(mid), "user": uid, "text": self.render_text(content), "day": day,
                "total": sum(n for n in reacts.values() if n > 0), "laughs": laughs,
                "reactions": [{"e": e, "id": str(i) if i else None, "n": n} for (e, i), n in reacts.most_common(5) if n > 0]}

    def hall_of_fame(self):
        """The Hall of Fame slides. With --hof-picks (a JSON list of message ids, in order) those are shown;
        without, the most-reacted short Hall of Fame messages. Either way hof_candidates.json is written to the
        data dir: the Hall of Fame plus the year's most-laughed-at short messages, best first, to pick from."""
        cands = {}
        for mid in self.hof_ids():
            m = self.hof_message(mid)
            if m:
                cands[mid] = {**m, "source": "hall of fame"}
        marks = ",".join("?" * len(LAUGH_REACTS))
        for mid, _ in self.q(f"SELECT r.message_id, COUNT(*) n FROM reactions r JOIN messages m ON m.message_id = r.message_id "
                             f"WHERE m.ts >= ? AND m.ts < ? AND r.action = 'add' AND r.emoji IN ({marks}) "
                             f"GROUP BY 1 ORDER BY n DESC LIMIT 400", (self.lo, self.hi, *LAUGH_REACTS)):
            if mid not in cands:
                m = self.hof_message(mid)
                if m:
                    cands[mid] = {**m, "source": "laughs"}
        ranked = sorted(cands.values(), key=lambda m: -(m["laughs"] * 2 + m["total"]))
        names = self.discord["people"]
        (self.data / "hof_candidates.json").write_text(json.dumps(
            [{**m, "name": names.get(str(m["user"]), {}).get("name")} for m in ranked], ensure_ascii=False, indent=1))
        # Picks are slides: [{"title": "...", "ids": [...]}, ...]. Without them, the top Hall of Fame posts.
        if self.hof_picks:
            slides = [{"title": g.get("title") or "HALL OF FAME",
                       "messages": [m for m in (cands.get(int(i)) or self.hof_message(int(i)) for i in g["ids"]) if m]}
                      for g in self.hof_picks]
        else:
            top = sorted((m for m in cands.values() if m["source"] == "hall of fame"), key=lambda m: -m["total"])[:6]
            top.sort(key=lambda m: m["day"])
            slides = [{"title": "YOUR FAVOURITES", "messages": top[:3]}, {"title": "AND THESE", "messages": top[3:6]}]
        for slide in slides:
            for m in slide["messages"]:
                m["user"] = self.who(m["user"])
        self.out["hall_of_fame"] = [s for s in slides if s["messages"]]
        # Interludes: single funny messages dropped between scenes ("after" is the scene id they follow).
        interludes = []
        for pick in self.interlude_picks:
            m = cands.get(int(pick["id"])) or self.hof_message(int(pick["id"]))
            if m:
                m["user"] = self.who(m["user"])
                interludes.append({"after": pick["after"], "kicker": pick.get("kicker"), "message": m})
        self.out["interludes"] = interludes

    def iceberg(self):
        """The /iceberg: every entry where the bot draws it on the picture, how many submissions staff turned
        down, and the stories behind some entries. A story comes from the picks file: the entry's text, a line
        or two of context (where "{n}" is filled from "count": how many of one person's messages this year
        match a regex, "bot" meaning HMS Victory), and optionally a quote, a message id with an optional
        shortened "text". Quotes are only kept from current members and the bot itself."""
        try:
            rows = self.q("SELECT id, text, level, x, y, color, rotation FROM iceberg WHERE x IS NOT NULL", db=self.db)
            subs = dict(self.q("SELECT status, COUNT(*) FROM pending_iceberg_submissions GROUP BY 1", db=self.db))
        except sqlite3.OperationalError:
            return
        if not rows:
            return
        entries = [{"id": i, "text": t, "level": l, "x": x, "y": y, "color": c, "rot": r or 0} for i, t, l, x, y, c, r in rows]
        by_text = {e["text"].strip().lower(): e for e in entries}
        stories = []
        for pick in self.iceberg_picks:
            e = by_text.get(pick["entry"].strip().lower())
            if not e:
                print(f"iceberg: no entry {pick['entry']!r}", file=sys.stderr)
                continue
            text = pick["story"]
            if "count" in pick:
                c = pick["count"]
                uid = HMS_VICTORY if c["user"] == "bot" else int(c["user"])
                lo = max(self.lo, day_bounds(date.fromisoformat(c["after"]), self.until)[0]) if c.get("after") else self.lo
                rx = re.compile(c["regex"], re.I)
                n = sum(1 for (m,) in self.q("SELECT content FROM messages WHERE user_id = ? AND ts >= ? AND ts < ? AND content IS NOT NULL",
                                             (uid, lo, self.hi)) if rx.search(m))
                text = text.replace("{n}", fmt_n(n))
            story = {"entry": e["id"], "story": text}
            q = pick.get("quote")
            row = self.q("SELECT user_id, content, local_day, reply_to FROM messages WHERE message_id = ?", (int(q["id"]),)) if q else None
            # someone who has left is only quoted when the pick says so: as "A former member" ("former"), or under
            # the name the pick gives them ("name")
            if row and (row[0][0] == HMS_VICTORY or self.shown(row[0][0]) or q.get("former") or q.get("name")):
                uid, content, day, rto = row[0]
                who = self.who(uid) if (uid == HMS_VICTORY or self.shown(uid)) else "former"
                if who == "former" and q.get("name"):
                    who = f"left-{uid}"
                    self.extra_people[who] = {"name": q["name"], "avatar": f"https://cdn.discordapp.com/embed/avatars/{(uid >> 22) % 6}.png"}
                story["quote"] = {"user": who, "text": q.get("text") or self.render_text(content), "day": day}
                # "reply": show the message it replied to, the way Discord does, above it
                orig = self.q("SELECT user_id, content FROM messages WHERE message_id = ?", (rto,)) if q.get("reply") and rto else None
                if orig and (orig[0][0] == HMS_VICTORY or self.shown(orig[0][0])):
                    story["quote"]["reply"] = {"user": self.who(orig[0][0]), "text": self.render_text(orig[0][1])}
            stories.append(story)
        place = {e["id"]: (e["level"], e["y"]) for e in entries}
        stories.sort(key=lambda s: place[s["entry"]])
        self.out["iceberg"] = {"entries": entries, "denied": subs.get("denied", 0), "stories": stories}

    def finale(self):
        """The end of the video: friendships that started this year (two current members who had never replied to
        each other before it, and have swapped at least 100 replies since), and the picked messages, in order, where
        people said what the server means to them (a message id, with an optional shortened text)."""
        first, n = {}, Counter()
        for u, r, ts in self.q("SELECT user_id, reply_to_user, ts FROM messages WHERE reply_to_user IS NOT NULL AND ts < ?", (self.hi,)):
            if u == r or u not in self.members or r not in self.members:
                continue
            k = (min(u, r), max(u, r))
            first.setdefault(k, ts)
            if ts >= self.lo:
                n[k] += 1
        new = sum(1 for k, c in n.items() if c >= 100 and first[k] >= self.lo)
        words = []
        for pick in self.finale_picks:
            row = self.q("SELECT user_id, content, local_day FROM messages WHERE message_id = ?", (int(pick["id"]),))
            if row and self.shown(row[0][0]):
                uid, content, day = row[0]
                words.append({"user": self.who(uid), "text": pick.get("text") or self.render_text(content), "day": day})
        self.out["finale"] = {"friendships": new, "words": words}

    def regular_names(self):
        names = set()
        for uid, c in self.per.items():
            if c["msgs"] >= 300:
                p = self.discord["people"].get(str(uid))
                if p:
                    names.update(w for w in WORD.findall(p["name"].lower()) if len(w) >= 3)
        return names

    def words(self):
        months = self.months_words
        names = self.regular_names()
        total = Counter()
        for c in months.values():
            total.update(c)
        n_all = sum(total.values()) or 1
        by_month = []
        for m in sorted(months):
            c = months[m]
            n_m = sum(c.values()) or 1
            scored = []
            for w, k in c.items():
                if k < 40 or w in names:
                    continue
                rest = total[w] - k
                lift = (k / n_m) / ((rest + 5) / (n_all - n_m))
                scored.append((lift * math.log(k), w, k))
            scored.sort(reverse=True)
            by_month.append({"month": m, "words": [{"w": w, "n": k} for _, w, k in scored[:4]]})
        born = []
        for w, k in total.most_common(4000):
            if k >= 150 and self.prev_words.get(w, 0) <= k * 0.03 and w not in STOP and w not in names:
                first_month = min(m for m in months if months[m][w])
                born.append({"w": w, "n": k, "prev": self.prev_words.get(w, 0), "first": first_month})
        n_now = self.out["numbers"]["now"]["messages"] or 1
        laugh = [{"k": k, "now": round(self.laughs[k] / n_now * 10000, 1),
                  "prev": round(self.prev_laughs[k] / max(self.prev_n, 1) * 10000, 1)} for k in LAUGHS]
        emo = Counter()
        for u, e, eid, n in self.q("SELECT user_id, emoji, emoji_id, SUM(n) FROM emoji_uses WHERE ts >= ? AND ts < ? "
                                   "GROUP BY 1, 2, 3", (self.lo, self.hi)):
            if self.human(u):
                emo[(e, eid)] += n
        emoji = [{"e": e, "id": str(i) if i else None, "n": n} for (e, i), n in emo.most_common(10)]
        rc = Counter()
        for u, e, eid, act, n in self.q("SELECT r.user_id, r.emoji, r.emoji_id, r.action, COUNT(*) FROM reactions r "
                                        "JOIN messages m ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? "
                                        "GROUP BY 1, 2, 3, 4", (self.lo, self.hi)):
            if self.human(u):
                rc[(e, eid)] += n if act == "add" else -n
        reacts = [{"e": e, "id": str(i) if i else None, "n": n} for (e, i), n in rc.most_common(10)]
        chars, uid, day, mid = self.longest
        content = self.q("SELECT content FROM messages WHERE message_id = ?", (mid,))[0][0] or ""
        per10k = lambda n, d: round(n / max(d, 1) * 10000, 1)
        censor = lambda w: re.sub(r"[aeiou]", "*", w, count=1)  # sh*t, f*ck
        shown_per = {u: c for u, c in self.per.items()}
        regulars = [u for u, c in shown_per.items() if c["msgs"] >= REGULAR]
        mouth = max(shown_per, key=lambda u: shown_per[u]["swears"])
        clean = min(regulars, key=lambda u: shown_per[u]["swear_msgs"] / shown_per[u]["msgs"]) if regulars else None
        def loudest(word):
            # whoever said this one the most
            k, u = max(((k, u) for (w, u), k in self.swear_by.items() if w == word and self.shown(u)), default=(0, None))
            return u and {"user": self.who(u), "n": k}
        n_sw = sum(self.swear_words.values())
        self.out["swears"] = {
            "n": n_sw, "now": per10k(n_sw, n_now), "prev": per10k(self.prev_swears, self.prev_n),
            "every": round(n_now / max(sum(c["swear_msgs"] for c in self.per.values()), 1)),
            "words": [{"w": censor(w), "n": n, "top": loudest(w)} for w, n in self.swear_words.most_common(6)],
            "mouth": {"user": self.who(mouth), "n": shown_per[mouth]["swears"]},
            "clean": clean and {"user": self.who(clean), "msgs": shown_per[clean]["msgs"],
                                "every": round(shown_per[clean]["msgs"] / max(shown_per[clean]["swear_msgs"], 1))},
        }
        poo_reacts = sum(n for u, n in self.q(
            "SELECT r.user_id, SUM(CASE WHEN r.action = 'add' THEN 1 ELSE -1 END) FROM reactions r JOIN messages m "
            "ON m.message_id = r.message_id WHERE m.ts >= ? AND m.ts < ? AND r.emoji = '💩' GROUP BY 1",
            (self.lo, self.hi)) if self.human(u) and n > 0)
        n_poo = sum(self.poo_month.values())
        chief = max(shown_per, key=lambda u: shown_per[u]["poo"])
        peak = max(self.poo_day.items(), key=lambda kv: kv[1]) if self.poo_day else None
        self.out["poo"] = {
            "n": n_poo, "reacts": poo_reacts, "now": per10k(n_poo, n_now), "prev": per10k(self.prev_poo, self.prev_n),
            "months": [{"m": m, "n": self.poo_month[m]} for m in sorted(self.months_words)],
            "peak": peak and {"day": peak[0], "n": peak[1]},
            "chief": {"user": self.who(chief), "n": shown_per[chief]["poo"]},
        }
        self.out["words"] = {
            "by_month": by_month, "born": born[:8], "laugh": laugh, "emoji": emoji, "reactions": reacts,
            "longest": {"user": self.who(uid), "chars": chars, "day": day, "words": len(content.split()),
                        "lines": [len(line) for line in content.split("\n")][:60], "text": content},
            "first": [{"user": self.who(f["user"]), "text": self.render_text(f["text"]),
                       "time": datetime.fromtimestamp(f["ts"], UK).strftime("%H:%M:%S")} for f in self.first_msgs[:3]],
        }

    # ------------------------------------------------------------------ casino and money
    def casino(self):
        lo, hi = self.lo, self.hi
        bots = {str(b) for b in self.bots}
        rows = self.q("SELECT user_id, game, staked, payout, net, timestamp FROM casino_results "
                      "WHERE timestamp >= ? AND timestamp < ?", (lo, hi), db=self.db)
        rows = [r for r in rows if r[0] not in bots]
        if not rows:
            self.out["casino"] = None
            return
        games = defaultdict(lambda: [0, 0, 0, set()])
        per = defaultdict(lambda: [0, 0, 0])
        days = Counter()
        hours = Counter()
        for u, g, staked, payout, net, ts in rows:
            gm = games[g]
            gm[0] += 1
            gm[1] += staked
            gm[2] -= net
            gm[3].add(u)
            if not self.shown(u):
                continue
            p = per[u]
            p[0] += 1
            p[1] += staked
            p[2] += net
            d = datetime.fromtimestamp(ts, UK)
            days[(u, d.date().isoformat())] += net
            hours[d.hour] += staked
        named = [r for r in rows if self.shown(r[0])]
        wins = sorted(named, key=lambda r: -r[4])[:3]
        losses = sorted(named, key=lambda r: r[4])[:3]
        game_rows = sorted(({"game": GAMES.get(g, g.title()), "bets": v[0], "staked": v[1], "house": v[2],
                             "players": len(v[3])} for g, v in games.items()), key=lambda r: -r["staked"])
        by_staked = sorted(per.items(), key=lambda kv: -kv[1][1])
        by_net = sorted(per.items(), key=lambda kv: kv[1][2])
        worst_day = min(days.items(), key=lambda kv: kv[1])
        best_day = max(days.items(), key=lambda kv: kv[1])

        def bet(r):
            return {"user": self.who(r[0]), "game": GAMES.get(r[1], r[1]), "staked": r[2], "payout": r[3],
                    "net": r[4], "day": datetime.fromtimestamp(r[5], UK).date().isoformat()}
        self.out["casino"] = {
            "since": datetime.fromtimestamp(min(r[5] for r in rows), UK).date().isoformat(),
            "bets": len(rows), "players": len({r[0] for r in rows}), "staked": sum(r[2] for r in rows),
            "house": -sum(r[4] for r in rows), "games": game_rows,
            "biggest_wins": [bet(r) for r in wins], "biggest_losses": [bet(r) for r in losses],
            "high_rollers": [{"user": self.who(u), "staked": v[1], "bets": v[0], "net": v[2]} for u, v in by_staked[:3]],
            "losers": [{"user": self.who(u), "net": v[2], "bets": v[0], "staked": v[1]} for u, v in by_net[:3]],
            "winners": [{"user": self.who(u), "net": v[2], "bets": v[0], "staked": v[1]} for u, v in by_net[::-1][:3]],
            "worst_day": {"user": self.who(worst_day[0][0]), "day": worst_day[0][1], "net": worst_day[1]},
            "best_day": {"user": self.who(best_day[0][0]), "day": best_day[0][1], "net": best_day[1]},
            "peak_hour": max(hours, key=hours.get) if hours else None,
            "hours": [hours.get(h, 0) for h in range(24)],
        }

    def money(self):
        lo, hi = self.lo, self.hi
        bots = {str(b) for b in self.bots}
        try:
            metrics = json.loads((self.data / "economy_metrics.json").read_text())
        except FileNotFoundError:
            metrics = {}
        supply = []
        for d in sorted(metrics):
            v = metrics[d].get("total_circulation_end_of_day")
            if v and self.since.isoformat() <= d < self.until.isoformat():
                supply.append([d, v])

        def flow(pattern):
            return self.q("SELECT COALESCE(SUM(amount),0), COUNT(*) FROM user_transactions WHERE ts >= ? AND ts < ? "
                          "AND reason LIKE ?", (lo, hi, pattern), db=self.db)[0]
        tax = flow("%tax%")
        booster = flow("Server booster%")
        wordle = flow("HMS Wordle%")
        welcomes = flow("Welcomed a new member%")
        chat = flow("Chatting activity%")
        pays = self.q("SELECT payer_id, recipient_id, amount, timestamp FROM pay_transfers WHERE timestamp >= ? "
                      "AND timestamp < ?", (lo, hi), db=self.db)
        pays = [p for p in pays if self.shown(p[0]) and self.shown(p[1]) and not self.pair_blocked(p[0], p[1])]
        biggest = max(pays, key=lambda p: p[2]) if pays else None
        returned = biggest and any(p[0] == biggest[1] and p[1] == biggest[0] and p[2] == biggest[2]
                                   and abs(p[3] - biggest[3]) < 86400 for p in pays)
        givers = Counter()
        receivers = defaultdict(set)
        pair = Counter()
        for a, b, n, _ in pays:
            givers[a] += n
            receivers[a].add(b)
            pair[(a, b)] += n
        everyone = self.q("SELECT user_id, balance FROM ukpence", db=self.db)
        bank = sum(int(b) for u, b in everyone if u in bots)  # the bot's balance is the Server Bank
        balances = sorted(((int(b), u) for u, b in everyone if u not in bots), reverse=True)
        total_h = sum(b for b, _ in balances) or 1
        named = [(b, u) for b, u in balances if self.shown(u)]
        rags = self.rags_to_riches()
        shop = self.q("SELECT item_id, SUM(quantity), SUM(price_paid) FROM shop_purchases WHERE purchase_time >= ? "
                      "AND purchase_time < ? GROUP BY item_id ORDER BY 3 DESC", (lo, hi), db=self.db)
        spender = [r for r in self.q("SELECT user_id, SUM(price_paid) s FROM shop_purchases WHERE purchase_time >= ? "
                                     "AND purchase_time < ? GROUP BY user_id ORDER BY s DESC LIMIT 20", (lo, hi), db=self.db)
                   if self.shown(r[0])][:1]
        lottery = self.q("SELECT winner_id, prize, pot, drawn_at FROM lottery_rounds WHERE drawn_at >= ? AND drawn_at < ? "
                         "AND winner_id IS NOT NULL ORDER BY prize DESC", (lo, hi), db=self.db)
        self.out["money"] = {
            "supply": supply, "bank": bank,
            "tax": -tax[0], "tax_n": tax[1], "booster": booster[0], "wordle": wordle[0], "wordle_n": wordle[1],
            "welcomes": welcomes[0], "welcomes_n": welcomes[1], "chat": chat[0],
            "pay_total": sum(p[2] for p in pays), "pay_n": len(pays),
            "biggest_pay": biggest and {"from": self.who(biggest[0]), "to": self.who(biggest[1]), "n": biggest[2],
                                        "day": datetime.fromtimestamp(biggest[3], UK).date().isoformat(),
                                        "returned": bool(returned)},
            "givers": [{"user": self.who(u), "n": n, "people": len(receivers[u])} for u, n in givers.most_common(3)],
            "pair": [{"from": self.who(a), "to": self.who(b), "n": n} for (a, b), n in pair.most_common(2)],
            "richest": [{"user": self.who(u), "n": b} for b, u in named[:10]],
            "top10_share": sum(b for b, _ in balances[:10]) / total_h,
            "top100": [b for b, _ in balances[:100]],
            "holders": sum(1 for b, _ in balances if b > 0),
            "rags": rags,
            "shop": [{"item": SHOP.get(i, i.replace("_", " ").title()), "n": q, "spent": s} for i, q, s in shop[:5]],
            "spender": spender and {"user": self.who(spender[0][0]), "n": spender[0][1]},
            "lottery": [{"user": self.who(w), "prize": p, "pot": pot} for w, p, pot, _ in lottery if self.shown(w)][:3],
        }

    def rags_to_riches(self):
        best = None
        cur, low, low_ts = None, None, None
        bots = {str(b) for b in self.bots}
        for u, ts, bal in self.db.execute("SELECT user_id, ts, balance_after FROM user_transactions WHERE ts >= ? "
                                          "AND ts < ? ORDER BY user_id, ts", (self.lo, self.hi)):
            if not self.shown(u):
                continue
            if u != cur:
                cur, low, low_ts = u, bal, ts
            if bal < low:
                low, low_ts = bal, ts
            rise = bal - low
            if best is None or rise > best[0]:
                best = (rise, u, low, bal, low_ts, ts)
        if not best:
            return None
        rise, u, low, high, t0, t1 = best
        day = lambda t: datetime.fromtimestamp(t, UK).date().isoformat()
        return {"user": self.who(u), "low": low, "high": high, "from": day(t0), "to": day(t1)}

    # ------------------------------------------------------------------ games and the rest
    def games(self):
        lo, hi = self.lo, self.hi
        bots = {str(b) for b in self.bots}
        out = {}
        kart = self.q("SELECT r.race_id, r.user_id, r.place, r.best_lap, k.track, k.mode FROM kart_results r "
                      "JOIN kart_races k ON k.id = r.race_id WHERE k.ended >= ? AND k.ended < ? AND k.outcome = 'race'",
                      (lo, hi), db=self.db)
        if kart:
            wins, laps = Counter(), {}
            races = set()
            for race, u, place, lap, track, mode in kart:
                races.add(race)
                if not u or not self.shown(u):
                    continue
                if mode == "race" and place == 1:
                    wins[u] += 1
                if lap and (track not in laps or lap < laps[track][0]):
                    laps[track] = (lap, u)
            out["kart"] = {"races": len(races), "racers": len({u for _, u, *_ in kart if u}),
                           "champions": [{"user": self.who(u), "wins": n} for u, n in wins.most_common(3)],
                           "laps": [{"track": TRACKS.get(t, t.title()), "lap": round(v[0], 2), "user": self.who(v[1])}
                                    for t, v in sorted(laps.items(), key=lambda kv: kv[1][0])][:6]}
        pvp = self.q("SELECT winner_id, loser_id, game FROM pvp_results WHERE timestamp >= ? AND timestamp < ?",
                     (lo, hi), db=self.db)
        rival = Counter()
        for w, l, g in pvp:
            if w and l and self.shown(w) and self.shown(l):
                rival[(min(w, l), max(w, l))] += 1
        if rival and rival.most_common(1)[0][1] >= 10:
            (a, b), n = rival.most_common(1)[0]
            a_wins = sum(1 for w, l, _ in pvp if w == a and l == b)
            out["rival"] = {"a": self.who(a), "b": self.who(b), "n": n, "a_wins": a_wins, "b_wins": n - a_wins}
        out["pvp_games"] = len(pvp)

        def daily(table, col, label):
            r = self.q(f"SELECT COUNT(*), COUNT(DISTINCT user_id), COALESCE(SUM({col}),0), MIN(date) FROM {table} "
                       f"WHERE started >= ? AND started < ?", (lo, hi), db=self.db)[0]
            score = "height" if col == "height" else "score"
            top = [t for t in self.q(f"SELECT user_id, MAX({score}) s FROM {table} WHERE started >= ? AND started < ? "
                                     f"GROUP BY user_id ORDER BY s DESC LIMIT 20", (lo, hi), db=self.db) if self.shown(t[0])][:1]
            if not r[0]:
                return None
            return {"label": label, "runs": r[0], "players": r[1], "total": r[2], "since": r[3],
                    "best": top and {"user": self.who(top[0][0]), "n": top[0][1]}}
        lo_ms, hi_ms = lo * 1000, hi * 1000
        # The daily games store start times in milliseconds.
        sample = self.q("SELECT MAX(started) FROM climb_runs", db=self.db)[0][0] or 0
        if sample > 10 ** 11:
            lo, hi = lo_ms, hi_ms
        out["daily"] = [d for d in (daily("climb_runs", "height", "Climb"), daily("paperboy_runs", "papers", "Paperboy"),
                                    daily("spitfire_runs", "score", "Spitfire")) if d]
        lo, hi = self.lo, self.hi
        try:
            profiles = json.loads((self.data / "skyrim_profiles.json").read_text())
        except FileNotFoundError:
            profiles = {}
        if profiles:
            stats = Counter()
            deaths, dragons = Counter(), Counter()
            for uid, p in profiles.items():
                s = p.get("stats", {})
                for k in ("delves", "clears", "deaths", "kills", "dragons", "sweetrolls"):
                    stats[k] += s.get(k, 0)
                if self.shown(uid):
                    deaths[uid] = s.get("deaths", 0)
                    dragons[uid] = s.get("dragons", 0)
            out["skyrim"] = {"players": len(profiles), **stats,
                             "since": min((p.get("created") for p in profiles.values() if p.get("created")), default=None),
                             "most_dead": {"user": self.who(deaths.most_common(1)[0][0]), "n": deaths.most_common(1)[0][1]},
                             "dragonborn": {"user": self.who(dragons.most_common(1)[0][0]), "n": dragons.most_common(1)[0][1]}}
        self.out["games"] = out

    def badges(self):
        """Bronze, silver, gold and secret badges earned by members: the haul, the medal table (golds first,
        like the Olympics), the rarest, the ones nobody has yet, and the secret ones, which are counted
        but never named or shown, because finding out what they are is the point of them."""
        try:
            cat = {r[0]: {"name": r[1], "desc": r[2], "icon": r[3], "tier": r[4]}
                   for r in self.q("SELECT id, name, description, icon_path, rarity FROM badges", db=self.db)}
            rows = self.q("SELECT user_id, badge_id, awarded_at FROM user_badges WHERE awarded_at >= ? AND awarded_at < ?",
                          (self.lo, self.hi), db=self.db)
        except sqlite3.OperationalError:
            return
        rows = [(int(u), b, t) for u, b, t in rows if b in cat and self.shown(u)]
        if not rows:
            return
        tier = lambda b: cat[b]["tier"]
        holders, per = defaultdict(set), defaultdict(Counter)
        for u, b, _ in rows:
            holders[b].add(u)
            per[u][tier(b)] += 1
        order = {"Gold": 0, "Silver": 1, "Bronze": 2, "Secret": 3}
        public = sorted((b for b in cat if tier(b) != "Secret"), key=lambda b: order.get(tier(b), 9))
        secret = [b for b in cat if tier(b) == "Secret"]
        shown = lambda b: {k: cat[b][k] for k in ("name", "desc", "icon", "tier")}
        table = sorted(per.items(), key=lambda kv: tuple(-kv[1][t] for t in ("Gold", "Silver", "Bronze", "Secret")))[:8]
        # The rarest three, spread around: a badge only one person already featured holds is skipped.
        rarest, seen = [], set()
        for b in sorted((b for b in public if holders[b]), key=lambda b: (len(holders[b]), order.get(tier(b), 9))):
            if not holders[b] <= seen and len(rarest) < 3:
                rarest.append(b)
                seen |= holders[b]
        common = max(public, key=lambda b: len(holders[b]))
        # The top secret hunter: most found, and of those, whoever got to that many first.
        got = defaultdict(list)
        for u, b, t in rows:
            if tier(b) == "Secret":
                got[u].append(t)
        hunter = min(got.items(), key=lambda kv: (-len(kv[1]), max(kv[1]))) if got else None
        try:
            paid = sum(a for u, a in self.q("SELECT user_id, amount FROM badge_rewards WHERE paid_at >= ? AND paid_at < ?",
                                            (self.lo, self.hi), db=self.db) if self.shown(u))
        except sqlite3.OperationalError:
            paid = None
        self.out["badges"] = {
            "since": datetime.fromtimestamp(min(t for _, _, t in rows), UK).date().isoformat(),
            "n": len(rows), "people": len(per), "paid": paid,
            "tiers": {t: sum(1 for _, b, _ in rows if tier(b) == t) for t in order},
            "catalogue": {t: sum(1 for b in cat if tier(b) == t) for t in order},
            "table": [{"user": self.who(u), **{t.lower(): c[t] for t in order}, "n": sum(c.values())} for u, c in table],
            "rarest": [{**shown(b), "n": len(holders[b]), "holders": [self.who(u) for u in sorted(holders[b])[:3]]} for b in rarest],
            "common": {**shown(common), "n": len(holders[common])},
            "unclaimed": [shown(b) for b in public if not holders[b]],
            "secrets": {"found_by": sorted((len(holders[b]) for b in secret), reverse=True), "finders": len(got),
                        "hunter": hunter and {"user": self.who(hunter[0]), "n": len(hunter[1])}},
        }

    def big_brother(self):
        try:
            housemates = self.q("SELECT user_id, status FROM bb_housemates", db=self.db)
        except sqlite3.OperationalError:
            return
        if not housemates:
            return
        winner = next((u for u, s in housemates if s == "winner"), None)
        count = lambda t: self.q(f"SELECT COUNT(*) FROM {t}", db=self.db)[0][0]
        evict_order = {}
        for tid, in self.q("SELECT target_id FROM bb_events WHERE kind = 'evicted' ORDER BY at ASC", db=self.db):
            k = str(tid)
            if k not in evict_order:
                evict_order[k] = len(evict_order) + 1
        cast = []
        for u, _ in housemates:
            k = str(u)
            uid = self.who(u) if self.shown(u) else "former"
            cast.append({"user": uid, "evicted": evict_order.get(k), "winner": k == str(winner)})
        cast.sort(key=lambda x: (x["evicted"] is None, x["evicted"] or 999, not x["winner"]))

        def top_shown(sql):
            for u, n in self.q(sql, db=self.db):
                if self.shown(u):
                    return {"user": self.who(u), "n": n}
            return None

        self.out["big_brother"] = {
            "housemates": len(housemates), "winner": winner and self.shown(winner) and self.who(winner),
            "messages": count("bb_messages"), "votes": count("bb_votes"), "diary": count("bb_diary"),
            "rounds": count("bb_rounds"), "challenges": count("bb_challenges"),
            "started": self.bb_start, "ended": self.bb_end,
            "evictions": len(evict_order),
            "cast": cast,
            "awards": {
                "loudest": top_shown("SELECT user_id, COUNT(*) n FROM bb_messages GROUP BY user_id ORDER BY n DESC LIMIT 10"),
                "diary_king": top_shown("SELECT user_id, COUNT(*) n FROM bb_diary GROUP BY user_id ORDER BY n DESC LIMIT 10"),
                "most_nominated": top_shown("SELECT nominee_id, COUNT(*) n FROM bb_nominations GROUP BY nominee_id ORDER BY n DESC LIMIT 10"),
                "most_voted": top_shown("SELECT nominee_id, COUNT(*) n FROM bb_votes GROUP BY nominee_id ORDER BY n DESC LIMIT 10"),
            },
        }

    def server(self):
        rows = self.q("SELECT date, data FROM daily_summaries WHERE date >= ? AND date < ?",
                      (self.since.isoformat(), self.until.isoformat()), db=self.db)
        joined = left = banned = boosts = 0
        for _, d in rows:
            d = json.loads(d)
            joined += d.get("members_joined", 0)
            left += d.get("members_left", 0)
            banned += d.get("members_banned", 0)
            boosts += d.get("boosters_gained", 0)
        members = sum(1 for p in self.discord["people"].values() if p.get("member") and not p.get("bot"))
        self.out["server"] = {"joined": joined, "left": left, "banned": banned, "boosts": boosts,
                              "days_covered": len(rows), "first_day": min((r[0] for r in rows), default=None),
                              "members": members}

    def wall(self, n=1152):
        rows = self.q("SELECT user_id, COUNT(*) k FROM messages WHERE ts >= ? AND ts < ? AND is_bot = 0 "
                      "GROUP BY user_id ORDER BY k DESC LIMIT ?", (self.lo, self.hi, n * 4))
        people = self.discord["people"]
        ids = [str(u) for u, _ in rows
               if self.shown(u) and "/embed/avatars/" not in people.get(str(u), {}).get("avatar", "")][:n]
        self.out["wall"] = ids
        self.featured.update(int(i) for i in ids)

    # ------------------------------------------------------------------ assemble
    def run(self):
        self.scan_messages()
        self.scan_last_year_words()
        self.numbers()
        self.race()
        self.calendar()
        self.channels()
        self.awards()
        self.people_chapter()
        self.hall_of_fame()
        self.iceberg()
        self.finale()
        self.words()
        self.casino()
        self.money()
        self.games()
        self.big_brother()
        self.badges()
        self.server()
        self.wall()
        people, unresolved = {}, []
        known = self.discord["people"]
        for uid in sorted(self.featured):
            p = known.get(str(uid))
            if p:
                people[str(uid)] = {"name": p["name"], "avatar": p["avatar"]}
            else:
                unresolved.append(str(uid))
                people[str(uid)] = {"name": "A former member",
                                    "avatar": f"https://cdn.discordapp.com/embed/avatars/{(uid >> 22) % 6}.png"}
        people["former"] = {"name": "A former member", "avatar": "https://cdn.discordapp.com/embed/avatars/0.png"}
        people.update(self.extra_people)
        (self.data / "unresolved.txt").write_text("\n".join(unresolved))
        emoji_names = {k: v for k, v in self.discord.get("emojis", {}).items()}
        last_day = self.until - timedelta(days=1)
        return {
            "meta": {"since": self.since.isoformat(), "until": last_day.isoformat(), "year": self.since.year,
                     "full_year": self.until >= date(self.since.year + 1, 1, 1),
                     "generated": datetime.now(UK).isoformat(timespec="minutes"),
                     "guild": self.discord.get("guild", {})},
            **self.out,
            "people": people,
            "emoji_names": emoji_names,
            "unresolved": len(unresolved),
        }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", default=f"{date.today().year}-01-01")
    ap.add_argument("--until", default=date.today().isoformat())
    ap.add_argument("--hof-picks", help="JSON list of message ids for the Hall of Fame, in order")
    ap.add_argument("--personal", help="also write everyone's personal Wrapped here (personal.json)")
    a = ap.parse_args()
    ex = Extract(a.data, date.fromisoformat(a.since), date.fromisoformat(a.until), a.hof_picks)
    result = ex.run()
    if a.personal:
        mine = ex.personal()
        Path(a.personal).write_text(json.dumps(mine, ensure_ascii=False, separators=(",", ":")))
        print(f"wrote {a.personal}: {len(mine['people'])} people, "
              f"{sum(p['video'] for p in mine['people'].values())} with a video")
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    print(f"wrote {a.out}: {len(result['people'])} people, {result['unresolved']} unresolved")


if __name__ == "__main__":
    main()
