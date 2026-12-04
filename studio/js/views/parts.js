// Pieces shared by the views: verdict line, key numbers, clickable values, checks of one module.

import { html, number } from "../format.js";
import { state } from "../state.js";
import { checksTable, orderedRows } from "./checks.js";

const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;

export const verdict = (ok, ko) => html`
  <p class="verdict ${ko ? "error" : "ok"}">
    <strong>${ko ? `✘ ${plural(ko, "vérification non conforme", "vérifications non conformes")} sur ${ok + ko}` : `✔ ${plural(ok, "vérification conforme", "vérifications conformes")} sur ${ok}`}</strong>
    <a href="#/verifications">Voir toutes les vérifications</a>
  </p>`;

/** Warning when the design loop stopped before the end: the dimensions are not the final ones. */
export const convergenceNote = () => (state.study.design_loop.converged ? "" : html`
  <p class="verdict warning">Le dimensionnement n'a pas convergé : les dimensions, les quantités et le coût affichés ne sont pas définitifs.</p>`);

/** Key number. `step` opens the calculation (none: plain text), `input` = the symbol shown when it is not its result. */
export const kpiCard = (k) => html`
  <li class="card kpi ${k.ok === false ? "error" : ""}">
    <p class="label">${k.label}</p>
    ${k.step ? html`<button type="button" class="value" data-step-id="${k.step}" ${k.input ? html`data-input="${k.input}"` : ""}
      aria-label="${k.label} : ${k.value} ${k.unit}, voir le calcul">${k.value}<small> ${k.unit}</small></button>`
      : html`<p class="value mono">${k.value}<small> ${k.unit}</small></p>`}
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

/* Load combinations --------------------------------------------------------------------------- */

export const CASES = { EMPTY: "Cuve vide", FULL: "Cuve pleine" };
const COMBINATION_TYPES = { ELS: "Service (ELS)", ELU: "Ultime (ELU)", ACC: "Séisme (ACC)" };

/** Coefficients of a combination, as used by the engine. */
export function factorsOf(c) {
  const { gG, gWa, gQ } = state.steps.get(`M3.COMB.${c.name}.${c.case}.N_sb`).inputs;
  const { gW, gE } = state.steps.get(`M3.COMB.${c.name}.${c.case}.V_sb`).inputs;
  return { gG, gWa, gQ, gW, gE };
}

/** "ACC2_FULL" -> "ACC2, cuve pleine"; also "ACC2 FULL", as the engine writes it in its lists. */
export function comboName(combo) {
  const [name, which] = combo.split(/[_ ]/);
  return `${name}, ${CASES[which].toLowerCase()}`;
}

/** Start of the step ids of a combination: idOf("ACC2_FULL") = "ACC2.FULL". */
export const idOf = (combo) => combo.replace("_", ".");

/** Choice of the combination shown by the whole view, with its coefficients. */
export const comboBar = () => html`
  <div class="card combo-bar">
    <label for="combo">Combinaison affichée</label>
    <select id="combo">${Object.entries(COMBINATION_TYPES).map(([type, label]) => {
      const rows = state.study.loads.combinations.filter((c) => c.type === type);
      return rows.length ? html`<optgroup label="${label}">${rows.map((c) => html`
        <option value="${c.combo}">${comboName(c.combo)}</option>`)}</optgroup>` : "";
    })}</select>
    <p class="hint" role="status"></p>
  </div>`;

/** Wire the bar: `show(combo)` is called now with `first`, then at every choice. Returns select(combo). */
export function linkComboBar(main, first, show) {
  const select = main.querySelector("#combo");
  const pick = (combo) => {
    select.value = combo;
    const c = state.study.loads.combinations.find((x) => x.combo === combo);
    const f = factorsOf(c);
    const parts = [["Poids", f.gG], ["eau", c.case === "FULL" ? f.gWa : 0], ["exploitation", f.gQ], ["vent", f.gW], ["séisme", f.gE]];
    main.querySelector(".combo-bar .hint").textContent = parts.filter(([, k]) => k)
      .map(([name, k]) => `${name} × ${number(k, 2)}`).join(" + ");
    show(combo);
  };
  select.addEventListener("change", () => pick(select.value));
  pick(first);
  return pick;
}

/* Gauges -------------------------------------------------------------------------------------- */

/** Bar from 0 to 1 with a mark at the limit: {label, at, limit, ok, body, detail}. */
export const gauge = (g) => html`
  <li class="limit-gauge ${g.ok ? "ok" : "error"}">
    <span>${g.label}</span><span class="mono">${g.body}</span>
    <span class="track"><span class="fill" style="width: ${100 * Math.min(g.at, 1)}%"></span><i style="left: ${100 * g.limit}%"></i></span>
    <span class="hint">${g.ok ? "✔" : "✘"} ${g.detail}</span>
  </li>`;

const FULL_SCALE = 1.25; // a gauge of the type "value <= limit" ends at 125 % of the limit

/** Gauge of a check "value <= limit", in % of the limit; `format` writes both values. */
export function checkGauge(label, id, format) {
  const { lhs, rhs, ok, margin_pct: margin } = state.steps.get(id).check;
  return gauge({ label, ok, at: lhs / rhs / FULL_SCALE, limit: 1 / FULL_SCALE, body: value(format(lhs), id, label),
    detail: `${number(100 - margin, 1)} % de la limite, ${format(rhs)}` });
}
