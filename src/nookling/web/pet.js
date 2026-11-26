// One of them in a corner of the owner's screen (lively.md, 117): the house as the home page draws it, with only her
// shown, what she sits on, what is right by her, and the cat if it is near; nothing else, on nothing (the window is
// see-through). She moves as she moves in the home. Clicked, what the owner can do to her pops up beside her (wave,
// pat her head, the owner's own; which ones, and their pictures, set in 设置, lively.md, 120 and 121) on an arc over
// her head: she answers it at once, and the home tells her
// what was done (pokes.py); what she does about it is hers. Dragged, the window goes with the mouse; the wheel turns
// the view round her, and with Ctrl brings it nearer or further. The desktop shell (desktop/) gives the page
// ``window.pet``; opened in a browser, it works without one.
//
// The owner at the computer (lively.md, 127): the shell says how long it has been left alone, and the page tells the
// home. One of them who comes to find the owner takes the corner for a while: she waves, and what she says stays
// over her head with 回她 under it. The owner's answer goes to the family chat, to her; hers comes back over her head.
// Left a while with nothing said, the corner goes back to whoever the owner had chosen.

import * as THREE from "three";
import { HouseView } from "/static/house3d.js";
import { sheet as paintSheet } from "/static/paintview.js";

const FPS = 30; // a corner of the screen, all day: no need for more
const NEAR = 1.1; // metres: a piece this near her is drawn with her (the desk at her chair, the shelf she reads at)
const SMALL = 1.6; // metres across, at most, for a piece near her to be drawn: not the garden fence she stands by
const CAT_NEAR = 2.4; // ...and a cat this near
const WIDEST = 1.2; // metres from her middle that the picture takes in, at most
const AROUND = [0.4, -0.4, 0.9, -0.9, 1.4, -1.4, 2.2, -2.2]; // radians round from in front of her, tried in turn
const RAISED = 0.3, RAISED_LYING = 0.95; // radians above level: a little above her; well above one lying in bed
const FILLS = 0.55; // how much of the window's height (or width) what is framed takes
const ROOM = 0.24; // of her height, the camera looks this much above her middle: room over her head for the buttons
const SIDEWAYS = [Math.PI / 2, -Math.PI / 2, Math.PI / 2 + 0.5, -Math.PI / 2 - 0.5]; // lying down: from beside the bed
const TURN = 0.26; // radians the view goes round her for each turn of the wheel
const NEAREST = 0.55, FURTHEST = 1.8; // how near or far Ctrl and the wheel may bring it, of the distance chosen
const ACTS_FOR = 6000; // ms the buttons stay up when nothing is chosen
const VIEW = "nookling.pet.view"; // the owner's turn and distance, kept
const DRAG = 7; // px the mouse moves, held down, before it is the window being moved and not a click
const BUBBLE = 9000; // ms a thing she said stays, and as much again for a long one
const CALLING = 3 * 60 * 1000; // ms one who came to find the owner keeps the corner, and stays over her head
const TALKING = 3 * 60 * 1000; // ms after the last word either way that the corner goes back
const KEY = "nookling.pet.member";
const shell = window.pet || null;

const $ = (id) => document.getElementById(id);
const stage = $("stage"), bubble = $("bubble"), away = $("away"), menu = $("menu"), actsBox = $("acts");
const replyBox = $("reply"), replyText = $("reply-text");
const asked = new URLSearchParams(location.search);
let data = null, current = asked.get("member") || load() || "", bubbleUntil = 0, lastHit = null, listed = "";

function load(key = KEY) { try { return localStorage.getItem(key); } catch { return null; } }
function keep(id, key = KEY) { try { localStorage.setItem(key, id); } catch { /* a private window: not remembered */ } }
// What shows when she is clicked, as set in 设置: [{id, label, icon, emoji}].
const FIRST = { wave: ["打招呼", "👋"], pat: ["拍拍头", "✋"], poke: ["戳一戳", "👉"], heart: ["比个心", "💗"], tea: ["递杯热茶", "🍵"] };
const plain = (ids) => ids.filter((a) => FIRST[a]).map((a) => ({ id: a, label: FIRST[a][0], emoji: FIRST[a][1], icon: "" }));
let items = plain(["wave", "pat", "poke"]);

// ---- signed in? ----

const session = await fetch("/api/session").then((r) => r.json()).catch(() => null);
if (!session?.signed_in) {
  away.hidden = false;
  away.textContent = "还没登录小窝，点这里登录";
  away.onclick = () => (shell ? shell.login() : (location.href = "/"));
  hit(true);
  setInterval(async () => {
    const s = await fetch("/api/session").then((r) => r.json()).catch(() => null);
    if (s?.signed_in) { shell?.loggedIn(); location.reload(); }
  }, 3000);
  await new Promise(() => {}); // nothing more until then
}

// ---- the house, with only her shown ----

const view = new HouseView(stage, { quality: "high" });
if (!view.renderer) throw new Error("画不出来：这台电脑的浏览器不支持 WebGL");
view.setSky({ follow: false }); // daylight on her whatever the hour, and nothing behind her
view.doing = () => {}; // what she is doing goes under her name, not over everyone's heads
Object.assign(view.controls, { enabled: false, minPolarAngle: 0, maxPolarAngle: Math.PI, minDistance: 0.05, maxDistance: 1000 });
view.camera.near = 0.05;
view.camera.updateProjectionMatrix();

const drawFrame = view.frame;
let drawn = 0;
view.frame = function frame() {
  if (!this.running) return;
  const now = performance.now();
  if (now - drawn < 1000 / FPS - 2) { requestAnimationFrame(() => this.frame()); return; }
  drawn = now;
  drawFrame.call(this);
};

// A soft shadow under her: the floor is not drawn, and without one she floats.
const shadow = (() => {
  const c = Object.assign(document.createElement("canvas"), { width: 64, height: 64 });
  const g = c.getContext("2d"), r = g.createRadialGradient(32, 32, 2, 32, 32, 32);
  r.addColorStop(0, "rgba(0,0,0,0.35)");
  r.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 64, 64);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false }));
  m.rotation.x = -Math.PI / 2;
  m.renderOrder = -1;
  view.scene.add(m);
  return m;
})();

const her = () => view.figures.get(current);
const where = () => data?.where?.[current];
const person = () => (data?.people || []).find((p) => p.id === current);

// What is drawn: her, her seat, what is right by her, the cat near her, what she is carrying. ``framed``: those the
// picture is made to take in (the pieces by her may be cut by its edge).
function shown() {
  const f = her(), w = where(), out = [], framed = [];
  if (!f || !f.root.parent) return { out, framed };
  out.push(f.root);
  framed.push(f.root);
  const at = f.root.position;
  const walls = new Set((data?.pieces || []).filter((p) => p.wall).map((p) => p.id));
  for (const [pid, h] of view.holders) {
    if (h.parent !== f.root.parent || walls.has(pid)) continue;
    if (pid === w?.piece) { out.push(h); framed.push(h); continue; }
    if (Math.hypot(h.position.x - at.x, h.position.z - at.z) < NEAR && (h.userData.span || 1) <= SMALL) out.push(h);
  }
  for (const cat of view.cats.values()) {
    if (cat.root.parent === f.root.parent && cat.root.position.distanceTo(at) < CAT_NEAR) { out.push(cat.root); framed.push(cat.root); }
  }
  for (const c of view.carried.values()) if (c.member === current && c.holder) { out.push(c.holder); framed.push(c.holder); }
  return { out, framed };
}

function onlyThese(objects) {
  const keepers = new Set(objects), up = new Set([shadow]);
  for (const o of objects) for (let p = o.parent; p; p = p.parent) up.add(p);
  const walk = (o) => {
    for (const c of o.children) {
      if (keepers.has(c) || c === shadow) c.visible = true;
      else if (up.has(c)) { c.visible = true; walk(c); } else if (!c.isLight && c !== view.sun.target) c.visible = false;
    }
  };
  walk(view.scene);
}

// ---- where the camera is: in front of her, a little to the side, near enough that she fills the window ----

// round, far: the owner's own turn round her and distance, by the wheel; kept.
const aim = { at: new THREE.Vector3(), from: new THREE.Vector3(), turn: AROUND[0], set: false, checked: 0, box: new THREE.Box3(),
  round: 0, far: 1 };
try {
  const kept = JSON.parse(load(VIEW) || "{}");
  aim.round = Number(kept.round) || 0;
  aim.far = Math.min(FURTHEST, Math.max(NEAREST, Number(kept.far) || 1));
} catch { /* as it comes */ }

function keepView() {
  keep(JSON.stringify({ round: aim.round, far: aim.far }), VIEW);
  aim.checked = 0; // looked at again at once
}

function resetView() {
  aim.round = 0;
  aim.far = 1;
  keepView();
}

function framed(objects) {
  const f = her(), box = new THREE.Box3(), hers = new THREE.Box3().setFromObject(f.root);
  for (const o of objects) box.union(new THREE.Box3().setFromObject(o));
  const middle = hers.getCenter(new THREE.Vector3());
  box.min.max(middle.clone().subScalar(WIDEST));
  box.max.min(middle.clone().addScalar(WIDEST));
  box.min.y = Math.min(box.min.y, hers.min.y);
  box.max.y = Math.max(box.max.y, hers.max.y);
  return box;
}

function wanted(objects, turn) {
  const f = her(), box = aim.box, lying = where()?.pose === "lie";
  const size = box.getSize(new THREE.Vector3()), at = box.getCenter(new THREE.Vector3());
  at.y += size.y * ROOM; // she sits a little low in the window: the buttons go over her head
  const front = new THREE.Vector3(Math.sin(f.root.rotation.y), 0, Math.cos(f.root.rotation.y)).applyAxisAngle(new THREE.Vector3(0, 1, 0), turn + aim.round);
  const tan = Math.tan((view.camera.fov * Math.PI) / 360), raised = lying ? RAISED_LYING : RAISED;
  const across = Math.max(size.x, size.z);
  const far = (Math.max(size.y / FILLS, across / FILLS / view.camera.aspect, 0.9) / (2 * tan) + across / 2) * aim.far;
  return { at, from: at.clone().add(front.multiplyScalar(far * Math.cos(raised))).add(new THREE.Vector3(0, far * Math.sin(raised), 0)) };
}

// Nothing of what is drawn between the camera and her chest: her desk was all a picture from in front showed.
function clear(objects, from) {
  const f = her(), chest = new THREE.Box3().setFromObject(f.root).getCenter(new THREE.Vector3());
  const others = objects.filter((o) => o !== f.root); // her own piece too: at the computer desk, it is the screen
  if (!others.length) return true;
  const to = chest.clone().sub(from), far = to.length();
  view.ray.set(from, to.normalize());
  const hit = view.ray.intersectObjects(others, true)[0];
  return !hit || hit.distance > far - 0.2;
}

function point(dt) {
  const f = her();
  if (!f) return;
  const { out: objects, framed: taken } = shown(), now = performance.now();
  onlyThese(objects);
  if (now - aim.checked > 300 || !aim.set) {
    aim.checked = now;
    aim.box = framed(taken);
    if (!f.path.length) { // walking, she keeps the angle she had: the camera does not swing round with each turn
      // Turned by the owner, the view stays where they put it; else round until nothing is in the way.
      // Lying down, from beside the bed: from her feet she looked as if she stood at its end.
      const ways = where()?.pose === "lie" ? SIDEWAYS : AROUND;
      aim.turn = aim.round ? (ways === SIDEWAYS ? SIDEWAYS[0] : 0)
        : ways.find((turn) => clear(objects, wanted(objects, turn).from)) ?? ways[0];
    }
    aim.goal = wanted(objects, aim.turn);
  }
  const k = aim.set ? 1 - Math.exp(-dt * 3) : 1;
  aim.at.lerp(aim.goal.at, k);
  aim.from.lerp(aim.goal.from, k);
  aim.set = true;
  view.camera.position.copy(aim.from);
  view.camera.lookAt(aim.at);
  view.controls.target.copy(aim.at);
  const lying = where()?.pose === "lie";
  shadow.visible = !lying;
  const floor = f.root.parent.getWorldPosition(new THREE.Vector3()).y;
  const b = aim.box, size = b.getSize(new THREE.Vector3());
  shadow.position.set((b.min.x + b.max.x) / 2, floor + 0.01, (b.min.z + b.max.z) / 2);
  shadow.scale.set(Math.max(0.8, size.x * 1.1), Math.max(0.8, size.z * 1.1), 1);
  // Patted or poked: down a little and back up.
  const squash = f.squashed ? (now - f.squashed) / 450 : 1;
  const s = squash < 1 ? Math.sin(squash * Math.PI) : 0;
  f.root.scale.set(1 + 0.06 * s, 1 - 0.1 * s, 1 + 0.06 * s);
  if (squash >= 1) f.squashed = 0;
}

let lastRender = performance.now();
const render = view.renderer.render.bind(view.renderer);
view.renderer.render = (scene, camera) => {
  const now = performance.now(), dt = Math.min(0.1, (now - lastRender) / 1000);
  lastRender = now;
  if (scene === view.scene) point(dt);
  render(scene, camera);
  if (scene === view.scene) labels();
};

// ---- words: what she says over her head, her name and what she is doing at the bottom ----

function project(v) {
  const p = v.clone().project(view.camera);
  return [((p.x + 1) / 2) * stage.clientWidth, ((1 - p.y) / 2) * stage.clientHeight];
}

function labels() {
  const f = her();
  if (!bubble.hidden) {
    if (performance.now() > bubbleUntil) bubble.hidden = true;
    else if (f) {
      const [x, y] = project(f.head().add(new THREE.Vector3(0, 0.12, 0)));
      const half = bubble.offsetWidth / 2, wide = stage.clientWidth;
      bubble.style.left = `${Math.min(wide - half - 4, Math.max(half + 4, x))}px`;
      bubble.style.top = `${Math.max(bubble.offsetHeight + 4, y)}px`;
    } else {
      bubble.style.left = `${stage.clientWidth / 2}px`;
      bubble.style.top = "40%";
    }
  }
}

// ``said``: her own words (a line of hers can be answered: 回她 under it). ``image``: a picture she drew, over them.
function say(text, said = false, ms = BUBBLE, image = "") {
  const long = calling ? 160 : 90;
  const short = text.length > long ? `${text.slice(0, long - 2)}…` : text;
  const words = Object.assign(document.createElement("span"), { textContent: short });
  bubble.replaceChildren(words);
  if (image) bubble.prepend(Object.assign(document.createElement("img"), { className: "pet-paint", src: `/api/images/${image}`, alt: "" }));
  if (said && replyBox.hidden) {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "answer", textContent: "回她" });
    b.onclick = (e) => { e.stopPropagation(); openReply(); };
    bubble.append(b);
  }
  bubble.classList.toggle("said", said);
  bubble.hidden = false;
  bubbleUntil = performance.now() + ms + (said ? short.length * 120 : 0);
}

// ---- the one in the corner painting with the 画笔 (lively.md, 129): her sheet over her head as she goes ----

let painting = null; // {drawing, sheet}
function paints(e) {
  if (e.member !== current) return;
  if (e.done) {
    painting?.sheet.stop();
    painting = null;
    say(`画好了「${e.title}」`, false, TALKING, e.file);
    return;
  }
  if (!painting || painting.drawing !== e.drawing) {
    painting?.sheet.stop();
    painting = { drawing: e.drawing, sheet: paintSheet() };
    painting.sheet.canvas.classList.add("pet-paint");
  }
  const words = Object.assign(document.createElement("span"), { textContent: `在画「${e.title}」· ${e.pass}/${e.of}` });
  bubble.replaceChildren(painting.sheet.canvas, words);
  bubble.classList.remove("said");
  bubble.hidden = false;
  bubbleUntil = performance.now() + TALKING;
  painting.sheet.add(e.strokes || []);
}

// ---- one of them came to find the owner, and the owner answering (lively.md, 127) ----

let calling = null, back = "", talkUntil = 0;
function come(e) {
  if (!(data?.people || []).some((p) => p.id === e.calling)) return;
  if (!calling) back = current;
  calling = e.calling;
  if (current !== e.calling) choose(e.calling, false);
  const f = her(), w = where();
  if (f && w?.pose === "stand" && !f.path.length && !f.playUse("beckon", 0.2)) f.talk();
  else f?.talk();
  say(e.text, true, CALLING);
  talkUntil = performance.now() + CALLING;
  shell?.front?.();
}

function openReply() {
  const p = person();
  if (!p) return;
  replyText.placeholder = `回${p.name}…`;
  replyBox.hidden = false;
  bubble.querySelector(".answer")?.remove();
  hit(true);
  replyText.focus();
  talkUntil = performance.now() + TALKING;
}

function closeReply() {
  replyBox.hidden = true;
  replyText.value = "";
  replyText.blur();
}

async function sendReply() {
  const text = replyText.value.trim(), p = person();
  if (!text || !p) return;
  replyText.value = "";
  talkUntil = performance.now() + TALKING;
  const r = await fetch("/api/pet/reply", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ member: p.id, text }) }).catch(() => null);
  if (!r?.ok) { replyText.value = text; say("没发出去：小窝没连上"); return; }
  say(`（你：${text}）`, false, 4000);
}

replyText.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendReply(); }
  else if (e.key === "Escape") closeReply();
});
$("reply-send").onclick = (e) => { e.stopPropagation(); sendReply(); };

// Nothing more said either way for a while: the reply box goes, and the corner goes back to whoever it was.
setInterval(() => {
  if (performance.now() < talkUntil || (document.activeElement === replyText && replyText.value)) return;
  if (!replyBox.hidden) closeReply();
  if (calling) {
    calling = null;
    if (back && back !== current) choose(back, false);
    back = "";
  }
}, 5000);

function tag() {
  const p = person(), w = where();
  document.documentElement.style.setProperty("--who", p?.color || "#c98b5b");
  $("name").textContent = p?.name || "";
  const out = !p || !p.at_home || !w || w.pose === "out" || !w.at;
  const asleep = w?.why === "sleep" || w?.pose === "lie";
  $("doing").textContent = out ? "" : asleep ? "睡着了 💤" : w?.doing || "";
  away.hidden = !out;
  if (out) {
    away.textContent = p ? `${p.name}出门了` : "选一个人";
    away.onclick = null;
  }
}

function tellShell() {
  const list = (data?.people || []).map((p) => ({ id: p.id, name: p.name }));
  const now = JSON.stringify([list, current]);
  if (now === listed) return;
  listed = now;
  shell?.members(list, current);
}

// ``kept``: the owner chose her (remembered); not when one who came to find the owner takes the corner for a while.
function choose(id, kept = true) {
  if (!(data?.people || []).some((p) => p.id === id)) return;
  if (kept) { calling = null; back = ""; }
  if (id !== current) closeReply();
  current = id;
  if (kept) keep(id);
  aim.set = false;
  bubble.hidden = true;
  tag();
  tellShell();
  view.wake();
}

// ---- doing something to her, moving the window, the menu ----

// What a button shows: the owner's picture for it, or the home's own sign.
function face(item) {
  if (item?.icon) {
    const img = document.createElement("img");
    img.src = `/api/pet/icons/${encodeURIComponent(item.icon)}`;
    img.alt = "";
    return img;
  }
  return document.createTextNode(item?.emoji || "💬");
}

// Something small that floats up from a point of her and fades: a hand, a heart, a cup, the owner's picture.
function pop(what, at, delay = 0) {
  setTimeout(() => {
    const [x, y] = at();
    const el = Object.assign(document.createElement("div"), { className: "heart" });
    el.append(typeof what === "string" ? document.createTextNode(what) : face(what));
    Object.assign(el.style, { left: `${x}px`, top: `${y}px` });
    document.body.append(el);
    setTimeout(() => el.remove(), 1300);
  }, delay);
}

// What her body does at once, as each is done to her: nothing is asked of a model.
function answer(item) {
  const f = her(), w = where(), what = item.id;
  const head = () => (f ? project(f.head()) : [stage.clientWidth / 2, stage.clientHeight * 0.4]);
  const chest = () => (f ? project(f.head().add(new THREE.Vector3(0, -0.55, 0))) : head());
  const still = f && w?.pose === "stand" && !f.path.length && w?.why !== "sleep";
  const sign = item.icon ? item : item.emoji;
  if (what === "wave") {
    if (still && !f.playUse("beckon", 0.2)) f.talk();
    pop(sign, head);
  } else if (what === "pat") {
    if (f) f.squashed = performance.now();
    pop(sign, () => { const [x, y] = head(); return [x, y - 14]; });
  } else if (what === "poke") {
    if (f) f.squashed = performance.now();
    if (still) f.talk();
    pop(item.icon ? item : "!", head);
  } else if (what === "heart") {
    [-16, 14, 0].forEach((dx, i) => pop(item.icon ? item : "♥", () => { const [x, y] = head(); return [x + dx, y]; }, i * 180));
  } else if (what === "tea") {
    pop(sign, chest);
  } else { // one of the owner's own: their picture goes up to her
    pop(sign, head);
  }
}

async function act(item) {
  hideActs();
  const p = person(), w = where();
  if (!p) return;
  answer(item);
  const r = await fetch("/api/pet/poke", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ member: p.id, act: item.id }) }).catch(() => null);
  if (!r?.ok) { say("没做成：小窝没连上"); return; }
  if (bubble.hidden || !bubble.classList.contains("said")) {
    const asleep = w?.why === "sleep" || w?.pose === "lie", out = !away.hidden;
    say(asleep ? "（睡着了，醒来会知道）" : out ? "（不在家，回来会知道）" : "（她知道了）", false, 2200);
  }
}

// Where the top of her is on the screen, and the middle of her across.
function topOf() {
  const f = her();
  if (!f) return [stage.clientWidth / 2, stage.clientHeight * 0.45];
  const b = new THREE.Box3().setFromObject(f.root);
  let top = Infinity, x0 = Infinity, x1 = -Infinity;
  for (const cx of [b.min.x, b.max.x]) for (const cy of [b.min.y, b.max.y]) for (const cz of [b.min.z, b.max.z]) {
    const [px, py] = project(new THREE.Vector3(cx, cy, cz));
    top = Math.min(top, py); x0 = Math.min(x0, px); x1 = Math.max(x1, px);
  }
  const [hx] = project(f.head());
  return [Math.min(x1, Math.max(x0, hx)), top];
}

// Clicked: what can be done to her, on an arc over her head, clear of her. Just one: it is done at once; none:
// nothing.
let actsUntil = null;
function showActs() {
  if (!person() || !items.length) return;
  if (items.length === 1) { act(items[0]); return; }
  const buttons = items.map((item) => {
    const b = Object.assign(document.createElement("button"), { type: "button", title: item.label, onclick: (e) => { e.stopPropagation(); act(item); } });
    b.setAttribute("aria-label", item.label);
    b.append(face(item));
    return b;
  });
  actsBox.replaceChildren(...buttons);
  actsBox.hidden = false;
  const [cx, top] = topOf();
  const n = buttons.length, size = 34, gap = 6;
  // Round her head from the left to the right: wide enough that neighbours do not touch.
  const radius = Math.max(56, ((size + gap) * (n - 1)) / Math.PI * 1.15);
  const spread = Math.min(Math.PI * 0.85, ((size + gap) * (n - 1)) / radius);
  const middleY = top - 10; // the arc's lowest buttons come down beside her head, not onto it
  buttons.forEach((b, i) => {
    const a = -Math.PI / 2 + (n > 1 ? -spread / 2 + (spread * i) / (n - 1) : 0);
    let x = cx + radius * Math.cos(a), y = middleY + radius * 0.75 * (Math.sin(a) + 1) - radius * 0.75;
    x = Math.min(stage.clientWidth - size / 2 - 2, Math.max(size / 2 + 2, x));
    y = Math.max(size / 2 + 2, y);
    Object.assign(b.style, { left: `${x}px`, top: `${y}px` });
  });
  clearTimeout(actsUntil);
  actsUntil = setTimeout(hideActs, ACTS_FOR);
  hit(true);
}

function hideActs() {
  clearTimeout(actsUntil);
  actsBox.hidden = true;
}

// Only where she is (and the words on her) catches the mouse; the rest of the window lets clicks through.
function over(x, y) {
  if (!menu.hidden) return true;
  for (const el of [bubble, away, replyBox, ...(actsBox.hidden ? [] : actsBox.children)]) {
    if (el.hidden) continue;
    const r = el.getBoundingClientRect();
    if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return true;
  }
  const f = her();
  if (!f || !f.root.visible) return false;
  const b = new THREE.Box3().setFromObject(f.root);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const cx of [b.min.x, b.max.x]) for (const cy of [b.min.y, b.max.y]) for (const cz of [b.min.z, b.max.z]) {
    const [px, py] = project(new THREE.Vector3(cx, cy, cz));
    x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
  }
  const pad = 6;
  return x >= x0 - pad && x <= x1 + pad && y >= y0 - pad && y <= y1 + pad;
}

function hit(yes) {
  if (yes === lastHit) return;
  lastHit = yes;
  shell?.interactive(yes);
}

let down = null;
document.addEventListener("mousemove", (e) => {
  if (down) {
    const dx = e.screenX - down.x, dy = e.screenY - down.y;
    if (!down.moved && Math.hypot(dx, dy) < DRAG) return;
    down.moved = true;
    shell?.dragBy(dx, dy);
    down.x = e.screenX;
    down.y = e.screenY;
    return;
  }
  hit(over(e.clientX, e.clientY));
});
document.addEventListener("mouseleave", () => { if (!down) hit(false); });
document.addEventListener("mousedown", (e) => {
  if (e.button !== 0 || (!menu.hidden && menu.contains(e.target)) || actsBox.contains(e.target)) return;
  if (replyBox.contains(e.target) || bubble.contains(e.target)) return; // answering her, not moving the window
  if (!menu.hidden) { menu.hidden = true; return; }
  if (!actsBox.hidden) { hideActs(); return; }
  if (!over(e.clientX, e.clientY)) return;
  down = { x: e.screenX, y: e.screenY, moved: false };
});
document.addEventListener("mouseup", (e) => {
  if (e.button !== 0 || !down) return;
  const clicked = !down.moved;
  down = null;
  if (clicked) showActs();
});
// The wheel on her: round her; with Ctrl, nearer or further.
document.addEventListener("wheel", (e) => {
  if (!her() || !over(e.clientX, e.clientY)) return;
  e.preventDefault();
  const by = Math.sign(e.deltaY || e.deltaX);
  if (e.ctrlKey) aim.far = Math.min(FURTHEST, Math.max(NEAREST, aim.far * (by > 0 ? 1.1 : 1 / 1.1)));
  else aim.round = Math.atan2(Math.sin(aim.round + by * TURN), Math.cos(aim.round + by * TURN));
  keepView();
}, { passive: false });
document.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  if (shell) { shell.menu(); return; }
  // In a browser, a small menu of its own: who to show, and the view as it was.
  menu.replaceChildren(...(data?.people || []).map((p) => Object.assign(document.createElement("button"), {
    type: "button", textContent: p.name, className: p.id === current ? "on" : "",
    onclick: () => { menu.hidden = true; choose(p.id); },
  })), Object.assign(document.createElement("button"), { type: "button", textContent: "视角复位",
    onclick: () => { menu.hidden = true; resetView(); } }));
  menu.style.left = `${Math.min(e.clientX, stage.clientWidth - 130)}px`;
  menu.style.top = `${Math.max(4, Math.min(e.clientY, stage.clientHeight - 30 * ((data?.people || []).length + 1) - 10))}px`;
  menu.hidden = false;
});
shell?.onChoose((id) => choose(id));
shell?.onResetView?.(() => resetView());
// How long the computer has been left alone, and 先别打扰: the home's to know (lively.md, 127).
const toDesk = (body) => fetch("/api/pet/desk", { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body) }).catch(() => null);
shell?.onIdle?.((seconds) => toDesk({ idle: seconds }));
shell?.onQuiet?.(async (how) => {
  const r = await toDesk({ quiet: how });
  if (r?.ok) say(how ? "（好，先不来找你）" : "（她们可以来找你了）", false, 2500);
});

// ---- the home, and what changes in it ----

async function reload() {
  const r = await fetch("/api/house");
  if (r.status === 401) { location.reload(); return; }
  data = await r.json();
  if (!(data.people || []).some((p) => p.id === current)) current = (data.people || [])[0]?.id || "";
  await view.show(data);
  await cats();
  tag();
  tellShell();
}

let catsDue = null;
async function cats() {
  clearTimeout(catsDue);
  const r = await fetch("/api/happenings").then((x) => (x.ok ? x.json() : null)).catch(() => null);
  const list = r?.enabled ? r.cats || [] : [];
  await view.setCats(list);
  const soonest = Math.min(...list.filter((c) => c.there && c.doing).map((c) => c.doing.until - c.now));
  catsDue = setTimeout(cats, Number.isFinite(soonest) ? Math.max(2, soonest + 1) * 1000 : 60000);
}

async function people(e) {
  if (!data) return;
  data.where = e.where;
  data.people = e.people;
  if (e.actions !== undefined) data.actions = e.actions;
  await view.setPeople(e);
  tag();
  tellShell();
}

function connect() {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws?pet=1`);
  socket.onmessage = async (m) => {
    const e = JSON.parse(m.data);
    if (e.type === "hello") { if (e.revision !== data?.revision) await reload(); else await people(e); }
    else if (e.type === "resync") socket.close();
    else if (e.type === "people") await people(e);
    else if (e.type === "house") await reload();
    else if (e.type === "happenings") await cats();
    else if (e.type === "things") view.setThings(e.things);
    else if (e.type === "left") view.setLeft(e.left);
    else if (e.type === "carry") view.carry(e);
    else if (e.type === "say" && e.member === current) { say(e.text, true); her()?.talk(); }
    else if (e.type === "message" && e.message?.speaker === current) {
      const talking = calling || !replyBox.hidden;
      say(e.message.text, true, talking ? TALKING : BUBBLE, (e.message.image || "").startsWith("dr-") ? e.message.image : "");
      her()?.talk();
      if (talking) talkUntil = performance.now() + TALKING;
    }
    else if (e.type === "painting") paints(e);
    else if (e.type === "pet") { // from 设置 (lively.md, 119, 120): off, someone else, what shows on a click
      if (e.quit) shell?.quit?.();
      else if (e.calling) come(e); // she came to find the owner (lively.md, 127)
      else if (e.member) choose(e.member);
      else if (Array.isArray(e.items)) { items = e.items; hideActs(); }
      else if (Array.isArray(e.acts)) { items = plain(e.acts); hideActs(); } // a home from before pictures
    }
  };
  socket.onclose = (e) => {
    if (e.code === 4401) { location.reload(); return; }
    setTimeout(connect, 3000);
  };
}

away.hidden = false;
away.textContent = "正在进屋…";
// What shows when she is clicked, as chosen in 设置 (a home from before there was a choice: the first three).
const chosen = await fetch("/api/pet").then((r) => (r.ok ? r.json() : null)).catch(() => null);
if (Array.isArray(chosen?.items)) items = chosen.items.filter((i) => i.on);
else if (Array.isArray(chosen?.acts)) items = plain(chosen.acts); // a home from before pictures
await reload();
connect();
