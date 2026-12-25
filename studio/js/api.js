// Calls to the local engine. An error carries the French messages sent by the server.

export class ApiError extends Error {
  constructor(messages, commands = []) {
    super(messages.join(" "));
    this.messages = messages;
    this.commands = commands; // what to type in a terminal, if that is the answer
  }
}

async function request(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError(["Le moteur de calcul ne répond pas.",
      "Vérifiez que « python -m hydra_etudes studio » est toujours ouvert, puis relancez."]);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    throw new ApiError([data?.detail ?? `Erreur du serveur (${response.status}).`].flat(), data?.commands);
  }
  return data;
}

/** Rectangular tank demo of the reservoir plan (R4-R5): study, 3D scene and steps. */
export const getCuveRect = () => request("/api/cuve-rect/demo");

/** Form: demo values, labels and choices. */
export const getForm = () => request("/api/form");

/** Content of a file of the study, ready to be shown (`preview` link of the file). */
export const getPreview = (url) => request(url);

/** Validation summary and items; the first call may run the validator. */
export const getValidation = () => request("/api/validation");

/** Project described by a text: inputs to confirm. Nothing is calculated. */
export const describe = (text) => request("/api/describe", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text }),
});

/* Réseau -------------------------------------------------------------------------------------- */

const profilePath = (name) => `/api/reseau/profiles/${encodeURIComponent(name)}`;

/** Profiles of this computer, synthesis table, messages when the private data is absent. */
export const getNetwork = () => request("/api/reseau");

/** One calculated profile: points, levels, checks, steps, files. */
export const getNetworkProfile = (name) => request(profilePath(name));

/** Variants calculated by the engine for the sliders (Q, H0, closure time). */
export const getNetworkGrid = (name) => request(`${profilePath(name)}/grid`);

/** Workbook of the accepted and rejected proposals, as a Blob. */
export async function exportDecisions(name, choices) {
  const response = await fetch(`${profilePath(name)}/decisions`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ choices }),
  }).catch(() => null);
  if (response?.ok) return response.blob();
  const data = await response?.json().catch(() => null);
  throw new ApiError([data?.detail ?? "Le fichier n'a pas pu être préparé."].flat());
}

/* Étude AEP ----------------------------------------------------------------------------------- */

/** Network of an AEP study (config etude_aep.yaml `projects`): nodes, pipes, both cases, steps. */
export const getEtudeNetwork = (name) => request(`/api/etude/${encodeURIComponent(name)}/network`);

/** Whole AEP study: every module once + comparison with the real study, steps for the inspector (computed by the
 * server on the first call, then kept until a file of the project changes). */
export const getEtudeStudy = (name) => request(`/api/etude/${encodeURIComponent(name)}/study`);

/** Nodes placed on the map -> nodes_xy.csv of the project (only the nodes sent). Body:
 * {nodes: [{node, lat, lon}], placed_by}. Returns {written, total, file, message}. */
export const saveEtudeNodes = (name, body) => request(`/api/etude/${encodeURIComponent(name)}/nodes_xy`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Optional elevation check of the placed nodes (click « Vérifier les altitudes »): the server reads the DEM
 * (cache, or the DEM API when a key is set). Returns {enabled, ok, message, rows, source, cached, ...}. */
export const checkEtudeElevation = (name) => request(`/api/etude/${encodeURIComponent(name)}/elevation_check`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: "{}",
});

/* Nouveau réservoir -------------------------------------------------------------------------- */

const post = (path, body) => request(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Studies of outputs/nouveau-reservoir-<name>/ on this computer; without any: messages + command. */
export const getReservoirIndex = () => request("/api/reservoir");

/** One study: results.json, steps of the chosen variant, elements of the 3D view, rules texts, files (kept by the
 *  server until a file of its folder changes). */
export const getReservoir = (name) => request(`/api/reservoir/${encodeURIComponent(name)}/study`);

/** State of the background run started by « Relancer » (never started by a GET). */
export const getReservoirRun = () => request("/api/reservoir/run");

/** Explicit click « Relancer » / « Lancer l'étude »: {} = demo input, {base, changes} = proposed change, {project}. */
export const startReservoirRun = (body) => post("/api/reservoir/run", body);

/** Assistant (spec_M12_llm_gratuit): every answer names its provider and model (answered_by). */
export const getAssistantStatus = () => request("/api/assistant/status");
export const getAssistantQuestions = () => request("/api/assistant/questions");
export const postIntake = (body) => post("/api/assistant/intake", body);
export const askAssistant = (study, question) => post("/api/assistant/chat", { study, question });
export const explainStudy = (study, kinds) => post("/api/assistant/explain", { study, kinds });
export const reviewStudy = (study) => post("/api/assistant/review", { study });

/** Full study JSON for the given ProjectInput. */
export const runStudy = (project) => request("/api/study", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(project),
});

/* Réseau depuis la carte (spec_M13 §2, §9) --------------------------------------------------- */

/** GET of the group: /api/carte, /api/carte/checks, /api/carte/calc, /api/carte/design ... (the server calculates
 *  on the first request and keeps the result until the project changes). */
export const carteGet = (path = "") => request(`/api/carte${path}`);

/** Explicit action of the user (edit, undo, fix, elevations, outputs, assistant): JSON POST only. */
export const cartePost = (path, body = {}) => post(`/api/carte${path}`, body);

/* Profil en long (spec_M14 §3, §7) ------------------------------------------------------------ */

/** GET of the group: /api/profil (state of the import, job of reading), /api/profil/results/<PL> ... */
export const profilGet = (path = "") => request(`/api/profil${path}`);

/** Explicit action of the user (upload, correction, validation, answer, run, decision, assistant): JSON POST only. */
export const profilPost = (path, body = {}) => post(`/api/profil${path}`, body);

/* Projets (workflow, plan phases 1-2) ----------------------------------------------------------- */

const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const projetPath = (pid) => `/api/projets/${encodeURIComponent(pid)}`;

/** Steps, identity form, ouvrage kinds and origin words (config/workflow.yaml, projects.yaml). */
export const getWorkflow = () => request("/api/workflow");
/** Projects of this computer, examples, profiles. */
export const listProjets = () => request("/api/projets");
export const createProjet = (body) => request("/api/projets", json("POST", body));
export const fromExample = (eid) => request(`/api/projets/exemples/${encodeURIComponent(eid)}`, { method: "POST" });
export const importProjet = (blob) => request("/api/projets/import", { method: "POST", body: blob });
/** Project + step statuses + last run of each ouvrage + output files. */
export const getProjetState = (pid) => request(`${projetPath(pid)}/etat`);
export const putIdentity = (pid, fields) => request(projetPath(pid), json("PUT", fields));
export const editValue = (pid, edit) => request(`${projetPath(pid)}/valeurs`, json("POST", edit));
export const addOuvrage = (pid, kind, name, type) => request(`${projetPath(pid)}/ouvrages`, json("POST", { kind, name, type }));
export const uploadInput = (pid, oid, file) => request(
  `${projetPath(pid)}/ouvrages/${encodeURIComponent(oid)}/fichiers?nom=${encodeURIComponent(file.name)}`,
  { method: "POST", body: file });
export const runOuvrage = (pid, oid) => request(`${projetPath(pid)}/ouvrages/${encodeURIComponent(oid)}/calcul`, { method: "POST" });
/** The 12-chapter note of an ouvrage's last run (note.json, same content as the Word file). */
export const getNote = (pid, oid) => request(`${projetPath(pid)}/ouvrages/${encodeURIComponent(oid)}/note`);
export const getScene = (pid, oid) => request(`${projetPath(pid)}/ouvrages/${encodeURIComponent(oid)}/scene`);
export const makeNotePdf = (pid, oid) => request(`${projetPath(pid)}/ouvrages/${encodeURIComponent(oid)}/note/pdf`, { method: "POST" });
/** Files in and out (phase 5): adapters, import of a file, exports, dossier of a mission. */
export const getEchange = () => request("/api/echange");
export const importFichier = (pid, key, file, ouvrageNom) => request(
  `${projetPath(pid)}/importer/${encodeURIComponent(key)}?nom=${encodeURIComponent(file.name)}${ouvrageNom ? `&ouvrage_nom=${encodeURIComponent(ouvrageNom)}` : ""}`,
  { method: "POST", body: file });
export const exporterFichiers = (pid, key, opts = {}) => request(
  `${projetPath(pid)}/exporter/${encodeURIComponent(key)}?${new URLSearchParams(opts)}`, { method: "POST" });
export const construireDossier = (pid, mission) => request(`${projetPath(pid)}/dossier?mission=${encodeURIComponent(mission)}`, { method: "POST" });
/** Payments of the project (marché, attachements, décomptes): docs/spec_paiement.md. */
export const getPaiement = (pid) => request(`${projetPath(pid)}/paiement`);
export const importerMarche = (pid, file, id, remplacer) => request(
  `${projetPath(pid)}/paiement/importer?${new URLSearchParams({ nom: file.name, id, remplacer: remplacer ? "true" : "false" })}`,
  { method: "POST", body: file });
export const verifierClasseur = (pid, file) => request(
  `${projetPath(pid)}/paiement/verifier?nom=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
export const saveAttachement = (pid, att) => request(`${projetPath(pid)}/paiement/attachements`, json("POST", att));
export const deleteAttachement = (pid, n) => request(`${projetPath(pid)}/paiement/attachements/${n}`, { method: "DELETE" });
export const paiementClasseur = (pid, n) => request(`${projetPath(pid)}/paiement/classeur/${n}`, { method: "POST" });
export const paiementDossier = (pid, n) => request(`${projetPath(pid)}/paiement/dossier/${n}`, { method: "POST" });
/** Scénarios « et si… » (docs/spec_simulation.md). */
const simPath = (pid, sid = "") => `${projetPath(pid)}/simulation${sid ? `/${encodeURIComponent(sid)}` : ""}`;
export const getSimulation = (pid) => request(simPath(pid));
export const getScenario = (pid, sid) => request(simPath(pid, sid));
export const saveScenario = (pid, s, remplacer) => request(`${simPath(pid)}?remplacer=${remplacer ? "true" : "false"}`, json("POST", s));
export const runScenario = (pid, sid) => request(`${simPath(pid, sid)}/calcul`, { method: "POST" });
export const deleteScenario = (pid, sid) => request(simPath(pid, sid), { method: "DELETE" });
export const scenarioFileUrl = (pid, sid, path) => `${simPath(pid, sid)}/fichier/${path.split("/").map(encodeURIComponent).join("/")}`;
export const exportUrl = (pid) => `${projetPath(pid)}/export`;
export const outputUrl = (pid, path) => `${projetPath(pid)}/sorties/${path.split("/").map(encodeURIComponent).join("/")}`;
/** Outils libres (docs/spec_outils.md). */
export const getOutils = () => request("/api/outils");
export const runOutil = (tid, valeurs) => request(`/api/outils/${encodeURIComponent(tid)}`, json("POST", { valeurs }));
export const getOutilsProjet = (pid) => request(`${projetPath(pid)}/outils`);
export const runOutilProjet = (pid, tid, ouvrage, valeurs) => request(`${projetPath(pid)}/outils/${encodeURIComponent(tid)}`, json("POST", { ouvrage, valeurs }));
