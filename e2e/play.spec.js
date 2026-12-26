// Setup, the alarm screen, levels, the logbook and the grown-up screens, end to end. These change state, so they
// run one at a time against their own demo server (frozen at 6:30 PM on Sat 28 Nov 2026 in Kansas City),
// which is reset before each test. The demo grown-up PIN is 1234.
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;
const { tidy, problems } = require("./tidy");

test.describe.configure({ mode: "serial" });
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

test.beforeEach(async ({ page, request }, info) => {
  await request.post("/api/demo/reset", { data: { configured: true } });
  await page.route(url => !["localhost", "127.0.0.1"].includes(url.hostname), route =>
    route.request().resourceType() === "image" ? route.fulfill({ body: PIXEL, contentType: "image/png" }) : route.abort());
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  info.pageErrors = errors;
});
test.afterEach(async ({}, info) => { expect(info.pageErrors, "no script errors").toEqual([]); });

async function accessible(page) {
  const { violations } = await new AxeBuilder({ page }).include("#stage").withTags(["wcag2a", "wcag2aa"]).analyze();
  const serious = violations.filter(v => ["serious", "critical"].includes(v.impact));
  expect(serious.map(v => `${v.id}: ${v.nodes.length} × ${v.nodes[0].target}`)).toEqual([]);
}
const mark = (request, task) => request.post("/api/grownup", { data: { pin: "1234", do: "mark", task } });
async function level1Done(request) { for (const t of ["m01-l1-alarm", "m01-l1-tour"]) await mark(request, t); }
// a real page load every time, even when only the #part changes, so the screen reads fresh state from the server
async function open(page, hash = "") { await page.goto("about:blank"); await page.goto("/" + (hash ? "#" + hash : "")); }
async function keys(page, digits) { for (const d of digits) await page.locator(`#keypad [data-key="${d}"]`).click(); }

test("first start goes straight to grown-up setup, and setup works with the on-screen keypad", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: false } });
  await open(page);
  await expect(page.locator("#setup")).toBeVisible();
  await expect(page.locator("#setupCancel")).toBeHidden();               // nothing to go back to yet
  await accessible(page);
  await keys(page, "00000");
  await page.locator("#keypad [data-key=next]").click();
  await keys(page, "2468");
  await page.locator("[data-zone='America/Chicago']").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#setupMsg")).toHaveText("Command Center doesn't know ZIP 00000. Check it, or try a nearby ZIP.");
  await page.locator("[data-field=zip]").click();
  for (let i = 0; i < 5; i++) await page.locator("#keypad [data-key=back]").click();
  await keys(page, "64105");
  await page.locator("[data-out='0'][data-d='15']").click();             // the bus is 15 minutes later
  await page.locator("[data-runs=cold]").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator("#featureBig")).toHaveText(/^Moon \d+%$/);
  const f = await (await request.post("/api/grownup", { data: { pin: "2468", do: "settings" } })).json();
  expect([f.zip, f.runs, f.outside_times[0], f.has_pin]).toEqual(["64105", "cold", "07:45", true]);
});

test("changing setup later goes through the grown-up PIN, and only then shows the ZIP", async ({ page }) => {
  await open(page, "setup");
  await expect(page.locator("#grownup")).toBeVisible();
  await expect(page.locator("#guGateMsg")).toHaveText("Enter the grown-up PIN to change setup.");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.locator("#guSetup").click();
  await expect(page.locator("#setup")).toBeVisible();
  await expect(page.locator("[data-field=zip] b")).toHaveText("64105");
  await page.locator("[data-runs=warm]").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#home")).toBeVisible();
});

// a slow drag (no flick): hold still at the end so the wheel stops where the finger did
async function drag(page, from, to) {
  await page.mouse.move(from.x, from.y); await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(from.x + (to.x - from.x) * i / 12, from.y + (to.y - from.y) * i / 12);
  for (let i = 0; i < 6; i++) { await page.waitForTimeout(20); await page.mouse.move(to.x, to.y); }
  await page.mouse.up();
}
const middle = async loc => { const b = await loc.boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
// the sunrise glow slider: touch where that many minutes sits
async function glow(page, mins) { const b = await page.locator("#alGlow").boundingBox(); await page.mouse.click(b.x + 34 + mins / 30 * (b.width - 68), b.y + b.height / 2); }

test("alarms: swipe the time, slide across the days, up to five each on or off, saved as you go", async ({ page, request }) => {
  await open(page);
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 7:00 AM");
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alarmset")).toBeVisible();
  await accessible(page); await tidy(page, "the alarm screen");
  const hour = page.locator("#alHour"), min = page.locator("#alMin");
  await expect(hour).toHaveAttribute("aria-valuetext", "7");
  const h = await middle(hour);
  await drag(page, h, { x: h.x, y: h.y + 96 });                                  // pull the hour wheel down one: 6
  await expect(hour).toHaveAttribute("aria-valuetext", "6");
  const m = await middle(min);
  await page.mouse.click(m.x, m.y + 96);                                          // tap the number under the minutes
  await expect(min).toHaveAttribute("aria-valuetext", "05");
  await drag(page, m, { x: m.x, y: m.y - 4 * 96 });                              // push it up four: 25
  await expect(min).toHaveAttribute("aria-valuetext", "25");
  await min.focus();
  for (const want of ["30", "35", "40", "45"]) { await page.keyboard.press("ArrowUp"); await expect(min).toHaveAttribute("aria-valuetext", want); }
  await expect(page.locator("#alMsg")).toHaveText("Saved");                     // nobody pressed Save
  await expect(page.locator("#alState")).toHaveText("Rings Mon 6:45 AM");
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 6:45 AM");

  await drag(page, await middle(page.locator("[data-day=fri]")), await middle(page.locator("[data-day=sun]")));   // Fri is on: slide turns off
  await expect(page.locator("#alDays [aria-pressed=true]")).toHaveText(["Mon", "Tue", "Wed", "Thu"]);
  await expect(page.locator(".slot").first()).toContainText("MON–THU");

  await page.locator("#alNew").click();                                           // late-start Fridays
  await expect(page.locator("#alState")).toHaveText("On, but no days picked");
  await page.locator("[data-day=fri]").click();
  const ampm = page.locator("#alAmpm"), ap = await middle(ampm);                  // AM/PM slides like the numbers
  await drag(page, ap, { x: ap.x, y: ap.y - 96 });
  await expect(ampm).toHaveAttribute("aria-valuetext", "PM");
  await drag(page, ap, { x: ap.x, y: ap.y - 2 * 96 });                            // nothing past PM
  await expect(ampm).toHaveAttribute("aria-valuetext", "PM");
  await page.mouse.click(ap.x, ap.y - 96);                                         // tap the one above
  await expect(ampm).toHaveAttribute("aria-valuetext", "AM");
  await hour.focus(); await page.keyboard.press("ArrowUp"); await expect(hour).toHaveAttribute("aria-valuetext", "8");
  await page.locator("[data-sound=morse]").click();
  const bar = await page.locator("#alGlow").boundingBox();                         // drag the glow from off to 20
  await drag(page, { x: bar.x + 34, y: bar.y + 30 }, { x: bar.x + 34 + 2 / 3 * (bar.width - 68), y: bar.y + 30 });
  await expect(page.locator("#alGlow")).toHaveAttribute("aria-valuenow", "20");
  await expect(page.locator("#glowSays")).toHaveText("20");                      // the number rides in the handle
  await glow(page, 0);
  await expect(page.locator("#alGlow")).toHaveAttribute("aria-valuetext", "off");
  await page.locator("#alGlow").focus(); await page.keyboard.press("ArrowRight");
  await expect(page.locator("#glowSays")).toHaveText("5");
  await glow(page, 20);
  await expect(page.locator("#alState")).toHaveText("Rings Fri 8:00 AM");
  await page.locator("#alNew").click();
  await page.locator("[data-day=sat]").click(); await page.locator("[data-day=sun]").click();
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");
  await tidy(page, "three alarms");

  await page.locator("[data-slot-on='0']").click();                              // school mornings off for the holidays
  await expect(page.locator("[data-slot-on='0']")).toHaveAttribute("aria-checked", "false");
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");        // still showing the one picked
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 7:00 AM");          // the next to ring now: Sunday's
  await expect(page.locator("#alMsg")).toHaveText("Saved");
  const saved = (await (await request.get("/api/settings")).json()).alarms;
  expect(saved.map(a => [a.id, a.enabled, a.time, a.days.join(), a.sound, a.glow_minutes])).toEqual([
    [1, false, "06:45", "mon,tue,wed,thu", "chimes", 10], [2, true, "08:00", "fri", "morse", 20], [3, true, "07:00", "sat,sun", "chimes", 10]]);

  await page.locator("[data-slot='1']").click();
  await page.locator("#alRemove").click();
  await expect(page.locator("#alRemove")).toHaveText("Tap again to remove");
  await page.locator("#alRemove").click();
  await expect(page.locator(".slot")).toHaveCount(2);
  for (let i = 0; i < 3; i++) await page.locator("#alNew").click();
  await expect(page.locator(".slot")).toHaveCount(5);
  await expect(page.locator("#alNew")).toHaveCount(0);                            // five is the most
  await tidy(page, "five alarms");
  await page.locator("#alBack").click();                                         // leaving saves what's waiting
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).alarms.map(a => a.id)).toEqual([1, 3, 2, 4, 5]);
  await open(page, "alarmset");
  await expect(page.locator(".slot")).toHaveCount(5);
  await expect(page.locator(".slot").first()).toHaveClass(/off/);
});

test("alarms: a spin lands on the alarm it started on, Remove forgets when you leave, focus stays put", async ({ page, request }) => {
  await request.post("/api/alarm/settings", { data: { alarms: [{ time: "06:45", days: ["mon"], enabled: true, glow_minutes: 10 },
                                                                { time: "09:00", days: ["sat"], enabled: true, glow_minutes: 15 }] } });
  await open(page); await page.locator("#alarmBtn").click();
  const hour = page.locator("#alHour");
  await expect(hour).toHaveAttribute("aria-valuetext", "6");
  const h = await middle(hour);
  await page.mouse.move(h.x, h.y); await page.mouse.down();                     // a quick flick up on the first alarm...
  for (let i = 1; i <= 4; i++) await page.mouse.move(h.x, h.y - 60 * i);
  await page.mouse.up();
  await page.locator("[data-slot='1']").click();                                 // ...and straight to the second
  await expect(hour).toHaveAttribute("aria-valuetext", "9");                    // the second is untouched
  await expect(page.locator("#alGlow")).toHaveAttribute("aria-valuenow", "15");
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).alarms.map(a => a.time)).not.toEqual(["06:45", "09:00"]);
  const times = (await (await request.get("/api/settings")).json()).alarms.map(a => a.time);
  expect(times[1]).toBe("09:00"); expect(times[0]).not.toBe("06:45");

  await page.locator("#alRemove").click();
  await expect(page.locator("#alRemove")).toHaveText("Tap again to remove");
  await page.locator("#alBack").click();
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alRemove")).toHaveText("Remove");                 // a fresh visit asks again

  await page.locator("[data-day=tue]").focus();
  await page.keyboard.press("Space");
  await expect(page.locator("[data-day=tue]")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-day=tue]")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator("[data-day=wed]")).toBeFocused();
});

test("a plugged-in or Bluetooth mouse: scroll the wheels, click and drag across the days", async ({ page }) => {
  await open(page); await page.locator("#alarmBtn").click();
  const hour = page.locator("#alHour"), min = page.locator("#alMin");
  await expect(hour).toHaveAttribute("aria-valuetext", "7");
  await hour.hover();
  await page.mouse.wheel(0, 40);                                                  // one notch down: later
  await expect(hour).toHaveAttribute("aria-valuetext", "8");
  await page.mouse.wheel(0, -120);                                                // three notches up
  await expect(hour).toHaveAttribute("aria-valuetext", "5");
  await min.hover();
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, 10);                      // a trackpad: small steps add up
  await expect(min).toHaveAttribute("aria-valuetext", "05");
  await drag(page, await middle(page.locator("[data-day=sat]")), await middle(page.locator("[data-day=sun]")));
  await expect(page.locator("#alDays [aria-pressed=true]")).toHaveText(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
  await expect(page.locator("#alState")).toHaveText("Rings Sun 5:05 AM");
});

test("the alarm screen with no alarms at all", async ({ page, request }) => {
  await request.post("/api/alarm/settings", { data: { alarms: [] } });
  await open(page);
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM OFF");
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alNone")).toBeVisible();
  await page.locator("#alNew").click();
  await expect(page.locator("#alEdit")).toBeVisible();
  await page.locator("[data-day=sun]").click();
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");
});

test("level 1 on build day: the tour, an alarm that rings and is silenced, and a star in the morning report", async ({ page, request }) => {
  await open(page);
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "0 of 3 stars");
  await page.locator("#feature").click();
  await expect(page.locator("#apod")).toHaveClass(/spot/);                        // the spotlight: the tour comes first
  await expect(page.locator("#apod b")).not.toBeEmpty();
  await expect(page.locator("#apod b")).not.toHaveText("Today's picture hasn't arrived yet");
  await page.locator("#apod").click();
  await page.locator("#popClose").click();
  await page.locator("#moonRow").click();
  await expect(page.locator(".cal .d")).toHaveCount(35);
  await page.locator("#popClose").click();
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await page.reload();                          // set from outside the screen, which looks once a minute at night
  await expect(page.locator("#ring")).toBeVisible({ timeout: 10000 });          // it's 6:30: ringing
  await page.locator("#silence").click();
  await expect(page.locator("#wakeNews")).toContainText("Star earned: Sky Command, level 1 (Get it working)");
  await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "1 of 3 stars");
  await expect(page.locator("#news")).toBeHidden();                               // seen on the wake-up screen
});

test("levels: level 2 opens after level 1, with next chances, and a locked level 3", async ({ page, request }) => {
  await open(page, "sky");
  await page.locator("#levelsBtn").click();
  await expect(page.locator("[data-tab='1']")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".task")).toHaveCount(3);
  await expect(page.locator(".task").first()).toHaveClass(/done/);
  await page.locator("[data-tab='2']").click();
  await expect(page.locator(".locked-note")).toHaveText("Earn level 1's star to open this one.");
  await level1Done(request);
  await open(page, "levels");
  await expect(page.locator("[data-tab='2']")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("[data-id='m01-l2-planet'] .chance")).toHaveText("TONIGHT: SATURN, LOOK SOUTH, FROM 6:30 PM.");
  await expect(page.locator("[data-id='m01-l2-station'] .chance")).toHaveText("NEXT PASS: SAT 6:40 PM, FROM THE NORTH-WEST, VERY BRIGHT.");
  await expect(page.locator(".lv-note")).toContainText("Any two earn the star");
  await accessible(page);
  await page.locator("[data-tab='3']").click();
  await expect(page.locator(".locked-note")).toBeVisible();
  await open(page, "sky");
  await expect(page.locator(".spot")).toHaveCount(0);                            // this step is done at a window, not by tapping a panel
  await expect(page.locator("#missionBtn")).toContainText("Moonspotting");
  await page.evaluate(() => show("sky"));
  await page.locator("#missionBtn").click();                                       // so its button opens what to do
  await expect(page.locator(".task.next")).toHaveAttribute("data-id", "m01-l2-moon");
  await expect(page.locator(".task.next")).toContainText("find the moon from a window");
});

test("Moonspotting: when you looked, how you pointed, checked against the real sky", async ({ page, request }) => {
  await level1Done(request);
  await open(page, "levels");
  await page.locator("[data-id='m01-l2-moon'] [data-form=moonspot]").click();
  await expect(page.locator("#form")).toBeVisible();
  await expect(page.locator("#formSend")).toBeDisabled();
  await expect(page.locator(".angle")).toHaveCount(5);
  await accessible(page);
  await page.locator(".angle").nth(2).click();
  await expect(page.locator("#formSend")).toBeDisabled();                     // which way you faced, too
  await page.locator("[data-facing=W]").click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("At that time it was below the horizon. Check the time you looked. Look again, then try once more.");
  for (let i = 0; i < 11; i++) await page.locator("[data-f='-60']").click();
  await expect(page.locator(".stepper.big b")).toHaveText("Today 7:30 AM");
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Yes! At 7:30 AM the moon was halfway up (about 42 degrees), in the west.");
  await expect(page.locator("#formSend")).toBeHidden();
  await page.locator("#formClose").click();
  await expect(page.locator("[data-id='m01-l2-moon'] .t-meta")).toContainText("1 OF 3");
  await page.locator("[data-id='m01-l2-moon'] [data-form=why]").click();
  await page.locator("[data-choice='0']").click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toContainText("Half the moon is always lit by the sun.");
  await expect(page.locator("#formSend")).toBeHidden();                       // one answer a night
});

test("logging the space station, a planet, and the star they earn", async ({ page, request }) => {
  await level1Done(request);
  await open(page, "levels");
  await page.locator("[data-id='m01-l2-station'] [data-form=station]").click();
  await page.locator("[data-pass]").first().click();
  await page.locator("[data-to=NE]").click();
  await page.locator("[data-fades='1']").click();
  await accessible(page);
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Logged! It faded out in the north-east as it went into Earth's shadow.");
  await expect(page.locator("#cheer")).toContainText("Space station sightings: your first!");
  await page.locator("#cheer").click();
  await page.locator("#formClose").click();
  await page.locator("[data-id='m01-l2-planet'] [data-form=planet]").click();
  await page.locator("[data-planet=Saturn]").click();
  await page.locator("[data-facing=SE]").click();
  await page.locator(".angle").nth(2).click();
  await page.locator("#formSend").click();
  await expect(page.locator("#cheer")).toContainText("Star earned: Sky Command, level 2 (Figure it out)");
  await page.locator("#cheer").click();
  await page.locator("#formClose").click();
  await expect(page.locator("[data-tab='2'] span")).toHaveText("STAR EARNED");
  await open(page);
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "2 of 3 stars");
});

test("level 3: predict the full moon after next", async ({ page, request }) => {
  await level1Done(request);
  for (const t of ["m01-l2-moon", "m01-l2-planet"]) await mark(request, t);
  await open(page, "levels");
  await expect(page.locator("[data-tab='3']")).toHaveAttribute("aria-selected", "true");
  await page.locator("[data-id='m01-l3-full-moon'] [data-form=predict]").click();
  // 01:28 UTC on 24 Dec is 7:28 PM on the 23rd in Kansas City
  await expect(page.locator(".f-q")).toHaveText("The next full moon is Wednesday, December 23. When will the one after that be?");
  for (let i = 0; i < 4; i++) await page.locator("[data-days='7']").click();
  for (let i = 0; i < 2; i++) await page.locator("[data-days='1']").click();
  await expect(page.locator(".stepper.big b")).toHaveText("Fri, Jan 22");
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Spot on! The full moon after next is Fri Jan 22. You predicted the sky.");
});

test("news shows on the home screen in the daytime, one at a time, each gone once it's been seen", async ({ page, request }) => {
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });  // seen as it's earned
  await request.post("/api/log", { data: { form: "station", pass: "2026-11-27T17:51-06:00", fades: true, to: "NE" } });
  await request.post("/api/news/seen", { data: { ids: ["e0:milestone:station-sightings:1"] } });
  await level1Done(request);                                                     // marked by a grown-up: news
  await open(page);
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 1");   // and level 2 waits its turn
  await expect(page.locator("#news small")).toHaveText("1 MORE · TAP FOR NEXT");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 2");
  await expect(page.locator("#news small")).toHaveText("TAP TO CLOSE");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toBeHidden();
});

test("news after a reload stays gone", async ({ page, request }) => {
  await level1Done(request);
  await open(page);
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 1");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toBeHidden();
  await page.reload();
  await expect(page.locator("#tiles .stars")).toHaveAttribute("aria-label", "1 of 3 stars");
  await expect(page.locator("#news")).toBeHidden();
});

test("logbook: rings for what you found, the station's own totals", async ({ page, request }) => {
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });
  await open(page);
  await page.locator("#logbookBtn").click();
  await expect(page.locator("#logbook")).toBeVisible();
  await expect(page.locator("#lbRank")).toHaveText("LOGBOOK · RANK: CADET");
  await expect(page.locator("#lbRings .lb-ring")).toHaveCount(3);
  await expect(page.locator(".lb-ring").filter({ hasText: "Planets seen" }).locator("[role=img]")).toHaveAttribute("aria-label", "Planets seen: 1, next milestone 3");
  await expect(page.locator("#lbStation")).toHaveText("Days online: 1");
  await expect(page.locator("#lbMore")).toContainText("Planets seen: 1");
  await accessible(page);
});

test("the logbook keeps counting after a task is done", async ({ page, request }) => {
  await level1Done(request);
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });
  await open(page, "logbook");
  const planets = page.locator(".lb-ring").filter({ hasText: "Planets seen" });
  await planets.getByRole("button", { name: "Log one" }).click();
  await expect(page.locator("#formTitle")).toHaveText("Log a planet");
  await page.locator("[data-planet=Saturn]").click();
  await page.locator("[data-facing=SE]").click();
  await page.locator(".angle").nth(2).click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Saturn is already in your logbook. Can you find a different planet?");
});

test("grown-ups: PIN, summary, mark done, new explorer", async ({ page }) => {
  await open(page, "logbook");
  await page.locator("#logbook [data-open=grownup]").click();
  for (const k of "0000") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guGateMsg")).toHaveText("That grown-up PIN isn't right.");
  await accessible(page);
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guMain")).toBeVisible();
  await expect(page.locator("#guTasks .gu-row")).toHaveCount(9);
  await expect(page.locator("#guIdeas")).toHaveText("None yet: they come with each star.");
  await page.locator("[data-mark='m01-l1-alarm']").click();
  await expect(page.locator("#guMsg")).toHaveText("Marked done.");
  await page.locator("[data-mark='m01-l1-tour']").click();
  await expect(page.locator("#guIdeas")).toHaveText("Your sky, calculated");
  await accessible(page);
  await page.locator("#guExplorer").click();
  await expect(page.locator("#guExplorer")).toHaveText("Tap again: start a new explorer");
  await page.locator("#guExplorer").click();
  await expect(page.locator("#guMsg")).toHaveText("A new explorer starts fresh. Earlier catches stay as house records.");
  await expect(page.locator("#guIdeas")).toHaveText("None yet: they come with each star.");
  await page.locator("#guExport").click();
  await expect(page.locator("#guMsg")).toHaveText("Plug in a USB stick, then try again.");
});

// A Pi without the design fonts falls back to wide ones (DejaVu on Raspberry Pi OS and on CI), so check both.
const WIDE = `:root { --display: "DejaVu Sans", Verdana, sans-serif !important; --body: "DejaVu Sans", Verdana, sans-serif !important;
  --mono: "DejaVu Sans Mono", Menlo, monospace !important; }`;
for (const [fonts, css] of [["its own fonts", null], ["wide fallback fonts", WIDE]])
test(`every screen, pop-up and form is laid out cleanly at 1280x720, with ${fonts}`, async ({ page, request }) => {
  if (css) await page.addInitScript(rule => document.addEventListener("DOMContentLoaded", () => {
    const s = document.createElement("style"); s.textContent = rule; document.head.append(s);
  }), css);
  const found = [];
  const look = async where => { for (const p of await problems(page)) found.push(`${where}: ${p}`); };
  const pin = async () => { for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click(); await page.locator("[data-gk=ok]").click(); };

  await open(page); await expect(page.locator("#featureBig")).toHaveText(/Moon/); await look("home");
  for (const facing of ["", "SE"]) {
    await request.post("/api/window", { data: { facing } });
    await open(page); await expect(page.locator("#tonightBtn")).toBeVisible(); await look(`home, window ${facing}`);
    await page.locator("#tonightBtn").click(); await expect(page.locator("#tnSide h1")).toBeVisible(); await look(`tonight, window ${facing}`);
    await page.locator("#tnSide [data-open=window]").click(); await expect(page.locator("#winSide h1")).toBeVisible(); await look(`window ${facing}`);
  }
  await page.route("**/api/window", r => r.fulfill({ json: { facing: "SE", guide: { name: "Sun", azimuth: 225, direction: "SW", word: "south-west" } } }));
  await open(page, "window"); await expect(page.locator("#winSide .tn-seen")).toBeVisible(); await look("window by the Sun");
  await page.locator("[data-seen=no]").click(); await look("window, can't see the Sun"); await page.unroute("**/api/window");
  await page.route("**/api/tonight", r => r.fulfill({ json: { facing: "SE", thing: { name: "Meteors", kind: "meteors", title: "Watch the full moon come up", look_for: "Any dark part of the sky will do. Give your eyes 10 minutes to get used to the dark.",
    tomorrow: true, start: "2026-11-29T18:00-06:00", until: "2026-11-29T21:00-06:00", now: false, clouds: true, direction: "NW", word: "north-west", window: { side: "behind", visible: false, say: "on the other side of your home" } } } }));
  await open(page); await expect(page.locator("#tonightBtn")).toContainText("full moon"); await look("home, the longest strip");
  await page.locator("#tonightBtn").click(); await look("tonight, the longest"); await page.unroute("**/api/tonight");

  await open(page, "sky"); await expect(page.locator("#moonItems .moon-day")).toHaveCount(5); await look("Sky Command");
  await page.locator("#apod").click(); await look("NASA picture"); await page.locator("#popClose").click();
  await page.locator("#moonRow").click(); await expect(page.locator(".cal .d")).toHaveCount(35); await look("sky calendar");
  await page.locator(".cal .d").nth(29).click(); await look("a day on the calendar"); await page.locator("#popClose").click();

  for (const time of ["07:00", "22:55"]) {                                    // the widest time there is: 10:55 PM
    await request.post("/api/alarm/settings", { data: { enabled: true, time, days: ["mon"], glow_minutes: 30 } });
    await open(page); await page.locator("#alarmBtn").click(); await expect(page.locator("#alarmset")).toBeVisible();
    await look(`alarm at ${time}`);
    await page.locator("#alMessage").click(); await page.keyboard.type("Wake up! ".repeat(7)); await look("typing"); await page.locator("[data-ty=done]").click(); await look("a long message");
  }

  await request.post("/api/alarm/settings", { data: { alarms: [1, 2, 3, 4, 5].map(i => ({ time: `${9 + i}:55`.padStart(5, "0"), days: ["mon", "wed", "thu", "sat"], enabled: i % 2 === 0, glow_minutes: 30, sound: "morse" })) } });
  await open(page); await page.locator("#alarmBtn").click(); await expect(page.locator(".slot")).toHaveCount(5); await look("five alarms");
  await request.post("/api/alarm/settings", { data: { alarms: [{ time: "07:00", days: ["mon"], enabled: true, glow_minutes: 10 }] } });

  await open(page, "levels"); await expect(page.locator(".task").first()).toBeVisible(); await look("levels 1");
  await level1Done(request);
  for (const tab of ["2", "3"]) {
    if (tab === "3") for (const t of ["m01-l2-moon", "m01-l2-planet"]) await mark(request, t);
    await open(page, "levels"); await page.locator(`[data-tab='${tab}']`).click(); await look(`levels ${tab}`);
    const forms = page.locator("#levels [data-form]");
    for (let i = 0; i < await forms.count(); i++) {
      const name = await forms.nth(i).getAttribute("data-form");
      await forms.nth(i).click(); await expect(page.locator("#form")).toBeVisible(); await look(`form ${name}`);
      await page.locator("#formClose").click(); await expect(page.locator("#form")).toBeHidden();
    }
  }
  await open(page, "logbook"); await expect(page.locator("#lbRings .lb-ring")).toHaveCount(3); await look("logbook");
  await page.locator("#logbook [data-open=grownup]").click(); await look("grown-up PIN");
  await pin(); await expect(page.locator("#guMain")).toBeVisible(); await look("grown-ups");
  await request.post("/api/grownup", { data: { pin: "1234", do: "phone-off" } });
  await page.locator("#guPhone").click(); await expect(page.locator("[data-phone=phone-on]")).toBeVisible(); await look("phone notes off");
  await page.locator("[data-phone=phone-on]").click(); await expect(page.locator(".ph-qr")).toBeVisible(); await look("phone notes on");
  await page.locator("[data-phone=phone-off]").click(); await expect(page.locator("[data-phone=phone-on]")).toBeVisible(); await page.locator("#phClose").click();
  await page.locator("#guWifi").click(); await expect(page.locator(".wf-net").first()).toBeVisible(); await look("wifi");
  await page.locator("#wfClose").click(); await expect(page.locator("#wifi")).toBeHidden();
  await page.locator("#guUpdate").click(); await expect(page.locator("#upLast")).toContainText("hasn't looked"); await look("updates");
  await page.locator("#upClose").click(); await expect(page.locator("#upd")).toBeHidden();
  await page.locator("#guSetup").click(); await expect(page.locator("#setup")).toBeVisible(); await look("setup");

  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:35", days: ["sat"], glow_minutes: 10 } });
  await open(page); await expect(page.locator("#bedSub")).toContainText("WAKING UP", { timeout: 10000 }); await look("sunrise glow");
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await expect(page.locator("#ring")).toBeVisible({ timeout: 10000 }); await look("ringing");
  await page.locator("#silence").click(); await expect(page.locator("#bedSub")).toContainText("GOOD MORNING"); await look("good morning");

  expect(found).toEqual([]);
});

test.describe("mission codes", () => {
  const typeCode = async (page, code) => {
    await page.locator("#tiles .tile.locked").first().click();             // a locked patch asks for its code
    for (const d of code) await page.locator(`#pad [data-k="${d}"]`).click();
    await page.locator('#pad [data-k="go"]').click();
  };

  test("a mission code wakes its tile, which waits for Plugged in", async ({ page }) => {
    await open(page);
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
    await typeCode(page, "1090");
    await expect(page.locator("#cheer")).toContainText("Plane Spotter is awake");
    await expect(page.locator("#home")).toBeVisible();                              // the keypad gives way to Command Center
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(1);
    await expect(page.locator("#tiles .tile.waiting")).toContainText("Asleep until your hardware is on");
    await expect(page.locator("#powers")).toHaveText("POWERS 1/12");           // waiting isn't running yet
  });

  test("a wrong code says so and wakes nothing", async ({ page }) => {
    await open(page);
    await typeCode(page, "1234");
    await expect(page.locator("#codeSay")).toContainText("doesn't match a mission");
    await page.locator("#code .back").click();
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
  });

  test("tapping Plugged in with no receiver offers 'it is plugged in', which goes live", async ({ page }) => {
    await open(page);
    await typeCode(page, "1090");
    await page.locator("#cheer").click();
    await page.locator("[data-plug]").click();
    await expect(page.locator("#tiles .tile.waiting small")).toContainText("can't see your receiver stick");
    await page.locator("[data-plug]").click();
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
    await expect(page.locator("#powers")).toHaveText("POWERS 2/12");
  });

  test("the number pad works on touch-sized buttons and stops at six digits", async ({ page }) => {
    await open(page);
    await page.locator("#tiles .tile.locked").first().click();
    await accessible(page);
    const off = await page.locator('#pad [data-k="5"]').evaluate(b => {        // the digit sits in the middle of its key
      const r = document.createRange(); r.selectNodeContents(b);
      const t = r.getBoundingClientRect(), k = b.getBoundingClientRect();
      return Math.abs((t.left + t.right) / 2 - (k.left + k.right) / 2);
    });
    expect(off).toBeLessThan(2);
    for (const d of "12345678") await page.locator(`#pad [data-k="${d}"]`).click();
    await expect(page.locator("#codeShow")).toHaveText("123456");
    await page.locator('#pad [data-k="del"]').click();
    await expect(page.locator("#codeShow")).toHaveText("12345");
    const box = await page.locator('#pad [data-k="5"]').boundingBox();
    expect(box.width).toBeGreaterThanOrEqual(64);
    expect(box.height).toBeGreaterThanOrEqual(64);
  });
});


// Christmas morning: a new Command Center shows only what the kid has earned, one thing at a time.
test("a new kid starts with just the code pad, and each step of Mission 1 adds one thing", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await open(page);
  await expect(page.locator("#code")).toBeVisible();
  await expect(page.locator("#codeSay")).toHaveText("Type your Mission 1 code from the mission book.");
  await expect(page.locator("#codeBack")).toBeHidden();
  await accessible(page); await tidy(page, "the first screen");
  await page.locator("#codeGrown").click();                                       // a grown-up can still get in
  await expect(page.locator("#grownup")).toBeVisible();
  await page.locator("#guBack").click();
  await expect(page.locator("#code")).toBeVisible();
  await open(page, "home");                                                       // no way round it
  await expect(page.locator("#code")).toBeVisible();

  for (const d of "384400") await page.locator(`#pad [data-k="${d}"]`).click();
  await page.locator('#pad [data-k="go"]').click();
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator("#cheer")).toContainText("Sky Command is awake!");
  const hidden = async (...ids) => { for (const id of ids) await expect(page.locator(id), id).toBeHidden(); };
  await hidden("#alarmBtn", "#logbookBtn", "#tiles", "#powers", "#gearChip", "#news");
  await expect(page.locator("#feature")).toHaveClass(/spot/);
  await tidy(page, "home, just woken");

  await page.locator("#feature").click();
  await expect(page.locator("#moonNow")).toContainText("Waning gibbous");
  await hidden("#moonRow", "#skyStats", "#skyListPanel", "#levelsBtn");
  await expect(page.locator("#apod")).toHaveClass(/spot/);
  await tidy(page, "Sky Command, first visit");

  let told = page.waitForResponse("**/api/progress");
  await page.locator("#apod").click(); await told;
  await expect(page.locator("#moonRow")).toHaveClass(/fresh/);                   // earned, but nothing covers the picture
  await expect(page.locator("#cheer")).toBeHidden();
  await page.locator("#popClose").click();
  await expect(page.locator("#moonRow")).toBeVisible();
  await expect(page.locator("#moonRow")).toHaveClass(/fresh/);
  await expect(page.locator("#cheer:visible")).toContainText("New: the moon calendar");
  await hidden("#skyStats", "#levelsBtn");

  told = page.waitForResponse("**/api/progress");
  await page.locator("#moonRow").click({ position: { x: 20, y: 20 } }); await told;      // straight on, with that card still up
  await expect(page.locator(".cal .d")).toHaveCount(35);
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);                  // earned, but nothing covers the calendar
  expect(await page.locator("#cheer").isVisible()).toBe(false);
  await page.locator("#popClose").click();                                       // closed without looking around: told now
  await expect(page.locator("#cheer:visible")).toContainText("New: your alarm clock");
  await expect(page.locator("#moonRow")).not.toHaveClass(/fresh/);               // tapped: it stops glowing
  await page.locator("#sky .back").click();
  await expect(page.locator("#alarmBtn")).toBeVisible();
  await expect(page.locator("#alarmBtn")).toHaveClass(/spot/);
  await hidden("#logbookBtn", "#tiles");
  await tidy(page, "home with the alarm button");

  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await page.reload();
  await expect(page.locator("#ring")).toBeVisible({ timeout: 10000 });
  await page.locator("#silence").click();
  await expect(page.locator("#wakeNews")).toContainText("Star earned: Sky Command, level 1");
  await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
  for (const id of ["#logbookBtn", "#tiles", "#powers", "#gearChip"]) await expect(page.locator(id), id).toBeVisible();
  await page.locator("#feature").click();
  for (const id of ["#skyStats", "#skyListPanel", "#levelsBtn", "#moonRow"]) await expect(page.locator(id), id).toBeVisible();
  await expect(page.locator("#moonNow svg")).toBeVisible();                        // the big moon stays, spilling over its panel
  await tidy(page, "Sky Command, everything unlocked");
});

test("the calendar's good news waits until a few days have been looked at", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await request.post("/api/saw", { data: { what: "apod" } });
  await page.clock.install();
  await open(page, "sky");
  const told = page.waitForResponse("**/api/progress"), cheer = page.locator("#cheer"), day = n => page.locator(".cal .d").nth(n);
  await page.locator("#moonRow").click(); await told;
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);
  await page.clock.runFor(20000);
  await expect(cheer).toBeHidden();                                              // just looking at it: never interrupted
  await day(10).click(); await day(11).click(); await day(11).click(); await day(10).click();
  await page.clock.runFor(20000);
  await expect(cheer).toBeHidden();                                              // two days, however often they're tapped
  await day(12).click(); await page.clock.runFor(2500);
  await day(13).click(); await page.clock.runFor(2500);
  await expect(cheer).toBeHidden();                                              // still tapping: not yet
  await page.clock.runFor(1000);
  await expect(cheer).toBeVisible();
  await expect(cheer).toContainText("New: your alarm clock");
  await expect(page.locator("#pop")).toBeVisible();                              // the calendar stays open behind it
  await cheer.click(); await expect(cheer).toBeHidden();
  await day(14).click(); await page.locator("#popClose").click();
  await expect(page.locator("#pop")).toBeHidden();
  expect(await cheer.isVisible()).toBe(false);                                   // told once, not again on closing
});

test("the calendar's good news waits for a slow answer too", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await request.post("/api/saw", { data: { what: "apod" } });
  await page.clock.install();
  await open(page, "sky");
  let answer; const slow = new Promise(r => { answer = r; });
  await page.route("**/api/saw", async r => { await slow; await r.continue(); });
  const cheer = page.locator("#cheer"), day = n => page.locator(".cal .d").nth(n);
  await page.locator("#moonRow").click();
  for (const n of [10, 11, 12]) await day(n).click();
  await page.clock.runFor(4000);                                                 // paused, but nothing to tell yet
  await day(13).click();
  const told = page.waitForResponse("**/api/progress"); answer(); await told;
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);
  expect(await cheer.isVisible()).toBe(false);                                   // looking around again: it waits
  await page.clock.runFor(3500);
  await expect(cheer).toBeVisible();
});

test("an alarm has the screen to itself: news from the calendar comes after it", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await request.post("/api/saw", { data: { what: "apod" } });
  await page.clock.install();
  await open(page, "sky");
  const cheer = page.locator("#cheer"), told = page.waitForResponse("**/api/progress");
  await page.locator("#moonRow").click(); await told;
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await page.clock.runFor(61000);
  await expect(page.locator("#ring")).toBeVisible();
  expect(await cheer.isVisible()).toBe(false);
  await page.locator("#silence").click();
  await expect(page.locator("#bedSub")).toContainText("GOOD MORNING");
  expect(await cheer.isVisible()).toBe(false);
  await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
  await expect(cheer).toBeVisible();
  await expect(cheer).toContainText("New: your alarm clock");
});

test("a card already up makes way for an alarm, and comes back after it", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await request.post("/api/saw", { data: { what: "apod" } });
  await open(page, "sky");
  const cheer = page.locator("#cheer"), told = page.waitForResponse("**/api/progress");
  await page.locator("#moonRow").click(); await told;
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await page.locator("#popClose").click();
  await expect(cheer).toBeVisible();
  await page.evaluate(() => alarmLoop());
  await expect(page.locator("#ring")).toBeVisible();
  expect(await cheer.isVisible()).toBe(false);
  await page.locator("#silence").click();                                        // the first tap silences it
  await expect(page.locator("#bedSub")).toContainText("GOOD MORNING");
  await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
  await expect(cheer).toBeVisible();
  await expect(cheer).toContainText("New: your alarm clock");
});

test("a card that just joined another isn't lost when something is opened over it", async ({ page }) => {
  await open(page, "sky");
  await expect(page.locator("#apod b")).not.toBeEmpty();
  await page.evaluate(() => cheer(["First news"]));
  await page.waitForTimeout(1500);
  await page.evaluate(() => { cheer(["Second news"]); document.querySelector("#apod").click(); });
  expect(await page.locator("#cheer").isVisible()).toBe(false);
  await page.locator("#popClose").click();
  await expect(page.locator("#cheer")).toBeVisible();
  await expect(page.locator("#cheer")).toContainText("Second news");
});

test("a slow calendar never opens after the kid has gone back", async ({ page }) => {
  let answer; const slow = new Promise(r => { answer = r; });
  await page.route("**/api/calendar", async r => { await slow; await r.continue(); });
  await open(page, "sky");
  const got = page.waitForResponse("**/api/calendar");
  await page.locator("#moonRow").click();
  await page.locator("#sky .back").click();
  answer(); await got;
  await page.locator("#feature").click();
  await expect(page.locator("#sky")).toBeVisible();
  await expect(page.locator("#pop")).toBeHidden();
  await page.locator("#moonRow").click();
  await expect(page.locator(".cal .d")).toHaveCount(35);                         // and it still opens when asked
});

test("news earned on the calendar isn't lost by leaving another way", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await request.post("/api/saw", { data: { what: "apod" } });
  await open(page, "sky");
  const told = page.waitForResponse("**/api/progress");
  await page.locator("#moonRow").click(); await told;
  await expect(page.locator("#alarmBtn")).toHaveClass(/fresh/);
  await page.evaluate(() => show("home"));
  await expect(page.locator("#pop")).toBeHidden();
  await expect(page.locator("#cheer:visible")).toContainText("New: your alarm clock");
});

test("after a new explorer starts, Back never shows the last one's logbook", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  await level1Done(request);
  await open(page, "logbook");
  await page.locator("#logbook [data-open=grownup]").click();
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guBack")).toHaveText("◀ Logbook");
  await page.locator("#guExplorer").click(); await page.locator("#guExplorer").click();
  await expect(page.locator("#guBack")).toHaveText("◀ Back");
  await page.locator("#guBack").click();
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator("#logbookBtn")).toBeHidden();
});

test("a right code breaks the keypad apart to show Command Center, its own way for each mission", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await open(page);
  for (const d of "111111") await page.locator(`#pad [data-k="${d}"]`).click();
  await page.locator('#pad [data-k="go"]').click();
  await expect(page.locator("#codeSay")).toContainText("doesn't match a mission");
  await expect(page.locator(".fx")).toHaveCount(0);                                // a wrong code only shakes

  for (const d of "384400") await page.locator(`#pad [data-k="${d}"]`).click();
  await page.locator('#pad [data-k="go"]').click();
  await expect(page.locator('.fx[data-fx="explode"]')).toHaveCount(1);
  await expect(page.locator(".fx-piece")).toHaveCount(18);                          // six digits and twelve keys
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator(".fx")).toHaveCount(0);                                 // then it is gone
  await expect(page.locator("#cheer")).toContainText("Sky Command is awake!");

  const effects = await page.evaluate(async () => {
    const names = [];
    for (let n = 1; n <= 12; n++) {
      openCode();
      const ms = codeEffect(n, "1234"), layer = document.querySelector(".fx:last-of-type");
      names.push(layer.dataset.fx);
      if (!(ms > 200 && ms < 2500)) names.push(`mission ${n} takes ${ms} ms`);
      if (!layer.querySelector(".fx-piece").getAnimations().length) names.push(`mission ${n} doesn't move`);
      layer.remove();
    }
    return names;
  });
  expect(effects).toHaveLength(12);
  expect(new Set(effects).size).toBe(12);
});

test("with less motion asked for, a code just opens Command Center", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: true, fresh: true } });
  await open(page);
  for (const d of "384400") await page.locator(`#pad [data-k="${d}"]`).click();
  await page.locator('#pad [data-k="go"]').click();
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator(".fx")).toHaveCount(0);
});

test("a sound button: the first tap chooses, then play, pause, play on; another sound starts over", async ({ page }) => {
  await page.addInitScript(() => {
    window.LOG = [];
    class Param { setValueAtTime() {} exponentialRampToValueAtTime() {} linearRampToValueAtTime() {} set value(v) {} }
    window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
      createGain() { return { gain: new Param(), connect: n => n }; }
      createBufferSource() { return { connect: g => g, start(at, from) { LOG.push(["play", this.loop, Math.round(from)]); }, stop() { LOG.push(["stop"]); } }; }
      createOscillator() { return { frequency: new Param(), connect: g => g, start() {}, stop() {} }; }
      decodeAudioData() { return Promise.resolve({ duration: 90 }); } resume() {} close() {} };
  });
  await page.clock.install();
  await open(page); await page.locator("#alarmBtn").click();
  const aria = page.locator('[data-sound="aria"]'), march = page.locator('[data-sound="march"]');
  const log = () => page.evaluate(() => LOG.splice(0));
  const icon = b => b.locator("svg").getAttribute("aria-label");

  await aria.click();                                                  // chosen, not yet playing
  await expect(aria).toHaveAttribute("aria-pressed", "true");
  expect(await icon(aria)).toBe("play");
  await expect(page.locator("#alSound svg")).toHaveCount(1);
  expect(await log()).toEqual([]);

  await aria.click();
  expect(await icon(aria)).toBe("pause");
  await expect.poll(() => page.evaluate(() => LOG.length)).toBe(1);
  expect(await log()).toEqual([["play", false, 0]]);                   // through once, from the start
  await page.clock.runFor(10000);
  await aria.click();
  expect(await icon(aria)).toBe("play");
  expect(await log()).toEqual([["stop"]]);
  await aria.click();
  await expect.poll(() => page.evaluate(() => LOG.length)).toBe(1);
  const [[, , from]] = await log();
  expect(from).toBeGreaterThanOrEqual(10); expect(from).toBeLessThan(13);          // carried on

  await march.click();                                                 // another sound: the first one stops...
  expect(await log()).toEqual([["stop"]]);
  expect(await icon(march)).toBe("play");
  await aria.click(); await aria.click();                              // ...and starts over when it is chosen again
  await expect.poll(() => page.evaluate(() => LOG.length)).toBe(1);
  expect(await log()).toEqual([["play", false, 0]]);
  await page.locator("#alBack").click();
  expect(await log()).toEqual([["stop"]]);                             // leaving stops it
});

// The Touch Display 2 is a portrait panel: the picture stands upright on it, and a grown-up can turn it half way
// round (first-start setup and the grown-up screen both have the button). The choice is kept on the device.
test.describe("turning the screen around on the portrait panel", () => {
  test.use({ viewport: { width: 720, height: 1280 }, hasTouch: true });
  const barX = page => page.locator("#setup .bar").boundingBox().then(b => b.x);
  const flipped = request => request.get("/api/status").then(r => r.json()).then(s => s.flip_screen);

  test("from first-start setup, kept across a restart of the page", async ({ page, request }) => {
    await request.post("/api/demo/reset", { data: { configured: false } });
    await open(page);
    await expect(page.locator("#setup")).toBeVisible();
    expect(await barX(page), "top bar down the right-hand edge").toBeGreaterThan(600);
    await page.locator("#turnBtn").tap();
    await expect.poll(() => barX(page), "the bar moves to the other edge").toBeLessThan(40);
    expect(await flipped(request)).toBe(true);
    await open(page);
    await expect(page.locator("#setup")).toBeVisible();
    expect(await barX(page), "still the other way up after a reload").toBeLessThan(40);
    await accessible(page);
    await page.locator("#turnBtn").tap();
    await expect.poll(() => barX(page)).toBeGreaterThan(600);
    expect(await flipped(request)).toBe(false);
  });

  test("from the grown-up screen, with the PIN", async ({ page, request }) => {
    await open(page, "grownup");
    for (const d of "1234") await page.locator(`#guPad [data-gk="${d}"]`).tap();
    await page.locator('#guPad [data-gk="ok"]').tap();
    await expect(page.locator("#guMain")).toBeVisible();
    await page.locator("#guTurn").tap();
    await expect.poll(() => flipped(request)).toBe(true);
    await page.locator("#guTurn").tap();
    await expect.poll(() => flipped(request)).toBe(false);
  });

  test("every screen is whole on the panel and the right way up, both ways up", async ({ page, request }) => {
    for (const flip of [false, true]) {
      await request.post("/api/screen", { data: { flip } });
      for (const [hash, id] of [["", "home"], ["sky", "sky"], ["alarmset", "alarmset"], ["levels", "levels"], ["logbook", "logbook"], ["code", "code"]]) {
        await open(page, hash);
        await expect(page.locator(`#${id}`)).toBeVisible();
        await page.waitForTimeout(250);
        const seen = await page.evaluate(() => {
          const st = document.getElementById("stage").getBoundingClientRect();
          const shown = [...document.querySelectorAll(".screen")].filter(e => !e.hidden).map(e => e.id);
          const bar = document.querySelector(".screen:not([hidden]) .bar").getBoundingClientRect();
          return { stage: [st.left, st.top, st.right, st.bottom, innerWidth, innerHeight].map(Math.round), shown, barLeft: Math.round(bar.left), barRight: Math.round(bar.right) };
        });
        expect(seen.shown, `${hash || "home"} flip=${flip}: one screen at a time`).toEqual([id]);
        expect(seen.stage, `${id} flip=${flip}`).toEqual([0, 0, 720, 1280, 720, 1280]);
        if (flip) expect(seen.barLeft, `${id}: the top bar is down the left-hand edge`).toBeLessThan(60);
        else expect(seen.barRight, `${id}: the top bar is down the right-hand edge`).toBeGreaterThan(660);
        await page.screenshot({ path: `test-results/portrait-${id}-${flip ? "flipped" : "up"}.png` });
      }
    }
  });
});

test.describe("the grown-up task list", () => {
  test.use({ hasTouch: true });
  test("scrolls under a finger (touch panning is on), so every Mark done can be reached", async ({ page, request }) => {
    await open(page, "logbook");
    await page.locator("#logbook [data-open=grownup]").tap();
    for (const k of "1234") await page.locator(`[data-gk="${k}"]`).tap();
    await page.locator("[data-gk=ok]").tap();
    await expect(page.locator("#guMain")).toBeVisible();
    const list = page.locator("#guTasks").locator("xpath=..");
    expect(await list.evaluate(e => e.scrollHeight > e.clientHeight), "more tasks than fit: the panel scrolls").toBe(true);
    expect(await list.evaluate(e => e.scrollTop)).toBe(0);
    // a finger can pan it: the panel scrolls, and nothing between it and the page switches touch panning off
    const panning = await list.evaluate(e => {
      const out = [];
      for (let el = e; el; el = el.parentElement) out.push(getComputedStyle(el).touchAction);
      return { overflowY: getComputedStyle(e).overflowY, touchActions: out };
    });
    expect(panning.overflowY).toBe("auto");
    expect(panning.touchActions.filter(t => /^(none|pinch-zoom|pan-x.*|manipulation pan-x)$/.test(t)), "touch-action never forbids vertical panning").toEqual([]);
    const last = page.locator("#guTasks .gu-row button").last();
    await last.scrollIntoViewIfNeeded();
    const [panel, btn] = [await list.boundingBox(), await last.boundingBox()];
    expect(btn.y + btn.height).toBeLessThanOrEqual(panel.y + panel.height + 1);
    await last.tap();
    await expect(page.locator("#guTasks .gu-row", { hasText: "MARKED DONE" })).not.toHaveCount(0);
  });
});

/* ---- tonight's one thing, the kid's window, the alarm's message, a note from a phone ---- */
test("tonight's one thing: from the strip to which way, and the window turns the dial", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await open(page);
  await expect(page.locator("#tonightBtn")).toContainText("Catch the space station");
  await expect(page.locator("#tonightBtn")).toContainText("look north-west");
  await page.locator("#tonightBtn").click();
  await expect(page.locator("#tnSide")).toContainText("Look north-west.");
  await expect(page.locator("#tnDial svg")).toHaveAttribute("aria-label", "Space station: north-west");
  await accessible(page);
  await page.getByRole("button", { name: "Which way does my window face?" }).click();
  await accessible(page);
  await page.getByRole("button", { name: "My window faces south", exact: true }).click();
  await expect(page.locator("#winSide")).toContainText("To your left is east, to your right is west, and behind you is north.");
  const box = async p => (await page.locator(`#winDial [data-point=${p}]`).boundingBox());
  const [s, n, e, w] = [await box("S"), await box("N"), await box("E"), await box("W")];
  expect(s.y).toBeLessThan(e.y); expect(e.y).toBeLessThan(n.y); expect(e.x).toBeLessThan(w.x);     // south on top, east on the left
  await page.locator("#window .back").click();
  await expect(page.locator("#tnSide")).toContainText("Look north-west: on the other side of your home.");
  await expect(page.locator("#tnSide")).toContainText("Try one that faces north-west, or go outside with a grown-up.");
  await page.locator("#tonight .back").click();
  await expect(page.locator("#home")).toBeVisible();
  await request.post("/api/window", { data: { facing: "" } });
});

test("the window is found by looking for the Sun or Moon, and a miss teaches something too", async ({ page }) => {
  await page.route("**/api/window", async route => {
    if (route.request().method() === "GET") return route.fulfill({ json: { facing: "", guide: { name: "Sun", azimuth: 180, direction: "S", word: "south" } } });
    expect(route.request().postDataJSON()).toEqual({ sees: "Sun", seen: "left" });
    return route.fulfill({ json: { ok: true, facing: "SW", word: "south-west" } });
  });
  await open(page, "window");
  await expect(page.locator("#winSide")).toContainText("Never look right at the Sun.");
  await page.getByRole("button", { name: "I can't see it from here" }).click();
  await expect(page.locator("#winMsg")).toHaveText("Then your window doesn't face south. Look again later, when it has moved.");
  await page.getByRole("button", { name: "It's to the left" }).click();
  await expect(page.locator("#winSide h1")).toHaveText("Your window faces south-west");
});

test("while it's up, the strip says NOW and the kid can log it", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await level1Done(request);
  const thing = { name: "Saturn", kind: "planet", title: "Find Saturn", look_for: "A steady light.", tomorrow: false, start: "2026-11-28T18:00-06:00",
                  until: "2026-11-28T21:00-06:00", now: true, clouds: true, direction: "S", word: "south", window: null };
  await page.route("**/api/tonight", r => r.fulfill({ json: { facing: "", thing } }));
  await open(page);
  await expect(page.locator("#tonightBtn")).toContainText("NOW");
  await page.locator("#tonightBtn").click();
  await expect(page.locator("#tnSide")).toContainText("Clouds are forecast.");
  await page.getByRole("button", { name: "I found it!" }).click();
  await expect(page.locator("#formTitle")).toBeVisible();
  await expect(page.locator("#formBody")).toContainText("WHICH PLANET?");
  await page.locator("#formClose").click();
  thing.now = false;
  await open(page, "tonight");
  await expect(page.locator("#tnSide h1")).toBeVisible();
  await expect(page.getByRole("button", { name: "I found it!" })).toHaveCount(0);          // not before it's up
});

test("no strip when there's nothing to look for, or before an alarm has been set", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { fresh: true } });
  await request.post("/api/unlock", { data: { code: "384400" } });
  for (const what of ["apod", "calendar"]) await request.post("/api/saw", { data: { what } });
  await open(page);
  await expect(page.locator("#alarmBtn")).toBeVisible();
  await expect(page.locator("#tonightBtn")).toBeHidden();
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "07:00", days: ["mon"], glow_minutes: 10 } });
  await open(page);
  await expect(page.locator("#tonightBtn")).toBeVisible();
  await page.route("**/api/tonight", r => r.fulfill({ json: { facing: "", thing: null } }));
  await open(page);
  await expect(page.locator("#featureBig")).toHaveText(/^Moon/);
  await expect(page.locator("#tonightBtn")).toBeHidden();
  await request.post("/api/demo/reset", { data: {} });
});

test("a kid types a wake-up message, and it's what the alarm says", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await open(page, "alarmset");
  await expect(page.locator("#alMessageSays")).toHaveText("Rise and shine!");
  await page.locator("#alMessage").click();
  const tap = async k => page.locator(`#tyKeys [data-ty-key="${k}"]`).click();
  await tap("H"); await tap("i"); await tap("!");                       // the first letter is a capital by itself
  await page.locator("#tyKeys [data-ty=space]").click();
  await tap("Y"); await tap("o"); await tap("x");
  await page.locator("#tyKeys [data-ty=back]").click();
  await expect(page.locator("#tyText")).toHaveText(/^Hi! Yo$/);
  await accessible(page);
  await page.keyboard.type("u <b>");                                     // a real keyboard works too
  await page.keyboard.press("Enter");
  await expect(page.locator("#typer")).toBeHidden();
  await expect(page.locator("#alMessageSays")).toHaveText("Hi! You <b>");
  await expect(page.locator("#alMsg")).toHaveText("Saved");
  await page.locator("#alMessage").click();
  await page.keyboard.type(" never mind");
  await page.locator("#tyCancel").click();
  await expect(page.locator("#alMessageSays")).toHaveText("Hi! You <b>");
  const [a] = (await (await request.get("/api/settings")).json()).alarms;
  expect(a.message).toBe("Hi! You <b>");
  await request.post("/api/alarm/settings", { data: { ...a, id: undefined, time: "18:30", days: ["sat"] } });
  await open(page);
  await expect(page.locator("#ringText")).toHaveText("Hi! You <b>");
  await expect(page.locator("#wakeNote")).toBeHidden();
  await request.post("/api/demo/reset", { data: {} });
});

test("the typing screen stops at the longest message", async ({ page }) => {
  await open(page, "alarmset");
  await page.locator("#alMessage").click();
  await page.keyboard.type("w".repeat(80));
  await expect(page.locator("#tyText")).toHaveText("w".repeat(60));
  await expect(page.locator("#tyLeft")).toHaveText("0");
  const box = await page.locator(".ty-line").boundingBox(), text = await page.locator("#tyText").boundingBox();
  expect(text.y + text.height).toBeLessThanOrEqual(box.y + box.height + 1);
  await page.locator("#tyCancel").click();
});

test("a note from a grown-up's phone: turned on behind the PIN, written on the phone, shown once when it rings", async ({ page, request, browser }) => {
  await request.post("/api/demo/reset", { data: {} });
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.locator("#guPhone").click();
  await expect(page.locator("#phBody")).toContainText("Turn on");
  await page.locator("[data-phone=phone-on]").click();
  const qr = page.locator(".ph-qr svg");
  await expect(qr).toBeVisible();
  await accessible(page);
  const frame = await page.locator(".ph-qr").boundingBox(), art = await qr.evaluate(s => { const b = s.getBBox(), v = s.viewBox.baseVal; return [b.width / v.width, v.width]; });
  expect(art[0]).toBeGreaterThan(.7); expect(frame.width).toBeGreaterThan(300);           // it fills its square, so a phone can read it
  await page.locator("#phClose").click();
  await expect(page.locator(".ph-qr")).toHaveCount(0);

  const phone = await (await browser.newContext({ viewport: { width: 390, height: 780 } })).newPage();
  await phone.goto("http://127.0.0.1:8099/#not-the-code");
  await expect(phone.locator("#say")).toHaveText("This phone's code doesn't work any more. Scan the new one on Command Center.");
  await expect(phone.locator("#form")).toBeHidden();
  await phone.close();
});

test("a slow answer never puts the phone code up after the grown-up has left", async ({ page }) => {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guMain")).toBeVisible();
  let answer; const held = new Promise(r => { answer = r; });
  await page.route("**/api/grownup", async r => { const real = await r.fetch(); await held; await r.fulfill({ response: real }); });
  await page.locator("#guPhone").click();
  await page.locator("#guBack").click();
  const done = page.waitForResponse("**/api/grownup"); answer(); await done;
  await page.waitForTimeout(200);
  await expect(page.locator("#phone")).toBeHidden();
  await page.unroute("**/api/grownup");
});

test("a note is on the ringing screen and stays until the kid leaves the wake-up screen", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:30", days: ["sat"], glow_minutes: 10 } });
  const note = "Look in your slipper <3 " + "x".repeat(130);
  await page.route("**/api/alarm", async r => r.fulfill({ json: { ...(await (await r.fetch()).json()), note } }));
  await page.route("**/api/alarm/silence", async r => r.fulfill({ json: { ...(await (await r.fetch()).json()), note } }));
  await open(page);
  await expect(page.locator("#wakeNoteSays")).toHaveText(note);
  await expect(page.locator("#ringText")).toHaveText("Rise and shine!");
  const a = await page.locator("#wakeNote").boundingBox(), b = await page.locator("#ringText").boundingBox();
  expect(a.y + a.height).toBeLessThan(b.y);
  await page.locator("#silence").click();
  await expect(page.locator("#bedSub")).toContainText("GOOD MORNING");
  await expect(page.locator("#wakeNoteSays")).toHaveText(note);
  const c = await page.locator("#wakeNote").boundingBox(), d = await page.locator("#bedClock").boundingBox();
  expect(c.y + c.height).toBeLessThan(d.y + 30);
  await page.unroute("**/api/alarm");
  await page.locator("#bedside").click({ position: { x: 640, y: 560 } });
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator("#wakeNote")).toBeHidden();
  await request.post("/api/demo/reset", { data: {} });
});

test("a failed silence says so and keeps saying so, whatever the message is", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:30", days: ["sat"], glow_minutes: 10, message: "Up!" } });
  await page.route("**/api/alarm/silence", r => r.abort());
  await open(page);
  await expect(page.locator("#ringText")).toHaveText("Up!");
  await page.locator("#silence").click();
  await expect(page.locator("#ringText")).toHaveText("Couldn't silence. Tap again!");
  await page.evaluate(() => alarmLoop());
  await page.waitForTimeout(300);
  await expect(page.locator("#ringText")).toHaveText("Couldn't silence. Tap again!");
  await request.post("/api/demo/reset", { data: {} });
});

test("a slow answer never covers a ringing alarm, or takes a kid off another screen", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await open(page);
  await expect(page.locator("#tonightBtn")).toBeVisible();
  let answer; const held = new Promise(r => { answer = r; });
  for (const p of ["tonight", "window"]) await page.route(`**/api/${p}`, async r => { await held; await r.continue().catch(() => {}); });
  await page.locator("#tonightBtn").click();
  await expect(page.locator("#tnSide h1")).toBeVisible();                   // at once, not when the answer comes
  await page.locator("#tnSide [data-open=window]").click();                   // this one has to wait
  await page.locator("#tonight .back").click();
  await page.locator("#alarmBtn").click();
  await page.locator("#alMessage").click();
  await page.keyboard.type("Half written");
  answer(); await page.waitForTimeout(500);
  await expect(page.locator("#typer")).toBeVisible();
  await expect(page.locator("#tyText")).toContainText("Half written");
  await expect(page.locator("#window")).toBeHidden();
  await page.locator("#tyCancel").click();
});

test("the note stays through a second alarm, and is gone once the kid leaves", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await request.post("/api/alarm/settings", { data: { alarms: [{ enabled: true, time: "18:30", days: ["sat"], glow_minutes: 10 }] } });
  await page.route("**/api/alarm/silence", async r => r.fulfill({ json: { ...(await (await r.fetch()).json()), note: "Slippers!" } }));
  await open(page);
  await page.locator("#silence").click();
  await expect(page.locator("#wakeNoteSays")).toHaveText("Slippers!");
  const second = mode => page.evaluate(m => alarmShow({ mode: m, progress: m === "ring" ? 1 : .5, alarm: "18:35", id: 2, date: "2026-11-28", sound: "chimes", message: "", ...(m === "ring" ? { note: "" } : {}) }), mode);
  await page.route("**/api/alarm", r => r.abort());                         // this test says what the alarm is doing
  await second("glow"); await expect(page.locator("#wakeNoteSays")).toHaveText("Slippers!");
  await second("ring"); await expect(page.locator("#wakeNoteSays")).toHaveText("Slippers!");
  await page.unroute("**/api/alarm/silence");
  await page.locator("#silence").click();
  await expect(page.locator("#bedSub")).toContainText("GOOD MORNING");
  await expect(page.locator("#wakeNoteSays")).toHaveText("Slippers!");
  await page.locator("#bedside").click({ position: { x: 640, y: 560 } });
  await second("glow"); await expect(page.locator("#wakeNote")).toBeHidden();
  await request.post("/api/demo/reset", { data: {} });
});

test("when the Sun has moved on, the window screen looks again", async ({ page }) => {
  let word = "south";
  await page.route("**/api/window", r => r.request().method() === "POST" ? r.fulfill({ status: 400, json: { error: "It has moved on. Look again." } })
    : r.fulfill({ json: { facing: "", guide: { name: "Sun", azimuth: 180, direction: "S", word } } }));
  await open(page, "window");
  await expect(page.locator("#winSide")).toContainText("The Sun is in the south right now");
  word = "south-west";
  await page.getByRole("button", { name: "Straight out" }).click();
  await expect(page.locator("#winMsg")).toHaveText("It has moved on. Look again.");
  await expect(page.locator("#winSide")).toContainText("The Sun is in the south-west right now");
});

test("a form left open never covers the ringing alarm", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: {} });
  await level1Done(request);
  await open(page, "levels");
  await page.locator("[data-id='m01-l2-moon'] [data-form=moonspot]").click();
  await expect(page.locator("#form")).toBeVisible();
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:30", days: ["sat"], glow_minutes: 10 } });
  await page.evaluate(() => alarmLoop());
  await expect(page.locator("#ring")).toBeVisible();
  await page.locator("#silence").click({ timeout: 2000 });
  await expect(page.locator("#bedSub")).toContainText("GOOD MORNING");
  await request.post("/api/demo/reset", { data: {} });
});

test("Back from the window screen works even when tonight's answer won't come", async ({ page }) => {
  await open(page, "window");
  await expect(page.locator("#winSide h1")).toBeVisible();
  await page.route("**/api/tonight", r => r.abort());
  await page.evaluate(() => loadTonight());
  await page.locator("#window .back").click();
  await expect(page.locator("#home")).toBeVisible();
});

test("while the station crosses, the screen says where it comes from, not where to look now", async ({ page }) => {
  const thing = { name: "Space station", kind: "station", title: "Catch the space station", look_for: "A bright light.", tomorrow: false, start: "2026-11-28T18:28-06:00",
                  until: "2026-11-28T18:33-06:00", now: true, clouds: false, direction: "NW", word: "north-west", window: { side: "behind", visible: false, say: "on the other side of your home" } };
  await page.route("**/api/tonight", r => r.fulfill({ json: { facing: "SE", thing } }));
  await open(page);
  await expect(page.locator("#tonightBtn")).toContainText("it comes from the north-west");
  await page.locator("#tonightBtn").click();
  await expect(page.locator("#tnSide")).toContainText("It comes from the north-west and crosses the sky.");
  await expect(page.locator("#tnSide")).not.toContainText("other side of your home");
  await expect(page.locator("#tnSide")).not.toContainText("You can't see it");
});

test("an older answer never undoes the direction the kid just picked", async ({ page }) => {
  await page.route("**/api/window", r => r.request().method() === "POST" ? r.fulfill({ json: { ok: true, facing: "S", word: "south" } }) : r.fulfill({ json: { facing: "N", guide: null } }));
  await open(page, "window");
  await expect(page.locator("#winSide h1")).toHaveText("Your window faces north");
  let answer; const held = new Promise(r => { answer = r; });
  await page.unroute("**/api/window");
  await page.route("**/api/window", async r => { if (r.request().method() === "POST") return r.fulfill({ json: { ok: true, facing: "S", word: "south" } }); await held; await r.fulfill({ json: { facing: "N", guide: null } }); });
  await page.evaluate(() => { lookAgain(); });
  await page.locator("#winDial [data-point=S]").click();
  await expect(page.locator("#winSide h1")).toHaveText("Your window faces south");
  answer(); await page.waitForTimeout(300);
  await expect(page.locator("#winSide h1")).toHaveText("Your window faces south");
});

// ---- Wi-Fi, away from home (a pretend Pi: Home Wi-Fi is remembered and connected; Grandparents has the password "grandparents") ----
async function wifiScreen(page) {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.locator("#guWifi").click();
  await expect(page.locator(".wf-net").first()).toBeVisible();
}

test("a grown-up joins another Wi-Fi network on the touchscreen, and the home network stays remembered", async ({ page }) => {
  await wifiScreen(page);
  await expect(page.locator("#wfSide .wf-now")).toHaveText("On Home Wi-Fi");
  await expect(page.locator(".wf-net .wf-name")).toHaveText([/^Home Wi-Fi\s*CONNECTED$/, /^Grandparents$/, /^Office 802.1X\s*NEEDS A USER NAME: CAN'T JOIN$/, /^Corner Cafe$/, /^Neighbour: 5G$/]);
  await expect(page.locator(".wf-net[data-ssid='Office 802.1X']")).toBeDisabled();
  await expect(page.locator(".wf-net[data-ssid='Grandparents'] .wf-lock")).toBeVisible();
  await expect(page.locator(".wf-net[data-ssid='Corner Cafe'] .wf-lock")).toHaveCount(0);
  await accessible(page);
  expect(await problems(page)).toEqual([]);

  await page.locator(".wf-net[data-ssid='Grandparents']").click();                        // a secured network that is new: ask for the password
  await expect(page.locator("#tyTitle")).toHaveText("Wi-Fi password for Grandparents");
  expect(await problems(page)).toEqual([]);
  await page.keyboard.type("not-it-1234");
  await page.locator("[data-ty=done]").click();
  await expect(page.locator("#wfMsg")).toHaveText("Couldn't join Grandparents. Is the password right?");
  await expect(page.locator("#tyText")).toHaveText("");                                    // the typed password doesn't stay on the page
  expect(await page.locator("body").innerText()).not.toContain("not-it-1234");
  await expect(page.locator("#wfSide .wf-now")).toHaveText("On Home Wi-Fi");                // a try that failed changed nothing
  await expect(page.locator("#wfSide")).not.toContainText("New password for");

  await page.locator(".wf-net[data-ssid='Grandparents']").click();
  await page.keyboard.type("grandparents");
  await page.locator("[data-ty=done]").click();
  await expect(page.locator("#wfMsg")).toHaveText("Joined Grandparents. The internet answers.");
  await expect(page.locator("#wfSide .wf-now")).toHaveText("On Grandparents");
  await expect(page.locator("#wfSide")).toContainText("Remembered: Home Wi-Fi, Grandparents.");
  await expect(page.locator(".wf-net").first()).toContainText("Grandparents");             // the one in use comes first
  await expect(page.locator(".wf-net").first()).toContainText("CONNECTED");

  await page.locator(".wf-net[data-ssid='Home Wi-Fi']").click();                           // a remembered one: no password asked for
  await expect(page.locator("#wfMsg")).toHaveText("Joined Home Wi-Fi. The internet answers.");
  await expect(page.locator("#typer")).toBeHidden();
  await expect(page.locator("#wfSide .wf-now")).toHaveText("On Home Wi-Fi");
  await page.locator(".wf-net[data-ssid='Home Wi-Fi']").click();                           // the one already in use: nothing to do
  await expect(page.locator("#wfMsg")).toHaveText("Already on Home Wi-Fi.");
  await page.locator("#wfClose").click();
  await expect(page.locator("#wifi")).toBeHidden();
});

test("an open network needs no password, and a network that isn't listed is joined by typing its name", async ({ page }) => {
  await wifiScreen(page);
  await page.locator(".wf-net[data-ssid='Corner Cafe']").click();
  await expect(page.locator("#wfMsg")).toHaveText("Joined Corner Cafe. The internet answers.");
  await page.locator("[data-wf=hidden]").click();
  await expect(page.locator("#tyTitle")).toHaveText("Network name");
  await page.keyboard.type("Nowhere");
  await page.locator("[data-ty=done]").click();
  await expect(page.locator("#tyTitle")).toHaveText("Wi-Fi password for Nowhere (none? tap Done)");
  await page.locator("[data-ty=done]").click();
  await expect(page.locator("#wfMsg")).toHaveText("Can't see Nowhere from here. Move closer, or check the name.");
  await expect(page.locator("#wfSide .wf-now")).toHaveText("On Corner Cafe");
});

test("the password keyboard types exactly what is tapped: no capital after a full stop, symbols on a second page, nothing trimmed", async ({ page }) => {
  await wifiScreen(page);
  await page.locator(".wf-net[data-ssid='Grandparents']").click();
  const text = page.locator("#tyText");
  await page.locator("[data-ty-key=a]").click();
  await page.locator("[data-ty-key='.']").click();
  await page.locator("[data-ty=space]").click();
  await page.locator("[data-ty-key=b]").click();                                          // still lower case: this is not a sentence
  await expect(text).toHaveText("a. b");
  await page.locator("[data-ty=shift]").click();
  await page.locator("[data-ty-key=C]").click();
  await expect(page.locator("[data-ty-key=c]")).toBeVisible();                              // one capital, then back to lower case
  await page.locator("[data-ty=symbols]").click();
  await expect(page.locator("[data-ty=shift]")).toHaveCount(0);
  for (const k of ["#", "\\", '"', "%"]) await page.locator("#tyKeys button", { hasText: k }).click();
  await expect(text).toHaveText('a. bC#\\"%');
  await accessible(page);
  expect(await problems(page)).toEqual([]);
  await page.locator("[data-ty=symbols]").click();
  await expect(page.locator("[data-ty-key=q]")).toBeVisible();
  await page.locator("[data-ty=space]").click(); await page.locator("[data-ty=space]").click();
  await expect(page.locator("#tyLeft")).toHaveText(String(64 - 'a. bC#\\"%'.length - 2));
  await page.keyboard.type("x".repeat(80));
  await expect(page.locator("#tyLeft")).toHaveText("0");
  const sent = page.waitForRequest(r => r.url().endsWith("/api/grownup") && /wifi-join/.test(r.postData() || ""));
  await page.locator("[data-ty=done]").click();
  expect(JSON.parse((await sent).postData()).password).toBe('a. bC#\\"%  ' + "x".repeat(64 - 'a. bC#\\"%'.length - 2));              // sent as typed, spaces and all
  await expect(page.locator("#wfMsg")).toHaveText("A Wi-Fi password is 8 to 63 characters.");      // (64 is only for the raw 64-digit kind, which this isn't)
});

test("leaving the grown-ups screen while a Wi-Fi answer is on its way never draws it afterwards", async ({ page }) => {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  let answer; const held = new Promise(r => { answer = r; });
  await page.route("**/api/grownup", async r => { if (!/"do":"wifi"/.test(r.request().postData() || "")) return r.continue(); const real = await r.fetch(); await held; await r.fulfill({ response: real }); });
  await page.locator("#guWifi").click();
  await page.locator("#wfClose").click();
  const done = page.waitForResponse("**/api/grownup"); answer(); await done;
  await page.waitForTimeout(200);
  await expect(page.locator("#wifi")).toBeHidden();
  await expect(page.locator(".wf-net")).toHaveCount(0);
  await page.unroute("**/api/grownup");
});

test("a Pi that won't let Command Center change Wi-Fi says so instead of showing a list that can't work", async ({ page }) => {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.route("**/api/grownup", r => /"do":"wifi"/.test(r.request().postData() || "")
    ? r.fulfill({ json: { ok: true, wifi: { supported: true, can: false, connected: null, saved: [], networks: [] } } }) : r.continue());
  await page.locator("#guWifi").click();
  await expect(page.locator("#wfList")).toContainText("won't let Command Center change Wi-Fi");
  await expect(page.locator("#wfList")).toContainText("skywave-doctor");
  await expect(page.locator(".wf-net")).toHaveCount(0);
  await page.unroute("**/api/grownup");
});

// ---- software updates: what is installed, and a look now ----
async function updateScreen(page) {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.locator("#guUpdate").click();
  await expect(page.locator("#upNow")).toHaveText("Skywave build 56");
}

test("a grown-up checks for updates: it shows the build and what the look found", async ({ page }) => {
  await updateScreen(page);
  await expect(page.locator("#upLast")).toContainText("hasn't looked for an update yet");
  await page.locator("#upCheck").click();
  await expect(page.locator("#upLast")).toContainText("Last looked");
  await expect(page.locator("#upLast")).toContainText("up to date (build 56)");
  await expect(page.locator("#upCheck")).toBeEnabled();
  await page.locator("#upClose").click();
  await expect(page.locator("#upd")).toBeHidden();
});

test("a look that takes the Pi a while is waited for, and the answer shown when it comes", async ({ page }) => {
  await updateScreen(page);
  let asked = false, polls = 0;
  await page.route("**/api/grownup", async r => {
    const body = r.request().postData() || "";
    const update = u => r.fulfill({ json: { ok: true, update: { build: 56, channel: "stable", ...u } } });
    if (/"do":"update-check"/.test(body)) { asked = true; return update({ checked: "2026-12-26T21:00:00+00:00", result: "up to date (build 56)", asking: true }); }
    if (/"do":"update"/.test(body) && asked) return update(++polls < 2 ? { checked: "2026-12-26T21:00:00+00:00", result: "up to date (build 56)", asking: true }
      : { checked: "2026-12-26T21:00:00+00:00", result: "installed build 57 (was 56)", asking: false });      // the same note time is fine: it is "asking" that says when it is over
    return r.continue();
  });
  await page.locator("#upCheck").click();
  await expect(page.locator("#upCheck")).toBeDisabled();
  await expect(page.locator("#upMsg")).toContainText("Looking for an update");
  await expect(page.locator("#upLast")).toContainText("installed build 57 (was 56)", { timeout: 15000 });
  await expect(page.locator("#upCheck")).toBeEnabled();
  await page.unroute("**/api/grownup");
});

test("leaving the update screen while a look is on its way never draws it afterwards", async ({ page }) => {
  await updateScreen(page);
  await page.route("**/api/grownup", r => /"do":"update-check"/.test(r.request().postData() || "")
    ? r.fulfill({ json: { ok: true, update: { build: 56, channel: "stable", checked: "2026-12-26T21:00:00+00:00", result: "x", asking: true } } }) : r.continue());
  await page.locator("#upCheck").click();
  await page.locator("#upClose").click();
  await expect(page.locator("#upd")).toBeHidden();
  await page.waitForTimeout(3500);
  await expect(page.locator("#upd")).toBeHidden();
  await expect(page.locator("#upMsg")).toHaveText("");
  await page.unroute("**/api/grownup");
});

test("a look that could not reach the internet says so in plain words, and a failed first load can be tried again", async ({ page }) => {
  await open(page, "grownup");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  let fail = true;
  await page.route("**/api/grownup", r => {
    if (!/"do":"update"/.test(r.request().postData() || "")) return r.continue();
    return fail ? r.fulfill({ status: 500, json: { error: "Couldn't look." } })
      : r.fulfill({ json: { ok: true, update: { build: 56, channel: "stable", checked: "2026-12-26T21:00:00+00:00", result: "could not check: <urlopen error [Errno -3] Temporary failure in name resolution>", asking: false } } });
  });
  await page.locator("#guUpdate").click();
  await expect(page.locator("#upMsg")).toHaveText("Couldn't look.");
  await expect(page.locator("#upCheck")).toBeEnabled();                       // not stuck: it can be tried again
  fail = false;
  await page.locator("#upClose").click();
  await page.locator("#guUpdate").click();
  await expect(page.locator("#upLast")).toContainText("couldn't reach the internet to check");
  await expect(page.locator("#upLast")).not.toContainText("urlopen");
  await page.unroute("**/api/grownup");
});
