// Shell: pipeline stepper, top bar, hash router.

import { getForm } from "./api.js";
import { STATUS, duration, html, number } from "./format.js";
import { initInspector } from "./inspector.js";
import { onStudy, state } from "./state.js";
import * as checks from "./views/checks.js";
import * as deliverables from "./views/deliverables.js";
import * as epanet from "./views/epanet.js";
import * as foundation from "./views/foundation.js";
import * as geometry from "./views/geometry.js";
import * as hydraulics from "./views/hydraulics.js";
import * as loads from "./views/loads.js";
import * as moduleView from "./views/module.js";
import * as overview from "./views/overview.js";
import { initPresentation, start } from "./views/presentation.js";
import * as project from "./views/project.js";
import * as rc from "./views/rc.js";
import * as structure from "./views/structure.js";
import * as validation from "./views/validation.js";

// steps of the sidebar; `modules` = engine modules summed up by the status dot
const ROUTES = [
  { path: "projet", name: "Projet", view: project },
  { path: "ensemble", name: "Vue d'ensemble", view: overview },
  { path: "hydraulique", name: "Hydraulique", view: hydraulics, modules: ["M1"] },
  { path: "epanet", name: "EPANET", view: epanet, modules: ["M1b"] },
  { path: "geometrie", name: "Géométrie", view: geometry, modules: ["M2"] },
  { path: "charges", name: "Charges", view: loads, modules: ["M3"] },
  { path: "structure", name: "Structure", view: structure, modules: ["M4"] },
  { path: "ferraillage", name: "Ferraillage", view: rc, modules: ["M5"] },
  { path: "fondation", name: "Fondation", view: foundation, modules: ["M6"] },
  { path: "verifications", name: "Vérifications", view: checks, modules: "all" },
  { path: "livrables", name: "Livrables", view: deliverables, modules: ["M7", "M8", "M9"] },
  { path: "validation", name: "Validation", view: validation, modules: [] },
];

const $ = (id) => document.getElementById(id);
const main = $("view");
let leave = null; // cleanup of the current view
let current = null;

function stepStatus(route) {
  const { study } = state;
  if (!study) return { status: "pending", count: "" };
  if (route.path === "projet") return { status: "ok", label: "Étude calculée", count: "" };
  if (route.path === "validation") {
    const v = study.validation;
    if (!v) return { status: "pending", label: "Pas encore lancée", count: "" };
    return { status: v.ok ? "ok" : "error", count: "" };
  }
  if (!route.modules) return null;
  const rows = study.modules.filter((m) => route.modules === "all" || route.modules.includes(m.id));
  const order = ["error", "warning", "not_implemented", "ok"];
  const status = order.find((s) => rows.some((m) => m.status === s)) ?? "ok";
  const ok = rows.reduce((n, m) => n + m.checks_ok, 0);
  const total = rows.reduce((n, m) => n + m.checks_ok + m.checks_ko, 0);
  return { status, count: total ? `${ok}/${total}` : "" };
}

function drawStepper() {
  $("stepper").innerHTML = html`${ROUTES.map((route) => {
    const s = stepStatus(route);
    return html`
      <li><a href="#/${route.path}" ${route === current ? html`aria-current="page"` : ""}>
        <span class="dot ${s?.status ?? "none"}"></span>
        <span>${route.name}</span>
        ${s ? html`<span class="visually-hidden">, ${s.label ?? STATUS[s.status]}</span>` : ""}
        ${s?.count ? html`<span class="count" title="Vérifications conformes / total">${s.count}</span>` : ""}
      </a></li>`;
  })}`;
}

function drawTopBar() {
  const meta = state.study?.meta;
  $("project-name").textContent = meta?.project.project_name ?? "Aucune étude calculée";
  $("run-time").textContent = meta ? `Calculée en ${duration(meta.run_time_s * 1e3)}` : "";
  $("run-time").title = meta ? `${number(state.study.trace.length)} étapes de calcul` : "";
}

function navigate() {
  const path = location.hash.replace(/^#\//, "");
  const route = ROUTES.find((r) => r.path === path) ?? ROUTES[0];
  const changed = current !== null && current !== route;
  leave?.();
  leave = null;
  current = route;
  document.title = `${route.name} – Hydra Studio`;
  drawStepper();
  main.className = `view-${route.path}`;
  if (route.view !== project && !state.study) {
    main.innerHTML = html`
      <h1 tabindex="-1">${route.name}</h1>
      <div class="card empty">
        <p>Aucune étude n'est calculée pour le moment.</p>
        <p><a class="button primary" href="#/projet">Ouvrir le projet</a></p>
      </div>`;
  } else {
    const missing = Array.isArray(route.modules)
      && state.study?.modules.some((m) => route.modules.includes(m.id) && m.status === "not_implemented");
    try {
      leave = (missing ? moduleView : route.view).mount(main, route) ?? null;
    } catch (error) { // the other views still work
      console.error(error);
      main.innerHTML = html`<h1 tabindex="-1">${route.name}</h1><div class="errors" role="alert">
        <p>Cette vue n'a pas pu s'afficher. Les autres vues restent disponibles.</p><p class="mono">${String(error)}</p></div>`;
    }
  }
  if (changed) { // keyboard and screen reader users start at the top of the new view
    window.scrollTo(0, 0);
    main.querySelector("h1")?.focus({ preventScroll: true });
  }
}

/** Draw a view now, without waiting for the hashchange event. */
function open(path) {
  if (current.path === path) return;
  location.hash = `#/${path}`;
  navigate();
}

$("run").addEventListener("click", () => {
  open("projet"); // the form must exist before it is read
  project.submit();
});
$("present").addEventListener("click", start);
initPresentation(open);

initInspector();
onStudy(() => {
  drawTopBar();
  drawStepper();
});

try {
  state.form = await getForm();
  state.draft = { ...state.form.project };
  addEventListener("hashchange", () => {
    if (location.hash !== `#/${current.path}`) navigate();
  });
  drawTopBar();
  navigate();
  $("run").disabled = false;
  $("present").disabled = false;
} catch (error) {
  main.innerHTML = html`<h1>Hydra Studio</h1><div class="errors" role="alert">
    ${(error.messages ?? [String(error)]).map((m) => html`<p>${m}</p>`)}</div>`;
}
