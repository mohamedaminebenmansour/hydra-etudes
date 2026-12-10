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
