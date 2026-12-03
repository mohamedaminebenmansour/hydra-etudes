// Pieces shared by the views: verdict line, key numbers, clickable values, checks of one module.

import { html } from "../format.js";
import { state } from "../state.js";
import { checksTable, orderedRows } from "./checks.js";

export const verdict = (ok, ko) => html`
  <p class="verdict ${ko ? "error" : "ok"}">
    <strong>${ko ? `✘ ${ko} vérifications non conformes sur ${ok + ko}` : `✔ ${ok} vérifications conformes sur ${ok}`}</strong>
    <a href="#/verifications">Voir toutes les vérifications</a>
  </p>`;

/** Key number. `step` opens the calculation, `input` = the symbol shown when it is not its result. */
export const kpiCard = (k) => html`
  <li class="card kpi ${k.ok === false ? "error" : ""}">
    <p class="label">${k.label}</p>
    <button type="button" class="value" data-step-id="${k.step}" ${k.input ? html`data-input="${k.input}"` : ""}
      aria-label="${k.label} : ${k.value} ${k.unit}, voir le calcul">${k.value}<small> ${k.unit}</small></button>
    <p class="detail">${k.ok === false ? html`<strong>✘ Non conforme.</strong> ` : ""}${k.detail}</p>
  </li>`;

/** Number that opens its calculation. `name` is read out by screen readers. */
export const value = (text, step, name, input = null) => html`
  <button type="button" class="value" data-step-id="${step}" ${input ? html`data-input="${input}"` : ""}
    aria-label="${name} : ${text}, voir le calcul">${text}</button>`;

/** Verdict of the engine module `id`. */
export function moduleVerdict(id) {
  const m = state.study.modules.find((x) => x.id === id);
  return verdict(m.checks_ok, m.checks_ko);
}

export const checksCard = () => html`
  <h2 class="section">Vérifications de ce module</h2><div class="card table-box checks-box"></div>`;

export function fillChecks(main, id) {
  const rows = orderedRows().filter((r) => r.module === id);
  checksTable(main.querySelector(".checks-box"), () => rows);
}
