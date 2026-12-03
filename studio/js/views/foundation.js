// Fondation: soil pressure, overturning and sliding, raft diameter by iteration (spec_studio 5.8).

import { badge, html, number } from "../format.js";
import { state } from "../state.js";
import { iterationsDiagram, mountPlan, mountPressure, mountTilt, onReducedArea, tiltHint } from "../viz/soil.js";
import { checksCard, comboBar, comboName, fillChecks, gauge, idOf, kpiCard, linkComboBar, moduleVerdict, value } from "./parts.js";

const FULL_FACTOR = 5; // end of the gauges of the safety factors

function kpis({ raft }, steps) {
  const pressure = steps.get("M6.SOIL.check_pressure");
  const governing = (id) => state.study.loads.governing.find((g) => g.step === id)?.combo;
  const factor = (label, id) => {
    const step = steps.get(id);
    return { label, value: step ? number(step.value, 2) : "–", unit: "", step: id, ok: step?.check.ok,
      detail: step ? `Minimum ${number(step.check.rhs, 1)}, ${comboName(governing(id))}` : "Aucune charge horizontale" };
  };
  return [
    { label: "Diamètre du radier", value: number(raft.d, 2), unit: "m", step: "M6.ITER.Dr", detail: `Épaisseur ${number(raft.thickness, 2)} m` },
    { label: "Pression sur le sol", value: number(pressure.value, 0), unit: "kPa", step: pressure.id, ok: pressure.check.ok,
      detail: `Limite ${number(pressure.check.rhs, 0)} kPa, ${comboName(governing(pressure.id))}` },
    factor("Sécurité au renversement", "M6.STAB.overturning"),
    factor("Sécurité au glissement", "M6.STAB.sliding"),
  ];
}

const soilCard = () => html`
  <section class="card" aria-labelledby="soil-title">
    <div class="title-row"><h2 id="soil-title">Radier et pression sur le sol</h2><span class="soil-state"></span></div>
    <p class="hint soil-text"></p>
    <div class="soil-grid">
      <div class="pressure-box"></div>
      <div><h3>Vue de dessus</h3><div class="plan-box"></div>
        <ul class="legend"><li><i class="point"></i>Point d'application de la charge</li>
          <li><i class="limit"></i>Limite : <span class="e-value"></span></li>
          <li class="of-uplift"><i class="reduced"></i>Aire réduite A′</li></ul></div>
    </div>
  </section>`;

const stabilityCard = () => html`
  <section class="card" aria-labelledby="stability-title">
    <h2 id="stability-title">Renversement et glissement</h2>
    <p class="hint stability-text"></p>
    <div class="tilt-grid">
      <div><div class="tilt-box"></div><p class="hint">${tiltHint}</p></div>
      <div class="stability"></div>
    </div>
  </section>`;

/** Moments and safety factors of one combination; overturning is checked in service and under earthquake. */
function stability(c, largest) {
  const { steps } = state;
  const id = `M6.STAB.${idOf(c.combo)}`;
  const bar = (label, name, moment, step) => html`
    <li><span>${label}</span><span class="track"><span class="fill ${name}" style="width: ${(100 * moment) / largest}%"></span></span>
      ${value(`${number(moment, 0)} kN·m`, step, label)}</li>`;
  const factor = (label, name) => {
    const { id: check, check: k } = steps.get(`${id}.${name}`);
    return gauge({ label, ok: k.ok, at: k.lhs / FULL_FACTOR, limit: k.rhs / FULL_FACTOR, body: value(number(k.lhs, 2), check, label),
      detail: `Minimum ${number(k.rhs, 1)}${k.lhs > FULL_FACTOR ? `. La barre s'arrête à ${FULL_FACTOR}` : ""}` });
  };
  if (c.FS_overturning === null) {
    return html`<p class="empty">${c.M ? "Le renversement et le glissement sont vérifiés en service (ELS) et sous séisme (ACC), pas à l'ELU."
      : "Cette combinaison n'a pas de charge horizontale : rien ne pousse le château à se renverser ou à glisser."}</p>`;
  }
  return html`
    <h3>Moments autour du bord du radier</h3>
    <ul class="bars wide">${bar("Stabilisant : poids × rayon", "holding", c.M_stab, `${id}.M_stab`)}
      ${bar("Renversant", "pushing", c.M, `M6.SOIL.${idOf(c.combo)}.M`)}</ul>
    <h3>Coefficients de sécurité</h3>
    <ul class="gauges">${factor("Renversement", "check_FS_o")}${c.FS_sliding === null ? "" : factor("Glissement", "check_FS_s")}</ul>`;
}

function casesTable(cases) {
  const cell = (text, step, name) => html`<td class="num">${step && state.steps.has(step) ? value(text, step, name) : text}</td>`;
  const row = (c) => {
    const soil = `M6.SOIL.${idOf(c.combo)}`;
    const stab = `M6.STAB.${idOf(c.combo)}`;
    const name = comboName(c.combo);
    const fs = (x) => (x === null ? "–" : number(x, 2));
    return html`<tr data-combo="${c.combo}"><th scope="row"><button type="button" class="link" data-pick="${c.combo}">${name}</button></th>
      ${cell(number(c.N, 0), `${soil}.N`, `N, ${name}`)}${cell(number(c.M, 0), `${soil}.M`, `M, ${name}`)}
      ${cell(number(c.e, 3), `${soil}.e`, `Excentricité, ${name}`)}${cell(number(c.smax, 1), `${soil}.s_max`, `Pression maximale, ${name}`)}
      ${cell(number(c.smin, 1), `${soil}.s_min`, `Pression minimale, ${name}`)}${cell(number(c.s34, 1), `${soil}.s_34`, `Pression aux trois quarts, ${name}`)}
      ${cell(number(c.sref, 1), `${soil}.check_pressure`, `Pression comparée, ${name}`)}<td class="num">${number(c.q_allowed, 0)}</td>
      ${cell(fs(c.FS_overturning), `${stab}.FS_o`, `Renversement, ${name}`)}${cell(fs(c.FS_sliding), `${stab}.FS_s`, `Glissement, ${name}`)}
      <td>${badge(c.ok)}</td></tr>`;
  };
  return html`
    <h2 class="section">Toutes les combinaisons</h2>
    <p class="hint">Le nom d'une combinaison l'affiche dans les dessins. « Comparée » est la pression vérifiée : σ ¾, ou N/A′ si le radier se soulève.</p>
    <div class="card table-box"><table class="combinations cases">
      <thead><tr><td></td><th colspan="3" scope="colgroup">Sous le radier</th><th colspan="5" scope="colgroup">Pression sur le sol (kPa)</th>
          <th colspan="2" scope="colgroup">Sécurité</th><td></td></tr>
        <tr><th scope="col">Combinaison</th>${["N (kN)", "M (kN·m)", "e (m)", "σ max", "σ min", "σ ¾", "Comparée", "Limite", "Renv.", "Gliss."]
          .map((t) => html`<th scope="col" class="num">${t}</th>`)}<th scope="col">État</th></tr></thead>
      <tbody>${cases.map(row)}</tbody></table></div>`;
}

function iterationsCard({ iterations, converged }) {
  const tries = iterations.flatMap((pass) => pass.raft.map((r) => ({ ...r, pass: pass.iteration })));
  return html`
    <section class="card" aria-labelledby="iterations-title">
      <h2 id="iterations-title">Recherche du diamètre du radier</h2>
      <p class="hint">Le moteur agrandit le radier jusqu'à ce que toutes les combinaisons soient conformes. Puis il recalcule la tour avec ce
        radier (passe suivante). ${converged ? "Le calcul a convergé." : "Le calcul n'a pas convergé : dimensions non définitives."}</p>
      ${iterationsDiagram(iterations)}
      <details><summary>Tableau des essais</summary><div class="table-box"><table>
        <thead><tr><th scope="col">Passe</th><th scope="col" class="num">Diamètre (m)</th><th scope="col">Combinaisons non conformes</th></tr></thead>
        <tbody>${tries.map((t) => html`<tr><td>${t.pass}</td><td class="num">${number(t.Dr_m, 2)}</td>
          <td>${t.failing.length ? t.failing.map(comboName).join(" ; ") : "Aucune"}</td></tr>`)}</tbody></table></div></details>
    </section>`;
}

export function mount(main) {
  const { steps, study } = state;
  const { geometry, loads, foundation, design_loop: loop } = study;
  main.innerHTML = html`
    <h1 tabindex="-1">Fondation</h1>
    ${moduleVerdict("M6")}
    <ul class="kpis four">${kpis(foundation, steps).map(kpiCard)}</ul>
    ${comboBar()}
    <div class="stack">${soilCard()}${stabilityCard()}</div>
    ${casesTable(foundation.cases)}
    <div class="stack after">${iterationsCard(loop)}</div>
    ${checksCard()}`;
  fillChecks(main, "M6");
  const $ = (selector) => main.querySelector(selector);

  const drawings = [
    mountPressure($(".pressure-box"), geometry, foundation, steps),
    mountPlan($(".plan-box"), geometry, foundation, steps),
    mountTilt($(".tilt-box"), geometry),
  ];
  const largest = Math.max(...foundation.cases.map((c) => Math.max(c.M_stab ?? 0, c.M)));
  const first = loads.governing.find((g) => g.step === "M6.SOIL.check_pressure")?.combo ?? foundation.cases[0].combo;
  const pick = linkComboBar(main, first, (combo) => {
    const c = foundation.cases.find((x) => x.combo === combo);
    const reduced = onReducedArea(c, steps);
    drawings.forEach((drawing) => drawing.show(c));
    const soil = ["pressure", "uplift", "e"].map((name) => steps.get(`M6.SOIL.${idOf(combo)}.check_${name}`));
    $(".soil-state").innerHTML = badge(soil.every((s) => s?.check.ok !== false));
    $(".soil-text").textContent = reduced
      ? `Un côté du radier se soulève, car le sol ne peut pas tirer. La pression est alors vérifiée sur l'aire réduite A′ (Eurocode 7).
        Ce soulèvement partiel n'est accepté que sous séisme (hypothèse DEMO, à confirmer par l'ingénieur).`
      : c.smin < 0 ? "Un côté du radier se soulève, ce qui n'est pas accepté pour cette combinaison."
      : `Tout le radier appuie sur le sol. La pression aux trois quarts (σ ¾) est comparée à la limite.`;
    const e = steps.get(`M6.SOIL.${idOf(combo)}.check_e`);
    $(".e-value").innerHTML = html`e ≤ ${value(`${number(e.check.rhs, 2)} m`, e.id, "Limite de l'excentricité")}`;
    $(".of-uplift").hidden = !reduced;
    $(".stability-text").textContent = `${comboName(combo)}. Le poids retient le château, le vent ou le séisme le pousse.`;
    $(".stability").innerHTML = stability(c, largest);
    main.querySelectorAll("[data-combo]").forEach((r) => r.classList.toggle("governing", r.dataset.combo === combo));
  });
  $(".cases").addEventListener("click", (event) => {
    const combo = event.target.closest("[data-pick]")?.dataset.pick;
    if (!combo) return;
    pick(combo);
    $(".combo-bar").scrollIntoView({ block: "center" });
  });
  return () => drawings.forEach((drawing) => drawing.stop());
}
