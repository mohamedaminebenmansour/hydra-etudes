# spec_M12_llm: free AI assistant for the reservoir workflow (no paid API)

Principle: **the AI asks, organises and explains. It never calculates, never chooses a number, never decides a check.** Every number shown to the user comes from the engine's trace.

## 1. Providers (reuse ai_layer.py and config/ai.yaml)
| Provider | Cost | When |
|---|---|---|
| `rules` (default) | Free, offline | Always available; templates + regex; fallback of everything |
| `gemini` | Free tier (key GEMINI_API_KEY) | Better questions/explanations; demo data only (free tier data may be used by Google) |
| `ollama` | Free, local, private | Real client data; needs a PC with ~8–16 GB RAM; model name in config (e.g. a 7–8B instruct model) |
| `anthropic` | Paid | Later |
Failure, no key, timeout, invalid output → `rules` + a visible notice. Keys only from environment variables, never written, never logged.

## 2. Intake: the guided questions (config/intake_reservoir.yaml)
Questions are DATA (YAML), not code: id, French text, type (number/choice/text), unit, required, default (DEMO), validation range, why it matters, which module uses it.
Groups:
1. Projet: nom, maître d'ouvrage (CRDA / SONEDE / privé), localisation (gouvernorat, délégation), standard imposé (plan type ?).
2. Besoin: population actuelle + taux + horizon, ou volume imposé; cheptel; équipements; réserve incendie; nombre de cuves.
3. Réseau: cote du point critique, pression minimale, pertes jusqu'au point critique (ou fichier réseau existant M11).
4. Site: cote TN, surface disponible, accès, nappe (profondeur), sol (q_adm, étude géotechnique ?).
5. Environnement: zone sismique (ag), vent (q10 / région), agressivité de l'eau/sol.
6. Préférences: type souhaité ou "laisser choisir", matériaux, budget, délai.
Flow: the assistant asks only the missing questions, one group at a time; the user can answer in free text; the provider extracts values into the schema; **the user confirms a summary table** before any calculation. Unknown values = DEMO default, listed as "hypothèses retenues".

## 3. Explanation and justification text
- After the run, the assistant writes French paragraphs for the note: présentation de l'ouvrage, justification du choix du type, comparaison des finalistes, points de vigilance.
- Input to the LLM: only a compact JSON of results (variant ids, costs, margins, failing checks counts, DEMO list), never the whole trace.
- **Number guard**: every number in the generated text must match a value in the results JSON (same unit, rounding tolerance). Any other number → the paragraph is rejected and replaced by the `rules` template. Tested.
- Paragraphs are labelled "Texte rédigé par l'assistant IA – à relire" in the note.

## 4. Review assistant
Generates the engineer review sheet: 10 smallest margins, DEMO values to confirm, risks from the pathology checklist that are only "rules" (not calculated), questions to the owner. Same number guard.

## 5. Chat in the Studio
Panel "Assistant" on every M12 view: user asks "pourquoi ce type ?", "que se passe-t-il si le sol est à 1,5 bar ?". The assistant answers from the results JSON; for a "what if", it does not compute: it proposes the input change and the user clicks "Relancer" (engine runs). Provider shown on every answer.

## 6. Setup for the user (documented in README)
- Gemini: key from aistudio.google.com → `setx GEMINI_API_KEY "..."` → restart VS Code → `provider: gemini` in config/ai.yaml.
- Ollama: install from ollama.com → `ollama pull <model>` (model in config) → `provider: ollama`.
- Nothing configured → `rules` works offline.

## 7. Tests
Mocks for gemini/ollama; number guard (a fake answer with an invented number is rejected); intake extraction of 20 French answers; fallback paths.
