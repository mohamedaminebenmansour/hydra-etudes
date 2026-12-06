// Étude AEP, coup de bélier de la conduite de refoulement (spec_M11 §2.5): enveloppes de l'étude
// (water_hammer_envelopes.csv) et les nôtres (Joukowsky, arrêt instantané) pour les deux variantes, besoin de
// protection, vérifications. Values from m11_etude_aep/water_hammer.py; nothing is calculated here.

import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { checksList, fill, footer, notesBlock, num, statusBadge, studyView } from "./aepstudy.js";

const PREFIX = "water_hammer.";
const ws = (v, part) => `M11.WH.${v}.${part}`;
const m2 = (x) => `${number(x, 2)} m`;
// colour of each envelope of the study (role of the case in config water_hammer.envelope_cases) and of our variants
const STUDY_COLORS = { without: "--error", stop_with: "--warning", start_with: "--ok" };
const OUR_COLORS = ["--accent", "--water"];

function chart(d, T) {
  const w = d.water_hammer;
  const env = w.envelopes.cases;
  const first = Object.values(env)[0];
  const x0 = first ? first.nodes[0] : 0;
  const x1 = first ? first.nodes.at(-1) : 1;
  const traces = [];
  Object.entries(env).forEach(([role, e]) => {
    const name = T.envelope_roles[role] ?? e.case;
    const line = { color: token(STUDY_COLORS[role] ?? "--off"), width: 2 };
    traces.push({ type: "scatter", mode: "lines+markers", name: `${name} – h max`, x: e.nodes, y: e.h_max_m, line, marker: { size: 4 },
      hovertemplate: `${name}<br>${T.node} %{x} : h max %{y:.2f} m<extra></extra>` });
    traces.push({ type: "scatter", mode: "lines+markers", name: `${name} – h min`, x: e.nodes, y: e.h_min_m, line: { ...line, width: 1.5 },
      marker: { size: 4, symbol: "square" }, showlegend: true, hovertemplate: `${name}<br>${T.node} %{x} : h min %{y:.2f} m<extra></extra>` });
  });
  Object.values(w.variants).forEach((v, i) => {
    const color = token(OUR_COLORS[i % OUR_COLORS.length]);
    const name = fill(T.ours, { v: v.key });
    [[w.H_down_m + v.dH_m, "+"], [w.H_down_m - v.dH_m, "−"]].forEach(([y, sign]) => traces.push({
      type: "scatter", mode: "lines", name: `${name} (H ${sign} ΔH)`, x: [x0, x1], y: [y, y], line: { color, width: 2.5, dash: "dash" },
      hovertemplate: `${name}<br>H ${sign} ΔH = %{y:.2f} m<extra></extra>` }));
  });
  traces.push({ type: "scatter", mode: "lines", name: T.steady, x: [x0, x1], y: [w.H_down_m, w.H_down_m],
    line: { color: token("--ink"), width: 1, dash: "dot" }, hovertemplate: `${T.steady} %{y:.2f} m<extra></extra>` });
  const v0 = Object.values(w.variants)[0];
  if (v0) {
    const cav = w.z_high_m + v0.P_cav_m;
    traces.push({ type: "scatter", mode: "lines+markers", name: T.cavitation, x: [x1 - (x1 - x0) * 0.12, x1], y: [cav, cav],
      line: { color: token("--error"), width: 3 }, marker: { size: 6 }, hovertemplate: `${T.cavitation} %{y:.2f} m<extra></extra>` });
  }
  return [traces, {
    height: 460, hovermode: "closest", showlegend: true, legend: { orientation: "h", y: -0.16 },
    margin: { l: 64, r: 12, t: 12, b: 120 },
    xaxis: axis(first ? T.axis_node : T.axis_line, { showgrid: false, dtick: 1 }),
    yaxis: axis(T.axis_head),
  }];
}

function variantCard(d, T, v) {
  const C = d.meta.labels.common;
  const k = v.key;
  const prot = state.steps.get(ws(k, "protection"))?.check;
  return html`<section class="card aep-wh-variant" aria-labelledby="aep-wh-${k}">
    <div class="title-row"><h3 id="aep-wh-${k}">${v.label}</h3>
      ${prot ? html`<button type="button" class="badge ${prot.ok ? "ok" : "error"} badge-button" data-step-id="${ws(k, "protection")}">
        ${prot.ok ? `✔ ${T.no_protection}` : `✘ ${T.protection}`}</button>` : ""}</div>
    <dl class="aep-facts">
      <div><dt>${T.f_a}</dt><dd>${num(`${number(v.celerity_eq_m_s, 0)} m/s`, ws(k, "a_eq"), T.f_a)}</dd></div>
      <div><dt>${T.f_t}</dt><dd>${num(`${number(v.travel_time_s, 2)} s`, ws(k, "t"), T.f_t)} · ${T.f_tc}
        ${num(`${number(v.T_critical_s, 2)} s`, ws(k, "T_c"), T.f_tc)}</dd></div>
      <div><dt>${T.f_stop}</dt><dd>${num(`${number(v.stop_time_s, 1)} s`, ws(k, "T"), T.f_stop)} ${v.rapid ? html`<span class="hint">${T.rapid}</span>` : ""}</dd></div>
      <div><dt>${T.f_dh}</dt><dd><strong>${num(m2(v.dH_m), ws(k, "dH"), T.f_dh)}</strong>
        <span class="hint">${fill(T.f_dh400, { h: number(v.dH_reference_m, 2) })}</span></dd></div>
      <div><dt>${T.f_pstat}</dt><dd>${num(m2(v.P_stat_m), ws(k, "P_stat"), T.f_pstat)}</dd></div>
      <div><dt>${T.f_pmin}</dt><dd>${num(m2(v.P_min_high_m), ws(k, "P_min_haut"), T.f_pmin)}
        <span class="hint">${fill(T.f_pcav, { p: number(v.P_cav_m, 2) })}</span></dd></div>
      <div><dt>${T.f_dhadm}</dt><dd>${num(m2(v.dH_allowed_m), ws(k, "dH_adm"), T.f_dhadm)}</dd></div>
      <div><dt>${T.f_study}</dt><dd>${num(`${number(v.study_diff_pct, 1)} %`, ws(k, "ecart_etude"), T.f_study)}
        <span class="hint">${fill(T.f_study400, { p: number(v.study_diff_400_pct, 1) })}</span></dd></div>
    </dl>
    ${v.reasons.map((r) => html`<p class="verdict error">${r}</p>`)}
    <div class="table-box"><table class="aep-table">
      <thead><tr><th scope="col">${T.col_section}</th><th scope="col" class="num">L</th><th scope="col" class="num">V</th><th scope="col" class="num">a</th>
        <th scope="col" class="num">ΔH Joukowsky</th><th scope="col" class="num">P max</th><th scope="col" class="num">${T.col_limit}</th>
        <th scope="col">${C.col_verdict}</th></tr></thead>
      <tbody>${v.sections.map((s, i) => {
        const id = (x) => ws(k, `T${i + 1}.${x}`);
        const ok = state.steps.get(id("check_surpression"))?.check?.ok ?? s.surge_ok;
        return html`<tr><th scope="row">T${i + 1} · DE${number(s.DE_mm, 0)} PN${number(s.PN_bar, 0)}</th>
          <td class="num mono">${number(s.length_m, 0)} m</td>
          <td class="num">${num(`${number(s.V_m_s, 3)} m/s`, id("V"), `V T${i + 1}`)}</td>
          <td class="num">${num(`${number(s.celerity_m_s, 0)} m/s`, id("a"), `a T${i + 1}`)}</td>
          <td class="num">${num(m2(s.dH_joukowsky_m), id("dH_J"), `ΔH T${i + 1}`)}</td>
          <td class="num">${num(`${number(s.P_max_bar, 2)} bar`, id("P_max"), `P max T${i + 1}`)}</td>
          <td class="num">${num(`${number(s.limit_bar, 1)} bar`, id("P_adm"), `${T.col_limit} T${i + 1}`)}</td>
          <td>${state.steps.has(id("check_surpression")) ? html`<button type="button" class="badge ${ok ? "ok" : "error"} badge-button"
            data-step-id="${id("check_surpression")}">${ok ? "✔" : "✘"}</button>` : ""}</td></tr>`;
      })}</tbody></table></div>
  </section>`;
}

function studyTable(d, T) {
  const s = d.water_hammer.study;
  if (!s) return html`<p class="hint">${T.no_envelopes}</p>`;
  const row = (label, x, id) => html`<div><dt>${label}</dt><dd>${num(typeof x === "number" ? m2(x) : number(x), id, label)}</dd></div>`;
  return html`<dl class="aep-facts">
    ${row(T.s_up, s.surge_up_m, "M11.WH.ETUDE.dH_up")}${row(T.s_down, s.surge_down_m, "M11.WH.ETUDE.dH_down")}
    ${row(T.s_band, s.start_band_m, "M11.WH.ETUDE.bande_demarrage")}${row(T.s_stop_down, s.stop_down_with_m, "M11.WH.ETUDE.dH_down_protege")}
    ${row(T.s_stop_up, s.stop_up_with_m, "M11.WH.ETUDE.dH_up_protege")}${row(T.s_vessel, s.air_vessel, "M11.WH.ETUDE.protection")}</dl>`;
}

function comparison(d) {
  const C = d.meta.labels.common;
  const rows = d.comparison.rows.filter((r) => r.key.startsWith(PREFIX));
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${C.col_item}</th><th scope="col" class="num">${C.col_ours}</th><th scope="col" class="num">${C.col_study}</th>
      <th scope="col">${C.col_status}</th></tr></thead>
    <tbody>${rows.map((r) => html`<tr><th scope="row">${r.item}</th>
      <td class="num">${num(typeof r.ours === "number" ? m2(r.ours) : r.ours, r.steps, r.item)}</td>
      <td class="num">${num(typeof r.study === "number" ? m2(r.study) : r.study ?? "–", [], r.item)}</td>
      <td>${statusBadge(d, r.status)}</td></tr>
      ${d.meta.display.status_kinds[r.status] === "decide" ? html`<tr class="aep-note-row"><td colspan="4">${r.note}</td></tr>` : ""}`)}</tbody></table></div>`;
}

function draw(body, d, T) {
  const w = d.water_hammer;
  const C = d.meta.labels.common;
  body.innerHTML = html`
    <p class="verdict ${Object.values(w.variants).some((v) => v.protection_required) ? "error" : "ok"}">${num(w.conclusion, `M11.WH.CONCL`, T.conclusion)}</p>
    <section class="card" aria-labelledby="aep-wh-env"><h2 id="aep-wh-env">${T.envelopes_title}</h2>
      <p class="hint">${fill(T.envelopes_hint, { file: w.envelopes.file, h: number(w.H_down_m, 2) })}</p>
      <div class="aep-wh-chart" style="min-height: 460px"></div></section>
    <div class="aep-variants">${Object.values(w.variants).map((v) => variantCard(d, T, v))}</div>
    <section class="card" aria-labelledby="aep-wh-study"><h2 id="aep-wh-study">${T.study_title}</h2>${studyTable(d, T)}
      <h3 class="section">${T.compare_title}</h3>${comparison(d)}</section>
    <section class="card" aria-labelledby="aep-wh-checks"><h2 id="aep-wh-checks">${T.checks_title}</h2>${checksList(d, ["M11.WH."])}</section>
    <section aria-labelledby="aep-wh-notes"><h2 class="section" id="aep-wh-notes">${C.notes_title}</h2>${notesBlock(d, w.notes)}</section>
    ${footer(d)}`;
  const graph = mountChart(body.querySelector(".aep-wh-chart"), ...chart(d, T));
  return () => graph.stop();
}

export const { mount } = studyView("belier", draw);
