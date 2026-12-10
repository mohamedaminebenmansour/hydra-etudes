// Presentation mode (spec_studio 6): a 3-minute story that opens the real views, one after the other, and
// starts their own animations, then 1 minute on the pipe profile of the section Réseau and 1 minute on the Étude
// Chaâmba (comparison with the real study, reservoir over 24 h, network, map), then 1 minute on the new reservoir
// (need, variants, finalists, chosen variant in 3D, review), then 1 minute on the network drawn on the map (demo village:
// drawing, checks, 24 h, design, deliverables). Every number of the captions comes from the study, the profile, the AEP
// study, the stored results of the new reservoir or the results of the engine for the drawn network (never a model).

import { profilGet, profilPost } from "../api.js";
import { html, number, reducedMotion } from "../format.js";
import { state } from "../state.js";
import { status as coordinates } from "./aepcarte.js";
import { caseName } from "./aepreservoir.js";
import { model } from "./aepschema.js";
import { loadGrid, loadIndex, loadProfile, net } from "./netparts.js";
import { comboName } from "./parts.js";
import * as project from "./project.js";
import { fill as plFill, pl, setProfil } from "./plstudy.js";
import { rc } from "./rcstudy.js";

const TICK_MS = 100;
const $ = (selector) => document.querySelector(selector);

/* Story --------------------------------------------------------------------------------------- */

// Each scene: view to open, seconds, part of the page to frame, caption, and what moves.
// `stage.play(box)` restarts a simulation, `stage.at(seconds, action)` follows the clock of the scene.
const SCENES = [
  { title: "Le projet", path: "projet", seconds: 10, frame: ".project-grid",
    caption: () => {
      const p = given();
      return `Tout part de quelques données : ${number(p.population)} habitants, une cuve de ${number(p.tank_volume_m3)} m³
        à ${number(p.tower_height_m)} m du sol.`;
    },
    run: () => project.typeInputs(given()) },
  { title: "Le calcul", path: "projet", seconds: 12, frame: ".project-grid",
    caption: () => (state.study
      ? `Le moteur calcule ${number(state.study.trace.length)} étapes en ${number(state.study.meta.run_time_s, 1)} s, module par module.`
      : "Le moteur calcule l'étude, module par module."),
    run: () => (state.study ? project.replayStudy() : project.submit()) },
  { title: "Le château d'eau", path: "ensemble", seconds: 14, frame: ".overview-grid",
    caption: ({ geometry: { dimensions: d }, cost }) => `Cuve de ${number(d.V_useful_m3, 1)} m³, ${number(d.z_top_m, 1)} m de hauteur :
      ${number(cost.concrete_m3, 0)} m³ de béton et ${number(cost.steel_kg / 1000, 1)} t d'acier.` },
  { title: "Le besoin en eau", path: "hydraulique", seconds: 16, frame: "section:has(> #balance-title)",
    caption: ({ hydraulics: h }) => `Pendant 24 h, la cuve se remplit puis se vide. Avec la réserve d'incendie, le village a besoin
      de ${number(h.V_total_m3, 1)} m³.`,
    run: (stage) => stage.play(".player") },
  { title: "Le réseau du village", path: "epanet", seconds: 25, frame: "section:has(> #map-title)",
    caption: ({ epanet: { summary: s } }) => `EPANET simule le réseau heure par heure. La pression la plus faible est de
      ${number(s.worst_pressure_m, 1)} mCE, pour un minimum de ${number(s.p_min_m, 1)} mCE.`,
    run: (stage) => stage.play(".player") },
  { title: "Les dimensions", path: "geometrie", seconds: 10, frame: ".geometry-grid",
    caption: ({ geometry: { dimensions: d } }) => `Le moteur choisit les dimensions : cuve de ${number(d.D_m, 2)} m de diamètre,
      fût de ${number(d.shaft_d_ext_m, 2)} m, radier de ${number(d.raft_d_m, 2)} m.`,
    run(stage) { // same highlight as with the mouse, from the ground to the top
      const rows = [...stage.main.querySelectorAll(".elements [data-element]")].filter((row) => bottom(row) !== undefined)
        .sort((a, b) => bottom(a) - bottom(b));
      rows.forEach((row, i) => stage.at(1 + (8 * i) / rows.length, () =>
        row.dispatchEvent(new PointerEvent("pointerover", { bubbles: true }))));
    } },
  { title: "Le vent et le séisme", path: "charges", seconds: 18,
    frame: () => (state.study.loads.seismic ? "section:has(> #seismic-title)" : ".wind"),
    caption: ({ loads: { seismic: s, wind } }) => (s
      ? `Pendant un séisme, l'eau ballotte dans la cuve. La vague atteint ${number(s.d_max_m, 2)} m et l'effort ${number(s.V_kn, 0)} kN,
        contre ${number(wind.V_kn, 0)} kN pour le vent.`
      : `Le vent pousse le château avec ${number(wind.V_kn, 0)} kN. Ce projet n'a pas d'action sismique.`),
    run: (stage) => stage.play(".seismic-player") },
  { title: "La structure", path: "structure", seconds: 13, frame: "section:has(#shaft-title)",
    caption({ structure: s }) { // same combination as the one that the view shows first
      const combo = worst("M5.SHAFT.M_Rd");
      return `Dessin amplifié : la tête du fût bouge de ${number(s.deformed[combo].at(-1).u * 1e3, 1)} mm (${comboName(combo)}). Sous le vent
        en service : ${number(s.top_displacement * 1e3, 1)} mm, limite ${number(state.steps.get("M4.DISP.check").check.rhs * 1e3, 0)} mm.`;
    },
    run(stage) {
      [0.8, 4.8, 8.8].forEach((t) => stage.at(t, () => stage.play(".load-player")));
    } },
  { title: "Les aciers", path: "ferraillage", seconds: 12, frame: "section:has(> #wall-title)",
    caption: ({ rc, cost }) => `Le moteur choisit les barres de chaque élément. En bas du voile, où l'eau pousse le plus :
      ${rc.wall_bands[0].bars}. En moyenne, ${number(cost.ratio_kg_m3, 0)} kg d'acier par m³ de béton.`,
    run: (stage) => stage.at(6.5, () => stage.frame("section:has(> #annulus-title)")) },
  { title: "La fondation", path: "fondation", seconds: 14, frame: "section:has(#soil-title)",
    caption: ({ foundation: f }) => `Un radier de ${number(f.raft.d, 2)} m répartit le poids sur le sol. Sécurité au renversement :
      ${number(state.steps.get("M6.STAB.overturning").value, 2)}, pour un minimum de
      ${number(state.steps.get("M6.STAB.overturning").check.rhs, 2)} (${comboName(worst("M6.STAB.overturning"))}).`,
    run(stage) {
      const combos = state.study.loads.combinations;
      stage.combo((combos.find((c) => c.type === "ELS" && c.case === "FULL") ?? combos[0]).combo);
      stage.at(3, () => stage.combo(worst("M6.SOIL.check_pressure")));
      stage.at(7.5, () => {
        stage.combo(worst("M6.STAB.overturning"));
        stage.frame("section:has(> #stability-title)");
      });
    } },
  { title: "Les vérifications", path: "verifications", seconds: 12, frame: "h1",
    caption: ({ meta, design_loop: loop }) => (meta.checks_ko || !loop.converged
      ? `${loop.converged ? "" : "Le dimensionnement n'a pas convergé. "}${meta.checks_ko} vérifications sur ${meta.checks_ok + meta.checks_ko} ne sont pas conformes : le projet doit changer.`
      : `Les ${meta.checks_ok} vérifications sont conformes. Chaque valeur ouvre sa formule et sa référence.`) },
  { title: "Les livrables", path: "livrables", seconds: 12, frame: ".files-grid",
    caption: ({ files }) => `L'étude produit ${files.length} fichiers : note de calcul, plan, métré, réseau EPANET et résultats.`,
    run(stage) {
      stage.at(4, () => stage.main.querySelector('[data-open="drawing"]')?.click());
      stage.at(8, () => stage.main.querySelector('[data-open="quantities"]')?.click());
    } },
  { title: "Le réseau : le profil", path: "profil-en-long", seconds: 18, frame: ".net-profile", network: true,
    caption: () => profile((d) => `${who(d)} : ${number(d.geometry.total_length_m, 0)} m de conduite et ${number(d.geometry.n_points)} points relevés.
      L'eau avance depuis l'amont, puis la pression s'établit.`),
    run: (stage) => stage.play(".fill-player") },
  { title: "Le réseau : les pressions", path: "adduction", seconds: 12, frame: ".net-content", network: true,
    caption: () => profile(({ hydraulics: h }) => `À ${number(h.Q_l_s, 1)} L/s, la pression statique atteint ${number(h.P_stat_max_bar, 1)} bar pour un tube admis à
      ${number(h.PN_limit_bar, 1)} bar, et la plus faible pression est de ${number(h.P_dyn_min_m, 1)} m d'eau. Débit et cote amont DEMO.`) },
  { title: "Le réseau : les équipements", path: "equipements", seconds: 10, frame: "section:has(> #pairs-title)", network: true,
    caption: () => profile(({ equipment: e }) => {
      const t = e.comparison?.total;
      return t?.n_real ? `Le moteur propose ${t.n_proposed} ventouses et vidanges : il retrouve ${t.n_matched} des ${t.n_real} équipements du plan. Les autres sont à examiner.`
        : `Le moteur propose ${e.rows.length} ventouses et vidanges aux points hauts et bas.`;
    }) },
  { title: "Le réseau : le coup de bélier", path: "coup-de-belier", seconds: 12, frame: "section:has(> #surge-title)", network: true,
    caption: () => profile(({ hammer: w }) => (w.ok ? `Même si la vanne se ferme d'un coup, les pressions restent entre ${number(w.P_min_m, 1)} m et ${number(w.P_max_bar, 1)} bar : admis.`
      : `Si la vanne se ferme d'un coup, la pression descend à ${number(w.P_min_m, 1)} m : non vérifié. ${w.T_min_s
        ? `Il faut fermer en ${number(Math.ceil(w.T_min_s))} s au moins.` : "Aucun temps de fermeture ne suffit."}`)),
    run: (stage) => stage.at(5, () => stage.main.querySelector(".closure-slider") && slowClosure(stage.main)) },
  { title: "Le réseau : les planches", path: "livrables-reseau", seconds: 8, frame: ".files-grid", network: true,
    caption: () => profile((d) => `Le moteur dessine ${number(d.n_sheets)} planche${d.n_sheets > 1 ? "s" : ""} de profil en long, avec la note, les tableaux et le modèle EPANET.`) },
  // Étude Chaâmba: captions from ui_fr.yaml etude_aep.presentation (meta.presentation of the network and of the study).
  // The map is never loaded here: only a click of the user on its button asks the internet (owner's rule).
  { title: "Chaâmba : comparaison avec l'étude réelle", path: "etude-chaamba-comparaison", seconds: 12, frame: ".aep-status-chips",
    etude: true, study: true, caption: () => etudeStudy(comparisonCaption),
    run: (stage) => stage.at(6, () => stage.frame(".aep-decide")) },
  { title: "Chaâmba : le réservoir en 24 h", path: "etude-chaamba-reservoir", seconds: 15, frame: ".aep-res-sim",
    etude: true, study: true, caption: () => etudeStudy(reservoirCaption),
    run(stage) {
      stage.radio("aep-res-case", reservoirCase(state.etudeStudy).case);
      stage.play(".player");
    } },
  { title: "Chaâmba : les bornes-fontaines", path: "etude-chaamba-schema", seconds: 9, frame: "section:has(> #aep-schema-title)",
    etude: true, caption: () => etude(dynamicCaption), run: (stage) => stage.etudeCase(DYNAMIC) },
  { title: "Chaâmba : pression statique et classe PN", path: "etude-chaamba-schema", seconds: 14, frame: "section:has(> #aep-schema-title)",
    etude: true, caption: () => etude((d, P) => (clock?.phase ? pnCaption(d, P) : staticCaption(d, P))),
    run(stage) {
      stage.etudeCase(STATIC);
      const pipe = pnPipe(state.etude);
      stage.at(5, () => {
        stage.main.querySelector(`[data-pipe="${CSS.escape(pipe.id)}"]`)
          ?.dispatchEvent(new MouseEvent("click", { bubbles: true })); // the list of its calculations
        stage.phase(1);
      });
      stage.at(9, () => document.querySelector(`#inspector [data-step-id="${CSS.escape(pnStep(state.etude, pipe)?.id ?? "")}"]`)?.click());
    } },
  { title: "Chaâmba : la carte", path: "etude-chaamba-carte", seconds: 10, frame: ".aep-body", etude: true,
    caption: () => etude(carteCaption) },
  // Nouveau réservoir: captions from ui_fr.yaml reservoir.presentation (meta.presentation of the study). Stored results
  // only: the assistant panel stays closed and no button that asks a model is clicked.
  { title: "Nouveau réservoir : le besoin", path: "nouveau-reservoir-besoin", seconds: 10, frame: ".nr-body", reservoir: true,
    caption: () => reservoir(besoinCaption) },
  { title: "Nouveau réservoir : les variantes", path: "nouveau-reservoir-variantes", seconds: 14, frame: ".nr-variants-grid", reservoir: true,
    caption: () => reservoir((d, R) => fill(R.variantes, { n: d.results.nombre.variantes, ok: d.results.nombre.conformes,
      ko: d.results.nombre.rejetees })) },
  { title: "Nouveau réservoir : les 3 finalistes", path: "nouveau-reservoir-comparaison", seconds: 12, frame: ".nr-body", reservoir: true,
    caption: () => reservoir(comparaisonCaption),
    run: (stage) => stage.at(6, () => stage.frame(".nr-paragraphs")) },
  { title: "Nouveau réservoir : la variante retenue", path: "nouveau-reservoir-retenue", seconds: 14, frame: ".nr-chosen", reservoir: true,
    caption: () => reservoir(retenueCaption),
    run(stage) { // the elements one after the other, as with a click
      const buttons = [...stage.main.querySelectorAll(".nr-element-list [data-element]")];
      buttons.forEach((b, i) => stage.at(1 + (11 * i) / buttons.length, () => b.click()));
    } },
  { title: "Nouveau réservoir : la revue", path: "nouveau-reservoir-revue", seconds: 10, frame: ".nr-body", reservoir: true,
    caption: () => reservoir((d, R) => fill(R.revue, { m: d.review.marges.length, d: d.review.valeurs_demo.length,
      r: d.review.risques_regles.length })) },
  // Réseau depuis la carte: the demo village held by the server; captions from ui_fr.yaml carte.presentation. No tile, no
  // model, no file written: the background stays offline, the assistant panel closed, « Produire » is not clicked.
  { title: "Réseau depuis la carte : le dessin", path: "reseau-carte", seconds: 12, frame: ".rc-editor", carte: true,
    caption: () => carte((d, C) => fill(C.carte, { nodes: d.project.nodes.length, pipes: d.project.pipes.length,
      length: number(d.project.length_m, 0) })) },
  { title: "Réseau depuis la carte : les contrôles", path: "reseau-carte-controles", seconds: 10, frame: ".rc-body", carte: true,
    caption: () => carte((d, C) => (rc.checks ? fill(C.controles, { counts: fill(d.meta.labels.checks.counts, { failure: rc.checks.counts.failure ?? 0,
      warning: rc.checks.counts.warning ?? 0, info: rc.checks.counts.info ?? 0 }) }) : "…")) },
  { title: "Réseau depuis la carte : le calcul sur 24 h", path: "reseau-carte-calcul", seconds: 14, frame: ".rc-body", carte: true,
    caption: () => carte((d, C) => C.calcul),
    run: (stage) => {
      stage.radio("rc-case", "extended");
      stage.play(".rc-player");
    } },
  { title: "Réseau depuis la carte : le dimensionnement", path: "reseau-carte-dimensionnement", seconds: 12, frame: ".rc-body", carte: true,
    caption: () => carte((d, C) => (rc.design?.sections ? fill(C.dimensionnement, {
      changed: rc.design.sections.filter((s) => s.de_after !== s.de_before).length, n: rc.design.n_iterations,
      cost: number(rc.design.total_cost, 0), currency: rc.design.currency }) : "…")) },
  { title: "Réseau depuis la carte : les livrables", path: "reseau-carte-livrables", seconds: 12, frame: ".rc-body", carte: true,
    caption: () => carte((d, C) => C.livrables) },
  // Profil en long: the demo profile (data/demo/DEMO_profil_synthetique.csv) read in place, every answer « je ne sais pas »
  // (DEMO values), run in a TEMPORARY folder (preview), never a model, no file of the user touched. Captions from
  // ui_fr.yaml profil.presentation. If the user already imported a profile that is not calculated, the scenes are skipped.
  { title: "Profil en long : l'import", path: "profil-importer", seconds: 11, frame: ".pl-body", profil: true,
    caption: () => profil((d, L) => { const c = d.profiles[0].counts; return plFill(L.importer, { points: d.profiles[0].points.length,
      confirmed: c.confirmed, repaired: c.repaired, review: c.review }); }) },
  { title: "Profil en long : les données du projet", path: "profil-donnees", seconds: 8, frame: ".pl-body", profil: true,
    caption: () => profil((d, L, r) => plFill(L.donnees, { unknown: r.intake?.unknown.length ?? 0 })) },
  { title: "Profil en long : profondeur et ligne optimisée", path: "profil-profondeur", seconds: 14, frame: ".pl-body", profil: true,
    caption: () => profil((d, L, r) => (r.redesign.volume_saved_m3 === null ? L.profondeur_none
      : plFill(L.profondeur, { max: number(r.depth.max_depth_m, 2), m3: number(r.redesign.volume_saved_m3, 1),
        cost: number(r.redesign.cost_saved, 0), currency: r.redesign.currency }))) },
  { title: "Profil en long : les livrables", path: "profil-livrables", seconds: 12, frame: ".pl-body", profil: true,
    caption: () => profil((d, L) => L.livrables) },
  { title: "La validation", path: "validation", seconds: 12, frame: "h1",
    caption: ({ validation: v }) => `${v ? `Le moteur refait ${v.summary.length} calculs de référence connus, ${v.ok ? "sans écart bloquant"
      : "avec des écarts à corriger"}.` : "Le moteur refait des calculs de référence connus."} Cette étude reste un prototype : un
      ingénieur doit la contrôler.` },
];

/* The profile is read when its first scene opens: the caption is written again once it is there. */
const profile = (write) => (state.network && state.network.name === net.name ? write(state.network) : "Lecture du profil en long…");
const who = (d) => (d.demo ? d.demo_label : `${d.labels.plan}, de ${d.labels.start} vers ${d.labels.end}`);

/* The network of the Étude Chaâmba is read by its view; without its data, the first scene shows the message of the view
   and the next ones are skipped. */
const ETUDE = "chaamba";
const DYNAMIC = "dynamic";
const STATIC = "static";
const PN_STEP = "M11.NET.PN.";
const FIRST_ETUDE = SCENES.findIndex((s) => s.etude);
const etudeState = { missing: false, message: "" };
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");
const etude = (write) => (state.etude?.meta.project === ETUDE ? write(state.etude, state.etude.meta.presentation)
  : etudeState.missing ? etudeState.message : "Lecture de l'étude Chaâmba…");
const etudeStudy = (write) => (state.etudeStudy?.meta.project === ETUDE ? write(state.etudeStudy, state.etudeStudy.meta.presentation)
  : etudeState.missing ? etudeState.message : "Lecture de l'étude Chaâmba…");
const list = (ids, P) => (ids.length > 1 ? `${ids.slice(0, -1).join(", ")}${P.and}${ids.at(-1)}` : ids.join(""));

function comparisonCaption(d, P) {
  const kinds = d.meta.display.status_kinds;
  const n = (kind) => d.meta.display.statuses.filter((s) => kinds[s] === kind).reduce((a, s) => a + (d.comparison.counts[s] ?? 0), 0);
  return fill(P.comparaison, { n: d.comparison.rows.length, ok: n("ok"), approx: n("approx"), ko: n("error"), inc: n("inconsistent"),
    decide: Object.keys(d.comparison.to_decide).length });
}

/** Case of the reservoir shown: the first one where the study's schedule pumps during the STEG peak, else the first. */
const reservoirCase = (d) => d.reservoir.cases.find((c) => c.peak_hours_on > 0) ?? d.reservoir.cases[0];

function reservoirCaption(d, P) {
  const c = reservoirCase(d);
  const a = d.reservoir.auto.find((x) => x.case === c.case);
  return fill(P.reservoir, { case: caseName(d.meta.labels.reservoir, c.case), vmin: number(c.v_min_m3, 2), hour: c.hour_min,
    crit: number(c.v_crit_m3, 2), peak: c.peak_hours_on, peak_auto: a?.peak_hours_on ?? "–", a: d.meta.display.steg_peak_h[0],
    b: d.meta.display.steg_peak_h[1] });
}

function dynamicCaption(d, P) {
  const m = model(d, DYNAMIC);
  const served = d.nodes.filter(m.demand);
  if (!served.length) return d.meta.case_titles[DYNAMIC];
  const low = served.reduce((a, n) => (n.pressure_m[DYNAMIC] < a.pressure_m[DYNAMIC] ? n : a));
  const k = served.filter(m.bad).length;
  return fill(k ? P.dynamic_ko : P.dynamic_ok, { n: served.length, q: number(served.reduce((s, n) => s + n.demand_l_s[DYNAMIC], 0), 1),
    p: number(low.pressure_m[DYNAMIC], 1), id: low.id, min: number(m.limits.min_m), k });
}

function staticCaption(d, P) {
  const m = model(d, STATIC);
  const nodes = d.nodes.filter((n) => n.type !== "reservoir");
  const high = nodes.reduce((a, n) => (n.pressure_m[STATIC] > a.pressure_m[STATIC] ? n : a));
  const bad = nodes.filter(m.bad);
  const classes = d.pipes.map((p) => p.pn).filter((pn) => pn !== null);
  const up = d.pipes.filter((p) => p.pn !== null && p.pn > Math.min(...classes));
  const values = { p: number(high.pressure_m[STATIC], 1), id: high.id, max: number(m.limits.max_m), ids: list(bad.map((n) => n.id), P),
    pipes: list(up.map((p) => p.id), P), pn: Math.max(...classes) };
  return bad.length ? fill(P.static_ko, values) + (up.length ? fill(P.static_pn, values) : "") : fill(P.static_ok, values);
}

/** Pipe shown with its calculations: the one that feeds the node of highest static pressure. */
function pnPipe(d) {
  const p = (id) => d.nodes.find((n) => n.id === id).pressure_m[STATIC];
  return d.pipes.reduce((a, x) => (p(x.layout.downstream) > p(a.layout.downstream) ? x : a));
}
const pnStep = (d, pipe) => d.steps[pipe.steps.find((id) => id.startsWith(PN_STEP))];

function pnCaption(d, P) {
  const pipe = pnPipe(d);
  const step = pnStep(d, pipe);
  const i = step?.inputs;
  return i && i.P_stat > i.P_lim
    ? fill(P.pn, { id: pipe.id, up: pipe.layout.upstream, down: pipe.layout.downstream, p: number(i.P_stat, 1), lim: number(i.P_lim),
      pn: step.value, pn_low: i.PN_inf })
    : fill(P.pn_none, { id: pipe.id, pn: pipe.pn });
}

function carteCaption(d, P) {
  const st = coordinates(d);
  return st.kind === "none" ? fill(P.carte_none, { banner: st.title, area: d.meta.map.area?.label ?? "" })
    : fill(P.carte_placed, { banner: st.title });
}

/* The new reservoir study is read by its views; without results, the first scene shows the message of the view (the
   command to type) and the next ones are skipped. */
const FIRST_RESERVOIR = SCENES.findIndex((s) => s.reservoir);
const reservoirState = { missing: false, message: "" };
const reservoir = (write) => (state.reservoir ? write(state.reservoir, state.reservoir.meta.presentation)
  : reservoirState.missing ? reservoirState.message : "…");
const skippedReservoir = (i) => SCENES[i]?.reservoir && reservoirState.missing && i !== FIRST_RESERVOIR;

function besoinCaption(d, R) {
  const v = (id) => d.steps[id]?.value;
  return fill(R.besoin, { pop: number(v("M1.POP.Pn")), v: number(v(`M12.NEED.V_u`)),
    fire: number(d.steps[`M12.NEED.check_incendie`]?.check?.rhs) });
}

function comparaisonCaption(d, R) {
  const best = d.results.finalistes[0];
  return fill(R.comparaison, { cost: number(best?.cout_global, 0), currency: d.results.devise,
    saving: number(d.results.comparaison_demo?.saving_pct, 1) });
}

function retenueCaption(d, R) {
  const ids = [...new Set(d.elements.flatMap((e) => e.checks))];
  const ok = ids.filter((id) => d.steps[id]?.check?.ok).length;
  const best = d.results.finalistes[0];
  return fill(R.retenue, { type: d.meta.types[best?.type] ?? best?.type ?? "–", D: number(d.geometry.D, 2), ok, n: ids.length });
}

/* The group « Réseau depuis la carte » reads the project held by the server (the demo village at the start); without it
   (server error), the first scene shows the message of the view and the next ones are skipped. */
const FIRST_CARTE = SCENES.findIndex((s) => s.carte);
const carteState = { missing: false, message: "" };
const carte = (write) => (rc.data ? write(rc.data, rc.data.meta.labels.presentation)
  : carteState.missing ? carteState.message : "…");
const skippedCarte = (i) => SCENES[i]?.carte && carteState.missing && i !== FIRST_CARTE;

/** Waits until the view of the group has drawn its body; false if the project could not be read. */
async function carteReady(mine) {
  while (stillHere(mine) && document.querySelector("#view .rc-body .loading")) {
    await new Promise((resolve) => { setTimeout(resolve, TICK_MS); });
  }
  carteState.missing = !rc.data;
  carteState.message = document.querySelector("#view .rc-body .errors")?.textContent.trim().replace(/\s+/g, " ") ?? "";
  return !carteState.missing;
}

/* The group « Profil en long »: the demo profile is read and calculated once, in a temporary folder, when its first scene opens
   (never over a profile of the user); without a study the first scene says why and the next ones are skipped. */
const FIRST_PROFIL = SCENES.findIndex((s) => s.profil);
const profilState = { missing: false, message: "", result: null };
const profil = (write) => (profilState.result ? write(pl.data, pl.data.meta.labels.presentation, profilState.result)
  : profilState.missing ? profilState.message : "…");
const skippedProfil = (i) => SCENES[i]?.profil && profilState.missing && i !== FIRST_PROFIL;
const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

async function profilPrepare(mine) {
  profilState.result = null;
  profilState.missing = false;
  try {
    let d = await profilGet();
    if (!(d.run.state === "done" && d.run.pls.some((p) => p.ok))) {
      if (d.profiles.length || d.job.state !== "idle") {
        profilState.missing = true;
        profilState.message = d.meta.labels.common.no_study;
        return false;
      }
      await profilPost("/demo", {});
      while (stillHere(mine) && (d = await profilGet()).job.state === "reading") await wait(TICK_MS);
      await profilPost("/validate", {});
      for (const p of d.profiles) {
        for (let n = 0; n < 8; n += 1) { // every question: « je ne sais pas » (DEMO value, à confirmer)
          const turn = await profilPost("/answer", { profile: p.name, text: "inconnu" });
          if (turn.done) break;
        }
      }
      await profilPost("/run", { preview: true });
      while (stillHere(mine) && (d = await profilGet()).run.state === "running") await wait(TICK_MS);
    }
    setProfil(await profilGet());
    const first = pl.data.run.pls.find((p) => p.ok);
    if (!first) throw Object.assign(new Error("run"), { messages: pl.data.run.messages });
    profilState.result = await profilGet(`/results/${encodeURIComponent(first.name)}`);
    pl.current = first.name;
    return true;
  } catch (error) {
    profilState.missing = true;
    profilState.message = (error.messages ?? [String(error)]).join(" ");
    return false;
  }
}

/** Waits until the view has read the new reservoir study; false without results (the view says why). */
async function reservoirReady(mine) {
  while (stillHere(mine) && document.querySelector("#view .nr-body .loading")) {
    await new Promise((resolve) => { setTimeout(resolve, TICK_MS); });
  }
  reservoirState.missing = !state.reservoir;
  reservoirState.message = document.querySelector("#view .nr-body")?.textContent.trim().replace(/\s+/g, " ") ?? "";
  return !reservoirState.missing;
}

/** Waits until the view has read the network or the study; false if it could not (the view says why, the caption
 *  repeats it). */
async function etudeReady(mine, scene) {
  while (stillHere(mine) && document.querySelector("#view .aep-body .loading")) {
    await new Promise((resolve) => { setTimeout(resolve, TICK_MS); });
  }
  etudeState.missing = (scene.study ? state.etudeStudy : state.etude)?.meta.project !== ETUDE;
  etudeState.message = document.querySelector("#view .aep-body .errors")?.textContent.trim().replace(/\s+/g, " ") ?? "";
  return !etudeState.missing;
}

/** Moves the closure slider to the first time that respects the limits, if there is one. */
function slowClosure(main) {
  const i = net.grid?.closures.findIndex((c) => !c.failed.length) ?? -1;
  const slider = main.querySelector(".closure-slider input");
  if (i < 0) return;
  slider.value = i;
  slider.dispatchEvent(new Event("input", { bubbles: true }));
}

/** Waits until the view has drawn the profile; false if it could not be read (the view says why). */
async function networkReady() {
  try {
    await loadIndex();
    await loadProfile();
    await loadGrid();
  } catch (error) {
    if (!error.messages) throw error;
    return false;
  }
  await new Promise((resolve) => { setTimeout(resolve, 60); }); // the view follows the same answers
  return true;
}

/** Inputs of the study shown; before the first run, those of the form. */
const given = () => state.study?.meta.project ?? state.draft;
const worst = (step) => state.study.loads.governing.find((g) => g.step === step).combo;
const bottom = (row) => state.study.geometry.elements.find((e) => e.name === row.dataset.element)?.z0;

/* Player -------------------------------------------------------------------------------------- */

let openView = null; // given by app.js: opens a view of the sidebar
let bar = null; // caption bar while the presentation is on
let index = 0;
let clock = null; // {elapsed, ready, cues} of the current scene
let timer = 0;
let last = 0;
let paused = false;

const stillHere = (scene) => bar !== null && clock === scene;

function frame(selector) {
  const target = document.querySelector(`#view ${selector}`);
  if (!target) return;
  const { top, height } = target.getBoundingClientRect();
  const room = innerHeight - bar.offsetHeight;
  const margin = Math.max((room - height) / 2, 16); // taller than the screen: its top is shown
  scrollTo({ top: scrollY + top - margin, behavior: reducedMotion() ? "auto" : "smooth" });
}

const stageOf = (scene) => ({
  main: $("#view"),
  frame,
  at: (seconds, action) => scene.cues.push({ seconds, action }),
  play(selector) {
    const box = $(`#view ${selector}`);
    const button = box?.querySelector(".play");
    if (!button) return; // no simulation in this project, or no motion wanted: final state
    const slider = box.querySelector("input[type=range]");
    slider.value = 0;
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    button.click();
  },
  etudeCase(name) { // same as a click on the toggle of the view
    const input = $(`#view input[name="aep-case"][value="${name}"]`);
    if (input && !input.checked) input.click();
  },
  radio(group, name) { // same as a click on a choice of the view
    const input = $(`#view input[name="${group}"][value="${CSS.escape(name)}"]`);
    if (input && !input.checked) input.click();
  },
  phase(n) { // second part of the caption of the scene
    scene.phase = n;
    drawCaption();
  },
  combo(name) {
    const select = $("#combo");
    select.value = name;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  },
});

function drawCaption() {
  const scene = SCENES[index];
  bar.querySelector(".scene-title").textContent = scene.title;
  bar.querySelector(".scene-text").textContent = scene.caption(state.study).replace(/\s+/g, " ");
  bar.querySelector(".scene-count").textContent = `${index + 1} / ${SCENES.length}`;
  bar.querySelector('[data-go="-1"]').disabled = index === 0;
  bar.querySelector('[data-go="1"]').disabled = index === SCENES.length - 1 || !canLeave();
  bar.querySelectorAll(".scene-steps i").forEach((step, i) => step.classList.toggle("done", i < index));
  drawClock();
}

function drawClock() {
  const share = Math.min(clock.elapsed / SCENES[index].seconds, 1);
  bar.querySelectorAll(".scene-steps i")[index].style.setProperty("--share", share);
  bar.querySelector(".pause").textContent = paused ? "Reprendre" : "Pause";
}

/** The views after the calculation need a study. */
const canLeave = () => state.study !== null || index === 0;

async function show(next) {
  index = next;
  const scene = SCENES[index];
  const mine = { elapsed: 0, ready: false, cues: [], phase: 0 };
  clock = mine;
  if (!$("#inspector").hidden) $("#inspector [data-action=close]").click(); // opened by a scene or by a click
  bar.querySelectorAll(".scene-steps i").forEach((step) => step.style.removeProperty("--share"));
  if (scene.profil && index === FIRST_PROFIL) {
    drawCaption();
    const ok = await profilPrepare(mine);
    if (!stillHere(mine)) return;
    if (!ok) { // the message stays in the caption; nothing to show
      openView(scene.path);
      drawCaption();
      mine.ready = true;
      return;
    }
  }
  openView(scene.path);
  drawCaption();
  frame(typeof scene.frame === "function" ? scene.frame() : scene.frame);
  if (scene.network) {
    const ready = await networkReady();
    if (!stillHere(mine)) return;
    if (ready) frame(scene.frame);
    drawCaption();
  }
  if (scene.etude) {
    const ready = await etudeReady(mine, scene);
    if (!stillHere(mine)) return;
    frame(ready ? scene.frame : ".aep-body");
    drawCaption();
    if (!ready) { // the message of the view stays on screen; nothing to animate
      mine.ready = true;
      return;
    }
  }
  if (scene.reservoir) {
    const ready = await reservoirReady(mine);
    if (!stillHere(mine)) return;
    frame(ready ? scene.frame : ".nr-body");
    drawCaption();
    if (!ready) {
      mine.ready = true;
      return;
    }
  }
  if (scene.carte) {
    const ready = await carteReady(mine);
    if (!stillHere(mine)) return;
    frame(ready ? scene.frame : ".rc-body");
    drawCaption();
    if (!ready) {
      mine.ready = true;
      return;
    }
  }
  if (scene.profil) { // the view reads the import held by the server, then draws
    while (stillHere(mine) && document.querySelector("#view .pl-body .loading")) await wait(TICK_MS);
    if (!stillHere(mine)) return;
    frame(profilState.missing ? ".pl-body" : scene.frame);
    drawCaption();
    if (profilState.missing) {
      mine.ready = true;
      return;
    }
  }
  await scene.run?.(stageOf(mine));
  if (!stillHere(mine)) return;
  if (!canLeave()) { // the calculation failed: the form explains why
    stop();
    return;
  }
  mine.ready = true;
  drawCaption();
}

/** Without the data of the Étude Chaâmba, only its first scene (the message) is shown. */
const skipped = (i) => SCENES[i]?.etude && etudeState.missing && i !== FIRST_ETUDE;

function go(step) {
  let next = index + step;
  while (skipped(next)) next += step;
  while (skippedReservoir(next) || skippedCarte(next) || skippedProfil(next) || skipped(next)) next += step;
  if (next < 0 || next >= SCENES.length || (step > 0 && !canLeave())) return;
  show(next);
}

function tick() {
  const now = performance.now();
  const seconds = Math.min((now - last) / 1e3, 1); // a sleeping computer must not skip scenes
  last = now;
  if (paused || document.hidden) return;
  // the length of a scene includes its own animation, but the next one waits for a slow calculation
  clock.elapsed += seconds;
  const due = clock.cues.filter((cue) => cue.seconds <= clock.elapsed);
  clock.cues = clock.cues.filter((cue) => cue.seconds > clock.elapsed);
  due.forEach((cue) => cue.action());
  drawClock();
  if (clock.ready && clock.elapsed >= SCENES[index].seconds) {
    if (index < SCENES.length - 1) go(1);
    else setPaused(true);
  }
}

function setPaused(on) {
  if (!on && index === SCENES.length - 1 && clock.elapsed >= SCENES[index].seconds) { // after the end: from the start
    paused = false;
    show(0);
    return;
  }
  paused = on;
  drawClock();
}

function onKey(event) {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  const inspecting = document.body.classList.contains("inspecting");
  if (event.key === "Escape") {
    if (inspecting) return; // first closes the calculation
    stop();
  } else if (event.key === "ArrowRight") go(1);
  else if (event.key === "ArrowLeft") go(-1);
  else if (event.key === " " && !event.target.closest("button, a, input, select, textarea, summary")) setPaused(!paused);
  else return;
  event.preventDefault();
  event.stopPropagation(); // not also for a slider or the 3D view
}

const onScreenChange = () => { if (!document.fullscreenElement) stop(); };
const onPointer = () => setPaused(true); // someone looks at a detail: the story waits

export function start() {
  if (bar) return;
  bar = document.createElement("section");
  bar.className = "presentation";
  bar.setAttribute("aria-label", "Présentation");
  bar.innerHTML = html`
    <p class="scene-steps" aria-hidden="true">${SCENES.map((s) => html`<i style="flex-grow: ${s.seconds}"></i>`)}</p>
    <div class="scene-caption" aria-live="polite"><p class="scene-title"></p><p class="scene-text"></p></div>
    <div class="scene-tools">
      <p class="watermark">${$(".topbar .watermark").textContent}</p>
      <span class="scene-count mono"></span>
      <button type="button" data-go="-1" title="Flèche gauche">Précédent</button>
      <button type="button" class="pause" title="Barre d'espace"></button>
      <button type="button" data-go="1" title="Flèche droite">Suivant</button>
      <button type="button" class="quit" title="Échap">Quitter</button>
    </div>`;
  bar.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button?.dataset.go) go(Number(button.dataset.go));
    else if (button?.matches(".pause")) setPaused(!paused);
    else if (button?.matches(".quit")) stop();
  });
  document.body.append(bar);
  document.body.classList.add("presenting");
  addEventListener("keydown", onKey, true);
  $("#view").addEventListener("pointerdown", onPointer);
  // full screen may be refused: the story works in the window too
  document.documentElement.requestFullscreen?.().then(() => {
    if (bar) document.addEventListener("fullscreenchange", onScreenChange);
    else document.exitFullscreen();
  }).catch(() => {});
  paused = reducedMotion(); // no automatic change of view: the arrows still work
  last = performance.now();
  timer = setInterval(tick, TICK_MS);
  show(0);
}

export function stop() {
  if (!bar) return;
  clearInterval(timer);
  document.removeEventListener("fullscreenchange", onScreenChange);
  removeEventListener("keydown", onKey, true);
  $("#view").removeEventListener("pointerdown", onPointer);
  document.body.classList.remove("presenting");
  bar.remove();
  bar = null;
  clock = null;
  if (document.fullscreenElement) document.exitFullscreen();
  $("#present").focus();
}

/** `open(path)` shows a view of the sidebar. */
export function initPresentation(open) {
  openView = open;
}
