# Fixtures

Made-up answers for every API route, used by the tests and by `npm run dev:mock`. **Nothing here is a result.** The
growers, messages, records, timings and images are invented; every image has FIXTURE drawn into it. Outlines are real
land (`data/candidates/`, OpenStreetMap contributors, ODbL). None of this is in the production bundle: a test checks.

`api/` has one file per response, laid out the way a hosted recording is (`/api/x/y` is `api/x/y.json`).
Rebuild with `node fixtures/generate.mjs` (uses the Chromium that Playwright finds). The output does not change
between runs except for how the browser encodes images.
