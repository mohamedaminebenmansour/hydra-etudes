// Réseau, profil en long: levels and bands of the drawing, filling of the pipe, flow and upstream level.
// The sliders choose a variant calculated by the engine (grid): nothing is calculated nor interpolated here.

import { html, number, reducedMotion } from "../format.js";
import { state } from "../state.js";
import { m2, mountLongProfile, pkText } from "../viz/longprofile.js";
import { mountPlayer } from "../viz/player.js";
import { checksBox, fillNetworkChecks, legend, net, nodeSlider, profileView, segmented, stepValue } from "./netparts.js";

const FILL_S = 10; // the whole pipe fills in 10 s on the screen
const EQUIPMENT = { real: "Plan", proposed: "Proposé", both: "Plan et proposé" };
const CLASSES = { o: ["ok", "suffisante"], l: ["warning", "trop faible"], n: ["error", "dépression"] };

const LEGEND = [
  ["line l-tn", "Terrain naturel (TN)"], ["line l-pipe", "Conduite (épaisseur selon le DE)"], ["line l-head", "Ligne piézométrique"],
  ["line l-static", "Ligne statique (débit nul)"], ["line l-pn", "Limite du PN : la conduite doit rester au-dessus"],
  ["a-o", "Pression suffisante"], ["a-l", "Pression trop faible"], ["a-n", "Dépression (sous la pression atmosphérique)"],
  ["a-ring", "Équipement sans équivalent (plan ou proposition)"],
];

const at = (data, i) => `P${data.points.number[i]}`;

/** Results of the variant (flow, head), next to those of the study when it is another one. */
function variantBody(data, grid, f, h) {
  const flow = grid.flows[f];
  const head = grid.heads[h];
  const node = grid.nodes[f][h];
  const adopted = flow.adopted && head.adopted;
  const id = `M10.HYD.${data.scenario.id}`;
  const step = (name) => (adopted ? `${id}.${name}` : null);
  const fact = (label, text, name) => html`<div><dt>${label}</dt><dd>${stepValue(text, step(name), label)}</dd></div>`;
  return html`
    <dl class="variant-facts">
      ${fact("Vitesse", `${number(flow.V_m_s, 2)} m/s`, "V")}
      ${fact("Perte de charge totale", `${m2(flow.dH_m)} m`, "dH")}
      ${fact(`Pression dynamique min. (point ${node.P_dyn_min_point})`, `${m2(node.P_dyn_min_m)} m`, "P_dyn_min")}
      ${fact("Pression à l'extrémité", `${m2(node.P_dyn_end_m)} m`, `P_dyn.${at(data, data.points.pk.length - 1)}`)}
      ${fact(`Pression statique max. (point ${head.P_stat_max_point})`, `${m2(head.P_stat_max_bar)} bar`, "P_stat_max_bar")}
      ${fact("H0 nécessaire à ce débit", `${m2(flow.H0_required_m)} m`, "H0_requis")}
    </dl>
    <p class="variant-verdict ${node.failed.length ? "error" : "ok"}">${node.failed.length
      ? html`<strong>✘ Non satisfait :</strong> ${node.failed.map((c, i) => html`${i ? " ; " : ""}${grid.checks[c] ?? c}`)}.`
      : html`<strong>✔ Pressions, vitesse et coup de bélier conformes</strong> pour ces valeurs.`}</p>
    <p class="hint">${adopted ? "Valeurs retenues dans l'étude : chaque nombre ouvre son calcul."
      : "Variante calculée par le moteur, hors de l'étude : pas d'étape de calcul enregistrée, les fichiers ne changent pas."}</p>`;
}

/** Everything about one surveyed point. */
function pointBody(data, grid, i, f, h) {
  const p = data.points;
  const n = p.number[i];
  const sid = data.scenario.id;
  const adopted = grid.flows[f].adopted && grid.heads[h].adopted;
  const node = grid.nodes[f][h];
  const head = grid.heads[h];
  const [kind, word] = CLASSES[node.classes[i]];
  const around = data.blocks.filter((b) => b.point_start <= n && n <= b.point_end);
  const items = data.equipment.rows.filter((r) => r.point === n || r.real_point === n);
  const env = data.hammer.envelope;
  const hyd = (name) => (adopted ? `M10.HYD.${sid}.${name}.P${n}` : null);
  const row = (label, content, extra = "") => html`<dt>${label}</dt><dd>${content} ${extra}</dd>`;
  return html`
    <dl class="facts">
      ${row("PK", html`<span class="mono">${m2(p.pk[i])} m</span>`)}
      ${row("Terrain naturel (TN)", html`<span class="mono">${m2(p.tn[i])} m NGT</span>`)}
      ${row("Projet (conduite)", html`<span class="mono">${m2(p.projet[i])} m NGT</span>`)}
      ${row("Profondeur", html`<span class="mono">${m2(p.depth[i])} m</span>`,
        p.cover[i] ? html`<span class="badge warning">${p.cover[i] === "low" ? "trop faible" : "trop forte"}</span>` : "")}
      ${around.map((b) => row(`${b.type}, points ${b.point_start} à ${b.point_end}`, stepValue(`${number(100 * b.P, 2)} %`, b.step, "Pente"),
        b.too_flat ? html`<span class="badge warning">trop plate</span>` : ""))}
      <dt class="head">${adopted ? data.scenario.title : "Variante des curseurs"}</dt>
      ${row("Cote piézométrique", stepValue(`${m2(node.H_m[i])} m NGT`, hyd("H"), "Cote piézométrique"))}
      ${row("Pression dynamique", stepValue(`${m2(node.P_dyn_m[i])} m`, hyd("P_dyn"), "Pression dynamique"), html`<span class="badge ${kind}">${word}</span>`)}
      ${row("Minimum demandé ici", html`<span class="mono">${m2(data.levels.p_min[i])} m</span>`)}
      ${row("Pression statique", stepValue(`${m2(head.P_stat_m[i])} m`, hyd("P_stat"), "Pression statique"),
        head.static[i] === "o" ? html`<span class="badge ok">sous le PN</span>` : html`<span class="badge error">au-dessus du PN</span>`)}
      ${row("Limite du PN", html`<span class="mono">${m2(data.levels.pn_limit_m)} m</span>`)}
      ${adopted ? html`<dt class="head">Coup de bélier (fermeture ${env.T_s === 0 ? "instantanée" : `en ${number(env.T_s)} s`})</dt>
        ${row("Pression maximale", stepValue(`${m2(env.P_max_m[i])} m`, `M10.WH.${sid}.P_max.P${n}`, "Pression maximale"))}
        ${row("Pression minimale", stepValue(`${m2(env.P_min_at_m[i])} m`, `M10.WH.${sid}.P_min.P${n}`, "Pression minimale"),
          env.classes[i] === "c" ? html`<span class="badge error">rupture de veine possible</span>` : "")}` : ""}
    </dl>
    ${items.map((r) => html`<p class="hint">${r.label} : ${r.status}${r.reason ? `, ${r.reason}` : ""}.</p>`)}
    ${p.note[i] ? html`<p class="hint">Lecture du plan : ${p.note[i]}</p>` : ""}`;
}

function draw(box, data, grid) {
  let { flow: f, head: h } = grid.adopted;
  let chosen = null;
  box.innerHTML = html`
    <section class="card net-profile" aria-labelledby="lp-title">
      <div class="title-row"><h2 id="lp-title">Profil en long</h2>${segmented("equipment", "Ventouses et vidanges affichées", EQUIPMENT, "both")}
        ${data.equipment.real_available ? "" : html`<p class="hint">Équipements du plan : non disponibles.</p>`}</div>
      ${grid.warning ? html`<p class="verdict warning">${grid.warning}</p>` : ""}
      <div class="variant">
        <div class="variant-sliders"><div class="flow-slider"></div><div class="head-slider"></div>
          <div class="variant-tools"><button type="button" class="reset">Valeurs retenues</button>
            <p class="hint">Les curseurs s'arrêtent sur les ${grid.flows.length} débits et les ${grid.heads.length} cotes calculés par le moteur :
              ${number(grid.flows.length * grid.heads.length)} calculs, aucune valeur intermédiaire. Le repère montre la valeur de l'étude.</p></div></div>
        <div class="variant-results" aria-live="polite"></div>
      </div>
      <div class="player fill-player"></div>
      <div class="lp-box"></div>
      ${legend(LEGEND)}
      <p class="hint">Glissez le profil pour vous déplacer, Ctrl + molette pour zoomer. Cliquez sur un point pour lire ses valeurs.</p>
    </section>
    <div class="two-columns">
      <section class="card point" aria-labelledby="point-title"><h2 id="point-title" tabindex="-1">Point</h2><div class="point-body"></div></section>
      <section class="card" aria-labelledby="slopes-title"><h2 id="slopes-title">Pentes et profondeurs</h2>
        <p>${data.blocks.length} tronçons droits. Longueur sous la pente minimale :
          ${stepValue(`${number(data.slopes.flat_length_m, 0)} m`, `M10.PENTE.L_plat`, "Longueur sous la pente minimale")}.</p>
        ${data.slopes.remarks.length ? html`<ul class="net-remarks">${data.slopes.remarks.map((r) => html`<li>${r}</li>`)}</ul>`
          : html`<p class="hint">Aucune remarque.</p>`}</section>
    </div>
    ${checksBox()}`;
  const $ = (s) => box.querySelector(s);

  const chart = mountLongProfile($(".lp-box"), data, { onSelect: (i) => {
    chosen = i;
    drawPoint();
  } });

  function drawPoint() {
    $("#point-title").textContent = `Point ${data.points.number[chosen]}, ${pkText(data.points.pk[chosen], 2)} m`;
    $(".point-body").innerHTML = pointBody(data, grid, chosen, f, h);
  }
  function update() {
    const head = grid.heads[h];
    const node = grid.nodes[f][h];
    chart.levels({ H: node.H_m, classes: node.classes, Hs: head.Hs_m, pn_line: head.pn_line_m, static: head.static });
    $(".variant-results").innerHTML = variantBody(data, grid, f, h);
    $(".reset").disabled = f === grid.adopted.flow && h === grid.adopted.head;
    drawPoint();
  }
  const setFlow = nodeSlider($(".flow-slider"), { label: "Débit Q", count: grid.flows.length, start: f, adopted: grid.adopted.flow,
    text: (i) => `${number(grid.flows[i].Q_l_s, 2)} L/s`, onChange: (i) => {
      f = i;
      update();
    } });
  const setHead = nodeSlider($(".head-slider"), { label: "Cote amont H0", count: grid.heads.length, start: h, adopted: grid.adopted.head,
    text: (i) => `${m2(grid.heads[i].H0_m)} m NGT`, onChange: (i) => {
      h = i;
      update();
    } });
  $(".reset").addEventListener("click", () => {
    ({ flow: f, head: h } = grid.adopted);
    setFlow(f);
    setHead(h);
    update();
  });
  box.addEventListener("change", (event) => {
    if (event.target.name === "equipment") chart.equipment(event.target.value);
  });

  const player = mountPlayer($(".fill-player"), {
    max: 100, start: 100, rate: 100 / FILL_S, unit: "%", label: "Mise en eau de la conduite",
    text: (t) => `${number(t, 0)} %`, draw: (t) => chart.fill(t / 100),
  });
  $(".fill-player .ratio").textContent = reducedMotion() ? "Animation désactivée par les réglages de votre système."
    : "Mise en eau, image de principe : l'eau avance depuis l'amont, l'air sort par les ventouses, puis la pression s'établit. La durée réelle n'est pas calculée.";

  // first point shown: the lowest dynamic pressure of the study
  chart.select(data.points.number.indexOf(data.hydraulics.P_dyn_min_point));
  update();
  fillNetworkChecks(box, "M10.PROF.", "M10.HYD.");
  return () => {
    player.stop();
    chart.stop();
  };
}

const view = profileView({
  lead: "Le terrain, la conduite, les pressions et les bandes du plan. Chaque valeur vient du moteur de calcul.",
  grid: true,
  draw: (box, data, grid) => (grid ? draw(box, data, grid) : null),
});
export const { mount } = view;

/** Caption of the presentation. */
export const summary = () => ({ data: state.network, grid: net.grid });
