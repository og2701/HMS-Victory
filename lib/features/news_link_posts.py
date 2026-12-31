"""A member's news forum post titled with a bare link is replaced by one of Vic's: the article's headline as the title,
the link, whatever the member wrote, and "Submitted by" with a ping. The member's post is then deleted (the news delete
log keeps a copy). Hadidas, 31 Dec 2026.

Discord cuts titles at 100 characters, which most article links are over, so the rest of a cut link is looked for in the
post, the news feed's stories, then the site's own section and front pages.

Anything doubtful leaves the member's post as it was: no readable headline, a cut link that can't be completed, somebody
already replying, or any error on the way."""

from __future__ import annotations

import asyncio
import html
import ipaddress
import logging
import re
import socket
from typing import Any, Iterable, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import config
from lib.features import newsfeed as nf

logger = logging.getLogger(__name__)

MESSAGE_LIMIT = 2000
MAX_PAGE_BYTES = 3 * 1024 * 1024   # Tom's Hardware's front page is 1.8 MB
MAX_REDIRECTS = 4
PAGE_TIMEOUT = 15

_LINK_TITLE_RE = re.compile(r"<?((?:https?://|www\.)[^\s<>]+|(?:[a-z0-9-]+\.)+[a-z]{2,}/[^\s<>]+)>?", re.I)
_URL_RE = re.compile(r"https?://[^\s<>]+")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_RE = re.compile(r"<meta\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", re.I)
_ATTR_RE = re.compile(r"([a-z:_-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.I)
_NOT_A_HEADLINE_RE = re.compile(
    r"just a moment|access denied|attention required|are you a robot|verify you are human|captcha|"
    r"(?:page )?not found|\b40[34]\b|forbidden|subscribe to read|log ?in|sign in|error", re.I)


def title_link(title: Optional[str]) -> Optional[str]:
    """The link when a post's title is nothing but one, with https:// put on if it's missing; otherwise None."""
    match = _LINK_TITLE_RE.fullmatch((title or "").strip())
    if not match:
        return None
    link = match.group(1)
    return link if re.match(r"https?://", link, re.I) else "https://" + link


def _bare(url: str) -> str:
    return re.sub(r"^https?://(?:www\.)?", "", url, flags=re.I).rstrip("/")


def full_link(title: str, content: str) -> Optional[str]:
    """The article's whole link: the one in the post that the title is the start of, or the title's own. None when the
    title is at Discord's limit, so probably cut off, and the post doesn't have the rest."""
    link = title_link(title)
    if not link:
        return None
    for url in _URL_RE.findall(content or ""):
        if _bare(url).startswith(_bare(link)):
            return url
    return link if len(title.strip()) < nf.TITLE_LIMIT else None


def own_words(content: str, link: str) -> str:
    """What the member wrote, without the link itself."""
    out = _URL_RE.sub(lambda m: "" if _bare(m.group(0)) == _bare(link) else m.group(0), content or "")
    return re.sub(r"\n{3,}", "\n\n", out.replace("<>", "")).strip()


def post_body(link: str, words: str, author_id: int) -> str:
    parts = [link]
    if words:
        parts.append("\n".join(f"> {line}" for line in words.splitlines()))
    parts.append(f"Submitted by <@{author_id}>")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- the headline

def page_headline(page: str) -> Optional[str]:
    """The headline in an article page's HTML: its share title, or its <title> without the site's name on the end."""
    meta = {}
    for tag in _META_RE.findall(page):
        attrs = {k.lower(): (a or b) for k, a, b in _ATTR_RE.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and attrs.get("content"):
            meta.setdefault(key, attrs["content"])
    found = _TITLE_RE.search(page)
    raw = meta.get("og:title") or meta.get("twitter:title") or (found.group(1) if found else "")
    return tidy_headline(raw, meta.get("og:site_name", ""))


def tidy_headline(raw: str, site: str = "") -> Optional[str]:
    text = nf.clean_text(html.unescape(nf.strip_html(raw)), 300)
    site = html.unescape(site or "").strip()
    if site:
        text = re.sub(rf"\s+[|\-–—]\s+{re.escape(site)}\s*$", "", text, flags=re.I)
    if len(text) < 12 or " " not in text or title_link(text):
        return None
    if len(text) < 60 and _NOT_A_HEADLINE_RE.match(text):
        return None
    return text


def embed_headline(embeds: Iterable[Any], link: str) -> Optional[str]:
    """The headline from Discord's own preview of this link, when the member's post has one."""
    for embed in embeds or []:
        if _bare(getattr(embed, "url", None) or "") == _bare(link):
            found = tidy_headline(getattr(embed, "title", None) or "",
                                  getattr(getattr(embed, "provider", None), "name", None) or "")
            if found:
                return found
    return None


def _public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def fetchable(url: str) -> bool:
    """A normal web address by name. A member chose this link, so an IP address, a login or an odd port is refused."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or port not in (None, 80, 443) or parts.username or "." not in host:
        return False
    return bool(re.search(r"\.[a-z][a-z0-9-]*$", host, re.I))


def _public_resolver():
    """Looks names up as usual but only hands back public addresses, so a link can't reach the bot's own network."""
    from aiohttp import ThreadedResolver

    class PublicResolver(ThreadedResolver):
        async def resolve(self, host, port=0, family=socket.AF_INET):
            found = [r for r in await super().resolve(host, port, family) if _public_ip(r["host"])]
            if not found:
                raise OSError(f"{host} has no public address")
            return found
    return PublicResolver()


async def fetch_page(link: str) -> Tuple[str, str]:
    """(where it ended up, the page's HTML), or ("", "") when it isn't a page the bot may or can read."""
    import aiohttp
    url = link
    connector = aiohttp.TCPConnector(resolver=_public_resolver())
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=PAGE_TIMEOUT), connector=connector,
                                     headers={"User-Agent": nf.USER_AGENT, "Accept": "text/html"}) as session:
        for _ in range(MAX_REDIRECTS + 1):
            if not fetchable(url):
                break
            async with session.get(url, allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, resp.headers.get("Location", ""))
                    continue
                if resp.status != 200 or "html" not in resp.headers.get("Content-Type", ""):
                    break
                data = await nf._read_body(resp, MAX_PAGE_BYTES)
                return url, data.decode(resp.charset or "utf-8", errors="replace")
    return "", ""


async def fetch_headline(link: str) -> Optional[str]:
    url, page = await fetch_page(link)
    if not page or nf.is_site_root(url):  # a dead article sent to the front page
        return None
    return page_headline(page)


# ---------------------------------------------------------------- a link cut off by the title limit

def links_starting(cut: str, page: str) -> List[str]:
    """Every article link in a page that carries on from the cut one, without tracking or anchors."""
    parts = urlsplit(cut)
    found = re.findall(re.escape(parts.path) + r"[^\s\"'<>()\\?#&]*", page.replace("\\/", "/"))
    return sorted({f"{parts.scheme}://{parts.netloc}{path.rstrip('/')}" for path in found})


async def complete_link(cut: str) -> Optional[str]:
    """The whole link for one Discord cut off, when exactly one article fits. Never a guess between two."""
    parts = urlsplit(cut)
    if parts.query and not re.search(r"\.(?:php|aspx?|cfm)$", parts.path):
        return cut.split("?")[0]  # only the tracking on the end was cut
    if len(parts.path) < 25:  # too little to tell articles apart
        return None
    stories = (await asyncio.to_thread(nf.load_state))["stories"]
    known = [url for url in stories if _bare(url).startswith(_bare(cut))]
    if known:
        return known[0] if len(known) == 1 else None
    site = f"{parts.scheme}://{parts.netloc}"
    for path in dict.fromkeys((parts.path[:parts.path.rfind("/") + 1], "/")):
        try:
            _, page = await fetch_page(site + path)
        except Exception as e:
            logger.info("[NEWSFEED] could not look for a cut link on %s: %s", site + path, e or type(e).__name__)
            continue
        found = links_starting(cut, page)
        if found:
            return found[0] if len(found) == 1 else None
    return None


# ---------------------------------------------------------------- finding the headline

def feed_headline(link: str) -> Optional[str]:
    """The headline the news feed already has for this article. Sky blocks both the page fetch and Discord's preview."""
    entry = nf.load_state()["stories"].get(nf.normalise_url(link)) or {}
    return tidy_headline(entry.get("title", ""))


async def preview_headline(client, link: str) -> Optional[str]:
    """The headline from Discord's preview, by posting the link in the log channel for a few seconds. Some outlets that
    turn the bot away (the Telegraph) let Discord in."""
    import discord
    channel = client.get_channel(config.NEWSFEED_LOG_CHANNEL_ID)
    if channel is None:
        return None
    message = await channel.send(link, allowed_mentions=discord.AllowedMentions.none())
    try:
        await asyncio.sleep(nf.MEMBER_POST_WAIT_SECONDS)
        shown = await channel.fetch_message(message.id)
        return next((t for e in shown.embeds if (t := tidy_headline(
            e.title or "", getattr(e.provider, "name", None) or ""))), None)
    finally:
        await message.delete()


async def headline_for(client, link: str, embeds: Iterable[Any]) -> Optional[str]:
    found = embed_headline(embeds, link)
    if found:
        return found
    for look in (lambda: asyncio.to_thread(feed_headline, link), lambda: fetch_headline(link),
                 lambda: preview_headline(client, link)):
        try:
            found = await look()
        except Exception as e:
            logger.info("[NEWSFEED] no headline for %s: %s", link, e or type(e).__name__)
            continue
        if found:
            return found
    return None


# ---------------------------------------------------------------- the swap

async def _has_replies(thread) -> bool:
    async for message in thread.history(limit=5):
        if message.id != thread.id:
            return True
    return False


async def replace_link_post(client, thread) -> Tuple[Optional[Any], Optional[int]]:
    """(Vic's post, the member's id) once the member's is swapped, or (None, None) when it's left alone."""
    nothing = (None, None)
    if not getattr(config, "NEWSFEED_REPOST_LINK_TITLES", False):
        return nothing
    if getattr(thread, "parent_id", None) != config.NEWSFEED_FORUM_ID or not title_link(thread.name):
        return nothing
    me = getattr(getattr(client, "user", None), "id", None)
    if thread.owner_id == me or getattr(getattr(thread, "owner", None), "bot", False):
        return nothing
    import discord
    new = None
    try:
        await asyncio.sleep(nf.MEMBER_POST_WAIT_SECONDS)
        message = await thread.fetch_message(thread.id)
        link = full_link(thread.name, message.content) or await complete_link(title_link(thread.name))
        headline = await headline_for(client, link, message.embeds) if link else None
        body = post_body(link, own_words(message.content, link), thread.owner_id) if headline else ""
        why = ("the link in its title is cut off" if not link else "no readable headline" if not headline
               else "too long to quote" if len(body) > MESSAGE_LIMIT
               else "it already has replies" if await _has_replies(thread) else "")
        if why:
            await nf._log(client, f"left member post <#{thread.id}> titled with a link: {why}")
            return nothing
        files: List[Any] = [await a.to_file(spoiler=a.is_spoiler()) for a in message.attachments]
        from lib.features.news_subscriptions import subscribe_view
        extra = {"files": files} if files else {}
        created = await thread.parent.create_thread(
            name=nf.trim_title(headline), content=body, applied_tags=list(thread.applied_tags),
            reason="Reposting a member's link post", view=subscribe_view(),
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, replied_user=False,
                                                     users=[discord.Object(thread.owner_id)]), **extra)
        new = created.thread
        await thread.delete(reason=f"Reposted by Vic with its headline: {new.id}")
    except Exception:
        logger.warning("[NEWSFEED] could not repost link post %s", getattr(thread, "id", "?"), exc_info=True)
        if new is not None:  # the member's post is still there, so don't leave two
            try:
                await new.delete(reason="The member's post could not be removed")
            except Exception:
                logger.warning("[NEWSFEED] could not remove the copy %s", new.id, exc_info=True)
        return nothing
    try:
        await nf._log(client, f"reposted a member's link post as <#{new.id}> \"{nf.trim_title(headline)}\"")
    except Exception:
        logger.debug("[NEWSFEED] could not log a repost", exc_info=True)
    return new, thread.owner_id
