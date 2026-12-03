// Drawings in SVG with HTML labels on top, so that every number stays a real button.
// Heights are drawn to scale from the values of the study; nothing is calculated here.

import { html, number } from "../format.js";
import { value } from "../views/parts.js";

/** SVG of w x h units; labels = [{x, y, side, body, element}] placed in the same units.
 *  side = where the text goes from its point: right, left, middle, turned (along a vertical line). */
export const figure = (w, h, className, title, shapes, labels) => html`
  <div class="diagram ${className}" style="aspect-ratio: ${w} / ${h}">
    <svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${title}">${shapes}</svg>
    ${labels.map((l) => html`<p class="tag ${l.side ?? "right"}" ${l.element ? html`data-element="${l.element}"` : ""}
      style="left: ${(100 * l.x) / w}%; top: ${(100 * l.y) / h}%">${l.body}</p>`)}
  </div>`;

/** Move labels (sorted from top to bottom) apart by at least `gap`; keeps the true height in `at`. */
export function spread(labels, gap) {
  const out = labels.map((l) => ({ ...l, at: l.y })).sort((a, b) => a.y - b.y);
  for (let i = out.length - 2; i >= 0; i -= 1) out[i].y = Math.min(out[i].y, out[i + 1].y - gap);
  return out;
}

/** Tank of the hourly balance. Returns {draw(balance, supply, consumption)} (all in %). */
export function mountBalanceTank(box, h) {
  const [w, height, left, right, top, bottom] = [320, 330, 84, 200, 36, 292];
  const scale = (bottom - top) / Math.max(h.V_given_m3, h.V_total_m3);
  const y = (volume) => bottom - volume * scale;
  const [yFire, yTotal, yGiven] = [h.V_fire_m3, h.V_total_m3, h.V_given_m3].map(y);
  const bracket = (y0, y1) => html`<path class="thin" d="M${right + 6} ${y0}h6V${y1}h-6"/>`;
  const labels = spread([
    { y: yGiven, body: html`Adopté ${value(`${number(h.V_given_m3, 1)} m³`, "M1.CAP.check_volume", "Volume adopté", "V_given")}` },
    { y: (yTotal + yFire) / 2, body: html`Régulation<br>${value(`${number(h.V_reg_m3, 1)} m³`, "M1.CAP.V_reg", "Volume de régulation")}` },
    ...(h.V_fire_m3 ? [{ y: (yFire + bottom) / 2,
      body: html`Incendie<br>${value(`${number(h.V_fire_m3, 1)} m³`, "M1.CAP.V_total", "Réserve incendie", "V_fire")}` }] : []),
  ], 40).map((l) => ({ ...l, x: right + 18 }));
  box.innerHTML = figure(w, height, "balance-tank", "Cuve qui se remplit et se vide selon le bilan horaire", html`
    <rect class="water moving" x="${left}" width="${right - left}" y="${y(h.V_total_m3)}" height="${bottom - yTotal}"/>
    <rect class="fire" x="${left}" width="${right - left}" y="${yFire}" height="${bottom - yFire}"/>
    <line class="dashed" x1="${left}" x2="${right}" y1="${yFire}" y2="${yFire}"/>
    <line class="dashed" x1="${left}" x2="${right}" y1="${yTotal}" y2="${yTotal}"/>
    <path class="concrete-line" d="M${left} ${yGiven}V${bottom}H${right}V${yGiven}"/>
    ${bracket(yTotal, yFire - 1)}${h.V_fire_m3 ? bracket(yFire + 1, bottom) : ""}
    <path class="flow supply" d="M20 ${top - 14}H${left + 24}V${top + 4}"/>
    <path class="flow consumption" d="M${left} ${bottom - 12}H20"/>`,
  [...labels, { x: 14, y: top + 10, body: "Apport" }, { x: 14, y: bottom - 42, body: "Conso." }]);

  const water = box.querySelector(".moving");
  const [supply, consumption] = box.querySelectorAll(".flow");
  const range = h.dV_plus_pct + h.dV_minus_pct; // the regulation part is empty at the largest deficit
  const largest = Math.max(...h.hourly_table.flatMap((r) => [r.supply_pct, r.consumption_pct]));
  return {
    draw(balance, supplyPct, consumptionPct) {
      const level = range ? yFire + ((yTotal - yFire) * (balance + h.dV_minus_pct)) / range : yFire;
      water.setAttribute("y", level);
      water.setAttribute("height", Math.max(bottom - level, 0));
      supply.style.strokeWidth = (14 * supplyPct) / largest;
      consumption.style.strokeWidth = (14 * consumptionPct) / largest;
    },
  };
}

/** Vertical section: ground, tank levels, and the pressure needed by the critical user. */
export function levelsDiagram(h, steps) {
  const l = h.levels;
  const { CTN_crit: user, dH } = steps.get("M1.LEV.Cr").inputs;
  const ground = steps.get("M1.LEV.Hs").inputs.CTN_tank;
  const [w, height, top, bottom] = [600, 400, 40, 360];
  const low = Math.min(ground, user);
  const y = (z) => bottom - ((z - low) * (bottom - top)) / (l.CTP_m - low);
  const [yG, yU, yP, yR, yF, yT] = [ground, user, user + l.Pmin_m, l.Cr_m, l.C_fire_m, l.CTP_m].map(y);
  const [x0, x1, xu] = [212, 302, 446]; // tank, then user
  const level = (z, text, step, input) => ({ y: y(z), body: html`${text} ${value(`${number(z, 2)} m`, step, text, input)}` });
  const tags = spread([
    level(l.CTP_m, "Trop-plein", "M1.LEV.CTP"),
    level(l.C_fire_m, "Réserve incendie", "M1.LEV.C_fire"),
    level(l.Cr_m, "Radier", "M1.LEV.Cr"),
    level(ground, "TN château", "M1.LEV.Hs", "CTN_tank"),
  ], 24);
  const arrow = (x, from, to, name, order) => {
    const head = Math.min(10, Math.abs(from - to) / 2);
    return html`<g class="arrow ${name}" style="--order: ${order}">
      <path d="M${x} ${from}V${to + head}"/><path class="head" d="M${x - 6} ${to + head}h12L${x} ${to}z"/></g>`;
  };
  const middle = (a, b) => (a + b) / 2;
  return figure(w, height, "levels", `Coupe des niveaux : terrain ${number(ground, 2)} m, radier ${number(l.Cr_m, 2)} m,
    trop-plein ${number(l.CTP_m, 2)} m, usager critique ${number(user, 2)} m`, html`
    <path class="ground" d="M180 ${yG}H340L${xu - 40} ${yU}H${w - 10}V${height}H180z"/>
    <path class="shaft" d="M${x0 + 24} ${yG}V${yR}H${x1 - 24}V${yG}"/>
    <rect class="water" x="${x0}" y="${yT}" width="${x1 - x0}" height="${yR - yT}"/>
    <rect class="fire" x="${x0}" y="${yF}" width="${x1 - x0}" height="${yR - yF}"/>
    <path class="concrete-line" d="M${x0} ${yT - 8}V${yR}H${x1}V${yT - 8}"/>
    <path class="dashed" d="M${x1} ${yR}H${xu + 50}"/>
    ${tags.map((t) => html`<path class="thin" d="M176 ${t.y}L190 ${t.at}H${t.at === yG ? x0 + 24 : x0}"/>`)}
    ${arrow(x1 + 24, yG, yR, "height", 2)}
    <path class="house" d="M${xu + 10} ${yU}v-16l14 -10l14 10v16z"/>
    ${arrow(xu, yU, yP, "pressure", 0)}${arrow(xu, yP, yR, "loss", 1)}`, [
    ...tags.map((t) => ({ ...t, x: 172, side: "left" })),
    { x: x1 + 36, y: middle(yG, yR), body: html`Hauteur<br>${value(`${number(l.Hs_m, 2)} m`, "M1.LEV.Hs", "Hauteur du radier au-dessus du terrain")}` },
    { x: xu + 14, y: middle(yP, yR), body: html`Pertes de charge<br>${value(`${number(dH, 2)} m`, "M1.LEV.Cr", "Pertes de charge", "dH")}` },
    { x: xu + 14, y: middle(yU - 26, yP), body: html`Pression requise<br>${value(`${number(l.Pmin_m, 2)} mCE`, "M1.LEV.Pmin", "Pression requise")}` },
    { x: xu - 30, y: Math.min(yU + 18, height - 12), body: html`Usager critique ${value(`${number(user, 2)} m`, "M1.LEV.Cr", "Cote de l'usager critique", "CTN_crit")}` },
  ]);
}
