"""Bin the Fletcher bot's answers to !uwu in #general (Oggers, 31 Dec 2026).

Fletcher isn't ours, so its command can't be switched off; its answer is deleted as it lands. Each !uwu
allows for one answer within a few seconds, and only a plain text one, so a !dog or !cat picture asked
for at the same moment is left alone.
"""
import re
import time
from collections import deque

import config

_COMMAND = re.compile(r"^!\s*uwu\b", re.IGNORECASE)
_asked = deque(maxlen=50)


def _is_fletcher(author) -> bool:
    return bool(author.bot) and author.id == config.FLETCHER_BOT_ID


def should_bin(message, now=None) -> bool:
    """Note an !uwu as it goes past, and say whether this message is Fletcher answering one."""
    if not config.FLETCHER_UWU_HUSH_ENABLED or message.channel.id not in config.FLETCHER_UWU_HUSH_CHANNELS:
        return False
    now = time.monotonic() if now is None else now
    while _asked and now - _asked[0] > config.FLETCHER_UWU_HUSH_SECONDS:
        _asked.popleft()
    text = (message.content or "").strip()
    if not message.author.bot:
        if _COMMAND.match(text):
            _asked.append(now)
        return False
    if not _asked or not _is_fletcher(message.author):
        return False
    if not text or message.attachments or message.embeds or "http" in text.lower():
        return False
    _asked.popleft()
    return True
