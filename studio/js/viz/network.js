// Network map of the EPANET simulation. Plotly gives the node markers, the positions and hover;
// the pipes are SVG lines below it, so that the moving dashes cost one attribute per pipe and frame.
// Colours, widths and dash phases of the 24 hours are prepared once (precompute).

import { html, number } from "../format.js";
import { axis, mountChart, token } from "./charts.js";

export const IDLE_L_S = 1e-4; // below: no flow (same limit as the engine)
const WIDTH = [2.5, 9]; // px, for no flow and for the largest flow
const DASH = 18; // px, one dash and one gap
const DASH_SPEED = [14, 60]; // px per simulated hour, slowest and fastest pipe
const HIT_POINTS = [0.2, 0.35, 0.5, 0.65, 0.8]; // places of a pipe that show its values under the mouse
const CLICK_PX = 14; // largest distance between a click and its node or pipe
const CLEAR = "rgba(0,0,0,0)";

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

/** Colour between two tokens, for k in 0..1. */
function scaleColor(low, high) {
  const [a, b] = [rgb(token(low)), rgb(token(high))];
  return (k) => `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * Math.min(Math.max(k, 0), 1))).join(", ")})`;
}

/** Look of every pipe and node for each hour. */
function precompute(e, limits) {
  const { worst_pressure_m: p0, max_pressure_m: p1, worst_velocity_m_s: v1 } = e.summary;
  const pressureColor = scaleColor("--pressure-low", "--pressure-high");
  const velocityColor = scaleColor("--velocity-low", "--velocity-high");
  const [error, off] = [token("--error"), token("--off")];
  const largest = Math.max(...Object.values(e.flow).flat().map(Math.abs));
  const links = e.links.map((l) => {
    let phase = 0;
    return e.times.map((_, h) => {
      const [q, v] = [e.flow[l.id][h], Math.abs(e.velocity[l.id][h])];
      const direction = Math.abs(q) < IDLE_L_S ? 0 : Math.sign(q);
      const rate = direction * (DASH_SPEED[0] + (DASH_SPEED[1] - DASH_SPEED[0]) * (v1 ? v / v1 : 0));
      const start = phase;
      phase += rate;
      return {
        direction, rate, start,
        color: !direction || l.type !== "pipe" ? off : v > limits.vMax ? error : velocityColor(v1 ? v / v1 : 0),
        width: WIDTH[0] + (WIDTH[1] - WIDTH[0]) * (largest ? Math.abs(q) / largest : 0),
      };
    });
  });
  const nodes = e.times.map((_, h) => e.nodes.map((n) => {
    if (!n.village) return CLEAR; // drawn as an icon
    const p = e.pressure[n.id][h];
    return p < limits.pMin || p > limits.pMax ? error : pressureColor(p1 > p0 ? (p - p0) / (p1 - p0) : 1);
  }));
  return { links, nodes };
}

/** Point of the segment [a, b] closest to p. */
function closest([a, b], p) {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const k = Math.min(Math.max(((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1), 0), 1);
  return { x: a.x + dx * k, y: a.y + dy * k };
}

const ICONS = {
  tank: html`<path class="legs" d="M-9 18L-6 0M9 18L6 0M0 18V0"/><rect class="body" x="-15" y="-20" width="30" height="20"/>
    <rect class="water" x="-13.5" width="27" y="-18.5" height="17"/>`,
  reservoir: html`<path class="body" d="M-15 -9V10H15V-9"/><path class="water" d="M-13.5 -5q4.5 -4 9 0t9 0t9 0V8.5H-13.5z"/>`,
  junction: html`<circle class="joint" r="5"/>`,
  pump: html`<circle class="body" r="11"/><path class="blade" d="M-5 -6L8 0L-5 6z"/>`,
};

/**
 * Map in `box`. `names` = {node id or link id: French name}. `onSelect(id)` when a node or a pipe is clicked.
 * Returns {draw(t), select(id), stop()}.
 */
export function mountNetwork(box, e, limits, names, onSelect) {
  const frames = precompute(e, limits);
  const nodeOf = new Map(e.nodes.map((n) => [n.id, n]));
  const ends = e.links.map((l) => [nodeOf.get(l.from), nodeOf.get(l.to)]);
  const special = e.nodes.filter((n) => !n.village);
  const pumps = e.links.flatMap((l, i) => (l.type === "pump" ? [i] : []));
  box.innerHTML = html`
    <svg class="pipes-layer" aria-hidden="true">
      <line class="halo"/>
      ${e.links.map(() => html`<line class="pipe"/>`)}
      ${e.links.map(() => html`<line class="dash" stroke-dasharray="6 ${DASH - 6}"/>`)}
      ${e.links.map(() => html`<path class="direction" d="M-4 -5L6 0L-4 5z"/>`)}
      ${special.map((n) => html`<g class="icon ${n.type}">${ICONS[n.type]}</g>`)}
      ${pumps.map(() => html`<g class="icon pump">${ICONS.pump}</g>`)}
      <circle class="ring" r="14"/>
    </svg><div class="map-plot"></div>`;
  const all = (selector) => [...box.querySelectorAll(selector)];
  const [pipes, dashes, arrows] = [".pipe", ".dash", ".direction"].map(all);
  const [icons, pumpIcons] = [all(".icon:not(.pump)"), all(".icon.pump")];
  const [halo, ring] = [box.querySelector(".halo"), box.querySelector(".ring")];
  const tanks = e.nodes.filter((n) => n.type === "tank");
  const tankWater = all(".icon.tank .water");

  let hour = null;
  let selected = null;
  let at = null; // node -> position in pixels, known when Plotly has drawn the map
  let restyle = null;

  const nodeText = (n, h) => {
    if (n.type === "reservoir") return `<b>${names[n.id]}</b>`;
    const [what, unit] = n.type === "tank" ? ["Niveau", "m"] : ["Pression", "mCE"];
    return `<b>${names[n.id]}</b><br>${what} ${number(e.pressure[n.id][h], 2)} ${unit}`;
  };
  const linkText = (l, h) => `<b>${names[l.id]}</b><br>Débit ${number(Math.abs(e.flow[l.id][h]), 2)} L/s`
    + (l.type === "pipe" ? `<br>Vitesse ${number(Math.abs(e.velocity[l.id][h]), 2)} m/s` : "");
  const between = ([a, b], k) => ({ x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k });
  const hits = e.links.flatMap((l, i) => HIT_POINTS.map((k) => ({ l, ...between(ends[i], k) })));
  // one Plotly update per hour, ready for the two traces [pipes, nodes]
  const styles = e.times.map((_, h) => ({
    "marker.color": [CLEAR, frames.nodes[h]],
    hovertext: [hits.map((p) => linkText(p.l, h)), e.nodes.map((n) => nodeText(n, h))],
  }));

  const line = (element, [a, b]) => Object.entries({ x1: a.x, y1: a.y, x2: b.x, y2: b.y })
    .forEach(([name, v]) => element.setAttribute(name, v));
  const move = (element, p, turn = "") => element.setAttribute("transform", `translate(${p.x} ${p.y})${turn}`);

  const paintSelection = () => {
    const link = e.links.findIndex((l) => l.id === selected);
    const node = nodeOf.get(selected);
    halo.style.display = at && link >= 0 ? "" : "none";
    ring.style.display = at && node ? "" : "none";
    if (at && link >= 0) line(halo, ends[link].map(at));
    if (at && node) move(ring, at(node));
  };

  const paintHour = () => {
    if (!at || hour === null) return;
    frames.links.forEach((link, i) => {
      const f = link[hour];
      const [a, b] = ends[i].map(at);
      pipes[i].style.stroke = f.color;
      pipes[i].style.strokeWidth = f.width;
      dashes[i].style.strokeWidth = f.width * 0.4;
      dashes[i].style.display = f.direction ? "" : "none";
      arrows[i].style.display = f.direction && e.links[i].type === "pipe" ? "" : "none";
      const angle = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI + (f.direction < 0 ? 180 : 0);
      move(arrows[i], between([a, b], 0.5), ` rotate(${angle})`);
    });
    pumps.forEach((link, i) => pumpIcons[i].classList.toggle("off", !frames.links[link][hour].direction));
    restyle(styles[hour]);
  };

  let size = "";
  const place = (_, plot) => { // after every drawing of Plotly: nothing to do when only the hour changed
    const { xaxis, yaxis, width, height } = plot._fullLayout;
    if (size === `${width}x${height}`) return;
    size = `${width}x${height}`;
    at = (p) => ({ x: xaxis._offset + xaxis.l2p(p.x), y: yaxis._offset + yaxis.l2p(p.y) });
    ends.forEach((pair, i) => [pipes[i], dashes[i]].forEach((element) => line(element, pair.map(at))));
    special.forEach((n, i) => move(icons[i], at(n)));
    pumps.forEach((link, i) => move(pumpIcons[i], at(between(ends[link], 0.5))));
    box.classList.add("ready");
    paintSelection();
  };

  const xs = e.nodes.map((n) => n.x);
  const ys = e.nodes.map((n) => n.y);
  const pad = 0.07 * (Math.max(...xs) - Math.min(...xs));
  const range = (v) => [Math.min(...v) - pad, Math.max(...v) + pad];
  const hidden = { visible: false, zeroline: false, showgrid: false };
  const chart = mountChart(box.querySelector(".map-plot"), [{
    type: "scatter", mode: "markers", hoverinfo: "text", marker: { size: 16, color: CLEAR },
    x: hits.map((p) => p.x), y: hits.map((p) => p.y), customdata: hits.map((p) => p.l.id),
  }, {
    type: "scatter", mode: "markers+text", hoverinfo: "text", x: xs, y: ys, customdata: e.nodes.map((n) => n.id),
    marker: { size: e.nodes.map((n) => (n.village ? 18 : 30)), opacity: 1,
      line: { width: e.nodes.map((n) => (n.village ? 2 : 0)), color: token("--surface") } },
    text: e.nodes.map((n) => (n.village ? n.id : names[n.id])),
    textposition: e.nodes.map((n) => (n.village ? "top right" : "bottom center")),
    textfont: { size: 11, color: token("--muted") },
  }], {
    margin: { l: 0, r: 0, t: 0, b: 0 }, hovermode: "closest", hoverdistance: 14,
    xaxis: axis("", { ...hidden, range: range(xs) }),
    yaxis: axis("", { ...hidden, range: range(ys), scaleanchor: "x" }),
  }, {
    onDraw: (lib, plot) => {
      const before = size;
      place(lib, plot);
      restyle = (style) => lib.restyle(plot, style, [0, 1]);
      if (size !== before) paintHour();
    },
  });
  // not plotly_click: Plotly forgets what is under the mouse at each new hour, and the click was lost
  box.addEventListener("pointerdown", (event) => {
    if (!at || event.button) return;
    const frame = box.getBoundingClientRect();
    const mouse = { x: event.clientX - frame.left, y: event.clientY - frame.top };
    const gap = (p) => Math.hypot(p.x - mouse.x, p.y - mouse.y);
    const nearest = (items) => items.sort((a, b) => a.gap - b.gap).find((x) => x.gap <= CLICK_PX)?.id;
    const id = nearest(e.nodes.map((n) => ({ id: n.id, gap: gap(at(n)) })))
      ?? nearest(e.links.map((l, i) => ({ id: l.id, gap: gap(closest(ends[i].map(at), mouse)) })));
    if (id) onSelect(id);
  });

  return {
    draw(t) {
      const h = Math.min(Math.floor(t), e.times.length - 1);
      if (h !== hour) {
        hour = h;
        paintHour();
      }
      frames.links.forEach((link, i) => {
        const f = link[hour];
        if (f.direction) dashes[i].style.strokeDashoffset = -(f.start + f.rate * (t - hour));
      });
      tanks.forEach((n, i) => {
        const height = (17 * levelAt(e.pressure[n.id], t)) / e.summary.Hw_m;
        tankWater[i].setAttribute("y", -1.5 - height);
        tankWater[i].setAttribute("height", height);
      });
    },
    select(id) {
      selected = id;
      paintSelection();
    },
    stop: () => chart.stop(),
  };
}

/** Level drawn between two hourly results (the numbers shown are always the hourly ones). */
export function levelAt(series, t) {
  const h = Math.min(Math.floor(t), series.length - 1);
  return series[h] + (series[Math.min(h + 1, series.length - 1)] - series[h]) * (t - h);
}
