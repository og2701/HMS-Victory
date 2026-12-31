"""When Jev disagrees with a tag a member put on their own news forum post, Vic posts a card with buttons so a person
decides: take the tag off, or keep it (Oggers, 25 Nov 2026). Jev never removes a member's tag by itself.

The card also says what the post should be tagged with (Oggers, 31 Dec 2026). The tags Jev is sure of are already on
by then; when it is sure of none, the card offers its best guess as a swap.

The card goes to config.NEWSFEED_TAG_DISPUTE_CHANNEL_ID and pings config.NEWSFEED_TAG_DISPUTE_PING. The thread and tag
ids ride in each button's custom_id, so a card posted before a restart still works."""

from __future__ import annotations

import logging
from typing import Dict, Iterable, List, Optional, Tuple

import discord

import config

logger = logging.getLogger(__name__)

MAX_REMOVE_BUTTONS = 3  # plus Remove all and Keep makes one row of 5
SUGGEST_AT = 0.3        # lowest score Jev's best guess needs before a card offers it as a swap
DECIDERS = (404634271861571584, 198144909583056898)  # Oggers, Hadidas; anyone who can manage threads also may


def disputed_tags(own: Iterable[str], probs: Optional[Dict[str, float]],
                  below: Optional[float] = None) -> List[Tuple[str, float]]:
    """The member's tags Jev scores under the line, lowest first. A tag Jev has no question for (Megathread, or one
    it didn't answer) is never disputed."""
    if not probs:
        return []
    line = config.NEWSFEED_TAG_DISPUTE_BELOW if below is None else below
    out = [(t, probs[t]) for t in own if t in probs and probs[t] < line]
    return sorted(out, key=lambda x: x[1])


def right_tags(own: Iterable[str], probs: Optional[Dict[str, float]], disputes: List[Tuple[str, float]],
               added: Iterable[str]) -> Tuple[List[str], Optional[str]]:
    """(tags the post should have and already does, best guess to swap in when it has none). The guess is the topic
    or place tag Jev scores highest, if that reaches SUGGEST_AT. A tag Jev wasn't asked about counts as neither."""
    from lib.features.news_tags_jev import pick_tags
    probs, wrong = probs or {}, {t for t, _ in disputes}
    good = [t for t in own if t in probs and t not in wrong] + list(added)
    if good:
        return good, None
    guess = pick_tags({t: p for t, p in probs.items() if t not in wrong}, threshold=SUGGEST_AT, limit=1)
    return [], (guess[0] if guess else None)


def _b36(n: int) -> str:
    out = ""
    while n:
        n, d = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[d] + out
    return out or "0"


def card_body(thread, author_id, disputes: List[Tuple[str, float]], added: List[str],
              tag_ids: Dict[str, int], ping: Optional[int], should_be: Iterable[str] = (),
              swap: Optional[Tuple[str, float]] = None) -> dict:
    """The Components V2 message for one disputed post. With `swap` the post has no right tag yet, so one button puts
    that tag on and takes the disputed ones off (the forum doesn't allow a post with no tags)."""
    lines = [f"### 🏷️ Jev disagrees with a member's tag",
             f"{f'<@{ping}> ' if ping and int(ping) != int(author_id) else ''}<@{author_id}> posted <#{thread.id}> \"{thread.name[:120]}\""]
    lines.append("Jev scores " + ", ".join(f"**{t}** at {p:.2f}" for t, p in disputes) + ".")
    if swap:
        lines.append(f"It should be **{swap[0]}** ({swap[1]:.2f}).")
    elif should_be:
        lines.append("It should be " + ", ".join(f"**{t}**" for t in should_be) + ".")
    if added:
        lines.append(f"-# Vic also added: {', '.join(added)}")
    shown = [t for t, _ in disputes[:MAX_REMOVE_BUTTONS] if t in tag_ids]
    if swap:
        old = "-".join(_b36(int(tag_ids[t])) for t in shown)  # base 36, to fit Discord's 100 character limit
        buttons = [{"type": 2, "style": 1, "label": f"Swap {' and '.join(shown)} for {swap[0]}"[:80],
                    "emoji": {"name": "🔁"}, "custom_id": f"njt:swap:{thread.id}:{tag_ids[swap[0]]}:{old}"}]
    else:
        buttons = [{"type": 2, "style": 4, "label": f"Remove {t}"[:80], "emoji": {"name": "🗑️"},
                    "custom_id": f"njt:rm:{thread.id}:{tag_ids[t]}"} for t in shown]
    if len(buttons) > 1:
        buttons.append({"type": 2, "style": 4, "label": "Remove all", "emoji": {"name": "🧹"},
                        "custom_id": f"njt:all:{thread.id}:0"})
    buttons.append({"type": 2, "style": 2, "label": "Keep as is", "emoji": {"name": "👍"},
                    "custom_id": f"njt:keep:{thread.id}:0"})
    container = {"type": 17, "accent_color": 0xF0B232, "components": [
        {"type": 10, "content": "\n".join(lines)},
        {"type": 1, "components": buttons}]}
    return {"flags": 1 << 15, "components": [container],
            "allowed_mentions": {"users": [str(ping)] if ping else []}}  # the author is never pinged (unless it's ping)


async def post_dispute(client, thread, disputes: List[Tuple[str, float]], added: List[str],
                       own: Iterable[str] = (), probs: Optional[Dict[str, float]] = None,
                       author_id: Optional[int] = None) -> None:
    if not disputes:
        return
    should_be, guess = right_tags(own, probs, disputes, added)
    if not should_be and not guess:
        # Nothing to put in its place, and a post can't have no tags: there would be nothing to decide.
        logger.info("[NEWSFEED] member post %s: Jev disputes %s but no other tag fits, so no card", thread.id,
                    ", ".join(t for t, _ in disputes))
        return
    channel_id = getattr(config, "NEWSFEED_TAG_DISPUTE_CHANNEL_ID", None)
    if not channel_id:
        return
    from discord.http import Route
    tag_ids = {t.name: t.id for t in getattr(thread.parent, "available_tags", [])}
    body = card_body(thread, author_id or thread.owner_id, disputes, added, tag_ids,
                     getattr(config, "NEWSFEED_TAG_DISPUTE_PING", None), should_be,
                     (guess, probs[guess]) if guess else None)
    await client.http.request(Route("POST", "/channels/{channel_id}/messages", channel_id=int(channel_id)), json=body)


def _may_decide(user) -> bool:
    if getattr(user, "id", None) in DECIDERS:
        return True
    perms = getattr(user, "guild_permissions", None)
    return bool(perms and (perms.manage_threads or perms.administrator))


def _card_buttons(message) -> Tuple[Optional[discord.ui.LayoutView], List[discord.ui.Button]]:
    try:
        view = discord.ui.LayoutView.from_message(message)
        return view, [c for c in view.walk_children() if isinstance(c, discord.ui.Button)]
    except Exception:
        logger.debug("[NEWSFEED] could not rebuild the tag dispute card", exc_info=True)
        return None, []


def _rm_tag_id(custom_id: str) -> Optional[int]:
    parts = (custom_id or "").split(":")
    return int(parts[3]) if len(parts) == 4 and parts[1] == "rm" else None


class TagDisputeButton(discord.ui.DynamicItem[discord.ui.Button],
                       template=r"njt:(?P<action>rm|all|keep|swap):(?P<thread>\d+):(?P<tag>\d+)(?::(?P<old>[0-9a-z-]+))?"):
    """Remove <tag> takes that one tag off and greys out only its own button, so several can be removed one by one.
    Remove all takes every tag still offered on the card. Swap puts Jev's tag on and takes the disputed ones off. Keep as is, or nothing left to remove, closes the card."""

    def __init__(self, action: str = "keep", thread_id: int = 0, tag_id: int = 0, label: str = "Keep as is",
                 old: str = ""):
        self.action, self.thread_id, self.tag_id = action, int(thread_id), int(tag_id)
        self.old = {int(x, 36) for x in old.split("-") if x}
        super().__init__(discord.ui.Button(label=label[:80], custom_id=f"njt:{action}:{self.thread_id}:{self.tag_id}"
                                                   + (f":{old}" if old else "")))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["action"], int(match["thread"]), int(match["tag"]), getattr(item, "label", None) or "",
                   match["old"] or "")

    async def callback(self, interaction):
        if not _may_decide(interaction.user):
            await interaction.response.send_message("Only mods can decide this one.", ephemeral=True)
            return
        # Ack first: editing the post's tags can take longer than Discord's 3 seconds.
        await interaction.response.defer()
        view, buttons = _card_buttons(interaction.message)
        open_rm = [b for b in buttons if not b.disabled and _rm_tag_id(b.custom_id) is not None]
        if self.action == "rm":
            targets = {self.tag_id}
        elif self.action == "all":
            targets = {_rm_tag_id(b.custom_id) for b in open_rm} or set()
        elif self.action == "swap":
            targets = self.old
        else:
            targets = set()
        note = f"👍 {interaction.user.mention} kept the tags on <#{self.thread_id}>."
        done: set = set()
        if targets:
            try:
                thread = interaction.client.get_channel(self.thread_id) or \
                    await interaction.client.fetch_channel(self.thread_id)
                keep = [t for t in thread.applied_tags if t.id not in targets]
                gone = [t for t in thread.applied_tags if t.id in targets]
                new = next((t for t in thread.parent.available_tags if t.id == self.tag_id), None) \
                    if self.action == "swap" else None
                if self.action == "swap" and new is None:
                    await interaction.followup.send("That tag isn't in the forum any more.", ephemeral=True)
                    return
                if gone and new is not None and new not in keep:
                    keep.append(new)
                if not gone:
                    note = f"Already off <#{self.thread_id}>."
                    done = targets
                elif not keep:
                    await interaction.followup.send(
                        "That would leave the post with no tags, and the forum needs one. Add another tag to it first, "
                        "or remove fewer.", ephemeral=True)
                    return
                else:
                    await thread.edit(applied_tags=keep, reason=f"Tag dispute: removed by {interaction.user}")
                    done = targets
                    note = (f"🗑️ {interaction.user.mention} removed {', '.join(f'**{t.name}**' for t in gone)} "
                            f"from <#{self.thread_id}>.")
                    if new is not None:
                        note = (f"🔁 {interaction.user.mention} swapped {', '.join(f'**{t.name}**' for t in gone)} for "
                                f"**{new.name}** on <#{self.thread_id}>.")
            except discord.NotFound:
                note, done = "That post is gone.", targets
                targets = {_rm_tag_id(b.custom_id) for b in open_rm}
            except Exception:
                logger.warning("[NEWSFEED] tag dispute removal failed for %s", self.thread_id, exc_info=True)
                await interaction.followup.send("Couldn't change the tags. Check the logs.", ephemeral=True)
                return
        if view is not None:
            still_open = [b for b in open_rm if _rm_tag_id(b.custom_id) not in done]
            close = self.action == "keep" or not still_open
            for b in buttons:
                tid = _rm_tag_id(b.custom_id)
                if tid is not None and tid in done:
                    b.disabled, b.style = True, discord.ButtonStyle.success
                elif close:
                    b.disabled = True
                    if b.custom_id == self.custom_id:
                        b.style = discord.ButtonStyle.success
            try:
                await interaction.edit_original_response(view=view)
            except Exception:
                logger.debug("[NEWSFEED] could not update the tag dispute card", exc_info=True)
        await interaction.followup.send(note, allowed_mentions=discord.AllowedMentions.none())


BUTTONS = (TagDisputeButton,)
