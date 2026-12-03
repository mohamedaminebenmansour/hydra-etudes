// Charges: weights and centre of gravity, wind, Housner earthquake model, combinations (spec_studio 5.5).

import { badge, html, number } from "../format.js";
import { state } from "../state.js";
import { mountHousner } from "../viz/housner.js";
import { mountGravity, mountWind, windSamples } from "../viz/towerloads.js";
import { checksCard, fillChecks, kpiCard, linkElements, moduleVerdict, value } from "./parts.js";

const BAR_ORDER = ["raft", "shaft", "bottom_slab", "bottom_ring_beam", "wall", "top_ring_beam", "roof", "waterproofing", "water"];
const NAMED_SHARE = 0.1; // a narrower part of the bar has its name in the table only
const CASES = { EMPTY: "Cuve vide", FULL: "Cuve pleine" };

const kn = (x, decimals = 1) => `${number(x, decimals)} kN`;

const kpis = ({ takedown: t, wind, seismic }) => [
  { label: "Poids, cuve vide", value: number(t.G_empty_kn, 0), unit: "kN", step: "M3.TD.G_empty", detail: "Radier compris" },
  { label: "Poids, cuve pleine", value: number(t.G_full_kn, 0), unit: "kN", step: "M3.TD.G_full",
    detail: `Dont eau : ${kn(t.W_water_kn, 0)}` },
  { label: "Vent normal (NV65)", value: number(wind.V_kn, 1), unit: "kN", step: "M3.WIND.V",
    detail: `Résultante à ${number(wind.z_resultant_m, 2)} m du sol` },
  ...(seismic ? [{ label: "Séisme, cuve pleine", value: number(seismic.V_kn, 1), unit: "kN", step: "M3.SEIS.V",
    detail: `Cuve vide : ${kn(seismic.V_empty_kn)}` }] : []),
];

const caseToggle = (name) => html`
  <fieldset class="segmented case"><legend class="visually-hidden">État de la cuve</legend>
    ${Object.entries(CASES).map(([key, label]) => html`<label><input type="radio" name="${name}" value="${key}"><span>${label}</span></label>`)}
  </fieldset>`;

/* Weights ------------------------------------------------------------------------------------- */

function weightsCard(loads, geometry) {
  const rows = Object.fromEntries(loads.table.map((r) => [r.name, r]));
  const group = Object.fromEntries(geometry.elements.map((e) => [e.name, e.type]));
  const t = loads.takedown;
  const part = (r) => html`
    <button type="button" class="${r.name === "water" ? "water" : group[r.name] ?? "container"}" data-element="${r.name}"
      data-step-id="M3.TD.${r.name}" style="flex-grow: ${r.weight_kn}" title="${r.label} : ${kn(r.weight_kn)}"
      aria-label="${r.label} : ${kn(r.weight_kn)}, voir le calcul">${r.weight_kn > NAMED_SHARE * t.G_full_kn ? r.label : ""}</button>`;
  return html`
    <section class="card weights" aria-labelledby="weights-title">
      <div class="title-row"><h2 id="weights-title">Poids et centre de gravité</h2>${caseToggle("weights-case")}</div>
      <div class="weights-grid">
        <div>
          <div class="weight-bar">${BAR_ORDER.filter((n) => rows[n]).map((n) => part(rows[n]))}<i></i></div>
          <ul class="totals">
            <li data-case="EMPTY">Cuve vide ${value(kn(t.G_empty_kn), "M3.TD.G_empty", "Poids total, cuve vide")}</li>
            <li data-case="FULL">Cuve pleine ${value(kn(t.G_full_kn), "M3.TD.G_full", "Poids total, cuve pleine")}</li>
          </ul>
          <div class="table-box"><table class="elements">
            <thead><tr><th scope="col">Élément</th><th scope="col" class="num">Poids (kN)</th><th scope="col" class="num">Masse (t)</th>
              <th scope="col" class="num">Hauteur du centre (m)</th></tr></thead>
            <tbody>${loads.table.map((r) => html`<tr data-element="${r.name}"><th scope="row">${r.label}</th>
              <td class="num">${value(number(r.weight_kn, 1), `M3.TD.${r.name}`, `Poids, ${r.label}`)}</td>
              <td class="num">${number(r.weight_t, 2)}</td><td class="num">${number(r.z_m, 2)}</td></tr>`)}</tbody></table></div>
        </div>
        <div class="gravity-box"></div>
      </div>
    </section>`;
}

/* Wind ---------------------------------------------------------------------------------------- */

/** Coefficients of a combination, as used by the engine. */
function factorsOf(c) {
  const { gG, gWa, gQ } = state.steps.get(`M3.COMB.${c.name}.${c.case}.N_sb`).inputs;
  const { gW, gE } = state.steps.get(`M3.COMB.${c.name}.${c.case}.V_sb`).inputs;
  return { gG, gWa, gQ, gW, gE };
}

/** Effect of the wind on the soil, tank empty or full: results of M6 for the service combination with wind. */
function windEffect(which) {
  const { loads, foundation } = state.study;
  const combination = loads.combinations.find((c) => c.type === "ELS" && c.case === which && factorsOf(c).gW);
  if (!combination) return "";
  const { name, combo } = combination;
  const result = foundation.cases.find((c) => c.combo === combo);
  const stability = `M6.STAB.${name}.${which}.FS_o`;
  return html`
    <dt class="head">Sur le sol, ${CASES[which].toLowerCase()} (${name})</dt>
    <dt>Charge verticale</dt><dd>${value(kn(result.N), `M6.SOIL.${name}.${which}.N`, "Charge verticale sur le sol")}</dd>
    <dt>Moment</dt><dd>${value(`${number(result.M, 1)} kN·m`, `M6.SOIL.${name}.${which}.M`, "Moment sous le radier")}</dd>
    <dt>Excentricité</dt><dd>${value(`${number(result.e, 3)} m`, `M6.SOIL.${name}.${which}.e`, "Excentricité")}</dd>
    ${state.steps.has(stability) ? html`<dt>Sécurité au renversement</dt>
      <dd>${value(number(result.FS_overturning, 1), stability, "Sécurité au renversement sous vent")}</dd>` : ""}`;
}

const windCard = ({ wind, wind_profile: profile }) => html`
  <section class="card wind" aria-labelledby="wind-title">
    <div class="title-row"><h2 id="wind-title">Vent (NV65)</h2>${caseToggle("wind-case")}</div>
    <p class="hint">La pression augmente avec la hauteur. La force du vent est la même cuve vide ou pleine, mais une cuve vide pèse
      moins et résiste moins au renversement.</p>
    <div class="wind-grid">
      <div><div class="wind-box"></div><p class="hint point"></p></div>
      <dl class="facts">
        <dt>Pression de base à 10 m</dt><dd>${value(`${number(wind.q10_kpa, 2)} kPa`, "M3.WIND.q10", "Pression de base à 10 m")}</dd>
        <dt>Coefficient de hauteur au sommet</dt><dd>${value(number(wind.kH_top, 3), "M3.WIND.kH", "Coefficient de hauteur au sommet")}</dd>
        <dt>Effet de dimension δ</dt><dd>${value(number(wind.delta, 3), "M3.WIND.delta", "Effet de dimension")}</dd>
        <dt>Résultante, vent normal</dt><dd>${value(kn(wind.V_kn), "M3.WIND.V", "Résultante, vent normal")}</dd>
        <dt>Résultante, vent extrême</dt><dd>${value(kn(wind.V_extreme_kn), "M3.WIND.V_extreme", "Résultante, vent extrême")}</dd>
        <dt>Moment au pied du fût</dt><dd>${value(`${number(wind.M_shaft_base_knm, 1)} kN·m`, "M3.WIND.M_shaft_base", "Moment au pied du fût")}</dd>
      </dl>
    </div>
    <details><summary>Tableau du profil</summary><div class="table-box"><table>
      <thead><tr><th scope="col" class="num">Hauteur (m)</th><th scope="col" class="num">Pression q (kPa)</th><th scope="col" class="num">Force t (kN/m)</th></tr></thead>
      <tbody>${windSamples(profile).map((p) => html`<tr><td class="num">${number(p.z, 2)}</td><td class="num">${number(p.q, 3)}</td>
        <td class="num">${number(p.t, 2)}</td></tr>`)}</tbody></table></div></details>
  </section>`;

/* Earthquake ---------------------------------------------------------------------------------- */

function seismicCard(s, freeboard) {
  if (!s) {
    return html`<section class="card" aria-labelledby="seismic-title"><h2 id="seismic-title">Séisme</h2>
      <p class="hint">Aucune action sismique dans ce projet (accélération du sol nulle) : le modèle de Housner n'est pas calculé.</p></section>`;
  }
  const cell = (x, decimals, step, name) => html`<td class="num">${value(number(x, decimals), step, name)}</td>`;
  const line = (label, unit, decimals, [i, stepI], [c, stepC]) => html`<tr><th scope="row">${label} (${unit})</th>
    ${cell(i, decimals, stepI, `${label}, masse impulsive`)}${cell(c, decimals, stepC, `${label}, masse convective`)}</tr>`;
  return html`
    <section class="card" aria-labelledby="seismic-title">
      <h2 id="seismic-title">Séisme : modèle de Housner</h2>
      <p class="hint">Une partie de l'eau bouge avec la cuve (masse impulsive mi). L'autre ballotte lentement (masse convective mc, sur
        ressorts) et forme une vague.</p>
      <div class="player seismic-player"></div>
      <div class="housner-grid">
        <div><div class="housner-box"></div>
          <p class="hint">Déplacement des masses et de la cuve : <strong>amplifié ×<span class="factor"></span></strong>. Vague :
            hauteur réelle (×1). Périodes réelles, mouvement libre à partir du maximum, sans amortissement.</p></div>
        <div>
          <table class="masses">
            <thead><tr><td></td><th scope="col" class="num"><i class="impulsive"></i>Impulsive</th>
              <th scope="col" class="num"><i class="convective"></i>Convective</th></tr></thead>
            <tbody>
              ${line("Masse d'eau", "t", 1, [s.mi_t, "M3.SEIS.mi"], [s.mc_t, "M3.SEIS.mc"])}
              ${line("Hauteur", "m", 2, [s.hi_m, "M3.SEIS.hi"], [s.hc_m, "M3.SEIS.hc"])}
              ${line("Période", "s", 3, [s.Ti_s, "M3.SEIS.Ti"], [s.Tc_s, "M3.SEIS.Tc"])}
              ${line("Accélération", "m/s²", 3, [s.Sd_i_m_s2, "M3.SEIS.Sd_i"], [s.Sd_c_m_s2, "M3.SEIS.Sd_c"])}
              ${line("Déplacement", "mm", 1, [s.d_i_m * 1e3, "M3.SEIS.d_i"], [s.d_c_m * 1e3, "M3.SEIS.d_c"])}
              ${line("Effort V", "kN", 1, [s.Vi_kn, "M3.SEIS.Vi"], [s.Vc_kn, "M3.SEIS.Vc"])}
            </tbody></table>
          <dl class="facts">
            <dt>Effort total V = √(Vi² + Vc²)</dt><dd><strong>${value(kn(s.V_kn), "M3.SEIS.V", "Effort sismique total")}</strong></dd>
            <dt>Masse de la structure, comptée dans Vi</dt><dd>${value(`${number(s.ms_t, 1)} t`, "M3.SEIS.ms", "Masse de la structure")}</dd>
            <dt>Vague</dt><dd>${value(`${number(s.d_max_m, 2)} m`, "M3.SEIS.d_max", "Hauteur de la vague")}</dd>
            <dt>Revanche disponible</dt><dd>${value(`${number(freeboard, 2)} m`, "M3.SEIS.check_freeboard", "Revanche", "f")}</dd>
            <dt>La vague reste dans la cuve</dt><dd>${badge(state.steps.get("M3.SEIS.check_freeboard").check.ok)}</dd>
          </dl>
        </div>
      </div>
    </section>`;
}

/* Combinations -------------------------------------------------------------------------------- */

// [result, end of the step id, name]
const FORCES = [["N_shaft_base_kn", "N_sb", "N au pied du fût"], ["V_shaft_base_kn", "V_sb", "V au pied du fût"],
  ["M_shaft_base_knm", "M_sb", "M au pied du fût"], ["N_raft_kn", "N_raft", "N sous le radier"], ["M_raft_knm", "M_raft", "M sous le radier"]];

function combinationsCard({ combinations, governing }) {
  const largest = Object.fromEntries(FORCES.map(([key]) => [key, Math.max(...combinations.map((c) => c[key]))]));
  const forceCell = (c, [key, step, name]) => {
    const isMax = c[key] > 0 && c[key] === largest[key];
    return html`<td class="num ${isMax ? "max" : ""}">${isMax ? html`<small>max.</small>` : ""}
      ${value(number(c[key], 0), `M3.COMB.${c.name}.${c.case}.${step}`, `${name}, ${c.name}, ${CASES[c.case]}`)}</td>`;
  };
  const row = (c) => {
    const reasons = governing.filter((g) => g.combo === c.combo);
    return html`<tr class="${reasons.length ? "governing" : ""}">
      <th scope="row">${c.name}</th><td class="case-name">${CASES[c.case]}</td>
      ${Object.values(factorsOf(c)).map((f) => html`<td class="num">${f ? number(f, 2) : "–"}</td>`)}
      ${FORCES.map((f) => forceCell(c, f))}
      <td class="reasons">${reasons.map((g) => html`<button type="button" class="value" data-step-id="${g.step}">${g.label}</button>`)}</td></tr>`;
  };
  return html`
    <h2 class="section">Combinaisons</h2>
    <p class="hint">La combinaison déterminante est surlignée : c'est elle qui dimensionne le fût ou la fondation. Les efforts sous le
      radier ne comptent pas encore le poids des terres.</p>
    <div class="card table-box"><table class="combinations">
      <thead>
        <tr><td colspan="2"></td><th colspan="5" scope="colgroup">Coefficients</th><th colspan="3" scope="colgroup">Pied du fût</th>
          <th colspan="2" scope="colgroup">Sous le radier</th><td></td></tr>
        <tr><th scope="col">Nom</th><th scope="col">État</th>
          ${["Poids", "Eau", "Expl.", "Vent", "Séisme"].map((t) => html`<th scope="col" class="num">${t}</th>`)}
          ${["N (kN)", "V (kN)", "M (kN·m)", "N (kN)", "M (kN·m)"].map((t) => html`<th scope="col" class="num">${t}</th>`)}
          <th scope="col">Déterminante pour</th></tr></thead>
      <tbody>${combinations.map(row)}</tbody></table></div>`;
}

export function mount(main) {
  const { geometry, loads } = state.study;
  main.innerHTML = html`
    <h1 tabindex="-1">Charges</h1>
    ${moduleVerdict("M3")}
    <ul class="kpis four">${kpis(loads).map(kpiCard)}</ul>
    <div class="stack">
      ${weightsCard(loads, geometry)}
      ${windCard(loads)}
      ${seismicCard(loads.seismic, geometry.dimensions.freeboard_m)}
    </div>
    ${combinationsCard(loads)}
    ${checksCard()}`;
  fillChecks(main, "M3");
  const $ = (selector) => main.querySelector(selector);

  linkElements($(".weights"));
  const gravity = mountGravity($(".gravity-box"), geometry, loads.takedown);
  const showPoint = (slice) => {
    const p = slice ?? loads.wind_profile.at(-1);
    $(".wind .point").textContent = `À ${number(p.z, 2)} m du sol : pression ${number(p.q, 3)} kPa, force ${number(p.t, 2)} kN par mètre de hauteur.`;
  };
  mountWind($(".wind-box"), geometry, loads, showPoint);
  showPoint(null);

  // tank empty or full: one state for the weights and the wind
  const water = $(".weight-bar .water");
  const facts = $(".wind .facts");
  const sameFacts = facts.innerHTML;
  const show = (which) => {
    const full = which === "FULL";
    main.querySelectorAll(".case input").forEach((input) => { input.checked = input.value === which; });
    main.querySelectorAll(".totals li").forEach((li) => li.classList.toggle("current", li.dataset.case === which));
    gravity.show(full);
    $(".wind-box").classList.toggle("is-empty", !full);
    water.style.flexGrow = full ? loads.takedown.W_water_kn : 0;
    $(".weight-bar i").style.flexGrow = full ? 0 : loads.takedown.W_water_kn;
    water.disabled = !full;
    facts.innerHTML = sameFacts + windEffect(which);
  };
  main.querySelectorAll(".case").forEach((box) => box.addEventListener("change", (event) => show(event.target.value)));
  show("FULL");

  const seen = new IntersectionObserver((entries) => {
    entries.filter((e) => e.isIntersecting).forEach((e) => e.target.classList.add("seen"));
  }, { threshold: 0.4 });
  seen.observe($(".wind-drawing"));

  const housner = loads.seismic && mountHousner($(".housner-box"), $(".seismic-player"), geometry, loads.seismic);
  if (housner) $(".factor").textContent = number(housner.factor);
  return () => {
    housner?.stop();
    seen.disconnect();
  };
}
