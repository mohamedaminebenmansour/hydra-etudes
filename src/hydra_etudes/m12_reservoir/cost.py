"""Cost model of a new reservoir (spec_M12 §2, step N5). PROTOTYPE, not for construction.

`run(design, dur)` takes a finished design (design_loop.DesignResult: elevated on a shaft, on
columns, ground or semi-buried) and its durability result (N3: waterstop length, puddle flanges
with DN, roof waterproofing area, ladder lengths) and records under M12.COST, note section 11.9:
- 11.9.1 quantities x unit prices: concrete and steel = M8 (`m8_quantities.quantities` and `cost`,
  called, with the price of the concrete class and steel grade of materials.yaml); formwork flat /
  curved per M2 element; lean concrete, excavation, backfill, spoil removal; roof waterproofing,
  internal coating, buried outer coating; waterstop; hydraulic sets and pipes per DN; ladders,
  hatches, railing; site installation % -> first cost;
- 11.9.2 life-cycle over N years: inspection, cleaning, crack repair allowance (% of the first cost
  per year from the smallest margin of the RC checks), renewals of the roof waterproofing and of the
  internal coating at k X < N years; present value with the discount rate (0 = simple sum) ->
  life-cycle cost; cost per m3 of useful volume;
- 11.9.3 steel ratio kg/m3 per element (M8 `steel_ratios`) against the typical ranges: remark in the
  note, no check (an unusual ratio is not a failure).
Every price and coefficient: costs.yaml `reservoir` (+ unit_prices of M8), all DEMO, TND.
Called by the M12 workflow only: the demo study keeps M8.COST unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes import m8_quantities as m8
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Element, Geometry, GroundGeometry
from hydra_etudes.m12_reservoir.durability import DurabilityResult
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
SEC = "11.9"
S_QTY, S_LCC, S_RATIO = (f"{SEC}.{i}" for i in range(1, 4))
REF = "spec_M12 §2 (costs.yaml reservoir, DEMO)"


# --------------------------------------------------------------------------- #
# Pure helpers (also used by the tests)
# --------------------------------------------------------------------------- #


def part_key(part: str) -> str:
    """M2 element -> config key: bracing_2 -> bracing; other names unchanged."""
    head, _, tail = part.rpartition("_")
    return head if tail.isdigit() and head else part


def price_by_dn(table: Mapping[Any, float], dn: int) -> float:
    """Price of the smallest DN of the table >= dn."""
    keys = sorted(int(k) for k in table)
    for k in keys:
        if k >= dn:
            return float(table[k])
    raise ValueError(f"costs.yaml: no price for DN {dn} (largest DN of the table: {keys[-1]})")


def renewal_years(every: int, years: int) -> list[int]:
    """Renewal times k X < N (none at the end of the study period)."""
    return list(range(every, years, every)) if every > 0 else []


def present_factor(times: Iterable[int], rate: float) -> float:
    """Sum of 1 / (1 + r)^t over the times (r = 0: the number of times)."""
    return sum((1.0 + rate) ** -t for t in times)


def crack_rate_pct(margin_pct: float, bands: list[Mapping[str, Any]]) -> float:
    """Crack repair allowance (% of the first cost per year) of the first band whose
    margin_below_pct is above the margin; the last band (null) has no limit."""
    for b in bands:
        lim = b["margin_below_pct"]
        if lim is None or margin_pct < lim:
            return float(b["rate_pct_per_year"])
    raise ValueError("costs.yaml crack_repair_bands: the last band must have margin_below_pct null")


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #


class CostItem(BaseModel):
    code: str
    label: str
    quantity: float
    unit: str
    unit_price: float
    amount: float


class RatioRow(BaseModel):
    part: str
    ratio_kg_m3: float
    min_kg_m3: float
    max_kg_m3: float
    in_range: bool


class LifeCycleItem(BaseModel):
    code: str
    label: str
    amount: float  # present value over the study period


class ReservoirCost(BaseModel):
    support_type: str
    currency: str
    V_useful_m3: float
    items: list[CostItem]
    works: float
    site_installation: float
    first_cost: float
    years: int
    discount_rate: float
    min_margin_pct: float
    crack_rate_pct: float
    lifecycle: list[LifeCycleItem]
    maintenance: float
    lifecycle_cost: float
    cost_per_m3: float
    lifecycle_cost_per_m3: float
    concrete_m3: float
    steel_kg: float
    ratios: list[RatioRow]
    ratio_total_kg_m3: float
    ratios_out_of_range: list[str]


# --------------------------------------------------------------------------- #
# Quantities
# --------------------------------------------------------------------------- #


def _formwork(rec: Recorder, el: Element, geom: Geometry) -> tuple[str, float]:
    """Formed faces of one M2 element -> ('flat' | 'curved', area m2)."""
    d, key = el.dims, part_key(el.name)
    r_int = geom.R_int_m
    if key == "roof" and geom.roof_type == "dome":
        kind, f, v, fn = "curved", "A = A_dome", {"A_dome": el.area_m2}, lambda A_dome: A_dome
    elif key in ("roof", "bottom_slab"):  # soffit of the slab over the tank
        kind, f, v, fn = "flat", "A = pi * D^2 / 4", {"D": geom.D_m}, lambda D: PI * D**2 / 4
    elif key in ("top_ring_beam", "bottom_ring_beam"):  # inner + outer faces
        kind, f, v = (
            "curved",
            "A = 2 * pi * (2 * R + b) * h",
            {"R": r_int, "b": d["b"], "h": d["h"]},
        )
        fn = lambda R, b, h: 2 * PI * (2 * R + b) * h  # noqa: E731
    elif key == "wall":
        kind, f, v = (
            "curved",
            "A = 2 * pi * (2 * R + e) * Hp",
            {"R": d["R_int"], "e": d["e"], "Hp": d["Hp"]},
        )
        fn = lambda R, e, Hp: 2 * PI * (2 * R + e) * Hp  # noqa: E731
    elif key == "shaft":
        kind, f, v = (
            "curved",
            "A = pi * (2 * Ds - 2 * t) * L",
            {"Ds": d["D_ext"], "t": d["t"], "L": d["L"]},
        )
        fn = lambda Ds, t, L: PI * (2 * Ds - 2 * t) * L  # noqa: E731
    elif key == "columns":
        kind, f, v = "curved", "A = n * pi * D * L", {"n": d["n"], "D": d["D"], "L": d["L"]}
        fn = lambda n, D, L: n * PI * D * L  # noqa: E731
    elif key in ("bracing", "radial_beams"):  # two sides + soffit
        kind, f, v = "flat", "A = (2 * h + b) * L", {"b": d["b"], "h": d["h"], "L": d["L"]}
        fn = lambda b, h, L: (2 * h + b) * L  # noqa: E731
    elif key == "tie_beams":  # two sides, cast on the blinding
        kind, f, v = "flat", "A = 2 * h * L", {"h": d["h"], "L": d["L"]}
        fn = lambda h, L: 2 * h * L  # noqa: E731
    elif key == "partition":
        kind, f, v = "flat", "A = 2 * L * Hp", {"L": d["L"], "Hp": d["Hp"]}
        fn = lambda L, Hp: 2 * L * Hp  # noqa: E731
    elif key == "raft":  # edge
        kind, f, v = "curved", "A = pi * D * t", {"D": d["D"], "t": d["t"]}
        fn = lambda D, t: PI * D * t  # noqa: E731
    elif key == "footings":  # four edges of each footing
        kind, f, v = "flat", "A = 4 * n * B * t", {"n": d["n"], "B": d["B"], "t": d["t"]}
        fn = lambda n, B, t: 4 * n * B * t  # noqa: E731
    elif key == "ring_raft":  # inner + outer edges
        kind, f, v = "curved", "A = 4 * pi * r * t", {"r": d["r"], "t": d["t"]}
        fn = lambda r, t: 4 * PI * r * t  # noqa: E731
    else:
        raise ValueError(f"cost: no formwork rule for the M2 element {el.name!r}")
    word = "plan" if kind == "flat" else "courbe"
    a = rec(
        f"COST.FORM.{el.name}",
        S_QTY,
        f"Coffrage {word} — {el.name.replace('_', ' ')}",
        f,
        v,
        fn,
        "m2",
        "M2 dimensions (faces coffrées)",
    )
    return kind, a


def _plan_area(el: Element) -> float | None:
    """Plan area of a foundation element (for the blinding), None for the others."""
    key = part_key(el.name)
    if key in ("raft", "footings", "ring_raft"):
        return el.area_m2
    if key == "tie_beams":
        return el.dims["b"] * el.dims["L"]
    return None


def _earthworks(
    rec: Recorder, geom: Geometry, rc: Mapping[str, Any]
) -> tuple[float, float, float, float]:
    """Lean concrete, excavation, backfill and spoil volumes (m3)."""
    t_l, w = rc["lean_concrete_thickness_m"], rc["excavation_margin_m"]
    found = [el for el in geom.elements if el.group == "foundation"]
    a_lean = rec(
        "COST.EARTH.A_lean",
        S_QTY,
        "Surface du béton de propreté",
        "A = sum(A_plan)",
        {f"A_{el.name}": _plan_area(el) or 0.0 for el in found},
        lambda **a: sum(a.values()),
        "m2",
        "M2 foundation elements",
    )
    v_lean = rec(
        "COST.EARTH.V_lean",
        S_QTY,
        "Volume du béton de propreté",
        "V = A * t_l",
        {"A": a_lean, "t_l": t_l},
        lambda A, t_l: A * t_l,
        "m3",
        "costs.yaml reservoir.lean_concrete_thickness_m",
    )
    v_exc = {}
    for el in found:
        d, key, h = el.dims, part_key(el.name), -el.z_bottom_m
        if key == "raft":
            f, v = (
                "V = pi * (D + 2 * w)^2 / 4 * (h + t_l)",
                {"D": d["D"], "w": w, "h": h, "t_l": t_l},
            )
            fn = lambda D, w, h, t_l: PI * (D + 2 * w) ** 2 / 4 * (h + t_l)  # noqa: E731
        elif key == "footings":
            f, v = (
                "V = n * (B + 2 * w)^2 * (h + t_l)",
                {"n": d["n"], "B": d["B"], "w": w, "h": h, "t_l": t_l},
            )
            fn = lambda n, B, w, h, t_l: n * (B + 2 * w) ** 2 * (h + t_l)  # noqa: E731
        elif key == "ring_raft":
            f = "V = 2 * pi * r * (b + 2 * w) * (h + t_l)"
            v = {"r": d["r"], "b": d["w"], "w": w, "h": h, "t_l": t_l}
            fn = lambda r, b, w, h, t_l: 2 * PI * r * (b + 2 * w) * (h + t_l)  # noqa: E731
        elif key == "tie_beams":
            f, v = (
                "V = (b + 2 * w) * L * (h + t_l)",
                {"b": d["b"], "w": w, "L": d["L"], "h": h, "t_l": t_l},
            )
            fn = lambda b, w, L, h, t_l: (b + 2 * w) * L * (h + t_l)  # noqa: E731
        else:
            raise ValueError(f"cost: no excavation rule for the M2 element {el.name!r}")
        v_exc[f"V_{el.name}"] = rec(
            f"COST.EARTH.exc_{el.name}",
            S_QTY,
            f"Fouille — {el.name.replace('_', ' ')} (parois verticales)",
            f,
            v,
            fn,
            "m3",
            "M2 dimensions, costs.yaml excavation_margin_m",
        )
    v_ex = rec(
        "COST.EARTH.V_exc",
        S_QTY,
        "Volume des fouilles",
        "V_f = sum(V_i)",
        v_exc,
        lambda **a: sum(a.values()),
        "m3",
    )
    buried = {
        f"V_{el.name}": el.volume_m3
        * max(0.0, min(0.0, el.z_top_m) - el.z_bottom_m)
        / (el.z_top_m - el.z_bottom_m)
        for el in geom.elements
        if el.z_bottom_m < 0.0 and el.z_top_m > el.z_bottom_m
    }
    v_conc = rec(
        "COST.EARTH.V_conc_buried",
        S_QTY,
        "Béton sous le terrain naturel",
        "V_b = sum(V_i * h_enterré / h_i)",
        buried,
        lambda **a: sum(a.values()),
        "m3",
        "M2 elements, z = 0 au sol",
    )
    v_void = rec(
        "COST.EARTH.V_void",
        S_QTY,
        "Volume intérieur de la cuve sous le terrain naturel",
        "V_v = pi * R^2 * max(0, -z_fond)",
        {"R": geom.R_int_m, "z_fond": geom.z_floor_m},
        lambda R, z_fond: PI * R**2 * max(0.0, -z_fond),
        "m3",
        "M2 levels",
    )
    v_spoil = rec(
        "COST.EARTH.V_spoil",
        S_QTY,
        "Déblais excédentaires (volume occupé sous le sol)",
        "V_e = min(V_b + V_l + V_v, V_f)",
        {"V_b": v_conc, "V_l": v_lean, "V_v": v_void, "V_f": v_ex},
        lambda V_b, V_l, V_v, V_f: min(V_b + V_l + V_v, V_f),
        "m3",
    )
    v_back = rec(
        "COST.EARTH.V_backfill",
        S_QTY,
        "Remblai compacté",
        "V_r = V_f - V_e",
        {"V_f": v_ex, "V_e": v_spoil},
        lambda V_f, V_e: V_f - V_e,
        "m3",
    )
    return v_lean, v_ex, v_back, v_spoil


def _wet_areas(rec: Recorder, geom: Geometry) -> tuple[float, float]:
    """Wet faces (internal coating, cleaning) and buried outer face of the wall (m2)."""
    wall = geom.element("wall")
    parts = [el for el in geom.elements if el.name == "partition"]
    l_p = parts[0].dims["L"] if parts else 0.0
    a_wet = rec(
        "COST.WP.A_wet",
        S_QTY,
        "Surfaces mouillées (voile, fond, voile de séparation)",
        "A_m = pi * D * Hp + pi * D^2 / 4 + 2 * L_p * Hp",
        {"D": geom.D_m, "Hp": geom.Hp_m, "L_p": l_p},
        lambda D, Hp, L_p: PI * D * Hp + PI * D**2 / 4 + 2 * L_p * Hp,
        "m2",
        "M2 dimensions",
    )
    a_bur = rec(
        "COST.WP.A_buried",
        S_QTY,
        "Face extérieure enterrée du voile",
        "A_e = pi * D_ext * max(0, min(0, z_t) - z_b)",
        {"D_ext": geom.D_ext_m, "z_t": wall.z_top_m, "z_b": wall.z_bottom_m},
        lambda D_ext, z_t, z_b: PI * D_ext * max(0.0, min(0.0, z_t) - z_b),
        "m2",
        "M2 levels",
    )
    return a_wet, a_bur


def _cells(geom: Geometry) -> int:
    return geom.n_cells if isinstance(geom, GroundGeometry) else 1


def _results_for_m8(design: Any, mat: Mapping[str, Any]) -> dict[str, Any]:
    """The part of StudyResult.results that M8 reads, from a DesignResult."""
    return {
        "hypotheses": {"concrete_unit_weight_kn_m3": mat["concrete"]["unit_weight_kn_m3"]},
        "M2": design.geometry.model_dump(mode="json"),
        "M5": design.rc.model_dump(mode="json"),
        "M6": design.foundation.model_dump(mode="json"),
    }


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def run(
    design: Any,
    dur: DurabilityResult,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[ReservoirCost, list[CalcStep]]:
    """First cost, life-cycle cost, cost per m3 and steel ratios of a finished design."""
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    ccfg, mat = cfg("costs"), cfg("materials")
    rc, cur, base = ccfg["reservoir"], ccfg["currency"], ccfg["unit_prices"]
    geom: Geometry = design.geometry
    kind = geom.support_type
    rec = Recorder("M12", REF)
    items: list[CostItem] = []

    def item(code: str, label: str, q: float, unit: str, p: float, ref: str) -> None:
        amount = rec(
            f"COST.{code}",
            S_QTY,
            f"Coût — {label}",
            "C = q * p",
            {"q": q, "p": p},
            lambda q, p: q * p,
            cur,
            f"costs.yaml reservoir (DEMO), {ref}",
        )
        items.append(
            CostItem(code=code, label=label, quantity=q, unit=unit, unit_price=p, amount=amount)
        )

    # concrete and steel: M8 with the price of the class / grade
    fc28 = mat["bael91"]["concrete"]["fc28_mpa"]
    fe = mat["bael91"]["steel"]["fe_mpa"]
    ex_c, ex_s = rc["concrete_class_extra_per_m3"], rc["steel_grade_extra_per_kg"]
    if int(fc28) not in ex_c or int(fe) not in ex_s:
        raise ValueError(f"costs.yaml reservoir: no price for fc28 {fc28} MPa or fe {fe} MPa")
    p_c = rec(
        "COST.p_concrete",
        S_QTY,
        f"Prix du béton armé, fc28 = {fc28:g} MPa",
        "p_c = p_C25 + dp_c",
        {"p_C25": base["concrete_per_m3"], "dp_c": ex_c[int(fc28)]},
        lambda p_C25, dp_c: p_C25 + dp_c,
        f"{cur}/m3",
        "costs.yaml unit_prices.concrete_per_m3 + reservoir.concrete_class_extra_per_m3",
    )
    p_s = rec(
        "COST.p_steel",
        S_QTY,
        f"Prix de l'acier HA, fe = {fe:g} MPa",
        "p_s = p_FeE400 + dp_s",
        {"p_FeE400": base["steel_per_kg"], "dp_s": ex_s[int(fe)]},
        lambda p_FeE400, dp_s: p_FeE400 + dp_s,
        f"{cur}/kg",
        "costs.yaml unit_prices.steel_per_kg + reservoir.steel_grade_extra_per_kg",
    )
    q = m8.quantities(_results_for_m8(design, mat))
    r8, s8 = m8.cost(
        q, {"currency": cur, "unit_prices": {"concrete_per_m3": p_c, "steel_per_kg": p_s}}
    )
    items.append(
        CostItem(
            code="concrete",
            label="Béton armé (M8)",
            quantity=q.concrete_m3,
            unit="m3",
            unit_price=p_c,
            amount=r8.cost_concrete,
        )
    )
    items.append(
        CostItem(
            code="steel",
            label="Acier HA (M8)",
            quantity=q.steel_kg,
            unit="kg",
            unit_price=p_s,
            amount=r8.cost_steel,
        )
    )

    # formwork
    areas = {"flat": {}, "curved": {}}
    for el in geom.elements:
        k, a = _formwork(rec, el, geom)
        areas[k][f"A_{el.name}"] = a
    for k, word in (("flat", "plan"), ("curved", "courbe")):
        a_tot = rec(
            f"COST.FORM.A_{k}",
            S_QTY,
            f"Coffrage {word}, total",
            "A = sum(A_i)",
            areas[k],
            lambda **a: sum(a.values()),
            "m2",
        )
        item(
            f"formwork_{k}",
            f"coffrage {word}",
            a_tot,
            "m2",
            rc[f"formwork_{k}_per_m2"],
            f"formwork_{k}_per_m2",
        )

    # earthworks and blinding
    v_lean, v_ex, v_back, v_spoil = _earthworks(rec, geom, rc)
    item(
        "lean_concrete",
        "béton de propreté",
        v_lean,
        "m3",
        rc["lean_concrete_per_m3"],
        "lean_concrete_per_m3",
    )
    item("excavation", "fouilles", v_ex, "m3", rc["excavation_per_m3"], "excavation_per_m3")
    item("backfill", "remblai compacté", v_back, "m3", rc["backfill_per_m3"], "backfill_per_m3")
    item(
        "spoil",
        "évacuation des déblais",
        v_spoil,
        "m3",
        rc["spoil_removal_per_m3"],
        "spoil_removal_per_m3",
    )

    # waterproofing and joints
    a_wet, a_bur = _wet_areas(rec, geom)
    item(
        "roof_waterproofing",
        "étanchéité de la toiture",
        dur.roof_waterproofing_m2,
        "m2",
        rc["roof_waterproofing_per_m2"],
        "M12.DUR.ROOF.A_etanch",
    )
    item(
        "internal_coating",
        "enduit étanche intérieur",
        a_wet,
        "m2",
        rc["internal_coating_per_m2"],
        "internal_coating_per_m2",
    )
    if a_bur > 0:
        item(
            "buried_coating",
            "protection de la face enterrée",
            a_bur,
            "m2",
            rc["buried_coating_per_m2"],
            "buried_coating_per_m2",
        )
    item(
        "waterstop",
        "joints waterstop",
        dur.waterstop_total_m,
        "m",
        rc["waterstop_per_m"],
        "M12.DUR.JOINT (longueurs)",
    )

    # hydraulic equipment and pipes (one set per puddle flange)
    l_pipe = rec(
        "COST.EQ.L_pipe",
        S_QTY,
        "Longueur d'une conduite (cuve -> regard au pied)",
        "L = max(z_fond, 0) + L_0",
        {"z_fond": geom.z_floor_m, "L_0": rc["pipe_extra_length_m"]},
        lambda z_fond, L_0: max(z_fond, 0.0) + L_0,
        "m",
        "M2 levels, costs.yaml pipe_extra_length_m",
    )
    for f in dur.puddle_flanges:
        item(
            f"EQ.set_{f.role}",
            f"équipement {f.role} DN {f.DN_mm}",
            float(f.count),
            "u",
            price_by_dn(rc["equipment_set_per_DN"], f.DN_mm),
            "equipment_set_per_DN",
        )
        item(
            f"EQ.pipe_{f.role}",
            f"conduite {f.role} DN {f.DN_mm}",
            f.count * l_pipe,
            "m",
            price_by_dn(rc["pipe_per_m_per_DN"], f.DN_mm),
            "pipe_per_m_per_DN",
        )

    # access
    n_c = _cells(geom)
    l_lad = rec(
        "COST.ACC.L_ladder",
        S_QTY,
        "Longueur des échelles",
        "L = n_c * L_in + L_out",
        {"n_c": n_c, "L_in": dur.ladder_inside_m, "L_out": dur.ladder_outside_m},
        lambda n_c, L_in, L_out: n_c * L_in + L_out,
        "m",
        "M12.DUR.ACCESS.L_in, L_out",
    )
    item("ladders", "échelles", l_lad, "m", rc["ladder_per_m"], "ladder_per_m")
    item("hatches", "trappes d'accès", float(n_c), "u", rc["hatch_each"], "hatch_each")
    ring = geom.element("top_ring_beam")
    l_rail = rec(
        "COST.ACC.L_railing",
        S_QTY,
        "Garde-corps en rive de toiture",
        "L = pi * (D + 2 * b)",
        {"D": geom.D_m, "b": ring.dims["b"]},
        lambda D, b: PI * (D + 2 * b),
        "m",
        "M2 top ring beam",
    )
    item("railing", "garde-corps", l_rail, "m", rc["railing_per_m"], "railing_per_m")

    works = rec(
        "COST.works",
        S_QTY,
        "Total des travaux",
        "S = sum(C_i)",
        {f"C_{i.code.replace('.', '_')}": i.amount for i in items},
        lambda **a: sum(a.values()),
        cur,
    )
    site = rec(
        "COST.site",
        S_QTY,
        "Installation de chantier",
        "C_i = S * k_i / 100",
        {"S": works, "k_i": rc["site_installation_pct"]},
        lambda S, k_i: S * k_i / 100,
        cur,
        "costs.yaml reservoir.site_installation_pct",
    )
    first = rec(
        "COST.first",
        S_QTY,
        "Coût de premier établissement",
        "C_0 = S + C_i",
        {"S": works, "C_i": site},
        lambda S, C_i: S + C_i,
        cur,
        note="Prix DEMO (costs.yaml), hors taxes, hors études et imprévus.",
    )

    # life-cycle
    lc = rc["lifecycle"]
    n, r = int(lc["years"]), float(lc["discount_rate"])
    f_an = rec(
        "LCC.f_annual",
        S_LCC,
        "Facteur d'actualisation des dépenses annuelles",
        "F = sum((1 + r)^-t, t = 1..N)",
        {"N": n, "r": r},
        lambda N, r: present_factor(range(1, N + 1), r),
        "-",
        "costs.yaml reservoir.lifecycle years, discount_rate",
        note="r = 0: somme simple (F = N).",
    )
    mc = lc["margin_checks"]
    margins = [
        (s.check.margin_pct, s.id)
        for s in design.steps
        if s.check is not None
        and s.check.margin_pct is not None
        and s.id.startswith(mc["prefix"])
        and s.id.endswith(tuple(mc["suffixes"]))
    ]
    if not margins:
        raise ValueError(
            "cost: no cracking check with a margin (costs.yaml lifecycle.margin_checks)"
        )
    m_min, m_id = min(margins)
    m_min = rec(
        "LCC.margin_min",
        S_LCC,
        "Plus petite marge des vérifications de fissuration",
        "m_min = min(marge_i)",
        {"m_min": m_min},
        lambda m_min: m_min,
        "%",
        "design checks " + mc["prefix"] + "* " + ", ".join(mc["suffixes"]),
        note=f"atteinte par {m_id}",
    )
    rate = rec(
        "LCC.crack_rate",
        S_LCC,
        "Provision annuelle pour réparation de fissures",
        "k_f = bande(m_min)",
        {"m_min": m_min},
        lambda m_min: crack_rate_pct(m_min, lc["crack_repair_bands"]),
        "%/an",
        "costs.yaml reservoir.lifecycle.crack_repair_bands",
    )
    life: list[LifeCycleItem] = []

    def annual(code: str, label: str, per_year: float) -> None:
        pv = rec(
            f"LCC.{code}",
            S_LCC,
            f"Coût actualisé — {label}",
            "C = c_an * F",
            {"c_an": per_year, "F": f_an},
            lambda c_an, F: c_an * F,
            cur,
        )
        life.append(LifeCycleItem(code=code, label=label, amount=pv))

    c_insp = rec(
        "LCC.inspection_year",
        S_LCC,
        "Inspection annuelle",
        "c = c_insp",
        {"c_insp": lc["inspection_per_year"][kind]},
        lambda c_insp: c_insp,
        cur,
        f"costs.yaml reservoir.lifecycle.inspection_per_year.{kind}",
    )
    annual("inspection", "inspections", c_insp)
    c_cl = rec(
        "LCC.cleaning_year",
        S_LCC,
        "Nettoyage et désinfection par an",
        "c = n_n * p_n * A_m",
        {"n_n": lc["cleanings_per_year"], "p_n": lc["cleaning_per_m2"], "A_m": a_wet},
        lambda n_n, p_n, A_m: n_n * p_n * A_m,
        cur,
        "costs.yaml reservoir.lifecycle",
    )
    annual("cleaning", "nettoyages", c_cl)
    c_cr = rec(
        "LCC.crack_year",
        S_LCC,
        "Réparation de fissures par an",
        "c = k_f / 100 * C_0",
        {"k_f": rate, "C_0": first},
        lambda k_f, C_0: k_f / 100 * C_0,
        cur,
    )
    annual("crack_repair", "réparations de fissures", c_cr)
    by_code = {i.code: i.amount for i in items}
    for code, key, label in (
        ("roof_waterproofing", "roof_waterproofing_every_years", "réfection de l'étanchéité"),
        ("internal_coating", "internal_coating_every_years", "réfection de l'enduit intérieur"),
    ):
        times = renewal_years(int(lc[key]), n)
        f_r = rec(
            f"LCC.f_{code}",
            S_LCC,
            f"Facteur des renouvellements — {label}",
            "F_r = sum((1 + r)^-t, t = k X < N)",
            {"X": int(lc[key]), "N": n, "r": r},
            lambda X, N, r: present_factor(renewal_years(X, N), r),
            "-",
            f"costs.yaml reservoir.lifecycle.{key}",
            note=f"t = {', '.join(map(str, times)) or 'aucun'} ans",
        )
        pv = rec(
            f"LCC.{code}",
            S_LCC,
            f"Coût actualisé — {label}",
            "C = C_1 * F_r",
            {"C_1": by_code[code], "F_r": f_r},
            lambda C_1, F_r: C_1 * F_r,
            cur,
        )
        life.append(LifeCycleItem(code=f"renew_{code}", label=label, amount=pv))
    maint = rec(
        "LCC.maintenance",
        S_LCC,
        f"Entretien sur {n} ans (valeur actualisée)",
        "C_e = sum(C_j)",
        {f"C_{x.code}": x.amount for x in life},
        lambda **a: sum(a.values()),
        cur,
    )
    lcc = rec(
        "LCC.total",
        S_LCC,
        f"Coût global sur {n} ans",
        "C_g = C_0 + C_e",
        {"C_0": first, "C_e": maint},
        lambda C_0, C_e: C_0 + C_e,
        cur,
    )
    v = geom.V_useful_m3
    c_m3 = rec(
        "COST.per_m3",
        S_LCC,
        "Coût de premier établissement par m3 utile",
        "c = C_0 / V",
        {"C_0": first, "V": v},
        lambda C_0, V: C_0 / V,
        f"{cur}/m3",
        "M2 V_useful",
    )
    g_m3 = rec(
        "LCC.per_m3",
        S_LCC,
        "Coût global par m3 utile",
        "c_g = C_g / V",
        {"C_g": lcc, "V": v},
        lambda C_g, V: C_g / V,
        f"{cur}/m3",
        "M2 V_useful",
    )

    # steel ratios (M8) against the typical ranges: remark, no check
    rows8, total8, s_ratio = m8.steel_ratios(q)
    ranges = rc["steel_ratio_range_kg_m3"]
    ratios: list[RatioRow] = []
    for part, value in [*((x.part, x.ratio_kg_m3) for x in rows8), ("total", total8)]:
        lo, hi = ranges[part_key(part)]
        ok = lo <= value <= hi
        verdict = (
            "dans la fourchette usuelle"
            if ok
            else "HORS de la fourchette usuelle : à examiner (remarque, sans vérification)"
        )
        rec(
            f"COST.RATIO.{part}",
            S_RATIO,
            f"Taux d'acier — {part.replace('_', ' ')}",
            "rho = rho_M8 ; [rho_min, rho_max]",
            {"rho_M8": value, "rho_min": lo, "rho_max": hi},
            lambda rho_M8, rho_min, rho_max: rho_M8,
            "kg/m3",
            "M8.RATIO, costs.yaml reservoir.steel_ratio_range_kg_m3",
            note=verdict,
        )
        ratios.append(
            RatioRow(part=part, ratio_kg_m3=value, min_kg_m3=lo, max_kg_m3=hi, in_range=ok)
        )

    result = ReservoirCost(
        support_type=kind,
        currency=cur,
        V_useful_m3=v,
        items=items,
        works=works,
        site_installation=site,
        first_cost=first,
        years=n,
        discount_rate=r,
        min_margin_pct=m_min,
        crack_rate_pct=rate,
        lifecycle=life,
        maintenance=maint,
        lifecycle_cost=lcc,
        cost_per_m3=c_m3,
        lifecycle_cost_per_m3=g_m3,
        concrete_m3=q.concrete_m3,
        steel_kg=q.steel_kg,
        ratios=ratios,
        ratio_total_kg_m3=total8,
        ratios_out_of_range=[x.part for x in ratios if not x.in_range],
    )
    return result, [*s8, *s_ratio, *rec.steps]


def run_project(
    p: ProjectInput, *, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[ReservoirCost, list[CalcStep]]:
    """Cost of the design of a ProjectInput (e.g. the demo tank, the N6 baseline): design loop,
    M1 pipes, durability (N3), then `run` with the same prices."""
    from hydra_etudes import design_loop as dl
    from hydra_etudes import m1_hydraulics as m1
    from hydra_etudes.m12_reservoir import durability

    design = dl.design_for_project(p, cfgs=cfgs)
    hyd = m1.run(m1.HydraulicsInput.from_project(p))[0]
    dur = durability.run(design, hyd, cfgs=cfgs)[0]
    return run(design, dur, cfgs=cfgs)
