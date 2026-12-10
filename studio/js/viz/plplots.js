// Small SVG plots of the group « Profil en long » (spec_M14 §3, §7): TN and projet as read from the drawing, and the
// depth chart (colours by depth class, flat stretches, optimised line). Display only: every level, class and stretch
// comes from the engine; no library, nothing is asked to the Internet.

import { html, number } from "../format.js";

const W = 900;
const H = 300;
const L = 58;
const R = 16;
const TOP = 14;
const BOTTOM = 34;
const NICE = [1, 2, 5, 10];

const finite = (x) => typeof x === "number" && Number.isFinite(x);

function niceStep(span, count) {
  const raw = span / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  return (NICE.find((s) => s * power >= raw) ?? 10) * power;
}

function scales(pk, levels, extra = 0) {
  const xs = pk.filter(finite);
  const ys = levels.filter(finite);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const y0 = Math.min(...ys);
  const y1 = Math.max(...ys);
  const pad = Math.max((y1 - y0) * 0.08, 0.5) + extra;
  const lo = y0 - pad;
  const hi = y1 + pad;
  const sx = (x) => L + ((x - x0) / Math.max(x1 - x0, 1e-9)) * (W - L - R);
  const sy = (y) => TOP + ((hi - y) / Math.max(hi - lo, 1e-9)) * (H - TOP - BOTTOM);
  return { sx, sy, x0, x1, lo, hi };
}

function axes({ sx, sy, x0, x1, lo, hi }) {
  const xStep = niceStep(x1 - x0 || 1, 8);
  const yStep = niceStep(hi - lo, 5);
  const xt = [];
  for (let v = Math.ceil(x0 / xStep) * xStep; v <= x1 + 1e-9; v += xStep) xt.push(v);
  const yt = [];
  for (let v = Math.ceil(lo / yStep) * yStep; v <= hi + 1e-9; v += yStep) yt.push(v);
  return html`<g class="pl-axis">
    ${yt.map((v) => html`<line x1="${L}" x2="${W - R}" y1="${sy(v)}" y2="${sy(v)}" class="grid"/>
      <text x="${L - 6}" y="${sy(v) + 4}" text-anchor="end">${number(v, 0)}</text>`)}
    ${xt.map((v) => html`<text x="${sx(v)}" y="${H - BOTTOM + 16}" text-anchor="middle">${number(v, 0)}</text>`)}
    <text x="${W - R}" y="${H - 4}" text-anchor="end" class="unit">PK (m) · niveau (m NGT)</text></g>`;
}

function path(xs, ys, sx, sy) {
  let d = "";
  let pen = false;
  xs.forEach((x, i) => {
    if (!finite(x) || !finite(ys[i])) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${sx(x).toFixed(1)} ${sy(ys[i]).toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** TN and projet as read, with the points still to review drawn as red rings. `flag` = indices of those points. */
export function readPlot(box, plot, { flag = [], labels }) {
  const levels = [...plot.tn, ...plot.projet];
  if (!plot.pk.some(finite) || !levels.some(finite)) {
    box.innerHTML = html`<p class="hint">${labels.none}</p>`;
    return;
  }
  const s = scales(plot.pk, levels);
  box.innerHTML = html`<svg viewBox="0 0 ${W} ${H}" class="pl-plot" role="img" aria-label="${labels.title}">
    ${axes(s)}
    <path d="${path(plot.pk, plot.tn, s.sx, s.sy)}" class="pl-line tn"/>
    <path d="${path(plot.pk, plot.projet, s.sx, s.sy)}" class="pl-line projet"/>
    ${flag.filter((i) => finite(plot.pk[i])).map((i) => html`<circle cx="${s.sx(plot.pk[i])}" cy="${s.sy(finite(plot.projet[i]) ? plot.projet[i] : plot.tn[i])}" r="7" class="pl-ring"><title>${labels.flag}</title></circle>`)}</svg>
    <p class="pl-legend"><span class="pl-key tn"></span>${labels.tn} <span class="pl-key projet"></span>${labels.projet}
      ${flag.length ? html`<span class="pl-key ring"></span>${labels.flag}` : ""}</p>`;
}

const CLASSES = ["insuffisante", "normale", "avertissement", "forte"];
export const classOrder = CLASSES;

/**
 * Depth chart. `depth` = DepthReview of the engine, `redesign` = RedesignResult (proposal, never adopted).
 * options: labels (French texts), showB (variant B line), onSelect(i).
 * Returns {setVariantB(on)}.
 */
export function depthChart(box, depth, redesign, { labels, showB = false }) {
  const pts = depth.points;
  const pk = pts.map((p) => p.pk_m);
  const after = redesign.points.length ? redesign.points.map((p) => p.projet_after_m) : null;
  const b = redesign.variant_b ? redesign.variant_b.projet_after_m : null;
  const all = [...pts.map((p) => p.tn_m), ...pts.map((p) => p.projet_m), ...(after ?? []), ...(b ?? [])];
  const s = scales(pk, all);
  const segments = pts.slice(1).map((p, i) => {
    const a = pts[i];
    const cls = [a.depth_class, p.depth_class].find((c) => c !== "normale") ?? "normale"; // a stretch takes the class of its end that is not normal
    return { d: `M${s.sx(a.pk_m).toFixed(1)} ${s.sy(a.projet_m).toFixed(1)}L${s.sx(p.pk_m).toFixed(1)} ${s.sy(p.projet_m).toFixed(1)}`, cls };
  });
  const flat = depth.flat_segments.map((f) => ({ x: s.sx(pts[f.i0].pk_m), w: s.sx(pts[f.i1].pk_m) - s.sx(pts[f.i0].pk_m), text: f.message }));
  const draw = (withB) => {
    box.innerHTML = html`<svg viewBox="0 0 ${W} ${H}" class="pl-plot depth" role="img" aria-label="${labels.chart_title}">
      ${axes(s)}
      ${flat.map((f) => html`<rect x="${f.x}" y="${TOP}" width="${Math.max(f.w, 2)}" height="${H - TOP - BOTTOM}" class="pl-flat"><title>${f.text}</title></rect>`)}
      <path d="${path(pk, pts.map((p) => p.tn_m), s.sx, s.sy)}" class="pl-line tn"/>
      ${segments.map((g) => html`<path d="${g.d}" class="pl-seg cl-${g.cls}"/>`)}
      ${after ? html`<path d="${path(pk, after, s.sx, s.sy)}" class="pl-line proposal"/>` : ""}
      ${withB && b ? html`<path d="${path(pk, b, s.sx, s.sy)}" class="pl-line variant-b"/>` : ""}
      ${pts.map((p) => html`<circle cx="${s.sx(p.pk_m)}" cy="${s.sy(p.projet_m)}" r="3.4" class="pl-dot cl-${p.depth_class}"><title>${p.message}</title></circle>`)}</svg>`;
  };
  draw(showB);
  return { setVariantB: draw };
}
