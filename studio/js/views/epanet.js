// EPANET: animated network map, tank level, 24 h curves, table of the selected hour (spec_studio 5.3).

import { html, number } from "../format.js";
import { state } from "../state.js";
import { axis, hourAxis, mountChart, token } from "../viz/charts.js";
import { IDLE_L_S, levelAt, mountNetwork } from "../viz/network.js";
import { mountPlayer } from "../viz/player.js";
import { checksCard, fillChecks, kpiCard, moduleVerdict, value } from "./parts.js";

const HOURS_PER_SECOND = 1;
const SPEEDS = [1, 4];
const clock = (h) => `${h} h`;

const NODE_NAMES = { reservoir: "Source", tank: "Château d'eau", junction: "Refoulement" };
const namesOf = (e) => Object.fromEntries([
  ...e.nodes.map((n) => [n.id, n.village ? `Nœud ${n.id}` : NODE_NAMES[n.type]]),
  ...e.links.map((l) => [l.id, l.type === "pump" ? "Pompe" : `Conduite ${l.id}`]),
]);

/** Limits of the engine checks. vMin is the one of the tank pipes (M1): for information in the network. */
const limitsOf = (steps) => ({
  pMin: steps.get("M1b.EPA.check_Pmin").check.rhs,
  pMax: steps.get("M1b.EPA.check_Pmax").check.rhs,
  vMax: steps.get("M1b.EPA.check_Vmax").check.rhs,
  vMin: steps.get("M1.PIPE.inlet.check_Vmin").check.rhs,
});

function kpis(s, steps, limits) {
  const ok = (id) => steps.get(id).check.ok;
  return [
    { label: "Pression minimale", value: number(s.worst_pressure_m, 1), unit: "mCE", step: "M1b.EPA.check_Pmin",
      detail: `Nœud ${s.worst_pressure_node}, minimum requis ${number(limits.pMin)} mCE`, ok: ok("M1b.EPA.check_Pmin") },
    { label: "Pression maximale", value: number(s.max_pressure_m, 1), unit: "mCE", step: "M1b.EPA.check_Pmax",
      detail: `Nœud ${s.max_pressure_node}, limite ${number(limits.pMax)} mCE`, ok: ok("M1b.EPA.check_Pmax") },
    { label: "Vitesse maximale", value: number(s.worst_velocity_m_s, 2), unit: "m/s", step: "M1b.EPA.check_Vmax",
      detail: `Conduite ${s.worst_velocity_link}, limite ${number(limits.vMax)} m/s`, ok: ok("M1b.EPA.check_Vmax") },
    { label: "Niveau le plus bas de la cuve", value: number(s.tank_level_min_m, 2), unit: "m", step: "M1b.EPA.L_min",
      detail: `Pour ${number(s.Hw_m, 2)} m d'eau à plein`, ok: ok("M1b.EPA.check_tank_empty") },
  ];
}

const legend = (s, limits) => html`
  <div class="map-legend">
    <div><p>Pression aux nœuds (mCE)</p>
      <p class="scale">${value(number(s.worst_pressure_m, 1), "M1b.EPA.check_Pmin", "Pression minimale")}
        <i class="pressure"></i>${value(number(s.max_pressure_m, 1), "M1b.EPA.check_Pmax", "Pression maximale")}</p>
      <p class="hint">Limites : ${number(limits.pMin)} à ${number(limits.pMax)}</p></div>
    <div><p>Vitesse dans les conduites (m/s)</p>
      <p class="scale"><span class="mono">0</span><i class="velocities"></i>
        ${value(number(s.worst_velocity_m_s, 2), "M1b.EPA.check_Vmax", "Vitesse maximale")}</p>
      <p class="hint">Limite : ${number(limits.vMax)}</p></div>
    <ul class="hint">
      <li><i class="swatch error"></i>Hors limites <i class="swatch off"></i>Sans débit, ou pompe</li>
      <li>L'épaisseur suit le débit. Les flèches et les tirets donnent le sens de l'eau ; la vitesse des tirets n'est pas à l'échelle.</li>
    </ul>
  </div>`;

const gauge = (s) => {
  const y = (level) => 190 - (180 * level) / s.Hw_m;
  return html`
    <div class="gauge">
      <svg viewBox="0 0 90 200" aria-hidden="true">
        <rect class="water" x="12" width="66" y="190" height="0"/>
        <path class="dashed" d="M12 ${y(s.tank_level_min_m)}H78M12 ${y(s.tank_level_max_m)}H78"/>
        <path class="concrete-line" d="M12 6V190H78V6"/>
      </svg>
      <dl>
        <dt>Niveau à <span class="gauge-hour"></span></dt><dd class="mono level"></dd>
        <dt>Plus haut de la journée</dt><dd>${value(`${number(s.tank_level_max_m, 2)} m`, "M1b.EPA.L_max", "Niveau le plus haut")}</dd>
        <dt>Plus bas de la journée</dt><dd>${value(`${number(s.tank_level_min_m, 2)} m`, "M1b.EPA.L_min", "Niveau le plus bas")}</dd>
        <dt>Cuve pleine</dt><dd>${value(`${number(s.Hw_m, 2)} m`, "M1b.EPA.Hw_tank", "Hauteur d'eau, cuve pleine")}</dd>
      </dl>
    </div>`;
};

/** 24 h curves of a node (pressure), of a pipe (velocity and flow) or of the pump (flow). */
function curves(e, limits, id) {
  const node = e.nodes.find((n) => n.id === id);
  const link = e.links.find((l) => l.id === id);
  const series = (y, color, label, unit, yaxis = "y") => ({
    type: "scatter", mode: "lines", x: e.times, y, yaxis, line: { color: token(color), width: 2 },
    hovertemplate: `%{x} h<br>${label} %{y:.2f} ${unit}<extra></extra>`,
  });
  const x = { range: [0, e.times.length - 1], dtick: 4, showgrid: false };
  if (node) {
    const tank = node.type === "tank";
    const limit = tank ? e.summary.Hw_m : limits.pMin;
    const color = token(tank ? "--muted" : "--error");
    return [[series(e.pressure[id], "--pressure-high", tank ? "Niveau" : "Pression", tank ? "m" : "mCE")], {
      height: 250, hovermode: "x", xaxis: hourAxis(x),
      yaxis: axis(tank ? "Niveau (m)" : "Pression (mCE)", { rangemode: "tozero" }),
      ...(tank || node.village ? {
        shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: limit, y1: limit, line: { color, width: 1, dash: "dash" } }],
        annotations: [{ xref: "paper", x: 1, y: limit, xanchor: "right", yanchor: tank ? "bottom" : "top", showarrow: false,
          text: tank ? "Cuve pleine" : "Minimum requis", font: { size: 11, color } }],
      } : {}),
    }];
  }
  if (link.type === "pump") {
    return [[series(e.flow[id], "--supply", "Débit", "L/s")],
      { height: 250, hovermode: "x", xaxis: hourAxis(x), yaxis: axis("Débit (L/s)", { rangemode: "tozero" }) }];
  }
  return [[
    series(e.velocity[id], "--velocity-high", "Vitesse", "m/s"),
    series(e.flow[id], "--supply", "Débit", "L/s", "y2"),
  ], {
    height: 290, hovermode: "x", xaxis: hourAxis({ ...x, anchor: "y2" }),
    yaxis: axis("Vitesse (m/s)", { domain: [0.56, 1], rangemode: "tozero" }),
    yaxis2: axis("Débit (L/s)", { domain: [0, 0.44], rangemode: "tozero" }),
  }];
}

const good = html`<span class="mark ok">✔</span> Conforme`;
const bad = html`<span class="mark error">✘</span> Hors limites`;

/** Columns of the two tables: [title, numeric, content(row, hour), changes with the hour]. */
const tables = (e, names, limits) => ({
  nodes: {
    title: "Nœud",
    rows: e.nodes,
    columns: [
      ["Cote (m)", true, (n) => number(n.elev, 2)],
      ["Pression (mCE)", true, (n, h) => (n.type === "reservoir" ? "–" : number(e.pressure[n.id][h], 2)), true],
      ["État", false, (n, h) => {
        if (!n.village) return "Hors du village : non vérifié";
        const p = e.pressure[n.id][h];
        return p >= limits.pMin && p <= limits.pMax ? good : bad;
      }, true],
    ],
  },
  links: {
    title: "Conduite",
    rows: e.links,
    columns: [
      ["De", false, (l) => names[l.from]],
      ["Vers", false, (l) => names[l.to]],
      ["DN (mm)", true, (l) => number(l.dn)],
      ["Longueur (m)", true, (l) => number(l.length)],
      ["Débit (L/s)", true, (l, h) => number(Math.abs(e.flow[l.id][h]) < IDLE_L_S ? 0 : e.flow[l.id][h], 2), true],
      ["Vitesse (m/s)", true, (l, h) => (l.type === "pipe" ? number(Math.abs(e.velocity[l.id][h]), 2) : "–"), true],
      ["État", false, (l, h) => {
        if (Math.abs(e.flow[l.id][h]) < IDLE_L_S) return "À l'arrêt";
        if (l.type !== "pipe") return "En marche";
        const v = Math.abs(e.velocity[l.id][h]);
        return v > limits.vMax ? bad : v < limits.vMin ? html`${good}, lente` : good;
      }, true],
    ],
  },
});

export function mount(main) {
  const { steps, study } = state;
  const e = study.epanet;
  const s = e.summary;
  const names = namesOf(e);
  const limits = limitsOf(steps);
  const inp = study.files.find((f) => f.kind === "M1b_inp");
  const slow = s.links_peak.filter((l) => l.velocity_ok === false && l.velocity_m_s < limits.vMin).length;
  main.innerHTML = html`
    <div class="title-row"><h1 tabindex="-1">EPANET</h1>
      <span class="badge engine">Moteur EPANET 2.2 via WNTR</span>
      ${inp ? html`<a class="button" href="${inp.url}" download="${inp.name}">Télécharger le modèle (.inp)</a>` : ""}</div>
    ${moduleVerdict("M1b")}
    <ul class="kpis four">${kpis(s, steps, limits).map(kpiCard)}</ul>
    <section class="card" aria-labelledby="map-title">
      <h2 id="map-title">Réseau du village sur 24 h</h2>
      <p class="hint">Village type de ${number(s.n_junctions)} nœuds, positions schématiques. Cliquez sur un nœud ou une conduite
        pour voir sa courbe. Au clavier, utilisez les boutons du tableau.
        Le modèle place la cuve à la cote minimale du radier,
        ${value(`${number(s.tank_elevation_m, 2)} m`, "M1.LEV.Cr", "Cote minimale du radier")}.</p>
      <div class="player"></div>
      <div class="map-grid">
        <div><div class="network-map" role="group" aria-label="Plan du réseau, les valeurs sont dans le tableau"></div>
          ${legend(s, limits)}</div>
        <div class="map-side">
          <h3>Niveau de la cuve</h3>${gauge(s)}
          <h3 class="curve-title" aria-live="polite"></h3><div class="curve"></div>
        </div>
      </div>
    </section>
    <div class="title-row section"><h2>Résultats à <span class="table-hour"></span></h2>
      <fieldset class="segmented"><legend class="visually-hidden">Tableau affiché</legend>
        <label><input type="radio" name="table" value="nodes" checked><span>Nœuds</span></label>
        <label><input type="radio" name="table" value="links"><span>Conduites</span></label></fieldset></div>
    <p class="lead">Ces valeurs horaires sortent directement de la simulation, sans formule intermédiaire. Les valeurs extrêmes,
      en haut de page, ouvrent leur vérification.
      ${slow ? `À l'heure de pointe (${clock(s.peak_hour)}), ${slow} conduites sur ${s.links_peak.length} sont sous
        ${number(limits.vMin)} m/s : elles sont notées « lente », pour information.` : ""}</p>
    <div class="card table-box results"></div>
    ${checksCard()}`;
  fillChecks(main, "M1b");
  const $ = (selector) => main.querySelector(selector);

  let hour = s.peak_hour;
  let time = hour;
  let selected = null;
  let chart = null;

  // Table: built once per kind, then only the cells that change are written again
  const kinds = tables(e, names, limits);
  let live = [];
  const firstCell = (r) => (r.type === "reservoir" ? names[r.id] : html`
    <button type="button" data-select="${r.id}" aria-pressed="${r.id === selected}">${names[r.id]}</button>`);
  const drawTable = () => {
    const { title, rows, columns } = kinds[$("input[name=table]:checked").value];
    const box = $(".results");
    box.innerHTML = html`<table>
      <thead><tr><th scope="col">${title}</th>
        ${columns.map(([name, numeric]) => html`<th scope="col" class="${numeric ? "num" : ""}">${name}</th>`)}</tr></thead>
      <tbody>${rows.map((r) => html`<tr class="${r.id === selected ? "selected" : ""}"><th scope="row">${firstCell(r)}</th>
        ${columns.map(([, numeric, content]) => html`<td class="${numeric ? "num mono" : ""}">${content(r, hour)}</td>`)}</tr>`)}
      </tbody></table>`;
    live = [...box.querySelectorAll("tbody tr")].flatMap((tr, i) => columns.flatMap(([, , content, changes], j) =>
      (changes ? [{ cell: tr.cells[j + 1], content: (h) => html`${content(rows[i], h)}` }] : [])));
  };

  const select = (id) => {
    if (id === selected || e.nodes.some((n) => n.id === id && n.type === "reservoir")) return;
    selected = id;
    map.select(id);
    $(".curve-title").textContent = `${names[id]} sur 24 h`;
    chart?.stop();
    chart = mountChart($(".curve"), ...curves(e, limits, id));
    chart.progress(time);
    main.querySelectorAll("[data-select]").forEach((button) => {
      button.setAttribute("aria-pressed", button.dataset.select === id);
      button.closest("tr").classList.toggle("selected", button.dataset.select === id);
    });
  };

  const map = mountNetwork($(".network-map"), e, limits, names, select);
  const water = $(".gauge .water");
  const showHour = () => {
    $(".gauge-hour").textContent = clock(hour);
    $(".table-hour").textContent = clock(hour);
    $(".level").textContent = `${number(e.tank_level[hour], 2)} m`;
    live.forEach(({ cell, content }) => { cell.innerHTML = content(hour); });
  };
  const player = mountPlayer($(".player"), {
    max: e.times.length - 1, start: hour, hoursPerSecond: HOURS_PER_SECOND, speeds: SPEEDS,
    label: "Heure de la simulation", text: clock,
    draw(t) {
      time = t;
      map.draw(t);
      chart?.progress(t);
      const height = (180 * levelAt(e.tank_level, t)) / s.Hw_m;
      water.setAttribute("y", 190 - height);
      water.setAttribute("height", height);
      if (Math.floor(t) === hour) return;
      hour = Math.floor(t);
      showHour();
    },
  });
  drawTable();
  showHour();
  select(s.worst_pressure_node);
  $(".results").addEventListener("click", (event) => {
    const id = event.target.closest("tr")?.querySelector("[data-select]")?.dataset.select;
    if (id) select(id);
  });
  main.querySelectorAll("input[name=table]").forEach((input) => input.addEventListener("change", drawTable));

  return () => {
    player.stop();
    map.stop();
    chart?.stop();
  };
}
