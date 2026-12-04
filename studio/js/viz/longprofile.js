// Longitudinal profile of a pipe (spec_studio_reseau 1): overview strip, lanes of equipment, levels, and the
// bands of the real drawings. Display only: every level, pressure and class comes from the engine.

import { html, number } from "../format.js";

const LEFT = 136; // names of the bands and of the lanes
const RIGHT = 20;
const LANE = 30;
const LANES_TOP = 18;
const PLOT_TOP = LANES_TOP + 2 * LANE;
const PLOT = 340;
const MIN_SPAN_M = 60;
const EXAGGERATION = 10; // like 1/1000 and 1/100 on the drawings
const PAD = 0.06; // free height above and under the lines
const CHAR = 6.4; // width of a character of the bands, px
const STEPS = [1, 2, 5];
const AREAS = ["n", "l", "o"]; // colours from the worst class to the best one: red, orange, green
const FRONT_SHARE = 0.7; // part of the animation for the water; the rest for the grade line

const BANDS = [
  { key: "number", label: "Points", height: 34 },
  { key: "tn", label: "TN (m NGT)", height: 48 },
  { key: "projet", label: "Projet (m NGT)", height: 48 },
  { key: "partial", label: "Dist. partielles (m)", height: 42 },
  { key: "pk", label: "Dist. cumulées (m)", height: 56 },
  { key: "depth", label: "Profondeur (m)", height: 34 },
  { key: "slope", label: "Pente", height: 36 },
];
const VERTICAL_GAP = 13; // two values written vertically need this distance, px

export const m2 = (x) => number(x, 2);
export const pkText = (x, decimals = 0) => `PK ${number(x, decimals)}`;

const clamp = (x, a, b) => Math.min(Math.max(x, a), b);

/** Symbol of the legend of the drawings: double circle and arrow, up = ventouse, down = vidange. */
export const symbol = (type, x, y) => {
  const s = type === "ventouse" ? -1 : 1;
  return html`<g class="valve ${type}" transform="translate(${x} ${y - s * 5})"><circle r="3"/><circle r="5"/>
    <path d="M-1 ${5 * s}V${12 * s}M1 ${5 * s}V${12 * s}M-4 ${9 * s}L0 ${14 * s}L4 ${9 * s}"/></g>`;
};

/** Round marks of an axis: about one every `px` pixels for a scale of `k` px per unit. */
function ticks(a, b, k, px) {
  const raw = px / k;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = (STEPS.find((s) => s * power >= raw) ?? 10) * power;
  const out = [];
  for (let n = Math.ceil(a / step - 1e-9); n * step <= b + 1e-9; n += 1) out.push(n * step + 0); // + 0: no "-0"
  return { out, decimals: Math.max(0, -Math.floor(Math.log10(step) + 1e-9)) };
}

const nearest = (pk, x) => pk.reduce((best, v, i) => (Math.abs(v - x) < Math.abs(pk[best] - x) ? i : best), 0);

/**
 * Chart in `box` for a profile `data` (GET /api/reseau/profiles/...).
 * options: bands (draw the bands), equipment ("both" | "real" | "proposed"), height (of the levels),
 *   onSelect(i) (a surveyed point is chosen).
 * Returns {levels(values), equipment(mode), fill(t), select(i), show(pkA, pkB), stop()}.
 * levels: {H, classes, Hs, pn_line, static} of the engine; with `envelope` {H_max, H_min, pn_line, classes} the
 *   chart shows the water hammer instead of the steady pressures.
 */
export function mountLongProfile(box, data, { bands = true, equipment = "both", height = PLOT, envelope = null, onSelect } = {}) {
  const { points: p, levels: base, blocks, structures, labels } = data;
  const { pk } = p;
  const first = pk[0];
  const last = pk.at(-1);
  const rows = data.equipment.rows;
  const cavitation = data.hammer.cavitation_line;
  const thickness = 2 + data.pipe.DE_mm / 45; // by DE
  const id = `lp${Math.random().toString(36).slice(2, 8)}`;
  let levels = { H: base.H, classes: base.classes, Hs: base.Hs, pn_line: base.pn_line, static: base.static, envelope };
  let mode = equipment;
  let view = [first, last];
  let exact = null; // vertical exaggeration like the drawings; null until the first drawing chooses
  let chosen = null;
  let t = 1; // 1 = full of water, at rest
  let width = 0;
  let frame = 0;

  box.classList.add("long-profile");
  box.innerHTML = html`
    <div class="lp-tools">
      <div class="lp-buttons" role="group" aria-label="Zoom">
        <button type="button" data-zoom="out" aria-label="Dézoomer" title="Dézoomer">−</button>
        <button type="button" data-zoom="in" aria-label="Zoomer" title="Zoomer">+</button>
        <button type="button" data-zoom="left" aria-label="Vers l'amont" title="Vers l'amont">◀</button>
        <button type="button" data-zoom="right" aria-label="Vers l'aval" title="Vers l'aval">▶</button>
        <button type="button" data-zoom="all">Tout le tracé</button>
      </div>
      <fieldset class="segmented"><legend class="visually-hidden">Échelle verticale</legend>
        <label><input type="radio" name="${id}-scale" value="exact"><span>Hauteurs ×${EXAGGERATION}, comme le plan</span></label>
        <label><input type="radio" name="${id}-scale" value="fit"><span>Hauteurs ajustées</span></label></fieldset>
      <p class="hint lp-range" role="status"></p>
    </div>
    <div class="lp-mini" title="Glissez pour déplacer la fenêtre"></div>
    <div class="lp-chart" tabindex="0" role="group"
      aria-label="Profil en long. Flèches gauche et droite : point précédent ou suivant. Plus et moins : zoom."></div>
    <p class="hint lp-message"></p>`;
  const $ = (s) => box.querySelector(s);
  const mini = $(".lp-mini");
  const chart = $(".lp-chart");

  const inner = () => width - LEFT - RIGHT;
  const X = (x) => LEFT + ((x - view[0]) / (view[1] - view[0])) * inner();
  const at = (px) => view[0] + ((px - LEFT) / inner()) * (view[1] - view[0]);

  /** Indexes of the points of the window, with one more on each side. */
  function visible() {
    const inside = pk.map((_, i) => i).filter((i) => pk[i] >= view[0] && pk[i] <= view[1]);
    const a = inside.length ? inside[0] : pk.findIndex((x) => x > view[0]);
    const b = inside.length ? inside.at(-1) : a - 1;
    const from = Math.max(a - 1, 0);
    return pk.map((_, i) => i).slice(from, Math.min(b + 1, pk.length - 1) + 1);
  }

  /* Vertical scale ---------------------------------------------------------------------------- */

  function verticalScale(seen) {
    const of = (list) => seen.map((i) => list[i]);
    const ground = [...of(p.tn), ...of(base.z)];
    const wanted = [...ground, ...of(levels.H), levels.Hs];
    if (levels.envelope) wanted.push(...of(levels.envelope.H_max), ...of(levels.envelope.H_min));
    let low = Math.min(...wanted);
    let high = Math.max(...wanted);
    const pn = levels.envelope?.pn_line ?? levels.pn_line;
    if (pn < low && low - pn < (high - low)) low = pn; // shown when it does not flatten the rest
    const margin = Math.max(PAD * (high - low), 0.5);
    low -= margin;
    high += margin;
    const ten = (EXAGGERATION * inner()) / (view[1] - view[0]);
    exact ??= (high - low) * ten <= height;
    let k = height / (high - low);
    if (exact) {
      k = ten;
      const room = height / k;
      if (high - low > room) low = Math.min(...ground) - 0.1 * room; // the pipe first, as on the drawings
      else low -= (room - (high - low)) / 2;
      high = low + room;
    }
    return { k, low, high };
  }

  /* Drawing ----------------------------------------------------------------------------------- */

  const line = (seen, list, Y) => seen.map((i, n) => `${n ? "L" : "M"}${X(pk[i]).toFixed(1)} ${Y(list[i]).toFixed(1)}`).join("");

  /** Area between two lines, one shape per run of intervals of the same class: the worst of its two ends. */
  function areas(seen, up, down, letters, order, names, Y) {
    const worst = (a, b) => (order.indexOf(letters[a]) < order.indexOf(letters[b]) ? letters[a] : letters[b]);
    const out = [];
    for (let n = 0; n + 1 < seen.length;) {
      const letter = worst(seen[n], seen[n + 1]);
      let end = n + 1;
      while (end + 1 < seen.length && worst(seen[end], seen[end + 1]) === letter) end += 1;
      const part = seen.slice(n, end + 1);
      out.push(html`<path class="area-${names[order.indexOf(letter)]}" d="${line(part, up, Y)}${line([...part].reverse(), down, Y).replace("M", "L")}Z"/>`);
      n = end;
    }
    return out;
  }

  /** Stretches of the pipe where the static pressure is above the PN. */
  function overPressure(seen, Y) {
    const d = seen.slice(1).map((j, n) => [seen[n], j]).filter((ends) => ends.some((i) => levels.static[i] === "x"))
      .map((ends) => line(ends, base.z, Y)).join("");
    return d ? html`<path class="pipe-over" style="stroke-width: ${thickness + 1}" d="${d}"/>` : "";
  }

  function lanes() {
    const shown = (x) => x !== null && x >= view[0] && x <= view[1];
    const y = { real: LANES_TOP + LANE / 2, proposed: LANES_TOP + LANE * 1.5 };
    const on = { real: mode !== "proposed", proposed: mode !== "real" };
    const known = data.equipment.real_available;
    const mark = (row, kind) => {
      const x = kind === "real" ? row.real_pk_m : row.pk_m;
      if (!on[kind] || !shown(x)) return "";
      const alone = known && !row.matched; // only on the drawing, or only proposed
      const name = `${row.label} ${kind === "real" ? "du plan" : "proposée"}, ${pkText(x)}${row.matched ? ", retrouvée"
        : kind === "real" ? ", sans proposition" : known ? ", à examiner" : ""}`;
      return html`<g class="lane-mark ${kind} ${alone ? "alone" : ""}" data-pk="${x}"
        ${kind === "proposed" && row.step ? html`data-step-id="${row.step}"` : ""}><title>${name}</title>
        <path class="drop" d="M${X(x)} ${y[kind] + 13}V${PLOT_TOP + height}"/>
        ${alone ? html`<circle class="ring" cx="${X(x)}" cy="${y[kind]}" r="13"/>` : ""}
        <rect class="hit" x="${X(x) - 13}" y="${y[kind] - 14}" width="26" height="28"/>${symbol(row.type, X(x), y[kind])}</g>`;
    };
    const pairs = on.real && on.proposed ? rows.filter((r) => r.matched && shown(r.pk_m) && shown(r.real_pk_m)) : [];
    return html`
      <text class="side" x="${LEFT - 18}" y="${y.real}">${known ? "Plan" : "Plan : non lu"}</text>
      <text class="side proposed" x="${LEFT - 18}" y="${y.proposed}">Proposé</text>
      <g clip-path="url(#${id}-wide)">
        ${pairs.map((r) => html`<path class="pair" d="M${X(r.real_pk_m)} ${y.real + 10}L${X(r.pk_m)} ${y.proposed - 10}"/>`)}
        ${rows.map((r) => [mark(r, "real"), mark(r, "proposed")])}</g>`;
  }

  /** Names of the structures; the ends of the pipe always, the others where there is room. */
  function places(y) {
    const names = structures.map((s) => ({ x: s.pk_m, text: s.name }));
    if (!names.some((s) => Math.abs(s.x - first) < 10)) names.unshift({ x: first, text: labels.start });
    if (!names.some((s) => Math.abs(s.x - last) < 10)) names.push({ x: last, text: labels.end });
    let free = -Infinity;
    return names.sort((a, b) => a.x - b.x).filter((s) => s.x >= view[0] - 10 && s.x <= view[1] + 10).map((s) => {
      const x = clamp(X(s.x), LEFT, width - RIGHT);
      const long = s.text.length * 7;
      const anchor = x - long / 2 < LEFT ? "start" : x + long / 2 > width - RIGHT ? "end" : "middle";
      const start = { start: x, end: x - long, middle: x - long / 2 }[anchor];
      if (start < free) return "";
      free = start + long + 8;
      return html`<text class="place-name" x="${x}" y="${y}" text-anchor="${anchor}">${s.text}</text>`;
    });
  }

  function bandRows(top, seen) {
    const inside = seen.filter((i) => pk[i] >= view[0] && pk[i] <= view[1]);
    let free = -Infinity;
    const written = inside.filter((i) => { // the same points on every band
      if (X(pk[i]) - free < VERTICAL_GAP) return false;
      free = X(pk[i]);
      return true;
    });
    const all = written.length === inside.length;
    const text = { number: (i) => `${p.number[i]}${p.flagged[i] ? "*" : ""}`, tn: (i) => m2(p.tn[i]), projet: (i) => m2(p.projet[i]),
      pk: (i) => m2(pk[i]), depth: (i) => m2(p.depth[i]) };
    const upright = (x, y, s, name = "") => html`<text class="band-value ${name}" transform="translate(${x} ${y}) rotate(-90)">${s}</text>`;
    const flat = (x, y, s) => html`<text class="band-value" x="${x}" y="${y}">${s}</text>`;

    const partial = (y, h) => {
      if (!all) return html`<text class="band-hint" x="${LEFT + 8}" y="${y + h / 2}">Zoomez pour lire les distances partielles.</text>`;
      return p.partial.map((d, i) => {
        const [a, b] = [X(pk[i]), X(pk[i + 1])];
        const x = (a + b) / 2;
        if (b < LEFT || a > width - RIGHT) return "";
        const s = m2(d);
        return html`<path class="tick" d="M${a} ${y}v${h}M${b} ${y}v${h}"/>${x < LEFT || x > width - RIGHT ? ""
          : b - a > s.length * CHAR + 4 ? flat(x, y + h / 2, s) : upright(x, y + h / 2, s)}`;
      });
    };
    const slopes = (y, h) => blocks.filter((b) => b.pk_end_m > view[0] && b.pk_start_m < view[1]).map((b) => {
      const a = Math.max(X(b.pk_start_m), LEFT);
      const c = Math.min(X(b.pk_end_m), width - RIGHT);
      const mid = (a + c) / 2;
      const slope = `P = ${number(b.P, 3)} m/m`;
      const full = `${b.type}  L = ${m2(b.L_m)} m  ${slope}`;
      const tilt = { RAMPE: `M${a} ${y + h - 2}L${c} ${y + 2}`, PENTE: `M${a} ${y + 2}L${c} ${y + h - 2}` }[b.type] ?? `M${a} ${y + h / 2}H${c}`;
      return html`<g class="slope-block ${b.too_flat ? "too-flat" : ""}" data-step-id="${b.step}">
        <title>${full}${b.too_flat ? ", pente sous le minimum" : ""}. Points ${b.point_start} à ${b.point_end}</title>
        <rect x="${a}" y="${y}" width="${Math.max(c - a, 0)}" height="${h}"/><path d="${tilt}"/>
        ${c - a > full.length * CHAR ? flat(mid, y + h / 2, full)
          : c - a > slope.length * CHAR + 4 ? [flat(mid, y + h / 2 - 7, `${b.type} ${m2(b.L_m)} m`), flat(mid, y + h / 2 + 8, slope)] : ""}</g>`;
    });

    let y = top;
    const body = BANDS.map((b) => {
      const start = y;
      y += b.height;
      const mid = start + b.height / 2;
      const content = b.key === "slope" ? slopes(start, b.height) : b.key === "partial" ? partial(start, b.height)
        : written.map((i) => upright(X(pk[i]), mid, text[b.key](i), b.key === "depth" && p.cover[i] ? "out" : ""));
      return html`<path class="band-line" d="M0 ${start}H${width - RIGHT}"/>
        <text class="side" x="${LEFT - 10}" y="${mid}">${b.label}</text><g clip-path="url(#${id}-wide)">${content}</g>`;
    });
    return { body: html`${body}<path class="band-line" d="M0 ${y}H${width - RIGHT}"/>`, bottom: y + 1,
      hint: all ? "" : `Bandes : ${written.length} points écrits sur ${inside.length}, zoomez pour tout lire.` };
  }

  function drawMini() {
    const h = 46;
    const low = Math.min(...base.z);
    const high = Math.max(...p.tn);
    const px = (x) => LEFT + ((x - first) / (last - first)) * inner();
    const py = (z) => h - 6 - ((z - low) / (high - low || 1)) * (h - 14);
    const path = (list) => list.map((z, i) => `${i ? "L" : "M"}${px(pk[i]).toFixed(1)} ${py(z).toFixed(1)}`).join("");
    const letters = levels.envelope?.classes ?? levels.classes;
    const wrong = (i) => letters[i] !== "o" || levels.static[i] === "x";
    const bad = pk.slice(1).map((x, i) => (wrong(i) || wrong(i + 1)
      ? `M${px(pk[i])} ${py(base.z[i])}L${px(x)} ${py(base.z[i + 1])}` : "")).join("");
    mini.innerHTML = html`<svg width="${width}" height="${h}" aria-hidden="true">
      <text class="side" x="${LEFT - 10}" y="${h / 2}">Tracé : ${number(last - first, 0)} m</text>
      <rect class="mini-back" x="${LEFT}" y="0" width="${inner()}" height="${h}"/>
      <path class="line-tn" d="${path(p.tn)}"/><path class="mini-pipe" d="${path(base.z)}"/><path class="mini-bad" d="${bad}"/>
      <rect class="mini-window" x="${px(view[0])}" y="1" width="${Math.max(px(view[1]) - px(view[0]), 4)}" height="${h - 2}"/></svg>`;
  }

  function draw() {
    frame = 0;
    width = Math.floor(chart.clientWidth);
    if (width < LEFT + RIGHT + 50) return;
    const seen = visible();
    const { k, low, high } = verticalScale(seen);
    const bottom = PLOT_TOP + height;
    const Y = (z) => bottom - (z - low) * k;
    const { envelope: env } = levels;
    const pn = env?.pn_line ?? levels.pn_line;
    const scale = inner() / (view[1] - view[0]);
    const zTicks = ticks(low, high, k, 46);
    const xTicks = ticks(view[0], view[1], scale, 90);
    const below = bands ? bandRows(bottom + 24, seen) : null;
    const total = below?.bottom ?? bottom + 24;
    const z = line(seen, base.z, Y);
    chart.innerHTML = html`<svg width="${width}" height="${total}" aria-hidden="true">
      <defs>
        <clipPath id="${id}-plot"><rect x="${LEFT}" y="${PLOT_TOP}" width="${inner()}" height="${height}"/></clipPath>
        <clipPath id="${id}-wide"><rect x="${LEFT - 14}" y="0" width="${inner() + 28}" height="${total}"/></clipPath>
        <clipPath id="${id}-water"><rect class="clip-water" x="${LEFT}" y="${PLOT_TOP}" width="0" height="${height}"/></clipPath>
        <clipPath id="${id}-head"><rect class="clip-head" x="${LEFT}" y="${PLOT_TOP}" width="0" height="${height}"/></clipPath>
      </defs>
      ${places(12)}
      <g class="axis">${zTicks.out.map((v) => html`<path class="grid" d="M${LEFT} ${Y(v)}H${width - RIGHT}"/>
        <text class="side" x="${LEFT - 10}" y="${Y(v)}">${number(v, zTicks.decimals)}</text>`)}
        ${xTicks.out.map((v) => html`<path class="grid" d="M${X(v)} ${PLOT_TOP}V${bottom + 5}"/>
        <text class="pk" x="${X(v)}" y="${bottom + 16}">${number(v, 0)}</text>`)}</g>
      <text class="axis-name" x="4" y="${PLOT_TOP + 8}">Cote (m NGT)</text><text class="axis-name" x="4" y="${bottom + 16}">PK (m)</text>
      <g clip-path="url(#${id}-plot)">
        <path class="ground" d="${line(seen, p.tn, Y)}L${X(pk[seen.at(-1)])} ${bottom}L${X(pk[seen[0]])} ${bottom}Z"/>
        <g clip-path="url(#${id}-head)">
          ${env ? areas(seen, env.H_min, base.z, env.classes, "cno", AREAS, Y) : areas(seen, levels.H, base.z, levels.classes, "nlo", AREAS, Y)}</g>
        <path class="line-pn" d="M${LEFT} ${Y(pn)}H${width - RIGHT}"/>
        ${env ? html`<path class="line-cavitation" d="${line(seen, cavitation, Y)}"/>` : ""}
        <path class="line-static" d="M${LEFT} ${Y(levels.Hs)}H${width - RIGHT}"/>
        <path class="line-empty" style="stroke-width: ${thickness}" d="${z}"/>
        <g clip-path="url(#${id}-water)"><path class="line-pipe" style="stroke-width: ${thickness}" d="${z}"/>${overPressure(seen, Y)}</g>
        <path class="line-tn" d="${line(seen, p.tn, Y)}"/>
        <g clip-path="url(#${id}-head)"><path class="line-head" d="${line(seen, levels.H, Y)}"/>
          ${env ? html`<path class="line-max" d="${line(seen, env.H_max, Y)}"/><path class="line-min" d="${line(seen, env.H_min, Y)}"/>` : ""}</g>
        <path class="front"/>
        ${chosen === null ? "" : html`<path class="chosen-line" d="M${X(pk[chosen])} ${PLOT_TOP}V${bottom}"/>
          <circle class="chosen" cx="${X(pk[chosen])}" cy="${Y(base.z[chosen])}" r="5"/>`}
      </g>
      ${lanes()}
      <path class="hover-line"/>
      ${below?.body ?? ""}</svg>`;
    drawMini();
    drawWater();
    $(".lp-range").textContent = `PK ${number(view[0], 0)} à ${number(view[1], 0)} m, hauteurs ×${number(k / scale, k / scale < 20 ? 1 : 0)}`;
    $(`[value=${exact ? "exact" : "fit"}]`).checked = true;
    $(".lp-message").textContent = [
      Math.min(...seen.map((i) => levels.H[i])) > high ? "La ligne piézométrique est au-dessus du cadre : choisissez « Hauteurs ajustées » pour la voir." : "",
      pn < low ? "La limite du PN est sous le cadre." : "",
      below?.hint ?? "",
      bands && p.flagged.some(Boolean) ? "* valeur corrigée ou déduite à la lecture du plan." : "",
    ].filter(Boolean).join(" ");
    const full = view[1] - view[0] >= last - first - 1e-6;
    $('[data-zoom="out"]').disabled = full;
    $('[data-zoom="all"]').disabled = full;
    $('[data-zoom="in"]').disabled = view[1] - view[0] <= MIN_SPAN_M + 1e-6;
    $('[data-zoom="left"]').disabled = view[0] <= first;
    $('[data-zoom="right"]').disabled = view[1] >= last;
  }

  /** Filling: the water goes down the pipe, then the grade line appears from upstream. */
  function drawWater() {
    const water = first + (last - first) * Math.min(t / FRONT_SHARE, 1);
    const head = first + (last - first) * clamp((t - FRONT_SHARE) / (1 - FRONT_SHARE), 0, 1);
    const upTo = (x) => (t >= 1 ? inner() : clamp(X(x) - LEFT, 0, inner()));
    chart.querySelector(".clip-water")?.setAttribute("width", upTo(water));
    chart.querySelector(".clip-head")?.setAttribute("width", upTo(head));
    const moving = t > 0 && t < FRONT_SHARE;
    chart.querySelector(".front")?.setAttribute("d", moving ? `M${X(water)} ${PLOT_TOP}V${PLOT_TOP + height}` : "");
    chart.querySelectorAll(".lane-mark").forEach((g) => { // the air leaves through the ventouses just behind the front
      const behind = water - Number(g.dataset.pk);
      g.classList.toggle("venting", moving && behind >= 0 && behind < 0.05 * (last - first) && g.querySelector(".ventouse") !== null);
    });
  }

  const refresh = () => { frame ||= requestAnimationFrame(draw); };

  /* Window ------------------------------------------------------------------------------------ */

  function show(a, b) {
    const span = clamp(b - a, Math.min(MIN_SPAN_M, last - first), last - first);
    const start = clamp((a + b - span) / 2, first, last - span);
    view = [start, start + span];
    refresh();
  }
  const zoom = (factor, around = (view[0] + view[1]) / 2) =>
    show(around - (around - view[0]) * factor, around + (view[1] - around) * factor);
  const move = (share) => show(view[0] + share * (view[1] - view[0]), view[1] + share * (view[1] - view[0]));
  const center = (x) => show(x - (view[1] - view[0]) / 2, x + (view[1] - view[0]) / 2);
  const ACTIONS = { in: () => zoom(0.5), out: () => zoom(2), left: () => move(-0.5), right: () => move(0.5), all: () => show(first, last) };

  function select(i) {
    chosen = i;
    if (pk[i] < view[0] || pk[i] > view[1]) center(pk[i]);
    refresh();
    onSelect?.(i);
  }

  box.addEventListener("click", (event) => ACTIONS[event.target.closest("[data-zoom]")?.dataset.zoom]?.());
  box.addEventListener("change", (event) => {
    if (event.target.name !== `${id}-scale`) return;
    exact = event.target.value === "exact";
    refresh();
  });
  chart.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step) select(clamp((chosen ?? (step > 0 ? -1 : pk.length)) + step, 0, pk.length - 1));
    else if (event.key === "+") zoom(0.5);
    else if (event.key === "-") zoom(2);
    else return;
    event.preventDefault();
  });
  const local = (event) => event.clientX - chart.getBoundingClientRect().left;
  chart.addEventListener("wheel", (event) => { // the page still scrolls with the wheel alone
    if (!event.ctrlKey && !event.shiftKey) return;
    event.preventDefault();
    if (event.ctrlKey) zoom(event.deltaY > 0 ? 1.25 : 0.8, clamp(at(local(event)), ...view));
    else move(Math.sign(event.deltaX || event.deltaY) * 0.1);
  }, { passive: false });

  const inPlot = (x) => x >= LEFT && x <= width - RIGHT;
  let drag = null;
  chart.addEventListener("pointerdown", (event) => {
    if (event.button === 0) drag = { x: event.clientX, view: [...view], moved: false };
  });
  chart.addEventListener("pointermove", (event) => {
    if (drag && event.buttons) {
      const dx = event.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) > 4) {
        drag.moved = true;
        chart.setPointerCapture(event.pointerId);
      }
      const shift = (-dx / inner()) * (drag.view[1] - drag.view[0]);
      if (drag.moved) show(drag.view[0] + shift, drag.view[1] + shift);
      return;
    }
    const x = local(event);
    const i = inPlot(x) ? nearest(pk, at(x)) : null;
    chart.querySelector(".hover-line")?.setAttribute("d", i === null ? "" : `M${X(pk[i])} ${PLOT_TOP}v${height}`);
    chart.title = i === null ? "" : `Point ${p.number[i]}, ${pkText(pk[i], 2)} m, TN ${m2(p.tn[i])}, projet ${m2(p.projet[i])}`;
  });
  chart.addEventListener("pointerup", (event) => {
    const x = local(event);
    if (drag && !drag.moved && inPlot(x) && !event.target.closest("[data-step-id]")) select(nearest(pk, at(x)));
    drag = null;
  });
  chart.addEventListener("pointercancel", () => { drag = null; });
  chart.addEventListener("pointerleave", () => chart.querySelector(".hover-line")?.setAttribute("d", ""));

  const jump = (event) =>
    center(first + ((event.clientX - mini.getBoundingClientRect().left - LEFT) / inner()) * (last - first));
  mini.addEventListener("pointerdown", (event) => {
    mini.setPointerCapture(event.pointerId);
    jump(event);
  });
  mini.addEventListener("pointermove", (event) => { if (event.buttons) jump(event); });

  const observer = new ResizeObserver(() => { if (Math.floor(chart.clientWidth) !== width) refresh(); });
  observer.observe(chart);
  draw();

  return {
    levels(values) {
      levels = { ...levels, ...values };
      refresh();
    },
    equipment(next) {
      mode = next;
      refresh();
    },
    fill(next) {
      t = next;
      if (!frame) drawWater();
    },
    select,
    show,
    stop() {
      cancelAnimationFrame(frame);
      observer.disconnect();
    },
  };
}

/** Pressures along the pipe: series [{name, values, kind}], limits [{name, value, kind}], onSelect(i). */
export function mountPressures(box, data, { series, limits = [], height = 240, onSelect }) {
  const { pk, number: numbers } = data.points;
  const [first, last] = [pk[0], pk.at(-1)];
  let current = { series, limits };
  let width = 0;
  let chosen = null;
  box.classList.add("pressures");
  box.innerHTML = html`<div class="pressure-chart"></div><p class="hint pressure-read"></p>`;
  const chart = box.querySelector(".pressure-chart");
  const read = box.querySelector(".pressure-read");
  const X = (x) => LEFT + ((x - first) / (last - first)) * (width - LEFT - RIGHT);

  function draw() {
    width = Math.floor(chart.clientWidth);
    if (width < LEFT + RIGHT + 50) return;
    const all = [...current.series.flatMap((s) => s.values), ...current.limits.map((l) => l.value), 0];
    const [min, max] = [Math.min(...all), Math.max(...all)];
    const pad = 0.06 * (max - min || 1);
    const k = (height - 12) / (max - min + 2 * pad);
    const Y = (v) => height - 6 - (v - min + pad) * k;
    const ys = ticks(min - pad, max + pad, k, 40);
    const xs = ticks(first, last, (width - LEFT - RIGHT) / (last - first), 90);
    const path = (values) => values.map((v, i) => `${i ? "L" : "M"}${X(pk[i]).toFixed(1)} ${Y(v).toFixed(1)}`).join("");
    chart.innerHTML = html`<svg width="${width}" height="${height + 20}" aria-hidden="true">
      <g class="axis">${ys.out.map((v) => html`<path class="${v === 0 ? "zero" : "grid"}" d="M${LEFT} ${Y(v)}H${width - RIGHT}"/>
        <text class="side" x="${LEFT - 10}" y="${Y(v)}">${number(v, ys.decimals)}</text>`)}
        ${xs.out.map((v) => html`<path class="grid" d="M${X(v)} 6V${height}"/><text class="pk" x="${X(v)}" y="${height + 13}">${number(v, 0)}</text>`)}</g>
      <text class="axis-name" x="4" y="12">m d'eau</text><text class="axis-name" x="4" y="${height + 13}">PK (m)</text>
      ${current.limits.map((l) => html`<path class="limit ${l.kind}" d="M${LEFT} ${Y(l.value)}H${width - RIGHT}"/>
        <text class="limit-name ${l.kind}" x="${width - RIGHT - 4}" y="${Y(l.value) + (l.value < 0 ? 11 : -9)}">${l.name}</text>`)}
      ${current.series.map((s) => html`<path class="serie ${s.kind}" d="${path(s.values)}"/>`)}
      ${chosen === null ? "" : html`<path class="chosen-line" d="M${X(pk[chosen])} 6V${height}"/>
        ${current.series.map((s) => html`<circle class="chosen" cx="${X(pk[chosen])}" cy="${Y(s.values[chosen])}" r="3.5"/>`)}`}</svg>`;
    read.textContent = chosen === null ? "Passez la souris sur le graphique pour lire les valeurs d'un point. Cliquez pour ouvrir le point."
      : `Point ${numbers[chosen]}, ${pkText(pk[chosen], 2)} m : ${current.series.map((s) => `${s.name} ${m2(s.values[chosen])} m`).join(" ; ")}.`;
  }
  chart.addEventListener("pointermove", (event) => {
    const x = event.clientX - chart.getBoundingClientRect().left;
    if (x < LEFT || x > width - RIGHT) return;
    const i = nearest(pk, first + ((x - LEFT) / (width - LEFT - RIGHT)) * (last - first));
    if (i === chosen) return;
    chosen = i;
    draw();
  });
  chart.addEventListener("click", () => { if (chosen !== null) onSelect?.(chosen); });
  const observer = new ResizeObserver(() => { if (Math.floor(chart.clientWidth) !== width) draw(); });
  observer.observe(chart);
  draw();
  return {
    set(next) {
      current = { ...current, ...next };
      draw();
    },
    stop: () => observer.disconnect(),
  };
}
