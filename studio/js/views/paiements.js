// Step « Paiements » (docs/spec_paiement.md §7): marché, attachements, décomptes, dossier de
// paiement. Every amount comes from the engine (GET /api/projets/<pid>/paiement); the screen only
// shows it and sends what the engineer types.

import * as api from "../api.js";
import { badge, html } from "../format.js";

const dt = (x) => (typeof x === "number"
  ? x.toLocaleString("fr-FR", { minimumFractionDigits: 3, maximumFractionDigits: 3 }) : "–");
const qty = (x) => (typeof x === "number" ? x.toLocaleString("fr-FR", { maximumFractionDigits: 3 }) : "");
const num = (s) => { const x = Number(String(s).replace(/\s/g, "").replace(",", ".")); return Number.isFinite(x) ? x : null; };

const ROWS = [
  ["Montant du marché TTC", "MARCHE.TTC"], ["Travaux terminés HT (cumul)", "HT.TRAVAUX"],
  ["Approvisionnements HT", "HT.APPRO"], ["Révision des prix (cumul)", "REVISION.CUMUL"],
  ["Total HT", "HT"], ["TVA", "TVA"], ["Total TTC", "TTC"], ["Retenue de garantie", "RG"],
  ["Remboursement de l'avance", "AVANCE"], ["Pénalités de retard", "PENALITES"],
  ["Reste à payer (cumul)", "NET.CUMUL"], ["Acomptes antérieurs", "ANTERIEURS"],
  ["Acompte à délivrer", "ACOMPTE"], ["Retenue à la source", "RAS"], ["Retenue sur TVA", "RAS.TVA"],
  ["Net à virer", "NET"],
];

/** View factory: `ctx` gives the helpers of workflow.js (header, needProject, errorBox, wf). */
export function makePaiements(ctx) {
  let selected = null;

  function verifyCard() {
    return html`<section class="card"><h2>Vérifier un décompte existant</h2>
      <p class="hint">Un classeur Excel d'attachement / décompte (.xls ou .xlsx) est relu et recalculé : chaque total, la retenue de garantie, l'acompte, les retenues et le net sont comparés. Rien n'est enregistré.</p>
      <form id="pay-verify" class="fields"><div class="field"><input type="file" id="pay-verify-file" accept=".xls,.xlsx,.xlsm" aria-label="Classeur à vérifier"></div>
      <div class="field"><button type="submit">Vérifier</button></div></form><div id="pay-verify-out"></div></section>`;
  }

  function verifyReport(r) {
    const bad = r.ecarts.filter((e) => !e.ok);
    return html`<p>${badge(r.ok)} ${r.ecarts.length - bad.length} montant(s) égal(aux) sur ${r.ecarts.length} comparé(s).</p>
      ${bad.length ? html`<div class="table-box"><table><thead><tr><th>Décompte</th><th>Poste</th><th>Classeur</th><th>Hydra</th><th>Écart</th><th>Note</th></tr></thead><tbody>
        ${bad.map((e) => html`<tr><td>N°${e.numero}</td><td>${e.poste}</td><td>${dt(e.classeur)}</td><td>${dt(e.hydra)}</td><td>${dt(e.ecart)}</td><td class="hint">${e.note}</td></tr>`)}</tbody></table></div>` : ""}
      ${r.remarques.length ? html`<h3>Remarques</h3><ul>${r.remarques.map((x) => html`<li>${x}</li>`)}</ul>` : ""}
      ${r.lecture.length ? html`<details><summary>Lecture du classeur (${r.lecture.length})</summary><ul>${r.lecture.map((x) => html`<li>${x}</li>`)}</ul></details>` : ""}`;
  }

  function importCard(exists) {
    return html`<section class="card"><h2>${exists ? "Remplacer le marché" : "Créer le marché"} depuis un classeur</h2>
      <p class="hint">Le bordereau (n°, désignation, unité, quantité, prix) est lu sur la dernière feuille de décompte, les quantités sur chaque feuille d'attachement.</p>
      <form id="pay-import" class="fields">
        <div class="field"><label for="pay-id">Identifiant du marché</label><input id="pay-id" value="marche" required></div>
        <div class="field"><input type="file" id="pay-file" accept=".xls,.xlsx,.xlsm" aria-label="Classeur du marché" required></div>
        <div class="field"><button type="submit" class="primary">Importer</button></div></form><div id="pay-import-out"></div></section>`;
  }

  function attachementForm(s) {
    const n = s.attachements.length + 1;
    const arts = s.marche.articles;
    return html`<section class="card"><h2>Saisir l'attachement N°${n}</h2>
      <p class="hint">Quantités du mois seulement : les quantités précédentes viennent de l'attachement N°${n - 1}. Les approvisionnements sont l'état du stock sur chantier à la date (payés à ${s.parametres.appro_pct} %).</p>
      <form id="pay-att" class="fields">
        <div class="field"><label for="pay-att-date">Date</label><input id="pay-att-date" type="date"></div>
        <div class="field"><label for="pay-att-type">Décompte</label><select id="pay-att-type"><option value="provisoire">provisoire</option><option value="definitif">définitif</option></select></div>
        <div class="field"><label for="pay-att-retard">Jours de retard (cumul)</label><input id="pay-att-retard" type="number" min="0" value="0"></div>
        <div class="table-box"><table><thead><tr><th>N°</th><th>Désignation</th><th>Unité</th><th>Qté marché</th><th>Cumul N°${n - 1}</th><th>Qté du mois</th><th>Approvisionné</th></tr></thead><tbody>
        ${arts.map((a) => {
          const prev = s.decomptes.at(-1)?.lignes.find((l) => l.code === a.code)?.cumul ?? 0;
          return html`<tr><td class="mono">${a.code}</td><td>${a.designation}</td><td>${a.unite}</td><td>${qty(a.qte_marche)}</td><td>${qty(prev)}</td>
            <td><input class="pay-q" data-code="${a.code}" inputmode="decimal" size="8" aria-label="Quantité du mois ${a.code}"></td>
            <td><input class="pay-a" data-code="${a.code}" inputmode="decimal" size="8" aria-label="Approvisionnement ${a.code}"></td></tr>`;
        })}</tbody></table></div>
        <div class="field"><button type="submit" class="primary">Enregistrer et calculer</button></div></form></section>`;
  }

  function decompteDetail(pid, d) {
    return html`<section class="card" id="pay-detail"><h2>Décompte ${d.type} N°${d.numero}</h2>
      <p>${d.echecs.length ? badge(false) : badge(true)} ${d.nb_verifications - d.echecs.length}/${d.nb_verifications} vérifications satisfaites</p>
      <div class="table-box"><table><tbody>${ROWS.filter(([, k]) => k in d.montants).map(([l, k]) =>
        html`<tr${["ACOMPTE", "NET", "TTC"].includes(k) ? html` class="strong"` : ""}><td>${l}</td><td class="num">${dt(d.montants[k])} DT</td></tr>`)}</tbody></table></div>
      <p><strong>Arrêté à la somme de :</strong> ${d.lettres}.</p>
      ${d.echecs.length ? html`<h3>Vérifications non satisfaites</h3><ul>${d.echecs.map((e) => html`<li><strong>${e.title}</strong> : ${e.substituted}. <span class="hint">${e.note}</span></li>`)}</ul>` : ""}
      <p><button type="button" data-out="classeur">Classeur Excel (formules)</button>
         <button type="button" class="primary" data-out="dossier">Dossier de paiement (zip)</button> <span id="pay-link"></span></p>
      <details><summary>Lignes payées (${d.lignes.length})</summary><div class="table-box"><table><thead><tr><th>N°</th><th>Désignation</th><th>U</th><th>Précédente</th><th>Du mois</th><th>Cumulée</th><th>PU HT</th><th>Montant HT</th></tr></thead><tbody>
        ${d.lignes.map((l) => html`<tr${l.cumul > l.qte_marche ? html` class="error"` : ""}><td class="mono">${l.code}</td><td>${l.designation}</td><td>${l.unite}</td><td>${qty(l.precedente)}</td><td>${qty(l.mois)}</td><td>${qty(l.cumul)}</td><td class="num">${dt(l.pu_ht)}</td><td class="num">${dt(l.cumul * l.pu_ht)}</td></tr>`)}
      </tbody></table></div></details></section>`;
  }

  async function mount(main) {
    if (ctx.needProject(main, "paiements")) return;
    const p = ctx.wf.data;
    main.innerHTML = html`${ctx.header(main, "paiements")}<div id="wf-errors"></div><div id="pay-body"><p class="hint">Chargement…</p></div>`;
    const box = main.querySelector("#wf-errors");
    const body = main.querySelector("#pay-body");
    let s;
    try {
      s = await api.getPaiement(p.id);
    } catch (e) {
      box.innerHTML = ctx.errorBox(e);
      return;
    }
    const redraw = () => mount(main);
    if (!s.marche) {
      body.innerHTML = html`<div class="card empty"><p>Aucun marché dans ce projet.</p></div>${importCard(false)}${verifyCard()}`;
    } else {
      const m = s.marche;
      const n = s.decomptes.length;
      if (selected === null || selected > n) selected = n || null;
      body.innerHTML = html`<section class="card"><h2>${m.intitule || m.id}</h2>
          <p class="hint">${[m.maitre_ouvrage, m.entreprise, m.numero, m.date_approbation].filter(Boolean).join(" · ")}</p>
          <p>${m.articles.length} articles · ${n} attachement(s)</p>
          <details><summary>Taux du marché</summary><table><tbody>${Object.entries(s.parametres).map(([k, v]) =>
            html`<tr><td class="mono">${k}</td><td>${String(v)}</td><td class="hint">${k in m.parametres ? "marché (CCAP)" : "valeur par défaut, à confirmer"}</td></tr>`)}</tbody></table></details></section>
        ${n ? html`<section class="card"><h2>Décomptes</h2><div class="table-box"><table><thead><tr><th>N°</th><th>Type</th><th>Total TTC</th><th>Acompte</th><th>Net à virer</th><th>Vérifications</th><th></th></tr></thead><tbody>
          ${s.decomptes.map((d) => html`<tr${d.numero === selected ? html` class="selected"` : ""}><td>${d.numero}</td><td>${d.type}</td><td class="num">${dt(d.montants.TTC)}</td><td class="num">${dt(d.montants.ACOMPTE)}</td><td class="num">${dt(d.montants.NET)}</td>
            <td>${d.echecs.length ? html`<span class="badge error">${d.echecs.length} non satisfaite(s)</span>` : html`<span class="badge ok">✔</span>`}</td>
            <td><button type="button" data-sel="${d.numero}">Voir</button>${d.numero === n ? html` <button type="button" data-del="${d.numero}">Supprimer</button>` : ""}</td></tr>`)}
          </tbody></table></div></section>` : ""}
        ${selected ? decompteDetail(p.id, s.decomptes[selected - 1]) : ""}
        ${attachementForm(s)}${verifyCard()}${importCard(true)}`;
    }
    body.querySelectorAll("[data-sel]").forEach((b) => b.addEventListener("click", () => { selected = Number(b.dataset.sel); redraw(); }));
    body.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      try { await api.deleteAttachement(p.id, Number(b.dataset.del)); selected = null; redraw(); } catch (e) { box.innerHTML = ctx.errorBox(e); }
    }));
    body.querySelectorAll("[data-out]").forEach((b) => b.addEventListener("click", async () => {
      try {
        const out = await (b.dataset.out === "dossier" ? api.paiementDossier(p.id, selected) : api.paiementClasseur(p.id, selected));
        body.querySelector("#pay-link").innerHTML = html`<a class="button" href="${api.outputUrl(p.id, out.path)}" download>Télécharger ${out.path.split("/").pop()}</a>`;
      } catch (e) { box.innerHTML = ctx.errorBox(e); }
    }));
    body.querySelector("#pay-verify")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = body.querySelector("#pay-verify-file").files[0];
      if (!f) return;
      const out = body.querySelector("#pay-verify-out");
      out.innerHTML = html`<p class="hint">Lecture et calcul…</p>`;
      try { out.innerHTML = verifyReport(await api.verifierClasseur(p.id, f)); } catch (e) { out.innerHTML = ctx.errorBox(e); }
    });
    body.querySelector("#pay-import")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = body.querySelector("#pay-file").files[0];
      if (!f) return;
      try {
        const r = await api.importerMarche(p.id, f, body.querySelector("#pay-id").value, Boolean(s.marche));
        selected = null;
        await mount(main);
        if (r.lecture?.length) main.querySelector("#wf-errors").innerHTML = html`<div class="errors ok-box">${r.lecture.map((x) => html`<p>${x}</p>`)}</div>`;
      } catch (e) { box.innerHTML = ctx.errorBox(e); }
    });
    body.querySelector("#pay-att")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const pick = (cls) => Object.fromEntries([...body.querySelectorAll(cls)].map((i) => [i.dataset.code, num(i.value)]).filter(([, v]) => v !== null && v !== 0));
      const att = {
        numero: s.attachements.length + 1,
        date: body.querySelector("#pay-att-date").value,
        quantites: pick(".pay-q"),
        approvisionnements: pick(".pay-a"),
        decompte: { type: body.querySelector("#pay-att-type").value, date: body.querySelector("#pay-att-date").value,
          jours_retard: Number(body.querySelector("#pay-att-retard").value) || 0 },
      };
      try { await api.saveAttachement(p.id, att); selected = null; redraw(); } catch (e) { box.innerHTML = ctx.errorBox(e); }
    });
  }

  return { mount(main) { mount(main); } }; // not async itself: the router keeps what mount returns as cleanup
}
