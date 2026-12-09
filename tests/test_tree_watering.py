"""The tree bot's watering post is read wherever it puts the text.

Grow-a-Tree used embeds until early Dec 2026, then switched to a Components V2 card with
empty content. Rewards silently stopped on 2 Dec because only embeds were read.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from discord.components import _component_factory

import config
from lib.features import ukp_rewards as W

WATERER = 1453319508587450514
V2_CARD = {"type": 17, "id": 1, "accent_color": 16481308, "components": [
    {"type": 10, "id": 2, "content": "## Sir Branchalot\n\n**Your tree is 34698.2ft tall.**\n\n"
     f"Thanks <@{WATERER}> for watering the tree!**\nIt's growing right now, come back <t:1796830950:R>.**"},
    {"type": 10, "id": 4, "content": "-# This is the Christmas event look! You can change it with /looks."},
    {"type": 1, "id": 6, "components": [{"type": 2, "id": 7, "custom_id": "grow", "style": 1, "emoji": {"name": "x"}}]},
]}


class Msg:
    def __init__(self, components=(), embeds=(), content=""):
        self.author = type("A", (), {"id": config.GROW_A_TREE_BOT_ID})()
        self.components = list(components)
        self.embeds = list(embeds)
        self.content = content
        self.channel = Chan()


class Chan:
    def __init__(self):
        self.sent = []

    async def send(self, text, **kw):
        self.sent.append(text)


def _run(msg, monkeypatch, store):
    paid = []
    monkeypatch.setattr(W, "load_json_file", lambda p: store)
    monkeypatch.setattr(W, "save_json_file", lambda p, d: None)
    monkeypatch.setattr(W, "_pay", lambda uid, amt, reason, taxable=True: paid.append((uid, amt)) or True)
    import lib.features.income_badges as B

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(B, "award_badge_safe", nothing)
    monkeypatch.setattr(B, "record_income_source", nothing)
    monkeypatch.setattr(B, "bump_daily_income", lambda *a, **k: None)
    asyncio.run(W.handle_tree_watering(None, msg))
    return paid


def test_components_v2_card_pays_the_waterer(monkeypatch):
    store = {"_seed": 1}  # non-empty, so the handler keeps this dict
    paid = _run(Msg(components=[_component_factory(V2_CARD)]), monkeypatch, store)
    assert paid == [(WATERER, config.TREE_WATER_REWARD)]
    assert store["_last_cb"] == 1796830950


def test_same_card_refreshed_does_not_pay_twice(monkeypatch):
    store = {"_last_cb": 1796830950}
    assert _run(Msg(components=[_component_factory(V2_CARD)]), monkeypatch, store) == []


def test_old_embed_post_still_pays(monkeypatch):
    import discord
    e = discord.Embed(description=f"Thanks <@{WATERER}> for watering the tree! come back <t:1796830999:R>.")
    assert _run(Msg(embeds=[e]), monkeypatch, {}) == [(WATERER, config.TREE_WATER_REWARD)]


def test_comeback_at_wording_is_read():
    """9 Dec 2026: the tree bot switched to "come back at <t:...:T>"."""
    from lib.features.ukp_rewards import _COMEBACK_RE
    blob = "Thanks <@1> for watering the tree!**\nIt's growing right now, come back at <t:1796855273:T>.**"
    m = _COMEBACK_RE.search(blob)
    assert m and int(m.group(1)) == 1796855273
