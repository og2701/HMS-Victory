# test-pages Worker

Serves throwaway pages at `https://<name>.t.ogme.dev/` for the watcher (see the "Throwaway test pages" section of
`.claude/skills/watcher/SKILL.md` and `.claude/skills/watcher/scripts/testpage.py`).

Set up on 1 Dec 2026 on Oggers' Cloudflare account (free plan), touching no existing ogme.dev records:

- Worker script `test-pages` (this `worker.js`), workers.dev URL off.
- Bindings: KV namespace `test-pages` as `PAGES`; secret `ADMIN_TOKEN` (the key in `~/cabinet_watch/testpages.env`
  on the VM).
- Custom domain `t.ogme.dev` on the Worker (Cloudflare made its DNS record and a free certificate covering
  `t.ogme.dev` and `*.t.ogme.dev`).
- DNS `AAAA *.t.ogme.dev 100::` (proxied) and route `*.t.ogme.dev/*` -> `test-pages`.

Every KV entry is written with an absolute expiration (24h default, 7d max), so Cloudflare deletes pages itself.

To redeploy after editing `worker.js`: Workers & Pages > test-pages > Edit code, paste, Deploy (bindings and the
secret are kept). To rotate the key, set a new `ADMIN_TOKEN` secret and write the same value to the VM file.
