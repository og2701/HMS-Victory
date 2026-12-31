import os
import sys

# --- Base Directory for Absolute Paths ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# --- Core Bot Settings ---
GUILD_ID = 959493056242008184
CHROME_PATH = os.getenv("CHROME_PATH", "/usr/bin/google-chrome")

# --- Feature Toggles & Limits ---
SHUTCOIN_ENABLED = True
ROAST_DAILY_LIMIT = 4  # per-user /roast uses per UTC day (oggers exempt)
GLAZE_DAILY_LIMIT = 4  # per-user /glaze uses per UTC day (oggers exempt)
# Prediction view style (checked in priority order):
#   PREDICTION_CV2_ENABLED   - native Components V2 layout: one block per outcome
#                              with stats, a Bet button and a coloured proportion
#                              bar image. All native components (crisp on mobile).
#   PREDICTION_IMAGE_ENABLED - custom HTML→PNG card (templates/prediction_card.html).
#                              NOTE: it's an image Discord downscales, so it renders
#                              small/hard-to-read on mobile - kept for reference only.
#   (neither)                - the standard Discord embed (default).
# Where generated images are parked so ephemeral messages can link them instead of
# attaching them (see lib/core/image_host.py). The 'Rendered images' thread - somewhere
# nobody reads, since a puzzle posts a board here on every answer. 0 falls back to the
# bot-usage log.
IMAGE_HOST_CHANNEL_ID = 1534163732656033932
# Whether to use that hosted-link route at all. Off since 11 Sep 2026: Discord stopped
# rendering embeds that point at a hosted attachment link on ephemeral messages - the
# board came up as a tiny grey tile with the Guess button under it, for Wordle and the
# crossword alike, even though the links themselves were valid and loaded fine in a
# browser. With this off the PNG is attached to the ephemeral directly, which is slower
# to appear but always appears. Flip it back on if Discord starts rendering them again.
IMAGE_HOST_ENABLED = False

PREDICTION_CV2_ENABLED = True
PREDICTION_IMAGE_ENABLED = False

# Both colour switches below go live together at ROLE_COLOURS_GO_LIVE (UK time): Christmas morning 2026, so everyone
# wakes up to the new colours (Hadidas and Oggers, 11 Nov 2026). Before then the flags do nothing; a one-off job at
# that minute puts winter and Christmas up. Set a flag False to turn its switching off again.
ROLE_COLOURS_GO_LIVE = "2026-12-25 00:00"

# Seasonal colours for the 20 chat level roles (lib/features/seasonal_rank_colours.py): switched on the 1st of
# Mar/Jun/Sep/Dec and checked at boot. Turning it off after a season has gone up puts the original colours back
# at the next boot.
SEASONAL_RANK_COLOURS_ENABLED = True

# Holiday colours for the staff roles, Server Booster and VIP (lib/features/holiday_role_colours.py): Halloween,
# Christmas and Easter recolour all of them; New Year, Valentine's, St David's, St George's, Bonfire Night and
# St Andrew's recolour boosters and VIPs only. Honourary Brit follows boosters. Checked at 00:00 UK daily and at boot. Turning it off while a holiday
# is up puts the usual colours back at the next run.
HOLIDAY_ROLE_COLOURS_ENABLED = True

# --- Blackjack (vs-the-house) ---
#   BLACKJACK_ENABLED        - master toggle for the /blackjack command.
#   BLACKJACK_IMAGE_ENABLED  - render the premium HTML→PNG felt table each action
#                              (templates/casino_felt.html). When off - or if a
#                              render raises - the game falls back to a native
#                              Components V2 text layout (mobile-crisp, zero render
#                              cost). Mirrors the PREDICTION_* dual-path design.
BLACKJACK_ENABLED = True
BLACKJACK_IMAGE_ENABLED = True
BLACKJACK_MIN_BET = 5
BLACKJACK_MAX_BET = 10_000

# --- Higher or Lower (vs-the-house card ladder) ---
# Each correct guess pays a fraction (HIGHERLOWER_PAYOUT_FACTOR) of the fair odds,
# so every step carries a small house edge; the more you ride, the more the house
# edges in - cash out to lock winnings. Same dual image/native render path as above.
HIGHERLOWER_ENABLED = True
HIGHERLOWER_IMAGE_ENABLED = True
HIGHERLOWER_MIN_BET = 5
HIGHERLOWER_MAX_BET = 10_000
HIGHERLOWER_PAYOUT_FACTOR = 0.98   # house edge per correct guess = 1 - this (2%/step, was 5%)
# A direction is only offered if there are cards in that direction. Correct guesses
# always pay at least 1.01x to ensure positive growth on near-certain cards (e.g. Ace/King).
HIGHERLOWER_MIN_MULTIPLIER = 1.01

# --- Fruit Machine / Slots (vs-the-house) ---
SLOTS_ENABLED = True
SLOTS_IMAGE_ENABLED = True
SLOTS_MIN_BET = 1
SLOTS_MAX_BET = 10_000

# --- Video Poker / Jacks or Better (vs-the-house) ---
VIDEOPOKER_ENABLED = True
VIDEOPOKER_IMAGE_ENABLED = True
VIDEOPOKER_MIN_BET = 5
VIDEOPOKER_MAX_BET = 10_000

# --- Baccarat (Punto Banco), only in the activity (lib/activities/casino/games/baccarat.py): bet on Player,
# Banker or a tie; Banker pays less 5% commission, a tie 8:1, so the max bet scales to reserves ---
BACCARAT_ENABLED = True
BACCARAT_MIN_BET = 10
BACCARAT_MAX_BET = 10_000

# --- Red Dog / In-Between (vs-the-house) ---
REDDOG_ENABLED = True
REDDOG_IMAGE_ENABLED = True
REDDOG_MIN_BET = 5
REDDOG_MAX_BET = 10_000

# --- Three Card Poker (vs-the-house) ---
TCP_ENABLED = True
TCP_IMAGE_ENABLED = True
TCP_MIN_BET = 5
TCP_MAX_BET = 10_000

# --- European Roulette (single-zero, vs-the-house) ---
ROULETTE_ENABLED = True
ROULETTE_IMAGE_ENABLED = True
ROULETTE_MIN_BET = 5       # informational (min chip is the smallest CHIP_SIZE)
ROULETTE_MAX_BET = 10_000  # max total stake across all bets on one spin

# Mines: reveal gems on a 5x5 grid, cash out before hitting a mine.
MINES_ENABLED = True
MINES_MIN_BET = 5
MINES_MAX_BET = 5_000
MINES_DEFAULT_MINES = 3       # default bomb count when /mines is called without one
MINES_HOUSE_EDGE = 0.02       # fraction of the stake the house keeps (EV-constant)
MINES_MAX_WIN = 0             # payout ceiling; 0 = no cap (a lucky board pays the full
                              # multiplier - if the bank can't cover it, credit_from_bank
                              # mints the win and logs CRITICAL; amend the supply after)

# Chest Upgrade - a linear "press your luck" ladder. Open the free Wood chest (1x), then
# choose, tier by tier, whether to risk it to upgrade; a failed upgrade shatters the chest
# and the whole stake is lost. Each upgrade carries a flat CHEST_HOUSE_EDGE, so the success
# odds are DERIVED from the multipliers below - every push is equally house-favoured, so there
# is no exploitable stopping point (the edge is the same wherever the player cashes out).
CHEST_ENABLED = True
CHEST_MIN_BET = 5
CHEST_MAX_BET = 1_000
CHEST_HOUSE_EDGE = 0.05       # flat edge per upgrade; odds are computed from this + multipliers
CHEST_MAX_WIN = 0             # payout ceiling; 0 = no cap (max bet already bounds the 8x payout)
# (name, emoji, cash-out multiplier). The first tier is the free starting chest at 1.0x;
# success odds to reach each later tier are derived from CHEST_HOUSE_EDGE, not stored.
CHEST_TIERS = [
    ("Wood", "🪵", 1.0),
    ("Silver", "🥈", 1.8),
    ("Gold", "🥇", 3.5),
    ("Diamond", "💎", 8.0),
]

# --- Darts (vs-the-house "darts blackjack") --------------------------------------
# Throw up to 3 darts; each lands on an AREA-WEIGHTED board region (singles common, trebles &
# doubles rare). Your score accumulates - Stand to bank a multiplier by how high you got, but go
# over DARTS_BUST and the throw busts (lose the stake). Optimal play (stand at 51+) leaves the
# house a ~7% edge; the maths live in scratch (optimal-stopping DP + sim).
DARTS_ENABLED = True
DARTS_MIN_BET = 5
DARTS_MAX_BET = 1_000
DARTS_DARTS = 3              # max darts per round
DARTS_BUST = 60             # a running total over this busts (lose the stake)
DARTS_MISS_PROB = 0.05      # chance a throw misses the board entirely (scores 0)
DARTS_MAX_WIN = 0           # payout ceiling; 0 = none (8x of the max bet already bounds it)
# (min_total, max_total, multiplier): standing with a total in a band pays that ×; below the
# first band's floor is a loss, over DARTS_BUST busts. Tuned to ~7% house edge under optimal play.
DARTS_PAYOUTS = [(34, 43, 1.0), (44, 51, 2.0), (52, 58, 4.0), (59, 60, 8.0)]

# --- Blockade Run (vs-the-house "crash") -----------------------------------------
# Your ship runs the enemy blockade. Each "Sail On" click pushes deeper and lifts the multiplier;
# Drop Anchor to bank stake×multiplier before a hidden, pre-rolled bust point sinks you (lose the
# stake). Player-paced (no timer), so edit latency never costs a click. The bust distribution
# bakes in a flat CRASH_HOUSE_EDGE, so every cash-out target carries the same edge - no exploitable
# strategy, only nerve. CRASH_MAX_MULT bounds the climb and the bank's tail exposure.
CRASH_ENABLED = True
CRASH_MIN_BET = 5
CRASH_MAX_BET = 1_000
CRASH_HOUSE_EDGE = 0.03      # baked into the bust distribution (edge is identical at any cash-out)
CRASH_MAX_MULT = 25.0        # auto-bank + bust ceiling (caps the climb and bank exposure)
CRASH_GROWTH = 1.15          # multiplier ×= this each Sail On (~2x in 5 pushes, 25x ceiling in ~23)

# --- The Glass Bridge (vs-the-house coin-flip ladder) ----------------------------
# Eight pairs of glass panels; one of each pair holds, the other drops you. Every panel
# crossed nearly doubles the payout and Cash Out banks it. The multiplier is derived, not
# tabulated: a step is a straight 50/50 so the fair payout doubles, and the house takes a
# flat GLASS_HOUSE_EDGE off each doubling - multiplier(n) = (2 * (1 - edge)) ** n. At 4%
# that is 1.92x rising to 184.68x across, and the edge is the same wherever you stop, so
# there is no exploitable place to get off.
GLASS_ENABLED = True
GLASS_IMAGE_ENABLED = True   # Chrome-rendered arena board; off falls back to the text walkway
GLASS_MIN_BET = 5
GLASS_MAX_BET = 500          # 184x top multiplier makes this the deepest bank exposure
GLASS_STEPS = 8              # pairs of panels between you and the far side
GLASS_HOUSE_EDGE = 0.04      # taken off every doubling; identical at every cash-out point
GLASS_MAX_WIN = 50_000       # only bites on a large stake actually crossing the whole thing

# Penalty Shootout (commands/economy/penalty.py)
PENALTY_ENABLED = True
PENALTY_MIN_BET = 5
PENALTY_MAX_BET = 1_000
PENALTY_HOUSE_EDGE = 0.02     # fraction of the stake the house keeps (EV-constant)
PENALTY_SCORE_PROB = 0.80     # P(score) per shot = an honest keeper saving a fair 1/5 of corners.
                              # Sets the ladder: 1.25x a goal, up to ~2.99x for a clean sheet.
PENALTY_MAX_WIN = 0           # payout ceiling; 0 = no cap (the ~2.99x top multiplier is already
                              # self-limiting, so a max bet can't dwarf the bank).

# Davy Jones' Locker, the activity's penny falls coin pusher (lib/activities/casino/games/pennyfalls.py). The
# machine runs on the player's screen, so the bot keeps count and caps what it will pay.
PENNYFALLS_ENABLED = True
PENNYFALLS_COIN = 10                 # UKPence a coin
PENNYFALLS_MIN_BET = 100             # a cup: 10 to 100 coins
PENNYFALLS_MAX_BET = 1_000
PENNYFALLS_SEED_COINS = 130          # on a new player's machine
PENNYFALLS_FLOOR = 45                # coins that always stay on the shelves (machines settle at 60-70)
PENNYFALLS_GOLD_COINS = 20           # a gold coin pays this many coins (200 UKP) when pushed off...
PENNYFALLS_GOLD_EVERY = 150          # ...and drops in after this many coins. Together they hand back
                                     # COINS / EVERY of what goes in (~13% here) against ~10% lost at
                                     # the sides, so the machine pays out a little more than it takes
                                     # (chosen 2026-10-03). EVERY 300 would put the house edge back.
PENNYFALLS_CUP_MAX_NET = 1_000       # the most one cup can win
PENNYFALLS_DAY_MAX_NET = 5_000       # the most a player can win in a day

# Plinko, only in the activity (lib/activities/casino/games/plinko.py): a ball drops through 12
# rows of pegs into a slot paying a multiple of the bet, at low, medium or high risk. The tables
# there keep about 3% for the house; high risk pays up to 150x, so the max bet scales to reserves.
PLINKO_ENABLED = True
PLINKO_MIN_BET = 10
PLINKO_MAX_BET = 10_000

# --- Skyrim (standalone persistent RPG - NOT a casino game, no UKPence anywhere) ---
# Every member gets a persistent Dovahkiin: skills that level by use, gear tiers, dragon
# souls and shout words. /skyrim opens an ephemeral hub; delves (dungeon runs) post as
# public boards. Progress always banks - only the septims in the delve satchel are at
# stake. Septims are an internal currency with no UKPence bridge, so this sits entirely
# outside the economy (no bank flows, no casino channel gate, no /casino listing).
SKYRIM_ENABLED = True
# Stamina regenerates on a timer rather than resetting at midnight, so there's no
# use-it-or-lose-it rush before the reset and a day away comes back as a stockpile
# instead of nothing. 4h regen is 6 a day at a steady pace; the cap is what you can bank
# by not playing. The Legacy 'Long Stride' boon adds +1 to the CAP (it used to be
# +1/day, which no longer means anything under a regen model).
SKYRIM_DELVE_REGEN_HOURS = 4       # one delve returns this often
SKYRIM_DELVE_MAX_STORED = 12       # two days of refills; play on your own schedule
SKYRIM_DELVES_PER_DAY = 3          # legacy: only used to convert old midnight-reset profiles
SKYRIM_DRAGON_MIN_LEVEL = 8        # dragon lairs appear as destinations from this level
SKYRIM_ALDUIN_MIN_LEVEL = 20       # Skuldafn (the Alduin fight) needs this level...
SKYRIM_ALDUIN_MIN_DRAGONS = 5      # ...plus all 3 shout words and this many dragons slain.
SKYRIM_ALDUIN_DRAGONS_PER_ECHO = 3  # each Alduin kill demands this many MORE dragons before a rematch
# Faction favour used to be strictly one per ISO week, which made the guild ladder a
# calendar rather than a game: Harbinger needed 8 real weeks no matter how hard you
# played, while everything else in the game could be rebuilt in days. The guild now
# sets the task again the moment you finish it, up to this many times a week, so an
# active player earns rank by playing. Repeat claims pay a reduced stipend (the coin
# is for the week's service, not per errand) - see engine.claim_faction.
SKYRIM_FACTION_FAVOUR_PER_WEEK = 3
# The game log: every meaningful action (delves, kills of note, purchases, pit bouts,
# duels, marches, builds, retirements...) is posted as compact one-liners to this
# thread - a full audit trail of who is doing what. Reactive only: lines are queued
# by the engine and flushed when the triggering interaction is handled; nothing is
# ever posted on a schedule. Set to 0 to disable.
SKYRIM_LOG_THREAD_ID = 1529065067553882133
                                   # One attempt per UK day, offered as a picker button only
                                   # (nothing in Skyrim ever posts on its own).

# One-time UKPence reward paid (from the bank) when a badge is earned, by rarity. A tier
# set to 0 pays nothing. Used by the live grant hook and scripts/backfill_badge_rewards.py.
BADGE_REWARDS = {"Bronze": 25, "Silver": 100, "Gold": 500, "Secret": 1000}

# --- UKP earning rewards (all paid from the house bank; supply stays at 800k) ---
TREE_CHANNEL_ID = 1142970908059910204
GROW_A_TREE_BOT_ID = 972637072991068220
TREE_WATER_REWARD = 20            # UKP for the first few waters of the day, then it decays
TREE_WATER_FULL_COUNT = 3         # this many waters/day at full reward; after that -1 each
                                  # water (20,..,19,18,...) down to a floor of 1 UKP, reset
                                  # at midnight UK. The decay self-limits, so no hard cap.

BENEFITS_THRESHOLD = 400          # only claimable while balance is under this
BENEFITS_MIN = 40                 # random payout range (always pays when eligible)
BENEFITS_MAX = 100                # one claim per UK calendar day (resets at midnight)
BENEFITS_LOOKBACK_DAYS = 1        # /pay sent in this window counts toward "effective wealth"
BENEFITS_BAN_RAMP = [1, 3, 7, 14]   # benefits-fraud cooldown (days), ramps per offence

# Wealth demurrage: a weekly "use it or lose it" charge on the portion of a balance ABOVE the
# threshold, paid to the bank (supply conserved). Unlike the progressive income wealth-tax
# (which only hits taxable bank-funded earnings), this taxes the STOCK - so it can't be dodged
# by earning through untaxed channels (gambling/predictions). A soft cap on hoarding: a balance
# settles where weekly demurrage == weekly income, i.e. ~ THRESHOLD + income/RATE. Only the
# excess above the threshold is ever charged, so normal players never feel it.
WEALTH_DEMURRAGE_ENABLED = True
# 10,000 deliberately matches the point where chat and Stage rewards taper to zero, so the
# rule reads as one line: above 10k you stop earning passively and start funding everyone
# else. At 20k it only ever caught two accounts and reclaimed ~1.7k/week, which wasn't
# enough to fund the dividend pot below.
WEALTH_DEMURRAGE_THRESHOLD = 10000   # only balance above this is charged
WEALTH_DEMURRAGE_RATE = 0.05         # fraction of the excess taken per weekly run (5%)
INACTIVITY_TAX_RATE = 0.20           # fraction of total balance taken per weekly run (20%)
# Taxes apply, and itemised statements show net transaction amounts directly.
STATEMENT_HIDE_TAX = False

# Economy-dormant tax: the chat-activity inactivity tax above only catches people who stopped
# TALKING. This catches the other half - people who still chat (so they dodge that one) but
# never gamble, shop, /pay or bond, and so accumulate from the faucets
# without ever returning anything. Charged ONLY on the excess above the floor, like demurrage,
# because the population is overwhelmingly small holders: a flat % would take a fifth of a
# casual chatter's 200 UKP to reach the handful of accounts that actually matter.
ECONOMY_DORMANT_TAX_ENABLED = True
ECONOMY_DORMANT_DAYS = 60            # no spending/risking activity for this long
ECONOMY_DORMANT_FLOOR = 100          # balance under this is exempt entirely
ECONOMY_DORMANT_RATE = 0.10          # fraction of the excess above the floor, per weekly run

# Anti-shuffle: all three taxes are charged on "effective wealth" = balance + UKP you've sent
# out − UKP you've been sent, over this window. Moving money onto an alt/friend (or splitting a
# hoard) therefore doesn't lower your tax base, and the recipient isn't double-charged for funds
# just passing through. Demurrage additionally bases the charge on your PEAK balance over the
# window, so dipping below the threshold right before the weekly snapshot doesn't help either.
TRANSFER_LOOKBACK_DAYS = 7
# Daily anti-shuffle cap: the most UKP one person can /pay to OTHER MEMBERS per UK day
# (resets at midnight). Pays to the bank are exempt - that's money leaving circulation, not
# shuffling. Caps how fast a hoard can be relocated across accounts to dodge demurrage.
DAILY_PAY_CAP = 10000
# House rake on player-vs-player pots (Connect 4, Battleship, wagers): the winner is paid the
# pot minus this %, which stays in the bank. Applied silently, only to genuine wins (never
# draws/refunds/vs-AI). Stops "stake and lose on purpose" being a free, uncapped, untaxed way
# to move UKP around the /pay cap and the wealth taxes - a thrown game now costs more than the
# demurrage it dodges.
PVP_RAKE_RATE = 0.05

# --- Bank reserve policy -------------------------------------------------------------
# The bank is a float, not an infinite faucet: every passive reward is paid out of it and
# the taxes above are what refill it. When reserves fall, DISCRETIONARY payouts (rewards
# the server chooses to give) scale down so the tax flow can catch up. Obligations - casino
# wins, refunds, bond maturities, anything already promised - are never scaled; you cannot
# shrink a bet someone has already won.
RESERVE_POLICY_ENABLED = True
# Reserves are FREE reserves: the bank's balance minus the bond principal it is holding for
# savers (reserve_policy.bank_reserves). That principal is owed back, so it must not make the
# bank look healthier than it is. The floor and tiers below were each lowered by 75,000 when
# this switched over (the bond book was ~76.6k), so the throttle reads the same on the day it
# shipped and only tightens as the bond book grows relative to the bank.
# A FLAT floor, deliberately not a % of live supply: if the mint ever fires, supply rises and
# a percentage floor would rise with it, tightening the throttle exactly when the bank has
# just been bailed out.
RESERVE_FLOOR = 5_000
# (free_reserves_at_or_below, multiplier applied to discretionary rewards). First match wins.
RESERVE_THROTTLE_TIERS = ((5_000, 0.25), (60_000, 0.50), (110_000, 0.75))
# Throttle alerts: when the throttle switches on, off, or moves tier, the bot posts once to
# RESERVE_ALERT_CHANNEL_ID and pings RESERVE_ALERT_USER_ID (see reserve_policy.check_throttle_alert).
# The alert only RELAXES once free reserves clear the tier ceiling by RESERVE_ALERT_HYSTERESIS,
# so reserves hovering on a threshold can't flap the channel. Tightening is announced at once.
# This margin affects the alert only; the reward throttle itself still follows the tiers exactly.
RESERVE_ALERT_ENABLED = True
RESERVE_ALERT_HYSTERESIS = 2_000
# Hard ceiling on total UKP in existence. The emergency mint (casino insolvency) may only
# ever raise supply to this; past it a win cannot be honoured and is logged CRITICAL rather
# than silently inflating the currency. 800k baseline -> at most 25% expansion, ever.
MAX_TOTAL_SUPPLY = 1_000_000

# Dynamic Max Bet scaling: cap single-win max exposure to a % of live Bank reserves
DYNAMIC_MAX_BET_ENABLED = True
MAX_EXPOSURE_PCT = 0.80        # max single-win payout capped at 80% of Bank liquid balance
DYNAMIC_MIN_MAX_BET = 500      # floor for dynamic max bet so table is always playable
# False: the casino's dynamic max bet / max payout keep reading the bank's whole balance (bond
# principal included), exactly as before free reserves existed. True: they read free reserves
# instead, which lowers the limits by roughly the bond book.
CASINO_EXPOSURE_EXCLUDES_BONDS = False

# --- Demurrage dividend ---------------------------------------------------------------
# Reclaimed hoard money is earmarked to pay for chat activity rewards, turning a wealth tax
# into a visible community payout. The pot is an EARMARK on the bank's existing balance, not
# a second wallet - no UKP is created, the supply invariant is untouched, and the counter just
# records how much of the bank is spoken for. Empty pot = no chat rewards until it refills.
DEMURRAGE_DIVIDEND_ENABLED = True
DEMURRAGE_DIVIDEND_PCT = 0.50     # share of each demurrage run diverted into the pot
# Pot level considered "healthy" - at or above this, chat rewards pay at their full rate; the
# frequency scales down linearly below it. Roughly one week of chat-reward spend.
DEMURRAGE_DIVIDEND_FULL_POT = 2_500
DEMURRAGE_DIVIDEND_MIN_RATE = 0.25   # floor on the scaling while the pot still has anything
# While the reserve throttle is on, the part of a discretionary reward it holds back is paid
# from the pot instead, so the player gets 100% (partial cover if the pot is short). Top-ups
# never draw the pot below THROTTLE_POT_TOPUP_FLOOR, which is kept for chat rewards.
THROTTLE_POT_TOPUP_ENABLED = True
THROTTLE_POT_TOPUP_FLOOR = 2_500


HOF_REWARD = 100                  # UKP DM'd to a message's author on Hall of Fame entry
TICKET_REWARD = 100               # UKP a staff member can grant a ticket's opener
DISBOARD_BOT_ID = 302050872383242240   # DISBOARD: the /bump bot
BUMP_REWARD = 50                  # UKP for the member who bumps the server on DISBOARD (max once per ~2h, DISBOARD's own cooldown)
# Welcoming pays for a reply, not for the word "welcome". Greeting a newcomer books a
# claim; the claim only pays once that newcomer answers you. Measured over three months
# of #general, 87.9% of welcomes were never followed by another word to that person, and
# the biggest welcomers had the worst follow-up rates - the old rule paid the greeting,
# so the cheapest way to earn was to type one word and move on.
WELCOME_REWARD = 10               # UKP for welcoming a new member - paid on the greeting
WELCOME_WINDOW_MINUTES = 15       # how long after a join a welcome still counts
WELCOME_MAX_WELCOMERS = 5         # only the first N welcomers per newcomer are paid
WELCOME_FOLLOWUP_REWARD = 15      # UKP for going back to that newcomer later
WELCOME_FOLLOWUP_MIN_HOURS = 1    # a follow-up has to be a separate occasion, not the same conversation
WELCOME_FOLLOWUP_WINDOW_HOURS = 48  # ...and still close enough to their join to matter

# Greeting pays straight away for almost everyone. Measured over three months, though,
# 87.9% of welcomes were never followed by another word to that person, and the heaviest
# welcomers had the worst follow-up rates - one greeted 155 newcomers and spoke again to
# 3% of them. So the payout is earned back rather than removed: go this many welcomes in
# a row without the newcomer ever replying or you ever going back to them, and your
# greeting stops paying up front and starts paying when they answer instead. Get a couple
# of real conversations and it goes back to paying immediately.
WELCOME_DRY_STREAK_LIMIT = 3      # consecutive welcomes that were answered and then dropped
                                  # before it tightens. Lower than it was, because a dry mark
                                  # now needs the greeter to have ignored a real reply.
WELCOME_REDEMPTION_ENGAGEMENTS = 2  # real interactions needed to get instant pay back
WELCOME_REPLY_WINDOW_MINUTES = 60 # while tightened, how long the greeter has to answer them back
# Off. Counting any message in the same channel as a response was tried and it defeats the
# point: in a busy channel a regular posts something within minutes whatever they are doing,
# so nobody would ever be marked. Answering means replying to them or naming them. Set a
# number of minutes here if that turns out to mark people who did reply, just not by
# pressing reply.
WELCOME_CONTINUE_WINDOW_MINUTES = 0
WELCOME_HISTORY_KEPT = 12         # rolling welcome outcomes remembered per member
# Channels whose messages can't enter the Hall of Fame (announcements etc. always get a
# lot of reactions but aren't organic HoF-worthy posts). Bot/webhook and Discord
# announcement-type channels are also excluded automatically in the HoF check.
HOF_EXCLUDED_CHANNELS = {959503403199905862, 1133386861033832448, 1279873633602244668}

# --- Bonds (fixed-term Treasury savings; interest paid from the bank) ---
BOND_ENABLED = True
# Tiered rates in basis points (100 bp = 1%), per term: term_days -> (bp on the first
# BOND_TIER_SPLIT UKP, bp on the rest). Each bond stores its own rates when it opens, so
# changing these never alters a bond already running. Longer terms pay more per week
# (30d 3.5%/wk, 7d 3%/wk, 3d 2.3%/wk on the first tier), so rolling short bonds never wins.
BOND_TERMS_BP = {3: (100, 50), 7: (300, 160), 30: (1500, 800)}
BOND_TIER_SPLIT = 5000               # the first-tier rate applies up to this much principal
BOND_MAX = 10000                     # max principal per bond (one active bond per user)
BOND_BOOK_LIMIT = 150_000            # total principal across all active bonds; new bonds past it are refused
BOND_COUNTS_FOR_DEMURRAGE = True     # bonded principal counts toward wealth demurrage (charged from the wallet only)
BOND_EARLY_PENALTY_PCT = 10          # early exit: forfeit interest + lose this % of principal
BOND_RATES_FOLLOW_THROTTLE = True     # new bonds get the term rates x the reserve throttle (0.75/0.5/0.25); running bonds keep theirs
BOND_FUNNEL_LOOKBACK_DAYS = 3        # UKP /pay-received in this window can't be bonded
                                     # (stops a whale funnelling UKP to alts to invest past the cap)

# --- File Paths & Directories ---
DATA_DIR = os.path.join(BASE_DIR, "data")
JSON_DATA_DIR = os.path.join(DATA_DIR, "json")

# Ensure directories exist
os.makedirs(JSON_DATA_DIR, exist_ok=True)
os.makedirs("daily_summaries", exist_ok=True)
os.makedirs("balance_snapshots", exist_ok=True)

XP_FILE = os.path.join(JSON_DATA_DIR, "chat_leaderboard.json")
ECONOMY_METRICS_FILE = os.path.join(JSON_DATA_DIR, "economy_metrics.json")
TREE_WATER_FILE = os.path.join(JSON_DATA_DIR, "tree_water_rewards.json")
BUMP_REWARD_FILE = os.path.join(JSON_DATA_DIR, "bump_rewards.json")
# Call of Duty x EE promotions send people from abroad into UK servers asking for EE codes. While this
# is on, the first time someone asks, Vic answers with a playful "none here, and asking is against the
# rules", times them out and reports it to the police station (lib/features/ee_codes.py). Switch it off
# once the promotion is over.
EE_CODE_REPLIES_ENABLED = False  # off: Oggers, 1 Dec 2026 (false positive timeout)
EE_CODE_TIMEOUT_MINUTES = 60  # askers are also timed out, with a Remove timeout button in the police station
EE_CODE_REPLIES_FILE = os.path.join(JSON_DATA_DIR, "ee_code_replies.json")  # who has already had the reply
WELCOME_REPUTATION_FILE = os.path.join(JSON_DATA_DIR, "welcome_reputation.json")  # per-member welcome outcomes
DM_SPAM_FLAG_FILE = os.path.join(JSON_DATA_DIR, "dm_spam_flags.json")  # members carrying Discord's unusual-DM flag, so we only report each one once
WELCOME_TRACKING_FILE = os.path.join(JSON_DATA_DIR, "welcome_tracking.json")  # pending newcomers + who's already been paid for welcoming them
GAME_PINNACLE_FILE = os.path.join(JSON_DATA_DIR, "game_pinnacles.json")  # per-user top-tier wins in the new games (for a secret cross-game badge)
BENEFITS_FILE = os.path.join(JSON_DATA_DIR, "benefits_claims.json")
HOF_REWARD_CLAIMS_FILE = os.path.join(JSON_DATA_DIR, "hof_reward_claims.json")  # last UK day each user earned HoF UKP
EARNED_SOURCES_FILE = os.path.join(JSON_DATA_DIR, "earned_sources.json")
WORDLE_STATE_FILE = os.path.join(JSON_DATA_DIR, "wordle_state.json")
CROSSWORD_STATE_FILE = os.path.join(JSON_DATA_DIR, "crossword_state.json")
SKYRIM_PROFILES_FILE = os.path.join(JSON_DATA_DIR, "skyrim_profiles.json")  # persistent Dovahkiin characters
SKYRIM_DAILY_FILE = os.path.join(JSON_DATA_DIR, "skyrim_daily.json")  # today's shared-dungeon results board
SKYRIM_GRAVEYARD_FILE = os.path.join(JSON_DATA_DIR, "skyrim_graveyard.json")  # fallen adventurers (corpses + obituary)
SKYRIM_WORLDBOSS_FILE = os.path.join(JSON_DATA_DIR, "skyrim_worldboss.json")  # the week's shared hunt (pooled HP + strikes)
ACTIVITY_PENNYFALLS_FILE = os.path.join(JSON_DATA_DIR, "activity_pennyfalls.json")  # Davy Jones' Locker boards (coins, golds, day net)

# --- County Balls (BallsDex-style collectibles: county balls spawn in chat, first
# correct guess catches; duplicates sell to the bank for UKPence) ---
COUNTY_ENABLED = False
COUNTY_SPAWN_CHANNELS = [1141037835445616640]  # bot-workshop while testing
COUNTY_SPAWN_CATEGORY = 0          # go-live: 959544877325115424 (General category); 0 = off
COUNTY_SPAWN_RANGE = (15, 30)      # qualifying messages per spawn; go-live: (180, 320)
                                   # (calibrated from daily summaries: ~3.9k msgs/day in
                                   # #general -> roughly 5 spawns quiet days, 11 typical, 20 busy)
COUNTY_SPAWN_MIN_GAP = 60          # seconds between spawns; go-live: 600
COUNTY_HINT_AFTER = 3              # wrong guesses before the spawn message gains a hint
COUNTY_SPAWN_WEIGHTS = {"common": 32, "uncommon": 14, "rare": 5, "epic": 3, "legendary": 2}
COUNTY_SELL_PRICES = {"common": 20, "uncommon": 60, "rare": 300, "epic": 750, "legendary": 2000}
COUNTY_STATE_FILE = os.path.join(JSON_DATA_DIR, "county_state.json")  # spawn counter + active spawn
COUNTY_ASSET_DIR = os.path.join("data", "counties")
COUNTY_ALLOWED_ROLE_IDS = []                    # roles allowed while gated (e.g. Deputy PM
                                                # 960538130761527386); [] = no role grants access
COUNTY_ALLOWED_USER_IDS = [404634271861571584]  # users allowed while gated (oggers). Gate is
                                                # active while either list is non-empty; empty
                                                # both to open the feature to everyone
COUNTY_DEX_IMAGE_ENABLED = True    # /county-dex renders the full-roster graphic; False = text embed
COUNTY_DEBUG_ANNOUNCE = True       # testing: after a spawn, post the answer (spoilered) in a
                                   # follow-up message - MUST be False for go-live
COUNTY_STAT_BONUS_RANGE = 20       # each caught instance rolls +/- this % on Clout and Grit
# --- Spayed (lib/features/ball_spay.py): bot-spam taken off people who only come for BallsDex.
# Someone is spayed with BALL_SPAY_MIN_CATCHES+ catches in the window and fewer than
# BALL_SPAY_MAX_MESSAGES counted messages anywhere else (counted the way XP is: one per two
# minutes, 2+ characters or media). The role comes off by itself after BALL_SPAY_LIFT_MESSAGES
# counted messages on BALL_SPAY_LIFT_DAYS different days since it went on.
BALL_SPAY_ENABLED = True
BALL_SPAY_LIVE = True              # False = the police station gets "would spay" and no roles move
BALL_SPAY_WINDOW_DAYS = 30
BALL_SPAY_MIN_CATCHES = 5
BALL_SPAY_MAX_MESSAGES = 10
BALL_SPAY_LIFT_MESSAGES = 30
BALL_SPAY_LIFT_DAYS = 5
# --- Active Members (lib/features/active_role.py): a ping role for whoever has been about lately.
# Active = posted or joined voice on ACTIVE_ROLE_MIN_DAYS+ different days in the window.
ACTIVE_ROLE_ENABLED = True
ACTIVE_ROLE_WINDOW_DAYS = 90
ACTIVE_ROLE_MIN_DAYS = 3
# Fletcher bot posts the same message-link summary HMS does; auto-delete its duplicate.
FLETCHER_DEDUPE_ENABLED = True
FLETCHER_BOT_ID = None            # set to Fletcher's user id for an exact match (optional)
FLETCHER_BOT_NAMES = ["fletcher"]  # otherwise matched by bot name
# HMS Wordle: one shared 5-letter word per UK day, dictionary-validated guesses.
# Same picture-via-CDN path as CROSSWORD_IMAGE_ENABLED.
WORDLE_IMAGE_ENABLED = True
WORDLE_ANSWERS_FILE = os.path.join("data", "words", "answers.txt")
WORDLE_VALID_FILE = os.path.join("data", "words", "valid.txt")
WORDLE_REWARDS = [200, 140, 100, 70, 45, 25]  # payout by number of guesses to solve (1..6)
# Climb HMS Victory (the activity's climb up the rigging): only a player's best height of the
# day pays, at CLIMB_RATE UKP a metre up to CLIMB_CAP. A height counts only up to what the time the
# bot saw allows, at CLIMB_MAX_SPEED metres a second (a strong run averages about 6). A new best
# is posted in the channel straight away, and that post is updated if it's beaten within 30 minutes.
# UKGuessr (lib/activities/guessr.py): three UK spots a day from Mapillary's 360° photos (MAPILLARY_TOKEN in .env, a
# free client token), a pin on the map for each; a flat GUESSR_REWARD UKP for finishing the day's three. GUESSR_LIVE
# opens it to everyone, with /guessr; False while it's being tried out: only GUESSR_TESTERS see its tile or can get in.
GUESSR_ENABLED = True
GUESSR_LIVE = True
GUESSR_TESTERS = [404634271861571584]  # oggers
GUESSR_REWARD = 10
CLIMB_ENABLED = True
CLIMB_RATE = 0.5
CLIMB_CAP = 150
CLIMB_MAX_SPEED = 9.0
CLIMB_MAX_HEIGHT = 20_000                      # no climb counts for more than this: only a backstop, the time and the
                                               # day's rigging (score_limits.climb_max) are what hold a climb to what's possible
# Spitfire (the activity's Flappy Bird style flight through the barrage balloons): the same
# rules as the climb, a point for each gap passed. It speeds up forever but never past 1.25 gaps
# a second, so SPITFIRE_MAX_SPEED (points a second, with room to spare) bounds a score by the time taken.
SPITFIRE_ENABLED = True
SPITFIRE_RATE = 3
SPITFIRE_CAP = 150
SPITFIRE_MAX_SPEED = 1.5
SPITFIRE_MAX_HEIGHT = 1_000
# Paperboy (lib/activities/daily_score.py): the score is the bot's own, from replaying the run's
# swipes through the game's rules (lib/activities/paperboy_sim.py): a point every 10 m and a point
# a paper (10 for a golden one).
PAPERBOY_ENABLED = True
PAPERBOY_RATE = 0.03                # UKP a point: the day's 150 at 5,000 points
PAPERBOY_CAP = 150
# ukplace activities: the games that run as Discord Activities, under the separate
# "ukplace activities" app. Its API runs inside this bot (lib/activities), reached through a
# Cloudflare Tunnel at ukplace.ogme.dev, and only starts once ACTIVITIES_CLIENT_ID,
# ACTIVITIES_CLIENT_SECRET, ACTIVITIES_BOT_TOKEN and ACTIVITIES_SESSION_SECRET are in .env.
ACTIVITIES_API_ENABLED = True
ACTIVITIES_API_PORT = 8787
# /wordle and /crossword open the games as an activity (UK Place Activities' commands).
# False brings back HMS Victory's own classic /wordle and /crossword on the next boot.
PUZZLES_AS_ACTIVITY = True
ACTIVITIES_ALLOWED_CHANNELS = []                      # [] = anywhere; list channel ids to lock it down
ACTIVITIES_ENTRY_COMMAND = "launch"                   # the App Launcher's built-in command, renamed on boot
ACTIVITIES_ENTRY_DESCRIPTION = "HMS Games: the daily puzzles and the casino"
# /skyrim in the activity (lib/activities/skyrim_web): True hands /skyrim to the activity app and retires HMS Victory's
# own Discord /skyrim on the next boot; False keeps the classic one and opens the activity version on /test-skyrim.
# Either way it's the same engine and the same saves.
SKYRIM_AS_ACTIVITY = True
# UKP Kart (lib/activities/kart.py): False while it's being tried out: only KART_TESTERS see its tile on the home
# screen or can get into it, there's no command for it and race rooms aren't posted anywhere; True gives it /kart and
# a tile under Together for everyone. KART_MAX_STAKE caps what a room can be opened for.
KART_LIVE = True
KART_TESTERS = [404634271861571584]  # oggers
KART_MAX_STAKE = 5000
# Bank Job (lib/activities/heist.py, docs/heist.md): a heist for up to six in the activity's Together games. Each
# of the crew plays a role's puzzle, then legs it from the vault before the police come. False while it's being
# tried out: /heist opens it, but only for HEIST_TESTERS (anyone else is told it isn't open yet), and it has no
# tile in the /games hub; True opens /heist to everyone and gives it a tile under Together. Practice jobs (bot
# crewmates, play money, no UKPence moves and nothing posted) stay with HEIST_TESTERS either way.
HEIST_LIVE = False
HEIST_TESTERS = [404634271861571584, 1453319508587450514, 198144909583056898]  # oggers, mahdi, hadidas
HEIST_MAX_STAKE = 1000           # the most any buy-in can be (each target has its own limit under this)
HEIST_EXPOSURE_PCT = 0.15        # a full crew clearing a tipped vault can take at most this share of what the
                                 # bank holds above RESERVE_FLOOR; buy-in limits shrink to fit (free only at the floor)
HEIST_CLEAN_BONUS_PCT = 0.10     # a clean job (3+ crew, all out at 1.5x or better) pays this share of the buy-in...
HEIST_CLEAN_BONUS_MAX = 75       # ...up to this, once per person per UK day, scaled down when reserves are low
HEIST_BONUS_MIN_DAYS = 14        # and only to members who joined at least this long ago
# The typed commands that open the activity, and which game each one opens it on
# (lib/activities/launcher.py): command name -> (game, description). Any other typed command
# the app has is deleted on boot.
ACTIVITIES_LAUNCH_COMMANDS = {
    "wordle": ("wordle", "Play today's HMS Wordle - guess the 5-letter word for UKPence"),
    "crossword": ("crossword", "Play today's HMS Crossword - the daily mini for UKPence"),
    "games": ("home", "Open HMS Games: the daily puzzles and the casino"),
    "climb": ("climb", "Climb HMS Victory - bounce up the rigging for UKPence"),
    "spitfire": ("spitfire", "Fly the Spitfire - weave through the barrage balloons for UKPence"),
    "paperboy": ("paperboy", "Do the paper round - deliver to the lit doorsteps for UKPence"),
    **({"skyrim": ("skyrim", "Adventure in Skyrim - delve ruins, level up, slay dragons")} if SKYRIM_AS_ACTIVITY
       else {"test-skyrim": ("skyrim", "Play Skyrim in the activity (testing)")}),
    **({"kart": ("kart", "UKP Kart - race the server round the village for UKPence")} if KART_LIVE else {}),
    **({"guessr": ("guessr", "Play today's UKGuessr - pin three UK street spots on the map for UKPence")} if GUESSR_LIVE else {}),
    # /heist is registered while it's being tried out too, but only HEIST_TESTERS get in (launcher.py); the /games hub
    # only shows its tile once HEIST_LIVE is on.
    "heist": ("heist", "Bank Job - get a crew together and rob the bank" + ("" if HEIST_LIVE else " (testers only)")),
    # /advent: the advent calendar (lib/activities/advent_web.py); only ADVENT_ALLOWED_USERS get in for now
    "advent": ("advent", "Open today's window on the UK Place advent calendar"),
} if PUZZLES_AS_ACTIVITY else {
    "test-wordle": ("wordle", "Play HMS Wordle as an activity (testing)"),
    "test-crossword": ("crossword", "Play HMS Crossword as an activity (testing)"),
}
# The casino inside the activity (lib/activities/casino): the house games, same rules and
# money paths as the slash commands. Play is private to each player, so it opens from any
# channel ([] = anywhere; list channel ids to lock it down), while its live session lines and
# big wins always post to ACTIVITIES_CASINO_CHANNEL (None = the #casino channel).
ACTIVITIES_CASINO_CHANNELS = []
ACTIVITIES_CASINO_CHANNEL = None
ACTIVITIES_CASINO_BIG_WIN_MULTIPLE = 5.0              # a round paying this x the stake...
ACTIVITIES_CASINO_BIG_WIN_MIN = 250                   # ...and netting at least this gets its own post
ACTIVITIES_CASINO_BIG_WIN_NET = 5_000                 # any round netting this much does too
# HMS Crossword: one shared mini per UK day, answered clue by clue. Grid size, payout
# tiers and difficulty rules all live per puzzle-SET inside the file below and are gated
# by date, so tightening them never changes a puzzle someone is midway through. The tiers
# here are only the fallback for a set that doesn't state its own.
# Board style. Discord is slow to load image ATTACHMENTS on ephemeral messages, so the
# board is posted once to IMAGE_HOST_CHANNEL_ID and shown as an embed pointing at the
# resulting CDN URL - same picture, but it arrives with the message instead of sitting on
# a placeholder. If hosting fails it falls back to a plain attachment, and if the render
# itself fails, to the native text board.
CROSSWORD_IMAGE_ENABLED = True
CROSSWORD_PUZZLES_FILE = os.path.join("data", "words", "crosswords.json")
CROSSWORD_REWARDS = [250, 200, 150, 100, 50]  # fallback tiers, by penalties incurred
# Texas Hold'em (player-vs-player; bank is escrow, no rake)
POKER_SMALL_BLIND = 5
POKER_BIG_BLIND = 10
POKER_MIN_BUYIN = 200
POKER_MAX_BUYIN = 2000
POKER_MAX_SEATS = 6
POKER_TURN_SECONDS = 45            # auto check/fold if a player stalls
POKER_IDLE_CLOSE_SECONDS = 180     # close a table after this long with no human action
POKER_ESCROW_FILE = os.path.join(JSON_DATA_DIR, "poker_escrow.json")
# Connect 4 (1v1 PvP wager; both stake the same, winner takes the whole pot, no rake)
# --- Rock Paper Scissors (1v1 wager) ---
RPS_ENABLED = True
RPS_MIN_BET = 5
# Lower than Connect 4's 5,000 on purpose: a match is over in seconds, so the same ceiling
# would move money far faster than a board game can.
RPS_MAX_BET = 2000
RPS_ACCEPT_SECONDS = 300           # opponent has this long to accept the challenge
RPS_ROUND_SECONDS = 120            # 2 min to pick each round, or you forfeit the pot
RPS_WINS_NEEDED = 2                # best of three

CONNECT4_ENABLED = True
CONNECT4_MIN_BET = 5
CONNECT4_MAX_BET = 5000
CONNECT4_ACCEPT_SECONDS = 300      # opponent has this long to accept the challenge
CONNECT4_FORFEIT_SECONDS = 120     # PvP: 2 min to make each move, or you forfeit the pot
CONNECT4_AI_FORFEIT_SECONDS = 120  # vs-AI: 2 min to make each move, or you forfeit the pot
CONNECT4_AI_MOVE_TIMEOUT = 60      # vs-AI: if the AI doesn't move within this (a hang), the player WINS the pot by forfeit
CONNECT4_AI_STARTS_CHANCE = 0.70   # vs-AI: probability the AI opens (it's perfect -> unbeatable when it starts; the rest let the human open so the bounty stays winnable)
CONNECT4_AI_DAILY_WIN_CAP = 4000   # vs-AI: max NET profit per user per UK day (anti-farm); over it a win just returns the stake, losses count against it
CONNECT4_AI_DEPTH = 22             # vs-AI (bank-funded): max negamax depth (deep-search cap)
CONNECT4_AI_TIME = 5.0             # vs-AI: per-move think budget in seconds (iterative deepening)

BATTLESHIP_ENABLED = True
BATTLESHIP_MIN_BET = 5
BATTLESHIP_MAX_BET = 5000
BATTLESHIP_ACCEPT_SECONDS = 300    # opponent has this long to accept the challenge
BATTLESHIP_FORFEIT_SECONDS = 120   # 2 min to set up / make each move, or you forfeit the pot
# "Analyse User" moderation tool (Gemini). Reads GEMINI_API_KEY from the environment.
GEMINI_MODEL = "gemini-2.5-flash"
# Flag translations (lib/core/translation.py), on GEMINI_TOKEN. Compared 27 Dec 2026 on ten samples: flash-lite is
# faster but made up a temperature and dropped words in the joke styles.
TRANSLATION_MODEL = "gemini-helium"
# Join-watch raid screening models (image-capable). OpenAI is primary (reads
# OPENAI_TOKEN); the Gemini model is the automatic fallback if that call fails.
JOIN_WATCH_OPENAI_MODEL = "gpt-5.4-mini"
# The records analyst (lib/features/records_analyst.py): read-only SQL research for server questions the fixed
# records menu in data_queries can't answer.
RECORDS_ANALYST_MODEL = "gpt-5.4-mini"
JOIN_WATCH_GEMINI_MODEL = "gemini-3.5-flash"
RULES_CHANNEL_ID = None            # set to your rules channel id for accurate analysis (else data/rules.txt / generic)
USER_ANALYSIS_MSG_LIMIT = 1000     # hard cap on messages gathered (only heavy chatters reach it)
USER_ANALYSIS_MIN_MSGS = 150       # collect at least this many before stopping a non-heavy chatter early
USER_ANALYSIS_DAYS = 30            # only look at messages from the last this-many days (matches 30d message_archive)
USER_ANALYSIS_READ_BUDGET = 18000  # hard cap on total messages read (bounds scan time for low-posters)
# Cache the scraped messages per member so follow-up questions skip re-scraping Discord.
USER_ANALYSIS_CONTEXT_FILE = os.path.join(JSON_DATA_DIR, "user_analysis_context.json")
# USER_ANALYSIS_CHANNEL_ID is set below, once CHANNELS is defined.
HALL_OF_FAME_FILE = os.path.join(JSON_DATA_DIR, "hall_of_fame.json")
PREDICTIONS_FILE = os.path.join(JSON_DATA_DIR, "predictions.json")
PREDICTION_STREAKS_FILE = os.path.join(JSON_DATA_DIR, "prediction_streaks.json")
ROAST_TARGETS_FILE = os.path.join(JSON_DATA_DIR, "roast_targets.json")
WARDEN_TARGETS_FILE = os.path.join(JSON_DATA_DIR, "warden_targets.json")
SHUT_COUNTS_FILE = os.path.join(JSON_DATA_DIR, "shut_counts.json")
MORNING_PERSON_COUNTS_FILE = os.path.join(JSON_DATA_DIR, "morning_person_counts.json")
NIGHT_OWL_COUNTS_FILE = os.path.join(JSON_DATA_DIR, "night_owl_counts.json")
PARTY_ANIMAL_TARGETS_FILE = os.path.join(JSON_DATA_DIR, "party_animal_targets.json")
PERSISTENT_VIEWS_FILE = os.path.join(JSON_DATA_DIR, "persistent_views.json")
WEBHOOK_DELETIONS_FILE = os.path.join(JSON_DATA_DIR, "webhook_deletions.json")
WHITELIST_FILE = os.path.join(JSON_DATA_DIR, "whitelist.json")
PAY_LOG_FILE = os.path.join(JSON_DATA_DIR, "pay_log.json")
PERMISSIONS_BACKUP_FILE = os.path.join(JSON_DATA_DIR, "role_permissions_backup.json")
THREAD_MESSAGES_FILE = os.path.join(JSON_DATA_DIR, "thread_messages.json")
ADDED_USERS_FILE = os.path.join(JSON_DATA_DIR, "added_users.json")
ROAST_TARGET_FILE = os.path.join(JSON_DATA_DIR, "roast_targets.json")
RECIPE_BOOK_FILE = os.path.join(JSON_DATA_DIR, "recipe_book.json")
WEEKEND_WARRIOR_COUNTS_FILE = os.path.join(JSON_DATA_DIR, "weekend_warrior_counts.json")
# Toggle (oggers' "piggyreact"): when on, every message from PIGGY gets H-O-G reactions.
PIGGY_REACT_FILE = os.path.join(JSON_DATA_DIR, "piggy_react.json")
JOIN_WATCH_FILE = os.path.join(JSON_DATA_DIR, "join_watch.json")  # oggers' AI raid screening toggle + incident context
# Who is mid-scan, so a deploy does not quietly stop screening everyone who joined
# before it. Kept separate from the toggle file because it churns on every screened
# message while the toggle changes about twice a week.
JOIN_WATCH_BUFFERS_FILE = os.path.join(JSON_DATA_DIR, "join_watch_buffers.json")
JOIN_WATCH_MAX_WATCH_HOURS = 168  # stop watching a joiner after 7d even if they never hit the message cap
# Typed-question judgments (mention routing, data picks, news tags, EE scam asks, shop sorting, join-watch
# shadow) go to Google's gemini-decision-2 on GEMINI_TOKEN, with Jev (TYPESAFE_API_KEY) as the fallback.
# "jev" sends everything to Jev as before.
DECISION_BACKEND = "gemini"

# Jev (TypeSafe) screens every join-watch scan alongside OpenAI without acting, so the two can be
# compared on real joiners. Each scan's pair of verdicts is appended to the JSONL file.
JOIN_WATCH_JEV_SHADOW = True
JOIN_WATCH_JEV_SHADOW_FILE = os.path.join(JSON_DATA_DIR, "join_watch_jev_shadow.jsonl")
TOWN_CRIER_TRACKING_FILE = os.path.join(JSON_DATA_DIR, "town_crier_tracking.json")
CHATBOT_USAGE_FILE = os.path.join(JSON_DATA_DIR, "chatbot_usage.json")
CHATBOT_CONFIG_FILE = os.path.join(JSON_DATA_DIR, "chatbot_config.json")
CHATBOT_REPLIES_FILE = os.path.join(JSON_DATA_DIR, "chatbot_replies.json")
IMAGE_GEN_USAGE_FILE = os.path.join(JSON_DATA_DIR, "image_gen_usage.json")
IMAGE_GEN_DAILY_LIMIT = 50
IMAGE_GEN_MODEL = "gpt-image-2.5-flare"
MESSAGE_ARCHIVE_RETENTION_DAYS = 30
# The chronicle is the permanent, never-purged event log (messages, edits, deletes,
# reactions, mentions, voice, joins, commands) that the year-in-review stats are built
# from. It lives in its own SQLite file so the five-minute database.db backup - which
# re-uploads the whole file every time - never has to carry a gigabyte-a-year table. It
# is kept on the instance only, with a nightly local snapshot (backup_chronicle).
CHRONICLE_DB_FILE = os.path.join(BASE_DIR, "chronicle.db")
IMAGE_GEN_QUALITY = "low"
IMAGE_GEN_SIZE = "1024x1024"
BALANCE_SNAPSHOT_DIR = "balance_snapshots"
VC_LOCKDOWN_FILE = os.path.join(JSON_DATA_DIR, "vc_lockdown_status.txt")
OVERNIGHT_MUTE_FILE = os.path.join(JSON_DATA_DIR, "overnight_mute.txt")

# --- Whitelists ---
POLITICS_WHITELISTED_USER_IDS = []

# --- Role IDs ---
class ROLES:
    # Staff & Permissions
    DEPUTY_PM = 960538130761527386
    # NOTE: MINISTER and CABINET intentionally share the same role ID today, so any
    # command gated on one is effectively gated on both. If CABINET is ever given
    # its own ID, audit every `checks=[...]` / role-id list that references either,
    # because access on those commands will silently change.
    MINISTER = 1250190944502943755
    CABINET = 1250190944502943755
    BORDER_FORCE = 959500686746345542
    DEPUTY_MINISTER_OF_COMMUNITY = 1142859374088437952
    PCSO = 1132949441389797397
    VOICE_CHAT_WARDEN = 1334593677686870166
    EMBED_PERMS = 1339021325032751215
    
    # Functional Roles
    SERVER_BOOSTER = 959650957325635707
    VC_BAN = 1394034697738260500
    BALL_INSPECTOR = 1197712388493934692
    SPAYED = 1427763687871217778          # was "ball ban": denies View Channel on bot-spam
    DONT_DM_WHEN_MESSAGE_BLOCKED = 1345805710000128000
    MEMBER = 1142491622563643442
    VIDEO_BAN = 1405300412352954388
    VIP = 1417558416637034658
    PRED_NOTIFICATIONS = 1478709859422572595
    BUMPITY_BUMPS = 1215939975686918174
    ACTIVE = 1585470101698773135          # Active Members: for pings, kept up to date by active_role.py

    # Chat Rank Roles
    ROYAL_DUKE = 1483496936232190094
    ARCHDUKE = 1483496922714083479
    GRAND_DUKE = 1483496909287985345
    LORD_HIGH_STEWARD = 1483496897774747790
    LORD_HIGH_CHANCELLOR = 1483496882587046091
    VICEROY = 1483496784448716841
    DUKE = 1226304695086219345
    MARQUESS = 1226304808257065155
    EARL = 1226304907750150264
    VISCOUNT = 1226309228315017226
    BARON = 1226312266430021674
    KNIGHT = 1226312237766021216
    LORD = 1226312094807232522
    ESQUIRE = 1226312063941607525
    GENTLEMAN = 1195060260956807280
    YEOMAN = 1226311471269675018
    COMMONER = 1195060173346177065
    FREEMAN = 1226311235537080340
    PEASANT = 1228860092200386571
    SERF = 1226311204281122926

    # Onboarding Roles
    BRITISH = 1220038224051830834
    ENGLISH = 1220038335226052697
    SCOTTISH = 1220038357204074607
    WELSH = 1220038385058582568
    NORTHERN_IRISH = 1220038413101568171
    COMMONWEALTH = 1295105020928462949
    VISITOR = 1132285964094558288

# --- Channel & Category IDs ---
class CHANNELS:
    GENERAL = 959493057076666380
    COMMONS = 959501347571531776
    BOT_SPAM = 968502541107228734
    GAMING = 1139977009389387959
    CASINO = 1512095841517699213          # casino games live here
    VIP_LOUNGE = 1333482774157590609      # vip lounge channel; casino commands allowed here
    BOT_WORKSHOP = 1141037835445616640    # #vic-root now (admin only); casino commands allowed here too
    WORKSHOP = 1570063729947844714        # testers' #workshop (Boatswain role); also where reserve alerts post
    POLITICS = 1141097424849481799
    LOGS = 959723562892144690
    BOT_DELETE_LOGS = 1569847481758646364  # thread in #bot-workshop: Vic's own posts deleted by someone else
    POLICE_STATION = 1132970233502650388
    BOT_USAGE_LOG = 1197572903294730270
    CABINET = 1155637791917613147
    COMMUNITY_MANAGEMENT = 1144634236352069672
    
    # For secret server
    MEMBER_UPDATES = 1279873633602244668
    DATA_BACKUP = 1281734214756335757
    IMAGE_CACHE = 1271188365244497971
    ANNOUNCEMENTS = 959503403199905862
    MINOR_ANNOUNCEMENTS = 1133386861033832448
    HALL_OF_FAME_THREAD = 1479149572591845376
    ECONOMY_LOG_THREAD = 1527262792095367258  # 'economy log' thread under bot-usage-log: 💰 Economy Activity digests
    PASSIVE_CHAT_REWARDS_THREAD = 1488926630767366416  # 'passive chat rewards logs' thread: 📈 Chat Activity Rewards digests
    DAILY_SUMMARY_THREAD = 1511784346451710113  # daily server summaries post here (weekly/monthly stay in COMMONS)
    VOTING = 959848236384919692
    VOICE_LOG_THREAD = 1493403784074760362
    VOICE_ACTIVITY_THREAD = 1539312670761812019  # 'voice chat activity' thread under logs: 🎧 join/leave/move digests
    CHATBOT_CONTROLLER_THREAD = 1547254995320184833  # 'chat bot controller' thread under bot-workshop

# Casino games may only be used in these channels.
CASINO_CHANNELS = [CHANNELS.CASINO, CHANNELS.VIP_LOUNGE, CHANNELS.BOT_SPAM, CHANNELS.BOT_WORKSHOP]
# Where /Analyse User reports post.
USER_ANALYSIS_CHANNEL_ID = CHANNELS.POLICE_STATION
# Only these channels are scanned for the member's messages (the main chats), in parallel.
USER_ANALYSIS_CHANNELS = [CHANNELS.VIP_LOUNGE, CHANNELS.GENERAL, CHANNELS.POLITICS]

class CATEGORIES:
    TICKETS = 1139976595336069161

# --- User IDs ---
class USERS:
    OGGERS = 404634271861571584
    COUNTRYBALL_BOT = 999736048596816014
    CHIN = 795003706717372462
    CHERRY_BLOSSOM = 725155180680577066
    HADIDAS = 198144909583056898
    WICK_BOT = 536991182035746816
    LANCA = 1398652914737741956
    HMS_VICTORY = 1171842947440967770
    PIGGY = 447010711936303115
    ROSHY = 772553171616006166
    JOHNNY = 797207976548499518
    KAIZO = 1283837687551361117

BOT_ID = USERS.HMS_VICTORY

RESERVE_ALERT_CHANNEL_ID = 1570063729947844714   # where throttle on/off/tier-change alerts post
RESERVE_ALERT_USER_ID = USERS.OGGERS               # the only user those alerts ping
RESERVE_ALERT_STATE_FILE = os.path.join(JSON_DATA_DIR, "reserve_throttle_alert.json")  # last announced throttle level, so a restart never re-announces

DIRECT_MENTION_ALLOWED_USERS = [USERS.OGGERS, USERS.ROSHY, USERS.HADIDAS, USERS.JOHNNY]

# Vic's control panel: one Components V2 message in a thread under #bot-workshop, with a section of
# buttons per admin switch (news feed, bank, flags, overnight mute, UKP handouts, titles). Only these
# people can press them; anyone else gets a private "not for you". Thread and message ids live in
# CONTROL_PANEL_STATE_FILE.
CONTROL_PANEL_USER_IDS = [USERS.OGGERS, USERS.HADIDAS]
CONTROL_PANEL_THREAD_NAME = "🎛️ Control panel"
CONTROL_PANEL_REFRESH_MINUTES = 5
CONTROL_PANEL_STATE_FILE = os.path.join(JSON_DATA_DIR, "control_panel.json")

# ---------------------------------------------------------------------------
# Big Brother (lib/features/big_brother.py) - TEMPORARY two-week event, Sept/Oct 2026.
#
# Everything the event touches is gated on BIG_BROTHER_ENABLED: the slash commands, the
# control panel, the vote buttons and the house-channel message hook. Flip it to False
# when the event is over and the whole thing goes dormant without a code change; the
# tables stay in the DB so the history is still there if anyone wants it.
#
# The host runs the show from the control channel, but staff can see that channel and
# some of them are playing, so nothing secret is ever rendered there. The panel only ever
# shows phase and counts; nomination tallies, vote results, diary entries and mission
# reports go to the host's DMs (BIG_BROTHER_HOST_ID).
# ---------------------------------------------------------------------------
BIG_BROTHER_ENABLED = False                         # the series ended on Day 19 (6 Oct 2026); dormant from here
BIG_BROTHER_HOST_ID = USERS.CHIN                    # gets every secret by DM
BIG_BROTHER_OPERATOR_IDS = {USERS.CHIN, USERS.OGGERS}  # may press the control panel
BIG_BROTHER_HOUSE_CHANNEL = 1550122475159945306     # housemates only: challenges, announcements
BIG_BROTHER_CONTROL_CHANNEL = 1550122551068463174   # the host's control panel lives here
BIG_BROTHER_VOTE_CHANNEL = None                     # public eviction votes post here; None = the house channel
BIG_BROTHER_PUBLIC_VOTE_CHANNEL = CHANNELS.VOTING   # dedicated public voting channel (#voting)
BIG_BROTHER_VOTE_IN_THREAD = True                   # the vote board gets its own locked thread off the house channel
BIG_BROTHER_PANEL_IN_THREAD = True                  # so does the housemates' panel, once the doors are open
BIG_BROTHER_SHOP_IN_THREAD = True                   # and the shop, while purchases still land in the house
BIG_BROTHER_THREAD_BUMP_MINUTES = 120               # how often those threads are re-posted to stay near the top (2 hours)
BIG_BROTHER_NIGHT_HOURS = (0, 8)                    # UK hours with no bumping: midnight until 8am
BIG_BROTHER_HOUSEMATE_ROLE = 1550132346295029892    # Housemate role: assigned on add, stripped on eviction, pinged
BIG_BROTHER_PRIZE_UKP = 5000
BIG_BROTHER_NOMINATIONS_PER_HOUSEMATE = 2
BIG_BROTHER_VOTES_PER_HOUSEMATE = 1
BIG_BROTHER_QUIET_HOURS = 48                        # panel flags housemates silent this long
BIG_BROTHER_HOUSE_PANEL_UNLOCKED = False            # TEMP: house panel usable before Start is pressed; set False before the doors open
BIG_BROTHER_SHOP_CHANNEL = None                     # where shop tasks post; None = the house channel (set to the control channel to test)

# ---------------------------------------------------------------------------
# Secret Santa (lib/features/secret_santa.py) - one-off Christmas 2026 event, run from a
# control panel rather than a slash command. Only the coordinators can see the channel, and
# they pick who's in. The panel starts in test mode, where a draw posts the pairings and a
# DM preview in the channel and sends nothing. A live draw DMs everyone their match and
# keeps the pairings only in SECRET_SANTA_FILE on the VM.
# Adding participants DMs a private gifting-details form, even in test mode. Everyone's
# details must be approved in this channel before a live draw; match DMs include those answers.
# ---------------------------------------------------------------------------
SECRET_SANTA_ENABLED = True
SECRET_SANTA_CHANNEL = 1566485382504382514           # coordinators only: the control panel and test draws post here
SECRET_SANTA_OPERATOR_IDS = {USERS.OGGERS, USERS.CHIN, USERS.KAIZO}  # the coordinators: may press the control panel
SECRET_SANTA_FILE = os.path.join(JSON_DATA_DIR, "secret_santa.json")  # gitignored: the live pairings live here

# ---------------------------------------------------------------------------
# Advent calendar (lib/features/advent.py) - 25 windows, 1 to 25 December, opened in the UK Place
# Activities app with /advent (lib/activities/advent_web.py). Each UK day one window opens; a member
# opens it once for what's behind it (ADVENT_DOOR_REWARDS). Missed days stay shut. Opening every
# window from ADVENT_FIRST_DAY to the 25th earns the Christmas badge.
# Test mode lets operators move the calendar's day (hidden controls in the activity), and pays
# nothing, gives no role and awards no badge. Live mode needs Oggers' go (it pays real UKPence).
# ---------------------------------------------------------------------------
ADVENT_ENABLED = True
ADVENT_MODE = "live"                                  # "test" or "live"
ADVENT_YEAR = 2026
ADVENT_TEST_CHANNEL = 1577364305127407626             # the 🎄 Advent calendar thread in #community-management
ADVENT_LIVE_CHANNEL = 0                               # where the live calendar goes; set before switching to live
ADVENT_OPERATOR_IDS = {USERS.OGGERS, USERS.HADIDAS, USERS.KAIZO, USERS.CHIN}  # may press the test panel
ADVENT_FIRST_DAY = 2                                  # the badge counts from here: launched late on 1 Dec, so day 1 is a bonus
ADVENT_BADGE_ID = "advent_2026"
ADVENT_BADGE_RULE = "none"                            # "none": no advent badge (Oggers, 14 Dec 2026)
                                                      # "all": opened every window from ADVENT_FIRST_DAY to 25
                                                      # "christmas": anyone who opens the 25th
ADVENT_SOURCE_CHANNEL = CHANNELS.GENERAL               # the chat each day's picture is drawn from
ADVENT_PICTURE_HOUR = 23                              # the next day's picture is made at 23:20 UK the night before
ADVENT_IMAGE_QUALITY = "medium"
ADVENT_DIR = os.path.join(JSON_DATA_DIR, "advent")    # gitignored: pictures, captions and who opened what

# What's behind each door (lib/features/advent_rewards.py): ukp (a 1-500 prize), holly_ivy (the Holly and Ivy role
# colour for ADVENT_HOLLY_IVY_DAYS), gift (the rolled prize goes to a member the opener picks) or vic_pass (a one-time
# pass to switch Vic on in ADVENT_VIC_PASS_CHANNEL, the persona pass from lib/features/persona_control.py), banner
# (their face on the server banner for the day), choice (Shutcoins or UKPence, their pick) or gift_shutcoins (a gift
# like door 4's, but of ADVENT_GIFT_SHUTCOINS Shutcoins, rolled when they pick who gets it) or museum (the Ghost of
# Christmas Past: their own most-reacted message of the year, framed in a gallery with a museum label,
# lib/features/advent_museum.py; nothing to hang pays UKPence instead). A day missing from the table is ukp.
# Oggers, 2, 4 and 5 Dec 2026 (door 7 gifts UKPence again, like door 4); 7 Dec 2026: door 8 is the museum, and its
# choice moved to door 11. snowball: the opener throws ADVENT_SNOWBALLS snowballs at members they pick, and each
# one hit wears ADVENT_FROST_ROLE until midnight UK (Owen, 7 Dec 2026; moved from door 15 to door 12 on 8 Dec).
# coal: a dud door. The opener gifts one lump of coal to a member they pick, who wears ADVENT_COAL_ROLE for
# ADVENT_COAL_HOURS (Owen, 8 Dec 2026; door 14). krampus: everyone who opens the door wears ADVENT_KRAMPUS_ROLE,
# and passes it on by replying to someone else's recent message (Owen, 8 Dec 2026; door 16). secret_message: the
# opener picks one member and Vic DMs them a short message without the sender's name (Owen, 8 Dec 2026; door 18;
# lib/features/advent_secret.py). naughty_nice: Santa's list, everyone who's opened a live window this month put on
# the naughty or the nice list by a fixed hash (ADVENT_NAUGHTY_NICE_SALT), drawn as a pixel-art scroll with the
# opener's own name highlighted (Owen, 8 Dec 2026; door 24; lib/features/advent_naughty_nice.py). Door only, nothing
# posted (Owen). cracker: a Christmas cracker the opener pulls with a member they pick; a coin flip gives one of them
# the usual UKP roll and the other a groaner of a joke, the partner is DMed their half, and the same two never pull
# together twice that day (Owen, 17 Dec 2026; door 22; lib/features/advent_cracker.py). Nothing posted. dinner: a seat
# at one big pixel-art Christmas dinner, laid for everyone who's opened a window this month (Owen, 24 Dec 2026; door 25;
# lib/features/advent_dinner.py). No role, no UKPence, nothing posted.
ADVENT_DOOR_REWARDS = {1: "ukp", 2: "holly_ivy", 3: "ukp", 4: "gift", 5: "banner", 6: "vic_pass", 7: "gift", 8: "museum",
                       9: "gift_shutcoins", 10: "holly_ivy", 11: "choice", 12: "snowball", 14: "coal", 16: "krampus",
                       18: "secret_message", 20: "holly_ivy", 22: "cracker", 24: "naughty_nice", 25: "dinner"}
ADVENT_HOLLY_IVY_ROLE = 1577398677842960444           # the bot's role must sit above it (it's at position 79)
# holly_ivy doors give a colour role for ADVENT_HOLLY_IVY_DAYS: each door's own role here, else ADVENT_HOLLY_IVY_ROLE.
# Its name and colours come from the server. A None id gives no role, and the door pays UKPence instead. The bot's
# role must sit above each of them.
ADVENT_FESTIVE_ROLES = {
    2: 1577398677842960444,                           # Holly and Ivy
    10: 1578365168763801620,                          # Candy Cane (FF0000 to FFFFFF)
    20: 1578365169732558889,                          # Tinsel (E8B830 to B4BEC8)
}
ADVENT_HOLLY_IVY_DAYS = 2
# A festive door listed here wears its role for this many hours from when each member gets it, instead of
# ADVENT_HOLLY_IVY_DAYS (Owen, 9 Dec 2026: Candy Cane only lasts 24h).
ADVENT_FESTIVE_ROLE_HOURS = {10: 24}
ADVENT_HOLLY_IVY_END = (12, 18)                       # always off before 18 Dec, when the holiday colours start
ADVENT_GIFT_ANNOUNCE_CHANNEL = ADVENT_TEST_CHANNEL     # gifts are announced here (no pings); 0 = nowhere
# snowball: each member hit wears this role until midnight UK. 0 = no role, and the door pays UKPence instead.
ADVENT_FROST_ROLE = 1579555406664175782               # Frost (FFFFFF to 7FC4EC), just below Tinsel
ADVENT_SNOWBALLS = 2                                  # how many members one opener can hit
# coal: the member given the lump wears this role for ADVENT_COAL_HOURS (not until midnight). 0 = no role, and the
# door pays UKPence instead.
ADVENT_COAL_ROLE = 1579817154600108083               # Coal (B8B3AB to 5A5651), just below Frost
ADVENT_COAL_HOURS = 4
# krampus: opening the door puts this role on you. While it's that door's UK day, a holder who replies to a message
# sent in the last ADVENT_KRAMPUS_REPLY_MINS minutes by another member (not a bot, not already wearing it) passes it
# to them, and not straight back to whoever just gave it to them for ADVENT_KRAMPUS_NO_BACKSIES_MINS. It all comes off
# at midnight UK. 0 = no role, and the door pays UKPence instead. Whoever's still wearing it at midnight gets the
# secret badge under neutral key ADVENT_KRAMPUS_BADGE_KEY (lib/economy/secret_config.py), paying
# ADVENT_KRAMPUS_BADGE_PAY UKPence instead of the Secret tier's BADGE_REWARDS (None = the usual tier amount).
ADVENT_KRAMPUS_ROLE = 1579824857846386710            # Krampus (C6FF3D to 2E7D32), just below Coal
ADVENT_KRAMPUS_REPLY_MINS = 5
ADVENT_KRAMPUS_NO_BACKSIES_MINS = 10
ADVENT_KRAMPUS_HOLD_MINS = 5                       # a new holder keeps him this long before passing (Oggers, 16 Dec)
ADVENT_KRAMPUS_BADGE_KEY = "a12"
ADVENT_KRAMPUS_BADGE_PAY = None
# secret_message: ADVENT_SECRET_PER_PERSON anonymous DMs per opener, sendable until the advent ends (midnight UK after the 25th). Plain text
# up to ADVENT_SECRET_MAX_CHARS, no links, mentions neutralised. Refused by the server's hate-speech filter
# (lib/core/moderation_text.py) or OpenAI's moderation endpoint (hate, threats, violence, self-harm, sexual/minors,
# and, if ADVENT_SECRET_HARASSMENT_SCORE is set, harassment scoring at least that); the endpoint failing refuses it too. Every sent,
# refused or undeliverable message is logged privately in ADVENT_DIR/secret_messages.jsonl (sender, recipient, time,
# text) kept on the VM to check if someone complains (no command, Owen). Nothing is announced.
ADVENT_SECRET_MAX_CHARS = 300
ADVENT_SECRET_PER_PERSON = 3                         # messages each opener can send (Oggers, 18 Dec: 3)
ADVENT_SECRET_HARASSMENT_SCORE = None                 # off (Oggers, 18 Dec): plain rudeness isn't refused; threats still are
# Owen, 18 Dec: no blockers apart from these two. The server slur filter is off for secret messages, and only
# sexual content involving minors and self-harm still refuse (both Discord rules / real-harm). Links stay refused.
ADVENT_SECRET_SERVER_FILTER = False
ADVENT_SECRET_BLOCK = ("self-harm", "self-harm/intent", "self-harm/instructions", "sexual/minors")
# naughty_nice: which list is a hash of (this salt, the year, the member's id), so nobody flips between looks and it
# comes out about half and half. Changing it reshuffles everyone. The shared picture is redrawn for a changed list
# at most this often (someone not on the picture yet gets it redrawn sooner, at most every 15 seconds).
ADVENT_NAUGHTY_NICE_SALT = "elves-drew-lots-2026"
ADVENT_NAUGHTY_NICE_REFRESH_SECS = 300
ADVENT_VIC_PASS_CHANNEL = CHANNELS.GENERAL             # a vic_pass door's pass switches Vic on here...
ADVENT_VIC_PASS_MINUTES = 5                           # ...for this long (one of persona_control.SLEEP_CHOICES)
ADVENT_VIC_PASS_DAYS = 3                              # and can be used any time within this many days of opening
# banner: the opener's profile picture goes on the server banner until midnight UK, then the usual banner goes back
# (lib/features/advent_banner.py; the original is kept in ADVENT_DIR/banner). Off = the door pays UKPence instead,
# and a banner that's up goes back at the next tick.
ADVENT_BANNER_ENABLED = True
ADVENT_BANNER_EVERY_MINS = 5                          # at most one banner upload this often, and only with new faces
ADVENT_BANNER_MAX_BYTES = 9_400_000                   # uploads stay under this (Discord took 9.5MB, refused 33MB)
# choice: the opener picks Shutcoins (this many, at random) or the usual 50 to 100 UKPence
ADVENT_CHOICE_SHUTCOINS = (1, 5)
# gift_shutcoins: this many Shutcoins (at random, rolled when the opener picks who gets them) go to that member.
# Oggers, 4 Dec 2026: "9 - gifting again but for 1-5 shutcoins"
ADVENT_GIFT_SHUTCOINS = (1, 5)
# A stats card at 23:55 UK each day, 1 to 25 Dec (lib/features/advent_stats.py): how many and who opened that day's
# door (no pings), what was behind it, UKPence paid out, and how many different people have opened one so far.
# Live opens only; each day posts once. Oggers, 1 Dec 2026. 0 disables.
ADVENT_STATS_ENABLED = True
ADVENT_STATS_CHANNEL = ADVENT_TEST_CHANNEL
# Who can open /advent in the activity (and press the grid): [] opens it to everyone.
ADVENT_ALLOWED_USERS = []  # open to everyone (Oggers, 1 Dec 2026: "get it live")
# The calendar lives in the UK Place Activities app (/advent). True brings back PR #54's Components V2 button grid
# in ADVENT_TEST/LIVE_CHANNEL, and with it the nightly AI picture for each window.
ADVENT_POST_GRID = False

# Christmas countdown (lib/features/xmas_countdown.py): a knitted GIF like the December banner in #general at 00:00
# and 12:00 UK, 1 to 24 Dec, saying how many sleeps are left, and a Merry Christmas card at 00:00 on the 25th. While
# the advent calendar is live, "open door N /advent" is knitted in over it and back out. Each slot posts once (data/json/xmas_countdown.json), and a slot
# missed while the bot was down posts late only within 30 minutes. Oggers, 6 Dec 2026.
XMAS_COUNTDOWN_ENABLED = True
XMAS_COUNTDOWN_CHANNEL = CHANNELS.GENERAL

# Vic's server avatar shows which Vic is on (lib/features/vic_avatar.py): green "T1" while the persona bot is on, blue
# "T2" for a few minutes after Vic's own responder (tag or live chat) answers someone, red "T3" while the watcher has a watch
# running in #general (its standing #vic-root/#bot-workshop cover and other watches don't count); T3 beats T1 beats T2, and nothing on means the normal avatar. Owen, 18 Dec 2026.
VIC_TIER_AVATAR_ENABLED = True
VIC_TIER_AVATAR_T2_HOLD_SECS = 180  # blue stays this long after T2's last answer, then back to normal
VIC_TIER_AVATAR_MIN_GAP_SECS = 60  # Discord limits avatar changes, so never switch faster than this
VIC_TIER_AVATAR_T3_CHANNELS = (CHANNELS.GENERAL,)  # watches here turn Vic red
# T2 answering beside the watcher posts as its own app (lib/features/t2_app.py); the picture is an emoji the bot owns.
T2_APP_AVATAR_URL = "https://cdn.discordapp.com/emojis/1586291943443533894.png?size=128"

# ---------------------------------------------------------------------------
# Anti-alt / anti-farm / anti-laundering detection (lib/core/detection.py)
#
# Every threshold is here rather than in the detectors, because these are the numbers that
# actually need tuning once real traffic hits them - and the cost of getting one wrong is
# asymmetric. Too tight floods the review channel until nobody reads it, which is the same
# as having no detection; too loose is quietly useless. Start conservative and tighten
# against observed false positives.
# ---------------------------------------------------------------------------
DETECTION_ENABLED = True
DETECTION_ALERT_CHANNEL = RESERVE_ALERT_CHANNEL_ID   # anti-cheat alerts go to the same channel as the throttle alerts (Oggers, 15 Nov 2026)
DETECTION_ALERT_PING = USERS.OGGERS
DETECTION_ALERT_COOLDOWN = 6 * 3600                # per user per kind, in seconds

# Module A - Wordle. The floor is reading time, not typing time: the grid has to be read
# before a guess can be meaningful, and a correct first guess inside a few seconds means the
# answer arrived from outside the game.
WORDLE_MIN_SOLVE_SECONDS = 3.5
WORDLE_ONE_GUESS_WINDOW_DAYS = 14
WORDLE_ONE_GUESS_MAX = 2                           # first-try solves allowed in that window
WORDLE_DUMMY_GUESS_SECONDS = 4.0                   # gap between a throwaway and the answer

# Module B - Crossword. Twelve clues cannot be read, understood and typed inside a minute,
# so a clean sub-minute grid is the signal; hints or wrong answers exempt it, since a real
# solve that fast would have neither.
CROSSWORD_MIN_SOLVE_SECONDS = 60
CROSSWORD_SEQUENCE_MATCH_WINDOW = 30 * 60          # two solvers this close, same order
CROSSWORD_SEQUENCE_MIN_ENTRIES = 8                 # shorter orders coincide by chance

# Module C - lockstep daily activity. One pairing is coincidence; the rule is repetition
# across separate days, so a shared household or a habit at the same hour does not qualify.
ALT_CO_OCCURRENCE_SECONDS = 120
ALT_CO_OCCURRENCE_MIN_DAYS = 3
ALT_CO_OCCURRENCE_WINDOW_DAYS = 14

# Module D - wager washing. Losing is normal; losing almost everything to the same person
# repeatedly is a transfer wearing a game as a disguise.
WASH_MIN_GAMES = 5
WASH_LOSS_RATIO = 0.8
WASH_WINDOW_DAYS = 14
RECYCLE_SECONDS = 300                              # received, then moved straight back out
RECYCLE_MIN_FRACTION = 0.7

# Module E - funnelling. Each transfer can sit under the audit cap and the pattern still be
# obvious once you count senders rather than amounts.
FUNNEL_WINDOW_HOURS = 72
FUNNEL_MIN_SENDERS = 3
FUNNEL_NEW_ACCOUNT_DAYS = 30                       # what counts as low-tenure

# Module F - onboarding. Two signals only: taking every option in a question, and getting
# through it faster than the screens can be read. Counting nationalities is deliberately not
# one - dual and triple nationality are ordinary and flagging them would be worse than
# flagging nothing.
ONBOARDING_INSTANT_SECONDS = 3
ONBOARDING_INSTANT_MIN_ROLES = 3                   # one nation + one status is the normal path
ONBOARDING_FLAG_TTL_HOURS = 6                      # one alert per member per window
ONBOARDING_WATCH_ENABLED = False                   # paused 2026-10-14 by Oggers; True to report again


# --- Mute Notifications ---
# Users DM'd whenever a member is muted (shut, bedtime, native timeout, Wick, etc.)
MUTE_NOTIFY_USER_IDS = [USERS.OGGERS, USERS.HADIDAS]

# --- Automated Moderation ---
HATE_SPEECH_TIMEOUT_MINUTES = 24 * 60

# --- App spam (apps people install to their own account) ---
# A user-installed app posts in any server its owner is in, and its replies dodge every
# member check because they are not the member's own messages. The Feb 2025 raid was one
# of these ("Spectre") spamming #general with an invite link. See lib/core/app_spam.py.
APP_SPAM_ENABLED = True
APP_SPAM_REPORT_ONLY = False          # True: card only, no deleting or timeout
APP_SPAM_USER_COUNT = 5               # one person's app messages...
APP_SPAM_USER_WINDOW_SECONDS = 15     # ...this quickly
APP_SPAM_RAID_COUNT = 8               # one app's messages across people...
APP_SPAM_RAID_MIN_USERS = 2           # ...from at least this many accounts...
APP_SPAM_RAID_WINDOW_SECONDS = 15     # ...this quickly
APP_SPAM_TIMEOUT_MINUTES = 10
APP_SPAM_CLEANUP_SECONDS = 15 * 60    # an interaction token can post follow-ups for 15 min
APP_SPAM_ALLOWED_APP_IDS = {
    1514711405960499291,  # UK Place Town (Oggers')
    1211781489931452447,  # Wordle (Discord's own)
    1555609854108770355,  # UK Place Activities (Oggers')
}
APP_SPAM_ALLOWED_CHANNEL_IDS: set = set()

# --- Voice note transcription ---
# A voice note gets a reply with one button; pressing it puts the words underneath. Once
# per note, anyone can press it. On GEMINI_TOKEN. Compared 27 Dec 2026 on 33 real notes:
# gemini-transcribe-1 matched or beat gpt-4o-mini-transcribe, which skipped whole sentences in long
# notes. It sometimes hears nothing in a very short note, so gemini-helium listens again to those.
VOICE_NOTE_TRANSCRIBE_ENABLED = True
VOICE_NOTE_TRANSCRIBE_MODEL = "gemini-transcribe-1"
VOICE_NOTE_SECOND_LISTEN_MODEL = "gemini-helium"
VOICE_NOTE_SUMMARY_MODEL = "gemini-helium"
# Names it would otherwise mishear ("Oggers" came out as "Augs").
VOICE_NOTE_VOCABULARY = ["Oggers", "Hadidas", "Kaizo", "Piggy", "UKPence", "Shutcoin", "UK Place"]
# A downloaded-and-resent note arrives as a plain .ogg with no voice flag, so any small
# audio file gets the button too. The cap keeps a shared song out: a two-minute note is
# ~700KB, a track is several MB.
VOICE_NOTE_MAX_BYTES = 2 * 1024 * 1024

# --- Instagram link embeds ---
# Instagram shows Discord's crawler a login wall, so a reel posted in chat is a bare link
# with no preview. The bot resolves it through kkinstagram (the instafix service, the same
# trick as typing the domain in by hand) and posts the video itself, so it plays inline.
# Anything over the guild's upload limit falls back to posting the kkinstagram link.
INSTAGRAM_EMBED_FIX_ENABLED = True
INSTAGRAM_EMBED_MAX_BYTES = 25 * 1024 * 1024          # never upload more than this
# Reels routinely come down at 15-40MB, over what the guild will take, so an oversized
# video is re-encoded to fit (ffmpeg, bitrate worked back from the clip's duration) rather
# than handed over as a link. The source cap is the point where that stops being worth the
# bandwidth and the CPU.
INSTAGRAM_EMBED_COMPRESS = True
INSTAGRAM_EMBED_SOURCE_MAX_BYTES = 60 * 1024 * 1024

# --- X (Twitter) link embeds ---
# X's own card will not play the video in it. fxtwitter serves Discord a card that does,
# with the author, the full text and the counts, so an x.com link gets re-posted on that
# host and X's dud card is suppressed. vxtwitter.com and fixupx.com are drop-in swaps if
# fxtwitter starts struggling. Suppressing needs Manage Messages; without it the fixed
# embed still appears, just underneath X's own.
TWITTER_EMBED_FIX_ENABLED = True
TWITTER_EMBED_HOST = "fxtwitter.com"
TWITTER_EMBED_SUPPRESS_ORIGINAL = True

# --- Voice Channel Lockdown ---
VC_LOCKDOWN_WHITELIST = [
    ROLES.ROYAL_DUKE, ROLES.ARCHDUKE, ROLES.GRAND_DUKE, ROLES.LORD_HIGH_STEWARD,
    ROLES.LORD_HIGH_CHANCELLOR, ROLES.VICEROY,
    ROLES.DUKE, ROLES.MARQUESS, ROLES.EARL, ROLES.VISCOUNT, ROLES.BARON,
    ROLES.KNIGHT, ROLES.LORD, ROLES.ESQUIRE, ROLES.GENTLEMAN, ROLES.YEOMAN,
    ROLES.COMMONER, ROLES.FREEMAN, ROLES.PEASANT, ROLES.SERF,
]

# --- News forum auto-poster (lib/features/newsfeed.py) ---
# Polls several outlets (BBC News, Sky News, the Guardian, the Independent, the Daily Mail and the Daily Express; see NEWSFEED_FEEDS), groups the same event
# across outlets into one story, keeps only the strong ones (time on a front page, live pages, how many outlets carry
# it, then an AI judgement), and opens one forum post per story in the news forum, linking the most neutral outlet that
# has it (NEWSFEED_MAIN_LINK_ORDER) with the others listed as "Also covered by". A later article on a story that already
# has a post goes into that post as an update.
# The control panel's News feed card (pause/resume, run, dry run/live, status) controls it at runtime (pause and dry-run persist in the state file
# and override these defaults until changed back). Engagement at 24h and 72h is logged for tuning the thresholds.
NEWSFEED_ENABLED = True                    # kill switch: False stops the poller entirely (no fetches, no AI calls)
NEWSFEED_DRY_RUN = False                   # True: judge and log "would post" to the log channel, post nothing
NEWSFEED_FORUM_ID = 1568698404060536922    # 📰｜news (private trial forum under General)
# Everything deleted in the news forum (whole posts, single messages, purges) is logged in full to the bot
# delete-log thread, CHANNELS.BOT_DELETE_LOGS (Oggers, 1 Dec 2026). See lib/features/news_delete_log.py.
NEWS_DELETE_LOG_ENABLED = True
NEWSFEED_LOG_CHANNEL_ID = CHANNELS.BOT_USAGE_LOG  # posts, updates, dry-run decisions and errors are logged here
NEWSFEED_POLL_MINUTES = 10
# The judge, through the chat responder's OpenAI client (_chat_completion_json). Any chat model works here, GPT-5 ones
# included (they get reasoning_effort "low"). Benchmarked 25 Nov 2026 on 40 labelled stories: gpt-4o with the current
# prompt scored as well as any (34/40) at about $0.35/day; gpt-5.5 was stricter (30/40) at about $1/day.
NEWSFEED_MODEL = "gpt-4o"
# No daily cap on new posts (Oggers, 25 Nov 2026): a strong story posts when it comes through. The hourly limit is only
# a safety net against a runaway (a bad feed or a broken AI reply), well above a normal busy hour.
NEWSFEED_MAX_NEW_PER_HOUR = 6              # new posts in any rolling hour at most (safety net, not a quota)
NEWSFEED_DAILY_UPDATE_CAP = 20             # update replies per UK day, across all posts
NEWSFEED_MAX_NEW_PER_RUN = 2               # new posts per poll (a breaking story always goes first)
NEWSFEED_STALE_HOURS = 12                  # never open a new post linking an article published longer ago than this
# Breaking fast lane: a story first seen in the last BREAKING_WINDOW_MINUTES that is on a front page with a second
# outlet (a main one, or two lighter ones), has a BBC live page, or already has 4+ outlet points beyond its first outlet
# (3 main outlets, 2 main + 2 lighter, or 1 main + 4 lighter: see NEWSFEED_LIGHT_OUTLETS) is judged straight away and
# posted on a lower signal bar, as long as the AI rates it BREAKING_MIN_IMPORTANCE or more.
NEWSFEED_BREAKING_WINDOW_MINUTES = 90
NEWSFEED_BREAKING_MIN_SIGNAL = 4           # e.g. BBC front page + a second main outlet, or 3 main outlets
NEWSFEED_BREAKING_MIN_IMPORTANCE = 8
# A breaking post the AI rates this high is pinned for BREAKING_PIN_HOURS. Discord allows one pinned post per forum:
# it takes the pin from Vic's own earlier pin when it rates at least as high, and never from a post a mod pinned.
NEWSFEED_BREAKING_PIN_MIN_IMPORTANCE = 9
NEWSFEED_BREAKING_PIN_HOURS = 4
NEWSFEED_UPDATE_MIN_GAP_MINUTES = 45       # at most one update per post in this window (live stories move fast)
NEWSFEED_MAX_AGE_HOURS = 18                # ignore articles published longer ago than this
NEWSFEED_MATCH_DAYS = 3                    # a post counts as open until it has had no update or message for this long
# One post per running story (Oggers, 30 Dec 2026, after nine separate posts on Cuba): before a new post opens, the AI
# compares it with every open post by what it is about, not by shared words, and a match goes in as an update.
NEWSFEED_GROUP_MAX_POSTS = 60              # open posts shown in that check, busiest first
NEWSFEED_MEGATHREAD_AFTER_UPDATES = 3      # updates after which one of Vic's posts gets the Megathread tag and a general name
NEWSFEED_MEGATHREAD_PIN_HOURS = 24         # and, when nothing else is pinned, the pin for this long after each update
# Signal score for a story (every outlet carrying it), before any AI call: on a front page now +2, on the front pages
# of two outlets +1, each hour it has stayed on one +1 (up to +3), a BBC live page +3 (another outlet's live blog +1),
# and each outlet beyond the first +2 for a main outlet or +1 for a lighter one (NEWSFEED_LIGHT_OUTLETS), up to +6.
# Front pages are the feeds marked "top" below; the outlet count is the strongest signal.
# Retuned 25 Nov 2026 for 12 outlets (in practice it had been 4: the Mail and Express links were never recognised).
# Replaying the live state with the new outlets' feeds added: at +2 for every outlet, 5 more stories crossed signal 7
# that the AI had already turned down; with the tabloids and partisan sites at +1, 1 did and the posted ones were
# unchanged, so MIN_SIGNAL stays 7 and the same strength of story qualifies.
NEWSFEED_MIN_SIGNAL = 7                    # score needed to be considered for a new post
NEWSFEED_UPDATE_MIN_SIGNAL = 5             # score needed to be considered as an update to an open post
NEWSFEED_MIN_IMPORTANCE = 7                # AI importance (1-10) needed for a new post
NEWSFEED_UPDATE_MIN_IMPORTANCE = 5         # AI importance needed for an update reply
NEWSFEED_SPORT_MIN_IMPORTANCE = 9          # sport only when it's huge
# Topics never posted (or used for updates): a story whose headline, summary or link matches any of these is skipped
# before the AI sees it. Case-insensitive regexes matched on word boundaries. Oggers: no Israel/Palestine news.
NEWSFEED_EXCLUDED_TOPICS = (
    r"israel\w*", r"palestin\w*", r"gaza\w*", r"west bank", r"hamas", r"netanyahu", r"idf", r"zionis\w*",
    r"intifada", r"rafah", r"ramallah", r"jerusalem", r"tel aviv", r"al-aqsa", r"hezbollah",
)
# No new posts for individual crimes and criminal cases (Hadidas, 31 Dec 2026: members weren't replying to them). Crime
# policy, cyber attacks, spying, terrorism and cases involving politicians still count; see crime_case in JUDGE_PROMPT.
NEWSFEED_SKIP_CRIME_CASES = True
NEWSFEED_MAX_JUDGEMENTS = 3                # AI calls per story at most (re-judged only when its signal climbs by 2+)
NEWSFEED_CROSS_MATCH_MIN = 0.5             # headline word overlap for "the same story" across outlets (heuristic)
NEWSFEED_CROSS_MATCH_BORDERLINE = 0.3      # overlap from here up to CROSS_MATCH_MIN: the AI is asked if it's the same story
NEWSFEED_THREAD_PREFILTER_MIN = 0.25       # word overlap for an open post to be shown to the AI as a possible match
NEWSFEED_PIN_MEGATHREADS = True            # pin a live-page megathread when nothing else in the forum is pinned (or Vic's own lower-rated breaking pin)
NEWSFEED_UNPIN_AFTER_HOURS = 6             # unpin Vic's megathread once its live page has left the front page this long
NEWSFEED_STATE_FILE = os.path.join(JSON_DATA_DIR, "newsfeed_state.json")
NEWSFEED_ENGAGEMENT_FILE = os.path.join(JSON_DATA_DIR, "newsfeed_engagement.json")
NEWSFEED_SUBSCRIPTIONS_FILE = os.path.join(JSON_DATA_DIR, "newsfeed_subscriptions.json")  # who follows which post
# outlet: (name in the footer, short name for "Also covered by", paywall). paywall "free" can be the main link, "partial"
# only when no free outlet has the story, "full" never (the Times and the FT are left out entirely for that reason).
NEWSFEED_OUTLETS = {
    "bbc": ("BBC News", "BBC", "free"),
    "sky": ("Sky News", "Sky", "free"),
    "itv": ("ITV News", "ITV", "free"),
    "i": ("the i Paper", "i Paper", "free"),
    "guardian": ("the Guardian", "Guardian", "free"),
    "independent": ("the Independent", "Independent", "free"),
    "mirror": ("the Mirror", "Mirror", "free"),
    "huffpost": ("HuffPost UK", "HuffPost", "free"),
    "mail": ("the Daily Mail", "Mail", "free"),
    "express": ("the Daily Express", "Express", "free"),
    "sun": ("the Sun", "Sun", "free"),
    "gbnews": ("GB News", "GB News", "free"),
    "telegraph": ("the Telegraph", "Telegraph", "partial"),
}
# Main link preference, most neutral first. Partial-paywall outlets always come after every free one.
# Sources from all sides (Oggers, 25 Nov 2026): the broadcasters and the i, then the Guardian and the Independent, then
# the tabloids and partisan sites, left and right. Those count towards coverage and show in "Also covered by", and are
# the main link only when nobody above has the story. The Telegraph is partly paywalled, so it comes last.
NEWSFEED_MAIN_LINK_ORDER = ("bbc", "sky", "itv", "i", "guardian", "independent", "mirror", "huffpost", "mail",
                            "express", "sun", "gbnews", "telegraph")
# Tabloids and partisan sites: each counts +1 towards a story's signal instead of +2, since they pile onto crime and
# celebrity stories the broadsheets and broadcasters treat as minor, and six of them would otherwise swamp the score.
NEWSFEED_LIGHT_OUTLETS = ("mirror", "huffpost", "mail", "express", "sun", "gbnews")
# Outlets whose links Discord can't preview, so their posts had no thumbnail. Vic attaches the feed's picture instead
# (Oggers, 16 Nov 2026).
NEWSFEED_ATTACH_IMAGE_OUTLETS = ("sky",)
# Forum tags come from Jev (one yes/no question per tag, lib/features/news_tags_jev.py), falling back to the OpenAI
# judgement's tags when Jev has no verdict. Off goes back to the OpenAI tags only (Oggers, 16 Nov 2026).
NEWSFEED_JEV_TAGS = True
# Posts members make in the news forum get Jev's tags too, added to the ones they picked (Oggers, 25 Nov 2026).
NEWSFEED_MEMBER_JEV_TAGS = True
# A member's post titled with a bare link is replaced by Vic's, with the article's headline and "Submitted by" the member;
# theirs is deleted and kept in the delete log (Hadidas, 31 Dec 2026). See lib/features/news_link_posts.py.
NEWSFEED_REPOST_LINK_TITLES = True
# A tag a member chose that Jev scores under this gets a card with Remove / Keep buttons for a person to decide; Jev never
# removes a member's tag itself (Oggers, 25 Nov 2026). The card goes to #vic-root and pings Oggers for now; it could move
# to the community management channel once the forum is public.
NEWSFEED_TAG_DISPUTE_BELOW = 0.2
NEWSFEED_TAG_DISPUTE_CHANNEL_ID = 1141037835445616640
NEWSFEED_TAG_DISPUTE_PING = 404634271861571584
# The news forum's tags, in the order they show (Oggers asked for more granular ones, 25 Nov 2026). Discord allows 20
# per forum. A name already in the forum keeps its tag id, so posts keep it; "was" renames an old tag in place. A tag
# in the forum but not here is removed (Local went into Nations & Regions, Elections into the politics and place tags).
# Good News is the tone tag (Oggers wanted a way to see only positive news). Heavy was a tag for a few minutes on 25 Nov
# 2026; Oggers dropped it for Royals, then swapped Royals (too few hits) for AI. The "heavy" tone is still judged (it stops a grim story counting as Good News).
# Applied once with the forum sync (newsfeed.forum_tag_payload), then every post is retagged (newsfeed.retag_post).
NEWSFEED_FORUM_TAGS = (
    # (name, emoji, old name it replaces or None)
    ("UK Politics", "🏛️", None),
    ("UK & EU", "🤝", None),
    ("Nations & Regions", "🗺️", None),
    ("Business & Economy", "💷", None),
    ("Cost of Living", "🛒", None),
    ("Crime & Courts", "⚖️", None),
    ("Immigration", "🛂", None),
    ("Health", "🏥", None),
    ("Education", "🎓", None),
    ("Environment", "🌱", None),
    ("Tech & Science", "🔬", None),
    ("Conflict & Defence", "⚔️", None),
    ("US", "🗽", None),
    ("Europe", "🏰", None),
    ("Middle East", "🏜️", None),
    ("World", "🌍", None),
    ("Sport", "⚽", None),
    ("Good News", "🌞", None),
    ("AI", "🤖", None),
    ("Megathread", "📌", None),
)
# Articles at these URL paths are paywalled whatever the outlet, so they are never the main link.
NEWSFEED_PAYWALL_URL_PATTERNS = ("/independentpremium/", "/premium/")
# name: (url, outlet, kind). kind "top" is a curated front page (being there, and for how long, counts), "section" any
# other feed (it only counts as coverage). The Guardian's UK front and the Independent's main feed carry everything they
# publish (100+ items), so they are sections. All verified from the VM on 9 Nov 2026.
# Not read: ITV News (www.itv.com accepts the connection from the VM but never answers, on every feed and User-Agent
# tried). It stays in NEWSFEED_OUTLETS, so a working feed only needs adding here.
# Added 25 Nov 2026, all checked fresh from the VM: the Mirror, HuffPost UK, the Telegraph (its main feed is fresh again;
# its news and politics feeds are still stale, and much of the main one is sport or older pieces, which the age and
# section filters drop), GB News, the Sun and the i. None of them is a curated front page, so all are sections.
NEWSFEED_FEEDS = {
    "bbc_top": ("https://feeds.bbci.co.uk/news/rss.xml", "bbc", "top"),
    "bbc_politics": ("https://feeds.bbci.co.uk/news/politics/rss.xml", "bbc", "section"),
    "bbc_uk": ("https://feeds.bbci.co.uk/news/uk/rss.xml", "bbc", "section"),
    "bbc_world": ("https://feeds.bbci.co.uk/news/world/rss.xml", "bbc", "section"),
    "bbc_business": ("https://feeds.bbci.co.uk/news/business/rss.xml", "bbc", "section"),
    "bbc_technology": ("https://feeds.bbci.co.uk/news/technology/rss.xml", "bbc", "section"),
    "bbc_science": ("https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "bbc", "section"),
    "bbc_scotland": ("https://feeds.bbci.co.uk/news/scotland/rss.xml", "bbc", "section"),
    "bbc_wales": ("https://feeds.bbci.co.uk/news/wales/rss.xml", "bbc", "section"),
    "bbc_northern_ireland": ("https://feeds.bbci.co.uk/news/northern_ireland/rss.xml", "bbc", "section"),
    "bbc_us_canada": ("https://feeds.bbci.co.uk/news/world/us_and_canada/rss.xml", "bbc", "section"),
    "sky_home": ("https://feeds.skynews.com/feeds/rss/home.xml", "sky", "top"),
    "sky_uk": ("https://feeds.skynews.com/feeds/rss/uk.xml", "sky", "section"),
    "sky_politics": ("https://feeds.skynews.com/feeds/rss/politics.xml", "sky", "section"),
    "sky_world": ("https://feeds.skynews.com/feeds/rss/world.xml", "sky", "section"),
    "guardian_uk": ("https://www.theguardian.com/uk/rss", "guardian", "section"),
    "guardian_uk_news": ("https://www.theguardian.com/uk-news/rss", "guardian", "section"),
    "guardian_politics": ("https://www.theguardian.com/politics/rss", "guardian", "section"),
    "independent_top": ("https://www.independent.co.uk/rss", "independent", "section"),
    "independent_uk": ("https://www.independent.co.uk/news/uk/rss", "independent", "section"),
    "mail_news": ("https://www.dailymail.co.uk/news/index.rss", "mail", "section"),  # news only; home is mostly showbiz
    "express_news": ("https://www.express.co.uk/posts/rss/1/news", "express", "section"),
    "express_politics": ("https://www.express.co.uk/posts/rss/139/politics", "express", "section"),
    "independent_politics": ("https://www.independent.co.uk/news/uk/politics/rss", "independent", "section"),
    "mirror_news": ("https://www.mirror.co.uk/news/?service=rss", "mirror", "section"),
    "huffpost_uk": ("https://www.huffingtonpost.co.uk/feeds/index.xml", "huffpost", "section"),
    "telegraph_main": ("https://www.telegraph.co.uk/rss.xml", "telegraph", "section"),
    "gbnews_news": ("https://www.gbnews.com/feeds/news.rss", "gbnews", "section"),
    "gbnews_politics": ("https://www.gbnews.com/feeds/politics.rss", "gbnews", "section"),
    "sun_news": ("https://www.thesun.co.uk/news/feed/", "sun", "section"),
    "i_main": ("https://inews.co.uk/news/feed", "i", "section"),  # news only: the whole-site feed's 10 are mostly not
}

# /wrapped stops being registered from this moment (first Monday of January 2027, UK midnight = UTC in winter).
import datetime as _wrapped_dt
WRAPPED_END = _wrapped_dt.datetime(2027, 1, 4, tzinfo=_wrapped_dt.timezone.utc)
