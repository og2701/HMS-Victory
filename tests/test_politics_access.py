import asyncio
from types import SimpleNamespace

import discord

from lib.features.politics_access import can_view, toggle_member_access

EVERYONE = SimpleNamespace(id=1)
MEMBER = SimpleNamespace(id=5, roles=[EVERYONE],
                         guild_permissions=discord.Permissions(view_channel=True))


class Channel:
    def __init__(self, own=None):
        self.guild = SimpleNamespace(owner_id=99, default_role=EVERYONE)
        self.everyone = discord.PermissionOverwrite(view_channel=False)
        self.own = own

    @property
    def overwrites(self):
        return _Overwrites(self.everyone)

    def overwrites_for(self, target):
        return self.own or discord.PermissionOverwrite()

    async def set_permissions(self, target, overwrite=None, reason=None):
        self.own = overwrite


class _Overwrites:
    def __init__(self, everyone):
        self.everyone = everyone

    def get(self, role):
        return self.everyone

    def items(self):
        return []


def toggle(*channels):
    return asyncio.run(toggle_member_access(list(channels), MEMBER))


def test_toggle_lets_in_then_shuts_out_of_both():
    politics, news = Channel(), Channel()
    assert toggle(politics, news) == (True, False, False)
    assert can_view(politics, MEMBER) and can_view(news, MEMBER)
    assert toggle(politics, news) == (False, False, True)
    assert politics.own is None and news.own is None


def test_channels_that_differ_line_up_with_politics():
    politics = Channel(discord.PermissionOverwrite(view_channel=True))
    news = Channel()
    assert toggle(politics, news)[0] is False
    assert not can_view(politics, MEMBER) and not can_view(news, MEMBER)
