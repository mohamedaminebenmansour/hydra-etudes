// Nouveau réservoir, Risques & durabilité (spec_M12 §1.3): the durability checks of the chosen variant (M12.DUR.*),
// the rules applied without calculation (the same list as the review sheet, assistant.review risques_regles), and why
// the other variants were rejected (results.json rejets_par_motif, verifications_en_echec).

import { html, number } from "../format.js";
import { checksList, footer, reservoirView } from "./nrstudy.js";

const title = (d, id) => d.steps[id]?.title_fr ?? d.steps[id]?.title ?? id;

const counts = (d, T, rows) => html`<div class="table-box"><table class="aep-table">
  <thead><tr><th scope="col">${T.col_reason}</th><th scope="col" class="num">${T.col_count}</th></tr></thead>
  <tbody>${Object.entries(rows).sort((a, b) => b[1] - a[1]).map(([id, n]) => html`<tr>
    <td>${d.steps[id] ? html`<button type="button" class="link" data-step-id="${id}">${title(d, id)}</button>` : title(d, id)}
      <span class="hint mono">${id}</span></td><td class="num mono">${number(n)}</td></tr>`)}</tbody></table></div>`;

function draw(body, d, T) {
  const rules = d.review.risques_regles;
  body.innerHTML = html`
    <section class="card"><h2>${T.checks}</h2>${checksList(d, d.meta.step_groups.durability)}</section>
    <section class="card"><h2>${T.rules}</h2><ul class="nr-rules">${rules.map((r) => html`<li>
      <button type="button" class="link" data-step-id="${r.id}">${r.titre}</button>${r.note ? html`<p class="hint">${r.note}</p>` : ""}</li>`)}</ul></section>
    <div class="nr-two">
      <section class="card"><h2>${T.rejects}</h2>${counts(d, T, d.results.rejets_par_motif)}</section>
      <section class="card"><h2>${T.failing}</h2>${counts(d, T, d.results.verifications_en_echec)}</section>
    </div>
    ${footer(d)}`;
}

export const { mount } = reservoirView("risques", draw);
