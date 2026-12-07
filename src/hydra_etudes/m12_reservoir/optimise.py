"""Variants, optimiser and sensitivity of a new reservoir (spec_M12 §0 steps 5-9, §3, step N6).
PROTOTYPE, not for construction.

`run(prelim)` takes the result of steps 1-4 (`preliminary.run`: need, levels, retained types) and:
- step 5, variants: per retained type, the axes of config/optimiser.yaml (Hw / D, start thicknesses,
  shaft diameter, columns layouts of M12.TYPE, bracing levels, foundation, base fixity, C25 / C30,
  FeE400 / FeE500); exhaustive grid when the product of the levels <= max_grid, else a Latin
  hypercube (numpy, seed of the config) + local refinement (one-level neighbours of the best
  compliant variants); the demo design (`default`) is always run;
- step 6, every variant = one full engine run: design loop M2-M6 with the full M4
  (`design_loop.design_structure`), durability N3 (`durability.run`), cost N5 (`cost.run`); no
  shortcut formula. Cache by input hash (memory + outputs folder, key = variant + inputs + config
  files + engine source); processes in parallel (`workers`, spawn: Windows safe);
- step 7-8, selection: compliant = converged and every check of the design and of the durability
  passes; ranking by life-cycle (or first) cost, top 20, Pareto front cost vs smallest structural
  margin, rejected variants counted by their first failing check (and every failing check),
  cheapest per type, finalists (top 3);
- step 9, sensitivity of the finalists: soil -25 %, ag + 0.05 g, wind + 20 % = the finished design
  re-checked by the engine (`design_loop.verify_structure`, no resizing; raft needed <= raft built)
  and, when it fails, designed again (cost change); prices +-20 % = re-priced (`cost.run`).
- the demo design (100 m3 shaft of `python -m hydra_etudes demo`) priced by `cost.run_project`.
Steps M12.OPT.* (note 12.5) and M12.SENS.* (12.6). Texts and coefficients: config/optimiser.yaml.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import multiprocessing as mp
import os
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict

from hydra_etudes import design_loop as dl
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import config_dir, load_config
from hydra_etudes.m1_hydraulics import HydraulicsResult
from hydra_etudes.trace import CalcStep, Recorder

SEC_OPT, SEC_SENS = "12.5", "12.6"
REF = "spec_M12 §0 étapes 5-9, §3 (optimiser.yaml, DEMO)"
REPO = Path(__file__).resolve().parents[3]
ELEVATED = ("shaft", "columns")
PHYSICAL_CASES = ("soil", "ag", "wind")
DC = "dC = (C1 - C0) / C0 * 100"
BLAS_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class Context(BaseModel):
    """What every variant of one project shares (inputs of the engine, M1 pipes)."""

    V_m3: float
    ag_g: float
    soil_class: str
    q10_kpa: float
    q_adm_kpa: float
    groundwater_depth_m: float
    n_cells: int
    tower_height_m: dict[str, float]  # elevated types
    burial_m: dict[str, float]  # ground types
    bracing_levels: int  # k of M12.TYPE (columns)
    bracing_levels_max: int
    hydraulics: HydraulicsResult


class Variant(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str
    params: dict[str, Any]

    @property
    def key(self) -> str:
        return json.dumps({"type": self.type, "params": self.params}, sort_keys=True)


class VariantResult(BaseModel):
    variant: Variant
    key: str
    label: str
    compliant: bool
    reason: str | None  # first failing check (or error / not converged), None if compliant
    failing: list[str]
    error: str | None = None
    first_cost: float | None = None
    lifecycle_cost: float | None = None
    cost_per_m3: float | None = None
    metric: float | None = None  # rank_by cost
    min_margin_pct: float | None = None  # structural checks (margin_prefixes)
    min_margin_id: str | None = None
    min_margin_all_pct: float | None = None  # every check
    n_steps: int = 0
    n_checks: int = 0
    converged: bool = False
    dims: dict[str, float] = {}
    D_m: float | None = None
    Hw_m: float | None = None
    concrete_m3: float | None = None
    steel_kg: float | None = None
    runtime_s: float = 0.0
    cached: bool = False


class SensitivityRow(BaseModel):
    finalist: int  # 1..3
    key: str
    case: str
    label: str
    passes: bool  # finished design, changed input, every check (or re-priced)
    failing: list[str]
    min_margin_pct: float | None
    raft_needed_m: float | None = None
    raft_built_m: float | None = None
    cost_base: float
    cost_new: float
    change_pct: float
    redesigned: bool  # cost_new = design loop run again
    note: str = ""


class DemoComparison(BaseModel):
    first_cost: float
    lifecycle_cost: float
    metric: float
    demo_variant_key: str | None
    demo_variant_compliant: bool | None
    demo_variant_reason: str | None
    best_key: str | None
    best_metric: float | None
    best_le_demo: bool
    saving_pct: float | None


class OptimiseResult(BaseModel):
    seed: int
    rank_by: str
    currency: str
    types: list[str]
    space: dict[str, dict[str, Any]]
    n_variants: int
    n_computed: int
    n_cached: int
    n_compliant: int
    n_rejected: int
    variants: list[VariantResult]
    ranking: list[str]
    pareto: list[str]
    rejected_by_reason: dict[str, int]
    failing_check_counts: dict[str, int]
    cheapest_per_type: dict[str, str | None]
    finalists: list[str]
    sensitivity: list[SensitivityRow]
    demo: DemoComparison | None
    speed: dict[str, float]

    def by_key(self, key: str) -> VariantResult:
        return next(v for v in self.variants if v.key == key)


# --------------------------------------------------------------------------- #
# Pure helpers (also used by the tests)
# --------------------------------------------------------------------------- #


def latin_hypercube(n_levels: Sequence[int], n: int, rng: np.random.Generator) -> list[tuple]:
    """n samples of level indices, one stratum of [0, 1) per sample on every axis."""
    cols = []
    for size in n_levels:
        u = (rng.permutation(n) + rng.random(n)) / n
        cols.append(np.minimum((u * size).astype(int), size - 1))
    return [tuple(int(c[i]) for c in cols) for i in range(n)]


def pareto_front(costs: Sequence[float], margins: Sequence[float]) -> list[int]:
    """Indices of the points not dominated (lower cost and higher margin are better): a point is
    dominated by another one with cost <= and margin >=, one of them strict."""
    c, m = np.asarray(costs, float), np.asarray(margins, float)
    out = []
    for i in range(len(c)):
        dom = (c <= c[i]) & (m >= m[i]) & ((c < c[i]) | (m > m[i]))
        if not dom.any():
            out.append(i)
    return sorted(out, key=lambda i: (c[i], -m[i]))


def neighbours(index: tuple[int, ...], n_levels: Sequence[int]) -> list[tuple[int, ...]]:
    """Level indices one step away on one axis."""
    out = []
    for a, size in enumerate(n_levels):
        for d in (-1, 1):
            j = index[a] + d
            if 0 <= j < size:
                out.append((*index[:a], j, *index[a + 1 :]))
    return out


def scale_prices(costs: Mapping[str, Any], keys: Iterable[str], f: float) -> dict[str, Any]:
    """costs.yaml with every listed price (a mapping: each of its values) multiplied by f."""
    out = copy.deepcopy(dict(costs))
    for dotted in keys:
        *path, last = dotted.split(".")
        node = out
        for p in path:
            node = node[p]
        v = node[last]
        node[last] = {k: x * f for k, x in v.items()} if isinstance(v, Mapping) else v * f
    return out


def first_reason(failing: Sequence[str], converged: bool, error: str | None) -> str | None:
    if error is not None:
        return "ERREUR"
    if failing:
        return failing[0]
    return None if converged else "LOOP.not_converged"


def rank(results: Iterable[VariantResult]) -> list[VariantResult]:
    """Compliant variants by cost, then larger margin, then key (deterministic)."""
    ok = [r for r in results if r.compliant and r.metric is not None]
    return sorted(ok, key=lambda r: (r.metric, -(r.min_margin_pct or 0.0), r.key))


# --------------------------------------------------------------------------- #
# Variant space
# --------------------------------------------------------------------------- #


def context(prelim: Any, cfgs: Mapping[str, Mapping[str, Any]] | None = None) -> Context:
    cfgs = cfgs or {}
    p, ty = prelim.project, prelim.types
    col = cfgs.get("columns") or load_config("columns")
    tower = {o.type: float(o.tower_height_m) for o in ty.options if o.tower_height_m is not None}
    burial = {o.type: float(o.burial_m) for o in ty.options if o.burial_m is not None}
    k = next((v.bracing_levels for v in ty.option("columns").columns_variants), 0)
    return Context(
        V_m3=prelim.need.V_adopted_m3,
        ag_g=float(p.value("ag_g")),
        soil_class=str(p.value("classe_sol")),
        q10_kpa=float(p.value("vent_q_kpa")),
        q_adm_kpa=float(p.value("sol_q_adm_kpa")),
        groundwater_depth_m=float(p.value("nappe_profondeur_m")),
        n_cells=int(prelim.need.n_cells),
        tower_height_m=tower,
        burial_m=burial,
        bracing_levels=int(k),
        bracing_levels_max=int(col["bracing_levels_max"]),
        hydraulics=prelim.need.hydraulics,
    )


def axes(t: str, prelim: Any, ocfg: Mapping[str, Any]) -> list[tuple[str, list[Any]]]:
    """Axes of one type (common axes, then the type's), columns layouts from M12.TYPE."""
    out = list(ocfg["common_axes"].items()) + list(ocfg["types"][t]["axes"].items())
    if t == "columns":
        lay = [v for v in prelim.types.option("columns").columns_variants if v.feasible]
        out[len(ocfg["common_axes"]) : len(ocfg["common_axes"])] = [
            ("n_columns", sorted({v.n_columns for v in lay})),
            ("columns_batter", sorted({v.batter for v in lay})),
        ]
    return [(name, list(levels)) for name, levels in out]


def _valid(t: str, params: Mapping[str, Any], prelim: Any) -> bool:
    if t != "columns":
        return True
    lay = prelim.types.option("columns").columns_variants
    return any(
        v.feasible and v.n_columns == params["n_columns"] and v.batter == params["columns_batter"]
        for v in lay
    )


def describe(v: Variant, ocfg: Mapping[str, Any]) -> str:
    lab = ocfg["labels"]
    parts = [lab["types"][v.type]]
    for k, x in v.params.items():
        parts.append(f"{lab['axes'].get(k, k)} {x:g}" if isinstance(x, float | int) else
                     f"{lab['axes'].get(k, k)} {x}")  # fmt: skip
    return " ; ".join(parts)


def variant_inputs(
    v: Variant, ctx: Context, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[m2.GeometryInput, dict[str, Any]]:
    """GeometryInput and config overrides (geometry, materials) of a variant."""
    base = dict(cfgs or {})
    q = v.params
    geo = copy.deepcopy(base.get("geometry") or load_config("geometry"))
    mat = copy.deepcopy(base.get("materials") or load_config("materials"))
    geo["hw_over_d"] = float(q["hw_over_d"])
    if "shaft_d_ext_ratio" in q:
        geo["shaft"]["d_ext_ratio"] = float(q["shaft_d_ext_ratio"])
    mat["bael91"]["concrete"]["fc28_mpa"] = float(q["fc28_mpa"])
    mat["bael91"]["steel"]["fe_mpa"] = float(q["fe_mpa"])
    kw: dict[str, Any] = {"V_m3": ctx.V_m3, "support_type": v.type, "e_wall_m": q["e_wall_m"]}
    for name in ("bottom_slab_thickness_m", "shaft_thickness_m", "raft_thickness_m",
                 "column_d_m", "column_foundation", "base_fixity", "n_columns"):  # fmt: skip
        if name in q:
            kw[name] = q[name]
    if v.type in ELEVATED:
        kw["tower_height_m"] = ctx.tower_height_m[v.type]
    if v.type == "columns":
        kw["columns_batter"] = float(q["columns_batter"])
        kw["bracing_levels"] = min(ctx.bracing_levels + int(q["bracing_extra"]),
                                   ctx.bracing_levels_max)  # fmt: skip
    if v.type in ("ground", "semi_buried"):
        kw.update(buried_depth_m=ctx.burial_m[v.type], groundwater_depth_m=ctx.groundwater_depth_m,
                  n_cells=ctx.n_cells)  # fmt: skip
    return m2.GeometryInput(**kw), {**base, "geometry": geo, "materials": mat}


# --------------------------------------------------------------------------- #
# One variant = one full engine run
# --------------------------------------------------------------------------- #


def _margin(
    steps: Iterable[CalcStep], prefixes: Sequence[str] | None
) -> tuple[float | None, str | None]:
    best: tuple[float, str] | None = None
    for s in steps:
        if s.check is None or s.check.margin_pct is None:
            continue
        if prefixes is not None and not s.id.startswith(tuple(prefixes)):
            continue
        if best is None or s.check.margin_pct < best[0]:
            best = (s.check.margin_pct, s.id)
    return (best[0], best[1]) if best else (None, None)


def evaluate(
    v: Variant,
    ctx: Context,
    ocfg: Mapping[str, Any],
    *,
    phys: Mapping[str, float] | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
    keep: bool = False,
) -> tuple[VariantResult, dict[str, Any]]:
    """Design loop + durability + cost of one variant. Returns (summary, objects): objects =
    {design, durability, cost, steps} when keep (else empty)."""
    from hydra_etudes.m12_reservoir import cost, durability

    t0 = time.perf_counter()
    ph = {"ag_g": ctx.ag_g, "q10_kpa": ctx.q10_kpa, "q_adm_kpa": ctx.q_adm_kpa, **(phys or {})}
    base = dict(key=v.key, variant=v, label=describe(v, ocfg))
    try:
        geo_in, vcfgs = variant_inputs(v, ctx, cfgs)
        design = dl.design_structure(geo_in, soil_class=ctx.soil_class, cfgs=vcfgs, **ph)
        dur, s_dur = durability.run(design, ctx.hydraulics, cfgs=vcfgs)
        cr, s_cost = cost.run(design, dur, cfgs=vcfgs)
    except Exception as exc:  # an engine error is a result of the variant (counted, shown)
        err = f"{type(exc).__name__}: {exc}"
        return VariantResult(**base, compliant=False, reason="ERREUR", failing=[], error=err,
                             runtime_s=time.perf_counter() - t0), {}  # fmt: skip
    steps = [*design.steps, *s_dur]
    checks = [s for s in steps if s.check is not None]
    failing = [s.id for s in checks if not s.ok]
    m, m_id = _margin(steps, ocfg["margin_prefixes"])
    m_all, _ = _margin(steps, None)
    reason = first_reason(failing, design.converged, None)
    g = design.geometry
    res = VariantResult(
        **base,
        compliant=reason is None,
        reason=reason,
        failing=failing,
        first_cost=cr.first_cost,
        lifecycle_cost=cr.lifecycle_cost,
        cost_per_m3=cr.cost_per_m3,
        metric=cr.lifecycle_cost if ocfg["rank_by"] == "lifecycle_cost" else cr.first_cost,
        min_margin_pct=m,
        min_margin_id=m_id,
        min_margin_all_pct=m_all,
        n_steps=len(steps) + len(s_cost),
        n_checks=len(checks),
        converged=design.converged,
        dims=dl.final_dimensions(design),
        D_m=g.D_m,
        Hw_m=g.Hw_m,
        concrete_m3=cr.concrete_m3,
        steel_kg=cr.steel_kg,
        runtime_s=time.perf_counter() - t0,
    )
    objs = {"design": design, "durability": dur, "cost": cr, "steps": [*steps, *s_cost],
            "cfgs": vcfgs} if keep else {}  # fmt: skip
    return res, objs


def _phys_case(case: str, ctx: Context, scfg: Mapping[str, Any]) -> dict[str, float]:
    if case == "soil":
        return {"q_adm_kpa": ctx.q_adm_kpa * scfg["soil_q_adm_factor"]}
    if case == "ag":
        return {"ag_g": ctx.ag_g + scfg["ag_add_g"]}
    if case == "wind":
        return {"q10_kpa": ctx.q10_kpa * scfg["wind_factor"]}
    raise ValueError(f"unknown sensitivity case {case!r}")


def check_case(
    v: Variant, dims: Mapping[str, float], case: str, ctx: Context, ocfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Finished design (final dimensions) re-checked under a changed input (no resizing); when it
    fails, the design loop is run again from the same variant (cost of a passing design)."""
    from hydra_etudes.m12_reservoir import durability

    ph = {"ag_g": ctx.ag_g, "q10_kpa": ctx.q10_kpa, "q_adm_kpa": ctx.q_adm_kpa,
          **_phys_case(case, ctx, ocfg["sensitivity"])}  # fmt: skip
    geo_in, vcfgs = variant_inputs(v, ctx)
    geo_in = geo_in.model_copy(update=dict(dims))
    design = dl.verify_structure(geo_in, soil_class=ctx.soil_class, cfgs=vcfgs, **ph)
    _, s_dur = durability.run(design, ctx.hydraulics, cfgs=vcfgs)
    steps = [*design.steps, *s_dur]
    failing = [s.id for s in steps if s.check is not None and not s.ok]
    m, _ = _margin(steps, ocfg["margin_prefixes"])
    out = {"case": case, "failing": failing, "min_margin_pct": m,
           "raft_needed_m": design.foundation.raft_d_m, "raft_built_m": float(dims["raft_d_m"]),
           "redesign": None}  # fmt: skip
    raft_ok = out["raft_needed_m"] <= out["raft_built_m"] + 1e-6
    if failing or not raft_ok:
        r, _ = evaluate(v, ctx, ocfg, phys=_phys_case(case, ctx, ocfg["sensitivity"]))
        out["redesign"] = r.model_dump(mode="json")
    return out


def reprice(v: Variant, ctx: Context, ocfg: Mapping[str, Any]) -> dict[str, Any]:
    """Cost (rank_by) of the variant with every price x each factor of sensitivity.price_factors
    (cost.run on the same design and durability)."""
    from hydra_etudes.m12_reservoir import cost

    scfg = ocfg["sensitivity"]
    _, obj = evaluate(v, ctx, ocfg, keep=True)
    if not obj:
        raise ValueError(f"reprice: the variant does not run ({v.key})")
    costs = obj["cfgs"].get("costs") or load_config("costs")
    out = []
    for f in scfg["price_factors"]:
        c2 = scale_prices(costs, scfg["price_keys"], float(f))
        cr, _ = cost.run(obj["design"], obj["durability"], cfgs={**obj["cfgs"], "costs": c2})
        out.append(cr.lifecycle_cost if ocfg["rank_by"] == "lifecycle_cost" else cr.first_cost)
    return {"metrics": out}


# --------------------------------------------------------------------------- #
# Cache and processes
# --------------------------------------------------------------------------- #


@cache
def _fingerprint(cfg_dir: str) -> str:
    """Hash of the config files and of the engine source: a cached result is reused only when
    neither changed."""
    h = hashlib.sha256()
    for folder, pattern in ((Path(cfg_dir), "*.yaml"), (REPO / "src" / "hydra_etudes", "**/*.py")):
        for f in sorted(folder.glob(pattern)):
            h.update(f.name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def cache_key(v: Variant, ctx: Context, ocfg: Mapping[str, Any]) -> str:
    data = {
        "variant": v.key,
        "ctx": ctx.model_dump(mode="json"),
        "rank_by": ocfg["rank_by"],
        "margin": list(ocfg["margin_prefixes"]),
        "engine": _fingerprint(str(config_dir())),
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


_MEMO: dict[str, VariantResult] = {}
_WORKER: dict[str, Any] = {}


def _init_worker(ctx_json: str, ocfg: Mapping[str, Any]) -> None:
    _WORKER["ctx"] = Context.model_validate_json(ctx_json)
    _WORKER["ocfg"] = ocfg


def _work(task: tuple[str, Any]) -> Any:
    kind, payload = task
    ctx, ocfg = _WORKER["ctx"], _WORKER["ocfg"]
    if kind == "variant":
        return evaluate(Variant(**payload), ctx, ocfg)[0].model_dump(mode="json")
    if kind == "price":
        return reprice(Variant(**payload), ctx, ocfg)
    v, dims, case = payload
    return check_case(Variant(**v), dims, case, ctx, ocfg)


class Runner:
    """Runs tasks in this process (workers = 1) or in a pool of spawned processes."""

    def __init__(self, ctx: Context, ocfg: Mapping[str, Any], workers: int) -> None:
        self.ctx, self.ocfg = ctx, ocfg
        self.workers = max(1, min(int(workers), os.cpu_count() or 1))
        self.pool: Any = None

    def __enter__(self) -> Runner:
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.pool is not None:
            self.pool.close()
            self.pool.join()

    def map(self, tasks: list[tuple[str, Any]]) -> list[Any]:
        if not tasks:
            return []
        if self.workers == 1 or len(tasks) == 1 and self.pool is None:
            _init_worker(self.ctx.model_dump_json(), self.ocfg)
            return [_work(t) for t in tasks]
        if self.pool is None:
            # one BLAS thread per process: the processes already share the cores
            blas = {k: str(self.ocfg.get("blas_threads", 1)) for k in BLAS_ENV}
            saved = {k: os.environ.get(k) for k in BLAS_ENV}
            os.environ.update(blas)
            try:
                self.pool = mp.get_context("spawn").Pool(
                    self.workers, initializer=_init_worker,
                    initargs=(self.ctx.model_dump_json(), dict(self.ocfg)),
                )  # fmt: skip
            finally:
                for k, x in saved.items():
                    if x is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = x
        return self.pool.map(_work, tasks, chunksize=1)


def _cache_dir(ocfg: Mapping[str, Any]) -> Path | None:
    c = ocfg.get("cache") or {}
    if not c.get("disk"):
        return None
    folder = Path(c["folder"])
    return folder if folder.is_absolute() else REPO / folder


def run_variants(
    variants: Sequence[Variant],
    runner: Runner,
    *,
    use_cache: bool = True,
    stats: dict[str, float] | None = None,
) -> list[VariantResult]:
    """Results of the variants in their order: memory / disk cache, else engine runs."""
    ctx, ocfg = runner.ctx, runner.ocfg
    folder = _cache_dir(ocfg) if use_cache else None
    keys = [cache_key(v, ctx, ocfg) for v in variants]
    out: dict[str, VariantResult] = {}
    todo: list[tuple[str, Variant]] = []
    for k, v in zip(keys, variants, strict=True):
        if k in out or any(k == t[0] for t in todo):
            continue
        hit = _MEMO.get(k) if use_cache else None
        if hit is None and folder is not None and (folder / f"{k}.json").is_file():
            hit = VariantResult.model_validate_json((folder / f"{k}.json").read_text("utf-8"))
        if hit is not None:
            out[k] = hit.model_copy(update={"cached": True})
        else:
            todo.append((k, v))
    # long runs first (columns frame) for a better share between the processes
    order = sorted(todo, key=lambda t: (t[1].type != "columns", t[0]))
    t0 = time.perf_counter()
    done = runner.map([("variant", v.model_dump(mode="json")) for _, v in order])
    if stats is not None:
        stats["compute_s"] = stats.get("compute_s", 0.0) + time.perf_counter() - t0
        stats["computed"] = stats.get("computed", 0) + len(order)
        stats["cached"] = stats.get("cached", 0) + len(out)
    for (k, _), d in zip(order, done, strict=True):
        r = VariantResult.model_validate(d)
        out[k] = r
        if use_cache:
            _MEMO[k] = r
            if folder is not None and r.error is None:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{k}.json").write_text(r.model_dump_json(), "utf-8")
    return [out[k] for k in keys]


# --------------------------------------------------------------------------- #
# Generation per type
# --------------------------------------------------------------------------- #


def _plan(t: str, prelim: Any, ocfg: Mapping[str, Any], rng: np.random.Generator) -> dict[str, Any]:
    ax = axes(t, prelim, ocfg)
    names = [a for a, _ in ax]
    sizes = [len(lv) for _, lv in ax]
    size = int(np.prod(sizes))
    tcfg = ocfg["types"][t]
    if size <= ocfg["max_grid"]:
        idx = list(itertools.product(*[range(s) for s in sizes]))
        method, refine = "grid", None
    else:
        idx = latin_hypercube(sizes, int(tcfg["lhs_samples"]), rng)
        method, refine = "lhs", tcfg["refine"]
    return {"axes": ax, "names": names, "sizes": sizes, "size": size, "method": method,
            "index": idx, "refine": refine}  # fmt: skip


def _variant(t: str, plan: Mapping[str, Any], index: tuple[int, ...]) -> Variant:
    params = {n: lv[i] for (n, lv), i in zip(plan["axes"], index, strict=True)}
    return Variant(type=t, params=params)


def _default_variant(t: str, plan: Mapping[str, Any], ocfg: Mapping[str, Any]) -> Variant:
    d = ocfg["default"]
    return Variant(type=t, params={n: d[n] for n in plan["names"]})


def _unique(items: Iterable[Variant]) -> list[Variant]:
    seen: set[str] = set()
    out = []
    for v in items:
        if v.key not in seen:
            seen.add(v.key)
            out.append(v)
    return out


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def optimiser_config(profile: str | None = None) -> dict[str, Any]:
    """config/optimiser.yaml; profile 'validation' = its reduced set (same code path)."""
    ocfg = load_config("optimiser")
    if profile == "validation":
        val = ocfg["validation"]
        ocfg["workers"] = val["workers"]
        ocfg["max_grid"] = val["max_grid"]
        ocfg["cache"] = val["cache"]
        ocfg["only_types"] = list(val["types"])
        ocfg["common_axes"] = val["common_axes"]
        for t, a in val["type_axes"].items():
            ocfg["types"][t]["axes"] = a
    elif profile is not None:
        raise ValueError(f"unknown optimiser profile {profile!r}")
    return ocfg


def run(
    prelim: Any,
    ocfg: Mapping[str, Any] | None = None,
    *,
    workers: int | None = None,
    use_cache: bool = True,
    sensitivity: bool = True,
    demo: bool = True,
    progress: Callable[[str], None] | None = None,
) -> tuple[OptimiseResult, list[CalcStep], dict[str, Any]]:
    """Steps 5-9 on the result of `preliminary.run`. Returns (result, steps, chosen) where steps =
    the full trace of the chosen variant (design, durability, cost) + M12.OPT + M12.SENS and chosen
    = its objects (design, durability, cost, cfgs), {} when no variant is compliant."""
    t_all = time.perf_counter()
    ocfg = dict(ocfg or optimiser_config())
    say = progress or (lambda _: None)
    ctx = context(prelim)
    rng = np.random.default_rng(int(ocfg["seed"]))
    types = [t for t in prelim.types.retained if t in ocfg.get("only_types", ocfg["types"])]
    stats: dict[str, float] = {}
    plans = {t: _plan(t, prelim, ocfg, rng) for t in types}
    results: dict[str, VariantResult] = {}
    by_type: dict[str, dict[str, float]] = {t: {} for t in types}
    with Runner(ctx, ocfg, workers or int(ocfg["workers"])) as runner:
        for t, pl in plans.items():
            first = [_default_variant(t, pl, ocfg), *(_variant(t, pl, i) for i in pl["index"])]
            first = [v for v in _unique(first) if _valid(t, v.params, prelim)]
            say(f"{ocfg['labels']['types'][t]} : {len(first)} variantes, "
                f"{runner.workers} processus")
            for r in run_variants(first, runner, use_cache=use_cache, stats=by_type[t]):
                results[r.key] = r
            # local refinement of a Latin hypercube: one-level neighbours of the best compliant
            ref = pl["refine"]
            for _ in range(int(ref["rounds"]) if ref else 0):
                best = [r for r in rank(results.values()) if r.variant.type == t][: ref["top_k"]]
                new: list[Variant] = []
                for r in best:
                    if any(r.variant.params[n] not in lv for n, lv in pl["axes"]):
                        continue  # the demo design off the levels: no neighbour
                    idx = tuple(lv.index(r.variant.params[n]) for n, lv in pl["axes"])
                    for j in neighbours(idx, pl["sizes"]):
                        v = _variant(t, pl, j)
                        if v.key not in results and _valid(t, v.params, prelim):
                            new.append(v)
                new = _unique(new)[: int(ref["max_new"])]
                if not new:
                    break
                say(f"affinage : {len(new)} variantes voisines")
                for r in run_variants(new, runner, use_cache=use_cache, stats=by_type[t]):
                    results[r.key] = r
        for st in by_type.values():
            for k, x in st.items():
                stats[k] = stats.get(k, 0.0) + x
        allres = list(results.values())
        ranked = rank(allres)
        fin = ranked[: int(ocfg["finalists"])]
        # sensitivity: physical cases in the processes, prices here
        sens_raw: list[dict[str, Any]] = []
        if sensitivity and fin:
            say(f"sensibilité des {len(fin)} finalistes")
            tasks = [("case", (r.variant.model_dump(mode="json"), r.dims, c))
                     for r in fin for c in PHYSICAL_CASES]  # fmt: skip
            tasks += [("price", r.variant.model_dump(mode="json")) for r in fin]
            sens_raw = runner.map(tasks)
    # chosen variant: full objects and trace (this process)
    chosen: dict[str, Any] = {}
    steps: list[CalcStep] = []
    if fin:
        _, chosen = evaluate(fin[0].variant, ctx, ocfg, keep=True)
        steps += chosen["steps"]
    rec = Recorder("M12", REF)
    cur = load_config("costs")["currency"]
    sens_rows = _sensitivity(rec, fin, sens_raw, ocfg, cur) if sensitivity and fin else []
    dem = _demo(rec, ranked, allres, ocfg, cur, say) if demo else None
    n_ok = len(ranked)
    rejected = [r for r in allres if not r.compliant]
    by_reason = Counter(r.reason or "?" for r in rejected)
    every = Counter(i for r in rejected for i in r.failing)
    pareto_idx = pareto_front([r.metric for r in ranked],
                              [r.min_margin_pct if r.min_margin_pct is not None else -1e9
                               for r in ranked])  # fmt: skip
    cheapest = {t: next((r.key for r in ranked if r.variant.type == t), None) for t in types}
    _opt_steps(rec, allres, ranked, rejected, by_reason, pareto_idx, cur, ocfg)
    total = time.perf_counter() - t_all
    comp = stats.get("compute_s", 0.0)
    speed = {
        "workers": float(runner.workers),
        "computed": float(stats.get("computed", 0)),
        "cached": float(stats.get("cached", 0)),
        "compute_s": comp,
        "variants_per_s": stats.get("computed", 0) / comp if comp > 0 else 0.0,
        "total_s": total,
    }
    for t, st in by_type.items():  # per type (a columns variant runs the 3D frame at each loop)
        if st.get("compute_s", 0.0) > 0 and st.get("computed", 0) > 0:
            speed[f"variants_per_s_{t}"] = st["computed"] / st["compute_s"]
            speed[f"computed_{t}"] = float(st["computed"])
    res = OptimiseResult(
        seed=int(ocfg["seed"]),
        rank_by=str(ocfg["rank_by"]),
        currency=cur,
        types=types,
        space={t: {"axes": dict(pl["axes"]), "size": pl["size"], "method": pl["method"],
                   "samples": len(pl["index"])} for t, pl in plans.items()},  # fmt: skip
        n_variants=len(allres),
        n_computed=int(stats.get("computed", 0)),
        n_cached=int(stats.get("cached", 0)),
        n_compliant=n_ok,
        n_rejected=len(rejected),
        variants=allres,
        ranking=[r.key for r in ranked[: int(ocfg["top_n"])]],
        pareto=[ranked[i].key for i in pareto_idx],
        rejected_by_reason=dict(sorted(by_reason.items(), key=lambda x: (-x[1], x[0]))),
        failing_check_counts=dict(sorted(every.items(), key=lambda x: (-x[1], x[0]))),
        cheapest_per_type=cheapest,
        finalists=[r.key for r in fin],
        sensitivity=sens_rows,
        demo=dem,
        speed=speed,
    )
    return res, [*steps, *rec.steps], chosen


def _opt_steps(rec: Recorder, allres: list[VariantResult], ranked: list[VariantResult],
               rejected: list[VariantResult], by_reason: Counter, pareto_idx: list[int],
               cur: str, ocfg: Mapping[str, Any]) -> None:  # fmt: skip
    rec("OPT.N", SEC_OPT, "Variantes calculées (calcul complet chacune)", "N = N_c + N_r",
        {"N_c": len(ranked), "N_r": len(rejected)}, lambda N_c, N_r: N_c + N_r, "-",
        "optimiser.yaml (grille / hypercube latin + affinage)")  # fmt: skip
    rec("OPT.N_rejected", SEC_OPT,
        "Variantes écartées, comptées par première vérification en échec",
        "N_r = sum(n_i)", {f"n_{i}": n for i, n in enumerate(by_reason.values())} or {"n": 0},
        lambda **a: sum(a.values()), "-",
        note="; ".join(f"{k} : {n}" for k, n in by_reason.most_common()))  # fmt: skip
    if not ranked:
        rec.info("OPT.best", SEC_OPT, "Variante retenue", "aucune variante conforme")
        return
    b = ranked[0]
    rec("OPT.best", SEC_OPT, "Coût de la variante retenue (classement)", "C* = min(C_i conformes)",
        {"C_min": b.metric}, lambda C_min: C_min, cur,
        f"optimiser.yaml rank_by = {ocfg['rank_by']}", note=b.label)  # fmt: skip
    rec("OPT.pareto", SEC_OPT, "Front de Pareto (coût, plus petite marge structurelle)",
        "n_P = nombre de variantes non dominées", {"n_P": len(pareto_idx)}, lambda n_P: n_P, "-",
        f"marge : vérifications {', '.join(ocfg['margin_prefixes'])}")  # fmt: skip


def _sensitivity(rec: Recorder, fin: list[VariantResult], raw: list[dict[str, Any]],
                 ocfg: Mapping[str, Any], cur: str) -> list[SensitivityRow]:  # fmt: skip
    scfg, lab = ocfg["sensitivity"], ocfg["labels"]["sensitivity"]
    rows: list[SensitivityRow] = []
    it = iter(raw)
    for i, r in enumerate(fin, start=1):
        base = float(r.metric)
        for case in PHYSICAL_CASES:
            d = next(it)
            raft_ok = d["raft_needed_m"] <= d["raft_built_m"] + 1e-6
            rec.check(f"SENS.F{i}.{case}.check_raft", SEC_SENS,
                      f"Finaliste {i}, {lab[case]} : radier nécessaire <= radier construit",
                      "D_nec <= D_c", d["raft_needed_m"], d["raft_built_m"] + 1e-6, "m",
                      "D_nec", "D_c")  # fmt: skip
            passes = not d["failing"] and raft_ok
            red = VariantResult.model_validate(d["redesign"]) if d["redesign"] else None
            new = base if passes else (red.metric if red and red.metric is not None else base)
            note = ""
            if not passes:
                note = ("en échec : " + ", ".join(d["failing"][:5] + ([] if raft_ok else
                        ["radier"])))  # fmt: skip
                if red is None or red.metric is None:
                    note += " ; nouveau dimensionnement impossible"
                elif not red.compliant:
                    note += f" ; nouveau dimensionnement non conforme ({red.reason})"
            chg = rec(f"SENS.F{i}.{case}.dC", SEC_SENS,
                      f"Finaliste {i}, {lab[case]} : variation du coût", DC,
                      {"C1": new, "C0": base}, lambda C1, C0: (C1 - C0) / C0 * 100, "%",
                      note=("conception inchangée, toutes les vérifications satisfaites" if passes
                            else note))  # fmt: skip
            rows.append(SensitivityRow(
                finalist=i, key=r.key, case=case, label=lab[case], passes=passes,
                failing=d["failing"], min_margin_pct=d["min_margin_pct"],
                raft_needed_m=d["raft_needed_m"], raft_built_m=d["raft_built_m"], cost_base=base,
                cost_new=new, change_pct=chg, redesigned=red is not None, note=note,
            ))  # fmt: skip
    # prices: re-priced design (checks unchanged)
    for i, r in enumerate(fin, start=1):
        d = next(it)
        for f, case, new in zip(scfg["price_factors"], ("price_low", "price_high"), d["metrics"],
                                strict=True):  # fmt: skip
            base = float(r.metric)
            chg = rec(f"SENS.F{i}.{case}.dC", SEC_SENS,
                      f"Finaliste {i}, {lab[case]} : variation du coût", DC,
                      {"C1": new, "C0": base}, lambda C1, C0: (C1 - C0) / C0 * 100, "%",
                      f"optimiser.yaml sensitivity.price_factors = {f}")  # fmt: skip
            rows.append(SensitivityRow(
                finalist=i, key=r.key, case=case, label=lab[case], passes=r.compliant, failing=[],
                min_margin_pct=r.min_margin_pct, cost_base=base, cost_new=new, change_pct=chg,
                redesigned=False, note="re-chiffrage, vérifications inchangées",
            ))  # fmt: skip
    return rows


def _demo(rec: Recorder, ranked: list[VariantResult], allres: list[VariantResult],
          ocfg: Mapping[str, Any], cur: str,
          say: Callable[[str], None]) -> DemoComparison:  # fmt: skip
    """The demo design (`python -m hydra_etudes demo`) priced with the same prices."""
    from hydra_etudes.m12_reservoir import cost as cost_mod
    from hydra_etudes.models import ProjectInput

    say("chiffrage de la conception de démonstration")
    p = ProjectInput(**load_config("ui_fr")["demo_project"])
    cr, _ = cost_mod.run_project(p)
    metric = cr.lifecycle_cost if ocfg["rank_by"] == "lifecycle_cost" else cr.first_cost
    dv = next((r for r in allres if r.variant.type == p.support_type and all(
        r.variant.params.get(k) == x for k, x in ocfg["default"].items()
        if k in r.variant.params)), None)  # fmt: skip
    best = ranked[0] if ranked else None
    rec("OPT.demo_cost", SEC_OPT, "Coût de la conception de démonstration (mêmes prix)",
        "C_demo = cost.run_project(démo)", {"C_demo": metric}, lambda C_demo: C_demo, cur,
        "config/ui_fr.yaml demo_project ; m12_reservoir.cost.run_project",
        note=f"premier établissement {cr.first_cost:.0f} {cur}, coût global "
             f"{cr.lifecycle_cost:.0f} {cur}")  # fmt: skip
    ok = False
    if best is not None:
        ok = rec.check("OPT.check_best_le_demo", SEC_OPT,
                       "Variante retenue au plus au coût de la conception de démonstration",
                       "C* <= C_demo", float(best.metric), float(metric), cur, "C*",
                       "C_demo")  # fmt: skip
    return DemoComparison(
        first_cost=cr.first_cost,
        lifecycle_cost=cr.lifecycle_cost,
        metric=metric,
        demo_variant_key=dv.key if dv else None,
        demo_variant_compliant=dv.compliant if dv else None,
        demo_variant_reason=dv.reason if dv else None,
        best_key=best.key if best else None,
        best_metric=best.metric if best else None,
        best_le_demo=ok,
        saving_pct=(metric - best.metric) / metric * 100 if best else None,
    )
