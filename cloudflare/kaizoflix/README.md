# kaizoflix Worker

Serves KaizoFlix (the page, its films and clips) from a private R2 bucket, so nothing expires. Set up on 2 Jan 2027 on
Oggers' Cloudflare account, separate from the `test-pages` Worker and its KV.

- Worker script `kaizoflix` (this `worker.js`, with `__HASH__` replaced by the SHA-256 of the upload key).
- Addresses: custom domain `kaizoflix.ogme.dev`. Route `kaizoflix.t.ogme.dev/*` (the old address) only forwards there.
  The workers.dev address is off.
- Binding: R2 bucket `kaizoflix` (Standard storage, Western Europe, public access off) as `FILMS`.
- Bucket layout: `index.html` and the page's files at the root, films in `v/`, hover clips in `clip/`, billboard clips in `hv/`.
- The upload key is in `~/cabinet_watch/kaizoflix.env` on the VM (`KAIZOFLIX_UPLOAD_KEY`). To rotate it, make a new one,
  put its SHA-256 in `KEY_HASH` and deploy.

## Staying free

- Reads: each request reads the bucket at most once, and the free Workers plan stops answering at 100,000 requests a day
  across the account. That is at most 3.1 million reads a month; R2 gives 10 million free.
- Storage: uploads that would take the bucket past 9 GB are refused (10 GB is free).
- This only holds while the Workers plan is Free, the bucket stays private (no r2.dev address or bucket domain), and
  nothing else uses R2 heavily.

If the daily limit is reached, every Worker on the account, `test-pages` included, stops until 00:00 UTC.
