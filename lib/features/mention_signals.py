"""Fast typed judgments about a direct mention, from TypeSafe's Jev model.

Working out what a mention wants used to be a cascade: a gpt-4o planner on every message, a
gpt-4o-mini classifier if that failed, and a pile of regexes under both. The regexes were
brittle to phrasing ("do me next" worked, "go on then, me" did not) and the planner ran on
pure banter that never needed one. Jev is not a language model: it takes the message plus
its surroundings as state and answers a batch of typed questions in one parallel pass, in a
few hundred milliseconds, for a fraction of a cent. It cannot paraphrase or resolve names,
so the planner still does that for pictures; this decides whether the planner is needed at
all and replaces the regex layer everywhere else.

Every answer is a probability. `MentionSignals.says()` applies one threshold for the yes/no
signals; the action Choice carries its own confidence and gates the planner separately, so a
flat distribution between edit and reply never skips the model that can tell them apart.

The same batch also asks whether the message wants a figure from the server's records (a
leaderboard, one member's balance, a comparison, a total) and which metric, window, game
and head-count it named. The catalogue of metrics comes from `data_queries`, so Jev is only
ever offered numbers the code can actually produce.

Since 18 Dec 2026 the questions go to Google's gemini-decision-2 first (same typed-question
shape, better in the benchmark, on the bot's existing GEMINI_TOKEN and so the same Google
billing account as its other Gemini calls). Jev is kept as the fallback: a Gemini error,
timeout or safety block retries the same batch on Jev. `DECISION_BACKEND = "jev"` in config
switches Gemini off.

Nothing here ever blocks a reply: no key, a timeout, a bad status or a malformed body all
come back as None and the caller falls through to what it did before.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from lib.features.data_queries import (CASINO_GAMES, GAME_LABELS, PVP_GAMES, SHAPES, WINDOWS, catalogue_for_jev,
                                       lists_for_jev, sources_for_jev)

logger = logging.getLogger(__name__)

TYPESAFE_URL = "https://api.typesafe.ai/v1/systemone"
JEV_MODEL = "jev-latest"
GEMINI_DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
GEMINI_DECISION_MODEL = "gemini-decision-2"
try:
    import config as _config
    DECISION_BACKEND = str(getattr(_config, "DECISION_BACKEND", "gemini")).lower()
except Exception:  # pragma: no cover - config always imports on the bot
    DECISION_BACKEND = "gemini"
# Callers stamp this on their payloads and record usage under it, so the cost table prices the backend in use.
MENTION_SIGNALS_MODEL = GEMINI_DECISION_MODEL if DECISION_BACKEND == "gemini" else JEV_MODEL
REQUEST_TIMEOUT_SECONDS = 4.0

# A Noul is the probability of "yes"; 0.5 is a coin toss, not "somewhat". Every yes/no signal
# here used to be a regex boolean, so the neutral cut-over is the honest replacement.
NOUL_THRESHOLD = 0.5
# The planner (gpt-4o) is skipped only when Jev is this sure the message wants text. Choice
# confidence measures how peaked the distribution is; a wrong skip costs a re-ask, a wrong
# planner call costs a cent, so the bar is high but not absurd.
REPLY_GATE_CONFIDENCE = 0.85
# A head-count is only trusted when the distribution is clearly peaked; a flat spread over
# "5", "6" and "not_given" means the number was probably counting something else.
GROUP_COUNT_CONFIDENCE = 0.6
# A records question is answered from the database only when both the metric and the shape are
# clearly picked; anything flatter goes to the normal reply, which can still talk about it. The
# metric Choice has thirty options, so 0.5 is already a clear peak rather than a coin toss.
DATA_QUERY_CONFIDENCE = 0.5
# With sixty metrics, near-twins ("paid to others" / "received from others", net / staked) split the vote on
# a question that plainly wants a figure. When the shape is beyond doubt, the metric only needs to be the
# clear favourite: the heading names which metric answered, so a near-miss is visible, not silent.
METRIC_WITH_SURE_SHAPE_CONFIDENCE = 0.35
SURE_SHAPE_CONFIDENCE = 0.85
# ...and the mirror image: a sure metric accepts the clear-favourite shape ("single biggest loss day in
# casino?" had the metric at 0.68 and leaderboard at 0.41, torn with total and person). A sure metric with
# no shape at all is read as "who has the most": a short leaderboard.
SHAPE_WITH_SURE_METRIC_CONFIDENCE = 0.3
SURE_METRIC_CONFIDENCE = 0.6
DEFAULT_SHAPE_METRIC_CONFIDENCE = 0.8
# When the separate server_records Noul says the message is about this server's own records, the metric and
# list picks only need to be the clear favourite, and a missing or torn shape defaults to the natural one. The
# two signals are asked independently, so agreement between them is stronger evidence than either alone:
# "whats the single biggest casino win" had casino_biggest_win at 0.52 but shape none at 0.66, because
# nothing told Jev the server runs its own casino, and the bot answered with Las Vegas trivia.
RECORDS_METRIC_CONFIDENCE = 0.35
RECORDS_SHAPE_CONFIDENCE = 0.3
# The follow-up call that picks a named person out of the people directory.
NAMED_SUBJECT_CONFIDENCE = 0.6

MAX_GROUP_COUNT = 12
# A period the records menu can't express ("yesterday", "in August"): the fixed tables would answer for the wrong
# window, so the question goes to the records analyst instead.
OTHER_PERIOD = "other_period"

BOT_DESCRIPTION = (
    "HMS Victory, also called Vic: a Discord bot with a dry British persona. It replies in text and can "
    "generate or edit images (portraits, caricatures, sprite sheets, comics, anything visual) with an AI "
    "image generator."
)

SERVER_DESCRIPTION = (
    "UK Place, the Discord server the bot lives in. It runs its own economy and keeps records of all of it: "
    "UKPence (UKP) balances and payments, XP and levels, messages, a house casino (slots, blackjack, roulette, mines, "
    "plinko, higher or lower, red dog, poker, darts, penalties, glass bridge and more), PvP games and wagers, badges, "
    "counties, shutcoins, predictions, the shop and the house bank. Questions about casino wins, losses, "
    "balances, rankings or anyone's figures mean THIS server's records unless they clearly point at the outside world."
)

_GROUP_COUNT_OPTIONS: Dict[str, Any] = {"not_given": "No number of people was asked for, or the number counts something other than people"}
for _n in range(2, MAX_GROUP_COUNT + 1):
    _GROUP_COUNT_OPTIONS[str(_n)] = f"{_n} people in the picture"
_GROUP_COUNT_OPTIONS["more_than_12"] = "More than twelve people"

QUESTIONS: Dict[str, Dict[str, Any]] = {
    "action": {
        "type": "choice",
        "instructions": {
            "question": "What does `message.text` want from the bot?",
            "rules": [
                "If the message is a bare hand-off ('pls do this', '^', 'what he said'), judge the request it points at in `replied_to` and `reply_chain` instead, with any tweaks along the chain folded in.",
                "Written things are always reply, whatever the verb: poems, soliloquies, songs, raps, speeches, roasts in words, letters, lists, opinions, facts, questions, banter, thanks.",
                "A terse statement of fact or a bare descriptor sent shortly after the bot posted an image ('the cat is black', 'no, blonde', 'he's bald', 'the green one') is a correction to that image: edit.",
                "If `message.attached_image` is true and they ask to change, add to, remove from or restyle 'this picture' / 'this gentleman' / 'him', that is an edit of the attachment, not a new image.",
                "Only choose edit when there is something to edit: a recent bot image, an image in the reply chain, or an attachment. If they want a picture and nothing exists, choose generate.",
                "When torn between edit and reply, choose reply: a wasted image costs money, a text reply does not.",
                "'Show me' / 'let's see' a member's badges, counties, balance, stats, record or Skyrim character means post the records as text: reply, not a picture.",
            ],
        },
        "criteria": {
            "generate": {
                "what": "Make a new picture of someone or something",
                "examples": ["draw steven as a goblin", "what do I look like", "do me next", "same for @X", "picture of the lads at the pub", "sprite sheet of hadidas", "generate what you think johnny looks like from his messages"],
            },
            "edit": {
                "what": "Change, correct or redo an existing picture: the bot's most recent image, an image in the reply chain, or one the user attached",
                "examples": ["bit generous with the hair", "make him balder", "remove the flag", "try again without the hat", "add a pink mullet to this gentleman", "no, blonde"],
            },
            "reply": {
                "what": "Answer in text: banter, questions, facts, opinions, written pieces, reactions to an image with no change asked for",
                "examples": ["write a poem about johnny", "why is his office in a pub", "lol the degrees", "what's the score tonight", "thanks vic", "notice how it featured the red lion twice", "show me my skyrim character", "show me kim's badges", "top 10 richest"],
            },
        },
    },
    "text_creation": {
        "type": "noul",
        "instructions": "Does `message.text` ask for a WRITTEN piece rather than a picture, whatever the verb ('write', 'make', 'create', 'generate')?",
        "criteria": {
            "true": {"what": "A poem, soliloquy, song, rap, story, speech, eulogy, roast in words, letter, list, review, joke, horoscope or similar written form", "examples": ["make a hate soliloquy for X", "generate a limerick about the lads"]},
            "false": {"what": "A picture is wanted, or nothing is being created at all", "examples": ["make a caricature of X", "what do you think of the weather"]},
        },
    },
    "delegation": {
        "type": "noul",
        "instructions": "Is `message.text` a bare hand-off that only makes sense as 'do what the replied-to message asked'?",
        "criteria": {
            "true": {"what": "A short deferral with no request of its own", "examples": ["pls do this", "do that", "this one", "^", "what he said", "same", "go on then, sort it"]},
            "false": {"what": "The message states its own request, even if it also refers to another message", "examples": ["do that but make him bald", "draw me next"]},
        },
    },
    "attachment_modification": {
        "type": "noul",
        "instructions": "If `message.attached_image` is true: does `message.text` ask to change, add to, remove from or restyle THAT attached image rather than draw someone afresh? If `message.attached_image` is false, answer no.",
        "criteria": {
            "true": {"what": "The attached picture is the thing to be modified", "examples": ["add a pink mullet to this fine gentleman", "give this photo a hat", "make him bald", "turn this into a sprite sheet"]},
            "false": {"what": "The attachment is a reference for a new picture, or something to react to, or there is no attachment", "examples": ["sprite sheet of hadidas (attached)", "what do you make of this", "rate this"]},
        },
    },
    "bot_self": {
        "type": "noul",
        "instructions": "Is the picture or piece asked for in `message.text` of the bot ITSELF, HMS Victory / Vic? In a message addressed to the bot, 'you', 'yourself', 'what you look like' and 'your self-portrait' mean the bot, never the caller.",
        "criteria": {
            "true": {"examples": ["show us an image of what you look like", "draw yourself", "a picture of you", "what do you think you look like"]},
            "false": {"what": "The subject is the caller, another member, a group, or not a person", "examples": ["draw me", "what does steven look like"]},
        },
    },
    "random_pick": {
        "type": "noul",
        "instructions": "Does `message.text` ask for ONE person chosen at random to be the subject?",
        "criteria": {
            "true": {"examples": ["pick someone at random and draw them", "a random member", "surprise me with someone", "choose one of the users in this channel"]},
            "false": {"what": "A specific person, several people, or nobody in particular"},
        },
    },
    "shut_request": {
        "type": "noul",
        "instructions": "Does `message.text` ask the bot to shut someone: give a member this server's short timeout (a 'shut'), whether they name them, tag them, reply to them or want one picked at random? A follow-up counts too: when `recent_chat` shows the bot just shut someone, 'someone else', 'another one', 'again' or 'now do dave' asks for another shut.",
        "criteria": {
            "true": {"examples": ["shut him", "shut @dave", "choose one person to shut", "pick someone to shut", "give rin a shut", "time out a random person", "shut this guy up", "choose someone else (right after a shut)", "another one (right after a shut)"]},
            "false": {"what": "Telling the bot itself to shut up, talking about shuts or shutcoins, asking who got shut, or anything else"},
        },
    },
    "group": {
        "type": "noul",
        "instructions": "Is the picture asked for in `message.text` of SEVERAL people or the community as a whole, rather than one named person?",
        "criteria": {
            "true": {"examples": ["the members of ukplace", "everyone here", "all of us", "the lads", "the regulars", "the top 5 chatters", "a family photo of the channel"]},
            "false": {"what": "One person, the bot, or not a person"},
        },
    },
    "follow_up_image": {
        "type": "noul",
        "instructions": "Is `message.text` a follow-up asking for ANOTHER picture in the same vein as one the bot recently made (see `bot_recent_image` and `recent_chat`)?",
        "criteria": {
            "true": {"examples": ["do me next", "now do steven", "same for @X", "what about me", "my turn", "another one"]},
            "false": {"what": "A fresh, self-contained request, a tweak to the existing picture, or no picture at all"},
        },
    },
    "live_query": {
        "type": "noul",
        "instructions": "Would answering `message.text` well need UP-TO-DATE information from the web: news, weather, sports scores or fixtures, prices, or anything about today, tonight, this week or 'right now'?",
        "criteria": {
            "true": {"examples": ["what league one games are on today", "what's the weather like", "did pompey win", "latest on the strike"]},
            "false": {"what": "Banter, opinions, things about server members, timeless facts, or a picture request"},
        },
    },
    "group_count": {
        "type": "choice",
        "instructions": "How many PEOPLE does `message.text` ask to put in the picture? Count only a number that counts people ('the 12 most prominent people', 'six of the lads', 'top 5 NPCs'). A number counting anything else ('in 5 different styles', 'the 3 best memes') means not_given, as does no number at all.",
        "criteria": _GROUP_COUNT_OPTIONS,
    },
}

_DATA_LIMIT_OPTIONS = {
    "not_given": "A list is wanted and no number of entries was stated ('leaderboard', 'the rankings', 'top players')",
    "single": "One member is asked for: who has the most or least, who's the richest, the biggest yapper, the most shut member",
}
for _n in (3, 5, 10, 15, 20):
    _DATA_LIMIT_OPTIONS[str(_n)] = f"{_n} entries"
SINGLE_ANSWER_LIMIT = 3   # "who has the most": the winner plus two runners-up for context
_DATA_GAME_OPTIONS = {"any": "No particular game named, or a game not listed here"}
for _g in list(CASINO_GAMES) + list(PVP_GAMES):
    _DATA_GAME_OPTIONS[_g] = GAME_LABELS[_g]

QUESTIONS.update({
    "server_records": {
        "type": "noul",
        "instructions": {
            "question": "Does `message.text` (or the request it hands off to, see `replied_to`) ask for a figure, ranking, record or fact sheet from THIS server's own records (see `server`), rather than about the outside world?",
            "rules": [
                "The server runs its own casino and economy, so 'biggest casino win', 'who's lost the most gambling', 'richest', 'most xp', 'top chatter' and 'how much has X won' are about the server's records, with or without 'in the server'.",
                "Only an explicit pointer outside the server makes it the outside world: a real place, a real casino, 'ever in history', 'in the world', 'in real life', 'in the UK lottery'.",
                "A follow-up that narrows the bot's last answer to the server ('in the server', 'no, on here', 'I mean here') is yes.",
                "Banter or an opinion that only mentions the casino or money ('the casino is rigged', 'I'm skint') is no, as is a picture request.",
            ],
        },
        "criteria": {
            "true": {"examples": ["whats the single biggest casino win", "the biggest casino win, in the server", "who's lost the most at blackjack", "who's the richest", "top 10 shutcoin users", "how much has steven won at roulette", "biggest yapper this week", "what's in the house bank"]},
            "false": {"examples": ["biggest casino win ever in las vegas", "what's the best odds game in a real casino", "the casino is rigged", "draw the richest member as a pig", "who won the euromillions last night"]},
        },
    },
    "stats_opinion": {
        "type": "noul",
        "instructions": "Does `message.text` (or the request it hands off to, see `replied_to`) ask for an OPINION, pick, verdict or ranking that should be based on the server's records, rather than a specific figure? Examples of yes: 'who is your favourite member based on stats', 'who's the best member', 'who deserves a medal', 'answer this based on stats', 'rate the server's gamblers'.",
        "criteria": {
            "true": {"what": "A judgement the bot should ground in real figures about members"},
            "false": {"what": "A specific figure or list (that is a records question), a picture, banter, or an opinion about something outside the server"},
        },
    },
    "data_multi": {
        "type": "noul",
        "instructions": "Does `message.text` contain MORE THAN ONE separate records question, each wanting its own figure or list ('who has paid out the most, and who has received the most', 'top 5 richest and top 5 poorest')? One question that mentions two people or two numbers is a single question.",
        "criteria": {
            "true": {"examples": ["who has paid out the most, and who has received the most ukpence", "how much xp has steven got and how many badges", "top 5 by messages; top 5 by xp"]},
            "false": {"examples": ["who has more xp, me or steven", "how much has snake paid to kim", "top 10 shutcoin users"]},
        },
    },
    "data_metric": {
        "type": "choice",
        "instructions": {
            "question": "If `message.text` asks for a figure from the server's own records, which metric is it about? Otherwise none.",
            "rules": [
                "Records questions ask for a count, balance, amount, rank, ranking, leaderboard, 'who has the most/least', 'how much/many does X have', or a server total.",
                "Pick a metric only when it measures EXACTLY what is asked. If the nearest one means something else (the house's own takings rather than members' profit and loss, people joining rather than first posting, a game's high score, how popular a shop item is), choose none: a researcher with the full records answers those.",
                "The server runs its own casino and economy (see `server`): 'biggest casino win', 'richest', 'most xp' with no outside-world pointer are records questions about it.",
                "A picture request, banter, an opinion or a question about the outside world is none, even if it mentions money or XP in passing.",
                "If `message.text` corrects or refines a records answer the bot just gave (see `replied_to` and `recent_chat`: 'users, not holders', 'no, this month', 'make it 20', 'lowest', 'in ukp not xp'), it is the SAME records question with the correction applied: pick the corrected metric, not none.",
                "'Shutcoin users' are the people who USE shutcoins (shutcoins_used); 'holders' hold them (shutcoins).",
            ],
        },
        "criteria": catalogue_for_jev(),
    },
    "data_shape": {
        "type": "choice",
        "instructions": {
            "question": "If `message.text` asks for something from the server's records, what shape of answer does it want? Otherwise none.",
            "rules": [
                "The server runs its own casino and economy (see `server`): a question about its biggest win, richest member or most xp is a records question even without 'in the server'.",
                "A superlative about an unnamed member ('who has the most', 'who's the richest', 'biggest yapper', 'most shut member', 'the single biggest casino win') is a leaderboard: the answer is the top of a ranked list.",
                "person is only for a member identified by name, @mention, or as the caller.",
                "list is for things rather than a number: what someone owns or has done, or a server fact sheet (the house bank, the shop, the iceberg, open predictions), or who holds a particular badge or county.",
                "A target figure in the message ('closest to 100k', 'nearest to a million', 'who has about 50') is closest: the members nearest to that number, not the top of the list.",
                "A correction to a records answer the bot just gave ('users, not holders', 'no, this month', 'make it 20') keeps the shape of that answer (see `replied_to` and `recent_chat`) unless the correction changes it.",
            ],
        },
        "criteria": {
            "leaderboard": {"what": "A ranked list of members by a number, or the single top or bottom member", "examples": ["top 10 shutcoin users", "who's got the most xp", "richest members", "who's lost the most this week", "biggest yapper", "who's been shut the most", "whats the single biggest casino win", "biggest casino win in the server"]},
            "person": {"what": "One member's own figure or date", "examples": ["how much xp does steven have", "how many shutcoins have I got", "what rank is @johnny", "when did steven first show up", "when was kim last here"]},
            "compare": {"what": "Two members set against each other on a number", "examples": ["who has more ukpence, me or steven", "compare my xp with kim's"]},
            "total": {"what": "One number for the whole server", "examples": ["how much ukpence is in circulation", "how many messages were sent today", "total badges handed out"]},
            "list": {"what": "A list of things or a fact sheet, not a single number", "examples": ["what badges has steven got", "what's in the house bank", "what counties does kim own", "what predictions are open", "who has the warden badge", "who owns yorkshire", "what did johnny say last", "fetch me stats about steven", "kim's stats"]},
            "closest": {"what": "The members whose figure is nearest to a target number stated in the message", "examples": ["who has closest to 100k xp", "who's nearest to a million ukp", "who has about 50 shutcoins", "who is closest to 10,000 messages"]},
            "between": {"what": "A figure that runs FROM one named member TO another: money paid between them, head-to-head wins, counties gifted", "examples": ["how much ukpence has steven paid to kim", "how many times has johnny beaten kim at connect 4", "how many counties has kim given steven", "what's the head to head between me and @X"]},
            "none": {"what": "Not a records question"},
        },
    },
    "data_list": {
        "type": "choice",
        "instructions": "If `message.text` asks for a list of things or a fact sheet from the server's records (`data_shape` list), which one? Otherwise none.",
        "criteria": lists_for_jev(),
    },
    "data_source": {
        "type": "choice",
        "instructions": "For a question about UKP earned or spent, does `message.text` name one source of the money? all when it doesn't.",
        "criteria": sources_for_jev(),
    },
    "data_limit": {
        "type": "choice",
        "instructions": "How many entries does `message.text` ask for? A stated number ('top 10', 'the five richest'); single when it asks who THE top or bottom member is; not_given when a list is wanted with no number, or it isn't a ranked list. A correction to a records answer the bot just gave keeps that answer's length (see `replied_to`) unless it says otherwise.",
        "criteria": _DATA_LIMIT_OPTIONS,
    },
    "data_lowest": {
        "type": "noul",
        "instructions": "Does `message.text` ask for the LOWEST, least, worst, poorest or bottom end rather than the highest?",
        "criteria": {
            "true": {"examples": ["who's the poorest", "bottom 5 by xp", "who's lost the most", "least active members", "who has the fewest badges"]},
            "false": {"what": "Highest, most, richest, best, top, or no direction stated"},
        },
    },
    "data_window": {
        "type": "choice",
        "instructions": "What time window does `message.text` name for the figure? all_time when none is stated.",
        "criteria": {
            "all_time": "No period stated, or 'ever', 'all time', 'overall'",
            "today": "Today, the last 24 hours, tonight",
            "week": "This week, the last 7 days, recently",
            "month": "This month, the last 30 days",
            OTHER_PERIOD: "A specific period none of the above covers: yesterday, last week or last month as a finished period, a named day, date or month, between two dates",
        },
    },
    "data_game": {
        "type": "choice",
        "instructions": "Does `message.text` name one particular casino or PvP game for the figure? any when it doesn't.",
        "criteria": _DATA_GAME_OPTIONS,
    },
    "data_subject": {
        "type": "choice",
        "instructions": "For a records question about a specific member (`data_shape` person), who is it about?",
        "criteria": {
            "caller": {"what": "The person sending the message: me, my, I, myself", "examples": ["how much xp have I got", "what's my balance"]},
            "mentioned_user": {"what": "A user @mentioned in the message (see `message.mentioned_users`)"},
            "someone_named": {"what": "A member referred to by name or nickname without an @mention", "examples": ["how many shutcoins does steven have", "kim's xp"]},
            "not_applicable": {"what": "Not about one specific member, or not a records question"},
        },
    },
})

_NOUL_KEYS = ("text_creation", "delegation", "attachment_modification", "bot_self", "random_pick", "group", "follow_up_image", "live_query", "data_lowest", "stats_opinion", "data_multi", "server_records", "shut_request")
ACTIONS = ("generate", "edit", "reply")
DATA_SHAPES = SHAPES + ("none",)
DATA_SUBJECTS = ("caller", "mentioned_user", "someone_named", "not_applicable")


@dataclass(frozen=True)
class MentionSignals:
    """One batch of answers about a mention. Nouls are probabilities of yes; see `says()`."""

    action: str
    action_confidence: float
    action_probabilities: Dict[str, float]
    text_creation: float
    delegation: float
    attachment_modification: float
    bot_self: float
    random_pick: float
    group: float
    follow_up_image: float
    live_query: float
    data_lowest: float
    stats_opinion: float
    data_multi: float
    server_records: float
    group_count: Optional[int]
    data_metric: str = "none"
    data_metric_confidence: float = 0.0
    data_shape: str = "none"
    data_shape_confidence: float = 0.0
    data_limit: Optional[int] = None
    data_window: str = "all_time"
    data_game: Optional[str] = None
    data_subject: str = "not_applicable"
    data_list: str = "none"
    data_list_confidence: float = 0.0
    data_source: Optional[str] = None
    shut_request: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def says(self, name: str) -> bool:
        """Whether a yes/no signal clears the threshold. Only valid for the Noul fields."""
        if name not in _NOUL_KEYS:
            raise KeyError(name)
        return float(getattr(self, name)) >= NOUL_THRESHOLD

    def confident_reply(self) -> bool:
        """True when the message so clearly wants text that the gpt-4o planner can be skipped."""
        return self.action == "reply" and self.action_confidence >= REPLY_GATE_CONFIDENCE

    @property
    def records_sure(self) -> bool:
        """The separate server_records Noul agrees this is about the server's own records."""
        return self.server_records >= NOUL_THRESHOLD

    @property
    def list_sure(self) -> bool:
        if self.data_list == "none":
            return False
        bar = RECORDS_METRIC_CONFIDENCE if self.records_sure else DATA_QUERY_CONFIDENCE
        return self.data_list_confidence >= bar

    @property
    def effective_shape(self) -> str:
        """The shape to answer in. A confident list pick wins whenever the shape is 'list' or no metric was
        picked: "what's in the house bank" comes back shape total with metric none and list bank, and the
        list is the only one of the three that names something the code can produce."""
        list_sure = self.list_sure
        metric_sure = self.metric_sure
        if list_sure and (self.data_shape == "list" or not metric_sure):
            return "list"
        if self.data_shape == "list":
            return "none"
        if self.data_shape == "none":
            if self.data_metric != "none" and self.data_metric_confidence >= DEFAULT_SHAPE_METRIC_CONFIDENCE:
                return "leaderboard"
            # The records Noul says it IS a records question even though the shape pick said none: answer in
            # the shape the subject implies, a member's own figure or the top of the board.
            return self._records_default_shape() if (self.records_sure and metric_sure) else "none"
        if self.data_shape_confidence >= DATA_QUERY_CONFIDENCE:
            return self.data_shape
        if (self.data_metric != "none" and self.data_metric_confidence >= SURE_METRIC_CONFIDENCE
                and self.data_shape_confidence >= SHAPE_WITH_SURE_METRIC_CONFIDENCE):
            return self.data_shape
        if self.records_sure and metric_sure:
            return self.data_shape if self.data_shape_confidence >= RECORDS_SHAPE_CONFIDENCE else self._records_default_shape()
        return "none"

    def _records_default_shape(self) -> str:
        return "person" if self.data_subject in ("caller", "mentioned_user", "someone_named") else "leaderboard"

    @property
    def metric_sure(self) -> bool:
        if self.data_metric == "none":
            return False
        if self.data_metric_confidence >= DATA_QUERY_CONFIDENCE:
            return True
        if self.records_sure and self.data_metric_confidence >= RECORDS_METRIC_CONFIDENCE:
            return True
        return (self.data_shape not in ("none", "list") and self.data_shape_confidence >= SURE_SHAPE_CONFIDENCE
                and self.data_metric_confidence >= METRIC_WITH_SURE_SHAPE_CONFIDENCE)

    def data_query_requested(self) -> bool:
        """True when Jev clearly picked something the code can fetch: answer from the database, not a model.

        Never for a picture: "draw the top 5 richest as pigs" wants the roster drawn, not a table. Never for a
        period the menu can't express either: that table would be for the wrong window.
        """
        if self.action != "reply" or self.data_window == OTHER_PERIOD:
            return False
        shape = self.effective_shape
        if shape == "list":
            return True
        if shape == "none":
            return False
        return self.metric_sure

    def as_intent(self) -> Dict[str, Any]:
        """The shape `classify_mention_intent` returned, so the fallback path consumes Jev unchanged.

        The classifier named the subject; Jev only knows the kinds it was asked about, so anything
        that is not the bot, a random pick or a group is left to mention/name resolution downstream.
        """
        if self.says("bot_self"):
            subject = "bot"
        elif self.says("random_pick"):
            subject = "random"
        elif self.says("group"):
            subject = "group"
        else:
            subject = None
        return {
            "intent": self.action,
            "subject": subject,
            "subject_name": None,
            "reason": f"jev {self.summary()}",
            "input_tokens": 0,
            "output_tokens": 0,
        }

    def summary(self) -> str:
        """Compact one-line rendering for the logs."""
        flags = " ".join(f"{k}={getattr(self, k):.2f}" for k in _NOUL_KEYS)
        count = f" count={self.group_count}" if self.group_count else ""
        data = ""
        if self.data_metric != "none" or self.data_shape != "none" or self.data_list != "none":
            data = (f" data={self.data_metric}({self.data_metric_confidence:.2f})/{self.data_shape}({self.data_shape_confidence:.2f})"
                    f"/{self.data_list}({self.data_list_confidence:.2f}) limit={self.data_limit} window={self.data_window}"
                    f" game={self.data_game} source={self.data_source} subject={self.data_subject}")
        return f"action={self.action}({self.action_confidence:.2f}) {flags}{count}{data}"


def build_state(
    prompt: str,
    *,
    caller_name: str,
    mentioned_names: Optional[List[str]] = None,
    has_reply_ref: bool = False,
    replied_to_text: Optional[str] = None,
    replied_to_author: Optional[str] = None,
    reply_chain: Optional[List[Tuple[str, str]]] = None,
    has_attached_image: bool = False,
    has_recent_bot_image: bool = False,
    recent_bot_image_prompt: Optional[str] = None,
    recent_history: str = "",
) -> Dict[str, Any]:
    """The state Jev judges: the message with everything the old classifier was told, as named fields."""
    replied_to = None
    if replied_to_text or replied_to_author:
        replied_to = {"author": replied_to_author or "someone", "text": (replied_to_text or "").strip()[:500]}
    chain = [{"author": who, "text": (txt or "").strip()[:220]} for who, txt in (reply_chain or [])]
    return {
        "bot": BOT_DESCRIPTION,
        "server": SERVER_DESCRIPTION,
        "message": {
            "author": caller_name,
            "text": (prompt or "").strip(),
            "mentioned_users": list(mentioned_names or []),
            "is_discord_reply": bool(has_reply_ref),
            "attached_image": bool(has_attached_image),
        },
        "replied_to": replied_to,
        "reply_chain": chain,
        "bot_recent_image": {
            "posted": bool(has_recent_bot_image),
            "description": (recent_bot_image_prompt or "")[:300] if has_recent_bot_image else None,
        },
        "recent_chat": (recent_history or "").strip()[:1500],
    }


def parse_signals(answers: Dict[str, Any], usage: Optional[Dict[str, Any]] = None) -> Optional[MentionSignals]:
    """Turn the API's answers map into signals, or None if anything the code relies on is missing."""
    try:
        action_ans = answers["action"]
        action = action_ans["choice"]
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action!r}")
        probs = {k: float(v) for k, v in (action_ans.get("probabilities") or {}).items()}
        nouls = {k: float(answers[k]["noul"]) for k in _NOUL_KEYS}
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("Jev answers missing or malformed: %s", exc)
        return None

    group_count: Optional[int] = None
    count_ans = answers.get("group_count") or {}
    try:
        if float(count_ans.get("confidence", 0.0)) >= GROUP_COUNT_CONFIDENCE:
            picked = str(count_ans.get("choice", "not_given"))
            if picked == "more_than_12":
                group_count = MAX_GROUP_COUNT
            elif picked != "not_given":
                group_count = max(2, min(int(picked), MAX_GROUP_COUNT))
    except (TypeError, ValueError):
        group_count = None

    def choice(key: str, allowed, default: str) -> Tuple[str, float]:
        ans = answers.get(key) or {}
        picked = str(ans.get("choice", default))
        if picked not in allowed:
            picked = default
        try:
            conf = float(ans.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        return picked, conf

    metric_keys = set(QUESTIONS["data_metric"]["criteria"])
    data_metric, metric_conf = choice("data_metric", metric_keys, "none")
    data_shape, shape_conf = choice("data_shape", DATA_SHAPES, "none")
    limit_pick, limit_conf = choice("data_limit", set(_DATA_LIMIT_OPTIONS), "not_given")
    if limit_pick == "single" and limit_conf >= GROUP_COUNT_CONFIDENCE:
        data_limit: Optional[int] = SINGLE_ANSWER_LIMIT
    elif limit_pick not in ("not_given", "single") and limit_conf >= GROUP_COUNT_CONFIDENCE:
        data_limit = int(limit_pick)
    else:
        data_limit = None
    data_window, _ = choice("data_window", set(WINDOWS) | {OTHER_PERIOD}, "all_time")
    game_pick, _ = choice("data_game", set(_DATA_GAME_OPTIONS), "any")
    data_subject, _ = choice("data_subject", DATA_SUBJECTS, "not_applicable")
    data_list, list_conf = choice("data_list", set(QUESTIONS["data_list"]["criteria"]), "none")
    source_pick, _ = choice("data_source", set(QUESTIONS["data_source"]["criteria"]), "all")

    usage = usage or {}
    return MentionSignals(
        action=action,
        action_confidence=float(action_ans.get("confidence", 0.0)),
        action_probabilities=probs,
        group_count=group_count,
        data_metric=data_metric,
        data_metric_confidence=metric_conf,
        data_shape=data_shape,
        data_shape_confidence=shape_conf,
        data_limit=data_limit,
        data_window=data_window,
        data_game=None if game_pick == "any" else game_pick,
        data_subject=data_subject,
        data_list=data_list,
        data_list_confidence=list_conf,
        data_source=None if source_pick == "all" else source_pick,
        input_tokens=int(usage.get("input_tokens", 0) or 0),
        output_tokens=int(usage.get("output_tokens", 0) or 0),
        **nouls,
    )


async def judge_mention(
    prompt: str,
    *,
    caller_name: str,
    mentioned_names: Optional[List[str]] = None,
    has_reply_ref: bool = False,
    replied_to_text: Optional[str] = None,
    replied_to_author: Optional[str] = None,
    reply_chain: Optional[List[Tuple[str, str]]] = None,
    has_attached_image: bool = False,
    has_recent_bot_image: bool = False,
    recent_bot_image_prompt: Optional[str] = None,
    recent_history: str = "",
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> Optional[MentionSignals]:
    """Ask Jev the whole question batch about one mention. None means "no verdict, do what you did before"."""
    key = api_key or os.getenv("TYPESAFE_API_KEY")
    if not key or not (prompt or "").strip():
        return None

    payload = {
        "model": MENTION_SIGNALS_MODEL,
        "state": build_state(
            prompt,
            caller_name=caller_name,
            mentioned_names=mentioned_names,
            has_reply_ref=has_reply_ref,
            replied_to_text=replied_to_text,
            replied_to_author=replied_to_author,
            reply_chain=reply_chain,
            has_attached_image=has_attached_image,
            has_recent_bot_image=has_recent_bot_image,
            recent_bot_image_prompt=recent_bot_image_prompt,
            recent_history=recent_history,
        ),
        "questions": QUESTIONS,
    }
    body = await _post(payload, key, session=session, timeout=timeout)
    if not isinstance(body, dict):
        return None
    signals = parse_signals(body.get("answers") or {}, body.get("usage") or {})
    if signals is not None:
        logger.info("Jev on %r: %s", (prompt or "")[:80], signals.summary())
    return signals


async def judge_option(
    prompt: str,
    options: Dict[str, Any],
    *,
    what: str,
    instructions: str,
    none_means: str,
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
    max_options: int = 120,
    context: Optional[Dict[str, Any]] = None,
) -> Tuple[Any, int, int]:
    """One Choice over real candidates: (the chosen option's value or None, input_tokens, output_tokens).

    A second, tiny call for things the first verdict cannot name: a member from the people
    directory, a badge, a county. Selecting from a list is the point: Jev can pick a name it
    could never spell, and it cannot answer with something that does not exist.
    """
    key = api_key or os.getenv("TYPESAFE_API_KEY")
    if not key or not (prompt or "").strip() or not options:
        return None, 0, 0
    labels = [str(k).strip() for k in options if str(k).strip()][:max_options]
    if not labels:
        return None, 0, 0
    criteria: Dict[str, Any] = {"none": none_means}
    criteria.update({label: None for label in labels})
    state: Dict[str, Any] = {"message": (prompt or "").strip(), what: labels}
    state.update(context or {})
    payload = {
        "model": MENTION_SIGNALS_MODEL,
        "state": state,
        "questions": {"which": {"type": "choice", "instructions": instructions, "criteria": criteria}},
    }
    body = await _post(payload, key, session=session, timeout=timeout)
    if not isinstance(body, dict):
        return None, 0, 0
    usage = body.get("usage") or {}
    in_tok, out_tok = int(usage.get("input_tokens", 0) or 0), int(usage.get("output_tokens", 0) or 0)
    ans = (body.get("answers") or {}).get("which") or {}
    picked = ans.get("choice")
    try:
        conf = float(ans.get("confidence", 0.0))
    except (TypeError, ValueError):
        conf = 0.0
    logger.info("Jev pick (%s) on %r: %r (%.2f)", what, (prompt or "")[:80], picked, conf)
    if picked in options and picked != "none" and conf >= NAMED_SUBJECT_CONFIDENCE:
        return options[picked], in_tok, out_tok
    return None, in_tok, out_tok


async def judge_named_subject(
    prompt: str,
    candidates: List[Tuple[str, int]],
    *,
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> Tuple[Optional[int], int, int]:
    """Which member of the people directory a records question names. (user_id or None, input_tokens, output_tokens)."""
    by_label: Dict[str, int] = {}
    for name, uid in candidates:
        label = (name or "").strip()
        if not label or not isinstance(uid, int):
            continue
        if label in by_label and by_label[label] != uid:
            label = f"{label} ({uid})"
        by_label.setdefault(label, uid)
        if len(by_label) >= 80:
            break
    return await judge_option(
        prompt, by_label, what="members",
        instructions="Which of `members` is the person `message` asks about? Match names, nicknames, partial names and misspellings; none if they are not listed.",
        none_means="The person asked about is not in the list, or the message is not about one particular person",
        api_key=api_key, session=session, timeout=timeout,
    )


async def judge_identify(
    prompt: str,
    entries: Dict[str, int],
    *,
    previous_answer: str = "",
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
) -> Tuple[Optional[int], int, int]:
    """Which entry of the bot's previous records answer a follow-up asks about: "who is clown", "tag them",
    "ping number 5". (user_id or None, tokens in, tokens out)."""
    return await judge_option(
        prompt, dict(entries), what="entries",
        instructions=("Does `message` ask who one of `entries` (names from the bot's previous answer, see `previous_answer`) "
                      "is, or to tag, ping or mention one of them? They may be named, given by place in the list, or be "
                      "'them'/'him'/'her' meaning whoever was just being discussed. Pick that entry; none if the message "
                      "is about nothing in the list."),
        none_means="The message does not ask to identify or tag one of the listed entries",
        api_key=api_key, session=session,
        context={"previous_answer": (previous_answer or "")[:1200]},
    )


async def judge_pick(
    prompt: str,
    names: List[str],
    *,
    what: str,
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
) -> Tuple[Optional[str], int, int]:
    """Which named thing (a badge, a county) a records question is about. (name or None, tokens in, tokens out)."""
    return await judge_option(
        prompt, {n: n for n in names}, what=what,
        instructions=f"Which of `{what}` does `message` ask about? Match names, nicknames, partial names and misspellings; none if it is not listed.",
        none_means="Not one of the listed names, or the message is not about one in particular",
        api_key=api_key, session=session,
    )


async def judge_yes_no(
    text: str,
    *,
    instructions: str,
    true_examples: List[str],
    false_what: str,
    context: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
    session: Optional[aiohttp.ClientSession] = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> Optional[float]:
    """One standalone Noul about a piece of text: the probability of yes, or None when Jev can't answer."""
    key = api_key or os.getenv("TYPESAFE_API_KEY")
    if not key or not (text or "").strip():
        return None
    state: Dict[str, Any] = {"message": (text or "").strip()[:1000]}
    state.update(context or {})
    payload = {
        "model": MENTION_SIGNALS_MODEL,
        "state": state,
        "questions": {"answer": {"type": "noul", "instructions": instructions,
                                 "criteria": {"true": {"examples": true_examples}, "false": {"what": false_what}}}},
    }
    body = await _post(payload, key, session=session, timeout=timeout)
    try:
        return float(body["answers"]["answer"]["noul"])
    except (KeyError, TypeError, ValueError):
        return None


def _flat(d: Any) -> str:
    """A Jev criterion ({what, examples} or a string) as one line of text."""
    if d is None:
        return ""
    if isinstance(d, str):
        return d
    if isinstance(d, dict):
        out = str(d.get("what") or "")
        ex = d.get("examples") or []
        if ex:
            out = (out + " " if out else "") + "Examples: " + " | ".join(map(str, ex))
        return out
    return str(d)


def _flat_instructions(i: Any) -> str:
    """Jev instructions can be a string, a list, or {question, rules: [...]}; Gemini takes text."""
    if isinstance(i, str):
        return i
    if isinstance(i, list):
        return "\n".join(_flat_instructions(x) for x in i)
    if isinstance(i, dict):
        out = str(i.get("question") or i.get("what") or "")
        for k, v in i.items():
            if k in ("question", "what"):
                continue
            if isinstance(v, list):
                out += f"\n{str(k).capitalize()}:\n" + "\n".join("- " + _flat_instructions(x) for x in v)
            else:
                out += f"\n{str(k).capitalize()}: {_flat_instructions(v)}"
        return out
    return str(i)


def to_gemini_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Translate a Jev System One payload into a gemini-decision-2 request. Answers come back in the same shape."""
    questions: Dict[str, Any] = {}
    for name, q in (payload.get("questions") or {}).items():
        crit = q.get("criteria") or {}
        g: Dict[str, Any] = {"type": q.get("type"), "instructions": _flat_instructions(q.get("instructions", ""))}
        if q.get("type") == "noul":
            if crit:
                g["criteria"] = {"true_description": _flat(crit.get("true")) or "Yes",
                                 "false_description": _flat(crit.get("false")) or "No"}
        else:
            g["criteria"] = {str(opt): _flat(desc) for opt, desc in crit.items()}
        questions[name] = g
    text = "Fields referred to in the questions (JSON):\n" + json.dumps(payload.get("state"), ensure_ascii=False, default=str)
    return {"model": GEMINI_DECISION_MODEL, "input": text, "questions": questions}


async def _post_gemini(payload: Dict[str, Any], key: str, session: aiohttp.ClientSession, timeout: float) -> Any:
    """One gemini-decision-2 request, one retry on a blip. Returns a Jev-shaped body or None."""
    body = to_gemini_payload(payload)
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    for attempt in (1, 2):
        try:
            async with session.post(GEMINI_DECISIONS_URL, json=body, headers=headers,
                                    timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status == 200:
                    out = await resp.json()
                    if not isinstance(out, dict) or not isinstance(out.get("answers"), dict):
                        logger.warning("Gemini decision: no answers in body")
                        return None
                    usage = dict(out.get("usage") or {})
                    usage.setdefault("input_tokens", int(usage.get("total_input_tokens", 0) or 0))
                    usage.setdefault("output_tokens", 0)
                    out["usage"] = usage
                    out["backend"] = "gemini"
                    return out
                text = (await resp.text())[:300]
                if (resp.status == 429 or resp.status >= 500) and attempt == 1:
                    logger.warning("Gemini decision HTTP %s (attempt 1): %s", resp.status, text)
                    await asyncio.sleep(0.3)
                    continue
                # A 400 here is usually a safety block on the input; Jev gets the batch instead.
                logger.warning("Gemini decision HTTP %s: %s", resp.status, text)
                return None
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logger.warning("Gemini decision request failed (attempt %d): %s", attempt, exc)
            if attempt == 1:
                await asyncio.sleep(0.3)
                continue
            return None
    return None


async def _post(payload: Dict[str, Any], key: str, *, session: Optional[aiohttp.ClientSession], timeout: float) -> Any:
    """Answer a typed-question batch: gemini-decision-2 first, Jev if Gemini can't. Returns the JSON body or None.

    `key` is the TypeSafe key, used only for the Jev fallback. Gemini uses GEMINI_TOKEN, the key the bot's other
    Gemini calls already bill to.
    """
    gemini_key = os.getenv("GEMINI_TOKEN")
    if DECISION_BACKEND == "gemini" and gemini_key:
        own = session is None
        s = aiohttp.ClientSession() if own else session
        try:
            out = await _post_gemini(payload, gemini_key, s, timeout)
        finally:
            if own:
                await s.close()
        if out is not None:
            return out
        if not key:
            return None
        logger.info("Gemini decision unavailable; falling back to Jev")
    return await _post_jev({**payload, "model": JEV_MODEL}, key, session=session, timeout=timeout)


async def _post_jev(payload: Dict[str, Any], key: str, *, session: Optional[aiohttp.ClientSession], timeout: float) -> Any:
    """One System One request with a single retry on a blip. Returns the JSON body or None."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession()
    body: Any = None
    try:
        for attempt in (1, 2):
            try:
                async with session.post(
                    TYPESAFE_URL, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout),
                ) as resp:
                    if resp.status == 200:
                        body = await resp.json()
                        break
                    text = (await resp.text())[:300]
                    # 429 and 529 are the service asking for a moment; anything else 5xx is a blip worth one
                    # more go. A 4xx is our payload's fault and will not improve on retry.
                    if resp.status in (429, 529) or resp.status >= 500:
                        logger.warning("Jev HTTP %s (attempt %d): %s", resp.status, attempt, text)
                        if attempt == 1:
                            await asyncio.sleep(0.3)
                            continue
                    else:
                        logger.warning("Jev HTTP %s: %s", resp.status, text)
                    return None
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.warning("Jev request failed (attempt %d): %s", attempt, exc)
                if attempt == 1:
                    await asyncio.sleep(0.3)
                    continue
                return None
    finally:
        if own_session:
            await session.close()
    return body
