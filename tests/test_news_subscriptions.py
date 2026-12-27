import asyncio
from types import SimpleNamespace

import pytest

from lib.features import news_subscriptions as S


class Thread:
    id = 77

    def __init__(self, blocked=(), left=()):
        self.sent = []
        self.blocked = blocked
        self.guild = SimpleNamespace(get_member=lambda u: None if u in left else SimpleNamespace(id=u))

    def permissions_for(self, member):
        return SimpleNamespace(view_channel=member.id not in self.blocked)

    async def send(self, content, **kw):
        self.sent.append((content, kw["allowed_mentions"]))


@pytest.fixture(autouse=True)
def subs_file(tmp_path, monkeypatch):
    monkeypatch.setattr(S.config, "NEWSFEED_SUBSCRIPTIONS_FILE", str(tmp_path / "subs.json"))


def test_press_follows_and_press_again_stops():
    assert S.toggle(77, 1) is True
    assert S.toggle(77, 2) is True
    assert S.toggle(88, 1) is True
    assert S.subscribers(77) == [1, 2]
    assert S.toggle(77, 1) is False
    assert S.subscribers(77) == [2] and S.subscribers(88) == [1]


def test_only_followers_who_can_still_read_it_are_pinged():
    for u in (1, 2, 3):
        S.toggle(77, u)
    thread = Thread(blocked=(2,), left=(3,))
    assert asyncio.run(S.notify(thread)) == 1
    (text, mentions), = thread.sent
    assert text == "🔔 <@1>" and [u.id for u in mentions.users] == [1]


def test_nobody_following_sends_nothing_and_big_lists_split():
    thread = Thread()
    assert asyncio.run(S.notify(thread)) == 0 and thread.sent == []
    for u in range(1, 101):
        S.toggle(77, u)
    asyncio.run(S.notify(thread))
    assert len(thread.sent) == 2


def test_button_answers_privately_for_the_post_it_is_in():
    said = []

    async def reply(text, ephemeral):
        said.append((text, ephemeral))
    press = SimpleNamespace(channel_id=77, user=SimpleNamespace(id=5), response=SimpleNamespace(send_message=reply))

    async def run():
        assert S.subscribe_view().is_persistent()
        await S.SubscribeButton().callback(press)
        await S.SubscribeButton().callback(press)
    asyncio.run(run())
    assert said[0][0].startswith("🔔 Subscribed") and said[1][0].startswith("🔕") and all(e for _, e in said)
