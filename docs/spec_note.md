# spec_note — one note de calcul for every ouvrage (plan phase 4)

Plan: « Hydra – from 3D demo to a bureau d'études workflow » (2026-12-10), section
« Note de calcul standard ». Every ouvrage of a project, whatever its kind, gets the same
note in 12 chapters, so a reviewer finds things in the same place each time.

## 1. Chapters (config/note_template.yaml `chapters`)

| N° | Chapter | Filled by |
|----|---------|-----------|
| 1 | Objet, situation et mission | project identity, documents de référence by kind, references cited by the steps |
| 2 | Hypothèses et données | every value of the ouvrage and of the project with its origin; values to confirm; materials steps |
| 3 | Besoins et volume | steps (needs, storage, levels) |
| 4 | Hydraulique de l'ouvrage | steps (inlet, outlet, overflow, drain, pipes, network) |
| 5 | Géométrie retenue et prédimensionnement | steps (geometry, design loop, profile) |
| 6 | Charges et combinaisons | steps (loads, wind, seismic, water hammer) |
| 7 | Sollicitations par élément | steps (structural analysis, plate moments per load case) |
| 8 | Ferraillage | steps (steel per element and face, raft steel) |
| 9 | Fondation | steps (bearing, settlement, uplift, sliding, overturning) |
| 10 | Durabilité, étanchéité, essai, accès et sécurité | steps (M12 durability, leak test, access) |
| 11 | Synthèse des vérifications | every check: failed first, criterion, margin, verdict, chapter, link to the step |
| 12 | Annexes : métré, plans et trace complète | quantities / cost steps, delivered files, trace file, unclassified steps |

A chapter with no step prints `empty` (« le moteur ne fait aucun calcul de ce chapitre… »):
the note never claims a check was made when it was not.

## 2. Step → chapter

`rules` of note_template.yaml, first match wins: `id` = regex matched at the start of the step id,
`section` (optional) = regex matched at the start of the step section. A step no rule matches
is printed in chapter 12 under « Étapes non classées » (tests: none for the demo château, the
catalogue types, the pipe and the network examples).

## 3. Code (src/hydra_etudes/note/)

- `model.py`: `Classifier`, `NoteSource` (what an adapter gives), `build_model` → `NoteModel`
  (pure), `to_json` (the screen copy).
- `sources.py` (adapters): `from_catalogue(CatalogueRun)`, `from_steps(title, kind, steps)`,
  `with_project(src, project, ouvrage)` (identity + values with origin), `files_list`.
- `docx_writer.py`: Word file; each step carries a bookmark `s<i>` (i = position in the trace),
  the synthesis table links to it; sommaire = Word field.
- `__init__.py`: `write_note(src, folder)` → note_de_calcul.docx + note.json; `to_pdf(docx)` with
  LibreOffice when installed (else None).

## 4. Where it is written

- Catalogue run (`run_type`): in its folder.
- Project run (`projet/ouvrages.run_ouvrage`): `outputs/<ouvrage>/note_de_calcul.docx` and
  `note.json`, for every kind with a trace (château, catalogue, pipe, AEP study, drawn network,
  new reservoir); `run.json` key `note`. The module's own detailed note (M9, M10, M11, M12) stays
  in the run sub-folder.
- PDF: `projet calculer <id> <ouvrage> --pdf`, `POST /api/projets/{pid}/ouvrages/{oid}/note/pdf`,
  button « Créer le PDF » (LibreOffice; else a French message saying to save from Word).
- Screen: Studio step « Note de calcul » (`GET /api/projets/{pid}/ouvrages/{oid}/note`): chapters
  on the left, chapter on the right, synthesis rows jump to the step.
