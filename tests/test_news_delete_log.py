"""News forum delete log (lib/features/news_delete_log.py): posts, single messages and purges in the news forum are
logged in full to the bot delete-log thread, recovered from the cache, the chronicle or the archive, without pings,
and Vic's own posts there are not logged twice."""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from lib.chronicle import recorder
from lib.chronicle.db import ChronicleDB
from lib.features import news_delete_log as D

FORUM = config.NEWSFEED_FORUM_ID
THREAD = 900_000_000_000_000_001
OTHER = 900_000_000_000_000_777
VIC = 1
MEMBER = 42
MOD = 7
GUILD = 1


class FakeLog:
    def __init__(self):
        self.sent = []

    async def send(self, **kw):
        self.sent.append(kw)


class FakeGuild:
    id = GUILD

    def __init__(self, entries=()):
        self.entries = list(entries)
        self.asked = []

    def audit_logs(self, action=None, limit=10):
        self.asked.append(action)
        entries = [e for e in self.entries if e.action == action]

        async def gen():
            for e in entries:
                yield e
        return gen()


def entry(action, user_id, target_id, channel_id=None):
    return NS(action=action, user=NS(id=user_id, mention=f"<@{user_id}>"), target=NS(id=target_id),
              extra=NS(channel=NS(id=channel_id)) if channel_id else None, created_at=discord.utils.utcnow())


class FakeClient:
    def __init__(self, guild, channels=None, cached=()):
        self.guild = guild
        self.channels = channels or {}
        self.user = NS(id=VIC)
        self.cached_messages = list(cached)
        self.image_cache = {}
        self._connection = NS(_get_message=lambda mid: None)

    def get_guild(self, gid):
        return self.guild

    def get_channel(self, cid):
        return self.channels.get(cid)


@pytest.fixture
def env(tmp_path, monkeypatch):
    ChronicleDB.set_path(str(tmp_path / "chronicle.db"))
    ChronicleDB.get_connection()
    log = FakeLog()

    async def log_channel(client):
        return log

    async def no_download(url, limit=D.MAX_FILE_BYTES):
        return None
    monkeypatch.setattr(D, "_log_channel", log_channel)
    monkeypatch.setattr(D, "_download", no_download)
    monkeypatch.setattr(D, "_newsfeed_record", lambda tid: None)
    monkeypatch.setattr(config, "NEWS_DELETE_LOG_ENABLED", True, raising=False)
    monkeypatch.setattr(D, "find_deleter", _no_wait(D.find_deleter))
    yield log
    ChronicleDB.close()


def _no_wait(fn):
    async def wrapped(*a, **kw):
        kw["wait"] = 0
        return await fn(*a, **kw)
    return wrapped


def _chronicle(mid, uid, content, channel_id=THREAD, parent_id=FORUM, bot=False, attachments=None, ts=1_796_000_000):
    recorder._write([(recorder.MSG_SQL, (
        mid, GUILD, channel_id, parent_id, uid, int(bot), content, ts, None, None,
        json.dumps(attachments) if attachments else None, len(attachments or []), None, 0,
        len(content), len(content.split()), None, "live", "2026-12-01", 12, 0, "default", None))], stamp=False)


def _thread(tid=THREAD, parent=FORUM, name="Water bills to rise 9%"):
    return NS(id=tid, parent_id=parent, name=name, mention=f"<#{tid}>")


def _cached(mid, uid, content, channel, bot=False, attachments=(), embeds=()):
    return NS(id=mid, channel=channel, author=NS(id=uid, bot=bot), content=content,
              created_at=datetime(2026, 12, 1, 12, tzinfo=timezone.utc), attachments=list(attachments),
              embeds=list(embeds))


def _raw(mid, channel_id=THREAD, cached=None):
    return NS(message_id=mid, channel_id=channel_id, guild_id=GUILD, cached_message=cached)


def _text(kw):
    emb = kw["embed"]
    return emb.title + "\n" + (emb.description or "") + "\n" + "\n".join(
        f"{f.name}: {f.value}" for f in emb.fields) + "\n" + (emb.footer.text or "")


def test_uncached_member_message_recovered_from_chronicle_with_deleter(env):
    _chronicle(5001, MEMBER, "this is fake news", attachments=[
        {"url": "https://cdn.example/pic.png", "filename": "pic.png", "size": 10, "content_type": "image/png"}])
    guild = FakeGuild([entry(discord.AuditLogAction.message_delete, MOD, MEMBER, THREAD)])
    client = FakeClient(guild, {THREAD: _thread()})
    asyncio.run(D.handle_raw_message_delete(client, _raw(5001)))
    assert len(env.sent) == 1
    kw = env.sent[0]
    text = _text(kw)
    assert kw["allowed_mentions"].users is False and kw["allowed_mentions"].everyone is False
    assert "News Message Deleted" in text and "this is fake news" in text
    assert f"<@{MEMBER}>" in text and f"deleted by <@{MOD}> ({MOD})" in text
    assert "pic.png" in text and "https://cdn.example/pic.png" in text
    assert f"https://discord.com/channels/{GUILD}/{THREAD}" in text
    assert "from the chronicle" in text


def test_self_delete_says_the_author(env):
    _chronicle(5002, MEMBER, "oops wrong post")
    client = FakeClient(FakeGuild(), {THREAD: _thread()})
    asyncio.run(D.handle_raw_message_delete(client, _raw(5002)))
    assert "the author, most likely" in _text(env.sent[0])


def test_messages_outside_the_news_forum_are_ignored(env):
    _chronicle(5003, MEMBER, "general chat", channel_id=OTHER, parent_id=None)
    client = FakeClient(FakeGuild(), {OTHER: _thread(OTHER, parent=123)})
    asyncio.run(D.handle_raw_message_delete(client, _raw(5003, OTHER)))
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild()), _raw(5003, OTHER)))
    assert env.sent == []


def test_uncached_thread_is_recognised_from_the_chronicle_parent(env):
    _chronicle(5004, MEMBER, "archived post reply")
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild()), _raw(5004)))
    assert len(env.sent) == 1


def test_vic_tidying_its_own_post_is_not_logged_but_a_mod_removing_it_is(env):
    thread = _thread()
    msg = _cached(5005, VIC, "Update: bills now 10%", thread, bot=True)
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild(), {THREAD: thread}), _raw(5005, cached=msg)))
    assert env.sent == []
    guild = FakeGuild([entry(discord.AuditLogAction.message_delete, MOD, VIC, THREAD)])
    asyncio.run(D.handle_raw_message_delete(FakeClient(guild, {THREAD: thread}), _raw(5005, cached=msg)))
    assert len(env.sent) == 1 and "Update: bills now 10%" in _text(env.sent[0])


def test_cached_embeds_are_summarised(env):
    thread = _thread()
    em = discord.Embed(title="Ofwat confirms rise", description="Bills up in April", url="https://news.example/a")
    msg = _cached(5006, MEMBER, "look", thread, embeds=[em])
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild(), {THREAD: thread}), _raw(5006, cached=msg)))
    text = _text(env.sent[0])
    assert "Embeds" in text and "Ofwat confirms rise" in text and "https://news.example/a" in text


def test_cached_attachment_is_reuploaded(env):
    thread = _thread()

    class Att:
        url, filename, size, content_type = "https://cdn.example/x.png", "x.png", 3, "image/png"

        async def read(self, use_cached=False):
            return b"png"
    msg = _cached(5007, MEMBER, "", thread, attachments=[Att()])
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild(), {THREAD: thread}), _raw(5007, cached=msg)))
    kw = env.sent[0]
    assert [f.filename for f in kw["files"]] == ["x.png"]
    assert "re-uploaded below" in _text(kw)


def test_unrecoverable_message_still_logged(env):
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild(), {THREAD: _thread()}), _raw(5999)))
    assert "was not cached" in _text(env.sent[0])


def test_bulk_delete_lists_every_recovered_message(env):
    _chronicle(6001, MEMBER, "first", ts=1_796_000_000)
    _chronicle(6002, MEMBER + 1, "second", ts=1_796_000_100)
    guild = FakeGuild([entry(discord.AuditLogAction.message_bulk_delete, MOD, THREAD)])
    payload = NS(message_ids={6001, 6002, 6003}, channel_id=THREAD, guild_id=GUILD, cached_messages=[])
    asyncio.run(D.handle_raw_bulk_delete(FakeClient(guild, {THREAD: _thread()}), payload))
    text = _text(env.sent[0])
    assert "**3** messages bulk-deleted" in text and f"<@{MOD}>" in text
    assert text.index("first") < text.index("second")
    assert "1 message(s) could not be recovered" in text


def test_thread_delete_logs_post_starter_tags_and_replies(env):
    _chronicle(THREAD, MEMBER, "Bills to rise 9% https://news.example/a", ts=1_796_000_000)
    _chronicle(7001, MEMBER + 1, "outrageous", ts=1_796_000_200)
    _chronicle(7002, VIC, "Update: Ofwat confirms", bot=True, ts=1_796_000_300)
    thread = NS(id=THREAD, parent_id=FORUM, name="Water bills to rise 9%", owner_id=MEMBER,
                applied_tags=[NS(name="Economy"), NS(name="Bad News")], message_count=2, starter_message=None)
    guild = FakeGuild([entry(discord.AuditLogAction.thread_delete, MOD, THREAD)])
    payload = NS(thread_id=THREAD, parent_id=FORUM, guild_id=GUILD, thread=thread)
    asyncio.run(D.handle_raw_thread_delete(FakeClient(guild), payload))
    assert len(env.sent) == 2
    head, replies = _text(env.sent[0]), _text(env.sent[1])
    assert "News Post Deleted" in head and "Water bills to rise 9%" in head
    assert f"<@{MEMBER}>" in head and f"deleted by <@{MOD}>" in head
    assert "Economy, Bad News" in head and "Bills to rise 9%" in head
    assert "outrageous" in replies and "Update: Ofwat confirms" in replies
    assert "Bills to rise" not in replies
    for kw in env.sent:
        assert kw["allowed_mentions"].users is False


def test_uncached_thread_delete_falls_back_to_newsfeed_state(env, monkeypatch):
    _chronicle(THREAD, VIC, "BBC: storm warning", bot=True)
    monkeypatch.setattr(D, "_newsfeed_record", lambda tid: {"id": str(THREAD), "title": "Storm warning",
                                                            "tags": ["Weather"], "url": "https://bbc.example/s"})
    payload = NS(thread_id=THREAD, parent_id=FORUM, guild_id=GUILD, thread=None)
    asyncio.run(D.handle_raw_thread_delete(FakeClient(FakeGuild()), payload))
    head = _text(env.sent[0])
    assert "Storm warning" in head and "Weather" in head and f"<@{VIC}>" in head
    assert "https://bbc.example/s" in head and "unknown (no audit log entry)" in head


def test_thread_delete_elsewhere_and_flag_off_are_ignored(env, monkeypatch):
    payload = NS(thread_id=THREAD, parent_id=123, guild_id=GUILD, thread=None)
    asyncio.run(D.handle_raw_thread_delete(FakeClient(FakeGuild()), payload))
    monkeypatch.setattr(config, "NEWS_DELETE_LOG_ENABLED", False)
    _chronicle(5010, MEMBER, "hi")
    asyncio.run(D.handle_raw_message_delete(FakeClient(FakeGuild(), {THREAD: _thread()}), _raw(5010)))
    asyncio.run(D.handle_raw_thread_delete(FakeClient(FakeGuild()), NS(thread_id=THREAD, parent_id=FORUM,
                                                                        guild_id=GUILD, thread=None)))
    assert env.sent == []


def _event_handlers():
    """event_handlers pulls in selenium and the OpenAI client at import; stub what the test box lacks."""
    import types
    from unittest.mock import MagicMock
    for name in ("selenium", "selenium.webdriver", "selenium.webdriver.chrome",
                 "selenium.webdriver.chrome.service", "selenium.webdriver.chrome.options",
                 "selenium.webdriver.common", "selenium.webdriver.common.by",
                 "webdriver_manager", "webdriver_manager.chrome"):
        if name not in sys.modules:
            mod = types.ModuleType(name)
            for attr in ("Service", "Options", "Chrome", "By", "ChromeDriverManager"):
                setattr(mod, attr, MagicMock)
            sys.modules[name] = mod
    os.environ.setdefault("OPENAI_TOKEN", "mock-token")
    from lib.bot import event_handlers
    return event_handlers


def test_generic_bot_delete_log_skips_the_news_forum(env, monkeypatch):
    E = _event_handlers()
    called = []

    async def deleter(message, **kw):
        called.append(message.id)
        return NS(id=MOD)
    monkeypatch.setattr(E, "find_message_deleter", deleter)
    msg = _cached(5011, VIC, "news post", _thread(), bot=True)
    asyncio.run(E.on_bot_message_delete(NS(), msg))
    assert called == []
    assert D.is_news_message(msg)
    assert not D.is_news_message(_cached(5012, VIC, "x", _thread(OTHER, parent=123), bot=True))


def test_paginate_splits_long_transcripts():
    pages = D.paginate("head", ["x" * 3000, "y" * 3000, "z" * 9000], limit=3900)
    assert pages[0].startswith("head")
    assert all(len(p) <= 3900 for p in pages)
    assert sum(p.count("z") for p in pages) == 9000
