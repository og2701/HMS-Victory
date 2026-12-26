import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import tests.test_live_chat_responder  # noqa: F401  (installs the discord stubs when discord isn't installed)
from config import USERS
from lib.features import t2_app
from lib.features.chat_responder import handle_chat_message, live_chat_manager

VIC = 999999999


def _message(content, author_id=USERS.OGGERS, ref_id=None, tag=True):
    message = MagicMock()
    message.author.bot = False
    message.author.id = author_id
    message.author.display_name = "Asker"
    message.jump_url = "https://discord.com/channels/1/2/3"
    message.reference = MagicMock(message_id=ref_id) if ref_id else None
    message.mentions = []
    message.content = (f"<@{VIC}> " if tag else "") + content
    hook = MagicMock(token="x")
    hook.name = t2_app.WEBHOOK_NAME
    hook.send = AsyncMock(return_value=MagicMock(id=4242))
    message.channel.webhooks = AsyncMock(return_value=[hook])
    return message, hook


def _client():
    client = MagicMock()
    client.user.id = VIC
    return client


class AskedForTest(unittest.TestCase):
    def test_by_name(self):
        for content, tag in (("answer with both T2 and T3", True), ("t2 what's the time", False), ("vic t2, hello", False)):
            self.assertTrue(t2_app.asked_for(_client(), _message(content, tag=tag)[0]), content)

    def test_chatter_and_plain_tags_are_left_alone(self):
        for content, tag in (("so T2 means it's less active", False), ("draw everyone", True)):
            self.assertFalse(t2_app.asked_for(_client(), _message(content, tag=tag)[0]), content)

    def test_reply_to_a_t2_answer(self):
        with patch.object(t2_app, "_posted", [77]):
            self.assertTrue(t2_app.asked_for(_client(), _message("go on", ref_id=77, tag=False)[0]))
            self.assertFalse(t2_app.asked_for(_client(), _message("go on", ref_id=78, tag=False)[0]))


class PostingTest(unittest.IsolatedAsyncioTestCase):
    async def test_reply_goes_through_the_webhook(self):
        message, hook = _message("t2 hi")
        await t2_app.T2Message(message).reply("Hello", mention_author=True)
        message.reply.assert_not_called()
        sent = hook.send.call_args.kwargs
        self.assertEqual(sent["username"], "Vic T2")
        self.assertTrue(sent["content"].endswith("Hello"))
        self.assertIn(4242, t2_app._posted)


@patch("lib.features.chat_responder.has_direct_access", new=lambda uid: uid == USERS.OGGERS)
@patch("lib.features.chat_responder.handle_one_off_owner_mention", new_callable=AsyncMock, return_value=True)
class RoutingTest(unittest.IsolatedAsyncioTestCase):
    async def _handle(self, message, **flags):
        live_chat_manager.active = False
        watch = {"request_id": "1", "expires_at": 9999999999, **flags}
        with patch("lib.features.watcher_channels.channel_watch", return_value=watch), \
                patch.object(live_chat_manager, "owner_mentions_paused", False):
            return await handle_chat_message(_client(), message)

    async def test_t2_answers_when_the_watch_allows_it(self, one_off):
        self.assertTrue(await self._handle(_message("t2 hi")[0], t2_app=True))
        self.assertIsInstance(one_off.call_args.args[1], t2_app.T2Message)

    async def test_not_on_other_watches_or_for_other_people(self, one_off):
        self.assertFalse(await self._handle(_message("t2 hi")[0]))
        self.assertFalse(await self._handle(_message("t2 hi", author_id=111)[0], t2_app=True))
        self.assertFalse(await self._handle(_message("hi")[0], t2_app=True))
        one_off.assert_not_called()
