// Panel « Assistant » of the views Nouveau réservoir (spec_M12_llm_gratuit §5). It sends the question to
// POST /api/assistant/chat (or /explain): the server answers from the results JSON only, with the configured model
// or the integrated rules. Every answer shows who wrote it (answered_by, e.g. « ollama · llama3 » or « règles
// intégrées ») and the notice when the rules replaced the model. A « what if » answer proposes an input change and a
// « Relancer » button: the assistant never computes a number, the engine does after the click. Nothing is asked
// before the user opens the panel (the Présentation never calls a model).

import { askAssistant, explainStudy, getAssistantStatus } from "../api.js";
import { html, number } from "../format.js";

const MAX_KEPT = 30; // answers kept in this tab
const answers = []; // {study, question, answer | error}

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

function proposalBlock(A, study, a) {
  if (!a.proposal?.length) return "";
  const changes = Object.fromEntries(a.proposal.map((x) => [x.id, x.propose]));
  return html`<div class="nr-proposal"><p><strong>${A.proposal}</strong></p>
    <div class="table-box"><table class="aep-table"><thead><tr><th scope="col">${A.col_question}</th>
      <th scope="col" class="num">${A.col_current}</th><th scope="col" class="num">${A.col_proposed}</th></tr></thead>
      <tbody>${a.proposal.map((x) => html`<tr><td>${x.question}</td><td class="num mono">${x.actuel === null ? "–" : number(x.actuel)}</td>
        <td class="num mono">${number(x.propose)} ${x.unite === "-" ? "" : x.unite}</td></tr>`)}</tbody></table></div>
    <p><button type="button" class="primary" data-run="changes" data-body="${JSON.stringify({ base: study, changes })}">${a.action}</button>
      <span class="hint">${A.run_hint}</span></p></div>`;
}

function answerBlock(A, item) {
  if (item.error) return html`<div class="errors" role="alert">${item.error.map((m) => html`<p>${m}</p>`)}</div>`;
  const list = item.answer.paragraphs ?? [item.answer];
  return list.map((a) => html`<div class="nr-answer">
    ${a.title ? html`<p><strong>${a.title}</strong></p>` : ""}
    <p>${a.text}</p>
    <p class="nr-by"><span class="badge engine">${fill(A.by, { by: a.answered_by })}</span>
      ${a.elapsed_s ? html`<span class="hint">${fill(A.seconds, { s: number(a.elapsed_s, 1) })}</span>` : ""}
      <span class="hint">${a.label}</span></p>
    ${a.notice ? html`<p class="verdict warning nr-notice"><strong>${A.notice} :</strong> ${a.notice}</p>` : ""}
    ${a.rejected?.length ? html`<p class="hint">${fill(A.rejected, { numbers: a.rejected.join(", ") })}</p>` : ""}
    ${a.reason ? html`<p class="hint">${a.reason}</p>` : ""}
    ${proposalBlock(A, item.study, a)}</div>`);
}

/** Draw the panel in `box` for the study `d`. */
export function assistantPanel(box, d) {
  const A = d.meta.assistant;
  const study = d.meta.name;
  box.innerHTML = html`<details class="card nr-assistant">
    <summary><strong>${A.title}</strong> <span class="hint">${A.open}</span></summary>
    <p class="nr-status hint"></p>
    <p class="nr-examples">${A.examples.map((q) => html`<button type="button" class="ghost" data-example="${q}">${q}</button> `)}</p>
    <form class="nr-ask"><label class="visually-hidden" for="nr-question">${A.placeholder}</label>
      <textarea id="nr-question" rows="2" placeholder="${A.placeholder}"></textarea>
      <p><button type="submit" class="primary">${A.ask}</button> <button type="button" data-explain>${A.explain}</button></p></form>
    <div class="nr-wait" hidden role="status"><p class="loading">${A.waiting}</p><p class="hint">${A.waiting_hint}</p></div>
    <ol class="nr-answers"></ol></details>`;
  const panel = box.querySelector("details");
  const list = box.querySelector(".nr-answers");
  const text = box.querySelector("textarea");
  const wait = box.querySelector(".nr-wait");
  let busy = false;
  const draw = () => {
    list.innerHTML = html`${answers.filter((x) => x.study === study).reverse().map((x) => html`<li>
      <p class="nr-question"><strong>${A.you} :</strong> ${x.question}</p>${answerBlock(A, x)}</li>`)}`;
  };
  const setBusy = (on) => {
    busy = on;
    wait.hidden = !on;
    box.querySelectorAll(".nr-ask button").forEach((b) => { b.disabled = on; });
  };
  async function send(question, call) {
    if (busy) return;
    if (!question.trim()) {
      text.setCustomValidity(A.empty);
      text.reportValidity();
      return;
    }
    setBusy(true);
    const item = { study, question };
    try {
      item.answer = await call();
    } catch (error) {
      if (!error.messages) console.error(error);
      item.error = error.messages ?? [String(error)];
    }
    answers.push(item);
    answers.splice(0, Math.max(answers.length - MAX_KEPT, 0));
    if (!box.isConnected) return;
    setBusy(false);
    text.value = "";
    draw();
  }
  panel.addEventListener("toggle", () => { // the provider is read only when the user opens the panel
    if (!panel.open || panel.dataset.read) return;
    panel.dataset.read = "1";
    const line = box.querySelector(".nr-status");
    line.textContent = A.status_loading;
    getAssistantStatus().then((s) => {
      line.textContent = `${fill(A.status, { by: s.answered_by })}${s.notice ? ` — ${s.notice}` : ""}`;
    }).catch((error) => { line.textContent = (error.messages ?? [String(error)]).join(" "); });
  });
  text.addEventListener("input", () => text.setCustomValidity(""));
  box.querySelector(".nr-examples").addEventListener("click", (event) => {
    const q = event.target.closest("[data-example]")?.dataset.example;
    if (q) {
      text.value = q;
      text.focus();
    }
  });
  box.querySelector("form").addEventListener("submit", (event) => {
    event.preventDefault();
    const q = text.value;
    send(q, () => askAssistant(study, q));
  });
  box.querySelector("[data-explain]").addEventListener("click", () => send(A.explain, () => explainStudy(study, ["justification"])));
  if (answers.some((x) => x.study === study)) panel.open = true;
  draw();
}
