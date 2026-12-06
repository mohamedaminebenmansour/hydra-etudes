// Étude AEP, pieces shared by the views of the whole study (spec_M11 §2, §4): Besoins, Réservoir, Pompage, Coup de
// bélier, Quantités, Comparaison. The study is read once (getEtudeStudy of api.js) and kept in state.etudeStudy;
// texts come from its meta.labels (ui_fr.yaml etude_aep.study), display settings from meta.display (config
// etude_aep.yaml studio.study). No engineering here: every number is a value of the engine, opened in the inspector.
// Fixed step ids of the study are written between backticks in the views: tests/test_m11_studio_study.py checks each
// one against the steps of the study (the ids between double quotes are those of the tank demo, test_api.py).

import { getEtudeStudy } from "../api.js";
import { html, number } from "../format.js";
import { openSteps } from "../inspector.js";
import { setEtudeStudy, state } from "../state.js";

export const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

/** The study of project `name`, from the server the first time. */
export async function loadStudy(name) {
  if (state.etudeStudy?.meta.project === name) return state.etudeStudy;
  const d = await getEtudeStudy(name);
  setEtudeStudy(d);
  return d;
}

/** Number that opens its calculation: one step = its detail, several = the list of the steps (inspector).
 *  No step of the study: plain text. */
export function num(text, ids, name) {
  const known = [ids].flat().filter((id) => id && state.steps.has(id));
  const long = String(text).length > LONG ? "long" : ""; // a sentence, not a number: it may wrap
  if (!known.length) return html`<span class="mono ${long}">${text}</span>`;
  if (known.length === 1) {
    return html`<button type="button" class="value ${long}" data-step-id="${known[0]}" aria-label="${name} : ${text}, voir le calcul">${text}</button>`;
  }
  return html`<button type="button" class="value ${long}" data-steps="${known.join(" ")}" data-steps-title="${name}"
    aria-label="${name} : ${text}, voir les calculs">${text}</button>`;
}
const LONG = 24; // characters: longer texts are shown as sentences

/** Status of the comparison as a badge with its text (never the colour alone); class from meta.display. */
export const statusBadge = (d, status) => (status
  ? html`<span class="badge s-${d.meta.display.status_kinds[status] ?? "off"}">${d.meta.labels.common.status_names[status] ?? status}</span>`
  : "");

/** The status is a reproduced value (kind « ok » in meta.display.status_kinds). */
export const isOk = (d, status) => d.meta.display.status_kinds[status] === "ok";

/** Badge of a check of the engine (ok / not ok) that opens it. */
export function checkBadge(d, id) {
  const s = state.steps.get(id);
  if (!s?.check) return "";
  const C = d.meta.labels.common;
  return html`<button type="button" class="badge ${s.check.ok ? "ok" : "error"} badge-button" data-step-id="${id}"
    aria-label="${s.title_fr ?? s.title} : ${s.check.ok ? C.check_ok : C.check_ko}">${s.check.ok ? `✔ ${C.check_ok}` : `✘ ${C.check_ko}`}</button>`;
}

/** Checks of the steps whose id starts with one of `prefixes`: one row each, failed first. */
export function checksList(d, prefixes, label = (s) => s.title_fr ?? s.title) {
  const C = d.meta.labels.common;
  const rows = Object.values(d.steps).filter((s) => s.check && prefixes.some((p) => s.id.startsWith(p)))
    .sort((a, b) => Number(a.check.ok) - Number(b.check.ok));
  if (!rows.length) return html`<p class="hint">${C.no_checks}</p>`;
  const ko = rows.filter((s) => !s.check.ok).length;
  return html`
    <p class="verdict ${ko ? "error" : "ok"}"><strong>${ko ? fill(C.checks_ko, { ko, n: rows.length }) : fill(C.checks_ok, { n: rows.length })}</strong></p>
    <div class="table-box"><table class="aep-table">
      <thead><tr><th scope="col">${C.col_check}</th><th scope="col" class="num">${C.col_value}</th><th scope="col" class="num">${C.col_limit}</th>
        <th scope="col">${C.col_verdict}</th></tr></thead>
      <tbody>${rows.map((s) => html`<tr>
        <td>${label(s)}</td>
        <td class="num">${num(value(s.check.lhs, s.check.unit), s.id, label(s))}</td>
        <td class="num mono">${value(s.check.rhs, s.check.unit)}</td>
        <td>${checkBadge(d, s.id)}</td></tr>`)}</tbody></table></div>`;
}

/** Value with its unit for a table (2 decimals for levels, metres and volumes, as in the annexes). */
export function value(x, unit = "") {
  if (typeof x === "boolean") return number(x);
  if (typeof x !== "number") return x ?? "–";
  const u = { m3: "m³", "m3/d": "m³/j", "m3/j": "m³/j", "-": "", m3_h: "m³/h", "l/s": "L/s" }[unit] ?? unit;
  const decimals = Number.isInteger(x) || Math.abs(x) >= 1000 ? 0 : 2;
  return `${number(x, decimals)}${u ? ` ${u}` : ""}`;
}

/** INCONSISTENT notes of the study: what the documents say, the value used, why. Nothing is corrected. */
export function notesBlock(d, notes) {
  const C = d.meta.labels.common;
  if (!notes?.length) return "";
  return html`<ul class="aep-notes">${notes.map((n) => html`<li class="card">
    <p>${statusBadge(d, n.status)} <span class="mono">${n.key}</span></p>
    <p>${n.why}</p>
    <dl>${Object.entries(n.values).map(([k, v]) => html`<div><dt>${k}</dt><dd class="mono">${value(v)}</dd></div>`)}
      <div><dt>${C.note_used}</dt><dd class="mono">${value(n.used)}</dd></div></dl>
    <p class="hint">${C.note_source} : ${n.source}</p></li>`)}</ul>`;
}

/** Rows of the comparison (all tables) whose steps include `id`. */
export const rowsOf = (d, id) => d.comparison.rows.filter((r) => r.steps.includes(id));

/** Line "Prototype" and source, at the bottom of every view of the study. */
export const footer = (d) => html`<p class="hint aep-source"><span class="badge off">${d.meta.notice}</span>
  ${d.meta.labels.common.source} : ${d.meta.source}</p>`;

/**
 * View of the study: title, lead (labels[key].lead), body drawn by `draw(body, d, T)` once the study is read;
 * draw may return a cleanup. A click on a number with several steps opens their list in the inspector.
 */
export const studyView = (key, draw) => ({
  mount(main, route) {
    let alive = true;
    let leave = null;
    main.innerHTML = html`<h1 tabindex="-1">${route.name}</h1><p class="lead"></p>
      <div class="aep-body"><p class="hint loading" role="status">…</p></div>`;
    const body = main.querySelector(".aep-body");
    const open = (event) => {
      const target = event.target.closest("[data-steps]");
      if (!target) return;
      const C = state.etudeStudy.meta.labels.common;
      const ids = target.dataset.steps.split(" ");
      openSteps({ title: target.dataset.stepsTitle, subtitle: fill(C.steps_count, { n: ids.length }), ids, open: C.open_step }, target);
    };
    body.addEventListener("click", open);
    loadStudy(route.etude).then((d) => {
      if (!alive) return;
      const T = d.meta.labels[key];
      main.querySelector(".lead").textContent = T.lead;
      body.innerHTML = "";
      leave = draw(body, d, T) ?? null;
    }).catch((error) => {
      if (!alive) return;
      if (!error.messages) console.error(error);
      body.innerHTML = html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((x) => html`<p>${x}</p>`)}</div>`;
    });
    return () => {
      alive = false;
      leave?.();
    };
  },
});
