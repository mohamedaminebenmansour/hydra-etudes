// Structure: deformed shape, N, V, M of the shaft, PyNite cross-check, periods (spec_studio 5.6).

import { badge, html, number } from "../format.js";
import { state } from "../state.js";
import { mountPlayer } from "../viz/player.js";
import { mountDeformed, mountForces } from "../viz/shaft.js";
import { checksCard, comboBar, comboName, fillChecks, idOf, kpiCard, linkComboBar, moduleVerdict, value } from "./parts.js";

const MAX_FACTOR = 500;
const FACTORS = [500, 200, 100, 50, 20, 10, 5, 2, 1];
const FORCES = [["N", "kN"], ["V", "kN"], ["M", "kN·m"]];
const SMALL = 0.001;

const percent = (x) => (Math.abs(x) < SMALL ? `< ${number(SMALL)} %` : `${number(Math.abs(x), 2)} %`);
const mm = (x, decimals = 2) => `${number(x * 1e3, decimals)} mm`;
const section = (k) => `S${String(k).padStart(2, "0")}`;

function kpis(s) {
  const { steps } = state;
  const limit = steps.get("M4.DISP.check");
  const fe = steps.get("M4.FE.check_base");
  const force = (label, id, unit) => ({ label, value: number(steps.get(id).value, 0), unit, step: id,
    detail: `Au pied du fût, ${comboName(steps.get(id).note)}` });
  return [
    force("Effort normal maximal", "M4.STAT.N_max", "kN"),
    force("Moment maximal", "M4.STAT.M_max", "kN·m"),
    { label: "Déplacement sous le vent", value: number(s.top_displacement * 1e3, 2), unit: "mm", step: limit.id, ok: limit.check.ok,
      detail: `Limite H/${number(steps.get("M4.DISP.limit").inputs.k)} : ${mm(limit.check.rhs, 0)}` },
    { label: "Écart avec PyNite", value: percent(s.fe_max_diff_pct).replace(" %", ""), unit: "%", step: fe.id, ok: fe.check.ok,
      detail: `Efforts au pied, limite ${number(fe.check.rhs)} %` },
  ];
}

const shaftCard = (count) => html`
  <section class="card" aria-labelledby="shaft-title">
    <div class="title-row"><h2 id="shaft-title">Déformée et efforts dans le fût</h2>
      <label class="check-label"><input type="checkbox" id="envelope" checked> Enveloppe des ${count} combinaisons</label></div>
    <div class="shaft-grid">
      <div>
        <div class="player load-player"></div>
        <div class="slider-row"><label for="amplify">Amplification</label>
          <input type="range" id="amplify" min="1" max="${MAX_FACTOR}" step="1"><output class="mono" for="amplify"></output></div>
        <div class="deformed-box"></div>
      </div>
      <div>
        <p class="hint point"></p>
        <ul class="legend"><li><i class="of-combo"></i>Combinaison affichée</li>
          <li class="of-envelope"><i class="of-all"></i>Entre le minimum et le maximum de toutes les combinaisons</li></ul>
        <div class="forces-box"></div>
      </div>
    </div>
    <p class="hint about-shape"></p>
    <details><summary>Tableau des efforts par section</summary><div class="table-box sections-box"></div></details>
  </section>`;

const sectionsTable = (sections, combo) => html`<table>
  <thead><tr><th scope="col" class="num">Hauteur (m)</th>${FORCES.map(([key, unit]) => html`<th scope="col" class="num">${key} (${unit})</th>`)}</tr></thead>
  <tbody>${sections.map((p, k) => html`<tr><th scope="row" class="num">${number(p.z, 2)}</th>
    ${FORCES.map(([key]) => html`<td class="num">${value(number(p[key][combo], 1), `M4.STAT.${idOf(combo)}.${section(k)}.${key}`,
      `${key} à ${number(p.z, 2)} m`)}</td>`)}</tr>`)}</tbody></table>`;

function checkCard(s) {
  const { steps } = state;
  const line = (label, id) => {
    const { check } = steps.get(id);
    return html`<tr><th scope="row">${label}</th><td class="num">${value(percent(check.lhs), id, `Écart, ${label}`)}</td>
      <td class="num">${number(check.rhs)} %</td><td>${badge(check.ok)}</td></tr>`;
  };
  const all = ["M4.FE.check_base", "M4.FE.check_disp", "M4.MODAL.check_empty", "M4.MODAL.check_full"].every((id) => steps.get(id).check.ok);
  const pdelta = steps.get("M4.FE.pdelta");
  const cell = (x) => html`<td class="num">${number(x, 1)}</td>`;
  return html`
    <section class="card" aria-labelledby="fe-title">
      <div class="title-row"><h2 id="fe-title">Contrôle par éléments finis</h2>
        <span class="badge ${all ? "ok" : "error"}">${all ? "✔ Confirmé par PyNite" : "✘ Écart avec PyNite"}</span></div>
      <p class="hint">Le même fût, avec les mêmes charges, est calculé deux fois : par la statique et par le logiciel PyNite. Ce contrôle
        porte sur le calcul, pas sur les hypothèses de charges.</p>
      <table class="compact">
        <thead><tr><th scope="col">Comparaison</th><th scope="col" class="num">Écart</th><th scope="col" class="num">Limite</th><th scope="col">État</th></tr></thead>
        <tbody>${line("Efforts au pied du fût", "M4.FE.check_base")}${line("Déplacement en tête", "M4.FE.check_disp")}
          ${line("Période, cuve vide", "M4.MODAL.check_empty")}${line("Période, cuve pleine", "M4.MODAL.check_full")}</tbody></table>
      ${pdelta ? html`<p class="hint">Effet du second ordre (P-Delta) sous le vent : moment au pied multiplié par
        ${value(number(pdelta.value, 4), pdelta.id, "Amplification P-Delta")}.</p>` : ""}
      <details><summary>Efforts au pied, par combinaison</summary><div class="table-box"><table>
        <thead><tr><td></td>${FORCES.map(([key, unit]) => html`<th scope="colgroup" colspan="2" class="num">${key} (${unit})</th>`)}<td></td></tr>
          <tr><th scope="col">Combinaison</th>${FORCES.map(() => html`<th scope="col" class="num">Statique</th><th scope="col" class="num">PyNite</th>`)}
            <th scope="col" class="num">Écart</th></tr></thead>
        <tbody>${s.fe_check.map((r) => html`<tr><th scope="row">${comboName(`${r.combination}_${r.case}`)}</th>
          ${cell(r.N_statics_kn)}${cell(r.N_fe_kn)}${cell(r.V_statics_kn)}${cell(r.V_fe_kn)}${cell(r.M_statics_knm)}${cell(r.M_fe_knm)}
          <td class="num">${percent(r.max_diff_pct)}</td></tr>`)}</tbody></table></div></details>
    </section>`;
}

function periodsCard(s) {
  const longest = Math.max(...Object.values(s.periods).flatMap((p) => [p.analytic, p.fe, p.fe_distributed_mass]));
  const bar = (label, name, seconds, step) => html`
    <li><span>${label}</span><span class="track"><span class="fill ${name}" style="width: ${(100 * seconds) / longest}%"></span></span>
      ${value(`${number(seconds, 3)} s`, step, `Période, ${label}`)}</li>`;
  const group = (which, label) => {
    const p = s.periods[which];
    return html`<h3>${label}</h3><ul class="bars">
      ${bar("Formule T = 2π√(m/K)", "by-hand", p.analytic, `M3.PER.T_${which}`)}
      ${bar("PyNite, même masse", "by-fe", p.fe, `M4.MODAL.T_lumped_${which}`)}
      ${bar("PyNite, masse répartie", "by-fe", p.fe_distributed_mass, `M4.MODAL.T_${which}`)}</ul>
      <p class="hint">Masse répartie : écart de ${value(percent(state.steps.get(`M4.MODAL.diff_dist_M3_${which}`).value),
        `M4.MODAL.diff_dist_M3_${which}`, "Écart avec la masse répartie")} avec la formule.</p>`;
  };
  return html`
    <section class="card" aria-labelledby="periods-title">
      <h2 id="periods-title">Périodes propres</h2>
      <p class="hint">Durée d'une oscillation libre du château. La formule place un tiers de la masse du fût en tête, PyNite peut
        aussi la répartir sur la hauteur.</p>
      ${group("empty", "Cuve vide")}${group("full", "Cuve pleine")}
    </section>`;
}

export function mount(main) {
  const { geometry, loads, structure: s } = state.study;
  const combos = loads.combinations.map((c) => c.combo);
  main.innerHTML = html`
    <h1 tabindex="-1">Structure</h1>
    ${moduleVerdict("M4")}
    <ul class="kpis four">${kpis(s).map(kpiCard)}</ul>
    ${comboBar()}
    ${shaftCard(combos.length)}
    <div class="two-columns even">${checkCard(s)}${periodsCard(s)}</div>
    ${checksCard()}`;
  fillChecks(main, "M4");
  const $ = (selector) => main.querySelector(selector);

  let combo = null;
  const showPoint = (k) => {
    const p = s.sections[k ?? 0];
    const place = k === null || k === 0 ? "Au pied du fût" : `À ${number(p.z, 2)} m du sol`;
    $(".point").textContent = `${place} : ${FORCES.map(([key, unit]) => `${key} = ${number(p[key][combo], 1)} ${unit}`).join(", ")}.`;
  };
  const shape = mountDeformed($(".deformed-box"), geometry, s.deformed);
  const forces = mountForces($(".forces-box"), geometry, s.sections, state.steps, showPoint);

  const slider = $("#amplify");
  const amplify = () => {
    shape.amplify(Number(slider.value));
    $(".slider-row output").textContent = `×${number(Number(slider.value))}`;
  };
  // the combination that bends the shaft most, drawn with about a tenth of its height
  const first = loads.governing.find((g) => g.step === "M5.SHAFT.M_Rd")?.combo ?? combos.at(-1);
  const tip = s.deformed[first].at(-1);
  slider.value = FACTORS.find((n) => n * tip.u <= 0.11 * (tip.z - s.sections[0].z)) ?? 1;
  slider.addEventListener("input", amplify);
  amplify();
  const player = mountPlayer($(".load-player"), {
    max: 100, start: 100, rate: 50, unit: "% de la charge", label: "Part de la charge appliquée", text: (t) => `${t} %`,
    draw: (t) => shape.load(t / 100),
  });
  $("#envelope").addEventListener("change", (event) => {
    forces.envelope(event.target.checked);
    $(".legend .of-envelope").hidden = !event.target.checked;
  });
  linkComboBar(main, first, (chosen) => {
    combo = chosen;
    shape.show(combo);
    forces.show(combo);
    showPoint(null);
    $(".sections-box").innerHTML = sectionsTable(s.sections, combo);
    const { type } = loads.combinations.find((c) => c.combo === combo);
    $(".about-shape").textContent = !s.deformed[combo].at(-1).u
      ? "Cette combinaison n'a pas de charge horizontale : le fût reste droit, sans effort tranchant ni moment."
      : `Déformée élastique calculée par PyNite. ${type === "ACC"
        ? "Séisme : déplacement sous les efforts de calcul, non multiplié par le coefficient de comportement q."
        : `La limite H/${number(state.steps.get("M4.DISP.limit").inputs.k)} concerne le vent en service, cuve pleine.`} Efforts calculés à ${s.sections.length} niveaux, tracé linéaire entre eux.`;
  });
  return () => {
    player.stop();
    shape.stop();
    forces.stop();
  };
}
