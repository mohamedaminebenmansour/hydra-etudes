# spec_M1b: EPANET simulation with WNTR

## Library facts
- `import wntr`; built-in example networks: `wntr.library.model_library.model_name_list` → includes `Net1`, `Net2`, `Net3`. Load with `wntr.network.WaterNetworkModel('Net1')`.
- Two simulators: `wntr.sim.EpanetSimulator(wn)` (the real EPANET engine) and `wntr.sim.WNTRSimulator(wn)`. Results: `results.node['pressure']`, `['head']`, `['demand']`; `results.link['flowrate']`, `['velocity']`, `['headloss']` (pandas DataFrames, index = time in seconds).
- Write the model for the EPANET GUI: `wntr.network.write_inpfile(wn, 'file.inp')` (check exact name in installed version).

## Part A: validation (ref_04)
Load Net1, run both simulators for 24 h, compare tank levels and junction pressures; max absolute difference < tolerance in ref_04. This proves our EPANET pipeline is correct.

## Part B: demo village network
Build from scratch (`wn.add_reservoir`, `add_tank`, `add_junction`, `add_pipe`, `add_pattern`):
- Source reservoir (borehole/treatment) at configurable head, inlet pipe to the elevated tank (gravity or pump with a simple head curve; config choice)
- Elevated tank: elevation = Cr (from M1), diameter D and levels (min = 0, max = Hw, init = 0.5·Hw) from M2
- Village: 12–20 junctions in a looped grid (spacing ~100–200 m, ground elevations with small variation), demands = Qmoy split by junction weights, 24-value daily pattern from config (the same distribution as M1)
- Pipe DN chosen from M1 logic; roughness from config
- Duration 24 h (option 72 h), hydraulic timestep 1 h, report timestep 1 h

## Outputs (like the tables in real PFE reports)
1. Node table at peak hour and at min hour: ID, elevation, demand (L/s), head (m), pressure (m), check P ≥ Pmin and P ≤ Pmax
2. Link table at peak hour: ID, length, DN, flow (L/s), velocity (m/s), headloss (m/km), check velocity
3. Tank level time series (24 values) + check never empty, never overflowing
4. PNG charts: tank level vs time; min/max pressure per node; network map coloured by pressure
5. `.inp` file to open in EPANET 2.2 GUI
6. CalcSteps summarising: worst pressure node, worst velocity link, tank min/max level

Performance: < 3 s.
