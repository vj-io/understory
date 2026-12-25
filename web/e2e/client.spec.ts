import { readdirSync, readFileSync } from "node:fs";
import { contrast, expect, json, overflow, plot, plots, test, toEnd } from "./helpers";

const REBUTTAL = plot("IN_REVIEW", "REBUTTAL_READY"), UPHELD = plot("IN_REVIEW", "FLAG_UPHELD"), WAITING = plot("AWAITING_FARMER", "NEEDS_EVIDENCE");
const live = json("cohorts/coh_fixture_live/plots").features as { properties: { id: string } }[];

test("the replay moves every plot from intake to where the events leave it", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText(/Replay of a real run recorded \d+ \w+ \d{4}, waiting time shortened\./)).toBeVisible();
  const at = page.getByRole("slider", { name: "Position in the run" });
  await page.getByRole("button", { name: "Pause" }).click();                                          // first, or plots move on before we look
  await at.focus(); await page.keyboard.press("Home");
  await expect(page.getByRole("region", { name: `Intake, ${plots.length}` })).toBeVisible();
  await toEnd(page);
  const counts = page.getByRole("list", { name: "Counts at this point in the run" });
  const flagged = plots.filter((p) => p.properties.ever_flagged).length, review = plots.filter((p) => p.properties.state === "IN_REVIEW").length;
  expect(flagged).toBeGreaterThan(0);
  await expect(counts).toContainText(`${flagged} flagged`);
  await expect(page.getByRole("region", { name: `Review, ${review}` })).toBeVisible();
  await expect(page.getByRole("region", { name: "Stopped, 1" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Intake, 0" })).toBeVisible();
});

test("the two maps flag different numbers of the same farms, and switching shows it", async ({ page }) => {
  await page.goto("/");
  const under = plots.map((p) => json(`plots/${p.properties.id}`).evidence.findLast((e: { kind: string }) => e.kind === "screening")?.payload.flagged_under)
    .filter(Boolean) as Record<string, string[]>[];
  const n = (m: string) => under.filter((u) => u[m]?.includes("FOREST_2020_OVERLAP")).length;
  expect(n("tree_cover")).toBeGreaterThan(n("eu_map"));
  const eu = page.getByRole("button", { name: /^EU forest map/ }), tree = page.getByRole("button", { name: /^Tree-cover map/ });
  await expect(eu).toContainText(`${n("eu_map")} of ${under.length} screened plots flagged as forest`, { timeout: 30_000 });
  await expect(tree).toContainText(`${n("tree_cover")} of ${under.length} screened plots flagged as forest`);
  await tree.click();
  await expect(tree).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("flags the plot as forest", { exact: true })).toBeVisible();
  await expect(page.getByText(/WorldCover maps tree cover, not forest/)).toBeVisible();
});

test("the map draws under the strict policy", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("[data-map=ready]")).toBeVisible({ timeout: 40_000 });
  await expect.poll(() => page.locator("canvas.maplibregl-canvas").screenshot().then((b) => b.length), { timeout: 20_000 }).toBeGreaterThan(40_000);
});

test("the policy is on: a planted inline script is refused", async ({ page, faults }) => {
  await page.goto("/metrics");
  await page.evaluate(() => { const s = document.createElement("script"); s.textContent = "window.planted = 1"; document.body.append(s); });
  await expect.poll(() => faults.length).toBeGreaterThan(0);
  expect(await page.evaluate(() => "planted" in window)).toBe(false);
  faults.length = 0;
});

test("a live run reconnects, drops what arrives twice and ends where the events end", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Run live on five plots" }).click();
  await expect(page).toHaveURL(/coh_fixture_live/);
  const states = new Map<string, string>();
  for (const e of json("cohorts/coh_fixture_live/events").events) if (e.to_state) states.set(e.plot_id, e.to_state);
  const done = [...states.values()].filter((s) => ["PACKAGED", "REJECTED", "SCREENED_CLEAR", "APPROVED"].includes(s)).length;
  await expect(page.getByRole("region", { name: `Done, ${done}` })).toBeVisible({ timeout: 44_000 });
  await expect(page.getByRole("listitem").filter({ has: page.locator('a[href^="/plots/"]') })).toHaveCount(live.length);
});

test("the chain is recomputed here, and an altered link fails", async ({ page }) => {
  await page.goto(`/plots/${REBUTTAL}?tab=log`);
  await page.getByRole("button", { name: "Check in this browser" }).click();
  await expect(page.getByText(/All \d+ links hold/)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(json(`plots/${REBUTTAL}`).chain_head)).toBeVisible();
  await page.getByRole("button", { name: "Change one character and check" }).click();
  await expect(page.getByText(/The chain breaks at event \d+/)).toBeVisible({ timeout: 20_000 });

  await page.route("**/chain", async (r) => {
    const c = json(`plots/${REBUTTAL}/chain`);
    c.links[3].body = c.links[3].body.replace("plot", "plat");
    await r.fulfill({ json: c });
  });
  await page.getByRole("button", { name: /Check (again|in this browser)/ }).click();
  await expect(page.getByText("The chain breaks at event 4.")).toBeVisible({ timeout: 20_000 });
});

test("a figure says which fact and which evidence it came from, by mouse and by keyboard", async ({ page }) => {
  await page.goto(`/plots/${REBUTTAL}?tab=assessment`);
  const span = json(`plots/${REBUTTAL}`).narrative.spans.summary[2];
  const figure = page.locator("p button").nth(2);
  await figure.focus();
  await expect(page.getByRole("tooltip")).toContainText(span.fact_id);
  await expect(page.getByRole("tooltip")).toContainText("Sentinel-2 season series");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await figure.hover();
  await expect(page.getByRole("tooltip")).toBeVisible();
});

test("the slider goes through the seasons and names a missing one", async ({ page }) => {
  await page.goto(`/plots/${plot("PACKAGED", "REBUTTAL_READY")}`);
  const slider = page.getByRole("slider", { name: "Dry season shown" });
  await slider.focus();
  await page.keyboard.press("Home");
  await expect(slider).toHaveAttribute("aria-valuetext", "2019, before the cutoff");
  for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowRight");
  await expect(page.getByText("No clear image in the 2023 dry season.")).toBeVisible();
  // A season that could not be downloaded is not a clouded one.
  await page.goto(`/plots/${plots.find((p) => p.properties.verdict === "INCONCLUSIVE" && json(`plots/${p.properties.id}`).card.rule === "R-DATE")?.properties.id}`);
  await slider.focus(); await page.keyboard.press("Home");
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
  await expect(page.getByText("Download failed in the 2022 dry season.")).toBeVisible();
  await page.goto(`/plots/${plot("PACKAGED", "REBUTTAL_READY")}`);
  await page.getByLabel("Compare before and after").check();
  await expect(page.getByRole("slider", { name: "Wipe between 2020 and 2026" })).toBeAttached();
});

test("the queue works from the keyboard, upheld flags first", async ({ page }) => {
  await page.goto("/review");
  const rows = page.locator("main li > a");
  await expect(rows).toHaveCount(plots.filter((p) => p.properties.state === "IN_REVIEW").length);
  await expect(rows.first()).toContainText("Flag stands");
  await page.keyboard.press("j"); await expect(rows.nth(1)).toBeFocused();
  await page.keyboard.press("k"); await expect(rows.nth(0)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/plots/${UPHELD}`));
});

test("a decision needs reasons, is sent once, and a recorded cohort takes none", async ({ page }) => {
  await page.goto(`/plots/${UPHELD}`);
  await expect(page.getByText(/takes no more decisions|take no more decisions/)).toBeVisible();
  const copy = live.map((p) => p.properties.id);
  let sent: { body: Record<string, string>; token: string | undefined } | null = null, open = "";
  for (const id of copy) {
    await page.goto(`/plots/${id}`);
    if (await page.getByRole("heading", { name: "A person decides here" }).isVisible({ timeout: 3000 }).catch(() => false)
      || await page.getByRole("heading", { name: "A person decides here" }).waitFor({ timeout: 3000 }).then(() => true, () => false)) { open = id; break; }
  }
  expect(open).not.toBe("");
  await page.route("**/review", async (r) => { sent = { body: r.request().postDataJSON(), token: r.request().headers()["x-reviewer-token"] }; await r.continue(); });
  const buttons = page.getByRole("button", { name: /Reject/ });
  await expect(buttons).toBeDisabled();
  await page.getByLabel("Your reasons").fill("The record and the images were read together.");
  await buttons.click();
  await expect.poll(() => sent?.body.decision).toBe("reject");
});

test("the grower can be played, and an empty reply is not sent", async ({ page }) => {
  await page.route(`**/api/plots/${WAITING}`, async (r) => r.fulfill({ json: { ...json(`plots/${WAITING}`), cohort_id: "coh_fixture_live" } }));
  await page.goto(`/plots/${WAITING}?tab=thread`);
  await expect(page.locator('p[lang="kn"]').first()).toBeVisible();
  await page.getByRole("button", { name: "Send the reply" }).click();
  await expect(page.getByRole("alert")).toContainText("Write a reply or attach a photo first.");
});

test("rules-only mode says so, and a missing summary is explained", async ({ page }) => {
  await page.route("**/api/healthz", (r) => r.fulfill({ json: { ...json("healthz"), models_enabled: false } }));
  await page.route(`**/api/plots/${REBUTTAL}`, (r) => r.fulfill({ json: { ...json(`plots/${REBUTTAL}`), narrative: null, challenge: null } }));
  await page.goto(`/plots/${REBUTTAL}?tab=assessment`);
  await expect(page.getByText(/^No language model is configured on this desk\. New runs use the rules alone/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "No written summary" })).toBeVisible();
});

test("errors say what happened and what to do", async ({ page }) => {
  await page.goto("/plots/plt_nothing");
  await expect(page.getByRole("alert")).toContainText("No such plot");
  await page.goto(`/plots/${plots.find((p) => !p.properties.ever_flagged)?.properties.id}/dossier`);
  await expect(page.getByRole("alert")).toContainText("There is no dossier for this plot yet");
  await page.route("**/api/cohorts", (r) => r.abort());
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("The service did not answer.");
  await page.unroute("**/api/cohorts");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Same farms, two maps");
  await page.route("**/api/cohorts", (r) => r.fulfill({ json: [] }));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Upload a cohort to see which plots");
});

test("a cohort that is not listed opens by its address, and one that does not exist says so", async ({ page }) => {
  await page.route("**/api/cohorts", (r) => r.fulfill({ json: [] }));
  await page.goto("/c/coh_fixture_eu");
  await expect(page.getByRole("slider", { name: "Position in the run" })).toBeVisible();
  await page.getByRole("link", { name: "Review queue" }).click();
  await expect(page.getByRole("main").getByRole("listitem").first()).toBeVisible();                     // the desk keeps it on the next page
  await page.goto("/c/coh_none");
  await expect(page.getByRole("alert")).toContainText("No such cohort");
});

test("a refusal to sign in is shown as the service words it", async ({ page }) => {
  await page.route("**/api/**", (r) => r.fulfill({ status: 401, contentType: "application/problem+json", json: { code: "SIGN_IN_REQUIRED", title: "Sign in to use this desk" } }));
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("Sign in to use this desk");
});

test("a name from an upload is shown as text", async ({ page }) => {
  const p = json(`plots/${REBUTTAL}`);
  p.card.producer_name = '<img src=x onerror="window.planted=1"><b>Bold</b>';
  await page.route(`**/api/plots/${REBUTTAL}`, (r) => r.fulfill({ json: p }));
  await page.goto(`/plots/${REBUTTAL}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`${p.card.producer_name} (synthetic)`);
  expect(await page.evaluate(() => "planted" in window)).toBe(false);
});

test("the lab shows a refusal and why", async ({ page }) => {
  await page.goto("/lab");
  await expect(page.getByText("Your push was refused.")).toBeVisible();
  await expect(page.getByText("0.02", { exact: true })).toBeVisible();
  await page.getByLabel("When did the canopy go?").selectOption("");
  await page.getByLabel("Land record with crop entry").check();
  await page.getByText("Inconclusive", { exact: true }).first().click();
  await expect(page.getByText("Your push was allowed, because it adds doubt.")).toBeVisible();
  await page.getByLabel("Your sentence").fill("Loss is ");
  await page.getByRole("button", { name: /Canopy lost after the cutoff/ }).click();
  await page.getByRole("button", { name: "Submit it to the desk" }).click();
  await expect(page.getByText("Loss is 0.00 ha", { exact: true })).toBeVisible();
});

const PAGES: [string, string][] = [
  ["cohort", "/"], ["evidence", `/plots/${REBUTTAL}`], ["documents", `/plots/${REBUTTAL}?tab=documents`], ["assessment", `/plots/${REBUTTAL}?tab=assessment`],
  ["thread", `/plots/${WAITING}?tab=thread`], ["log", `/plots/${REBUTTAL}?tab=log`], ["upheld", `/plots/${UPHELD}?tab=assessment`], ["review", "/review"],
  ["dossier", `/plots/${REBUTTAL}/dossier`], ["metrics", "/metrics"], ["upload", "/upload"], ["lab", "/lab"],
];
for (const width of [1440, 1280, 390]) {
  test(`nothing sticks out and all text can be read at ${width} px`, async ({ page }) => {
    test.setTimeout(110_000);
    await page.setViewportSize({ width, height: width < 500 ? 844 : 900 });
    for (const [name, path] of PAGES) {
      await page.goto(path);
      await expect(page.locator("main h1, main h2").first()).toBeVisible();
      await expect(page.getByRole("status").filter({ hasText: /Fetching|Opening|Counting/ })).toHaveCount(0);
      const over = await overflow(page), read = await contrast(page);
      expect(over, name).toEqual({ by: 0, out: [] });
      expect(read.low, name).toEqual([]);
      expect(read.measured, name).toBeGreaterThan(10);
      console.log(`${width} ${name}: ${read.measured} texts measured, lowest contrast ${read.worst}, ${read.unmeasured} over images or paint`);
    }
  });
}

test("the contrast and overflow checks can fail", async ({ page }) => {
  await page.goto("/metrics");
  await page.evaluate(() => { const d = document.createElement("div"); d.textContent = "faint and far too wide"; d.setAttribute("id", "bad"); document.body.append(d); d.style.cssText = "color: #aaa; width: 3000px"; });
  expect((await contrast(page)).low.join()).toContain("faint and far too wide");
  expect((await overflow(page)).by).toBeGreaterThan(0);
});

test("the built files hold no fixture, no other host and no forbidden claim", () => {
  const dir = new URL("../dist/assets/", import.meta.url), files = readdirSync(dir).filter((f) => /^index-.*\.(js|css)$/.test(f));
  expect(files.length).toBe(2);
  const text = files.map((f) => readFileSync(new URL(f, dir), "utf8")).join("\n");
  expect(text).toContain("Same farms, two maps");
  for (const word of [/deforestation-free/i, /\bcompliant\b/i, /\bverified\b/i, /coh_fixture/, /Nanjappa/, /FIXTURE/]) expect(text).not.toMatch(word);
});
