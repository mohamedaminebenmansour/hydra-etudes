// Nouveau réservoir, Questions (spec_M12_llm_gratuit §2): the intake dialogue. The groups of questions come from
// config/intake_reservoir.yaml (GET /api/assistant/questions); each free-text answer is read by the configured model
// or the rules (POST /api/assistant/intake), shown with who read it, then merged in the confirmation table. Nothing
// runs before the user ticks « Je confirme » and clicks « Lancer l'étude » (or saves the file and runs the command).

import { getAssistantQuestions, postIntake } from "../api.js";
import { html } from "../format.js";
import { fill, reservoirView } from "./nrstudy.js";

const dialogue = { answers: {}, asked: [], group: null, groups: null, last: null }; // kept between two visits

/** reservoir_project.yaml of the answers: JSON scalars are valid YAML, one line per answer. */
function yamlOf(project) {
  const lines = [`format: ${JSON.stringify(project.format ?? "")}`];
  for (const [group, items] of Object.entries(project)) {
    if (group === "format" || typeof items !== "object") continue;
    lines.push(`${group}:`);
    for (const [id, a] of Object.entries(items)) {
      lines.push(`  ${id}: {value: ${JSON.stringify(a.value)}, origin: ${JSON.stringify(a.origin)}, source: ${JSON.stringify(a.source ?? "")}}`);
    }
  }
  return `${lines.join("\n")}\n`;
}

const groupBlock = (T, g) => (g ? html`<section class="card nr-group" aria-labelledby="nr-group-title">
  <h2 id="nr-group-title">${fill(T.group, { title: g.title })}</h2>
  <ol class="nr-questions">${g.questions.map((q) => html`<li><p>${q.text}${q.unit && q.unit !== "-" ? html` <span class="hint">(${fill(T.unit, { unit: q.unit })})</span>` : ""}</p>
    ${q.why ? html`<details><summary class="hint">${T.why}</summary><p class="hint">${q.why}</p></details>` : ""}</li>`)}</ol>
  <form class="nr-intake"><label for="nr-answer">${T.answer_label}</label>
    <textarea id="nr-answer" rows="3" placeholder="${T.answer_placeholder}"></textarea>
    <p><button type="submit" class="primary">${T.read}</button> <button type="button" data-skip>${T.skip}</button></p></form>
  <div class="nr-wait" hidden role="status"><p class="loading">${T.waiting}</p><p class="hint">${T.waiting_hint}</p></div>
</section>` : html`<p class="verdict ok">${T.all_asked}</p>`);

function readingBlock(T, r) {
  if (!r?.reading) return "";
  const x = r.reading;
  const entries = Object.entries(x.values);
  return html`<section class="card nr-reading"><h2>${T.read_title}</h2>
    <p class="nr-by"><span class="badge engine">${fill(T.by, { by: x.answered_by })}</span></p>
    ${x.notice ? html`<p class="verdict warning"><strong>${T.notice} :</strong> ${x.notice}</p>` : ""}
    ${entries.length ? html`<ul>${entries.map(([k, v]) => html`<li><span class="mono">${k}</span> = <strong class="mono">${String(v)}</strong></li>`)}</ul>`
      : html`<p class="hint">${T.none_read}</p>`}
    ${x.rejected.length ? html`<h3>${T.rejected}</h3><ul>${x.rejected.map((m) => html`<li>${m}</li>`)}</ul>` : ""}
    ${x.warnings.length ? html`<h3>${T.warnings}</h3><ul class="hint">${x.warnings.map((m) => html`<li>${m}</li>`)}</ul>` : ""}</section>`;
}

function tableBlock(T, table) {
  if (!table) return "";
  return html`<section class="card nr-confirm" aria-labelledby="nr-confirm-title">
    <h2 id="nr-confirm-title">${T.table_title}</h2><p class="hint">${T.table_hint}</p>
    ${table.errors.length ? html`<div class="errors" role="alert"><p><strong>${T.errors}</strong></p>${table.errors.map((m) => html`<p>${m}</p>`)}</div>` : ""}
    <div class="table-box"><table class="aep-table"><thead><tr><th scope="col">${T.col_group}</th><th scope="col">${T.col_question}</th>
      <th scope="col">${T.col_value}</th><th scope="col">${T.col_origin}</th><th scope="col">${T.col_source}</th></tr></thead>
      <tbody>${table.rows.map((r) => html`<tr class="${r.hypothese ? "nr-demo" : ""}"><td>${r.group}</td><td>${r.question}</td>
        <td class="mono">${r.value}</td><td>${r.hypothese ? html`<span class="badge warning">DEMO</span> ` : ""}${r.origin}</td>
        <td class="hint">${r.source}</td></tr>`)}</tbody></table></div>
    <p class="hint">${table.message}</p>
    <p><label class="check-label"><input type="checkbox" class="nr-confirm-box" ${table.errors.length ? html`disabled` : ""}> ${T.confirm}</label></p>
    <p class="nr-confirm-tools"><button type="button" class="nr-download" disabled>${T.download}</button>
      <button type="button" class="primary nr-launch" data-run="project" data-body="${JSON.stringify({ project: table.project_yaml })}" disabled>${T.launch}</button></p>
    <p class="hint">${T.launch_hint} <code>${T.file_command}</code></p></section>`;
}

function draw(body, _d, T) {
  body.innerHTML = html`<div class="nr-dialogue"><p class="hint loading" role="status">…</p></div>`;
  const box = body.querySelector(".nr-dialogue");
  let alive = true;
  const show = () => {
    box.innerHTML = html`${groupBlock(T, dialogue.group)}${readingBlock(T, dialogue.last)}${tableBlock(T, dialogue.last?.table)}
      <p><button type="button" class="ghost" data-restart>${T.restart}</button></p>`;
    box.querySelector(".nr-confirm-box")?.addEventListener("change", (event) => {
      box.querySelectorAll(".nr-download, .nr-launch").forEach((b) => { b.disabled = !event.target.checked; });
    });
    box.querySelector(".nr-download")?.addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([yamlOf(dialogue.last.table.project_yaml)], { type: "text/yaml" }));
      Object.assign(document.createElement("a"), { href: url, download: "reservoir_project.yaml" }).click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  };
  const turn = async (text, skip) => {
    const wait = box.querySelector(".nr-wait");
    if (wait) wait.hidden = false;
    box.querySelectorAll(".nr-intake button").forEach((b) => { b.disabled = true; });
    if (dialogue.group) dialogue.asked.push(dialogue.group.id); // read or passed: the next group comes
    try {
      const r = await postIntake({ text: skip ? "" : text, answers: dialogue.answers, asked: dialogue.asked });
      dialogue.answers = r.answers;
      dialogue.group = r.next_group;
      dialogue.last = r;
    } catch (error) {
      if (!error.messages) console.error(error);
      dialogue.asked.pop();
      if (!alive) return;
      show();
      const alert = Object.assign(document.createElement("div"), { className: "errors", role: "alert" });
      alert.setAttribute("role", "alert");
      alert.textContent = (error.messages ?? [String(error)]).join(" ");
      box.prepend(alert);
      return;
    }
    if (alive) show();
  };
  box.addEventListener("submit", (event) => {
    event.preventDefault();
    turn(box.querySelector("#nr-answer").value, false);
  });
  box.addEventListener("click", (event) => {
    if (event.target.closest("[data-skip]")) turn("", true);
    if (event.target.closest("[data-restart]")) {
      Object.assign(dialogue, { answers: {}, asked: [], group: dialogue.groups?.next_group ?? null, last: null });
      show();
    }
  });
  (dialogue.groups ? Promise.resolve(dialogue.groups) : getAssistantQuestions()).then((g) => {
    dialogue.groups = g;
    if (!dialogue.last && !dialogue.asked.length) dialogue.group = g.next_group;
    if (alive) show();
  }).catch((error) => {
    if (alive) box.innerHTML = html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;
  });
  return () => { alive = false; };
}

export const { mount } = reservoirView("questions", draw, { study: false });
