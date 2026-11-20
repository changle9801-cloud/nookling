// The family in the house: each member as her own rigged model (or a simple figure in her colour), standing,
// sitting on seats, walking from room to room through the doors.
//
// Everyone shares one library of actions (idle, walk, sit, a few gestures), uploaded in batches; a newer batch's
// action takes the place of an older one's with its name (actions.md, 2). Each was made for some body, so each
// member gets them fitted to her own legs: every bone keeps its turning, the hips' path is scaled by her leg
// length, and no other bone is moved or stretched, so her proportions stay hers.

import * as THREE from "three";
import { GLTFLoader } from "./vendor/GLTFLoader.js";

const CELL = 0.5;
const HEIGHT = 1.45; // metres, everyone: Q-version proportions beside KayKit furniture
const CLEAR = 0.12; // her hips this far above the seat's surface
const WALK = 1.1; // metres per second
const RUN = 2.4; // times that, in a hurry: in from the rain (lively.md, 68)
const STRIDE = 0.45; // metres between one footprint and the next
// Walls are drawn inside each room's edge, so a cell along a wall leaves her shoulders in it: the way costs more
// there (and beside furniture), and she keeps to the middle of halls and doorways where there is room.
const BY_WALL = 1.5, BY_FURNITURE = 0.5;
const NEAR_WALL = 0.4; // metres from a wall's line (doorframes too) that count as along it
const OUTSIDE = "outside"; // the ground round the house, as a place to walk
const YARD = 4; // cells of it beyond the outermost rooms: inside the ring of trees
// Which actions play when is the library's "uses" (actions.md, 3): idle, walk, sit, talk, idle_extra, and what
// she does at a piece of furniture (interactions.py: play, call, use), each a list of the actions it plays.
const ONCE = ["talk", "idle_extra", "feed", "beckon", "crouch_down", "crouch_up"]; // played once, then on to what follows
// With the cat (lively.md, 74): what she does down on her heels, and what a thing done once is followed by.
const LOW = ["crouch", "pet", "feed", "tease"];
const FOLLOWS = { feed: "crouch", beckon: "idle" };
const loader = new GLTFLoader();
const rad = (deg) => (deg * Math.PI) / 180;
const isHips = (o) => /Hips$/.test(o.name);

// ---------- the shared actions ----------

let library = null; // { version, clips, uses, complete }: each clip with its hips' rest height (clip.hips)
const batches = new Map(); // file -> its clips, loaded once

async function loadBatch(file) {
  if (!batches.has(file)) {
    batches.set(file, loader.loadAsync(`/api/actions/files/${file}`).then((g) => {
      let hips = null;
      g.scene.traverse((o) => { if (!hips && isHips(o)) hips = o; });
      for (const clip of g.animations) clip.hips = hips ? hips.position.y : 1;
      return g.animations;
    }).catch(() => [])); // a batch that won't load leaves the rest working
  }
  return batches.get(file);
}

export async function loadActions(version) {
  if (!version) return null;
  if (library?.version === version) return library;
  const lib = await (await fetch("/api/actions")).json();
  const byName = new Map(); // oldest batch first, so a newer one's action takes the place of an older one's
  for (const b of lib.batches) for (const clip of await loadBatch(b.file)) byName.set(clip.name, clip);
  const uses = Object.fromEntries(lib.uses.map((u) => [u.id, u.clips]));
  library = { version, clips: [...byName.values()], uses, complete: !lib.missing.length, who: lib.who || {},
    needed: lib.needed || [] };
  return library;
}

function fitClips(lib, hipsName, restHips) {
  return lib.clips.map((clip) => new THREE.AnimationClip(clip.name, clip.duration, clip.tracks.flatMap((t) => {
    const k = restHips / clip.hips;
    const [bone, prop] = t.name.split(".");
    if (prop === "quaternion") return [t];
    if (prop !== "position" || bone !== hipsName) return [];
    const c = t.clone();
    // In place: an action made walking forward (walk, run, some greetings) carries the hips ahead across each
    // cycle and snaps back when it starts over; the house moves her along her way itself. The steady drift
    // across the floor goes; the bob and sway stay.
    const v = c.values, n = c.times.length, span = c.times[n - 1] - c.times[0];
    if (n > 1 && span > 0) {
      const dx = v[3 * (n - 1)] - v[0], dz = v[3 * (n - 1) + 2] - v[2];
      for (let i = 0; i < n; i++) {
        const f = (c.times[i] - c.times[0]) / span;
        v[3 * i] -= dx * f;
        v[3 * i + 2] -= dz * f;
      }
    }
    for (let i = 0; i < v.length; i++) v[i] *= k;
    return [c];
  })));
}

// Whether an action is hers: everyone's unless the owner gave it to some of the family (avatars.set_who).
export function doesIt(lib, clip, id) {
  const ids = lib?.who?.[clip];
  return !ids || ids.includes(id);
}

// What each use plays for her: its actions she has, less those given to others. Standing, walking and sitting
// left with none of hers keep them all, so she is never left frozen.
function herUses(lib, id, has) {
  return Object.fromEntries(Object.entries(lib.uses || {}).map(([u, names]) => {
    const all = names.filter(has), hers = all.filter((n) => doesIt(lib, n, id));
    return [u, hers.length || !(lib.needed || []).includes(u) ? hers : all];
  }));
}

// ---------- walking: A* over the cells of a floor, through doors only ----------

const key = (x, z) => `${x},${z}`;
const turnedSize = ([w, d], turn) => (turn === 90 || turn === 270 ? [d, w] : [w, d]);

export function walkGrid(data, level) {
  const rooms = new Map(), blocked = new Map(), passes = new Set();
  const here = data.rooms.filter((r) => r.at && (r.level ?? 0) === level);
  const byId = new Map(here.map((r) => [r.id, r]));
  for (const r of here) for (let i = 0; i < r.size[0]; i++) for (let j = 0; j < r.size[1]; j++) rooms.set(key(r.at[0] + i, r.at[1] + j), r.id);
  for (const p of data.pieces) {
    const kind = data.kinds[p.type], r = byId.get(p.room);
    if (!kind || !kind.blocks || !r || p.wall) continue;
    const [tw, td] = turnedSize(kind.size, p.turn);
    for (let i = 0; i < tw; i++) for (let j = 0; j < td; j++) blocked.set(key(r.at[0] + p.at[0] + i, r.at[1] + p.at[1] + j), p.id);
  }
  // Downstairs, the ground round the house is walked on too: out of the front door and in at a garden's gate.
  // It is one place (OUTSIDE), a few steps wide all round, and every door to the outside opens onto it.
  if (level === 0 && here.length && data.doors.some((d) => d.outside)) {
    const X0 = Math.min(...here.map((r) => r.at[0])) - YARD, Z0 = Math.min(...here.map((r) => r.at[1])) - YARD;
    const X1 = Math.max(...here.map((r) => r.at[0] + r.size[0])) + YARD, Z1 = Math.max(...here.map((r) => r.at[1] + r.size[1])) + YARD;
    for (let x = X0; x < X1; x++) for (let z = Z0; z < Z1; z++) if (!rooms.has(key(x, z))) rooms.set(key(x, z), OUTSIDE);
  }
  for (const d of data.doors) {
    if ((d.level ?? 0) !== level || d.rooms.length !== (d.outside ? 1 : 2) || (d.outside && level !== 0)) continue;
    const [x, z] = d.at;
    for (let i = 0; i < (d.width ?? 3); i++) {
      const [a, b] = d.line === "z" ? [key(x + i, z - 1), key(x + i, z)] : [key(x - 1, z + i), key(x, z + i)];
      passes.add(`${a}|${b}`).add(`${b}|${a}`);
    }
  }
  // Cells whose middle is near a wall's line: every edge between two cells that can't be crossed is a wall.
  const edges = new Map(); // cell -> the wall edges along it, as [x1, z1, x2, z2] in cells
  for (const [k, r] of rooms) {
    const [x, z] = k.split(",").map(Number);
    for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const n = key(x + dx, z + dz);
      if (rooms.get(n) === r || passes.has(`${k}|${n}`)) continue;
      const e = dx ? [x + (dx > 0 ? 1 : 0), z, x + (dx > 0 ? 1 : 0), z + 1] : [x, z + (dz > 0 ? 1 : 0), x + 1, z + (dz > 0 ? 1 : 0)];
      if (!edges.has(k)) edges.set(k, []);
      edges.get(k).push(e);
    }
  }
  const nearWall = new Set();
  for (const k of rooms.keys()) {
    const [x, z] = k.split(",").map(Number), cx = x + 0.5, cz = z + 0.5;
    search: for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) {
      for (const [x1, z1, x2, z2] of edges.get(key(x + i, z + j)) || []) {
        const vx = x2 - x1, vz = z2 - z1, t = Math.max(0, Math.min(1, ((cx - x1) * vx + (cz - z1) * vz) / (vx * vx + vz * vz)));
        if (Math.hypot(cx - x1 - t * vx, cz - z1 - t * vz) * CELL < NEAR_WALL) { nearWall.add(k); break search; }
      }
    }
  }
  return { rooms, blocked, passes, nearWall };
}

// The points to walk through from one place to another on a floor (metres), or null if there is no way. The
// way is the cheapest, not only the shortest: along walls and furniture costs more (BY_WALL, BY_FURNITURE).
export function walkPath(G, from, to) {
  const cell = (p) => [Math.floor(p.x / CELL + 1e-9), Math.floor(p.z / CELL + 1e-9)];
  const [sx, sz] = cell(from), [gx, gz] = cell(to);
  const start = key(sx, sz), goal = key(gx, gz);
  if (!G.rooms.has(start) || !G.rooms.has(goal)) return null;
  const own = new Set([G.blocked.get(start), G.blocked.get(goal)].filter(Boolean)); // what she gets off or onto
  const open = (k) => G.rooms.has(k) && (!G.blocked.has(k) || own.has(G.blocked.get(k)));
  const cross = (a, b) => G.rooms.get(a) === G.rooms.get(b) || G.passes.has(`${a}|${b}`);
  const h = (x, z) => Math.hypot(x - gx, z - gz);
  const extra = new Map(); // what stepping onto a cell costs on top of the step
  const crowd = (x, z) => {
    const at = key(x, z);
    if (extra.has(at)) return extra.get(at);
    let things = false;
    for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const n = key(x + dx, z + dz);
      if (G.blocked.has(n) && !own.has(G.blocked.get(n))) things = true;
    }
    const c = G.nearWall.has(at) ? BY_WALL : things ? BY_FURNITURE : 0;
    extra.set(at, c);
    return c;
  };
  const cost = new Map([[start, 0]]), came = new Map(), frontier = [[h(sx, sz), sx, sz]], done = new Set();
  let found = false;
  for (let guard = 0; frontier.length && guard < 40000; guard++) {
    let best = 0;
    for (let i = 1; i < frontier.length; i++) if (frontier[i][0] < frontier[best][0]) best = i;
    const [, x, z] = frontier.splice(best, 1)[0];
    const at = key(x, z);
    if (at === goal) { found = true; break; }
    if (done.has(at)) continue;
    done.add(at);
    for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const next = key(x + dx, z + dz);
      if (!open(next) || !cross(at, next)) continue;
      if (dx && dz) { // diagonal: inside one room, not cutting a corner
        const a = key(x + dx, z), b = key(x, z + dz), room = G.rooms.get(at);
        if (!open(a) || !open(b) || G.rooms.get(a) !== room || G.rooms.get(b) !== room || G.rooms.get(next) !== room) continue;
      }
      const c = cost.get(at) + (dx && dz ? Math.SQRT2 : 1) + crowd(x + dx, z + dz);
      if (c < (cost.get(next) ?? Infinity)) {
        cost.set(next, c);
        came.set(next, at);
        frontier.push([c + h(x + dx, z + dz), x + dx, z + dz]);
      }
    }
  }
  if (!found) return null;
  const cells = [];
  for (let k = goal; k !== start; k = came.get(k)) cells.unshift(k.split(",").map(Number));
  const pts = []; // cell centres where the way turns
  for (let i = 0; i < cells.length - 1; i++) {
    const [x, z] = cells[i], prev = i ? cells[i - 1] : [sx, sz], next = cells[i + 1];
    if (x - prev[0] !== next[0] - x || z - prev[1] !== next[1] - z) pts.push({ x: (x + 0.5) * CELL, z: (z + 0.5) * CELL });
  }
  pts.push({ x: to.x, z: to.z });
  return pts;
}

// ---------- a member ----------

export class Figure {
  constructor(person) {
    this.id = person.id;
    this.person = person;
    this.root = new THREE.Group();
    this.body = null; // her model, or the simple figure
    this.mixer = null;
    this.actions = {};
    this.current = null;
    this.path = [];
    this.place = null; // where she is going to or is: an entry of the house's "where"
    this.level = 0;
  }

  // Her own model with the shared actions, or (no model, or no actions to move it) the simple figure.
  async load(lib) {
    const p = this.person;
    let body = null;
    if (p.avatar && lib) {
      try {
        body = (await loader.loadAsync(p.url || `/api/members/${p.id}/avatar?v=${p.avatar}`)).scene; // url: a model of the library
      } catch {
        body = null;
      }
    }
    this.root.clear();
    if (body) {
      body.traverse((o) => {
        if (o.isMesh) {
          o.castShadow = true;
          o.receiveShadow = true;
          o.frustumCulled = false; // a skinned mesh's bounds don't follow its pose
        }
      });
      const size = new THREE.Box3().setFromObject(body).getSize(new THREE.Vector3());
      body.scale.setScalar(HEIGHT / (size.y || 1));
      let hips = null;
      body.traverse((o) => { if (!hips && isHips(o)) hips = o; });
      this.hips = hips;
      this.mixer = new THREE.AnimationMixer(body);
      for (const clip of fitClips(lib, hips.name, hips.position.y)) this.actions[clip.name] = this.mixer.clipAction(clip);
      this.uses = herUses(lib, p.id, (n) => this.actions[n]);
      this.mixer.addEventListener("finished", () => this.settle());
      this.root.add(body);
      this.measureSit();
    } else {
      body = simpleFigure(p.color);
      this.simple = body;
      this.root.add(body);
    }
    this.body = body;
  }

  // Where her hips are, against her feet, when she sits.
  measureSit() {
    const a = this.actions[this.uses?.sit?.[0]];
    if (!a) return;
    const keep = [this.root.position.clone(), this.root.rotation.y, this.root.parent];
    this.root.removeFromParent();
    this.root.position.set(0, 0, 0);
    this.root.rotation.y = 0;
    a.reset().play();
    this.mixer.update(0);
    this.root.updateMatrixWorld(true);
    this.sitHips = this.hips.getWorldPosition(new THREE.Vector3());
    a.stop();
    this.root.position.copy(keep[0]);
    this.root.rotation.y = keep[1];
    keep[2]?.add(this.root);
  }

  // One action by its name (standing, if she has no such action). ``once``: played through once, then she is
  // back to what her place says (settle); else over and over.
  // Once or over and over goes by what it is played for, not by which action it is: the same action may be one
  // of those she does once when she has stood a while, and what she does standing at the fridge. Marked once
  // by its name, it ran through a single time at the fridge, ended, was asked for again, was already "the one
  // playing", and she was left as her model was made: arms out, nothing moving.
  play(name, fade = 0.3, once = false) {
    if (this.simple) { this.pose = name; return; }
    const found = this.actions[name];
    const next = found || this.actions[this.uses?.idle?.[0]];
    if (!next) return;
    const loop = once && found ? THREE.LoopOnce : THREE.LoopRepeat;
    if (next === this.current && next.loop === loop && next.isRunning()) return;
    next.setLoop(loop, Infinity);
    next.clampWhenFinished = false;
    if (this.current && this.current !== next) this.current.fadeOut(fade);
    next.reset().fadeIn(fade).play();
    this.current = next;
  }

  // What a use plays: its action, or one of its actions at random. Whether it had any.
  playUse(use, fade = 0.3) {
    if (this.simple) {
      if (["idle", "walk", "sit"].includes(use)) this.pose = use;
      return true;
    }
    const names = this.uses?.[use] || [];
    if (!names.length) return false;
    this.play(names[Math.floor(Math.random() * names.length)], fade, ONCE.includes(use));
    return true;
  }

  // Back to what her place says: doing something at the furniture, sitting, or standing about.
  // What she does on her heels (by the cat) she gets down for first and up from after, where her actions have
  // those; what is done once (putting food down, calling it over) is done once for that place, and then she
  // is as what follows it says.
  settle() {
    let doing = this.place?.does;
    if (this.simple || !this.uses?.[doing]?.length) doing = "";
    const key = `${this.place?.since}|${doing}`;
    if (doing && FOLLOWS[doing] && this.didOnce === key) doing = this.uses?.[FOLLOWS[doing]]?.length ? FOLLOWS[doing] : "";
    const low = LOW.includes(doing);
    if (low !== Boolean(this.low) && !this.simple) {
      this.low = low;
      if (this.playUse(low ? "crouch_down" : "crouch_up", 0.2)) return; // then here again, when that has played
    }
    if (doing) {
      if (FOLLOWS[doing]) this.didOnce = key;
      return this.playUse(doing);
    }
    this.playUse(this.place?.pose === "sit" || this.place?.pose === "lie" ? "sit" : "idle");
  }

  // Where her feet will be at a place (metres, on its floor): on her spot standing; in front of the seat by as
  // much as sitting moves her hips back; at the foot of the bed lying down. She walks there, so sitting down or
  // lying down doesn't move her across the floor.
  // ``view``: where a piece's model was moved clear of a wall, she goes to it there (house3d clearWalls).
  feetAt(w, view) {
    const turn = rad(-(w.face || 0));
    const [nx, nz] = w.piece && view?.nudgeOf ? view.nudgeOf(w.piece) : [0, 0];
    const at = [w.at[0] + nx, w.at[1] + nz];
    if (w.pose === "lie") {
      const toFeet = new THREE.Vector3(0, 0, HEIGHT / 2).applyAxisAngle(new THREE.Vector3(0, 1, 0), turn);
      return { x: at[0] + toFeet.x, z: at[1] + toFeet.z };
    }
    if (w.piece && this.sitHips) {
      const back = new THREE.Vector3(this.sitHips.x, 0, this.sitHips.z).applyAxisAngle(new THREE.Vector3(0, 1, 0), turn);
      return { x: at[0] - back.x, z: at[1] - back.z };
    }
    return { x: at[0], z: at[1] };
  }

  // Put her on her place at once: on her seat, lying in bed, or standing on her spot.
  arrive(view) {
    const w = this.place;
    if (!w || !w.at) return;
    this.path = [];
    this.root.rotation.set(0, rad(-(w.face || 0)), 0, "YXZ");
    if (w.pose === "lie") {
      // On her back on the bed, head to the headboard: tipped back a quarter turn, her middle on the spot.
      const [x, y, z] = view.seatPoint(w.piece, w.at);
      this.root.rotation.x = -Math.PI / 2;
      const toFeet = new THREE.Vector3(0, 0, HEIGHT / 2).applyAxisAngle(new THREE.Vector3(0, 1, 0), this.root.rotation.y);
      this.root.position.set(x + toFeet.x, y + 0.04, z + toFeet.z);
      this.playUse("idle");
      return;
    }
    if (w.piece) {
      const [x, y, z] = view.seatPoint(w.piece, w.at);
      if (this.sitHips) {
        const back = new THREE.Vector3(this.sitHips.x, 0, this.sitHips.z).applyAxisAngle(new THREE.Vector3(0, 1, 0), this.root.rotation.y);
        this.root.position.set(x - back.x, y + CLEAR - this.sitHips.y, z - back.z);
      } else {
        this.root.position.set(x, y - 0.32, z);
      }
    } else {
      this.root.position.set(w.at[0], 0, w.at[1]);
    }
    this.settle();
  }

  // Walk to her new place along the floor's cells, then sit or stand there.
  // ``hurry``: she runs there, with the running action if there is one.
  goTo(view, place, grid, hurry = false) {
    this.place = place;
    const from = { x: this.root.position.x, z: this.root.position.z };
    const feet = this.feetAt(place, view);
    // To where her feet go; if that can't be reached (just outside the room, say), to the spot itself.
    const pts = grid ? walkPath(grid, from, feet) || walkPath(grid, from, { x: place.at[0], z: place.at[1] }) : null;
    if (!pts || pts.length < 1 || Math.hypot(from.x - feet.x, from.z - feet.z) < 0.05) {
      this.arrive(view);
      return;
    }
    this.root.position.y = 0; // off the seat, out of bed
    this.low = false; // up off her heels: she is on her way
    this.root.rotation.x = 0;
    this.path = pts;
    this.view = view;
    this.hurry = Boolean(hurry);
    if (this.simple || !(this.hurry && this.playUse("run", 0.2))) this.playUse("walk", 0.2);
  }

  talk() {
    if (this.path.length || this.place?.pose !== "stand") return;
    if (this.simple) { this.hop = 0.6; return; }
    this.playUse("talk", 0.2);
  }

  update(dt, t) {
    if (this.path.length) {
      const next = this.path[0], p = this.root.position;
      const dx = next.x - p.x, dz = next.z - p.z, dist = Math.hypot(dx, dz), step = WALK * (this.hurry ? RUN : 1) * dt;
      // In snow, on open ground, she leaves a footprint every stride, left and right in turn.
      this.strode = (this.strode || 0) + Math.min(dist, step);
      if (this.strode >= STRIDE) {
        this.strode = 0;
        this.foot = this.foot === 1 ? -1 : 1;
        this.view?.footprint?.(this.root.parent, p.x, p.z, this.root.rotation.y, this.foot);
      }
      const want = Math.atan2(dx, dz);
      let turn = want - this.root.rotation.y;
      turn = Math.atan2(Math.sin(turn), Math.cos(turn));
      this.root.rotation.y += turn * Math.min(1, dt * 10);
      if (dist <= step) {
        p.x = next.x;
        p.z = next.z;
        this.path.shift();
        if (!this.path.length) {
          this.hurry = false;
          this.arrive(this.view);
        }
      } else {
        p.x += (dx / dist) * step;
        p.z += (dz / dist) * step;
      }
    } else if (!this.simple && this.current && this.current === this.actions[this.uses?.idle?.[0]] && Math.random() < dt / 14) {
      this.playUse("idle_extra", 0.4);
    }
    if (this.mixer) this.mixer.update(dt);
    if (this.simple) animateSimple(this, dt, t);
  }

  // The point above her head, for her name tag.
  head() {
    const v = new THREE.Vector3();
    this.root.getWorldPosition(v);
    const still = !this.path.length;
    // What she carries rides above her head (house3d.js): her name and what she says go above that.
    v.y += this.carrying || (still && this.place?.pose === "lie" ? 0.45 : still && this.place?.pose === "sit" ? HEIGHT * 0.78 : HEIGHT + 0.12);
    return v;
  }
}

// ---------- the simple figure: a round body in her colour, a head, two dots for eyes ----------

function simpleFigure(color) {
  const g = new THREE.Group();
  const cloth = new THREE.MeshStandardMaterial({ color, roughness: 0.8 });
  const skin = new THREE.MeshStandardMaterial({ color: "#f3d7bf", roughness: 0.8 });
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.2, 0.32, 6, 14), cloth);
  body.position.y = 0.42;
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.27, 20, 16), skin);
  head.position.y = 1.0;
  const hair = new THREE.Mesh(new THREE.SphereGeometry(0.285, 20, 16, 0, Math.PI * 2, 0, Math.PI * 0.55), cloth);
  hair.position.y = 1.02;
  hair.rotation.x = -0.25;
  const eye = new THREE.MeshBasicMaterial({ color: "#3b322c" });
  for (const side of [-1, 1]) {
    const e = new THREE.Mesh(new THREE.SphereGeometry(0.03, 8, 6), eye);
    e.position.set(side * 0.09, 0.98, 0.25);
    g.add(e);
  }
  for (const m of [body, head, hair]) { m.castShadow = true; m.receiveShadow = true; }
  g.add(body, head, hair);
  g.scale.setScalar(HEIGHT / 1.3);
  g.userData.body = body;
  return g;
}

function animateSimple(f, dt, t) {
  const g = f.simple;
  const walking = f.path.length > 0;
  f.hop = Math.max(0, (f.hop || 0) - dt);
  const bob = walking ? Math.abs(Math.sin(t * 9)) * 0.06 : Math.sin(t * 2) * 0.012 + Math.sin(f.hop * 10) * f.hop * 0.15;
  g.position.y = bob;
  g.rotation.z = walking ? Math.sin(t * 9) * 0.06 : 0;
}
