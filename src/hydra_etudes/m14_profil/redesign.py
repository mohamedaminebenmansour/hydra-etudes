"""Optimised line of a pipe profile (spec_M14 §6.2). PROTOTYPE - NOT FOR CONSTRUCTION.

A PROPOSAL, never adopted automatically. Linear programme (scipy.optimize.linprog, HiGHS):
variables = pipe levels z_i; maximise the length-weighted sum of z (= minimise the excavation);
the direction of every segment as drawn is kept with its minimum slope (so the high points
(ventouses) and the low points (vidanges) stay where they are); fixed points (start, end, fonçage /
crossings read on the drawing, user pins) keep their drawn level; cover TN - z >= max(depth_min,
depth_target) on the free points; the depth above depth_warn is a soft penalty.
Variant B (separate): the direction may change on the segments touching a point deeper than
depth_max; every new high / low point is priced with one ventouse / vidange + chamber (M10 prices).
The depth review, the volume and cost are those of depth.py (no formula repeated); the M10 checks
(slope blocks, equipment, hydraulics when a pipe and a scenario are given) are re-run on the new
line with the M10 functions. No threshold here: config/profile_rules.yaml (+ network_costs.yaml).
"""

from __future__ import annotations

import itertools
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import linprog

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import equipment as m10_equipment
from hydra_etudes.m10_reseau import hydraulics as m10_hydraulics
from hydra_etudes.m10_reseau import slope_blocks as m10_slopes
from hydra_etudes.m10_reseau.profile import Profile, ProfilePoint
from hydra_etudes.m14_profil import depth as dp
from hydra_etudes.m14_profil.depth import PROTOTYPE, DepthReview, PipeType
from hydra_etudes.m14_profil.model import ReadProfile
from hydra_etudes.trace import CalcStep, check, make_step, step

SECTION = "M14 §6.2"
REF = "spec_M14 §6.2 ; config/profile_rules.yaml redesign"
CFG_REF = "config/profile_rules.yaml"
Status = Literal["proposal", "already_optimal", "infeasible"]
Direction = Literal["rising", "falling", "level"]

MSG_ALREADY_OPTIMAL = (
    "La ligne dessinée est déjà optimale selon les règles (sens des tronçons conservés, pentes "
    "minimales, couverture, points fixes) : aucune modification proposée."
)


class RedesignPoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int
    number: int
    pk_m: float
    tn_m: float
    projet_before_m: float
    projet_after_m: float
    depth_before_m: float
    depth_after_m: float
    fixed: bool
    change_m: float  # after - before (> 0 = line raised)


class NewEquipment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Literal["ventouse", "vidange"]
    index: int
    number: int
    pk_m: float
    z_m: float
    cost: float  # equipment + chambers, DEMO price
    reason: str


class M10Checks(BaseModel):
    """The M10 checks run again on the new line (before / after)."""

    model_config = ConfigDict(extra="forbid")

    flat_length_before_m: float
    flat_length_after_m: float
    equipment_before: list[str]  # "ventouse P18"
    equipment_after: list[str]
    equipment_comparison_before: str = ""
    equipment_comparison_after: str = ""
    hydraulics: dict[str, Any] | None = None  # None: no pipe / scenario given
    messages: list[str] = Field(default_factory=list)


class VariantB(BaseModel):
    """Direction changes allowed where the depth exceeds depth_max. Shown apart, never adopted."""

    model_config = ConfigDict(extra="forbid")

    label: str = PROTOTYPE
    free_segments: list[tuple[int, int]]  # index pairs whose direction was left free
    directions: dict[str, str]  # "i-j" -> direction chosen
    projet_after_m: list[float]
    depth_after_m: list[float]
    max_depth_after_m: float
    excess_volume_m3: float
    volume_saved_vs_drawn_m3: float
    volume_saved_vs_A_m3: float
    excavation_saved_cost: float  # vs the drawn line
    new_equipment: list[NewEquipment]
    removed_equipment: list[str]
    equipment_cost: float
    net_gain: float  # excavation saved - equipment cost, vs the drawn line (> 0 = worth it)
    worthwhile: bool
    currency: str
    message: str  # « -X m³ de déblai, +1 ventouse ... »


class RedesignResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = PROTOTYPE
    adopted: bool = False  # a proposal is never adopted automatically
    status: Status
    message_code: str  # proposal | already_optimal | infeasible
    message: str  # French
    pipe_type: PipeType
    DE_mm: float | None = None
    points: list[RedesignPoint] = Field(default_factory=list)
    fixed_points: list[int] = Field(default_factory=list)  # point numbers
    review_before: DepthReview | None = None
    review_after: DepthReview | None = None
    excess_area_before_m2: float | None = None
    excess_area_after_m2: float | None = None
    volume_saved_m3: float | None = None
    cost_saved: float | None = None
    currency: str = ""
    max_depth_before_m: float | None = None
    max_depth_after_m: float | None = None
    mean_depth_before_m: float | None = None
    mean_depth_after_m: float | None = None
    new_equipment: list[NewEquipment] = Field(default_factory=list)
    m10: M10Checks | None = None
    variant_b: VariantB | None = None
    flags: list[str] = Field(default_factory=list)  # French
    rules: dict[str, Any] = Field(default_factory=dict)

    @property
    def projet_after_m(self) -> list[float]:
        return [p.projet_after_m for p in self.points]


# --------------------------------------------------------------------------- #
# Fixed points read on the drawing
# --------------------------------------------------------------------------- #


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def fixed_points_from_profile(
    prof: ReadProfile, pins: Sequence[int] = (), rules: Mapping[str, Any] | None = None
) -> list[int]:
    """0-based positions of the fixed points of a read profile: start, end, every equipment label
    of the drawing that names a fonçage / crossing (config redesign.fixed_equipment_words) and the
    user pins (positions)."""
    rules = rules or load_config("profile_rules")
    words = [_plain(w) for w in rules["redesign"]["fixed_equipment_words"]]
    n = len(prof.points)
    fixed = {0, n - 1, *pins}
    by_number = {int(p.number.value): i for i, p in enumerate(prof.points) if p.number.value is not None}
    for eq in prof.equipment:
        text = _plain(f"{eq.get('name', '')} {eq.get('label', '')}")
        near = eq.get("nearest_point")
        if any(w in text for w in words) and near is not None and int(near) in by_number:
            fixed.add(by_number[int(near)])
    return sorted(i for i in fixed if 0 <= i < n)


def optimise_read_profile(
    prof: ReadProfile, *, pins: Sequence[int] = (), **kw: Any
) -> tuple[RedesignResult, list[CalcStep]]:
    """optimise() on a ReadProfile (every point must have PK, TN and projet)."""
    pts = prof.points
    if any(p.pk.value is None or p.tn.value is None or p.projet.value is None for p in pts):
        raise ValueError("Profil en long : toutes les valeurs PK, TN et projet doivent être lues")
    nums = [int(p.number.value) if p.number.value is not None else i + 1 for i, p in enumerate(pts)]
    real = [
        m10_equipment.RealEquipment(type=str(e["name"]).lower(), pk_m=e["pk_approx_m"],
                                    point=e.get("nearest_point"))
        for e in prof.equipment
        if str(e.get("name", "")).lower() in m10_equipment.KINDS and e.get("pk_approx_m") is not None
    ]  # fmt: skip
    return optimise(
        [p.pk.value for p in pts], [p.tn.value for p in pts], [p.projet.value for p in pts],  # type: ignore[misc]
        pipe_type=prof.title.type or "refoulement", numbers=nums, DE_mm=prof.title.DE_mm,  # type: ignore[arg-type]
        fixed_points=fixed_points_from_profile(prof, pins, kw.get("rules")),
        real_equipment=real or None, **kw,
    )  # fmt: skip


# --------------------------------------------------------------------------- #
# The linear programme
# --------------------------------------------------------------------------- #


def _directions(projet: Sequence[float], eps: float) -> list[Direction]:
    out: list[Direction] = []
    for i in range(len(projet) - 1):
        dz = projet[i + 1] - projet[i]
        out.append("level" if abs(dz) <= eps else ("rising" if dz > 0 else "falling"))
    return out


def _solve(
    pk: Sequence[float], tn: Sequence[float], projet: Sequence[float], directions: Sequence[Direction],
    fixed: set[int], pipe_type: PipeType, rules: Mapping[str, Any], *, use_slopes: bool = True,
    use_fixed: bool = True,
) -> tuple[list[float] | None, float | None, str]:
    """(levels, objective, status text). levels None when infeasible."""
    n = len(pk)
    dr, sl, rd = rules["depth"], rules["slope"], rules["redesign"]
    cover = max(dr["depth_min_m"], dr["depth_target_m"])
    L = [pk[i + 1] - pk[i] for i in range(n - 1)]
    w = np.array([((L[i - 1] if i > 0 else 0.0) + (L[i] if i < n - 1 else 0.0)) / 2.0 for i in range(n)])
    zref = float(np.mean(tn))  # shifted levels u = z - zref (conditioning)
    pen = float(rd["warn_penalty_weight"])
    c = np.concatenate([-w, pen * w])  # minimise -sum(w u) + pen sum(w s)
    rows: list[np.ndarray] = []
    rhs: list[float] = []
    eq_rows: list[np.ndarray] = []
    eq_rhs: list[float] = []

    def row(**coef: Any) -> np.ndarray:
        r = np.zeros(2 * n)
        for k, v in coef.items():
            r[int(k[1:])] = v
        return r

    for i in range(n):  # soft warn: (TN - z) - s <= depth_warn
        r = np.zeros(2 * n)
        r[i], r[n + i] = -1.0, -1.0
        rows.append(r)
        rhs.append(dr["depth_warn_m"] - (tn[i] - zref))
    if use_slopes:
        for i in range(n - 1):
            d = directions[i]
            if d == "level":
                r = np.zeros(2 * n)
                r[i], r[i + 1] = 1.0, -1.0
                eq_rows.append(r)
                eq_rhs.append(0.0)
                continue
            limit, _ = dp.min_slope_limit(d, pipe_type, sl)
            need = limit / 100.0 * L[i]
            r = np.zeros(2 * n)
            if d == "rising":  # z_{i+1} - z_i >= need
                r[i], r[i + 1] = 1.0, -1.0
            else:  # z_i - z_{i+1} >= need
                r[i], r[i + 1] = -1.0, 1.0
            rows.append(r)
            rhs.append(-need)
    bounds: list[tuple[float | None, float | None]] = []
    for i in range(n):
        if use_fixed and i in fixed:
            u = projet[i] - zref
            bounds.append((u, u))
        else:
            bounds.append((None, tn[i] - cover - zref))
    bounds += [(0.0, None)] * n
    res = linprog(
        c, A_ub=np.array(rows) if rows else None, b_ub=np.array(rhs) if rhs else None,
        A_eq=np.array(eq_rows) if eq_rows else None, b_eq=np.array(eq_rhs) if eq_rows else None,
        bounds=bounds, method="highs",
    )  # fmt: skip
    if res.status != 0:
        return None, None, str(res.message)
    z = [round(float(res.x[i]) + zref, 6) for i in range(n)]
    return z, float(res.fun), "optimal"


def _infeasible_message(
    pk: Sequence[float], tn: Sequence[float], projet: Sequence[float], directions: Sequence[Direction],
    fixed: set[int], pipe_type: PipeType, rules: Mapping[str, Any],
) -> str:
    """French reason of an infeasible programme, found by relaxing one family of constraints."""
    base = ("Aucune ligne ne respecte à la fois la couverture minimale, les pentes minimales avec le "
            "sens dessiné et les points fixes. ")  # fmt: skip
    hints: list[str] = []
    if _solve(pk, tn, projet, directions, fixed, pipe_type, rules, use_slopes=False)[0] is not None:
        hints.append("sans les pentes minimales le problème a une solution : les pentes imposées entre "
                     "points fixes sont incompatibles avec la couverture")  # fmt: skip
    if fixed and _solve(pk, tn, projet, directions, fixed, pipe_type, rules, use_fixed=False)[0] is not None:
        hints.append("sans les points fixes le problème a une solution : libérer ou déplacer un point fixe "
                     "(raccordement, fonçage, point imposé)")  # fmt: skip
    if not hints:
        hints.append("même sans pentes ni points fixes la couverture seule est impossible : vérifier le TN")
    return base + "; ".join(hints).capitalize() + ". Aucune ligne optimisée n'est proposée."


# --------------------------------------------------------------------------- #
# M10 checks on a line
# --------------------------------------------------------------------------- #


def _m10_profile(pk: Sequence[float], tn: Sequence[float], z: Sequence[float], nums: Sequence[int]) -> Profile:
    cfg = load_config("network_criteria")["profile"]
    pts = tuple(ProfilePoint(point=nums[i], pk_m=pk[i], tn_m=tn[i], projet_m=z[i], depth_m=round(tn[i] - z[i], 9))
                for i in range(len(pk)))  # fmt: skip
    return Profile(points=pts, level_reference=cfg["level_reference"])


def _m10_run(
    prof: Profile, real: Sequence[Any] | None, DE_mm: float | None, pipe: Any, scenario: Any, tag: str,
) -> tuple[dict[str, Any], list[CalcStep]]:
    steps: list[CalcStep] = []
    out: dict[str, Any] = {}
    sres, ss = m10_slopes.run(prof)
    steps += ss
    out["flat_length_m"] = sres.flat_length_m
    eres, es = m10_equipment.run(prof, real, DE_m=None if DE_mm is None else DE_mm / 1000.0)
    steps += es
    out["equipment"] = [f"{p.type} P{p.point}" for p in eres.proposals]
    out["comparison"] = eres.comparison_text
    out["hydraulics"] = None
    if pipe is not None and scenario is not None:
        hres, hs = m10_hydraulics.run(prof, pipe, scenario)
        steps += hs
        out["hydraulics"] = {
            "ok": hres.ok, "failed": list(hres.failed), "P_stat_max_bar": hres.P_stat_max_bar,
            "P_dyn_min_m": hres.P_dyn_min_m, "PN_limit_bar": hres.PN_limit_bar,
            "proposal": hres.proposal.text,
        }  # fmt: skip
    return out, [s.model_copy(update={"id": f"M14.RED.{tag}.{s.id}"}) for s in steps]


# --------------------------------------------------------------------------- #
# Main function
# --------------------------------------------------------------------------- #


def optimise(
    pk_m: Sequence[float],
    tn_m: Sequence[float],
    projet_m: Sequence[float],
    *,
    pipe_type: PipeType = "refoulement",
    numbers: Sequence[int] | None = None,
    DE_mm: float | None = None,
    keep_directions: bool = True,
    fixed_points: Sequence[int] = (),
    variant_b: bool = True,
    real_equipment: Sequence[Any] | None = None,
    pipe: Any = None,
    scenario: Any = None,
    rules: Mapping[str, Any] | None = None,
    prices: Mapping[str, Any] | None = None,
) -> tuple[RedesignResult, list[CalcStep]]:
    """Optimised line of one pipe (a proposal). fixed_points = 0-based positions whose drawn level is
    kept (start, end, fonçage, pins). pipe + scenario (M10 Pipe, Scenario): hydraulics run again."""
    n = len(pk_m)
    if not (len(tn_m) == len(projet_m) == n) or n < 2:
        raise ValueError("Profil en long : au moins 2 points et autant de PK, TN et projet")
    if any(pk_m[i + 1] <= pk_m[i] for i in range(n - 1)):
        raise ValueError("Profil en long : les PK doivent être strictement croissants")
    if any(not 0 <= i < n for i in fixed_points):
        raise ValueError("Profil en long : point fixe hors du profil")
    rules = rules or load_config("profile_rules")
    prices = prices or load_config("network_costs")
    nums = list(numbers) if numbers is not None else list(range(1, n + 1))
    dr, sl, rd = rules["depth"], rules["slope"], rules["redesign"]
    cover = max(dr["depth_min_m"], dr["depth_target_m"])
    fixed = set(int(i) for i in fixed_points)
    steps: list[CalcStep] = []

    rev0, st0 = dp.review(pk_m, tn_m, projet_m, pipe_type=pipe_type, numbers=nums, DE_mm=DE_mm,
                          rules=rules, prices=prices)  # fmt: skip
    steps += [s.model_copy(update={"id": f"M14.RED.avant.{s.id.split('.', 1)[1]}"}) for s in st0]
    currency = rev0.currency
    flags = [PROTOTYPE, "Profondeur = TN - projet ; ce que « projet » désigne sur le plan (axe ou génératrice) est à confirmer."]  # fmt: skip
    flags += rev0.warnings
    steps.append(make_step("M14.RED.fixed", "Points fixes (niveau dessiné conservé)", "début, fin, fonçages, points imposés",
                           {"n_fixed": len(fixed)}, len(fixed), "-", REF, section=SECTION,
                           note="points : " + (", ".join(f"P{nums[i]}" for i in sorted(fixed)) or "aucun")))  # fmt: skip
    for i in sorted(fixed):
        if tn_m[i] - projet_m[i] < dr["depth_min_m"] - dr["float_eps_m"]:
            flags.append(f"Point fixe P{nums[i]} : profondeur {tn_m[i] - projet_m[i]:.2f} m sous le minimum {dr['depth_min_m']:g} m (niveau conservé tel que dessiné).")  # fmt: skip

    dirs = _directions(projet_m, sl["extremum_eps_m"]) if keep_directions else ["falling"] * (n - 1)
    # keep_directions False: no direction is kept (every segment free): the slope rows are dropped
    z, obj, status_text = _solve(pk_m, tn_m, projet_m, dirs, fixed, pipe_type, rules, use_slopes=keep_directions)  # fmt: skip
    base_kw = dict(pipe_type=pipe_type, DE_mm=DE_mm, fixed_points=[nums[i] for i in sorted(fixed)],
                   currency=currency, rules=dict(rev0.rules))  # fmt: skip
    if z is None:
        msg = _infeasible_message(pk_m, tn_m, projet_m, dirs, fixed, pipe_type, rules)
        steps.append(make_step("M14.RED.lp", "Programme linéaire de la ligne optimisée", "max sum(w z) sous contraintes",
                               {"n": n}, 0, "-", REF, section=SECTION, note=f"infaisable ({status_text})"))  # fmt: skip
        res = RedesignResult(status="infeasible", message_code="infeasible", message=msg, flags=flags,
                             review_before=rev0, **base_kw)  # fmt: skip
        return res, steps

    # ---- steps of the solution
    L = [pk_m[i + 1] - pk_m[i] for i in range(n - 1)]
    for i in range(n):
        wi = ((L[i - 1] if i > 0 else 0.0) + (L[i] if i < n - 1 else 0.0)) / 2.0
        steps.append(step(f"M14.RED.w.{nums[i]}", f"Poids du point {nums[i]} dans l'objectif", "w = (L_amont + L_aval) / 2",
                          {"L_amont": L[i - 1] if i > 0 else 0.0, "L_aval": L[i] if i < n - 1 else 0.0},
                          lambda L_amont, L_aval: (L_amont + L_aval) / 2.0, "m", REF, section=SECTION))  # fmt: skip
        ub = tn_m[i] - cover
        steps.append(make_step(f"M14.RED.z.{nums[i]}", f"Niveau projet optimisé au point {nums[i]}",
                               "z* = solution du programme linéaire, z <= TN - max(d_min, d_cible)",
                               {"TN": tn_m[i], "cover": cover, "z_max": ub, "z_dessiné": projet_m[i], "w": wi,
                                "fixe": 1 if i in fixed else 0},
                               z[i], "m", f"{REF} ; scipy.optimize.linprog (HiGHS)", section=SECTION,
                               note="point fixe : niveau dessiné conservé" if i in fixed else ""))  # fmt: skip
        if i not in fixed:
            steps.append(check(f"M14.RED.cover.{nums[i]}", f"Couverture minimale au point {nums[i]} (ligne optimisée)",
                               "d >= max(d_min, d_cible)", round(tn_m[i] - z[i], 9), cover - dr["float_eps_m"], "m",
                               f"{CFG_REF} depth", sense=">=", lhs_symbol="d", rhs_symbol="d_requis", section=SECTION))  # fmt: skip
    steps.append(make_step("M14.RED.obj", "Valeur de l'objectif (Σ w z - pénalité)", "J = Σ w_i z_i - p Σ w_i s_i",
                           {"n": n, "p": rd["warn_penalty_weight"]}, -obj if obj is not None else 0.0, "m2", REF,
                           section=SECTION, note="valeur sur les niveaux décalés du TN moyen"))  # fmt: skip

    # ---- the reviews of the new line (depth.py)
    rev1, st1 = dp.review(pk_m, tn_m, z, pipe_type=pipe_type, numbers=nums, DE_mm=DE_mm, rules=rules, prices=prices)
    steps += [s.model_copy(update={"id": f"M14.RED.apres.{s.id.split('.', 1)[1]}"}) for s in st1]
    saved_v = rev0.excess_volume_m3 - rev1.excess_volume_m3
    saved_c = rev0.excess_cost - rev1.excess_cost
    steps.append(step("M14.RED.saved.volume", "Volume de déblai économisé", "ΔV = V_avant - V_après",
                      {"V_avant": rev0.excess_volume_m3, "V_après": rev1.excess_volume_m3}, lambda V_avant, V_après: V_avant - V_après,
                      "m3", f"{REF} ; M14 §6.1", section=SECTION))  # fmt: skip
    steps.append(step("M14.RED.saved.cost", "Coût de déblai économisé (prix DEMO)", "ΔC = C_avant - C_après",
                      {"C_avant": rev0.excess_cost, "C_après": rev1.excess_cost}, lambda C_avant, C_après: C_avant - C_après,
                      currency or "-", f"{REF} ; config/network_costs.yaml", section=SECTION,
                      note=str(prices.get("price_label", ""))))  # fmt: skip

    tol = rd["already_optimal_tol_m"]
    moved = max(abs(z[i] - projet_m[i]) for i in range(n))
    already = moved <= tol
    steps.append(check("M14.RED.moved", "Plus grand déplacement d'un niveau", "max|z* - z_dessiné| <= tolérance",
                       moved, tol, "m", f"{CFG_REF} redesign.already_optimal_tol_m", sense="<=", lhs_symbol="dz",
                       rhs_symbol="tol", section=SECTION, note="dans la tolérance : ligne déjà optimale"))  # fmt: skip

    pts = [RedesignPoint(index=i, number=nums[i], pk_m=pk_m[i], tn_m=tn_m[i], projet_before_m=projet_m[i],
                         projet_after_m=z[i], depth_before_m=round(tn_m[i] - projet_m[i], 9),
                         depth_after_m=round(tn_m[i] - z[i], 9), fixed=i in fixed, change_m=round(z[i] - projet_m[i], 9))
           for i in range(n)]  # fmt: skip

    # extrema of the new line vs the drawn one (kept by construction when directions are kept)
    unit = _equipment_prices(prices)
    hi0, lo0 = dp._extrema(list(projet_m), sl["extremum_eps_m"])
    hi1, lo1 = dp._extrema(list(z), sl["extremum_eps_m"])
    new_eq = _new_equipment(pk_m, z, nums, set(hi1) - set(hi0), set(lo1) - set(lo0), unit)

    # ---- M10 checks again
    real = list(real_equipment) if real_equipment else None
    m10 = None
    try:
        before, sb = _m10_run(_m10_profile(pk_m, tn_m, projet_m, nums), real, DE_mm, pipe, scenario, "avant")
        after, sa = _m10_run(_m10_profile(pk_m, tn_m, z, nums), real, DE_mm, pipe, scenario, "apres")
        steps += sb + sa
        hyd = None
        mm = [f"Pentes : longueur sous le minimum {before['flat_length_m']:.0f} m avant, {after['flat_length_m']:.0f} m après."]  # fmt: skip
        if before["hydraulics"] is not None and after["hydraulics"] is not None:
            hyd = {"avant": before["hydraulics"], "après": after["hydraulics"]}
            mm.append("Hydraulique : " + ("conforme" if after["hydraulics"]["ok"] else "non conforme : " + ", ".join(after["hydraulics"]["failed"])) + " sur la ligne optimisée (avant : " + ("conforme" if before["hydraulics"]["ok"] else "non conforme") + ").")  # fmt: skip
        mm.append(f"Équipements proposés par M10 : {len(before['equipment'])} avant, {len(after['equipment'])} après.")
        m10 = M10Checks(flat_length_before_m=before["flat_length_m"], flat_length_after_m=after["flat_length_m"],
                        equipment_before=before["equipment"], equipment_after=after["equipment"],
                        equipment_comparison_before=before["comparison"], equipment_comparison_after=after["comparison"],
                        hydraulics=hyd, messages=mm)  # fmt: skip
    except Exception as exc:  # the M10 checks never stop the proposal
        flags.append(f"Contrôles M10 non relancés sur la nouvelle ligne : {exc}")

    # ---- variant B
    vb = None
    if variant_b and keep_directions:
        vb, sb2 = _variant_b(pk_m, tn_m, projet_m, z, dirs, fixed, nums, pipe_type, DE_mm, rules, prices, rev0, rev1, unit)
        steps += sb2

    newly_deep = [x for x in rev1.points_above_max if x not in rev0.points_above_max]
    if newly_deep:
        flags.append("Attention : la ligne optimisée est plus profonde qu'au dessin, au-dessus du maximum de "
                     f"{dr['depth_max_m']:g} m, aux points " + ", ".join(f"P{x}" for x in newly_deep)
                     + " (pente minimale imposée entre points fixes ou tronçons presque à plat) : à examiner, variante B.")  # fmt: skip
    if already:
        msg, code = MSG_ALREADY_OPTIMAL, "already_optimal"
    else:
        code = "proposal"
        msg = (f"Ligne optimisée proposée : {saved_v:.1f} m³ de déblai en moins ({saved_c:.0f} {currency}, prix DEMO), "
               f"profondeur maximale {rev0.max_depth_m:.2f} m -> {rev1.max_depth_m:.2f} m, sens des tronçons conservés "
               "(aucun équipement ajouté). Proposition à valider par l'ingénieur, jamais adoptée automatiquement.")  # fmt: skip
    if vb is not None:
        flags.append("Variante B : " + vb.message)
    res = RedesignResult(
        status="already_optimal" if already else "proposal", message_code=code, message=msg, points=pts,
        review_before=rev0, review_after=rev1, excess_area_before_m2=rev0.excess_area_m2,
        excess_area_after_m2=rev1.excess_area_m2, volume_saved_m3=saved_v, cost_saved=saved_c,
        max_depth_before_m=rev0.max_depth_m, max_depth_after_m=rev1.max_depth_m,
        mean_depth_before_m=rev0.mean_depth_m, mean_depth_after_m=rev1.mean_depth_m, new_equipment=new_eq,
        m10=m10, variant_b=vb, flags=flags, **base_kw,
    )  # fmt: skip
    return res, steps


# --------------------------------------------------------------------------- #
# Equipment price and variant B
# --------------------------------------------------------------------------- #


def _equipment_prices(prices: Mapping[str, Any]) -> dict[str, float]:
    """Cost of one ventouse / vidange with its chamber(s), from the M10 price list."""
    up, q = prices["unit_prices"], prices["quantities"]
    ch = float(q["chambers_per_equipment"]) * float(up["chamber_each"])
    return {"ventouse": float(up["ventouse_each"]) + ch, "vidange": float(up["vidange_each"]) + ch}


def _new_equipment(pk: Sequence[float], z: Sequence[float], nums: Sequence[int], highs: set[int], lows: set[int],
                   unit: Mapping[str, float]) -> list[NewEquipment]:  # fmt: skip
    out = [NewEquipment(type="ventouse", index=i, number=nums[i], pk_m=pk[i], z_m=z[i], cost=unit["ventouse"],
                        reason="nouveau point haut du tracé") for i in sorted(highs)]  # fmt: skip
    out += [NewEquipment(type="vidange", index=i, number=nums[i], pk_m=pk[i], z_m=z[i], cost=unit["vidange"],
                         reason="nouveau point bas du tracé") for i in sorted(lows)]  # fmt: skip
    return sorted(out, key=lambda e: e.index)


def _variant_b(pk, tn, projet, zA, dirs, fixed, nums, pipe_type, DE_mm, rules, prices, rev0, rev1, unit):  # type: ignore[no-untyped-def]
    dr, sl, rd = rules["depth"], rules["slope"], rules["redesign"]
    n = len(pk)
    d_max, d_t = dr["depth_max_m"], dr["depth_target_m"]
    deep = [i for i in range(n) if i not in fixed and tn[i] - zA[i] > d_max + dr["float_eps_m"]]
    steps: list[CalcStep] = []
    if not deep:
        return None, steps
    deep.sort(key=lambda i: -(tn[i] - zA[i]))
    free: list[int] = []  # segment index i = (i, i+1)
    for p in deep:
        for sgi in (p - 1, p):
            if 0 <= sgi < n - 1 and sgi not in free:
                free.append(sgi)
    free = sorted(free[: int(rd["variant_b_max_free_segments"])])
    width, _ = dp.trench_width(DE_mm, rules["trench"])
    price = dp.load_prices(prices, rules["price"]["source_key"])
    hi0, lo0 = dp._extrema(list(projet), sl["extremum_eps_m"])
    L = [pk[i + 1] - pk[i] for i in range(n - 1)]

    def total_cost(z: Sequence[float]) -> tuple[float, float, set[int], set[int]]:
        d = [tn[i] - z[i] for i in range(n)]
        area = sum(dp.segment_excess_area(L[i], d[i], d[i + 1], d_t) for i in range(n - 1))
        hi, lo = dp._extrema(list(z), sl["extremum_eps_m"])
        nh, nl = set(hi) - set(hi0), set(lo) - set(lo0)
        eq = sum(unit["ventouse"] for _ in nh) + sum(unit["vidange"] for _ in nl)
        return area * width * price + eq, area, nh, nl

    best: tuple[float, int, list[float], dict[int, str], set[int], set[int]] | None = None
    for combo in itertools.product(("rising", "falling"), repeat=len(free)):
        trial = list(dirs)
        for sgi, d in zip(free, combo, strict=True):
            trial[sgi] = d  # type: ignore[call-overload]
        z, _, _ = _solve(pk, tn, projet, trial, fixed, pipe_type, rules)
        if z is None:
            continue
        cost, _, nh, nl = total_cost(z)
        if not nh and not nl:
            continue  # no new high / low point: nothing to price, it is the line of the main proposal
        key = (cost, len(nh) + len(nl))
        if best is None or key < (best[0], best[1]):
            best = (cost, len(nh) + len(nl), z, dict(zip(free, combo, strict=True)), nh, nl)
    if best is None:
        return None, steps
    _, _, zB, chosen, nh, nl = best
    revB, stB = dp.review(pk, tn, zB, pipe_type=pipe_type, numbers=nums, DE_mm=DE_mm, rules=rules, prices=prices)
    steps += [s.model_copy(update={"id": f"M14.RED.B.{s.id.split('.', 1)[1]}"}) for s in stB]
    newB = _new_equipment(pk, zB, nums, nh, nl, unit)
    hiB, loB = dp._extrema(list(zB), sl["extremum_eps_m"])
    removed = [f"ventouse P{nums[i]}" for i in sorted(set(hi0) - set(hiB))] + [f"vidange P{nums[i]}" for i in sorted(set(lo0) - set(loB))]  # fmt: skip
    eq_cost = sum(e.cost for e in newB)
    for e in newB:
        steps.append(step(f"M14.RED.B.eq.{e.type}.{e.number}", f"Prix de la {e.type} nouvelle au point {e.number} (avec regard)",
                          "C = prix équipement + n_regards * prix regard", {"unit": e.cost}, lambda unit: unit, prices.get("currency", "-"),
                          "config/network_costs.yaml unit_prices", section=SECTION, note=str(prices.get("price_label", ""))))  # fmt: skip
    vs_drawn = rev0.excess_volume_m3 - revB.excess_volume_m3
    vs_A = rev1.excess_volume_m3 - revB.excess_volume_m3
    exc_saved = rev0.excess_cost - revB.excess_cost
    net = exc_saved - eq_cost
    steps.append(step("M14.RED.B.volume", "Variante B : volume de déblai économisé (par rapport au dessin)", "ΔV = V_avant - V_B",
                      {"V_avant": rev0.excess_volume_m3, "V_B": revB.excess_volume_m3}, lambda V_avant, V_B: V_avant - V_B, "m3",
                      REF, section=SECTION))  # fmt: skip
    steps.append(step("M14.RED.B.net", "Variante B : gain net (déblai économisé - équipements nouveaux)", "G = ΔC - C_équipements",
                      {"ΔC": exc_saved, "C_équipements": eq_cost}, lambda **v: v["ΔC"] - v["C_équipements"],
                      rev0.currency or "-", REF, section=SECTION, note=str(prices.get("price_label", ""))))  # fmt: skip
    cur = rev0.currency
    eqtxt = ", ".join(f"+1 {e.type} (P{e.number})" for e in newB) or "aucun équipement ajouté"
    msg = (f"-{vs_drawn:.1f} m³ de déblai, {eqtxt}"
           + (f" ; {', '.join(removed)} supprimé(e)" if removed else "")
           + f" : déblai économisé {exc_saved:.0f} {cur}, équipements {eq_cost:.0f} {cur}, gain net {net:.0f} {cur} "
           + ("(rentable)" if net > 0 else "(non rentable)") + " - prix DEMO, variante à discuter, jamais adoptée automatiquement.")  # fmt: skip
    vb = VariantB(
        free_segments=[(i, i + 1) for i in free], directions={f"{nums[i]}-{nums[i + 1]}": d for i, d in chosen.items()},
        projet_after_m=zB, depth_after_m=[round(tn[i] - zB[i], 9) for i in range(n)], max_depth_after_m=revB.max_depth_m,
        excess_volume_m3=revB.excess_volume_m3, volume_saved_vs_drawn_m3=vs_drawn, volume_saved_vs_A_m3=vs_A,
        excavation_saved_cost=exc_saved, new_equipment=newB, removed_equipment=removed, equipment_cost=eq_cost,
        net_gain=net, worthwhile=net > 0, currency=cur, message=msg,
    )  # fmt: skip
    return vb, steps
