"""Advent calendar: the prize distribution, the one-window-a-day rules, the badge rule,
test mode paying nothing, the grid's 25 buttons, the door rewards (Holly and Ivy, gifts, Vic passes, the server
banner, Shutcoins or UKPence),
who's let in, and the activity's API."""

import asyncio
import datetime as dt
import os
import random
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UK = pytz.timezone("Europe/London")


@pytest.fixture
def adv(monkeypatch, tmp_path):
    import config
    from lib.features import advent

    monkeypatch.setattr(config, "ADVENT_ENABLED", True)
    monkeypatch.setattr(config, "ADVENT_MODE", "test")
    monkeypatch.setattr(config, "ADVENT_DIR", str(tmp_path / "advent"))
    monkeypatch.setattr(config, "ADVENT_FIRST_DAY", 1)
    monkeypatch.setattr(config, "ADVENT_BADGE_RULE", "all")
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {})       # plain UKP doors unless a test says otherwise
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [])
    monkeypatch.setattr(config, "ADVENT_POST_GRID", False)
    monkeypatch.setattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 0)
    monkeypatch.setattr(config, "ADVENT_FESTIVE_ROLES", {})       # every holly_ivy door uses ADVENT_HOLLY_IVY_ROLE
    return advent


# --- prizes -----------------------------------------------------------------

def test_prizes_stay_in_range_and_hit_both_ends(adv):
    rng = random.Random(1)
    prizes = [adv.draw_prize(rng) for _ in range(50_000)]
    assert min(prizes) == 50 and max(prizes) == 100
    assert all(isinstance(p, int) and 50 <= p <= 100 for p in prizes)


def test_prize_mean(adv):
    rng = random.Random(2)
    n = 50_000
    mean = sum(adv.draw_prize(rng) for _ in range(n)) / n
    assert 74 < mean < 76
    assert abs(mean - adv.expected_prize()) < 1.0


# --- the day ----------------------------------------------------------------

@pytest.mark.parametrize("when,day", [
    (UK.localize(dt.datetime(2026, 11, 30, 23, 59)), 0),
    (UK.localize(dt.datetime(2026, 12, 1, 0, 0)), 1),
    (UK.localize(dt.datetime(2026, 12, 13, 12, 0)), 13),
    (UK.localize(dt.datetime(2026, 12, 25, 23, 59)), 25),
    (UK.localize(dt.datetime(2026, 12, 26, 0, 0)), 26),
    (UK.localize(dt.datetime(2027, 1, 3, 9, 0)), 26),
    (UK.localize(dt.datetime(2025, 12, 5, 9, 0)), 0),
])
def test_calendar_day_by_uk_clock(adv, when, day):
    assert adv.calendar_day(when, 2026) == day


def test_day_turns_at_uk_midnight_not_utc(adv):
    # 23:30 UTC on 1 Dec is still 1 Dec in the UK in winter (GMT), so check against UTC input.
    assert adv.calendar_day(dt.datetime(2026, 12, 1, 23, 30, tzinfo=dt.timezone.utc), 2026) == 1
    assert adv.calendar_day(dt.datetime(2026, 12, 2, 0, 0, 1, tzinfo=dt.timezone.utc), 2026) == 2


# --- opening ----------------------------------------------------------------

def test_only_todays_window_opens(adv):
    state, rng = {}, random.Random(4)
    assert adv.try_open(state, 1, 6, 5, rng) == ("locked", 0)
    assert adv.try_open(state, 1, 4, 5, rng) == ("missed", 0)
    outcome, amount = adv.try_open(state, 1, 5, 5, rng)
    assert outcome == "opened" and 50 <= amount <= 100
    assert adv.opened(state, 1) == {5: amount}


def test_one_open_per_window(adv):
    state, rng = {}, random.Random(5)
    _, first = adv.try_open(state, 1, 3, 3, rng)
    assert adv.try_open(state, 1, 3, 3, rng) == ("already", first)
    assert adv.opened(state, 1) == {3: first}


def test_people_open_independently(adv):
    state, rng = {}, random.Random(6)
    assert adv.try_open(state, 1, 3, 3, rng)[0] == "opened"
    assert adv.try_open(state, 2, 3, 3, rng)[0] == "opened"
    assert set(state["opens"]) == {"1", "2"}


def test_missed_days_stay_shut_next_day(adv):
    state, rng = {}, random.Random(7)
    assert adv.try_open(state, 1, 2, 3, rng) == ("missed", 0)
    assert adv.opened(state, 1) == {}


def test_nothing_opens_before_or_after(adv):
    state, rng = {}, random.Random(8)
    assert adv.try_open(state, 1, 1, 0, rng) == ("locked", 0)
    assert adv.try_open(state, 1, 25, 26, rng) == ("missed", 0)
    assert adv.try_open(state, 1, 26, 26, rng) == ("closed", 0)
    assert adv.try_open(state, 1, 0, 1, rng) == ("closed", 0)


def test_undo_open(adv):
    state, rng = {}, random.Random(9)
    adv.try_open(state, 1, 4, 4, rng)
    adv.undo_open(state, 1, 4)
    assert adv.opened(state, 1) == {}


# --- badge ------------------------------------------------------------------

def _open_days(adv, state, uid, days):
    rng = random.Random(10)
    for d in days:
        assert adv.try_open(state, uid, d, d, rng)[0] == "opened"


def test_badge_needs_every_window(adv):
    state = {}
    _open_days(adv, state, 1, range(1, 26))
    _open_days(adv, state, 2, [d for d in range(1, 26) if d != 12])
    assert adv.badge_due(state, 1, "all", 1)
    assert not adv.badge_due(state, 2, "all", 1)
    assert adv.missing_days(state, 2, 1) == [12]


def test_badge_needs_the_25th(adv):
    state = {}
    _open_days(adv, state, 1, range(1, 25))
    assert not adv.badge_due(state, 1, "all", 1)


def test_badge_late_start_and_christmas_rule(adv):
    state = {}
    _open_days(adv, state, 1, range(3, 26))
    assert not adv.badge_due(state, 1, "all", 1)
    assert adv.badge_due(state, 1, "all", 3)
    _open_days(adv, state, 2, [25])
    assert adv.badge_due(state, 2, "christmas", 1)


def test_no_badge_rule(adv):
    state = {}
    _open_days(adv, state, 1, range(1, 26))
    assert adv.badge_due(state, 1, "all", 1)
    assert not adv.badge_due(state, 1, "none", 1)
    assert not adv.badge_due(state, 1, "none", 2)


# --- state and test mode ----------------------------------------------------

def test_test_and_live_state_are_separate(adv):
    s = adv.load_state()
    s["opens"] = {"1": {"1": 20}}
    adv.save_state(s)
    assert adv.load_state("live")["opens"] == {}
    assert adv.load_state("test")["opens"] == {"1": {"1": 20}}


def test_test_day_only_in_test_mode(adv, monkeypatch):
    import config
    now = UK.localize(dt.datetime(2026, 12, 1, 9, 0))
    assert adv.today_for({"test_day": 17}, now) == 17
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    assert adv.today_for({"test_day": 17}, now) == 1


class _Resp:
    def __init__(self):
        self.deferred = False
        self.sent = []

    async def defer(self, **kw):
        self.deferred = True

    async def send_message(self, *a, **kw):
        self.sent.append((a, kw))


def _interaction(uid=42):
    followup = SimpleNamespace(send=AsyncMock())
    return SimpleNamespace(user=SimpleNamespace(id=uid), response=_Resp(), followup=followup,
                           client=SimpleNamespace())


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_test_mode_pays_nothing(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    monkeypatch.setattr(adv, "make_picture", AsyncMock())
    s = adv.load_state(); s["test_day"] = 4; adv.save_state(s)
    it = _interaction()
    _run(adv.open_window(it, 4))
    assert paid == []
    assert 4 in adv.opened(adv.load_state(), 42)
    embed = it.followup.send.call_args.kwargs["embed"]
    assert "Test mode" in embed.description


def test_live_mode_pays_once(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount, day)) or True)
    monkeypatch.setattr(adv, "make_picture", AsyncMock())
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 9)
    _run(adv.open_window(_interaction(), 9))
    _run(adv.open_window(_interaction(), 9))
    assert len(paid) == 1 and paid[0][0] == 42 and paid[0][2] == 9


def test_live_mode_failed_payment_leaves_window_shut(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    monkeypatch.setattr(adv, "_pay", lambda *a: False)
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 9)
    it = _interaction()
    _run(adv.open_window(it, 9))
    assert adv.opened(adv.load_state("live"), 42) == {}
    assert "couldn't cover" in it.followup.send.call_args.args[0]


def test_test_mode_christmas_says_badge_but_gives_none(adv, monkeypatch):
    monkeypatch.setattr(adv, "make_picture", AsyncMock())
    s = adv.load_state()
    s["opens"] = {"42": {str(d): 5 for d in range(1, 25)}}
    s["test_day"] = 25
    adv.save_state(s)
    it = _interaction()
    _run(adv.open_window(it, 25))
    desc = it.followup.send.call_args.kwargs["embed"].description
    assert "You'd get the Christmas badge" in desc


def test_locked_window_says_no_peeking(adv):
    s = adv.load_state(); s["test_day"] = 2; adv.save_state(s)
    it = _interaction()
    _run(adv.open_window(it, 10))
    assert "No peeking" in it.followup.send.call_args.args[0]


# --- the grid ---------------------------------------------------------------

def test_grid_has_all_25_windows_once(adv):
    assert sorted(adv.GRID_ORDER) == list(range(1, 26))


def test_grid_view_marks_today(adv):
    import discord

    async def build():
        return adv.CalendarView(today=7)

    view = _run(build())
    buttons = [getattr(c, "item", c) for c in view.walk_children()]
    buttons = [b for b in buttons if isinstance(b, discord.ui.Button)]
    assert len(buttons) == 25
    green = [b for b in buttons if b.style == discord.ButtonStyle.success]
    assert [b.label for b in green] == ["7"]
    assert len({b.custom_id for b in buttons}) == 25


def test_writer_output_parsing(adv):
    assert adv._parse_writer('```json\n{"scene": "a snowman", "caption": "hi @everyone"}\n```') == \
        ("a snowman", "hi @​everyone")
    assert adv._parse_writer("nope") is None
    assert adv._parse_writer('{"scene": ""}') is None


# --- door rewards -----------------------------------------------------------

def test_reward_table_in_config_is_valid():
    import config
    from lib.features import advent
    table = config.ADVENT_DOOR_REWARDS
    assert table[1] == "ukp" and table[2] == "holly_ivy" and table[3] == "ukp" and table[4] == "gift"
    assert table[6] == "vic_pass" and table[10] == "holly_ivy"
    assert table[5] == "banner" and advent.door_kind(7) == "gift" and advent.door_kind(11) == "choice" and table[8] == "museum"
    assert table[9] == "gift_shutcoins" and config.ADVENT_GIFT_SHUTCOINS == (1, 5)
    assert config.ADVENT_FESTIVE_ROLES == {2: 1577398677842960444, 10: 1578365168763801620, 20: 1578365169732558889}
    assert config.ADVENT_FESTIVE_ROLES[2] == config.ADVENT_HOLLY_IVY_ROLE      # door 2's role is unchanged
    assert config.ADVENT_VIC_PASS_CHANNEL == config.CHANNELS.GENERAL == 959493057076666380
    assert all(1 <= d <= 25 for d in table) and all(k in advent.DOOR_KINDS for k in table.values())
    # a festive role given before the holiday colours (18 Dec) has to be off before they start
    for d, k in table.items():
        if k == "holly_ivy" and d < 18:
            assert d + config.ADVENT_HOLLY_IVY_DAYS < 18
    assert table[10] == "holly_ivy" and table[20] == "holly_ivy" and set(config.ADVENT_FESTIVE_ROLES) == {2, 10, 20}


def test_door_kind_defaults_to_ukp(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {2: "holly_ivy", 4: "gift", 6: "nonsense"})
    assert adv.door_kind(2) == "holly_ivy" and adv.door_kind(4) == "gift"
    assert adv.door_kind(6) == "ukp" and adv.door_kind(9) == "ukp"


def test_gift_rolls_a_prize_and_holly_rolls_none(adv):
    state, rng = {}, random.Random(12)
    _, gift = adv.try_open(state, 1, 4, 4, rng, "gift")
    _, holly = adv.try_open(state, 2, 4, 4, rng, "holly_ivy")
    assert 50 <= gift <= 100 and holly == 0
    assert adv.reward_of(state, 1, 4)["kind"] == "gift" and adv.reward_of(state, 2, 4)["kind"] == "holly_ivy"
    assert adv.reward_of(state, 3, 4) == {"kind": "ukp"}
    adv.undo_open(state, 1, 4)
    assert adv.reward_of(state, 1, 4) == {"kind": "ukp"}


def test_holly_expiry_two_days_and_before_the_18th(adv):
    now = UK.localize(dt.datetime(2026, 12, 2, 12, 0))
    assert adv.holly_expiry(now, 2026) == now + dt.timedelta(days=2)
    late = UK.localize(dt.datetime(2026, 12, 17, 9, 0))
    end = adv.holly_expiry(late, 2026)
    assert end < UK.localize(dt.datetime(2026, 12, 18)) and end > late
    # door 20 (Tinsel) is after the holiday colours start, so it just gets its two days
    tinsel = UK.localize(dt.datetime(2026, 12, 20, 9, 0))
    assert adv.holly_expiry(tinsel, 2026, 20) == tinsel + dt.timedelta(days=2)
    assert adv.holly_expiry(late, 2026, 10) == end


def test_candy_cane_lasts_24_hours_from_opening(adv):
    import config
    assert config.ADVENT_FESTIVE_ROLE_HOURS == {10: 24}
    opened = UK.localize(dt.datetime(2026, 12, 10, 0, 5))
    assert adv.holly_expiry(opened, 2026, 10) == opened + dt.timedelta(hours=24)
    late = UK.localize(dt.datetime(2026, 12, 10, 21, 30))
    assert adv.holly_expiry(late, 2026, 10) == late + dt.timedelta(hours=24)
    assert adv.festive_words(10) == "24 hours" and adv.festive_words(2) == "2 days"
    # the other festive doors keep their days
    assert adv.holly_expiry(opened, 2026, 2) == opened + dt.timedelta(days=2)


def test_due_expiries(adv):
    state = {}
    adv.add_expiry(state, "role", 100, user_id=1)
    adv.add_expiry(state, "role", 200, user_id=2)
    assert [e["user_id"] for e in adv.due_expiries(state, 150)] == [1]
    assert len(adv.due_expiries(state, 250)) == 2


def test_gift_validation(adv):
    member = SimpleNamespace(id=7, bot=False, guild=object())
    assert adv.gift_error(1, member) is None
    assert "someone else" in adv.gift_error(7, member)
    assert "Bots" in adv.gift_error(1, SimpleNamespace(id=8, bot=True, guild=object()))
    assert adv.gift_error(1, None) == "Pick someone first."
    assert "in the server" in adv.gift_error(1, SimpleNamespace(id=9, bot=False))


# fakes for the live side: a guild with one role and members

class _Member:
    def __init__(self, uid, bot=False):
        self.id, self.bot, self.roles, self.display_name = uid, bot, [], f"m{uid}"
        self.guild = object()
        self.dms = []

    async def send(self, content=None, **kw):
        self.dms.append(content)

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)


class _Guild:
    def __init__(self, role_id):
        self.id = 1
        self.role = SimpleNamespace(id=role_id)
        self.members = {}

    def get_role(self, rid):
        return self.role if rid == self.role.id else None

    def get_member(self, uid):
        return self.members.get(int(uid))


def _client(guild):
    return SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda c: None)


def _holly_setup(adv, monkeypatch, live):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {2: "holly_ivy"})
    monkeypatch.setattr(config, "ADVENT_HOLLY_IVY_ROLE", 555)
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 2)
    guild = _Guild(555)
    guild.members[42] = _Member(42)
    return guild


def test_holly_test_mode_gives_no_role(adv, monkeypatch):
    guild = _holly_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), 42, 2))
    assert r["outcome"] == "opened" and r["kind"] == "holly_ivy" and r["amount"] == 0
    assert "Test mode" in r["text"]
    assert guild.members[42].roles == [] and adv.load_state().get("expiries") == []


def test_holly_live_adds_role_persists_expiry_and_sweep_removes_it(adv, monkeypatch):
    from lib.features import advent_rewards
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _holly_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 2))
    assert r["outcome"] == "opened" and paid == []
    assert guild.members[42].roles == [guild.role]
    # the expiry is in the state file, so a restart (a fresh load) still has it
    expiries = adv.load_state("live")["expiries"]
    assert len(expiries) == 1 and expiries[0]["user_id"] == 42 and expiries[0]["role_id"] == 555
    assert r["data"]["until"] == int(expiries[0]["at"])
    # not due yet: nothing happens
    assert _run(advent_rewards.sweep_expiries(_client(guild), now=expiries[0]["at"] - 60)) == 0
    assert guild.members[42].roles == [guild.role]
    # due: the role comes off and the expiry is gone
    assert _run(advent_rewards.sweep_expiries(_client(guild), now=expiries[0]["at"] + 1)) == 1
    assert guild.members[42].roles == [] and adv.load_state("live")["expiries"] == []


def test_holly_live_failure_falls_back_to_ukp(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount, day)) or True)
    guild = _holly_setup(adv, monkeypatch, live=True)
    guild.role = SimpleNamespace(id=999)           # the role's gone missing
    r = _run(adv.open_door(_client(guild), 42, 2))
    assert len(paid) == 1 and paid[0][0] == 42 and "instead" in r["text"]
    assert adv.opened(adv.load_state("live"), 42)[2] == paid[0][1]


def _gift_setup(adv, monkeypatch, live):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {4: "gift"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 4)
    guild = _Guild(555)
    guild.members[42], guild.members[7] = _Member(42), _Member(7)
    return guild


def test_gift_test_mode_pays_nobody(adv, monkeypatch):
    from lib.economy import economy_manager
    from lib.features import advent_rewards
    paid = []
    monkeypatch.setattr(economy_manager, "add_bb", lambda *a, **k: paid.append(a) or True)
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _gift_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), 42, 4))
    assert r["kind"] == "gift" and r["amount"] >= 1 and r["data"]["to"] is None
    g = _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 4))
    assert g["test"] and g["to"] == "7" and paid == [] and guild.members[7].dms == []


def test_gift_live_pays_the_recipient_once_not_the_opener(adv, monkeypatch):
    from lib.economy import economy_manager
    from lib.features import advent_rewards
    opener_paid, gifts = [], []
    monkeypatch.setattr(adv, "_pay", lambda *a: opener_paid.append(a) or True)
    monkeypatch.setattr(economy_manager, "add_bb", lambda uid, amount, **k: gifts.append((uid, amount)) or True)
    guild = _gift_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 4))
    assert opener_paid == []
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[42], 4))     # not yourself
    _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 4))
    assert gifts == [(7, r["amount"])]
    dm = guild.members[7].dms
    assert len(dm) == 1 and "m42" in dm[0] and f"{r['amount']:,} UKPence" in dm[0]
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 4))      # only once
    assert gifts == [(7, r["amount"])]
    again = _run(adv.open_door(_client(guild), 42, 4))
    assert again["outcome"] == "already" and again["data"]["to"] == "7"


def test_gift_needs_a_gift_door(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _gift_setup(adv, monkeypatch, live=False)
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 4))      # not opened yet


# --- a pass to switch Vic on ---------------------------------------------------

class _PassMember(_Member):
    """Takes a pass DM like Discord would: hands back a message, keeps the text and the view."""

    def __init__(self, uid):
        super().__init__(uid)
        self.views = []
        self.dms_shut = False

    async def send(self, content=None, view=None, **kw):
        if self.dms_shut:
            import discord
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages to this user")
        self.dms.append(content)
        self.views.append(view)
        return SimpleNamespace(id=900 + len(self.dms), channel=SimpleNamespace(id=800))


def _pass_setup(adv, monkeypatch, tmp_path, live):
    import config
    from lib.features import persona_control as pc
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {6: "vic_pass"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 6)
    monkeypatch.setattr(pc, "PASSES_FILE", str(tmp_path / "persona_passes.json"))
    calls = []
    real = pc.give_pass

    async def spy(client, granter, user, channel_id, minutes, **kw):
        calls.append({"granter": granter, "user": user.id, "channel_id": channel_id, "minutes": minutes, **kw})
        return await real(client, granter, user, channel_id, minutes, **kw)

    monkeypatch.setattr(pc, "give_pass", spy)
    guild = _Guild(555)
    guild.members[42] = _PassMember(42)
    posted = []                          # anything sent to a channel (the pass must never go there)

    async def channel_send(*a, **k):
        posted.append((a, k))

    channel = SimpleNamespace(name="general", send=channel_send)
    client = SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda c: channel, user=SimpleNamespace(id=1),
                             fetch_channel=AsyncMock(return_value=channel))
    client.posted = posted
    return pc, guild, client, calls


def test_vic_pass_live_gives_one_three_day_pass_for_five_minutes_in_general(adv, monkeypatch, tmp_path):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)
    r = _run(adv.open_door(client, 42, 6))
    assert r["outcome"] == "opened" and r["kind"] == "vic_pass" and r["amount"] == 0 and paid == []
    assert len(calls) == 1
    c = calls[0]
    assert c["user"] == 42 and c["channel_id"] == 959493057076666380 and c["minutes"] == 5
    assert c["ttl"] == 3 * 24 * 3600
    assert c["granter"].display_name == "The advent calendar" and c["granter"].id == 1   # from Vic, not a person
    passes = pc.load_passes()
    assert len(passes) == 1
    (pid, p), = passes.items()
    assert p["user_id"] == "42" and p["channel_id"] == "959493057076666380" and p["minutes"] == 5
    assert p["expires_at"] - p["created_at"] == 3 * 24 * 3600 and pc.pass_status(p) == "open"
    dm = guild.members[42].dms
    assert len(dm) == 1 and "**The advent calendar** gave you a one-time pass" in dm[0] and "**5 min**" in dm[0]
    assert guild.members[42].views[0].children[0].custom_id == f"persona_pass:{pid}"
    assert "#general" in r["text"] and "5 minutes" in r["text"] and "DMs" in r["text"]
    assert r["data"]["until"] == int(p["expires_at"]) and r["data"]["pass"] == "open"
    w = adv.view_for(42)["windows"][5]
    assert w["kind"] == "vic_pass" and w["until"] == int(p["expires_at"]) and w["pass"] == "open"


def test_vic_pass_test_mode_gives_none(adv, monkeypatch, tmp_path):
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=False)
    r = _run(adv.open_door(client, 42, 6))
    assert r["outcome"] == "opened" and r["kind"] == "vic_pass"
    assert "Test mode" in r["text"] and "#general" in r["text"] and "5 minutes" in r["text"]
    assert calls == [] and pc.load_passes() == {} and guild.members[42].dms == []


def test_vic_pass_opening_again_gives_no_second_pass(adv, monkeypatch, tmp_path):
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)
    first = _run(adv.open_door(client, 42, 6))
    again = _run(adv.open_door(client, 42, 6))
    assert again["outcome"] == "already" and again["kind"] == "vic_pass"
    assert again["data"]["until"] == first["data"]["until"] and again["text"].startswith("This one gave you")
    assert len(calls) == 1 and len(pc.load_passes()) == 1 and len(guild.members[42].dms) == 1


def test_vic_pass_failure_falls_back_to_ukp(adv, monkeypatch, tmp_path):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount, day)) or True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)

    async def broken(*a, **k):
        raise RuntimeError("no DMs, no channel")

    monkeypatch.setattr(pc, "give_pass", broken)
    r = _run(adv.open_door(client, 42, 6))
    assert len(paid) == 1 and paid[0][0] == 42 and "instead" in r["text"]
    assert adv.opened(adv.load_state("live"), 42)[6] == paid[0][1] and pc.load_passes() == {}


def test_vic_pass_dms_shut_gives_nothing_posts_nothing_and_waits(adv, monkeypatch, tmp_path):
    from lib.features import advent_rewards
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)
    guild.members[42].dms_shut = True
    r = _run(adv.open_door(client, 42, 6))
    assert r["outcome"] == "opened" and r["kind"] == "vic_pass"
    assert r["text"] == advent_rewards.DMS_SHUT_TEXT and r["data"]["pass"] == "pending"
    assert calls[0]["channel_fallback"] is False
    assert pc.load_passes() == {} and client.posted == [] and paid == []          # no pass, no #general, no UKP
    rec = adv.reward_of(adv.load_state("live"), 42, 6)
    assert rec["kind"] == "vic_pass" and rec["pending"] and "pass_id" not in rec and "fallback" not in rec
    assert adv.view_for(42)["windows"][5]["pass"] == "pending"
    # still shut: opening it again keeps waiting
    again = _run(adv.open_door(client, 42, 6))
    assert again["outcome"] == "already" and again["text"] == advent_rewards.DMS_SHUT_TEXT
    assert pc.load_passes() == {} and client.posted == [] and paid == []


def test_vic_pass_retry_after_dms_open_gives_one_pass_even_days_later(adv, monkeypatch, tmp_path):
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)
    guild.members[42].dms_shut = True
    _run(adv.open_door(client, 42, 6))
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 9)            # day 6 is in the past now
    guild.members[42].dms_shut = False
    r = _run(adv.open_door(client, 42, 6))
    assert r["outcome"] == "already" and r["data"]["pass"] == "open" and "It's in your DMs" in r["text"]
    passes = pc.load_passes()
    assert len(passes) == 1 and len(guild.members[42].dms) == 1 and client.posted == []
    (pid, p), = passes.items()
    assert p["expires_at"] - p["created_at"] == 3 * 24 * 3600 and p["delivery"] == "dm"
    rec = adv.reward_of(adv.load_state("live"), 42, 6)
    assert rec["pass_id"] == pid and "pending" not in rec
    assert adv.view_for(42)["windows"][5]["pass"] == "open"
    _run(adv.open_door(client, 42, 6))                                              # and never a second
    assert len(pc.load_passes()) == 1 and len(guild.members[42].dms) == 1


def test_vic_pass_retry_that_fails_otherwise_stays_pending_without_ukp(adv, monkeypatch, tmp_path):
    from lib.features import advent_rewards
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    pc, guild, client, calls = _pass_setup(adv, monkeypatch, tmp_path, live=True)
    guild.members[42].dms_shut = True
    _run(adv.open_door(client, 42, 6))

    async def broken(*a, **k):
        raise RuntimeError("discord is down")

    monkeypatch.setattr(pc, "give_pass", broken)
    r = _run(adv.open_door(client, 42, 6))
    assert r["text"] == advent_rewards.RETRY_TEXT and r["data"]["pass"] == "pending" and paid == []
    assert adv.reward_of(adv.load_state("live"), 42, 6)["pending"]


def test_stats_counts_vic_passes(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {6: "vic_pass"})
    state = {"opens": {"1": {"6": 0}, "2": {"6": 0}, "3": {"6": 70}},
             "rewards": {"1": {"6": {"kind": "vic_pass", "pass_id": "a"}}, "2": {"6": {"kind": "vic_pass"}},
                         "3": {"6": {"kind": "vic_pass", "fallback": 70}}}}
    s = st.day_stats(state, 6)
    assert s["kind"] == "vic_pass" and s["passes"] == 1 and s["passes_pending"] == 1
    assert s["fallbacks"] == 1 and s["paid"] == 70
    assert "switch Vic on given to **1**, 1 waiting on DMs" in st.stats_text(s, {})


# --- who's let in -----------------------------------------------------------

def test_only_allowed_users(adv, monkeypatch):
    import config
    from lib.activities import advent_web, launcher
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [1, 2])
    assert adv.allowed(1) and not adv.allowed(3)
    assert advent_web.refusal(1) is None and advent_web.refusal(3) == adv.NOT_OPEN
    assert launcher._not_open_to(3, "advent") == adv.NOT_OPEN and launcher._not_open_to(1, "advent") is None
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [])
    assert adv.allowed(3)


def test_grid_button_refuses_outsiders(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", [1])
    it = _interaction(42)
    _run(adv.open_window(it, 1))
    assert it.response.sent and adv.NOT_OPEN in it.response.sent[0][0][0]


def test_grid_stays_off(adv, monkeypatch):
    posted = []
    monkeypatch.setattr(adv, "_upsert", AsyncMock(side_effect=lambda *a: posted.append(a)))
    _run(adv.refresh(SimpleNamespace()))
    assert posted == []


def test_view_hides_unopened_doors(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {2: "holly_ivy", 4: "gift"})
    s = adv.load_state(); s["test_day"] = 4; s["opens"] = {"42": {"4": 30}}
    s["rewards"] = {"42": {"4": {"kind": "gift"}}}; adv.save_state(s)
    v = adv.view_for(42)
    w = {x["day"]: x for x in v["windows"]}
    assert v["today"] == 4 and v["test"]
    assert w[4] == {"day": 4, "status": "opened", "kind": "gift", "amount": 30, "giftTo": None, "giftToName": None}
    assert w[2] == {"day": 2, "status": "missed"} and w[5] == {"day": 5, "status": "future"}
    assert "kind" not in w[2] and "amount" not in w[5]


def test_test_controls_are_operator_only(adv, monkeypatch):
    import config
    monkeypatch.setattr(config, "ADVENT_OPERATOR_IDS", {1})
    _run(adv.test_action(1, "day", 9))
    assert adv.load_state()["test_day"] == 9
    with pytest.raises(PermissionError):
        _run(adv.test_action(2, "day", 3))
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    with pytest.raises(PermissionError):
        _run(adv.test_action(1, "day", 3))


# --- the activity's API -----------------------------------------------------

class _Req:
    def __init__(self, app, uid, body=None, query=None):
        self.app, self.uid, self._body = app, uid, body or {}
        self.headers, self.query = {}, query or {}

    async def json(self):
        return self._body


def _api(adv, monkeypatch, guild, allowed=(42,)):
    import config
    from lib.activities import server
    monkeypatch.setattr(config, "ADVENT_ALLOWED_USERS", list(allowed))
    monkeypatch.setattr(server, "_player", lambda req: {"uid": req.uid, "ch": None})
    monkeypatch.setattr(server, "_gate", lambda client, uid, game: None)
    return {server.CLIENT: _client(guild)}


def _call(handler, req):
    import json
    resp = _run(handler(req))
    return resp.status, json.loads(resp.body)


def test_api_turns_outsiders_away(adv, monkeypatch):
    from lib.activities import advent_web
    app = _api(adv, monkeypatch, _Guild(1))
    status, body = _call(advent_web.state, _Req(app, 99))
    assert status == 403 and body["error"] == adv.NOT_OPEN
    status, _ = _call(advent_web.open_window, _Req(app, 99, {"day": 1}))
    assert status == 403


def test_api_open_and_gift(adv, monkeypatch):
    from lib.activities import advent_web
    guild = _gift_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    status, body = _call(advent_web.open_window, _Req(app, 42, {"day": 4}))
    assert status == 200 and body["result"]["kind"] == "gift" and body["result"]["outcome"] == "opened"
    amount = body["result"]["amount"]
    status, body = _call(advent_web.gift, _Req(app, 42, {"day": 4, "to": "42"}))
    assert status == 422
    status, body = _call(advent_web.gift, _Req(app, 42, {"day": 4, "to": "7"}))
    assert status == 200 and body["gift"]["amount"] == amount
    w = {x["day"]: x for x in body["advent"]["windows"]}
    assert w[4]["giftTo"] == "7"


def test_api_rejects_bad_days_and_closed_windows(adv, monkeypatch):
    from lib.activities import advent_web
    guild = _gift_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    assert _call(advent_web.open_window, _Req(app, 42, {"day": 40}))[0] == 400
    status, body = _call(advent_web.open_window, _Req(app, 42, {"day": 9}))
    assert status == 200 and body["result"]["outcome"] == "locked" and body["result"]["amount"] == 0


def test_api_test_controls(adv, monkeypatch):
    import config
    from lib.activities import advent_web
    app = _api(adv, monkeypatch, _Guild(1))
    monkeypatch.setattr(config, "ADVENT_OPERATOR_IDS", set())
    assert _call(advent_web.test, _Req(app, 42, {"act": "day", "day": 5}))[0] == 403
    monkeypatch.setattr(config, "ADVENT_OPERATOR_IDS", {42})
    status, body = _call(advent_web.test, _Req(app, 42, {"act": "day", "day": 5}))
    assert status == 200 and body["today"] == 5 and body["operator"]


# --- nightly stats card -------------------------------------------------------

def _stats_state():
    # day 1: three UKP openers; day 2: two Holly and Ivy (one fell back to UKP); day 4: a gift given, one not yet
    return {"opens": {"1": {"1": 60, "2": 0}, "2": {"1": 70, "2": 80, "4": 90}, "3": {"1": 100},
                      "4": {"4": 55}, "5": {"3": 75}},
            "rewards": {"1": {"2": {"kind": "holly_ivy", "until": 1}},
                        "2": {"2": {"kind": "holly_ivy", "fallback": 80}, "4": {"kind": "gift", "to": 9}},
                        "4": {"4": {"kind": "gift"}}}}


def _stats_mod(adv, monkeypatch, live=True):
    import config
    from lib.features import advent_stats
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_STATS_ENABLED", True)
    monkeypatch.setattr(config, "ADVENT_STATS_CHANNEL", 777)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {1: "ukp", 2: "holly_ivy", 3: "ukp", 4: "gift"})
    return advent_stats


def test_stats_counts_each_kind_of_door(adv, monkeypatch):
    st = _stats_mod(adv, monkeypatch)
    s = st.day_stats(_stats_state(), 1)
    assert s["count"] == 3 and s["paid"] == 230 and s["kind"] == "ukp" and s["unique"] == 3
    s = st.day_stats(_stats_state(), 2)
    assert s["kind"] == "holly_ivy" and s["holly"] == 1 and s["fallbacks"] == 1 and s["paid"] == 80
    s = st.day_stats(_stats_state(), 4)
    assert s["kind"] == "gift" and s["gifts_given"] == 1 and s["gifts_open"] == 1 and s["paid"] == 90
    assert s["unique"] == 5
    s = st.day_stats(_stats_state(), 6)
    assert s["count"] == 0 and s["paid"] == 0 and s["unique"] == 5


def test_stats_text_names_no_pings_and_caps(adv, monkeypatch):
    st = _stats_mod(adv, monkeypatch)
    s = st.day_stats(_stats_state(), 1)
    text = st.stats_text(s, {1: "Zed", 2: "@everyone", 3: "al_ice*"})
    assert "Advent day 1" in text and "**3 people** opened today's door" in text and "230 UKPence" in text
    assert "@​everyone" in text and "al\\_ice\\*" in text
    assert text.index("al\\_ice") < text.index("Zed")
    s = {**s, "openers": list(range(100, 150)), "count": 50}
    text = st.stats_text(s, {u: f"user{u}" for u in range(100, 150)})
    assert "+10 more" in text and text.count("user1") == 40
    assert "<@149>" in st.stats_text({**s, "openers": [149], "count": 1}, {})


def test_stats_date_window(adv, monkeypatch):
    st = _stats_mod(adv, monkeypatch)
    assert st.stats_day(UK.localize(dt.datetime(2026, 11, 30, 23, 55))) is None
    assert st.stats_day(UK.localize(dt.datetime(2026, 12, 1, 23, 55))) == 1
    assert st.stats_day(UK.localize(dt.datetime(2026, 12, 25, 23, 55))) == 25
    assert st.stats_day(UK.localize(dt.datetime(2026, 12, 26, 23, 55))) is None
    assert st.days_to_post({}, 1) == [1]
    assert st.days_to_post({"stats_posted": [1]}, 2) == [2]
    assert st.days_to_post({"stats_posted": [1, 2]}, 4) == [3, 4]
    assert st.days_to_post({"stats_posted": [4, 5]}, 5) == []


class _StatsChannel:
    def __init__(self):
        self.sent = []

    async def send(self, **kw):
        self.sent.append(kw)


def _stats_client(ch):
    guild = _Guild(1)
    guild.members = {i: _Member(i) for i in range(1, 6)}
    return SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda c: ch if c == 777 else None,
                           get_user=lambda u: None)


def _card_text(kw):
    return kw["view"].children[0].children[0].content


def test_stats_tick_posts_once_and_only_live(adv, monkeypatch):
    st = _stats_mod(adv, monkeypatch)
    adv.save_state(_stats_state(), "live")
    adv.save_state({"opens": {"99": {"1": 50}}}, "test")
    ch = _StatsChannel()
    night = UK.localize(dt.datetime(2026, 12, 1, 23, 55))
    assert _run(st.stats_tick(_stats_client(ch), night)) == [1]
    assert len(ch.sent) == 1 and ch.sent[0]["allowed_mentions"] == adv.NO_PINGS
    text = _card_text(ch.sent[0])
    assert "**3 people**" in text and "m1, m2, m3" in text and "m99" not in text
    # a restart re-runs the job: nothing new is posted
    assert _run(st.stats_tick(_stats_client(ch), night)) == []
    assert len(ch.sent) == 1 and adv.load_state("live")["stats_posted"] == [1]
    # opens survive the stats save
    assert adv.load_state("live")["opens"]["1"]["1"] == 60


def test_stats_tick_catches_up_yesterday_and_stops_after_25th(adv, monkeypatch):
    st = _stats_mod(adv, monkeypatch)
    adv.save_state({**_stats_state(), "stats_posted": [1]}, "live")
    ch = _StatsChannel()
    assert _run(st.stats_tick(_stats_client(ch), UK.localize(dt.datetime(2026, 12, 3, 23, 55)))) == [2, 3]
    assert "posted late" in _card_text(ch.sent[0]) and "Holly and Ivy given to **1**" in _card_text(ch.sent[0])
    assert _run(st.stats_tick(_stats_client(ch), UK.localize(dt.datetime(2026, 12, 26, 23, 55)))) == []
    assert len(ch.sent) == 2


def test_stats_tick_off_switches(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    adv.save_state(_stats_state(), "live")
    ch = _StatsChannel()
    night = UK.localize(dt.datetime(2026, 12, 1, 23, 55))
    monkeypatch.setattr(config, "ADVENT_STATS_CHANNEL", 0)
    assert _run(st.stats_tick(_stats_client(ch), night)) == []
    monkeypatch.setattr(config, "ADVENT_STATS_CHANNEL", 777)
    monkeypatch.setattr(config, "ADVENT_STATS_ENABLED", False)
    assert _run(st.stats_tick(_stats_client(ch), night)) == []
    monkeypatch.setattr(config, "ADVENT_STATS_ENABLED", True)
    monkeypatch.setattr(config, "ADVENT_MODE", "test")
    assert _run(st.stats_tick(_stats_client(ch), night)) == []
    assert ch.sent == []


def test_stats_job_is_scheduled_for_advent_nights():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "lib", "bot", "scheduled_tasks.py")) as f:
        src = f.read()
    assert 'CronTrigger(month=12, day="1-25", hour=23, minute=55, timezone="Europe/London")' in src
    assert 'id="advent_stats"' in src


# --- a face on the server banner (door 5) ------------------------------------

def _png(size, colour):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


_ORIG_PNG = _png((1080, 607), (12, 34, 56))        # the server's banner as the CDN hands it over


class _Banner:
    def __init__(self, key):
        self.key = key

    def with_size(self, n):
        return self

    async def read(self):
        return b"orig-4096"


class _BannerGuild(_Guild):
    """A guild with a banner: edit() uploads, and Discord gives the upload a new hash."""

    def __init__(self, key="f3c8e1bd66496e61f9287e3e4ac4b4f0"):
        super().__init__(555)
        self.id = 959493056242008184
        self.features = ["BANNER", "ANIMATED_BANNER"]
        self.banner = _Banner(key)
        self.uploads = []

    async def edit(self, banner=None, reason=None):
        self.uploads.append(banner)
        self.banner = _Banner(f"ours{len(self.uploads)}") if banner is not None else None
        return self


def _banner_setup(adv, monkeypatch, live=True, day=5):
    import config
    from PIL import Image
    from lib.features import advent_banner as ab
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {5: "banner"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_BANNER_ENABLED", True)
    monkeypatch.setattr(config, "ADVENT_BANNER_EVERY_MINS", 5)
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: day)
    monkeypatch.setattr(ab, "kick", lambda client: None)
    guild = _BannerGuild()
    for uid in (42, 43, 44):
        guild.members[uid] = _Member(uid)
    cdn = []

    async def get_from_cdn(url):
        cdn.append(url)
        return _ORIG_PNG

    async def fetch_guild(gid):
        return guild

    async def avatars(client, g, ids):
        return [Image.new("RGB", (16, 16), (200, 30, 30)) for _ in ids]

    monkeypatch.setattr(ab, "_avatars", avatars)
    client = SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda c: None, fetch_guild=fetch_guild,
                             http=SimpleNamespace(get_from_cdn=get_from_cdn), user=SimpleNamespace(id=1))
    client.cdn = cdn
    return ab, guild, client


def _at(ab, day, hour, minute=0):
    return UK.localize(dt.datetime(2026, 12, day, hour, minute)).timestamp()


def test_banner_layout_keeps_to_the_zones_and_shrinks_as_it_fills(adv):
    from lib.features import advent_banner as ab
    zones = ab.zones_for("f3c8e1bd66496e61f9287e3e4ac4b4f0")
    last = None
    for n in (1, 3, 16, 40, 70, 500):
        d, centres = ab.layout(n, 1080, 607, zones)
        if n == 500:                                # more than fit: every slot at the smallest size
            assert d == int(1080 * ab.SIZES[-1]) and 60 <= len(centres) < 500
            n = len(centres)
        assert len(centres) == n and len(set(centres)) == n, n
        assert last is None or d <= last
        last = d
        for cx, cy in centres:                      # every face sits wholly inside one of the zones
            assert any(l * 1080 <= cx - d / 2 and cx + d / 2 <= r * 1080 and t * 607 <= cy - d / 2
                       and cy + d / 2 <= b * 607 for l, t, r, b in zones)
        for i, a in enumerate(centres):             # and no two overlap
            for b2 in centres[i + 1:]:
                assert (a[0] - b2[0]) ** 2 + (a[1] - b2[1]) ** 2 >= d * d
    assert ab.zones_for("someone_elses") == ab.DEFAULT_ZONES


def test_banner_draws_on_the_original_and_leaves_it_alone(adv, tmp_path):
    from PIL import Image
    from lib.features import advent_banner as ab
    orig = Image.new("RGB", (1080, 607), (10, 120, 200))
    orig.save(tmp_path / "o.png")
    base = ab.background(str(tmp_path / "o.png"))
    img = ab.render([Image.new("RGB", (8, 8), (250, 0, 0))] * 3, base, "f3c8e1bd66496e61f9287e3e4ac4b4f0")
    assert img.size == (1080, 607) and base.getpixel((5, 600)) == (10, 120, 200)
    assert img.getpixel((5, 600)) == (10, 120, 200)              # away from the faces it's the original
    d, centres = ab.layout(3, 1080, 607, ab.zones_for("f3c8e1bd66496e61f9287e3e4ac4b4f0"))
    assert img.getpixel(centres[0])[0] > 200                      # a face in the best spot
    assert ab.encode(img)[:4] == b"\x89PNG"
    assert ab.background(None).size == (1920, 1080)               # no banner before: plain navy, 16:9


def test_banner_day_ends_at_uk_midnight(adv):
    from lib.features import advent_banner as ab
    assert ab.day_end(5) == int(UK.localize(dt.datetime(2026, 12, 6)).timestamp())


def test_banner_test_mode_never_touches_the_banner(adv, monkeypatch):
    ab, guild, client = _banner_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(client, 42, 5))
    assert r["outcome"] == "opened" and r["kind"] == "banner" and r["amount"] == 0
    assert "Test mode" in r["text"] and r["data"]["banner"] == "test"
    assert _run(ab.tick(client, now=_at(ab, 5, 12))) is None and guild.uploads == []


def test_banner_open_pays_nothing_and_queues_the_face(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    monkeypatch.setattr(ab.time, "time", lambda: _at(ab, 5, 12))
    r = _run(adv.open_door(client, 42, 5))
    assert r["outcome"] == "opened" and r["kind"] == "banner" and paid == []
    assert r["data"]["banner"] == "soon" and "server banner" in r["text"]
    assert r["data"]["until"] == ab.day_end(5)
    assert adv.reward_of(adv.load_state("live"), 42, 5)["at"] > 0
    w = adv.view_for(42)["windows"][4]
    assert w["kind"] == "banner" and w["banner"] == "soon" and w["until"] == ab.day_end(5)


def test_banner_off_falls_back_to_ukp(adv, monkeypatch):
    import config
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append(amount) or True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_BANNER_ENABLED", False)
    r = _run(adv.open_door(client, 42, 5))
    assert len(paid) == 1 and "instead" in r["text"] and r["data"]["fallback"] == paid[0]
    assert ab.faces(adv.load_state("live"), 5) == []


def test_banner_saves_the_original_first_then_batches_updates(adv, monkeypatch):
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    noon = _at(ab, 5, 12)
    assert _run(ab.tick(client, now=noon)) is None and guild.uploads == []       # nobody's opened it yet
    _run(adv.open_door(client, 42, 5))
    assert _run(ab.tick(client, now=noon)) == "set"
    bs = ab.load()
    orig = bs["original"]
    assert orig["hash"] == "f3c8e1bd66496e61f9287e3e4ac4b4f0"
    assert client.cdn == ["https://cdn.discordapp.com/banners/959493056242008184/f3c8e1bd66496e61f9287e3e4ac4b4f0.png?size=4096"]
    with open(orig["path"], "rb") as f:
        assert f.read() == _ORIG_PNG
    assert len(guild.uploads) == 1 and guild.uploads[0][:4] == b"\x89PNG"
    assert bs["shown"] == [42] and bs["set_hash"] == "ours1"
    assert ab.status_for(42, 5, now=noon) == "on"
    # nothing new: no upload
    assert _run(ab.tick(client, now=noon + 600)) is None and len(guild.uploads) == 1
    # a new face, but too soon after the last upload: waits for the next tick
    _run(adv.open_door(client, 43, 5))
    assert _run(ab.tick(client, now=noon + 60)) is None and len(guild.uploads) == 1
    assert ab.status_for(43, 5, now=noon + 60) == "soon"
    assert _run(ab.tick(client, now=noon + 300)) == "set" and len(guild.uploads) == 2
    assert ab.load()["shown"] == [42, 43] and ab.load()["original"] == orig      # the original is never re-saved


def test_banner_restores_the_original_at_midnight_even_after_a_restart(adv, monkeypatch):
    import importlib
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    _run(adv.open_door(client, 42, 5))
    _run(ab.tick(client, now=_at(ab, 5, 23, 50)))
    assert _run(ab.tick(client, now=_at(ab, 5, 23, 59))) is None and len(guild.uploads) == 1   # still day 5
    # a restart: a fresh module reads its state from disk
    ab2 = importlib.reload(ab)
    assert _run(ab2.tick(client, now=_at(ab, 6, 0, 0) + 20)) == "restored"
    assert guild.uploads[-1] == _ORIG_PNG and len(guild.uploads) == 2
    bs = ab2.load()
    assert bs["restored"] and ab2.status_for(42, 5, now=_at(ab, 6, 9)) == "over"
    assert _run(ab2.tick(client, now=_at(ab, 6, 0, 10))) is None and len(guild.uploads) == 2     # once


def test_banner_switched_off_mid_day_goes_straight_back(adv, monkeypatch):
    import config
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    _run(adv.open_door(client, 42, 5))
    _run(ab.tick(client, now=_at(ab, 5, 12)))
    monkeypatch.setattr(config, "ADVENT_BANNER_ENABLED", False)
    assert _run(ab.tick(client, now=_at(ab, 5, 12, 5))) == "restored"
    assert guild.uploads[-1] == _ORIG_PNG


def test_banner_changed_by_hand_is_left_alone(adv, monkeypatch):
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    _run(adv.open_door(client, 42, 5))
    _run(ab.tick(client, now=_at(ab, 5, 12)))
    guild.banner = _Banner("someone_elses")
    _run(adv.open_door(client, 43, 5))
    assert _run(ab.tick(client, now=_at(ab, 5, 13))) is None and len(guild.uploads) == 1
    assert _run(ab.tick(client, now=_at(ab, 6, 0, 1))) is None and len(guild.uploads) == 1
    assert guild.banner.key == "someone_elses"


def test_banner_upload_lost_mid_flight_still_restores(adv, monkeypatch):
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ab, guild, client = _banner_setup(adv, monkeypatch)
    _run(adv.open_door(client, 42, 5))
    real_edit = guild.edit

    async def edit_then_fail(banner=None, reason=None):
        await real_edit(banner=banner, reason=reason)
        raise RuntimeError("connection reset")

    guild.edit = edit_then_fail
    assert _run(ab.tick(client, now=_at(ab, 5, 12))) is None
    guild.edit = real_edit
    assert _run(ab.tick(client, now=_at(ab, 6, 0, 1))) == "restored"
    assert guild.uploads[-1] == _ORIG_PNG


def test_stats_counts_banner_faces(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {5: "banner"})
    state = {"opens": {"1": {"5": 0}, "2": {"5": 0}, "3": {"5": 60}},
             "rewards": {"1": {"5": {"kind": "banner"}}, "2": {"5": {"kind": "banner"}},
                         "3": {"5": {"kind": "banner", "fallback": 60}}}}
    s = st.day_stats(state, 5)
    assert s["kind"] == "banner" and s["banner"] == 2 and s["fallbacks"] == 1 and s["paid"] == 60
    assert "**2** faces on the server banner" in st.stats_text(s, {})


# --- Shutcoins or UKPence (door 8) --------------------------------------------

def _choice_setup(adv, monkeypatch, live):
    import config
    from lib.economy import economy_manager
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {8: "choice"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 8)
    paid = {"ukp": [], "shutcoins": []}
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid["ukp"].append((uid, amount)) or True)
    monkeypatch.setattr(economy_manager, "add_shutcoins",
                        lambda uid, n, reason="": paid["shutcoins"].append((uid, n)))
    guild = _Guild(555)
    guild.members[42] = _Member(42)
    return guild, paid


def test_choice_opens_with_nothing_paid_until_picked(adv, monkeypatch):
    guild, paid = _choice_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 8))
    assert r["outcome"] == "opened" and r["kind"] == "choice" and r["amount"] == 0
    assert r["data"]["picked"] is None and "1 to 5 Shutcoins" in r["text"]
    assert paid == {"ukp": [], "shutcoins": []}
    assert adv.view_for(42)["windows"][7]["picked"] is None


def test_choice_shutcoins_live_pays_one_to_five_once(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _choice_setup(adv, monkeypatch, live=True)
    _run(adv.open_door(_client(guild), 42, 8))
    c = _run(advent_rewards.choose(_client(guild), 42, 8, "shutcoins"))
    assert c["picked"] == "shutcoins" and 1 <= c["amount"] <= 5
    assert paid["shutcoins"] == [(42, c["amount"])] and paid["ukp"] == []
    with pytest.raises(advent_rewards.ChoiceError):
        _run(advent_rewards.choose(_client(guild), 42, 8, "ukp"))
    assert paid["ukp"] == []
    w = adv.view_for(42)["windows"][7]
    assert w["picked"] == "shutcoins" and w["shutcoins"] == c["amount"]
    again = _run(adv.open_door(_client(guild), 42, 8))
    assert again["outcome"] == "already" and again["data"]["picked"] == "shutcoins"


def test_choice_ukp_live_pays_fifty_to_hundred(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _choice_setup(adv, monkeypatch, live=True)
    _run(adv.open_door(_client(guild), 42, 8))
    c = _run(advent_rewards.choose(_client(guild), 42, 8, "ukp"))
    assert 50 <= c["amount"] <= 100 and paid["ukp"] == [(42, c["amount"])] and paid["shutcoins"] == []
    assert adv.opened(adv.load_state("live"), 42)[8] == c["amount"]
    assert adv.view_for(42)["windows"][7]["amount"] == c["amount"]


def test_choice_failed_payment_leaves_the_pick_open(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _choice_setup(adv, monkeypatch, live=True)
    _run(adv.open_door(_client(guild), 42, 8))
    monkeypatch.setattr(adv, "_pay", lambda *a: False)
    with pytest.raises(advent_rewards.ChoiceError):
        _run(advent_rewards.choose(_client(guild), 42, 8, "ukp"))
    assert adv.reward_of(adv.load_state("live"), 42, 8).get("picked") is None
    c = _run(advent_rewards.choose(_client(guild), 42, 8, "shutcoins"))
    assert c["picked"] == "shutcoins"


def test_choice_test_mode_pays_nothing(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _choice_setup(adv, monkeypatch, live=False)
    _run(adv.open_door(_client(guild), 42, 8))
    c = _run(advent_rewards.choose(_client(guild), 42, 8, "shutcoins"))
    assert c["test"] and "Test mode" in c["text"] and paid == {"ukp": [], "shutcoins": []}


def test_choice_needs_a_choice_door(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _choice_setup(adv, monkeypatch, live=True)
    with pytest.raises(advent_rewards.ChoiceError):
        _run(advent_rewards.choose(_client(guild), 42, 8, "ukp"))       # not opened
    _run(adv.open_door(_client(guild), 42, 8))
    with pytest.raises(advent_rewards.ChoiceError):
        _run(advent_rewards.choose(_client(guild), 42, 8, "both"))


def test_api_choose(adv, monkeypatch):
    from lib.activities import advent_web
    guild, paid = _choice_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    _call(advent_web.open_window, _Req(app, 42, {"day": 8}))
    assert _call(advent_web.choose, _Req(app, 42, {"day": 8, "pick": "gold"}))[0] == 400
    status, body = _call(advent_web.choose, _Req(app, 42, {"day": 8, "pick": "ukp"}))
    assert status == 200 and body["choice"]["picked"] == "ukp"
    assert {w["day"]: w for w in body["advent"]["windows"]}[8]["picked"] == "ukp"
    assert _call(advent_web.choose, _Req(app, 42, {"day": 8, "pick": "ukp"}))[0] == 422


def test_stats_counts_choices(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {8: "choice"})
    state = {"opens": {"1": {"8": 0}, "2": {"8": 80}, "3": {"8": 0}},
             "rewards": {"1": {"8": {"kind": "choice", "picked": "shutcoins", "shutcoins": 4}},
                         "2": {"8": {"kind": "choice", "picked": "ukp", "amount": 80}},
                         "3": {"8": {"kind": "choice"}}}}
    s = st.day_stats(state, 8)
    assert s["picked_shutcoins"] == 1 and s["shutcoins"] == 4 and s["picked_ukp"] == 1 and s["paid"] == 80
    assert s["unpicked"] == 1 and "haven't picked yet" in st.stats_text(s, {})


# --- a festive colour role per door (door 2 Holly and Ivy, door 10 its own) ----------------------

def test_festive_role_is_per_door_with_its_name_and_colours(adv, monkeypatch):
    import config
    from lib.features import advent_rewards
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {2: "holly_ivy", 10: "holly_ivy"})
    monkeypatch.setattr(config, "ADVENT_HOLLY_IVY_ROLE", 555)
    monkeypatch.setattr(config, "ADVENT_FESTIVE_ROLES", {2: 555, 10: 777})
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    guild = _Guild(555)
    guild.role = SimpleNamespace(id=555, name="Holly and Ivy", colour=SimpleNamespace(value=0x2F8A3C),
                                 secondary_colour=SimpleNamespace(value=0xC8102E), tertiary_colour=None)
    frost = SimpleNamespace(id=777, name="Frost", colour=SimpleNamespace(value=0xCFD8E6), secondary_colour=None,
                            tertiary_colour=None)
    guild.get_role = lambda rid: {555: guild.role, 777: frost}.get(rid)
    guild.members[42] = _Member(42)
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 10)
    r = _run(adv.open_door(_client(guild), 42, 10))
    assert guild.members[42].roles == [frost] and "Frost" in r["text"] and paid == []
    assert r["data"]["role_name"] == "Frost" and r["data"]["role_colours"] == ["#cfd8e6"]
    assert adv.load_state("live")["expiries"][0]["role_id"] == 777
    w = adv.view_for(42)["windows"][9]
    assert w["roleName"] == "Frost" and w["roleColours"] == ["#cfd8e6"]
    again = _run(adv.open_door(_client(guild), 42, 10))
    assert again["text"] == "This one gave you the Frost role colour."
    # a door listed with no role id yet gives no role: it pays UKPence instead, and nothing crashes
    monkeypatch.setattr(config, "ADVENT_FESTIVE_ROLES", {2: 555, 10: None, 20: None})
    assert advent_rewards._role_id(20) == 0 and advent_rewards._role_id(2) == 555 and advent_rewards._role_id(9) == 555
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {20: "holly_ivy"})
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 20)
    r = _run(adv.open_door(_client(guild), 42, 20))
    assert r["outcome"] == "opened" and len(paid) == 1 and "instead" in r["text"]
    assert adv.view_for(42)["windows"][19]["fallback"] == paid[0][1] and "roleName" not in adv.view_for(42)["windows"][19]
    assert advent_rewards.role_look(guild.role)["role_colours"] == ["#2f8a3c", "#c8102e"]


def test_door_2_records_from_before_keep_working(adv, monkeypatch):
    """A door 2 opened before per-door roles: no role name stored, the expiry as it was."""
    from lib.features import advent_rewards
    import config
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {2: "holly_ivy"})
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 4)
    adv.save_state({"opens": {"42": {"2": 0}}, "rewards": {"42": {"2": {"kind": "holly_ivy", "until": 100}}},
                    "expiries": [{"kind": "role", "at": 100.0, "user_id": 42, "role_id": 555, "guild_id": 1}]})
    guild = _Guild(555)
    guild.members[42] = _Member(42)
    guild.members[42].roles.append(guild.role)
    w = adv.view_for(42)["windows"][1]
    assert w["roleName"] == "Holly and Ivy" and w["roleColours"] == [] and w["until"] == 100
    r = _run(adv.open_door(_client(guild), 42, 2))
    assert r["outcome"] == "already" and r["text"] == "This one gave you the Holly and Ivy role colour."
    assert _run(advent_rewards.sweep_expiries(_client(guild), now=200)) == 1 and guild.members[42].roles == []


def _gif(path, frames=6, size=(800, 450)):
    from PIL import Image
    ims = [Image.new("RGB", size, (20 * i, 40, 200 - 20 * i)) for i in range(frames)]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=60, loop=0)


def test_banner_animated_original_stays_animated_with_faces_on_every_frame(adv, tmp_path):
    import shutil
    from PIL import Image
    from lib.features import advent_banner as ab
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg here")
    _gif(tmp_path / "o.gif")
    orig = {"path": str(tmp_path / "o.gif"), "hash": "a_test"}
    raw, fmt = _run(ab.build([Image.new("RGB", (8, 8), (255, 255, 255))] * 2, orig))
    assert fmt == "gif" and raw[:6] in (b"GIF89a", b"GIF87a") and len(raw) <= ab.max_bytes()
    (tmp_path / "out.gif").write_bytes(raw)
    with Image.open(tmp_path / "out.gif") as im:
        assert im.size == (800, 450) and im.n_frames >= 4
        d, centres = ab.layout(2, 800, 450, ab.DEFAULT_ZONES)
        for i in (0, im.n_frames - 1):                     # the same face in the same place on each frame
            im.seek(i)
            assert min(im.convert("RGB").getpixel(centres[0])) > 200
    with open(orig["path"], "rb") as f:
        assert f.read(6) == b"GIF89a"                       # the original is left as it was


def test_banner_animated_falls_back_to_a_still_when_it_cant_be_built(adv, tmp_path, monkeypatch):
    from PIL import Image
    from lib.features import advent_banner as ab
    _gif(tmp_path / "o.gif")

    async def no_ffmpeg(*a, **k):
        return None

    monkeypatch.setattr(ab, "encode_animated", no_ffmpeg)
    raw, fmt = _run(ab.build([Image.new("RGB", (8, 8), (1, 2, 3))], {"path": str(tmp_path / "o.gif"), "hash": "a_x"}))
    assert fmt == "png" and raw[:4] == b"\x89PNG"


def test_banner_too_big_steps_down_the_ladder(adv, tmp_path, monkeypatch):
    from PIL import Image
    from lib.features import advent_banner as ab
    _gif(tmp_path / "o.gif")
    tried = []

    async def fake(original, layer, out, fps, colours):
        tried.append((fps, colours))
        with open(out, "wb") as f:
            f.write(b"GIF89a" + b"x" * (10 if len(tried) == 3 else 100))
        return 16 if len(tried) == 3 else 106

    monkeypatch.setattr(ab, "encode_animated", fake)
    monkeypatch.setattr(ab, "max_bytes", lambda: 50)
    raw, fmt = _run(ab.build([Image.new("RGB", (8, 8), (1, 2, 3))], {"path": str(tmp_path / "o.gif"), "hash": "a_x"}))
    assert fmt == "gif" and tried == list(ab.GIF_LADDER[:3]) and len(raw) == 16


def test_christmas_banner_faces_stay_in_what_phones_show(adv):
    """Discord's phone app crops the banner to about 2.6:1 (y 80..370 of 450): every face stays in y 95..355."""
    from lib.features import advent_banner as ab
    zones = ab.zones_for("a_61313bcec6d92bfb6a8c5184985dd6f9")
    for n in (1, 3, 16, 40, 80, 500):
        d, centres = ab.layout(n, 800, 450, zones)
        assert centres and d <= 56
        assert all(95 <= cy - d / 2 and cy + d / 2 <= 355 and cx + d / 2 <= 0.92 * 800 for cx, cy in centres)


# --- a gift of Shutcoins (door 9) ----------------------------------------------

def _coin_gift_setup(adv, monkeypatch, live):
    import config
    from lib.economy import economy_manager
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {9: "gift_shutcoins"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 0)
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 9)
    paid = {"ukp": [], "shutcoins": []}
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid["ukp"].append((uid, amount)) or True)
    monkeypatch.setattr(economy_manager, "add_bb", lambda uid, amount, **k: paid["ukp"].append((uid, amount)) or True)
    monkeypatch.setattr(economy_manager, "add_shutcoins",
                        lambda uid, n, reason="": paid["shutcoins"].append((uid, n)))
    guild = _Guild(555)
    guild.members[42], guild.members[7] = _Member(42), _Member(7)
    guild.members[8] = _Member(8, bot=True)
    return guild, paid


def test_coin_gift_opens_with_nothing_rolled_or_paid(adv, monkeypatch):
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 9))
    assert r["outcome"] == "opened" and r["kind"] == "gift_shutcoins" and r["amount"] == 0
    assert r["data"]["to"] is None and "1 to 5 Shutcoins" in r["text"] and "UKPence" not in r["text"]
    assert paid == {"ukp": [], "shutcoins": []}
    w = adv.view_for(42)["windows"][8]
    assert w["kind"] == "gift_shutcoins" and w["giftTo"] is None and "shutcoins" not in w


def test_coin_gift_live_pays_the_recipient_one_to_five_shutcoins_once(adv, monkeypatch):
    import config
    from lib.features import advent_rewards
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=True)
    sent = []

    class _Ch:
        async def send(self, content=None, **kw):
            sent.append((content, kw))

    async def chan(client, cid):
        return _Ch()

    monkeypatch.setattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 123)
    monkeypatch.setattr(adv, "_channel", chan)
    _run(adv.open_door(_client(guild), 42, 9))
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[42], 9))     # not yourself
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[8], 9))      # not a bot
    g = _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 9))
    n = g["amount"]
    assert 1 <= n <= 5 and g["currency"] == "shutcoins" and g["shutcoins"] == n and not g["test"]
    assert paid == {"ukp": [], "shutcoins": [(7, n)]}
    words = f"{n} Shutcoin{'' if n == 1 else 's'}"
    dm = guild.members[7].dms
    assert len(dm) == 1 and "m42" in dm[0] and words in dm[0] and "UKPence" not in dm[0]
    assert len(sent) == 1 and words in sent[0][0] and "UKPence" not in sent[0][0]
    assert sent[0][1]["allowed_mentions"] is advent_rewards.NO_PINGS
    with pytest.raises(advent_rewards.GiftError):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 9))      # only once
    assert paid["shutcoins"] == [(7, n)]
    again = _run(adv.open_door(_client(guild), 42, 9))
    assert again["outcome"] == "already" and again["data"]["to"] == "7"
    assert again["text"] == f"You gave this one's {words} away."
    w = adv.view_for(42)["windows"][8]
    assert w["giftTo"] == "7" and w["giftToName"] == "m7" and w["shutcoins"] == n and w["amount"] == 0


def test_coin_gift_rolls_with_the_configured_range(adv, monkeypatch):
    import config
    from lib.features import advent_rewards
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=True)
    monkeypatch.setattr(config, "ADVENT_GIFT_SHUTCOINS", (1, 1))
    _run(adv.open_door(_client(guild), 42, 9))
    g = _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 9))
    assert g["amount"] == 1 and advent_rewards.gift_words(g) == "1 Shutcoin"


def test_coin_gift_failed_payment_leaves_it_to_give(adv, monkeypatch):
    from lib.economy import economy_manager
    from lib.features import advent_rewards
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=True)
    _run(adv.open_door(_client(guild), 42, 9))

    def boom(*a, **k):
        raise RuntimeError("db")

    monkeypatch.setattr(economy_manager, "add_shutcoins", boom)
    with pytest.raises(advent_rewards.GiftError, match="Shutcoins"):
        _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 9))
    assert adv.reward_of(adv.load_state("live"), 42, 9).get("to") is None and guild.members[7].dms == []


def test_coin_gift_test_mode_pays_nobody(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), 42, 9))
    assert r["kind"] == "gift_shutcoins" and "Shutcoins" in r["text"]
    g = _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 9))
    assert g["test"] and 1 <= g["amount"] <= 5 and g["currency"] == "shutcoins"
    assert paid == {"ukp": [], "shutcoins": []} and guild.members[7].dms == []


def test_ukp_gift_still_says_ukpence(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _gift_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), 42, 4))
    g = _run(advent_rewards.send_gift(_client(guild), 42, guild.members[7], 4))
    assert g["currency"] == "ukp" and advent_rewards.gift_words(g) == f"{r['amount']:,} UKPence"
    assert "shutcoins" not in adv.view_for(42)["windows"][3]


def test_api_open_and_coin_gift(adv, monkeypatch):
    from lib.activities import advent_web
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    status, body = _call(advent_web.open_window, _Req(app, 42, {"day": 9}))
    assert status == 200 and body["result"]["kind"] == "gift_shutcoins" and body["result"]["amount"] == 0
    assert _call(advent_web.gift, _Req(app, 42, {"day": 9, "to": "42"}))[0] == 422
    status, body = _call(advent_web.gift, _Req(app, 42, {"day": 9, "to": "7"}))
    assert status == 200 and body["gift"]["currency"] == "shutcoins" and 1 <= body["gift"]["amount"] <= 5
    w = {x["day"]: x for x in body["advent"]["windows"]}[9]
    assert w["giftTo"] == "7" and w["shutcoins"] == body["gift"]["amount"]


def test_grid_gift_picker_shows_for_a_coin_gift(adv, monkeypatch):
    from lib.features import advent_rewards
    guild, paid = _coin_gift_setup(adv, monkeypatch, live=False)
    _run(adv.open_door(_client(guild), 42, 9))
    view = adv.GiftView(42, 9)
    edits = []
    view.pick = SimpleNamespace(values=[guild.members[7]])
    inter = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        edit_message=AsyncMock(side_effect=lambda **k: edits.append(k)), send_message=AsyncMock()))
    _run(view._picked(inter))
    assert "Shutcoin" in edits[0]["content"] and "UKPence" not in edits[0]["content"]


def test_stats_counts_coin_gifts(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {9: "gift_shutcoins"})
    state = {"opens": {"1": {"9": 0}, "2": {"9": 0}, "3": {"9": 0}},
             "rewards": {"1": {"9": {"kind": "gift_shutcoins", "to": 5, "shutcoins": 4}},
                         "2": {"9": {"kind": "gift_shutcoins", "to": 6, "shutcoins": 1}},
                         "3": {"9": {"kind": "gift_shutcoins"}}}}
    s = st.day_stats(state, 9)
    assert s["kind"] == "gift_shutcoins" and s["gifts_given"] == 2 and s["gifts_open"] == 1
    assert s["shutcoins"] == 5 and s["paid"] == 0
    text = st.stats_text(s, {})
    assert "Shutcoins to give away" in text and "**2** gifts given (5 Shutcoins)" in text
    assert "1 not given yet" in text and "UKPence" not in text


# --- snowball fight (door 15): two members hit, Frost until midnight UK ----------------------------

def _snow_setup(adv, monkeypatch, live):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {15: "snowball"})
    monkeypatch.setattr(config, "ADVENT_FROST_ROLE", 777)
    monkeypatch.setattr(config, "ADVENT_SNOWBALLS", 2)
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 15)
    guild = _Guild(777)
    guild.role.name, guild.role.colour, guild.role.secondary_colour = "Frost", 0xFFFFFF, 0xA8D8F0
    for uid in (42, 7, 8, 9):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild


def test_snowball_is_door_12_with_the_frost_role():
    import config
    from lib.features import advent
    assert config.ADVENT_DOOR_REWARDS[12] == "snowball" and advent.door_kind(12) == "snowball"
    assert config.ADVENT_FROST_ROLE == 1579555406664175782 and config.ADVENT_SNOWBALLS == 2
    assert config.ADVENT_FROST_ROLE not in config.ADVENT_FESTIVE_ROLES.values()


def test_snowball_opens_with_two_to_throw_and_pays_nothing(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _snow_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 15))
    assert r["outcome"] == "opened" and r["kind"] == "snowball" and r["amount"] == 0 and paid == []
    assert r["data"]["left"] == 2 and r["data"]["hits"] == [] and r["data"]["roleName"] == "Frost"
    assert r["data"]["roleColours"] == ["#ffffff", "#a8d8f0"]
    assert guild.members[42].roles == [] and adv.load_state("live")["expiries"] == []


def test_snowball_live_frosts_two_until_uk_midnight_and_the_sweep_thaws_them(adv, monkeypatch):
    from lib.features import advent_rewards
    import config
    sent = []
    ch = SimpleNamespace(send=AsyncMock(side_effect=lambda *a, **k: sent.append((a, k))))
    monkeypatch.setattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 123)
    monkeypatch.setattr(adv, "_channel", AsyncMock(return_value=ch))
    guild = _snow_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 15))
    for bad in (guild.members[42], guild.members[99]):          # not yourself, not a bot
        with pytest.raises(advent_rewards.SnowballError):
            _run(advent_rewards.throw_snowball(c, 42, bad, 15))
    h1 = _run(advent_rewards.throw_snowball(c, 42, guild.members[7], 15))
    assert h1["left"] == 1 and not h1["test"] and guild.members[7].roles == [guild.role]
    with pytest.raises(advent_rewards.SnowballError, match="already frosted"):
        _run(advent_rewards.throw_snowball(c, 42, guild.members[7], 15))
    h2 = _run(advent_rewards.throw_snowball(c, 42, guild.members[8], 15))
    assert h2["left"] == 0 and guild.members[8].roles == [guild.role]
    with pytest.raises(advent_rewards.SnowballError, match="out of snowballs"):
        _run(advent_rewards.throw_snowball(c, 42, guild.members[9], 15))
    assert guild.members[9].roles == [] and guild.members[42].roles == []
    # announced without pings, and DMed
    assert len(sent) == 2 and "<@7>" in sent[0][0][0] and sent[0][1]["allowed_mentions"].users is False
    assert "snowball" in guild.members[7].dms[0] and "m42" in guild.members[7].dms[0]
    # the expiry is midnight UK after the throw, and it's in the state file
    exp = adv.load_state("live")["expiries"]
    assert sorted(e["user_id"] for e in exp) == [7, 8] and all(e["role_id"] == 777 for e in exp)
    at = dt.datetime.fromtimestamp(exp[0]["at"], dt.timezone.utc).astimezone(UK)
    assert (at.hour, at.minute) == (0, 0) and 0 < exp[0]["at"] - __import__("time").time() <= 25 * 3600
    assert h1["until"] == int(exp[0]["at"])
    # opening again shows who was hit
    again = _run(adv.open_door(c, 42, 15))
    assert again["outcome"] == "already" and [h["to"] for h in again["data"]["hits"]] == ["7", "8"]
    assert "m7 and m8" in again["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[15]
    assert w["kind"] == "snowball" and w["left"] == 0 and w["roleName"] == "Frost"
    # midnight: the sweep takes Frost off both
    assert _run(advent_rewards.sweep_expiries(c, now=exp[0]["at"] + 1)) == 2
    assert guild.members[7].roles == [] and guild.members[8].roles == []


def test_snowball_test_mode_frosts_nobody(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _snow_setup(adv, monkeypatch, live=False)
    c = _client(guild)
    r = _run(adv.open_door(c, 42, 15))
    assert "Test mode" in r["text"] and r["data"]["left"] == 2
    h = _run(advent_rewards.throw_snowball(c, 42, guild.members[7], 15))
    assert h["test"] and "Test mode" in h["text"] and h["left"] == 1
    assert guild.members[7].roles == [] and guild.members[7].dms == [] and adv.load_state()["expiries"] == []
    with pytest.raises(advent_rewards.SnowballError, match="already hit"):
        _run(advent_rewards.throw_snowball(c, 42, guild.members[7], 15))


def test_snowball_missing_role_falls_back_to_ukp(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount)) or True)
    guild = _snow_setup(adv, monkeypatch, live=True)
    guild.role = SimpleNamespace(id=1)                         # Frost has gone missing
    r = _run(adv.open_door(_client(guild), 42, 15))
    assert len(paid) == 1 and "instead" in r["text"]
    from lib.features import advent_rewards
    with pytest.raises(advent_rewards.SnowballError):
        _run(advent_rewards.throw_snowball(_client(guild), 42, guild.members[7], 15))


def test_snowball_failed_role_gives_the_snowball_back(adv, monkeypatch):
    import discord
    from lib.features import advent_rewards
    guild = _snow_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 15))

    async def boom(role, reason=None):
        raise discord.HTTPException(SimpleNamespace(status=500, reason="x"), "nope")
    guild.members[7].add_roles = boom
    with pytest.raises(advent_rewards.SnowballError, match="missed"):
        _run(advent_rewards.throw_snowball(c, 42, guild.members[7], 15))
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[15]
    assert w["left"] == 2 and w["hits"] == [] and adv.load_state("live")["expiries"] == []


def test_snowball_needs_a_snowball_door(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _snow_setup(adv, monkeypatch, live=False)
    with pytest.raises(advent_rewards.SnowballError, match="hasn't got any snowballs"):
        _run(advent_rewards.throw_snowball(_client(guild), 42, guild.members[7], 15))     # not opened


def test_api_snowball(adv, monkeypatch):
    from lib.activities import advent_web
    guild = _snow_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    _call(advent_web.open_window, _Req(app, 42, {"day": 15}))
    assert _call(advent_web.snowball, _Req(app, 42, {"day": 15}))[0] == 400
    assert _call(advent_web.snowball, _Req(app, 42, {"day": 15, "to": "42"}))[0] == 422
    assert _call(advent_web.snowball, _Req(app, 42, {"day": 15, "to": "555"}))[0] == 422   # not in the server
    status, body = _call(advent_web.snowball, _Req(app, 42, {"day": 15, "to": "7"}))
    assert status == 200 and body["snowball"]["to"] == "7" and body["snowball"]["left"] == 1
    w = {x["day"]: x for x in body["advent"]["windows"]}[15]
    assert w["hits"] == [{"to": "7", "name": "m7"}] and w["left"] == 1 and w["throws"] == 2


def test_grid_snowball_picker_throws_at_each_pick(adv, monkeypatch):
    guild = _snow_setup(adv, monkeypatch, live=False)
    _run(adv.open_door(_client(guild), 42, 15))
    view = adv.SnowballView(42, 15, 2)
    assert view.pick.max_values == 2
    edits = []
    view.pick = SimpleNamespace(values=[guild.members[7], guild.members[42]])
    inter = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        edit_message=AsyncMock(side_effect=lambda **k: edits.append(k)), send_message=AsyncMock()))
    _run(view._picked(inter))
    assert "Hit!" in edits[0]["content"] and "yourself" in edits[0]["content"]


def test_stats_counts_snowballs(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {15: "snowball"})
    state = {"opens": {"1": {"15": 0}, "2": {"15": 0}},
             "rewards": {"1": {"15": {"kind": "snowball", "hits": [{"to": 5}, {"to": 6}]}},
                         "2": {"15": {"kind": "snowball", "hits": [{"to": 7}]}}}}
    s = st.day_stats(state, 15)
    assert s["kind"] == "snowball" and s["frosted"] == 3 and s["paid"] == 0
    text = st.stats_text(s, {})
    assert "snowballs to throw" in text and "**3** snowballs hit" in text and "UKPence" not in text


# --- lump of coal (door 15): a dud door, one member wears Coal for 4 hours ---------------------------

def _coal_setup(adv, monkeypatch, live):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {15: "coal"})
    monkeypatch.setattr(config, "ADVENT_COAL_ROLE", 888)
    monkeypatch.setattr(config, "ADVENT_COAL_HOURS", 4)
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 15)
    guild = _Guild(888)
    guild.role.name, guild.role.colour, guild.role.secondary_colour = "Coal", 0xA8A39C, 0x4A4744
    for uid in (42, 7, 8):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild


def test_coal_is_door_14_for_four_hours():
    import config
    from lib.features import advent
    assert config.ADVENT_DOOR_REWARDS[14] == "coal" and advent.door_kind(14) == "coal" and advent.door_kind(15) == "ukp"
    assert config.ADVENT_COAL_ROLE == 1579817154600108083 and config.ADVENT_COAL_HOURS == 4 and "coal" in advent.DOOR_KINDS
    assert config.ADVENT_COAL_ROLE not in (config.ADVENT_FROST_ROLE, *config.ADVENT_FESTIVE_ROLES.values())


def test_coal_opens_with_one_lump_and_pays_nothing(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _coal_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 15))
    assert r["outcome"] == "opened" and r["kind"] == "coal" and r["amount"] == 0 and paid == []
    assert r["data"]["left"] == 1 and r["data"]["hits"] == [] and r["data"]["roleName"] == "Coal"
    assert r["data"]["roleColours"] == ["#a8a39c", "#4a4744"] and r["data"]["hours"] == 4
    assert "lump of coal" in r["text"] and "4 hours" in r["text"]
    assert guild.members[42].roles == [] and adv.load_state("live")["expiries"] == []


def test_coal_live_gives_coal_for_four_hours_and_the_sweep_takes_it_off(adv, monkeypatch):
    import time
    from lib.features import advent_rewards
    import config
    sent = []
    ch = SimpleNamespace(send=AsyncMock(side_effect=lambda *a, **k: sent.append((a, k))))
    monkeypatch.setattr(config, "ADVENT_GIFT_ANNOUNCE_CHANNEL", 123)
    monkeypatch.setattr(adv, "_channel", AsyncMock(return_value=ch))
    guild = _coal_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 15))
    for bad, why in ((guild.members[42], "yourself"), (guild.members[99], "Bots")):
        with pytest.raises(advent_rewards.CoalError, match=why):
            _run(advent_rewards.give_coal(c, 42, bad, 15))
    guild.members[8].roles.append(guild.role)                    # already sooty, from someone else
    with pytest.raises(advent_rewards.CoalError, match="already has a lump"):
        _run(advent_rewards.give_coal(c, 42, guild.members[8], 15))
    guild.members[8].roles.clear()
    before = time.time()
    g = _run(advent_rewards.give_coal(c, 42, guild.members[7], 15))
    assert g["left"] == 0 and not g["test"] and guild.members[7].roles == [guild.role]
    assert "4 hours" in g["text"]
    with pytest.raises(advent_rewards.CoalError, match="already given"):         # one lump per opener
        _run(advent_rewards.give_coal(c, 42, guild.members[8], 15))
    assert guild.members[8].roles == [] and guild.members[42].roles == []
    # announced without pings, and DMed naming who gave it
    assert len(sent) == 1 and "<@7>" in sent[0][0][0] and "m42" in sent[0][0][0]
    assert sent[0][1]["allowed_mentions"].users is False
    dm = guild.members[7].dms[0]
    assert "lump of coal" in dm and "m42" in dm and "window 15" in dm and "next 4 hours" in dm
    # the expiry is 4 hours on, not midnight, and it's in the state file
    exp = adv.load_state("live")["expiries"]
    assert len(exp) == 1 and exp[0]["user_id"] == 7 and exp[0]["role_id"] == 888
    assert before + 4 * 3600 - 2 <= exp[0]["at"] <= time.time() + 4 * 3600 + 2 and g["until"] == int(exp[0]["at"])
    # opening again shows who got it
    again = _run(adv.open_door(c, 42, 15))
    assert again["outcome"] == "already" and [h["to"] for h in again["data"]["hits"]] == ["7"]
    assert "m7" in again["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[15]
    assert w["kind"] == "coal" and w["left"] == 0 and w["roleName"] == "Coal" and w["hits"][0]["until"] == g["until"]
    # not yet: the 5-minute sweep leaves it; 4 hours on it comes off
    assert _run(advent_rewards.sweep_expiries(c, now=exp[0]["at"] - 60)) == 0
    assert guild.members[7].roles == [guild.role]
    assert _run(advent_rewards.sweep_expiries(c, now=exp[0]["at"] + 1)) == 1
    assert guild.members[7].roles == [] and adv.load_state("live")["expiries"] == []


def test_coal_test_mode_changes_nothing(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _coal_setup(adv, monkeypatch, live=False)
    c = _client(guild)
    r = _run(adv.open_door(c, 42, 15))
    assert "Test mode" in r["text"] and r["data"]["left"] == 1
    g = _run(advent_rewards.give_coal(c, 42, guild.members[7], 15))
    assert g["test"] and "Test mode" in g["text"] and g["left"] == 0
    assert guild.members[7].roles == [] and guild.members[7].dms == [] and adv.load_state()["expiries"] == []


def test_coal_missing_role_falls_back_and_errors(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda uid, amount, day: paid.append((uid, amount)) or True)
    guild = _coal_setup(adv, monkeypatch, live=True)
    guild.role = SimpleNamespace(id=1)                         # Coal has gone missing
    r = _run(adv.open_door(_client(guild), 42, 15))
    assert len(paid) == 1 and "instead" in r["text"]
    from lib.features import advent_rewards
    with pytest.raises(advent_rewards.CoalError):
        _run(advent_rewards.give_coal(_client(guild), 42, guild.members[7], 15))


def test_coal_failed_role_gives_the_lump_back(adv, monkeypatch):
    import discord
    from lib.features import advent_rewards
    guild = _coal_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 15))

    async def boom(role, reason=None):
        raise discord.HTTPException(SimpleNamespace(status=500, reason="x"), "nope")
    guild.members[7].add_roles = boom
    with pytest.raises(advent_rewards.CoalError, match="didn't land"):
        _run(advent_rewards.give_coal(c, 42, guild.members[7], 15))
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[15]
    assert w["left"] == 1 and w["hits"] == [] and adv.load_state("live")["expiries"] == []


def test_coal_needs_a_coal_door(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _coal_setup(adv, monkeypatch, live=False)
    with pytest.raises(advent_rewards.CoalError, match="hasn't got any coal"):
        _run(advent_rewards.give_coal(_client(guild), 42, guild.members[7], 15))     # not opened


def test_api_coal(adv, monkeypatch):
    from lib.activities import advent_web
    guild = _coal_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    _call(advent_web.open_window, _Req(app, 42, {"day": 15}))
    assert _call(advent_web.coal, _Req(app, 42, {"day": 15}))[0] == 400
    assert _call(advent_web.coal, _Req(app, 42, {"day": 15, "to": "42"}))[0] == 422
    assert _call(advent_web.coal, _Req(app, 42, {"day": 15, "to": "555"}))[0] == 422   # not in the server
    status, body = _call(advent_web.coal, _Req(app, 42, {"day": 15, "to": "7"}))
    assert status == 200 and body["coal"]["to"] == "7" and body["coal"]["left"] == 0
    w = {x["day"]: x for x in body["advent"]["windows"]}[15]
    assert [h["to"] for h in w["hits"]] == ["7"] and w["left"] == 0 and w["throws"] == 1
    assert _call(advent_web.coal, _Req(app, 42, {"day": 15, "to": "8"}))[0] == 422


def test_grid_coal_picker_gives_one(adv, monkeypatch):
    guild = _coal_setup(adv, monkeypatch, live=False)
    _run(adv.open_door(_client(guild), 42, 15))
    view = adv.CoalView(42, 15)
    assert view.pick.max_values == 1
    edits = []
    view.pick = SimpleNamespace(values=[guild.members[7]])
    inter = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        edit_message=AsyncMock(side_effect=lambda **k: edits.append(k)), send_message=AsyncMock()))
    _run(view._picked(inter))
    assert "Coal" in edits[0]["content"]


def test_stats_counts_coal(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {15: "coal"})
    state = {"opens": {"1": {"15": 0}, "2": {"15": 0}, "3": {"15": 0}},
             "rewards": {"1": {"15": {"kind": "coal", "hits": [{"to": 5}]}},
                         "2": {"15": {"kind": "coal", "hits": [{"to": 7}]}},
                         "3": {"15": {"kind": "coal", "hits": []}}}}
    s = st.day_stats(state, 15)
    assert s["kind"] == "coal" and s["coaled"] == 2 and s["coal_open"] == 1 and s["paid"] == 0
    text = st.stats_text(s, {})
    assert "lump of coal" in text and "**2** lumps of coal given" in text and "1 not given yet" in text
    assert "UKPence" not in text


# --- Krampus (door 13): everyone who opens it wears him, and passes him on by replying ------------------

DAY13 = UK.localize(dt.datetime(2026, 12, 13, 15, 0)).timestamp()


def _krampus_setup(adv, monkeypatch, live=True):
    import config
    from lib.features import advent_rewards
    monkeypatch.setattr(advent_rewards.time, "time", lambda: DAY13)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {13: "krampus"})
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_ROLE", 777)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_REPLY_MINS", 5)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_NO_BACKSIES_MINS", 10)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_HOLD_MINS", 0)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_BADGE_PAY", 0)
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 13)
    monkeypatch.setattr(advent_rewards, "_krampus_moves", {})
    monkeypatch.setattr(advent_rewards, "_krampus_lock", asyncio.Lock())
    guild = _Guild(777)
    guild.role.name, guild.role.colour, guild.role.secondary_colour = "Krampus", 0xF03A47, 0x8E1320
    guild.role.members = []
    for uid in (42, 7, 8):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild


def _hold(guild, *uids):
    for u in uids:
        guild.members[u].roles.append(guild.role)


def _reply(guild, author, to, sent_ago, now=DAY13, msg_id=1000):
    ref = SimpleNamespace(author=guild.members.get(to) or SimpleNamespace(id=to, bot=False),
                          created_at=dt.datetime.fromtimestamp(now - sent_ago, dt.timezone.utc))
    return SimpleNamespace(id=msg_id, guild=guild, author=guild.members[author],
                           reference=SimpleNamespace(resolved=None, message_id=5),
                           channel=SimpleNamespace(id=321, fetch_message=AsyncMock(return_value=ref)),
                           add_reaction=AsyncMock())


def test_krampus_is_door_16():
    import config
    from lib.features import advent
    assert config.ADVENT_DOOR_REWARDS[16] == "krampus" and advent.door_kind(16) == "krampus" and advent.door_kind(17) == "ukp"
    assert "krampus" in advent.DOOR_KINDS and config.ADVENT_KRAMPUS_ROLE == 1579824857846386710
    assert config.ADVENT_KRAMPUS_ROLE not in (config.ADVENT_COAL_ROLE, config.ADVENT_FROST_ROLE,
                                              *config.ADVENT_FESTIVE_ROLES.values())
    assert config.ADVENT_KRAMPUS_REPLY_MINS == 5 and config.ADVENT_DOOR_REWARDS[12] == "snowball"


def test_krampus_opening_puts_him_on_you_and_pays_nothing(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _krampus_setup(adv, monkeypatch)
    r = _run(adv.open_door(_client(guild), 42, 13))
    assert r["outcome"] == "opened" and r["kind"] == "krampus" and r["amount"] == 0 and paid == []
    assert guild.members[42].roles == [guild.role]
    assert "Krampus has got you" in r["text"] and "5 minutes" in r["text"]
    assert r["data"]["roleName"] == "Krampus" and r["data"]["roleColours"] == ["#f03a47", "#8e1320"]
    assert adv.load_state("live")["krampus"]["13"]["holders"] == [42]
    # nothing in the door, the card or the page hints at anything for keeping him
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[13]
    assert w["kind"] == "krampus" and w["minutes"] == 5 and w["roleName"] == "Krampus"
    for text in (r["text"], str(w)):
        assert "badge" not in text.lower() and "reward" not in text.lower()


def test_krampus_test_mode_changes_nothing(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch, live=False)
    r = _run(adv.open_door(_client(guild), 42, 13))
    assert r["outcome"] == "opened" and "Test mode" in r["text"] and guild.members[42].roles == []
    assert "krampus" not in adv.load_state("test") or not adv.load_state("test")["krampus"]
    _hold(guild, 42)                                   # even someone wearing the role can't pass it in test mode
    assert _run(advent_rewards.maybe_pass_krampus(_client(guild), _reply(guild, 42, 7, 30), now=DAY13)) is None
    assert guild.members[7].roles == [] and _run(advent_rewards.krampus_sweep(_client(guild), now=DAY13 + 86400)) == 0
    assert guild.members[42].roles == [guild.role]


def test_krampus_pass_moves_the_role_reacts_and_dms(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    c = _client(guild)
    _run(adv.open_door(c, 42, 13))
    msg = _reply(guild, 42, 7, sent_ago=60)
    assert advent_rewards.krampus_candidate(msg)
    moved = _run(advent_rewards.maybe_pass_krampus(c, msg, now=DAY13))
    assert moved["from"] == 42 and moved["to"] == 7
    assert guild.members[42].roles == [] and guild.members[7].roles == [guild.role]
    msg.add_reaction.assert_awaited_once_with("😈")
    dm = guild.members[7].dms[0]
    assert dm.startswith("😈 **m42** gave you Krampus.") and "reply to someone else's" in dm and "5 minutes" in dm
    assert guild.members[42].dms == []
    rec = adv.load_state("live")["krampus"]["13"]
    assert rec["holders"] == [7] and [(p["from"], p["to"]) for p in rec["passes"]] == [(42, 7)]
    # 42 hasn't got him any more (even before Discord's cache catches up), so a second reply moves nothing
    guild.members[42].roles.append(guild.role)          # a stale cache
    assert not advent_rewards.krampus_candidate(_reply(guild, 42, 8, 10))
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 42, 8, 10), now=DAY13 + 1)) is None
    assert guild.members[8].roles == []


@pytest.mark.parametrize("to,sent_ago,why", [
    (7, 5 * 60 + 1, "old message"),
    (99, 10, "bot"),
    (42, 10, "self"),
    (12345, 10, "not a member"),
])
def test_krampus_pass_rules(adv, monkeypatch, to, sent_ago, why):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    _hold(guild, 42, 8)
    msg = _reply(guild, 42, to, sent_ago)
    assert _run(advent_rewards.maybe_pass_krampus(_client(guild), msg, now=DAY13)) is None, why
    assert guild.members[42].roles == [guild.role] and guild.members[7].roles == []
    msg.add_reaction.assert_not_awaited()
    # just inside the window works
    ok = _run(advent_rewards.maybe_pass_krampus(_client(guild), _reply(guild, 42, 7, 5 * 60 - 1), now=DAY13))
    assert ok and ok["to"] == 7


def test_krampus_no_straight_back_for_ten_minutes(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    c = _client(guild)
    _hold(guild, 42)
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 42, 7, 10), now=DAY13))
    # 7 can't hand him straight back to 42...
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 7, 42, 10, now=DAY13 + 60), now=DAY13 + 60)) is None
    assert guild.members[7].roles == [guild.role] and guild.members[42].roles == []
    # ...but can to someone else, and back to 42 once ten minutes are up
    later = DAY13 + 10 * 60 + 5
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 7, 42, 10, now=later), now=later))
    assert guild.members[42].roles == [guild.role] and guild.members[7].roles == []


def test_krampus_only_passes_on_his_day(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    _hold(guild, 42)
    for when in (UK.localize(dt.datetime(2026, 12, 12, 23, 59)).timestamp(),
                 UK.localize(dt.datetime(2026, 12, 14, 0, 0, 30)).timestamp()):
        assert _run(advent_rewards.maybe_pass_krampus(_client(guild), _reply(guild, 42, 7, 10, now=when), now=when)) is None
    assert guild.members[7].roles == []
    # and nothing at all happens for someone without him, or a message that isn't a reply
    plain = _reply(guild, 7, 42, 10)
    assert not advent_rewards.krampus_candidate(plain)
    not_reply = _reply(guild, 42, 7, 10)
    not_reply.reference = None
    assert not advent_rewards.krampus_candidate(not_reply)


def test_krampus_sweep_badges_whoever_has_him_then_takes_him_off_everyone(adv, monkeypatch):
    import sys
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    c = _client(guild)
    for uid in (42, 7):
        _run(adv.open_door(c, uid, 13))
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 42, 8, 10), now=DAY13))   # 42 -> 8
    guild.role.members = [m for m in guild.members.values() if guild.role in m.roles]
    awards = []
    fake = SimpleNamespace(award_badge_with_notify=AsyncMock(
        side_effect=lambda client, uid, bid, reward=None: awards.append((uid, bid, reward))))
    monkeypatch.setitem(sys.modules, "lib.bot.event_handlers", fake)
    monkeypatch.setattr(advent_rewards, "_keeper_badge", lambda: "krampus_kept")
    end = UK.localize(dt.datetime(2026, 12, 14)).timestamp()
    # not before midnight
    assert _run(advent_rewards.krampus_sweep(c, now=end - 60)) == 0 and awards == []
    assert _run(advent_rewards.krampus_sweep(c, now=end + 30)) == 2
    assert sorted(awards) == [(7, "krampus_kept", 0), (8, "krampus_kept", 0)]
    assert all(guild.role not in m.roles for m in guild.members.values())
    rec = adv.load_state("live")["krampus"]["13"]
    assert rec["swept"] and sorted(rec["kept"]) == [7, 8] and sorted(rec["awarded"]) == [7, 8]
    # idempotent: running again gives nothing more
    assert _run(advent_rewards.krampus_sweep(c, now=end + 400)) == 0 and len(awards) == 2


def test_krampus_sweep_waits_for_the_badge_but_still_takes_the_role_off(adv, monkeypatch):
    import sys
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    c = _client(guild)
    _run(adv.open_door(c, 42, 13))
    guild.role.members = [guild.members[42]]
    awards = []
    monkeypatch.setitem(sys.modules, "lib.bot.event_handlers", SimpleNamespace(award_badge_with_notify=AsyncMock(
        side_effect=lambda client, uid, bid, reward=None: awards.append(uid))))
    monkeypatch.setattr(advent_rewards, "_keeper_badge", lambda: None)              # the secret blob isn't loaded
    end = UK.localize(dt.datetime(2026, 12, 14)).timestamp()
    assert _run(advent_rewards.krampus_sweep(c, now=end + 30)) == 0
    assert guild.members[42].roles == [] and adv.load_state("live")["krampus"]["13"]["kept"] == [42]
    monkeypatch.setattr(advent_rewards, "_keeper_badge", lambda: "krampus_kept")    # loaded later: given then
    assert _run(advent_rewards.krampus_sweep(c, now=end + 400)) == 1 and awards == [42]
    assert _run(advent_rewards.krampus_sweep(c, now=end + 800)) == 0 and awards == [42]


def test_krampus_missing_role_falls_back_to_ukp(adv, monkeypatch):
    import config
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    guild = _krampus_setup(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_ROLE", 0)
    r = _run(adv.open_door(_client(guild), 42, 13))
    assert r["outcome"] == "opened" and r["data"].get("fallback") and guild.members[42].roles == []


def test_stats_counts_krampus_passes(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {13: "krampus"})
    state = {"opens": {"1": {"13": 0}, "2": {"13": 0}},
             "rewards": {"1": {"13": {"kind": "krampus"}}, "2": {"13": {"kind": "krampus"}}},
             "krampus": {"13": {"holders": [3], "passes": [{"from": 1, "to": 2}, {"from": 2, "to": 3},
                                                          {"from": 1, "to": 3}]}}}
    s = st.day_stats(state, 13)
    assert s["kind"] == "krampus" and s["krampus_passes"] == 3 and s["krampus_passers"] == 2 and s["paid"] == 0
    text = st.stats_text(s, {})
    assert "Krampus" in text and "**3** times by 2 different people" in text
    assert "badge" not in text.lower() and "UKPence" not in text


# --- secret message (door 18): one anonymous DM per opener, filtered and privately logged -----------------

def _ok_mod(calls=None):
    async def moderate(text):
        if calls is not None:
            calls.append(text)
        return {"harassment": (False, 0.01), "hate": (False, 0.0)}
    return moderate


def sec_all_block():
    from lib.features import advent_secret
    return advent_secret._ALL_BLOCK


def test_secret_live_config_only_blocks_minors_and_self_harm(adv, monkeypatch):
    """Owen, 18 Dec: remove all blockers; sexual/minors and self-harm still refuse."""
    import config
    from lib.features import advent_secret as sec
    for cat in ("hate", "harassment/threatening", "violence", "hate/threatening"):
        assert sec.moderation_verdict({cat: (True, 0.99)}) is None
    assert sec.moderation_verdict({"sexual/minors": (True, 0.9)}) == "sexual/minors"
    assert sec.moderation_verdict({"self-harm/intent": (True, 0.9)}) == "self-harm/intent"
    clean, blocked = _run(sec.check_text("you n1gger", moderate=_ok_mod()))
    assert blocked is None and config.ADVENT_SECRET_SERVER_FILTER is False


def _secret_setup(adv, monkeypatch, live, per=1):
    import config
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {18: "secret_message"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_SECRET_MAX_CHARS", 300)
    monkeypatch.setattr(config, "ADVENT_SECRET_PER_PERSON", per)
    monkeypatch.setattr(config, "ADVENT_SECRET_SERVER_FILTER", True)
    monkeypatch.setattr(config, "ADVENT_SECRET_BLOCK", sec_all_block())
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 18)
    # a day before the advent's end, whenever the tests run: from 26 December the messages have lapsed
    from lib.features import advent_secret
    before_the_end = advent_secret.send_until() - 86400
    monkeypatch.setattr(advent_secret, "time", SimpleNamespace(time=lambda: before_the_end))
    guild = _Guild(1)
    for uid in (42, 7, 8):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild


class _ShutDMs(_Member):
    async def send(self, content=None, **kw):
        import discord
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages to this user")


def test_secret_message_is_door_18():
    import config
    from lib.features import advent, advent_secret
    assert config.ADVENT_DOOR_REWARDS[18] == "secret_message" and advent.door_kind(18) == "secret_message"
    assert "secret_message" in advent.DOOR_KINDS and advent_secret.max_chars() == config.ADVENT_SECRET_MAX_CHARS == 300


def test_secret_opens_with_one_message_and_pays_nothing(adv, monkeypatch):
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    guild = _secret_setup(adv, monkeypatch, live=True)
    r = _run(adv.open_door(_client(guild), 42, 18))
    assert r["outcome"] == "opened" and r["kind"] == "secret_message" and r["amount"] == 0 and paid == []
    assert r["data"]["left"] == 1 and r["data"]["secretMax"] == 300 and not r["data"]["secretSent"]
    assert "anonymous" in r["text"] and "mods can see" in r["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[18]
    assert w["kind"] == "secret_message" and w["left"] == 1
    # the send window runs to the end of the advent: midnight UK after the 25th
    assert w["secretUntil"] == int(UK.localize(dt.datetime(adv.year(), 12, 26)).timestamp())


def test_secret_text_length_cap_and_links(adv, monkeypatch):
    from lib.features import advent_secret as sec
    assert sec.shape_error("   ") == "Write something first."
    assert sec.shape_error("a" * 300) is None
    assert "Keep it to 300" in sec.shape_error("a" * 301)
    for bad in ("look https://x.com", "join discord.gg/abc", "www.example.org", "go to evil.ru/x",
                "discord.com/invite/abc", "see bit.ly/zz"):
        assert "No links" in sec.shape_error(bad), bad
    assert sec.shape_error("you're the best, merry christmas. see you at 5.30") is None


def test_secret_text_neutralises_mentions_and_markdown(adv):
    from lib.features import advent_secret as sec
    t = sec.tidy("hey <@123> and <@!456> <@&789> in <#111>   @everyone @here **bold** ||spoiler||\n\nbye")
    assert "<@" not in t and "<#" not in t and "@someone" in t and "@role" in t and "#channel" in t
    assert "@everyone" not in t and "@here" not in t                 # escaped with a zero-width space
    assert "\\*\\*bold\\*\\*" in t and "\\|\\|spoiler\\|\\|" in t and "\n" not in t
    assert sec.tidy("# big header").startswith("\\#") and sec.tidy("-# small").startswith("\\-")
    assert sec.tidy("> quote").startswith("\\>")


def test_secret_filter_rejects_and_logs_and_lets_them_rewrite(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))

    async def flags_threat(text):
        return {"violence": (True, 0.9), "harassment": (False, 0.2)}
    with pytest.raises(sec.SecretError) as e:
        _run(sec.send_secret(c, 42, guild.members[7], 18, "i know where you live", moderate=flags_threat))
    assert e.value.rewrite and "Rewrite" in str(e.value) and guild.members[7].dms == []
    # the server's own hate-speech filter stops it before the moderation call
    calls = []
    with pytest.raises(sec.SecretError):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "you n1gger", moderate=_ok_mod(calls)))
    assert calls == [] and guild.members[7].dms == []
    # self-harm gets a gentler answer
    async def flags_self_harm(text):
        return {"self-harm/intent": (True, 0.9)}
    with pytest.raises(sec.SecretError, match="someone you trust"):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "go and ...", moderate=flags_self_harm))
    # a high harassment score is refused, a low one isn't
    import config
    monkeypatch.setattr(config, "ADVENT_SECRET_HARASSMENT_SCORE", 0.85)
    assert sec.moderation_verdict({"harassment": (False, 0.95)}) == "harassment"
    monkeypatch.setattr(config, "ADVENT_SECRET_HARASSMENT_SCORE", None)
    assert sec.moderation_verdict({"harassment": (True, 0.99)}) is None
    assert sec.moderation_verdict({"harassment/threatening": (True, 0.9)}) == "harassment/threatening"
    monkeypatch.setattr(config, "ADVENT_SECRET_HARASSMENT_SCORE", 0.85)
    assert sec.moderation_verdict({"harassment": (True, 0.4)}) is None
    log = sec.read_log()
    assert [e["status"] for e in log] == ["rejected"] * 3
    assert log[0]["from"] == 42 and log[0]["to"] == 7 and log[0]["text"] == "i know where you live"
    assert "violence" in log[0]["reason"] and "slur" in log[1]["reason"]
    # still not spent: a kind rewrite goes through
    s = _run(sec.send_secret(c, 42, guild.members[7], 18, "you're lovely", moderate=_ok_mod()))
    assert not s["test"] and len(guild.members[7].dms) == 1


def test_secret_moderation_down_fails_closed(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))

    async def down(text):
        raise sec.ModerationUnavailable("timeout")
    with pytest.raises(sec.SecretError, match="Try again"):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "hello", moderate=down))
    assert guild.members[7].dms == [] and sec.read_log() == []
    assert not adv.reward_of(adv.load_state("live"), 42, 18).get("sent")
    monkeypatch.delenv("OPENAI_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(sec.SecretError, match="Try again"):            # no key at all: refused too
        _run(sec.send_secret(c, 42, guild.members[7], 18, "hello"))


def test_secret_targets_not_self_bots_or_outsiders(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))
    for bad, words in ((guild.members[42], "yourself"), (guild.members[99], "Bots"),
                       (SimpleNamespace(id=5, bot=False), "in the server"), (None, "Pick someone")):
        with pytest.raises(sec.SecretError, match=words):
            _run(sec.send_secret(c, 42, bad, 18, "hi", moderate=_ok_mod()))
    assert sec.read_log() == []


def test_secret_live_sends_one_anonymous_dm_once_and_logs_it(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))
    s = _run(sec.send_secret(c, 42, guild.members[7], 18, "your  pancakes\nare the <@1> best", moderate=_ok_mod()))
    dm = guild.members[7].dms[0]
    assert dm.startswith("🤫 Someone opened window 18") and "> your pancakes are the @someone best" in dm
    assert "can't reply" in dm and "m42" not in dm and "42" not in dm.replace("window 18", "")
    assert s["to"] == "7" and "Sent" in s["text"]
    with pytest.raises(sec.SecretError, match="already sent"):
        _run(sec.send_secret(c, 42, guild.members[8], 18, "another", moderate=_ok_mod()))
    assert guild.members[8].dms == []
    log = sec.read_log()
    assert len(log) == 1 and log[0]["status"] == "sent" and log[0]["from"] == 42 and log[0]["to"] == 7
    assert log[0]["mode"] == "live" and log[0]["at"] > 0 and "pancakes" in log[0]["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[18]
    assert w["secretSent"] and w["secretTo"] == "7" and w["left"] == 0 and "pancakes" not in str(w)


def test_secret_three_per_person(adv, monkeypatch):
    """Oggers, 18 Dec: three secret messages per opener."""
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True, per=3)
    guild.members[9] = _ShutDMs(9)
    c = _client(guild)
    r = _run(adv.open_door(c, 42, 18))
    assert r["data"]["left"] == 3 and "3 secret messages" in r["text"]
    _run(sec.send_secret(c, 42, guild.members[7], 18, "one", moderate=_ok_mod()))
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[18]
    assert not w["secretSent"] and w["left"] == 2 and w["secretCount"] == 1 and w["secretTo"] == "7"
    with pytest.raises(sec.SecretError, match="pick someone else"):                      # undelivered: not spent
        _run(sec.send_secret(c, 42, guild.members[9], 18, "two", moderate=_ok_mod()))
    assert len(sec.sends_of(adv.reward_of(adv.load_state("live"), 42, 18))) == 1
    _run(sec.send_secret(c, 42, guild.members[8], 18, "two", moderate=_ok_mod()))
    assert "1 left" in sec.door_text(sec.secret_view(adv.reward_of(adv.load_state("live"), 42, 18)))
    _run(sec.send_secret(c, 42, guild.members[7], 18, "three", moderate=_ok_mod()))
    with pytest.raises(sec.SecretError, match="all 3"):
        _run(sec.send_secret(c, 42, guild.members[8], 18, "four", moderate=_ok_mod()))
    assert len(guild.members[7].dms) == 2 and len(guild.members[8].dms) == 1
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[18]
    assert w["secretSent"] and w["left"] == 0 and w["secretCount"] == 3


def test_secret_old_record_counts_as_one_sent(adv, monkeypatch):
    from lib.features import advent_secret as sec
    _secret_setup(adv, monkeypatch, live=True, per=3)
    v = sec.secret_view({"kind": "secret_message", "sent": {"to": 5, "name": "x", "at": 1}, "until": 9})
    assert v["left"] == 2 and not v["secretSent"] and v["secretTo"] == "5"


def test_secret_shut_dms_give_the_message_back(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    guild.members[7] = _ShutDMs(7)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))
    with pytest.raises(sec.SecretError, match="pick someone else"):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "hello you", moderate=_ok_mod()))
    assert not adv.reward_of(adv.load_state("live"), 42, 18).get("sent")
    assert sec.read_log()[-1]["status"] == "undelivered"
    _run(sec.send_secret(c, 42, guild.members[8], 18, "hello you", moderate=_ok_mod()))
    assert len(guild.members[8].dms) == 1


def test_secret_test_mode_sends_nothing_but_says_what_would_go(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=False)
    c = _client(guild)
    _run(adv.open_door(c, 42, 18))
    s = _run(sec.send_secret(c, 42, guild.members[7], 18, "merry christmas", moderate=_ok_mod()))
    assert s["test"] and "Test mode" in s["text"] and "> merry christmas" in s["preview"]
    assert guild.members[7].dms == [] and sec.read_log()[-1]["status"] == "test"


def test_secret_needs_the_door_and_lapses_after_the_advent(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=True)
    c = _client(guild)
    with pytest.raises(sec.SecretError, match="hasn't got a secret"):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "hi", moderate=_ok_mod()))       # not opened
    _run(adv.open_door(c, 42, 18))
    late = UK.localize(dt.datetime(adv.year(), 12, 26, 0, 1)).timestamp()
    with pytest.raises(sec.SecretError, match="advent's over"):
        _run(sec.send_secret(c, 42, guild.members[7], 18, "hi", moderate=_ok_mod(), now=late))


def test_secret_log_lookup(adv, monkeypatch):
    import config
    from lib.features import advent_secret as sec
    monkeypatch.setattr(config, "ADVENT_OPERATOR_IDS", {1})
    sec.write_log("sent", 42, 7, 18, "hello there", now=100)
    sec.write_log("rejected", 8, 42, 18, "nasty", "moderation: hate", now=200)
    sec.write_log("sent", 8, 9, 18, "other", now=300)
    hits = sec.lookup(42)
    assert [e["at"] for e in hits] == [200, 100]
    text = sec.lookup_text(42, hits)
    assert "hello there" in text and "nasty" in text and "other" not in text and "rejected" in text


def test_api_secret(adv, monkeypatch):
    from lib.activities import advent_web
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=False)
    monkeypatch.setattr(sec, "_openai_moderation", _ok_mod())
    app = _api(adv, monkeypatch, guild)
    assert _call(advent_web.open_window, _Req(app, 42, {"day": 18}))[0] == 200
    assert _call(advent_web.secret, _Req(app, 42, {"day": 18, "to": "7"}))[0] == 400            # no text
    assert _call(advent_web.secret, _Req(app, 42, {"day": 18, "to": "42", "text": "hi"}))[0] == 422
    status, body = _call(advent_web.secret, _Req(app, 42, {"day": 18, "to": "7", "text": "x https://a.co"}))
    assert status == 422 and body["rewrite"] is True
    status, body = _call(advent_web.secret, _Req(app, 42, {"day": 18, "to": "7", "text": "hi friend"}))
    assert status == 200 and body["secret"]["test"] and body["secret"]["to"] == "7"
    w = {x["day"]: x for x in body["advent"]["windows"]}[18]
    assert w["secretSent"] and w["left"] == 0


def test_grid_secret_picker_opens_a_box_then_sends(adv, monkeypatch):
    from lib.features import advent_secret as sec
    guild = _secret_setup(adv, monkeypatch, live=False)
    monkeypatch.setattr(sec, "_openai_moderation", _ok_mod())
    _run(adv.open_door(_client(guild), 42, 18))
    view = adv.SecretView(42, 18)
    modals = []
    view.pick = SimpleNamespace(values=[guild.members[7]])
    inter = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        send_modal=AsyncMock(side_effect=lambda m: modals.append(m)), send_message=AsyncMock()))
    _run(view._picked(inter))
    modal = modals[0]
    assert modal.body.max_length == 300
    modal.body._value = "hello you"
    edits = []
    inter2 = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        edit_message=AsyncMock(side_effect=lambda **k: edits.append(k)), send_message=AsyncMock()))
    _run(modal.on_submit(inter2))
    assert "Test mode" in edits[0]["content"] and "> hello you" in edits[0]["content"]


def test_stats_counts_secret_messages_never_their_text(adv, monkeypatch):
    import config
    st = _stats_mod(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {18: "secret_message"})
    state = {"opens": {"1": {"18": 0}, "2": {"18": 0}, "3": {"18": 0}},
             "rewards": {"1": {"18": {"kind": "secret_message", "sent": {"to": 5, "name": "x", "at": 1}}},
                         "2": {"18": {"kind": "secret_message", "sent": {"to": 7, "name": "y", "at": 2}}},
                         "3": {"18": {"kind": "secret_message", "sent": None}}}}
    s = st.day_stats(state, 18)
    assert s["kind"] == "secret_message" and s["secrets_sent"] == 2 and s["secrets_open"] == 1 and s["paid"] == 0
    text = st.stats_text(s, {})
    assert "secret message" in text and "**2** secret messages sent" in text and "1 not sent yet" in text


# --- naughty or nice (door 24): Santa's list of everyone who's opened a live window ---------------------------

def _nn_setup(adv, monkeypatch, live):
    import config
    from lib.features import advent_naughty_nice as nn
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {24: "naughty_nice"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(config, "ADVENT_NAUGHTY_NICE_SALT", "test-salt")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 24)
    nn._viewers.clear()
    guild = _Guild(1)
    for uid in (42, 7, 8, 9, 10):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild, nn


def _paper_png(w, h):
    import io as _io
    from PIL import Image
    from lib.features import advent_naughty_nice as nn
    buf = _io.BytesIO()
    Image.new("RGB", (w, h), nn.PAPER).save(buf, format="PNG")
    buf.seek(0)
    return buf


def _fake_chrome(monkeypatch, shots):
    from lib.core import image_processing

    async def shot(page, size=(1600, 1000), **kw):
        shots.append(page)
        return _paper_png(size[0], 400)
    monkeypatch.setattr(image_processing, "screenshot_html", shot)


def test_naughty_nice_is_door_24():
    import config
    from lib.features import advent, advent_stats
    assert config.ADVENT_DOOR_REWARDS[24] == "naughty_nice" and advent.door_kind(24) == "naughty_nice"
    assert "naughty_nice" in advent.DOOR_KINDS and "naughty_nice" in advent_stats.KIND_LABELS
    assert advent.LAST_DAY == 25


def test_naughty_nice_placement_is_stable_and_about_half_and_half(adv, monkeypatch):
    import config
    from lib.features import advent_naughty_nice as nn
    monkeypatch.setattr(config, "ADVENT_NAUGHTY_NICE_SALT", "test-salt")
    ids = [10**17 + i * 7919 for i in range(4000)]
    first = [nn.list_for(u, 2026) for u in ids]
    assert first == [nn.list_for(u, 2026) for u in ids]                  # never flips between looks
    assert set(first) == {"naughty", "nice"}
    assert 0.45 < first.count("nice") / len(first) < 0.55
    monkeypatch.setattr(config, "ADVENT_NAUGHTY_NICE_SALT", "another")
    assert first != [nn.list_for(u, 2026) for u in ids]                  # the salt decides, not anything they did


def test_naughty_nice_vic_can_move_someone(adv, monkeypatch):
    guild, nn = _nn_setup(adv, monkeypatch, live=True)
    live = adv.load_state("live")
    live["opens"] = {"7": {"3": 80}, "8": {"1": 60}}
    adv.save_state(live, "live")
    before = {u: nn.list_for(u) for u in (7, 8)}
    other = {"naughty": "nice", "nice": "naughty"}
    key = nn.list_key(nn.entries(_client(guild)))
    assert not nn.moved_since(0)
    nn.move(7, other[before[7]], "a very good drawing")
    assert nn.list_for(7) == other[before[7]] and nn.list_for(8) == before[8]
    assert nn.list_for(7, adv.year() + 1) == nn.list_for(7, adv.year() + 1)    # only this year's list
    assert nn.moved_since(0) and nn.list_key(nn.entries(_client(guild))) != key
    nn.move(7, before[7])
    assert nn.list_for(7) == before[7]
    with pytest.raises(ValueError):
        nn.move(7, "lovely")


def test_naughty_nice_lists_every_live_opener_and_no_one_else(adv, monkeypatch):
    guild, nn = _nn_setup(adv, monkeypatch, live=True)
    live = adv.load_state("live")
    live["opens"] = {"7": {"3": 80}, "8": {"1": 60, "2": 0}, "99": {"4": 70}, "555": {"5": 90}, "10": {}}
    adv.save_state(live, "live")
    test = adv.load_state("test")
    test["opens"] = {"9": {"6": 50}}                                      # test-mode only: never counts
    adv.save_state(test, "test")
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    ids = [e["id"] for e in nn.entries(_client(guild))]
    assert sorted(ids) == [7, 8]                                          # 99 is a bot, 555 left, 10 opened nothing
    r = _run(adv.open_door(_client(guild), 42, 24))                       # door 24's own openers go on too
    assert r["outcome"] == "opened" and r["kind"] == "naughty_nice" and r["amount"] == 0
    assert sorted(e["id"] for e in nn.entries(_client(guild))) == [7, 8, 42]
    assert r["data"] == {"list": nn.list_for(42), "listed": True, "count": 3}
    assert f"You're on the **{nn.list_for(42)}** list" in r["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[24]
    assert w["kind"] == "naughty_nice" and w["list"] == nn.list_for(42) and w["listed"] is True


def test_naughty_nice_test_mode_changes_nothing(adv, monkeypatch):
    guild, nn = _nn_setup(adv, monkeypatch, live=False)
    live = adv.load_state("live")
    live["opens"] = {"7": {"3": 80}}
    adv.save_state(live, "live")
    paid = []
    monkeypatch.setattr(adv, "_pay", lambda *a: paid.append(a) or True)
    r = _run(adv.open_door(_client(guild), 42, 24))
    assert r["outcome"] == "opened" and r["amount"] == 0 and paid == []
    assert r["data"]["listed"] is False and r["data"]["count"] == 1      # a tester who never opened live isn't on it
    assert "You'd be on the" in r["text"] and "Test mode" in r["text"]
    assert adv.load_state("live")["opens"] == {"7": {"3": 80}}             # the live list is untouched
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[24]
    assert w["kind"] == "naughty_nice" and w["listed"] is False


def test_naughty_nice_names_are_escaped_and_cleaned(adv, monkeypatch):
    from lib.features import advent_naughty_nice as nn
    assert nn.clean_name("  a\nb\x00c  ") == "a bc"
    assert len(nn.clean_name("x" * 100)) == nn.NAME_LEN
    # fancy lettering drew as boxes (Oggers, 24 Dec 2026): plain letters instead, and emoji stay
    assert nn.clean_name("\U0001d598\U0001d599\U0001d597\U0001d586\U0001d59c\U0001d578\U0001d58a\U0001d597\U0001d597\U0001d59e\U0001f353") == "strawMerry\U0001f353"
    assert nn.clean_name("Ace \u1a33\u0b13") == "Ace"                          # letters neither face has
    assert nn.clean_name("\u041a\u0438\u0440\u0430") == "\u041a\u0438\u0440\u0430"        # Tiny5 has Cyrillic
    assert nn.clean_name("\u0645\u0631\u062d\u0628\u0627") == "\u0645\u0631\u062d\u0628\u0627"  # nothing would be left: kept
    es = [{"id": 1, "name": "<script>alert(1)</script>", "side": "nice"}]
    page = nn.build_html(es, cal_year=2026)
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize("n", [0, 1, 5, 40, 61, 150, 300, 380, 1000])
def test_naughty_nice_layout_copes_with_any_size(adv, n):
    from lib.features import advent_naughty_nice as nn
    es = [{"id": i, "name": f"Member number {i} of the server", "side": nn.list_for(i, 2026)} for i in range(n)]
    lay = nn.layout(es)
    assert nn.MIN_H <= lay["height"] <= nn.NAMES_Y + nn.MAX_ROWS * 10 + nn.FOOT
    drawn = [it for it in lay["items"] if not it["more"]]
    more = sum(int(it["text"].lstrip("+").split()[0].replace(",", "")) for it in lay["items"] if it["more"])
    assert len(drawn) + more == n                                         # everyone is drawn or counted
    for it in lay["items"]:                                               # nothing spills over into the other side
        assert nn.SIDE_X[it["side"]] <= it["x"] and it["x"] + it["w"] <= nn.SIDE_X[it["side"]] + nn.SIDE_W
    if n <= 300:
        assert more == 0
    if n <= 40:
        assert lay["tier"] == "large"
    nn.build_html(es, lay, 2026)


def test_naughty_nice_picture_is_shared_and_redrawn_sparingly(adv, monkeypatch):
    import config
    guild, nn = _nn_setup(adv, monkeypatch, live=True)
    shots = []
    _fake_chrome(monkeypatch, shots)
    monkeypatch.setattr(nn, "MIN_GAP", 0)
    live = adv.load_state("live")
    live["opens"] = {"7": {"3": 80}, "8": {"1": 60}, "42": {"2": 50}}
    adv.save_state(live, "live")
    c = _client(guild)
    png = _run(nn.render_png(c, 42))
    assert png.startswith(b"\x89PNG") and len(shots) == 1
    _run(nn.render_png(c, 7))
    _run(nn.render_png(c, 42))
    assert len(shots) == 1                                                # one shared picture for everyone
    # someone new opens: when they look, it's redrawn so their name's on it
    live["opens"]["9"] = {"24": 0}
    adv.save_state(live, "live")
    _run(nn.render_png(c, 9))
    assert len(shots) == 2 and "m9" in shots[-1]
    # a rename while the picture's fresh waits for the refresh; once it's old it's redrawn
    guild.members[7].display_name = "Renamed"
    _run(nn.render_png(c, 42))
    assert len(shots) == 2
    meta = nn._meta()
    meta["built"] -= config.ADVENT_NAUGHTY_NICE_REFRESH_SECS + 1
    with open(nn._paths()[1], "w") as f:
        import json
        json.dump(meta, f)
    _run(nn.render_png(c, 42))
    assert len(shots) == 3 and "Renamed" in shots[-1]


def test_naughty_nice_highlights_only_the_viewer(adv, monkeypatch):
    import io as _io
    from PIL import Image
    from lib.features import advent_naughty_nice as nn
    base = _paper_png(1600, 1200).getvalue()
    marked = Image.open(_io.BytesIO(nn.mark(base, [44, 104, 40, 13], "nice", True))).convert("RGB")
    assert marked.getpixel((60 * 4, 110 * 4)) == nn.MARKER               # their cell is highlighted
    assert marked.getpixel((250 * 4, 110 * 4)) == nn.PAPER               # the rest isn't
    plain = Image.open(_io.BytesIO(nn.mark(base, None, "naughty", False))).convert("RGB")
    assert plain.getpixel((60 * 4, 110 * 4)) == nn.PAPER
    assert plain.getpixel((60 * 4, 110 * 4)) != marked.getpixel((60 * 4, 110 * 4))


def test_api_naughty_nice_picture(adv, monkeypatch):
    from lib.activities import advent_web
    guild, nn = _nn_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild, allowed=(42, 7))

    async def render(client, uid):
        return b"\x89PNG " + str(uid).encode()

    monkeypatch.setattr(nn, "render_png", render)

    class _PicReq(_Req):
        def __init__(self, app, uid, day):
            super().__init__(app, uid)
            self.match_info = {"day": str(day)}

    assert _call(advent_web.naughty_nice, _PicReq(app, 42, 24))[0] == 404     # not opened yet
    status, body = _call(advent_web.open_window, _Req(app, 42, {"day": 24}))
    assert status == 200 and body["result"]["kind"] == "naughty_nice"
    resp = _run(advent_web.naughty_nice(_PicReq(app, 42, 24)))
    assert resp.status == 200 and resp.content_type == "image/png" and resp.body == b"\x89PNG 42"
    assert _call(advent_web.naughty_nice, _PicReq(app, 7, 24))[0] == 404      # someone else's door

    async def broken(*a, **k):
        raise RuntimeError("chrome")

    monkeypatch.setattr(nn, "render_png", broken)
    assert _call(advent_web.naughty_nice, _PicReq(app, 42, 24))[0] == 503


def test_naughty_nice_stats(adv, monkeypatch):
    from lib.features import advent_stats
    guild, nn = _nn_setup(adv, monkeypatch, live=True)
    state = {"opens": {str(u): {"24": 0} for u in (7, 8, 9, 42)},
             "rewards": {str(u): {"24": {"kind": "naughty_nice"}} for u in (7, 8, 9, 42)}}
    s = advent_stats.day_stats(state, 24)
    assert s["kind"] == "naughty_nice" and s["naughty"] + s["nice"] == 4
    text = advent_stats.stats_text(s, {})
    assert "nice list" in text and "naughty list" in text


# --- colour overlays ----------------------------------------------------------

def test_overlay_only_when_the_members_colour_outranks_the_event_role():
    import asyncio, types
    from lib.features import advent_rewards as ar

    every = []

    class Role:
        def __init__(self, id, pos, colour, name="r"):
            self.id, self.position, self.name = id, pos, name
            self.colour = types.SimpleNamespace(value=colour)
            self.secondary_colour = None
            every.append(self)
        def is_default(self): return False
        async def edit(self, position=None, reason=None):
            # Discord-style move: the roles it passes shift one place to close the gap.
            old = self.position
            for r in every:
                if r is not self and old < r.position <= position:
                    r.position -= 1
                elif r is not self and position <= r.position < old:
                    r.position += 1
            self.position = position
        async def delete(self, reason=None): guild.deleted.append(self.id)

    class Member:
        def __init__(self, id, roles): self.id, self.roles = id, roles
        async def add_roles(self, *rs, reason=None): self.roles += list(rs)

    class Guild:
        def __init__(self):
            self.made, self.deleted = [], []
            self.me = types.SimpleNamespace(top_role=Role(9, 200, 0))
        async def create_role(self, name, colour, **kw):
            r = Role(1000 + len(self.made), 1, colour.value, name); self.made.append(r); return r
        def get_role(self, rid): return next((r for r in self.made if r.id == rid), None)
        async def fetch_roles(self): return list(every)

    guild = Guild()
    krampus = Role(1, 130, 0xC6FF3D, "Krampus")
    low = Member(5, [Role(2, 100, 0xFF0000)])
    high = Member(6, [Role(3, 150, 0xFF0000)])
    above_bot = Member(7, [Role(4, 199, 0xFF0000)])
    run = asyncio.run
    assert run(ar.overlay_on(guild, low, krampus, set(), "t")) is None
    rid = run(ar.overlay_on(guild, high, krampus, set(), "t"))
    copy = guild.get_role(rid)
    assert copy.position == high.roles[0].position + 1 and copy.name == "Krampus" and copy in high.roles
    # Stale cached position: the member's colour role really sits higher than the cache says.
    stale = Role(11, 120, 0xFF0000)
    mid = Member(8, [stale])
    stale.position = 160          # what the server would report
    rid2 = run(ar.overlay_on(guild, mid, krampus, {rid}, "t"))
    assert guild.get_role(rid2).position == stale.position + 1
    assert run(ar.overlay_on(guild, above_bot, krampus, set(), "t")) is None
    assert run(ar.overlay_off(guild, rid, "t")) and guild.deleted == [rid]


def test_krampus_new_holder_keeps_him_five_minutes(adv, monkeypatch):
    import config
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    monkeypatch.setattr(config, "ADVENT_KRAMPUS_HOLD_MINS", 5)
    c = _client(guild)
    _hold(guild, 42)
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 42, 7, 10), now=DAY13))  # no record: free to pass
    assert "first 5 minutes" in guild.members[7].dms[0]
    soon = DAY13 + 4 * 60
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 7, 8, 10, now=soon), now=soon)) is None
    assert guild.members[7].roles == [guild.role] and guild.members[8].roles == []
    later = DAY13 + 5 * 60 + 1
    assert _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 7, 8, 10, now=later), now=later))
    assert advent_rewards.pass_error(guild.members[8], guild.members[42], DAY13, DAY13 + 60, None, DAY13) == "cooldown"


def test_krampus_can_be_dumped_on_someone_who_has_him(adv, monkeypatch):
    from lib.features import advent_rewards
    guild = _krampus_setup(adv, monkeypatch)
    c = _client(guild)
    _hold(guild, 42, 8)
    moved = _run(advent_rewards.maybe_pass_krampus(c, _reply(guild, 42, 8, 10), now=DAY13))
    assert moved and moved["doubled"] and moved["to"] == 8
    assert guild.members[42].roles == [] and guild.members[8].roles == [guild.role]
    assert "one fewer" in guild.members[8].dms[0]
    assert adv.load_state("live")["krampus"]["13"]["holders"].count(8) == 1


# --- Christmas cracker (door 22): pull with a member, a coin flip for UKPence or the joke --------------------

def _cracker_setup(adv, monkeypatch, live, paid=None):
    import config
    from lib.economy import economy_manager
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {22: "cracker"})
    monkeypatch.setattr(config, "ADVENT_MODE", "live" if live else "test")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 22)
    monkeypatch.setattr(adv, "_pay", lambda *a: (paid.append(("opener",) + a) if paid is not None else None) or True)
    monkeypatch.setattr(economy_manager, "add_bb",
                        lambda uid, amount, **k: (paid.append((uid, amount)) if paid is not None else None) or True)
    guild = _Guild(1)
    for uid in (42, 7, 8, 9):
        guild.members[uid] = _Member(uid)
    guild.members[99] = _Member(99, bot=True)
    return guild


class _Flip:
    """A stand-in rng: random() decides the coin flip (below 0.5, the opener wins); the rest is a seeded rng."""

    def __init__(self, flip, seed=1):
        self.flip, self.r = flip, random.Random(seed)

    def random(self):
        return self.flip

    def randint(self, a, b):
        return self.r.randint(a, b)

    def choice(self, seq):
        return self.r.choice(seq)


def test_cracker_is_door_22():
    import config
    from lib.features import advent, advent_cracker
    assert config.ADVENT_DOOR_REWARDS[22] == "cracker" and advent.door_kind(22) == "cracker"
    assert "cracker" in advent.DOOR_KINDS and "cracker" not in advent.ROLLS_UKP
    assert 38 <= len(advent_cracker.JOKES) <= 45 and len(set(advent_cracker.JOKES)) == len(advent_cracker.JOKES)
    assert all(q.endswith("?") and a for q, a in advent_cracker.JOKES)


def test_cracker_opens_with_one_cracker_and_pays_nothing(adv, monkeypatch):
    paid = []
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=paid)
    r = _run(adv.open_door(_client(guild), 42, 22))
    assert r["outcome"] == "opened" and r["kind"] == "cracker" and r["amount"] == 0 and paid == []
    assert r["data"] == {"crackerPulled": False, "left": 1} and "coin flip" in r["text"]
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[22]
    assert w["kind"] == "cracker" and w["left"] == 1 and not w["crackerPulled"]


def test_cracker_opener_wins_gets_ukp_partner_gets_the_joke_by_dm(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    paid = []
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=paid)
    c = _client(guild)
    _run(adv.open_door(c, 42, 22))
    p = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.1)))
    assert p["crackerWon"] and 50 <= p["crackerAmount"] <= 100 and p["to"] == "7" and not p["test"]
    assert paid == [(42, p["crackerAmount"])]                       # the opener, through add_bb, once
    assert adv.opened(adv.load_state("live"), 42)[22] == p["crackerAmount"]
    setup, punch = p["crackerJoke"]
    dm = guild.members[7].dms
    assert len(dm) == 1 and "m42" in dm[0] and setup in dm[0] and f"||{punch}||" in dm[0] and "UKPence" not in dm[0]
    assert guild.members[42].dms == []
    with pytest.raises(cr.CrackerError, match="already pulled your cracker"):
        _run(cr.pull(c, 42, guild.members[8], 22, rng=_Flip(0.1)))
    assert len(paid) == 1
    w = {x["day"]: x for x in adv.view_for(42)["windows"]}[22]
    assert w["crackerPulled"] and w["crackerWith"] == "7" and w["crackerWithName"] == "m7" and w["left"] == 0
    again = _run(adv.open_door(c, 42, 22))
    assert again["outcome"] == "already" and again["data"]["crackerPulled"] and "big end" in again["text"]


def test_cracker_partner_wins_gets_ukp_by_dm_opener_gets_the_joke(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    paid = []
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=paid)
    c = _client(guild)
    _run(adv.open_door(c, 42, 22))
    p = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.9)))
    assert not p["crackerWon"] and paid == [(7, p["crackerAmount"])]
    assert adv.opened(adv.load_state("live"), 42)[22] == 0
    dm = guild.members[7].dms[0]
    assert f"{p['crackerAmount']:,} UKPence" in dm and p["crackerJoke"][0] not in dm
    assert "You got the joke" in p["text"] and p["crackerJoke"][1] in p["text"]


def test_cracker_targets_not_self_bots_and_not_the_same_pair_twice(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=[])
    c = _client(guild)
    with pytest.raises(cr.CrackerError, match="hasn't got a cracker"):
        _run(cr.pull(c, 42, guild.members[7], 22))                          # not opened
    _run(adv.open_door(c, 42, 22))
    for bad in (guild.members[42], guild.members[99], None):
        with pytest.raises(cr.CrackerError):
            _run(cr.pull(c, 42, bad, 22))
    _run(cr.pull(c, 42, guild.members[7], 22))
    _run(adv.open_door(c, 7, 22))
    with pytest.raises(cr.CrackerError, match="already pulled a cracker with m42"):
        _run(cr.pull(c, 7, guild.members[42], 22))                         # the same two, the other way round
    assert not adv.reward_of(adv.load_state("live"), 7, 22).get("pulled")
    _run(cr.pull(c, 7, guild.members[8], 22))                              # someone else is fine
    _run(adv.open_door(c, 9, 22))
    _run(cr.pull(c, 9, guild.members[7], 22))                              # 7 can be pulled with by others


def test_cracker_jokes_dont_repeat_for_either_of_them_and_spread_out_over_the_day(adv):
    from lib.features import advent_cracker as cr
    rng = random.Random(3)
    assert cr.pick_joke({0, 1, 2}, {}, rng, n=4) == 3
    assert cr.pick_joke({0, 1, 2, 3}, {0: 5, 1: 2, 2: 2, 3: 1}, rng, n=4) == 3   # had the lot: least told today
    assert cr.pick_joke(set(), {0: 1, 1: 1, 2: 0, 3: 1}, rng, n=4) == 2
    # many openers pulling on one day: nobody hears a joke twice, and no joke is told twice before all have been
    state = {"rewards": {}}
    n = len(cr.JOKES)
    for i, uid in enumerate(range(1000, 1000 + n)):
        seen = cr.jokes_seen(state, uid) | cr.jokes_seen(state, 42)
        j = cr.pick_joke(seen, cr.jokes_told(state, 22), rng)
        assert j not in cr.jokes_seen(state, 42)
        state["rewards"][str(uid)] = {"22": {"kind": "cracker", "pulled": {"with": 42, "joke": j, "won": True}}}
    assert sorted(cr.jokes_told(state, 22)) == list(range(n)) and set(cr.jokes_told(state, 22).values()) == {1}
    assert cr.jokes_seen(state, 42) == set(range(n)) and cr.jokes_seen(state, 1000) == {
        state["rewards"]["1000"]["22"]["pulled"]["joke"]}
    assert cr.pulled_together(state, 22, 42, 1005) and cr.pulled_together(state, 22, 1005, 42)
    assert not cr.pulled_together(state, 21, 42, 1005) and not cr.pulled_together(state, 22, 1005, 1006)


def test_cracker_pull_avoids_jokes_either_has_had(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    guild = _cracker_setup(adv, monkeypatch, live=False)
    c = _client(guild)
    for uid in (42, 8):
        _run(adv.open_door(c, uid, 22))
    first = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.1)))
    j = cr.JOKES.index(tuple(first["crackerJoke"]))
    picks = []
    monkeypatch.setattr(cr, "pick_joke", lambda seen, told, rng, n=None: picks.append((set(seen), dict(told))) or 0)
    _run(cr.pull(c, 8, guild.members[7], 22))
    assert picks == [({j}, {j: 1})]                                         # 7 heard it once already, today


def test_cracker_test_mode_pays_and_dms_nobody(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    paid = []
    guild = _cracker_setup(adv, monkeypatch, live=False, paid=paid)
    c = _client(guild)
    _run(adv.open_door(c, 42, 22))
    p = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.9)))
    assert p["test"] and "Test mode" in p["text"] and paid == [] and guild.members[7].dms == []
    assert adv.reward_of(adv.load_state("test"), 42, 22)["pulled"]["with"] == 7


def test_cracker_bank_failure_leaves_it_unpulled(adv, monkeypatch):
    from lib.economy import economy_manager
    from lib.features import advent_cracker as cr
    guild = _cracker_setup(adv, monkeypatch, live=True)
    monkeypatch.setattr(economy_manager, "add_bb", lambda *a, **k: False)
    c = _client(guild)
    _run(adv.open_door(c, 42, 22))
    with pytest.raises(cr.CrackerError, match="still yours"):
        _run(cr.pull(c, 42, guild.members[7], 22))
    assert not adv.reward_of(adv.load_state("live"), 42, 22).get("pulled") and guild.members[7].dms == []


def test_cracker_shut_dms_still_pull(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    paid = []
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=paid)
    guild.members[7] = _ShutDMs(7)
    c = _client(guild)
    _run(adv.open_door(c, 42, 22))
    p = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.9)))
    assert paid == [(7, p["crackerAmount"])] and adv.reward_of(adv.load_state("live"), 42, 22)["pulled"]


def test_cracker_stats(adv, monkeypatch):
    from lib.features import advent_cracker as cr
    from lib.features import advent_stats as st
    guild = _cracker_setup(adv, monkeypatch, live=True, paid=[])
    c = _client(guild)
    for uid in (42, 8, 9):
        _run(adv.open_door(c, uid, 22))
    a = _run(cr.pull(c, 42, guild.members[7], 22, rng=_Flip(0.1)))
    b = _run(cr.pull(c, 8, guild.members[7], 22, rng=_Flip(0.9)))
    s = st.day_stats(adv.load_state("live"), 22)
    assert s["kind"] == "cracker" and s["crackers"] == 2 and s["crackers_open"] == 1 and s["cracker_wins"] == 1
    assert s["paid"] == a["crackerAmount"] + b["crackerAmount"]
    text = st.stats_text(s, {})
    assert "**2** crackers pulled (1 won by whoever opened the door), 1 not pulled yet." in text


def test_api_cracker(adv, monkeypatch):
    from lib.activities import advent_web
    guild = _cracker_setup(adv, monkeypatch, live=False)
    app = _api(adv, monkeypatch, guild)
    assert _call(advent_web.open_window, _Req(app, 42, {"day": 22}))[0] == 200
    assert _call(advent_web.cracker, _Req(app, 42, {"day": 22}))[0] == 400
    assert _call(advent_web.cracker, _Req(app, 42, {"day": 22, "to": "42"}))[0] == 422
    assert _call(advent_web.cracker, _Req(app, 42, {"day": 22, "to": "12345"}))[0] == 422
    status, body = _call(advent_web.cracker, _Req(app, 42, {"day": 22, "to": "7"}))
    assert status == 200 and body["cracker"]["test"] and body["cracker"]["to"] == "7"
    w = {x["day"]: x for x in body["advent"]["windows"]}[22]
    assert w["crackerPulled"] and w["left"] == 0 and len(w["crackerJoke"]) == 2


def test_grid_cracker_picker_pulls(adv, monkeypatch):
    guild = _cracker_setup(adv, monkeypatch, live=False)
    _run(adv.open_door(_client(guild), 42, 22))
    view = adv.CrackerView(42, 22)
    view.pick = SimpleNamespace(values=[guild.members[7]])
    edits = []
    inter = SimpleNamespace(client=_client(guild), response=SimpleNamespace(
        edit_message=AsyncMock(side_effect=lambda **k: edits.append(k)), send_message=AsyncMock()))
    _run(view._picked(inter))
    assert "pulled a cracker with m7" in edits[0]["content"] and edits[0]["view"] is None


def test_festive_role_copy_for_a_higher_colour_goes_with_the_expiry(adv, monkeypatch):
    """Tinsel (door 20) for someone whose own colour role outranks it: a copy of Tinsel just above theirs, kept on
    the expiry and deleted when Tinsel comes off. Someone below Tinsel, or above the bot's top role, gets none."""
    import config, types
    from lib.features import advent_rewards as ar
    every = []

    class Role:
        def __init__(self, id, pos, colour, name="r"):
            self.id, self.position, self.name = id, pos, name
            self.colour = types.SimpleNamespace(value=colour)
            self.secondary_colour = self.tertiary_colour = None
            every.append(self)
        def is_default(self): return False
        async def edit(self, position=None, reason=None):
            old = self.position
            for r in every:
                if r is not self and old < r.position <= position:
                    r.position -= 1
                elif r is not self and position <= r.position < old:
                    r.position += 1
            self.position = position
        async def delete(self, reason=None):
            guild.deleted.append(self.id)
            guild.made = [r for r in guild.made if r is not self]

    class Guild:
        def __init__(self):
            self.id, self.made, self.deleted, self.members = 1, [], [], {}
            self.me = types.SimpleNamespace(top_role=Role(9, 200, 0))
        async def create_role(self, name, colour, **kw):
            r = Role(1000 + len(every), 1, colour.value, name); self.made.append(r); return r
        def get_role(self, rid): return next((r for r in [tinsel] + self.made if r.id == rid), None)
        def get_member(self, uid): return self.members.get(int(uid))
        async def fetch_roles(self): return list(every)

    guild = Guild()
    tinsel = Role(777, 130, 0xD4AF37, "Tinsel")
    for uid, pos in ((42, 150), (7, 100), (8, 199)):
        m = _Member(uid)
        m.roles = [Role(uid * 10, pos, 0xFF0000)]
        guild.members[uid] = m
    monkeypatch.setattr(adv, "_pay", lambda *a: True)
    monkeypatch.setattr(config, "ADVENT_DOOR_REWARDS", {20: "holly_ivy"})
    monkeypatch.setattr(config, "ADVENT_FESTIVE_ROLES", {20: 777})
    monkeypatch.setattr(config, "ADVENT_MODE", "live")
    monkeypatch.setattr(adv, "today_for", lambda state, now=None: 20)
    for uid in (42, 7, 8):
        assert _run(adv.open_door(_client(guild), uid, 20))["outcome"] == "opened"
    exp = {e["user_id"]: e for e in adv.load_state("live")["expiries"]}
    assert "overlay_id" not in exp[7] and "overlay_id" not in exp[8]       # below Tinsel; above the bot
    copy = guild.get_role(exp[42]["overlay_id"])
    johnny = guild.members[42]
    assert copy.name == "Tinsel" and copy in johnny.roles and tinsel in johnny.roles
    assert copy.position == johnny.roles[0].position + 1
    assert len(guild.made) == 1
    # Tinsel's time is up: the role and the copy both go
    assert _run(ar.sweep_expiries(_client(guild), now=exp[42]["at"] + 1)) == 3
    assert tinsel not in johnny.roles and guild.deleted == [copy.id] and guild.made == []
    assert adv.load_state("live")["expiries"] == []
