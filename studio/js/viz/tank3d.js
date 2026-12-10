// 3D view of a tank scene built by the engine (m12_reservoir/scene, reservoir plan R4-R5). 1 unit = 1 m. The scene
// axes are x along the tank, y across, z up; Three's are (x, z, -y). Drawing only: every size and position comes from
// the scene JSON, nothing is computed here. Layers can be hidden, a section plane cuts the model, a click on a part
// calls onSelect(part), and the tracks (calculated values over time, e.g. the 24 h water level) are played with
// their source written beside the slider. Flat colours on purpose: no realistic rendering before the numbers are
// checked.

import { html } from "../format.js";
import { loadThree } from "../libs.js";

const FOV = 32;
const STEP = Math.PI / 12;
const MAX_PIXEL_RATIO = 2;
const COLORS = {
  concrete: [0xd9d6cf, 1], roof: [0xbdb8ae, 0.35], water: [0x3d8fd6, 0.45], water_dark: [0x2a5f8f, 0.7],
  steel: [0xb03a2e, 1], steel_light: [0x8a9199, 1], pipe: [0x4a6f8a, 1], valve: [0xc0392b, 1],
  fitting: [0xe67e22, 1], chamber: [0xe8dcc2, 0.55], ground: [0x8d6e4a, 1], gravel: [0xa89f91, 0.8], lean: [0xb5b1a8, 1],
};
const FRAME_MS = 900; // one hour of a track per 0.9 s when playing

const v3 = (THREE, [x, y, z]) => new THREE.Vector3(x, z, -y);

/**
 * Draw `scene` in `box`. `T` = texts (ui_fr.yaml cuve3d). Returns {stop()}.
 */
export function mountTank(box, scene, T, { onSelect } = {}) {
  const groups = [...new Set(scene.parts.map((p) => p.group))];
  const track = scene.tracks[0] ?? null;
  box.innerHTML = html`
    <div class="stage" tabindex="0" role="img" aria-label="${T.aria}"><p class="hint stage-message">${T.loading_3d}</p></div>
    <div class="stage-tools tank-tools">
      <button type="button" data-tool="left" aria-label="${T.tools.left}">◀</button>
      <button type="button" data-tool="right" aria-label="${T.tools.right}">▶</button>
      <button type="button" data-tool="home">${T.tools.home}</button>
      <fieldset class="tank-layers"><legend>${T.layers}</legend>${groups.map((g) => html`
        <label><input type="checkbox" data-group="${g}" checked> ${T.groups[g] ?? g}</label>`)}</fieldset>
      <label>${T.section} <select data-section>${Object.entries(T.section_axis).map(([k, v]) => html`
        <option value="${k}" ${k === "y" ? html`selected` : ""}>${v}</option>`)}</select></label>
      <input type="range" data-cut min="0" max="1000" value="500" aria-label="${T.section}">
      ${track ? html`<div class="tank-track">
        <button type="button" data-play aria-pressed="false" data-play-text="${T.play}" data-pause-text="${T.pause}">${T.play}</button>
        <label>${T.time} <input type="range" data-hour min="0" max="${track.t_h.length - 1}" value="0"></label>
        <output data-hour-out></output>
        <p class="hint" data-track-source>${T.source.replace("{source}", track.source)}</p></div>` : ""}
    </div>`;
  let view = null;
  let gone = false;
  loadThree().then((lib) => {
    if (gone) return;
    view = build(lib, box, scene, track, onSelect);
  }).catch((error) => {
    console.warn(error);
    const message = box.querySelector(".stage-message");
    if (message) message.textContent = T.no_3d;
  });
  return {
    stop() {
      gone = true;
      view?.stop();
    },
  };
}

function build({ THREE, OrbitControls }, box, scene, track, onSelect) {
  const stage = box.querySelector(".stage");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.localClippingEnabled = true;
  stage.replaceChildren(renderer.domElement);
  renderer.setPixelRatio(Math.min(devicePixelRatio, MAX_PIXEL_RATIO));
  const world = new THREE.Scene();
  world.add(new THREE.HemisphereLight(0xffffff, 0x9a958c, 2.2));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(30, 60, 40);
  world.add(sun);
  const camera = new THREE.PerspectiveCamera(FOV, 1, 0.1, 1000);
  const [lo, hi] = scene.bounds;
  const centre = v3(THREE, [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2]);
  const span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
  const plane = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);
  const planes = [plane];

  const materials = {};
  const material = (key, line = false) => {
    const id = `${key}${line ? ":line" : ""}`;
    if (!materials[id]) {
      const [color, opacity] = COLORS[key] ?? [0x999999, 1];
      const common = { color, transparent: opacity < 1, opacity, clippingPlanes: planes };
      materials[id] = line ? new THREE.LineBasicMaterial(common)
        : new THREE.MeshLambertMaterial({ ...common, side: THREE.DoubleSide, depthWrite: opacity === 1 });
    }
    return materials[id];
  };

  const objects = []; // {part, object}
  const pickable = [];
  const water = [];
  for (const part of scene.parts) {
    let object = null;
    if (part.shape === "box") {
      const [dx, dy, dz] = part.size;
      const geometry = new THREE.BoxGeometry(dx, dz, dy).translate(0, dz / 2, 0);
      object = new THREE.Mesh(geometry, material(part.material));
      const [x, y, z] = part.min;
      object.position.copy(v3(THREE, [x + dx / 2, y + dy / 2, z]));
      if (part.group === "water") water.push({ part, object });
    } else if (part.shape === "cylinder") {
      const a = v3(THREE, part.start);
      const b = v3(THREE, part.end);
      const length = a.distanceTo(b);
      const geometry = new THREE.CylinderGeometry(part.radius, part.radius, length, 16);
      object = new THREE.Mesh(geometry, material(part.material));
      object.position.copy(a.clone().add(b).multiplyScalar(0.5));
      object.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
    } else if (part.shape === "bars") {
      const o = v3(THREE, part.origin);
      const along = v3(THREE, part.along);
      const across = v3(THREE, part.across);
      const width = across.length();
      const unit = across.clone().normalize();
      const n = Math.floor(width / part.spacing + 1e-9) + 1;
      const points = [];
      for (let i = 0; i < n; i += 1) {
        const p = o.clone().addScaledVector(unit, Math.min(i * part.spacing, width));
        points.push(p, p.clone().add(along));
      }
      object = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(points), material(part.material, true));
    } else if (part.shape === "polyline") {
      const points = part.points.map((p) => v3(THREE, p));
      object = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), material(part.material, true));
    }
    if (!object) continue;
    object.userData.part = part;
    world.add(object);
    objects.push({ part, object });
    pickable.push(object);
  }

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(centre);
  controls.enableDamping = true;
  const home = () => {
    camera.position.copy(centre.clone().add(new THREE.Vector3(span * 1.1, span * 0.8, span * 1.3)));
    controls.update();
  };
  home();

  const resize = () => {
    const { clientWidth: w, clientHeight: h } = stage;
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(h, 1);
    camera.updateProjectionMatrix();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(stage);
  resize();

  // section plane --------------------------------------------------------------------------------
  const tools = box.querySelector(".stage-tools");
  const axis = tools.querySelector("[data-section]");
  const cut = tools.querySelector("[data-cut]");
  const setCut = () => {
    const t = Number(cut.value) / 1000;
    if (axis.value === "x") { // keep x <= c
      const c = lo[0] + t * (hi[0] - lo[0]);
      plane.normal.set(-1, 0, 0);
      plane.constant = c;
    } else if (axis.value === "y") { // keep scene y >= c (Three z <= -c)
      const c = lo[1] + t * (hi[1] - lo[1]);
      plane.normal.set(0, 0, -1);
      plane.constant = -c;
    } else {
      plane.normal.set(0, 0, -1);
      plane.constant = 1e6;
    }
    cut.disabled = axis.value === "none";
  };
  axis.addEventListener("change", setCut);
  cut.addEventListener("input", setCut);
  setCut();

  tools.addEventListener("change", (event) => {
    const g = event.target.dataset?.group;
    if (!g) return;
    for (const { part, object } of objects) if (part.group === g) object.visible = event.target.checked;
  });
  tools.addEventListener("click", (event) => {
    const tool = event.target.closest("[data-tool]")?.dataset.tool;
    if (tool === "home") home();
    if (tool === "left" || tool === "right") {
      const offset = camera.position.clone().sub(controls.target);
      offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), tool === "left" ? -STEP : STEP);
      camera.position.copy(controls.target.clone().add(offset));
    }
  });
  stage.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      tools.querySelector(`[data-tool="${event.key === "ArrowLeft" ? "left" : "right"}"]`).click();
    }
  });

  // picking ----------------------------------------------------------------------------------------
  const ray = new THREE.Raycaster();
  ray.params.Line.threshold = 0.05;
  let selected = null;
  const highlight = new THREE.BoxHelper(undefined, 0xffcc00);
  highlight.visible = false;
  world.add(highlight);
  renderer.domElement.addEventListener("click", (event) => {
    const r = renderer.domElement.getBoundingClientRect();
    const pointer = new THREE.Vector2(((event.clientX - r.left) / r.width) * 2 - 1, -((event.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects(pickable.filter((o) => o.visible), false)
      .find((h) => plane.distanceToPoint(h.point) >= 0);
    selected = hit?.object ?? null;
    highlight.visible = Boolean(selected);
    if (selected) highlight.setFromObject(selected);
    onSelect?.(selected?.userData.part ?? null);
  });

  // track (calculated level over 24 h) -------------------------------------------------------------
  let playing = null;
  if (track) {
    const hour = tools.querySelector("[data-hour]");
    const out = tools.querySelector("[data-hour-out]");
    const play = tools.querySelector("[data-play]");
    const show = () => {
      const i = Number(hour.value);
      const level = track.values[i];
      for (const { part, object } of water) {
        if (!part.id.startsWith(track.target)) continue;
        object.scale.y = Math.max(level / part.size[2], 1e-3);
      }
      out.textContent = `${track.t_h[i]} h : ${level.toFixed(2)} ${track.unit}`;
    };
    hour.addEventListener("input", show);
    play.addEventListener("click", () => {
      if (playing) {
        clearInterval(playing);
        playing = null;
      } else {
        playing = setInterval(() => {
          hour.value = String((Number(hour.value) + 1) % track.values.length);
          show();
        }, FRAME_MS);
      }
      play.setAttribute("aria-pressed", String(Boolean(playing)));
      play.textContent = playing ? play.dataset.pauseText : play.dataset.playText;
    });
    show();
  }

  let frame = 0;
  const loop = () => {
    controls.update();
    renderer.render(world, camera);
    frame = requestAnimationFrame(loop);
  };
  loop();
  return {
    stop() {
      cancelAnimationFrame(frame);
      if (playing) clearInterval(playing);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
    },
  };
}
