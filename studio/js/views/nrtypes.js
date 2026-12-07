// Nouveau réservoir, Types possibles (spec_M12 §0 step 4): the four types, feasible or not on this site, and those
// retained for the optimiser (results.json projet.types_faisables / types_retenus). The reasons are the verdict steps
// M12.TYPE.<type>.verdict written by the engine; the other steps of the type open from its card.

import { html } from "../format.js";
import { footer, reservoirView, shown, stepsOf } from "./nrstudy.js";

function card(d, T, type) {
  const p = d.results.projet;
  const kind = p.types_retenus.includes(type) ? "retained" : p.types_faisables.includes(type) ? "feasible" : "not_feasible";
  const badge = { retained: "ok", feasible: "warning", not_feasible: "error" }[kind];
  const verdict = d.steps[`M12.TYPE.${type}.verdict`];
  const others = stepsOf(d, [`M12.TYPE.${type}.`, `M12.LEV.marge.${type}`, `M12.LEV.Cr_dispo.${type}`]).filter((s) => s !== verdict);
  return html`<li class="card nr-type ${kind}">
    <div class="title-row"><h2>${d.meta.types[type] ?? type}</h2><span class="badge ${badge}">${T[kind]}</span></div>
    ${verdict ? html`<p><button type="button" class="link" data-step-id="${verdict.id}">${String(verdict.value)}</button></p>` : ""}
    <dl>${others.map((s) => html`<div><dt>${s.title}</dt><dd><button type="button" class="value" data-step-id="${s.id}">${shown(s)}</button></dd></div>`)}</dl>
  </li>`;
}

function draw(body, d, T) {
  const level = d.steps[`M12.LEV.categorie`];
  body.innerHTML = html`
    ${level ? html`<p class="verdict"><strong>${T.level} :</strong> <button type="button" class="link" data-step-id="${level.id}">${String(level.value)}</button></p>` : ""}
    <ul class="nr-types">${Object.keys(d.meta.types).map((t) => card(d, T, t))}</ul>
    ${footer(d)}`;
}

export const { mount } = reservoirView("types", draw);
