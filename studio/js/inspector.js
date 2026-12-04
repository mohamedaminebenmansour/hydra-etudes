// Right drawer "D'où vient ce chiffre ?": any element with data-step-id opens it.
// Each input of a step opens the step that produced it (links computed by serialize.py).

import { badge, html, number, quantity as rounded } from "./format.js";
import { moduleName, moduleOf, onStudy, state } from "./state.js";
import { renderFormulas } from "./viz/formulas.js";

const PROJECT = "project:";
const drawer = document.getElementById("inspector");
let history = []; // entries {step} or {step, input}
let opener = null;

export function initInspector() {
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-step-id]");
    if (!target || !state.steps.has(target.dataset.stepId)) return;
    if (drawer.contains(target)) history.push({ step: target.dataset.stepId, input: target.dataset.openInput });
    else {
      opener = target;
      history = [{ step: target.dataset.stepId, highlight: target.dataset.input }];
    }
    show();
  });
  drawer.addEventListener("click", (event) => {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "close") close();
    if (action === "back") {
      history.pop();
      show();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !drawer.hidden) close();
  });
  onStudy(() => { // the steps of the former study are gone
    opener = null;
    close();
  });
}

function close() {
  if (drawer.hidden) return;
  drawer.hidden = true;
  document.body.classList.remove("inspecting");
  const id = history[0]?.step;
  history = [];
  // the view may have been drawn again since: look for the same number
  const back = opener?.isConnected ? opener : document.querySelector(`main [data-step-id="${CSS.escape(id ?? "")}"]`);
  (back?.matches("button") ? back : back?.querySelector("button"))?.focus();
}

function show() {
  const entry = history.at(-1);
  const step = state.steps.get(entry.step);
  drawer.innerHTML = html`
    <header class="drawer-head">
      <p class="drawer-kicker">D'où vient ce chiffre ?</p>
      ${history.length > 1 ? html`<button type="button" class="ghost" data-action="back">Retour</button>` : ""}
      <button type="button" class="ghost" data-action="close">Fermer</button>
    </header>
    <div class="drawer-body">${entry.input ? inputBody(step, entry.input) : stepBody(step, entry.highlight)}</div>`;
  drawer.hidden = false;
  document.body.classList.add("inspecting");
  drawer.scrollTop = 0;
  drawer.querySelector("h2").focus({ preventScroll: true });
  renderFormulas(drawer);
}

const title = (step) => (step.title_fr ? html`${step.title_fr}` : html`<span lang="en">${step.title}</span>`);

const formula = (label, text) => html`
  <h3>${label}</h3>
  <div class="formula" tabindex="0" role="group" aria-label="${label} : ${text}"><span data-formula="${text}"></span></div>`;

function stepBody(step, highlight) {
  const french = moduleOf(step.id) === "M10"; // the other modules write their notes in English
  const converted = quantity(step.value, step.unit, step);
  const raw = `${number(step.value)} ${step.unit}`;
  const isText = typeof step.value === "string"; // the value repeats the sentence of the formula
  const cm2 = converted.includes("cm²");
  return html`
    <h2 tabindex="-1">${title(step)}</h2>
    <p class="step-id">${step.id} · ${moduleName(moduleOf(step.id))}${step.section ? ` · note § ${step.section}` : ""}</p>
    ${isText ? "" : html`<p class="result">${converted}</p>`}
    ${cm2 ? html`<p class="hint">soit ${raw.replace("m2", "m²")} dans le calcul</p>` : ""}
    ${step.check ? checkBody(step.check, step) : ""}
    ${formula("Formule", step.formula)}
    ${!step.substituted || step.substituted === step.formula ? "" : formula("Avec les valeurs", step.substituted)}
    ${inputsBody(step, highlight)}
    <h3>Référence</h3><p>${step.reference}</p>
    ${step.note ? html`<h3>Note</h3><p lang="${french ? "fr" : "en"}">${step.note}</p>` : ""}`;
}

const checkBody = (c, step) => html`
  <div class="check ${c.ok ? "ok" : "error"}">
    ${badge(c.ok)}
    ${c.lhs === null || c.rhs === null ? "" : html`
      <span class="mono">${quantity(c.lhs, c.unit, step)} pour une limite de ${quantity(c.rhs, c.unit, step)}</span>`}
    ${c.margin_pct === null ? "" : html`<span>Marge ${number(c.margin_pct, 1)} %</span>`}
  </div>`;

function inputsBody(step, highlight) {
  const inputs = Object.entries(step.inputs);
  if (!inputs.length) return "";
  return html`
    <h3>Valeurs utilisées</h3>
    <ul class="inputs">${inputs.map(([symbol, value]) => {
      const link = step.links[symbol];
      const source = state.steps.get(link);
      const open = source ? html`data-step-id="${link}"` : html`data-step-id="${step.id}" data-open-input="${symbol}"`;
      const from = source ? title(source) : link ? state.form.fields[link.slice(PROJECT.length)] : "Valeur d'entrée";
      return html`
        <li><button type="button" class="${symbol === highlight ? "highlight" : ""}" ${open}>
          <span data-symbol="${symbol}"></span>
          <span class="mono">${inputNumber(value, step)}</span>
          <span class="from">${from}</span>
        </button></li>`;
    })}</ul>`;
}

/** Levels and pressures of a pipe profile: to the centimetre, as on the drawings. */
const quantity = (value, unit, step) =>
  (moduleOf(step.id) === "M10" && unit === "m" && typeof value === "number" ? `${number(value, 2)} m` : rounded(value, unit));

const inputNumber = (x, step) => number(x, moduleOf(step.id) === "M10" && Math.abs(x) >= 100 ? 2 : null);

/** A value that no other step produces: project data, or coefficient of the configuration. */
function inputBody(step, symbol) {
  const link = step.links[symbol];
  const field = link?.startsWith(PROJECT) ? state.form.fields[link.slice(PROJECT.length)] : null;
  return html`
    <h2 tabindex="-1">${field ?? html`Valeur d'entrée <span data-symbol="${symbol}"></span>`}</h2>
    <p class="result">${inputNumber(step.inputs[symbol], step)}</p>
    ${field
      ? html`<p>Donnée saisie dans le projet. <a href="#/projet">Modifier les données</a></p>`
      : html`<p>Aucune étape de calcul n'est liée à cette valeur. C'est par exemple un coefficient, une hypothèse,
          une dimension choisie ou un total. Voir la référence de l'étape qui l'utilise.</p>`}
    <h3>Utilisée dans</h3><p>${title(step)} <span class="step-id">${step.id}</span></p>
    <h3>Référence de l'étape</h3><p>${step.reference}</p>`;
}
