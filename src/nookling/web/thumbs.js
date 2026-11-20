// Pictures of the furniture for the cards in 模型管理 (pages.md, 2): drawn here, one at a time, in a 3D canvas
// nobody sees, from a little above and to the side; then sent home, so after that every device has them. The
// members with a model of their own get one too (pages.md, 4).

import * as THREE from "./vendor/three.module.min.js";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { modelPiece, paletteMaterial, shapePiece } from "/static/house3d.js";
import { h } from "/static/ui.js";

const SIZE = 256;
let renderer = null, scene = null, camera = null;
let queue = Promise.resolve();
const drawn = new Map(); // thumb key -> the picture's address, once it is drawn (or being drawn)

function setUp() {
  if (renderer) return;
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1);
  renderer.setSize(SIZE, SIZE, false);
  scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight("#fff8ee", "#b9a58c", 1.7));
  const sun = new THREE.DirectionalLight("#ffffff", 1.3);
  sun.position.set(3, 6, 4);
  scene.add(sun);
  camera = new THREE.PerspectiveCamera(30, 1, 0.01, 100);
}

// A picture of something in 3D, from ``toward`` (a little above and to the side for furniture, the front for
// a person), sent home under ``key`` so it is not drawn again; the picture's address here.
async function draw(body, key, toward) {
  setUp();
  const holder = new THREE.Group();
  holder.add(body);
  scene.add(holder);
  try {
    const box = new THREE.Box3().setFromObject(holder);
    const size = box.getSize(new THREE.Vector3()), middle = box.getCenter(new THREE.Vector3());
    const far = (Math.max(size.x, size.y, size.z, 0.2) / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) * 1.5;
    camera.position.copy(middle).add(toward.clone().normalize().multiplyScalar(far + Math.max(size.x, size.z) / 2));
    camera.lookAt(middle);
    renderer.render(scene, camera);
    const picture = await new Promise((done) => renderer.domElement.toBlob(done, "image/png"));
    if (!picture) throw new Error("no picture");
    fetch(`/api/thumbs/${key}.png`, { method: "PUT", headers: { "Content-Type": "image/png" }, body: picture })
      .catch(() => {}); // kept at home if it can be; drawn again next time if not
    return URL.createObjectURL(picture);
  } finally {
    scene.remove(holder);
  }
}

// One after another, and each only once in this page.
function once(key, make) {
  if (!drawn.has(key)) {
    const next = queue.then(make).catch(() => null);
    queue = next;
    drawn.set(key, next);
  }
  return drawn.get(key);
}

// The picture of a kind of furniture: the one kept at home, else drawn now. null if it can't be drawn.
export function thumb(kind, palettes) {
  if (kind.thumb) return Promise.resolve(kind.thumb);
  return once(kind.thumb_key, async () => {
    const body = kind.model
      ? await modelPiece(kind, paletteMaterial("base", palettes), kind.mount === "wall")
      : shapePiece(kind, {});
    return draw(body, kind.thumb_key, new THREE.Vector3(0.75, 0.6, 1));
  });
}

// A name for a picture of anything else: 16 hex digits, from two different FNV-1a hashes of the words.
function keyOf(words) {
  const fnv = (seed) => {
    let x = seed;
    for (const ch of words) x = Math.imul(x ^ ch.codePointAt(0), 16777619) >>> 0;
    return x.toString(16).padStart(8, "0");
  };
  return fnv(2166136261) + fnv(84696351);
}

// The picture of a member with a model of her own (her version of it in the key): kept at home, else drawn.
export function avatarThumb(member) {
  const key = keyOf(`member:${member.id}:${member.avatar}`);
  return once(key, async () => {
    const kept = await fetch(`/api/thumbs/${key}.png`);
    if (kept.ok) return URL.createObjectURL(await kept.blob());
    const gltf = await new GLTFLoader().loadAsync(member.url || `/api/members/${member.id}/avatar?v=${member.avatar}`);
    return draw(gltf.scene, key, new THREE.Vector3(0.25, 0.15, 1));
  });
}

// The picture of one of the cats' models kept ahead of time (lively.md, 73): kept at home, else drawn, from
// in front and a little to its side. Its id is cut from what is in the file, so the picture never goes stale.
export function catThumb(model) {
  const key = keyOf(`cat:${model.id}`);
  return once(key, async () => {
    const kept = await fetch(`/api/thumbs/${key}.png`);
    if (kept.ok) return URL.createObjectURL(await kept.blob());
    const gltf = await new GLTFLoader().loadAsync(`/api/happenings/cats/${model.id}/file`);
    return draw(gltf.scene, key, new THREE.Vector3(0.7, 0.35, 1));
  });
}

// What a member looks like on a card: the picture of her model, or her colour and the first letter of her name.
export function memberFace(m) {
  if (!m.avatar) return h("div", { class: "gal-thumb mp-tile mp-silhouette", style: `--who:${m.color}` }, Array.from(m.name)[0] || "?");
  const face = h("img", { class: "gal-thumb", alt: "", draggable: "false" });
  avatarThumb(m).then((src) => { if (src) face.src = src; });
  return face;
}
