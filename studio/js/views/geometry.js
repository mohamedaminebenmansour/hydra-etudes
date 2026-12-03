// Géométrie: dimensioned section, 3D tower and list of elements, highlighted together (spec_studio 5.4).

import { html, number } from "../format.js";
import { state } from "../state.js";
import { sectionDiagram } from "../viz/section.js";
import { mountTower } from "../viz/tower3d.js";
import { checksCard, fillChecks, kpiCard, linkElements, moduleVerdict, value } from "./parts.js";

const kpis = (d, steps) => [
  { label: "Volume utile", value: number(d.V_useful_m3, 1), unit: "m³", step: "M2.GEO.V", ok: steps.get("M2.GEO.check_V")?.check.ok,
    detail: `Demandé : ${number(state.study.meta.project.tank_volume_m3, 1)} m³` },
  { label: "Diamètre intérieur", value: number(d.D_m, 2), unit: "m", step: "M2.GEO.D",
    detail: `Hauteur d'eau ${number(d.Hw_m, 2)} m` },
  { label: "Hauteur totale", value: number(d.z_top_m, 2), unit: "m", step: "M3.WIND.kH", input: "H",
    detail: `Fond de cuve à ${number(d.tower_height_m, 2)} m du sol` },
  { label: "Diamètre du radier", value: number(d.raft_d_m, 2), unit: "m", step: "M2.GEO.raft_D",
    detail: `Posé à ${number(d.raft_depth_m, 2)} m de profondeur` },
];

const row = (r) => html`
  <tr data-element="${r.name}"><th scope="row">${r.label}</th>
    <td class="num">${r.volume_m3 ? value(number(r.volume_m3, 2), r.name === "water" ? "M2.GEO.V" : `M2.EL.${r.name}.V`, `Volume, ${r.label}`) : "–"}</td>
    <td class="num">${value(number(r.weight_kn, 1), `M3.TD.${r.name}`, `Poids, ${r.label}`)}</td></tr>`;

const total = (label, volume, weight) => html`
  <tr><th scope="row">${label}</th><td class="num">${volume}</td><td class="num">${weight}</td></tr>`;

export function mount(main) {
  const { steps, study } = state;
  const { geometry, loads, cost } = study;
  main.innerHTML = html`
    <h1 tabindex="-1">Géométrie</h1>
    ${moduleVerdict("M2")}
    <ul class="kpis four">${kpis(geometry.dimensions, steps).map(kpiCard)}</ul>
    <div class="geometry-grid">
      <section class="card" aria-labelledby="section-title">
        <h2 id="section-title">Coupe verticale</h2>
        <p class="hint">Cotes et niveaux en mètres, niveau ±0,00 au terrain. Passez la souris sur un élément pour le voir dans la
          coupe, en 3D et dans la liste.</p>
        ${sectionDiagram(geometry)}
      </section>
      <div class="geometry-side">
        <section class="card tower small" aria-label="Château d'eau en 3D"></section>
        <section class="card table-box"><table class="elements">
          <thead><tr><th scope="col">Élément</th><th scope="col" class="num">Volume (m³)</th><th scope="col" class="num">Poids (kN)</th></tr></thead>
          <tbody>${loads.table.map(row)}</tbody>
          <tfoot>
            ${total("Total, cuve vide", value(number(cost.concrete_m3, 2), "M8.COST.concrete", "Volume de béton", "V_c"),
              value(number(loads.takedown.G_empty_kn, 1), "M3.TD.G_empty", "Poids total, cuve vide"))}
            ${total("Total, cuve pleine", "", value(number(loads.takedown.G_full_kn, 1), "M3.TD.G_full", "Poids total, cuve pleine"))}
          </tfoot></table></section>
      </div>
    </div>
    ${checksCard()}`;
  fillChecks(main, "M2");
  let tower = null;
  const select = linkElements(main.querySelector(".geometry-grid"), (name) => tower?.highlight(name));
  tower = mountTower(main.querySelector(".tower"), geometry, { onHover: select, dimensions: false });
  return tower.stop;
}
