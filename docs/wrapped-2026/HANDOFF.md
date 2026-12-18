# Wrapped 2026: handing over

Everything another agent needs to carry on, beyond the code. Read these in order:

1. The description of draft PR og2701/HMS-Victory#13: the year-end runbook, step by step, and the
   rules settled in review.
2. `docs/wrapped-2026.md`: the plan, the award catalogue, how the build works, the soundtrack and cue
   sheet, and the personal Wrapped.
3. `docs/wrapped-2026/year-end-notes.md`: changes the owner asked for that are held back for the final run.
4. This file.

## Where things are

| What | Where |
| --- | --- |
| Code | `scripts/wrapped/` on `og/wrapped` (never merge this branch into main) |
| Hand picks: Hall of Fame slides, Meanwhiles, iceberg stories, In your words, Shipwright crew | `docs/wrapped-2026/hof_picks.json` |
| The owner's held-back notes | `docs/wrapped-2026/year-end-notes.md` |
| Songs, synced lyrics and their analysis | Dev Mac only: `~/Desktop/UKPlace Wrapped 2026/music/` (copyrighted, so never in this public repo). The cue sheets are backed up in `docs/wrapped-2026.md`; lyrics and analysis can be re-made with `soundtrack.py analyze` |
| Sneak peeks already posted, older cuts | Dev Mac only: the same Desktop folder |
| Data pulled from the bot | Any folder outside the repo. Re-pull it, it's never committed |
| ssh key for the bot's VM | `~/Documents/Personal/owen-dev-key.pem` on the dev Mac; the owner has the host |

## State on 1 December 2026

- The last approved full cut covers 1 January to 9 October and runs 11:52. The final render happens
  on 1 January with the full year (runbook steps 2 to 10).
- Personal Wrapped (card for 10+ messages, 59-second video for 50+) works and has been shown to the
  owner for several members.
- The `/wrapped` bot command isn't built. It needs the owner's decision on delivery first (proposal in
  the PR).
- The open question for the owner: should being #1 in the server for something outrank an award in a
  person's personal title? Ask at year end.

## Working with the owner

- **Until the year-end run, notes are logged, not acted on.** When the owner sends a change for the
  final video, add it to `year-end-notes.md` (dated), commit and push, and say it's noted.
- They often fire off several adjustments and then say "go". Collect them until then.
- Keep replies short, with the answer first.
- No em-dashes in anything a member will read.
- Never play audio aloud: the browser pane plays on their speakers. Check sound by measuring it.
- Design is the agent's to own (see the PR's rules). For emotional beats, use people's real words,
  not counts: stat counters in the finale were rejected as boring.
- Before building new iceberg stops, show the owner which entries you'd pick. For any story, read the
  person's own messages around it, not just the reactions to it.

## Things the owner asks for often

**"Show me X's personal Wrapped as of now."** This takes about 5 minutes, and the pull is most of it.
`--until` defaults to today, so the data runs to yesterday.

```bash
D=<data folder outside the repo>
HMS_VM=ubuntu@<host> HMS_VM_KEY=~/Documents/Personal/owen-dev-key.pem scripts/wrapped/pull.sh $D
python3 scripts/wrapped/extract.py --data $D --out $D/wrapped.json --since 2026-01-01 \
    --hof-picks docs/wrapped-2026/hof_picks.json --personal $D/personal.json
python3 scripts/wrapped/build.py $D/personal.json $D/out/personal.html --personal
python3 -m http.server 5193 --bind 127.0.0.1 --directory $D/out &
export PLAYWRIGHT_CORE=<node_modules>/playwright-core/index.mjs
node scripts/wrapped/render.mjs http://localhost:5193/personal.html --timeline $D/ptimeline.json
python3 scripts/wrapped/soundtrack.py mix <music dir> $D/ptimeline.json - $D/personal-bed.m4a <music dir>/personal-cues.json
rm -rf $D/personal-out    # the renderer skips files that already exist
node scripts/wrapped/render.mjs http://localhost:5193/personal.html --personal $D/personal-out $D/personal-bed.m4a <id> <id>
```

Send the owner the `<id>.mp4` and `<id>.jpg`, with a line or two on what changed.

**"How's me and Kaizo looking?"** The owner is ogme (404634271861571584). Kaizo is 1283837687551361117.
They want to be Kaizo's best mate on his Wrapped. Best mate is the smaller of the two reply counts
between two people (the Discord reply button only, not mentions), so it rewards back-and-forth. Read it
from `personal.json`: `people["1283837687551361117"]["mate"]`. Since shuto was banned on 3 November,
the owner has been Kaizo's best mate (982 replies on 9 November), because only current members are
shown. If shuto comes back before the final pull, he's back in the running.

## Safety on the bot's VM

- Only `pull.sh` and small read-only queries touch the live box. Open SQLite read-only
  (`file:...?mode=ro`), wrap every command in `timeout 60 nice -n 15`, and only filter on indexed
  columns (`idx_messages_user_ts`, `idx_messages_ts`, `idx_messages_reply_to`,
  `idx_messages_channel_ts`, `idx_messages_local_day`). There's no index on `reply_to_user`.
  Anything heavier runs on a pulled copy. An unindexed query once had to be killed on the live bot.
- The chronicle snapshot is taken at 04:20 UK time each night, so a pull covers up to the night before.
- The agent can't deploy. Bot changes (only the `/wrapped` command, if it's built) go to main, and the
  owner runs `update_bot.sh`.

## Gotchas

- The pixel font only draws cleanly at multiples of 8px; at 20px some letters lose a stroke.
- CSS class names are shared across every scene: a generic `.mrow` from the months scene once clipped
  a reply bubble in the iceberg. Prefix new ones.
- The Mac's ffmpeg has no `drawtext`. Draw text with PIL and overlay it.
- The Shipwright award counts this repo's commits from the local history, so render on a full clone.
- The repo ignores `*.json`, so after editing `hof_picks.json` stage it with `git add -f`.
- Pushing member content (picks, notes) to this public branch can be blocked by Claude Code's safety
  check. If it is, give the owner the exact push command to run themselves.
- Commits: no Co-Authored-By lines. New branches start with `og/`. Commit finished work without asking.
