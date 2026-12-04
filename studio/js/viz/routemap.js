// Map of a pipe whose coordinates are known (DXF import): route coloured by pressure, structures, equipment.
// Own SVG in Web Mercator, north up: no library. The route alone is drawn offline. The background is asked to the
// tile server of the config only after a click on the button, and never again once the view is left.

import { html, number } from "../format.js";
import { symbol } from "./longprofile.js";

const EQUATOR_M = 40075016.686; // length of the equator, WGS 84
const PAD = 56;
const ZOOM = 1.6;
const MIN_SPAN_M = 60; // the closest view
const HEIGHT = 480;

/** Longitude, latitude (degrees) -> position 0..1 on the square world of the web maps. */
const world = (lon, lat) => {
  const s = Math.sin((lat * Math.PI) / 180);
  return [lon / 360 + 0.5, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
};

/** Position of a PK on the route, and the route between two PK with its bends. */
function locator(route) {
  const points = route.map(([pk, lon, lat]) => ({ pk, at: world(lon, lat) }));
  const where = (pk) => {
    const i = Math.min(Math.max(points.findIndex((p) => p.pk >= pk), 1), points.length - 1);
    const [a, b] = [points[i - 1], points[i]];
    const k = Math.min(Math.max((pk - a.pk) / (b.pk - a.pk || 1), 0), 1);
    return [0, 1].map((c) => a.at[c] + (b.at[c] - a.at[c]) * k);
  };
  const between = (from, to) => [where(from), ...points.filter((p) => p.pk > from && p.pk < to).map((p) => p.at), where(to)];
  return { all: points.map((p) => p.at), where, between };
}

/**
 * runs = [{letter, from, to}] (PK), places = [{x, name}], items = equipment rows.
 * Returns the cleanup.
 */
export function routeMap(box, { map, base, runs, places, items, label }) {
  const { all, where, between } = locator(map.route);
  const bounds = [0, 1].map((c) => [Math.min(...all.map((p) => p[c])), Math.max(...all.map((p) => p[c]))]);
  const latitude = map.route.reduce((sum, p) => sum + p[2], 0) / map.route.length;
  const metres = EQUATOR_M * Math.cos((latitude * Math.PI) / 180); // ground length of the world width here
  let background = false; // becomes true on a click, and only there
  let width = 0;
  let whole = true; // the whole route is shown: kept when the window changes
  let view = null; // {x, y: centre on the world, k: pixels for the width of the world}

  box.innerHTML = html`
    <div class="lp-tools">
      <div class="lp-buttons"><button type="button" data-zoom="in" aria-label="Agrandir">+</button>
        <button type="button" data-zoom="out" aria-label="Réduire">−</button>
        <button type="button" data-zoom="all">Vue d'ensemble</button></div>
      <span class="hint">Glisser la carte pour se déplacer.</span></div>
    <div class="route-map"><svg role="img" aria-label="${label}"><g class="tiles"></g><g class="drawing"></g></svg>
      <p class="map-credit" hidden><a href="${base.attribution_url}" target="_blank" rel="noopener">${base.attribution}</a></p></div>
    <div class="map-consent"><button type="button" class="background" aria-pressed="false">${base.show}</button>
      <p class="hint">${base.consent}</p><p class="tile-error hint" role="status"></p></div>`;
  const svg = box.querySelector("svg");
  const tiles = new Map(); // "z/x/y" -> <image>

  const screen = ([x, y]) => [(x - view.x) * view.k + width / 2, (y - view.y) * view.k + HEIGHT / 2];

  function fit() {
    const [w, h] = bounds.map(([a, b]) => Math.max(b - a, MIN_SPAN_M / metres));
    view = { x: (bounds[0][0] + bounds[0][1]) / 2, y: (bounds[1][0] + bounds[1][1]) / 2,
      k: Math.min((width - 2 * PAD) / w, (HEIGHT - 2 * PAD) / h) };
  }

  function drawRoute() {
    const line = (pts) => pts.map(screen).map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");
    const raw = (130 / view.k) * metres;
    const power = 10 ** Math.floor(Math.log10(raw));
    const bar = [5, 2, 1].find((s) => s * power <= raw) * power;
    svg.querySelector(".drawing").innerHTML = html`
      <path class="route halo" d="${line(all)}"/>
      <path class="route beyond" d="${line(all)}"/>
      ${runs.map((r) => html`<path class="route c-${r.letter}" d="${line(between(r.from, r.to))}"/>`)}
      ${items.map((r) => {
        const [x, y] = screen(where(r.pk_m));
        return html`<g><title>${r.label} proposée, PK ${number(r.pk_m, 0)}</title>${symbol(r.type, x, y + (r.type === "ventouse" ? -10 : 10))}</g>`;
      })}
      ${places.map((s) => {
        const [x, y] = screen(where(s.x));
        return html`<circle class="node" cx="${x}" cy="${y}" r="6"/><text class="place-name" x="${x}" y="${y + 30}" text-anchor="middle">${s.name}</text>
          <text class="pk" x="${x}" y="${y + 45}">PK ${number(s.x, 0)}</text>`;
      })}
      <g class="north" transform="translate(${width - 28} 34)"><path d="M0 -20L7 4L0 -1L-7 4Z"/><text y="16" text-anchor="middle">N</text></g>
      <g class="scale-bar" transform="translate(16 ${HEIGHT - 18})"><path d="M0 -6V0H${(bar / metres) * view.k}V-6"/><text x="4" y="-12">${bar >= 1000 ? `${number(bar / 1000)} km` : `${number(bar)} m`}</text></g>`;
  }

  /** Background: the only place that asks something to the internet. `load` = false while the map is dragged. */
  function drawTiles(load) {
    if (!background) return;
    const z = Math.max(0, Math.min(Math.round(Math.log2(view.k / 256)), base.max_zoom));
    const n = 2 ** z;
    const first = [view.x - width / 2 / view.k, view.y - HEIGHT / 2 / view.k].map((v) => Math.floor(v * n));
    const last = [view.x + width / 2 / view.k, view.y + HEIGHT / 2 / view.k].map((v) => Math.floor(v * n));
    const wanted = new Set();
    for (let x = Math.max(first[0], 0); x <= Math.min(last[0], n - 1); x += 1) {
      for (let y = Math.max(first[1], 0); y <= Math.min(last[1], n - 1); y += 1) wanted.add(`${z}/${x}/${y}`);
    }
    if (load) {
      for (const [key, image] of tiles) {
        if (!wanted.has(key)) {
          image.remove();
          tiles.delete(key);
        }
      }
      for (const key of wanted) {
        if (tiles.has(key)) continue;
        const image = document.createElementNS(svg.namespaceURI, "image");
        const [tz, tx, ty] = key.split("/");
        image.addEventListener("error", () => { box.querySelector(".tile-error").textContent = base.unavailable; });
        image.setAttribute("href", base.tile_url.replace("{z}", tz).replace("{x}", tx).replace("{y}", ty));
        svg.querySelector(".tiles").append(image);
        tiles.set(key, image);
      }
    }
    for (const [key, image] of tiles) {
      const [tz, tx, ty] = key.split("/").map(Number);
      const side = view.k / 2 ** tz;
      const [x, y] = screen([tx / 2 ** tz, ty / 2 ** tz]);
      for (const [name, value] of Object.entries({ x, y, width: side + 0.5, height: side + 0.5 })) image.setAttribute(name, value);
    }
  }

  const draw = (load = true) => {
    drawTiles(load);
    drawRoute();
  };

  function resize() {
    const now = Math.round(box.querySelector(".route-map").clientWidth);
    if (!now || now === width) return;
    width = now;
    svg.setAttribute("viewBox", `0 0 ${width} ${HEIGHT}`);
    if (whole) fit();
    draw();
  }

  box.querySelector(".lp-buttons").addEventListener("click", (event) => {
    const way = event.target.dataset.zoom;
    if (!way) return;
    whole = way === "all";
    if (whole) fit();
    else {
      const k = view.k * (way === "in" ? ZOOM : 1 / ZOOM);
      view.k = Math.min(Math.max(k, 256), ((width - 2 * PAD) * metres) / MIN_SPAN_M);
    }
    draw();
  });

  box.querySelector(".background").addEventListener("click", (event) => {
    background = !background;
    event.target.setAttribute("aria-pressed", background);
    event.target.textContent = background ? base.hide : base.show;
    box.querySelector(".map-credit").hidden = !background;
    box.querySelector(".tile-error").textContent = "";
    svg.classList.toggle("has-background", background);
    if (!background) {
      tiles.forEach((image) => image.remove());
      tiles.clear();
    }
    draw();
  });

  let grab = null;
  svg.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    grab = { x: event.clientX, y: event.clientY, from: { ...view } };
    svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener("pointermove", (event) => {
    if (!grab) return;
    whole = false;
    view.x = grab.from.x - (event.clientX - grab.x) / view.k;
    view.y = grab.from.y - (event.clientY - grab.y) / view.k;
    draw(false);
  });
  for (const end of ["pointerup", "pointercancel"]) {
    svg.addEventListener(end, () => {
      if (!grab) return;
      grab = null;
      draw();
    });
  }

  const observer = new ResizeObserver(resize);
  observer.observe(box.querySelector(".route-map"));
  resize();
  return () => observer.disconnect();
}
