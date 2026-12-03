// Vertical sections of the tower, to scale, with their dimension lines.

import { html, number } from "../format.js";
import { value } from "../views/parts.js";
import { figure, spread } from "./diagrams.js";

/** [inner radius, outer radius] of an element, from its dimensions (spec_M2). */
export function radii(element, inner) {
  const { D, D_ext, t, e, b } = element.dims;
  if (D_ext) return [D_ext / 2 - t, D_ext / 2];
  if (e) return [inner, inner + e];
  if (b) return [inner, inner + b];
  return [0, D / 2];
}

/** Scale of a drawing: metres -> SVG units. */
export const toScale = (s, cx, y0) => ({ s, x: (r) => cx + r * s, y: (z) => y0 - z * s });

/** Outline of one element cut by the vertical plane through the axis. */
function outline(element, R, { s, x, y }) {
  const { z0, z1, dims } = element;
  if (dims.f_d) { // dome: cap between two parallel arcs
    const inner = dims.R_d - dims.t;
    const foot = Math.sqrt(inner ** 2 - (dims.R_d - dims.f_d) ** 2);
    return `M${x(-R)} ${y(z0)}A${dims.R_d * s} ${dims.R_d * s} 0 0 1 ${x(R)} ${y(z0)}H${x(foot)}`
      + `A${inner * s} ${inner * s} 0 0 0 ${x(-foot)} ${y(z0)}z`;
  }
  const box = (from, to) => `M${x(from)} ${y(z0)}V${y(z1)}H${x(to)}V${y(z0)}z`;
  const [r0, r1] = radii(element, R);
  return r0 ? box(-r1, -r0) + box(r0, r1) : box(-r1, r1);
}

/** Concrete elements and water; each shape carries data-element = its name. */
export const towerShapes = (geometry, scale, names = null) => {
  const { R_int_m: R, Hw_m: Hw, z_floor_m: floor } = geometry.dimensions;
  const { s, x, y } = scale;
  return html`
    ${!names || names.includes("water") ? html`
      <rect class="water" data-element="water" x="${x(-R)}" width="${2 * R * s}" y="${y(floor + Hw)}" height="${Hw * s}"/>` : ""}
    ${geometry.elements.filter((e) => !names || names.includes(e.name)).map((e) => html`
      <path class="concrete" data-element="${e.name}" d="${outline(e, R, scale)}"/>`)}`;
};

const metres = (x) => `${number(x, 2)} m`;

/** Vertical dimension line at `x` between heights a (low) and b (high), in SVG units. */
export const vertical = (x, from, a, b) =>
  html`<path class="cote" d="M${from} ${a}H${x - 4}M${from} ${b}H${x - 4}M${x} ${a}V${b}M${x - 4} ${a + 4}l8 -8M${x - 4} ${b + 4}l8 -8"/>`;
const horizontal = (y, from, a, b) =>
  html`<path class="cote" d="M${a} ${from}V${y + 4 * Math.sign(y - from)}M${b} ${from}V${y + 4 * Math.sign(y - from)}M${a} ${y}H${b}M${a - 4} ${y + 4}l8 -8M${b - 4} ${y + 4}l8 -8"/>`;

/** Whole tower, tank detail and foot detail, with every dimension of the study. */
export function sectionDiagram(geometry) {
  const d = geometry.dimensions;
  const element = Object.fromEntries(geometry.elements.map((e) => [e.name, e]));
  const [w, h] = [800, 660];
  const shapes = [];
  const labels = [];
  const cote = (x, y, side, body) => labels.push({ x, y, side, body });
  const dim = (x, step, name, input) => value(metres(x), step, name, input);
  const title = (x, text, y = 12) => labels.push({ x, y, side: "middle", body: html`<strong>${text}</strong>` });
  const ground = (scale, from, to) => html`<rect class="soil" x="${from}" width="${to - from}" y="${scale.y(0)}"
    height="${d.raft_depth_m * scale.s + 8}"/>`;

  // 1. whole tower
  const low = -d.raft_depth_m;
  const widest = Math.max(d.raft_d_m, ...geometry.elements.map((e) => 2 * radii(e, d.R_int_m)[1] || 0));
  const all = toScale(Math.min(540 / (d.z_top_m - low), 178 / widest), 140, 0);
  all.y = (z) => 600 - (z - low) * all.s;
  const [left1, left2] = [42, 14];
  const edge = all.x(-widest / 2);
  title(140, "Ensemble", all.y(d.z_top_m) - 48);
  shapes.push(ground(all, edge - 8, all.x(widest / 2) + 8), towerShapes(geometry, all),
    vertical(left1, edge, all.y(0), all.y(d.z_floor_m)),
    vertical(left2, edge, all.y(0), all.y(d.z_top_m)),
    horizontal(624, 604, all.x(-d.raft_d_m / 2), all.x(d.raft_d_m / 2)));
  cote(left1, (all.y(0) + all.y(d.z_floor_m)) / 2, "turned", dim(d.tower_height_m, "M2.GEO.H", "Hauteur du sol au fond de la cuve"));
  cote(left2, (all.y(0) + all.y(d.z_top_m)) / 2, "turned", dim(d.z_top_m, "M3.WIND.kH", "Hauteur totale au-dessus du sol", "H"));
  cote(140, 642, "middle", html`Ø radier ${dim(d.raft_d_m, "M2.GEO.raft_D", "Diamètre du radier")}`);
  const shaftMiddle = (all.y(0) + all.y(element.shaft.z1)) / 2;
  cote(all.x(d.shaft_d_ext_m / 2) + 8, shaftMiddle, "right", html`Fût<br>L = ${dim(d.L_shaft_m, "M2.GEO.L_shaft", "Longueur du fût")}`);
  const level = all.x(widest / 2) + 12;
  for (const [z, step, input, name] of [[d.z_top_m, "M3.WIND.kH", "H", "Niveau du sommet"],
    [d.z_floor_m, "M2.GEO.H", null, "Niveau du fond de la cuve"], [0], [low, "M2.GEO.L_shaft", "d_f", "Profondeur du radier"]]) {
    const text = z ? `${z > 0 ? "+" : "−"}${number(Math.abs(z), 2)}` : "±0,00";
    shapes.push(html`<path class="level" d="M${level} ${all.y(z)}h18M${level + 4} ${all.y(z) - 7}h10l-5 7z"/>`);
    cote(level + 20, all.y(z) - 1, "right", step ? value(text, step, name, input) : text);
  }

  // 2. tank
  const [cx, right] = [512, 670];
  const outer = Math.max(...geometry.elements.filter((e) => e.type === "container").map((e) => radii(e, d.R_int_m)[1] || 0));
  const tankLow = Math.min(element.bottom_slab.z0, element.bottom_ring_beam.z0);
  const tank = toScale(Math.min(250 / (2 * outer), 236 / (d.z_top_m - tankLow)), cx, 0);
  tank.y = (z) => 64 + (d.z_top_m - z) * tank.s;
  const water = d.z_floor_m + d.Hw_m;
  const wallTop = element.wall.z1;
  const stub = tank.y(tankLow) + 34;
  const leg = (side) => {
    const [a, b] = [side * d.shaft_d_int_m / 2, side * d.shaft_d_ext_m / 2].map(tank.x);
    return html`<path class="concrete" data-element="shaft" d="M${a} ${stub}V${tank.y(element.shaft.z1)}H${b}V${stub}z"/>`;
  };
  title(cx, "Détail de la cuve");
  const [tl1, tl2] = [tank.x(-outer) - 22, tank.x(-outer) - 52];
  const inner = tank.x(-outer) - 2;
  shapes.push(towerShapes(geometry, tank, geometry.elements.filter((e) => e.type === "container").map((e) => e.name).concat("water")),
    leg(-1), leg(1),
    vertical(tl1, inner, tank.y(d.z_floor_m), tank.y(water)), vertical(tl1, inner, tank.y(water), tank.y(wallTop)),
    vertical(tl2, inner, tank.y(d.z_floor_m), tank.y(wallTop)),
    horizontal(tank.y(d.z_floor_m + d.Hw_m * 0.3), tank.y(d.z_floor_m + d.Hw_m * 0.3), tank.x(-d.R_int_m), tank.x(d.R_int_m)),
    horizontal(44, 60, tank.x(-d.D_ext_m / 2), tank.x(d.D_ext_m / 2)));
  cote(tl1, (tank.y(d.z_floor_m) + tank.y(water)) / 2, "turned", html`Eau ${dim(d.Hw_m, "M2.GEO.Hw", "Hauteur d'eau")}`);
  cote(tl2, (tank.y(d.z_floor_m) + tank.y(wallTop)) / 2, "turned", dim(d.Hp_m, "M2.GEO.Hp", "Hauteur du voile"));
  cote(cx, tank.y(d.z_floor_m + d.Hw_m * 0.3) - 10, "middle", html`Ø int. ${dim(d.D_m, "M2.GEO.D", "Diamètre intérieur")}`);
  cote(cx, 34, "middle", html`Ø ext. ${dim(d.D_ext_m, "M2.GEO.D_ext", "Diamètre extérieur")}`);

  const size = (name, text, steps) => html`${element[name].label}<br>${text} ${steps}`;
  const thickness = (name, key = "t") => dim(element[name].dims[key], `M2.EL.${name}.V`, `${element[name].label}, épaisseur`, "t");
  const beam = (name) => size(name, "", html`${value(number(element[name].dims.b, 2), `M2.EL.${name}.A`, `${element[name].label}, largeur`, "b")}
    × ${dim(element[name].dims.h, `M2.EL.${name}.V`, `${element[name].label}, hauteur`, "t")}`);
  const middle = (name) => (element[name].z0 + element[name].z1) / 2;
  const leader = (scale, name, body, r) => ({ name, body, y: scale.y(middle(name)), from: scale.x(r) });
  const { roof, top_ring_beam: ring } = element;
  const tags = (items, gap) => {
    for (const t of spread(items, gap)) {
      shapes.push(html`<path class="thin" d="M${right - 4} ${t.y}L${right - 18} ${t.at}H${t.from}"/><circle class="dot-end" cx="${t.from}" cy="${t.at}" r="2"/>`);
      labels.push({ x: right, y: t.y, body: t.body, element: t.name });
    }
  };
  tags([
    leader(tank, "roof", size("roof", "ép.", thickness("roof")), (radii(roof, d.R_int_m)[1] || d.R_int_m) * 0.9),
    leader(tank, "top_ring_beam", beam("top_ring_beam"), d.R_int_m + ring.dims.b / 2),
    { name: "water", y: tank.y((water + wallTop) / 2), from: tank.x(d.R_int_m * 0.85),
      body: html`Revanche<br>${dim(d.freeboard_m, "M2.GEO.Hp", "Revanche", "f")}` },
    leader(tank, "wall", size("wall", "ép.", dim(d.e_wall_m, "M2.GEO.e_wall", "Voile, épaisseur")), d.R_int_m + d.e_wall_m / 2),
    leader(tank, "bottom_slab", size("bottom_slab", "ép.", thickness("bottom_slab")), d.R_int_m * 0.9),
    leader(tank, "bottom_ring_beam", beam("bottom_ring_beam"), d.R_int_m + element.bottom_ring_beam.dims.b / 2),
  ], 42);

  // 3. foot
  const { raft, shaft } = element;
  const above = 0.4 * d.raft_depth_m; // part of the shaft shown above the ground
  const foot = toScale(Math.min(268 / d.raft_d_m, 150 / (d.raft_depth_m + above)), cx, 0);
  foot.y = (z) => 596 - (z - low) * foot.s;
  const top = foot.y(above);
  title(cx, "Détail du pied", top - 54);
  const column = (side) => {
    const [a, b] = [side * d.shaft_d_int_m / 2, side * d.shaft_d_ext_m / 2].map(foot.x);
    return html`<path class="concrete" data-element="shaft" d="M${a} ${foot.y(shaft.z0)}V${top}H${b}V${foot.y(shaft.z0)}z"/>`;
  };
  const footLeft = foot.x(-d.raft_d_m / 2);
  shapes.push(ground(foot, footLeft - 10, foot.x(d.raft_d_m / 2) + 10), towerShapes(geometry, foot, ["raft"]), column(-1), column(1),
    horizontal(top - 14, top - 2, foot.x(-d.shaft_d_ext_m / 2), foot.x(d.shaft_d_ext_m / 2)),
    vertical(footLeft - 26, footLeft - 10, foot.y(low), foot.y(0)),
    horizontal(624, 604, footLeft, foot.x(d.raft_d_m / 2)));
  cote(cx, top - 26, "middle", html`Ø fût ${dim(d.shaft_d_ext_m, "M2.GEO.shaft_D_ext", "Diamètre extérieur du fût")}`);
  cote(footLeft - 26, (foot.y(low) + foot.y(0)) / 2, "turned", dim(d.raft_depth_m, "M2.GEO.L_shaft", "Profondeur du radier", "d_f"));
  cote(cx, 642, "middle", html`Ø radier ${dim(d.raft_d_m, "M2.GEO.raft_D", "Diamètre du radier")}`);
  tags([
    { name: "shaft", y: foot.y(above / 2), from: foot.x(d.shaft_d_ext_m / 2 - d.shaft_thickness_m / 2),
      body: size("shaft", "ép.", dim(d.shaft_thickness_m, "M2.EL.shaft.A", "Fût, épaisseur", "t")) },
    { name: "raft", y: foot.y((raft.z0 + raft.z1) / 2), from: foot.x(d.raft_d_m * 0.47), body: size("raft", "ép.", thickness("raft")) },
  ], 42);

  return figure(w, h, "section-drawing", `Coupe verticale du château d'eau avec ses cotes : hauteur totale ${metres(d.z_top_m)},
    cuve de ${metres(d.D_m)} de diamètre intérieur, radier de ${metres(d.raft_d_m)}`, shapes, labels);
}
