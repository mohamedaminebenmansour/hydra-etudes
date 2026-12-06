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

/** Full study JSON for the given ProjectInput. */
export const runStudy = (project) => request("/api/study", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(project),
});
