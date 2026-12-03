// Time controls shared by the simulations: play / pause, speed, time slider.

import { html, number, reducedMotion } from "../format.js";

const MAX_FRAME_S = 0.1; // a hidden tab gives no frames: the simulation must not jump on return

/**
 * Controls in `box` for a simulation of `max` units of time ("h" or "s"), `rate` units per real second.
 * `draw(t, playing)` is called at every frame with the time in this unit; `step` = one slider position.
 * With prefers-reduced-motion there is only the slider.
 * Returns {set(t), stop()}.
 */
export function mountPlayer(box, { max, start, rate, unit = "h", step = 1, speeds = [1], label, text, draw }) {
  const still = reducedMotion();
  let t = start;
  let speed = speeds[0];
  let frame = 0;
  let last = 0;
  const length = (s) => `${number(max / (rate * s))} s`;
  box.innerHTML = html`
    ${still ? "" : html`<button type="button" class="primary play"></button>`}
    ${still || speeds.length < 2 ? "" : html`
      <fieldset class="segmented"><legend class="visually-hidden">Vitesse de l'animation</legend>
        ${speeds.map((s) => html`<label><input type="radio" name="speed" value="${s}" ${s === speed ? "checked" : ""}>
          <span>${number(s)}×</span></label>`)}</fieldset>`}
    <input type="range" min="0" max="${max}" step="${step}" aria-label="${label}">
    <output class="mono"></output>
    <p class="hint ratio"></p>`;
  const play = box.querySelector(".play");
  const slider = box.querySelector("input[type=range]");
  const output = box.querySelector("output");
  const ratio = box.querySelector(".ratio");

  const showRatio = () => {
    ratio.textContent = still ? "Animation désactivée par les réglages de votre système."
      : `${max} ${unit} en ${length(speed)}`;
  };
  let shown = null;
  const paint = () => {
    const at = Math.floor(t / step + 1e-9) * step;
    if (at !== shown) {
      shown = at;
      slider.value = at;
      slider.setAttribute("aria-valuetext", text(at));
      output.textContent = text(at);
    }
    draw(t, frame !== 0);
  };
  const setPlaying = (on) => {
    cancelAnimationFrame(frame);
    last = 0;
    frame = on ? requestAnimationFrame(tick) : 0;
    if (play) play.textContent = on ? "Pause" : "Lecture";
    paint();
  };
  function tick(now) {
    if (last) t = Math.min(t + Math.min((now - last) / 1e3, MAX_FRAME_S) * rate * speed, max);
    last = now;
    if (t >= max) return setPlaying(false);
    frame = requestAnimationFrame(tick);
    return paint();
  }

  play?.addEventListener("click", () => {
    if (!frame && t >= max) t = 0;
    setPlaying(!frame);
  });
  box.querySelector(".segmented")?.addEventListener("change", (event) => {
    speed = Number(event.target.value);
    showRatio();
  });
  slider.addEventListener("input", () => {
    t = Number(slider.value);
    setPlaying(false);
  });
  showRatio();
  setPlaying(false);
  return {
    set(time) {
      t = time;
      setPlaying(false);
    },
    stop: () => cancelAnimationFrame(frame),
  };
}

/** Transition between two states: draw(k) with k from 0 to 1 (ease-out), or only draw(1) without motion.
 *  Returns a function that stops it. */
export function tween(draw, ms = 400) {
  if (reducedMotion()) {
    draw(1);
    return () => {};
  }
  let frame = 0;
  let start = null;
  const tick = (now) => {
    start ??= now;
    const u = Math.min((now - start) / ms, 1);
    draw(1 - (1 - u) ** 3);
    if (u < 1) frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(frame);
}

/** Function mix(k): every number of `from` moves to the one of `to` (same keys, arrays allowed). */
export const between = (from, to) => (k) =>
  Object.fromEntries(Object.entries(to).map(([key, end]) => {
    const start = from[key];
    const at = (a, b) => a + (b - a) * k;
    return [key, Array.isArray(end) ? end.map((b, i) => at(start[i], b)) : at(start, end)];
  }));
