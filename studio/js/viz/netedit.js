// Map of a network drawn on the map (spec_M13 §2, step R9): own SVG, no library, as the Carte of the section Réseau.
// With a coordinate system the drawing is in Web Mercator (lon, lat of the server); without, in plain x, y (m).
// Background tiles are asked only after the consent click of the page (setBackground), never in the Présentation.
// The editor only sends what the user did (points, the node or pipe snapped on screen); the engine does the rest
// (snapping in metres, automatic nodes and names, split, lengths) and sends the new project back.

import { html, number } from "../format.js";

const EQUATOR_M = 40075016.686; // length of the equator, WGS 84
const TILE = 256;
const PAD = 40;
const MIN_SPAN_M = 80;

/** Longitude, latitude (degrees) -> position 0..1 on the square world of the web maps. */
export const world = (lon, lat) => {
  const s = Math.sin((lat * Math.PI) / 180);
  return [lon / 360 + 0.5, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
};
const unworld = ([wx, wy]) => [(wx - 0.5) * 360, (Math.atan(Math.sinh(Math.PI * (1 - 2 * wy))) * 180) / Math.PI];

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

/** Default live labels: node name (+ elevation), pipe name, DE / PN, length. */
export const defaultStyle = {
  node: (n) => ({ cls: "", label: n.z === null ? n.name : `${n.name} · ${number(n.z, 1)} m` }),
  pipe: (p) => ({ cls: "", label: `${p.name} · DE ${number(p.de_mm)} PN ${number(p.pn_bar)} · ${number(p.length_m, 0)} m` }),
};

/**
 * Map in `box`. options: {meta, project, editable, height, label, onEdit(body), onSelect(obj), onPick(spec, world)}.
 * Returns {update(project), setMode(mode, kind), setStyle(style), setLabels(on), setBackground(layer | null),
 * setPlan(plan, opacity), zoomTo(spec), fit(), remove()}.
 */
export function networkMap(box, options) {
  const { meta, editable = false, height = 520 } = options;
  const T = meta.labels;
  let project = options.project;
  let style = defaultStyle;
  let labels = true;
  let mode = "select";
  let kind = "standpipe";
  let picking = null; // callback of the plan calibration (one point)
  let background = null; // layer of the config, after the consent click only
  let plan = null;
  let planOpacity = 0.6;
  let width = 0;
  let view = null; // {x, y: centre on the world, k: pixels per world unit}
  let draft = []; // vertices of the pipe being drawn: {spec, w}
  let hover = null; // cursor in world units
  let drag = null; // {kind: "pan" | "node", ...}
  let selected = null;

  const geo = () => project.crs_epsg !== null && project.nodes.every((n) => n.lon !== null && n.lat !== null);
  const wOf = (x, y, lon, lat) => (geo() ? world(lon, lat) : [x, -y]);
  const nodeW = (n) => wOf(n.x, n.y, n.lon, n.lat);
  const ptW = (q) => wOf(q[0], q[1], q[2], q[3]);
  const spec = (w) => (geo() ? { lonlat: unworld(w) } : { xy: [w[0], -w[1]] });
  const metres = () => { // ground metres per world unit
    if (!geo()) return 1;
    const lat = project.nodes.length ? project.nodes.reduce((s, n) => s + n.lat, 0) / project.nodes.length : 36;
    return EQUATOR_M * Math.cos((lat * Math.PI) / 180);
  };

  box.innerHTML = html`
    <div class="lp-tools rc-map-tools">
      <div class="lp-buttons"><button type="button" data-zoom="in" aria-label="${T.map.zoom_in}">+</button>
        <button type="button" data-zoom="out" aria-label="${T.map.zoom_out}">−</button>
        <button type="button" data-zoom="all">${T.map.fit}</button></div>
      <span class="hint rc-scale"></span></div>
    <div class="rc-map" style="height: ${height}px"><svg role="img" aria-label="${fill(T.map.label, { name: project.name })}">
      <g class="tiles"></g><g class="plan"></g><g class="pipes"></g><g class="nodes"></g><g class="labels"></g><g class="draft"></g><g class="marks"></g></svg>
      <p class="map-credit" hidden></p></div>`;
  const svg = box.querySelector("svg");
  const holder = box.querySelector(".rc-map");
  const $g = (c) => svg.querySelector(`.${c}`);
  const screen = ([x, y]) => [(x - view.x) * view.k + width / 2, (y - view.y) * view.k + height / 2];
  const toWorld = (px, py) => [view.x + (px - width / 2) / view.k, view.y + (py - height / 2) / view.k];
  const eventXY = (event) => {
    const r = svg.getBoundingClientRect();
    return [event.clientX - r.left, event.clientY - r.top];
  };

  function bounds() {
    const pts = [...project.nodes.map(nodeW), ...project.pipes.flatMap((p) => p.pts.map(ptW))];
    if (!pts.length) return null;
    return [0, 1].map((c) => [Math.min(...pts.map((p) => p[c])), Math.max(...pts.map((p) => p[c]))]);
  }

  function fit() {
    const b = bounds();
    const span = MIN_SPAN_M / metres();
    if (!b) {
      view = { x: 0, y: 0, k: 1 };
      return;
    }
    const [w, h] = b.map(([a, z]) => Math.max(z - a, span));
    view = { x: (b[0][0] + b[0][1]) / 2, y: (b[1][0] + b[1][1]) / 2,
      k: Math.min((width - 2 * PAD) / w, (height - 2 * PAD) / h) };
  }

  /* Drawing ------------------------------------------------------------------------------------- */

  const path = (pts) => pts.map(screen).map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");

  function drawTiles() {
    const g = $g("tiles");
    const credit = box.querySelector(".map-credit");
    if (!background || !geo()) {
      g.innerHTML = "";
      credit.hidden = true;
      return;
    }
    credit.hidden = false;
    credit.innerHTML = html`<a href="${background.attribution_url}" target="_blank" rel="noopener">${background.attribution}</a>`;
    const z = Math.max(0, Math.min(background.max_zoom, Math.round(Math.log2(view.k / TILE))));
    const n = 2 ** z;
    const [x0, y0] = toWorld(0, 0).map((v) => Math.floor(v * n));
    const [x1, y1] = toWorld(width, height).map((v) => Math.floor(v * n));
    const size = (view.k / n) + 0.5;
    const tiles = [];
    for (let x = Math.max(x0, 0); x <= Math.min(x1, n - 1); x += 1) {
      for (let y = Math.max(y0, 0); y <= Math.min(y1, n - 1); y += 1) {
        const [sx, sy] = screen([x / n, y / n]);
        const url = background.url.replace("{z}", z).replace("{x}", x).replace("{y}", y);
        tiles.push(html`<image href="${url}" x="${sx.toFixed(1)}" y="${sy.toFixed(1)}" width="${size.toFixed(1)}" height="${size.toFixed(1)}"/>`);
      }
    }
    g.innerHTML = html`${tiles}`;
    g.querySelectorAll("image").forEach((img) => img.addEventListener("error", () => options.onTileError?.(), { once: true }));
  }

  function drawPlan() {
    const g = $g("plan");
    const f = plan?.fit;
    if (!plan || !f) {
      g.innerHTML = "";
      return;
    }
    const corners = geo() && f.corners_lonlat ? f.corners_lonlat.map(([lo, la]) => world(lo, la)) : f.corners_xy.map(([x, y]) => [x, -y]);
    const [tl, tr, bl] = corners.map(screen);
    const m = [(tr[0] - tl[0]) / plan.width, (tr[1] - tl[1]) / plan.width, (bl[0] - tl[0]) / plan.height,
      (bl[1] - tl[1]) / plan.height, tl[0], tl[1]].map((v) => v.toFixed(6));
    g.innerHTML = html`<image href="${plan.url}" width="${plan.width}" height="${plan.height}" opacity="${planOpacity}"
      transform="matrix(${m.join(" ")})" preserveAspectRatio="none"/>`;
  }

  function drawNetwork() {
    const pipes = project.pipes.map((p) => {
      const s = style.pipe(p);
      const d = path(p.pts.map(ptW));
      return html`<g class="rc-pipe-g ${selected === p.id ? "selected" : ""}" data-pipe="${p.id}"><title>${s.label}</title>
        <path class="rc-pipe-hit" d="${d}"/><path class="rc-pipe ${s.cls}" d="${d}"/></g>`;
    });
    $g("pipes").innerHTML = html`${pipes}`;
    const nodes = project.nodes.map((n) => {
      const s = style.node(n);
      const [x, y] = screen(nodeW(n));
      const big = ["reservoir", "tank", "source", "bc"].includes(n.kind);
      const shape = big ? html`<rect class="rc-node kind-${n.kind} ${s.cls}" x="${(x - 7).toFixed(1)}" y="${(y - 7).toFixed(1)}" width="14" height="14" rx="2"/>`
        : html`<circle class="rc-node kind-${n.kind} ${s.cls}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${n.kind === "junction" ? 4.5 : 6}"/>`;
      return html`<g class="rc-node-g ${selected === n.id ? "selected" : ""}" data-node="${n.id}" tabindex="-1"><title>${s.label} (${T.kinds[n.kind] ?? n.kind})</title>${shape}</g>`;
    });
    $g("nodes").innerHTML = html`${nodes}`;
    if (!labels) {
      $g("labels").innerHTML = "";
      return;
    }
    const texts = [];
    for (const n of project.nodes) {
      const [x, y] = screen(nodeW(n));
      texts.push(html`<text class="rc-label node" x="${(x + 8).toFixed(1)}" y="${(y - 6).toFixed(1)}">${style.node(n).label}</text>`);
    }
    for (const p of project.pipes) {
      const pts = p.pts.map(ptW).map(screen);
      const i = Math.floor((pts.length - 1) / 2);
      const [a, b] = [pts[i], pts[i + 1]];
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 60) continue; // too short on screen: the tooltip still gives it
      let ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
      if (ang > 90) ang -= 180;
      if (ang < -90) ang += 180;
      const [mx, my] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      texts.push(html`<text class="rc-label pipe" text-anchor="middle" transform="translate(${mx.toFixed(1)} ${my.toFixed(1)}) rotate(${ang.toFixed(1)}) translate(0 -5)">${style.pipe(p).label}</text>`);
    }
    $g("labels").innerHTML = html`${texts}`;
  }

  function drawDraft() {
    const g = $g("draft");
    if (mode !== "draw" || !draft.length) {
      g.innerHTML = hover && mode === "draw" && hover.snap ? html`<circle class="rc-snap" cx="${screen(hover.w)[0]}" cy="${screen(hover.w)[1]}" r="9"/>` : "";
      return;
    }
    const pts = [...draft.map((d) => d.w), ...(hover ? [hover.w] : [])];
    const snap = hover?.snap ? html`<circle class="rc-snap" cx="${screen(hover.w)[0]}" cy="${screen(hover.w)[1]}" r="9"/>` : "";
    g.innerHTML = html`<path class="rc-draft" d="${path(pts)}"/>${draft.map((d) => {
      const [x, y] = screen(d.w);
      return html`<circle class="rc-vertex" cx="${x}" cy="${y}" r="3.5"/>`;
    })}${snap}`;
  }

  function drawScale() {
    const raw = (130 / view.k) * metres();
    const power = 10 ** Math.floor(Math.log10(raw));
    const bar = [5, 2, 1].find((s) => s * power <= raw) * power;
    box.querySelector(".rc-scale").textContent = `${number(bar)} m ≈ ${number((bar / metres()) * view.k, 0)} px`;
  }

  function draw() {
    width = holder.clientWidth || 800;
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    if (!view) fit();
    drawTiles();
    drawPlan();
    drawNetwork();
    drawDraft();
    drawScale();
  }

  /* Snapping on screen (pixels of the config) --------------------------------------------------- */

  function snapAt(px, py) {
    const tol = meta.snap.px;
    let best = null;
    for (const n of project.nodes) {
      if (n.device) continue;
      const [x, y] = screen(nodeW(n));
      const d = Math.hypot(x - px, y - py);
      if (d <= tol && (!best || d < best.d)) best = { d, node: n.id, w: nodeW(n) };
    }
    if (best) return { spec: { node: best.node }, w: best.w, snap: true };
    for (const p of project.pipes) {
      const pts = p.pts.map(ptW).map(screen);
      for (let i = 0; i + 1 < pts.length; i += 1) {
        const [a, b] = [pts[i], pts[i + 1]];
        const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
        const L2 = dx * dx + dy * dy || 1;
        const t = Math.max(0, Math.min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / L2));
        const q = [a[0] + t * dx, a[1] + t * dy];
        const d = Math.hypot(q[0] - px, q[1] - py);
        if (d <= tol && (!best || d < best.d)) best = { d, pipe: p.id, w: toWorld(...q) };
      }
    }
    if (best) return { spec: { pipe: best.pipe, ...spec(best.w) }, w: best.w, snap: true };
    const w = toWorld(px, py);
    return { spec: spec(w), w, snap: false };
  }

  const target = (event) => {
    const n = event.target.closest?.("[data-node]");
    if (n) return { node: n.dataset.node };
    const p = event.target.closest?.("[data-pipe]");
    return p ? { pipe: p.dataset.pipe } : null;
  };

  function finishDraft() {
    const pts = draft.filter((d, i) => i === 0 || Math.hypot(...screen(d.w).map((v, c) => v - screen(draft[i - 1].w)[c])) > 3);
    draft = [];
    drawDraft();
    if (pts.length >= 2) options.onEdit?.({ op: "draw_pipe", points: pts.map((d) => d.spec) });
  }

  /* Events -------------------------------------------------------------------------------------- */

  svg.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const [px, py] = eventXY(event);
    const t = target(event);
    if (editable && mode === "select" && t?.node && !picking) {
      drag = { kind: "node", id: t.node, start: [px, py], moved: false };
    } else if (mode === "select" || picking || !editable) {
      drag = { kind: "pan", start: [px, py], view: { ...view }, moved: false };
    }
    if (drag) svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener("pointermove", (event) => {
    const [px, py] = eventXY(event);
    if (drag?.kind === "pan") {
      const [dx, dy] = [px - drag.start[0], py - drag.start[1]];
      drag.moved ||= Math.hypot(dx, dy) > 3;
      view = { ...drag.view, x: drag.view.x - dx / view.k, y: drag.view.y - dy / view.k };
      draw();
      return;
    }
    if (drag?.kind === "node") {
      drag.moved ||= Math.hypot(px - drag.start[0], py - drag.start[1]) > 3;
      if (drag.moved) {
        const g = svg.querySelector(`[data-node="${CSS.escape(drag.id)}"] .rc-node`);
        if (g?.tagName === "circle") { g.setAttribute("cx", px); g.setAttribute("cy", py); }
        if (g?.tagName === "rect") { g.setAttribute("x", px - 7); g.setAttribute("y", py - 7); }
        drag.at = toWorld(px, py);
      }
      return;
    }
    if (editable && mode === "draw") {
      hover = snapAt(px, py);
      drawDraft();
    }
  });
  svg.addEventListener("pointerup", () => {
    const d = drag;
    drag = null;
    if (d?.kind === "node" && d.moved && d.at) options.onEdit?.({ op: "move_node", node: d.id, point: spec(d.at) });
    if (d) svg.dataset.dragged = d.moved ? "1" : "";
  });
  svg.addEventListener("click", (event) => {
    if (svg.dataset.dragged === "1") {
      svg.dataset.dragged = "";
      return;
    }
    const [px, py] = eventXY(event);
    if (picking) {
      const w = toWorld(px, py);
      const done = picking;
      picking = null;
      done(spec(w), w);
      return;
    }
    const t = target(event);
    if (!editable || mode === "select") {
      if (t) {
        selected = t.node ?? t.pipe;
        drawNetwork();
        options.onSelect?.(t.node ? { node: project.nodes.find((n) => n.id === t.node) } : { pipe: project.pipes.find((p) => p.id === t.pipe) });
      }
      return;
    }
    if (mode === "draw") {
      draft.push(snapAt(px, py));
      drawDraft();
    } else if (mode === "node") {
      options.onEdit?.({ op: "place_node", kind, point: snapAt(px, py).spec.node ? spec(toWorld(px, py)) : snapAt(px, py).spec });
    } else if (mode === "split" && t?.pipe) {
      options.onEdit?.({ op: "split_pipe", pipe: t.pipe, point: spec(toWorld(px, py)) });
    } else if (mode === "delete" && t) {
      options.onEdit?.({ op: "delete", target: t.node ?? t.pipe });
    }
  });
  svg.addEventListener("dblclick", (event) => {
    if (editable && mode === "draw") {
      event.preventDefault();
      finishDraft();
    }
  });
  svg.addEventListener("wheel", (event) => {
    event.preventDefault();
    const [px, py] = eventXY(event);
    const before = toWorld(px, py);
    view.k *= event.deltaY < 0 ? 1.25 : 0.8;
    const after = toWorld(px, py);
    view.x += before[0] - after[0];
    view.y += before[1] - after[1];
    draw();
  }, { passive: false });
  const onKey = (event) => {
    if (event.key === "Escape" && draft.length) {
      draft = [];
      drawDraft();
    }
  };
  document.addEventListener("keydown", onKey);
  box.querySelector(".lp-buttons").addEventListener("click", (event) => {
    const z = event.target.closest("[data-zoom]")?.dataset.zoom;
    if (z === "in") view.k *= 1.5;
    if (z === "out") view.k /= 1.5;
    if (z === "all") fit();
    if (z) draw();
  });
  const resize = new ResizeObserver(() => draw());
  resize.observe(holder);
  draw();

  return {
    update(next) {
      project = next;
      if (selected && !project.nodes.some((n) => n.id === selected) && !project.pipes.some((p) => p.id === selected)) selected = null;
      draw();
    },
    setMode(next, nodeKind) {
      mode = next;
      if (nodeKind) kind = nodeKind;
      draft = [];
      hover = null;
      svg.dataset.mode = next;
      drawDraft();
    },
    setStyle(next) {
      style = next ?? defaultStyle;
      drawNetwork();
    },
    setLabels(on) {
      labels = on;
      drawNetwork();
    },
    setBackground(layer) {
      background = layer;
      drawTiles();
    },
    setPlan(next, opacity = planOpacity) {
      plan = next;
      planOpacity = opacity;
      drawPlan();
    },
    pick(callback) {
      picking = callback;
    },
    select(id) {
      selected = id;
      drawNetwork();
    },
    zoomTo({ lonlat, xy }) {
      const w = geo() && lonlat ? world(...lonlat) : xy ? [xy[0], -xy[1]] : null;
      if (!w) return;
      view = { x: w[0], y: w[1], k: Math.max(view.k, (width / 300) * metres()) };
      draw();
      $g("marks").innerHTML = html`<circle class="rc-mark" cx="${width / 2}" cy="${height / 2}" r="16"/>`;
      setTimeout(() => { $g("marks").innerHTML = ""; }, 2500);
    },
    fit() {
      fit();
      draw();
    },
    remove() {
      resize.disconnect();
      document.removeEventListener("keydown", onKey);
    },
  };
}
