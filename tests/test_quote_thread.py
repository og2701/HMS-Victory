"""Quote Message still works after Discord archives the Quotes thread."""
import asyncio
import io
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

os.environ.setdefault("OPENAI_API_KEY", "test")

from commands.social import quote


def run(monkeypatch, cached=None, fetched=None):
    monkeypatch.setattr(quote, "create_quote_image", AsyncMock(return_value=io.BytesIO(b"png")))
    fetch = AsyncMock(side_effect=fetched) if isinstance(fetched, Exception) else AsyncMock(return_value=fetched)
    interaction = SimpleNamespace(
        guild=SimpleNamespace(get_thread=lambda _id: cached),
        client=SimpleNamespace(fetch_channel=fetch),
        response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()))
    message = SimpleNamespace(content="hello", attachments=[], jump_url="https://discord.com/x",
                              created_at=discord.utils.utcnow())
    asyncio.run(quote.handle_quote_context_menu(interaction, message))
    return interaction


def make_thread(archived):
    t = SimpleNamespace(archived=archived, send=AsyncMock())
    t.edit = AsyncMock(return_value=t)
    return t


def test_archived_thread_is_fetched_reopened_and_posted_to(monkeypatch):
    t = make_thread(True)
    i = run(monkeypatch, cached=None, fetched=t)
    t.edit.assert_awaited_once_with(archived=False)
    t.send.assert_awaited_once()
    assert "successfully" in i.followup.send.await_args.args[0]


def test_open_cached_thread_is_used_as_is(monkeypatch):
    t = make_thread(False)
    i = run(monkeypatch, cached=t)
    t.edit.assert_not_awaited()
    i.client.fetch_channel.assert_not_awaited()
    t.send.assert_awaited_once()


def test_deleted_thread_says_so(monkeypatch):
    gone = discord.NotFound(MagicMock(status=404, reason="Not Found"), "gone")
    i = run(monkeypatch, cached=None, fetched=gone)
    assert "Could not open" in i.followup.send.await_args.args[0]
