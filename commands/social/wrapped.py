"""UKPlace Wrapped. Cards live on the bot. Download a private film only when its owner asks."""
import asyncio
import hashlib
import io
import json
import logging
import re
from math import ceil
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import aiohttp
import discord

from config import CHANNELS, GUILD_ID

log = logging.getLogger(__name__)
RELEASE_DIR = Path.home() / "ukplace-wrapped" / "2026"
PERIOD = "1 January to 16 December 2026"
DM_COOLDOWN_SECONDS = 30 * 60
FILM_RETRY_SECONDS = 60
QUEUE_POLL_SECONDS = 20
# Limit concurrent uploads on the bot, especially just after the announcement.
_uploads = asyncio.Semaphore(3)
_pending_dms = set()
_pending_shares = set()
_dm_retry_at = {}
_recent_shares = {}


def _manifest(directory: Path) -> dict:
    path = directory / "manifest.json"
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Invalid Wrapped manifest path")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (manifest["year"], manifest["since"], manifest["until"]) != (2026, "2026-01-01", "2026-12-16"):
        raise ValueError("Wrong Wrapped release")
    members = manifest["members"]
    if not isinstance(members, dict) or not members or not all(type(v) is bool for v in members.values()):
        raise ValueError("Invalid Wrapped membership")
    return manifest


def _pending_dir() -> Path:
    return RELEASE_DIR.with_name("2026.pending")


def _check_private(directory: Path):
    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise ValueError("Wrapped requests need a private directory")


def _requests() -> Path:
    return _pending_dir() / "requests"


def _enqueue(uid: int) -> None:
    # Empty, private markers survive restarts. Never persist interactions or DM content.
    _check_private(_pending_dir())
    queue = _requests()
    queue.mkdir(mode=0o700, exist_ok=True)
    _check_private(queue)
    marker = queue / str(uid)
    try:
        marker.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        if marker.is_symlink() or not marker.is_file():
            raise ValueError("Invalid request marker")


def _queued() -> list[int]:
    queue = _requests()
    if not queue.is_dir():
        return []
    _check_private(_pending_dir())
    _check_private(queue)
    return [int(p.name) for p in queue.iterdir()
            if re.fullmatch(r"[1-9][0-9]{0,19}", p.name) and not p.is_symlink() and p.is_file()]


def _card_path(directory: Path, uid: int) -> Path:
    path = directory / f"{uid}.png"
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 18 * 1024**2:
        raise ValueError("Unavailable Wrapped attachment")
    return path


class _Release(NamedTuple):
    # Eligibility always comes from the full list, never the rolling subset.
    members: dict
    directory: Path | None = None
    manifest: dict | None = None

    def ready(self, uid: int) -> bool:
        key = str(uid)
        if key not in self.members or self.manifest is None:
            return False
        if self.directory == RELEASE_DIR:
            return True
        video = self.members[key]
        if self.manifest["members"].get(key) is not video:
            return False
        try:
            if video:
                _film_reference(self.manifest, uid)
            _card_path(self.directory, uid)
        except (KeyError, TypeError, ValueError, OSError):
            return False
        return True


def _release() -> _Release | None:
    """Only an explicit operator switch can make a partial release available."""
    if (RELEASE_DIR / "manifest.json").is_file():
        final = _manifest(RELEASE_DIR)
        return _Release(final["members"], RELEASE_DIR, final)

    pending = _pending_dir()
    if not (pending / "manifest.json").is_file():
        return None
    _check_private(pending)
    members = _manifest(pending)["members"]
    switch = pending / "stream.enabled"
    staged = RELEASE_DIR.with_name("2026.ready")
    if switch.is_file() and not switch.is_symlink() and (staged / "manifest.json").is_file():
        try:
            _check_private(staged)
            rolling = _manifest(staged)
            drive = rolling["drive"]
            if not re.fullmatch("[0-9a-f]{64}", drive["release"]) or not isinstance(drive["videos"], dict):
                raise ValueError("Invalid Wrapped drive index")
            return _Release(members, staged, rolling)
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("Rolling Wrapped index unavailable (%s)", type(error).__name__)
    return _Release(members)


def _attachment(uid: int) -> tuple[dict, bytes]:
    # The operator can pause streaming or promote the final directory while a
    # request is waiting for an upload slot. Resolve the card and index together.
    release = _release()
    if release is None or not release.ready(uid):
        raise ValueError("Card withdrawn")
    return release.manifest, _card_path(release.directory, uid).read_bytes()


async def _download_video(release: str, digest: str, size: int) -> bytes:
    """Limit transfer size and lifetime. No Drive links or cached video files."""
    process = await asyncio.create_subprocess_exec(
        str(Path.home() / ".local/bin/rclone"), "cat",
        f"gdrive:UKPlace Wrapped 2026 {release}/{digest}.mp4",
        "--drive-skip-shortcuts", "--head", str(size + 1), "--retries", "1", "--low-level-retries", "2",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    # Keep the reader alive during cancellation. A full stdout pipe can block
    # process.wait() even after kill(), so let communicate() drain and reap.
    transfer = asyncio.create_task(process.communicate())
    try:
        data, _ = await asyncio.wait_for(asyncio.shield(transfer), timeout=45)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        if not transfer.done():
            await transfer
    if process.returncode:
        raise OSError("Drive download failed")
    return data


def _film_reference(manifest: dict, uid: int) -> tuple[str, str, int]:
    drive = manifest["drive"]
    release = drive["release"]
    entry = drive["videos"][str(uid)]
    digest, size = entry["sha256"], entry["bytes"]
    if not all(re.fullmatch("[0-9a-f]{64}", x) for x in (release, digest)):
        raise ValueError("Invalid film reference")
    if type(size) is not int or not 0 < size <= 18 * 1024**2:
        raise ValueError("Invalid film size")
    return release, digest, size


async def _film(manifest: dict, uid: int) -> bytes:
    release, digest, size = _film_reference(manifest, uid)
    data = await _download_video(release, digest, size)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Film did not match its member record")
    return data


def _fingerprint(card: bytes) -> str:
    return hashlib.sha256(card).hexdigest()[:20]


def _file(data: bytes, suffix: str) -> discord.File:
    return discord.File(io.BytesIO(data), filename=f"UKPlace-Wrapped-2026.{suffix}")


class ShareCard(discord.ui.DynamicItem[discord.ui.Button],
                template=r"wrapped:2026:(?P<uid>[0-9]{1,20}):(?P<digest>[a-f0-9]{20})"):
    """The button survives a restart and stays bound to the exact card in this DM."""

    def __init__(self, uid: int, digest: str):
        self.uid = uid
        self.digest = digest
        super().__init__(discord.ui.Button(
            label="Share my card in #general", style=discord.ButtonStyle.primary,
            custom_id=f"wrapped:2026:{uid}:{digest}",
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["uid"]), match["digest"])

    async def callback(self, interaction: discord.Interaction):
        uid = self.uid
        if (interaction.guild_id is not None or interaction.user.id != uid
                or interaction.message.author.id != interaction.client.user.id):
            await interaction.response.send_message("Only the recipient can share their card.", ephemeral=True)
            return
        if uid in _pending_shares or monotonic() - _recent_shares.get(uid, -60) < 60:
            await interaction.response.send_message("Your card is already being shared or was just posted.", ephemeral=True)
            return

        _pending_shares.add(uid)
        try:
            await interaction.response.defer()
            guild = interaction.client.get_guild(GUILD_ID)
            channel = guild and guild.get_channel(CHANNELS.GENERAL)
            if channel is None:
                await interaction.followup.send("I can't reach #general right now. Try again later.", ephemeral=True)
                return
            try:
                member = await guild.fetch_member(uid)
            except discord.NotFound:
                member = None
            perms = channel.permissions_for(member) if member else None
            if (not member or member.pending or member.is_timed_out() or not perms.view_channel
                    or not perms.send_messages or not perms.attach_files):
                await interaction.followup.send("You need permission to post pictures in UKPlace #general.", ephemeral=True)
                return
            _, card = await asyncio.to_thread(_attachment, uid)
            if _fingerprint(card) != self.digest:
                await interaction.followup.send("Your card has changed. Run /wrapped again to see it first.", ephemeral=True)
                return
            posted = await channel.send(
                f"<@{uid}> shared their **UKPlace Wrapped 2026**",
                file=_file(card, "png"), allowed_mentions=discord.AllowedMentions.none(),
            )
            _recent_shares[uid] = monotonic()
            view = discord.ui.View(timeout=None)
            view.add_item(discord.ui.Button(label="View my card in #general", url=posted.jump_url))
            try:
                await interaction.edit_original_response(view=view)
            except discord.HTTPException:
                await interaction.followup.send(f"Your card is in #general. {posted.jump_url}", ephemeral=True)
        except (discord.HTTPException, OSError, ValueError, KeyError, TypeError):
            log.exception("Could not share Wrapped card for %s", uid)
            await interaction.followup.send("I couldn't share your card. Please try again later.", ephemeral=True)
        finally:
            _pending_shares.discard(uid)


async def _send_wrapped(recipient, *, queued: bool = False) -> bool:
    """Return whether a manual request had to fall back to just its card."""
    uid = recipient.id
    async with _uploads:
        manifest, card = await asyncio.to_thread(_attachment, uid)
        files = [_file(card, "png")]
        view = discord.ui.View(timeout=None)
        view.add_item(ShareCard(uid, _fingerprint(card)))
        delayed = False
        if manifest["members"][str(uid)]:
            try:
                film = await _film(manifest, uid)
            except (OSError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as error:
                log.warning("Wrapped film unavailable for %s (%s)", uid, type(error).__name__)
                if queued:
                    raise
                delayed = True
                note = "Here's your card. I couldn't fetch your video yet. Try /wrapped again in a minute."
            else:
                files.insert(0, _file(film, "mp4"))
                note = "Press play to watch your video here. Only your card will be shared if you press the button."
        else:
            note = "Here's your card. Videos are for members who sent at least 50 messages."
        # Discord enforces an explicit nonce, so a retry after a lost response
        # or a restart during upload won't duplicate a recent queued DM.
        await recipient.send(
            f"**Your UKPlace Wrapped 2026**\n{PERIOD}\n\n{note}",
            files=files, view=view, allowed_mentions=discord.AllowedMentions.none(),
            nonce=f"w26-{uid}" if queued else None,
        )
        # A card sent because Drive failed must still allow the promised video retry.
        _dm_retry_at[uid] = monotonic() + (FILM_RETRY_SECONDS if delayed else DM_COOLDOWN_SECONDS)
        return delayed


def _deliverable() -> list[int]:
    """Read one snapshot for the whole queue. Unfinished requests cost no Discord calls."""
    requests = _queued()
    if not requests:
        return []
    release = _release()
    if release is None or release.directory is None:
        return []
    if release.directory == RELEASE_DIR:
        return requests  # The final list can also withdraw earlier eligibility.
    return [uid for uid in requests if release.ready(uid)]


async def deliver_queued(client: discord.Client):
    """One pass through explicit requests only, paced separately from live commands."""
    candidates = await asyncio.to_thread(_deliverable)
    if not candidates:
        return
    guild = client.get_guild(GUILD_ID)
    if guild is None:
        return
    for index, uid in enumerate(candidates):
        if index:
            await asyncio.sleep(1)
        if getattr(client, "_shutting_down", False) is True:
            return
        marker = _requests() / str(uid)
        if uid in _pending_dms or not marker.is_file() or marker.is_symlink():
            continue
        _pending_dms.add(uid)
        try:
            # A pass may take minutes. Respect a pause or final rename between DMs.
            release = await asyncio.to_thread(_release)
            if release is None or (release.directory != RELEASE_DIR and not release.ready(uid)):
                continue
            # A completed delivery may have left its marker after a filesystem
            # error. Retry the cleanup without issuing another DM.
            if str(uid) in release.members and uid not in _dm_retry_at:
                member = await guild.fetch_member(uid)
                if member.id == uid and not member.bot:
                    await _send_wrapped(member, queued=True)
        except (discord.NotFound, discord.Forbidden):
            # Member left or disabled DMs. They can run /wrapped again later.
            pass
        except (discord.HTTPException, aiohttp.ClientError, OSError, ValueError, KeyError, TypeError) as error:
            log.warning("Wrapped request retained for retry (%s)", type(error).__name__)
            continue
        finally:
            _pending_dms.discard(uid)
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            log.exception("Could not clear completed Wrapped request")


async def run_wrapped_queue(client: discord.Client):
    while not client.is_closed():
        await client.wait_until_ready()
        try:
            await deliver_queued(client)
        except Exception:
            log.exception("Could not process pending Wrapped requests")
        await asyncio.sleep(QUEUE_POLL_SECONDS)


async def handle_wrapped_command(interaction: discord.Interaction):
    """Acknowledge privately in UKPlace. Never fall back to posting files in a channel."""
    if interaction.guild_id != GUILD_ID or interaction.user.bot:
        await interaction.response.send_message("Run /wrapped in UKPlace to get your own recap.", ephemeral=True)
        return
    uid = interaction.user.id
    await interaction.response.defer(ephemeral=True, thinking=True)
    reply = interaction.edit_original_response
    if uid in _pending_dms:
        await reply(content="I'm already processing your request. No need to run /wrapped again.")
        return
    remaining = _dm_retry_at.get(uid, 0) - monotonic()
    if remaining > 0:
        amount, unit = (ceil(remaining / 60), "minute") if remaining > 60 else (ceil(remaining), "second")
        wait = f"{amount} {unit}{'s' if amount != 1 else ''}"
        await reply(content=f"Check your DMs for your Wrapped. You can run /wrapped again in {wait}.")
        return
    _pending_dms.add(uid)
    try:
        release = await asyncio.to_thread(_release)
        if release is None:
            await reply(content="UKPlace Wrapped 2026 isn't ready yet. Check back after the announcement.")
            return
        if str(uid) not in release.members:
            await reply(content=f"Wrapped needs at least 10 messages in UKPlace from {PERIOD}.")
            return
        if not release.ready(uid):
            await asyncio.to_thread(_enqueue, uid)
            delivery = ("your video and card as soon as they're ready" if release.members[str(uid)]
                        else "your card as soon as it's ready")
            await reply(content=(
                "We're getting everyone's Wrapped ready in the background. Your request is saved! "
                f"I'll DM you {delivery}. No need to run /wrapped again."
            ))
            return
        if (_requests() / str(uid)).is_file():
            await reply(content="You're already on the list. I'll DM your Wrapped as soon as it's ready.")
            return
        delayed = await _send_wrapped(interaction.user)
    except discord.Forbidden:
        await reply(content="I couldn't DM you. Allow direct messages from UKPlace members, then run /wrapped again.")
    except (discord.HTTPException, aiohttp.ClientError, OSError, ValueError, KeyError, TypeError):
        log.exception("Could not deliver Wrapped for %s", uid)
        await reply(content="I couldn't send your Wrapped just now. Please try again later.")
    else:
        if delayed:
            await reply(content="Your card is in your DMs. Try /wrapped again in a minute for your video.")
        else:
            await reply(content="Your Wrapped is in your DMs. Only you can choose to share your card.")
    finally:
        _pending_dms.discard(uid)
