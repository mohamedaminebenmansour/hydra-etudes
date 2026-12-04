// Validation: the engine compared with published or hand-made calculations (spec_studio 5.11).

import { getValidation } from "../api.js";
import { html, number } from "../format.js";
import { setValidation, state } from "../state.js";

// result of the validator -> [name, mark, colour class, plural]
const RESULTS = {
  GREEN: ["Conforme", "✔", "ok", "conformes"],
  RED: ["Écart", "✘", "error", "écarts"],
  ORANGE: ["Source incohérente", "!", "warning", "sources incohérentes"],
  GREY: ["Non calculé", "–", "off", "non calculés"],
  INFO: ["Information", "i", "off", "informations"],
};

const resultBadge = (result, text = null) => {
  const [name, mark, style] = RESULTS[result];
  return html`<span class="badge ${style}">${mark} ${text ?? name}</span>`;
};

/** No "−0,00 %" for a tiny difference. */
const percent = (x) => `${number(Math.abs(x) < 0.005 ? 0 : x, 2)} %`;
const plain = (x) => (x === null ? "–" : number(x));

const summaryCard = (s) => s.skipped ? html`
  <li class="card reference">
    <h2>${s.ref_id}</h2>
    <p class="hint" lang="en">${s.source}</p>
    <p><span class="badge off">– ${s.skipped}</span></p>
  </li>` : html`
  <li class="card reference">
    <h2>${s.ref_id}</h2>
    <p class="hint" lang="en">${s.source}</p>
    <p class="percent mono">${number(s.pct_green, 0)} %<small> conformes</small></p>
    <span class="track"><span class="fill" style="width: ${s.pct_green}%"></span></span>
    <p class="hint">Sur ${s.testable} grandeurs à contrôler</p>
    <p class="result-counts">${Object.keys(RESULTS).filter((r) => s.counts[r])
      .map((r) => resultBadge(r, `${s.counts[r]} ${s.counts[r] > 1 ? RESULTS[r][3] : RESULTS[r][0].toLowerCase()}`))}</p>
  </li>`;

const itemRow = (i) => html`
  <tr class="${i.result === "RED" ? "failed" : ""}">
    <td>${i.ref_id.split("_").slice(0, 2).join("_")}</td>
    <td lang="en">${i.block}</td>
    <td class="mono key">${i.key}</td>
    <td class="num mono">${i.max === null ? plain(i.expected) : `≤ ${number(i.max)}`}</td>
    <td class="num mono">${i.result === "GREY" ? "–" : plain(i.computed)}</td>
    <td class="num mono">${i.diff_pct === null ? "–" : percent(i.diff_pct)}</td>
    <td class="num mono">${i.tol === null ? "–" : `${number(i.tol * 100)} %`}</td>
    <td>${resultBadge(i.result)}${i.status === "approx" ? html`<span class="hint"> approchée</span>` : ""}</td>
    <td class="hint note" lang="en">${i.note}</td>
  </tr>`;

function draw(main, v) {
  const count = (result) => v.items.filter((i) => i.result === result).length;
  const [green, red, orange, grey] = ["GREEN", "RED", "ORANGE", "GREY"].map(count);
  main.innerHTML = html`
    <h1 tabindex="-1">Validation</h1>
    <p class="verdict ${v.ok ? "ok" : "error"}"><strong>${v.ok
      ? `✔ ${green} grandeurs conformes, ${red ? `${red} écarts sur des valeurs approchées` : "aucun écart"}`
      : `✘ ${red} écarts avec les références`}</strong>
      <a href="/api/validation/report" target="_blank" rel="noopener">Ouvrir le rapport complet</a></p>
    <p class="lead">Le moteur refait des calculs déjà connus : formules du BAEL, mémoire de fin d'études, calcul à la main, exemple
      EPANET. Cette page ne dépend pas du projet saisi.${orange ? ` Source incohérente (${orange}) : la référence se contredit, les deux
      valeurs sont montrées.` : ""}${grey ? ` Non calculé (${grey}) : le moteur ne donne pas cette grandeur.` : ""}</p>
    <ul class="references">${v.summary.map(summaryCard)}</ul>
    <form class="filters" role="search">
      <div class="field"><label for="v-ref">Référence</label><select id="v-ref"><option value="">Toutes</option>
        ${v.summary.map((s) => html`<option>${s.ref_id}</option>`)}</select></div>
      <div class="field"><label for="v-result">Résultat</label><select id="v-result"><option value="">Tous</option>
        ${Object.entries(RESULTS).filter(([r]) => count(r)).map(([r, [name]]) => html`<option value="${r}">${name}</option>`)}</select></div>
      <p id="v-count" role="status"></p>
    </form>
    <div class="card table-box"><table class="items">
      <caption class="visually-hidden">Grandeurs comparées aux références</caption>
      <thead><tr><th scope="col">Référence</th><th scope="col">Bloc</th><th scope="col">Grandeur</th><th scope="col" class="num">Attendu</th>
        <th scope="col" class="num">Calculé</th><th scope="col" class="num">Écart</th><th scope="col" class="num">Tolérance</th>
        <th scope="col">Résultat</th><th scope="col">Note</th></tr></thead><tbody></tbody></table></div>`;
  const $ = (selector) => main.querySelector(selector);
  const fill = () => {
    const rows = v.items.filter((i) => (!$("#v-ref").value || i.ref_id === $("#v-ref").value)
      && (!$("#v-result").value || i.result === $("#v-result").value));
    $("#v-count").textContent = `${rows.length} sur ${v.items.length}`;
    $(".items tbody").innerHTML = rows.length ? html`${rows.map(itemRow)}`
      : `<tr><td colspan="9">Aucune grandeur ne correspond à ces filtres.</td></tr>`;
  };
  $(".filters").addEventListener("input", fill);
  $(".filters").addEventListener("submit", (event) => event.preventDefault());
  fill();
}

export function mount(main) {
  const known = state.study.validation;
  if (known) {
    draw(main, known);
    return null;
  }
  let here = true;
  main.innerHTML = html`<h1 tabindex="-1">Validation</h1>
    <div class="card empty"><p class="loading" role="status">Comparaison avec les références. Cela prend quelques secondes…</p></div>`;
  getValidation().then((v) => {
    setValidation(v);
    if (here) draw(main, v);
  }).catch((error) => {
    if (!error.messages) throw error;
    if (here) main.querySelector(".card").outerHTML = html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`;
  });
  return () => { here = false; };
}
