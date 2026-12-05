// Étude AEP, réseau – carte (spec_M11 §4): the network on a background map, when the nodes have a position
// (data/real/<projet>/nodes_xy.csv, lat / lon WGS 84); without position, only the area of the project.
// Owner's rule (PROGRESS « Carte »): nothing is asked to the internet before the click on the button, at each
// opening of the view. The click loads Leaflet (pinned version, checked by its SRI hash) and the tiles.
// Addresses, hashes, attributions, classes and area come from the JSON meta.map (config etude_aep.yaml
// `studio.map` and the project `area`), the texts from ui_fr.yaml etude_aep.carte: none is written here.

import { getEtudeNetwork } from "../api.js";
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
function status(d) {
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

/** Leaflet map in `box`; returns {draw(scase), remove()}. */
function leafletMap(L, box, d, onTiles) {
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
  const network = L.layerGroup().addTo(map);
  const at = new Map(d.nodes.filter((n) => n.lat !== null && n.lon !== null).map((n) => [n.id, [n.lat, n.lon]]));

  if (!at.size && cfg.area) { // no position: the area of the project only
    const centre = [cfg.area.lat, cfg.area.lon];
    L.circle(centre, { radius: cfg.area.radius_m, className: "aep-area" }).addTo(map)
      .bindTooltip(fill(T.area_tip, { area: cfg.area.label }));
    L.marker(centre, { icon: L.divIcon({ className: "aep-area-label", html: String(html`<span>${T.area_marker}</span>`), iconSize: null }),
      keyboard: false, interactive: false }).addTo(map);
    map.setView(centre, cfg.area.zoom);
  } else {
    map.fitBounds(L.latLngBounds([...at.values()]), { padding: [cfg.fit_padding_px, cfg.fit_padding_px], maxZoom: 16 });
  }

  function draw(scase) {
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
  return { draw, remove: () => map.remove() };
}

function render(main, d) {
  const S = d.meta.labels; // texts shared with the schema (cases)
  const cfg = d.meta.map;
  const T = cfg.labels;
  let scase = state.etudeCase ?? S.default_case;
  let map = null;
  let alive = true;
  const st = status(d);
  main.querySelector(".lead").textContent = fill(T.lead, { file: d.meta.coordinates_file });
  const body = main.querySelector(".aep-body");
  body.innerHTML = html`
    <div class="card aep-bar">
      <span class="label">${S.case_label}</span>
      ${segmented("aep-case", S.case_label, S.cases, scase)}
      <p class="hint aep-case-title"></p>
    </div>
    <div class="aep-banner ${st.kind}" role="status"><p class="aep-banner-title">${st.title}</p>
      ${st.detail ? html`<p>${st.detail}</p>` : ""}</div>
    <section class="card" aria-labelledby="aep-map-title">
      <h2 id="aep-map-title">${T.title}</h2>
      <div class="aep-map-tools" data-hook="place-nodes" aria-label="${T.tools_label}">
        <button type="button" disabled>${T.place_nodes}</button>
        <span class="hint">${fill(T.place_nodes_hint, { file: d.meta.coordinates_file })}</span>
      </div>
      <div class="map-consent"><button type="button" class="primary aep-show">${T.show}</button>
        <p class="hint">${fill(T.consent, { version: cfg.leaflet.version })}</p>
        <p class="hint aep-map-error" role="status"></p></div>
      <div class="aep-map" hidden role="region" aria-label="${fill(T.map_label, { project: d.meta.project, case: S.cases[scase].toLowerCase() })}"></div>
      <div class="aep-legend-box"></div>
    </section>
    <p class="hint aep-source">${S.source} : ${d.meta.source}</p>`;
  const box = body.querySelector(".aep-map");
  const error = body.querySelector(".aep-map-error");
  const draw = () => {
    body.querySelector(".aep-case-title").textContent = d.meta.case_titles[scase];
    body.querySelector(".aep-legend-box").innerHTML = legend(d, model(d, scase));
    box.setAttribute("aria-label", fill(T.map_label, { project: d.meta.project, case: S.cases[scase].toLowerCase() }));
    map?.draw(scase);
  };
  body.querySelector(".aep-bar").addEventListener("change", (event) => {
    scase = event.target.value;
    state.etudeCase = scase;
    draw();
  });
  const show = body.querySelector(".aep-show");
  show.addEventListener("click", () => { // the only way to the internet in this view
    show.disabled = true;
    error.textContent = T.loading;
    loadLeaflet(cfg.leaflet).then((L) => {
      if (!alive) return;
      error.textContent = "";
      show.closest(".map-consent").hidden = true;
      box.hidden = false;
      map = leafletMap(L, box, d, () => { error.textContent = T.tiles_failed; });
      body.querySelector(".map-consent").after(error);
      draw();
    }).catch(() => {
      if (!alive) return;
      show.disabled = false;
      error.textContent = T.failed;
    });
  });
  draw();
  return () => {
    alive = false;
    map?.remove();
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
