// One of them as she looks in the home (lively.md, 95): her model alone, standing as she stands about the house,
// from in front, in daylight, on a plain ground. Nothing of the house: where she is and what she is doing are not
// what this picture is for. Or one of the cats, sitting, the same way (lively.md, 103): ``cat`` its id, ``catmodel``
// its model when it is not about. Opened by a hidden browser (photos.portrait); the picture is sent home and kept.

import * as THREE from "three";
import { Cat } from "/static/cat.js";
import { Figure, loadActions } from "/static/people.js";

const WIDE = 768, HIGH = 1024;
const FILLS = 0.86; // how much of the picture's height she takes, head to feet
const CAT_FILLS = 0.7; // ...and of its width the cat, sitting
const SETTLED = 1.2; // seconds into standing about: past the fade from the pose her model was made in
const RAISED = 0.06; // of her height, the camera above her middle: a little above, as one looks at someone
const CAT_RAISED = 0.45; // of its height: one looks down at a cat

const asked = new URLSearchParams(location.search);
const data = await fetch("/api/house").then((r) => { if (!r.ok) throw new Error("读不到家里的状态"); return r.json(); });

const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(WIDE, HIGH, false);
document.getElementById("stage").append(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color("#ece6dc");
scene.add(new THREE.HemisphereLight("#fff8ee", "#b9a58c", 1.6));
const sun = new THREE.DirectionalLight("#ffffff", 1.4);
sun.position.set(1.5, 4, 5); // from in front and a little above: the face lit, not the back
scene.add(sun);
const fill = new THREE.DirectionalLight("#ffffff", 0.5);
fill.position.set(-3, 2, 2);
scene.add(fill);

let root, cat = null;
if (asked.get("cat")) {
  // The cat as the house draws it: its model, its actions (its own, and the cats' shared ones), sitting.
  const info = (data.cats || []).find((c) => c.id === asked.get("cat"));
  const model = info?.v || asked.get("catmodel");
  if (!model) throw new Error("没有这只猫的模型");
  cat = new Cat();
  const more = (info?.actions || []).map((b) => `/api/happenings/cat-actions/${b}/file`);
  await cat.load(`/api/happenings/cats/${model}/file`, info?.clips || {}, more);
  if (!cat.play("sit")) cat.play("stand");
  cat.mixer.update(SETTLED);
  root = cat.root;
} else {
  const person = (data.people || []).find((p) => p.id === asked.get("member"));
  if (!person) throw new Error("家里没有这个人");
  // Her model with the house's actions, as she is drawn in the house; no actions: the model as it came.
  const all = await loadActions(data.actions).catch(() => null);
  const figure = new Figure(person);
  await figure.load(all?.complete ? all : null);
  figure.playUse("idle");
  figure.mixer?.update(SETTLED);
  root = figure.root;
}
scene.add(root);
root.updateMatrixWorld(true);

const box = new THREE.Box3().setFromObject(root, true);
const size = box.getSize(new THREE.Vector3()), middle = box.getCenter(new THREE.Vector3());
const camera = new THREE.PerspectiveCamera(26, WIDE / HIGH, 0.01, 100);
const tan = Math.tan(camera.fov * Math.PI / 360);
const fills = cat ? CAT_FILLS : FILLS;
const distance = Math.max(size.y / fills, Math.max(size.x, size.z) / fills / camera.aspect) / (2 * tan) + size.z / 2;
const raised = cat ? CAT_RAISED : RAISED;
camera.position.set(middle.x, middle.y + size.y * raised + (cat ? distance * 0.25 : 0), middle.z + distance); // faces +z
camera.lookAt(middle);
renderer.render(scene, camera);

const picture = await new Promise((done) => renderer.domElement.toBlob(done, "image/png"));
if (!picture) throw new Error("画面没有生成");
const saved = await fetch(`/api/photos/${encodeURIComponent(asked.get("name"))}`, {
  method: "PUT",
  headers: { "Content-Type": "image/png" },
  body: picture,
});
if (!saved.ok) throw new Error("画面没有保存成功");
document.title = "done";
