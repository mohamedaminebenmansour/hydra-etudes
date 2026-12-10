// Profil en long, pieces shared by the views of the group (spec_M14 §3, §7, step P7). The import being worked on (file,
// profiles read, corrections, answers, run) is held by the server (GET /api/profil); the study is computed by the engine
// in a background job. No engineering here: every number is a value sent by the server. Every view carries the
// Assistant panel (the model only on « Demander »; its name is shown as « provider · model »).

import { getAssistantStatus, profilGet, profilPost } from "../api.js";
import { html, number } from "../format.js";

export const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

/** Data of the group, kept between the views: the import (GET /api/profil) and the profile shown. */
export const pl = { data: null, current: null };

export const T = () => pl.data.meta.labels;

export async function loadProfil(fresh = false) {
  if (fresh || !pl.data) pl.data = await profilGet();
  return pl.data;
}

export function setProfil(d) {
  pl.data = d;
}

export const errorsBlock = (error) => html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;

/** Adds the html`` fragment `h` at the end of `el` (never a string built by hand). */
export function addHtml(el, h) {
  const t = document.createElement("template");
  t.innerHTML = String(h);
  el.append(t.content);
}

export const m1 = (x) => (typeof x === "number" ? number(x, 1) : "–");
export const m2 = (x) => (typeof x === "number" ? number(x, 2) : "–");

/** Small KPI tiles. */
export const kpis = (items) => html`<div class="rc-kpis">${items.map(([label, value, cls = ""]) => html`
  <div class="card rc-kpi ${cls}"><p class="label">${label}</p><p class="value">${value}</p></div>`)}</div>`;

export const table = (cols, rows) => html`<div class="table-box"><table class="aep-table">
  <thead><tr>${cols.map(([c, cls = ""]) => html`<th scope="col" class="${cls}">${c}</th>`)}</tr></thead>
  <tbody>${rows}</tbody></table></div>`;

/** The PL shown by the views 3-8: kept between the views, the first one of the run by default. */
export function currentPl(names) {
  if (!names.includes(pl.current)) pl.current = names[0] ?? null;
  return pl.current;
}

/* Assistant panel ----------------------------------------------------------------------------- */

const answers = []; // kept in this tab

function answerBlock(A, item) {
  if (item.error) return errorsBlock({ messages: item.error });
  const a = item.answer;
  return html`<div class="nr-answer">
    <p>${a.text}</p>
    <p class="nr-by"><span class="badge engine">${fill(A.by, { by: a.answered_by })}</span>
      ${a.elapsed_s ? html`<span class="hint">${fill(A.seconds, { s: number(a.elapsed_s, 1) })}</span>` : ""}
      <span class="hint">${a.label}</span></p>
    ${a.notice ? html`<p class="verdict warning nr-notice"><strong>${A.notice} :</strong> ${a.notice}</p>` : ""}
    ${a.rejected?.length ? html`<p class="hint">${fill(A.rejected, { numbers: a.rejected.join(", ") })}</p>` : ""}
    ${a.reason ? html`<p class="hint">${a.reason}</p>` : ""}</div>`;
}

/** Name of the model that will answer, « provider · model »: read as soon as the panel exists (no model is called). */
export async function assistantName() {
  const s = await getAssistantStatus();
  return { by: s.answered_by, notice: s.notice };
}

/** Panel in `box`: the rules text (no click needed), the name of the provider and model, a question (click only). */
export function assistantPanel(box, rules) {
  const A = T().assistant;
  box.innerHTML = html`<details class="card nr-assistant pl-assistant">
    <summary><strong>${A.title}</strong> <span class="hint">${A.open}</span></summary>
    <p class="nr-status hint">${A.status_loading}</p>
    <h3>${A.rules_title}</h3><p class="pl-rules">${rules || A.nothing}</p>
    <p class="nr-examples">${A.examples.map((q) => html`<button type="button" class="ghost" data-example="${q}">${q}</button> `)}</p>
    <form class="nr-ask"><label class="visually-hidden" for="pl-question">${A.placeholder}</label>
      <textarea id="pl-question" rows="2" placeholder="${A.placeholder}"></textarea>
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
  panel.addEventListener("toggle", () => { // the provider is read only when the user opens the panel
    if (!panel.open || panel.dataset.read) return;
    panel.dataset.read = "1";
    const line = box.querySelector(".nr-status");
    assistantName().then((s) => {
      line.textContent = `${fill(A.status, { by: s.by })}${s.notice ? ` — ${s.notice}` : ""}`;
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
      item.answer = await profilPost("/assistant", { question });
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
  if (answers.length) panel.open = true;
  draw();
}

/* View wrappers ------------------------------------------------------------------------------- */

/** View of the group: title, PROTOTYPE, lead, body drawn by `draw(body, d, redraw, alive)` (may return a cleanup), Assistant panel. */
export const profilView = (key, draw) => ({
  mount(main, route) {
    let alive = true;
    let leave = null;
    main.innerHTML = html`<h1 tabindex="-1">${route.title ?? route.name}</h1>
      <p class="watermark-inline">…</p><p class="lead"></p>
      <div class="pl-body"><p class="hint loading" role="status">…</p></div><div class="pl-assistant-box"></div>`;
    const body = main.querySelector(".pl-body");
    const run = (fresh) => loadProfil(fresh).then(async (d) => {
      if (!alive) return;
      main.querySelector(".watermark-inline").textContent = d.meta.prototype;
      main.querySelector(".lead").textContent = d.meta.labels.views[key].lead;
      leave?.();
      leave = null;
      body.innerHTML = html`<p class="hint loading" role="status">${d.meta.labels.common.loading}</p>`;
      try {
        leave = (await draw(body, d, () => run(true), () => alive)) ?? null;
      } catch (error) {
        if (!error.messages) console.error(error);
        if (alive) body.innerHTML = errorsBlock(error);
      }
      if (alive) assistantPanel(main.querySelector(".pl-assistant-box"), pl.data.rules);
    }).catch((error) => {
      if (!alive) return;
      if (!error.messages) console.error(error);
      body.innerHTML = errorsBlock(error);
    });
    run(true);
    return () => {
      alive = false;
      leave?.();
    };
  },
});

/** The study is done when the run job says so; `draw(body, result, ctx)` is given the result of the PL chosen. */
export function resultView(key, draw) {
  return profilView(key, async (body, d, redraw, alive) => {
    const C = T().common;
    if (d.run.state === "running") { // the job runs in the background: look again until it is done
      body.innerHTML = html`<p class="hint loading" role="status">${C.running}</p><progress></progress>`;
      const timer = setTimeout(redraw, 700);
      return () => clearTimeout(timer);
    }
    const names = d.run.pls.filter((p) => p.ok).map((p) => p.name);
    if (d.run.state !== "done" || !d.run.pls.length) {
      body.innerHTML = html`<div class="card empty"><p>${C.no_study}</p>
        <p><a class="button primary" href="#/profil-donnees">${C.go_data}</a> <a class="button" href="#/profil-importer">${C.go_import}</a></p></div>
        ${d.run.messages?.length ? errorsBlock({ messages: d.run.messages }) : ""}`;
      return null;
    }
    const failed = d.run.pls.filter((p) => !p.ok);
    const name = currentPl(names);
    if (!name) {
      body.innerHTML = html`${failed.map((p) => errorsBlock({ messages: p.error }))}`;
      return null;
    }
    const result = await profilGet(`/results/${encodeURIComponent(name)}`);
    if (!alive()) return null;
    body.innerHTML = html`<p class="pl-pick">${names.length > 1 || failed.length ? html`<label>${C.choose_pl}
        <select class="pl-select">${names.map((n) => html`<option value="${n}" ${n === name ? html`selected` : ""}>${n}</option>`)}</select></label>` : ""}
      ${d.run.preview ? html`<span class="badge warning">${C.preview}</span>` : ""}</p>
      ${failed.map((p) => errorsBlock({ messages: [`${p.name} :`, ...p.error] }))}
      <div class="pl-result"></div>`;
    body.querySelector(".pl-select")?.addEventListener("change", (event) => {
      pl.current = event.target.value;
      redraw();
    });
    return (await draw(body.querySelector(".pl-result"), result, { d, redraw, alive })) ?? null;
  });
}
