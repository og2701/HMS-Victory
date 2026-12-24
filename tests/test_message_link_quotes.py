"""A message link is only quoted where everyone who'll see the quote could open the original."""
import asyncio
import datetime as dt
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

os.environ.setdefault("OPENAI_API_KEY", "test")

from config import ROLES
from lib.bot import event_handlers as eh

MEMBER, STAFF, VIP = ROLES.MEMBER, 2, 3
GUILD = 1


class Channel:
    def __init__(self, cid, guild, roles, history=True):
        self.id, self.guild, self.roles, self.history = cid, guild, set(roles), history
        self.name = f"channel-{cid}"
        self.send = AsyncMock()
        self.fetch_message = AsyncMock(return_value=SimpleNamespace(
            author=SimpleNamespace(display_name="Someone", name="someone"), content="the original words",
            created_at=dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc), attachments=[], embeds=[]))

    def permissions_for(self, who):
        held = {who.id} if isinstance(who, SimpleNamespace) else {r.id for r in who.roles}
        seen = bool(held & self.roles)
        return SimpleNamespace(view_channel=seen, read_message_history=seen and self.history)


def member(uid, *roles):
    m = MagicMock(spec=discord.Member)
    m.id, m.bot, m.roles = uid, False, [SimpleNamespace(id=r) for r in (MEMBER, *roles)]
    return m


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(eh, "_delete_fletcher_duplicate", AsyncMock())
    guild = SimpleNamespace(id=GUILD, get_role=lambda rid: SimpleNamespace(id=rid))
    plain, staff, boss = member(10), member(11, STAFF), member(12, STAFF, VIP)
    guild.members = [plain, staff, boss]
    ch = SimpleNamespace(
        general=Channel(100, guild, [MEMBER]), memes=Channel(101, guild, [MEMBER]),
        cabinet=Channel(102, guild, [STAFF]), police=Channel(103, guild, [STAFF]),
        vip=Channel(104, guild, [VIP]), no_history=Channel(105, guild, [MEMBER], history=False))
    channels = {c.id: c for c in vars(ch).values()}
    guild.get_channel = channels.get
    client = SimpleNamespace(get_guild=lambda gid: guild if gid == GUILD else None,
                             wait_for=AsyncMock(side_effect=asyncio.TimeoutError))
    return SimpleNamespace(client=client, guild=guild, plain=plain, staff=staff, boss=boss, **vars(ch))


def post(server, author, source, destination, link=None):
    link = link or f"https://discord.com/channels/{GUILD}/{source.id}/999"
    asyncio.run(eh.process_message_links(
        server.client, SimpleNamespace(content=f"look {link}", author=author, channel=destination)))
    return destination.send.await_count


def test_a_public_message_is_still_quoted(server):
    assert post(server, server.plain, server.memes, server.general) == 1
    assert "the original words" in server.general.send.await_args.kwargs.get(
        "content", (server.general.send.await_args.args or [""])[0])


def test_a_staff_message_is_not_quoted_in_public_even_by_staff(server):
    assert post(server, server.staff, server.cabinet, server.general) == 0
    server.cabinet.fetch_message.assert_not_awaited()


def test_staff_can_quote_between_channels_the_same_people_see(server):
    assert post(server, server.staff, server.cabinet, server.police) == 1


def test_not_quoted_where_somebody_present_cannot_see_the_source(server):
    # the boss sees both, but another staff member reading the police channel has no VIP access
    assert post(server, server.boss, server.vip, server.police) == 0


def test_not_quoted_for_somebody_who_cannot_open_it(server):
    only_boss = Channel(106, server.guild, [VIP])
    assert post(server, server.staff, server.vip, only_boss) == 0


def test_a_channel_always_quotes_itself(server):
    assert post(server, server.staff, server.cabinet, server.cabinet) == 1


def test_a_channel_without_history_is_not_public(server):
    assert post(server, server.plain, server.no_history, server.general) == 0


def test_not_quoted_into_another_server_or_a_dm(server):
    dm = Channel(107, None, [])
    assert post(server, server.staff, server.cabinet, dm) == 0


@pytest.mark.parametrize("link", [
    f"https://discord.com/channels/{GUILD}/100", "https://discord.com/channels/@me/100/200",
    "https://discord.com/channels/777/100/200", f"https://discord.com/channels/{GUILD}/888/200"])
def test_links_it_cannot_follow_are_skipped_quietly(server, link, caplog):
    assert post(server, server.plain, server.memes, server.general, link=link) == 0
    assert "Error processing" not in caplog.text


@pytest.mark.parametrize("wrap", ["<{}>", "[here]({})", "{}."])
def test_wrapped_links_still_work(server, wrap):
    link = wrap.format(f"https://discord.com/channels/{GUILD}/101/999")
    assert post(server, server.plain, server.memes, server.general, link=link) == 1
