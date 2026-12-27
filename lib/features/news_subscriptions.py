"""Subscribe button on the news posts Vic makes (Hadidas, 27 Dec 2026).

Vic's posts in the news forum, and the articles he adds to a post, carry a Subscribe button. Pressing it follows that
post; pressing it again stops. When Vic adds an article, notify() follows it with a message pinging the followers.

Followers are kept per thread in config.NEWSFEED_SUBSCRIPTIONS_FILE. The button acts on the thread it was pressed in, so
it works after a restart."""

from __future__ import annotations

import logging
from typing import Dict, List

import discord

import config
from lib.core.file_operations import atomic_write_json, load_json_file

logger = logging.getLogger(__name__)

PINGS_PER_MESSAGE = 80  # Discord allows 2,000 characters and 100 pinged users a message


def _load() -> Dict[str, List[int]]:
    return load_json_file(config.NEWSFEED_SUBSCRIPTIONS_FILE) or {}


def subscribers(thread_id) -> List[int]:
    return list(_load().get(str(thread_id), []))


def toggle(thread_id, user_id: int) -> bool:
    """Follow or unfollow a post. True when the user now follows it."""
    data = _load()
    users = data.setdefault(str(thread_id), [])
    following = user_id not in users
    if following:
        users.append(user_id)
    else:
        users.remove(user_id)
        if not users:
            del data[str(thread_id)]
    atomic_write_json(config.NEWSFEED_SUBSCRIPTIONS_FILE, data, indent=1)
    return following


class SubscribeButton(discord.ui.DynamicItem[discord.ui.Button], template=r"newssub:toggle"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Subscribe", emoji="🔔", style=discord.ButtonStyle.secondary,
                                           custom_id="newssub:toggle"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls()

    async def callback(self, interaction):
        try:
            following = toggle(interaction.channel_id, interaction.user.id)
        except Exception:
            logger.exception("[NEWSFEED] could not save a subscription to %s", interaction.channel_id)
            await interaction.response.send_message("That didn't save, try again in a minute.", ephemeral=True)
            return
        await interaction.response.send_message(
            "🔔 Subscribed. You'll get a ping when I add a new article here. Press it again to stop."
            if following else "🔕 Unsubscribed. No more pings from this post.", ephemeral=True)


def subscribe_view() -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(SubscribeButton())
    return view


def _can_read(thread, user_id: int) -> bool:
    """False for someone who has left the server or can no longer see the forum."""
    member = thread.guild.get_member(user_id)
    return member is not None and thread.permissions_for(member).view_channel


async def notify(thread) -> int:
    """Ping the post's followers under the article just added. Returns how many. Never raises: the article is already
    up, and a failed ping must not make the feed post it again."""
    try:
        users = [u for u in subscribers(thread.id) if _can_read(thread, u)]
        for i in range(0, len(users), PINGS_PER_MESSAGE):
            batch = users[i:i + PINGS_PER_MESSAGE]
            await thread.send("🔔 " + " ".join(f"<@{u}>" for u in batch),
                              allowed_mentions=discord.AllowedMentions(
                                  everyone=False, roles=False, users=[discord.Object(u) for u in batch]))
        return len(users)
    except Exception:
        logger.exception("[NEWSFEED] could not ping the followers of %s", getattr(thread, "id", None))
        return 0


BUTTONS = (SubscribeButton,)
