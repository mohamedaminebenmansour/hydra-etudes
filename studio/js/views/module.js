// Screen of a module that the engine did not calculate: grey state, and its checks when it has some.

import { STATUS, html } from "../format.js";
import { state } from "../state.js";
import { checksTable, orderedRows } from "./checks.js";

export function mount(main, route) {
  const modules = state.study.modules.filter((m) => route.modules.includes(m.id));
  const rows = orderedRows().filter((r) => route.modules.includes(r.module));
  main.innerHTML = html`
    <h1 tabindex="-1">${route.name}</h1>
    <div class="card empty">
      <p><strong>Module en cours.</strong></p>
      <p>Le moteur ne donne pas encore tous les résultats de cette partie.</p>
      ${modules.map((m) => html`<p>${m.name} : ${STATUS[m.status]}</p>`)}
    </div>
    ${rows.length ? html`<h2>Vérifications de ce module</h2><div class="card table-box"></div>` : ""}`;
  if (rows.length) checksTable(main.querySelector(".table-box"), () => rows);
}
