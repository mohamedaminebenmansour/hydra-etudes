// Réseau, carte: real route when the profile comes from a plan with coordinates (DXF import), drawn offline; its
// background is asked only by a click (viz/routemap.js). The PDF drawings give no position: the view then shows the
// project area, what is missing, and the pipe as a line without geography.

import { html, number } from "../format.js";
import { symbol } from "../viz/longprofile.js";
import { routeMap } from "../viz/routemap.js";
import { legend, net, profileView } from "./netparts.js";

const W = 1000; // drawing units; the pipe is drawn as an S: no length or angle of it is real
const ROWS = [70, 190, 310];
const [A, B] = [110, 890];

/** Points of the S, regularly spaced, and the position of a share 0..1 of the length. */
function path() {
  const out = [];
  ROWS.forEach((y, r) => {
    for (let k = 0; k <= 40; k += 1) out.push([r % 2 ? B - ((B - A) * k) / 40 : A + ((B - A) * k) / 40, y]);
    if (r < ROWS.length - 1) {
      for (let k = 1; k < 12; k += 1) {
        const a = (Math.PI * k) / 12 - Math.PI / 2;
        const h = (ROWS[r + 1] - y) / 2;
        out.push([(r % 2 ? A : B) + (r % 2 ? -1 : 1) * h * Math.cos(a), y + h + h * Math.sin(a)]);
      }
    }
  });
  const at = [0];
  for (let i = 1; i < out.length; i += 1) at.push(at[i - 1] + Math.hypot(out[i][0] - out[i - 1][0], out[i][1] - out[i - 1][1]));
  return (share) => {
    const goal = share * at.at(-1);
    const i = Math.min(Math.max(at.findIndex((s) => s >= goal), 1), out.length - 1);
    const k = (goal - at[i - 1]) / (at[i] - at[i - 1]);
    return [0, 1].map((c) => out[i - 1][c] + (out[i][c] - out[i - 1][c]) * k);
  };
}

/** Stretches of the same pressure class: the worst of the two points of each interval. */
function pressureRuns(d) {
  const { pk } = d.points;
  const order = "nlo";
  const worst = (i) => [d.levels.classes[i], d.levels.classes[i + 1]].sort((a, b) => order.indexOf(a) - order.indexOf(b))[0];
  const runs = [];
  for (let i = 0; i + 1 < pk.length; i += 1) {
    const letter = worst(i);
    if (runs.at(-1)?.letter !== letter) runs.push({ letter, from: pk[i] });
    runs.at(-1).to = pk[i + 1];
  }
  return runs;
}

/** Ends of the pipe and structures between them. */
const placesOf = (d) => {
  const { pk } = d.points;
  return [{ x: pk[0], name: d.labels.start }, ...d.structures.filter((s) => s.pk_m < pk.at(-1) - 10 && s.pk_m > pk[0] + 10).map((s) => ({ x: s.pk_m, name: s.name })),
    { x: pk.at(-1), name: d.labels.end }];
};

const LEGEND = [["c-o", "Pression dynamique suffisante"], ["c-l", "Trop faible"], ["c-n", "Dépression"],
  ["a-pair", "Ventouse (flèche vers le haut) ou vidange (vers le bas) proposée"]];

function schema(d) {
  const { pk } = d.points;
  const where = path();
  const at = (x) => where((x - pk[0]) / (pk.at(-1) - pk[0]));
  const draw = ({ letter, from, to }) => {
    const n = Math.max(2, Math.ceil((200 * (to - from)) / (pk.at(-1) - pk[0])));
    const d2 = Array.from({ length: n + 1 }, (_, k) => at(from + ((to - from) * k) / n)).map(([x, y], k) => `${k ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");
    return html`<path class="route c-${letter}" d="${d2}"/>`;
  };
  const items = d.equipment.rows.filter((r) => r.key);
  return html`<svg class="route-schema" viewBox="0 0 ${W} 380" role="img" aria-label="Schéma de la conduite, sans position réelle">
    ${pressureRuns(d).map(draw)}
    ${items.map((r) => {
      const [x, y] = at(r.pk_m);
      return html`<g><title>${r.label} proposée, PK ${number(r.pk_m, 0)}</title>${symbol(r.type, x, y + (r.type === "ventouse" ? -12 : 12))}</g>`;
    })}
    ${placesOf(d).map((s) => {
      const [x, y] = at(s.x);
      return html`<circle class="node" cx="${x}" cy="${y}" r="6"/><text class="place-name" x="${x}" y="${y + 34}" text-anchor="middle">${s.name}</text>
        <text class="pk" x="${x}" y="${y + 50}">PK ${number(s.x, 0)}</text>`;
    })}</svg>`;
}

export const { mount } = profileView({
  lead: "Le tracé en plan, coloré selon la pression. Il faut un plan DXF : les plans PDF donnent les distances et les altitudes, pas la position.",
  draw(box, d) {
    const t = net.index.map;
    if (d.map) {
      box.innerHTML = html`
        <section class="card" aria-labelledby="map-title"><h2 id="map-title">Tracé en plan</h2>
          <p class="hint">EPSG:${d.map.epsg}, ${d.map.system}. ${d.map.accuracy_m ? t.accuracy.replace("{m}", number(d.map.accuracy_m)) : ""}</p>
          ${d.map.assumed ? html`<p class="net-demo"><span class="badge warning">À CONFIRMER</span> ${t.assumed}</p>` : ""}
          <div class="route-box"></div>
          ${legend(d.map.route[0][0] < d.points.pk[0] || d.map.route.at(-1)[0] > d.points.pk.at(-1) ? [...LEGEND, ["c-x", "Tracé sans altitudes : non calculé"]] : LEGEND)}
        </section>`;
      return routeMap(box.querySelector(".route-box"), { map: d.map, base: t.basemap, runs: pressureRuns(d), places: placesOf(d),
        items: d.equipment.rows.filter((r) => r.key), label: `Tracé en plan de la conduite ${d.labels.plan}, nord en haut` });
    }
    box.innerHTML = html`
      <div class="map-waiting card">
        <div><p class="label">Zone du projet</p><p class="map-area">${d.demo ? t.demo_area : t.area}</p></div>
        <div><p><strong>${t.missing}</strong></p><p>${t.text}</p><p class="hint">${t.systems}</p>
          <p>${t.how} <code>${t.command}</code></p></div>
      </div>
      <section class="card net-gap" aria-labelledby="schema-title"><h2 id="schema-title">Schéma de la conduite, sans échelle géographique</h2>
        <p class="hint">Les distances entre les ouvrages sont proportionnelles au PK. La forme, l'orientation et la position ne sont pas celles du terrain.</p>
        ${schema(d)}
        ${legend(LEGEND)}
      </section>`;
    return null;
  },
});
