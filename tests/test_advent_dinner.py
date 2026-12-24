"""Advent door 25, Christmas dinner (lib/features/advent_dinner.py): who's sat where, what they brought, the picture
and its caching, test mode, and the activity's API."""

import base64
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from tests.test_advent import _Guild, _Member, _Req, _api, _call, _run, adv  # noqa: F401 (adv is the fixture)


class _Asset:
    def __init__(self, url, colour=(200, 40, 40), fails=False):
        self.url, self.colour, self.fails, self.reads = url, colour, fails, 0

    def replace(self, **kw):
        return self

    async def read(self):
        self.reads += 1
        if self.fails:
            raise OSError("cdn")
        buf = io.BytesIO()
        Image.new("RGB", (128, 128), self.colour).save(buf, format="PNG")
        return buf.getvalue()


@pytest.fixture
def dinner(adv, monkeypatch):  # noqa: F811
    import config
    from lib.features import advent_dinner as dn
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {25: "dinner"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    monkeypatch.setattr(config, "ADVENT_BADGE_RULE", "none")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 25)
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    from lib.features import advent_dinner_live as live
    for cache in (dn._faces, dn._shared, dn._viewers, live._latest):
        cache.clear()
    guild = _Guild(1)
    for uid in (42, 7, 8, 9, 10):
        guild.members[uid] = _Member(uid)
        guild.members[uid].display_avatar = _Asset(f"a{uid}")
    guild.me = SimpleNamespace(id=1, display_avatar=_Asset("vic"))
    client = SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda c: None, user=guild.me)
    return SimpleNamespace(dn=dn, guild=guild, client=client, paid=paid, adv=adv)


def _tag_colour(png, dn, seat):
    """The colour of the place card at this chair: just inside its bottom or top left-hand corner region."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    x, y, up = dn._tag_spot(seat)
    return img.getpixel((x * dn.SCALE, (y - 1 if up else y + 1) * dn.SCALE))


def test_dinner_is_door_25():
    import config
    from lib.features import advent, advent_stats
    assert config.ADVENT_DOOR_REWARDS[25] == "dinner" and advent.door_kind(25) == "dinner"
    assert "dinner" in advent_stats.KIND_LABELS


def test_chairs_are_distinct_and_never_move():
    from lib.features import advent_dinner as dn
    everyone = dn.seats(dn.MAX_TABLES)
    assert len({(s["table"], s["side"], s["x"]) for s in everyone}) == len(everyone) == dn.CAPACITY == 18 + 20 * 7
    assert not any(s["table"] == 0 and s["side"] == "back" and s["x"] == dn.W // 2 for s in everyone)   # Vic's
    for n in (1, 2, 5):
        assert dn.seats(n) == everyone[:len(dn.seats(n))]
    assert all(dn.TAG_W // 2 < s["x"] < dn.W - dn.TAG_W // 2 for s in everyone)


@pytest.mark.parametrize("n,tables", [(0, 1), (1, 1), (18, 1), (19, 2), (38, 2), (39, 3), (5000, 8)])
def test_another_table_when_the_last_chair_goes(n, tables):
    from lib.features import advent_dinner as dn
    assert dn.tables_for(n) == tables


def _december(dinner, opens):
    live = dinner.adv.load_state("live")
    live["opens"] = {str(u): {str(d): 0 for d in days} for u, days in opens.items()}
    dinner.adv.save_state(live, "live")


def _ids(dinner):
    return [p and p["id"] for p in dinner.dn.guests(dinner.client, 25)]


def test_everyone_who_opened_a_window_this_month_has_a_seat(dinner):
    dinner.guild.members[99] = _Member(99, bot=True)
    _december(dinner, {7: [3], 8: [2, 3, 4], 9: [1], 99: [5], 555: [1, 2]})      # 99 is a bot, 555 left
    r = _run(dinner.adv.open_door(dinner.client, 8, 25))
    assert r["outcome"] == "opened" and r["kind"] == "dinner" and r["amount"] == 0 and dinner.paid == []
    assert _ids(dinner) == [8, 9, 7]                                         # most windows first, then earliest
    assert (r["data"]["table"], r["data"]["dish"], r["data"]["guests"]) == ("the good table", "the roast potatoes", 3)
    assert all(0 < f < 1 for f in r["data"]["at"])
    assert "the good table" in r["text"] and "the roast potatoes" in r["text"]
    new = _run(dinner.adv.open_door(dinner.client, 42, 25))                  # their first window all month
    assert _ids(dinner) == [8, 9, 7, 42] and new["data"]["dish"] == "the gravy"
    _run(dinner.adv.open_door(dinner.client, 7, 25))                         # already on the list: nothing moves
    again = _run(dinner.adv.open_door(dinner.client, 8, 25))
    assert again["outcome"] == "already" and _ids(dinner) == [8, 9, 7, 42]
    w = {x["day"]: x for x in dinner.adv.view_for(7)["windows"]}[25]
    assert (w["kind"], w["table"], w["dish"], w["guests"]) == ("dinner", "the good table", "the sprouts", 4)


def test_someone_leaving_the_server_leaves_an_empty_chair(dinner):
    _december(dinner, {42: [1, 2, 3], 7: [1, 2], 9: [1]})
    _run(dinner.adv.open_door(dinner.client, 9, 25))
    del dinner.guild.members[7]
    assert _ids(dinner) == [42, None, 9]
    assert dinner.dn.view(9, 25)["dish"] == "the sprouts"                     # nobody shuffles up
    assert _run(dinner.dn.render_png(dinner.client, 9, 25)).startswith(b"\x89PNG")


def test_test_mode_leaves_the_live_calendar_alone(dinner, monkeypatch):
    import config
    _december(dinner, {7: [3]})
    before = dinner.adv.load_state("live")
    monkeypatch.setattr(config, "ADVENT_MODE", "test")
    r = _run(dinner.adv.open_door(dinner.client, 42, 25))
    assert r["outcome"] == "opened" and r["data"]["guests"] == 2 and "Test mode" in r["text"]
    assert _ids(dinner) == [7, 42]
    assert dinner.adv.load_state("live") == before


def test_names_on_place_cards():
    from lib.features import advent_dinner as dn
    who = lambda shown, user="user.name": dn.guest_name(SimpleNamespace(display_name=shown, name=user))
    assert who("Rin \U0001f427\U0001f98c") == "Rin"
    assert who(".") == "user.name" and who("\U0001f384\U0001f384") == "user.name"
    assert who("\u0645\u0631\u062d\u0628\u0627") == "user.name"                 # nothing the pixel face can draw
    assert who("\u041a\u0438\u0440\u0430") == "\u041a\u0438\u0440\u0430"
    assert dn.tag_lines("zu") == ["zu"]
    assert dn.tag_lines("HadiHolidays") == ["Hadi", "Holidays"]
    assert dn.tag_lines("oggers vic fabricat") == ["oggers vic", "fabricat"]
    for name in ("W" * 32, "a very long name with spaces", "Supercalifragilistic", "x" * 32, "i_i_i_i_i_i_i_i_i_i_i_i"):
        lines = dn.tag_lines(name)
        assert 1 <= len(lines) <= 2 and all(dn.text_width(s, "tiny", 8) <= dn.TAG_W - 4 for s in lines)


def test_dishes_repeat_as_more_of_the_same():
    from lib.features import advent_dinner as dn
    n = len(dn.DISHES)
    assert len({dn.dish_name(i) for i in range(n)}) == n
    assert dn.dish_name(n) == "more roast potatoes"
    assert all(dn.dish_name(i).startswith("more ") and " the " not in dn.dish_name(i) for i in range(n, 2 * n))


@pytest.mark.parametrize("n", [0, 1, 18, 19, 60, 158, 200])
def test_draws_any_number_of_guests(n):
    from lib.features import advent_dinner as dn
    people = [{"id": i, "name": f"Member {i}", "face": None} for i in range(n)]
    img = dn.draw(people, None, 2026)
    assert img.size == (dn.W, dn.TOP + (dn.tables_for(n) - 1) * dn.TABLE_H + dn.FOOT)
    if n > dn.CAPACITY:
        assert "table" not in dn.seating([p["id"] for p in people], n - 1)     # in the kitchen


def test_picture_is_shared_and_marks_only_the_viewer(dinner, monkeypatch):
    dn, draws = dinner.dn, []
    real = dn.draw
    monkeypatch.setattr(dn, "draw", lambda *a, **k: draws.append(1) or real(*a, **k))
    for uid in (42, 7):
        _run(dinner.adv.open_door(dinner.client, uid, 25))
    a, b = _run(dn.render_png(dinner.client, 42, 25)), _run(dn.render_png(dinner.client, 7, 25))
    assert len(draws) == 1 and dinner.guild.members[7].display_avatar.reads == 1
    first, second = dn.seats(1)[:2]
    assert _tag_colour(a, dn, first) == dn.MARKER and _tag_colour(a, dn, second) == dn.CARD
    assert _tag_colour(b, dn, first) == dn.CARD and _tag_colour(b, dn, second) == dn.MARKER
    _run(dinner.adv.open_door(dinner.client, 8, 25))                          # someone new sits down: drawn again
    _run(dn.render_png(dinner.client, 42, 25))
    assert len(draws) == 2 and dinner.guild.members[7].display_avatar.reads == 1


def test_a_picture_that_wont_load_is_tried_again(dinner):
    asset = dinner.guild.members[42].display_avatar
    asset.fails = True
    _run(dinner.adv.open_door(dinner.client, 42, 25))
    assert _run(dinner.dn.render_png(dinner.client, 42, 25)).startswith(b"\x89PNG")
    asset.fails = False
    _run(dinner.dn.render_png(dinner.client, 42, 25))
    _run(dinner.dn.render_png(dinner.client, 42, 25))
    assert asset.reads == 2


def test_api_picture(dinner, monkeypatch):
    from lib.activities import advent_web
    app = _api(dinner.adv, monkeypatch, dinner.guild, allowed=(42, 7))

    class _PicReq(_Req):
        def __init__(self, uid, day):
            super().__init__(app, uid)
            self.match_info = {"day": str(day)}

    async def render(client, uid, day):
        return b"\x89PNG " + str(uid).encode()

    monkeypatch.setattr(dinner.dn, "render_png", render)
    assert _call(advent_web.dinner, _PicReq(42, 25))[0] == 404                # not opened yet
    status, body = _call(advent_web.open_window, _Req(app, 42, {"day": 25}))
    assert status == 200 and body["result"]["kind"] == "dinner"
    resp = _run(advent_web.dinner(_PicReq(42, 25)))
    assert resp.status == 200 and resp.content_type == "image/png" and resp.body == b"\x89PNG 42"
    assert _call(advent_web.dinner, _PicReq(7, 25))[0] == 404                 # hasn't opened theirs

    async def broken(*a):
        raise RuntimeError("pillow")

    monkeypatch.setattr(dinner.dn, "render_png", broken)
    assert _call(advent_web.dinner, _PicReq(42, 25))[0] == 503


def test_live_dinner_has_a_part_for_everything(dinner):
    from lib.features import advent_dinner_live as live
    dn, face = dinner.dn, Image.new("RGB", (28, 28), (90, 120, 200))
    for n in (1, 19, dn.CAPACITY + 3):
        s = live.scene([{"id": i, "name": f"Zoë {i}", "face": face} for i in range(n)], face, 2026)
        assert (s["w"], s["h"]) == (dn.W, dn._height(dn.tables_for(n))) and len(s["tables"]) == dn.tables_for(n)
        assert len(s["guests"]) == min(n, dn.CAPACITY) and s["more"] == max(0, n - dn.CAPACITY)
        sheet = Image.open(io.BytesIO(base64.b64decode(s["sheet"].split(",")[1])))
        assert all(x >= 0 and x + w <= sheet.width and y + h <= sheet.height for x, y, w, h in s["at"].values())
        for g in s["guests"]:
            assert {g["head"], g["body"], f"crown{g['crown']}", f"dish{g['dish']}"} <= set(s["at"])
            assert all(f"ch{ord(ch)}" in s["at"] and ch in s["adv"] for ch in "".join(g["tag"]))


def _people_file(text):
    import os
    from lib.features import advent_dinner_props as props
    os.makedirs(os.path.dirname(props.path()), exist_ok=True)
    with open(props.path(), "w", encoding="utf-8") as f:
        f.write(text)


def test_live_dinner_gives_people_their_own_lines(dinner):
    import json
    from lib.features import advent_dinner_live as live
    lines = {"name": "x", "eat": ["Mmm ¬_¬"], "say": ["hi"], "re": ["£5"], "tap": ["yo"], "hit": "ow", "acts": [{"do": "cat", "w": "black"}]}
    _people_file(json.dumps({"people": {"42": lines, "999": lines}, "pairs": [
        [42, 7, ["a", "b"], None], [7, 0, ["to Vic", "é"], [1, {"do": "wave"}]], [42, 999, ["not here", "no"], None]]}))
    people = [{"id": 7, "name": "Seven", "face": None}, None, {"id": 42, "name": "Fortytwo", "face": None}]
    s = live.scene(people, None, 2026)
    assert "who" not in s["guests"][0] and "who" not in s["guests"][1]
    assert s["guests"][2]["who"] == {k: v for k, v in lines.items() if k != "name"}
    assert s["pairs"] == [[2, 0, ["a", "b"], None], [0, -1, ["to Vic", "é"], [1, {"do": "wave"}]]]
    assert all(f"ch{ord(c)}" in s["at"] for c in "¬_£é") and "catsit.black" in s["at"]


@pytest.mark.parametrize("text", [None, "not json", "[]", '{"people": {"42": {}}}'])
def test_live_dinner_without_peoples_lines_is_ordinary_dinner_talk(dinner, text):
    from lib.features import advent_dinner_live as live
    if text is not None:
        _people_file(text)
    s = live.scene([{"id": 42, "name": "x", "face": None}], None, 2026)
    assert s["pairs"] == [] and "who" not in s["guests"][0] and "mug" in s["at"]


def test_live_dinner_marks_the_viewer_and_keeps_empty_chairs(dinner, monkeypatch):
    from lib.features import advent_dinner_live as live
    made, real = [], live.scene
    monkeypatch.setattr(live, "scene", lambda *a, **k: made.append(1) or real(*a, **k))
    for uid in (42, 7, 8):
        _run(dinner.adv.open_door(dinner.client, uid, 25))
    a, b = _run(live.render(dinner.client, 42, 25)), _run(live.render(dinner.client, 7, 25))
    assert (a["me"], b["me"], len(made)) == (0, 1, 1) and dinner.guild.members[7].display_avatar.reads == 1
    assert "id" not in a["guests"][0]
    del dinner.guild.members[7]
    c = _run(live.render(dinner.client, 8, 25))
    assert c["me"] == 2 and "head" not in c["guests"][1] and len(made) == 2


def test_api_live_dinner(dinner, monkeypatch):
    from lib.activities import advent_web
    from lib.features import advent_dinner_live as live
    app = _api(dinner.adv, monkeypatch, dinner.guild)
    req = _Req(app, 42)
    req.match_info = {"day": "25"}
    assert _call(advent_web.dinner_live, req)[0] == 404
    _call(advent_web.open_window, _Req(app, 42, {"day": 25}))
    monkeypatch.setattr(live, "render", lambda client, uid, day: _result({"me": uid}))
    assert _call(advent_web.dinner_live, req) == (200, {"me": 42})
    monkeypatch.setattr(live, "render", lambda *a: 1 / 0)
    assert _call(advent_web.dinner_live, req)[0] == 503


async def _result(x):
    return x


def test_stats(dinner):
    from lib.features import advent_stats
    for uid in (42, 7):
        _run(dinner.adv.open_door(dinner.client, uid, 25))
    text = advent_stats.stats_text(advent_stats.day_stats(dinner.adv.load_state("live"), 25), {})
    assert "**2** came to Christmas dinner" in text
