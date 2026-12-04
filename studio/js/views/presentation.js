// Presentation mode (spec_studio 6): a 3-minute story that opens the real views, one after the other, and
// starts their own animations, then 1 minute on the pipe profile of the section Réseau. Every number of the
// captions comes from the study or from the profile.

import { html, number, reducedMotion } from "../format.js";
import { state } from "../state.js";
import { loadGrid, loadIndex, loadProfile, net } from "./netparts.js";
import { comboName } from "./parts.js";
import * as project from "./project.js";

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
  { title: "La validation", path: "validation", seconds: 12, frame: "h1",
    caption: ({ validation: v }) => `${v ? `Le moteur refait ${v.summary.length} calculs de référence connus, ${v.ok ? "sans écart bloquant"
      : "avec des écarts à corriger"}.` : "Le moteur refait des calculs de référence connus."} Cette étude reste un prototype : un
      ingénieur doit la contrôler.` },
];

/* The profile is read when its first scene opens: the caption is written again once it is there. */
const profile = (write) => (state.network && state.network.name === net.name ? write(state.network) : "Lecture du profil en long…");
const who = (d) => (d.demo ? d.demo_label : `${d.labels.plan}, de ${d.labels.start} vers ${d.labels.end}`);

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
  const mine = { elapsed: 0, ready: false, cues: [] };
  clock = mine;
  bar.querySelectorAll(".scene-steps i").forEach((step) => step.style.removeProperty("--share"));
  openView(scene.path);
  drawCaption();
  frame(typeof scene.frame === "function" ? scene.frame() : scene.frame);
  if (scene.network) {
    const ready = await networkReady();
    if (!stillHere(mine)) return;
    if (ready) frame(scene.frame);
    drawCaption();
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

function go(step) {
  const next = index + step;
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
