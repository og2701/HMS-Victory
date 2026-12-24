"""The Active Members ping role: who counts, and what the sweep changes."""

import asyncio
import os
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

import config
from config import ROLES
from lib.chronicle.db import ChronicleDB
from lib.features import active_role

NOW = 1_790_000_000
DAY = 86400


class FakeMember:
    def __init__(self, uid, bot=False):
        self.id, self.bot, self.roles = uid, bot, []

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)


class FakeGuild:
    def __init__(self):
        self.people = {}
        guild = self

        class Role:
            id = ROLES.ACTIVE

            @property
            def members(self):
                return [m for m in guild.people.values() if self in m.roles]

        self.role = Role()

    @property
    def members(self):
        return list(self.people.values())

    def add(self, uid, holds=False, **kw):
        member = self.people[uid] = FakeMember(uid, **kw)
        if holds:
            member.roles.append(self.role)
        return member

    def get_member(self, uid):
        return self.people.get(uid)

    def get_role(self, role_id):
        return self.role if role_id == ROLES.ACTIVE else None


@unittest.mock.patch.multiple(config, ACTIVE_ROLE_ENABLED=True, ACTIVE_ROLE_WINDOW_DAYS=90,
                              ACTIVE_ROLE_MIN_DAYS=3)
class ActiveRoleTest(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "chronicle.db")
        ChronicleDB.set_path(self.path)
        ChronicleDB.get_connection()
        patcher = unittest.mock.patch.object(active_role, "CHRONICLE_DB_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(ChronicleDB.close)
        self._id = 0
        self.guild = FakeGuild()
        self.client = SimpleNamespace(get_guild=lambda gid: self.guild)

    def post(self, uid, *days_ago, each=1):
        for d in days_ago:
            for _ in range(each):
                self._id += 1
                ChronicleDB.execute(
                    "INSERT INTO messages (message_id, channel_id, user_id, ts) VALUES (?, 1, ?, ?)",
                    (self._id, uid, NOW - d * DAY))

    def voice(self, uid, *days_ago, action="join"):
        for d in days_ago:
            ChronicleDB.execute("INSERT INTO voice_events (user_id, action, ts) VALUES (?, ?, ?)",
                                (uid, action, NOW - d * DAY))

    def sweep(self):
        with unittest.mock.patch.object(active_role.time, "time", return_value=NOW):
            asyncio.run(active_role.sweep(self.client))

    def holds(self, member):
        return self.guild.role in member.roles

    def test_counts_days_not_messages_and_only_inside_the_window(self):
        self.post(1, 1, 30, 80)
        self.post(2, 1, 2, each=50)          # two busy days
        self.post(3, 1, 2, 95)               # the third is too long ago
        self.voice(4, 1, 2, 3)
        self.post(5, 1, 2)
        self.voice(5, 2, 3)                  # voice adds one new day to two of chat
        self.voice(6, 1, 2, 3, action="mute")
        self.assertEqual(active_role.active_ids(range(1, 8), NOW), {1, 4, 5})

    def test_days_are_uk_days(self):
        # 23:30 and 00:30 UTC in June are the same UK day (00:30 and 01:30 BST).
        base = 1_781_998_200                 # 2026-06-20 23:30 UTC
        for i, ts in enumerate((base, base + 3600, base + DAY)):
            ChronicleDB.execute(
                "INSERT INTO messages (message_id, channel_id, user_id, ts) VALUES (?, 1, 1, ?)",
                (i + 1, ts))
        self.assertEqual(active_role.active_ids([1], base + 2 * DAY), set())

    def test_sweep_adds_the_active_and_drops_the_lapsed(self):
        new, keeps = self.guild.add(1), self.guild.add(2, holds=True)
        lapsed, bot = self.guild.add(3, holds=True), self.guild.add(4, bot=True)
        for uid in (1, 2, 4, 5):             # 5 has left the server
            self.post(uid, 1, 2, 3)
        self.sweep()
        self.assertEqual([self.holds(m) for m in (new, keeps, lapsed, bot)],
                         [True, True, False, False])
        self.assertEqual(len(keeps.roles), 1)

    def test_empty_history_never_strips_the_role(self):
        member = self.guild.add(1, holds=True)
        self.sweep()
        self.assertTrue(self.holds(member))

    def test_switched_off_does_nothing(self):
        member = self.guild.add(1)
        self.post(1, 1, 2, 3)
        with unittest.mock.patch.object(config, "ACTIVE_ROLE_ENABLED", False):
            self.sweep()
        self.assertFalse(self.holds(member))


if __name__ == "__main__":
    unittest.main()
