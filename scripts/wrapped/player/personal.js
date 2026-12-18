// The personal Wrapped: one member's year in ~65 seconds, ending on their collector's card.
// The page carries everyone's data (personal.json); ?u=<id> picks whose, and ?card=1 shows
// only the 1080x1350 card for crisp PNG/JPEG export. Every scene has a fixed length so all
// personal videos share the same soundtrack bed.

const M = DATA.meta;
const YEAR = M.year;
const FULL = M.full_year;
const ME = DATA.me;
const CARD_ONLY = new URLSearchParams(location.search).has("card");
// for render.mjs --personal: whose Wrapped this page can make, and who gets a video
window.PERSONAL_IDS = Object.entries(DATA.personal.people).map(([id, p]) => [id, p.video]);

chapter("intro", "WRAPPED", "#ff2e4d");
chapter("p-msgs", "YOUR MESSAGES", "#38d9ff");
chapter("p-when", "YOUR TIMES", "#a86bff");
chapter("p-where", "YOUR CHANNELS", "#c6ff3d");
chapter("p-people", "YOUR PEOPLE", "#ff4f9e");
chapter("p-words", "YOUR WORDS", "#c6ff3d");
chapter("p-quirks", "YOUR QUIRKS", "#ff7a2e");
chapter("p-twin", "YOUR TWIN", "#38d9ff");
chapter("p-vibe", "YOUR VIBE", "#1fe08f");
chapter("p-you", "THIS WAS YOU", "#ffc23d");
chapter("p-hit", "YOUR BIGGEST HITS", "#38d9ff");
chapter("p-eras", "YOUR ERAS", "#a86bff");
chapter("p-trophies", "YOUR TROPHIES", "#ff7a2e");
chapter("p-life", "SERVER LIFE", "#1fe08f");
chapter("outro", "YOUR CARD", "#ff2e4d");

// ---------------------------------------------------------------- components & helpers
const block = (top, style, ...kids) => h("div.pad", { style: Object.assign({ top: top + "px" }, style || {}) }, ...kids);
const kicker = (text, at = 0.1) => an(h("div.kick", text), "left", at, 0.7);
const words = (text, cls, at, stagger = 0.06, fx = "up") => h("div." + cls, split(text, fx, at, stagger, 0.75, null, true));
const line = (text, at, cls = "body", fx = "up") => an(h("div." + cls, text), fx, at, 0.7);
const hourName = hr => `${hr % 12 || 12}${hr < 12 ? "AM" : "PM"}`;
const days = n => `${fmt(n)} ${n === 1 ? "day" : "days"}`;
const CHIPS = (ME.awards || []).filter(a => a.toUpperCase() !== ME.persona.title);
const topPct = Math.max(1, Math.ceil((ME.rank / Math.max(1, ME.of)) * 100));
const change = (now, prev, at) => {
  if (!prev) return an(h("span.chip.new", `NEW IN ${YEAR}`), "pop", at, 0.5);
  const p = pct(now, prev);
  return an(h("span.chip." + (p >= 0 ? "up" : "down"), `${p >= 0 ? "+" : ""}${p}% ON ${YEAR - 1}`), "pop", at, 0.5);
};
const stat = (label, value, at, extra = {}) => an(h("div.frame.px", h("div.in.px", { style: { padding: "24px 28px" } },
  h("div.big", { style: { fontSize: extra.size || "86px" } }, value), h("div.tiny", { style: { marginTop: "8px" } }, label))), "up", at, 0.6);
const personRow = (label, ref, text, at) => an(h("div.lrow.listpanel", { style: { padding: "14px 20px" } },
  avatar(ref.user, 82, at + 0.15, 0.6), h("div", { style: { minWidth: 0 } }, h("div.tiny", label),
    h("div.h3", { style: { fontSize: "38px", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, ref.name),
    h("div.small", { style: { fontSize: "26px" } }, text))), "left", at, 0.6);

function runFlips(root, t) {
  for (const c of root.querySelectorAll(".flipme")) {
    const p = prog(t, c._flip.at, c._flip.dur);
    c.parentElement.style.opacity = clamp(p * 6);
    c.style.transform = `translateY(${(1 - E.outExpo(p)) * 160}px) rotateY(${lerp(180, 0, E.outBack(p))}deg) rotateX(${(1 - E.outCubic(p)) * 18}deg)`;
    const sh = c.querySelector(".sheen");
    if (sh) {
      const raw = (t - c._flip.at - 0.55) / 2.6;
      const s = raw < 0 ? 0 : raw % 1;
      sh.style.transform = `translateX(${lerp(-95, 95, s)}%)`;
    }
  }
}

// ---------------------------------------------------------------- bespoke 3D pieces for personal Wrapped
if (!CARD_ONLY) {
  // Opening emblem: miniature 3D voxel Union Jack rising behind their avatar on the server pixel floor.
  piece("pIntro", g => {
    const NX = 34, NY = 17, S = 2.6;
    const m = voxels(NX * NY, S, { rough: 0.28, metal: 0.22 });
    g.add(m);
    const info = [];
    for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
      const k = j * NX + i;
      m.setColorAt(k, _c.set(unionJack((i + 0.5) / NX, (j + 0.5) / NY)));
      info.push({ i, j, tx: (i - NX / 2 + 0.5) * S, ty: (NY / 2 - j) * S + 34, tz: -18,
        sx: (hash(k * 1.9) - 0.5) * 180, sy: 12 + hash(k * 3.3) * 90, sz: -80 + hash(k * 5.7) * 140,
        delay: (i / NX) * 0.7 + hash(k * 2.1) * 0.25 });
    }
    m.instanceColor.needsUpdate = true;
    return t => {
      for (let k = 0; k < info.length; k++) {
        const v = info[k];
        const p = E.outExpo(prog(t, v.delay, 1.1));
        const wave = Math.sin(v.i * 0.25 - t * 2.4) * 2.2 * (v.i / NX + 0.25);
        setInst(m, k, lerp(v.sx, v.tx, p), lerp(v.sy, v.ty, p), lerp(v.sz, v.tz + wave, p), lerp(0.5, 1, p), (1 - p) * 2.2, (1 - p) * 1.4, 0);
      }
      m.instanceMatrix.needsUpdate = true;
    };
  });

  // 12-month skyline standing in the midground behind their message breakdown.
  piece("pMonths", g => {
    const months = ME.months || Array(12).fill(0);
    const max = Math.max(...months, 1), peakM = months.indexOf(max);
    const S = 3.8, LV = 15;
    const cubes = [];
    months.forEach((n, mIdx) => {
      const levels = 1 + Math.round((n / max) * LV);
      const x = (mIdx - 5.5) * 9.5;
      for (let L = 0; L < levels; L++) for (let q = 0; q < 2; q++) {
        cubes.push({ x, z: (q - 0.5) * S * 1.05, y: L * S + S / 2,
          col: mIdx === peakM ? (L >= levels - 2 ? "#fff4c2" : "#ffc23d") : (L >= levels - 2 ? "#a6f0ff" : "#2d7bff"),
          at: 0.25 + mIdx * 0.08 + L * 0.025 });
      }
    });
    const m = voxels(cubes.length, S, { rough: 0.26, metal: 0.25 });
    cubes.forEach((c, i) => m.setColorAt(i, _c.set(c.col)));
    m.instanceColor.needsUpdate = true;
    g.add(m);
    return t => {
      for (let i = 0; i < cubes.length; i++) {
        const c = cubes[i];
        const p = prog(t, c.at, 0.35);
        if (p <= 0) { hide(m, i); continue; }
        setInst(m, i, c.x, c.y * lerp(0.5, 1, E.outCubic(p)), c.z, E.outBack(p));
      }
      m.instanceMatrix.needsUpdate = true;
    };
  });

  // Personal 24-hour voxel clock ring for "YOUR TIMES"
  piece("pClock", g => {
    const hours = ME.hours || Array(24).fill(0);
    const max = Math.max(...hours, 1), peak = ME.peak ?? hours.indexOf(max);
    const R = 50, S = 4.0, LV = 20;
    const colour = hr => (hr <= 4 ? "#6a5cff" : hr <= 10 ? "#ffc23d" : hr <= 16 ? "#38d9ff" : "#ff4f9e");
    const cubes = [];
    hours.forEach((n, hr) => {
      const levels = 1 + Math.round((n / max) * LV);
      const a = (hr / 24) * Math.PI * 2;
      for (let L = 0; L < levels; L++) for (let q = 0; q < 4; q++) {
        const tx = (q % 2 - 0.5) * S * 1.05, rz = (Math.floor(q / 2) - 0.5) * S * 1.05;
        const rr = R + rz;
        cubes.push({ x: Math.sin(a) * rr + Math.cos(a) * tx, z: -Math.cos(a) * rr + Math.sin(a) * tx, y: L * S + S / 2, ry: -a,
          col: hr === peak ? (L >= levels - 2 ? "#ffffff" : "#ff2e4d") : colour(hr), at: 0.4 + hr * 0.065 + L * 0.014 });
      }
    });
    const m = voxels(cubes.length, S, { rough: 0.28, metal: 0.22 });
    cubes.forEach((c, i) => m.setColorAt(i, _c.set(c.col)));
    m.instanceColor.needsUpdate = true;
    g.add(m);
    const hub = new THREE.Mesh(new THREE.CylinderGeometry(13, 13, 2.6, 32),
      new THREE.MeshStandardMaterial({ color: 0x171d45, roughness: 0.35, metalness: 0.65 }));
    hub.position.y = 1.3;
    g.add(hub);
    const hand = new THREE.Mesh(new THREE.BoxGeometry(2.0, 2.0, R - 5), new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false }));
    const handPivot = new THREE.Group();
    hand.position.set(0, 3.6, -(R - 5) / 2);
    handPivot.add(hand);
    g.add(handPivot);
    return t => {
      for (let i = 0; i < cubes.length; i++) {
        const c = cubes[i];
        const p = prog(t, c.at, 0.26);
        if (p <= 0) { hide(m, i); continue; }
        setInst(m, i, c.x, c.y, c.z, E.outBack(p), 0, c.ry, 0);
      }
      m.instanceMatrix.needsUpdate = true;
      const target = Math.PI * 2 + (peak / 24) * Math.PI * 2;
      handPivot.rotation.y = -E.inOutCubic(prog(t, 0.45, 2.7)) * target;
    };
  });
}

// ---------------------------------------------------------------- highlights & circle maps
const HL = {
  laughs: ["LAUGHS ON YOUR MESSAGES", "LAUGHS GOT"], hearts: ["HEARTS ON YOUR MESSAGES", "HEARTS GOT"],
  reacts: ["REACTIONS ON YOUR MESSAGES", "REACTIONS"], given: ["REACTIONS YOU GAVE OUT", "REACTS GIVEN"],
  swears: [ME.top_swear ? `SWEARS, MOSTLY ${ME.top_swear.w.toUpperCase()}` : "SWEARS", "SWEARS"],
  poo: ["TIMES YOU BROUGHT UP POO", "POOS"], gifs: ["GIFS SENT", "GIFS"], stickers: ["STICKERS SENT", "STICKERS"],
  voice: ["VOICE NOTES", "VOICE NOTES"], files: ["PICTURES AND FILES", "PICTURES"], questions: ["QUESTIONS ASKED", "QUESTIONS"],
  caps: ["MESSAGES IN ALL CAPS", "ALL CAPS"], hof: ["IN THE HALL OF FAME", "HALL OF FAME"], badges: ["BADGES EARNED", "BADGES"],
  casino: ["CASINO GAMES PLAYED", "CASINO GAMES"],
};
const HIGH = (ME.highlights || []).filter(x => HL[x.k]);

function bubble(m, at, size = 84) {
  const reacts = (m.reactions || []).map((x, k) => an(h("div.react.px", emojiEl(x.e, x.id, 34), String(x.n)), "pop", at + 0.5 + k * 0.08, 0.5));
  return h("div.msg.px", avatar(ME.user, size, at, 0.7),
    h("div", { style: { flex: 1, minWidth: 0 } }, h("div.who", h("span.name", ME.name), h("span.when", dmyLong(m.day))),
      h("div.text", { html: richText(m.text) }), reacts.length ? h("div.reacts", reacts) : null));
}

const CIRCLE = {
  fan: ["YOUR BIGGEST FAN", n => `${fmt(n)} reactions on your messages`],
  react: ["YOU REACT TO THEM MOST", n => `${fmt(n)} reactions from you`],
  pinged_by: ["PINGS YOU THE MOST", n => `${fmt(n)} @mentions of you`],
  pings: ["YOU PING THEM MOST", n => `${fmt(n)} @mentions from you`],
  night: ["YOUR LATE-NIGHT CREW", n => `${fmt(n)} replies between 1am and 5am`],
  rival: ["YOUR SPARRING PARTNER", n => `${fmt(n)} "shut up"s and "idiot"s traded`],
  hearts: ["SENDS YOU THE MOST HEARTS", n => `${fmt(n)} hearts on your messages`],
  laughs: ["FINDS YOU FUNNIEST", n => `${fmt(n)} laughs at your messages`],
  shut: ["SHUTS YOU UP THE MOST", n => `${fmt(n)} :shut:s on your messages`],
  you_reply: ["YOU REPLY TO THEM MOST", n => `${fmt(n)} replies from you`],
  reply_you: ["REPLIES TO YOU MOST", n => `${fmt(n)} replies to you`],
};

// ---------------------------------------------------------------- Shareable Collector Card (1080x1350)
function card(at = 0) {
  const tile = (label, ...kids) => h("div.ptile.px", h("div.tiny", label), ...kids);
  const md = ME.medals || {};
  const medalTotal = ["gold", "silver", "bronze", "secret"].reduce((a, k) => a + (md[k] || 0), 0);
  const mate = ME.mate || ME.you_reply;
  const twin = ME.twin;
  const hrs = ME.hours || Array(24).fill(0);
  const hMax = Math.max(...hrs, 1);
  const barCol = hr => (hr === ME.peak ? "#ff2e4d" : hr <= 4 ? "#6a5cff" : hr <= 10 ? "#ffc23d" : hr <= 16 ? "#38d9ff" : "#ff4f9e");

  const who = (ref, sub) => (ref ? h("div.lrow", { style: { gap: "12px", marginTop: "12px" } },
    avatar(ref.user, 60, at, 0.6),
    h("div", { style: { minWidth: 0, flex: 1 } },
      h("div.pname", ref.name),
      sub ? h("div.ptiny", sub) : null)) : h("div.pval", "-"));

  const highTile = x => tile(HL[x.k][1], h("div.pval", short(x.n)));
  const extraTiles = [
    ...HIGH.slice(0, 3).map(highTile),
    tile("WORDS", h("div.pval", short(ME.words))),
    tile("DAYS SHOWED UP", h("div.pval", fmt(ME.days))),
    tile("BEST STREAK", h("div.pval", days(ME.streak).toUpperCase())),
  ].slice(0, 3);

  const floorBg = typeof FLOOR_ART === "string" && FLOOR_ART
    ? h("div.pcard-art", { style: { backgroundImage: `url(${FLOOR_ART})` } })
    : null;

  const chPct = ME.channels[0] ? `${Math.round((ME.channels[0].n / Math.max(1, ME.msgs)) * 100)}% of chat` : null;
  const yoY = ME.prev ? pct(ME.msgs, ME.prev) : null;
  const sigWords = (ME.top_words || []).slice(0, 5);

  return h("div.pcard",
    floorBg,
    h("div.pcard-vignette"),
    h("div.pcard-foil"),
    h("div.sheen"),
    h("div.pcard-inner",
      // Top brand header
      h("div.row", { style: { justifyContent: "space-between", alignItems: "center" } },
        h("div.brandmark", ujIcon(40), `UKPLACE WRAPPED ${String(YEAR).slice(2)}`),
        h("div.pdate", FULL ? String(YEAR) : `1 JAN - ${dmy(M.until)}`)),

      // Identity Hero Row + Rank Shield
      h("div.pcard-hero",
        avatar(ME.user, 168, at, 0.8, "ring"),
        h("div", { style: { flex: 1, minWidth: 0 } },
          h("div.pname-hero.pname", ME.name),
          h("div.ppersona",
            icon(ME.persona.icon || "celeb", 30),
            h("span", ME.persona.title)),
          h("div.psub", ME.persona.line)),
        h("div.prankbox.px",
          h("div.prank-num", `#${fmt(ME.rank)}`),
          h("div.tiny", { style: { color: "var(--white)", marginTop: "4px" } }, `TOP ${topPct}%`),
          yoY != null ? h("div.prank-yoy", { style: { color: yoY >= 0 ? "#2bf0a6" : "#ff6b80" } }, `${yoY >= 0 ? "+" : ""}${yoY}% YOY`) : null)),

      // Main Message Counter + 24h Sparkline Panel
      h("div.pcard-main.px",
        h("div", { style: { flex: 1, minWidth: 0 } },
          h("div.tiny", "MESSAGES THIS YEAR"),
          h("div.mega.pcard-mega", fmt(ME.msgs)),
          h("div.psub", { style: { marginTop: "8px", color: "#cfd5f0" } },
            `${fmt(ME.words)} words · ${days(ME.days)} · ${ME.streak}d streak`)),
        h("div.pspark",
          h("div.pspark-bars", hrs.map((n, hr) =>
            h("div.pspark-col", { style: { height: Math.max(8, Math.round((n / hMax) * 96)) + "px", background: barCol(hr) } }))),
          h("div.row", { style: { justifyContent: "space-between", marginTop: "10px" } },
            h("div.tiny", `PEAK ${hourName(ME.peak)}`),
            h("div.tiny", { style: { color: "var(--gold)" } }, ME.busiest ? `MAX ${dmy(ME.busiest.day)}` : "")))),

      // Row 1: People & Twin
      h("div.pgrid", { style: { marginTop: "16px" } },
        tile("BEST MATE", who(mate, mate ? `${fmt(mate.n)} replies` : null)),
        tile(twin ? "SERVER TWIN" : "YOU REPLY MOST", twin ? who(twin, `${twin.score}% · ${twin.mutual_twin ? "mutual twin" : `${twin.signals || 20}-signal match`}`) : who(ME.you_reply, ME.you_reply ? `${fmt(ME.you_reply.n)} replies` : null)),
        tile("BIGGEST FAN", who(ME.fan, ME.fan ? `${fmt(ME.fan.n)} reacts` : null))),

      // Row 2: Channel, Emoji, Medals / Top Highlight
      h("div.pgrid", { style: { marginTop: "14px" } },
        tile("TOP CHANNEL", h("div.pval", { style: { fontSize: "38px" } }, ME.channels[0] ? "#" + ME.channels[0].name : "-"),
          chPct ? h("div.ptiny", chPct) : null),
        tile("TOP EMOJI", h("div.row", { style: { gap: "12px", marginTop: "10px" } },
          ME.emoji ? emojiEl(ME.emoji.e, ME.emoji.id, 56) : null,
          h("div.pval", ME.emoji ? `×${short(ME.emoji.n)}` : "-"))),
        medalTotal > 0
          ? tile("BADGE MEDALS", h("div.pmedals", ...["Gold", "Silver", "Bronze", "Secret"].map(t => h("div.row", { style: { gap: "6px" } },
              medalIcon(t, 28), h("div.small.white", { style: { fontWeight: 800 } }, String(md[t.toLowerCase()] || 0))))))
          : tile("BIGGEST DAY", h("div.pval", ME.busiest ? dmy(ME.busiest.day) : "-"),
              ME.busiest ? h("div.ptiny", `${fmt(ME.busiest.n)} messages`) : null)),

      // Row 3: Personal Highlight Metrics
      h("div.pgrid", { style: { marginTop: "14px" } }, ...extraTiles),

      // Row 4: Signature Words Bar
      sigWords.length ? h("div.pwords.px",
        h("div.row", { style: { justifyContent: "space-between", alignItems: "center" } },
          h("div.tiny", "SIGNATURE WORDS"),
          ME.top_dow ? h("div.tiny", { style: { color: "var(--gold)" } }, `PEAK DAY · ${ME.top_dow.toUpperCase()}S`) : null),
        h("div.pwords-row", sigWords.map(w => {
          const txt = typeof w === "string" ? w : w.w;
          const lift = typeof w === "object" && w.lift ? `${w.lift}×` : null;
          return h("div.pword", h("span.pword-w", txt.toUpperCase()), lift ? h("span.pword-n", lift) : null);
        }))) : null,

      // Footer Award Chips
      h("div.pfoot",
        CHIPS.length
          ? CHIPS.slice(0, 3).map(a => h("span.chip", a.toUpperCase()))
          : h("div.small", { style: { color: "#cfd5f0" } },
              ME.hof && !/hall of fame/i.test(ME.persona.title + ME.persona.line)
                ? `${ME.hof} messages in the Hall of Fame`
                : `HMS Victory · UKPlace Discord ${YEAR}`))));
}

// ---------------------------------------------------------------- Scenes
if (CARD_ONLY) {
  document.getElementById("hud").style.display = "none";
  scene({ id: "p-cardonly", ch: "outro", dur: 1, fixed: true, board: false,
    build(r) { r.append(h("div.abs", { style: { left: 0, top: 0 } }, card(-5))); } });
} else {
  scene({
    id: "p-intro", ch: "intro", dur: 4.5, fixed: true, gl: "pIntro", boardGlow: 1.5, bloom: 0.9, pin: "radial",
    cam: t => lookCam([Math.sin(t * 0.4) * 14, 46 - t * 2.5, 200 - t * 6], [0, 32, 0], 42),
    build(r) {
      r.append(h("div.scrim-mid"),
        h("div.abs.center", { style: { left: "56px", right: "56px", top: "280px" } },
          an(h("div.kick", { style: { justifyContent: "center" } }, `UKPLACE WRAPPED ${YEAR}`), "type", 0.2, 0.6),
          h("div", { style: { marginTop: "64px" } }, avatar(ME.user, 400, 0.4, 1.3, "ring")),
          an(h("div.title.pname", { style: { marginTop: "56px", fontSize: "96px", textShadow: "0 4px 24px rgba(4,5,10,.9)" } }, ME.name), "up", 1.3, 0.7),
          line(FULL ? "This was your year." : "Your year so far.", 1.9, "h3")));
    },
  });

  scene({
    id: "p-msgs", ch: "p-msgs", dur: 6.0, fixed: true, gl: "pMonths", boardGlow: 1.1,
    cam: t => lookCam([-18 + t * 5, 68, 175], [0, 14, 0], 44),
    build(r) {
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker("YOUR MESSAGES"),
          h("div.mega.acc.glow", { style: { fontSize: "215px", marginTop: "20px" } }, roll(ME.msgs, 0.3, 1.8)),
          h("div.row", { style: { gap: "18px", marginTop: "14px", flexWrap: "wrap" } },
            line(`#${fmt(ME.rank)} of ${fmt(ME.of)} · top ${topPct}%`, 1.0, "h3"), change(ME.msgs, ME.prev, 1.5))),
        h("div.abs", { style: { left: "56px", right: "56px", top: "960px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "22px" } },
          stat("WORDS", roll(ME.words, 1.9, 1.3), 1.7),
          stat("DAYS YOU SHOWED UP", roll(ME.days, 2.0, 1.2), 1.85),
          stat("DAYS IN A ROW, YOUR LONGEST STREAK", roll(ME.streak, 2.1, 1.2), 2.0),
          stat("MESSAGES A DAY", String(Math.round(ME.msgs / Math.max(ME.days, 1))), 2.15)));
    },
  });

  scene({
    id: "p-when", ch: "p-when", dur: 6.0, fixed: true, gl: "pClock", boardGlow: 1.1, bloom: 0.95,
    cam: t => orbit(0, 0, 0, 238 + t * 2.5, 0.18 + t * 0.08, 178 - t * 2.5, 16),
    build(r) {
      const d = ME.busiest ? new Date(ME.busiest.day + "T12:00:00Z") : null;
      r._labs = [0, 12].map(hr => {
        const el = h("div.label3d.tiny", { style: { color: "rgba(255,255,255,.8)", textShadow: "0 2px 10px #000" } }, hourName(hr));
        r.append(el);
        return { hr, el };
      });
      r.append(h("div.scrim-top", { style: { height: "540px" } }),
        block(210, {}, kicker("YOUR BIGGEST DAY"),
          d ? h("div.title", { style: { marginTop: "12px" } }, `${d.getUTCDate()} ${MONTHS_LONG[d.getUTCMonth()].toUpperCase()}`) : null,
          d ? line(`${fmt(ME.busiest.n)} messages in one day`, 0.7, "h3") : null),
        block(1540, {}, an(h("div.frame.px", h("div.in.px", { style: { padding: "24px 32px", display: "flex", alignItems: "center", justifyContent: "space-between" } },
          h("div", h("div.tiny", "YOUR PEAK HOUR"),
            h("div.h2", { style: { marginTop: "6px" } }, ME.top_dow ? `Busiest on ${ME.top_dow}s` : "Busiest hour of your day")),
          h("div.big.acc", hourName(ME.peak)))), "up", 2.2, 0.7)));
    },
    update(t, r) {
      for (const l of r._labs) {
        const a = (l.hr / 24) * Math.PI * 2;
        const [sx, sy] = toScreen(Math.sin(a) * 58, 6, -Math.cos(a) * 58);
        l.el.style.left = sx + "px"; l.el.style.top = sy + "px";
        l.el.style.opacity = sy > 520 && sy < 1500 ? clamp(prog(t, 0.8, 0.6)) : 0;
      }
    },
  });

  scene({
    id: "p-where", ch: "p-where", dur: 4.8, fixed: true, boardGlow: 1.0,
    build(r) {
      const max = ME.channels[0] ? ME.channels[0].n : 1;
      const lm = ME.longest;
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker("WHERE YOU TALKED"),
          an(h("div.title", { style: { marginTop: "16px" } }, ME.channels[0] ? "#" + ME.channels[0].name : "EVERYWHERE"), "up", 0.3, 0.7),
          ME.channels[0] ? line(`${Math.round((ME.channels[0].n / Math.max(1, ME.msgs)) * 100)}% of your messages`, 0.7, "h3") : null),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "610px", gap: "18px" } }, ME.channels.map((c, k) =>
          an(h("div.lrow.listpanel", { style: { padding: "22px 26px", gap: "20px" } },
            h("div.rank", String(k + 1)), h("div", { style: { flex: 1, minWidth: 0 } },
              h("div.h3", { style: { whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, "#" + c.name),
              h("div", { style: { height: "26px", marginTop: "10px" } }, an(h("div.pxbar", { style: { width: (c.n / max) * 100 + "%" } }), "growx", 1.2 + k * 0.15, 0.9))),
            h("div.h3.acc", { style: { width: "170px", flex: "none", textAlign: "right" } }, fmt(c.n))), "left", 1.0 + k * 0.15, 0.6))),
        lm ? block(1230, {}, kicker("YOUR LONGEST MESSAGE", 1.5),
          an(h("div.frame.px", { style: { marginTop: "20px" } }, h("div.in.px", { style: { padding: "26px 32px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "20px" } },
            h("div",
              h("div.big.acc", { style: { fontSize: "92px" } }, fmt(lm.chars)),
              h("div.tiny", { style: { marginTop: "8px" } }, "CHARACTERS IN ONE MESSAGE")),
            h("div", { style: { textAlign: "right" } },
              h("div.h3", dmyLong(lm.day)),
              h("div.small", { style: { marginTop: "6px" } }, "Longest wall of text")))), "up", 1.7, 0.7)) : null);
    },
  });

  scene({
    id: "p-people", ch: "p-people", dur: 6.0, fixed: true, boardGlow: 1.0,
    build(r) {
      const mate = ME.mate;
      const circle = (ME.circle || []).slice(0, mate ? 4 : 5);
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker("YOUR PEOPLE")),
        mate ? block(300, {}, an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "26px 32px", overflow: "hidden" } },
          h("div.sheen"),
          h("div.kick.plain", "YOUR BEST MATE"),
          h("div.lrow", { style: { marginTop: "18px", gap: "24px" } }, avatar(ME.user, 124, 0.6, 0.7, "ring"), avatar(mate.user, 124, 0.75, 0.7, "ring"),
            h("div", { style: { minWidth: 0, flex: 1 } }, h("div.h2.pname", { style: { fontSize: "48px" } }, mate.name),
              h("div.small", `${fmt(mate.n)} replies each way`))))), "pop", 0.4, 0.7)) : null,
        h("div.abs.col", { style: { left: "56px", right: "56px", top: mate ? "640px" : "310px", gap: "14px" } },
          circle.map((c, k) => personRow(CIRCLE[c.k][0], c, CIRCLE[c.k][1](c.n), 1.3 + k * 0.25))));
    },
    update(t, r) {
      const sh = r.querySelector(".sheen");
      if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 1.1) / 2.2))}%)`;
    },
  });

  const topWords = ME.top_words || [];
  if (topWords.length) {
    scene({
      id: "p-words", ch: "p-words", dur: 5.6, fixed: true, boardGlow: 1.0, pin: "diag",
      build(r) {
        const hero = typeof topWords[0] === "string" ? { w: topWords[0], n: 0, lift: 0 } : topWords[0];
        const rest = topWords.slice(1, 7).map(x => typeof x === "string" ? { w: x, n: 0, lift: 0 } : x);
        const st = ME.style;
        r.append(h("div.scrim-mid"),
          block(210, {}, kicker("YOUR VOCABULARY", 0.1), words("WORDS ONLY YOU SAY", "title", 0.2)),
          block(470, {}, an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "26px 32px", overflow: "hidden", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "20px" } },
            h("div.sheen"),
            h("div", { style: { minWidth: 0 } },
              h("div.tiny", "YOUR #1 CATCHPHRASE"),
              h("div.title.acc", { style: { fontSize: "84px", marginTop: "8px", lineHeight: ".95" } }, hero.w.toUpperCase())),
            hero.lift ? h("div", { style: { textAlign: "right", flex: "none" } },
              h("span.chip.new", { style: { fontSize: "24px" } }, `${hero.lift}× SERVER AVG`),
              h("div.small", { style: { marginTop: "10px" } }, `${fmt(hero.n)} times`)) : null)), "pop", 0.4, 0.7)),
          rest.length ? h("div.abs", { style: { left: "56px", right: "56px", top: "745px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "16px" } },
            rest.map((w, k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "18px 24px" } },
              h("div.row", { style: { justifyContent: "space-between", alignItems: "baseline", gap: "12px" } },
                h("div.h2", { style: { fontSize: "42px", color: "var(--white)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, w.w.toUpperCase()),
                w.lift ? h("div.tiny", { style: { color: "var(--acc)", flex: "none" } }, `${w.lift}×`) : null),
              w.n ? h("div.small", { style: { marginTop: "6px", fontSize: "24px" } }, `${fmt(w.n)} messages`) : null)), "up", 0.85 + k * 0.1, 0.55))) : null,
          st ? block(1265, {}, kicker("YOUR CHAT DNA", 1.5),
            h("div", { style: { display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: "14px", marginTop: "16px" } },
              stat("WORDS / MSG", String(st.wpm), 1.65, { size: "62px" }),
              stat("DIRECT REPLIES", `${st.reply_pct}%`, 1.75, { size: "62px" }),
              stat("QUESTIONS", `${st.q_pct}%`, 1.85, { size: "62px" }))) : null);
      },
      update(t, r) {
        const sh = r.querySelector(".sheen");
        if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 0.9) / 2.2))}%)`;
      },
    });
  }

  const quirks = ME.quirks;
  if (quirks) {
    scene({
      id: "p-quirks", ch: "p-quirks", dur: 5.8, fixed: true, boardGlow: 1.0, pin: "diag",
      build(r) {
        const q = quirks;
        const fmtSpd = s => (s == null ? "-" : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`);
        const tiles = [
          [
            "MEDIAN REPLY SPEED",
            fmtSpd(q.reply_sec),
            q.reply_faster_pct >= 50 ? `Faster than ${q.reply_faster_pct}% of us` : `Across ${fmt(q.reply_n || 0)} replies`,
          ],
          ["TYPO FIXER", fmt(q.edits || 0), `${q.edit_pct || 0}% of messages edited`],
          ["THE EVIDENCE", fmt(q.deleted || 0), q.deleted ? "deleted messages" : "zero regrets"],
          q.tone
            ? [q.tone.label, fmt(q.tone.n), q.tone.sub]
            : ["TURN BURSTINESS", `${q.burst || 1}×`, "average messages per turn"],
        ];
        const rg = q.react_given, rr = q.react_got;
        r.append(h("div.scrim-mid"),
          block(205, {}, kicker("HOW YOU ACTUALLY TEXT", 0.1), words("YOUR TEXTING QUIRKS", "title", 0.2)),
          q.mono ? block(460, {}, an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "24px 30px", overflow: "hidden" } },
            h("div.sheen"),
            h("div.tiny", "LONGEST UNINTERRUPTED MONOLOGUE"),
            h("div.h2", { style: { fontSize: "52px", marginTop: "8px", color: "var(--white)" } },
              `${fmt(q.mono.n)} MESSAGES IN A ROW`),
            h("div.small", { style: { marginTop: "8px" } },
              `#${q.mono.ch} · ${dmyLong(q.mono.day)} · avg ${q.burst} msgs/turn`))), "pop", 0.4, 0.7)) : null,
          h("div.abs", { style: { left: "56px", right: "56px", top: q.mono ? "735px" : "475px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "18px" } },
            tiles.map(([lab, val, sub], k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 24px" } },
              h("div.tiny", lab),
              h("div.big.acc", { style: { fontSize: "64px", marginTop: "8px" } }, val),
              h("div.small", { style: { marginTop: "8px", fontSize: "24px" } }, sub))), "up", 0.85 + k * 0.12, 0.6))),
          (rg || rr) ? block(q.mono ? 1235 : 995, {}, an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 28px" } },
            h("div.row", { style: { justifyContent: "space-between", alignItems: "center", gap: "16px", flexWrap: "wrap" } },
              rg ? h("div.row", { style: { gap: "12px" } },
                h("div.tiny", "YOU DROP"), emojiEl(rg.e, rg.id, 46),
                h("div.h3", { style: { fontSize: "30px" } }, `×${fmt(rg.n)}`)) : null,
              rr ? h("div.row", { style: { gap: "12px" } },
                h("div.tiny", "YOU GET"), emojiEl(rr.e, rr.id, 46),
                h("div.h3", { style: { fontSize: "30px" } }, `×${fmt(rr.n)}`)) : null),
            q.laugh_every ? h("div.small", { style: { marginTop: "12px", color: "var(--gold)" } },
              `Earns a laugh react once every ${fmt(q.laugh_every)} messages`) : null)), "up", 1.65, 0.6)) : null);
      },
      update(t, r) {
        const sh = r.querySelector(".sheen");
        if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 0.9) / 2.2))}%)`;
      },
    });
  }

  scene({
    id: "p-twin", ch: "p-twin", dur: 7.6, fixed: true, boardGlow: 1.2, bloom: 0.95, pin: "diag",
    build(r) {
      const tw = ME.twin;
      const CAT_COL = { time: "#38d9ff", write: "#c6ff3d", expr: "#ff4f9e", social: "#ffc23d" };
      const bd = (tw && tw.breakdown) || [];
      const traits = (tw && tw.style_traits) || [];
      r.append(h("div.scrim-mid"),
        block(190, {}, kicker("SEPARATED AT BIRTH", 0.1), words(tw ? "YOUR SERVER TWIN" : "ONE OF A KIND", "title", 0.2)),
        tw ? block(340, {}, an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "18px 24px", overflow: "hidden" } },
          h("div.sheen"),
          h("div.row", { style: { gap: "20px", alignItems: "center" } },
            h("div.row", { style: { gap: "12px", alignItems: "center", flex: "none" } },
              avatar(ME.user, 114, 0.5, 0.8, "ring"),
              an(h("div.frame.px", { style: { padding: "3px" } },
                h("div.in.px", { style: { padding: "8px 12px", textAlign: "center" } },
                  h("div.big.acc", { style: { fontSize: "40px" } }, `${tw.score}%`),
                  h("div.tiny", { style: { fontSize: "12px" } }, "MATCH"))), "pop", 0.9, 0.6),
              avatar(tw.user, 114, 0.65, 0.8, "ring")),
            h("div", { style: { flex: 1, minWidth: 0 } },
              h("div.title.pname", { style: { fontSize: "42px", lineHeight: "1.05" } }, tw.name),
              h("div.h3", { style: { marginTop: "6px", color: tw.mutual_twin ? "var(--acc)" : "var(--mute)", fontSize: "23px" } },
                tw.mutual_twin ? `Mutual 1-to-1 twin · ${tw.signals || 20} signals` : `Matched across ${tw.signals || 20} signals`))))), "pop", 0.4, 0.7))
          : block(560, {}, an(h("div.frame.px", h("div.in.px", { style: { padding: "44px 36px", textAlign: "center" } },
              avatar(ME.user, 200, 0.5, 0.8, "ring"),
              h("div.h2", { style: { marginTop: "28px" } }, "Nobody quite talks like you"),
              h("div.small", { style: { marginTop: "12px" } }, "A completely original voice in the server this year"))), "pop", 0.4, 0.7)),
        tw ? h("div.abs.col", { style: { left: "56px", right: "56px", top: "518px", gap: "18px" } },
          bd.length ? an(h("div.frame.px", h("div.in.px", { style: { padding: "16px 22px" } },
            h("div.row", { style: { justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" } },
              h("div.tiny", { style: { fontSize: "15px" } }, `${bd.length}-SIGNAL BEHAVIOURAL BREAKDOWN`),
              h("div.row", { style: { gap: "12px" } },
                [["TIMING", CAT_COL.time], ["WRITING", CAT_COL.write], ["EXPRESSION", CAT_COL.expr], ["SOCIAL", CAT_COL.social]].map(([t, c]) =>
                  h("div.row", { style: { gap: "5px", alignItems: "center" } },
                    h("span", { style: { width: "10px", height: "10px", background: c, display: "inline-block" } }),
                    h("span.tiny", { style: { fontSize: "12px", color: "#cfd5f0" } }, t))))),
            h("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "10px 24px", marginTop: "12px" } },
              bd.map((s, i) => {
                const col = CAT_COL[s.cat] || "var(--acc)";
                const pctVal = s.pct == null ? 0 : s.pct;
                return h("div",
                  h("div.row", { style: { justifyContent: "space-between", alignItems: "baseline", gap: "8px" } },
                    h("div.tiny", { style: { fontSize: "13px", color: "var(--white)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, s.label),
                    h("div.h3", { style: { fontSize: "19px", color: s.pct == null ? "var(--mute)" : col, flex: "none" } },
                      s.pct == null ? "—" : `${s.pct}%`)),
                  h("div", { style: { height: "10px", marginTop: "4px", background: "rgba(255,255,255,.06)" } },
                    s.pct == null ? null : an(h("div.pxbar.c-" + (s.cat || "time"), { style: { width: Math.max(6, pctVal) + "%" } }), "growx", 0.65 + i * 0.035, 0.7)));
              })))), "up", 0.7, 0.65) : null,
          traits.length ? an(h("div.frame.px", h("div.in.px", { style: { padding: "16px 22px" } },
            h("div.tiny", "CLOSEST SHARED HABITS"),
            h("div", { style: { display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: "10px", marginTop: "10px" } },
              traits.map(tr => h("div", { style: { padding: "10px 12px", background: "rgba(255,255,255,.05)", boxShadow: "inset 0 0 0 1px rgba(255,255,255,.1)" } },
                h("div.tiny", { style: { fontSize: "13px", color: "var(--gold)" } }, tr.label),
                h("div", { style: { marginTop: "6px", fontSize: "21px", fontWeight: 800, color: "var(--white)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } },
                  `YOU ${tr.you}`,
                  h("span", { style: { color: "var(--acc)", fontWeight: 700, fontSize: "18px", marginLeft: "8px" } }, `TWIN ${tr.them}`))))))), "up", 1.25, 0.6) : null,
          an(h("div.frame.px", h("div.in.px", { style: { padding: "16px 22px" } },
            (tw.words || []).length ? h("div", { style: { marginBottom: "10px" } },
              h("div.tiny", "WORDS YOU BOTH SAY"),
              h("div.row", { style: { gap: "10px", marginTop: "8px", flexWrap: "wrap" } },
                tw.words.map(w => h("span.chip", { style: { fontSize: "21px", padding: "7px 13px" } }, w.toUpperCase())))) : null,
            h("div.row", { style: { justifyContent: "space-between", alignItems: "center", gap: "14px", flexWrap: "wrap" } },
              h("div.h3", { style: { fontSize: "25px" } }, "Peak at ", h("span.acc", hourName(tw.hour)),
                tw.channel ? ` in #${tw.channel}` : "",
                tw.mutual ? ` · Shared mate: ${tw.mutual}` : ""),
              tw.emoji ? h("div.row", { style: { gap: "8px" } }, h("div.tiny", "SHARED"), emojiEl(tw.emoji.e, tw.emoji.id, 34)) : null))), "up", 1.55, 0.6)) : null);
    },
    update(t, r) {
      const sh = r.querySelector(".sheen");
      if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 1.1) / 2.2))}%)`;
    },
  });

  scene({
    id: "p-vibe", ch: "p-vibe", dur: 6.0, fixed: true, boardGlow: 1.0,
    build(r) {
      const e = ME.emoji;
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker("YOUR VIBE"),
          e ? h("div.lrow", { style: { marginTop: "28px", gap: "34px" } }, an(h("div", emojiEl(e.e, e.id, 210)), "pop", 0.4, 0.7),
            h("div", h("div.big.acc", { style: { fontSize: "130px" } }, roll(e.n, 0.6, 1.2)), line("times, your favourite emoji", 0.9, "h3"))) : null),
        h("div.abs", { style: { left: "56px", right: "56px", top: e ? "700px" : "380px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "22px" } },
          HIGH.slice(0, 4).map((x, k) => stat(HL[x.k][0], roll(x.n, 1.5 + k * 0.1, 1.2), 1.3 + k * 0.15))));
    },
  });

  scene({
    id: "p-you", ch: "p-you", dur: 5.4, fixed: true, boardGlow: 1.6, bloom: 1.05, pin: "radial",
    build(r) {
      const front = h("div.face",
        h("div.cardf.px", h("div.in.px", { style: { display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "36px 38px", textAlign: "center" } },
          h("div.sheen"),
          h("div.row", { style: { gap: "14px", marginBottom: "22px" } },
            icon(ME.persona.icon || "celeb", 64),
            h("div.kick.plain", { style: { color: "var(--gold)" } }, FULL ? "THIS YEAR YOU WERE" : "YOUR TITLE")),
          avatar(ME.user, 240, 0.65, 0.9, "ring"),
          h("div.title.pname", { style: { fontSize: "78px", marginTop: "28px", lineHeight: ".95" } }, ME.persona.title),
          h("div.h3", { style: { marginTop: "18px", color: "#e6e8f5", fontSize: "34px" } }, ME.persona.line),
          ME.persona.beat && !/% of us/i.test(ME.persona.line)
            ? h("span.chip.new", { style: { marginTop: "22px", fontSize: "24px" } }, `MORE THAN ${ME.persona.beat}% OF US`)
            : null)));
      const back = h("div.face.back", h("div.cardf.px", h("div.in.px", h("div.cardback", ujIcon(180)))));
      const card3d = h("div.card3d.flipme", front, back);
      card3d._flip = { at: 0.35, dur: 1.0 };
      const slot = h("div.cardslot.abs", { style: { left: "190px", top: "390px", width: "700px", height: "940px" } }, card3d);

      r.append(h("div.scrim-mid"),
        block(210, { textAlign: "center" },
          an(h("div.kick", { style: { justifyContent: "center" } }, FULL ? "THE VERDICT" : "SO FAR THIS YEAR"), "type", 0.1, 0.45)),
        slot,
        block(1430, { textAlign: "center" },
          line(`Ranked #${fmt(ME.rank)} out of ${fmt(ME.of)} members`, 1.4, "h3")));
    },
    update(t, r) {
      const [sx, sy] = shake(t, 0.55, 10);
      r.style.transform = `translate(${sx}px, ${sy}px)`;
    },
  });

  scene({
    id: "p-hit", ch: "p-hit", dur: 8.0, fixed: true, boardGlow: 1.2,
    build(r) {
      const hits = (ME.hits && ME.hits.length ? ME.hits : ME.first ? [ME.first] : []).slice(0, 3);
      const many = ME.hits && ME.hits.length > 1;
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker(ME.hits && ME.hits.length ? (many ? "YOUR BIGGEST HITS" : "YOUR BIGGEST HIT") : `YOUR FIRST MESSAGE OF ${YEAR}`),
          line(ME.hits && ME.hits.length ? (many ? "Your most-reacted messages of the year" : "Your most-reacted message of the year") : "Where your year started", 0.4, "h3")),
        h("div.abs.col.pmsgs", { style: { left: "56px", right: "56px", top: "460px", gap: "20px" } },
          hits.map((m, k) => an(bubble(m, 0.7 + k * 1.1, 72), "up", 0.6 + k * 1.1, 0.7))));
    },
  });

  const eras = ME.eras;
  if (eras && eras.seasons && eras.seasons.length) {
    scene({
      id: "p-eras", ch: "p-eras", dur: 6.0, fixed: true, boardGlow: 1.0, pin: "diag",
      build(r) {
        const seasons = eras.seasons.slice(0, 4);
        const nicks = (eras.nicks || []).slice(0, 4);
        r.append(h("div.scrim-mid"),
          block(205, {}, kicker("HOW YOUR YEAR CHANGED", 0.1), words(`YOUR ${YEAR} ERAS`, "title", 0.2)),
          h("div.abs", { style: { left: "56px", right: "56px", top: "475px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "18px" } },
            seasons.map((s, k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 26px" } },
              h("div.tiny", { style: { color: "var(--gold)" } }, `${s.q} · ${s.span}`),
              h("div.title.acc", { style: { fontSize: "54px", marginTop: "10px", lineHeight: "1.02", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, s.w.toUpperCase()),
              h("div.small", { style: { marginTop: "10px", fontSize: "24px" } }, `${fmt(s.n)}× · ${fmt(s.msgs)} msgs`))), "up", 0.45 + k * 0.14, 0.6))),
          block(1045, {}, eras.nick_changes >= 2
            ? an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "24px 28px", overflow: "hidden" } },
              h("div.sheen"),
              h("div.tiny", "IDENTITY TIMELINE"),
              h("div.h2", { style: { fontSize: "42px", marginTop: "6px" } }, `${fmt(eras.nick_changes)} NICKNAME CHANGES IN ${YEAR}`),
              h("div.col", { style: { gap: "10px", marginTop: "16px" } },
                nicks.map((nk, idx) => h("div", { style: { padding: "10px 14px", background: "rgba(255,255,255,.06)", fontSize: "26px", fontWeight: 700, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } },
                  `${idx === 0 ? "EARLY" : idx === nicks.length - 1 ? "LATEST" : "ERA " + (idx + 1)} · ${nk}`))))), "pop", 1.25, 0.7)
            : an(h("div.frame.px", h("div.in.px", { style: { padding: "26px 30px" } },
              h("div.tiny", "IDENTITY TIMELINE"),
              h("div.h2", { style: { fontSize: "44px", marginTop: "8px" } },
                eras.nick_changes === 1 && nicks[0] ? `WENT BY "${nicks[0].toUpperCase()}"` : "1 NAME ALL YEAR · LOYAL TO THE BRAND"),
              ME.busiest ? h("div.small", { style: { marginTop: "10px" } },
                `Peak burst: ${dmyLong(ME.busiest.day)} (${fmt(ME.busiest.n)} msgs)`) : null)), "up", 1.25, 0.65)));
      },
      update(t, r) {
        const sh = r.querySelector(".sheen");
        if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 1.5) / 2.2))}%)`;
      },
    });
  }

  scene({
    id: "p-trophies", ch: "p-trophies", dur: 5.5, fixed: true, boardGlow: 1.0,
    build(r) {
      const md = ME.medals || {}, cs = ME.casino;
      const tiers = ["Gold", "Silver", "Bronze", "Secret"];
      r.append(h("div.scrim-mid"),
        block(210, {}, kicker("YOUR TROPHIES"),
          ME.awards.length
            ? h("div.col", { style: { gap: "12px", marginTop: "22px" } }, ME.awards.slice(0, 4).map((a, k) => {
              const ak = ME.award_icons?.[a];
              return an(h("div.lrow.listpanel", { style: { padding: "14px 22px" } },
                icon(ak && ICONS[ak] ? ak : "trophy", 42), h("div.h3", a)), "left", 0.35 + k * 0.14, 0.6);
            }))
            : HIGH.length > 4
              ? h("div.col", { style: { gap: "12px", marginTop: "22px" } }, HIGH.slice(4, 7).map((x, k) =>
                an(h("div.lrow.listpanel", { style: { padding: "14px 22px" } }, icon("trophy", 42),
                  h("div.h3", `Top ${Math.max(1, 100 - x.pct)}% for ${HL[x.k][1].toLowerCase()}`)), "left", 0.35 + k * 0.14, 0.6)))
              : line("No awards this year. Next year's yours.", 0.4, "h3")),
        block(820, {}, kicker("YOUR BADGES", 1.4),
          h("div", { style: { display: "grid", gridTemplateColumns: "repeat(4, minmax(0, 1fr))", gap: "14px", marginTop: "20px" } },
            tiers.map((t, k) => an(h("div.frame.px.f-" + t.toLowerCase(),
              h("div.in.px", { style: { padding: "18px 10px", textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center", gap: "8px" } },
                medalIcon(t, 78),
                h("div.big.t-" + t.toLowerCase(), { style: { fontSize: "58px" } }, String(md[t.toLowerCase()] || 0)),
                h("div.tiny", { style: { fontSize: "16px" } }, t.toUpperCase()))), "pop", 1.6 + k * 0.1, 0.5)))),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "1220px", gap: "16px" } },
          ME.hof ? an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 28px", display: "flex", justifyContent: "space-between", alignItems: "center" } },
            h("div.h3", "Hall of Fame appearances"), h("div.big.acc", { style: { fontSize: "64px" } }, fmt(ME.hof)))), "up", 2.2, 0.6) : null,
          cs ? an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 28px", display: "flex", justifyContent: "space-between", alignItems: "center" } },
            h("div", h("div.h3", `${fmt(cs.games)} casino games played`), h("div.tiny", { style: { marginTop: "6px" } }, "NET UKPENCE")),
            h("div.big", { style: { fontSize: "64px", color: cs.net >= 0 ? "#1fe08f" : "#ff4d6d" } }, `${cs.net >= 0 ? "+" : "-"}${fmt(Math.abs(cs.net))}`))), "up", 2.35, 0.6) : null));
    },
    update(t, r) {
      for (const el of r.querySelectorAll(".f-secret"))
        el.style.background = `conic-gradient(from ${t * 90}deg, ${RAINBOW.join(", ")}, ${RAINBOW[0]})`;
      r.querySelectorAll(".t-secret").forEach((el, i) => { el.style.color = `hsl(${(t * 140 + i * 40) % 360} 95% 68%)`; });
    },
  });

  if (ME.life && (ME.life.bb || (ME.life.arcade && ME.life.arcade.length))) {
    scene({
      id: "p-life", ch: "p-life", dur: 5.8, fixed: true, boardGlow: 1.1, pin: "diag",
      build(r) {
        const lf = ME.life;
        const bb = lf.bb;
        const arcade = (lf.arcade || []).slice(0, 4);
        const footTop = bb ? (arcade.length > 2 ? 1255 : arcade.length ? 1005 : 755) : (arcade.length > 2 ? 990 : 750);
        const bbLabel = bb ? (bb.status === "winner" ? "2026 WINNER" : bb.status === "evicted" ? "EVICTED HOUSEMATE" : "HOUSEMATE") : "";
        const footTiles = [];
        if (lf.wallet) {
          footTiles.push(stat(`UKPENCE · #${fmt(lf.wallet.rank)} RICH LIST`, fmt(lf.wallet.bal), 1.85, { size: "58px" }));
        }
        if (lf.roasts || lf.glazes) {
          footTiles.push(an(h("div.frame.px", h("div.in.px", { style: { padding: "24px 28px" } },
            h("div.row", { style: { gap: "24px", alignItems: "baseline" } },
              h("div", { style: { flex: 1 } },
                h("div.big", { style: { fontSize: "58px", color: "#ff5c77" } }, fmt(lf.roasts)),
                h("div.tiny", { style: { marginTop: "8px" } }, "BOT ROASTS")),
              h("div", { style: { flex: 1 } },
                h("div.big", { style: { fontSize: "58px", color: "#1fe08f" } }, fmt(lf.glazes)),
                h("div.tiny", { style: { marginTop: "8px" } }, "GLAZES"))))), "up", 1.95, 0.6));
        }
        if (lf.shuts && footTiles.length < 2) {
          footTiles.push(stat("TOLD TO SHUT", fmt(lf.shuts), 1.95, { size: "58px" }));
        }
        r.append(h("div.scrim-mid"),
          block(205, {}, kicker("BEYOND THE CHAT", 0.1), words("YOUR SERVER LIFE", "title", 0.2)),
          bb ? block(465, {}, an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "24px 30px", overflow: "hidden", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "20px" } },
            h("div.sheen"),
            h("div",
              h("div.tiny", `BIG BROTHER ${YEAR}`),
              h("div.h2", { style: { fontSize: "48px", marginTop: "6px", color: bb.status === "winner" ? "var(--gold)" : "var(--white)" } }, bbLabel),
              h("div.small", { style: { marginTop: "8px" } }, `${fmt(bb.msgs)} house messages · ${fmt(bb.diary)} diary entries`)),
            icon(bb.status === "winner" ? "trophy" : "eye_open", 76))), "pop", 0.4, 0.7)) : null,
          arcade.length ? h("div.abs", { style: { left: "56px", right: "56px", top: bb ? "745px" : "475px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "18px" } },
            arcade.map((it, k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "22px 26px" } },
              h("div.tiny", it.label),
              h("div.big.acc", { style: { fontSize: "64px", marginTop: "8px" } }, String(it.val).replace(/^\d+/, m => fmt(+m))),
              h("div.small", { style: { marginTop: "8px", fontSize: "24px" } }, it.sub))), "up", 0.9 + k * 0.12, 0.6))) : null,
          footTiles.length ? h("div.abs", { style: { left: "56px", right: "56px", top: footTop + "px", display: "grid", gridTemplateColumns: `repeat(${footTiles.length}, minmax(0, 1fr))`, gap: "18px" } },
            footTiles) : null);
      },
      update(t, r) {
        const sh = r.querySelector(".sheen");
        if (sh) sh.style.transform = `translateX(${lerp(-95, 95, clamp((t - 0.9) / 2.2))}%)`;
      },
    });
  }

  scene({
    id: "p-card", ch: "outro", dur: 7.2, fixed: true, boardGlow: 1.2, pout: "radial",
    build(r) {
      r.append(h("div.scrim-mid"),
        h("div.abs", { style: { left: "54px", top: "185px", width: "1080px", height: "1350px", transformOrigin: "top left", transform: "scale(.9)" } },
          an(h("div", card(0.6)), "pop", 0.2, 0.8)),
        h("div.abs.center", { style: { left: 0, right: 0, top: "1475px" } },
          an(h("div.kick", { style: { justifyContent: "center", color: "var(--white)", fontSize: "30px" } },
            FULL ? `SEE YOU IN ${YEAR + 1}` : "THE YEAR ISN'T OVER YET"), "up", 1.6, 0.7),
          line("/wrapped to get yours", 2.2, "h3")));
    },
    update(t, r) {
      const sh = r.querySelector(".pcard .sheen");
      if (sh) {
        const raw = Math.max(0, (t - 0.9) / 2.8);
        sh.style.transform = `translateX(${lerp(-95, 95, raw % 1)}%)`;
      }
    },
  });
}
