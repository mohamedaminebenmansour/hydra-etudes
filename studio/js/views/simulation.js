// Step « Scénarios » (docs/spec_simulation.md §6): « et si… ? ». The engineer changes one or more
// values of an ouvrage; the engine computes the base and the scenario, and every step of the note
// that moves is shown side by side. The screen computes nothing: every number comes from the engine.

import * as api from "../api.js";
import { badge, html, number, quantity } from "../format.js";

const ORIGINS = { user: "valeur saisie", plan: "lu sur le plan", owner: "donnée du maître d'ouvrage" };
/** A number right-aligned; a text (iteration summary…) wrapped in a narrow cell. */
const cell = (x, unit) => (typeof x === "number" ? html`<td class="num">${val(x, unit)}</td>`
  : html`<td style="max-width:16rem;white-space:normal;overflow-wrap:anywhere;font-size:.85em">${val(x, unit)}</td>`);
const RUNS = { base: "base", scenario: "scénario" };
const KINDS = { modifie: "modifié", ajoute: "apparu", retire: "disparu" };

/** Typed value from the text the engineer typed: number, oui/non, or the text itself. */
function parse(text) {
  const t = String(text).trim();
  const x = Number(t.replace(/\s/g, "").replace(",", "."));
  if (t !== "" && Number.isFinite(x)) return x;
  if (["oui", "true"].includes(t.toLowerCase())) return true;
  if (["non", "false"].includes(t.toLowerCase())) return false;
  return t;
}

const pct = (x) => (typeof x === "number" ? `${x > 0 ? "+" : ""}${number(x)} %` : "");
const val = (x, unit) => (x === null || x === undefined ? "–" : quantity(x, unit));
const verdict = (ok) => (ok === null || ok === undefined ? "" : badge(ok));

/** View factory: `ctx` gives the helpers of workflow.js (header, needProject, errorBox, wf). */
export function makeSimulation(ctx) {
  let selected = null;

  function form(s) {
    const first = s.ouvrages[0]?.id ?? "";
    return html`<section class="card"><h2>Nouveau scénario</h2>
      <p class="hint">Choisir l'ouvrage, la valeur à changer et sa nouvelle valeur. Le projet n'est pas modifié : le moteur calcule une copie « base » et une copie « scénario ».</p>
      <form id="sim-new"><div class="fields">
        <div class="field"><label for="sim-id">Identifiant</label><input id="sim-id" required pattern="[a-z0-9][a-z0-9\\-]{0,63}" placeholder="hw-3-20"></div>
        <div class="field"><label for="sim-titre">Titre</label><input id="sim-titre" required placeholder="Hauteur d'eau 3,20 m"></div>
        <div class="field"><label for="sim-question">Question</label><input id="sim-question" placeholder="Et si la hauteur d'eau passe à 3,20 m ?"></div>
        <div class="field"><label for="sim-ouvrage">Ouvrage</label><select id="sim-ouvrage">${s.ouvrages.map((o) => html`<option value="${o.id}">${o.name} (${o.id})</option>`)}</select></div></div>
        <div id="sim-rows">${row(s, first)}</div>
        <p><button type="button" id="sim-add">Changer une autre valeur</button>
          <button type="submit" class="primary">Enregistrer et calculer</button></p>
      </form></section>`;
  }

  function row(s, oid) {
    const vals = s.valeurs[oid] ?? [];
    return html`<div class="fields sim-row">
      <div class="field"><label>Valeur</label><select class="sim-cible">${vals.map((v) =>
        html`<option value="${v.path}" data-unit="${v.unit ?? ""}">${v.key} = ${val(v.value, v.unit)} (${v.label})</option>`)}</select></div>
      <div class="field"><label>Nouvelle valeur</label><input class="sim-valeur" required inputmode="decimal"></div>
      <div class="field"><label>Origine</label><select class="sim-origin">${Object.entries(ORIGINS).map(([k, l]) => html`<option value="${k}">${l}</option>`)}</select></div>
      <div class="field"><label>Source</label><input class="sim-source" placeholder="plan, courrier, essai…"></div></div>`;
  }

  function list(s) {
    if (!s.scenarios.length) return html`<div class="card empty"><p>Aucun scénario dans ce projet.</p></div>`;
    return html`<section class="card"><h2>Scénarios</h2><div class="table-box"><table><thead><tr><th>Scénario</th><th>Ouvrage</th><th>Changements</th><th>Vérifications base → scénario</th><th></th></tr></thead><tbody>
      ${s.scenarios.map(({ scenario: sc, calcule, resume: r }) => html`<tr${sc.id === selected ? html` class="selected"` : ""}>
        <td><strong>${sc.titre}</strong><br><span class="hint mono">${sc.id}</span></td><td>${sc.ouvrage}</td>
        <td>${sc.changements.map((c) => html`<div class="mono">${c.cible} = ${String(c.valeur?.value ?? c.valeur)}</div>`)}</td>
        <td>${calcule ? html`${r.checks_base[0]}/${r.checks_base[1]} → ${r.checks_scenario[0]}/${r.checks_scenario[1]}
          ${r.devenues_non_conformes.length ? html` <span class="badge error">${r.devenues_non_conformes.length} devenue(s) non satisfaite(s)</span>` : ""}` : html`<span class="hint">à calculer</span>`}</td>
        <td><button type="button" data-run="${sc.id}">Calculer</button> ${calcule ? html`<button type="button" data-sel="${sc.id}">Voir</button>` : ""}
          <button type="button" data-del="${sc.id}">Supprimer</button></td></tr>`)}
    </tbody></table></div></section>`;
  }

  function lignesTable(rows) {
    return html`<div class="table-box"><table><thead><tr><th>Étape</th><th>Titre</th><th>Base</th><th>Scénario</th><th>Écart</th><th>Verdict base</th><th>Verdict scénario</th></tr></thead><tbody>
      ${rows.map((l) => html`<tr${l.check_change === "devenu_non_conforme" ? html` class="error"` : ""}>
        <td class="mono">${l.id}</td><td>${l.title}<br><span class="hint">${KINDS[l.kind]}${l.reference ? ` · ${l.reference}` : ""}</span></td>
        ${cell(l.base, l.unit)}${cell(l.scenario, l.unit)}<td class="num">${pct(l.delta_pct)}</td>
        <td>${verdict(l.ok_base)}</td><td>${verdict(l.ok_scenario)}</td></tr>`)}
    </tbody></table></div>`;
  }

  function detail(pid, r) {
    const c = r.comparaison;
    const sid = r.scenario.id;
    const byId = Object.fromEntries(c.lignes.map((l) => [l.id, l]));
    const indic = c.lignes.filter((l) => l.indicateur);
    const chapters = new Map();
    c.lignes.forEach((l) => chapters.set(l.chapter, [...(chapters.get(l.chapter) ?? []), l]));
    const file = (path, label) => html`<a class="button" href="${api.scenarioFileUrl(pid, sid, path)}" download>${label}</a>`;
    return html`<section class="card" id="sim-detail"><h2>${r.scenario.titre}</h2>
      ${r.scenario.question ? html`<p><em>${r.scenario.question}</em></p>` : ""}
      <div class="table-box"><table><thead><tr><th>Valeur</th><th>Base</th><th>Scénario</th><th>Origine du scénario</th></tr></thead><tbody>
        ${r.changements.map((ch) => html`<tr><td class="mono">${ch.cible}</td><td>${val(ch.base.value, ch.base.unit)} <span class="hint">${ch.base.label ?? ""}</span></td>
          <td>${val(ch.scenario.value, ch.scenario.unit)}</td><td class="hint">${ch.scenario.label}${ch.scenario.source ? ` · ${ch.scenario.source}` : ""}</td></tr>`)}
      </tbody></table></div>
      <p>Vérifications satisfaites : base ${c.checks_base[0]}/${c.checks_base[1]}, scénario ${c.checks_scenario[0]}/${c.checks_scenario[1]}.
        Étapes : ${c.n_modifies} modifiée(s), ${c.n_ajoutes} apparue(s), ${c.n_retires} disparue(s).</p>
      ${c.devenues_non_conformes.length ? html`<h3>Devenues non satisfaites</h3><ul>${c.devenues_non_conformes.map((id) => html`<li class="mono">${id} – ${byId[id]?.title ?? ""}</li>`)}</ul>` : ""}
      ${c.devenues_conformes.length ? html`<h3>Devenues satisfaites</h3><ul>${c.devenues_conformes.map((id) => html`<li class="mono">${id} – ${byId[id]?.title ?? ""}</li>`)}</ul>` : ""}
      ${indic.length ? html`<h3>Résultats clés</h3>${lignesTable(indic)}` : ""}
      <h3>Chaîne des conséquences</h3>
      ${[...chapters.entries()].map(([ch, rows]) => html`<details><summary>${ch === null ? "Non classé" : `Chapitre ${ch} – ${r.chapitres?.[ch] ?? ""}`} (${rows.length})</summary>${lignesTable(rows)}</details>`)}
      <p>${r.fichier_docx ? file(r.fichier_docx, "Note de comparaison (Word)") : ""}
        ${Object.entries(r.notes ?? {}).map(([k, path]) => file(path, `Note de calcul ${RUNS[k] ?? k}`))}</p>
      <p class="hint">Durée du calcul : ${Object.entries(r.runtime_s ?? {}).map(([k, t]) => `${RUNS[k] ?? k} ${number(t, 2)} s`).join(", ")}.</p></section>`;
  }

  async function mount(main) {
    if (ctx.needProject(main, "simulation")) return;
    const p = ctx.wf.data;
    main.innerHTML = html`${ctx.header(main, "simulation")}<div id="wf-errors"></div><div id="sim-body"><p class="hint">Chargement…</p></div>`;
    const box = main.querySelector("#wf-errors");
    const body = main.querySelector("#sim-body");
    let s;
    let r = null;
    try {
      s = await api.getSimulation(p.id);
      if (selected && s.scenarios.some((x) => x.scenario.id === selected && x.calcule)) r = (await api.getScenario(p.id, selected)).resultat;
    } catch (e) {
      box.innerHTML = ctx.errorBox(e);
      return;
    }
    if (!s.ouvrages.length) {
      body.innerHTML = html`<div class="card empty"><p>Ajouter d'abord un ouvrage (étape « Ouvrages »).</p></div>`;
      return;
    }
    body.innerHTML = html`${list(s)}${r ? detail(p.id, r) : ""}${form(s)}`;
    const redraw = () => mount(main);
    const busy = (b) => { b.disabled = true; b.textContent = "Calcul…"; };
    body.querySelectorAll("[data-sel]").forEach((b) => b.addEventListener("click", () => { selected = b.dataset.sel; redraw(); }));
    body.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", async () => {
      busy(b);
      try { await api.runScenario(p.id, b.dataset.run); selected = b.dataset.run; redraw(); } catch (e) { box.innerHTML = ctx.errorBox(e); redraw(); }
    }));
    body.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      try { await api.deleteScenario(p.id, b.dataset.del); if (selected === b.dataset.del) selected = null; redraw(); } catch (e) { box.innerHTML = ctx.errorBox(e); }
    }));
    const rows = body.querySelector("#sim-rows");
    const ouvrage = body.querySelector("#sim-ouvrage");
    ouvrage?.addEventListener("change", () => { rows.innerHTML = String(row(s, ouvrage.value)); });
    body.querySelector("#sim-add")?.addEventListener("click", () => rows.insertAdjacentHTML("beforeend", String(row(s, ouvrage.value))));
    body.querySelector("#sim-new")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const sc = {
        id: body.querySelector("#sim-id").value.trim(),
        titre: body.querySelector("#sim-titre").value.trim(),
        question: body.querySelector("#sim-question").value.trim(),
        ouvrage: ouvrage.value,
        changements: [...rows.querySelectorAll(".sim-row")].map((el) => {
          const cible = el.querySelector(".sim-cible");
          const unit = cible.selectedOptions[0]?.dataset.unit || undefined;
          return { cible: cible.value, valeur: { value: parse(el.querySelector(".sim-valeur").value), unit,
            origin: el.querySelector(".sim-origin").value, source: el.querySelector(".sim-source").value.trim() } };
        }),
      };
      const btn = ev.submitter;
      if (btn) busy(btn);
      try {
        await api.saveScenario(p.id, sc, false);
        await api.runScenario(p.id, sc.id);
        selected = sc.id;
        redraw();
      } catch (e) {
        box.innerHTML = ctx.errorBox(e);
        if (btn) { btn.disabled = false; btn.textContent = "Enregistrer et calculer"; }
      }
    });
  }

  return { mount };
}
