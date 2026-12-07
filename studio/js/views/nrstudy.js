// Nouveau réservoir, pieces shared by the views of the group (spec_M12 §4): the study is read once
// (getReservoir of api.js, outputs/nouveau-reservoir-<name>/) and kept in state.reservoir; texts come from its
// meta (ui_fr.yaml reservoir). No engineering here: every number is a value of results.json or of a step of the
// trace, opened in the inspector. Without results: the message of the server and the command to type; « Relancer »
// runs the same command in the background, only after a click. Every view carries the Assistant panel.

import { getReservoir, getReservoirIndex, getReservoirRun, startReservoirRun } from "../api.js";
import { html, number } from "../format.js";
import { openSteps } from "../inspector.js";
import { setReservoir, state } from "../state.js";
import { checksList as aepChecks, fill } from "./aepstudy.js";
import { assistantPanel } from "./nrassistant.js";

export { fill };
export { num, value } from "./aepstudy.js";

const POLL_MS = 3000;
let index = null; // GET /api/reservoir, read again after a run

/** The shared pieces of aepstudy.js read their texts in meta.labels.common. */
const asAep = (d) => ({ meta: { labels: { common: d.meta.common } }, steps: d.steps });

/** Checks of the steps whose id starts with one of `prefixes` (or are listed in `ids`), failed first. */
export const checksList = (d, prefixes) => aepChecks(asAep(d), prefixes);

/** Study shown: the one chosen in the bar, else the first of the server's list (the demo first). */
export async function loadReservoir(fresh = false) {
  if (fresh || !index) index = await getReservoirIndex();
  if (!index.studies.length) {
    const error = new Error(index.messages.join(" "));
    Object.assign(error, { messages: index.messages, commands: index.commands, none: true });
    throw error;
  }
  const name = index.studies.some((s) => s.name === state.reservoirName) ? state.reservoirName : index.studies[0].name;
  if (!fresh && state.reservoir?.meta.name === name) return state.reservoir;
  state.reservoirName = name;
  const d = await getReservoir(name);
  setReservoir(d);
  return d;
}

/** Amount in the currency of the study, whole. */
export const money = (d, x) => `${number(x, 0)} ${d.results.devise}`;
export const pct = (x, decimals = 1) => (typeof x === "number" ? `${number(x, decimals)} %` : "–");
export const typeName = (d, t) => d.meta.types[t] ?? t;

/** Steps of the study whose id starts with one of the prefixes, in the order of the trace. */
export const stepsOf = (d, prefixes) => Object.values(d.steps).filter((s) => prefixes.some((p) => s.id.startsWith(p)));

/** Table "quantity / value" of steps without check: each value opens its calculation. */
export function stepsTable(d, steps, heading) {
  if (!steps.length) return "";
  return html`<div class="table-box"><table class="aep-table">
    <thead><tr><th scope="col">${heading}</th><th scope="col" class="num">${d.meta.common.col_value}</th></tr></thead>
    <tbody>${steps.map((s) => html`<tr><td>${s.title_fr ?? s.title}</td>
      <td class="num"><button type="button" class="value long" data-step-id="${s.id}" aria-label="${s.title} : voir le calcul">${shown(s)}</button></td></tr>`)}</tbody>
  </table></div>`;
}

/** Value of a step with its unit, as the tables of the engine write it. */
export function shown(s) {
  if (typeof s.value !== "number") return String(s.value);
  const unit = { "-": "", m3: "m³", "m3/day": "m³/j", "m3/h": "m³/h", m2: "m²", inhab: "hab." }[s.unit] ?? s.unit;
  return `${number(s.value, s.unit === "m" ? 2 : null)}${unit ? ` ${unit}` : ""}`;
}

/** Badge of a verdict (never the colour alone). */
export const okBadge = (ok, yes, no) => html`<span class="badge ${ok ? "ok" : "error"}">${ok ? `✔ ${yes}` : `✘ ${no}`}</span>`;

/** Message of the server + the command to type + the explicit « Relancer ». */
export function commandsBlock(messages, commands, C) {
  return html`<div class="card net-notice empty" role="status">
    ${messages.map((m) => html`<p>${m}</p>`)}
    ${commands.length ? html`<p class="commands">${commands.map((c) => html`<code>${c}</code> `)}</p>` : ""}
    <p class="nr-run-tools"><button type="button" class="primary" data-run="demo" title="${C?.run_title ?? ""}">${C?.run ?? "Relancer"}</button></p>
    </div>`;
}

/** State of the background run; while it runs, asked again every few seconds; `done()` after a good end. */
function runWatcher(box, done) {
  let timer = 0;
  let alive = true;
  let wasRunning = false;
  const show = (s) => {
    box.querySelectorAll(".nr-run-status").forEach((p) => {
      p.textContent = s.running || s.returncode !== undefined ? s.message : "";
      p.classList.toggle("loading", Boolean(s.running));
    });
    box.querySelectorAll("[data-run]").forEach((b) => { b.disabled = Boolean(s.running); });
    box.querySelectorAll(".nr-run-log").forEach((pre) => { pre.textContent = (s.log ?? []).join("\n"); pre.hidden = !s.log?.length; });
  };
  const poll = async () => {
    if (!alive) return;
    try {
      const s = await getReservoirRun();
      if (!alive) return;
      show(s);
      if (s.running) {
        wasRunning = true;
        timer = setTimeout(poll, POLL_MS);
      } else if (wasRunning && s.returncode === 0) {
        wasRunning = false;
        state.reservoirName = s.study;
        done();
      }
    } catch (error) {
      if (!error.messages) console.error(error);
    }
  };
  return {
    poll,
    async start(body) {
      try {
        const s = await startReservoirRun(body);
        show(s);
        wasRunning = true;
        timer = setTimeout(poll, POLL_MS);
        return s;
      } catch (error) {
        box.querySelectorAll(".nr-run-status").forEach((p) => { p.textContent = (error.messages ?? [String(error)]).join(" "); });
        return null;
      }
    },
    stop() {
      alive = false;
      clearTimeout(timer);
    },
  };
}

/** Line "Prototype" and origin of the values, at the bottom of every view. */
export const footer = (d) => html`<p class="hint aep-source"><span class="badge off">${d.meta.prototype}</span>
  ${fill(d.meta.common.from_results, { folder: d.meta.name, date: d.meta.date })}</p>`;

/**
 * View of the group: title, PROTOTYPE label, study bar, lead (labels[key].lead), body drawn by `draw(body, d, T)` once
 * the study is read (may return a cleanup), then the Assistant panel. `{ study: false }`: the view works without
 * results (Questions).
 */
export const reservoirView = (key, draw, { study = true } = {}) => ({
  mount(main, route) {
    let alive = true;
    let leave = null;
    main.innerHTML = html`<div class="title-row"><h1 tabindex="-1">${route.title ?? route.name}</h1>
        <span class="badge warning nr-prototype">PROTOTYPE</span></div>
      <div class="nr-bar"></div><p class="nr-run-status hint" role="status"></p><pre class="nr-run-log mono" hidden></pre>
      <p class="lead"></p>
      <div class="nr-body aep-body"><p class="hint loading" role="status">…</p></div>
      <div class="nr-assistant-box"></div>`;
    const body = main.querySelector(".nr-body");
    const bar = main.querySelector(".nr-bar");
    const watcher = runWatcher(main, () => { if (alive) redraw(true); });
    main.addEventListener("click", (event) => {
      const run = event.target.closest("[data-run]");
      if (run) {
        watcher.start(run.dataset.run === "demo" ? {} : JSON.parse(run.dataset.body ?? "{}"));
        return;
      }
      const target = event.target.closest("[data-steps]");
      if (!target || !state.reservoir) return;
      const C = state.reservoir.meta.common;
      const ids = target.dataset.steps.split(" ");
      openSteps({ title: target.dataset.stepsTitle, subtitle: fill(C.steps_count, { n: ids.length }), ids, open: C.open_step }, target);
    });
    const studyBar = (d) => {
      if (!index || index.studies.length < 2) return "";
      return html`<div class="card net-bar"><label for="nr-study">${d.meta.common.study}</label><select id="nr-study">
        ${index.studies.map((s) => html`<option value="${s.name}" ${s.name === d.meta.name ? html`selected` : ""}>${s.title} (${s.name})</option>`)}
        </select></div>`;
    };
    function redraw(fresh = false) {
      leave?.();
      leave = null;
      body.innerHTML = `<p class="hint loading" role="status">…</p>`;
      loadReservoir(fresh).then((d) => {
        if (!alive) return;
        const T = d.meta.labels[key];
        main.querySelector(".lead").textContent = T.lead;
        bar.innerHTML = studyBar(d);
        bar.querySelector("select")?.addEventListener("change", (event) => {
          state.reservoirName = event.target.value;
          redraw();
        });
        body.innerHTML = "";
        leave = draw(body, d, T) ?? null;
        assistantPanel(main.querySelector(".nr-assistant-box"), d, watcher);
      }).catch((error) => {
        if (!alive) return;
        if (!error.messages) console.error(error);
        const C = index?.common;
        if (!study && error.none) { // the questions work without any study
          main.querySelector(".lead").textContent = index.questions.lead;
          body.innerHTML = html`<div class="nr-none"></div><div class="nr-draw"></div>`;
          body.querySelector(".nr-none").innerHTML = commandsBlock(error.messages, error.commands, C);
          leave = draw(body.querySelector(".nr-draw"), null, index.questions) ?? null;
          return;
        }
        body.innerHTML = error.none || error.commands?.length ? commandsBlock(error.messages, error.commands ?? [], C)
          : html`<div class="errors" role="alert">${(error.messages ?? [String(error)]).map((x) => html`<p>${x}</p>`)}</div>`;
      });
    }
    redraw();
    watcher.poll();
    return () => {
      alive = false;
      watcher.stop();
      leave?.();
    };
  },
});
