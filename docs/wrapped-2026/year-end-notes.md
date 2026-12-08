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
- (18 Oct) Personal Wrapped habit titles (the fallback for people with no award or top-20 place): word the line
  by how unusual they are, not the raw share, e.g. THE GIF MACHINE "more GIFs than 92% of us" instead of
  "3% of your messages were GIFs" (the persona already carries `beat`). Seen on roshyrowe's card.
- (3 Nov) shuto (285860055570579457) got banned. If he's still out at the final pull, the members filter drops him
  everywhere on its own (awards, duos, best mates, personal people slots). Check the picks file for his messages
  (Hall of Fame slides, Meanwhiles, iceberg quotes, In your words) and re-fill any slide left short; the iceberg
  entry text "Shutos Grand Heist" is fine. Owner's own best mate on Kaizo's Wrapped becomes them (was 2nd to shuto).
- (7 Dec) Server Twins: in Personal Wrapped, add "Your Server Twin" (find the current member whose words and posting hours match yours most closely, and show a "separated at birth" card/slot for the pair). In the main server Wrapped video, also add a slide/section showing ~5 of the closest Server Twin pairs (current members).

## Done

- (1 Dec) Squads (FRIEND GROUPS): deduplicated squad labels in `extract.py` (`used_labels` + fallback to secondary lift/top channel) so all 4 squads get unique channel/trait names.
- (1 Dec) Shut scene: removed `, to shut people without a role` from the shutcoins line in `scenes-a.js`.
- (1 Dec) Iceberg story cards: tightened `R1.h` (`910px`), card `top` (`1095px`), and spacing in `scenes-a.js` so bottom quotes (e.g. "Rinron Ramsey broke the oven") clear the bottom player edge.
- (8 Dec) Rich List (`richest`): extract top 10 in `extract.py` (`named[:10]`) and render all 10 (`#1..#3` + 2-column `#4..#10` grid in `scenes-b.js` / `style.css`) above the bottom coin stacks.
- (8 Dec) Casino Totals copy (`scenes-b.js`): replaced `"X.Xp in every pound"` with `"X.X% of all UKPence staked"`.
- (8 Dec) Skyline month labels: removed floating grey `JAN..DEC` labels (`r._months`) from `skyline` in `scenes-a.js`.
- (8 Dec) Blender 3D pass + real UKPlace pixel-art floor (`blender_floor.py`, `blender_scenes.py`, `world.js`, `build.py --floor`, `render.mjs --blender`): Cycles Metal GPU hero plates for `title`, `messages`, `skyline`, `clock`, `casino-totals`, and `richest` (with official HMS Victory UKPence anchor relief coins from `data/ukpence.svg`) over a giant non-repeating `1024x1024` server pixel-art canvas (with extracted Red Arrows V-formations, Spitfire squadrons, trains, Tube lines, Corgi, Freddie Mercury, Angel of the North, Harriers, and regional flags) shared with Three.js scenes.
- (8 Dec) Message Tower (`messages`): base-hinged lean (`27 deg`) into Bullet rigid-body collapse onto the pixel-art floor (`blender_scenes.py`).
