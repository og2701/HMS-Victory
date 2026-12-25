"""Holiday colours for staff, boosters and VIP: which holiday is on when, that every holiday covers the right roles,
and that a run only edits roles whose colours are off, stays out of the way with the flag off, and puts the usual
colours back."""

import asyncio
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("OPENAI_TOKEN", "mock-token")

import pytest  # noqa: E402

import config  # noqa: E402
from lib.features import holiday_role_colours as H  # noqa: E402


class Colour:
    def __init__(self, value):
        self.value = value


class Role:
    def __init__(self, role_id, primary, secondary, edits):
        self.id, self.name, self._edits = role_id, str(role_id), edits
        self.colour, self.secondary_colour = Colour(primary), (Colour(secondary) if secondary is not None else None)

    async def edit(self, colour, secondary_colour, reason):
        self._edits.append((self.id, colour.value, secondary_colour and secondary_colour.value, reason))
        self.colour, self.secondary_colour = colour, secondary_colour


class Channel:
    def __init__(self):
        self.sent = []

    async def send(self, text, **_):
        self.sent.append(text)


class Guild:
    def __init__(self):
        self.edits, self.log, self.cabinet = [], Channel(), Channel()
        self.roles = {rid: Role(rid, H._hex(H.NORMAL[k][0]), H._hex(H.NORMAL[k][1]), self.edits)
                      for k, (rid, _) in H.ROLES.items()}

    def get_role(self, rid):
        return self.roles.get(rid)

    def get_channel(self, cid):
        return {config.CHANNELS.BOT_USAGE_LOG: self.log, config.CHANNELS.CABINET: self.cabinet}.get(cid)


class Client:
    def __init__(self, guild):
        self.guild = guild

    def get_guild(self, _):
        return self.guild


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "STATE", str(tmp_path / "holiday_role_colours.json"))
    monkeypatch.setattr(H, "PAUSE", 0)


def run(guild, day, enabled):
    return asyncio.run(H.apply_holiday_role_colours(Client(guild), dt.date(*day), enabled))


def test_goes_live_on_christmas_morning():
    assert config.HOLIDAY_ROLE_COLOURS_ENABLED is True and config.SEASONAL_RANK_COLOURS_ENABLED is True
    assert H.go_live_at() == H.UK.localize(dt.datetime(2026, 12, 25))
    assert not H.go_live_reached(H.UK.localize(dt.datetime(2026, 12, 24, 23, 59, 59)))
    assert H.go_live_reached(H.UK.localize(dt.datetime(2026, 12, 25)))


def test_before_go_live_a_default_run_does_nothing(monkeypatch):
    monkeypatch.setattr(H, "go_live_reached", lambda now=None: False)
    g = Guild()
    assert asyncio.run(H.apply_holiday_role_colours(Client(g), dt.date(2026, 12, 20))) is None and g.edits == []
    monkeypatch.setattr(H, "go_live_reached", lambda now=None: True)
    assert asyncio.run(H.apply_holiday_role_colours(Client(g), dt.date(2026, 12, 20)))[0] == ["christmas"]


def test_easter_dates():
    assert H.easter_sunday(2026) == dt.date(2026, 4, 5)
    assert H.easter_sunday(2027) == dt.date(2027, 3, 28)
    assert H.easter_sunday(2038) == dt.date(2038, 4, 25)
    assert H.active_holidays(dt.date(2027, 3, 26)) == ["easter"]   # Good Friday
    assert H.active_holidays(dt.date(2027, 3, 29)) == ["easter"]   # Easter Monday
    assert H.active_holidays(dt.date(2027, 3, 30)) == []


def test_windows():
    on = lambda *d: H.active_holidays(dt.date(*d))  # noqa: E731
    assert on(2026, 10, 23) == [] and on(2026, 10, 24) == on(2026, 11, 2) == ["halloween"]
    assert on(2026, 11, 3) == [] and on(2026, 11, 5) == ["bonfire"]
    assert on(2026, 11, 30) == ["st_andrews"]
    assert on(2026, 12, 17) == [] and on(2026, 12, 18) == on(2026, 12, 27) == ["christmas"] and on(2026, 12, 28) == []
    assert on(2026, 12, 31) == on(2027, 1, 2) == ["new_year"]
    assert on(2027, 1, 3) == []
    assert on(2027, 2, 12) == on(2027, 2, 15) == ["valentines"]
    assert on(2027, 3, 1) == ["st_davids"] and on(2027, 4, 23) == ["st_georges"]
    assert on(2026, 11, 11) == []


def test_every_holiday_covers_known_roles():
    for h in H.HOLIDAYS:
        assert set(h["colours"]) <= set(H.ROLES), h["key"]
        if h["key"] in ("halloween", "christmas", "easter"):
            assert set(h["colours"]) == set(H.ROLES), h["key"]
        else:
            assert set(h["colours"]) == set(H.BOOSTER_VIP), h["key"]
    assert set(H.NORMAL) == set(H.ROLES)


def test_booster_day_wins_inside_easter_week_staff_keep_easter():
    plan = H.plan_for(dt.date(2038, 4, 23))  # St George's inside Easter 2038
    assert plan["booster"][1] == "st_georges" and plan["vip"][1] == "st_georges"
    assert plan["cabinet"][1] == "easter"


def test_flag_off_does_nothing():
    g = Guild()
    assert run(g, (2026, 12, 5), False) is None
    assert g.edits == []


def test_christmas_then_back_to_normal():
    g = Guild()
    holidays, changed, failed = run(g, (2026, 12, 18), True)
    assert holidays == ["christmas"] and changed == len(H.ROLES) and failed == 0
    pcso = g.roles[H.ROLES["pcso"][0]]
    assert pcso.colour.value == 0x38E54D and pcso.secondary_colour.value == 0x21A835
    bf = g.roles[H.ROLES["border_force"][0]]
    assert bf.colour.value == 0x5646FF and bf.secondary_colour.value == 0xF6C4FF  # Hadidas, 25 Dec 2026
    assert g.cabinet.sent == ["🎄 Christmas role colours are on"]
    assert run(g, (2026, 12, 19), True)[1] == 0          # same day colours again: no edits
    _, changed, _ = run(g, (2026, 12, 28), True)        # Christmas over: everyone back to normal
    assert changed == len(H.ROLES)
    assert g.roles[H.ROLES["border_force"][0]].secondary_colour is None
    _, changed, _ = run(g, (2026, 12, 31), True)        # New Year: boosters, VIP, Honourary Brit
    assert changed == 3 and g.cabinet.sent[-1] == "🎆 New Year role colours are on"
    _, changed, _ = run(g, (2027, 1, 3), True)
    assert changed == 3 and g.cabinet.sent[-1].startswith("🎨")


def test_turning_off_mid_holiday_restores_once():
    g = Guild()
    run(g, (2026, 10, 28), True)
    holidays, changed, _ = run(g, (2026, 10, 29), False)
    assert holidays == [] and changed == len(H.ROLES)
    for k, (rid, _) in H.ROLES.items():
        assert g.roles[rid].colour.value == H._hex(H.NORMAL[k][0])
    assert run(g, (2026, 10, 30), False) is None


def test_solid_holiday_colours_get_a_subtle_second_colour():
    assert H.shine("#FF2E55") == "#FF5C7A"
    plan = H.plan_for(dt.date(2026, 10, 31))
    (p, s), src = plan["turing"]
    assert src == "halloween" and p == "#7CFF6B" and s == H.shine("#7CFF6B")
    assert plan["border_force"] == (("#3D7BFF", "#C5B2BC"), "halloween")  # Hadidas, 11 Nov 2026
    assert H.plan_for(dt.date(2026, 12, 20))["border_force"] == (("#5646FF", "#F6C4FF"), "christmas")
    assert all(colours[1] for colours, src in plan.values() if src)
    assert H.plan_for(dt.date(2026, 11, 11))["border_force"] == (H.NORMAL["border_force"], None)  # normal days untouched


def test_deputies_follow_their_ministry_on_holidays():
    for h in ("halloween", "christmas", "easter"):
        hol = H.HOLIDAY_BY_KEY[h]["colours"]
        for dep, minister in H.DEPUTY_OF.items():
            accent = hol[minister][1] or hol[minister][0]
            assert hol[dep] == (accent, H.dull(hol["cabinet"][0]))
    assert H.HOLIDAY_BY_KEY["halloween"]["colours"]["dep_moderation"][0] == "#2F6BFF"
    assert H.dull("#FFFFFF") == "#E6E6E6"
    for d in ("new_year", "bonfire"):  # booster/VIP days leave them alone
        assert not set(H.DEPUTY_OF) & set(H.HOLIDAY_BY_KEY[d]["colours"])


def test_honourary_brit_matches_booster_on_holidays_only():
    for h in H.HOLIDAYS:
        assert h["colours"]["honourary"] == h["colours"]["booster"], h["key"]
    assert H.plan_for(dt.date(2027, 1, 20))["honourary"] == (("#AB00BE", "#FFDBDC"), None)


def test_honourary_brit_wears_pigs_in_blankets_in_autumn_except_on_holidays():
    pigs = (("#C8553D", "#F2C46B"), None)
    for day in ((2027, 9, 1), (2027, 10, 1), (2027, 11, 3), (2027, 11, 29)):
        assert H.plan_for(dt.date(*day))["honourary"] == pigs
    for day in ((2027, 8, 31), (2027, 12, 1)):
        assert H.plan_for(dt.date(*day))["honourary"] == (H.NORMAL["honourary"], None)
    for day in ((2027, 10, 31), (2027, 11, 5), (2027, 11, 30)):
        plan = H.plan_for(dt.date(*day))
        assert plan["honourary"] == plan["booster"] and plan["honourary"][1]


def test_christmas_moderation_colours():
    plan = H.plan_for(dt.date(2027, 12, 25))
    assert plan["moderation"][0] == ("#C47D3B", "#5646FF")
    assert plan["dep_moderation"][0] == ("#5646FF", "#98714E")
