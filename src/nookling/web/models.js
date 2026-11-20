// 模型管理 (models.md, pages.md): a full-page layer over the house. 家具 is a gallery (pages.md, 3): every kind
// of furniture as a card with its picture, filters on the left, and the one picked opened on the right, in 3D
// with its settings: what it lets someone do, where people sit or lie on it (drag the marks), where on a frame
// its picture goes (drag the box, lively.md 54), and for the owner's own (uploaded) ones, their name, category,
// scale and whether they stand on the floor or hang on a wall; the tools it can carry, and which pieces have
// them on. 人物 (figures.py): the family's models as cards, a new one brought in from a .glb, the one picked in 3D
// with the shared actions and whose it is, a switch for each of the family. 动作: an action says who in the family
// does it, a switch each, and shows it on each of them in turn. The tool sources themselves are in 扩展.

import * as THREE from "./vendor/three.module.min.js";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { cover } from "/static/cards.js";
import { gallery, smallAdd, smallCard, toggle } from "/static/gallery.js";
import { fitPicture, modelPiece, paletteMaterial, PICTURE_AREA, pictureSpot, shapePiece } from "/static/house3d.js";
import { furnitureWords, t } from "/static/i18n.js";
import { doesIt, Figure, loadActions } from "/static/people.js";
import { memberFace, thumb } from "/static/thumbs.js";
import { api, field, h, hint, iconButton, problem } from "/static/ui.js";
import { withZipsOpened } from "/static/unzip.js";

const CELL = 0.5;
const rad = (deg) => (deg * Math.PI) / 180;
const MARK = { sit: "#3b82f6", lie: "#22c55e", stand: "#f59e0b" };
const MARK_Y = { sit: 0.45, lie: 0.5 };
// Signs for what furniture is and what it lets someone do: the words are in the hover, in the owner's language.
const CATEGORY_ICONS = { seat: "🪑", sofa: "🛋️", bed: "🛏️", table: "🍽️", desk: "✏️", computer: "💻", cabinet: "🗄️",
  shelf: "📚", kitchen: "🍳", tv: "📺", lamp: "💡", plant: "🪴", rug: "🟫", wall: "🪝", frame: "🖼️", decor: "🏺", stairs: "🪜" };
const CAN_ICONS = { sit: "🪑", lie: "🛏️", use: "✋", watch: "📺", play: "🎮", call: "📞", write: "✏️" };
const AREA_KEYS = ["x0", "y0", "x1", "y1", "depth", "fit"];
const AREA_MIN = 0.05; // of the front, across and up (house.PICTURE_MIN)
const MOUNTS = ["floor", "wall", "either"];

// A picture to show in a frame's area while it is set: a little landscape, wider than tall, so whether it fills
// the area or shows whole can be seen.
let sample = null;
function samplePicture() {
  if (sample) return sample;
  const c = document.createElement("canvas");
  c.width = 320;
  c.height = 220;
  const g = c.getContext("2d");
  const sky = g.createLinearGradient(0, 0, 0, 220);
  sky.addColorStop(0, "#8ec5e8");
  sky.addColorStop(1, "#f6e7c8");
  g.fillStyle = sky;
  g.fillRect(0, 0, 320, 220);
  g.fillStyle = "#f4b860";
  g.beginPath();
  g.arc(240, 62, 26, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#7cb867";
  g.beginPath();
  g.ellipse(80, 220, 170, 80, 0, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#5c9a52";
  g.beginPath();
  g.ellipse(260, 230, 140, 70, 0, 0, Math.PI * 2);
  g.fill();
  sample = new THREE.CanvasTexture(c);
  sample.colorSpace = THREE.SRGBColorSpace;
  return sample;
}

// One row of a list of switches (2026-11-10): its picture (a tool's, cards.js; or a sign, or her face), its name
// and a line about it, and on the far right the switch the 扩展 cards have. Off, it is paler.
function rowCard({ art = null, sign = "", face = null, name, about = "", tag = "", on, label = "", onchange }) {
  const pic = face || (sign ? h("div", { class: "card-cover mp-row-sign", "aria-hidden": "true" }, sign) : cover(art, name));
  pic.classList.add("mp-row-pic");
  return h("div", { class: `mp-row${on ? "" : " off"}` }, pic,
    h("div", { class: "mp-row-text" },
      h("strong", { class: "mp-row-name" }, name, tag ? h("span", { class: "tag" }, tag) : null),
      about ? h("span", { class: "small muted mp-row-about", title: about }, about) : null),
    toggle({ on, label: label || t("ext.switch", { name }), onchange }));
}

// Like replaceChildren, but leaving out what is not there (null, false) and flattening lists.
function fill(el, ...items) {
  el.replaceChildren(...items.flat().filter(Boolean));
}

async function upload(method, path, file) {
  const res = await fetch(path, { method, headers: { "Content-Type": "model/gltf-binary" }, body: file });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(problem(data.detail));
  return data;
}

// family(): the members as the page knows them (with their model's version); refreshFamily(): load them again;
// changed(): tell the house. A new model or actions file reaches the house by itself (the "people" event).
export function modelPage({ family, refreshFamily = async () => {}, changed = () => {} }) {
  const side = h("div", { class: "mp-side" });
  const stage = h("div", { class: "mp-stage" });
  const viewNote = h("div", { class: "mp-hint small muted" });
  const tabs = { furniture: h("button", { type: "button" }, t("models.tab.furniture")),
    people: h("button", { type: "button" }, t("models.tab.people")),
    actions: h("button", { type: "button" }, t("people.group.actions")),
    library: h("button", { type: "button" }, t("models.tab.library")),
    plants: h("button", { type: "button" }, t("models.tab.plants")) };
  let peopleShown = "people"; // who is on the wall of that gallery: the family's models, or the shared actions
  // The 3D and the settings, on the right side of whichever gallery has something open.
  const whoBar = h("div", { class: "mp-whobar" }); // an action's: the ones who do it, to see it on each
  const view = h("div", { class: "mp-view" }, stage, whoBar, viewNote);
  const drawerBox = h("div", { class: "mp-kind" });
  // Files chosen (lively.md, 109): one goes the way it always did; many, or a .zip of them, go together.
  async function chosenFiles(input, one, many) {
    const picked = [...input.files];
    input.value = "";
    let files;
    try {
      files = await withZipsOpened(picked);
    } catch {
      alert(t("models.zip_unreadable"));
      return;
    }
    if (!files.length) {
      if (picked.length) alert(t("models.zip_empty"));
      return;
    }
    if (files.length === 1) one(files[0]);
    else many(files);
  }
  const fileIn = h("input", { type: "file", accept: ".glb,.zip,model/gltf-binary,application/zip", multiple: true, hidden: true,
    onchange: () => chosenFiles(fileIn, newKind, newKinds) });
  const gal = gallery({
    filters: false, // every model, nothing else (2026-11-09)
    card: kindCard,
    open: (it) => {
      drawerBox.replaceChildren(view, side);
      whoBar.replaceChildren();
      showKind(it.id);
      return drawerBox;
    },
    add: { label: t("models.upload"), icon: "＋", onclick: () => fileIn.click() },
  });
  const galBox = h("div", { class: "mp-gallery" }, gal.el, fileIn);
  // 人物 (pages.md, 4): the members, the shared actions, and the library they are kept in.
  const actionsIn = h("input", { type: "file", accept: ".glb,.zip,model/gltf-binary,application/zip", multiple: true, hidden: true,
    onchange: () => chosenFiles(actionsIn, addActions, addManyActions) });
  // 人物 is the family's models (figures.py, 2026-11-11): each one comes in here, then is given to someone.
  const figIn = h("input", { type: "file", accept: ".glb,.zip,model/gltf-binary,application/zip", multiple: true, hidden: true,
    onchange: () => chosenFiles(figIn, newFigure, newFigures) });
  const peopleGal = gallery({
    filters: false,
    wall: (it) => (peopleShown === "actions" ? !it.fig : Boolean(it.fig)),
    card: personCard,
    open: (it) => {
      drawerBox.replaceChildren(view, side);
      whoBar.replaceChildren();
      if (it.fig) showFigure(it.fig);
      else if (it.library) showActions();
      else showClip(it.clip);
      return drawerBox;
    },
    add: () => (peopleShown === "actions" ? { label: t("people.add_actions"), icon: "＋", onclick: () => actionsIn.click() }
      : { label: t("figures.add"), icon: "＋", onclick: () => figIn.click() }),
  });
  const peopleBox = h("div", { class: "mp-gallery", hidden: true }, peopleGal.el, actionsIn, figIn);
  // 模型库 (library.py): what is unpacked in the home's models folder, made furniture with a press.
  const libBox = h("div", { class: "mp-library", hidden: true });
  // 植物 (plugins/plants/own.py): plants the owner makes from those models, a model and a line for each stage.
  const plantBox = h("div", { class: "mp-library mp-plants", hidden: true });
  const layer = h("div", { class: "model-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("models.title")),
      h("div", { class: "mp-tabs" }, tabs.furniture, tabs.people, tabs.actions, tabs.library, tabs.plants),
      h("button", { type: "button", class: "mp-close", onclick: () => close() }, t("gallery.close"))),
    galBox, peopleBox, libBox, plantBox);
  document.body.append(layer);

  // ---- the 3D preview ----
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  stage.append(renderer.domElement);
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight("#fff8ee", "#b9a58c", 1.6));
  const sun = new THREE.DirectionalLight("#ffffff", 1.4);
  sun.position.set(3, 6, 4);
  sun.castShadow = true;
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.05, 100);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  const shown = new THREE.Group();
  const marks = new THREE.Group();
  scene.add(shown, marks);
  const clock = new THREE.Clock();
  let figure = null;
  let running = false;

  function resize() {
    const { clientWidth: w, clientHeight: hgt } = stage;
    if (!w || !hgt) return;
    renderer.setSize(w, hgt, false);
    camera.aspect = w / hgt;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(stage);

  function frame() {
    if (!running) return;
    requestAnimationFrame(frame);
    const dt = clock.getDelta();
    figure?.mixer?.update(dt);
    controls.update();
    renderer.render(scene, camera);
  }

  function look(width, height, depth) {
    const r = Math.max(width, height, depth, 0.6);
    camera.position.set(r * 1.4, r * 1.2 + height / 2, r * 1.8);
    controls.target.set(0, height / 2, 0);
    controls.update();
  }

  // ---- what is loaded ----
  let data = null; // /api/interactions
  let servers = []; // the tool sources (/api/tools)
  let picked = null; // a kind id, or "fig:<id>", "clip:<name>", or "actions"
  let uses = []; // the picked kind's marks being edited
  let selected = -1;
  let area = null; // a frame's picture area being edited (house3d PICTURE_AREA), or null
  let face = null; // the picked frame's bounds, in the preview
  let areaDrag = null; // what of the area is being dragged: "move" or a corner ("x0,y1"), and from where

  async function load() {
    [data, { servers }] = await Promise.all([api("GET", "/api/interactions"), api("GET", "/api/tools")]);
    furnitureWords(data.kinds); // the built-in furniture named in the owner's language
  }

  // ---- furniture ----

  function kindOf(id) {
    return data.kinds.find((k) => k.id === id);
  }

  function kindItems() {
    return data.kinds.map((k) => ({ id: k.id, name: k.name, groups: [k.category], kind: k }));
  }

  function furnitureList() {
    gal.show(kindItems());
  }

  // A kind's card: its picture (drawn the first time, pages.md, 2), its name, and signs for what it lets someone
  // do, whether it can carry tools, and whether it is the owner's own.
  function kindCard(it) {
    const k = it.kind;
    const pic = h("img", { class: "gal-thumb", alt: "", draggable: "false" });
    thumb(k, data.palettes).then((src) => { if (src) pic.src = src; });
    const signs = [
      ...k.interactions.map((i) => h("span", { title: t(`interaction.${i}`) }, CAN_ICONS[i] || "•")),
      k.tools.length ? h("span", { title: t("models.flag.tools") }, "🔧") : null,
      k.own ? h("span", { title: t("models.flag.own") }, "★") : null,
    ].filter(Boolean);
    return h("div", { title: `${k.name} · ${t(`category.${k.category}`)}` }, pic,
      h("span", { class: "gal-name" }, k.name),
      signs.length ? h("span", { class: "mp-signs", "aria-hidden": "true" }, ...signs) : null);
  }

  async function drawKind(k) {
    shown.clear();
    marks.clear();
    figure = null;
    const [w, d] = k.size;
    const W = w * CELL, D = d * CELL;
    const grid = new THREE.Group();
    for (let i = 0; i <= w; i++) grid.add(line([-W / 2 + i * CELL, 0.002, -D / 2], [-W / 2 + i * CELL, 0.002, D / 2]));
    for (let j = 0; j <= d; j++) grid.add(line([-W / 2, 0.002, -D / 2 + j * CELL], [W / 2, 0.002, -D / 2 + j * CELL]));
    shown.add(grid);
    const body = k.model
      ? await modelPiece(k, paletteMaterial("base", data.palettes), k.mount === "wall").catch(() => null)
      : shapePiece(k, {});
    if (body) shown.add(body);
    if (picked !== k.id) return; // another was picked while this one came
    face = body && k.category === "frame" ? new THREE.Box3().setFromObject(body) : null;
    look(W, k.height, D);
    if (face && area) frontView();
    drawMarks(k);
    if (face && area) {
      viewNote.textContent = t("models.picture_view");
      sideKind(k); // its area can be set now the model is here
    }
  }

  // Straight at a frame's front, near enough for its picture area to be dragged.
  function frontView() {
    if (!face) return;
    const c = face.getCenter(new THREE.Vector3()), s = face.getSize(new THREE.Vector3());
    camera.position.set(c.x, c.y, face.max.z + Math.max(s.x, s.y, 0.3) * 2.2);
    controls.target.copy(c);
    controls.update();
  }

  // A frame's picture area: the sample picture as it would sit there, a line round the area, and a handle at
  // each corner. Pressing inside it moves it; a corner changes its size.
  function drawArea(k) {
    if (!area || !face || k.category !== "frame") return;
    const spot = pictureSpot(face, area);
    const tex = samplePicture();
    const pic = new THREE.Mesh(new THREE.PlaneGeometry(spot.w, spot.tall), new THREE.MeshBasicMaterial({ map: tex }));
    fitPicture(pic, tex, spot);
    pic.position.set(spot.x, spot.y, spot.z);
    const grip = new THREE.Mesh(new THREE.PlaneGeometry(spot.w, spot.tall),
      new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }));
    grip.position.set(spot.x, spot.y, spot.z + 0.001);
    grip.userData.areaPart = "move";
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(spot.w, spot.tall)),
      new THREE.LineBasicMaterial({ color: "#f59e0b" }));
    edge.position.set(spot.x, spot.y, spot.z + 0.002);
    marks.add(pic, grip, edge);
    const size = face.getSize(new THREE.Vector3());
    const r = Math.max(0.012, Math.min(size.x, size.y) * 0.035);
    for (const xk of ["x0", "x1"]) {
      for (const yk of ["y0", "y1"]) {
        const ball = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), new THREE.MeshBasicMaterial({ color: "#f59e0b" }));
        ball.position.set(spot.x + (xk === "x0" ? -spot.w : spot.w) / 2, spot.y + (yk === "y0" ? -spot.tall : spot.tall) / 2, spot.z + 0.004);
        ball.userData.areaPart = `${xk},${yk}`;
        marks.add(ball);
      }
    }
  }

  // Where the pointer is on the area's plane, as parts of the frame's front.
  const areaPlane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
  function onFront(e) {
    ray.setFromCamera(pointer(e), camera);
    areaPlane.constant = -pictureSpot(face, area).z;
    const at = ray.ray.intersectPlane(areaPlane, new THREE.Vector3());
    if (!at) return null;
    return [(at.x - face.min.x) / (face.max.x - face.min.x), (at.y - face.min.y) / (face.max.y - face.min.y)];
  }
  const round3 = (v) => Math.round(v * 1000) / 1000;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  function line(a, b) {
    const g = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...a), new THREE.Vector3(...b)]);
    return new THREE.Line(g, new THREE.LineBasicMaterial({ color: "#c9b8a3" }));
  }

  // A mark: a disc where she sits or lies, an arrow the way she faces; the selected one is bigger.
  function drawMarks(k) {
    marks.clear();
    const [w, d] = k.size;
    uses.forEach((u, i) => {
      const g = new THREE.Group();
      const big = i === selected ? 1.4 : 1;
      const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.14 * big, 0.14 * big, 0.04, 24),
        new THREE.MeshStandardMaterial({ color: MARK[u.pose], transparent: true, opacity: 0.85 }));
      const arrow = new THREE.Mesh(new THREE.ConeGeometry(0.07 * big, 0.18 * big, 12),
        new THREE.MeshStandardMaterial({ color: MARK[u.pose] }));
      arrow.rotation.x = Math.PI / 2;
      arrow.position.z = 0.22 * big;
      g.add(disc, arrow);
      g.position.set((u.at[0] - w / 2) * CELL, MARK_Y[u.pose], (u.at[1] - d / 2) * CELL);
      g.rotation.y = rad(-(u.face || 0));
      g.userData.index = i;
      disc.userData.index = i;
      arrow.userData.index = i;
      marks.add(g);
    });
    drawArea(k);
    if (k.interactions.some((i) => i === "use" || i === "watch")) {
      const s = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.02, 24),
        new THREE.MeshStandardMaterial({ color: MARK.stand, transparent: true, opacity: 0.6 }));
      s.position.set(0, 0.01, (d / 2) * CELL + 0.35);
      marks.add(s);
    }
  }

  // Dragging a mark across its footprint.
  const ray = new THREE.Raycaster();
  const floor = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0); // at the mark's height while dragging it
  const grab = new THREE.Vector3(); // from where the pointer hit to the mark's middle
  let dragging = false;
  function pointer(e) {
    const r = renderer.domElement.getBoundingClientRect();
    return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  }
  renderer.domElement.addEventListener("pointerdown", (e) => {
    const k = kindOf(picked);
    if (!k || !area || !face) return;
    ray.setFromCamera(pointer(e), camera);
    const hit = ray.intersectObjects(marks.children, true).find((x) => x.object.userData.areaPart);
    const at = hit && onFront(e);
    if (!at) return;
    areaDrag = { part: hit.object.userData.areaPart, at, from: { ...area } };
    controls.enabled = false;
  });
  renderer.domElement.addEventListener("pointermove", (e) => {
    const k = kindOf(picked);
    if (!areaDrag || !k) return;
    const at = onFront(e);
    if (!at) return;
    const f = areaDrag.from;
    if (areaDrag.part === "move") {
      const dx = clamp(at[0] - areaDrag.at[0], -f.x0, 1 - f.x1), dy = clamp(at[1] - areaDrag.at[1], -f.y0, 1 - f.y1);
      Object.assign(area, { x0: round3(f.x0 + dx), x1: round3(f.x1 + dx), y0: round3(f.y0 + dy), y1: round3(f.y1 + dy) });
    } else {
      const [xk, yk] = areaDrag.part.split(",");
      area[xk] = round3(xk === "x0" ? clamp(at[0], 0, area.x1 - AREA_MIN) : clamp(at[0], area.x0 + AREA_MIN, 1));
      area[yk] = round3(yk === "y0" ? clamp(at[1], 0, area.y1 - AREA_MIN) : clamp(at[1], area.y0 + AREA_MIN, 1));
    }
    drawMarks(k);
  });
  addEventListener("pointerup", () => {
    if (!areaDrag) return;
    areaDrag = null;
    controls.enabled = true;
    const k = kindOf(picked);
    if (k) sideKind(k);
  });
  renderer.domElement.addEventListener("pointerdown", (e) => {
    const k = kindOf(picked);
    if (!k || areaDrag) return;
    ray.setFromCamera(pointer(e), camera);
    const hit = ray.intersectObjects(marks.children, true).find((x) => x.object.userData.index !== undefined);
    if (!hit) return;
    selected = hit.object.userData.index;
    const [w, d] = k.size;
    const u = uses[selected];
    floor.constant = -MARK_Y[u.pose];
    const at = ray.ray.intersectPlane(floor, new THREE.Vector3());
    if (at) grab.set((u.at[0] - w / 2) * CELL - at.x, 0, (u.at[1] - d / 2) * CELL - at.z);
    dragging = true;
    controls.enabled = false;
    drawMarks(k);
    sideKind(k);
  });
  renderer.domElement.addEventListener("pointermove", (e) => {
    const k = kindOf(picked);
    if (!dragging || !k) return;
    ray.setFromCamera(pointer(e), camera);
    const at = ray.ray.intersectPlane(floor, new THREE.Vector3());
    if (!at) return;
    at.add(grab);
    const [w, d] = k.size;
    const x = Math.min(w, Math.max(0, at.x / CELL + w / 2)), z = Math.min(d, Math.max(0, at.z / CELL + d / 2));
    uses[selected].at = [Math.round(x * 10) / 10, Math.round(z * 10) / 10];
    drawMarks(k);
  });
  addEventListener("pointerup", () => {
    if (!dragging) return;
    dragging = false;
    controls.enabled = true;
    const k = kindOf(picked);
    if (k) sideKind(k);
  });

  async function showKind(id) {
    picked = id;
    selected = -1;
    const k = kindOf(id);
    uses = JSON.parse(JSON.stringify(k.uses || []));
    area = k.category === "frame" ? { ...PICTURE_AREA, ...(k.picture || {}) } : null;
    areaDrag = null;
    face = null;
    sideKind(k);
    viewNote.textContent = t("models.hint");
    await drawKind(k);
  }

  async function act(fn) {
    try {
      await fn();
      await load();
      changed();
      furnitureList();
      if (picked && kindOf(picked)) gal.select(picked);
      else gal.close();
    } catch (err) { alert(err.message); }
  }

  function sideKind(k) {
    const [w, d] = k.size;
    const can = k.can.map((i) => rowCard({ sign: CAN_ICONS[i] || "•", name: t(`interaction.${i}`),
      about: t(`interaction.${i}.about`), on: k.interactions.includes(i),
      onchange: (on) => act(() => api("PUT", "/api/kinds/interactions", { kind: k.id,
        interactions: on ? [...k.interactions, i] : k.interactions.filter((x) => x !== i) })) }));
    const edited = JSON.stringify(uses) !== JSON.stringify(k.uses || []);
    const spotTools = (k.can.includes("sit") || k.can.includes("lie")) && k.mount !== "wall" ? [
      h("h4", {}, t("models.spots")),
      h("p", { class: "small muted" }, `${t("models.spots_count", { n: uses.length })}${selected >= 0 ? t("models.spot_picked", { n: selected + 1 }) : t("models.spot_pick")}`),
      h("div", { class: "row-buttons" },
        k.interactions.some((i) => ["sit", "play", "call"].includes(i)) ? h("button", { type: "button", onclick: () => {
          uses.push({ pose: "sit", at: [w / 2, d / 2], face: 0 }); selected = uses.length - 1; drawMarks(k); sideKind(k);
        } }, t("models.add_sit")) : null,
        k.interactions.includes("lie") ? h("button", { type: "button", onclick: () => {
          uses.push({ pose: "lie", at: [w / 2, d / 2], face: 0 }); selected = uses.length - 1; drawMarks(k); sideKind(k);
        } }, t("models.add_lie")) : null,
        selected >= 0 ? h("button", { type: "button", onclick: () => {
          uses[selected].face = ((uses[selected].face || 0) + 90) % 360; drawMarks(k); sideKind(k);
        } }, t("models.turn")) : null,
        selected >= 0 ? h("button", { type: "button", class: "danger", onclick: () => {
          uses.splice(selected, 1); selected = -1; drawMarks(k); sideKind(k);
        } }, t("models.remove_spot")) : null),
      edited ? h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => act(() => api("PUT", "/api/kinds/uses", { kind: k.id, uses })) }, t("models.save_spots")),
        h("button", { type: "button", onclick: () => showKind(k.id) }, t("models.undo"))) : null,
    ] : [];
    fill(side,
      h("h3", {}, k.name),
      ...tagBox(k),
      h("p", { class: "small muted" }, t("models.size", { category: t(`category.${k.category}`), w, d,
        mw: (w * CELL).toFixed(1), md: (d * CELL).toFixed(1), height: k.height.toFixed(2) })),
      ...(k.own ? ownSettings(k) : []),
      ...pictureSettings(k),
      h("h4", {}, t("models.can")),
      can.length ? h("div", { class: "mp-rows" }, ...can) : h("p", { class: "small muted" }, t("models.cannot")),
      ...toolSettings(k),
      ...spotTools);
  }

  // What a kind can carry (tool-cards.md, 2); each piece turns tools on in 布置, so here they are only shown.
  function toolSettings(k) {
    const known = servers.map((s) => s.id);
    const on = k.tools.filter((t) => known.includes(t));
    const setTools = (ids) => act(() => api("PUT", "/api/kinds/tools", { kind: k.id, tools: ids }));
    const cards = servers.map((s) => {
      const ready = s.tools.filter((t) => t.mode === "read").length;
      return rowCard({ art: s.art, name: s.name, about: s.description || "", on: on.includes(s.id),
        tag: !s.enabled ? t("models.tools_source_off") : !ready ? t("models.tools_none_ready") : "",
        onchange: (yes) => setTools(yes ? [...on, s.id] : on.filter((x) => x !== s.id)) });
    });
    const out = [h("h4", {}, t("models.tools"), servers.length ? hint(t("models.tools_hint")) : null),
      servers.length ? null : h("p", { class: "small muted" }, t("models.tools_no_sources")),
      cards.length ? h("div", { class: "mp-rows" }, ...cards) : null];
    if (!on.length) return out;
    out.push(h("h4", {}, t("models.placed")));
    if (!k.placed.length) out.push(h("p", { class: "small muted" }, t("models.placed_none")));
    for (const p of k.placed) out.push(placedRow(p));
    return out;
  }

  function placedRow(p) {
    const names = Object.fromEntries(family().map((m) => [m.id, m.name]));
    const lines = Object.entries(p.tools).filter(([sid]) => servers.some((s) => s.id === sid)).map(([sid, tool]) => {
      const who = tool.users === null ? (p.owner ? names[p.owner] : t("models.everyone")) : tool.users.map((u) => names[u] || u).join(t("list.sep")) || t("models.nobody");
      return `${servers.find((s) => s.id === sid).name} (${who})`;
    });
    return h("div", { class: "mp-placed" },
      h("strong", { class: "small" }, `${p.room}${p.name ? ` · ${p.name}` : ""}`),
      h("span", { class: "small muted" }, lines.length ? t("models.placed_on", { tools: lines.join("; ") }) : t("models.placed_off")),
      h("button", { type: "button", class: "link", onclick: () => {
        close();
        document.dispatchEvent(new CustomEvent("open-panel", { detail: { key: "arrange", piece: p.id } }));
      } }, t("models.to_arrange")));
  }

  // The tags a kind is shelved under in 布置 (lively.md, 55): each one a chip, written in the box and Enter'd
  // (or a comma); the box offers every tag already used, on furniture here or on models in the folder. Each
  // change is kept at once.
  function tagBox(k) {
    const chips = h("span", { class: "tag-pick-chips" });
    const input = h("input", { class: "tag-pick-input", maxlength: 8, placeholder: t("models.tags_placeholder"),
      "aria-label": t("models.tags") });
    const list = h("div", { class: "tag-pick-list", role: "listbox", hidden: true });
    const error = h("p", { class: "error small", role: "alert" });
    const box = h("div", { class: "tag-pick", onclick: (e) => { if (e.target === box || e.target === chips) input.focus(); } },
      chips, input, list);
    let busy = false;
    async function save(next) {
      if (busy) return;
      busy = true;
      error.textContent = "";
      try {
        const got = await api("PUT", "/api/kinds/tags", { kind: k.id, tags: next });
        k.tags = got.kind.tags;
        data.tag_words = got.tag_words;
        changed(); // 布置's shelf follows
      } catch (err) { error.textContent = err.message; }
      busy = false;
      draw();
    }
    function add(word) {
      const w = word.split(/\s+/).filter(Boolean).join(" ").replace(/[,，]/g, "").slice(0, 8);
      input.value = "";
      if (w && !k.tags.includes(w)) save([...k.tags, w]);
      else draw();
    }
    function draw() {
      fill(chips, ...k.tags.map((tag) => h("span", { class: "tag tag-on" }, tag,
        h("button", { type: "button", class: "mp-tag-off", "aria-label": t("models.tag_remove", { tag }),
          onclick: () => save(k.tags.filter((x) => x !== tag)) }, "×"))));
      const typed = input.value.trim().toLowerCase();
      const offer = (data.tag_words || []).map((w) => w.name)
        .filter((w) => !k.tags.includes(w) && (!typed || w.toLowerCase().includes(typed)));
      fill(list, ...offer.slice(0, 40).map((w) => h("button", { type: "button", role: "option", class: "tag-pick-option",
        onmousedown: (e) => e.preventDefault(), onclick: () => { add(w); input.focus(); } }, w)));
      list.hidden = document.activeElement !== input || !offer.length;
    }
    input.addEventListener("focus", draw);
    input.addEventListener("input", draw);
    input.addEventListener("blur", () => { list.hidden = true; });
    input.addEventListener("keydown", (e) => {
      if (e.isComposing || e.keyCode === 229) return; // still choosing the characters
      if (e.key === "Enter" || e.key === "," || e.key === "，") {
        e.preventDefault();
        add(input.value);
      } else if (e.key === "Backspace" && !input.value && k.tags.length) save(k.tags.slice(0, -1));
      else if (e.key === "Escape") list.hidden = true;
    });
    draw();
    return [h("h4", {}, t("models.tags"), hint(t("models.tags_hint"))), box, error];
  }

  // A frame's picture area (lively.md, 54): dragged on the model on the left; here whether the picture fills it
  // or shows whole, how far in from the front, and saving it for every frame of this kind.
  function pictureSettings(k) {
    if (k.category !== "frame" || !area) return [];
    const saved = { ...PICTURE_AREA, ...(k.picture || {}) };
    const edited = AREA_KEYS.some((key) => area[key] !== saved[key]);
    const redraw = () => { drawMarks(k); sideKind(k); };
    const fits = h("span", { class: "seg" }, ...["cover", "contain"].map((v) => h("button", { type: "button",
      class: area.fit === v ? "on" : "", "aria-pressed": String(area.fit === v),
      onclick: () => { area.fit = v; redraw(); } }, t(`models.picture_fit.${v}`))));
    const depth = h("input", { type: "range", min: "0", max: "100", step: "1", value: String(Math.round(area.depth * 100)),
      oninput: () => { area.depth = Number(depth.value) / 100; drawMarks(k); }, onchange: () => sideKind(k) });
    return [
      h("h4", {}, t("models.picture"), hint(t("models.picture_hint"))),
      h("p", { class: "small muted mp-picture-size" }, face
        ? t("models.picture_size", { w: Math.round((area.x1 - area.x0) * 100), h: Math.round((area.y1 - area.y0) * 100) })
        : t(k.model ? "models.picture_loading" : "models.picture_no_model")),
      h("div", { class: "field" }, h("span", {}, t("models.picture_fit")), fits),
      h("div", { class: "field" }, h("span", {}, t("models.picture_depth"), hint(t("models.picture_depth_hint"))), depth),
      h("div", { class: "row-buttons" },
        face ? h("button", { type: "button", onclick: frontView }, t("models.picture_front")) : null,
        edited ? h("button", { type: "button", class: "primary", onclick: () => act(() => api("PUT", "/api/kinds/picture",
          { kind: k.id, picture: area })) }, t("models.picture_save")) : null,
        edited ? h("button", { type: "button", onclick: () => { area = { ...saved }; redraw(); } }, t("models.undo")) : null,
        k.picture && !edited ? h("button", { type: "button", onclick: () => act(() => api("PUT", "/api/kinds/picture",
          { kind: k.id, picture: null })) }, t("models.picture_reset")) : null),
    ];
  }

  function categoryPicker(value) {
    const pick = h("select", {}, ...Object.keys(data.categories).filter((c) => c !== "stairs")
      .map((c) => h("option", { value: c }, `${CATEGORY_ICONS[c] || ""} ${t(`category.${c}`)}`)));
    pick.value = value;
    return pick;
  }

  function ownSettings(k) {
    const name = h("input", { value: k.name, maxlength: 20 });
    const category = categoryPicker(k.category);
    const scale = h("input", { type: "number", step: "any", min: "0.001", value: k.model.scale });
    // On the floor, on a wall, or either (布置 then has 挂到墙上 / 放到地上): pressed, not picked from a list.
    let mount = k.mount || "floor";
    const wallY = h("input", { type: "number", step: "0.1", min: "0", max: "2.6", value: k.wall_y ?? 1.2 });
    const yField = field(t("models.wall_y"), wallY, t("models.wall_y_hint"));
    yField.hidden = mount === "floor";
    const mounts = h("span", { class: "seg" }, ...MOUNTS.map((v) => h("button", { type: "button", class: mount === v ? "on" : "",
      "aria-pressed": String(mount === v), onclick: (e) => {
        mount = v;
        for (const b of mounts.children) {
          b.classList.toggle("on", b === e.currentTarget);
          b.setAttribute("aria-pressed", String(b === e.currentTarget));
        }
        yField.hidden = v === "floor";
      } }, t(`models.mount.${v}`))));
    return [
      field(t("models.name"), name), field(t("models.category"), category, t("models.category_hint")),
      field(t("models.scale"), scale, t("models.scale_hint")),
      h("div", { class: "field" }, h("span", {}, t("models.mount"), hint(t("models.mount_hint"))), mounts),
      yField,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => act(() => api("PUT", "/api/kinds/own",
          { kind: k.id, name: name.value, category: category.value, scale: Number(scale.value), mount,
            ...(mount === "floor" ? {} : { wall_y: Number(wallY.value) }) })) }, t("models.save")),
        iconButton("trash", t("models.delete"), () => confirm(t("models.delete_ask", { name: k.name })) &&
          act(async () => { await api("DELETE", `/api/kinds/own?kind=${encodeURIComponent(k.id)}`); picked = null; }), "danger")),
    ];
  }

  // A new kind from a .glb: measured here, then named and given a category, on the gallery's right side.
  async function newKind(file) {
    if (layer.hidden) await open("furniture"); // chosen from the side panel
    picked = null;
    const url = URL.createObjectURL(file);
    let model;
    try {
      model = (await new GLTFLoader().loadAsync(url)).scene;
    } catch {
      alert(t("models.unreadable"));
      return;
    } finally {
      URL.revokeObjectURL(url);
    }
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    gal.openWith(drawerBox);
    const box = new THREE.Box3().setFromObject(model);
    const size = box.getSize(new THREE.Vector3());
    shown.clear();
    marks.clear();
    figure = null;
    const holder = new THREE.Group();
    holder.add(model);
    shown.add(holder);
    const name = h("input", { value: file.name.replace(/\.glb$/i, "").slice(0, 20), maxlength: 20 });
    const category = categoryPicker("decor");
    const tall = h("input", { type: "number", step: "0.05", min: "0.05", value: size.y > 5 ? 1 : Number(size.y.toFixed(2)) });
    const measured = h("p", { class: "small muted" });
    const place = () => {
      const s = Number(tall.value) / (size.y || 1);
      holder.scale.setScalar(s);
      holder.position.set(-((box.min.x + box.max.x) / 2) * s, -box.min.y * s, -((box.min.z + box.max.z) / 2) * s);
      measured.textContent = t("models.new_size", { x: (size.x * s).toFixed(2), z: (size.z * s).toFixed(2), y: (size.y * s).toFixed(2) });
      look(size.x * s, size.y * s, size.z * s);
    };
    tall.addEventListener("input", place);
    place();
    viewNote.textContent = "";
    fill(side, h("h3", {}, t("models.upload")), field(t("models.name"), name),
      field(t("models.category"), category, t("models.new_category_hint")),
      field(t("models.new_height"), tall, t("models.new_height_hint")), measured,
      h("div", { class: "row-buttons" }, h("button", { type: "button", class: "primary", onclick: () => act(async () => {
        const s = Number(tall.value) / (size.y || 1);
        const q = new URLSearchParams({ name: name.value, category: category.value, scale: s,
          box: [box.min.x, box.min.y, box.min.z, box.max.x, box.max.y, box.max.z].join(",") });
        const made = await upload("POST", `/api/kinds?${q}`, file);
        picked = made.kind.id;
      }) }, t("models.add"))));
  }

  // Many kinds at once (lively.md, 109): each measured here, a row each with its name, category and height (the
  // one looked at is in the 3D), all added with one press; what could not be added is said at the end, file by file.
  async function newKinds(files) {
    if (layer.hidden) await open("furniture");
    picked = null;
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    gal.openWith(drawerBox);
    shown.clear();
    marks.clear();
    figure = null;
    viewNote.textContent = "";
    fill(side, h("h3", {}, t("models.batch_title", { n: files.length })), h("p", { class: "small muted" }, t("models.batch_measuring")));
    const rows = [];
    const unread = [];
    for (const file of files) {
      const url = URL.createObjectURL(file);
      try {
        const model = (await new GLTFLoader().loadAsync(url)).scene;
        const box = new THREE.Box3().setFromObject(model);
        const size = box.getSize(new THREE.Vector3());
        rows.push({ file, model, box, size,
          name: h("input", { value: file.name.replace(/\.glb$/i, "").slice(0, 20), maxlength: 20, "aria-label": t("models.name") }),
          category: categoryPicker("decor"),
          tall: h("input", { type: "number", step: "0.05", min: "0.05", value: size.y > 5 ? 1 : Number(size.y.toFixed(2)), "aria-label": t("models.new_height") }) });
      } catch {
        unread.push(file.name);
      } finally {
        URL.revokeObjectURL(url);
      }
    }
    const scaleOf = (row) => Number(row.tall.value) / (row.size.y || 1);
    let looking = null;
    const see = (row) => {
      looking = row;
      shown.clear();
      const holder = new THREE.Group();
      holder.add(row.model);
      shown.add(holder);
      const s = scaleOf(row);
      holder.scale.setScalar(s);
      holder.position.set(-((row.box.min.x + row.box.max.x) / 2) * s, -row.box.min.y * s, -((row.box.min.z + row.box.max.z) / 2) * s);
      look(row.size.x * s, row.size.y * s, row.size.z * s);
      list.querySelectorAll(".mp-batch-row").forEach((el) => el.classList.toggle("on", el.dataset.i === String(rows.indexOf(row))));
    };
    const list = h("div", { class: "mp-batch" });
    const draw = () => list.replaceChildren(...rows.map((row, i) => {
      row.tall.oninput = () => { if (looking === row) see(row); };
      return h("div", { class: "mp-batch-row", "data-i": String(i) },
        h("button", { type: "button", class: "small", title: t("models.batch_see"), onclick: () => see(row) }, "👁"),
        row.name, row.category, row.tall,
        h("button", { type: "button", class: "small", title: t("models.batch_drop"), onclick: () => {
          rows.splice(rows.indexOf(row), 1);
          if (looking === row) { shown.clear(); looking = null; }
          draw();
          go.disabled = !rows.length;
        } }, "×"));
    }));
    const note = h("p", { class: "small muted mp-note" });
    const go = h("button", { type: "button", class: "primary", disabled: !rows.length, onclick: async () => {
      go.disabled = true;
      const failed = [];
      let done = 0;
      for (const row of [...rows]) {
        note.textContent = t("models.batch_sending", { a: done + 1, b: rows.length });
        const q = new URLSearchParams({ name: row.name.value, category: row.category.value, scale: scaleOf(row),
          box: [row.box.min.x, row.box.min.y, row.box.min.z, row.box.max.x, row.box.max.y, row.box.max.z].join(",") });
        try {
          await upload("POST", `/api/kinds?${q}`, row.file);
          done += 1;
        } catch (err) {
          failed.push(`${row.file.name}：${err.message}`);
        }
      }
      await load();
      changed();
      furnitureList();
      fill(side, h("h3", {}, t("models.batch_done", { a: done })),
        failed.length ? [h("p", { class: "small warn" }, t("models.batch_failed", { a: failed.length })),
          h("ul", { class: "small" }, ...failed.map((f) => h("li", {}, f)))] : null,
        h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => gal.close() }, t("gallery.close"))));
      shown.clear();
    } }, t("models.batch_go", { n: rows.length }));
    draw();
    fill(side, h("h3", {}, t("models.batch_title", { n: rows.length })),
      h("p", { class: "small muted" }, t("models.batch_hint")),
      unread.length ? h("p", { class: "small warn" }, t("models.batch_unread", { a: unread.join("、") })) : null,
      h("div", { class: "mp-batch-head small muted" }, h("span", {}), h("span", {}, t("models.name")), h("span", {}, t("models.category")), h("span", {}, t("models.new_height")), h("span", {})),
      list, note, h("div", { class: "row-buttons" }, go, h("button", { type: "button", onclick: () => gal.close() }, t("people.cancel"))));
    if (rows.length) see(rows[0]);
  }

  // ---- people (pages.md, 4): every member and every shared action as a card; the library of them as one ----

  let actionsView = null; // GET /api/actions: the uses, what plays in each, the batches
  let lib = null; // the shared actions, loaded
  let figs = []; // GET /api/figures: the family's models, and whose each one is

  const figUrl = (f) => `/api/figures/${f.id}/file?v=${f.version}`;
  // A model as people.js and thumbs.js take a member: its own file, a grey of its own.
  const asPerson = (f) => ({ id: `fig:${f.id}`, name: f.name, color: "#8a8f98", avatar: f.version, url: figUrl(f) });

  // A use said in the owner's language; the server says its Chinese name (in used_in and missing).
  function useWord(name) {
    const use = (actionsView?.uses || []).find((u) => u.name === name);
    return use ? t(`use.${use.id}`) : name;
  }

  function usedIn(clip) {
    return actionsView?.used_in[clip] || [];
  }

  async function peopleItems() {
    let shownFigs;
    [actionsView, lib, shownFigs] = await Promise.all([api("GET", "/api/actions"),
      data.actions ? loadActions(data.actions).catch(() => null) : null,
      api("GET", "/api/figures").catch(() => ({ figures: [] }))]); // a home not started again since: none yet
    figs = shownFigs.figures;
    const names = lib ? lib.clips.map((c) => c.name).sort() : [];
    return [
      ...figs.map((f) => ({ id: `fig:${f.id}`, name: f.name, groups: ["figure"], fig: f })),
      { id: "actions", name: t("people.library"), groups: ["action"], library: true },
      ...names.map((c) => ({ id: `clip:${c}`, name: c, groups: ["action"], clip: c })),
    ];
  }

  async function peopleList() {
    peopleGal.show(await peopleItems());
  }

  // After a change: everything loaded again, the house told, and the card that was open opened again.
  async function refreshPeople(pick) {
    await load();
    changed();
    await peopleList();
    if (pick) peopleGal.select(pick);
  }

  function personCard(it) {
    if (it.fig) {
      const f = it.fig;
      return h("div", { title: f.names.length ? t("figures.used_by", { names: f.names.join(t("list.sep")) }) : t("figures.unused") },
        memberFace(asPerson(f)), h("span", { class: "gal-name" }, f.name),
        h("span", { class: "mp-signs small muted" }, f.names.length ? `👤 ${f.names.join(" · ")}` : `💤 ${t("figures.unused")}`));
    }
    if (it.library) {
      return h("div", { title: it.name }, h("div", { class: "gal-thumb mp-tile" }, "📦"),
        h("span", { class: "gal-name" }, it.name),
        h("span", { class: "mp-signs small muted" }, t("people.library_count", { n: lib ? lib.clips.length : 0 })));
    }
    const uses = usedIn(it.clip).map(useWord);
    return h("div", { title: uses.length ? uses.join(t("list.sep")) : t("people.unused") },
      h("div", { class: `gal-thumb mp-tile${uses.length ? "" : " unused"}` }, "🎬"),
      h("span", { class: "gal-name" }, it.clip),
      h("span", { class: "mp-signs small muted" }, uses.length ? uses.join(" · ") : `💤 ${t("people.unused")}`,
        actionsView?.who?.[it.clip] ? h("span", { title: t("people.who") }, ` · 👤${actionsView.who[it.clip].length}`) : null));
  }

  // One model: in 3D with the shared actions (or standing as it came, without them), its name, whose it is (a
  // switch for each of the family: on, it is hers, and she leaves the one she had), and taking it out.
  async function showFigure(f) {
    picked = `fig:${f.id}`;
    shown.clear();
    marks.clear();
    viewNote.textContent = "";
    fill(side, h("h3", {}, f.name));
    const f3 = new Figure(asPerson(f));
    await f3.load(lib);
    if (picked !== `fig:${f.id}`) return; // something else was picked meanwhile
    figure = f3;
    figure.playUse("idle");
    if (!lib) {
      // No actions to move it with: the model as it came, standing still, so the owner sees it arrived.
      const body = await new GLTFLoader().loadAsync(figUrl(f)).then((g) => g.scene).catch(() => null);
      if (body) standAlone(body);
    }
    shown.add(figure.root);
    look(0.8, 1.45, 0.8);
    if (!figure.simple) viewNote.textContent = t("figures.play_hint");
    const again = async (pick) => { // whose it is (or that it is gone): the family's cards and the house again
      await refreshFamily();
      await refreshPeople(pick);
    };
    const act = async (work, pick) => {
      try {
        await work();
      } catch (err) { alert(err.message); }
      await again(pick);
    };
    const everyone = family();
    const setWho = (ids) => act(() => api("PATCH", `/api/figures/${f.id}`, { members: ids }), `fig:${f.id}`);
    const rows = everyone.map((m) => {
      const other = figs.find((x) => x.id !== f.id && x.members.includes(m.id));
      const hers = f.members.includes(m.id);
      return rowCard({ face: memberFace(m), name: m.name, on: hers,
        about: hers ? "" : other ? t("figures.now_other", { name: other.name }) : t("figures.now_simple"),
        label: t("figures.who_switch", { name: m.name, model: f.name }),
        onchange: (on) => setWho(on ? [...f.members, m.id] : f.members.filter((x) => x !== m.id)) });
    });
    const name = h("input", { value: f.name, maxlength: 30 });
    const clips = Object.keys(figure.actions).sort();
    fill(side,
      h("h3", {}, f.name),
      h("p", { class: "small muted" }, f.names.length ? t("figures.used_by", { names: f.names.join(t("list.sep")) }) : t("figures.unused_long")),
      !lib?.complete ? h("div", { class: "mp-warn small" },
        h("p", {}, lib ? t("figures.stuck_missing") : t("figures.stuck_none")),
        h("button", { type: "button", class: "primary", onclick: () => show("actions").then(() => peopleGal.select("actions")) },
          lib ? t("people.to_library") : t("people.to_upload_actions"))) : null,
      h("h4", {}, t("figures.who"), hint(t("figures.who_hint"))),
      everyone.length ? h("div", { class: "mp-rows" }, ...rows) : h("p", { class: "small muted" }, t("figures.no_family")),
      h("h4", {}, t("people.actions")),
      clips.length ? h("div", { class: "row-buttons mp-clips" }, ...clips.map((c) => h("button", { type: "button",
        onclick: () => { figure.actions[c].setLoop(THREE.LoopRepeat); figure.play(c); } }, c)))
        : h("p", { class: "small muted" }, !lib ? t("people.no_actions") : t("figures.stand_in")),
      h("h4", {}, t("figures.about")),
      field(t("figures.name"), name),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () =>
          act(() => api("PATCH", `/api/figures/${f.id}`, { name: name.value }), `fig:${f.id}`) }, t("models.save")),
        iconButton("trash", t("figures.delete"), () => {
          const ask = f.names.length ? t("figures.delete_ask_used", { name: f.name, names: f.names.join(t("list.sep")) })
            : t("figures.delete_ask", { name: f.name });
          if (!confirm(ask)) return;
          peopleGal.close();
          picked = null;
          act(() => api("DELETE", `/api/figures/${f.id}`), null);
        }, "danger")));
  }

  // A body as it came, 1.45 m tall and standing on the floor, in place of the figure's own.
  function standAlone(body) {
    const box = new THREE.Box3().setFromObject(body), size = box.getSize(new THREE.Vector3());
    body.scale.setScalar(1.45 / (size.y || 1));
    body.position.y = -box.min.y * (1.45 / (size.y || 1));
    if (figure) {
      figure.root.clear();
      figure.root.add(body);
    } else shown.add(body);
  }

  // A new model from a .glb: seen in 3D, named, given to some of the family (or nobody yet); the actions it was
  // made with may join the library (actions.md, 1).
  async function newFigure(file) {
    if (layer.hidden) await open("people"); // chosen from the side panel
    else if (peopleBox.hidden || peopleShown !== "people") await show("people");
    picked = null;
    const url = URL.createObjectURL(file);
    let body;
    try {
      body = (await new GLTFLoader().loadAsync(url)).scene;
    } catch {
      alert(t("models.unreadable"));
      return;
    } finally {
      URL.revokeObjectURL(url);
    }
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    peopleGal.openWith(drawerBox);
    shown.clear();
    marks.clear();
    figure = null;
    standAlone(body);
    look(0.8, 1.45, 0.8);
    viewNote.textContent = "";
    fill(side, h("h3", {}, t("figures.add")), h("p", { class: "small muted" }, t("people.looking", { file: file.name })));
    let seen;
    try {
      seen = await upload("POST", "/api/actions/look", file);
    } catch (err) { alert(err.message); peopleGal.close(); return; }
    const name = h("input", { value: file.name.replace(/\.glb$/i, "").slice(0, 30), maxlength: 30 });
    const add = h("input", { type: "checkbox", checked: true });
    const who = new Set();
    const note = h("p", { class: "small muted mp-note" });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      go.disabled = true;
      note.textContent = t("people.sending", { file: file.name });
      try {
        const q = new URLSearchParams({ name: name.value, actions: Boolean(seen.clips.length && add.checked) });
        const made = await upload("POST", `/api/figures?${q}`, file);
        if (who.size) await api("PATCH", `/api/figures/${made.added}`, { members: [...who] });
        await refreshFamily();
        await refreshPeople(`fig:${made.added}`);
      } catch (err) {
        alert(err.message);
        go.disabled = false;
        note.textContent = "";
      }
    } }, t("figures.add_go"));
    fill(side, h("h3", {}, t("figures.add"), hint(t("figures.add_hint"))),
      field(t("figures.name"), name),
      seen.clips.length ? [
        h("p", { class: "small" }, t("people.model_brings", { file: file.name, n: seen.clips.length }), hint(t("people.arrow_hint"))),
        clipList(seen.clips, seen.replaces, seen.used_in),
        h("label", { class: "check" }, add, ` ${t("people.add_to_library")}`),
        seen.replaces.length ? h("p", { class: "small muted" }, t("people.replaces", { n: seen.replaces.length })) : null,
      ] : null,
      family().length ? [h("h4", {}, t("figures.who"), hint(t("figures.who_hint"))),
        h("div", { class: "mp-rows" }, ...family().map((m) => rowCard({ face: memberFace(m), name: m.name, on: false,
          label: t("figures.who_switch", { name: m.name, model: name.value }),
          onchange: (on) => { if (on) who.add(m.id); else who.delete(m.id); } })))] : null,
      note,
      h("div", { class: "row-buttons" }, go,
        h("button", { type: "button", onclick: () => peopleGal.close() }, t("people.cancel"))));
  }

  // Many models at once (lively.md, 109): named by their files, given to nobody yet; the actions each was made
  // with go into the library too, unless that is ticked off. One by one, then what came of each.
  async function newFigures(files) {
    if (layer.hidden) await open("people");
    else if (peopleBox.hidden || peopleShown !== "people") await show("people");
    picked = null;
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    peopleGal.openWith(drawerBox);
    shown.clear();
    figure = null;
    const names = files.map((f) => h("input", { value: f.name.replace(/\.glb$/i, "").slice(0, 30), maxlength: 30, "aria-label": t("figures.name") }));
    const add = h("input", { type: "checkbox", checked: true });
    const note = h("p", { class: "small muted mp-note" });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      go.disabled = true;
      const failed = [];
      let done = 0;
      for (const [i, file] of files.entries()) {
        note.textContent = t("models.batch_sending", { a: i + 1, b: files.length });
        try {
          const seen = add.checked ? await upload("POST", "/api/actions/look", file) : { clips: [] };
          const q = new URLSearchParams({ name: names[i].value, actions: Boolean(seen.clips.length) });
          await upload("POST", `/api/figures?${q}`, file);
          done += 1;
        } catch (err) {
          failed.push(`${file.name}：${err.message}`);
        }
      }
      await refreshFamily();
      await refreshPeople();
      fill(side, h("h3", {}, t("figures.batch_done", { a: done })),
        failed.length ? [h("p", { class: "small warn" }, t("models.batch_failed", { a: failed.length })),
          h("ul", { class: "small" }, ...failed.map((f) => h("li", {}, f)))] : null,
        h("p", { class: "small muted" }, t("figures.batch_then")),
        h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => peopleGal.close() }, t("gallery.close"))));
    } }, t("figures.batch_go", { n: files.length }));
    fill(side, h("h3", {}, t("figures.batch_title", { n: files.length })),
      h("div", { class: "mp-batch" }, ...names.map((n) => h("div", { class: "mp-batch-row one" }, n))),
      h("label", { class: "check" }, add, ` ${t("figures.batch_actions")}`),
      note, h("div", { class: "row-buttons" }, go, h("button", { type: "button", onclick: () => peopleGal.close() }, t("people.cancel"))));
  }

  async function addManyActions(files) {
    if (layer.hidden) await open("actions");
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    peopleGal.openWith(drawerBox);
    const note = h("p", { class: "small muted mp-note" });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      go.disabled = true;
      const failed = [];
      let done = 0;
      for (const [i, file] of files.entries()) {
        note.textContent = t("models.batch_sending", { a: i + 1, b: files.length });
        try {
          await upload("POST", `/api/actions?name=${encodeURIComponent(file.name.replace(/\.glb$/i, ""))}`, file);
          done += 1;
        } catch (err) {
          failed.push(`${file.name}：${err.message}`);
        }
      }
      await refreshPeople("actions");
      if (failed.length) alert(`${t("models.batch_failed", { a: failed.length })}\n${failed.join("\n")}`);
    } }, t("people.batch_go", { n: files.length }));
    fill(side, h("h3", {}, t("people.batch_title", { n: files.length }), hint(t("people.arrow_hint_batch"))),
      h("ul", { class: "small" }, ...files.map((f) => h("li", {}, f.name))),
      note, h("div", { class: "row-buttons" }, go, h("button", { type: "button", onclick: () => peopleGal.select("actions") }, t("people.cancel"))));
  }

  // One shared action (2026-11-10): who in the family does it, a switch each (avatars.set_who), and above the 3D
  // the ones who do, to see it on each of them; where it is used.
  let clipActor = null; // the member last picked to show an action, kept while she still does it
  let showing = 0; // the latest showClip, so an older one still loading her model gives way
  async function showClip(c) {
    const turn = ++showing;
    if (picked !== `clip:${c}`) fill(side, h("h3", {}, `🎬 ${c}`)); // not what was open before, while she loads
    picked = `clip:${c}`;
    shown.clear();
    marks.clear();
    figure = null;
    viewNote.textContent = "";
    const everyone = family();
    const ids = actionsView.who?.[c] ?? null; // null: everyone's
    const doers = everyone.filter((m) => doesIt(actionsView, c, m.id));
    const can = doers.filter((m) => m.avatar);
    const actor = can.find((m) => m.id === clipActor) || can[0] || null;
    const play = () => { if (!figure || figure.simple) return; figure.actions[c]?.setLoop(THREE.LoopRepeat); figure.play(c); };
    whoBar.replaceChildren(...doers.map((m) => h("button", { type: "button",
      class: `mp-who-chip${m === actor ? " on" : ""}`, style: `--who:${m.color}`, disabled: !m.avatar || !lib,
      title: m.avatar ? t("people.who_show", { name: m.name }) : t("people.who_no_model"),
      onclick: () => { if (m !== actor) { clipActor = m.id; showClip(c); } } },
    h("span", { class: "dot", "aria-hidden": "true" }), m.name)));
    if (lib && actor) {
      const f = new Figure(actor);
      await f.load(lib);
      if (turn !== showing || picked !== `clip:${c}`) return; // something else was picked meanwhile
      figure = f;
      shown.add(f.root);
      look(0.8, 1.45, 0.8);
      if (!f.simple) {
        play();
        viewNote.textContent = t("people.clip_hint", { name: actor.name });
      }
    }
    const setWho = async (next) => {
      const all = everyone.every((m) => next.includes(m.id));
      try {
        await api("PUT", "/api/actions/who", { clip: c, members: all ? null : next });
      } catch (err) { alert(err.message); }
      await refreshPeople(`clip:${c}`);
    };
    const now = ids ?? everyone.map((m) => m.id);
    const rows = everyone.map((m) => rowCard({ face: memberFace(m), name: m.name, on: now.includes(m.id),
      about: m.avatar ? (m === actor && figure && !figure.simple ? t("people.who_showing") : "") : t("people.who_no_model"),
      label: t("people.who_switch", { name: m.name, clip: c }),
      onchange: (on) => setWho(on ? [...now, m.id] : now.filter((x) => x !== m.id)) }));
    // A needed use (standing, walking, sitting) never leaves anyone with nothing: who has no other action of hers
    // there still does this one (people.js, herUses).
    const still = actionsView.uses.filter((u) => u.required && u.clips.includes(c)).flatMap((u) => everyone
      .filter((m) => !doesIt(actionsView, c, m.id) && !u.clips.some((x) => x !== c && doesIt(actionsView, x, m.id)))
      .map((m) => ({ m, u })));
    const uses = usedIn(c).map(useWord);
    const batch = actionsView.batches.find((b) => b.clips.includes(c) && !b.replaced.includes(c));
    fill(side, h("h3", {}, `🎬 ${c}`),
      h("p", { class: "small muted" }, uses.length ? t("people.used_in", { uses: uses.join(t("list.sep")) }) : t("people.unused_long")),
      batch ? h("p", { class: "small muted" }, t("people.from_batch", { name: batch.name })) : null,
      figure && !figure.simple ? null : h("p", { class: "small muted" }, doers.length ? t("people.clip_no_actor") : t("people.who_nobody")),
      h("div", { class: "row-buttons" },
        figure && !figure.simple ? h("button", { type: "button", onclick: play }, `▶ ${t("people.play")}`) : null,
        h("button", { type: "button", onclick: () => peopleGal.select("actions") }, t("people.change_uses"))),
      h("h4", {}, t("people.who"), hint(t("people.who_hint"))),
      h("p", { class: "small muted" }, ids === null ? t("people.who_everyone")
        : ids.length ? t("people.who_some", { names: doers.map((m) => m.name).join(t("list.sep")) }) : t("people.who_nobody")),
      h("div", { class: "mp-rows" }, ...rows),
      ...still.map(({ m, u }) => h("p", { class: "small warn" }, t("people.who_still", { name: m.name, use: t(`use.${u.id}`) }))),
      ids !== null ? h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: () => setWho(everyone.map((m) => m.id)) }, t("people.who_all"))) : null);
  }

  // Actions by name, each marked when it would take the place of one with its name already in the library.
  // ``usedIn``: action -> the uses it plays in, said after each (unused when none).
  function clipList(names, replaces = [], uses = null) {
    return h("div", { class: "mp-clipnames small" }, ...names.map((n) =>
      h("span", { class: `tag${uses && !uses[n]?.length ? " unused" : ""}` }, n,
        uses ? h("span", { class: "muted" }, uses[n]?.length ? ` → ${uses[n].map(useWord).join(t("list.sep"))}` : ` · ${t("people.unused")}`) : null,
        replaces.includes(n) ? h("em", {}, ` ${t("people.replaces_old")}`) : null)));
  }

  // The uses (actions.md, 3 to 5): what each plays; change it, add to it, untick what looks wrong.
  function usesBox(view, names) {
    const setUse = async (use, clips) => {
      try {
        await api("PUT", "/api/actions/uses", { use, clips });
      } catch (err) { alert(err.message); }
      await refreshPeople("actions");
    };
    const tryIt = (c) => figure && !figure.simple && c ? h("button", { type: "button", class: "link", title: t("people.play"),
      onclick: () => { figure.actions[c]?.setLoop(THREE.LoopRepeat); figure.play(c); } }, "▶") : null;
    return view.uses.map((u) => {
      let control;
      if (!u.many) {
        const pick = h("select", { onchange: () => setUse(u.id, pick.value ? [pick.value] : []) },
          u.required ? null : h("option", { value: "" }, t("people.use_none")), ...names.map((n) => h("option", { value: n }, n)));
        pick.value = u.clips[0] || "";
        control = h("div", { class: "row-buttons" }, pick, tryIt(u.clips[0]));
      } else {
        const shownNames = [...new Set([...u.clips, ...u.auto])];
        const ticks = shownNames.map((n) => h("label", { class: "check small" },
          h("input", { type: "checkbox", checked: u.clips.includes(n), onchange: (e) =>
            setUse(u.id, e.target.checked ? [...u.clips, n] : u.clips.filter((x) => x !== n)) }), ` ${n}`, tryIt(n)));
        const more = h("select", { onchange: () => more.value && setUse(u.id, [...u.clips, more.value]) },
          h("option", { value: "" }, t("people.use_add")), ...names.filter((n) => !shownNames.includes(n)).map((n) => h("option", { value: n }, n)));
        control = h("div", { class: "row-buttons" }, ...ticks, names.length > shownNames.length ? more : null);
      }
      return h("div", { class: "mp-placed" },
        h("div", {}, h("strong", { class: "small" }, t(`use.${u.id}`)), u.required ? h("span", { class: "tag" }, t("people.required")) : null,
          h("span", { class: "small muted" }, ` ${t(`use.${u.id}.when`)}`)),
        names.length ? control : null,
        !u.clips.length ? h("span", { class: u.required ? "small warn" : "small muted" }, u.required ? t("people.use_missing") : t("people.use_empty")) : null,
        u.chosen ? h("span", { class: "small muted" }, `${t("people.use_chosen")} · `,
          h("button", { type: "button", class: "link", onclick: () => setUse(u.id, null) }, t("people.use_auto"))) : null);
    });
  }

  // A file of actions to add: what is in it first, then added, on the right.
  async function addActions(file) {
    if (layer.hidden) await open("actions"); // chosen from the side panel
    drawerBox.replaceChildren(view, side);
    whoBar.replaceChildren();
    peopleGal.openWith(drawerBox);
    let seen;
    try {
      seen = await upload("POST", "/api/actions/look", file);
      if (!seen.clips.length) throw new Error(t("people.file_no_actions"));
    } catch (err) { alert(err.message); return peopleGal.select("actions"); }
    fill(side, h("h3", {}, t("people.add_batch")),
      h("p", { class: "small" }, t("people.batch_brings", { file: file.name, n: seen.clips.length }), hint(t("people.arrow_hint_batch"))),
      clipList(seen.clips, seen.replaces, seen.used_in),
      seen.replaces.length ? h("p", { class: "small muted" }, t("people.replaces", { n: seen.replaces.length })) : null,
      h("p", { class: "small muted mp-note" }),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: async () => {
          side.querySelector(".mp-note")?.replaceChildren(t("people.sending_big", { file: file.name }));
          try {
            await upload("POST", `/api/actions?name=${encodeURIComponent(file.name.replace(/\.glb$/i, ""))}`, file);
          } catch (err) { alert(err.message); }
          await refreshPeople("actions");
        } }, t("models.add")),
        h("button", { type: "button", onclick: () => peopleGal.select("actions") }, t("people.cancel"))));
  }

  // The actions everyone shares: the library's batches, adding one, what plays when, each action played on someone.
  async function showActions() {
    picked = "actions";
    shown.clear();
    marks.clear();
    figure = null;
    viewNote.textContent = "";
    const view = actionsView;
    const names = lib ? lib.clips.map((c) => c.name).sort() : [];
    const actor = family().find((m) => m.avatar);
    if (lib && actor) {
      figure = new Figure(actor);
      await figure.load(lib);
      figure.playUse("idle");
      shown.add(figure.root);
      look(0.8, 1.45, 0.8);
      viewNote.textContent = t("people.clip_hint", { name: actor.name });
    }
    const batches = view.batches.slice().reverse().map((b) => h("div", { class: "mp-placed" },
      h("strong", { class: "small" }, b.name),
      h("span", { class: "small muted" }, t("people.batch_line", { n: b.clips.length, date: new Date(b.added * 1000).toLocaleDateString() }) +
        (b.replaced.length ? t("people.batch_replaced", { n: b.replaced.length }) : "")),
      h("div", { class: "row-buttons" }, h("button", { type: "button", class: "danger", onclick: async () => {
        if (!confirm(t("people.batch_delete_ask", { name: b.name, n: b.clips.length }))) return;
        try {
          await api("DELETE", `/api/actions/${b.id}`);
        } catch (err) { alert(err.message); }
        await refreshPeople("actions");
      } }, t("people.batch_delete")))));
    fill(side,
      h("h3", {}, `📦 ${t("people.library")}`),
      h("p", { class: "small muted mp-note" }, lib ? t("people.library_all", { n: names.length }) : t("people.library_empty")),
      view.missing.length ? h("p", { class: "small warn" }, t("people.missing", { uses: view.missing.map(useWord).join(t("list.sep")) })) : null,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => actionsIn.click() }, t("people.upload_actions")), hint(t("people.library_hint"))),
      h("h4", {}, t("people.uses"), hint(t("people.uses_hint"))),
      ...usesBox(view, names),
      batches.length ? h("h4", {}, t("people.batches")) : null,
      ...batches);
  }

  // ---- 模型库: the models folder, by the folders in it, with the owner's tags on them ----

  let stock = null; // what the home found there: { root, usual, named, there, more, lost, models, tags, suggested }
  let libFolder = null; // the folder being looked at; ALL: every folder
  let libTag = null; // the tag looked for: null any, NONE no tag yet, else the word
  let libNote = ""; // what the last press did, said once
  let libMoving = false; // the owner is naming another place for the folder: { typed, why } once one was refused
  const libChosen = new Set(); // the models ticked, by id: what the next tag goes on
  const ALL = "\u0000all", NONE = "\u0000none";
  // A card's picture is drawn only when the card comes into sight: there may be a thousand of them.
  function lazyPictures() {
    return new IntersectionObserver((seen, watcher) => {
      for (const s of seen) {
        if (!s.isIntersecting) continue;
        watcher.unobserve(s.target);
        const m = s.target.model;
        thumb({ thumb: m.thumb, thumb_key: m.thumb_key, mount: "floor", model: { kit: "lib", path: m.path, box: m.box, scale: m.scale } },
          data.palettes).then((src) => { if (src) s.target.src = src; });
      }
    }, { rootMargin: "200px" });
  }
  const inSight = lazyPictures();
  // A home not started again since tags could be put on sends none: the page works without them till then.
  function tidy(got) {
    got.tags ??= [];
    got.suggested ??= [];
    for (const m of got.models) m.tags ??= [];
    return got;
  }
  // A model's picture, drawn when it comes into sight; a model no longer in the folder is a question mark.
  function modelPic(m, watcher) {
    if (!m) return h("div", { class: "gal-thumb mp-pic-gone", title: t("plant.gone_model") }, "?");
    const pic = h("img", { class: "gal-thumb", alt: "", draggable: "false" });
    pic.model = m;
    watcher.observe(pic);
    return pic;
  }

  async function addFromLibrary(body) {
    try {
      const got = await api("POST", "/api/library/add", body);
      stock = got;
      const why = got.passed.length ? t("library.passed", { a: got.passed.length, b: [...new Set(got.passed.map((p) => p.why))].join("；") }) : "";
      libNote = [got.added.length ? t("library.added_n", { a: got.added.length }) : "", why].filter(Boolean).join(" ");
      if (got.added.length) {
        await load(); // they are kinds now: on the furniture wall, and on the shelf in 布置
        changed();
      }
    } catch (err) {
      libNote = err.message;
    }
    libraryList();
  }

  async function retag(body) {
    try {
      stock = await api("PUT", "/api/library/tags", body);
    } catch (err) {
      libNote = err.message;
    }
    libraryList();
  }

  function libraryCard(m) {
    const [w, tall, d] = m.size;
    const state = m.figure ? h("span", { class: "tag", title: t("library.figure_hint") }, t("library.figure"))
      : m.kind ? h("span", { class: "tag ok" }, t("library.is_furniture"))
      : h("button", { type: "button", onclick: () => addFromLibrary({ ids: [m.id] }) }, t("library.add"));
    const tick = h("input", { type: "checkbox", class: "mp-lib-tick", "aria-label": t("library.tick", { a: m.name }) });
    tick.checked = libChosen.has(m.id);
    const card = h("div", { class: `gal-card mp-lib-card${tick.checked ? " on" : ""}`, title: m.path }, tick, modelPic(m, inSight),
      h("span", { class: "gal-name" }, m.name),
      h("span", { class: "small muted" }, t("library.size", { a: w, b: d, c: tall })),
      m.tags.length ? h("div", { class: "mp-lib-tags" }, ...m.tags.map((word) => h("span", { class: "tag" }, word,
        h("button", { type: "button", class: "mp-tag-off", title: t("library.untag", { a: word }),
          onclick: () => retag({ ids: [m.id], remove: [word] }) }, "×")))) : null,
      state);
    tick.addEventListener("change", () => {
      if (tick.checked) libChosen.add(m.id);
      else libChosen.delete(m.id);
      card.classList.toggle("on", tick.checked);
      tagBar.redraw();
    });
    return card;
  }

  // What the next tag goes on: the ticked models, or else every one shown.
  const tagBar = { el: h("div", { class: "mp-lib-tagbar" }), shown: [], redraw() {} };
  tagBar.redraw = () => {
    const byId = new Map(stock.models.map((m) => [m.id, m]));
    const on = libChosen.size ? [...libChosen].filter((id) => byId.has(id)) : tagBar.shown.map((m) => m.id);
    const words = [...new Set([...stock.suggested, ...stock.tags.map((x) => x.name)])];
    const put = async (word, all) => {
      if (!libChosen.size && on.length > 1 && !all && !confirm(t("library.tag_all_ask", { a: on.length, b: word }))) return;
      await retag({ ids: on, [all ? "remove" : "add"]: [word] });
    };
    const fresh = h("input", { type: "text", maxlength: String(stock.tag_max || 8), placeholder: t("library.new_tag"), class: "mp-tag-new" });
    const putFresh = () => { if (fresh.value.trim()) put(fresh.value.trim(), false); };
    fresh.addEventListener("keydown", (e) => { if (e.key === "Enter") putFresh(); });
    fill(tagBar.el,
      h("span", { class: "small" }, libChosen.size ? t("library.tag_ticked", { a: on.length }) : t("library.tag_shown", { a: on.length })),
      ...words.map((word) => {
        const all = on.length > 0 && on.every((id) => byId.get(id).tags.includes(word)); // on all of them: pressing takes it off
        return h("button", { type: "button", class: `mp-tag-chip${all ? " on" : ""}`, disabled: !on.length,
          title: all ? t("library.untag", { a: word }) : t("library.tag_with", { a: word }), onclick: () => put(word, all) }, word);
      }),
      fresh,
      h("button", { type: "button", disabled: !on.length, onclick: putFresh }, t("library.tag_add")),
      libChosen.size ? h("button", { type: "button", class: "link", onclick: () => { libChosen.clear(); libraryList(); } }, t("library.untick")) : null,
      tagBar.shown.length ? h("button", { type: "button", class: "link", onclick: () => {
        for (const m of tagBar.shown) libChosen.add(m.id);
        libraryList();
      } }, t("library.tick_all")) : null);
  };

  // Where the folder is: the owner's to say, by its full path on the machine the home runs on (a page cannot
  // browse that machine's folders, and may be open on another one).
  function libraryPlace() {
    if (!libMoving) {
      return h("div", { class: "row-buttons" },
        h("span", { class: "small muted" }, t("library.where", { a: stock.root })),
        h("button", { type: "button", onclick: () => { libMoving = {}; libraryList(); } }, t("library.move")));
    }
    const path = h("input", { type: "text", value: libMoving.typed ?? stock.root, spellcheck: "false", autocomplete: "off", "aria-label": t("library.move") });
    const refused = libMoving.why;
    const move = async (folder) => {
      try {
        stock = await api("PUT", "/api/library/folder", { folder });
        libMoving = false;
        libFolder = null;
        libNote = t("library.moved", { a: stock.root });
      } catch (err) {
        libMoving = { typed: folder, why: err.message }; // what was typed stays, with why it was not taken
      }
      libraryList();
    };
    path.addEventListener("keydown", (e) => { if (e.key === "Enter") move(path.value); });
    return h("div", { class: "mp-lib-place" },
      h("p", { class: "small muted" }, t("library.move_short"), hint(t("library.move_hint"))),
      h("div", { class: "row-buttons" }, path,
        h("button", { type: "button", class: "primary", onclick: () => move(path.value) }, t("models.save")),
        stock.named ? h("button", { type: "button", title: stock.usual, onclick: () => move("") }, t("library.usual")) : null,
        h("button", { type: "button", onclick: () => { libMoving = false; libraryList(); } }, t("people.cancel"))),
      refused ? h("p", { class: "small warn" }, refused) : null);
  }

  function libraryList() {
    inSight.disconnect();
    tidy(stock);
    const top = libBox.scrollTop; // a tag put on keeps the place in a long folder
    const folders = new Map(); // folder -> how many models lie in it
    for (const m of stock.models) folders.set(m.folder, (folders.get(m.folder) || 0) + 1);
    const names = [...folders.keys()].sort((a, b) => a.localeCompare(b));
    if (libFolder === null || (libFolder !== ALL && !folders.has(libFolder))) libFolder = names[0] ?? "";
    if (libTag && libTag !== NONE && !stock.tags.some((x) => x.name === libTag)) libTag = null;
    const inFolder = libFolder === ALL ? stock.models : stock.models.filter((m) => m.folder === libFolder);
    const here = inFolder.filter((m) => (libTag === null ? true : libTag === NONE ? !m.tags.length : m.tags.includes(libTag)));
    tagBar.shown = here;
    const toAdd = libFolder === ALL ? 0 : here.filter((m) => !m.kind && !m.figure).length;
    const pick = h("select", { onchange: () => { libFolder = pick.value; libNote = ""; libraryList(); } },
      names.length > 1 ? h("option", { value: ALL }, t("library.all_folders", { a: stock.models.length })) : null,
      ...names.map((n) => h("option", { value: n }, `${n || t("library.top_folder")}（${folders.get(n)}）`)));
    pick.value = libFolder;
    const untagged = stock.models.filter((m) => !m.tags.length).length;
    const byTag = h("select", { "aria-label": t("library.by_tag"), onchange: () => {
      libTag = byTag.value === "" ? null : byTag.value;
      libraryList();
    } },
    h("option", { value: "" }, t("library.any_tag")),
    untagged ? h("option", { value: NONE }, t("library.no_tag", { a: untagged })) : null,
    ...stock.tags.map((x) => h("option", { value: x.name }, `${x.name}（${x.n}）`)));
    byTag.value = libTag ?? "";
    const note = libNote;
    libNote = "";
    tagBar.redraw();
    libBox.replaceChildren(
      h("div", { class: "mp-lib-head" },
        libraryPlace(),
        stock.there ? null : h("p", { class: "small warn" }, t("library.away")),
        stock.more ? h("p", { class: "small warn" }, t("library.more")) : null,
        stock.lost.length ? h("p", { class: "small warn" }, t("library.lost", { a: stock.lost.length, b: stock.lost.slice(0, 6).join("、") })) : null,
        h("div", { class: "row-buttons" },
          h("span", { class: "small muted" }, t("library.count", { a: stock.models.length, b: stock.models.filter((m) => m.kind).length })),
          h("button", { type: "button", onclick: async () => { stock = await api("GET", "/api/library?fresh=true"); libraryList(); } }, t("library.look_again"))),
        names.length ? h("div", { class: "row-buttons" }, pick, byTag,
          toAdd ? h("button", { type: "button", class: "primary", onclick: () => addFromLibrary(libTag === null ? { folder: libFolder } : { ids: here.map((m) => m.id) }) },
            t("library.add_folder", { a: toAdd })) : null) : null,
        names.length ? tagBar.el : null,
        note ? h("p", { class: "small" }, note) : null),
      names.length ? (here.length ? h("div", { class: "gal-grid" }, ...here.map(libraryCard)) : h("p", { class: "muted" }, t("library.none_tagged")))
        : h("p", { class: "muted" }, t("library.empty")));
    libBox.scrollTop = top;
  }

  // ---- 植物 (plugins/plants/own.py, lively.md 43): the plants the owner made, each a card from planted to grown,
  // and one made or changed by picking models (by the tags put on them) for its stages, with a line for each ----

  let ownPlants = null; // { plants, groups, limits }; null on a home not started again since plants could be made
  let making = null; // the plant being made: { was, name, steps: [{ m, note, days }], thirst, lasts, size, grown, icon, withered, why }
  let plantNote = "";
  const pickTags = new Set(); // the tags ticked: models with any of them are shown (none ticked: all)
  let pickFind = "";
  const plantSight = lazyPictures(); // the plants' cards, and the stages of the one being made
  const pickSight = lazyPictures(); // the models to pick from
  const COLS = "nookling.plant-cols";
  let cols = 3; // cards in a row: 2, 3 or 4, kept in this browser
  try { cols = [2, 3, 4].includes(Number(localStorage.getItem(COLS))) ? Number(localStorage.getItem(COLS)) : 3; } catch { /* fine */ }
  const PICK_SHOWN = 240; // model cards to pick from at once; more are found by name

  function modelsByPath() {
    return new Map(stock.models.map((m) => [m.path, m]));
  }

  // A plant made before, as the steps of one being changed; or a group of numbered models; or nothing.
  function startMaking(from = {}) {
    const byId = new Map(stock.models.map((m) => [m.id, m])), byPath = modelsByPath();
    let steps;
    if (from.stages) steps = from.stages.map((id) => ({ m: byId.get(id), note: "", days: 2 }));
    else {
      steps = (from.models || []).map((mm, i) => ({ m: byPath.get(mm.path), note: (from.notes || [])[i] || "", days: from.days?.[i] ?? 2 }));
      if (from.withered) steps.push({ m: byPath.get(from.withered.path), note: from.withered_note || "", days: 2 });
    }
    const lost = steps.filter((s) => !s.m).length; // models no longer in the folder: left out, and said
    making = { was: from.models ? from.name : null, name: from.name || "", steps: steps.filter((s) => s.m), thirst: from.thirst ?? 2,
      lasts: from.lasts ?? 7, size: from.size ?? "", grown: from.grown || "", icon: from.icon || "", withered: !!from.withered,
      why: lost ? t("plant.missing", { a: lost }) : "" };
    pickFind = ""; // each plant starts from all the models of the tag
    for (const word of [...pickTags]) if (!stock.tags.some((x) => x.name === word)) pickTags.delete(word);
    if (!pickTags.size && stock.tags.some((x) => x.name === t("plant.tag"))) pickTags.add(t("plant.tag"));
    plantsList();
  }

  function plantCard(p, byPath) {
    const steps = p.models.map((mm, i) => ({ m: byPath.get(mm.path), name: mm.name, note: (p.notes || [])[i] || "", label: `${i + 1}` }));
    if (p.withered) steps.push({ m: byPath.get(p.withered.path), name: p.withered.name, note: p.withered_note || "", label: t("plant.gone_short"), gone: true });
    const strip = h("div", { class: "mp-pc-strip" }, ...steps.map((s, i) => [
      i ? h("span", { class: "mp-pc-arrow", "aria-hidden": "true" }, s.gone ? "·" : "›") : null,
      h("div", { class: `mp-pc-step${s.gone ? " gone" : ""}`, title: `${s.label}. ${s.name}${s.note ? `\n${s.note}` : ""}` },
        modelPic(s.m, plantSight), h("span", { class: "small muted" }, s.label))]));
    const said = steps.filter((s) => s.note);
    const remove = async () => {
      if (!confirm(t("plant.remove_ask", { a: p.name }))) return;
      ownPlants = await api("DELETE", `/api/plants/own?name=${encodeURIComponent(p.name)}`);
      plantsList();
    };
    return h("div", { class: "mp-pc" },
      h("div", { class: "mp-pc-head" }, h("strong", {}, `${p.icon || ""} ${p.name}`),
        h("span", { class: "small muted" }, t("plant.stages_n", { a: p.models.length }))),
      strip,
      h("div", { class: "mp-pc-notes small" }, ...(said.length ? said.map((s) => h("p", {}, h("b", {}, s.label), " ", s.note))
        : [h("p", { class: "muted" }, t("plant.no_notes"))])),
      h("p", { class: "small muted mp-pc-about" }, t("plant.rules", { a: p.days.reduce((x, y) => x + y, 0), b: p.thirst, c: p.lasts })),
      p.missing.length ? h("p", { class: "small warn" }, t("plant.missing", { a: p.missing.length })) : null,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: () => startMaking(p) }, t("plant.change")),
        h("button", { type: "button", class: "link danger", onclick: remove }, t("plant.remove"))));
  }

  function plantsList() {
    plantSight.disconnect();
    tidy(stock);
    if (making) return plantEditor();
    if (!ownPlants) return plantBox.replaceChildren(h("p", { class: "muted" }, t("plant.restart")));
    const byPath = modelsByPath();
    const note = plantNote;
    plantNote = "";
    const colButtons = [2, 3, 4].map((n) => h("button", { type: "button", class: cols === n ? "on" : "", "aria-pressed": String(cols === n),
      onclick: () => { cols = n; try { localStorage.setItem(COLS, String(n)); } catch { /* fine */ } plantsList(); } }, String(n)));
    plantBox.replaceChildren(
      h("div", { class: "mp-lib-head" },
        h("div", { class: "row-buttons" },
          h("button", { type: "button", class: "primary", disabled: !stock.models.length, onclick: () => startMaking() }, t("plant.make")),
          h("span", { class: "small muted mp-pc-cols" }, t("plant.per_row"), h("span", { class: "seg" }, ...colButtons))),
        stock.models.length ? null : h("p", { class: "small warn" }, t("plant.no_models"), " ",
          h("button", { type: "button", class: "link", onclick: () => show("library") }, t("models.tab.library"))),
        note ? h("p", { class: "small" }, note) : null),
      ownPlants.plants.length ? h("div", { class: "mp-pc-grid", style: `--cols: ${cols}` }, ...ownPlants.plants.map((p) => plantCard(p, byPath)))
        : h("p", { class: "muted" }, t("plant.none")));
  }

  // Making one, in three columns: the tags to tick, the models with them (and by name), and its stages in order.
  function plantEditor() {
    const m = making, most = ownPlants.limits.stages[1], noteMax = String(ownPlants.limits.note || 40);
    const stepsEl = h("div", { class: "mp-pe-steps" });
    const pickGrid = h("div", { class: "gal-grid mp-pe-grid" });
    const pickHead = h("div", { class: "mp-pe-pickhead" });
    const tagsEl = h("div", { class: "mp-pe-tags" });
    const why = h("p", { class: "small warn" }, m.why);
    let dragged = -1;

    const growing = () => m.steps.length - (m.withered ? 1 : 0); // the last may be how it looks withered
    function drawSteps() {
      const n = growing();
      if (!m.steps.length) return stepsEl.replaceChildren(h("p", { class: "small muted" }, t("plant.none_yet")));
      stepsEl.replaceChildren(...m.steps.map((s, i) => {
        const gone = i >= n;
        const label = gone ? t("plant.withered_tag") : i === 0 ? t("plant.step_first") : i === n - 1 ? t("plant.step_last", { a: i + 1 }) : t("plant.step_n", { a: i + 1 });
        const note = h("input", { type: "text", maxlength: noteMax, value: s.note, class: "mp-pe-note",
          placeholder: gone ? t("plant.note_gone") : i === 0 ? t("plant.note_first") : i === n - 1 ? t("plant.note_last") : t("plant.note_n") });
        note.addEventListener("input", () => { s.note = note.value; });
        const days = h("input", { type: "number", min: "0.25", max: "30", step: "0.25", value: s.days, class: "mp-plant-num", "aria-label": t("plant.days_to_next") });
        days.addEventListener("input", () => { s.days = days.value; });
        const move = (to) => { m.steps.splice(to, 0, m.steps.splice(i, 1)[0]); drawSteps(); };
        const row = h("div", { class: `mp-pe-step${gone ? " gone" : ""}`, draggable: "true" },
          h("span", { class: "mp-pe-grip", title: t("plant.drag"), "aria-hidden": "true" }, "⠿"),
          modelPic(s.m, plantSight),
          h("div", { class: "mp-pe-main" },
            h("div", { class: "mp-pe-top" }, h("strong", { class: "small" }, label), h("span", { class: "small muted" }, s.m.name)),
            note,
            i < n - 1 ? h("label", { class: "small muted mp-pe-days" }, days, t("plant.days_to_next")) : null),
          h("div", { class: "mp-pe-btns" },
            h("button", { type: "button", class: "link", disabled: i === 0, title: t("plant.up"), onclick: () => move(i - 1) }, "↑"),
            h("button", { type: "button", class: "link", disabled: i === m.steps.length - 1, title: t("plant.down"), onclick: () => move(i + 1) }, "↓"),
            h("button", { type: "button", class: "link danger", title: t("plant.take_out"), onclick: () => { m.steps.splice(i, 1); drawSteps(); drawPick(); } }, "×")));
        // Dragging a row onto another puts it there; inputs inside stay for typing in.
        row.addEventListener("dragstart", (e) => {
          if (e.target.closest?.("input")) return e.preventDefault();
          dragged = i;
          e.dataTransfer.effectAllowed = "move";
          row.classList.add("dragging");
        });
        row.addEventListener("dragend", () => row.classList.remove("dragging"));
        row.addEventListener("dragover", (e) => { if (dragged >= 0) e.preventDefault(); });
        row.addEventListener("drop", (e) => {
          e.preventDefault();
          if (dragged < 0 || dragged === i) return;
          m.steps.splice(i, 0, m.steps.splice(dragged, 1)[0]);
          dragged = -1;
          drawSteps();
        });
        return row;
      }));
    }

    // The models that may be picked: no figures; with any of the tags ticked, and the words written in a name or
    // a folder.
    const matches = () => {
      const word = pickFind.trim().toLowerCase();
      return stock.models.filter((x) => !x.figure && (!pickTags.size || x.tags.some((w) => pickTags.has(w)))
        && (!word || x.name.toLowerCase().includes(word) || x.folder.toLowerCase().includes(word)));
    };
    function drawGrid() {
      pickSight.disconnect();
      const shown = matches(), full = m.steps.length >= most;
      fill(pickGrid,
        ...shown.slice(0, PICK_SHOWN).map((x) => h("button", { type: "button", class: "gal-card mp-pe-pick", title: x.path, disabled: full,
          onclick: () => {
            if (m.steps.length >= most) return;
            m.steps.push({ m: x, note: "", days: 2 });
            drawSteps();
            drawPick();
          } }, modelPic(x, pickSight), h("span", { class: "gal-name" }, x.name))),
        shown.length > PICK_SHOWN ? h("p", { class: "small muted" }, t("plant.more", { a: shown.length - PICK_SHOWN })) : null,
        shown.length ? null : h("p", { class: "small muted" }, t("plant.none_found")));
    }
    // The first column: every tag put on models, a box each; nothing there until a tag is put on one.
    function drawTags() {
      fill(tagsEl, ...stock.tags.map((x) => {
        const box = h("input", { type: "checkbox" });
        box.checked = pickTags.has(x.name);
        box.addEventListener("change", () => {
          if (box.checked) pickTags.add(x.name);
          else pickTags.delete(x.name);
          drawGrid();
        });
        return h("label", { class: "mp-pe-tag" }, box, h("span", {}, x.name), h("span", { class: "small muted" }, String(x.n)));
      }));
    }
    function drawPick() {
      const full = m.steps.length >= most;
      const find = h("input", { type: "search", value: pickFind, placeholder: t("plant.find") });
      find.addEventListener("input", () => { pickFind = find.value; drawGrid(); });
      pickHead.replaceChildren(find,
        h("span", { class: "small muted" }, full ? t("plant.full", { a: most }) : t("plant.how", { a: most })));
      drawGrid();
    }

    const name = h("input", { type: "text", maxlength: String(ownPlants.limits.name), value: m.name, placeholder: t("plant.name"), class: "mp-pe-name" });
    name.addEventListener("input", () => { m.name = name.value; });
    const num = (key, placeholder = "") => {
      const input = h("input", { type: "number", min: "0.2", step: "0.25", value: m[key], placeholder, class: "mp-plant-num" });
      input.addEventListener("input", () => { m[key] = input.value; });
      return input;
    };
    const withered = h("input", { type: "checkbox" });
    withered.checked = m.withered;
    withered.addEventListener("change", () => { m.withered = withered.checked; drawSteps(); });
    const saveButton = h("button", { type: "button", class: "primary" }, t("models.save"));
    const save = async () => {
      const n = growing();
      saveButton.disabled = true; // a slow answer is not a second press
      saveButton.textContent = t("plant.saving");
      why.textContent = "";
      try {
        ownPlants = await api("POST", "/api/plants/own", { name: m.name, stages: m.steps.map((s) => s.m.id), notes: m.steps.map((s) => s.note),
          days: m.steps.slice(0, Math.max(0, n - 1)).map((s) => s.days), thirst: m.thirst, lasts: m.lasts, grown: m.grown, icon: m.icon,
          size: m.size === "" ? null : m.size, withered: m.withered });
        const now = m.name.trim().split(/\s+/).join(" ");
        if (m.was && m.was !== now) ownPlants = await api("DELETE", `/api/plants/own?name=${encodeURIComponent(m.was)}`); // renamed
        plantNote = t("plant.made", { a: now });
        making = null;
        plantsList();
      } catch (err) {
        m.why = err.message;
        why.textContent = m.why;
        why.scrollIntoView({ block: "nearest" });
        saveButton.disabled = false;
        saveButton.textContent = t("models.save");
      }
    };
    saveButton.addEventListener("click", save);
    plantBox.replaceChildren(h("div", { class: "mp-pe" },
      h("section", { class: "mp-pe-tag-side" }, h("strong", {}, t("plant.by_tags")), tagsEl),
      h("section", { class: "mp-pe-pick-side" }, h("strong", {}, t("plant.pick_from")), pickHead, pickGrid),
      h("section", { class: "mp-pe-form" },
        h("strong", {}, m.was ? t("plant.changing", { a: m.was }) : t("plant.making"), hint(t("plant.notes_hint"))),
        name,
        stepsEl,
        h("label", { class: "small mp-pe-check" }, withered, t("plant.withered")),
        h("div", { class: "row-buttons small muted mp-pe-rules" },
          h("label", {}, t("plant.thirst"), num("thirst"), t("plant.days")),
          h("label", {}, t("plant.lasts"), num("lasts"), t("plant.days")),
          h("label", { title: t("plant.size_hint") }, t("plant.size"), num("size", t("plant.auto")), t("plant.times"))),
        why,
        h("div", { class: "row-buttons" },
          saveButton,
          h("button", { type: "button", onclick: () => { making = null; plantsList(); } }, t("people.cancel"))))));
    drawTags();
    drawSteps();
    drawPick();
  }

  // ---- open and close ----

  async function show(which) {
    for (const [name, tab] of Object.entries(tabs)) tab.classList.toggle("on", which === name);
    picked = null;
    shown.clear();
    marks.clear();
    figure = null;
    viewNote.textContent = "";
    whoBar.replaceChildren();
    galBox.hidden = which !== "furniture";
    peopleBox.hidden = which !== "people" && which !== "actions";
    libBox.hidden = which !== "library";
    plantBox.hidden = which !== "plants";
    if (which === "people" || which === "actions") peopleShown = which;
    gal.close();
    peopleGal.close();
    if (which === "furniture") furnitureList();
    else if (which === "library") {
      if (!data) await load(); // the cards' pictures are drawn in the home's colours
      stock = await api("GET", "/api/library");
      libraryList();
    } else if (which === "plants") {
      if (!data) await load();
      stock = await api("GET", "/api/library");
      // A home not started again since plants could be made has no such list.
      ownPlants = await api("GET", "/api/plants/own").catch(() => null);
      making = null;
      plantsList();
    } else await peopleList();
  }
  for (const [name, tab] of Object.entries(tabs)) tab.addEventListener("click", () => show(name));

  // ---- small cards for the side panel: pressing one opens it on the page, where there is room for its 3D ----

  async function peek(which) {
    await load();
    if (which === "furniture") {
      return [smallAdd(t("models.upload"), () => fileIn.click()),
        smallAdd(t("models.tab.library"), () => open("library")), // or many at once, from the models folder
        ...kindItems().map((it) => smallCard(kindCard(it), () => open(which, it.id)))];
    }
    const items = await peopleItems();
    const cards = items.filter((it) => Boolean(it.fig) === (which === "people")).map((it) => smallCard(personCard(it), () => open(which, it.id)));
    return which === "people" ? [smallAdd(t("figures.add"), () => figIn.click()), ...cards]
      : [smallAdd(t("people.add_actions"), () => actionsIn.click()), ...cards];
  }

  async function open(which = "furniture", kind = null) {
    layer.hidden = false;
    await load();
    resize();
    running = true;
    clock.getDelta();
    frame();
    await show(which);
    if (kind && which === "furniture" && kindOf(kind)) gal.select(kind);
    else if (kind && which !== "furniture") peopleGal.select(kind);
  }

  function close() {
    layer.hidden = true;
    running = false;
    document.dispatchEvent(new Event("page-closed")); // the side panel looks again: something may have changed
  }

  return { open, close, peek };
}
