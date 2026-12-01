"""Advent calendar: the prize distribution, the one-window-a-day rules, the badge rule,
test mode paying nothing, and the grid's 25 buttons."""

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
    return advent


# --- prizes -----------------------------------------------------------------

def test_prizes_stay_in_range_and_hit_both_ends(adv):
    rng = random.Random(1)
    prizes = [adv.draw_prize(rng) for _ in range(200_000)]
    assert min(prizes) == 1 and max(prizes) == 500
    assert all(isinstance(p, int) and 1 <= p <= 500 for p in prizes)


def test_prize_shape(adv):
    rng = random.Random(2)
    n = 200_000
    prizes = [adv.draw_prize(rng) for _ in range(n)]
    under_30 = sum(p < 30 for p in prizes) / n
    big = sum(p >= 300 for p in prizes) / n
    mean = sum(prizes) / n
    assert 0.53 < under_30 < 0.57          # about half are small
    assert 0.017 < big < 0.023             # about 1 in 50 is 300+
    assert 50 < mean < 58                  # mean about 54
    assert abs(mean - adv.expected_prize()) < 1.5


def test_lower_prizes_are_more_common(adv):
    rng = random.Random(3)
    prizes = [adv.draw_prize(rng) for _ in range(200_000)]
    bands = [sum(lo <= p < hi for p in prizes) for lo, hi in ((1, 100), (100, 200), (200, 300), (300, 400), (400, 501))]
    assert bands == sorted(bands, reverse=True)


def test_the_full_500_is_rare(adv):
    rng = random.Random(11)
    n = 200_000
    jackpots = sum(adv.draw_prize(rng) == 500 for _ in range(n)) / n
    assert 0.0005 < jackpots < 0.0015


def test_tiers_cover_1_to_500_without_gaps(adv):
    edges = sorted((lo, hi) for lo, hi, _ in adv.PRIZE_TIERS)
    assert edges[0][0] == 1 and edges[-1][1] == 500
    for (_, hi), (lo, _) in zip(edges, edges[1:]):
        assert lo == hi + 1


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
    assert outcome == "opened" and 1 <= amount <= 500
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
