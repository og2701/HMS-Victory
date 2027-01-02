// KaizoFlix: serves the page and its films from the R2 bucket "kaizoflix" (binding FILMS).
//
//   GET  /...            a file from the bucket ("/" is index.html), with byte ranges so films stream and seek
//   PUT  /_up/<key>      upload one file      (Bearer upload key; only its SHA-256 is kept here, in KEY_HASH)
//   DELETE /_up/<key>    remove one file      (same key)
//   GET  /_up/           list what is stored  (same key)
//   kaizoflix.t.ogme.dev, the old address, forwards to kaizoflix.ogme.dev
//
// Cost: each request reads the bucket at most once, and the free Workers plan stops at 100,000 requests a day,
// so reads can't pass R2's free 10 million a month. Keep the bucket private and the plan on Free.
//
// The upload key itself lives only on the bot VM. Nothing here touches the test-pages Worker or its KV.

const KEY_HASH = "__HASH__";
const MAX_BYTES = 9e9; // R2 is free up to 10 GB, so stop short of it
const TYPES = {
  html: "text/html; charset=utf-8", css: "text/css; charset=utf-8", js: "text/javascript; charset=utf-8",
  svg: "image/svg+xml", png: "image/png", webp: "image/webp", mp4: "video/mp4", bin: "application/octet-stream",
};
const typeFor = (k) => TYPES[k.split(".").pop().toLowerCase()] || "application/octet-stream";
const text = (s, status) => new Response(s, { status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });

async function allowed(req) {
  const key = (req.headers.get("authorization") || "").replace(/^Bearer /, "");
  if (key.length < 40) return false;
  const h = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(key)));
  const want = Uint8Array.from(KEY_HASH.match(/../g), (x) => parseInt(x, 16));
  return h.length === want.length && crypto.subtle.timingSafeEqual(h, want);
}

async function stored(env) {
  const out = [];
  let cursor;
  do {
    const l = await env.FILMS.list({ cursor });
    for (const o of l.objects) out.push([o.key, o.size, o.etag]);
    cursor = l.truncated ? l.cursor : undefined;
  } while (cursor);
  return out;
}

async function admin(req, env, key) {
  if (!(await allowed(req))) return text("No.", 401);
  if (req.method === "GET") return Response.json(await stored(env));
  if (!key) return text("Which file?", 400);
  if (req.method === "DELETE") { await env.FILMS.delete(key); return text("gone", 200); }
  if (req.method === "PUT") {
    // R2 needs to know the length up front; buffer the odd upload that comes without one
    const body = req.headers.get("content-length") ? req.body : await req.arrayBuffer();
    const size = body.byteLength ?? Number(req.headers.get("content-length"));
    const rest = (await stored(env)).reduce((n, o) => (o[0] === key ? n : n + o[1]), 0);
    if (!(rest + size <= MAX_BYTES)) return text("Full: that would leave the free 10 GB.", 507);
    const o = await env.FILMS.put(key, body, { httpMetadata: { contentType: typeFor(key) } });
    return Response.json([o.key, o.size, o.etag]);
  }
  return text("No.", 405);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    // the first address, still linked around Discord, forwards to the proper one (browsers keep the #/film part)
    if (url.hostname === "kaizoflix.t.ogme.dev") return Response.redirect("https://kaizoflix.ogme.dev" + url.pathname + url.search, 302);
    let key;
    try { key = decodeURIComponent(url.pathname.slice(1)); } catch { return text("Bad address.", 400); }
    if (key.startsWith("_up/")) return admin(req, env, key.slice(4));
    if (req.method !== "GET" && req.method !== "HEAD") return text("No.", 405);
    key = key || "index.html";

    const headers = new Headers();
    const fill = (o) => {
      o.writeHttpMetadata(headers);
      headers.set("etag", o.httpEtag);
      headers.set("accept-ranges", "bytes");
      headers.set("x-robots-tag", "noindex, nofollow");
      // the page itself is checked every visit; everything else is addressed with ?v= when it changes
      headers.set("cache-control", key === "index.html" ? "no-cache" : "public, max-age=2592000");
    };
    if (req.method === "HEAD") {
      const o = await env.FILMS.head(key);
      if (!o) return text("Not here.", 404);
      fill(o); headers.set("content-length", String(o.size));
      return new Response(null, { headers });
    }
    const ranged = /^bytes=(\d+-\d*|-\d+)$/.test(req.headers.get("range") || "");
    let o;
    try {
      o = await env.FILMS.get(key, { onlyIf: req.headers, range: ranged ? req.headers : undefined });
    } catch { return text("That part of the file doesn't exist.", 416); }
    if (!o) return text("Not here.", 404);
    fill(o);
    if (!o.body) return new Response(null, { status: 304, headers });
    if (!ranged || !o.range) return new Response(o.body, { headers });
    const start = o.range.offset ?? o.size - o.range.suffix;
    const len = o.range.length ?? o.size - start;
    headers.set("content-range", `bytes ${start}-${start + len - 1}/${o.size}`);
    headers.set("content-length", String(len));
    return new Response(o.body, { status: 206, headers });
  },
};
