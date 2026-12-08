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
- (1 Dec) Squads (FRIEND GROUPS): 3 of the 4 squads fell through to "The #general lot" ("keep #general going"). Deduplicate squad names / pick a secondary distinguishing trait so multiple groups don't share the same label.
- (1 Dec) Shut scene: remove ", to shut people without a role" from the shutcoins line so it just says "<N> shutcoins bought from the shop".
- (1 Dec) Iceberg story cards: on "Rinron Ramsey broke the oven" (2-line title + 4-line story + 3-line quote), the bottom quote box is pushed right to the bottom edge (and sits behind video player controls). Tighten the iceberg dive window height (`R1.h`) / card top (`1200px`) or margins/font sizing, and check all iceberg stops in QA (not just the last one) so every story card keeps comfortable bottom padding.
- (7 Dec) Server Twins: in Personal Wrapped, add "Your Server Twin" (find the current member whose words and posting hours match yours most closely, and show a "separated at birth" card/slot for the pair). In the main server Wrapped video, also add a slide/section showing ~5 of the closest Server Twin pairs (current members).
- (8 Dec) Rich List (`richest`): extract top 10 in `extract.py` (`named[:10]`, currently `[:5]`) and display all 10 on `THE RICHEST` scene (currently `.slice(0, 3)` in `scenes-b.js`) in a clean compact layout that still leaves room for the coin stacks.
- (8 Dec) Casino Totals copy (`scenes-b.js`): replace `"X.Xp in every pound"` since the server currency is UKPence (no pounds) - change to `"X.X% of all UKPence staked"` (or `"X.X% of every bet"`).
- (8 Dec) Blender 3D pass + real UKPlace pixel art floor (Hadidas): keep current 2D UI intact, upgrade hero 3D scenes in Blender Cycles (with official HMS Victory UKPence anchor relief on coins from `data/ukpence.svg`), and replace the synthetic r/place background floor with real pixel art made by the server (tiled with Blender Cycles reflections/bevels; tightly packed, larger tile scale ~3.0 units/tile so the artworks fill most of the floor, especially on Clock Ring and Skyline).
- (8 Dec) Floor sprite formations & variety (1024x1024 non-repeating mega-canvas): build a giant non-repeating floor (~3.0 units/tile) placing the 5 main pixel-art canvases once at centre and decorating the wider dark board with extracted pixel-art sprites & custom formations so nothing repeats (Red Arrows 5-jet 'V' formations with red/white/blue trails, Spitfire 'V' squadrons, trains with steam, extended London Underground Tube lines, Queen's Corgi & Sackboy, Angel of the North, Freddie Mercury, Harriers, RAF Roundels, and regional/county flags).
- (8 Dec) Message Tower (`messages`): after the tower finishes stacking (~6.5s), knock it over in Blender rigid-body physics so the 1,500+ cubes topple, slam onto the real UKPlace pixel-art floor, and scatter across the canvas into the transition out.
- (8 Dec) Skyline month labels: remove the floating `JAN..DEC` 3D labels (`r._months` in `scenes-a.js`) since they sit in dim grey right across the bright skyline towers and do not read cleanly.

## Done
