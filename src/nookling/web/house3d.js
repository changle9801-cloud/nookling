// The house in 3D: a cut-away model seen from above at an angle, like a diorama on a table.
//
// Everything is in metres: x to the right, z towards the front of the house (the front door), y up. A grid
// cell is half a metre; a floor is 3 m above the one below. Furniture made of KayKit models is drawn with them
// (one KayKit unit is 0.72 m); kinds the pack lacks are drawn as simple rounded shapes. Each room has a colour
// set: one of the pack's four textures. See docs/n1-house.md.

import * as THREE from "three";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { t } from "/static/i18n.js";
import { DAY, lightAt, mix, seasonAt } from "/static/sky.js";
import { Figure, loadActions, walkGrid, walkPath } from "./people.js";
import { Cat } from "./cat.js";

const CELL = 0.5;
const STOREY = 3;
const WALL_TALL = 2.6, LINTEL = 2.1, LOW = 0.45; // a wall facing the camera is cut down to LOW
const THICK = 0.12; // each room draws its own walls this thick, inside its edge; neighbours' walls meet back to back
const SILL = 0.9, WINDOW_TOP = 2.0, WINDOW = 1.1; // windows on outside walls
const MODELS = "/static/models/"; // a pack's folder, then the model; KayKit's furniture is named without its folder
const KAYKIT_UNIT = 0.72; // metres to one unit of a KayKit (or Tiny Treats) model
const FALL_FROM = 9; // metres: how high what falls through the air starts
const RAIN_STREAK = 0.5; // metres: how long a streak of rain is drawn
const PRINTS_KEPT = 400; // footprints in the snow drawn at once; the oldest go first
const CAT_CAME = 20; // seconds: a cat that came no longer ago than this is seen to walk in (lively.md, 70)
const LAWN_LIFT = 0.03; // metres: a garden's grass lies this much above a room's floor
// Where it goes in answer to someone, by what it does: metres from her feet (negative), or further off than it sat.
// Stroked or played with it is within her reach: her hand comes out about that far.
const CAT_GOES = { come: -0.45, eat: -0.5, purr: -0.42, roll: -0.45, play: -0.55, ask: -0.4, back: 0.9, startle: 1.8, rub: -0.35, wants: -0.38 };
const CAT_BESIDE = 0.35, CAT_INSIDE = 0.45; // metres: from the piece it sits by; from the garden's edge at least
// Furniture on the move. A piece that was moved goes to its new place at about a walking pace; one that is carried
// rides above her head, shrunk until it is no wider than this, so that a bed gets through a doorway.
const SLIDE_SPEED = 1.4, SLIDE_SHORTEST = 0.45, SLIDE_LONGEST = 2.4; // metres a second; seconds
const OVERHEAD = 1.55, CARRIED_SPAN = 1.0; // metres
const CARRIED_LONGEST = 240000; // milliseconds: nothing more heard of it, and it is back where it stood
const LIGHT_FADE_SECONDS = 2.4;
const DOOR_NEAR = 1.5; // metres: a door to the outside opens for someone walking this near it
const OUTWARD = { back: [0, -1], front: [0, 1], left: [-1, 0], right: [1, 0] };
const WALL_TURN = { back: 0, right: 90, front: 180, left: 270 };
const COLORS = {
  wall: "#f4ede3", cap: "#fffaf3", grass: "#9ccc7f", grassDark: "#7fb069", soil: "#b98a5e", path: "#e9dfcf",
  trunk: "#8a5a3b", leaves: ["#6aaa5c", "#7cb867", "#5c9a52"], frame: "#a8714a", door: "#8b5a3c", glass: "#cfe8f2",
};
// Floors by room, unless the owner chose one: wood, tiles in the kitchen, a soft carpet in the games room.
// The floor a room has by what it is for (the owner's own colour comes first).
const FLOOR_LOOK = {
  living: "wood", study: "wood", kitchen: "tiles", fun: "carpet", storage: "plain", hall: "pale", garden: "grass",
  dining: "tiles", tea: "wood", music: "carpet", workshop: "plain", gym: "plain", guest: "bedroom", bedroom: "bedroom",
  bathroom: "tiles",
};

const turnedSize = ([w, d], turn) => (turn === 90 || turn === 270 ? [d, w] : [w, d]);
const rad = (deg) => (deg * Math.PI) / 180;

// A seeded random, so the garden is the same every time the house is drawn.
function dice(seed) {
  let s = seed >>> 0 || 1;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}

// ---------- materials and simple shapes ----------

const materials = new Map();
function mat(color, extra = {}) {
  const key = `${color}|${JSON.stringify(extra)}`;
  if (!materials.has(key)) materials.set(key, new THREE.MeshStandardMaterial({ color, roughness: 0.85, ...extra }));
  return materials.get(key);
}

function shadows(o, cast = true) {
  o.traverse((m) => {
    if (m.isMesh) {
      m.castShadow = cast;
      m.receiveShadow = true;
    }
  });
  return o;
}

function box(w, h, d, color, x = 0, y = 0, z = 0) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), typeof color === "string" ? mat(color) : color);
  m.position.set(x, y + h / 2, z);
  return shadows(m);
}

// A box with rounded edges, in the soft style of the KayKit pieces.
const rounded = new Map();
function soft(w, h, d, color, x = 0, y = 0, z = 0, r = 0.05) {
  const key = [w, h, d, r].map((v) => v.toFixed(3)).join();
  if (!rounded.has(key)) {
    const rr = Math.min(r, w / 2 - 0.001, h / 2 - 0.001, d / 2 - 0.001);
    const shape = new THREE.Shape();
    const [hw, hh] = [w / 2 - rr, h / 2 - rr];
    shape.moveTo(-hw, -hh);
    shape.lineTo(hw, -hh);
    shape.lineTo(hw, hh);
    shape.lineTo(-hw, hh);
    shape.closePath();
    const g = new THREE.ExtrudeGeometry(shape, {
      depth: Math.max(0.001, d - 2 * rr), bevelEnabled: true, bevelThickness: rr, bevelSize: rr, bevelSegments: 2,
      curveSegments: 3,
    });
    g.translate(0, 0, -(d - 2 * rr) / 2);
    rounded.set(key, g);
  }
  const m = new THREE.Mesh(rounded.get(key), mat(color));
  m.position.set(x, y + h / 2, z);
  return shadows(m);
}

function cylinder(r, h, color, x = 0, y = 0, z = 0, segments = 16) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, segments), mat(color));
  m.position.set(x, y + h / 2, z);
  return shadows(m);
}

// ---------- textures drawn on a canvas: floors, and the soft dark patch under furniture ----------

function canvasTexture(size, draw, repeat = true) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  draw(c.getContext("2d"), size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  if (repeat) t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 4;
  return t;
}

const floorTextures = {};
function floorTexture(look) {
  if (floorTextures[look]) return floorTextures[look];
  const draw = {
    wood: (g, n) => planks(g, n, ["#d9a877", "#d29e6c", "#dcae80", "#cf9a66"], "#b98a5c"),
    pale: (g, n) => planks(g, n, ["#ead6bb", "#e5cfb1", "#eedcc4"], "#d8c0a0"),
    bedroom: (g, n) => planks(g, n, ["#e3bf93", "#ddb688", "#e8c79e"], "#c9a378"),
    tiles: (g, n) => {
      const k = n / 4;
      for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) {
        g.fillStyle = (i + j) % 2 ? "#eef1ee" : "#dfe7e2";
        g.fillRect(i * k, j * k, k, k);
      }
      g.strokeStyle = "#c9d3cd";
      g.lineWidth = 2;
      for (let i = 0; i <= 4; i++) {
        g.beginPath(); g.moveTo(i * k, 0); g.lineTo(i * k, n); g.stroke();
        g.beginPath(); g.moveTo(0, i * k); g.lineTo(n, i * k); g.stroke();
      }
    },
    carpet: (g, n) => {
      g.fillStyle = "#d8cbe6";
      g.fillRect(0, 0, n, n);
      const r = dice(7);
      for (let i = 0; i < 900; i++) {
        g.fillStyle = r() < 0.5 ? "#cfc1df" : "#e0d5ec";
        g.fillRect(r() * n, r() * n, 2, 2);
      }
    },
    plain: (g, n) => {
      g.fillStyle = "#ddd6cc";
      g.fillRect(0, 0, n, n);
    },
  }[look];
  floorTextures[look] = canvasTexture(256, draw);
  return floorTextures[look];
}

function planks(g, n, tones, line) {
  const rows = 8, h = n / rows, r = dice(3);
  for (let i = 0; i < rows; i++) {
    let x = -r() * n * 0.5;
    while (x < n) {
      const w = n * (0.35 + r() * 0.4);
      g.fillStyle = tones[Math.floor(r() * tones.length)];
      g.fillRect(x, i * h, w, h);
      g.fillStyle = line;
      g.fillRect(x, i * h, 2, h);
      x += w;
    }
    g.fillRect(0, i * h, n, 2);
  }
}

let blobTexture = null;
function blob() {
  blobTexture ??= canvasTexture(128, (g, n) => {
    const grad = g.createRadialGradient(n / 2, n / 2, n * 0.1, n / 2, n / 2, n / 2);
    grad.addColorStop(0, "rgba(60,40,25,0.42)");
    grad.addColorStop(1, "rgba(60,40,25,0)");
    g.fillStyle = grad;
    g.fillRect(0, 0, n, n);
  }, false);
  return blobTexture;
}

// A soft shadow on the floor round a piece's foot, standing in for ambient occlusion: cheap, and on phones too.
function contactShadow(w, d) {
  const m = new THREE.Mesh(
    new THREE.PlaneGeometry(w + 0.5, d + 0.5),
    new THREE.MeshBasicMaterial({ map: blob(), transparent: true, depthWrite: false }),
  );
  m.rotation.x = -Math.PI / 2;
  m.position.y = 0.012;
  m.renderOrder = 1;
  m.raycast = () => {}; // never what a seat is measured on
  return m;
}

// ---------- KayKit models ----------

const loader = new GLTFLoader();
const models = new Map(); // file -> promise of its scene
const palettes = new Map(); // palette key -> the shared material using its texture
const textureLoader = new THREE.TextureLoader();

function loadModel(file) {
  const path = file.includes("/") ? file : `kaykit/${file}`;
  if (!models.has(file)) models.set(file, loader.loadAsync(`${MODELS}${path}.gltf`).then((g) => g.scene));
  return models.get(file);
}

export function paletteMaterial(key, sets) {
  if (!palettes.has(key)) {
    const t = textureLoader.load(`${MODELS}kaykit/${(sets[key] || sets.base).texture}`);
    t.colorSpace = THREE.SRGBColorSpace;
    t.flipY = false; // as glTF textures are
    palettes.set(key, new THREE.MeshStandardMaterial({ map: t, roughness: 0.6, metalness: 0 }));
  }
  return palettes.get(key);
}

// A kind drawn with KayKit models, in its own space: footprint centred on the origin, standing on y = 0 (a
// piece on a wall: its back at z = 0, its bottom at y = 0).
// The owner's own kind: a model they uploaded, at its scale, centred on its footprint, standing on y = 0.
const ownModels = new Map();
// Where a model that lies in the home's models folder (library.py) is read from: its path there, each part made
// safe for an address, so a .gltf's own .bin and textures are found beside it.
export function libraryUrl(path) {
  return `/api/library/files/${path.split("/").map(encodeURIComponent).join("/")}`;
}

function modelFrom(from) {
  if (!ownModels.has(from)) ownModels.set(from, loader.loadAsync(from).then((g) => g.scene));
  return ownModels.get(from);
}

// A model in the models folder, by its path there (read once).
function libraryModel(path) {
  return modelFrom(libraryUrl(path));
}

export async function glbPiece(kind, onWall = false) {
  const { file, path, box, scale } = kind.model;
  const from = kind.model.kit === "lib" ? libraryUrl(path) : `/api/kinds/models/${file}`;
  const scene = (await modelFrom(from)).clone(true);
  const [x0, y0, z0, x1, , z1] = box;
  const g = new THREE.Group();
  scene.scale.setScalar(scale);
  // On a wall its back is against the wall, its front towards the room (as the KayKit ones are).
  scene.position.set(-((x0 + x1) / 2) * scale, -y0 * scale, (onWall ? -z0 : -(z0 + z1) / 2) * scale);
  g.add(shadows(scene));
  return g;
}

// Any kind with a model: KayKit parts, or the owner's own.
export function modelPiece(kind, palette, onWall) {
  const whole = kind.model.kit === "glb" || kind.model.kit === "lib"; // one model of its own, not KayKit parts
  return whole ? glbPiece(kind, onWall) : kayKitPiece(kind, palette, onWall);
}

// Where on a frame its picture goes (lively.md, 54), as the owner set it on the model page: parts of its front,
// left to right and bottom to top, how far in from the front, and whether the picture fills it or shows whole.
export const PICTURE_AREA = { x0: 0.1, y0: 0.1, x1: 0.9, y1: 0.9, depth: 0, fit: "cover" };

// That area in the frame's own space, from its bounds (``face``).
export function pictureSpot(face, area) {
  const a = { ...PICTURE_AREA, ...(area || {}) };
  const W = face.max.x - face.min.x, H = face.max.y - face.min.y, D = face.max.z - face.min.z;
  return { w: W * (a.x1 - a.x0), tall: H * (a.y1 - a.y0), x: face.min.x + (W * (a.x0 + a.x1)) / 2,
    y: face.min.y + (H * (a.y0 + a.y1)) / 2, z: face.max.z - D * a.depth + 0.006, fit: a.fit };
}

// A picture on its plane: cut to the area's shape from the middle (cover), or the plane narrowed to the
// picture's own shape inside the area (contain). Never stretched.
export function fitPicture(plane, tex, spot) {
  const shape = tex.image.width / tex.image.height, room = spot.w / spot.tall;
  tex.repeat.set(1, 1);
  tex.offset.set(0, 0);
  plane.scale.set(1, 1, 1);
  if (spot.fit === "contain") {
    if (shape > room) plane.scale.y = room / shape;
    else plane.scale.x = shape / room;
  } else if (shape > room) {
    tex.repeat.set(room / shape, 1);
    tex.offset.set((1 - room / shape) / 2, 0);
  } else {
    tex.repeat.set(1, shape / room);
    tex.offset.set(0, (1 - shape / room) / 2);
  }
}

async function kayKitPiece(kind, palette, onWall) {
  const g = new THREE.Group();
  const [x0, y0, z0, x1, , z1] = kind.model.box;
  const unit = 0.72;
  const inner = new THREE.Group();
  inner.scale.setScalar(unit);
  inner.position.set(-((x0 + x1) / 2) * unit, -y0 * unit, onWall ? -z0 * unit : -((z0 + z1) / 2) * unit);
  g.add(inner);
  // What grows in it (a plant in its bed) is kept apart, so it can change size while the bed stays as it is.
  const grows = kind.model.grows || [];
  const stands = [];
  await Promise.all(kind.model.parts.map(async (part, index) => {
    const scene = (await loadModel(part.file)).clone(true);
    // The room's colour set is KayKit Furniture Bits' own; another pack's models keep the colours they came with.
    if (!part.file.includes("/")) scene.traverse((m) => { if (m.isMesh) m.material = palette; });
    scene.scale.set(...part.scale);
    scene.rotation.y = rad(-part.turn);
    if (grows.includes(index)) {
      // It grows from where it stands: a group sits there, the model at the group's own origin.
      const stand = new THREE.Group();
      stand.position.set(...part.at);
      stand.add(shadows(scene));
      inner.add(stand);
      stands.push(stand);
    } else {
      scene.position.set(...part.at);
      inner.add(shadows(scene));
    }
  }));
  if (stands.length) g.userData.stands = stands;
  return g;
}

// ---------- what the pack lacks: simple shapes in the same soft style ----------
// Each draws a kind in its own space: W wide (x), D deep (z), H high, centred, the front towards +z.

const SHAPES = {
  fridge: (g, W, D, H, c) => {
    g.add(soft(W * 0.9, H, D * 0.85, c, 0, 0, 0, 0.08));
    g.add(soft(W * 0.86, 0.02, 0.02, "#cfd8dc", 0, H * 0.62, D * 0.43, 0.005));
    for (const y of [H * 0.35, H * 0.8]) g.add(soft(0.04, 0.3, 0.04, "#b0bec5", W * 0.32, y, D * 0.44, 0.015));
  },
  counter: (g, W, D, H, c) => {
    g.add(soft(W, H - 0.06, D * 0.9, "#c8a27a", 0, 0, -D * 0.05, 0.04));
    g.add(soft(W + 0.02, 0.06, D, "#f2efe9", 0, H - 0.06, 0, 0.02));
    for (let i = 0; i < Math.floor(W / 0.6); i++) {
      g.add(soft(0.5, H - 0.25, 0.02, "#d7b48c", -W / 2 + 0.3 + i * 0.6, 0.1, D * 0.4, 0.01));
    }
    g.add(soft(0.5, 0.04, D * 0.6, "#9eaab0", W * 0.25, H, 0, 0.02)); // the hob
    g.add(cylinder(0.11, 0.12, "#d9822b", W * 0.25, H + 0.04, 0));
  },
  tv: (g, W, D, H, c, piece) => {
    const lift = piece.wall ? 0 : 0.55, z = piece.wall ? -D / 2 + 0.05 : -0.05;
    if (!piece.wall) {
      g.add(soft(W * 0.87, 0.5, D, "#b5754f", 0, 0, 0, 0.05));
      g.add(soft(0.5, 0.1, 0.3, "#eeeeee", W * 0.3, 0.5, 0.05, 0.03)); // a game console
    }
    g.add(soft(W * 0.8, 1.25, 0.1, c, 0, lift, z, 0.04));
    g.add(box(W * 0.75, 1.1, 0.02, new THREE.MeshStandardMaterial({ color: "#5b6c9e", emissive: "#2c3a66", roughness: 0.3 }),
      0, lift + 0.07, z + 0.055));
  },
  bookshelf: (g, W, D, H, c) => {
    g.add(soft(W, H, D, "#b5754f", 0, 0, -0.02, 0.03));
    const books = ["#e57373", "#64b5f6", "#81c784", "#ffd54f", "#ba68c8", "#4fa3e0", "#f5c242"];
    const r = dice(11);
    for (let s = 0; s < 4; s++) {
      g.add(box(W - 0.08, 0.03, D - 0.04, "#9a5f3e", 0, 0.12 + s * 0.46, 0.02));
      let x = -W / 2 + 0.1;
      while (x < W / 2 - 0.3) {
        const w = 0.06 + r() * 0.05, h = 0.26 + r() * 0.12;
        if (r() > 0.15) g.add(box(w, h, D * 0.7, books[Math.floor(r() * books.length)], x + w / 2, 0.15 + s * 0.46, D * 0.1));
        x += w + 0.01;
      }
    }
  },
  wardrobe: (g, W, D, H, c) => {
    g.add(soft(W, H, D, "#c08a63", 0, 0, 0, 0.05));
    g.add(box(0.02, H * 0.88, 0.02, "#9a5f3e", 0, H * 0.06, D / 2 + 0.005));
    for (const side of [-1, 1]) g.add(soft(0.04, 0.22, 0.04, "#f5c242", side * 0.1, H * 0.5, D / 2 + 0.02, 0.015));
  },
  boxes: (g, W, D, H, c) => {
    for (const [dx, dz, h, y] of [[-0.35, -0.35, 0.6, 0], [0.4, -0.35, 0.7, 0], [-0.35, 0.4, 0.55, 0], [-0.35, -0.35, 0.45, 0.6]]) {
      g.add(soft(0.65, h, 0.65, "#d2a974", dx, y, dz, 0.03));
      g.add(box(0.66, 0.01, 0.12, "#efdcb5", dx, y + h, dz));
    }
  },
  // The cat's bowl: a low dish with something in it. Its bed: a cushion with a raised rim, open at the front.
  cat_bowl: (g, W, D, H, c) => {
    const r = Math.min(W, D) * 0.22;
    g.add(cylinder(r, H, c, 0, 0, 0, 20));
    g.add(cylinder(r * 0.78, 0.012, "#8d6e63", 0, H - 0.004, 0, 20));
  },
  cat_bed: (g, W, D, H, c) => {
    const r = Math.min(W, D) * 0.46;
    g.add(cylinder(r, H * 0.45, c, 0, 0, 0, 24));
    const rim = new THREE.Mesh(new THREE.TorusGeometry(r * 0.86, r * 0.16, 10, 28, Math.PI * 1.6), mat(c));
    rim.rotation.set(-Math.PI / 2, 0, Math.PI * 0.7);
    rim.position.y = H * 0.62;
    g.add(shadows(rim));
    g.add(cylinder(r * 0.74, 0.02, "#fff3e0", 0, H * 0.45, 0, 24));
  },
  beanbag: (g, W, D, H, c) => {
    const m = new THREE.Mesh(new THREE.SphereGeometry(Math.min(W, D) * 0.48, 20, 14), mat(c));
    m.scale.y = (H * 1.3) / (Math.min(W, D) * 0.96);
    m.position.y = H * 0.55;
    g.add(shadows(m));
  },
  plant: (g, W, D, H, c) => {
    const r = Math.min(W, D);
    g.add(cylinder(r * 0.22, H * 0.32, "#d9822b", 0, 0, 0, 20));
    const leaves = new THREE.Mesh(new THREE.IcosahedronGeometry(r * 0.42, 1), mat(c, { flatShading: true }));
    leaves.position.y = H * 0.68;
    leaves.scale.y = 1.2;
    g.add(shadows(leaves));
  },
  clock: (g, W, D, H, c) => {
    const r = Math.min(W * 0.5, H) / 2, z = -D / 2;
    const face = cylinder(r, 0.05, c, 0, 0, 0, 28);
    face.rotation.x = Math.PI / 2;
    face.position.set(0, r, z + 0.03);
    const dial = cylinder(r * 0.82, 0.02, "#fbf8f2", 0, 0, 0, 28);
    dial.rotation.x = Math.PI / 2;
    dial.position.set(0, r, z + 0.06);
    const hand = box(0.025, r * 0.6, 0.01, "#3b322c", 0, r, z + 0.075);
    g.add(face, dial, hand);
  },
  stairs: (g, W, D, H, c) => {
    const n = 12;
    for (let i = 0; i < n; i++) {
      g.add(soft(W, (H * (i + 1)) / n, D / n, i % 2 ? "#c08a63" : "#b5754f", 0, 0, D / 2 - ((i + 0.5) * D) / n, 0.02));
    }
    for (const side of [-1, 1]) g.add(box(0.05, 0.9, D, "#8b5a3c", side * (W / 2 - 0.03), H * 0.5, 0));
  },
};

export function shapePiece(kind, piece) {
  const g = new THREE.Group();
  const [w, d] = kind.size;
  (SHAPES[kind.template] || ((gg, W, D, H, c) => gg.add(soft(W, H, D, c))))(
    g, w * CELL, d * CELL, kind.height, piece.color || kind.color, piece,
  );
  return g;
}

// ---------- small things left on furniture (belongings.py) ----------
// A few plain shapes in the colour of whoever left it. Each stands on y = 0 about its own middle, and is drawn half
// as big again as life, like the pack's own mugs and books, so it can be made out from across the room.

const PAGE = "#fbf6ea";

function ball(r, color, x, y, z) {
  const m = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), mat(color));
  m.position.set(x, y, z);
  return shadows(m);
}

const LEFT = {
  book: (g, c) => {
    g.add(soft(0.2, 0.012, 0.27, c, 0, 0, 0, 0.004), box(0.186, 0.026, 0.256, PAGE, 0.005, 0.012, 0));
    g.add(soft(0.2, 0.012, 0.27, c, 0, 0.038, 0, 0.004));
    g.add(box(0.022, 0.003, 0.07, "#e57373", 0.04, 0.03, 0.14)); // a ribbon marking the page
  },
  cup: (g, c) => {
    g.add(cylinder(0.05, 0.1, c), cylinder(0.041, 0.004, "#6d4c41", 0, 0.098, 0));
    g.add(soft(0.016, 0.06, 0.03, c, 0.06, 0.02, 0, 0.006));
  },
  paper: (g, c) => {
    const under = box(0.21, 0.003, 0.29, PAGE, 0.015, 0, 0.01);
    under.rotation.y = 0.25;
    g.add(under, box(0.21, 0.003, 0.29, "#ffffff", 0, 0.004, 0));
    for (const z of [-0.08, -0.03, 0.02]) g.add(box(0.14, 0.001, 0.012, c, -0.01, 0.007, z)); // what she wrote
    const pen = box(0.014, 0.014, 0.15, "#4a4541", 0.13, 0, 0.03);
    pen.rotation.y = -0.5;
    g.add(pen);
  },
  box: (g, c) => {
    g.add(soft(0.2, 0.12, 0.16, c, 0, 0, 0, 0.015), box(0.03, 0.124, 0.164, PAGE, 0, 0, 0));
    g.add(box(0.204, 0.124, 0.03, PAGE, 0, 0, 0));
  },
  toy: (g, c) => {
    g.add(ball(0.075, c, 0, 0.07, 0), ball(0.055, c, 0, 0.175, 0.01));
    for (const side of [-1, 1]) g.add(ball(0.022, c, side * 0.04, 0.225, 0), ball(0.03, c, side * 0.075, 0.08, 0.03));
    for (const side of [-1, 1]) g.add(ball(0.008, "#3b322c", side * 0.02, 0.185, 0.06));
  },
  bottle: (g, c) => {
    g.add(cylinder(0.038, 0.15, c), cylinder(0.016, 0.05, c, 0, 0.15, 0), cylinder(0.02, 0.016, PAGE, 0, 0.2, 0));
    g.add(cylinder(0.039, 0.05, PAGE, 0, 0.05, 0));
  },
  frame: (g, c) => {
    const stand = new THREE.Group();
    stand.add(soft(0.17, 0.21, 0.02, c, 0, 0, 0, 0.008), box(0.13, 0.17, 0.004, PAGE, 0, 0.02, 0.011));
    stand.rotation.x = -0.22;
    g.add(stand, box(0.03, 0.12, 0.012, c, 0, 0, -0.045));
  },
};

export function leftThing(item) {
  const g = new THREE.Group();
  (LEFT[item.form] || LEFT.box)(g, item.color || "#c9b79c");
  g.scale.setScalar(1.5);
  g.rotation.y = rad(((item.id * 47) % 50) - 25); // put down by hand, not squared up
  return g;
}

// ---------- the view ----------

export class HouseView {
  // stage: the element the picture fills. quality: "high" or "low".
  constructor(stage, { quality = "high" } = {}) {
    this.stage = stage;
    this.quality = quality;
    this.level = 0;
    this.labels = [];
    this.lightFades = new Map();
    this.figures = new Map(); // member id -> Figure
    this.cats = new Map(); // cat id -> Cat (lively.md, 77)
    this.catInfos = new Map(); // cat id -> what the home last said of it
    this.holders = new Map(); // piece id -> its group
    this.slides = []; // pieces on their way from where they stood to where they stand now
    this.carried = new Map(); // piece id -> { member, room, since, holder, home, scale }: in someone's hands
    this.ray = new THREE.Raycaster();
    this.clock = new THREE.Clock();
    try {
      this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      this.renderer = null;
      stage.append(Object.assign(document.createElement("p"), { className: "muted", textContent: t("house.no_3d") }));
      return;
    }
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    stage.prepend(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.5, 400);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    Object.assign(this.controls, {
      enableDamping: true, dampingFactor: 0.08, minPolarAngle: 0.3, maxPolarAngle: 1.08, screenSpacePanning: false,
    });
    this.controls.addEventListener("change", () => this.wake());
    this.controls.addEventListener("start", () => { this.moved = true; }); // the owner took the camera
    this.lights();
    this.world = new THREE.Group();
    this.scene.add(this.world);
    this.marks = new THREE.Group(); // what arranging shows: the grid, the selected piece or room, the ghost
    this.scene.add(this.marks);
    this.labelLayer = document.createElement("div");
    this.labelLayer.className = "house-labels";
    stage.append(this.labelLayer);
    new ResizeObserver(() => this.resize()).observe(stage);
    this.onVisibility = () => { if (!document.hidden) this.setMoment(); };
    document.addEventListener("visibilitychange", this.onVisibility); // drawing pauses while hidden
    this.setQuality(quality);
    this.skyWays = { follow: true, south: false, now: () => new Date() };
    this.momentTimer = setInterval(() => { if (!document.hidden) this.setMoment(); }, 60000);
    this.running = true;
    this.frame();
  }

  lights() {
    this.fill = new THREE.HemisphereLight("#fff4e5", "#a89a86", 1.5);
    this.scene.add(this.fill);
    const sun = new THREE.DirectionalLight("#fff0d6", 2.3);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.02;
    sun.shadow.radius = 4;
    this.sun = sun;
    this.scene.add(sun, sun.target);
  }

  setQuality(q) {
    this.quality = q === "low" ? "low" : "high";
    if (!this.renderer) return;
    const high = this.quality === "high";
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, high ? 2 : 1.25));
    this.renderer.shadowMap.enabled = high;
    this.sun.castShadow = high;
    this.dressRoomLights();
    if (this.falling) this.falling.visible = (high || Boolean(this.weather)) && Boolean(this.fallKind);
    // Materials compiled without shadows need compiling again.
    this.scene.traverse((o) => { if (o.material && !Array.isArray(o.material)) o.material.needsUpdate = true; });
    this.resize();
  }

  // Build the house from GET /api/house.
  // The house is built aside and swapped in when every piece has loaded, so a change never shows a half-built
  // house; the camera is only placed the first time.
  async show(data) {
    if (!this.renderer) return;
    const build = (this.building = (this.building || 0) + 1);
    this.data = data;
    const old = { world: this.world, labels: this.labels.filter((l) => !l.figure) };
    // Where each piece stood, so that one that was moved is seen to go there and does not jump. What someone is
    // carrying is drawn again in her hands (piece()), so the one she held is let go of here.
    const stood = new Map();
    for (const [pid, h] of this.holders) {
      if (!this.carried.has(pid)) stood.set(pid, { level: h.userData.level, at: h.position.clone(), turn: h.rotation.y });
    }
    for (const c of this.carried.values()) c.holder?.removeFromParent();
    this.world = new THREE.Group();
    this.holders = new Map();
    this.grids = new Map();
    this.lightFades.clear();
    this.roomLights = new Map();
    this.lamps = [];
    this.windows = [];
    this.windowSpots = []; // where each window is: { room, wall, at } (metres along the wall), for 布置
    this.uppers = [];
    this.swings = []; // doors to the outside, which open as someone comes up to them: { leaves, x, z, amount }
    this.gates = []; // where each garden gate is, for the stones laid to it from the front door
    this.lawns = []; // the grass of each garden room, which snow whitens (lively.md, 67)
    this.floorLift = new Map(); // room id -> how far above the floor its ground is drawn (a garden's grass)
    this.outDoors = []; // every other door to the outside (a shed's, a back door), stones laid to each too
    this.path = null;
    this.wallKey = "";
    this.labels = this.labels.filter((l) => l.figure);
    this.things = data.things || {};
    this.left = data.left || {};
    this.thingTags = new Map();
    const rooms = data.rooms.filter((r) => r.at);
    const levels = [...new Set(rooms.map((r) => r.level ?? 0))];
    this.floors = new Map();
    const pending = [];
    for (const level of levels) {
      const group = new THREE.Group();
      group.position.y = level * STOREY;
      this.floors.set(level, group);
      this.world.add(group);
      const here = rooms.filter((r) => (r.level ?? 0) === level);
      const cells = new Map(); // "x,z" -> room, for what is behind each stretch of wall
      for (const r of here) for (let i = 0; i < r.size[0]; i++) for (let j = 0; j < r.size[1]; j++) cells.set(`${r.at[0] + i},${r.at[1] + j}`, r);
      const doors = data.doors.filter((d) => (d.level ?? 0) === level);
      const holes = this.stairwells(data, level);
      for (const r of here) this.room(group, r, cells, doors, holes);
      for (const p of data.pieces) {
        const r = here.find((x) => x.id === p.room);
        if (r) pending.push(this.piece(group, r, p));
      }
    }
    // the path leads to the front door, not to a shed's or a garden's own
    this.ground(rooms.filter((r) => (r.level ?? 0) === 0), data.doors.find((d) => d.id === "front") || data.doors.find((d) => d.outside));
    await Promise.allSettled(pending);
    if (build !== this.building) return; // a newer change is being drawn
    this.scene.remove(old.world);
    this.scene.add(this.world);
    this.slides = [];
    for (const [pid, h] of this.holders) {
      const c = this.carried.get(pid), was = stood.get(pid);
      if (c && c.holder !== h) {
        // Put down: it is in another room now than the one she took it from. From her hands to its place.
        const f = this.figures.get(c.member);
        this.carried.delete(pid);
        if (f) f.carrying = 0;
        if (f && f.level === h.userData.level) {
          this.slide(h, new THREE.Vector3(f.root.position.x, OVERHEAD, f.root.position.z), f.root.rotation.y, c.scale);
        }
      } else if (!c && was && was.level === h.userData.level) {
        const turned = Math.abs(Math.atan2(Math.sin(h.rotation.y - was.turn), Math.cos(h.rotation.y - was.turn)));
        if (was.at.distanceTo(h.position) > 0.05 || turned > 0.02) this.slide(h, was.at, was.turn);
      }
    }
    for (const l of old.labels) l.node.remove();
    this.setLevel(Math.min(this.level, Math.max(0, ...levels)), !this.fitted);
    this.setQuality(this.quality);
    this.setMoment();
    await this.setPeople(data);
    await this.setCats(data.cats !== undefined ? data.cats : this.catList);
    this.onShow?.();
    this.wake();
  }

  // Cells on a floor where stairs from the floor below come up: the floor there is left open.
  stairwells(data, level) {
    const out = new Set();
    if (!level) return out;
    for (const p of data.pieces) {
      const r = data.rooms.find((x) => x.id === p.room);
      const kind = data.kinds[p.type];
      if (p.type !== "base/stairs" || !r || (r.level ?? 0) !== level - 1 || !kind) continue;
      const [tw, td] = turnedSize(kind.size, p.turn);
      for (let i = 0; i < tw; i++) for (let j = 0; j < td; j++) out.add(`${r.at[0] + p.at[0] + i},${r.at[1] + p.at[1] + j}`);
    }
    return out;
  }

  // ---- what is under the pointer (for arranging) ----

  pointer(e) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    this.ray.setFromCamera(new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1,
      -((e.clientY - rect.top) / rect.height) * 2 + 1), this.camera);
    return this.ray.ray;
  }

  // Where the pointer meets the floor being looked at (metres; y is the floor's own height, 0).
  floorAt(e) {
    const ray = this.pointer(e);
    const p = ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -this.level * STOREY), new THREE.Vector3());
    return p ? { x: p.x, z: p.z } : null;
  }

  // The piece under the pointer on the floor being looked at: the first piece the pointer really touches, looking
  // through the walls (a low wall stands between the camera and what is in a corner, lively.md 59). Failing
  // that, of the pieces whose box (a little bigger all round) the ray goes through, the one whose middle is
  // nearest the pointer, so a small thing beside a big one, or a thin picture frame, is as easy to get as a sofa.
  pieceAt(e) {
    const ray = this.pointer(e), group = this.floors?.get(this.level);
    if (!group) return null;
    const pieceOf = (o) => { for (; o && o !== group; o = o.parent) if (o.userData.pieceId) return o.userData.pieceId; return null; };
    for (const x of this.ray.intersectObject(group, true)) {
      if (!x.object.visible || x.object.isLine) continue;
      const id = pieceOf(x.object);
      if (id) return id;
      if (x.object.userData.floorOf) break; // the floor: nothing was touched before it
    }
    const bounds = new THREE.Box3(), mid = new THREE.Vector3();
    let best = null, near = Infinity;
    for (const [id, holder] of this.holders) {
      if (holder.parent !== group) continue;
      bounds.setFromObject(holder).expandByScalar(0.08);
      if (!ray.intersectsBox(bounds)) continue;
      const d = ray.distanceToPoint(bounds.getCenter(mid));
      if (d < near) { near = d; best = id; }
    }
    return best;
  }

  // How high the top of a piece is at a place on its floor (x, z), as drawn: where something put on it rests
  // (lively.md, 60). Its own height when nothing of it is there (its model not in yet).
  surfaceOf(pieceId, x, z) {
    const holder = this.holders.get(pieceId);
    if (!holder) return 0;
    const y0 = holder.parent?.position.y ?? 0;
    holder.updateMatrixWorld(true);
    this.ray.set(new THREE.Vector3(x, y0 + 5, z), new THREE.Vector3(0, -1, 0));
    const hit = this.ray.intersectObject(holder, true).find((h) => h.object.visible && !h.object.isLine);
    if (hit) return hit.point.y - y0;
    const p = this.data?.pieces.find((q) => q.id === pieceId);
    return this.data?.kinds[p?.type]?.height ?? 0.7;
  }

  // Each small piece standing on another is lifted onto it, where it is (and again once that one is drawn).
  restOnTops() {
    for (const [id, h] of this.holders) {
      const on = h.userData.on;
      if (!on || this.carried?.has(id) || !this.holders.has(on)) continue;
      h.position.y = this.surfaceOf(on, h.position.x, h.position.z);
    }
  }

  // How far a piece's model was moved clear of the walls (clearWalls), along the floor: [x, z].
  nudgeOf(pieceId) {
    return this.holders.get(pieceId)?.userData.nudge || [0, 0];
  }

  // The inner face of a wall under the pointer on the floor being looked at, seen from inside its room: the room,
  // which wall, and how far along it and how high (metres). Failing that, the nearest wall of the room under
  // the pointer, within a metre (height unknown).
  wallAt(e) {
    const ray = this.pointer(e), base = this.level * STOREY;
    const floor = ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -base), new THREE.Vector3());
    const reach = floor ? floor.distanceTo(ray.origin) : Infinity;
    let best = null;
    for (const r of this.data.rooms) {
      if (!r.at || (r.level ?? 0) !== this.level || (r.kind === "hall" && !r.walls)) continue;
      if (this.data.purposes?.of?.[r.id] === "garden") continue; // nothing hangs on a fence
      const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, x1 = x0 + r.size[0] * CELL, z1 = z0 + r.size[1] * CELL;
      for (const [wall, axis, at, inward, a0, a1] of [
        ["back", "z", z0 + THICK, 1, x0, x1], ["front", "z", z1 - THICK, -1, x0, x1],
        ["left", "x", x0 + THICK, 1, z0, z1], ["right", "x", x1 - THICK, -1, z0, z1]]) {
        const dir = ray.direction[axis];
        if (dir * inward >= 0) continue;
        const t = (at - ray.origin[axis]) / dir;
        if (t <= 0 || t > reach + 1e-6 || (best && t >= best.t)) continue;
        const p = ray.at(t, new THREE.Vector3()), along = (axis === "z" ? p.x : p.z) - a0, y = p.y - base;
        if (along < 0 || along > a1 - a0 || y < 0 || y > WALL_TALL) continue;
        best = { t, room: r, wall, along, y };
      }
    }
    if (best || !floor) return best;
    const r = this.roomAt({ x: floor.x, z: floor.z });
    if (!r || (r.kind === "hall" && !r.walls)) return null;
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL;
    const gap = { back: floor.z - z0, front: z0 + r.size[1] * CELL - floor.z, left: floor.x - x0, right: x0 + r.size[0] * CELL - floor.x };
    const wall = Object.keys(gap).reduce((a, b) => (gap[b] < gap[a] ? b : a));
    if (gap[wall] > 1) return null;
    return { room: r, wall, along: wall === "back" || wall === "front" ? floor.x - x0 : floor.z - z0, y: null };
  }

  roomAt(p) {
    return this.data.rooms.find((r) => r.at && (r.level ?? 0) === this.level && p.x >= r.at[0] * CELL
      && p.x <= (r.at[0] + r.size[0]) * CELL && p.z >= r.at[1] * CELL && p.z <= (r.at[1] + r.size[1]) * CELL) || null;
  }

  // Lift a piece's drawing to follow the pointer while it is dragged (put back by the next show()).
  holder(id) {
    return this.holders.get(id);
  }

  // ---- the family ----

  // Everyone at home, where the house says she is: someone new appears there; someone who moved walks.
  async setPeople(data) {
    if (!this.renderer) return;
    const actions = data.actions !== undefined ? data.actions : this.data?.actions;
    this.data = { ...this.data, where: data.where, people: data.people, actions };
    this.dressRoomLights();
    const all = await loadActions(actions).catch(() => null);
    const lib = all?.complete ? all : null; // missing standing, walking or sitting: simple figures (actions.md, 5)
    const roomLevel = new Map(this.data.rooms.map((r) => [r.id, r.level ?? 0]));
    const present = new Set();
    const hurry = data.hurry || {}; // who runs where she is going just now (lively.md, 68)
    for (const person of data.people || []) {
      const w = data.where?.[person.id];
      if (!person.at_home || !w || w.pose === "out" || !w.at) continue;
      present.add(person.id);
      let f = this.figures.get(person.id);
      const look = `${person.avatar}|${lib?.version}|${person.color}`;
      if (!f || f.look !== look) {
        const old = f;
        f = new Figure(person);
        f.look = look;
        await f.load(lib);
        if (old) {
          f.root.position.copy(old.root.position);
          f.root.rotation.y = old.root.rotation.y;
          this.dropFigure(old);
        }
        this.figures.set(person.id, f);
        f.tag = { node: this.nameTag(person), figure: f };
        this.labels.push(f.tag);
        f.fresh = !old;
      }
      f.person = person;
      f.tag.node.textContent = person.offline ? `${person.name} · ${t("house.offline")}` : w.pose === "lie" ? `${person.name} 💤` : person.name;
      f.tag.node.classList.toggle("offline", Boolean(person.offline));
      if (person.energy != null && !person.offline) { // what she has left of her day (lively.md, 93)
        const bar = document.createElement("i"), fill = document.createElement("span");
        fill.style.width = `${person.energy}%`;
        bar.className = "energy";
        bar.append(fill);
        f.tag.node.append(bar);
        f.tag.node.title = `${t("house.energy")} ${person.energy}`;
      }
      f.tag.node.classList.toggle("tired", person.energy != null && person.energy < 35);
      f.tag.node.classList.toggle("worn", person.energy === 0);
      if (w.doing && w.doing !== f.saidDoing && w.pose !== "lie") this.doing(person.id, w.doing); // in her own words
      f.saidDoing = w.doing;
      const level = roomLevel.get(w.room) ?? 0;
      const group = this.floors.get(level);
      if (f.root.parent !== group && f.level === level && !f.fresh) group?.add(f.root); // the floor was rebuilt
      if (f.root.parent !== group || f.level !== level || f.fresh) {
        group?.add(f.root);
        f.level = level;
        f.place = w;
        f.fresh = false;
        f.arrive(this);
        continue;
      }
      const same = f.place && f.place.room === w.room && f.place.piece === w.piece && f.place.use === w.use
        && f.place.at[0] === w.at[0] && f.place.at[1] === w.at[1];
      if (!same) f.goTo(this, w, this.grid(level), Boolean(hurry[person.id]));
    }
    for (const [id, f] of this.figures) if (!present.has(id)) this.dropFigure(f);
    this.wake();
  }

  // ---- the cat in the garden (lively.md, 70) ----

  // What the home says of it: {v, clips, there: {room, piece, since, until} or null, doing: {what, until}, now},
  // or nothing at all when the home has no model of it. It is drawn where it sits, doing what the home says
  // it is doing (lively.md, 71); gone, it walks out.
  // Every cat the home tells of (lively.md, 77): [{id, v, clips, actions, there, doing, lives, now}]. One no
  // longer told of has been sent away for good, and is simply gone.
  async setCats(list) {
    if (!this.renderer) return;
    this.catList = list || [];
    const told = new Set(this.catList.map((info) => info.id));
    for (const [id, cat] of this.cats) if (!told.has(id)) this.dropCat(cat);
    await Promise.all(this.catList.map((info) => this.setCat(info)));
  }

  // What the home says of one cat: where it is, what it is doing; or (``there`` empty) that it has gone.
  async setCat(info) {
    if (!this.renderer || !info) return;
    const id = info.id || "cat";
    this.catInfos.set(id, info);
    const there = info.there;
    const spot = there ? this.catSpot(there) : null;
    if (!spot) {
      const cat = this.cats.get(id);
      // It has gone, and is seen to go; one that lives here and is out for a while is just not there.
      if (cat && !info.lives && !this.still) cat.leave(() => this.dropCat(cat));
      else if (cat) this.dropCat(cat);
      return;
    }
    if (!this.cats.get(id) || this.cats.get(id).v !== info.v) {
      const cat = new Cat();
      try {
        // v: the model's id in the library; what it lacks of its actions, from the cats' actions
        const more = (info.actions || []).map((b) => `/api/happenings/cat-actions/${b}/file`);
        await cat.load(`/api/happenings/cats/${info.v}/file`, info.clips, more);
      } catch {
        return; // a model that will not load: the cat stays in words
      }
      if (this.catInfos.get(id) !== info) return; // something newer was said of it meanwhile
      if (this.cats.get(id)) this.dropCat(this.cats.get(id));
      cat.v = info.v;
      cat.id = id;
      cat.tag = this.hungerTag();
      this.cats.set(id, cat);
    }
    const cat = this.cats.get(id), group = this.floors.get(spot.level);
    // Its 饥饿度 (lively.md, 79), and how fast it rises: drawn over its head, going up as the page stays open.
    cat.hunger = { value: info.hunger ?? 0, perHour: info.hunger_per_hour ?? 0, at: performance.now() };
    const fresh = !cat.root.parent;
    if (cat.root.parent !== group) group?.add(cat.root);
    // In answer to one of them (lively.md, 74) it may go to her, or away from her: where, from where she stands.
    const doing = info.doing || {}, her = doing.who ? this.figures.get(doing.who) : null;
    let aim = null, face = null;
    if (her && her.level === spot.level) {
      const hx = her.root.position.x, hz = her.root.position.z;
      let dx = spot.at[0] - hx, dz = spot.at[1] - hz;
      const far = Math.hypot(dx, dz) || 1;
      [dx, dz] = [dx / far, dz / far];
      const reach = CAT_GOES[doing.what];
      if (reach !== undefined) {
        const at = reach < 0 ? -reach : far + reach; // to her feet, or that much further off than it sat
        aim = this.inRoom(there.room, hx + dx * at, hz + dz * at);
      }
      const from = aim || spot.at;
      face = Math.atan2(hx - from[0], hz - from[1]);
    }
    cat.does(doing.what, aim, face);
    // Living here (lively.md, 75) it is not seen to come in: it is in one room, then walks to the next, through
    // the doors, as the family walks. A photo is of it as it is.
    const came = !this.still && !info.lives && fresh && info.now - info.there.since < CAT_CAME;
    let route = null;
    if (!this.still && !fresh && cat.level === spot.level && cat.spot) {
      const from = { x: cat.root.position.x, z: cat.root.position.z };
      route = walkPath(this.grid(spot.level), from, { x: spot.at[0], z: spot.at[1] });
    }
    cat.level = spot.level;
    cat.settle(spot, came, route);
    this.wake();
  }

  // A point kept inside a room, a little in from its edge.
  inRoom(rid, x, z) {
    const r = this.data?.rooms.find((o) => o.id === rid && o.at);
    if (!r) return [x, z];
    const x0 = r.at[0] * CELL + CAT_INSIDE, z0 = r.at[1] * CELL + CAT_INSIDE;
    const x1 = (r.at[0] + r.size[0]) * CELL - CAT_INSIDE, z1 = (r.at[1] + r.size[1]) * CELL - CAT_INSIDE;
    return [Math.min(x1, Math.max(x0, x)), Math.min(z1, Math.max(z0, z))];
  }

  // The bar over a cat's head: how hungry it is (lively.md, 79).
  hungerTag() {
    const el = document.createElement("div");
    el.className = "cat-hunger";
    const fill = document.createElement("span");
    el.append(Object.assign(document.createElement("b"), { textContent: t("house.hunger") }), Object.assign(document.createElement("i"), {}));
    el.lastChild.append(fill);
    this.labelLayer.append(el);
    return el;
  }

  dropCat(cat) {
    cat.tag?.remove();
    cat.root.removeFromParent();
    if (this.cats.get(cat.id) === cat) this.cats.delete(cat.id);
    this.wake();
  }

  // Where in its garden it sits: where the home says (``there.at``, lively.md, 72: she is sent to stand by that
  // very spot); a visit from before the home said, beside the piece it named, on the side towards the middle
  // of the garden, or in a corner. On the grass, not in it: a figure a metre and a half tall hides three
  // centimetres of lawn, a cat does not. And where it comes in from: the nearest edge with no room behind it.
  catSpot(there) {
    const r = this.data?.rooms.find((x) => x.id === there.room && x.at);
    if (!r) return null;
    const level = r.level ?? 0;
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, x1 = x0 + r.size[0] * CELL, z1 = z0 + r.size[1] * CELL;
    const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
    const holder = there.piece ? this.holders.get(there.piece) : null;
    let x = x0 + CAT_INSIDE + 0.3, z = z0 + CAT_INSIDE + 0.3;
    if (there.at) [x, z] = there.at;
    else if (holder) {
      let dx = cx - holder.position.x, dz = cz - holder.position.z;
      const far = Math.hypot(dx, dz);
      [dx, dz] = far > 0.2 ? [dx / far, dz / far] : [1, 0];
      const out = Math.min(holder.userData.span || 1, 1.6) / 2 + CAT_BESIDE;
      x = holder.position.x + dx * out;
      z = holder.position.z + dz * out;
    }
    x = Math.min(x1 - CAT_INSIDE, Math.max(x0 + CAT_INSIDE, x));
    z = Math.min(z1 - CAT_INSIDE, Math.max(z0 + CAT_INSIDE, z));
    const roomed = (px, pz) => this.data.rooms.some((o) => o.at && (o.level ?? 0) === level
      && px > o.at[0] * CELL && px < (o.at[0] + o.size[0]) * CELL && pz > o.at[1] * CELL && pz < (o.at[1] + o.size[1]) * CELL);
    const edges = [[x0 - 0.6, z, x - x0], [x1 + 0.6, z, x1 - x], [x, z0 - 0.6, z - z0], [x, z1 + 0.6, z1 - z]]
      .sort((a, b) => a[2] - b[2]);
    const edge = edges.find(([ex, ez]) => !roomed(ex, ez)) || edges[0];
    // In its bed it lies on the cushion, not in the floor under it.
    const lain = this.data.pieces.find((p) => p.id === there.piece);
    const kind = lain ? this.data.kinds?.[lain.type] : null;
    const cushion = kind?.template === "cat_bed" && there.at && holder
      && Math.hypot(there.at[0] - holder.position.x, there.at[1] - holder.position.z) < 0.2 ? kind.height * 0.5 : 0;
    const y = (this.floorLift?.get(r.id) || 0) + cushion;
    return { level, at: [x, z], y, edge: [edge[0], edge[1]], heading: Math.atan2(cx - x, cz - z) };
  }

  dropFigure(f) {
    this.dropBubble(f);
    f.root.removeFromParent();
    f.tag?.node.remove();
    this.labels = this.labels.filter((l) => l !== f.tag);
    if (this.figures.get(f.id) === f) this.figures.delete(f.id);
  }

  grid(level) {
    if (!this.grids.has(level)) this.grids.set(level, walkGrid(this.data, level));
    return this.grids.get(level);
  }

  // The top of a seat at a point (x, z) of a piece, in its floor's coordinates: found by a ray straight down,
  // so the same numbers work for any seat, however the piece is turned.
  seatPoint(pieceId, [x0, z0]) {
    const holder = this.holders.get(pieceId);
    const y0 = holder?.parent?.position.y ?? 0;
    const [nx, nz] = this.nudgeOf(pieceId), x = x0 + nx, z = z0 + nz; // where the model is drawn, clear of the walls
    if (holder) {
      holder.updateMatrixWorld(true);
      this.ray.set(new THREE.Vector3(x, y0 + 4, z), new THREE.Vector3(0, -1, 0));
      const hit = this.ray.intersectObject(holder, true)[0];
      if (hit) return [x, hit.point.y - y0, z];
    }
    return [x, 0.45, z];
  }

  // Someone said something: a bubble over her head for a while (longer for more words), and a small gesture
  // if she is standing (on a seat she stays put).
  say(memberId, text) {
    const f = this.figures.get(memberId);
    if (!f) return;
    f.talk();
    const short = text.length > 80 ? `${text.slice(0, 78)}…` : text;
    this.bubble(f, short, "", Math.min(12000, 3000 + text.length * 120));
  }

  // Who is thinking of a reply: 「…」 over her head until she speaks (or decides not to).
  thinking(ids) {
    const now = new Set(ids);
    for (const f of this.figures.values()) {
      const dots = f.bubble?.kind === "thinking";
      if (now.has(f.id) && !f.bubble) this.bubble(f, "…", "thinking", 120000);
      else if (!now.has(f.id) && dots) this.dropBubble(f);
    }
  }

  // Things that change by themselves (a plant in its pot): GET /api/things, or a "things" event.
  setThings(map) {
    this.things = map || {};
    for (const pid of new Set([...this.holders.keys(), ...(this.thingTags?.keys() ?? [])])) this.dressThing(pid);
    this.wake();
  }

  // Its size by how far it has grown, and over it a little sign of how it is (🌱, 🌻, 💧 thirsty); clicking the
  // sign tells the page (onThing), which says more and offers what the owner can do.
  // One of the owner's own plants (plugins/plants/own.py) is drawn as the model of the stage it is at, from the
  // models folder, standing where the plant the pot came with stands; any other plant is that one, at its size.
  async dressPlant(holder, t) {
    const stand = holder.userData.stands?.[0];
    if (!stand) return;
    const model = t?.model, key = model ? `${model.path}@${model.scale}` : "";
    if ((stand.userData.plantKey || "") === key) return;
    stand.userData.plantKey = key;
    if (!stand.userData.first) stand.userData.first = stand.children[0];
    const first = stand.userData.first;
    if (stand.userData.own) stand.remove(stand.userData.own);
    stand.userData.own = null;
    if (first) first.visible = !model;
    if (model) {
      try {
        const scene = (await libraryModel(model.path)).clone(true);
        if (stand.userData.plantKey !== key) return; // it grew on, or was dug up, while this was fetched
        const [x0, y0, z0, x1, , z1] = model.box, s = model.scale / KAYKIT_UNIT; // the stand is in KayKit units
        const own = new THREE.Group();
        scene.scale.setScalar(s);
        scene.position.set(-((x0 + x1) / 2) * s, -y0 * s, -((z0 + z1) / 2) * s);
        own.add(shadows(scene));
        stand.add(own);
        stand.userData.own = own;
      } catch {
        if (first && stand.userData.plantKey === key) first.visible = true; // the model is gone: the pot's own plant
      }
    }
    this.wake();
  }

  dressThing(pid) {
    const holder = this.holders.get(pid);
    const t = this.things?.[pid];
    let tag = this.thingTags?.get(pid);
    if (holder) {
      // A kind with a part that grows (a flower bed) keeps its own size: only what grows in it changes.
      if (holder.userData.grows) {
        for (const s of holder.userData.stands || []) {
          s.scale.setScalar(t?.scale ?? 1);
          s.visible = !t?.bare; // nothing planted: bare earth
        }
        this.dressPlant(holder, t);
      } else holder.scale.setScalar(t?.scale ?? 1);
    }
    if (holder) this.dressPicture(holder, t); // taken down: it goes from the frame too
    if (holder?.userData.flame) holder.userData.flame.visible = !!t?.icon; // a fire shows while it burns
    if (holder?.userData.flame) this.dressRoomLights(); // and gives its light
    if (!holder || !t || !t.icon) { // nothing to say of it (an empty pot is told to the page, but has no sign)
      if (tag) {
        tag.node.remove();
        this.labels = this.labels.filter((l) => l !== tag);
        this.thingTags.delete(pid);
      }
      return;
    }
    if (!tag) {
      const node = document.createElement("button");
      node.type = "button";
      node.className = "house-thing";
      node.addEventListener("click", (e) => {
        e.stopPropagation();
        this.onThing?.(this.things[pid], node);
      });
      this.labelLayer.append(node);
      tag = { node, at: new THREE.Vector3(), level: holder.userData.level };
      this.thingTags.set(pid, tag);
      this.labels.push(tag);
    }
    tag.node.textContent = t.icon;
    tag.node.title = `${t.title || t.name ? `《${t.title || t.name}》` : t.kind}：${t.say}`;
    // Over the piece itself: one on the wall hangs at its own height.
    tag.at.set(holder.position.x, holder.position.y + holder.userData.height * (t.scale ?? 1) + 0.25, holder.position.z);
  }

  // The walls are drawn inside a room's edge (THICK), so a piece filling the cells along one would stand in it
  // (lively.md, 59). Its model (``body``, measured in the piece's own space before it is put in) is moved clear
  // by as much as it would go in, no more; the piece itself stays where the house says it is, so carrying it and
  // sliding it are as before. What is left on it moves with it, and where people sit on it is found on it.
  clearWalls(holder, body, r, p, kind) {
    holder.userData.shift = null;
    holder.userData.nudge = null;
    if (p.wall || !p.at || this.data.purposes?.of?.[r.id] === "garden") return;
    const [tw, td] = turnedSize(kind.size, p.turn);
    const turn = rad(-(p.turn || 0)), up = new THREE.Vector3(0, 1, 0);
    const box = new THREE.Box3().setFromObject(body);
    if (box.isEmpty()) return;
    // Its extent along the room's own x and z, from the middle of its cells.
    let lo = [Infinity, Infinity], hi = [-Infinity, -Infinity];
    for (const cx of [box.min.x, box.max.x]) {
      for (const cz of [box.min.z, box.max.z]) {
        const v = new THREE.Vector3(cx, 0, cz).applyAxisAngle(up, turn);
        lo = [Math.min(lo[0], v.x), Math.min(lo[1], v.z)];
        hi = [Math.max(hi[0], v.x), Math.max(hi[1], v.z)];
      }
    }
    const mid = [(p.at[0] + tw / 2) * CELL, (p.at[1] + td / 2) * CELL]; // in the room, from its corner
    const away = (axis, touchLo, touchHi, size) => {
      const inLo = touchLo ? Math.max(0, THICK + 0.005 - (mid[axis] + lo[axis])) : 0;
      const inHi = touchHi ? Math.max(0, mid[axis] + hi[axis] - (size * CELL - THICK - 0.005)) : 0;
      if (inLo && inHi) return 0; // fills the room across: it stays in the middle
      return Math.min(inLo, THICK + 0.02) - Math.min(inHi, THICK + 0.02);
    };
    const dx = away(0, p.at[0] === 0, p.at[0] + tw >= r.size[0], r.size[0]);
    const dz = away(1, p.at[1] === 0, p.at[1] + td >= r.size[1], r.size[1]);
    if (!dx && !dz) return;
    const local = new THREE.Vector3(dx, 0, dz).applyAxisAngle(up, -turn); // the room's way, in the piece's own
    body.position.x += local.x;
    body.position.z += local.z;
    holder.userData.shift = [local.x, local.z];
    holder.userData.nudge = [dx, dz];
    if (this.left?.[p.id]?.length) this.dressLeft(p.id);
  }

  // A picture hung in a frame (plugins/frames): drawn over the frame's own, where the owner said on the model
  // page (``area``), without being stretched. The frame's model comes in a moment after the piece does
  // (``face``: its bounds, once known). On a wall or standing on the floor alike.
  dressPicture(holder, t) {
    const want = t?.picture || "", face = holder.userData.face, had = holder.userData.picture;
    const where = JSON.stringify(holder.userData.area || null);
    if (had && (had.userData.url !== want || had.userData.where !== where || !face)) {
      holder.remove(had);
      had.geometry.dispose();
      had.material.map?.dispose();
      had.material.dispose();
      holder.userData.picture = null;
    }
    if (!want || !face || holder.userData.picture) return;
    const spot = pictureSpot(face, holder.userData.area);
    const plane = new THREE.Mesh(new THREE.PlaneGeometry(spot.w, spot.tall), new THREE.MeshStandardMaterial({ color: PAGE, roughness: 0.9 }));
    plane.userData.url = want;
    plane.userData.where = where;
    plane.position.set(spot.x, spot.y, spot.z);
    holder.add(plane);
    holder.userData.picture = plane;
    textureLoader.load(want, (tex) => {
      if (holder.userData.picture !== plane) return tex.dispose(); // changed while it came
      tex.colorSpace = THREE.SRGBColorSpace;
      fitPicture(plane, tex, spot);
      plane.material.color.set("#ffffff");
      plane.material.map = tex;
      plane.material.needsUpdate = true;
      this.wake();
    });
  }

  // ---- furniture on the move: carried by someone, or going from where it stood to where it stands ----

  // A piece goes from a place (in its floor's own space) to where it now stands, at a walking pace, turning and
  // growing back to its size on the way.
  slide(holder, from, turn, scale) {
    const to = holder.position.clone(), toTurn = holder.rotation.y, toScale = holder.scale.x;
    const round = Math.atan2(Math.sin(toTurn - turn), Math.cos(toTurn - turn));
    this.slides.push({
      holder, from: from.clone(), to, turn, round, scale: scale ?? toScale, toScale, t: 0,
      dur: Math.min(SLIDE_LONGEST, Math.max(SLIDE_SHORTEST, from.distanceTo(to) / SLIDE_SPEED)),
    });
    holder.position.copy(from);
    holder.rotation.y = turn;
    holder.scale.setScalar(scale ?? toScale);
    this.wake();
  }

  stepSlides(dt) {
    for (const s of this.slides) {
      s.t = Math.min(1, s.t + dt / s.dur);
      const e = s.t * s.t * (3 - 2 * s.t); // sets off and stops gently
      s.holder.position.lerpVectors(s.from, s.to, e);
      s.holder.rotation.y = s.turn + s.round * e;
      s.holder.scale.setScalar(s.scale + (s.toScale - s.scale) * e);
    }
    const before = this.slides.length;
    this.slides = this.slides.filter((s) => s.t < 1);
    if (this.slides.length < before) this.restOnTops(); // one that slid into place may have something on it
  }

  // Someone picks a piece up, or puts it back where it was ("carry" events: storage.py's fetch). It goes with her
  // above her head, small enough to get through the doors, until the house says it stands somewhere else.
  carry({ member, piece, back }) {
    const c = this.carried.get(piece);
    if (back) {
      if (c) this.setDown(piece);
      return;
    }
    const holder = this.holders.get(piece), p = this.data?.pieces.find((x) => x.id === piece);
    if (c || !holder || !p || !this.figures.has(member)) return;
    this.carried.set(piece, { member, room: p.room, since: performance.now() });
    this.lift(piece, holder);
    this.wake();
  }

  lift(pid, holder) {
    const c = this.carried.get(pid), f = this.figures.get(c?.member);
    if (!c || !f) return;
    c.holder = holder;
    c.home = { parent: holder.parent, at: holder.position.clone(), turn: holder.rotation.y, scale: holder.scale.x };
    c.scale = Math.min(1, CARRIED_SPAN / (holder.userData.span || 1)) * holder.scale.x;
    f.root.add(holder);
    holder.position.set(0, OVERHEAD, 0);
    holder.rotation.y = 0;
    holder.scale.setScalar(c.scale);
    f.carrying = OVERHEAD + (holder.userData.height || 0.6) * c.scale + 0.12; // her name tag goes above it
  }

  // Back where it stood: she could not put it anywhere, or nothing more was heard of it.
  setDown(pid) {
    const c = this.carried.get(pid);
    this.carried.delete(pid);
    const f = this.figures.get(c?.member);
    if (f) f.carrying = 0;
    if (!c?.holder || !c.home?.parent) return;
    c.home.parent.add(c.holder);
    c.holder.position.copy(c.home.at);
    c.holder.rotation.y = c.home.turn;
    c.holder.scale.setScalar(c.home.scale);
    this.wake();
  }

  // Small things left on furniture (belongings.py): "left" in GET /api/house, or a "left" event.
  setLeft(map) {
    this.left = map || {};
    if (this.data) this.data.left = this.left; // 布置 lists them from here
    for (const pid of this.holders.keys()) this.dressLeft(pid);
    this.wake();
  }

  // Each on its own spot of the piece's top, and moving with the piece.
  dressLeft(pid) {
    const holder = this.holders.get(pid);
    if (!holder) return;
    if (holder.userData.left) holder.remove(holder.userData.left);
    holder.userData.left = null;
    const tops = holder.userData.tops, items = this.left?.[pid];
    if (!tops || !items?.length) return;
    const g = new THREE.Group();
    for (const item of items) {
      const at = tops.slots[item.slot];
      if (!at) continue;
      const thing = leftThing(item);
      const [sx, sz] = holder.userData.shift || [0, 0];
      thing.position.set(at[0] + sx, tops.y, at[1] + sz);
      g.add(thing);
    }
    holder.add(g);
    holder.userData.left = g;
  }

  // What she is busy with on her own (writing, reading): over her head until it is done, unless she talks.
  doing(memberId, text) {
    const f = this.figures.get(memberId);
    // The next step of the same errand takes the place of the last (去储物间搬落地灯, then 把落地灯搬到卧室).
    if (f && (!f.bubble || f.bubble.kind === "doing")) this.bubble(f, text, "doing", 300000);
  }

  done(memberId) {
    const f = this.figures.get(memberId);
    if (f?.bubble?.kind === "doing") this.dropBubble(f);
  }

  bubble(f, text, kind, ms) {
    this.dropBubble(f);
    const node = document.createElement("div");
    node.className = `house-bubble ${kind}`;
    node.style.setProperty("--who", f.person.color);
    node.textContent = text;
    this.labelLayer.append(node);
    f.bubble = { node, kind, until: performance.now() + ms };
    this.wake();
  }

  dropBubble(f) {
    f.bubble?.node.remove();
    f.bubble = null;
  }

  // The parts of the stage the side panel and the buttons cover (px): the house is centred in what is left.
  setInset({ right = 0, bottom = 0, top = 0 } = {}) {
    const same = this.inset && this.inset.right === right && this.inset.bottom === bottom && this.inset.top === top;
    this.inset = { right, bottom, top };
    this.resize();
    if (!same && this.fitted && !this.moved) this.fit(this.azimuth());
  }

  azimuth() {
    const v = this.camera.position.clone().sub(this.controls.target);
    return Math.atan2(v.x, v.z);
  }

  nameTag(person) {
    const el = document.createElement("div");
    el.className = "house-name";
    el.style.setProperty("--who", person.color);
    el.textContent = person.name;
    this.labelLayer.append(el);
    return el;
  }

  // ---- rooms: a floor, walls cut where the doors are, windows on the outside ----

  room(group, r, cells, doors, holes = new Set()) {
    const x = r.at[0] * CELL, z = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
    // Every room has basic ceiling light, even without a lamp and on low quality. No extra shadow maps.
    const light = new THREE.PointLight("#ffe2b3", 0, Math.hypot(w / 2, d / 2, WALL_TALL) * 1.5, 1);
    light.position.set(x + w / 2, WALL_TALL - 0.15, z + d / 2);
    light.visible = false;
    group.add(light);
    this.roomLights.set(r.id, light);
    const hall = r.kind === "hall";
    const use = hall ? "hall" : this.data.purposes?.of?.[r.id] || r.id; // what it is for now, not which room it was
    const look = r.floor?.color ? null : FLOOR_LOOK[use] || (r.owner || r.id.startsWith("bed-") ? "bedroom" : "wood");
    // A garden's grass is a plain colour of its own, a little fresher than the ground round the house: it must
    // read as grass at a glance, whatever becomes of a drawn texture.
    const plain = look === "grass";
    const floorMat = plain ? mat("#8fc96a")
      : look ? new THREE.MeshStandardMaterial({ map: floorTexture(look).clone(), roughness: 0.8 })
      : mat(r.floor.color);
    if (plain) this.lawns.push(floorMat);
    this.floorLift.set(r.id, plain ? LAWN_LIFT : 0);
    if (look && !plain) {
      floorMat.map.repeat.set(w / 2, d / 2);
      floorMat.map.needsUpdate = true;
    }
    // The floor: one slab, or (where stairs come up through it) a strip of slab for each run of floor in a row.
    const open = [];
    for (let j = 0; j < r.size[1]; j++) for (let i = 0; i < r.size[0]; i++) if (holes.has(`${r.at[0] + i},${r.at[1] + j}`)) open.push([i, j]);
    const strips = !open.length ? [[0, 0, r.size[0], r.size[1]]] : [];
    if (open.length) {
      for (let j = 0; j < r.size[1]; j++) {
        let i = 0;
        while (i < r.size[0]) {
          while (i < r.size[0] && holes.has(`${r.at[0] + i},${r.at[1] + j}`)) i++;
          const from = i;
          while (i < r.size[0] && !holes.has(`${r.at[0] + i},${r.at[1] + j}`)) i++;
          if (i > from) strips.push([from, j, i - from, 1]);
        }
      }
    }
    for (const [i, j, sw, sd] of strips) {
      // The base plate under the house comes a centimetre above a room's floor; a garden's grass lies over it.
      const lift = plain ? LAWN_LIFT : 0;
      const piece = box(sw * CELL, 0.12, sd * CELL, floorMat, x + (i + sw / 2) * CELL, -0.12 + lift, z + (j + sd / 2) * CELL);
      piece.castShadow = false;
      piece.userData.floorOf = r.id;
      group.add(piece);
    }
    if (!hall) {
      this.labels.push({ node: this.label(r), at: new THREE.Vector3(x + w / 2, 0.3, z + d / 2), level: r.level ?? 0 });
    }
    const wallColor = r.walls?.color || COLORS.wall;
    const garden = use === "garden"; // under the open sky: a fence where the walls would be
    const mine = doors.filter((dr) => dr.rooms.includes(r.id));
    const sides = { // cells along the wall, and the cell just beyond the i-th of them
      back: [r.size[0], (i) => [r.at[0] + i, r.at[1] - 1]],
      front: [r.size[0], (i) => [r.at[0] + i, r.at[1] + r.size[1]]],
      left: [r.size[1], (i) => [r.at[0] - 1, r.at[1] + i]],
      right: [r.size[1], (i) => [r.at[0] + r.size[0], r.at[1] + i]],
    };
    for (const [wall, [n, beyond]] of Object.entries(sides)) {
      const across = wall === "back" || wall === "front";
      const gaps = mine.filter((dr) => {
        const lineZ = dr.line === "z";
        if (lineZ !== across) return false;
        const pos = lineZ ? dr.at[1] : dr.at[0];
        return pos === (wall === "back" ? r.at[1] : wall === "front" ? r.at[1] + r.size[1] : wall === "left" ? r.at[0] : r.at[0] + r.size[0]);
      }).map((dr) => {
        const start = (across ? dr.at[0] - r.at[0] : dr.at[1] - r.at[1]);
        return { from: start, to: start + (dr.width ?? 3), door: dr };
      });
      const kind = (i) => {
        const gap = gaps.find((g) => i >= g.from && i < g.to);
        const other = cells.get(beyond(i).join());
        return `${gap ? (gap.door.open ? "open" : "door") : "wall"}:${other ? (other.kind === "hall" ? "hall" : "room") : "out"}`;
      };
      for (let i = 0; i < n;) {
        const k = kind(i);
        let j = i + 1;
        while (j < n && kind(j) === k) j++;
        const [what, behind] = k.split(":");
        // A hallway has walls only to the outside: the rooms along it draw their own. A garden has a fence
        // where nothing else stands (a room beside it has its own wall there, with the door in it).
        if (garden) {
          if (behind !== "room") this.fenceStretch(group, r, wall, i, j, what);
        } else if (!(hall && behind !== "out")) this.wallStretch(group, r, wall, i, j, what, behind, wallColor);
        i = j;
      }
      // A door to the outside in a room's wall has leaves; in a garden's edge it is the gate the fence drew.
      for (const g of gaps) if (g.door.outside && !garden) this.frontDoor(group, r, wall, g);
    }
  }

  // One stretch of wall, cells [i, j) along it: a low part always, and above it the rest (a lintel over a
  // doorway, windows on an outside wall), which shows only when that wall faces away from the camera.
  // A garden's edge (Tiny Treats, CC0): a picket fence along it, in whole panels that fill it exactly, with a
  // post to close it; a gate where a door is.
  async fenceStretch(group, r, wall, i, j, what) {
    if (what === "open") return;
    const across = wall === "back" || wall === "front";
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
    const len = (j - i) * CELL;
    if (len < 0.05) return;
    const line = { back: z0, front: z0 + d, left: x0, right: x0 + w }[wall];
    const run = new THREE.Group(); // its own x runs along the edge, from where the stretch starts
    run.position.set(across ? x0 + i * CELL : line, 0, across ? line : z0 + i * CELL);
    run.rotation.y = across ? 0 : -Math.PI / 2;
    group.add(run);
    const put = async (file, x, sx) => {
      const scene = (await loadModel(`tinytreats/outdoor/${file}`)).clone(true);
      scene.scale.set(KAYKIT_UNIT * sx, KAYKIT_UNIT, KAYKIT_UNIT);
      scene.position.x = x;
      run.add(shadows(scene));
      return scene;
    };
    // A gate: where it is (the stones from the front door lead here), and that it swings.
    const mid = (i + (j - i) / 2) * CELL;
    const gate = what === "door" ? { x: across ? x0 + mid : line, z: across ? line : z0 + mid, dir: OUTWARD[wall], width: len } : null;
    if (gate) this.gates.push(gate);
    try {
      if (gate) {
        // The gate hangs from its right end and is two units wide: stretched to the doorway, hinge at the far side.
        // It stands shut, and swings into the garden when someone walks up to it.
        const leaf = await put("gate_single", len, len / (2 * KAYKIT_UNIT));
        const inward = { front: -1, back: 1, left: -1, right: 1 }[wall];
        this.swings.push({ x: gate.x, z: gate.z, amount: 0, leaves: [{ node: leaf, shut: 0, open: inward * rad(100) }] });
      } else {
        const n = Math.max(1, Math.round(len / KAYKIT_UNIT)), step = len / n;
        await Promise.all([...Array(n).keys()].map((k) => put("fence_straight", k * step, step / KAYKIT_UNIT)));
        await put("fence_post", len, 1);
      }
    } catch { /* the pack is not there: the garden is its grass */ }
    this.wake();
  }

  wallStretch(group, r, wall, i, j, what, behind, color) {
    if (what === "open") return;
    const across = wall === "back" || wall === "front";
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
    const along = across ? w : d;
    const from = Math.max(i * CELL, 0), to = Math.min(j * CELL, along), len = to - from;
    if (len < 0.05) return;
    const at = (s, y, h, length = len, thick = THICK, c = color) => {
      const mid = from + s + length / 2;
      const [x, z] = across
        ? [x0 + mid, wall === "back" ? z0 + thick / 2 : z0 + d - thick / 2]
        : [wall === "left" ? x0 + thick / 2 : x0 + w - thick / 2, z0 + mid];
      return box(across ? length : thick, h, across ? thick : length, c, x, y, z);
    };
    const cap = (part, y) => {
      const c = at(0, y, 0.04, len, THICK + 0.03, COLORS.cap);
      c.castShadow = false;
      part.push(c);
    };
    const low = [], high = [];
    if (what === "wall") {
      low.push(at(0, 0, LOW));
      cap(low, LOW);
    } else {
      this.doorFrame(group, r, wall, from, to);
    }
    const base = what === "door" ? LINTEL : LOW;
    // Windows (lively.md, 59): where the owner put them on this wall (metres from its start, the middle of
    // each), those that fit in this stretch; or, if the owner has not said, one per 2.5 m or so, evenly spaced.
    const own = r.windows ? r.windows.filter((wd) => wd.wall === wall).map((wd) => wd.at - from)
      .filter((c) => c - WINDOW / 2 >= 0.1 && c + WINDOW / 2 <= len - 0.1).sort((a, b) => a - b) : null;
    if (what === "wall" && behind === "out" && (own ? own.length : len >= WINDOW + 0.8)) {
      const count = own ? own.length : Math.max(1, Math.floor(len / 2.5)), step = len / count;
      let s = 0;
      for (let k = 0; k < count; k++) {
        const c = own ? own[k] : step * (k + 0.5), a = c - WINDOW / 2, b = c + WINDOW / 2;
        if (a < s) continue; // on top of the one before
        this.windowSpots.push({ room: r.id, wall, at: Math.round((from + c) * 100) / 100 });
        if (a > s) high.push(at(s, base, WALL_TALL - base, a - s));
        high.push(at(a, base, SILL - base, WINDOW), at(a, WINDOW_TOP, WALL_TALL - WINDOW_TOP, WINDOW));
        const pane = new THREE.MeshStandardMaterial({
          color: COLORS.glass, roughness: 0.15, transparent: true, opacity: 0.55, emissive: "#fff3d6", emissiveIntensity: 0.15,
        });
        pane.userData.room = r.id;
        this.windows.push(pane);
        const glass = at(a, SILL, WINDOW_TOP - SILL, WINDOW, 0.03, pane);
        glass.castShadow = false;
        const frame = at(a - 0.04, SILL - 0.05, 0.06, WINDOW + 0.08, THICK + 0.05, COLORS.frame);
        high.push(glass, frame);
        s = b;
      }
      if (s < len) high.push(at(s, base, WALL_TALL - base, len - s));
    } else {
      high.push(at(0, base, WALL_TALL - base));
    }
    cap(high, WALL_TALL);
    for (const m of high) {
      m.userData.outward = OUTWARD[wall];
      this.uppers.push(m);
    }
    group.add(...low, ...high);
  }

  doorFrame(group, r, wall, from, to) {
    const across = wall === "back" || wall === "front";
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
    const out = wall === "back" || wall === "left" ? THICK / 2 : (across ? d : w) - THICK / 2;
    for (const s of [from, to]) {
      const [x, z] = across ? [x0 + s, z0 + out] : [x0 + out, z0 + s];
      const post = box(across ? 0.06 : THICK + 0.02, LINTEL, across ? THICK + 0.02 : 0.06, COLORS.frame, x, 0, z);
      post.userData.outward = OUTWARD[wall]; // stands only when its wall does
      this.uppers.push(post);
      group.add(post);
    }
  }

  frontDoor(group, r, wall, gap) {
    const across = wall === "back" || wall === "front";
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL, w = r.size[0] * CELL, d = r.size[1] * CELL;
    const s = gap.from * CELL;
    const width = (gap.to - gap.from) * CELL;
    const edge = wall === "back" || wall === "left" ? 0 : (across ? d : w);
    const [x, z] = across ? [x0 + s, z0 + edge] : [x0 + edge, z0 + s];
    // Two leaves that meet in the middle, each hinged at its own side of the doorway. They stand shut along the
    // wall, and swing into the room when someone walks up to the door (stepDoors).
    const half = width / 2 - 0.02, shut = across ? 0 : rad(-90), into = { front: 1, back: -1, left: 1, right: -1 }[wall];
    const leaves = [1, -1].map((side) => { // 1: hinged at the doorway's start; -1: at its end
      const leaf = new THREE.Group();
      leaf.add(soft(half, LINTEL - 0.04, 0.06, COLORS.door, side * half / 2, 0, 0, 0.02));
      leaf.add(cylinder(0.035, 0.03, "#f5c242", side * (half - 0.12), 1.0, 0.04));
      const along = side === 1 ? 0 : width;
      leaf.position.set(across ? x + along : x, 0, across ? z : z + along);
      leaf.rotation.y = shut;
      group.add(leaf);
      return { node: leaf, shut, open: shut + side * into * rad(85) };
    });
    // A doormat, and a path out to the edge of the ground.
    const [ox, oz] = OUTWARD[wall];
    const cx = across ? x + width / 2 : x, cz = across ? z : z + width / 2;
    group.add(box(across ? width * 0.7 : 0.5, 0.02, across ? 0.5 : width * 0.7, "#c96f4a", cx + ox * 0.3, 0, cz + oz * 0.3));
    this.swings.push({ x: cx, z: cz, amount: 0, leaves });
    if (gap.door.id === "front" || !this.path) this.path = { x: cx, z: cz, dir: [ox, oz], width };
    if (gap.door.id !== "front") this.outDoors.push({ x: cx, z: cz, dir: [ox, oz] });
  }

  // Doors to the outside open for whoever is walking up to them, and shut behind her.
  stepDoors(dt) {
    for (const door of this.swings || []) { // none before the house is first drawn
      let near = false;
      for (const f of this.figures.values()) {
        if (f.level === 0 && f.path.length && Math.hypot(f.root.position.x - door.x, f.root.position.z - door.z) < DOOR_NEAR) near = true;
      }
      const to = near ? 1 : 0;
      if (door.amount === to) continue;
      door.amount = to > door.amount ? Math.min(1, door.amount + dt * 2.6) : Math.max(0, door.amount - dt * 1.6);
      const k = door.amount * door.amount * (3 - 2 * door.amount); // eased at both ends
      for (const leaf of door.leaves) leaf.node.rotation.y = leaf.shut + (leaf.open - leaf.shut) * k;
    }
  }

  label(r) {
    const el = document.createElement("div");
    el.className = "house-label";
    el.textContent = `${r.icon || ""} ${r.name}`.trim();
    this.labelLayer.append(el);
    return el;
  }

  // ---- furniture ----

  async piece(group, r, p) {
    const kind = this.data.kinds[p.type];
    if (!kind) return;
    const holder = new THREE.Group();
    holder.userData.pieceId = p.id;
    holder.userData.level = r.level ?? 0;
    holder.userData.height = kind.height ?? 0.6;
    holder.userData.tops = p.wall ? null : kind.tops;
    holder.userData.span = Math.max(kind.size[0], kind.size[1]) * CELL;
    holder.userData.grows = !!kind.model?.grows?.length;
    this.holders.set(p.id, holder);
    const x0 = r.at[0] * CELL, z0 = r.at[1] * CELL;
    const [w, d] = kind.size;
    if (p.wall) {
      const along = (p.along + w / 2) * CELL;
      const [x, z] = {
        back: [x0 + along, z0 + THICK], front: [x0 + along, z0 + r.size[1] * CELL - THICK],
        left: [x0 + THICK, z0 + along], right: [x0 + r.size[0] * CELL - THICK, z0 + along],
      }[p.wall];
      holder.position.set(x, p.y, z);
      holder.rotation.y = rad(-WALL_TURN[p.wall]);
    } else {
      const [tw, td] = turnedSize(kind.size, p.turn);
      holder.position.set(x0 + (p.at[0] + tw / 2) * CELL, 0, z0 + (p.at[1] + td / 2) * CELL);
      holder.rotation.y = rad(-p.turn);
      holder.userData.on = p.on || null; // standing on another piece: lifted onto it (restOnTops)
      if (kind.blocks && kind.height > 0.1) holder.add(contactShadow(w * CELL, d * CELL));
    }
    group.add(holder);
    this.dressThing(p.id);
    this.dressLeft(p.id);
    // Still in someone's hands while the house was drawn again: where it is said to stand is not where it is seen.
    if (this.carried.get(p.id)?.room === p.room) this.lift(p.id, holder);
    if (kind.model) {
      const palette = paletteMaterial(r.palette || "base", this.data.palettes);
      const model = await modelPiece(kind, palette, !!p.wall).catch(() => null);
      const made = model || shapePiece({ ...kind, template: null, color: "#d7ccc8" }, p);
      // Where its front is, in the piece's own space (measured before it is put in the house): a picture hung
      // in a frame is drawn there, on a wall or standing.
      this.clearWalls(holder, made, r, p, kind); // first: a picture is drawn where the frame then is
      const frame = p.wall || kind.category === "frame";
      if (frame) {
        holder.userData.face = new THREE.Box3().setFromObject(made);
        holder.userData.area = kind.picture || null;
      }
      holder.add(made);
      if (frame) this.dressPicture(holder, this.things?.[p.id]);
      if (made.userData.stands) {
        holder.userData.stands = made.userData.stands;
        this.dressThing(p.id); // what grows in it is here now: at the size it has grown to
      }
    } else {
      const shape = shapePiece(kind, p);
      if (p.wall) shape.position.z = (d * CELL) / 2;
      this.clearWalls(holder, shape, r, p, kind);
      holder.add(shape);
    }
    this.restOnTops(); // it, or what stands on it, now that its model is here
    if (kind.light) {
      // A lamp lights its corner (in high quality); its bulb glows either way.
      const top = (p.wall ? 0 : 0) + kind.height - 0.25;
      const lamp = new THREE.PointLight("#ffb866", 0, 5, 1.6);
      lamp.position.set(0, top, 0);
      lamp.userData.room = r.id;
      lamp.visible = false;
      holder.add(lamp);
      this.lamps.push(lamp);
      if (kind.category === "fire") {
        // A fireplace gives light only while a fire burns in it (plugins/hearth): low, from its mouth, by day too.
        lamp.userData.fire = p.id;
        lamp.color.set("#ff9a4a");
        lamp.position.set(0, 0.55, 0.45);
        const flame = new THREE.Group();
        const tongue = (r0, h, color, glow, x, z) => {
          const m = new THREE.Mesh(new THREE.ConeGeometry(r0, h, 7),
            new THREE.MeshStandardMaterial({ color, emissive: glow, emissiveIntensity: 1.8, flatShading: true }));
          m.position.set(x, h / 2, z);
          return m;
        };
        flame.add(tongue(0.2, 0.5, "#ff8a2a", "#ff5a00", 0, 0), tongue(0.12, 0.34, "#ffd24a", "#ffb000", 0.06, 0.07),
          tongue(0.1, 0.28, "#ff8a2a", "#ff5a00", -0.17, 0.03));
        flame.position.set(0, 0.2, 0.12);
        flame.visible = false;
        holder.add(flame);
        holder.userData.flame = flame;
      }
    }
  }

  // ---- outside: a slab of garden with grass, trees and a path to the front door ----

  ground(rooms, front) {
    if (!rooms.length) return;
    const X0 = Math.min(...rooms.map((r) => r.at[0])) * CELL, Z0 = Math.min(...rooms.map((r) => r.at[1])) * CELL;
    const X1 = Math.max(...rooms.map((r) => r.at[0] + r.size[0])) * CELL;
    const Z1 = Math.max(...rooms.map((r) => r.at[1] + r.size[1])) * CELL;
    this.bounds = { X0, Z0, X1, Z1 };
    const m = 5, W = X1 - X0 + 2 * m, D = Z1 - Z0 + 2 * m, cx = (X0 + X1) / 2, cz = (Z0 + Z1) / 2;
    const g = new THREE.Group();
    const top = soft(W, 0.25, D, COLORS.grass, cx, -0.25, cz, 0.12);
    top.castShadow = false;
    // The garden's own materials, which change with the time of year.
    top.material = top.material.clone();
    const leafMats = COLORS.leaves.map((c) => mat(c, { flatShading: true }).clone());
    const bushMat = mat(COLORS.grassDark, { flatShading: true }).clone();
    const crowns = [];
    const soil = soft(W - 0.1, 0.9, D - 0.1, COLORS.soil, cx, -1.1, cz, 0.15);
    soil.castShadow = false;
    g.add(top, soil);
    // The pale plate the house stands on: under its rooms only. A garden, and the ground between it and the
    // house, is the earth outside.
    const plate = mat("#e3d9cb");
    for (const r of rooms) {
      if (this.data.purposes?.of?.[r.id] === "garden") continue;
      const plinth = box(r.size[0] * CELL + 0.3, 0.14, r.size[1] * CELL + 0.3, plate, (r.at[0] + r.size[0] / 2) * CELL, -0.13, (r.at[1] + r.size[1] / 2) * CELL);
      plinth.castShadow = false;
      g.add(plinth);
    }
    const p = this.path;
    const stoneAt = (x, z, turn, wide) => {
      const stone = soft(wide, 0.05, 0.5, COLORS.path, x, -0.02, z, 0.08);
      stone.rotation.y = turn;
      stone.castShadow = false;
      g.add(stone);
    };
    if (p) {
      const reach = Math.abs(p.dir[1]) ? (p.dir[1] > 0 ? Z1 + m - p.z : p.z - (Z0 - m)) : (p.dir[0] > 0 ? X1 + m - p.x : p.x - (X0 - m));
      for (let s = 0.9; s < reach - 0.4; s += 0.75) stoneAt(p.x + p.dir[0] * s, p.z + p.dir[1] * s, p.dir[0] ? Math.PI / 2 : 0, p.width * 0.55);
      // Stones from the front door to each garden gate and every other door to the outside (lively.md, 59),
      // along the way they walk it.
      const G = this.grid(0), out = 0.75;
      for (const gate of [...this.gates, ...this.outDoors.filter((o) => o.x !== p.x || o.z !== p.z)]) {
        const way = walkPath(G, { x: p.x + p.dir[0] * out, z: p.z + p.dir[1] * out }, { x: gate.x + gate.dir[0] * out, z: gate.z + gate.dir[1] * out });
        if (!way) continue;
        let from = { x: p.x + p.dir[0] * out, z: p.z + p.dir[1] * out }, left = 0.6; // metres to the next stone
        for (const to of way) {
          const len = Math.hypot(to.x - from.x, to.z - from.z), turn = Math.atan2(to.x - from.x, to.z - from.z);
          for (; left <= len; left += 0.75) stoneAt(from.x + (to.x - from.x) * left / len, from.z + (to.z - from.z) * left / len, turn, 0.7);
          left -= len;
          from = to;
        }
      }
    }
    // Trees and bushes round the house, never on the path.
    const r = dice(42);
    const spots = [];
    for (let k = 0; k < 220 && spots.length < 26; k++) {
      const x = X0 - m + 0.8 + r() * (W - 1.6), z = Z0 - m + 0.8 + r() * (D - 1.6);
      if (x > X0 - 2.4 && x < X1 + 2.4 && z > Z0 - 2.4 && z < Z1 + 2.4) continue; // too near the house
      if (p && Math.abs((x - p.x) * p.dir[1]) + Math.abs((z - p.z) * p.dir[0]) < p.width && (x - p.x) * p.dir[0] + (z - p.z) * p.dir[1] > 0) continue;
      if (spots.some(([a, b]) => Math.hypot(a - x, b - z) < 1.8)) continue;
      spots.push([x, z]);
      const big = r() < 0.55;
      if (big) {
        const h = 1.2 + r() * 0.8;
        g.add(cylinder(0.14, h, COLORS.trunk, x, 0, z, 8));
        const tone = Math.floor(r() * 3);
        const crown = new THREE.Mesh(new THREE.IcosahedronGeometry(0.9 + r() * 0.5, 0), leafMats[tone]);
        crown.position.set(x, h + 0.6, z);
        crown.rotation.set(r(), r(), r());
        crown.userData.evergreen = tone === 2; // keeps its leaves through the winter
        crowns.push(crown);
        g.add(shadows(crown));
      } else {
        const bush = new THREE.Mesh(new THREE.IcosahedronGeometry(0.45 + r() * 0.25, 0), bushMat);
        bush.position.set(x, 0.25, z);
        bush.scale.y = 0.75;
        g.add(shadows(bush));
      }
    }
    this.world.add(g);
    this.garden = g;
    // The sun's shadows cover the garden, and no more.
    const reachAll = Math.max(W, D) * 0.62;
    Object.assign(this.sun.shadow.camera, { left: -reachAll, right: reachAll, top: reachAll, bottom: -reachAll, near: 1, far: 120 });
    this.sun.shadow.camera.updateProjectionMatrix();
    this.sun.position.set(cx + 18, 30, cz + 14);
    this.sun.target.position.set(cx, 0, cz);
    this.outside = { grass: top.material, leafMats, bushMat, crowns, cx, cz, W, D };
    this.makeFalling();
    this.makeRain();
    this.makeSnow();
  }

  // ---- the time of day and the time of year (sky.js) ----

  // {follow: the light follows the clock (else it stays day), south: the southern hemisphere, now: the clock}.
  setSky(ways) {
    if (!this.renderer) return;
    Object.assign(this.skyWays, ways);
    this.setMoment();
  }

  setMoment() {
    if (!this.renderer) return;
    const { follow, south, now } = this.skyWays, date = now();
    this.dressLight(follow ? lightAt(date, south) : { ...DAY, arc: Math.PI * 0.35 }, follow);
    this.dressGarden(seasonAt(date, south));
    this.wake();
  }

  // What the home says is falling now (lively.md, 67): "rain", "snow", or "" for what the time of year brings.
  setWeather(kind) {
    const now = kind === "rain" || kind === "snow" ? kind : "";
    if (now === (this.weather || "")) return;
    this.weather = now;
    if (now !== "snow") this.clearFootprints(); // the snow has stopped: what was trodden in it goes
    this.setMoment();
  }

  dressLight(light, follow) {
    const { sun, fill } = this;
    this.fadeLight(sun, "color", light.sun);
    this.fadeLight(sun, "intensity", light.power);
    this.fadeLight(fill, "color", light.sky);
    this.fadeLight(fill, "groundColor", light.ground);
    this.fadeLight(fill, "intensity", light.fill);
    if (this.outside) {
      const { cx, cz } = this.outside;
      this.fadeLight(sun.position, "x", cx + Math.cos(light.arc) * 26);
      this.fadeLight(sun.position, "y", 8 + Math.sin(light.arc) * 26);
      this.fadeLight(sun.position, "z", cz + 14);
      sun.target.updateMatrixWorld();
    }
    this.night = light.night;
    this.dressRoomLights();
    this.paintSky(follow ? light : null);
  }

  // The clock and people updates both reach here. Only sleepers: a dim nightlight; anyone awake: full light.
  dressRoomLights() {
    const occupied = new Set(), awake = new Set();
    for (const person of this.data?.people || []) {
      const w = this.data.where?.[person.id];
      if (!person.at_home || !w?.room || !w.at || w.pose === "out") continue;
      occupied.add(w.room);
      if (w.why !== "sleep") awake.add(w.room); // lying down alone does not mean she is asleep
    }
    const night = this.night || 0;
    const glow = (room) => night * (awake.has(room) ? 1 : occupied.has(room) ? 0.12 : 0);
    for (const [room, light] of this.roomLights || []) {
      this.fadeLight(light, "color", awake.has(room) ? "#ffe2b3" : "#ffb866");
      this.fadeLight(light, "intensity", glow(room) * 7.5);
    }
    for (const lamp of this.lamps || []) {
      const fire = lamp.userData.fire; // a fireplace: lit by its fire, whatever the hour and whoever is in
      const lit = fire ? (this.things?.[fire] ? 4.2 : 0) : this.quality === "high" && awake.has(lamp.userData.room) ? night * 3.4 : 0;
      this.fadeLight(lamp, "intensity", lit);
    }
    for (const pane of this.windows || []) this.fadeLight(pane, "emissiveIntensity", 0.15 + glow(pane.userData.room) * 1.1);
  }

  // Retarget from the current value; repeat snapshots never restart an ongoing fade.
  fadeLight(object, key, value) {
    const color = object[key]?.isColor;
    const to = color ? new THREE.Color(value) : value;
    const same = (a, b) => color ? a.equals(b) : Math.abs(a - b) < 0.000001;
    const duration = this.skyWays?.scrubbing ? 0.12 : LIGHT_FADE_SECONDS;
    let fields = this.lightFades.get(object);
    if (fields?.has(key) && same(fields.get(key).to, to) && fields.get(key).duration <= duration) return;
    if (same(object[key], to)) {
      fields?.delete(key);
      if (fields && !fields.size) this.lightFades.delete(object);
      return;
    }
    if (!fields) this.lightFades.set(object, fields = new Map());
    fields.set(key, { from: color ? object[key].clone() : object[key], to, elapsed: 0, duration });
    this.wake();
  }

  stepLighting(dt) {
    const skyChanged = this.lightFades.has(this.skyColors);
    for (const [object, fields] of this.lightFades) {
      for (const [key, fade] of fields) {
        fade.elapsed += dt;
        const p = Math.min(1, fade.elapsed / fade.duration), ease = p * p * (3 - 2 * p);
        if (fade.to?.isColor) object[key].copy(fade.from).lerp(fade.to, ease);
        else object[key] = fade.from + (fade.to - fade.from) * ease;
        if (p === 1) fields.delete(key);
      }
      if (!fields.size) this.lightFades.delete(object);
    }
    // A light being switched off remains in the scene until its fade finishes.
    for (const light of [...(this.roomLights?.values() || []), ...(this.lamps || [])]) light.visible = light.intensity > 0;
    if (skyChanged) this.drawSky();
  }

  // The sky behind the house: a top-to-bottom gradient as the scene's background; none: the page's own.
  paintSky(light) {
    if (!light) {
      this.scene.background = null;
      return;
    }
    if (!this.skyCanvas) {
      this.skyCanvas = Object.assign(document.createElement("canvas"), { width: 2, height: 128 });
      this.skyTexture = new THREE.CanvasTexture(this.skyCanvas);
      this.skyTexture.colorSpace = THREE.SRGBColorSpace;
    }
    if (!this.skyColors) this.skyColors = { top: new THREE.Color(light.top), bottom: new THREE.Color(light.bottom) };
    this.fadeLight(this.skyColors, "top", light.top);
    this.fadeLight(this.skyColors, "bottom", light.bottom);
    this.drawSky();
    this.scene.background = this.skyTexture;
  }

  drawSky() {
    const paint = this.skyCanvas.getContext("2d");
    const gradient = paint.createLinearGradient(0, 0, 0, 128);
    gradient.addColorStop(0, `#${this.skyColors.top.getHexString()}`);
    gradient.addColorStop(1, `#${this.skyColors.bottom.getHexString()}`);
    paint.fillStyle = gradient;
    paint.fillRect(0, 0, 2, 128);
    this.skyTexture.needsUpdate = true;
  }

  dressGarden(season) {
    const out = this.outside;
    if (!out) return;
    // Rain or snow the home says is falling comes before the season's petals and leaves; snow whitens the grass.
    if (this.weather === "snow") season = { ...season, snow: 1, grass: mix(season.grass, "#f4f6f5", 0.8), grassDark: mix(season.grassDark, "#f4f6f5", 0.7) };
    // Rain is streaks of its own (makeRain), and the ground goes darker while it is wet.
    if (this.weather === "rain") season = { ...season, grass: mix(season.grass, "#3f4f4a", 0.35), grassDark: mix(season.grassDark, "#3f4f4a", 0.35) };
    if (this.weather) season = { ...season, fall: null }; // rain and snow are drawn by themselves (makeRain, makeSnow)
    const lawnNow = this.weather === "snow" ? mix("#8fc96a", "#f4f6f5", 0.8) : this.weather === "rain" ? mix("#8fc96a", "#3f4f4a", 0.3) : "#8fc96a";
    for (const lawn of this.lawns || []) lawn.color.set(lawnNow);
    if (this.rain) this.rain.visible = this.weather === "rain";
    if (this.snow) this.snow.visible = this.weather === "snow";
    out.grass.color.set(season.grass);
    out.bushMat.color.set(mix(season.grassDark, "#f4f6f5", season.snow * 0.7));
    season.leaves.forEach((c, i) => out.leafMats[i].color.set(i === 2 ? mix(c, "#f4f6f5", season.snow * 0.55) : c));
    for (const crown of out.crowns) {
      const keep = crown.userData.evergreen;
      crown.visible = keep || season.bare < 0.95; // bare branches: the trunk alone
      crown.scale.setScalar(keep ? 1 : 1 - season.bare * 0.6);
    }
    this.fallKind = season.fall;
    if (this.falling) {
      this.falling.visible = (this.quality === "high" || Boolean(this.weather)) && Boolean(season.fall);
      const look = { petal: ["#f7c3d3", 0.13], leaf: ["#d98a32", 0.15], snow: ["#ffffff", 0.11] }[season.fall];
      if (look) {
        this.falling.material.color.set(look[0]);
        this.falling.material.size = look[1];
        this.fallSpeed = season.fall === "snow" ? 0.55 : 0.8;
      }
    }
  }

  // Petals, leaves or snow drifting down over the garden: a few dots, only in high quality.
  makeFalling() {
    if (this.falling) this.scene.remove(this.falling);
    const { cx, cz, W, D } = this.outside;
    const n = 140, spots = new Float32Array(n * 3);
    const r = dice(7);
    for (let i = 0; i < n; i++) spots.set([cx + (r() - 0.5) * W, r() * FALL_FROM, cz + (r() - 0.5) * D], i * 3);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(spots, 3));
    this.falling = new THREE.Points(geo, new THREE.PointsMaterial({ size: 0.12, transparent: true, opacity: 0.85, depthWrite: false }));
    this.falling.frustumCulled = false;
    this.falling.visible = false;
    this.scene.add(this.falling);
  }

  // Rain the home says is falling (lively.md, 67): short streaks, many more than the dots of a season, in any quality.
  makeRain() {
    if (this.rain) this.scene.remove(this.rain);
    const { cx, cz, W, D } = this.outside;
    const n = 520, spots = new Float32Array(n * 6);
    const r = dice(11);
    for (let i = 0; i < n; i++) {
      const x = cx + (r() - 0.5) * W, y = r() * FALL_FROM, z = cz + (r() - 0.5) * D;
      spots.set([x, y, z, x, y + RAIN_STREAK, z], i * 6);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(spots, 3));
    this.rain = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: "#c4dcf7", transparent: true, opacity: 0.6, depthWrite: false }));
    this.rain.frustumCulled = false;
    this.rain.visible = this.weather === "rain";
    this.scene.add(this.rain);
  }

  // Snow the home says is falling (lively.md, 68): its own flakes, many and large enough to be seen from above.
  // The season's own snow is a few dots; with those alone, only the ground going white said it was snowing.
  makeSnow() {
    if (this.snow) this.scene.remove(this.snow);
    const { cx, cz, W, D } = this.outside;
    const n = 900, spots = new Float32Array(n * 3);
    const r = dice(13);
    for (let i = 0; i < n; i++) spots.set([cx + (r() - 0.5) * W, r() * FALL_FROM, cz + (r() - 0.5) * D], i * 3);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(spots, 3));
    // A round flake: a point is drawn square, which shows when the house is looked at from close by.
    const dot = document.createElement("canvas");
    dot.width = dot.height = 32;
    const pen = dot.getContext("2d");
    pen.fillStyle = "#ffffff";
    pen.beginPath();
    pen.arc(16, 16, 14, 0, Math.PI * 2);
    pen.fill();
    this.snow = new THREE.Points(geo, new THREE.PointsMaterial({ color: "#ffffff", size: 0.24, map: new THREE.CanvasTexture(dot), alphaTest: 0.3, transparent: true, opacity: 0.92, depthWrite: false }));
    this.snow.frustumCulled = false;
    this.snow.visible = this.weather === "snow";
    this.scene.add(this.snow);
  }

  snowFall(dt, t) {
    const a = this.snow.geometry.attributes.position, { cx, W } = this.outside;
    for (let i = 0; i < a.count; i++) {
      let y = a.getY(i) - dt * (0.9 + (i % 7) * 0.12);
      if (y < 0) y = FALL_FROM;
      a.setY(i, y);
      let x = a.getX(i) + Math.sin(t * 0.7 + i) * dt * 0.35;
      if (Math.abs(x - cx) > W / 2) x = cx - Math.sign(x - cx) * (W / 2 - 0.1);
      a.setX(i, x);
    }
    a.needsUpdate = true;
  }

  // Footprints in the snow: where someone walks over open ground (a garden, or outside every room) while it
  // snows. Drawn by this page as she walks; gone when the snow stops, or the page is opened afresh.
  footprint(parent, x, z, heading, side) {
    if (this.weather !== "snow" || !parent || !this.openGround(x, z)) return;
    this.prints ||= [];
    this.printGeo ||= new THREE.CircleGeometry(0.075, 10);
    // Lit like the ground it is in, so that by night a print is darker than the snow round it, not brighter.
    this.printMat ||= new THREE.MeshStandardMaterial({ color: "#7f93a6", roughness: 1, transparent: true, opacity: 0.85, depthWrite: false });
    const mark = new THREE.Mesh(this.printGeo, this.printMat);
    mark.rotation.set(-Math.PI / 2, heading, 0, "YXZ"); // flat on the ground, turned the way she walks
    mark.scale.set(0.75, 1.5, 1); // longer than wide, along the way she walks
    mark.position.set(x + Math.cos(heading) * 0.09 * side, 0.03, z - Math.sin(heading) * 0.09 * side);
    mark.renderOrder = 2;
    parent.add(mark);
    this.prints.push(mark);
    if (this.prints.length > PRINTS_KEPT) this.prints.shift().removeFromParent();
    this.wake();
  }

  clearFootprints() {
    for (const mark of this.prints || []) mark.removeFromParent();
    this.prints = [];
  }

  // Under the open sky: in a garden, or outside every room of the ground floor.
  openGround(x, z) {
    for (const r of this.data.rooms) {
      if ((r.level ?? 0) !== 0) continue;
      const inside = x >= r.at[0] * CELL && x <= (r.at[0] + r.size[0]) * CELL && z >= r.at[1] * CELL && z <= (r.at[1] + r.size[1]) * CELL;
      if (inside) return this.data.purposes?.of?.[r.id] === "garden";
    }
    return true;
  }

  rainFall(dt) {
    const a = this.rain.geometry.attributes.position;
    for (let i = 0; i < a.count; i += 2) {
      let y = a.getY(i) - dt * 9;
      if (y < 0) y = FALL_FROM;
      a.setY(i, y);
      a.setY(i + 1, y + RAIN_STREAK);
    }
    a.needsUpdate = true;
  }

  fall(dt, t) {
    const a = this.falling.geometry.attributes.position, { cx, W } = this.outside;
    for (let i = 0; i < a.count; i++) {
      let y = a.getY(i) - dt * this.fallSpeed * (0.7 + (i % 5) * 0.12);
      if (y < 0) y = FALL_FROM;
      a.setY(i, y);
      let x = a.getX(i) + Math.sin(t * 0.8 + i) * dt * 0.25;
      if (Math.abs(x - cx) > W / 2) x = cx - Math.sign(x - cx) * (W / 2 - 0.1);
      a.setX(i, x);
    }
    a.needsUpdate = true;
  }

  // ---- floors, the camera, and which walls stand tall ----

  setLevel(level, fit = false) {
    this.level = level;
    for (const [l, g] of this.floors || []) g.visible = l <= level;
    if (this.garden) this.garden.visible = true;
    if (fit || !this.fitted) this.fit();
    else {
      const dy = level * STOREY - this.controls.target.y;
      this.controls.target.y += dy;
      this.camera.position.y += dy;
    }
    this.wallKey = "";
    this.wake();
  }

  // Look at the whole floor from the front-right, at a slant, near enough to fill the picture.
  fit(azimuth = Math.PI / 4) {
    const B = this.bounds;
    if (!B) return;
    const y = this.level * STOREY;
    const cx = (B.X0 + B.X1) / 2, cz = (B.Z0 + B.Z1) / 2, span = Math.hypot(B.X1 - B.X0, B.Z1 - B.Z0) / 2 + 2;
    // Near enough that the house just fits what the side panel leaves uncovered.
    const h = this.stage.clientHeight || 1, w = this.stage.clientWidth || 1;
    const { right = 0, bottom = 0, top = 0 } = this.inset || {};
    const room = Math.max(120, Math.min(w - right, h - bottom - top));
    const dist = ((span * h) / (Math.tan(rad(this.camera.fov) / 2) * room)) * 0.92;
    const polar = 0.85;
    this.controls.target.set(cx, y, cz);
    this.camera.position.set(cx + dist * Math.sin(polar) * Math.sin(azimuth), y + dist * Math.cos(polar),
      cz + dist * Math.sin(polar) * Math.cos(azimuth));
    this.controls.minDistance = 6;
    this.controls.maxDistance = dist * 1.6;
    this.controls.update();
    this.fitted = true;
    this.moved = false;
  }

  // Turn the house a quarter round (dir 1 or -1), keeping the slant and the distance.
  turn(dir) {
    const t = this.controls.target, v = this.camera.position.clone().sub(t);
    const az = Math.atan2(v.x, v.z);
    const snap = Math.round((az - Math.PI / 4) / (Math.PI / 2)) * (Math.PI / 2) + Math.PI / 4 + dir * (Math.PI / 2);
    this.animateTo(snap);
  }

  animateTo(azimuth) {
    const t = this.controls.target, v = this.camera.position.clone().sub(t);
    const flat = Math.hypot(v.x, v.z), start = Math.atan2(v.x, v.z);
    let delta = azimuth - start;
    delta = Math.atan2(Math.sin(delta), Math.cos(delta));
    const t0 = performance.now();
    const step = () => {
      const k = Math.min(1, (performance.now() - t0) / 450), e = 1 - (1 - k) ** 3, a = start + delta * e;
      this.camera.position.set(t.x + flat * Math.sin(a), this.camera.position.y, t.z + flat * Math.cos(a));
      this.wake();
      if (k < 1) requestAnimationFrame(step);
    };
    step();
  }

  // A wall facing the camera stays low so the rooms are seen over it; one facing away stands full height.
  showWalls() {
    if (!this.uppers) return;
    const v = this.camera.position.clone().sub(this.controls.target).setY(0);
    const len = v.length() || 1, side = (c) => (c / len > 0.2 ? 1 : c / len < -0.2 ? -1 : 0);
    const [sx, sz] = [side(v.x), side(v.z)];
    const key = `${sx},${sz},${this.level}`;
    if (key === this.wallKey) return;
    this.wallKey = key;
    for (const m of this.uppers) {
      const [nx, nz] = m.userData.outward;
      m.visible = nx * sx + nz * sz < 0;
    }
  }

  resize() {
    if (!this.renderer) return;
    const w = this.stage.clientWidth || 1, h = this.stage.clientHeight || 1;
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    const { right = 0, bottom = 0, top = 0 } = this.inset || {};
    if (right || bottom || top) this.camera.setViewOffset(w, h, right / 2, (bottom - top) / 2, w, h);
    else this.camera.clearViewOffset();
    this.camera.updateProjectionMatrix();
    this.wake();
  }

  // Draw only while something changes: a still house costs nothing.
  wake() {
    this.awake = performance.now();
  }

  frame() {
    if (!this.running) return;
    requestAnimationFrame(() => this.frame());
    const dt = Math.min(0.05, this.clock.getDelta()), t = this.clock.elapsedTime;
    // A still, empty house is not drawn again; anyone in it, or anything falling, keeps it going.
    if (document.hidden || (!this.figures.size && !this.cats.size && !this.falling?.visible && !this.rain?.visible && !this.snow?.visible && !this.lightFades.size && !this.slides.length && performance.now() - (this.awake || 0) > 1500)) return;
    this.stepLighting(dt);
    if (this.slides.length) this.stepSlides(dt);
    for (const [pid, c] of this.carried) if (performance.now() - c.since > CARRIED_LONGEST) this.setDown(pid);
    if (this.falling?.visible) this.fall(dt, t);
    if (this.rain?.visible) this.rainFall(dt);
    if (this.snow?.visible) this.snowFall(dt, t);
    for (const f of this.figures.values()) f.update(dt, t);
    for (const cat of this.cats.values()) cat.update(dt);
    this.stepDoors(dt);
    this.controls.update();
    this.showWalls();
    this.renderer.render(this.scene, this.camera);
    this.drawLabels();
  }

  drawLabels() {
    const w = this.stage.clientWidth, h = this.stage.clientHeight;
    const now = performance.now();
    for (const cat of this.cats.values()) {
      if (!cat.tag || !cat.hunger) continue;
      const p = cat.root.getWorldPosition(new THREE.Vector3());
      p.y += 0.45;
      p.project(this.camera);
      const show = (cat.level ?? 0) <= this.level && cat.root.parent?.visible && p.z < 1 && Math.abs(p.x) < 1.1 && Math.abs(p.y) < 1.1;
      cat.tag.style.display = show ? "" : "none";
      if (!show) continue;
      const value = Math.min(100, cat.hunger.value + ((now - cat.hunger.at) / 3600000) * cat.hunger.perHour);
      cat.tag.lastChild.firstChild.style.width = `${value}%`;
      cat.tag.classList.toggle("hungry", value >= 70);
      cat.tag.title = `${t("house.hunger")} ${Math.round(value)}`;
      cat.tag.style.transform = `translate(${((p.x + 1) / 2) * w}px, ${((1 - p.y) / 2) * h}px) translate(-50%, -100%)`;
    }
    for (const f of this.figures.values()) {
      if (!f.bubble) continue;
      if (now > f.bubble.until) { this.dropBubble(f); continue; }
      const p = f.head();
      p.y += 0.32;
      p.project(this.camera);
      const show = f.level <= this.level && p.z < 1;
      f.bubble.node.style.display = show ? "" : "none";
      if (show) f.bubble.node.style.transform = `translate(${((p.x + 1) / 2) * w}px, ${((1 - p.y) / 2) * h}px) translate(-50%, -100%)`;
    }
    for (const l of this.labels) {
      const on = l.figure ? l.figure.level <= this.level && l.figure.root.parent?.visible : l.level === this.level;
      const p = l.figure ? l.figure.head() : l.at.clone().setY(l.at.y + l.level * STOREY);
      p.project(this.camera);
      const show = on && p.z < 1 && Math.abs(p.x) < 1.1 && Math.abs(p.y) < 1.1;
      l.node.style.display = show ? "" : "none";
      if (show) l.node.style.transform = `translate(${((p.x + 1) / 2) * w}px, ${((1 - p.y) / 2) * h}px) translate(-50%, -50%)`;
    }
  }

  dispose() {
    this.running = false;
    clearInterval(this.momentTimer);
    document.removeEventListener("visibilitychange", this.onVisibility);
    this.lightFades.clear();
    this.renderer?.dispose();
  }
}
