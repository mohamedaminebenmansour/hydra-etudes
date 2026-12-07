// Nouveau réservoir, Livrables (spec_M12 §0 steps 10-11): the files of outputs/nouveau-reservoir-<name>/ with
// download and preview (GET /api/reservoir/<name>/preview/<file>: previews.py for Excel, DXF, JSON, CSV; the text of
// the Word files). Same pieces as the Livrables of the tank (deliverables.js).

import { getPreview } from "../api.js";
import { html } from "../format.js";
import { sheetBody, size, textBody } from "./deliverables.js";
import { footer, reservoirView } from "./nrstudy.js";

const docxBody = (T, data) => html`<p class="hint">${T.docx_hint}</p>
  <article class="note-page nr-docx">${data.blocks.map((b) => (b.kind === "heading"
    ? html`<p class="nr-h${Math.min(b.level, 3)}"><strong>${b.text}</strong></p>`
    : b.kind === "table" ? html`<div class="table-box"><table class="aep-table"><tbody>${b.rows.map((r) => html`<tr>${r.map((c) => html`<td>${c}</td>`)}</tr>`)}</tbody></table></div>`
      : html`<p>${b.text}</p>`))}</article>`;

function draw(body, d, T) {
  const { files } = d;
  body.innerHTML = html`
    <div class="files-grid">
      <ul class="files">${files.map((f) => html`<li class="card file" data-name="${f.name}">
        <h3>${f.label}</h3><p class="hint">${f.content}</p>
        <div class="file-tools">
          ${f.preview ? html`<button type="button" data-open="${f.name}" aria-controls="preview" aria-label="${T.preview} : ${f.label}">${T.preview}</button>` : ""}
          <a class="button" href="${f.url}" download="${f.name}" aria-label="${T.download} : ${f.label}">${T.download}</a>
          <span class="hint">${size(f.size)}</span></div></li>`)}</ul>
      <section class="card" id="preview" aria-labelledby="preview-title">
        <div class="title-row"><h2 id="preview-title"></h2><a class="button" download>${T.download}</a></div>
        <p class="file-name mono"></p><div class="preview-body"></div></section>
    </div>
    ${footer(d)}`;
  const target = body.querySelector(".preview-body");
  let request = 0;
  let picture = null;
  const forget = () => {
    if (picture) URL.revokeObjectURL(picture);
    picture = null;
  };
  async function open(name) {
    const f = files.find((x) => x.name === name);
    request += 1;
    const mine = request;
    forget();
    body.querySelectorAll(".file").forEach((c) => c.classList.toggle("current", c.dataset.name === name));
    body.querySelector("#preview-title").textContent = f.label;
    body.querySelector(".file-name").textContent = f.name;
    Object.assign(body.querySelector("#preview a"), { href: f.url, download: f.name });
    target.innerHTML = `<p class="hint loading" role="status">…</p>`;
    try {
      const data = await getPreview(f.preview);
      if (mine !== request) return;
      if (data.type === "drawing") {
        picture = URL.createObjectURL(new Blob([data.svg], { type: "image/svg+xml" }));
        target.innerHTML = html`<div class="drawing-box sheet-box"><img src="${picture}" alt="${f.label}"></div>`;
      } else if (data.type === "sheet") target.innerHTML = sheetBody(data, "fr");
      else if (data.type === "docx") target.innerHTML = docxBody(T, data);
      else target.innerHTML = textBody(data);
    } catch (error) {
      if (mine !== request) return;
      if (!error.messages) console.error(error);
      target.innerHTML = html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;
    }
  }
  body.addEventListener("click", (event) => {
    const b = event.target.closest("[data-open]");
    if (b) open(b.dataset.open);
  });
  if (files.length) open(files[0].name);
  return () => {
    request += 1;
    forget();
  };
}

export const { mount } = reservoirView("livrables", draw);
