// One of the cats' models doing one of its actions, for the owner to see (lively.md, 106), as the family's actions
// are seen on the model page. The same box is kept across the 事件 page drawing itself again, so what is playing
// is not cut off by the list coming back.
import * as THREE from "./vendor/three.module.min.js";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { OrbitControls } from "./vendor/OrbitControls.js";

const TALL = 0.3; // metres, standing, as in the house (cat.js)
const files = new Map(); // url -> the loaded file, loaded once

function load(url) {
  if (!files.has(url)) files.set(url, new GLTFLoader().loadAsync(url).catch((e) => { files.delete(url); throw e; }));
  return files.get(url);
}

export function catStage() {
  const el = document.createElement("div");
  el.className = "happen-stage";
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  el.append(renderer.domElement);
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight("#fff8ee", "#b9a58c", 1.8));
  const sun = new THREE.DirectionalLight("#ffffff", 1.3);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(0.32, 40), new THREE.MeshLambertMaterial({ color: "#e9dfd2" }));
  floor.rotation.x = -Math.PI / 2;
  scene.add(floor);
  const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 20);
  camera.position.set(0.5, 0.32, 0.62);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0.13, 0);
  controls.enableDamping = true;
  controls.update();
  const clock = new THREE.Clock();
  let body = null, mixer = null, action = null, clip = null, turn = 0, running = false;

  function resize() {
    const { clientWidth: w, clientHeight: hgt } = el;
    if (!w || !hgt) return;
    renderer.setSize(w, hgt, false);
    camera.aspect = w / hgt;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(el);

  function frame() {
    if (!el.isConnected) { running = false; return; } // off the page: stop until shown again
    requestAnimationFrame(frame);
    mixer?.update(clock.getDelta());
    controls.update();
    renderer.render(scene, camera);
  }

  function again() {
    if (!action) return;
    action.reset().play();
  }

  // ``model``: the cat's file; ``more``: the cats' actions kept apart, looked in when its own file lacks ``name``.
  // Says whether that action was found.
  async function show(model, more, name) {
    const mine = ++turn;
    if (!running) { running = true; clock.getDelta(); requestAnimationFrame(frame); }
    const [gltf, ...batches] = await Promise.all([load(model), ...more.map((u) => load(u).catch(() => ({ animations: [] })))]);
    if (mine !== turn) return true; // something else was picked meanwhile
    if (!body || body.userData.url !== model) {
      if (body) scene.remove(body);
      body = gltf.scene;
      body.userData.url = model;
      body.scale.setScalar(1);
      body.position.set(0, 0, 0);
      body.traverse((o) => { if (o.isMesh) o.frustumCulled = false; });
      body.updateMatrixWorld(true);
      const tall = new THREE.Box3().setFromObject(body).getSize(new THREE.Vector3()).y || 1;
      body.scale.multiplyScalar(TALL / tall);
      scene.add(body);
      mixer = new THREE.AnimationMixer(body);
      action = null;
    }
    clip = [gltf, ...batches].flatMap((g) => g.animations).find((c) => c.name === name) || null;
    action?.stop();
    action = clip ? mixer.clipAction(clip) : null;
    if (action) action.reset().setLoop(THREE.LoopRepeat, Infinity).play();
    return Boolean(action);
  }

  return { el, show, again };
}
