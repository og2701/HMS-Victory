"""Voice note length backfill: the page walk that fills messages.voice_secs."""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import chronicle_voice_lengths_backfill as backfill  # noqa: E402


def _raw(mid, secs=None):
    att = [{"filename": "voice-message.ogg", "duration_secs": secs}] if secs else []
    return {"id": str(mid), "attachments": att}


class FakeChannel:
    """Messages 1..n; fetch(after) returns up to `page` messages after that id."""

    def __init__(self, messages, page=3):
        self.messages = sorted(messages, key=lambda m: int(m["id"]))
        self.page = page
        self.calls = 0

    async def fetch(self, after):
        self.calls += 1
        after_msgs = [m for m in self.messages if int(m["id"]) > after][:self.page]
        return list(reversed(after_msgs))      # Discord returns newest first


class TestLengthsFromPages(unittest.TestCase):
    def walk(self, ids, channel):
        return asyncio.run(backfill.lengths_from_pages(ids, channel.fetch))

    def test_one_page_covers_several_notes(self):
        ch = FakeChannel([_raw(1, 4.0), _raw(2), _raw(3, 9.5), _raw(4), _raw(5, 1.25)], page=5)
        found, lost = self.walk([1, 3, 5], ch)
        self.assertEqual(found, {1: 4.0, 3: 9.5, 5: 1.25})
        self.assertEqual(lost, [])
        self.assertEqual(ch.calls, 1)

    def test_deleted_note_is_reported_and_walk_moves_on(self):
        ch = FakeChannel([_raw(1, 4.0), _raw(3), _raw(4), _raw(9, 2.0)], page=2)
        found, lost = self.walk([2, 9], ch)
        self.assertEqual(found, {9: 2.0})
        self.assertEqual(lost, [2])

    def test_empty_page_ends_the_walk(self):
        ch = FakeChannel([_raw(1, 4.0)])
        found, lost = self.walk([1, 7, 8], ch)
        self.assertEqual(found, {1: 4.0})
        self.assertEqual(lost, [7, 8])

    def test_duration_sums_and_rounds(self):
        raw = {"id": "1", "attachments": [{"duration_secs": 1.111}, {"duration_secs": 2.222}]}
        self.assertEqual(backfill.duration_of(raw), 3.33)
        self.assertIsNone(backfill.duration_of({"id": "1", "attachments": []}))


if __name__ == "__main__":
    unittest.main()
