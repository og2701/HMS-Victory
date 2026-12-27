"""Voice note transcription: offering the button, and paying for a note exactly once.

The network calls are faked throughout. What is tested: that the
button only appears on real voice notes from real people, that two presses cannot both
pay, and that a failure hands the claim back rather than leaving the note marked done.
"""
import asyncio
import os
import sys
import types
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord

from lib.core.constants import TRANSLATION_BLACKLIST_CHANNELS
from lib.features import voice_notes as V

VN_ID, CH_ID = 555, 777


class Att:
    def __init__(self, duration=4.2, content_type="audio/ogg", data=b"OggS...",
                 name="voice-message.ogg", size=16_410):
        self.duration, self.content_type, self.filename = duration, content_type, name
        self.size = size
        self._data = data

    async def read(self):
        return self._data


class Msg:
    def __init__(self, voice=True, bot=False, channel_id=CH_ID, attachments=None):
        self.id = VN_ID
        self.flags = types.SimpleNamespace(voice=voice)
        self.author = types.SimpleNamespace(bot=bot, mention="<@1>")
        self.channel = types.SimpleNamespace(id=channel_id)
        self.guild = object()
        self.attachments = [Att()] if attachments is None else attachments
        self.replies = []

    async def reply(self, **kw):
        self.replies.append(kw)


class Resp:
    def __init__(self, log):
        self.log = log

    async def send_message(self, content=None, **kw):
        self.log.append(("ephemeral", content))

    async def defer(self, **kw):
        self.log.append(("deferred", None))


class Inter:
    def __init__(self, note):
        self.log = []
        self.response = Resp(self.log)
        self.followup = types.SimpleNamespace(send=self._fu)
        self.user = types.SimpleNamespace(display_name="Mod")
        self.message = types.SimpleNamespace(edits=[], edit=self._edit)
        self.client = types.SimpleNamespace(
            get_channel=lambda _cid: types.SimpleNamespace(fetch_message=self._fetch),
            fetch_channel=None)
        self._note = note

    async def _fu(self, content=None, **kw):
        self.log.append(("followup", content))

    async def _edit(self, **kw):
        self.message.edits.append(kw)

    async def _fetch(self, _mid):
        return self._note


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _clear():
    V._release_translation(VN_ID, V.DEDUP_TARGET)


# --- offering the button ----------------------------------------------------------------
def test_a_voice_note_gets_the_button():
    m = Msg()
    assert _run(V.offer_transcription(None, m)) is True
    assert m.replies and m.replies[0]["mention_author"] is False
    view = m.replies[0]["view"]
    buttons = [c for row in view.children for c in getattr(row, "children", [])]
    assert len(buttons) == 1 and buttons[0].item.custom_id == f"vn:{CH_ID}:{VN_ID}"


def test_an_ordinary_message_gets_nothing():
    photo = Att(duration=None, content_type="image/png", name="cat.png", size=300_000)
    assert _run(V.offer_transcription(None, Msg(voice=False, attachments=[photo]))) is False
    assert _run(V.offer_transcription(None, Msg(voice=True, attachments=[]))) is False


def test_a_downloaded_and_resent_note_gets_the_button_too():
    """What actually happened: "voice-message (1).ogg", 16KB, no voice flag. Discord does
    not mark a re-uploaded note as a voice message, but it is one."""
    reup = Att(duration=None, content_type="audio/ogg", name="voice-message (1).ogg", size=16_410)
    m = Msg(voice=False, attachments=[reup])
    assert _run(V.offer_transcription(None, m)) is True, "a re-sent note got no button"


def test_a_shared_song_does_not_get_the_button():
    """The size cap is the only thing between this and transcribing everybody's music."""
    track = Att(duration=None, content_type="audio/mpeg", name="banger.mp3", size=6_000_000)
    assert _run(V.offer_transcription(None, Msg(voice=False, attachments=[track]))) is False


def test_a_native_note_is_not_subject_to_the_size_cap():
    """A flagged voice message carries a duration; Discord already bounded it."""
    long = Att(duration=300.0, content_type="audio/ogg", size=5_000_000)
    assert _run(V.offer_transcription(None, Msg(voice=True, attachments=[long]))) is True


def test_the_bots_own_mirror_copies_get_nothing():
    """The log thread is full of the bot's re-uploads of every note. A button on each of
    those would be a second button for the same audio."""
    assert _run(V.offer_transcription(None, Msg(bot=True))) is False


def test_blacklisted_channels_get_nothing():
    assert _run(V.offer_transcription(None, Msg(channel_id=TRANSLATION_BLACKLIST_CHANNELS[0]))) is False


def test_the_switch_turns_it_off():
    import config
    old = getattr(config, "VOICE_NOTE_TRANSCRIBE_ENABLED", True)
    config.VOICE_NOTE_TRANSCRIBE_ENABLED = False
    try:
        assert _run(V.offer_transcription(None, Msg())) is False
    finally:
        config.VOICE_NOTE_TRANSCRIBE_ENABLED = old


def test_the_button_survives_a_restart():
    """Rebuilt from the custom_id alone - there is no state anywhere else."""
    b = V.TranscribeButton(CH_ID, VN_ID)
    m = V.TranscribeButton.__discord_ui_compiled_template__.match(b.item.custom_id)
    assert m and (int(m["cid"]), int(m["mid"])) == (CH_ID, VN_ID)


# --- pressing it -------------------------------------------------------------------------
def _press(note, transcriber, summary=None):
    real, real_sum = V.transcribe, V.summarise
    V.transcribe = transcriber

    async def fake_summary(_text):
        return summary
    V.summarise = fake_summary
    try:
        i = Inter(note)
        _run(V.TranscribeButton(CH_ID, VN_ID).callback(i))
        return i
    finally:
        V.transcribe, V.summarise = real, real_sum


def _texts(view):
    return [c.content for box in view.children for c in getattr(box, "children", [])
            if isinstance(c, discord.ui.TextDisplay)]


def _buttons(view):
    return [b for box in view.children for row in getattr(box, "children", [])
            for b in getattr(row, "children", [])]


def test_pressing_puts_the_words_on_the_reply():
    _clear()
    try:
        async def fake(data, name):
            assert data == b"OggS..." and name == "voice-message.ogg"
            return "  hello from the pub  "
        i = _press(Msg(), fake)
        assert i.message.edits, "the reply was never updated"
        view = i.message.edits[0]["view"]
        texts = [c.content for box in view.children for c in getattr(box, "children", [])
                 if isinstance(c, discord.ui.TextDisplay)]
        assert any("hello from the pub" in t for t in texts), texts
        assert any("requested by Mod" in t for t in texts), texts
    finally:
        _clear()


def test_a_note_is_only_paid_for_once():
    _clear()
    try:
        calls = []

        async def fake(data, name):
            calls.append(1)
            return "once"
        _press(Msg(), fake)
        second = _press(Msg(), fake)
        assert len(calls) == 1, "the second press transcribed it again"
        assert second.log and second.log[0][0] == "ephemeral", second.log
        assert "already" in second.log[0][1]
    finally:
        _clear()


def test_a_failure_hands_the_claim_back():
    """Otherwise the note is marked done and nobody can ever retry it."""
    _clear()
    try:
        async def broken(data, name):
            raise RuntimeError("api down")
        i = _press(Msg(), broken)
        assert not V._already_translated(VN_ID, V.DEDUP_TARGET), "the failed claim stuck"
        assert any(k == "followup" and "another go" in (c or "") for k, c in i.log), i.log

        async def fine(data, name):
            return "second time lucky"
        i2 = _press(Msg(), fine)
        assert i2.message.edits, "a retry after a failure did nothing"
    finally:
        _clear()


def test_a_long_transcript_is_cut_rather_than_rejected():
    view = V._result_view("<@1>", "x" * (V.MAX_CHARS + 500), "Mod", 90.0)
    texts = [c.content for box in view.children for c in getattr(box, "children", [])
             if isinstance(c, discord.ui.TextDisplay)]
    assert all(len(t) <= 4000 for t in texts)
    assert any(t.endswith("…") for t in texts)
    assert any("90s" in t for t in texts)


# --- summary and the toggle -------------------------------------------------------------
def test_a_long_note_opens_on_its_summary_with_a_toggle():
    _clear()
    try:
        async def fake(data, name):
            return "a very long rant about tiktok audios " * 20
        i = _press(Msg(), fake, summary="They reckon TikTok is ruining music.")
        view = i.message.edits[0]["view"]
        texts = _texts(view)
        assert any("TL;DR" in t and "ruining music" in t for t in texts), texts
        assert not any("long rant" in t for t in texts), "the full words showed by default"
        [btn] = _buttons(view)
        assert btn.item.custom_id == f"vnt:{VN_ID}:full"
    finally:
        _clear()
        V.DatabaseManager.execute("DELETE FROM voice_note_transcripts WHERE message_id = ?",
                                  (str(VN_ID),))


def test_a_short_note_has_no_summary_and_no_toggle():
    _clear()
    try:
        async def fake(data, name):
            return "on my way"
        view = _press(Msg(), fake, summary=None).message.edits[0]["view"]
        assert any("on my way" in t for t in _texts(view))
        assert _buttons(view) == []
    finally:
        _clear()


def test_the_toggle_flips_between_summary_and_full():
    V._save(VN_ID, "<@1>", "every single word", "the gist", "Mod", 42.0)
    try:
        edits = []

        async def edit_message(**kw):
            edits.append(kw)
        i = types.SimpleNamespace(response=types.SimpleNamespace(edit_message=edit_message))
        _run(V.ToggleButton(VN_ID, True).callback(i))
        full = edits[-1]["view"]
        assert any("every single word" in t for t in _texts(full))
        assert _buttons(full)[0].item.custom_id == f"vnt:{VN_ID}:tldr"
        _run(V.ToggleButton(VN_ID, False).callback(i))
        back = edits[-1]["view"]
        assert any("the gist" in t for t in _texts(back))
        assert _buttons(back)[0].item.custom_id == f"vnt:{VN_ID}:full"
    finally:
        V.DatabaseManager.execute("DELETE FROM voice_note_transcripts WHERE message_id = ?",
                                  (str(VN_ID),))


def test_the_toggle_survives_a_restart():
    b = V.ToggleButton(VN_ID, False)
    m = V.ToggleButton.__discord_ui_compiled_template__.match(b.item.custom_id)
    assert m and int(m["mid"]) == VN_ID and m["to"] == "tldr"


# --- the Gemini calls --------------------------------------------------------------------
def _with_gemini(heard, second=("", None)):
    """Swap both Gemini calls for canned (text, error) answers and record what was sent."""
    calls = []

    async def fake_transcribe(data, mime_type, model, vocabulary=()):
        calls.append(("transcribe", mime_type))
        return heard

    async def fake_generate(session, prompt, parts, **kw):
        calls.append(("generate", parts))
        return second
    return calls, patch.multiple(V, gemini_transcribe=fake_transcribe, gemini_generate=fake_generate)


def test_a_heard_note_is_not_listened_to_twice():
    calls, gemini = _with_gemini(("hello Oggers", None))
    with gemini:
        assert _run(V.transcribe(b"x", "voice-message.ogg")) == "hello Oggers"
        assert _run(V.transcribe(b"x", "clip.MP3")) == "hello Oggers"
    assert calls == [("transcribe", "audio/ogg"), ("transcribe", "audio/mpeg")]


def test_a_note_heard_as_empty_gets_a_second_listen():
    calls, gemini = _with_gemini(("", None), ("Then he waddled away", None))
    with gemini:
        assert _run(V.transcribe(b"x", "voice-message.ogg")) == "Then he waddled away"
    assert [c[0] for c in calls] == ["transcribe", "generate"]


def test_silence_is_empty_not_the_word_none():
    _, gemini = _with_gemini(("", None), ("NONE.", None))
    with gemini:
        assert _run(V.transcribe(b"x", "voice-message.ogg")) == ""


def test_a_gemini_error_raises_so_the_claim_is_released():
    for heard, second in (((None, "HTTP 500"), ("", None)), (("", None), (None, "HTTP 500"))):
        _, gemini = _with_gemini(heard, second)
        with gemini:
            try:
                _run(V.transcribe(b"x", "voice-message.ogg"))
            except RuntimeError:
                continue
            raise AssertionError("the error was swallowed")


def test_a_failed_summary_still_leaves_the_transcript():
    _, gemini = _with_gemini(("", None), (None, "HTTP 500"))
    with gemini:
        assert _run(V.summarise("word " * 200)) is None


def _run_all():
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    passed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL  {name}: {e}")
        except Exception as e:
            import traceback
            print(f"ERROR {name}: {e!r}")
            traceback.print_exc()
    print(f"\n{passed}/{len(tests)} passed")
    return passed == len(tests)


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)


# --- deleting the note removes Vic's reply -----------------------------------------------
import tempfile


def _fresh_db():
    import database
    if database.DatabaseManager._connection is not None:
        database.DatabaseManager._connection.close()
        database.DatabaseManager._connection = None
    database.DB_FILE = os.path.join(tempfile.mkdtemp(), "t.db")
    database.init_db()


class _Partial:
    def __init__(self, log, mid, exc=None):
        self.log, self.mid, self.exc = log, mid, exc

    async def delete(self):
        if self.exc:
            raise self.exc
        self.log.append(self.mid)


def _client(log, exc=None):
    chan = types.SimpleNamespace(get_partial_message=lambda mid: _Partial(log, mid, exc))
    return types.SimpleNamespace(get_channel=lambda _c: chan)


def test_offer_remembers_the_reply_and_delete_removes_only_it():
    _fresh_db()
    m = Msg()

    async def reply(**kw):
        return types.SimpleNamespace(id=999)
    m.reply = reply
    assert _run(V.offer_transcription(None, m)) is True
    log = []
    assert _run(V.handle_notes_deleted(_client(log), [VN_ID])) == 1
    assert log == [999]                       # Vic's reply, never the note itself
    assert _run(V.handle_notes_deleted(_client(log), [VN_ID])) == 0   # mapping is gone
    assert log == [999]


def test_deleting_an_unrelated_message_touches_nothing():
    _fresh_db()
    V._remember_reply(1, 2, CH_ID)
    log = []
    assert _run(V.handle_notes_deleted(_client(log), [12345])) == 0
    assert log == []


def test_delete_also_drops_the_stored_transcript_and_survives_a_missing_reply():
    _fresh_db()
    V._remember_reply(VN_ID, 999, CH_ID)
    V._save(VN_ID, "<@1>", "words", "gist", "Mod", 3.0)
    assert _run(V.handle_notes_deleted(_client([], discord.NotFound(
        types.SimpleNamespace(status=404, reason="x"), "gone")), [VN_ID])) == 0
    assert V._load(VN_ID) is None
    assert V.pop_replies([VN_ID]) == []


def test_bulk_delete_handles_many_notes():
    _fresh_db()
    V._remember_reply(10, 110, CH_ID)
    V._remember_reply(11, 111, CH_ID)
    log = []
    assert _run(V.handle_notes_deleted(_client(log), [10, 11, 12])) == 2
    assert sorted(log) == [110, 111]
