# NEXT STEPS V6: "Étude AEP de A à Z", validated on the real Chaâmba study (Le Kef)

## What this pack is
A real public Tunisian rural drinking-water study (JICA/DGGREE, Chaâmba, Dahmani, Le Kef) with its full annexes:
network calculation (12 pipes, 13 nodes, static and dynamic), reservoir behaviour (4 cases, hour by hour), monthly pumping, water hammer envelopes (3 cases).
Hydra already reproduced it by hand: **pressures within 0.10 m on every node, reservoir volumes within 0.004 m³, lengths per diameter/PN exact.**
The engine will now do the whole study automatically and compare itself with the real one.
This data is public (cite the source), so it can go to GitHub (no .gitignore needed).

## 1. Put the pack in place (2 min)
1. Unzip `hydra-pack-v6.zip` and put the folder **inside** your project, named `_pack_v6`:
   `hydra-etudes\_pack_v6\`
2. That's all: the prompt does the rest (copy, checks, commits).

## 2. Start
1. VS Code in `hydra-etudes` → terminal → `claude`.
2. `/model` → choose **Sonnet** (uses less of your limit).
3. **Shift+Tab** until "auto-accept edits".
4. Paste the prompt of section 3. Answer "Yes, and don't ask again" for pytest/python/git/pip.
5. If it stops (limit): wait, new session, paste the prompt of section 4.

## 3. Orchestrator prompt (paste once)
```
You are the orchestrator for pack V6. Work automatically, step by step, without waiting for me.

PHASE 0 SETUP: copy _pack_v6/docs/* -> docs/ ; _pack_v6/data/real/chaamba/* -> data/real/chaamba/ ; _pack_v6/tests/reference/ref_07_chaamba.yaml -> tests/reference/ ; _pack_v6/NEXT_STEPS_V6.md -> docs/. Add "_pack_v6/" to .gitignore. Make sure .gitignore does NOT hide data/real/chaamba/ (public data): add "!data/real/chaamba/" after the data/real/ line if needed and check with git status that the chaamba files are visible and that other data/real files stay hidden. Run pytest (green), commit "V6 setup: Chaamba real study data", push.

Then execute these steps, each in its own sub-agent (never two in parallel). Give each sub-agent only its step text + "Read CLAUDE.md, docs/PROGRESS.md and docs/spec_M11_etude_aep.md (only the sections named) first".
STEP E1 Project + demand (spec §1, §2.1): package m11_etude_aep, project.yaml loader with INCONSISTENT notes, demand module (projection, needs, monthly distribution, pump hours). Validator adapters ref_07 monthly_pumping. Tests.
STEP E2 Reservoir behaviour (spec §2.2): hourly simulation with given schedules (reproduce the 4 cases) + auto-schedule mode; adapters ref_07 reservoir_behaviour. Tests.
STEP E3 Pumping (spec §2.3): static lifts, HMT, power, hours; adapter ref_07 pumping_hmt. Tests.
STEP E4 Network (spec §2.4): tree solver + WNTR cross-check, HW exponent configurable (1.852 default, 1.85 for ref_07), dynamic and static cases, J max / velocity / pressure checks, PN choice by static pressure, DE/PN mapping. Adapters ref_07 network_dynamic, network_static. Tests.
STEP E5 Water hammer + quantities (spec §2.5, §2.6): Joukowsky/Michaud for the rising main (both diameters of the report), protection flag, comparison with water_hammer_envelopes.csv; quantities per DE/PN. Adapters ref_07 water_hammer, quantities. Tests.
STEP E6 Comparison + outputs (spec §2.7, §3): compare.py (ours vs study tables with status), note APD in French, Excel annexes in the study layout, EPANET .inp, schematic DXF. CLI: `python -m hydra_etudes etude-aep data/real/chaamba/project.yaml` -> outputs/etude-chaamba/. Test: every reproduced table present, comparison all green for exact items.
STEP E7 Studio + map (spec §4 and docs/spec_studio.md style rules): views "Étude AEP" (Besoins, Réservoir with 24 h animation of the 4 cases, Pompage, Réseau with static/dynamic toggle, Coup de bélier with envelopes, Quantités, Comparaison avec l'étude réelle), schematic network map, Leaflet/OSM real map with the "Placer les nœuds" tool saving data/real/chaamba/nodes_xy.csv, optional DEM elevation check (skip gracefully without API key), area marker "position approximative" for Chaâmba. Presentation mode: add a 1-minute "Étude Chaâmba" chapter.
STEP E8 Review: run all; write docs/RUN_REPORT_V6.md: what was built, ref_07 results item by item (green/approx/red with explanations, especially HW 1.85 vs 1.852 and the report's inconsistencies), how to run, what is still missing (coordinates, rising-main diameter).

AFTER EACH STEP (you check): pytest ; python -m hydra_etudes validate ; python -m hydra_etudes demo ; from E6: python -m hydra_etudes etude-aep data/real/chaamba/project.yaml. GREEN -> git status privacy check (no private data/real files, no PDFs) -> commit "<step>" + push. RED -> new sub-agent "fix only this", max 3 attempts, then write docs/RUN_LOG.md and STOP. Append every step to docs/RUN_LOG.md.

HARD RULES: never modify tests/reference/*.yaml or data/real/chaamba/*.csv/*.yaml; never weaken tests; never change existing module formulas outside M11 (reuse them); DEMO values only in config with comments; French outputs; PROTOTYPE label.
At the end tell me in 10 lines: what works, the comparison results with the real study, and the commands to see it.
```

## 4. Resume prompt (if it stops)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V6.md and docs/RUN_LOG.md. Continue the V6 orchestration from the first phase/step not marked GREEN (PHASE 0, then E1 to E8) with exactly the same rules.
```

## 5. See the result
```
python -m hydra_etudes etude-aep data/real/chaamba/project.yaml
python -m hydra_etudes studio
```
- Studio → **Étude AEP → Comparaison avec l'étude réelle**: our numbers vs the 2001 study, line by line.
- Studio → **Réseau (carte)**: schematic network coloured by pressure; on the real map, use **"Placer les nœuds"** to position the 13 nodes.
- `outputs\etude-chaamba\`: APD note (Word), Excel annexes in the study's layout, EPANET `.inp`, DXF synoptic.

## 6. To put Chaâmba on the real map
The annexes have no coordinates. The main report (11645686_01.PDF) may contain the synoptic plan as an image. Send me those plan pages (screenshots are fine): I'll read the layout and help you place the 13 nodes (village names, reservoir, borehole). Then the Studio checks each node's elevation against a free elevation model.
