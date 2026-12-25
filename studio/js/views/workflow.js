// Projects and the 8 steps of a project (plan phase 2). Labels and forms come from config/workflow.yaml
// through GET /api/workflow; every number comes from the engine. Manual entry first: the AI box only
// writes proposals (origin « ai ») that the engineer accepts one by one.

import * as api from "../api.js";
import { html, number } from "../format.js";
import { mountTank } from "../viz/tank3d.js";
import { makeOutils } from "./outils.js";
import { makePaiements } from "./paiements.js";
import { makeSimulation } from "./simulation.js";

const KEY = "hydra.projet";
export const wf = {
  config: null, // GET /api/workflow
  pid: localStorage.getItem(KEY), // open project
  data: null, // GET /api/projets/<pid>/etat
  listeners: new Set(),
};

const notify = () => wf.listeners.forEach((f) => f());

export async function loadConfig() {
  wf.config = await api.getWorkflow();
  const asked = new URLSearchParams(location.search).get("projet"); // hydra-studio first start
  if (asked) {
    wf.pid = asked;
    localStorage.setItem(KEY, asked);
    history.replaceState(null, "", location.pathname + location.hash);
  }
  if (wf.pid) await refresh().catch(() => close());
  return wf.config;
}

export async function refresh() {
  if (!wf.pid) return;
  wf.data = await api.getProjetState(wf.pid);
  notify();
}

export async function open(pid) {
  wf.pid = pid;
  localStorage.setItem(KEY, pid);
  await refresh();
}

function close() {
  wf.pid = null;
  wf.data = null;
  localStorage.removeItem(KEY);
  notify();
}

const errorBox = (e) => html`<div class="errors" role="alert">${(e.messages ?? [String(e)]).map((m) => html`<p>${m}</p>`)}</div>`;
const ORIGIN_CLASS = { ai: "warning", demo: "pending", default: "pending" };
const origin = (v) => html`<span class="badge origin-${v.origin} ${ORIGIN_CLASS[v.origin] ?? "ok"}" title="${v.source}">${v.label}</span>`;

function header(main, step, extra = "") {
  const s = wf.config.steps.find((x) => x.id === step);
  return html`<h1 tabindex="-1">${s.label}</h1><p class="hint">${s.help}</p>${extra}`;
}

function needProject(main, step) {
  if (wf.data) return false;
  main.innerHTML = html`${header(main, step)}<div class="card empty"><p>Aucun projet ouvert.</p>
    <p><a class="button primary" href="#/projets">Ouvrir ou créer un projet</a></p></div>`;
  return true;
}

/** Run an action, show its errors in `box`, redraw `redraw` after. */
async function act(box, fn, redraw) {
  box.innerHTML = "";
  try {
    const out = await fn();
    if (out?.steps) { wf.data = out; notify(); }
    redraw?.();
    return out;
  } catch (e) {
    box.innerHTML = errorBox(e);
    return null;
  }
}

/* Home: projects ------------------------------------------------------------------------------- */
export const home = {
  mount(main) {
    const draw = async () => {
      let list;
      try {
        list = await api.listProjets();
      } catch (e) {
        main.innerHTML = html`<h1 tabindex="-1">Projets</h1>${errorBox(e)}`;
        return;
      }
      const owners = list.maitres_ouvrage.map((o) => html`<option>${o}</option>`);
      const missions = Object.entries(list.missions).map(([k, v]) => html`<option value="${k}">${k} – ${v}</option>`);
      const profs = list.profiles.map((p) => html`<option value="${p.id}">${p.name}</option>`);
      main.innerHTML = html`
        <h1 tabindex="-1">Projets</h1>
        <p class="hint">Un projet = une étude complète, de la collecte des données au dossier. Il s'enregistre dans un dossier et s'envoie en un seul fichier .hydra.</p>
        <div id="wf-errors"></div>
        <section class="card wf-projects">
          <h2>Mes projets</h2>
          ${list.projects.length ? html`<table><thead><tr><th>Projet</th><th>Mission</th><th>Maître d'ouvrage</th><th>Ouvrages</th><th></th></tr></thead><tbody>
            ${list.projects.map((p) => html`<tr${p.id === wf.pid ? html` class="current"` : ""}><td>${p.name}</td><td>${p.mission}</td><td>${p.maitre_ouvrage}</td><td class="num">${p.ouvrages}</td>
              <td><button type="button" data-open="${p.id}">${p.id === wf.pid ? "Ouvert" : "Ouvrir"}</button></td></tr>`)}
          </tbody></table>` : html`<p class="empty">Aucun projet pour le moment : créez-en un ou partez d'un exemple.</p>`}
        </section>
        <section class="card">
          <h2>Nouveau projet</h2>
          <form id="wf-new" class="fields">
            <div class="field"><label for="wf-name">Nom</label><input id="wf-name" required placeholder="AEP Douar X – réservoir 200 m3"></div>
            <div class="field"><label for="wf-owner">Maître d'ouvrage</label><select id="wf-owner">${owners}</select></div>
            <div class="field"><label for="wf-mission">Mission</label><select id="wf-mission">${missions}</select></div>
            <div class="field"><label for="wf-profile">Profil de critères</label><select id="wf-profile">${profs}</select></div>
            <div class="field"><button class="primary" type="submit">Créer</button></div>
          </form>
        </section>
        <section class="card">
          <h2>Exemples</h2>
          <ul class="wf-examples">${list.examples.map((x) => html`<li><button type="button" data-example="${x.id}">Créer</button> ${x.title}</li>`)}</ul>
        </section>
        <section class="card">
          <h2>Importer un projet .hydra</h2>
          <input type="file" id="wf-import" accept=".hydra,application/zip">
        </section>`;
      const box = main.querySelector("#wf-errors");
      const go = async (pid) => { await open(pid); location.hash = "#/p-projet"; };
      main.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => act(box, () => go(b.dataset.open))));
      main.querySelectorAll("[data-example]").forEach((b) => b.addEventListener("click", () =>
        act(box, async () => go((await api.fromExample(b.dataset.example)).id))));
      main.querySelector("#wf-new").addEventListener("submit", (ev) => {
        ev.preventDefault();
        act(box, async () => go((await api.createProjet({
          name: main.querySelector("#wf-name").value, maitre_ouvrage: main.querySelector("#wf-owner").value,
          mission: main.querySelector("#wf-mission").value, criteria_profile: main.querySelector("#wf-profile").value,
        })).id));
      });
      main.querySelector("#wf-import").addEventListener("change", (ev) => {
        const f = ev.target.files[0];
        if (f) act(box, async () => go((await api.importProjet(f)).id));
      });
    };
    draw();
  },
};

/* Step Projet ---------------------------------------------------------------------------------- */
const projet = {
  mount(main) {
    if (needProject(main, "projet")) return;
    const p = wf.data;
    const field = (f) => {
      const v = p[f.key] ?? "";
      const id = `wf-id-${f.key}`;
      const input = f.choices
        ? html`<select id="${id}" name="${f.key}">${Object.entries(f.choices).map(([k, label]) =>
          html`<option value="${k}"${k === String(v) ? html` selected` : ""}>${k === label ? k : `${k} – ${label}`}</option>`)}</select>`
        : html`<input id="${id}" name="${f.key}" type="${f.type === "integer" ? "number" : "text"}" value="${v}">`;
      return html`<div class="field"><label for="${id}">${f.label}</label>${input}${f.help ? html`<p class="hint">${f.help}</p>` : ""}</div>`;
    };
    main.innerHTML = html`${header(main, "projet")}
      <div id="wf-errors"></div>
      <form class="card fields" id="wf-identity">${wf.config.identity_form.map(field)}
        <div class="field"><button class="primary" type="submit">Enregistrer</button></div></form>
      <p class="hint">Identifiant : <span class="mono">${p.id}</span>${p.example ? ` · créé depuis l'exemple « ${p.example} »` : ""}.</p>`;
    const box = main.querySelector("#wf-errors");
    main.querySelector("#wf-identity").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const out = {};
      for (const f of wf.config.identity_form) {
        const raw = ev.target.elements[f.key].value;
        out[f.key] = f.type === "integer" ? (raw === "" ? null : Number(raw)) : raw;
      }
      act(box, () => api.putIdentity(p.id, out), () => projet.mount(main));
    });
  },
};

/* Values table (Données, Besoins) --------------------------------------------------------------- */
function valuesTable(rows, editable) {
  if (!rows.length) return html`<p class="empty">Aucune valeur.</p>`;
  return html`<div class="card table-box"><table class="wf-values"><thead><tr><th>Valeur</th><th>Contenu</th><th>Unité</th><th>Origine</th><th>Source</th><th></th></tr></thead><tbody>
    ${rows.map((v) => html`<tr data-path="${v.path}">
      <td class="mono">${v.path}</td>
      <td>${editable ? html`<input class="wf-edit" aria-label="${v.path}" value="${Array.isArray(v.value) ? v.value.join(", ") : v.value ?? ""}">` : number(v.value)}</td>
      <td>${v.unit}</td><td>${origin(v)}</td><td class="hint">${v.source}</td>
      <td>${v.accepted ? "" : html`<button type="button" class="primary" data-accept="${v.path}">Valider</button>`}</td></tr>`)}
  </tbody></table></div>`;
}

const parse = (text, old) => {
  if (typeof old === "number") { const x = Number(String(text).replace(",", ".")); return Number.isFinite(x) ? x : text; }
  if (typeof old === "boolean") return text === "true" || text === "oui";
  return text;
};

/* Import of a file (step Données) and exports (step Dossier), phase 5 ---------------------------- */
let echange = null;
const getEchange = async () => (echange ??= await api.getEchange());

async function mountImport(main, p, box) {
  const ex = await getEchange();
  const sel = main.querySelector("#wf-imp-type");
  if (!sel) return;
  sel.innerHTML = html`${Object.entries(ex.adapters).map(([k, a]) => html`<option value="${k}">${a.label}</option>`)}`;
  const nameBox = main.querySelector("#wf-imp-name-box");
  const file = main.querySelector("#wf-imp-file");
  const sync = () => {
    nameBox.hidden = sel.value !== "reseau";
    file.accept = ex.adapters[sel.value].suffixes.join(",");
  };
  sel.addEventListener("change", sync);
  sync();
  main.querySelector("#wf-import-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = file.files[0];
    if (!f) return;
    const out = await act(box, () => api.importFichier(p.id, sel.value, f, main.querySelector("#wf-imp-name").value));
    if (out) {
      sessionStorage.setItem("hydra.import", JSON.stringify(out.import));
      donnees.mount(main);
    }
  });
  const last = sessionStorage.getItem("hydra.import");
  if (last) {
    const r = JSON.parse(last);
    sessionStorage.removeItem("hydra.import");
    main.querySelector("#wf-import-report").innerHTML = html`<div class="errors ok-box">${r.messages.map((m) => html`<p>${m}</p>`)}
      ${r.changed.length ? html`<details><summary>${r.changed.length} élément(s) ajouté(s) ou modifié(s)</summary><ul class="mono">${r.changed.map((c) => html`<li>${c}</li>`)}</ul></details>` : ""}</div>`;
  }
  main.querySelectorAll("[data-template]").forEach((a) => a.addEventListener("click", async (ev) => {
    ev.preventDefault();
    const out = await act(box, () => api.exporterFichiers(p.id, a.dataset.template));
    if (out?.files?.length) window.location.href = api.outputUrl(p.id, out.files[0]);
  }));
}

function exportsCard(p) {
  const nets = p.ouvrages.filter((o) => o.kind === "reseau_carte");
  return html`<section class="card wf-exports">
    <h2>Exporter des fichiers</h2>
    <p class="hint">Les fichiers sont écrits dans le dossier des résultats (_exports) ; les originaux ne changent pas.</p>
    <p class="wf-export-buttons">
      <button type="button" data-export="valeurs_xlsx">Valeurs du projet (Excel)</button>
      <button type="button" data-export="prix_xlsx">Bordereau des prix (Excel)</button>
      <button type="button" data-export="points_topo">Points du levé (CSV, DXF, GeoJSON)</button>
      ${nets.map((o) => html`<button type="button" data-export="reseau" data-ouvrage="${o.id}">Réseau « ${o.name || o.id} » (INP, SIG, DXF)</button>`)}
    </p>
    <ul class="wf-files" id="wf-export-files"></ul>
  </section>`;
}

function mountExports(main, p, box) {
  const list = main.querySelector("#wf-export-files");
  main.querySelectorAll("[data-export]").forEach((b) => b.addEventListener("click", async () => {
    const opts = b.dataset.ouvrage ? { ouvrage: b.dataset.ouvrage } : {};
    const out = await act(box, () => api.exporterFichiers(p.id, b.dataset.export, opts));
    if (out) list.innerHTML = html`${out.files.map((f) => html`<li><a href="${api.outputUrl(p.id, f)}" download>${f.split("/").pop()}</a> <span class="hint">${f}</span></li>`)}`;
  }));
}

const donnees = {
  mount(main) {
    if (needProject(main, "donnees")) return;
    const p = wf.data;
    const pending = p.values.filter((v) => !v.accepted).length;
    const chateau = p.ouvrages.filter((o) => o.kind === "chateau_eau");
    main.innerHTML = html`${header(main, "donnees")}
      <div id="wf-errors"></div>
      ${pending ? html`<p class="errors warning" role="status">${pending} valeur(s) proposée(s) par l'IA : à valider avant le calcul.</p>` : ""}
      ${valuesTable(p.values, true)}
      <p class="hint">Modifier une valeur la note « valeur saisie ». Les valeurs DEMO restent à confirmer avec le maître d'ouvrage.</p>
      <section class="card">
        <h2>Ajouter une valeur</h2>
        <form id="wf-add" class="fields">
          <div class="field"><label for="wf-add-path">Chemin</label><input id="wf-add-path" placeholder="data.site.cote_tn_m" required></div>
          <div class="field"><label for="wf-add-value">Valeur</label><input id="wf-add-value" required></div>
          <div class="field"><label for="wf-add-unit">Unité</label><input id="wf-add-unit" placeholder="m"></div>
          <div class="field"><label for="wf-add-source">Source</label><input id="wf-add-source" placeholder="plan topo, rapport de sol p. 4"></div>
          <div class="field"><button type="submit">Ajouter</button></div>
        </form>
      </section>
      <section class="card wf-import">
        <h2>Importer un fichier</h2>
        <p class="hint">Valeurs ou prix remplis dans Excel, points d'un levé topographique, réseau EPANET ou SIG. Les valeurs lues gardent l'origine « importé d'un fichier ».</p>
        <form id="wf-import-form" class="fields">
          <div class="field"><label for="wf-imp-type">Type de fichier</label><select id="wf-imp-type"></select></div>
          <div class="field"><label for="wf-imp-file">Fichier</label><input id="wf-imp-file" type="file" required></div>
          <div class="field" id="wf-imp-name-box" hidden><label for="wf-imp-name">Nom du réseau</label><input id="wf-imp-name" placeholder="Réseau du village"></div>
          <div class="field"><button type="submit">Importer</button></div>
        </form>
        <p class="hint">Modèles à remplir : <a href="#" data-template="valeurs_xlsx">valeurs du projet (Excel)</a> · <a href="#" data-template="prix_xlsx">bordereau des prix (Excel)</a></p>
        <div id="wf-import-report" role="status"></div>
      </section>
      ${chateau.length ? html`<section class="card wf-ai">
        <h2>Aide IA (facultative)</h2>
        <p class="hint">Décrivez le projet en une phrase : l'assistant propose des valeurs pour « ${chateau[0].name} ». Elles restent en attente jusqu'à votre validation ; l'IA ne calcule rien.</p>
        <textarea id="wf-ai-text" rows="2" placeholder="Château d'eau 150 m3 pour 1200 habitants, sol 1.5 bar"></textarea>
        <p><button type="button" id="wf-ai-go">Proposer des valeurs</button> <span id="wf-ai-by" class="hint"></span></p>
      </section>` : ""}`;
    const box = main.querySelector("#wf-errors");
    const redraw = () => donnees.mount(main);
    main.querySelectorAll(".wf-edit").forEach((input) => input.addEventListener("change", () => {
      const path = input.closest("tr").dataset.path;
      const old = p.values.find((v) => v.path === path);
      const item = { value: parse(input.value, old.value), origin: "user" };
      if (old.unit) item.unit = old.unit;
      act(box, () => api.editValue(p.id, { path, item }), redraw);
    }));
    main.querySelectorAll("[data-accept]").forEach((b) => b.addEventListener("click", () =>
      act(box, () => api.editValue(p.id, { path: b.dataset.accept, action: "accept" }), redraw)));
    main.querySelector("#wf-add").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const raw = main.querySelector("#wf-add-value").value;
      const x = Number(raw.replace(",", "."));
      const item = { value: raw !== "" && Number.isFinite(x) ? x : raw, origin: "user" };
      const unit = main.querySelector("#wf-add-unit").value, source = main.querySelector("#wf-add-source").value;
      if (unit) item.unit = unit;
      if (source) item.source = source;
      act(box, () => api.editValue(p.id, { path: main.querySelector("#wf-add-path").value, item }), redraw);
    });
    mountImport(main, p, box);
    main.querySelector("#wf-ai-go")?.addEventListener("click", () => act(box, async () => {
      const text = main.querySelector("#wf-ai-text").value;
      const found = await api.describe(text);
      const o = chateau[0];
      let last = null;
      for (const [key, value] of Object.entries(found.project)) {
        const cur = o.data[key];
        const curValue = cur && typeof cur === "object" ? cur.value : cur;
        if (curValue === value || value === null || value === undefined) continue;
        last = await api.editValue(p.id, { path: `${o.id}.${key}`, item: { value, origin: "ai", source: `« ${text} » (${found.answered_by})` } });
      }
      return last;
    }, redraw));
  },
};

const besoins = {
  mount(main) {
    if (needProject(main, "besoins")) return;
    const rows = wf.data.values.filter((v) => wf.data.besoins.includes(v.path));
    main.innerHTML = html`${header(main, "besoins")}${valuesTable(rows, false)}
      <p class="hint">Les valeurs se modifient à l'étape Données. Le calcul détaillé des besoins (horizon, pointes, volume) est fait par l'ouvrage, à l'étape Calcul, et justifié dans sa note.</p>`;
  },
};

/* Step Ouvrages -------------------------------------------------------------------------------- */
// Form of a catalogue type (config/catalogue.yaml through /api/workflow `catalogue`): one row per
// field with its unit, range and the origin of the value; a change is saved as « valeur saisie ».
function reservoirForm(o) {
  const cat = wf.config.catalogue;
  const type = cat.types[valueOf(o.data.type)];
  if (!type) return html`<p class="errors">Type de réservoir inconnu : ${valueOf(o.data.type)}</p>`;
  const byPath = Object.fromEntries(wf.data.values.map((v) => [v.path, v]));
  const input = (f, v) => {
    const id = `wf-f-${o.id}-${f.key}`;
    const cur = valueOf(v);
    if (f.choices) return html`<select id="${id}" data-field="${f.key}" data-ouvrage="${o.id}">${f.choices.map((c) => html`<option value="${String(c)}"${String(c) === String(cur) ? " selected" : ""}>${c === true ? "oui" : c === false ? "non" : c}</option>`)}</select>`;
    return html`<input id="${id}" data-field="${f.key}" data-ouvrage="${o.id}" inputmode="decimal" value="${cur ?? ""}">`;
  };
  return html`<p class="hint">${type.label} · moteur : ${type.engine}</p>
    <table class="wf-values wf-form"><thead><tr><th>Donnée</th><th>Valeur</th><th>Unité</th><th>Origine</th></tr></thead><tbody>
    ${type.fields.map((f) => {
      const v = byPath[`${o.id}.${f.key}`];
      const range = f.min !== null || f.max !== null ? `${f.min ?? "…"} à ${f.max ?? "…"} ${f.unit}` : "";
      return html`<tr><td><label for="wf-f-${o.id}-${f.key}">${f.label}</label>${f.help || range ? html`<br><small class="hint">${[f.help, range].filter(Boolean).join(" · ")}</small>` : ""}</td>
        <td>${input(f, v)}</td><td>${f.unit}</td><td>${v ? origin(v) : html`<span class="badge pending">défaut</span>`}</td></tr>`;
    })}</tbody></table>`;
}

const valueOf = (v) => (v && typeof v === "object" && "value" in v ? v.value : v);

function typeOptions() {
  const cat = wf.config.catalogue;
  return Object.entries(cat.families).map(([fam, label]) => html`<optgroup label="${label}">
    ${Object.entries(cat.types).filter(([, t]) => t.family === fam).map(([k, t]) => html`<option value="${k}">${t.label}</option>`)}</optgroup>`);
}

const ouvrages = {
  mount(main) {
    if (needProject(main, "ouvrages")) return;
    const p = wf.data;
    const kinds = wf.config.kinds;
    main.innerHTML = html`${header(main, "ouvrages")}<div id="wf-errors"></div>
      ${p.ouvrages.map((o) => html`<section class="card wf-ouvrage" data-ouvrage="${o.id}">
        <h2>${o.name || o.id} <span class="badge engine">${kinds[o.kind]}</span></h2>
        <p class="hint">Identifiant <span class="mono">${o.id}</span> · ${Object.keys(o.data).length} valeur(s)</p>
        ${o.kind === "reservoir" ? reservoirForm(o) : ""}
        <ul>${o.inputs.map((f) => html`<li class="mono">${f}</li>`)}</ul>
        <label class="hint">Ajouter un fichier <input type="file" data-upload="${o.id}"></label>
      </section>`)}
      <section class="card"><h2>Ajouter un ouvrage</h2>
        <form id="wf-add-ouvrage" class="fields">
          <div class="field"><label for="wf-o-kind">Type</label><select id="wf-o-kind">${Object.entries(kinds).map(([k, v]) => html`<option value="${k}"${k === "reservoir" ? " selected" : ""}>${v}</option>`)}</select></div>
          <div class="field" id="wf-o-type-box"><label for="wf-o-type">Réservoir ou ouvrage</label><select id="wf-o-type">${typeOptions()}</select></div>
          <div class="field"><label for="wf-o-name">Nom</label><input id="wf-o-name" required></div>
          <div class="field"><button type="submit">Ajouter</button></div>
        </form>
        <p class="hint">Le formulaire du type est rempli avec les valeurs par défaut (à confirmer) ; chaque valeur modifiée devient « valeur saisie ».</p></section>`;
    const box = main.querySelector("#wf-errors");
    const redraw = () => ouvrages.mount(main);
    main.querySelectorAll("[data-upload]").forEach((input) => input.addEventListener("change", () => {
      const f = input.files[0];
      if (f) act(box, () => api.uploadInput(p.id, input.dataset.upload, f), redraw);
    }));
    main.querySelectorAll("[data-field]").forEach((el) => el.addEventListener("change", () => {
      const o = p.ouvrages.find((x) => x.id === el.dataset.ouvrage);
      const f = wf.config.catalogue.types[valueOf(o.data.type)].fields.find((x) => x.key === el.dataset.field);
      let value = el.value;
      if (f.choices) value = f.choices.find((c) => String(c) === el.value) ?? el.value;
      else if (typeof f.default === "number") { const x = Number(el.value.replace(",", ".")); if (Number.isFinite(x)) value = x; }
      const item = { value, origin: "user" };
      if (f.unit) item.unit = f.unit;
      act(box, () => api.editValue(p.id, { path: `${o.id}.${f.key}`, item }), redraw);
    }));
    const kindSel = main.querySelector("#wf-o-kind");
    const typeBox = main.querySelector("#wf-o-type-box");
    const showType = () => { typeBox.hidden = kindSel.value !== "reservoir"; };
    kindSel.addEventListener("change", showType);
    showType();
    main.querySelector("#wf-add-ouvrage").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const type = kindSel.value === "reservoir" ? main.querySelector("#wf-o-type").value : undefined;
      act(box, () => api.addOuvrage(p.id, kindSel.value, main.querySelector("#wf-o-name").value, type), redraw);
    });
  },
};

/* Step Calcul ---------------------------------------------------------------------------------- */
const calcul = {
  mount(main) {
    if (needProject(main, "calcul")) return;
    const p = wf.data;
    const runBox = (o) => {
      const r = p.runs[o.id];
      if (!r) return html`<p class="hint">Pas encore calculé.</p>`;
      const ok = r.n_checks !== null ? r.n_checks - r.failed.length : null;
      return html`
        ${r.stale ? html`<p class="errors warning" role="status">Les données ont changé depuis ce calcul : à relancer.</p>` : ""}
        <div class="kpis">
          <div class="kpi"><p class="label">Étapes tracées</p><p class="value">${number(r.n_steps)}</p></div>
          <div class="kpi${r.failed.length ? " error" : ""}"><p class="label">Vérifications conformes</p><p class="value">${ok === null ? "–" : `${ok} / ${r.n_checks}`}</p></div>
          <div class="kpi"><p class="label">Durée</p><p class="value">${number(r.runtime_s)} <small>s</small></p><p class="detail">profil ${r.profile}</p></div>
        </div>
        ${r.failed.length ? html`<details><summary>${r.failed.length} vérification(s) non satisfaite(s)</summary><ul class="mono">${r.failed.map((id) => html`<li>${id}</li>`)}</ul></details>` : ""}
        ${r.notes.map((n) => html`<p class="hint">${n}</p>`)}`;
    };
    main.innerHTML = html`${header(main, "calcul")}<div id="wf-errors"></div>
      ${p.pending.length ? html`<p class="errors warning">Valeurs proposées par l'IA à valider d'abord (étape Données).</p>` : ""}
      ${p.ouvrages.length ? "" : html`<p class="card empty">Ajoutez d'abord un ouvrage.</p>`}
      ${p.ouvrages.length > 1 ? html`<p><button type="button" class="primary" id="wf-run-all">Calculer tous les ouvrages (${p.ouvrages.length})</button></p>` : ""}
      ${p.ouvrages.map((o) => html`<section class="card wf-run" data-ouvrage="${o.id}">
        <h2>${o.name || o.id}</h2>
        <p><button type="button" class="primary" data-run="${o.id}">Calculer</button></p>
        ${runBox(o)}</section>`)}`;
    const box = main.querySelector("#wf-errors");
    main.querySelector("#wf-run-all")?.addEventListener("click", async (ev) => {
      const b = ev.target;
      main.querySelectorAll("[data-run], #wf-run-all").forEach((x) => { x.disabled = true; });
      for (const [i, o] of p.ouvrages.entries()) {
        b.textContent = `Calcul en cours : ${o.name || o.id} (${i + 1} / ${p.ouvrages.length})…`;
        await act(box, () => api.runOuvrage(p.id, o.id));
      }
      await refresh();
      calcul.mount(main);
    });
    main.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", async () => {
      b.disabled = true;
      b.textContent = "Calcul en cours…";
      await act(box, async () => { await api.runOuvrage(p.id, b.dataset.run); await refresh(); });
      calcul.mount(main);
    }));
  },
};

/* Steps Note, Plans, Dossier: files of the runs ------------------------------------------------ */
function filesList(p, step) {
  const wanted = wf.config.outputs[step];
  const files = p.outputs.filter((f) => wanted.some((s) => f.name.toLowerCase().endsWith(s)));
  const byOuvrage = Object.groupBy ? Object.groupBy(files, (f) => f.ouvrage) : files.reduce((m, f) => ((m[f.ouvrage] ??= []).push(f), m), {});
  return files.length ? Object.entries(byOuvrage).map(([oid, list]) => html`<section class="card"><h2>${oid}</h2><ul class="wf-files">
      ${list.map((f) => html`<li><a href="${api.outputUrl(p.id, f.path)}" download>${f.name}</a> <span class="hint">${number(f.size / 1024)} Ko · ${f.path}</span></li>`)}</ul></section>`)
    : html`<p class="card empty">Aucun fichier : lancez le calcul des ouvrages (étape Calcul).</p>`;
}

function filesView(step, extra = () => "") {
  return {
    mount(main) {
      if (needProject(main, step)) return;
      const p = wf.data;
      main.innerHTML = html`${header(main, step)}${extra(p)}${filesList(p, step)}`;
    },
  };
}

/* Step Note: the 12-chapter note of each ouvrage, on screen (note.json) and as files ------------ */
const noteState = { oid: null, chapter: 1, anchor: null };

function stepBlock(s) {
  return html`<div class="note-step${s.ok === false ? " ko" : ""}" id="note-${s.anchor}">
    <p class="note-head"><strong>${s.id}</strong> — ${s.title}</p>
    ${s.formula ? html`<p class="mono">${s.formula}</p>` : ""}
    <p class="mono">${s.result}</p>
    ${s.ref ? html`<p class="hint">${s.ref}</p>` : ""}
    ${s.check ? html`<p class="note-check ${s.ok ? "ok" : "error"}">${s.check}</p>` : ""}
    ${s.note ? html`<p class="hint"><em>${s.note}</em></p>` : ""}</div>`;
}

const simpleTable = (headers, rows) => html`<table class="note-table"><thead><tr>${headers.map((h) => html`<th>${h}</th>`)}</tr></thead>
  <tbody>${rows.map((r) => html`<tr>${r.map((v) => html`<td>${typeof v === "number" ? number(v) : v}</td>`)}</tr>`)}</tbody></table>`;

function chapterBody(n, ch) {
  const w = n.words;
  const dataRows = (lines) => lines.map((d) => [d.label, typeof d.value === "number" ? number(d.value) : number(d.value), d.unit, d.origin, d.source]);
  let head = "";
  if (ch.number === 1) {
    head = html`${simpleTable(["Rubrique", "Valeur"], n.identity)}
      <h3>Documents de référence</h3><ul>${n.references.map((r) => html`<li>${r}</li>`)}</ul>
      ${n.cited.length ? html`<h3>Références citées dans les calculs</h3><ul>${n.cited.map(([r, k]) => html`<li>${r} <span class="hint">(${k})</span></li>`)}</ul>` : ""}`;
  } else if (ch.number === 2) {
    head = html`${n.data.length ? html`<h3>Données de l'ouvrage</h3>${simpleTable(w.data_headers, dataRows(n.data))}` : ""}
      ${n.project_data.length ? html`<h3>Données du projet</h3>${simpleTable(w.data_headers, dataRows(n.project_data))}` : ""}
      ${n.notes.map((t) => html`<p class="hint"><em>${t}</em></p>`)}`;
  } else if (ch.number === 11) {
    const ok = n.checks.filter((r) => r.ok).length;
    return html`<p>${ok} / ${n.checks.length} vérifications satisfaites.</p>
      <table class="note-table"><thead><tr>${w.summary_headers.map((h) => html`<th>${h}</th>`)}</tr></thead><tbody>
      ${n.checks.map((r) => html`<tr class="${r.ok ? "" : "ko"}"><td>${r.n}</td>
        <td><a href="#" data-goto="${r.chapter}" data-anchor="${r.anchor}" class="mono">${r.step}</a></td><td>${r.title}</td>
        <td class="mono">${r.criterion}</td><td>${r.margin}</td>
        <td><span class="badge ${r.ok ? "ok" : "error"}">${r.ok ? w.summary_ok : w.summary_ko}</span></td><td>${r.chapter}</td></tr>`)}
      </tbody></table>`;
  } else if (ch.number === 12) {
    head = html`${n.files.length ? html`<h3>Fichiers remis</h3>${simpleTable(["Fichier", "Nature"], n.files)}` : ""}<p class="hint">${n.trace_text}</p>`;
  }
  const empty = !ch.sections.length && !ch.key_results.length && !ch.tables.length && ![1, 2, 12].includes(ch.number);
  return html`${head}
    ${ch.n_steps ? html`<p class="hint">${ch.n_steps} étape(s), ${ch.n_checks} vérification(s), ${ch.n_failed} non satisfaite(s).</p>` : ""}
    ${empty ? html`<p class="hint"><em>${w.empty}</em></p>` : ""}
    ${ch.key_results.length ? html`<h3>${w.key_results_title}</h3>${simpleTable(["Résultat", "Valeur", "Unité", "Étape"], ch.key_results.map((k) => [k.label, k.value, k.unit, k.step]))}` : ""}
    ${ch.tables.map((t) => html`<h3>${t.title}</h3>${simpleTable(t.headers, t.rows)}`)}
    ${ch.sections.map((s) => html`<details class="note-section" open><summary>${s.title || ch.title} <span class="hint">(${s.steps.length})</span></summary>${s.steps.map(stepBlock)}</details>`)}
    ${ch.number === 12 && n.unclassified.length ? html`<h3>Étapes non classées</h3>${n.unclassified.map(stepBlock)}` : ""}`;
}

/** Not async itself: the router keeps what mount returns as the view's cleanup. */
const note = { mount(main) { mountNote(main); } };

async function mountNote(main) {
    if (needProject(main, "note")) return;
    const p = wf.data;
    const done = p.ouvrages.filter((o) => p.runs[o.id]?.note);
    if (!done.includes(p.ouvrages.find((o) => o.id === noteState.oid))) noteState.oid = done[0]?.id ?? null;
    main.innerHTML = html`${header(main, "note")}<div id="wf-errors"></div>
      ${done.length ? html`<p class="note-ouvrages">${done.map((o) => html`<button type="button" class="${o.id === noteState.oid ? "primary" : ""}" data-oid="${o.id}">${o.name || o.id}</button>`)}</p>
        <div class="note-view" id="note-view"><p class="hint">Chargement de la note…</p></div>`
      : html`<p class="card empty">Aucune note : lancez le calcul des ouvrages (étape Calcul).</p>`}
      <h2 class="note-files-title">Fichiers des notes</h2>${filesList(p, "note")}`;
    main.querySelectorAll("[data-oid]").forEach((b) => b.addEventListener("click", () => { noteState.oid = b.dataset.oid; noteState.chapter = 1; mountNote(main); }));
    if (!noteState.oid) return;
    const view = main.querySelector("#note-view");
    let n;
    try {
      n = await api.getNote(p.id, noteState.oid);
    } catch (e) {
      view.innerHTML = errorBox(e);
      return;
    }
    const run = p.runs[noteState.oid];
    const draw = (anchor = null) => {
      const ch = n.chapters.find((c) => c.number === noteState.chapter) ?? n.chapters[0];
      view.innerHTML = html`<nav class="note-toc" aria-label="Chapitres de la note"><ol>
          ${n.chapters.map((c) => html`<li><a href="#" data-ch="${c.number}" class="${c.number === ch.number ? "current" : ""}"${c.number === ch.number ? html` aria-current="true"` : ""}>${c.number}. ${c.title}</a>
            ${c.n_failed ? html` <span class="badge error">${c.n_failed}</span>` : c.n_steps ? html` <span class="hint">${c.n_steps}</span>` : ""}</li>`)}</ol>
          <p><a class="button" href="${api.outputUrl(p.id, `${noteState.oid}/${run.note}`)}" download>Télécharger la note (Word)</a></p>
          <p><button type="button" id="note-pdf">Créer le PDF</button></p></nav>
        <article class="note-body"><h2>${ch.number}. ${ch.title}</h2><p class="hint"><em>${ch.intro}</em></p>${chapterBody(n, ch)}</article>`;
      view.querySelector("#note-pdf").addEventListener("click", async (ev) => {
        ev.target.disabled = true;
        ev.target.textContent = "PDF en cours…";
        const done = await act(main.querySelector("#wf-errors"), async () => { await api.makeNotePdf(p.id, noteState.oid); await refresh(); return true; });
        if (done) mountNote(main);
        else { ev.target.disabled = false; ev.target.textContent = "Créer le PDF"; }
      });
      view.querySelectorAll("[data-ch]").forEach((a) => a.addEventListener("click", (ev) => { ev.preventDefault(); noteState.chapter = Number(a.dataset.ch); draw(); }));
      view.querySelectorAll("[data-goto]").forEach((a) => a.addEventListener("click", (ev) => {
        ev.preventDefault();
        noteState.chapter = Number(a.dataset.goto);
        draw(a.dataset.anchor);
      }));
      if (anchor) {
        const el = view.querySelector(`#note-${anchor}`);
        el?.scrollIntoView({ block: "center" });
        el?.classList.add("flash");
      }
    };
    draw(noteState.anchor);
    noteState.anchor = null;
}
/* Step Plans et 3D: the 3D scene of each tank (scene.json, built from its trace) and the plan files ----
   Blueprint view, numbered callouts, gauges, and a click on any part opens everything about it: values,
   drawn sizes, quantities, the steps that size it (formula, numbers, reference, link to the note), its
   checks and the ouvrage inputs with their origin. */
const plansState = { oid: null };
const nf = (x, d = 2) => (typeof x === "number" ? number(x, d) : x);

function partSizes(part) {
  const r = (x) => `${nf(x)} m`;
  switch (part.shape) {
    case "box": return [["Longueur (x)", r(part.size[0])], ["Largeur (y)", r(part.size[1])], ["Hauteur (z)", r(part.size[2])], ["Base", `z = ${nf(part.min[2])} m`]];
    case "cylinder": return [["Diamètre", r(2 * part.radius)], ["Longueur", r(Math.hypot(...part.end.map((c, i) => c - part.start[i])))], ["Bas", `z = ${nf(part.start[2])} m`]];
    case "tube": return [["Diamètre extérieur", r(2 * part.radius)], ["Diamètre intérieur", r(2 * part.inner_radius)], ["Épaisseur", r(part.radius - part.inner_radius)], ["Hauteur", r(Math.abs(part.end[2] - part.start[2]))], ["Bas", `z = ${nf(part.start[2])} m`]];
    case "beam": return [["Section b × h", `${nf(part.width)} × ${nf(part.height)} m`], ["Longueur", r(Math.hypot(...part.end.map((c, i) => c - part.start[i])))], ["Niveau", `z = ${nf(part.start[2])} m`]];
    case "dome": return [["Rayon de la sphère", r(part.radius)], ["Flèche", r(part.height)], ["Épaisseur", r(part.width)]];
    case "hoops": case "verticals": case "mesh": case "bars":
      return [["Diamètre des barres", `HA${Math.round(part.diameter * 1000)}`], ["Espacement dessiné", `${nf(part.spacing * 100, 1)} cm`]];
    default: return [];
  }
}

function stepCard(id, s, link) {
  const c = s.check;
  return html`<li class="p3-step${c ? (c.ok ? " ok" : " ko") : ""}"><p><strong>${s.title}</strong> <span class="mono hint">${id}</span></p>
    <p class="mono">${s.formula}</p>
    ${s.substituted ? html`<p class="mono">${s.substituted}</p>` : ""}
    <p>= <strong>${s.value}</strong> ${s.unit === "-" ? "" : s.unit}${c ? html` <span class="badge ${c.ok ? "ok" : "error"}">${c.ok ? "vérifié" : "non vérifié"}${c.margin_pct != null ? ` · marge ${number(c.margin_pct, 0)} %` : ""}</span>` : ""}</p>
    <p class="hint">${s.reference}${link ? html` · <a href="#/p-note" data-note="${id}">voir dans la note</a>` : ""}</p></li>`;
}

function partDetail(scene, part, noteIndex) {
  if (!part) return html`<p class="hint">Cliquez une pièce de la vue 3D, ou un numéro.</p>`;
  const steps = scene.steps;
  const checks = Object.entries(steps).filter(([id, s]) => s.check && part.checks.some((pre) => id.startsWith(pre)));
  checks.sort((a, b) => Number(a[1].check.ok) - Number(b[1].check.ok));
  const ko = checks.filter(([, s]) => !s.check.ok).length;
  const row = ([k, v]) => html`<tr><th>${k}</th><td>${v}</td></tr>`;
  return html`<h3>${part.label}</h3>
    ${part.note ? html`<p class="hint">${part.note}</p>` : ""}
    ${part.values.length ? html`<h4>Valeurs clés</h4><table class="p3-table"><tbody>${part.values.map((v) => row([v.label, v.text]))}</tbody></table>` : ""}
    <h4>Dimensions dessinées</h4><table class="p3-table"><tbody>${partSizes(part).map(row)}</tbody></table>
    ${part.quantities.length ? html`<h4>Quantités</h4><table class="p3-table"><tbody>${part.quantities.map((q) => row([q.label, q.text]))}</tbody></table>` : ""}
    <h4>Calcul (${part.sources.length} étape(s))</h4>
    ${part.sources.length ? html`<ul class="p3-steps">${part.sources.map((id) => stepCard(id, steps[id], noteIndex.has(id)))}</ul>` : html`<p class="hint">Élément de dessin, sans calcul.</p>`}
    ${checks.length ? html`<details class="p3-checks" ${ko ? "open" : ""}><summary>Vérifications : ${checks.length - ko} / ${checks.length} satisfaites</summary>
      <ul class="p3-steps">${checks.map(([id, s]) => stepCard(id, s, noteIndex.has(id)))}</ul></details>` : ""}
    <details class="p3-inputs"><summary>Données de l'ouvrage et leur origine (${scene.inputs.length})</summary>
      <table class="p3-table"><tbody>${scene.inputs.map((d) => html`<tr><th>${d.label}</th><td>${typeof d.value === "object" ? JSON.stringify(d.value) : d.value} ${d.unit}</td><td class="hint">${d.origin}${d.source ? ` – ${d.source}` : ""}</td></tr>`)}</tbody></table></details>`;
}

const plans = { mount(main) { return mountPlans(main); } };
const TANK_KINDS = ["reservoir", "chateau_eau", "equipement"]; // ouvrages whose run draws a 3D scene

/** Parts by layer, in the order of the layers (béton first). */
function partGroups(scene) {
  const order = Object.keys(wf.config.viewer3d.groups);
  const by = new Map();
  for (const pt of scene.parts) (by.get(pt.group) ?? by.set(pt.group, []).get(pt.group)).push(pt);
  return [...by.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
}

function mountPlans(main) {
  if (needProject(main, "plans")) return undefined;
  const p = wf.data;
  const done = p.ouvrages.filter((o) => p.runs[o.id]?.scene);
  const todo = p.ouvrages.filter((o) => TANK_KINDS.includes(o.kind) && !p.runs[o.id]);
  if (!done.some((o) => o.id === plansState.oid)) plansState.oid = done[0]?.id ?? null;
  main.innerHTML = html`${header(main, "plans")}<div id="wf-errors"></div>
    ${todo.length ? html`<section class="card p3-todo"><p>Pas encore de 3D (pas encore calculé) :</p>
      <p class="note-ouvrages">${todo.map((o) => html`<button type="button" data-run3d="${o.id}">Calculer ${o.name || o.id}</button>`)}
      ${todo.length > 1 ? html`<button type="button" class="primary" data-run3d="*">Calculer les ${todo.length}</button>` : ""}</p></section>` : ""}
    ${done.length ? html`<p class="note-ouvrages">${done.map((o) => html`<button type="button" class="${o.id === plansState.oid ? "primary" : ""}" data-oid="${o.id}">${o.name || o.id}</button>`)}</p>
      <div class="plans3d" id="plans3d"><p class="hint">Chargement de la vue 3D…</p></div>`
    : html`<p class="card empty">Aucune vue 3D : calculez un réservoir (étape Calcul). Les conduites et réseaux ont leurs plans en fichiers ci-dessous.</p>`}
    <h2>Fichiers des plans et maquettes</h2>${filesList(p, "plans")}`;
  let view = null;
  let alive = true;
  main.querySelectorAll("[data-oid]").forEach((b) => b.addEventListener("click", () => {
    view?.stop();
    plansState.oid = b.dataset.oid;
    mountPlans(main);
  }));
  main.querySelectorAll("[data-run3d]").forEach((b) => b.addEventListener("click", async () => {
    const ids = b.dataset.run3d === "*" ? todo.map((o) => o.id) : [b.dataset.run3d];
    main.querySelectorAll("[data-run3d]").forEach((x) => { x.disabled = true; });
    for (const [i, id] of ids.entries()) {
      b.textContent = `Calcul en cours… (${i + 1} / ${ids.length})`;
      await act(main.querySelector("#wf-errors"), () => api.runOuvrage(p.id, id));
      plansState.oid = id;
    }
    await refresh();
    if (alive) { view?.stop(); mountPlans(main); }
  }));
  if (plansState.oid) {
    const oid = plansState.oid;
    const box = main.querySelector("#plans3d");
    Promise.all([api.getScene(p.id, oid), api.getNote(p.id, oid).catch(() => null)]).then(([scene, note]) => {
      if (!alive) return;
      const noteIndex = new Map();
      for (const ch of note?.chapters ?? []) for (const sec of ch.sections) for (const st of sec.steps) noteIndex.set(st.id, { chapter: ch.number, anchor: st.anchor });
      const run = p.runs[oid];
      const glb = (run.files ?? []).find((f) => f.endsWith(".glb"));
      box.innerHTML = html`<section class="card tower plans3d-view"></section>
        <aside class="plans3d-side">
          <section class="card p3-gauges"><h2>Instruments</h2><ul>${scene.gauges.map((g) => html`<li><span>${g.label}</span><strong>${g.text}</strong>${g.step ? html`<span class="mono hint">${g.step}</span>` : ""}</li>`)}</ul></section>
          <section class="card p3-callouts"><h2>Repères</h2><ol>${scene.callouts.map((c) => html`<li><button type="button" class="link" data-part="${c.part}"><b>${c.n}</b> ${c.title}</button><ul>${c.lines.map((l) => html`<li>${l}</li>`)}</ul></li>`)}</ol></section>
          <section class="card p3-detail" aria-live="polite"><h2>Pièce sélectionnée</h2>
            <p class="p3-part-tools" hidden><button type="button" data-hide>Masquer cette pièce</button> <button type="button" data-isolate>Isoler cette pièce</button></p>
            <div id="p3-detail">${partDetail(scene, null, noteIndex)}</div></section>
          <section class="card p3-parts"><h2>Pièces (${scene.parts.length})</h2>
            <p class="hint">Décochez une pièce pour la cacher ; votre choix est gardé pour cet ouvrage.</p>
            <p><button type="button" data-show-all>Tout afficher</button></p>
            ${partGroups(scene).map(([g, parts]) => html`<details class="p3-group"><summary>${wf.config.viewer3d.groups[g] ?? g} (${parts.length})</summary>
              <ul>${parts.map((pt) => html`<li><label><input type="checkbox" data-shown="${pt.id}" checked> ${pt.label}</label></li>`)}</ul></details>`)}</section>
          <p>${glb ? html`<a class="button" href="${api.outputUrl(p.id, `${oid}/${glb.split(/[\\/]/).pop()}`)}" download>Télécharger la maquette 3D (glTF)</a>` : ""}</p>
          <p class="hint">${scene.prototype}. Les tailles viennent du calcul ; les positions marquées « choix du dessin » ne sont pas calculées.</p>
        </aside>`;
      const detail = box.querySelector("#p3-detail");
      const partTools = box.querySelector(".p3-part-tools");
      const memo = `hydra.3d.${p.id}.${oid}`;
      const saved = JSON.parse(localStorage.getItem(memo) ?? "[]").filter((id) => scene.parts.some((x) => x.id === id));
      let current = null;
      view = mountTank(box.querySelector(".plans3d-view"), scene, wf.config.viewer3d, {
        blueprint: true,
        cartouche: scene.cartouche,
        hiddenParts: saved,
        onSelect: (part) => {
          current = part;
          partTools.hidden = !part;
          detail.innerHTML = partDetail(scene, part, noteIndex);
        },
      });
      const boxes = [...box.querySelectorAll("[data-shown]")];
      const sync = () => {
        const off = new Set(view.hidden());
        for (const c of boxes) c.checked = !off.has(c.dataset.shown);
        if (off.size) localStorage.setItem(memo, JSON.stringify([...off]));
        else localStorage.removeItem(memo);
      };
      sync();
      for (const c of boxes) c.addEventListener("change", () => { view.setShown([c.dataset.shown], c.checked); sync(); });
      box.querySelector("[data-show-all]").addEventListener("click", () => { view.showAll(); sync(); });
      partTools.querySelector("[data-hide]").addEventListener("click", () => { if (current) { view.setShown([current.id], false); sync(); } });
      partTools.querySelector("[data-isolate]").addEventListener("click", () => { if (current) { view.isolate([current.id]); sync(); view.select(current.id); } });
      box.querySelectorAll("[data-part]").forEach((b) => b.addEventListener("click", () => {
        view.setShown([b.dataset.part], true);
        sync();
        view.select(b.dataset.part);
      }));
      detail.addEventListener("click", (ev) => {
        const id = ev.target.closest("[data-note]")?.dataset.note;
        if (!id) return;
        const at = noteIndex.get(id);
        Object.assign(noteState, { oid, chapter: at.chapter, anchor: at.anchor });
      });
    }).catch((e) => { if (alive) box.innerHTML = errorBox(e); });
  }
  return () => {
    alive = false;
    view?.stop();
  };
}
const dossier = {
  mount(main) {
    if (needProject(main, "dossier")) return;
    const p = wf.data;
    const missions = wf.config.missions ?? { APS: "APS", APD: "APD", EXE: "EXE" };
    main.innerHTML = html`${header(main, "dossier")}<div id="wf-errors"></div>
      <section class="card wf-dossier">
        <h2>Dossier de la mission</h2>
        <p class="hint">Un fichier zip : bordereau d'envoi, projet .hydra, valeurs, BPU (APD, EXE), puis les notes, plans (avec cartouche) et tableaux de chaque ouvrage.</p>
        <form id="wf-dossier-form" class="fields">
          <div class="field"><label for="wf-dossier-mission">Mission</label><select id="wf-dossier-mission">
            ${Object.entries(missions).map(([k, v]) => html`<option value="${k}"${k === p.mission ? html` selected` : ""}>${k} – ${v}</option>`)}</select></div>
          <div class="field"><button type="submit" class="primary">Construire le dossier</button></div>
        </form>
        <p id="wf-dossier-link"></p>
      </section>
      <p><a class="button" href="${api.exportUrl(p.id)}" download>Télécharger le projet seul (.hydra)</a></p>
      <p class="hint">Le fichier .hydra contient project.yaml et les fichiers d'entrée ; les résultats se recalculent à l'ouverture.</p>
      ${exportsCard(p)}
      <h2>Fichiers des calculs</h2>${filesList(p, "dossier")}`;
    const box = main.querySelector("#wf-errors");
    main.querySelector("#wf-dossier-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const btn = ev.target.querySelector("button");
      btn.disabled = true;
      const out = await act(box, () => api.construireDossier(p.id, main.querySelector("#wf-dossier-mission").value));
      btn.disabled = false;
      if (out) main.querySelector("#wf-dossier-link").innerHTML = html`<a class="button primary" id="wf-dossier-zip" href="${api.outputUrl(p.id, out.path)}" download>Télécharger ${out.path.split("/").pop()}</a>`;
    });
    mountExports(main, p, box);
  },
};

const paiements = makePaiements({ header, needProject, errorBox, wf });
const simulation = makeSimulation({ header, needProject, errorBox, wf, refresh });
const outils = makeOutils({ header, needProject, errorBox, wf, refresh });

export const steps = { projet, donnees, besoins, ouvrages, calcul, simulation, outils, note, plans, dossier, paiements };
