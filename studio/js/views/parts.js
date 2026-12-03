// Pieces shared by the views: verdict line, key numbers, clickable values, checks of one module.

import { html } from "../format.js";
import { state } from "../state.js";
import { checksTable, orderedRows } from "./checks.js";

const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;

export const verdict = (ok, ko) => html`
  <p class="verdict ${ko ? "error" : "ok"}">
    <strong>${ko ? `✘ ${plural(ko, "vérification non conforme", "vérifications non conformes")} sur ${ok + ko}` : `✔ ${plural(ok, "vérification conforme", "vérifications conformes")} sur ${ok}`}</strong>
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
  if (!m.checks_ok && !m.checks_ko) return html`<p class="verdict">Aucune vérification dans ce module pour ce projet.</p>`;
  return verdict(m.checks_ok, m.checks_ko);
}

export const checksCard = () => html`
  <h2 class="section">Vérifications de ce module</h2><div class="card table-box checks-box"></div>`;

export function fillChecks(main, id) {
  const rows = orderedRows().filter((r) => r.module === id);
  const box = main.querySelector(".checks-box");
  if (rows.length) checksTable(box, () => rows);
  else box.innerHTML = `<p class="empty">Aucune vérification dans ce module pour ce projet.</p>`;
}

/**
 * Shapes, labels and rows of `root` with the same data-element are highlighted together, with the mouse
 * or the keyboard. `onSelect(name)` follows; returns the function that selects an element from outside.
 */
export function linkElements(root, onSelect) {
  let current = null;
  const select = (name) => {
    if (name === current) return;
    current = name;
    root.querySelectorAll("[data-element]").forEach((e) => e.classList.toggle("selected", e.dataset.element === name));
    onSelect?.(name);
  };
  const follow = (event) => {
    if (event.target.tagName === "CANVAS") return; // the 3D view answers for itself
    select(event.target.closest?.("[data-element]")?.dataset.element ?? null);
  };
  root.addEventListener("pointerover", follow);
  root.addEventListener("focusin", follow);
  root.addEventListener("pointerleave", () => select(null));
  return select;
}
