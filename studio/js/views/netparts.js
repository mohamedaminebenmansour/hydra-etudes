// Section Réseau: data of the profile on screen, choice of the profile, and pieces shared by its views.
// The profiles of the project are private: a clone without them shows the synthetic one and says so.

import { getNetwork, getNetworkGrid, getNetworkProfile } from "../api.js";
import { html, number } from "../format.js";
import { setNetwork, state } from "../state.js";
import { checksTable, toRow } from "./checks.js";

/** Loaded once: the list; then one profile, with its variants when a view needs them. */
export const net = { index: null, name: null, grid: null };

export async function loadIndex() {
  net.index ??= await getNetwork();
  net.name ??= net.index.default;
  return net.index;
}

export async function loadProfile(name = net.name) {
  if (state.network?.name !== name) {
    const data = await getNetworkProfile(name);
    if (net.name !== name) return state.network; // another profile was chosen since
    net.grid = null;
    setNetwork(data);
  }
  return state.network;
}

export async function loadGrid(name = net.name) {
  if (!net.grid) {
    const grid = await getNetworkGrid(name);
    if (net.name === name) net.grid = grid;
  }
  return net.grid;
}

/* Messages ------------------------------------------------------------------------------------ */

const commandList = (commands) => (commands.length
  ? html`<ul class="commands">${commands.map((c) => html`<li><code>${c}</code></li>`)}</ul>` : "");

export const notice = ({ title, messages, commands = [] }, kind = "empty") => html`
  <div class="card net-notice ${kind}">${title ? html`<h2>${title}</h2>` : ""}${messages.map((m) => html`<p>${m}</p>`)}${commandList(commands)}</div>`;

const errorBox = (error) => (error.commands?.length // a profile to calculate: a normal state, not a failure
  ? notice({ title: error.messages[0], messages: error.messages.slice(1), commands: error.commands })
  : html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`);

/* Choice of the profile ------------------------------------------------------------------------- */

const option = (p) => html`
  <option value="${p.name}" ${p.name === net.name ? "selected" : ""}>${p.ok === null ? "" : p.ok ? "✔ " : "✘ "}${p.plan} : ${p.start || "?"} → ${p.end || "?"}${
    p.length_m === null ? "" : `, ${number(p.length_m, 0)} m`}${p.group ? `, doublon probable ${p.group}` : ""}${
    p.computed || p.demo ? "" : `, ${p.state}`}</option>`;

/** Profiles grouped by PDF: the same pipe may be in two PDFs. */
const selector = () => {
  const groups = Map.groupBy(net.index.profiles, (p) => p.source_pdf || "Autres profils");
  return html`
    <div class="card net-bar">
      <label for="net-profile">Profil affiché</label>
      <select id="net-profile">${[...groups].map(([pdf, list]) => html`<optgroup label="${pdf}">${list.map(option)}</optgroup>`)}</select>
      <p class="hint">${net.index.profiles.length > 1 ? `${net.index.profiles.length} profils sur cet ordinateur. ` : ""}<a href="#/reseau">Tableau de synthèse</a></p>
    </div>`;
};

const details = (title, items, kind = "") => (items.length ? html`
  <details class="net-details ${kind}"><summary>${title}</summary><ul>${items.map((x) => html`<li>${x}</li>`)}</ul></details>` : "");

/** What to know before any number: synthetic data, verdict, DEMO inputs, reservations, duplicates, old results. */
function statusCard(d) {
  const bad = d.failures.length > 0;
  const demo = d.inputs.filter((x) => x.to_confirm);
  const short = (x) => html`${x.key === "T_ferm_s" ? "fermeture" : x.key.split("_")[0]} = ${number(x.value, x.unit === "m" ? 2 : null)} ${x.unit}`;
  return html`
    ${d.demo ? html`<p class="verdict warning"><strong>${d.demo_label}</strong><span>${d.demo_note}</span></p>` : ""}
    ${d.stale.map((s) => html`<p class="verdict warning">${s}</p>`)}
    <section class="card net-status" aria-label="Bilan du profil">
      <p class="net-title"><strong>${d.labels.plan}</strong> ${d.labels.title}, de ${d.labels.start} vers ${d.labels.end}
        <span class="hint">profil ${d.name}, calculé le ${d.date}</span></p>
      <p class="verdict ${bad ? "error" : "ok"}"><strong>${bad ? "✘" : "✔"} ${d.verdict}</strong></p>
      ${bad ? html`<ul class="net-failures">${d.failures.map((f) => html`<li>${f}</li>`)}</ul>` : ""}
      ${demo.length ? html`<p class="net-demo"><span class="badge warning">DEMO</span> ${demo.map((x, i) => html`${i ? ", " : ""}${x.step
        ? html`<button type="button" class="value" data-step-id="${x.step}">${short(x)}</button>` : short(x)}`)} :
        valeurs à confirmer avec le maître d'ouvrage. Les pressions et les verdicts en dépendent.</p>` : ""}
      ${d.incomplete ? html`<p class="net-demo"><span class="badge error">INCOMPLET</span> La fin de la conduite n'a pas été lue : les résultats ne valent que pour la longueur lue.</p>` : ""}
      ${details(`Origine des données (${d.inputs.length})`, d.inputs.map((x) =>
        html`${x.name} = <span class="mono">${number(x.value, x.unit === "m" ? 2 : null)} ${x.unit}</span> : ${x.origin}`))}
      ${details(`Réserves sur la lecture du plan (${d.flags.length})`, d.flags, "warning")}
      ${details(`Doublon probable (${d.duplicates.length})`, d.duplicates.map((x) =>
        html`${x.name} : ${x.text}. Version valable à confirmer par le maître d'ouvrage.`), "warning")}
    </section>`;
}

/* View ---------------------------------------------------------------------------------------- */

/**
 * View of one profile: `draw(box, data, grid)` fills `box` and returns its cleanup.
 * `lead` = sentence under the title; `grid` = the variants of the sliders are needed.
 */
export const profileView = ({ lead, grid = false, draw }) => ({
  mount(main, route) {
    let alive = 0; // number of the last choice: a slow answer for a former profile is ignored
    let leave = null;

    async function load() {
      alive += 1;
      const mine = alive;
      leave?.();
      leave = null;
      const body = main.querySelector(".net-body");
      body.innerHTML = `<p class="hint loading" role="status">Lecture du profil…</p>`;
      try {
        const data = await loadProfile();
        const variants = grid ? await loadGrid() : null;
        if (mine !== alive || !main.contains(body) || data?.name !== net.name) return;
        body.innerHTML = html`${statusCard(data)}<div class="net-content"></div>`;
        leave = draw(body.querySelector(".net-content"), data, variants) ?? null;
      } catch (error) {
        if (!error.messages) console.error(error);
        if (mine === alive && main.contains(body)) {
          body.innerHTML = error.messages ? errorBox(error)
            : html`<div class="errors" role="alert"><p>Cette vue n'a pas pu s'afficher.</p><p class="mono">${String(error)}</p></div>`;
        }
      }
    }

    main.innerHTML = html`<h1 tabindex="-1">${route.title ?? route.name}</h1><p class="lead">${lead}</p>
      <div class="net-head"><p class="hint loading" role="status">Lecture des profils…</p></div><div class="net-body"></div>`;
    const head = main.querySelector(".net-head");
    loadIndex().then((index) => {
      if (!main.contains(head)) return;
      head.innerHTML = html`${index.private.available ? "" : notice(index.private)}${index.profiles.length ? selector() : ""}`;
      head.querySelector("select")?.addEventListener("change", (event) => {
        net.name = event.target.value;
        load();
      });
      if (net.name) load();
    }).catch((error) => {
      if (!error.messages) throw error;
      if (main.contains(head)) head.innerHTML = errorBox(error);
    });
    return () => {
      alive += 1;
      leave?.();
    };
  },
});

/* Pieces -------------------------------------------------------------------------------------- */

/** Checks of the profile whose id starts with one of the prefixes, with their calculation. */
export const checksBox = () => html`<h2 class="section">Vérifications</h2><div class="card table-box checks-box"></div>`;

export function fillNetworkChecks(box, ...prefixes) {
  const rows = state.network.steps.filter((s) => s.check && prefixes.some((p) => s.id.startsWith(p)))
    .map((s) => ({ ...toRow(s), order: 0 }));
  checksTable(box.querySelector(".checks-box"), () => [...rows]);
}

export const legend = (items) => html`<ul class="legend lp-legend">${items.map(([kind, text]) => html`<li><i class="${kind}"></i>${text}</li>`)}</ul>`;

export const segmented = (name, label, choices, current) => html`
  <fieldset class="segmented"><legend class="visually-hidden">${label}</legend>${Object.entries(choices).map(([value, text]) => html`
    <label><input type="radio" name="${name}" value="${value}" ${value === current ? "checked" : ""}><span>${text}</span></label>`)}</fieldset>`;

/** Slider that stops only on the nodes calculated by the engine. `text(i)` = what is shown, `adopted` = its index. */
export function nodeSlider(box, { label, count, start, adopted, text, onChange }) {
  box.classList.add("node-slider");
  box.innerHTML = html`<label><span>${label}</span>
    <input type="range" min="0" max="${count - 1}" step="1" value="${start}"></label>
    <output class="mono"></output><i class="adopted" style="--at: ${count > 1 ? adopted / (count - 1) : 0}"></i>`;
  const slider = box.querySelector("input");
  const show = () => {
    const i = Number(slider.value);
    const words = text(i);
    box.querySelector("output").textContent = words;
    slider.setAttribute("aria-valuetext", words);
    box.classList.toggle("is-adopted", i === adopted);
    return i;
  };
  slider.addEventListener("input", () => onChange(show()));
  show();
  return (i) => {
    slider.value = i;
    show();
  };
}

/** Number of the study: opens its calculation when it has one. */
export const stepValue = (text, step, name) => (step && state.steps.has(step)
  ? html`<button type="button" class="value" data-step-id="${step}" aria-label="${name} : ${text}, voir le calcul">${text}</button>`
  : html`<span class="mono">${text}</span>`);
