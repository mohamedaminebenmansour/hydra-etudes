# RUN REPORT (4 December 2026)

**PROTOTYPE – NOT FOR CONSTRUCTION.** Steps 2 to 5 of NEXT_STEPS.md are done, committed and pushed on branch `streamlit-app`.
Details per step: [RUN_LOG.md](RUN_LOG.md). Review findings: [REVIEW.md](REVIEW.md). Demo choices: [DEMO_DECISIONS.md](DEMO_DECISIONS.md).

## Final numbers

| | Before the run | Now |
|---|---|---|
| Tests | 235 passed | **357 passed** |
| Validation | PASS, 0 exact RED | **PASS, 0 exact RED** (ref_02 still has 1 inconsistent and 1 not-implemented item) |
| Demo checks | 110, 2 failing | **119, 0 failing** |
| Raft diameter | 14.20 m | **8.45 m** |
| Demo run time | 5.6 s | **5.2 s** |

"0 failing" only means that the checks coded in the engine pass with DEMO values. It does not cover the points listed below.

## What was done

| Step | Result |
|---|---|
| 2. Realistic demo | Population 900, fire reserve 30 m3, ag 0.10 g, partial uplift under earthquake; new `demo` command |
| Studio 1 | Local API and `studio` command |
| Studio 2 | Shell, calculation replay, 3D tower, checks, inspector |
| Studio 3 | Hydraulique and EPANET animations. First gate was red; fixed in 1 attempt (large responses cut on Windows) |
| Studio 4 | Géométrie and Charges (wind, Housner earthquake animation) |
| Studio 5 | Structure, Ferraillage and Fondation |
| Studio 6 | Livrables with previews, Validation, 3-minute presentation |
| 4. AI layer | "Décrivez votre projet" in the Studio and Streamlit, with confirmation before any run |
| 5. Final review | 16 defects fixed, 14 points left to the engineer |

## What an engineer must confirm

**First**
1. **EPANET tank height (a wrong green remains).** EPANET places the tank at the minimum computed level, not at the tower height entered.
   A 60 m tower shows "Pmax OK" although the pressure would be about 63.8 m (estimate), above the 60 m limit.
2. **Raft steel ignores the earthquake.** 15.4 cm2/m provided at the bottom; 14.4 to 23.0 needed by a side calculation, depending on the soil pressure used.
3. **Tank wall ignores the extra water pressure of an earthquake.**

**The demo choices (all marked "DEMO – to confirm by engineer" in config/)**
- ag 0.10 g, and partial uplift under earthquake (core ratio 0.25). These two choices bring the raft from 14.20 m to 8.45 m.
- Importance factor 1.0. With 1.2 the raft becomes 9.45 m, with 1.4 it becomes 10.20 m.
- Population 900 and fire reserve 30 m3 (to confirm with the fire service).
- Unit prices, behaviour factor 1.5, wall base tables, watertightness limit 1.1 ft28.
- Input limits added by the review: population 1 to 10^7, volume 1 to 20,000 m3, tower 1 to 100 m.

**Questions the demo will raise**
- Margins near zero: tower height 20 m for 20 m required; shaft bending 8596 of 8597 kNm. The shaft check uses the required steel (69.0 cm2), not the provided steel (74.1 cm2).
- Bottom slab: 265 kg of steel per m3, against 42 to 60 for the other elements. No hoop steel is calculated in the wall freeboard.
- 25 of 26 demo network pipes are below 0.5 m/s at peak hour, and the engine has no check for it.

**Volumes other than 100 m3: do not show them yet.** M1 always uses a water depth of 3.55 m, so its levels are wrong for larger tanks.
Larger tanks can also end red, because the design loop does not thicken an element whose bars do not fit.
The full list is in REVIEW.md, section 2.

## What was not tested
- **The AI layer has never been run against the real Claude API** (no key on this PC): mocked tests only.
- The Studio was checked by the sub-agents in headless Edge only: no other browser, no visible window, no real GPU.
- The Word, Excel, DXF and .inp files were not opened in Word, Excel, a CAD program or EPANET.

## To know before a demonstration
- The Studio needs an internet connection (Plotly, Three.js and KaTeX come from a CDN).
- The Studio is in French; the calculation note, Excel files and drawing are in English.
- Two studies with the same project name overwrite each other's files.
- "Prompt 11" (Step 5) was not found on this PC. The review used a replacement prompt.
- CLAUDE.md does not list fastapi and uvicorn among the allowed libraries, although NEXT_STEPS.md asks for them. It was not edited.

## Incident during the run
The review sub-agent force-killed three `python.exe` processes (PIDs 11740, 40588, 43676) without checking what they were.
At least one, 43676, was not part of the review: it was already listening on `127.0.0.1:8765` before the review started.
It could not be identified afterwards. If you had a Python program or local server running, check it and start it again.

## How to launch the Studio
In PowerShell. Use the project's own Python: the plain `python` command on this PC belongs to another project.
```
cd C:\Users\Lenovo\Desktop\hydra\hydra-etudes
.\.venv\Scripts\python.exe -m hydra_etudes studio
```
The browser opens by itself; otherwise go to http://127.0.0.1:8000. Stop with Ctrl+C.
For the 3-minute story, use the "Présentation" button (arrow keys to move, Esc to leave).

The text box works without any key (built-in rules, no AI). To use a model instead, set `provider` in config/ai.yaml
and set its key in the same window before launching. Never write a key in a file of the project:
```
$env:GEMINI_API_KEY="your-key"
```

The other commands:
```
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m hydra_etudes validate
.\.venv\Scripts\python.exe -m hydra_etudes demo
```
