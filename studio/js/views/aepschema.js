// Étude AEP, réseau – schéma (spec_M11 §4): the branched network from the reservoir (left) to the ends (right).
// Places come from the engine (m11_etude_aep/layout.py: x = distance along the pipes, one row per chain);
// thresholds, classes and texts come from the JSON meta (config etude_aep.yaml `studio`, ui_fr.yaml etude_aep.schema).
// A click on a node or a pipe lists its calculation steps in the inspector.

import { getEtudeNetwork } from "../api.js";
import { html, number } from "../format.js";
import { openSteps } from "../inspector.js";
import { setEtude, state } from "../state.js";
import { segmented } from "./netparts.js";
import { kpiCard } from "./parts.js";

// drawing, in screen pixels (the SVG is drawn at the width of its box: texts keep their size)
const BOX = { w: 64, h: 34 }; // node: id above, pressure below
const PAD = { left: 48, right: 48, top: 34, bottom: 30 };
const ROW = 92; // height of a row of the tree
const KICK = 26; // a branch leaves its node in a short slant, then runs horizontally
const GAP = 16; // at least this many px between two boxes of a row

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");
const m2 = (x) => number(x, 2);

/** Case shown and helpers of the data: the same rules as the checks of the engine. */
export function model(d, scase) {
  const T = d.meta.labels;
  const limits = d.meta.display.pressure_limits[scase];
  const nodes = new Map(d.nodes.map((n) => [n.id, n]));
  const demand = (n) => n.type !== "reservoir" && n.demand_l_s[scase] > 0;
  const bad = (n) => n.type !== "reservoir" && ((limits.min_m !== null && demand(n) && n.pressure_m[scase] < limits.min_m)
    || (limits.max_m !== null && n.pressure_m[scase] > limits.max_m));
  const bounds = d.meta.display.velocity_classes_m_s;
  const vClass = (v) => {
    const i = bounds.findIndex((b) => Math.abs(v) < b);
    return i < 0 ? bounds.length : i;
  };
  const shade = (i) => `--k: ${(100 * i) / bounds.length}%`; // light (slow) -> dark (fast)
  const others = Object.keys(d.meta.cases).filter((c) => c !== scase);
  const ofCase = (ids) => ids.filter((id) => !others.some((c) => id.includes(`.${c}.`)));
  return { T, limits, nodes, demand, bad, vClass, shade, ofCase, scase };
}

function kpis(d, m) {
  const { T, scase } = m;
  const res = m.nodes.get(d.meta.reservoir);
  const pStep = (n) => `M11.NET.${scase}.P.N${n.id}`;
  const junctions = d.nodes.filter((n) => n.type !== "reservoir");
  const served = junctions.filter(m.demand);
  const low = served.reduce((a, n) => (!a || n.pressure_m[scase] < a.pressure_m[scase] ? n : a), null);
  const high = junctions.reduce((a, n) => (!a || n.pressure_m[scase] > a.pressure_m[scase] ? n : a), null);
  const total = d.meta.checks_ok + d.meta.checks_ko;
  const length = d.pipes.reduce((s, p) => s + p.length_m, 0);
  return [
    { label: T.kpi_head, value: m2(d.meta.cases[scase].reservoir_head_m), unit: "m", step: `M11.NET.${scase}.H.N${res.id}`,
      detail: fill(T.kpi_head_detail, { id: res.id }) },
    low ? { label: T.kpi_min, value: m2(low.pressure_m[scase]), unit: "m", step: pStep(low), ok: !m.bad(low),
      detail: fill(T.kpi_node, { id: low.id }) } : null,
    high ? { label: T.kpi_max, value: m2(high.pressure_m[scase]), unit: "m", step: pStep(high), ok: !m.bad(high),
      detail: fill(T.kpi_node, { id: high.id }) } : null,
    { label: T.kpi_length, value: number(length, 0), unit: "m", detail: fill(T.kpi_length_detail, { pipes: d.pipes.length, nodes: d.nodes.length }) },
    { label: T.kpi_checks, value: `${d.meta.checks_ok}/${total}`, unit: "", ok: d.meta.checks_ko === 0, detail: T.kpi_checks_detail },
  ].filter(Boolean);
}

/** Pixel places of the nodes for a drawing `width` px wide. */
function places(d, width) {
  const span = width - PAD.left - PAD.right - BOX.w;
  return new Map(d.nodes.map((n) => [n.id, { x: PAD.left + BOX.w / 2 + n.layout.x * span, y: PAD.top + BOX.h / 2 + n.layout.row * ROW }]));
}

function pipeShape(d, m, at, p) {
  const { T, scase } = m;
  const a = at.get(p.layout.upstream);
  const b = at.get(p.layout.downstream);
  const straight = Math.abs(a.y - b.y) < 1;
  const bend = straight ? a.x : a.x + KICK;
  const path = straight ? `M${a.x} ${a.y}H${b.x}` : `M${a.x} ${a.y}L${bend} ${b.y}H${b.x}`;
  const width = Math.max(2, p.de_mm * d.meta.display.line_width_px_per_mm_de);
  const mid = ((straight ? a.x : bend) + b.x) / 2; // label above the boxes: it may be wider than the gap
  const tip = fill(T.pipe_tip, { id: p.id, up: p.layout.upstream, down: p.layout.downstream, l: number(p.length_m, 0),
    de: p.de_mm ?? "–", pn: p.pn, q: number(p.flow_l_s[scase], 2), v: number(p.velocity_m_s[scase], 2), dh: m2(p.headloss_m[scase]) });
  return html`<g class="pipe-item" role="button" tabindex="0" data-pipe="${p.id}" aria-label="${tip}">
    <title>${tip}</title>
    <path class="pipe" style="${m.shade(m.vClass(p.velocity_m_s[scase]))}" d="${path}" stroke-width="${width.toFixed(1)}"/>
    <path class="hit" d="${path}"/>
    <text class="pipe-label" x="${mid}" y="${b.y - BOX.h / 2 - 8}">${fill(T.pipe_label, { l: number(p.length_m, 0) })}</text>
  </g>`;
}

function nodeShape(d, m, at, n) {
  const { T, scase } = m;
  const { x, y } = at.get(n.id);
  const kind = n.type === "reservoir" ? "reservoir" : m.demand(n) ? "demand" : "none";
  const value = n.type === "reservoir" ? n.hgl_m[scase] : n.pressure_m[scase];
  const tip = fill(T.node_tip, { id: n.id, z: m2(n.elevation_m), h: m2(n.hgl_m[scase]), p: m2(n.pressure_m[scase]),
    q: number(n.demand_l_s[scase], 3) });
  const [left, top] = [x - BOX.w / 2, y - BOX.h / 2];
  return html`<g class="node-item ${kind} ${m.bad(n) ? "bad" : ""}" role="button" tabindex="0" data-node="${n.id}" aria-label="${tip}">
    <title>${tip}</title>
    <rect class="node-box" x="${left}" y="${top}" width="${BOX.w}" height="${BOX.h}" rx="4"/>
    <rect class="node-badge" x="${left + 2}" y="${y}" width="${BOX.w - 4}" height="${BOX.h / 2 - 2}" rx="3"/>
    <text class="node-id" x="${x}" y="${top + BOX.h / 4 + 0.5}">${fill(n.type === "reservoir" ? T.reservoir_box : T.node_box, { id: n.id })}</text>
    <text class="node-p" x="${x}" y="${y + BOX.h / 4 - 0.5}">${m2(value)} m</text>
  </g>`;
}

function drawing(d, m, width) {
  const at = places(d, width);
  const height = PAD.top + PAD.bottom + BOX.h + (d.meta.layout_rows - 1) * ROW;
  const label = fill(m.T.schema_label, { project: d.meta.project, case: m.T.cases[m.scase].toLowerCase() });
  return html`<svg class="aep-schema" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="group" aria-label="${label}">
    ${d.pipes.map((p) => pipeShape(d, m, at, p))}
    ${d.nodes.map((n) => nodeShape(d, m, at, n))}
  </svg>`;
}

function legends(d, m) {
  const { T, limits } = m;
  const b = d.meta.display.velocity_classes_m_s.map((x) => number(x));
  const classes = [fill(T.below, { b: b[0] }), ...b.slice(1).map((x, i) => fill(T.between, { a: b[i], b: x })), fill(T.above, { a: b.at(-1) })];
  const des = [...new Set(d.pipes.map((p) => p.de_mm).filter((x) => x !== null))].sort((x, y) => x - y);
  const rules = [limits.min_m !== null ? fill(T.bad_min, { min: number(limits.min_m) }) : null,
    limits.max_m !== null ? fill(T.bad_max, { max: number(limits.max_m) }) : null].filter(Boolean);
  return html`<div class="aep-legends">
    <div><p class="label">${T.legend_nodes}</p><ul class="legend">
      <li><i class="n-reservoir"></i>${T.reservoir}</li><li><i class="n-demand"></i>${T.demand}</li><li><i class="n-none"></i>${T.no_demand}</li>
      ${rules.map((r) => html`<li><i class="n-bad"></i>${r}</li>`)}</ul></div>
    <div><p class="label">${T.legend_velocity}</p><ul class="legend">${classes.map((c, i) => html`<li><i class="line velocity" style="${m.shade(i)}"></i>${c}</li>`)}</ul></div>
    <div><p class="label">${T.legend_de}</p><ul class="legend">${des.map((de) => html`<li><svg class="de-sample" width="28" height="12" aria-hidden="true">
      <line x1="0" x2="28" y1="6" y2="6" stroke-width="${Math.max(2, de * d.meta.display.line_width_px_per_mm_de).toFixed(1)}"/></svg>${de}</li>`)}</ul></div>
  </div>`;
}

/** Steps of a node or a pipe, for the case shown (the DE / PN of a pipe belong to no case). */
export function inspect(d, m, target) {
  const { T, scase } = m;
  const node = target.dataset.node;
  const item = node ? m.nodes.get(node) : d.pipes.find((p) => p.id === target.dataset.pipe);
  const ids = m.ofCase(item.steps);
  openSteps({ title: fill(node ? T.steps_node : T.steps_pipe, { id: item.id }), open: T.open_step,
    subtitle: fill(T.steps_count, { n: ids.length, case: T.cases[scase].toLowerCase() }), ids }, target);
}

/** Narrowest drawing in which the shortest pipe still leaves GAP px between its two boxes (else: scroll). */
function minWidth(d) {
  const x = new Map(d.nodes.map((n) => [n.id, n.layout.x]));
  const share = Math.min(...d.pipes.map((p) => x.get(p.layout.downstream) - x.get(p.layout.upstream)));
  return Math.ceil(PAD.left + PAD.right + BOX.w + (BOX.w + GAP) / share);
}

function render(main, d) {
  const T = d.meta.labels;
  let scase = state.etudeCase ?? T.default_case;
  main.querySelector(".lead").textContent = T.lead;
  const body = main.querySelector(".aep-body");
  body.innerHTML = html`
    <div class="card aep-bar">
      <span class="label">${T.case_label}</span>
      ${segmented("aep-case", T.case_label, T.cases, scase)}
      <p class="hint aep-case-title"></p>
    </div>
    <ul class="kpis aep-kpis"></ul>
    <section class="card" aria-labelledby="aep-schema-title">
      <h2 id="aep-schema-title">${T.title}</h2>
      <p class="hint">${T.hint} ${T.rows_note}</p>
      <div class="aep-box"></div>
      <div class="aep-legend-box"></div>
      <p class="hint">${fill(T.exponent, { n: number(d.meta.hw_exponent), k: number(d.meta.hw_k) })}</p>
    </section>
    <p class="hint aep-source">${T.source} : ${d.meta.source}</p>`;
  const box = body.querySelector(".aep-box");
  let width = 0;
  const least = minWidth(d);
  const draw = () => {
    const m = model(d, scase);
    width = Math.max(least, box.clientWidth);
    body.querySelector(".aep-case-title").textContent = d.meta.case_titles[scase];
    body.querySelector(".aep-kpis").innerHTML = html`${kpis(d, m).map(kpiCard)}`;
    box.innerHTML = drawing(d, m, width);
    body.querySelector(".aep-legend-box").innerHTML = legends(d, m);
  };
  body.querySelector(".aep-bar").addEventListener("change", (event) => {
    scase = event.target.value;
    state.etudeCase = scase;
    draw();
  });
  const pick = (event) => {
    const target = event.target.closest("[data-node], [data-pipe]");
    if (!target) return;
    if (event.type === "keydown") {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
    }
    inspect(d, model(d, scase), target);
  };
  box.addEventListener("click", pick);
  box.addEventListener("keydown", pick);
  const resized = new ResizeObserver(() => {
    if (Math.max(least, box.clientWidth) !== width) draw();
  });
  draw();
  resized.observe(box);
  return () => resized.disconnect();
}

export function mount(main, route) {
  let alive = true;
  let leave = null;
  main.innerHTML = html`<h1 tabindex="-1">${route.name}</h1><p class="lead"></p>
    <div class="aep-body"><p class="hint loading" role="status">…</p></div>`;
  const ready = state.etude?.meta.project === route.etude ? Promise.resolve(state.etude)
    : getEtudeNetwork(route.etude).then((d) => {
      setEtude(d);
      return d;
    });
  ready.then((d) => {
    if (alive) leave = render(main, d);
  }).catch((error) => {
    if (!alive) return;
    if (!error.messages) console.error(error);
    main.querySelector(".aep-body").innerHTML = html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((x) => html`<p>${x}</p>`)}</div>`;
  });
  return () => {
    alive = false;
    leave?.();
  };
}
