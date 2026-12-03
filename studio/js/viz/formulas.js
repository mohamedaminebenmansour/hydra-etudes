// Engine formulas ("V = pi * D^2 / 4 * Hw") -> LaTeX -> KaTeX.
// A text that is not a formula ("converged after 2 iterations") is shown as it is.

import { loadKatex } from "../libs.js";

const GREEK = new Set(["alpha", "beta", "gamma", "delta", "eta", "nu", "sigma", "tau", "theta", "xi",
  "rho", "phi", "mu", "pi", "omega"]);
const KNOWN_FUNCTIONS = { min: "\\min", max: "\\max", tanh: "\\tanh", cosh: "\\cosh", sinh: "\\sinh",
  log10: "\\log_{10}" };
const RELATIONS = { "=": "=", "<=": "\\le", ">=": "\\ge", "≤": "\\le", "≥": "\\ge" };
const TOKEN = /\s*(sum over dz of\b|over r\b|\d+(?:\.\d+)?|[A-Za-z][A-Za-z0-9_]*|<=|>=|[≤≥=+\-*×/^(),|])/y;

const word = (s) => `\\mathrm{${s}}`;

/** Symbol with subscripts: "sigma_s_lim" -> \sigma_{s,lim}, "Hw" -> H_{w}. */
export function symbolTex(name) {
  const [head, ...rest] = name.split("_");
  const subs = rest.filter(Boolean);
  let base;
  if (head === "eps") base = "\\varepsilon";
  else if (GREEK.has(head)) base = `\\${head}`;
  else if (/^d[VHT]$/.test(head)) base = `\\Delta ${head[1]}`;
  else if (head === "dz") base = word("d") + "z";
  else if (head.length === 1) base = head;
  else if (/^[A-Z]{2,}$/.test(head) || /^[a-z]{4,}$/.test(head)) base = word(head);
  else {
    base = head[0];
    subs.unshift(head.slice(1));
  }
  return subs.length ? `${base}_{${subs.map(word).join(",")}}` : base;
}

class Parser {
  constructor(text) {
    this.tokens = [];
    TOKEN.lastIndex = 0;
    const source = text.trim();
    while (TOKEN.lastIndex < source.length) {
      const m = TOKEN.exec(source);
      if (!m) throw new SyntaxError("not a formula");
      this.tokens.push(m[1]);
    }
    this.i = 0;
  }

  get next() { return this.tokens[this.i]; }

  take(token) {
    if (this.next !== token) return false;
    this.i += 1;
    return true;
  }

  expect(token) {
    if (!this.take(token)) throw new SyntaxError(`${token} expected`);
  }

  parse() {
    let tex = this.relation();
    if (this.take("over r")) tex += "\\ \\text{sur}\\ r";
    if (this.i < this.tokens.length) throw new SyntaxError("unexpected end");
    return tex;
  }

  relation() {
    let tex = this.sum().tex;
    while (this.next in RELATIONS) tex += ` ${RELATIONS[this.tokens[this.i++]]} ${this.sum().tex}`;
    return tex;
  }

  sum() {
    let out = this.product();
    while (this.next === "+" || this.next === "-") {
      const op = this.tokens[this.i++];
      out = { tex: `${out.tex} ${op} ${this.product().tex}` };
    }
    return out;
  }

  // `bare` = content of a pair of brackets that a fraction or an exponent makes useless
  product() {
    if (this.take("sum over dz of")) return { tex: `\\sum_{${symbolTex("dz")}} ${this.product().tex}` };
    let left = this.power();
    for (;;) {
      if (this.take("/")) {
        const right = this.power();
        left = { tex: `\\dfrac{${left.bare ?? left.tex}}{${right.bare ?? right.tex}}` };
      } else if (this.next === "*" || this.next === "×") {
        const op = this.tokens[this.i++] === "*" ? "\\cdot" : "\\times";
        left = { tex: `${left.tex} ${op} ${this.power().tex}` };
      } else return left;
    }
  }

  power() {
    const base = this.atom();
    if (!this.take("^")) return base;
    const exponent = this.atom();
    const tex = base.call ? `\\left(${base.tex}\\right)` : base.tex;
    return { tex: `{${tex}}^{${(exponent.bare ?? exponent.tex).replaceAll("\\dfrac", "\\frac")}}` };
  }

  atom() {
    const token = this.next;
    if (token === undefined) throw new SyntaxError("unexpected end");
    this.i += 1;
    if (token === "-") return { tex: `-${this.power().tex}` };
    if (token === "(") {
      const bare = this.sum().tex;
      this.expect(")");
      return { tex: `\\left(${bare}\\right)`, bare };
    }
    if (token === "|") {
      const inside = this.sum().tex;
      this.expect("|");
      return { tex: `\\left|${inside}\\right|` };
    }
    if (/^\d/.test(token)) {
      const tex = token.replace(".", "{,}");
      // "1.96(T_empty)": a value substituted for the name of a function
      return this.next === "(" ? { tex: `${tex}\\,${this.atom().tex}` } : { tex };
    }
    if (!/^[A-Za-z]/.test(token) || token === "over r") throw new SyntaxError(`unexpected ${token}`);
    return this.next === "(" ? this.call(token) : { tex: symbolTex(token) };
  }

  call(name) {
    this.expect("(");
    const args = [];
    do args.push(this.relation()); while (this.take(","));
    this.expect(")");
    if (name === "sqrt") return { tex: `\\sqrt{${args[0]}}` };
    if (name === "abs") return { tex: `\\left|${args[0]}\\right|` };
    // long lists may wrap: KaTeX never breaks a line inside \left( \right)
    const [open, close, comma] = args.length > 4 ? ["(", ")", ";\\allowbreak "] : ["\\left(", "\\right)", "\\,;\\, "];
    const f = KNOWN_FUNCTIONS[name] ?? symbolTex(name);
    return { tex: `${f}${open}${args.join(comma)}${close}`, call: true };
  }
}

/** LaTeX of an engine formula, or null when the text is not a formula. */
export function toTex(text) {
  try {
    return new Parser(text).parse();
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

/** Draw `tex` in `element`; the plain text stays visible without KaTeX (no network). */
async function draw(element, tex, plain) {
  element.textContent = plain;
  if (tex === null) return;
  const katex = await loadKatex().catch(() => null);
  if (katex) katex.render(`\\displaystyle ${tex}`, element, { throwOnError: false });
}

/** Render every [data-formula] and [data-symbol] element of `root`. */
export function renderFormulas(root) {
  const jobs = [];
  for (const e of root.querySelectorAll("[data-formula]")) jobs.push(draw(e, toTex(e.dataset.formula), e.dataset.formula));
  for (const e of root.querySelectorAll("[data-symbol]")) jobs.push(draw(e, toTex(e.dataset.symbol), e.dataset.symbol));
  return Promise.all(jobs);
}
