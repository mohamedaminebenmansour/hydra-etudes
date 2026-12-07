# NEXT STEPS V7: "Nouveau réservoir": design from scratch, minimum cost, full justification, free AI assistant

## What you get at the end
You describe a need (in French, in the Studio). The free assistant asks the missing questions. The engine:
1. calculates the need and the levels,
2. proposes the possible types (ground, semi-buried, elevated on shaft, **elevated on columns + bracing like your photo**),
3. calculates hundreds of variants with every check,
4. ranks them by cost (construction + 30 years of maintenance),
5. gives the 3 best, the chosen one with its full note de calcul, drawings, quantities, estimate, the list of values to confirm, and a review sheet for the engineer.
The AI never calculates: it asks and explains, and any number it writes is checked against the engine's results.

---

## 1. Before you start (5 min, beginner steps)

### 1.1 Put the pack in your project
1. Unzip `hydra-pack-v7.zip` (right-click → Extract All).
2. Rename the extracted folder to `_pack_v7` and move it **inside** `hydra-etudes`:
   `hydra-etudes\_pack_v7\`
3. Nothing else: the prompt copies the files.

### 1.2 Free AI (choose one, optional)
- **Nothing to do**: the `rules` mode works offline (simple but reliable).
- **Gemini (free, you already have a key)**: check in PowerShell: `if ($env:GEMINI_API_KEY) { "key OK" } else { "key missing" }`. Demo data only, never client data.
- **Ollama (free, private, on your PC)**: needs 16 GB RAM ideally. Install from https://ollama.com, then in PowerShell: `ollama pull qwen2.5:7b`. The prompt will set it as an option.

### 1.3 Your friend's reservoirs (when you have them)
For each reservoir: copy `data\templates\reservoir_existant\` to `data\real\reservoirs\<name>\`, fill `reservoir.yaml` with what you know, and put the PDFs next to it. This folder is private (never goes to GitHub). Each filled reservoir becomes a real test.

---

## 2. Start the automatic run
1. VS Code in `hydra-etudes` → terminal → `claude`.
2. `/model` → **Sonnet** (uses less of your limit).
3. **Shift+Tab** until "auto-accept edits".
4. Paste the prompt of section 3 once. Answer "Yes, and don't ask again" for pytest / python / git / pip.
5. If it stops (limit): wait, new session, paste the prompt of section 4.

## 3. Orchestrator prompt (paste once)
```
You are the orchestrator for pack V7 "Nouveau réservoir". Work automatically, step by step, without waiting for me.

PHASE 0 SETUP: copy _pack_v7/docs/* -> docs/ ; _pack_v7/tests/reference/ref_08_nouveau_reservoir.yaml -> tests/reference/ ; _pack_v7/data/templates/ -> data/templates/ ; _pack_v7/NEXT_STEPS_V7.md -> docs/. Add "_pack_v7/" to .gitignore. Check .gitignore keeps data/real/* private (except data/real/chaamba/) and that data/templates/ is committed. The folders docs/controle and docs/core belong to another project: move them OUT of the repo to ../hydra-docs-autre-projet/ (do not delete) and git rm them. Run pytest (green), commit "V7 setup", push.

Then execute these steps, each in its own sub-agent, never two in parallel. Give each sub-agent only its step text + "Read CLAUDE.md, docs/PROGRESS.md and only the spec sections named". Reuse existing modules (M1, M11 demand/reservoir_behaviour/pumping, M2-M9, design_loop, trace, validator, ai_layer); never duplicate a formula.
STEP N1 Columns support (spec_M12_nouveau_reservoir §1.1): remove the NotImplementedError in m4_structure; PyNite 3D frame (n columns, vertical or inclined, k bracing rings, ring beam, radial beams), FULL/EMPTY, wind and seismic in 2 directions, P-Delta, modal period fed to Housner, member envelopes, column buckling, lowest-panel check, RC design of columns and beams, footings with tie beams or ring raft, uplift of windward column. ProjectInput gets the new geometry fields with defaults. Adapter ref_08 columns_portal (< 2 %). Demo still green.
STEP N2 Ground / semi-buried circular tank (spec §1.2): new type in the engine (walls on raft, roof slab or dome, base fixity options, backfill pressure, uplift check, soil pressure, raft, 1 or 2 cells). Adapters ref_08 ground_tank_hoop and uplift_semi_buried.
STEP N3 Durability and pathology checks (spec §1.3): every item as CalcStep check or construction rule in the note; waterstops, puddle flanges, roof slope, ventilation, overflow capacity, drain time, cover, crack class option (EN 1992-3), soft storey. Values in config with DEMO comments.
STEP N4 Levels, types, intake (spec §0 steps 1-4, spec_M12_llm_gratuit §2): config/intake_reservoir.yaml (all questions as data), reservoir_project.yaml format with sourced values, levels from the network (or M11 study), feasible types with reasons. Demo input data/demo/nouveau_reservoir.yaml (village, 100 m3 class, DEMO values labelled).
STEP N5 Cost model (spec §2): extend config/costs.yaml (all DEMO, TND): concrete classes, steel, formwork flat/curved, earthworks, waterproofing, waterstop, equipment per DN, ladder/hatch/railing, site %, life-cycle (30 years default). First cost, life-cycle cost, cost/m3, steel ratios vs typical ranges.
STEP N6 Variants + optimiser + sensitivity (spec §0 steps 5-9, §3): grid + Latin hypercube (numpy), full engine run per variant, cache, multiprocessing (workers in config), ranking top 20, Pareto cost vs min margin, rejected reasons counted, top 3, sensitivity table. CLI: `python -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml` -> outputs/nouveau-reservoir-<name>/. Adapter ref_08 optimiser_properties. Report speed (variants/s).
STEP N7 Free AI assistant (spec_M12_llm_gratuit): intake dialogue from the questions YAML, extraction via ai_layer providers (rules default, gemini, ollama with model in config, anthropic), confirmation table, explanation paragraphs from a compact results JSON, NUMBER GUARD (reject any number not in the results), review assistant, provider shown, fallback to rules. Mocks only in tests. Adapter ref_08 llm_number_guard. If GEMINI_API_KEY exists, do ONE real test on demo data and record the result in RUN_LOG (never print the key).
STEP N8 Justification file (spec §0 steps 10-11): Word note of the chosen variant (existing M9 style) + chapters "Choix du type", "Comparaison des 3 finalistes", "Sensibilité", "Durabilité et risques", "Valeurs à confirmer", AI paragraphs labelled; Excel (variants, ranking, BOQ, estimate, life-cycle); DXF of the chosen variant (columns or shaft or ground tank); engineer review sheet (1 page).
STEP N9 Studio group "Nouveau réservoir" (spec §4 + spec_M12_llm §5): views Questions, Besoin & niveaux, Types possibles, Variantes (scatter cost vs margin, filters), Comparaison, Variante retenue (3D rotating, click element -> checks), Sensibilité, Risques & durabilité, Revue ingénieur, Livrables, Assistant panel. Presentation chapter 60 s.
STEP N10 Review: run everything; write docs/RUN_REPORT_V7.md: what was built, ref_08 results, optimiser result on the demo (best variant vs demo design: cost and checks), speed, what an engineer must confirm, how to run, how to add the friend's reservoirs (data/real/reservoirs/) and what the engine will do with them.

AFTER EACH STEP (you check): pytest ; python -m hydra_etudes validate ; python -m hydra_etudes demo ; from N6: python -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml. GREEN -> git status privacy check (nothing from data/real except chaamba, no PDFs, no keys) -> commit "<step>" + push. RED -> new sub-agent "fix only this", max 3 attempts, then write docs/RUN_LOG.md and STOP. Append every step to docs/RUN_LOG.md.

HARD RULES: never modify tests/reference/*.yaml or data/real/*; never weaken tests; existing results (demo, ref_01-07) must not change unless a step explains why; DEMO values only in config with comments; the AI never produces a result number; French outputs; PROTOTYPE label.
At the end tell me in 10 lines: what works, the best variant found vs the demo design, and the commands to see it.
```

## 4. Resume prompt (if it stops)
```
Read CLAUDE.md, docs/PROGRESS.md, docs/NEXT_STEPS_V7.md and docs/RUN_LOG.md. Continue the V7 orchestration from the first phase/step not marked GREEN (PHASE 0, then N1 to N10) with exactly the same rules.
```

## 5. See the result
```
python -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml
python -m hydra_etudes studio
```
- Studio → **Nouveau réservoir → Questions**: answer the assistant (or keep the demo).
- **Variantes**: every point is a calculated design; green = all checks pass; the cheapest are on the left.
- **Comparaison**: the 3 finalists side by side. **Variante retenue**: 3D model, click an element to see its checks.
- `outputs\nouveau-reservoir-<name>\`: Word note, Excel, DXF, review sheet.

## 6. Honest limits
- Prices are DEMO until you put a real price list (BPU) from your friend's tenders in `config/costs.yaml`.
- Wind, seismic, soil and durability values are DEMO until an engineer confirms them.
- "Minimum cost" is proven only among the types and ranges the engine explores; a bureau d'études must review the chosen design before any use.
