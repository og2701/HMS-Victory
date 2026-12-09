# Wrapped 2026: notes for the year-end run

Notes the owner sends between now and the final data pull. Log each one here (dated, newest at the
bottom), commit and push it, and don't act on it until the year-end re-render; then work through every
open item before rendering, and move each to Done as it's handled.

## Open

- (Suggested 13 Oct, no answer yet) Personal Wrapped title: should being #1 in the server for something
  (e.g. most messages) outrank an award like Ticket Hero? Ask again at year end.
- (14 Oct) MUST include the bot "fighting back" moment - user finds it very funny:
  https://discord.com/channels/959493056242008184/959493057076666380/1559326282947240067 (#general, 13-14 Oct).
  Read the conversation around it in the year-end pull (it's after the 13 Oct snapshot), then work out
  where it fits best: a Meanwhile, a Hall of Fame slide, or alongside the bot's iceberg stories.
- (15 Oct) Add **Spayed**: how many BallsDex farmers the bot has spayed (NOT the BallsDex catch leaderboard, and not
  county balls). Feature: lib/features/ball_spay.py on main, live from 14 Oct 2026 (user announced it 14 Oct 16:34:
  "the bot is now auto-spaying ball farmers who dont chat in the server"). Members with 5+ BallsDex catches and under
  10 counted messages in 30 days get the Spayed role (role id 1427763687871217778, hides bot-spam); it lifts after 30
  counted messages on 5 days; staff can pardon. The `ball_spays` table only holds people spayed *now* (lifted rows
  go), so count the history from the audit log / member_events (role 1427763687871217778 added and removed) plus
  `ball_spay_pardons`. USER (15 Oct): just the one stat, how many people got spayed in total - no breakdown.
  Chat reaction to quote (optional): "!spay" / "!neuter" jokes, "Ball gremlins who don't talk get spayed".
  The role used to be called "ball ban" (manual), so check whether pre-launch role adds should count.
  Placement: The Games (next to Big Brother) or On Duty. Name it something like THE SPAYING.
- (3 Nov) shuto (285860055570579457) got banned. If he's still out at the final pull, the members filter drops him
  everywhere on its own (awards, duos, best mates, personal people slots). Check the picks file for his messages
  (Hall of Fame slides, Meanwhiles, iceberg quotes, In your words) and re-fill any slide left short; the iceberg
  entry text "Shutos Grand Heist" is fine. Owner's own best mate on Kaizo's Wrapped becomes them (was 2nd to shuto).
- (7 Dec) Main video Server Twins slide: Personal Wrapped + shareable card now include "Your Server Twin" (see Done);
  at the 1 Jan final run, also add a slide/section in the main server Wrapped video showing ~5 of the closest Server Twin pairs (current members).

## Done

- (1 Dec) Squads (FRIEND GROUPS): deduplicated squad labels in `extract.py` (`used_labels` + fallback to secondary lift/top channel) so all 4 squads get unique channel/trait names.
- (1 Dec) Shut scene: removed `, to shut people without a role` from the shutcoins line in `scenes-a.js`.
- (1 Dec) Iceberg story cards: tightened `R1.h` (`910px`), card `top` (`1095px`), and spacing in `scenes-a.js` so bottom quotes (e.g. "Rinron Ramsey broke the oven") clear the bottom player edge.
- (8 Dec) Rich List (`richest`): extract top 10 in `extract.py` (`named[:10]`) and render all 10 (`#1..#3` + 2-column `#4..#10` grid in `scenes-b.js` / `style.css`) above the bottom coin stacks.
- (8 Dec) Casino Totals copy (`scenes-b.js`): replaced `"X.Xp in every pound"` with `"X.X% of all UKPence staked"`.
- (8 Dec) Skyline month labels: removed floating grey `JAN..DEC` labels (`r._months`) from `skyline` in `scenes-a.js`.
- (8 Dec) Blender 3D pass + real UKPlace pixel-art floor (`blender_floor.py`, `blender_scenes.py`, `world.js`, `build.py --floor`, `render.mjs --blender`): Cycles Metal GPU hero plates for `title`, `messages`, `skyline`, `clock`, `casino-totals`, and `richest` (with official HMS Victory UKPence anchor relief coins from `data/ukpence.svg`) over a giant non-repeating `1024x1024` server pixel-art canvas (with extracted Red Arrows V-formations, Spitfire squadrons, trains, Tube lines, Corgi, Freddie Mercury, Angel of the North, Harriers, and regional flags) shared with Three.js scenes.
- (8 Dec) Message Tower (`messages`): base-hinged lean (`27 deg`) into Bullet rigid-body collapse onto the pixel-art floor (`blender_scenes.py`).
- (8 Dec, batch 2) Card sheen & runner-ups (`style.css`, `scenes-a.js`, `main.js`): unlocked `.sheen` `max-width: none` and `2.6s` `-85%..+85%` sweep so award/duo/casino card shimmers finish cleanly past the bottom-right corner; updated `.crun` runner-up lines to crisp `Archivo` text with auto-fit.
- (8 Dec, batch 2) Network, Months, Cold Open, Skyline & Clock (`scenes-a.js`, `scenes-b.js`, `style.css`, `pieces.js`, `blender_scenes.py`): radial multi-line ring names outside avatars in `network`; cut `squads` (`FRIEND GROUPS`); tightened `.mrow` to fit all 12 months cleanly in `months`; flipped `cold` date from `31 DECEMBER 2025` to `1 JANUARY 2026` at `00:00:00`; rotated `skyline` camera 90 deg broadside so days 1..365 read chronologically left-to-right; smoothed `clock` hand sweep (`in_out_cubic` continuous sweep without mid-spin whip).
- (8 Dec, batch 2) Longest message & Big Brother expansion (`extract.py`, `scenes-b.js`, `style.css`): extracted full `words.longest.text` and scrolled Mahdi's real 3,477-char JS code in `longest`; expanded Big Brother into 3 slides (`big-brother`, `big-brother-evictions` showing all 26 housemates stamped in eviction order to the Final 5 + Winner, `big-brother-awards`) with `big-brother-theme` spanning all 3 slides.
- (8 Dec, batch 2) Hall of Fame / Meanwhiles + Finale avatars & 3 more Blender Cycles scenes (`extract.py`, `blender_floor.py`, `blender_scenes.py`, `render.mjs`, `world.js`): swapped duplicate onion bhaji message in `"WE'RE NOT OKAY"` + 7 new `meanwhile-*` interludes (in `/tmp/wrapped-dec8-full/hof_picks.json`); upgraded `swears` (refractive glass jar + 104 Bullet UKPence anchor coins), `door` (3D glossy front door swinging open with green/red cubes), and `finale` (`48x24 = 1,152` bevelled photo-tile Union Jack via `--wall-atlas`, skipping `/embed/avatars/` default Discord icons).
- (8 Dec, batch 3) Shimmer cascade, Discord Markdown, Swear Jar fill+overflow & front-facing Door (`style.css`, `core.js`, `scenes-a.js`, `blender_scenes.py`): fixed `.in > :not(.sheen)` specificity override and widened `-95%..+95%` / `2.8s` sweep so award card shimmers clear the bottom-right corner cleanly; added Discord Markdown formatting (`***`/`**`/`__`/`~~`/`*`/`_`/`\``/`||`/headings/quotes) to `richText()`; removed `JarCollar` lid on `swears`, fixed zero-overlap 4-lane x 6-tier rigid-body release with `collision_collections` isolation and dropped 320 coins so the open jar fills then overflows onto the floor; simplified `door` to a matte satin closed front-facing door with crimson border, gold doorknob, and cubes streaming strictly behind it.
- (8 Dec, batch 4) Personal Wrapped + Collector's Card rework (`extract.py`, `personal.js`, `style.css`, `core.js`, `main.js`, `render.mjs`): added bespoke Three.js 3D pieces over the real `1024x1024` UKPlace pixel-art floor (`pIntro` 3D voxel Union Jack emblem, `pMonths` 12-month skyline, `pClock` 24-hour voxel clock ring with continuous hand sweep), TF-IDF + 24-hour cosine **Your Server Twin** (`p-twin`) & signature words (`top_words`), updated 18 Oct habit-persona wording (`"more X than Y% of us"`), 3D flipping holographic Foil Persona Card (`p-you`) on the chorus drop, full Discord Markdown in `p-hit`, tier-framed badge tiles in `p-trophies`, and redesigned collector's `1080x1350` Shareable Card (with Rank Shield, 24h circadian sparkline, Best Mate / Server Twin / Biggest Fan row, Top Channel / Top Emoji / Medals row, pixel-art floor backdrop, and `PERSONAL_FULL=1` / `PERSONAL_PNG=1` export flags).
