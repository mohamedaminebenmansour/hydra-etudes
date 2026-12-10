"""Design loop M2 -> M6 with automatic resizing (Prompt 6 pipeline iteration).

Each iteration runs M2 geometry, M3 loads, M4 statics (PyNite skipped for speed),
M5 RC design and M6 foundation. Failing checks are mapped to the governing
dimension, which is increased by the step of rc_design.yaml `design_loop.steps`;
the raft diameter found by M6 is fed back to M2 so that M3 weighs the final raft.
The loop stops when nothing fails and the raft diameter is stable, when a failure
has no dimension to increase, or after `max_iterations` (10). The last iteration is
rerun with the full M4 (PyNite cross-check, modal, P-Delta). Every iteration is
recorded as a CalcStep (section 9.7).
Ground / semi-buried tank (spec_M12 §1.2): M2 -> M3 (rigid, ground_tank.yaml stiffness) ->
m12_reservoir.ground_design (M5) -> ground_foundation (M6); no M4 (structure = None).
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes import m4_structure as m4
from hydra_etudes import m5_rc_design as m5
from hydra_etudes import m6_foundation as m6
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import CalcStep, Recorder

# check id prefix -> dimension increased when the check fails
DIMENSION_OF: tuple[tuple[str, str], ...] = (
    ("M5.WALL.", "e_wall_m"),
    ("M5.SLAB.", "bottom_slab_thickness_m"),
    ("M5.SHAFT.", "shaft_thickness_m"),
    ("M4.DISP.", "shaft_thickness_m"),  # top displacement (analytic, computed with fe=False)
    ("M6.PUNCH.", "raft_thickness_m"),
    ("M6.RAFT.", "raft_thickness_m"),
    ("M3.SEIS.check_freeboard", "freeboard_m"),
)
# columns support (spec_M12 §1.1); None = no dimension of the loop (unmapped)
DIMENSION_OF_COLUMNS: tuple[tuple[str, str | None], ...] = (
    ("M5.WALL.", "e_wall_m"),
    ("M5.SLAB.", "bottom_slab_thickness_m"),
    ("M5.COL.", "column_d_m"),
    ("M5.BEAM.ring", None),  # ring beam under the tank = bottom ring beam (geometry.yaml)
    ("M5.BEAM.", "beam_h_m"),
    ("M4.COL.", "column_d_m"),  # slenderness, drifts, theta, lowest panel
    ("M4.DISP.", "column_d_m"),
    ("M6.FOOT.check_rigid", "raft_thickness_m"),
    ("M6.FOOT.bot", "raft_thickness_m"),
    ("M6.RING.", "raft_thickness_m"),
    ("M3.SEIS.check_freeboard", "freeboard_m"),
)
# ground / semi-buried tank (spec_M12 §1.2); uplift -> thicker (heavier) raft
DIMENSION_OF_GROUND: tuple[tuple[str, str | None], ...] = (
    ("M5.WALL.", "e_wall_m"),
    ("M5.PART.", "partition_e_m"),
    ("M6.RAFT.", "raft_thickness_m"),
    ("M6.UPLIFT.", "raft_thickness_m"),
    ("M3.SEIS.check_freeboard", "freeboard_m"),
)


class Iteration(BaseModel):
    iteration: int
    dimensions: dict[str, float]
    failing: list[str]
    unmapped: list[str]
    changes: dict[str, float]
    raft: list[dict[str, Any]] = []  # M6 raft diameters tried: iteration, Dr_m, failing


class DesignResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    geometry: m2.Geometry
    loads: m3.LoadsResult
    structure: m4.StructureResult | None  # None: ground tank (no support to analyse)
    rc: m5.RCResult
    foundation: m6.FoundationResult
    iterations: list[Iteration]
    converged: bool
    steps: list[CalcStep]
    runtime_s: float
    module_runtime_s: dict[str, float] = {}  # M2..M6, all iterations included


def _dimensions(g: m2.Geometry) -> dict[str, float]:
    if isinstance(g, m2.GroundGeometry):
        part = {"partition_e_m": g.element("partition").dims["e"]} if g.n_cells == 2 else {}
        return {
            "e_wall_m": g.e_wall_m,
            **part,
            "raft_d_m": g.raft_d_m,
            "raft_thickness_m": g.raft_thickness_m,
            "freeboard_m": g.freeboard_m,
        }
    if isinstance(g, m2.ColumnsGeometry):
        return {
            "e_wall_m": g.e_wall_m,
            "bottom_slab_thickness_m": g.element("bottom_slab").dims["t"],
            "column_d_m": g.column_d_m,
            "beam_h_m": g.brace_h_m,
            "raft_d_m": g.raft_d_m,
            "raft_thickness_m": g.raft_thickness_m,
            "freeboard_m": g.freeboard_m,
        }
    return {
        "e_wall_m": g.e_wall_m,
        "bottom_slab_thickness_m": g.element("bottom_slab").dims["t"],
        "shaft_thickness_m": g.shaft_thickness_m,
        "raft_d_m": g.raft_d_m,
        "raft_thickness_m": g.raft_thickness_m,
        "freeboard_m": g.freeboard_m,
    }


def _run_once(
    geo_in: m2.GeometryInput,
    ag_g: float,
    soil_class: str,
    q10_kpa: float | None,
    q_adm_kpa: float,
    cfgs: Mapping[str, Any],
    fe: bool,
    out_dir: Path | None,
    times: dict[str, float],
) -> tuple[Any, ...]:
    def timed(module: str, func: Any, *args: Any, **kw: Any) -> Any:
        t0 = time.perf_counter()
        out = func(*args, **kw)
        times[module] = times.get(module, 0.0) + time.perf_counter() - t0
        return out

    geom, s2 = timed("M2", m2.run, geo_in, cfg=cfgs.get("geometry"))
    if isinstance(geom, m2.GroundGeometry):  # spec_M12 §1.2: rigid tank on the ground, no M4
        from hydra_etudes.m12_reservoir import ground_design, ground_foundation

        gcfg = cfgs.get("ground_tank") or load_config("ground_tank")
        k_g, s_ec8 = gcfg["lateral_stiffness_kn_m"], []
        if gcfg.get("ec8_4_periods", {}).get("use"):  # reservoir plan R6: EC8-4 A.3.2 periods
            from hydra_etudes.codes import bael91
            from hydra_etudes.m12_reservoir import ec8_tank

            mat = cfgs.get("materials") or load_config("materials")
            mats, _ = bael91.materials(mat=mat)
            rho = mat["water"]["unit_weight_kn_m3"] / 9.81 * 1000
            per, s_ec8 = ec8_tank.run(geom.Hw_m, geom.R_int_m, geom.e_wall_m, mats.Eij_mpa, rho,
                                      gcfg)  # fmt: skip
            k_g = per.K_eq_kn_m
        loads, s3 = timed("M3", m3.run, geom, ag_g=ag_g, soil_class=soil_class, q10_kpa=q10_kpa,
                          cfgs=cfgs, K_support_kn_m=k_g)  # fmt: skip
        s3 = [*s_ec8, *s3]
        rc, s5 = timed("M5", ground_design.design, geom, loads, cfgs=cfgs)
        fd, s6 = timed("M6", ground_foundation.run, geom, loads, q_adm_kpa, cfgs=cfgs)
        return geom, loads, None, rc, fd, [*s2, *s3, *s5, *s6]
    if isinstance(geom, m2.ColumnsGeometry):  # spec_M12 §1.1: frame stiffness fed to Housner
        from hydra_etudes.m12_reservoir import columns_foundation, columns_frame

        k_frame, s_k = timed("M4", columns_frame.lateral_stiffness, geom, cfgs=cfgs)
        loads, s3 = timed("M3", m3.run, geom, ag_g=ag_g, soil_class=soil_class, q10_kpa=q10_kpa,
                          cfgs=cfgs, K_support_kn_m=k_frame)  # fmt: skip
        st, s4 = timed("M4", m4.analyze_support, geom, loads, "columns", cfgs=cfgs, fe=fe)
        rc, s5 = timed("M5", m5.run, geom, loads, st, cfgs=cfgs)
        fd, s6 = timed("M6", columns_foundation.run, geom, loads, st, q_adm_kpa, cfgs=cfgs)
        return geom, loads, st, rc, fd, [*s2, *s3, *s_k, *s4, *s5, *s6]
    loads, s3 = timed(
        "M3", m3.run, geom, ag_g=ag_g, soil_class=soil_class, q10_kpa=q10_kpa, cfgs=cfgs
    )
    st, s4 = timed("M4", m4.analyze_support, geom, loads, out_dir=out_dir, cfgs=cfgs, fe=fe)
    rc, s5 = timed("M5", m5.run, geom, loads, st, cfgs=cfgs)
    fd, s6 = timed("M6", m6.run, geom, loads, q_adm_kpa, cfgs=cfgs)
    return geom, loads, st, rc, fd, [*s2, *s3, *s4, *s5, *s6]


def design_structure(
    geo_in: m2.GeometryInput,
    *,
    ag_g: float = 0.0,
    soil_class: str = "B",
    q10_kpa: float | None = None,
    q_adm_kpa: float | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
    out_dir: Path | None = None,
) -> DesignResult:
    t0 = time.perf_counter()
    cfgs = cfgs or {}
    rc_cfg = cfgs.get("rc_design") or load_config("rc_design")
    dl = rc_cfg["design_loop"]
    col_steps = (cfgs.get("columns") or load_config("columns"))["design_loop_steps"]
    grd_steps = (cfgs.get("ground_tank") or load_config("ground_tank"))["design_loop_steps"]
    col_steps = {**col_steps, **grd_steps}
    if q_adm_kpa is None:
        q_adm_kpa = (cfgs.get("foundation") or load_config("foundation"))["default_q_adm_kpa"]
    rec = Recorder("LOOP", "design loop (rc_design.yaml)")
    overrides: dict[str, float] = {}
    iterations: list[Iteration] = []
    converged = False
    times: dict[str, float] = {}
    for k in range(1, dl["max_iterations"] + 1):
        current = geo_in.model_copy(update=overrides)
        geom, loads, st, rc, fd, steps = _run_once(
            current, ag_g, soil_class, q10_kpa, q_adm_kpa, cfgs, False, None, times
        )
        dims = _dimensions(geom)
        failing = [s.id for s in steps if s.check is not None and not s.ok]
        changes: dict[str, float] = {}
        unmapped: list[str] = []
        mapping: tuple[tuple[str, str | None], ...] = DIMENSION_OF
        if isinstance(geom, m2.ColumnsGeometry):
            mapping = DIMENSION_OF_COLUMNS
        elif isinstance(geom, m2.GroundGeometry):
            mapping = DIMENSION_OF_GROUND
        for sid in failing:
            dim = next((d for p, d in mapping if sid.startswith(p)), None)
            if dim is None:
                unmapped.append(sid)
            elif dim not in changes:
                changes[dim] = round(dims[dim] + {**col_steps, **dl["steps"]}[dim], 6)
        raft_moved = abs(fd.raft_d_m - geom.raft_d_m) > 1e-9
        if raft_moved:
            changes["raft_d_m"] = fd.raft_d_m
        iterations.append(
            Iteration(
                iteration=k,
                dimensions=dims,
                failing=failing,
                unmapped=unmapped,
                changes=changes,
                raft=fd.iterations,
            )
        )
        dims_txt = ", ".join(f"{n} = {v:.2f}" for n, v in dims.items())
        rec.info(
            f"iter{k}",
            "9.7",
            f"Design iteration {k}",
            f"{dims_txt}; failing: {', '.join(failing) or 'none'}; changes: "
            f"{', '.join(f'{n} -> {v:.2f}' for n, v in changes.items()) or 'none'}",
        )
        if not failing and not raft_moved:
            converged = True
            break
        if unmapped and not (set(changes) - {"raft_d_m"}) and not raft_moved:
            break  # nothing left to increase
        overrides.update(changes)
    # final run with the full M4 (PyNite) on the last dimensions
    final_in = geo_in.model_copy(update=overrides) if not converged else current
    geom, loads, st, rc, fd, steps = _run_once(
        final_in, ag_g, soil_class, q10_kpa, q_adm_kpa, cfgs, True, out_dir, times
    )
    steps += m5.bar_checks([*rc.elements, *fd.steel], steps, rc_cfg)
    rec.info(
        "result",
        "9.7",
        "Design loop result",
        f"{'converged' if converged else 'NOT converged'} after {len(iterations)} "
        f"iteration(s) (max {dl['max_iterations']})",
    )
    return DesignResult(
        geometry=geom,
        loads=loads,
        structure=st,
        rc=rc,
        foundation=fd,
        iterations=iterations,
        converged=converged,
        steps=[*steps, *rec.steps],
        runtime_s=time.perf_counter() - t0,
        module_runtime_s=times,
    )


def verify_structure(
    geo_in: m2.GeometryInput,
    *,
    ag_g: float = 0.0,
    soil_class: str = "B",
    q10_kpa: float | None = None,
    q_adm_kpa: float | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> DesignResult:
    """One full pass M2 -> M6 (full M4, bar checks) on the given dimensions, without resizing:
    the check of a finished design under other inputs (M12 sensitivity, spec_M12 §0 step 9).
    M6 still finds the raft it needs (fd.raft_d_m): the caller compares it with the built one."""
    t0 = time.perf_counter()
    cfgs = cfgs or {}
    rc_cfg = cfgs.get("rc_design") or load_config("rc_design")
    if q_adm_kpa is None:
        q_adm_kpa = (cfgs.get("foundation") or load_config("foundation"))["default_q_adm_kpa"]
    times: dict[str, float] = {}
    geom, loads, st, rc, fd, steps = _run_once(
        geo_in, ag_g, soil_class, q10_kpa, q_adm_kpa, cfgs, True, None, times
    )
    steps += m5.bar_checks([*rc.elements, *fd.steel], steps, rc_cfg)
    return DesignResult(
        geometry=geom,
        loads=loads,
        structure=st,
        rc=rc,
        foundation=fd,
        iterations=[],
        converged=not any(s.check is not None and not s.ok for s in steps),
        steps=steps,
        runtime_s=time.perf_counter() - t0,
        module_runtime_s=times,
    )


def final_dimensions(design: DesignResult) -> dict[str, float]:
    """The dimensions of a finished design, as GeometryInput overrides."""
    return _dimensions(design.geometry)


def design_for_project(p: ProjectInput, **kw: Any) -> DesignResult:
    return design_structure(
        m2.GeometryInput.from_project(p),
        ag_g=p.seismic_ag_g,
        soil_class=p.soil_class,
        q10_kpa=p.wind_q_kpa,
        q_adm_kpa=p.soil_q_adm_kpa,
        **kw,
    )
