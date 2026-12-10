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
  reservoir: null, // new reservoir study (GET /api/reservoir/<name>/study): results, steps of the chosen variant
  reservoirName: null, // folder of that study chosen in the views (several runs may exist)
  reservoirOn: false, // a view of the group « Nouveau réservoir » is open: its steps win over the tank demo (same M1-M6 ids)
  cuve: null, // rectangular tank demo of the reservoir plan (GET /api/cuve-rect/demo): scene + steps M12.RECT / CHAMBER / LEAK / ACCESS
  steps: new Map(), // step id -> CalcStep of the study, of the profile (ids M10.*) and of the AEP study (M11.*)
};

const listeners = new Set();
const indexSteps = () => {
  state.steps = new Map([...(state.study?.trace ?? []), ...(state.network?.steps ?? []),
    ...Object.values(state.etude?.steps ?? {}), ...Object.values(state.etudeStudy?.steps ?? {}),
    ...(state.reservoirOn ? Object.values(state.reservoir?.steps ?? {}) : []),
    ...Object.values(state.cuve?.steps ?? {})].map((s) => [s.id, s]));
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

/** New reservoir study (group « Nouveau réservoir »): its steps join the others while one of its views is open. */
export function setReservoir(study) {
  state.reservoir = study;
  indexSteps();
  listeners.forEach((listener) => listener(state.study));
}

/** Rectangular tank demo (view « Cuve rectangulaire 3D »): its steps join the others (ids M12.RECT, M12.CHAMBER, ...). */
export function setCuve(study) {
  state.cuve = study;
  indexSteps();
  listeners.forEach((listener) => listener(state.study));
}

/** Called by the router: the steps of the new reservoir are the ones opened only on its own views (the tank demo
 *  uses the same ids M1-M6 for another tank). */
export function setReservoirScope(on) {
  if (state.reservoirOn === on) return;
  state.reservoirOn = on;
  indexSteps();
}

/** Validation made after the study: the sidebar shows its result. */
export function setValidation(validation) {
  state.study.validation = validation;
  listeners.forEach((listener) => listener(state.study));
}

export const moduleOf = (stepId) => stepId.split(".", 1)[0];
/** M8 and LOOP have steps too: the module list of the study gives the French names. */
export const moduleName = (id) => (state.reservoirOn && state.reservoir ? state.reservoir.meta.modules[id] ?? id
  : id === "M10" ? "Réseau" : id === "M11" ? state.etude?.meta.labels.module ?? state.etudeStudy?.meta.module ?? id
  : state.study?.modules.find((m) => m.id === id)?.name ?? "Boucle de dimensionnement");
