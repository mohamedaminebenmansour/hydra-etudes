// 3D view (Three.js) of the chosen variant of a new reservoir, 1 unit = 1 m, z up = Three's y. Built from the M2
// elements of its trace (levels z0 / z1 and sizes = inputs of the steps M2.EL.<name>.A / .z, given by the server):
// shaft, columns + bracing rings + ring beam, footings or ring raft, or a ground tank. Drawing only: no value is
// computed here, positions between the given levels are a picture. It turns slowly; a click on an element calls
// onSelect(name). Same loading, controls and fallback as tower3d.js.

import { html, reducedMotion } from "../format.js";
import { loadThree } from "../libs.js";

const FOV = 28;
const STEP = Math.PI / 12;
const HOME = { azimuth: Math.PI / 5, polar: 1.25 };
const MAX_PIXEL_RATIO = 2;
const SPIN = 0.6; // turns per minute (OrbitControls.autoRotateSpeed 2 = 1 turn per 30 s)

const color = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/**
 * Draw the variant in `box`. `model` = {elements: [{name, label, shape, dims, z0, z1}], columns: {r_base, r_top},
 * geometry: {D, Hw}}, `T` = texts (ui_fr.yaml reservoir.views.retenue). Returns {highlight(name), stop()}.
 */
export function mountReservoir(box, model, T, { onSelect, aria } = {}) {
  box.innerHTML = html`
    <div class="stage" tabindex="0" role="img" aria-label="${aria ?? ""}"><p class="hint stage-message">${T.loading_3d}</p></div>
    <div class="stage-tools">
      <button type="button" data-tool="left" aria-label="${T.tools.left}">◀</button>
      <button type="button" data-tool="right" aria-label="${T.tools.right}">▶</button>
      <button type="button" data-tool="spin" aria-pressed="false">${T.tools.spin}</button>
      <button type="button" data-tool="home">${T.tools.home}</button>
    </div>`;
  let scene = null;
  let selected = null;
  let gone = false;
  loadThree().then((lib) => {
    if (gone) return;
    scene = build(lib, box, model, onSelect);
    scene.highlight(selected);
  }).catch((error) => {
    console.warn(error);
    const message = box.querySelector(".stage-message");
    if (message) message.textContent = T.no_3d;
    box.querySelector(".stage-tools").hidden = true;
  });
  return {
    highlight(name) {
      selected = name;
      scene?.highlight(name);
    },
    stop() {
      gone = true;
      scene?.stop();
    },
  };
}

function build({ THREE, OrbitControls }, box, model, onSelect) {
  const stage = box.querySelector(".stage");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  stage.replaceChildren(renderer.domElement);
  renderer.setPixelRatio(Math.min(devicePixelRatio, MAX_PIXEL_RATIO));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(FOV, 1, 0.5, 800);
  scene.add(new THREE.HemisphereLight(0xffffff, 0xa9a59c, 2.1));
  const sun = new THREE.DirectionalLight(0xffffff, 2);
  sun.position.set(20, 50, 30);
  scene.add(sun);

  const { DoubleSide } = THREE;
  const els = model.elements.filter((e) => e.z0 !== null && e.z1 !== null);
  const byName = Object.fromEntries(els.map((e) => [e.name, e]));
  const col = byName.columns;
  const rAt = (z) => { // radius of the column axes at level z (straight between foot and top)
    const { r_base: rb, r_top: rt } = model.columns;
    if (!col || rb === null || rt === null) return rb ?? rt ?? 0;
    const t = Math.min(Math.max((z - col.z0) / (col.z1 - col.z0 || 1), 0), 1);
    return rb + (rt - rb) * t;
  };
  const n = col?.dims.n ?? 0;
  const angle = (k) => (2 * Math.PI * k) / Math.max(n, 1);

  const lathe = (r0, r1, z0, z1, material) => new THREE.Mesh(new THREE.LatheGeometry(
    [[r0, z0], [r1, z0], [r1, z1], [r0, z1], [r0, z0]].map(([r, z]) => new THREE.Vector2(Math.max(r, 0.001), z)), 64), material);
  const box3 = (w, h, depth, material) => new THREE.Mesh(new THREE.BoxGeometry(w, h, depth), material);
  const beam = (a, b, z, w, h, material) => { // horizontal beam from point a to point b (x, z of the plan) at level z
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const m = box3(length, h, w, material);
    m.position.set((a[0] + b[0]) / 2, z, (a[1] + b[1]) / 2);
    m.rotation.y = -Math.atan2(b[1] - a[1], b[0] - a[0]);
    return m;
  };
  const at = (r, k) => [r * Math.cos(angle(k)), r * Math.sin(angle(k))];

  const shapes = {
    disc: (e, m) => lathe(0, e.dims.D / 2, e.z0, e.z1, m),
    annulus: (e, m) => lathe(e.dims.r, e.dims.r + e.dims.b, e.z0, e.z1, m),
    shaft: (e, m) => lathe(e.dims.Ds / 2 - e.dims.t, e.dims.Ds / 2, e.z0, e.z1, m),
    ring_raft: (e, m) => lathe(e.dims.r - e.dims.w / 2, e.dims.r + e.dims.w / 2, e.z0, e.z1, m),
    partition: (e, m) => {
      const D = model.geometry.D ?? e.dims.L;
      const p = box3(e.dims.L ?? D, e.z1 - e.z0, e.dims.e_p, m);
      p.position.y = (e.z0 + e.z1) / 2;
      return p;
    },
    columns: (e, m) => {
      const g = new THREE.Group();
      for (let k = 0; k < n; k += 1) {
        const [ax, ay] = at(rAt(e.z0), k);
        const [bx, by] = at(rAt(e.z1), k);
        const a = new THREE.Vector3(ax, e.z0, ay);
        const b = new THREE.Vector3(bx, e.z1, by);
        const c = new THREE.Mesh(new THREE.CylinderGeometry(e.dims.D / 2, e.dims.D / 2, a.distanceTo(b), 20), m);
        c.position.copy(a).add(b).multiplyScalar(0.5);
        c.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
        g.add(c);
      }
      return g;
    },
    ring: (e, m) => {
      const g = new THREE.Group();
      const z = (e.z0 + e.z1) / 2;
      const r = rAt(z);
      for (let k = 0; k < n; k += 1) g.add(beam(at(r, k), at(r, k + 1), z, e.dims.b, e.z1 - e.z0, m));
      return g;
    },
    radial: (e, m) => {
      const g = shapes.ring(e, m);
      const z = (e.z0 + e.z1) / 2;
      for (let k = 0; k < n; k += 1) g.add(beam([0, 0], at(rAt(z), k), z, e.dims.b, e.z1 - e.z0, m));
      return g;
    },
    footings: (e, m) => {
      const g = new THREE.Group();
      for (let k = 0; k < (e.dims.n ?? n); k += 1) {
        const f = box3(e.dims.B, e.z1 - e.z0, e.dims.B, m);
        const [x, y] = at(rAt(col ? col.z0 : e.z1), k);
        f.position.set(x, (e.z0 + e.z1) / 2, y);
        f.rotation.y = -angle(k);
        g.add(f);
      }
      return g;
    },
  };

  const concrete = new THREE.Color(color("--concrete"));
  const accent = new THREE.Color(color("--accent"));
  const see = new Set(["roof", "wall", "top_ring_beam", "bottom_ring_beam"]); // seen through: the water shows
  const parts = new Map();
  let extent = 1;
  for (const e of els) {
    const draw = shapes[e.shape];
    if (!draw) continue;
    const m = new THREE.MeshLambertMaterial({ color: concrete.clone(), side: DoubleSide,
      transparent: see.has(e.name), opacity: see.has(e.name) ? 0.55 : 1, depthWrite: !see.has(e.name) });
    const object = draw(e, m);
    object.traverse((o) => { o.userData.element = e.name; });
    scene.add(object);
    parts.set(e.name, { object, m });
    const r = { disc: e.dims.D / 2, annulus: e.dims.r + e.dims.b, shaft: e.dims.Ds / 2, ring_raft: e.dims.r + e.dims.w / 2 }[e.shape];
    extent = Math.max(extent, r ?? 0, rAt(e.z0) + (e.dims.B ?? 0));
  }
  const floor = byName.bottom_slab?.z1 ?? byName.wall?.z0;
  if (floor !== undefined && model.geometry.D && model.geometry.Hw) {
    const blue = new THREE.MeshLambertMaterial({ color: color("--water"), transparent: true, opacity: 0.5, depthWrite: false });
    scene.add(lathe(0, model.geometry.D / 2 - 0.02, floor, floor + model.geometry.Hw, blue));
  }
  const soil = new THREE.MeshLambertMaterial({ color: color("--soil"), side: DoubleSide, transparent: true, opacity: 0.35, depthWrite: false });
  scene.add(lathe(0, extent * 1.6, -0.02, 0, soil));

  const zMin = Math.min(...els.map((e) => e.z0), 0);
  const zMax = Math.max(...els.map((e) => e.z1), 1);
  const target = new THREE.Vector3(0, (zMin + zMax) / 2, 0);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableZoom = false;
  controls.enablePan = false;
  controls.minPolarAngle = 0.4;
  controls.maxPolarAngle = 1.62;
  controls.target.copy(target);
  controls.autoRotateSpeed = 2 * SPIN;
  let { azimuth, polar } = HOME;
  const place = () => {
    const tan = Math.tan((FOV * Math.PI) / 360);
    const fit = Math.max((zMax - zMin) / 2 / tan, (extent * 1.3) / (tan * camera.aspect));
    camera.position.setFromSphericalCoords(fit * 1.1, polar, azimuth).add(target);
    controls.update();
    requestDraw();
  };

  let frame = 0; // drawn on demand; while the view turns by itself, at every frame
  const draw = () => {
    frame = 0;
    if (controls.autoRotate) {
      controls.update();
      requestDraw();
    }
    renderer.render(scene, camera);
  };
  const requestDraw = () => { if (frame !== -1) frame ||= requestAnimationFrame(draw); };
  const highlight = (name) => {
    for (const [key, p] of parts) p.m.color.copy(key === name ? accent : concrete);
    requestDraw();
  };
  const spinButton = box.querySelector('[data-tool="spin"]');
  const spin = (on) => {
    controls.autoRotate = on;
    spinButton.setAttribute("aria-pressed", String(on));
    requestDraw();
  };
  spin(!reducedMotion());
  controls.addEventListener("start", () => spin(false)); // the user turns it: the view stops turning by itself
  controls.addEventListener("change", () => {
    azimuth = controls.getAzimuthalAngle();
    polar = controls.getPolarAngle();
    requestDraw();
  });

  const ray = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let down = null;
  renderer.domElement.addEventListener("pointerdown", (event) => { down = [event.clientX, event.clientY]; });
  renderer.domElement.addEventListener("pointerup", (event) => {
    if (!down || Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 4) return; // a drag turns the view
    pointer.set((event.offsetX / stage.clientWidth) * 2 - 1, 1 - (event.offsetY / stage.clientHeight) * 2);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects([...parts.values()].map((p) => p.object), true)[0]?.object;
    if (hit?.userData.element) onSelect?.(hit.userData.element);
  });

  const tools = {
    left: () => { azimuth -= STEP; spin(false); },
    right: () => { azimuth += STEP; spin(false); },
    home: () => { ({ azimuth, polar } = HOME); },
  };
  box.querySelector(".stage-tools").onclick = (event) => {
    const tool = event.target.closest("[data-tool]")?.dataset.tool;
    if (tool === "spin") spin(!controls.autoRotate);
    else if (tool) {
      tools[tool]();
      place();
    }
  };
  stage.onkeydown = (event) => {
    const key = { ArrowLeft: "left", ArrowRight: "right" }[event.key];
    if (event.target !== stage || !key) return;
    event.preventDefault();
    tools[key]();
    place();
  };
  const resize = new ResizeObserver(() => {
    const { clientWidth: w, clientHeight: h } = stage;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    place();
  });
  resize.observe(stage);

  return { highlight, stop: () => {
    cancelAnimationFrame(frame);
    frame = -1; // no further draw request
    resize.disconnect();
    controls.dispose();
    scene.traverse((o) => {
      o.geometry?.dispose();
      o.material?.dispose();
    });
    renderer.dispose();
    renderer.forceContextLoss();
  } };
}
