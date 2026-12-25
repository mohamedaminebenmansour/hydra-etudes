// Step « Outils libres » (docs/spec_outils.md §6): free programs connected to Hydra. One card per tool
// (question, form from config/outils.yaml, last result), then the list of every tool looked at with
// its licence. The screen computes nothing: every number comes from the server.

import * as api from "../api.js";
import { html, number } from "../format.js";

const NONE = ""; // value of the ouvrage select: run on the typed values only

export function makeOutils(ctx) {
  let pid = null; // project of the three states below
  let typed = {}; // tool -> {ouvrage, valeurs} kept over a redraw
  let free = {}; // tool -> result of a run without ouvrage (not stored in the project)
  let errors = {}; // tool -> error

  const cell = (x) => (x === null || x === undefined ? "–" : typeof x === "number" ? number(x) : String(x));
  const table = (t) => html`<h4>${t.titre}</h4><div class="table-box"><table><thead><tr>${t.colonnes.map((c) => html`<th>${c}</th>`)}</tr></thead>
    <tbody>${t.lignes.map((l) => html`<tr>${l.map((x) => html`<td${typeof x === "number" ? html` class="num"` : ""}>${cell(x)}</td>`)}</tr>`)}</tbody></table></div>`;

  function result(r, name) {
    const bad = new Set(r.failed);
    const failed = r.steps.filter((s) => bad.has(s.id));
    return html`<div class="ou-result"><h3>Résultat${name ? ` : ${name}` : ""}</h3>
      ${r.perime ? html`<p class="errors warning" role="status">L'ouvrage a changé depuis ce calcul : relancer l'outil.</p>` : ""}
      ${r.resume.map((t, i) => (i ? html`<p>${t}</p>` : html`<p><strong>${t}</strong></p>`))}
      ${r.n_checks ? html`<p><span class="badge ${bad.size ? "error" : "ok"}">${r.n_checks - bad.size}/${r.n_checks} vérification(s) satisfaite(s)</span></p>` : ""}
      ${failed.length ? html`<ul>${failed.map((s) => html`<li>${s.title} : ${s.display}</li>`)}</ul>` : ""}
      <ul class="hint">${r.remarques.map((t) => html`<li>${t}</li>`)}</ul>
      <details><summary>Tableaux</summary>${r.tableaux.map(table)}</details>
      ${r.note_path ? html`<p><a class="button" href="${api.outputUrl(pid, r.note_path)}" download>Note de calcul (Word)</a></p>` : ""}</div>`;
  }

  function field(tid, key, f, value) {
    const id = `ou-${tid}-${key}`;
    const label = html`<label for="${id}">${f.label}${f.unit && f.unit !== "-" ? ` (${f.unit})` : ""}${f.required ? " *" : ""}</label>`;
    const now = value ?? (f.default === undefined ? "" : String(f.default).replace(".", ","));
    const input = f.type === "choice"
      ? html`<select id="${id}" data-key="${key}">${f.choices.map((c) => html`<option${c === now ? html` selected` : ""}>${c}</option>`)}</select>`
      : f.type === "text" ? html`<textarea id="${id}" data-key="${key}" rows="4">${now}</textarea>`
        : html`<input id="${id}" data-key="${key}" value="${now}" inputmode="decimal" autocomplete="off">`;
    return html`<div class="field">${label}${input}${f.help ? html`<span class="hint">${f.help}</span>` : ""}</div>`;
  }

  function card(t, ouvrages, results, installer) {
    const usable = ouvrages.filter((o) => t.kinds.includes(o.kind));
    const alone = !t.fichier_requis; // its form is enough: no ouvrage needed
    const now = typed[t.id] ?? { ouvrage: usable[0]?.id ?? NONE, valeurs: {} };
    const last = now.ouvrage === NONE ? free[t.id] : results.find((r) => r.outil === t.id && r.ouvrage === now.ouvrage);
    const head = html`<h2>${t.label}</h2><p>${t.question}</p>`;
    const foot = html`<p class="hint">${t.version ? `Version ${t.version}. ` : ""}Licence : ${t.licence}. <a href="${t.url}" target="_blank" rel="noopener">Site de l'outil</a></p>`;
    if (!t.version) return html`<section class="card" id="ou-${t.id}">${head}<p class="errors warning">Pas encore installé sur cet ordinateur : <code>${installer}</code></p>${foot}</section>`;
    if (!usable.length && !alone) return html`<section class="card" id="ou-${t.id}">${head}<p class="hint">Aucun ouvrage de ce projet ne convient : ajouter ${t.id === "transitoire" ? "une conduite avec son profil en long" : "un réseau"} dans l'étape « Ouvrages ».</p>${foot}</section>`;
    return html`<section class="card" id="ou-${t.id}">${head}
      <form data-outil="${t.id}"><div class="fields">
        <div class="field"><label for="ou-${t.id}-ouvrage">Ouvrage</label><select id="ou-${t.id}-ouvrage" data-ouvrage>
          ${usable.map((o) => html`<option value="${o.id}"${o.id === now.ouvrage ? html` selected` : ""}>${o.name || o.id}</option>`)}
          ${alone ? html`<option value=""${now.ouvrage === NONE ? html` selected` : ""}>sans ouvrage (valeurs ci-dessous)</option>` : ""}</select></div>
        ${Object.entries(t.fields).map(([k, f]) => field(t.id, k, f, now.valeurs[k] ?? last?.valeurs?.[k]))}</div>
        <p><button type="submit" class="primary">Lancer</button></p></form>
      <div class="ou-errors">${errors[t.id] ? ctx.errorBox(errors[t.id]) : ""}</div>
      ${last ? result(last, usable.find((o) => o.id === now.ouvrage)?.name) : ""}
      ${last || !t.note ? "" : html`<p class="hint">${t.note}</p>`}${foot}</section>`;
  }

  function catalogue(d) {
    const groups = Object.entries(d.domaines).map(([k, label]) => [label, d.catalogue.filter((x) => x.domaine === k)]).filter(([, l]) => l.length);
    return html`<section class="card"><h2>Tous les outils regardés (${d.catalogue.length})</h2>
      <p class="hint">Recherche du ${d.date.split("-").reverse().join("/")}. Les licences changent : les relire avant une installation en société.</p>
      ${groups.map(([label, l]) => html`<details><summary>${label} (${l.length})</summary><div class="table-box"><table><thead><tr><th>Outil</th><th>Décision</th><th>Licence</th><th>Pourquoi</th></tr></thead>
        <tbody>${l.map((x) => html`<tr><td><a href="${x.url}" target="_blank" rel="noopener">${x.nom}</a></td>
          <td><span class="badge ${{ connecte: "ok", moteur: "ok", ecarte: "pending" }[x.decision] ?? ""}">${d.decisions[x.decision]}</span></td>
          <td class="ou-text">${x.licence}</td><td class="ou-text">${x.pourquoi}</td></tr>`)}</tbody></table></div></details>`)}</section>`;
  }

  async function mount(main, scrollTo = null) {
    if (ctx.needProject(main, "outils")) return;
    const p = ctx.wf.data;
    if (pid !== p.id) { pid = p.id; typed = {}; free = {}; errors = {}; }
    if (!scrollTo) main.innerHTML = html`${ctx.header(main, "outils")}<div id="ou-body"><p class="hint">Chargement…</p></div>`;
    const body = main.querySelector("#ou-body");
    const here = () => body.isConnected && pid === p.id;
    let d;
    let results;
    try {
      [d, results] = await Promise.all([api.getOutils(), api.getOutilsProjet(p.id)]);
    } catch (e) {
      if (here()) body.innerHTML = ctx.errorBox(e);
      return;
    }
    if (!here()) return;
    body.innerHTML = html`${d.outils.map((t) => card(t, p.ouvrages, results, d.installer))}${catalogue(d)}`;
    if (scrollTo) main.querySelector(scrollTo)?.scrollIntoView({ block: "start" });

    const read = (f) => ({ ouvrage: f.querySelector("[data-ouvrage]").value,
      valeurs: Object.fromEntries([...f.querySelectorAll("[data-key]")].map((x) => [x.dataset.key, x.value])) });
    const keep = () => body.querySelectorAll("form[data-outil]").forEach((f) => { typed[f.dataset.outil] = read(f); });
    body.querySelectorAll("form[data-outil]").forEach((f) => {
      const tid = f.dataset.outil;
      f.querySelector("[data-ouvrage]").addEventListener("change", (ev) => {
        keep();
        typed[tid] = { ouvrage: ev.target.value, valeurs: {} };
        delete errors[tid];
        mount(main, `#ou-${tid}`);
      });
      f.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        keep();
        const { ouvrage, valeurs } = typed[tid];
        const b = f.querySelector("[type=submit]");
        body.querySelectorAll("form button").forEach((x) => { x.disabled = true; });
        const t0 = Date.now();
        const clock = setInterval(() => { b.textContent = `Calcul en cours… ${Math.round((Date.now() - t0) / 1000)} s`; }, 1000);
        b.textContent = "Calcul en cours…";
        delete errors[tid];
        try {
          if (ouvrage === NONE) free[tid] = await api.runOutil(tid, valeurs);
          else await api.runOutilProjet(p.id, tid, ouvrage, valeurs);
        } catch (e) {
          errors[tid] = e;
          if (ouvrage === NONE) delete free[tid];
        }
        clearInterval(clock);
        if (ctx.wf.pid === p.id) await ctx.refresh().catch(() => {}); // state of the menu
        if (here()) mount(main, `#ou-${tid}`);
      });
    });
  }

  return { mount(main) { mount(main); } }; // not async itself: the router keeps what mount returns as cleanup
}
