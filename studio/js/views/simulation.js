// Step « Scénarios » (docs/spec_simulation.md §6, §8): « et si… ? ». Ready-made scenarios first
// (config/simulation.yaml `prets`), then the engineer's own: every value of the ouvrage in one table,
// type the new ones. The engine computes the base and the scenario, and every step of the note that
// moves is shown side by side. The screen computes nothing: every number comes from the engine.

import * as api from "../api.js";
import { badge, html, number, quantity } from "../format.js";

const ORIGINS = { user: "valeur saisie", demo: "hypothèse DEMO", plan: "lu sur le plan", owner: "donnée du maître d'ouvrage" };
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
/** Text of an input field: the exact value, decimal comma, never rounded. */
const typed = (x) => (typeof x === "number" ? String(x).replace(".", ",") : typeof x === "boolean" ? (x ? "oui" : "non") : String(x ?? ""));
/** A number right-aligned; a text (iteration summary…) wrapped in a narrow cell. */
const cell = (x, unit, limit) => {
  const lim = limit === undefined ? "" : html`<br><span class="hint">limite ${val(limit, unit)}</span>`;
  return typeof x === "number" ? html`<td class="num">${val(x, unit)}${lim}</td>` : html`<td class="sim-text">${val(x, unit)}${lim}</td>`;
};
const slug = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48).replace(/-+$/, "");

/** View factory: `ctx` gives the helpers of workflow.js (header, needProject, errorBox, wf, refresh). */
export function makeSimulation(ctx) {
  let pid = null; // project of the three states below
  let selected = null; // scenario whose comparison is shown
  let draft = null; // form: {id, titre, question, ouvrage, changes: Map(path -> {value, origin, source}), saved}
  let message = null; // error kept over a redraw

  const allValues = (s) => Object.values(s.valeurs).flat();
  const info = (s, path) => allValues(s).find((v) => v.path === path);
  const label = (s, path) => info(s, path)?.libelle ?? path;
  const changeLine = (s, c) => {
    const v = info(s, c.cible);
    const x = c.valeur?.value ?? c.valeur;
    return html`<div>${label(s, c.cible)} : ${v ? val(v.value, v.unit) : "?"} → <strong>${val(x, v?.unit)}</strong></div>`;
  };
  const ouvrageName = (s, oid) => s.ouvrages.find((o) => o.id === oid)?.name || oid;
  /** Ouvrages with at least one typed value (a pipe drawn from a profile file has none). */
  const editable = (s) => s.ouvrages.filter((o) => s.valeurs[o.id]?.length);

  const draftOf = (sc, saved) => ({ id: sc?.id ?? null, titre: sc?.titre ?? "", question: sc?.question ?? "", ouvrage: sc?.ouvrage ?? null, saved,
    changes: new Map((sc?.changements ?? []).map((c) => [c.cible, typeof c.valeur === "object" && c.valeur !== null
      ? { value: c.valeur.value, origin: c.valeur.origin ?? "user", source: c.valeur.source ?? "" } : { value: c.valeur, origin: "user", source: "" }])) });

  function status(x) {
    if (!x.calcule) return html`<span class="hint">à calculer</span>`;
    const r = x.resume;
    return html`${r.checks_base[0]}/${r.checks_base[1]} → ${r.checks_scenario[0]}/${r.checks_scenario[1]}
      ${r.devenues_non_conformes.length ? html`<br><span class="badge error">${r.devenues_non_conformes.length} devenue(s) non satisfaite(s)</span>` : ""}
      ${r.devenues_conformes.length ? html`<br><span class="badge ok">${r.devenues_conformes.length} devenue(s) satisfaite(s)</span>` : ""}
      ${x.perime ? html`<br><span class="badge warning">projet modifié : à recalculer</span>` : ""}`;
  }

  const HEAD = html`<thead><tr><th>Question</th><th>Ouvrage</th><th>Ce qui change</th><th>Vérifications base → scénario</th><th></th></tr></thead>`;
  const what = (sc) => html`<strong>${sc.titre}</strong>${sc.question ? html`<br><span class="hint">${sc.question}</span>` : ""}`;

  function savedList(s) {
    if (!s.scenarios.length) return "";
    const todo = s.scenarios.filter((x) => !x.calcule || x.perime).length;
    return html`<section class="card"><h2>Scénarios du projet (${s.scenarios.length})</h2>
      ${todo ? html`<p><button type="button" class="primary" data-all="saved">Tout calculer (${todo})</button></p>` : ""}
      <div class="table-box"><table class="sim-list">${HEAD}<tbody>
      ${s.scenarios.map((x) => html`<tr${x.scenario.id === selected ? html` class="selected"` : ""}>
        <td>${what(x.scenario)}</td><td>${ouvrageName(s, x.scenario.ouvrage)}</td>
        <td>${x.scenario.changements.map((c) => changeLine(s, c))}</td><td>${status(x)}</td>
        <td class="sim-actions">${x.calcule ? html`<button type="button" class="primary" data-sel="${x.scenario.id}">Voir les détails</button>` : ""}
          <button type="button" data-run="${x.scenario.id}">${x.calcule ? "Recalculer" : "Calculer"}</button>
          <button type="button" data-edit="${x.scenario.id}">Modifier les valeurs</button>
          <button type="button" data-del="${x.scenario.id}">Supprimer</button></td></tr>`)}
    </tbody></table></div></section>`;
  }

  function readyList(s) {
    const ready = s.prets ?? [];
    if (!ready.length) return "";
    const groups = s.ouvrages.map((o) => [o, ready.filter((r) => r.ouvrage === o.id)]).filter(([, l]) => l.length);
    return html`<section class="card"><h2>Scénarios prêts (${ready.length})</h2>
      <p class="hint">Des questions courantes, avec des variations DEMO. « Calculer » lance le scénario tel quel ; « Modifier les valeurs » permet de changer les nombres avant.</p>
      ${groups.map(([o, l], i) => html`<details${i === 0 ? html` open` : ""}><summary>${o.name || o.id} (${l.length})</summary>
        <div class="table-box"><table class="sim-list">${HEAD}<tbody>${l.map((sc) => html`<tr><td>${what(sc)}</td><td>${o.name || o.id}</td>
          <td>${sc.changements.map((c) => changeLine(s, c))}</td><td><span class="hint">à calculer</span></td>
          <td class="sim-actions"><button type="button" class="primary" data-ready="${sc.id}">Calculer</button>
            <button type="button" data-edit-ready="${sc.id}">Modifier les valeurs</button></td></tr>`)}</tbody></table></div>
        <p><button type="button" data-all="${o.id}">Calculer les ${l.length} scénarios de cet ouvrage</button></p></details>`)}</section>`;
  }

  function valueInput(v, c) {
    const now = c ? typed(c.value) : "";
    if (v.choix?.length) {
      return html`<select class="sim-valeur" aria-label="Nouvelle valeur : ${v.libelle}"><option value="">inchangé</option>${v.choix.map((x) =>
        html`<option value="${typed(x)}"${c && typed(x) === now ? html` selected` : ""}>${typed(x)}</option>`)}</select>`;
    }
    return html`<input class="sim-valeur" aria-label="Nouvelle valeur : ${v.libelle}" value="${now}" placeholder="inchangé" autocomplete="off">`;
  }

  function form(s) {
    const list = editable(s);
    if (!list.length) return html`<section class="card empty"><p>Les ouvrages de ce projet viennent de fichiers (profil en long, réseau) : aucune valeur à changer ici pour l'instant.</p></section>`;
    const d = draft ?? draftOf(null, false);
    const oid = list.some((o) => o.id === d.ouvrage) ? d.ouvrage : list[0].id;
    return html`<section class="card" id="sim-form"><h2>${d.saved ? `Modifier : ${d.titre}` : d.titre ? `À partir de : ${d.titre}` : "Votre scénario"}</h2>
      <p class="hint">Écrivez la nouvelle valeur seulement sur les lignes à changer. Le projet n'est pas modifié : le moteur calcule une copie « base » et une copie « scénario ».</p>
      <form id="sim-new"><div class="fields">
        <div class="field"><label for="sim-ouvrage">Ouvrage</label><select id="sim-ouvrage"${d.saved ? html` disabled` : ""}>${list.map((o) => html`<option value="${o.id}"${o.id === oid ? html` selected` : ""}>${o.name || o.id}</option>`)}</select></div>
        <div class="field"><label for="sim-titre">Titre</label><input id="sim-titre" required value="${d.titre}" placeholder="Hauteur d'eau 3,20 m"></div>
        <div class="field"><label for="sim-question">Question (facultatif)</label><input id="sim-question" value="${d.question}" placeholder="Et si la hauteur d'eau passe à 3,20 m ?"></div></div>
        <div class="table-box"><table class="sim-values"><thead><tr><th>Valeur</th><th>Aujourd'hui (base)</th><th>Nouvelle valeur</th><th>Unité</th><th>Origine</th><th>Source</th></tr></thead><tbody>
          ${s.valeurs[oid].map((v) => {
            const c = d.changes.get(v.path);
            return html`<tr data-path="${v.path}" data-unit="${v.unit ?? ""}"${c ? html` class="selected"` : ""}><td>${v.libelle}</td><td>${val(v.value, v.unit)}<br><span class="hint">${v.label}</span></td>
              <td>${valueInput(v, c)}</td><td>${v.unit}</td>
              <td><select class="sim-origin" aria-label="Origine : ${v.libelle}">${Object.entries(ORIGINS).map(([k, l]) => html`<option value="${k}"${k === (c?.origin ?? "user") ? html` selected` : ""}>${l}</option>`)}</select></td>
              <td><input class="sim-source" aria-label="Source : ${v.libelle}" value="${c?.source ?? ""}" placeholder="plan, courrier…"></td></tr>`;
          })}</tbody></table></div>
        <p><button type="submit" class="primary">Enregistrer et calculer</button>
          ${draft ? html` <button type="button" id="sim-cancel">Annuler</button>` : ""}</p>
      </form></section>`;
  }

  function lignesTable(rows) {
    return html`<div class="table-box"><table><thead><tr><th>Étape</th><th>Titre</th><th>Base</th><th>Scénario</th><th>Écart</th><th>Verdict base</th><th>Verdict scénario</th></tr></thead><tbody>
      ${rows.map((l) => {
        const lim = (l.limite_base ?? null) !== (l.limite_scenario ?? null); // the limit of the check moved
        return html`<tr${l.check_change === "devenu_non_conforme" ? html` class="error"` : ""}>
        <td class="mono">${l.id}</td><td>${l.title}<br><span class="hint">${KINDS[l.kind]}${l.reference ? ` · ${l.reference}` : ""}</span></td>
        ${cell(l.base, l.unit, lim ? l.limite_base : undefined)}${cell(l.scenario, l.unit, lim ? l.limite_scenario : undefined)}<td class="num">${pct(l.delta_pct)}</td>
        <td>${verdict(l.ok_base)}</td><td>${verdict(l.ok_scenario)}</td></tr>`;
      })}
    </tbody></table></div>`;
  }

  function detail(s, r) {
    const c = r.comparaison;
    const sid = r.scenario.id;
    const byId = Object.fromEntries(c.lignes.map((l) => [l.id, l]));
    const indic = c.lignes.filter((l) => l.indicateur);
    const chapters = new Map();
    c.lignes.forEach((l) => chapters.set(l.chapter, [...(chapters.get(l.chapter) ?? []), l]));
    const file = (path, text) => html`<a class="button" href="${api.scenarioFileUrl(pid, sid, path)}" download>${text}</a> `;
    return html`<section class="card" id="sim-detail"><h2>Détails : ${r.scenario.titre}</h2>
      ${r.scenario.question ? html`<p><em>${r.scenario.question}</em></p>` : ""}
      ${r.perime ? html`<p class="errors warning" role="status">Le projet a changé depuis ce calcul : cliquez « Recalculer ».</p>` : ""}
      <div class="table-box"><table><thead><tr><th>Valeur changée</th><th>Base</th><th>Scénario</th><th>Origine du scénario</th></tr></thead><tbody>
        ${r.changements.map((ch) => html`<tr><td>${label(s, ch.cible)}</td><td>${val(ch.base.value, ch.base.unit)} <span class="hint">${ch.base.label ?? ""}</span></td>
          <td><strong>${val(ch.scenario.value, ch.scenario.unit)}</strong></td><td class="hint">${ch.scenario.label}${ch.scenario.source ? ` · ${ch.scenario.source}` : ""}</td></tr>`)}
      </tbody></table></div>
      <p>Vérifications satisfaites : base ${c.checks_base[0]}/${c.checks_base[1]}, scénario ${c.checks_scenario[0]}/${c.checks_scenario[1]}.
        Étapes : ${c.n_modifies} modifiée(s), ${c.n_ajoutes} apparue(s), ${c.n_retires} disparue(s).</p>
      ${c.devenues_non_conformes.length ? html`<h3>Devenues non satisfaites</h3><ul>${c.devenues_non_conformes.map((id) => html`<li><span class="mono">${id}</span> – ${byId[id]?.title ?? ""}</li>`)}</ul>` : ""}
      ${c.devenues_conformes.length ? html`<h3>Devenues satisfaites</h3><ul>${c.devenues_conformes.map((id) => html`<li><span class="mono">${id}</span> – ${byId[id]?.title ?? ""}</li>`)}</ul>` : ""}
      ${indic.length ? html`<h3>Résultats clés</h3>${lignesTable(indic)}` : ""}
      <h3>Toutes les étapes qui bougent</h3>
      ${c.lignes.length ? "" : html`<p class="hint">Aucune étape ne bouge : ce changement est sans effet sur cet ouvrage.</p>`}
      ${[...chapters.entries()].map(([ch, rows]) => html`<details><summary>${ch === null ? "Non classé" : `Chapitre ${ch} – ${r.chapitres?.[ch] ?? ""}`} (${rows.length})</summary>${lignesTable(rows)}</details>`)}
      <p>${r.fichier_docx ? file(r.fichier_docx, "Note de comparaison (Word)") : ""}
        ${Object.entries(r.notes ?? {}).map(([k, path]) => file(path, `Note de calcul ${RUNS[k] ?? k}`))}</p>
      <p class="hint">Durée du calcul : ${Object.entries(r.runtime_s ?? {}).map(([k, t]) => `${RUNS[k] ?? k} ${number(t, 2)} s`).join(", ")}.</p></section>`;
  }

  async function mount(main, scrollTo = null) {
    if (ctx.needProject(main, "simulation")) return;
    const p = ctx.wf.data;
    if (pid !== p.id) { pid = p.id; selected = null; draft = null; message = null; }
    if (!scrollTo) main.innerHTML = html`${ctx.header(main, "simulation")}<div id="wf-errors"></div><div id="sim-body"><p class="hint">Chargement…</p></div>`;
    const box = main.querySelector("#wf-errors");
    const body = main.querySelector("#sim-body");
    const here = () => body.isConnected && pid === p.id; // false when the engineer opened another page meanwhile
    let s;
    let r = null;
    try {
      s = await api.getSimulation(p.id);
      const done = s.scenarios.filter((x) => x.calcule).map((x) => x.scenario.id);
      if (!done.includes(selected)) selected = done[0] ?? null; // the details of a result are shown at once
      if (selected) r = (await api.getScenario(p.id, selected)).resultat;
    } catch (e) {
      box.innerHTML = ctx.errorBox(e);
      return;
    }
    if (!here()) return;
    box.innerHTML = message ? ctx.errorBox(message) : "";
    message = null;
    if (!s.ouvrages.length) {
      body.innerHTML = html`<div class="card empty"><p>Ajouter d'abord un ouvrage (étape « Ouvrages »).</p></div>`;
      return;
    }
    body.innerHTML = html`${savedList(s)}${r ? detail(s, r) : ""}${readyList(s)}${form(s)}`;
    if (scrollTo) main.querySelector(scrollTo)?.scrollIntoView({ block: "start" });

    /** Save (when given) and calculate `jobs` = [{scenario?, sid, remplacer}] one by one, with a visible clock. */
    const runAll = async (b, jobs, after = () => {}) => {
      body.querySelectorAll("button, input, select").forEach((x) => { x.disabled = true; });
      const t0 = Date.now();
      let i = 0;
      const tick = () => {
        const text = `Calcul en cours${jobs.length > 1 ? ` ${i + 1}/${jobs.length}` : ""}… ${Math.round((Date.now() - t0) / 1000)} s`;
        b.textContent = text;
      };
      tick();
      const clock = setInterval(tick, 1000);
      const errors = [];
      let ok = null;
      for (; i < jobs.length; i += 1) {
        if (!here()) break; // page left: the calculation under way ends, the next ones are not started
        tick();
        const j = jobs[i];
        try {
          if (j.scenario) await api.saveScenario(p.id, j.scenario, Boolean(j.remplacer));
          if (draft?.id === j.sid) draft.saved = true; // saved but refused by the engine: corrected, not duplicated
          await api.runScenario(p.id, j.sid);
          ok ??= j.sid;
        } catch (e) { errors.push(...(e.messages ?? [String(e)]).map((m) => (jobs.length > 1 ? `${j.sid} : ${m}` : m))); }
      }
      clearInterval(clock);
      if (ok) selected = ok;
      if (errors.length) message = { messages: errors };
      else after();
      if (ctx.wf.pid === p.id) await ctx.refresh().catch(() => {}); // count of the menu
      if (here()) mount(main, errors.length ? "#wf-errors" : "#sim-detail");
    };
    const job = (sc) => ({ scenario: sc, sid: sc.id });
    const on = (sel, fn) => body.querySelectorAll(sel).forEach((b) => b.addEventListener("click", () => fn(b)));
    on("[data-sel]", (b) => { selected = b.dataset.sel; mount(main, "#sim-detail"); });
    on("[data-run]", (b) => runAll(b, [{ sid: b.dataset.run }]));
    on("[data-ready]", (b) => runAll(b, [job(s.prets.find((x) => x.id === b.dataset.ready))]));
    on("[data-all]", (b) => runAll(b, b.dataset.all === "saved"
      ? s.scenarios.filter((x) => !x.calcule || x.perime).map((x) => ({ sid: x.scenario.id }))
      : s.prets.filter((x) => x.ouvrage === b.dataset.all).map(job)));
    on("[data-edit]", (b) => { draft = draftOf(s.scenarios.find((x) => x.scenario.id === b.dataset.edit).scenario, true); mount(main, "#sim-form"); });
    on("[data-edit-ready]", (b) => { draft = draftOf(s.prets.find((x) => x.id === b.dataset.editReady), false); mount(main, "#sim-form"); });
    on("#sim-cancel", () => { draft = null; mount(main, "#sim-form"); });
    on("[data-del]", async (b) => {
      if (!window.confirm("Supprimer ce scénario et son résultat ?")) return;
      try {
        await api.deleteScenario(p.id, b.dataset.del);
        if (selected === b.dataset.del) selected = null;
        if (draft?.id === b.dataset.del) draft = null;
        await ctx.refresh();
      } catch (e) { message = e; }
      if (here()) mount(main, "#sim-body");
    });

    const f = body.querySelector("#sim-new");
    f?.querySelector("#sim-ouvrage").addEventListener("change", (ev) => {
      draft = { ...draftOf(null, false), titre: f.querySelector("#sim-titre").value, question: f.querySelector("#sim-question").value, ouvrage: ev.target.value };
      mount(main, "#sim-form");
    });
    // The title follows the values typed until the engineer writes their own; a question about other numbers is dropped.
    let autoTitle = f?.querySelector("#sim-titre").value;
    const autoQuestion = f?.querySelector("#sim-question").value;
    const retitle = () => {
      const title = f.querySelector("#sim-titre");
      const question = f.querySelector("#sim-question");
      if (title.value === autoTitle) {
        autoTitle = [...f.querySelectorAll("tr[data-path]")].filter((tr) => tr.querySelector(".sim-valeur").value.trim() !== "").map((tr) => {
          const v = info(s, tr.dataset.path);
          return `${v.libelle.replace(/ \(0 = .*\)$/, "")} ${val(v.value, v.unit)} → ${val(parse(tr.querySelector(".sim-valeur").value), v.unit)}`;
        }).join(", ");
        title.value = autoTitle;
      }
      if (question.value === autoQuestion) question.value = "";
    };
    f?.querySelectorAll("tr[data-path]").forEach((tr) => tr.querySelector(".sim-valeur").addEventListener("input", (ev) => {
      tr.classList.toggle("selected", ev.target.value.trim() !== "");
      const o = tr.querySelector(".sim-origin"); // a number typed by hand is no longer the DEMO one, nor its source
      if (o.value === "demo") { o.value = "user"; tr.querySelector(".sim-source").value = ""; }
      retitle();
    }));
    f?.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const titre = f.querySelector("#sim-titre").value.trim();
      const changements = [...f.querySelectorAll("tr[data-path]")].filter((tr) => tr.querySelector(".sim-valeur").value.trim() !== "").map((tr) => ({
        cible: tr.dataset.path,
        valeur: { value: parse(tr.querySelector(".sim-valeur").value), unit: tr.dataset.unit, origin: tr.querySelector(".sim-origin").value, source: tr.querySelector(".sim-source").value.trim() },
      }));
      if (!changements.length) {
        box.innerHTML = ctx.errorBox({ messages: ["Écrivez au moins une nouvelle valeur dans le tableau."] });
        box.scrollIntoView({ block: "center" });
        return;
      }
      const taken = new Set(s.scenarios.map((x) => x.scenario.id));
      let id = draft?.saved ? draft.id : slug(titre) || "scenario";
      if (!draft?.saved) for (let n = 2, base = id; taken.has(id); n += 1) id = `${base}-${n}`;
      const sc = { id, titre, question: f.querySelector("#sim-question").value.trim(), ouvrage: f.querySelector("#sim-ouvrage").value, changements };
      const saved = Boolean(draft?.saved);
      draft = draftOf(sc, saved); // what was typed stays in the form when the engine refuses it
      runAll(ev.submitter ?? f.querySelector("[type=submit]"), [{ scenario: sc, sid: id, remplacer: saved }], () => { draft = null; });
    });
  }

  return { mount(main) { mount(main); } }; // not async itself: the router keeps what mount returns as cleanup
}
