"""Flag translations run on Gemini."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

import lib.core.gemini as gemini
import lib.core.translation as translation


class _Response:
    def __init__(self, body, status=200):
        self.status = status
        self._body = body

    async def json(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _session(body, status=200):
    session = MagicMock()
    session.post = MagicMock(return_value=_Response(body, status))
    return session


def _candidate(*parts):
    return {"candidates": [{"content": {"parts": list(parts)}}]}


@pytest.fixture
def scene(monkeypatch):
    claimed = []
    monkeypatch.setattr(translation, "_already_translated", lambda *a: False)
    monkeypatch.setattr(translation, "_claim_translation", lambda *a: claimed.append(a) or True)
    monkeypatch.setattr(translation, "_release_translation", lambda *a: claimed.remove(a))
    translation.user_translation_timestamps.clear()
    translation.user_cooldowns.clear()
    message = MagicMock(id=1, content="hello")
    message.reply = AsyncMock()
    author = MagicMock(bot=False, display_name="Author")
    author.avatar.url = "https://example.com/a.png"
    user = MagicMock(id=2, display_name="Reader")
    run = lambda: asyncio.run(translation.translate_and_send(
        MagicMock(emoji="🇫🇷"), message, "French", author, user))
    return run, message, claimed


def test_translation_is_posted_from_gemini(scene, monkeypatch):
    run, message, claimed = scene
    generate = AsyncMock(return_value=("bonjour", None))
    monkeypatch.setattr(translation, "gemini_generate", generate)
    run()
    assert message.reply.await_args.kwargs["embed"].description == "bonjour"
    assert "French" in generate.await_args.args[1]
    assert "hello" in generate.await_args.args[2][0]["text"]
    assert generate.await_args.kwargs["model"] == translation.TRANSLATION_MODEL
    assert len(claimed) == 1


def test_failed_translation_can_be_retried(scene, monkeypatch):
    run, message, claimed = scene
    monkeypatch.setattr(translation, "gemini_generate", AsyncMock(return_value=(None, "HTTP 500")))
    with pytest.raises(RuntimeError):
        run()
    message.reply.assert_not_awaited()
    assert claimed == []


def test_request_options_and_thoughts(monkeypatch):
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "k")
    session = _session(_candidate({"text": "hmm", "thought": True}, {"text": "bon"}, {"text": "jour"}))
    out = asyncio.run(gemini.gemini_generate(
        session, "s", [{"text": "u"}], temperature=None, model="gemini-x",
        thinking_level="low", safety_settings=gemini.UNFILTERED))
    assert out == ("bonjour", None)
    assert "/gemini-x:generateContent" in session.post.call_args.args[0]
    payload = session.post.call_args.kwargs["json"]
    assert payload["generationConfig"] == {
        "maxOutputTokens": 600, "thinkingConfig": {"thinkingLevel": "low"}}
    assert payload["safetySettings"] == gemini.UNFILTERED


def test_defaults_unchanged_and_block_is_an_error(monkeypatch):
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "k")
    session = _session({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})
    text, error = asyncio.run(gemini.gemini_generate(session, "s", [{"text": "u"}]))
    assert text is None and "PROHIBITED_CONTENT" in error
    assert gemini.GEMINI_MODEL in session.post.call_args.args[0]
    payload = session.post.call_args.kwargs["json"]
    assert payload["generationConfig"] == {"temperature": 0.4, "maxOutputTokens": 600}
    assert "safetySettings" not in payload
