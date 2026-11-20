// Arranging the house (the 布置 tab): pick a piece and drag it, turn it, hang it, take it away; take furniture
// from the shelf of pictures, carry it on the pointer and click where it goes; pick a room to rename it, recolour it, drag its edges or move it, or open a door in its wall;
// add rooms and floors; and undo. The server checks every change; the drag shows beforehand whether it fits.

import { t } from "/static/i18n.js";
import * as THREE from "three";
import { modelPiece, paletteMaterial, shapePiece } from "/static/house3d.js";
import { thumb } from "/static/thumbs.js";
import { api, h, hint, iconButton } from "/static/ui.js";

// Put these in place of what an element holds (leaving out nothing-at-alls).
function fill(el, ...items) {
  el.replaceChildren(...items.flat().filter((x) => x != null && x !== false));
}

const CELL = 0.5, STOREY = 3, THICK = 0.12, WALL_TALL = 2.6, LINTEL = 2.1;
const WINDOW_WIDE = 1.1; // a window across (house3d WINDOW): a click within this of one is on it
const DOOR_WIDTH = 3, DOOR_CLEAR = 2, EDGE = 0.35;
const WALL_OF_TURN = { 0: "back", 90: "right", 180: "front", 270: "left" };
const WALL_TURN = { back: 0, right: 90, front: 180, left: 270 };
const turned = ([w, d], turn) => (turn === 90 || turn === 270 ? [d, w] : [w, d]);

// ---------- the same checks as the server's, to colour a drag before it is dropped ----------

function roomDoors(room, data) {
  return data.doors.filter((d) => d.rooms?.includes(room.id)).map((d) => {
    const half = (d.width ?? 3) / 2;
    return d.line === "z"
      ? { wall: d.at[1] === room.at[1] ? "back" : "front", at: d.at[0] - room.at[0] + half }
      : { wall: d.at[0] === room.at[0] ? "left" : "right", at: d.at[1] - room.at[1] + half };
  });
}

function doorCols(along, centre) {
  const out = [];
  for (let i = 0; i < along; i++) if (i < centre + DOOR_WIDTH / 2 && i + 1 > centre - DOOR_WIDTH / 2) out.push(i);
  return out;
}

function doorCells(room, data) {
  const [w, d] = room.size, cells = new Set();
  for (const door of roomDoors(room, data)) {
    for (const i of doorCols(door.wall === "back" || door.wall === "front" ? w : d, door.at)) {
      for (let k = 0; k < DOOR_CLEAR; k++) {
        cells.add(({ front: [i, d - 1 - k], back: [i, k], left: [k, i], right: [w - 1 - k, i] })[door.wall].join());
      }
    }
  }
  return cells;
}

function footprint(p, kind) {
  const [w, d] = turned(kind.size, p.turn), out = new Set();
  for (let i = 0; i < w; i++) for (let j = 0; j < d; j++) out.add(`${p.at[0] + i},${p.at[1] + j}`);
  return out;
}

// A small thing on a table (lively.md, 60): what it can stand on, and what is small enough (furniture.py says the same).
const HOLDERS = ["table", "desk", "cabinet", "kitchen", "tv", "shelf"];
const small = (k) => k.size[0] <= 1 && k.size[1] <= 1 && (k.height ?? 1) <= 0.9 && k.mount !== "wall"
  && !(k.interactions || []).some((i) => i === "sit" || i === "lie");

// The piece a small one put here would stand on: one that holds things, under the cell it is put on.
function hostUnder(kind, room, at, turn, data, self = null) {
  if (!small(kind)) return null;
  const cell = `${at[0]},${at[1]}`;
  return data.pieces.find((o) => o.room === room.id && !o.wall && !o.on && o.id !== self && o.at
    && HOLDERS.includes(data.kinds[o.type]?.category) && footprint(o, data.kinds[o.type]).has(cell)) || null;
}

// Why a piece would not fit where it is put, or "" if it would.
function fits(p, room, data) {
  const kind = data.kinds[p.type], [w, d] = turned(kind.size, p.turn);
  if (p.on) { // on another piece: on its top, not where another small thing is
    const host = data.pieces.find((o) => o.id === p.on), hk = host && data.kinds[host.type];
    if (!hk) return t("arrange.put_it_in_a");
    const top = footprint(host, hk), mine = footprint(p, kind);
    for (const c of mine) if (!top.has(c)) return t("arrange.a_off_b", { a: kind.name, b: host.name || hk.name });
    for (const o of data.pieces) {
      if (o.on !== p.on || o.id === p.id) continue;
      for (const c of footprint(o, data.kinds[o.type])) if (mine.has(c)) return t("arrange.a_and_b_overlap", { a: kind.name, b: o.name || data.kinds[o.type].name });
    }
    return "";
  }
  if (p.at[0] < 0 || p.at[1] < 0 || p.at[0] + w > room.size[0] || p.at[1] + d > room.size[1]) return t("arrange.a_doesn_t_fit", { a: kind.name, b: room.name });
  if (!kind.blocks) return "";
  const mine = footprint(p, kind), doors = doorCells(room, data);
  for (const c of mine) if (doors.has(c)) return t("arrange.a_blocks_a_door", { a: kind.name });
  for (const o of data.pieces) {
    const ok = data.kinds[o.type];
    if (o.id === p.id || o.room !== room.id || o.wall || o.on || !ok?.blocks) continue;
    for (const c of footprint(o, ok)) if (mine.has(c)) return t("arrange.a_and_b_overlap", { a: kind.name, b: o.name || ok.name });
  }
  return "";
}

function wallLength(room, wall) {
  return wall === "back" || wall === "front" ? room.size[0] : room.size[1];
}

function fitsWall(p, room, data) {
  const kind = data.kinds[p.type], w = kind.size[0];
  if (p.along < 0 || p.along + w > wallLength(room, p.wall)) return t("arrange.a_doesn_t_fit_2", { a: kind.name });
  if (p.y < LINTEL) {
    for (const door of roomDoors(room, data).filter((x) => x.wall === p.wall)) {
      const cols = doorCols(wallLength(room, p.wall), door.at);
      if (cols.length && cols[0] < p.along + w && p.along < cols.at(-1) + 1) return t("arrange.a_blocks_a_door", { a: kind.name });
    }
  }
  return "";
}

// ---------- the arranger ----------

// view: the HouseView. data(): the house as last read. say(text, bad): a short message over the house.
export function arranger({ view, data, say }) {
  let active = false;
  let picked = null; // { kind: "piece" | "room" | "door", id }
  let drag = null;
  let doorMode = false;
  let windowMode = ""; // "add": a click on the picked room's outside wall puts a window there; "remove": takes one away
  let shelfTag = ""; // "": all of them
  let carry = null; // furniture taken from the shelf, on the pointer: { kind, turn, holder, target, reason, at }
  let drawing = false; // a new room is being drawn on the ground: press where a corner goes, drag to the other
  let drawPurpose = ""; // what it is being drawn as ("garden", or "hall" for a hallway), when known from the start
  let rightAt = null; // where the right button went down: let go there, it unpicks (a drag moves the camera)
  const drawInfo = h("div", { class: "muted small" }); // how big the box is as it is dragged, and what is wrong with it
  const canvas = view.renderer?.domElement;
  const marks = view.marks;
  const panel = h("div", { class: "arrange" });

  let servers = []; // the tool sources (/api/tools), for their names
  const room = (id) => data().rooms.find((r) => r.id === id);
  const piece = (id) => data().pieces.find((p) => p.id === id);
  const levelY = () => view.level * STOREY;

  async function send(method, path, body, done) {
    try {
      const r = await api(method, path, body);
      done?.(r);
      return r;
    } catch (err) {
      say(err.message, true);
      view.show(data()); // put back what the drag moved
      return null;
    }
  }

  // ---- marks in the house ----

  function clearMarks() {
    for (const c of [...marks.children]) {
      marks.remove(c);
      c.geometry?.dispose();
    }
  }

  function plate(x0, z0, w, d, color, y = 0.03) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.35, depthWrite: false }));
    m.rotation.x = -Math.PI / 2;
    m.position.set(x0 + w / 2, levelY() + y, z0 + d / 2);
    m.renderOrder = 2;
    marks.add(m);
    return m;
  }

  function outline(x0, z0, w, d, color) {
    const g = new THREE.EdgesGeometry(new THREE.BoxGeometry(w, 0.02, d));
    const l = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color }));
    l.position.set(x0 + w / 2, levelY() + 0.05, z0 + d / 2);
    marks.add(l);
  }

  function dot(x, z, color, r = 0.2) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 10), new THREE.MeshBasicMaterial({ color, depthTest: false }));
    m.position.set(x, levelY() + 0.15, z);
    m.renderOrder = 5; // never hidden behind furniture
    marks.add(m);
    const ring = new THREE.Mesh(new THREE.SphereGeometry(r * 1.25, 16, 10),
      new THREE.MeshBasicMaterial({ color: "#3b322c", depthTest: false, transparent: true, opacity: 0.35 }));
    ring.position.copy(m.position);
    ring.renderOrder = 4;
    marks.add(ring);
  }

  function grid() {
    const rooms = data().rooms.filter((r) => r.at && (r.level ?? 0) === view.level);
    for (const r of rooms) {
      const g = new THREE.GridHelper(1, 1);
      g.geometry.dispose();
      const pts = [];
      const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
      for (let i = 0; i <= r.size[0]; i++) pts.push(x0 + i * CELL, 0, z0, x0 + i * CELL, 0, z0 + d);
      for (let j = 0; j <= r.size[1]; j++) pts.push(x0, 0, z0 + j * CELL, x0 + w, 0, z0 + j * CELL);
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
      const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: "#8a7d72", transparent: true, opacity: 0.18 }));
      lines.position.y = levelY() + 0.015;
      marks.add(lines);
    }
  }

  // The ground around the house in metres, while a room is being drawn on it: where the cells are.
  function groundGrid() {
    const rooms = data().rooms.filter((r) => r.at && (r.level ?? 0) === view.level);
    const xs = rooms.flatMap((r) => [r.at[0], r.at[0] + r.size[0]]), zs = rooms.flatMap((r) => [r.at[1], r.at[1] + r.size[1]]);
    const even = (n) => Math.floor(n / 2) * 2;
    const x0 = even(Math.min(0, ...xs) - 16), x1 = even(Math.max(20, ...xs) + 16);
    const z0 = even(Math.min(0, ...zs) - 16), z1 = even(Math.max(20, ...zs) + 16);
    const pts = [];
    for (let i = x0; i <= x1; i += 2) pts.push(i * CELL, 0, z0 * CELL, i * CELL, 0, z1 * CELL);
    for (let j = z0; j <= z1; j += 2) pts.push(x0 * CELL, 0, j * CELL, x1 * CELL, 0, j * CELL);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: "#3b322c", transparent: true, opacity: 0.14, depthWrite: false }));
    lines.position.y = levelY() + 0.012;
    marks.add(lines);
  }

  function showMarks() {
    clearMarks();
    if (!active) return;
    if (drawing) groundGrid();
    grid();
    if (picked?.kind === "piece") {
      const holder = view.holder(picked.id);
      if (holder) marks.add(new THREE.BoxHelper(holder, "#d9822b"));
    } else if (picked?.kind === "room") {
      const r = room(picked.id);
      if (r) {
        const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
        outline(x0, z0, w, d, "#d9822b");
        plate(x0, z0, w, d, "#d9822b", 0.025).material.opacity = 0.16;
        dot(x0 + w / 2, z0 + d / 2, "#d9822b", 0.3); // drag it to move the room
        for (const [x, z] of [[x0 + w / 2, z0], [x0 + w / 2, z0 + d], [x0, z0 + d / 2], [x0 + w, z0 + d / 2]]) dot(x, z, "#ffffff");
      }
    } else if (picked?.kind === "door") {
      const door = data().doors.find((d) => d.id === picked.id);
      if (door) {
        const w = (door.width ?? 3) * CELL;
        const [x, z] = door.line === "z" ? [door.at[0] * CELL + w / 2, door.at[1] * CELL] : [door.at[0] * CELL, door.at[1] * CELL + w / 2];
        plate(x - (door.line === "z" ? w / 2 : 0.25), z - (door.line === "z" ? 0.25 : w / 2), door.line === "z" ? w : 0.5,
          door.line === "z" ? 0.5 : w, "#d9822b", 0.04);
      }
    }
    view.wake();
  }

  // ---- the pointer ----

  function doorAt(p) {
    let best = null, near = 0.7;
    for (const d of data().doors) {
      if ((d.level ?? 0) !== view.level) continue;
      const w = (d.width ?? 3) * CELL;
      const [x, z] = d.line === "z" ? [d.at[0] * CELL + w / 2, d.at[1] * CELL] : [d.at[0] * CELL, d.at[1] * CELL + w / 2];
      const dist = Math.hypot(p.x - x, p.z - z);
      if (dist < near) { near = dist; best = d; }
    }
    return best;
  }

  // On the picked room: one of its edges (to drag), or its middle (to move it).
  function roomHandle(p) {
    const r = picked?.kind === "room" && room(picked.id);
    if (!r) return null;
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, x1 = x0 + r.size[0] * CELL, z1 = z0 + r.size[1] * CELL;
    if (Math.hypot(p.x - (x0 + x1) / 2, p.z - (z0 + z1) / 2) < 0.7) return { r, side: "move" };
    const inX = p.x > x0 - EDGE && p.x < x1 + EDGE, inZ = p.z > z0 - EDGE && p.z < z1 + EDGE;
    for (const [side, dist, along] of [["left", Math.abs(p.x - x0), inZ], ["right", Math.abs(p.x - x1), inZ],
      ["back", Math.abs(p.z - z0), inX], ["front", Math.abs(p.z - z1), inX]]) {
      if (dist < EDGE && along) return { r, side };
    }
    return null;
  }

  // ---- drawing a new room on the ground: press where one corner goes, drag to the opposite one ----

  const cellAt = (p) => [Math.round(p.x / CELL), Math.round(p.z / CELL)];

  // A box of cells [x, z, w, d] as a room: what is wrong with it (as the home would say), or whether it stands
  // apart from every other room (then it has no wall to put a door in).
  function roomPlace([x, z, w, d]) {
    if (w < 3 || d < 3) return { bad: t("arrange.too_small") };
    if (w > 60 || d > 60) return { bad: t("arrange.too_big") };
    let joined = false;
    for (const o of data().rooms) {
      if (!o.at || (o.level ?? 0) !== view.level) continue;
      const [ox, oz] = o.at, [ow, od] = o.size;
      if (x < ox + ow && ox < x + w && z < oz + od && oz < z + d) return { bad: t("arrange.on_top_of_a", { a: o.name }) };
      const alongX = Math.min(x + w, ox + ow) - Math.max(x, ox), alongZ = Math.min(z + d, oz + od) - Math.max(z, oz);
      if (((z + d === oz || oz + od === z) && alongX >= DOOR_WIDTH) || ((x + w === ox || ox + ow === x) && alongZ >= DOOR_WIDTH)) joined = true;
    }
    return { apart: !joined };
  }

  // ``purpose``: what is being drawn is for this from the start ("garden": a piece of grass, not a room to be
  // turned into one afterwards).
  function setDrawing(on, purpose = "") {
    if (on) dropCarry();
    drawing = on;
    drawPurpose = on ? purpose : "";
    if (on) { picked = null; doorMode = false; }
    if (canvas) canvas.style.cursor = on ? "crosshair" : "";
    drawInfo.textContent = on ? pressAndDrag() : "";
  }
  const pressAndDrag = () => t(drawPurpose === "garden" ? "arrange.press_and_drag_garden"
    : drawPurpose === "hall" ? "arrange.press_and_drag_hall" : "arrange.press_and_drag");

  function drawRoom(e) {
    const p = view.floorAt(e);
    if (!p) return;
    const [cx, cz] = cellAt(p), [sx, sz] = drag.start;
    const box = [Math.min(sx, cx), Math.min(sz, cz), Math.abs(cx - sx), Math.abs(cz - sz)];
    drag.box = box;
    drag.place = roomPlace(box);
    clearMarks();
    groundGrid();
    grid();
    const lone = drag.place.apart && drawPurpose !== "garden"; // a garden apart is as it should be: it has a gate
    if (box[2] && box[3]) {
      plate(box[0] * CELL, box[1] * CELL, box[2] * CELL, box[3] * CELL, drag.place.bad ? "#c0452c" : lone ? "#d9a441" : "#4caf50");
    }
    const wrong = drag.place.bad || (lone ? t("arrange.touches_nothing") : "");
    drawInfo.textContent = `${t("arrange.a_by_b_m", { a: box[2] / 2, b: box[3] / 2 })}${wrong ? ` · ${wrong}` : ""}`;
    view.wake();
  }

  // ---- carrying a new piece: it follows the pointer, a click puts it down ----

  function takeUp(kind) {
    dropCarry();
    const hadPicked = picked || doorMode;
    picked = null;
    doorMode = false;
    const holder = new THREE.Group();
    holder.visible = false;
    view.scene.add(holder);
    const mine = { kind, turn: 0, holder, target: null, reason: t("arrange.put_it_in_a"), at: null };
    carry = mine;
    const onWall = kind.mount === "wall";
    const body = kind.model ? modelPiece(kind, paletteMaterial("base", data().palettes), onWall) : Promise.resolve(shapePiece(kind, {}));
    body.then((model) => {
      if (carry !== mine) return;
      if (onWall && !kind.model) model.position.z = (kind.size[1] * CELL) / 2;
      holder.add(model);
      view.wake();
    }).catch(() => {});
    if (canvas) canvas.style.cursor = "copy";
    if (hadPicked) render();
    else markShelf();
  }

  function dropCarry() {
    if (!carry) return;
    view.scene.remove(carry.holder);
    carry = null;
    if (canvas) canvas.style.cursor = "";
    markShelf();
    showMarks();
  }

  function markShelf() {
    for (const el of panel.querySelectorAll(".shelf-item")) el.classList.toggle("on", el.dataset.kind === carry?.kind.id);
  }

  // Where it would go under the pointer, in green if it fits and red if not. Off the house, it is not shown.
  function carryTo(e) {
    const { kind, holder } = carry;
    carry.at = e;
    carry.target = null;
    carry.reason = t("arrange.put_it_in_a");
    clearMarks();
    grid();
    holder.visible = false;
    if (e.target === canvas) {
      if (kind.mount === "wall") carryToWall(e);
      else carryToFloor(e);
    }
    view.wake();
  }

  function carryToWall(e) {
    const { kind, holder } = carry;
    const hit = view.wallAt(e);
    if (!hit) return;
    const r = hit.room, n = wallLength(r, hit.wall), w = kind.size[0];
    const along = Math.max(0, Math.min(n - w, Math.round(hit.along / CELL - w / 2)));
    const y = kind.wall_y ?? 1.2;
    carry.target = { room: r.id, wall: hit.wall, along, y };
    carry.reason = fitsWall({ type: kind.id, ...carry.target }, r, data());
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, mid = (along + w / 2) * CELL;
    const [x, z] = { back: [x0 + mid, z0 + THICK], front: [x0 + mid, z0 + r.size[1] * CELL - THICK],
      left: [x0 + THICK, z0 + mid], right: [x0 + r.size[0] * CELL - THICK, z0 + mid] }[hit.wall];
    holder.position.set(x, levelY() + y, z);
    holder.rotation.y = (-WALL_TURN[hit.wall] * Math.PI) / 180;
    holder.visible = true;
    marks.add(new THREE.BoxHelper(holder, carry.reason ? "#c0452c" : "#4caf50"));
  }

  function carryToFloor(e) {
    const { kind, holder, turn } = carry;
    const p = view.floorAt(e), r = p && view.roomAt(p);
    if (!r) return;
    const [tw, td] = turned(kind.size, turn);
    const at = [Math.round((p.x - r.at[0] * CELL) / CELL - tw / 2), Math.round((p.z - r.at[1] * CELL) / CELL - td / 2)];
    const host = hostUnder(kind, r, at, turn, data()); // a small thing over a table goes on the table
    carry.target = { room: r.id, at, turn, ...(host ? { on: host.id } : {}) };
    carry.reason = fits({ type: kind.id, ...carry.target }, r, data());
    const x0 = (r.at[0] + at[0]) * CELL, z0 = (r.at[1] + at[1]) * CELL;
    const cx = x0 + (tw * CELL) / 2, cz = z0 + (td * CELL) / 2;
    holder.position.set(cx, levelY() + (host ? view.surfaceOf(host.id, cx, cz) : 0), cz);
    holder.rotation.y = (-turn * Math.PI) / 180;
    holder.visible = true;
    plate(x0, z0, tw * CELL, td * CELL, carry.reason ? "#c0452c" : "#4caf50");
  }

  async function putDown() {
    const { kind, target, reason } = carry;
    if (!target || reason) { say(reason, true); return; }
    const made = await send("POST", "/api/house/pieces", { type: kind.id, ...target });
    if (!made) return; // said why; still on the pointer, to try elsewhere
    picked = { kind: "piece", id: made.id };
    dropCarry();
    if (piece(made.id)) render(); // else the house is about to be read again, and shows it then
  }

  function down(e) {
    if (active && carry) { // a click puts it down, the right button puts it back; never moves the camera
      if (e.button === 2) { dropCarry(); return; }
      if (e.button !== 0) return;
      view.controls.enabled = false;
      carryTo(e);
      putDown();
      return;
    }
    if (active && e.button === 2) { rightAt = [e.clientX, e.clientY]; return; }
    if (!active || e.button !== 0 || !view.data) return;
    const p = view.floorAt(e);
    if (drawing) { // a corner of the new room: the camera stays still until the pointer is let go
      if (!p) return;
      view.controls.enabled = false;
      drag = { kind: "draw", start: cellAt(p), box: null, place: {} };
      return;
    }
    const handle = p && !doorMode && roomHandle(p);
    if (handle) {
      view.controls.enabled = false;
      drag = { kind: "room", ...handle, start: p, box: null };
      return;
    }
    const id = !doorMode && view.pieceAt(e);
    if (id) {
      const pc = piece(id), kind = pc && data().kinds[pc.type], holder = view.holder(id);
      if (!pc || !holder) return;
      view.controls.enabled = false;
      picked = { kind: "piece", id };
      drag = { kind: "piece", piece: pc, type: kind, holder, moved: false,
        offset: p && !pc.wall ? { x: p.x - holder.position.x, z: p.z - holder.position.z } : { x: 0, z: 0 } };
      render();
      return;
    }
    // A picked room is moved by pressing anywhere on its floor and dragging (furniture is dragged on its own).
    const r = !doorMode && p && picked?.kind === "room" && room(picked.id);
    if (r && view.roomAt(p)?.id === r.id) {
      view.controls.enabled = false;
      drag = { kind: "room", r, side: "move", start: p, box: null, floor: true, at: [e.clientX, e.clientY], p };
      return;
    }
    drag = { kind: "click", at: [e.clientX, e.clientY], p };
  }

  function move(e) {
    if (active && carry) return carryTo(e);
    if (!drag) return;
    if (drag.kind === "piece") return movePiece(e);
    if (drag.kind === "room") return moveRoom(e);
    if (drag.kind === "draw") return drawRoom(e);
  }

  function movePiece(e) {
    const { piece: pc, type, holder } = drag;
    drag.moved = true;
    clearMarks();
    grid();
    const onWall = type.mount === "wall" || (type.mount === "either" && pc.wall);
    if (onWall) {
      const hit = view.wallAt(e);
      if (!hit) return;
      const r = hit.room, n = wallLength(r, hit.wall), w = type.size[0];
      const along = Math.max(0, Math.min(n - w, Math.round(hit.along / CELL - w / 2)));
      drag.target = { room: r.id, wall: hit.wall, along, y: pc.y ?? type.wall_y ?? 1.2 };
      const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, mid = (along + w / 2) * CELL;
      const [x, z] = { back: [x0 + mid, z0 + THICK], front: [x0 + mid, z0 + r.size[1] * CELL - THICK],
        left: [x0 + THICK, z0 + mid], right: [x0 + r.size[0] * CELL - THICK, z0 + mid] }[hit.wall];
      holder.position.set(x, drag.target.y, z);
      holder.rotation.y = (-WALL_TURN[hit.wall] * Math.PI) / 180;
      drag.reason = fitsWall({ ...pc, ...drag.target }, r, data());
      marks.add(new THREE.BoxHelper(holder, drag.reason ? "#c0452c" : "#4caf50"));
      view.wake();
      return;
    }
    const p = view.floorAt(e);
    if (!p) return;
    const x = p.x - drag.offset.x, z = p.z - drag.offset.z, r = view.roomAt({ x, z });
    if (!r) { drag.target = null; drag.reason = t("arrange.put_it_in_a"); return; }
    const turn = pc.turn ?? 0, [tw, td] = turned(type.size, turn);
    const at = [Math.round((x - r.at[0] * CELL) / CELL - tw / 2), Math.round((z - r.at[1] * CELL) / CELL - td / 2)];
    const host = hostUnder(type, r, at, turn, data(), pc.id);
    drag.target = { room: r.id, at, turn, on: host ? host.id : null };
    drag.reason = fits({ ...pc, room: r.id, at, turn, on: host?.id }, r, data());
    const x0 = (r.at[0] + at[0]) * CELL, z0 = (r.at[1] + at[1]) * CELL;
    const cx = x0 + (tw * CELL) / 2, cz = z0 + (td * CELL) / 2;
    holder.position.set(cx, host ? view.surfaceOf(host.id, cx, cz) : 0, cz);
    plate(x0, z0, tw * CELL, td * CELL, drag.reason ? "#c0452c" : "#4caf50");
    view.wake();
  }

  function moveRoom(e) {
    const p = view.floorAt(e);
    if (!p) return;
    const { r, side, start } = drag;
    const dx = Math.round((p.x - start.x) / CELL), dz = Math.round((p.z - start.z) / CELL);
    let [x0, z0] = r.at, [x1, z1] = [x0 + r.size[0], z0 + r.size[1]];
    if (side === "move") { x0 += dx; x1 += dx; z0 += dz; z1 += dz; }
    if (side === "left") x0 = Math.min(x1 - 3, x0 + dx);
    if (side === "right") x1 = Math.max(x0 + 3, x1 + dx);
    if (side === "back") z0 = Math.min(z1 - 3, z0 + dz);
    if (side === "front") z1 = Math.max(z0 + 3, z1 + dz);
    drag.box = [x0, z0, x1 - x0, z1 - z0];
    // Over another room on its floor it will not go: red, and said when let go.
    const clash = data().rooms.find((o) => o.id !== r.id && o.at && (o.level ?? 0) === (r.level ?? 0)
      && x0 < o.at[0] + o.size[0] && o.at[0] < x1 && z0 < o.at[1] + o.size[1] && o.at[1] < z1);
    drag.clash = clash ? clash.name : "";
    clearMarks();
    grid();
    plate(x0 * CELL, z0 * CELL, (x1 - x0) * CELL, (z1 - z0) * CELL, clash ? "#c0452c" : "#3b6cf6");
    view.wake();
  }

  async function up(e) {
    if (rightAt && e.button === 2) { // a right click, not a drag: whatever is picked (or being drawn) is let go
      const still = Math.hypot(e.clientX - rightAt[0], e.clientY - rightAt[1]) <= 6;
      rightAt = null;
      if (still && active && !carry) unpick();
      return;
    }
    const d = drag;
    drag = null;
    view.controls.enabled = true;
    if (!d) return;
    if (d.kind === "draw") {
      drawInfo.textContent = pressAndDrag();
      if (!d.box || (!d.box[2] && !d.box[3])) { showMarks(); return; } // a click: nothing was drawn
      if (d.place.bad) { say(d.place.bad, true); showMarks(); return; }
      const [x, z, w, deep] = d.box;
      // Not named yet: the home calls it 新房间 until it is named, or said what it is for (then it is called that).
      // A hallway is called 走廊 and is for nothing but getting about.
      const hall = drawPurpose === "hall", want = hall ? "" : drawPurpose;
      const made = await send("POST", "/api/house/rooms", hall
        ? { kind: "hall", size: [w, deep], at: [x, z], level: view.level }
        : { name: t("arrange.new_room"), unnamed: true, size: [w, deep], at: [x, z], level: view.level, purpose: want });
      if (!made) { showMarks(); return; } // said why; still drawing, to try elsewhere
      // A home that does not take the purpose with the drawing is told it straight after.
      if (want && made.purpose !== want) await send("PUT", `/api/house/rooms/${made.id}`, { purpose: want });
      setDrawing(false);
      picked = { kind: "room", id: made.id };
      if (d.place.apart && want !== "garden") say(t("arrange.no_door_yet")); // a garden apart has its own gate
      if (room(made.id)) render(); // else the house is about to be read again, and shows it then
      return;
    }
    if (d.kind === "piece") {
      if (!d.moved || !d.target) { showMarks(); return; }
      const same = d.target.wall
        ? d.piece.wall === d.target.wall && d.piece.along === d.target.along && d.piece.room === d.target.room
        : d.piece.room === d.target.room && d.piece.at?.[0] === d.target.at[0] && d.piece.at?.[1] === d.target.at[1]
          && (d.piece.on || null) === (d.target.on || null);
      if (same) { view.show(data()); return; }
      if (d.reason) { say(d.reason, true); view.show(data()); return; }
      await send("PUT", `/api/house/pieces/${d.piece.id}`, d.target);
      return;
    }
    if (d.kind === "room") {
      const [x, z, w, dd] = d.box || [];
      const same = !d.box || (x === d.r.at[0] && z === d.r.at[1] && w === d.r.size[0] && dd === d.r.size[1]);
      if (same && !d.floor) { showMarks(); return; }
      if (!same) {
        if (d.clash) { say(t("arrange.clash", { a: d.clash }), true); showMarks(); return; }
        const body = d.side === "move" ? { at: [x, z] } : { at: [x, z], size: [w, dd] };
        await send("PUT", `/api/house/rooms/${d.r.id}`, body);
        return;
      }
      // Pressed on its floor and let go without moving: a click, as anywhere else.
    }
    // A click (not a drag): a door, a room's wall (to open a door there), or a room.
    if (Math.hypot(e.clientX - d.at[0], e.clientY - d.at[1]) > 6 || !d.p) return;
    if (doorMode) return openDoor(e);
    if (windowMode) return editWindow(e);
    const door = doorAt(d.p);
    if (door) picked = { kind: "door", id: door.id };
    else {
      const r = view.roomAt(d.p);
      picked = r ? { kind: "room", id: r.id } : null;
    }
    render();
  }

  // A click on the picked room's wall: a door there, between it and the room on the other side (or, on an
  // outside wall downstairs, the front door moves there).
  async function openDoor(e) {
    const hit = view.wallAt(e), r = picked?.kind === "room" && room(picked.id);
    if (!hit || !r || hit.room.id !== r.id) { say(t("arrange.click_a_wall_of"), true); return; }
    const across = hit.wall === "back" || hit.wall === "front";
    const along = Math.round(hit.along / CELL - DOOR_WIDTH / 2) + (across ? r.at[0] : r.at[1]);
    const fixed = { back: r.at[1], front: r.at[1] + r.size[1], left: r.at[0], right: r.at[0] + r.size[0] }[hit.wall];
    const at = across ? [along, fixed] : [fixed, along];
    const line = across ? "z" : "x";
    const beyond = { back: [0, -1], front: [0, 0], left: [-1, 0], right: [0, 0] }[hit.wall];
    const probe = across ? [along + 1, fixed + beyond[1]] : [fixed + beyond[0], along + 1];
    const other = data().rooms.some((o) => o.at && o.id !== r.id && (o.level ?? 0) === view.level
      && probe[0] >= o.at[0] && probe[0] < o.at[0] + o.size[0] && probe[1] >= o.at[1] && probe[1] < o.at[1] + o.size[1]);
    doorMode = false;
    // In an outside wall it is a door of the room's own (a garden's gate, a shed's door); the front door stays where it
    // is until another door is made the front door.
    await send("POST", "/api/house/doors", { line, at, outside: !other, level: view.level });
  }

  // A window put in, or taken out, where the picked room's wall was clicked (lively.md, 59). The first change
  // turns the windows the house spread along its walls into the owner's own, then changes that.
  async function editWindow(e) {
    const hit = view.wallAt(e), r = picked?.kind === "room" && room(picked.id);
    if (!hit || !r || hit.room.id !== r.id) { say(t("arrange.click_a_wall_of"), true); return; }
    const now = r.windows ? r.windows.map((w) => ({ ...w }))
      : (view.windowSpots || []).filter((w) => w.room === r.id).map(({ wall, at }) => ({ wall, at }));
    const along = Math.round(hit.along * 10) / 10;
    let next;
    if (windowMode === "add") {
      if (now.some((w) => w.wall === hit.wall && Math.abs(w.at - along) < WINDOW_WIDE)) { say(t("arrange.window_there"), true); return; }
      next = [...now, { wall: hit.wall, at: along }];
    } else {
      const near = now.filter((w) => w.wall === hit.wall).sort((a, b) => Math.abs(a.at - along) - Math.abs(b.at - along))[0];
      if (!near || Math.abs(near.at - along) > WINDOW_WIDE) { say(t("arrange.no_window_there"), true); return; }
      next = now.filter((w) => w !== near);
    }
    windowMode = ""; // one at a time, as with doors
    await send("PUT", `/api/house/rooms/${r.id}`, { windows: next });
  }

  function key(e) {
    if (!active || /input|textarea|select/i.test(document.activeElement?.tagName || "")) return;
    if (drawing) {
      if (e.key === "Escape") { e.preventDefault(); drag = null; view.controls.enabled = true; setDrawing(false); render(); }
      return;
    }
    if (carry) {
      if (e.key === "Escape") { e.preventDefault(); dropCarry(); }
      if ((e.key === "r" || e.key === "R") && carry.kind.mount !== "wall") {
        e.preventDefault();
        carry.turn = (carry.turn + 90) % 360;
        if (carry.at) carryTo(carry.at);
      }
      return;
    }
    if (!picked) return;
    if (e.key === "Escape") { e.preventDefault(); unpick(); return; }
    if (picked.kind === "room" && e.key === "Delete") { e.preventDefault(); removeRoom(room(picked.id)); return; }
    if (picked.kind === "door" && e.key === "Delete") {
      e.preventDefault();
      removeDoor(data().doors.find((d) => d.id === picked.id));
      return;
    }
    if (picked.kind !== "piece") return;
    if (e.key === "r" || e.key === "R") { e.preventDefault(); turnPiece(); }
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removePiece(); }
  }

  // Nothing picked any more (a right click, Esc, the × on what is picked): the pages come back. While drawing,
  // the drawing stops.
  function unpick() {
    if (drawing) {
      drag = null;
      view.controls.enabled = true;
      setDrawing(false);
    } else if (!picked && !doorMode) return;
    picked = null;
    doorMode = false;
    windowMode = "";
    render();
  }

  async function removeRoom(r) {
    if (!r) return;
    if (r.owner) { say(t("arrange.her_room_stays"), true); return; }
    if (await send("DELETE", `/api/house/rooms/${r.id}`)) picked = null;
  }

  async function removeDoor(door) {
    if (!door) return;
    if (door.id === "front") { say(t("arrange.the_front_door_stays"), true); return; }
    if (await send("DELETE", `/api/house/doors/${door.id}`)) picked = null;
  }

  if (canvas) {
    canvas.addEventListener("pointerdown", down, { capture: true }); // before the camera takes the drag
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("keydown", key);
  }

  // ---- what the panel offers ----

  async function turnPiece() {
    const pc = piece(picked?.id);
    if (!pc || pc.wall) return;
    await send("PUT", `/api/house/pieces/${pc.id}`, { turn: ((pc.turn ?? 0) + 90) % 360 });
  }

  async function removePiece() {
    const pc = piece(picked?.id);
    if (!pc) return;
    if (await send("DELETE", `/api/house/pieces/${pc.id}`)) picked = null;
  }

  async function hang(pc, kind) {
    if (pc.wall) {
      const r = room(pc.room), free = [...Array(r.size[0]).keys()].find((x) => !fits({ ...pc, wall: undefined, at: [x, 0], turn: 0 }, r, data()));
      await send("PUT", `/api/house/pieces/${pc.id}`, { at: [free ?? 0, 0], turn: 0 });
    } else {
      const wall = WALL_OF_TURN[pc.turn ?? 0];
      const along = wall === "back" || wall === "front" ? pc.at[0] : pc.at[1];
      await send("PUT", `/api/house/pieces/${pc.id}`, { wall, along, y: kind.wall_y ?? 1.2 });
    }
  }

  function pieceBox(pc) {
    const kind = data().kinds[pc.type];
    const buttons = [];
    if (!pc.wall) buttons.push(iconButton("turn", `${t("arrange.turn_it")} (${t("arrange.shortcut_r")})`, turnPiece));
    if (kind.mount === "either") buttons.push(h("button", { type: "button", onclick: () => hang(pc, kind) }, pc.wall ? t("arrange.put_it_on_the") : t("arrange.hang_it_on_a")));
    if (pc.wall) {
      for (const [name, label, dy] of [["up", t("arrange.up"), 0.1], ["down", t("arrange.down"), -0.1]]) {
        buttons.push(iconButton(name, label, () => send("PUT", `/api/house/pieces/${pc.id}`, { wall: pc.wall, along: pc.along, room: pc.room, y: Math.round((pc.y + dy) * 10) / 10 })));
      }
    }
    buttons.push(iconButton("trash", `${t("arrange.take_it_away")} (${t("arrange.shortcut_delete")})`, removePiece, "danger"));
    return h("div", { class: "picked" },
      h("strong", {}, pc.name || kind.name), h("span", { class: "muted small" }, ` · ${room(pc.room)?.name || ""}`),
      hint(pc.wall ? t("arrange.drag_it_along_the") : t("arrange.drag_it_somewhere_else")),
      h("div", { class: "row-buttons" }, ...buttons),
      toolsBox(pc, kind));
  }

  // The tools this piece can carry, each turned on here, and who may use it (tool-cards.md, 3).
  function toolsBox(pc, kind) {
    const toModels = () => document.dispatchEvent(new CustomEvent("open-models", { detail: { tab: "furniture", kind: pc.type } }));
    const can = (kind.tools || []).map((sid) => servers.find((s) => s.id === sid)).filter(Boolean);
    if (!can.length) {
      return h("div", { class: "piece-tools" }, h("strong", { class: "small" }, t("arrange.tools")),
        h("p", { class: "muted small" }, t("arrange.this_kind_of_furniture")),
        h("button", { type: "button", onclick: toModels }, t("arrange.to_models")));
    }
    const on = pc.tools || {}, owner = room(pc.room)?.owner, people = data().people || [];
    const put = (body) => send("PUT", `/api/house/pieces/${pc.id}`, body);
    return h("div", { class: "piece-tools" }, h("strong", { class: "small" }, t("arrange.tools")),
      ...can.map((s) => {
        const tool = on[s.id];
        const users = tool ? (tool.users ?? (owner ? [owner] : people.map((p) => p.id))) : [];
        const ownerName = people.find((p) => p.id === owner)?.name || t("arrange.room_owner");
        const usual = owner ? t("arrange.default_only", { a: ownerName }) : t("arrange.default_everyone");
        const back = owner ? t("arrange.back_only", { a: ownerName }) : t("arrange.back_everyone");
        return h("div", { class: "piece-tool" },
          h("label", { class: "check" },
            h("input", { type: "checkbox", checked: !!tool, onchange: (e) => put({ tool: s.id, on: e.target.checked }) }),
            ` ${s.name}`, s.enabled ? null : h("span", { class: "tag" }, t("arrange.source_is_off"))),
          tool ? h("div", { class: "row-buttons" }, h("span", { class: "muted small" }, t("arrange.who_may_use_it")),
            ...people.map((p) => h("button", { type: "button", class: `chip${users.includes(p.id) ? " on" : ""}`, style: `border-color:${p.color}`,
              onclick: () => put({ tool: s.id, users: users.includes(p.id) ? users.filter((x) => x !== p.id) : [...users, p.id] }) }, p.name))) : null,
          tool ? h("span", { class: "muted small" }, tool.users === null ? usual : t("arrange.changed"),
            tool.users === null ? null : h("button", { type: "button", class: "link", onclick: () => put({ tool: s.id, users: null }) }, back)) : null);
      }),
      h("button", { type: "button", class: "link", onclick: toModels }, t("arrange.what_else_this_kind")));
  }

  function roomBox(r) {
    const name = h("input", { value: r.name, maxlength: 8 });
    const palettes = Object.entries(data().palettes).map(([key, p]) => h("button", {
      type: "button", class: `swatch${(r.palette || "base") === key ? " on" : ""}`, title: p.name,
      style: `background: linear-gradient(90deg, ${p.colors.join(", ")})`,
      onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { palette: key }),
    }));
    const floor = h("input", { type: "color", value: r.floor?.color || "#d9a877",
      onchange: () => send("PUT", `/api/house/rooms/${r.id}`, { floor: { color: floor.value } }) });
    // The walls, like the floor: one colour for the room, or back to the home's own.
    const walls = h("input", { type: "color", value: r.walls?.color || "#f4ede3",
      onchange: () => send("PUT", `/api/house/rooms/${r.id}`, { walls: { color: walls.value } }) });
    // What the room is for (a home that knows about it): chosen from a few, with a line of the owner's own. The
    // family is told both with the room. A member's bedroom is her bedroom; a hallway is a hallway.
    const kinds = r.kind === "hall" ? null : data().purposes?.kinds;
    // Chosen by pressing one, not from a list that drops down (lively.md, 51).
    const now = data().purposes?.of?.[r.id] || "";
    const purpose = kinds && !r.owner ? h("div", { class: "row-buttons arr-purposes" },
      ...[["", null], ...Object.entries(kinds).filter(([id]) => id !== "bedroom")].map(([id, k]) => h("button", {
        type: "button", class: `chip${now === id ? " on" : ""}`, "aria-pressed": String(now === id),
        onclick: () => now !== id && send("PUT", `/api/house/rooms/${r.id}`, { purpose: id }),
      }, k ? `${k.icon} ${t(`purpose.${id}`)}` : t("arrange.not_said")))) : null;
    const about = kinds ? h("input", { value: r.about || "", maxlength: 30, placeholder: t("arrange.what_it_is_for") }) : null;
    const bedroom = r.owner ? t("arrange.her_room") : "";
    return h("div", { class: "picked" },
      h("strong", {}, r.name), h("span", { class: "muted small" }, t("arrange.a_b_c_m", { a: bedroom, b: r.size[0] / 2, c: r.size[1] / 2 })),
      hint(t("arrange.drag_the_floor")),
      h("div", { class: "with-button" }, name,
        h("button", { type: "button", onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { name: name.value }) }, t("arrange.rename"))),
      h("div", { class: "row-buttons" }, h("span", { class: "muted small" }, t("arrange.furniture_colours")), ...palettes),
      h("div", { class: "row-buttons" }, h("span", { class: "muted small" }, t("arrange.floor")), floor,
        r.floor ? h("button", { type: "button", onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { floor: null }) }, t("arrange.use_the_default")) : null),
      h("div", { class: "row-buttons" }, h("span", { class: "muted small" }, t("arrange.walls")), walls,
        r.walls ? h("button", { type: "button", onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { walls: null }) }, t("arrange.use_the_default")) : null),
      purpose ? h("div", {}, h("span", { class: "muted small" }, t("arrange.used_for")), purpose) : null,
      about ? h("div", { class: "with-button" }, about,
        h("button", { type: "button", onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { about: about.value }) }, t("arrange.note_it"))) : null,
      // Windows: put in or taken out with a click on an outside wall; or left to the house again.
      r.kind === "hall" || data().purposes?.of?.[r.id] === "garden" ? null : h("div", { class: "row-buttons" },
        h("span", { class: "muted small" }, t("arrange.windows")),
        h("button", { type: "button", class: windowMode === "add" ? "on" : "", onclick: () => { windowMode = windowMode === "add" ? "" : "add"; doorMode = false; render(); } },
          windowMode === "add" ? t("arrange.click_the_wall_for_window") : t("arrange.add_a_window")),
        h("button", { type: "button", class: windowMode === "remove" ? "on" : "", onclick: () => { windowMode = windowMode === "remove" ? "" : "remove"; doorMode = false; render(); } },
          windowMode === "remove" ? t("arrange.click_the_window") : t("arrange.remove_a_window")),
        r.windows ? h("button", { type: "button", class: "link", onclick: () => send("PUT", `/api/house/rooms/${r.id}`, { windows: null }) }, t("arrange.windows_auto")) : null),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: doorMode ? "on" : "", onclick: () => { doorMode = !doorMode; windowMode = ""; render(); } },
          doorMode ? t("arrange.click_the_wall_for") : t("arrange.add_a_door")),
        r.owner ? null // any shared room may go; the home says why not (the front door is in it, or it is the last one)
          : h("button", { type: "button", class: "danger", onclick: () => removeRoom(r) }, t("arrange.pull_this_room_down"))));
  }

  function doorBox(door) {
    // One front door; any other door to the outside is a room's own: a garden's gate, a back door, a shed's door.
    const front = door.id === "front", out = door.outside && !front;
    const where = room(door.rooms?.[0]);
    const gate = out && data().purposes?.of?.[where?.id] === "garden";
    const title = front ? t("arrange.front_door") : gate ? t("arrange.gate") : out ? t("arrange.outside_door") : t("arrange.door");
    return h("div", { class: "picked" }, h("strong", {}, title),
      front ? hint(t("arrange.the_front_door_can"))
        : gate ? hint(t("arrange.the_gate_is", { a: where?.name || "" }))
        : out ? h("p", { class: "muted small" }, t("arrange.outside_door_of", { a: where?.name || "" }))
        : h("p", { class: "muted small" }, t("arrange.joins", { a: door.rooms.map((id) => room(id)?.name || "").join(t("arrange.and")) })),
      front ? null : h("div", { class: "row-buttons" },
        out && !gate && (where?.level ?? 0) === 0
          ? h("button", { type: "button", onclick: () => send("PUT", `/api/house/doors/${door.id}`, { front: true }) }, t("arrange.make_front")) : null,
        h("button", { type: "button", class: "danger", onclick: () => removeDoor(door) }, t("arrange.close_this_door"))));
  }

  // The furniture to take: shelved under the tags the owner gives each kind on the model page (lively.md, 55),
  // the most used first; a kind with several is under each, one with none under 其他.
  function shelf() {
    const kinds = Object.values(data().kinds);
    const other = t("arrange.other");
    const under = (k) => (k.tags?.length ? k.tags : [other]);
    const counts = new Map();
    for (const k of kinds) for (const tag of under(k)) counts.set(tag, (counts.get(tag) || 0) + 1);
    const tags = [...counts.keys()].sort((a, b) => (a === other) - (b === other) || counts.get(b) - counts.get(a) || a.localeCompare(b));
    if (!tags.includes(shelfTag)) shelfTag = "";
    const chip = (tag, label) => h("button", { type: "button", class: `chip${tag === shelfTag ? " on" : ""}`,
      onclick: () => { shelfTag = tag; render(); } }, label);
    return h("details", { class: "shelf", open: true },
      h("summary", {}, t("arrange.shelf"), hint(t("arrange.shelf_hint"))),
      h("div", { class: "row-buttons" }, chip("", t("gallery.all")), ...tags.map((tag) => chip(tag, tag))),
      h("div", { class: "shelf-items" }, ...kinds.filter((k) => !shelfTag || under(k).includes(shelfTag)).map((k) => {
        const pic = h("img", { class: "shelf-thumb", alt: "", draggable: "false" });
        thumb(k, data().palettes).then((src) => { if (src) pic.src = src; });
        return h("button", { type: "button", class: `shelf-item${carry?.kind.id === k.id ? " on" : ""}`, "data-kind": k.id,
          title: `${k.name} · ${t("arrange.size_m", { a: k.size[0] / 2, b: k.size[1] / 2 })}${k.mount === "wall" ? t("arrange.on_wall_suffix") : ""}`,
          onclick: () => (carry?.kind.id === k.id ? dropCarry() : takeUp(k)) }, pic, h("span", { class: "shelf-name" }, k.name));
      })));
  }

  // ---- the rooms page: what can be drawn, as cards with a picture of it (lively.md, 56) ----

  // Pictures of each kind of area, seen from above: a room's tiled floor with walls round it, a hallway's floor
  // with walls only along its sides, a garden's grass with a fence.
  const AREA_PICS = {
    room: `<svg viewBox="0 0 80 60" aria-hidden="true"><rect x="2" y="2" width="76" height="56" rx="3" fill="#d8cbb8"/>
      <rect x="7" y="7" width="66" height="46" fill="#fbf8f2"/>
      <path d="M7 18.5h66M7 30h66M7 41.5h66M18 7v46M29 7v46M40 7v46M51 7v46M62 7v46" stroke="#e6ddcf" stroke-width="1"/>
      <rect x="32" y="53" width="16" height="5" fill="#fbf8f2"/></svg>`,
    hall: `<svg viewBox="0 0 80 60" aria-hidden="true"><rect x="24" y="0" width="32" height="60" fill="#d8cbb8"/>
      <rect x="29" y="0" width="22" height="60" fill="#f1ece3"/>
      <path d="M29 10h22M29 20h22M29 30h22M29 40h22M29 50h22M40 0v60" stroke="#e0d6c6" stroke-width="1"/></svg>`,
    garden: `<svg viewBox="0 0 80 60" aria-hidden="true"><rect x="2" y="2" width="76" height="56" rx="3" fill="#9ccc7f"/>
      <rect x="2" y="2" width="76" height="56" rx="3" fill="none" stroke="#b07b4f" stroke-width="3" stroke-dasharray="5 3"/>
      <circle cx="22" cy="20" r="7" fill="#7fb069"/><circle cx="56" cy="38" r="9" fill="#7fb069"/>
      <circle cx="30" cy="42" r="2.5" fill="#f4b860"/><circle cx="50" cy="16" r="2.5" fill="#e8a0b4"/></svg>`,
  };
  const DRAWS = { room: "", hall: "hall", garden: "garden" }; // card -> what it is drawn as

  function roomsAndFloors() {
    const floors = [...data().floors].sort((a, b) => a.level - b.level);
    const top = floors.at(-1);
    const kinds = ["room", "hall", ...(data().purposes?.kinds?.garden ? ["garden"] : [])];
    const cards = kinds.map((id) => {
      const pic = h("span", { class: "arr-area-pic" });
      pic.innerHTML = AREA_PICS[id];
      return h("button", { type: "button", class: "arr-area-card", "data-area": id,
        onclick: () => { setDrawing(true, DRAWS[id]); render(); } },
      pic, h("strong", {}, t(`arrange.area_${id}`)), h("span", { class: "small muted" }, t(`arrange.area_${id}_about`)));
    });
    return h("div", { class: "arr-areas" },
      h("h4", {}, t("arrange.draw_an_area"), hint(t("arrange.draw_an_area_hint"))),
      h("div", { class: "arr-area-cards" }, ...cards),
      h("h4", {}, t("arrange.floors")),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: () => send("POST", "/api/house/floors", {}) }, t("arrange.add_a_floor")),
        top && top.level > 0 ? h("button", { type: "button", class: "danger", onclick: () => send("DELETE", `/api/house/floors/${top.level}`) }, t("arrange.remove_a", { a: top.name })) : null));
  }

  // 留着的小东西: what the family left lying about (belongings.py), where, whose and since when. The owner can take
  // one away; she takes away her own.
  function leftThings() {
    const rows = [];
    for (const [pid, items] of Object.entries(data().left || {})) {
      const pc = piece(pid);
      if (!pc) continue;
      const where = `${room(pc.room)?.name || ""} · ${pc.name || data().kinds[pc.type]?.name || ""}`;
      for (const it of items) {
        const days = Math.floor((Date.now() / 1000 - it.at) / 86400);
        rows.push(h("li", {},
          h("span", { class: "dot", style: `display:inline-block;vertical-align:middle;width:10px;height:10px;background:${it.color}` }), ` ${where}：`,
          t("arrange.a_s_b", { a: it.name || t("arrange.someone_gone"), b: it.what }),
          h("span", { class: "muted" }, ` · ${days ? t("family.care_days_ago", { a: days }) : t("arrange.today")}`), " ",
          h("button", { type: "button", class: "link", onclick: () => send("DELETE", `/api/house/left/${it.id}`) }, t("arrange.clear_it"))));
      }
    }
    if (!rows.length) return null;
    return h("details", { class: "history", open: true }, h("summary", { class: "muted small" }, t("arrange.left_about", { a: rows.length })),
      h("ul", { class: "small" }, ...rows));
  }

  // 在商量的事: a change to a shared room that one of them put to the others (proposals.py), what each said and
  // how it came out. Only to look at: it is between them.
  async function talkedOver() {
    const r = await api("GET", "/api/proposals").catch(() => ({ proposals: [] }));
    if (!r.proposals.length) return null;
    const STATUS = {
      open: t("arrange.talk_open"), agreed: t("arrange.talk_agreed"), objected: t("arrange.talk_objected"),
      done: t("arrange.done"), dropped: t("arrange.talk_lapsed"), lapsed: t("arrange.talk_lapsed"),
    };
    const TONE = { open: "going", agreed: "going", objected: "no", done: "done", dropped: "off", lapsed: "off" };
    return h("div", { class: "wish-list" },
      h("h4", {}, t("arrange.talked_over_title"), hint(t("arrange.talked_over_hint"))),
      h("div", { class: "wish-grid" }, ...r.proposals.map((p) => h("div", { class: `wish-card talk tone-${TONE[p.status] || "off"}`,
        style: p.color ? `--who: ${p.color}` : null },
        h("div", { class: "wish-top" }, h("span", { class: "wish-who" }, p.name || t("arrange.someone_gone")),
          h("span", { class: "wish-badge" }, STATUS[p.status] || p.status)),
        h("div", { class: "wish-what" }, p.what), h("div", { class: "wish-where" }, p.room),
        p.said ? h("div", { class: "wish-why" }, p.said) : null,
        p.result ? h("div", { class: "wish-result" }, p.result) : null))));
  }

  // The button that undoes the latest change, and the list of changes (if any).
  async function history() {
    const r = await api("GET", "/api/house/history").catch(() => ({ changes: [] }));
    const latest = r.changes[0];
    const undo = iconButton("undo", latest ? t("arrange.undo_a", { a: latest.what }) : t("arrange.nothing_to_undo"), async () => {
      try {
        const u = await api("POST", "/api/house/undo");
        say(t("arrange.undone_a", { a: u.undone }));
      } catch (err) { say(err.message, true); }
    });
    undo.disabled = !latest;
    const changes = r.changes.length ? h("details", { class: "history" }, h("summary", { class: "muted small" }, t("arrange.changes_to_the_house")),
      h("ul", { class: "small" }, ...r.changes.slice(0, 20).map((c) => h("li", {}, c.what,
        h("span", { class: "muted" }, ` · ${new Date(c.at * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`))))) : null;
    return { undo, changes };
  }

  // 心愿: what the family would like to have, or changed in the shared rooms. A thing goes into the storage room
  // and she carries it off herself; a change she makes once the owner says yes.
  async function wishes() {
    const r = await api("GET", "/api/wishes").catch(() => ({ wishes: [] }));
    const open = r.wishes.filter((w) => w.status === "open" || w.status === "granting");
    const answered = r.wishes.filter((w) => !open.includes(w)).slice(0, 8);
    if (!r.wishes.length) return h("span");
    const STATUS = { done: t("arrange.done"), failed: t("arrange.didn_t_work"), declined: t("arrange.declined"), stocked: t("arrange.in_storage") };
    const DONE = { done: "done", stocked: "done", failed: "no", declined: "off" }; // the colour of an answered one
    const kinds = Object.values(data().kinds).filter((k) => k.id !== "base/stairs");
    return h("div", { class: "wishes wish-list", "data-waiting": open.length ? String(open.length) : null, "data-any": "1" },
      h("h4", {}, open.length ? t("arrange.wishes_a_waiting_for", { a: open.length }) : t("arrange.wishes"), hint(t("arrange.wish_hint"))),
      ...open.map((w) => {
        const note = h("input", { class: "wish-note", placeholder: t("arrange.something_to_tell_her"), maxlength: 200 });
        const answer = (yes) => async () => {
          try {
            await api("POST", `/api/wishes/${w.id}`, { answer: yes ? "yes" : "no", note: note.value });
            say(yes ? t("arrange.agreed_a_is_working", { a: w.name }) : t("arrange.declined_2"));
          } catch (err) { say(err.message, true); }
          render();
        };
        // What her words most likely mean is picked already; the owner may pick another.
        const thing = h("select", {}, h("option", { value: "" }, t("arrange.pick_a_thing")),
          ...kinds.map((k) => h("option", { value: k.id }, k.name)));
        thing.value = kinds.some((k) => k.id === w.suggest) ? w.suggest : "";
        const stock = async () => {
          const kind = kinds.find((k) => k.id === thing.value);
          if (!kind) return say(t("arrange.pick_a_thing"), true);
          try {
            await api("POST", `/api/wishes/${w.id}`, { answer: "stock", kind: kind.id, note: note.value });
            say(t("arrange.a_is_in_storage_for_b", { a: kind.name, b: w.name }));
          } catch (err) { say(err.message, true); }
          render();
        };
        // She asked for something to read: one of the books in the folder is the answer (it is on the shelf already).
        const volumes = shelfBooks?.books || [];
        const volume = h("select", {}, h("option", { value: "" }, t("books.pick")),
          ...volumes.map((b) => h("option", { value: b.id }, `《${b.title}》`)));
        const give = async () => {
          const book = volumes.find((b) => b.id === volume.value);
          if (!book) return say(t("books.pick"), true);
          try {
            await api("POST", `/api/wishes/${w.id}`, { answer: "book", book: book.id, note: note.value });
            say(t("books.given", { a: book.title, b: w.name }));
          } catch (err) { say(err.message, true); }
          render();
        };
        // A card (lively.md, 57): who, what she wants and why, big enough to read at a glance; the answers as
        // buttons, the pickers for something from storage or a book only when one of those is pressed.
        const more = h("div", { class: "wish-more", hidden: true });
        const showMore = (...nodes) => { fill(more, ...nodes); more.hidden = false; };
        return h("div", { class: `wish-card tone-${w.status === "granting" ? "going" : "waiting"}`, style: `--who: ${w.color}` },
          h("div", { class: "wish-top" }, h("span", { class: "wish-who" }, w.name),
            h("span", { class: "wish-badge" }, w.status === "granting" ? t("arrange.wish_going") : t("arrange.wish_waiting"))),
          h("div", { class: "wish-what" }, w.what),
          w.why ? h("div", { class: "wish-why" }, w.why) : null,
          w.status === "granting" ? h("div", { class: "wish-result" }, t("arrange.you_agreed_she_s"))
            : [h("div", { class: "row-buttons wish-answers" },
              h("button", { type: "button", class: "primary", onclick: answer(true) }, t("arrange.agree")),
              h("button", { type: "button", onclick: () => showMore(h("div", { class: "with-button" }, thing,
                h("button", { type: "button", class: "primary", onclick: stock }, t("arrange.put_in_storage")))) }, t("arrange.wish_from_storage")),
              volumes.length ? h("button", { type: "button", onclick: () => showMore(h("div", { class: "with-button" }, volume,
                h("button", { type: "button", class: "primary", onclick: give }, t("books.give")))) }, t("arrange.wish_a_book")) : null,
              h("button", { type: "button", class: "quiet-danger", onclick: answer(false) }, t("arrange.no"))),
            more, note]);
      }),
      answered.length ? h("details", { class: "wish-answered" }, h("summary", { class: "muted small" }, t("arrange.answered_wishes")),
        h("div", { class: "wish-grid" }, ...answered.map((w) => h("div", { class: `wish-card small-card tone-${DONE[w.status] || "off"}`, style: `--who: ${w.color}` },
          h("div", { class: "wish-top" }, h("span", { class: "wish-who" }, w.name), h("span", { class: "wish-badge" }, STATUS[w.status] || w.status)),
          h("div", { class: "wish-what" }, w.what),
          w.result ? h("div", { class: "wish-result" }, w.result) : null)))) : null);
  }

  // 家里的书 (plugins/books/volumes.py): text files in a folder, each a book the family reads a stretch at a time.
  // Where the folder is, what is in it, and how far each of them has got. Nothing on a home that has no such list.
  let shelfBooks = null; // { root, usual, named, there, books, limits }
  let booksMoving = false; // the owner is naming another place for the folder: { typed, why } once one was refused
  async function books() {
    shelfBooks = await api("GET", "/api/books").catch(() => null);
    if (!shelfBooks) return null;
    const b = shelfBooks, names = new Map((data().people || []).map((p) => [p.id, p.name]));
    const move = async (folder) => {
      try {
        await api("PUT", "/api/books/folder", { folder });
        booksMoving = false;
      } catch (err) {
        booksMoving = { typed: folder, why: err.message };
      }
      render();
    };
    let place;
    if (booksMoving) {
      const path = h("input", { type: "text", value: booksMoving.typed ?? b.root, spellcheck: "false", autocomplete: "off" });
      place = h("div", {}, h("p", { class: "muted small" }, t("books.move_hint")), path,
        h("div", { class: "row-buttons" },
          h("button", { type: "button", class: "primary", onclick: () => move(path.value) }, t("models.save")),
          b.named ? h("button", { type: "button", title: b.usual, onclick: () => move("") }, t("library.usual")) : null,
          h("button", { type: "button", onclick: () => { booksMoving = false; render(); } }, t("people.cancel"))),
        booksMoving.why ? h("p", { class: "small warn" }, booksMoving.why) : null);
    } else {
      place = h("p", { class: "muted small" }, t("books.where", { a: b.root }), " ",
        h("button", { type: "button", class: "link", onclick: () => { booksMoving = {}; render(); } }, t("library.move")));
    }
    const readers = (marks, inParts) => Object.entries(marks).map(([mid, mark]) => mark.done ? t("books.read_done", { a: names.get(mid) || "" })
      : inParts ? t(mark.in_part ? "books.read_to_part" : "books.next_part", { a: names.get(mid) || "", b: mark.part, c: mark.in_part })
        : t("books.read_to", { a: names.get(mid) || "", b: mark.at }));
    // A file is a book of its own; a folder is a book in parts (lively.md, 61): one line that opens to its parts.
    const list = b.books.map((book) => {
      const who = readers(book.readers, book.folder);
      const about = h("span", { class: "muted" }, book.folder ? ` · ${t("books.parts", { a: book.parts.length })}` : "",
        ` · ${t("books.sittings", { a: book.sittings })}`, who.length ? ` · ${who.join("，")}` : "");
      if (!book.folder) return h("li", {}, `《${book.title}》`, about);
      return h("li", {}, h("details", { class: "book-parts" }, h("summary", {}, `《${book.title}》`, about),
        h("ol", {}, ...book.parts.map((part) => {
          const inIt = readers(part.readers, false);
          return h("li", {}, part.title, h("span", { class: "muted" }, ` · ${t("books.sittings", { a: part.sittings })}`,
            inIt.length ? ` · ${inIt.join("，")}` : ""));
        }))));
    });
    return h("details", { class: "history", open: b.books.length ? null : "" },
      h("summary", { class: "muted small" }, t("books.title", { a: b.books.length })),
      place,
      b.there ? null : h("p", { class: "small warn" }, t("library.away")),
      list.length ? h("ul", { class: "small" }, ...list) : h("p", { class: "muted small" }, t("books.empty")));
  }

  // ---- 布局 (lively.md, 108): the house kept under a name and put back, sent as a file, taken in from one ----
  let layoutLook = null; // a file picked to bring in: {file, look} while the owner decides what to do with it
  let layoutTrouble = "";
  const when = (at) => new Date(at * 1000).toLocaleDateString(t("notes.locale"), { month: "numeric", day: "numeric" });
  const download = (href) => { const a = h("a", { href, download: "" }); document.body.append(a); a.click(); a.remove(); };

  async function layoutDo(doing, said) {
    try {
      const r = await doing();
      layoutTrouble = "";
      if (r?.took?.skipped?.length) say(t("layout.skipped", { a: r.took.skipped.length, b: [...new Set(r.took.skipped)].join("、") }));
      else if (said) say(said);
    } catch (e) {
      layoutTrouble = e.message;
    }
    render();
  }

  async function sendLayout(path, file) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/zip" }, body: file });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : t("layout.bad_file"));
    return data;
  }

  async function layoutsPage() {
    const r = await api("GET", "/api/layouts").catch(() => null);
    if (!r) return null; // a home from before layouts: no page for them
    const fileIn = h("input", { type: "file", accept: ".zip,application/zip", hidden: true, onchange: async () => {
      const file = fileIn.files[0];
      fileIn.value = "";
      if (!file) return;
      try {
        layoutLook = { file, look: await sendLayout("/api/layouts/look", file) };
        layoutTrouble = "";
      } catch (e) {
        layoutLook = null;
        layoutTrouble = e.message;
      }
      render();
    } });
    const keep = () => {
      const name = window.prompt(t("layout.name_ask"), t("layout.name_default", { a: when(Date.now() / 1000) }));
      if (name) layoutDo(() => api("POST", "/api/layouts", { name }), t("layout.kept", { a: name }));
    };
    const first = () => {
      if (window.confirm(t("layout.first_sure"))) layoutDo(() => api("POST", "/api/layout/first"), t("layout.first_done"));
    };
    const look = layoutLook && layoutLook.look;
    const preview = look ? h("div", { class: "picked layout-look" },
      h("strong", {}, t("layout.look_title", { a: look.name })),
      h("p", { class: "small" }, t("layout.look_counts", { a: look.rooms, b: look.pieces, c: look.bedrooms, d: look.members })),
      look.unknown.length || look.models_missing.length
        ? h("p", { class: "small warn" }, t("layout.look_unknown", { a: look.unknown.length + look.models_missing.length })) : null,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => {
          if (!window.confirm(t("layout.take_sure", { a: look.name }))) return;
          const { file } = layoutLook;
          layoutLook = null;
          layoutDo(() => sendLayout("/api/layouts/bring?then=take", file), t("layout.took", { a: look.name }));
        } }, t("layout.take_now")),
        h("button", { type: "button", onclick: () => {
          const { file } = layoutLook;
          layoutLook = null;
          layoutDo(() => sendLayout("/api/layouts/bring?then=keep", file), t("layout.kept", { a: look.name }));
        } }, t("layout.keep_it")),
        h("button", { type: "button", onclick: () => { layoutLook = null; render(); } }, t("layout.never_mind")))) : null;
    const row = (x) => h("li", { class: "layout-row" },
      h("div", {}, h("strong", {}, x.name), " ",
        h("span", { class: "muted small" }, t("layout.row_counts", { a: when(x.created), b: x.rooms, c: x.pieces }))),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "small", onclick: () => {
          if (window.confirm(t("layout.take_sure", { a: x.name }))) layoutDo(() => api("POST", `/api/layouts/${x.id}/take`), t("layout.took", { a: x.name }));
        } }, t("layout.take")),
        h("button", { type: "button", class: "small", onclick: () => {
          const name = window.prompt(t("layout.rename_ask"), x.name);
          if (name && name !== x.name) layoutDo(() => api("PATCH", `/api/layouts/${x.id}`, { name }));
        } }, t("layout.rename")),
        h("button", { type: "button", class: "small", onclick: () => download(`/api/layouts/${x.id}/file`) }, t("layout.send")),
        h("button", { type: "button", class: "small", onclick: () => {
          if (window.confirm(t("layout.remove_sure", { a: x.name }))) layoutDo(() => api("DELETE", `/api/layouts/${x.id}`));
        } }, t("layout.remove"))));
    return h("div", { class: "layouts" },
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: keep }, t("layout.keep_now")),
        h("button", { type: "button", onclick: () => download("/api/layout/file") }, t("layout.send_now")),
        fileIn, h("button", { type: "button", onclick: () => fileIn.click() }, t("layout.bring")),
        h("button", { type: "button", onclick: first }, t("layout.first"))),
      layoutTrouble ? h("p", { class: "error small" }, layoutTrouble) : null,
      preview,
      h("h4", {}, t("layout.kept_title"), hint(t("layout.about"))),
      r.layouts.length ? h("ul", { class: "layout-list" }, ...r.layouts.map(row)) : h("p", { class: "muted small" }, t("layout.none")));
  }

  let extra = [];
  let tools = []; // the buttons beside undo
  // The panel is in pages, one shown at a time (lively.md, 51): what was picked stays above them.
  const TABS = ["shelf", "rooms", "wishes", "books", "layouts", "history", "family"];
  const TAB_KEY = "nookling.arrange-tab";
  let tab = "shelf";
  try { if (TABS.includes(localStorage.getItem(TAB_KEY))) tab = localStorage.getItem(TAB_KEY); } catch { /* fine */ }
  // A section that folded open and shut, shown in a page: kept as it is (some are made once, elsewhere), but always
  // open, what it is called a heading that no longer folds it.
  function section(el) {
    if (!(el instanceof HTMLDetailsElement)) return el;
    el.open = true;
    el.classList.add("arr-flat");
    const sum = el.querySelector(":scope > summary");
    if (sum && !sum.dataset.flat) {
      sum.dataset.flat = "1";
      sum.addEventListener("click", (e) => { if (!e.target.closest("button")) e.preventDefault(); });
    }
    return el;
  }
  async function render() {
    if (!view.data) return;
    servers = (await api("GET", "/api/tools").catch(() => null))?.servers || servers;
    if (picked?.kind === "piece" && !piece(picked.id)) picked = null;
    if (picked?.kind === "room" && !room(picked.id)) picked = null;
    if (picked?.kind === "door" && !data().doors.some((d) => d.id === picked.id)) picked = null;
    const pc = picked?.kind === "piece" && piece(picked.id);
    const r = picked?.kind === "room" && room(picked.id);
    const door = picked?.kind === "door" && data().doors.find((d) => d.id === picked.id);
    // While a room is being drawn, that comes first: what to do, how big the box is, and a way out.
    const box = drawing ? h("div", { class: "picked" },
      h("strong", {}, t(drawPurpose === "garden" ? "arrange.drawing_a_garden" : drawPurpose === "hall" ? "arrange.drawing_a_hall" : "arrange.drawing_a_room")), drawInfo,
      h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => { setDrawing(false); render(); } }, t("arrange.stop_drawing"))))
      : pc ? pieceBox(pc) : r ? roomBox(r) : door ? doorBox(door) : null;
    const toRead = await books(); // before the wishes: a wish for something to read is answered with one of these
    const [w, hist, talks] = [await wishes(), await history(), await talkedOver()];
    const kept = tab === "layouts" ? await layoutsPage() : true; // drawn only when looked at
    const waiting = Number(w.dataset.waiting || 0);
    const pages = {
      shelf: [shelf(), leftThings()],
      rooms: [roomsAndFloors()],
      wishes: w.dataset.any || talks ? [w, talks] : [h("p", { class: "muted small" }, t("arrange.no_wishes"))],
      books: toRead ? [toRead] : null, // a home without the books part has no page for them
      layouts: kept ? [kept === true ? null : kept] : null,
      history: [hist.changes || h("p", { class: "muted small" }, t("arrange.nothing_to_undo"))],
      family: extra.length ? extra : null,
    };
    if (!pages[tab]) tab = "shelf";
    const tabs = h("div", { class: "arr-tabs", role: "tablist" }, ...TABS.filter((k) => pages[k]).map((k) =>
      h("button", { type: "button", role: "tab", class: tab === k ? "on" : "", "aria-selected": String(tab === k),
        onclick: () => { tab = k; try { localStorage.setItem(TAB_KEY, k); } catch { /* fine */ } render(); } },
      t(`arrange.tab_${k}`), k === "wishes" && waiting ? h("span", { class: "arr-badge" }, String(waiting)) : null)));
    // Something picked, or an area being drawn: the panel is about that alone (lively.md, 56); the pages come
    // back when it is let go (a right click, Esc, the ×, or a click on the ground).
    const focus = box && h("div", { class: "arr-focus" },
      h("button", { type: "button", class: "arr-unpick", title: t("arrange.unpick"), "aria-label": t("arrange.unpick"), onclick: unpick }, "×"),
      box, h("p", { class: "muted small arr-keys" }, t(drawing ? "arrange.keys_drawing" : "arrange.keys_picked")));
    panel.replaceChildren(...[h("div", { class: "row-buttons" }, ...tools, hist.undo),
      ...(focus ? [focus] : [tabs, h("div", { class: "arr-page" }, ...pages[tab].filter(Boolean).map(section))])].filter(Boolean));
    showMarks();
  }

  return {
    panel,
    // More things for the bottom of the panel (calling the family over, quality).
    extra(nodes) { extra = nodes; },
    tools(nodes) { tools = nodes; },
    setActive(on) {
      if (!on) dropCarry();
      active = on;
      if (!on) { picked = null; doorMode = false; drag = null; view.controls.enabled = true; setDrawing(false); }
      clearMarks();
      if (on) render();
      view.wake();
    },
    refresh() { if (active) render(); },
    // Pick a piece from elsewhere (the model page's "去布置里改").
    pick(id) { picked = { kind: "piece", id }; if (active) render(); },
  };
}
