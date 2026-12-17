"""Private, offline checks for one public Wrapped card per member per year."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands.social import wrapped
from config import CHANNELS, GUILD_ID

UID = 123456789012345678
LINK = f"https://discord.com/channels/{GUILD_ID}/{CHANNELS.GENERAL}/42"


class ShareOnceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.shares = root / "2026.shared"
        self.enterContext(patch.object(wrapped, "RELEASE_DIR", root / "2026"))
        self.enterContext(patch.dict(wrapped._recent_shares, clear=True))
        self.card = self.enterContext(patch.object(wrapped, "_attachment", return_value=({}, b"card")))
        self.click = MagicMock(guild_id=None, response=AsyncMock(), followup=AsyncMock(),
                               edit_original_response=AsyncMock())
        self.click.user.id = UID
        self.click.message.author.id = self.click.client.user.id
        guild = self.click.client.get_guild.return_value
        member = MagicMock(id=UID, pending=False)
        member.is_timed_out.return_value = False
        guild.fetch_member = AsyncMock(return_value=member)
        general = guild.get_channel.return_value
        general.permissions_for.return_value = discord.Permissions.all()
        self.send = general.send = AsyncMock(return_value=MagicMock(jump_url=LINK))

    async def _share(self, card=b"card"):
        button = wrapped.ShareCard(self.click.user.id, wrapped._fingerprint(card))
        await button.callback(self.click)

    async def test_fresh_and_old_dms_after_restart_get_the_original_link(self):
        await self._share()
        self.assertEqual(self.shares.stat().st_mode & 0o777, 0o700)
        receipt = self.shares / str(UID)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        self.assertEqual(receipt.read_text(), LINK)
        wrapped._recent_shares.clear()
        await self._share()
        self.card.return_value = ({}, b"updated")
        await self._share(b"updated")
        self.send.assert_awaited_once()
        self.assertEqual(self.click.edit_original_response.await_count, 3)
        view = self.click.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(view.children[0].url, LINK)
        self.assertEqual(self.send.await_args.kwargs["file"].filename, "UKPlace-Wrapped-2026.png")

    async def test_failed_send_can_retry_with_same_member_scoped_nonce(self):
        self.send.side_effect = [TimeoutError(), MagicMock(jump_url=LINK)]
        with self.assertLogs(wrapped.log, level="ERROR"):
            await self._share()
        wrapped._recent_shares.clear()
        await self._share()
        await self._share()
        self.assertEqual(self.send.await_count, 2)
        first, retry = [call.kwargs["nonce"] for call in self.send.await_args_list]
        self.assertTrue(first)
        self.assertEqual(first, retry)
        self.assertNotEqual(first, f"w26-{UID}")  # private delivery and public post are distinct
        self.assertLessEqual(len(first), 25)

    async def test_stale_and_unsafe_attempts_do_not_use_up_the_share(self):
        await self._share(b"stale")
        self.shares.mkdir(mode=0o700, exist_ok=True)
        receipt = self.shares / str(UID)
        receipt.symlink_to(self.shares / "elsewhere")
        with self.assertLogs(wrapped.log, level="ERROR"):
            await self._share()
        self.send.assert_not_awaited()
        receipt.unlink()
        await self._share()
        self.send.assert_awaited_once()

    async def test_simultaneous_clicks_cannot_publish_twice(self):
        started, finish = asyncio.Event(), asyncio.Event()

        async def send(*args, **kwargs):
            started.set()
            await finish.wait()
            return MagicMock(jump_url=LINK)

        self.send.side_effect = send
        first = asyncio.create_task(self._share())
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            await self._share()
            with self.assertRaises(BlockingIOError):
                wrapped._share_receipt(UID)
        finally:
            finish.set()
            await first
        self.send.assert_awaited_once()
