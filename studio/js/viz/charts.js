// Plotly charts in the style of the Studio. During an animation Plotly draws nothing: the chart is
// complete from the start, and only a cursor and a clip rectangle move (one attribute per frame).

import { loadPlotly } from "../libs.js";

export const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export const axis = (title, options = {}) => ({
  title: { text: title, font: { size: 12 }, standoff: 8 }, gridcolor: token("--grid"), linecolor: token("--line"),
  zerolinecolor: token("--off"), fixedrange: true, ...options,
});
export const hourAxis = (options = {}) => axis("Heure", { range: [0, 24], dtick: 2, ...options });

/**
 * Draw a chart in `box`. The answer is used at once, the drawing follows when Plotly is loaded:
 * {progress(x)}: cursor at x; {progress(x, true)}: the curves are also cut there; {stop()}.
 * `onDraw(Plotly, plot)` runs after every drawing (first one, resize).
 */
export function mountChart(box, traces, layout, { onDraw } = {}) {
  box.classList.add("chart");
  box.innerHTML = `<p class="hint chart-message">Chargement du graphique…</p>`;
  let gone = false;
  let at = null; // last progress asked
  let plot = null;
  let lib = null;
  let cursor = null;
  let clips = [];
  let scale = null;
  const resize = new ResizeObserver(() => lib.Plots.resize(plot));

  const apply = () => {
    if (!scale || !at) return;
    const px = scale.length * Math.min(Math.max((at.x - scale.x0) / (scale.x1 - scale.x0), 0), 1);
    cursor.style.transform = `translateX(${scale.offset + px}px)`;
    clips.forEach((c) => c.setAttribute("width", at.cut ? px : scale.length));
  };
  const measure = () => { // Plotly draws its SVG again after a resize
    const { xaxis, _size: size } = plot._fullLayout;
    scale = { offset: xaxis._offset, length: xaxis._length, x0: xaxis.range[0], x1: xaxis.range[1] };
    clips = [...plot.querySelectorAll("clipPath.plotclip rect")];
    Object.assign(cursor.style, { top: `${size.t}px`, height: `${size.h}px` });
    apply();
    onDraw?.(lib, plot);
  };

  loadPlotly().then(async (Plotly) => {
    if (gone) return;
    lib = Plotly;
    box.innerHTML = `<div class="plot"></div><span class="cursor" hidden></span>`;
    plot = box.querySelector(".plot");
    cursor = box.querySelector(".cursor");
    cursor.hidden = !at;
    await Plotly.newPlot(plot, traces, {
      font: { family: token("--font"), size: 12, color: token("--ink") },
      margin: { l: 56, r: 12, t: 12, b: 40 }, paper_bgcolor: "transparent", plot_bgcolor: "transparent",
      separators: ", ", dragmode: false, showlegend: false, hoverlabel: { font: { family: token("--font") } },
      ...layout,
    }, { displayModeBar: false, doubleClick: false });
    if (gone) return;
    plot.on("plotly_afterplot", measure);
    measure();
    resize.observe(box);
  }).catch((error) => { // no internet: the tables keep every number
    console.warn(error);
    if (!gone) box.innerHTML = `<p class="hint chart-message">Le graphique ne peut pas s'afficher (connexion internet). Les valeurs restent dans les tableaux.</p>`;
  });

  return {
    progress(x, cut = false) {
      at = { x, cut };
      if (cursor) cursor.hidden = false;
      apply();
    },
    stop() {
      gone = true;
      resize.disconnect();
      if (plot && lib) lib.purge(plot);
    },
  };
}
