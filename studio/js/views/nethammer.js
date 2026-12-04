// Réseau, coup de bélier: Joukowsky and Michaud, envelope on the profile, verdict per PN, closure time.
// The slider stops on the closure times calculated by the engine: nothing is calculated here.

import { badge, html, number } from "../format.js";
import { m2, mountLongProfile, mountPressures, pkText } from "../viz/longprofile.js";
import { checksBox, fillNetworkChecks, legend, nodeSlider, profileView, stepValue } from "./netparts.js";
import { kpiCard } from "./parts.js";

const envelope = (n) => ({ H_max: n.H_max_m, H_min: n.H_min_m, pn_line: n.pn_line_m, classes: n.classes });
const closureText = (T) => (T === 0 ? "fermeture instantanée" : `fermeture en ${number(T)} s`);

function kpis({ hammer: w, scenario, pipe }) {
  const id = `M10.WH.${scenario.id}`;
  const own = `${id}.PN${pipe.PN_bar}`;
  const ok = (name) => !w.failed.includes(`${id}.${name}`);
  return [
    { label: "Célérité de l'onde", value: number(w.celerity_m_s, 0), unit: "m/s", step: `${own}.a`,
      detail: `Valeur usuelle ${number(w.celerity_reference_m_s)} m/s : surpression de ${m2(w.dH_reference_m)} m` },
    { label: "Fermeture rapide (Joukowsky)", value: m2(w.dH_joukowsky_m), unit: "m", step: `${own}.dH_J`, detail: `Si la vanne ferme en moins de ${number(w.T_critical_s, 1)} s (2 L / a)` },
    { label: "Pression maximale", value: m2(w.P_max_bar), unit: "bar", step: `${own}.P_max`, ok: ok("check_surge"), detail: `Point ${w.P_max_point}, ${pkText(w.pk_P_max)}, ${closureText(w.closure_time_s)}` },
    { label: "Pression minimale", value: m2(w.P_min_m), unit: "m", step: `${id}.check_cavitation`, ok: ok("check_cavitation"),
      detail: `Point ${w.P_min_point}, ${pkText(w.pk_P_min)}. Rupture de veine possible sous ${m2(w.cavitation_limit_m)} m` },
  ];
}

const closureAdvice = ({ hammer: w, scenario }) => {
  const id = `M10.WH.${scenario.id}.T_min`;
  if (w.T_min_s === null) return html`<p class="verdict error"><strong>✘ Aucun temps de fermeture ne suffit</strong> <span>Les limites sont déjà dépassées sans coup de bélier : corriger d'abord les pressions en régime permanent.</span></p>`;
  if (w.T_min_s === 0) return html`<p class="verdict ok"><strong>✔ Pas de temps de fermeture minimal</strong> <span>Même une fermeture instantanée respecte les limites, avec les valeurs DEMO.</span></p>`;
  return html`<p class="verdict warning"><strong>Temps de fermeture minimal : ${stepValue(`${number(w.T_min_s, 1)} s`, id, "Temps de fermeture minimal")}</strong>
    <span>Formule de Michaud, fermeture linéaire. Une vanne réelle agit surtout en fin de course : à confirmer par l'ingénieur.</span></p>`;
};

const classTable = ({ hammer: w, scenario }) => html`
  <table class="compact classes"><caption class="visually-hidden">Verdict du coup de bélier pour chaque classe de pression du même DE</caption>
    <thead><tr><th scope="col">Classe</th>${["Célérité (m/s)", "Surpression (m)", "P max (bar)", "Limite k × PN (bar)", "P max / PN", "P min (m)"].map((t) => html`<th scope="col" class="num">${t}</th>`)}
      <th scope="col">Statique</th><th scope="col">Surpression</th><th scope="col">Cavitation</th></tr></thead>
    <tbody>${w.classes.map((c) => {
      const id = `M10.WH.${scenario.id}.PN${c.PN_bar}`;
      const cell = (text, name, title) => html`<td class="num">${stepValue(text, `${id}.${name}`, title)}</td>`;
      return html`<tr class="${c.adopted ? "selected" : ""}"><th scope="row">PN ${number(c.PN_bar)} (${c.series})${c.adopted ? html` <span class="badge engine">conduite</span>` : html`<span class="hint"> pour comparaison</span>`}</th>
        ${cell(number(c.celerity_m_s, 0), "a", "Célérité")}${cell(m2(c.dH_m), "dH", "Surpression retenue")}${cell(m2(c.P_max_bar), "P_max", "Pression maximale")}
        ${cell(m2(c.limit_bar), "P_adm", "Pression admissible")}<td class="num mono">${number(100 * c.ratio_PN, 0)} %</td>${cell(m2(c.P_min_m), "P_min", "Pression minimale")}
        ${[c.static_ok, c.surge_ok, c.cavitation_ok].map((ok) => html`<td>${badge(ok)}</td>`)}</tr>`;
    })}</tbody></table>`;

export const { mount } = profileView({
  lead: "Ce que la conduite subit quand une vanne se ferme : surpression d'un côté, dépression de l'autre, comparées aux limites.",
  grid: true,
  draw(box, d, grid) {
    if (!grid) return null;
    const w = d.hammer;
    const nodes = grid.closures;
    const own = w.classes.find((c) => c.adopted);
    box.innerHTML = html`
      <ul class="kpis four">${kpis(d).map(kpiCard)}</ul>
      ${closureAdvice(d)}
      <section class="card" aria-labelledby="surge-title"><h2 id="surge-title">Enveloppe des pressions sur le profil</h2>
        ${grid.warning ? html`<p class="verdict warning">${grid.warning}</p>` : ""}
        <div class="variant"><div class="variant-sliders"><div class="closure-slider"></div>
            <div class="variant-tools"><button type="button" class="reset">Valeur retenue</button>
              <p class="hint">Le curseur s'arrête sur les ${nodes.length} temps de fermeture calculés par le moteur, sans valeur intermédiaire.
                Q et H0 sont ceux de l'étude.</p></div></div>
          <div class="variant-results" aria-live="polite"></div></div>
        <div class="lp-box"></div>
        ${legend([["line l-max", "Cote maximale (statique + ΔH)"], ["line l-mini", "Cote minimale (piézométrique − ΔH)"], ["line l-static", "Ligne statique"], ["line l-head", "Ligne piézométrique"],
          ["line l-pn", "Limite k × PN : la conduite doit rester au-dessus"], ["line l-cav", "Rupture de veine : la cote minimale doit rester au-dessus"],
          ["a-o", "Pression positive"], ["a-l", "Dépression admise"], ["a-n", "Rupture de veine possible"]])}
      </section>
      <section class="card net-gap" aria-labelledby="surge-pressures"><h2 id="surge-pressures">Pressions extrêmes le long de la conduite</h2><div class="pressure-box"></div></section>
      <h2 class="section">Verdict par classe de pression, même DE</h2>
      <p class="hint">Pour ${closureText(w.closure_time_s)}, valeur ${w.closure_demo ? "DEMO, à confirmer" : "du projet"}. Les autres classes ont leur propre épaisseur, vitesse et célérité.</p>
      <div class="card table-box">${classTable(d)}</div>
      ${w.remarks.length ? html`<section class="card net-gap" aria-labelledby="surge-notes"><h2 id="surge-notes">Remarques du moteur</h2><ul class="net-remarks">${w.remarks.map((r) => html`<li>${r}</li>`)}</ul></section>` : ""}
      ${checksBox()}`;
    const $ = (s) => box.querySelector(s);
    let current = grid.adopted.closure;
    const series = (n) => [{ name: "maximale", values: n.P_max_m, kind: "l-max" }, { name: "minimale", values: n.P_min_at_m, kind: "l-mini" }];
    const chart = mountLongProfile($(".lp-box"), d, { bands: false, envelope: envelope(nodes[current]), height: 320 });
    const pressures = mountPressures($(".pressure-box"), d, { series: series(nodes[current]), limits: [
      { name: `k × PN : ${m2(own.limit_bar)} bar`, value: w.P_adm_m, kind: "l-pn" },
      { name: `rupture de veine : ${m2(w.cavitation_limit_m)} m`, value: w.cavitation_limit_m, kind: "l-cav" }] });

    const update = () => {
      const n = nodes[current];
      chart.levels({ envelope: envelope(n) });
      pressures.set({ series: series(n) });
      const bad = n.failed.map((id) => grid.checks[id] ?? id);
      $(".variant-results").innerHTML = html`
        <dl class="variant-facts">
          <div><dt>Formule</dt><dd>${n.rapid ? "Joukowsky (rapide)" : "Michaud (lente)"}</dd></div>
          <div><dt>Surpression ΔH</dt><dd class="mono">${m2(n.dH_m)} m</dd></div>
          <div><dt>Pression max.</dt><dd class="mono">${m2(n.P_max_bar)} bar (${number(100 * n.P_max_ratio, 0)} % du PN)</dd></div>
          <div><dt>Pression min.</dt><dd class="mono">${m2(n.P_min_m)} m</dd></div>
        </dl>
        <p class="variant-verdict ${bad.length ? "error" : "ok"}">${bad.length ? html`<strong>✘ Non satisfait :</strong> ${bad.join(" ; ")}.` : html`<strong>✔ Surpression et dépression admises</strong> pour ce temps de fermeture.`}</p>
        <p class="hint">${n.adopted ? `Valeur retenue dans l'étude${w.closure_demo ? " (DEMO, à confirmer)" : ""}.`
          : `Variante calculée par le moteur, hors de l'étude.${n.minimum ? " Première seconde entière après le temps de fermeture minimal." : ""}`}</p>`;
      $(".reset").disabled = current === grid.adopted.closure;
    };
    const set = nodeSlider($(".closure-slider"), { label: "Temps de fermeture", count: nodes.length, start: current, adopted: grid.adopted.closure,
      text: (i) => (nodes[i].T_s === 0 ? "0 s (instantanée)" : `${number(nodes[i].T_s)} s`), onChange: (i) => {
        current = i;
        update();
      } });
    $(".reset").addEventListener("click", () => {
      current = grid.adopted.closure;
      set(current);
      update();
    });
    update();
    fillNetworkChecks(box, "M10.WH.");
    return () => {
      chart.stop();
      pressures.stop();
    };
  },
});
