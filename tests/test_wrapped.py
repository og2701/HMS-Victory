"""Offline checks for private Wrapped delivery and explicit sharing to #general."""
import asyncio
import importlib.util
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands.social import wrapped
from config import CHANNELS, GUILD_ID


OWNER = 123456789012345678
OTHER = OWNER + 1
RELEASE = "a" * 64
DIGEST = sha256(b"own film").hexdigest()


def _release():
    return {
        "year": 2026, "since": "2026-01-01", "until": "2026-12-16",
        "members": {str(OWNER): True, str(OTHER): False},
        "drive": {"release": RELEASE, "videos": {str(OWNER): {"sha256": DIGEST, "bytes": 8}}},
    }


class DriveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(wrapped, "RELEASE_DIR", Path(tmp) / "2026"))
        self.spawn = self.enterContext(patch.object(wrapped.asyncio, "create_subprocess_exec"))
        self.process = MagicMock(returncode=0, communicate=AsyncMock(), wait=AsyncMock())
        self.spawn.return_value = self.process

    async def test_one_extra_byte_detects_oversized_download(self):
        self.process.communicate.return_value = (b"own film!", None)
        with self.assertRaises(ValueError):
            await wrapped._film(_release(), OWNER)
        args = self.spawn.await_args.args
        self.assertEqual(args[1:3], ("cat", f"gdrive:UKPlace Wrapped 2026 {RELEASE}/{DIGEST}.mp4"))
        self.assertIn("--drive-skip-shortcuts", args)
        self.assertEqual(args[args.index("--head") + 1], "9")
        self.assertEqual(args[args.index("--low-level-retries") + 1], "5")
        self.assertEqual(args[args.index("--retries") + 1], "1")
        self.assertEqual(self.spawn.await_args.kwargs["stderr"], asyncio.subprocess.DEVNULL)
        self.process.kill.assert_not_called()

    def _stall_transfer(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def communicate():
            started.set()
            await stopped.wait()
            await asyncio.sleep(0)  # drain buffered stdout before reaping
            self.process.returncode = -9
            return b"partial", None

        self.process.returncode = None
        self.process.communicate.side_effect = communicate
        self.process.kill.side_effect = stopped.set
        return started

    async def test_timeout_kills_and_reaps_downloader(self):
        self._stall_transfer()
        wait_for = wrapped.asyncio.wait_for

        async def expire(awaitable, timeout):
            self.assertEqual(timeout, 30)
            return await wait_for(awaitable, timeout=0)

        with patch.object(wrapped.asyncio, "wait_for", expire), self.assertRaises(TimeoutError):
            await wrapped._film(_release(), OWNER)
        self.process.kill.assert_called_once()
        self.assertEqual(self.process.returncode, -9)

    async def test_cancellation_drains_stdout_before_returning(self):
        started = self._stall_transfer()
        task = asyncio.create_task(wrapped._film(_release(), OWNER))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.process.kill.assert_called_once()
        self.process.communicate.assert_awaited_once()
        self.assertEqual(self.process.returncode, -9)

    async def test_invalid_manifest_fields_never_reach_rclone(self):
        for field, value in (("release", "../other"), ("sha256", "a" * 63),
                             ("bytes", 18 * 1024**2 + 1), ("bytes", True), ("bytes", 0)):
            with self.subTest(field=field, value=value):
                manifest = _release()
                drive = manifest["drive"]
                target = drive if field == "release" else drive["videos"][str(OWNER)]
                target[field] = value
                with self.assertRaises(ValueError):
                    await wrapped._film(manifest, OWNER)
        self.spawn.assert_not_awaited()


class WrappedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.release = Path(tmp.name) / "2026"
        self.release.mkdir(mode=0o700)
        self.enterContext(patch.object(wrapped, "RELEASE_DIR", self.release))
        self.enterContext(patch.dict(wrapped._recent_shares, clear=True))
        self.enterContext(patch.dict(wrapped._dm_retry_at, clear=True))
        self.enterContext(patch.dict(wrapped._film_retry_at, clear=True))
        self.now = self.enterContext(patch.object(wrapped, "monotonic", return_value=1000))
        self.download = self.enterContext(patch.object(wrapped, "_download_video", return_value=b"own film"))
        self.manifest = self.release / "manifest.json"
        self.data = _release()
        self.manifest.write_text(json.dumps(self.data))
        self.card = self.release / f"{OWNER}.png"
        self.card.write_bytes(b"own card")
        (self.release / f"{OTHER}.png").write_bytes(b"other card")

        i = self.command = MagicMock(guild_id=GUILD_ID)
        i.response = AsyncMock()
        i.edit_original_response = AsyncMock()
        i.user.id = OWNER
        i.user.bot = False
        i.user.send = AsyncMock(side_effect=self._read_files)
        self.guild = i.client.get_guild.return_value
        self.guild.id = GUILD_ID
        self.member = MagicMock(id=OWNER, pending=False, bot=False)
        self.member.send = AsyncMock(side_effect=self._read_files)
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
        self.assertNotRegex(self.command.user.send.await_args.args[0], r"https?://|gdrive:|[a-f0-9]{64}")
        return self.command.user.send.await_args.kwargs["view"].children[0]

    async def test_private_video_and_card_then_only_the_card_after_restart(self):
        button = await self._request()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)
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
        self.download.assert_awaited_once()

    async def test_card_only_member(self):
        await self._request(OTHER)
        self.assertEqual(self.sent, {".png": b"other card"})
        self.download.assert_not_awaited()

    async def _expect_queued_video(self):
        with self.assertLogs(wrapped.log, level="WARNING") as logs:
            await wrapped.handle_wrapped_command(self.command)
        self.assertTrue(self.command.response.defer.await_args.kwargs["ephemeral"])
        reply = self.command.edit_original_response.await_args.kwargs["content"]
        self.assertIn("Your request is saved", reply)
        self.assertIn("video and card", reply)
        self.assertNotIn("gdrive:", reply + "".join(logs.output))
        self.assertEqual(wrapped._queued(), [OWNER])
        self.assertNotIn(OWNER, wrapped._dm_retry_at)
        self.command.user.send.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_wrong_video_same_size(self):
        self.download.return_value = b"not mine"
        await self._expect_queued_video()
        self.download.assert_awaited_once()

    async def test_video_timeout_defers_both_attachments_and_share_button(self):
        self.download.side_effect = TimeoutError("gdrive:private")
        await self._expect_queued_video()
        await wrapped.handle_wrapped_command(self.command)
        self.assertIn("already on the list", self.command.edit_original_response.await_args.kwargs["content"])
        self.assertEqual(wrapped._queued(), [OWNER])
        self.download.assert_awaited_once()

    async def test_video_missing_from_drive(self):
        self.download.side_effect = FileNotFoundError("gdrive:private")
        await self._expect_queued_video()
        self.download.assert_awaited_once()

    async def test_video_index_only_has_another_member(self):
        videos = self.data["drive"]["videos"]
        videos[str(OTHER)] = videos.pop(str(OWNER))
        self.manifest.write_text(json.dumps(self.data))
        await self._expect_queued_video()
        self.download.assert_not_awaited()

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
        self.assertEqual(wrapped._queued(), [])

    def _stage(self):
        # The inactive bundle is complete, but the bot can only use the small eligibility list.
        self.enterContext(patch.object(wrapped.asyncio, "sleep", new_callable=AsyncMock))
        self.ready = self.release.rename(self.release.with_name("2026.ready"))
        pending = self.release.with_name("2026.pending")
        pending.mkdir(mode=0o700)
        self.pending = pending / "manifest.json"
        self.pending.write_text(json.dumps({k: v for k, v in self.data.items() if k != "drive"}))

    async def _queue(self, uid=OWNER):
        self.command.user.id = uid
        await wrapped.handle_wrapped_command(self.command)
        self.assertTrue(self.command.response.defer.await_args.kwargs["ephemeral"])
        reply = self.command.edit_original_response.await_args.kwargs["content"]
        self.assertIn("everyone's Wrapped ready in the background", reply)
        self.assertIn("Your request is saved", reply)
        self.assertNotIn("Keep your UKPlace DMs open", reply)
        self.assertIn("No need to run /wrapped again", reply)
        if uid == OWNER:
            self.assertIn("I'll DM you your video and card as soon as they're ready", reply)
        else:
            self.assertIn("I'll DM you your card as soon as it's ready", reply)
            self.assertNotIn("video", reply)
        self.assertEqual(wrapped._queued(), [uid])
        self.command.user.send.assert_not_awaited()
        self.general.send.assert_not_awaited()
        self.download.assert_not_awaited()

    def _stream(self, *uids):
        flag = self.pending.with_name("stream.enabled")
        flag.touch(mode=0o600)
        ready = _release()
        ready["members"] = {str(uid): ready["members"][str(uid)] for uid in uids}
        if OWNER not in uids:
            ready["drive"]["videos"].clear()
        (self.ready / "manifest.json").write_text(json.dumps(ready))
        return flag

    async def test_stream_ready_video_delivers_immediately_and_share_posts_only_card(self):
        self._stage()
        self._stream(OWNER)
        button = await self._request()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.assertEqual(wrapped._queued(), [])
        await button.callback(self.click)
        self.general.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"own card"})
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)

    async def test_stream_ready_card_only_member_does_not_need_video(self):
        self._stage()
        self._stream(OTHER)
        await self._request(OTHER)
        self.assertEqual(self.sent, {".png": b"other card"})
        self.assertEqual(wrapped._queued(), [])
        self.download.assert_not_awaited()

    async def test_stream_unfinished_member_stays_queued_until_available(self):
        self._stage()
        self._stream(OTHER)  # The owner's PNG exists but the video isn't listed yet.
        await self._queue()
        await self._queue()
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()
        self._stream(OWNER, OTHER)
        await wrapped.handle_wrapped_command(self.command)
        self.command.user.send.assert_not_awaited()
        await wrapped.deliver_queued(self.command.client)
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.assertEqual(wrapped._queued(), [])
        self.general.send.assert_not_awaited()

    async def test_stream_requires_regular_operator_flag_for_commands_and_queue(self):
        self._stage()
        flag = self.pending.with_name("stream.enabled")
        flag.symlink_to(self.pending)
        await self._queue()
        await wrapped.deliver_queued(self.command.client)
        flag.unlink()
        flag.mkdir()
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_stream_worker_sends_only_requested_ready_members(self):
        self._stage()
        await self._queue()
        self.command.user.id = OTHER
        await wrapped.handle_wrapped_command(self.command)
        self.assertCountEqual(wrapped._queued(), [OWNER, OTHER])
        self._stream(OTHER)
        self.member.id = OTHER
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"other card"})
        self.download.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_stream_pause_during_member_check_defers_the_delivery(self):
        self._stage()
        await self._queue()
        flag = self._stream(OWNER)

        async def pause(uid):
            flag.unlink()
            return self.member

        self.guild.fetch_member.side_effect = pause
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()
        self.assertEqual(wrapped._queued(), [OWNER])
        self.guild.fetch_member.side_effect = None
        flag.touch(mode=0o600)
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(wrapped._queued(), [])

    async def test_activation_during_member_check_uses_final_files(self):
        self._stage()
        await self._queue()
        self._stream(OWNER)

        async def activate(uid):
            self.ready.rename(self.release)
            self.card.write_bytes(b"activated card")
            return self.member

        self.guild.fetch_member.side_effect = activate
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"activated card"})
        self.assertEqual(wrapped._queued(), [])

    async def test_stream_incomplete_card_or_wrong_period_never_becomes_deliverable(self):
        self._stage()
        self._stream(OWNER)
        card = self.ready / self.card.name
        card.unlink()
        await self._queue()
        card.write_bytes(b"own card")
        self.data["until"] = "2026-12-10"
        (self.ready / "manifest.json").write_text(json.dumps(self.data))
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_stream_disabled_after_dm_blocks_share(self):
        self._stage()
        flag = self._stream(OWNER)
        button = await self._request()
        flag.unlink()
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def test_stream_rechecks_pending_eligibility_for_command_and_worker(self):
        self._stage()
        await self._queue()
        self._stream(OWNER)
        data = json.loads(self.pending.read_text())
        del data["members"][str(OWNER)]
        self.pending.write_text(json.dumps(data))
        await wrapped.handle_wrapped_command(self.command)
        self.assertIn("10 messages", self.command.edit_original_response.await_args.kwargs["content"])
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.command.user.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_stream_does_not_downgrade_an_eligible_video_to_a_card(self):
        self._stage()
        self._stream(OWNER)
        manifest = self.ready / "manifest.json"
        partial = json.loads(manifest.read_text())
        partial["members"][str(OWNER)] = False
        manifest.write_text(json.dumps(partial))
        await self._queue()
        partial["members"][str(OWNER)] = True
        partial["drive"]["videos"].clear()
        manifest.write_text(json.dumps(partial))
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_stream_never_upgrades_a_card_only_member_to_another_film(self):
        self._stage()
        self._stream(OTHER)
        invalid = _release()
        invalid["members"] = {str(OTHER): True}
        films = invalid["drive"]["videos"]
        films[str(OTHER)] = films.pop(str(OWNER))
        (self.ready / "manifest.json").write_text(json.dumps(invalid))
        await self._queue(OTHER)
        self.member.id = OTHER
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_final_release_overrides_rolling_manifest_and_card(self):
        self._stage()
        self._stream(OWNER)
        self.release.mkdir(mode=0o700)
        self.data["members"] = {str(OTHER): False}
        self.manifest.write_text(json.dumps(self.data))
        (self.release / f"{OTHER}.png").write_bytes(b"final card")
        await wrapped.handle_wrapped_command(self.command)
        self.assertIn("10 messages", self.command.edit_original_response.await_args.kwargs["content"])
        self.command.user.send.assert_not_awaited()
        await self._request(OTHER)
        self.assertEqual(self.sent, {".png": b"final card"})
        self.download.assert_not_awaited()

    async def test_queued_video_delivers_once_after_restart_and_activation(self):
        self._stage()
        await self._queue()
        await self._queue()
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

        # Load a fresh module to ensure the request isn't held only in memory.
        spec = importlib.util.spec_from_file_location("wrapped_restart", wrapped.__file__)
        restarted = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(restarted)
        restarted.RELEASE_DIR = self.release
        restarted._download_video = self.download
        restarted.monotonic = self.now
        self.assertEqual(restarted._queued(), [OWNER])
        self.ready.rename(self.release)
        await restarted.handle_wrapped_command(self.command)
        self.command.user.send.assert_not_awaited()
        await restarted.deliver_queued(self.command.client)
        await restarted.deliver_queued(self.command.client)
        self.assertEqual(restarted._queued(), [])
        self.guild.fetch_member.assert_awaited_once_with(OWNER)
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.general.send.assert_not_awaited()
        self.assertNotRegex(self.member.send.await_args.args[0], r"https?://|gdrive:|[a-f0-9]{64}")
        button = self.member.send.await_args.kwargs["view"].children[0]
        self.assertIsInstance(button, restarted.ShareCard)
        await button.callback(self.click)
        self.general.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"own card"})
        await restarted.handle_wrapped_command(self.command)
        self.assertIn("30 minutes", self.command.edit_original_response.await_args.kwargs["content"])
        self.command.user.send.assert_not_awaited()

    async def test_queued_card_only_never_promises_or_downloads_a_video(self):
        self._stage()
        await self._queue(OTHER)
        self.member.id = OTHER
        self.ready.rename(self.release)
        await wrapped.deliver_queued(self.command.client)
        self.guild.fetch_member.assert_awaited_once_with(OTHER)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"other card"})
        self.assertEqual(wrapped._queued(), [])
        self.download.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_ineligible_member_cannot_join_queue(self):
        self._stage()
        self.command.user.id = OWNER + 2
        await wrapped.handle_wrapped_command(self.command)
        self.assertIn("10 messages", self.command.edit_original_response.await_args.kwargs["content"])
        self.assertEqual(wrapped._queued(), [])
        self.command.user.send.assert_not_awaited()

    async def test_queue_write_failure_never_promises_a_dm(self):
        self._stage()
        with patch.object(wrapped, "_enqueue", side_effect=OSError("storage failed")):
            await wrapped.handle_wrapped_command(self.command)
        self.assertTrue(self.command.response.defer.await_args.kwargs["ephemeral"])
        reply = self.command.edit_original_response.await_args.kwargs["content"]
        self.assertIn("try again", reply.lower())
        self.assertNotIn("DM", reply)
        self.assertEqual(wrapped._queued(), [])
        self.command.user.send.assert_not_awaited()

    async def test_wrong_period_in_pending_manifest_is_rejected(self):
        self._stage()
        data = json.loads(self.pending.read_text())
        data["until"] = "2026-12-10"
        self.pending.write_text(json.dumps(data))
        with self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.handle_wrapped_command(self.command)
        self.assertEqual(wrapped._queued(), [])
        self.command.user.send.assert_not_awaited()

    async def test_queue_rejects_publicly_readable_storage(self):
        self._stage()
        self.pending.parent.chmod(0o755)
        with self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.handle_wrapped_command(self.command)
        self.assertFalse((self.pending.parent / "requests").exists())
        self.command.user.send.assert_not_awaited()

    async def test_manual_request_during_queued_delivery_never_sends_twice(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        started, release = asyncio.Event(), asyncio.Event()

        async def download(*args, **kwargs):
            started.set()
            await release.wait()
            return b"own film"

        self.download.side_effect = download
        worker = asyncio.create_task(wrapped.deliver_queued(self.command.client))
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            await asyncio.wait_for(wrapped.handle_wrapped_command(self.command), timeout=2)
            self.command.user.send.assert_not_awaited()
        finally:
            release.set()
            await worker
        self.member.send.assert_awaited_once()
        self.download.assert_awaited_once()
        self.assertEqual(wrapped._queued(), [])

    async def test_queue_retries_drive_without_sending_incomplete_dm(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        self.download.side_effect = TimeoutError("gdrive:private")
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.assertEqual(wrapped._queued(), [OWNER])
        self.download.side_effect = None
        self.now.return_value += 60
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})
        self.assertEqual(wrapped._queued(), [])
        self.general.send.assert_not_awaited()

    async def test_queue_worker_retries_transient_discord_failure_with_same_nonce(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        client = self.command.client
        client.is_closed.side_effect = [False, False, True]
        client.wait_until_ready = AsyncMock()
        self.member.send.side_effect = [discord.HTTPException(MagicMock(status=503), "busy"), MagicMock()]
        await wrapped.run_wrapped_queue(client)
        self.assertEqual(self.member.send.await_count, 2)
        nonces = [call.kwargs["nonce"] for call in self.member.send.await_args_list]
        self.assertTrue(nonces[0])
        self.assertEqual(nonces[0], nonces[1])
        self.assertEqual(wrapped._queued(), [])
        self.general.send.assert_not_awaited()

    async def test_failed_marker_cleanup_never_repeats_the_dm(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        with patch.object(Path, "unlink", side_effect=OSError()), self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [OWNER])
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [])
        self.member.send.assert_awaited_once()

    async def test_queued_request_dropped_if_member_left(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        self.guild.fetch_member.side_effect = discord.NotFound(MagicMock(status=404), "left")
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_queued_request_rechecks_final_eligibility(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        del self.data["members"][str(OWNER)]
        self.manifest.write_text(json.dumps(self.data))
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(wrapped._queued(), [])
        self.member.send.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_queue_never_sends_to_wrong_recipient(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        self.member.id = OTHER
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_closed_dms_stop_queue_without_posting_publicly(self):
        self._stage()
        await self._queue()
        self.ready.rename(self.release)
        self.member.send.side_effect = discord.Forbidden(MagicMock(status=403), "closed")
        await wrapped.deliver_queued(self.command.client)
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(wrapped._queued(), [])
        self.general.send.assert_not_awaited()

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
        self.command.user.send.reset_mock()
        self.command.user.send.side_effect = self._read_files
        await self._request()  # Opening DMs should allow an immediate retry.
        self.assertEqual(self.sent[".mp4"], b"own film")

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

    async def test_refuse_wrong_period(self):
        self.data["until"] = "2026-12-10"
        self.manifest.write_text(json.dumps(self.data))
        with self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.handle_wrapped_command(self.command)
        self.download.assert_not_awaited()
        self.command.user.send.assert_not_awaited()
        self.general.send.assert_not_awaited()

    async def test_timed_out_member_cannot_share(self):
        button = await self._request()
        self.member.is_timed_out.return_value = True
        await button.callback(self.click)
        self.general.send.assert_not_awaited()

    async def _retry_at_boundary(self, seconds):
        self.command.user.send.reset_mock()
        self.download.reset_mock()
        start = self.now.return_value
        for elapsed in (0, seconds - 1):
            self.now.return_value = start + elapsed
            await wrapped.handle_wrapped_command(self.command)
            self.command.user.send.assert_not_awaited()
            self.download.assert_not_awaited()
            expected = "1 second" if elapsed else ("30 minutes" if seconds == 1800 else "60 seconds")
            self.assertIn(expected, self.command.edit_original_response.await_args.kwargs["content"])
        self.now.return_value = start + seconds
        await self._request(self.command.user.id)

    async def test_video_cooldown_is_thirty_minutes(self):
        await self._request()
        await self._retry_at_boundary(1800)
        self.download.assert_awaited_once()
        self.assertEqual(self.sent[".mp4"], b"own film")

    async def test_card_only_cooldown_is_thirty_minutes(self):
        await self._request(OTHER)
        await self._retry_at_boundary(1800)
        self.download.assert_not_awaited()
        self.assertEqual(self.sent, {".png": b"other card"})

    async def test_drive_recovers_automatically_and_cooldown_starts_at_delivery(self):
        self.download.side_effect = OSError("gdrive:private")
        await self._expect_queued_video()
        self.download.side_effect = None
        self.now.return_value += 59
        await wrapped.deliver_queued(self.command.client)
        self.guild.fetch_member.assert_not_awaited()
        self.member.send.assert_not_awaited()
        self.now.return_value += 1
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"own card", ".mp4": b"own film"})
        self.assertEqual(wrapped._queued(), [])
        self.assertIsInstance(self.member.send.await_args.kwargs["view"].children[0], wrapped.ShareCard)
        await self._retry_at_boundary(1800)

    async def test_previous_dm_cannot_suppress_queued_redelivery_after_cooldown(self):
        await self._request()
        self.command.user.send.reset_mock()
        self.now.return_value += 1800
        self.download.side_effect = TimeoutError()
        await self._expect_queued_video()
        self.download.side_effect = None
        self.now.return_value += 60
        await wrapped.deliver_queued(self.command.client)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".png": b"own card", ".mp4": b"own film"})
        self.assertEqual(wrapped._queued(), [])

    def _fallback(self, uid=OWNER):
        directory = self.release.with_name("2026.fallback")
        directory.mkdir(mode=0o700)
        movie = directory / f"{uid}.mp4"
        movie.touch(mode=0o600)
        movie.write_bytes(b"small")
        index = directory / "manifest.json"
        index.touch(mode=0o600)
        data = {k: self.data[k] for k in ("year", "since", "until")}
        data["release"] = RELEASE
        data["videos"] = {str(uid): {"bytes": 5, "sha256": sha256(b"small").hexdigest()}}
        index.write_text(json.dumps(data))
        return movie, index

    async def test_valid_drive_video_never_accesses_fallback(self):
        self._fallback()
        with patch.object(wrapped, "_fallback_video") as fallback:
            await self._request()
        fallback.assert_not_called()
        self.assertEqual(self.sent, {".mp4": b"own film", ".png": b"own card"})

    async def test_drive_timeout_uses_verified_fallback_and_full_cooldown(self):
        self._fallback()
        self.download.side_effect = TimeoutError("gdrive:private")
        await self._request()
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)
        self.assertEqual(self.sent, {".mp4": b"small", ".png": b"own card"})
        self.assertEqual(wrapped._queued(), [])
        self.download.side_effect = None
        await self._retry_at_boundary(1800)
        self.assertEqual(self.sent[".mp4"], b"own film")

    async def test_queued_delivery_tries_drive_again_before_new_local_copy(self):
        self.download.side_effect = OSError("quota")
        await self._expect_queued_video()
        self._fallback()
        self.now.return_value += 60
        self.download.reset_mock()
        await wrapped.deliver_queued(self.command.client)
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)
        self.member.send.assert_awaited_once()
        self.assertEqual(self.sent, {".mp4": b"small", ".png": b"own card"})
        self.assertEqual(wrapped._queued(), [])

    async def test_corrupt_drive_content_uses_local_copy_during_rolling_release(self):
        self._stage()
        self._stream(OWNER)
        self._fallback()
        self.download.return_value = b"not mine"
        await self._request()
        self.download.assert_awaited_once_with(RELEASE, DIGEST, 8)
        self.assertEqual(self.sent, {".mp4": b"small", ".png": b"own card"})

    async def test_fallback_does_not_cross_releases_or_members(self):
        movie, index = self._fallback()
        self.download.side_effect = OSError("quota")
        raw = index.read_bytes()
        for field, bad in (("release", "b" * 64), ("until", "2026-12-10"), ("sha256", "0" * 64),
                           ("bytes", 7 * 1024**2 + 1), ("bytes", 6), ("bytes", True), ("uid", OTHER)):
            with self.subTest(field=field):
                data = json.loads(raw)
                if field == "uid":
                    data["videos"][str(bad)] = data["videos"].pop(str(OWNER))
                elif field in data:
                    data[field] = bad
                else:
                    data["videos"][str(OWNER)][field] = bad
                index.write_text(json.dumps(data))
                with self.assertRaises((KeyError, ValueError)):
                    wrapped._fallback_video(RELEASE, OWNER)
        index.write_bytes(raw)
        movie.write_bytes(b"other")
        await self._expect_queued_video()

    async def test_definite_discord_size_rejection_retries_with_smaller_video(self):
        self._fallback()
        for status, code in ((413, 0), (400, 40005)):
            with self.subTest(status=status):
                wrapped._dm_retry_at.clear()
                attempts = []

                def reject_large(*args, **kwargs):
                    self._read_files(*args, **kwargs)
                    attempts.append(self.sent)
                    if len(attempts) == 1:
                        for f in kwargs["files"]:
                            f.close()
                        raise discord.HTTPException(MagicMock(status=status), {"code": code, "message": "too large"})

                self.command.user.send.side_effect = reject_large
                await wrapped.handle_wrapped_command(self.command)
                self.assertEqual(attempts, [
                    {".mp4": b"own film", ".png": b"own card"},
                    {".mp4": b"small", ".png": b"own card"},
                ])
                self.assertEqual(wrapped._dm_retry_at[OWNER], self.now.return_value + 1800)
                self.assertEqual(wrapped._queued(), [])
                self.general.send.assert_not_awaited()

    async def test_size_rejection_before_fallback_is_ready_queues_delivery(self):
        self.command.user.send.side_effect = discord.HTTPException(MagicMock(status=413), "too large")
        await wrapped.handle_wrapped_command(self.command)
        self.assertEqual(wrapped._queued(), [OWNER])
        self.assertNotIn(OWNER, wrapped._dm_retry_at)
        self._fallback()
        self.member.send.side_effect = [discord.HTTPException(MagicMock(status=413), "too large"), MagicMock()]
        self.now.return_value += 60
        await wrapped.deliver_queued(self.command.client)
        self.assertEqual(self.member.send.await_count, 2)
        self.assertEqual(self.member.send.await_args.kwargs["files"][0].fp.read(), b"small")
        self.assertEqual(wrapped._queued(), [])

    async def test_ambiguous_discord_failure_never_sends_a_second_video(self):
        self._fallback()
        self.command.user.send.side_effect = discord.HTTPException(MagicMock(status=503), "busy")
        with patch.object(wrapped, "_fallback_video") as fallback, self.assertLogs(wrapped.log, level="ERROR"):
            await wrapped.handle_wrapped_command(self.command)
        fallback.assert_not_called()
        self.command.user.send.assert_awaited_once()
        self.assertNotIn(OWNER, wrapped._dm_retry_at)

    async def test_fallback_requires_private_regular_files_and_directories(self):
        movie, index = self._fallback()
        for path in (movie, index, movie.parent):
            with self.subTest(path=path.name):
                mode = path.stat().st_mode & 0o777
                path.chmod(mode | 0o044)
                with self.assertRaises(ValueError):
                    wrapped._fallback_video(RELEASE, OWNER)
                path.chmod(mode)
                target = path.rename(path.with_name("elsewhere"))
                path.symlink_to(target)
                with self.assertRaises(OSError):
                    wrapped._fallback_video(RELEASE, OWNER)
                path.unlink()
                target.rename(path)

    async def test_missing_fallback_for_one_member_does_not_block_anyone_else(self):
        video_member = OWNER + 2
        self.data["members"][str(video_member)] = True
        self.data["drive"]["videos"][str(video_member)] = {"sha256": DIGEST, "bytes": 8}
        self.manifest.write_text(json.dumps(self.data))
        (self.release / f"{video_member}.png").write_bytes(b"another card")
        self.download.side_effect = OSError("quota")
        self._fallback(video_member)
        await self._expect_queued_video()
        await self._request(video_member)
        self.assertEqual(self.sent, {".png": b"another card", ".mp4": b"small"})
        self.assertEqual(wrapped._queued(), [OWNER])
        self.command.user.send.reset_mock()
        await self._request(OTHER)
        self.assertEqual(self.sent, {".png": b"other card"})
        self.assertEqual(self.download.await_count, 2)
