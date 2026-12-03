// Display only: HTML escaping, French numbers, units. No engineering here.

class Html extends String {}

const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const part = (value) => {
  if (Array.isArray(value)) return value.map(part).join("");
  return value instanceof Html ? String(value) : escape(value);
};

/** Tagged template: every inserted value is escaped, except other html`` parts. */
export const html = (strings, ...values) =>
  new Html(strings.reduce((out, s, i) => out + part(values[i - 1]) + s));

const UNIT_LABELS = { "-": "", m2: "m²", "m2/m": "m²/m", m3: "m³", "m3/day": "m³/j", "m3/h": "m³/h",
  "m3/s": "m³/s", m4: "m⁴", "m/s2": "m/s²", inhab: "hab.", kNm: "kN·m", "kNm/m": "kN·m/m" };

/** French number: at most 4 significant digits, whole above 1000. */
export function number(x, decimals = null) {
  if (typeof x !== "number") return typeof x === "boolean" ? (x ? "oui" : "non") : String(x ?? "–");
  if (decimals !== null) {
    return x.toLocaleString("fr-FR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }
  const options = Math.abs(x) >= 1000 ? { maximumFractionDigits: 0 } : { maximumSignificantDigits: 4 };
  return (x === 0 ? 0 : x).toLocaleString("fr-FR", options);
}

/** Unit and factor used on screen: steel areas in cm², very small lengths in mm. */
export function displayUnit(unit, ...values) {
  const small = (x) => typeof x === "number" && Math.abs(x) < 0.1;
  const steel = (x) => typeof x === "number" && Math.abs(x) < 0.05;
  if ((unit === "m2" || unit === "m2/m") && values.every(steel)) return [unit.replace("m2", "cm²"), 1e4];
  if (unit === "m" && values.every(small) && values.some((x) => x !== 0)) return ["mm", 1e3];
  return [UNIT_LABELS[unit] ?? unit, 1];
}

/** Number already converted to the unit `label`; steel areas always have 2 decimals. */
export const numberIn = (x, label) => number(x, typeof x === "number" && label.startsWith("cm²") ? 2 : null);

/** "5,25 cm²/m" for (0.000525, "m2/m"). */
export function quantity(value, unit) {
  if (typeof value !== "number") return number(value);
  const [label, k] = displayUnit(unit, value);
  return `${numberIn(value * k, label)} ${label}`.trim();
}

/** Duration in ms or s, as measured by the engine. */
export const duration = (ms) =>
  ms === null || ms === undefined ? "–" : ms < 1000 ? `${number(Math.round(ms))} ms` : `${number(ms / 1000, 2)} s`;

export const criterion = (text) => text.replaceAll("<=", "≤").replaceAll(">=", "≥").replaceAll("*", "×");

export const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Status shown with a text, never with the colour alone. */
export const STATUS = {
  ok: "Conforme",
  error: "Non conforme",
  warning: "À vérifier",
  not_implemented: "Non disponible",
  pending: "En attente",
  running: "En cours",
};

export const badge = (ok) =>
  html`<span class="badge ${ok ? "ok" : "error"}">${ok ? "✔ Conforme" : "✘ Non conforme"}</span>`;
