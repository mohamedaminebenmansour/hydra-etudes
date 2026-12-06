"""M11 — Étude AEP de A à Z (spec_M11). PROTOTYPE, not for construction.

Modules: `network` (tree solver, Hazen-Williams, DE / PN), `project` (data/real/<name>/ + config
-> both cases), `study_input` (project.yaml -> ProjectData + INCONSISTENT notes), `demand`
(needs, monthly pumping, comparison with the study), `reservoir_behaviour` (hourly
simulation of the tank: the study's schedules and a proposed one), `studio` (JSON of the Studio).
Every `run` returns (result, list[CalcStep]).
"""
