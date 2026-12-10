// Profil en long, the views after the import (spec_M14 §7): Données du projet (assistant, one question at a time), Profil,
// Profondeur & pente, Pression & PN, Coup de bélier, Quantités & coût, Livrables. Nothing is calculated here: values,
// classes, texts and the optimised line come from the engine on the server. The optimised line is a PROPOSAL: it is never
// adopted automatically; the only thing a click does is record the decision of the engineer.

import { profilGet, profilPost } from "../api.js";
import { badge, html, number } from "../format.js";
import { depthChart } from "../viz/plplots.js";
import { mountLongProfile } from "../viz/longprofile.js";
import {
  T, addHtml, assistantName, currentPl, errorsBlock, fill, kpis, m1, m2, pl, profilView, resultView, setProfil, table,
} from "./plstudy.js";

/* Données du projet ---------------------------------------------------------------------------- */

function questionCard(D, q, send) {
  const choices = q.choices.length
    ? html`<p class="pl-choices">${q.choices.map((c) => html`<button type="button" class="primary" data-answer="${c}">${D.choices[c] ?? c}</button>`)}</p>`
    : html`<form class="pl-answer"><label class="visually-hidden" for="pl-ans">${q.text}</label>
        <input id="pl-ans" name="text" autocomplete="off" placeholder="${fill(D.placeholder, { unit: q.unit === "-" ? "" : q.unit })}">
        <button type="submit" class="primary">${D.answer}</button></form>`;
  return html`<div class="pl-question"><p class="pl-q">${q.text}</p>
    <p class="hint">${D.why} ${q.why}</p>
    ${choices}
    <p><button type="button" class="ghost" data-answer="inconnu">${D.unknown}</button>
      <span class="hint">${D.unknown_hint} <strong>${q.demo_fallback}</strong> — ${D.to_confirm}.</span></p></div>`;
}

function summaryCard(D, s) {
  if (!s.ok) return html`<div class="card"><h3>${D.summary}</h3>${errorsBlock({ messages: s.errors })}</div>`;
  return html`<div class="card pl-summary"><h3>${D.summary}</h3><p>${s.echo}</p>
    ${s.unknown.length ? html`<h4>${D.unknown_title}</h4><ul>${s.unknown.map((u) => html`<li><span class="badge warning">${D.demo_badge}</span> <strong>${D.names[u.id] ?? u.id}</strong> — ${u.demo}</li>`)}</ul>` : html`<p class="hint">${D.all_given}</p>`}
    ${s.warnings.map((w) => html`<p class="verdict warning">${w}</p>`)}</div>`;
}

function runBlock(D, d, box, redraw) {
  const r = d.run;
  box.innerHTML = html`<h2 class="section">${D.run_title}</h2>
    <p><button type="button" class="primary pl-run" ${!d.validated || r.state === "running" ? html`disabled` : ""}>${D.run}</button>
      ${!d.validated ? html`<span class="hint">${D.run_blocked} <a href="#/profil-importer">${D.go_import}</a></span>` : ""}</p>
    <div class="pl-run-state" role="status">${r.state === "running" ? html`<p class="hint loading">${D.running}</p><progress></progress>`
      : r.state === "error" ? errorsBlock({ messages: r.messages })
      : r.state === "done" ? html`<p>${fill(D.done, { n: r.pls.length, folder: r.folder })}${r.preview ? html` <span class="badge warning">${T().common.preview}</span>` : ""}
          <span class="hint">${fill(D.seconds, { s: number(r.runtime_s, 1) })}</span></p>
        ${r.pls.filter((p) => !p.ok).map((p) => errorsBlock({ messages: [`${p.name} :`, ...p.error] }))}
        <p><a class="button primary" href="#/profil-profil">${D.see}</a> <a class="button" href="#/profil-profondeur">${D.see_depth}</a></p>` : ""}</div>`;
  box.querySelector(".pl-run").addEventListener("click", async (event) => {
    event.target.disabled = true;
    try {
      setProfil(await profilPost("/run", {}));
      redraw();
    } catch (error) {
      box.querySelector(".pl-run-state").innerHTML = errorsBlock(error);
      event.target.disabled = !d.validated;
    }
  });
  if (r.state === "running") {
    const timer = setTimeout(async () => {
      setProfil(await profilGet());
      redraw();
    }, 700);
    return () => clearTimeout(timer);
  }
  return null;
}

async function drawDonnees(body, d, redraw, alive) {
  const D = T().data;
  if (!d.profiles.length) {
    body.innerHTML = html`<div class="card empty"><p>${D.nothing}</p><p><a class="button primary" href="#/profil-importer">${D.go_import}</a></p></div>`;
    return null;
  }
  const names = d.profiles.map((p) => p.name);
  const name = currentPl(names);
  const st = await profilPost("/answer", { profile: name }); // the state of the dialogue: nothing is changed
  const who = assistantName().catch(() => null); // 1-2 s for a local model: the page does not wait for it
  const prof = d.profiles.find((p) => p.name === name);
  body.innerHTML = html`<p class="pl-pick">${names.length > 1 ? html`<label>${T().common.choose_pl}
      <select class="pl-select">${names.map((n) => html`<option value="${n}" ${n === name ? html`selected` : ""}>${n}</option>`)}</select></label>` : html`<strong>${name}</strong>`}
      <span class="hint">${prof.kind ? fill(D.type_read, { kind: D.kinds[prof.kind] }) : D.type_unknown}</span></p>
    <div class="pl-two"><div class="card pl-chat">
      <p class="pl-who">${D.assistant} <span class="badge engine pl-model">…</span></p>
      <p class="hint">${D.rules_note}</p>
      <p class="verdict warning pl-notice" hidden></p>
      <ol class="pl-asked">${st.asked.map((a) => html`<li><p class="pl-q">${a.question.text}</p>
        <p class="pl-a">${a.unknown ? html`<span class="badge warning">${D.demo_badge}</span> ${D.answered_unknown}` : html`<strong>${a.answer}</strong>`}</p></li>`)}</ol>
      ${st.messages.length ? html`<div class="verdict warning">${st.messages.map((m) => html`<p>${m}</p>`)}</div>` : ""}
      ${st.next_question ? "" : html`<p class="verdict ok">${D.finished}</p>`}
      <div class="pl-qbox"></div>
      ${st.asked.length ? html`<p><button type="button" class="ghost pl-reset">${D.reset}</button></p>` : ""}</div>
      <div class="pl-summarybox"></div></div>
    <div class="pl-run-box"></div>`;
  who.then((w) => { // provider · model, as the panel of the other groups
    if (!alive()) return;
    body.querySelector(".pl-model").textContent = w ? w.by : D.assistant_unknown;
    const notice = body.querySelector(".pl-notice");
    if (w?.notice) {
      notice.textContent = w.notice;
      notice.hidden = false;
    }
  });
  const send = async (text, reset = false) => {
    try {
      await profilPost("/answer", { profile: name, text, reset });
      redraw();
    } catch (error) {
      addHtml(body.querySelector(".pl-qbox"), errorsBlock(error));
    }
  };
  if (st.next_question) {
    const qbox = body.querySelector(".pl-qbox");
    qbox.innerHTML = questionCard(D, st.next_question);
    qbox.addEventListener("click", (event) => {
      const b = event.target.closest("[data-answer]");
      if (b) send(b.dataset.answer);
    });
    qbox.querySelector("form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const text = new FormData(event.target).get("text").trim();
      if (text) send(text);
    });
    qbox.querySelector("input")?.focus();
  }
  body.querySelector(".pl-reset")?.addEventListener("click", () => send(null, true));
  body.querySelector(".pl-select")?.addEventListener("change", (event) => {
    pl.current = event.target.value;
    redraw();
  });
  body.querySelector(".pl-summarybox").innerHTML = summaryCard(D, st.summary);
  return runBlock(D, d, body.querySelector(".pl-run-box"), redraw);
}

/* Profil --------------------------------------------------------------------------------------- */

const kindName = (P, kind) => (kind === "refoulement" ? P.kinds.refoulement : P.kinds.gravity);

async function drawProfil(box, r) {
  const P = T().profile;
  const p = r.profile;
  box.innerHTML = html`${kpis([
    [P.kind, kindName(P, r.kind)], [P.length, `${number(r.depth.length_m, 0)} m`], [P.pipe, p.pipe.designation],
    [P.points, number(p.points.number.length)], [P.verdict, r.verdict, r.failures.length ? "error" : "ok"]])}
    <p class="pl-radios" role="radiogroup" aria-label="${P.equipment}">${["both", "real", "proposed"].map((m) => html`<label><input type="radio" name="pl-eq" value="${m}" ${m === "both" ? html`checked` : ""}> ${P.modes[m]}</label>`)}</p>
    <div class="lp-box card"></div>
    <h2 class="section">${P.eq_title}</h2>
    ${p.equipment.rows.length ? table([[P.col_type], [P.col_status], [P.col_pk, "num"], [P.col_real, "num"], [P.col_reason]],
      p.equipment.rows.map((e) => html`<tr><td>${e.label}</td><td>${e.status}</td><td class="num mono">${m1(e.pk_m)}</td><td class="num mono">${m1(e.real_pk_m)}</td><td>${e.reason}</td></tr>`))
      : html`<p class="hint">${P.no_equipment}</p>`}
    ${p.equipment.text ? html`<p class="hint">${p.equipment.text}</p>` : ""}
    <h2 class="section">${P.inputs_title}</h2>
    ${table([[P.col_input], [P.col_value, "num"], [P.col_unit], [P.col_origin]], p.inputs.map((i) => html`<tr class="${i.to_confirm ? "nr-demo" : ""}"><td>${i.name}</td>
      <td class="num mono">${number(i.value)}</td><td>${i.unit}</td><td>${i.to_confirm ? html`<span class="badge warning">${T().common.demo}</span> ` : ""}${i.origin}</td></tr>`))}`;
  const chart = mountLongProfile(box.querySelector(".lp-box"), p, { bands: true, equipment: "both", height: 300 });
  box.querySelectorAll("[name=pl-eq]").forEach((x) => x.addEventListener("change", () => chart.equipment(x.value)));
  return () => chart.stop?.();
}

/* Profondeur & pente --------------------------------------------------------------------------- */

const decisionBadge = (Q, d) => html`<span class="badge ${d === "accepted" ? "ok" : d === "rejected" ? "error" : "off"}">${Q.decisions[d]}</span>`;

function proposalBlock(Q, r, ctx, box) {
  const rd = r.redesign;
  const status = rd.status;
  const b = rd.variant_b;
  box.innerHTML = html`<section class="card pl-proposal"><h2 class="section">${Q.proposal_title} <span class="badge warning">${Q.proposal_badge}</span></h2>
      <p class="verdict warning">${r.proposal_note}</p>
      <p>${rd.message}</p>
      ${status === "proposal" ? html`${kpis([
        [Q.saved_m3, `${m1(rd.volume_saved_m3)} m³`, "ok"], [Q.saved_cost, `${number(rd.cost_saved, 0)} ${rd.currency}`, "ok"],
        [Q.max_before_after, `${m2(rd.max_depth_before_m)} → ${m2(rd.max_depth_after_m)} m`],
        [Q.mean_before_after, `${m2(rd.mean_depth_before_m)} → ${m2(rd.mean_depth_after_m)} m`]])}
        <p class="hint">${fill(Q.demo_price, { label: rd.rules.price_label })}</p>` : ""}
      ${rd.m10 ? html`<h3>${Q.m10_title}</h3><ul>${rd.m10.messages.map((m) => html`<li>${m}</li>`)}</ul>` : ""}
      ${rd.new_equipment.length ? html`<h3>${Q.new_equipment}</h3><ul>${rd.new_equipment.map((e) => html`<li>${e.type} ${Q.at_point} P${e.number} (PK ${m1(e.pk_m)}) — ${e.reason}</li>`)}</ul>` : ""}
      ${rd.flags.map((f) => html`<p class="hint">${f}</p>`)}
      <p class="pl-decision">${Q.decision} ${decisionBadge(Q, r.decision)}
        ${status === "proposal" ? html`<button type="button" class="ghost" data-decision="accepted">${Q.keep}</button>
          <button type="button" class="ghost" data-decision="rejected">${Q.reject}</button>
          ${r.decision !== "pending" ? html`<button type="button" class="ghost" data-decision="pending">${Q.undecided}</button>` : ""}` : ""}
        <span class="hint">${Q.decision_hint}</span></p></section>
    ${b ? html`<section class="card pl-variant-b"><h2 class="section">${Q.variant_b_title} <span class="badge warning">${Q.proposal_badge}</span></h2>
      <p>${b.message}</p>
      ${kpis([[Q.saved_m3, `${m1(b.volume_saved_vs_drawn_m3)} m³`], [Q.saved_vs_a, `${m1(b.volume_saved_vs_A_m3)} m³`],
        [Q.equipment_cost, `${number(b.equipment_cost, 0)} ${b.currency}`], [Q.net_gain, `${number(b.net_gain, 0)} ${b.currency}`, b.worthwhile ? "ok" : "error"]])}
      <p class="hint">${b.worthwhile ? Q.b_worthwhile : Q.b_not_worthwhile} ${Q.b_note}</p></section>` : ""}`;
  box.querySelectorAll("[data-decision]").forEach((x) => x.addEventListener("click", async () => {
    try {
      await profilPost("/decision", { profile: r.name, decision: x.dataset.decision });
      ctx.redraw();
    } catch (error) {
      addHtml(box, errorsBlock(error));
    }
  }));
  return null;
}

async function drawProfondeur(box, r, ctx) {
  const Q = T().depth;
  const dep = r.depth;
  const rd = r.redesign;
  const rules = dep.rules;
  const classes = ["insuffisante", "normale", "avertissement", "forte"];
  const count = (c) => dep.points.filter((p) => p.depth_class === c).length;
  box.innerHTML = html`${kpis([
    [Q.max, `${m2(dep.max_depth_m)} m`, dep.points_above_max.length ? "error" : ""], [Q.mean, `${m2(dep.mean_depth_m)} m`],
    [Q.excess, `${m1(dep.excess_volume_m3)} m³`], [Q.excess_cost, `${number(dep.excess_cost, 0)} ${dep.currency}`],
    [Q.flat, `${number(dep.flat_length_m, 0)} m`, dep.flat_length_m > 0 ? "error" : "ok"]])}
    <p class="hint">${fill(Q.rules, { min: m2(rules.depth_min_m), target: m2(rules.depth_target_m), warn: m2(rules.depth_warn_m), max: m2(rules.depth_max_m) })} <span class="badge warning">${T().common.demo}</span></p>
    <div class="card"><div class="pl-depth-box"></div>
      <p class="pl-legend">${classes.map((c) => html`<span class="pl-key cl-${c}"></span>${Q.classes[c]} (${count(c)}) `)}
        <span class="pl-key flat"></span>${Q.flat_key} <span class="pl-key proposal"></span>${Q.proposal_key}
        ${rd.variant_b ? html`<label><input type="checkbox" class="pl-showb"> <span class="pl-key variant-b"></span>${Q.variant_b_key}</label>` : ""}</p></div>
    <h2 class="section">${Q.messages}</h2>
    <ul>${dep.messages.map((m) => html`<li>${m}</li>`)}${dep.warnings.map((m) => html`<li class="hint">${m}</li>`)}</ul>
    ${dep.flat_stretches.length ? html`<h3>${Q.flat_title}</h3><ul>${dep.flat_stretches.map((s) => html`<li>${s.message}</li>`)}</ul>` : ""}
    <div class="pl-proposal-box"></div>
    <h2 class="section">${Q.table_title}</h2>
    ${table([[Q.col_point], [Q.col_pk, "num"], [Q.col_tn, "num"], [Q.col_projet, "num"], [Q.col_depth, "num"], [Q.col_class], [Q.col_after, "num"], [Q.col_depth_after, "num"]],
      dep.points.map((p, i) => {
        const a = rd.points[i];
        return html`<tr><th scope="row">P${p.number}</th><td class="num mono">${m1(p.pk_m)}</td><td class="num mono">${m2(p.tn_m)}</td><td class="num mono">${m2(p.projet_m)}</td>
          <td class="num mono">${m2(p.depth_m)}</td><td><span class="pl-key cl-${p.depth_class}"></span>${Q.classes[p.depth_class]}</td>
          <td class="num mono">${a ? m2(a.projet_after_m) : "–"}</td><td class="num mono">${a ? m2(a.depth_after_m) : "–"}</td></tr>`;
      }))}`;
  const chart = depthChart(box.querySelector(".pl-depth-box"), dep, rd, { labels: Q.chart });
  box.querySelector(".pl-showb")?.addEventListener("change", (event) => chart.setVariantB(event.target.checked));
  proposalBlock(Q, r, ctx, box.querySelector(".pl-proposal-box"));
  return null;
}

/* Pression & PN -------------------------------------------------------------------------------- */

async function drawPression(box, r) {
  const Q = T().pressure;
  const p = r.profile;
  const h = p.hydraulics;
  box.innerHTML = html`${kpis([
    [Q.pn, `PN ${number(p.pipe.PN_bar)} — ${p.pipe.designation}`], [Q.pstat, `${m1(h.P_stat_max_m)} m (${m2(h.P_stat_max_bar)} bar)`, h.P_stat_max_bar > h.PN_limit_bar ? "error" : "ok"],
    [Q.pdyn, `${m1(h.P_dyn_min_m)} m`, h.P_dyn_min_m < 0 ? "error" : ""], [Q.velocity, `${m2(h.V_m_s)} m/s`], [Q.loss, `${m2(h.dH_total_m)} m`],
    [Q.flow, `${m2(h.Q_l_s)} L/s`]])}
    ${p.demo_head ? html`<p class="verdict warning"><span class="badge warning">${T().common.demo}</span> ${Q.demo_head}</p>` : ""}
    <p class="verdict ${r.failures.length ? "error" : "ok"}">${r.verdict}</p>
    ${r.failures.length ? html`<ul>${r.failures.map((f) => html`<li>${f}</li>`)}</ul>` : ""}
    <div class="lp-box card"></div>
    <h2 class="section">${Q.proposal_title}</h2>
    <p>${h.proposal.text}</p>${h.remarks.map((x) => html`<p class="hint">${x}</p>`)}
    <h2 class="section">${Q.criteria_title}</h2>
    ${table([[Q.col_criterion], [Q.col_value, "num"], [Q.col_unit]], p.criteria.map((c) => html`<tr><td>${c.label}</td><td class="num mono">${number(c.value)}</td><td>${c.unit}</td></tr>`))}`;
  const chart = mountLongProfile(box.querySelector(".lp-box"), p, { bands: false, height: 320 });
  return () => chart.stop?.();
}

/* Coup de bélier ------------------------------------------------------------------------------- */

async function drawBelier(box, r) {
  const Q = T().hammer;
  const p = r.profile;
  const w = p.hammer;
  const env = w.envelope;
  const closure = w.closure_time_s === 0 ? Q.instant : fill(Q.closure, { t: number(w.closure_time_s) });
  box.innerHTML = html`${kpis([
    [Q.closure_time, closure, w.closure_demo ? "error" : ""], [Q.celerity, `${number(w.celerity_m_s, 0)} m/s`], [Q.dh, `${m1(w.dH_m)} m`],
    [Q.pmax, `${m1(w.P_max_m)} m (${m2(w.P_max_bar)} bar)`], [Q.pmin, `${m1(w.P_min_m)} m`, w.P_min_m < w.cavitation_limit_m ? "error" : ""],
    [Q.verdict, w.ok ? Q.ok : Q.ko, w.ok ? "ok" : "error"]])}
    ${w.closure_demo ? html`<p class="verdict warning"><span class="badge warning">${T().common.demo}</span> ${Q.demo_closure}</p>` : ""}
    <p>${w.text}</p>
    <div class="lp-box card"></div>
    <h2 class="section">${Q.classes_title}</h2>
    ${table([[Q.col_pn], [Q.col_series], [Q.col_pmax, "num"], [Q.col_limit, "num"], [Q.col_ratio, "num"], [Q.col_result]],
      w.classes.map((c) => html`<tr class="${c.adopted ? "changed" : ""}"><td>PN ${number(c.PN_bar)} ${c.adopted ? html`<span class="badge engine">${Q.adopted}</span>` : ""}</td><td>${c.series}</td>
        <td class="num mono">${m2(c.P_max_bar)}</td><td class="num mono">${m2(c.limit_bar)}</td><td class="num mono">${number(c.ratio_PN * 100, 0)} %</td>
        <td>${badge(c.ok)} <span class="hint">${c.text}</span></td></tr>`))}
    ${w.remarks.map((x) => html`<p class="hint">${x}</p>`)}`;
  const chart = mountLongProfile(box.querySelector(".lp-box"), p, { bands: false, height: 320,
    envelope: { H_max: env.H_max_m, H_min: env.H_min_m, pn_line: env.pn_line_m, classes: env.classes } });
  return () => chart.stop?.();
}

/* Quantités & coût ----------------------------------------------------------------------------- */

async function drawQuantites(box, r) {
  const Q = T().quantities;
  const q = r.quantities;
  const rd = r.redesign;
  box.innerHTML = html`<p class="rc-counts"><span class="badge warning">${T().common.demo}</span> ${fill(Q.total, { cost: number(q.total, 0), currency: q.currency, label: q.price_label })}</p>
    ${kpis([[Q.length, `${number(q.L_m, 0)} m`], [Q.excavation, `${m1(q.excavation_m3)} m³`], [Q.backfill, `${m1(q.backfill_m3)} m³`], [Q.mass, `${number(q.pipe_mass_kg, 0)} kg`],
      [Q.ventouses, `${q.n_ventouses} / ${q.n_vidanges}`]])}
    ${table([[Q.col_item], [Q.col_unit], [Q.col_qty, "num"], [Q.col_price, "num"], [Q.col_amount, "num"]], q.rows.map((x) => html`<tr>
      <td>${x.label}</td><td>${x.unit}</td><td class="num mono">${number(x.quantity)}</td><td class="num mono">${number(x.unit_price)}</td><td class="num mono">${number(x.amount, 0)}</td></tr>`))}
    <p class="hint">${q.excluded}</p>${q.remarks.map((x) => html`<p class="hint">${x}</p>`)}
    ${rd.status === "proposal" ? html`<h2 class="section">${Q.proposal_title}</h2>
      <p>${fill(Q.proposal, { m3: m1(rd.volume_saved_m3), cost: number(rd.cost_saved, 0), currency: rd.currency })} <span class="badge warning">${T().depth.proposal_badge}</span></p>` : ""}`;
  return null;
}

/* Livrables ------------------------------------------------------------------------------------ */

async function drawLivrables(box, r, ctx) {
  const L = T().deliverables;
  const key = ["note", "workbook", "drawing", "epanet"];
  const main = r.files.filter((f) => key.includes(f.group));
  const others = r.files.filter((f) => !key.includes(f.group));
  const row = (f) => html`<tr><td>${f.label} <span class="hint mono">${f.name}</span>${f.group === "drawing" ? html` <span class="badge engine">${L.layer}</span>` : ""}</td>
    <td class="num">${number(f.size / 1024, 0)} Ko</td><td><a class="button" href="${f.url}" download="${f.name}">${L.download}</a></td></tr>`;
  box.innerHTML = html`<p class="hint">${fill(L.folder, { folder: r.folder })} ${ctx.d.run.preview ? html`<span class="badge warning">${T().common.preview}</span>` : ""}</p>
    <h2 class="section">${L.main_title}</h2>
    ${table([[L.col_file], [L.col_size, "num"], [""]], main.map(row))}
    <h2 class="section">${L.other_title}</h2>
    ${table([[L.col_file], [L.col_size, "num"], [""]], others.map(row))}
    <p class="hint">${L.note}</p>`;
  return null;
}

export const donnees = profilView("donnees", drawDonnees);
export const profil = resultView("profil", drawProfil);
export const profondeur = resultView("profondeur", drawProfondeur);
export const pression = resultView("pression", drawPression);
export const belier = resultView("belier", drawBelier);
export const quantites = resultView("quantites", drawQuantites);
export const livrables = resultView("livrables", drawLivrables);
