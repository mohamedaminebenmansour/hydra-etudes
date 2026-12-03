// Shaft under one load combination: deformed shape (PyNite) and N, V, M along the height (statics).
// Both drawings have the same vertical scale. Displacements are drawn "amplifié ×N".

import { html, number } from "../format.js";
import { comboName, idOf, value } from "../views/parts.js";
import { figure } from "./diagrams.js";
import { between, tween } from "./player.js";
import { toScale, towerShapes } from "./section.js";

const HEIGHT = 540;
const CURVE = 6; // points drawn between two sections
const FOOT = 96; // half width of the drawing at the ground
const TICK = 26; // smallest distance between two heights

const frame = (d, cx) => {
  const height = d.z_top_m + d.raft_depth_m;
  // a raft wider than half the height is cut at the edges: the shaft must stay readable
  const s = Math.min(440 / height, 400 / (d.z_floor_m + d.raft_depth_m), (2 * FOOT - 8) / Math.max(Math.min(d.raft_d_m, height / 2), d.D_ext_m));
  return toScale(s, cx, Math.max(24 + d.z_top_m * s, 66 + d.z_floor_m * s)); // room for the titles of N, V, M
};

const millimetres = (x) => `${number(x * 1e3, 2)} mm`;

/** Deflection and slope between the sections: cubic through both values of the two ends. */
function curve(z, u, slope) {
  const out = [];
  for (let i = 0; i < z.length - 1; i += 1) {
    const h = z[i + 1] - z[i];
    for (let k = 0; k < CURVE; k += 1) {
      const t = k / CURVE;
      const w = [1 - 3 * t ** 2 + 2 * t ** 3, t - 2 * t ** 2 + t ** 3, 3 * t ** 2 - 2 * t ** 3, t ** 3 - t ** 2];
      const v = [(6 * t ** 2 - 6 * t) / h, 1 - 4 * t + 3 * t ** 2, (6 * t - 6 * t ** 2) / h, 3 * t ** 2 - 2 * t];
      const ends = [u[i], h * slope[i], u[i + 1], h * slope[i + 1]];
      const sum = (c, e) => c.reduce((total, x, n) => total + x * e[n], 0);
      out.push([z[i] + t * h, sum(w, ends), v[0] * u[i] + v[1] * slope[i] + v[2] * u[i + 1] + v[3] * slope[i + 1]]);
    }
  }
  return [...out, [z.at(-1), u.at(-1), slope.at(-1)]];
}

/** Deformed shape. Returns {show(combo), load(0..1), amplify(N), stop()}. */
export function mountDeformed(box, geometry, deformed) {
  const d = geometry.dimensions;
  const [w, cx] = [400, 104];
  const scale = frame(d, cx);
  const { s, x, y } = scale;
  const container = geometry.elements.filter((e) => e.type === "container").map((e) => e.name);
  const z = Object.values(deformed)[0].map((p) => p.z);
  const top = y(z.at(-1));
  box.innerHTML = figure(w, HEIGHT, "deformed", "Déformée du fût sous la combinaison choisie", html`
    <clipPath id="foot"><rect x="${cx - FOOT - 6}" width="${2 * FOOT + 12}" height="${HEIGHT}"/></clipPath>
    <g clip-path="url(#foot)">
      <rect class="soil" x="${x(-d.raft_d_m / 2) - 10}" width="${d.raft_d_m * s + 20}" y="${y(0)}" height="${d.raft_depth_m * s + 6}"/>
      ${towerShapes(geometry, scale, ["raft"])}</g>
    <g class="ghost">${towerShapes(geometry, scale, [...container, "shaft"])}</g>
    <path class="concrete moving-shaft"/>
    <g class="moving-tank"><g class="case-water">${towerShapes(geometry, scale, ["water"])}</g>
      ${towerShapes(geometry, scale, container)}</g>
    <path class="axis-line"/><path class="move"/>`, [
    { x: 262, y: top + 100, body: html`Déplacement<br>en tête du fût<br><strong class="top-move"></strong>` },
    { x: 262, y: top + 168, body: html`<span class="hint">Dessin amplifié ×<span class="factor"></span></span>` },
  ]);
  const q = (selector) => box.querySelector(selector);
  const [shaft, tank, axis, move] = [".moving-shaft", ".moving-tank", ".axis-line", ".move"].map(q);
  const { shaft_d_ext_m: ext, shaft_d_int_m: int } = d;
  let shown = null;
  let load = 1;
  let factor = 1;
  let stop = () => {};

  const draw = () => {
    const a = factor * load;
    const points = curve(z, shown.u, shown.slope);
    // plane sections: a point at `r` from the axis also goes down by slope × r
    const at = ([level, u, slope], r) => `${x(r + a * u)} ${y(level) + a * slope * r * s}`;
    const line = (r) => points.map((p) => at(p, r));
    const wall = (r0, r1) => `M${[...line(r0), ...line(r1).reverse()].join("L")}z`;
    shaft.setAttribute("d", wall(-ext / 2, -int / 2) + wall(int / 2, ext / 2));
    axis.setAttribute("d", `M${line(0).join("L")}`);
    const [u, turn] = [a * shown.u.at(-1), a * shown.slope.at(-1)];
    tank.setAttribute("transform", `matrix(1 ${turn} ${-turn} 1 ${u * s + turn * top} ${-turn * cx})`);
    const end = x(u);
    move.setAttribute("d", end - cx < 8 ? "" : `M${cx} ${top}H${end}m-7 -4l7 4l-7 4`);
  };
  return {
    show(combo) {
      stop();
      const rows = deformed[combo];
      const target = { u: rows.map((p) => p.u), slope: rows.map((p) => p.slope) };
      const end = target.u.at(-1);
      box.classList.toggle("is-empty", combo.endsWith("EMPTY"));
      q(".top-move").innerHTML = value(millimetres(end), `M4.DEF.${idOf(combo)}`, "Déplacement en tête du fût");
      q("svg").setAttribute("aria-label", `Déformée du fût, ${comboName(combo)} : ${millimetres(end)} en tête`);
      const mix = shown && between(shown, target);
      const paint = (k) => {
        shown = mix ? mix(k) : target;
        draw();
      };
      if (mix) stop = tween(paint);
      else paint(1);
    },
    load(share) {
      load = share;
      if (shown) draw();
    },
    amplify(n) {
      factor = n;
      q(".factor").textContent = number(n);
      if (shown) draw();
    },
    stop: () => stop(),
  };
}

const FORCES = [["N", "Effort normal N", "kN"], ["V", "Effort tranchant V", "kN"], ["M", "Moment M", "kN·m"]];

/** N, V, M along the shaft. `onSection(index or null)` follows the mouse. Returns {show(combo), envelope(on), stop()}. */
export function mountForces(box, geometry, sections, steps, onSection) {
  const [w, left, width, gap] = [660, 52, 176, 24];
  const { s, y } = frame(geometry.dimensions, 0);
  const z = sections.map((p) => p.z);
  const [low, high] = [y(z[0]), y(z.at(-1))];
  const combos = Object.keys(sections[0].N);
  const panels = FORCES.map(([key, title, unit], i) => {
    const all = sections.map((p) => Object.values(p[key]));
    const [max, min] = [all.map((v) => Math.max(...v)), all.map((v) => Math.min(...v))];
    const x0 = left + i * (width + gap);
    const largest = steps.get(`M4.STAT.${key}_max`);
    return { key, title, unit, max, min, x0, largest, x: (v) => x0 + ((width - 12) * v) / Math.max(...max, 1e-9) };
  });
  const outline = (p, values) => values.map((v, k) => `${p.x(v)} ${y(z[k])}`);
  const every = [5, 10, 20].find((m) => m * s >= TICK) ?? 50;
  const levels = Array.from({ length: Math.ceil(z.at(-1) / every) + 1 }, (_, i) => every * i).filter((level) => level <= z.at(-1));
  box.innerHTML = figure(w, HEIGHT, "forces", "Efforts N, V et M le long du fût", html`
    ${levels.map((level) => html`<path class="grid" d="M${left} ${y(level)}H${w - 8}"/>`)}
    ${panels.map((p) => html`
      <path class="envelope" d="M${[...outline(p, p.max), ...outline(p, p.min).reverse()].join("L")}z"/>
      <path class="force-area" data-force="${p.key}"/><path class="force-lines" data-force="${p.key}"/>
      <path class="force-axis" d="M${p.x0} ${low}V${high}"/>`)}
    <path class="section-cursor" visibility="hidden"/>`, [
    ...levels.map((level) => ({ x: left - 8, y: y(level), side: "left", body: level ? `${number(level)} m` : "Sol" })),
    ...panels.flatMap((p) => [
      { x: p.x0, y: high - 52, body: html`<strong>${p.title}</strong>` },
      { x: p.x0, y: high - 34, body: html`<span class="hint">au plus ${number(Math.max(...p.max), 0)} ${p.unit}</span>` },
      { x: p.x0, y: low + 18, body: html`Au pied <strong data-base="${p.key}"></strong>` },
      { x: p.x0, y: low + 46, body: html`<span class="of-envelope">Maximum ${value(`${number(p.largest.value, 0)} ${p.unit}`, p.largest.id, `Maximum, ${p.title}`)}
        <br>${comboName(p.largest.note)}</span>` },
    ]),
  ]);
  const svg = box.querySelector("svg");
  const cursor = box.querySelector(".section-cursor");
  const part = (name, key) => box.querySelector(`.${name}[data-force="${key}"]`);
  let shown = null;
  let stop = () => {};
  const draw = () => panels.forEach((p) => {
    const line = outline(p, shown[p.key]);
    part("force-area", p.key).setAttribute("d", `M${p.x0} ${low}L${line.join("L")}L${p.x0} ${high}z`);
    part("force-lines", p.key).setAttribute("d", line.map((to, k) => `M${p.x0} ${y(z[k])}L${to}`).join(""));
  });
  const follow = (event) => {
    const r = svg.getBoundingClientRect();
    const at = ((event.clientY - r.top) * HEIGHT) / r.height;
    const inside = event.type !== "pointerleave" && at > high - 12 && at < low + 12;
    const nearest = inside ? z.reduce((best, level, k) => (Math.abs(y(level) - at) < Math.abs(y(z[best]) - at) ? k : best), 0) : null;
    cursor.setAttribute("visibility", inside ? "visible" : "hidden");
    if (inside) cursor.setAttribute("d", `M${left} ${y(z[nearest])}H${w - 8}`);
    onSection(nearest);
  };
  svg.addEventListener("pointermove", follow);
  svg.addEventListener("pointerleave", follow);
  return {
    count: combos.length,
    show(combo) {
      stop();
      const target = Object.fromEntries(FORCES.map(([key]) => [key, sections.map((p) => p[key][combo])]));
      panels.forEach((p) => {
        box.querySelector(`[data-base="${p.key}"]`).innerHTML = value(`${number(target[p.key][0], 0)} ${p.unit}`,
          `M4.STAT.${idOf(combo)}.S00.${p.key}`, `${p.title} au pied du fût`);
      });
      const mix = shown && between(shown, target);
      const paint = (k) => {
        shown = mix ? mix(k) : target;
        draw();
      };
      if (mix) stop = tween(paint);
      else paint(1);
    },
    envelope(on) {
      box.classList.toggle("no-envelope", !on);
    },
    stop: () => stop(),
  };
}
