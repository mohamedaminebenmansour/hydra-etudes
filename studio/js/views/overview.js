// Vue d'ensemble: verdict, key numbers, 3D tower, most critical checks.

import { html, number, numberIn } from "../format.js";
import { state } from "../state.js";
import { mountTower } from "../viz/tower3d.js";
import { critical, marginText } from "./checks.js";
import { kpiCard, verdict } from "./parts.js";

const CRITICAL_COUNT = 5;

function kpis() {
  const { study, steps } = state;
  const { cost, geometry, hydraulics, epanet } = study;
  const check = (id) => steps.get(id)?.check?.ok ?? null;
  const overturning = steps.get("M6.STAB.overturning");
  return [
    { label: "Volume utile", value: number(geometry.dimensions.V_useful_m3, 1), unit: "m³", step: "M2.GEO.V",
      detail: `Besoin calculé : ${number(hydraulics.V_total_m3, 1)} m³`, ok: check("M1.CAP.check_volume") },
    { label: "Cote minimale du radier", value: number(hydraulics.levels.Cr_m, 2), unit: "m", step: "M1.LEV.Cr",
      detail: `Cuve à ${number(geometry.dimensions.tower_height_m, 2)} m du sol, minimum ${number(hydraulics.levels.Hs_m, 2)} m`,
      ok: check("M1.LEV.check_height") },
    { label: "Pression minimale du réseau", value: number(epanet.summary.worst_pressure_m, 1), unit: "mCE",
      step: "M1b.EPA.check_Pmin", ok: check("M1b.EPA.check_Pmin"),
      detail: `Minimum requis : ${number(epanet.summary.p_min_m, 1)} mCE` },
    { label: "Sécurité au renversement", value: number(overturning.value, 2), unit: "", step: overturning.id,
      detail: `Minimum requis : ${number(overturning.check.rhs, 2)}`, ok: overturning.check.ok },
    { label: "Acier", value: number(cost.steel_kg, 0), unit: "kg", step: "M8.COST.steel", input: "M_s",
      detail: "Cuve, fût et radier" },
    { label: "Béton", value: number(cost.concrete_m3, 1), unit: "m³", step: "M8.COST.concrete", input: "V_c",
      detail: "Cuve, fût et radier" },
  ];
}

const criticalRow = (r) => html`
  <li><button type="button" data-step-id="${r.id}">
    <span class="mark ${r.ok ? "ok" : "error"}">${r.ok ? "✔" : "✘"}<span class="visually-hidden">
      ${r.ok ? "Conforme" : "Non conforme"}</span></span>
    <span class="title">${r.title}</span>
    <span class="mono values">${numberIn(r.lhs, r.unit)} / ${numberIn(r.rhs, r.unit)} ${r.unit}</span>
    <span class="mono margin"><span class="visually-hidden">marge </span>${marginText(r)}</span>
  </button></li>`;

export function mount(main) {
  const { checks_ok: ok, checks_ko: ko } = state.study.meta;
  main.innerHTML = html`
    <h1 tabindex="-1">Vue d'ensemble</h1>
    ${verdict(ok, ko)}
    ${state.study.design_loop.converged ? "" : html`<p class="verdict warning">Le dimensionnement n'a pas convergé : les dimensions, les
      quantités et le coût affichés ne sont pas définitifs.</p>`}
    <div class="overview-grid">
      <section class="card tower" aria-label="Château d'eau en 3D"></section>
      <div class="overview-side">
        <ul class="kpis">${kpis().map(kpiCard)}</ul>
        <section class="card" aria-labelledby="critical-title">
          <h2 id="critical-title">Vérifications les plus critiques</h2>
          <p class="hint">Valeur / limite, puis marge. La marge la plus faible est en premier.</p>
          <ol class="critical">${critical(CRITICAL_COUNT).map(criticalRow)}</ol>
        </section>
      </div>
    </div>`;
  return mountTower(main.querySelector(".tower"), state.study.geometry).stop;
}
