# spec_outils — free tools connected to Hydra

Asked by the owner on 2026-12-25 (« search all free tools of this domain and connect them »).
Prototype, not for construction.

## 1. Purpose and limits
A connected tool answers a question the engine does not answer alone. It **completes** the
calculation: it never changes a result of M1-M14, and no AI runs in it. Its numbers are `CalcStep`s
like the others. An AI agent working from a prompt uses the command line (`--json`): it chooses the
tool and the inputs, the tool gives the numbers.

## 2. Connected tools (`config/outils.yaml` `outils`)
| id | library, licence | applies to | question |
|---|---|---|---|
| transitoire | TSNet 0.3.1, MIT | conduite_profil | pressure along the pipe during the closure or the pump trip |
| qualite | EPANET through WNTR, MIT / BSD | reseau_carte, .inp | water age, free chlorine |
| mnt | Copernicus GLO-30 on AWS, read with tifffile, BSD | points, reseau_carte | ground elevation, no key |
| portance | geofound, MIT | tanks, typed values | bearing capacity, 3 methods |

Also: LibreDWG `dwg2dxf` (GPL, separate program) is found on the PATH by the DWG reader (spec_M14).
`catalogue` lists every tool looked at, with its licence, the decision and the reason.

## 3. Rules of each tool
- **transitoire**: `run_profile` of M10 gives the pipe, Q, H0, dH, celerity and limits. The line is cut
  in `reaches` equal pipes whose roughness gives exactly dH. Valve at the downstream end
  (distribution) or at the pump (refoulement: pump trip = valve closing, no inertia). Envelope
  read between the pipes. Checks: P_max <= P_adm of the pipe, P_min >= cavitation limit (M10).
  Not modelled: column separation, air valves, pump inertia. TSNet runs in a child process
  (`_tsnet_worker.py`) that also adapts it to numpy >= 2.4.
- **qualite**: 24 h pattern repeated for `duree_h`; result = worst value of the last 24 h; said when
  the age still moves by more than `steady_h` from one day to the next. A tank without inflow becomes
  a fixed head (said). kb, kw, C0, C_min are DEMO.
- **mnt**: only the blocks needed are read (HTTP Range), kept in the cache of the elevation checks.
  Surface model at 30 m, EGM2008: preliminary studies only. The map editor has the same source as a
  button; nothing is asked before a click.
- **portance**: vertical centred load, uniform soil, shear only. Round raft = square of same area.
  Lowest q_ult / FS compared with the q_adm kept. φ, c, γ have no default: soil report only.

## 4. Adding a tool
One block in `config/outils.yaml` + one class `Outil` (`run(Entree) -> Resultat`, pure of files) decorated
by `@register`, imported in `service.py`; its step ids `OUT.<X>.` in `config/note_template.yaml`.

## 5. Interfaces
- CLI: `python -m hydra_etudes outils liste [--tout] [--json]`, `outils lancer <outil> --fichier F --val K=V`
  or `--projet P --ouvrage O`.
- API: `GET /api/outils`, `POST /api/outils/{tool}`, `GET|POST /api/projets/{pid}/outils[/{tool}]`.
- Result of a project: `outputs/<ouvrage>/outils/<tool>/resultat.json` + `note_<tool>.docx`; `perime` when the
  ouvrage changed after it.

## 6. Studio
Step « Outils libres » after « Scénarios »: one card per tool, then the catalogue.

## 7. Checked by hand (tests/test_outils.py, 1 %)
Joukowsky 38.94 m and Michaud 9.73 m on a frictionless line (valve and pump); age 2.182 h and chlorine
0.317 mg/L on one pipe; age on the public Chaâmba network = sum of V / Q; Vesic, Meyerhof, Hansen; a
plane read back across four elevation tiles.

## 8. Known difference with the quick formula of M10
On a rising main the full calculation goes lower at the pump than `H0 - a V / g`: the head loss
is recovered as well (line packing). The quick minimum pressure there is not on the safe side by up
to the head loss of the line. M10 unchanged: to decide with the engineer.
