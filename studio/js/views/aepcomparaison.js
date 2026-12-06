// Étude AEP, comparaison avec l'étude réelle (spec_M11 §2.7): every reproduced table side by side, ours / study /
// difference / status (OK, APPROX, INCONSISTENT, NON REPRODUIT, À DÉCIDER), with filters, and the items waiting for
// the decision of the owner. Rows from m11_etude_aep/compare.py; each value of ours opens its CalcSteps.

import { html, number } from "../format.js";
import { fill, footer, num, statusBadge, studyView, value } from "./aepstudy.js";

const shown = (x, unit) => (typeof x === "number" ? value(x, unit) : x === null || x === undefined ? "–" : typeof x === "boolean" ? number(x) : String(x));

function decideBlock(d, T) {
  const kinds = d.meta.display.status_kinds;
  const items = Object.entries(d.comparison.to_decide);
  return html`<section class="card aep-decide" aria-labelledby="aep-cmp-decide">
    <h2 id="aep-cmp-decide">${fill(T.decide_title, { n: items.length })}</h2><p class="hint">${T.decide_hint}</p>
    <ol>${items.map(([key, text]) => {
      const rows = d.comparison.rows.filter((r) => r.key === key && kinds[r.status] === "decide");
      return html`<li><h3>${T.items[key] ?? key}</h3><p>${text}</p>
        ${rows.length ? html`<ul class="aep-decide-rows">${rows.map((r) => html`<li>${r.item} : ${T.ours_short} ${num(shown(r.ours, r.unit), r.steps, r.item)},
          ${T.study_short} <span class="mono">${shown(r.study, r.unit)}</span></li>`)}</ul>` : ""}</li>`;
    })}</ol></section>`;
}

const rowHtml = (d, r) => html`<tr class="aep-cmp-row">
  <th scope="row">${r.item}${r.kind ? html` <span class="hint">(${d.meta.labels.comparaison.kinds[r.kind] ?? r.kind})</span>` : ""}</th>
  <td class="num">${num(shown(r.ours, r.unit), r.steps, r.item)}</td>
  <td class="num">${num(shown(r.study, r.unit), [], r.item)}</td>
  <td class="num mono">${typeof r.diff === "number" ? number(r.diff, Math.abs(r.diff) >= 100 ? 0 : 3) : "–"}</td>
  <td>${statusBadge(d, r.status)}</td>
  <td class="aep-cmp-note">${r.note}</td></tr>`;

function tables(d, T, rows) {
  const C = d.meta.labels.common;
  if (!rows.length) return html`<p class="card empty">${T.none}</p>`;
  return d.comparison.tables.map((title) => {
    const mine = rows.filter((r) => r.table === title);
    if (!mine.length) return "";
    const counts = d.meta.display.statuses.map((s) => [s, mine.filter((r) => r.status === s).length]).filter(([, n]) => n);
    return html`<section class="card aep-cmp-table"><div class="title-row"><h2>${title}</h2>
      <p class="aep-counts">${counts.map(([s, n]) => html`${statusBadge(d, s)} <span class="mono">${n}</span> `)}</p></div>
      <div class="table-box"><table class="aep-table">
        <thead><tr><th scope="col">${C.col_item}</th><th scope="col" class="num">${C.col_ours}</th><th scope="col" class="num">${C.col_study}</th>
          <th scope="col" class="num">${C.col_diff}</th><th scope="col">${C.col_status}</th><th scope="col">${T.col_note}</th></tr></thead>
        <tbody>${mine.map((r) => rowHtml(d, r))}</tbody></table></div></section>`;
  });
}

function draw(body, d, T) {
  const c = d.comparison;
  const statuses = d.meta.display.statuses;
  const filter = { status: "", table: "", text: "" };
  body.innerHTML = html`
    <p class="verdict">${fill(T.summary, { n: c.rows.length, tables: c.tables.length })}</p>
    <div class="aep-status-chips" role="group" aria-label="${T.filter_status}">
      ${statuses.map((s) => html`<button type="button" class="aep-chip" data-status="${s}" aria-pressed="false">
        ${statusBadge(d, s)}<span class="mono">${c.counts[s] ?? 0}</span><span class="hint">${T.status_help[s] ?? ""}</span></button>`)}
    </div>
    ${decideBlock(d, T)}
    <div class="filters card">
      <div class="field"><label for="aep-cmp-status">${T.filter_status}</label><select id="aep-cmp-status">
        <option value="">${T.all}</option>${statuses.map((s) => html`<option value="${s}">${d.meta.labels.common.status_names[s] ?? s}</option>`)}</select></div>
      <div class="field"><label for="aep-cmp-table">${T.filter_table}</label><select id="aep-cmp-table">
        <option value="">${T.all}</option>${c.tables.map((t) => html`<option value="${t}">${t}</option>`)}</select></div>
      <div class="field grow"><label for="aep-cmp-text">${T.filter_text}</label><input id="aep-cmp-text" type="search" placeholder="${T.filter_placeholder}"></div>
      <p class="aep-cmp-count" role="status"></p>
    </div>
    <div class="aep-cmp-tables"></div>
    ${footer(d)}`;
  const box = body.querySelector(".aep-cmp-tables");
  const statusSelect = body.querySelector("#aep-cmp-status");
  const show = () => {
    const text = filter.text.trim().toLowerCase();
    const rows = c.rows.filter((r) => (!filter.status || r.status === filter.status) && (!filter.table || r.table === filter.table)
      && (!text || `${r.item} ${r.note} ${r.table}`.toLowerCase().includes(text)));
    box.innerHTML = html`${tables(d, T, rows)}`;
    body.querySelector(".aep-cmp-count").textContent = fill(T.count, { n: rows.length, total: c.rows.length });
    body.querySelectorAll(".aep-chip").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.status === filter.status)));
    statusSelect.value = filter.status;
  };
  body.querySelector(".aep-status-chips").addEventListener("click", (event) => {
    const chip = event.target.closest("[data-status]");
    if (!chip) return;
    filter.status = filter.status === chip.dataset.status ? "" : chip.dataset.status;
    show();
  });
  statusSelect.addEventListener("change", () => { filter.status = statusSelect.value; show(); });
  body.querySelector("#aep-cmp-table").addEventListener("change", (event) => { filter.table = event.target.value; show(); });
  body.querySelector("#aep-cmp-text").addEventListener("input", (event) => { filter.text = event.target.value; show(); });
  show();
}

export const { mount } = studyView("comparaison", draw);
