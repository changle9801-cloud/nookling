// 画笔 (lively.md, 129): her strokes laid down on a sheet the way plugins/drawing/hand.py lays them down, one at a
// time, so she is seen painting. The finished picture is the home's (hand.py); this is to watch it come about: live
// while she paints, and again any time after (回放).

import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";

export const SIZE = 512;
const SCALE = 2;
const PX = SIZE * SCALE;
const TOOLS = { pencil: { taper: true }, pen: { taper: true }, brush: { taper: true }, watercolor: { soft: true }, spray: {}, eraser: {}, bucket: {} };

function mulberry32(a) {
  return () => {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

function pairs(p) {
  const out = [];
  for (let i = 0; i + 1 < p.length; i += 2) out.push([p[i], p[i + 1]]);
  return out;
}

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

function straight(p, closed) {
  const ends = closed && p.length > 2 ? [...p, p[0]] : p;
  const out = [];
  for (let i = 0; i + 1 < ends.length; i++) {
    const [a, b] = [ends[i], ends[i + 1]];
    const steps = Math.max(1, Math.ceil(dist(a, b) / 3));
    for (let s = 0; s < steps; s++) out.push([a[0] + (b[0] - a[0]) * s / steps, a[1] + (b[1] - a[1]) * s / steps]);
  }
  out.push(ends[ends.length - 1]);
  return out;
}

function smooth(p, closed, isStraight) {
  const n = p.length;
  if (isStraight || (n === 2 && !closed)) return straight(p, closed);
  if (n < 3 && !closed) return p.slice();
  const out = [];
  const last = closed ? n : n - 1;
  const at = (i) => p[((i % n) + n) % n];
  for (let i = 0; i < last; i++) {
    const p0 = closed ? at(i - 1) : p[Math.max(0, i - 1)];
    const p1 = p[i], p2 = at(i + 1);
    const p3 = closed ? at(i + 2) : p[Math.min(n - 1, i + 2)];
    const steps = Math.max(1, Math.ceil(dist(p1, p2) / 3));
    for (let s = 0; s < steps; s++) {
      const t = s / steps, t2 = t * t, t3 = t2 * t;
      out.push([0, 1].map((k) => 0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
        + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)));
    }
  }
  out.push(closed ? p[0] : p[n - 1]);
  return out;
}

function width(i, n, w, taper) {
  if (!taper || n < 4) return w;
  const t = i / (n - 1);
  return w * Math.max(0.3, Math.min(1, t / 0.2, (1 - t) / 0.2));
}

function rgb(c) { return [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)); }

function bucket(ctx, x, y, color) {
  const img = ctx.getImageData(0, 0, PX, PX);
  const d = img.data;
  const start = (y * PX + x) * 4;
  const from = [d[start], d[start + 1], d[start + 2]];
  const to = rgb(color);
  const near = (i) => Math.abs(d[i] - from[0]) + Math.abs(d[i + 1] - from[1]) + Math.abs(d[i + 2] - from[2]) <= 48;
  if (Math.abs(to[0] - from[0]) + Math.abs(to[1] - from[1]) + Math.abs(to[2] - from[2]) === 0) return;
  const seen = new Uint8Array(PX * PX);
  const stack = [y * PX + x];
  while (stack.length) {
    const k = stack.pop();
    if (seen[k]) continue;
    seen[k] = 1;
    const i = k * 4;
    if (!near(i)) continue;
    d[i] = to[0]; d[i + 1] = to[1]; d[i + 2] = to[2];
    const cx = k % PX;
    if (cx > 0) stack.push(k - 1);
    if (cx < PX - 1) stack.push(k + 1);
    if (k >= PX) stack.push(k - PX);
    if (k < PX * (PX - 1)) stack.push(k + PX);
  }
  ctx.putImageData(img, 0, 0);
}

// One stroke onto the sheet's 2d context (PX square).
function lay(ctx, s, seed, paper, off) {
  const p = pairs(s.p);
  if (!p.length) return;
  if (s.t === "bucket") {
    bucket(ctx, Math.min(PX - 1, Math.floor(p[0][0] * SCALE)), Math.min(PX - 1, Math.floor(p[0][1] * SCALE)), s.c);
    return;
  }
  const tool = TOOLS[s.t] || {};
  const w = s.w;
  const path = smooth(p, !!s.fill, !!s.straight);
  const o = off.getContext("2d");
  o.clearRect(0, 0, PX, PX);
  o.fillStyle = o.strokeStyle = s.t === "eraser" ? paper : s.c;
  o.lineCap = "round";
  if (s.fill) {
    o.beginPath();
    path.forEach(([x, y], i) => (i ? o.lineTo(x * SCALE, y * SCALE) : o.moveTo(x * SCALE, y * SCALE)));
    o.closePath();
    o.fill();
  }
  if (s.t === "spray") {
    const rnd = mulberry32(seed);
    for (let i = 0; i < path.length; i += 2) {
      for (let j = 0; j < 5; j++) {
        const angle = rnd() * 2 * Math.PI, r = Math.sqrt(rnd()) * w;
        o.beginPath();
        o.arc((path[i][0] + Math.cos(angle) * r) * SCALE, (path[i][1] + Math.sin(angle) * r) * SCALE, SCALE * 0.7, 0, 2 * Math.PI);
        o.fill();
      }
    }
  } else if (!s.fill || s.t !== "watercolor") {
    const n = path.length;
    const taper = !!tool.taper && !s.fill;
    path.forEach(([x, y], i) => {
      const r = (s.fill ? 2 : width(i, n, w, taper)) * SCALE / 2;
      o.beginPath();
      o.arc(x * SCALE, y * SCALE, r, 0, 2 * Math.PI);
      o.fill();
      if (i) {
        o.lineWidth = Math.max(1, r * 2);
        o.beginPath();
        o.moveTo(path[i - 1][0] * SCALE, path[i - 1][1] * SCALE);
        o.lineTo(x * SCALE, y * SCALE);
        o.stroke();
      }
    });
  }
  ctx.save();
  ctx.globalAlpha = s.o;
  if (tool.soft) ctx.filter = `blur(${Math.max(1, w * SCALE * 0.12)}px)`;
  ctx.drawImage(off, 0, 0);
  ctx.restore();
}

// A sheet that strokes are laid onto, one after another so they are seen going down. add(strokes): more to lay;
// now(passes): everything at once; replay(passes): from the first stroke again.
export function sheet({ paper = "#fbf8f1", tick = null } = {}) {
  const canvas = h("canvas", { class: "paint-sheet", width: PX, height: PX });
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const off = document.createElement("canvas");
  off.width = off.height = PX;
  let k = 0;
  let queue = [];
  let timer = null;

  function clear() {
    ctx.fillStyle = paper;
    ctx.fillRect(0, 0, PX, PX);
    k = 0;
  }

  function step() {
    const s = queue.shift();
    if (!s) { clearInterval(timer); timer = null; return; }
    lay(ctx, s, ++k, paper, off);
  }

  function add(strokes) {
    queue.push(...strokes);
    if (timer) clearInterval(timer);
    const every = tick ?? Math.max(25, Math.min(160, 9000 / Math.max(1, queue.length)));
    timer = setInterval(step, every);
  }

  function now(passes) {
    stop();
    clear();
    for (const p of passes) for (const s of p.strokes) lay(ctx, s, ++k, paper, off);
  }

  function replay(passes) {
    stop();
    clear();
    add(passes.flatMap((p) => p.strokes));
  }

  function stop() { queue = []; if (timer) clearInterval(timer); timer = null; }

  clear();
  return { canvas, add, now, replay, stop };
}

// The painting shown again, stroke by stroke, over the page.
export async function replayDialog(file) {
  let data;
  try { data = await api("GET", `/api/drawings/strokes/${encodeURIComponent(file)}`); } catch (err) { alert(err.message); return; }
  const s = sheet({ paper: data.paper });
  const notes = h("ol", { class: "paint-notes small muted" }, ...data.passes.map((p) => h("li", {}, p.note)));
  const shade = h("div", { class: "paint-shade", onclick: (e) => { if (e.target === shade) close(); } },
    h("div", { class: "paint-dialog" },
      h("header", {}, h("strong", {}, t("paint.a_painted_b", { a: data.name, b: data.title || "" }))),
      s.canvas, notes,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: () => s.replay(data.passes) }, t("paint.again")),
        h("button", { type: "button", onclick: () => s.now(data.passes) }, t("paint.whole")),
        h("button", { type: "button", class: "primary", onclick: () => close() }, t("paint.close")))));
  function close() { s.stop(); shade.remove(); document.removeEventListener("keydown", esc); }
  function esc(e) { if (e.key === "Escape") close(); }
  document.addEventListener("keydown", esc);
  document.body.append(shade);
  s.replay(data.passes);
}

export const painted = (file) => /^dr-h[0-9a-f]{10}\.png$/.test(file || "");

// On the home page: whoever is painting, her sheet in a corner, each pass laid down as it comes; the finished one
// stays a while, then folds away.
export function easel() {
  const box = h("aside", { class: "easel", hidden: true });
  const head = h("div", { class: "easel-head small" });
  const sheets = new Map(); // member -> {sheet, drawing}
  let shown = null;
  let fold = null;
  box.append(head);

  function show(e) {
    let got = sheets.get(e.member);
    if (!got || got.drawing !== e.drawing) {
      got?.sheet.stop();
      got = { sheet: sheet(), drawing: e.drawing };
      sheets.set(e.member, got);
    }
    if (shown !== e.member) {
      box.querySelector(".paint-sheet")?.remove();
      box.append(got.sheet.canvas);
      shown = e.member;
    }
    clearTimeout(fold);
    box.hidden = false;
    const name = e.name || "";
    if (e.done) {
      head.replaceChildren(h("span", {}, t("paint.a_finished_b", { a: name, b: e.title })),
        h("button", { type: "button", class: "link small", onclick: () => replayDialog(e.file) }, t("paint.watch")),
        h("button", { type: "button", class: "easel-close", "aria-label": t("paint.close"), onclick: () => { box.hidden = true; } }, "×"));
      sheets.delete(e.member);
      fold = setTimeout(() => { if (shown === e.member) box.hidden = true; }, 90000);
      return;
    }
    head.replaceChildren(h("span", {}, t("paint.a_painting_b", { a: name, b: e.title, n: e.pass, of: e.of })),
      h("button", { type: "button", class: "easel-close", "aria-label": t("paint.close"), onclick: () => { box.hidden = true; } }, "×"));
    got.sheet.add(e.strokes || []);
  }

  return { box, show };
}
