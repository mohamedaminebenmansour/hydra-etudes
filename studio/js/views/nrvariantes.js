// Nouveau réservoir, Variantes (spec_M12 §3-4): every variant of the optimiser as a point, cost (ranking metric of
// results.json) against the smallest structural margin; green = every check passes, red = rejected, circled = Pareto
// front. Filters by type, status and failing check; a click on a point or a row shows the variant. Values from
// results.json only (no step: a variant other than the chosen one has no trace).

import { html, number } from "../format.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { fill, footer, money, pct, reservoirView, typeName } from "./nrstudy.js";

const ROWS = 40; // rows listed under the chart (the chart shows them all)
const filter = { type: "", status: "", check: "" }; // kept between two visits

const metricOf = (d) => (d.results.classement_par === "first_cost" ? "premier_etablissement" : "cout_global");

function rowsOf(d) {
  const all = d.results.variantes.map((r, i) => ({ ...r, i }));
  return all.filter((r) => (!filter.type || r.type === filter.type)
    && (!filter.status || (filter.status === "ok") === r.conforme)
    && (!filter.check || r.verifications_en_echec.includes(filter.check)));
}

function detail(d, T, r) {
  if (!r) return html`<p class="hint">${T.click}</p>`;
  return html`<h3>${typeName(d, r.type)}${r.rang ? ` · ${T.col_rank} ${r.rang}` : ""}</h3>
    <p>${r.conforme ? html`<span class="badge ok">✔ ${T.ok}</span>` : html`<span class="badge error">✘ ${T.ko}</span>`}
      <span class="hint">${r.variante}</span></p>
    <dl class="nr-facts">
      <div><dt>${T.col_first}</dt><dd class="mono">${money(d, r.premier_etablissement)}</dd></div>
      <div><dt>${T.col_life}</dt><dd class="mono">${money(d, r.cout_global)}</dd></div>
      <div><dt>${T.col_margin}</dt><dd class="mono">${pct(r.marge_min_pct)} <span class="hint">${r.marge_min_verification ?? ""}</span></dd></div>
      ${Object.entries(r.dimensions_finales).map(([k, v]) => html`<div><dt class="mono">${k}</dt><dd class="mono">${number(v)}</dd></div>`)}
    </dl>
    ${r.verifications_en_echec.length ? html`<p><strong>${T.col_failing} :</strong> <span class="mono">${r.verifications_en_echec.join(", ")}</span></p>` : ""}`;
}

function table(d, T, rows) {
  const sorted = [...rows].sort((a, b) => (a.rang ?? Infinity) - (b.rang ?? Infinity) || a[metricOf(d)] - b[metricOf(d)]).slice(0, ROWS);
  return html`<div class="table-box"><table class="aep-table nr-variants">
    <thead><tr><th scope="col">${T.col_rank}</th><th scope="col">${T.col_type}</th><th scope="col" class="num">${T.col_first}</th>
      <th scope="col" class="num">${T.col_life}</th><th scope="col" class="num">${T.col_margin}</th><th scope="col">${T.col_status}</th>
      <th scope="col">${T.col_failing}</th></tr></thead>
    <tbody>${sorted.map((r) => html`<tr data-row="${r.i}" tabindex="0">
      <td class="mono">${r.rang ?? "–"}</td><td>${typeName(d, r.type)}</td>
      <td class="num mono">${number(r.premier_etablissement, 0)}</td><td class="num mono">${number(r.cout_global, 0)}</td>
      <td class="num mono">${pct(r.marge_min_pct)}</td>
      <td>${r.conforme ? html`<span class="badge ok">✔ ${T.ok}</span>` : html`<span class="badge error">✘ ${T.ko}</span>`}</td>
      <td class="mono hint">${r.verifications_en_echec.join(", ")}</td></tr>`)}</tbody></table></div>
    <p class="hint">${fill(T.shown_rows, { n: sorted.length })}</p>`;
}

function chart(box, d, T, rows, pick) {
  const key = metricOf(d);
  const ranks = new Set(d.results.pareto.map((r) => r.rang));
  const pareto = rows.filter((r) => r.conforme && ranks.has(r.rang)).sort((a, b) => a.marge_min_pct - b.marge_min_pct);
  const yTitle = fill(key === "cout_global" ? T.y : T.y_short, { years: `${d.meta.lifecycle_years} ans`, currency: d.results.devise });
  const group = (ok) => {
    const mine = rows.filter((r) => r.conforme === ok);
    return { type: "scatter", mode: "markers", name: ok ? T.ok : T.ko, x: mine.map((r) => r.marge_min_pct), y: mine.map((r) => r[key]),
      customdata: mine.map((r) => r.i), text: mine.map((r) => typeName(d, r.type)),
      marker: { color: token(ok ? "--ok" : "--error"), size: 8, opacity: 0.75, symbol: mine.map((r) => (r.type === "shaft" ? "circle" : "diamond")) },
      hovertemplate: `%{text}<br>${T.col_margin} %{x:.2f} %<br>%{y:,.0f} ${d.results.devise}<extra>${ok ? T.ok : T.ko}</extra>` };
  };
  return mountChart(box, [group(false), group(true),
    { type: "scatter", mode: "lines+markers", name: T.pareto, x: pareto.map((r) => r.marge_min_pct), y: pareto.map((r) => r[key]),
      customdata: pareto.map((r) => r.i), line: { color: token("--ink"), width: 1, dash: "dot" },
      marker: { size: 15, color: "rgba(0,0,0,0)", line: { color: token("--ink"), width: 2 } }, hoverinfo: "skip" },
  ], {
    height: 420, showlegend: true, legend: { orientation: "h", y: -0.18 },
    xaxis: axis(T.x), yaxis: axis(yTitle, { tickformat: ",.0f" }), margin: { l: 80, r: 12, t: 12, b: 48 },
  }, { onDraw: (_, plot) => {
    if (plot.dataset.wired) return;
    plot.dataset.wired = "1";
    plot.on("plotly_click", (event) => { const i = event.points[0]?.customdata; if (i !== undefined) pick(i); });
  } });
}

function draw(body, d, T) {
  const R = d.results;
  const checks = Object.keys(R.verifications_en_echec);
  body.innerHTML = html`
    <p class="verdict">${fill(T.summary, { n: R.nombre.variantes, ok: R.nombre.conformes, ko: R.nombre.rejetees,
      rank: T.rank_names[R.classement_par] ?? R.classement_par })}</p>
    <div class="filters card">
      <div class="field"><label for="nr-f-type">${T.filter_type}</label><select id="nr-f-type"><option value="">${T.all}</option>
        ${[...new Set(R.variantes.map((r) => r.type))].map((t) => html`<option value="${t}">${typeName(d, t)}</option>`)}</select></div>
      <div class="field"><label for="nr-f-status">${T.filter_status}</label><select id="nr-f-status"><option value="">${T.all}</option>
        <option value="ok">${T.ok}</option><option value="ko">${T.ko}</option></select></div>
      <div class="field grow"><label for="nr-f-check">${T.filter_check}</label><select id="nr-f-check"><option value="">${T.all}</option>
        ${checks.map((c) => html`<option value="${c}">${d.steps[c]?.title ?? c} (${R.verifications_en_echec[c]})</option>`)}</select></div>
      <p class="nr-count" role="status"></p>
    </div>
    <div class="nr-variants-grid">
      <section class="card"><div class="nr-scatter"></div></section>
      <section class="card nr-detail" aria-live="polite"><h2>${T.detail}</h2><div class="nr-detail-body"></div></section>
    </div>
    <div class="nr-table"></div>
    ${footer(d)}`;
  let plot = null;
  const pick = (i) => {
    body.querySelector(".nr-detail-body").innerHTML = detail(d, T, d.results.variantes[i]);
    body.querySelectorAll("[data-row]").forEach((tr) => tr.classList.toggle("selected", Number(tr.dataset.row) === i));
  };
  const show = () => {
    const rows = rowsOf(d);
    plot?.stop();
    plot = chart(body.querySelector(".nr-scatter"), d, T, rows, pick);
    body.querySelector(".nr-table").innerHTML = table(d, T, rows);
    body.querySelector(".nr-count").textContent = fill(T.count, { n: rows.length, total: R.variantes.length });
    ["type", "status", "check"].forEach((k) => { body.querySelector(`#nr-f-${k}`).value = filter[k]; });
  };
  ["type", "status", "check"].forEach((k) => body.querySelector(`#nr-f-${k}`).addEventListener("change", (event) => {
    filter[k] = event.target.value;
    show();
  }));
  body.querySelector(".nr-table").addEventListener("click", (event) => {
    const tr = event.target.closest("[data-row]");
    if (tr) pick(Number(tr.dataset.row));
  });
  body.querySelector(".nr-table").addEventListener("keydown", (event) => {
    const tr = event.target.closest("[data-row]");
    if (tr && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      pick(Number(tr.dataset.row));
    }
  });
  show();
  const best = R.variantes.findIndex((r) => r.rang === 1);
  pick(best >= 0 ? best : 0);
  return () => plot?.stop();
}

export const { mount } = reservoirView("variantes", draw);
