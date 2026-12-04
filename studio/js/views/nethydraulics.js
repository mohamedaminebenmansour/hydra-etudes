// Réseau, hydraulique: key numbers, pressures along the pipe, options when the PN is exceeded, table per point.

import { html, number } from "../format.js";
import { m2, mountPressures, pkText } from "../viz/longprofile.js";
import { checksBox, fillNetworkChecks, legend, profileView, stepValue } from "./netparts.js";
import { kpiCard } from "./parts.js";

const CLASSES = { o: "", l: "low", n: "under" };

function kpis(d) {
  const { hydraulics: r, epanet, scenario, pipe } = d;
  const id = `M10.HYD.${scenario.id}`;
  const failed = (...names) => !names.some((n) => r.failed.includes(`${id}.${n}`));
  const input = (key) => d.inputs.find((x) => x.key === key);
  const origin = (x) => (x.to_confirm ? "Valeur DEMO, à confirmer" : x.origin);
  return [
    { label: "Débit Q", value: number(r.Q_l_s, 2), unit: "L/s", step: input("Q_l_s").step, detail: origin(input("Q_l_s")) },
    { label: "Cote amont H0", value: m2(r.H0_m), unit: "m NGT", step: input("H0_m_ngt").step, detail: origin(input("H0_m_ngt")) },
    { label: "Vitesse V", value: number(r.V_m_s, 2), unit: "m/s", step: `${id}.V`, ok: failed("check_Vmin", "check_Vmax"), detail: `Diamètre intérieur ${number(r.Di_mm, 1)} mm` },
    { label: "Perte de charge J", value: number(1000 * r.J, 2), unit: "m/km", step: `${id}.J`, detail: `Colebrook ; pertes singulières ${number(100 * r.singular_ratio, 0)} % en plus` },
    { label: "Perte de charge totale", value: m2(r.dH_total_m), unit: "m", step: `${id}.dH`, detail: `Sur ${number(d.geometry.total_length_m, 0)} m` },
    { label: "Pression statique max.", value: m2(r.P_stat_max_bar), unit: "bar", step: `${id}.P_stat_max_bar`, ok: failed("check_PN"),
      detail: `Point ${r.P_stat_max_point}, ${pkText(r.pk_P_stat_max)}. Limite ${number(r.PN_limit_bar)} bar` },
    { label: "Pression dynamique min.", value: m2(r.P_dyn_min_m), unit: "m", step: `${id}.P_dyn_min`, ok: failed("check_P_air"),
      detail: `Point ${r.P_dyn_min_point}, ${pkText(r.pk_P_dyn_min)}. Minimum ${number(Math.min(...d.levels.p_min))} m` },
    epanet ? { label: "Écart avec EPANET", value: number(epanet.head_diff_pct, 2), unit: "%", step: `M10.EPA.${scenario.id}.ecart_pct`, ok: epanet.ok,
      detail: `${m2(epanet.head_diff_max_m)} m au plus, point ${epanet.worst_point}` }
      : { label: "Contrôle par EPANET", value: "–", unit: "", detail: "Non calculé" },
  ].map((k) => ({ ...k, detail: k.detail || pipe.designation }));
}

const proposal = ({ hydraulics: { proposal: p, H0_required_m: need, H0_allowed_m: allowed, remarks }, scenario }) => html`
  <section class="card" aria-labelledby="pn-title"><h2 id="pn-title">Classe du tube et cote amont</h2>
    <p>${p.text}</p>
    ${p.options.length ? html`<ul class="net-options">${p.options.map((o) => html`<li><span class="badge ${o.viable ? "ok" : "off"}">${o.viable ? "possible" : "écartée"}</span> ${o.text}</li>`)}</ul>` : ""}
    <p>Cote amont nécessaire : ${stepValue(`${m2(need)} m NGT`, `M10.HYD.${scenario.id}.H0_requis`, "Cote amont nécessaire")}.
      Cote statique la plus haute admise par le PN : ${stepValue(`${m2(allowed)} m NGT`, `M10.HYD.${scenario.id}.H0_max`, "Cote statique maximale")}.</p>
    ${remarks.map((r) => html`<p class="hint">${r}</p>`)}
  </section>`;

function pointTable(d) {
  const { points: p, levels: v, scenario } = d;
  const id = `M10.HYD.${scenario.id}`;
  const cell = (text, step, name) => html`<td class="num">${stepValue(text, step, name)}</td>`;
  return html`<table><caption class="visually-hidden">Cotes et pressions à chaque point du profil</caption>
    <thead><tr>${["Point", "PK (m)", "TN (m)", "Axe conduite (m)", "Cote piézo (m)", "P dynamique (m)", "P statique (m)"].map((t) =>
      html`<th scope="col" class="num">${t}</th>`)}</tr></thead>
    <tbody>${p.pk.map((x, i) => {
      const n = p.number[i];
      return html`<tr id="point-${i}" class="${CLASSES[v.classes[i]]}"><th scope="row" class="num mono">${n}${p.flagged[i] ? "*" : ""}</th>
        <td class="num mono">${m2(x)}</td><td class="num mono">${m2(p.tn[i])}</td><td class="num mono">${m2(v.z[i])}</td>
        ${cell(m2(v.H[i]), `${id}.H.P${n}`, "Cote piézométrique")}${cell(m2(v.P_dyn[i]), `${id}.P_dyn.P${n}`, "Pression dynamique")}
        ${cell(m2(v.P_stat[i]), `${id}.P_stat.P${n}`, "Pression statique")}</tr>`;
    })}</tbody></table>`;
}

export const { mount } = profileView({
  lead: "Régime permanent : débit, pertes de charge et pressions de l'amont vers l'aval, comparés à EPANET.",
  draw(box, d) {
    const { levels: v } = d;
    const air = Math.min(...v.p_min);
    box.innerHTML = html`
      <ul class="kpis four">${kpis(d).map(kpiCard)}</ul>
      <section class="card" aria-labelledby="pressure-title"><h2 id="pressure-title">Pressions le long de la conduite</h2>
        <div class="pressure-box"></div>
        ${legend([["line s-static", "Pression statique (débit nul)"], ["line s-dynamic", `Pression dynamique (${d.scenario.title.toLowerCase()})`],
          ["line l-pn", "Limite du PN"], ["line l-min", "Minimum sur le tracé"]])}</section>
      <div class="net-gap">${proposal(d)}</div>
      ${checksBox()}
      <h2 class="section">Valeurs à chaque point</h2>
      <p class="hint">Les lignes colorées ont une pression dynamique trop faible. ${d.points.flagged.some(Boolean) ? "* valeur corrigée ou déduite à la lecture du plan." : ""}</p>
      <div class="card table-box results points-box" tabindex="0" role="group" aria-label="Tableau des points, à faire défiler">${pointTable(d)}</div>`;
    const chart = mountPressures(box.querySelector(".pressure-box"), d, {
      series: [{ name: "statique", values: v.P_stat, kind: "s-static" }, { name: "dynamique", values: v.P_dyn, kind: "s-dynamic" }],
      limits: [{ name: `PN ${number(d.pipe.PN_bar)} : ${m2(v.pn_limit_m)} m`, value: v.pn_limit_m, kind: "l-pn" },
        { name: `minimum ${number(air)} m`, value: air, kind: "l-min" }],
      onSelect: (i) => {
        const row = box.querySelector(`#point-${i}`);
        box.querySelectorAll(".points-box .selected").forEach((r) => r.classList.remove("selected"));
        row.classList.add("selected");
        row.scrollIntoView({ block: "center" });
      },
    });
    fillNetworkChecks(box, "M10.HYD.", "M10.EPA.");
    return chart.stop;
  },
});
