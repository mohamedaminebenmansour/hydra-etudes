// Projet: ProjectInput form, run, and replay of the pipeline with the measured times.

import { describe, runStudy } from "../api.js";
import { STATUS, duration, html, number, reducedMotion } from "../format.js";
import { setStudy, state } from "../state.js";

const REPLAY_MS = 2600; // length of the whole replay
const MIN_STEP_MS = 140; // a module of a few ms must still be seen
const TYPING_MS = 100; // one letter, in the presentation
const PAUSE_MS = 500; // before the overview opens

const FIELD_GROUPS = [
  ["Projet", ["project_name", "support_type"]],
  ["Besoins en eau", ["population", "dotation_l_per_day", "tank_volume_m3"]],
  ["Implantation", ["tower_height_m", "ground_level_m", "critical_user_level_m"]],
  ["Sol, vent et séisme", ["soil_q_adm_kpa", "soil_class", "wind_q_kpa", "seismic_ag_g"]],
];

let root = null; // element of the mounted view, null elsewhere
// phase: idle | computing | replay | done | error
const run = { phase: "idle", started: 0, modules: null, done: 0, errors: [] };

// text box: kept when another view is open
const ai = { text: "", busy: false, found: null, errors: [] };

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function mount(main) {
  root = main;
  main.innerHTML = html`
    <h1 tabindex="-1">Projet</h1>
    <p class="lead">Saisissez les données du château d'eau, puis lancez l'étude. Les valeurs proposées sont celles
      de la démonstration.</p>
    <div class="project-grid">
      <form id="project-form" class="card" novalidate>
        <div id="form-errors" class="errors" role="alert" hidden></div>
        ${FIELD_GROUPS.map(([legend, fields]) => html`
          <fieldset><legend>${legend}</legend><div class="fields">${fields.map(field)}</div></fieldset>`)}
        <div class="field description">
          <label for="description">Décrivez votre projet</label>
          <textarea id="description" rows="3" aria-describedby="description-hint" placeholder="${state.form.ai.example}">${ai.text}</textarea>
          <p id="description-hint" class="hint">${state.form.ai.hint}</p>
          <p class="hint">Lecture par : <strong>${state.form.ai.provider_label}</strong></p>
          ${state.form.ai.notice ? html`<p class="ai-warning">${state.form.ai.notice}</p>` : ""}
          <button type="button" data-ai="read">Lire le texte</button>
          <div id="description-result" aria-live="polite"></div>
        </div>
        <button type="submit" hidden></button><!-- lets the Enter key run the study -->
      </form>
      <section class="card" aria-labelledby="pipeline-title">
        <h2 id="pipeline-title">Déroulement du calcul</h2>
        <p id="run-state" role="status"></p>
        <div id="run-bar" class="run-bar" hidden></div>
        <ol id="pipeline" class="pipeline"></ol>
      </section>
    </div>`;
  const form = main.querySelector("form");
  form.addEventListener("input", () => { state.draft = read(form); });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submit();
  });
  form.querySelector("#description").addEventListener("input", (event) => {
    Object.assign(ai, { text: event.target.value, found: null, errors: [] }); // read before this change
    paintDescription();
  });
  form.querySelector(".description").addEventListener("click", (event) => {
    const action = event.target.closest("[data-ai]")?.dataset.ai;
    if (action === "read") readText();
    else if (action) answer(action);
  });
  paint();
  paintDescription();
  return () => { root = null; };
}

function field(name) {
  const { fields, support_types: supports, soil_classes: soils } = state.form;
  const value = state.draft[name];
  const id = `f-${name}`;
  const options = { support_type: Object.entries(supports), soil_class: soils.map((c) => [c, c]) }[name];
  const control = options
    ? html`<select id="${id}" name="${name}">${options.map(([v, label]) => html`
        <option value="${v}" ${v === value ? "selected" : ""} ${v === "columns" && v !== value ? "disabled" : ""}>${label}</option>`)}</select>`
    : name === "project_name"
      ? html`<input id="${id}" name="${name}" value="${value}" autocomplete="off">`
      : html`<input id="${id}" name="${name}" value="${value}" type="number" step="any" class="mono">`;
  return html`<div class="field ${name}"><label for="${id}">${fields[name]}</label>${control}</div>`;
}

/** Form -> ProjectInput. An empty number is sent as null: the engine explains what is wrong. */
function read(form) {
  const out = {};
  for (const [name, value] of new FormData(form)) {
    const isNumber = typeof state.form.project[name] === "number";
    out[name] = !isNumber ? value.trim() : value === "" ? null : Number(value);
  }
  return out;
}

async function readText() {
  Object.assign(ai, { busy: true, found: null, errors: [] });
  paintDescription();
  try {
    ai.found = await describe(ai.text);
  } catch (error) {
    if (!error.messages) throw error;
    ai.errors = error.messages;
  } finally {
    ai.busy = false;
    paintDescription();
  }
}

/** Answer of the user: "run" and "edit" write the values read in the form, "cancel" drops them. */
function answer(action) {
  const { project } = ai.found;
  ai.found = null;
  paintDescription();
  if (action === "cancel") {
    root.querySelector("#description").focus();
    return;
  }
  typing = null;
  state.draft = { ...project };
  root.querySelectorAll(".fields").forEach((box, i) => { box.innerHTML = html`${FIELD_GROUPS[i][1].map(field)}`; });
  if (action === "run") Promise.resolve(running).then(submit); // after a run in progress, which has other values
  else root.querySelector("#f-project_name").focus();
}

function paintDescription() {
  if (!root) return;
  root.querySelector("#description").readOnly = ai.busy;
  const button = root.querySelector("[data-ai=read]");
  button.disabled = ai.busy;
  button.textContent = ai.busy ? "Lecture en cours…" : "Lire le texte";
  const list = (title, rows) => rows.length ? html`
    <h3>${title}</h3>
    <dl>${rows.map((r) => html`<div><dt>${r.label}</dt><dd class="mono">${r.text}</dd></div>`)}</dl>` : "";
  root.querySelector("#description-result").innerHTML = html`
    ${ai.errors.length ? html`<div class="errors">${ai.errors.map((m) => html`<p>${m}</p>`)}</div>` : ""}
    ${ai.found ? html`
      <p class="ai-provider">Texte lu par : <strong>${ai.found.provider_label}</strong></p>
      ${ai.found.notice && ai.found.notice !== state.form.ai.notice ? html`<p class="ai-warning">${ai.found.notice}</p>` : ""}
      ${list("Lu dans le texte", ai.found.inputs.filter((r) => !r.assumed))}
      ${list("Hypothèses retenues (valeurs de démonstration)", ai.found.inputs.filter((r) => r.assumed))}
      ${ai.found.warnings.map((m) => html`<p class="ai-warning">${m}</p>`)}
      <p class="ai-actions">
        <button type="button" class="primary" data-ai="run">Confirmer et lancer l'étude</button>
        <button type="button" data-ai="edit">Modifier dans le formulaire</button>
        <button type="button" data-ai="cancel">Annuler</button>
      </p>` : ""}`;
}

let typing = null; // a new animation of the form ends the former one
let running = null; // a second call waits for the run in progress

/** Run the study with the values of the form; also resolved when it fails (see the messages of the form). */
export const submit = () => (running ??= compute().finally(() => { running = null; }));

/** Presentation: show the last run again, with its measured times. */
export const replayStudy = () => (running ??= (async () => {
  typing = null;
  Object.assign(run, { phase: "replay", modules: state.study.modules, done: 0, errors: [] });
  await replay();
  run.phase = "done";
  paint();
})().finally(() => { running = null; }));

/** Presentation: write the values of `project` in the form, letter by letter. The data does not change. */
export async function typeInputs(project) {
  const form = root.querySelector("form");
  const mine = {};
  typing = mine;
  const controls = Object.entries(project).map(([name, value]) => [form.elements[name], String(value)]);
  controls.forEach(([control, text]) => { control.value = text; });
  if (reducedMotion()) return;
  const typed = controls.filter(([control]) => control.matches("input"));
  typed.forEach(([control]) => { control.value = ""; });
  for (const [control, text] of typed) {
    control.classList.add("typing");
    for (let n = 1; n <= text.length && control.isConnected && typing === mine; n += 1) {
      if (/\d$|^[^\d.-]/.test(text.slice(0, n))) control.value = text.slice(0, n); // "0." is not a number yet
      await wait(TYPING_MS);
    }
    control.value = text;
    control.classList.remove("typing");
  }
}

async function compute() {
  typing = null;
  const button = document.getElementById("run");
  button.disabled = true;
  Object.assign(run, { phase: "computing", started: performance.now(), modules: null, done: 0, errors: [] });
  paint();
  const clock = setInterval(paintState, 100);
  try {
    const study = await runStudy(state.draft);
    clearInterval(clock);
    Object.assign(run, { phase: "replay", modules: study.modules });
    await replay();
    run.phase = "done";
    setStudy(study);
    paint();
    if (root) {
      if (!reducedMotion()) await wait(PAUSE_MS);
      if (root && !document.body.classList.contains("presenting")) location.hash = "#/ensemble";
    }
  } catch (error) {
    if (!error.messages) throw error;
    Object.assign(run, { phase: "error", errors: error.messages });
    paint();
  } finally {
    clearInterval(clock);
    button.disabled = false;
  }
}

/** The answer comes in one piece: the modules are shown again one after the other. */
async function replay() {
  const total = run.modules.reduce((t, m) => t + (m.run_time_ms ?? 0), 0);
  for (const m of run.modules) {
    if (!root || reducedMotion()) break; // another view is open, or no motion wanted: final state
    paint();
    await wait(Math.max(MIN_STEP_MS, ((m.run_time_ms ?? 0) / total) * REPLAY_MS));
    run.done += 1;
  }
  run.done = run.modules.length;
}

function paintState() {
  const text = root?.querySelector("#run-state");
  if (!text) return;
  text.textContent = {
    idle: "Le calcul n'est pas lancé.",
    computing: "Le moteur calcule l'étude.",
    replay: "Calcul terminé. Rejeu des modules ; les durées affichées sont mesurées par le moteur.",
    done: "Étude terminée. Les durées affichées sont mesurées par le moteur.",
    error: "L'étude n'a pas été calculée.",
  }[run.phase];
  if (run.phase === "computing") {
    // hidden from screen readers: it would be read out ten times per second
    text.insertAdjacentHTML("beforeend", String(html`
      <span class="mono" aria-hidden="true">${number((performance.now() - run.started) / 1000, 1)} s</span>`));
  }
}

function paint() {
  if (!root) return;
  paintState();
  root.querySelector("#run-bar").hidden = run.phase !== "computing";
  const errors = root.querySelector("#form-errors");
  errors.hidden = !run.errors.length;
  errors.innerHTML = html`${run.errors.map((m) => html`<p>${m}</p>`)}`;
  if (run.errors.length) errors.scrollIntoView({ block: "nearest" });
  const modules = run.modules ?? Object.entries(state.form.modules).map(([id, name]) => ({ id, name }));
  root.querySelector("#pipeline").innerHTML = html`${modules.map((m, i) => {
    const status = i < run.done ? m.status : run.phase === "replay" && i === run.done ? "running" : "pending";
    const finished = i < run.done;
    const checks = finished && m.checks_ok + m.checks_ko;
    return html`
      <li class="${status}">
        <span class="dot ${status}"></span>
        <span class="name">${m.name}</span>
        <span class="checks">${checks ? `${m.checks_ok}/${checks} vérif.` : ""}</span>
        <span class="status">${finished && status === "ok" ? "Terminé" : STATUS[status]}</span>
        <span class="time mono">${finished ? duration(m.run_time_ms) : ""}</span>
      </li>`;
  })}`;
}
