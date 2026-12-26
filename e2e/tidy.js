// Layout check for whatever the Command Center is showing: the screen, or the pop-up or form on top of it.
// The test fails if any of these happens:
// - A button sticks out of the stage or out of the panel it belongs to.
// - Two buttons overlap.
// - Text spills out of its button.
// - A panel's content overflows it (unless the panel scrolls).
// - A row of choices wraps on its own so one button sits alone on the last line.
// - Words are covered by a picture, a panel or anything else drawn over them.
// - Words are cut short with "...".
// - A heading bar's item wraps onto a second line.
// - A button answers a touch less than 64 stage px across (its own box plus the invisible touch area style.css gives
//   small controls), or its touch area takes taps from the visible part of another button.
// Axe checks the accessibility rules; this checks what an eye would catch.
const { expect } = require("@playwright/test");

async function problems(page) {
  return page.evaluate(() => {
    const out = [];
    const shown = el => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && !el.closest("[hidden]") && getComputedStyle(el).visibility !== "hidden";
    };
    const label = el => (el.id ? "#" + el.id : el.tagName.toLowerCase() + (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/).join(".") : ""))
      + ` "${(el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 24)}"`;
    const within = (a, b) => a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
    const scrolls = el => /(auto|scroll)/.test(getComputedStyle(el).overflowY + getComputedStyle(el).overflowX);

    const $ = id => document.getElementById(id);
    const layer = [$("form"), $("typer"), $("wifi"), $("upd"), $("phone"), $("pop")].find(x => x && !x.hidden) || document.querySelector(".screen:not([hidden])");
    const stage = $("stage").getBoundingClientRect();
    // a button scrolled out of sight inside a scrolling list is not sticking out: a finger scrolls to it
    const scrolledAway = b => { for (let a = b.parentElement; a && a !== layer; a = a.parentElement) if (scrolls(a) && !within(b.getBoundingClientRect(), a.getBoundingClientRect())) return true; return false; };
    const buttons = [...layer.querySelectorAll("button, input, select, textarea, a[href], [role=button]")].filter(shown).filter(b => !scrolledAway(b));

    for (const b of buttons) {
      const r = b.getBoundingClientRect();
      if (!within(r, stage)) out.push(`${label(b)} sticks out of the screen`);
      const panel = b.parentElement.closest(".panel");
      if (panel && layer.contains(panel) && !scrolls(panel) && !within(r, panel.getBoundingClientRect())) out.push(`${label(b)} sticks out of its panel`);
      const text = document.createRange();                 // the words and icons themselves, not glow rings drawn around
      text.selectNodeContents(b);
      if (!(b instanceof SVGElement) && b.textContent.trim() && !within(text.getBoundingClientRect(), r)) out.push(`${label(b)}: text spills out`);
    }
    for (let i = 0; i < buttons.length; i++) for (let j = i + 1; j < buttons.length; j++) {
      const [a, b] = [buttons[i], buttons[j]];
      if (a.contains(b) || b.contains(a)) continue;
      const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
      const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (w > 1 && h > 1) out.push(`${label(a)} overlaps ${label(b)}`);
    }
    // A kid's fingertip is about 10 mm: --sw-kiosk-target (64 stage px, about 8 mm on the 7" panel) is the least a
    // button answers, whatever size it's drawn, and no touch area may reach over another button's visible edge.
    const TARGET = 64, box = stage, at = (x, y) => document.elementFromPoint(x, y);
    for (const b of buttons) {
      if (b.disabled) continue;
      const r = b.getBoundingClientRect(), s = Math.sqrt((r.width * r.height) / (b.offsetWidth * b.offsetHeight)) || 1;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const mine = e => !!e && (e === b || b.contains(e));
      if (!mine(at(cx, cy))) continue;                     // not on top here on purpose (under a form, or scrolled)
      let edge = box;                                      // a finger at the very edge of a scrolling list scrolls it
      for (let a = b.parentElement; a && a !== layer; a = a.parentElement) if (scrolls(a)) { edge = a.getBoundingClientRect(); break; }
      const inside = (x, y, a) => x > a.left && x < a.right - 1 && y > a.top && y < a.bottom - 1;
      let short = undefined;                               // walk out from the middle each way while the button still answers
      const reach = (dx, dy) => { let d = 0; for (; d < TARGET; d++) { const x = cx + dx * d * s, y = cy + dy * d * s; if (!inside(x, y, box)) return d; if (!inside(x, y, edge)) return TARGET; const e = at(x, y); if (!mine(e)) { short ??= e; break; } } return d; };
      const across = Math.min(reach(-1, 0) + reach(1, 0), reach(0, -1) + reach(0, 1));
      if (across < TARGET - 2) out.push(`${label(b)} (${Math.round(r.width / s)}x${Math.round(r.height / s)}) answers a touch only ${across}px across, not ${TARGET}: ${short ? label(short) : "nothing"} answers next to it`);   // 2px slack: neighbours meet on a sub-pixel line
      const other = [[cx, r.top + 2], [cx, r.bottom - 2], [r.left + 2, cy], [r.right - 2, cy]].map(([x, y]) => at(x, y)?.closest("button"))
        .find(o => o && o !== b && !o.contains(b) && !b.contains(o));
      if (other) out.push(`${label(b)}: its edge answers ${label(other)}`);
    }
    for (const panel of [...layer.querySelectorAll(".panel")].filter(shown)) {
      if (scrolls(panel)) continue;
      if (panel.scrollWidth > panel.clientWidth + 1 || panel.scrollHeight > panel.clientHeight + 1) out.push(`${label(panel)}: content overflows the panel`);
    }
    // A wrapped row of choices with one left over looks like a mistake: lay them out to fit, or in even rows.
    const groups = new Set(buttons.filter(b => b.parentElement.children.length >= 3).map(b => b.parentElement));
    for (const g of groups) {
      const kids = [...g.children].filter(k => k.matches("button") && shown(k));
      const css = getComputedStyle(g);                     // a grid lines things up in columns on purpose: only free-wrapping rows
      if (kids.length < 3 || !css.display.includes("flex") || css.flexWrap !== "wrap") continue;
      const lines = [];                                    // a button starts a new line when it's below the last line
      for (const k of kids) {
        const r = k.getBoundingClientRect(), last = lines.at(-1);
        if (last && r.top < last.bottom - 1) { last.n++; last.bottom = Math.max(last.bottom, r.bottom); } else lines.push({ n: 1, bottom: r.bottom });
      }
      const counts = lines.map(l => l.n);                  // one per line is a column, which is fine; 3 + 1 is not
      if (counts.length > 1 && Math.max(...counts) > 1 && counts.at(-1) === 1) out.push(`${label(g)}: "${kids.at(-1).textContent.trim()}" sits alone on its own line`);
    }
    // Words with something drawn over them: ask the page what is on top at points along each line of text.
    // Everything is made hittable for the moment, so a picture that lets taps through still counts.
    const hittable = document.createElement("style"); hittable.textContent = "* { pointer-events: auto !important; }"; document.head.append(hittable);
    const clipped = (el, x, y) => {                    // scrolled or cut away by a parent on purpose: not on screen at all
      for (let a = el; a && a !== document.body; a = a.parentElement) {
        const css = getComputedStyle(a);
        if (css.overflow === "visible" && css.overflowY === "visible") continue;
        const r = a.getBoundingClientRect();
        if (x < r.left || x > r.right || y < r.top || y > r.bottom) return true;
      }
      return false;
    };
    const walk = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    for (let node; (node = walk.nextNode());) {
      const el = node.parentElement;
      if (!node.textContent.trim() || !shown(el) || el.closest(".wheel, svg")) continue;      // wheels fade and hide numbers by design
      const range = document.createRange(); range.selectNodeContents(node);
      for (const r of range.getClientRects()) {
        const y = r.top + r.height / 2;
        const bad = [r.left + 2, r.left + r.width / 4, r.left + r.width / 2, r.left + r.width * 3 / 4, r.right - 2].map(x => {
          if (clipped(el, x, y)) return null;
          const top = document.elementFromPoint(x, y);
          return !top || el.contains(top) || top.contains(el) || top.closest(".cheer, .news, .remind, .fx") ? null : top;
        }).find(Boolean);
        if (bad) { out.push(`${label(el)} is covered by ${label(bad.closest("svg") || bad)}`); break; }
      }
      const css = getComputedStyle(el);
      if (css.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1 && !el.closest(".cal-day li")) out.push(`${label(el)}: cut short`);
    }
    hittable.remove();
    for (const item of [...layer.querySelectorAll(".bar > *, .pop-bar > *")].filter(shown)) {
      const words = document.createRange(); words.selectNodeContents(item);
      const tops = [...words.getClientRects()].filter(r => r.width > 1).map(r => Math.round(r.top + r.height / 2));
      if (tops.length && Math.max(...tops) - Math.min(...tops) > 20) out.push(`${label(item)}: wraps onto a second line`);
    }
    return out;
  });
}

async function tidy(page, where = "") {
  expect(await problems(page), `layout${where ? " of " + where : ""}`).toEqual([]);
}

module.exports = { tidy, problems };
