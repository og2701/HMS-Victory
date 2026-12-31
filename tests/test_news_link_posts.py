import asyncio
from types import SimpleNamespace as NS

import pytest

import config
from lib.features import news_link_posts as L
from lib.features import newsfeed as N

LINK = "https://www.bbc.co.uk/news/articles/abc123"
LONG = "https://www.middleeasteye.net/news/blair-aggressively-lobbying-burnham-drop-uk-opposition-lana-nusseibeh"


def test_title_link_only_when_the_title_is_nothing_but_a_link():
    assert L.title_link(LINK) == LINK and L.title_link(f" <{LINK}> ") == LINK
    assert L.title_link("www.bbc.co.uk/news/x") == "https://www.bbc.co.uk/news/x"
    assert L.title_link("bbc.co.uk/news/x") == "https://bbc.co.uk/news/x"
    for title in ("Testing", f"Look at this {LINK}", "Projected seats poll", "Man City 2.0/3 fit", "U.S. shutdown", "", None):
        assert L.title_link(title) is None


def test_full_link_prefers_the_whole_one_and_refuses_a_cut_one():
    assert L.full_link(LINK, "") == LINK
    assert L.full_link(LONG[:100], f"mad {LONG}") == LONG
    assert L.full_link(LONG[:100], "mad") is None
    assert L.full_link(LINK, "https://example.com/other") == LINK


def test_body_keeps_their_words_and_drops_the_repeated_link():
    words = L.own_words(f"{LINK}\nnot again\n\nsee https://example.com/a", LINK)
    assert L.post_body(LINK, words, 7) == f"{LINK}\n\n> not again\n> \n> see https://example.com/a\n\nSubmitted by <@7>"
    assert L.post_body(LINK, L.own_words(LINK, LINK), 7) == f"{LINK}\n\nSubmitted by <@7>"


def test_page_headline():
    og = '<meta content="Bank&#x27;s closed: now it\'s a bakery - BBC News" property="og:title"><meta property="og:site_name" content="BBC News">'
    assert L.page_headline(og) == "Bank's closed: now it's a bakery"
    assert L.page_headline("<title>\n Bank becomes a bakery </title>") == "Bank becomes a bakery"
    for bad in ("<title>Just a moment...</title>", "<title>404 Not Found page</title>", "<title>BBC</title>", ""):
        assert L.page_headline(bad) is None
    assert L.page_headline("<title>Error in vote count costs council its majority, inquiry into election finds</title>")


def test_only_public_web_addresses_are_fetched():
    assert L.fetchable(LINK)
    for bad in ("http://169.254.169.254/latest", "http://localhost/x", "http://[::1]/x", "ftp://a.com/x",
                "https://a.com:8080/x", "https://u:p@a.com/x", "http://2130706433/x", "http://127.0.0.1/x"):
        assert not L.fetchable(bad)
    assert L._public_ip("151.101.0.81")
    for bad in ("127.0.0.1", "10.0.0.4", "169.254.169.254", "::1", "::ffff:10.0.0.4", "fd00::1"):
        assert not L._public_ip(bad)


class Forum:
    def __init__(self, fail=False):
        self.made, self.fail = [], fail

    async def create_thread(self, **kw):
        self.made.append(kw)
        copy = NS(id=99, deleted=False)

        async def delete(reason=None):
            copy.deleted = True
        copy.delete = delete
        self.copy = copy
        return NS(thread=copy)


def swap(monkeypatch, title=LINK, content="", owner=2, replies=0, headline="Bank becomes a bakery", delete_fails=False,
         parent_id=None):
    logs, gone, forum = [], [], Forum()

    async def nolog(client, text):
        logs.append(text)

    async def fake_headline(client, link, embeds):
        return headline

    async def fetch(_):
        return NS(content=content, embeds=[], attachments=[])

    async def no_page(link):
        return "", ""
    monkeypatch.setattr(L, "fetch_page", no_page)
    monkeypatch.setattr(N, "load_state", lambda: {"stories": {}})

    async def delete(reason=None):
        if delete_fails:
            raise RuntimeError("no")
        gone.append(reason)

    async def history(limit):
        for i in [5] + list(range(6, 6 + replies)):
            yield NS(id=i)
    monkeypatch.setattr(N, "MEMBER_POST_WAIT_SECONDS", 0)
    monkeypatch.setattr(N, "_log", nolog)
    monkeypatch.setattr(L, "headline_for", fake_headline)
    thread = NS(id=5, name=title, parent_id=parent_id or config.NEWSFEED_FORUM_ID, owner_id=owner, owner=NS(bot=False),
                parent=forum, applied_tags=["World"], fetch_message=fetch, delete=delete, history=history)
    out = asyncio.run(L.replace_link_post(NS(user=NS(id=1)), thread))
    return out, forum, gone, logs


def test_a_link_title_is_swapped_and_pings_only_the_member(monkeypatch):
    out, forum, gone, _ = swap(monkeypatch, content="wow @everyone <@3>")
    made, = forum.made
    assert out == (forum.copy, 2) and len(gone) == 1
    assert made["name"] == "Bank becomes a bakery" and made["applied_tags"] == ["World"]
    assert made["content"].endswith("Submitted by <@2>")
    pings = made["allowed_mentions"]
    assert pings.everyone is False and pings.roles is False and [u.id for u in pings.users] == [2]


@pytest.mark.parametrize("kw", [{"title": "Testing", "content": LINK}, {"owner": 1}, {"replies": 1}, {"headline": None},
                                {"title": LONG[:100]}, {"parent_id": 3}, {"content": "x" * 1990}])
def test_left_alone(monkeypatch, kw):
    out, forum, gone, _ = swap(monkeypatch, **kw)
    assert out == (None, None) and forum.made == [] and gone == []


def test_copy_is_removed_when_the_original_cannot_be(monkeypatch):
    out, forum, gone, _ = swap(monkeypatch, delete_fails=True)
    assert out == (None, None) and gone == [] and forum.copy.deleted


def test_headline_falls_back_from_feed_to_page_to_preview(monkeypatch):
    tried, sent = [], []

    async def page(link):
        tried.append("page")
        raise OSError("blocked")

    class Channel:
        async def send(self, text, **kw):
            async def delete():
                sent.append("deleted")
            sent.append(text)
            return NS(id=1, delete=delete)

        async def fetch_message(self, _):
            return NS(embeds=[NS(title="Bank becomes a bakery", provider=None)])
    monkeypatch.setattr(N, "MEMBER_POST_WAIT_SECONDS", 0)
    monkeypatch.setattr(L, "fetch_headline", page)
    client = NS(get_channel=lambda _: Channel())
    monkeypatch.setattr(N, "load_state", lambda: {"stories": {N.normalise_url(LINK): {"title": "Bank shuts its last branch"}}})
    assert asyncio.run(L.headline_for(client, LINK + "?at_medium=RSS", [])) == "Bank shuts its last branch"
    assert tried == [] and sent == []
    monkeypatch.setattr(N, "load_state", lambda: {"stories": {}})
    assert asyncio.run(L.headline_for(client, LINK, [])) == "Bank becomes a bakery"
    assert tried == ["page"] and sent == [LINK, "deleted"]


def complete(monkeypatch, cut, pages, stories=()):
    async def page(link):
        return link, pages.get(link, "")
    monkeypatch.setattr(L, "fetch_page", page)
    monkeypatch.setattr(N, "load_state", lambda: {"stories": {u: {} for u in stories}})
    return asyncio.run(L.complete_link(cut))


def test_a_cut_link_is_completed_from_the_site_itself(monkeypatch):
    cut, path = LONG[:100], LONG.split(".net")[1]
    section, front = "https://www.middleeasteye.net/news/", "https://www.middleeasteye.net/"
    listed = f'<a href="{path}?utm=1">x</a><a href="{path}#comments">y</a>'
    assert complete(monkeypatch, cut, {section: listed}) == LONG
    assert complete(monkeypatch, cut, {front: '{"url":"' + LONG.replace("/", "\\/") + '"}'}) == LONG
    assert complete(monkeypatch, cut, {}, stories=[LONG]) == LONG
    assert complete(monkeypatch, cut, {section: listed + f'<a href="{path}-2">'}) is None  # two articles fit
    assert complete(monkeypatch, cut, {}) is None


def test_cut_tracking_is_dropped_but_a_page_id_is_not(monkeypatch):
    assert complete(monkeypatch, LINK + "?utm_source=twitter&utm_med", {}) == LINK
    assert complete(monkeypatch, "https://example.com/news/section/article.php?id=12", {}) is None
