// Drawings of the foundation under one load combination: section with the soil pressure, plan,
// overturning of the tower, and the raft diameters tried by the engine. All values come from M6.

import { html, number } from "../format.js";
import { comboName, idOf, value } from "../views/parts.js";
import { figure, spread } from "./diagrams.js";
import { between, tween } from "./player.js";
import { toScale, towerShapes, vertical } from "./section.js";

const ARROWS = 15;
const FULL_TILT = 12; // degrees drawn when the overturning moment reaches the stabilising moment

const metres = (x) => `${number(x, 2)} m`;
const kpa = (x) => `${number(x, 0)} kPa`;

/** Partial uplift accepted: the pressure is then checked on the reduced area A' of M6 (EC7). */
export const onReducedArea = (c, steps) => c.smin < 0 && !steps.has(`M6.SOIL.${idOf(c.combo)}.check_uplift`);

/** Draws a state, then moves to the next ones. `paint(state)` sets positions only, never numbers. */
function transitions(paint) {
  let shown = null;
  let stop = () => {};
  return {
    go(target) {
      stop();
      const mix = shown && between(shown, target);
      const draw = (k) => {
        shown = mix ? mix(k) : target;
        paint(shown);
      };
      if (mix) stop = tween(draw);
      else draw(1);
    },
    stop: () => stop(),
  };
}

/** Section of the raft and pressure on the soil. Returns {show(case), stop()}. */
export function mountPressure(box, geometry, foundation, steps) {
  const d = geometry.dimensions;
  const { raft, cases } = foundation;
  const R = raft.d / 2;
  const [w, cx] = [760, 326];
  const size = Math.min(400 / raft.d, 130 / (d.raft_depth_m + 0.8));
  const scale = toScale(size, cx, 24 + 0.8 * size);
  const { s, x, y } = scale;
  const base = y(-d.raft_depth_m);
  const highest = Math.max(...cases.flatMap((c) => [c.smax, c.q_allowed]));
  const lowest = Math.max(0, ...cases.map((c) => -c.smin));
  const p = 190 / (highest + lowest); // kPa -> SVG units
  const zero = base + 26 + lowest * p;
  const h = zero + highest * p + 24;
  const ys = (pressure) => zero + pressure * p;
  const [left, right] = [x(-R), x(R)];
  const raftTop = y(-d.raft_depth_m + raft.thickness);
  const [bottom, top] = ["bot", "top"].map((name) => raft.steel.find((e) => e.step.endsWith(`.${name}`)));
  const leg = (side) => {
    const [a, b] = [side * d.shaft_d_int_m / 2, side * d.shaft_d_ext_m / 2].map(x);
    return `M${a} ${raftTop}V${y(0.8)}H${b}V${raftTop}z`;
  };
  const net = (e, at) => {
    const n = Math.max(Math.round((raft.d - 0.2) / e.bars.spacing_m), 1);
    return html`<path class="net" d="M${left + 5} ${at}H${right - 5}"/>
      ${Array.from({ length: n + 1 }, (_, i) => html`<circle class="bar" cx="${left + 5 + (i * (right - left - 10)) / n}" cy="${at}" r="1.6"/>`)}`;
  };
  const steel = (e, name) => value(e.bars.label.split(" (")[0], `${e.step}.As_prov`, name);
  box.innerHTML = figure(w, h, "pressure", "Coupe du radier et pression sur le sol", html`
    <rect class="soil" x="${left - 24}" width="${right - left + 48}" y="${y(0)}" height="${base - y(0)}"/>
    <path class="concrete" d="M${left} ${raftTop}H${right}V${base}H${left}z${leg(-1)}${leg(1)}"/>
    ${net(top, raftTop + 6)}${net(bottom, base - 6)}
    <path class="thin" d="M${right - 4} ${raftTop + 6}L${right + 34} ${raftTop - 8}M${right - 4} ${base - 6}L${right + 34} ${base + 4}"/>
    ${vertical(left - 44, left - 26, base, raftTop)}
    <path class="pushed"/><path class="lifted"/><path class="reduced"/>
    <g class="reactions">${Array.from({ length: ARROWS }, () => html`<path/>`)}</g>
    <path class="thin" d="M${left - 12} ${zero}H${right + 12}"/>
    <path class="q-line"/><circle class="dot-end s34" r="4"/>
    <g class="load"><path d="M0 ${y(0.8) - 14}V${raftTop - 12}"/><path class="head" d="M-7 ${raftTop - 14}h14L0 ${raftTop}z"/></g>`, [
    { x: right + 38, y: raftTop - 12, body: html`Haut : ${steel(top, "Nappe supérieure du radier")}` },
    { x: right + 38, y: base + 4, body: html`Bas : ${steel(bottom, "Nappe inférieure du radier")}` },
    { x: left - 44, y: (base + raftTop) / 2, side: "left", body: html`ép. ${value(metres(raft.thickness), "M6.RAFT.W", "Épaisseur du radier", "t_r")}&nbsp;` },
    { x: 0, y: 0, body: html`<span data-label="load"></span>` },
    { x: left - 14, y: 0, side: "left", body: html`<span data-label="smin"></span>` },
    { x: left - 14, y: 0, side: "left", body: html`<span data-label="q"></span>` },
    { x: right + 14, y: 0, body: html`<span data-label="smax"></span>` },
    { x: 0, y: 0, side: "middle", body: html`<span data-label="ref"></span>` },
  ]);
  const q = (selector) => box.querySelector(selector);
  const tag = (name) => q(`[data-label="${name}"]`).parentElement;
  const put = (name, px, py) => Object.assign(tag(name).style, { left: `${(100 * px) / w}%`, top: `${(100 * py) / h}%` });
  const arrows = [...box.querySelectorAll(".reactions path")];

  const motion = transitions((c) => {
    const at = (r) => (c.smax + c.smin) / 2 + ((c.smax - c.smin) / 2) * (r / R); // plane distribution
    const turn = c.smin < 0 ? -R * ((c.smax + c.smin) / (c.smax - c.smin)) : -R; // no pressure on its left
    q(".pushed").setAttribute("d", `M${x(turn)} ${zero}L${x(turn)} ${ys(Math.max(c.smin, 0))}L${right} ${ys(c.smax)}V${zero}z`);
    q(".lifted").setAttribute("d", c.smin < 0 ? `M${left} ${zero}V${ys(c.smin)}L${x(turn)} ${zero}z` : "");
    q(".reduced").setAttribute("d", c.reduced > 0.5 ? `M${x(2 * c.e - R)} ${zero}V${ys(c.sref)}H${right}` : "");
    arrows.forEach((arrow, i) => {
      const r = R * ((2 * i + 1) / ARROWS - 1);
      const end = ys(at(r));
      arrow.setAttribute("d", end - zero < 12 ? "" : `M${x(r)} ${end}V${zero + 4}m-4 7l4 -7l4 7`);
    });
    q(".q-line").setAttribute("d", `M${left - 12} ${ys(c.q_allowed)}H${right + 12}`);
    q(".s34").setAttribute("cx", x(R / 2));
    q(".s34").setAttribute("cy", ys(c.s34));
    q(".load").setAttribute("transform", `translate(${x(c.e)} 0)`);
    put("load", x(c.e) + 12, y(0.8) - 8);
    spread([{ name: "smin", y: ys(c.smin) }, { name: "q", y: ys(c.q_allowed) }], 38).forEach((t) => put(t.name, left - 14, t.y));
    put("smax", right + 14, ys(c.smax));
    if (c.reduced > 0.5) put("ref", x(c.e), ys(c.sref / 2));
    else put("ref", x(R / 2), ys(c.s34) - 20);
  });

  return {
    show(c) {
      const id = idOf(c.combo);
      const say = (name, content) => { q(`[data-label="${name}"]`).innerHTML = content; };
      const reduced = onReducedArea(c, steps);
      say("load", html`N = ${value(`${number(c.N, 0)} kN`, `M6.SOIL.${id}.N`, "Charge verticale")}, e = ${value(metres(c.e), `M6.SOIL.${id}.e`, "Excentricité")}`);
      say("smin", html`${c.smin < 0 ? "Soulèvement" : "σ min"}<br>${value(kpa(c.smin), `M6.SOIL.${id}.s_min`, "Pression minimale")}`);
      say("smax", html`σ max<br>${value(kpa(c.smax), `M6.SOIL.${id}.s_max`, "Pression maximale")}`);
      say("q", html`Limite q<br>${value(kpa(c.q_allowed), `M6.SOIL.${id}.check_pressure`, "Pression admissible", "q")}`);
      const reference = steps.get(`M6.SOIL.${id}.check_pressure`);
      say("ref", html`${reduced ? "N/A′" : "σ ¾"} = ${value(kpa(c.sref), reduced ? reference.id : `M6.SOIL.${id}.s_34`, "Pression comparée à la limite")}`);
      q(".s34").style.visibility = reduced ? "hidden" : "visible";
      q("svg").setAttribute("aria-label", `Pression sur le sol, ${comboName(c.combo)} : de ${kpa(c.smin)} à ${kpa(c.smax)}, limite ${kpa(c.q_allowed)}`);
      box.classList.toggle("too-high", !reference.check.ok);
      motion.go({ smax: c.smax, smin: c.smin, s34: c.s34, sref: c.sref, e: c.e, q_allowed: c.q_allowed, reduced: Number(reduced) });
    },
    stop: motion.stop,
  };
}

/** Plan of the raft: shaft, point of application of the load and its limit, reduced area. */
export function mountPlan(box, geometry, { raft }, steps) {
  const d = geometry.dimensions;
  const R = raft.d / 2;
  const [w, h, cx, cy] = [400, 420, 200, 186];
  const { s, x } = toScale(340 / raft.d, cx, 0);
  const ring = (r) => `M${x(-r)} ${cy}a${r * s} ${r * s} 0 1 0 ${2 * r * s} 0a${r * s} ${r * s} 0 1 0 ${-2 * r * s} 0z`;
  box.innerHTML = figure(w, h, "raft-plan", `Radier vu de dessus, ${metres(raft.d)} de diamètre`, html`
    <circle class="raft-top" cx="${cx}" cy="${cy}" r="${R * s}"/>
    <path class="useful"/>
    <path class="shaft-ring" fill-rule="evenodd" d="${ring(d.shaft_d_ext_m / 2)}${ring(d.shaft_d_int_m / 2)}"/>
    <path class="dashed" d="M${x(-R) - 8} ${cy}H${x(R) + 8}M${cx} ${cy - R * s - 8}V${cy + R * s + 8}"/>
    <circle class="e-limit" cx="${cx}" cy="${cy}"/>
    <path class="e-line"/><circle class="e-point" cy="${cy}" r="7"/>
    <path class="cote" d="M${x(-R)} ${cy + 20 + R * s}H${x(R)}M${x(-R) - 4} ${cy + 24 + R * s}l8 -8M${x(R) - 4} ${cy + 24 + R * s}l8 -8"/>`, [
    { x: cx, y: cy + R * s + 36, side: "middle", body: html`Ø ${value(metres(raft.d), "M6.ITER.Dr", "Diamètre du radier")}` },
  ]);
  const q = (selector) => box.querySelector(selector);
  const motion = transitions((c) => {
    q(".e-limit").setAttribute("r", c.limit * s);
    q(".e-point").setAttribute("cx", x(c.e));
    q(".e-line").setAttribute("d", `M${cx} ${cy}H${x(c.e)}`);
    const half = Math.sqrt(Math.max(R ** 2 - c.e ** 2, 0)) * s; // raft and its mirror image about the load
    const arc = `A${R * s} ${R * s} 0 0 1`;
    q(".useful").setAttribute("d", c.reduced > 0.5 ? `M${x(c.e)} ${cy - half}${arc} ${x(c.e)} ${cy + half}${arc} ${x(c.e)} ${cy - half}z` : "");
  });
  return {
    show(c) {
      motion.go({ e: c.e, limit: steps.get(`M6.SOIL.${idOf(c.combo)}.check_e`).check.rhs, reduced: Number(onReducedArea(c, steps)) });
    },
    stop: motion.stop,
  };
}

/** Tower leaning about the edge of the raft: illustration of M / M_stab. Returns {show(case), stop()}. */
export function mountTilt(box, geometry) {
  const d = geometry.dimensions;
  const [w, h, cx] = [400, 420, 168];
  const low = -d.raft_depth_m;
  const size = 350 / (d.z_top_m - low);
  const scale = toScale(size, cx, 34 + d.z_top_m * size);
  const { x, y } = scale;
  const edge = [x(d.raft_d_m / 2), y(low)];
  const names = geometry.elements.map((e) => e.name);
  box.innerHTML = figure(w, h, "tilt", "Château d'eau qui pivote autour du bord du radier", html`
    <rect class="soil" x="0" width="${w}" y="${y(0)}" height="${h - y(0)}"/>
    <g class="ghost">${towerShapes(geometry, scale, names)}</g>
    <g class="leaning"><g class="case-water">${towerShapes(geometry, scale, ["water"])}</g>${towerShapes(geometry, scale, names)}</g>
    <circle class="pivot" cx="${edge[0]}" cy="${edge[1]}" r="5"/>`, [
    { x: edge[0] + 12, y: edge[1], body: "Bord du radier" },
  ].filter(() => edge[0] < w - 90)); // the edge of a very large raft is outside the drawing
  const group = box.querySelector(".leaning");
  const motion = transitions(({ angle }) => group.setAttribute("transform", `rotate(${angle} ${edge[0]} ${edge[1]})`));
  return {
    show(c) {
      box.classList.toggle("is-empty", c.combo.endsWith("EMPTY"));
      motion.go({ angle: c.M_stab ? Math.min(c.M / c.M_stab, 1) * FULL_TILT : 0 });
    },
    stop: motion.stop,
  };
}

export const tiltHint = `Inclinaison exagérée, pour l'illustration : proportionnelle au rapport des deux moments (${FULL_TILT}° s'ils
  étaient égaux). Le mouvement réel du sol n'est pas calculé.`;

/** Raft diameter at every try: passes = [{raft: [{Dr_m, failing}]}] of the design loop. */
export function iterationsDiagram(passes) {
  const [w, h, left, right, top, bottom] = [640, 250, 56, 620, 44, 196];
  const tries = passes.flatMap((pass, i) => pass.raft.map((r, k) => ({ ...r, pass: i + 1, first: k === 0, last: k === pass.raft.length - 1 })));
  const sizes = tries.map((t) => t.Dr_m);
  const [min, max] = [Math.min(...sizes), Math.max(...sizes)];
  const x = (i) => left + ((i + 0.5) * (right - left)) / tries.length;
  const y = (size) => (max > min ? bottom - ((size - min) * (bottom - top)) / (max - min) : (top + bottom) / 2);
  const radius = Math.min(10, (0.45 * (right - left)) / tries.length);
  const dense = radius < 8; // many tries: small dots, the title and the table give the details
  const mark = (t, i) => {
    const [cx, cy] = [x(i), y(t.Dr_m)];
    const ok = !t.failing.length;
    return html`<g class="try ${ok ? "ok" : "error"}"><title>${metres(t.Dr_m)} : ${ok ? "conforme" : t.failing.map(comboName).join(" ; ")}</title>
      <circle cx="${cx}" cy="${cy}" r="${radius}"/>${dense ? ""
        : html`<path d="${ok ? `M${cx - 4} ${cy}l3 4l6 -8` : `M${cx - 4} ${cy - 4}l8 8m0 -8l-8 8`}"/>`}</g>`;
  };
  const starts = tries.map((t, i) => ({ ...t, i })).filter((t) => t.first);
  const end = tries.length - 1;
  const named = tries.map((t, i) => ({ ...t, i })).filter((t) => t.first || t.last || tries.length <= 10);
  /** Labels with at least 60 units between them; the last one is always kept. */
  const apart = (items) => items.reduceRight((kept, t) => (!kept.length || x(kept[0].i) - x(t.i) >= 60 ? [t, ...kept] : kept), []);
  return figure(w, h, "iterations", `Diamètre du radier à chaque essai, de ${metres(sizes[0])} à ${metres(sizes.at(-1))}`, html`
    <path class="thin" d="M${left} ${bottom + 20}H${right}"/>
    ${starts.slice(1).map((t) => html`<path class="dashed" d="M${(x(t.i - 1) + x(t.i)) / 2} ${top - 34}V${bottom + (dense ? 20 : 44)}"/>`)}
    <path class="try-line" d="M${tries.map((t, i) => `${x(i)} ${y(t.Dr_m)}`).join("L")}"/>
    ${tries.map(mark)}`, [
    ...apart(named).map((t) => ({ x: x(t.i), y: y(t.Dr_m) - 22, side: "middle",
      body: t.i === end ? value(metres(t.Dr_m), "M6.ITER.Dr", "Diamètre retenu") : metres(t.Dr_m) })),
    ...apart(starts).map((t) => ({ x: x(t.i) - 14, y: bottom + 34, body: html`<span class="hint">Passe ${t.pass}</span>` })),
  ]);
}
