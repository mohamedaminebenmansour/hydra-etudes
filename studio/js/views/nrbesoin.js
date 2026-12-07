// Nouveau réservoir, Besoin & niveaux (spec_M12 §0 steps 1-3): need of the village (M1), adopted volume class
// (M12.NEED), 24 h behaviour of the adopted tank (M11 simulation, steps M11.RES.<case>.<hh>h.*) and the levels (M1.LEV,
// M12.LEV). Values from the trace of the study; every number opens its calculation.


import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { kpiCard } from "./parts.js";
import { checksList, fill, footer, reservoirView, stepsOf, stepsTable } from "./nrstudy.js";

const val = (id) => state.steps.get(id)?.value;

function kpis(d, T) {
  const ok = (id) => state.steps.get(id)?.check?.ok;
  return [
    { label: T.kpi_pop, value: number(val(`M1.POP.Pn`)), unit: "hab.", step: `M1.POP.Pn`, detail: "" },
    { label: T.kpi_need, value: number(val(`M1.LOSS.Qmax_j_total`), 1), unit: "m³/j", step: `M1.LOSS.Qmax_j_total`, detail: "" },
    { label: T.kpi_volume, value: number(val(`M12.NEED.V_u`)), unit: "m³", step: `M12.NEED.V_u`,
      detail: fill(T.kpi_volume_detail, { n: val(`M12.NEED.n_cuves`) ?? "–", need: number(val(`M1.CAP.V_total`), 1) }) },
    { label: T.kpi_cr, value: number(val(`M1.LEV.Cr`), 2), unit: "m", step: `M1.LEV.Cr`, detail: fill(T.kpi_cr_detail, { hs: number(val(`M1.LEV.Hs`), 2) }) },
    { label: T.kpi_vmin, value: number(state.steps.get(`M12.NEED.check_incendie`)?.check?.lhs, 1), unit: "m³", step: `M12.NEED.check_incendie`,
      ok: ok(`M12.NEED.check_incendie`), detail: T.kpi_vmin_detail },
  ].filter((k) => state.steps.has(k.step));
}

function dayChart(box, d, T) {
  const day = d.day;
  if (!day) return null;
  const x = day.hours.map((_, i) => i + 1);
  return mountChart(box, [
    { type: "bar", name: T.line_pump, x: x.map((i) => i - 0.5), y: day.p, marker: { color: token("--accent-soft") },
      hovertemplate: `${T.line_pump} %{y:.2f}<extra></extra>` },
    { type: "bar", name: T.line_use, x: x.map((i) => i - 0.5), y: day.c, marker: { color: token("--warning-soft") },
      hovertemplate: `${T.line_use} %{y:.2f}<extra></extra>` },
    { type: "scatter", mode: "lines+markers", name: T.line_volume, x, y: day.V, line: { color: token("--water"), width: 3 },
      hovertemplate: `${T.line_volume} %{y:.2f}<extra></extra>` },
  ], {
    showlegend: true, legend: { orientation: "h", y: -0.2 }, barmode: "group", height: 320,
    xaxis: axis(T.hour, { tickvals: x.map((i) => i - 0.5), ticktext: day.hours.map((h) => `${h} h`) }),
    yaxis: axis(T.volume, { rangemode: "tozero" }),
  });
}

function draw(body, d, T) {
  const G = d.meta.step_groups;
  body.innerHTML = html`
    <ul class="kpis aep-kpis">${kpis(d, T).map(kpiCard)}</ul>
    <section class="card"><h2>${T.day}</h2><div class="nr-day-chart"></div></section>
    <div class="nr-two">
      <section class="card"><h2>${T.need}</h2>${stepsTable(d, stepsOf(d, G.need).filter((s) => !s.check && !/\.R\.\d\d$/.test(s.id)), T.col_step)}</section>
      <section class="card"><h2>${T.levels}</h2>${stepsTable(d, stepsOf(d, G.levels).filter((s) => !s.check), T.col_step)}</section>
    </div>
    <section class="card"><h2>${T.checks}</h2>${checksList(d, [...G.need, ...G.levels, ...G.day, "M1.PIPE."])}</section>
    ${footer(d)}`;
  const chart = dayChart(body.querySelector(".nr-day-chart"), d, T);
  return () => chart?.stop();
}

export const { mount } = reservoirView("besoin", draw);
