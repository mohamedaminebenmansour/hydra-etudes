// Réseau depuis la carte, pieces shared by the views of the group (spec_M13 §9, step R9). The project being edited is
// held by the server (GET /api/carte); the calculation, the design and the deliverables are computed by the engine on
// the server and kept until the project changes. No engineering here: every number is a value sent by the server.
// Every view carries the Assistant panel (rules texts without click; the model only on « Demander »).

import { carteGet, cartePost, getAssistantStatus } from "../api.js";
import { html, number } from "../format.js";
import { networkMap } from "../viz/netedit.js";

export const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

/** Data of the group, kept between the views: contract (project), checks, calc, design (each with its revision). */
export const rc = { data: null, checks: null, calc: null, design: null, background: null };

export const T = () => rc.data.meta.labels;

export async function loadCarte(fresh = false) {
  if (fresh || !rc.data) rc.data = await carteGet();
  return rc.data;
}

/** New contract after an edit: the results of the former revision are dropped. */
export function setCarte(d) {
  rc.data = d;
  for (const k of ["checks", "calc", "design"]) if (rc[k] && rc[k].revision !== d.revision) rc[k] = null;
}

const current = (key) => rc[key] && rc[key].revision === rc.data.revision;

export async function loadChecks() {
  if (!current("checks")) rc.checks = await carteGet("/checks");
  return rc.checks;
}
export async function loadCalc() {
  if (!current("calc")) rc.calc = await carteGet("/calc");
  return rc.calc;
}
export async function loadDesign() {
  if (!current("design")) rc.design = await carteGet("/design");
  return rc.design;
}

export const errorsBlock = (error) => html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;

export const sourceName = (s) => (s ? T().sources[s] ?? s : T().common.none);
export const kindName = (k) => T().kinds[k] ?? k;

/** Background of the map: asked to the tile server only after a click, at each opening of the view. */
export function backgroundBox(box, map) {
  const M = T().map;
  const layers = rc.data.meta.layers;
  if (rc.data.project.crs_epsg === null) {
    box.innerHTML = html`<p class="hint">${M.local}</p>`;
    return;
  }
  box.innerHTML = html`<div class="map-consent rc-consent"><button type="button" class="rc-show">${M.show}</button>
    <p class="hint">${M.consent}</p><p class="hint rc-tile-error" role="status"></p></div>
    <label class="rc-layer" hidden>${M.background}
      <select>${layers.map((l, i) => html`<option value="${i}">${l.name}</option>`)}<option value="-1">${M.no_background}</option></select></label>`;
  const select = box.querySelector("select");
  box.querySelector(".rc-show").addEventListener("click", () => { // the only way to the tile servers in this group
    box.querySelector(".rc-consent").hidden = true;
    box.querySelector(".rc-layer").hidden = false;
    map.setBackground(layers[0]);
  });
  select.addEventListener("change", () => map.setBackground(Number(select.value) < 0 ? null : layers[Number(select.value)]));
}

/** Read-only map of the project (Contrôles, Altitudes, Demandes, Calcul, Dimensionnement) with its background box. */
export function viewMap(box, project, { height = 440, onSelect } = {}) {
  box.innerHTML = html`<div class="rc-map-box"></div><div class="rc-bg-box"></div>`;
  const map = networkMap(box.querySelector(".rc-map-box"), { meta: rc.data.meta, project, height, onSelect,
    onTileError: () => { const e = box.querySelector(".rc-tile-error"); if (e) e.textContent = T().map.tiles_failed; } });
  backgroundBox(box.querySelector(".rc-bg-box"), map);
  if (rc.data.plan?.fit) map.setPlan(rc.data.plan);
  return map;
}

/* Assistant panel ----------------------------------------------------------------------------- */

const answers = []; // kept in this tab

function answerBlock(A, item, onFixed) {
  if (item.error) return errorsBlock({ messages: item.error });
  const a = item.answer;
  return html`<div class="nr-answer">
    <p>${a.text}</p>
    <p class="nr-by"><span class="badge engine">${fill(A.by, { by: a.answered_by })}</span>
      ${a.elapsed_s ? html`<span class="hint">${fill(A.seconds, { s: number(a.elapsed_s, 1) })}</span>` : ""}
      <span class="hint">${a.label}</span></p>
    ${a.notice ? html`<p class="verdict warning nr-notice"><strong>${A.notice} :</strong> ${a.notice}</p>` : ""}
    ${a.rejected?.length ? html`<p class="hint">${fill(A.rejected, { numbers: a.rejected.join(", ") })}</p>` : ""}
    ${a.reason ? html`<p class="hint">${a.reason}</p>` : ""}
    ${a.actions?.length ? html`<p><strong>${A.actions_title}</strong></p><p class="rc-actions">${a.actions.map((x) => html`
      <button type="button" class="primary" data-fix="${JSON.stringify(x.action)}">${x.label}</button> `)}</p>` : ""}</div>`;
}

/** Panel in `box`: rules explanations of the checks (no click needed), question to the assistant (click only). */
export function assistantPanel(box, onFixed) {
  const A = T().assistant;
  box.innerHTML = html`<details class="card nr-assistant rc-assistant">
    <summary><strong>${A.title}</strong> <span class="hint">${A.open}</span></summary>
    <p class="nr-status hint"></p>
    <h3>${A.rules_title}</h3><div class="rc-rules"><p class="hint loading">…</p></div>
    <p class="nr-examples">${A.examples.map((q) => html`<button type="button" class="ghost" data-example="${q}">${q}</button> `)}</p>
    <form class="nr-ask"><label class="visually-hidden" for="rc-question">${A.placeholder}</label>
      <textarea id="rc-question" rows="2" placeholder="${A.placeholder}"></textarea>
      <p><button type="submit" class="primary">${A.ask}</button></p></form>
    <div class="nr-wait" hidden role="status"><p class="loading">${A.waiting}</p><p class="hint">${A.waiting_hint}</p></div>
    <ol class="nr-answers"></ol></details>`;
  const panel = box.querySelector("details");
  const list = box.querySelector(".nr-answers");
  const text = box.querySelector("textarea");
  const wait = box.querySelector(".nr-wait");
  const draw = () => {
    list.innerHTML = html`${answers.slice().reverse().map((x) => html`<li>
      <p class="nr-question"><strong>${A.you} :</strong> ${x.question}</p>${answerBlock(A, x)}</li>`)}`;
  };
  const rules = async () => { // texts of the rules: no model, no click
    try {
      const c = await loadChecks();
      const shown = box.querySelector(".rc-rules");
      shown.innerHTML = c.findings.length ? html`<ul>${c.findings.map((f) => html`<li><strong>${T().severity[f.severity]}</strong> ${f.message}
        <span class="hint">${c.explanations[f.code]}</span></li>`)}</ul>` : html`<p class="hint">${A.no_findings}</p>`;
    } catch (error) {
      box.querySelector(".rc-rules").innerHTML = errorsBlock(error);
    }
  };
  rules();
  panel.addEventListener("toggle", () => { // the provider is read only when the user opens the panel
    if (!panel.open || panel.dataset.read) return;
    panel.dataset.read = "1";
    const line = box.querySelector(".nr-status");
    line.textContent = A.status_loading;
    getAssistantStatus().then((s) => {
      line.textContent = `${fill(A.status, { by: s.answered_by })}${s.notice ? ` — ${s.notice}` : ""}`;
    }).catch((error) => { line.textContent = (error.messages ?? [String(error)]).join(" "); });
  });
  box.querySelector(".nr-examples").addEventListener("click", (event) => {
    const q = event.target.closest("[data-example]")?.dataset.example;
    if (q) { text.value = q; text.focus(); }
  });
  box.querySelector("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = text.value.trim();
    if (!question) {
      text.setCustomValidity(T().messages.empty_question);
      text.reportValidity();
      return;
    }
    wait.hidden = false;
    const item = { question };
    try {
      item.answer = await cartePost("/assistant", { question });
    } catch (error) {
      item.error = error.messages ?? [String(error)];
    }
    answers.push(item);
    if (!box.isConnected) return;
    wait.hidden = true;
    text.value = "";
    draw();
  });
  text.addEventListener("input", () => text.setCustomValidity(""));
  list.addEventListener("click", async (event) => { // a fix proposed by the assistant: applied only on this click
    const b = event.target.closest("[data-fix]");
    if (!b) return;
    b.disabled = true;
    try {
      const d = await cartePost("/fix", { action: JSON.parse(b.dataset.fix) });
      setCarte(d);
      rc.checks = d.checks;
      onFixed?.();
    } catch (error) {
      b.insertAdjacentElement("afterend", Object.assign(document.createElement("span"), { className: "hint", textContent: (error.messages ?? [String(error)]).join(" ") }));
    }
  });
  if (answers.length) panel.open = true;
  draw();
}

/* View wrapper -------------------------------------------------------------------------------- */

/** View of the group: title, PROTOTYPE, lead, body drawn by `draw(body, d, redraw)`, Assistant panel. */
export const carteView = (key, draw) => ({
  mount(main, route) {
    let alive = true;
    let leave = null;
    main.innerHTML = html`<h1 tabindex="-1">${route.title ?? route.name}</h1>
      <p class="watermark-inline">…</p><p class="lead"></p>
      <div class="rc-body"><p class="hint loading" role="status">…</p></div><div class="rc-assistant-box"></div>`;
    const body = main.querySelector(".rc-body");
    const run = (fresh) => loadCarte(fresh).then(async (d) => {
      if (!alive) return;
      main.querySelector(".watermark-inline").textContent = d.meta.prototype;
      main.querySelector(".lead").textContent = d.meta.labels.views[key].lead;
      leave?.();
      body.innerHTML = html`<p class="hint loading" role="status">${d.meta.labels.common.loading}</p>`;
      try {
        leave = (await draw(body, d, () => run(false), () => alive)) ?? null;
      } catch (error) {
        if (!error.messages) console.error(error);
        if (alive) body.innerHTML = errorsBlock(error);
      }
      if (alive) assistantPanel(main.querySelector(".rc-assistant-box"), () => run(false));
    }).catch((error) => {
      if (!alive) return;
      if (!error.messages) console.error(error);
      body.innerHTML = errorsBlock(error);
    });
    run(false);
    return () => {
      alive = false;
      leave?.();
    };
  },
});

/** Small KPI tiles. */
export const kpis = (items) => html`<div class="rc-kpis">${items.map(([label, value, cls = ""]) => html`
  <div class="card rc-kpi ${cls}"><p class="label">${label}</p><p class="value">${value}</p></div>`)}</div>`;

export const table = (cols, rows) => html`<div class="table-box"><table class="aep-table">
  <thead><tr>${cols.map(([c, cls = ""]) => html`<th scope="col" class="${cls}">${c}</th>`)}</tr></thead>
  <tbody>${rows}</tbody></table></div>`;
