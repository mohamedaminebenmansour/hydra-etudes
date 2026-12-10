// Third-party libraries: pinned versions, loaded from the CDN the first time they are needed.
// Three.js is pinned in the import map of index.html (its add-ons import "three" by name) and shipped in
// studio/vendor/ (MIT, plan phase 7), so the 3D works without Internet.

const CDN = "https://cdn.jsdelivr.net/npm";
const KATEX = `${CDN}/katex@0.16.22/dist`;
const PLOTLY = `${CDN}/plotly.js-dist-min@3.1.0/plotly.min.js`;

/** Run `load` once; a failed download may be tried again. */
function once(load) {
  let promise = null;
  return () => (promise ??= load().catch((error) => {
    promise = null;
    throw error;
  }));
}

/** Add an element to <head> and wait until its file is loaded. */
function append(tag, attributes) {
  return new Promise((resolve, reject) => {
    const element = Object.assign(document.createElement(tag), attributes);
    element.onload = resolve;
    element.onerror = () => {
      element.remove();
      reject(new Error(`Chargement impossible : ${attributes.src ?? attributes.href}`));
    };
    document.head.append(element);
  });
}

export const loadKatex = once(async () => {
  const [module] = await Promise.all([
    import(`${KATEX}/katex.mjs`),
    append("link", { rel: "stylesheet", crossOrigin: "anonymous", href: `${KATEX}/katex.min.css` }),
  ]);
  return module.default;
});

/** Charts of the module views (Hydraulique, EPANET, ...). */
export const loadPlotly = once(async () => {
  await append("script", { crossOrigin: "anonymous", src: PLOTLY });
  return window.Plotly;
});

export const loadThree = once(async () => {
  const [THREE, controls, labels] = await Promise.all([
    import("three"),
    import("three/addons/controls/OrbitControls.js"),
    import("three/addons/renderers/CSS2DRenderer.js"),
  ]);
  return { THREE, ...controls, ...labels };
});
