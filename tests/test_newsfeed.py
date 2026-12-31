"""News forum auto-poster: the pure parts (parsing, tracking, clustering, scoring, caps, matching, the decision, the
neutrality filter) and whole polls against a fake forum, without Discord, the network or a real AI call."""
import asyncio
import json
import gzip
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.features import newsfeed as N

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "newsfeed")
FEEDS = {
    "bbc_top": ("u", "bbc", "top"),
    "bbc_world": ("u", "bbc", "section"),
    "sky_home": ("u", "sky", "top"),
    "sky_politics": ("u", "sky", "section"),
    "guardian_politics": ("u", "guardian", "section"),
    "independent_top": ("u", "independent", "section"),
}
NOW = 1_794_100_000.0  # Sat 7 Nov 2026, about 19:06 UTC
POLL = 600
KRAKOW = "https://www.bbc.co.uk/news/articles/cmd7q15drwgeo"
BARNIER = "https://www.bbc.co.uk/news/articles/c9kgjj206nzpo"
LIVE = "https://www.bbc.co.uk/news/live/c4g8xk2p1zzt"
SKY_KRAKOW = "https://news.sky.com/story/six-killed-in-krakow-mass-shooting-13609300"
GUARDIAN_BARNIER = "https://www.theguardian.com/politics/2026/nov/07/barnier-uk-cherry-pick-eu-single-market"
INDY_KRAKOW = "https://www.independent.co.uk/news/world/europe/krakow-shooting-poland-gunman-b3081001.html"
SKY_WATER = "https://news.sky.com/story/water-bills-to-rise-9-in-april-as-ofwat-confirms-increase-13609310"
INDY_WATER = "https://www.independent.co.uk/news/uk/home-news/water-bills-rise-april-ofwat-b3081002.html"


def fixture(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return N.parse_feed(f.read())


def all_results():
    return {"bbc_top": fixture("bbc_top.xml"), "sky_home": fixture("sky_home.xml"),
            "sky_politics": fixture("sky_politics.xml"), "guardian_politics": fixture("guardian.xml"),
            "independent_top": fixture("independent.xml")}


def tracked(polls=1, start=NOW):
    """A state after `polls` polls of the fixtures, ten minutes apart, with the articles grouped into stories."""
    state = N.empty_state()
    results = all_results()
    for i in range(polls):
        N.observe(state, results, FEEDS, start + i * POLL)
    N.assign_clusters(state)
    return state


def story_of(state, url):
    return state["stories"][url]["cluster"]


def outlets_of(state, url):
    return sorted(N.cluster_outlets(state, story_of(state, url)))


# ------------------------------------------------------------ parsing

def test_bbc_feed_parses_with_cdata_and_clean_urls():
    items = fixture("bbc_top.xml")
    assert [i["url"] for i in items[:3]] == [KRAKOW, BARNIER, LIVE]
    first = items[0]
    assert first["title"] == "What we know about Krakow mass shooting so far"
    assert first["summary"].startswith("At least six people were killed")
    assert "at_medium" in first["link"]                      # the link posted is the real one
    assert first["guid"] == KRAKOW                           # the #1 on BBC guids is dropped
    assert first["published"] == N.parse_date("Sat, 07 Nov 2026 18:22:11 GMT")


def test_items_without_a_link_are_dropped():
    assert all(i["title"] != "Broken item with no link" for i in fixture("bbc_top.xml"))


def test_guardian_html_descriptions_become_plain_text():
    item = fixture("guardian.xml")[0]
    assert "<" not in item["summary"] and "&#8220;" not in item["summary"]
    assert "EU states would reject" in item["summary"]


def test_atom_feeds_parse_too():
    (item,) = fixture("atom.xml")
    assert item["title"] == "Chancellor sets out autumn budget"
    assert item["url"] == "https://example.com/budget"
    assert item["summary"] == "Tax and spending plans"
    assert item["published"] == N.parse_date("2026-11-07T12:30:00Z")


SKY_ITEM = b"""<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item>
<title>Snow warning for large part of the UK</title>
<link>https://news.sky.com/story/yellow-snow-warning-13612698</link>
<description>A yellow warning for snow.</description>
<enclosure url="https://e3.365dm.com/26/11/1920x1080/snow_1.jpg?1" length="0" type="image/jpeg"/>
<media:thumbnail url="https://e3.365dm.com/26/11/1920x1080/snow_1.jpg?1" width="1920" height="1080"/>
</item><item><title>No picture</title><link>https://news.sky.com/story/no-picture-1</link></item></channel></rss>"""


def test_feed_pictures_are_kept_and_shrunk_for_sky():
    with_pic, without = N.parse_feed(SKY_ITEM)
    assert with_pic["image"] == "https://e3.365dm.com/26/11/1920x1080/snow_1.jpg?1"
    assert without["image"] == ""
    assert N.picture_url(with_pic["image"]) == "https://e3.365dm.com/26/11/768x432/snow_1.jpg?1"
    assert N.picture_url("https://ichef.bbci.co.uk/x/1920x1080/a.jpg") == "https://ichef.bbci.co.uk/x/1920x1080/a.jpg"


def test_bad_xml_gives_nothing_rather_than_raising():
    assert N.parse_feed(b"<rss><channel><item>") == []
    assert N.parse_feed(b"") == []
    assert N.parse_feed("not xml at all") == []
    assert N.parse_feed(b"\x1f\x8bnot really gzip") == []


def test_independent_feed_parses_even_gzipped():
    with open(os.path.join(FIXTURES, "independent.xml"), "rb") as f:
        raw = f.read()
    items = N.parse_feed(gzip.compress(raw))                   # the Independent gzips whatever it's asked
    assert items == N.parse_feed(raw) and len(items) == 4
    assert items[0]["url"] == INDY_KRAKOW
    assert items[1]["summary"] == "Households in England and Wales will pay an average of £54 more a year."


def test_url_rules():
    assert N.normalise_url("http://WWW.BBC.CO.UK/news/x/?at_medium=RSS#1") == "https://www.bbc.co.uk/news/x"
    assert N.normalise_url("https://www.bbc.com/news/x") == "https://www.bbc.co.uk/news/x"
    assert N.is_live_url(LIVE) and not N.is_live_url(KRAKOW)
    assert N.is_live_url("https://www.theguardian.com/politics/live/2026/nov/09/uk-politics-latest")
    assert not N.is_live_url("https://www.theguardian.com/politics/2026/nov/09/live-music-venues")
    assert N.is_postable_url(KRAKOW) and N.is_postable_url(LIVE)
    assert not N.is_postable_url("https://www.bbc.co.uk/news/videos/c0abc123")
    assert not N.is_postable_url("https://www.bbc.co.uk/sounds/play/x")
    assert N.is_postable_url(SKY_KRAKOW) and N.is_postable_url(GUARDIAN_BARNIER) and N.is_postable_url(INDY_WATER)
    assert not N.is_postable_url("https://news.sky.com/video/x-123")
    assert not N.is_postable_url("https://www.theguardian.com/commentisfree/2026/nov/07/opinion")
    assert not N.is_postable_url("https://www.independent.co.uk/voices/x-b1.html")
    assert not N.is_postable_url("https://www.independent.co.uk/life-style/x-b1.html")
    assert not N.is_postable_url("https://www.example.com/news/x")
    assert N.is_sport_url("https://www.bbc.co.uk/sport/football/123")
    assert N.is_sport_url("https://www.theguardian.com/football/2026/nov/07/x")
    assert N.outlet_of(SKY_KRAKOW) == "sky" and N.outlet_of(INDY_WATER) == "independent"
    assert N.outlet_of("https://www.telegraph.co.uk/news/2026/11/07/x/") == "telegraph"


# ------------------------------------------------------------ tracking, dedupe and scoring

def test_every_outlet_is_tracked_but_video_and_opinion_are_not():
    state = tracked()
    assert {KRAKOW, LIVE, SKY_KRAKOW, GUARDIAN_BARNIER, INDY_KRAKOW, SKY_WATER} <= set(state["stories"])
    assert {e["outlet"] for e in state["stories"].values()} == {"bbc", "sky", "guardian", "independent"}
    assert not any("/video" in u or "/voices/" in u for u in state["stories"])
    assert not any("Fog rolls" in e["title"] for e in state["stories"].values())   # BBC video


def test_an_old_bbc_only_state_loads(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setattr(N.config, "NEWSFEED_STATE_FILE", str(path))
    old = N.empty_state()
    old.pop("clusters")
    old["others"] = {SKY_KRAKOW: {"outlet": "sky", "title": "t"}}
    old["stories"] = {KRAKOW: {"title": "Krakow", "feeds": ["bbc_top"], "verdict": {"importance": 6}, "judgements": 1},
                      "https://www.bbc.co.uk/news/videos/c0abc": {"title": "Watch"}}
    N.save_state(old)
    state = N.load_state()
    assert "others" not in state and state["clusters"] == {}
    assert list(state["stories"]) == [KRAKOW] and state["stories"][KRAKOW]["outlet"] == "bbc"
    N.assign_clusters(state)
    cluster = state["clusters"][story_of(state, KRAKOW)]
    assert cluster["verdict"] == {"importance": 6} and cluster["judgements"] == 1   # its judgement comes along


def test_time_in_top_stories_is_tracked_from_first_to_last_seen():
    state = tracked(polls=13)  # two hours of polls
    entry = state["stories"][KRAKOW]
    assert entry["top_first"] == NOW and entry["top_last"] == NOW + 12 * POLL
    assert N.hours_in_top(entry) == 2.0
    assert entry["first_seen"] == NOW and entry["feeds"] == ["bbc_top"]


def test_dedupe_by_url_and_guid_persists_through_the_state():
    state = tracked()
    assert not N.already_posted(state, KRAKOW)
    N.mark_posted(state, KRAKOW, KRAKOW, NOW, 123, "new")
    assert N.already_posted(state, KRAKOW)
    N.mark_posted(state, BARNIER, "bbc-guid-42", NOW, 124, "new")
    assert N.already_posted(state, "https://other/url", "bbc-guid-42")
    N.prune(state, NOW + 29 * 86400)
    assert N.already_posted(state, KRAKOW)
    N.prune(state, NOW + 31 * 86400)
    assert not N.already_posted(state, KRAKOW)


def test_cross_outlet_matching_on_headlines():
    assert N.same_story_heuristic("Six killed in Krakow shooting", "Krakow mass shooting: what we know")
    assert not N.same_story_heuristic("Labour sets out housing plan", "Labour MP suspended over remarks")
    assert N.same_story_heuristic("UK cannot 'cherry pick' EU single market deal, Barnier tells BBC",
                                  "Barnier warns UK it cannot cherry pick from EU single market")


def test_the_same_event_across_outlets_becomes_one_story():
    state = tracked()
    assert outlets_of(state, KRAKOW) == ["bbc", "sky"]
    assert story_of(state, SKY_KRAKOW) == story_of(state, KRAKOW) == KRAKOW      # the story keeps the first article's id
    assert outlets_of(state, BARNIER) == ["bbc", "guardian"]
    assert outlets_of(state, SKY_WATER) == ["independent", "sky"]                 # no BBC needed for a story
    assert story_of(state, INDY_WATER) == story_of(state, SKY_WATER)
    # At most one article per outlet: the BBC's live page is its own story, never folded into the BBC article.
    assert story_of(state, LIVE) != story_of(state, KRAKOW)
    assert outlets_of(state, INDY_KRAKOW) == ["bbc", "independent"]               # its best match was the live page
    fog = next(u for u, e in state["stories"].items() if "fog" in e["title"].lower())
    assert outlets_of(state, fog) == ["sky"]


def test_stories_keep_their_articles_across_polls():
    state = tracked(polls=3)
    assert len(state["clusters"]) == 5
    link = "https://www.theguardian.com/world/2026/nov/07/krakow-shooting"
    late = {"title": "Krakow mass shooting: Six killed by gunman in Poland", "summary": "", "link": link,
            "url": N.normalise_url(link), "guid": "", "published": NOW}
    N.observe(state, {"guardian_politics": [late]}, FEEDS, NOW + 3 * POLL)
    joins = N.assign_clusters(state)
    assert joins == [(late["url"], KRAKOW)]
    assert outlets_of(state, KRAKOW) == ["bbc", "guardian", "sky"]


def wordpress_item(title, path, number):
    """An article as the Sun's feed gives it: the guid is the site's front page plus a post number."""
    xml = (f"<rss><channel><item><title>{title}</title><link>https://www.thesun.co.uk/news/{path}/</link>"
           f"<guid isPermaLink='false'>https://www.thesun.co.uk/?p={number}</guid></item></channel></rss>")
    return dict(N.parse_feed(xml)[0], published=NOW)


def test_wordpress_guids_do_not_make_one_post_cover_every_later_story():
    first = wordpress_item("Man arrested on suspicion of Hartlepool murder", "1/hartlepool-murder", 1)
    second = wordpress_item("Trump launches precision strike on Cuba shipyard", "2/cuba-strike", 2)
    assert first["guid"] == second["guid"] == ""
    state = N.empty_state()
    feeds = {"sun_news": ("u", "sun", "section")}
    N.observe(state, {"sun_news": [first]}, feeds, NOW)
    N.assign_clusters(state)
    N.mark_story_posted(state, N.cluster_entries(state, first["url"]), NOW, 1, "new", first["url"])
    N.observe(state, {"sun_news": [first, second]}, feeds, NOW + POLL)
    N.assign_clusters(state)
    N.sync_posted(state, NOW + POLL)
    assert state["clusters"][first["url"]]["done"]
    assert not state["clusters"][second["url"]].get("done")
    assert not N.already_posted(state, second["url"], second["guid"])


def test_repair_reopens_only_the_stories_a_shared_guid_closed():
    root, posted, linked, wrong, bbc = ("https://www.thesun.co.uk/", "https://www.thesun.co.uk/news/1",
                                        "https://www.bbc.co.uk/news/articles/b", "https://www.thesun.co.uk/news/2",
                                        "https://www.bbc.co.uk/news/articles/c")
    state = N.empty_state()
    for url in (posted, linked, wrong, bbc):
        state["stories"][url] = {"url": url, "guid": root if "thesun" in url else url, "outlet": "x"}
    old = "https://www.thesun.co.uk/news/0"
    state["stories"][old] = {"url": old, "guid": root, "outlet": "x"}
    state["clusters"] = {posted: {"members": [posted, linked], "created": NOW, "done": True, "thread_id": "1"},
                         wrong: {"members": [wrong, bbc], "created": NOW, "done": True, "thread_id": "1"},
                         old: {"members": [old], "created": NOW - 86400, "done": True, "thread_id": "1"}}
    state["posted"] = {root: {"ts": NOW, "thread_id": "1", "kind": "new"},
                       posted: {"ts": NOW, "thread_id": "1", "kind": "new"},
                       linked: {"ts": NOW, "thread_id": "1", "kind": "also covered"},
                       wrong: {"ts": NOW, "thread_id": "1", "kind": "also covered"},
                       bbc: {"ts": NOW, "thread_id": "1", "kind": "also covered"}}
    assert N.repair_site_root_guids(state, NOW) == 1
    assert set(state["posted"]) == {posted, linked}
    assert state["clusters"][posted]["done"] and state["clusters"][wrong] == {"members": [wrong, bbc], "created": NOW}
    assert state["clusters"][old]["done"]  # too old to reopen
    assert N.repair_site_root_guids(state, NOW) == 0


def test_a_second_outlet_on_a_posted_story_is_recorded_against_that_post():
    state = tracked()
    N.mark_story_posted(state, N.cluster_entries(state, KRAKOW)[:1], NOW, 4242, "new", KRAKOW)
    assert not N.already_posted(state, SKY_KRAKOW)
    N.sync_posted(state, NOW)
    assert state["posted"][SKY_KRAKOW] == {"ts": NOW, "thread_id": "4242", "kind": "also covered"}
    assert state["clusters"][KRAKOW]["done"]


def test_near_matches_go_to_the_ai_and_merge_when_it_agrees():
    state = N.empty_state()
    indy = {"title": "Chancellor confirms fuel duty freeze in autumn budget statement", "summary": "",
            "link": "https://www.independent.co.uk/news/uk/politics/fuel-duty-b1.html"}
    guardian = {"title": "Reeves keeps fuel duty frozen in budget, sparing drivers", "summary": "",
                "link": "https://www.theguardian.com/politics/2026/nov/07/fuel-duty"}
    for item in (indy, guardian):
        item.update(url=N.normalise_url(item["link"]), guid="", published=NOW)
    N.observe(state, {"independent_top": [indy], "guardian_politics": [guardian]}, FEEDS, NOW)
    N.assign_clusters(state)
    assert 0.3 <= N.match_score(indy["title"], guardian["title"]) < 0.5           # borderline: not merged on words alone
    assert len(state["clusters"]) == 2
    g, i = story_of(state, guardian["url"]), story_of(state, indy["url"])
    assert [m for _, m in N.maybe_same(state, g)] == [i]
    assert N.merge_clusters(state, g, i, NOW)
    assert list(state["clusters"]) == [g] and outlets_of(state, indy["url"]) == ["guardian", "independent"]


def test_merging_into_a_posted_story_marks_the_whole_story_posted():
    state = tracked()
    water = story_of(state, SKY_WATER)
    N.mark_story_posted(state, N.cluster_entries(state, water), NOW, 77, "new", water)
    # A Guardian-only story the AI says is the same event: it joins the posted story and is never posted itself.
    link = "https://www.theguardian.com/business/2026/nov/07/water-bills"
    item = {"title": "Households face higher water charges next spring", "summary": "", "link": link,
            "url": N.normalise_url(link), "guid": "", "published": NOW}
    N.observe(state, {"guardian_politics": [item]}, FEEDS, NOW)
    N.assign_clusters(state)
    assert N.merge_clusters(state, water, story_of(state, item["url"]), NOW)
    assert state["posted"][item["url"]]["thread_id"] == "77"


def test_signal_score_weights():
    state = tracked()
    barnier = N.cluster_entries(state, story_of(state, BARNIER))
    bbc_only = [e for e in barnier if e["outlet"] == "bbc"]
    assert N.signal_score(bbc_only, NOW, POLL) == (2, ["front page BBC"])
    assert N.signal_score(barnier, NOW, POLL) == (4, ["front page BBC", "2 outlets"])
    live = N.cluster_entries(state, story_of(state, LIVE))
    score, reasons = N.signal_score(live, NOW, POLL)
    assert score == 2 + 3 + 2 and "live page" in reasons
    krakow = N.cluster_entries(state, story_of(state, KRAKOW))
    assert N.signal_score(krakow, NOW, POLL) == (2 + 1 + 2, ["front page BBC, Sky", "2 outlets"])
    long_running = [dict(e, top_first=NOW - 3 * 3600, top_last=NOW) for e in krakow]
    assert N.signal_score(long_running, NOW, POLL)[0] == 2 + 1 + 3 + 2
    capped = [dict(e, top_first=NOW - 10 * 3600) for e in long_running]
    assert N.signal_score(capped, NOW, POLL)[0] == 2 + 1 + 3 + 2
    many = [{"outlet": o, "url": f"https://x/{o}"} for o in ("bbc", "sky", "itv", "guardian", "independent", "telegraph")]
    assert N.signal_score(many, NOW, POLL) == (6, ["6 outlets"])                  # outlets capped at +6
    blog = {"outlet": "guardian", "url": "https://www.theguardian.com/politics/live/2026/nov/09/uk-politics-latest"}
    assert N.signal_score(blog, NOW, POLL) == (1, ["live blog"])                   # a rolling blog counts for less
    assert not N.is_megathread_url(blog["url"]) and N.is_megathread_url(LIVE)


def test_a_story_that_left_top_stories_loses_the_top_point():
    entry = {"top_first": NOW - 7200, "top_last": NOW - 3600, "url": KRAKOW, "feeds": ["bbc_top"], "outlet": "bbc"}
    score, reasons = N.signal_score(entry, NOW, POLL)
    assert not any("front page" == r[:10] for r in reasons) and score == 1


def test_signal_thresholds_from_config(monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 9)
    th = N.Thresholds()
    verdict = {"importance": 10, "newsworthy": True, "tag": "World"}
    assert N.decide(8, verdict, th)[0] == "skip"
    assert N.decide(9, verdict, th)[0] == "new"


def test_old_articles_are_not_fresh():
    assert N.is_fresh({"published": NOW - 3600}, NOW, 18)
    assert not N.is_fresh({"published": NOW - 19 * 3600}, NOW, 18)
    assert N.is_fresh({"first_seen": NOW - 60}, NOW, 18)


# ------------------------------------------------------------ caps, backoff, text

def test_daily_cap_counts_per_uk_day():
    state = N.empty_state()
    for _ in range(8):
        assert N.cap_allows(state, "daily", NOW, 8)
        N.bump_cap(state, "daily", NOW)
    assert not N.cap_allows(state, "daily", NOW, 8)
    assert N.cap_allows(state, "daily_updates", NOW, 8)      # updates have their own count
    assert N.cap_allows(state, "daily", NOW + 86400, 8)       # a new day starts again


def test_uk_day_follows_london_time_not_utc():
    summer_late = N.parse_date("2026-07-01T23:30:00Z")        # 00:30 BST on 2 July
    assert N.uk_day(summer_late) == "2026-07-02"
    winter_late = N.parse_date("2026-11-07T23:30:00Z")
    assert N.uk_day(winter_late) == "2026-11-07"


def test_failing_feeds_back_off_and_cap():
    assert N.backoff_seconds(1, 600) == 0
    assert N.backoff_seconds(2, 600) == 600
    assert N.backoff_seconds(3, 600) == 1200
    assert N.backoff_seconds(20, 600) == 7200


def test_titles_fit_discords_limit():
    assert N.trim_title("Short headline") == "Short headline"
    long = "Prime minister announces " + "a very long list of sweeping policy changes " * 4
    trimmed = N.trim_title(long)
    assert len(trimmed) <= 100 and trimmed.endswith("…")
    assert not trimmed[:-1].endswith(" ")
    assert len(N.trim_title("x" * 250)) == 100
    assert N.trim_title("  spaced   out  ") == "spaced out"
    assert N.trim_title("") == "News"


def test_ai_text_is_cleaned_of_pings():
    assert N.clean_text("Hi @everyone <@123> and <@&456>", 100) == "Hi and"
    assert len(N.clean_text("word " * 100, 50)) <= 50


def test_editorial_tails_are_trimmed_from_why_it_matters():
    assert N.strip_commentary("Two men were arrested after a sword attack, highlighting a serious crime incident.") \
        == "Two men were arrested after a sword attack."
    assert N.strip_commentary("Rates rose to 5%.") == "Rates rose to 5%."
    assert N.strip_commentary("") == ""


def test_commentary_from_live_posts_is_removed():
    # The two phrases that got through in the first live days.
    assert N.strip_commentary("Police are investigating drones seen over RAF Lakenheath, raising security concerns.") \
        == "Police are investigating drones seen over RAF Lakenheath."
    assert N.strip_commentary("Russia expelled two British diplomats, which indicates ongoing international tensions "
                              "and concerns.") == "Russia expelled two British diplomats."
    assert N.strip_commentary("Russia expelled two British diplomats. This indicates ongoing international tensions "
                              "and concerns.") == "Russia expelled two British diplomats."
    # A sentence that is nothing but commentary can't be cleaned, so the "why" goes rather than post loaded wording.
    assert N.strip_commentary("The expulsions indicate ongoing international tensions and concerns.") == ""
    assert N.strip_commentary("It is the end of an era for the town.") == ""
    assert N.strip_commentary("The vote highlights divisions in the party.") == ""


def test_loaded_adjectives_and_clauses_are_rephrased_or_dropped():
    assert N.strip_commentary("The Supreme Court issued a landmark ruling on the definition of a woman.") \
        == "The Supreme Court issued a ruling on the definition of a woman."
    assert N.strip_commentary("MPs passed a controversial bill on assisted dying. It goes to the Lords next.") \
        == "MPs passed a bill on assisted dying. It goes to the Lords next."
    assert N.strip_commentary("An unprecedented alert was issued for Wales.") == "An alert was issued for Wales."
    assert N.strip_commentary("The plant shuts in March, marking the end of an era for steelmaking.") \
        == "The plant shuts in March."
    assert N.strip_commentary("The fire spread to three homes, amid concerns over cladding.") \
        == "The fire spread to three homes."
    assert N.strip_commentary("The vote was delayed, raising questions about the timetable.") == "The vote was delayed."
    # Closing speculation the AI added in the multi-outlet dry check.
    assert N.strip_commentary("Nvidia's chief executive admitted an affair with a suspected Chinese spy. This could "
                              "have implications for company security and international relations.") \
        == "Nvidia's chief executive admitted an affair with a suspected Chinese spy."
    assert N.strip_commentary("Andy Burnham wants closer ties with the EU. This could influence future UK-EU relations "
                              "and domestic political dynamics.") == "Andy Burnham wants closer ties with the EU."
    # Plain facts that only look like it are left alone.
    for fact in ("Ofgem is raising the price cap to £1,800 from January.", "Thousands marched in London, amid heavy rain.",
                 "Three people are feared dead after the U.S. strike.", "The vote marks the bill's third reading."):
        assert N.strip_commentary(fact) == fact


def test_the_verdict_drops_a_why_it_cannot_clean():
    v = N.normalise_verdict({"importance": 8, "newsworthy": True, "tag": "World",
                             "why": "This indicates ongoing international tensions and concerns."}, TAGS, [])
    assert v["why"] == ""
    assert N.build_post_body("https://l", v["why"]).split("\n\n")[1].startswith("-# Posted automatically")
    v = N.normalise_verdict({"why": "Police are investigating drones over RAF Lakenheath, raising security concerns."},
                            TAGS, [])
    assert v["why"] == "Police are investigating drones over RAF Lakenheath."


# ------------------------------------------------------------ main link, also covered

def _e(outlet, url=None, **kw):
    url = url or {"bbc": KRAKOW, "sky": SKY_KRAKOW, "guardian": GUARDIAN_BARNIER, "independent": INDY_KRAKOW,
                  "itv": "https://www.itv.com/news/2026-11-07/krakow-shooting",
                  "telegraph": "https://www.telegraph.co.uk/world-news/2026/11/07/krakow-shooting"}[outlet]
    return dict({"outlet": outlet, "url": url, "link": url + "?ref=rss", "title": outlet}, **kw)


def test_main_link_prefers_the_most_neutral_outlet():
    pick = lambda *entries: N.main_entry(list(entries))["outlet"]
    assert pick(_e("guardian"), _e("sky"), _e("bbc"), _e("independent")) == "bbc"
    assert pick(_e("guardian"), _e("sky"), _e("independent")) == "sky"
    assert pick(_e("guardian"), _e("itv"), _e("telegraph")) == "itv"
    assert pick(_e("independent"), _e("guardian"), _e("telegraph")) == "guardian"
    assert pick(_e("telegraph"), _e("independent")) == "independent"
    assert pick(_e("telegraph")) == "telegraph"            # partly paywalled: only when nothing else has it


def test_a_paywalled_link_is_never_the_main_link(monkeypatch):
    premium = _e("independent", "https://www.independent.co.uk/independentpremium/news-analysis/x-b1.html")
    assert N.main_entry([premium, _e("telegraph")])["outlet"] == "telegraph"
    assert N.main_entry([premium]) is None
    monkeypatch.setitem(N.config.NEWSFEED_OUTLETS, "telegraph", ("the Telegraph", "Telegraph", "full"))
    assert N.main_entry([_e("telegraph")]) is None
    assert N.main_entry([_e("telegraph"), _e("guardian")])["outlet"] == "guardian"


def test_also_covered_lists_the_other_outlets_with_embeds_suppressed():
    entries = [_e("independent"), _e("bbc"), _e("telegraph"), _e("sky")]
    main = N.main_entry(entries)
    also = N.also_covered(entries, main)
    assert [name for name, _ in also] == ["Sky", "Independent", "Telegraph"]
    body = N.build_post_body(main["link"], "Six people were killed.", source="BBC News", also=also)
    parts = body.split("\n\n")
    assert parts[0] == KRAKOW + "?ref=rss"                                        # the one unwrapped link: it previews
    assert parts[1] == "Six people were killed."
    assert parts[2] == (f"-# Also covered by: [Sky](<{SKY_KRAKOW}?ref=rss>) · [Independent](<{INDY_KRAKOW}?ref=rss>)"
                        f" · [Telegraph](<{_e('telegraph')['url']}?ref=rss>)")
    assert parts[3].startswith("-# Posted automatically from BBC News.")
    assert len(parts) == 4 and "?" not in parts[1]
    sky = N.build_post_body(SKY_KRAKOW, "", source=N.outlet_label("sky"), also=[("Guardian", GUARDIAN_BARNIER)])
    assert sky.split("\n\n")[-1].startswith("-# Posted automatically from Sky News.")
    assert N.build_post_body("https://l", "x") == "https://l\n\nx\n\n" + N.FOOTER.format(source="BBC News")


def test_updates_name_the_outlet_they_link():
    body = N.build_update_body("Gunman named", SKY_KRAKOW, "Police named the suspect.", source="Sky News")
    assert body == f"**Update:** Gunman named (Sky News)\n{SKY_KRAKOW}\n-# Police named the suspect."


def test_post_body_matches_the_forum_style():
    body = N.build_post_body("https://bbc.co.uk/news/x", "It matters.")
    lines = body.split("\n\n")
    assert lines[0] == "https://bbc.co.uk/news/x"
    assert lines[1] == "It matters."
    assert len(lines) == 3
    assert lines[2].startswith("-# Posted automatically from BBC News")
    assert N.build_update_body("Suspect named", "https://l").startswith("**Update:** Suspect named\nhttps://l")


# ------------------------------------------------------------ the AI verdict and the decision

TAGS = ["UK Politics", "World", "Sport", "Crime & Courts"]


def test_verdict_is_checked():
    v = N.normalise_verdict({"importance": "14", "newsworthy": "true", "tag": "world", "same_story_post": "999",
                             "why": "Six people died. @everyone", "question": "", "reason": "major"}, TAGS, ["111"])
    assert v["importance"] == 10 and v["newsworthy"] is True and v["tag"] == "World"
    assert v["same_story_thread"] is None                    # only a post it was shown
    assert "@everyone" not in v["why"]
    assert N.normalise_verdict("nonsense", TAGS, [])["error"]
    assert N.normalise_verdict({"tag": "Made Up"}, TAGS, [])["tag"] is None


def test_decision_rules():
    th = N.Thresholds(min_signal=5, update_min_signal=4, min_importance=7, update_min_importance=5,
                      sport_min_importance=9)
    strong = {"importance": 8, "newsworthy": True, "tag": "UK Politics"}
    assert N.decide(6, strong, th)[0] == "new"
    assert N.decide(4, strong, th)[0] == "skip"               # signal too weak for a new post
    assert N.decide(6, dict(strong, importance=6), th)[0] == "skip"
    assert N.decide(6, dict(strong, newsworthy=False), th)[0] == "skip"
    assert N.decide(6, dict(strong, tag="Sport"), th)[0] == "skip"
    assert N.decide(6, dict(strong, tag="Sport", importance=9), th)[0] == "new"
    assert N.decide(6, strong, th, sport=True)[0] == "skip"
    same = dict(strong, importance=5, same_story_thread="111")
    assert N.decide(4, same, th)[0] == "update"
    assert N.decide(4, dict(same, importance=4), th)[0] == "skip"   # same story, too minor: never a new post
    assert N.decide(9, {"error": "timeout"}, th)[0] == "skip"


def _stub(reply):
    calls = []

    def complete(system, payload):
        calls.append(payload)
        return reply, 10, 10
    return complete, calls


def test_update_vs_new_with_the_ai_stubbed():
    state = tracked()
    entry = dict(state["stories"][LIVE], url=LIVE)
    member_post = {"id": "555", "title": "Krakow shooting", "summary": "Gunman kills six in Poland", "own": False}
    unrelated = {"id": "556", "title": "Budget: what it means for you", "summary": "", "own": False}
    shown = N.candidate_threads(entry, [member_post, unrelated])
    assert [t["id"] for t in shown] == ["555"]                # only the close one goes to the AI

    th = N.Thresholds(min_signal=5, update_min_signal=4, min_importance=7, update_min_importance=5)
    complete, calls = _stub({"importance": 9, "newsworthy": True, "tag": "World", "same_story_post": "555",
                             "why": "Six people were killed.", "question": "", "reason": "same event"})
    verdict = asyncio.run(N.judge_story(entry, 5, ["live page"], shown, TAGS, complete=complete))
    assert '"id": "555"' in calls[0] and "Krakow shooting" in calls[0]
    assert N.decide(5, verdict, th) == ("update", "same story, importance 9")

    complete, _ = _stub({"importance": 9, "newsworthy": True, "tag": "World", "same_story_post": None,
                         "why": "x", "question": "y", "reason": "new"})
    verdict = asyncio.run(N.judge_story(entry, 5, ["live page"], shown, TAGS, complete=complete))
    assert N.decide(5, verdict, th)[0] == "new"


def test_a_failed_ai_call_never_posts():
    def broken(system, payload):
        raise RuntimeError("timeout")
    verdict = asyncio.run(N.judge_story({"title": "t", "url": KRAKOW}, 9, [], [], TAGS, complete=broken))
    assert verdict["error"] and N.decide(9, verdict, N.Thresholds())[0] == "skip"


def test_a_member_post_already_linking_the_article_is_found():
    text = "Big news <https://www.bbc.co.uk/news/articles/cmd7q15drwgeo?at_medium=RSS> what do we think?"
    post = {"id": "777", "urls": sorted(N.urls_in(text)), "own": False}
    assert N.thread_linking(KRAKOW, [post])["id"] == "777"
    assert N.thread_linking(BARNIER, [post]) is None


def test_rejudging_is_limited():
    th = N.Thresholds(min_importance=7, max_judgements=3)
    assert N.needs_judgement({}, 5, [], th)
    judged = {"verdict": {"importance": 6}, "judgements": 1, "judged_signal": 5, "judged_threads": ["1"]}
    assert not N.needs_judgement(judged, 6, [{"id": "1"}], th)       # hasn't climbed enough
    assert N.needs_judgement(judged, 7, [{"id": "1"}], th)           # borderline and climbing
    assert N.needs_judgement(judged, 5, [{"id": "2"}], th)           # a new open post to compare with
    dull = dict(judged, verdict={"importance": 2})
    assert not N.needs_judgement(dull, 9, [{"id": "1"}], th)         # clearly dull stays rejected
    assert not N.needs_judgement(dict(judged, judgements=3), 9, [{"id": "2"}], th)


def test_update_gap_per_post():
    assert N.thread_gap_ok({"created": NOW - 3600, "last_update": None}, NOW, 45)
    assert not N.thread_gap_ok({"created": NOW - 3600, "last_update": NOW - 600}, NOW, 45)


def test_engagement_snapshots_fall_due_at_24h_and_72h():
    eng = {"1": {"created": NOW}, "2": {"created": NOW - 80 * 3600, "h24": {}}}
    assert N.due_snapshots(eng, NOW + 3600) == [("2", "h72")]
    assert sorted(N.due_snapshots(eng, NOW + 25 * 3600)) == [("1", "h24"), ("2", "h72")]


# ------------------------------------------------------------ one whole poll against a fake forum

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


class FakeThread:
    def __init__(self, tid, name, content="", created=NOW - 3600, locked=False, archived=False):
        self.id, self.name, self.locked, self.archived = tid, name, locked, archived
        self.created_at = datetime.fromtimestamp(created, timezone.utc)
        self.flags = SimpleNamespace(pinned=False)
        self.sent, self.edits = [], []
        self.starter_message = SimpleNamespace(content=content, embeds=[], reactions=[])
        self.message_count = 3

    async def send(self, content, **kw):
        self.sent.append(content)

    async def edit(self, **kw):
        self.edits.append(kw)
        if "pinned" in kw:
            self.flags.pinned = kw["pinned"]

    async def fetch_message(self, mid):
        return self.starter_message


class FakeForum:
    def __init__(self, threads=(), archived=()):
        self.id = N.config.NEWSFEED_FORUM_ID
        self.available_tags = [SimpleNamespace(name=n) for n in TAGS + [N.MEGATHREAD_TAG]]
        self.threads = list(threads)
        self._archived = list(archived)
        self.created = []

    async def archived_threads(self, limit=100):
        for t in self._archived:
            yield t

    async def create_thread(self, name, content, applied_tags, reason=None, view=None):
        thread = FakeThread(9000 + len(self.created), name, content, created=NOW)
        self.created.append((name, content, [t.name for t in applied_tags]))
        self.threads.append(thread)
        return SimpleNamespace(thread=thread, message=thread.starter_message)


class FakeClient:
    def __init__(self, forum):
        self.forum = forum

    def get_channel(self, cid):
        if cid == self.forum.id:
            return self.forum
        return next((t for t in self.forum.threads + self.forum._archived if t.id == int(cid)), None)

    async def fetch_channel(self, cid):
        return self.get_channel(cid)


@pytest.fixture
def poll(tmp_path, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(N.config, "NEWSFEED_ENGAGEMENT_FILE", str(tmp_path / "eng.json"))
    monkeypatch.setattr(N.config, "NEWSFEED_SUBSCRIPTIONS_FILE", str(tmp_path / "subs.json"))
    monkeypatch.setattr(N.config, "NEWSFEED_DRY_RUN", False)
    monkeypatch.setattr(N.config, "NEWSFEED_FEEDS", FEEDS)
    # These tests are about the flow, not the tuning: pin the signal bars they were written against.
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 5)
    monkeypatch.setattr(N.config, "NEWSFEED_UPDATE_MIN_SIGNAL", 4)
    current = {"results": all_results()}

    async def fake_fetch(state, now, feeds=None):
        return current["results"]
    monkeypatch.setattr(N, "fetch_feeds", fake_fetch)

    def run(forum, verdicts, state=None, now=NOW, results=None, calls=None):
        """verdicts: headline word -> AI reply; anything else is judged dull. results replaces the fixtures' feeds."""
        state = state or N.empty_state()
        current["results"] = results if results is not None else all_results()

        def complete(system, payload):
            if calls is not None:
                calls.append(payload)
            for word, reply in verdicts.items():
                if word in payload.split('"covered_by"')[0]:
                    return reply, 1, 1
            return {"importance": 2, "newsworthy": False, "tag": "World", "same_story_post": None}, 1, 1
        summary = asyncio.run(N.run_once(FakeClient(forum), state, now=now, judge=complete))
        return state, summary
    return run


def _aged_state(results=None):
    """The fixtures have already been on the front pages for two hours."""
    state = N.empty_state()
    N.observe(state, results or all_results(), FEEDS, NOW - 7200)
    return state


BIG = {"importance": 9, "newsworthy": True, "tag": "World", "same_story_post": None,
       "why": "Six people were killed in Poland's second city.", "question": "How should Europe respond?"}


def test_a_strong_story_opens_one_tagged_post(poll):
    forum = FakeForum()
    state, summary = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, _aged_state())
    assert len(forum.created) == 1
    name, content, tags = forum.created[0]
    assert name == "UK cannot 'cherry pick' EU single market deal, Barnier tells BBC" and tags == ["UK Politics"]
    assert content.startswith("https://www.bbc.co.uk/news/articles/c9kgjj206nzpo?at_medium=RSS")
    assert N.already_posted(state, BARNIER)
    assert N.load_engagement()["9000"]["url"] == BARNIER
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state, now=NOW + 600)
    assert len(forum.created) == 1                             # never posted twice


def test_a_live_page_becomes_a_pinned_megathread(poll):
    forum = FakeForum()
    poll(forum, {"Live updates": BIG}, _aged_state())
    name, _, tags = forum.created[0]
    assert "Live updates" in name and tags == ["World", "Megathread"]
    assert forum.threads[0].flags.pinned


def test_a_member_post_on_the_same_story_gets_the_update(poll):
    member = FakeThread(555, "Krakow mass shooting", "Gunman kills six people in Krakow, Poland. Thoughts?",
                        archived=True)
    forum = FakeForum(archived=[member])
    state, summary = poll(forum, {"Live updates": dict(BIG, same_story_post="555")}, _aged_state())
    assert forum.created == []                                 # no duplicate post
    assert member.sent and member.sent[0].startswith("**Update:** Krakow shooting: Live updates")
    assert member.edits == []                                  # a member's post is never edited, even to unarchive
    assert state["posted"][LIVE]["thread_id"] == "555"


def test_a_member_post_that_already_links_the_article_is_left_alone(poll):
    member = FakeThread(556, "Barnier on the single market",
                        "https://www.bbc.co.uk/news/articles/c9kgjj206nzpo what do we reckon")
    forum = FakeForum(threads=[member])
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, _aged_state())
    assert forum.created == [] and member.sent == []
    assert state["posted"][BARNIER]["kind"] == "already linked"


def test_locked_posts_are_not_matched(poll):
    member = FakeThread(557, "Krakow mass shooting", "Gunman kills six in Krakow", locked=True)
    forum = FakeForum(threads=[member])
    poll(forum, {"Live updates": dict(BIG, same_story_post="557")}, _aged_state())
    assert member.sent == [] and len(forum.created) == 1       # the AI was never offered the locked post


def test_dry_run_posts_nothing(poll):
    forum = FakeForum()
    state = _aged_state()
    state["dry_run"] = True
    state, summary = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state)
    assert forum.created == [] and summary["dry"] and summary["posted"]
    assert state["daily"] == {} and sum(state["daily_dry"].values()) == 1


def test_there_is_no_daily_cap(poll):
    forum = FakeForum()
    state = _aged_state()
    state["daily"][N.uk_day(NOW)] = 50                         # a very busy day so far
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state)
    assert len(forum.created) == 1


def test_the_hourly_safety_net_holds(poll, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MAX_NEW_PER_HOUR", 2)
    forum = FakeForum()
    state = _aged_state()
    state["threads"] = [{"id": "1", "created": NOW - 600}, {"id": "2", "created": NOW - 1200},
                        {"id": "3", "created": NOW - 3 * 3600}]
    assert N.new_posts_last_hour(state, NOW, False) == 2 and N.new_posts_last_hour(state, NOW, True) == 0
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state)
    assert forum.created == [] and not N.already_posted(state, BARNIER)
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state, now=NOW + 3100)
    assert len(forum.created) == 1                             # once the hour has moved on it posts


def test_post_body_is_just_link_and_description():
    body = N.build_post_body("https://bbc.co.uk/news/x", "Six people were killed.")
    assert body.startswith("https://bbc.co.uk/news/x\n\nSix people were killed.")
    assert "?" not in body.split("\n\n")[1]
    assert '"question"' not in N.JUDGE_PROMPT


def test_new_post_never_includes_a_question(poll):
    forum = FakeForum()
    poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, _aged_state())
    _, content, _ = forum.created[0]
    assert "How should Europe respond?" not in content


# ------------------------------------------------------------ several outlets, one post

def _item(title, link, summary=""):
    return {"title": title, "summary": summary, "link": link, "url": N.normalise_url(link), "guid": "",
            "published": NOW}


def test_a_strong_story_links_bbc_and_lists_the_other_outlets(poll):
    forum = FakeForum()
    poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, _aged_state())
    _, content, _ = forum.created[0]
    parts = content.split("\n\n")
    assert parts[0].startswith("https://www.bbc.co.uk/news/articles/c9kgjj206nzpo?at_medium=RSS")
    assert parts[2].startswith("-# Also covered by: [Guardian](<https://www.theguardian.com/politics/2026/nov/07/")
    assert parts[3].startswith("-# Posted automatically from BBC News.")


def test_two_outlets_on_one_event_make_one_post_linking_the_preferred_outlet(poll, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 2)
    forum = FakeForum()
    state, summary = poll(forum, {"Water bills": dict(BIG, tag="UK Politics", why="Bills rise by £54 a year.")})
    water = [c for c in forum.created if "Water" in c[0]]
    assert len(water) == 1                                                        # Sky and the Independent: one post
    name, content, _ = water[0]
    assert name == "Water bills to rise 9% in April as Ofwat confirms increase"   # the linked outlet's headline
    assert content.split("\n\n") == [
        SKY_WATER,
        "Bills rise by £54 a year.",
        f"-# Also covered by: [Independent](<{INDY_WATER}>)",
        N.FOOTER.format(source="Sky News"),
    ]
    assert state["posted"][SKY_WATER]["thread_id"] == state["posted"][INDY_WATER]["thread_id"]
    rec = next(t for t in state["threads"] if t["url"] == SKY_WATER)
    assert rec["outlet"] == "sky" and set(rec["urls"]) == {SKY_WATER, INDY_WATER}


def test_a_story_is_never_posted_twice_through_another_outlet(poll):
    forum = FakeForum()
    state, _ = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, _aged_state())
    assert len(forum.created) == 1
    thread_id = state["posted"][BARNIER]["thread_id"]
    # Next poll the Independent runs it too.
    indy = _item("Barnier tells UK it cannot cherry pick from the EU single market",
                 "https://www.independent.co.uk/news/uk/politics/barnier-uk-cherry-pick-single-market-b3081100.html")
    later = dict(all_results(), independent_top=[indy])
    state, summary = poll(forum, {"Barnier": dict(BIG, tag="UK Politics")}, state, now=NOW + 600, results=later)
    assert len(forum.created) == 1 and summary["posted"] == []
    assert state["posted"][indy["url"]] == {"ts": NOW + 600, "thread_id": thread_id, "kind": "also covered"}


FUEL_BBC = ("Chancellor confirms fuel duty freeze in autumn budget statement",
            "https://www.bbc.co.uk/news/articles/cfuel1")
FUEL_GUARDIAN = ("Reeves keeps fuel duty frozen in budget, sparing drivers",
                 "https://www.theguardian.com/politics/2026/nov/07/fuel-duty")


def test_the_ai_settles_a_borderline_match_and_the_stories_merge(poll):
    bbc, guardian = _item(*FUEL_BBC), _item(*FUEL_GUARDIAN)
    sky = _item("Fuel duty freeze confirmed by chancellor in budget statement", "https://news.sky.com/story/fuel-1")
    results = {"bbc_top": [bbc], "sky_home": [sky], "guardian_politics": [guardian]}
    state = _aged_state(results)
    N.assign_clusters(state)
    assert outlets_of(state, bbc["url"]) == ["bbc", "sky"] and outlets_of(state, guardian["url"]) == ["guardian"]
    guardian_story = story_of(state, guardian["url"])
    forum, calls = FakeForum(), []
    verdict = dict(BIG, tag="UK Politics", why="Fuel duty stays at its current rate.", same_coverage=[guardian_story])
    state, summary = poll(forum, {"Chancellor": verdict}, state, results=results, calls=calls)
    # The AI was shown the Guardian article as a possible match, said it's the same event, and it joined the story.
    assert '"maybe_same_coverage": [{"id": "%s"' % guardian_story in calls[0]
    assert len(forum.created) == 1
    _, content, _ = forum.created[0]
    assert content.startswith(bbc["link"]) and "[Sky](<" in content and "[Guardian](<" in content
    assert outlets_of(state, guardian["url"]) == ["bbc", "guardian", "sky"]
    assert N.already_posted(state, guardian["url"])


def test_a_borderline_match_the_ai_rejects_stays_apart(poll):
    bbc, guardian = _item(*FUEL_BBC), _item(*FUEL_GUARDIAN)
    results = {"bbc_top": [bbc], "guardian_politics": [guardian]}
    forum, calls = FakeForum(), []
    state, _ = poll(forum, {"Chancellor": dict(BIG, tag="UK Politics", same_coverage=[])}, _aged_state(results),
                    results=results, calls=calls)
    # The BBC article alone (front page 2h: 4) is short of the bar of 5, but the Guardian near-match could have made
    # it 6, so the AI was asked. It said no: the stories stay apart, and the BBC one on its own isn't posted.
    assert len(calls) == 1 and '"maybe_same_coverage": [{"id"' in calls[0]
    assert story_of(state, bbc["url"]) != story_of(state, guardian["url"])
    assert forum.created == [] and not N.already_posted(state, guardian["url"])
    # It isn't asked again about the same near-match next poll.
    state, _ = poll(forum, {}, state, now=NOW + 600, results=results, calls=calls)
    assert len(calls) == 1


def test_an_update_can_come_from_another_outlet(poll):
    member = FakeThread(558, "Water bills going up 9%", "Ofwat says water bills will rise 9% in April")
    forum = FakeForum(threads=[member])
    later = {"sky_home": fixture("sky_politics.xml"), "independent_top": fixture("independent.xml")}
    state, _ = poll(forum, {"Water bills": dict(BIG, tag="UK Politics", same_story_post="558")}, _aged_state(later),
                    results=later)
    assert forum.created == []
    assert member.sent[0].startswith("**Update:** Water bills to rise 9% in April as Ofwat confirms increase "
                                     f"(Sky News)\n{SKY_WATER}")
    assert state["posted"][INDY_WATER]["thread_id"] == "558"


def test_status_shows_each_outlets_feeds():
    state = N.empty_state()
    state["feed_health"] = {"bbc_top": {"failures": 0}, "bbc_world": {"failures": 0},
                            "sky_home": {"failures": 2, "error": "HTTP 503"}, "sky_politics": {"failures": 0},
                            "guardian_politics": {"failures": 3, "error": "timeout"}}
    assert N.outlet_health_line(state, FEEDS) == "BBC ✅ · Sky ⚠️ 1/2 failing · Guardian ❌ · Independent ⏳"


def test_full_status_names_outlets_and_stories(monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_FEEDS", FEEDS)
    state = tracked()
    state["feed_health"] = {"sky_home": {"failures": 2, "error": "HTTP 503"}}
    state["clusters"][KRAKOW]["signal"] = 5
    text = N.status_text(dict(state, last_run=NOW), NOW)
    assert "Outlets: BBC ⏳ · Sky ❌" in text and "sky_home (2x: HTTP 503)" in text
    assert "What we know about Krakow mass shooting so far (BBC, Sky; signal 5)" in text
    assert "Tracking 9 articles in 5 stories." in text


def test_a_big_feed_is_read_to_the_end():
    class Content:
        def __init__(self, parts):
            self.parts = list(parts)

        async def read(self, n):
            return self.parts.pop(0)[:n] if self.parts else b""
    resp = SimpleNamespace(content=Content([b"<rss>", b"<channel>", b"</channel></rss>"]))
    assert asyncio.run(N._read_body(resp, 1000)) == b"<rss><channel></channel></rss>"
    resp = SimpleNamespace(content=Content([b"x" * 600, b"y" * 600]))
    assert len(asyncio.run(N._read_body(resp, 1000))) == 1001                     # over the cap: parse_feed refuses it


def test_mail_and_express_are_read_but_never_beat_neutral_outlets():
    import config
    assert config.NEWSFEED_OUTLETS["mail"][2] == "free" and config.NEWSFEED_OUTLETS["express"][2] == "free"
    order = config.NEWSFEED_MAIN_LINK_ORDER
    for neutral in ("bbc", "sky", "itv", "guardian", "independent"):
        assert order.index(neutral) < order.index("mail") < order.index("express") < order.index("telegraph")
    outlets = {o for _, o, _ in config.NEWSFEED_FEEDS.values()}
    assert {"mail", "express"} <= outlets


# ------------------------------------------------------------ multiple tags

MORE_TAGS = TAGS + ["Business & Economy", "Nations & Regions", "Education", "Environment", "Tech & Science"]


def test_a_verdict_can_carry_several_tags_primary_first():
    v = N.normalise_verdict({"importance": 8, "newsworthy": True, "tags": ["uk politics", "Business & Economy"]},
                            MORE_TAGS, [])
    assert v["tags"] == ["UK Politics", "Business & Economy"] and v["tag"] == "UK Politics"


def test_an_old_single_tag_answer_still_works():
    v = N.normalise_verdict({"importance": 8, "newsworthy": True, "tag": "world"}, MORE_TAGS, [])
    assert v["tags"] == ["World"] and v["tag"] == "World"
    assert N.normalise_verdict({"tags": "Sport"}, MORE_TAGS, [])["tags"] == ["Sport"]
    assert N.post_tags({"tag": "World"}) == ["World"]          # a verdict stored before tags were lists


def test_unknown_tags_are_dropped_deduped_and_capped():
    v = N.normalise_verdict({"tags": ["Made Up", "World", "world", "Megathread", "Sport", "Education",
                                      "Environment"]}, MORE_TAGS + [N.MEGATHREAD_TAG], [])
    assert v["tags"] == ["World", "Sport", "Education"]       # never Megathread, at most three
    v = N.normalise_verdict({"tags": ["Made Up"]}, MORE_TAGS, [])
    assert v["tags"] == [] and v["tag"] is None
    assert N.normalise_verdict({"tags": [], "tag": "Sport"}, MORE_TAGS, [])["tags"] == ["Sport"]


def test_the_sport_bar_applies_only_when_sport_is_the_primary_tag():
    th = N.Thresholds(min_signal=5, update_min_signal=4, min_importance=7, update_min_importance=5,
                      sport_min_importance=9)
    v = {"importance": 8, "newsworthy": True}
    assert N.decide(6, dict(v, tags=["Sport", "Business & Economy"], tag="Sport"), th)[0] == "skip"
    assert N.decide(6, dict(v, tags=["Business & Economy", "Sport"], tag="Business & Economy"), th)[0] == "new"
    assert N.decide(6, dict(v, tag="Sport"), th)[0] == "skip"   # an older stored verdict


def test_forum_tags_keep_order_and_the_megathread_within_discords_cap():
    forum = SimpleNamespace(available_tags=[SimpleNamespace(name=n) for n in MORE_TAGS + [N.MEGATHREAD_TAG]])

    def names(tags):
        return [t.name for t in tags]
    assert names(N._forum_tags(forum, ["Crime & Courts", "Nations & Regions"])) == ["Crime & Courts",
                                                                                     "Nations & Regions"]
    assert names(N._forum_tags(forum, ["World", "world", "Nope"])) == ["World"]
    many = ["World", "Sport", "Education", "Environment", "Tech & Science", N.MEGATHREAD_TAG]
    assert names(N._forum_tags(forum, many)) == ["World", "Sport", "Education", "Environment", N.MEGATHREAD_TAG]
    assert names(N._forum_tags(forum, ["Nope"])) == [MORE_TAGS[0]]   # the forum needs a tag


def test_the_prompt_defines_every_tag_and_asks_for_a_list():
    for name, _, _ in N.config.NEWSFEED_FORUM_TAGS:
        if name in (N.MEGATHREAD_TAG, N.GOOD_NEWS_TAG, N.HEAVY_TAG):
            continue
        assert f"  {name}: " in N.JUDGE_PROMPT and f"  {name}: " in N.RETAG_PROMPT
    assert '"tone": str' in N.JUDGE_PROMPT and '"tone": str' in N.RETAG_PROMPT
    assert '"tags": [str]' in N.JUDGE_PROMPT and "US Politics" not in N.JUDGE_PROMPT
    assert '"tag": exactly one' not in N.JUDGE_PROMPT


def test_a_post_gets_every_tag_and_the_megathread_and_records_them(poll):
    forum = FakeForum()
    forum.available_tags = [SimpleNamespace(name=n) for n in MORE_TAGS + [N.MEGATHREAD_TAG]]
    state, _ = poll(forum, {"Live updates": dict(BIG, tags=["World", "Environment"])}, _aged_state())
    _, _, tags = forum.created[0]
    assert tags == ["World", "Environment", "Megathread"]
    rec = state["threads"][0]
    assert rec["tags"] == ["World", "Environment"] and rec["tag"] == "World"
    assert N.load_engagement()[rec["id"]]["tags"] == ["World", "Environment"]


def test_excluded_topics_israel_palestine():
    from lib.features import newsfeed as nf
    assert nf.excluded_topic("Israeli strikes hit Gaza City") == "israeli"
    assert nf.excluded_topic("", "Pro-Palestinian march in London") == "palestinian"
    assert nf.excluded_topic("", "", "https://www.bbc.co.uk/news/articles/west-bank-settlers-123") == "west bank"
    assert nf.excluded_topic("Netanyahu speaks") == "netanyahu"
    assert nf.excluded_topic("Budget: Reeves raises income tax thresholds") is None
    assert nf.excluded_topic("Hamstrung council cuts bins") is None  # word boundary, not "hamas" inside a word
    assert nf.story_excluded([{"title": "UK economy grows"}, {"title": "x", "summary": "Hamas says talks stalled"}]) == "hamas"
    assert nf.story_excluded([{"title": "UK economy grows", "summary": "", "url": "https://x/y"}]) is None


# ------------------------------------------------------------ breaking fast lane, pins, staleness

def _fresh(outlet, url, minutes_ago=20, top=True, now=NOW):
    seen = now - minutes_ago * 60
    return {"outlet": outlet, "url": url, "published": seen, "first_seen": seen,
            "top_first": seen if top else None, "top_last": now if top else None}


def test_breaking_needs_a_fresh_story_carried_widely():
    bbc, sky = _fresh("bbc", "https://www.bbc.co.uk/news/articles/b1"), _fresh("sky", "https://news.sky.com/story/b1",
                                                                              top=False)
    assert N.is_breaking([bbc, sky], NOW, POLL)                                   # front page + a second outlet
    assert not N.is_breaking([bbc], NOW, POLL)                                    # one outlet alone
    old = [dict(e, published=NOW - 5 * 3600) for e in (bbc, sky)]
    assert not N.is_breaking(old, NOW, POLL)                                      # broke hours ago
    off_front = [dict(e, top_last=None) for e in (bbc, sky)]
    assert not N.is_breaking(off_front, NOW, POLL)
    three = off_front + [_fresh("guardian", "https://www.theguardian.com/uk-news/2026/nov/07/b1", top=False)]
    assert N.is_breaking(three, NOW, POLL)                                        # three outlets, no front page
    assert N.is_breaking([_fresh("bbc", LIVE, top=False)], NOW, POLL)             # a BBC live page


def test_decide_lets_a_breaking_story_in_on_the_lower_bar():
    th = N.Thresholds(min_signal=7, update_min_signal=5, min_importance=7, update_min_importance=5,
                      sport_min_importance=9, breaking_min_signal=4, breaking_min_importance=8)
    v = {"importance": 8, "newsworthy": True, "tags": ["UK Politics"], "tag": "UK Politics"}
    assert N.decide(4, v, th)[0] == "skip"                                        # not breaking: signal too low
    assert N.decide(4, v, th, breaking=True) == ("new", "importance 8 (breaking)")
    assert N.decide(4, dict(v, importance=7), th, breaking=True)[0] == "skip"     # fast lane needs 8+
    assert N.decide(3, v, th, breaking=True)[0] == "skip"                         # under the breaking bar
    assert N.decide(8, dict(v, importance=7), th, breaking=True)[0] == "new"      # strong anyway: the usual 7


def test_decide_drops_crime_cases_but_not_crime_policy(monkeypatch):
    import config
    th = N.Thresholds(min_signal=7, update_min_signal=5, min_importance=7, update_min_importance=5)
    v = {"importance": 8, "newsworthy": True, "tags": ["Crime & Courts"], "tag": "Crime & Courts"}
    assert N.decide(9, dict(v, crime_case=True), th) == ("skip", "a crime case")
    assert N.decide(9, dict(v, crime_case=False), th)[0] == "new"
    assert N.decide(9, dict(v, crime_case=True, same_story_thread="5"), th)[0] == "update"  # an open post still gets news
    # Judged before the question was asked: the tags decide.
    assert N.decide(9, v, th)[0] == "skip"
    assert N.decide(9, dict(v, tags=["Crime & Courts", "Nations & Regions"]), th)[0] == "skip"
    assert N.decide(9, dict(v, tags=["Tech & Science", "Crime & Courts"]), th)[0] == "new"
    monkeypatch.setattr(config, "NEWSFEED_SKIP_CRIME_CASES", False)
    assert N.decide(9, dict(v, crime_case=True), th)[0] == "new"


def _breaking_results(minutes_ago=15):
    bbc = _item("Prime minister resigns after confidence vote defeat", "https://www.bbc.co.uk/news/articles/pmres1")
    sky = _item("Prime minister resigns after losing confidence vote", "https://news.sky.com/story/pm-resigns-1")
    for e in (bbc, sky):
        e["published"] = NOW - minutes_ago * 60
    return {"bbc_top": [bbc], "sky_home": [sky]}, bbc


def test_a_breaking_story_posts_on_its_first_poll_and_is_pinned_for_a_while(poll, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 7)
    results, bbc = _breaking_results()
    forum, calls = FakeForum(), []
    state, summary = poll(forum, {"Prime minister": dict(BIG, importance=9, tag="UK Politics")},
                          results=results, calls=calls)
    assert len(forum.created) == 1 and summary["posted"]                          # signal 5, but breaking
    assert "breaking: first reported 15 min ago" in calls[0]
    thread = forum.threads[0]
    rec = state["threads"][0]
    assert thread.flags.pinned and rec["breaking"] and rec["importance"] == 9
    assert rec["pinned_until"] == NOW + N.config.NEWSFEED_BREAKING_PIN_HOURS * 3600
    asyncio.run(N.unpin_stale_pins(FakeClient(forum), state, NOW + 3600))
    assert thread.flags.pinned                                                    # still inside its pin time
    asyncio.run(N.unpin_stale_pins(FakeClient(forum), state, rec["pinned_until"] + 1))
    assert not thread.flags.pinned and not rec["pinned"]


def test_a_breaking_8_posts_without_a_pin_and_a_7_waits(poll, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 7)
    results, _ = _breaking_results()
    forum = FakeForum()
    poll(forum, {"Prime minister": dict(BIG, importance=7, tag="UK Politics")}, results=results)
    assert forum.created == []
    forum = FakeForum()
    poll(forum, {"Prime minister": dict(BIG, importance=8, tag="UK Politics")}, results=results)
    assert len(forum.created) == 1 and not forum.threads[0].flags.pinned


def test_a_breaking_pin_never_takes_a_mods_pin_but_replaces_vics_lower_one(poll, monkeypatch):
    monkeypatch.setattr(N.config, "NEWSFEED_MIN_SIGNAL", 7)
    results, _ = _breaking_results()
    mods = FakeThread(700, "Server rules for the news forum")
    mods.flags.pinned = True
    forum = FakeForum(threads=[mods])
    poll(forum, {"Prime minister": dict(BIG, importance=10, tag="UK Politics")}, results=results)
    assert mods.flags.pinned and not forum.threads[-1].flags.pinned

    vics = FakeThread(701, "Earlier breaking story")
    vics.flags.pinned = True
    forum = FakeForum(threads=[vics])
    state = N.empty_state()
    state["threads"] = [{"id": "701", "pinned": True, "pinned_until": NOW + 3600, "importance": 9, "created": NOW - 7200}]
    state, _ = poll(forum, {"Prime minister": dict(BIG, importance=9, tag="UK Politics")}, state, results=results)
    assert not vics.flags.pinned and forum.threads[-1].flags.pinned
    assert not state["threads"][0]["pinned"]


def test_a_stale_story_is_never_opened_as_a_new_post(poll):
    old = _item("Heat related deaths in England highest in a decade", "https://www.bbc.co.uk/news/articles/heat1")
    old["published"] = NOW - 6 * 86400
    sky = _item("Heat deaths in England highest for a decade, figures show", "https://news.sky.com/story/heat-1")
    results = {"bbc_top": [old], "sky_home": [sky]}
    forum = FakeForum()
    state, summary = poll(forum, {"Heat": dict(BIG, tag="World")}, _aged_state(results), results=results)
    assert forum.created == []
    assert ("Heat related deaths in England highest in a decade", "skip",
            f"stale (published over {N.config.NEWSFEED_STALE_HOURS}h ago)") in summary["decisions"]
    view = {"main": {"published": NOW - 3600}}
    assert not N.is_stale(view, NOW) and N.is_stale({"main": {"published": NOW - 13 * 3600}}, NOW)


@pytest.mark.parametrize("model,reasoning", [("gpt-4o", False), ("gpt-5.4-mini", True), ("gpt-5.5", True)])
def test_the_judge_model_is_one_config_line(monkeypatch, model, reasoning):
    import io
    import json as _json
    from contextlib import contextmanager
    from lib.features import chat_responder as cr
    sent = []

    @contextmanager
    def fake_urlopen(req, timeout, what=""):
        sent.append(_json.loads(req.data))
        yield io.BytesIO(_json.dumps({"choices": [{"message": {"content": '{"importance": 8}'}}],
                                      "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode())
    monkeypatch.setattr(cr, "_urlopen_with_retry", fake_urlopen)
    monkeypatch.setenv("OPENAI_TOKEN", "x")
    monkeypatch.setattr(N.config, "NEWSFEED_MODEL", model)
    assert N._openai_complete("sys", "{}") == ({"importance": 8}, 10, 5)
    body = sent[0]
    assert body["model"] == model
    if reasoning:   # GPT-5 models refuse max_tokens and a custom temperature
        assert "max_tokens" not in body and "temperature" not in body
        assert body["max_completion_tokens"] > 400 and body["reasoning_effort"] == "low"
    else:
        assert body["max_tokens"] == 400 and body["temperature"] == 0.2


# ------------------------------------------------------------ granular tags, tone tags, the forum sync and retagging

ALL_TAGS = [name for name, _, _ in N.config.NEWSFEED_FORUM_TAGS]


def test_the_forum_tag_set_fits_discord_and_keeps_megathread():
    assert len(ALL_TAGS) <= 20 and len(set(ALL_TAGS)) == len(ALL_TAGS)
    assert {N.MEGATHREAD_TAG, N.GOOD_NEWS_TAG, "AI", "World", "US", "Europe", "Middle East"} <= set(ALL_TAGS)
    assert N.HEAVY_TAG not in ALL_TAGS                       # Oggers dropped Heavy (25 Nov 2026)
    from lib.features import news_tags_jev as J
    topic = [t for t in ALL_TAGS if t not in (N.MEGATHREAD_TAG, N.GOOD_NEWS_TAG, N.HEAVY_TAG)]
    assert all(t in J.TAG_QUESTIONS for t in topic)          # Jev can set every topic tag


def test_forum_tag_payload_keeps_ids_of_surviving_tags():
    current = [{"id": "1", "name": "UK Politics", "moderated": False}, {"id": "2", "name": "Local"},
               {"id": "3", "name": "Megathread", "moderated": True}, {"id": "4", "name": "Old Name"}]
    spec = (("UK Politics", "🏛️", None), ("Renamed", "🆕", "Old Name"), ("Brand New", "✨", None),
            ("Megathread", "📌", None))
    out = N.forum_tag_payload(current, spec)
    assert [t.get("id") for t in out] == ["1", "4", None, "3"]                   # Local (2) is dropped
    assert out[1]["name"] == "Renamed" and out[3]["moderated"] is True
    assert len(N.forum_tag_payload(current)) == len(ALL_TAGS)
    with pytest.raises(ValueError):
        N.forum_tag_payload(current, tuple((f"t{i}", "x", None) for i in range(21)))


def test_world_never_goes_with_a_region_and_tone_tags_come_from_tone():
    v = N.normalise_verdict({"importance": 8, "newsworthy": True, "tags": ["Conflict & Defence", "World", "Europe",
                                                                           "Heavy"], "tone": "HEAVY"}, ALL_TAGS, [])
    assert v["tags"] == ["Conflict & Defence", "Europe"] and v["tone"] == "heavy"
    assert N.normalise_verdict({"tags": ["World"], "tone": "sad"}, ALL_TAGS, [])["tone"] == "neutral"
    from lib.features import news_tags_jev as J
    assert J.pick_tags({"World": 0.95, "US": 0.9, "Crime & Courts": 0.8}) == ["Crime & Courts", "US"]


def test_with_extra_tags_adds_tone_and_megathread_within_five():
    assert N.with_extra_tags(["Health"], "good", False, ALL_TAGS) == ["Health", "Good News"]
    assert N.with_extra_tags(["A", "B", "C", "D"], "good", True, ALL_TAGS) == ["A", "B", "C", "Good News", "Megathread"]
    assert N.with_extra_tags(["A"], "heavy", True, ALL_TAGS) == ["A", "Megathread"]   # no Heavy tag in the forum
    assert N.with_extra_tags(["Health"], "neutral", False, ALL_TAGS) == ["Health"]
    assert N.with_extra_tags(["Health"], "good", False, ["Health"]) == ["Health"]   # forum without the tone tags


def test_a_new_post_gets_its_tone_tag(poll):
    forum = FakeForum()
    forum.available_tags = [SimpleNamespace(name=n) for n in ALL_TAGS]
    poll(forum, {"Barnier": dict(BIG, tags=["UK & EU", "Europe"], tone="good")}, _aged_state())
    _, _, tags = forum.created[0]
    assert tags[-1] == "Good News" and "UK & EU" in tags


def test_retag_post_picks_topic_and_tone_and_keeps_the_megathread():
    def complete(system, payload):
        assert system == N.RETAG_PROMPT and '"title": "Quake kills 40 in Japan"' in payload
        return {"tags": ["World", "Environment", "Megathread"], "tone": "heavy"}, 1, 1
    tags = N.retag_post("Quake kills 40 in Japan", "https://bbc.co.uk/x", ALL_TAGS, ["World", "Megathread"],
                        complete=complete)
    assert tags == ["World", "Environment", "Megathread"]   # "heavy" tone, but the forum has no Heavy tag
    assert N.retag_post("x", "", ALL_TAGS, complete=lambda s, p: ({"tags": ["Nope"]}, 1, 1)) is None
    assert N.retag_post("x", "", ALL_TAGS, complete=lambda s, p: 1 / 0) is None


# ------------------------------------------------------------ outlets from all sides (25 Nov 2026)

def test_new_outlets_are_recognised_and_only_their_news_is_tracked():
    ok = {
        "https://www.dailymail.com/news/article-16320803/Two-charged-Anmer-Hall.html": "mail",
        "https://www.dailymail.co.uk/news/article-1/x.html": "mail",
        "https://www.express.co.uk/news/uk/2269208/half-grumpy-brits": "express",
        "https://www.mirror.co.uk/news/politics/andy-burnham-kemi-badenoch-tiktok-37913955": "mirror",
        "https://www.huffingtonpost.co.uk/entry/andy-burnham-kemi-badenoch_uk_6b06d1ede4b03d2283612ce8": "huffpost",
        "https://www.gbnews.com/news/shops-knives-licence-labour-crackdown": "gbnews",
        "https://www.gbnews.com/politics/politics-news-andy-burnham-brexit-reset": "gbnews",
        "https://www.thesun.co.uk/news/41141009/dad-daughter-jailed-canal-murder": "sun",
        "https://inews.co.uk/news/politics/burnham-eu-deal-4929000": "i",
        "https://www.telegraph.co.uk/business/2026/11/24/global-stocks-soar": "telegraph",
    }
    for url, outlet in ok.items():
        assert N.outlet_of(url) == outlet and N.is_postable_url(url), url
    for url in ("https://www.mirror.co.uk/sport/football/news/john-motson-eafc-27-game-37913976",
                "https://www.mirror.co.uk/in-pictures/gallery/beaver-moon-supermoon-full-moon-37913756",
                "https://www.mirror.co.uk/3am/celebrity-news/some-star-123",
                "https://www.thesun.co.uk/tvandshowbiz/41140000/some-star",
                "https://www.thesun.co.uk/sport/41140001/match",
                "https://www.gbnews.com/opinion/criminal-cover-up-conspiracy-nuclear-test-veterans",
                "https://www.gbnews.com/shows/some-show/clip",
                "https://www.gbnews.com/news/video/some-clip",
                "https://inews.co.uk/inews-lifestyle/stay-with-dog-third-young-people-virgins-4929527",
                "https://inews.co.uk/opinion/some-column-4929000",
                "https://www.dailymail.com/tvshowbiz/article-1/star.html",
                "https://www.dailymail.co.uk/sport/football/article-1/x.html"):
        assert not N.is_postable_url(url), url


def test_tabloids_and_partisan_sites_count_half_towards_the_signal():
    assert N.outlet_points({"bbc"}) == 0
    assert N.outlet_points({"bbc", "guardian", "sky"}) == 4                      # as before: +2 each beyond the first
    assert N.outlet_points({"bbc", "sun", "mail"}) == 2                          # tabloids +1 each
    assert N.outlet_points({"mail", "sun"}) == 1
    many = [{"outlet": o, "url": f"https://x/{o}"} for o in ("bbc", "sun", "mail", "mirror", "express", "gbnews")]
    assert N.signal_score(many, NOW, POLL) == (5, ["6 outlets"])
    every = [{"outlet": o, "url": f"https://x/{o}"} for o in N.config.NEWSFEED_OUTLETS]
    assert N.signal_score(every, NOW, POLL)[0] == 6                               # still capped at +6


def test_breaking_counts_main_outlets_fully_and_tabloids_half():
    fresh = [_fresh("bbc", "https://www.bbc.co.uk/news/articles/b1", top=False),
             _fresh("sun", "https://www.thesun.co.uk/news/1/b1", top=False),
             _fresh("mail", "https://www.dailymail.co.uk/news/article-1/b1.html", top=False)]
    assert not N.is_breaking(fresh, NOW, POLL)                  # BBC + two tabloids: 2 points, not 3 outlets' worth
    assert N.is_breaking(fresh + [_fresh("mirror", "https://www.mirror.co.uk/news/b1", top=False),
                                  _fresh("express", "https://www.express.co.uk/news/uk/1/b1", top=False)], NOW, POLL)
    front = [dict(fresh[0], top_last=NOW, top_first=NOW - 600), fresh[1]]
    assert not N.is_breaking(front, NOW, POLL)                  # front page + one tabloid isn't enough
    assert N.is_breaking(front + [fresh[2]], NOW, POLL)         # front page + two tabloids is


def test_main_link_prefers_neutral_outlets_then_tabloids_then_the_telegraph():
    order = N.config.NEWSFEED_MAIN_LINK_ORDER
    assert order[:4] == ("bbc", "sky", "itv", "i") and order[-1] == "telegraph"
    assert set(order) == set(N.config.NEWSFEED_OUTLETS)
    urls = {"telegraph": "https://www.telegraph.co.uk/news/2026/11/25/x", "gbnews": "https://www.gbnews.com/news/x",
            "mirror": "https://www.mirror.co.uk/news/uk-news/x-1", "i": "https://inews.co.uk/news/x-1"}
    entries = [{"outlet": o, "url": u} for o, u in urls.items()]
    assert N.main_entry(entries)["outlet"] == "i"
    assert N.main_entry([e for e in entries if e["outlet"] != "i"])["outlet"] == "mirror"
    assert N.main_entry([e for e in entries if e["outlet"] == "telegraph"])["outlet"] == "telegraph"
    for name, (_, outlet, kind) in N.config.NEWSFEED_FEEDS.items():
        assert outlet in N.config.NEWSFEED_OUTLETS and kind in ("top", "section"), name


def test_member_post_tags_keeps_theirs_and_adds_jev():
    assert N.member_post_tags(["UK Politics"], ["Cost of Living", "UK Politics"], "neutral", ALL_TAGS) == \
        ["UK Politics", "Cost of Living"]
    assert N.member_post_tags([], ["Health"], "good", ALL_TAGS) == ["Health", "Good News"]


def test_member_post_tags_good_news_only_from_a_good_tone_and_never_dropped():
    assert N.member_post_tags(["Health"], ["Health"], "heavy", ALL_TAGS) is None
    assert N.member_post_tags(["Good News"], ["Crime & Courts"], "heavy", ALL_TAGS) == ["Good News", "Crime & Courts"]


def test_member_post_tags_within_five_and_none_when_nothing_new():
    own = ["A", "B", "C", "D", "E"]
    assert N.member_post_tags(own, ["Health"], "good", ALL_TAGS + own) is None
    assert N.member_post_tags(["A", "B", "C", "D"], ["Health", "World"], "good", ALL_TAGS + ["A", "B", "C", "D"]) == \
        ["A", "B", "C", "D", "Health"]
    assert N.member_post_tags(["Health"], ["Not A Tag", "Megathread"], "neutral", ALL_TAGS) is None


def test_tag_member_post_tags_a_member_post_and_skips_vics(monkeypatch):
    import config
    from lib.features import news_tags_jev
    from types import SimpleNamespace as NS

    class Tag(NS):
        pass
    tags = [Tag(name=n) for n in ALL_TAGS]
    forum = NS(available_tags=tags)
    edits = []

    async def fake_jev(title, summary, outlet, names):
        assert "bakery" in summary and outlet == "BBC News"
        return ["Nations & Regions"], {"Good News": 0.9}

    async def fetch(_):
        return NS(content="look https://bbc.co.uk/x", embeds=[NS(title="Bank becomes bakery", description="",
                                                                    provider=NS(name="BBC News"))])

    async def edit(**kw):
        edits.append([t.name for t in kw["applied_tags"]])

    async def nolog(*a, **k):
        pass
    monkeypatch.setattr(news_tags_jev, "jev_tags", fake_jev)
    monkeypatch.setattr(N, "MEMBER_POST_WAIT_SECONDS", 0)
    monkeypatch.setattr(N, "_log", nolog)
    monkeypatch.setattr(config, "NEWSFEED_MEMBER_JEV_TAGS", True, raising=False)
    monkeypatch.setattr(config, "NEWSFEED_JEV_TAGS", True)

    def thread(owner_id):
        return NS(id=5, parent_id=config.NEWSFEED_FORUM_ID, owner_id=owner_id, owner=NS(bot=False), parent=forum,
                  name="Our bank is a bakery now", applied_tags=[t for t in tags if t.name == "Health"],
                  fetch_message=fetch, edit=edit)
    client = NS(user=NS(id=1))
    asyncio.run(N.tag_member_post(client, thread(1)))
    assert edits == []
    asyncio.run(N.tag_member_post(client, thread(2)))
    assert edits == [["Health", "Nations & Regions", "Good News"]]


def test_disputed_tags_only_low_scores_jev_has_a_question_for():
    from lib.features.news_tag_disputes import disputed_tags
    probs = {"Good News": 0.05, "Health": 0.15, "Crime & Courts": 0.9}
    assert disputed_tags(["Crime & Courts", "Good News", "Health", "Megathread"], probs, below=0.2) == \
        [("Good News", 0.05), ("Health", 0.15)]
    assert disputed_tags(["Health"], None) == []


def test_dispute_card_pings_and_has_remove_and_keep_buttons():
    from types import SimpleNamespace as NS
    from lib.features.news_tag_disputes import card_body
    body = card_body(NS(id=7, name="Grim story"), 9, [("Good News", 0.03)], ["Crime & Courts"], {"Good News": 55}, 42)
    text = body["components"][0]["components"][0]["content"]
    assert "<@42>" in text and "<@9>" in text and "**Good News** at 0.03" in text and "Crime & Courts" in text
    ids = [b["custom_id"] for b in body["components"][0]["components"][1]["components"]]
    assert ids == ["njt:rm:7:55", "njt:keep:7:0"] and body["allowed_mentions"] == {"users": ["42"]}


def test_tag_member_post_posts_a_dispute_card(monkeypatch):
    import config
    from lib.features import news_tags_jev, news_tag_disputes
    from types import SimpleNamespace as NS
    tags = [NS(name=n, id=i) for i, n in enumerate(ALL_TAGS)]
    cards = []

    async def fake_jev(title, summary, outlet, names):
        return ["Crime & Courts"], {"Good News": 0.02, "Crime & Courts": 0.95}

    async def fetch(_):
        return NS(content="sad", embeds=[])

    async def edit(**kw):
        pass

    async def nolog(*a, **k):
        pass

    async def post(client, thread, disputes, added, own, probs):
        assert own == ["Good News"] and probs["Crime & Courts"] == 0.95
        cards.append((disputes, added))
    monkeypatch.setattr(news_tags_jev, "jev_tags", fake_jev)
    monkeypatch.setattr(news_tag_disputes, "post_dispute", post)
    monkeypatch.setattr(N, "MEMBER_POST_WAIT_SECONDS", 0)
    monkeypatch.setattr(N, "_log", nolog)
    monkeypatch.setattr(config, "NEWSFEED_MEMBER_JEV_TAGS", True, raising=False)
    monkeypatch.setattr(config, "NEWSFEED_JEV_TAGS", True)
    th = NS(id=5, parent_id=config.NEWSFEED_FORUM_ID, owner_id=2, owner=NS(bot=False), parent=NS(available_tags=tags),
            name="x", applied_tags=[t for t in tags if t.name == "Good News"], fetch_message=fetch, edit=edit)
    asyncio.run(N.tag_member_post(NS(user=NS(id=1)), th))
    assert cards == [([("Good News", 0.02)], ["Crime & Courts"])]


def test_right_tags_are_the_good_ones_or_the_best_guess():
    from lib.features.news_tag_disputes import right_tags
    probs = {"World": 0.1, "Health": 0.45, "US": 0.35, "Good News": 0.5, "Crime & Courts": 0.8}
    bad = [("World", 0.1)]
    assert right_tags(["World"], probs, bad, ["Crime & Courts"]) == (["Crime & Courts"], None)
    assert right_tags(["World", "Health", "Megathread"], probs, bad, []) == (["Health"], None)
    probs.pop("Crime & Courts")
    assert right_tags(["World", "Megathread"], probs, bad, []) == ([], "Health")  # never the tone tag
    assert right_tags(["World"], {"World": 0.16, "Europe": 0.03}, bad, []) == ([], None)


def _dispute_cards(own, probs, added=()):
    from types import SimpleNamespace as NS
    from lib.features.news_tag_disputes import disputed_tags, post_dispute
    sent = []

    async def request(route, json):
        sent.append(json)
    big = 1568698404060536900
    th = NS(id=1587993134087016649, name="x", owner_id=2,
            parent=NS(available_tags=[NS(name=n, id=big + i) for i, n in enumerate(ALL_TAGS)]))
    asyncio.run(post_dispute(NS(http=NS(request=request)), th, disputed_tags(own, probs, 0.2), list(added), own, probs))
    return [(c["components"][0]["components"][0]["content"], c["components"][0]["components"][1]["components"])
            for c in sent]


def test_dispute_card_says_what_the_tags_should_be():
    (text, buttons), = _dispute_cards(["World"], {"World": 0.05, "Health": 0.9}, ["Health"])
    assert "It should be **Health**." in text and [b["label"] for b in buttons] == ["Remove World", "Keep as is"]
    (text, buttons), = _dispute_cards(["World"], {"World": 0.05, "Health": 0.45})
    assert "It should be **Health** (0.45)." in text
    assert [b["label"] for b in buttons] == ["Swap World for Health", "Keep as is"]
    assert all(len(b["custom_id"]) <= 100 for b in buttons)
    assert _dispute_cards(["World"], {"World": 0.05, "Health": 0.1}) == []  # nothing to swap in, nothing to decide


def test_dispute_swap_id_fits_with_three_tags():
    probs = {"World": 0.05, "Good News": 0.01, "UK Politics": 0.02, "Health": 0.45}
    (_, buttons), = _dispute_cards(["World", "Good News", "UK Politics"], probs)
    assert buttons[0]["custom_id"].startswith("njt:swap:") and len(buttons[0]["custom_id"]) <= 100
    assert len(buttons[0]["label"]) <= 80


def test_dispute_swap_button_puts_the_new_tag_on_and_takes_the_old_one_off():
    from types import SimpleNamespace as NS
    from lib.features.news_tag_disputes import TagDisputeButton
    (_, buttons), = _dispute_cards(["World"], {"World": 0.05, "Health": 0.45})
    cid = buttons[0]["custom_id"]
    match = TagDisputeButton.__discord_ui_compiled_template__.fullmatch(cid)
    tags = {n: NS(name=n, id=1568698404060536900 + i) for i, n in enumerate(ALL_TAGS)}
    edits, notes = [], []

    async def edit(applied_tags, reason):
        edits.append([t.name for t in applied_tags])

    async def nothing(*a, **k):
        pass

    async def send(text, **k):
        notes.append(text)
    th = NS(applied_tags=[tags["World"], tags["UK Politics"]], parent=NS(available_tags=list(tags.values())), edit=edit)
    inter = NS(user=NS(id=404634271861571584, mention="<@1>"), response=NS(defer=nothing), followup=NS(send=send),
               message=None, client=NS(get_channel=lambda i: th), edit_original_response=nothing)

    async def go():
        button = await TagDisputeButton.from_custom_id(inter, NS(label="x"), match)
        assert button.custom_id == cid
        await button.callback(inter)
    asyncio.run(go())
    assert edits == [["UK Politics", "Health"]] and "swapped **World** for **Health**" in notes[0]


# ------------------------------------------------------------ one post per running story

def _grouper(home, judged):
    """A stand-in AI: `home` answers the running-story question, `judged` is the verdict on every Barnier story."""
    asked = []

    def complete(system, payload):
        if system == N.GROUP_PROMPT:
            asked.append(json.loads(payload))
            if isinstance(home, Exception):
                raise home
            return {"story": "UK and EU talks", "part_of_post": home, "reason": "same talks"}, 1, 1
        if system == N.NAME_PROMPT:
            complete.named.append(json.loads(payload)["headlines"])
            return {"name": "UK and EU talks."}, 1, 1
        if "Barnier" in payload.split('"covered_by"')[0]:
            return judged, 1, 1
        return {"importance": 2, "newsworthy": False, "tag": "World", "same_story_post": None}, 1, 1
    complete.asked, complete.named = asked, []
    return complete


def _own_post(tid=700, title="Ministers fly out for summit", **rec):
    """One of Vic's posts, sharing no words with the Barnier story, and its state record."""
    thread = FakeThread(tid, title, "", created=NOW - 3 * 3600)
    thread.applied_tags = [SimpleNamespace(name="UK Politics")]
    return thread, dict({"id": str(tid), "title": title, "summary": "", "url": f"https://x.test/{tid}",
                         "urls": [f"https://x.test/{tid}"], "created": NOW - 3 * 3600, "last_update": None,
                         "updates": 0, "importance": 8}, **rec)


def test_a_running_story_gets_an_update_even_with_no_words_in_common(poll, monkeypatch):
    monkeypatch.setattr(N, "fetch_feeds", _fixture_feeds)
    thread, rec = _own_post()
    forum, state = FakeForum(threads=[thread]), _aged_state()
    state["threads"].append(rec)
    ai = _grouper("700", dict(BIG, tag="UK Politics"))
    summary = asyncio.run(N.run_once(FakeClient(forum), state, now=NOW, judge=ai))
    assert forum.created == [] and len(thread.sent) == 1 and "Barnier" in thread.sent[0]
    assert summary["updated"] and state["posted"][BARNIER]["thread_id"] == "700"
    assert ai.asked[0]["open_posts"][0]["id"] == "700"


async def _fixture_feeds(state, now, feeds=None):
    return all_results()


def test_an_unrelated_story_still_opens_its_own_post_and_is_only_asked_about_once(poll, monkeypatch):
    monkeypatch.setattr(N, "fetch_feeds", _fixture_feeds)
    monkeypatch.setattr(N.config, "NEWSFEED_MAX_NEW_PER_RUN", 0)              # held back, so it comes round again
    thread, rec = _own_post()
    forum, state = FakeForum(threads=[thread]), _aged_state()
    state["threads"].append(rec)
    ai = _grouper(None, dict(BIG, tag="UK Politics"))
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW, judge=ai))
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW + 600, judge=ai))
    assert len(ai.asked) == 1 and thread.sent == []
    monkeypatch.setattr(N.config, "NEWSFEED_MAX_NEW_PER_RUN", 2)
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW + 1200, judge=ai))
    assert len(forum.created) == 1 and len(ai.asked) == 1


def test_if_the_running_story_check_fails_nothing_is_posted_until_it_works(poll, monkeypatch):
    monkeypatch.setattr(N, "fetch_feeds", _fixture_feeds)
    thread, rec = _own_post()
    forum, state = FakeForum(threads=[thread]), _aged_state()
    state["threads"].append(rec)
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW,
                           judge=_grouper(RuntimeError("down"), dict(BIG, tag="UK Politics"))))
    assert forum.created == [] and thread.sent == []
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW + 600,
                           judge=_grouper(None, dict(BIG, tag="UK Politics"))))
    assert len(forum.created) == 1


def test_a_post_that_keeps_being_updated_becomes_a_pinned_megathread(poll, monkeypatch):
    monkeypatch.setattr(N, "fetch_feeds", _fixture_feeds)
    thread, rec = _own_post(updates=N.config.NEWSFEED_MEGATHREAD_AFTER_UPDATES - 1)
    forum, state = FakeForum(threads=[thread]), _aged_state()
    state["threads"].append(rec)
    ai = _grouper("700", dict(BIG, tag="UK Politics"))
    asyncio.run(N.run_once(FakeClient(forum), state, now=NOW, judge=ai))
    assert [e["name"] for e in thread.edits if "name" in e] == ["UK and EU talks"]                # not its first headline
    assert ai.named[0][0] == "Ministers fly out for summit" and "Barnier" in ai.named[0][-1]
    assert rec["title"] == "UK and EU talks" and "Ministers fly out" in rec["summary"]            # still matches on both
    tagged = next(e for e in thread.edits if "applied_tags" in e)
    assert [t.name for t in tagged["applied_tags"]] == ["UK Politics", N.MEGATHREAD_TAG]
    assert thread.flags.pinned and rec["pinned_until"] == NOW + N.config.NEWSFEED_MEGATHREAD_PIN_HOURS * 3600


def test_a_post_stays_open_while_its_story_moves(poll):
    days = N.config.NEWSFEED_MATCH_DAYS
    old = {"created": NOW - (days + 4) * 86400}
    thread, rec = _own_post(**old, last_update=NOW - 86400)
    quiet, quiet_rec = _own_post(701, "Something else", **old)
    folded, folded_rec = _own_post(702, "Third", merged_into="700")
    for t in (thread, quiet):
        t.created_at = datetime.fromtimestamp(old["created"], timezone.utc)
    forum, state = FakeForum(threads=[thread, quiet, folded]), N.empty_state()
    state["threads"] = [rec, quiet_rec, folded_rec]
    pool = asyncio.run(N.build_thread_pool(FakeClient(forum), forum, state, NOW))
    assert [t["id"] for t in pool] == ["700"]                                 # not the quiet one, nor the folded one
    assert "https://x.test/702" in pool[0]["urls"]                            # whose links count as this one's
    N.prune(state, NOW + 5 * 86400)
    assert "700" in {t["id"] for t in state["threads"]}


def test_the_busiest_post_is_offered_first():
    posts = [{"id": "a", "messages": 2, "created": 1}, {"id": "b", "messages": 151, "created": 5}, {"id": "c", "created": 0}]
    assert [t["id"] for t in N.grouping_order(posts)] == ["b", "a", "c"]
    assert [t["id"] for t in N.grouping_order(posts, 1)] == ["b"]


def test_a_live_round_up_is_grouped_by_its_headline_alone():
    entry = {"title": "Minister on birth rates - UK politics live", "summary": "Also today: drone limits at bases",
             "url": "https://www.theguardian.com/politics/live/2026/dec/24/x"}
    assert json.loads(N.group_payload(entry, []))["story"]["summary"] == ""
    assert json.loads(N.group_payload({"title": "Drones", "summary": "limits"}, []))["story"]["summary"] == "limits"


def test_a_running_story_keeps_its_headline_when_the_name_is_unusable():
    assert asyncio.run(N.name_running_story(["a"], lambda s, p: ({"name": ""}, 1, 1))) is None
    assert asyncio.run(N.name_running_story(["a"], lambda s, p: ({"name": "x" * 90}, 1, 1))) is None
    assert asyncio.run(N.name_running_story(["a"], lambda s, p: ["junk"])) is None
