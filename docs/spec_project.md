# spec_project — project core of the general workflow (plan phase 1)

Plan: « Hydra – from 3D demo to a bureau d'études workflow »
(https://claude.ai/artifact/5yLgVSKPS6gddyYgkZprTk). PROTOTYPE, not for construction.

## 1. Purpose
One project file for every study, so that the tools work for any project (not only Chaâmba or
Guattar), values are typed by hand first, every value says where it comes from, and a project can
be sent as one file. Phase 1 adds the core only; the Studio pages (phase 2) and the reservoir
catalogue (phase 3) build on it. No engine module changes.

## 2. Project folder
```
<root>/<id>/project.yaml   identity, mission, criteria profile, data, ouvrages, files
<root>/<id>/inputs/        copied files (never edited by the engine), sha256 in project.yaml
<root>/<id>/outputs/<ouvrage id>/   results of a run + run.json (summary)
```
`<root>` = `--root`, env `HYDRA_PROJECTS_DIR`, else `projects/` (config/projects.yaml, gitignored).
`<id>`: lowercase letters, digits, '-' (slug of the name, -2, -3... when taken).

## 3. Values
`Sourced = {value, unit, origin, source, accepted}`; a plain YAML value = origin `user`.
Origins (config/projects.yaml `origins`): user, owner, plan, imported, default, demo, ai. Words of
user / owner / plan / demo = the M10 ones. `ai` needs acceptance: a run refuses an ouvrage while a
value of it (or of the project data) proposed by the AI is not accepted.

## 4. Ouvrages
`{id, kind, name, inputs: [paths in inputs/], data: {key: Sourced}}`. Kinds and the module that
runs them: config/projects.yaml `ouvrage_kinds`; runners: projet/ouvrages.py registry
(`@register(kind)`). A run = the module's existing entry point with outputs/<id>/ as output root,
inside the project's criteria profile; summary (steps, checks, failed ids, files, time, profile).

## 5. Criteria profiles
config/profiles/<name>.yaml = `{name, status, overrides: {<config file>: {nested keys: value}},
sources}`. An override must name an existing scalar key (else refused). During a run the loader
reads a copy of config/ with the overrides written in (other `!ref` tags kept), so every module
and every reference sees them. Shipped: base (none), dggree (refoulement 0.40-1.20 m/s, service
10 m, JICA / DGGREE), sonede, onas, entreprise (empty, to fill).

## 6. .hydra archive
Zip of project.yaml + inputs/ (outputs left out). Import refuses: absolute paths, '..', ':' or
'\\' in names, links, files outside inputs/, more than `archive.max_files`, more than
`archive.max_total_mb` unpacked, missing project.yaml, a file whose sha256 differs from
project.yaml. The id is kept unless taken.

## 7. Examples
config/projects.yaml `examples` → ordinary projects (files copied into inputs/<ouvrage>/). A
`private` example (Guattar) is listed only when its files are on this computer.

## 8. Interfaces
CLI `python -m hydra_etudes projet liste | exemples | exemple <id> | nouveau "<nom>" |
voir <id> | calculer <id> <ouvrage> | exporter <id> | importer <f.hydra> | profils`.
API: GET/POST /api/projets, POST /api/projets/exemples/{eid}, GET /api/projets/{pid},
POST /api/projets/{pid}/ouvrages/{oid}/calcul, GET /api/projets/{pid}/export,
POST /api/projets/import (body = .hydra bytes). Errors: `{detail: [French sentences]}`.

## 9. Tests (tests/test_project_core.py)
Round trips (folder, .hydra), refusals (unsafe archive, bad mission / owner / kind, typo in a
profile), profile reaching `!ref` values, AI value blocking a run, changed input blocking a run,
and the same steps / checks through a project as the direct run: demo tank 1147 / 119 / 0 fail,
DEMO profile 9 checks / cavitation fails, Chaâmba = direct M11 run.

## 10. Workflow in the Studio (phase 2)
config/workflow.yaml = the 8 steps (id, label, help), the status words, the identity form of the
step Projet, the keys shown in Besoins and the output suffixes of Note / Plans / Dossier. The menu
is « Projets » + the 8 steps of the open project (status dot + count from GET
/api/projets/{pid}/etat) + « Outils (pages avancées) » = every former page, folded.
Status: Projet ok when named; Données warning while an AI value waits, else ok with the count of
values to confirm; Calcul pending / error (failed checks) / ok, warning when a run is « à revoir »
(run.json `inputs_hash` ≠ hash of the ouvrage, its files, the project data and the profile now)
or an ouvrage has no run; Note / Plans / Dossier ok when output files exist.
Edits (projet/workflow.py, routes): PUT /api/projets/{pid} (identity keys only), POST
/api/projets/{pid}/valeurs {path, item | action accept / remove}, POST .../ouvrages {kind, name},
POST .../ouvrages/{oid}/fichiers?nom= (body = the file, stored in inputs/<oid>/<base name>), GET
.../sorties/<path> (inside outputs/ only), GET /api/workflow.
AI box (Données, château d'eau ouvrage): /api/describe proposes values, written with origin `ai`;
each must be accepted (« Valider ») before Calcul runs. The AI never writes a result.
Tests: tests/test_workflow.py (statuses, stale run, edits, routes) + click-through in headless
Chromium (tests/ui/workflow_flow.cjs, marked slow, skipped without node + playwright).

## 11. Reservoir catalogue (phase 3a)
- `config/catalogue.yaml`: families and types; each type = label, engine, form `fields` (label,
  SI unit, default, min / max, choices, integer, help) and `rules` (DEMO sizing constants, `!ref`
  to the shared criteria). Note chapter and section titles in `note`.
- Package `src/hydra_etudes/catalogue/`: `base.py` (ReservoirType + registry `@register_type`,
  refused when absent from the config; `form`, `resolve` = defaults + every error at once,
  unknown field refused), `bache_reprise.py`, `brise_charge.py` (new, pure, steps `CAT.*`),
  `engine_types.py` (Adapter: circular ground / semi-buried / shaft / columns through
  `design_loop.design_structure`, rectangular through `m12_reservoir/rect/tank.design`),
  `run.py` (`run_type` -> results.json, trace.json, note_de_calcul.docx), `note.py` (data with
  their origin, hypothèses retenues, results, checks failed first, every step).
- Ouvrage kind `reservoir`: value `type` + the form values; `workflow.add_reservoir` writes every
  default with origin `default` (to confirm). CLI `projet catalogue | reservoir | valeur`.
  `/api/workflow` returns `catalogue`; `POST /ouvrages {kind: reservoir, name, type}`.
- Studio step Ouvrages: type chosen by family, form per ouvrage (unit, range, origin badge);
  a change = « valeur saisie ». Tests: tests/test_catalogue.py (hand values in its docstring).

## 12. Phase 3b
- M11 on any project: a study absent from config/etude_aep.yaml `projects` carries the same block
  in `<data folder>/etude.yaml` (key `etude_aep`; required: title, source, hw_exponent, cases,
  pumping). `m11_etude_aep/settings.py` (`known`, `settings`, `register`; names checked, no path
  from a client). Same steps and values as Chaâmba under another name (tests/test_m11_settings.py).
- Rectangular roof slab and raft: `m12_reservoir/rect/slabs.py` `design_slabs(res, cover_m)`
  (plate FEM per cell, rect_tank.yaml `edges.roof/raft`, `slabs`): roof G = slab + earth cover,
  Q = live or cover surcharge; raft under the upward pressure of the empty tank; bearing (full)
  and uplift (empty, groundwater). Steps M12.RSLAB.* (note 9.7). Used by rect_sol, bâche.
- Type `rect_enterre`: earth over the whole wall height, roof + cover as a surcharge at the wall
  top, groundwater counted from the wall top for the walls and from the ground for the raft.
- Review C6-C10 (tank engine defaults changed): see docs/PROGRESS.md status and
  tests/test_review_c6_c10.py (hand values). Older method tests pin the pre-review config.

## 13. Phase 4: one note de calcul

See docs/spec_note.md: 12 chapters for every ouvrage (config/note_template.yaml), written by
every project run in outputs/<ouvrage>/ (note_de_calcul.docx + note.json), shown in the step
« Note de calcul ».

## 14. Phase 5: import / export

See docs/spec_exchange.md: adapters (values and BPU in Excel, survey points, networks), DXF
cartouche, dossier of a mission (zip with a bordereau d'envoi).
