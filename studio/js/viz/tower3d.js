// 3D tower (Three.js) built from the geometry elements of the study, 1 unit = 1 m.
// A quarter is cut away to show the inside; the water rises to its full level.

import { html, number, reducedMotion } from "../format.js";
import { loadThree } from "../libs.js";
import { radii } from "./section.js";

const FILL_MS = 2500;
const CUT = Math.PI / 2; // angle of the part cut away
const HOME = { azimuth: Math.PI / 4 + 0.35, polar: 1.36 };
const FOV = 26;
const STEP = Math.PI / 12; // one press on a rotation key or button
const MAX_PIXEL_RATIO = 2;
const LABEL_PX = 100; // width kept for the labels on the right

const color = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/**
 * Draw the tower in `box`, with or without its dimension lines. `onHover(name)` gets the element under
 * the mouse (null = none).
 * Returns {highlight(name), stop()}.
 */
export function mountTower(box, geometry, { onHover, dimensions = true } = {}) {
  const d = geometry.dimensions;
  box.innerHTML = html`
    <div class="stage" tabindex="0" role="img" aria-label="Château d'eau : hauteur sous cuve ${number(d.tower_height_m, 2)} m,
      cuve de ${number(d.D_m, 2)} m de diamètre intérieur, hauteur d'eau ${number(d.Hw_m, 2)} m,
      radier de ${number(d.raft_d_m, 2)} m de diamètre. Flèches du clavier pour tourner.">
      <p class="hint stage-message">Chargement de la vue 3D…</p></div>
    <div class="stage-tools">
      <button type="button" data-tool="left" aria-label="Tourner à gauche">◀</button>
      <button type="button" data-tool="right" aria-label="Tourner à droite">▶</button>
      <button type="button" data-tool="in" aria-label="Agrandir">+</button>
      <button type="button" data-tool="out" aria-label="Réduire">−</button>
      <button type="button" data-tool="home">Vue initiale</button>
      <button type="button" data-tool="fill">Remplir la cuve</button>
    </div>`;
  let scene = null;
  let highlighted = null;
  let gone = false;
  loadThree().then((lib) => {
    if (gone) return;
    scene = build(lib, box, geometry, onHover, dimensions);
    scene.highlight(highlighted);
  }).catch((error) => { // no network or no WebGL: the numbers stay readable
    console.warn(error);
    const message = box.querySelector(".stage-message");
    if (message) message.textContent = "La vue 3D ne peut pas s'afficher (connexion internet ou carte graphique). Les résultats restent disponibles.";
    box.querySelector(".stage-tools").hidden = true;
  });
  return {
    highlight(name) {
      highlighted = name;
      scene?.highlight(name);
    },
    stop() {
      gone = true;
      scene?.stop();
    },
  };
}

function build({ THREE, OrbitControls, CSS2DRenderer, CSS2DObject }, box, geometry, onHover, dimensions) {
  const stage = box.querySelector(".stage");
  const d = geometry.dimensions;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); // throws without WebGL
  const labels = new CSS2DRenderer();
  labels.domElement.className = "stage-labels";
  stage.replaceChildren(renderer.domElement, labels.domElement);
  renderer.setPixelRatio(Math.min(devicePixelRatio, MAX_PIXEL_RATIO));

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(FOV, 1, 1, 500);
  scene.add(new THREE.HemisphereLight(0xffffff, 0xa9a59c, 2.1));
  const sun = new THREE.DirectionalLight(0xffffff, 2);
  sun.position.set(14, 40, 26);
  scene.add(sun);

  // Solid of revolution with a rectangular section, without the cut quarter, closed on both sides
  const sector = (r0, r1, z0, z1, material, cutMaterial = material) => {
    const group = new THREE.Group();
    const section = [[r0, z0], [r1, z0], [r1, z1], [r0, z1], [r0, z0]].map(([r, z]) => new THREE.Vector2(r, z));
    // flat shading of the four faces: each one is its own surface
    for (let i = 0; i < 4; i += 1) {
      if (section[i].x === 0 && section[i + 1].x === 0) continue;
      group.add(new THREE.Mesh(
        new THREE.LatheGeometry([section[i], section[i + 1]], 72, CUT, 2 * Math.PI - CUT), material));
    }
    for (const angle of [0, CUT]) {
      const face = new THREE.Mesh(new THREE.PlaneGeometry(r1 - r0, z1 - z0), cutMaterial);
      face.position.set((r0 + r1) / 2, (z0 + z1) / 2, 0);
      const side = new THREE.Group();
      side.rotation.y = angle - Math.PI / 2; // lathe angles start on the z axis
      side.add(face);
      group.add(side);
    }
    return group;
  };

  const { DoubleSide } = THREE;
  const concrete = new THREE.MeshLambertMaterial({ color: color("--concrete"), side: DoubleSide });
  const cut = new THREE.MeshLambertMaterial({ color: color("--concrete-cut"), side: DoubleSide });
  const parts = new Map(); // element name -> {group, materials}
  const addPart = (name, group, ...materials) => {
    parts.set(name, { group, materials: materials.map((m) => ({ m, normal: m.color.clone() })) });
    group.userData.element = name;
    scene.add(group);
  };
  for (const element of geometry.elements) {
    const [r0, r1] = radii(element, d.R_int_m);
    const own = [concrete.clone(), cut.clone()]; // highlighted one element at a time
    addPart(element.name, sector(r0, r1, element.z0, element.z1, ...own), ...own);
  }
  const ground = new THREE.MeshLambertMaterial({ color: color("--soil"), side: DoubleSide, transparent: true, opacity: 0.55 });
  const groundRadius = d.raft_d_m * 0.85;
  scene.add(sector(d.shaft_d_ext_m / 2, groundRadius, -0.05, 0, ground));

  // water: unit height, scaled when it rises
  const blue = new THREE.MeshLambertMaterial({ color: color("--water"), side: DoubleSide, transparent: true, opacity: 0.6,
    depthWrite: false });
  const water = sector(0, d.R_int_m - 0.01, 0, 1, blue);
  water.position.y = d.z_floor_m;
  addPart("water", water, blue);

  // Dimension lines: they turn with the camera and stay in the plane of the screen
  const dims = new THREE.Group();
  const ink = new THREE.LineBasicMaterial({ color: color("--muted") });
  const line = (...points) => dims.add(new THREE.LineSegments(
    new THREE.BufferGeometry().setFromPoints(points.map(([x, y]) => new THREE.Vector3(x, y, 0))), ink));
  const label = (x, y, anchor, name, value, step) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "dimension";
    button.dataset.stepId = step;
    button.tabIndex = 0;
    button.textContent = `${name} ${number(value, 2)} m`;
    const object = new CSS2DObject(button);
    object.position.set(x, y, 0);
    object.center.set(...anchor);
    dims.add(object);
  };
  const tick = 0.25;
  const vertical = (x, from, y0, y1, ...text) => {
    line([x, y0], [x, y1], [from, y0], [x + tick, y0], [from, y1], [x + tick, y1]);
    label(x + 0.35, (y0 + y1) / 2, [0, 0.5], ...text);
  };
  const horizontal = (y, half, ...text) => {
    line([-half, y], [half, y], [-half, y - tick], [-half, y + tick], [half, y - tick], [half, y + tick]);
    label(0, y, [0.5, 0.5], ...text);
  };
  const right = d.D_ext_m / 2 + 1.6;
  vertical(right, d.shaft_d_ext_m / 2 + 0.3, 0, d.z_floor_m, "H", d.tower_height_m, "M2.GEO.H");
  vertical(right, d.D_ext_m / 2 + 0.4, d.z_floor_m, d.z_floor_m + d.Hw_m, "Eau", d.Hw_m, "M2.GEO.Hw");
  horizontal(d.z_top_m + 1.1, d.D_m / 2, "Ø int.", d.D_m, "M2.GEO.D");
  horizontal(d.tower_height_m * 0.4, d.shaft_d_ext_m / 2, "Ø fût", d.shaft_d_ext_m, "M2.GEO.shaft_D_ext");
  horizontal(-d.raft_depth_m - 2.4, d.raft_d_m / 2, "Ø radier", d.raft_d_m, "M2.GEO.raft_D");
  if (dimensions) scene.add(dims);

  // Camera
  const yMin = -d.raft_depth_m - (dimensions ? 3.2 : 1);
  const yMax = d.z_top_m + (dimensions ? 2 : 1);
  const labelRoom = dimensions ? LABEL_PX : 0;
  const target = new THREE.Vector3(0, (yMin + yMax) / 2, 0);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableZoom = false; // the wheel scrolls the page
  controls.enablePan = false;
  controls.minPolarAngle = 0.5;
  controls.maxPolarAngle = 1.62;
  controls.target.copy(target);
  let zoom = 1;
  let { azimuth, polar } = HOME;
  const place = () => {
    const tan = Math.tan((FOV * Math.PI) / 360);
    const width = stage.clientWidth;
    const free = Math.max(1 - labelRoom / width, 0.2); // part of the width left to the drawing
    const fit = Math.max((yMax - yMin) / 2 / tan, (right + 0.5) / (tan * camera.aspect * free));
    camera.position.setFromSphericalCoords((fit * 1.06) / zoom, polar, azimuth).add(target);
    controls.update();
    requestDraw();
  };

  let frame = 0;
  let filling = null; // start time of the animation
  const requestDraw = () => { frame ||= requestAnimationFrame(draw); };
  function draw(now) {
    frame = 0;
    if (filling !== null) {
      const t = Math.min(Math.max(now - filling, 0) / FILL_MS, 1);
      water.scale.y = d.Hw_m * Math.max(1 - (1 - t) ** 2, 0.001);
      if (t < 1) requestDraw();
      else filling = null;
    }
    dims.rotation.y = controls.getAzimuthalAngle();
    renderer.render(scene, camera);
    labels.render(scene, camera);
  }
  const fill = () => {
    if (reducedMotion()) water.scale.y = d.Hw_m;
    else filling = performance.now();
    requestDraw();
  };
  controls.addEventListener("change", () => {
    azimuth = controls.getAzimuthalAngle();
    polar = controls.getPolarAngle();
    requestDraw();
  });

  const accent = new THREE.Color(color("--accent"));
  const highlight = (name) => {
    for (const [key, part] of parts) {
      for (const { m, normal } of part.materials) m.color.copy(key === name ? accent : normal);
    }
    requestDraw();
  };
  if (onHover) {
    const ray = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const groups = [...parts.values()].map((p) => p.group);
    renderer.domElement.addEventListener("pointermove", (event) => {
      if (event.buttons) return; // the mouse turns the tower
      pointer.set((event.offsetX / stage.clientWidth) * 2 - 1, 1 - (event.offsetY / stage.clientHeight) * 2);
      ray.setFromCamera(pointer, camera);
      let hit = ray.intersectObjects(groups)[0]?.object ?? null;
      while (hit && !hit.userData.element) hit = hit.parent;
      onHover(hit?.userData.element ?? null);
    });
    renderer.domElement.addEventListener("pointerleave", () => onHover(null));
  }

  const tools = {
    left: () => { azimuth -= STEP; },
    right: () => { azimuth += STEP; },
    in: () => { zoom = Math.min(zoom * 1.25, 4); },
    out: () => { zoom = Math.max(zoom / 1.25, 0.6); },
    home: () => { ({ azimuth, polar } = HOME); zoom = 1; },
  };
  const use = (tool) => {
    if (tool === "fill") return fill();
    tools[tool]();
    return place();
  };
  box.querySelector(".stage-tools").onclick = (event) => {
    const tool = event.target.closest("[data-tool]")?.dataset.tool;
    if (tool) use(tool);
  };
  const keys = { ArrowLeft: "left", ArrowRight: "right", "+": "in", "-": "out" };
  stage.onkeydown = (event) => {
    if (event.target !== stage || !keys[event.key]) return;
    event.preventDefault();
    use(keys[event.key]);
  };

  const resize = new ResizeObserver(() => {
    const { clientWidth: w, clientHeight: h } = stage;
    if (!w || !h) return;
    renderer.setSize(w, h);
    labels.setSize(w, h);
    camera.aspect = w / h;
    camera.setViewOffset(w, h, labelRoom / 2, 0, w, h); // the tower leaves room on its right
    place();
  });
  resize.observe(stage);
  fill();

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
