"""Advent door 8, the Ghost of Christmas Past (lib/features/advent_museum.py): picking a member's most-reacted message
of the year from the chronicle, keeping it to public channels, the framed picture's HTML, and the door itself (no
no UKPence, an empty frame said in words when there's nothing to hang, test mode, the activity's picture route, the stats card)."""

import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_advent import _Guild, _Member, _Req, _api, _call, _client, _run, _stats_mod, adv  # noqa: E402,F401,F811  (adv is a fixture)

ME, OTHER, BOT = 42, 7, 99
T2026 = 1783791833          # 11 July 2026, 18:43 UK
T2025 = 1751000000          # June 2025


@pytest.fixture
def am():
    from lib.features import advent_museum
    return advent_museum


@pytest.fixture
def db(am):
    from lib.chronicle.db import _SCHEMA
    conn = sqlite3.connect(":memory:")
    conn.executescript(_SCHEMA)
    yield conn
    conn.close()


def _msg(conn, am, ts, user=ME, content="hello", seq=0, bot=0, deleted=None, channel=500, attachments=None):
    mid = am.snowflake(ts) + seq
    conn.execute("INSERT INTO messages (message_id, channel_id, user_id, is_bot, content, ts, deleted_ts, attachments) "
                 "VALUES (?,?,?,?,?,?,?,?)", (mid, channel, user, bot, content, ts, deleted, attachments))
    return mid


def _react(conn, mid, who, emoji="😂", action="add", author=ME, ts=T2026 + 60, emoji_id=None, source="live"):
    conn.execute("INSERT INTO reactions (message_id, user_id, author_id, emoji, emoji_id, action, ts, source) "
                 "VALUES (?,?,?,?,?,?,?,?)", (mid, who, author, emoji, emoji_id, action, ts, source))


# --- picking the message -------------------------------------------------------

def test_ranked_counts_one_per_person_per_emoji_and_honours_removals(db, am):
    a = _msg(db, am, T2026, content="the winner", seq=1)
    b = _msg(db, am, T2026 + 10, content="runner up", seq=2)
    for who in (1, 2, 3):
        _react(db, a, who)
    _react(db, a, 1, source="backfill", ts=T2026)            # the backfill saw the same reaction: still one
    _react(db, a, 4, emoji="hmm", emoji_id=123)
    _react(db, b, 1)
    _react(db, b, 2)
    _react(db, b, 3)
    _react(db, b, 3, action="remove")                          # taken back
    got = am.ranked(db, ME, 2026)
    assert [g["message_id"] for g in got] == [a, b]
    assert got[0]["total"] == 4 and got[1]["total"] == 2
    assert got[0]["emojis"][0] == {"emoji": "😂", "id": None, "animated": False, "n": 3}
    assert got[0]["emojis"][1]["id"] == 123 and got[0]["content"] == "the winner"


def test_ranked_takes_discords_own_count_when_higher(db, am):
    a = _msg(db, am, T2026, seq=1)
    b = _msg(db, am, T2026, seq=2)
    _react(db, a, 1)
    _react(db, a, 2)
    _react(db, b, 1, emoji="🔥")
    db.execute("INSERT INTO reaction_counts (message_id, emoji_key, emoji, emoji_id, count, fetched_ts) "
               "VALUES (?,?,?,?,?,?)", (b, "🔥", "🔥", None, 9, T2026))      # people who've since left still count
    got = am.ranked(db, ME, 2026)
    assert got[0]["message_id"] == b and got[0]["total"] == 9


def test_ranked_only_their_own_human_live_messages_from_that_year(db, am):
    keep = _msg(db, am, T2026, seq=1)
    old = _msg(db, am, T2025, seq=2)                           # last year, reacted to this year
    gone = _msg(db, am, T2026, seq=3, deleted=T2026 + 5)
    bot = _msg(db, am, T2026, seq=4, user=ME, bot=1)
    theirs = _msg(db, am, T2026, seq=5, user=OTHER)
    _react(db, keep, 1)
    for mid in (old, gone, bot):
        for who in range(5):
            _react(db, mid, who)
    for who in range(5):
        _react(db, theirs, who, author=OTHER)
    _react(db, theirs, 9, author=ME)                           # a wrong author on a reaction can't steal it
    got = am.ranked(db, ME, 2026)
    assert [g["message_id"] for g in got] == [keep]
    assert am.ranked(db, OTHER, 2026)[0]["message_id"] == theirs
    assert am.ranked(db, 12345, 2026) == []


def test_ranked_ties_go_to_the_earlier_message(db, am):
    a = _msg(db, am, T2026 + 100, seq=1)
    b = _msg(db, am, T2026, seq=2)
    _react(db, a, 1)
    _react(db, b, 1)
    assert am.ranked(db, ME, 2026)[0]["message_id"] == b


def test_ranked_uses_the_indexes(db, am):
    plan = " ".join(str(r) for r in db.execute(
        "EXPLAIN QUERY PLAN SELECT message_id FROM reactions WHERE author_id = ? AND ts >= ? AND message_id >= ? "
        "AND message_id < ? ORDER BY id", (1, 2, 3, 4)))
    assert "idx_reactions_author" in plan


# --- public channels only --------------------------------------------------------

class _Chan:
    def __init__(self, cid, visible=True, nsfw=False, name="general"):
        self.id, self.visible, self.nsfw, self.name = cid, visible, nsfw, name

    def is_nsfw(self):
        return self.nsfw

    def permissions_for(self, role):
        return SimpleNamespace(view_channel=self.visible)


def _museum_guild(channels):
    guild = _Guild(555)
    guild.default_role = object()
    guild.channels = {c.id: c for c in channels}
    guild.get_channel_or_thread = lambda cid: guild.channels.get(int(cid))
    guild.get_channel = guild.get_channel_or_thread
    return guild


def test_public_channel_keeps_out_staff_rooms_private_threads_and_nsfw(am):
    import discord
    general = _Chan(500)
    guild = _museum_guild([general, _Chan(501, visible=False), _Chan(502, nsfw=True)])
    guild.channels[503] = SimpleNamespace(id=503, type=discord.ChannelType.private_thread, parent=general)
    guild.channels[504] = SimpleNamespace(id=504, type=discord.ChannelType.public_thread, parent=general)
    guild.channels[505] = SimpleNamespace(id=505, type=discord.ChannelType.public_thread, parent=guild.channels[501])
    client = _client(guild)
    assert am.public_channel(client, 500) and am.public_channel(client, 504)
    assert not am.public_channel(client, 501)                   # staff room
    assert not am.public_channel(client, 502)                   # age-restricted
    assert not am.public_channel(client, 503)                   # private thread
    assert not am.public_channel(client, 505)                   # a thread in a staff room
    assert not am.public_channel(client, 999)                   # unknown (or an archived thread): skipped
    guild.channels[506] = _Chan(506, name="📢｜minor-announcements")
    guild.channels[507] = _Chan(507)
    guild.channels[507].type = discord.ChannelType.news
    guild.channels[508] = SimpleNamespace(id=508, type=discord.ChannelType.public_thread, parent=guild.channels[506])
    assert not am.public_channel(client, 506) and not am.public_channel(client, 507) and not am.public_channel(client, 508)
    assert not am.public_channel(None, 500)


def test_find_exhibit_skips_private_and_deleted_messages(am, monkeypatch):
    import discord
    general, staff = _Chan(500), _Chan(501, visible=False)
    guild = _museum_guild([general, staff])
    cands = [{"message_id": 1, "channel_id": 501, "total": 9, "emojis": [], "content": "staff", "attachments": [],
              "ts": T2026},
             {"message_id": 2, "channel_id": 500, "total": 5, "emojis": [], "content": "deleted", "attachments": [],
              "ts": T2026},
             {"message_id": 3, "channel_id": 500, "total": 4, "emojis": [], "content": "this one",
              "attachments": [], "ts": T2026}]
    monkeypatch.setattr(am, "ranked", lambda conn, uid, year, limit=am.CANDIDATES: cands)

    async def fetch_message(mid):
        if mid == 2:
            raise discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
        return SimpleNamespace(content="this one, edited", attachments=[], reactions=[])

    general.fetch_message = fetch_message
    ex = _run(am.find_exhibit(_client(guild), ME, 2026, conn_factory=lambda: SimpleNamespace(close=lambda: None)))
    assert ex["message_id"] == 3 and ex["content"] == "this one, edited" and ex["total"] == 4


# --- the picture ------------------------------------------------------------------

def test_clip_cuts_long_messages_at_a_word_and_never_inside_a_token(am):
    text = "word " * 200
    out = am.clip(text)
    assert out.endswith("…") and len(out) <= am.TEXT_LIMIT + 1 and "  " not in out
    tok = "a" * (am.TEXT_LIMIT - 10) + " <@123456789012345678> tail"
    assert "<@" not in am.clip(tok)
    lines = "\n".join(f"line {i}" for i in range(30))
    assert am.clip(lines).count("\n") == am.LINE_LIMIT - 1
    assert am.clip("short") == "short"


def test_format_content_names_mentions_draws_emoji_and_escapes(am):
    names = {("user", 11111): "Chin", ("channel", 22222): "general"}
    out = am.format_content("hi <@11111> in <#22222> <:hmm:33333> <script>x</script> **bold** "
                            "https://example.com/a/very/long/path/that/goes/on/and/on/forever", lambda k, i: names.get((k, i)))
    assert "@Chin" in out and "#general" in out and "emojis/33333.png" in out
    assert "<script>" not in out and "&lt;script&gt;" in out and "<strong>bold</strong>" in out
    assert "example.com/a/very" in out and "forever" not in out
    assert "@someone" in am.format_content("<@44444>")
    assert 'class="jumbo"' in am.format_content("<a:dance:55555>") and "55555.gif" in am.format_content("<a:dance:55555>")


def _ex(am, **kw):
    ex = {"message_id": am.snowflake(T2026), "channel_id": 500, "ts": T2026, "total": 66, "content": "Gimmie more reacts",
          "attachments": [], "emojis": [{"emoji": "😂", "id": None, "animated": False, "n": 30},
                                        {"emoji": "🍆", "id": None, "animated": False, "n": 20},
                                        {"emoji": "hmm", "id": 33333, "animated": False, "n": 16}]}
    ex.update(kw)
    return ex


def test_build_html_label_and_frame(am):
    page = am.build_html(_ex(am), name="Piggy <3", avatar="data:x", channel="general", member_since=2024)
    assert "The Ghost of" in page and "Piggy &lt;3" in page and "Message in #general" in page
    assert "66 reactions" in page and "Member since 2024" in page and "Gift of the artist. 2026.8." in page
    assert "emojis/33333.png" in page and "🍆" not in page            # still counted, not hung on the label
    assert "Text on Discord" in page and 'class="pic"' not in page


def test_build_html_with_a_picture_and_a_lost_one(am):
    pic = [{"filename": "a.png", "content_type": "image/png", "url": "https://x/a.png"}]
    shown = am.build_html(_ex(am, attachments=pic), name="A", avatar="x", channel="general", image="data:image/jpeg;b")
    assert 'class="pic" src="data:image/jpeg;b"' in shown and "Text and image on Discord" in shown
    lost = am.build_html(_ex(am, attachments=pic, content="", image_lost=True), name="A", avatar="x", channel="general")
    assert "has not survived" in lost and "Image on Discord" in lost
    assert am.curator_note(_ex(am, attachments=pic, content="", image_lost=True)).startswith("The original image")


def test_build_html_is_pixel_art_on_the_grid(am):
    page = am.build_html(_ex(am), name="Piggy", avatar="data:x", channel="general")
    assert 'id="wall" width="400" height="270"' in page and "font-family:'Tiny'" in page
    assert "fonts.googleapis" not in page and "border-radius" not in page and "gradient" not in page
    assert "transform: scale(4)" in page and "image-rendering: pixelated" in page
    assert (am.GRID_W * am.SCALE, am.GRID_H * am.SCALE) == (1600, 1080)


def test_build_html_other_things_a_message_can_be(am):
    pic = {"filename": "a.png", "content_type": "image/png", "url": "https://x/a.png"}
    covered = am.build_html(_ex(am, attachments=[dict(pic, spoiler=True)]), name="A", avatar="x", channel="g",
                            image="data:image/jpeg;secret")
    assert "behind a curtain" in covered and "data:image/jpeg;secret" not in covered
    two = am.build_html(_ex(am, attachments=[pic, pic]), name="A", avatar="x", channel="g", image="data:i", image_size=(800, 400))
    assert 'class="more">+1<' in two and "Text and images on Discord" in two and "width:152px;height:76px" in two
    film = _ex(am, content="", attachments=[{"filename": "Gulp.mp4", "content_type": "video/mp4"}])
    page = am.build_html(film, name="A", avatar="x", channel="g")
    assert "Gulp.mp4" in page and 'class="play"' in page and "Video on Discord" in page
    assert am.curator_note(film).startswith("A moving picture")
    assert am.medium(_ex(am, content="", attachments=[dict(pic, gif=True)])) == "GIF on Discord"
    assert am.medium(_ex(am, content="", attachments=[dict(pic, sticker=True)])) == "Sticker on Discord"
    assert 'class="jumbo"' in am.build_html(_ex(am, content="😂😂"), name="A", avatar="x", channel="g")
    assert 'class="jumbo"' not in am.build_html(_ex(am, content="42"), name="A", avatar="x", channel="g")
    assert "plainface" in am.build_html(_ex(am), name="Привет", avatar="x", channel="g")


def test_only_text_posts_are_hung(db, am, monkeypatch):
    from types import SimpleNamespace
    assert am.text_only({"content": "hello", "attachments": []})
    assert am.text_only({"content": "look https://x.y/z", "attachments": []}) and am.text_only({"content": "😂"})
    for no in ({"content": "", "attachments": []}, {"content": "hi", "attachments": [{"filename": "a.png"}]},
               {"content": "hi", "stickers": True}, {"content": "https://tenor.com/x"},
               {"content": "https://a.b/c\nhttps://d.e/f"}):
        assert not am.text_only(no)
    general = _Chan(500, name="general")
    guild = _museum_guild([general])
    first = {"message_id": 1, "channel_id": 500, "ts": T2026, "total": 9, "content": "words", "attachments": [], "emojis": []}
    second = dict(first, message_id=2, total=5)
    monkeypatch.setattr(am, "ranked", lambda conn, uid, year: [first, second])

    async def fetch_message(mid):                              # the first one has had a picture added since
        pics = [SimpleNamespace(url="u", filename="a.png", content_type="image/png", width=1, height=1)] if mid == 1 else []
        return SimpleNamespace(content="words", attachments=pics, reactions=[], stickers=[])

    general.fetch_message = fetch_message
    got = _run(am.find_exhibit(_client(guild), ME, 2026, conn_factory=lambda: SimpleNamespace(close=lambda: None)))
    assert got["message_id"] == 2


def test_curator_note_is_steady_and_fits_the_message(am):
    ex = _ex(am, content="Can i get six reacts")
    assert am.curator_note(ex) == am.curator_note(ex) and am.curator_note(ex) in am.curator_notes(ex)
    assert "asked" in am._note_rules(ex) and "laughs" in am._note_rules(ex) and "blockbuster" in am._note_rules(ex)
    assert {"one_word", "single"} <= set(am._note_rules(_ex(am, content="H", emojis=[], total=1)))
    loud = _ex(am, content="WHAT THE BLOODY HELL IS THIS?", total=3, channel="memes",
               emojis=[{"emoji": "brit", "id": 5, "animated": False, "n": 3}])
    rules = am._note_rules(loud)
    assert {"question", "shouted", "swearing", "house_emoji", "modest", "memes"} <= set(rules)
    assert all("{" not in line for line in am.curator_notes(loud))           # every field filled, none needing a glyph
    assert any(":brit:" in line for line in am.curator_notes(loud))
    sad = _ex(am, content="my dog died lol", emojis=[{"emoji": "😢", "id": None, "animated": False, "n": 8}], total=8)
    assert am.curator_note(sad) == "Received with care. The gallery has nothing to add."
    plain = am.curator_note(_ex(am, content="just a normal sentence here today", emojis=[]))
    assert plain and "!" not in plain


def test_curator_notes_are_many_short_and_spread_out(am):
    lines = [line for pool in am.NOTES.values() for line in pool]
    assert len(am.NOTES) >= 45 and len(lines) >= 180 and len(set(lines)) == len(lines)
    assert all(len(line) <= 95 and "!" not in line and "\u2014" not in line for line in lines)
    picked = {am.curator_note(_ex(am, message_id=am.snowflake(T2026) + i * 4194304 * 977, content="just a normal sentence",
                                  emojis=[], total=7)) for i in range(60)}
    assert len(picked) >= 12                                                  # same sort of message, many different notes


def test_render_png_draws_once_and_caches(am, adv, monkeypatch):
    from lib.core import image_processing as ip
    drawn = []

    async def shot(page, size=None, **kw):
        drawn.append((page, size, kw))
        import io
        return io.BytesIO(b"\x89PNG fake")

    async def avatar(client, url):
        return "data:avatar"

    monkeypatch.setattr(ip, "screenshot_html", shot)
    monkeypatch.setattr(ip, "get_avatar_data_uri", avatar)
    guild = _museum_guild([_Chan(500, name="💬｜general")])
    guild.members[ME] = _Member(ME)
    ex = _ex(am)
    one = _run(am.render_png(_client(guild), ME, ex, 8))
    two = _run(am.render_png(_client(guild), ME, ex, 8))
    assert one == two == b"\x89PNG fake" and len(drawn) == 1
    assert "m42" in drawn[0][0] and "#general" in drawn[0][0] and drawn[0][2]["element_selector"] == ".room"
    assert am.cached_png(ME, ex["message_id"]) == one


# --- the door --------------------------------------------------------------------

def _museum_setup(adv, monkeypatch, live=True, exhibit=True):
    import config
    from lib.features import advent_museum, advent_rewards
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {8: "museum"})
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 8)
    paid, found, drawn = [], [], []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount)) or True)
    ex = {"message_id": 1525558263230369842, "channel_id": 500, "ts": T2026, "total": 66, "content": "Gimmie",
          "attachments": [], "emojis": [{"emoji": "😂", "id": None, "animated": False, "n": 66}]}

    async def find(client, uid, year, conn_factory=None):
        found.append((uid, year))
        return dict(ex) if exhibit else None

    monkeypatch.setattr(advent_museum, "find_exhibit", find)
    monkeypatch.setattr(advent_museum, "channel_name", lambda client, cid: "general")
    monkeypatch.setattr(advent_rewards, "museum_draw", lambda client, uid, e, day: drawn.append((uid, day)))
    guild = _Guild(555)
    guild.members[ME] = _Member(ME)
    return guild, paid, found, drawn


def test_door_8_is_the_museum_and_the_choice_moved_to_11():
    import config
    assert config.ADVENT_DOOR_REWARDS[8] == "museum" and config.ADVENT_DOOR_REWARDS[11] == "choice"


def test_museum_live_pays_nothing_and_hangs_the_message_once(adv, monkeypatch):
    guild, paid, found, drawn = _museum_setup(adv, monkeypatch)
    r = _run(adv.open_door(_client(guild), ME, 8))
    assert r["outcome"] == "opened" and r["kind"] == "museum" and r["amount"] == 0 and paid == []
    assert "66 reactions in #general on 11 July 2026" in r["text"] and r["data"]["exhibit"]["total"] == 66
    assert found == [(ME, 2026)] and drawn == [(ME, 8)]
    w = adv.view_for(ME)["windows"][7]
    assert w["kind"] == "museum" and w["exhibit"]["date"] == "11 July 2026" and w["exhibit"]["channel"] == "general"
    assert "content" not in w["exhibit"]
    again = _run(adv.open_door(_client(guild), ME, 8))
    assert again["outcome"] == "already" and again["text"] == r["text"] and found == [(ME, 2026)] and paid == []


def test_museum_with_nothing_to_hang_says_so_and_pays_nothing(adv, monkeypatch):
    guild, paid, found, drawn = _museum_setup(adv, monkeypatch, exhibit=False)
    r = _run(adv.open_door(_client(guild), ME, 8))
    assert r["outcome"] == "opened" and paid == [] and drawn == [] and r["data"] == {"empty": True}
    assert "found no message with a reaction" in r["text"] and "UKPence" not in r["text"]
    w = adv.view_for(ME)["windows"][7]
    assert w["kind"] == "museum" and w["empty"] is True and "exhibit" not in w and "fallback" not in w
    again = _run(adv.open_door(_client(guild), ME, 8))
    assert again["outcome"] == "already" and again["text"] == r["text"] and paid == [] and len(found) == 1


def test_museum_test_mode_shows_it_and_pays_nothing(adv, monkeypatch):
    guild, paid, found, drawn = _museum_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), ME, 8))
    assert r["test"] and "66 reactions" in r["text"] and "Test mode" in r["text"] and paid == [] and drawn
    guild, paid, found, drawn = _museum_setup(adv, monkeypatch, live=False, exhibit=False)
    adv.save_state({})
    r = _run(adv.open_door(_client(guild), ME, 8))
    assert paid == [] and "found no message with a reaction" in r["text"] and r["data"] == {"empty": True}


class _PicReq(_Req):
    def __init__(self, app, uid, day):
        super().__init__(app, uid)
        self.match_info = {"day": str(day)}


def test_api_museum_picture(adv, monkeypatch):
    from lib.activities import advent_web
    from lib.features import advent_museum
    guild, paid, found, drawn = _museum_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild, allowed=(ME, OTHER))

    async def render(client, uid, ex, day=8):
        return b"\x89PNG " + str(ex["message_id"]).encode()

    monkeypatch.setattr(advent_museum, "render_png", render)
    status, _ = _call(advent_web.museum, _PicReq(app, ME, 8))
    assert status == 404                                           # not opened yet
    status, body = _call(advent_web.open_window, _Req(app, ME, {"day": 8}))
    assert status == 200 and body["result"]["kind"] == "museum"
    resp = _run(advent_web.museum(_PicReq(app, ME, 8)))
    assert resp.status == 200 and resp.content_type == "image/png" and resp.body.startswith(b"\x89PNG")
    assert _call(advent_web.museum, _PicReq(app, OTHER, 8))[0] == 404     # someone else's door
    assert _call(advent_web.museum, _PicReq(app, ME, 9))[0] == 404

    async def broken(*a, **k):
        raise RuntimeError("chrome")

    monkeypatch.setattr(advent_museum, "render_png", broken)
    assert _call(advent_web.museum, _PicReq(app, ME, 8))[0] == 503


def test_stats_counts_framed_messages(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {8: "museum"})
    state = {"opens": {"1": {"8": 0}, "2": {"8": 0}, "3": {"8": 77}},
             "rewards": {"1": {"8": {"kind": "museum", "exhibit": {"message_id": 1}}},
                         "2": {"8": {"kind": "museum", "exhibit": {"message_id": 2}}},
                         "3": {"8": {"kind": "museum", "fallback": 77}}}}
    s = st.day_stats(state, 8)
    assert s["framed"] == 2 and s["paid"] == 77 and s["fallbacks"] == 1
    text = st.stats_text(s, {})
    assert "most-reacted message" in text and "**2** messages hung in the gallery" in text and "77 UKPence" in text


def test_the_note_shows_a_server_emoji_as_the_emoji_itself(am):
    top = {"emoji": "alexjonesconcern", "id": 1147094562255405076, "animated": False, "n": 7}
    seen = 0
    for mid in range(1392000000000000000, 1392000000000000300):
        ex = {"message_id": mid, "channel_id": 1, "ts": 1783791780, "total": 9, "content": "who did that in the kitchen",
              "attachments": [], "emojis": [top, {"emoji": "\U0001F602", "id": None, "animated": False, "n": 2}]}
        html = am.note_html(ex)
        if ":alexjonesconcern:" in am.curator_note(ex):
            seen += 1
            assert 'src="https://cdn.discordapp.com/emojis/1147094562255405076.png' in html
            assert html.count(":alexjonesconcern:") == 1
    assert seen
