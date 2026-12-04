// Reinforcement drawings: wall of the tank in bands (hoop tension and bars), annular section of the shaft.
// Number, spacing and place of the bars come from the study; their diameter is enlarged.

import { html, number } from "../format.js";
import { value } from "../views/parts.js";
import { figure, spread } from "./diagrams.js";
import { toScale } from "./section.js";

export const THICKER = 4; // the wall is drawn 4 times thicker than it is

const metres = (x) => `${number(x, 2)} m`;

/** Share of steel colour of a band: light = little tension, dark = the largest. */
export const tensionColor = (share) => `color-mix(in srgb, var(--steel) ${Math.round(15 + 75 * share)}%, var(--surface))`;

/** Wall of the tank. `designs` = bars of the bands, `upright` = vertical bars. */
export function wallDiagram({ dimensions: d }, bands, designs, upright, cover) {
  const [w, h, face] = [700, 470, 306];
  const { s, y } = toScale(400 / d.Hp_m, 0, 440);
  const thick = d.e_wall_m * s * THICKER;
  const [inner, outer] = [face + cover * s * THICKER, face + thick - cover * s * THICKER];
  const largest = Math.max(...bands.map((b) => b.T));
  const tension = (b) => (102 * b.T) / largest;
  const right = face + thick;
  const dot = ({ bar_mm: size, spacing_m: spacing }) => Math.min(0.34 * size, 0.34 * spacing * s);
  const hoops = (b, { bars }) => {
    const n = Math.max(Math.round((b.z1 - b.z0) / bars.spacing_m), 1);
    const heights = Array.from({ length: n }, (_, i) => b.z0 + ((i + 0.5) * (b.z1 - b.z0)) / n);
    return heights.map((z) => [inner, outer].map((cx) => html`<circle class="bar" cx="${cx}" cy="${y(z)}" r="${dot(bars)}"/>`));
  };
  const middle = (b) => y((b.z0 + b.z1) / 2);
  const tensions = spread(bands.map((b) => ({ y: middle(b), body: html`Bande ${b.band}<br>
    ${value(`${number(b.T, 1)} kN/m`, `M3.HOOP.B${b.band}`, `Traction, bande ${b.band}`)}` })), Math.min(46, 400 / bands.length));
  const steels = spread([
    ...bands.map((b, i) => ({ y: middle(b), body: html`Cerces ${value(b.bars, `${designs[i].step}.As_prov`, `Cerces, bande ${b.band}`)}` })),
    { y: y((d.Hp_m + d.Hw_m) / 2), body: "Revanche : pas de cerces calculées" },
  ], 24);
  return figure(w, h, "wall-bands", `Voile de la cuve en ${bands.length} bandes, traction de ${number(bands.at(-1).T, 1)} à
    ${number(largest, 1)} kN par mètre`, html`
    ${bands.map((b) => html`<g class="band" data-band="${b.band}">
      <rect class="hit" x="0" width="${w}" y="${y(b.z1)}" height="${(b.z1 - b.z0) * s}"/></g>`)}
    <rect class="water" x="${face - 76}" width="76" y="${y(d.Hw_m)}" height="${d.Hw_m * s}"/>
    <path class="concrete" d="M${face - 76} ${y(0)}H${right}v22H${face - 76}z"/>
    <rect class="wall-top" x="${face}" width="${thick}" y="${y(d.Hp_m)}" height="${d.Hp_m * s}"/>
    ${bands.map((b) => html`<g class="band" data-band="${b.band}">
      <rect x="${face - 92 - tension(b)}" width="${tension(b)}" y="${y(b.z1) + 2}" height="${(b.z1 - b.z0) * s - 4}" style="fill: ${tensionColor(b.T / largest)}"/>
      <rect x="${face}" width="${thick}" y="${y(b.z1)}" height="${(b.z1 - b.z0) * s}" style="fill: ${tensionColor(b.T / largest)}"/></g>`)}
    ${[inner, outer].map((cx) => html`<path class="upright" style="stroke-width: ${dot(upright.bars)}" d="M${cx + (cx === inner ? -7 : 7)} ${y(0) + 14}V${y(d.Hp_m) + 6}"/>`)}
    ${bands.map((b, i) => hoops(b, designs[i]))}
    ${bands.map((b) => html`<path class="thin" d="M${right} ${y(b.z1)}h8"/>`)}
    ${steels.map((t) => html`<path class="thin" d="M${right} ${t.at}h8L${right + 22} ${t.y}"/>`)}`, [
    { x: 8, y: 12, body: html`<strong>Traction des cerces</strong>` },
    { x: right + 26, y: 12, body: html`<strong>Aciers du voile</strong>` },
    ...tensions.map((t) => ({ ...t, x: 8 })),
    ...steels.map((t) => ({ ...t, x: right + 26 })),
    { x: right + 26, y: y(0) + 14, body: html`Verticaux ${value(upright.bars.label, `${upright.step}.As_prov`, "Aciers verticaux du voile")}` },
    { x: face - 38, y: y(d.Hw_m / 2), side: "middle", body: html`Eau<br>${metres(d.Hw_m)}` },
  ]);
}

/** Annular section of the shaft, bars along both faces. */
export function annulusDiagram({ dimensions: d }, { bars, step }, cover) {
  const [w, h, cx, cy] = [420, 420, 210, 214];
  const s = 370 / d.shaft_d_ext_m;
  const [outer, inner] = [d.shaft_d_ext_m / 2, d.shaft_d_int_m / 2];
  const perLayer = Math.ceil(bars.count * Math.PI * (outer + inner)); // bars per metre of the mean circumference
  const ring = (r) => Array.from({ length: perLayer }, (_, i) => {
    const angle = (2 * Math.PI * i) / perLayer;
    const size = Math.min(0.3 * bars.bar_mm, (0.3 * 2 * Math.PI * r * s) / perLayer);
    return html`<circle class="bar" cx="${cx + r * s * Math.cos(angle)}" cy="${cy + r * s * Math.sin(angle)}" r="${size}"/>`;
  });
  const circle = (r) => `M${cx - r * s} ${cy}a${r * s} ${r * s} 0 1 0 ${2 * r * s} 0a${r * s} ${r * s} 0 1 0 ${-2 * r * s} 0z`;
  const across = (r, at) => html`<path class="cote" d="M${cx - r * s} ${at}H${cx + r * s}M${cx - r * s - 4} ${at + 4}l8 -8M${cx + r * s - 4} ${at + 4}l8 -8"/>`;
  return {
    perLayer,
    drawing: figure(w, h, "annulus", `Section du fût : anneau de ${metres(d.shaft_d_ext_m)} de diamètre, 2 nappes de ${perLayer} barres`, html`
      <path class="ring-concrete" fill-rule="evenodd" d="${circle(outer)}${circle(inner)}"/>
      ${ring(outer - cover)}${ring(inner + cover)}
      ${across(inner, cy + 36)}`, [
      { x: cx, y: cy - 40, side: "middle", body: html`<strong>${value(bars.label, `${step}.As_req`, "Aciers verticaux du fût")}</strong><br>
        soit environ ${perLayer} barres par nappe` },
      { x: cx, y: cy + 22, side: "middle", body: html`Ø int. ${metres(d.shaft_d_int_m)}` },
      { x: cx, y: cy + 56, side: "middle", body: html`Ø ext. ${value(metres(d.shaft_d_ext_m), "M2.GEO.shaft_D_ext", "Diamètre extérieur du fût")}` },
      { x: cx, y: cy + 76, side: "middle", body: html`Épaisseur ${value(metres(d.shaft_thickness_m), "M2.EL.shaft.A", "Épaisseur du fût", "t")}` },
    ]),
  };
}
