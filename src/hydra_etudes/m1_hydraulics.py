"""M1 — Hydraulics: needs, capacity, levels, pipes (spec_M1).

`run(inp) -> (HydraulicsResult, list[CalcStep])`. Every equation of spec_M1 is
one CalcStep (note chapter 3, sections 3.1-3.8). Inputs left as None are taken
from config/hydraulics.yaml (and checks.yaml / materials.yaml for the minimum
service pressure). Flows in m3/day, m3/h or L/s as named; levels in m.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import CalcStep, check, step

PipeRole = Literal["inlet", "outlet", "overflow", "drain"]
PIPE_ROLES: tuple[PipeRole, ...] = ("inlet", "outlet", "overflow", "drain")
REF = "spec_M1"


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class HydraulicsInput(BaseModel):
    """M1 inputs. None = take the value from config/hydraulics.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    P0: int = Field(gt=0, description="Population at year Y0.")
    growth_rate: float | None = Field(default=None, ge=0, description="τ, fraction per year.")
    horizon_years: int | None = Field(default=None, ge=0)
    dotation_l_per_day: float | None = Field(default=None, gt=0)
    extra_needs_m3_day: dict[str, float] = Field(default_factory=dict)
    losses: float | None = Field(default=None, ge=0, lt=1)
    Kmax_j: float | None = Field(default=None, gt=0)
    Kmin_j: float | None = Field(default=None, gt=0)
    alpha: float | None = Field(default=None, gt=0)
    beta: float | None = Field(default=None, gt=0, description="None = beta table.")
    peak_method: Literal["alpha_beta", "cp"] | None = None
    fire_reserve_m3: float | None = Field(default=None, ge=0)
    pumping_hours: int | None = Field(default=None, ge=1, le=24)
    # levels (all optional: levels are skipped if a ground level is missing)
    ground_level_tank_m: float | None = None
    critical_ground_level_m: float | None = None
    min_service_pressure_kpa: float | None = Field(default=None, gt=0)
    head_loss_to_critical_m: float | None = Field(default=None, ge=0)
    tank_volume_m3: float | None = Field(default=None, gt=0, description="Given volume.")
    tower_height_m: float | None = Field(default=None, gt=0, description="Given height.")
    water_depth_m: float | None = Field(default=None, gt=0)

    @classmethod
    def from_project(cls, p: ProjectInput, **overrides: Any) -> HydraulicsInput:
        data: dict[str, Any] = {
            "P0": p.population,
            "dotation_l_per_day": p.dotation_l_per_day,
            "ground_level_tank_m": p.ground_level_m,
            "critical_ground_level_m": p.critical_user_level_m,
            "tank_volume_m3": p.tank_volume_m3,
            "tower_height_m": p.tower_height_m,
        }
        data.update(overrides)
        return cls(**data)


class HourRow(BaseModel):
    hour: str  # "0-1" ... "23-24"
    consumption_pct: float
    supply_pct: float
    surplus_pct: float
    deficit_pct: float
    cumulative_pct: float


class Levels(BaseModel):
    Pmin_m: float
    Cr_m: float  # radier (tank floor) level
    Hs_m: float  # tank floor height above ground
    S_m2: float
    CTP_m: float  # overflow level
    C_fire_m: float  # top of fire reserve


class PipeRow(BaseModel):
    role: PipeRole
    material: str
    Q_m3_s: float
    D_calc_m: float
    DN_mm: int
    D_int_m: float
    V_m_s: float
    dH_m: float
    method: str
    velocity_ok: bool | None  # None = role not checked


class HydraulicsResult(BaseModel):
    Pn: float
    population_by_year: list[float]  # years 0..n; first = P0, last = Pn (chart only)
    Qdom_m3_day: float
    extra_m3_day: float
    Qmoy_j: float  # m3/day
    Qmax_j: float
    Qmin_j: float
    beta: float
    Kmax_h_alpha_beta: float
    Cp: float
    peak_method: str
    Kmax_h: float  # selected method
    Qp_m3_h: float
    Qp_l_s: float
    losses: float
    Qmax_j_total: float
    Qp_total_m3_h: float
    distribution_class: str
    pumping_hours: int
    hourly_table: list[HourRow]
    dV_plus_pct: float
    dV_minus_pct: float
    V_reg_m3: float
    V_fire_m3: float
    V_total_m3: float
    V_simplified_m3: float
    V_given_m3: float | None
    volume_ok: bool | None
    V_other_reservoir_m3: float
    levels: Levels | None
    pipes: list[PipeRow]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


class _Recorder:
    """Collects steps and returns values (keeps run() readable)."""

    def __init__(self) -> None:
        self.steps: list[CalcStep] = []

    def __call__(
        self,
        id: str,
        section: str,
        title: str,
        formula: str,
        vars: Mapping[str, Any],
        func: Callable[..., Any],
        unit: str,
        reference: str = REF,
        note: str = "",
    ) -> Any:
        s = step(
            "M1." + id, title, formula, vars, func, unit, reference, section=section, note=note
        )
        self.steps.append(s)
        return s.value

    def check(self, id: str, section: str, title: str, criterion: str, lhs: float,
              rhs: float, unit: str, lhs_symbol: str, rhs_symbol: str,
              sense: Literal["<=", ">="] = "<=", note: str = "") -> bool:  # fmt: skip
        s = check(
            "M1." + id, title, criterion, lhs, rhs, unit, REF, sense=sense,
            lhs_symbol=lhs_symbol, rhs_symbol=rhs_symbol, section=section, note=note,
        )  # fmt: skip
        self.steps.append(s)
        return bool(s.ok)


def _pick(value: Any, cfg: Mapping[str, Any], key: str) -> Any:
    return cfg[key] if value is None else value


def beta_from_table(pn: float, table: list[Mapping[str, float]], lookup: str) -> float:
    rows = sorted(table, key=lambda r: r["population"])
    if lookup == "upper_row":
        for r in rows:
            if pn <= r["population"]:
                return float(r["beta"])
        return float(rows[-1]["beta"])
    if lookup == "interpolate":
        if pn <= rows[0]["population"]:
            return float(rows[0]["beta"])
        for lo, hi in zip(rows, rows[1:], strict=False):
            if pn <= hi["population"]:
                t = (pn - lo["population"]) / (hi["population"] - lo["population"])
                return float(lo["beta"] + t * (hi["beta"] - lo["beta"]))
        return float(rows[-1]["beta"])
    raise ValueError(f"Unknown beta_lookup {lookup!r}")


def distribution_class(pn: float, cfg: Mapping[str, Any]) -> str:
    chosen = cfg["distribution_class"]
    if chosen != "auto":
        return str(chosen)
    for c in cfg["distribution_classes"]:
        if c["max_population"] is None or pn <= c["max_population"]:
            return str(c["name"])
    raise ValueError("No distribution class matches the population")


def hourly_balance(
    consumption_pct: list[float], pumping_hours: int, start_hour: int
) -> tuple[list[HourRow], float, float]:
    """24-hour balance. Returns (table, dV+max %, |dV-max| %)."""
    if len(consumption_pct) != 24:
        raise ValueError("Hourly distribution must have 24 values")
    if not math.isclose(sum(consumption_pct), 100.0, abs_tol=1e-6):
        raise ValueError(f"Hourly distribution sums to {sum(consumption_pct)}, not 100")
    pumping = {(start_hour + i) % 24 for i in range(pumping_hours)}
    rows: list[HourRow] = []
    cum = 0.0
    for h, c in enumerate(consumption_pct):
        s = 100.0 / pumping_hours if h in pumping else 0.0
        diff = s - c
        cum += diff
        rows.append(
            HourRow(
                hour=f"{h}-{h + 1}",
                consumption_pct=c,
                supply_pct=s,
                surplus_pct=max(diff, 0.0),
                deficit_pct=max(-diff, 0.0),
                cumulative_pct=cum,
            )
        )
    cums = [r.cumulative_pct for r in rows]
    return rows, max(0.0, max(cums)), abs(min(0.0, min(cums)))


def select_dn(
    d_calc: float, dn_list: list[Mapping[str, float]]
) -> tuple[Mapping[str, float], bool]:
    """Smallest standard pipe with internal diameter >= d_calc.

    Returns (row, fits). If no DN is large enough, the largest one is returned
    with fits=False (the step note says so; velocity is then above design).
    """
    rows = sorted(dn_list, key=lambda r: r["d_int_m"])
    for row in rows:
        if row["d_int_m"] >= d_calc:
            return row, True
    return rows[-1], False


def _ident(name: str) -> str:
    s = re.sub(r"\W", "_", name)
    return s if s and not s[0].isdigit() else f"q_{s}"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def run(
    inp: HydraulicsInput,
    *,
    cfg: Mapping[str, Any] | None = None,
    checks: Mapping[str, Any] | None = None,
    materials: Mapping[str, Any] | None = None,
) -> tuple[HydraulicsResult, list[CalcStep]]:
    """cfg/checks/materials = loaded config/hydraulics|checks|materials.yaml; each is
    read from disk only when None (and checks/materials only when levels are computed)."""
    c = load_config("hydraulics") if cfg is None else cfg
    r = _Recorder()

    # 3.1 Population ----------------------------------------------------------
    tau = _pick(inp.growth_rate, c, "growth_rate")
    n = _pick(inp.horizon_years, c, "horizon_years")
    rnd = bool(c["round_population"])

    def population(P0: float, tau: float, n: int) -> float:
        return round(P0 * (1 + tau) ** n) if rnd else P0 * (1 + tau) ** n

    pn = r(
        "POP.Pn", "3.1", "Population at horizon", "Pn = P0 * (1 + tau)^n",
        {"P0": inp.P0, "tau": tau, "n": n},
        population, "inhab", note="rounded to whole inhabitants" if rnd else "",
    )  # fmt: skip

    # 3.2 Needs ------------------------------------------------------------------
    d = _pick(inp.dotation_l_per_day, c, "dotation_l_per_day")
    qdom = r(
        "NEED.Qdom", "3.2", "Domestic need", "Qdom = Pn * d / 1000",
        {"Pn": pn, "d": d}, lambda Pn, d: Pn * d / 1000, "m3/day",
    )  # fmt: skip
    extra_vars = {_ident(k): float(v) for k, v in inp.extra_needs_m3_day.items()}
    extra = r(
        "NEED.extra", "3.2", "Other needs (equipment, schools, livestock…)",
        "E = " + (" + ".join(extra_vars) if extra_vars else "0"),
        extra_vars, lambda **kw: float(sum(kw.values())), "m3/day",
    )  # fmt: skip
    qmoy = r(
        "NEED.Qmoy_j", "3.2", "Average daily need", "Qmoy_j = Qdom + E",
        {"Qdom": qdom, "E": extra}, lambda Qdom, E: Qdom + E, "m3/day",
    )  # fmt: skip
    kmax_j = _pick(inp.Kmax_j, c, "Kmax_j")
    kmin_j = _pick(inp.Kmin_j, c, "Kmin_j")
    qmax = r(
        "NEED.Qmax_j", "3.2", "Maximum daily need", "Qmax_j = Kmax_j * Qmoy_j",
        {"Kmax_j": kmax_j, "Qmoy_j": qmoy}, lambda Kmax_j, Qmoy_j: Kmax_j * Qmoy_j, "m3/day",
    )  # fmt: skip
    qmin = r(
        "NEED.Qmin_j", "3.2", "Minimum daily need", "Qmin_j = Kmin_j * Qmoy_j",
        {"Kmin_j": kmin_j, "Qmoy_j": qmoy}, lambda Kmin_j, Qmoy_j: Kmin_j * Qmoy_j, "m3/day",
    )  # fmt: skip

    # 3.3 Hourly peak -----------------------------------------------------------
    alpha = _pick(inp.alpha, c, "alpha")
    if inp.beta is not None:
        beta = r(
            "PEAK.beta", "3.3", "Coefficient beta (given)", "beta = beta_given",
            {"beta_given": inp.beta}, lambda beta_given: beta_given, "-",
            reference="project input",
        )  # fmt: skip
    else:
        table, lookup = c["beta_table"], c["beta_lookup"]
        beta = r(
            "PEAK.beta", "3.3", "Coefficient beta from population table",
            "beta = beta_table(Pn)", {"Pn": pn},
            lambda Pn: beta_from_table(Pn, table, lookup), "-",
            reference="hydraulics.yaml beta_table", note=f"lookup: {lookup}",
        )  # fmt: skip
    k_ab = r(
        "PEAK.Kmax_h_ab", "3.3", "Hourly peak coefficient (alpha·beta)",
        "Kmax_h = alpha * beta", {"alpha": alpha, "beta": beta},
        lambda alpha, beta: alpha * beta, "-",
    )  # fmt: skip
    qmoy_ls = r(
        "PEAK.Qmoy_ls", "3.3", "Average flow in L/s", "Qmoy = Qmoy_j * 1000 / 86400",
        {"Qmoy_j": qmoy}, lambda Qmoy_j: Qmoy_j * 1000 / 86400, "L/s",
    )  # fmt: skip
    cp_cfg = c["cp"]
    cp = r(
        "PEAK.Cp", "3.3", "Hourly peak coefficient (Cp formula)",
        "Cp = min(a + b / sqrt(Qmoy), Cp_max)",
        {"a": cp_cfg["a"], "b": cp_cfg["b"], "Qmoy": qmoy_ls, "Cp_max": cp_cfg["cp_max"]},
        lambda a, b, Qmoy, Cp_max: min(a + b / math.sqrt(Qmoy), Cp_max), "-",
    )  # fmt: skip
    method = _pick(inp.peak_method, c, "peak_method")
    kmax_h = r(
        "PEAK.Kmax_h", "3.3", f"Hourly peak coefficient adopted ({method})",
        "Kmax_h = K_adopted", {"K_adopted": k_ab if method == "alpha_beta" else cp},
        lambda K_adopted: K_adopted, "-", note=f"method: {method}",
    )  # fmt: skip
    qp = r(
        "PEAK.Qp", "3.3", "Peak hourly flow", "Qp = Kmax_h * Qmax_j / 24",
        {"Kmax_h": kmax_h, "Qmax_j": qmax}, lambda Kmax_h, Qmax_j: Kmax_h * Qmax_j / 24, "m3/h",
    )  # fmt: skip
    qp_ls = r(
        "PEAK.Qp_ls", "3.3", "Peak hourly flow in L/s", "Qp_ls = Qp / 3.6",
        {"Qp": qp}, lambda Qp: Qp / 3.6, "L/s",
    )  # fmt: skip

    # 3.4 Losses ------------------------------------------------------------------
    losses = _pick(inp.losses, c, "losses")
    qmax_t = r(
        "LOSS.Qmax_j_total", "3.4", "Maximum daily flow including losses",
        "Qmax_j_tot = Qmax_j * (1 + losses)", {"Qmax_j": qmax, "losses": losses},
        lambda Qmax_j, losses: Qmax_j * (1 + losses), "m3/day",
    )  # fmt: skip
    qp_t = r(
        "LOSS.Qp_total", "3.4", "Peak hourly flow including losses",
        "Qp_tot = Qp * (1 + losses)", {"Qp": qp, "losses": losses},
        lambda Qp, losses: Qp * (1 + losses), "m3/h",
    )  # fmt: skip

    # 3.5 Capacity: hourly balance -----------------------------------------------
    cls = distribution_class(pn, c)
    n_pump = _pick(inp.pumping_hours, c, "pumping_hours")
    table_rows, _, _ = hourly_balance(
        list(c["hourly_distribution_pct"][cls]), n_pump, int(c["pumping_start_hour"])
    )
    note_bal = f"hourly table class {cls}, supply {n_pump} h/day"
    ref_bal = "hydraulics.yaml hourly_distribution_pct"
    cums: list[float] = []
    r_prev = 0.0
    for h, row in enumerate(table_rows):
        r_prev = r(
            f"CAP.R.{h:02d}", "3.5", f"Cumulative balance at end of hour {row.hour}",
            "R_h = R_prev + (S_h - C_h)",
            {"R_prev": r_prev, "S_h": row.supply_pct, "C_h": row.consumption_pct},
            lambda R_prev, S_h, C_h: R_prev + (S_h - C_h), "%", reference=ref_bal,
        )  # fmt: skip
        cums.append(r_prev)
    h_max = max(range(24), key=lambda i: cums[i])
    h_min = min(range(24), key=lambda i: cums[i])
    dvp = r(
        "CAP.dV_plus", "3.5", "Largest cumulative surplus", "dV_plus = max(0, R_max)",
        {"R_max": cums[h_max]}, lambda R_max: max(0.0, R_max), "%", reference=ref_bal,
        note=f"R_max = M1.CAP.R.{h_max:02d} (hour {table_rows[h_max].hour}); {note_bal}",
    )  # fmt: skip
    dvm = r(
        "CAP.dV_minus", "3.5", "Largest cumulative deficit (absolute)",
        "dV_minus = |min(0, R_min)|",
        {"R_min": cums[h_min]}, lambda R_min: abs(min(0.0, R_min)), "%", reference=ref_bal,
        note=f"R_min = M1.CAP.R.{h_min:02d} (hour {table_rows[h_min].hour}); {note_bal}",
    )  # fmt: skip
    v_reg = r(
        "CAP.V_reg", "3.5", "Regulation volume",
        "V_reg = (dV_plus + dV_minus) / 100 * Qmax_j_tot",
        {"dV_plus": dvp, "dV_minus": dvm, "Qmax_j_tot": qmax_t},
        lambda dV_plus, dV_minus, Qmax_j_tot: (dV_plus + dV_minus) / 100 * Qmax_j_tot, "m3",
    )  # fmt: skip
    v_fire = _pick(inp.fire_reserve_m3, c, "fire_reserve_m3")
    v_total = r(
        "CAP.V_total", "3.5", "Total storage volume", "V_total = V_reg + V_fire",
        {"V_reg": v_reg, "V_fire": v_fire}, lambda V_reg, V_fire: V_reg + V_fire, "m3",
    )  # fmt: skip
    v_given = inp.tank_volume_m3
    volume_ok: bool | None = None
    v_other = 0.0
    if v_given is not None:
        v_other = r(
            "CAP.V_other", "3.5", "Volume to be provided in another reservoir",
            "V_other = max(0, V_total - V_given)", {"V_total": v_total, "V_given": v_given},
            lambda V_total, V_given: max(0.0, V_total - V_given), "m3",
        )  # fmt: skip
        volume_ok = r.check(
            "CAP.check_volume", "3.5", "Given tank volume covers the need",
            "V_given >= V_total", v_given, v_total, "m3", "V_given", "V_total", sense=">=",
            note=(f"{v_other:.0f} m3 assumed in another reservoir" if v_other > 0 else ""),
        )  # fmt: skip

    # 3.6 Simplified method ----------------------------------------------------------
    v_simple = r(
        "CAP.V_simplified", "3.6", "Storage volume, simplified method",
        "V = k * Qmax_j_tot", {"k": c["simplified_k"], "Qmax_j_tot": qmax_t},
        lambda k, Qmax_j_tot: k * Qmax_j_tot, "m3", note="for comparison only",
    )  # fmt: skip

    # 3.7 Levels -------------------------------------------------------------------
    levels: Levels | None = None
    if inp.ground_level_tank_m is not None and inp.critical_ground_level_m is not None:
        if inp.min_service_pressure_kpa is not None:
            p_kpa, p_ref = inp.min_service_pressure_kpa, "project input"
        else:
            chk = load_config("checks") if checks is None else checks
            p_kpa = chk["hydraulics"]["min_service_pressure_kpa"]
            p_ref = "checks.yaml hydraulics.min_service_pressure_kpa"
        mat = load_config("materials") if materials is None else materials
        gamma_w = mat["water"]["unit_weight_kn_m3"]
        v_lev = v_given if v_given is not None else v_total
        levels = _levels(r, inp, c, v_lev, v_fire, p_kpa, p_ref, gamma_w)

    # 3.8 Pipes --------------------------------------------------------------------
    v_tank = v_given if v_given is not None else v_total
    q_inlet = qmax_t / n_pump / 3600  # m3/s
    flows: dict[PipeRole, tuple[str, dict[str, float], Callable[..., float]]] = {
        "inlet": ("Q = Qmax_j_tot / (N_p * 3600)", {"Qmax_j_tot": qmax_t, "N_p": n_pump},
                  lambda Qmax_j_tot, N_p: Qmax_j_tot / (N_p * 3600)),
        "outlet": ("Q = Qp_tot / 3600", {"Qp_tot": qp_t}, lambda Qp_tot: Qp_tot / 3600),
        "overflow": ("Q = Q_inlet", {"Q_inlet": q_inlet}, lambda Q_inlet: Q_inlet),
        "drain": ("Q = V / (N_d * 3600)", {"V": v_tank, "N_d": c["drain_hours"]},
                  lambda V, N_d: V / (N_d * 3600)),
    }  # fmt: skip
    pipes = [_pipe(r, role, i + 1, *flows[role], c) for i, role in enumerate(PIPE_ROLES)]

    result = HydraulicsResult(
        Pn=pn, population_by_year=[population(inp.P0, tau, y) for y in range(n + 1)],
        Qdom_m3_day=qdom, extra_m3_day=extra, Qmoy_j=qmoy, Qmax_j=qmax, Qmin_j=qmin,
        beta=beta, Kmax_h_alpha_beta=k_ab, Cp=cp, peak_method=method, Kmax_h=kmax_h,
        Qp_m3_h=qp, Qp_l_s=qp_ls, losses=losses, Qmax_j_total=qmax_t, Qp_total_m3_h=qp_t,
        distribution_class=cls, pumping_hours=n_pump, hourly_table=table_rows,
        dV_plus_pct=dvp, dV_minus_pct=dvm, V_reg_m3=v_reg, V_fire_m3=v_fire,
        V_total_m3=v_total, V_simplified_m3=v_simple, V_given_m3=v_given,
        volume_ok=volume_ok, V_other_reservoir_m3=v_other, levels=levels, pipes=pipes,
    )  # fmt: skip
    return result, r.steps


def _levels(
    r: _Recorder,
    inp: HydraulicsInput,
    c: Mapping[str, Any],
    v_tank: float,
    v_fire: float,
    p_kpa: float,
    p_ref: str,
    gamma_w: float,
) -> Levels:
    """Pure: every config value is passed in (no load_config here)."""
    pmin = r(
        "LEV.Pmin", "3.7", "Minimum service pressure as water head", "Pmin = p_min / gamma_w",
        {"p_min": p_kpa, "gamma_w": gamma_w}, lambda p_min, gamma_w: p_min / gamma_w, "m",
        reference=p_ref,
    )  # fmt: skip
    dh = _pick(inp.head_loss_to_critical_m, c, "head_loss_to_critical_m")
    cr = r(
        "LEV.Cr", "3.7", "Tank floor (radier) level", "Cr = CTN_crit + Pmin + dH",
        {"CTN_crit": inp.critical_ground_level_m, "Pmin": pmin, "dH": dh},
        lambda CTN_crit, Pmin, dH: CTN_crit + Pmin + dH, "m",
    )  # fmt: skip
    hs = r(
        "LEV.Hs", "3.7", "Tank floor height above ground", "Hs = Cr - CTN_tank",
        {"Cr": cr, "CTN_tank": inp.ground_level_tank_m}, lambda Cr, CTN_tank: Cr - CTN_tank, "m",
    )  # fmt: skip
    if inp.tower_height_m is not None:
        r.check(
            "LEV.check_height", "3.7", "Given tower height gives the minimum pressure",
            "H_given >= Hs", inp.tower_height_m, hs, "m", "H_given", "Hs", sense=">=",
        )  # fmt: skip
    hw = _pick(inp.water_depth_m, c, "water_depth_m")
    s = r(
        "LEV.S", "3.7", "Tank plan area", "S = V_tank / Hw", {"V_tank": v_tank, "Hw": hw},
        lambda V_tank, Hw: V_tank / Hw, "m2",
    )  # fmt: skip
    ctp = r(
        "LEV.CTP", "3.7", "Overflow level", "CTP = Cr + Hw", {"Cr": cr, "Hw": hw},
        lambda Cr, Hw: Cr + Hw, "m",
    )  # fmt: skip
    c_fire = r(
        "LEV.C_fire", "3.7", "Top of fire reserve level", "C_fire = Cr + V_fire / S",
        {"Cr": cr, "V_fire": v_fire, "S": s}, lambda Cr, V_fire, S: Cr + V_fire / S, "m",
    )  # fmt: skip
    r.check(
        "LEV.check_fire", "3.7", "Fire reserve fits in the tank", "C_fire <= CTP",
        c_fire, ctp, "m", "C_fire", "CTP",
    )  # fmt: skip
    return Levels(Pmin_m=pmin, Cr_m=cr, Hs_m=hs, S_m2=s, CTP_m=ctp, C_fire_m=c_fire)


def _pipe(
    r: _Recorder,
    role: PipeRole,
    idx: int,
    q_formula: str,
    q_vars: dict[str, float],
    q_func: Callable[..., float],
    c: Mapping[str, Any],
) -> PipeRow:
    sec = f"3.8.{idx}"
    p = c["pipes"][role]
    mat = c["materials"][p["material"]]
    pid = f"PIPE.{role}."
    q = r(pid + "Q", sec, f"Design flow — {role} pipe", q_formula, q_vars, q_func, "m3/s")
    d_calc = r(
        pid + "D_calc", sec, f"Theoretical diameter — {role} pipe", "D = sqrt(4 * Q / (pi * V))",
        {"Q": q, "V": p["velocity_m_s"]}, lambda Q, V: math.sqrt(4 * Q / (math.pi * V)), "m",
    )  # fmt: skip
    dn, fits = select_dn(d_calc, mat["dn_list"])
    dn_note = "" if fits else "largest DN in list is too small: parallel pipes or larger DN"
    d_int = r(
        pid + "DN", sec, f"Standard pipe adopted — {role}: DN {dn['dn_mm']} {p['material']}",
        "D_int = next_DN(D)", {"D": d_calc}, lambda D: float(dn["d_int_m"]), "m",
        reference=f"hydraulics.yaml materials.{p['material']}.dn_list", note=dn_note,
    )  # fmt: skip
    v = r(
        pid + "V", sec, f"Actual velocity — {role} pipe", "V = 4 * Q / (pi * D_int^2)",
        {"Q": q, "D_int": d_int}, lambda Q, D_int: 4 * Q / (math.pi * D_int**2), "m/s",
    )  # fmt: skip
    v_ok: bool | None = None
    if role in c["velocity_check_roles"]:
        lo = r.check(
            pid + "check_Vmin", sec, f"Minimum velocity — {role} pipe", "V >= Vmin",
            v, c["velocity_min_m_s"], "m/s", "V", "Vmin", sense=">=",
        )  # fmt: skip
        hi = r.check(
            pid + "check_Vmax", sec, f"Maximum velocity — {role} pipe", "V <= Vmax",
            v, c["velocity_max_m_s"], "m/s", "V", "Vmax",
        )  # fmt: skip
        v_ok = lo and hi
    length = p["length_m"]
    method = c["head_loss_method"]
    if method == "darcy":
        re_ = r(
            pid + "Re", sec, f"Reynolds number — {role} pipe", "Re = V * D_int / nu",
            {"V": v, "D_int": d_int, "nu": c["kinematic_viscosity_m2_s"]},
            lambda V, D_int, nu: V * D_int / nu, "-",
        )  # fmt: skip
        sj = c["swamee_jain"]
        f = r(
            pid + "f", sec, f"Friction factor (Swamee-Jain) — {role} pipe",
            "f = a / log10(eps / (b * D_int) + c / Re^d)^2",
            {"a": sj["a"], "eps": mat["roughness_m"], "b": sj["b"], "D_int": d_int,
             "c": sj["c"], "Re": re_, "d": sj["d"]},
            lambda a, eps, b, D_int, c, Re, d: a / math.log10(eps / (b * D_int) + c / Re**d) ** 2,
            "-", reference="Swamee-Jain (1976)",
        )  # fmt: skip
        dh = r(
            pid + "dH", sec, f"Head loss (Darcy-Weisbach) — {role} pipe",
            "dH = f * L / D_int * V^2 / (2 * g)",
            {"f": f, "L": length, "D_int": d_int, "V": v, "g": c["g_m_s2"]},
            lambda f, L, D_int, V, g: f * L / D_int * V**2 / (2 * g), "m",
            reference="Darcy-Weisbach",
        )  # fmt: skip
    elif method == "hazen_williams":
        hw = c["hazen_williams"]
        dh = r(
            pid + "dH", sec, f"Head loss (Hazen-Williams) — {role} pipe",
            "dH = k * L * Q^n_q / (C^n_q * D_int^n_d)",
            {"k": hw["k"], "L": length, "Q": q, "n_q": hw["n_q"], "C": mat["hazen_williams_c"],
             "D_int": d_int, "n_d": hw["n_d"]},
            lambda k, L, Q, n_q, C, D_int, n_d: k * L * Q**n_q / (C**n_q * D_int**n_d),
            "m", reference="Hazen-Williams",
        )  # fmt: skip
    else:
        raise ValueError(f"Unknown head_loss_method {method!r}")
    return PipeRow(
        role=role, material=p["material"], Q_m3_s=q, D_calc_m=d_calc, DN_mm=int(dn["dn_mm"]),
        D_int_m=d_int, V_m_s=v, dH_m=dh, method=method, velocity_ok=v_ok,
    )  # fmt: skip
