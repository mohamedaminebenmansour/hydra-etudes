"""Quantities and DEMO cost of one pipe (spec_M10 §7).

Trench with vertical sides, along the plan length of the profile. The prices of
config/network_costs.yaml are DEMO values, not a quotation: every amount carries that label.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.equipment import EquipmentResult, level_at
from hydra_etudes.m10_reseau.pipes import Pipe
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §7"
REF = "spec_M10 §7 ; config/network_costs.yaml"

Stretch = tuple[float, float]


class QuantityRow(BaseModel):
    id: str
    label: str
    unit: str
    quantity: float
    unit_price: float  # DEMO
    amount: float  # DEMO


class NetworkQuantities(BaseModel):
    designation: str
    L_m: float  # plan length of the profile
    L_order_m: float  # with the extra length
    pipe_mass_kg: float
    trench_depth_mean_m: float
    excavation_m3: float  # ordinary ground + rock
    excavation_rock_m3: float
    sand_m3: float
    pipe_volume_m3: float
    backfill_m3: float
    spoil_m3: float
    rock_known: bool
    n_ventouses: int
    n_vidanges: int
    n_chambers: int
    rows: list[QuantityRow]
    currency: str
    total: float  # DEMO
    price_label: str
    excluded: str
    text: str
    remarks: list[str]


def depth_area(
    pk: Sequence[float], depth: Sequence[float], a: float | None = None, b: float | None = None
) -> float:
    """Integral of the depth between the PK a and b [m2], trapezoidal rule."""
    a, b = pk[0] if a is None else a, pk[-1] if b is None else b
    x = [a, *(p for p in pk if a < p < b), b]
    h = [level_at(pk, depth, v) for v in x]
    return sum((h[i] + h[i - 1]) / 2.0 * (x[i] - x[i - 1]) for i in range(1, len(x)))


def mass_per_metre(DE_m: float, e_m: float, rho: float) -> float:
    """m = pi (DE - e) e rho [kg/m]."""
    return math.pi * (DE_m - e_m) * e_m * rho


def _check_stretches(stretches: Sequence[Stretch], start: float, end: float) -> list[Stretch]:
    out = sorted((float(a), float(b)) for a, b in stretches)
    last = start
    for a, b in out:
        if not last <= a < b <= end:
            raise ValueError(
                f"Tronçon rocheux PK {a:g} à {b:g} m : hors du profil ({start:g} à {end:g} m), "
                "inversé ou en double"
            )
        last = b
    return out


def run(
    profile: Profile,
    pipe: Pipe,
    equipment: EquipmentResult,
    *,
    rock_pk_m: Sequence[Stretch] | None = None,
    warnings: Sequence[str] = (),
    cfg: Mapping[str, Any] | None = None,
) -> tuple[NetworkQuantities, list[CalcStep]]:
    """Quantities of the whole profile with one pipe class, then their DEMO cost.

    rock_pk_m: rocky stretches (None = not known: all in ordinary ground); rock changes the type of
    excavation only, the sand bed and surround are counted everywhere. Equipment = drawn on the plan
    + proposed and not found on it (proposals only when the plan was not read).
    warnings: added to the remarks (incomplete profile, pipe that fails a check...).
    """
    cfg = cfg or load_config("network_costs")
    q, prices = cfg["quantities"], cfg["unit_prices"]
    cur, label = cfg["currency"], cfg["price_label"]
    pts = profile.points
    pk, depth = [p.pk_m for p in pts], [p.depth_m for p in pts]
    rock = _check_stretches(rock_pk_m or (), pk[0], pk[-1])
    rec = Recorder("M10.QTY", REF)
    DE, e, w = pipe.DE_mm / 1000.0, pipe.e_mm / 1000.0, q["trench_width_m"]

    # Pipe ---------------------------------------------------------------------
    L = rec(
        "L", SECTION, "Longueur de la conduite", "L = PK_fin - PK_debut",
        {"PK_fin": pk[-1], "PK_debut": pk[0]}, lambda PK_fin, PK_debut: PK_fin - PK_debut, "m",
        note="Longueur en plan, comme les PK",
    )  # fmt: skip
    L_order = rec(
        "L_cde", SECTION, f"Longueur de tube à fournir, {pipe.designation}",
        "L_cde = L * (1 + x / 100)", {"L": L, "x": q["length_extra_pct"]},
        lambda L, x: L * (1.0 + x / 100.0), "m", note="x : chutes et pentes, DEMO – à confirmer",
    )  # fmt: skip
    m = rec(
        "m", SECTION, "Masse du tube par mètre", "m = pi * (DE - e) * e * rho_PE",
        {"DE": DE, "e": e, "rho_PE": q["pe_density_kg_m3"]},
        lambda DE, e, rho_PE: mass_per_metre(DE, e, rho_PE), "kg/m",
    )  # fmt: skip
    mass = rec(
        "M", SECTION, "Masse de tube à fournir", "M = m * L_cde", {"m": m, "L_cde": L_order},
        lambda m, L_cde: m * L_cde, "kg",
    )  # fmt: skip

    # Trench ---------------------------------------------------------------------
    area = rec(
        "A", SECTION, "Aire en long entre le terrain et la cote projet",
        "A = somme((h_i + h_i+1) / 2 * (PK_i+1 - PK_i))", {}, lambda: depth_area(pk, depth), "m2",
        note=f"Profondeurs du levé, {len(pts)} points",
    )  # fmt: skip
    axis = profile.level_reference == "axis"
    under = rec(
        "h_s", SECTION, "Hauteur entre la cote projet et le dessous du tube",
        "h_s = DE / 2" if axis else "h_s = e", {"DE": DE} if axis else {"e": e},
        (lambda DE: DE / 2.0) if axis else (lambda e: e), "m",
        note="Cote projet = axe du tube (à confirmer)" if axis else "Cote projet = fil d'eau",
    )  # fmt: skip
    L_rock = rec(
        "L_r", SECTION, "Longueur en terrain rocheux", "L_r = somme des tronçons rocheux", {},
        lambda: float(sum(b - a for a, b in rock)), "m",
        note=" ; ".join(f"PK {a:g} à {b:g} m" for a, b in rock) if rock
        else "Aucun tronçon rocheux" if rock_pk_m is not None else "Nature du terrain non connue",
    )  # fmt: skip
    area_rock = rec(
        "A_r", SECTION, "Aire en long des tronçons rocheux",
        "A_r = somme((h_i + h_i+1) / 2 * (PK_i+1 - PK_i))", {},
        lambda: float(sum(depth_area(pk, depth, a, b) for a, b in rock)), "m2",
    )  # fmt: skip
    bed, cover = q["sand_bed_m"], q["sand_cover_m"]
    ordinary = rec(
        "V_d", SECTION, "Déblai en terrain ordinaire",
        "V_d = l * (A - A_r + (L - L_r) * (h_s + e_s))",
        {"l": w, "A": area, "A_r": area_rock, "L": L, "L_r": L_rock, "h_s": under, "e_s": bed},
        lambda l, A, A_r, L, L_r, h_s, e_s: l * (A - A_r + (L - L_r) * (h_s + e_s)),  # noqa: E741
        "m3", note="Parois verticales, sans foisonnement ; surprofondeur du lit de sable comprise",
    )  # fmt: skip
    in_rock = rec(
        "V_dr", SECTION, "Déblai en terrain rocheux", "V_dr = l * (A_r + L_r * (h_s + e_s))",
        {"l": w, "A_r": area_rock, "L_r": L_rock, "h_s": under, "e_s": bed},
        lambda l, A_r, L_r, h_s, e_s: l * (A_r + L_r * (h_s + e_s)), "m3",  # noqa: E741
        note="Surprofondeur du lit de sable comprise",
    )  # fmt: skip
    exc = rec(
        "V_t", SECTION, "Déblai total", "V_t = V_d + V_dr", {"V_d": ordinary, "V_dr": in_rock},
        lambda V_d, V_dr: V_d + V_dr, "m3",
    )  # fmt: skip
    v_pipe = rec(
        "V_c", SECTION, "Volume occupé par le tube", "V_c = pi * DE^2 / 4 * L", {"DE": DE, "L": L},
        lambda DE, L: math.pi * DE**2 / 4.0 * L, "m3",
    )  # fmt: skip
    sand = rec(
        "V_s", SECTION, "Sable : lit de pose et enrobage",
        "V_s = l * (e_s + DE + e_e) * L - V_c",
        {"l": w, "e_s": bed, "DE": DE, "e_e": cover, "L": L, "V_c": v_pipe},
        lambda l, e_s, DE, e_e, L, V_c: l * (e_s + DE + e_e) * L - V_c, "m3",  # noqa: E741
        note="Lit sous le tube et enrobage au-dessus, sur toute la longueur ; épaisseurs DEMO – à "
        "confirmer",
    )  # fmt: skip
    backfill = rec(
        "V_r", SECTION, "Remblai", "V_r = V_t - V_s - V_c",
        {"V_t": exc, "V_s": sand, "V_c": v_pipe},
        lambda V_t, V_s, V_c: V_t - V_s - V_c, "m3",
        note="Volume des regards non déduit",
    )  # fmt: skip
    spoil = rec(
        "V_e", SECTION, "Déblais excédentaires", "V_e = V_t - V_r", {"V_t": exc, "V_r": backfill},
        lambda V_t, V_r: V_t - V_r, "m3", note="Volume en place, sans foisonnement",
    )  # fmt: skip

    # Equipment -------------------------------------------------------------------
    c = equipment.comparison
    n = {
        kind: rec(
            f"N_{kind}", SECTION, f"Nombre de {kind}s", "N = N_plan + N_proposees_absentes",
            {"N_plan": getattr(c, kind).n_real,
             "N_proposees_absentes": sum(p.type == kind for p in c.extras)},
            lambda N_plan, N_proposees_absentes: N_plan + N_proposees_absentes, "u",
            note=equipment.comparison_text,
        ) if c is not None else rec(
            f"N_{kind}", SECTION, f"Nombre de {kind}s", f"N = nombre de {kind}s proposées", {},
            lambda kind=kind: sum(p.type == kind for p in equipment.proposals), "u",
            note="Plan non lu : propositions de l'étude seulement",
        )
        for kind in ("ventouse", "vidange")
    }  # fmt: skip
    size = f"{q['chamber_length_m']:.2f} × {q['chamber_width_m']:.2f} m"
    chambers = rec(
        "N_regard", SECTION, f"Nombre de regards {size}", "N_r = n_r * (N_ve + N_vi)",
        {"n_r": q["chambers_per_equipment"], "N_ve": n["ventouse"], "N_vi": n["vidange"]},
        lambda n_r, N_ve, N_vi: n_r * (N_ve + N_vi), "u",
    )  # fmt: skip

    # DEMO cost ----------------------------------------------------------------------
    items = [
        ("tube", f"Fourniture de tube {pipe.designation}", "kg", mass, "pipe_supply_per_kg"),
        ("pose", "Pose et soudure du tube", "m", L, "pipe_laying_per_m"),
        ("deblai", "Déblai en terrain ordinaire", "m3", ordinary, "excavation_per_m3"),
        ("rocher", "Déblai en terrain rocheux", "m3", in_rock, "excavation_rock_per_m3"),
        ("sable", "Sable : lit de pose et enrobage", "m3", sand, "sand_per_m3"),
        ("remblai", "Remblai compacté", "m3", backfill, "backfill_per_m3"),
        ("evacuation", "Évacuation des déblais excédentaires", "m3", spoil, "spoil_per_m3"),
        ("ventouse", "Ventouses", "u", n["ventouse"], "ventouse_each"),
        ("vidange", "Vidanges", "u", n["vidange"], "vidange_each"),
        ("regard", f"Regards {size}", "u", chambers, "chamber_each"),
    ]
    rows = [
        QuantityRow(
            id=key, label=title, unit=unit, quantity=qty, unit_price=prices[price],
            amount=rec(
                f"COST.{key}", SECTION, f"Montant DEMO : {title}", "C = Q * p",
                {"Q": qty, "p": prices[price]}, lambda Q, p: Q * p, cur, note=label,
            ),
        )
        for key, title, unit, qty, price in items
    ]  # fmt: skip
    total = rec(
        "COST.total", SECTION, "Montant total DEMO", "C_tot = somme(C)", {},
        lambda: float(sum(r.amount for r in rows)), cur, note=f"{label}. {cfg['excluded']}",
    )  # fmt: skip

    remarks = list(warnings)
    if rock_pk_m is None:
        remarks.append(
            "Nature du terrain non connue : tout le déblai est compté en terrain ordinaire "
            "(à confirmer) ; le sable est compté sur toute la longueur"
        )
    remarks.append(
        ("Ventouses et vidanges : celles du plan + celles proposées absentes du plan, à confirmer. "
         if c is not None else "Ventouses et vidanges : nombre proposé par l'étude, à confirmer. ")
        + equipment.comparison_text
    )
    for i, t in enumerate(remarks, 1):
        rec.info(f"REM.{i}", SECTION, "Remarque", t)
    text = (
        f"{L_order:.0f} m de tube {pipe.designation}, {exc:.0f} m3 de déblai, "
        f"{backfill:.0f} m3 de remblai, {n['ventouse']} ventouses, {n['vidange']} vidanges, "
        f"{chambers} regards ; total {total:.0f} {cur} ({label})"
    )
    return NetworkQuantities(
        designation=pipe.designation, L_m=L, L_order_m=L_order, pipe_mass_kg=mass,
        trench_depth_mean_m=exc / (w * L), excavation_m3=exc, excavation_rock_m3=in_rock,
        sand_m3=sand, pipe_volume_m3=v_pipe, backfill_m3=backfill, spoil_m3=spoil,
        rock_known=rock_pk_m is not None, n_ventouses=n["ventouse"], n_vidanges=n["vidange"],
        n_chambers=chambers, rows=rows, currency=cur, total=total, price_label=label,
        excluded=cfg["excluded"], text=text, remarks=remarks,
    ), rec.steps  # fmt: skip
