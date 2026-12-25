# Understory web client

React, TypeScript, Vite, Tailwind and MapLibre GL. It builds to `web/dist`, which the service serves at `/`.

| Command | What it does |
|---|---|
| `npm ci && npm run build` | Type-check and build into `dist/` |
| `npm run dev` | Vite on 5173, with `/api` passed to `API_ORIGIN` (default `http://localhost:8080`) |
| `npm run dev:mock` | The same, in front of made-up data (`fixtures/`), and the page says so |
| `npm run lint`, `npm test` | ESLint and types, then unit and contract tests |
| `npm run e2e` | Playwright against the built client behind the service's policy headers. Build first |
| `VITE_SNAPSHOT_BASE=/snapshot npm run build` | A read-only client for a saved recording, into `dist-snapshot/` |

## A recording without a server

With `VITE_SNAPSHOT_BASE` set, each `GET /api/<path>` becomes `<base>/<path>.json`, without its query. Images keep their
own names (`blobs/<hash>` has no extension, so the host must send them as images), and a dossier is
`<base>/plots/<id>/dossier.html`. `scripts/record_replay.py` writes this layout.
Everything that writes is hidden. `VITE_LIVE_DESK=<address>` adds a link to the same desk with a server. `fixtures/api` has exactly this layout.

## Where things are

- `src/lib/replay.ts` turns events into the board. Nothing on the board comes from anywhere else.
- `src/lib/chain.ts` recomputes a plot's hash chain in the browser. The server's `chain_verified` is not used.
- `src/lib/spans.ts` cuts a narrative at the figures that code put into it.
- `src/parts/two-maps.tsx` counts what each forest map flags, from each plot's own screening record.
- `tests/captured/` holds output taken from the service's own code (`store.event_body`, `store.sha256`,
  `claims.render_spans`), so the browser's versions are tested against the real thing and not against themselves.
- `mock/rules.mjs` stands in for the two `/lab` routes in tests. Its answers were compared with `policy/engine.py` and
  `dossier/claims.py` over 773 inputs when it was written. The product never runs it.

## Policy headers the client needs

`script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self' blob:; worker-src 'self';
frame-src 'self'`. The browser tests run under these and fail on any violation.
