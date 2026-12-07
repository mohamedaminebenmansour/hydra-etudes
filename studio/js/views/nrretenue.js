// Nouveau réservoir, Variante retenue (spec_M12 §4): the variant ranked first, in 3D (viz/reservoir3d.js, turning),
// its elements listed beside; a click on an element (3D or list) shows its checks from the trace (prefixes of
// ui_fr.yaml reservoir.elements, given by the server as element.checks). Every value opens its calculation.

import { html, number } from "../format.js";
import { mountReservoir } from "../viz/reservoir3d.js";
import { kpiCard } from "./parts.js";
import { checksList, fill, footer, money, reservoirView, typeName } from "./nrstudy.js";

let chosen = null; // element shown, kept between two visits

function draw(body, d, T) {
  const best = d.results.finalistes[0];
  if (!best || !d.elements.length) {
    body.innerHTML = html`<p class="card empty">${T.none}</p>${footer(d)}`;
    return null;
  }
  const assigned = new Set(d.elements.flatMap((e) => e.checks));
  const others = Object.values(d.steps).filter((s) => s.check && !assigned.has(s.id) && /^M[1-6]\./.test(s.id)).map((s) => s.id);
  const g = d.geometry;
  body.innerHTML = html`
    <ul class="kpis aep-kpis">${[
      { label: T.kpi_type, value: typeName(d, best.type), unit: "", detail: best.variante },
      { label: T.kpi_cost, value: number(best.cout_global, 0), unit: d.results.devise, detail: money(d, best.premier_etablissement) },
      { label: T.kpi_D, value: number(g.D, 2), unit: "m", step: `M2.GEO.D`, detail: `Hw ${number(g.Hw, 2)} m` },
      { label: T.kpi_H, value: number(g.H, 2), unit: "m", step: `M2.GEO.H`, detail: "" },
    ].map(kpiCard)}</ul>
    <div class="nr-chosen">
      <section class="card tower nr-3d"></section>
      <section class="card nr-elements"><h2>${T.elements}</h2>
        <ul class="nr-element-list">${d.elements.map((e) => html`<li><button type="button" class="ghost" data-element="${e.name}"
          aria-pressed="false">${e.label} <span class="count">${e.checks.length}</span></button></li>`)}</ul>
        <div class="nr-element-checks" aria-live="polite"></div></section>
    </div>
    ${others.length ? html`<section class="card"><h2>${T.others}</h2>${checksList(d, others)}</section>` : ""}
    ${footer(d)}`;
  const box = body.querySelector(".nr-element-checks");
  const select = (name) => {
    const e = d.elements.find((x) => x.name === name);
    chosen = e ? name : null;
    body.querySelectorAll("[data-element]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.element === chosen)));
    view.highlight(chosen);
    box.innerHTML = e ? html`<h3>${fill(T.element_checks, { name: e.label })}</h3>
      <p class="hint">${e.steps.map((id) => html`<button type="button" class="link" data-step-id="${id}">${id}</button> `)}</p>
      ${checksList(d, e.checks.length ? e.checks : ["\u0000"])}` : html`<p class="hint">${T.pick}</p>`;
  };
  const view = mountReservoir(body.querySelector(".nr-3d"), d, T, {
    onSelect: select, aria: fill(T.aria, { type: typeName(d, best.type), D: number(g.D, 2) }),
  });
  body.querySelector(".nr-element-list").addEventListener("click", (event) => {
    const b = event.target.closest("[data-element]");
    if (b) select(b.dataset.element);
  });
  select(chosen);
  return () => view.stop();
}

export const { mount } = reservoirView("retenue", draw);
