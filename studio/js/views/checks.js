// Vérifications: every check of the study, with sort and filters.

import { badge, criterion, displayUnit, html, number, numberIn } from "../format.js";
import { moduleName, moduleOf, state } from "../state.js";
import { convergenceNote } from "./parts.js";

/** Row of a checked step; "no margin" (limit 0) is the least critical when it passes. */
export const toRow = (step) => {
  const c = step.check;
  const [unit, k] = displayUnit(c.unit, c.lhs, c.rhs);
  return {
    id: step.id,
    module: moduleOf(step.id),
    title: step.title_fr ?? step.title,
    criterion: criterion(c.criterion),
    lhs: c.lhs === null ? null : c.lhs * k,
    rhs: c.rhs === null ? null : c.rhs * k,
    unit,
    margin: c.margin_pct,
    rank: c.margin_pct ?? (c.ok ? Infinity : -Infinity),
    ok: c.ok,
  };
};

export const checkRows = () => state.study.trace.filter((s) => s.check).map(toRow);

const byMargin = (a, b) => a.ok - b.ok || (a.rank < b.rank ? -1 : a.rank > b.rank ? 1 : 0);

/** The `n` checks with the lowest margin. A "governing" check repeats a case: shown once. */
export function critical(n) {
  const seen = new Set();
  return checkRows().sort((a, b) => byMargin(a, b) || a.id.length - b.id.length).filter((r) => {
    const key = [r.module, r.criterion, r.lhs, r.rhs].join("|");
    return !seen.has(key) && seen.add(key);
  }).slice(0, n);
}

export const marginText = (r) => {
  if (r.margin === null) return "–";
  return r.margin > 0 && r.margin < 0.05 ? "< 0,1 %" : `${number(r.margin, 1)} %`;
};

const COLUMNS = [
  { key: "module", label: "Module", sort: (a, b) => a.order - b.order },
  { key: "title", label: "Vérification", sort: (a, b) => a.title.localeCompare(b.title, "fr") },
  { key: "criterion", label: "Critère", sort: (a, b) => a.criterion.localeCompare(b.criterion, "fr") },
  { key: "lhs", label: "Valeur", numeric: true },
  { key: "rhs", label: "Limite", numeric: true },
  { key: "unit", label: "Unité" },
  { key: "margin", label: "Marge", numeric: true, sort: byMargin },
  { key: "ok", label: "État", sort: (a, b) => a.ok - b.ok },
];

const bodyRow = (r) => html`
  <tr data-step-id="${r.id}">
    <td>${moduleName(r.module)}</td>
    <td>${r.title}</td>
    <td class="mono criterion">${r.criterion}</td>
    <td class="num"><button type="button" class="value" data-step-id="${r.id}"
      aria-label="${numberIn(r.lhs, r.unit)} ${r.unit}, voir le calcul">${numberIn(r.lhs, r.unit)}</button></td>
    <td class="num mono">${numberIn(r.rhs, r.unit)}</td>
    <td>${r.unit}</td>
    <td class="num mono">${marginText(r)}</td>
    <td>${badge(r.ok)}</td>
  </tr>`;

/** Table of checks in `box`, sorted by the header buttons. Returns a function that redraws it. */
export function checksTable(box, getRows) {
  let sorted = "margin";
  let direction = 1;
  const draw = () => {
    const compare = COLUMNS.find((c) => c.key === sorted).sort;
    const rows = getRows().sort((a, b) => direction * compare(a, b));
    box.innerHTML = html`
      <table>
        <caption class="visually-hidden">Vérifications de l'étude. Cliquez sur une valeur pour voir le calcul.</caption>
        <thead><tr>${COLUMNS.map((c) => html`
          <th scope="col" class="${c.numeric ? "num" : c.key}"
            ${c.key === sorted ? html`aria-sort="${direction > 0 ? "ascending" : "descending"}"` : ""}>
            ${c.sort ? html`<button type="button" data-sort="${c.key}">${c.label}</button>` : c.label}</th>`)}
        </tr></thead>
        <tbody>${rows.length ? rows.map(bodyRow) : html`
          <tr><td colspan="${COLUMNS.length}">Aucune vérification ne correspond à ces filtres.</td></tr>`}</tbody>
      </table>`;
  };
  box.addEventListener("click", (event) => {
    const key = event.target.closest("[data-sort]")?.dataset.sort;
    if (!key) return;
    direction = key === sorted ? -direction : 1;
    sorted = key;
    draw();
    box.querySelector(`[data-sort="${key}"]`).focus();
  });
  draw();
  return draw;
}

/** Rows with the rank of their module in the pipeline. */
export const orderedRows = () => {
  const order = state.study.modules.map((m) => m.id);
  return checkRows().map((r) => ({ ...r, order: order.indexOf(r.module) }));
};

const fold = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export function mount(main) {
  const all = orderedRows();
  const modules = state.study.modules.filter((m) => m.checks_ok + m.checks_ko);
  const { checks_ok: ok, checks_ko: ko } = state.study.meta;
  main.innerHTML = html`
    <h1 tabindex="-1">Vérifications</h1>
    <p class="lead">${ko ? `${ko} vérifications non conformes sur ${ok + ko}.` : `Les ${ok} vérifications sont conformes.`}
      La marge la plus faible est en premier. Cliquez sur une ligne pour voir le calcul.</p>
    ${convergenceNote()}
    <form class="filters" role="search">
      <div class="field"><label for="c-module">Module</label>
        <select id="c-module"><option value="">Tous</option>
          ${modules.map((m) => html`<option value="${m.id}">${m.name}</option>`)}</select></div>
      <div class="field"><label for="c-state">État</label>
        <select id="c-state"><option value="">Tous</option><option value="ok">Conformes</option>
          <option value="ko">Non conformes</option></select></div>
      <div class="field grow"><label for="c-text">Rechercher</label>
        <input id="c-text" type="search" autocomplete="off"></div>
      <p id="c-count" role="status"></p>
    </form>
    <div class="card table-box"></div>`;
  const $ = (id) => main.querySelector(id);
  const rows = () => {
    const [module, wanted, text] = [$("#c-module").value, $("#c-state").value, fold($("#c-text").value.trim())];
    const out = all.filter((r) => (!module || r.module === module) && (!wanted || r.ok === (wanted === "ok"))
      && fold(`${r.title} ${r.criterion} ${r.id}`).includes(text));
    $("#c-count").textContent = `${out.length} sur ${all.length}`;
    return out;
  };
  const draw = checksTable($(".table-box"), rows);
  const filters = $(".filters");
  filters.addEventListener("input", draw);
  filters.addEventListener("submit", (event) => event.preventDefault());
}
