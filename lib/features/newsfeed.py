"""News forum auto-poster: several outlets into the news forum, one post per story.

Every NEWSFEED_POLL_MINUTES the bot reads the feeds in config.NEWSFEED_FEEDS (BBC News, Sky News, the Guardian and the
Independent; ITV and the Telegraph are set up as outlets but have no working feed). Every article is tracked: when it
was first and last seen, which feeds carried it, and when it entered and last sat on its outlet's front page.

Articles on the same event are grouped into one story (a "cluster") across outlets, at most one article per outlet: a
new article joins the story whose headlines (and summaries) share most of its words (NEWSFEED_CROSS_MATCH_MIN). When
the overlap is only borderline (NEWSFEED_CROSS_MATCH_BORDERLINE up to the minimum), the story's AI judgement is shown
those near-matches and says which are the same event, and they are merged then. A story gets a signal score before
any AI is involved:

    on a front page now            +2   (BBC top stories, Sky's home feed)
    on two outlets' front pages    +1
    each hour on a front page      +1   (up to +3)
    a BBC live page                +3   (/news/live/: a major ongoing event, posted as a megathread)
    another outlet's live blog     +1   (Guardian /live/: often a general rolling blog, so it counts for less)
    each outlet beyond the first   +2   (+1 for a tabloid or partisan site, NEWSFEED_LIGHT_OUTLETS; up to +6: the
                                        strongest signal)

Only a story over the signal threshold goes to the AI, through the chat responder's own OpenAI client. The AI rates
its importance for this server, picks one to three forum tags (most relevant first), writes a neutral "why it matters", and says whether it is the
same developing story as one of the forum's open posts from the last few days. Then:

    an article of the story already linked in an open post -> nothing (no duplicate)
    same story as an open post  -> an "Update:" reply in that post (unarchived if needed)
    strong enough on its own    -> a new post
    breaking and rated 8+       -> a new post straight away, on a lower signal bar (the fast lane, below)
    otherwise                   -> nothing; it may be judged again if its signal climbs

The fast lane: a story that broke in the last NEWSFEED_BREAKING_WINDOW_MINUTES and already has a BBC live page, a
front page plus a second outlet, or three outlets is judged on the poll it qualifies and posts from
NEWSFEED_BREAKING_MIN_SIGNAL when the AI rates it NEWSFEED_BREAKING_MIN_IMPORTANCE or more, instead of waiting hours
on a front page to build signal. One it rates NEWSFEED_BREAKING_PIN_MIN_IMPORTANCE+ is pinned for
NEWSFEED_BREAKING_PIN_HOURS.

"Open posts" means every unlocked post in the forum that was opened, updated or talked in during the last
NEWSFEED_MATCH_DAYS, members' as well as Vic's: if a member got there first, the article goes into their post as an
update. Members' posts are only ever replied to, never edited, retagged or pinned.

One post per running story: before anything opens a new post, a second AI question (GROUP_PROMPT) checks it against
every open post by what it is about, whatever words the headlines use. A new turn, a reaction or a knock-on effect of a
story that already has a post goes in there as an update. A post of Vic's with NEWSFEED_MEGATHREAD_AFTER_UPDATES updates
gets the Megathread tag, a name for the whole story in place of its first headline, and the forum's pin while the story
keeps moving if nothing else has it.

A post links one article, the most neutral outlet that has the story (NEWSFEED_MAIN_LINK_ORDER: BBC, then Sky, ITV,
the Guardian, the Independent; a partly paywalled outlet only when nothing else has it, a paywalled article never),
then the "why it matters", an "Also covered by" line linking the other outlets (embeds suppressed, so only the main
link previews) and a footer naming the outlet linked. Updates link the same way.

There is no daily cap on new posts: a strong story posts when it qualifies, at most NEWSFEED_MAX_NEW_PER_RUN per poll
(breaking ones first) and NEWSFEED_MAX_NEW_PER_HOUR in any hour as a safety net. A story whose linked article was
published over NEWSFEED_STALE_HOURS ago is never opened as a new post. A story is only ever posted once: every article
URL in it is recorded (persisted), and an article from another outlet that joins a posted story later is recorded
against that post too. BBC live pages get the Megathread tag and are pinned while their live page is on the front
page. Discord allows one pinned post per forum: Vic only ever moves its own pin, to a story rated at least as high,
and never unpins a post someone else pinned. Every post's message count and
reactions are recorded at 24h and 72h so the thresholds can be tuned.

Everything that can be is a pure function (parsing, clustering, scoring, matching, caps, the decision) so it can be
tested without Discord or the network. State: data/json/newsfeed_state.json and data/json/newsfeed_engagement.json.
"""

import asyncio
import email.utils
import functools
import gzip
import html
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

import pytz

import config
from lib.core.file_operations import atomic_write_json, load_json_file

logger = logging.getLogger(__name__)

UK_TZ = pytz.timezone("Europe/London")
USER_AGENT = "Mozilla/5.0 (compatible; HMSVictoryBot/1.0; news forum)"
FETCH_TIMEOUT = 20            # seconds per feed
MAX_FEED_BYTES = 3 * 1024 * 1024
MAX_JUDGE_PER_RUN = 6         # AI calls per poll at most
MAX_MAYBE_SAME = 4            # borderline other-outlet stories shown to the AI per judgement
MEGATHREAD_TAG = "Megathread"
SPORT_TAG = "Sport"
MAX_AI_TAGS = 3          # topic tags the AI may give a post (the primary first); a tone tag and Megathread make 5
GOOD_NEWS_TAG = "Good News"
HEAVY_TAG = "Heavy"
TONE_TAGS = {"good": GOOD_NEWS_TAG, "heavy": HEAVY_TAG}
MAX_POST_TAGS = 5        # Discord's limit on tags per forum post
TITLE_LIMIT = 100             # Discord's thread name limit
STORY_TTL = 3 * 86400         # forget an article this long after it was last seen in any feed
POSTED_TTL = 30 * 86400       # remember posted URLs this long (dedupe)
THREAD_TTL = 7 * 86400
FOOTER = "-# Posted automatically from {source}. Comments here are about this story; something new? Start a new post."

_lock = asyncio.Lock()


# ---------------------------------------------------------------- outlets

def outlet_info(outlet: str) -> Tuple[str, str, str]:
    """(footer name, short name, paywall) for an outlet key."""
    return tuple(config.NEWSFEED_OUTLETS.get(outlet) or (outlet, outlet, "free"))


def outlet_label(outlet: str) -> str:
    return outlet_info(outlet)[0]


def outlet_short(outlet: str) -> str:
    return outlet_info(outlet)[1]


_HOSTS = (("bbc.co.uk", "bbc"), ("bbc.com", "bbc"), ("news.sky.com", "sky"), ("skynews.com", "sky"),
          ("itv.com", "itv"), ("theguardian.com", "guardian"), ("independent.co.uk", "independent"),
          ("telegraph.co.uk", "telegraph"), ("dailymail.co.uk", "mail"), ("dailymail.com", "mail"),
          ("express.co.uk", "express"), ("mirror.co.uk", "mirror"), ("huffingtonpost.co.uk", "huffpost"),
          ("gbnews.com", "gbnews"), ("thesun.co.uk", "sun"), ("inews.co.uk", "i"))


def outlet_of(url: str) -> Optional[str]:
    host = (urlsplit(url or "").netloc or "").lower()
    for suffix, outlet in _HOSTS:
        if host == suffix or host.endswith("." + suffix):
            return outlet
    return None


def outlet_rank(outlet: str) -> Tuple[int, int]:
    """Sort key for the main link: free outlets before partly paywalled ones, then NEWSFEED_MAIN_LINK_ORDER."""
    order = list(config.NEWSFEED_MAIN_LINK_ORDER)
    pos = order.index(outlet) if outlet in order else len(order)
    return (0 if outlet_info(outlet)[2] == "free" else 1, pos)


# ---------------------------------------------------------------- parsing

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text: Optional[str]) -> str:
    """Plain text from a feed description that may hold HTML (the Guardian's do) or entities."""
    if not text:
        return ""
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def normalise_url(url: Optional[str]) -> str:
    """One key per article: https, lower-case host, no query (BBC adds at_medium tracking), no fragment (BBC guids end
    in #1), no trailing slash, and bbc.com folded into bbc.co.uk."""
    if not url:
        return ""
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.netloc or "").lower()
    if host.startswith("www.bbc.com") or host == "bbc.com":
        host = "www.bbc.co.uk"
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, "", ""))


def is_site_root(url: Optional[str]) -> bool:
    """True for a site's bare front page. WordPress feeds (the Sun, the i) give each article a guid like
    https://www.thesun.co.uk/?p=123, which normalise_url cuts down to this: it can't tell two articles apart."""
    if not (url or "").startswith("http"):
        return False
    try:
        return urlsplit(url).path in ("", "/")
    except ValueError:
        return False


def guid_key(guid: Optional[str]) -> str:
    """The dedupe key for a feed's guid, or "" when it doesn't identify one article (the article's URL does then)."""
    guid = guid or ""
    if not guid.startswith("http"):
        return guid
    key = normalise_url(guid)
    return "" if is_site_root(key) else key


def parse_date(text: Optional[str]) -> Optional[float]:
    """Epoch seconds from an RSS (RFC 822) or Atom (ISO 8601) date, or None."""
    if not text:
        return None
    text = text.strip()
    try:
        dt = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _child_text(el, name: str) -> str:
    for child in el:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _feed_image(el) -> str:
    """The item's picture, from media:thumbnail, media:content or an image enclosure (Sky sends all three). '' if none."""
    for child in el:
        name = _local(child.tag)
        url = (child.get("url") or "").strip()
        if not url.startswith("https://"):
            continue
        if name == "thumbnail" or (name in ("content", "enclosure")
                                   and (child.get("type") or "image/").startswith("image/")):
            return url
    return ""


def parse_feed(data) -> List[Dict[str, Any]]:
    """Items from an RSS 2.0 or Atom feed: [{title, summary, link, url, guid, published, image}]. Bad XML gives [].
    A gzipped body (the Independent gzips even when not asked to) is unpacked first."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if data and data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError):
            return []
    if not data or len(data) > MAX_FEED_BYTES:
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    items = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind == "item":
            link = _child_text(el, "link")
            guid = _child_text(el, "guid")
            if not link and guid.startswith("http"):
                link = guid
            published = parse_date(_child_text(el, "pubDate") or _child_text(el, "date"))
            summary = _child_text(el, "description")
        elif kind == "entry":
            link = ""
            for child in el:
                if _local(child.tag) == "link" and child.get("rel", "alternate") == "alternate":
                    link = child.get("href", "")
                    break
            guid = _child_text(el, "id")
            published = parse_date(_child_text(el, "published") or _child_text(el, "updated"))
            summary = _child_text(el, "summary") or _child_text(el, "content")
        else:
            continue
        title = strip_html(_child_text(el, "title"))
        if not title or not link:
            continue
        items.append({
            "title": title,
            "summary": strip_html(summary)[:500],
            "link": link.strip(),
            "url": normalise_url(link),
            "guid": guid_key(guid),
            "published": published,
            "image": _feed_image(el),
        })
    return items


def is_live_url(url: str) -> bool:
    """Live pages: BBC /news/live/..., Guardian .../live/YYYY/... blogs."""
    parts = urlsplit(url or "")
    outlet = outlet_of(url)
    if outlet == "bbc":
        return parts.path.startswith("/news/live/")
    if outlet == "guardian":
        return "/live/" in parts.path
    return False


def is_megathread_url(url: str) -> bool:
    """A BBC live page marks a major ongoing event, so its post is a megathread (tagged, and pinned when nothing else
    is). The Guardian's live blogs are often general rolling ones ("UK politics live"), so they never are."""
    return is_live_url(url) and outlet_of(url) == "bbc"


# What is never posted or tracked: video, audio, galleries, opinion and comment, games and puzzles.
_NOT_POSTABLE = ("/videos/", "/video/", "/av/", "/sounds/", "/iplayer/", "/programmes/", "/reel/", "/newsbeat/",
                 "/news/in_pictures", "/news/resources/", "/audio/", "/gallery/", "/picture/", "/commentisfree/",
                 "/voices/", "/opinion/", "/comment/", "/crosswords/", "/games/", "/podcasts/", "/extra/")
_SECTIONS = {
    "bbc": ("/news/", "/sport/"),
    "sky": ("/story/",),
    "itv": ("/news/",),
    "guardian": ("/",),
    "independent": ("/news/", "/bulletin/", "/climate-change/", "/sport/", "/money/", "/tech/"),
    "telegraph": ("/news/", "/politics/", "/world-news/", "/business/", "/money/", "/sport/", "/football/",
                  "/global-health/", "/royal-family/", "/us/"),
    # News sections only: their showbiz, TV, sport, money advice, lifestyle and picture pages live elsewhere.
    "mail": ("/news/",),
    "express": ("/news/",),
    "mirror": ("/news/",),
    "sun": ("/news/",),
    "i": ("/news/",),
    "gbnews": ("/news/", "/politics/", "/royal/"),   # not /opinion/, /shows/ or video
    "huffpost": ("/entry/",),                         # every HuffPost article is /entry/; the AI weeds out the rest
}


def is_postable_url(url: str) -> bool:
    """Articles and live pages from a known outlet: no video, audio, galleries, opinion pieces or puzzles."""
    outlet = outlet_of(url)
    if outlet is None:
        return False
    path = urlsplit(url or "").path
    if not any(path.startswith(prefix) for prefix in _SECTIONS.get(outlet, ("/",))) or path in ("", "/"):
        return False
    return not any(bit in path for bit in _NOT_POSTABLE)


def is_paywalled_url(url: str) -> bool:
    outlet = outlet_of(url)
    if outlet and outlet_info(outlet)[2] == "full":
        return True
    path = urlsplit(url or "").path
    return any(p in path for p in config.NEWSFEED_PAYWALL_URL_PATTERNS)


_SPORT_SECTIONS = ("/sport/", "/football/", "/rugby-union/", "/rugby-league/", "/cricket/", "/formula-1/", "/tennis/",
                   "/golf/", "/boxing/")


def is_sport_url(url: str) -> bool:
    path = urlsplit(url or "").path
    return any(path.startswith(s) or (outlet_of(url) == "independent" and s in path) for s in _SPORT_SECTIONS)


@functools.lru_cache(maxsize=4)
def _excluded_re(terms: Tuple[str, ...]):
    return re.compile(r"\b(?:" + "|".join(terms) + r")\b", re.I) if terms else None


def excluded_topic(*texts: Optional[str]) -> Optional[str]:
    """The first config.NEWSFEED_EXCLUDED_TOPICS match in any of the texts (headline, summary, link), else None."""
    rx = _excluded_re(tuple(getattr(config, "NEWSFEED_EXCLUDED_TOPICS", ()) or ()))
    if rx is None:
        return None
    for text in texts:
        m = rx.search((text or "").replace("-", " ").replace("_", " ")) or rx.search(text or "")
        if m:
            return m.group(0).lower()
    return None


def story_excluded(entries: Iterable[Dict[str, Any]]) -> Optional[str]:
    for e in entries:
        hit = excluded_topic(e.get("title"), e.get("summary"), e.get("url"))
        if hit:
            return hit
    return None


# ---------------------------------------------------------------- matching

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be been before being below between both but by can
could did do does doing down during each few for from further had has have having he her here hers him his how i if in
into is it its itself just me more most my new no nor not now of off on once only or other our out over own s same says
said she should so some such than that the their them then there these they this those through to too under until up
very was we were what when where which while who whom why will with would you your yet so far amid over after us uk
how what why who year years day days week weeks live latest update updates news bbc first last back know get gets got
make makes made take takes told tells call calls one two three four five six seven eight nine ten
sky guardian independent itv telegraph
""".split())
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


@functools.lru_cache(maxsize=20000)
def _tokens(text: str) -> frozenset:
    out = set()
    for word in _WORD_RE.findall((text or "").lower().replace("’", "'").replace("‘", "'")):
        word = word.split("'")[0]
        if len(word) < 3 or word in STOPWORDS:
            continue
        if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.add(word)
    return frozenset(out)


def tokens(text: str) -> set:
    """Significant words: lower-case, no stopwords, no short words, a plain plural 's' folded."""
    return set(_tokens(text or ""))


def overlap(a: str, b: str, min_shared: int = 2) -> float:
    """Share of the shorter text's significant words that the other also has (0 when fewer than min_shared match)."""
    ta, tb = _tokens(a or ""), _tokens(b or "")
    if not ta or not tb:
        return 0.0
    shared = len(ta & tb)
    if shared < min_shared:
        return 0.0
    return shared / min(len(ta), len(tb))


def match_score(title_a: str, title_b: str, summary_a: str = "", summary_b: str = "") -> float:
    """How alike two articles are (0-1): the headlines' word overlap, or headline plus summary overlap (needing 4 shared
    words, and scaled so 0.8 of the threshold there counts as the threshold)."""
    score = overlap(title_a, title_b)
    if summary_a and summary_b:
        score = max(score, overlap(f"{title_a} {summary_a}", f"{title_b} {summary_b}", min_shared=4) / 0.8)
    return score


def same_story_heuristic(title_a: str, title_b: str, summary_a: str = "", summary_b: str = "",
                         threshold: Optional[float] = None) -> bool:
    """Cheap cross-outlet check: the headlines share most of their words, or headline plus summary share a lot."""
    threshold = config.NEWSFEED_CROSS_MATCH_MIN if threshold is None else threshold
    return match_score(title_a, title_b, summary_a, summary_b) >= threshold


def _entry_score(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    return match_score(a.get("title", ""), b.get("title", ""), a.get("summary", ""), b.get("summary", ""))


def _full_tokens(entry: Dict[str, Any]) -> frozenset:
    return _tokens(f"{entry.get('title', '')} {entry.get('summary', '')}")


def candidate_threads(entry: Dict[str, Any], threads: Iterable[Dict[str, Any]], threshold: Optional[float] = None,
                      limit: int = 4) -> List[Dict[str, Any]]:
    """Open posts that look close enough to show the AI as possible 'same story' matches, best first."""
    threshold = config.NEWSFEED_THREAD_PREFILTER_MIN if threshold is None else threshold
    text = f"{entry.get('title', '')} {entry.get('summary', '')}"
    scored = []
    for thread in threads:
        other = f"{thread.get('title', '')} {thread.get('summary', '')}"
        score = max(overlap(entry.get("title", ""), thread.get("title", "")), overlap(text, other, min_shared=3))
        if score >= threshold:
            scored.append((score, thread))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [thread for _, thread in scored[:limit]]


# ---------------------------------------------------------------- tracking

def empty_state() -> Dict[str, Any]:
    return {
        "stories": {},       # article url -> {outlet, title, summary, link, feeds, first_seen, top_first, cluster, ...}
        "clusters": {},      # cluster id -> {members: [urls], created, verdict, judgements, signal, done, thread_id}
        "posted": {},        # url (and guid) -> {ts, thread_id, kind}: dedupe
        "threads": [],       # posts Vic opened: {id, title, summary, url, urls, outlet, tag, created, live, ...}
        "daily": {},         # UK day -> new posts
        "daily_updates": {},
        "daily_dry": {},
        "daily_dry_updates": {},
        "feed_health": {},   # feed name -> {failures, until, ok}
        "member_posts": {},  # members' post id -> {summary, urls, fetched, created}: their opening message, cached
        "member_updates": {},  # members' post id -> when Vic last added an update there
        "paused": False,
        "dry_run": None,     # None = follow config.NEWSFEED_DRY_RUN
        "last_run": None,
        "last_error": None,
    }


def load_state() -> Dict[str, Any]:
    try:
        state = load_json_file(config.NEWSFEED_STATE_FILE) or {}
    except Exception:
        logger.exception("[NEWSFEED] could not read %s; starting empty", config.NEWSFEED_STATE_FILE)
        state = {}
    for key, value in empty_state().items():
        state.setdefault(key, value)
    # The BBC-only version kept other outlets' headlines apart (they are stories now, re-read on the next poll) and
    # tracked BBC video and audio items too (never postable, so they'd only take the BBC's place in a story).
    state.pop("others", None)
    state["stories"] = {u: e for u, e in state["stories"].items() if is_postable_url(u)}
    for url, entry in state["stories"].items():
        entry.setdefault("outlet", outlet_of(url))
    reopened = repair_site_root_guids(state)
    if reopened:
        logger.info("[NEWSFEED] reopened %d stories wrongly marked as posted by a shared guid", reopened)
    return state


def save_state(state: Dict[str, Any]) -> None:
    atomic_write_json(config.NEWSFEED_STATE_FILE, state, indent=1)


def is_dry_run(state: Dict[str, Any]) -> bool:
    return bool(config.NEWSFEED_DRY_RUN if state.get("dry_run") is None else state["dry_run"])


def observe(state: Dict[str, Any], results: Dict[str, List[Dict[str, Any]]], feeds: Dict[str, Tuple[str, str, str]],
            now: float) -> None:
    """Fold one poll's feed items into the state. Every outlet's articles are tracked; video, audio, opinion and the
    like are left out (they could never be posted, and would only crowd a story's one place per outlet)."""
    stories = state["stories"]
    for name, items in results.items():
        _, outlet, kind = feeds[name]
        for item in items:
            url = item["url"]
            if not url or not is_postable_url(url) or outlet_of(url) != outlet:
                continue
            entry = stories.setdefault(url, {"first_seen": now, "feeds": []})
            entry.update({"outlet": outlet, "title": item["title"], "summary": item["summary"], "link": item["link"],
                          "guid": item.get("guid") or "", "last_seen": now})
            if item.get("published"):
                entry["published"] = item["published"]
            if item.get("image"):
                entry["image"] = item["image"]
            if name not in entry["feeds"]:
                entry["feeds"].append(name)
            if kind == "top":
                entry.setdefault("top_first", now)
                entry["top_last"] = now


REPAIR_HOURS = 12


def repair_site_root_guids(state: Dict[str, Any], now: Optional[float] = None) -> int:
    """Undo the damage of guids that were only a site's front page (see is_site_root): once one story with a Sun article
    was posted, every later story with a Sun article counted as posted too. Drops those keys and reopens the stories
    they closed (no article of theirs was posted or linked itself) that began in the last REPAIR_HOURS, so old news isn't
    posted in one go. Returns how many were reopened."""
    now = now or time.time()
    posted, stories = state.get("posted") or {}, state.get("stories") or {}
    roots = [key for key in posted if is_site_root(key)]
    for key in roots:
        del posted[key]
    shared = {url for url, entry in stories.items() if is_site_root(entry.get("guid"))}
    for url in shared:
        stories[url]["guid"] = ""
    if not roots:
        return 0
    reopened = 0
    for cluster in (state.get("clusters") or {}).values():
        members = cluster.get("members", [])
        if not cluster.get("done") or not shared.intersection(members):
            continue
        if now - (cluster.get("created") or 0) > REPAIR_HOURS * 3600:
            continue
        keys = [k for u in members for k in (u, stories.get(u, {}).get("guid")) if k]
        if any(posted.get(k, {}).get("kind") not in (None, "also covered") for k in keys):
            continue
        cluster.pop("done", None)
        cluster.pop("thread_id", None)
        for key in keys:
            posted.pop(key, None)
        reopened += 1
    return reopened


def prune(state: Dict[str, Any], now: float) -> None:
    state["stories"] = {u: e for u, e in state["stories"].items() if now - e.get("last_seen", now) < STORY_TTL}
    state["posted"] = {u: e for u, e in state["posted"].items() if now - e.get("ts", now) < POSTED_TTL}
    state["threads"] = [t for t in state["threads"]
                        if now - max(t.get("created") or now, t.get("last_update") or 0, t.get("active") or 0) < THREAD_TTL]
    cutoff = uk_day(now - 14 * 86400)
    for key in ("daily", "daily_updates", "daily_dry", "daily_dry_updates"):
        state[key] = {d: n for d, n in state[key].items() if d >= cutoff}


# ---------------------------------------------------------------- clustering

_CLUSTER_FIELDS = ("verdict", "judgements", "judged_signal", "judged_threads", "grouped", "done", "failures")


def cluster_outlets(state: Dict[str, Any], cid: str) -> set:
    stories = state["stories"]
    return {stories[u]["outlet"] for u in state["clusters"].get(cid, {}).get("members", []) if u in stories}


def assign_clusters(state: Dict[str, Any], threshold: Optional[float] = None) -> List[Tuple[str, str]]:
    """Put every article not yet in a story into one: the story it matches best (score at or over the threshold,
    against any of the story's articles) where that outlet isn't already represented, else a new story of its own.
    Stories keep their id (the first article's URL) and their judgement as articles join. Returns the (url, cluster)
    joins made, for logging and tests."""
    threshold = config.NEWSFEED_CROSS_MATCH_MIN if threshold is None else threshold
    stories, clusters = state["stories"], state.setdefault("clusters", {})
    for cid, cluster in list(clusters.items()):
        cluster["members"] = [u for u in cluster.get("members", []) if u in stories and stories[u].get("cluster") == cid]
        if not cluster["members"]:
            del clusters[cid]
    index: Dict[str, set] = {}
    for cid, cluster in clusters.items():
        for url in cluster["members"]:
            for tok in _full_tokens(stories[url]):
                index.setdefault(tok, set()).add(cid)
    fresh = [u for u, e in stories.items() if e.get("cluster") not in clusters]
    fresh.sort(key=lambda u: (outlet_rank(stories[u].get("outlet", "")), stories[u].get("first_seen", 0), u))
    joins = []
    for url in fresh:
        entry = stories[url]
        toks = _full_tokens(entry)
        counts: Dict[str, int] = {}
        for tok in toks:
            for cid in index.get(tok, ()):
                counts[cid] = counts.get(cid, 0) + 1
        best, best_score = None, 0.0
        for cid, shared in counts.items():
            if shared < 2:
                continue
            members = clusters[cid]["members"]
            if any(stories[m].get("outlet") == entry.get("outlet") for m in members):
                continue
            score = max(_entry_score(entry, stories[m]) for m in members)
            if score > best_score:
                best, best_score = cid, score
        if best is not None and best_score >= threshold:
            clusters[best]["members"].append(url)
            entry["cluster"] = best
            joins.append((url, best))
            cid = best
        else:
            cid = url
            cluster = {"members": [url], "created": entry.get("first_seen")}
            for field in _CLUSTER_FIELDS:  # an article tracked by the BBC-only version brings its judgement along
                if field in entry:
                    cluster[field] = entry.pop(field)
            clusters[cid] = cluster
            entry["cluster"] = cid
        for tok in toks:
            index.setdefault(tok, set()).add(cid)
    return joins


def cluster_entries(state: Dict[str, Any], cid: str) -> List[Dict[str, Any]]:
    stories = state["stories"]
    out = []
    for url in state["clusters"].get(cid, {}).get("members", []):
        if url in stories:
            out.append(dict(stories[url], url=url))
    return out


def sync_posted(state: Dict[str, Any], now: float) -> None:
    """A story with any article already posted (or linked in a post) is done: every other article in it is recorded
    against the same post, so a second outlet's version is never posted again."""
    posted = state["posted"]
    for cid, cluster in state["clusters"].items():
        members = cluster.get("members", [])
        hit = None
        for url in members:
            entry = state["stories"].get(url, {})
            hit = posted.get(url) or (posted.get(entry.get("guid")) if entry.get("guid") else None)
            if hit:
                break
        if not hit:
            continue
        cluster["done"] = True
        if hit.get("thread_id"):
            cluster.setdefault("thread_id", hit.get("thread_id"))
        for url in members:
            if url not in posted:
                posted[url] = {"ts": now, "thread_id": hit.get("thread_id"), "kind": "also covered"}


def merge_clusters(state: Dict[str, Any], keep: str, other: str, now: float) -> bool:
    """The AI says `other` is the same event as `keep`. With no outlet in common, other's articles move into keep (a
    posted side makes the whole story posted). With one in common they can't share a story, but if `other` was
    posted, `keep` is marked as covered by that post. Returns whether anything changed."""
    clusters, stories = state["clusters"], state["stories"]
    if keep not in clusters or other not in clusters or keep == other:
        return False
    a, b = clusters[keep], clusters[other]
    if not (cluster_outlets(state, keep) & cluster_outlets(state, other)):
        for url in b["members"]:
            stories[url]["cluster"] = keep
            a["members"].append(url)
        if b.get("done"):
            a["done"] = True
            a.setdefault("thread_id", b.get("thread_id"))
        del clusters[other]
        sync_posted(state, now)
        return True
    if b.get("done"):
        hit = {"ts": now, "thread_id": b.get("thread_id"), "kind": "same story"}
        for url in a["members"]:
            state["posted"].setdefault(url, dict(hit))
        a["done"] = True
        a.setdefault("thread_id", b.get("thread_id"))
        return True
    return False


def maybe_same(state: Dict[str, Any], cid: str, index: Optional[Dict[str, set]] = None,
               low: Optional[float] = None, high: Optional[float] = None, limit: int = MAX_MAYBE_SAME
               ) -> List[Tuple[float, str]]:
    """Other stories that might be the same event (score from the borderline up to the match threshold), best first,
    from outlets this story lacks (another article from an outlet it already has is a follow-up, which is the update
    path's job). These go to the AI to settle."""
    low = config.NEWSFEED_CROSS_MATCH_BORDERLINE if low is None else low
    high = config.NEWSFEED_CROSS_MATCH_MIN if high is None else high
    clusters, stories = state["clusters"], state["stories"]
    mine = cluster_entries(state, cid)
    if not mine:
        return []
    outlets = {e["outlet"] for e in mine}
    if index is None:
        index = cluster_index(state)
    counts: Dict[str, int] = {}
    for entry in mine:
        for tok in _full_tokens(entry):
            for other in index.get(tok, ()):
                if other != cid:
                    counts[other] = counts.get(other, 0) + 1
    scored = []
    for other, shared in counts.items():
        if shared < 2 or other not in clusters:
            continue
        theirs = cluster_entries(state, other)
        if not theirs or {e["outlet"] for e in theirs} & outlets:
            continue
        score = max(_entry_score(x, y) for x in mine for y in theirs)
        if low <= score < high:
            scored.append((score, other))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored[:limit]


def cluster_index(state: Dict[str, Any]) -> Dict[str, set]:
    index: Dict[str, set] = {}
    for cid, cluster in state["clusters"].items():
        for url in cluster.get("members", []):
            entry = state["stories"].get(url)
            if entry:
                for tok in _full_tokens(entry):
                    index.setdefault(tok, set()).add(cid)
    return index


def main_entry(entries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The article to link: postable and not paywalled, from the most neutral outlet that has the story (a partly
    paywalled outlet only when no free one does)."""
    usable = [e for e in entries if is_postable_url(e["url"]) and not is_paywalled_url(e["url"])]
    if not usable:
        return None
    return min(usable, key=lambda e: (outlet_rank(e["outlet"]), e.get("first_seen", 0)))


def also_covered(entries: List[Dict[str, Any]], main: Dict[str, Any]) -> List[Tuple[str, str]]:
    """(short outlet name, link) for every other outlet in the story, most neutral first."""
    others = [e for e in entries if e["url"] != main["url"]]
    others.sort(key=lambda e: outlet_rank(e["outlet"]))
    return [(outlet_short(e["outlet"]), e.get("link") or e["url"]) for e in others]


# ---------------------------------------------------------------- scoring

def in_top_now(entry: Dict[str, Any], now: float, poll_seconds: float) -> bool:
    """Still on its outlet's front page: seen there on this poll (or the last, allowing for a slow fetch)."""
    top_last = entry.get("top_last")
    return top_last is not None and now - top_last <= poll_seconds * 1.6


def hours_in_top(entry: Dict[str, Any]) -> float:
    if entry.get("top_first") is None or entry.get("top_last") is None:
        return 0.0
    return max(0.0, (entry["top_last"] - entry["top_first"]) / 3600)


def signal_score(entries, now: float, poll_seconds: float) -> Tuple[int, List[str]]:
    """The pre-AI importance signal for a story (all its outlets' articles) and the reasons for it. A single article
    dict is taken as a story of one."""
    if isinstance(entries, dict):
        entries = [entries]
    score, reasons = 0, []
    fronts = sorted({e.get("outlet", "?") for e in entries if in_top_now(e, now, poll_seconds)},
                    key=outlet_rank)
    if fronts:
        score += 2
        reasons.append("front page " + ", ".join(outlet_short(o) for o in fronts))
        if len(fronts) >= 2:
            score += 1
    hours = int(max((hours_in_top(e) for e in entries), default=0))
    if hours:
        score += min(hours, 3)
        reasons.append(f"{hours}h on a front page")
    lives = [e.get("link") or e.get("url") or "" for e in entries]
    if any(is_megathread_url(u) for u in lives):
        score += 3
        reasons.append("live page")
    elif any(is_live_url(u) for u in lives):
        score += 1
        reasons.append("live blog")
    outlets = {e.get("outlet") for e in entries}
    if len(outlets) > 1:
        score += min(outlet_points(outlets), 6)
        reasons.append(f"{len(outlets)} outlets")
    return score, reasons


def outlet_points(outlets: Iterable[str]) -> int:
    """Points for the outlets carrying a story beyond its first (the weightiest): +2 for a main outlet, +1 for a
    tabloid or partisan site (config.NEWSFEED_LIGHT_OUTLETS). Uncapped; signal_score caps it."""
    light = set(getattr(config, "NEWSFEED_LIGHT_OUTLETS", ()) or ())
    points = sorted((1 if o in light else 2 for o in set(outlets)), reverse=True)
    return sum(points[1:])


def is_fresh(entry: Dict[str, Any], now: float, max_age_hours: Optional[float] = None) -> bool:
    max_age_hours = config.NEWSFEED_MAX_AGE_HOURS if max_age_hours is None else max_age_hours
    published = entry.get("published") or entry.get("first_seen") or now
    return now - published <= max_age_hours * 3600


def story_started(entries: Iterable[Dict[str, Any]], now: float) -> float:
    """When the story broke: the earliest publish time or first sighting of any of its articles (some feeds move an
    article's date forward when it's edited, so a re-dated old story doesn't look new)."""
    times = [t for e in entries for t in (e.get("published"), e.get("first_seen")) if t]
    return min(times) if times else now


def is_breaking(entries: List[Dict[str, Any]], now: float, poll_seconds: float,
                window_minutes: Optional[float] = None) -> bool:
    """The fast lane: a story that broke in the last NEWSFEED_BREAKING_WINDOW_MINUTES and already has a BBC live page,
    is on a front page with a second outlet carrying it (a main one, or two lighter ones), or has 4+ outlet points
    beyond its first outlet (three main outlets, or the equivalent with tabloids counting half)."""
    window_minutes = config.NEWSFEED_BREAKING_WINDOW_MINUTES if window_minutes is None else window_minutes
    if not entries or now - story_started(entries, now) > window_minutes * 60:
        return False
    points = outlet_points({e.get("outlet") for e in entries})
    if any(is_megathread_url(e.get("link") or e.get("url") or "") for e in entries):
        return True
    if points >= 2 and any(in_top_now(e, now, poll_seconds) for e in entries):
        return True      # a front page plus a second main outlet (or two lighter ones)
    return points >= 4   # 3 main outlets, or as much from lighter ones


def is_stale(view: Dict[str, Any], now: float, stale_hours: Optional[float] = None) -> bool:
    """Too old to open a new post on: the article the post would link was published over NEWSFEED_STALE_HOURS ago (a
    story that only qualifies days later is old news by then). Updates to an open post aren't affected."""
    stale_hours = config.NEWSFEED_STALE_HOURS if stale_hours is None else stale_hours
    main = view.get("main") or {}
    # Some feeds move an article's date forward when it's edited, so the first time Vic saw it counts too.
    published = min([t for t in (main.get("published"), main.get("first_seen")) if t] or [now])
    return now - published > stale_hours * 3600


def new_posts_last_hour(state: Dict[str, Any], now: float, dry: bool) -> int:
    """New posts (or dry-run ones) opened in the last 60 minutes, for the runaway safety net."""
    return sum(1 for t in state.get("threads", [])
               if bool(t.get("dry")) == bool(dry) and now - (t.get("created") or 0) < 3600)


def already_posted(state: Dict[str, Any], url: str, guid: str = "") -> bool:
    posted = state.get("posted") or {}
    return bool((url and url in posted) or (guid and guid in posted))


def mark_posted(state: Dict[str, Any], entry_url: str, guid: str, now: float, thread_id, kind: str) -> None:
    record = {"ts": now, "thread_id": str(thread_id) if thread_id else None, "kind": kind}
    state["posted"][entry_url] = record
    if guid and guid != entry_url:
        state["posted"][guid] = record


def mark_story_posted(state: Dict[str, Any], entries: List[Dict[str, Any]], now: float, thread_id, kind: str,
                      cid: Optional[str] = None) -> None:
    """Record every article of a story (URL and guid) against one post, and the story as done."""
    for entry in entries:
        mark_posted(state, entry["url"], entry.get("guid", ""), now, thread_id, kind)
    cluster = state.get("clusters", {}).get(cid) if cid else None
    if cluster is not None:
        cluster["done"] = True
        cluster["thread_id"] = str(thread_id) if thread_id else None


def uk_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, UK_TZ).strftime("%Y-%m-%d")


def cap_allows(state: Dict[str, Any], key: str, now: float, cap: int) -> bool:
    return int(state.get(key, {}).get(uk_day(now), 0)) < cap


def bump_cap(state: Dict[str, Any], key: str, now: float) -> None:
    day = uk_day(now)
    state.setdefault(key, {})[day] = int(state[key].get(day, 0)) + 1


def backoff_seconds(failures: int, base: float, cap: float = 7200) -> float:
    """How long to leave a failing feed alone: retried on the next poll after one failure, then doubling to a cap."""
    if failures <= 1:
        return 0.0
    return min(cap, base * 2 ** (failures - 2))


# ---------------------------------------------------------------- text

_MENTION_RE = re.compile(r"<@[!&]?\d+>|<#\d+>|@(everyone|here)", re.I)


def clean_text(text: Optional[str], limit: int) -> str:
    """AI text made safe to post: one line, no pings or mentions, capped."""
    text = _MENTION_RE.sub("", str(text or ""))
    text = _WS_RE.sub(" ", text).strip().strip('"').strip()
    if len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:-") + "…"
    return text


def trim_title(title: str, limit: int = TITLE_LIMIT) -> str:
    """A forum post title within Discord's 100 characters, cut at a word with an ellipsis when it's too long."""
    title = _WS_RE.sub(" ", (title or "").strip()) or "News"
    if len(title) <= limit:
        return title
    cut = title[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(",;:-–— ") + "…"


def also_covered_line(others: List[Tuple[str, str]]) -> str:
    """'Also covered by: [Sky](<url>) · [Guardian](<url>)'. The <> stops Discord embedding those links, so only the
    main link shows a preview."""
    if not others:
        return ""
    links = [f"[{name}](<{url.replace('>', '%3E').replace(')', '%29')}>)" for name, url in others]
    return "-# Also covered by: " + " · ".join(links)


def build_post_body(link: str, why: str = "", source: str = "BBC News",
                    also: Optional[List[Tuple[str, str]]] = None) -> str:
    """A post is the link, a brief neutral description, the other outlets covering it, and the footer naming the
    outlet linked. No discussion question (at Oggers' ask)."""
    parts = [link]
    if why:
        parts.append(why)
    line = also_covered_line(also or [])
    if line:
        parts.append(line)
    parts.append(FOOTER.format(source=source))
    return "\n\n".join(parts)


def build_update_body(headline: str, link: str, why: str = "", source: str = "") -> str:
    first = f"**Update:** {clean_text(headline, 200)}"
    if source:
        first += f" ({source})"
    lines = [first, link]
    if why:
        lines.append(f"-# {why}")
    return "\n".join(lines)


# ---------------------------------------------------------------- the neutrality filter

# Participle clauses that are commentary whatever follows them (", highlighting ...", ", which underscores ...").
_ALWAYS_COMMENTARY = (r"highlight(?:s|ing)|underscor(?:es|ing)|underlin(?:es|ing)|signal(?:s|l?ing)|showcas(?:es|ing)|"
                      r"illustrat(?:es|ing)|demonstrat(?:es|ing)|reflect(?:s|ing)|indicat(?:es|ing)|"
                      r"emphasi[sz](?:es|ing)|point(?:s|ing) to")
# Clauses that are commentary only when they carry a loaded word (", raising security concerns" goes,
# ", raising the cap to £1,800" stays).
_MAYBE_COMMENTARY = (r"rais(?:es|ing)|spark(?:s|ing)|prompt(?:s|ing)|fuel(?:s|l?ing)|add(?:s|ing) to|amid|"
                     r"mark(?:s|ing)|caus(?:es|ing)|leav(?:es|ing)|deepen(?:s|ing)|stok(?:es|ing)|renew(?:s|ing)|"
                     r"intensify(?:ing)?|intensifies")
_CLAUSE_RE = re.compile(r",\s+(?:which\s+|this\s+|in a move that\s+|a move that\s+)?"
                        rf"(?P<verb>{_ALWAYS_COMMENTARY}|{_MAYBE_COMMENTARY})\b(?P<rest>[^.!?;]*)", re.I)
_ALWAYS_RE = re.compile(rf"^(?:{_ALWAYS_COMMENTARY})$", re.I)
# Words that make a sentence commentary. A sentence still holding one after the clauses and adjectives are dealt
# with is dropped, and the "why" with it if nothing is left.
_LOADED_RE = re.compile(
    r"\b(?:concern(?:s|ed|ing)?|tensions?|highlight(?:s|ed|ing)?|underscor\w*|landmark|controvers\w*|"
    r"end of an era|alarm(?:s|ed|ing)?|outrage\w*|backlash|uproar|furore|turmoil|unprecedented|historic|"
    r"dramatic(?:ally)?|shock(?:ing|ed)?|stark|fears? (?:of|over|that|for)|sparks? fears|raises? questions|"
    r"questions over|blow to|major blow|escalating|deepening|bombshell|explosive|seismic|watershed|"
    r"game[- ]changer|implications|dynamics)\b", re.I)
# A closing sentence that only speculates about what it might mean ("This could influence future UK-EU relations.").
_SPECULATION_RE = re.compile(r"^(?:this|that|it|these|the (?:move|decision|development|ruling|change|incident|case|"
                             r"announcement|plan|vote|result))\s+(?:could|may|might|would|will likely|is likely to|"
                             r"is set to have|has the potential)\b", re.I)
# Evaluative adjectives that can simply be dropped in front of a noun ("a landmark ruling" -> "a ruling").
_ADJECTIVE_RE = re.compile(r"\b(?:(?P<art>[Aa]n?|[Tt]he)\s+)?(?:landmark|controversial|historic|dramatic|shocking|"
                           r"unprecedented|bombshell|explosive|seismic|sweeping|stark)\s+(?=(?P<next>[A-Za-z0-9£$€]))")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'‘“])")


def _drop_clause(match) -> str:
    verb, rest = match.group("verb"), match.group("rest") or ""
    if _ALWAYS_RE.match(verb) or _LOADED_RE.search(f"{verb}{rest}") or re.search(r"\bfears?\b|\bquestions\b",
                                                                                  rest, re.I):
        return ""
    return match.group(0)


def _drop_adjective(match) -> str:
    art = match.group("art")
    if not art:
        return ""
    if art.lower() == "the":
        return art + " "
    vowel = match.group("next").lower() in "aeiou8"
    article = ("an" if vowel else "a")
    return (article.capitalize() if art[0].isupper() else article) + " "


def strip_commentary(text: Optional[str]) -> str:
    """Make the AI's "why it matters" neutral or drop it: trailing editorial clauses (", highlighting ...",
    ", raising security concerns", ", which indicates ongoing tensions") are cut, evaluative adjectives in front of a
    noun ("a landmark ruling") are dropped, and any sentence still built on a loaded word (concerns, tensions,
    highlights, landmark, controversial, end of an era and the like) or only speculating ("This could influence ...")
    is removed. Returns "" when nothing clean is left,
    so the post goes out without a "why" rather than with loaded wording."""
    text = _WS_RE.sub(" ", str(text or "")).strip()
    if not text:
        return ""
    kept = []
    for sentence in _SENTENCE_RE.split(text):
        sentence = _CLAUSE_RE.sub(_drop_clause, sentence)
        sentence = _ADJECTIVE_RE.sub(_drop_adjective, sentence)
        sentence = _WS_RE.sub(" ", sentence).strip(" ,;:-")
        if not sentence or _LOADED_RE.search(sentence) or _SPECULATION_RE.match(sentence):
            continue
        if not sentence.endswith((".", "?", "!", "…")):
            sentence += "."
        kept.append(sentence[0].upper() + sentence[1:])
    return " ".join(kept)


# ---------------------------------------------------------------- the AI and the decision

# What each forum tag means, shared by the judge prompt and the retagging prompt (config.NEWSFEED_FORUM_TAGS is the set).
TAG_GUIDE = """Use the most specific tags that fit; a place tag (US, Europe, Middle East or World) goes with a topic \
tag when one applies:
  UK Politics: Westminster, the government, ministers, parties and legislation, but not a policy area that has its \
own tag unless the politics itself is central.
  UK & EU: the UK's relationship with the EU: Brexit, the reset deal, trade with the EU, youth mobility, EU rules.
  Nations & Regions: Scotland, Wales, Northern Ireland, the regions of England, and stories about one UK town or city.
  Business & Economy: companies, markets, jobs, industry, growth, taxes and the public finances.
  Cost of Living: household money: energy and other bills, prices and inflation, rent and mortgages, pay and benefits.
  Crime & Courts: crime, police, trials, inquiries, sentencing and prisons.
  Immigration: immigration, asylum, small boats, visas, migrants and deportations, in the UK or abroad.
  Health: the NHS, public health, medicine and social care.
  Education: schools, exams, universities, pupils and students.
  Environment: climate, extreme weather, nature, pollution and the energy transition.
  Tech & Science: technology, tech companies, AI, the internet, cyber attacks, space, science and research.
  Conflict & Defence: wars, attacks by states or armed groups, terrorism, spying, the military and defence policy.
  US: news from or about the United States: its politics, government, courts and events there.
  Europe: news from European countries other than the UK (Russia and Ukraine included) and the EU's own affairs.
  Middle East: news from the Middle East, Iran and the Gulf states included.
  World: news from anywhere else abroad (Asia, Africa, Latin America, Oceania) or a truly global story. Never \
together with US, Europe or Middle East.
  Sport: sport stories only.
  AI: artificial intelligence is the main subject (AI companies, chips for AI, AI rules, AI in the NHS or schools). \
Alongside Tech & Science or Business & Economy where they also fit.
Good News and Heavy are never tags here: they come from "tone"."""
TONE_GUIDE = """"tone": "good", "heavy" or "neutral", so members can filter for positive news. "good": clearly \
positive or uplifting (a rescue, a cure or medical breakthrough, a recovery, peace or a ceasefire, an achievement, \
help arriving, good news for people's money). "heavy": deaths, killings, violence, abuse, war casualties, disasters, \
or serious crimes against people. "neutral": everything else, ordinary politics, business and court news included. \
When unsure, "neutral"."""
REGION_TAGS = ("US", "Europe", "Middle East")   # World is for everywhere else, so it never goes with one of these


JUDGE_PROMPT = """You choose and frame news stories for the news forum of a large British Discord server. Members are \
from all over the UK, mostly young adults, and most interested in UK politics, the economy and major world events. \
Each story the forum takes gets one post where members discuss it, so only stories people will want to talk about \
should get one.

Judge the one story you are given and reply as JSON. "covered_by" lists the outlets running it.

- "importance" (1-10): how much this server would want a discussion post on it today.
  9-10: a major national or world event (a general election result, a prime minister resigning, a budget, a major \
attack or disaster, a war starting).
  7-8: significant UK politics, policy or economy news, or a major world story many people will be discussing.
  4-6: an ordinary news story.
  1-3: trivia, lifestyle, celebrity gossip, human interest, consumer advice, a minor local incident, a sport \
result, an explainer, analysis or opinion piece, a quiz, or a video or audio item.
  What the national UK outlets are leading on counts: "covered_by" and "signals" show how many of them carry it, \
whether it is on a front page and whether there is a live page. A news report that three or more of them carry, or \
that has a BBC live page, is what the country is talking about: give it at least 7 unless it is sport, foreign \
trivia, or an explainer, analysis, opinion piece or round-up. Crime, court and royal news that the national outlets \
lead on (a break-in at a royal home, a well-known figure charged, a major UK incident) is national news, not \
celebrity or local news.
  Judge the article, not just its subject: an explainer, analysis, column, letters page, "five takeaways", \
"what it means for you", a newspaper review or an appeal for readers' views is 1-3 even when the story behind it is major (headlines like "What is ...?", "Will ...?", "How ...?" or "Name: ..." are usually these).
- "newsworthy": true only if it is a real development worth discussing now. A "what we know" round-up counts only \
when the event itself is major.
- "tags": one to three names from "allowed_tags", the most relevant first. The first is the story's primary tag; \
add others only when they clearly apply too. """ + TAG_GUIDE + """
- """ + TONE_GUIDE + """
- "crime_case": true when the story is about one crime or criminal case: a killing, assault, abuse, robbery or drugs \
case, or an arrest, charge, trial, sentence, appeal or police investigation over one, however famous the people. false \
for crime and justice policy, prisons, police conduct as an institution, statistics, cyber attacks, spying, terrorism, \
a mass-casualty attack, and cases where the accused or the target is a politician, a government or a major company.
- "same_story_post": if one of "open_posts" is about the same running story (the same event, crisis, conflict, case or \
specific ongoing issue, where this article is a new development, a reaction or a follow-up), give that post's "id"; \
otherwise null. When several are, give the first one listed. \
Two different stories on the same broad subject (two separate stories about one party, say) are NOT the same story.
- "same_coverage": the "id" of every item in "maybe_same_coverage" that reports the same news event as this story \
(another outlet's article on the same thing); [] if none. Same subject but a different event does NOT count.
- "why": one or two short sentences (at most 220 characters) on why it matters, for someone who has not read it.
- "reason": a few words on your call.

"why" must be strictly neutral and factual, to the standard of BBC impartiality: no opinions, no \
loaded or emotive words, no jokes, no persona, and no taking sides on parties, politicians, countries or groups. \
Nothing that promotes non-British nationalism or disparages Britain or the British. No @mentions, no emojis, no \
hashtags. Say plainly what happened and what it directly affects or decides. Never use commentary words or \
phrases such as "highlights", "underscores", "tensions", "concerns", "raising concerns", "landmark", "historic", \
"end of an era", "controversial" or "indicates", and never end on a clause or sentence interpreting what it means or \
speculating about what it could lead to ("This could ...").

Never take a story about Israel, Palestine, Gaza, the West Bank, Hamas or the Israeli-Palestinian conflict, or one \
mainly about Israel's wars with its neighbours: give it "newsworthy": false and "importance": 1.

Reply with JSON only: {"importance": int, "newsworthy": bool, "tags": [str], "tone": str, "crime_case": bool, \
"same_story_post": str or null, \
"same_coverage": [str], "why": str, "reason": str}"""


GROUP_PROMPT = """You keep a news forum tidy. Each running story has ONE post, and everything that happens in it goes \
in that post, so members have a single conversation instead of ten. You are given a news story and the forum's open \
posts. Decide whether the story belongs in one of them.

It belongs in a post when both are part of the same running story: the same crisis, war, military operation, \
diplomatic row, disaster, attack, investigation, trial, scandal, strike, bill, budget, election or leadership contest. \
Include new developments, what governments or parties say or do about it, calls for action, protests, sanctions, \
market or travel effects caused by it, and its aftermath. The headlines often share no words at all: go by what is \
happening, not by the wording. Imagine a member following that story: if they would expect this article in that \
post, it belongs there.

It does NOT belong just because both share a country, a politician, a party, a type of event or a broad subject. Two \
separate crimes, two separate court cases, two policies from one government, or two unrelated things one president did \
are different stories. Go by the main subject of the headline: something the summary only mentions in passing never \
counts, and a rolling round-up of the day's politics or news is its own story.

Reply with JSON only: {"story": a few words naming the running story this article is part of, \
"part_of_post": the "id" of the post it belongs in (the first one listed if several fit) or null, \
"reason": a few words}"""


NAME_PROMPT = """A news forum post started as one article and has become the home of a whole running story. Name it for \
the story, not for any one development in it, so it still fits next week. You are given its headlines, oldest first.

At most 60 characters, plain and strictly neutral, to BBC impartiality: name the countries, people or bodies and what is \
going on, like "US military action against Cuba" or "Junior doctors' strikes in England". Sentence case. No opinions, no \
loaded words, no questions, no quotes, no emojis, no full stop, and not the word "megathread".

Reply with JSON only: {"name": str}"""


async def name_running_story(headlines: List[str], complete: Optional[Callable] = None) -> Optional[str]:
    """A short, general name for a running story, or None when the AI has nothing usable."""
    payload = json.dumps({"headlines": headlines[-12:]}, ensure_ascii=False)
    try:
        if complete is None:
            raw, p_tok, c_tok = await asyncio.to_thread(_openai_complete, NAME_PROMPT, payload)
            _record_usage(p_tok, c_tok)
        else:
            result = complete(NAME_PROMPT, payload)
            if asyncio.iscoroutine(result):
                result = await result
            raw = result[0] if isinstance(result, tuple) else result
    except Exception as e:
        logger.warning("[NEWSFEED] could not name a running story: %s", e)
        return None
    name = clean_text((raw if isinstance(raw, dict) else {}).get("name"), 200).strip(" .\"'")
    return name if 8 <= len(name) <= 80 else None


def group_payload(entry: Dict[str, Any], threads: List[Dict[str, Any]]) -> str:
    # A live round-up's summary lists everything on the page, so it goes by its headline alone.
    title = entry.get("title", "")
    live = is_live_url(entry.get("link") or entry.get("url") or "") or bool(re.search(r"\blive\b", title, re.I))
    return json.dumps({
        "story": {"headline": title, "summary": "" if live else (entry.get("summary") or "")[:400]},
        "open_posts": [{"id": str(t["id"]), "title": t.get("title", ""), "summary": (t.get("summary") or "")[:200]}
                       for t in threads],
    }, ensure_ascii=False)


def grouping_order(threads: Iterable[Dict[str, Any]], limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """The open posts to check a story against, the busiest first (a running story's home is where people are talking),
    then the oldest."""
    limit = config.NEWSFEED_GROUP_MAX_POSTS if limit is None else limit
    return sorted(threads, key=lambda t: (-int(t.get("messages") or 0), t.get("created") or 0))[:limit]


async def find_running_story(entry: Dict[str, Any], threads: List[Dict[str, Any]],
                             complete: Optional[Callable] = None) -> Tuple[Optional[str], str]:
    """(the open post this story belongs in or None, what the AI said). Raises when the AI can't be asked, so the caller
    can wait for the next poll rather than open a duplicate."""
    if not threads:
        return None, ""
    payload = group_payload(entry, threads)
    if complete is None:
        raw, p_tok, c_tok = await asyncio.to_thread(_openai_complete, GROUP_PROMPT, payload)
        _record_usage(p_tok, c_tok)
    else:
        result = complete(GROUP_PROMPT, payload)
        if asyncio.iscoroutine(result):
            result = await result
        raw = result[0] if isinstance(result, tuple) else result
    raw = raw if isinstance(raw, dict) else {}
    found = str(raw.get("part_of_post") or "").strip()
    note = clean_text(f"{raw.get('story') or ''}: {raw.get('reason') or ''}", 160)
    return (found if found in {str(t["id"]) for t in threads} else None), note


def judge_payload(entry: Dict[str, Any], signal: int, reasons: List[str], threads: List[Dict[str, Any]],
                  tag_names: List[str], maybes: Optional[List[Dict[str, Any]]] = None) -> str:
    url = entry.get("link") or entry.get("url", "")
    covered = entry.get("covered_by") or [outlet_label(entry.get("outlet") or outlet_of(url) or "bbc")]
    return json.dumps({
        "headline": entry.get("title", ""),
        "summary": entry.get("summary", ""),
        "url": url,
        "covered_by": covered,
        "live_page": is_live_url(url),
        "signals": {"score": signal, "reasons": reasons},
        "open_posts": [{"id": str(t["id"]), "title": t.get("title", ""), "summary": (t.get("summary") or "")[:300]}
                       for t in threads],
        "maybe_same_coverage": [{"id": str(m["id"]), "outlet": m.get("outlet", ""), "headline": m.get("title", ""),
                                 "summary": (m.get("summary") or "")[:300]} for m in (maybes or [])],
        "allowed_tags": tag_names,
    }, ensure_ascii=False)


def verdict_tag_names(raw: Dict[str, Any], tag_names: List[str]) -> List[str]:
    """The AI's tags matched to the forum's names (any case), unknown ones and Megathread dropped (that one is only
    ever set for live pages), deduped and capped at MAX_AI_TAGS. Reads "tags" (a list, or a single string) and falls
    back to an old single "tag"."""
    lookup = {t.lower(): t for t in tag_names if t != MEGATHREAD_TAG and t not in TONE_TAGS.values()}
    given = raw.get("tags")
    if isinstance(given, str):
        given = [given]
    if not isinstance(given, list) or not given:
        given = [raw.get("tag")]
    tags = []
    for name in given:
        tag = lookup.get(str(name or "").strip().lower())
        if tag and tag not in tags:
            tags.append(tag)
    if any(t in REGION_TAGS for t in tags):
        tags = [t for t in tags if t != "World"]
    return tags[:MAX_AI_TAGS]


RETAG_PROMPT = """You tag posts in the news forum of a large British Discord server. You are given a post's title and \
its opening message (usually a news link and a short description). Pick its tags.

Reply with JSON only: {"tags": [str], "tone": str}. "tags": one to three names from "allowed_tags", the most \
relevant first. """ + TAG_GUIDE + "\n" + TONE_GUIDE


def retag_payload(title: str, text: str, tag_names: Iterable[str]) -> str:
    return json.dumps({"title": title or "", "opening_message": (text or "")[:1200],
                       "allowed_tags": [t for t in tag_names if t != MEGATHREAD_TAG]}, ensure_ascii=False)


def retag_post(title: str, text: str, tag_names: List[str], current: Iterable[str] = (),
               complete: Optional[Callable] = None) -> Optional[List[str]]:
    """New tags for an existing post: the AI's topic picks from the forum's tags (World dropped beside a region, at
    most MAX_AI_TAGS), its tone tag, and Megathread if the post had it. None when the AI gave nothing usable: leave the
    post alone.
    `complete(system, payload) -> (json, prompt_tokens, completion_tokens)`; by default the newsfeed model."""
    payload = retag_payload(title, text, tag_names)
    try:
        if complete is None:
            raw, p_tok, c_tok = _openai_complete(RETAG_PROMPT, payload)
            _record_usage(p_tok, c_tok)
        else:
            result = complete(RETAG_PROMPT, payload)
            raw = result[0] if isinstance(result, tuple) else result
    except Exception as e:
        logger.warning("[NEWSFEED] retag failed for %r: %s", (title or "")[:80], e)
        return None
    raw = raw if isinstance(raw, dict) else {}
    tags = verdict_tag_names(raw, tag_names)
    if not tags:
        return None
    return with_extra_tags(tags, tone_of(raw), MEGATHREAD_TAG in set(current), tag_names)


def tone_of(raw: Dict[str, Any]) -> str:
    """The AI's "tone" as "good", "heavy" or "neutral" (anything else is neutral)."""
    tone = str(raw.get("tone") or "").strip().lower()
    return tone if tone in TONE_TAGS else "neutral"


def with_extra_tags(topic: List[str], tone: str, megathread: bool, tag_names: Iterable[str]) -> List[str]:
    """A post's full tag list: its topic tags, then its tone tag (Good News or Heavy) and Megathread when the forum
    has them, within Discord's 5."""
    names = set(tag_names)
    extra = [TONE_TAGS[tone]] if tone in TONE_TAGS and TONE_TAGS[tone] in names else []
    if megathread and MEGATHREAD_TAG in names:
        extra.append(MEGATHREAD_TAG)
    topic = [t for t in topic if t not in TONE_TAGS.values() and t != MEGATHREAD_TAG]
    return topic[:MAX_POST_TAGS - len(extra)] + extra


def forum_tag_payload(current: List[Dict[str, Any]], spec=None) -> List[Dict[str, Any]]:
    """The forum's new available_tags for a PATCH, from config.NEWSFEED_FORUM_TAGS: a tag whose name (or "was" name) is
    already in the forum keeps its id, so the posts that have it keep it; new ones have no id; anything else goes.
    `current` is the forum's available_tags as the API gives them."""
    spec = config.NEWSFEED_FORUM_TAGS if spec is None else spec
    if len(spec) > 20:
        raise ValueError("Discord allows at most 20 tags per forum")
    by_name = {t["name"]: t for t in current}
    out = []
    for name, emoji, was in spec:
        old = by_name.get(name) or (by_name.get(was) if was else None)
        tag = {"name": name, "emoji_name": emoji, "moderated": bool(old.get("moderated")) if old else False}
        if old:
            tag["id"] = old["id"]
        out.append(tag)
    return out


def post_tags(verdict: Dict[str, Any]) -> List[str]:
    """A verdict's tags, primary first: its "tags", or a stored older verdict's single "tag"."""
    tags = [t for t in (verdict.get("tags") or []) if t]
    if not tags and verdict.get("tag"):
        tags = [verdict["tag"]]
    return tags


def is_crime_case(said: Any, tags: List[str]) -> bool:
    """The AI's crime_case answer. Without one, a story tagged Crime & Courts and no other subject (places aside)."""
    if isinstance(said, bool):
        return said
    if isinstance(said, str) and said.strip().lower() in ("true", "false", "yes", "no"):
        return said.strip().lower() in ("true", "yes")
    return "Crime & Courts" in tags and set(tags) <= {"Crime & Courts", "Nations & Regions", "Local", "World", *REGION_TAGS}


def normalise_verdict(raw: Any, tag_names: List[str], thread_ids: Iterable[str],
                      maybe_ids: Iterable[str] = ()) -> Dict[str, Any]:
    """The AI's answer, checked: importance clamped 1-10, one to four tags from the forum's list (deduped, in the
    AI's order; an old single "tag" answer still works), a match only to a post (or a
    near-match story) it was shown, and the text made neutral. Anything unusable comes back as an error verdict that
    never posts."""
    if not isinstance(raw, dict):
        return {"error": "bad reply", "importance": 0, "newsworthy": False}
    try:
        importance = int(round(float(raw.get("importance", 0))))
    except (TypeError, ValueError):
        importance = 0
    importance = max(0, min(10, importance))
    tags = verdict_tag_names(raw, tag_names)
    match = raw.get("same_story_post")
    match = str(match).strip() if match not in (None, "", "null", False) else None
    if match is not None and match not in {str(t) for t in thread_ids}:
        match = None
    allowed = {str(m) for m in maybe_ids}
    same = raw.get("same_coverage")
    same = [str(s).strip() for s in same] if isinstance(same, list) else []
    same = [s for i, s in enumerate(same) if s in allowed and s not in same[:i]]
    newsworthy = raw.get("newsworthy")
    if isinstance(newsworthy, str):
        newsworthy = newsworthy.strip().lower() in ("true", "yes", "1")
    return {
        "importance": importance,
        "newsworthy": bool(newsworthy),
        "tag": tags[0] if tags else None,   # the primary tag (kept for older readers of the state)
        "tags": tags,
        "tone": tone_of(raw),
        "crime_case": is_crime_case(raw.get("crime_case"), tags),
        "same_story_thread": match,
        "same_coverage": same,
        "why": clean_text(strip_commentary(clean_text(raw.get("why"), 400)), 240),
        "reason": clean_text(raw.get("reason"), 120),
    }


def _openai_complete(system: str, payload: str) -> Tuple[Dict[str, Any], int, int]:
    """The chat responder's JSON-mode OpenAI call, with its retries and its key."""
    from lib.features.chat_responder import _chat_completion_json
    api_key = os.getenv("OPENAI_TOKEN")
    if not api_key:
        raise RuntimeError("OPENAI_TOKEN is not set")
    return _chat_completion_json(system, payload, api_key, model=config.NEWSFEED_MODEL, max_tokens=400,
                                 temperature=0.2, timeout=40, what="Newsfeed judgement")


def _record_usage(prompt_tokens: int, completion_tokens: int) -> None:
    try:
        from lib.features.chat_responder import live_chat_manager
        live_chat_manager.record_usage(config.NEWSFEED_MODEL, prompt_tokens, completion_tokens)
    except Exception:
        logger.debug("[NEWSFEED] could not record AI usage", exc_info=True)


async def judge_story(entry: Dict[str, Any], signal: int, reasons: List[str], threads: List[Dict[str, Any]],
                      tag_names: List[str], complete: Optional[Callable] = None,
                      maybes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Ask the AI about one story. `complete(system, payload) -> (json, prompt_tokens, completion_tokens)` can be
    swapped out (tests); by default it is the chat responder's OpenAI client."""
    payload = judge_payload(entry, signal, reasons, threads, tag_names, maybes)
    try:
        if complete is None:
            raw, p_tok, c_tok = await asyncio.to_thread(_openai_complete, JUDGE_PROMPT, payload)
            _record_usage(p_tok, c_tok)
        else:
            result = complete(JUDGE_PROMPT, payload)
            if asyncio.iscoroutine(result):
                result = await result
            raw = result[0] if isinstance(result, tuple) else result
    except Exception as e:
        logger.warning("[NEWSFEED] judgement failed for %s: %s", entry.get("url"), e)
        return {"error": str(e)[:200], "importance": 0, "newsworthy": False}
    return normalise_verdict(raw, tag_names, [t["id"] for t in threads], [m["id"] for m in (maybes or [])])


class Thresholds:
    """The tunable numbers, read from config each poll so a config change and restart is all tuning takes."""

    def __init__(self, **overrides):
        self.min_signal = overrides.get("min_signal", config.NEWSFEED_MIN_SIGNAL)
        self.update_min_signal = overrides.get("update_min_signal", config.NEWSFEED_UPDATE_MIN_SIGNAL)
        self.min_importance = overrides.get("min_importance", config.NEWSFEED_MIN_IMPORTANCE)
        self.update_min_importance = overrides.get("update_min_importance", config.NEWSFEED_UPDATE_MIN_IMPORTANCE)
        self.sport_min_importance = overrides.get("sport_min_importance", config.NEWSFEED_SPORT_MIN_IMPORTANCE)
        self.max_judgements = overrides.get("max_judgements", config.NEWSFEED_MAX_JUDGEMENTS)
        self.breaking_min_signal = overrides.get("breaking_min_signal", config.NEWSFEED_BREAKING_MIN_SIGNAL)
        self.breaking_min_importance = overrides.get("breaking_min_importance",
                                                     config.NEWSFEED_BREAKING_MIN_IMPORTANCE)


def decide(signal: int, verdict: Dict[str, Any], th: Thresholds, sport: bool = False, breaking: bool = False
           ) -> Tuple[str, str]:
    """('new' | 'update' | 'skip', why) for a judged story. Caps and gaps are checked by the caller. A breaking story
    (the fast lane) may open a post on the lower breaking signal bar when the AI rates it breaking_min_importance+."""
    if not verdict or verdict.get("error"):
        return "skip", "no usable judgement"
    importance = int(verdict.get("importance") or 0)
    if verdict.get("same_story_thread"):
        if signal >= th.update_min_signal and importance >= th.update_min_importance:
            return "update", f"same story, importance {importance}"
        return "skip", f"same story but too minor for an update ({importance})"
    fast_lane = breaking and th.breaking_min_signal <= signal < th.min_signal
    if signal < th.min_signal and not fast_lane:
        return "skip", f"signal {signal} under {th.min_signal}"
    if not verdict.get("newsworthy"):
        return "skip", "not newsworthy: " + (verdict.get("reason") or "")
    if config.NEWSFEED_SKIP_CRIME_CASES and is_crime_case(verdict.get("crime_case"), post_tags(verdict)):
        return "skip", "a crime case"
    primary = (post_tags(verdict) or [None])[0]   # the sport bar applies when Sport is the primary tag
    needed = th.sport_min_importance if (sport or primary == SPORT_TAG) else th.min_importance
    if fast_lane:
        needed = max(needed, th.breaking_min_importance)
    if importance < needed:
        return "skip", f"importance {importance} under {needed}" + (" (breaking)" if fast_lane else "")
    return "new", f"importance {importance}" + (" (breaking)" if breaking else "")


def needs_judgement(entry: Dict[str, Any], signal: int, shown_threads: List[Dict[str, Any]], th: Thresholds,
                    shown_maybes: Iterable[str] = ()) -> bool:
    """Ask the AI (again)? Yes when never judged, when an open post or a near-match story it hasn't been compared with
    now looks close, or when a borderline story's signal has climbed by 2 or more since, up to max_judgements calls.
    `entry` is the story's record (its cluster)."""
    verdict = entry.get("verdict")
    if not verdict:
        return True
    count = int(entry.get("judgements", 1))
    if count >= th.max_judgements:
        return False
    seen = set(entry.get("judged_threads") or [])
    if any(str(t["id"]) not in seen for t in shown_threads):
        return True
    if any(str(m) not in set(entry.get("judged_maybe") or []) for m in shown_maybes):
        return True
    if verdict.get("error"):
        return signal >= entry.get("judged_signal", 0) + 1
    borderline = int(verdict.get("importance") or 0) >= th.min_importance - 2
    return borderline and signal >= entry.get("judged_signal", 0) + 2


def thread_gap_ok(thread: Dict[str, Any], now: float, gap_minutes: Optional[float] = None) -> bool:
    gap_minutes = config.NEWSFEED_UPDATE_MIN_GAP_MINUTES if gap_minutes is None else gap_minutes
    last = thread.get("last_update") or thread.get("created") or 0
    return now - last >= gap_minutes * 60


# ---------------------------------------------------------------- engagement

def load_engagement() -> Dict[str, Any]:
    try:
        return load_json_file(config.NEWSFEED_ENGAGEMENT_FILE) or {}
    except Exception:
        logger.exception("[NEWSFEED] could not read %s", config.NEWSFEED_ENGAGEMENT_FILE)
        return {}


def due_snapshots(engagement: Dict[str, Any], now: float) -> List[Tuple[str, str]]:
    """(thread_id, 'h24' | 'h72') pairs whose snapshot time has come and that haven't been taken."""
    due = []
    for tid, rec in engagement.items():
        for label, hours in (("h24", 24), ("h72", 72)):
            if label not in rec and now >= rec.get("created", now) + hours * 3600:
                due.append((tid, label))
    return due


# ---------------------------------------------------------------- Discord side

async def _log(client, text: str) -> None:
    logger.info("[NEWSFEED] %s", text)
    try:
        import discord
        channel = client.get_channel(config.NEWSFEED_LOG_CHANNEL_ID) if client else None
        if channel:
            await channel.send(f"📰 newsfeed: {text}"[:1900], allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        logger.debug("[NEWSFEED] log channel send failed", exc_info=True)


async def _read_body(resp, limit: int) -> bytes:
    """The whole response body up to limit+1 bytes. StreamReader.read(n) returns whatever has arrived, which for a big
    feed (the Guardian's UK front is ~500KB) is only the first chunk, so read until the end."""
    chunks, size = [], 0
    while size <= limit:
        chunk = await resp.content.read(min(65536, limit + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


async def fetch_feeds(state: Dict[str, Any], now: float, feeds: Optional[Dict[str, Tuple[str, str, str]]] = None
                      ) -> Dict[str, List[Dict[str, Any]]]:
    """Fetch every feed not in backoff, concurrently, each with its own timeout. A dead feed is skipped, logged and
    left alone for longer each time; it never raises."""
    import aiohttp
    feeds = feeds or config.NEWSFEED_FEEDS
    health = state.setdefault("feed_health", {})
    for name in list(health):
        if name not in feeds:
            del health[name]
    base = config.NEWSFEED_POLL_MINUTES * 60
    due = {n: f for n, f in feeds.items() if float(health.get(n, {}).get("until", 0)) <= now}
    results: Dict[str, List[Dict[str, Any]]] = {}

    async def one(session, name, url):
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                data = await _read_body(resp, MAX_FEED_BYTES)
            items = parse_feed(data)
            if not items:
                raise RuntimeError("no items parsed")
            results[name] = items
            health[name] = {"failures": 0, "until": 0, "ok": now}
        except Exception as e:
            rec = health.setdefault(name, {})
            rec["failures"] = int(rec.get("failures", 0)) + 1
            rec["until"] = now + backoff_seconds(rec["failures"], base)
            rec["error"] = str(e)[:120] or type(e).__name__
            logger.warning("[NEWSFEED] feed %s failed (%d in a row): %s", name, rec["failures"], rec["error"])

    timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as session:
        await asyncio.gather(*(one(session, n, f[0]) for n, f in due.items()))
    return results


def _thread_active(thread) -> float:
    """When the post was last talked in (its last message, or its creation)."""
    last = getattr(thread, "last_message_id", None)
    created = _thread_created(thread)
    if not last:
        return created
    return max(created, ((int(last) >> 22) + 1420070400000) / 1000)


def _thread_created(thread) -> float:
    created = getattr(thread, "created_at", None)
    if created is None:
        import discord
        created = discord.utils.snowflake_time(thread.id)
    return created.timestamp()


async def _get_thread(client, thread_id):
    import discord
    thread = client.get_channel(int(thread_id))
    if thread is None:
        try:
            thread = await client.fetch_channel(int(thread_id))
        except (discord.NotFound, discord.Forbidden):
            return None
        except discord.HTTPException:
            return None
    return thread


_URL_RE = re.compile(r"https?://[^\s<>()\[\]]+")


def urls_in(text: str) -> set:
    """Every link in a message, normalised the same way story URLs are."""
    return {normalise_url(u.rstrip(".,!?;:'\"*_~|")) for u in _URL_RE.findall(text or "")}


def thread_linking(url, threads: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The open post (anyone's) that already links this article (or any of these articles), if one does."""
    wanted = {url} if isinstance(url, str) else set(url or ())
    wanted.discard("")
    for thread in threads:
        if wanted & set(thread.get("urls") or ()):
            return thread
    return None


async def _member_post_text(client, state: Dict[str, Any], thread, now: float) -> Dict[str, Any]:
    """A member's post's opening message (cached in the state): its text for matching and the links it carries."""
    cache = state.setdefault("member_posts", {})
    tid = str(thread.id)
    cached = cache.get(tid)
    if cached and now - cached.get("fetched", 0) < 6 * 3600:
        return cached
    text = ""
    try:
        starter = getattr(thread, "starter_message", None) or await thread.fetch_message(thread.id)
        text = starter.content or ""
        for embed in getattr(starter, "embeds", []) or []:
            text += f" {embed.url or ''} {embed.title or ''} {embed.description or ''}"
    except Exception:
        logger.debug("[NEWSFEED] could not read the opening message of %s", tid, exc_info=True)
    cached = {"summary": strip_html(_URL_RE.sub(" ", text))[:400], "urls": sorted(urls_in(text)), "fetched": now,
              "created": _thread_created(thread)}
    cache[tid] = cached
    return cached


async def build_thread_pool(client, forum, state: Dict[str, Any], now: float) -> List[Dict[str, Any]]:
    """Every open post in the forum opened, updated or talked in during the last NEWSFEED_MATCH_DAYS, whoever made it:
    members' posts (active or archived, with their opening message and links) and Vic's own (with the summary it posted).
    Locked posts are left out, since a mod locking a post means it's done. One of Vic's that was folded into another
    ("merged_into") is left out too, and its links count as the other's."""
    horizon = now - config.NEWSFEED_MATCH_DAYS * 86400
    pool: Dict[str, Dict[str, Any]] = {}
    own_ids = {str(t["id"]) for t in state["threads"]}
    forum_threads = list(getattr(forum, "threads", []) or [])
    try:
        async for thread in forum.archived_threads(limit=100):
            if _thread_active(thread) >= horizon:  # listed by archive time, not activity, so no early stop
                forum_threads.append(thread)
    except Exception:
        logger.debug("[NEWSFEED] could not list archived posts", exc_info=True)
    for thread in forum_threads:
        try:
            if thread.locked or _thread_active(thread) < horizon or str(thread.id) in own_ids:
                continue
        except Exception:
            continue
        info = await _member_post_text(client, state, thread, now)
        pool[str(thread.id)] = {"id": str(thread.id), "title": thread.name, "summary": info["summary"],
                                "urls": info["urls"], "own": False, "created": _thread_created(thread),
                                "messages": getattr(thread, "message_count", 0) or 0,
                                "last_update": state.get("member_updates", {}).get(str(thread.id))}
    state["member_posts"] = {k: v for k, v in state.get("member_posts", {}).items()
                             if k in pool or v.get("created", now) >= horizon}
    state["member_updates"] = {k: v for k, v in state.get("member_updates", {}).items() if now - v < THREAD_TTL}
    dry = is_dry_run(state)
    folded: Dict[str, List[str]] = {}
    for rec in state["threads"]:
        if rec.get("merged_into"):
            folded.setdefault(str(rec["merged_into"]), []).extend(rec.get("urls") or [rec.get("url")])
            continue
        if rec.get("dry"):
            if max(rec.get("created", 0), rec.get("last_update") or 0) < horizon:
                continue
            if dry:  # a dry run's pretend posts still catch their own follow-ups, so it doesn't "post" them twice
                pool[str(rec["id"])] = {"id": str(rec["id"]), "title": rec.get("title", ""), "own": True,
                                        "summary": rec.get("summary", ""), "created": rec.get("created", now),
                                        "last_update": rec.get("last_update"), "urls": rec.get("urls") or [rec.get("url")]}
            continue
        thread = await _get_thread(client, rec["id"])
        if thread is None or getattr(thread, "locked", False):
            pool.pop(str(rec["id"]), None)
            continue
        rec["active"] = _thread_active(thread)
        if max(rec.get("created", 0), rec.get("last_update") or 0, rec["active"]) < horizon:
            continue
        pool[str(rec["id"])] = {"id": str(rec["id"]), "title": rec.get("title", ""), "summary": rec.get("summary", ""),
                                "own": True, "created": rec.get("created", now),
                                "messages": getattr(thread, "message_count", 0) or 0,
                                "last_update": rec.get("last_update"), "urls": rec.get("urls") or [rec.get("url")]}
    for tid, urls in folded.items():
        if tid in pool:
            pool[tid]["urls"] = list(pool[tid].get("urls") or []) + urls
    return list(pool.values())


def _forum_tags(forum, names: List[str]):
    """The forum's tag objects for `names`, in order and deduped. Megathread is always kept and the rest trimmed so a
    post stays within Discord's limit; a fallback tag goes in when none of the names is usable, as the forum needs one."""
    by_name = {t.name.lower(): t for t in getattr(forum, "available_tags", [])}
    tags = []
    for name in names:
        tag = by_name.get((name or "").lower())
        if tag and tag not in tags:
            tags.append(tag)
    if not any(t.name != MEGATHREAD_TAG for t in tags):
        # The forum requires a tag; never fail a post over a tag the AI got wrong.
        fallback = next((t for t in getattr(forum, "available_tags", []) if t.name != MEGATHREAD_TAG), None)
        if fallback:
            tags.insert(0, fallback)
    mega = [t for t in tags if t.name == MEGATHREAD_TAG]
    rest = [t for t in tags if t.name != MEGATHREAD_TAG]
    return rest[:MAX_POST_TAGS - len(mega)] + mega


def story_view(state: Dict[str, Any], cid: str) -> Optional[Dict[str, Any]]:
    """Everything about one story needed to judge and post it: its articles, the main one, the other outlets."""
    entries = cluster_entries(state, cid)
    main = main_entry(entries)
    if main is None:
        return None
    entries.sort(key=lambda e: outlet_rank(e["outlet"]))
    return {
        "cid": cid, "entries": entries, "main": main, "url": main["url"], "link": main.get("link") or main["url"],
        "title": main.get("title", ""), "summary": main.get("summary", ""), "guid": main.get("guid", ""),
        "outlet": main["outlet"], "image": main.get("image", ""), "also": also_covered(entries, main),
        "covered_by": [outlet_label(e["outlet"]) for e in entries],
    }


MAX_PICTURE_BYTES = 8 * 1024 * 1024


def picture_url(url: str) -> str:
    """Sky's feed pictures are 1920x1080; its CDN serves the same picture at 768x432, plenty for a forum thumbnail."""
    return url.replace("/1920x1080/", "/768x432/") if "365dm.com/" in url else url


async def _fetch_picture(url: str):
    """The story's picture as a discord.File to attach to the post, or None if it can't be had. Only for outlets whose
    links Discord can't preview (Sky), so the forum still shows a thumbnail. Never stops the post going out."""
    import aiohttp
    import discord
    import io
    try:
        timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT)
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as session:
            async with session.get(picture_url(url)) as resp:
                kind = resp.headers.get("Content-Type", "")
                if resp.status != 200 or not kind.startswith("image/"):
                    return None
                data = await _read_body(resp, MAX_PICTURE_BYTES)
        if not data or len(data) > MAX_PICTURE_BYTES:
            return None
        ext = {"image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(kind.split(";")[0].strip(), "jpg")
        return discord.File(io.BytesIO(data), filename=f"story.{ext}")
    except Exception:
        logger.warning("[NEWSFEED] could not fetch the story picture %s", url, exc_info=True)
        return None


async def _jev_tags_or(fallback: List[str], forum, view: Dict[str, Any]) -> Tuple[List[str], str, Optional[str]]:
    """Jev's tags for the post, or the OpenAI ones when Jev has no verdict; a note for the log line; and Jev's tone
    ("good", "heavy", "neutral", or None to keep the AI's)."""
    from lib.features.news_tags_jev import jev_tags, jev_tone
    names = [t.name for t in getattr(forum, "available_tags", []) if t.name != MEGATHREAD_TAG]
    try:
        tags, probs = await jev_tags(view.get("title", ""), view.get("summary", ""), outlet_label(view["outlet"]), names)
    except Exception:
        logger.warning("[NEWSFEED] Jev tags failed", exc_info=True)
        tags, probs = None, None
    tone = jev_tone(probs)
    if not tags:
        return fallback, " (Jev: no verdict, AI tags)", tone
    return tags, (f" (Jev tags; AI said {', '.join(fallback) or 'none'})" if tags != fallback else " (Jev tags)"), tone


def member_post_tags(own: Iterable[str], jev: Iterable[str], tone: Optional[str],
                     forum_names: Iterable[str]) -> Optional[List[str]]:
    """The tags for a member's own post in the news forum: theirs first and all kept, then Jev's topic picks, then Good
    News when Jev's tone is good, within Discord's 5. A heavy or neutral tone never adds Good News, but a Good News the
    member chose stays. None when Jev adds nothing new: leave the post alone."""
    names = set(forum_names)
    own = [t for t in own if t]
    out = list(own)
    adds = [t for t in jev if t in names and t not in TONE_TAGS.values() and t != MEGATHREAD_TAG]
    if tone == "good" and GOOD_NEWS_TAG in names:
        adds.append(GOOD_NEWS_TAG)
    for t in adds:
        if len(out) >= MAX_POST_TAGS:
            break
        if t not in out:
            out.append(t)
    return out if len(out) > len(own) else None


MEMBER_POST_WAIT_SECONDS = 5   # for the opening message, and again once for a link preview still loading


def _member_post_jev_input(message) -> Tuple[str, str]:
    """(text for Jev, outlet) from a member post's opening message and its link preview."""
    parts = [getattr(message, "content", "") or ""]
    outlet = ""
    for e in getattr(message, "embeds", []) or []:
        parts += [getattr(e, "title", "") or "", getattr(e, "description", "") or ""]
        provider = getattr(getattr(e, "provider", None), "name", None)
        outlet = outlet or (provider or "")
    return strip_html(" ".join(p for p in parts if p)), outlet


async def tag_member_post(client, thread, author_id: Optional[int] = None) -> None:
    """Jev tags for a post a member makes in the news forum, added to the tags they chose (Oggers, 25 Nov 2026).
    Vic's own posts are tagged when they're made, so they're skipped here, as are other bots' posts. `author_id` is the
    member whose link post Vic has just reposted (news_link_posts): that one is Vic's but still needs its tags."""
    if not (config.NEWSFEED_JEV_TAGS and getattr(config, "NEWSFEED_MEMBER_JEV_TAGS", False)):
        return
    if getattr(thread, "parent_id", None) != config.NEWSFEED_FORUM_ID:
        return
    me = getattr(getattr(client, "user", None), "id", None)
    owner = getattr(thread, "owner", None)
    if author_id is None and (thread.owner_id == me or getattr(owner, "bot", False)):
        return
    try:
        from lib.features.news_tags_jev import jev_tags, jev_tone
        forum = thread.parent
        names = [t.name for t in getattr(forum, "available_tags", []) if t.name != MEGATHREAD_TAG]
        await asyncio.sleep(MEMBER_POST_WAIT_SECONDS)
        message = await thread.fetch_message(thread.id)
        if re.search(r"https?://", message.content or "") and not message.embeds:
            await asyncio.sleep(MEMBER_POST_WAIT_SECONDS)
            message = await thread.fetch_message(thread.id)
        text, outlet = _member_post_jev_input(message)
        tags, probs = await jev_tags(thread.name, text, outlet, names)
        tone = jev_tone(probs)
        own = [t.name for t in getattr(thread, "applied_tags", [])]
        new = member_post_tags(own, tags or [], tone, [t.name for t in forum.available_tags])
        if not new:
            logger.info("[NEWSFEED] member post %s: Jev added nothing (%s)", thread.id, ", ".join(tags or []) or "no verdict")
        else:
            by_name = {t.name: t for t in forum.available_tags}
            await thread.edit(applied_tags=[by_name[n] for n in new if n in by_name], reason="Jev tags for a member post")
            await _log(client, f"tagged member post \"{thread.name[:80]}\" <#{thread.id}>: "
                               f"{', '.join(own) or 'no tags'} -> {', '.join(new)}")
        # A tag the member chose that Jev scores well under the line: a person decides (never removed by itself).
        from lib.features.news_tag_disputes import disputed_tags, post_dispute
        disputes = disputed_tags(own, probs)
        if disputes:
            await post_dispute(client, thread, disputes, [t for t in (new or []) if t not in own], own, probs,
                               **({"author_id": author_id} if author_id else {}))
    except Exception:
        logger.warning("[NEWSFEED] Jev tags for member post %s failed", getattr(thread, "id", "?"), exc_info=True)


def _pin_plan(forum, state: Dict[str, Any], new_id, importance: int) -> Tuple[bool, Optional[Any]]:
    """Whether a new post may take the forum's one pin, and which of Vic's own pinned posts it has to unpin first.
    A post pinned by anyone else (a mod's pin, or one Vic doesn't know) is never touched: no pin then. Vic's own pin
    gives way when the new post rates at least as high (a live megathread counts as 10 while it's pinned)."""
    pinned = [t for t in getattr(forum, "threads", []) if getattr(t.flags, "pinned", False) and t.id != new_id]
    if not pinned:
        return True, None
    own = {str(r["id"]): r for r in state.get("threads", []) if r.get("pinned")}
    current = pinned[0]
    rec = own.get(str(current.id))
    if rec is None or len(pinned) > 1:
        return False, None
    held = 10 if rec.get("live") and not rec.get("pinned_until") else int(rec.get("importance") or 0)
    if importance < held:
        return False, None
    return True, current


async def _pin_post(client, forum, state, thread, rec, importance: int, until: Optional[float], why: str) -> None:
    """Pin a new post (Discord allows one per forum), unpinning Vic's own earlier pin first when _pin_plan allows."""
    try:
        ok, unpin = _pin_plan(forum, state, thread.id, importance)
        if not ok:
            return
        if unpin is not None:
            await unpin.edit(pinned=False, reason="News auto-poster: a bigger story takes the pin")
            for old in state.get("threads", []):
                if str(old["id"]) == str(unpin.id):
                    old["pinned"] = False
            await _log(client, f"unpinned <#{unpin.id}> for a bigger story")
        await thread.edit(pinned=True, reason=f"News auto-poster: {why}")
        rec["pinned"] = True
        if until:
            rec["pinned_until"] = until
    except Exception:
        logger.warning("[NEWSFEED] could not pin %s", thread.id, exc_info=True)


async def _become_megathread(client, state: Dict[str, Any], thread, rec: Dict[str, Any], now: float,
                             complete: Optional[Callable] = None) -> None:
    """After an update: once one of Vic's posts has had NEWSFEED_MEGATHREAD_AFTER_UPDATES of them it's a running story, so
    it gets the Megathread tag, a name for the whole story (once), and the forum's pin when nothing else has it. The pin
    lasts NEWSFEED_MEGATHREAD_PIN_HOURS from the latest update."""
    if int(rec.get("updates", 0)) < config.NEWSFEED_MEGATHREAD_AFTER_UPDATES:
        return
    forum = client.get_channel(config.NEWSFEED_FORUM_ID)
    try:
        tags = list(getattr(thread, "applied_tags", []) or [])
        mega = next((t for t in getattr(forum, "available_tags", []) if t.name == MEGATHREAD_TAG), None)
        if mega and all(t.name != MEGATHREAD_TAG for t in tags):
            await thread.edit(applied_tags=tags[:MAX_POST_TAGS - 1] + [mega], reason="News auto-poster: running story")
            await _log(client, f"<#{rec['id']}> is a running story now ({rec['updates']} updates): Megathread")
    except Exception:
        logger.warning("[NEWSFEED] could not tag %s as a megathread", rec.get("id"), exc_info=True)
    if not rec.get("named") and not rec.get("live"):
        name = await name_running_story([rec.get("title", "")] + list(rec.get("headlines") or []), complete)
        try:
            if name:
                await thread.edit(name=trim_title(name), reason="News auto-poster: running story")
                await _log(client, f"renamed <#{rec['id']}> from \"{rec.get('title')}\" to \"{name}\"")
                rec["summary"] = f"{rec.get('title', '')}. {rec.get('summary') or ''}".strip()
                rec["title"], rec["named"] = trim_title(name), True
        except Exception:
            logger.warning("[NEWSFEED] could not rename %s", rec.get("id"), exc_info=True)
    until = now + config.NEWSFEED_MEGATHREAD_PIN_HOURS * 3600
    if rec.get("pinned"):
        if rec.get("pinned_until"):
            rec["pinned_until"] = max(rec["pinned_until"], until)
    elif not any(getattr(t.flags, "pinned", False) for t in getattr(forum, "threads", [])):
        await _pin_post(client, forum, state, thread, rec, int(rec.get("importance") or 0), until, "running story")


async def _create_post(client, forum, state, view, verdict, signal, reasons, now, dry: bool,
                       breaking: bool = False) -> Optional[Dict[str, Any]]:
    live = is_megathread_url(view["link"])
    title = trim_title(view["title"])
    source = outlet_label(view["outlet"])
    body = build_post_body(view["link"], verdict.get("why", ""), source=source, also=view["also"])
    chosen = post_tags(verdict)
    jev_note, jev_tone = "", None
    if config.NEWSFEED_JEV_TAGS:
        chosen, jev_note, jev_tone = await _jev_tags_or(chosen, forum, view)
    forum_names = [t.name for t in getattr(forum, "available_tags", [])]
    tone = jev_tone or verdict.get("tone") or "neutral"  # Jev's tone when it answered: far less stingy with Good News
    tag_names = with_extra_tags(chosen, tone, live, forum_names)
    also = ", ".join(name for name, _ in view["also"])
    detail = (f"\"{title}\" <{view['link']}> via {outlet_short(view['outlet'])}{f' (also {also})' if also else ''} "
              f"(signal {signal}: {', '.join(reasons)}; AI {verdict.get('importance')}/10, "
              f"{', '.join(chosen) or 'no tag'}{jev_note}{f', {tone}' if tone != 'neutral' else ''}"
              f"{', megathread' if live else ''})")
    if dry:
        await _log(client, f"[dry run] would post {detail}")
        rec = {"id": f"dry-{int(now)}-{len(state['threads'])}", "dry": True}
    else:
        tags = _forum_tags(forum, tag_names)
        extra = {}
        if view["outlet"] in config.NEWSFEED_ATTACH_IMAGE_OUTLETS and view.get("image"):
            picture = await _fetch_picture(view["image"])
            if picture:
                extra["file"] = picture
        from lib.features.news_subscriptions import subscribe_view
        created = await forum.create_thread(name=title, content=body, applied_tags=tags, reason="News auto-poster",
                                            view=subscribe_view(), **extra)
        thread = created.thread
        rec = {"id": str(thread.id)}
        importance = int(verdict.get("importance") or 0)
        if live and config.NEWSFEED_PIN_MEGATHREADS:
            # Pinned while its live page stays on the front page (unpin_stale_pins).
            await _pin_post(client, forum, state, thread, rec, 10, None, "live megathread")
        elif breaking and importance >= config.NEWSFEED_BREAKING_PIN_MIN_IMPORTANCE:
            await _pin_post(client, forum, state, thread, rec, importance,
                            now + config.NEWSFEED_BREAKING_PIN_HOURS * 3600, "breaking story")
        pin_note = ""
        if rec.get("pinned"):
            pin_note = f", pinned for {config.NEWSFEED_BREAKING_PIN_HOURS}h" if rec.get("pinned_until") else ", pinned"
        await _log(client, f"posted <#{thread.id}> {detail}{', breaking' if breaking else ''}{pin_note}")
        engagement = load_engagement()
        engagement[rec["id"]] = {"title": title, "url": view["url"], "outlet": view["outlet"],
                                 "outlets": sorted({e["outlet"] for e in view["entries"]}), "tag": chosen[0] if chosen else verdict.get("tag"),
                                 "tags": chosen, "live": live, "created": now, "signal": signal,
                                 "importance": verdict.get("importance")}
        atomic_write_json(config.NEWSFEED_ENGAGEMENT_FILE, engagement, indent=1)
    urls = [e["url"] for e in view["entries"]]
    rec.update({"title": title, "summary": view.get("summary", ""), "url": view["url"], "urls": urls,
                "outlet": view["outlet"], "tag": chosen[0] if chosen else verdict.get("tag"), "tags": chosen, "created": now, "live": live,
                "last_update": None, "updates": 0, "importance": verdict.get("importance"), "breaking": breaking})
    state["threads"].append(rec)
    mark_story_posted(state, view["entries"], now, rec["id"], "dry" if dry else "new", view["cid"])
    bump_cap(state, "daily_dry" if dry else "daily", now)
    return {"id": rec["id"], "title": title, "summary": view.get("summary", ""), "own": True, "created": now,
            "last_update": None, "urls": list(urls)}


async def _post_update(client, state, view, verdict, target, now, dry: bool, complete: Optional[Callable] = None) -> bool:
    source = outlet_label(view["outlet"])
    body = build_update_body(view["title"], view["link"], verdict.get("why", ""), source=source)
    tid, thread = target["id"], None
    detail = f"\"{view['title']}\" <{view['link']}> via {outlet_short(view['outlet'])} (AI {verdict.get('importance')}/10)"
    if dry or str(tid).startswith("dry-"):
        await _log(client, f"[dry run] would add an update to {target.get('title')!r}: {detail}")
    else:
        thread = await _get_thread(client, tid)
        if thread is None or getattr(thread, "locked", False):
            return False
        if getattr(thread, "archived", False) and target.get("own"):
            # Only Vic's own posts are ever edited. A member's archived post is left alone: replying in an unlocked
            # thread reopens it by itself, and its title, tags and settings are never touched.
            await thread.edit(archived=False, reason="News auto-poster: update")
        import discord
        from lib.features.news_subscriptions import notify, subscribe_view
        await thread.send(body, view=subscribe_view(), allowed_mentions=discord.AllowedMentions.none())
        await notify(thread)
        whose = "" if target.get("own") else " (a member's post)"
        await _log(client, f"update in <#{tid}>{whose} {detail}")
    urls = [e["url"] for e in view["entries"]]
    for rec in state["threads"]:
        if str(rec["id"]) == str(tid):
            rec["last_update"] = now
            rec["updates"] = int(rec.get("updates", 0)) + 1
            rec.setdefault("urls", [rec.get("url")]).extend(urls)
            rec["headlines"] = (list(rec.get("headlines") or []) + [view["title"]])[-20:]
            if thread is not None:
                await _become_megathread(client, state, thread, rec, now, complete)
    if not target.get("own"):
        state.setdefault("member_updates", {})[str(tid)] = now
    target["last_update"] = now
    target.setdefault("urls", []).extend(urls)
    mark_story_posted(state, view["entries"], now, tid, "dry-update" if dry else "update", view["cid"])
    bump_cap(state, "daily_dry_updates" if dry else "daily_updates", now)
    return True


async def take_snapshots(client, state: Dict[str, Any], now: float) -> int:
    """Record message count and reactions for posts that have reached 24h or 72h."""
    engagement = load_engagement()
    due = due_snapshots(engagement, now)
    if not due:
        return 0
    updates_by_thread = {str(t["id"]): int(t.get("updates", 0)) for t in state["threads"]}
    for tid, label in due:
        thread = await _get_thread(client, tid)
        if thread is None:
            engagement[tid][label] = {"at": now, "missing": True}
            continue
        reactions = 0
        try:
            starter = await thread.fetch_message(thread.id)
            reactions = sum(r.count for r in starter.reactions)
        except Exception:
            pass
        engagement[tid][label] = {
            "at": now,
            "messages": getattr(thread, "message_count", None),
            "total_sent": getattr(thread, "total_message_sent", None),
            "members": getattr(thread, "member_count", None),
            "reactions": reactions,
            "bot_updates": updates_by_thread.get(tid, 0),
            "locked": getattr(thread, "locked", None),
        }
        logger.info("[NEWSFEED] engagement %s %s: %s", label, tid, engagement[tid][label])
    atomic_write_json(config.NEWSFEED_ENGAGEMENT_FILE, engagement, indent=1)
    return len(due)


async def unpin_stale_pins(client, state: Dict[str, Any], now: float) -> None:
    """Take Vic's pins off when they're done: a breaking post once its NEWSFEED_BREAKING_PIN_HOURS are up, a live
    megathread once its live page has been off the front page for NEWSFEED_UNPIN_AFTER_HOURS."""
    for rec in state["threads"]:
        if not rec.get("pinned") or rec.get("dry"):
            continue
        if rec.get("pinned_until"):
            if now < rec["pinned_until"]:
                continue
            why, note = "News auto-poster: breaking pin time is up", "breaking pin time up"
        else:
            story = state["stories"].get(rec.get("url"), {})
            last_top = story.get("top_last") or rec.get("created", now)
            if now - last_top < config.NEWSFEED_UNPIN_AFTER_HOURS * 3600:
                continue
            why, note = "News auto-poster: live page has left the front page", "live page off the front page"
        thread = await _get_thread(client, rec["id"])
        try:
            if thread is not None and getattr(thread.flags, "pinned", False):
                await thread.edit(pinned=False, reason=why)
                await _log(client, f"unpinned <#{rec['id']}> ({note})")
        except Exception:
            logger.warning("[NEWSFEED] could not unpin %s", rec["id"], exc_info=True)
        rec["pinned"] = False


def candidate_stories(state: Dict[str, Any], now: float, th: Thresholds, poll_seconds: float
                      ) -> List[Tuple[int, List[str], Dict[str, Any], List[Tuple[float, str]]]]:
    """Stories worth looking at this poll, breaking ones first and then strongest first: (signal, reasons, view,
    near-matches). A story whose own signal is short of the update bar can still be a candidate when it has some
    signal of its own (a front page or a second outlet) and near-matches from other outlets would lift it over the
    new-post bar, since the AI settles those in the same call. A breaking story (is_breaking) is a candidate from the
    breaking signal bar, and its reasons say so, so the AI knows it has just broken."""
    out = []
    index = cluster_index(state)
    floor = min(th.min_signal, th.update_min_signal)
    for cid, cluster in state["clusters"].items():
        if cluster.get("done"):
            continue
        view = story_view(state, cid)
        if view is None or not any(is_fresh(e, now) for e in view["entries"]):
            continue
        if story_excluded(view["entries"]):
            continue
        signal, reasons = signal_score(view["entries"], now, poll_seconds)
        cluster["signal"] = signal
        breaking = is_breaking(view["entries"], now, poll_seconds)
        if breaking:
            minutes = max(0, int((now - story_started(view["entries"], now)) / 60))
            reasons = reasons + [f"breaking: first reported {minutes} min ago"]
        view["breaking"] = breaking
        maybes = maybe_same(state, cid, index) if signal >= 2 else []
        if signal < floor and not (breaking and signal >= th.breaking_min_signal):
            extra = {o for _, m in maybes for o in cluster_outlets(state, m)} - {e["outlet"] for e in view["entries"]}
            room = max(0, 6 - 2 * (len(view["entries"]) - 1))
            if signal < 2 or signal + min(2 * len(extra), room) < th.min_signal:
                continue
        out.append((signal, reasons, view, maybes))
    out.sort(key=lambda c: (c[2]["breaking"], c[0], len(c[2]["entries"])), reverse=True)
    return out


async def run_once(client, state: Dict[str, Any], now: Optional[float] = None, judge: Optional[Callable] = None
                   ) -> Dict[str, Any]:
    """One poll: fetch, track, cluster, judge the strong candidates, post or update. Returns a summary for the control
    panel's Run button (and the dry check)."""
    now = now or time.time()
    poll_seconds = config.NEWSFEED_POLL_MINUTES * 60
    th = Thresholds()
    dry = is_dry_run(state)
    summary = {"feeds_ok": 0, "feeds_failed": 0, "candidates": 0, "judged": 0, "posted": [], "updated": [],
               "dry": dry, "decisions": []}

    results = await fetch_feeds(state, now)
    summary["feeds_ok"] = len(results)
    summary["feeds_failed"] = sum(1 for n in config.NEWSFEED_FEEDS if n not in results)
    observe(state, results, config.NEWSFEED_FEEDS, now)
    prune(state, now)
    assign_clusters(state)
    sync_posted(state, now)
    state["last_run"] = now

    try:
        await take_snapshots(client, state, now)
        await unpin_stale_pins(client, state, now)
    except Exception:
        logger.exception("[NEWSFEED] engagement/unpin pass failed")

    if not results:
        return summary  # nothing new from any outlet this poll

    forum = client.get_channel(config.NEWSFEED_FORUM_ID)
    if forum is None:
        await _log(client, f"forum {config.NEWSFEED_FORUM_ID} not found; nothing posted")
        return summary
    tag_names = [t.name for t in getattr(forum, "available_tags", []) if t.name != MEGATHREAD_TAG]

    candidates = candidate_stories(state, now, th, poll_seconds)
    summary["candidates"] = len(candidates)
    if not candidates:
        return summary

    pool = await build_thread_pool(client, forum, state, now)
    new_this_run, judged = 0, 0
    for signal, reasons, view, maybes in candidates:
        cid = view["cid"]
        cluster = state["clusters"].get(cid)
        if cluster is None or cluster.get("done"):
            continue  # merged into another story, or posted, earlier this poll
        linked = thread_linking([e["url"] for e in view["entries"]], pool)
        if linked:
            # Someone (often a member) has already posted one of its articles: nothing to add, no duplicate.
            mark_story_posted(state, view["entries"], now, linked["id"], "already linked", cid)
            logger.info("[NEWSFEED] %r is already linked in post %s; skipped", view["title"], linked["id"])
            continue
        maybes = [(s, m) for s, m in maybes if m in state["clusters"]]
        maybe_views = []
        for _, m in maybes:
            other = cluster_entries(state, m)
            if other:
                best = min(other, key=lambda e: outlet_rank(e["outlet"]))
                maybe_views.append({"id": m, "outlet": outlet_label(best["outlet"]), "title": best.get("title", ""),
                                    "summary": best.get("summary", "")})
        shown = candidate_threads(view, pool)
        breaking = view.get("breaking", False)
        if (signal < th.min_signal and not breaking and not shown and not maybe_views
                and not (cluster.get("verdict") or {}).get("same_story_thread")):
            continue  # only strong enough to be an update, and there's no open post it could update
        if needs_judgement(cluster, signal, shown, th, [m["id"] for m in maybe_views]):
            if judged >= MAX_JUDGE_PER_RUN:
                continue
            judged += 1
            verdict = await judge_story(view, signal, reasons, shown, tag_names, complete=judge, maybes=maybe_views)
            cluster["verdict"] = verdict
            cluster["judgements"] = int(cluster.get("judgements", 0)) + 1
            cluster["judged_signal"] = signal
            cluster["judged_threads"] = sorted(set(cluster.get("judged_threads") or []) | {str(t["id"]) for t in shown})
            cluster["judged_maybe"] = sorted(set(cluster.get("judged_maybe") or []) | {m["id"] for m in maybe_views})
            logger.info("[NEWSFEED] judged %r: signal %d %s -> %s", view["title"], signal, reasons, verdict)
            merged = []
            for m in verdict.get("same_coverage") or []:
                if verdict.get("same_story_thread") and state["clusters"].get(m, {}).get("done"):
                    continue  # a development on a posted story: it goes in as an update, not folded away
                if merge_clusters(state, cid, m, now):
                    merged.append(m)
            if merged:
                if cluster.get("done"):
                    summary["decisions"].append((view["title"], "skip", "same story as an existing post"))
                    continue  # one of the near-matches was already posted: this is that story
                view = story_view(state, cid) or view
                breaking = is_breaking(view["entries"], now, poll_seconds)
                view["breaking"] = breaking
                signal, reasons = signal_score(view["entries"], now, poll_seconds)
                cluster["signal"] = signal
                logger.info("[NEWSFEED] merged %s into %r: now %s", merged, view["title"],
                            [e["outlet"] for e in view["entries"]])
        verdict = cluster.get("verdict") or {}
        action, why = decide(signal, verdict, th, sport=is_sport_url(view["url"]), breaking=breaking)
        target = None
        if action == "update":
            target = next((t for t in pool if str(t["id"]) == str(verdict.get("same_story_thread"))), None)
            if target is None:
                # The post it matched has gone (locked or deleted): judge it as a story of its own.
                action, why = decide(signal, dict(verdict, same_story_thread=None), th, sport=is_sport_url(view["url"]),
                                     breaking=breaking)
        if action == "new" and not is_stale(view, now):
            # Last check before a new post: is it part of a running story that already has one, whatever its wording?
            posts = grouping_order(pool)
            if {str(t["id"]) for t in posts} - set(cluster.get("grouped") or []):
                try:
                    home, note = await find_running_story(view, posts, complete=judge)
                except Exception as e:
                    logger.warning("[NEWSFEED] grouping failed for %r: %s", view["title"], e)
                    summary["decisions"].append((view["title"], "skip", "could not check for a running story"))
                    continue  # a later poll asks again, rather than risk a duplicate
                cluster["grouped"] = sorted(str(t["id"]) for t in posts)
                logger.info("[NEWSFEED] grouping %r -> %s (%s)", view["title"], home, note)
                if home:
                    cluster["verdict"] = verdict = dict(verdict, same_story_thread=home)
                    target = next(t for t in pool if str(t["id"]) == home)
                    action, why = "update", f"part of a running story ({note})"
        summary["decisions"].append((view["title"], action, why))
        try:
            if action == "new":
                if is_stale(view, now):
                    # Old news by the time it qualified: never opened as a new post, and not looked at again.
                    cluster["done"] = True
                    summary["decisions"][-1] = (view["title"], "skip", f"stale (published over "
                                                f"{config.NEWSFEED_STALE_HOURS}h ago)")
                    logger.info("[NEWSFEED] %r qualified but is stale; skipped", view["title"])
                    continue
                if new_this_run >= config.NEWSFEED_MAX_NEW_PER_RUN:
                    continue
                if new_posts_last_hour(state, now, dry) >= config.NEWSFEED_MAX_NEW_PER_HOUR:
                    if not state.get("hour_cap_logged") or now - state["hour_cap_logged"] > 3600:
                        state["hour_cap_logged"] = now
                        await _log(client, f"safety limit: {config.NEWSFEED_MAX_NEW_PER_HOUR} new posts in the last "
                                           f"hour, holding the rest (NEWSFEED_MAX_NEW_PER_HOUR)")
                    continue
                made = await _create_post(client, forum, state, view, verdict, signal, reasons, now, dry,
                                          breaking=breaking)
                if made:
                    pool.append(made)
                    new_this_run += 1
                    summary["posted"].append(view["title"])
            elif action == "update":
                if not thread_gap_ok(target, now):
                    continue
                if not cap_allows(state, "daily_dry_updates" if dry else "daily_updates", now, config.NEWSFEED_DAILY_UPDATE_CAP):
                    continue
                if await _post_update(client, state, view, verdict, target, now, dry, complete=judge):
                    summary["updated"].append(view["title"])
        except Exception as e:
            logger.exception("[NEWSFEED] %s failed for %s", action, view["url"])
            cluster["failures"] = int(cluster.get("failures", 0)) + 1
            if cluster["failures"] >= 3:
                cluster["done"] = True  # stop retrying (and logging) a story Discord keeps refusing
            await _log(client, f"{action} failed for <{view['link']}> (try {cluster['failures']}): "
                               f"{type(e).__name__}: {str(e)[:200]}")
    summary["judged"] = judged
    return summary


async def newsfeed_tick(client, manual: bool = False) -> Optional[Dict[str, Any]]:
    """The scheduled job. Never raises: a bad poll is logged and the next one tries again."""
    if not config.NEWSFEED_ENABLED:
        return None
    if _lock.locked():
        return None
    async with _lock:
        state = load_state()
        if state.get("paused") and not manual:
            return None
        try:
            summary = await run_once(client, state)
            state["last_error"] = None
            return summary
        except Exception as e:
            logger.exception("[NEWSFEED] poll failed")
            first = state.get("last_error") is None
            state["last_error"] = {"at": time.time(), "error": f"{type(e).__name__}: {str(e)[:200]}"}
            if first:
                await _log(client, f"poll failed: {state['last_error']['error']}")
            return None
        finally:
            try:
                save_state(state)
            except Exception:
                logger.exception("[NEWSFEED] could not save state")


# ---------------------------------------------------------------- control panel (was /newsfeed)

def outlet_health(state: Dict[str, Any], feeds: Optional[Dict[str, Tuple[str, str, str]]] = None
                  ) -> List[Tuple[str, int, int, int]]:
    """(outlet, feeds working, feeds failing, feeds never fetched) for each outlet that has feeds, in link order."""
    feeds = feeds or config.NEWSFEED_FEEDS
    health = state.get("feed_health") or {}
    per: Dict[str, List[int]] = {}
    for name, (_, outlet, _) in feeds.items():
        counts = per.setdefault(outlet, [0, 0, 0])
        rec = health.get(name)
        if not rec:
            counts[2] += 1
        elif rec.get("failures"):
            counts[1] += 1
        else:
            counts[0] += 1
    return [(o, *per[o]) for o in sorted(per, key=outlet_rank)]


def outlet_health_line(state: Dict[str, Any], feeds: Optional[Dict[str, Tuple[str, str, str]]] = None) -> str:
    """'BBC ✅ · Sky ✅ · Guardian ⚠️ 1/3 failing · Independent ❌' (or ⏳ before the first poll)."""
    bits = []
    for outlet, ok, failing, never in outlet_health(state, feeds):
        name = outlet_short(outlet)
        if failing and not ok:
            bits.append(f"{name} ❌")
        elif failing:
            bits.append(f"{name} ⚠️ {failing}/{ok + failing + never} failing")
        elif ok:
            bits.append(f"{name} ✅")
        else:
            bits.append(f"{name} ⏳")
    return " · ".join(bits)


def status_text(state: Dict[str, Any], now: Optional[float] = None) -> str:
    now = now or time.time()
    if not config.NEWSFEED_ENABLED:
        running = "**off** (NEWSFEED_ENABLED is False in config)"
    elif state.get("paused"):
        running = "**paused** (Resume on the control panel starts it again)"
    else:
        running = "**running**"
    lines = [
        f"State: {running}",
        f"Mode: {'**dry run** (nothing is posted; decisions go to the log)' if is_dry_run(state) else '**live**'}",
        f"Forum: <#{config.NEWSFEED_FORUM_ID}>, every {config.NEWSFEED_POLL_MINUTES} min",
        f"Outlets: {outlet_health_line(state)}",
    ]
    if state.get("last_run"):
        lines.append(f"Last poll: <t:{int(state['last_run'])}:R>")
    day = uk_day(now)
    lines.append(f"Today: {state['daily'].get(day, 0)} posts (no daily cap; safety net "
                 f"{config.NEWSFEED_MAX_NEW_PER_HOUR}/hour), "
                 f"{state['daily_updates'].get(day, 0)}/{config.NEWSFEED_DAILY_UPDATE_CAP} updates"
                 + (f", {state['daily_dry'].get(day, 0)} dry-run decisions" if state['daily_dry'].get(day) else ""))
    failing = {n: h for n, h in state.get("feed_health", {}).items() if h.get("failures")}
    if failing:
        lines.append("Failing feeds: " + ", ".join(f"{n} ({h['failures']}x: {h.get('error', '')})"
                                                   for n, h in sorted(failing.items())))
    if state.get("last_error"):
        lines.append(f"Last error: {state['last_error'].get('error')}")
    clusters = state.get("clusters") or {}
    waiting = sorted((cid for cid, c in clusters.items() if not c.get("done") and c.get("signal")),
                     key=lambda cid: clusters[cid].get("signal", 0), reverse=True)[:5]
    if waiting:
        lines.append("\n**Strongest waiting**")
        for cid in waiting:
            c = clusters[cid]
            view = story_view(state, cid)
            title = view["title"] if view else state["stories"].get(cid, {}).get("title", "")
            outlets = ", ".join(outlet_short(e["outlet"]) for e in view["entries"]) if view else ""
            v = c.get("verdict") or {}
            ai = f", AI {v.get('importance')}/10" if v and not v.get("error") else ""
            lines.append(f"- {trim_title(title, 70)} ({outlets}; signal {c.get('signal', 0)}{ai})")
    recent = [t for t in state["threads"] if not t.get("dry")][-5:]
    if recent:
        lines.append("\n**Recent posts**")
        for t in reversed(recent):
            via = f" via {outlet_short(t['outlet'])}" if t.get("outlet") else ""
            lines.append(f"- <#{t['id']}>{via}, {t.get('updates', 0)} updates")
    lines.append(f"\n-# Thresholds: signal {config.NEWSFEED_MIN_SIGNAL} (updates {config.NEWSFEED_UPDATE_MIN_SIGNAL}), "
                 f"AI {config.NEWSFEED_MIN_IMPORTANCE}/10 (updates {config.NEWSFEED_UPDATE_MIN_IMPORTANCE}, sport "
                 f"{config.NEWSFEED_SPORT_MIN_IMPORTANCE}). Tracking {len(state['stories'])} articles in "
                 f"{len(clusters)} stories.")
    return "\n".join(lines)


async def handle_newsfeed_command(interaction, action: str) -> None:
    import discord
    client = interaction.client
    who = f"{interaction.user} ({interaction.user.id})"
    if action in ("pause", "resume", "dry-run", "live"):
        async with _lock:
            state = load_state()
            if action == "pause":
                state["paused"] = True
            elif action == "resume":
                state["paused"] = False
            elif action == "dry-run":
                state["dry_run"] = True
            else:
                state["dry_run"] = False
            save_state(state)
        await _log(client, f"{action} by {who}")
        note = ""
        if not config.NEWSFEED_ENABLED:
            note = "\n-# NEWSFEED_ENABLED is False in config, so it stays off until that's changed."
        await interaction.response.send_message(f"📰 News auto-poster: **{action}** done.{note}", ephemeral=True)
        return
    if action == "run":
        if not config.NEWSFEED_ENABLED:
            await interaction.response.send_message("📰 NEWSFEED_ENABLED is False in config; nothing to run.",
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await _log(client, f"manual poll by {who}")
        summary = await newsfeed_tick(client, manual=True)
        if summary is None:
            await interaction.followup.send("📰 A poll is already running, or it failed (see the logs).", ephemeral=True)
            return
        lines = [f"📰 Poll done{' (dry run)' if summary['dry'] else ''}: {summary['feeds_ok']} feeds read, "
                 f"{summary['feeds_failed']} skipped or failed, {summary['candidates']} candidates, "
                 f"{summary['judged']} judged."]
        lines += [f"- posted: {t}" for t in summary["posted"]] + [f"- update: {t}" for t in summary["updated"]]
        if not summary["posted"] and not summary["updated"]:
            lines.append("Nothing strong enough this time.")
        await interaction.followup.send("\n".join(lines)[:1900], ephemeral=True)
        return
    embed = discord.Embed(title="📰 News forum auto-poster", description=status_text(load_state())[:4000],
                          colour=0x00247D)
    await interaction.response.send_message(embed=embed, ephemeral=True)
