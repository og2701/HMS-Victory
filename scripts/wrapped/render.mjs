// Render the Wrapped page to an MP4, frame-exact, or dump stills of chosen moments for a look.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core/index.mjs \
//     node scripts/wrapped/render.mjs <page url> <out.mp4> [--blender <dir>]
//   node scripts/wrapped/render.mjs <page url> --stills <out dir> 12.5 40 61.2 ...   (or scene ids)
//   node scripts/wrapped/render.mjs <personal page url> --personal <out dir> <soundtrack.m4a> [ids... | all]
//
// Recording a screen in real time drops frames. Instead each worker opens the page in headless Chrome
// (with the GPU, for the 3D) and steps window.WRAP.seek one frame at a time, screenshotting each into
// ffmpeg. Workers take whole scenes, so every segment starts on a cut, and the segments are joined
// losslessly at the end. Silent: sound is added separately, if at all. When --blender <dir> is given,
// any scene with <dir>/<scene.id>.mp4 renders a transparent PNG UI overlay composited on top of it.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const rawArgs = process.argv.slice(2);
let blenderDir = null;
const args = [];
for (let i = 0; i < rawArgs.length; i++) {
  if (rawArgs[i] === "--blender" && rawArgs[i + 1]) blenderDir = rawArgs[++i];
  else args.push(rawArgs[i]);
}
const url = args[0];
if (!url || args.length < 2) {
  console.error("usage: render.mjs <page url> <out.mp4> | --stills <dir> <time|scene>...");
  process.exit(1);
}
const W = 1080, H = 1920;
const WORKERS = +(process.env.WORKERS || 6);
const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const browser = await chromium.launch({
  executablePath: process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  headless: true,
  args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"],
});

async function openPage(transparent = false) {
  const page = await (await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 })).newPage();
  page.on("pageerror", e => console.error("page error:", e.message));
  await page.goto(url, { waitUntil: "load" });
  await page.waitForFunction(() => window.WRAP && window.WRAP.ready, null, { timeout: 180000 });
  if (transparent) {
    await page.addStyleTag({ content: "html, body, #stage { background: transparent !important; } #gl, .no-blender { display: none !important; }" });
  }
  return page;
}
const shoot = (page, t, transparent = false) => page.evaluate(x => window.WRAP.seek(x), t)
  .then(() => page.screenshot(transparent
    ? { type: "png", omitBackground: true, clip: { x: 0, y: 0, width: W, height: H } }
    : { type: "jpeg", quality: 92, clip: { x: 0, y: 0, width: W, height: H } }));

function run(cmd, argv) {
  return new Promise((ok, fail) => {
    const p = spawn(cmd, argv, { stdio: ["ignore", "ignore", "pipe"] });
    let err = "";
    p.stderr.on("data", d => { err = (err + d).slice(-4000); });
    p.on("close", code => (code === 0 ? ok() : fail(new Error(`${cmd} exited ${code}\n${err}`))));
  });
}

const probe = await openPage();
const info = await probe.evaluate(() => ({ total: window.WRAP.total, fps: window.WRAP.fps, scenes: window.WRAP.scenes }));

if (args[1] === "--timeline") {
  // Scene ids and times, for the soundtrack mixer.
  fs.writeFileSync(args[2], JSON.stringify({ total: info.total, scenes: info.scenes.map(({ id, ch, start, dur }) => ({ id, ch, start, dur })) }));
  console.log(`wrote ${args[2]}: ${info.scenes.length} scenes, ${info.total.toFixed(1)}s`);
  await browser.close();
  process.exit(0);
}

if (args[1] === "--qa") {
  // Every scene, at the moment it's fully revealed: text running off the screen, text cut off by its
  // panel, and text sitting on top of other text. Prints the scene timings too.
  for (const s of info.scenes) {
    await probe.evaluate(x => window.WRAP.seek(x), s.start + s.dur - 0.45);
    const found = await probe.evaluate(() => {
      const root = document.querySelector(".scene.on"), out = [];
      const skip = ".label3d, .doclines, .dstrip, .stamp, .flash";
      const boxes = [];
      for (const el of root.querySelectorAll("*")) {
        if (el.closest(skip) && !el.classList.contains("rollw")) continue;
        const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) || el.classList.contains("rollw");
        if (!own) continue;
        let seen = 1;
        for (let e = el; e && e !== root; e = e.parentElement) seen *= +getComputedStyle(e).opacity;
        if (seen < 0.05) continue;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        const label = (el.className || el.tagName) + ": " + el.textContent.trim().slice(0, 40);
        if (r.right > 1080 - 16 || r.left < 16 || r.bottom > 1920 - 8 || r.top < 0) out.push("off screen  " + label);
        const panel = el.closest(".in");
        if (panel) {
          const p = panel.getBoundingClientRect();
          if (r.right > p.right + 1 || r.bottom > p.bottom + 1) out.push("cut off     " + label);
        }
        if (!el.closest(".rollw") || el.classList.contains("rollw")) boxes.push({ el, r, label });
      }
      for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i], b = boxes[j];
        if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
        const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
        const hh = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        if (w > 6 && hh > 6 && w * hh > 0.25 * Math.min(a.r.width * a.r.height, b.r.width * b.r.height)) out.push(`overlap     ${a.label}  <>  ${b.label}`);
      }
      return out;
    });
    const tm = s.timing || {};
    console.log(`${s.id.padEnd(18)} ${s.dur.toFixed(1).padStart(5)}s  arrives ${String(tm.end).padStart(5)}  words ${String(tm.words).padStart(3)}  read ${tm.read}s`);
    for (const f of found) console.log("    " + f);
  }
  console.log(`total ${Math.floor(info.total / 60)}:${String(Math.floor(info.total % 60)).padStart(2, "0")}`);
  await browser.close();
  process.exit(0);
}

if (args[1] === "--stills") {
  const dir = args[2];
  fs.mkdirSync(dir, { recursive: true });
  for (const spec of args.slice(3)) {
    // "skyline" is the middle of that scene, "skyline+2.5" is 2.5s into it, a number is an absolute time
    const m = /^([a-z][\w-]*)(?:\+([\d.]+))?$/.exec(spec);
    let t = +spec;
    if (m) {
      const s = info.scenes.find(s => s.id === m[1]);
      if (!s) { console.error("no scene", m[1]); continue; }
      t = s.start + (m[2] != null ? +m[2] : s.dur / 2);
    }
    const file = path.join(dir, `${spec.replace(/[^\w.+-]/g, "_")}.jpg`);
    fs.writeFileSync(file, await shoot(probe, t));
    console.log(file);
  }
  await browser.close();
  process.exit(0);
}

if (args[1] === "--personal") {
  // Everyone's own Wrapped: their card (a 1080x1350 picture) and, if they have enough messages for one,
  // their video (720x1280, with the shared soundtrack under it). Files already made are skipped and
  // each lands under its final name only when complete, so a long run can stop and carry on.
  const [dir, bed, ...want] = args.slice(2);
  fs.mkdirSync(dir, { recursive: true });
  const ids = await probe.evaluate(() => window.PERSONAL_IDS);
  const pick = want.length && want[0] !== "all" ? ids.filter(([id]) => want.includes(id)) : ids;
  const jobs = pick.flatMap(([id, video]) => [[id, "card"], ...(video ? [[id, "video"]] : [])])
    .filter(([id, kind]) => !fs.existsSync(path.join(dir, `${id}.${kind === "card" ? "jpg" : "mp4"}`)));
  const at = (id, card) => `${url}${url.includes("?") ? "&" : "?"}u=${id}${card ? "&card=1" : ""}`;
  const open = async u => {
    const page = await (await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 })).newPage();
    page.on("pageerror", e => console.error("page error:", e.message));
    await page.goto(u, { waitUntil: "load" });
    await page.waitForFunction(() => window.WRAP && window.WRAP.ready, null, { timeout: 180000 });
    return page;
  };
  console.log(`${pick.length} people: ${jobs.length} files to make`);
  let next = 0, done = 0;
  const started = Date.now();
  const worker = async () => {
    while (next < jobs.length) {
      const [id, kind] = jobs[next++];
      let page = await open(at(id, kind === "card"));
      if (kind === "card") {
        await page.evaluate(() => window.WRAP.seek(0.5));
        const asPng = process.env.PERSONAL_PNG === "1";
        const ext = asPng ? "png" : "jpg";
        const img = await page.screenshot({ type: asPng ? "png" : "jpeg", ...(asPng ? {} : { quality: 92 }), clip: { x: 0, y: 0, width: 1080, height: 1350 } });
        fs.writeFileSync(path.join(dir, `${id}.${ext}`), img);
      } else {
        const total = await page.evaluate(() => window.WRAP.total), fps = info.fps;
        const fullRes = process.env.PERSONAL_FULL === "1";
        const part = path.join(dir, `${id}.part.mp4`);
        const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(fps), "-c:v", "mjpeg", "-i", "-",
          "-i", bed, "-map", "0:v", "-map", "1:a", "-vf", fullRes ? "scale=1080:1920:flags=lanczos" : "scale=720:1280:flags=lanczos", "-c:v", "libx264", "-preset", "medium",
          "-crf", fullRes ? "18" : "23", "-pix_fmt", "yuv420p", "-r", String(fps), "-c:a", "copy", "-shortest", "-movflags", "+faststart", part],
          { stdio: ["pipe", "ignore", "inherit"] });
        const finished = new Promise((ok, fail) => ff.on("close", c => (c === 0 ? ok() : fail(new Error("ffmpeg " + id)))));
        for (let f = 0; f < Math.ceil(total * fps); f++) {
          let jpg;
          try {
            jpg = await shoot(page, f / fps);
          } catch (e) {
            console.error(`${id}: frame ${f} failed (${e.message.split("\n")[0]}), reopening`);
            await page.context().close().catch(() => {});
            page = await open(at(id, false));
            jpg = await shoot(page, f / fps);
          }
          if (!ff.stdin.write(jpg)) await new Promise(r => ff.stdin.once("drain", r));
        }
        ff.stdin.end();
        await finished;
        fs.renameSync(part, path.join(dir, `${id}.mp4`));
      }
      await page.context().close();
      done++;
      if (done % 10 === 0 || done === jobs.length) {
        const each = (Date.now() - started) / 1000 / done;
        console.log(`${done}/${jobs.length} files, about ${Math.round((each * (jobs.length - done)) / 60)} min to go`);
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(WORKERS, jobs.length) }, worker));
  await browser.close();
  process.exit(0);
}

const out = args[1];
const FPS = info.fps, frames = Math.ceil(info.total * FPS);
const limit = +process.env.LIMIT_S ? Math.min(frames, Math.ceil(+process.env.LIMIT_S * FPS)) : frames;
const jobs = [];
const sceneRanges = info.scenes.map(s => ({
  id: s.id, f0: Math.min(limit, Math.round(s.start * FPS)), f1: Math.min(limit, Math.round((s.start + s.dur) * FPS)),
}));
if (sceneRanges.length) sceneRanges[sceneRanges.length - 1].f1 = limit;
for (let i = 1; i < sceneRanges.length; i++) sceneRanges[i].f0 = sceneRanges[i - 1].f1;

let curF = 0;
const blenderRanges = blenderDir ? sceneRanges.filter(r => r.f1 > r.f0 && fs.existsSync(path.join(blenderDir, `${r.id}.mp4`))) : [];
const splitThreeRange = (a, b) => {
  if (b <= a) return;
  const subCuts = [a];
  const nChunks = Math.max(1, Math.round(WORKERS * (b - a) / limit));
  for (let k = 1; k < nChunks; k++) {
    const want = a + (b - a) * k / nChunks;
    const at = sceneRanges.reduce((best, r) => (r.f0 > a && r.f0 < b && Math.abs(r.f0 - want) < Math.abs(best - want) ? r.f0 : best), a);
    if (at > subCuts[subCuts.length - 1] && at < b) subCuts.push(at);
  }
  subCuts.push(b);
  for (let k = 0; k < subCuts.length - 1; k++) jobs.push({ f0: subCuts[k], f1: subCuts[k + 1], plate: null });
};
for (const br of blenderRanges) {
  splitThreeRange(curF, br.f0);
  jobs.push({ f0: br.f0, f1: br.f1, plate: path.join(blenderDir, `${br.id}.mp4`), id: br.id });
  curF = br.f1;
}
splitThreeRange(curF, limit);
console.log(`${(limit / FPS).toFixed(1)}s, ${limit} frames at ${FPS}fps, ${jobs.length} segments (${blenderRanges.length} Blender plates)`);
const work = fs.mkdtempSync(path.join(path.dirname(path.resolve(out)), ".render-"));
const started = Date.now();

async function renderJob(n, job) {
  const { f0, f1, plate } = job;
  const transparent = Boolean(plate);
  let page = !transparent && n === 0 ? probe : await openPage(transparent);
  const file = path.join(work, `seg${String(n).padStart(3, "0")}.mp4`);
  const ffArgs = transparent
    ? ["-y", "-loglevel", "error", "-i", plate, "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "png", "-i", "-",
      "-filter_complex", "[0:v]scale=1080:1920,setsar=1,tpad=stop_mode=clone:stop_duration=2[bg];[1:v]scale=1080:1920[fg];[bg][fg]overlay=0:0[out]",
      "-map", "[out]", "-frames:v", String(f1 - f0), "-c:v", "libx264", "-preset", "medium", "-crf", "17",
      "-pix_fmt", "yuv420p", "-r", String(FPS), "-video_track_timescale", "25000", file]
    : ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "mjpeg", "-i", "-",
      "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-r", String(FPS),
      "-video_track_timescale", "25000", file];
  const ff = spawn("ffmpeg", ffArgs, { stdio: ["pipe", "ignore", "inherit"] });
  const done = new Promise((ok, fail) => ff.on("close", c => (c === 0 ? ok() : fail(new Error("ffmpeg segment " + n)))));
  for (let f = f0; f < f1; f++) {
    let img;
    try {
      img = await shoot(page, f / FPS, transparent);
    } catch (e) {
      // A page can crash under several GPU-heavy workers; start a fresh one and carry on from this frame.
      console.error(`worker ${n}: frame ${f} failed (${e.message.split("\n")[0]}), reopening`);
      page = await openPage(transparent);
      img = await shoot(page, f / FPS, transparent);
    }
    if (!ff.stdin.write(img)) await new Promise(r => ff.stdin.once("drain", r));
    if ((f - f0) % 250 === 0) console.log(`worker ${n}${job.id ? " (" + job.id + ")" : ""}: ${f - f0}/${f1 - f0}`);
  }
  ff.stdin.end();
  await done;
  if (page !== probe) await page.context().close().catch(() => {});
  return file;
}

const files = new Array(jobs.length);
let nextJob = 0;
await Promise.all(Array.from({ length: Math.min(WORKERS, jobs.length) }, async () => {
  while (nextJob < jobs.length) {
    const idx = nextJob++;
    files[idx] = await renderJob(idx, jobs[idx]);
  }
}));
await browser.close();
const list = path.join(work, "segments.txt");
fs.writeFileSync(list, files.map(f => `file '${f}'`).join("\n"));
await run("ffmpeg", ["-y", "-f", "concat", "-safe", "0", "-i", list, "-c", "copy", "-movflags", "+faststart", out]);
fs.rmSync(work, { recursive: true, force: true });
console.log(`wrote ${out} (${(fs.statSync(out).size / 1e6).toFixed(1)} MB) in ${((Date.now() - started) / 1000).toFixed(0)}s`);
