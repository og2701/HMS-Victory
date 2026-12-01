// Throwaway test pages for the HMS Victory watcher.
//
//   https://<name>.t.ogme.dev/...   serves a page stored in Workers KV
//   https://t.ogme.dev/_api/...     admin API (Bearer ADMIN_TOKEN) used by
//                                   ~/cabinet_watch/testpage.py on the bot VM
//
// Every KV entry is written with an absolute expiration, so Cloudflare deletes
// pages on its own when their time is up. Nothing here touches other hosts.
//
// KV layout (binding PAGES):
//   p:<name>          page record, value = JSON list of file paths, metadata {created, expires, files, bytes}
//   f:<name>:<path>   one file, value = bytes, metadata {ct}

const ROOT = "t.ogme.dev";
const DEFAULT_TTL = 24 * 3600;
const MAX_TTL = 7 * 24 * 3600;
const MIN_TTL = 60; // KV minimum
const NAME_RE = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/;
const MAX_FILES = 200;
// KV caches reads (hits and misses) at each edge; 30s is the shortest it allows, so a republished or deleted page
// shows the change everywhere within about a minute (deletes measured at ~50s).
const READ = { cacheTtl: 30 };

const TYPES = {
  html: "text/html; charset=utf-8", htm: "text/html; charset=utf-8",
  css: "text/css; charset=utf-8", js: "text/javascript; charset=utf-8",
  mjs: "text/javascript; charset=utf-8", json: "application/json",
  txt: "text/plain; charset=utf-8", md: "text/plain; charset=utf-8",
  svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg",
  gif: "image/gif", webp: "image/webp", avif: "image/avif", ico: "image/x-icon",
  mp3: "audio/mpeg", wav: "audio/wav", ogg: "audio/ogg", mp4: "video/mp4",
  webm: "video/webm", woff: "font/woff", woff2: "font/woff2", ttf: "font/ttf",
  pdf: "application/pdf", wasm: "application/wasm", xml: "application/xml",
};

const BASE_HEADERS = {
  "x-robots-tag": "noindex, nofollow",
  "cache-control": "no-store",
};

function typeFor(path) {
  const ext = path.split(".").pop().toLowerCase();
  return TYPES[ext] || "application/octet-stream";
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data, null, 2) + "\n", {
    status,
    headers: { ...BASE_HEADERS, "content-type": "application/json" },
  });
}

function notFound(msg) {
  const body = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Not here</title><body style="font:16px system-ui;display:grid;place-items:center;height:90vh;margin:0;color:#555">
<p>${msg}</p></body>`;
  return new Response(body, {
    status: 404,
    headers: { ...BASE_HEADERS, "content-type": "text/html; charset=utf-8" },
  });
}

// Normalise a file path inside a page: no leading slash, no "..", no empties.
function cleanPath(p) {
  const parts = [];
  for (const seg of String(p).split("/")) {
    if (seg === "" || seg === ".") continue;
    if (seg === "..") return null;
    parts.push(seg);
  }
  return parts.length ? parts.join("/") : null;
}

async function listAll(kv, prefix) {
  const keys = [];
  let cursor;
  do {
    const res = await kv.list({ prefix, cursor });
    keys.push(...res.keys);
    cursor = res.list_complete ? undefined : res.cursor;
  } while (cursor);
  return keys;
}

// KV list() is eventually consistent and can miss files written seconds ago, so the page record also keeps the
// list of its paths. Delete the union of both.
async function deletePage(kv, name) {
  const names = new Set((await listAll(kv, `f:${name}:`)).map((k) => k.name));
  const paths = await kv.get(`p:${name}`, { type: "json" }).catch(() => null);
  if (Array.isArray(paths)) for (const p of paths) names.add(`f:${name}:${p}`);
  await kv.delete(`p:${name}`);
  await Promise.all([...names].map((k) => kv.delete(k)));
  return names.size;
}

function b64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function authorised(request, env) {
  const got = request.headers.get("authorization") || "";
  const want = `Bearer ${env.ADMIN_TOKEN || ""}`;
  if (!env.ADMIN_TOKEN || got.length !== want.length) return false;
  let diff = 0;
  for (let i = 0; i < got.length; i++) diff |= got.charCodeAt(i) ^ want.charCodeAt(i);
  return diff === 0;
}

async function api(request, env, url) {
  if (!authorised(request, env)) return json({ error: "unauthorised" }, 401);
  const kv = env.PAGES;
  const m = url.pathname.match(/^\/_api\/pages(?:\/([^/]+))?\/?$/);
  if (!m) return json({ error: "not found" }, 404);
  const name = m[1];

  if (!name && request.method === "GET") {
    const now = Math.floor(Date.now() / 1000);
    const pages = (await listAll(kv, "p:"))
      .map((k) => ({
        name: k.name.slice(2),
        url: `https://${k.name.slice(2)}.${ROOT}/`,
        ...(k.metadata || {}),
        expires_in_s: (k.expiration || now) - now,
      }))
      .filter((p) => p.expires_in_s > 0)
      .sort((a, b) => a.expires - b.expires);
    return json({ pages });
  }
  if (!name) return json({ error: "method not allowed" }, 405);
  if (!NAME_RE.test(name)) return json({ error: "bad name: use a-z, 0-9 and -, max 40 chars" }, 400);

  if (request.method === "DELETE") {
    const removed = await deletePage(kv, name);
    return json({ deleted: name, files: removed });
  }

  if (request.method === "PUT") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "body must be JSON" }, 400);
    }
    const ttl = Math.min(MAX_TTL, Math.max(MIN_TTL, Number(body.ttl) || DEFAULT_TTL));
    const files = body.files || {};
    const paths = Object.keys(files);
    if (!paths.length) return json({ error: "no files" }, 400);
    if (paths.length > MAX_FILES) return json({ error: `max ${MAX_FILES} files` }, 400);

    const decoded = [];
    let bytes = 0;
    for (const raw of paths) {
      const p = cleanPath(raw);
      if (!p) return json({ error: `bad path: ${raw}` }, 400);
      const data = b64ToBytes(files[raw]);
      bytes += data.length;
      decoded.push([p, data]);
    }

    const now = Math.floor(Date.now() / 1000);
    const expiration = now + ttl;
    await deletePage(kv, name); // replace any earlier version
    await Promise.all(
      decoded.map(([p, data]) =>
        kv.put(`f:${name}:${p}`, data, { expiration, metadata: { ct: typeFor(p) } }),
      ),
    );
    const meta = { created: now, expires: expiration, files: decoded.length, bytes };
    await kv.put(`p:${name}`, JSON.stringify(decoded.map(([p]) => p)), { expiration, metadata: meta });
    return json({ name, url: `https://${name}.${ROOT}/`, ...meta, ttl });
  }
  return json({ error: "method not allowed" }, 405);
}

async function serve(request, env, name, url) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response("method not allowed", { status: 405, headers: BASE_HEADERS });
  }
  let path;
  try {
    path = decodeURIComponent(url.pathname);
  } catch {
    return notFound("Bad path.");
  }
  let p = cleanPath(path) || "index.html";
  if (path.endsWith("/") && p !== "index.html") p += "/index.html";

  // A page whose record is gone (deleted or expired) is gone, even if a file delete is still propagating.
  if ((await env.PAGES.get(`p:${name}`, READ)) === null) return notFound("This test page has expired or never existed.");
  let hit = await env.PAGES.getWithMetadata(`f:${name}:${p}`, { type: "stream", ...READ });
  if (!hit.value && !p.split("/").pop().includes(".")) {
    // "/foo" with foo/index.html stored: redirect to "/foo/" so relative links work
    const idx = await env.PAGES.get(`f:${name}:${p}/index.html`, { type: "stream", ...READ });
    if (idx) {
      idx.cancel();
      return Response.redirect(`${url.origin}/${p}/${url.search}`, 302);
    }
  }
  if (!hit.value) return notFound("File not found.");
  return new Response(request.method === "HEAD" ? null : hit.value, {
    headers: { ...BASE_HEADERS, "content-type": hit.metadata?.ct || typeFor(p) },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const host = url.hostname.toLowerCase();
    if (host === ROOT) {
      if (url.pathname.startsWith("/_api/")) return api(request, env, url);
      return notFound("Nothing to see here.");
    }
    if (host.endsWith(`.${ROOT}`)) {
      const name = host.slice(0, -(ROOT.length + 1));
      if (!NAME_RE.test(name)) return notFound("No such page.");
      return serve(request, env, name, url);
    }
    return notFound("No such page.");
  },
};
