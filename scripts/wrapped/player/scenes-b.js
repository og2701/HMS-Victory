// Scenes, part two: the Words, Casino, Money and Games chapters, Big Brother, the door, and the finale.

// ---------------------------------------------------------------- the words
chapterScene("words", 4, "THE WORDS", "What we actually said");
const WD = DATA.words;

scene({
  id: "months", ch: "words", dur: 7.8, boardGlow: 0.9,
  build(r) {
    const rows = WD.by_month.filter(m => m.words.length);
    r.append(h("div.scrim-mid"),
      block(230, {}, kicker("WHAT WE TALKED ABOUT"), words("THE YEAR IN WORDS", "title", 0.2),
        line("The words that jumped out each month, compared with the rest of the year", 0.5, "small")),
      h("div.abs.col", { style: { left: "56px", right: "56px", top: "450px", gap: "4px" } },
        rows.map((m, k) => {
          const at = 0.5 + k * 0.38;
          return an(h("div.mrow",
            h("div.mlab", MONTHS[+m.month.slice(5, 7) - 1]),
            h("div.mwords", m.words.slice(0, 3).map((w, j) =>
              an(h("span.mw" + (j ? "" : ".first"), w.w), "type", at + 0.12 + j * 0.16, 0.35)))), "left", at, 0.6);
        })),
    );
  },
});

scene({
  id: "laugh", ch: "words", dur: 6.6, boardGlow: 0.8,
  build(r) {
    const order = ["lol", "lmao", "haha", "😭", "😂", "💀"];
    const L = Object.fromEntries(WD.laugh.map(x => [x.k, x]));
    const rows = order.map(k => L[k]).filter(Boolean);
    const max = Math.max(...rows.flatMap(x => [x.now, x.prev]));
    const lol = L.lol, cry = L["😭"];
    const overtook = lol && cry && cry.now > lol.now && cry.prev < lol.prev;
    r.append(h("div.scrim-mid"),
      block(230, {}, kicker("THE LAUGH INDEX"), words("HOW WE LAUGHED", "title", 0.2),
        line(`Per 10,000 messages, ${YEAR - 1} against ${YEAR}`, 0.6, "small")),
      h("div.abs.col", { style: { left: "56px", right: "56px", top: "540px", gap: "14px" } },
        rows.map((x, k) => {
          const at = 0.7 + k * 0.18, ch = pct(x.now, x.prev);
          return an(h("div.lrow", { style: { height: "136px" } },
            h("div.llab", x.k),
            h("div.col", { style: { flex: 1, gap: "10px" } },
              h("div.row", { style: { gap: "14px" } }, h("div", { style: { height: "30px", width: (x.prev / max) * 470 + "px", background: "rgba(255,255,255,.22)" } }), h("div.tiny", `${x.prev}`)),
              h("div.row", { style: { gap: "14px" } }, an(h("div.pxbar", { style: { height: "46px", width: (x.now / max) * 470 + "px" } }), "growx", at + 0.3, 1), h("div.h3.acc", `${x.now}`))),
            ch != null ? h("span.chip." + (ch >= 0 ? "up" : "down"), `${ch >= 0 ? "+" : ""}${ch}%`) : null), "left", at, 0.6);
        })),
      overtook ? h("div.abs.center", { style: { left: 0, right: 0, top: "1580px" } },
        an(h("div.big", { style: { fontSize: "130px" } }, h("span", "😭"), " OVERTOOK ", h("span.acc", "LOL")), "slam", 3.4, 0.5)) : null);
  },
  update(t, r) {
    const [sx, sy] = shake(t, 3.5, 14);
    r.style.transform = `translate(${sx}px, ${sy}px)`;
  },
});

// The swear jar and the poo index: how often, against last year, and who.
const personTile = (kick, user, text, at) => an(h("div.frame.px", h("div.in.px", { style: { padding: "26px 28px" } },
  h("div.kick", kick), h("div.lrow", { style: { marginTop: "18px" } }, avatar(user, 96, at + 0.2, 0.6),
    h("div", { style: { minWidth: 0 } }, h("div.h3", { style: { fontSize: "40px" } }, name(user)), h("div.small", text))))), "up", at, 0.6);
const SW = DATA.swears;
if (SW && SW.n) {
  scene({
    id: "swears", ch: "words", dur: 7, boardGlow: 0.8,
    build(r) {
      const max = SW.words[0].n;
      r._cv = canvasLayer();
      r._cv.classList.add("no-blender");
      r.append(h("div.scrim-mid"), r._cv,
        block(230, {}, kicker("THE SWEAR JAR"), h("div.title", roll(SW.n, 0.3, 1.6), " SWEARS"),
          h("div.row", { style: { gap: "18px", marginTop: "14px" } }, line(`one in every ${SW.every} messages`, 0.7, "h3"),
            pctChip(SW.now, SW.prev, 1.0))),
        // each word, how often, and who said it most
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "520px", gap: "14px" } }, SW.words.map((x, k) =>
          an(h("div.lrow.listpanel", { style: { gap: "18px", height: "92px", padding: "0 22px" } }, h("div.swear", x.w),
            h("div", { style: { width: "200px", height: "36px", flex: "none" } }, an(h("div.pxbar", { style: { width: (x.n / max) * 100 + "%" } }), "growx", 1.0 + k * 0.12, 0.9)),
            h("div.h3.acc", { style: { width: "110px", flex: "none" } }, short(x.n)),
            x.top ? avatar(x.top.user, 56, 1.3 + k * 0.12, 0.5) : null,
            x.top ? h("div", { style: { flex: 1, minWidth: 0 } }, h("div.small.white", { style: { fontSize: "28px", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, name(x.top.user)),
              h("div.tiny", `${fmt(x.top.n)} TIMES`)) : null), "left", 0.8 + k * 0.12, 0.6))),
        h("div.abs", { style: { left: "56px", right: "56px", top: "1180px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "22px" } },
          personTile("POTTY MOUTH", SW.mouth.user, `${fmt(SW.mouth.n)} swears`, 2.4),
          SW.clean ? personTile("SQUEAKY CLEAN", SW.clean.user, `one swear every ${fmt(SW.clean.every)} messages`, 2.6) : null));
    },
    update(t, r) {
      // a jar along the bottom filling up with coins
      const ctx = r._cv.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const x0 = 390, x1 = 690, y0 = 1540, y1 = 1820, s = 20;
      const top = y1 - (y1 - y0) * 0.8 * E.outCubic(prog(t, 0.8, 4.5));
      for (let y = y1 - s; y >= top; y -= s) for (let x = x0 + 8; x <= x1 - 8 - s; x += s) {
        const v = hash(x * 7.3 + y * 1.7);
        ctx.fillStyle = v > 0.6 ? "#ffd86b" : v > 0.25 ? "#ffc23d" : "#c98a1b";
        ctx.fillRect(x, y, s - 3, s - 3);
      }
      for (let i = 0; i < 16; i++) {
        const p = (t - (0.8 + i * 0.28 + hash(i) * 0.2)) / 0.55;
        if (p < 0 || p > 1) continue;
        ctx.fillStyle = "#ffc23d";
        ctx.fillRect(x0 + 30 + hash(i * 3.1) * (x1 - x0 - 80), y0 - 90 + (top - y0 + 90) * p * p, 22, 22);
      }
      ctx.fillStyle = "rgba(180, 220, 255, .08)";
      ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
      ctx.fillStyle = "rgba(220, 240, 255, .55)";
      ctx.fillRect(x0 - 8, y0, 8, y1 - y0 + 8); ctx.fillRect(x1, y0, 8, y1 - y0 + 8); ctx.fillRect(x0 - 8, y1, x1 - x0 + 16, 8);
      ctx.fillRect(x0 - 24, y0 - 8, 32, 8); ctx.fillRect(x1, y0 - 8, 32, 8);
      ctx.fillRect(x0 + 20, y0 + 30, 8, 120);
    },
  });
}

const POOI = DATA.poo;
if (POOI && POOI.n) {
  scene({
    id: "poo", ch: "words", dur: 7, boardGlow: 0.8,
    build(r) {
      const months = POOI.months, max = Math.max(...months.map(m => m.n), 1);
      const peak = months.reduce((a, b) => (b.n > a.n ? b : a), months[0]);
      const pk = POOI.peak && new Date(POOI.peak.day);
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker("THE POO INDEX"), h("div.title", roll(POOI.n, 0.3, 1.5), " POOS"),
          h("div.row", { style: { gap: "18px", marginTop: "14px" } }, line("times poo came up", 0.7, "h3"),
            pctChip(POOI.now, POOI.prev, 1.0))),
        h("div.abs", { style: { left: "56px", right: "56px", top: "540px", height: "560px", display: "flex", alignItems: "flex-end", gap: "14px" } },
          months.map((m, k) => h("div.col", { style: { flex: 1, alignItems: "center", justifyContent: "flex-end", height: "100%", gap: "10px" } },
            m === peak ? an(h("div", emojiEl("💩", null, 76)), "pop", 1.8, 0.6) : null,
            h("div.tiny.white", String(m.n)),
            an(h("div.pxcol.poo", { style: { width: "100%", height: Math.max(10, (m.n / max) * 360) + "px" } }), "growy", 0.8 + k * 0.08, 0.8),
            h("div.tiny", MONTHS[+m.m.slice(5) - 1])))),
        h("div.abs", { style: { left: "56px", right: "56px", top: "1180px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "22px" } },
          personTile("CHIEF POO OFFICER", POOI.chief.user, `${fmt(POOI.chief.n)} poos`, 2.2),
          pk ? an(h("div.frame.px", h("div.in.px", { style: { padding: "26px 28px" } }, h("div.kick", "PEAK POO"),
            h("div.h2", { style: { marginTop: "18px" } }, `${pk.getDate()} ${MONTHS_LONG[pk.getMonth()]}`),
            h("div.small", `${POOI.peak.n} poos in one day`))), "up", 2.4, 0.6) : null));
    },
  });
}

scene({
  id: "emoji", ch: "words", dur: 6.6, boardGlow: 0.9,
  build(r) {
    const half = (list, top, at, title) => {
      const items = list.slice(0, 6), max = items[0] ? items[0].n : 1;
      return h("div.abs", { style: { left: "56px", right: "56px", top: top + "px" } },
        kicker(title, at),
        h("div.row", { style: { alignItems: "flex-end", gap: "18px", height: "500px", marginTop: "20px" } },
          items.map((e, k) => h("div.col", { style: { flex: 1, alignItems: "center", justifyContent: "flex-end", height: "100%", gap: "12px" } },
            an(h("div", emojiEl(e.e, e.id, 104)), "pop", at + 0.5 + k * 0.1, 0.6),
            h("div.tiny.white", short(e.n)),
            an(h("div.pxcol", { style: { width: "100%", height: Math.max(18, (e.n / max) * 260) + "px", background: k ? "rgba(255,255,255,.22)" : "var(--acc)" } }), "growy", at + 0.3 + k * 0.1, 0.8)))));
    };
    const wordle = WD.emoji.slice(0, 6).some(e => e.e === "🟩" || e.e === "⬛");
    r.append(h("div.scrim-mid"),
      half(WD.emoji, 220, 0.1, "MOST USED IN MESSAGES"),
      wordle ? an(h("div.abs.tiny", { style: { left: "56px", top: "860px", color: "var(--white)" } }, "THE GREEN AND BLACK SQUARES ARE WORDLE'S FAULT"), "fade", 1.6, 0.5) : null,
      half(WD.reactions, 1010, 1.6, "MOST USED AS REACTIONS"));
  },
});

scene({
  id: "longest", ch: "words", dur: 7.2, boardGlow: 0.7,
  build(r) {
    const L = WD.longest;
    const doc = h("div.doclines");
    if (L.text) {
      doc.append(h("div", {
        style: {
          fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: "21px", lineHeight: "1.42",
          color: "#151a30", whiteSpace: "pre-wrap", wordBreak: "break-word", fontWeight: "600",
        },
      }, L.text));
    } else {
      const lens = (L.lines && L.lines.length ? L.lines : [400]).flatMap(n => n === 0 ? [0] : Array.from({ length: Math.ceil(n / 42) }, (_, i) => (i === Math.ceil(n / 42) - 1 ? (n % 42 || 42) : 42)));
      for (let rep = 0; rep < 3; rep++) lens.forEach((n, i) => doc.append(h("div.dl", { style: { width: n ? (n / 42) * 100 * (0.82 + hash(i + rep) * 0.18) + "%" : "0", height: n ? "26px" : "18px" } })));
    }
    r._doc = doc;
    r.append(h("div.scrim-top", { style: { height: "600px" } }),
      block(230, {}, kicker("THE LONGEST MESSAGE"), words("STILL READING IT", "title", 0.2)),
      h("div.abs", { style: { left: "90px", right: "90px", top: "510px", height: "900px" } },
        h("div.frame.px", { style: { height: "100%" } },
          h("div.in.px", { style: { padding: "32px 36px", overflow: "hidden", background: "rgba(240,242,255,.95)" } }, doc))),
      h("div.abs", { style: { left: "70px", top: "700px", transform: "rotate(-8deg)" } },
        an(h("div.stamp", { style: { fontSize: "54px" } }, `${fmt(L.chars)} CHARACTERS`), "slam", 1.5, 0.45)),
      block(1470, {}, html(`${fmt(L.words)} words from ${b(name(L.user))} on ${dmyLong(L.day)}.`, 2.2, "h3"),
        line(L.text ? "An actual script, typed straight into chat." : "We won't read it out.", 2.8, "body")));
  },
  update(t, r) {
    const travel = Math.max(900, (r._doc.scrollHeight || 2200) - 820);
    r._doc.style.transform = `translateY(${-E.inOutSine(prog(t, 0.35, 6.2)) * travel}px)`;
  },
});

// ---------------------------------------------------------------- the casino
const CS = DATA.casino;
if (CS) {
  chapterScene("casino", 5, "THE CASINO", `Open since ${dmyLong(CS.since)}`);

  scene({
    id: "casino-totals", ch: "casino", dur: 6.4, revealEnd: 4.4, gl: "chips", bloom: 0.95,
    cam: t => orbit(0, 0, 0, 150, 0.6 + t * 0.16, 105 - t * 3, 40),
    build(r) {
      r.append(h("div.scrim-top", { style: { height: "1000px" } }), h("div.scrim-bot", { style: { height: "520px" } }),
        block(230, {}, kicker("STAKED AT THE TABLES"),
          h("div.mega.glow", { style: { fontSize: "210px", marginTop: "26px" } }, roll(CS.staked, 0.25, 2.9)),
          html(`UKPence, over ${b(fmt(CS.bets))} bets from ${b(fmt(CS.players))} people`, 1.4, "h3")),
        block(1560, {}, an(h("div.row", { style: { gap: "24px" } }, h("div.chipdot"),
          h("div", h("div.h2", h("span.red", "The house took "), roll(CS.house, 3.3, 1.2)),
            h("div.small", `${(CS.house / CS.staked * 100).toFixed(1)}% of all UKPence staked`))), "up", 3.2, 0.6)));
    },
  });

  scene({
    id: "casino-games", ch: "casino", dur: 6.8, boardGlow: 0.8,
    build(r) {
      r._cv = canvasLayer();
      const games = CS.games.slice(0, 7);
      const losers = CS.games.filter(g => g.house < 0 && g.bets >= 500).map(g => g.game);
      r.append(h("div.scrim-mid"), r._cv,
        block(230, {}, kicker("WHERE IT WENT"), words("THE GAMES", "title", 0.2), line("Every UKPence staked, split by game", 0.5, "small")),
        h("div.abs.center", { style: { left: 0, right: 0, top: "690px", height: "0" } },
          an(h("div.center", h("div.tiny", "BIGGEST GAME"), h("div.h2", games[0].game.toUpperCase()), h("div.big.acc", { style: { fontSize: "110px" } }, `${Math.round(games[0].staked / CS.staked * 100)}%`)), "pop", 1.6, 0.6)),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "1060px", gap: "12px" } },
          games.map((g, k) => an(h("div.lrow", { style: { height: "62px" } }, h("div.gsw", { style: { background: GAME_COL[k % GAME_COL.length] } }),
            h("div.h3", { style: { flex: 1 } }, g.game), h("div.small.white", short(g.staked)),
            h("span.chip." + (g.house >= 0 ? "down" : "up"), g.house >= 0 ? `HOUSE +${short(g.house)}` : `PLAYERS +${short(-g.house)}`)), "left", 1.8 + k * 0.08, 0.5))),
        losers.length ? block(1600, {}, html(`Only ${losers.map(b).join(" and ")} paid out more than ${losers.length > 1 ? "they" : "it"} took.`, 3.0, "h3")) : null);
    },
    update(t, r) {
      const ctx = r._cv.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const cx = 540, cy = 690, R = 300, Ri = 190;
      const spin = (1 - E.outCubic(prog(t, 0.2, 2.4))) * Math.PI * 6;
      const grow = E.outCubic(prog(t, 0.2, 1.6));
      let a = -Math.PI / 2 + spin;
      CS.games.forEach((g, k) => {
        const sweep = (g.staked / CS.staked) * Math.PI * 2 * grow;
        ctx.beginPath();
        ctx.arc(cx, cy, R, a, a + sweep);
        ctx.arc(cx, cy, Ri, a + sweep, a, true);
        ctx.closePath();
        ctx.fillStyle = k < 7 ? GAME_COL[k] : "#3a4166";
        ctx.fill();
        a += sweep;
      });
      // the wheel's frets
      ctx.fillStyle = "#04050a";
      for (let k = 0; k < 37; k++) {
        const aa = (k / 37) * Math.PI * 2 + spin;
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(aa); ctx.fillRect(Ri - 2, -2, R - Ri + 4, 4); ctx.restore();
      }
      const ball = spin * -1.6 + t * 0.4;
      const br = lerp(R + 40, R - 26, E.outBounce ? 1 : E.outCubic(prog(t, 1.6, 0.8)));
      ctx.fillStyle = "#fff";
      ctx.shadowColor = "#fff"; ctx.shadowBlur = 20;
      ctx.beginPath(); ctx.arc(cx + Math.cos(ball) * br, cy + Math.sin(ball) * br, 13, 0, Math.PI * 2); ctx.fill();
      ctx.shadowBlur = 0;
    },
  });

  scene({
    id: "casino-moments", ch: "casino", dur: 7.4, revealEnd: 5.6, boardGlow: 0.8,
    build(r) {
      const win = CS.biggest_wins[0], wd = CS.worst_day, bd = CS.best_day;
      const coaster = wd.user === bd.user && Math.abs(new Date(wd.day) - new Date(bd.day)) <= 3 * 864e5;
      r._cv = canvasLayer();
      r.append(h("div.scrim-mid"), r._cv,
        block(220, {}, an(h("div.frame.acc.px", { style: { height: "640px" } }, h("div.in.px", { style: { padding: "40px" } },
          h("div.kick", "BIGGEST SINGLE WIN"),
          h("div.row", { style: { gap: "30px", marginTop: "34px" } }, avatar(win.user, 190, 0.5, 0.8, "ring"),
            h("div", h("div.h2", name(win.user)), h("div.small", `${win.game}, ${dmyLong(win.day)}`))),
          h("div.mega.acc.glow", { style: { fontSize: "190px", marginTop: "40px" } }, roll(win.net, 0.8, 1.6, { pre: "+" })),
          h("div.small", `from a ${fmt(win.staked)} stake`))), "up", 0.2, 0.7)),
        block(920, {}, an(h("div.frame.px", { style: { height: "760px" } }, h("div.in.px", { style: { padding: "40px" } },
          h("div.kick", coaster ? "THE ROLLERCOASTER" : "THE WORST DAY"),
          h("div.row", { style: { gap: "30px", marginTop: "34px" } }, avatar(wd.user, 150, 2.6, 0.8, "ring"), h("div.h2", name(wd.user))),
          coaster ? h("div.col", { style: { marginTop: "40px", gap: "6px" } },
            html(`${ba(signed(bd.net))} on ${dmyLong(bd.day)}`, 3.2, "h2"),
            html(`<span class="red">${signed(wd.net)}</span> on ${dmyLong(wd.day)}`, 4.4, "h2")) :
            h("div.col", { style: { marginTop: "40px" } }, html(`<span class="red">${signed(wd.net)}</span> on ${dmyLong(wd.day)}`, 3.2, "h2")))), "up", 2.4, 0.7)));
      r._coaster = coaster;
    },
    update(t, r) {
      const ctx = r._cv.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const bp = prog(t, 2.2, 1.3);
      if (bp > 0 && bp < 1) {
        for (let q = 0; q < 60; q++) {
          const a = hash(q * 1.7) * Math.PI * 2, sp = 300 + hash(q * 2.3) * 700;
          const x = 540 + Math.cos(a) * sp * E.outCubic(bp), y = 640 + Math.sin(a) * sp * E.outCubic(bp) + 900 * bp * bp;
          ctx.globalAlpha = 1 - bp;
          ctx.fillStyle = q % 4 ? "#ffc23d" : "#fff1b0";
          ctx.fillRect(x - 10, y - 10, 20, 20);
        }
        ctx.globalAlpha = 1;
      }
      if (r._coaster) {
        const X0 = 640, X1 = 990, Ytop = 1330, Ybot = 1600;
        const pts = [[0, 0.75], [0.2, 0.7], [0.45, 0.05], [0.55, 0.0], [0.62, 0.3], [0.8, 0.95], [1, 1]];
        const k = E.inOutCubic(prog(t, 3.0, 2.4));
        ctx.strokeStyle = "#1fe08f"; ctx.lineWidth = 10; ctx.shadowColor = "#1fe08f"; ctx.shadowBlur = 24;
        ctx.beginPath();
        for (let i = 0; i <= 60 * k; i++) {
          const u = i / 60;
          let s = 0; while (s < pts.length - 2 && pts[s + 1][0] < u) s++;
          const [ua, va] = pts[s], [ub, vb] = pts[s + 1];
          const v = lerp(va, vb, E.inOutSine((u - ua) / (ub - ua)));
          const x = X0 + u * (X1 - X0), y = Ytop + v * (Ybot - Ytop);
          if (u > 0.55) ctx.strokeStyle = "#ff2e4d";
          i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
    },
  });

  scene({
    id: "casino-awards", ch: "casino", dur: 5.4, boardGlow: 1.2, bloom: 0.9,
    build(r) {
      const cards = [
        { key: "chips", title: "High Roller", user: CS.high_rollers[0].user, value: short(CS.high_rollers[0].staked), line: "UKPence staked" },
        { key: "clover", title: "Lucky Sod", user: CS.biggest_wins[0].user, value: "+" + fmt(CS.biggest_wins[0].net), line: `in one go, on ${CS.biggest_wins[0].game}` },
        { key: "trophy", title: "Beat the House", user: CS.winners[0].user, value: "+" + fmt(CS.winners[0].net), line: "up overall" },
        { key: "coin", title: "House's Best Friend", user: CS.losers[0].user, value: signed(CS.losers[0].net), line: `across ${fmt(CS.losers[0].bets)} bets` },
      ];
      r.append(h("div.scrim-mid"), block(196, {}, kicker("CASINO AWARDS", 0.05)),
        h("div.abs", { style: { left: "56px", right: "56px", top: "290px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "36px 28px", justifyItems: "center" } },
          cards.map((a, k) => awardCard(a, 0.15 + k * 0.22))));
    },
  });
}
const GAME_COL = ["#1fe08f", "#ffc23d", "#ff2e4d", "#38d9ff", "#a86bff", "#ff7a2e", "#ff4f9e"];

// ---------------------------------------------------------------- the money
const MN = DATA.money;
chapterScene("money", 6, "THE MONEY", "Where the UKPence went");

// When the supply stops moving for a month or more, the economy was closed: say so, and draw the
// drift down and the flat line after it.
const SUP = MN.supply || [];
const SUP_END = SUP.length ? SUP[SUP.length - 1][1] : 0;
let lockAt = SUP.length - 1;
while (lockAt > 0 && Math.abs(SUP[lockAt - 1][1] - SUP_END) / SUP_END < 0.005) lockAt--;
const LOCKED = SUP.length > 1 && lockAt > 0 && (new Date(SUP[SUP.length - 1][0]) - new Date(SUP[lockAt][0])) / 864e5 >= 30;
const LOCK_DAY = LOCKED ? SUP[lockAt][0] : null;
scene({
  id: "supply", ch: "money", dur: 7.2, revealEnd: 3.2, boardGlow: 0.8,
  build(r) {
    r._cv = canvasLayer();
    const last = SUP.length ? SUP[SUP.length - 1][1] : 0;
    const low = SUP.length ? Math.min(...SUP.slice(0, Math.max(lockAt, 1)).map(x => x[1])) : 0;
    r.append(h("div.scrim-mid"), r._cv,
      block(230, {}, kicker(LOCKED ? "A CLOSED ECONOMY" : "IN CIRCULATION"),
        h("div.mega.glow", { style: { fontSize: "220px", marginTop: "24px" } }, roll(last, 0.3, 2.2)),
        LOCKED ? html(`UKPence in existence since ${b(dmyLong(LOCK_DAY))}. Not one more, not one less.`, 1.2, "h3") :
          line(`UKPence in circulation, from ${fmt(SUP[0] ? SUP[0][1] : 0)} on ${SUP[0] ? dmyLong(SUP[0][0]) : ""}`, 1.2, "small")),
      LOCKED ? an(h("div.abs.tiny", { style: { left: "70px", top: "1135px", color: "var(--white)" } }, `DRIFTED DOWN TO ${fmt(low)}`), "fade", 1.8, 0.5) : null,
      LOCKED ? an(h("div.abs.chip.new", { style: { right: "70px", top: "720px" } }, "LOCKED"), "pop", 2.9, 0.5) : null,
      block(1250, {}, kicker("IN AND OUT", 3.0),
        h("div.row", { style: { gap: "24px", marginTop: "30px" } },
          an(h("div.frame.px", { style: { flex: 1 } }, h("div.in.px", { style: { padding: "28px" } }, h("div.tiny", "BOOSTER BONUSES PAID"), h("div.big.acc", { style: { fontSize: "100px", marginTop: "14px" } }, roll(MN.booster, 3.4, 1.4, { pre: "+" })))), "up", 3.2, 0.6),
          an(h("div.frame.px", { style: { flex: 1 } }, h("div.in.px", { style: { padding: "28px" } }, h("div.tiny", "INACTIVITY TAX TAKEN"), h("div.big.red", { style: { fontSize: "100px", marginTop: "14px" } }, roll(MN.tax, 3.6, 1.4, { pre: "-" })))), "up", 3.4, 0.6)),
        Math.abs(MN.booster - MN.tax) / Math.max(MN.booster, 1) < 0.05 ? html(`Within ${fmt(Math.abs(MN.booster - MN.tax))} of cancelling each other out.`, 4.8, "h3") : null));
  },
  update(t, r) {
    const ctx = r._cv.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    if (SUP.length < 2) return;
    const vals = SUP.map(s => s[1]), lo = Math.min(...vals) * 0.9, hi = Math.max(...vals) * 1.04;
    const X0 = 70, X1 = 1010, Y0 = 1110, Y1 = 760;
    const k = E.inOutCubic(prog(t, 0.4, 2.6));
    const n = Math.max(2, Math.floor(vals.length * k));
    const px = i => X0 + (i / (vals.length - 1)) * (X1 - X0), py = v => Y0 - ((v - lo) / (hi - lo)) * (Y0 - Y1);
    const path = (from, to) => { ctx.beginPath(); for (let i = from; i < to; i++) { i > from ? ctx.lineTo(px(i), py(vals[i])) : ctx.moveTo(px(i), py(vals[i])); } };
    ctx.save();
    ctx.lineWidth = 9; ctx.lineJoin = "round";
    // the drift, then the locked line in gold
    const split = LOCKED ? lockAt : vals.length;
    ctx.strokeStyle = LOCKED ? "rgba(255,255,255,.55)" : "#ffc23d";
    path(0, Math.min(n, split));
    ctx.stroke();
    if (LOCKED && n > split) {
      // the jump up to the locked total, then the flat line
      ctx.strokeStyle = "#ffc23d"; ctx.shadowColor = "#ffc23d"; ctx.shadowBlur = 30;
      ctx.setLineDash([]);
      path(split - 1, n);
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = "rgba(255,194,61,.5)"; ctx.lineWidth = 3; ctx.setLineDash([10, 10]);
      ctx.beginPath(); ctx.moveTo(px(split - 1), py(vals[split - 2] || vals[0])); ctx.lineTo(px(split - 1), py(vals[split])); ctx.stroke();
    }
    ctx.restore();
  },
});

scene({
  id: "richest", ch: "money", dur: 7.4, gl: "coins", bloom: 1,
  cam: t => orbit(0, 0, 0, 170, 0.5 + t * 0.12, 150 - t * 5, 6),
  build(r) {
    const medal = ["#ffc23d", "#d4d7e8", "#c98a4b"];
    const top3 = MN.richest.slice(0, 3), rest = MN.richest.slice(3, 10);
    r.append(h("div.scrim-top", { style: { height: "1060px" } }), h("div.scrim-bot", { style: { height: "380px" } }),
      block(220, {}, kicker("THE RICH LIST"), words("THE RICHEST", "title", 0.2), line("The biggest UKPence balances right now", 0.5, "small")),
      block(455, {}, h("div.col.listpanel", { style: { gap: "12px", padding: "14px 20px" } }, top3.map((x, k) =>
        an(h("div.lrow", h("div.rank", { style: { color: medal[k], width: "68px", height: "50px" } }, `#${k + 1}`),
          avatar(x.user, 80, 0.5 + k * 0.12, 0.5),
          h("div.h2", { style: { flex: 1, fontSize: "38px" } }, name(x.user)),
          h("div.h2", { style: { color: medal[k], fontSize: "38px" } }, roll(x.n, 0.6 + k * 0.12, 1.3))), "left", 0.45 + k * 0.12, 0.55)))),
      rest.length ? block(768, {}, h("div.listpanel.richgrid", rest.map((x, k) =>
        an(h("div.rrow", h("div.rrank", `#${k + 4}`), avatar(x.user, 46, 0.9 + k * 0.08, 0.45),
          h("div.rname", name(x.user)), h("div.rval", roll(x.n, 1.0 + k * 0.08, 1.1))), "up", 0.85 + k * 0.08, 0.5)))) : null,
      block(1655, {}, html(`The 10 richest hold ${ba(Math.round(MN.top10_share * 100) + "%")} of all UKPence.`, 2.8, "h3")));
  },
});

scene({
  id: "pay", ch: "money", dur: 7.0, revealEnd: 5.2, boardGlow: 0.8,
  build(r) {
    const bp = MN.biggest_pay, gv = MN.givers[0];
    r._cv = canvasLayer();
    r.append(h("div.scrim-mid"), r._cv,
      block(230, {}, kicker("/PAY"), h("div.title", roll(MN.pay_n, 0.3, 1.4), " PAYMENTS"),
        html(`${b(fmt(MN.pay_total))} UKPence passed hand to hand`, 0.8, "small")),
      bp ? block(540, {}, an(h("div.frame.acc.px", { style: { height: "740px" } }, h("div.in.px", { style: { padding: "40px" } },
        h("div.kick", "THE BIGGEST ONE"),
        h("div.row", { style: { justifyContent: "space-between", marginTop: "34px" } },
          h("div.center", { style: { width: "320px" } }, r._a = avatar(bp.from, 170, 1.4, 0.7, "ring"), h("div.small.white", { style: { marginTop: "14px" } }, name(bp.from))),
          h("div.center", { style: { width: "320px" } }, r._b = avatar(bp.to, 170, 1.55, 0.7, "ring"), h("div.small.white", { style: { marginTop: "14px" } }, name(bp.to)))),
        h("div.big.acc", { style: { marginTop: "30px", textAlign: "center" } }, roll(bp.n, 1.6, 1.4)),
        bp.returned ? html("...and the exact same amount came straight back, the same day.", 3.8, "h3") : line(dmyLong(bp.day), 3.2, "small"))), "up", 1.1, 0.7)) : null,
      gv ? block(1330, {}, an(h("div.frame.px", h("div.in.px", { style: { padding: "34px 40px" } }, h("div.kick", "THE PHILANTHROPIST"),
        h("div.lrow", { style: { marginTop: "24px" } }, avatar(gv.user, 120, 4.6, 0.7, "ring"),
          h("div", h("div.h2", name(gv.user)), html(`gave away ${ba(fmt(gv.n))} to ${b(gv.people + " people")}`, 4.8, "h3"))))), "up", 4.4, 0.7)) : null);
  },
  update(t, r) {
    const ctx = r._cv.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    const bp = MN.biggest_pay;
    if (!bp) return;
    const A = r._pa || (r._pa = posOf(r._a)), B = r._pb || (r._pb = posOf(r._b));
    flow(ctx, t, A, B, 26, { start: 1.8, stop: 3.5, speed: 0.9, curve: 120, size: 16, colors: ["#ffc23d", "#fff1b0"], seed: 4 });
    if (bp.returned) flow(ctx, t, B, A, 26, { start: 3.6, speed: 0.9, curve: -120, size: 16, colors: ["#ffc23d", "#fff1b0"], seed: 8 });
  },
});

scene({
  id: "rags", ch: "money", dur: 6.2, boardGlow: 0.8,
  build(r) {
    const rg = MN.rags;
    r._cv = canvasLayer();
    r.append(h("div.scrim-mid"), r._cv,
      rg ? block(230, {}, kicker("RAGS TO RICHES"), line("The biggest climb of the year, from someone's lowest balance to their highest", 0.3, "small"),
        h("div.row", { style: { gap: "30px", marginTop: "30px" } }, avatar(rg.user, 170, 0.4, 0.8, "ring"),
        h("div", h("div.h2", name(rg.user)), h("div.small", `${dmyLong(rg.from)} to ${dmyLong(rg.to)}`))),
        h("div.row", { style: { gap: "26px", alignItems: "baseline", marginTop: "30px" } },
          an(h("div.big", { style: { color: "var(--dim)" } }, fmt(rg.low)), "fade", 0.9, 0.4), an(h("div.big.acc", "→"), "left", 1.1, 0.5),
          h("div.mega.acc.glow", { style: { fontSize: "200px" } }, roll(rg.high, 1.2, 1.8)))) : null,
      block(1130, {}, kicker("THE SHOP", 2.6), h("div.col.listpanel", { style: { gap: "16px", marginTop: "26px" } }, MN.shop.slice(0, 4).map((s, k) =>
        an(h("div.lrow", { style: { height: "86px" } }, h("div.rank", `#${k + 1}`), h("div.h3", { style: { flex: 1 } }, s.item),
          h("div.small.white", `${fmt(s.n)} sold`), h("div.h3.acc", { style: { width: "220px", textAlign: "right" } }, short(s.spent))), "left", 2.9 + k * 0.12, 0.6)))));
  },
  update(t, r) {
    const ctx = r._cv.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    const k = E.inOutCubic(prog(t, 1.0, 2.2));
    ctx.strokeStyle = "#ffc23d"; ctx.lineWidth = 8; ctx.shadowColor = "#ffc23d"; ctx.shadowBlur = 26;
    ctx.beginPath();
    for (let i = 0; i <= 80 * k; i++) {
      const u = i / 80, x = 70 + u * 940, y = 1000 - Math.pow(u, 2.2) * 120 - Math.sin(u * 30) * 6 * u;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    }
    ctx.stroke();
    ctx.shadowBlur = 0;
  },
});

// ---------------------------------------------------------------- the games
const GM = DATA.games || {};
chapterScene("games", 7, "THE GAMES", "Karts, dragons and a lot of newspapers");

if (GM.kart) {
  scene({
    id: "kart", ch: "games", dur: 6.4, boardGlow: 0.8,
    build(r) {
      const K = GM.kart, champ = K.champions[0];
      r._cv = canvasLayer();
      r.append(h("div.scrim-mid"), r._cv,
        block(230, {}, kicker("UKP KART"), h("div.title", roll(K.races, 0.3, 1.2), " RACES"), line(`${K.racers} drivers on the grid${FULL ? "" : " so far"}`, 0.7, "small")),
        champ ? block(560, {}, an(h("div.row", { style: { gap: "30px" } }, avatar(champ.user, 190, 0.8, 0.8, "ring"),
          h("div", h("div.kick", "CHAMPION"), h("div.h2", { style: { marginTop: "12px" } }, name(champ.user)),
            h("div.big.acc", { style: { fontSize: "110px" } }, roll(champ.wins, 1.1, 1), " WINS"))), "left", 0.7, 0.7)) : null,
        block(1010, {}, kicker("LAP RECORDS", 2.0), h("div.col.listpanel", { style: { gap: "12px", marginTop: "22px" } }, K.laps.map((l, k) =>
          an(h("div.lrow", { style: { height: "84px" } }, h("div.h3", { style: { width: "380px" } }, l.track), avatar(l.user, 60, 2.4 + k * 0.1, 0.5),
            h("div.small.white", { style: { flex: 1, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } }, name(l.user)),
            h("div.h3.acc", `${l.lap.toFixed(2)}s`)), "left", 2.2 + k * 0.1, 0.5)))));
    },
    update(t, r) {
      const ctx = r._cv.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const cx = 820, cy = 360, path = u => [cx + Math.sin(u * Math.PI * 2) * 170 + Math.sin(u * Math.PI * 6) * 30, cy + Math.sin(u * Math.PI * 4) * 70];
      ctx.globalAlpha = 0.5 * clamp(t * 2);
      ctx.fillStyle = "#3a4166";
      for (let i = 0; i < 160; i++) { const [x, y] = path(i / 160); ctx.fillRect(x - 10, y - 10, 20, 20); }
      ctx.globalAlpha = 1;
      for (let car = 0; car < 3; car++) {
        const u = (t * (0.28 - car * 0.03) + car * 0.08) % 1;
        const [x, y] = path(u);
        ctx.fillStyle = ["#ff7a2e", "#38d9ff", "#ffc23d"][car];
        ctx.shadowColor = ctx.fillStyle; ctx.shadowBlur = 20;
        ctx.fillRect(x - 13, y - 13, 26, 26);
      }
      ctx.shadowBlur = 0;
    },
  });
}

if ((GM.daily && GM.daily.length) || GM.skyrim) {
  scene({
    id: "daily", ch: "games", dur: 6.8, boardGlow: 0.9,
    build(r) {
      const unit = { Climb: "metres climbed", Paperboy: "papers delivered", Spitfire: "points scored" };
      const sk = GM.skyrim;
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker("THE DAILY GAMES"), words("EVERY SINGLE DAY", "title", 0.2)),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "500px", gap: "22px" } },
          (GM.daily || []).map((d, k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "26px 34px" } },
            h("div.row", { style: { justifyContent: "space-between" } }, h("div.kick", d.label.toUpperCase()), h("div.tiny", `SINCE ${dmy(d.since)}`)),
            h("div.row", { style: { justifyContent: "space-between", alignItems: "flex-end", marginTop: "14px" } },
              h("div", h("div.big", { style: { fontSize: "104px" } }, roll(d.total, 0.6 + k * 0.2, 1.5)), h("div.small", unit[d.label] || "")),
              d.best ? h("div.center", { style: { width: "260px" } }, avatar(d.best.user, 84, 1.0 + k * 0.2, 0.6), h("div.tiny.white", { style: { marginTop: "10px" } }, `BEST: ${fmt(d.best.n)}`)) : null))), "left", 0.4 + k * 0.18, 0.7)),
          sk ? an(h("div.frame.acc.px", h("div.in.px", { style: { padding: "26px 34px" } },
            h("div.row", { style: { justifyContent: "space-between" } }, h("div.kick", "SKYRIM"), h("div.tiny", `SINCE ${dmy(sk.since)}`)),
            h("div.skgrid", [["DELVES", sk.delves], ["KILLS", sk.kills], ["DRAGONS", sk.dragons], ["DEATHS", sk.deaths]].map(([k, v], i) =>
              h("div", h("div.big", { style: { fontSize: "66px" } }, roll(v, 1.4 + i * 0.1, 1.3)), h("div.tiny", k)))),
            h("div.lrow", { style: { marginTop: "18px" } }, avatar(sk.most_dead.user, 70, 2.2, 0.6),
              h("div.small.white", sk.most_dead.user === sk.dragonborn.user ?
                `${name(sk.most_dead.user)}: most deaths (${sk.most_dead.n}) and most dragons (${sk.dragonborn.n})` :
                `${name(sk.most_dead.user)} died the most: ${sk.most_dead.n} times`)))), "left", 1.0, 0.7) : null));
    },
  });
}

const BB = DATA.big_brother;
if (BB) {
  scene({
    id: "big-brother", ch: "games", dur: 7.4, boardGlow: 0.6, bloom: 1.1, pin: "radial",
    build(r) {
      const days = Math.round((new Date(BB.ended) - new Date(BB.started)) / 864e5) + 1;
      const evs = BB.evictions || 21, fin = Math.max(1, BB.housemates - evs);
      r.append(h("div.scrim-mid"),
        h("div.abs.center", { style: { left: 0, right: 0, top: "210px" } }, h("div.eye", icon("eye_open", 280))),
        block(580, { textAlign: "center" }, an(h("div.kick", { style: { justifyContent: "center", color: "var(--red)" } }, "BIG BROTHER"), "fade", 0.6, 0.4),
          h("div.title", { style: { marginTop: "18px" } }, split(`${days} DAYS. ${BB.housemates} HOUSEMATES.`, "up", 0.8, 0.03, 0.6))),
        h("div.abs", { style: { left: "56px", right: "56px", top: "900px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "24px" } },
          [["MESSAGES IN THE HOUSE", BB.messages], ["VOTES CAST", BB.votes], ["DIARY ROOM ENTRIES", BB.diary], ["CHALLENGES", BB.challenges]].map(([k, v], i) =>
            an(h("div.frame.px", h("div.in.px", { style: { padding: "32px 30px" } }, h("div.big", { style: { fontSize: "110px" } }, roll(v, 1.4 + i * 0.1, 1.3)), h("div.tiny", k))), "up", 1.3 + i * 0.1, 0.6))),
        block(1520, { textAlign: "center" },
          html(`${b(String(evs))} evicted one by one. ${b(String(fin))} made the final.`, 2.4, "h3")));
    },
    update(t, r) {
      const lid = 1 - E.outCubic(prog(t, 0.2, 0.6)) + pulse(t, 4.6, 4.75, 0.1);
      r.querySelector(".eye").style.transform = `scaleY(${clamp(1 - lid, 0.06, 1)})`;
    },
  });

  if (BB.cast && BB.cast.length) {
    const evTotal = BB.cast.filter(x => x.evicted != null).length || 21;
    scene({
      id: "big-brother-evictions", ch: "games", dur: 11.0, fixed: true, boardGlow: 0.7, bloom: 0.95, pin: "rows",
      build(r) {
        r.append(h("div.scrim-mid"),
          block(210, {}, kicker("ORDER OF EVICTION", 0.1), words(`${BB.housemates} ENTERED. ${BB.housemates - evTotal} SURVIVED.`, "title", 0.2),
            line("Evicted in order, down to the final five", 0.5, "small")),
          r._grid = h("div.bbgrid", BB.cast.map((m, i) => {
            const tile = an(h("div.bbtile.px" + (m.winner ? ".bbwin" : ""),
              h("div.bbav", avatar(m.user, 74, 0.25 + i * 0.025, 0.45, "ring"),
                m.evicted != null ? h("div.bbtag.ev", `OUT #${m.evicted}`)
                  : h("div.bbtag." + (m.winner ? "win" : "fin"), m.winner ? "WINNER" : "FINAL 5")),
              h("div.bbname", name(m.user))), "pop", 0.2 + i * 0.025, 0.4);
            tile._ev = m.evicted;
            tile._win = m.winner;
            tile._avEl = tile.querySelector(".bbav canvas");
            tile._tagEl = tile.querySelector(".bbtag");
            tile._nameEl = tile.querySelector(".bbname");
            return tile;
          })));
      },
      update(t, r) {
        for (const tile of r._grid.children) {
          const ev = tile._ev;
          if (ev != null) {
            const p = E.outCubic(prog(t, 1.5 + (ev - 1) * 0.25, 0.35));
            tile._avEl.style.filter = `grayscale(${p}) brightness(${lerp(1, 0.45, p)})`;
            tile._nameEl.style.opacity = lerp(1, 0.45, p);
            tile._tagEl.style.opacity = p;
            tile._tagEl.style.transform = `translateX(-50%) scale(${lerp(1.35, 1, p)})`;
          } else {
            const fp = E.outCubic(prog(t, 7.1, 0.5));
            tile._tagEl.style.opacity = fp;
            tile._tagEl.style.transform = `translateX(-50%) scale(${lerp(1.35, 1, fp)})`;
            if (tile._win) tile.style.boxShadow = `inset 0 0 0 4px rgba(255, 194, 61, ${fp}), 0 0 36px rgba(255, 194, 61, ${fp * 0.45})`;
          }
        }
      },
    });
  }

  if (BB.awards) {
    const aw = BB.awards;
    const rows = [
      aw.loudest && ["LOUDEST IN THE HOUSE", aw.loudest, `${fmt(aw.loudest.n)} house messages`],
      aw.diary_king && ["DIARY ROOM REGULAR", aw.diary_king, `${fmt(aw.diary_king.n)} diary entries`],
      aw.most_nominated && ["MOST NOMINATED", aw.most_nominated, `${fmt(aw.most_nominated.n)} eviction nominations`],
      aw.most_voted && ["PUBLIC ENEMY #1", aw.most_voted, `${fmt(aw.most_voted.n)} eviction votes against`],
    ].filter(Boolean);
    scene({
      id: "big-brother-awards", ch: "games", dur: 7.4, boardGlow: 0.7, bloom: 1.0, pin: "cols",
      build(r) {
        r.append(h("div.scrim-mid"),
          block(220, {}, kicker("INSIDE THE HOUSE", 0.1), words("CROWNED & REMEMBERED", "title", 0.2)),
          BB.winner ? h("div.abs.center", { style: { left: "56px", right: "56px", top: "450px" } },
            an(h("div.frame.px", { style: { width: "100%", boxShadow: "inset 0 0 0 4px var(--gold)" } },
              h("div.in.px", { style: { padding: "28px 34px", display: "flex", alignItems: "center", gap: "28px", textAlign: "left" } },
                avatar(BB.winner, 150, 0.4, 0.7, "ring"),
                h("div", { style: { flex: 1, minWidth: 0 } },
                  h("div.kick", { style: { color: "var(--gold)" } }, "BIG BROTHER CHAMPION"),
                  h("div.h2", { style: { marginTop: "8px" } }, name(BB.winner)),
                  h("div.small", { style: { marginTop: "6px" } }, "Outlasted all 25 housemates for the 5,000 UKPence crown")))), "pop", 0.35, 0.65)) : null,
          h("div.abs.col", { style: { left: "56px", right: "56px", top: "745px", gap: "18px" } },
            rows.map(([kick, item, sub], k) => an(h("div.frame.px", h("div.in.px", { style: { padding: "20px 28px" } },
              h("div.lrow", avatar(item.user, 92, 0.9 + k * 0.2, 0.5, "ring"),
                h("div", { style: { flex: 1, minWidth: 0 } }, h("div.kick", kick),
                  h("div.h3", { style: { marginTop: "6px" } }, name(item.user)),
                  h("div.small", sub))))), "left", 0.8 + k * 0.2, 0.6))));
      },
    });
  }
}

// Rivals and the lottery: worth a slide once there's enough of them (by December, probably).
if ((GM.rival && GM.rival.n >= 20) || (MN.lottery && MN.lottery.length >= 5)) {
  scene({
    id: "extras", ch: "games", dur: 6.0, boardGlow: 0.9,
    build(r) {
      const rv = GM.rival, lt = MN.lottery && MN.lottery[0];
      const lotWins = lt ? MN.lottery.filter(x => x.user === lt.user).length : 0;
      r.append(h("div.scrim-mid"), block(230, {}, kicker("AND THE REST"), words("ODDS AND ENDS", "title", 0.2)),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "500px", gap: "26px" } },
          rv ? an(h("div.frame.px", h("div.in.px", { style: { padding: "30px 36px" } }, h("div.kick", "RIVALS"),
            h("div.row", { style: { justifyContent: "space-between", marginTop: "22px" } },
              h("div.center", avatar(rv.a, 130, 0.7, 0.6, "ring"), h("div.small.white", { style: { marginTop: "10px" } }, name(rv.a))),
              h("div.big", `${rv.a_wins}-${rv.b_wins}`),
              h("div.center", avatar(rv.b, 130, 0.8, 0.6, "ring"), h("div.small.white", { style: { marginTop: "10px" } }, name(rv.b)))),
            h("div.small", { style: { marginTop: "14px", textAlign: "center" } }, `${rv.n} head-to-heads`))), "up", 0.5, 0.7) : null,
          lt ? an(h("div.frame.px", h("div.in.px", { style: { padding: "30px 36px" } }, h("div.kick", "THE LOTTERY"),
            h("div.lrow", { style: { marginTop: "22px" } }, avatar(lt.user, 110, 1.5, 0.6, "ring"),
              h("div", h("div.h2", name(lt.user)), h("div.small", lotWins > 1 ? `won it ${lotWins} times, ${fmt(MN.lottery.filter(x => x.user === lt.user).reduce((s, x) => s + x.prize, 0))} UKPence in all` : `won ${fmt(lt.prize)} UKPence`))))), "up", 1.3, 0.7) : null));
    },
  });
}

// ---------------------------------------------------------------- the badges
// Bronze, silver, gold and the secret ones. The secret ones are only ever counted, never named or shown.
const BD = DATA.badges;
if (BD) {
  const TIERS = ["Bronze", "Silver", "Gold", "Secret"];
  const tcls = t => "t-" + t.toLowerCase();
  const rainbow = (r, t) => {
    for (const el of r.querySelectorAll(".f-secret"))
      el.style.background = `conic-gradient(from ${t * 90}deg, ${RAINBOW.join(", ")}, ${RAINBOW[0]})`;
    r.querySelectorAll(".t-secret").forEach((el, i) => { el.style.color = `hsl(${(t * 140 + i * 40) % 360} 95% 68%)`; });
  };
  chapterScene("badges", 8, "THE BADGES", "Bronze, silver, gold and the secret ones");

  scene({
    id: "badge-haul", ch: "badges", dur: 6.6, boardGlow: 0.9,
    build(r) {
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker(`SINCE ${dmyLong(BD.since).toUpperCase()}`),
          h("div.title", roll(BD.n, 0.3, 1.6), " BADGES"),
          line(`earned by ${fmt(BD.people)} of you`, 0.7, "h3")),
        h("div.abs.tiers", { style: { left: "56px", right: "56px", top: "640px" } }, TIERS.map((t, i) =>
          an(h("div.frame.px.f-" + t.toLowerCase(), h("div.in.px.tier", medalIcon(t, 110),
            h("div", h("div.big." + tcls(t), roll(BD.tiers[t] || 0, 1.0 + i * 0.2, 1.3)),
              h("div.tiny.white", { style: { marginTop: "8px" } }, t.toUpperCase()),
              h("div.tiny", `OUT OF ${BD.catalogue[t]}`)))), "up", 0.8 + i * 0.15, 0.6))),
        BD.paid ? block(1330, {}, kicker("PAID OUT", 2.2),
          h("div.big.acc", { style: { fontSize: "150px", marginTop: "20px" } }, roll(BD.paid, 2.4, 1.4)),
          line("UKPence in badge rewards", 2.6, "h3")) : null);
    },
    update(t, r) { rainbow(r, t); },
  });

  scene({
    id: "medal-table", ch: "badges", dur: 7.4, boardGlow: 0.8,
    build(r) {
      const cols = ["Gold", "Silver", "Bronze", "Secret"];
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker("THE MEDAL TABLE"), words("GOLDS FIRST", "title", 0.2),
          line("Ranked like the Olympics: golds, then silvers, then bronzes", 0.5, "small")),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "590px", gap: "12px" } },
          an(h("div.mhead", cols.map(c => h("span", medalIcon(c, 44)))), "fade", 0.6, 0.5),
          BD.table.map((x, k) => an(h("div.medalrow.px" + (k ? "" : ".first"),
            h("div.rank", String(k + 1)), avatar(x.user, 64, 0.7 + (7 - k) * 0.16, 0.5),
            h("div.who.h3", name(x.user)),
            cols.map(c => h("div.mcol." + tcls(c), String(x[c.toLowerCase()] || 0)))),
          k ? "left" : "pop", 0.7 + (BD.table.length - 1 - k) * 0.16, k ? 0.6 : 0.7))));
    },
    update(t, r) { rainbow(r, t); },
  });

  scene({
    id: "badge-rarest", ch: "badges", dur: 7.4, boardGlow: 0.8,
    build(r) {
      const c = BD.common;
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker("THE RAREST"), words("HARDLY ANYONE", "title", 0.2)),
        h("div.abs.col", { style: { left: "56px", right: "56px", top: "470px", gap: "22px" } }, BD.rarest.map((x, k) =>
          an(h("div.frame.px.f-" + x.tier.toLowerCase(), h("div.in.px", { style: { display: "flex", alignItems: "center", gap: "26px", padding: "22px 26px" } },
            h("div.btile.px", emojiEl(x.icon, null, 92)),
            h("div", { style: { flex: 1, minWidth: 0 } },
              h("div.h3", x.name), h("div.small", { style: { fontSize: "28px" } }, x.desc),
              h("div.lrow", { style: { gap: "14px", marginTop: "14px" } }, x.holders.map((u, i) => avatar(u, 54, 1.0 + k * 0.3 + i * 0.08, 0.5)),
                h("div.small.white", { style: { fontSize: "28px", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } },
                  x.holders.map(name).join(" & ")))),
            h("div.center", { style: { width: "120px", flex: "none" } },
              h("div.big." + tcls(x.tier), { style: { fontSize: "120px" } }, roll(x.n, 0.9 + k * 0.3, 0.8)),
              h("div.tiny", x.n === 1 ? "HOLDER" : "HOLDERS")))), "left", 0.5 + k * 0.3, 0.7))),
        c ? block(1430, {}, kicker("THE MOST COMMON", 2.0), an(h("div.lrow", { style: { marginTop: "20px" } },
          h("div.btile.px", { style: { width: "110px", height: "110px" } }, emojiEl(c.icon, null, 70)),
          h("div", { style: { minWidth: 0 } }, h("div.h3", c.name), h("div.small", `${fmt(c.n)} of you have it`))), "left", 2.2, 0.7)) : null);
    },
  });

  if (BD.unclaimed.length) {
    scene({
      id: "badge-unclaimed", ch: "badges", dur: 6.6, boardGlow: 0.7,
      build(r) {
        const n = BD.unclaimed.length;
        r.append(h("div.scrim-mid"),
          block(230, {}, kicker("STILL UP FOR GRABS"), words("UNCLAIMED", "title", 0.2),
            line(FULL ? `${n} badges nobody earned. Next year, maybe.` : `${n} badges nobody has earned. There's still time.`, 0.6, "small")),
          h("div.abs.bgrid", { style: { left: "56px", right: "56px", top: "640px" } }, BD.unclaimed.slice(0, 16).map((x, k) =>
            an(h("div.frame.px.bslot.f-" + x.tier.toLowerCase(), h("div.in.px", h("div.locked", emojiEl(x.icon, null, 72)), h("div.tiny", x.name))),
              "pop", 0.9 + k * 0.07, 0.5))));
      },
    });
  }

  const SC = BD.secrets;
  scene({
    id: "badge-secrets", ch: "badges", dur: 7.4, boardGlow: 1.1,
    build(r) {
      const n = SC.found_by.length;
      const dense = n > 9;
      const tight = n > 12;
      r.append(h("div.scrim-mid"),
        block(230, {}, kicker("THE SECRET ONES"), words(`${n} SECRETS`, "title", 0.2),
          line("We're not saying what they are.", 0.6, "small")),
        h("div.abs.sgrid" + (dense ? ".sgrid-4" : "") + (tight ? ".sgrid-tight" : ""),
          { style: { left: "56px", right: "56px", top: tight ? "500px" : "560px" } }, SC.found_by.map((c, k) =>
          an(h("div.frame.px.f-secret", h("div.in.px", medalIcon("Secret", tight ? 56 : dense ? 64 : 76),
            h("div.big" + (c ? ".t-secret" : ".red"), { style: { fontSize: tight ? "52px" : dense ? "60px" : "68px" } }, c ? roll(c, 1.1 + k * 0.08, 1) : "0"),
            h("div.tiny", c ? "FOUND IT" : "NOBODY YET"))), "pop", 0.8 + k * 0.08, 0.5))),
        SC.hunter ? block(1490, {}, kicker("TOP SECRET HUNTER", 2.3), an(h("div.lrow", { style: { marginTop: "20px" } },
          avatar(SC.hunter.user, 120, 2.6, 0.7, "ring"),
          h("div", { style: { minWidth: 0 } }, h("div.h2", name(SC.hunter.user)),
            h("div.small", `found ${SC.hunter.n} of the ${n}. ${fmt(SC.finders)} of you have found at least one.`))), "left", 2.5, 0.7)) : null);
    },
    update(t, r) { rainbow(r, t); },
  });
}

// ---------------------------------------------------------------- outro
const SV = DATA.server;
scene({
  id: "door", ch: "outro", dur: 6.0, revealEnd: 3.0, boardGlow: 1, pin: "diag",
  build(r) {
    r._cv = canvasLayer();
    r._cv.classList.add("no-blender");
    r.append(h("div.scrim-mid"), r._cv,
      block(230, {}, kicker("THE DOOR"), words("COMINGS AND GOINGS", "title", 0.2),
        line(`Since ${dmyLong(SV.first_day)}`, 0.6, "small")),
      h("div.abs", { style: { left: "56px", right: "56px", top: "1040px", display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "22px" } },
        [["JOINED", SV.joined, "green"], ["LEFT", SV.left, "red"], ["BANNED", SV.banned, "red"], ["HERE NOW", SV.members, "white"]].map(([k, v, c], i) =>
          an(h("div.frame.px", h("div.in.px", { style: { padding: "26px 30px" } }, h("div.big." + c, { style: { fontSize: "104px" } }, roll(v, 1.0 + i * 0.15, 1.4)), h("div.tiny", k))), "up", 0.9 + i * 0.12, 0.6))));
  },
  update(t, r) {
    const ctx = r._cv.getContext("2d");
    ctx.clearRect(0, 0, W, H);
    const dx = 540, dy = 760;
    ctx.fillStyle = "#0e1230"; ctx.fillRect(dx - 90, dy - 170, 180, 300);
    ctx.fillStyle = "#ff2e4d"; ctx.fillRect(dx - 90, dy - 170, 180, 12); ctx.fillRect(dx - 90, dy - 170, 12, 300); ctx.fillRect(dx + 78, dy - 170, 12, 300);
    ctx.fillStyle = "#ffc23d"; ctx.fillRect(dx + 40, dy - 10, 14, 14);
    const tot = SV.joined + SV.left;
    flow(ctx, t, [-60, dy - 20], [dx, dy - 20], Math.round(60 * SV.joined / tot), { start: 0.3, speed: 0.65, curve: 60, size: 14, color: "#c6ff3d", seed: 3 });
    flow(ctx, t, [dx, dy + 40], [W + 60, dy + 40], Math.round(60 * SV.left / tot), { start: 0.6, speed: 0.65, curve: -60, size: 14, color: "#ff2e4d", seed: 6 });
  },
});

// The end: while the camera pulls back from one face to the whole flag, a reminder of what the flag is made
// of; then THANK YOU on the chorus and the friendships that started this year. Then "In your words": the flag
// dims and people's own messages about the place come up three at a time, before THANK YOU returns to say goodbye.
const FIN = DATA.finale || { friendships: 0, words: [] };
const FRIEND_AT = 8.2, FRIEND_END = FIN.friendships ? 13.6 : FRIEND_AT;
const WORDS_AT = FRIEND_END + 0.6;
const SLIDES = [];
for (let i = 0, at = WORDS_AT; i < FIN.words.length; i += 3) {
  const msgs = FIN.words.slice(i, i + 3);
  const n = msgs.reduce((a, m) => a + m.text.split(/\s+/).length, 0);
  const dur = clamp(2.4 + n / 3.4, 6.5, 11);
  SLIDES.push({ msgs, s: at, e: at + dur });
  at += dur;
}
const WORDS_END = SLIDES.length ? SLIDES[SLIDES.length - 1].e : WORDS_AT;
const SEE_AT = WORDS_END + 0.8;
scene({
  id: "finale", ch: "outro", dur: +(SEE_AT + 7.0).toFixed(1), fixed: true, gl: "mosaic", bloom: 0.35, boardGlow: 0.7, pin: "radial", pout: "radial",
  cam: t => {
    // From the face at the centre of the flag out to the whole flag, fitted to the frame's width.
    const f = MOS.first || { tx: 0, ty: 60 };
    const fit = (MOS.width + 24) / (2 * Math.tan((42 * Math.PI) / 360) * (W / H));
    const k = E.inOutCubic(prog(t, 0.6, 5.0));
    const a = lookCam([f.tx, f.ty, 64], [f.tx, f.ty, 0], 40), bcam = lookCam([0, MOS.Y0 + 16, fit], [0, MOS.Y0 + 16, 0], 42);
    return mixCam(a, bcam, k);
  },
  build(r) {
    r._first = h("div.pad", { style: { top: "300px", textAlign: "center" } },
      an(h("div.h2", "Every square in this flag is one of you."), "fade", 0.9, 1.2));
    r._thanks = block(250, { textAlign: "center" },
      h("div.mega", { style: { fontSize: "260px" } }, split("THANK YOU", "slam", 5.2, 0.05, 0.5)),
      html(`${b(fmt(NOW.messages))} messages. ${b(fmt(SV.members))} of you.`, 6.0, "h3"));
    r._friend = FIN.friendships ? h("div.pad", { style: { top: "1310px", textAlign: "center" } },
      an(h("div.big.acc", { style: { fontSize: "150px" } }, roll(FIN.friendships, FRIEND_AT, 1.6)), "up", FRIEND_AT, 0.8),
      an(h("div.h3", { style: { marginTop: "6px" } }, "friendships started this year"), "up", FRIEND_AT + 0.3, 0.8),
      an(h("div.small", { style: { marginTop: "12px" } },
        "Two of you who had never replied to each other before January, and have swapped 100 or more replies since."), "up", FRIEND_AT + 0.6, 0.8)) : null;
    r._dim = h("div.fill", { style: { background: "rgba(4, 5, 10, .6)", opacity: 0 } });
    r._kick = SLIDES.length ? h("div.pad", { style: { top: "250px", textAlign: "center" } },
      an(h("div.kick", { style: { justifyContent: "center" } }, "IN YOUR WORDS"), "fade", WORDS_AT, 0.6)) : null;
    r._slides = SLIDES.map(sl => h("div.abs.col", { style: { left: "56px", right: "56px", top: "380px", height: "1400px", gap: "30px", justifyContent: "center" } },
      sl.msgs.map((m, k) => message({ user: m.user, text: m.text, when: dmyLong(m.day) }, sl.s + 0.2 + k * 0.6))));
    r.append(h("div.scrim-top", { style: { height: "760px" } }), h("div.scrim-bot", { style: { height: "760px" } }),
      r._first, r._thanks, r._friend, r._dim, r._kick, r._slides,
      block(1440, { textAlign: "center" },
        an(h("div.kick", { style: { justifyContent: "center", color: "var(--white)", fontSize: "30px" } },
          FULL ? `SEE YOU IN ${YEAR + 1}` : "THE YEAR ISN'T OVER YET"), "up", SEE_AT + 0.6, 0.9),
        an(h("div.brandmark", ujIcon(72), "UKPLACE"), "fade", SEE_AT + 2.0, 1.4)));
  },
  update(t, r) {
    const [sx, sy] = shake(t, 5.3, 10);
    r.style.transform = `translate(${sx}px, ${sy}px)`;
    r._first.style.opacity = 1 - prog(t, 4.3, 0.6);
    if (r._friend) r._friend.style.opacity = t < FRIEND_AT ? 0 : 1 - prog(t, FRIEND_END - 0.5, 0.45);
    if (!SLIDES.length) return;
    // the words take the screen: THANK YOU steps aside and the flag dims behind them, then both come back
    const words = Math.min(prog(t, WORDS_AT - 0.5, 0.7), 1 - prog(t, WORDS_END - 0.3, 0.9));
    r._thanks.style.opacity = 1 - words;
    r._dim.style.opacity = words;
    r._kick.style.opacity = words;
    SLIDES.forEach((sl, k) => {
      const el = r._slides[k], on = t >= sl.s && t < sl.e;
      el.style.display = on ? "" : "none";
      if (on) el.style.opacity = 1 - prog(t, sl.e - 0.5, 0.45);
    });
  },
});

// ---------------------------------------------------------------- interludes
// Single funny messages, each a punchline to the scene it follows. The picks file places them; they
// never sit between a chapter card and its first scene.
(DATA.interludes || []).forEach((it, k) => {
  const at = SCENES.findIndex(s => s.id === it.after);
  if (at < 0) return;
  scene({
    id: "meanwhile-" + k, ch: SCENES[at].ch, dur: 4.6, boardGlow: 1.4, bloom: 0.9, pin: "radial", pout: "radial",
    build(r) {
      const m = it.message;
      r.append(h("div.scrim-mid"),
        h("div.abs.center", { style: { left: 0, right: 0, top: "640px" } }, an(h("div.kick", { style: { justifyContent: "center" } }, it.kicker || "MEANWHILE..."), "type", 0.1, 0.5)),
        h("div.abs", { style: { left: "56px", right: "56px", top: "740px" } },
          h("div.bigmsg", message({ user: m.user, text: m.text, when: dmyLong(m.day), reactions: m.reactions }, 0.35, { fx: "pop" }))));
    },
  });
  SCENES.splice(at + 1, 0, SCENES.pop());
});
