// Data shared by the views: the form, the values being edited and the last study.

export const state = {
  form: null, // GET /api/form
  draft: null, // ProjectInput being edited
  study: null, // last study JSON
  network: null, // profile shown by the section Réseau
  etude: null, // network of the AEP study shown (GET /api/etude/<name>/network)
  etudeCase: null, // case of that network on screen (static | dynamic), kept from one visit to the next
  etudeStudy: null, // whole AEP study (GET /api/etude/<name>/study): demand, reservoir, pumping, ..., comparison
  etudeReservoirCase: null, // case of the reservoir on screen, kept from one visit to the next
  steps: new Map(), // step id -> CalcStep of the study, of the profile (ids M10.*) and of the AEP study (M11.*)
};

const listeners = new Set();
const indexSteps = () => {
  state.steps = new Map([...(state.study?.trace ?? []), ...(state.network?.steps ?? []),
    ...Object.values(state.etude?.steps ?? {}), ...Object.values(state.etudeStudy?.steps ?? {})].map((s) => [s.id, s]));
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

/** Network of an AEP study (section Étude): its steps join the others. */
export function setEtude(etude) {
  state.etude = etude;
  indexSteps();
  listeners.forEach((listener) => listener(state.study));
}

/** Whole AEP study (sections Besoins … Comparaison): its steps join the others (same ids as the network for M11.NET.*). */
export function setEtudeStudy(study) {
  state.etudeStudy = study;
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
export const moduleName = (id) => (id === "M10" ? "Réseau" : id === "M11" ? state.etude?.meta.labels.module ?? state.etudeStudy?.meta.module ?? id
  : state.study.modules.find((m) => m.id === id)?.name ?? "Boucle de dimensionnement");
