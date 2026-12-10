"""DE, PN, H0 and Q of one pipe, each with its origin, and the run of one profile file.

Order (config/network_scenarios.yaml): value given by the caller > `profiles.<name>` > meta.json
of the PDF import (DE, PN) > DEMO default. A default is never real data: its origin and "à
confirmer" follow it into the steps, the note of the checks and the warnings.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hydra_etudes import criteria
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import (
    equipment,
    hydraulics,
    pipes,
    quantities,
    slope_blocks,
    water_hammer,
)
from hydra_etudes.m10_reseau.equipment import EquipmentResult
from hydra_etudes.m10_reseau.hydraulics import HydraulicsResult, Scenario
from hydra_etudes.m10_reseau.pipes import Pipe
from hydra_etudes.m10_reseau.profile import (
    Profile,
    ProfileGeometry,
    deduce_level_reference,
    load_profile,
)
from hydra_etudes.m10_reseau.profile import run as run_geometry
from hydra_etudes.m10_reseau.quantities import NetworkQuantities
from hydra_etudes.m10_reseau.slope_blocks import SlopeResult
from hydra_etudes.m10_reseau.water_hammer import WaterHammerResult
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §1"
REF = "config/network_scenarios.yaml"
Origin = Literal["user", "owner", "plan", "demo"]
UNITS = {
    "DE_mm": "mm", "PN_bar": "bar", "Q_l_s": "L/s", "H0_m_ngt": "m", "Hs_m_ngt": "m",
    "T_ferm_s": "s",
}  # fmt: skip


class Sourced(BaseModel):
    """One input value and where it comes from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: float
    unit: str
    origin: Origin
    label: str  # French wording of the origin
    to_confirm: bool
    detail: str = ""

    @property
    def text(self) -> str:
        return f"{self.label} ({self.detail})" if self.detail else self.label


class ResolvedPipe(BaseModel):
    name: str
    pipe: Pipe
    values: dict[str, Sourced]  # keys of UNITS (Hs_m_ngt, T_ferm_s only if given)
    scenarios: list[Scenario]
    # Several PN printed on the drawing: `pipe` = the smallest one, and one envelope per higher PN
    envelopes: list[Pipe] = []
    incomplete: bool  # the drawing was not read to its end
    rock_pk_m: list[tuple[float, float]] | None = None  # rocky stretches; None = not known
    warnings: list[str]
    kind: str = ""  # refoulement | distribution | adduction, read on the drawing ("" = not read)


class ProfileStudy(BaseModel):
    """One profile file: geometry, hydraulics and water hammer (one result per scenario, then one
    per scenario and envelope pipe), slopes, cover, equipment, quantities with DEMO prices."""

    profile: Profile
    geometry: ProfileGeometry
    resolved: ResolvedPipe
    results: list[HydraulicsResult]  # the first ones: `resolved.scenarios` with `resolved.pipe`
    epanet: dict[str, Any]  # scenario id -> epanet.CrossCheck; empty if not asked
    slopes: SlopeResult
    equipment: EquipmentResult  # compared with the equipment read on the drawing, if any
    water_hammer: list[WaterHammerResult]  # same order as results
    quantities: NetworkQuantities


def is_open_structure(name: str, cfg: Mapping[str, Any]) -> bool:
    """'BC2' or 'RSE 50m3' -> True; 'OSS-12', 'P14' -> False."""
    first = re.match(r"\s*([A-Za-z]+)", name)
    return first is not None and first[1].upper() in cfg["open_structures"]


def envelope(pipe: Pipe, thick: Pipe) -> Pipe:
    """Worst case where the limit between two printed classes is not known: wall of the higher PN
    (smaller Di: more head loss, higher velocity and celerity), limit of the lower PN."""
    return thick.model_copy(update={
        "PN_bar": pipe.PN_bar, "series": f"paroi {thick.series}, limite du PN {pipe.PN_bar:g}",
    })  # fmt: skip


def resolve(
    name: str,
    profile: Profile,
    meta: Mapping[str, Any] | None = None,
    override: Mapping[str, Any] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[ResolvedPipe, list[CalcStep]]:
    """Inputs of the hydraulics of profile `name` (CSV file name without .csv).

    override: same keys as `profiles.<name>` of the config; a plain number instead of
    {value, origin} has the origin "valeur saisie".
    """
    cfg = cfg or load_config("network_scenarios")
    meta, defaults = meta or {}, cfg["defaults"]
    given = {**(cfg["profiles"].get(name) or {}), **(override or {})}
    points = given.pop("delivery_points", ())
    rock = given.pop("rock_pk_m", None)
    unknown = set(given) - set(UNITS)
    if unknown:
        raise ValueError(f"{name} : clés inconnues {sorted(unknown)}")
    rec = Recorder("M10.SCN", REF)
    values: dict[str, Sourced] = {}

    def put(key: str, value: float, origin: Origin, detail: str = "") -> Sourced:
        values[key] = Sourced(
            value=value, unit=UNITS[key], origin=origin, detail=detail, **cfg["origins"][origin]
        )
        return values[key]

    def record(key: str, title: str) -> None:
        v, symbol = values[key], key.split("_")[0]
        rec(
            symbol, SECTION, title, f"{symbol} = valeur retenue", {}, lambda: v.value, v.unit,
            note=v.text,
        )  # fmt: skip

    for key, v in given.items():
        if isinstance(v, int | float):
            put(key, float(v), "user")
        else:
            put(key, float(v["value"]), v["origin"], str(v.get("detail", "")))

    # DE and PN -------------------------------------------------------------------
    higher: list[float] = []  # PN printed on the drawing above the one that is adopted
    for key, title in (("DE_mm", "Diamètre extérieur"), ("PN_bar", "Classe de pression")):
        printed = sorted({p[key] for p in meta.get("pipes", []) if p.get(key) is not None})
        if key in values:
            pass
        elif meta.get(key) is not None:
            put(key, float(meta[key]), "plan")
        elif printed:
            # several pipes on the drawing: the smallest value is safe for the PN check only,
            # the thicker wall of a higher PN is the worst one for the other checks (`envelope`)
            detail = "valeurs imprimées : " + ", ".join(f"{v:g}" for v in printed)
            if len(printed) > 1:
                detail += " ; la plus petite est appliquée à tout le tracé"
                if key == "PN_bar":
                    higher = printed[1:]
                    detail += ", et un calcul enveloppe est ajouté avec la paroi de la plus grande"
            put(key, float(printed[0]), "plan", detail)
        else:
            put(key, float(defaults[key]), "demo", "absent du plan ou plan non lu")
        record(key, title)
    pipe, pipe_steps = pipes.select(values["DE_mm"].value, PN_bar=values["PN_bar"].value)
    envelopes = []
    for pn in higher[-1:]:  # the highest PN has the smallest Di: it covers the others
        thick, s = pipes.select(values["DE_mm"].value, PN_bar=pn)
        envelopes.append(envelope(pipe, thick))
        pipe_steps = [*pipe_steps, *s]

    # Q, H0, Hs -------------------------------------------------------------------
    if "Q_l_s" in values:
        record("Q_l_s", "Débit de la conduite")
    else:
        v_calc = defaults["design_velocity_m_s"]
        q = put("Q_l_s", 1000.0 * v_calc * math.pi * pipe.Di_m**2 / 4.0, "demo",
                f"vitesse de calcul supposée {v_calc:g} m/s")  # fmt: skip
        rec(
            "Q", SECTION, "Débit de la conduite (règle par défaut)",
            "Q = 1000 * V_calcul * pi * Di^2 / 4", {"V_calcul": v_calc, "Di": pipe.Di_m},
            lambda V_calcul, Di: 1000.0 * V_calcul * math.pi * Di**2 / 4.0, "L/s", note=q.text,
        )  # fmt: skip
    if "H0_m_ngt" in values:
        record("H0_m_ngt", "Cote piézométrique amont")
    else:
        start = str(meta.get("from") or "")
        if str(meta.get("kind") or meta.get("usage") or "") == "refoulement":
            # A pumped main never takes the gravity rule below (spec_M14 §4): the pump head is asked
            head = defaults["refoulement_head_above_highest_ground_m"]
            tn = max(p.tn_m for p in profile.points)
            detail = (f"refoulement, HMT non donnée : TN maximal du profil + {head:g} m, jamais la "
                      "règle gravitaire (TN du premier point + charge)")
            h0 = put("H0_m_ngt", tn + head, "demo", detail)
            rec(
                "H0", SECTION, "Cote de refoulement (règle par défaut du refoulement)",
                "H0 = z_TN_max + h", {"z_TN_max": tn, "h": head},
                lambda z_TN_max, h: z_TN_max + h, "m", note=h0.text,
            )  # fmt: skip
        else:
            is_open = is_open_structure(start, cfg)
            head = defaults["head_above_ground_open_m" if is_open else "head_above_ground_m"]
            tn = profile.points[0].tn_m
            why = ("plan d'eau supposé d'un ouvrage à l'air libre" if is_open
                   else "charge supposée disponible au départ")  # fmt: skip
            detail = ", ".join(t for t in (f"TN du premier point + {head:g} m", why, start) if t)
            h0 = put("H0_m_ngt", tn + head, "demo", detail)
            rec(
                "H0", SECTION, "Cote piézométrique amont (règle par défaut)",
                "H0 = z_TN_amont + h", {"z_TN_amont": tn, "h": head},
                lambda z_TN_amont, h: z_TN_amont + h, "m", note=h0.text,
            )  # fmt: skip
    if "Hs_m_ngt" in values:
        record("Hs_m_ngt", "Cote statique amont maximale")
    if "T_ferm_s" in values:
        record("T_ferm_s", "Temps de fermeture de la vanne")

    # Warnings and scenarios ---------------------------------------------------------
    incomplete = meta.get("status") == "incomplet" or "incomplet" in profile.points[-1].note
    warnings = [f"Lecture du plan : {f}" for f in meta.get("flags", [])]
    if incomplete:
        warnings.append(
            "Profil INCOMPLET : pertes de charge et pressions calculées sur la longueur lue "
            "seulement, elles ne valent pas pour la conduite entière"
        )
    warnings += [
        f"{key} = {v.value:.2f} {v.unit} : {v.text}"
        for key, v in values.items()
        if v.to_confirm or v.detail
    ]
    note = " ; ".join(
        f"{key.split('_')[0]} = {values[key].value:.2f} {values[key].unit} : {values[key].label}"
        for key in ("H0_m_ngt", "Hs_m_ngt", "Q_l_s", "DE_mm", "PN_bar")
        if key in values and (values[key].to_confirm or key not in ("DE_mm", "PN_bar"))
    )
    if incomplete:
        note += " ; profil INCOMPLET"
    scenarios = []
    for sid, s in cfg["scenarios"].items():
        q_s = rec(
            f"{sid}.Q", SECTION, f"Débit du scénario « {s['title']} »", "Q_s = k * Q / 1000",
            {"k": s["q_factor"], "Q": values["Q_l_s"].value}, lambda k, Q: k * Q / 1000.0, "m3/s",
            note=values["Q_l_s"].text,
        )  # fmt: skip
        scenarios.append(Scenario(
            id=sid, title=s["title"], Q_m3_s=q_s, H0_m=values["H0_m_ngt"].value,
            Hs_m=values["Hs_m_ngt"].value if "Hs_m_ngt" in values else None,
            delivery_points=points, delivery_open=is_open_structure(str(meta.get("to") or ""), cfg),
            note=note,
        ))  # fmt: skip
    kind = str(meta.get("kind") or meta.get("usage") or "")
    if kind == "refoulement" and "Hs_m_ngt" not in values:
        warnings.append(
            "Refoulement : la ligne statique est prise au niveau aval (H0 - pertes de charge) ; le "
            "vrai maximum est la hauteur à débit nul de la pompe (courbe de la pompe à fournir)"
        )
    resolved = ResolvedPipe(
        name=name, pipe=pipe, values=values, scenarios=scenarios, envelopes=envelopes,
        incomplete=incomplete, rock_pk_m=rock, warnings=warnings, kind=kind,
    )  # fmt: skip
    return resolved, rec.steps + pipe_steps


def load_meta(path: str | Path) -> dict[str, Any] | None:
    """<name>.meta.json written next to the CSV by the PDF import; None if there is none."""
    path = Path(path)
    meta = path.with_name(f"{path.stem}.meta.json")
    return json.loads(meta.read_text(encoding="utf-8")) if meta.is_file() else None


def run_profile(
    path: str | Path,
    override: Mapping[str, Any] | None = None,
    *,
    epanet: bool = True,
    inp_dir: str | Path | None = None,
) -> tuple[ProfileStudy, list[CalcStep]]:
    """Read <name>.csv and <name>.meta.json (if any), resolve the inputs, run every scenario."""
    path = Path(path)
    profile = load_profile(path)
    meta = load_meta(path)
    resolved, steps = resolve(path.stem, profile, meta, override)
    profile, s = deduce_level_reference(profile, resolved.pipe.DE_mm / 1000.0)
    steps += s
    resolved.warnings.append(f"Niveau projet du plan : {profile.level_note}")
    geometry, s = run_geometry(profile)
    steps += s
    scn_cfg = load_config("network_scenarios")
    start = str((meta or {}).get("from") or "")
    end = str((meta or {}).get("to") or "")
    upstream_open = is_open_structure(start, scn_cfg) if start else None
    pumped = resolved.kind == "refoulement"
    closure = resolved.values.get("T_ferm_s")
    results: list[HydraulicsResult] = []
    surges: list[WaterHammerResult] = []
    checks: dict[str, Any] = {}
    cases = [(resolved.pipe, scenario) for scenario in resolved.scenarios]
    cases += [
        (p, scenario.model_copy(update={
            "id": f"{scenario.id}_ENV", "title": f"{scenario.title}, enveloppe : {p.series}",
            "note": f"{scenario.note} ; enveloppe : {p.designation}, la limite entre les classes "
            "imprimées n'est pas lue sur le plan",
        }))
        for p in resolved.envelopes for scenario in resolved.scenarios
    ]  # fmt: skip
    hyd_cfg = criteria.network_hydraulics(resolved.kind)  # shared criteria of the pipe role (C5)
    for pipe, scenario in cases:
        if pumped and scenario.Hs_m is None:  # pump stopped: static line at the level downstream
            scenario = scenario.model_copy(update={"static_downstream": True})
        if pumped:  # pump against a closed valve downstream (review C4)
            ratio = load_config("network_criteria")["water_hammer"]["pump_trip"]["shutoff_ratio"]
            scenario = scenario.model_copy(update={"shutoff_ratio": float(ratio)})
        res, s = hydraulics.run(profile, pipe, scenario, cfg=hyd_cfg)
        results.append(res)
        steps += s
        wh, s = water_hammer.run(
            profile, pipe, res,
            closure_time_s=closure.value if closure else None,
            closure_note=closure.text if closure else "", upstream_open=upstream_open,
            kind=resolved.kind, hyd_cfg=hyd_cfg,
        )  # fmt: skip
        surges.append(wh)
        steps += s
        if epanet or inp_dir is not None:
            from hydra_etudes.m10_reseau import epanet as epa  # wntr is slow to import

            wn = epa.build(res, pipe)
            if inp_dir is not None and pipe is resolved.pipe:
                epa.write_inp(wn, Path(inp_dir) / f"{path.stem}_{scenario.id}.inp")
            if epanet:
                checks[scenario.id], s = epa.cross_check(wn, res)
                steps += s
    slopes, s = slope_blocks.run(profile, drawing_rule=(meta or {}).get("slope_rule_pct"))
    steps += s
    equip, s = equipment.run(
        profile, equipment.real_from_meta(meta), DE_m=resolved.pipe.DE_mm / 1000.0,
        start_open=upstream_open, end_open=is_open_structure(end, scn_cfg) if end else None,
        end_text=end,
    )  # fmt: skip
    steps += s
    warnings = []
    if resolved.incomplete:
        warnings.append("Profil INCOMPLET : quantités de la longueur lue seulement")
    if resolved.envelopes:
        warnings.append(
            f"Plusieurs PN imprimés sur le plan : tout le tube est compté en PN "
            f"{resolved.pipe.PN_bar:g}, la masse et le prix sont sous-estimés là où le PN est plus "
            "élevé"
        )
    failed = [i for r in (*results, *surges) for i in r.failed]
    if failed:
        warnings.append(
            f"{resolved.pipe.designation} : vérifications non satisfaites ({', '.join(failed)}), "
            "quantités à reprendre si le tube ou le tracé change"
        )
    qty, s = quantities.run(
        profile, resolved.pipe, equip, rock_pk_m=resolved.rock_pk_m, warnings=warnings
    )
    steps += s
    study = ProfileStudy(
        profile=profile, geometry=geometry, resolved=resolved, results=results, epanet=checks,
        slopes=slopes, equipment=equip, water_hammer=surges, quantities=qty,
    )  # fmt: skip
    return study, steps
