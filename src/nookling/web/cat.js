// The cat in the garden, drawn (lively.md, 70, 71, 74). The home says where it is and what it is doing this minute
// (sitting, licking a paw, lying, asleep, eating; or, in answer to one of the family, playing, backing off,
// coming over); this page draws that and nothing of its own. What is the page's is only how it gets from one to
// the next, by the actions its model has for that (standing up before it lies down, waking before it gets up),
// that it walks to where it is to be, and that it is seen to walk in when it comes while the page is open, and
// to walk out when it goes.

import * as THREE from "three";
import { GLTFLoader } from "./vendor/GLTFLoader.js";

const TALL = 0.3; // metres, standing: the model is made to this, whatever size it came in
const WALK = 0.4; // metres per second
const FAST = { startle: 3.2, come: 1.6, zoom: 3.0 }; // times that, by what it is on its way for
const FADE = 0.3; // seconds from one action into the next
// How it holds itself for each thing the home says it is doing, and the action of that thing itself where it is
// not just holding still.
const POSE = {
  sit: "sit", groom: "sit", lie: "lie", sleep: "sleep", eat: "stand", stand: "stand",
  play: "stand", crouch: "stand", come: "stand", back: "sit", startle: "stand", purr: "sit", roll: "lie",
  ask: "stand", // hungry, at the feet of the one it has come to (lively.md, 76)
  stalk: "stand", pounce: "stand", mew: "stand", // what it does by itself as well (lively.md, 83)
  walk: "stand", zoom: "stand", sniff: "stand", sun: "lie", rub: "stand", // ...when it has a mind to (lively.md, 89)
  wants: "stand", // at the feet of one of them, asking her for something (lively.md, 91)
};
const DOING = {
  groom: "lick", eat: "eat", play: "play", crouch: "crouch", startle: "crouch", ask: "meow",
  stalk: "crouch", pounce: "play", mew: "meow", sniff: "crouch", wants: "meow",
};
// Which way it gets from how it is to how it is to be, one step at a time, and the action that takes it there.
const NEXT = {
  stand: { sit: "sit", lie: "lie", sleep: "lie" },
  sit: { stand: "stand", lie: "stand", sleep: "stand" },
  lie: { stand: "stand", sit: "stand", sleep: "sleep" },
  sleep: { lie: "lie", stand: "lie", sit: "lie" },
};
const BY = { "stand>sit": "sit_down", "sit>stand": "stand_up", "stand>lie": "lie_down", "lie>stand": "get_up", "lie>sleep": "doze", "sleep>lie": "wake" };

export class Cat {
  constructor() {
    this.root = new THREE.Group();
    this.clips = {};
    this.doing = "sit";
    this.pose = "sit";
    this.aim = null; // where it is to be other than its spot: [x, z], in answer to someone
    this.face = null; // the way it looks when it is there, other than its spot's
  }

  // ``clips``: for each thing it does, the name of that action (the home found them by name); ``more``: the
  // cats' actions to look in for what its own file lacks (lively.md, 77), as the family's are shared.
  async load(url, clips, more = []) {
    const loader = new GLTFLoader();
    const [gltf, ...batches] = await Promise.all([url, ...more].map((u, i) => loader.loadAsync(u).catch((e) => {
      if (!i) throw e; // the cat itself must load; a batch of actions that will not is done without
      return { animations: [] };
    })));
    const body = gltf.scene;
    body.traverse((o) => {
      if (!o.isMesh) return;
      o.castShadow = true;
      o.frustumCulled = false; // a skinned mesh's own box is where it stood when it was made
    });
    body.updateMatrixWorld(true);
    const tall = new THREE.Box3().setFromObject(body).getSize(new THREE.Vector3()).y || 1;
    body.scale.multiplyScalar(TALL / tall);
    this.root.add(body);
    this.mixer = new THREE.AnimationMixer(body);
    this.mixer.addEventListener("finished", () => {
      const done = this.onDone;
      this.onDone = null;
      done?.();
    });
    const pool = [gltf, ...batches.reverse()].flatMap((g) => g.animations); // its own first, then the newest
    for (const [use, name] of Object.entries(clips || {})) {
      const clip = pool.find((c) => c.name === name);
      if (clip) this.clips[use] = clip;
    }
  }

  play(use, once = false) {
    const clip = this.clips[use];
    if (!clip) return false;
    const next = this.mixer.clipAction(clip);
    if (next === this.action && !once) return true;
    next.reset();
    next.setLoop(once ? THREE.LoopOnce : THREE.LoopRepeat, Infinity);
    next.clampWhenFinished = once;
    if (this.action && this.action !== next) next.crossFadeFrom(this.action, FADE, false);
    next.play();
    this.action = next;
    return true;
  }

  // As it is: what it is doing where that has an action of its own and it is placed for it, else just so.
  rest() {
    if (POSE[this.doing] === this.pose && this.play(DOING[this.doing])) return;
    if (!this.play(this.pose) && !this.play("sit")) this.play("stand");
  }

  // One step towards how it is to be, by the action for it; a model without that action is just seen so.
  hop(to) {
    const land = () => {
      this.pose = to;
      this.busy = false;
      this.rest();
    };
    this.busy = true;
    if (this.play(BY[`${this.pose}>${to}`], true)) this.onDone = land;
    else land();
  }

  // What the home says it is doing now. ``aim``: where it is to be for that, when not on its spot (at her feet,
  // or further off from her); ``face``: the way it looks there (towards her).
  does(what, aim = null, face = null) {
    this.doing = POSE[what] ? what : "sit";
    this.aim = aim;
    this.face = face;
  }

  // Where it is to be just now: where what it is doing has it, else its spot.
  goal() {
    return this.aim || this.spot.at;
  }

  // Where the home says it is: {at: [x, z], y: the ground's height there, edge: [x, z], heading}. ``walkIn``: it
  // has only just come, and is seen to; ``route``: the way there on foot from where it is (it lives here, and
  // has gone to another room: lively.md, 75); otherwise it is simply there, as it is.
  settle(spot, walkIn, route = null) {
    const same = this.spot && Math.hypot(this.spot.at[0] - spot.at[0], this.spot.at[1] - spot.at[1]) < 0.05;
    this.spot = spot;
    this.leaving = false;
    if (same) return;
    if (route?.length) {
      // Up and over there along the way; update() takes it point by point, then has it as it is to be.
      this.path = route.map((p) => [p.x, p.z]);
      return;
    }
    this.path = null;
    this.walking = null;
    this.busy = false;
    this.onDone = null;
    if (walkIn && this.clips.walk) {
      this.root.position.set(spot.edge[0], spot.y || 0, spot.edge[1]);
      this.pose = "stand";
      this.walk(spot.at, () => this.rest());
      return;
    }
    const [x, z] = this.goal();
    this.root.position.set(x, spot.y || 0, z);
    this.root.rotation.y = this.face ?? spot.heading;
    this.pose = POSE[this.doing];
    this.rest();
    this.mixer?.update(0);
  }

  walk(to, then) {
    this.walking = { to, then };
    if (!(FAST[this.doing] && this.play("run"))) this.play("walk");
  }

  // It has gone: it gets up, walks to the edge it came in by, and ``gone`` takes it out of the picture.
  leave(gone) {
    if (this.leaving) return;
    this.leaving = true;
    this.gone = gone;
  }

  update(dt) {
    if (!this.mixer) return;
    this.mixer.update(dt);
    if (this.walking) {
      const p = this.root.position, [x, z] = this.walking.to;
      const dx = x - p.x, dz = z - p.z, dist = Math.hypot(dx, dz), step = WALK * (FAST[this.doing] || 1) * dt;
      if (dist > 0.01) this.root.rotation.y = Math.atan2(dx, dz); // the model faces +z
      if (dist <= step) {
        p.set(x, p.y, z);
        const { then } = this.walking;
        this.walking = null;
        then();
      } else p.set(p.x + (dx / dist) * step, p.y, p.z + (dz / dist) * step);
      return;
    }
    if (this.busy) return;
    // Not where it is to be (it is to go to her, or off from her, or back to its spot): up on its feet and over.
    const [gx, gz] = this.leaving ? this.spot.edge : this.goal();
    const off = Math.hypot(gx - this.root.position.x, gz - this.root.position.z) > 0.08;
    const want = this.leaving || off ? "stand" : POSE[this.doing];
    if (this.pose !== want) return this.hop(NEXT[this.pose][want]);
    if (this.leaving) {
      if (!this.clips.walk) return this.gone?.();
      return this.walk(this.spot.edge, () => this.gone?.());
    }
    if (off) {
      if (!this.clips.walk) this.root.position.set(gx, this.root.position.y, gz);
      else {
        const next = this.path?.length ? this.path.shift() : [gx, gz]; // along its way, then to the very spot
        return this.walk(next, () => { if (!this.path?.length) this.rest(); });
      }
    }
    this.path = null;
    this.root.position.y = this.spot.y || 0; // on the grass, on its cushion: the ground where it now is
    // There: looking the way it is to (at her, when it is by her; as its spot has it otherwise), turned to by degrees.
    const to = this.face ?? this.spot.heading;
    let turn = to - this.root.rotation.y;
    turn = Math.atan2(Math.sin(turn), Math.cos(turn));
    if (Math.abs(turn) > 0.01) this.root.rotation.y += turn * Math.min(1, dt * 6);
    this.rest();
  }
}
