from types import SimpleNamespace as NS

import pytest

import config
from lib.features import fletcher_hush as fh

GENERAL = config.CHANNELS.GENERAL


@pytest.fixture(autouse=True)
def _clean():
    fh._asked.clear()
    yield
    fh._asked.clear()


def msg(text, bot=False, uid=1, channel=GENERAL, attachments=(), embeds=()):
    return NS(content=text, author=NS(id=uid, bot=bot), channel=NS(id=channel),
              attachments=list(attachments), embeds=list(embeds))


def fletcher(text, **kw):
    return msg(text, bot=True, uid=config.FLETCHER_BOT_ID, **kw)


def test_answer_is_binned_once_per_ask():
    assert not fh.should_bin(msg("!uwu"), 0)
    assert fh.should_bin(fletcher("No u :3"), 0.2)
    assert not fh.should_bin(fletcher("Something else"), 0.4)


def test_two_asks_two_answers():
    fh.should_bin(msg("!uwu"), 0)
    fh.should_bin(msg("!UwU @someone"), 0.1)
    assert fh.should_bin(fletcher("No u :3"), 0.3)
    assert fh.should_bin(fletcher("*ruffles your hair*"), 0.4)


def test_other_commands_are_left_alone():
    fh.should_bin(msg("!uwu"), 0)
    assert not fh.should_bin(fletcher("", attachments=["dog.png"]), 0.1)
    assert not fh.should_bin(fletcher("https://tenor.com/x"), 0.2)
    assert fh.should_bin(fletcher("No u :3"), 0.3)


def test_nothing_without_an_ask_or_after_the_window():
    assert not fh.should_bin(fletcher("No u :3"), 0)
    assert not fh.should_bin(msg("uwu that's cute"), 1)
    assert not fh.should_bin(fletcher("No u :3"), 1.1)
    fh.should_bin(msg("!uwu"), 2)
    assert not fh.should_bin(fletcher("No u :3"), 2 + config.FLETCHER_UWU_HUSH_SECONDS + 1)


def test_only_general_and_only_fletcher():
    fh.should_bin(msg("!uwu", channel=5), 0)
    assert not fh.should_bin(fletcher("No u :3", channel=5), 0.1)
    fh.should_bin(msg("!uwu"), 1)
    assert not fh.should_bin(msg("hello", bot=True, uid=7), 1.1)


def test_switch(monkeypatch):
    monkeypatch.setattr(config, "FLETCHER_UWU_HUSH_ENABLED", False)
    fh.should_bin(msg("!uwu"), 0)
    assert not fh.should_bin(fletcher("No u :3"), 0.1)
