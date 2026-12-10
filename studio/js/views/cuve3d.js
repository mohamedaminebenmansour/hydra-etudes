// Cuve rectangulaire 3D (reservoir plan R4-R5): the demo rectangular tank, its valve chamber and its access items,
// drawn from the engine results (GET /api/cuve-rect/demo, viz/tank3d.js). A click on a part lists the steps that
// size it (each opens in the inspector) and its checks. The 24 h water level is played from the M11 hourly
// balance, with its source written beside the slider.

import { getCuveRect } from "../api.js";
import { html, number } from "../format.js";
import { setCuve } from "../state.js";
import { mountTank } from "../viz/tank3d.js";
import { kpiCard } from "./parts.js";

let cache = null;

function partPanel(d, part, T) {
  if (!part) return html`<p class="hint">${T.pick}</p>`;
  const checks = Object.values(d.steps).filter((s) => s.check && part.checks.some((p) => s.id.startsWith(p)));
  const ok = checks.filter((s) => s.check.ok).length;
  return html`<h3>${part.label}</h3>
    ${part.note ? html`<p class="hint">${part.note}</p>` : ""}
    <p>${T.sizes_from}</p>
    <ul class="tank-sources">${part.sources.map((id) => html`<li><button type="button" class="link" data-step-id="${id}">${d.steps[id]?.title ?? id}</button>
      <span class="mono">${id}</span></li>`)}</ul>
    ${checks.length ? html`<p>${T.checks} : ${ok} / ${checks.length}</p>
      <ul class="tank-checks">${checks.map((s) => html`<li class="${s.check.ok ? "ok" : "error"}">
        <button type="button" class="link" data-step-id="${s.id}">${s.title}</button></li>`)}</ul>` : ""}`;
}

export function mount(main, route) {
  let view = null;
  let alive = true;
  main.innerHTML = html`<div class="title-row"><h1 tabindex="-1">${route.title ?? route.name}</h1>
      <span class="badge warning">PROTOTYPE</span></div>
    <div class="cuve-body"><p class="hint loading" role="status">…</p></div>`;
  const body = main.querySelector(".cuve-body");
  (cache ? Promise.resolve(cache) : getCuveRect()).then((d) => {
    if (!alive) return;
    cache = d;
    setCuve(d);
    const T = d.meta.texts;
    const s = d.summary;
    const k = s.kpi_steps;
    body.innerHTML = html`<p class="lead">${T.lead}</p>
      <ul class="kpis aep-kpis">${[
        { label: T.kpi_volume, value: number(s.volume_m3, 0), unit: "m³", step: k.volume, detail: `H ${number(s.H_m, 2)} m` },
        { label: T.kpi_steel, value: number(s.steel_kg, 0), unit: "kg", step: k.steel, detail: `K0 ${number(s.K0, 2)}` },
        { label: T.kpi_settle, value: number(s.settlement_mm, 1), unit: "mm", step: k.settlement, detail: "" },
        { label: T.kpi_chamber, value: `${number(s.chamber.L_m, 2)} × ${number(s.chamber.W_m, 2)}`, unit: "m", step: k.chamber, detail: `H ${number(s.chamber.H_m, 2)} m` },
        { label: T.kpi_leak, value: number(s.leak_test.loss_allowed_l_day, 0), unit: "L/j", step: k.leak, detail: `${number(s.leak_test.drop_allowed_mm_day, 2)} mm/j` },
      ].map(kpiCard)}</ul>
      ${d.meta.missing_sources.length ? html`<div class="errors" role="alert">${T.missing.replace("{ids}", d.meta.missing_sources.join(", "))}</div>` : ""}
      <div class="nr-chosen">
        <section class="card tower tank-3d"></section>
        <section class="card tank-part" aria-live="polite"><h2>${T.part}</h2><div class="tank-part-body">${partPanel(d, null, T)}</div></section>
      </div>
      <p class="tank-ifc"><a class="button" href="/api/cuve-rect/demo.ifc" download>${T.ifc}</a> <span class="hint">${T.ifc_hint}</span></p>
      <p class="hint">${T.prototype}</p>`;
    const panel = body.querySelector(".tank-part-body");
    view = mountTank(body.querySelector(".tank-3d"), d.scene, T, {
      onSelect: (part) => { panel.innerHTML = partPanel(d, part, T); },
    });
  }).catch((error) => {
    body.innerHTML = html`<div class="errors" role="alert"><p>${String(error.messages ?? error)}</p></div>`;
  });
  return () => {
    alive = false;
    view?.stop();
  };
}
