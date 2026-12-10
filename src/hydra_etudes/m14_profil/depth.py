"""Depth and slope review of a pipe profile (spec_M14 §6.1). PROTOTYPE - NOT FOR CONSTRUCTION.

depth = TN - projet (the row « Ecarts Projet - TN » of the drawing). Per point: depth class; per
segment: slope and flat stretches (refoulement: rising < slope_min rising, falling < slope_min
falling; gravity: every segment against the falling limit); high / low points of the line; excess
excavation above depth_target by the trapezoid rule, volume = A x trench width, cost with the DEMO
price of M10 (config/network_costs.yaml). Every value is a CalcStep. No threshold in this file:
config/profile_rules.yaml. The slope and the depth integral are the M10 functions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.quantities import depth_area
from hydra_etudes.m10_reseau.slope_blocks import slope as m10_slope
from hydra_etudes.trace import CalcStep, check, make_step, step

SECTION = "M14 §6.1"
REF = "spec_M14 §6.1 ; config/profile_rules.yaml"
PROTOTYPE = "PROTOTYPE – NON DESTINÉ À LA CONSTRUCTION"
M10_REF = "spec_M10 §4 (pente, intégrale de la profondeur) ; config/network_costs.yaml"

PipeType = Literal["refoulement", "gravity"]
DepthClass = Literal["insuffisante", "normale", "avertissement", "forte"]
CLASS_TEXT = {
    "insuffisante": "profondeur insuffisante (sous le minimum)",
    "normale": "profondeur normale",
    "avertissement": "profondeur élevée (au-dessus du seuil d'avertissement)",
    "forte": "profondeur très élevée (au-dessus du maximum : blindage, coût)",
}


class DepthPoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int  # 0-based position in the profile
    number: int  # point number (drawn number, else index + 1)
    pk_m: float
    tn_m: float
    projet_m: float
    depth_m: float  # TN - projet
    depth_class: DepthClass
    message: str  # French


class FlatSegment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    i0: int
    i1: int
    number_0: int
    number_1: int
    L_m: float
    slope_pct: float  # signed, > 0 when the pipe rises in the direction of PK
    limit_pct: float  # minimum slope applied to this segment
    direction: Literal["rising", "falling", "level"]
    message: str  # French


class FlatStretch(BaseModel):
    """Consecutive flat segments (one stretch of the line)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    number_0: int
    number_1: int
    L_m: float
    n_segments: int
    message: str


class LinePoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int
    number: int
    pk_m: float
    projet_m: float


class DepthReview(BaseModel):
    """Result of the review, ready for the Studio, the Excel and the Word note."""

    model_config = ConfigDict(extra="forbid")

    label: str = PROTOTYPE
    pipe_type: PipeType
    DE_mm: float | None = None
    points: list[DepthPoint]
    length_m: float
    mean_depth_m: float  # length-weighted
    max_depth_m: float
    min_depth_m: float
    points_below_min: list[int]  # point numbers
    points_above_warn: list[int]  # strictly above depth_warn (includes those above depth_max)
    points_above_max: list[int]
    flat_segments: list[FlatSegment]
    flat_stretches: list[FlatStretch]
    flat_length_m: float
    high_points: list[LinePoint]
    low_points: list[LinePoint]
    excess_area_m2: float
    trench_width_m: float
    excess_volume_m3: float
    unit_price: float
    currency: str
    excess_cost: float
    rules: dict[str, float | str]  # thresholds applied (config), for the report
    messages: list[str] = Field(default_factory=list)  # French summary lines
    warnings: list[str] = Field(default_factory=list)

    def numbers(self, which: Sequence[LinePoint]) -> list[int]:
        return [p.number for p in which]


def _classify(d: float, r: Mapping[str, Any]) -> DepthClass:
    eps = r["float_eps_m"]
    if d < r["depth_min_m"] - eps:
        return "insuffisante"
    if d > r["depth_max_m"] + eps:
        return "forte"
    if d > r["depth_warn_m"] + eps:
        return "avertissement"
    return "normale"


def min_slope_limit(direction: str, pipe_type: PipeType, sl: Mapping[str, Any]) -> tuple[float, str]:
    """(minimum slope in %, French kind) of a segment: refoulement = rising or falling limit by its
    direction (level = falling limit); gravity = the limit named by config slope.gravity_limit."""
    if pipe_type == "refoulement":
        if direction == "rising":
            return float(sl["slope_min_rising_pct"]), "rampe"
        return float(sl["slope_min_falling_pct"]), "pente"
    key = "slope_min_falling_pct" if sl["gravity_limit"] == "falling" else "slope_min_rising_pct"
    return float(sl[key]), "pente"


def segment_excess_area(L_m: float, d_i: float, d_j: float, d_t: float) -> float:
    """Excess area of one segment above the target depth (trapezoid, spec §6.1)."""
    return L_m * (max(0.0, d_i - d_t) + max(0.0, d_j - d_t)) / 2.0


def trench_width(DE_mm: float | None, cfg: Mapping[str, Any]) -> tuple[float, str]:
    """(width m, French warning or ''). Above the configured DE the same width is used, flagged."""
    w = float(cfg["trench_width_m"])
    if DE_mm is not None and DE_mm > cfg["trench_width_de_max_mm"]:
        return w, (f"DE {DE_mm:g} mm au-dessus de {cfg['trench_width_de_max_mm']:g} mm : la largeur "
                   f"de tranchée {w:g} m (DEMO) n'est définie que jusqu'à ce DE, à confirmer")  # fmt: skip
    return w, ""


def _extrema(z: Sequence[float], eps: float) -> tuple[list[int], list[int]]:
    """(high, low) indices of the line. A level step is ignored; at a level run the extremum is
    its first point. The first and last points are never extrema."""
    high: list[int] = []
    low: list[int] = []
    last = 0  # last non-level direction
    start = 0  # first index of the current level run after the last move
    for i in range(1, len(z)):
        dz = z[i] - z[i - 1]
        if abs(dz) <= eps:
            continue
        sign = 1 if dz > 0 else -1
        if last and sign != last:
            (high if last > 0 else low).append(start)
        last, start = sign, i
    return high, low


def review(
    pk_m: Sequence[float],
    tn_m: Sequence[float],
    projet_m: Sequence[float],
    *,
    pipe_type: PipeType = "refoulement",
    numbers: Sequence[int] | None = None,
    DE_mm: float | None = None,
    rules: Mapping[str, Any] | None = None,
    prices: Mapping[str, Any] | None = None,
) -> tuple[DepthReview, list[CalcStep]]:
    """Depth and slope review of one pipe. rules = config/profile_rules.yaml, prices =
    config/network_costs.yaml (both read from the configuration when not given)."""
    n = len(pk_m)
    if not (len(tn_m) == len(projet_m) == n) or n < 2:
        raise ValueError("Profil en long : au moins 2 points et autant de PK, TN et projet")
    if any(pk_m[i + 1] <= pk_m[i] for i in range(n - 1)):
        raise ValueError("Profil en long : les PK doivent être strictement croissants")
    rules = rules or load_config("profile_rules")
    prices = prices or load_config("network_costs")
    dr, sl, tr = rules["depth"], rules["slope"], rules["trench"]
    nums = list(numbers) if numbers is not None else list(range(1, n + 1))
    if len(nums) != n:
        raise ValueError("Profil en long : un numéro de point par point")
    steps: list[CalcStep] = []
    warnings: list[str] = []

    # ---- rules applied (info steps, every threshold from the config)
    cfg_ref = "config/profile_rules.yaml"
    d_min, d_t, d_warn, d_max = (dr[k] for k in ("depth_min_m", "depth_target_m", "depth_warn_m", "depth_max_m"))  # fmt: skip
    eps = dr["float_eps_m"]

    # ---- depth per point
    depth = [round(tn_m[i] - projet_m[i], 9) for i in range(n)]
    points: list[DepthPoint] = []
    for i in range(n):
        klass = _classify(depth[i], dr)
        points.append(DepthPoint(index=i, number=nums[i], pk_m=pk_m[i], tn_m=tn_m[i],
                                 projet_m=projet_m[i], depth_m=depth[i], depth_class=klass,
                                 message=f"P{nums[i]} : {depth[i]:.2f} m, {CLASS_TEXT[klass]}"))  # fmt: skip
        steps.append(step(f"M14.DEPTH.d.{nums[i]}", f"Profondeur au point {nums[i]}",
                          "d = TN - projet", {"TN": tn_m[i], "projet": projet_m[i]},
                          lambda TN, projet: round(TN - projet, 9), "m",
                          "convention du plan « Ecarts Projet - TN »", section=SECTION))  # fmt: skip
        steps.append(check(f"M14.DEPTH.min.{nums[i]}", f"Profondeur minimale au point {nums[i]}",
                           "d >= depth_min", depth[i], d_min - eps, "m", f"{cfg_ref} depth.depth_min_m",
                           sense=">=", lhs_symbol="d", rhs_symbol="depth_min", section=SECTION,
                           note=f"classe : {klass}"))  # fmt: skip
    below_min = [p.number for p in points if p.depth_class == "insuffisante"]
    above_warn = [p.number for p in points if p.depth_class in ("avertissement", "forte")]
    above_max = [p.number for p in points if p.depth_class == "forte"]

    # ---- length, mean depth (M10 trapezoid of the depth)
    seg_L = [pk_m[i + 1] - pk_m[i] for i in range(n - 1)]
    length = pk_m[-1] - pk_m[0]
    steps.append(step("M14.DEPTH.L", "Longueur du profil", "L = PK_fin - PK_début",
                      {"PK_fin": pk_m[-1], "PK_début": pk_m[0]}, lambda **v: v["PK_fin"] - v["PK_début"],
                      "m", REF, section=SECTION))  # fmt: skip
    integral = depth_area(list(pk_m), depth)
    mean_d = integral / length
    steps.append(make_step("M14.DEPTH.int", "Intégrale de la profondeur (trapèzes)",
                           "A_d = Σ L_i (d_i + d_i+1) / 2", {"L": length, "n_segments": n - 1},
                           integral, "m2", M10_REF, section=SECTION,
                           note="fonction depth_area de M10"))  # fmt: skip
    steps.append(step("M14.DEPTH.mean", "Profondeur moyenne pondérée par la longueur",
                      "d_moy = A_d / L", {"A_d": integral, "L": length}, lambda A_d, L: A_d / L,
                      "m", REF, section=SECTION))  # fmt: skip
    steps.append(step("M14.DEPTH.max", "Profondeur maximale", "d_max_lue = max(d_i)",
                      {"n_points": n}, lambda n_points: max(depth), "m", REF, section=SECTION))
    steps.append(step("M14.DEPTH.minimum", "Profondeur minimale lue", "d_min_lue = min(d_i)",
                      {"n_points": n}, lambda n_points: min(depth), "m", REF, section=SECTION))
    for key, title, lst in (("below_min", "Points sous la profondeur minimale", below_min),
                            ("above_warn", "Points au-dessus du seuil d'avertissement", above_warn),
                            ("above_max", "Points au-dessus de la profondeur maximale", above_max)):  # fmt: skip
        limit = {"below_min": d_min, "above_warn": d_warn, "above_max": d_max}[key]
        steps.append(make_step(f"M14.DEPTH.{key}", title, "nombre de points avec d hors du seuil",
                               {"seuil": limit}, len(lst), "-", f"{cfg_ref} depth",
                               section=SECTION, note="points : " + (", ".join(f"P{x}" for x in lst) or "aucun")))  # fmt: skip

    # ---- slopes of every segment
    flat: list[FlatSegment] = []
    for i in range(n - 1):
        P = m10_slope(projet_m[i], projet_m[i + 1], seg_L[i])
        pct = 100.0 * P
        dz = projet_m[i + 1] - projet_m[i]
        if abs(dz) <= sl["extremum_eps_m"]:
            direction: Literal["rising", "falling", "level"] = "level"
        else:
            direction = "rising" if dz > 0 else "falling"
        limit, kind = min_slope_limit(direction, pipe_type, sl)
        judged = round(abs(pct), sl["slope_decimals_pct"])  # the slope as shown
        is_flat = judged < limit - 1e-9
        steps.append(make_step(f"M14.SLOPE.{nums[i]}-{nums[i + 1]}",
                               f"Pente du tronçon P{nums[i]} - P{nums[i + 1]}",
                               "i = (z_aval - z_amont) / L * 100",
                               {"z_amont": projet_m[i], "z_aval": projet_m[i + 1], "L": seg_L[i]},
                               pct, "%", M10_REF, section=SECTION,
                               note=(f"sous le minimum {limit:g} % ({kind}) : risque de poche d'air" if is_flat else f"au moins {limit:g} %")))  # fmt: skip
        if is_flat:
            flat.append(FlatSegment(i0=i, i1=i + 1, number_0=nums[i], number_1=nums[i + 1],
                                    L_m=seg_L[i], slope_pct=pct, limit_pct=limit, direction=direction,
                                    message=f"P{nums[i]} - P{nums[i + 1]} : pente {pct:.2f} % sous le minimum {limit:g} % ({kind}), risque de poche d'air"))  # fmt: skip
    stretches: list[FlatStretch] = []
    for seg in flat:
        if stretches and stretches[-1].number_1 == seg.number_0:
            last = stretches[-1]
            stretches[-1] = FlatStretch(number_0=last.number_0, number_1=seg.number_1,
                                        L_m=last.L_m + seg.L_m, n_segments=last.n_segments + 1,
                                        message="")  # fmt: skip
        else:
            stretches.append(FlatStretch(number_0=seg.number_0, number_1=seg.number_1,
                                         L_m=seg.L_m, n_segments=1, message=""))  # fmt: skip
    stretches = [s.model_copy(update={"message": f"P{s.number_0} - P{s.number_1} : {s.L_m:.0f} m presque à plat ({s.n_segments} tronçon(s))"}) for s in stretches]  # fmt: skip
    flat_len = sum(s.L_m for s in flat)
    steps.append(make_step("M14.SLOPE.count", "Tronçons sous la pente minimale", "nombre de tronçons plats",
                           {"type": pipe_type, "n_segments": n - 1}, len(flat), "-", f"{cfg_ref} slope",
                           section=SECTION))  # fmt: skip
    steps.append(step("M14.SLOPE.length", "Longueur sous la pente minimale", "L_plat = Σ L_i des tronçons plats",
                      {"n_flat": len(flat)}, lambda n_flat: flat_len, "m", f"{cfg_ref} slope", section=SECTION))  # fmt: skip

    # ---- high and low points of the line
    hi, lo = _extrema(list(projet_m), sl["extremum_eps_m"])

    def line_pt(i: int) -> LinePoint:
        return LinePoint(index=i, number=nums[i], pk_m=pk_m[i], projet_m=projet_m[i])

    highs, lows = [line_pt(i) for i in hi], [line_pt(i) for i in lo]
    steps.append(make_step("M14.LINE.high", "Points hauts du tracé (ventouses)", "changement de rampe à pente",
                           {"n_points": n}, len(highs), "-", M10_REF, section=SECTION,
                           note="points : " + (", ".join(f"P{p.number}" for p in highs) or "aucun")))  # fmt: skip
    steps.append(make_step("M14.LINE.low", "Points bas du tracé (vidanges)", "changement de pente à rampe",
                           {"n_points": n}, len(lows), "-", M10_REF, section=SECTION,
                           note="points : " + (", ".join(f"P{p.number}" for p in lows) or "aucun")))  # fmt: skip

    # ---- excess excavation above the target depth
    seg_area: list[float] = []
    for i in range(n - 1):
        a = segment_excess_area(seg_L[i], depth[i], depth[i + 1], d_t)
        seg_area.append(a)
        steps.append(step(f"M14.EXC.area.{nums[i]}-{nums[i + 1]}", f"Surface d'excès du tronçon P{nums[i]} - P{nums[i + 1]}",
                          "A_i = L_i (max(0, d_i - d_t) + max(0, d_j - d_t)) / 2",
                          {"L_i": seg_L[i], "d_i": depth[i], "d_j": depth[i + 1], "d_t": d_t},
                          lambda **v: a, "m2", f"spec_M14 §6.1 ; {cfg_ref} depth.depth_target_m", section=SECTION))  # fmt: skip
    area = sum(seg_area)
    steps.append(step("M14.EXC.area", "Surface d'excès au-dessus de la profondeur cible", "A = Σ A_i",
                      {"n_segments": n - 1, "d_t": d_t}, lambda n_segments, d_t: area, "m2",
                      "spec_M14 §6.1", section=SECTION))  # fmt: skip
    width, w_warn = trench_width(DE_mm, tr)
    if w_warn:
        warnings.append(w_warn)
    volume = area * width
    steps.append(step("M14.EXC.volume", "Volume de déblai en excès", "V = A * b",
                      {"A": area, "b": width}, lambda A, b: A * b, "m3",
                      f"spec_M14 §6.1 ; {cfg_ref} trench.trench_width_m", section=SECTION,
                      note=w_warn))  # fmt: skip
    pk_cfg = rules["price"]
    price = float(load_prices(prices, pk_cfg["source_key"]))
    currency = str(prices.get("currency", ""))
    label = str(prices.get("price_label", "prix DEMO, à confirmer"))
    cost = volume * price
    steps.append(step("M14.EXC.cost", "Coût du déblai en excès", "C = V * p",
                      {"V": volume, "p": price}, lambda V, p: V * p, currency or "-",
                      f"config/network_costs.yaml {pk_cfg['source_key']} ({label})", section=SECTION,
                      note=label))  # fmt: skip

    msgs = [f"Profondeur moyenne {mean_d:.2f} m (pondérée par la longueur), maximale {max(depth):.2f} m, "
            f"minimale {min(depth):.2f} m (profondeur = TN - projet, convention « Ecarts Projet - TN » ; "
            "ce que « projet » désigne sur le plan, axe ou génératrice, est à confirmer)."]  # fmt: skip
    msgs.append(_list_msg(below_min, "sous la profondeur minimale", d_min, "<"))
    msgs.append(_list_msg(above_warn, "au-dessus du seuil d'avertissement", d_warn, ">"))
    msgs.append(_list_msg(above_max, "au-dessus de la profondeur maximale", d_max, ">"))
    msgs.extend(s.message for s in stretches)
    msgs.append(f"Déblai en excès au-dessus de {d_t:g} m : {area:.2f} m², {volume:.2f} m³ "
                f"(tranchée {width:g} m), {cost:.0f} {currency} ({label}).")  # fmt: skip

    result = DepthReview(
        pipe_type=pipe_type, DE_mm=DE_mm, points=points, length_m=length, mean_depth_m=mean_d,
        max_depth_m=max(depth), min_depth_m=min(depth), points_below_min=below_min,
        points_above_warn=above_warn, points_above_max=above_max, flat_segments=flat,
        flat_stretches=stretches, flat_length_m=flat_len, high_points=highs, low_points=lows,
        excess_area_m2=area, trench_width_m=width, excess_volume_m3=volume, unit_price=price,
        currency=currency, excess_cost=cost, messages=[m for m in msgs if m], warnings=warnings,
        rules={"depth_min_m": d_min, "depth_target_m": d_t, "depth_warn_m": d_warn, "depth_max_m": d_max,
               "slope_min_rising_pct": sl["slope_min_rising_pct"],
               "slope_min_falling_pct": sl["slope_min_falling_pct"], "trench_width_m": width,
               "price_label": label, "status": "DEMO"},
    )  # fmt: skip
    return result, steps


def load_prices(prices: Mapping[str, Any], dotted: str) -> float:
    node: Any = prices
    for part in dotted.split("."):
        node = node[part]
    return float(node)


def _list_msg(numbers: Sequence[int], what: str, limit: float, sign: str) -> str:
    if not numbers:
        return ""
    return f"{len(numbers)} point(s) {what} ({sign} {limit:g} m) : " + ", ".join(f"P{x}" for x in numbers)
