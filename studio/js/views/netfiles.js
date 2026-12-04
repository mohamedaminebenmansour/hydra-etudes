// Réseau, livrables: files of the profile, with download and preview (sheets of the DXF one by one).

import { getPreview } from "../api.js";
import { html, number } from "../format.js";
import { state } from "../state.js";
import { sheetBody, size, textBody } from "./deliverables.js";
import { profileView } from "./netparts.js";

const fileCard = (f) => html`
  <li class="card file" data-name="${f.name}">
    <h3>${f.label}</h3>
    <p class="hint">${f.content}</p>
    <div class="file-tools">
      ${f.preview || f.kind === "note" || f.kind === "figure" ? html`<button type="button" data-open="${f.name}" aria-controls="preview" aria-label="Aperçu : ${f.label}">Aperçu</button>` : ""}
      <a class="button" href="${f.url}" download="${f.name}" aria-label="Télécharger : ${f.label}">Télécharger</a>
      <span class="hint">${size(f.size)}</span>
    </div>
  </li>`;

const noteStep = (id) => {
  const s = state.steps.get(id);
  return html`<li>
    <button type="button" class="link" data-step-id="${id}">${id}</button> <strong>${s.title}</strong>
    ${s.formula ? html`<code>${s.formula}</code>` : ""}
    <code>${s.substituted && s.substituted !== s.formula ? `${s.substituted} = ` : ""}${typeof s.value === "number" ? `${number(s.value, s.unit === "m" ? 2 : null)} ${s.unit === "-" ? "" : s.unit}` : s.value}</code>
    ${s.check ? html`<p class="note-check ${s.check.ok ? "ok" : "error"}">${s.check.ok ? "✔ VÉRIFIÉ" : "✘ NON VÉRIFIÉ"}</p>` : ""}
    ${s.note ? html`<p class="hint">${s.note}</p>` : ""}</li>`;
};

const noteBody = (d) => html`
  <p class="hint">Aperçu écrit depuis la trace : mêmes chapitres et mêmes étapes que le fichier Word. Les tableaux, les figures et les annexes sont dans le fichier Word.</p>
  <article class="note-page">
    <header><p class="note-title">${d.note.title}</p><p>${d.note.subtitle}</p><p><strong>${d.labels.plan} : ${d.labels.title}</strong></p>
      <p class="hint">De ${d.labels.start} vers ${d.labels.end}, ${d.date}</p><p class="note-warning">${d.notice}</p>
      <p class="${d.failures.length ? "note-check error" : "note-check ok"}">${d.verdict}</p></header>
    ${d.failures.length ? html`<ul class="net-failures">${d.failures.map((f) => html`<li>${f}</li>`)}</ul>` : ""}
    ${d.note.chapters.map((c) => html`<details data-chapter="${c.number}"><summary>${c.number} ${c.title} <span class="hint">${c.steps.length} étapes</span></summary><div class="chapter"></div></details>`)}
    <details><summary>Annexes <span class="hint">dans le fichier Word</span></summary><ul class="net-remarks">${d.note.annex.map((a) => html`<li>${a.title} : ${number(a.steps)} valeurs</li>`)}</ul></details>
  </article>`;

export const { mount } = profileView({
  lead: "Les fichiers écrits par le moteur pour ce profil. Prototype : aucun de ces documents ne doit servir à construire ni à commander.",
  draw(box, d) {
    const { files } = d;
    box.innerHTML = html`
      <div class="files-grid">
        <ul class="files">${files.map(fileCard)}</ul>
        <section class="card" id="preview" aria-labelledby="preview-title">
          <div class="title-row"><h2 id="preview-title"></h2><a class="button" download>Télécharger</a></div>
          <p class="file-name mono"></p>
          <div class="preview-body"></div>
        </section>
      </div>`;
    const body = box.querySelector(".preview-body");
    let request = 0; // a slow answer for a former click is ignored
    let picture = null;
    const forget = () => {
      if (picture) URL.revokeObjectURL(picture);
      picture = null;
    };
    const wait = (target) => { target.innerHTML = `<p class="hint loading" role="status">Préparation de l'aperçu…</p>`; };
    const fail = (target, error) => {
      if (!error.messages) throw error;
      target.innerHTML = html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`;
    };

    async function sheet(file, n) {
      request += 1;
      const mine = request;
      const target = body.querySelector(".drawing-box");
      body.querySelectorAll("[data-sheet]").forEach((b) => b.setAttribute("aria-pressed", Number(b.dataset.sheet) === n));
      wait(target);
      try {
        const data = await getPreview(`${file.preview}&sheet=${n}`);
        if (mine !== request) return;
        forget();
        picture = URL.createObjectURL(new Blob([data.svg], { type: "image/svg+xml" }));
        target.innerHTML = html`<img src="${picture}" alt="${data.title} du profil en long">`;
      } catch (error) {
        if (mine === request) fail(target, error);
      }
    }

    async function open(name) {
      const file = files.find((f) => f.name === name);
      request += 1;
      const mine = request;
      forget();
      box.querySelectorAll(".file").forEach((card) => {
        card.classList.toggle("current", card.dataset.name === name);
        card.querySelector("button")?.setAttribute("aria-pressed", card.dataset.name === name);
      });
      box.querySelector("#preview-title").textContent = file.label;
      box.querySelector(".file-name").textContent = file.name;
      Object.assign(box.querySelector("#preview a"), { href: file.url, download: file.name });
      if (file.kind === "drawing") {
        body.innerHTML = html`
          <p class="hint">${d.n_sheets} planche${d.n_sheets > 1 ? "s" : ""} A3, une présentation AutoCAD par planche. Couleurs plus foncées que dans le DXF.</p>
          <div class="sheet-list" role="group" aria-label="Planches">${Array.from({ length: d.n_sheets }, (_, i) => html`
            <button type="button" data-sheet="${i + 1}" aria-label="Planche ${i + 1}">${String(i + 1).padStart(2, "0")}</button>`)}</div>
          <div class="drawing-box sheet-box" tabindex="0" role="group" aria-label="Planche, à faire défiler"></div>
          <label class="check-label"><input type="checkbox"> Agrandir la planche</label>`;
        body.querySelector("input").addEventListener("change", (event) => body.querySelector(".drawing-box").classList.toggle("large", event.target.checked));
        sheet(file, 1);
        return;
      }
      if (file.kind === "note") {
        body.innerHTML = noteBody(d);
        body.querySelectorAll("details[data-chapter]").forEach((details) => details.addEventListener("toggle", () => {
          const target = details.querySelector(".chapter");
          if (!details.open || target.childElementCount) return;
          target.innerHTML = html`<ol class="note-steps">${d.note.chapters.find((c) => c.number === Number(details.dataset.chapter)).steps.map(noteStep)}</ol>`;
        }));
        return;
      }
      if (file.kind === "figure") {
        body.innerHTML = html`<div class="drawing-box sheet-box"><img src="${file.url}" alt="Profil piézométrique de la note de calcul"></div>`;
        return;
      }
      wait(body);
      try {
        const data = await getPreview(file.preview);
        if (mine === request) body.innerHTML = data.type === "sheet" ? sheetBody(data, "fr") : textBody(data);
      } catch (error) {
        if (mine === request) fail(body, error);
      }
    }

    box.addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (button?.dataset.open) open(button.dataset.open);
      else if (button?.dataset.sheet) sheet(files.find((f) => f.kind === "drawing"), Number(button.dataset.sheet));
    });
    if (files.length) open(files[0].name);
    return () => {
      request += 1;
      forget();
    };
  },
});
