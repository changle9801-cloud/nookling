// The home as it is right now, from a little above whoever is taking the photo; then the picture is sent home. Opened by
// a hidden browser (photos.py). Names and speech bubbles are page text, not part of the 3D, so they aren't in the picture.

import * as THREE from "three";
import { HouseView } from "/static/house3d.js";
import { HomeClock } from "/static/homeclock.js";

const DISTANCE = 15; // metres
const POLAR = 0.72; // how far from straight down: high enough to see over the walls in front
const SETTLE = 2500; // milliseconds for everyone to be in their places
// Going over to look at someone (lively.md, 46): a close picture of her, from the side the one looking stands on.
const FILLS = 0.42; // how much of the picture's height she takes: herself, and what she is sitting at
const RAISED = 0.38; // radians above level: over a table or the back of a chair between them
const ASIDE = 0.6; // radians round from the one looking, so that her own back is not what the picture is of
const FILLS_SELF = 0.62; // looking at herself (lively.md, 47): nearer, it is her hair and her clothes she is after
const ROUND = [0, 0.6, -0.6, 1.2, -1.2, 1.9, -1.9, Math.PI]; // radians round from the angle wanted, tried in turn
// A picture of several of them standing in a row (lively.md, 52): from in front, all of them in it.
const ROW_HIGH = 0.5; // how much of the picture's height the tallest of them takes
const ROW_WIDE = 0.78; // ...and of its width the row, shoulder to shoulder
const ROW_RAISED = 0.4; // radians above level: a camera on a stand, above their heads (lower than the page lets one look)
const ROW_ROUND = [0, 0.3, -0.3, 0.6, -0.6, 0.9, -0.9]; // radians round from straight in front, tried in turn
const CAT_AROUND = 0.45; // metres: a close picture of the cat takes in this much, so what it sits by is seen too
// A selfie she holds herself (lively.md, 98).
const HEAD = 0.27; // metres from the top of her to her eyes: their heads are big
const FACE_ABOVE_BONE = 0.17; // metres from her head bone (the bottom of her head) up to her eyes
const ARM = 0.75; // metres in front of her face
const ARM_UP = 0.1; // ...and above it
const HELD_FOV = 62; // degrees: a phone's camera, wide

const asked = new URLSearchParams(location.search);
const view = new HouseView(document.getElementById("stage"), { quality: "high" });
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

if (!view.renderer) throw new Error("房间画面无法绘制");
view.still = true; // a picture of how things stand: nothing is shown on its way in
const [data, clock] = await Promise.all([
  fetch("/api/house").then((r) => { if (!r.ok) throw new Error("读不到家里的状态"); return r.json(); }),
  fetch("/api/clock").then((r) => { if (!r.ok) throw new Error("读不到小窝时间"); return r.json(); }),
]);
const homeTime = new HomeClock();
homeTime.set(clock);
// A close picture of someone is taken in plain daylight whatever the hour: by lamplight at night fair hair read as
// dark brown, and the look of her is what the picture is for.
view.setSky({ follow: !asked.get("who"), scrubbing: true, now: () => homeTime.date() });
const roomId = asked.get("room");
const room = roomId ? data.rooms.find((r) => r.id === roomId && r.at) : null;
const observer = (data.people || []).find((person) => person.id === asked.get("member"));
// Someone else's bedroom is seen only by one who is in it together with whose it is: she walked in on her.
const inRoom = (id) => !!room && data.where?.[id]?.room === room.id;
const anothers = !!room?.owner && room.owner !== observer?.id;
if (roomId && (!observer || !room || (anothers && !(inRoom(observer.id) && inRoom(room.owner))))) {
  throw new Error("不能观察这间房");
}
if (room) {
  // Keep the complete floor plan for real doors and exterior windows. Only draw this room's contents;
  // filtering data.rooms would turn neighbouring walls into outside walls and invent windows.
  const drawRoom = view.room.bind(view);
  view.room = (group, r, ...rest) => { if (r.id === room.id) drawRoom(group, r, ...rest); };
  data.pieces = data.pieces.filter((p) => p.room === room.id);
  data.people = (data.people || []).filter((p) => data.where?.[p.id]?.room === room.id);
}
await view.show(data);
await sleep(SETTLE);

const hers = view.figures.get(asked.get("member"));
if (room || hers) {
  const at = view.controls.target.clone();
  let distance = DISTANCE;
  if (room) {
    const cell = data.scale.cell, floor = (room.level ?? 0) * data.scale.storey;
    const width = room.size[0] * cell, depth = room.size[1] * cell, height = data.scale.wall;
    at.set(room.at[0] * cell + width / 2, floor + height / 2, room.at[1] * cell + depth / 2);
    const radius = Math.hypot(width, depth, height) / 2;
    distance = radius / Math.sin(view.camera.fov * Math.PI / 360) * 1.06;
    view.setLevel(room.level ?? 0);
    for (const [level, group] of view.floors) group.visible = level === (room.level ?? 0);
    if (view.garden) view.garden.visible = false;
    if (view.falling) view.falling.visible = false;
  } else {
    hers.root.getWorldPosition(at);
    view.setLevel(hers.level ?? 0);
  }
  const azimuth = Math.PI / 4;
  view.controls.target.copy(at);
  view.controls.minDistance = 1;
  view.controls.maxDistance = 1000;
  view.camera.position.set(
    at.x + distance * Math.sin(POLAR) * Math.sin(azimuth),
    at.y + distance * Math.cos(POLAR),
    at.z + distance * Math.sin(POLAR) * Math.cos(azimuth),
  );
  view.controls.update();
  view.wallKey = "";
  view.showWalls();
}
// She went over to look at someone (or stopped to look at herself): close, on her, from the looker's side. One
// who is not in this room after all leaves the picture as it was, of the whole room. Several named: they stand
// in a row for a picture of them all, taken from in front.
const named = room ? (asked.get("who") || "").split(",").filter((id) => id && inRoom(id) && view.figures.get(id)) : [];
// The cat in the garden (lively.md, 71): she went out to it, and the picture is close, on it, as it is. A cat
// that has gone meanwhile leaves the picture of the garden as it was.
const meant = asked.get("who") || "", one = /^cat(-|$)/.test(meant) ? view.cats.get(meant) : null; // which cat (lively.md, 77)
const cat = room && one?.root.parent && one.spot && inRoom(observer.id) ? one : null;
// She holds the camera herself (lively.md, 98): at arm's length in front of her face, a little above, so that
// what is in it is what is really by her. Put round her from in front, the home's camera took whoever sat beside
// her on the sofa, or the desk and the top of her head; and when it could not find her it took the whole room.
const held = asked.get("held") === "1";
if (held) {
  const me = room && inRoom(observer.id) ? view.figures.get(observer.id) : null;
  if (!me) throw new Error("她不在这间屋里，拍不到自己");
  me.root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(me.root, true);
  const middle = box.getCenter(new THREE.Vector3());
  // Her face: a little above her head bone, where her model has one; else down from the top of her (hair worn
  // up makes the top of her the wrong thing to go by).
  let bone = null;
  me.root.traverse((o) => { if (!bone && o.isBone && /head$/i.test(o.name)) bone = o; });
  const face = bone
    ? bone.getWorldPosition(new THREE.Vector3()).add(new THREE.Vector3(0, FACE_ABOVE_BONE, 0))
    : new THREE.Vector3(middle.x, box.max.y - HEAD, middle.z);
  const front = new THREE.Vector3(Math.sin(me.root.rotation.y), 0, Math.cos(me.root.rotation.y));
  view.scene.background = new THREE.Color(0xcfe4f2);
  view.camera.fov = HELD_FOV;
  view.camera.near = 0.05; // the house's own is half a metre: an arm's length went through her face
  view.camera.updateProjectionMatrix();
  view.controls.minDistance = 0.05;
  view.controls.maxPolarAngle = Math.PI / 2;
  view.controls.target.copy(face).add(new THREE.Vector3(0, -HEAD * 0.6, 0)); // her face and shoulders
  view.camera.position.copy(face).addScaledVector(front, ARM).add(new THREE.Vector3(0, ARM_UP, 0));
  view.controls.update();
  view.wallKey = "";
  view.showWalls();
} else if (named.length || cat) {
  const row = cat ? [cat] : named.map((id) => view.figures.get(id));
  const looked = row[0];
  const together = row.length > 1;
  const up = new THREE.Vector3(0, 1, 0);
  const box = new THREE.Box3();
  for (const figure of row) box.union(new THREE.Box3().setFromObject(figure.root));
  const size = box.getSize(new THREE.Vector3());
  const at = box.getCenter(new THREE.Vector3());
  at.y = box.min.y + size.y * (together ? 0.5 : 0.6);
  const front = new THREE.Vector3();
  for (const figure of row) front.add(new THREE.Vector3(Math.sin(figure.root.rotation.y), 0, Math.cos(figure.root.rotation.y)));
  if (front.lengthSq() < 0.01) front.set(0, 0, 1);
  front.normalize();
  const from = new THREE.Vector3();
  if (!together && hers && hers !== looked) hers.root.getWorldPosition(from).sub(at).setY(0);
  if (together || from.lengthSq() < 0.09) from.copy(front); // herself, or all of them: from in front
  else {
    // From in front of the one looked at, leaning to the side the looker stands on: it is her face and what she
    // is doing that the looker came for, and a camera at the looker's own eyes would as often show the back of a
    // head. Never straight over the looker's own shoulder.
    from.normalize();
    const round = from.clone().multiplyScalar(0.6).add(front);
    if (round.lengthSq() < 0.01) round.set(-from.z, 0, from.x);
    round.normalize();
    if (round.dot(from) > Math.cos(ASIDE)) round.copy(from).applyAxisAngle(up, ASIDE);
    from.copy(round);
  }
  from.normalize();
  const self = !hers || hers === looked;
  view.scene.background = new THREE.Color(0xcfe4f2); // the daylight outside the windows, not an unlit void
  const tan = Math.tan(view.camera.fov * Math.PI / 360);
  let distance, raised = RAISED, rounds = ROUND;
  if (together) {
    // Far enough for the tallest to fit and for the row to fit across: how wide it is as seen from in front.
    const across = new THREE.Vector3(front.z, 0, -front.x);
    const spots = row.map((figure) => figure.root.getWorldPosition(new THREE.Vector3()).dot(across));
    const wide = Math.max(...spots) - Math.min(...spots) + 1.1; // and half a figure's width at either end
    distance = Math.max(size.y / ROW_HIGH, wide / ROW_WIDE / view.camera.aspect) / (2 * tan);
    raised = ROW_RAISED;
    view.controls.maxPolarAngle = Math.PI / 2;
    rounds = ROW_ROUND;
  } else {
    const extent = Math.min(2.4, Math.max(cat ? CAT_AROUND : 0.9, size.x, size.y, size.z));
    distance = extent / (self ? FILLS_SELF : FILLS) / (2 * tan);
  }
  const place = (dir) => {
    view.controls.target.copy(at);
    view.camera.position.set(
      at.x + dir.x * distance * Math.cos(raised),
      at.y + distance * Math.sin(raised),
      at.z + dir.z * distance * Math.cos(raised),
    );
    view.controls.update();
    view.wallKey = "";
    view.showWalls();
    view.scene.updateMatrixWorld(true);
  };
  // Nothing in the way: sitting at her desk, a picture from in front was the desk and the top of her head. The
  // angle wanted first, then round to either side until her chest and her lap are both seen (or as near as it
  // gets); of a row, the chest and the shins of each of them.
  const theirs = (o) => { for (let n = o; n; n = n.parent) if (row.some((figure) => figure.root === n)) return true; return false; };
  const shown = (o) => { for (let n = o; n; n = n.parent) if (!n.visible) return false; return true; };
  const seen = together
    ? row.flatMap((figure) => {
      const each = new THREE.Box3().setFromObject(figure.root), spot = figure.root.getWorldPosition(new THREE.Vector3());
      return [0.65, 0.12].map((part) => new THREE.Vector3(spot.x, each.min.y + (each.max.y - each.min.y) * part, spot.z));
    })
    : [at, new THREE.Vector3(at.x, box.min.y + size.y * 0.3, at.z)];
  const hidden = (dir) => {
    place(dir);
    let count = 0;
    for (const point of seen) {
      const way = point.clone().sub(view.camera.position), far = way.length();
      const ray = new THREE.Raycaster(view.camera.position, way.normalize(), 0.05, Math.max(0.1, far - (together ? 0.45 : 0.15)));
      ray.camera = view.camera;
      if (ray.intersectObjects(view.scene.children, true).some((h) => shown(h.object) && !theirs(h.object))) count += 1;
    }
    return count;
  };
  let best = null;
  for (const turn of rounds) {
    const dir = from.clone().applyAxisAngle(up, turn);
    const count = hidden(dir);
    if (!best || count < best.count) best = { dir, count };
    if (!count) break;
  }
  place(best.dir);
}
view.renderer.render(view.scene, view.camera);
const picture = await new Promise((done) => view.renderer.domElement.toBlob(done, "image/png"));
if (!picture) throw new Error("房间画面没有生成");
const saved = await fetch(`/api/photos/${encodeURIComponent(asked.get("name"))}`, {
  method: "PUT",
  headers: { "Content-Type": "image/png" },
  body: picture,
});
if (!saved.ok) throw new Error("房间画面没有保存成功");
document.title = "done";
