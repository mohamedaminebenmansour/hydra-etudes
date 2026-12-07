// Nouveau réservoir, Revue ingénieur (spec_M12_llm_gratuit §4): smallest margins of the chosen variant, DEMO values
// to confirm, risks covered by a rule only, questions to the owner. Shown from the rules (assistant.review with the
// integrated rules, computed by the server from the stored results: no model). « Rédiger avec l'assistant IA » asks
// the configured model only on a click (POST /api/assistant/review); its answer names provider and model.

import { reviewStudy } from "../api.js";
import { html, number } from "../format.js";
import { footer, okBadge, reservoirView } from "./nrstudy.js";

const paragraph = (A, p) => (p ? html`<article class="nr-answer"><p>${p.text}</p>
  <p class="nr-by"><span class="badge engine">${p.answered_by}</span> <span class="hint">${p.label}</span></p>
  ${p.notice ? html`<p class="verdict warning"><strong>${A.notice} :</strong> ${p.notice}</p>` : ""}
  ${p.reason ? html`<p class="hint">${p.reason}</p>` : ""}</article>` : "");

function draw(body, d, T) {
  const R = d.review;
  const A = d.meta.assistant;
  const C = d.meta.common;
  body.innerHTML = html`
    <section class="card nr-review-text"><div class="title-row"><h2>${T.paragraph}</h2>
      <button type="button" data-ask-ai>${T.ask_ai}</button></div>
      <div class="nr-wait" hidden role="status"><p class="loading">${A.waiting}</p><p class="hint">${A.waiting_hint}</p></div>
      <div class="nr-review-paragraph">${paragraph(A, R.paragraphe)}</div></section>
    <section class="card"><h2>${T.margins}</h2><div class="table-box"><table class="aep-table">
      <thead><tr><th scope="col">${C.col_check}</th><th scope="col" class="num">${T.col_margin}</th><th scope="col">${C.col_verdict}</th></tr></thead>
      <tbody>${R.marges.map((m) => html`<tr><td><button type="button" class="link" data-step-id="${m.id}">${d.steps[m.id]?.title_fr ?? m.titre}</button>
        <span class="hint mono">${m.id}</span></td><td class="num mono">${number(m.marge_pct, 2)} %</td>
        <td>${okBadge(m.ok, C.check_ok, C.check_ko)}</td></tr>`)}</tbody></table></div></section>
    <div class="nr-two">
      <section class="card"><h2>${T.demo}</h2><ul class="nr-demo-list">${R.valeurs_demo.map((v) => html`<li>${v.question}
        <strong class="mono">${v.valeur}</strong> <span class="hint">${v.source}</span></li>`)}</ul></section>
      <section class="card"><h2>${T.risks}</h2><ul>${R.risques_regles.map((r) => html`<li>
        <button type="button" class="link" data-step-id="${r.id}">${r.titre}</button></li>`)}</ul>
        <h2>${T.questions}</h2><ol>${R.questions.map((q) => html`<li>${q}</li>`)}</ol></section>
    </div>
    ${footer(d)}`;
  let alive = true;
  const button = body.querySelector("[data-ask-ai]");
  button.addEventListener("click", async () => {
    const wait = body.querySelector(".nr-wait");
    button.disabled = true;
    wait.hidden = false;
    let content;
    try {
      const r = await reviewStudy(d.meta.name);
      content = paragraph(A, r.paragraphe);
    } catch (error) {
      content = html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;
    }
    if (!alive) return;
    wait.hidden = true;
    button.disabled = false;
    body.querySelector(".nr-review-paragraph").innerHTML = content;
  });
  return () => { alive = false; };
}

export const { mount } = reservoirView("revue", draw);
