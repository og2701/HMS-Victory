"""The advent calendar in the activity (/advent): the routes behind the page's 3D calendar.

Everything is decided here, by lib/features/advent.py: which window is open, the prize, what's behind
the door, the gift, the badge. The page only draws what these return and asks to open or give; it never
rolls a prize or keeps the truth itself.

  GET  /advent              the calendar as this member sees it (advent.view_for)
  POST /advent/open         {day}: open a window; answers {result, advent}
  POST /advent/gift         {day, to}: give a gift door's prize to a member
  POST /advent/snowball {day, to}: throw one of a snowball door's snowballs at a member
  POST /advent/coal {day, to}: give a coal door's lump of coal to a member (the Coal role for a few hours)
  POST /advent/secret {day, to, text}: send a secret_message door's one anonymous DM to a member
  POST /advent/cracker {day, to}: pull a cracker door's cracker with a member (coin flip: UKPence or the joke)
  POST /advent/choose       {day, pick: shutcoins|ukp}: a choice door's pick
  GET  /advent/people?q=    members to give it to (not you, not bots)
  GET  /advent/museum/<day> a museum door's picture (PNG): your own framed message, drawn once and cached
  GET  /advent/naughty-nice/<day> a naughty_nice door's picture (PNG): Santa's list with your name highlighted
  GET  /advent/dinner/<day>       a dinner door's picture (PNG): the Christmas dinner with your place card marked
  GET  /advent/dinner/<day>/live  the same dinner in parts (JSON), for the page to bring to life
  POST /advent/test         {act: day|real|reset, day}: operators in test mode only

Only ADVENT_ALLOWED_USERS get in while it's being tried out; anyone else gets a 403.
"""

from __future__ import annotations

import logging

from aiohttp import web

import config
from lib.features import advent

log = logging.getLogger(__name__)

GAME = "advent"


def _json(data, status=200):
    return web.json_response(data, status=status)


def _error(message: str, status: int):
    return _json({"error": message}, status)


def refusal(uid: int) -> str | None:
    """Why this person can't open the calendar, or None."""
    if not advent.enabled():
        return "The advent calendar is shut."
    if not advent.allowed(uid):
        return advent.NOT_OPEN
    return None


def opening(uid: int) -> dict:
    return advent.view_for(uid)


def _who(request):
    """(uid, error response): signed in, a member, not restricted, and let in."""
    from lib.activities import server
    who = server._player(request)
    if who is None:
        return None, _error("Sign in again.", 401)
    uid = int(who["uid"])
    gated = server._gate(request.app[server.CLIENT], uid, GAME)
    if gated is not None:
        return None, gated
    why = refusal(uid)
    if why:
        return None, _error(why, 403)
    return uid, None


async def _body(request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def _day(body: dict) -> int | None:
    try:
        day = int(body.get("day"))
    except (TypeError, ValueError):
        return None
    return day if 1 <= day <= advent.LAST_DAY else None


async def state(request):
    uid, err = _who(request)
    if err is not None:
        return err
    return _json(advent.view_for(uid))


async def open_window(request):
    from lib.activities import server
    uid, err = _who(request)
    if err is not None:
        return err
    day = _day(await _body(request))
    if day is None:
        return _error("That window doesn't exist.", 400)
    try:
        result = await advent.open_door(request.app[server.CLIENT], uid, day)
    except Exception:
        log.error("advent open failed", exc_info=True)
        return _error("Something went wrong. Your window's still shut; try again.", 500)
    return _json({"result": result, "advent": advent.view_for(uid)})


async def gift(request):
    from lib.activities import server
    from lib.features import advent_rewards
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, to = _day(body), str(body.get("to") or "")
    if day is None or not to.isdigit():
        return _error("Pick who gets it.", 400)
    client = request.app[server.CLIENT]
    guild = client.get_guild(config.GUILD_ID)
    target = guild.get_member(int(to)) if guild else None
    if target is None:
        return _error("They need to be in the server.", 422)
    try:
        sent = await advent_rewards.send_gift(client, uid, target, day)
    except advent_rewards.GiftError as e:
        return _error(str(e), 422)
    except Exception:
        log.error("advent gift failed", exc_info=True)
        return _error("Something went wrong. The gift's still yours to give; try again.", 500)
    return _json({"gift": sent, "advent": advent.view_for(uid)})


async def snowball(request):
    from lib.activities import server
    from lib.features import advent_rewards
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, to = _day(body), str(body.get("to") or "")
    if day is None or not to.isdigit():
        return _error("Pick who to hit.", 400)
    client = request.app[server.CLIENT]
    guild = client.get_guild(config.GUILD_ID)
    target = guild.get_member(int(to)) if guild else None
    if target is None:
        return _error("They need to be in the server.", 422)
    try:
        hit = await advent_rewards.throw_snowball(client, uid, target, day)
    except advent_rewards.SnowballError as e:
        return _error(str(e), 422)
    except Exception:
        log.error("advent snowball failed", exc_info=True)
        return _error("Something went wrong. Your snowball's still in your hand; try again.", 500)
    return _json({"snowball": hit, "advent": advent.view_for(uid)})


async def coal(request):
    from lib.activities import server
    from lib.features import advent_rewards
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, to = _day(body), str(body.get("to") or "")
    if day is None or not to.isdigit():
        return _error("Pick who gets the coal.", 400)
    client = request.app[server.CLIENT]
    guild = client.get_guild(config.GUILD_ID)
    target = guild.get_member(int(to)) if guild else None
    if target is None:
        return _error("They need to be in the server.", 422)
    try:
        given = await advent_rewards.give_coal(client, uid, target, day)
    except advent_rewards.CoalError as e:
        return _error(str(e), 422)
    except Exception:
        log.error("advent coal failed", exc_info=True)
        return _error("Something went wrong. The coal's still yours to give; try again.", 500)
    return _json({"coal": given, "advent": advent.view_for(uid)})


async def secret(request):
    from lib.activities import server
    from lib.features import advent_secret
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, to, text = _day(body), str(body.get("to") or ""), body.get("text")
    if day is None or not to.isdigit():
        return _error("Pick who it's for.", 400)
    if not isinstance(text, str):
        return _error("Write something first.", 400)
    client = request.app[server.CLIENT]
    guild = client.get_guild(config.GUILD_ID)
    target = guild.get_member(int(to)) if guild else None
    if target is None:
        return _error("They need to be in the server.", 422)
    try:
        sent = await advent_secret.send_secret(client, uid, target, day, text)
    except advent_secret.SecretError as e:
        return _json({"error": str(e), "rewrite": e.rewrite}, 422)
    except Exception:
        log.error("advent secret message failed", exc_info=True)
        return _error("Something went wrong. Nothing was sent, and your message is still yours; try again.", 500)
    return _json({"secret": sent, "advent": advent.view_for(uid)})


async def cracker(request):
    from lib.activities import server
    from lib.features import advent_cracker
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, to = _day(body), str(body.get("to") or "")
    if day is None or not to.isdigit():
        return _error("Pick who to pull it with.", 400)
    client = request.app[server.CLIENT]
    guild = client.get_guild(config.GUILD_ID)
    target = guild.get_member(int(to)) if guild else None
    if target is None:
        return _error("They need to be in the server.", 422)
    try:
        pulled = await advent_cracker.pull(client, uid, target, day)
    except advent_cracker.CrackerError as e:
        return _error(str(e), 422)
    except Exception:
        log.error("advent cracker failed", exc_info=True)
        return _error("Something went wrong. Your cracker's still in one piece; try again.", 500)
    return _json({"cracker": pulled, "advent": advent.view_for(uid)})


async def choose(request):
    from lib.activities import server
    from lib.features import advent_rewards
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    day, pick = _day(body), str(body.get("pick") or "")
    if day is None or pick not in advent_rewards.CHOICES:
        return _error("Pick Shutcoins or UKPence.", 400)
    try:
        picked = await advent_rewards.choose(request.app[server.CLIENT], uid, day, pick)
    except advent_rewards.ChoiceError as e:
        return _error(str(e), 422)
    except Exception:
        log.error("advent choose failed", exc_info=True)
        return _error("Something went wrong. Your pick's still open; try again.", 500)
    return _json({"choice": picked, "advent": advent.view_for(uid)})


async def museum(request):
    """The framed message behind your museum door, as a PNG. Drawn on first ask (or by the open's background
    task) and cached in ADVENT_DIR/museum."""
    from lib.activities import server
    from lib.features import advent_museum
    uid, err = _who(request)
    if err is not None:
        return err
    try:
        day = int(request.match_info.get("day", ""))
    except ValueError:
        return _error("That window doesn't exist.", 400)
    r = advent.reward_of(advent.load_state(), uid, day)
    ex = r.get("exhibit")
    if day not in advent.opened(advent.load_state(), uid) or r.get("kind") != "museum" or not ex or r.get("fallback"):
        return _error("Nothing's hanging behind that window.", 404)
    try:
        png = await advent_museum.render_png(request.app[server.CLIENT], uid, ex, day)
    except Exception:
        log.error("advent museum picture failed", exc_info=True)
        return _error("The picture's still being framed. Try again in a moment.", 503)
    return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


async def naughty_nice(request):
    """Santa's list behind your naughty_nice door, as a PNG: one shared picture (lib/features/advent_naughty_nice.py
    redraws it when the list changes), with your own name highlighted and your list written at the top."""
    from lib.activities import server
    from lib.features import advent_naughty_nice
    uid, err = _who(request)
    if err is not None:
        return err
    try:
        day = int(request.match_info.get("day", ""))
    except ValueError:
        return _error("That window doesn't exist.", 400)
    state = advent.load_state()
    r = advent.reward_of(state, uid, day)
    if day not in advent.opened(state, uid) or r.get("kind") != "naughty_nice" or r.get("fallback"):
        return _error("There's no list behind that window.", 404)
    try:
        png = await advent_naughty_nice.render_png(request.app[server.CLIENT], uid)
    except Exception:
        log.error("advent naughty or nice list failed", exc_info=True)
        return _error("Santa's still writing it out. Try again in a moment.", 503)
    return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, no-cache"})


def _diner(request):
    """(user id, day, None) for someone who has opened this dinner door, else (.., .., the error to send)."""
    uid, err = _who(request)
    if err is not None:
        return uid, 0, err
    try:
        day = int(request.match_info.get("day", ""))
    except ValueError:
        return uid, 0, _error("That window doesn't exist.", 400)
    state = advent.load_state()
    r = advent.reward_of(state, uid, day)
    if day not in advent.opened(state, uid) or r.get("kind") != "dinner" or r.get("fallback"):
        return uid, day, _error("There's no dinner behind that window.", 404)
    return uid, day, None


async def dinner(request):
    """The Christmas dinner behind your dinner door, as a PNG: everyone who's opened a window this month, with your own place
    card marked (lib/features/advent_dinner.py)."""
    from lib.activities import server
    from lib.features import advent_dinner
    uid, day, err = _diner(request)
    if err is not None:
        return err
    try:
        png = await advent_dinner.render_png(request.app[server.CLIENT], uid, day)
    except Exception:
        log.error("advent dinner picture failed", exc_info=True)
        return _error("The table's still being laid. Try again in a moment.", 503)
    return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, no-cache"})


async def dinner_live(request):
    """The same dinner in parts, for the page to animate (lib/features/advent_dinner_live.py)."""
    from lib.activities import server
    from lib.features import advent_dinner_live
    uid, day, err = _diner(request)
    if err is not None:
        return err
    try:
        return _json(await advent_dinner_live.render(request.app[server.CLIENT], uid, day))
    except Exception:
        log.error("advent dinner scene failed", exc_info=True)
        return _error("The table's still being laid. Try again in a moment.", 503)


async def people(request):
    from lib.activities import duel, server
    uid, err = _who(request)
    if err is not None:
        return err
    guild = request.app[server.CLIENT].get_guild(config.GUILD_ID)
    return _json({"people": duel.people(uid, request.query.get("q", ""), getattr(guild, "members", []) or [])})


async def test(request):
    uid, err = _who(request)
    if err is not None:
        return err
    body = await _body(request)
    try:
        await advent.test_action(uid, str(body.get("act") or ""), _day(body))
    except PermissionError as e:
        return _error(str(e), 403)
    except ValueError as e:
        return _error(str(e), 400)
    return _json(advent.view_for(uid))


def add_routes(app: web.Application, prefix: str) -> None:
    app.router.add_get(f"{prefix}/advent", state)
    app.router.add_get(f"{prefix}/advent/people", people)
    app.router.add_get(f"{prefix}/advent/museum/{{day}}", museum)
    app.router.add_get(f"{prefix}/advent/naughty-nice/{{day}}", naughty_nice)
    app.router.add_get(f"{prefix}/advent/dinner/{{day}}", dinner)
    app.router.add_get(f"{prefix}/advent/dinner/{{day}}/live", dinner_live)
    app.router.add_post(f"{prefix}/advent/open", open_window)
    app.router.add_post(f"{prefix}/advent/gift", gift)
    app.router.add_post(f"{prefix}/advent/choose", choose)
    app.router.add_post(f"{prefix}/advent/snowball", snowball)
    app.router.add_post(f"{prefix}/advent/coal", coal)
    app.router.add_post(f"{prefix}/advent/secret", secret)
    app.router.add_post(f"{prefix}/advent/cracker", cracker)
    app.router.add_post(f"{prefix}/advent/test", test)
