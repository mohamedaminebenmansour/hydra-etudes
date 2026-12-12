# spec_simulation — scénarios « et si… » et comparateur (phase 1 du plan de simulation)

Plan : https://claude.ai/artifact/8HyMDkhTCYV9NDHdGvBoB2 (owner OK 2026-12-11). Prototype, not
for construction.

## 1. Purpose
The engineer asks « et si je change X par Y ? » on one ouvrage of a project. Hydra keeps the
project untouched, builds a child copy with only the changed values, runs the **same engine**
twice (base and scénario), compares the two traces step by step and writes a comparison note.
No AI, no new engineering: every number comes from the engine's `CalcStep`s.

## 2. Scenario file
`<project folder>/simulation/<sid>.yaml` (`config/simulation.yaml` `folder`):

```yaml
id: hw-320                # lower case, digits, '-'
titre: "Hw 3,20 m pour atteindre 250 m3"
question: "Et si on garde D = 10 m et qu'on atteint 250 m3 ?"
ouvrage: r250             # the ouvrage that is run and compared
changements:
  - cible: r250.Hw_impose_m          # <ouvrage>.<clé> or data.<bloc>.<clé>
    valeur: {value: 3.20, unit: m, origin: user, source: "hypothèse de l'ingénieur"}
```

Rules (French errors, nothing guessed):
- the target value must exist in the project (the form of the ouvrage lists its keys);
- the new value must differ from the base value;
- a value proposed by the AI (`origin: ai`, not accepted) stops the run, as in a normal run;
- the value keeps its origin and source; a scenario value typed by the engineer is `user`.

## 3. Run
`run(repo, pid, sid)`:
1. copy the project twice under `simulation/<sid>/` as two projects `base` and `scenario`
   (project.yaml with the new id + inputs/ copied), apply the changes to `scenario`;
2. `projet.ouvrages.run_ouvrage` on each (same criteria profile, same runner, same note and 3D);
3. `compare(base.steps, scenario.steps)` (pure, §4);
4. write `simulation/<sid>/comparaison.json` and `comparaison.docx` (§5).

## 4. Comparator (pure)
Steps are matched by id (and occurrence when an id repeats). A step is
- **modifié** when its value differs (numbers: |Δ| > abs_tol and |Δ|/|base| > rel_tol, from
  `config/simulation.yaml`; other values: not equal) or its check verdict changed;
- **ajouté** / **retiré** when it exists on one side only (e.g. a new hoop band, a new thrust block).
Rows keep the scenario trace order (the calculation chain), then the removed steps in base order.
Each row: id, title, unit, chapter of the note (note_template rules), base, scénario, Δ, Δ %,
check before / after. Summary: changed / added / removed counts, checks that became
non-satisfied, checks that became satisfied, `indicateurs` of `config/simulation.yaml` (volume,
steel, concrete, cost… only when the trace has the step; never computed here).

## 5. Outputs
- `comparaison.json` = the screen copy (scenario, changes, summary, rows, file paths);
- `comparaison.docx` = note de comparaison: question and changes with origin; synthesis
  (checks, indicateurs, « coût / délai non calculés par ce type d'ouvrage » when absent); chain by
  chapter; added / removed steps; the two full notes de calcul (base, scénario).

## 6. Entry points
- CLI `python -m hydra_etudes simulation <pid> liste | nouveau | calculer | supprimer`.
- API `GET/POST /api/projets/{pid}/simulation`, `POST …/simulation/{sid}/calcul`,
  `GET …/simulation/{sid}`, `DELETE …/simulation/{sid}`; files through `/api/projets/{pid}/fichier`.
- Studio step « Scénarios » (config/workflow.yaml) after « Calcul ».

## 7. Open (later phases)
Changes on files (profile CSV, bordereau) not handled;
cost and delay only when the ouvrage's trace has them (planning module = phase 6); 3D colouring
= phase 4; AI architect = phase 5.

## 8. Ready-made scenarios (2026-12-12)
`config/simulation.yaml` `prets` = usual questions (water height, volume, soil, earthquake, tower…)
with the value they move; `simulation/prets.py` applies them to every ouvrage that has the value and
returns ordinary scenarios, **not saved**, origin `demo`. The screen lists them: « Calculer » saves
and runs, « Modifier les valeurs » opens the table of every value of the ouvrage (label, base, new
value, origin, source). A change already saved in the project is not proposed again. A pack file may
give its own scenarios (`simulations:`, same format as §2); `scenarios --fichier F --installer` then
adds the projects to the Studio, calculated with their scenarios.
A result keeps the hash of the inputs of its base: `perime` = the project changed since, recalculate.
A check whose limit moved (soil stress allowed) is a moved step: `limite_base`, `limite_scenario`.
A `.hydra` carries `simulation/<sid>.yaml` (no result).
