// Shell: pipeline stepper, top bar, hash router.

import { getForm } from "./api.js";
import { STATUS, duration, html, number } from "./format.js";
import { initInspector } from "./inspector.js";
import { onStudy, setReservoirScope, state } from "./state.js";
import * as aepBelier from "./views/aepbelier.js";
import * as aepBesoins from "./views/aepbesoins.js";
import * as aepCarte from "./views/aepcarte.js";
import * as aepComparaison from "./views/aepcomparaison.js";
import * as aepPompage from "./views/aeppompage.js";
import * as aepQuantites from "./views/aepquantites.js";
import * as aepReservoir from "./views/aepreservoir.js";
import * as aepSchema from "./views/aepschema.js";
import * as checks from "./views/checks.js";
import * as deliverables from "./views/deliverables.js";
import * as epanet from "./views/epanet.js";
import * as foundation from "./views/foundation.js";
import * as geometry from "./views/geometry.js";
import * as hydraulics from "./views/hydraulics.js";
import * as loads from "./views/loads.js";
import * as moduleView from "./views/module.js";
import * as netEquipment from "./views/netequipment.js";
import * as netFiles from "./views/netfiles.js";
import * as netHammer from "./views/nethammer.js";
import * as netHydraulics from "./views/nethydraulics.js";
import * as netMap from "./views/netmap.js";
import * as netProfile from "./views/netprofile.js";
import * as netSynthesis from "./views/netsynthesis.js";
import * as nrBesoin from "./views/nrbesoin.js";
import * as nrComparaison from "./views/nrcomparaison.js";
import * as nrLivrables from "./views/nrlivrables.js";
import * as nrQuestions from "./views/nrquestions.js";
import * as nrRetenue from "./views/nrretenue.js";
import * as cuve3d from "./views/cuve3d.js";
import * as nrRevue from "./views/nrrevue.js";
import * as nrRisques from "./views/nrrisques.js";
import * as nrSensibilite from "./views/nrsensibilite.js";
import * as nrTypes from "./views/nrtypes.js";
import * as nrVariantes from "./views/nrvariantes.js";
import * as overview from "./views/overview.js";
import * as plImport from "./views/plimport.js";
import * as plViews from "./views/plviews.js";
import { initPresentation, start } from "./views/presentation.js";
import * as project from "./views/project.js";
import * as rc from "./views/rc.js";
import * as rcViews from "./views/rcviews.js";
import * as structure from "./views/structure.js";
import * as validation from "./views/validation.js";
import * as workflow from "./views/workflow.js";

// steps of the sidebar; `modules` = engine modules summed up by the status dot. `network` = a view of the pipe
// profiles, independent of the study of the tank: step ids whose checks are summed up (empty: no check).
// `etude` = a view of an AEP study (config/etude_aep.yaml `projects`), independent of the tank too; `study` = step ids
// of the whole study (GET /api/etude/<name>/study) whose checks are summed up (empty: no check), else the network's
// `reservoir` = a view of a new reservoir study (outputs/nouveau-reservoir-<name>/, GET /api/reservoir/<name>/study);
// `checks` = step ids of that study whose checks are summed up (none: no count)
// `carte` = a view of the group « Réseau depuis la carte » (project being edited, held by the server, GET /api/carte)
// `profil` = a view of the group « Profil en long » (drawing being imported, held by the server, GET /api/profil)
// Workflow of a project first (plan phase 2): the home « Projets » and the 8 steps of config/workflow.yaml
// (names set from GET /api/workflow). Every former page stays reachable under « Outils (pages avancées) ».
const WORKFLOW_ROUTES = [
  { path: "projets", name: "Projets", view: workflow.home, wf: "home" },
  ...Object.entries(workflow.steps).map(([id, view]) => ({ path: `p-${id}`, name: id, view, wf: id })),
];
const TOOL_ROUTES = [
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
  { path: "reseau", name: "Synthèse des profils", view: netSynthesis, network: [], group: "Réseau" },
  { path: "profil-en-long", name: "Profil en long", view: netProfile, network: ["M10.PROF."] },
  { path: "adduction", name: "Adduction", title: "Hydraulique adduction", view: netHydraulics, network: ["M10.HYD.", "M10.EPA."] },
  { path: "equipements", name: "Équipements", view: netEquipment, network: [] },
  { path: "coup-de-belier", name: "Coup de bélier", view: netHammer, network: ["M10.WH."] },
  { path: "carte", name: "Carte", view: netMap, network: [] },
  { path: "livrables-reseau", name: "Livrables réseau", view: netFiles, network: [] },
  { path: "etude-chaamba-besoins", name: "Besoins", view: aepBesoins, etude: "chaamba", study: ["M11.DEM.", "M11.PRJ.DEM.", "M11.PRJ.POP."], group: "Étude Chaâmba" },
  { path: "etude-chaamba-reservoir", name: "Réservoir", view: aepReservoir, etude: "chaamba", study: ["M11.RES."] },
  { path: "etude-chaamba-pompage", name: "Pompage", view: aepPompage, etude: "chaamba", study: ["M11.PMP.", "M11.PRJ.POMPE.", "M11.PRJ.SOURCE."] },
  { path: "etude-chaamba-schema", name: "Réseau – Schéma", view: aepSchema, etude: "chaamba" },
  { path: "etude-chaamba-carte", name: "Réseau – Carte", view: aepCarte, etude: "chaamba" },
  { path: "etude-chaamba-belier", name: "Coup de bélier", title: "Coup de bélier du refoulement", view: aepBelier, etude: "chaamba", study: ["M11.WH."] },
  { path: "etude-chaamba-quantites", name: "Quantités", view: aepQuantites, etude: "chaamba", study: ["M11.QTY.", "M11.PRJ.RESEAU."] },
  { path: "etude-chaamba-comparaison", name: "Comparaison avec l'étude", title: "Comparaison avec l'étude réelle", view: aepComparaison, etude: "chaamba", study: [] },
  { path: "nouveau-reservoir-questions", name: "Questions", view: nrQuestions, reservoir: true, group: "Nouveau réservoir" },
  { path: "nouveau-reservoir-besoin", name: "Besoin & niveaux", view: nrBesoin, reservoir: true, checks: ["M12.NEED.", "M1.", "M11.RES."] },
  { path: "nouveau-reservoir-types", name: "Types possibles", view: nrTypes, reservoir: true },
  { path: "nouveau-reservoir-variantes", name: "Variantes", view: nrVariantes, reservoir: true, checks: ["M12.OPT."] },
  { path: "nouveau-reservoir-comparaison", name: "Comparaison", title: "Comparaison des 3 finalistes", view: nrComparaison, reservoir: true },
  { path: "nouveau-reservoir-retenue", name: "Variante retenue", view: nrRetenue, reservoir: true, checks: ["M2.", "M3.", "M4.", "M5.", "M6."] },
  { path: "nouveau-reservoir-sensibilite", name: "Sensibilité", view: nrSensibilite, reservoir: true, checks: ["M12.SENS."] },
  { path: "nouveau-reservoir-risques", name: "Risques & durabilité", view: nrRisques, reservoir: true, checks: ["M12.DUR."] },
  { path: "nouveau-reservoir-revue", name: "Revue ingénieur", view: nrRevue, reservoir: true },
  { path: "nouveau-reservoir-livrables", name: "Livrables", title: "Livrables du nouveau réservoir", view: nrLivrables, reservoir: true },
  { path: "cuve-rectangulaire-3d", name: "Cuve rectangulaire 3D", view: cuve3d, cuve: true, checks: ["M12.RECT.", "M12.CHAMBER.", "M12.LEAK.", "M12.ACCESS."], group: "Réservoir : maquette 3D" },
  { path: "reseau-carte", name: "Carte", title: "Réseau depuis la carte – éditeur", view: rcViews.carte, carte: true, group: "Réseau depuis la carte" },
  { path: "reseau-carte-controles", name: "Contrôles", title: "Contrôles du dessin", view: rcViews.controles, carte: true },
  { path: "reseau-carte-altitudes", name: "Altitudes", view: rcViews.altitudes, carte: true },
  { path: "reseau-carte-demandes", name: "Demandes", view: rcViews.demandes, carte: true },
  { path: "reseau-carte-calcul", name: "Calcul", title: "Calcul du réseau dessiné", view: rcViews.calcul, carte: true },
  { path: "reseau-carte-dimensionnement", name: "Dimensionnement", view: rcViews.dimensionnement, carte: true },
  { path: "reseau-carte-profils", name: "Profils", title: "Profils en long du réseau", view: rcViews.profils, carte: true },
  { path: "reseau-carte-equipements", name: "Équipements & PN", view: rcViews.equipements, carte: true },
  { path: "reseau-carte-quantites", name: "Quantités & coût", view: rcViews.quantites, carte: true },
  { path: "reseau-carte-livrables", name: "Livrables", title: "Livrables du réseau dessiné", view: rcViews.livrables, carte: true },
  { path: "profil-importer", name: "Importer", title: "Importer un profil en long", view: plImport.importer, profil: true, group: "Profil en long" },
  { path: "profil-donnees", name: "Données du projet", view: plViews.donnees, profil: true },
  { path: "profil-profil", name: "Profil", title: "Profil en long : plan et proposition", view: plViews.profil, profil: true },
  { path: "profil-profondeur", name: "Profondeur & pente", title: "Profondeur, pente et ligne optimisée", view: plViews.profondeur, profil: true },
  { path: "profil-pression", name: "Pression & PN", view: plViews.pression, profil: true },
  { path: "profil-belier", name: "Coup de bélier", view: plViews.belier, profil: true },
  { path: "profil-quantites", name: "Quantités & coût", view: plViews.quantites, profil: true },
  { path: "profil-livrables", name: "Livrables", title: "Livrables du profil en long", view: plViews.livrables, profil: true },
];
TOOL_ROUTES.forEach((r) => { r.tool = true; });
const ROUTES = [...WORKFLOW_ROUTES, ...TOOL_ROUTES];

const $ = (id) => document.getElementById(id);
const main = $("view");
let leave = null; // cleanup of the current view
let current = null;

function stepStatus(route) {
  if (route.wf) {
    const st = workflow.wf.data?.steps?.[route.wf];
    return st ? { status: st.status, label: st.text, count: st.count } : null;
  }
  if (route.cuve) {
    const checks = Object.values(state.cuve?.steps ?? {}).filter((s) => s.check && route.checks.some((p) => s.id.startsWith(p)));
    if (!checks.length) return null;
    const ok = checks.filter((s) => s.check.ok).length;
    return { status: ok < checks.length ? "error" : "ok", count: `${ok}/${checks.length}` };
  }
  if (route.carte || route.profil) return null; // the groups « Réseau depuis la carte » and « Profil en long » show their own counts in their views
  if (route.reservoir) {
    const checks = route.checks && state.reservoir
      ? Object.values(state.reservoir.steps).filter((s) => s.check && route.checks.some((p) => s.id.startsWith(p))) : [];
    if (!checks.length) return null;
    const ok = checks.filter((s) => s.check.ok).length;
    return { status: ok < checks.length ? "error" : "ok", count: `${ok}/${checks.length}` };
  }
  if (route.study) {
    const checks = state.etudeStudy?.meta.project === route.etude
      ? Object.values(state.etudeStudy.steps).filter((s) => s.check && route.study.some((p) => s.id.startsWith(p))) : [];
    if (!checks.length) return null;
    const ok = checks.filter((s) => s.check.ok).length;
    return { status: ok < checks.length ? "error" : "ok", count: `${ok}/${checks.length}` };
  }
  if (route.etude) {
    const checks = state.etude?.meta.project === route.etude ? Object.values(state.etude.steps).filter((s) => s.check) : [];
    if (!checks.length) return null;
    const ok = checks.filter((s) => s.check.ok).length;
    return { status: ok < checks.length ? "error" : "ok", count: `${ok}/${checks.length}` };
  }
  if (route.network) {
    const checks = (state.network?.steps ?? []).filter((s) => s.check && route.network.some((p) => s.id.startsWith(p)));
    if (!checks.length) return null;
    const ok = checks.filter((s) => s.check.ok).length;
    return { status: ok < checks.length ? "error" : "ok", count: `${ok}/${checks.length}` };
  }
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

function stepItem(route) {
  const s = stepStatus(route);
  return html`
      ${route.group ? html`<li class="step-group">${route.group}</li>` : ""}
      <li><a href="#/${route.path}" ${route === current ? html`aria-current="page"` : ""}>
        <span class="dot ${s?.status ?? "none"}"></span>
        <span>${route.name}</span>
        ${s ? html`<span class="visually-hidden">, ${s.label ?? STATUS[s.status]}</span>` : ""}
        ${s?.count ? html`<span class="count" title="${s.label ?? ""}">${s.count}</span>` : ""}
      </a></li>`;
}

function drawStepper() {
  const name = workflow.wf.data?.name;
  const tools = ROUTES.filter((r) => r.tool);
  $("stepper").innerHTML = html`
    ${stepItem(ROUTES[0])}
    <li class="step-group">${name ? `Projet : ${name}` : "Aucun projet ouvert"}</li>
    ${ROUTES.filter((r) => r.wf && r.wf !== "home").map(stepItem)}
    <li class="step-group tools"><details${current?.tool ? html` open` : ""}><summary>Outils (pages avancées)</summary>
      <ol>${tools.map(stepItem)}</ol></details></li>`;
}

function drawTopBar() {
  const meta = state.study?.meta;
  const wfName = current?.wf ? workflow.wf.data?.name : null;
  $("project-name").textContent = wfName ?? meta?.project.project_name ?? "Aucune étude calculée";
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
  document.title = `${route.title ?? route.name} – Hydra Studio`;
  drawStepper();
  main.className = `view-${route.path}`;
  // the two buttons of the top bar drive the former demo study: shown on its pages only
  for (const id of ["run", "present"]) $(id).hidden = Boolean(route.wf);
  setReservoirScope(Boolean(route.reservoir));
  if (route.view !== project && !route.wf && !route.network && !route.etude && !route.reservoir && !route.carte && !route.profil && !route.cuve && !state.study) {
    main.innerHTML = html`
      <h1 tabindex="-1">${route.title ?? route.name}</h1>
      <div class="card empty">
        <p>Aucune étude n'est calculée pour le moment.</p>
        <p><a class="button primary" href="#/projet">Ouvrir le projet</a></p>
      </div>`;
  } else {
    const missing = Array.isArray(route.modules)
      && state.study?.modules.some((m) => route.modules.includes(m.id) && m.status === "not_implemented");
    try {
      const cleanup = (missing ? moduleView : route.view).mount(main, route);
      leave = typeof cleanup === "function" ? cleanup : null; // an async view gives a Promise: calling it blocked the menu
    } catch (error) { // the other views still work
      console.error(error);
      main.innerHTML = html`<h1 tabindex="-1">${route.title ?? route.name}</h1><div class="errors" role="alert">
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
workflow.wf.listeners.add(() => {
  drawTopBar();
  drawStepper();
});
onStudy(() => {
  drawTopBar();
  drawStepper();
});

try {
  state.form = await getForm();
  const wfConfig = await workflow.loadConfig();
  for (const r of ROUTES) if (r.wf && r.wf !== "home") r.name = wfConfig.steps.find((x) => x.id === r.wf).label;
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
