import asyncio
import io
import time
from types import SimpleNamespace

import discord
import pytest
from PIL import Image

from lib.features import vic_avatar


@pytest.fixture(autouse=True)
def _sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(vic_avatar, "STATE_FILE", str(tmp_path / "vic_avatar.json"))
    monkeypatch.setattr(vic_avatar, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(vic_avatar, "_t2_last", 0.0)
    monkeypatch.setattr(vic_avatar, "T3_CHANNELS", {55})
    from lib.features import chat_responder, persona_control, watcher_channels
    monkeypatch.setattr(watcher_channels, "active_watches", lambda now=None: [])
    monkeypatch.setattr(persona_control, "persona_live", lambda gid: False)
    monkeypatch.setattr(chat_responder.live_chat_manager, "active", False)
    yield


def _client(channel_guilds=None):
    channel_guilds = channel_guilds or {}

    def get_channel(cid):
        gid = channel_guilds.get(cid)
        return SimpleNamespace(guild=SimpleNamespace(id=gid)) if gid else None
    return SimpleNamespace(get_channel=get_channel)


def test_nothing_on_is_the_normal_avatar():
    assert vic_avatar.desired_tier(_client(), 1) is None


def test_t2_for_a_while_after_an_answer(monkeypatch):
    vic_avatar.note_t2_reply()
    now = time.time()
    assert vic_avatar.desired_tier(_client(), 1, now) == "t2"
    assert vic_avatar.desired_tier(_client(), 1, now + vic_avatar.T2_HOLD_SECS + 1) is None


def test_live_chat_merely_being_on_is_not_t2(monkeypatch):
    from lib.features import chat_responder
    monkeypatch.setattr(chat_responder.live_chat_manager, "active", True)
    assert vic_avatar.desired_tier(_client(), 1) is None


def test_persona_beats_t2(monkeypatch):
    from lib.features import persona_control
    monkeypatch.setattr(persona_control, "persona_live", lambda gid: gid == 1)
    vic_avatar.note_t2_reply()
    assert vic_avatar.desired_tier(_client(), 1) == "t1"
    assert vic_avatar.desired_tier(_client(), 2) == "t2"


def test_watch_beats_persona_only_in_its_server(monkeypatch):
    from lib.features import persona_control, watcher_channels
    monkeypatch.setattr(persona_control, "persona_live", lambda gid: True)
    monkeypatch.setattr(watcher_channels, "active_watches", lambda now=None: [{"channel_id": "55"}])
    client = _client({55: 1})
    assert vic_avatar.desired_tier(client, 1) == "t3"
    assert vic_avatar.desired_tier(client, 2) == "t1"


def test_watches_outside_the_t3_channels_dont_count(monkeypatch):
    from lib.features import watcher_channels
    monkeypatch.setattr(watcher_channels, "active_watches", lambda now=None: [{"channel_id": "66"}])
    assert vic_avatar.desired_tier(_client({66: 1}), 1) is None


def _png(size=64, colour=(200, 100, 50)):
    buf = io.BytesIO()
    Image.new("RGB", (size, size), colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize("tier,channel", [("t1", 1), ("t2", 2), ("t3", 0)])
def test_render_tints_towards_the_tier_colour_and_letters_the_middle(tier, channel):
    grey = _png(256, (128, 128, 128))
    data, ext = vic_avatar.render(grey, tier)
    assert ext == "png"
    im = Image.open(io.BytesIO(data)).convert("RGB")
    corner = im.getpixel((4, 4))
    assert corner[channel] == max(corner)  # tinted: the tier's channel leads
    middle = [im.getpixel((x, 128)) for x in range(60, 196)]
    assert (255, 255, 255) in middle  # white lettering across the centre


def test_render_keeps_animation():
    frames = [Image.new("RGB", (64, 64), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=200, loop=0)
    data, ext = vic_avatar.render(buf.getvalue(), "t3")
    assert ext == "gif"
    out = Image.open(io.BytesIO(data))
    assert out.n_frames == 3


class _Me:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    async def edit(self, avatar=None, reason=None):
        if self.fail:
            err, self.fail = self.fail, None
            raise err
        self.calls.append(avatar)


@pytest.mark.asyncio
async def test_loop_switches_once_and_backs_off_on_a_refusal(monkeypatch):
    resp = SimpleNamespace(status=400, reason="Bad Request")
    me = _Me(fail=discord.HTTPException(resp, {"message": "You are changing your avatar too fast"}))
    guild = SimpleNamespace(id=1, name="UKPlace", me=me)
    closed = {"n": 0}

    def is_closed():
        closed["n"] += 1
        return closed["n"] > 3

    async def ready():
        return None

    client = SimpleNamespace(get_guild=lambda gid: guild, is_closed=is_closed, wait_until_ready=ready,
                             get_channel=lambda cid: None)
    monkeypatch.setattr(vic_avatar.config, "GUILD_ID", 1)
    monkeypatch.setattr(vic_avatar, "POLL_SECS", 0.01)

    async def picture(_client, tier):
        return b"pic-" + tier.encode()
    monkeypatch.setattr(vic_avatar, "tier_picture", picture)
    vic_avatar.note_t2_reply()
    await asyncio.wait_for(vic_avatar.run(client), 2)
    assert me.calls == []  # refused once, then waits out the back-off rather than hammering

    me.fail = None
    closed["n"] = 0
    monkeypatch.setattr(vic_avatar, "BACKOFF_SECS", 0)
    await asyncio.wait_for(vic_avatar.run(client), 2)
    assert me.calls == [b"pic-t2"]  # applied once, then left alone while it stays T2
    assert vic_avatar._load_state()["guilds"]["1"]["tier"] == "t2"
