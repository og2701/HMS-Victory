# UKPlace Wrapped 2026

Plan for the end-of-year video: a portrait (9:16), roughly three-minute story of the server's
year, built from `chronicle.db` and `database.db`, rendered frame-exact the way the Big Brother
replay was.

Taking this over? Start with `docs/wrapped-2026/HANDOFF.md`. The hand-picked content (`hof_picks.json`),
the owner's held-back notes for the final run (`year-end-notes.md`) and the first-pass findings live in
`docs/wrapped-2026/` on this branch. Only the songs stay off it (the repo is public and they're
copyrighted): they're on the dev Mac in `~/Desktop/UKPlace Wrapped 2026/music/`, which the main checkout
links as `scratch/wrapped-2026`.

## Last year's video (2025)

A two-minute portrait story with a segmented progress bar along the top, set to music, every
slide a red or blue gradient with the same bold type. In order:

1. Title card with the server icon.
2. Total messages ("across 350 days").
3. When you talk: activity by hour.
4. Busiest day.
5. Top 10 channels.
6. Community Awards, four grids of four: Night Owl, Early Bird, The Waffler (longest average
   message), Silent Type (shortest), The Shouter (most ALL CAPS), Nosey Parker (most
   questions), Hype Machine (gave most reactions), Local Celeb (mentioned most), Media Mogul
   (most files), Emoji Artist, The Gossip (mentioned others most), The Plug (most links),
   The Replier, Crowd Pleaser (got most reactions), The Tourist (most channels), The
   Committed (most active days).
7. Iconic Duo (interactions both ways) and It's Complicated (one-way mentions).
8. Biggest Fan (reactions one way) and Proper Mates (reactions both ways).
9. Hall of Fame, about six slides of starred messages.
10. Top emoji, top reactions.
11. Top talkers, reaction leaders.
12. "Thank you" over a wall of member avatars.

**Keep:** the awards grid (the best part, so double it), the duo and fan slides, Hall of Fame,
the emoji slides and the avatar wall ending.

**Fix:**

- The hour chart was in UTC. Use `local_hour`, which is UK time.
- Hall of Fame took about 30 of the 120 seconds, and one slide held a full-screen essay for six
  seconds that nobody could read. Five or six short messages, one per beat.
- Most lists sat still for 4-6 seconds. Count numbers up and reveal #1 last.
- Last year's numbers don't match the chronicle (it has 2025's busiest day as 27 January, not
  9 July, and more messages overall), so they came from a thinner source. Every comparison
  with 2025 should be recomputed from the chronicle, never read off last year's video.

## What the data covers

| Source | Covers 2026 from | Notes |
| --- | --- | --- |
| `messages`, `mentions`, `emoji_uses`, `message_edits` | 1 Jan (backfilled) | Also all of 2025, so every stat can be compared year on year. |
| `reactions`, `reaction_counts` | 1 Jan (backfilled) | Backfilled reactions carry the message's time, not when the reaction was added. |
| `voice_events`, `interactions`, `member_events` | 22 Sep | Recorder went live then. Cannot be recovered earlier. |
| `audit_log` | 17 Aug | Discord only keeps 45 days. |
| Deleted messages | 22 Sep | The backfill can't see messages that were already gone. |
| `daily_summaries`, `balance_snapshots/` | 19 Jan | Joins, leaves, bans and boosts per day; one full balance dump per day. |
| `user_transactions` | all year | Every UKPence movement with a reason. Pruned at 400 days, so extract by early February 2027. |
| `casino_results` | 2 Jun | Poker isn't in it; only in `user_transactions`. |
| `pvp_results`, `kart_*`, `climb_*`, `spitfire_*`, `paperboy_*`, `pay_transfers`, `shop_purchases`, `lottery_*`, `bb_*` | when each feature launched | Full history. |
| `xp`, Wordle, crossword, `skyrim_profiles.json` | current state only | See gaps. |

## Gaps to fix before December

1. **XP has no history.** Fixed: `xp_daily` keeps a row for each day a member's XP changed
   (hourly `snapshot_xp`), so a year's gains and level-ups can be worked out. It started in
   October 2026, too late for this year's video, so it's for 2027.
2. **Wordle and crossword wipe each day.** Fixed: every game is written to `wordle_results` and
   `crossword_results` as it's played (guesses, solved, hints, wrong answers, payout). Also
   from October 2026, so also for 2027.
3. **Skyrim keeps lifetime totals only.** Fine this year since it's new, but snapshot it on
   31 December so 2027 can be diffed.
4. **Voice, slash commands and joins via the gateway** only start on 22 September. Nothing to
   do but keep recording; those slides say "since September" or get cut.
5. **Moderation before 17 August.** Discord keeps 45 days of audit log, so the chronicle's starts
   on 17 August. Wick's mod log (#police-station) and Ticket Tool's closed tickets
   (#ticket-archive) cover the whole year instead: the chronicle keeps their messages but not
   their embeds, so `fetch_logs.py` (run by `pull.sh`) re-reads them into `mod_logs.json`. Wick's
   cases give type, moderator, target and reason; each ticket lists who spoke in it and how much.

County balls are left out of the Wrapped altogether.

## Chapters (draft)

1. **Cold open and title.**
2. **The year in numbers**, each with its change on 2025, including the date 2026 passed all of
   2025's messages.
3. **The calendar:** month by month with the spikes labelled, a contributions-style heatmap of
   every day, busiest day, busiest weekday, posting by hour in UK time.
4. **Channels:** top 10, the riser and the faller against 2025, channels born this year.
5. **Community Awards:** last year's 16 plus the new ones below.
6. **People:** most replied-to, iconic duos, one-way traffic, biggest fans, rivals, and a
   friend-group map drawn from the reply graph.
7. **Hall of Fame:** five or six short ones. Then **the iceberg**: the /iceberg picture fills in level by
   level, then the camera dives down it, stopping on the entries with a story (where it came from, and
   the message that started it).
8. **Words and emoji:** top emoji and reactions, words of each month, the laugh index, the swear
   jar (swears per message against last year, the top words with one vowel starred and who said
   each most, the potty mouth and the cleanest regular; "damn" isn't a swear) and the poo index (poo by month, against last year,
   the peak day and the chief poo officer).
9. **Casino.**
10. **UKPence.**
11. **Games:** Kart, the daily games, Skyrim.
12. **Big Brother**, pointing at the full replay.
13. **Badges:** the haul by tier and the rewards paid, a medal table (golds first, like the
    Olympics), the rarest, the ones nobody has yet, and the secret ones, counted but never named
    or shown.
14. **Server life:** members in and out, boosts, new emoji, the Halloween icons.
15. **Thank you** over the avatar wall: as the camera pulls back from one face, "Every square in this flag is
    one of you"; then THANK YOU on the chorus, the friendships that started this year (two current members who
    had never replied to each other before January and have swapped 100+ replies since), and "In your words":
    messages where people said what the server means to them, three at a time over the dimmed flag, before the
    goodbye. Those are
    picked by hand into `finale` in the picks file (`[{"id", "text"}]`, text optional for trimming); at year end,
    search the chat for new ones ("love this server", "you guys are", "miss you guys") and keep the best few.

## Award catalogue

Last year's 16 stay. New for 2026:

| Award | Stat | Source |
| --- | --- | --- |
| High Roller | most UKPence staked | `casino_results` |
| Lucky Sod | biggest single casino win | `casino_results` |
| The House's Best Friend | biggest net casino loss | `casino_results` |
| Philanthropist | most UKPence sent with /pay | `pay_transfers` |
| Rookie of the Year | most messages from someone whose first ever message was in 2026 | `messages` |
| Glow-up | biggest rise in messages on 2025 | `messages` |
| The Welcomer | most new members welcomed | `user_transactions` |
| The Bot's Best Friend | most replies to HMS Victory | `messages` |
| Voice Note Royalty | most voice notes | `messages.flags` (8192) |
| The Most British | innit, mate, proper, cheers, bruv per message | `messages` |
| The Apologist | most "sorry" | `messages` |
| The Glue | talked to the most different people | `messages` reply graph |
| Conversation Starter | messages after 30+ minutes of silence that got the most replies | `messages` |
| Conversation Killer | last word before the longest silences | `messages` |
| The Perfectionist | most edits | `message_edits` |
| The Dry Texter | most messages that were just "ok", "yeah" or "fair" | `messages` |
| The Laugh Track | most messages that were just "lol", "lmao" or 😭 | `messages` |
| The Fake Goodnight | said goodnight, still posting half an hour later | `messages` |
| Own Biggest Fan | most reactions on their own messages | `reactions` |
| Ratio King | most replies with more reactions than the message they answered (five at least) | `reactions` |
| Frenemies | the pair trading the most "shut up"/"idiot"/"clown" replies (three each way at least) | `messages` |
| Biggest Simp | most hearts from one person to one other | `reactions` |
| Shouting into the Void | share of a regular's messages with no reply and no reaction | `messages`, `reactions` |
| The Peacemaker | most "calm down", "chill out", "guys stop" | `messages` |
| AutoMod's Favourite | most messages blocked by AutoMod (audit log, from 17 August) | `audit_log` |
| Identity Crisis | most nickname changes (from 22 September) | `member_events` |
| Hardest Worker | most Wick mod cases plus tickets worked | `mod_logs.json` |
| Low-key Hardest Worker | most cases and tickets per message sent (50 jobs at least) | `mod_logs.json`, `messages` |
| Ticket Hero | most tickets worked (spoke in, and didn't open) | `mod_logs.json` |
| Night Shift | most mod cases between midnight and 6am | `mod_logs.json` |
| The Shipwright | updates to HMS Victory this year (every branch), and the messages it sent; the runners-up are the other people who've worked on the bot, listed as `shipwright_crew` (member ids, in order) in the picks file | `git`, `messages` |
| Server Architect | changes to channels, permissions, roles and settings, by hand and through HMS (its reasonless changes are the developer's scripts; Big Brother, raid lockdowns and the Halloween icons don't count) | `audit_log` |
| Kart Champion | most wins, plus fastest lap per track | `kart_results` |
| Rival of the Year | most PvP games against one person (bots excluded) | `pvp_results` |
| Most Dead | most Skyrim deaths | `skyrim_profiles.json` |
| Badge Hunter | most badges earned in 2026 | `user_badges` |
| Paper Round | most newspapers delivered | `paperboy_runs` |
| Big Spender | most spent in the shop | `shop_purchases` |
| Rags to Riches | biggest climb from lowest to highest balance in the year | `user_transactions.balance_after` |
| Most Roasted / Most Shut | | `roast_targets`, `shut_counts` |

## More ideas

**Words**

- Laugh index: "lol" is used a quarter less per message than in 2025. What replaced it?
- Words of the month: the words that spiked each month, and slang that was born in 2026.
- Longest message of the year, scrolled past at speed as a joke.
- Swear jar: server total and swear of the year.
- Languages: what got translated most (`translation_log`).

**Time**

- The first message of 2026 (one second after midnight) and the last one.
- The quietest moment of the year: the longest silence in general.
- The peak minute.
- Busiest weekday (Tuesday, so far).

**People**

- Super reactions spent (`reactions.burst`).
- The year's polls and their winners (49 polls; final tallies can be read off the messages).
- Six degrees: the average number of hops between any two regulars in the reply graph.

**Server**

- Member count over the year, joins and leaves by month, boosts gained.
- New emoji added in 2026 and which of them caught on.
- HMS Victory's own year: messages sent, commands answered, the reserve it holds.
- A light mod slide: timeouts and bans since August.

**Money and games**

- Money supply over the year, and how much of it the top 10 hold.
- Peak balance of the year, and the biggest single-day swing.
- The casino's worst night, and the only games the house lost on.
- Lottery winners, bond investors, shutcoins.
- Daily games totals: height climbed, papers delivered, Spitfire high scores.
- Skyrim: dragons slain and deaths across the whole server.

**Format**

- A 15-second teaser a few days before.
- A "moment of the year" poll in December (poll votes are recorded now) feeding the last
  chapter.
- Hall of Fame nominations from members.
- Personal Wrapped: a tap-through version inside the /games activity, ending on a shareable
  card, built from the same slides and `queries.user_wrapped`.
- "Guess who" reveals: the stat first, a beat, then the avatar.
- A 2027 predictions slide.

## Building it

Everything lives in `scripts/wrapped/`. Four steps, all run from a Mac, none of them heavy on the VM:

```bash
HMS_VM=ubuntu@<host> HMS_VM_KEY=<key.pem> scripts/wrapped/pull.sh <data dir>
python3 scripts/wrapped/extract.py --data <data dir> --out <data dir>/wrapped.json --since 2026-01-01 --until 2027-01-01 \
    --hof-picks docs/wrapped-2026/hof_picks.json
python3 scripts/wrapped/build.py <data dir>/wrapped.json <out dir>/index.html
PLAYWRIGHT_CORE=<node_modules>/playwright-core/index.mjs node scripts/wrapped/render.mjs <url of index.html> wrapped.mp4
```

1. **Pull.** `pull.sh` streams last night's `chronicle.db.snapshot` (already a consistent copy),
   takes a SQLite backup of `database.db`, copies the JSON state files, and runs
   `fetch_discord.py` on the box to read names, avatars, channels and emoji through the bot.
   Keep the data dir out of the repo; it is every message the server has sent.
2. **Extract.** `extract.py` turns it all into one `wrapped.json` (about 150 KB) in under a
   minute. `--until` is exclusive and defaults to today. It writes `unresolved.txt` listing
   anyone it shows who has left the server; run `pull.sh <data dir> $(cat unresolved.txt)` and
   extract again to name them. Calendar captions for the busiest days are in `MOMENTS` at the
   top: check each new spike against what people were saying before trusting a caption.
   It also writes `hof_candidates.json`: the Hall of Fame plus the year's most-laughed-at short
   messages. Read it and pick the Hall of Fame slides into `hof_picks.json` (slides of three, each
   with a title; it lives in the ignored scratch folder), plus the "Meanwhile..." interludes: single
   funny messages, each with the id of the scene it follows. Without picks, the top Hall of Fame
   posts are used and there are no interludes. The picks file also holds the **iceberg** stories:
   `"iceberg": [{"entry", "story", "quote", "count"}]`, where `entry` is an /iceberg entry's text,
   `story` a line or two on where it came from (dated, found by searching the chronicle for the
   phrase), `quote` an optional `{"id", "text", "reply", "former"}` (a message id, with an optional
   shortened text; `reply` also shows the message it answered, Discord-style; quotes from people who have
   left are dropped unless `former` is set, and then they show as "A former member", or `name` gives the
   name to show them under), and `count` an optional
   `{"user": "bot" | id, "regex", "after"}` that fills `{n}` in the story with how many of that
   person's messages this year match. The iceberg scene draws every entry from the `iceberg`
   table over the bot's own picture (`data/image.png`, lettering in `data/fluff.ttf`), so new
   entries appear on their own; at year end, look for new entries worth a story.
3. **Build.** `build.py` bundles the player (`scripts/wrapped/player/`) and the JSON into one
   self-contained page. Opened in a browser it plays; `#scene=skyline` or `#t=42` jumps.
4. **Render.** `render.mjs` opens the page in headless Chrome with the GPU, steps every frame
   through `window.WRAP.seek`, and encodes 1080x1920 at 25fps. `--stills <dir> skyline+3 ...`
   renders single frames for checking a scene without a full render, and `--qa` checks every
   scene at the moment it's fully revealed for text running off the screen, cut off by its panel,
   or sitting on other text, and prints each scene's length. Run it after any change to copy or
   layout. For Discord, re-encode the master with `-crf 30 -preset veryslow -tune animation` and
   128k AAC: about 84 MB at ten minutes, 13% smaller than `-preset slow` for the same quality (SSIM
   0.966 against the master). Halving that costs visible sharpness (720p two-pass is the best of a
   bad lot at 50 MB), and H.265 or AV1 would save 40% but Discord often won't play them inline.

How the player works: every frame is a pure function of time. Scenes build their DOM once, and
`data-a` attributes, number rolls, pixel-reveal avatars, card flips and the three.js world are
all computed from the scene clock, so any frame can be rendered on its own and the video is
frame-exact. Scenes are listed in order in `scenes-a.js` and `scenes-b.js`, and a scene whose data
is missing (no casino, no Big Brother) drops itself.

Scene lengths are worked out, not set: a scene stays up until everything in it has arrived, plus
reading time for the words on it (about four a second, capped at 5.4s), plus the transition out.
The `dur` on a scene is only its minimum, for camera moves that need longer; `fixed: true` pins
it (chapter cards, the title). Big numbers and titles shrink themselves to fit their panel, so a
longer name or a seven-digit count in December won't run off the edge. The first cut came out at
4:37 and was too quick to read; with reading time and the extra awards, duos, squads and Hall of
Fame, the Shut page and the interludes it's about 9 minutes.

Rules the extract already follows:

- Only current members are ever named or shown: awards and runners-up, duos, the web, squads,
  the Hall of Fame, the casino and money lists, the avatar flag. People who have left still count
  in every total.
- Bots never count, anywhere: their messages, emoji and reactions are out of every stat, so the
  bot's own Wordle squares and medals don't top the emoji chart and its ticks don't top reactions.
  The developer's test account is treated the same (`TEST_ACCOUNTS` in `extract.py`), as the bot's
  own leaderboards do: it holds test badges no one could have earned yet.
- Secret badges are counted (how many people found each one) but their names and icons never
  appear, so the video doesn't give them away.
- Reactions are counted the same way for both years: reactions on messages sent in the window,
  as they stand now (adds less removals), from people. Discord's per-message totals stop when
  the reaction history was filled in, so they're not used for totals.
- "Share of your messages" awards (Night Owl, Shouter and so on) need 10,000+ messages, so
  they go to people everyone knows.
- Days and hours are UK time (`local_day`, `local_hour`), never UTC.
- The longest message is shown by its size only, never its text.
- Words of the month leave out the names of anyone with 300+ messages, since names spike too.

## Soundtrack

Real songs, nearly all British, one per section. The files are bought by hand (never ripped) and kept
in `scratch/wrapped-2026/music/` under these names; the render step will cut each to its section from
the audio itself, with crossfades, and time the big moments to the beat. Song positions below are
approximate until the files are in. Real songs make this a Discord-only cut: YouTube and TikTok would
mute or claim it.

| File | Song | Plays over |
| --- | --- | --- |
| `parklife` | Parklife - Blur | Title and The Numbers |
| `dont-stop-me-now` | Don't Stop Me Now - Queen | The Awards, from where the band kicks in |
| `bitter-sweet-symphony` | Bitter Sweet Symphony - The Verve | The People, from the strings |
| `shut-up` | Shut Up - Stormzy | The Shut page |
| `only-fools-and-horses` | Only Fools and Horses theme - John Sullivan | The Hall of Fame and the iceberg |
| `push-the-button` | Push the Button - Sugababes | The Words, straight through (a skip to get the opening hook in as well sounded wrong): "the early conversation piece" over the words of the month, and the chorus's "push the button" as the Poo Index lands |
| `gold` | Gold - Spandau Ballet | Casino and Money, "Gold!" on the biggest win |
| `vindaloo` | Vindaloo - Fat Les | The Games |
| `big-brother-theme` | Big Brother UK TV Theme - Elementfour | Big Brother |
| `dont-look-back-in-anger` | Don't Look Back in Anger - Oasis | From the Badges on: the verse under the badges, and the chorus as the avatar flag fills the frame |

Sound effects are synthesised by the mixer, so nothing has to be fetched: a Big Ben strike at midnight
in the cold open, the UK Emergency Alert (both tones at once, a long blast and two short) as the
busiest ten minutes says everyone's phone went off, with the music dipping under it, and a soft
message chime as each "Meanwhile" message pops up. The Hall of Fame theme is the Only Fools and Horses
theme (Yakety Sax was American).

Building it, after the silent render:

```bash
~/.venv/bin/python scripts/wrapped/soundtrack.py analyze scratch/wrapped-2026/music
node scripts/wrapped/render.mjs <page url> --timeline timeline.json
~/.venv/bin/python scripts/wrapped/soundtrack.py mix scratch/wrapped-2026/music timeline.json silent.mp4 wrapped.mp4
```

`analyze` finds each song's beat grid and lines up time-synced lyrics (lrclib, in `music/lyrics/`)
against the actual file, which matters because music-video audio can carry an intro the album doesn't
(Parklife's runs 17 seconds; the Bitter Sweet Symphony video edit drops 51 seconds of the album's). It
writes `<song>.analysis.json` with every lyric line at its real time. `cues.json` then says which song
plays over which scenes and syncs a moment of the song to a moment of a scene, e.g. Gold's first
"Gold!" (47.4s) to the biggest-win reveal, or Oasis's "And so Sally can wait" (70.7s) to the THANK
YOU slam. A "Meanwhile" doesn't change the song: the song before it carries on, muffled as if from
the next room (a steep low-pass faded in and out against the dry mix), and comes back clear for the
next scene. Where one song ends as the next begins, the old one plays to its last big bass hit, then
sweeps down a low-pass and fades out from under the new one, which comes in on a hit of its own as the
chapter card's number slams in; a cue marked `"cut": true` cuts in instead (Shut Up, the Big Brother
theme), because there the jolt is the joke. Because cues name scenes, they keep working when
scene lengths change. Every song is levelled to the same loudness over the stretch it plays, and a
limiter keeps the mix at -2dB.

## Personal Wrapped

Everyone also gets their own: a summary card (a 1080x1350 picture) for every current member with 10+
messages in the year, and a video of under a minute (720x1280) for everyone with 50+. The frame is the
same for everyone; what's in it is theirs. Ten scenes: their name; their messages (rank, change on last
year, words, days, longest streak); their biggest day and hours; their channels; their people (their best
mate, then the five strongest of eleven kinds of connection, scored against what's typical for each:
biggest fan, who they react to, who pings them, who they ping, their late-night crew, their sparring
partner, who sends them hearts, who finds them funniest, who shuts them up, who they reply to, who
replies to them; the same person can come up more than once); their vibe (top emoji, then their four
**highlights**: the stats they rank highest for in the server, out of laughs, hearts and reactions on
their messages, reactions given, swears, poo, GIFs, stickers, voice notes, pictures, questions, caps,
Hall of Fame, badges and casino games); who they were (their **persona**, most impressive first: an
award they won in the main video, else a top-20 place in the server, else the habit they're most
unusual at, "more than N% of us"); their biggest hits (their three most-reacted messages, or their first
message of the year); their trophies (awards, or their best rankings, plus badges, Hall of Fame,
casino); and their card (best mate, biggest fan, top emoji, peak hour, top channel, streak, and their
top three highlights). Every scene has a fixed length, so every video runs 59 seconds over the same
soundtrack (Don't Stop Me Now, "(Don't stop me now) I'm having such a good time" landing on who they
were).

```bash
python3 scripts/wrapped/extract.py ... --personal $D/personal.json        # alongside the usual run
python3 scripts/wrapped/build.py $D/personal.json $D/out/personal.html --personal
node scripts/wrapped/render.mjs http://localhost:5193/personal.html --timeline $D/ptimeline.json
python3 scripts/wrapped/soundtrack.py mix <music dir> $D/ptimeline.json - $D/personal-bed.m4a <music dir>/personal-cues.json
node scripts/wrapped/render.mjs http://localhost:5193/personal.html --personal $D/personal-out $D/personal-bed.m4a all
```

The last step writes `<member id>.jpg` and `<member id>.mp4` for everyone (about an hour for ~500
videos and ~1,100 cards with six workers), skipping files already made, so it can be stopped and
re-run. `personal.html?u=<id>` plays anyone's video in a browser and `?u=<id>&card=1` shows their card.
The personal cue sheet is one line: `{"song": "dont-stop-me-now", "from": "p-intro", "to": "p-card",
"sync": [69.8, "p-you", 0.6], "fade_in": 0.4, "fade_out": 2.5}`.

## Cue sheet (backup)

The mixer reads `scratch/wrapped-2026/music/cues.json`, which sits beside the song files and isn't
committed. This is a copy as of October 2026; if the folder is lost, paste it back as that file.
`sync` is [song seconds, scene, seconds into the scene]; `cut` cuts in instead of handing over.

```json
[
 {"muffle": "meanwhile-*", "cutoff": 500},
 {"sfx": "bigben", "scene": "cold", "at": 1.47, "gain": -12},
 {"song": "parklife", "from": "title", "to": "channels", "sync": [17.0, "title", 0.4], "fade_in": 0.2},
 {"song": "dont-stop-me-now", "from": "ch-awards", "to": "main-character", "sync": [29.0, "ch-awards", 1.0]},
 {"song": "bitter-sweet-symphony", "from": "ch-people", "to": "reaction-duos-1", "sync": [0.0, "ch-people", 0.0], "fade_in": 0.1},
 {"song": "shut-up", "from": "shut", "to": "shut", "sync": [32.0, "shut", 1.0], "fade_in": 0.1, "fade_out": 0.6, "cut": true},
 {"sfx": "alert", "scene": "busiest", "at": 2.4, "gain": -8, "duck": -12},
 {"song": "bitter-sweet-symphony", "from": "busiest", "to": "rookies", "sync": [84.0, "busiest", 0.0], "fade_in": 0.4},
 {"song": "only-fools-and-horses", "from": "hof-0", "to": "iceberg", "sync": [0.0, "hof-0", 0.0], "fade_in": 0.1},
 {"song": "push-the-button", "from": "ch-words", "to": "longest", "sync": [64.8, "poo", 0.4]},
 {"song": "gold", "from": "ch-casino", "to": "rags", "sync": [47.4, "casino-moments", 0.9]},
 {"song": "vindaloo", "from": "ch-games", "to": "daily", "sync": [137.8, "kart", 0.3]},
 {"song": "big-brother-theme", "from": "big-brother", "to": "big-brother", "sync": [0.0, "big-brother", 0.0], "fade_in": 0.05, "fade_out": 0.8, "cut": true},
 {"song": "dont-look-back-in-anger", "from": "ch-badges", "to": "finale", "sync": [70.7, "finale", 5.2], "fade_out": 3.0},
 {"sfx": "ping", "each": "meanwhile-*", "at": 0.4, "gain": -9}
]
```

## Timeline

- **October:** the gap fixes above.
- **November:** extract and stats against January to October; pick what's actually interesting;
  first scenes.
- **December:** script, music, polish, a full dry-run render around the 28th.
- **1 January:** final extract through 31 December, render, post.

## Open decisions

- Narrated (like the Big Brother replay) or music only, like last year.
- Whether stats that could embarrass someone (biggest casino loss, most deletes) name them or
  stay anonymous.
- Whether Personal Wrapped ships alongside the video or after it.
