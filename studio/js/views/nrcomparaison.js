// Nouveau réservoir, Comparaison des 3 finalistes (spec_M12 §0 step 9): the finalists side by side (results.json
// finalistes), the demo design at the same prices (comparaison_demo), the cheapest compliant variant per type, and the
// paragraphs written by the integrated rules from the same values (assistant.explain, no model: the assistant panel
// asks the model only on a click).

import { html, number } from "../format.js";
import { fill, footer, money, pct, reservoirView, typeName } from "./nrstudy.js";

const ROWS = [ // [label key, value of a finalist]
  ["type", (d, r) => typeName(d, r.type)],
  ["rank", (d, r) => r.rang],
  ["first", (d, r) => money(d, r.premier_etablissement)],
  ["life", (d, r) => money(d, r.cout_global)],
  ["per_m3", (d, r) => `${number(r.cout_par_m3, 0)} ${d.results.devise}/m³`],
  ["margin", (d, r) => pct(r.marge_min_pct, 2)],
  ["margin_check", (d, r) => r.marge_min_verification],
  ["D", (d, r) => `${number(r.D_m, 2)} m`],
  ["Hw", (d, r) => `${number(r.Hw_m, 2)} m`],
  ["concrete", (d, r) => `${number(r.beton_m3, 1)} m³`],
  ["steel", (d, r) => `${number(r.acier_kg / 1000, 2)} t`],
];

const BEST = `M12.OPT.check_best_le_demo`; // check: chosen variant at most the cost of the demo design
const keys = (list, field) => [...new Set(list.flatMap((r) => Object.keys(r[field])))];

function draw(body, d, T) {
  const R = d.results;
  const F = R.finalistes;
  const demo = R.comparaison_demo;
  const cell = (v) => (v === undefined ? "–" : typeof v === "number" ? number(v) : String(v));
  const head = html`<thead><tr><th scope="col"></th>${F.map((_, i) => html`<th scope="col" class="num">${fill(T.finalist, { n: i + 1 })}</th>`)}</tr></thead>`;
  body.innerHTML = html`
    ${F.length ? html`<section class="card"><div class="table-box"><table class="aep-table nr-side">${head}
      <tbody>${ROWS.map(([k, f]) => html`<tr><th scope="row">${T.rows[k]}</th>${F.map((r) => html`<td class="num mono">${f(d, r)}</td>`)}</tr>`)}
        <tr><th scope="row" colspan="${F.length + 1}">${T.params}</th></tr>
        ${keys(F, "parametres").map((k) => html`<tr><th scope="row" class="mono">${k}</th>${F.map((r) => html`<td class="num mono">${cell(r.parametres[k])}</td>`)}</tr>`)}
        <tr><th scope="row" colspan="${F.length + 1}">${T.dims}</th></tr>
        ${keys(F, "dimensions_finales").map((k) => html`<tr><th scope="row" class="mono">${k}</th>${F.map((r) => html`<td class="num mono">${cell(r.dimensions_finales[k])}</td>`)}</tr>`)}
      </tbody></table></div></section>` : html`<p class="card empty">${d.meta.labels.retenue.none}</p>`}
    ${demo ? html`<section class="card"><h2>${T.demo}</h2>
      <p>${money(d, demo.first_cost)} · ${money(d, demo.lifecycle_cost)} —
        ${demo.demo_variant_compliant ? T.demo_ok : fill(T.demo_ko, { reason: d.steps[demo.demo_variant_reason]?.title ?? demo.demo_variant_reason })}</p>
      ${typeof demo.saving_pct === "number" ? html`<p class="verdict ok">${fill(T.saving, { pct: number(demo.saving_pct, 1) })}
        ${d.steps[BEST] ? html`<button type="button" class="link" data-step-id="${BEST}">${BEST}</button>` : ""}</p>` : ""}
    </section>` : ""}
    <section class="card"><h2>${T.cheapest}</h2><ul>${Object.entries(R.moins_chere_par_type).map(([t, r]) => html`<li>
      <strong>${typeName(d, t)}</strong> : ${r ? html`${money(d, r.cout_global)} (${T.rows.rank} ${r.rang})` : "–"}</li>`)}</ul></section>
    <section class="card nr-paragraphs"><h2>${T.paragraphs}</h2>${d.paragraphs.map((p) => html`<article>
      <h3>${p.title}</h3><p>${p.text}</p><p class="nr-by"><span class="badge engine">${p.answered_by}</span> <span class="hint">${p.label}</span></p></article>`)}</section>
    ${footer(d)}`;
}

export const { mount } = reservoirView("comparaison", draw);
