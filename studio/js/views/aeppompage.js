// Étude AEP, pompage (spec_M11 §2.3): hauteurs statiques, HMT des deux variantes de la conduite de refoulement avec les
// deux méthodes de pertes de charge, comparées à la HMT de l'étude, puissance, durées de pompage, vérifications.
// Values from m11_etude_aep/pumping.py; the HMT of the study is in the result (hmt_study_m), never written here.

import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { checksList, fill, footer, notesBlock, num, statusBadge, studyView } from "./aepstudy.js";
import { kpiCard } from "./parts.js";

const HMT = "pumping_hmt.hmt_consistency";
const vstep = (v, part) => `M11.PMP.${v}.${part}`;

function kpis(d, T) {
  const p = d.pumping;
  return [
    { label: T.kpi_forage, value: number(p.H_forage_m, 2), unit: "m", step: `M11.PMP.H_forage`, detail: T.kpi_forage_detail },
    { label: T.kpi_surface, value: number(p.H_surface_m, 2), unit: "m", step: `M11.PMP.H_surface`, detail: T.kpi_surface_detail },
    { label: T.kpi_hmt_forage, value: number(p.hmt_forage_m, 2), unit: "m", step: `M11.PMP.HMT_forage`,
      detail: fill(T.kpi_vs_study, { h: number(p.hmt_study_m, 0), pct: number(state.steps.get(`M11.PMP.ecart_forage`)?.value ?? NaN, 1) }) },
    { label: T.kpi_power, value: number(p.power_forage_kw, 2), unit: "kW", step: `M11.PMP.P_forage`,
      ok: state.steps.get("M11.PMP.CHK.puissance.forage")?.check?.ok, detail: T.kpi_power_detail },
    { label: T.kpi_flow, value: number(p.q_l_s, 2), unit: "L/s", step: "M11.PRJ.POMPE.q",
      detail: fill(T.kpi_flow_detail, { y: number(p.q_yield_l_s, 2) }) },
  ];
}

/** Bars: static lift + losses + margin = HMT, per pump / variant / method, against the HMT of the study. */
function chart(d, T) {
  const p = d.pumping;
  const methods = d.meta.display.head_loss_methods;
  const bars = [];
  const fi = state.steps.get(`M11.PMP.HMT_forage`)?.inputs ?? {};
  if (fi.H_forage !== undefined && fi.dH_col !== undefined) {
    bars.push({ name: T.bar_forage, lift: fi.H_forage, loss: fi.dH_col, hmt: p.hmt_forage_m });
  }
  Object.values(p.variants).forEach((v) => methods.forEach((m) => bars.push({ name: fill(T.bar_variant, { v: v.key, m: T.methods_short[m] }),
    lift: p.H_surface_m, loss: v.dH_m[m], hmt: v.hmt_m[m] })));
  const names = bars.map((b) => b.name);
  const part = (label, values, color) => ({ type: "bar", orientation: "h", name: label, y: names, x: values, marker: { color: token(color) },
    hovertemplate: `%{y}<br>${label} %{x:.2f} m<extra></extra>` });
  return [[
    part(T.part_lift, bars.map((b) => b.lift), "--concrete"),
    part(T.part_loss, bars.map((b) => b.loss), "--water"),
    part(T.part_margin, bars.map((b) => b.hmt - b.lift - b.loss), "--warning"),
    { type: "scatter", mode: "text", y: names, x: bars.map((b) => b.hmt), text: bars.map((b) => ` ${number(b.hmt, 1)} m`),
      textposition: "middle right", hoverinfo: "skip", showlegend: false, cliponaxis: false },
  ], {
    height: 70 + 44 * bars.length, barmode: "stack", showlegend: true, legend: { orientation: "h", y: -0.2 },
    margin: { l: 210, r: 60, t: 24, b: 64 },
    yaxis: axis("", { autorange: "reversed", showgrid: false }),
    xaxis: axis(T.axis_hmt, { rangemode: "tozero" }),
    shapes: [{ type: "line", xref: "x", yref: "paper", x0: p.hmt_study_m, x1: p.hmt_study_m, y0: 0, y1: 1,
      line: { color: token("--error"), width: 2, dash: "dash" } }],
    annotations: [{ x: p.hmt_study_m, y: 1, yref: "paper", yanchor: "bottom", showarrow: false,
      text: fill(T.study_line, { h: number(p.hmt_study_m, 0) }), font: { size: 11, color: token("--error") } }],
  }];
}

function variantsTable(d, T) {
  const C = d.meta.labels.common;
  const p = d.pumping;
  const methods = d.meta.display.head_loss_methods;
  const row = (v, m) => {
    const cmp = d.comparison.rows.find((r) => r.key === HMT && r.steps.includes(vstep(v.key, `HMT_${m}`)));
    const name = `${v.key}, ${T.methods_short[m]}`;
    return html`<tr><th scope="row">${v.label}<br><span class="hint">${T.methods[m]}${m === d.meta.display.adopted_method ? ` · ${T.adopted}` : ""}</span></th>
      <td class="num">${num(`${number(v.dH_lin_m[m], 2)} m`, vstep(v.key, `dH_lin_${m}`), `${T.col_dh_lin} ${name}`)}</td>
      <td class="num">${num(`${number(v.dH_m[m], 2)} m`, vstep(v.key, `dH_${m}`), `${T.col_dh} ${name}`)}</td>
      <td class="num">${num(`${number(v.hmt_raw_m[m], 2)} m`, vstep(v.key, `HMT_brute_${m}`), `${T.col_hmt_raw} ${name}`)}</td>
      <td class="num"><strong>${num(`${number(v.hmt_m[m], 2)} m`, vstep(v.key, `HMT_${m}`), `${T.col_hmt} ${name}`)}</strong></td>
      <td class="num">${num(`${number(v.diff_pct[m], 1)} %`, vstep(v.key, `ecart_${m}`), `${T.col_diff} ${name}`)}</td>
      <td class="num">${num(`${number(v.implied_margin_m[m], 2)} m (${number(v.implied_margin_pct[m], 1)} %)`,
        [vstep(v.key, `marge_implicite_${m}`), vstep(v.key, `marge_implicite_pct_${m}`)], `${T.col_margin} ${name}`)}</td>
      <td class="num">${num(`${number(v.power_kw[m], 2)} kW`, vstep(v.key, `P_${m}`), `${T.col_power} ${name}`)}</td>
      <td>${cmp ? statusBadge(d, cmp.status) : html`<span class="badge off">${v.status[m]}</span>`}</td></tr>`;
  };
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_variant}</th><th scope="col" class="num">${T.col_dh_lin}</th><th scope="col" class="num">${T.col_dh}</th>
      <th scope="col" class="num">${T.col_hmt_raw}</th><th scope="col" class="num">${T.col_hmt}</th>
      <th scope="col" class="num">${fill(T.col_diff_study, { h: number(p.hmt_study_m, 0) })}</th><th scope="col" class="num">${T.col_margin}</th>
      <th scope="col" class="num">${T.col_power}</th><th scope="col">${C.col_status}</th></tr></thead>
    <tbody>${Object.values(p.variants).map((v) => methods.map((m) => row(v, m)))}</tbody></table></div>`;
}

function sectionsTable(d, T) {
  const methods = d.meta.display.head_loss_methods;
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_section}</th><th scope="col" class="num">L</th><th scope="col" class="num">Di</th>
      <th scope="col" class="num">V</th><th scope="col" class="num">Re</th><th scope="col" class="num">f</th>
      ${methods.map((m) => html`<th scope="col" class="num">J ${T.methods_short[m]}</th><th scope="col" class="num">ΔH ${T.methods_short[m]}</th>`)}</tr></thead>
    <tbody>${Object.values(d.pumping.variants).map((v) => v.sections.map((s, i) => {
      const id = (x) => vstep(v.key, `T${i + 1}.${x}`);
      const name = `${v.key} T${i + 1}`;
      return html`<tr><th scope="row">${v.key} · T${i + 1} · DE${number(s.DE_mm, 0)} PN${number(s.PN_bar, 0)} ${s.series}</th>
        <td class="num mono">${number(s.length_m, 0)} m</td>
        <td class="num">${num(`${number(s.Di_mm, 1)} mm`, id("Di"), `Di ${name}`)}</td>
        <td class="num">${num(`${number(s.V_m_s, 3)} m/s`, id("V"), `V ${name}`)}</td>
        <td class="num">${num(number(s.Re, 0), id("Re"), `Re ${name}`)}</td>
        <td class="num">${num(number(s.f, 4), id("f"), `f ${name}`)}</td>
        ${methods.map((m) => html`<td class="num">${num(`${number(s.J_m_km[m], 2)} m/km`, id(`J_${m}`), `J ${name}`)}</td>
          <td class="num">${num(`${number(s.dH_m[m], 2)} m`, id(`dH_${m}`), `ΔH ${name}`)}</td>`)}</tr>`;
    }))}</tbody></table></div>`;
}

function hoursTable(d, T) {
  const keys = Object.keys(d.pumping.variants);
  const part = d.meta.display.pumping_hours_steps;
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_year}</th><th scope="col">${T.col_basis}</th><th scope="col" class="num">${T.col_hours}</th>
      ${keys.map((k) => html`<th scope="col" class="num">${fill(T.col_energy, { v: k })}</th>`)}<th scope="col">${d.meta.labels.common.col_verdict}</th></tr></thead>
    <tbody>${d.pumping.hours.map((h) => {
      const id = `M11.PMP.H.${part[h.basis]}.${h.year}`;
      return html`<tr><th scope="row">${h.year}</th><td>${h.basis}</td>
        <td class="num">${num(`${number(h.hours, 2)} h/j`, id, `${T.col_hours} ${h.basis} ${h.year}`)}</td>
        ${keys.map((k) => html`<td class="num">${num(`${number(h.energy_kwh_d[k], 1)} kWh/j`, `${id}.E.${k}`, `${fill(T.col_energy, { v: k })} ${h.year}`)}</td>`)}
        <td>${state.steps.get(id)?.check ? html`<span class="badge ${h.ok ? "ok" : "error"}">${h.ok ? "✔" : "✘"}</span>` : ""}</td></tr>`;
    })}</tbody></table></div>`;
}

function draw(body, d, T) {
  const C = d.meta.labels.common;
  body.innerHTML = html`
    <ul class="kpis aep-kpis">${kpis(d, T).map(kpiCard)}</ul>
    <p class="verdict warning">${num(d.pumping.conclusion, "M11.PMP.HMT_etude.conclusion", T.conclusion)}</p>
    <section class="card" aria-labelledby="aep-pmp-hmt"><h2 id="aep-pmp-hmt">${T.hmt_title}</h2><p class="hint">${T.hmt_hint}</p>
      <div class="aep-pmp-chart"></div>${variantsTable(d, T)}</section>
    <section class="card" aria-labelledby="aep-pmp-sec"><h2 id="aep-pmp-sec">${T.sections_title}</h2><p class="hint">${T.sections_hint}</p>
      ${sectionsTable(d, T)}</section>
    <section class="card" aria-labelledby="aep-pmp-hours"><h2 id="aep-pmp-hours">${T.hours_title}</h2><p class="hint">${T.hours_hint}</p>
      ${hoursTable(d, T)}</section>
    <section class="card" aria-labelledby="aep-pmp-checks"><h2 id="aep-pmp-checks">${T.checks_title}</h2>
      ${checksList(d, ["M11.PMP.", "M11.PRJ.POMPE.", "M11.PRJ.SOURCE."])}</section>
    <section aria-labelledby="aep-pmp-notes"><h2 class="section" id="aep-pmp-notes">${C.notes_title}</h2>${notesBlock(d, d.pumping.notes)}</section>
    ${footer(d)}`;
  const graph = mountChart(body.querySelector(".aep-pmp-chart"), ...chart(d, T));
  return () => graph.stop();
}

export const { mount } = studyView("pompage", draw);
