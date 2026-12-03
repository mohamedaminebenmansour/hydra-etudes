// Ferraillage: wall bands, shaft section, table of the elements, steel ratio (spec_studio 5.7).

import { badge, html, number } from "../format.js";
import { state } from "../state.js";
import { THICKER, annulusDiagram, tensionColor, wallDiagram } from "../viz/rebar.js";
import { checkGauge, checksCard, comboName, fillChecks, kpiCard, moduleVerdict, value } from "./parts.js";

const mpa = (kpa) => `${number(kpa / 1e3, 2)} MPa`;
const cm2 = (x, unit) => `${number(x * 1e4, 2)} ${unit.replace("m2", "cm²")}`;
const decimal = (text) => text.replaceAll(".", ",").replaceAll("kNm", "kN·m").replaceAll("cm2", "cm²");

function kpis({ rc, cost, foundation }, steps) {
  const strongest = rc.wall_bands.reduce((a, b) => (b.T > a.T ? b : a));
  const bending = steps.get("M5.SHAFT.check_MRd");
  return [
    { label: "Acier total", value: number(cost.steel_kg, 0), unit: "kg", step: "M8.COST.steel", input: "M_s",
      detail: `Cuve et fût ${number(rc.steel_total_kg, 0)} kg, radier ${number(foundation.raft.steel_kg, 0)} kg` },
    { label: "Ratio d'acier moyen", value: number(cost.ratio_kg_m3, 1), unit: "kg/m³", step: "M8.RATIO.total",
      detail: `Pour ${number(cost.concrete_m3, 1)} m³ de béton` },
    { label: "Traction maximale du voile", value: number(strongest.T, 1), unit: "kN/m", step: `M3.HOOP.B${strongest.band}`,
      detail: `Bande ${strongest.band}, sous ${number(strongest.h, 2)} m d'eau` },
    { label: "Moment dans le fût", value: number(bending.value, 0), unit: "kN·m", step: bending.id, ok: bending.check.ok,
      detail: `Résistance : ${number(bending.check.rhs, 0)} kN·m` },
  ];
}

/* Wall ---------------------------------------------------------------------------------------- */

const wallCard = (study, upright) => {
  const { rc, geometry, meta } = study;
  const designs = rc.wall_bands.map((b) => rc.elements.find((e) => e.step === `M5.WALL.B${b.band}`));
  return html`
    <section class="card" aria-labelledby="wall-title">
      <h2 id="wall-title">Voile de la cuve</h2>
      <p class="hint">La pression de l'eau tend le voile comme un cerceau, plus fort vers le bas. Choisissez une bande pour suivre le
        calcul de ses cerces. Épaisseur du voile dessinée ×${THICKER}, barres grossies.</p>
      <div class="wall-grid">
        <div>${wallDiagram(geometry, rc.wall_bands, designs, upright, meta.hypotheses.cover_water_m)}
          <p class="tension-scale hint">Traction : 0 <i style="background: linear-gradient(to right, ${tensionColor(0)}, ${tensionColor(1)})"></i>
            ${number(Math.max(...rc.wall_bands.map((b) => b.T)), 1)} kN/m</p></div>
        <div>
          <fieldset class="segmented bands"><legend class="visually-hidden">Bande du voile</legend><b aria-hidden="true">Bande</b>
            ${rc.wall_bands.map((b) => html`<label><input type="radio" name="band" value="${b.band}"><span>${b.band}</span></label>`)}</fieldset>
          <ol class="chain" aria-live="polite"></ol>
        </div>
      </div>
    </section>`;
};

/** T -> As required -> bars -> stresses of one band. */
function chain(band) {
  const { steps } = state;
  const id = `M5.WALL.B${band.band}`;
  const step = (name) => steps.get(`${id}.${name}`);
  const area = (name, label) => value(cm2(step(name).value, step(name).unit), step(name).id, `${label}, bande ${band.band}`);
  const needs = [["As_u", "Résistance (ELU)"], ["As_ser", "Fissuration (ELS)"], ["As_min", "Minimum"]];
  const largest = Math.max(...needs.map(([name]) => step(name).value));
  const stress = (label, name) => {
    const { id: check, check: c } = step(name);
    return html`<dt>${label}</dt><dd>${value(mpa(c.lhs), check, `${label}, bande ${band.band}`)} ≤ ${mpa(c.rhs)}
      <span class="mark ${c.ok ? "ok" : "error"}">${c.ok ? "✔" : "✘"}<span class="visually-hidden">${c.ok ? "Conforme" : "Non conforme"}</span></span></dd>`;
  };
  return html`
    <li><h3>Traction</h3><p>Sous ${number(band.h, 2)} m d'eau : <strong>${value(`${number(band.T, 1)} kN/m`, `M3.HOOP.B${band.band}`,
      `Traction, bande ${band.band}`)}</strong></p></li>
    <li><h3>Acier nécessaire : ${area("As_req", "Acier nécessaire")}</h3>
      <dl class="facts">${needs.map(([name, label]) => html`<dt>${label}${step(name).value === largest ? html` <span class="badge engine">retenu</span>` : ""}</dt>
        <dd>${area(name, label)}</dd>`)}</dl></li>
    <li><h3>Barres</h3><p>${band.bars} : <strong>${area("As_prov", "Acier mis en place")}</strong></p></li>
    <li><h3>Contraintes en service</h3><dl class="facts">${stress("Acier", "check_sigma_s")}${stress("Béton tendu (étanchéité)", "check_watertight")}</dl>
      <p class="hint">Limite d'étanchéité : valeur DEMO, à confirmer par l'ingénieur.</p></li>`;
}

/* Shaft --------------------------------------------------------------------------------------- */

function shaftCard({ rc, geometry, loads, meta }) {
  const { steps } = state;
  const shaft = rc.elements.find((e) => e.part === "shaft");
  const { drawing } = annulusDiagram(geometry, shaft, meta.hypotheses.cover_other_m);
  const governing = loads.governing.find((g) => g.step === "M5.SHAFT.M_Rd");
  const normal = steps.get("M5.SHAFT.M_Rd").inputs.N_Ed;
  const steel = (name) => cm2(steps.get(name).value, steps.get(name).unit);
  return html`
    <section class="card" aria-labelledby="annulus-title">
      <h2 id="annulus-title">Section du fût</h2>
      <p class="hint">Anneau de béton avec des barres verticales le long des deux faces. Barres grossies.</p>
      <div class="annulus-grid">
        ${drawing}
        <div>
          <h3>Flexion composée : moment et effort normal ensemble</h3>
          <p class="hint">${governing ? html`Cas déterminant ${comboName(governing.combo)}. ` : ""}Moment résistant calculé avec l'effort normal du même cas,
            ${value(`${number(normal, 0)} kN`, "M5.SHAFT.M_Rd", "Effort normal du cas déterminant", "N_Ed")}, ${steps.get("M5.SHAFT.check_MRd").check.ok
              ? "et avec l'acier strictement nécessaire : il est donc proche du moment appliqué. L'acier mis en place donne la réserve."
              : "et avec l'acier maximal permis : le moment appliqué le dépasse, le fût est trop petit."}</p>
          <ul class="gauges">
            ${checkGauge("Moment", "M5.SHAFT.check_MRd", (x) => `${number(x, 0)} kN·m`)}
            ${checkGauge("Compression du béton (ELS)", "M5.SHAFT.check_sigma_els", mpa)}
            ${checkGauge("Cisaillement", "M5.SHAFT.check_tau", mpa)}
          </ul>
          <dl class="facts">
            <dt>Acier vertical nécessaire, total</dt><dd>${value(steel("M5.SHAFT.As_req"), "M5.SHAFT.As_req", "Acier vertical nécessaire")}</dd>
            <dt>Minimum</dt><dd>${value(steel("M5.SHAFT.As_min"), "M5.SHAFT.As_min", "Acier vertical minimal")}</dd>
            <dt>Mis en place</dt><dd>${value(cm2(steps.get("M5.SHAFT.steel_kg").inputs.As_v, "m2"), "M5.SHAFT.steel_kg", "Acier vertical mis en place", "As_v")}</dd>
          </dl>
          <p class="hint">Les ouvertures du fût (porte, passages) ne sont pas prises en compte.</p>
        </div>
      </div>
    </section>`;
}

/* Elements ------------------------------------------------------------------------------------ */

const SERVICE = /\.check_(sigma|watertight)/; // the other checks of an element are ultimate (ELU, ACC) or steel areas

/** Checks of an element; a slab or a raft also shares those of its whole section (shear). */
function checksOf(element) {
  const shared = element.step.replace(/\.[^.]+$/, "");
  return state.study.trace.filter((s) => s.check && [element.step, shared].some((id) => s.id.startsWith(`${id}.check_`)));
}

function limitState(element, checks) {
  if (!checks.length) return html`<td>–</td>`;
  const worst = checks.reduce((a, b) => (b.check.margin_pct < a.check.margin_pct ? b : a));
  const ok = checks.every((s) => s.check.ok);
  return html`<td><button type="button" class="mark ${ok ? "ok" : "error"}" data-step-id="${worst.id}"
    title="${worst.title_fr ?? worst.title}" aria-label="${element.name} : ${ok ? "conforme" : "non conforme"}, voir la vérification la plus critique">${ok ? "✔" : "✘"}</button></td>`;
}

function elementsCard(rc, raft) {
  const { steps } = state;
  const area = (e, name, label) => {
    const step = steps.get(`${e.step}.${name}`);
    if (step) return value(cm2(step.value, step.unit), step.id, `${label}, ${e.name}`);
    if (e.part === "shaft") return value(cm2(steps.get("M5.SHAFT.steel_kg").inputs.As_v, "m2"), "M5.SHAFT.steel_kg", `${label}, ${e.name}`, "As_v");
    return cm2(e[name], e.bars.spacing_m === null ? "m2" : "m2/m");
  };
  const row = (e) => {
    const checks = checksOf(e);
    const ok = e.checks && checks.every((s) => s.check.ok); // also the shear of the whole slab or raft
    return html`<tr class="${ok ? "" : "failed"}"><th scope="row">${e.name}</th><td>${decimal(e.force.split(", As")[0])}</td>
      <td class="num">${area(e, "As_req", "Acier nécessaire")}</td><td class="num">${area(e, "As_min", "Acier minimal")}</td>
      <td>${e.bars.label}${e.bars.fits ? "" : html`<br><strong class="mark error">Trop de barres pour la place disponible</strong>`}</td><td class="num">${area(e, "As_prov", "Acier mis en place")}</td>
      ${limitState(e, checks.filter((s) => !SERVICE.test(s.id)))}${limitState(e, checks.filter((s) => SERVICE.test(s.id)))}
      <td>${badge(ok)}</td></tr>`;
  };
  return html`
    <h2 class="section">Aciers par élément</h2>
    <p class="hint">Section totale pour les ceintures et le fût, par mètre pour les autres. ✔ ou ✘ ouvre la vérification la plus critique.
      Les aciers du radier sont calculés à l'ELU et à l'ELS, pas encore sous séisme.</p>
    <div class="card table-box"><table class="rebar">
      <thead><tr><th scope="col">Élément</th><th scope="col">Effort (ELU)</th><th scope="col" class="num">Nécessaire</th><th scope="col" class="num">Minimum</th>
        <th scope="col">Barres</th><th scope="col" class="num">Mis en place</th><th scope="col">ELU</th><th scope="col">ELS</th><th scope="col">État</th></tr></thead>
      <tbody>${[...rc.elements, ...raft].map(row)}</tbody></table></div>`;
}

function ratioCard({ cost, geometry }) {
  const label = Object.fromEntries(geometry.elements.map((e) => [e.name, e.label]));
  const largest = Math.max(...cost.steel_ratios.map((r) => r.ratio_kg_m3));
  return html`
    <section class="card" aria-labelledby="ratio-title">
      <h2 id="ratio-title">Ratio d'acier par élément</h2>
      <p class="hint">Poids d'acier divisé par le volume de béton. Recouvrements, ancrages et chutes non comptés.</p>
      <div class="table-box"><table class="elements ratios">
        <thead><tr><th scope="col">Élément</th><th scope="col" class="num">Béton (m³)</th><th scope="col" class="num">Acier (kg)</th>
          <th scope="col" class="num">Ratio (kg/m³)</th><th scope="col"><span class="visually-hidden">Barre du ratio</span></th></tr></thead>
        <tbody>${cost.steel_ratios.map((r) => html`<tr><th scope="row">${label[r.part]}</th><td class="num">${number(r.volume_m3, 2)}</td>
          <td class="num">${number(r.steel_kg, 0)}</td>
          <td class="num">${value(number(r.ratio_kg_m3, 1), `M8.RATIO.${r.part}`, `Ratio d'acier, ${label[r.part]}`)}</td>
          <td class="bar-cell"><span class="fill" style="width: ${(100 * r.ratio_kg_m3) / largest}%"></span></td></tr>`)}</tbody>
        <tfoot><tr><th scope="row">Ensemble</th><td class="num">${number(cost.concrete_m3, 2)}</td><td class="num">${number(cost.steel_kg, 0)}</td>
          <td class="num">${value(number(cost.ratio_kg_m3, 1), "M8.RATIO.total", "Ratio d'acier de l'ensemble")}</td><td></td></tr></tfoot></table></div>
    </section>`;
}

export function mount(main) {
  const { study, steps } = state;
  const { rc, foundation } = study;
  const upright = rc.elements.find((e) => e.part === "wall" && e.step.endsWith(".base"));
  main.innerHTML = html`
    <h1 tabindex="-1">Ferraillage</h1>
    ${moduleVerdict("M5")}
    <ul class="kpis four">${kpis(study, steps).map(kpiCard)}</ul>
    <div class="stack">${wallCard(study, upright)}${shaftCard(study)}</div>
    ${elementsCard(rc, foundation.raft.steel)}
    <div class="stack after">${ratioCard(study)}</div>
    ${checksCard()}`;
  fillChecks(main, "M5");

  const show = (chosen) => {
    main.querySelectorAll(".bands input").forEach((input) => { input.checked = Number(input.value) === chosen; });
    main.querySelectorAll("[data-band]").forEach((g) => g.classList.toggle("current", Number(g.dataset.band) === chosen));
    main.querySelector(".chain").innerHTML = chain(rc.wall_bands.find((b) => b.band === chosen));
  };
  main.querySelector(".bands").addEventListener("change", (event) => show(Number(event.target.value)));
  main.querySelector(".wall-bands svg").addEventListener("click", (event) => {
    const band = event.target.closest("[data-band]");
    if (band) show(Number(band.dataset.band));
  });
  show(rc.wall_bands.reduce((a, b) => (b.T > a.T ? b : a)).band);
}
