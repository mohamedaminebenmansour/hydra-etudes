// Nouveau réservoir, Sensibilité (spec_M12 §3): the finished dimensions of the three finalists checked again with a
// less favourable input or other prices (results.json sensibilite; steps M12.SENS.F<n>.<case>.* given by the
// server). Each case is a calculation of the engine; nothing is extrapolated here.

import { html, number } from "../format.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { checksList, fill, footer, money, okBadge, pct, reservoirView, typeName } from "./nrstudy.js";

function draw(body, d, T) {
  const S = d.results.sensibilite;
  const F = d.results.finalistes;
  const C = d.meta.common;
  const byFinalist = F.map((f, i) => ({ f, n: i + 1, rows: S.filter((s) => s.finalist === i + 1) }));
  body.innerHTML = html`
    <section class="card"><h2>${T.chart}</h2><div class="nr-sens-chart"></div></section>
    ${byFinalist.map(({ f, n, rows }) => html`<section class="card"><h2>${fill(d.meta.labels.comparaison.finalist, { n })} ·
      ${typeName(d, f.type)} · ${money(d, f.cout_global)}</h2>
      <div class="table-box"><table class="aep-table"><thead><tr><th scope="col">${T.col_case}</th><th scope="col">${T.col_ok}</th>
        <th scope="col" class="num">${T.col_change}</th><th scope="col" class="num">${T.col_raft}</th><th scope="col">${T.col_note}</th></tr></thead>
        <tbody>${rows.map((s) => html`<tr><td>${s.steps.length ? html`<button type="button" class="link" data-steps="${s.steps.join(" ")}"
          data-steps-title="${s.label}">${s.label}</button>` : s.label}</td>
          <td>${okBadge(s.passes, C.check_ok, C.check_ko)}</td>
          <td class="num mono">${pct(s.change_pct, 2)}</td>
          <td class="num mono">${typeof s.raft_needed_m === "number" ? `${number(s.raft_needed_m, 2)} / ${number(s.raft_built_m, 2)} m` : "–"}</td>
          <td class="hint">${s.note ?? ""}</td></tr>`)}</tbody></table></div></section>`)}
    <section class="card"><h2>${d.meta.labels.besoin.checks}</h2>${checksList(d, d.meta.step_groups.sensitivity)}</section>
    ${footer(d)}`;
  const cases = [...new Set(S.map((s) => s.label))];
  const chart = mountChart(body.querySelector(".nr-sens-chart"), byFinalist.map(({ n, rows }, i) => ({
    type: "bar", name: fill(d.meta.labels.comparaison.finalist, { n }), x: cases,
    y: cases.map((c) => rows.find((s) => s.label === c)?.change_pct ?? null),
    marker: { color: token(["--accent", "--water", "--muted"][i % 3]),
      line: { color: cases.map((c) => (rows.find((s) => s.label === c)?.passes === false ? token("--error") : "rgba(0,0,0,0)")), width: 2 } },
    hovertemplate: "%{x} : %{y:.2f} %<extra>%{fullData.name}</extra>",
  })), { barmode: "group", height: 300, showlegend: true, legend: { orientation: "h", y: -0.3 },
    xaxis: axis(""), yaxis: axis(T.col_change, { ticksuffix: " %" }) });
  return () => chart.stop();
}

export const { mount } = reservoirView("sensibilite", draw);
