// Étude AEP, besoins (spec_M11 §2.1): population, dotations, besoins par horizon, comparaison avec l'étude, répartition
// mensuelle et heures de pompage. Values from the engine (m11_etude_aep/demand.py), texts from ui_fr.yaml etude_aep.study.

import { html, number } from "../format.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { fill, footer, isOk, notesBlock, num, statusBadge, studyView, value } from "./aepstudy.js";
import { segmented } from "./netparts.js";
import { kpiCard } from "./parts.js";

// field of a year of the demand -> last part of its step id (M11.DEM.<year>.<part>) and decimals shown
const YEAR_ROWS = [
  ["P_agg", "P_agg", 0], ["P_disp", "P_disp", 0], ["P_total", "P_total", 0],
  ["d_agg_l_d", "Q_dom", 0], ["d_disp_l_d", "Q_dom", 0], ["Q_dom_m3_d", "Q_dom", 2], ["Q_liv_m3_d", "Q_liv", 2],
  ["Q_cons_m3_d", "Q_cons", 2], ["Q_moy_m3_d", "Q_moy", 2], ["Q_jmax_m3_d", "Q_jmax", 2], ["Q_jmax_l_s", "Q_jmax_l_s", 3],
  ["V_an_m3", "V_an", 0], ["H_moy_h", "H_moy", 2], ["H_jmax_h", "H_jmax", 2], ["implied_extra_m3_d", "implicite", 2],
];
const DEMAND = "demand.";
const MONTHLY = "monthly_pumping.";
const STUDY_BASIS = "ETUDE";

const yearStep = (y, part) => `M11.DEM.${y}.${part}`;
const monthStep = (basis, y, code, q) => `M11.DEM.MOIS.${basis}.${y}.${code}.${q}`;

function kpis(d, T) {
  const years = Object.keys(d.demand.years);
  const y = years.at(-1);
  const r = d.demand.years[y];
  return [
    { label: T.kpi_population, value: number(r.P_total, 0), unit: T.unit_inhab, step: yearStep(y, "P_total"), detail: fill(T.kpi_year, { year: y }) },
    { label: T.kpi_mean, value: number(r.Q_moy_m3_d, 2), unit: "m³/j", step: yearStep(y, "Q_moy"), detail: fill(T.kpi_year, { year: y }) },
    { label: T.kpi_peak, value: number(r.Q_jmax_m3_d, 2), unit: "m³/j", step: yearStep(y, "Q_jmax"),
      detail: fill(T.kpi_peak_detail, { year: y, q: number(r.Q_jmax_l_s, 3) }) },
    { label: T.kpi_annual, value: number(r.V_an_m3, 0), unit: "m³", step: yearStep(y, "V_an"), detail: fill(T.kpi_year, { year: y }) },
    { label: T.kpi_hours, value: number(r.H_jmax_h, 2), unit: "h", step: yearStep(y, "H_jmax"), detail: fill(T.kpi_year, { year: y }) },
  ];
}

const yearsTable = (d, T) => {
  const years = Object.keys(d.demand.years);
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_quantity}</th>${years.map((y) => html`<th scope="col" class="num">${y}</th>`)}</tr></thead>
    <tbody>${YEAR_ROWS.map(([field, part, decimals]) => html`<tr><th scope="row">${T.rows[field]}</th>
      ${years.map((y) => html`<td class="num">${num(number(d.demand.years[y][field], decimals), yearStep(y, part), `${T.rows[field]} ${y}`)}</td>`)}</tr>`)}
    </tbody></table></div>`;
};

function comparisonTable(d, T) {
  const rows = d.comparison.rows.filter((r) => r.key.startsWith(DEMAND));
  const C = d.meta.labels.common;
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${C.col_item}</th><th scope="col" class="num">${C.col_ours}</th><th scope="col" class="num">${C.col_study}</th>
      <th scope="col" class="num">${C.col_diff_pct}</th><th scope="col">${C.col_status}</th></tr></thead>
    <tbody>${rows.map((r) => {
      const unit = T.cmp_units[r.key.slice(DEMAND.length)] ?? "";
      const diff = d.steps[r.steps[0]]?.value;
      return html`<tr><th scope="row">${r.item}</th>
        <td class="num">${num(value(r.ours, unit), r.steps, r.item)}</td><td class="num mono">${value(r.study, unit)}</td>
        <td class="num">${num(typeof diff === "number" ? `${number(diff, 1)} %` : "–", r.steps, r.item)}</td>
        <td>${statusBadge(d, r.status)}</td></tr>`;
    })}</tbody></table></div>`;
}

/** Why some needs are « non reproduit »: the notes of those rows (config) and the part of the study's need that the
 *  domestic need does not explain, per year (steps M11.DEM.<year>.implicite). */
function notReproduced(d, T) {
  const rows = d.comparison.rows.filter((r) => r.key.startsWith(DEMAND) && !isOk(d, r.status));
  if (!rows.length) return "";
  const notes = [...new Set(rows.map((r) => r.note).filter(Boolean))];
  return html`<div class="card aep-explain">
    <h3>${T.not_reproduced_title}</h3>
    ${notes.map((n) => html`<p>${n}</p>`)}
    <ul>${Object.entries(d.demand.years).map(([y, r]) => html`<li>${fill(T.implied, { year: y })}
      ${num(`${number(r.implied_extra_m3_d, 2)} m³/j`, yearStep(y, "implicite"), fill(T.implied, { year: y }))}</li>`)}</ul>
  </div>`;
}

function monthlyChart(d, T, year) {
  const bases = d.demand.monthly.filter((m) => m.year === year);
  const study = bases.find((m) => m.basis === STUDY_BASIS);
  const months = study.months.map((m) => m.label);
  const expected = study.months.map((m) => d.comparison.rows.find((r) => r.key === `${MONTHLY}daily_m3`
    && r.steps.includes(monthStep(STUDY_BASIS, year, m.code, "Q")))?.study ?? null);
  const colors = [token("--accent"), token("--off")];
  return [[
    ...bases.map((b, i) => ({ type: "bar", name: T.basis[b.basis], x: months, y: b.months.map((m) => m.daily_m3),
      marker: { color: colors[i % colors.length] }, hovertemplate: `%{x}<br>${T.basis[b.basis]} %{y:.2f} m³/j<extra></extra>` })),
    { type: "scatter", mode: "markers", name: T.study_values, x: months, y: expected,
      marker: { symbol: "line-ew-open", size: 18, line: { width: 3, color: token("--ink") } },
      hovertemplate: `%{x}<br>${T.study_values} %{y:.2f} m³/j<extra></extra>` },
    { type: "scatter", mode: "lines+markers", name: T.hours_label, x: months, y: study.months.map((m) => m.pump_hours), yaxis: "y2",
      line: { color: token("--water"), width: 2 }, hovertemplate: `%{x}<br>${T.hours_label} %{y:.2f} h<extra></extra>` },
  ], {
    height: 340, barmode: "group", hovermode: "closest", showlegend: true, legend: { orientation: "h", y: -0.18 },
    margin: { l: 56, r: 56, t: 12, b: 64 },
    xaxis: axis("", { showgrid: false }),
    yaxis: axis(T.axis_daily, { rangemode: "tozero" }),
    yaxis2: axis(T.axis_hours, { overlaying: "y", side: "right", rangemode: "tozero", showgrid: false }),
  }];
}

function monthlyTable(d, T, year) {
  const C = d.meta.labels.common;
  const bases = d.demand.monthly.filter((m) => m.year === year);
  const study = bases.find((m) => m.basis === STUDY_BASIS);
  const row = (key, code, q) => d.comparison.rows.find((r) => r.key === `${MONTHLY}${key}` && r.steps.includes(monthStep(STUDY_BASIS, year, code, q)));
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_month}</th><th scope="col" class="num">${T.col_pct}</th><th scope="col" class="num">${T.col_days}</th>
      ${bases.map((b) => html`<th scope="col" class="num">${fill(T.col_daily, { basis: T.basis_short[b.basis] })}</th>
        <th scope="col" class="num">${fill(T.col_hours, { basis: T.basis_short[b.basis] })}</th>`)}
      <th scope="col" class="num">${T.col_study_daily}</th><th scope="col" class="num">${T.col_study_hours}</th><th scope="col">${C.col_status}</th></tr></thead>
    <tbody>${study.months.map((m, i) => {
      const q = row("daily_m3", m.code, "Q");
      const h = row("pump_hours", m.code, "H");
      const worst = [q, h].filter(Boolean).map((r) => r.status).find((s) => !isOk(d, s)) ?? q?.status;
      return html`<tr><th scope="row">${m.label}</th><td class="num mono">${number(m.pct, 1)} %</td><td class="num mono">${m.days}</td>
        ${bases.map((b) => html`<td class="num">${num(number(b.months[i].daily_m3, 2), monthStep(b.basis, year, m.code, "Q"), `${m.label} ${year}`)}</td>
          <td class="num">${num(number(b.months[i].pump_hours, 2), monthStep(b.basis, year, m.code, "H"), `${m.label} ${year}`)}</td>`)}
        <td class="num mono">${q ? number(q.study, 2) : "–"}</td><td class="num mono">${h ? number(h.study, 2) : "–"}</td>
        <td>${statusBadge(d, worst)}</td></tr>`;
    })}</tbody>
    <tfoot><tr><th scope="row">${T.annual}</th><td></td><td></td>${bases.map((b) => html`<td class="num mono">${number(b.annual_m3, 0)} m³</td>
      <td class="num">${num(number(b.max_hours, 2), `M11.DEM.MOIS.${b.basis}.${year}.max`, `${T.max_hours} ${year}`)}</td>`)}<td></td><td></td><td></td></tr></tfoot>
    </table></div>
    <p class="hint">${fill(T.monthly_hint, { q: number(study.q_l_s, 2) })}</p>`;
}

function draw(body, d, T) {
  const years = [...new Set(d.demand.monthly.map((m) => m.year))];
  let year = years[0];
  body.innerHTML = html`
    <ul class="kpis aep-kpis">${kpis(d, T).map(kpiCard)}</ul>
    <section class="card" aria-labelledby="aep-dem-years">
      <h2 id="aep-dem-years">${T.years_title}</h2><p class="hint">${T.years_hint}</p>
      ${yearsTable(d, T)}
    </section>
    <section class="card" aria-labelledby="aep-dem-cmp">
      <h2 id="aep-dem-cmp">${T.compare_title}</h2><p class="hint">${T.compare_hint}</p>
      ${comparisonTable(d, T)}
      ${notReproduced(d, T)}
    </section>
    <section class="card" aria-labelledby="aep-dem-month">
      <div class="title-row"><h2 id="aep-dem-month">${T.monthly_title}</h2>
        ${segmented("aep-dem-year", T.year_label, Object.fromEntries(years.map((y) => [y, String(y)])), String(year))}</div>
      <div class="aep-month-chart" style="min-height: 340px"></div>
      <div class="aep-month-table"></div>
    </section>
    <section aria-labelledby="aep-dem-notes"><h2 class="section" id="aep-dem-notes">${d.meta.labels.common.notes_title}</h2>
      <p class="hint">${d.meta.labels.common.notes_hint}</p>${notesBlock(d, d.demand.notes)}</section>
    ${footer(d)}`;
  let chart = null;
  const show = () => {
    chart?.stop();
    chart = mountChart(body.querySelector(".aep-month-chart"), ...monthlyChart(d, T, year));
    body.querySelector(".aep-month-table").innerHTML = monthlyTable(d, T, year);
  };
  body.querySelector(".title-row .segmented").addEventListener("change", (event) => {
    year = Number(event.target.value);
    show();
  });
  show();
  return () => chart?.stop();
}

export const { mount } = studyView("besoins", draw);
