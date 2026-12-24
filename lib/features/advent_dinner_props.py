"""What people pick up, wear out and let loose at the Christmas dinner (advent_dinner_live.py), as rows of letters.

People's own lines, habits and running jokes are not in here: they're kept beside the calendar's state, in
data/json/advent/dinner_people.json, because they're about members and this isn't the place for them. Without that
file, or for anyone who isn't in it, the page falls back on ordinary dinner talk.
"""

from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger(__name__)

COLOURS = {"o": "241518", "r": "d92b3a", "R": "9a1628", "y": "ffd23f", "Y": "c98d1b", "w": "fffdf6", "W": "d8d2c4",
           "g": "7fbf4a", "G": "35691f", "l": "d0f08e", "b": "a4502c", "B": "7a3a1e", "p": "f0a08e", "P": "ee7bb0",
           "k": "3a3f4b", "K": "20242e", "s": "8fb7d9", "S": "c9e2f2", "n": "5b3319", "u": "3f7fd6", "U": "26559c",
           "t": "d9a866", "T": "b27f42", "a": "aab4bf", "A": "e4eaef", "v": "9a55c4", "c": "f3d9a4", "m": "35a04c"}
PROPS = {
    "ball0": ("...ooooo...", "..owwrwwo..", ".owwwrwwwo.", "owwwwrwwwwo", "orrrrrrrrro", "owKwwrwwKwo", "owwwwrwwwwo", ".owwwrwwwo.",
              "..owwrwwo..", "...ooooo..."),
    "ball1": ("...ooooo...", "..ouwrwuo..", ".ouuwrwuuo.", "owwwwrwwwwo", "orrrrrrrrro", "owKwwrwwKwo", "ouuuwrwuuuo", ".ouuwrwuuo.",
              "..ouwrwuo..", "...ooooo..."),
    "ball2": ("...ooooo...", "..oyyyyyo..", ".oywyyyyyo.", "oywyyyyyyyo", "oyyyyyyyyyo", "oyKyyyyyKyo", "oyyyyyyyyYo", ".oyyyyyyYo.",
              "..oYYYYYo..", "...ooooo..."),
    "bass": ("oo................", "okoo..............", ".okkoo............", "..ookkoo..........", "....ookkoo........", "......ookkoo.oo...",
             "........ookkorrooo", "..........orrarrro", ".........orrrarwro", "..........orrrrrro", "...........orrrro.", "............oooo.."),
    "biscuit": (".oooooooo.", "otttttttto", "ottTttTtto", "otttttttto", "ottTttTtto", "otttttttto", ".oooooooo."),
    "book": ("ooooooooooooo", "owwwwwowwwwwo", "owaaawowaaawo", "owwwwwowwwwwo", "owaaawowaaawo", "owwwwwowwwwwo", "owaaawowaaawo",
             "owwwwwowwwwwo", "uooooooooooou", ".uuuuuuuuuuu."),
    "bug": (".o.o...o.o..", "..oo.oo.oo..", ".oggogggoggo", "ogGgogGgogKo", "ogggogggoggo", ".oo.ooo.ooo.", ".o.o.o.o.o.."),
    "car": ("....oooooo.....", "...osSosSSo....", "..osSSosSSSo...", "oorrrrrrrrrrooo", "orrrrrrrrrrrryo", "orRRRRRRRRRRRro", "ooKKKooooKKKooo",
            ".oKaKo..oKaKo..", "..ooo....ooo..."),
    "cheese": ("......oooo", "....ooyyyo", "..ooyyyyyo", "ooyyyyYyyo", "oooooooooo", "oyyYyyyyyo", "oyyyyyyYyo", "oyyyYyyyyo", "oooooooooo"),
    "cola": ("..ooooo..", ".oaaaaao.", "orrrrrrro", "orwwrrwro", "orrwwwrro", "orrrrwwro", "orwwwwrro", "orrrrrrro", "orrrrrrro",
             ".oaaaaao.", "..ooooo.."),
    "cup": (".ooooooooo.", "ooyywyyyyoo", "o.oywyyyo.o", "ooywwyyyooo", "..oywyyYo..", "...oyyYo...", "....oYo....", "....oyo....",
            "..ooyyyoo..", "..onnnnno..", "..ooooooo.."),
    "drum": ("..oooo....", ".obbbbo...", "obpbbbbo..", "obpbbbbo..", "obbbbbBo..", ".obbbBo...", "..oobooo..", "....oowwo.", ".....owwwo",
             "......ooo."),
    "fishcake": ("..oooooooo..", ".oYyYyyYyYo.", "oyyYyyyYyyyo", "oYyyyYyyyYyo", "otYyyyyYyyto", ".otttttttto.", "..oooooooo.."),
    "flag": ("oooooooooooo", "oywwwwwwwwwo", "nwuwwrrwwuwo", "nwwuwrrwuwwo", "nrrrrrrrrrro", "nrrrrrrrrrro", "nwwuwrrwuwwo", "nwuwwrrwwuwo",
             "nooooooooooo", "n...........", "n...........", "n...........", "n..........."),
    "gameboy": ("ooooooooo", "oAAAAAAAo", "oAkkkkkAo", "oAklllkAo", "oAklllkAo", "oAkkkkkAo", "oAAAAAAAo", "oAKAArAAo", "oKKKArrAo",
                "oAKAAAAAo", "oAAAkkAAo", "ooooooooo"),
    "ladder": ("oto..oto", *(("otttttto", "oto..oto") * 6)),
    "laptop": (".ooooooooooooo.", ".okkkkkkkkkkko.", ".okgkggkkkkkko.", ".okkgkkkgggkko.", ".okgggkkkkkkko.", ".okkgkgggkkkko.", ".okkkkkkkkkkko.",
               "ooooooooooooooo", "oAaAaAaAaAaAaAo", "oAAAAaaaaaAAAAo", "ooooooooooooooo"),
    "lucozade": ("..ooo..", "..oro..", "..ooo..", ".oyyyo.", "oywyyyo", "orrrrro", "orwwwro", "orrrrro", "oyyyyyo", "oyyyyYo", ".ooooo."),
    "mic": (".ooo.", "oaAao", "oAaAo", "oaAao", ".ooo.", ".okko", ".oko.", ".oko.", ".oko.", ".ooo."),
    "mug": ("...S..S.....", "..S..S......", "oooooooo....", "onnnnnnooo..", "owwwwwwo.oo.", "owrwrwwo..o.", "owrrrwwo..o.", "owwrwwwo.oo.", "owwwwwWooo..",
            ".oooooo....."),
    "paper": ("oooooooooo.", "owwwwwwwwoo", "owkkkwkkwwo", "owwwwwwwwwo", "owkkwkkkkwo", "owwwwwwwwwo", "owkkkkwkkwo", "owwwwwwwwwo", "owkkwkkwwwo",
              "owwwwwwrrwo", "owwwwwwrrwo", "ooooooooooo"),
    "pickle": ("...oo..", "..ogGo.", ".ogglo.", ".oggGo.", "ogGgo..", "oglgo..", "ogggo..", "ogGgo..", ".ogGo..", "..oo..."),
    "pie": ("...oooooo...", ".ootttttToo.", "ottTttTttTto", "oYtttttttTYo", "oooooooooooo", ".oaAaAaAaAo.", "..oaAaAaAo..", "...oooooo..."),
    "pint": ("..wwwwww...", ".wwwwwwwoo.", "owwwwwwwo.o", "oyyyyyyyo.o", "oyyYyyyyo.o", "oyyyyYyyoo.", "oyYyyyyyo..", "oyyyyyYyo..", "oyyyYyyyo..",
             ".ooooooo..."),
    "sarnie": (".....oo.....", "....occo....", "...occcco...", "..occcccco..", ".occcccccco.", "occcccccccco", "oyyyyyyyyyyo", "obbbbbbbbbbo", "occcccccccco",
               "oooooooooooo"),
    "shroom": ("...ooooo...", ".oorrwrroo.", "orwrrrrrwro", "orrrwwrrrro", "owrrwwrrwro", "ooooooooooo", "..owwwwWo..", "..owKwKWo..", "..owwwwWo..",
               "...ooooo..."),
    "star": (".....o.....", "....oyo....", "....oyo....", "oooowyyoooo", "oyywyyyyyYo", ".oyyyyyyYo.", "..oyyyyyo..", "..oyyyyYo..", ".oyyoooyYo.",
             ".oyo...oYo.", ".oo.....oo."),
    "sweet": ("oo.......oo", "oPo.ooo.oPo", "oPPovvvoPPo", ".oPvPvPvPo.", "..ovvPvvo..", ".oPvPvPvPo.", "oPPovvvoPPo", "oPo.ooo.oPo", "oo.......oo"),
    "tortilla": ("....oooooo...", "..oocccccooo.", ".occtccccctco", "occccctcccoo.", "octccccccco..", "occcctccoo...", "octcccco.....", "occccoo......",
                 ".oooo........"),
    "yarn": ("P.......P..........", ".P.....P...........", "..Pooooo...........", "..oPvPvPo..........", ".oPvPvPvPoooooooooo", ".ovPvPvPvouPuPuPuPo",
             ".oPvPvPvPoPuPuPuPuo", "..oPvPvPo.ouPuPuPuo", "...ooooo..ooooooooo"),
    "lash": ("oo.......", "okoooo...", "okkkkPPoo", "okoPPPPPo", "ooooooooo"),
    "barbell": ("..oo..................oo..", ".okkoo..............ookko.", "ookkkko............okkkkoo", "okkkkko............okkkkko", "okkkkkaaaaaaaaaaaaaakkkkko",
                "okkkkkAAAAAAAAAAAAAAkkkkko", "okkkkko............okkkkko", "ookkkko............okkkkoo", ".okkoo..............ookko.", "..oo..................oo.."),
    "watercan": ("...oooooo.....", "..o......o..oo", "ooooooooo.o.oo", "ouuuuuuuooooo.", "ousuuuuUouuo..", "ousuuuuUuuo...", "ouuuuuuUoo....", "ouuuuuUUo.....",
                 "ooooooooo....."),
    "brush": (".oo...", "oPPo..", "oPPo..", "oaao..", ".oto..", ".oto..", ".oto..", ".oto..", "..o..."),
    "plane": ("oo..........", "owooo.......", ".owwwooo....", "..owwwwwoooo", "...oaawwwwwo", "...owaaoooo.", "..owoo......", "..oo........"),
    "coin": (".oooo.", "oyyyYo", "oywyYo", "oywyYo", "oyyyYo", ".oooo."),
    "die": ("ooooooo", "owwwwwo", "owKwwwo", "owwKwwo", "owwwKwo", "owwwwWo", "ooooooo"),
    "drop": (".u.", "uSu", "uuu"),
    "box": ("o" * 32, *(("o" + "t" * 13 + "wwww" + "t" * 12 + "To",) * 3), "o" + "T" * 13 + "WWWW" + "T" * 13 + "o",
            *(("o" + "t" * 28 + "TTo",) * 12), "ottttttoooooottttttooooootttTTTo", "ottttttoKwKKottttttoKwKKotttTTTo",
            "ottttttoooooottttttooooootttTTTo", *(("o" + "t" * 28 + "TTo",) * 18), "o" + "T" * 30 + "o", "o" * 32),
    "tortoise0": ("......oooooo......", "....ooGgGgGgoo....", "...ogGgGgGgGgo.ooo", "..oGgGgGgGgGgGoglo", "..ogggggggggggogKo", ".oooooooooooooolgo", "..ollo...ollo.ooo.",
                  "..ooo....ooo......"),
    "tortoise1": ("......oooooo......", "....ooGgGgGgoo....", "...ogGgGgGgGgo.ooo", "..oGgGgGgGgGgGoglo", "..ogggggggggggogKo", ".oooooooooooooolgo", "...ollo.ollo..ooo.",
                  "...ooo...ooo......"),
    "duck": ("....oooo..", "...oyyyyo.", "...oyKyyoo", "o..oyyyrro", "oo.oyyyoo.", "oyooyyyo..", "oyyyyyyyo.", "oyyYYyyyo.", ".oyyyyyo..", "..ooooo..."),
    "spider": ("o..o....o..o", ".o.oo..oo.o.", "..ookkkkoo..", "ooookkkkoooo", "...okwwko...", "ooookKKkoooo", "..ookkkkoo..", ".o..oooo..o.", "o..o....o..o"),
    "dog0": ("..............oooo...", "o............obttbo..", "bo..........oobtKtoo.", "obo.........obottttKo", ".obooooooooootottwwo.", "..otttttttttttttooo..",
             "..otttttttttttto.....", "..otwwwwwwwwttto.....", "..oto.oto..oto.oto...", "..owo.owo..owo.owo...", "...o...o....o...o...."),
    "dog1": ("..............oooo...", ".............obttbo..", "oo..........oobtKtoo.", "obbo........obottttKo", ".oboooooooooototwwwo.", "..otttttttttttttooo..",
             "..otttttttttttto.....", "..otwwwwwwwwttto.....", "...otooto..otooto....", "...owoowo..owoowo....", "....o..o....o..o....."),
    "dogsit": ("....oooooo...", "...obttttbo..", "..obbtKtKbbo.", "..obotttttbo.", "...ootwKwoo..", "....otwwwo...", "....orrrro...", "...otwwwto...",
               "o..ottwwtto..", "oo.ottwwtto..", "otoottwwtto..", ".ootwwowwto..", "...ooooooo..."),
}
COATS = {                                # the cat's g (coat), d (stripes) and w (bib) for each sort
    "black": ("2b2a33", "1d1c24", "3a3944"), "tabby": ("c98d4f", "8d5a2b", "f4e3c8"), "tortie": ("3a2a26", "c8702c", "f1d9b8"),
}
_KEYS = ("eat", "say", "re", "tap", "acts")


def path() -> str:
    from lib.features import advent as adv
    return os.path.join(adv._dir(), "dinner_people.json")


def load() -> tuple[dict, list]:
    """What everyone says and does: ({member id: their lines}, [exchanges]). Nothing at all if the file's missing or bad."""
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
        return {int(k): v for k, v in data["people"].items()}, list(data["pairs"])
    except FileNotFoundError:
        return {}, []
    except Exception:
        logger.exception("advent dinner: couldn't read what people say, so it's ordinary dinner talk")
        return {}, []


def cast(ids: list) -> tuple[list, list, str]:
    """For the people in these chairs (None for an empty one): each one's lines or None, the exchanges between any two
    who are both here, by chair (-1 is Vic), and every letter it takes to write them."""
    people, pairs = load()
    who = []
    for uid in ids:
        p = people.get(int(uid)) if uid else None
        who.append(p and {**{k: list(p.get(k) or []) for k in _KEYS}, "hit": str(p.get("hit") or "")})
    chair = {int(uid): i for i, uid in enumerate(ids) if uid}
    chair[0] = -1
    said = [[chair[int(a)], chair[int(b)], lines, act] for a, b, lines, act in pairs if int(a) in chair and int(b) in chair]
    return who, said, json.dumps([who, said], ensure_ascii=False)
