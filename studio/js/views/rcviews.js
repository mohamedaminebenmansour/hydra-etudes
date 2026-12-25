// Réseau depuis la carte: the views of the group (spec_M13 §9, step R9). Carte = editor; the other views show the
// results the engine computed on the server (checks, elevations, demands, EPANET, design, M10 profiles, equipment,
// quantities, deliverables). Nothing is calculated here: values, classes and texts come from the server.

import { carteGet, cartePost } from "../api.js";
import { html, number } from "../format.js";
import { mountLongProfile } from "../viz/longprofile.js";
import { networkMap } from "../viz/netedit.js";
import { mountPlayer } from "../viz/player.js";
import {
  T, backgroundBox, carteView, errorsBlock, fill, kindName, kpis, loadCalc, loadChecks, loadDesign, rc,
  setCarte, sourceName, table, viewMap,
} from "./rcstudy.js";

const m1 = (x) => (typeof x === "number" ? number(x, 1) : "–");
const m2 = (x) => (typeof x === "number" ? number(x, 2) : "–");
const toB64 = (buffer) => {
  let s = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
};

/* Carte (editor) ------------------------------------------------------------------------------ */

function selectionPanel(box, obj, apply) {
  const E = T().editor;
  if (!obj) {
    box.innerHTML = html`<h3>${E.selected_title}</h3><p class="hint">${E.no_selection}</p>`;
    return;
  }
  if (obj.node) {
    const n = obj.node;
    const fields = [["elevation_m", E.field_elevation, n.z, "m"]];
    if (["junction", "standpipe", "connection"].includes(n.kind)) fields.push(["demand_m3_s", E.field_demand, n.demand_l_s, "L/s"]);
    if (n.kind === "reservoir") fields.push(["head_m", E.field_head, n.props.head_m?.value ?? null, "m"]);
    box.innerHTML = html`<h3>${n.name} <span class="hint">${kindName(n.kind)}</span></h3>
      <form class="rc-fields" data-target="${n.id}">${fields.map(([f, label, v, unit]) => html`<label>${label}
        <input type="number" step="any" name="${f}" data-unit="${unit}" value="${v ?? ""}"></label>`)}
        <button type="submit">${E.apply}</button></form>
      <p class="hint">${T().common.col_source} : ${sourceName(n.z_source)}</p>`;
  } else {
    const p = obj.pipe;
    box.innerHTML = html`<h3>${p.name}</h3><p class="hint">${fill(E.length, { l: number(p.length_m, 1) })} ${p.length_study ? E.length_study : ""}</p>
      <form class="rc-fields" data-target="${p.id}">
        <label>${E.field_de}<select name="de_mm">${rc.data.meta.de_catalogue_mm.map((d) => html`<option ${d === p.de_mm ? "selected" : ""}>${d}</option>`)}</select></label>
        <label>${E.field_pn}<input type="number" step="any" name="pn_bar" value="${p.pn_bar}"></label>
        <button type="submit">${E.apply}</button></form>
      <p class="hint">${T().common.col_source} : ${sourceName(p.section_source)}</p>`;
  }
  box.querySelector("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    for (const input of form.querySelectorAll("input, select")) {
      if (input.value === "" || input.defaultValue === input.value && input.tagName === "INPUT") continue;
      const value = input.tagName === "SELECT" ? Number(input.value) : Number(input.value);
      if (!(await apply({ op: "set", target: form.dataset.target, field: input.name, value, unit: input.dataset.unit || null }))) return;
    }
  });
}

function planTool(box, map, refresh) {
  const P = T().plan;
  const meta = rc.data.meta.plan;
  box.innerHTML = html`<details class="card rc-plan"><summary><strong>${P.title}</strong></summary>
    <p class="hint">${P.hint}</p>
    <p><label class="button">${P.file}<input type="file" accept="image/png,image/jpeg" hidden></label>
      <button type="button" class="rc-plan-fit" disabled>${P.fit}</button> <button type="button" class="rc-plan-clear">${P.clear}</button>
      <label>${P.opacity} <input type="range" min="0.1" max="1" step="0.1" value="0.6" class="rc-plan-opacity"></label></p>
    <p class="hint rc-plan-state" role="status"></p><div class="rc-plan-errors"></div>
    <div class="rc-plan-image"></div></details>`;
  const pairs = [];
  let pendingPixel = null;
  const state = box.querySelector(".rc-plan-state");
  const imgBox = box.querySelector(".rc-plan-image");
  const fitButton = box.querySelector(".rc-plan-fit");
  const opacity = box.querySelector(".rc-plan-opacity");
  const show = () => {
    const plan = rc.data.plan;
    fitButton.disabled = pairs.length < meta.min_points || pairs.length > meta.max_points;
    const f = plan?.fit;
    state.textContent = [fill(P.pairs, { n: pairs.length }), pendingPixel ? P.pick_map : plan ? P.pick_image : "",
      f ? fill(P.result, { kind: P.kinds[f.kind], scale: number(f.scale_m_per_px, 3), rms: number(f.rms_m, 2), limit: number(meta.residual_warn_m) }) : ""]
      .filter(Boolean).join(" ");
    if (plan && !imgBox.querySelector("img")) {
      imgBox.innerHTML = html`<img src="${plan.url}" alt="${plan.name}" class="rc-plan-img">`;
    }
    if (!plan) imgBox.innerHTML = "";
    map.setPlan(plan?.fit ? plan : null, Number(opacity.value));
  };
  box.querySelector("input[type=file]").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = async () => {
      URL.revokeObjectURL(url);
      try {
        const d = await cartePost("/plan", { name: file.name, mime: file.type, width: img.naturalWidth, height: img.naturalHeight,
          content_b64: toB64(await file.arrayBuffer()) });
        setCarte(d);
        pairs.length = 0;
        imgBox.innerHTML = "";
        show();
      } catch (error) {
        box.querySelector(".rc-plan-errors").innerHTML = errorsBlock(error);
      }
    };
    img.src = url;
  });
  imgBox.addEventListener("click", (event) => { // a pixel of the image, then its place on the map
    const img = event.target.closest("img");
    if (!img || pairs.length >= meta.max_points) return;
    const r = img.getBoundingClientRect();
    pendingPixel = [((event.clientX - r.left) / r.width) * img.naturalWidth, ((event.clientY - r.top) / r.height) * img.naturalHeight];
    show();
    map.pick((spec) => {
      pairs.push({ pixel: pendingPixel, point: spec });
      pendingPixel = null;
      show();
    });
  });
  fitButton.addEventListener("click", async () => {
    try {
      setCarte(await cartePost("/plan/fit", { pixels: pairs.map((x) => x.pixel), points: pairs.map((x) => x.point) }));
      box.querySelector(".rc-plan-errors").innerHTML = "";
      show();
    } catch (error) {
      box.querySelector(".rc-plan-errors").innerHTML = errorsBlock(error);
    }
  });
  box.querySelector(".rc-plan-clear").addEventListener("click", async () => {
    setCarte(await cartePost("/plan/clear", {}));
    pairs.length = 0;
    show();
    refresh();
  });
  opacity.addEventListener("input", show);
  show();
}

async function drawCarte(body, d) {
  const E = T().editor;
  const tools = Object.entries(E.tools);
  body.innerHTML = html`
    <div class="card rc-toolbar" role="toolbar" aria-label="${E.tools_label}">
      <fieldset class="segmented rc-tools"><legend class="visually-hidden">${E.tools_label}</legend>
        ${tools.map(([k, label], i) => html`<label><input type="radio" name="rc-tool" value="${k}" ${i === 0 ? "checked" : ""}><span>${label}</span></label>`)}</fieldset>
      <label class="rc-kind" hidden>${E.kind_label} <select>${rc.data.meta.node_kinds.map((k) => html`<option value="${k}" ${k === "standpipe" ? "selected" : ""}>${kindName(k)}</option>`)}</select></label>
      <span class="rc-buttons"><button type="button" data-do="undo">${E.undo}</button> <button type="button" data-do="redo">${E.redo}</button>
        <button type="button" data-do="renumber">${E.renumber}</button> <button type="button" class="primary" data-do="save">${E.save}</button>
        <button type="button" data-do="demo">${E.demo}</button>
        <label class="button">${E.import}<input type="file" class="rc-import" hidden title="${E.import_hint}"></label>
        <a class="button" href="/api/carte/project.json" download>${E.download}</a>
        <label><input type="checkbox" class="rc-labels" checked> ${E.labels}</label></span>
      <p class="hint rc-hint" role="status"></p>
    </div>
    <div class="rc-notes" role="status" aria-live="polite"></div>
    <div class="rc-editor"><div class="rc-map-box"></div><aside class="card rc-side"></aside></div>
    <div class="rc-bg-box"></div><div class="rc-plan-box"></div>
    <p class="hint rc-summary"></p>`;
  const $ = (s) => body.querySelector(s);
  let busy = false;
  const map = networkMap($(".rc-map-box"), { meta: d.meta, project: d.project, editable: true, height: 560,
    onEdit: (b) => apply(b), onSelect: (obj) => selectionPanel($(".rc-side"), obj, apply),
    onTileError: () => { const e = body.querySelector(".rc-tile-error"); if (e) e.textContent = T().map.tiles_failed; } });
  backgroundBox($(".rc-bg-box"), map);
  const show = (data, notes = data.notes) => {
    setCarte(data);
    map.update(data.project);
    $(".rc-notes").innerHTML = html`${(notes ?? []).map((n) => html`<p class="hint">${n}</p>`)}`;
    body.querySelector("[data-do=undo]").disabled = !data.can_undo;
    body.querySelector("[data-do=redo]").disabled = !data.can_redo;
    $(".rc-summary").textContent = `${fill(E.summary, { nodes: data.project.nodes.length, pipes: data.project.pipes.length,
      length: number(data.project.length_m, 0) })}${data.saved_file ? ` · ${data.saved_file}` : ""}`;
  };
  async function apply(b, path = "/edit") {
    if (busy) return false;
    busy = true;
    $(".rc-notes").innerHTML = html`<p class="hint loading">${E.working}</p>`;
    try {
      show(await cartePost(path, b));
      return true;
    } catch (error) {
      $(".rc-notes").innerHTML = errorsBlock(error);
      return false;
    } finally {
      busy = false;
    }
  }
  const setTool = (tool) => {
    map.setMode(tool, $(".rc-kind select").value);
    $(".rc-kind").hidden = tool !== "node";
    $(".rc-hint").textContent = fill(E.hints[tool], { px: d.meta.snap.px, m: number(d.meta.snap.m) });
  };
  $(".rc-tools").addEventListener("change", (event) => setTool(event.target.value));
  $(".rc-kind select").addEventListener("change", () => setTool("node"));
  $(".rc-labels").addEventListener("change", (event) => map.setLabels(event.target.checked));
  body.querySelector(".rc-buttons").addEventListener("click", (event) => {
    const what = event.target.closest("[data-do]")?.dataset.do;
    if (what === "undo" || what === "redo" || what === "save" || what === "demo") apply({}, `/${what}`);
    if (what === "renumber") apply({ op: "renumber" });
    if (what === "demo") setTimeout(() => map.fit(), 0);
  });
  $(".rc-import").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    if (await apply({ name: file.name, content_b64: toB64(await file.arrayBuffer()) }, "/import")) map.fit();
    event.target.value = "";
  });
  planTool($(".rc-plan-box"), map, () => map.update(rc.data.project));
  selectionPanel($(".rc-side"), null, apply);
  setTool("select");
  show(d);
  return () => map.remove();
}

/* Contrôles ------------------------------------------------------------------------------------ */

async function drawControles(body, d, redraw) {
  const C = T().checks;
  const c = await loadChecks();
  body.innerHTML = html`<p class="rc-counts">${fill(C.counts, { failure: c.counts.failure ?? 0, warning: c.counts.warning ?? 0, info: c.counts.info ?? 0 })}</p>
    ${c.findings.length ? table([[C.col_severity], [C.col_message], [C.col_fix], [""]], c.findings.map((f) => html`<tr class="sev-${f.severity}" data-row="${f.id}">
      <td><span class="badge ${f.severity === "failure" ? "error" : f.severity === "warning" ? "warning" : "engine"}">${T().severity[f.severity]}</span></td>
      <td><button type="button" class="link" data-zoom="${f.id}">${f.message}</button><br><span class="hint">${c.explanations[f.code]}</span></td>
      <td>${f.fix}</td>
      <td>${f.action ? html`<button type="button" class="primary" data-fix="${f.id}">${C.fix}</button>` : ""}</td></tr>`))
      : html`<p class="verdict ok">${C.none}</p>`}
    <div class="rc-view-map"></div><div class="rc-fix-errors"></div>`;
  const map = viewMap(body.querySelector(".rc-view-map"), d.project);
  body.addEventListener("click", async (event) => {
    const z = event.target.closest("[data-zoom]")?.dataset.zoom;
    const fx = event.target.closest("[data-fix]")?.dataset.fix;
    if (z) {
      const f = c.findings.find((x) => x.id === z);
      if (f?.objects[0]) map.select(f.objects[0]);
      if (f?.location) map.zoomTo({ lonlat: f.location_lonlat, xy: f.location });
      body.querySelector(".rc-view-map").scrollIntoView({ block: "nearest" });
    }
    if (fx) {
      const f = c.findings.find((x) => x.id === fx);
      try {
        const out = await cartePost("/fix", { action: f.action });
        setCarte(out);
        rc.checks = out.checks;
        redraw();
      } catch (error) {
        body.querySelector(".rc-fix-errors").innerHTML = errorsBlock(error);
      }
    }
  });
  return () => map.remove();
}

/* Altitudes ------------------------------------------------------------------------------------ */

async function drawAltitudes(body, d, redraw) {
  const A = T().elevations;
  const e = await carteGet("/elevations");
  body.innerHTML = html`
    <div class="card rc-dem">
      ${e.local_files.length ? html`<p><label>${A.local} <select class="rc-grid">${e.local_files.map((f) => html`<option>${f}</option>`)}</select></label>
        <button type="button" data-source="local">${A.local}</button></p>` : html`<p class="hint">${A.local_none}</p>`}
      <p><button type="button" data-source="copernicus">${A.copernicus}</button></p><p class="hint">${A.copernicus_consent}</p>
      ${e.opentopography ? html`<p><button type="button" data-source="opentopography">${A.online}</button></p><p class="hint">${A.online_consent}</p>`
        : html`<p class="hint">${A.online_disabled}</p>`}
      <div class="rc-dem-result" role="status"></div></div>
    ${e.missing.length ? html`<p class="verdict warning">${fill(A.missing, { names: e.missing.join(", ") })}</p>` : ""}
    ${table([[T().common.col_name], [T().common.col_kind], [A.col_z, "num"], [T().common.col_source]], e.rows.map((r) => html`<tr>
      <td>${r.name}</td><td>${kindName(r.kind)}</td><td class="num mono">${m2(r.z)}</td><td>${sourceName(r.source)}</td></tr>`))}
    <div class="rc-view-map"></div>`;
  const map = viewMap(body.querySelector(".rc-view-map"), d.project);
  body.querySelector(".rc-dem").addEventListener("click", async (event) => { // the only elevation requests: here, after a click
    const source = event.target.closest("[data-source]")?.dataset.source;
    if (!source) return;
    event.target.disabled = true;
    const out = body.querySelector(".rc-dem-result");
    out.innerHTML = html`<p class="hint loading">${T().common.loading}</p>`;
    try {
      const r = await cartePost("/elevations", { source, file: body.querySelector(".rc-grid")?.value });
      setCarte(await carteGet());
      out.innerHTML = html`<p class="hint">${fill(A.done, { grid: r.grid, outside: r.outside.length ? r.outside.join(", ") : "0" })}</p>`;
      setTimeout(redraw, 1200);
    } catch (error) {
      out.innerHTML = errorsBlock(error);
      event.target.disabled = false;
    }
  });
  return () => map.remove();
}

/* Demandes ------------------------------------------------------------------------------------- */

async function drawDemandes(body, d) {
  const D = T().demands;
  const q = await carteGet("/demands");
  body.innerHTML = html`<p class="rc-counts">${fill(D.total, { q: number(q.total_l_s, 2), n: q.rows.length })} · ${fill(D.zones, { n: q.zones })}</p>
    <p class="hint">${D.note}</p>
    ${table([[T().common.col_name], [T().common.col_kind], [D.col_q, "num"], [T().common.col_source]], q.rows.map((r) => html`<tr>
      <td>${r.name}</td><td>${kindName(r.kind)}</td><td class="num mono">${number(r.l_s, 3)}</td><td>${sourceName(r.source)} <span class="hint">${r.note}</span></td></tr>`))}
    <div class="rc-view-map"></div>`;
  const byId = new Map(q.rows.map((r) => [r.id, r]));
  const map = viewMap(body.querySelector(".rc-view-map"), d.project);
  map.setStyle({ node: (n) => ({ cls: byId.has(n.id) ? "demand" : "", label: byId.has(n.id) ? `${n.name} · ${number(byId.get(n.id).l_s, 2)} L/s` : n.name }),
    pipe: (p) => ({ cls: "", label: p.name }) });
  return () => map.remove();
}

/* Calcul --------------------------------------------------------------------------------------- */

async function drawCalcul(body, d) {
  const K = T().calcul;
  const r = await loadCalc();
  let scase = "peak";
  let colour = "pressure";
  let hour = 0;
  body.innerHTML = html`<div class="card aep-bar rc-bar">
      <fieldset class="segmented"><legend>${K.case_label}</legend>${Object.entries(K.cases).map(([k, v]) => html`
        <label><input type="radio" name="rc-case" value="${k}" ${k === scase ? "checked" : ""}><span>${v}</span></label>`)}</fieldset>
      <fieldset class="segmented rc-colour"><legend>${K.colour_label}</legend>${Object.entries(K.colour).map(([k, v]) => html`
        <label><input type="radio" name="rc-colour" value="${k}" ${k === colour ? "checked" : ""}><span>${v}</span></label>`)}</fieldset>
      <p class="hint rc-limits"></p></div>
    <div class="player rc-player" hidden></div>
    <div class="rc-case-state"></div>
    <div class="rc-view-map"></div>
    <ul class="legend rc-legend"></ul>
    <div class="rc-alerts"></div>
    <p class="hint">${fill(T().common.runtime, { s: number(r.runtime_s, 2) })} · ${fill(T().common.steps, { n: r.n_steps })}</p>`;
  const map = viewMap(body.querySelector(".rc-view-map"), d.project, { height: 480 });
  const player = body.querySelector(".rc-player");
  let control = null;
  const legend = () => {
    const cls = T().classes;
    body.querySelector(".rc-legend").innerHTML = colour === "pressure" || scase === "extended"
      ? html`${Object.entries(cls.node).map(([k, v]) => html`<li><i class="rc-dot ${k}"></i>${v}</li>`)}`
      : html`${Object.entries(cls.pipe).map(([k, v]) => html`<li><i class="line rc-line ${k}"></i>${v}</li>`)}`;
  };
  const paint = () => {
    const c = r.cases[scase];
    const box = body.querySelector(".rc-case-state");
    const alerts = c.alerts ?? [];
    body.querySelector(".rc-alerts").innerHTML = alerts.length ? html`<details class="card"><summary>${fill(K.alerts, { n: alerts.length })}</summary>
      <ul>${alerts.map((a) => html`<li><strong>${T().severity[a.severity] ?? a.severity}</strong> ${a.message}
        <span class="hint">${r.explanations[a.code] ?? ""}</span></li>`)}</ul></details>` : "";
    if (!c.valid) { // never shown as a result
      box.innerHTML = html`<p class="verdict error" role="alert">${fill(K.invalid, { reason: c.invalid_reason })}</p>`;
      map.setStyle({ node: (n) => ({ cls: "", label: n.name }), pipe: (p) => ({ cls: "", label: p.name }) });
      return;
    }
    box.innerHTML = "";
    const L = c.limits;
    body.querySelector(".rc-limits").textContent = fill(K.limits, { pmin: m1(L.p_min), pmax: m1(L.p_max), vmin: m2(L.v_min), vmax: m2(L.v_max) });
    if (scase === "extended") {
      const h = Math.min(hour, c.hours.length - 1);
      map.setStyle({
        node: (n) => {
          const s = c.nodes[n.id];
          return { cls: s?.cls[h] ? `p-${s.cls[h]}` : "", label: s ? `${n.name} · ${m1(s.p_m[h])} m` : n.name };
        },
        pipe: (p) => ({ cls: "", label: c.pipes[p.id] ? `${p.name} · ${m2(c.pipes[p.id][h])} L/s` : p.name }),
      });
    } else {
      map.setStyle({
        node: (n) => {
          const s = c.nodes[n.id];
          return { cls: s?.cls && colour === "pressure" ? `p-${s.cls}` : "", label: s ? `${n.name} · ${m1(s.p_m)} m` : n.name };
        },
        pipe: (p) => {
          const s = c.pipes[p.id];
          return { cls: s && colour === "velocity" ? `v-${s.cls}` : "",
            label: s ? `${p.name} · DE ${number(p.de_mm)} · ${m2(s.v_m_s)} m/s · ${m2(s.q_l_s)} L/s` : p.name };
        },
      });
    }
    legend();
  };
  const showCase = () => {
    player.hidden = scase !== "extended";
    body.querySelector(".rc-colour").hidden = scase === "extended";
    control?.stop();
    control = null;
    const c = r.cases.extended;
    if (scase === "extended" && c.valid) {
      control = mountPlayer(player, { max: c.hours.length - 2, start: 0, rate: 2, unit: "h", label: K.slider,
        text: (t) => fill(K.hour, { h: t }), draw: (t) => {
          const h = Math.floor(t);
          if (h !== hour) { hour = h; paint(); }
        } });
    }
    paint();
  };
  body.querySelector(".rc-bar").addEventListener("change", (event) => {
    if (event.target.name === "rc-case") scase = event.target.value;
    if (event.target.name === "rc-colour") colour = event.target.value;
    hour = 0;
    showCase();
  });
  showCase();
  return () => {
    control?.stop();
    map.remove();
  };
}

/* Dimensionnement ------------------------------------------------------------------------------ */

async function drawDimension(body, d) {
  const G = T().design;
  const r = await loadDesign();
  if (r.stopped || !r.sections) {
    body.innerHTML = html`<p class="verdict error" role="alert">${T().common.stopped} : ${r.stopped ?? T().common.blocking}</p>`;
    return null;
  }
  const changed = r.sections.filter((s) => s.de_after !== s.de_before);
  const last = new Map(r.iterations.map((x) => [x.pipe_id, x]));
  const checksOk = r.checks.filter((c) => c.ok).length;
  body.innerHTML = html`${kpis([
      [G.kpi_iterations, `${r.n_iterations} (${r.converged ? G.converged : G.not_converged})`],
      [G.kpi_changed, `${r.summary.n_upsized} / ${r.summary.n_downsized}`],
      [G.kpi_cost, `${number(r.total_cost, 0)} ${r.currency}`, "demo"],
      [G.kpi_status, `${checksOk} / ${r.checks.length}`, checksOk < r.checks.length ? "error" : "ok"]])}
    <p class="hint">${r.price_label}</p>
    <h2 class="section">${G.before_after}</h2>
    ${table([[G.col_pipe], [G.col_before, "num"], [G.col_after, "num"], [G.col_reason]], r.sections.map((s) => html`<tr class="${s.de_after !== s.de_before ? "changed" : ""}">
      <td>${s.pipe}</td><td class="num mono">DE ${number(s.de_before)} PN ${number(s.pn_before)}</td>
      <td class="num mono"><strong>DE ${number(s.de_after)}</strong> PN ${number(s.pn_after)}</td><td>${last.get(s.id)?.reason ?? ""}</td></tr>`))}
    ${r.upsizing.length ? html`<h2 class="section">${G.upsizing}</h2>${table([[G.col_pipe], [G.col_before, "num"], [G.col_after, "num"], [G.col_reason]],
      r.upsizing.map((u) => html`<tr><td>${u.pipe}</td><td class="num mono">DE ${number(u.de_before_mm)}</td><td class="num mono">DE ${number(u.de_after_mm)}</td><td>${u.reason}</td></tr>`))}` : ""}
    ${r.optimisation ? html`<h2 class="section">${G.options}</h2>${table([[G.col_option], [G.col_cost, "num"], [G.col_margin, "num"]],
      r.optimisation.options.map((o) => html`<tr class="${o.is_design ? "changed" : ""}"><td>${o.label}${o.is_design ? html` <span class="badge engine">${G.design_option}</span>` : ""}</td>
        <td class="num mono">${number(o.cost, 0)} ${r.currency}</td><td class="num mono">${m2(o.min_margin_m)}</td></tr>`))}` : ""}
    <h2 class="section">${G.checks}</h2>
    ${table([[G.col_pipe], [T().common.col_value, "num"], [""]], r.checks.map((c) => html`<tr><td>${c.title} <span class="hint mono">${c.id}</span></td>
      <td class="num mono">${m2(c.lhs)} / ${m2(c.rhs)} ${c.unit}</td><td><span class="badge ${c.ok ? "ok" : "error"}">${c.ok ? "✔" : "✘"}</span></td></tr>`))}
    ${r.messages.length ? html`<details class="card"><summary>${G.messages} (${r.messages.length})</summary><ul>${r.messages.map((x) => html`<li>${x}</li>`)}</ul></details>` : ""}
    <p class="hint">${G.map_note}</p><div class="rc-view-map rc-design-map"></div>`;
  const changedIds = new Set(changed.map((s) => s.id));
  const map = viewMap(body.querySelector(".rc-view-map"), r.project);
  map.setStyle({ node: (n) => ({ cls: "", label: n.name }),
    pipe: (p) => ({ cls: changedIds.has(p.id) ? "changed" : "", label: `${p.name} · DE ${number(p.de_mm)} PN ${number(p.pn_bar)}` }) });
  return () => map.remove();
}

/* Profils (M10 view) --------------------------------------------------------------------------- */

async function drawProfils(body) {
  const F = T().profiles;
  const r = await loadDesign();
  if (!r.sections) {
    body.innerHTML = html`<p class="verdict error">${T().common.stopped} : ${r.stopped ?? T().common.blocking}</p>`;
    return null;
  }
  body.innerHTML = html`<p><label>${F.choose} <select class="rc-pipe">${r.sections.map((s) => html`<option value="${s.id}">${s.pipe} (DE ${number(s.de_after)} PN ${number(s.pn_after)})</option>`)}</select></label></p>
    <div class="rc-profile"></div>`;
  const box = body.querySelector(".rc-profile");
  const show = async () => {
    box.innerHTML = html`<p class="hint loading">${T().common.loading}</p>`;
    try {
      const p = await carteGet(`/profile/${encodeURIComponent(body.querySelector(".rc-pipe").value)}`);
      box.innerHTML = html`<p class="hint">${p.labels.plan ?? ""} — ${p.verdict?.text ?? ""}</p><div class="lp-box card"></div>`;
      mountLongProfile(box.querySelector(".lp-box"), p, { bands: true, height: 300 });
    } catch (error) {
      box.innerHTML = error.messages ? html`<p class="hint">${F.none}</p>${errorsBlock(error)}` : errorsBlock(error);
    }
  };
  body.querySelector(".rc-pipe").addEventListener("change", show);
  await show();
  return null;
}

/* Équipements & PN ----------------------------------------------------------------------------- */

async function drawEquipements(body) {
  const Q = T().equipment;
  const r = await loadDesign();
  if (!r.pipes) {
    body.innerHTML = html`<p class="verdict error">${T().common.stopped} : ${r.stopped ?? T().common.blocking}</p>`;
    return null;
  }
  body.innerHTML = html`${table([[T().design.col_pipe], [Q.col_de, "num"], [Q.col_pn, "num"], [Q.col_pn_reason], [Q.col_pstat, "num"], [Q.col_vent, "num"], [Q.col_vid, "num"], [Q.col_hammer]],
      r.pipes.map((p) => html`<tr><td>${p.pipe}</td><td class="num mono">${number(p.de_mm)}</td><td class="num mono">${number(p.pn_bar)}</td>
        <td>${p.pn_reason}</td><td class="num mono">${m1(p.P_stat_max_m)}</td><td class="num">${p.n_ventouses}</td><td class="num">${p.n_vidanges}</td>
        <td>${p.water_hammer || "–"}</td></tr>`))}
    <h2 class="section">${Q.protections}</h2>
    ${r.protections.length ? table([[Q.col_type], [T().design.col_pipe], [Q.col_pk, "num"], [Q.col_level, "num"], [T().design.col_reason]],
      r.protections.map((x) => html`<tr><td>${Q.protection_kinds[x.kind] ?? x.kind}</td><td>${x.pipe}</td><td class="num mono">${m1(x.pk_m)}</td>
        <td class="num mono">${m2(x.level_m)}</td><td>${x.text}</td></tr>`)) : html`<p class="hint">${Q.no_protection}</p>`}`;
  return null;
}

/* Quantités & coût ----------------------------------------------------------------------------- */

async function drawQuantites(body) {
  const Q = T().quantities;
  const r = await loadDesign();
  if (!r.quantities) {
    body.innerHTML = html`<p class="verdict error">${T().common.stopped} : ${r.stopped ?? T().common.blocking}</p>`;
    return null;
  }
  body.innerHTML = html`<p class="rc-counts"><span class="badge warning">${T().common.demo}</span> ${fill(Q.total, { cost: number(r.total_cost, 0), currency: r.currency, label: r.price_label })}</p>
    ${r.quantities.map((line) => html`<h2 class="section">${line.label} <span class="hint">${number(line.length_m, 0)} m · ${number(line.total, 0)} ${r.currency}</span></h2>
      ${table([[Q.col_item], [Q.col_unit], [Q.col_qty, "num"], [Q.col_price, "num"], [Q.col_amount, "num"]], line.rows.map((x) => html`<tr>
        <td>${x.label}</td><td>${x.unit}</td><td class="num mono">${number(x.quantity)}</td><td class="num mono">${number(x.unit_price)}</td>
        <td class="num mono">${number(x.amount, 0)}</td></tr>`))}`)}`;
  return null;
}

/* Livrables ------------------------------------------------------------------------------------ */

async function drawLivrables(body, d, redraw) {
  const L = T().deliverables;
  const list = await carteGet("/outputs");
  body.innerHTML = html`<p><button type="button" class="primary rc-run">${L.run}</button></p>
    <div class="rc-run-state" role="status"></div>
    ${list.files.length ? html`<p class="hint">${fill(L.folder, { folder: list.folder })}</p>
      ${table([[L.col_file], [L.col_size, "num"], [""]], list.files.map((f) => html`<tr><td>${f.label} <span class="hint mono">${f.name}</span></td>
        <td class="num">${number(f.size / 1024, 0)} Ko</td><td><a class="button" href="${f.url}" download="${f.name}">${L.download}</a></td></tr>`))}`
      : html`<p class="hint">${L.none}</p>`}`;
  body.querySelector(".rc-run").addEventListener("click", async (event) => { // writes outputs/reseau-carte-<name>/ on this click only
    event.target.disabled = true;
    const state = body.querySelector(".rc-run-state");
    state.innerHTML = html`<p class="hint loading">${L.running}</p>`;
    try {
      await cartePost("/outputs", {});
      redraw();
    } catch (error) {
      state.innerHTML = errorsBlock(error);
      event.target.disabled = false;
    }
  });
  return null;
}

export const carte = carteView("carte", drawCarte);
export const controles = carteView("controles", drawControles);
export const altitudes = carteView("altitudes", drawAltitudes);
export const demandes = carteView("demandes", drawDemandes);
export const calcul = carteView("calcul", drawCalcul);
export const dimensionnement = carteView("dimensionnement", drawDimension);
export const profils = carteView("profils", drawProfils);
export const equipements = carteView("equipements", drawEquipements);
export const quantites = carteView("quantites", drawQuantites);
export const livrables = carteView("livrables", drawLivrables);
