// Hydraulique: population, hourly balance animation with the tank, levels, pipes (spec_studio 5.2).

import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, hourAxis, mountChart, token } from "../viz/charts.js";
import { levelsDiagram, mountBalanceTank } from "../viz/diagrams.js";
import { mountPlayer } from "../viz/player.js";
import { checksCard, fillChecks, kpiCard, moduleVerdict, value } from "./parts.js";

const DAY = 24;
const HOURS_PER_SECOND = 2; // 24 h in 12 s

const pct = (x, decimals = 2) => `${number(Math.abs(x) < 1e-9 ? 0 : x, decimals)} %`;
const stepOfHour = (h) => `M1.CAP.R.${String(h).padStart(2, "0")}`;
const sentence = (hour) => `${hour.replace("-", " h à ")} h`;

const kpis = (h, steps) => [
  { label: "Population desservie", value: number(h.Pn, 0), unit: "hab.", step: "M1.POP.Pn",
    detail: `${number(steps.get("M1.POP.Pn").inputs.P0, 0)} aujourd'hui, horizon ${number(h.population_by_year.length - 1)} ans` },
  { label: "Besoin du jour de pointe", value: number(h.Qmax_j_total, 1), unit: "m³/j", step: "M1.LOSS.Qmax_j_total",
    detail: `Pertes de ${number(h.losses * 100)} % comprises` },
  { label: "Volume nécessaire", value: number(h.V_total_m3, 1), unit: "m³", step: "M1.CAP.V_total",
    detail: `Volume adopté : ${number(h.V_given_m3, 1)} m³`, ok: h.volume_ok },
  { label: "Cote minimale du radier", value: number(h.levels.Cr_m, 2), unit: "m", step: "M1.LEV.Cr",
    detail: `Cuve à ${number(state.study.geometry.dimensions.tower_height_m, 2)} m du sol, minimum ${number(h.levels.Hs_m, 2)} m`,
    ok: steps.get("M1.LEV.check_height")?.check.ok ?? null },
];

/** ΔV+ and ΔV− -> regulation volume -> total volume -> adopted volume. */
const equation = (h) => html`
  <ol class="equation" aria-label="Du bilan horaire au volume de la cuve">
    <li><span>Excédent max.</span>${value(pct(h.dV_plus_pct), "M1.CAP.dV_plus", "Excédent cumulé maximal")}</li>
    <li class="op">+</li>
    <li><span>Déficit max.</span>${value(pct(h.dV_minus_pct), "M1.CAP.dV_minus", "Déficit cumulé maximal")}</li>
    <li class="op">×</li>
    <li><span>Besoin du jour</span>${value(`${number(h.Qmax_j_total, 1)} m³`, "M1.LOSS.Qmax_j_total", "Besoin du jour de pointe")}</li>
    <li class="op">=</li>
    <li><span>Régulation</span>${value(`${number(h.V_reg_m3, 1)} m³`, "M1.CAP.V_reg", "Volume de régulation")}</li>
    <li class="op">+</li>
    <li><span>Incendie</span>${value(`${number(h.V_fire_m3, 1)} m³`, "M1.CAP.V_total", "Réserve incendie", "V_fire")}</li>
    <li class="op">=</li>
    <li><span>Volume nécessaire</span>${value(`${number(h.V_total_m3, 1)} m³`, "M1.CAP.V_total", "Volume nécessaire")}</li>
    <li class="op">${h.volume_ok ? "≤" : ">"}</li>
    <li class="${h.volume_ok ? "ok" : "error"}"><span>Adopté ${h.volume_ok ? "✔ suffisant" : "✘ insuffisant"}</span>
      ${value(`${number(h.V_given_m3, 1)} m³`, "M1.CAP.check_volume", "Volume adopté")}</li>
  </ol>`;

/** Bar of the velocity, with the limits when the engine checks this pipe. */
function velocityBar(p, steps) {
  const limit = (name) => steps.get(`M1.PIPE.${p.role}.${name}`)?.check.rhs;
  const [min, max] = [limit("check_Vmin"), limit("check_Vmax")];
  const full = 1.2 * Math.max(p.V_m_s, steps.get("M1.PIPE.inlet.check_Vmax").check.rhs);
  const at = (v) => `${(100 * v) / full}%`;
  const status = p.velocity_ok === null ? "none" : p.velocity_ok ? "ok" : "error";
  const text = p.velocity_ok === null ? "Non vérifiée : écoulement gravitaire"
    : `${p.velocity_ok ? "✔" : "✘"} Entre ${number(min)} et ${number(max)} m/s`;
  return html`<div class="velocity ${status}"><span class="track"><span class="fill" style="width: ${at(p.V_m_s)}"></span>
    ${min === undefined ? "" : html`<i style="left: ${at(min)}"></i><i style="left: ${at(max)}"></i>`}</span>
    <span class="hint">${text}</span></div>`;
}

function pipeRow(p, steps) {
  const id = `M1.PIPE.${p.role}`;
  const name = state.form.pipe_roles[p.role];
  return html`<tr>
    <th scope="row">${name}</th>
    <td class="num">${value(number(p.Q_m3_s * 1e3, 2), `${id}.Q`, `Débit, ${name}`)}</td>
    <td class="num">${value(number(p.DN_mm), `${id}.DN`, `Diamètre, ${name}`)}</td>
    <td class="num">${value(number(p.V_m_s, 2), `${id}.V`, `Vitesse, ${name}`)}</td>
    <td>${velocityBar(p, steps)}</td>
    <td class="num">${value(number(p.dH_m, 3), `${id}.dH`, `Perte de charge, ${name}`)}</td>
  </tr>`;
}

const hourRow = (r, i) => html`<tr>
  <th scope="row">${r.hour.replace("-", "–")} h</th>
  <td class="num">${pct(r.consumption_pct)}</td><td class="num">${pct(r.supply_pct)}</td>
  <td class="num">${pct(r.surplus_pct)}</td><td class="num">${pct(r.deficit_pct)}</td>
  <td class="num">${value(pct(r.cumulative_pct), stepOfHour(i), `Cumul à la fin de l'heure ${r.hour}`)}</td></tr>`;

function balanceChart(h) {
  const x = h.hourly_table.map((_, i) => i + 0.5);
  const hours = h.hourly_table.map((r) => sentence(r.hour));
  const bar = (name, key, color, offset) => ({
    type: "bar", name, x, y: h.hourly_table.map((r) => r[key]), customdata: hours, width: 0.36, offset,
    marker: { color: token(color) }, hovertemplate: `%{customdata}<br>${name} %{y:.2f} %<extra></extra>`,
  });
  const cumulative = h.hourly_table.map((r) => r.cumulative_pct);
  const [low, high] = [Math.min(...cumulative), Math.max(...cumulative)];
  const room = 0.2 * (high - low || 1); // for the two notes
  const mark = (extreme, text, ay) => {
    const hour = cumulative.indexOf(extreme);
    return { x: hour + 1, y: extreme, yref: "y2", text, showarrow: true, arrowhead: 0, ax: 0, ay, bgcolor: token("--surface") };
  };
  return [[
    bar("Consommation", "consumption_pct", "--consumption", -0.38),
    bar("Apport", "supply_pct", "--supply", 0.02),
    { type: "scatter", mode: "lines", name: "Cumul", yaxis: "y2", x: [0, ...x.map((v) => v + 0.5)],
      y: [h.hourly_table[0].cumulative_pct - h.hourly_table[0].supply_pct + h.hourly_table[0].consumption_pct, ...cumulative],
      line: { color: token("--accent"), width: 2 }, fill: "tozeroy", fillcolor: token("--accent-soft"),
      hovertemplate: "%{x} h<br>Cumul %{y:.2f} %<extra></extra>" },
  ], {
    height: 400, barmode: "overlay", hovermode: "closest",
    xaxis: hourAxis({ anchor: "y2", showgrid: false }),
    yaxis: axis("Part du jour (%)", { domain: [0.56, 1], rangemode: "tozero" }),
    yaxis2: axis("Cumul (%)", { domain: [0, 0.5], range: [low - room, high + room] }),
    annotations: [
      mark(high, `Excédent max. ${pct(h.dV_plus_pct)}`, -18),
      mark(low, `Déficit max. ${pct(h.dV_minus_pct)}`, 18),
    ],
  }];
}

function populationChart(h) {
  const years = h.population_by_year.map((_, i) => i);
  const last = years.length - 1;
  return [[{
    type: "scatter", mode: "lines", x: years, y: h.population_by_year, line: { color: token("--accent"), width: 2 },
    hovertemplate: "Année %{x}<br>%{y:,.0f} hab.<extra></extra>",
  }, {
    type: "scatter", mode: "markers+text", x: [0, last], y: [h.population_by_year[0], h.Pn], hoverinfo: "skip",
    text: [number(h.population_by_year[0], 0), number(h.Pn, 0)], textposition: ["top right", "top left"],
    marker: { size: 9, color: token("--accent") }, textfont: { size: 13 }, cliponaxis: false,
  }], {
    height: 360, hovermode: "x",
    xaxis: axis("Années à partir d'aujourd'hui", { showgrid: false, zeroline: false, dtick: last > 10 ? 5 : 1 }),
    yaxis: axis("Habitants", { rangemode: "tozero", tickformat: ",.0f" }),
  }];
}

export function mount(main) {
  const { steps, study } = state;
  const h = study.hydraulics;
  main.innerHTML = html`
    <h1 tabindex="-1">Hydraulique</h1>
    ${moduleVerdict("M1")}
    <ul class="kpis four">${kpis(h, steps).map(kpiCard)}</ul>

    <section class="card" aria-labelledby="balance-title">
      <h2 id="balance-title">Bilan horaire de la cuve</h2>
      <p class="hint">L'apport est réparti sur ${number(h.pumping_hours)} h. La cuve se remplit quand l'apport dépasse la
        consommation, et se vide dans le cas contraire. Les pourcentages sont des parts du besoin du jour de pointe.</p>
      <div class="player"></div>
      <div class="balance-grid">
        <div>
          <p class="legend"><span><i style="background: var(--consumption)"></i>Consommation</span>
            <span><i style="background: var(--supply)"></i>Apport</span>
            <span><i class="line" style="background: var(--accent)"></i>Cumul (apport − consommation)</span></p>
          <div class="balance-chart" style="min-height: 400px"></div>
        </div>
        <div>
          <div class="balance-tank-box"></div>
          <p class="hour-values"></p>
        </div>
      </div>
      ${equation(h)}
      <details><summary>Tableau des 24 heures</summary>
        <div class="table-box"><table>
          <thead><tr><th scope="col">Heure</th><th scope="col" class="num">Consommation</th><th scope="col" class="num">Apport</th>
            <th scope="col" class="num">Excédent</th><th scope="col" class="num">Déficit</th><th scope="col" class="num">Cumul</th></tr></thead>
          <tbody>${h.hourly_table.map(hourRow)}</tbody></table></div></details>
    </section>

    <div class="two-columns">
      <section class="card" aria-labelledby="levels-title">
        <h2 id="levels-title">Niveaux</h2>
        <p class="hint">Le radier doit être assez haut pour donner la pression requise à l'usager le plus défavorisé.</p>
        ${levelsDiagram(h, steps)}
      </section>
      <section class="card" aria-labelledby="population-title">
        <h2 id="population-title">Population</h2>
        <p class="hint">Croissance de ${value(`${number(steps.get("M1.POP.Pn").inputs.tau * 100)} %`, "M1.POP.Pn", "Taux de croissance", "tau")}
          par an sur ${value(`${number(steps.get("M1.POP.Pn").inputs.n)} ans`, "M1.POP.Pn", "Horizon", "n")}.</p>
        <div class="population-chart" style="min-height: 360px"></div>
      </section>
    </div>

    <h2 class="section">Conduites de la cuve</h2>
    <div class="card table-box"><table class="pipes">
      <thead><tr><th scope="col">Conduite</th><th scope="col" class="num">Débit (L/s)</th><th scope="col" class="num">DN (mm)</th>
        <th scope="col" class="num">Vitesse (m/s)</th><th scope="col">Limites de vitesse</th>
        <th scope="col" class="num">Perte de charge (m)</th></tr></thead>
      <tbody>${h.pipes.map((p) => pipeRow(p, steps))}</tbody></table></div>
    ${checksCard()}`;
  fillChecks(main, "M1");

  const chart = mountChart(main.querySelector(".balance-chart"), ...balanceChart(h));
  const population = mountChart(main.querySelector(".population-chart"), ...populationChart(h));
  const tank = mountBalanceTank(main.querySelector(".balance-tank-box"), h);
  const values = main.querySelector(".hour-values");
  const result = main.querySelector(".equation");
  // the rates are constant during one hour: the balance is a straight line between two hours
  const ends = [0, ...h.hourly_table.map((r) => r.cumulative_pct)];
  let shown = null;
  const player = mountPlayer(main.querySelector(".player"), {
    max: DAY, start: DAY, hoursPerSecond: HOURS_PER_SECOND, label: "Heure de la journée", text: (t) => `${t} h`,
    draw(t, playing) {
      const hour = Math.min(Math.floor(t), DAY - 1);
      const row = h.hourly_table[hour];
      tank.draw(ends[hour] + (ends[hour + 1] - ends[hour]) * (t - hour), row.supply_pct, row.consumption_pct);
      chart.progress(t, true);
      result.classList.toggle("waiting", t < DAY);
      main.querySelector(".balance-chart").classList.toggle("partial", t < DAY);
      if (hour === shown) return;
      shown = hour;
      values.innerHTML = html`<strong>De ${sentence(row.hour)}</strong>
        <span>Consommation</span>${value(pct(row.consumption_pct), stepOfHour(hour), "Consommation", "C_h")}
        <span>Apport</span>${value(pct(row.supply_pct), stepOfHour(hour), "Apport", "S_h")}
        <span>Cumul en fin d'heure</span>${value(pct(row.cumulative_pct), stepOfHour(hour), "Cumul en fin d'heure")}`;
    },
  });
  const seen = new IntersectionObserver((entries) => {
    entries.filter((e) => e.isIntersecting).forEach((e) => e.target.classList.add("seen"));
  }, { threshold: 0.5 });
  seen.observe(main.querySelector(".levels"));

  return () => {
    player.stop();
    chart.stop();
    population.stop();
    seen.disconnect();
  };
}
