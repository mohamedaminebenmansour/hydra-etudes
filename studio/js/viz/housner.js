// Housner model of the water under an earthquake: the impulsive mass moves with the wall (period Ti),
// the convective mass is held by springs (period Tc) and makes the surface slosh.
// Amplitudes and periods come from the study. The masses are drawn "amplifié ×N", the wave at its real height.

import { html, number } from "../format.js";
import { value } from "../views/parts.js";
import { figure } from "./diagrams.js";
import { mountPlayer } from "./player.js";
import { toScale, towerShapes, vertical } from "./section.js";

const FACTORS = [500, 200, 100, 50, 20, 10, 5, 2, 1];
const CYCLES = 8; // convective periods in one simulation
const SPEEDS = [1, 0.25];
const ROOT = 1.841; // first root of J1', as in the convective frequency of the study
const POINTS = 40;

/** Shape of the first sloshing mode, 1 at the wall: J1(1.841 r/R). Drawing only. */
const mode = (u) => {
  const j1 = (x) => (x / 2) * (1 - x ** 2 / 8 + x ** 4 / 192 - x ** 6 / 9216 + x ** 8 / 737280);
  return j1(ROOT * u) / j1(ROOT);
};

const spring = (x0, x1, y) => {
  const coils = 7;
  const step = (x1 - x0) / (coils * 2 + 2);
  const teeth = Array.from({ length: coils * 2 - 1 }, (_, i) => `L${x0 + step * (i + 2)} ${y + (i % 2 ? 7 : -7)}`);
  return `M${x0} ${y}H${x0 + step}${teeth.join("")}L${x1 - step} ${y}H${x1}`;
};

/** Drawing in `box`, time controls in `controls`; `s` = seismic results of the study. Returns {factor, stop()}. */
export function mountHousner(box, controls, geometry, s) {
  const d = geometry.dimensions;
  const [w, h, cx] = [680, 400, 330];
  const container = geometry.elements.filter((e) => e.type === "container");
  const low = Math.min(...container.map((e) => e.z0));
  const R = d.R_int_m;
  const factor = FACTORS.find((n) => n * Math.max(s.d_i_m, s.d_c_m) <= 0.35 * R) ?? 1;
  const size = Math.min(440 / d.D_ext_m, 300 / (d.z_top_m - low));
  const scale = toScale(size, cx, 24 + d.z_top_m * size);
  const { x, y } = scale;
  const floor = d.z_floor_m;
  const [yi, yc, yw, yWall] = [s.hi_m, s.hc_m, d.Hw_m, d.Hp_m].map((z) => y(floor + z));
  const largest = Math.min(28, Math.max(0.48 * Math.abs(yi - yc), 12));
  const [ri, rc] = [s.mi_t, s.mc_t].map((m) => largest * Math.sqrt(m / Math.max(s.mi_t, s.mc_t)));
  const left = x(-d.D_ext_m / 2) - 46;
  const right = x(d.D_ext_m / 2) + 52;
  const metres = (v) => `${number(v, 2)} m`;
  const top = geometry.elements.find((e) => e.type === "shaft").z1;
  const leg = (side) => {
    const [a, b] = [d.shaft_d_int_m, d.shaft_d_ext_m].map((diameter) => x((side * diameter) / 2));
    return `M${a} ${h - 14}V${y(top)}H${b}V${h - 14}z`;
  };
  box.innerHTML = figure(w, h, "housner", `Modèle de Housner : masse impulsive de ${number(s.mi_t, 1)} t liée au voile, masse
    convective de ${number(s.mc_t, 1)} t sur ressorts, vague de ${metres(s.d_max_m)}`, html`
    <path class="dashed" d="M${cx} 8V${h - 4}"/>
    <g class="tank">
      <path class="concrete" d="${leg(-1)}${leg(1)}"/>
      <path class="wave"/>
      ${towerShapes(geometry, scale, container.map((e) => e.name))}
      <path class="rod" d="M${x(-R)} ${yi}H${x(R)}"/>
      <circle class="impulsive" cx="${cx}" cy="${yi}" r="${ri}"/><text x="${cx}" y="${yi}">mi</text>
      <path class="spring one"/><path class="spring two"/>
      <g class="moving-mass"><circle class="convective" cx="${cx}" cy="${yc}" r="${rc}"/><text x="${cx}" y="${yc}">mc</text></g>
    </g>
    ${vertical(left, left + 14, y(floor), yi)}${vertical(left - 40, left - 26, y(floor), yc)}
    <path class="dashed" d="M${x(R)} ${yw}H${right + 8}M${x(R)} ${yWall}H${right + 8}"/>
    <path class="cote" d="M${right} ${yw}V${yWall}"/>`, [
    { x: left, y: (y(floor) + yi) / 2, side: "turned", body: html`hi ${value(metres(s.hi_m), "M3.SEIS.hi", "Hauteur de la masse impulsive")}` },
    { x: left - 40, y: (y(floor) + yc) / 2, side: "turned", body: html`hc ${value(metres(s.hc_m), "M3.SEIS.hc", "Hauteur de la masse convective")}` },
    { x: right + 12, y: yWall - 8, body: html`Revanche<br>${value(metres(d.freeboard_m), "M3.SEIS.check_freeboard", "Revanche", "f")}` },
    { x: right + 12, y: yw + 30, body: html`Vague<br>${value(metres(s.d_max_m), "M3.SEIS.d_max", "Hauteur de la vague")}` },
  ]);

  const [tank, wave, one, two, mass] = [".tank", ".wave", ".spring.one", ".spring.two", ".moving-mass"].map((c) => box.querySelector(c));
  const surface = Array.from({ length: POINTS + 1 }, (_, i) => (2 * i) / POINTS - 1).map((u) => [x(u * R), mode(u)]);
  // free oscillation from the peak of both motions, without damping
  const draw = (t) => {
    const impulsive = Math.cos((2 * Math.PI * t) / s.Ti_s);
    const convective = Math.cos((2 * Math.PI * t) / s.Tc_s);
    const shift = factor * s.d_c_m * scale.s * convective;
    tank.setAttribute("transform", `translate(${factor * s.d_i_m * scale.s * impulsive} 0)`);
    mass.setAttribute("transform", `translate(${shift} 0)`);
    one.setAttribute("d", spring(x(-R), cx + shift - rc, yc));
    two.setAttribute("d", spring(cx + shift + rc, x(R), yc));
    const crest = surface.map(([px, shape]) => `L${px} ${yw - s.d_max_m * scale.s * convective * shape}`).join("");
    wave.setAttribute("d", `M${x(-R)} ${y(floor)}${crest}V${y(floor)}z`);
  };
  const player = mountPlayer(controls, {
    max: Math.ceil(CYCLES * s.Tc_s), start: 0, rate: 1, unit: "s", step: 0.1, speeds: SPEEDS,
    label: "Temps depuis le début du mouvement", text: (t) => `${number(t, 1)} s`, draw,
  });
  return { factor, stop: player.stop };
}
