"""Offline checks for private Wrapped delivery and explicit sharing to #general."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands.social import wrapped
from config import CHANNELS, GUILD_ID


OWNER = 123456789012345678
OTHER = OWNER + 1


class WrappedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.release = Path(tmp.name)
        self.enterContext(patch.object(wrapped, "RELEASE_DIR", self.release))
        self.enterContext(patch.dict(wrapped._recent_shares, clear=True))
        self.enterContext(patch.dict(wrapped._recent_dms, clear=True))
        self.manifest = self.release / "manifest.json"
        self.manifest.write_text(json.dumps({
            "year": 2026, "since": "2026-01-01", "until": "2026-12-16",
            "members": {str(OWNER): True, str(OTHER): False},
        }))
        self.card = self.release / f"{OWNER}.png"
        self.card.write_bytes(b"own card")
        (self.release / f"{OWNER}.mp4").write_bytes(b"own film")
        (self.release / f"{OTHER}.png").write_bytes(b"other card")

        i = self.command = MagicMock(guild_id=GUILD_ID)
        i.response = AsyncMock()
        i.edit_original_response = AsyncMock()
        i.user.id = OWNER
        i.user.bot = False
        i.user.send = AsyncMock(side_effect=self._read_files)
        self.guild = i.client.get_guild.return_value
        self.guild.id = GUILD_ID
        self.member = MagicMock(id=OWNER, pending=False)
        self.member.is_timed_out.return_value = False
        self.guild.fetch_member = AsyncMock(return_value=self.member)
        self.general = self.guild.get_channel.return_value
        self.general.id = CHANNELS.GENERAL
        self.general.guild = self.guild
        self.general.permissions_for.return_value = discord.Permissions.all()
        self.general.send = AsyncMock(side_effect=self._read_files)
        self.click = MagicMock(guild_id=None, guild=None, client=i.client, user=i.user)
        self.click.message.author.id = i.client.user.id
        self.click.response = AsyncMock()
        self.click.followup = AsyncMock()
        self.click.edit_original_response = AsyncMock()

    def _read_files(self, *args, **kwargs):
        # Capture real discord.File bytes while the streams are open.
        files = kwargs["files"] if "files" in kwargs else [kwargs["file"]]
        self.sent = {Path(f.filename).suffix: f.fp.read() for f in files}
        self.assertEqual(len(files), len(self.sent))
        return MagicMock(jump_url="https://discord.com/channels/1/2/3")

    async def _request(self, uid=OWNER):
        self.command.user.id = uid
        await wrapped.handle_wrapped_command(self.command)
        self.command.user.send.assert_awaited_once()
        self.assertTrue(self.command.response.defer.await_args.kwargs["ephemeral"])
        self.general.send.assert_not_awaited()
        return self.command.user.send.await_args.kwargs["view"].children[0]

    async def test_private_video_and_card_then_only_the_card_after_restart(self):
        button = await self._request()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.assertIsInstance(button, wrapped.ShareCard)
        match = button.template.fullmatch(button.custom_id)
        restored = await wrapped.ShareCard.from_custom_id(self.click, button.item, match)
        await restored.callback(self.click)
        self.command.client.get_guild.assert_called_with(GUILD_ID)
        self.guild.get_channel.assert_called_with(CHANNELS.GENERAL)
        self.guild.fetch_member.assert_awaited_with(OWNER)
        self.general.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"own card"})
        self.click.edit_original_response.assert_awaited_once()
        await button.callback(self.click)
        self.general.send.assert_awaited_once()

    async def test_card_only_member(self):
        await self._request(OTHER)
        self.assertEqual(self.sent, {".png": b"other card"})

    async def test_wrong_server(self):
        self.command.guild_id = GUILD_ID + 1
        await wrapped.handle_wrapped_command(self.command)
        self.assertTrue(self.command.response.send_message.await_args.kwargs["ephemeral"])
        self.command.user.send.assert_not_awaited()

    async def test_no_release(self):
        self.manifest.unlink()
        await wrapped.handle_wrapped_command(self.command)
        self.command.edit_original_response.assert_awaited_once()
        self.command.user.send.assert_not_awaited()

    async def test_not_in_manifest(self):
        self.command.user.id = OWNER + 2
        await wrapped.handle_wrapped_command(self.command)
        self.assertIn("10 messages", self.command.edit_original_response.await_args.kwargs["content"])
        self.command.user.send.assert_not_awaited()

    async def test_closed_dms_never_send_publicly(self):
        self.command.user.send.side_effect = discord.Forbidden(MagicMock(status=403), "closed")
        await wrapped.handle_wrapped_command(self.command)
        self.assertTrue(self.command.response.defer.await_args.kwargs["ephemeral"])
        self.command.edit_original_response.assert_awaited_once()
        self.general.send.assert_not_awaited()

    async def test_only_the_owner_in_the_dm_can_share(self):
        button = await self._request()
        self.click.user = MagicMock(id=OTHER)
        await button.callback(self.click)
        self.click.user = self.command.user
        self.click.guild_id = GUILD_ID
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def test_member_cannot_bypass_channel_permissions(self):
        button = await self._request()
        self.general.permissions_for.return_value.attach_files = False
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def test_stale_button_cannot_publish_an_unseen_card(self):
        button = await self._request()
        self.card.write_bytes(b"replacement")
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def test_refuse_wrong_period_or_missing_film(self):
        original = self.manifest.read_text()
        self.manifest.write_text(original.replace("2026-12-16", "2026-12-10"))
        with self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.handle_wrapped_command(self.command)
            self.manifest.write_text(original)
            (self.release / f"{OWNER}.mp4").unlink()
            await wrapped.handle_wrapped_command(self.command)
        self.command.user.send.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_timed_out_member_cannot_share(self):
        button = await self._request()
        self.member.is_timed_out.return_value = True
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def test_repeat_request_does_not_double_send(self):
        await self._request()
        await wrapped.handle_wrapped_command(self.command)
        self.command.user.send.assert_awaited_once()
