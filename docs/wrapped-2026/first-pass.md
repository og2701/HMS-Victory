# Wrapped 2026: first-pass findings (10 Oct 2026)

Kept for reference; the extract has replaced these numbers. The plan is in docs/wrapped-2026.md. Numbers are 2026 up to
about 10 Oct, humans only unless said otherwise.

## Getting the data again

The copies used here were in a session scratchpad and will be gone. To re-pull:

- chronicle: stream last night's snapshot, `ssh ... 'nice -n 15 zstd -1 -T1 -c ~/HMS-Victory/chronicle.db.snapshot' | zstd -d -o chronicle.db`
  (2.2 GB, about a minute).
- database.db: `sqlite3` backup API to /tmp on the VM, scp down, delete the /tmp copy.
- names: GET /guilds/959493056242008184/members?limit=1000 paginated with the bot token
  (13,335 members on 10 Oct).

## Headline

- 1,215,032 messages from 9,552 people, 7.98M words, 46,708 attachments. (1.79M with bots.)
- 2025 had 989,253 (chronicle count). 2026 passed it on 1 Sep. (21 Aug was against last year's video's
  947,997, which came from a thinner source.)
- Busiest day 2026: 23 Sep (Big Brother, day 6; the show started 18 Sep), 10,065. 2025's was 27 Jan, 7,029.
- Tuesday is the busiest weekday; Sunday the quietest.
- First message of 2026: AVEN OUL, "UK Place", at 00:00:01. Count Lancula followed at 00:00:02
  with "Merry Christmas in Advance everyone".

## People

- Most replied-to: Count Johncula 29,729 (from 840 people), shuto 25,084, Lila 24,711,
  ChinOpatra 24,251.
- Duos: Vic's Bad Gyal and Lila 6,880 (3,092 / 3,788). shuto is in four of the top five pairs
  (with Tharan, Pumkrin, Count Johncula, Lila).
- One-way: luna the queen to ChinOpatra 490 replies, 145 back.
- Biggest fan: Count Johncula reacted to shuto 1,177 times. (JustLegendary reacted to Ballsdex
  2,032 times; exclude bots.)
- Most reactions received: Count Johncula 8,144, ChinOpatra 7,877, shuto 7,059.
- Most reacted message: ChinOpatra's Big Brother announcement, 97.
- Rookie of the year: Lila, first message 3 Jan, 69,637 since. Then Pumkrin 46,767, Vic's Bad
  Gyal 37,432, Kian 25,769.
- Night owl (2k+ messages): SWAN EATER, 19% of 9,104 between 1am and 5am.
- Bot's best friend: Vic's Bad Gyal, 1,191 replies to HMS Victory.
- Voice notes: Pumkrin sent 575 of the server's 1,028.
- Longest message: Big Dave, 3,266 characters, 31 May.
- Laugh index per 10k messages, 2025 to 2026: lol 150 to 114, lmao 101 to 71, skull 11 to 13.
- Most pinged needs bot-authored pings filtered (JustLegendary 4,554 from only 25 people).

## Casino (casino_results starts 2 Jun)

- 58,974 bets, 171 gamblers, 10.85M staked, house up 450,702.
- Mines 5.85M staked, more than every other game combined. Slots (-0.4%) and red dog (-0.4%)
  are the only games the house is losing on.
- Biggest win: Vic's Bad Gyal, 40,080 on Mines, 21 Jul.
- Not a Gambler Burger: two 30k slot wins on 29 Jul, then -37,596 on 30 Jul.
- 14 Jul around 22:30: tyler and Sennkas each lost 10k on Higher-Lower within five minutes.
- Net winners: tyler +18,600, Not a Gambler Burger +13,649.
- Net losers: shuto -101,219 over 8,135 bets (1.79M staked), Vic's Bad Gyal -64,829.

## UKPence

- Count Johncula and Rem-sume each sent the other exactly 21,787 on 3 Jun.
- Pay pair: Nice-smelling petite pig and Not a Gambler Burger, about 100k back and forth.
- Most generous: Nice-smelling petite pig, 74,995 to 20 people.
- Booster bonus paid 351,700; inactivity tax took 340,667.
- Money supply 613,146 (19 Jan) to 800,000 (9 Oct). Top 10 hold half, including the bot's
  201,414 reserve.
- Richest human: Count Johncula 10,031 in Jan; shaveris 31,118 now.
- Shop: 658 lucky dips, 601 shutcoins, 27 VIP cases (81,000).

## Games

- Kart: 46 races on 7 tracks so far.
- PvP rivalries are all Connect 4 against HMS Victory; filter the bot.
