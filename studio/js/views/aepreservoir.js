// Étude AEP, comportement du réservoir (spec_M11 §2.2): 24 h of each case of the study, with the study's pumping
// schedule and the schedule proposed by the engine (« mode automatique »), the STEG peak band, the checks.
// Values from m11_etude_aep/reservoir_behaviour.py; the study's printed volumes come from the comparison rows.

import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { mountPlayer } from "../viz/player.js";
import { checksList, fill, footer, isOk, notesBlock, num, studyView } from "./aepstudy.js";
import { segmented } from "./netparts.js";
import { kpiCard } from "./parts.js";

const HOURLY = "reservoir_behaviour.hourly_volumes_m3";
const hh = (hour) => String(hour).padStart(2, "0");
const step = (auto, c, part) => `M11.RES.${auto ? "AUTO." : ""}${c}.${part}`;
const hourStep = (auto, c, hour, x) => step(auto, c, `${hh(hour)}h.${x}`);
const m3 = (x) => `${number(x, 2)} m³`;

/** "hiver_2002" -> "Hiver 2002" (texts of the seasons in the config). */
export function caseName(T, name) {
  const [season, year] = name.split("_");
  return fill(T.case_name, { season: T.seasons[season] ?? season, year: year ?? "" });
}

/** The study's printed volume at the end of each hour of case `c` (null: not printed). */
const studyVolumes = (d, c) => c.rows.map((r) => d.comparison.rows.find((x) => x.key === HOURLY
  && x.steps.includes(hourStep(false, c.case, r.hour, "V")))?.study ?? null);

function kpis(d, T, c, a) {
  const ok = (id) => state.steps.get(id)?.check?.ok;
  return [
    { label: T.kpi_vmin, value: number(c.v_min_m3, 2), unit: "m³", step: step(false, c.case, "volume_min"), ok: ok(step(false, c.case, "volume_min")),
      detail: fill(T.kpi_vmin_detail, { hour: c.hour_min, crit: number(c.v_crit_m3, 2) }) },
    { label: T.kpi_hours, value: number(c.hours_on), unit: "h", step: step(false, c.case, "n_marche"),
      detail: fill(T.kpi_hours_detail, { starts: c.starts, eff: number(c.effective_hours, 2) }) },
    { label: T.kpi_peak, value: number(c.peak_hours_on), unit: "h", step: step(false, c.case, "pointe_STEG"), ok: ok(step(false, c.case, "pointe_STEG")),
      detail: fill(T.kpi_peak_detail, { a: d.meta.display.steg_peak_h[0], b: d.meta.display.steg_peak_h[1] }) },
    { label: T.kpi_full, value: number(c.full_hours), unit: "h", step: step(false, c.case, "temps_plein"), ok: ok(step(false, c.case, "temps_plein")),
      detail: fill(T.kpi_full_detail, { hour: c.first_full_hour ?? "–" }) },
    { label: T.kpi_auto, value: number(a.v_min_m3, 2), unit: "m³", step: step(true, a.case, "volume_min"), ok: ok(step(true, a.case, "volume_min")),
      detail: fill(T.kpi_auto_detail, { hours: a.hours_on, peak: a.peak_hours_on }) },
  ];
}

function chart(d, T, c, a) {
  const rows = c.rows;
  const ends = rows.map((_, i) => i + 1);
  const mid = rows.map((_, i) => i + 0.5);
  const expected = studyVolumes(d, c);
  const peak = rows.map((r, i) => (r.peak ? i : null)).filter((i) => i !== null);
  const band = peak.length ? [{ type: "rect", xref: "x", yref: "paper", x0: peak[0], x1: peak.at(-1) + 1, y0: 0, y1: 1, layer: "below",
    line: { width: 0 }, fillcolor: token("--warning-soft") }] : [];
  const level = (y, color, dash) => ({ type: "line", xref: "x", yref: "y", x0: 0, x1: rows.length, y0: y, y1: y,
    line: { color: token(color), width: 1.5, dash } });
  return [[
    { type: "scatter", mode: "lines", name: T.line_study, x: [0, ...ends], y: [c.v_init_m3, ...rows.map((r) => r.volume_m3)],
      line: { color: token("--water"), width: 3 }, hovertemplate: `${T.line_study} %{y:.2f} m³<extra></extra>` },
    { type: "scatter", mode: "lines", name: T.line_auto, x: [0, ...ends], y: [a.v_init_m3, ...a.rows.map((r) => r.volume_m3)],
      line: { color: token("--accent"), width: 2, dash: "dash" }, hovertemplate: `${T.line_auto} %{y:.2f} m³<extra></extra>` },
    { type: "scatter", mode: "markers", name: T.line_annex, x: ends, y: expected,
      marker: { size: 7, color: token("--surface"), line: { width: 2, color: token("--ink") } },
      hovertemplate: `${T.line_annex} %{y:.2f} m³<extra></extra>` },
    { type: "bar", name: T.bar_consumption, x: mid, y: rows.map((r) => r.consumption_m3), yaxis: "y2", width: 0.4, offset: -0.42,
      marker: { color: token("--consumption") }, hovertemplate: `${T.bar_consumption} %{y:.2f} m³<extra></extra>` },
    { type: "bar", name: T.bar_pumping, x: mid, y: rows.map((r) => r.pumping_m3), yaxis: "y2", width: 0.4, offset: 0.02,
      marker: { color: token("--supply") }, hovertemplate: `${T.bar_pumping} %{y:.2f} m³<extra></extra>` },
  ], {
    height: 440, barmode: "overlay", hovermode: "x unified", showlegend: true, legend: { orientation: "h", y: -0.12 },
    margin: { l: 56, r: 12, t: 12, b: 72 },
    xaxis: axis(T.axis_hour, { range: [0, rows.length], tickvals: [...rows.keys(), rows.length],
      ticktext: [...rows.map((r) => `${r.hour} h`), `${rows[0].hour} h`], anchor: "y2", showgrid: false }),
    yaxis: axis(T.axis_volume, { domain: [0.36, 1], range: [0, c.capacity_m3 * 1.08] }),
    yaxis2: axis(T.axis_flow, { domain: [0, 0.28], rangemode: "tozero" }),
    shapes: [...band, level(c.capacity_m3, "--water", "dot"), level(c.v_crit_m3, "--error", "dash")],
    annotations: [
      ...(peak.length ? [{ x: (peak[0] + peak.at(-1) + 1) / 2, y: 1, yref: "paper", yanchor: "bottom", showarrow: false,
        text: fill(T.peak_band, { a: d.meta.display.steg_peak_h[0], b: d.meta.display.steg_peak_h[1] }), font: { size: 11, color: token("--warning") } }] : []),
      { x: rows.length, y: c.capacity_m3, xanchor: "right", yanchor: "bottom", showarrow: false, text: fill(T.capacity, { v: number(c.capacity_m3, 1) }), font: { size: 11 } },
      { x: rows.length, y: c.v_crit_m3, xanchor: "right", yanchor: "bottom", showarrow: false, text: fill(T.v_crit, { v: number(c.v_crit_m3, 2) }), font: { size: 11, color: token("--error") } },
    ],
  }];
}

/** Two tanks drawn to scale of the useful volume: study's schedule and proposed one. Returns draw(vStudy, vAuto, onS, onA). */
function mountTanks(box, T, c) {
  const W = 120;
  const H = 150;
  const top = 12;
  const bottom = 138;
  const y = (v) => bottom - ((bottom - top) * Math.max(v, 0)) / c.capacity_m3;
  const tank = (cls, label) => html`<figure class="aep-tank ${cls}"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${label}">
    <rect class="wall" x="20" y="${top}" width="80" height="${bottom - top}"/>
    <rect class="water" x="20" y="${bottom}" width="80" height="0"/>
    <line class="crit" x1="16" x2="104" y1="${y(c.v_crit_m3)}" y2="${y(c.v_crit_m3)}"/>
    <path class="pump" d="M2 ${top + 8}H30"/></svg><figcaption>${label}</figcaption></figure>`;
  box.innerHTML = html`${tank("study", T.line_study)}${tank("auto", T.line_auto)}`;
  const [s, a] = box.querySelectorAll("figure");
  const set = (fig, v, on) => {
    const water = fig.querySelector(".water");
    water.setAttribute("y", y(v));
    water.setAttribute("height", Math.max(bottom - y(v), 0));
    fig.classList.toggle("pumping", on);
  };
  return (vs, va, onS, onA) => {
    set(s, vs, onS);
    set(a, va, onA);
  };
}

function scheduleTable(d, T, c, a, cmp) {
  const C = d.meta.labels.common;
  const line = (label, sv, sid, av, aid, did, dv) => html`<tr><th scope="row">${label}</th>
    <td class="num">${num(sv, sid, `${label}, ${T.line_study}`)}</td><td class="num">${num(av, aid, `${label}, ${T.line_auto}`)}</td>
    <td class="num">${did ? num(dv, did, `${label}, ${C.col_diff}`) : ""}</td></tr>`;
  const ds = (id) => (state.steps.get(id) ? number(state.steps.get(id).value, 2) : "–");
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col"></th><th scope="col" class="num">${T.line_study}</th><th scope="col" class="num">${T.line_auto}</th>
      <th scope="col" class="num">${T.col_auto_minus_study}</th></tr></thead>
    <tbody>
      <tr><th scope="row">${T.row_windows}</th><td class="num mono">${c.windows.join(" ; ")}</td><td class="num mono">${a.windows.join(" ; ")}</td><td></td></tr>
      ${line(T.row_hours, `${c.hours_on} h`, step(false, c.case, "n_marche"), `${a.hours_on} h`, step(true, a.case, "n_marche"),
        `M11.RES.CMP.${c.case}.dH`, `${ds(`M11.RES.CMP.${c.case}.dH`)} h`)}
      ${line(T.row_eff, `${number(c.effective_hours, 2)} h`, step(false, c.case, "H_eff"), `${number(a.effective_hours, 2)} h`, step(true, a.case, "H_eff"),
        `M11.RES.CMP.${c.case}.dH_eff`, `${ds(`M11.RES.CMP.${c.case}.dH_eff`)} h`)}
      ${line(T.row_vmin, m3(c.v_min_m3), step(false, c.case, "V_min"), m3(a.v_min_m3), step(true, a.case, "V_min"),
        `M11.RES.CMP.${c.case}.dV_min`, `${ds(`M11.RES.CMP.${c.case}.dV_min`)} m³`)}
      ${line(T.row_empty, number(cmp.study_never_empty), step(false, c.case, "jamais_vide"), number(cmp.auto_never_empty), step(true, a.case, "jamais_vide"))}
      ${line(T.row_peak, `${c.peak_hours_on} h`, step(false, c.case, "n_pointe"), `${a.peak_hours_on} h`, step(true, a.case, "n_pointe"))}
      ${line(T.row_pumped, m3(c.pumped_m3), step(false, c.case, "P"), m3(a.pumped_m3), step(true, a.case, "P"))}
      ${line(T.row_end, m3(c.v_end_m3), step(false, c.case, "cycle"), m3(a.v_end_m3), step(true, a.case, "cycle"))}
    </tbody></table></div>`;
}

function hourTable(d, T, c, a) {
  const expected = studyVolumes(d, c);
  return html`<details><summary>${T.hour_table}</summary><div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_hour}</th><th scope="col" class="num">${T.col_pct}</th><th scope="col" class="num">${T.bar_consumption}</th>
      <th scope="col" class="num">${T.col_pump_study}</th><th scope="col" class="num">${T.col_v_study}</th><th scope="col" class="num">${T.line_annex}</th>
      <th scope="col" class="num">${T.col_pump_auto}</th><th scope="col" class="num">${T.col_v_auto}</th></tr></thead>
    <tbody>${c.rows.map((r, i) => html`<tr class="${r.peak ? "aep-peak" : ""}">
      <th scope="row">${r.hour} h – ${(r.hour + 1) % 24} h${r.peak ? html` <span class="badge s-approx">${T.peak_short}</span>` : ""}</th>
      <td class="num mono">${number(r.pct, 1)} %</td>
      <td class="num">${num(number(r.consumption_m3, 3), hourStep(false, c.case, r.hour, "c"), `${T.bar_consumption} ${r.hour} h`)}</td>
      <td class="num">${num(number(r.pumping_m3, 3), hourStep(false, c.case, r.hour, "p"), `${T.col_pump_study} ${r.hour} h`)}</td>
      <td class="num">${num(number(r.volume_m3, 3), hourStep(false, c.case, r.hour, "V"), `${T.col_v_study} ${r.hour} h`)}</td>
      <td class="num mono">${expected[i] === null ? "–" : number(expected[i], 3)}</td>
      <td class="num">${num(number(a.rows[i].pumping_m3, 3), hourStep(true, a.case, r.hour, "p"), `${T.col_pump_auto} ${r.hour} h`)}</td>
      <td class="num">${num(number(a.rows[i].volume_m3, 3), hourStep(true, a.case, r.hour, "V"), `${T.col_v_auto} ${r.hour} h`)}</td></tr>`)}
    </tbody></table></div></details>`;
}

function draw(body, d, T) {
  const names = d.reservoir.cases.map((c) => c.case);
  let name = names.includes(state.etudeReservoirCase) ? state.etudeReservoirCase : names[0];
  const C = d.meta.labels.common;
  const D = d.meta.display;
  body.innerHTML = html`
    <div class="card aep-bar"><span class="label">${T.case_label}</span>
      ${segmented("aep-res-case", T.case_label, Object.fromEntries(names.map((n) => [n, caseName(T, n)])), name)}
      <p class="hint aep-case-title"></p></div>
    <ul class="kpis aep-kpis aep-res-kpis"></ul>
    <section class="card aep-res-sim" aria-labelledby="aep-res-title">
      <h2 id="aep-res-title">${T.title}</h2>
      <p class="hint">${T.hint}</p>
      <div class="player"></div>
      <div class="aep-res-grid">
        <div class="aep-res-chart" style="min-height: 440px"></div>
        <div><div class="aep-tanks"></div><div class="aep-res-hour"></div></div>
      </div>
      <p class="hint aep-res-match"></p>
    </section>
    <section class="card" aria-labelledby="aep-res-sched"><h2 id="aep-res-sched">${T.schedule_title}</h2>
      <p class="hint">${T.schedule_hint}</p><div class="aep-res-schedule"></div></section>
    <section class="card" aria-labelledby="aep-res-checks"><h2 id="aep-res-checks">${T.checks_title}</h2><div class="aep-res-checks"></div></section>
    <div class="aep-res-hours"></div>
    <section aria-labelledby="aep-res-notes"><h2 class="section" id="aep-res-notes">${C.notes_title}</h2>
      ${d.reservoir.remarks.map((r) => html`<p class="verdict warning">${r}</p>`)}
      ${notesBlock(d, d.reservoir.notes)}</section>
    ${footer(d)}`;
  let graph = null;
  let player = null;
  const show = () => {
    graph?.stop();
    player?.stop();
    const c = d.reservoir.cases.find((x) => x.case === name);
    const a = d.reservoir.auto.find((x) => x.case === name);
    const cmp = d.reservoir.comparisons.find((x) => x.case === name);
    body.querySelector(".aep-case-title").textContent = fill(T.case_detail, { daily: number(c.daily_m3, 2), q: number(c.q_m3_h, 2),
      cap: number(c.capacity_m3, 1), init: number(c.v_init_m3, 1) });
    body.querySelector(".aep-res-kpis").innerHTML = html`${kpis(d, T, c, a).map(kpiCard)}`;
    body.querySelector(".aep-res-schedule").innerHTML = scheduleTable(d, T, c, a, cmp);
    body.querySelector(".aep-res-checks").innerHTML = checksList(d, [`M11.RES.${c.case}.`, `M11.RES.AUTO.${c.case}.`],
      (s) => `${s.id.includes(".AUTO.") ? T.line_auto : T.line_study} – ${s.title_fr ?? s.title}`);
    body.querySelector(".aep-res-hours").innerHTML = hourTable(d, T, c, a);
    const rows = d.comparison.rows.filter((r) => r.key === HOURLY && r.steps.some((id) => id.startsWith(`M11.RES.${c.case}.`)));
    body.querySelector(".aep-res-match").textContent = fill(T.match, { ok: rows.filter((r) => isOk(d, r.status)).length, n: rows.length });
    graph = mountChart(body.querySelector(".aep-res-chart"), ...chart(d, T, c, a));
    const tanks = mountTanks(body.querySelector(".aep-tanks"), T, c);
    const vs = [c.v_init_m3, ...c.rows.map((r) => r.volume_m3)];
    const va = [a.v_init_m3, ...a.rows.map((r) => r.volume_m3)];
    const hourBox = body.querySelector(".aep-res-hour");
    let shown = null;
    player = mountPlayer(body.querySelector(".player"), {
      max: c.rows.length, start: c.rows.length, rate: D.hours_per_second, speeds: D.speeds, label: T.player_label,
      text: (t) => `${(c.rows[t] ?? c.rows[0]).hour} h`, // time of day at the start of the step
      draw(t) {
        const i = Math.min(Math.floor(t), c.rows.length - 1);
        const k = t - i;
        const r = c.rows[i];
        tanks(vs[i] + (vs[i + 1] - vs[i]) * k, va[i] + (va[i + 1] - va[i]) * k, r.pump_on, a.rows[i].pump_on);
        graph.progress(t, true);
        if (i === shown) return;
        shown = i;
        hourBox.innerHTML = html`<p class="label">${fill(T.hour_title, { a: r.hour, b: (r.hour + 1) % 24 })}${r.peak ? html` <span class="badge s-approx">${T.peak_short}</span>` : ""}</p>
          <dl class="aep-facts">
            <div><dt>${T.bar_consumption}</dt><dd>${num(m3(r.consumption_m3), hourStep(false, c.case, r.hour, "c"), T.bar_consumption)}</dd></div>
            <div><dt>${T.col_pump_study}</dt><dd>${num(m3(r.pumping_m3), hourStep(false, c.case, r.hour, "p"), T.col_pump_study)}</dd></div>
            <div><dt>${T.col_v_study}</dt><dd>${num(m3(r.volume_m3), hourStep(false, c.case, r.hour, "V"), T.col_v_study)}</dd></div>
            <div><dt>${T.col_pump_auto}</dt><dd>${num(m3(a.rows[i].pumping_m3), hourStep(true, a.case, r.hour, "p"), T.col_pump_auto)}</dd></div>
            <div><dt>${T.col_v_auto}</dt><dd>${num(m3(a.rows[i].volume_m3), hourStep(true, a.case, r.hour, "V"), T.col_v_auto)}</dd></div>
          </dl>`;
      },
    });
  };
  body.querySelector(".aep-bar").addEventListener("change", (event) => {
    name = event.target.value;
    state.etudeReservoirCase = name;
    show();
  });
  show();
  return () => {
    graph?.stop();
    player?.stop();
  };
}

export const { mount } = studyView("reservoir", draw);
