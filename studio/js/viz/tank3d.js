// 3D view of a tank scene built by the engine (m12_reservoir/scene, reservoir plan R4-R5). 1 unit = 1 m. The scene
// axes are x along the tank, y across, z up; Three's are (x, z, -y). Drawing only: every size and position comes from
// the scene JSON, nothing is computed here. Layers can be hidden, a section plane cuts the model, a click on a part
// calls onSelect(part), and the tracks (calculated values over time, e.g. the 24 h water level) are played with
// their source written beside the slider. Flat colours on purpose: no realistic rendering before the numbers are
// checked.
// Phase 6 (every reservoir type): shapes tube, beam, dome, hoops, verticals and mesh; numbered callouts and
// dimension lines drawn as HTML labels over the canvas (layers « Étiquettes » and « Cotes »); an exploded view
// (parts move apart along z, in proportion to their height); a blueprint grid (option `blueprint`); the
// cartouche of the project (option `cartouche`, list of [label, value]); `select(partId)` from outside.

import { html } from "../format.js";
import { loadThree } from "../libs.js";

const FOV = 32;
const STEP = Math.PI / 12;
const MAX_PIXEL_RATIO = 2;
const COLORS = {
  concrete: [0xd9d6cf, 1], roof: [0xbdb8ae, 0.35], water: [0x3d8fd6, 0.45], water_dark: [0x2a5f8f, 0.7],
  steel: [0xb03a2e, 1], steel_light: [0x8a9199, 1], pipe: [0x4a6f8a, 1], valve: [0xc0392b, 1],
  fitting: [0xe67e22, 1], chamber: [0xe8dcc2, 0.55], ground: [0x8d6e4a, 1], backfill: [0x8d6e4a, 0.22], gravel: [0xa89f91, 0.8], lean: [0xb5b1a8, 1],
};
const BLUEPRINT = { background: 0x0f2d4a, grid: 0x5d8bb5, grid2: 0x274d72, ground: [0x8d6e4a, 0.35] };
const SEGMENTS = 48;
const FRAME_MS = 900; // one hour of a track per 0.9 s when playing

const v3 = (THREE, [x, y, z]) => new THREE.Vector3(x, z, -y);

/**
 * Draw `scene` in `box`. `T` = texts (ui_fr.yaml cuve3d). Returns {stop()}.
 */
export function mountTank(box, scene, T, { onSelect, blueprint = false, cartouche = null, hiddenParts = [] } = {}) {
  const groups = [...new Set(scene.parts.map((p) => p.group))];
  if (scene.dims?.length) groups.push("dims");
  if (scene.callouts?.length) groups.push("labels");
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
        <option value="${k}" ${k === "none" ? html`selected` : ""}>${v}</option>`)}</select></label>
      <input type="range" data-cut min="0" max="1000" value="500" aria-label="${T.section}">
      ${T.explode ? html`<label>${T.explode} <input type="range" data-explode min="0" max="100" value="0"></label>` : ""}
      ${track ? html`<div class="tank-track">
        <button type="button" data-play aria-pressed="false" data-play-text="${T.play}" data-pause-text="${T.pause}">${T.play}</button>
        <label>${T.time} <input type="range" data-hour min="0" max="${track.t_h.length - 1}" value="0"></label>
        <output data-hour-out></output>
        <p class="hint" data-track-source>${T.source.replace("{source}", track.source)}</p></div>` : ""}
    </div>`;
  let view = null;
  let gone = false;
  let pending = null;
  const hiddenIds = new Set(hiddenParts); // parts hidden by the user (whole model shown by default)
  loadThree().then((lib) => {
    if (gone) return;
    view = build(lib, box, scene, track, onSelect, { blueprint, cartouche, hiddenIds });
    if (pending) view.select(pending);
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
    select(id) {
      if (view) view.select(id);
      else pending = id;
    },
    /** Show or hide parts by id (true = shown); the layers still apply on top. */
    setShown(ids, shown) {
      for (const id of ids) {
        if (shown) hiddenIds.delete(id);
        else hiddenIds.add(id);
      }
      view?.refresh();
    },
    /** Show only these parts. */
    isolate(ids) {
      const keep = new Set(ids);
      hiddenIds.clear();
      for (const p of scene.parts) if (!keep.has(p.id)) hiddenIds.add(p.id);
      view?.refresh();
    },
    showAll() {
      hiddenIds.clear();
      view?.refresh();
    },
    hidden: () => [...hiddenIds],
  };
}

/** Points of the line parts (same rules as scene3d/gltf.py part_lines), in scene axes. */
function lineSegments(part) {
  const out = [];
  const add = (a, b) => out.push(a, b);
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const len = (a) => Math.hypot(a[0], a[1], a[2]);
  const basis = (axis) => {
    const L = len(axis) || 1;
    const u = axis.map((c) => c / L);
    const ref = Math.abs(u[2]) < 0.99 ? [0, 0, 1] : [1, 0, 0];
    const a = [u[1] * ref[2] - u[2] * ref[1], u[2] * ref[0] - u[0] * ref[2], u[0] * ref[1] - u[1] * ref[0]];
    const la = len(a);
    const an = a.map((c) => c / la);
    const b = [u[1] * an[2] - u[2] * an[1], u[2] * an[0] - u[0] * an[2], u[0] * an[1] - u[1] * an[0]];
    return { u, a: an, b };
  };
  const at = (o, a, b, ka, kb, u = [0, 0, 0], ku = 0) => [0, 1, 2].map((i) => o[i] + ka * a[i] + kb * b[i] + ku * u[i]);
  if (part.shape === "bars") {
    const width = len(part.across);
    const n = Math.floor(width / part.spacing + 1e-9) + 1;
    for (let i = 0; i < n; i += 1) {
      const k = Math.min(i * part.spacing, width) / width;
      const s = part.origin.map((c, j) => c + k * part.across[j]);
      add(s, s.map((c, j) => c + part.along[j]));
    }
  } else if (part.shape === "hoops" || part.shape === "verticals") {
    const axis = sub(part.end, part.start);
    const L = len(axis);
    const { u, a, b } = basis(axis);
    if (part.shape === "hoops") {
      const k = Math.floor(L / part.spacing + 1e-9) + 1;
      for (let i = 0; i < k; i += 1) {
        const c = at(part.start, a, b, 0, 0, u, Math.min(i * part.spacing, L));
        for (let j = 0; j < SEGMENTS; j += 1) {
          const t0 = (2 * Math.PI * j) / SEGMENTS;
          const t1 = (2 * Math.PI * (j + 1)) / SEGMENTS;
          add(at(c, a, b, part.radius * Math.cos(t0), part.radius * Math.sin(t0)), at(c, a, b, part.radius * Math.cos(t1), part.radius * Math.sin(t1)));
        }
      }
    } else {
      const m = Math.max(Math.floor((2 * Math.PI * part.radius) / part.spacing), 3);
      for (let i = 0; i < m; i += 1) {
        const t = (2 * Math.PI * i) / m;
        const s = at(part.start, a, b, part.radius * Math.cos(t), part.radius * Math.sin(t));
        add(s, at(s, a, b, 0, 0, u, L));
      }
    }
  } else if (part.shape === "mesh") {
    const [x0, y0, z] = part.start;
    const r = part.radius;
    const k = Math.floor(r / part.spacing);
    for (let i = -k; i <= k; i += 1) {
      const off = i * part.spacing;
      const half = Math.sqrt(Math.max(r * r - off * off, 0));
      add([x0 + off, y0 - half, z], [x0 + off, y0 + half, z]);
      add([x0 - half, y0 + off, z], [x0 + half, y0 + off, z]);
    }
  } else if (part.shape === "polyline") {
    for (let i = 0; i + 1 < part.points.length; i += 1) add(part.points[i], part.points[i + 1]);
  }
  return out;
}

/** Axis-aligned extent of a part in scene axes (as scene3d/geometry.py), for the exploded view and labels. */
function centreZ(part) {
  if (part.shape === "box") return part.min[2] + part.size[2] / 2;
  if (part.start && part.end) return (part.start[2] + part.end[2]) / 2;
  if (part.start) return part.start[2];
  if (part.origin) return part.origin[2] + (part.along[2] + part.across[2]) / 2;
  if (part.points) return part.points.reduce((s, p) => s + p[2], 0) / part.points.length;
  return 0;
}

function build({ THREE, OrbitControls }, box, scene, track, onSelect, { blueprint, cartouche, hiddenIds }) {
  const stage = box.querySelector(".stage");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.localClippingEnabled = true;
  stage.replaceChildren(renderer.domElement);
  renderer.setPixelRatio(Math.min(devicePixelRatio, MAX_PIXEL_RATIO));
  const overlay = document.createElement("div");
  overlay.className = "stage-labels tank-labels";
  stage.append(overlay);
  const world = new THREE.Scene();
  if (blueprint) {
    world.background = new THREE.Color(BLUEPRINT.background);
    stage.classList.add("blueprint");
  }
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
    } else if (part.shape === "tube") {
      const a = v3(THREE, part.start);
      const b = v3(THREE, part.end);
      const length = a.distanceTo(b);
      const ri = part.inner_radius ?? 0;
      const profile = [[ri, 0], [part.radius, 0], [part.radius, length], [ri, length], [ri, 0]].map(([x, y]) => new THREE.Vector2(x, y));
      const geometry = new THREE.LatheGeometry(profile, SEGMENTS);
      object = new THREE.Mesh(geometry, material(part.material));
      object.position.copy(a);
      object.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
    } else if (part.shape === "beam") {
      const a = v3(THREE, part.start);
      const b = v3(THREE, part.end);
      const u = b.clone().sub(a);
      const length = u.length();
      u.normalize();
      const up = Math.abs(u.y) < 0.99 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
      const w = new THREE.Vector3().crossVectors(u, up).normalize();
      const h = new THREE.Vector3().crossVectors(w, u).normalize();
      object = new THREE.Mesh(new THREE.BoxGeometry(length, part.height, part.width), material(part.material));
      object.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(u, h, w));
      object.position.copy(a.clone().add(b).multiplyScalar(0.5));
    } else if (part.shape === "dome") {
      const R = part.radius;
      const f = part.height;
      const tMax = Math.acos(Math.max(-1, Math.min(1, (R - f) / R)));
      object = new THREE.Mesh(new THREE.SphereGeometry(R, SEGMENTS, 12, 0, 2 * Math.PI, 0, tMax), material(part.material));
      const [x, y, z] = part.start;
      object.position.copy(v3(THREE, [x, y, z + f - R]));
    } else if (["bars", "hoops", "verticals", "mesh", "polyline"].includes(part.shape)) {
      const points = lineSegments(part).map((p) => v3(THREE, p));
      object = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(points), material(part.material, true));
    }
    if (!object) continue;
    object.userData.part = part;
    object.userData.base = object.position.clone();
    world.add(object);
    objects.push({ part, object });
    pickable.push(object);
  }

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(centre);
  controls.enableDamping = true;
  const home = () => {
    const k = blueprint ? [1.25, 0.45, 1.55] : [1.1, 0.8, 1.3];
    camera.position.copy(centre.clone().add(new THREE.Vector3(span * k[0], span * k[1], span * k[2])));
    controls.update();
  };
  home();

  if (blueprint) {
    const size = Math.ceil(span * 2.5);
    const grid = new THREE.GridHelper(size, size, BLUEPRINT.grid, BLUEPRINT.grid2);
    grid.position.set(centre.x, lo[2] - 0.01, centre.z);
    world.add(grid);
  }

  // dimension lines and callouts: lines in the scene, texts as HTML labels over the canvas --------
  const labels = []; // {el, at (Vector3 in scene axes), group, part}
  const dimMaterial = new THREE.LineBasicMaterial({ color: blueprint ? 0xe8f1fb : 0x1d3b5c });
  for (const d of scene.dims ?? []) {
    const a = v3(THREE, d.a);
    const b = v3(THREE, d.b);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), dimMaterial);
    line.userData.dim = true;
    world.add(line);
    const el = document.createElement("span");
    el.className = "tank-dim";
    el.textContent = d.text;
    overlay.append(el);
    labels.push({ el, at: a.clone().add(b).multiplyScalar(0.5), group: "dims", object: line });
  }
  for (const c of scene.callouts ?? []) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "tank-callout";
    el.dataset.part = c.part;
    el.innerHTML = html`<b>${c.n}</b><span>${c.title}</span>`;
    el.title = c.lines.join("\n");
    overlay.append(el);
    const owner = objects.find((o) => o.part.id === c.part);
    labels.push({ el, at: v3(THREE, c.at), group: "labels", owner });
  }
  overlay.addEventListener("click", (event) => {
    const id = event.target.closest(".tank-callout")?.dataset.part;
    if (id) selectPart(id);
  });
  if (cartouche?.length) {
    const el = document.createElement("table");
    el.className = "tank-cartouche";
    el.innerHTML = html`<tbody>${cartouche.map(([k, v]) => html`<tr><th>${k}</th><td>${v}</td></tr>`)}
      <tr><td colspan="2" class="tank-proto">${scene.prototype}</td></tr></tbody>`;
    overlay.append(el);
  }
  const projected = new THREE.Vector3();
  const placeLabels = () => {
    const { clientWidth: w, clientHeight: h } = stage;
    for (const l of labels) {
      const shown = (l.group === "dims" ? hidden.dims !== true : hidden.labels !== true) && (l.owner ? l.owner.object.visible : true);
      const off = l.owner ? l.owner.object.position.clone().sub(l.owner.object.userData.base) : null;
      projected.copy(l.at);
      if (off) projected.add(off);
      projected.project(camera);
      const behind = projected.z > 1;
      l.el.hidden = !shown || behind;
      if (l.object) l.object.visible = shown;
      l.el.style.transform = `translate(${((projected.x + 1) / 2) * w}px, ${((1 - projected.y) / 2) * h}px)`;
    }
  };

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

  const hidden = {};
  const refresh = () => {
    for (const { part, object } of objects) object.visible = !hidden[part.group] && !hiddenIds.has(part.id);
    if (selected && !selected.visible) choose(null);
  };
  tools.addEventListener("change", (event) => {
    const g = event.target.dataset?.group;
    if (!g) return;
    hidden[g] = !event.target.checked;
    refresh();
  });
  const explode = tools.querySelector("[data-explode]");
  const midZ = (lo[2] + hi[2]) / 2;
  explode?.addEventListener("input", () => {
    const k = Number(explode.value) / 100;
    for (const { part, object } of objects) {
      object.position.copy(object.userData.base);
      object.position.y += k * (centreZ(part) - midZ) * 0.8;
    }
    if (selected) highlight.setFromObject(selected);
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
    choose(hit?.object ?? null);
  });
  function choose(object) {
    selected = object;
    highlight.visible = Boolean(selected);
    if (selected) highlight.setFromObject(selected);
    onSelect?.(selected?.userData.part ?? null);
  }
  function selectPart(id) {
    choose(objects.find((o) => o.part.id === id)?.object ?? null);
  }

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

  refresh(); // parts hidden by the user earlier
  let frame = 0;
  const loop = () => {
    controls.update();
    renderer.render(world, camera);
    placeLabels();
    frame = requestAnimationFrame(loop);
  };
  loop();
  return {
    select: selectPart,
    refresh,
    stop() {
      cancelAnimationFrame(frame);
      if (playing) clearInterval(playing);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
    },
  };
}
