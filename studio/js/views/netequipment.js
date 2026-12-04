// Réseau, équipements: ventouses and vidanges of the drawing against the proposals of the engine.
// The choices of the engineer stay in this browser tab (sessionStorage); they only leave it as an Excel file.

import { exportDecisions } from "../api.js";
import { html, number } from "../format.js";
import { m2, mountLongProfile, symbol } from "../viz/longprofile.js";
import { legend, profileView, stepValue } from "./netparts.js";
import { kpiCard } from "./parts.js";

const CHOICES = { accepted: "Accepter", rejected: "Rejeter" };
const DONE = { accepted: "acceptée", rejected: "rejetée" };

const storeKey = (name) => `hydra-reseau-decisions:${name}`;
function readChoices(name, keys) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(storeKey(name)) ?? "{}");
    return Object.fromEntries(Object.entries(saved).filter(([k, v]) => keys.has(k) && Object.hasOwn(CHOICES, v)));
  } catch { // storage refused by the browser, or changed by hand
    return {};
  }
}
function saveChoices(name, choices) {
  try {
    sessionStorage.setItem(storeKey(name), JSON.stringify(choices));
  } catch { /* the choices stay on the screen only */ }
}

const percent = (x) => (x === null ? "–" : number(100 * x, 0));

function kpis({ equipment: e }) {
  const c = e.comparison;
  const none = { value: "–", unit: "", detail: e.real_available ? "Aucun équipement de ce type lu sur le plan : rien à comparer" : "Le plan n'a pas été lu" };
  const recall = (kind, label) => ({ label, ...(c?.[kind].n_real ? { value: percent(c[kind].recall), unit: "%", step: `M10.EQP.COMP.${kind}.rappel`,
    detail: `${c[kind].n_matched} sur ${c[kind].n_real} du plan, à ± ${number(e.tolerance_m)} m` } : none) });
  const n = e.rows.filter((r) => r.key).length;
  return [
    recall("ventouse", "Ventouses du plan retrouvées"), recall("vidange", "Vidanges du plan retrouvées"),
    { label: "Précision des propositions", ...(c?.total.n_real ? { value: percent(c.total.precision), unit: "%", step: `M10.EQP.COMP.total.precision`,
      detail: `${c.total.n_matched} propositions sur ${n} sont sur le plan ; les autres sont à examiner, pas des erreurs` } : none) },
    { label: "Propositions du moteur", value: `${n}`, unit: "", detail: `${e.rows.filter((r) => r.key && r.type === "ventouse").length} ventouses,
      ${e.rows.filter((r) => r.key && r.type === "vidange").length} vidanges` },
  ];
}

const row = (r, known) => html`
  <tr data-key="${r.key}" class="${known && !r.matched ? "alone" : ""}">
    <th scope="row"><svg class="mini-symbol" width="20" height="28" viewBox="-10 -14 20 28" aria-hidden="true">${symbol(r.type, 0, 0)}</svg>${r.label}</th>
    <td class="num mono">${r.point ?? r.real_point}</td>
    <td class="num">${r.pk_m === null ? "–" : stepValue(m2(r.pk_m), r.step, "PK proposé")}</td>
    <td class="num mono">${r.real_pk_m === null ? "–" : m2(r.real_pk_m)}</td>
    <td class="num mono">${m2(r.z_m ?? r.real_z_m)}</td>
    <td>${r.reason || "–"}</td>
    <td><span class="badge ${r.matched ? "ok" : known ? "warning" : "off"}">${r.status}</span></td>
    <td class="decision">${r.key ? html`<div role="group" aria-label="${r.label}, PK ${m2(r.pk_m)}">${Object.entries(CHOICES).map(([k, t]) =>
      html`<button type="button" data-choice="${k}" aria-pressed="false">${t}</button>`)}</div>` : html`<span class="hint">pas de proposition</span>`}</td>
  </tr>`;

export const { mount } = profileView({
  lead: "Ventouses aux points hauts, vidanges aux points bas : les propositions du moteur face aux équipements lus sur le plan.",
  draw(box, d) {
    const e = d.equipment;
    const known = e.real_available;
    const keys = new Set(e.rows.map((r) => r.key).filter(Boolean));
    const choices = readChoices(d.name, keys);
    box.innerHTML = html`
      <ul class="kpis four">${kpis(d).map(kpiCard)}</ul>
      <section class="card" aria-labelledby="pairs-title"><h2 id="pairs-title">Plan et propositions sur le profil</h2>
        <p class="hint">${e.text}.</p>
        <div class="lp-box"></div>
        ${legend([["a-pair", "Équipement du plan retrouvé par une proposition"], ["a-ring", "Sans équivalent : à examiner"], ["line l-pipe", "Conduite"], ["line l-tn", "Terrain"]])}
      </section>
      <div class="title-row section"><h2>Décisions de l'ingénieur</h2><p class="hint decision-count" role="status"></p>
        <button type="button" class="reset-choices">Effacer les choix</button>
        <button type="button" class="primary export">Exporter vers Excel</button></div>
      <p class="hint">Les choix restent dans cet onglet du navigateur jusqu'à sa fermeture. Ils ne changent ni le calcul ni les autres fichiers.</p>
      <div class="export-error"></div>
      <div class="card table-box"><table class="equipment"><caption class="visually-hidden">Équipements du plan et propositions</caption>
        <thead><tr>${[["Type"], ["Point", 1], ["PK proposé (m)", 1], ["PK du plan (m)", 1], ["Z conduite (m NGT)", 1], ["Motif"], ["Comparaison"], ["Décision"]].map(([t, n]) =>
          html`<th scope="col" class="${n ? "num" : ""}">${t}</th>`)}</tr></thead>
        <tbody>${e.rows.length ? e.rows.map((r) => row(r, known)) : html`<tr><td colspan="8">Aucun équipement sur ce profil.</td></tr>`}</tbody></table></div>
      ${e.discarded.length ? html`<details class="card net-legend"><summary>Points hauts et bas non retenus (${e.discarded.length})</summary><ul class="net-remarks">${e.discarded.map((x) =>
        html`<li>${x.type === "ventouse" ? "Ventouse" : "Vidange"}, point ${x.point}, PK ${m2(x.pk_m)} : ${x.reason}</li>`)}</ul></details>` : ""}
      ${e.remarks.length ? html`<details class="card net-legend"><summary>Remarques du moteur (${e.remarks.length})</summary><ul class="net-remarks">${e.remarks.map((x) => html`<li>${x}</li>`)}</ul></details>` : ""}`;
    const $ = (s) => box.querySelector(s);
    const chart = mountLongProfile($(".lp-box"), d, { bands: false, height: 240 });

    const show = () => {
      box.querySelectorAll("tr[data-key]").forEach((tr) => {
        const choice = choices[tr.dataset.key];
        tr.classList.toggle("is-accepted", choice === "accepted");
        tr.classList.toggle("is-rejected", choice === "rejected");
        tr.querySelectorAll("[data-choice]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.choice === choice));
      });
      const count = (k) => Object.values(choices).filter((v) => v === k).length;
      $(".decision-count").textContent = `${count("accepted")} ${DONE.accepted}(s), ${count("rejected")} ${DONE.rejected}(s), ${keys.size - Object.keys(choices).length} à décider`;
      $(".reset-choices").disabled = !Object.keys(choices).length;
      saveChoices(d.name, choices);
    };
    box.addEventListener("click", async (event) => {
      const button = event.target.closest("button");
      if (button?.dataset.choice) {
        const { key } = button.closest("tr").dataset;
        if (choices[key] === button.dataset.choice) delete choices[key]; // a second click takes the choice back
        else choices[key] = button.dataset.choice;
        show();
      } else if (button?.matches(".reset-choices")) {
        Object.keys(choices).forEach((k) => delete choices[k]);
        show();
      } else if (button?.matches(".export")) {
        button.disabled = true;
        $(".export-error").innerHTML = "";
        try {
          const url = URL.createObjectURL(await exportDecisions(d.name, choices));
          Object.assign(document.createElement("a"), { href: url, download: `decisions_equipements_${d.name}.xlsx` }).click();
          setTimeout(() => URL.revokeObjectURL(url), 10000);
        } catch (error) {
          if (!error.messages) throw error;
          if (box.isConnected) $(".export-error").innerHTML = html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`;
        } finally {
          button.disabled = false;
        }
      }
    });
    show();
    return chart.stop;
  },
});
