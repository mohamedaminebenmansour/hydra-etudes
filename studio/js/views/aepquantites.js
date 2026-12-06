// Étude AEP, quantités (spec_M11 §2.6): longueurs par DE / PN comparées au tableau de l'étude, tranchée, équipements,
// conduite de refoulement (deux variantes) et montants DEMO. Values from m11_etude_aep/quantities.py.

import { html, number } from "../format.js";
import { axis, mountChart, token } from "../viz/charts.js";
import { checksList, fill, footer, notesBlock, num, statusBadge, studyView } from "./aepstudy.js";
import { kpiCard } from "./parts.js";

const BY_CLASS = "quantities.by_DE_PN_m";
const money = (x, cur) => `${number(x, 0)} ${cur}`;

/** Steps of a row of a bill: {quantity, amount}. Pipe rows "<class>.<item>" -> <group>.<class>.COST.<item>;
 *  equipment rows "<item>" -> <group>.N_<item> and <group>.COST.<item>. */
function rowSteps(group, row) {
  const prefix = `M11.QTY.${group.id}`;
  const dot = row.id.lastIndexOf(".");
  if (dot < 0) return { quantity: `${prefix}.N_${row.id}`, amount: `${prefix}.COST.${row.id}` };
  const cost = `${prefix}.${row.id.slice(0, dot)}.COST.${row.id.slice(dot + 1)}`;
  return { quantity: cost, amount: cost };
}

function kpis(d, T) {
  const q = d.quantities;
  return [
    { label: T.kpi_length, value: number(q.total_length_m, 2), unit: "m", step: "M11.QTY.RES.L",
      detail: fill(T.kpi_length_detail, { n: q.distribution.classes.length }) },
    { label: T.kpi_distribution, value: number(q.total_distribution, 0), unit: q.currency, step: "M11.QTY.COST.distribution", detail: q.price_label },
    ...Object.entries(q.total_with_variant).map(([k, x]) => ({ label: fill(T.kpi_total, { v: k }), value: number(x, 0), unit: q.currency,
      step: `M11.QTY.COST.total.${k}`, detail: q.price_label })),
  ];
}

function classesTable(d, T, group, compare) {
  const C = d.meta.labels.common;
  const prefix = `M11.QTY.${group.id}`;
  const id = (c, x) => `${prefix}.${c.key}.${x}`;
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${T.col_class}</th><th scope="col">${T.col_pipes}</th><th scope="col" class="num">${T.col_length}</th>
      ${compare ? html`<th scope="col" class="num">${T.col_study_length}</th><th scope="col">${C.col_status}</th>` : ""}
      <th scope="col" class="num">${T.col_order}</th><th scope="col" class="num">${T.col_mass}</th><th scope="col" class="num">${T.col_depth}</th>
      <th scope="col" class="num">${T.col_excavation}</th><th scope="col" class="num">${T.col_backfill}</th><th scope="col" class="num">${T.col_spoil}</th></tr></thead>
    <tbody>${group.classes.map((c) => {
      const r = compare ? d.comparison.rows.find((x) => x.key === BY_CLASS && x.steps.includes(id(c, "L"))) : null;
      return html`<tr><th scope="row">DE${number(c.DE_mm, 0)} PN${number(c.PN_bar, 0)} <span class="hint">${c.series}</span></th>
        <td class="mono">${c.pipes.join(", ")}</td>
        <td class="num">${num(`${number(c.length_m, 2)} m`, id(c, "L"), `${T.col_length} ${c.key}`)}</td>
        ${compare ? html`<td class="num mono">${r?.study === null || r?.study === undefined ? "–" : `${number(r.study, 0)} m`}</td><td>${statusBadge(d, r?.status)}</td>` : ""}
        <td class="num">${num(`${number(c.length_order_m, 2)} m`, id(c, "L_cde"), `${T.col_order} ${c.key}`)}</td>
        <td class="num">${num(`${number(c.mass_kg, 0)} kg`, id(c, "M"), `${T.col_mass} ${c.key}`)}</td>
        <td class="num">${num(`${number(c.trench_depth_m, 3)} m`, id(c, "h"), `${T.col_depth} ${c.key}`)}</td>
        <td class="num">${num(`${number(c.excavation_m3, 1)} m³`, id(c, "V_d"), `${T.col_excavation} ${c.key}`)}</td>
        <td class="num">${num(`${number(c.backfill_m3, 1)} m³`, id(c, "V_r"), `${T.col_backfill} ${c.key}`)}</td>
        <td class="num">${num(`${number(c.spoil_m3, 2)} m³`, id(c, "V_e"), `${T.col_spoil} ${c.key}`)}</td></tr>`;
    })}</tbody></table></div>`;
}

/** Study-only classes (in the study's table, not in ours). */
function studyOnly(d, T) {
  const rows = d.comparison.rows.filter((r) => r.key === BY_CLASS && (r.ours === null || r.ours === undefined));
  return rows.length ? html`<p class="hint">${T.study_only} ${rows.map((r) => html`${r.item} (${number(r.study, 0)} m) ${statusBadge(d, r.status)} `)}</p>` : "";
}

function bill(d, T, group, open = false) {
  const q = d.quantities;
  return html`<details ${open ? "open" : ""}><summary>${fill(T.bill_title, { label: group.label, total: money(group.total, q.currency) })}</summary>
    <div class="table-box"><table class="aep-table">
      <thead><tr><th scope="col">${T.col_item}</th><th scope="col">${T.col_unit}</th><th scope="col" class="num">${T.col_quantity}</th>
        <th scope="col" class="num">${fill(T.col_price, { cur: q.currency })}</th><th scope="col" class="num">${fill(T.col_amount, { cur: q.currency })}</th></tr></thead>
      <tbody>${group.rows.map((r) => {
        const s = rowSteps(group, r);
        return html`<tr><th scope="row">${r.label}</th><td>${r.unit}</td>
          <td class="num">${num(number(r.quantity, Number.isInteger(r.quantity) ? 0 : 2), s.quantity, `${T.col_quantity} : ${r.label}`)}</td>
          <td class="num mono">${number(r.unit_price, 2)}</td>
          <td class="num">${num(number(r.amount, 0), s.amount, `${T.col_amount_short} : ${r.label}`)}</td></tr>`;
      })}</tbody>
      <tfoot><tr><th scope="row" colspan="4">${T.total}</th>
        <td class="num">${num(money(group.total, q.currency), `M11.QTY.${group.id}.COST.total`, `${T.total} ${group.label}`)}</td></tr></tfoot>
    </table></div></details>`;
}

function chart(d, T) {
  const classes = d.quantities.distribution.classes;
  const names = classes.map((c) => `DE${number(c.DE_mm, 0)} PN${number(c.PN_bar, 0)}`);
  const study = classes.map((c) => d.comparison.rows.find((r) => r.key === BY_CLASS && r.steps.includes(`M11.QTY.RES.${c.key}.L`))?.study ?? null);
  return [[
    { type: "bar", name: T.ours, x: names, y: classes.map((c) => c.length_m), marker: { color: token("--accent") },
      hovertemplate: `%{x}<br>${T.ours} %{y:.2f} m<extra></extra>` },
    { type: "bar", name: T.study, x: names, y: study, marker: { color: token("--off") },
      hovertemplate: `%{x}<br>${T.study} %{y:.0f} m<extra></extra>` },
  ], { height: 300, barmode: "group", showlegend: true, legend: { orientation: "h", y: -0.2 }, margin: { l: 56, r: 12, t: 12, b: 64 },
    xaxis: axis("", { showgrid: false }), yaxis: axis(T.axis_length, { rangemode: "tozero" }) }];
}

function draw(body, d, T) {
  const q = d.quantities;
  const C = d.meta.labels.common;
  const decide = d.comparison.to_decide[BY_CLASS];
  body.innerHTML = html`
    <p class="verdict warning"><span class="badge s-approx">${T.demo}</span> ${fill(T.demo_detail, { label: q.price_label })}</p>
    <ul class="kpis aep-kpis">${kpis(d, T).map(kpiCard)}</ul>
    <section class="card" aria-labelledby="aep-qty-classes"><h2 id="aep-qty-classes">${T.classes_title}</h2><p class="hint">${T.classes_hint}</p>
      <div class="aep-qty-chart"></div>
      ${classesTable(d, T, q.distribution, true)}${studyOnly(d, T)}
      ${decide ? html`<div class="card aep-explain decide"><h3>${statusBadge(d, d.meta.display.statuses.find((s) => d.meta.display.status_kinds[s] === "decide"))}</h3>
        <p>${decide}</p></div>` : ""}</section>
    <section class="card" aria-labelledby="aep-qty-equip"><h2 id="aep-qty-equip">${T.equip_title}</h2><p class="hint">${T.equip_hint}</p>
      ${bill(d, T, q.appurtenances, true)}</section>
    <section class="card" aria-labelledby="aep-qty-rm"><h2 id="aep-qty-rm">${T.rising_title}</h2><p class="hint">${T.rising_hint}</p>
      ${Object.values(q.rising_main).map((g) => html`<h3 class="section">${g.label}</h3>${classesTable(d, T, g, false)}${bill(d, T, g)}`)}</section>
    <section class="card" aria-labelledby="aep-qty-bill"><h2 id="aep-qty-bill">${T.distribution_bill}</h2>${bill(d, T, q.distribution)}
      <p class="hint">${q.excluded}</p></section>
    <section class="card" aria-labelledby="aep-qty-checks"><h2 id="aep-qty-checks">${T.checks_title}</h2>${checksList(d, ["M11.QTY.", "M11.PRJ.RESEAU."])}</section>
    <p class="verdict">${num(q.text, `M11.QTY.CONCL`, T.conclusion)}</p>
    <section aria-labelledby="aep-qty-notes"><h2 class="section" id="aep-qty-notes">${C.notes_title}</h2>${notesBlock(d, q.notes)}</section>
    ${footer(d)}`;
  const graph = mountChart(body.querySelector(".aep-qty-chart"), ...chart(d, T));
  return () => graph.stop();
}

export const { mount } = studyView("quantites", draw);
