"""T2 Vic as its own app in a watched channel, so T2 and the watcher (T3) can answer side by side.

Oggers, 26 Dec 2026: "put t2 vic on a new app (webhooks)". While a watch is on, Vic's own responder (T2) stands down
in that channel (watcher_channels). A watch marked ``"t2_app": true`` lets it answer there after all when it's asked
for by name, posting through the channel's webhook as "Vic T2" with the blue T2 picture instead of as Vic.

It counts as asked for when the message tags Vic and says "T2", starts with "T2" or "Vic T2", or replies to something
the T2 app posted. Everything else in the channel stays with the watcher.
"""

import logging
import re
from collections import deque
from typing import Any, Deque, Optional

import discord

import config

logger = logging.getLogger(__name__)

NAME = "Vic T2"
WEBHOOK_NAME = "HMS-Victory Webhook"
MAX_LENGTH = 2000
_THREAD = getattr(discord, "Thread", ())

_T2_WORD = re.compile(r"\b(?:t2|tier\s*2)\b", re.IGNORECASE)
_T2_START = re.compile(r"^\s*(?:hey\s+|hi\s+|ok\s+)?(?:vic\s+)?(?:t2|tier\s*2)\b", re.IGNORECASE)

_posted: Deque[int] = deque(maxlen=500)


def asked_for(client: Any, message: Any) -> bool:
    """True when this message is meant for T2 by name, or carries on from one of its answers."""
    ref_id = getattr(getattr(message, "reference", None), "message_id", None)
    if ref_id in _posted:
        return True
    content = message.content or ""
    if _T2_START.search(content):
        return True
    from lib.features.chat_responder import is_bot_explicitly_mentioned
    return bool(_T2_WORD.search(content)) and is_bot_explicitly_mentioned(client, message)


async def _webhook(channel: Any) -> Any:
    """The channel's own webhook (a thread uses its parent's)."""
    home = getattr(channel, "parent", None) if isinstance(channel, _THREAD) else channel
    hooks = await home.webhooks()
    hook = next((h for h in hooks if h.name == WEBHOOK_NAME and h.token), None)
    return hook or await home.create_webhook(name=WEBHOOK_NAME)


class _NoTyping:
    """Vic's typing indicator would show under the main account, so the T2 app doesn't type."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: Any) -> None:
        return None


class T2Channel:
    """The real channel, except that what's sent goes out through the webhook as the T2 app."""

    def __init__(self, channel: Any):
        self._channel = channel

    def __getattr__(self, name: str) -> Any:
        return getattr(self._channel, name)

    def typing(self) -> _NoTyping:
        return _NoTyping()

    async def send(self, content: Optional[str] = None, *, file: Any = None,
                   allowed_mentions: Optional[discord.AllowedMentions] = None, **_: Any) -> Any:
        hook = await _webhook(self._channel)
        kwargs: dict = {
            "content": (content or "")[:MAX_LENGTH], "username": NAME, "wait": True,
            "allowed_mentions": allowed_mentions or discord.AllowedMentions(everyone=False, users=False, roles=False),
        }
        if config.T2_APP_AVATAR_URL:
            kwargs["avatar_url"] = config.T2_APP_AVATAR_URL
        if file is not None:
            kwargs["file"] = file
        if isinstance(self._channel, _THREAD):
            kwargs["thread"] = self._channel
        posted = await hook.send(**kwargs)
        _posted.append(posted.id)
        return posted


class T2Message:
    """The message being answered, except that replies to it go out as the T2 app.

    A webhook can't reply to a message, so the answer opens with a small line linking back to it."""

    def __init__(self, message: Any):
        self._message = message
        self.channel = T2Channel(message.channel)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._message, name)

    async def reply(self, content: Optional[str] = None, **kwargs: Any) -> Any:
        kwargs.pop("mention_author", None)
        kwargs.pop("stickers", None)
        name = re.sub(r"[\[\]*_~`|\\<>]", "", getattr(self._message.author, "display_name", "") or "") or "you"
        head = f"-# replying to [{name}](<{self._message.jump_url}>)\n"
        return await self.channel.send(head + (content or ""), **kwargs)
