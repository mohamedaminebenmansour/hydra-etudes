// Réseau, synthèse: the table of reseau-synthese.json as the engine wrote it, duplicates and totals.

import { html, number } from "../format.js";
import { loadIndex, net, notice } from "./netparts.js";

/** Excel formats of the config -> French numbers. */
function cell(value, format) {
  if (value === null || value === undefined) return "";
  if (typeof value !== "number") return value;
  if (format.endsWith("%")) return `${number(100 * value, 0)} %`;
  const decimals = format.includes(".") ? format.split(".")[1].length : format === "0" ? 0 : null;
  return number(value, decimals);
}

const plural = (n, one, many) => `${number(n)} ${n > 1 ? many : one}`;

function table(s, keys) {
  const columns = keys.map((k) => s.columns.find((c) => c.key === k));
  const numeric = new Set(columns.filter((c) => c.format !== "General").map((c) => c.key));
  const kind = (v) => (v === s.ko ? "failed" : v === s.ok ? "passed" : "");
  return html`<table class="synthesis">
    <caption class="visually-hidden">Résultats de tous les profils. Le nom d'un profil ouvre son profil en long.</caption>
    <thead><tr><th scope="col">Profil</th>${columns.map((c) => html`<th scope="col" class="${numeric.has(c.key) ? "num" : ""}">${c.label}</th>`)}</tr></thead>
    <tbody>${s.rows.map((r) => html`
      <tr class="${r.name === net.name ? "selected" : ""} state-${r.state}">
        <th scope="row">${r.selectable ? html`<button type="button" class="link" data-profile="${r.name}">${r.name}</button>` : r.name}
          ${r.n_flags ? html`<span class="badge warning" title="${r.cells.flags}">${plural(r.n_flags, "réserve", "réserves")}</span>` : ""}</th>
        ${columns.map((c) => html`<td class="${numeric.has(c.key) ? "num mono" : ""} ${kind(r.cells[c.key])} col-${c.key}">${cell(r.cells[c.key], c.format)}</td>`)}
      </tr>`)}</tbody></table>`;
}

const kpis = (s) => {
  const t = s.totals;
  const ko = s.rows.filter((r) => Object.values(r.cells).includes(s.ko)).length;
  return [
    ["Profils calculés", `${s.counts.done} sur ${s.counts.profiles}`, [s.counts.errors ? plural(s.counts.errors, "échec du calcul", "échecs du calcul") : "",
      s.counts.unread ? `${plural(s.counts.unread, "PDF non lu", "PDF non lus")} (scan)` : ""].filter(Boolean).join(", ") || "Aucun échec du calcul"],
    ["Profils avec une vérification non satisfaite", `${ko}`, "Avec H0 et Q de démonstration, à confirmer", ko > 0],
    ["Longueur de tous les profils", `${number(t.length_m, 0)} m`, "Les doublons comptent plusieurs fois"],
    ["Longueur sans les parties communes", `${number(t.length_unique_m, 0)} m`, `Une conduite par groupe : ${number(t.length_group_m, 0)} m`],
  ];
};

function body(s) {
  return html`
    <p class="lead">Calcul du ${s.date}. Un « non vérifié » est un résultat du calcul, pas une panne.</p>
    <ul class="kpis four">${kpis(s).map(([label, value, detail, bad]) => html`
      <li class="card kpi ${bad ? "error" : ""}"><p class="label">${label}</p><p class="value mono">${value}</p><p class="detail">${detail}</p></li>`)}</ul>
    <div class="title-row"><h2>Tous les profils</h2>
      <label class="check-label"><input type="checkbox" id="all-columns"> Toutes les colonnes (${s.columns.length})</label></div>
    <div class="card table-box synthesis-box" tabindex="0" role="group" aria-label="Tableau de synthèse, à faire défiler"></div>
    <div class="two-columns even">
      <section class="card" aria-labelledby="net-checks"><h2 id="net-checks">Vérifications, tous profils</h2>
        <table class="compact"><thead><tr><th scope="col">Vérification</th><th scope="col" class="num">Non satisfaite</th></tr></thead>
          <tbody>${s.checks.filter((c) => c.n_profiles).map((c) => html`<tr><td>${c.label}</td>
            <td class="num mono ${c.failed.length ? "failed" : ""}">${c.failed.length} sur ${c.n_profiles}</td></tr>`)}</tbody></table></section>
      <section class="card" aria-labelledby="net-twins"><h2 id="net-twins">Doublons probables</h2>
        <p class="hint">Rien n'est supprimé. Le maître d'ouvrage doit dire quelle version est valable.</p>
        ${s.duplicates.length ? html`<table class="compact"><tbody>${s.duplicates.map((d) => html`
          <tr><td class="mono">${d.group}</td><td class="long-name">${d.a}<br>${d.b}</td><td>${d.text}</td></tr>`)}</tbody></table>`
          : html`<p>Aucun doublon probable.</p>`}</section>
    </div>
    <details class="card net-legend"><summary>Comment lire ce tableau</summary><dl>${s.notes.map((n) => html`<dt>${n.title}</dt><dd>${n.text}</dd>`)}</dl></details>`;
}

export function mount(main, route) {
  main.innerHTML = html`<h1 tabindex="-1">${route.name}</h1><div class="net-body"><p class="hint loading" role="status">Lecture des profils…</p></div>`;
  const box = main.querySelector(".net-body");
  loadIndex().then((index) => {
    if (!main.contains(box)) return;
    const s = index.synthesis;
    box.innerHTML = html`
      ${index.private.available ? "" : notice(index.private)}
      ${s ? body(s) : index.private.available ? notice(index.no_synthesis) : ""}
      ${s ? "" : html`<h2 class="section">Profils sur cet ordinateur</h2><ul class="net-list">${index.profiles.map((p) => html`
        <li class="card"><button type="button" class="link" data-profile="${p.name}">${p.plan} : ${p.start || "?"} → ${p.end || "?"}</button>
          <span class="hint">${p.demo ? p.source_pdf : `${p.name}, ${p.state}`}</span></li>`)}</ul>`}`;
    if (s) {
      const draw = () => {
        const all = box.querySelector("#all-columns").checked;
        box.querySelector(".synthesis-box").innerHTML = table(s, all ? s.columns.map((c) => c.key).filter((k) => k !== "name") : s.short);
      };
      box.querySelector("#all-columns").addEventListener("change", draw);
      draw();
    }
    box.addEventListener("click", (event) => {
      const name = event.target.closest("[data-profile]")?.dataset.profile;
      if (!name) return;
      net.name = name;
      location.hash = "#/profil-en-long";
    });
  }).catch((error) => {
    if (!error.messages) throw error;
    if (main.contains(box)) box.innerHTML = html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`;
  });
}
