// Data shared by the views: the form, the values being edited and the last study.

export const state = {
  form: null, // GET /api/form
  draft: null, // ProjectInput being edited
  study: null, // last study JSON
  steps: new Map(), // step id -> CalcStep of the study
};

const listeners = new Set();
export const onStudy = (listener) => listeners.add(listener);

export function setStudy(study) {
  state.study = study;
  state.steps = new Map(study.trace.map((s) => [s.id, s]));
  listeners.forEach((listener) => listener(study));
}

/** Validation made after the study: the sidebar shows its result. */
export function setValidation(validation) {
  state.study.validation = validation;
  listeners.forEach((listener) => listener(state.study));
}

export const moduleOf = (stepId) => stepId.split(".", 1)[0];
/** M8 and LOOP have steps too: the module list of the study gives the French names. */
export const moduleName = (id) => state.study.modules.find((m) => m.id === id)?.name ?? "Boucle de dimensionnement";
