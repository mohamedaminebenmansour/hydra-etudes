// Screen of a module whose own view is not built yet: grey state, and its checks when it has some.

import { STATUS, duration, html } from "../format.js";
import { state } from "../state.js";
import { checksTable, orderedRows } from "./checks.js";

export function mount(main, route) {
  const modules = state.study.modules.filter((m) => route.modules.includes(m.id));
  const rows = orderedRows().filter((r) => route.modules.includes(r.module));
  main.innerHTML = html`
    <h1 tabindex="-1">${route.name}</h1>
    <div class="card empty">
      <p><strong>Vue en cours de construction.</strong></p>
      <p>${modules.length
        ? "Le moteur a déjà calculé cette partie. Ses dessins et animations arrivent dans une prochaine étape."
        : "Cet écran arrive dans une prochaine étape."}</p>
      ${modules.map((m) => html`<p>${m.name} : ${m.status === "ok" ? "calculé" : STATUS[m.status]}, ${duration(m.run_time_ms)}</p>`)}
    </div>
    ${rows.length ? html`<h2>Vérifications de ce module</h2><div class="card table-box"></div>` : ""}`;
  if (rows.length) checksTable(main.querySelector(".table-box"), () => rows);
}
