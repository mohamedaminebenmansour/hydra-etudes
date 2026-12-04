// Livrables: the files of the study, with download and preview (spec_studio 5.10).

import { getPreview } from "../api.js";
import { html, number } from "../format.js";
import { state } from "../state.js";
import { convergenceNote, kpiCard, verdict } from "./parts.js";

// what each file contains; the labels and names come from the engine
const CONTENT = {
  note: "Tous les chapitres de l'étude, avec chaque étape de calcul.",
  quantities: "Volumes de béton et masses d'acier, par élément.",
  drawing: "Coupe verticale et vue en plan, à ouvrir dans un logiciel de dessin.",
  M1b_inp: "Réseau du village de démonstration, à ouvrir dans EPANET.",
  epanet: "Pressions, vitesses et niveaux de la cuve.",
  structure: "Combinaisons, efforts, sol, aciers et vérifications.",
  trace: "Toutes les étapes de calcul, lisibles par un programme.",
  results: "Tous les résultats, lisibles par un programme.",
};
const ORDER = Object.keys(CONTENT);

export const size = (bytes) => `${number(Math.max(1, Math.round(bytes / 1024)))} Ko`;
const english = html`<p class="hint">Ce fichier est rédigé en anglais pour le moment.</p>`;

const kpis = ({ cost, files }) => [
  { label: "Béton", value: number(cost.concrete_m3, 1), unit: "m³", step: "M8.COST.concrete", input: "V_c", detail: "Cuve, fût et radier" },
  { label: "Acier", value: number(cost.steel_kg, 0), unit: "kg", step: "M8.COST.steel", input: "M_s", detail: "Cuve, fût et radier" },
  { label: "Coût du béton et de l'acier", value: number(cost.cost_total, 0), unit: cost.currency, step: "M8.COST.total",
    detail: "Prix DEMO, à confirmer" },
  { label: "Étapes dans la note", value: number(state.study.trace.length), unit: "", detail: `${files.length} fichiers à télécharger` },
];

const fileCard = (f) => html`
  <li class="card file" data-kind="${f.kind}">
    <h3>${f.label}</h3>
    <p class="hint">${CONTENT[f.kind] ?? ""}</p>
    <div class="file-tools">
      <button type="button" data-open="${f.kind}" aria-controls="preview" aria-label="Aperçu : ${f.label}">Aperçu</button>
      <a class="button" href="${f.url}" download="${f.name}" aria-label="Télécharger : ${f.label}">Télécharger</a>
      <span class="hint">${size(f.size)}</span>
    </div>
  </li>`;

/* Previews ------------------------------------------------------------------------------------ */

const isNumber = (cell) => typeof cell?.value === "number";

export function sheetBody({ sheet, sheets, rows }, lang = "en") {
  const [head, ...body] = rows;
  const numeric = head.map((_, i) => body.some((row) => isNumber(row[i])));
  const cell = (c, i) => html`<td class="${numeric[i] ? "num mono" : ""} ${c.formula ? "computed" : ""}"
    ${c.formula ? html`title="Formule Excel : ${c.formula}"` : ""}>${c.value === null ? "" : number(c.value)}</td>`;
  return html`
    ${lang === "en" ? english : ""}
    <p class="hint">Première feuille : <strong>${sheet}</strong>. ${sheets.length > 1
      ? `Le fichier contient aussi : ${sheets.slice(1).join(", ")}.` : ""}
      Les cellules soulignées sont des formules dans Excel.</p>
    <div class="table-box"><table lang="${lang}">
      <thead><tr>${head.map((c, i) => html`<th scope="col" class="${numeric[i] ? "num" : ""}">${c.value}</th>`)}</tr></thead>
      <tbody>${body.map((row) => html`<tr>${row.map(cell)}</tr>`)}</tbody></table></div>`;
}

export const textBody = ({ text, shown, lines }) => html`
  <p class="hint">${shown < lines ? `${number(shown)} premières lignes sur ${number(lines)}.` : `${number(lines)} lignes.`}</p>
  <pre class="text-file" tabindex="0" aria-label="Contenu du fichier">${text}</pre>`;

const noteStep = (s) => {
  const step = state.steps.get(s.id);
  return html`
    <li>
      <button type="button" class="link" data-step-id="${s.id}">${s.id}</button> <strong lang="en">${step.title}</strong>
      ${step.formula && step.formula !== s.result ? html`<code>${step.formula}</code>` : ""}
      <code>${s.result}</code>
      <p class="hint" lang="en">Ref.: ${step.reference}</p>
      ${s.check ? html`<p class="note-check ${step.check.ok ? "ok" : "error"}" lang="en">${s.check}</p>` : ""}
      ${step.note ? html`<p class="hint" lang="en">Note: ${step.note}</p>` : ""}
    </li>`;
};

const chapterBody = (chapter) => html`${chapter.sections.map((s) => html`
  <h4 lang="en">${s.number} ${s.title}</h4><ol class="note-steps">${s.steps.map(noteStep)}</ol>`)}`;

function noteBody(note) {
  const { meta } = state.study;
  const count = (chapter) => chapter.sections.reduce((n, s) => n + s.steps.length, 0);
  return html`
    ${english}
    <p class="hint">Aperçu écrit depuis la trace : mêmes chapitres et mêmes étapes que le fichier Word. Les tableaux et les figures
      sont dans le fichier Word. Cliquez sur un numéro d'étape pour voir le calcul.</p>
    <article class="note-page">
      <header>
        <p class="note-title">${note.title}</p>
        <p lang="en">${note.subtitle}</p>
        <p><strong>${meta.project.project_name}</strong></p>
        <p class="hint">${meta.date} · révision ${note.revision} · ${meta.code_system}</p>
        <p class="note-warning">${meta.watermark}</p>
      </header>
      ${note.chapters.slice(1).map((c) => html`
        <details data-chapter="${c.number}"><summary><span lang="en">${c.number} ${c.title}</span>
          <span class="hint">${count(c) ? `${number(count(c))} étapes` : "texte et tableaux, dans le fichier Word"}</span></summary>
          <div class="chapter"></div></details>`)}
    </article>`;
}

/** A chapter may have hundreds of steps: written when it is opened. */
function linkNote(box, note) {
  box.querySelectorAll("details[data-chapter]").forEach((details) => {
    details.addEventListener("toggle", () => {
      const target = details.querySelector(".chapter");
      if (!details.open || target.childElementCount) return;
      const chapter = note.chapters.find((c) => c.number === Number(details.dataset.chapter));
      target.innerHTML = chapter.sections.length ? chapterBody(chapter)
        : html`<p class="hint">Ce chapitre n'a pas d'étape de calcul. Ouvrez le fichier Word pour le lire.</p>`;
    });
  });
  box.querySelector('details[data-chapter="3"]').open = true;
}

/* View ---------------------------------------------------------------------------------------- */

export function mount(main) {
  const { study } = state;
  const files = ORDER.map((kind) => study.files.find((f) => f.kind === kind)).filter(Boolean);
  main.innerHTML = html`
    <h1 tabindex="-1">Livrables</h1>
    <p class="lead">Les fichiers de l'étude « ${study.meta.project.project_name} », écrits par le moteur. Prototype : aucun de ces
      documents ne doit servir à construire.</p>
    ${study.meta.checks_ko ? verdict(study.meta.checks_ok, study.meta.checks_ko) : ""}
    ${convergenceNote()}
    <ul class="kpis four">${kpis(study).map(kpiCard)}</ul>
    <div class="files-grid">
      <ul class="files">${files.map(fileCard)}</ul>
      <section class="card" id="preview" aria-labelledby="preview-title">
        <div class="title-row"><h2 id="preview-title"></h2><a class="button" download>Télécharger</a></div>
        <p class="file-name mono"></p>
        <div class="preview-body"></div>
      </section>
    </div>`;
  const body = main.querySelector(".preview-body");
  let opened = null; // file of the last click: a slow answer for another file is ignored
  let picture = null;
  const forget = () => {
    if (picture) URL.revokeObjectURL(picture);
    picture = null;
  };

  function draw(file, data) {
    if (data.type === "drawing") {
      picture = URL.createObjectURL(new Blob([data.svg], { type: "image/svg+xml" }));
      body.innerHTML = html`
        <p class="hint">Dessin du fichier DXF, affiché avec des couleurs plus foncées. Armatures schématiques. Textes en anglais.</p>
        <div class="drawing-box" tabindex="0" role="group" aria-label="Plan, à faire défiler">
          <img src="${picture}" alt="Coupe verticale du château d'eau avec ses cotes, et vue en plan du radier"></div>
        <label class="check-label"><input type="checkbox"> Agrandir le plan</label>`;
      body.querySelector("input").addEventListener("change", (event) => {
        body.querySelector(".drawing-box").classList.toggle("large", event.target.checked);
      });
    } else body.innerHTML = data.type === "sheet" ? sheetBody(data) : textBody(data);
  }

  async function open(kind) {
    const file = files.find((f) => f.kind === kind);
    opened = file;
    forget();
    main.querySelectorAll(".file").forEach((card) => {
      const current = card.dataset.kind === kind;
      card.classList.toggle("current", current);
      card.querySelector("button").setAttribute("aria-pressed", current);
    });
    main.querySelector("#preview-title").textContent = file.label;
    main.querySelector(".file-name").textContent = file.name;
    Object.assign(main.querySelector("#preview a"), { href: file.url, download: file.name });
    if (kind === "note") {
      body.innerHTML = noteBody(study.note);
      linkNote(body, study.note);
      return;
    }
    body.innerHTML = `<p class="hint loading" role="status">Préparation de l'aperçu…</p>`;
    try {
      const data = await getPreview(file.preview);
      if (opened === file) draw(file, data);
    } catch (error) {
      if (!error.messages) throw error;
      if (opened === file) {
        body.innerHTML = html`<div class="errors" role="alert">${error.messages.map((m) => html`<p>${m}</p>`)}</div>`;
      }
    }
  }

  main.querySelector(".files").addEventListener("click", (event) => {
    const kind = event.target.closest("[data-open]")?.dataset.open;
    if (kind) open(kind);
  });
  open(files[0].kind);
  return () => {
    opened = null;
    forget();
  };
}
