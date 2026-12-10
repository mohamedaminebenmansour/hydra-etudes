"""Registry: reference "module" string -> adapter(inputs) -> dict of computed values.

An adapter takes the `inputs` mapping of a reference block and returns a dict
whose keys match the block's `expected` keys. A module mapped to `None` (or
absent) is reported as NOT IMPLEMENTED (grey). An adapter may also raise
NotImplementedError, with the same effect. A key the adapter does not return is
also NOT IMPLEMENTED for that key.

An expected entry `{source: "<file> <column>", tol, status}` (values in a data file, ref_07) is
expanded into one item per row by `source_reader(module)`; without reader it stays grey.
"""

from __future__ import annotations

import copy
import csv
import re
from collections.abc import Callable, Mapping
from functools import cache
from pathlib import Path
from typing import Any

from hydra_etudes import m1_hydraulics
from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config

Adapter = Callable[[Mapping[str, Any]], dict[str, Any]]


def _reject_unknown(inputs: Mapping[str, Any], known: set[str], module: str) -> None:
    unknown = set(inputs) - known
    if unknown:
        raise ValueError(f"{module}: unknown input keys {sorted(unknown)}")


# --------------------------------------------------------------------------- #
# M5 materials (ref_01, ref_02 'materials')
# --------------------------------------------------------------------------- #

# reference input key -> path in config/materials.yaml
_MATERIAL_KEYS: dict[str, tuple[str, ...]] = {
    "fc28_mpa": ("bael91", "concrete", "fc28_mpa"),
    "fe_mpa": ("bael91", "steel", "fe_mpa"),
    "eta": ("eta",),
    "gamma_b": ("gamma_b", "durable"),
    "gamma_b_acc": ("gamma_b", "accidental"),
    "gamma_s": ("gamma_s", "durable"),
    "gamma_s_acc": ("gamma_s", "accidental"),
}


def m5_materials(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """BAEL 91 materials; inputs not given fall back to config/materials.yaml."""
    _reject_unknown(inputs, set(_MATERIAL_KEYS), "m5_rc_design.materials")
    mat = copy.deepcopy(load_config("materials"))
    for key, value in inputs.items():
        *parents, leaf = _MATERIAL_KEYS[key]
        node = mat
        for p in parents:
            node = node[p]
        node[leaf] = float(value)
    result, _ = bael91.materials(mat=mat)
    return result.model_dump()


# --------------------------------------------------------------------------- #
# M1 hydraulics (ref_02 'hydraulics')
# --------------------------------------------------------------------------- #

_HYDRAULICS_KEYS = {
    "P0", "growth_rate", "horizon_years", "dotation_l_per_day", "extra_needs_m3_day",
    "Kmax_j", "Kmin_j", "alpha", "beta", "fire_reserve_m3", "losses", "pumping_hours",
}  # fmt: skip


def m1_hydraulics_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Needs and storage. Kmax_h = alpha·beta (the reference gives alpha and beta).

    storage_total = V_total of the hourly balance (shown next to the thesis value);
    V_tower_adopted_m3 is a design choice of the thesis, not computed (grey).
    """
    _reject_unknown(inputs, _HYDRAULICS_KEYS, "m1_hydraulics")
    res, _ = m1_hydraulics.run(m1_hydraulics.HydraulicsInput(**inputs))
    return {
        "Pn": res.Pn,
        "Qdom_m3_day": res.Qdom_m3_day,
        "Qmoy_j": res.Qmoy_j,
        "Qmax_j": res.Qmax_j,
        "Qmin_j": res.Qmin_j,
        "Kmax_h": res.Kmax_h_alpha_beta,
        "storage_total": res.V_total_m3,
    }


# --------------------------------------------------------------------------- #
# M1b EPANET validation (ref_04)
# --------------------------------------------------------------------------- #


def m1b_epanet_validation(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """EpanetSimulator vs WNTRSimulator on a library network (wntr imported lazily)."""
    _reject_unknown(inputs, {"model", "duration_h", "hydraulic_timestep_s"}, "m1b_epanet")
    from hydra_etudes import m1b_epanet

    v = m1b_epanet.validate_network(
        str(inputs.get("model", "Net1")),
        float(inputs.get("duration_h", 24)),
        int(inputs.get("hydraulic_timestep_s", 3600)),
    )
    if v.error:
        raise RuntimeError(v.error)
    return v.model_dump(exclude={"model", "duration_h", "error"})


# --------------------------------------------------------------------------- #
# M2 geometry, M3 loads (ref_02, ref_03)
# --------------------------------------------------------------------------- #


def m2_geometry_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Useful volume from D and Hw (or from V)."""
    _reject_unknown(inputs, {"D_m", "Hw_m", "V_m3", "tower_height_m"}, "m2_geometry")
    from hydra_etudes import m2_geometry

    geo, _ = m2_geometry.run(m2_geometry.GeometryInput(**inputs))
    return {"V_m3": geo.V_useful_m3, "D_m": geo.D_m, "Hw_m": geo.Hw_m}


def m3_hoop_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Hoop tension per band. Returns the adopted convention (input, else loads.yaml)
    and both conventions as alternatives for T_max (shown in the report note)."""
    known = {"gamma_w_kN_m3", "Hw_m", "R_int_m", "band_height_m", "band_convention"}
    _reject_unknown(inputs, known, "m3_loads.hoop_tension")
    from hydra_etudes import m3_loads

    lcfg = load_config("loads")
    args = (
        float(inputs["gamma_w_kN_m3"]),
        float(inputs["Hw_m"]),
        float(inputs["R_int_m"]),
        float(inputs.get("band_height_m", lcfg["hoop_band_height_m"])),
    )
    conv = inputs.get("band_convention", lcfg["hoop_band_convention"])
    res = {c: m3_loads.hoop_bands(*args, c) for c in ("bottom_edge", "mid_band")}
    adopted = res[conv]
    alts = {c: r.T_max_kn_per_m for c, r in res.items()}
    return {
        "T_base_kN_per_m": adopted.bands[0].T_kn_per_m,
        "T_max_kN_per_m": adopted.T_max_kn_per_m,
        "_notes": {"T_max_kN_per_m": f"computed with {conv}"},
        "_alternatives": {"T_max_kN_per_m": alts},
    }


def m3_wind_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """NV65 height factor; qH in daN/m2 when q10 is given in daN/m2 (display unit)."""
    _reject_unknown(inputs, {"H_m", "q10_daN_m2"}, "m3_loads.wind")
    from hydra_etudes import m3_loads

    k = m3_loads.wind_height_factor(float(inputs["H_m"]), load_config("wind"))
    out: dict[str, Any] = {"qH_over_q10": k}
    if "q10_daN_m2" in inputs:
        out["qH_daN_m2"] = float(inputs["q10_daN_m2"]) * k
    return out


def m3_housner_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    _reject_unknown(inputs, {"D_m", "H_m", "g"}, "m3_loads.seismic_housner")
    from hydra_etudes import m3_loads

    g = float(inputs.get("g", load_config("demo_assumptions")["physics"]["g_seismic_m_s2"]))
    return m3_loads.housner_ratios(
        float(inputs["D_m"]), float(inputs["H_m"]), g, load_config("seismic")
    )


# --------------------------------------------------------------------------- #
# M5 RC design (ref_02 top_ring_beam, ref_03 hoop_steel / circular_plate)
# --------------------------------------------------------------------------- #


def m5_ring_tension_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Au = Tu / (fe / gamma_s); reference units MN -> kN, result m2 -> cm2."""
    _reject_unknown(inputs, {"Tu_MN", "fe_mpa", "gamma_s"}, "m5_rc_design.ring_tension_steel")
    from hydra_etudes import m5_rc_design

    au = m5_rc_design.ring_tension_steel(
        float(inputs["Tu_MN"]) * 1000, float(inputs["fe_mpa"]), float(inputs["gamma_s"])
    )
    return {"Au_cm2": au * 1e4}


def m5_hoop_steel_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    _reject_unknown(inputs, {"T_kN_per_m", "sigma_s_mpa"}, "m5_rc_design.hoop_steel")
    from hydra_etudes import m5_rc_design

    a = m5_rc_design.hoop_steel(float(inputs["T_kN_per_m"]), float(inputs["sigma_s_mpa"]))
    return {"As_cm2_per_m": a * 1e4}


def m5_circular_plate_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Timoshenko circular plate moments; edge = simply_supported | fixed."""
    _reject_unknown(inputs, {"p_kPa", "a_m", "nu", "edge"}, "m5_rc_design.circular_plate")
    from hydra_etudes import m5_rc_design

    pc = load_config("rc_design")["plate"]
    m = m5_rc_design.circular_plate_moments(
        float(inputs["p_kPa"]), float(inputs["a_m"]), float(inputs.get("nu", pc["nu_elu"])), pc
    )
    edge = inputs.get("edge", "simply_supported")
    if edge == "simply_supported":
        return {"Mr_center_kNm_per_m": m["ss_center"]}
    if edge == "fixed":
        return {"Mr_center_kNm_per_m": m["fixed_center"], "Mr_edge_kNm_per_m": m["fixed_edge"]}
    raise ValueError(f"unknown edge {edge!r}")


# --------------------------------------------------------------------------- #
# M10 pipe study (ref_05, ref_06: private client references, absent from GitHub)
# --------------------------------------------------------------------------- #


def m10_profile_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Geometry of the surveyed profile read from the reference's data file."""
    _reject_unknown(inputs, {"data_file"}, "m10_reseau.profile")
    from hydra_etudes.m10_reseau import profile

    geo, _ = profile.run(profile.load_profile(inputs["data_file"]))
    return geo.model_dump()


def m10_pipes_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """The whole catalogue, one key per quantity (PN_SDR11_PE100_bar, Di_110_SDR11_mm, ...)."""
    _reject_unknown(inputs, set(), "m10_reseau.pipes")
    from hydra_etudes.m10_reseau import pipes

    out: dict[str, Any] = {}
    for p in pipes.catalogue():
        out[f"PN_{p.series}_{p.material}_bar"] = p.PN_bar
        out[f"Di_{p.DE_mm:g}_{p.series}_mm"] = p.Di_mm
        out[f"SDR_{p.DE_mm:g}x{p.e_mm:.1f}".replace(".", "_")] = p.sdr_real
    return out


# reference input key -> field of pv_reception.PVLot
_PV_KEYS = {
    "DE_nom": "DE_mm", "e_nom": "e_mm", "OD_tol_max": "OD_max_mm", "e_max": "e_max_mm",
    "measured_OD": "measured_OD_mm", "measured_e_min": "measured_e_min_mm",
    "measured_e_max": "measured_e_max_mm", "elongation_mean_pct": "elongation_pct",
    "MFR_mp": "mfr_compound", "MFR_pf": "mfr_pipe", "OIT_min": "oit_minutes",
    "shrinkage_pct": "shrinkage_pct", "test_stress_mpa": "test_stress_mpa",
}  # fmt: skip


def m10_pv_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """One block = several lots: {lot_x: {measurements}} -> keys 'lot_x_<verdict>'.

    OD_mean is one mean diameter; e_measured holds the extreme walls of the lot (min, max).
    """
    from hydra_etudes.m10_reseau import pv_reception

    out: dict[str, Any] = {"_alternatives": {}}
    for lot, raw in inputs.items():
        _reject_unknown(raw, {*_PV_KEYS, "OD_mean", "e_measured"}, f"m10_reseau.pv_reception {lot}")
        data = {_PV_KEYS[k]: v for k, v in raw.items() if k in _PV_KEYS}
        if "OD_mean" in raw:
            data["measured_OD_mm"] = [raw["OD_mean"]]
        if "e_measured" in raw:
            data["measured_e_min_mm"] = [min(raw["e_measured"])]
            data["measured_e_max_mm"] = [max(raw["e_measured"])]
        res, _ = pv_reception.run(pv_reception.PVLot(lot=lot, **data))
        out |= {
            f"{lot}_dimensions_ok": res.dimensions_ok,
            f"{lot}_elongation_ok": res.elongation_ok,
            f"{lot}_MFR_change_pct": res.mfr_change_pct,
            f"{lot}_OIT_ok": res.oit_ok,
            f"{lot}_shrinkage_ok": res.shrinkage_ok,
            f"{lot}_test_pressure_bar_nominal": res.test_pressure_nominal_bar,
            f"{lot}_test_pressure_bar_measured": res.test_pressure_measured_bar,
        }
        out["_alternatives"][f"{lot}_test_pressure_bar_measured"] = {
            "mean_wall": res.test_pressure_measured_bar,
            "min_wall_ISO_1167": res.test_pressure_min_wall_bar,
        }
    return out


def m10_hydraulics_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Steady state on the reference's profile, adopted method = config (Colebrook).

    The reference counts the linear losses only: the singular losses of the config are set to 0
    here, also in the EPANET model.
    """
    known = {"data_file", "Q_l_s", "H0_m_ngt", "DE_mm", "e_mm", "eps_mm", "nu_m2_s", "g", "note_H0"}
    _reject_unknown(inputs, known, "m10_reseau.hydraulics")
    from hydra_etudes.m10_reseau import epanet, hydraulics, pipes, profile

    cfg = load_config("network_criteria")["hydraulics"] | {"singular_pct": 0.0}
    hcfg = load_config("hydraulics") | {
        "kinematic_viscosity_m2_s": float(inputs["nu_m2_s"]),
        "g_m_s2": float(inputs["g"]),
    }
    pipe = next(
        p for p in pipes.catalogue()
        if p.DE_mm == inputs["DE_mm"] and p.e_mm == inputs["e_mm"]
    ).model_copy(update={"roughness_m": float(inputs["eps_mm"]) / 1000.0})  # fmt: skip
    scenario = hydraulics.Scenario(
        Q_m3_s=float(inputs["Q_l_s"]) / 1000.0, H0_m=float(inputs["H0_m_ngt"])
    )
    res, _ = hydraulics.run(
        profile.load_profile(inputs["data_file"]), pipe, scenario, cfg=cfg, hcfg=hcfg
    )
    check, _ = epanet.cross_check(epanet.build(res, pipe, cfg=cfg, hcfg=hcfg), res, cfg=cfg)
    return {
        "Di_mm": res.Di_mm,
        "V_m_s": res.V_m_s,
        "Re": res.Re,
        "f_swamee_jain": res.f_swamee_jain,
        "J_m_per_km": 1000.0 * res.J,
        f"J_HW{pipe.hazen_williams_c:g}_m_per_km": 1000.0 * res.J_hazen_williams,
        "dH_total_m": res.dH_total_m,
        "P_static_max_m": res.P_stat_max_m,
        "P_dyn_end_m": res.P_dyn_end_m,
        "epanet_vs_engine_head_diff_pct": check.head_diff_pct,
        "_notes": {"dH_total_m": f"{res.method}, linear losses only"},
        "_alternatives": {"J_m_per_km": {
            "colebrook": 1000.0 * res.J_colebrook, "swamee_jain": 1000.0 * res.J_swamee_jain,
        }},
    }  # fmt: skip


def m10_slope_reader(block: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """`expected_first_blocks` [{type, L_m, P}] -> items block_<n>_type, _L_m, _P.

    The absolute tolerances (printed rounding) come from network_criteria `slopes.compare`.
    """
    _reject_unknown(
        block, {"module", "status", "note", "expected_first_blocks"}, "m10_reseau.slope_blocks"
    )
    tol = load_config("network_criteria")["slopes"]["compare"]
    status = block.get("status", "exact")
    expected: dict[str, Any] = {}
    for n, b in enumerate(block["expected_first_blocks"], 1):
        expected[f"block_{n}_type"] = {"value": b["type"], "status": status}
        for key, t in tol.items():
            expected[f"block_{n}_{key}"] = {
                "value": b[key], "tol": t / (abs(b[key]) or 1.0), "status": status,
            }  # fmt: skip
    return {}, expected


def m10_slope_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Every slope block of the reference's profile, numbered from the start of the pipe."""
    _reject_unknown(inputs, {"data_file"}, "m10_reseau.slope_blocks")
    from hydra_etudes.m10_reseau import profile, slope_blocks

    res, _ = slope_blocks.run(profile.load_profile(inputs["data_file"]))
    out: dict[str, Any] = {}
    for n, b in enumerate(res.blocks, 1):
        out |= {f"block_{n}_type": b.type, f"block_{n}_L_m": b.L_m, f"block_{n}_P": b.P}
    return out


def m10_equipment_reader(block: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Real equipment -> inputs; `min_recall` -> item recall. The other items are shown only:
    the recall alone would reward a ventouse at every point."""
    known = {"module", "status", "note", "match_tolerance_m", "min_recall", "vidanges",
             "ventouses", "ouvrages"}  # fmt: skip
    _reject_unknown(block, known, "m10_reseau.equipment")
    inputs = {k: block[k] for k in ("match_tolerance_m", "vidanges", "ventouses")}
    info = ("recall_ventouses", "recall_vidanges", "precision", "n_proposed", "n_extras")
    return inputs, {
        "recall": {"min": block["min_recall"], "status": block.get("status", "exact")},
        **{k: {"status": "info"} for k in info},
    }


def m10_equipment_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Proposals on the reference's profile against its real ventouses and vidanges."""
    _reject_unknown(
        inputs, {"data_file", "match_tolerance_m", "vidanges", "ventouses"}, "m10_reseau.equipment"
    )
    from hydra_etudes.m10_reseau import equipment, profile

    real = [
        equipment.RealEquipment(type=kind, pk_m=e["pk_m"], point=e.get("point"))
        for kind in equipment.KINDS
        for e in inputs[f"{kind}s"]
    ]
    cfg = load_config("network_criteria")["equipment"] | {
        "match_tolerance_m": float(inputs["match_tolerance_m"])
    }
    res, _ = equipment.run(profile.load_profile(inputs["data_file"]), real, cfg)
    c = res.comparison
    return {
        "recall": c.total.recall,
        "recall_ventouses": c.ventouse.recall,
        "recall_vidanges": c.vidange.recall,
        "precision": c.total.precision,
        "n_proposed": c.total.n_proposed,
        "n_extras": len(c.extras),
        "_notes": {"recall": res.comparison_text},
    }


def m10_water_hammer_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Celerity and rapid closure from the raw values of the reference; g of hydraulics.yaml."""
    known = {"data_file", "K_pa", "E_pa", "rho", "Di_mm", "e_mm", "V_m_s"}
    _reject_unknown(inputs, known, "m10_reseau.water_hammer")
    from hydra_etudes.m10_reseau import water_hammer as wh

    v = {k: float(inputs[k]) for k in known - {"data_file"}}  # 2.2e9 is a text for PyYAML
    a = wh.celerity(v["K_pa"], v["rho"], v["E_pa"], v["Di_mm"], v["e_mm"])
    dh = wh.joukowsky(a, v["V_m_s"], load_config("hydraulics")["g_m_s2"])
    return {"celerity_m_s": a, "joukowsky_dH_m": dh}


# --------------------------------------------------------------------------- #
# M11 AEP study (ref_07 Chaâmba: public study, data/real/chaamba/)
# --------------------------------------------------------------------------- #

_ROOT = Path(__file__).resolve().parents[2]


def _m11_rows(file: str) -> list[dict[str, str]]:
    with open(_ROOT / file, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def _m11_sources(module: str, key_columns: tuple[str, ...]) -> SourceReader:
    """`{source: "<file> <column>"}` -> one item per row: `<key>.<row[c] for c in key_columns>`.

    The data file is the block's `file` input; absent -> the entry is kept as it is (grey).
    """

    def read(key: str, spec: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict:
        name, _, column = str(spec["source"]).partition(" ")
        file = str(inputs["file"])
        if Path(file).name != name:
            raise ValueError(f"{module}: source {name!r} is not the block file {file!r}")
        if not (_ROOT / file).is_file():
            return {key: dict(spec)}
        base = {k: v for k, v in spec.items() if k != "source"}
        return {
            ".".join([key, *(r[c] for c in key_columns)]): base | {"value": float(r[column])}
            for r in _m11_rows(file)
        }

    return read


m11_demand_sources = _m11_sources("m11_etude_aep.demand", ("year", "month"))
m11_reservoir_sources = _m11_sources("m11_etude_aep.reservoir_behaviour", ("case", "hour"))


def m11_demand_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Monthly daily volume and pumping hours from the inputs columns of monthly.csv only
    (year, annual_m3, pump_q_l_s, month, pct_annual); months and days from etude_aep.yaml."""
    _reject_unknown(inputs, {"file"}, "m11_etude_aep.demand")
    from hydra_etudes.m11_etude_aep import demand

    months = load_config("etude_aep")["demand"]["months"]
    by_year: dict[int, list[dict[str, str]]] = {}
    for r in _m11_rows(str(inputs["file"])):
        by_year.setdefault(int(r["year"]), []).append(r)
    out: dict[str, Any] = {}
    for year, rows in by_year.items():
        annual = {float(r["annual_m3"]) for r in rows}
        q = {float(r["pump_q_l_s"]) for r in rows}
        if len(annual) != 1 or len(q) != 1:
            raise ValueError(f"monthly.csv {year}: annual_m3 or pump_q_l_s differs between months")
        res, _ = demand.monthly_pumping(
            year, annual.pop(), {r["month"]: float(r["pct_annual"]) for r in rows}, q.pop(),
            months, "ETUDE", str(inputs["file"]),
        )  # fmt: skip
        for m in res.months:
            out[f"daily_m3.{year}.{m.code}"] = m.daily_m3
            out[f"pump_hours.{year}.{m.code}"] = m.pump_hours
    return out


def m11_reservoir_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Hourly volumes of the study's 4 cases, with their own pumping hours, from the input columns
    of reservoir_behaviour.csv only (case, cons_m3_day, pump_q_m3_h, v_init_m3, capacity_m3,
    pump_hours, hour; expected_v_m3 is never read) and consumption_hourly_distribution.csv."""
    _reject_unknown(inputs, {"file", "hourly_distribution"}, "m11_etude_aep.reservoir_behaviour")
    from hydra_etudes.m11_etude_aep import reservoir_behaviour as rb

    cfg = load_config("etude_aep")
    pct = rb.read_hourly_distribution(_ROOT / str(inputs["hourly_distribution"]))
    cases = rb.read_cases(_ROOT / str(inputs["file"]))
    out: dict[str, Any] = {}
    never_empty = True
    for c in cases:
        res, _ = rb.simulate(
            c.case, c.daily_m3, pct, c.q_m3_h, c.capacity_m3, c.v_init_m3, cfg, c.pump_hours
        )
        by_hour = {r.hour: r.volume_m3 for r in res.rows}
        for h in c.hours:
            out[f"hourly_volumes_m3.{c.case}.{h}"] = by_hour[h]
        out[f"min_volume_{c.case}_m3"] = res.v_min_m3
        never_empty = never_empty and res.never_empty
    out["never_empty"] = never_empty
    return out


_M11_PUMPING_PROJECT = "chaamba"  # ref_07 pumping_hmt gives no inputs: the study of ref_07


def m11_pumping_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Static lift of the surface pump and HMT of the rising main from project.yaml of
    data/real/chaamba/ (levels, flow, rising main) and etude_aep.yaml (variants, DEMO margins).
    design_hmt_m of project.yaml is only used in the comparison steps, never in the HMT.
    hmt_consistency = variant `validation_variant`, method `adopted_method` (config); the other
    variants / methods are given as alternatives."""
    _reject_unknown(inputs, {"project"}, "m11_etude_aep.pumping")
    from hydra_etudes.m11_etude_aep import pumping

    name = str(inputs.get("project", _M11_PUMPING_PROJECT))
    res, _ = pumping.run_pumping(name, _ROOT / "data" / "real" / name)
    cfg = load_config("etude_aep")
    key = cfg["projects"][name]["pumping"]["validation_variant"]
    m = res.adopted_method
    alts = {
        f"{v.key} {meth}{' (sans marge)' if raw else ''}": (v.hmt_raw_m if raw else v.hmt_m)[meth]
        for v in res.variants.values()
        for meth in v.hmt_m
        for raw in (False, True)
        if (v.key, meth, raw) != (key, m, False)
    }
    alts["pompe immergée"] = res.hmt_forage_m
    alts[f"{key} {m} (retenu)"] = res.variants[key].hmt_m[m]  # adopted value: « closest » sees it
    return {
        "static_lift_surface_pump_m": res.H_surface_m,
        "hmt_consistency": res.variants[key].hmt_m[m],
        "_alternatives": {"hmt_consistency": alts},
        "_notes": {"hmt_consistency": f"{key} {m} ; {res.conclusion}"},
    }


_M11_NETWORK_PROJECT = "chaamba"  # ref_07 network_static gives no files: the study of ref_07
_M11_NETWORK_FILES = {"nodes.csv": ("nodes", "node"), "pipes.csv": ("pipes", "pipe")}


def _m11_network_file(name: str, inputs: Mapping[str, Any]) -> str:
    """Path (from the repo root) of nodes.csv / pipes.csv: the block's input, else the project's."""
    if name not in _M11_NETWORK_FILES:
        raise ValueError(f"m11_etude_aep.network: unknown source file {name!r}")
    key = _M11_NETWORK_FILES[name][0]
    project = str(inputs.get("project", _M11_NETWORK_PROJECT))
    file = str(inputs.get(key, f"data/real/{project}/{name}"))
    if Path(file).name != name:
        raise ValueError(f"m11_etude_aep.network: source {name!r} is not the block file {file!r}")
    return file


def m11_network_sources(key: str, spec: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict:
    """`{source: "nodes.csv p_dyn_m"}` -> items `<key>.<node>`; pipes.csv -> `<key>.<pipe>`."""
    name, _, column = str(spec["source"]).partition(" ")
    file = _m11_network_file(name, inputs)
    if not (_ROOT / file).is_file():
        return {key: dict(spec)}
    id_column = _M11_NETWORK_FILES[name][1]
    base = {k: v for k, v in spec.items() if k != "source"}
    return {f"{key}.{r[id_column]}": base | {"value": float(r[column])} for r in _m11_rows(file)}


_M11_NETWORK_KEYS = {"pipes", "nodes", "case", "reservoir_node", "reservoir_head_m", "hw_c",
                     "hw_exponent", "demand_column", "project"}  # fmt: skip


def m11_network_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """One case of the network from the INPUT columns of nodes.csv / pipes.csv only (node, type,
    elev_m, demand column; pipe, ends, length, internal diameter, C): never the study's results.
    Inputs of the block override the config (head, demand column, exponent); a C or a reservoir
    node given by the block must be the one of the files (never replaced silently).

    Returned with each value: the other exponent of the config and EPANET (WNTR, exponent 1.852)
    as alternatives (ref_07 also_check: « report both », EPANET cross-check per node).
    pn_choice is NOT returned: see `_PN_NOTE` (INCONSISTENT in the study, status exact in ref_07).
    """
    _reject_unknown(inputs, _M11_NETWORK_KEYS, "m11_etude_aep.network")
    from hydra_etudes.m11_etude_aep import epanet
    from hydra_etudes.m11_etude_aep import project as prj
    from hydra_etudes.m11_etude_aep.network import pipe_classes, solve_tree

    cfg = load_config("etude_aep")
    name = str(inputs.get("project", _M11_NETWORK_PROJECT))
    pcfg = cfg["projects"][name]
    case = str(inputs["case"])
    c = pcfg["cases"][case]
    column = str(inputs.get("demand_column", c["demand_column"]))
    H0 = float(inputs.get("reservoir_head_m", c["reservoir_head_m"]))
    nodes_file = _ROOT / _m11_network_file("nodes.csv", inputs)
    pipes_file = _ROOT / _m11_network_file("pipes.csv", inputs)
    if nodes_file.parent != pipes_file.parent:
        raise ValueError("m11_etude_aep.network: nodes.csv and pipes.csv in different folders")
    data = prj.read_input(nodes_file.parent, {case: {"demand_column": column}})
    if "reservoir_node" in inputs and str(inputs["reservoir_node"]) != data.reservoir:
        raise ValueError(f"reservoir node {inputs['reservoir_node']} != nodes.csv {data.reservoir}")
    if "hw_c" in inputs and any(p.hw_c != float(inputs["hw_c"]) for p in data.pipes):
        raise ValueError(f"hw_c {inputs['hw_c']} differs from pipes.csv hw_c")
    exponent = inputs.get("hw_exponent", pcfg["hw_exponent"])
    hw = prj.hazen_williams(cfg, exponent if isinstance(exponent, str) else float(exponent))
    nodes = [
        n.model_copy(update={"demand_m3_s": data.demands_l_s[case][n.id] / 1000.0})
        for n in data.nodes
    ]
    res, _ = solve_tree(nodes, data.pipes, data.reservoir, H0, hw, case)
    others = {
        label: solve_tree(
            nodes, data.pipes, data.reservoir, H0, vhw, prj.variant_case(case, label)
        )[0]
        for label, vhw in prj.exponent_variants(cfg, hw).items()
    }
    hw_epa = prj.hazen_williams(cfg, cfg["epanet"]["exponent"])
    heads = epanet.run_heads(epanet.build(nodes, data.pipes, data.reservoir, H0, cfg["epanet"]))
    same = res if hw_epa.n == hw.n else others[f"{hw_epa.n:g}"]
    chk, _ = epanet.cross_check(heads, same, res, hw_epa.n, hw.n, cfg["epanet"])
    epa = f"EPANET (WNTR, exposant {hw_epa.n:g})"
    # the adopted value is one of the alternatives (validation convention, test_validation
    # test_adapter_notes_and_alternatives): else « closest to reference » names a rejected option
    adopted = f"exposant {hw.n:g} (retenu)"

    out: dict[str, Any] = {}
    alts: dict[str, dict[str, float]] = {}
    notes: dict[str, str] = {}
    for pid, r in res.pipes.items():
        out[f"flows_l_s.{pid}"] = r.Q_m3_s * 1000.0
        out[f"velocities_m_s.{pid}"] = r.V_m_s
        out[f"headloss_m_per_km.{pid}"] = r.J_m_m * 1000.0
        alts[f"headloss_m_per_km.{pid}"] = {
            adopted: r.J_m_m * 1000.0,
            **{f"exposant {label}": o.pipes[pid].J_m_m * 1000.0 for label, o in others.items()},
        }
    for nid, n in res.nodes.items():
        out[f"hgl_m.{nid}"] = n.H_m
        out[f"pressure_m.{nid}"] = n.P_m
        z = n.H_m - n.P_m
        for key, shift in (("hgl_m", 0.0), ("pressure_m", z)):
            alts[f"{key}.{nid}"] = {
                adopted: n.H_m - shift,
                **{f"exposant {label}": o.nodes[nid].H_m - shift for label, o in others.items()},
                epa: heads[nid] - shift,
            }
        notes[f"hgl_m.{nid}"] = (
            f"exposant {hw.n:g} ; EPANET - solveur (exposant {hw_epa.n:g}) "
            f"{chk.diff_same_m[nid]:+.3f} m"
        )
    low = min(res.nodes.values(), key=lambda n: n.P_m)
    junction = min((n for n in res.nodes.values() if n.id != data.reservoir), key=lambda n: n.P_m)
    out["min_pressure_node"] = low.id
    notes["min_pressure_node"] = (
        f"nœud {low.id} : {low.P_m:.2f} m ; nœud de distribution le plus bas en pression "
        f"{junction.id} : {junction.P_m:.2f} m"
    )
    rule = cfg["pn_rule"]
    if case == rule["case"]:
        classes, _ = pipe_classes(
            data.pipes, res, {int(k): int(v) for k, v in pcfg["de_from_internal_mm"].items()},
            prj.PnRule(threshold_m=rule["threshold_m"], pn_above=rule["pn_above"],
                       pn_default=rule["pn_default"]),
        )  # fmt: skip
        high = [
            f"conduite {pid} (nœud {res.pipes[pid].downstream} : "
            f"{res.nodes[res.pipes[pid].downstream].P_m:.2f} m)"
            for pid, k in classes.items()
            if k.pn == rule["pn_above"]
        ]
        why = next(
            (
                n["why"]
                for n in pcfg.get("inconsistencies") or []
                if n["key"] == "distribution.pn_rule"
            ),
            "",
        )
        notes["pn_choice"] = _PN_NOTE.format(
            lim=rule["threshold_m"],
            above=rule["pn_above"],
            high=", ".join(high) or "aucune",
            why=why,
        )
    notes["min_pressure_node"] += (
        f" | EPANET vs solveur (exposant {hw_epa.n:g}) : écart max {chk.max_diff_m:.3f} m au nœud "
        f"{chk.worst_node} (admissible {chk.allowed_m:.3f} m) ; EPANET vs exposant adopté "
        f"{hw.n:g} : max {max(abs(v) for v in chk.diff_adopted_m.values()):.3f} m"
    )
    return out | {"_alternatives": alts, "_notes": notes}


_M11_WH_PROJECT = "chaamba"  # ref_07 water_hammer: project of the envelopes file's folder


def m11_water_hammer_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Surge of the rising main at the pump (Joukowsky, celerity calculated as in M10) from
    project.yaml of the envelopes' folder (levels, rising main) and the variants of
    etude_aep.yaml; q_l_s of the block = pumping flow. The envelopes file (the study's results) is
    only read for the comparison notes, never in the surge. surge_without_protection_m = variant
    `pumping.validation_variant` (as pumping_hmt); the other variant and the usual celerity are
    alternatives (ref_07: « report both »). protection_effect is NOT returned: see `_WH_NOTE`."""
    _reject_unknown(inputs, {"file", "q_l_s", "project"}, "m11_etude_aep.water_hammer")
    from hydra_etudes.m11_etude_aep import water_hammer as wh

    file = _ROOT / str(inputs["file"])
    name = str(inputs.get("project", _M11_WH_PROJECT))
    q = float(inputs["q_l_s"]) if "q_l_s" in inputs else None
    res, _ = wh.run_water_hammer(name, file.parent, q_l_s=q, envelopes_path=file)
    key = load_config("etude_aep")["projects"][name]["pumping"]["validation_variant"]
    k = wh.constants()
    alts: dict[str, float] = {f"{key} (célérité calculée, retenu)": res.variants[key].dH_m}
    for v in res.variants.values():
        if v.key != key:
            alts[f"{v.key} (célérité calculée)"] = v.dH_m
        alts[f"{v.key} (célérité {k.a_ref:g} m/s)"] = v.dH_reference_m
        for i, s in enumerate(v.sections[1:], 2):
            label = f"{v.key} T{i} DE{s.DE_mm:g} PN{s.PN_bar:g} (Joukowsky du tronçon)"
            alts[label] = s.dH_joukowsky_m
    v = res.variants[key]
    flags = " ; ".join(
        f"{x.key} : dH {x.dH_m:.2f} m, admissible {x.dH_allowed_m:.2f} m -> "
        + ("PROTECTION NÉCESSAIRE" if x.protection_required else "pas de protection")
        for x in res.variants.values()
    )
    study = res.study
    band = (
        f"étude avec réservoir d'air : bande {study.start_band_m:.2f} m au démarrage, dépression "
        f"{study.stop_down_with_m:.2f} m à l'arrêt (sans : {study.surge_down_m:.2f} m)"
        if study is not None else "enveloppes de l'étude non lues"
    )  # fmt: skip
    return {
        "surge_without_protection_m": v.dH_m,
        "_alternatives": {"surge_without_protection_m": alts},
        "_notes": {
            "surge_without_protection_m": (
                f"{key}, célérité calculée {v.sections[0].celerity_m_s:.0f} m/s (E PE100 DEMO), "
                f"arrêt instantané ; {res.conclusion}"
            ),
            "protection_effect": _WH_NOTE.format(flags=flags, band=band),
        },
    }


_WH_NOTE = (
    "Non comparé (pas de valeur attendue dans ref_07 : un item « exact » sans valeur ne peut être "
    "que vrai si le moteur rend None) ; drapeau du moteur : {flags} ; {band}. Critère de la "
    "config : dH <= dH_adm = min(100 (k PN - P_stat) / gamma_w ; P_dyn_haut - P_cav)."
)


_M11_QTY_PROJECT = "chaamba"  # ref_07 quantities gives no inputs: the study of ref_07


def m11_quantities_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Lengths of the distribution network from the INPUT columns of pipes.csv / nodes.csv (via
    run_network: DE mapping and PN rule of etude_aep.yaml). by_DE_PN_m is NOT returned: see
    `_QTY_NOTE` (PN of pipe 9, INCONSISTENT in the study, same reason as pn_choice)."""
    _reject_unknown(inputs, {"project"}, "m11_etude_aep.quantities")
    from hydra_etudes.m11_etude_aep import quantities as qty

    name = str(inputs.get("project", _M11_QTY_PROJECT))
    res, _ = qty.run_quantities(name, _ROOT / "data" / "real" / name)
    ok = [c.key for c in res.comparison if c.status == "conforme"]
    bad = [f"{c.key} {c.note}".strip() for c in res.comparison if c.status != "conforme"]
    return {
        "total_length_m": res.total_length_m,
        "_notes": {
            "total_length_m": f"somme des {len(res.distribution.classes)} classes DE / PN",
            "by_DE_PN_m": _QTY_NOTE.format(
                ours=", ".join(f"{k} {v:.2f}" for k, v in res.by_DE_PN_m.items()),
                ok=", ".join(ok) or "aucune",
                bad=" ; ".join(bad) or "aucune",
                info=", ".join(f"{k} {v:.2f}" for k, v in res.by_DE_PN_study_pn_m.items()),
            ),
        },
    }


_QTY_NOTE = (
    "Non comparé (INCONSISTENT dans l'étude, comme pn_choice) : moteur (règle PN écrite) {ours} ; "
    "égales au tableau de l'étude (arrondi 1 m) : {ok} ; différentes : {bad}. Information "
    "seulement, avec le PN du tableau de l'étude (config study_pn_info) : {info}. Un seul dict "
    "comparé en entier : le comparer mettrait en échec tout l'item sur la contradiction de l'étude."
)


_PN_NOTE = (
    "Non comparé (INCONSISTENT dans l'étude, à arbitrer) : la règle « PN{above} si P_stat > "
    "{lim:g} m » donne PN{above} à : {high}. {why} ref_07 classe cet item « exact » : le montrer "
    "INCONSISTENT demande de modifier ref_07, le comparer le mettrait en échec sur une "
    "contradiction de l'étude elle-même ; laissé non implémenté jusqu'à l'arbitrage."
)


# --------------------------------------------------------------------------- #
# M12 new reservoir (ref_08)
# --------------------------------------------------------------------------- #


def m12_columns_portal_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Hand portal: n vertical columns, rigid ring at the top, force H at the top (PyNite 3D frame
    of the columns support, spec_M12 §1.1). Plan radius and column section: columns.yaml
    portal_check (they do not change the hand values)."""
    known = {"n_columns", "height_m", "base", "top", "H_top_kN", "vertical"}
    _reject_unknown(inputs, known, "m12_reservoir.columns_frame")
    from hydra_etudes.m12_reservoir import columns_frame

    out, _ = columns_frame.portal(
        int(inputs["n_columns"]),
        float(inputs["height_m"]),
        float(inputs["H_top_kN"]),
        base=str(inputs.get("base", "fixed")),
        top=str(inputs.get("top", "rigid_ring")),
        vertical=bool(inputs.get("vertical", True)),
    )
    return out


def m12_ground_hoop_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Hoop tension at the base of the wall of a ground tank (M3 hoop bands, lower edge of the
    bottom band) and its ELS steel As = T / sigma_s (m5 hoop_steel), spec_M12 §1.2. sigma_s not
    given: FTP stress of materials.yaml."""
    known = {"gamma_w_kN_m3", "Hw_m", "R_int_m", "sigma_s_mpa"}
    _reject_unknown(inputs, known, "m12_reservoir.ground_hoop")
    from hydra_etudes.m12_reservoir import ground_design

    if "sigma_s_mpa" in inputs:
        sigma = float(inputs["sigma_s_mpa"])
    else:
        sigma = bael91.materials(mat=load_config("materials"))[0].sigma_s_water_mpa
    out, _ = ground_design.hoop_base(
        float(inputs.get("gamma_w_kN_m3", load_config("materials")["water"]["unit_weight_kn_m3"])),
        float(inputs["Hw_m"]),
        float(inputs["R_int_m"]),
        sigma,
    )
    return out


# the two cases of the rule written in ref_08 (G_empty [kN], expected verdict with fs_uplift)
UPLIFT_RULE_CASES: tuple[tuple[float, bool], ...] = ((1500.0, False), (2000.0, True))


def m12_uplift_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Uplift (flotation) of a semi-buried tank, spec_M12 §1.2: U = gamma_w pi r^2 h_sub and the
    rule FS = G / U >= fs_uplift (ground_tank.yaml). `rule` has no value in the reference: None
    when both written cases give the written verdict (GREEN), else the text of the wrong case."""
    known = {"gamma_w_kN_m3", "raft_radius_m", "submerged_depth_m"}
    _reject_unknown(inputs, known, "m12_reservoir.uplift")
    from hydra_etudes.m12_reservoir import ground_foundation as gf

    u = gf.uplift_force(
        float(inputs.get("gamma_w_kN_m3", load_config("materials")["water"]["unit_weight_kn_m3"])),
        float(inputs["raft_radius_m"]),
        float(inputs["submerged_depth_m"]),
    )
    fs_min = load_config("ground_tank")["fs_uplift"]
    texts, wrong = [], []
    for g, expected in UPLIFT_RULE_CASES:
        fs, ok = gf.uplift_ok(g, u, fs_min)
        texts.append(f"G {g:.0f} kN: FS {fs:.3f} {'PASS' if ok else 'FAIL'}")
        if ok != expected:
            wrong.append(texts[-1])
    rule_note = f"fs_uplift {fs_min} (ground_tank.yaml); " + "; ".join(texts)
    return {
        "uplift_kN": u,
        "rule": "; ".join(wrong) if wrong else None,
        "_notes": {"rule": rule_note},
    }


@cache
def _optimiser_properties() -> dict[str, Any]:
    """The optimiser on the demo intake with the reduced set of optimiser.yaml `validation` (same
    code path, one process, no disk cache), run twice (the second time without any cache)."""
    from hydra_etudes.m12_reservoir import optimise, preliminary

    prelim, _ = preliminary.run()
    ocfg = optimise.optimiser_config("validation")
    a, steps, _ = optimise.run(prelim, ocfg, sensitivity=False)
    b, _, _ = optimise.run(prelim, ocfg, use_cache=False, sensitivity=False, demo=False)
    same = a.ranking == b.ranking and all(
        a.by_key(k).metric == b.by_key(k).metric for k in a.ranking
    )
    top = [a.by_key(k) for k in a.finalists]
    chosen_failing = [s.id for s in steps if s.check is not None and not s.ok]
    top_ok = (
        len(top) == int(ocfg["finalists"])
        and all(r.compliant and not r.failing for r in top)
        and not chosen_failing
    )
    rejected = [r for r in a.variants if not r.compliant]
    counted = (
        sum(a.rejected_by_reason.values()) == a.n_rejected == len(rejected)
        and all(r.reason for r in rejected)
        and all(a.failing_check_counts.get(i, 0) >= 1 for r in rejected for i in r.failing)
    )
    d = a.demo
    cur = a.currency
    return {
        "deterministic": same,
        "top3_all_checks_pass": top_ok,
        "best_cost_le_demo_design": bool(d and d.best_le_demo),
        "rejected_reasons_counted": counted,
        "_notes": {
            "deterministic": f"seed {a.seed}, {a.n_variants} variants (validation set), ranking "
                             f"recomputed without cache: {'same' if same else 'DIFFERENT'}",
            "top3_all_checks_pass": f"{len(top)} finalists; failing checks of the chosen trace: "
                                    f"{len(chosen_failing)}",
            "best_cost_le_demo_design": (
                f"best {d.best_metric:.0f} {cur} vs demo {d.metric:.0f} {cur} ({a.rank_by}); demo "
                "design in the space: "
                f"{'compliant' if d.demo_variant_compliant else d.demo_variant_reason}"
                if d and d.best_metric is not None else "no compliant variant"
            ),
            "rejected_reasons_counted": f"{a.n_rejected} rejected: {a.rejected_by_reason}",
        },
    }


def m12_optimiser_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_08 optimiser_properties (spec_M12 §3, step N6): same seed -> same ranking, the top 3
    pass every check, best <= demo design (same prices, cost.run_project), rejected variants
    counted by failing check. Computed once per process (four properties of one run)."""
    _reject_unknown(inputs, set(), "m12_reservoir.optimise")
    return copy.deepcopy(_optimiser_properties())


def _guard_results() -> dict[str, Any]:
    """A small results.json of the optimiser (shape of optimise_outputs.results_json)."""
    row = {
        "rang": 1, "type": "columns", "premier_etablissement": 117536.8, "cout_global": 171243.4,
        "cout_par_m3": 1166.1, "marge_min_pct": 0.002, "marge_min_verification": "M5.COL.check_MRd",
        "D_m": 5.7, "Hw_m": 3.95, "beton_m3": 75.07, "acier_kg": 5756.8,
        "parametres": {"n_columns": 6, "hw_over_d": 0.7}, "dimensions_finales": {"e_wall_m": 0.2},
    }  # fmt: skip
    return {
        "projet": {"nom": "Village DEMO", "volume_m3": 100.0, "types_retenus": ["columns"],
                   "types_faisables": ["shaft", "columns"]},
        "devise": "TND", "classement_par": "lifecycle_cost",
        "nombre": {"variantes": 256, "conformes": 154, "rejetees": 102},
        "finalistes": [row], "moins_chere_par_type": {"columns": row},
        "rejets_par_motif": {"M12.DUR.COVER.check_water": 74},
        "comparaison_demo": {"first_cost": 160628.2, "lifecycle_cost": 220600.0,
                             "demo_variant_compliant": False,
                             "demo_variant_reason": "M12.DUR.COVER.check_water",
                             "saving_pct": 22.37},
        "sensibilite": [],
    }  # fmt: skip


def m12_llm_guard_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_08 llm_number_guard (spec_M12_llm_gratuit §3, step N7): a mocked model paragraph with a
    number absent from the results JSON is replaced by the rules template; a paragraph with the
    JSON numbers only is kept; every answer names its provider and model. No model, no network:
    the model is a fake `ask`."""
    _reject_unknown(inputs, set(), "m12_reservoir.llm_guard")
    from hydra_etudes import assistant

    c = assistant.compact(_guard_results())
    texts = {
        "invented": "Le coût global est de 171 243 TND, soit 12 345 TND de moins que prévu.",
        "correct": "Le coût global est de 171 243 TND pour 100 m3, dont 117 537 TND de premier "
                   "établissement.",
    }  # fmt: skip

    def fake(kind: str) -> Any:
        return lambda provider, *_: assistant.Reply({"texte": texts[kind]}, provider, "llama3")

    bad = assistant.paragraph("justification", c, "ollama", fake("invented"))
    good = assistant.paragraph("justification", c, "ollama", fake("correct"))
    rules = assistant.paragraph("justification", c, "rules")
    template = assistant.rules_text("justification", c)
    rejected = (bad.source == "regles" and bad.text == template
                and bad.rejected_numbers == ["12 345 TND"]
                and good.source == "ia" and good.text == texts["correct"])  # fmt: skip
    shown = (good.answered_by == "ollama · llama3" and good.model == "llama3"
             and rules.provider == "rules" and rules.answered_by != ""
             and bad.notice is not None and "ollama · llama3" in bad.notice)  # fmt: skip
    return {
        "invented_number_rejected": rejected,
        "provider_shown": shown,
        "_notes": {
            "invented_number_rejected": f"rejected {bad.rejected_numbers}; correct paragraph "
                                        f"kept: {good.source == 'ia'}",
            "provider_shown": f"{good.answered_by} / {rules.answered_by} / {bad.answered_by}",
        },
    }


# --------------------------------------------------------------------------- #
# M13 network from the map (ref_09). Items written without value: the adapter returns None when the
# property holds (GREEN), else the text of what is wrong (RED, shown).
# --------------------------------------------------------------------------- #


@cache
def _inp_round_trips(models: tuple[str, ...]) -> tuple[Any, ...]:
    from hydra_etudes.m13_reseau import io_inp

    return tuple(io_inp.inp_round_trip(io_inp.library_inp(name)) for name in models)


def m13_inp_round_trip_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 inp_round_trip (spec_M13 §8, step R2): WNTR example INP -> M13 model -> JSON file ->
    INP -> EPANET on both files: heads within head_tol_m, every node and link id kept, coordinates
    and vertices within xy_tol_m (network_design.yaml exchange.round_trip)."""
    _reject_unknown(inputs, {"models"}, "m13_reseau.inp_round_trip")
    trips = _inp_round_trips(tuple(str(x) for x in inputs.get("models", ["Net1", "Net3"])))

    def verdict(attr: str, value: str) -> str | None:
        bad = [f"{t.model}: {getattr(t, value)}" + (f", ids {t.ids_missing}" if t.ids_missing
               else "") for t in trips if not getattr(t, attr)]  # fmt: skip
        return "; ".join(bad) or None

    def note(value: str, tol: str) -> str:
        return "; ".join(f"{t.model} {t.n_nodes} nodes / {t.n_links} links, max "
                         f"{getattr(t, value):.2g} m (tol {getattr(t, tol)} m), ids kept "
                         f"{t.ids_kept}" for t in trips)  # fmt: skip

    return {
        "same_results": verdict("same_results", "head_diff_max_m"),
        "coordinates_kept": verdict("coordinates_kept", "xy_diff_max_m"),
        "_notes": {
            "same_results": "heads: " + note("head_diff_max_m", "head_tol_m"),
            "coordinates_kept": "x, y: " + note("xy_diff_max_m", "xy_tol_m"),
        },
    }


def m13_pains_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 known_pains_of_other_tools: one synthetic check per pain, None = cannot happen in
    Hydra. Step R2: valve_properties_in_inp, reuse_existing_data; step R3: auto_naming_500_pipes,
    units_explicit; step R4: dem_elevation_extraction; step R6: negative_pressure_flagged,
    non_convergence_reported; step R9: simple_install."""
    _reject_unknown(inputs, set(), "m13_reseau.pains")
    from hydra_etudes.m13_reseau import pains

    return {
        "valve_properties_in_inp": pains.valve_properties_in_inp(),
        "reuse_existing_data": pains.reuse_existing_data(),
        "auto_naming_500_pipes": pains.auto_naming_500_pipes(),
        "units_explicit": pains.units_explicit(),
        "dem_elevation_extraction": pains.dem_elevation_extraction(),
        "negative_pressure_flagged": pains.negative_pressure_flagged(),
        "non_convergence_reported": pains.non_convergence_reported(),
        "simple_install": pains.simple_install(),
        "_notes": {
            "valve_properties_in_inp": "PRV / PSV / PBV / FCV / TCV: type, diameter, setting "
                                       "through INP -> model -> INP",
            "reuse_existing_data": "Shapefile (3 pipes, DN / PN / MATERIAU) and KML (2 paths) "
                                   "-> model pipes, lengths 500 / 300 / 400 / 500 / 500 m",
            "auto_naming_500_pipes": "synthetic tree of 500 pipes created in scrambled order -> "
                                     "renumber: N1 = reservoir, Pk feeds N(k+1), no duplicate",
            "units_explicit": "every model field has an SI + display unit; zone 10 L/s, nodes "
                              "typed in m3/h read as L/s -> units_mismatch (ratio 3.6)",
            "dem_elevation_extraction": "synthetic AAIGrid file 4 x 3 cells of 100 m (plane): "
                                        "4 nodes + 1 vertex filled (source dem), 1 node outside "
                                        "reported by name, survey kept, DEM gap flagged",
            "negative_pressure_flagged": "reservoir 120 m - PRV drawn as a node (20 m) - 500 m "
                                         "of Di 50 mm - junction z 110 m, 2 L/s: P = -9.15 m kept "
                                         "in the results, French alert with node and value, "
                                         "P_NEG check failed, KML colour « négative »",
            "non_convergence_reported": "loop of 4 junctions, EPANET iterations limited to 1: "
                                        "French alert (iterations, flow change), result invalid "
                                        "without values, CONV check failed; converges with 40",
            "simple_install": "README section « Simple install » of 5 lines (pip install -e ., "
                              "python -m hydra_etudes studio, no QGIS / PostgreSQL); pyproject "
                              "without QGIS / PostGIS / GDAL; studio command present",
        },
    }


# ref_07 sources of the pressures of the Chaâmba study (network_dynamic / network_static pressure_m)
_REF07_PRESSURE_COLUMN = {"dynamic": "p_dyn_m", "static": "p_stat_m"}


@cache
def _chaamba_rebuild(folder: str) -> Any:
    from hydra_etudes.m13_reseau import rebuild

    return rebuild.rebuild(Path(folder).name, _ROOT / folder)[0]


def m13_chaamba_rebuild_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 chaamba_round_trip (spec_M13 §6, step R6): the Chaâmba study rebuilt from its input
    files (pipes.csv, nodes.csv; nodes_xy.csv if every node is placed, else synthetic plan) as an
    M13 project, calculated by m13_reseau.calc (EPANET path, exponent of the study 1.85 by
    equivalent C); pressures of each case vs the study's (nodes.csv p_dyn_m / p_stat_m, as ref_07);
    lengths_kept: the calculation length of every pipe is the study length (flagged), not the
    plan length."""
    # ref_09 writes `{from: data/real/chaamba (pipes.csv, nodes.csv, ...)}`: YAML reads the words
    # after each comma as keys without value (description of the folder, nothing to use)
    described = {k for k, v in inputs.items() if v is None}
    _reject_unknown(inputs, {"from"} | described, "m13_reseau.chaamba_rebuild")
    folder = str(inputs.get("from", "data/real/chaamba")).split()[0]
    r = _chaamba_rebuild(folder)
    with open(_ROOT / folder / "nodes.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    worst, where = 0.0, ""
    bad: list[str] = []
    for case, res in r.cases.items():
        col = _REF07_PRESSURE_COLUMN[r.m11_case[case]]
        if not res.valid:
            bad.append(f"{case} invalide : {res.invalid_reason}")
            continue
        for row in rows:
            got = res.nodes.get(row["node"])
            if got is None:
                bad.append(f"{case} : nœud {row['node']} sans valeur")
                continue
            d = abs(got.pressure_m - float(row[col]))
            if d > worst:
                worst, where = d, f"{case} node {row['node']} ({got.pressure_m:.3f} vs {row[col]})"
    tree = "; ".join(f"{c} EPANET vs M11 tree {x.tree_check.max_diff_m:.1e} m"
                     for c, x in r.cases.items() if x.tree_check)  # fmt: skip
    return {
        "pressures_vs_ref_07_m": float("inf") if bad else worst,
        "lengths_kept": "; ".join(r.lengths_wrong) or None,
        "_notes": {
            "pressures_vs_ref_07_m": "; ".join(bad) or (
                f"max at {where}; geometry {r.geometry}; HW exponent {r.hw_exponent:g} "
                f"(equivalent C); {tree}"),  # fmt: skip
            "lengths_kept": "every pipe calculated at the study length (length_study_m, "
                            f"flagged); {r.lengths_overridden} longer on the plan",
        },
    }


def m13_demand_along_pipes_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 distributed_demand (spec_M13 §4, step R5): « débit en route » on a chain of pipes,
    the source end takes no demand (its half share goes to the other end). Flows in L/s:
    unit_flow_l_s_per_m, demand_<node>_l_s of every node with a demand, total_l_s."""
    _reject_unknown(inputs, {"chain", "source_node", "total_flow_l_s"},
                    "m13_reseau.demand_along_pipes")  # fmt: skip
    from hydra_etudes.m13_reseau import demand, units

    pipes = [(f"P{i}", str(p["from"]), str(p["to"]), float(p["length_m"]))
             for i, p in enumerate(inputs["chain"], start=1)]  # fmt: skip
    q_total = units.to_si(float(inputs["total_flow_l_s"]), "L/s", "demand_m3_s")
    r = demand.demand_along_pipes(pipes, q_total, [str(inputs["source_node"])])
    l_s = 1.0 / units.to_si(1.0, "L/s", "demand_m3_s")
    out: dict[str, Any] = {"unit_flow_l_s_per_m": r.unit_flow_m3_s_per_m * l_s}
    out |= {f"demand_{nid}_l_s": v * l_s for nid, v in r.demands_m3_s.items()}
    out["total_l_s"] = sum(r.demands_m3_s.values()) * l_s
    out["_notes"] = {"demand_B_l_s": f"part de la source reportée : {r.moved}"}
    return out


def m13_topology_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 topology_checks (spec_M13 §5, step R3): small synthetic networks built in code, each
    must give the expected finding only (None = property holds, else what was found)."""
    _reject_unknown(inputs, set(), "m13_reseau.topology")
    from hydra_etudes.m13_reseau import topology

    out: dict[str, Any] = dict(topology.reference_cases())
    out["_notes"] = {
        "disconnected_component_found": "island of 2 junctions -> 1 failure naming both",
        "dangling_end_found": "pipe end 0.4 m from a node (snap 0.5 m) -> warning, auto-fix merge "
                              "-> clean",
        "duplicate_nodes_found": "junction 5 mm from another (tolerance 0.01 m) -> failure",
        "zero_length_pipe_found": "pipe between two nodes at the same point -> failure",
        "missing_elevation_found": "junction without elevation -> failure naming it",
        "clean_network_passes": "reservoir + 3 junctions, 1 loop -> no failure / warning, info "
                                "1 loop",
    }
    return out


# ref_09 economic_diameter: the cases are named by their limits (J_max in m/km, V_max in m/s, "_" =
# decimal point); a case without V_max uses design.v_max_m_s of config/network_design.yaml.
ECONOMIC_CASES = ("case_Jmax_12_Vmax_1_5", "case_Jmax_30_Vmax_1_5", "case_Jmax_60_Vmax_1_5",
                  "case_Jmax_5")  # fmt: skip
_ECO_CASE = re.compile(r"^case_Jmax_(\d+(?:_\d+)?)(?:_Vmax_(\d+(?:_\d+)?))?$")


def economic_case_limits(key: str, v_max_default: float) -> tuple[float, float]:
    """'case_Jmax_12_Vmax_1_5' -> (J_max 0.012 m/m, V_max 1.5 m/s)."""
    mt = _ECO_CASE.match(key)
    if mt is None:
        raise ValueError(f"Cas {key!r} : nom case_Jmax_<m/km>[_Vmax_<m/s>] attendu")
    j = float(mt[1].replace("_", ".")) / 1000.0
    return j, float(mt[2].replace("_", ".")) if mt[2] else v_max_default


def m13_economic_diameter_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_09 economic_diameter (spec_M13 §7, step R7): m13_reseau.design.economic_diameter on the
    catalogue of internal diameters; value = chosen internal diameter [mm] as written in the
    catalogue, None = no diameter satisfies (explicit failure, best candidate in the note)."""
    known = {"Q_l_s", "catalogue_internal_mm", "hw_c", "hw_exponent", "v_min_m_s", "v_max_m_s"}
    _reject_unknown(inputs, known, "m13_reseau.economic_diameter")
    from hydra_etudes.m13_reseau import design, units

    cfg = load_config("network_design")["design"]
    q = units.to_si(float(inputs["Q_l_s"]), "L/s", "demand_m3_s")
    cat = list(inputs["catalogue_internal_mm"])
    v_min = float(inputs.get("v_min_m_s", cfg["v_min_m_s"]))
    v_max_default = float(inputs.get("v_max_m_s", cfg["v_max_m_s"]))
    out: dict[str, Any] = {}
    notes: dict[str, str] = {}
    for key in ECONOMIC_CASES:
        j_max, v_max = economic_case_limits(key, v_max_default)
        r = design.economic_diameter(q, [float(d) for d in cat], float(inputs["hw_c"]),
                                     float(inputs["hw_exponent"]), v_min, v_max, j_max)
        out[key] = None if r.index is None else cat[[float(d) for d in cat].index(r.di_mm)]
        a = r.adopted
        notes[key] = (f"{'chosen' if r.found else 'NONE, best candidate'} Di {a.di_mm:g} mm: "
                      f"J = {a.J_m_per_m * 1000:.2f} m/km, V = {a.V_m_s:.3f} m/s; {r.reason}")
    out["_notes"] = notes
    return out


# --------------------------------------------------------------------------- #
# M14 « Importer un profil en long » (ref_10). The cases of reading_repair and title_parsing are
# written inside each expected item (`inputs`), read from the reference file itself.
# --------------------------------------------------------------------------- #


@cache
def _ref10_items(block: str) -> dict[str, Any]:
    import yaml

    path = Path(__file__).resolve().parents[2] / "tests" / "reference" / "ref_10_profil_universel.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))[block]["expected"]


def m14_repair_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 reading_repair (spec_M14 §2 step 5): projet = TN - ecart, abscisse = previous + partial,
    a disagreement goes to review (never corrected), a difference within rounding is accepted."""
    _reject_unknown(inputs, set(), "m14_profil.repair")
    from hydra_etudes.m14_profil import repair

    items = _ref10_items("reading_repair")
    out: dict[str, Any] = {}
    notes: dict[str, str] = {}
    for key, spec in items.items():
        i = spec["inputs"]
        if "previous_abscisse" in i:
            r = repair.repair_abscisse(i["previous_abscisse"], i["partial"], i["abscisse_read"])
            out[key] = r.value
        else:
            r = repair.repair_projet(i["tn"], i["ecart"], i["projet_read"])
            out[key] = r.value if r.status == "repaired" else r.status
        notes[key] = f"{r.status}: {r.note}"
    out["_notes"] = notes
    return out


def m14_join_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 sheet_join (spec_M14 §1): P45 ends sheet 1/2 and starts 2/2: kept once; a repeated
    point that differs by more than the tolerance stops the join naming both sheets (None = ok)."""
    _reject_unknown(inputs, {"sheet_1", "sheet_2"}, "m14_profil.join_sheets")
    from hydra_etudes.m14_profil import join_sheets as js
    from hydra_etudes.m14_profil.model import ReadPoint, ReadSheet, ReadValue, TitleData

    def sheet(spec: Mapping[str, Any], end: str, d: float = 0.0) -> ReadSheet:
        pt = spec[end]
        p = ReadPoint(label=pt["point"])
        p.number = ReadValue.from_raw(pt["point"])
        p.pk, p.tn = ReadValue.from_raw(pt["pk"] + d), ReadValue.from_raw(pt["tn"])
        p.projet = ReadValue.from_raw(pt["projet"])
        a, b = str(spec["feuille"]).split("/")
        return ReadSheet([p], TitleData(pl=spec["pl"], sheet_index=int(a), sheet_total=int(b)))

    s1, s2 = inputs["sheet_1"], inputs["sheet_2"]
    joined = js.join_sheets([sheet(s1, "last"), sheet(s2, "first")])
    kept = sum(1 for p in joined.points if p.name == s1["last"]["point"])
    try:  # the same point 0.02 m further on the second sheet (tolerance 0.015 m)
        js.join_sheets([sheet(s1, "last"), sheet(s2, "first", 0.02)])
        failure: str | None = "aucune erreur à 0.02 m d'écart"
    except js.JoinError as exc:
        both = all(f"feuille {x}" in exc.message for x in ("1/2", "2/2"))
        failure = None if both else f"les deux feuilles ne sont pas nommées : {exc.message}"
    return {
        "joined_points_kept_once": kept,
        "mismatch_at_joint_is_failure": failure,
        "_notes": {"mismatch_at_joint_is_failure": "P45 at pk + 0.02 m on sheet 2/2"},
    }


def m14_title_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 title_parsing (spec_M14 §4): type, DE, PN of the printed title; a refoulement never
    takes the gravity default (None = holds)."""
    _reject_unknown(inputs, set(), "m14_profil.title")
    from hydra_etudes.m14_profil import title

    items = _ref10_items("title_parsing")
    out: dict[str, Any] = {
        key: title.pipe_summary(spec["inputs"]) for key, spec in items.items() if "inputs" in spec
    }
    from hydra_etudes.m14_profil import intake

    holds = (title.requires_pump_head("refoulement") and not title.requires_pump_head("gravity")
             and intake.refoulement_default_is_not_gravity())  # fmt: skip
    out["refoulement_never_takes_gravity_default"] = (
        None if holds else "un refoulement prendrait le défaut gravitaire"
    )
    return out


def m14_intake_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 units (spec_M14 §4): a flow typed in m3/h is converted to L/s with the unit table of
    M13; None = within the tolerance of the reference value (the item states a fact)."""
    _reject_unknown(inputs, set(), "m14_profil.intake")
    from hydra_etudes.m14_profil import intake

    spec = _ref10_items("units")["flow_m3h_detected"]
    typed = spec["inputs"]
    got = intake.parse_answer("Q_l_s", {"value": typed["value"], "unit": typed["unit_typed"]}).value
    ok = got is not None and abs(got - spec["value_l_s"]) <= spec.get("tol", 0.001) * spec["value_l_s"]
    return {"flow_m3h_detected": None if ok else f"{got} L/s au lieu de {spec['value_l_s']} L/s"}


def _depth_outputs(r: Any, numbered: bool) -> dict[str, Any]:
    """Items of the ref_10 / ref_10b depth review. Point lists are point numbers (1-based ordinal
    when the profile has no printed numbers); segment pairs are point numbers when printed, else the
    0-based positions of the two ends (ref_10 flat_stretch)."""
    pair = (lambda s: [s.number_0, s.number_1]) if numbered else (lambda s: [s.i0, s.i1])
    return {
        "depths_m": [p.depth_m for p in r.points],
        "warn_points_above_1_50": r.points_above_warn,
        "points_above_1_50": r.points_above_warn,
        "max_points_above_2_00": r.points_above_max,
        "points_above_2_00": r.points_above_max,
        "count_above_1_50": len(r.points_above_warn),
        "slope_warnings": [pair(s) for s in r.flat_segments],
        "flat_segments_below_0_20_pct": [pair(s) for s in r.flat_segments],
        "mean_depth_length_weighted_m": r.mean_depth_m,
        "excess_area_m2": r.excess_area_m2,
        "excess_area_above_1_20_m2": r.excess_area_m2,
        "excess_volume_m3": r.excess_volume_m3,
        "high_points_projet": [p.number for p in r.high_points],
        "low_points_projet": [p.number for p in r.low_points],
    }


def m14_depth_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 depth_review_mound / flat_stretch (spec_M14 §6.1): inputs are read from the block
    of the reference file; the private ref_10b depth_review_pl1 reads the truth CSV and is grey
    (NotImplementedError) when that file is absent."""
    from hydra_etudes.m14_profil import depth

    _reject_unknown(inputs, {"pk_m", "tn_m", "projet_m", "pipe_type", "data_file"}, "m14_profil.depth")
    if "pk_m" in inputs:
        r, _ = depth.review(inputs["pk_m"], inputs["tn_m"], inputs["projet_m"],
                            pipe_type=inputs.get("pipe_type", "refoulement"))  # fmt: skip
        return _depth_outputs(r, numbered=False)
    path = _ROOT / "data" / "real" / "guattar" / "PL1_guattar_messiouta_refoulement.csv"
    if not path.is_file():
        raise NotImplementedError("données privées absentes (data/real/guattar)")
    from hydra_etudes.m10_reseau.profile import load_profile

    prof = load_profile(path)
    pts = prof.points
    r, _ = depth.review([p.pk_m for p in pts], [p.tn_m for p in pts], [p.projet_m for p in pts],
                        pipe_type="refoulement", numbers=[p.point for p in pts], DE_mm=160)  # fmt: skip
    return _depth_outputs(r, numbered=True)


def _ref10_block(block: str) -> dict[str, Any]:
    import yaml

    path = Path(__file__).resolve().parents[2] / "tests" / "reference" / "ref_10_profil_universel.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))[block]


def m14_redesign_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """ref_10 redesign_already_optimal / redesign_saves_volume (spec_M14 §6.2): the profile is the
    block's own, or the block named by `same_as`; the private ref_10b redesign_pl1 reads the truth
    CSV (start and end fixed) and is grey when that file is absent."""
    from hydra_etudes.m14_profil import redesign

    _reject_unknown(inputs, {"pk_m", "tn_m", "projet_m", "same_as", "keep_directions", "fixed_points",
                             "pipe_type", "data_file"}, "m14_profil.redesign")  # fmt: skip
    if "pk_m" in inputs or "same_as" in inputs:
        src = _ref10_block(inputs["same_as"])["inputs"] if "same_as" in inputs else inputs
        r, _ = redesign.optimise(src["pk_m"], src["tn_m"], src["projet_m"],
                                 pipe_type=inputs.get("pipe_type", "refoulement"),
                                 keep_directions=inputs.get("keep_directions", True),
                                 fixed_points=inputs.get("fixed_points", []))  # fmt: skip
        out: dict[str, Any] = {
            "optimised_projet_m": r.projet_after_m,
            "message": r.message_code,
            "variant_B_proposed": None if r.variant_b is None else r.variant_b.message,
        }
        if r.review_after is not None:
            out |= {
                "depths_after_m": [p.depth_after_m for p in r.points],
                "excess_area_before_m2": r.excess_area_before_m2,
                "excess_area_after_m2": r.excess_area_after_m2,
                "volume_saved_m3": r.volume_saved_m3,
                # the item states a fact without a number: None = M10 checks were run again, else why not
                "hydraulic_checks_rerun": None if r.m10 is not None else "contrôles M10 non relancés",
            }
        return out
    path = _ROOT / "data" / "real" / "guattar" / "PL1_guattar_messiouta_refoulement.csv"
    if not path.is_file():
        raise NotImplementedError("données privées absentes (data/real/guattar)")
    from hydra_etudes.m10_reseau.profile import load_profile

    pts = load_profile(path).points
    r, _ = redesign.optimise([p.pk_m for p in pts], [p.tn_m for p in pts], [p.projet_m for p in pts],
                             numbers=[p.point for p in pts], DE_mm=160,
                             fixed_points=[0, len(pts) - 1])  # fmt: skip
    return {"proposal_made": r.status in ("proposal", "already_optimal") and r.adopted is False}


# --------------------------------------------------------------------------- #
# Registry. Every module string used in tests/reference is listed; None = to do.
# --------------------------------------------------------------------------- #

REGISTRY: dict[str, Adapter | None] = {
    "m5_rc_design.materials": m5_materials,
    "m1_hydraulics": m1_hydraulics_adapter,
    "m1b_epanet.validation": m1b_epanet_validation,
    "m2_geometry": m2_geometry_adapter,
    "m3_loads.hoop_tension": m3_hoop_adapter,
    "m3_loads.wind": m3_wind_adapter,
    "m3_loads.seismic_housner": m3_housner_adapter,
    "m5_rc_design.ring_tension_steel": m5_ring_tension_adapter,
    "m5_rc_design.hoop_steel": m5_hoop_steel_adapter,
    "m5_rc_design.circular_plate": m5_circular_plate_adapter,
    "m10_reseau.profile": m10_profile_adapter,
    "m10_reseau.pipes": m10_pipes_adapter,
    "m10_reseau.pv_reception": m10_pv_adapter,
    "m10_reseau.hydraulics": m10_hydraulics_adapter,
    "m10_reseau.slope_blocks": m10_slope_adapter,
    "m10_reseau.equipment": m10_equipment_adapter,
    "m10_reseau.water_hammer": m10_water_hammer_adapter,
    "m11_etude_aep.demand": m11_demand_adapter,
    "m11_etude_aep.reservoir_behaviour": m11_reservoir_adapter,
    "m11_etude_aep.pumping": m11_pumping_adapter,
    "m11_etude_aep.network": m11_network_adapter,
    "m11_etude_aep.water_hammer": m11_water_hammer_adapter,
    "m11_etude_aep.quantities": m11_quantities_adapter,
    "m12_reservoir.columns_frame": m12_columns_portal_adapter,
    "m12_reservoir.ground_hoop": m12_ground_hoop_adapter,
    "m12_reservoir.uplift": m12_uplift_adapter,
    "m12_reservoir.optimise": m12_optimiser_adapter,
    "m12_reservoir.llm_guard": m12_llm_guard_adapter,
    "m13_reseau.chaamba_rebuild": m13_chaamba_rebuild_adapter,
    "m13_reseau.demand_along_pipes": m13_demand_along_pipes_adapter,
    "m13_reseau.economic_diameter": m13_economic_diameter_adapter,
    "m13_reseau.inp_round_trip": m13_inp_round_trip_adapter,
    "m13_reseau.pains": m13_pains_adapter,
    "m13_reseau.topology": m13_topology_adapter,
    "m14_profil.repair": m14_repair_adapter,
    "m14_profil.join_sheets": m14_join_adapter,
    "m14_profil.title": m14_title_adapter,
    "m14_profil.depth": m14_depth_adapter,
    "m14_profil.redesign": m14_redesign_adapter,
    "m14_profil.intake": m14_intake_adapter,
}

# Blocks written without `expected`: block -> (inputs, expected)
BlockReader = Callable[[Mapping[str, Any]], tuple[dict[str, Any], dict[str, Any]]]
BLOCK_READERS: dict[str, BlockReader] = {
    "m10_reseau.slope_blocks": m10_slope_reader,
    "m10_reseau.equipment": m10_equipment_reader,
}


# Expected entries `{source: ...}` (values in a data file): module -> (key, spec, inputs) -> items
SourceReader = Callable[[str, Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]
SOURCE_READERS: dict[str, SourceReader] = {
    "m11_etude_aep.demand": m11_demand_sources,
    "m11_etude_aep.reservoir_behaviour": m11_reservoir_sources,
    "m11_etude_aep.network": m11_network_sources,
}


def get_adapter(module: str) -> Adapter | None:
    return REGISTRY.get(module)


def block_reader(module: str) -> BlockReader | None:
    return BLOCK_READERS.get(module)


def source_reader(module: str) -> SourceReader | None:
    return SOURCE_READERS.get(module)
