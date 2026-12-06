// Étude AEP, réseau – carte (spec_M11 §4): the network on a background map, when the nodes have a position
// (data/real/<projet>/nodes_xy.csv, lat / lon WGS 84); without position, only the area of the project.
// Owner's rule (PROGRESS « Carte »): nothing is asked to the internet before the click on the button, at each
// opening of the view. The click loads Leaflet (pinned version, checked by its SRI hash) and the tiles.
// Addresses, hashes, attributions, classes and area come from the JSON meta.map (config etude_aep.yaml
// `studio.map` and the project `area`), the texts from ui_fr.yaml etude_aep.carte: none is written here.

import { checkEtudeElevation, getEtudeNetwork, saveEtudeNodes } from "../api.js";
import { html, number } from "../format.js";
import { setEtude, state } from "../state.js";
import { inspect, model } from "./aepschema.js";
import { segmented } from "./netparts.js";

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");
const m2 = (x) => number(x, 2);

// own icons (no image asked to a server): reservoir = a tank on its tower, standpipe = a borne-fontaine
const ICONS = {
  reservoir: { size: [30, 34], anchor: [15, 32], svg: html`<svg width="30" height="34" viewBox="0 0 30 34" aria-hidden="true">
    <path class="tower" d="M11 18L8 32M19 18L22 32M9.5 25H20.5"/><rect class="tank" x="4" y="4" width="22" height="14" rx="3"/>
    <path class="level" d="M6 11H24"/></svg>` },
  standpipe: { size: [22, 28], anchor: [11, 26], svg: html`<svg width="22" height="28" viewBox="0 0 22 28" aria-hidden="true">
    <rect class="post" x="7" y="3" width="8" height="20" rx="3"/><path class="tap" d="M15 9H19V13"/><path class="base" d="M4 25H18"/>
    </svg>` },
};

let leaflet = null; // promise of window.L, once per page (after a click only)

/** Load the Leaflet CSS and script of the config: pinned URL + integrity, so the browser refuses another file. */
function loadLeaflet(cfg) {
  if (window.L) return Promise.resolve(window.L);
  if (leaflet) return leaflet;
  const add = (tag, attributes) => new Promise((resolve, reject) => {
    const element = document.createElement(tag);
    Object.assign(element, attributes, { crossOrigin: "anonymous", referrerPolicy: "no-referrer" });
    element.dataset.aepLeaflet = cfg.version;
    element.addEventListener("load", resolve);
    element.addEventListener("error", () => {
      element.remove();
      reject(new Error("leaflet"));
    });
    document.head.append(element);
  });
  leaflet = Promise.all([
    add("link", { rel: "stylesheet", href: cfg.css.url, integrity: cfg.css.integrity }),
    add("script", { src: cfg.js.url, integrity: cfg.js.integrity }),
  ]).then(() => window.L).catch((error) => {
    leaflet = null; // another click may try again
    throw error;
  });
  return leaflet;
}

/** Banner of the coordinates: none (area only), some, all. */
export function status(d) {
  const T = d.meta.map.labels;
  const area = d.meta.map.area;
  const placed = d.nodes.filter((n) => n.lat !== null && n.lon !== null);
  const file = d.meta.coordinates_file;
  if (!placed.length) {
    return { kind: "none", title: T.no_coordinates, detail: area ? fill(T.no_coordinates_detail, { file, area: area.label,
      lat: number(area.lat, 2), lon: number(area.lon, 2), radius: number(area.radius_m / 1000) }) : "" };
  }
  const values = { placed: placed.length, total: d.nodes.length, file };
  if (placed.length < d.nodes.length) {
    const missing = d.nodes.filter((n) => !placed.includes(n)).map((n) => n.id).join(", ");
    return { kind: "partial", title: fill(T.partial, values), detail: fill(T.partial_detail, { missing }) };
  }
  return { kind: "complete", title: fill(T.complete, values), detail: "" };
}

function legend(d, m) {
  const T = d.meta.map.labels;
  const S = d.meta.labels;
  const b = d.meta.map.pressure_classes_m.map((x) => number(x));
  const classes = [fill(T.below, { b: b[0] }), ...b.slice(1).map((x, i) => fill(T.between, { a: b[i], b: x })), fill(T.above, { a: b.at(-1) })];
  const rules = [m.limits.min_m !== null ? fill(S.bad_min, { min: number(m.limits.min_m) }) : null,
    m.limits.max_m !== null ? fill(S.bad_max, { max: number(m.limits.max_m) }) : null].filter(Boolean);
  return html`<div class="aep-legends">
    <div><p class="label">${T.legend_nodes}</p><ul class="legend">
      <li><span class="aep-pin reservoir">${ICONS.reservoir.svg}</span>${T.reservoir}</li>
      <li><span class="aep-pin standpipe">${ICONS.standpipe.svg}</span>${T.standpipe}</li>
      <li><i class="n-other"></i>${T.other_node}</li>
      ${rules.map((r) => html`<li><i class="n-bad"></i>${r}</li>`)}</ul></div>
    <div><p class="label">${T.legend_pressure}</p><ul class="legend">${classes.map((c, i) => html`<li><i class="line pressure"
      style="${shade(d, i)}"></i>${c}</li>`)}</ul></div>
  </div>`;
}

const share = (d, i) => `${(100 * i) / d.meta.map.pressure_classes_m.length}%`; // light (low) -> dark (high)
const shade = (d, i) => `--k: ${share(d, i)}`;
const pClass = (d, p) => {
  const i = d.meta.map.pressure_classes_m.findIndex((b) => p < b);
  return i < 0 ? d.meta.map.pressure_classes_m.length : i;
};

function table(rows) {
  return html`<table class="aep-popup-rows">${rows.map(([k, v, u]) => html`<tr><th>${k}</th><td>${v}${u ? ` ${u}` : ""}</td></tr>`)}</table>`;
}

function nodePopup(d, m, n) {
  const T = d.meta.map.labels;
  const R = T.node_rows;
  const c = m.scase;
  return String(html`<div class="aep-popup"><p class="aep-popup-title">${fill(T.node_popup, { id: n.id })}</p>
    ${table([[R.z, m2(n.elevation_m), "m"], [R.h, m2(n.hgl_m[c]), "m"], [R.p, m2(n.pressure_m[c]), "m"], [R.q, number(n.demand_l_s[c], 3), "L/s"]])}
    <button type="button" class="link" data-node="${n.id}">${T.open_steps}</button></div>`);
}

function pipePopup(d, m, p) {
  const T = d.meta.map.labels;
  const R = T.pipe_rows;
  const c = m.scase;
  return String(html`<div class="aep-popup"><p class="aep-popup-title">${fill(T.pipe_popup, { id: p.id, up: p.layout.upstream, down: p.layout.downstream })}</p>
    ${table([[R.l, number(p.length_m, 0), "m"], [R.di, number(p.diam_int_mm), "mm"], [R.de, p.de_mm ?? "–", "mm"], [R.pn, p.pn ?? "–", ""],
      [R.q, number(p.flow_l_s[c], 2), "L/s"], [R.v, number(p.velocity_m_s[c], 2), "m/s"], [R.j, m2(p.headloss_m_per_km[c]), "m/km"]])}
    <button type="button" class="link" data-pipe="${p.id}">${T.open_steps}</button></div>`);
}

const positions = (d) => new Map(d.nodes.filter((n) => n.lat !== null && n.lon !== null).map((n) => [n.id, [n.lat, n.lon]]));

/** Great-circle (haversine) distance in m between two [lat, lon] in degrees, sphere of radius R (config). Same formula
 * as placement.haversine_m on the server (step M11.MAP.L), here only for the live display while placing. */
export function haversine([lat1, lon1], [lat2, lon2], R) {
  const rad = Math.PI / 180;
  const a = Math.sin(((lat2 - lat1) * rad) / 2) ** 2
    + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(Math.min(1, a)));
}

/** Drawn length vs length of the study of every pipe whose two ends are in `pos`; threshold from the config. */
function compare(d, pos) {
  const P = d.meta.map.placement;
  return d.pipes.filter((p) => pos.has(p.from) && pos.has(p.to) && p.length_m > 0).map((p) => {
    const drawn = haversine(pos.get(p.from), pos.get(p.to), P.earth_radius_m);
    const diff = ((drawn - p.length_m) / p.length_m) * 100;
    return { pipe: p, drawn, diff, warn: Math.abs(diff) > P.length_diff_warn_pct };
  });
}

const signed = (x) => {
  const r = Math.round(x);
  return `${r > 0 ? "+" : r < 0 ? "−" : ""}${number(Math.abs(r), 0)}`;
};

/** Leaflet map in `box`; returns {map, draw(scase), setData(d), showNetwork(on), remove()}. */
function leafletMap(L, box, first, onTiles) {
  let d = first;
  const cfg = d.meta.map;
  const T = cfg.labels;
  const map = L.map(box, { zoomControl: true });
  const bases = {};
  cfg.layers.forEach((layer, i) => {
    const tiles = L.tileLayer(layer.url, { maxZoom: layer.max_zoom,
      attribution: String(html`<a href="${layer.attribution_url}" target="_blank" rel="noopener">${layer.attribution}</a>`) });
    tiles.on("tileerror", onTiles);
    bases[layer.name] = tiles;
    if (i === 0) tiles.addTo(map);
  });
  L.control.layers(bases, {}, { collapsed: false }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  const area = L.layerGroup().addTo(map);
  const network = L.layerGroup().addTo(map);
  let at = positions(d);

  function frame() {
    area.clearLayers();
    if (!at.size && cfg.area) { // no position: the area of the project only
      const centre = [cfg.area.lat, cfg.area.lon];
      L.circle(centre, { radius: cfg.area.radius_m, className: "aep-area", interactive: false }).addTo(area);
      L.marker(centre, { icon: L.divIcon({ className: "aep-area-label", html: String(html`<span>${T.area_marker}</span>`), iconSize: null }),
        keyboard: false, interactive: false }).addTo(area);
      map.setView(centre, cfg.area.zoom);
    } else if (at.size) {
      map.fitBounds(L.latLngBounds([...at.values()]), { padding: [cfg.fit_padding_px, cfg.fit_padding_px], maxZoom: 16 });
    }
  }
  frame();

  let shown = null; // case on the map
  function draw(scase) {
    shown = scase;
    if (!map.hasLayer(network)) return; // hidden while placing: drawn again when shown (styles need the elements)
    const m = model(d, scase);
    network.clearLayers();
    for (const p of d.pipes) {
      const [a, b] = [at.get(p.layout.upstream), at.get(p.layout.downstream)];
      if (!a || !b) continue;
      const pressure = m.nodes.get(p.layout.downstream).pressure_m[scase];
      const line = L.polyline([a, b], { className: "aep-line", weight: Math.max(3, p.de_mm * d.meta.display.line_width_px_per_mm_de) })
        .bindPopup(pipePopup(d, m, p)).bindTooltip(fill(T.pipe_popup, { id: p.id, up: p.layout.upstream, down: p.layout.downstream }), { sticky: true })
        .addTo(network);
      line.getElement()?.style.setProperty("--k", share(d, pClass(d, pressure)));
    }
    for (const n of d.nodes) {
      const place = at.get(n.id);
      if (!place) continue;
      const kind = n.type === "reservoir" ? "reservoir" : m.demand(n) ? "standpipe" : null;
      const bad = m.bad(n) ? " bad" : "";
      const marker = kind
        ? L.marker(place, { icon: L.divIcon({ className: `aep-pin ${kind}${bad}`, html: String(ICONS[kind].svg),
          iconSize: ICONS[kind].size, iconAnchor: ICONS[kind].anchor, popupAnchor: [0, -ICONS[kind].anchor[1]] }),
          title: fill(T.node_popup, { id: n.id }), alt: fill(T.node_popup, { id: n.id }) })
        : L.circleMarker(place, { radius: 5, className: `aep-dot${bad}` });
      marker.bindPopup(nodePopup(d, m, n)).addTo(network);
      if (!kind) marker.bindTooltip(fill(T.node_popup, { id: n.id }));
    }
  }

  box.addEventListener("click", (event) => { // « Voir les calculs » in a popup
    const target = event.target.closest(".aep-popup [data-node], .aep-popup [data-pipe]");
    if (target) inspect(d, model(d, state.etudeCase ?? d.meta.labels.default_case), target);
  });
  return {
    map,
    draw,
    saved: () => new Map(at),
    setData(next) { // network read again after a save: new positions
      const before = at.size;
      d = next;
      at = positions(d);
      if (!before || !at.size) frame();
    },
    showNetwork(on) {
      if (on) {
        network.addTo(map);
        if (shown !== null) draw(shown);
      } else network.remove();
    },
    remove: () => map.remove(),
  };
}

/** Tool « Placer les nœuds »: a working copy of the positions, draggable markers, live lines and lengths.
 * Nothing is written before « Enregistrer » (POST, then the network is read again from the server). */
function placementTool(L, view, ui, getData, onSaved) {
  const { map } = view;
  const layer = L.layerGroup();
  let pos = new Map(); // node id -> [lat, lon], working copy
  let selected = null;
  let dirty = false;
  const markers = new Map();
  const lines = new Map();
  const data = () => getData();
  const T = getData().meta.map.labels; // texts of the config: the same after a reload
  const order = () => data().nodes.map((n) => n.id);
  const nextUnplaced = (from) => {
    const ids = order();
    const start = from === null ? 0 : ids.indexOf(from) + 1;
    return [...ids.slice(start), ...ids.slice(0, start)].find((id) => !pos.has(id)) ?? null;
  };

  function hint() {
    const base = selected !== null ? fill(T.place_selected, { id: selected })
      : pos.size === data().nodes.length ? T.place_all_done : T.place_ready_hint;
    ui.hint.textContent = dirty ? `${base} ${T.place_dirty}` : base;
    view.map.getContainer().classList.toggle("selecting", selected !== null);
  }

  function select(id) {
    selected = id;
    markers.forEach((m, k) => m.getElement()?.classList.toggle("selected", k === id));
    panel();
    hint();
  }

  function marker(id) {
    const n = data().nodes.find((x) => x.id === id);
    const type = T.node_types[n.type] ?? n.type;
    const m = L.marker(pos.get(id), { draggable: true, autoPan: true, keyboard: true,
      title: fill(T.pin_tip, { id, type }), alt: fill(T.node_item, { id }),
      icon: L.divIcon({ className: `aep-place-pin ${n.type === "reservoir" ? "reservoir" : ""}`,
        html: String(html`<span>${id}</span>`), iconSize: [26, 26], iconAnchor: [13, 13] }) });
    m.on("drag", (e) => {
      pos.set(id, [e.latlng.lat, e.latlng.lng]);
      dirty = true;
      redraw(false);
    });
    m.on("dragend", () => {
      redraw(true);
      hint();
    });
    m.on("click", () => select(id));
    m.addTo(layer);
    markers.set(id, m);
    m.getElement()?.classList.toggle("selected", id === selected);
  }

  function put(id, latlng) {
    pos.set(id, latlng);
    dirty = true;
    if (markers.has(id)) markers.get(id).setLatLng(latlng);
    else marker(id);
    redraw(true);
    select(nextUnplaced(id));
  }

  /** Lines between placed ends (orange above the threshold), their label, and the panel if `full`. */
  function redraw(full) {
    const d = data();
    const rows = compare(d, pos);
    const shown = new Set();
    for (const r of rows) {
      const p = r.pipe;
      const ends = [pos.get(p.from), pos.get(p.to)];
      const label = `${signed(r.diff)} %`;
      const tip = fill(T.diff_tip, { id: p.id, drawn: number(r.drawn, 0), real: number(p.length_m, 0), diff: signed(r.diff) });
      let line = lines.get(p.id);
      if (!line) {
        line = L.polyline(ends, { className: "aep-place-line", interactive: false }).addTo(layer);
        line.bindTooltip(label, { permanent: true, direction: "center", className: "aep-diff", interactive: false });
        lines.set(p.id, line);
      } else {
        line.setLatLngs(ends);
        line.setTooltipContent(label);
        line.getTooltip()?.setLatLng(line.getCenter());
      }
      line.getElement()?.classList.toggle("warn", r.warn);
      line.getElement()?.setAttribute("aria-label", tip);
      line.getTooltip()?.getElement()?.classList.toggle("warn", r.warn);
      line.getTooltip()?.getElement()?.setAttribute("title", tip);
      shown.add(p.id);
    }
    for (const [id, line] of lines) {
      if (!shown.has(id)) {
        line.remove();
        lines.delete(id);
      }
    }
    lines.forEach((line) => line.bringToBack());
    if (full) panel(rows);
    else table(rows);
  }

  function table(rows = compare(data(), pos)) {
    const d = data();
    const C = T.lengths_cols;
    const missing = d.pipes.length - rows.length;
    ui.lengths.innerHTML = html`
      <h3>${T.lengths_title}</h3>
      <p class="hint">${fill(T.lengths_hint, { pct: number(d.meta.map.placement.length_diff_warn_pct) })}</p>
      ${rows.length ? html`<table class="aep-lengths"><thead><tr><th scope="col">${C.pipe}</th><th scope="col">${C.ends}</th>
        <th scope="col">${C.drawn}</th><th scope="col">${C.real}</th><th scope="col">${C.diff}</th></tr></thead>
        <tbody>${rows.map((r) => html`<tr class="${r.warn ? "warn" : ""}" data-pipe-row="${r.pipe.id}"><th scope="row">${r.pipe.id}</th>
          <td>${r.pipe.from} → ${r.pipe.to}</td><td>${number(r.drawn, 0)}</td><td>${number(r.pipe.length_m, 0)}</td>
          <td>${signed(r.diff)} %</td></tr>`)}</tbody></table>` : html`<p class="hint">${T.lengths_none}</p>`}
      ${rows.length && missing ? html`<p class="hint">${fill(T.lengths_missing, { n: missing })}</p>` : ""}`;
  }

  function panel(rows) {
    const d = data();
    ui.nodes.innerHTML = html`
      <h3>${fill(T.nodes_title, { placed: pos.size, total: d.nodes.length })}</h3>
      <ul class="aep-node-list">${d.nodes.map((n) => html`<li><button type="button" data-place-node="${n.id}"
        class="${pos.has(n.id) ? "placed" : ""}" aria-pressed="${n.id === selected ? "true" : "false"}">
        <span class="id">${fill(T.node_item, { id: n.id })}</span><span class="type">${T.node_types[n.type] ?? n.type}</span>
        <span class="state">${pos.has(n.id) ? T.node_placed : T.node_not_placed}</span></button></li>`)}</ul>
      <button type="button" class="aep-place-centre">${T.place_centre}</button>`;
    ui.nodes.querySelector(".aep-place-centre").disabled = selected === null;
    table(rows);
  }

  function onMap(event) {
    if (selected !== null) put(selected, [event.latlng.lat, event.latlng.lng]);
  }

  ui.nodes.addEventListener("click", (event) => {
    const item = event.target.closest("[data-place-node]");
    if (item) {
      select(item.dataset.placeNode);
      return;
    }
    if (event.target.closest(".aep-place-centre") && selected !== null) {
      const c = map.getCenter();
      put(selected, [c.lat, c.lng]);
    }
  });

  function open() {
    pos = view.saved(); // last saved state (positions read from the server)
    dirty = false;
    ui.errors.innerHTML = "";
    layer.clearLayers();
    markers.clear();
    lines.clear();
    view.showNetwork(false);
    layer.addTo(map);
    order().filter((id) => pos.has(id)).forEach(marker);
    map.on("click", onMap);
    ui.setMode(true);
    map.invalidateSize();
    redraw(true);
    select(nextUnplaced(null));
  }

  function close() {
    map.off("click", onMap);
    layer.remove();
    selected = null;
    view.map.getContainer().classList.remove("selecting");
    view.showNetwork(true);
    ui.setMode(false);
    map.invalidateSize();
  }

  function cancel() {
    close(); // the working copy is dropped: the map shows the saved positions again
    ui.hint.textContent = T.cancelled;
  }

  async function save() {
    const body = { placed_by: ui.placedBy.value, nodes: order().filter((id) => pos.has(id))
      .map((id) => ({ node: id, lat: pos.get(id)[0], lon: pos.get(id)[1] })) };
    ui.save.disabled = true;
    ui.cancel.disabled = true;
    ui.errors.innerHTML = "";
    ui.hint.textContent = T.saving;
    try {
      const done = await onSaved(body);
      if (!done) return; // view left meanwhile
      close();
      ui.hint.textContent = done.message;
    } catch (err) {
      if (!err.messages) console.error(err);
      ui.errors.innerHTML = html`<div class="errors" role="alert"><p>${T.save_failed}</p>${(err.messages ?? [String(err)]).map((x) => html`<p>${x}</p>`)}</div>`;
      hint();
    } finally {
      ui.save.disabled = false;
      ui.cancel.disabled = false;
    }
  }

  return { open, cancel, save };
}

/** Result of the elevation check: message, table (orange rows above the threshold of the config), source. */
function elevationResult(T, r) {
  const E = T.elevation;
  const C = E.cols;
  const m1 = (x) => (x === null ? E.no_value : number(x, 1));
  const dz = (x) => (x === null ? E.no_value : `${x > 0 ? "+" : x < 0 ? "−" : ""}${number(Math.abs(x), 1)}`);
  return html`<p class="${r.ok ? "hint" : "aep-elev-message"}" role="status">${r.message}</p>
    ${r.rows.length ? html`<table class="aep-lengths aep-elev-table"><thead><tr><th scope="col">${C.node}</th>
      <th scope="col">${C.study}</th><th scope="col">${fill(C.dem, { dataset: r.source.label })}</th><th scope="col">${C.diff}</th></tr></thead>
      <tbody>${r.rows.map((x) => html`<tr class="${x.warn ? "warn" : ""}" data-elev-node="${x.node}"><th scope="row">${x.node}</th>
        <td>${m1(x.elev_study_m)}</td><td>${m1(x.elev_dem_m)}</td><td>${dz(x.diff_m)}</td></tr>`)}</tbody></table>
      <p class="hint">${E.sampling[r.sampling] ?? ""} ${E.surface_note}</p>` : ""}
    ${r.enabled ? html`<p class="hint aep-elev-source">${E.attribution} : <a href="${r.source.attribution_url}" target="_blank"
      rel="noopener noreferrer">${r.source.attribution}</a></p>` : ""}`;
}

function render(main, first) {
  let d = first;
  const S = d.meta.labels; // texts shared with the schema (cases)
  const cfg = d.meta.map;
  const T = cfg.labels;
  let scase = state.etudeCase ?? S.default_case;
  let view = null;
  let tool = null;
  let alive = true;
  main.querySelector(".lead").textContent = fill(T.lead, { file: d.meta.coordinates_file });
  const body = main.querySelector(".aep-body");
  body.innerHTML = html`
    <div class="card aep-bar">
      <span class="label">${S.case_label}</span>
      ${segmented("aep-case", S.case_label, S.cases, scase)}
      <p class="hint aep-case-title"></p>
    </div>
    <div class="aep-banner-box"></div>
    <section class="card" aria-labelledby="aep-map-title">
      <h2 id="aep-map-title">${T.title}</h2>
      <div class="aep-map-tools" data-hook="place-nodes" aria-label="${T.tools_label}">
        <button type="button" class="aep-place" disabled>${T.place_nodes}</button>
        <span class="aep-place-actions" hidden>
          <label class="aep-placed-by">${T.placed_by}
            <input type="text" name="placed_by" maxlength="${cfg.placement.placed_by_max_chars}" value="${cfg.placement.placed_by_default}"></label>
          <button type="button" class="primary aep-save">${T.save}</button>
          <button type="button" class="aep-cancel">${T.cancel}</button>
        </span>
        <span class="hint aep-place-hint" role="status">${fill(T.place_nodes_hint, { file: d.meta.coordinates_file })}</span>
      </div>
      <div class="aep-place-errors"></div>
      <div class="map-consent"><button type="button" class="primary aep-show">${T.show}</button>
        <p class="hint">${fill(T.consent, { version: cfg.leaflet.version })}</p>
        <p class="hint aep-map-error" role="status"></p></div>
      <div class="aep-map-wrap">
        <div class="aep-map" hidden role="region" aria-label="${fill(T.map_label, { project: d.meta.project, case: S.cases[scase].toLowerCase() })}"></div>
        <aside class="aep-place-panel" hidden aria-label="${T.panel_label}">
          <div class="aep-place-nodes"></div>
        </aside>
      </div>
      <section class="aep-place-lengths" hidden aria-live="polite"></section>
      <div class="aep-legend-box"></div>
    </section>
    <section class="card aep-elevation" aria-labelledby="aep-elev-title">
      <h2 id="aep-elev-title">${T.elevation.title}</h2>
      <p class="hint">${fill(T.elevation.hint, { threshold: number(cfg.elevation.elevation_diff_warn_m) })}</p>
      ${d.meta.elevation.enabled ? html`<div class="aep-elev-tools"><button type="button" class="aep-elev-run">${T.elevation.button}</button>
        <p class="hint">${T.elevation.consent}</p></div>` : html`<p class="aep-elev-disabled" role="status">${d.meta.elevation.message}</p>`}
      <div class="aep-elev-result" aria-live="polite"></div>
    </section>
    <p class="hint aep-source">${S.source} : ${d.meta.source}</p>`;
  const box = body.querySelector(".aep-map");
  const error = body.querySelector(".aep-map-error");
  const place = body.querySelector(".aep-place");
  const actions = body.querySelector(".aep-place-actions");
  const panel = body.querySelector(".aep-place-panel");
  const ui = {
    hint: body.querySelector(".aep-place-hint"),
    errors: body.querySelector(".aep-place-errors"),
    nodes: body.querySelector(".aep-place-nodes"),
    lengths: body.querySelector(".aep-place-lengths"),
    placedBy: body.querySelector(".aep-placed-by input"),
    save: body.querySelector(".aep-save"),
    cancel: body.querySelector(".aep-cancel"),
    setMode(on) {
      place.hidden = on;
      actions.hidden = !on;
      panel.hidden = !on;
      ui.lengths.hidden = !on;
      body.querySelector(".aep-map-wrap").classList.toggle("placing", on);
      if (!on) ui.errors.innerHTML = "";
    },
  };
  const banner = () => {
    const st = status(d);
    body.querySelector(".aep-banner-box").innerHTML = html`<div class="aep-banner ${st.kind}" role="status">
      <p class="aep-banner-title">${st.title}</p>${st.detail ? html`<p>${st.detail}</p>` : ""}</div>`;
  };
  const draw = () => {
    body.querySelector(".aep-case-title").textContent = d.meta.case_titles[scase];
    body.querySelector(".aep-legend-box").innerHTML = legend(d, model(d, scase));
    box.setAttribute("aria-label", fill(T.map_label, { project: d.meta.project, case: S.cases[scase].toLowerCase() }));
    view?.draw(scase);
  };
  body.querySelector(".aep-bar").addEventListener("change", (event) => {
    scase = event.target.value;
    state.etudeCase = scase;
    draw();
  });
  const saved = async (payload) => { // POST, then the network is read again: positions come back from the server
    const done = await saveEtudeNodes(d.meta.project, payload);
    const fresh = await getEtudeNetwork(d.meta.project);
    if (!alive) return null;
    setEtude(fresh);
    d = fresh;
    view.setData(fresh);
    body.querySelector(".aep-elev-result").innerHTML = ""; // positions changed: check again
    banner();
    draw();
    return done;
  };
  const show = body.querySelector(".aep-show");
  show.addEventListener("click", () => { // the only way to the internet in this view
    show.disabled = true;
    error.textContent = T.loading;
    loadLeaflet(cfg.leaflet).then((L) => {
      if (!alive) return;
      error.textContent = "";
      show.closest(".map-consent").hidden = true;
      box.hidden = false;
      view = leafletMap(L, box, d, () => { error.textContent = T.tiles_failed; });
      tool = placementTool(L, view, ui, () => d, saved);
      body.querySelector(".map-consent").after(error);
      place.disabled = false;
      draw();
    }).catch(() => {
      if (!alive) return;
      show.disabled = false;
      error.textContent = T.failed;
    });
  });
  const elevBox = body.querySelector(".aep-elev-result");
  const elevRun = body.querySelector(".aep-elev-run");
  elevRun?.addEventListener("click", () => { // server-side request only (the browser asks this computer)
    elevRun.disabled = true;
    elevBox.innerHTML = html`<p class="hint" role="status">${T.elevation.running}</p>`;
    checkEtudeElevation(d.meta.project).then((r) => {
      if (alive) elevBox.innerHTML = elevationResult(T, r);
    }).catch((err) => {
      if (!alive) return;
      if (!err.messages) console.error(err);
      elevBox.innerHTML = html`<div class="errors" role="alert"><p>${T.elevation.failed}</p>${(err.messages ?? [String(err)]).map((x) => html`<p>${x}</p>`)}</div>`;
    }).finally(() => {
      if (alive) elevRun.disabled = false;
    });
  });
  place.addEventListener("click", () => tool?.open());
  ui.save.addEventListener("click", () => tool?.save());
  ui.cancel.addEventListener("click", () => tool?.cancel());
  banner();
  draw();
  return () => {
    alive = false;
    view?.remove();
  };
}

export function mount(main, route) {
  let alive = true;
  let leave = null;
  main.innerHTML = html`<h1 tabindex="-1">${route.name}</h1><p class="lead"></p>
    <div class="aep-body"><p class="hint loading" role="status">…</p></div>`;
  const ready = state.etude?.meta.project === route.etude ? Promise.resolve(state.etude)
    : getEtudeNetwork(route.etude).then((dd) => {
      setEtude(dd);
      return dd;
    });
  ready.then((dd) => {
    if (alive) leave = render(main, dd);
  }).catch((err) => {
    if (!alive) return;
    if (!err.messages) console.error(err);
    main.querySelector(".aep-body").innerHTML = html`<div class="errors" role="alert">${(err.messages ?? [String(err)]).map((x) => html`<p>${x}</p>`)}</div>`;
  });
  return () => {
    alive = false;
    leave?.();
  };
}
