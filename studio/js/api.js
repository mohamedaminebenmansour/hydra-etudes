// Calls to the local engine. An error carries the French messages sent by the server.

export class ApiError extends Error {
  constructor(messages) {
    super(messages.join(" "));
    this.messages = messages;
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
    throw new ApiError([data?.detail ?? `Erreur du serveur (${response.status}).`].flat());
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

/** Full study JSON for the given ProjectInput. */
export const runStudy = (project) => request("/api/study", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(project),
});
