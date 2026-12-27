// The Command Center touchscreen, end to end: real server in demo mode (frozen at 6:30 PM on Sat 28 Nov 2026
// in Kansas City, recorded feeds), real Chromium at the Touch Display 2's 1280x720.
const { default: AxeBuilder } = require("@axe-core/playwright");
const { test, expect } = require("@playwright/test");

const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

test.beforeEach(async ({ page }, info) => {
  // Nothing leaves the machine during tests: images from NASA get a stand-in pixel, anything else external fails.
  await page.route(url => !["localhost", "127.0.0.1"].includes(url.hostname), route =>
    route.request().resourceType() === "image" ? route.fulfill({ body: PIXEL, contentType: "image/png" }) : route.abort());
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  page.on("dialog", d => { info.pageErrors.push("dialog: " + d.message()); d.dismiss(); });
  info.pageErrors = errors;
});

test.afterEach(async ({}, info) => {
  expect(info.pageErrors, "no script errors or dialogs").toEqual([]);
});

async function sky(page, body) {
  // replace /api/sky with a modified copy of the real demo answer
  await page.route("**/api/sky", async route => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: typeof body === "function" ? body(real) : body });
  });
}

test.describe("a screen that does not start", () => {
  test("says so, offers Reload, and loads by itself once the files are back", async ({ page }) => {
    let broken = true;
    await page.route("**/app.js", route => broken ? route.abort() : route.continue());
    await page.clock.install();
    await page.goto("/");
    const boot = page.locator("#boot");
    await expect(boot).toBeVisible();
    await expect(boot).toContainText("starting");
    expect(await page.locator("#boot").evaluate(e => getComputedStyle(e).backgroundColor)).toBe("rgb(6, 16, 30)");   // dark, never white
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe("rgb(255, 255, 255)");
    await expect(page.locator("#bootReload")).toBeHidden();
    await page.clock.runFor(9000);
    await expect(boot).toContainText("taking longer than it should");
    await expect(page.locator("#bootReload")).toBeVisible();
    broken = false;
    await page.locator("#bootReload").click();                           // a grown-up taps Reload
    await expect(page.locator("#home")).toBeVisible();   // the script started
    await expect(boot).toHaveCount(0);
  });

  test("reloads itself after 20 seconds without anyone touching it", async ({ page }) => {
    let broken = true;
    await page.route("**/app.js", route => broken ? route.abort() : route.continue());
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#boot")).toBeVisible();
    broken = false;
    await page.clock.runFor(21000);
    await expect(page.locator("#home")).toBeVisible();   // the script started
    await expect(page.locator("#boot")).toHaveCount(0);
  });

  test("the cover reloads only when the server answers, so it never lands on the browser's error page", async ({ page }) => {
    await page.route("**/app.js", route => route.abort());
    let up = false, pages = 0, probes = 0;
    page.on("request", r => { if (r.url().endsWith("/") && r.resourceType() === "document") pages++; });
    await page.route("**/api/status", route => { probes++; return up ? route.continue() : route.abort(); });
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#boot")).toBeVisible();
    const step = async s => { for (let i = 0; i < s; i++) { await page.clock.runFor(4000); await page.waitForTimeout(150); } };   // a few seconds at a time: each answer sets the next timer
    await step(10);                                                       // 20 s: it asks, the server is down, it asks again every 4 s
    expect(probes).toBeGreaterThanOrEqual(3);
    expect(pages).toBe(1);                                                // and has not reloaded
    up = true;
    await page.unroute("**/app.js");
    await step(2);
    await expect.poll(() => pages).toBe(2);                               // the server answers: now it reloads
    await expect(page.locator("#home")).toBeVisible();
  });

  test("a screen that is still waiting for the server keeps the cover and does not say it is alive", async ({ page }) => {
    const alive = [];
    page.on("request", r => { if (r.url().endsWith("/api/alive")) alive.push(r); });
    await page.route("**/api/status", () => {});                          // never answered
    await page.clock.install();
    await page.goto("/");
    await page.clock.runFor(10000);
    await expect(page.locator("#boot")).toBeVisible();
    await expect(page.locator("#bootReload")).toBeVisible();
    expect(alive.length).toBe(0);
  });

  test("a screen whose stylesheet did not load keeps the cover and does not say it is alive", async ({ page }) => {
    const alive = [];
    page.on("request", r => { if (r.url().endsWith("/api/alive")) alive.push(r); });
    await page.route("**/style.css", route => route.abort());
    await page.clock.install();
    await page.goto("/");
    await page.clock.runFor(10000);
    await expect(page.locator("#boot")).toBeVisible();
    expect(alive.length).toBe(0);
  });

  test("the cover stands upright on the portrait panel, as the screen does, and follows a turned-around screen", async ({ page }) => {
    await page.setViewportSize({ width: 720, height: 1280 });
    await page.route("**/app.js", route => route.abort());
    await page.clock.install();
    await page.goto("/");
    const box = () => page.locator("#bootBox").evaluate(e => { const r = e.getBoundingClientRect(); return { t: e.style.transform, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; });
    expect(await box()).toEqual({ t: "rotate(90deg)", x: 0, y: 0, w: 720, h: 1280 });                // a quarter turn, filling the panel
    await page.evaluate(() => localStorage.setItem("flip", "1"));
    await page.reload();
    expect(await box()).toEqual({ t: "rotate(270deg)", x: 0, y: 0, w: 720, h: 1280 });
    await page.setViewportSize({ width: 1280, height: 720 });
    await expect.poll(box).toEqual({ t: "rotate(180deg)", x: 0, y: 0, w: 1280, h: 720 });
  });

  test("a working screen says it is alive at once and every 30 seconds", async ({ page }) => {
    const alive = [];
    page.on("request", r => { if (r.url().endsWith("/api/alive")) alive.push(r); });
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#boot")).toHaveCount(0);
    await expect.poll(() => alive.length).toBe(1);
    await page.clock.runFor(61000);
    await expect.poll(() => alive.length).toBe(3);
  });
});

test.describe("home", () => {
  test("after an update the screen loads the new release by itself, but only from home", async ({ page }) => {
    let now = "one 1";
    await page.route("**/api/status", async route => {
      const release = now;                              // what the server said when it was asked, however slow the answer
      try {
        const real = await (await route.fetch()).json();
        await route.fulfill({ json: { ...real, release } });
      } catch (e) {}                                    // the reload cut this request off: that is the point
    });
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#featureBig")).toHaveText(/^Moon/);          // started up: it knows its own release
    const aMinute = async () => { const asked = page.waitForResponse("**/api/status"); await page.clock.runFor(61000); await asked; await page.evaluate(() => 0); };
    const marked = () => page.evaluate(() => window.OLD_SCREEN === true);
    await page.evaluate(() => { window.OLD_SCREEN = true; });
    await aMinute();
    expect(await marked(), "same release: no reload").toBe(true);
    now = "two 2";
    await page.evaluate(() => show("grownup"));
    await aMinute();
    expect(await marked(), "not from another screen").toBe(true);
    await page.evaluate(() => show("home"));
    await page.clock.runFor(61000);
    await expect.poll(() => marked().catch(() => true)).toBe(false);        // true while it is between pages
    await expect(page.locator("#home")).toBeVisible();
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("shows the clock, Sky Command and one unlocked power", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
    await expect(page.locator("#featureBig")).toHaveText(/^Moon \d+%$/);
    await expect(page.locator("#featureSub")).toContainText("Waning gibbous");
    await expect(page.locator("#tiles > *")).toHaveCount(12);
    await expect(page.locator("#tiles .tile:not(.locked)")).toHaveCount(1);
    await expect(page.locator("#powers")).toHaveText("POWERS 1/12");
  });

  test("gear chip says what to wear tomorrow (it's after 4 PM)", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("#gearChip")).toBeVisible();
    await expect(page.locator("#gearChip")).toHaveText(/ TOMORROW$/);
  });

  test("the demo clock stays frozen with the server's", async ({ page }) => {
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
    await page.clock.fastForward("02:00:00");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
  });

  test("setup needed", async ({ page }) => {
    await page.route("**/api/sky", r => r.fulfill({ status: 409, json: { error: "setup needed" } }));
    await page.goto("/");
    await expect(page.locator("#featureSub")).toHaveText("A grown-up needs to finish setup");
  });

  test("no forecast hides the gear chip", async ({ page }) => {
    await page.route("**/api/gear", r => r.fulfill({ json: { items: [], headline: "No forecast yet", detail: "" } }));
    await page.goto("/");
    await expect(page.locator("#featureBig")).toHaveText(/Moon/);
    await expect(page.locator("#gearChip")).toBeHidden();
    expect(await page.locator("#gearChip").evaluate(e => getComputedStyle(e).display)).toBe("none");
  });

  test("the stage fits any window, whole and centred, without scrolling", async ({ page }) => {
    for (const [w, h] of [[800, 480], [1024, 768], [1920, 1080], [1280, 720]]) {
      await page.setViewportSize({ width: w, height: h });
      await page.goto("/");
      const box = await page.locator("#stage").boundingBox();
      expect(box.x, `${w}x${h} left`).toBeGreaterThanOrEqual(-1);
      expect(box.y, `${w}x${h} top`).toBeGreaterThanOrEqual(-1);
      expect(box.x + box.width, `${w}x${h} right`).toBeLessThanOrEqual(w + 1);     // nothing cut off on the right
      expect(box.y + box.height, `${w}x${h} bottom`).toBeLessThanOrEqual(h + 1);
      expect(Math.abs(box.x - (w - box.x - box.width)), `${w}x${h} centred`).toBeLessThanOrEqual(2);
      expect(Math.max(box.width / w, box.height / h), `${w}x${h} as big as fits`).toBeGreaterThan(.99);
    }
  });
});

test.describe("Sky Command", () => {
  test("opens from the feature and from the tile, and goes back", async ({ page }) => {
    await page.goto("/");
    await page.locator("#feature").click();
    await expect(page.locator("#sky")).toBeVisible();
    await expect(page.locator("#sky h1")).toHaveText("Sky Command");
    await page.locator("#sky .back").click();
    await expect(page.locator("#home")).toBeVisible();
    await page.locator("#tiles .tile:not(.locked)").click();
    await expect(page.locator("#sky")).toBeVisible();
  });

  test("shows the NASA picture, three stats, coming up, and five moons", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#apod img")).toHaveAttribute("src", /^https:\/\//);
    await expect(page.locator("#apod b")).not.toBeEmpty();
    await expect(page.locator("#skyStats .stat")).toHaveCount(3);
    await expect(page.locator("#skyStats .stat span").nth(0)).toHaveText("SKY AT 8 PM");
    await expect(page.locator("#skyList li")).toHaveCount(3);
    await expect(page.locator("#skyList")).toContainText("Saturn");
    await expect(page.locator("#skyList")).toContainText("Space station");
    const moons = page.locator("#moonItems .moon-day");
    await expect(moons).toHaveCount(5);
    await expect(moons.locator("b")).toHaveText(["Waxing gibbous", "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"]);
    await expect(moons.nth(2)).toHaveClass(/today/);
    await expect(moons.nth(2)).toContainText(/Today · \d+%/);
  });

  test("tapping the picture opens it full screen; Close closes it", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).not.toBeEmpty();
    await page.locator("#apod").click();
    await expect(page.locator("#pop")).toBeVisible();
    await expect(page.locator("#popTitle")).toHaveText("NASA PICTURE OF THE DAY");
    await expect(page.locator("#popBody")).toContainText(/Credit: |From NASA's Astronomy Picture of the Day\./);
    await page.locator("#popClose").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  /* The picture up close, with real touches. A wide test picture (3:1) with a red dot a quarter of the way in, so
     "zooms in where you tapped" can be checked by where the dot ends up. */
  const DOT = `<svg xmlns="http://www.w3.org/2000/svg" width="1800" height="600"><rect width="1800" height="600" fill="#123"/><circle cx="450" cy="300" r="12" fill="red"/></svg>`;
  async function picture(page) {
    await page.route("https://*.nasa.gov/**", r => r.fulfill({ contentType: "image/svg+xml", body: DOT }));
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).toHaveText(/Apollo/);
    await page.locator("#apod").click();
    const img = page.locator(".zoom img");
    await expect.poll(() => img.evaluate(i => i.naturalWidth)).toBe(1800);
    await page.waitForTimeout(350);                                        // the pop-up's own opening animation
    const touch = await page.context().newCDPSession(page);
    const send = (type, ...pts) => touch.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) });
    return {
      tap: async (x, y) => { await send("touchStart", [x, y]); await send("touchEnd"); },
      drag: async (a, b) => { await send("touchStart", a); for (let i = 1; i <= 5; i++) await send("touchMove", [a[0] + (b[0] - a[0]) * i / 5, a[1] + (b[1] - a[1]) * i / 5]); await send("touchEnd"); },
      pinch: async (a, b, a2, b2) => {
        await send("touchStart", a); await send("touchStart", a, b);
        const go = (p, q, i) => [p[0] + (q[0] - p[0]) * i / 8, p[1] + (q[1] - p[1]) * i / 8];
        for (let i = 1; i <= 8; i++) await send("touchMove", go(a, a2, i), go(b, b2, i));
        await send("touchEnd");
      },
      settled: () => page.waitForTimeout(350),                             // the glide of a tap
      // where a spot of the picture (fractions of its size) is on the stage, and how much bigger it is than when opened
      spot: (fx, fy) => page.evaluate(([fx, fy]) => {
        const i = document.querySelector(".zoom img"), m = new DOMMatrix(getComputedStyle(i).transform), w = i.offsetWidth, h = i.offsetHeight;
        const fit = Math.min(w / i.naturalWidth, h / i.naturalHeight), px = (fx - .5) * i.naturalWidth * fit, py = (fy - .5) * i.naturalHeight * fit;
        const r = document.querySelector(".zoom").getBoundingClientRect(), c = toStage(r.left + r.width / 2, r.top + r.height / 2);
        const s = { x: c.x + m.e + px * m.a, y: c.y + m.f + py * m.d };
        return { ...s, k: m.a, sx: FIT.rot === 90 ? FIT.tx - s.y * FIT.s : FIT.tx + s.x * FIT.s, sy: FIT.rot === 90 ? FIT.ty + s.x * FIT.s : FIT.ty + s.y * FIT.s };
      }, [fx, fy]),
    };
  }
  const near = (a, b, by = 3) => { expect(Math.abs(a.sx - b.sx), `x ${a.sx} ${b.sx}`).toBeLessThan(by); expect(Math.abs(a.sy - b.sy), `y ${a.sy} ${b.sy}`).toBeLessThan(by); };

  for (const [panel, size] of [["a wide panel", { width: 1280, height: 720 }], ["a tall panel, turned", { width: 720, height: 1280 }]])
  test.describe(`NASA's picture up close, on ${panel}`, () => {
    test.use({ viewport: size, hasTouch: true });

    test("a tap zooms in on that spot, a drag looks around, a double tap zooms out", async ({ page }) => {
      const t = await picture(page), hint = page.locator("#popHint"), dot = await t.spot(.25, .5);
      await expect(hint).toHaveText("TAP OR PINCH TO ZOOM IN");
      expect(dot.k).toBe(1);
      await t.tap(dot.sx, dot.sy); await t.settled();
      const zoomed = await t.spot(.25, .5);
      expect(zoomed.k).toBeCloseTo(2.5); near(zoomed, dot);                  // the dot stays under the finger
      await expect(hint).toHaveText("DRAG TO LOOK AROUND · DOUBLE-TAP TO ZOOM OUT");
      await expect(page.locator("#popBody .cap")).toBeHidden();

      await t.drag([dot.sx, dot.sy], [dot.sx + 40, dot.sy + 30]);
      const moved = await t.spot(.25, .5);
      near(moved, { sx: zoomed.sx + 40, sy: zoomed.sy + 30 });               // it follows the finger
      expect(moved.k).toBeCloseTo(2.5);
      await page.waitForTimeout(600);
      await t.tap(dot.sx, dot.sy); await page.waitForTimeout(700);
      expect((await t.spot(.25, .5)).k).toBeCloseTo(2.5);                    // one tap alone does nothing: no accidents
      await t.tap(dot.sx, dot.sy); await t.tap(size.width - dot.sx, size.height - dot.sy); await t.settled();
      expect((await t.spot(.25, .5)).k).toBeCloseTo(2.5);                    // two different spots aren't a double tap
      await page.waitForTimeout(600);
      await t.tap(dot.sx, dot.sy); await t.tap(dot.sx, dot.sy); await t.settled();
      const back = await t.spot(.25, .5);
      expect(back.k).toBe(1); near(back, dot);
      await expect(hint).toHaveText("TAP OR PINCH TO ZOOM IN");
      await expect(page.locator("#popBody .cap")).toBeVisible();
      await expect(page.locator("#pop")).toBeVisible();                      // none of it closed the picture
    });

    test("a pinch zooms in and out", async ({ page }) => {
      const t = await picture(page), { sx: cx, sy: cy } = await t.spot(.5, .5);
      await t.pinch([cx - 40, cy], [cx + 40, cy], [cx - 120, cy], [cx + 120, cy]);
      const zoomed = await t.spot(.5, .5);
      expect(zoomed.k).toBeCloseTo(3, 0); near(zoomed, { sx: cx, sy: cy });
      await t.pinch([cx - 20, cy], [cx + 20, cy], [cx - 300, cy], [cx + 300, cy]);
      expect((await t.spot(.5, .5)).k).toBe(6);                              // as far as it goes
      await t.pinch([cx - 200, cy], [cx + 200, cy], [cx - 37, cy], [cx + 37, cy]);
      expect((await t.spot(.5, .5)).k).toBe(1);                              // nearly all the way back counts
      await t.pinch([cx - 40, cy], [cx + 40, cy], [cx - 120, cy], [cx + 120, cy]);
      await t.pinch([cx - 200, cy], [cx + 200, cy], [cx - 10, cy], [cx + 10, cy]);
      expect((await t.spot(.5, .5)).k).toBe(1);
      await expect(page.locator("#popHint")).toHaveText("TAP OR PINCH TO ZOOM IN");
    });
  });

  test.describe("NASA's picture up close, the edges", () => {
    test.use({ hasTouch: true });

    test("a double tap also zooms in, and the picture can't be dragged off the screen", async ({ page }) => {
      const t = await picture(page);
      await t.tap(640, 380); await t.tap(640, 380); await t.settled();
      expect((await t.spot(.5, .5)).k).toBeCloseTo(2.5);                     // a double-tapper isn't zoomed straight back out
      for (let i = 0; i < 5; i++) await t.drag([200, 380], [1100, 380]);
      const box = await page.locator(".zoom").boundingBox(), left = await t.spot(0, .5);
      expect(Math.abs(left.sx - box.x)).toBeLessThan(2);                     // its left edge stops at the frame's
    });

    test("a mouse and a keyboard work too, and the next picture starts zoomed out", async ({ page }) => {
      const t = await picture(page);
      await page.mouse.move(640, 380); await page.mouse.wheel(0, -400);
      await expect.poll(async () => (await t.spot(.5, .5)).k).toBeGreaterThan(1.5);
      await page.mouse.wheel(0, -400);
      await expect.poll(async () => (await t.spot(.5, .5)).k).toBeGreaterThan(4);
      await page.mouse.wheel(0, 2000);
      await expect.poll(async () => (await t.spot(.5, .5)).k).toBe(1);
      const zoom = page.locator(".zoom");
      await zoom.focus(); await page.keyboard.press("Enter"); await t.settled();
      const before = await t.spot(.5, .5); expect(before.k).toBeCloseTo(2.5);
      await expect(zoom).toHaveAttribute("aria-label", /Zoom out$/);
      await page.keyboard.press("ArrowRight"); await t.settled();
      expect((await t.spot(.5, .5)).x).toBeCloseTo(before.x - 120, 0);
      const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
      expect(axe.violations.map(v => v.id)).toEqual([]);
      await page.locator("#popClose").click(); await page.locator("#apod").click();
      expect((await t.spot(.5, .5)).k).toBe(1);
      await expect(page.locator("#popHint")).toHaveText("TAP OR PINCH TO ZOOM IN");
      await expect(zoom).toHaveAttribute("aria-label", /Zoom in$/);
    });
  });

  test("tapping the moons opens a five-week calendar", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
    await page.locator("#moonRow").click();
    await expect(page.locator("#popTitle")).toHaveText("SKY CALENDAR · NOV 15 – DEC 19");
    await expect(page.locator(".cal .dow")).toHaveText(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]);
    const days = page.locator(".cal .d");
    await expect(days).toHaveCount(35);
    await expect(page.locator(".cal .d.today")).toHaveCount(1);
    expect(await days.evaluateAll(d => d.findIndex(x => x.classList.contains("today")))).toBe(13);   // Saturday of week 2
    expect(await page.locator(".cal .d.past").count()).toBe(13);
    const dec14 = days.nth(29);
    await expect(dec14).toContainText("14");
    await expect(dec14.locator(".evs svg:not(.mk)")).toHaveCount(1);
    // sparkles: clear and little evening moonlight. The demo forecast clears on Nov 29 and Dec 1, clouds over Nov 30;
    // Dec 4 on is past the forecast, so the dark-moon nights get an outline sparkle; Nov 28's moon is up all evening
    const mark = i => days.nth(i).evaluate(d => ["best", "cloudy", "maybe"].find(c => d.classList.contains(c)) || "");
    expect(await Promise.all([13, 14, 15, 16, 19].map(mark))).toEqual(["", "best", "cloudy", "best", "maybe"]);
    await expect(days.nth(14).locator(".evs svg.mk.best")).toHaveCount(1);
    await expect(page.locator(".cal-key")).toContainText("Clear and dark: best for stars");

    // tapping a day keeps the calendar open and the bottom row tells about that day
    await days.nth(14).click();
    await expect(page.locator("#pop")).toBeVisible();
    await expect(days.nth(14)).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".cal-day b")).toHaveText("Sunday, November 29");
    await expect(page.locator(".cal-day span")).toContainText(/% lit, getting smaller$/);
    await expect(page.locator(".cal-day")).toContainText("Best night for stars: clear, little moonlight");
    await expect(page.locator(".cal-key")).toHaveCount(0);
    await dec14.click();                                              // Geminids
    await expect(page.locator(".cal-day b")).toHaveText("Monday, December 14");
    await expect(page.locator(".cal-day")).toContainText("Geminids meteors peak");
    await expect(page.locator(".cal .d[aria-pressed=true]")).toHaveCount(1);
    await days.nth(13).click();
    await expect(page.locator(".cal-day b")).toHaveText("Today, Saturday, November 28");
    await days.nth(13).click();                                       // the same day again: back to what the marks mean
    await expect(page.locator(".cal-key")).toBeVisible();
    await page.locator(".cal .dow").first().click();                  // a tap elsewhere doesn't close it
    await expect(page.locator("#pop")).toBeVisible();
    await page.locator("#popClose").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  test("feed text is shown as text, never run as code", async ({ page }) => {
    await sky(page, s => ({
      ...s,
      apod: { ...s.apod, title: '<img src=x onerror="window.__pwned=1">Evil', url: 'https://x.test/a.jpg" onerror="window.__pwned=2',
              hdurl: "javascript:window.__pwned=3", explanation: "<script>window.__pwned=4</script>Hi. There.", credit: "<b>Bold</b>" },
      launches: [{ ...s.launches[0], country: "US", where: '<img src=x onerror="window.__pwned=5">Pad, FL' }],
      planets: [{ ...s.planets[0], name: '<svg onload="window.__pwned=6">' }],
    }));
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).toHaveText('<img src=x onerror="window.__pwned=1">Evil');
    await expect(page.locator("#apod img")).toHaveCount(0);           // the poisoned URL isn't used at all
    await expect(page.locator("#skyList")).toContainText("<img src=x");
    await page.locator("#apod").click();
    await expect(page.locator("#popBody")).toContainText("<b>Bold</b>");
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => window.__pwned)).toBeUndefined();
    expect(await page.locator("#sky img[src='x'], #sky script, #sky svg[onload]").count()).toBe(0);
  });

  test("a launch with no pad and empty lists don't break the screen", async ({ page }) => {
    await sky(page, s => ({ ...s, launches: [{ ...s.launches[0], where: null, country: "US" }], planets: [], iss: [], meteors: [] }));
    await page.goto("/#sky");
    await expect(page.locator("#skyList li")).toHaveCount(1);
    await expect(page.locator("#skyList li")).toHaveText(/^Rocket launch: \w{3} \d+:\d\d [AP]M$/);
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
  });

  test("no NASA picture today", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: null }));
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).toHaveText("Today's picture hasn't arrived yet");
    await page.locator("#apod").click();
    await expect(page.locator("#popBody")).toContainText("Today's picture isn't here yet");
    await page.locator("#pop").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  test("a video day shows the title without an image", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: { ...s.apod, media_type: "other", url: "https://www.youtube.com/embed/x" } }));
    await page.goto("/#sky");
    await expect(page.locator("#apod img")).toHaveCount(0);
    await expect(page.locator("#apod b")).toHaveText(/\S/);
  });

  test("after 8 PM the tonight tile says now", async ({ page }) => {
    await sky(page, s => ({ ...s, tonight: { ...s.tonight, at: "now" } }));
    await page.goto("/#sky");
    await expect(page.locator("#skyStats .stat span").nth(0)).toHaveText("SKY NOW");
  });

  test("feeds down: every tile shows a dash, nothing breaks", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: null, launches: [], iss: [], sun_activity: { kp: null, aurora: null },
                            tonight: { at: "8 PM", sky: null, temp_f: null, gear: [] } }));
    await page.goto("/#sky");
    await expect(page.locator("#skyStats .stat b")).toHaveText(["--", "--", "--"]);
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
  });

  test("the calendar can't open when its data fails", async ({ page }) => {
    await page.route("**/api/calendar", r => r.fulfill({ status: 500, json: { error: "x" } }));
    await page.goto("/#sky");
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
    await page.locator("#moonRow").click();
    await expect(page.locator("#pop")).toBeHidden();
  });
});

test.describe("bedside alarm", () => {
  function alarmSequence(page, modes) {
    let i = 0;
    return page.route("**/api/alarm", r => {
      const m = modes[Math.min(i++, modes.length - 1)];
      r.fulfill({ json: { alarm: "07:00", next: null, glow_minutes: 10, date: "2026-11-30", ...m } });
    });
  }

  test("glow brightens, then rings, then Silence leads back home", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "glow", progress: 0.2 }, { mode: "glow", progress: 0.9 }, { mode: "ring", progress: 1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ json: { mode: "night", progress: 0 } }));
    await page.goto("/");
    await expect(page.locator("#bedside")).toBeVisible();
    await expect(page.locator("#bedSub")).toHaveText("WAKING UP · ALARM 07:00");
    const dim = await page.locator("#bedside").evaluate(e => e.style.backgroundColor);
    await page.clock.runFor(5000);
    await expect.poll(() => page.locator("#bedside").evaluate(e => e.style.backgroundColor)).not.toBe(dim);
    await page.clock.runFor(5000);
    await expect(page.locator("#ring")).toBeVisible();
    await expect(page.locator("#bedClock")).toBeHidden();
    const [req] = await Promise.all([page.waitForRequest("**/api/alarm/silence"), page.locator("#silence").click()]);
    expect(req.method()).toBe("POST");
    await expect(page.locator("#ring")).toBeHidden();
    await expect(page.locator("#bedSub")).toHaveText("GOOD MORNING · TAP FOR COMMAND CENTER");
    await expect(page.locator("#wakeGear")).toBeVisible();
    await expect(page.locator("#wakeGear b")).toHaveText(/^Gear up: /);
    await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
    await expect(page.locator("#home")).toBeVisible();
  });

  test("a ring nobody silences ends, and tomorrow's glow shows the clock again", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "ring", progress: 1 }, { mode: "night", progress: 0 }, { mode: "glow", progress: 0.1 }]);
    await page.goto("/");
    await expect(page.locator("#ring")).toBeVisible();
    await page.clock.runFor(5000);
    await expect(page.locator("#home")).toBeVisible();
    await page.clock.runFor(60000);                    // at night it looks once a minute
    await expect(page.locator("#bedside")).toBeVisible();
    await expect(page.locator("#ring")).toBeHidden();
    await expect(page.locator("#bedClock")).toBeVisible();
  });

  test("the wake-up sound starts barely there and comes louder and more often with the glow, then louder still", async ({ page }) => {
    await page.addInitScript(() => {                 // a stand-in for the speaker that writes down every note
      window.NOTES = [];
      class Param { constructor() { this.peak = 0; } setValueAtTime(v) { this.peak = Math.max(this.peak, v); } exponentialRampToValueAtTime(v) { this.peak = Math.max(this.peak, v); } }
      class Osc { constructor() { this.frequency = new Param(); } connect(g) { this.g = g; return g; } start() { NOTES.push({ at: Date.now(), hz: this.frequency.peak, vol: this.g.gain.peak }); } stop() {} }
      window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createOscillator() { return new Osc(); } createGain() { return { gain: new Param(), connect: n => n }; } resume() {} };
    });
    await page.clock.install();
    const modes = [...Array(24).keys()].map(k => ({ mode: "glow", progress: k / 24 })).concat(Array(20).fill({ mode: "ring", progress: 1 }));
    await alarmSequence(page, modes.map(m => ({ ...m, sound: "chimes" })));
    await page.goto("/");
    await expect(page.locator("#bedside")).toBeVisible();
    for (let i = 0; i < 44; i++) await page.clock.runFor(5000);
    const notes = await page.evaluate(() => NOTES);
    const sounds = [];                                 // the notes of one sound all start together
    for (const n of notes) {                         // (the test clock runs on in real time, so "together" is within 50 ms)
      if (!sounds.length || n.at - sounds.at(-1).at > 50) sounds.push({ at: n.at, vol: 0, hz: [] });
      sounds.at(-1).vol = Math.max(sounds.at(-1).vol, n.vol); sounds.at(-1).hz.push(n.hz);
    }
    expect(sounds.every(x => x.hz.every(hz => hz >= 520 && hz <= 1050))).toBe(true);      // chimes, as picked
    const t0 = sounds[0].at, glow = sounds.filter(x => x.at - t0 < 120000), ring = sounds.filter(x => x.at - t0 >= 120000);
    expect(glow.length).toBeGreaterThan(4); expect(ring.length).toBeGreaterThan(4);
    expect(glow[0].vol).toBeLessThan(.02);                                                 // barely there
    for (let i = 1; i < glow.length; i++) expect(glow[i].vol).toBeGreaterThan(glow[i - 1].vol);
    const gaps = glow.slice(1).map((x, i) => x.at - glow[i].at);
    expect(gaps.at(-1)).toBeLessThan(gaps[0]);                                             // and more often
    expect(Math.min(...ring.map(x => x.vol))).toBeGreaterThan(Math.max(...glow.map(x => x.vol)));
    expect(ring.at(-1).vol).toBeGreaterThan(ring[0].vol);
    expect(Math.max(...ring.map(x => x.vol))).toBeLessThanOrEqual(.45);
  });

  function recordingSpeaker(page) {      // a stand-in that writes down which recordings play, and how loud
    return page.addInitScript(() => {
      window.SOURCES = []; window.NOTES = [];
      class Param { constructor() { this.value = 0; this.ramps = []; } setValueAtTime() {} exponentialRampToValueAtTime() {} linearRampToValueAtTime(v) { this.ramps.push(v); this.value = v; } }
      window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createGain() { return { gain: new Param(), connect: n => n }; }
        createBufferSource() { return { connect(g) { this.g = g; return g; }, start(at, from) { this.from = from; this.first = this.g.gain.value; SOURCES.push(this); }, stop() { this.stopped = true; } }; }
        createOscillator() { return { frequency: new Param(), connect: g => g, start() { NOTES.push(1); }, stop() {} }; }
        decodeAudioData() { return Promise.resolve({ duration: 90 }); } resume() {} close() {} };
    });
  }

  test("a recording loops from barely there, grows louder, and stops when silenced", async ({ page }) => {
    await recordingSpeaker(page);
    await page.clock.install();
    const modes = [...Array(8).keys()].map(k => ({ mode: "glow", progress: k / 8 })).concat(Array(8).fill({ mode: "ring", progress: 1 }), Array(4).fill({ mode: "night", progress: 0 }));
    await alarmSequence(page, modes.map(m => ({ ...m, sound: "aria" })));
    await page.goto("/");
    await expect(page.locator("#bedside")).toBeVisible();
    await expect.poll(() => page.evaluate(() => SOURCES.length)).toBe(1);
    for (let i = 0; i < 15; i++) await page.clock.runFor(5000);
    const playing = await page.evaluate(() => SOURCES.map(s => ({ loop: s.loop, first: s.first, ramps: s.g.gain.ramps, stopped: !!s.stopped })));
    expect(playing.length, "one recording, carried on: never restarted over itself").toBe(1);
    expect(playing[0].loop).toBe(true);
    expect(playing[0].first).toBeLessThan(.05);
    expect(playing[0].ramps).toEqual([...playing[0].ramps].sort((a, b) => a - b));       // only ever louder
    expect(playing[0].ramps.at(-1)).toBe(.3);                                            // 40 s of ringing: second step
    for (let i = 0; i < 5; i++) await page.clock.runFor(5000);
    expect(await page.evaluate(() => SOURCES[0].stopped)).toBe(true);
    expect(await page.evaluate(() => NOTES.length), "no made notes over the recording").toBe(0);
  });

  test("ringing starts at a fifth, adds a tenth every 30 seconds, is full after four minutes and keeps repeating", async ({ page }) => {
    await recordingSpeaker(page);
    await page.clock.install();
    await alarmSequence(page, Array(90).fill({ mode: "ring", progress: 1, id: 1, sound: "reveille" }));
    await page.goto("/");
    await expect.poll(() => page.evaluate(() => SOURCES.length)).toBe(1);
    const level = () => page.evaluate(() => SOURCES.at(-1).g.gain.value);
    const playing = () => page.evaluate(() => [SOURCES.at(-1).loop, !!SOURCES.at(-1).stopped]);
    expect(await level()).toBe(.2);
    let at = 0;
    for (const [seconds, want] of [[20, .2], [40, .3], [70, .4], [130, .6], [220, .9], [250, 1], [330, 1]]) {
      for (; at < seconds; at += 5) await page.clock.runFor(5000);
      expect(await level(), `after ${seconds} seconds`).toBe(want);
      expect(await playing()).toEqual([true, false]);
    }
  });

  test("a recording that can't load falls back to made notes: an alarm is never silent", async ({ page }) => {
    await recordingSpeaker(page);
    await page.route("**/sounds/*.mp3", r => r.fulfill({ status: 404 }));
    await page.clock.install();
    await alarmSequence(page, Array(4).fill({ mode: "ring", progress: 1, sound: "march" }));
    await page.goto("/");
    await expect(page.locator("#ring")).toBeVisible();
    for (let i = 0; i < 3; i++) await page.clock.runFor(5000);
    expect(await page.evaluate(() => NOTES.length)).toBeGreaterThan(0);
    expect(await page.evaluate(() => SOURCES.length)).toBe(0);
  });

  test("when the next alarm takes over, the first one's recording stops", async ({ page }) => {
    await recordingSpeaker(page);
    await page.clock.install();
    await alarmSequence(page, Array(3).fill({ mode: "ring", progress: 1, id: 1, sound: "birds" })
      .concat(Array(3).fill({ mode: "ring", progress: 1, id: 2, sound: "beeper" })));
    await page.goto("/");
    await expect.poll(() => page.evaluate(() => SOURCES.length)).toBe(1);
    for (let i = 0; i < 5; i++) await page.clock.runFor(5000);
    expect(await page.evaluate(() => [SOURCES.length, SOURCES[0].stopped, NOTES.length > 0])).toEqual([1, true, true]);
  });

  test("a recording stops by itself if Command Center stops answering", async ({ page }) => {
    await recordingSpeaker(page);
    await page.clock.install();
    let asked = 0;
    await page.route("**/api/alarm", r => ++asked <= 2
      ? r.fulfill({ json: { mode: "ring", progress: 1, id: 1, date: "2026-11-28", alarm: "6:30", sound: "aria", next: null, wakes: null } })
      : r.fulfill({ status: 500, json: {} }));
    await page.goto("/");
    await expect.poll(() => page.evaluate(() => SOURCES.length)).toBe(1);
    for (let i = 0; i < 12; i++) await page.clock.runFor(5000);
    expect(await page.evaluate(() => !!SOURCES[0].stopped), "a short hiccup doesn't silence an alarm").toBe(false);
    for (let i = 0; i < 18; i++) await page.clock.runFor(5000);
    await expect.poll(() => page.evaluate(() => !!SOURCES[0].stopped)).toBe(true);
  });

  test("every recording ships with the app and decodes", async ({ page }) => {
    await page.goto("/");
    const seconds = await page.evaluate(async () => {
      const ctx = new OfflineAudioContext(1, 1, 44100), out = {};
      for (const [name, url] of Object.entries(SONGS)) out[name] = Math.round((await ctx.decodeAudioData(await (await fetch(url)).arrayBuffer())).duration);
      return out;
    });
    expect(seconds).toEqual({ birds: 90, reveille: 25, morning: 90, aria: 90, march: 90 });
  });

  test("a second alarm ringing straight after the first starts soft again", async ({ page }) => {
    await page.addInitScript(() => {
      window.NOTES = [];
      class Param { constructor() { this.peak = 0; } setValueAtTime(v) { this.peak = Math.max(this.peak, v); } exponentialRampToValueAtTime(v) { this.peak = Math.max(this.peak, v); } }
      class Osc { constructor() { this.frequency = new Param(); } connect(g) { this.g = g; return g; } start() { NOTES.push({ at: Date.now(), vol: this.g.gain.peak }); } stop() {} }
      window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createOscillator() { return new Osc(); } createGain() { return { gain: new Param(), connect: n => n }; } resume() {} };
    });
    await page.clock.install();
    await alarmSequence(page, Array(20).fill({ mode: "ring", progress: 1, id: 1 }).concat(Array(3).fill({ mode: "ring", progress: 1, id: 2 })));
    await page.goto("/");
    for (let i = 0; i < 23; i++) await page.clock.runFor(5000);
    const vols = [];                                   // one volume per sound: notes within 50 ms of each other
    let last = -1e9;
    for (const n of await page.evaluate(() => NOTES)) { if (n.at - last > 50) vols.push(n.vol); else vols[vols.length - 1] = Math.max(vols.at(-1), n.vol); last = n.at; }
    const loudest = Math.max(...vols.slice(0, -3));
    expect(loudest).toBeGreaterThan(.17);                                // well risen from the first step (0.09)
    expect(Math.min(...vols.slice(-3))).toBeLessThan(.1);                               // the second alarm, from soft
  });

  test("the first sound after a quiet spell opens fresh audio, so a speaker switched on since is used", async ({ page }) => {
    await page.addInitScript(() => {
      window.OPENED = 0; window.CLOSED = 0;
      class Param { setValueAtTime() {} exponentialRampToValueAtTime() {} set value(v) {} }
      class Osc { constructor() { this.frequency = new Param(); } connect(g) { return g; } start() {} stop() {} }
      window.AudioContext = class { constructor() { OPENED++; this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createOscillator() { return new Osc(); } createGain() { return { gain: new Param(), connect: n => n }; } resume() {} close() { CLOSED++; } };
    });
    await page.clock.install();
    await page.goto("/");
    const count = () => page.evaluate(() => [OPENED, CLOSED]);
    await page.evaluate(() => playSound("chimes", .1));
    expect(await count()).toEqual([1, 0]);
    await page.clock.fastForward(30000);
    await page.evaluate(() => playSound("chimes", .1));
    expect(await count(), "within two minutes: the same audio").toEqual([1, 0]);
    await page.evaluate(() => playSound("chimes", .1, true));
    await page.clock.fastForward(3 * 60000);
    await page.evaluate(() => playSound("birds", .1, true));
    expect(await count(), "a preview never starts a new one").toEqual([1, 0]);
    await page.evaluate(() => playSound("chimes", .1));
    expect(await count(), "after a quiet spell: the old one closed, a new one opened").toEqual([2, 1]);
    for (let i = 0; i < 5; i++) { await page.clock.fastForward(40000); await page.evaluate(() => playSound("chimes", .1)); }
    expect(await count(), "sounds every 40 seconds for over three minutes: opened afresh once more, so a speaker that came up mid-alarm is used").toEqual([3, 2]);
  });

  test("at night it asks rarely, and wakes right when the glow is due", async ({ page }) => {
    await page.clock.install();
    const frozen = new Date(require("fs").readFileSync("apps/demo-data/now.txt", "utf8").trim());
    const wakes = new Date(frozen.getTime() + 20000).toISOString();
    let asked = 0;
    await page.route("**/api/alarm", r => {
      asked++;
      r.fulfill({ json: asked === 1 ? { alarm: "07:00", next: null, glow_minutes: 10, mode: "night", progress: 0, wakes }
                                    : { alarm: "07:00", next: null, glow_minutes: 10, mode: "glow", progress: 0, date: "2026-11-28" } });
    });
    await page.goto("/");
    await expect.poll(() => asked).toBe(1);
    await page.clock.runFor(15000);
    expect(asked).toBe(1);                                                // nothing to do yet: no asking
    await page.clock.runFor(6000);
    await expect.poll(() => asked).toBe(2);                               // right at the glow
    await expect(page.locator("#bedside")).toBeVisible();
  });

  test("at night the screen is left alone", async ({ page }) => {
    await page.goto("/#sky");
    await page.waitForTimeout(500);
    await expect(page.locator("#sky")).toBeVisible();
  });

  test("Silence reaches the real server and isn't refused by its guard", async ({ page }) => {
    // the demo server is at 6:30 PM, so silencing does nothing there; this proves the browser's request is accepted
    await alarmSequence(page, [{ mode: "ring", progress: 1 }]);
    await page.goto("/");
    const [res] = await Promise.all([page.waitForResponse("**/api/alarm/silence"), page.locator("#silence").click()]);
    expect(res.status()).toBe(200);
  });

  test("if silencing fails, it keeps ringing and says so", async ({ page }) => {
    await alarmSequence(page, [{ mode: "ring", progress: 1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ status: 500, json: { error: "x" } }));
    await page.goto("/");
    await page.locator("#silence").click();
    await expect(page.locator("#ring")).toBeVisible();
    await expect(page.locator("#ringText")).toHaveText("Couldn't silence. Tap again!");
  });

  test("yesterday's wake-up report is gone when the next glow starts", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "ring", progress: 1 }, { mode: "night", progress: 0 }, { mode: "glow", progress: 0.1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ json: { mode: "night", progress: 0 } }));
    await page.goto("/");
    await page.locator("#silence").click();
    await expect(page.locator("#wakeGear")).toBeVisible();
    await page.clock.runFor(70000);                    // nobody taps; the next alarm's glow begins
    await expect(page.locator("#bedSub")).toHaveText("WAKING UP · ALARM 07:00");
    await expect(page.locator("#wakeGear")).toBeHidden();
    await expect(page.locator("#ringText")).toHaveText("Rise and shine!");
  });

  test("a failed forecast refresh drops the old advice", async ({ page }) => {
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#gearChip")).toBeVisible();
    await page.route("**/api/gear", r => r.fulfill({ status: 500, json: {} }));
    const [res] = await Promise.all([page.waitForResponse("**/api/gear"), page.clock.fastForward("30:01")]);   // refreshes every 30 min
    expect(res.status()).toBe(500);
    await expect(page.locator("#gearChip")).toBeHidden();
    expect(await page.locator("#wakeGear").innerHTML()).toBe("");
  });
});

test.describe("server guard", () => {
  test("another site can't silence the alarm", async ({ request }) => {
    const r = await request.post("/api/alarm/silence", { headers: { Origin: "https://evil.test" } });
    expect(r.status()).toBe(403);
  });

  test("a rebound hostname can't read the family's location", async ({ request }) => {
    const r = await request.get("/api/sky", { headers: { Host: "evil.test" } });
    expect(r.status()).toBe(403);
  });
});


// The Touch Display 2 is a portrait panel (720x1280). Command Center stands its landscape picture upright on it,
// and a grown-up can turn it half way round for a panel mounted the other way up.
test.describe("the portrait panel", () => {
  test.use({ viewport: { width: 720, height: 1280 }, hasTouch: true });

  const box = (page, sel) => page.locator(sel).boundingBox();
  const stageAt = (page, x, y) => page.evaluate(([x, y]) => toStage(x, y), [x, y]);

  test("the picture fills the panel, turned a quarter so its top edge is on the right", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("#featureBig")).toHaveText(/^Moon/);
    const st = await box(page, "#stage"), bar = await box(page, "#home .bar");
    expect([st.x, st.y, st.width, st.height].map(Math.round)).toEqual([0, 0, 720, 1280]);
    expect(bar.x + bar.width, "the top bar runs down the right-hand edge").toBeGreaterThan(690);
    expect(bar.height).toBeGreaterThan(bar.width * 5);
    expect((await box(page, "#clock")).y, "the clock, first on the bar, is at the top of the panel").toBeLessThan(40);
  });

  test("a screen position maps back to the stage, both ways up", async ({ page }) => {
    await page.goto("/");
    const near = (got, want) => { expect(got.x).toBeCloseTo(want[0], 0); expect(got.y).toBeCloseTo(want[1], 0); };
    near(await stageAt(page, 720, 0), [0, 0]);              // the stage's top-left corner is the panel's top-right
    near(await stageAt(page, 720, 1280), [1280, 0]);        // its top-right corner is the panel's bottom-right
    near(await stageAt(page, 0, 1280), [1280, 720]);
    near(await stageAt(page, 360, 640), [640, 360]);
    await page.evaluate(() => setFlip(true));
    near(await stageAt(page, 0, 1280), [0, 0]);              // half way round: the top-left corner is the bottom-left
    near(await stageAt(page, 720, 0), [1280, 720]);
    near(await stageAt(page, 360, 640), [640, 360]);
  });

  test("a tap lands on what is drawn there, both ways up", async ({ page }) => {
    await page.goto("/");
    for (const flip of [false, true]) {
      await page.evaluate(f => setFlip(f), flip);
      const b = await box(page, "#feature");
      await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
      await expect(page.locator("#sky")).toBeVisible();
      const back = await box(page, "#sky .back");
      await page.touchscreen.tap(back.x + back.width / 2, back.y + back.height / 2);
      await expect(page.locator("#home")).toBeVisible();
    }
  });

  test("dragging the alarm wheel up the picture moves it forward, in both turns", async ({ page }) => {
    await page.goto("/#alarmset");
    await expect(page.locator("#alarmset")).toBeVisible();
    const hour = () => page.locator("#alHour").getAttribute("aria-valuenow").then(Number);
    // where a point on the 1280x720 stage is on the panel
    const onPanel = (x, y) => page.evaluate(([x, y]) => {
      const a = FIT.rot * Math.PI / 180;
      return { x: FIT.tx + FIT.s * (x * Math.cos(a) - y * Math.sin(a)), y: FIT.ty + FIT.s * (x * Math.sin(a) + y * Math.cos(a)) };
    }, [x, y]);
    for (const flip of [false, true]) {
      await page.evaluate(f => setFlip(f), flip);
      const b = await page.locator("#alHour").evaluate(e => { const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
      const c = await page.evaluate(([x, y]) => toStage(x, y), b);
      const before = await hour();
      const from = await onPanel(c.x, c.y), to = await onPanel(c.x, c.y - 192);      // two numbers' worth up the stage
      await page.mouse.move(from.x, from.y);
      await page.mouse.down();
      for (let i = 1; i <= 10; i++) await page.mouse.move(from.x + (to.x - from.x) * i / 10, from.y + (to.y - from.y) * i / 10);
      for (let i = 0; i < 6; i++) { await page.mouse.move(to.x, to.y); await page.waitForTimeout(40); }     // let go slowly: no flick
      await page.mouse.up();
      await expect.poll(async () => ((await hour()) - before + 12) % 12, `flip=${flip}`).toBe(2);
    }
  });
});
