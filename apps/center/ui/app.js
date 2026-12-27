/* Command Center touchscreen. Plain JS, no build step, so it runs as-is in Chromium on the Pi. */
const $ = id => document.getElementById(id);
/* Once this screen has drawn (and its stylesheet came with it) the "starting" cover (index.html) goes, and the Pi's watchdog
   hears every 30 seconds that the screen is alive. A browser that stays silent is started again (skywave_center/kiosk.py `watch`). */
const alive = () => fetch("/api/alive").catch(() => {});
/* Redraw only what changed, so a refresh doesn't blink or play an entrance again. */
const paint = (el, html) => { if (el.painted !== html) { el.innerHTML = html; el.painted = html; } };
const api = path => fetch(path).then(r => r.ok ? r.json() : Promise.reject(r.status));
/* POST JSON; always resolves, with the server's answer (errors carry {error: "words for a person"}). */
const post = (path, body = {}) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
  .then(async r => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) }))
  .catch(() => ({ ok: false, status: 0, data: { error: "Command Center isn't answering. Try again." } }));
let NOW_OFFSET = 0, FROZEN = null;   // live: offset to the Pi's clock. demo: the server's frozen moment
const now = () => FROZEN ? new Date(FROZEN) : new Date(Date.now() + NOW_OFFSET);
/* Everything from a feed (NASA, launches, weather) is text, never markup. */
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = u => /^https:\/\/[^\s"'<>]+$/.test(u || "") ? u : "";
const tz = { zone: undefined };
const fmtTime = iso => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone });
const fmtDay = iso => new Date(iso).toLocaleDateString("en-US", { weekday: "short", timeZone: tz.zone });
const fmtDate = ymd => { const [y, m, d] = ymd.split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" }); };

/* ---- fit the 1280x720 stage to whatever window it is in ----
   The Touch Display 2 is a portrait panel (720x1280). In a window that is taller than wide the stage turns a
   quarter turn to stand upright on it, and "Turn screen around" (a grown-up setting, kept on the device) adds a
   half turn for a panel mounted the other way up. The browser maps touches through the turn by itself; code that
   reads raw pointer positions uses toStage() below. */
let FLIP = false; try { FLIP = localStorage.getItem("flip") === "1"; } catch (e) {}      // the last answer, so the first paint is right
const FIT = { s: 1, tx: 0, ty: 0, rot: 0 };
function fit() {               // scaled from its top-left corner and placed in the middle: never cut off at any size
  const W = innerWidth, H = innerHeight, rot = ((H > W ? 90 : 0) + (FLIP ? 180 : 0)) % 360, sideways = rot % 180 === 90;
  const s = Math.min(W / (sideways ? 720 : 1280), H / (sideways ? 1280 : 720));
  const [tx, ty] = { 0: [(W - 1280 * s) / 2, (H - 720 * s) / 2], 90: [(W + 720 * s) / 2, (H - 1280 * s) / 2],
                     180: [(W + 1280 * s) / 2, (H + 720 * s) / 2], 270: [(W - 720 * s) / 2, (H + 1280 * s) / 2] }[rot];
  Object.assign(FIT, { s, tx, ty, rot });
  const st = $("stage").style; st.left = st.top = "0px"; st.transform = `translate(${tx}px, ${ty}px) rotate(${rot}deg) scale(${s})`;
}
function toStage(x, y) {       // a screen position (clientX, clientY) as a position on the 1280x720 stage
  const a = FIT.rot * Math.PI / 180, c = Math.cos(a), n = Math.sin(a), dx = x - FIT.tx, dy = y - FIT.ty;
  return { x: (dx * c + dy * n) / FIT.s, y: (-dx * n + dy * c) / FIT.s };
}
addEventListener("resize", fit); fit();

/* ---- moon drawing: lit side on the right while waxing (northern hemisphere) ---- */
function moonSvg(k, waxing, cls = "") {
  const r = 20, c = 22, rx = (r * Math.abs(1 - 2 * k)).toFixed(2), gib = k > .5;
  const a = waxing ? 1 : 0, b = waxing ? (gib ? 1 : 0) : (gib ? 0 : 1);
  const lit = k > .995 ? `<circle cx="${c}" cy="${c}" r="${r}" fill="#F4ECD0"/>` : k < .005 ? "" :
    `<path d="M${c} ${c - r} A${r} ${r} 0 0 ${a} ${c} ${c + r} A${rx} ${r} 0 0 ${b} ${c} ${c - r} Z" fill="#F4ECD0"/>`;
  return `<svg class="${cls}" viewBox="0 0 44 44" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${r}" fill="#24344C" stroke="#3B5374"/>${lit}</svg>`;
}
const EV = {
  rocket: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2c3.2 2.2 4.5 5.8 4 10.5l-1.8 3.5H9.8L8 12.5C7.5 7.8 8.8 4.2 12 2z"/><circle cx="12" cy="9" r="1.6"/><path d="M8.2 12.5 5 15.5v3l3.6-2.4M15.8 12.5l3.2 3v3l-3.6-2.4M10.5 19.5 12 22l1.5-2.5"/></svg>`,
  meteor: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16.5 9.5 1.2 2.6 2.8.3-2.1 1.9.6 2.8-2.5-1.4-2.5 1.4.6-2.8-2.1-1.9 2.8-.3z" fill="currentColor"/><path d="M3 3l8 6M5 9.5l5 3.5M9 2.5l3.5 5"/></svg>`
};
/* the sky calendar's marks: a sparkle for the best nights (clear and little moonlight), an outline sparkle for
   dark-moon nights the forecast doesn't reach yet, a cloud for dark nights the forecast says are cloudy */
const SKY_MARK = {
  best: `<svg class="mk best" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 2.5l1.9 6.6 6.6 1.9-6.6 1.9L10 19.5l-1.9-6.6L1.5 11l6.6-1.9z" fill="currentColor"/><path d="M19 14l.9 2.6 2.6.9-2.6.9L19 21l-.9-2.6-2.6-.9 2.6-.9z" fill="currentColor"/></svg>`,
  maybe: `<svg class="mk maybe" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 2.5l1.9 6.6 6.6 1.9-6.6 1.9L10 19.5l-1.9-6.6L1.5 11l6.6-1.9z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>`,
  cloudy: `<svg class="mk cloudy" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.4A3.4 3.4 0 0 0 7 18.5z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>`
};
const SKY_LABEL = { best: "Best night for stars: clear, little moonlight", maybe: "Little moonlight; clouds not forecast yet", cloudy: "Little moonlight, but cloudy" };
const GEAR_ICON = { rain: "i-umbrella", snow: "i-snow", coat: "i-jacket", jacket: "i-jacket", tshirt: "i-jacket" };

/* ---- navigation ---- */
function show(id) {
  if (id === "home" && !REVEAL.awake) return openCode(true);       // nothing else until the Mission 1 code is typed
  if (id !== "grownup") { closePhone(); closeWifi(); closeUpdate(); }
  if (id !== "alarmset") closeTyper();
  if (id === "bedside") { $("pop").hidden = $("form").hidden = true; F = null; holdCheers(true); }  // an alarm: good news waits until it's over
  else if (id !== "sky") closePop();
  if (id !== "alarmset" && (PREVIEWING || Object.keys(PAUSED_AT).length)) { stopPreview(true); }
  for (const s of document.querySelectorAll(".screen")) s.hidden = s.id !== id;
}
document.addEventListener("click", e => { const g = e.target.closest("[data-go]"); if (g) show(g.dataset.go); });

/* ---- home ---- */
let MISSIONS = Array.from({ length: 12 }, (_, i) => `Mission ${i + 1}`);   // names come from the kit, via /api/status
let ACTIVATION = {}, NOTE = {};          // mission number -> "live" | "waiting" | "locked", from /api/status
function drawTiles(unlocked) {
  const st = n => ACTIVATION[n] || (n <= unlocked ? "live" : "locked");
  paint($("tiles"), MISSIONS.map((name, i) => {
    const n = i + 1, s = st(n);
    if (s === "live") return `<button class="tile" type="button" data-go="sky"><svg><use href="#i-moon"/></svg>${esc(name)}${starsFor(n)}</button>`;
    if (s === "waiting") return `<div class="tile waiting"><svg><use href="#i-moon"/></svg>${esc(name)}<small>${esc(NOTE[n] || "Asleep until your hardware is on")}</small><button class="plug" type="button" data-plug="${n}"${NOTE[n] ? " data-anyway" : ""}>${NOTE[n] ? "IT IS PLUGGED IN" : "PLUGGED IN"}</button></div>`;
    return `<button class="tile locked" type="button" data-code aria-label="Mission ${n}: locked. Type its code"><svg><use href="#i-lock"/></svg>${String(n).padStart(2, "0")}</button>`;
  }).join(""));
  $("powers").textContent = `POWERS ${MISSIONS.filter((_, i) => st(i + 1) === "live").length}/12`;
}
$("tiles").addEventListener("click", async e => {
  if (e.target.closest("[data-code]")) return openCode();      // a later mission's code is typed by tapping its patch
  const b = e.target.closest("[data-plug]"); if (!b) return;
  const n = Number(b.dataset.plug);
  const r = await post("/api/ready", { mission: n, anyway: "anyway" in b.dataset });
  NOTE[n] = r.data.can_override ? r.data.say : "";      // can't see it: say so, and offer "it is plugged in" (never a lockout)
  await loadActivation();
});
async function loadActivation() {
  try { const s = await api("/api/status"); ACTIVATION = s.activation || {}; applyReveal(s.reveal); } catch (e) {}
  drawTiles(1);
}
/* ---- one thing at a time: what the kid has earned so far (reveal.py decides) ----
   Command Center starts with just the code pad; each step of Mission 1 adds one thing. A part that just appeared
   pulses until it is tapped, and says what it is. */
let REVEAL = { awake: true, moons: true, alarm: true, more: true };     // until the server says
let KNOWN = null;                       // what was shown last, so a new part can be announced once
const PARTS = { moons: ["#moonRow"], alarm: ["#alarmBtn"], more: ["#logbookBtn", "#levelsBtn", "#skyStats", "#skyListPanel", "#tiles"] };
const NEWS_OF = { moons: "New: the moon calendar", alarm: "New: your alarm clock", more: "New: logbook, levels and missions" };
function applyReveal(next) {
  if (!next) return;
  const before = KNOWN; KNOWN = REVEAL = next;
  if (!REVEAL.more && $("guBack").dataset.go === "logbook") { $("guBack").dataset.go = "home"; $("guBack").textContent = "◀ Back"; }
  const hide = (sel, off) => { for (const el of document.querySelectorAll(sel)) el.hidden = off; };
  hide("#alarmBtn", !REVEAL.alarm);
  hide("#logbookBtn, #levelsBtn, #skyStats, #skyListPanel, #tiles, #powers", !REVEAL.more);
  hide("#moonRow", !REVEAL.moons);
  drawTonight();
  $("sky").classList.toggle("full", REVEAL.more);       // tonight's moon fills the side until the rest arrives
  if (!REVEAL.more) { $("news").hidden = true; $("gearChip").hidden = true; }
  if (!before) return;
  for (const [k, sels] of Object.entries(PARTS)) {
    if (REVEAL[k] && !before[k]) {
      for (const sel of sels) for (const el of document.querySelectorAll(sel)) el.classList.add("fresh");
      cheer([NEWS_OF[k]]);
      if (k === "more") loadGear();
    }
  }
}
document.addEventListener("click", e => { const f = e.target.closest(".fresh"); if (f) f.classList.remove("fresh"); }, true);

/* ---- the reveal: a right code breaks the keypad apart, each mission in its own way ----
   The screen underneath changes at once; what flies apart is a copy laid on top, which lets taps through. */
const CODE_FX = { 1: "explode", 2: "takeoff", 3: "rain", 4: "dissolve", 5: "spiral", 6: "ripple",
                  7: "switch-off", 8: "shrink", 9: "warp", 10: "crumble", 11: "flip", 12: "scatter" };
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/* One piece's way out. p: its place (dx, dy from the pad's middle), its turn (i), and two numbers of chance. */
const FX = {
  explode: p => [[{ transform: "none", opacity: 1 }, { transform: "scale(.82)", offset: .14 }, { transform: `translate(${p.dx * 3}px, ${p.dy * 3}px) rotate(${(p.a - .5) * 500}deg) scale(1.35)`, opacity: 1, offset: .6 },
    { transform: `translate(${p.dx * 6}px, ${p.dy * 6}px) rotate(${(p.a - .5) * 1000}deg) scale(1.7)`, opacity: 0 }], 0, 1100, "cubic-bezier(.25,.55,.45,1)"],
  takeoff: p => [[{ transform: "none" }, { transform: "translate(-24px, 14px) rotate(-6deg)", offset: .25 }, { transform: "translate(1100px, -760px) rotate(28deg) scale(.6)", opacity: 0 }], p.i * 55, 800, "cubic-bezier(.5,0,.9,.5)"],
  rain: p => [[{ transform: "none" }, { transform: "scale(.55, 1.5)", offset: .2 }, { transform: "translate(0, 820px) scale(.35, 2.2)", opacity: .2 }], p.a * 500, 650, "cubic-bezier(.55,0,1,.45)"],
  dissolve: p => [[{ filter: "blur(0)", opacity: 1, transform: "none" }, { filter: "blur(16px)", opacity: 0, transform: `translate(${(p.a - .5) * 40}px, ${(p.b - .5) * 40}px) scale(1.25)` }], p.b * 650, 650, "ease-in-out"],
  spiral: p => [[{ transform: "none" }, { transform: `translate(${-p.dx * .4 - p.dy}px, ${-p.dy * .4 + p.dx}px) rotate(220deg) scale(.7)`, offset: .5 }, { transform: `translate(${-p.dx}px, ${-p.dy}px) rotate(620deg) scale(0)`, opacity: 0 }], p.i * 20, 1000, "ease-in"],
  ripple: p => [[{ transform: "none" }, { transform: "scale(1.35)", offset: .35 }, { transform: "scale(0)", opacity: 0 }], Math.hypot(p.dx, p.dy) * 2.4, 560, "ease-in-out"],
  "switch-off": p => [[{ transform: "none", filter: "brightness(1)" }, { transform: `translate(0, ${-p.dy}px) scale(1.15, .05)`, filter: "brightness(3)", offset: .55 }, { transform: `translate(${-p.dx}px, ${-p.dy}px) scale(.02, .02)`, opacity: 0, filter: "brightness(4)" }], 0, 800, "cubic-bezier(.6,0,.4,1)"],
  shrink: p => [[{ transform: "none" }, { transform: "scale(1.25)", offset: .35 }, { transform: "scale(0)", opacity: 0 }], p.i * 95, 300, "ease-in"],
  warp: p => [[{ transform: "none" }, { transform: `translate(${p.dx * 3}px, ${p.dy * 3}px) scale(6)`, opacity: 0 }], p.a * 220, 800, "cubic-bezier(.6,0,.9,.4)"],
  crumble: p => [[{ transform: "none" }, { transform: `translate(${(p.a - .5) * 14}px, 6px) rotate(${(p.b - .5) * 14}deg)`, offset: .2 }, { transform: `translate(${(p.a - .5) * 160}px, 760px) rotate(${(p.b - .5) * 220}deg)`, opacity: .6 }], (200 - p.dy) * 1.3 + p.a * 120, 800, "cubic-bezier(.5,0,1,.6)"],
  flip: p => [[{ transform: "perspective(500px) rotateY(0)" }, { transform: "perspective(500px) rotateY(90deg) scale(.9)", opacity: 0 }], p.i * 70, 340, "ease-in"],
  scatter: p => [[{ transform: "none" }, { transform: "scale(.85)", offset: .2 }, { transform: `translate(${Math.cos(p.a * 6.3) * 900}px, ${Math.sin(p.a * 6.3) * 640}px) rotate(${(p.b - .5) * 200}deg)`, opacity: 0 }], p.b * 260, 700, "cubic-bezier(.5,0,.8,.3)"],
};
/* Call while the code screen is still up (it copies what is there). Returns how long it runs, in ms. */
function codeEffect(mission, digits) {
  const name = CODE_FX[mission];
  if (!name || calm() || $("code").hidden) return 0;
  const stage = $("stage");
  const at = el => { let x = 0, y = 0; for (let e = el; e && e !== stage; e = e.offsetParent) { x += e.offsetLeft; y += e.offsetTop; } return { x, y, w: el.offsetWidth, h: el.offsetHeight }; };
  const layer = document.createElement("div"), curtain = document.createElement("div");
  layer.className = "fx"; layer.dataset.fx = name; layer.setAttribute("aria-hidden", "true"); curtain.className = "fx-curtain"; layer.append(curtain);
  const pad = at($("pad")), show = at($("codeShow")), cx = pad.x + pad.w / 2, cy = pad.y + pad.h / 2;
  const typed = [...digits].map((d, j) => { const b = document.createElement("b"); b.textContent = d; b.className = "fx-digit"; return { node: b, x: show.x + show.w / 2 + (j - digits.length / 2) * 50, y: show.y, w: 50, h: show.h }; });
  const keys = [...$("pad").children].map(k => ({ node: k.cloneNode(true), ...at(k) }));
  let total = 0;
  [...typed, ...keys].forEach((piece, i) => {
    const box = document.createElement("div");
    box.className = "fx-piece"; box.append(piece.node);
    Object.assign(box.style, { left: piece.x + "px", top: piece.y + "px", width: piece.w + "px", height: piece.h + "px" });
    layer.append(box);
    const [frames, delay, duration, easing] = FX[name]({ i, dx: piece.x + piece.w / 2 - cx, dy: piece.y + piece.h / 2 - cy, a: Math.random(), b: Math.random() });
    box.animate(frames, { delay, duration, easing, fill: "both" });
    total = Math.max(total, delay + duration);
  });
  curtain.animate([{ opacity: 1 }, { opacity: 1, offset: .25 }, { opacity: 0 }], { duration: Math.max(600, total * .75), fill: "both" });
  if (name === "explode") {                                            // a flash and a shock ring from the middle
    const ring = document.createElement("div"); ring.className = "fx-flash"; ring.style.left = cx + "px"; ring.style.top = cy + "px"; layer.append(ring);
    ring.animate([{ transform: "translate(-50%, -50%) scale(.05)", opacity: 0 }, { opacity: 1, offset: .18 }, { transform: "translate(-50%, -50%) scale(3)", opacity: 0 }], { delay: 120, duration: 750, easing: "ease-out", fill: "both" });
  }
  stage.append(layer);
  setTimeout(() => layer.remove(), total + 80);
  return total;
}
/* A short entrance for what was under the keypad. */
function arrive(el, delay = 0) {
  if (!el || calm()) return;
  el.animate([{ transform: "scale(.86)", opacity: 0 }, { transform: "scale(1.02)", opacity: 1, offset: .7 }, { transform: "none", opacity: 1 }], { duration: 520, delay, easing: "ease-out", fill: "backwards" });
}

/* ---- mission code pad ---- */
let CODE = "", FIRST_CODE = false;       // FIRST_CODE: Mission 1's, before anything else is on the screen
function openCode(first = false) {
  FIRST_CODE = first === true; CODE = ""; drawCode();
  $("codeSay").textContent = FIRST_CODE ? "Type your Mission 1 code from the mission book." : "Type the code from your mission book.";
  $("codeBack").hidden = FIRST_CODE;
  $("codeGrown").hidden = !FIRST_CODE;           // grown-ups can still get to setup from the very first screen
  show("code");
}
$("pad").addEventListener("click", async e => {
  const k = e.target.closest("[data-k]")?.dataset.k; if (!k) return;
  if (k === "del") CODE = CODE.slice(0, -1);
  else if (k === "go") {
    if (!CODE) return;
    const typed = CODE, before = { ...ACTIVATION };
    const r = await post("/api/unlock", { code: typed });
    CODE = "";
    $("codeSay").textContent = r.data.say || r.data.error || "Try again.";
    if (r.ok) {
      await loadActivation();
      const n = r.data.mission;
      if (before[n] !== "live" && before[n] !== "waiting") return revealFrom(n, typed, r.data.say);      // newly woken
    } else shake($("codeShow"));
  } else if (k !== "go" && k !== "del" && CODE.length < 6) CODE += k;
  drawCode();
});
function drawCode() { paint($("codeShow"), [...CODE].map(d => `<i>${d}</i>`).join("") || "&nbsp;"); }
function shake(el) { if (!calm()) el.animate([0, -14, 12, -9, 6, 0].map(x => ({ transform: `translateX(${x}px)` })), { duration: 380 }); }
function revealFrom(mission, digits, say) {
  paint($("codeShow"), "&nbsp;");
  const ms = codeEffect(mission, digits);
  show("home"); refreshAll();
  if (!ms) return cheer([say]);
  tone(.1, 196, .5);                                                          // a low thump, then the cheer's two notes
  const tile = [...$("tiles").children][mission - 1];
  arrive(mission === 1 ? $("feature") : tile, ms * .3);
  setTimeout(() => cheer([say]), ms * .8);
}
$("feature").addEventListener("click", () => show("sky"));
function tick() {
  $("clock").textContent = "COMMAND CENTER · " + now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone });
}

/* ---- gear up ---- */
async function loadGear() {
  try {
    const g = await api("/api/gear");
    const has = !!(g.items && g.items.length);
    $("gearChip").hidden = !has || !REVEAL.more;
    if (!has) { $("wakeGear").innerHTML = ""; return; }
    const icon = GEAR_ICON[g.icon] || "i-jacket";
    $("gearChip").innerHTML = `<svg><use href="#${icon}"/></svg>${esc(g.chip)}`;
    $("gearChip").title = g.headline + ". " + g.detail;
    $("wakeGear").innerHTML = `<svg><use href="#${icon}"/></svg><div><b>${esc(g.headline)}</b><span>${esc(g.detail)}</span></div>`;
  } catch (e) { $("gearChip").hidden = true; $("wakeGear").innerHTML = ""; /* no forecast: no advice, not old advice */ }
}

/* ---- times as the screens show them ---- */
const toMin = t => +t.slice(0, 2) * 60 + +t.slice(3, 5);
const hhmm = m => { m = ((m % 1440) + 1440) % 1440; return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0"); };
const clock12 = t => { const h = +t.slice(0, 2); return `${h % 12 || 12}:${t.slice(3, 5)} ${h < 12 ? "AM" : "PM"}`; };
document.addEventListener("click", e => { const o = e.target.closest("[data-open]"); if (o) OPEN[o.dataset.open](); });

/* ---- alarm settings: the kid's own; no PIN. Up to five alarms (school days, weekends, late-start Fridays...),
   each on or off. Every change saves itself a moment later: there's no Save button to forget. ---- */
const DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const SOUND_NAMES = { chimes: "Chimes", birds: "Birdsong", beeper: "Beeper", morse: "Morse code", reveille: "Reveille", morning: "Morning Mood", aria: "Bach piano", march: "Brass march" };
let ALARMS = [], PICKED = 0, MAX_ALARMS = 5, GLOWS = [0, 5, 10, 15, 20, 30], SOUND_CHOICES = Object.keys(SOUND_NAMES), SLOTS = {}, SAVING = null;
const cap = d => d[0].toUpperCase() + d.slice(1, 3);
function daysText(days) {
  const on = DAY_NAMES.filter(d => days.includes(d));
  if (!on.length) return "NO DAYS YET";
  if (on.length === 7) return "EVERY DAY";
  if (on.join() === "mon,tue,wed,thu,fri") return "WEEKDAYS";
  if (on.join() === "sat,sun") return "WEEKENDS";
  const i = on.map(d => DAY_NAMES.indexOf(d));
  if (on.length >= 3 && i.at(-1) - i[0] === on.length - 1) return `${cap(on[0])}–${cap(on.at(-1))}`.toUpperCase();
  return on.map(cap).join(" ").toUpperCase();
}
const picked = () => ALARMS[PICKED];

/* A wheel: drag it up or down (it keeps going a little when flicked, then settles on a number), tap the
   number above or below, or use the arrow keys. Wraps around, like a real one. */
function wheel(el, onSet, wrap = true) {          // wrap: false for a short list like AM/PM, with nothing past either end
  const H = 96, w = { values: [0], pos: 0, anim: 0, ctx: null, pending: null };
  el.innerHTML = "<span></span>".repeat(5);
  const items = [...el.children];
  const mod = i => ((i % w.values.length) + w.values.length) % w.values.length;
  const inside = p => wrap ? p : Math.max(0, Math.min(w.values.length - 1, p));
  w.fmt = v => String(v);
  w.draw = () => {
    const base = Math.round(w.pos);
    items.forEach((s, k) => {
      const i = base + k - 2, d = i - w.pos, a = Math.min(1, Math.abs(d));
      s.textContent = wrap || (i >= 0 && i < w.values.length) ? w.fmt(w.values[mod(i)]) : "";
      s.style.transform = `translateY(${d * H}px) scale(${1 - .3 * a})`;
      s.style.opacity = 1 - .55 * a;
    });
    const at = mod(Math.round(w.pos)), v = w.values[at];
    el.setAttribute("aria-valuetext", w.fmt(v)); el.setAttribute("aria-valuenow", Number.isFinite(+v) ? v : at);     // AM/PM: its place
  };
  /* A spin belongs to the alarm it started on (ctx). Showing another alarm mid-spin finishes the spin for
     the first one at once, so it lands on the right alarm and nothing carries over to the next. */
  const commit = () => { const p = w.pending; if (!p) return; w.pending = null; cancelAnimationFrame(w.anim); onSet(w.values[mod(p.target)], p.ctx); };
  w.set = (values, v, ctx) => {
    if (ctx === w.ctx && (drag || w.pending)) { w.values = values; return; }   // a redraw (a save coming back) never takes the wheel from a finger
    commit(); drag = null; w.ctx = ctx; w.values = values; w.pos = Math.max(0, values.indexOf(v)); w.draw();
  };
  const settle = (target, ctx = w.ctx) => {
    target = inside(target);
    cancelAnimationFrame(w.anim);
    w.pending = { target, ctx };
    const from = w.pos, t0 = performance.now(), len = Math.min(450, 120 + 90 * Math.abs(target - from));
    const step = t => {
      const k = Math.min(1, (t - t0) / len); w.pos = from + (target - from) * (1 - (1 - k) ** 3); w.draw();
      if (k < 1) w.anim = requestAnimationFrame(step);
      else { w.pos = mod(target); w.draw(); commit(); }
    };
    w.anim = requestAnimationFrame(step);
  };
  let drag = null;
  el.addEventListener("pointerdown", e => {
    cancelAnimationFrame(w.anim); w.pending = null; el.setPointerCapture(e.pointerId);
    const y = toStage(e.clientX, e.clientY).y;
    drag = { y, pos: w.pos, moved: 0, ctx: w.ctx, track: [[e.timeStamp, y]] };
  });
  el.addEventListener("pointermove", e => {
    if (!drag) return;
    const y = toStage(e.clientX, e.clientY).y;
    drag.moved = Math.max(drag.moved, Math.abs(y - drag.y));
    w.pos = inside(drag.pos - (y - drag.y) / H); w.draw();
    drag.track = [...drag.track.slice(-4), [e.timeStamp, y]];
  });
  const end = e => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved < 8) {                                       // a tap: above the middle goes back one, below forward one
      const r = el.getBoundingClientRect(), y = toStage(e.clientX, e.clientY).y - toStage(r.left + r.width / 2, r.top + r.height / 2).y;
      return settle(Math.round(w.pos) + (Math.abs(y) < H / 2 ? 0 : Math.sign(y)), d.ctx);
    }
    const [[t0, y0], [t1, y1]] = [d.track[0], d.track.at(-1)];
    const speed = t1 > t0 ? -(y1 - y0) / (t1 - t0) / H : 0;   // numbers per ms; a flick carries on a bit
    settle(Math.round(w.pos + Math.max(-6, Math.min(6, speed * 220))), d.ctx);
  };
  el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
  el.addEventListener("keydown", e => {
    const k = { ArrowUp: 1, ArrowDown: -1, PageUp: 3, PageDown: -3 }[e.key];
    if (k) { e.preventDefault(); settle(Math.round(w.pos) + k); }
  });
  /* A plugged-in or Bluetooth mouse: click and drag works like a finger (pointer events cover both), and the
     scroll wheel turns it one number per notch. A trackpad's smooth scroll adds up to a notch at a time. */
  let scrolled = 0;
  el.addEventListener("wheel", e => {
    e.preventDefault();
    scrolled += e.deltaMode === 1 ? e.deltaY * 40 : e.deltaY;          // lines (some mice) or pixels
    const notches = Math.trunc(scrolled / 40);
    if (!notches) return;
    scrolled -= notches * 40;
    settle((w.pending ? w.pending.target : Math.round(w.pos)) + Math.max(-3, Math.min(3, notches)));
  }, { passive: false });
  w.finish = commit;
  return w;
}
const MINUTES = [...Array(12).keys()].map(i => i * 5), HOURS = [12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const hourWheel = wheel($("alHour"), (h, a) => { if (!a) return; const m = toMin(a.time); setTime(a, (h % 12 + (m >= 720 ? 12 : 0)) * 60 + m % 60); });
const minWheel = wheel($("alMin"), (mm, a) => { if (!a) return; const m = toMin(a.time); setTime(a, m - m % 60 + mm); });
const ampmWheel = wheel($("alAmpm"), (p, a) => { if (!a) return; const m = toMin(a.time); if ((p === "PM") !== (m >= 720)) setTime(a, m + 720); }, false);
minWheel.fmt = v => String(v).padStart(2, "0");
function setTime(a, m) { if (hhmm(m) === a.time || !ALARMS.includes(a)) return; a.time = hhmm(m); changed(); }
const ODD = new WeakMap();                  // an alarm's minutes or glow from before, off the usual steps: kept on offer

async function openAlarm() {
  await SAVE_CHAIN;                                         // a save still on its way: read what it saved
  let f; try { f = await api("/api/settings"); } catch (e) { return; }
  ALARMS = (f.alarms || [f.alarm]).map(a => ({ ...a, days: [...a.days] }));
  for (const a of ALARMS) ODD.set(a, { min: toMin(a.time) % 60 });
  delete $("alRemove").dataset.sure;
  MAX_ALARMS = f.max_alarms || 5; GLOWS = f.glow_choices; SOUND_CHOICES = f.sound_choices || SOUND_CHOICES;
  PICKED = 0; SLOTS = {}; $("alMsg").textContent = "";
  try { const a = await api("/api/alarm"); for (const x of a.slots || []) SLOTS[x.id] = x.next; } catch (e) {}
  drawAlarm(); show("alarmset");
}
function drawAlarm() {
  const was = document.activeElement, key = was && $("alarmset").contains(was)   // keep the keyboard where it was
    ? ["day", "sound", "slot", "slotOn"].map(k => was.dataset[k] !== undefined ? `[data-${k.replace(/[A-Z]/g, c => "-" + c.toLowerCase())}="${was.dataset[k]}"]` : "").find(Boolean) || (was.id ? "#" + was.id : null) : null;
  drawAlarmNow();
  if (key && document.activeElement !== was) { const again = $("alarmset").querySelector(key); if (again) again.focus(); }
}
function drawAlarmNow() {
  $("alEdit").hidden = !ALARMS.length; $("alNone").hidden = !!ALARMS.length;
  $("alSlots").innerHTML = ALARMS.map((a, i) => `<div class="slot${i === PICKED ? " on-screen" : ""}${a.enabled ? "" : " off"}">
      <button type="button" class="slot-pick" data-slot="${i}" aria-pressed="${i === PICKED}" aria-label="Alarm ${clock12(a.time)}, ${daysText(a.days).toLowerCase()}"><b>${clock12(a.time).replace(/ (AM|PM)$/, "<small>$1</small>")}</b><span>${daysText(a.days)}</span></button>
      <button type="button" class="switch" data-slot-on="${i}" role="switch" aria-checked="${a.enabled}" aria-label="Alarm ${clock12(a.time)}"><i></i></button></div>`).join("")
    + (ALARMS.length < MAX_ALARMS ? `<button type="button" class="slot-new" id="alNew">+ New alarm</button>` : "");
  const a = picked(); if (!a) return;
  const m = toMin(a.time), mm = m % 60, odd = ODD.get(a) || {};
  const plus = (list, ...more) => [...new Set([...list, ...more.filter(x => typeof x === "number")])].sort((x, y) => x - y);
  hourWheel.set(HOURS, Math.floor(m / 60) % 12 || 12, a);
  minWheel.set(plus(MINUTES, mm, odd.min), mm, a);          // 6:43 from before stays on offer, even after moving off it
  ampmWheel.set(["AM", "PM"], m >= 720 ? "PM" : "AM", a);
  $("alOn").setAttribute("aria-checked", a.enabled);
  $("alState").textContent = !a.enabled ? "Off" : !a.days.length ? "On, but no days picked" : SLOTS[a.id] ? `Rings ${fmtDay(SLOTS[a.id])} ${fmtTime(SLOTS[a.id])}` : "On";
  $("alRemove").hidden = ALARMS.length < 2;
  $("alRemove").textContent = $("alRemove").dataset.sure ? "Tap again to remove" : "Remove";
  $("alDays").innerHTML = DAY_NAMES.map(d => `<button type="button" class="opt" data-day="${d}" aria-pressed="${a.days.includes(d)}">${cap(d)}</button>`).join("");
  drawGlow(a.glow_minutes);
  $("alMessageSays").textContent = a.message || RISE; $("alMessage").classList.toggle("plain", !a.message);
  $("alSound").innerHTML = SOUND_CHOICES.map(x => `<button type="button" class="opt" data-sound="${x}" aria-pressed="${a.sound === x}"></button>`).join("");
  if (PREVIEWING && PREVIEWING !== a.sound) stopPreview();                     // another sound is chosen now
  for (const name of Object.keys(PAUSED_AT)) if (name !== a.sound) delete PAUSED_AT[name];
  drawPlayButton();
}
/* Saves a moment after the last change, so sliding across the days is one save, not seven. Saves go one at a
   time, in order, each sending everything as it is then: a later change can never be overwritten by an earlier
   save arriving last, and a new alarm learns its id before the next save sends it. */
let SAVE_CHAIN = Promise.resolve();
function changed() { delete $("alRemove").dataset.sure; $("alMsg").textContent = ""; drawAlarm(); clearTimeout(SAVING); SAVING = setTimeout(saveAlarms, 500); }
function saveAlarms() {
  clearTimeout(SAVING); SAVING = null;
  return (SAVE_CHAIN = SAVE_CHAIN.then(async () => {
    const sent = [...ALARMS];                              // these very alarms, so ids go back to the right ones
    const r = await post("/api/alarm/settings", { alarms: sent.map(a => ({ ...a })) });
    if (!r.ok) {
      $("alMsg").textContent = r.data.error || "Couldn't save. Try again.";
      if ($("alarmset").hidden) show("alarmset");          // left already: come back so the kid sees it didn't save
      return;
    }
    (r.data.alarms || []).forEach((a, i) => { if (sent[i] && sent[i].id == null) sent[i].id = a.id; });
    SLOTS = {}; for (const x of r.data.slots || []) SLOTS[x.id] = x.next;
    if (!SAVING) $("alMsg").textContent = "Saved";        // not while another change is waiting to go
    alarmButton(r.data); onAlarmSaved(); alarmAgain(0);      // a new time: look again now, and wake for it
    if (!$("alarmset").hidden) drawAlarm();
  }));
}
const finishWheels = () => { hourWheel.finish(); minWheel.finish(); ampmWheel.finish(); };
$("alBack").addEventListener("click", () => { finishWheels(); if (SAVING) saveAlarms(); show("home"); });

/* The sunrise glow: a slider across the row, off to 30 minutes in fives. Drag or tap anywhere on it. */
function drawGlow(mins) {
  const el = $("alGlow"), f = Math.max(0, Math.min(30, mins)) / 30;
  el.style.setProperty("--at", f);
  el.setAttribute("aria-valuenow", mins); el.setAttribute("aria-valuetext", mins ? `${mins} minutes` : "off");
  $("glowSays").textContent = mins;                                            // the number rides in the handle
}
function glowAt(e) {       // the minutes under a finger, to the nearest five
  const el = $("alGlow"), r = el.getBoundingClientRect();
  const a = toStage(e.clientX, e.clientY).x, left = toStage(r.left, r.top).x, right = toStage(r.right, r.bottom).x;
  const f = (a - Math.min(left, right) - 34) / (Math.abs(right - left) - 68);        // where the handle's middle can go
  return Math.round(Math.max(0, Math.min(1, f)) * 6) * 5;
}
let SLIDING = null;              // the alarm a slide started on: it lands there, whatever is picked by the time it ends
function setGlow(mins, a = picked()) {
  if (!a || !ALARMS.includes(a)) return;
  if (a.glow_minutes !== mins) { a.glow_minutes = mins; changed(); } else drawAlarm();
}
$("alGlow").addEventListener("pointerdown", e => { if (!picked()) return; e.preventDefault(); SLIDING = picked(); $("alGlow").setPointerCapture(e.pointerId); drawGlow(glowAt(e)); });
$("alGlow").addEventListener("pointermove", e => { if (SLIDING) drawGlow(glowAt(e)); });
$("alGlow").addEventListener("pointerup", e => { const a = SLIDING; SLIDING = null; if (a) setGlow(glowAt(e), a); });
$("alGlow").addEventListener("pointercancel", () => { SLIDING = null; if (picked()) drawGlow(picked().glow_minutes); });
$("alGlow").addEventListener("keydown", e => {
  const step = { ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5 }[e.key], a = picked();
  if (!step || !a) return;
  e.preventDefault(); setGlow(Math.max(0, Math.min(30, Math.round(a.glow_minutes / 5) * 5 + step)));
});

/* Days: tap one, or put a finger down and slide across to turn several on (or off) in one go. */
let PAINT = null;
$("alDays").addEventListener("pointerdown", e => {
  const b = e.target.closest("[data-day]"); if (!b || !picked()) return;
  e.preventDefault(); $("alDays").setPointerCapture(e.pointerId);
  PAINT = !picked().days.includes(b.dataset.day); paintDay(b.dataset.day);
});
$("alDays").addEventListener("pointermove", e => {
  if (PAINT === null) return;
  const b = document.elementFromPoint(e.clientX, e.clientY); if (b && b.dataset && b.dataset.day) paintDay(b.dataset.day);
});
for (const t of ["pointerup", "pointercancel"]) $("alDays").addEventListener(t, () => { PAINT = null; });
function paintDay(d) {
  const a = picked(), has = a.days.includes(d); if (has === PAINT) return;
  a.days = PAINT ? DAY_NAMES.filter(x => x === d || a.days.includes(x)) : a.days.filter(x => x !== d);
  changed();
}
$("alarmset").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.id === "alNew") { finishWheels(); ALARMS.push({ enabled: true, time: "07:00", days: [], glow_minutes: 10, sound: "chimes", message: "" }); PICKED = ALARMS.length - 1; return changed(); }
  if (b.dataset.slot) { finishWheels(); PICKED = +b.dataset.slot; delete $("alRemove").dataset.sure; return drawAlarm(); }
  if (b.dataset.slotOn) { const a = ALARMS[+b.dataset.slotOn]; a.enabled = !a.enabled; return changed(); }
  const a = picked(); if (!a) return;
  if (b.dataset.day) { if (e.detail === 0) { PAINT = !a.days.includes(b.dataset.day); paintDay(b.dataset.day); PAINT = null; } return; }   // keyboard; touch is above
  if (b.id === "alOn") a.enabled = !a.enabled;
  else if (b.dataset.sound && a.sound === b.dataset.sound) return PREVIEWING === a.sound ? stopPreview() : previewSound(a.sound);
  else if (b.dataset.sound) a.sound = b.dataset.sound;
  else if (b.id === "alRemove") {
    if (!b.dataset.sure) { b.dataset.sure = "1"; return drawAlarm(); }
    finishWheels();
    ALARMS.splice(PICKED, 1); PICKED = Math.max(0, PICKED - 1);
  }
  else return;
  changed();
});
$("alMessage").addEventListener("click", () => {
  const a = picked(); if (!a) return;
  finishWheels();
  typeWords("Message when it rings", a.message || "", MESSAGE_MAX, words => { a.message = words; changed(); });
});

/* ---- typing: a keyboard on the touchscreen. The first letter is a capital; so is one after a full stop. ---- */
const RISE = "Rise and shine!";
let MESSAGE_MAX = 60, TY = null;
const KEY_ROWS = ["1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm,.!?"];
const SYMBOL_ROWS = ["1234567890", "!@#$%^&*()", "-_=+[]{};:", "'\"\\|/<>~`,."];
/* plain: for a password or a network's name. Typed exactly (no capital after a full stop, nothing trimmed) with a page
   of symbols. */
function typeWords(title, text, max, done, plain = false) {
  TY = { text, max, done, shift: null, plain, symbols: false };
  $("tyTitle").textContent = title; drawTyper(); $("typer").hidden = false; $("tyKeys").querySelector("[data-ty='done']").focus({ preventScroll: true });
}
const tyCapital = () => TY.shift ?? (!TY.plain && /(^|[.!?] )$/.test(TY.text));
function drawTyper() {
  const up = tyCapital();
  $("tyText").innerHTML = `${esc(TY.text).replace(/ $/, "&nbsp;")}<i class="caret on"></i>`;
  $("tyLeft").textContent = TY.max - TY.text.length;
  const key = (c, label = c) => `<button type="button" data-ty-key="${esc(c)}">${esc(label)}</button>`;
  const rows = TY.symbols ? SYMBOL_ROWS.map(r => `<div>${[...r].map(k => key(k)).join("")}</div>`)
    : KEY_ROWS.map(r => `<div>${[...r].map(k => key(up ? k.toUpperCase() : k)).join("")}</div>`);
  const tail = `<button type="button" data-ty="space">Space</button><button type="button" data-ty="back" aria-label="Delete">⌫</button><button type="button" data-ty="clear">Clear</button><button type="button" class="go" data-ty="done">Done</button>`;
  const head = TY.symbols ? `<button type="button" data-ty="symbols">abc</button>`
    : `<button type="button" data-ty="shift" aria-pressed="${up}">Shift</button>${TY.plain ? `<button type="button" data-ty="symbols">#+=</button>` : ""}`;
  paint($("tyKeys"), rows.join("") + `<div class="ty-last${TY.plain && !TY.symbols ? " plain" : ""}">${head}${tail}</div>`);
}
function tyPress(what, key) {
  if (!TY) return;
  if (what === "done") { const t = TY; closeTyper(); return t.done(t.plain ? t.text : t.text.trim().replace(/\s+/g, " ")); }
  if (what === "symbols") TY.symbols = !TY.symbols;
  else if (what === "shift") TY.shift = !tyCapital();
  else if (what === "back") TY.text = [...TY.text].slice(0, -1).join("");
  else if (what === "clear") TY.text = "";
  else if (TY.text.length + key.length <= TY.max) TY.text += key;
  if (what !== "shift" && what !== "symbols") TY.shift = null;
  drawTyper();
}
function closeTyper() { $("typer").hidden = true; TY = null; $("tyText").innerHTML = ""; }       // (a typed password doesn't stay on the page)
$("tyKeys").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return;
  tyPress(b.dataset.ty, b.dataset.ty === "space" ? " " : b.dataset.tyKey);
  if (TY && e.detail) $("tyKeys").querySelector("[data-ty='done']").focus({ preventScroll: true });      // after a tap, a real keyboard's Enter still means Done
});
$("tyCancel").addEventListener("click", closeTyper);
addEventListener("keydown", e => {               // a real keyboard, plugged in or Bluetooth
  if (!TY || e.ctrlKey || e.metaKey || e.altKey) return;
  const what = { Backspace: "back", Escape: "cancel" }[e.key] || (e.key === "Enter" && !(e.target.closest && e.target.closest("#typer button:not([data-ty='done'])")) ? "done" : "");
  if (what === "cancel") closeTyper(); else if (what) tyPress(what); else if (e.key.length === 1 && !(e.key === " " && e.target.closest && e.target.closest("#typer button:not([data-ty='done'])"))) tyPress("", e.key); else return;
  e.preventDefault();
});
function alarmButton(a) { $("alarmBtn").textContent = a && a.next ? `ALARM ${clock12(a.alarm)}` : "ALARM OFF"; }

/* ---- grown-up setup: ZIP code, time zone, outside times, runs cold or warm, a PIN ---- */
let FORM = null, KEYFOR = "zip";
const SETUP = { zip: "", pin: "", current_pin: "", timezone: null, outside_times: [], runs: "normal" };
const MAXLEN = { zip: 5, pin: 4, current_pin: 4 };
async function openSetup(full) {
  try { FORM = full || await api("/api/settings"); } catch (e) { return; }
  if (FORM.locked) { openGrownup("Enter the grown-up PIN to change setup."); return; }   // details only with the PIN
  Object.assign(SETUP, { zip: FORM.zip || "", pin: "", current_pin: "", timezone: FORM.timezone, outside_times: [...FORM.outside_times], runs: FORM.runs });
  KEYFOR = FORM.has_pin ? "current_pin" : "zip";
  $("setupCancel").hidden = !FORM.configured;
  $("setupMsg").textContent = ""; drawSetup(); show("setup");
}
function drawSetup() {
  const field = (k, label, secret) => `<button type="button" class="field${KEYFOR === k ? " on" : ""}" data-field="${k}"><span>${label}</span><b>${secret ? "•".repeat(SETUP[k].length) : esc(SETUP[k])}<i class="caret"></i></b></button>`;
  $("setupFields").innerHTML = (FORM.has_pin ? field("current_pin", "GROWN-UP PIN", true) : "") + field("zip", "ZIP CODE")
    + field("pin", FORM.has_pin ? "NEW PIN (IF CHANGING)" : "CHOOSE A 4-DIGIT PIN", true);
  $("zones").innerHTML = FORM.zones.map(z => `<button type="button" class="opt" data-zone="${esc(z.id)}" aria-pressed="${SETUP.timezone === z.id}">${esc(z.name)}</button>`).join("");
  $("outTimes").innerHTML = SETUP.outside_times.map((t, i) => `<div class="stepper"><button type="button" data-out="${i}" data-d="-15" aria-label="15 minutes earlier">−</button><b>${clock12(t)}</b><button type="button" data-out="${i}" data-d="15" aria-label="15 minutes later">+</button></div>`).join("");
  $("runs").innerHTML = ["cold", "normal", "warm"].map(r => `<button type="button" class="opt" data-runs="${r}" aria-pressed="${SETUP.runs === r}">${r === "normal" ? "Normal" : "Runs " + r}</button>`).join("");
}
$("setup").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || !FORM) return;
  const order = [...(FORM.has_pin ? ["current_pin"] : []), "zip", "pin"];
  if (b.dataset.field) KEYFOR = b.dataset.field;
  else if (b.dataset.key === "back") SETUP[KEYFOR] = SETUP[KEYFOR].slice(0, -1);
  else if (b.dataset.key === "next") KEYFOR = order[(order.indexOf(KEYFOR) + 1) % order.length];
  else if (b.dataset.key) { if (SETUP[KEYFOR].length < MAXLEN[KEYFOR]) SETUP[KEYFOR] += b.dataset.key; }
  else if (b.dataset.zone) SETUP.timezone = b.dataset.zone;
  else if (b.dataset.out) SETUP.outside_times[+b.dataset.out] = hhmm(toMin(SETUP.outside_times[+b.dataset.out]) + +b.dataset.d);
  else if (b.dataset.runs) SETUP.runs = b.dataset.runs;
  else return;
  $("setupMsg").textContent = ""; drawSetup();
});
$("setupCancel").addEventListener("click", () => show("home"));
$("setupSave").addEventListener("click", async () => {
  const body = { zip: SETUP.zip, timezone: SETUP.timezone, outside_times: SETUP.outside_times, runs: SETUP.runs };
  if (SETUP.pin) body.pin = SETUP.pin;
  if (FORM.has_pin) body.current_pin = SETUP.current_pin;
  const r = await post("/api/setup", body);
  if (!r.ok) { $("setupMsg").textContent = r.data.error || "Couldn't save. Try again."; return; }
  FORM = r.data; tz.zone = FORM.timezone;
  await loadActivation(); show("home"); refreshAll();
});
const OPEN = { code: openCode, alarmset: openAlarm, tonight: openTonight, window: openWindow, setup: openSetup, levels: openLevels, logbook: openLogbook, grownup: openGrownup };

/* ---- tonight's one thing: what to look for this evening, when, and which way ---- */
const POINTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"], POINT_NAMES = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
const nameOf = d => POINT_NAMES[POINTS.indexOf(d)];
let TONIGHT = null, WIN = null;
async function loadTonight() {
  try { TONIGHT = await api("/api/tonight"); } catch (e) { TONIGHT = null; }     // an old answer must not send a kid out
  drawTonight();
}
const tonightWhen = x => x.now ? `Now, until ${fmtTime(x.until)}` : `${x.tomorrow ? "Tomorrow" : "Tonight"} at ${fmtTime(x.start)}`;
const crossing = x => x.kind === "station" && x.now;          // it's on the move: only where it came from is certain
const tonightWhere = x => !x.word ? "" : crossing(x) ? `it comes from the ${x.word}` : x.window ? `${x.word}, ${x.window.say}` : `look ${x.word}`;
function drawTonight() {
  const x = TONIGHT && TONIGHT.thing, b = $("tonightBtn");
  b.hidden = !x || !REVEAL.tonight;
  if (!x) { if (!$("tonight").hidden) show("home"); return; }
  b.classList.toggle("now", x.now);
  paint(b, `<span class="ts-label">${x.now ? "NOW" : x.tomorrow ? "TOMORROW" : "TONIGHT"}</span><b>${esc(x.title)}</b><span class="ts-where">${esc([x.now ? `until ${fmtTime(x.until)}` : fmtTime(x.start), tonightWhere(x)].filter(Boolean).join(" · "))}</span><span aria-hidden="true">▶</span>`);
  if ($("tonight").hidden) return;
  $("tnBar").textContent = x.tomorrow ? "TOMORROW'S ONE THING" : "TONIGHT'S ONE THING";
  paint($("tnDial"), dial(TONIGHT.facing, x.direction, x.name));
  const w = x.window, form = { Moon: "moonspotting", "Full moon": "moonspotting", Moonrise: "moonspotting", "Space station": "station-sightings" }[x.name] || (x.kind === "planet" ? "planets-seen" : "");
  const t = form && PROG && logTask(form);
  const where = !x.word ? "Look anywhere dark." : crossing(x) ? `It comes from the ${esc(x.word)} and crosses the sky. Look all around for it.` : w ? `Look ${esc(x.word)}: ${esc(w.say)}.` : `Look ${esc(x.word)}.`;
  const other = w && !w.visible && !crossing(x) ? `<p class="tn-tip">You can't see it from your window. Try one that faces ${esc(x.word)}, or go outside with a grown-up.</p>` : "";
  paint($("tnSide"), `<h1 class="tn-title">${esc(x.title)}</h1><p class="tn-when">${esc(tonightWhen(x))}</p><p class="tn-where">${where}</p>${other}<p class="tn-look">${esc(x.look_for)}</p>
    ${x.clouds ? `<p class="tn-tip">Clouds are forecast. Peek anyway: they often have gaps.</p>` : ""}
    <div class="tn-acts">${t && x.now ? `<button type="button" class="save" data-form="${t.form}" data-task="${t.id}">I found it!</button>` : ""}<button type="button" class="opt" data-open="window">${TONIGHT.facing ? "My window" : "Which way does my window face?"}</button></div>`);
}
const onScreen = () => document.querySelector(".screen:not([hidden])").id;
async function openTonight() {        // at once, from what the strip already knows; the newest answer fills in behind it
  if (!TONIGHT || !TONIGHT.thing) { const from = onScreen(); await loadTonight(); if (onScreen() !== from) return; if (!TONIGHT || !TONIGHT.thing) return show("home"); }
  show("tonight"); drawTonight(); loadTonight();
}
$("tnSide").addEventListener("click", e => { const f = e.target.closest("[data-form]"); if (f) openForm(f.dataset.form, f.dataset.task); });

/* The dial: home in the middle, the compass around it, and an arrow at what to look for. Once Command Center knows which
   way the window faces, the dial turns so the window is at the top, the way it is when you stand looking out. */
function dial(facing, to, label, pick) {
  const turn = facing ? -45 * POINTS.indexOf(facing) : 0, at = (i, r) => { const a = (45 * i + turn - 90) * Math.PI / 180; return [250 + r * Math.cos(a), 250 + r * Math.sin(a)]; };
  const f = v => v.toFixed(1), i = POINTS.indexOf(to);
  const letters = POINTS.map((p, n) => { const [x, y] = at(n, 196), on = p === (pick ? facing : to);
    return `<g class="pt${on ? " on" : ""}${p.length === 1 ? " main" : ""}"${pick ? ` data-point="${p}" role="button" tabindex="0" aria-pressed="${on}" aria-label="My window faces ${POINT_NAMES[n]}"` : ""}><circle cx="${f(x)}" cy="${f(y)}" r="38"/><text x="${f(x)}" y="${f(y + 9)}" text-anchor="middle">${p}</text></g>`; }).join("");
  const home = `<g class="room"><rect x="195" y="195" width="110" height="110" rx="8"/>${facing ? `<path class="pane" d="M218 195h64"/><text x="250" y="184" text-anchor="middle">YOUR WINDOW</text>` : ""}<text x="250" y="257" text-anchor="middle">HOME</text></g>`;
  let arrow = "";
  if (i >= 0) { const [x0, y0] = at(i, 84), [x1, y1] = at(i, 148), a = 45 * i + turn;
    arrow = `<g class="arrow"><path d="M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}"/><path d="M-11 9L0 -8L11 9" transform="translate(${f(x1)} ${f(y1)}) rotate(${a})"/></g>`; }
  const says = [to && `${label}: ${nameOf(to)}`, facing && `your window faces ${nameOf(facing)}`].filter(Boolean).join("; ");
  return `<svg viewBox="0 0 500 500" ${pick ? `role="group" aria-label="Pick the way your window faces"` : `role="img" aria-label="${esc(says || "A compass")}"`}><circle class="rim" cx="250" cy="250" r="196"/>${home}${arrow}${letters}</svg>`;
}

/* Which way the window faces: found by looking for the sun or moon through it, or picked with a phone's compass. */
async function openWindow() {
  const from = onScreen();
  try { WIN = await api("/api/window"); } catch (e) { return; }
  if (onScreen() !== from) return;                      // a slow answer: the kid went somewhere else, or an alarm is on
  drawWindow(); show("window");
}
async function lookAgain(say = $("winMsg") ? $("winMsg").textContent : "") {      // the sun and moon move while the screen is open
  const ask = WIN_ASK; let w = WIN;
  try { w = await api("/api/window"); } catch (e) {}
  if (ask !== WIN_ASK || $("window").hidden) return;      // the kid has picked since: this answer is older
  WIN = w; drawWindow(say);
}
function drawWindow(say = "") {
  const g = WIN.guide, at = WIN.facing;
  paint($("winDial"), dial(at, "", "", true));
  const n = POINTS.indexOf(at), way = k => POINT_NAMES[(n + k + 8) % 8];
  const known = at ? `<h1 class="tn-title">Your window faces ${nameOf(at)}</h1><p class="tn-where">Stand at it and look out. To your left is ${way(-2)}, to your right is ${way(2)}, and behind you is ${way(4)}.</p>` : `<h1 class="tn-title">Which way does your window face?</h1>`;
  const ask = g ? `<p class="tn-look">${g.name === "Sun" ? `The Sun is in the ${g.word} right now. Look out of your window for where its light comes from. <b>Never look right at the Sun.</b>` : `The Moon is in the ${g.word} right now. Look for it out of your window.`}</p>
      <div class="tn-seen"><button type="button" class="opt" data-seen="left">It's to the left</button><button type="button" class="opt" data-seen="ahead">Straight out</button><button type="button" class="opt" data-seen="right">It's to the right</button></div>
      <button type="button" class="opt" data-seen="no">I can't see it from here</button>`
    : `<p class="tn-look">The Sun rises in the east and sets in the west. Come back when the Sun or the Moon is out, and Command Center will help you work it out.</p>`;
  paint($("winSide"), `${known}${at ? `<p class="tn-tip">Not right? Look again, or tap the dial.</p>` : ""}${ask}<p class="msg" id="winMsg" role="status">${esc(say)}</p>${at ? "" : `<p class="tn-tip">Or ask a grown-up to check with a phone's compass, then tap that point on the dial.</p>`}`);
}
let WIN_ASK = 0;
async function setWindow(body) {
  WIN_ASK++;
  const r = await post("/api/window", body);
  if (!r.ok) return lookAgain(r.data.error || "Couldn't save. Try again.");
  WIN_ASK++; WIN.facing = r.data.facing; drawWindow("Saved!"); loadTonight();
}
$("winSide").addEventListener("click", e => {
  const b = e.target.closest("[data-seen]"); if (!b) return;
  if (b.dataset.seen === "no") return lookAgain(`Then your window doesn't face ${WIN.guide.word}. Look again later, when it has moved.`);
  setWindow({ sees: WIN.guide.name, seen: b.dataset.seen });
});
$("winDial").addEventListener("click", e => { const p = e.target.closest("[data-point]"); if (p) setWindow({ facing: p.dataset.point }); });
$("winDial").addEventListener("keydown", e => { const p = e.target.closest("[data-point]"); if (p && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); setWindow({ facing: p.dataset.point }); } });

/* ---- sky command ---- */
let SKY = null;
async function loadSky() {
  try { SKY = await api("/api/sky"); } catch (e) {
    $("featureSub").textContent = e === 409 ? "A grown-up needs to finish setup" : "Sky data is loading";
    $("featureWeather").hidden = true;                  // old weather must not pass for now
    return;
  }
  const m = SKY.moon, p = (SKY.planets || [])[0], iss = (SKY.iss || [])[0];
  $("featureBig").textContent = `Moon ${Math.round(m.illumination * 100)}%`;
  const tonight = m.row.find(r => r.today) || m;
  paint($("moonNow"), `${moonSvg(tonight.illumination, tonight.waxing)}<div><span class="list-title">THE MOON TODAY</span><b>${esc(m.name)}</b><span>${Math.round(m.illumination * 100)}% lit</span></div>`);
  $("featureSub").textContent = [m.name, p && `${p.name} up tonight`].filter(Boolean).join(" · ");
  paint($("featureMoon"), moonSvg(m.illumination, m.waxing));
  const w = SKY.now;
  $("featureWeather").hidden = !w;
  if (w) paint($("featureWeather"), `<svg role="img" aria-label="${esc(w.sky)}"><use href="#w-${esc(w.icon)}"/></svg><b>${esc(w.temp_f)}°F</b><span>${esc(w.sky)}</span>`);

  const a = SKY.apod;
  const img = a && a.media_type === "image" ? safeUrl(a.url) : "";
  paint($("apod"), (img ? `<img src="${esc(img)}" alt="${esc(a.alt)}">` : "")
    + `<span class="cap"><span class="list-title">NASA PICTURE OF THE DAY</span><b>${esc(a ? a.title : "Today's picture hasn't arrived yet")}</b></span>`);
  const shownImg = $("apod").querySelector("img");
  if (shownImg) shownImg.onerror = () => { $("apod").painted = null; };       // it didn't load: draw it again next time

  const t = SKY.tonight, sa = SKY.sun_activity;
  const stats = [
    [t.sky || "--", t.at === "now" ? "SKY NOW" : "SKY AT 8 PM"],
    [sa.kp == null ? "--" : sa.kp < 4 ? "Quiet" : sa.kp < 5 ? "Active" : "Storm", `SUN · AURORA ${(sa.aurora || "--").toUpperCase()}`],
    [t.temp_f == null ? "--" : `${t.temp_f}°F`, `${t.at === "now" ? "NOW" : "8 PM"}: ${(t.gear || []).slice(0, 2).join(", ").toUpperCase() || "--"}`],
  ];
  paint($("skyStats"), stats.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join(""));

  const items = [];
  if (p) items.push(`${p.name}: ${p.direction === "S" ? "south" : p.direction}, until ${fmtTime(p.to)}`);
  const launches = SKY.launches || [];
  const us = launches.find(l => l.country === "US") || launches[0];
  if (us) items.push(`Rocket launch: ${fmtDay(us.local)} ${fmtTime(us.local)}` + (us.where ? `, ${String(us.where).split(",")[0]}` : ""));
  if (iss) items.push(`Space station: ${fmtDay(iss.start)} ${fmtTime(iss.start)}, from the ${iss.from}`);
  const met = (SKY.meteors || [])[0];
  if (met) items.push(`${met.name} meteors peak ${fmtDate(met.peak)}`);
  paint($("skyList"), items.slice(0, 3).map(x => `<li>${esc(x)}</li>`).join(""));

  paint($("moonItems"), m.row.map(r => `<span class="moon-day${r.today ? " today" : ""}">${moonSvg(r.illumination, r.waxing)}<b>${esc(r.name)}</b>${r.today ? "Today · " + Math.round(r.illumination * 100) + "%" : esc(fmtDate(r.date))}</span>`).join(""));
}

/* The full-screen view. A picture closes with a tap anywhere; a sticky one (the calendar, where taps pick days) only
   with its Close button. */
function pop(title, html, hint = "") {
  $("popTitle").textContent = title; $("popBody").innerHTML = html;
  $("popHint").textContent = hint || "TAP TO CLOSE"; $("popClose").hidden = !hint; $("pop").classList.toggle("sticky", !!hint);
  holdCheers(); $("pop").hidden = false;
}
/* What a kid just opened gets their whole attention: anything to celebrate waits until they close it (or, on the
   sky calendar, until they have looked around). */
let CHEER_WAITS = false, WAITING = [];
function holdCheers(again = false) {      // a card already up goes away, and comes back later if there was no time to read it
  clearTimeout(CAL_PAUSE); CHEER_WAITS = true;
  if ($("cheer").hidden) return;
  $("cheer").hidden = true; clearTimeout(cheer.t);
  if (again || Date.now() - cheer.at < 1000) WAITING.unshift(...cheer.lines);
}
function cheerNow() { clearTimeout(CAL_PAUSE); CHEER_WAITS = false; const w = WAITING; WAITING = []; cheer(w); }
function closePop() { $("pop").hidden = true; cheerNow(); }
$("pop").addEventListener("click", e => { if (!$("pop").classList.contains("sticky") || e.target.closest("#popClose")) closePop(); });
$("apod").addEventListener("click", () => {
  if (!SKY) return;
  sawIt("apod");                  // a day without a picture still counts: the next step never waits on NASA
  const a = SKY.apod;
  if (!a) return pop("NASA PICTURE OF THE DAY", `<p class="pop-none">Today's picture isn't here yet. It comes over Wi-Fi, so look again later.</p>`);
  const big = a.media_type === "image" ? safeUrl(a.hdurl) || safeUrl(a.url) : "";
  const words = String(a.explanation || "").split(". ").slice(0, 2).join(". ").replace(/\.?$/, ".");
  pop("NASA PICTURE OF THE DAY", `<div class="pop-img">${big ? `<button type="button" class="zoom" aria-label="${esc(a.alt || a.title)}. Zoom in"><img src="${esc(big)}" alt="" draggable="false"></button>` : ""}<span class="cap"><b>${esc(a.title)}</b><span>${esc(words)} ${a.credit ? "Credit: " + esc(a.credit) : "From NASA's Astronomy Picture of the Day."}</span></span></div>`, big ? ZOOM_HINT.in : "");
  if (big) zoomable($("popBody").querySelector(".zoom"));
});
/* A picture to look at up close: tap to zoom in on that spot, or pinch; drag to look around; double-tap or pinch
   back to zoom out. Mouse: click, wheel, drag. Keyboard: Enter, and the arrows while zoomed in.
   k is how many times bigger the picture is; x and y are how far its middle has moved, in stage pixels. */
const ZOOM_HINT = { in: "TAP OR PINCH TO ZOOM IN", out: "DRAG TO LOOK AROUND · DOUBLE-TAP TO ZOOM OUT" };
const ZOOM_TAP = 2.5, ZOOM_MAX = 6, DOUBLE_TAP = 500;   // milliseconds between two taps: roomy, for small hands
function zoomable(el) {
  const img = el.querySelector("img"), label = el.getAttribute("aria-label").replace(/Zoom in$/, "");
  const down = new Map();                               // the fingers on the picture, and where each one is
  let k = 1, x = 0, y = 0, from = null, moved = false, zoomedAt = -Infinity, tappedAt = -Infinity, tapped = null;
  const at = e => {                                     // measured from the picture's middle, however the panel is turned
    const r = el.getBoundingClientRect(), p = toStage(e.clientX, e.clientY), c = toStage(r.left + r.width / 2, r.top + r.height / 2);
    return { x: p.x - c.x, y: p.y - c.y };
  };
  const draw = (glide = false) => {
    const w = el.clientWidth, h = el.clientHeight, fit = Math.min(w / (img.naturalWidth || w), h / (img.naturalHeight || h));
    const edge = (natural, room) => Math.max(0, ((natural || room) * fit * k - room) / 2);     // never dragged out of sight
    const ex = edge(img.naturalWidth, w), ey = edge(img.naturalHeight, h);
    x = Math.max(-ex, Math.min(ex, x)); y = Math.max(-ey, Math.min(ey, y));
    img.style.transform = k === 1 ? "" : `translate(${x}px, ${y}px) scale(${k})`;
    img.classList.toggle("glide", glide);
    el.parentElement.classList.toggle("zoomed", k > 1);
    el.setAttribute("aria-label", label + (k > 1 ? "Zoom out" : "Zoom in"));
    $("popHint").textContent = k > 1 ? ZOOM_HINT.out : ZOOM_HINT.in;
  };
  const zoom = (to, p, q = p, glide = false) => {       // what was under p ends up under q
    const next = Math.max(1, Math.min(ZOOM_MAX, to)), ix = (p.x - x) / k, iy = (p.y - y) / k;
    k = next; x = q.x - ix * k; y = q.y - iy * k; draw(glide);
  };
  const out = () => { k = 1; x = y = 0; draw(true); };
  const tap = (p, t) => {
    if (k === 1) { zoomedAt = t; tappedAt = -Infinity; return zoom(ZOOM_TAP, p, p, true); }
    if (t - zoomedAt < DOUBLE_TAP) { zoomedAt = -Infinity; return; }     // a double tap to zoom in: the second tap adds nothing
    if (t - tappedAt < DOUBLE_TAP && Math.hypot(p.x - tapped.x, p.y - tapped.y) < 90) { tappedAt = -Infinity; return out(); }
    tappedAt = t; tapped = p;                           // two quick taps on different things aren't a double tap
  };
  el.addEventListener("pointerdown", e => {
    if (e.button || down.size === 2) return;            // a third finger or another mouse button does nothing
    el.setPointerCapture(e.pointerId); down.set(e.pointerId, at(e));
    if (down.size === 1) { from = at(e); moved = false; } else moved = true;
  });
  el.addEventListener("pointermove", e => {
    if (!down.has(e.pointerId)) return;
    const was = [...down.values()], p = at(e), one = down.get(e.pointerId); down.set(e.pointerId, p);
    if (down.size === 2) {
      const is = [...down.values()], mid = ([a, b]) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }), gap = ([a, b]) => Math.hypot(a.x - b.x, a.y - b.y);
      return zoom(k * gap(is) / Math.max(1, gap(was)), mid(was), mid(is));
    }
    if (Math.hypot(p.x - from.x, p.y - from.y) > 12) moved = true;       // a finger never holds quite still: still a tap
    if (k > 1) { x += p.x - one.x; y += p.y - one.y; draw(); }
  });
  const lift = e => {
    if (!down.delete(e.pointerId) || down.size) return;
    if (k > 1 && k < 1.15) out();                       // pinched nearly all the way back
    else if (!moved && e.type === "pointerup") tap(from, e.timeStamp);
  };
  el.addEventListener("pointerup", lift); el.addEventListener("pointercancel", lift);
  el.addEventListener("wheel", e => { e.preventDefault(); const p = at(e); zoom(k * Math.exp(-e.deltaY * .002), p); if (k < 1.02) out(); }, { passive: false });
  el.addEventListener("click", e => { if (!e.detail) k > 1 ? out() : zoom(ZOOM_TAP, { x: 0, y: 0 }, undefined, true); });      // Enter or space: no pointer
  el.addEventListener("keydown", e => {
    const d = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (d && k > 1) { e.preventDefault(); x += d[0] * 120; y += d[1] * 120; draw(true); }
  });
}
/* The sky calendar. The bottom row explains the marks; tap a day and it tells about that night instead. */
let CAL = null, CAL_DAY = null, CAL_LOOKED = new Set(), CAL_PAUSE = 0;
const ENOUGH_DAYS = 3, PAUSE = 3000;                     // different days looked at, then this long without a tap
const ymdDate = ymd => { const [y, m, d] = ymd.split("-").map(Number); return new Date(y, m - 1, d); };
const calKey = () => `<div class="cal-key"><span>${SKY_MARK.best} Clear and dark: best for stars</span><span>${SKY_MARK.maybe} Dark, clouds not forecast yet</span><span>${SKY_MARK.cloudy} Dark but cloudy</span><span>${EV.meteor} Meteors</span><span>${EV.rocket} Rocket</span></div>`;
function dayDetail(d) {
  const when = ymdDate(d.date).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  const changing = d.illumination > .02 && d.illumination < .98 ? (d.waxing ? ", getting bigger" : ", getting smaller") : "";
  const notes = [];
  if (SKY_MARK[d.mark]) notes.push(SKY_LABEL[d.mark]);
  else if (!d.past && !d.dark && d.moonlight != null) notes.push("Moonlight in the evening: faint stars are harder to see");
  for (const s of d.showers || []) notes.push(`${s} meteors peak`);
  const flights = d.launches || [], room = Math.max(1, 3 - notes.length);      // three lines fit: say how many more
  flights.slice(0, room).forEach((l, i) => {
    const more = i === room - 1 && flights.length > room ? ` (+${flights.length - room} more)` : "";
    notes.push(`Rocket ${fmtTime(l.at)}${more}: ${l.name}`);
  });
  return `<div class="cal-day">${moonSvg(d.illumination, d.waxing, "m")}<div><b>${d.today ? "Today, " : ""}${esc(when)}</b>`
    + `<span>${esc(d.name)} · ${Math.round(d.illumination * 100)}% lit${changing}</span></div><ul>${notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></div>`;
}
$("popBody").addEventListener("click", e => {
  const cell = e.target.closest("[data-day]"); if (!cell || !CAL) return;
  const i = +cell.dataset.day; CAL_DAY = CAL_DAY === i ? null : i;          // the same day again: back to the marks
  for (const b of $("popBody").querySelectorAll("[data-day]")) b.setAttribute("aria-pressed", +b.dataset.day === CAL_DAY);
  $("calFoot").innerHTML = CAL_DAY == null ? calKey() : dayDetail(CAL.days[CAL_DAY]);
  CAL_LOOKED.add(i); holdCheers();
  if (CAL_LOOKED.size >= ENOUGH_DAYS) CAL_PAUSE = setTimeout(cheerNow, PAUSE);
});
$("moonRow").addEventListener("click", async () => {
  let c; try { c = await api("/api/calendar"); } catch (e) { return; }
  if ($("sky").hidden || !$("pop").hidden) return;       // a slow answer: the kid has gone somewhere else, or it's open
  sawIt("calendar");
  CAL = c; CAL_DAY = null; CAL_LOOKED = new Set();
  const dows = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"].map(d => `<span class="dow">${d}</span>`).join("");
  const cells = c.days.map((d, i) => {
    const [y, mo, da] = d.date.split("-").map(Number);
    const label = i === 0 || da === 1 ? `<small>${new Date(y, mo - 1, da).toLocaleDateString("en-US", { month: "short" }).toUpperCase()}</small>${da}` : da;
    const mark = SKY_MARK[d.mark] ? d.mark : "", cls = ["d", mark, d.past && "past", d.today && "today"].filter(Boolean).join(" ");
    return `<button type="button" class="${cls}" data-day="${i}" aria-pressed="false">${moonSvg(d.illumination, d.waxing, "m")}<span>${label}</span><span class="evs">${mark ? `<span class="mkw" role="img" aria-label="${SKY_LABEL[mark]}">${SKY_MARK[mark]}</span>` : ""}${d.events.map(e => EV[e] || "").join("")}</span></button>`;
  }).join("");
  pop(`SKY CALENDAR · ${fmtDate(c.start).toUpperCase()} – ${fmtDate(c.end).toUpperCase()}`,
    `<div class="cal-wrap"><div class="cal">${dows}${cells}</div><div class="cal-foot" id="calFoot" aria-live="polite">${calKey()}</div></div>`, "TAP A DAY TO SEE MORE");
});

/* ---- bedside alarm: any time you set; glow and rising sound for the last 10 minutes ---- */
const GLOW = [[0, [5, 5, 10]], [.35, [42, 22, 64]], [.6, [196, 84, 58]], [.8, [246, 166, 90]], [1, [159, 211, 255]]];
const mix = t => { for (let i = 1; i < GLOW.length; i++) { const [t1, c1] = GLOW[i], [t0, c0] = GLOW[i - 1]; if (t <= t1) { const k = (t - t0) / (t1 - t0); return c0.map((v, j) => Math.round(v + (c1[j] - v) * k)); } } return GLOW.at(-1)[1]; };
/* Some wake-up sounds are recordings (public domain or CC0: sounds/CREDITS.md). The others are made here, each a
   list of notes [start s, length s, Hz, to Hz, wave]. Morse code spells WAKE UP, the radio way: a dot is 80 ms, a
   dash three dots. A recording that can't play falls back to made notes: an alarm is never silent. */
const SONGS = { birds: "sounds/birds.mp3", reveille: "sounds/reveille.mp3", morning: "sounds/morning.mp3", aria: "sounds/aria.mp3", march: "sounds/march.mp3" };
const morse = (text, hz = 640, dot = .08) => {
  const code = { W: ".--", A: ".-", K: "-.-", E: ".", U: "..-", P: ".--." }, out = []; let t = 0;
  for (const word of text.split(" ")) {
    for (const ch of word) { for (const s of code[ch]) { const len = s === "." ? dot : 3 * dot; out.push([t, len, hz, hz, "sine"]); t += len + dot; } t += 2 * dot; }
    t += 4 * dot;
  }
  return out;
};
const SOUNDS = {
  chimes: [523, 659, 784, 1047, 784].map((hz, i) => [i * .38, 1.6, hz, hz, "sine"]),
  birds: [0, .16, .7, .86, 1.02, 1.7, 1.84].map((t, i) => [t, .1, 2400 + 300 * (i % 3), 3900 - 200 * (i % 2), "sine"]),
  beeper: [0, .25, .5, .75, 1.4, 1.65, 1.9, 2.15].map(t => [t, .14, 880, 880, "triangle"]),
  morse: morse("WAKE UP"),
};
function tone(vol, freq = 523, len = 1.1) {        // one soft note: reminders and cheers
  try {
    audio = audio || new AudioContext();
    if (audio.state === "suspended") audio.resume();
    const t0 = audio.currentTime, o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(Math.max(.002, vol), t0 + .05);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + len); o.connect(g).connect(audio.destination); o.start(t0); o.stop(t0 + len + .1);
  } catch (e) {}
}
/* One recording plays at a time for the alarm, looping and growing louder; a tap on the alarm screen plays a short
   preview beside it. */
const SONG_DATA = {};                                   // name -> the decoded recording, once
let SONG = null, PREVIEW = null, PREVIEW_TIMER = 0;
function songData(name) {
  SONG_DATA[name] = SONG_DATA[name] || fetch(SONGS[name]).then(r => r.ok ? r.arrayBuffer() : Promise.reject(r.status))
    .then(b => audio.decodeAudioData(b)).catch(e => { delete SONG_DATA[name]; throw e; });    // try again next time
  return SONG_DATA[name];
}
function startSong(name, vol, from = 0, loop = true) {
  const s = { name, ctx: audio, born: Date.now(), from, failed: false, src: null, gain: null, vol };
  songData(name).then(data => {
    if (s.stopped || s.ctx !== audio) return;
    s.gain = audio.createGain(); s.gain.gain.value = s.vol; s.gain.connect(audio.destination);
    s.src = audio.createBufferSource(); s.src.buffer = data; s.src.loop = loop; s.src.connect(s.gain);
    s.src.start(0, s.from % (data.duration || 1));
  }).catch(() => { s.failed = true; });
  return s;
}
function stopSong(s) { if (!s) return; s.stopped = true; try { s.src && s.src.stop(); } catch (e) {} }
/* A recording loops by itself, so it needs to be told to go on: if Command Center stops answering, it stops after
   two minutes instead of playing for ever. */
let SONG_WATCH = 0;
function endAlarmSong() { clearTimeout(SONG_WATCH); stopSong(SONG); SONG = null; }
const songGain = level => Math.min(1, Math.max(.002, level));
/* Keep the alarm's recording going at this level (a share of full, 1). False means it can't play: use made notes instead. */
function alarmSong(name, vol) {
  try {
    freshAudio();
    if (!audio) { audio = new AudioContext(); audioBorn = Date.now(); }
    if (audio.state === "suspended") audio.resume();
    const same = SONG && SONG.name === name;
    if (same && SONG.failed) return false;
    if (!same || SONG.ctx !== audio) {
      const from = same ? SONG.from + (Date.now() - SONG.born) / 1000 : 0;       // carry on where it was
      stopSong(SONG); SONG = startSong(name, songGain(vol), from);
    } else {
      SONG.vol = songGain(vol);
      if (SONG.gain) SONG.gain.gain.linearRampToValueAtTime(SONG.vol, audio.currentTime + 2);
      else if (Date.now() - SONG.born > 8000) return false;                      // still not loaded: don't wait in silence
    }
    lastSound = Date.now();
    clearTimeout(SONG_WATCH); SONG_WATCH = setTimeout(endAlarmSong, 120000);
    return true;
  } catch (e) { return false; }
}
/* The play button on the chosen sound. A first tap on a sound chooses it; the next plays it through once, the next
   pauses, the next carries on. Choosing another sound forgets the place. It is only a taste: it never touches the
   alarm's own sound. */
let PREVIEWING = null, PREVIEW_NOTES = [], PREVIEW_STARTED = 0;
const PAUSED_AT = {};                                   // name -> seconds into the recording
function stopPreview(finished = false) {
  clearTimeout(PREVIEW_TIMER);
  if (PREVIEWING) PAUSED_AT[PREVIEWING] = finished ? 0 : (PAUSED_AT[PREVIEWING] || 0) + (PREVIEW_STARTED ? (Date.now() - PREVIEW_STARTED) / 1000 : 0);
  stopSong(PREVIEW); PREVIEW = null; PREVIEWING = null;
  for (const o of PREVIEW_NOTES) { try { o.stop(); } catch (e) {} }
  PREVIEW_NOTES = [];
  drawPlayButton();
}
function previewSound(name) {
  stopPreview();
  try {
    if (!audio) { audio = new AudioContext(); audioBorn = Date.now(); }
    if (audio.state === "suspended") audio.resume();
    PREVIEWING = name; PREVIEW_STARTED = SONGS[name] ? 0 : Date.now();          // a recording: from when it is heard
    if (SONGS[name]) {
      PREVIEW = startSong(name, .6, PAUSED_AT[name] || 0, false);
      const mine = PREVIEW;
      songData(name).then(d => { if (PREVIEW !== mine) return; PREVIEW_STARTED = Date.now(); PREVIEW_TIMER = setTimeout(() => stopPreview(true), Math.max(0, d.duration - mine.from % d.duration) * 1000); })
        .catch(() => { if (PREVIEW === mine) stopPreview(true); });
    } else {
      const from = PAUSED_AT[name] || 0;
      playSound(name, .25, true, from);
      PREVIEW_TIMER = setTimeout(() => stopPreview(true), Math.max(0, soundLength(name) - from) * 1000);
    }
  } catch (e) { PREVIEWING = null; }
  drawPlayButton();
}
const PLAY_ICON = `<svg class="pp" viewBox="0 0 24 24" role="img" aria-label="play"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>`;
const PAUSE_ICON = `<svg class="pp" viewBox="0 0 24 24" role="img" aria-label="pause"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>`;
function drawPlayButton() {                 // only the chosen sound has one
  for (const b of document.querySelectorAll("#alSound [data-sound]")) {
    const chosen = b.getAttribute("aria-pressed") === "true";
    paint(b, (chosen ? (PREVIEWING === b.dataset.sound ? PAUSE_ICON : PLAY_ICON) : "") + `<span>${esc(SOUND_NAMES[b.dataset.sound] || b.dataset.sound)}</span>`);
  }
}
function hush() {                          // silenced: stop the notes already on their way, at once
  endAlarmSong();
  for (const o of PLAYING) { try { o.stop(); } catch (e) {} }
  PLAYING = []; soundEnds = 0;
}
const soundLength = name => Math.max(...(SOUNDS[name] || SOUNDS.chimes).map(([t, len]) => t + len));
let audio = null, audioBorn = 0, soundEnds = 0, lastSound = 0, ringSince = 0, ringing = "", PLAYING = [];
/* A sound output that came up after the browser opened its audio (a Bluetooth speaker that was switched on later) is
   only used by audio opened afterwards. So the first sound after a quiet spell (a new alarm) opens a fresh one. */
function freshAudio() {          // also every three minutes during a long alarm: a speaker that came up mid-glow gets the sound
  if (audio && (Date.now() - lastSound > 120000 || Date.now() - audioBorn > 180000)) { try { audio.close(); } catch (e) {} audio = null; }
}
function playSound(name, vol, preview = false, from = 0) {   // a preview isn't the alarm: the alarm's hush leaves it be
  try {
    if (!preview) freshAudio();
    if (!audio) { audio = new AudioContext(); audioBorn = Date.now(); }
    if (audio.state === "suspended") audio.resume();
    const t0 = audio.currentTime + .02;
    for (const [at, len, hz, toHz, wave] of SOUNDS[name] || SOUNDS.chimes) {
      if (at + len <= from) continue;                                 // carrying on after a pause
      const o = audio.createOscillator(), g = audio.createGain(), s = t0 + Math.max(0, at - from);
      o.type = wave; o.frequency.setValueAtTime(hz, s); if (toHz !== hz) o.frequency.exponentialRampToValueAtTime(toHz, s + len);
      g.gain.setValueAtTime(0.0001, s); g.gain.exponentialRampToValueAtTime(Math.max(.002, vol), s + .015);
      g.gain.setValueAtTime(Math.max(.002, vol), s + Math.min(len * .4, .06)); g.gain.exponentialRampToValueAtTime(0.0001, s + len);
      o.connect(g).connect(audio.destination); o.start(s); o.stop(s + len + .05);
      if (preview) PREVIEW_NOTES.push(o);
      else { PLAYING.push(o); o.onended = () => { PLAYING = PLAYING.filter(x => x !== o); }; }
    }
  } catch (e) {}
  if (!preview) { soundEnds = Date.now() + soundLength(name) * 1000; lastSound = Date.now(); }
}
/* How the sound comes in, as a level from 0 to full (1). Through the glow it starts barely there, once every 40
   seconds, and comes louder and more often as the light grows, staying under the ringing's first step. Ringing
   starts at a fifth and goes up a tenth every 30 seconds, so it can wake gently and is full after four minutes;
   it repeats until silenced. */
const glowSound = p => ({ level: .02 + .16 * p * p, every: 40000 - 30000 * p });
const ringSound = secs => Math.min(10, 2 + Math.floor(secs / 30)) / 10;
const TONE_FULL = .45;                     // a made note's gain at full (bare tones are louder than recordings)
let RING_FAILED = false;
function wakeNote(words) { $("wakeNoteSays").textContent = words || ""; $("wakeNote").hidden = !words; }     // a grown-up's note
/* The note stays through a second alarm (a "get up for real" one), until the kid leaves the wake-up screen. */
let KEPT = { note: "", at: 0 };
const keptNote = () => Date.now() - KEPT.at < 2 * 3600000 ? KEPT.note : "";
let AWAKE = null;                          // "glow" or "ring" while the bedside screen is showing an alarm
function resetBedside() {
  RING_FAILED = false; $("ringText").textContent = RISE; wakeNote(keptNote());
  $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false; $("wakeGear").hidden = true; $("wakeNews").hidden = true;
}
function wakeAudio() { try { audio = audio || new AudioContext(); if (audio.state === "suspended") audio.resume(); } catch (e) {} }
/* How often to look: every 5 seconds while an alarm glows or rings (the light and the sound change as it goes).
   At night, once a minute (in case an alarm was changed from another screen), and right when the next glow or
   ring is due, so it starts on the minute. Alarms are set to the minute, so nothing is missed in between. */
let ALARM_TIMER = 0;
function alarmAgain(ms) { clearTimeout(ALARM_TIMER); ALARM_TIMER = setTimeout(alarmLoop, Math.max(0, ms)); }
async function alarmLoop() {
  alarmAgain(5000);                       // the next look is booked first: a slow answer never stalls the alarm
  let a; try { a = await api("/api/alarm"); } catch (e) { return; }
  alarmShow(a);
  if (a.mode !== "night") return;         // glowing or ringing: every 5 seconds, as booked
  const due = a.wakes ? new Date(a.wakes) - now() : Infinity;
  alarmAgain(due > 0 ? Math.min(60000, due + 250) : 60000);
}
function alarmShow(a) {
  alarmButton(a);
  const mode = a.mode;
  if (mode !== "ring") { ringSince = 0; ringing = ""; }   // each ring starts soft
  if (mode === "night") {                 // night: leave whatever screen is up alone, unless an alarm put us on bedside
    hush();
    if (AWAKE === "glow" || AWAKE === "ring") { AWAKE = null; KEPT.note = ""; resetBedside(); show("home"); }
    return;
  }
  if (AWAKE !== "glow" && AWAKE !== "ring") resetBedside();      // a new alarm: clear yesterday's report
  AWAKE = mode;
  show("bedside");
  $("bedside").style.backgroundColor = `rgb(${mix(a.progress).join(",")})`;
  $("bedClock").textContent = now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone }).replace(/ [AP]M/, "");
  $("bedSub").textContent = mode === "glow" ? `WAKING UP · ALARM ${a.alarm}` : `ALARM ${a.alarm}`;
  const light = a.progress > .55; $("bedClock").style.color = light ? "var(--deep)" : "var(--bedside)"; $("bedSub").style.color = light ? "var(--deep)" : "var(--bedside)";
  if (mode === "glow") { $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false; }
  if (SONG && SONG.name !== a.sound) endAlarmSong();        // the next alarm took over: its sound alone
  const quietNow = Date.now() > soundEnds;                  // never start the sound over itself
  if (mode === "glow") { const g = glowSound(a.progress); if (!(SONGS[a.sound] && alarmSong(a.sound, g.level)) && quietNow && Date.now() - lastSound > g.every) playSound(a.sound, g.level * TONE_FULL); }
  if (mode === "ring") {
    if (ringing !== `${a.id}:${a.date}`) { ringing = `${a.id}:${a.date}`; ringSince = Date.now(); }   // a new alarm starts soft
    $("ring").hidden = false; $("bedClock").hidden = true; $("bedSub").hidden = true;
    if (!RING_FAILED) $("ringText").textContent = a.message || RISE;
    wakeNote(a.note || keptNote());
    const level = ringSound((Date.now() - ringSince) / 1000);
    if (!(SONGS[a.sound] && alarmSong(a.sound, level)) && quietNow) playSound(a.sound, level * TONE_FULL);
  }
}
$("silence").addEventListener("click", async e => {
  e.stopPropagation();
  hush();
  const r = await post("/api/alarm/silence");                            // what's ringing now, nothing later
  if (!r.ok) { RING_FAILED = true; $("ringText").textContent = "Couldn't silence. Tap again!"; return; }        // keep ringing: it's still on
  AWAKE = "silenced";
  if (r.data.note) KEPT = { note: r.data.note, at: Date.now() };
  wakeNote(keptNote());                                  // it stays until the kid leaves this screen
  $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false;
  $("bedClock").textContent = now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone }).replace(/ [AP]M/, "");
  $("bedSub").textContent = "GOOD MORNING · TAP FOR COMMAND CENTER";
  $("bedside").style.backgroundColor = "rgb(159,211,255)";
  $("wakeGear").hidden = !$("wakeGear").innerHTML;    // wake-up report starts with how to gear up
  wakeNews();
});
/* the wake-up report: what was earned overnight, after how to gear up. Seen once it's shown. */
async function wakeNews() {
  let p; try { p = await api("/api/progress"); } catch (e) { return; }
  if (AWAKE !== "silenced") return;                          // the kid already left the wake-up screen: nothing was shown
  PROG = p; applyReveal(p.reveal); drawTiles(1); spotlight();
  const n = (p.news || []).slice(0, 3);
  $("wakeNews").innerHTML = n.map(x => `<div>${star(true)}${esc(x.say)}</div>`).join("");
  $("wakeNews").hidden = !n.length;
  if (n.length) post("/api/news/seen", { ids: n.map(x => x.id) });   // only what was shown; the rest waits
}
$("bedside").addEventListener("click", () => {        // after the alarm, a tap anywhere goes back to Command Center
  if (AWAKE === "silenced") { AWAKE = null; KEPT.note = ""; resetBedside(); show("home"); loadProgress(); }
});
/* Chromium only plays sound after someone has touched the page. The first touch unlocks it for the alarm.
   The Pi's kiosk must also start Chromium with --autoplay-policy=no-user-gesture-required, so a screen nobody
   has touched since boot still rings. tools/check.py looks for that flag once the kiosk launcher exists. */
addEventListener("pointerdown", wakeAudio, { once: true });

/* ---- levels, stars and the logbook (docs/progression.md) ---- */
let PROG = null, LV_TAB = null, F = null;
const STAR_PATH = "M12 2.6l2.8 6 6.6.8-4.9 4.5 1.3 6.5L12 17.2l-5.8 3.2 1.3-6.5-4.9-4.5 6.6-.8z";
const star = (on, label = "") => `<svg class="star ${on ? "on" : "off"}" viewBox="0 0 24 24" ${label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"'}><path d="${STAR_PATH}" ${on ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="2"'}/></svg>`;
const EVIDENCE = { device: "COMMAND CENTER CHECKS IT", checked: "CHECKED AGAINST THE REAL SKY", predict: "YOUR PREDICTION, CHECKED", honor: "ON YOUR HONOR" };
const FORM_NAMES = { moonspot: "Log the moon", planet: "Log a planet", station: "Log the space station", predict: "Predict the full moon", plan: "Plan a sighting", meteors: "Log a meteor count", why: "Why?" };
const POINT = [5, 20, 42, 67, 86];                    // the arm in each pointing picture, degrees above the ground
const LOCAL_HOUR = () => +now().toLocaleString("en-US", { hour: "numeric", hourCycle: "h23", timeZone: tz.zone });
const quiet = () => { const h = LOCAL_HOUR(); return h >= 21 || h < 7; };   // nothing pops up at night

async function loadProgress() {
  try { PROG = await api("/api/progress"); } catch (e) { return; }
  applyReveal(PROG.reveal);
  drawTiles(1); spotlight(); drawNews(); drawReminder();
  if (!$("levels").hidden) drawLevels();
  if (!$("logbook").hidden) drawLogbook();
}
const mission = () => PROG && PROG.missions[0];
const currentLevel = m => m.levels.find(l => l.open && !l.star) || m.levels.filter(l => l.open).at(-1);
function starsFor(n) {
  const m = PROG && PROG.missions.find(x => x.mission === n);
  return m ? `<span class="stars" role="img" aria-label="${m.stars} of 3 stars">${m.levels.map(l => star(l.star)).join("")}</span>` : "";
}
/* The step the kid is on. Level 1's are done by tapping something on the screen, so that thing gets a "YOUR MISSION"
   tag. Later ones are done at a window and then logged, so they get a button that opens what to do and "Log it". */
const panelOf = t => t.panel === "skyList" ? "skyListPanel" : t.panel;
function nextTask(m) {
  const out = t => { const el = panelOf(t) && $(panelOf(t)); return !!el && el.hidden; };       // not on the screen yet
  const lv = currentLevel(m);
  return lv && !lv.star && lv.tasks.find(t => !t.done && !out(t)) || null;
}
function spotlight() {
  for (const el of document.querySelectorAll(".spot")) el.classList.remove("spot");
  const m = mission(); if (!m) return;
  const t = nextTask(m), id = t && !t.form && panelOf(t);
  $("missionBtn").hidden = !(t && t.form && REVEAL.more);
  if (t && t.form) paint($("missionBtn"), `<span>YOUR MISSION</span><b>${esc(t.text.split(/[.:]/)[0])}</b>${t.progress && t.progress[1] > 1 ? `<span>${t.progress[0]} OF ${t.progress[1]}</span>` : ""}<span aria-hidden="true">▶</span>`);
  if (id && $(id)) {
    $(id).classList.add("spot");
    if (!REVEAL.more && $("sky").contains($(id))) $("feature").classList.add("spot");        // at first, show the way there
  }
  const n = m.stars; $("levelsBtn").innerHTML = `LEVELS ${m.levels.map(l => l.star ? "★" : "☆").join("")}`;
  $("levelsBtn").setAttribute("aria-label", `Levels: ${n} of 3 stars`);
}

function drawNews() {
  const n = PROG.news || [];
  $("news").hidden = !n.length || quiet() || !REVEAL.more;
  if (!$("news").hidden) $("news").innerHTML = `${star(true)}${esc(n[0].say)}${n.length > 1 ? ` <small>${n.length - 1} MORE · TAP FOR NEXT</small>` : " <small>TAP TO CLOSE</small>"}`;
}
$("news").addEventListener("click", async () => {                 // this one has been seen; the next shows
  const n = (PROG && PROG.news) || []; if (!n.length) return;
  await post("/api/news/seen", { ids: [n[0].id] });
  PROG.news = n.slice(1); drawNews(); loadProgress();
});

let REMINDED = null;
function drawReminder() {
  const r = PROG.reminder;
  $("remind").hidden = !r || !$("bedside").hidden;
  if (!r) return;
  $("remind").textContent = r.say;
  if (REMINDED !== r.at) { REMINDED = r.at; tone(.12, 660, .4); setTimeout(() => tone(.12, 880, .4), 450); }
}
function cheer(earned) {
  if (!earned || !earned.length) return;
  if (CHEER_WAITS) { WAITING.push(...earned); return; }
  cheer.lines = [...new Set([...($("cheer").hidden ? [] : cheer.lines || []), ...earned])];     // a second one joins the first
  $("cheer").innerHTML = star(true) + cheer.lines.map(x => `<div>${esc(x)}</div>`).join("");
  cheer.at = Date.now();
  $("cheer").hidden = false;
  if (!quiet()) { tone(.08, 784, .25); setTimeout(() => tone(.08, 1047, .4), 260); }   // silent at night
  clearTimeout(cheer.t); cheer.t = setTimeout(() => { $("cheer").hidden = true; }, 5000);
}
$("cheer").addEventListener("click", () => { $("cheer").hidden = true; });

/* the screen tells Command Center what it saw (the Sky Command tour) */
async function sawIt(what) { const r = await post("/api/saw", { what }); if (r.ok) { cheer(r.data.earned); loadProgress(); } }

/* ---- levels screen ---- */
async function openLevels() {
  if (!PROG) await loadProgress();                    // tapped before the first load finished: wait for it
  const m = mission(); if (!m) return;
  LV_TAB = currentLevel(m).level; drawLevels(); show("levels");
}
function drawLevels() {
  const m = mission(); if (!m) return;
  paint($("lvTabs"), m.levels.map(l => {
    const got = l.tasks.filter(t => t.done).length;
    const sub = !l.open ? "LOCKED" : l.star ? "STAR EARNED" : l.level === 1 ? `${got} OF ${l.tasks.length} DONE` : `${got} OF ${l.need} FOR THE STAR`;
    return `<button type="button" role="tab" class="lv-tab${l.open ? "" : " locked"}" data-tab="${l.level}" aria-selected="${LV_TAB === l.level}">${star(l.star, l.star ? "Star earned" : "No star yet")}<b>${l.level} · ${esc(l.name)}</b><span>${sub}</span></button>`;
  }).join(""));
  const l = m.levels[LV_TAB - 1];
  if (!l.open) { $("lvBody").innerHTML = `<div class="locked-note">Earn level ${l.level - 1}'s star to open this one.</div>`; return; }
  const note = l.level === 1 ? "All three on build day. Command Center checks each one." : "Any two earn the star. The third stays open, for when the sky cooperates.";
  const next = nextTask(m);
  $("lvBody").innerHTML = `<p class="lv-note">${note}</p>` + l.tasks.map(t => {
    const meta = [EVIDENCE[t.evidence], t.progress && `${t.progress[0]} OF ${t.progress[1]}`, t.marked && "MARKED DONE BY A GROWN-UP"].filter(Boolean).join(" · ");
    const acts = [];
    if (!t.done && t.form) acts.push(`<button type="button" class="t-act" data-form="${t.form}" data-task="${t.id}">${t.form === "plan" ? "Pick a pass" : t.form === "predict" ? "Predict" : "Log it"}</button>`);
    if (!t.done && !t.form && t.panel) acts.push(`<button type="button" class="t-act" data-goto="${t.panel}">Show me</button>`);
    if (t.form === "plan" && !t.done) acts.push(`<button type="button" class="t-act alt" data-form="station" data-task="${t.id}">Log it</button>`);
    if (t.why && !t.why.answered) acts.push(`<button type="button" class="t-act alt" data-form="why" data-task="${t.id}">Why?</button>`);
    return `<div class="task${t.done ? " done" : t === next ? " next" : ""}" data-id="${t.id}"><span class="tick" role="img" aria-label="${t.done ? "Done" : "Not done yet"}">${t.done ? "✓" : ""}</span>
      <div><p>${esc(t.text)}</p><div class="t-meta">${esc(meta)}${t.chance ? ` · <span class="chance">${esc(t.chance.toUpperCase())}</span>` : ""}</div>${t.alt ? `<div class="t-alt">${esc(t.alt)}</div>` : ""}</div>
      <div class="t-acts">${acts.join("")}</div></div>`;
  }).join("");
}
$("levels").addEventListener("click", e => {
  const tab = e.target.closest("[data-tab]"); if (tab) { LV_TAB = +tab.dataset.tab; drawLevels(); return; }
  const f = e.target.closest("[data-form]"); if (f) openForm(f.dataset.form, f.dataset.task);
  const g = e.target.closest("[data-goto]"); if (g) { if (g.dataset.goto === "alarmBtn") openAlarm(); else show("sky"); }
});

/* ---- logging forms ---- */
const taskById = id => mission().levels.flatMap(l => l.tasks).find(t => t.id === id);
function lookedText(mins) {
  if (!mins) return "Just now";
  const t = new Date(now().getTime() - mins * 60000);
  const day = t.toLocaleDateString("en-US", { timeZone: tz.zone }) === now().toLocaleDateString("en-US", { timeZone: tz.zone }) ? "Today" : "Yesterday";
  return `${day} ${t.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone })}`;
}
function pointer(i) {     // a kid pointing: arm at POINT[i] degrees above the ground, a dashed sight line to the moon
  const a = POINT[i] * Math.PI / 180, at = r => [(40 + r * Math.cos(a)).toFixed(1), (64 - r * Math.sin(a)).toFixed(1)];
  const [hx, hy] = at(24), [sx, sy] = at(52), [mx, my] = at(57);
  return `<svg viewBox="0 0 150 120" aria-hidden="true"><line x1="6" y1="108" x2="144" y2="108" stroke="#3B5374" stroke-width="3"/>
    <circle cx="40" cy="44" r="9" fill="none" stroke="#D8EEFF" stroke-width="4"/><path d="M40 53v30M40 83l-10 25M40 83l10 25" stroke="#D8EEFF" stroke-width="4" stroke-linecap="round" fill="none"/>
    <line x1="40" y1="64" x2="${hx}" y2="${hy}" stroke="#FFC23C" stroke-width="5" stroke-linecap="round"/>
    <line x1="${hx}" y1="${hy}" x2="${sx}" y2="${sy}" stroke="#FFC23C" stroke-width="2" stroke-dasharray="4 5"/><circle cx="${mx}" cy="${my}" r="5" fill="#F4ECD0"/></svg>`;
}
const pressed = v => `aria-pressed="${!!v}"`;
function openForm(name, taskId) {
  F = { name, task: taskById(taskId), minutes: 0, angle: null, facing: null, planet: null, pass: null, to: null, fades: null, count: 0, choice: null, date: null, done: false };
  if (name === "predict") F.date = F.task.next_full || now().toISOString().slice(0, 10);
  $("formTitle").textContent = FORM_NAMES[name]; $("formMsg").textContent = ""; $("formSend").hidden = false;
  drawForm(); $("form").hidden = false;
}
function drawForm() {
  const t = F.task, when = `<div class="f-row"><span class="list-title">WHEN DID YOU LOOK?</span><div class="stepper big"><button type="button" data-f="-60" aria-label="An hour earlier">−1h</button><button type="button" data-f="-15" aria-label="15 minutes earlier">−</button><b>${lookedText(F.minutes)}</b><button type="button" data-f="15" aria-label="15 minutes later">+</button><button type="button" data-f="60" aria-label="An hour later">+1h</button></div></div>`;
  const DIRS = ["NW", "N", "NE", "W", "", "E", "SW", "S", "SE"];
  const facing = `<div class="f-row"><span class="list-title">WHICH WAY DID YOU FACE?</span><div class="compass">${DIRS.map(d => d ? `<button type="button" class="pick" data-facing="${d}" ${pressed(F.facing === d)}>${d}</button>` : "<i>YOU</i>").join("")}</div></div>`;
  const angles = `<div class="f-row"><span class="list-title">HOW DID YOU POINT AT IT?</span><div class="angles">${(PROG.angles || []).map((a, i) => `<button type="button" class="angle" data-angle="${i}" ${pressed(F.angle === i)}>${pointer(i)}<span>${esc(a)}</span></button>`).join("")}</div></div>`;
  let html = "", ready = false;
  if (F.name === "moonspot") { html = `<div class="f-two">${facing}${when}</div>` + angles; ready = F.angle !== null && !!F.facing; }
  else if (F.name === "planet") {
    html = `<div class="f-row"><span class="list-title">WHICH PLANET?</span><div class="picks">${["Mercury", "Venus", "Mars", "Jupiter", "Saturn"].map(p => `<button type="button" class="pick" data-planet="${p}" ${pressed(F.planet === p)}>${p}</button>`).join("")}</div></div>` + `<div class="f-two">${facing}${when}</div>` + angles;
    ready = F.angle !== null && !!F.planet && !!F.facing;
  } else if (F.name === "station") {
    const recent = t.recent || [];
    const dirs = ["NW", "N", "NE", "W", "", "E", "SW", "S", "SE"];
    html = `<div class="f-row"><span class="list-title">WHICH PASS DID YOU SEE?</span><div class="picks cols">${recent.length ? recent.map(x => `<button type="button" class="pick" data-pass="${esc(x.start)}" ${pressed(F.pass === x.start)}>${esc(x.label)}</button>`).join("") : "<p class='f-q'>No passes in the last day and a half to log. Catch the next one!</p>"}</div></div>
      <div class="f-two"><div class="f-row"><span class="list-title">WHERE DID IT DISAPPEAR?</span><div class="compass">${dirs.map(d => d ? `<button type="button" class="pick" data-to="${d}" ${pressed(F.to === d)}>${d}</button>` : "<i>YOU</i>").join("")}</div></div>
      <div class="f-row"><span class="list-title">HOW DID IT DISAPPEAR?</span><div class="picks stack"><button type="button" class="pick" data-fades="1" ${pressed(F.fades === true)}>It faded out in the middle of the sky</button><button type="button" class="pick" data-fades="0" ${pressed(F.fades === false)}>It stayed bright until the horizon</button></div></div></div>`;
    ready = !!F.pass && !!F.to && F.fades !== null;
  } else if (F.name === "plan") {
    const up = t.upcoming || [];
    html = `<div class="f-row"><span class="list-title">PICK A PASS · COMMAND CENTER CHIMES 2 MINUTES BEFORE</span><div class="picks cols">${up.length ? up.map(x => `<button type="button" class="pick" data-pass="${esc(x.start)}" ${pressed(F.pass === x.start)}>${esc(x.label)}${x.planned ? " · PLANNED" : ""}</button>`).join("") : "<p class='f-q'>No passes you can see in the next 5 days.</p>"}</div></div>`;
    ready = !!F.pass;
  } else if (F.name === "predict") {
    const d = new Date(F.date + "T12:00:00");
    html = `<p class="f-q">${t.next_full ? `The next full moon is ${esc(fmtLong(t.next_full))}. ` : ""}When will the one after that be?</p>
      <div class="stepper big"><button type="button" data-days="-7" aria-label="A week earlier">−7</button><button type="button" data-days="-1" aria-label="A day earlier">−</button><b>${d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}</b><button type="button" data-days="1" aria-label="A day later">+</button><button type="button" data-days="7" aria-label="A week later">+7</button></div>`;
    ready = true;
  } else if (F.name === "meteors") {
    html = `<p class="f-q">How many shooting stars did you count in 15 minutes?</p><div class="stepper big"><button type="button" data-count="-1" aria-label="One fewer">−</button><b>${F.count}</b><button type="button" data-count="1" aria-label="One more">+</button><button type="button" data-count="5" aria-label="Five more">+5</button></div>
      ${t.alt ? `<p class="f-q">${esc(t.alt)}</p><button type="button" class="pick" data-rocket="1">I watched a rocket launch live</button>` : ""}`;
    ready = true;
  } else if (F.name === "why") {
    html = `<p class="f-q">${esc(t.why.question)}</p><div class="picks stack">${t.why.choices.map((c, i) => `<button type="button" class="pick" data-choice="${i}" ${pressed(F.choice === i)}>${esc(c)}</button>`).join("")}</div>`;
    ready = F.choice !== null;
  }
  $("formBody").innerHTML = html; $("formSend").disabled = !ready || F.done;
}
const fmtLong = ymd => new Date(ymd + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
$("formBody").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || F.done) return;
  const d = b.dataset;
  if (d.f) F.minutes = Math.max(0, Math.min(1080, F.minutes - +d.f));        // minutes ago: earlier is more
  else if (d.angle) F.angle = +d.angle;
  else if (d.planet) F.planet = d.planet;
  else if (d.pass) F.pass = d.pass;
  else if (d.to) F.to = d.to;
  else if (d.facing) F.facing = d.facing;
  else if (d.fades) F.fades = d.fades === "1";
  else if (d.count) F.count = Math.max(0, Math.min(500, F.count + +d.count));
  else if (d.choice) F.choice = +d.choice;
  else if (d.days) { const x = new Date(F.date + "T12:00:00"); x.setDate(x.getDate() + +d.days); F.date = x.toISOString().slice(0, 10); }
  else if (d.rocket) return send({ form: "rocket" });
  else return;
  drawForm();
});
async function send(body) {
  const mine = F;
  $("formSend").disabled = true;                              // one tap, one answer: a double tap can't spend two tries
  const r = await post("/api/log", body);
  cheer(r.data.earned); loadProgress();
  if (F !== mine) return;                                     // closed or switched forms while waiting
  $("formMsg").textContent = r.data.say || r.data.error || "";
  if (r.ok && (r.data.ok || r.data.final)) { F.done = true; $("formSend").hidden = true; }   // done, or no more goes tonight
  drawForm();
}
$("formSend").addEventListener("click", () => {
  const b = { form: F.name };
  if (F.name === "moonspot" || F.name === "planet") Object.assign(b, { minutes_ago: F.minutes, angle: F.angle, facing: F.facing, planet: F.planet || undefined });
  if (F.name === "station") Object.assign(b, { pass: F.pass, to: F.to, fades: F.fades });
  if (F.name === "plan") b.pass = F.pass;
  if (F.name === "predict") b.date = F.date;
  if (F.name === "meteors") b.count = F.count;
  if (F.name === "why") Object.assign(b, { task: F.task.id, choice: F.choice });
  send(b);
});
$("formClose").addEventListener("click", () => { $("form").hidden = true; F = null; });

/* ---- logbook ---- */
/* the task that logs a counter, once its level is open: logging carries on after the task is done */
const logTask = id => { const m = mission(); return m && m.levels.filter(l => l.open).flatMap(l => l.tasks).find(t => t.counter === id && t.form); };
for (const id of ["lbRings", "lbMore"]) $(id).addEventListener("click", e => { const f = e.target.closest("[data-form]"); if (f) openForm(f.dataset.form, f.dataset.task); });
function ringSvg(frac, count) {
  const c = 2 * Math.PI * 70, arc = frac > 0 ? `<circle cx="85" cy="85" r="70" fill="none" stroke="#3FE0C5" stroke-width="16" stroke-linecap="round" stroke-dasharray="${(c * frac).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 85 85)"/>` : "";
  return `<svg viewBox="0 0 170 170" aria-hidden="true"><circle cx="85" cy="85" r="70" fill="none" stroke="#1B3452" stroke-width="16"/>${arc}
    <text x="85" y="100" text-anchor="middle" fill="#fff" font-size="46" font-weight="800" font-family="Chakra Petch, system-ui">${count}</text></svg>`;
}
async function openLogbook() { await loadProgress(); if (!PROG) return; drawLogbook(); show("logbook"); }
function drawLogbook() {
  const lb = PROG.logbook, rank = PROG.rank;
  $("lbRank").textContent = `LOGBOOK · RANK: ${rank.name.toUpperCase()}${rank.star ? " ★" : ""}`;
  const ringed = lb.yours.filter(c => lb.rings.includes(c.id));
  paint($("lbRings"), ringed.map(c => { const t = logTask(c.id);
    return `<div class="lb-ring"><div role="img" aria-label="${esc(c.name)}: ${c.count}, next milestone ${c.next}">${ringSvg(c.ring, c.count)}</div><b>${esc(c.name)}</b><span>NEXT MILESTONE: ${c.next}</span>${t ? `<button type="button" class="t-act" data-form="${t.form}" data-task="${t.id}">Log one</button>` : ""}</div>`; }).join(""));
  const rest = lb.yours.filter(c => !lb.rings.includes(c.id));
  const logBtn = c => { const t = logTask(c.id); return t ? ` <button type="button" class="t-act alt" data-form="${t.form}" data-task="${t.id}">Log one</button>` : ""; };
  paint($("lbMore"), rest.map(c => `<li>${esc(c.name)}: ${c.count}${c.next ? ` · next ${c.next}` : " · every milestone!"}${logBtn(c)}</li>`).join("")
    + lb.yours.filter(c => c.reached.length).map(c => `<li>${star(true)} ${esc(c.name)}: ${c.reached.join(", ")}</li>`).join(""));
  paint($("lbStation"), lb.station.map(c => `<li>${esc(c.name)}: ${c.count.toLocaleString("en-US")}</li>`).join(""));
  const best = lb.records.filter(r => r.value != null).map(r => `<li>${esc(r.name)}: ${esc(r.label || r.value)}</li>`)
    .concat(lb.firsts.filter(f => f.got).map(f => `<li>${star(true)} ${esc(f.name)}</li>`));
  paint($("lbBest"), best.length ? `<ul class="list small">${best.join("")}</ul>` : "<p>Records and firsts start with Mission 2: the farthest plane, your first military plane, and more.</p>");
}

/* ---- grown-ups: everything here needs the PIN ---- */
let GU_PIN = "", GU_CONFIRM = false;
function openGrownup(ask) { if ($("grownup").hidden) guFrom(); GU_PIN = ""; GU_CONFIRM = false; GU_RESTORE = null; $("guRestore").textContent = "Restore from USB stick"; $("guMain").hidden = true; $("guGate").hidden = false; $("guGateMsg").textContent = typeof ask === "string" ? ask : ""; drawPin(); show("grownup"); }
function guFrom() {            // Back goes where the grown-up came from
  const from = !$("logbook").hidden ? "logbook" : "home";
  $("guBack").dataset.go = from; $("guBack").textContent = from === "logbook" ? "◀ Logbook" : "◀ Back";
}
const drawPin = () => { $("guDots").textContent = "•".repeat(GU_PIN.length) || " "; };
async function grownup(body) { return post("/api/grownup", { pin: GU_PIN, ...body }); }
$("guPad").addEventListener("click", async e => {
  const k = e.target.closest("[data-gk]"); if (!k) return;
  if (k.dataset.gk === "back") GU_PIN = GU_PIN.slice(0, -1);
  else if (k.dataset.gk === "ok") {
    const r = await grownup({ do: "summary" });
    if (r.status === 409 && r.data.setup) { $("guGateMsg").textContent = r.data.error; GU_PIN = ""; drawPin(); return openSetup(); }
    if (!r.ok) { $("guGateMsg").textContent = r.data.error; GU_PIN = ""; drawPin(); return; }
    $("guGate").hidden = true; $("guMain").hidden = false; drawSummary(r.data); return;
  } else if (GU_PIN.length < 4) GU_PIN += k.dataset.gk;
  drawPin();
});
function drawSummary(sum) {
  $("guTasks").innerHTML = sum.missions.map(m => m.levels.map(l => `<div class="gu-lv">MISSION ${m.mission} · LEVEL ${l.level} · ${esc(l.name.toUpperCase())} ${l.star ? "★" : ""}</div>`
    + l.tasks.map(t => `<div class="gu-row"><div>${t.done ? "✓" : "○"} ${esc((t.text.match(/^[^.?!]*[.?!]/) || [t.text])[0])}<br><small>${EVIDENCE[t.evidence]}${t.marked ? " · MARKED DONE" : ""}</small></div>${t.done ? "" : `<button type="button" class="opt" data-mark="${t.id}">Mark done</button>`}</div>`).join("")).join("")).join("");
  $("guIdeas").innerHTML = sum.ideas.length ? sum.ideas.map(i => `<li>${esc(i)}</li>`).join("") : "<li>None yet: they come with each star.</li>";
  $("guMsg").textContent = `Explorer ${sum.explorers}.${sum.sticks.length ? " USB stick: " + sum.sticks.join(", ") + "." : ""}`;
}
async function guDo(body) {
  const r = await grownup(body);
  $("guMsg").textContent = r.data.say || r.data.error || "";
  if (r.ok) { const s = await grownup({ do: "summary" }); if (s.ok) { const msg = $("guMsg").textContent; drawSummary(s.data); $("guMsg").textContent = msg; } await loadActivation(); loadProgress(); }
}
$("guTasks").addEventListener("click", e => { const b = e.target.closest("[data-mark]"); if (b) guDo({ do: "mark", task: b.dataset.mark }); });
$("guExport").addEventListener("click", () => guDo({ do: "export" }));
let GU_RESTORE = null;                                          // the backup a first tap found; a second tap restores it
$("guRestore").addEventListener("click", async () => {
  const r = await grownup({ do: "restore", file: GU_RESTORE || undefined });
  $("guMsg").textContent = r.data.say || r.data.error || "";
  GU_RESTORE = r.ok && r.data.confirm ? r.data.confirm : null;
  $("guRestore").textContent = GU_RESTORE ? "Tap again to restore" : "Restore from USB stick";
  if (r.ok && !r.data.confirm) { await loadActivation(); loadProgress(); }
});
$("guExplorer").addEventListener("click", () => {
  if (!GU_CONFIRM) { GU_CONFIRM = true; $("guExplorer").textContent = "Tap again: start a new explorer"; return; }
  GU_CONFIRM = false; $("guExplorer").textContent = "New explorer"; guDo({ do: "new-explorer" });
});
$("guSetup").addEventListener("click", async () => {
  const pin = GU_PIN, r = await grownup({ do: "settings" });
  if (!r.ok) { $("guMsg").textContent = r.data.error || ""; return; }
  await openSetup(r.data); SETUP.current_pin = pin; KEYFOR = "zip"; drawSetup();
});

/* notes from a phone: shown at the next ring. Off until it's turned on here, behind the PIN. */
let PHONE_ASK = 0;
async function phoneDo(what) {
  const ask = ++PHONE_ASK, r = await grownup({ do: what });
  if (ask !== PHONE_ASK) return;                        // closed, or the grown-up has left: the code stays private
  $("phMsg").textContent = r.ok ? "" : r.data.error || "Couldn't do that. Try again.";
  if (r.ok) drawPhone(r.data.phone);
  $("phone").hidden = false;
}
function drawPhone(p) {
  const what = "Write a note after bedtime. It's on the screen when the alarm rings, once.";
  $("phBody").innerHTML = !p.on ? `<div><p class="f-q">${what}</p><p class="ph-fine">This opens one page on your home Wi-Fi. A phone with the code can write the note and see when the alarm next rings. Nothing else on Command Center can be reached.</p><div class="tn-acts"><button type="button" class="save" data-phone="phone-on">Turn on</button></div></div>`
    : `${p.qr ? `<div class="ph-qr" role="img" aria-label="Code to scan with your phone">${p.qr}</div>` : ""}<div>${p.qr ? `<p class="f-q">Scan this with your phone's camera, on the same Wi-Fi. Then bookmark the page.</p><p class="ph-fine">${what} If the bookmark stops working, scan again.</p>` : `<p class="f-q">Command Center isn't on Wi-Fi right now. Connect it, then open this again.</p>`}
      <div class="tn-acts"><button type="button" class="opt" data-phone="phone-new">New code</button><button type="button" class="opt" data-phone="phone-off">Turn off</button></div><p class="ph-fine">A new code stops phones that have the old one.</p></div>`;
}
$("guPhone").addEventListener("click", () => phoneDo("phone"));
$("phBody").addEventListener("click", e => { const b = e.target.closest("[data-phone]"); if (b) phoneDo(b.dataset.phone); });
function closePhone() { PHONE_ASK++; $("phone").hidden = true; $("phBody").innerHTML = ""; }        // the code doesn't stay on the page
$("phClose").addEventListener("click", closePhone);

/* ---- Wi-Fi, away from home: join another network. The ones Command Center remembers (home) stay. ---- */
let WIFI = null, WIFI_ASK = 0, WIFI_BUSY = false, WIFI_AGAIN = null;        // WIFI_AGAIN: a remembered network that wouldn't join, to try a new password on
const wfBars = n => n >= 75 ? "▂▄▆█" : n >= 50 ? "▂▄▆" : n >= 25 ? "▂▄" : "▂";
async function wifiDo(body) {
  const ask = ++WIFI_ASK, r = await grownup(body);
  if (ask !== WIFI_ASK) return null;                          // closed, or the grown-up has left
  return r;
}
async function openWifi() {
  WIFI_AGAIN = null;
  paint($("wfList"), ""); paint($("wfSide"), ""); $("wfMsg").textContent = "Looking for networks…"; $("wifi").hidden = false;
  await lookWifi();
}
async function lookWifi() {
  $("wfMsg").textContent = "Looking for networks…";
  const r = await wifiDo({ do: "wifi" });
  if (!r) return;
  $("wfMsg").textContent = r.ok ? "" : r.data.error || "Couldn't look. Try again.";
  if (r.ok) drawWifi(r.data.wifi);
}
function drawWifi(w) {
  WIFI = w;
  if (!w.supported || !w.can) {
    paint($("wfList"), `<p class="ph-fine">${w.supported ? "This Pi won't let Command Center change Wi-Fi. Connect over SSH and run skywave-doctor: it says how to fix that." : "Command Center couldn't reach NetworkManager. Tap Close and open Wi-Fi again in a moment. (Wi-Fi setup needs Raspberry Pi OS Bookworm or newer.)"}</p>`);
    paint($("wfSide"), "");
    return;
  }
  paint($("wfList"), w.networks.map(n => {
    const tags = [n.in_use && "CONNECTED", n.saved && !n.in_use && "REMEMBERED", n.kind === "unsupported" && "NEEDS A USER NAME: CAN'T JOIN"].filter(Boolean).join(" · ");
    return `<button type="button" class="opt wf-net" data-ssid="${esc(n.ssid)}"${n.kind === "unsupported" ? ' data-no="1" disabled' : ""}${n.in_use ? ' aria-pressed="true"' : ""}>`
      + `<span class="wf-name">${esc(n.ssid)}${tags ? `<small>${esc(tags)}</small>` : ""}</span>`
      + `<span class="wf-bars" aria-hidden="true">${wfBars(n.signal)}</span>`
      + (n.kind === "password" ? `<svg class="wf-lock" aria-label="Needs a password" role="img"><use href="#i-lock"/></svg>` : `<span></span>`) + `</button>`;
  }).join("") || `<p class="ph-fine">No networks in range. Move closer to the router, then tap Look again.</p>`);
  paint($("wfSide"), `<p class="wf-now">${w.connected ? `On ${esc(w.connected)}` : "Not on Wi-Fi"}</p>`
    + (w.saved.length ? `<p class="ph-fine">Remembered: ${esc(w.saved.join(", "))}. Joining another network keeps these, so Command Center goes back to them at home.</p>` : "")
    + (WIFI_AGAIN ? `<button type="button" class="opt" data-wf="again">New password for ${esc(WIFI_AGAIN)}</button>` : "")
    + `<button type="button" class="opt" data-wf="look">Look again</button><button type="button" class="opt" data-wf="hidden">Network not listed</button>`);
}
function wifiBusy(on) {
  WIFI_BUSY = on;
  for (const b of $("wifi").querySelectorAll(".wf-net, [data-wf]")) b.disabled = on || b.dataset.no === "1";
}
async function wifiJoin(ssid, password, hidden) {
  if (WIFI_BUSY) return;
  const ask = ++WIFI_ASK;                                       // a look still on its way must not draw over this
  wifiBusy(true);
  $("wfMsg").textContent = `Joining ${ssid}… this can take up to half a minute.`;
  const r = await grownup({ do: "wifi-join", ssid, password: password || undefined, hidden: hidden || undefined });
  wifiBusy(false);
  if (ask !== WIFI_ASK || $("wifi").hidden) return;             // the grown-up left (or left and came back) while it joined
  $("wfMsg").textContent = r.data.say || r.data.error || "Couldn't join. Try again.";
  WIFI_AGAIN = r.ok ? null : r.data.again ? ssid : null;
  if (r.data.wifi) drawWifi(r.data.wifi); else if (WIFI) drawWifi(WIFI);
}
const wifiPassword = (ssid, hidden) => typeWords(`Wi-Fi password for ${ssid}${hidden ? " (none? tap Done)" : ""}`, "", 64, pw => {
  if (!pw && !hidden) { $("wfMsg").textContent = "Type the password, then tap Done."; return; }
  wifiJoin(ssid, pw, hidden);
}, true);
$("wfList").addEventListener("click", e => {
  const b = e.target.closest("[data-ssid]"); if (!b || WIFI_BUSY) return;
  const n = (WIFI?.networks || []).find(x => x.ssid === b.dataset.ssid); if (!n) return;
  if (n.in_use) $("wfMsg").textContent = `Already on ${n.ssid}.`;
  else if (n.kind === "password" && !n.saved) wifiPassword(n.ssid, false); else wifiJoin(n.ssid);
});
$("wfSide").addEventListener("click", e => {
  const b = e.target.closest("[data-wf]"); if (!b || WIFI_BUSY) return;
  if (b.dataset.wf === "look") lookWifi();
  else if (b.dataset.wf === "again") wifiPassword(WIFI_AGAIN, false);
  else typeWords("Network name", "", 32, name => { if (name) wifiPassword(name, true); }, true);
});
function closeWifi() { WIFI_ASK++; WIFI_AGAIN = null; WIFI = null; $("wifi").hidden = true; paint($("wfList"), ""); paint($("wfSide"), ""); $("wfMsg").textContent = ""; }
$("wfClose").addEventListener("click", closeWifi);
$("guWifi").addEventListener("click", openWifi);

/* ---- software updates: what is installed, what the last look found, and a look now ---- */
let UPD_ASK = 0;
const updWhen = iso => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: tz.zone }); };
const updResult = t => /^could not check/.test(t || "") ? "couldn't reach the internet to check (is the Wi-Fi on?)" : t || "no answer";
function drawUpdate(u, waiting) {
  $("upNow").textContent = u.build ? `Skywave build ${u.build}` : "Skywave";
  $("upLast").textContent = u.checked ? `Last looked ${updWhen(u.checked)}: ${updResult(u.result)}.` : "It hasn't looked for an update yet. It looks each afternoon, and when you tap the button.";
  $("upCheck").disabled = !!waiting;
}
async function openUpdate() {
  const ask = ++UPD_ASK;
  $("upNow").textContent = ""; $("upLast").textContent = ""; $("upMsg").textContent = ""; $("upCheck").disabled = true; $("upd").hidden = false;
  const r = await grownup({ do: "update" });
  if (ask !== UPD_ASK) return;                                // closed (or the grown-up has left) meanwhile
  const u = r.ok && r.data && r.data.update;
  if (!u) { $("upCheck").disabled = false; $("upMsg").textContent = r.data?.error || "Couldn't look. Try again."; return; }
  drawUpdate(u, u.asking);
  if (u.asking) waitUpdate(ask);
}
async function checkUpdate() {
  const ask = ++UPD_ASK;
  $("upCheck").disabled = true; $("upMsg").textContent = "Asking…";
  const r = await grownup({ do: "update-check" });
  if (ask !== UPD_ASK) return;
  const u = r.ok && r.data && r.data.update;
  if (!u) { $("upCheck").disabled = false; $("upMsg").textContent = r.data?.error || "Couldn't ask. Try again."; return; }
  drawUpdate(u, u.asking);
  if (u.asking) waitUpdate(ask); else $("upMsg").textContent = "";                // a demo answers at once
}
/* The Pi looks within a minute (a look that is under way counts as asking until it has written its note). A newer build installs by
   itself and restarts Command Center for a moment, so an answer that fails is not the end: keep asking. */
async function waitUpdate(ask) {
  $("upMsg").textContent = "Looking for an update… this can take a few minutes. A newer one installs by itself: then go back to the home screen to see it.";
  for (let i = 0; i < 60; i++) {
    await new Promise(res => setTimeout(res, 3000));
    if (ask !== UPD_ASK || $("upd").hidden) return;
    const r = await grownup({ do: "update" });
    if (ask !== UPD_ASK || $("upd").hidden) return;
    const u = r.ok && r.data && r.data.update;
    if (u && !u.asking) { drawUpdate(u, false); $("upMsg").textContent = ""; return; }
  }
  $("upCheck").disabled = false; $("upMsg").textContent = "No answer yet. It may still be working: tap the button to ask again in a minute.";
}
function closeUpdate() { UPD_ASK++; $("upd").hidden = true; $("upMsg").textContent = ""; }
$("upClose").addEventListener("click", closeUpdate);
$("upCheck").addEventListener("click", checkUpdate);
$("guUpdate").addEventListener("click", openUpdate);

/* ---- turn the screen around: for a panel that ended up mounted the other way up ---- */
function setFlip(on) { FLIP = !!on; try { localStorage.setItem("flip", FLIP ? "1" : "0"); } catch (e) {} fit(); }
async function turnScreen() {
  const r = await post("/api/screen", { flip: !FLIP });
  if (r.ok) setFlip(r.data.flip_screen);
}
$("turnBtn").addEventListener("click", turnScreen);
$("guTurn").addEventListener("click", turnScreen);

/* ---- start ---- */
/* An update restarts the server with new screen files. Load them, but only from the home screen and never during an
   alarm, so nothing a kid or grown-up is doing is cut off. */
let RELEASE = null;
async function checkRelease() {
  try {
    const r = (await api("/api/status")).release;
    if (RELEASE && r && r !== RELEASE && !AWAKE && !$("home").hidden) location.reload();
    RELEASE = RELEASE || r;
  } catch (e) {}                                     // restarting: look again in a minute
}
function onAlarmSaved() {}
function refreshAll() { loadSky(); loadTonight(); loadGear(); alarmLoop(); loadProgress(); }
(async () => {
  let configured = true;
  try {
    const s = await api("/api/status");
    if (s.demo) FROZEN = new Date(s.now).getTime(); else NOW_OFFSET = new Date(s.now) - Date.now();
    RELEASE = s.release;
    tz.zone = s.timezone; configured = s.configured;
    setFlip(s.flip_screen);
    if (Array.isArray(s.names) && s.names.length === 12) MISSIONS = s.names;
    ACTIVATION = s.activation || {}; applyReveal(s.reveal);
  } catch (e) {}
  drawTiles(1); tick(); setInterval(tick, 10000);
  if (getComputedStyle(document.documentElement).getPropertyValue("--bg").trim()) { $("boot")?.remove(); alive(); setInterval(alive, 30000); }   // drawn, and styled
  refreshAll(); setInterval(loadSky, 15 * 60000); setInterval(loadTonight, 60000);
  setInterval(() => { if (!$("window").hidden) lookAgain(); }, 60000); setInterval(loadGear, 30 * 60000); 
  setInterval(loadProgress, 60000); setInterval(checkRelease, 60000);
  if (!configured) return openSetup();                 // first start: a grown-up sets it up before anything else
  if (!REVEAL.awake) return openCode(true);
  const want = location.hash.slice(1);
  if (OPEN[want]) { await loadProgress(); OPEN[want](); }        // levels and the logbook need progress first
  else if (["home", "sky", "bedside"].includes(want)) show(want);
})();
