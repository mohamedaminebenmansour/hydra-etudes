// Data shared by the views: the form, the values being edited and the last study.

export const state = {
  form: null, // GET /api/form
  draft: null, // ProjectInput being edited
  study: null, // last study JSON
  network: null, // profile shown by the section Réseau
  steps: new Map(), // step id -> CalcStep of the study and of the profile (ids M10.*)
};

const listeners = new Set();
const indexSteps = () => {
  state.steps = new Map([...(state.study?.trace ?? []), ...(state.network?.steps ?? [])].map((s) => [s.id, s]));
};
export const onStudy = (listener) => listeners.add(listener);

export function setStudy(study) {
  state.study = study;
  indexSteps();
  listeners.forEach((listener) => listener(study));
}

/** Another profile of the section Réseau: the steps of the former one are gone. */
export function setNetwork(profile) {
  state.network = profile;
  indexSteps();
  listeners.forEach((listener) => listener(state.study));
}

/** Validation made after the study: the sidebar shows its result. */
export function setValidation(validation) {
  state.study.validation = validation;
  listeners.forEach((listener) => listener(state.study));
}

export const moduleOf = (stepId) => stepId.split(".", 1)[0];
/** M8 and LOOP have steps too: the module list of the study gives the French names. */
export const moduleName = (id) => (id === "M10" ? "Réseau"
  : state.study.modules.find((m) => m.id === id)?.name ?? "Boucle de dimensionnement");
