// Profil en long, view « Importer » (spec_M14 §3): drop a drawing (PDF, DXF, DWG, CSV, XLSX), progress per sheet, profiles
// found, the table read with every cell green (confirmed) / blue (repaired) / red (to review), the crop of the drawing
// where a cell was read, a correction field (origin « user », kept in history), a small plot, and « Valider la lecture »,
// enabled only when no red cell remains. Nothing is read or calculated here: the server reads the file.

import { profilGet, profilPost } from "../api.js";
import { html, number } from "../format.js";
import { readPlot } from "../viz/plplots.js";
import { T, errorsBlock, fill, pl, profilView, setProfil } from "./plstudy.js";

const toB64 = (buffer) => {
  let s = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
};

const view = { profile: 0, cell: null, warning: "" }; // what is shown, kept while the view is redrawn
const MARK = { confirmed: "✓", repaired: "⟳", review: "!" };

function cellText(c) {
  if (typeof c.value === "number") return number(c.value, 2);
  return c.raw ? c.raw : "?";
}

function progressBlock(I, job) {
  if (job.state !== "reading") return "";
  const total = job.pages;
  const pages = Array.from({ length: total }, (_, i) => i + 1);
  return html`<div class="card pl-job" role="status">
    <p><strong>${fill(I.reading, { name: job.name })}</strong></p>
    ${total ? html`<progress max="${total}" value="${job.page}"></progress>
      <ul class="pl-pages">${pages.map((p) => html`<li class="${p < job.page ? "done" : p === job.page ? "now" : ""}">${
        p < job.page ? I.page_done : p === job.page ? I.page_now : I.page_wait} <span class="hint">${fill(I.page, { n: p })}</span></li>`)}</ul>`
      : html`<progress></progress><p class="hint">${I.reading_hint}</p>`}</div>`;
}

function profileHead(I, p) {
  const kind = p.kind === "refoulement" ? I.kind_refoulement : p.kind === "gravity" ? I.kind_gravity : I.kind_unknown;
  return html`<dl class="pl-facts">
    <div><dt>${I.reader}</dt><dd>${I.readers[p.reader] ?? p.reader}</dd></div>
    <div><dt>${I.type}</dt><dd>${kind}</dd></div>
    <div><dt>${I.de}</dt><dd>${p.title.DE_mm ? number(p.title.DE_mm) : "–"}</dd></div>
    <div><dt>${I.pn}</dt><dd>${p.title.PN_bar ? number(p.title.PN_bar) : "–"}</dd></div>
    <div><dt>${I.points}</dt><dd>${p.points.length}</dd></div>
    <div><dt>${I.sheets}</dt><dd>${p.sheets.length || 1}</dd></div></dl>
    <p class="pl-counts"><span class="badge ok">${fill(I.n_confirmed, { n: p.counts.confirmed })}</span>
      <span class="badge engine">${fill(I.n_repaired, { n: p.counts.repaired })}</span>
      <span class="badge error">${fill(I.n_review, { n: p.counts.review })}</span></p>
    ${p.flags.map((f) => html`<p class="hint">${f}</p>`)}`;
}

function cellTable(I, p) {
  const fields = pl.data.meta.fields;
  return html`<div class="table-box pl-table-box"><table class="aep-table pl-table">
    <thead><tr><th scope="col">${I.col_point}</th>${fields.map((f) => html`<th scope="col" class="num">${I.fields[f]}</th>`)}</tr></thead>
    <tbody>${p.points.map((pt) => html`<tr><th scope="row">${pt.name}</th>${fields.map((f) => {
      const c = pt.cells[f];
      const sel = view.cell && view.cell.i === pt.i && view.cell.f === f;
      return html`<td class="num"><button type="button" class="pl-cell c-${c.status} ${sel ? "selected" : ""}" data-i="${pt.i}" data-f="${f}"
        aria-pressed="${sel}" title="${I.status[c.status]}${c.note ? ` — ${c.note}` : ""}"><span class="mark" aria-hidden="true">${c.origin === "user" ? "✎" : MARK[c.status]}</span>
        <span class="visually-hidden">${I.status[c.status]} : </span>${cellText(c)}</button></td>`;
    })}</tr>`)}</tbody></table></div>`;
}

function cellPanel(I, d, p, box, onChange) {
  const c = view.cell;
  if (!c) {
    box.innerHTML = html`<p class="hint">${I.cell_hint}</p>`;
    return;
  }
  const pt = p.points[c.i];
  const cell = pt.cells[c.f];
  const mine = d.history.filter((h) => h.profile === p.name && h.index === c.i && h.field === c.f);
  box.innerHTML = html`<h3>${fill(I.cell_title, { point: pt.name, field: I.fields[c.f] })}
      <span class="badge ${cell.status === "confirmed" ? "ok" : cell.status === "review" ? "error" : "engine"}">${I.status[cell.status]}</span></h3>
    <div class="pl-cell-grid">
      <figure class="pl-crop-box">${cell.crop ? html`<img class="pl-crop" alt="${fill(I.crop_alt, { point: pt.name, field: I.fields[c.f] })}"
          src="/api/profil/crop?profile=${encodeURIComponent(p.name)}&point=${pt.i}&field=${c.f}&r=${d.revision}">
          <figcaption class="hint">${I.crop_caption}</figcaption>` : html`<p class="hint">${p.reader === "table" ? I.crop_table : I.crop_none}</p>`}</figure>
      <div><dl class="pl-facts">
        <div><dt>${I.raw}</dt><dd class="mono">${cell.raw ?? "–"}</dd></div>
        <div><dt>${I.value}</dt><dd class="mono">${typeof cell.value === "number" ? number(cell.value, 2) : "–"}</dd></div>
        <div><dt>${I.confidence}</dt><dd>${number(cell.confidence, 2)}</dd></div>
        <div><dt>${I.origin}</dt><dd>${cell.origin === "user" ? I.origin_user : I.origin_read}</dd></div></dl>
        ${cell.note ? html`<p class="hint">${cell.note}</p>` : ""}
        <form class="pl-correct"><label>${I.correct_label}
          <input name="value" inputmode="decimal" autocomplete="off" placeholder="${I.correct_placeholder}" value="${typeof cell.value === "number" ? cell.value : ""}"></label>
          <button type="submit" class="primary">${I.correct_btn}</button>
          <span class="hint">${I.correct_hint}</span></form>
        <p class="pl-correct-msg" role="status"></p>
        ${mine.length ? html`<h4>${I.history}</h4><ol class="pl-history">${mine.map((h) => html`<li>${fill(I.history_line, {
          n: h.n, before: h.before_raw ?? "?", after: number(h.after, 2) })}</li>`)}</ol>` : ""}</div></div>`;
  const img = box.querySelector(".pl-crop");
  img?.addEventListener("error", () => {
    img.closest("figure").innerHTML = html`<p class="hint">${I.crop_failed}</p>`;
  });
  box.querySelector(".pl-correct").addEventListener("submit", async (event) => {
    event.preventDefault();
    const msg = box.querySelector(".pl-correct-msg");
    const value = new FormData(event.target).get("value");
    try {
      const out = await profilPost("/correct", { profile: p.name, point: pt.i, field: c.f, value });
      view.warning = out.warning ?? "";
      setProfil(out);
      onChange();
    } catch (error) {
      msg.innerHTML = errorsBlock(error);
    }
  });
}

function validateBlock(I, d, box, onChange) {
  const n = d.review_total;
  box.innerHTML = html`<p><button type="button" class="primary pl-validate" ${n || d.validated ? html`disabled` : ""}>${I.validate}</button>
    ${d.validated ? html`<span class="badge ok">${I.validated}</span> <a class="button" href="#/profil-donnees">${I.next}</a>`
      : n ? html`<span class="hint">${fill(I.validate_blocked, { n })}</span>` : html`<span class="hint">${I.validate_ready}</span>`}</p>
    <p class="pl-validate-msg" role="status"></p>`;
  box.querySelector(".pl-validate").addEventListener("click", async (event) => {
    event.target.disabled = true;
    try {
      setProfil(await profilPost("/validate", {}));
      onChange();
    } catch (error) {
      box.querySelector(".pl-validate-msg").innerHTML = errorsBlock(error);
      event.target.disabled = false;
    }
  });
}

async function drawImport(body, d, redraw, alive) {
  const I = T().import;
  let timer = null;
  const poll = () => {
    timer = setTimeout(async () => {
      if (!alive()) return;
      try {
        setProfil(await profilGet());
        redraw();
      } catch (error) {
        body.innerHTML = errorsBlock(error);
      }
    }, 500);
  };
  const send = async (call) => {
    try {
      view.profile = 0;
      view.cell = null;
      setProfil(await call());
      redraw();
    } catch (error) {
      body.querySelector(".pl-upload-msg").innerHTML = errorsBlock(error);
    }
  };
  const upload = (file) => {
    if (file.size > d.meta.max_upload_bytes) {
      body.querySelector(".pl-upload-msg").innerHTML = errorsBlock({ messages: [fill(I.too_big, { mb: Math.floor(d.meta.max_upload_bytes / 1e6) })] });
      return;
    }
    file.arrayBuffer().then((buffer) => send(() => profilPost("/upload", { name: file.name, content_b64: toB64(buffer) })));
  };
  const profiles = d.profiles;
  const p = profiles[Math.min(view.profile, Math.max(profiles.length - 1, 0))];
  body.innerHTML = html`<div class="card pl-drop" tabindex="0" role="button" aria-label="${I.drop_title}">
      <p><strong>${I.drop_title}</strong></p><p class="hint">${fill(I.drop_hint, { formats: d.meta.suffixes.join(", ") })}</p>
      <p><button type="button" class="primary pl-choose">${I.choose}</button>
        <button type="button" class="ghost pl-demo">${I.demo}</button></p>
      <input type="file" class="pl-file" hidden accept="${d.meta.suffixes.join(",")}">
      <div class="pl-upload-msg" role="status"></div></div>
    ${d.ocr.ok ? "" : html`<details class="pl-ocr"><summary class="hint">${I.ocr_summary}</summary><p class="hint">${d.ocr.message}</p></details>`}
    ${progressBlock(I, d.job)}
    ${d.job.state === "error" ? html`<div class="pl-job-error">${d.job.install ? html`<h2>${I.ocr_missing_title}</h2>` : ""}${errorsBlock({ messages: d.job.messages })}</div>` : ""}
    ${p ? html`<h2 class="section">${fill(I.found, { n: profiles.length, name: d.source })}</h2>
      <p class="pl-tabs" role="tablist">${profiles.map((q, i) => html`<button type="button" role="tab" aria-selected="${q === p}" class="pl-tab" data-tab="${i}">
        ${q.name} <span class="hint">${fill(I.tab_info, { points: q.points.length })}</span>
        ${q.counts.review ? html`<span class="badge error">${q.counts.review}</span>` : html`<span class="badge ok">✓</span>`}</button>`)}</p>
      ${profileHead(I, p)}
      <p class="pl-key-line"><span class="pl-cell c-confirmed"><span class="mark">✓</span>${I.status.confirmed}</span>
        <span class="pl-cell c-repaired"><span class="mark">⟳</span>${I.status.repaired}</span>
        <span class="pl-cell c-review"><span class="mark">!</span>${I.status.review}</span>
        <span class="pl-cell c-confirmed user"><span class="mark">✎</span>${I.origin_user}</span></p>
      ${view.warning ? html`<p class="verdict warning" role="status">${view.warning}</p>` : ""}
      <div class="pl-two"><div>${cellTable(I, p)}</div>
        <div><section class="card pl-cellpanel" aria-live="polite"></section><section class="card pl-plotbox"><h3>${I.plot_title}</h3><div class="pl-plot-box"></div></section></div></div>
      <div class="pl-validate-box"></div>` : ""}`;
  const file = body.querySelector(".pl-file");
  body.querySelector(".pl-choose").addEventListener("click", () => file.click());
  body.querySelector(".pl-demo").addEventListener("click", () => send(() => profilPost("/demo", {})));
  file.addEventListener("change", () => { if (file.files[0]) upload(file.files[0]); });
  const drop = body.querySelector(".pl-drop");
  drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    drop.classList.remove("over");
    if (event.dataTransfer.files[0]) upload(event.dataTransfer.files[0]);
  });
  drop.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); file.click(); } });
  if (d.job.state === "reading") {
    poll();
    return () => clearTimeout(timer);
  }
  if (!p) return null;
  body.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
    view.profile = Number(b.dataset.tab);
    view.cell = null;
    view.warning = "";
    redraw();
  }));
  const panel = body.querySelector(".pl-cellpanel");
  const again = () => { view.cell = view.cell && { ...view.cell }; redraw(); };
  cellPanel(I, d, p, panel, again);
  body.querySelector(".pl-table").addEventListener("click", (event) => {
    const b = event.target.closest("[data-i]");
    if (!b) return;
    body.querySelectorAll(".pl-cell.selected").forEach((x) => { x.classList.remove("selected"); x.setAttribute("aria-pressed", "false"); });
    b.classList.add("selected");
    b.setAttribute("aria-pressed", "true");
    view.cell = { i: Number(b.dataset.i), f: b.dataset.f };
    view.warning = "";
    cellPanel(I, d, p, panel, again);
  });
  const flag = p.points.filter((pt) => Object.values(pt.cells).some((c) => c.status === "review")).map((pt) => pt.i);
  readPlot(body.querySelector(".pl-plot-box"), p.plot, { flag, labels: I.plot });
  validateBlock(I, d, body.querySelector(".pl-validate-box"), () => { view.warning = ""; redraw(); });
  return null;
}

export const importer = profilView("importer", drawImport);
