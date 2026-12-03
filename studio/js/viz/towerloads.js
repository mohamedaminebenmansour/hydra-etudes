// Drawings of the loads on the whole tower: centre of gravity and wind (NV65 profile of the study).

import { html, number } from "../format.js";
import { value } from "../views/parts.js";
import { figure, spread } from "./diagrams.js";
import { toScale, towerShapes, vertical } from "./section.js";

const ARROWS = 14;

const tower = (geometry, scale) => {
  const { raft_d_m: raft, raft_depth_m: depth } = geometry.dimensions;
  return html`
    <rect class="soil" x="${scale.x(-raft / 2) - 10}" width="${raft * scale.s + 20}" y="${scale.y(0)}" height="${depth * scale.s + 6}"/>
    <g class="case-water">${towerShapes(geometry, scale, ["water"])}</g>
    ${towerShapes(geometry, scale, geometry.elements.map((e) => e.name))}`;
};

/** Whole tower in a box of `height` x `width` units, its axis at `cx` and its top at `top`. */
function wholeTower(d, height, width, cx, top) {
  const s = Math.min(height / (d.z_top_m + d.raft_depth_m), width / Math.max(d.raft_d_m, d.D_ext_m));
  return toScale(s, cx, top + d.z_top_m * s);
}

/** Centre of gravity of the tower. Returns {show(full)}. */
export function mountGravity(box, geometry, takedown) {
  const d = geometry.dimensions;
  const [w, h] = [360, 440];
  const scale = wholeTower(d, 400, 190, 120, 18);
  const { x, y } = scale;
  const [empty, full] = [takedown.zg_empty_m, takedown.zg_full_m];
  const at = x(d.D_ext_m / 2) + 12;
  const tags = spread([
    { y: y(full), body: html`Cuve pleine<br>zG = ${value(`${number(full, 2)} m`, "M3.TD.zg_full", "Centre de gravité, cuve pleine")}` },
    { y: y(empty), body: html`Cuve vide<br>zG = ${value(`${number(empty, 2)} m`, "M3.TD.zg_empty", "Centre de gravité, cuve vide")}` },
  ], 42);
  box.innerHTML = figure(w, h, "gravity", `Centre de gravité à ${number(empty, 2)} m du sol cuve vide, ${number(full, 2)} m cuve pleine`, html`
    ${tower(geometry, scale)}
    ${tags.map((t) => html`<path class="thin" d="M${x(0) + 10} ${t.at}H${at}L${at + 14} ${t.y}"/>`)}
    ${[empty, full].map((z) => html`<circle class="place" cx="${x(0)}" cy="${y(z)}" r="10"/>`)}
    <g class="marker"><circle cx="${x(0)}" cy="0" r="10"/>
      <path d="M${x(0)} 0v-10a10 10 0 0 1 10 10zM${x(0)} 0v10a10 10 0 0 1 -10 -10z"/></g>`,
  tags.map((t) => ({ ...t, x: at + 18 })));
  const marker = box.querySelector(".marker");
  return {
    show(isFull) {
      box.classList.toggle("is-empty", !isFull);
      marker.style.transform = `translateY(${y(isFull ? full : empty)}px)`;
    },
  };
}

/** Slices of the profile shown as arrows and in the table. */
export function windSamples(profile) {
  const n = Math.min(ARROWS, profile.length);
  return Array.from({ length: n }, (_, i) => profile[Math.floor(((i + 0.5) * profile.length) / n)]);
}

/** Pressure arrows, resultant and force per metre. `onPoint(slice)` follows the mouse (null = outside). */
export function mountWind(box, geometry, loads, onPoint) {
  const d = geometry.dimensions;
  const { wind, wind_profile: profile } = loads;
  const [w, h] = [760, 440];
  const scale = wholeTower(d, 370, 180, 300, 48);
  const { x, y } = scale;
  const zr = wind.z_resultant_m;
  const tip = x(-Math.max(d.raft_d_m, d.D_ext_m) / 2) - 8; // all the arrows end here
  const pressure = (tip - 30) / wind.qH_top_kpa;
  const start = 580; // axis of the force per metre
  const largest = Math.max(...profile.map((p) => p.t));
  const force = 150 / largest;
  const dz = d.z_top_m / profile.length;
  const arrow = (from, to, at, head) => html`<path d="M${from} ${at}H${to - head}"/>
    <path class="head" d="M${to - head} ${at - head * 0.6}v${head * 1.2}L${to} ${at}z"/>`;
  const beside = y(zr) - 44 < y(d.z_floor_m) ? d.D_ext_m : d.shaft_d_ext_m; // the label must not cover the tank
  const from = x(beside / 2) + 8;
  const end = from + 110;
  box.innerHTML = figure(w, h, "wind-drawing", `Profil du vent : pression de ${number(wind.qH_top_kpa, 2)} kPa au sommet, résultante de
    ${number(wind.V_kn, 1)} kN à ${number(zr, 2)} m du sol`, html`
    ${tower(geometry, scale)}
    <path class="thin" d="M${profile.map((p) => `${tip - p.q * pressure} ${y(p.z)}`).join("L")}L${tip - wind.qH_top_kpa * pressure} ${y(d.z_top_m)}M${tip} ${y(0)}V${y(d.z_top_m)}"/>
    ${windSamples(profile).map((p, i) => html`<g class="wind-arrow" style="--order: ${i}">${arrow(tip - p.q * pressure, tip, y(p.z), 8)}</g>`)}
    <g class="resultant">${arrow(from, end, y(zr), 18)}</g>
    ${vertical(end + 26, end + 6, y(0), y(zr))}
    <path class="force" d="M${start} ${y(0)}${profile.map((p) => `H${start + p.t * force}V${y(p.z + dz / 2)}`).join("")}H${start}z"/>
    <path class="thin" d="M20 ${y(0)}H${w - 20}"/>
    <path class="wind-cursor" visibility="hidden"/>`, [
    { x: (tip + 30) / 2, y: 10, side: "middle", body: html`<strong>Pression q(z)</strong>` },
    { x: (tip + 30) / 2, y: 28, side: "middle", body: html`au sommet ${value(`${number(wind.qH_top_kpa, 3)} kPa`, "M3.WIND.qH", "Pression au sommet")}` },
    { x: start + 75, y: 10, side: "middle", body: html`<strong>Force par mètre t(z)</strong>` },
    { x: start + 75, y: 28, side: "middle", body: `au plus ${number(largest, 2)} kN/m` },
    { x: from + 6, y: y(zr) - 30, body: html`Résultante<br><strong>${value(`${number(wind.V_kn, 1)} kN`, "M3.WIND.V", "Résultante du vent")}</strong>` },
    { x: end + 26, y: (y(0) + y(zr)) / 2, side: "turned", body: value(`${number(zr, 2)} m`, "M3.WIND.z_R", "Hauteur de la résultante au-dessus du sol") },
  ]);
  const svg = box.querySelector("svg");
  const cursor = box.querySelector(".wind-cursor");
  const follow = (event) => {
    const r = svg.getBoundingClientRect();
    const z = (y(0) - ((event.clientY - r.top) * h) / r.height) / scale.s;
    const slice = event.type === "pointerleave" ? null : profile[Math.floor(z / dz)] ?? null;
    cursor.setAttribute("visibility", slice ? "visible" : "hidden");
    if (slice) cursor.setAttribute("d", `M20 ${y(slice.z)}H${w - 20}`);
    onPoint(slice);
  };
  svg.addEventListener("pointermove", follow);
  svg.addEventListener("pointerleave", follow);
}
