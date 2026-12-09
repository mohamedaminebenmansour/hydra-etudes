"""Air valves (ventouses) and drains (vidanges) on the pipe line (spec_M10 §5).

High and low points are local extremes of the pipe level whose prominence (height above the
saddle that separates them from a higher point, or from the end of the pipe) reaches a threshold:
max(k x DE, minimum) with `prominence_min: DE`, else the fixed minimum. A smaller high point is a
"contre-pente / point haut parasite" (warning). The ends of the pipe are structures, except a high
last point that is not connected to a ventouse or to a free surface: a ventouse is proposed there.
A low point drained by a free-surface structure at the start (or the end) gets no vidange.
The proposals are then compared
with the real equipment of the drawing: recall (real equipment found) and precision (proposals
that exist). An extra proposal is "à examiner", not an error.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §5"
REF = "spec_M10 §5 ; config/network_criteria.yaml equipment"
_EPS = 1e-9  # floating point noise on levels, m

Kind = Literal["ventouse", "vidange"]
KINDS: tuple[Kind, ...] = ("ventouse", "vidange")


class Proposal(BaseModel):
    """One retained or discarded position."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Kind
    point: int
    pk_m: float
    z_m: float
    prominence_m: float
    reason: str


class RealEquipment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Kind
    pk_m: float
    point: int | None = None


class Match(BaseModel):
    type: Kind
    real_pk_m: float
    proposed_pk_m: float
    gap_m: float  # proposed - real


class Score(BaseModel):
    """None = undefined (no real equipment, or no proposal)."""

    n_real: int
    n_proposed: int
    n_matched: int
    recall: float | None
    precision: float | None


class Comparison(BaseModel):
    tolerance_m: float
    total: Score
    ventouse: Score
    vidange: Score
    matches: list[Match]
    missed: list[RealEquipment]
    extras: list[Proposal]  # proposals for review


class EquipmentResult(BaseModel):
    proposals: list[Proposal]  # by increasing PK
    discarded: list[Proposal]  # significant extremes not retained, with the reason
    comparison: Comparison | None  # None: the real equipment is not available
    comparison_text: str
    remarks: list[str]


class Extreme(NamedTuple):
    index: int
    prominence: float
    saddle_up: float  # level of the saddle upstream, then downstream
    saddle_down: float


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #


def high_points(z: Sequence[float]) -> list[Extreme]:
    """Every local maximum strictly inside the line (middle point of a plateau), with its
    prominence = z - max(upstream saddle, downstream saddle). Low points: give -z."""
    out, i, last = [], 1, len(z) - 1
    while i < last:
        j = i
        while j < last and abs(z[j + 1] - z[i]) < _EPS:
            j += 1
        if j < last and z[i] > z[i - 1] + _EPS and z[i] > z[j + 1] + _EPS:
            # of two equal summits, only the last one is as prominent as the whole hill
            up = down = z[i]
            for v in reversed(z[:i]):
                if v > z[i] + _EPS:
                    break
                up = min(up, v)
            for v in z[j + 1 :]:
                if v > z[i] - _EPS:
                    break
                down = min(down, v)
            out.append(Extreme((i + j) // 2, z[i] - max(up, down), up, down))
        i = j + 1
    return out


def spaced(
    extremes: Iterable[Extreme], pk: Sequence[float], spacing_m: float
) -> tuple[list[Extreme], list[Extreme]]:
    """(kept, dropped): the most prominent first, then those at `spacing_m` or more from them."""
    kept: list[Extreme] = []
    dropped: list[Extreme] = []
    for e in sorted(extremes, key=lambda e: (-e.prominence, e.index)):
        near = any(abs(pk[e.index] - pk[k.index]) < spacing_m - _EPS for k in kept)
        (dropped if near else kept).append(e)
    return sorted(kept), sorted(dropped)


def level_at(pk: Sequence[float], z: Sequence[float], x: float) -> float:
    """Linear interpolation, constant beyond the ends."""
    for k in range(1, len(pk)):
        if x <= pk[k]:
            return z[k - 1] + (z[k] - z[k - 1]) * max(x - pk[k - 1], 0.0) / (pk[k] - pk[k - 1])
    return z[-1]


def mean_slopes(
    pk: Sequence[float], z: Sequence[float], i: int, base_m: float
) -> tuple[float, float]:
    """Mean slopes [m/m] over `base_m` before and after point i (shorter at an end of the pipe)."""
    a, b = max(pk[i] - base_m, pk[0]), min(pk[i] + base_m, pk[-1])
    return (z[i] - level_at(pk, z, a)) / (pk[i] - a), (level_at(pk, z, b) - z[i]) / (b - pk[i])


def flat_positions(
    pk: Sequence[float], z: Sequence[float], max_slope_pct: float, every_m: float
) -> list[int]:
    """Points about every `every_m` along the runs of segments flatter than `max_slope_pct`."""
    out: list[int] = []
    a = 0
    while a < len(pk) - 1:
        b = a
        while (
            b < len(pk) - 1
            and 100.0 * abs(z[b + 1] - z[b]) / (pk[b + 1] - pk[b]) < max_slope_pct - _EPS
        ):
            b += 1
        for n in range(1, int((pk[b] - pk[a]) / every_m + _EPS) + 1):
            i = min(range(a, b + 1), key=lambda k: abs(pk[k] - pk[a] - n * every_m))
            if 0 < i < len(pk) - 1 and i not in out:
                out.append(i)
        a = max(b, a + 1)
    return out


# --------------------------------------------------------------------------- #
# Comparison with the real equipment
# --------------------------------------------------------------------------- #


def _score(n_real: int, n_proposed: int, n_matched: int) -> Score:
    return Score(
        n_real=n_real, n_proposed=n_proposed, n_matched=n_matched,
        recall=n_matched / n_real if n_real else None,
        precision=n_matched / n_proposed if n_proposed else None,
    )  # fmt: skip


def compare(
    proposals: Sequence[Proposal], real: Sequence[RealEquipment], tolerance_m: float
) -> Comparison:
    """One real equipment <-> one proposal of the same type, at `tolerance_m` at most.

    Both lists are read by increasing PK and the first free proposal within reach is taken: with
    one tolerance for all, this gives the largest possible number of pairs.
    """
    matches: list[Match] = []
    missed: list[RealEquipment] = []
    extras: list[Proposal] = []
    scores: dict[str, Score] = {}
    for kind in KINDS:
        free = sorted((p for p in proposals if p.type == kind), key=lambda p: p.pk_m)
        reals = sorted((r for r in real if r.type == kind), key=lambda r: r.pk_m)
        n = len(free)
        for r in reals:
            p = next((p for p in free if abs(p.pk_m - r.pk_m) <= tolerance_m + _EPS), None)
            if p is None:
                missed.append(r)
                continue
            free.remove(p)
            matches.append(Match(
                type=kind, real_pk_m=r.pk_m, proposed_pk_m=p.pk_m, gap_m=p.pk_m - r.pk_m
            ))  # fmt: skip
        extras += free
        scores[kind] = _score(len(reals), n, n - len(free))
    return Comparison(
        tolerance_m=tolerance_m, total=_score(len(real), len(proposals), len(matches)),
        matches=sorted(matches, key=lambda m: m.real_pk_m),
        missed=sorted(missed, key=lambda r: r.pk_m), extras=sorted(extras, key=lambda p: p.pk_m),
        **scores,
    )  # fmt: skip


def real_from_meta(meta: Mapping[str, Any] | None) -> list[RealEquipment] | None:
    """Equipment read on the drawing by the PDF import; None if there is no such reading."""
    if not meta or "equipment" not in meta:
        return None
    return [
        RealEquipment(type=name, pk_m=e["pk_approx_m"], point=e.get("nearest_point"))
        for e in meta["equipment"]
        if (name := str(e["name"]).lower()) in KINDS and e.get("pk_approx_m") is not None
    ]


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def run(
    profile: Profile,
    real: Sequence[RealEquipment] | None = None,
    cfg: Mapping[str, Any] | None = None,
    *,
    DE_m: float | None = None,
    start_open: bool | None = None,
    end_open: bool | None = None,
    end_text: str = "",
    high_end: bool = True,
) -> tuple[EquipmentResult, list[CalcStep]]:
    """Proposals on the profile; `real` = equipment of the drawing (None: not available).

    DE_m: outside diameter, for the threshold `prominence_min: DE`. start_open / end_open: the
    pipe starts / ends at a free surface (None = not known). end_text: what the end connects to.
    high_end: propose a ventouse at a high last point (False: the end is a node of a network).
    """
    cfg = cfg or load_config("network_criteria")["equipment"]
    pts = profile.points
    pk, z = [p.pk_m for p in pts], [p.projet_m for p in pts]
    d_min, L_min = cfg["spacing_min_m"], cfg["drain_length_min_m"]
    sharp, flat = cfg["sharp_break"], cfg["flat_stretch"]
    rec = Recorder("M10.EQP", REF)
    if cfg.get("prominence_min") == "DE" and DE_m is not None:
        p_min = rec(
            "seuil", SECTION, "Seuil de proéminence des points hauts et bas",
            "p_min = max(k * DE, p_plancher)",
            {"k": cfg["prominence_factor_de"], "DE": DE_m, "p_plancher": cfg["prominence_min_m"]},
            lambda k, DE, p_plancher: max(k * DE, p_plancher), "m",
            note="Règle « 1 × DE » de la configuration, DEMO – à confirmer",
        )  # fmt: skip
    else:
        p_min = rec(
            "seuil", SECTION, "Seuil de proéminence des points hauts et bas", "p_min = p_config",
            {"p_config": cfg["prominence_min_m"]}, lambda p_config: p_config, "m",
            note="Valeur fixe de la configuration, DEMO – à confirmer",
        )  # fmt: skip
    proposals: list[Proposal] = []
    discarded: list[Proposal] = []

    def item(kind: Kind, i: int, prominence: float, reason: str) -> Proposal:
        return Proposal(
            type=kind, point=pts[i].point, pk_m=pk[i], z_m=z[i], prominence_m=prominence,
            reason=reason,
        )  # fmt: skip

    def where(i: int) -> str:
        return f"point {pts[i].point}, PK {pk[i]:.2f} m"

    def too_close(kind: Kind, e: Extreme) -> Proposal:
        return item(
            kind, e.index, e.prominence, f"à moins de {d_min:g} m d'une {kind} plus marquée"
        )

    # Ventouses ---------------------------------------------------------------------
    summits = high_points(z)
    major = {e.index for e in summits if e.prominence >= p_min - _EPS}
    breaks = {
        e.index: mean_slopes(pk, z, e.index, sharp["base_m"])
        for e in summits
        if e.index not in major and e.prominence >= sharp["prominence_min_m"] - _EPS
    }
    breaks = {
        i: (up, down)
        for i, (up, down) in breaks.items()
        if 100.0 * (up - down) >= sharp["slope_change_min_pct"] - _EPS
    }
    kept, dropped = spaced([e for e in summits if e.index in major or e.index in breaks], pk, d_min)
    for n, e in enumerate(kept, 1):
        prominence = rec(
            f"VENT.{n}", SECTION, f"Proéminence du point haut ({where(e.index)})",
            "p = z_haut - max(z_col_amont, z_col_aval)",
            {"z_haut": z[e.index], "z_col_amont": e.saddle_up, "z_col_aval": e.saddle_down},
            lambda z_haut, z_col_amont, z_col_aval: z_haut - max(z_col_amont, z_col_aval), "m",
            note=f"Ventouse proposée (seuil {p_min:g} m)" if e.index in major else "",
        )  # fmt: skip
        reason = f"point haut, proéminence {prominence:.2f} m"
        if e.index in breaks:
            up, down = breaks[e.index]
            change = rec(
                f"VENT.{n}.di", SECTION, f"Changement de pente ({where(e.index)})",
                "di = i_amont - i_aval", {"i_amont": up, "i_aval": down},
                lambda i_amont, i_aval: i_amont - i_aval, "m/m",
                note=f"Pentes moyennes sur {sharp['base_m']:g} m de part et d'autre ; "
                f"ventouse proposée (seuil {sharp['slope_change_min_pct']:g} %)",
            )  # fmt: skip
            reason = (f"passage brusque de rampe à pente ({100 * change:.1f} %), "
                      f"proéminence {prominence:.2f} m")  # fmt: skip
        proposals.append(item("ventouse", e.index, prominence, reason))
    discarded += [too_close("ventouse", e) for e in dropped]
    if flat["enabled"]:
        for i in flat_positions(pk, z, flat["max_slope_pct"], flat["spacing_m"]):
            if all(abs(pk[i] - p.pk_m) >= d_min - _EPS for p in proposals):
                proposals.append(item(
                    "ventouse", i, 0.0,
                    f"long tronçon plat (pentes < {flat['max_slope_pct']:g} %)",
                ))  # fmt: skip
                rec.info(f"VENT.PLAT.{pts[i].point}", SECTION, "Ventouse sur tronçon plat",
                         f"{where(i)} : {proposals[-1].reason}")  # fmt: skip

    parasites = [e for e in summits if e.index not in major and e.index not in breaks
                 and e.prominence > _EPS]  # fmt: skip
    warnings = [
        f"Contre-pente / point haut parasite : {where(e.index)}, proéminence "
        f"{e.prominence:.2f} m < seuil {p_min:.2f} m (à reprendre au calage du projet, ou "
        "ventouse à examiner)"
        for e in parasites
    ]
    for e, w in zip(parasites, warnings, strict=True):
        rec.info(f"PARASITE.{pts[e.index].point}", SECTION, "Point haut parasite", w)
    last = len(z) - 1
    if high_end and z[last] > z[last - 1] + _EPS:
        connected = "ventouse" in end_text.lower()
        if connected or end_open:
            why = (f"raccordée sur « {end_text} »" if connected
                   else "ouvrage à surface libre (l'air s'échappe)")  # fmt: skip
            rec.info("VENT.FIN", SECTION, "Extrémité haute de la conduite",
                     f"{where(last)} : {why}, aucune ventouse proposée")  # fmt: skip
        else:
            rise = rec(
                "VENT.FIN", SECTION, f"Extrémité haute de la conduite ({where(last)})",
                "dz = z_fin - z_avant", {"z_fin": z[last], "z_avant": z[last - 1]},
                lambda z_fin, z_avant: z_fin - z_avant, "m",
                note="Ventouse proposée : la conduite monte jusqu'à son extrémité"
                + (f", raccordée sur « {end_text} »" if end_text else ""),
            )  # fmt: skip
            proposals.append(item("ventouse", last, rise, "extrémité haute de la conduite"))

    # Vidanges ------------------------------------------------------------------------
    bounds = sorted({0, *major, len(pk) - 1})
    sections: dict[int, tuple[float, float]] = {}
    drains: list[Extreme] = []
    for e in high_points([-v for v in z]):
        if e.prominence < p_min - _EPS:
            continue
        a = max(b for b in bounds if b < e.index)
        b = min(b for b in bounds if b > e.index)
        sections[e.index] = (pk[a], pk[b])
        length = pk[b] - pk[a]
        free = (a == 0 and start_open) or (b == len(pk) - 1 and end_open)
        if free:
            discarded.append(item(
                "vidange", e.index, e.prominence,
                "vidangé par l'ouvrage à surface libre " + ("amont" if a == 0 else "aval"),
            ))  # fmt: skip
        elif length > L_min + _EPS:
            drains.append(e)
        else:
            discarded.append(item(
                "vidange", e.index, e.prominence,
                f"tronçon vidangé de {length:.0f} m seulement (minimum {L_min:g} m)",
            ))  # fmt: skip
    kept, dropped = spaced(drains, pk, d_min)
    for n, e in enumerate(kept, 1):
        prominence = rec(
            f"VID.{n}", SECTION, f"Proéminence du point bas ({where(e.index)})",
            "p = min(z_col_amont, z_col_aval) - z_bas",
            {"z_bas": z[e.index], "z_col_amont": -e.saddle_up, "z_col_aval": -e.saddle_down},
            lambda z_bas, z_col_amont, z_col_aval: min(z_col_amont, z_col_aval) - z_bas, "m",
            note=f"Seuil {p_min:g} m",
        )  # fmt: skip
        up, down = sections[e.index]
        length = rec(
            f"VID.{n}.L", SECTION, f"Longueur vidangée ({where(e.index)})",
            "L = PK_haut_aval - PK_haut_amont", {"PK_haut_aval": down, "PK_haut_amont": up},
            lambda PK_haut_aval, PK_haut_amont: PK_haut_aval - PK_haut_amont, "m",
            note=f"Vidange proposée (longueur > {L_min:g} m)",
        )  # fmt: skip
        proposals.append(item(
            "vidange", e.index, prominence,
            f"point bas, proéminence {prominence:.2f} m, vidange {length:.0f} m de conduite",
        ))  # fmt: skip
    discarded += [too_close("vidange", e) for e in dropped]
    proposals.sort(key=lambda p: p.pk_m)
    discarded.sort(key=lambda p: p.pk_m)
    for p in discarded:
        rec.info(f"ECARTE.{p.type}.{p.point}", SECTION, f"{p.type.capitalize()} non retenue",
                 f"point {p.point}, PK {p.pk_m:.2f} m : {p.reason}")  # fmt: skip

    remarks = list(warnings)
    for i, j, end in ((0, 1, "à l'origine"), (-1, -2, "à l'extrémité")):
        if z[i] < z[j]:
            remarks.append(
                f"La conduite est en point bas {end} (PK {pk[i]:.2f} m) : vidange à prévoir "
                "dans l'ouvrage, non comptée ici"
            )

    # Comparison ------------------------------------------------------------------------
    if real is None:
        text, comparison = "Équipements réels : non disponible", None
        rec.info("COMP", SECTION, "Comparaison avec les équipements réels", text)
    else:
        comparison = compare(proposals, real, cfg["match_tolerance_m"])
        text = _comparison_steps(rec, comparison)
        for p in comparison.extras:
            remarks.append(
                f"{p.type.capitalize()} proposée à examiner, absente du plan : point {p.point}, "
                f"PK {p.pk_m:.2f} m ({p.reason})"
            )
        for r in comparison.missed:
            remarks.append(
                f"{r.type.capitalize()} du plan sans proposition à ± {comparison.tolerance_m:g} m :"
                f" PK {r.pk_m:.2f} m"
            )
    result = EquipmentResult(
        proposals=proposals, discarded=discarded, comparison=comparison, comparison_text=text,
        remarks=remarks,
    )  # fmt: skip
    return result, rec.steps


def _comparison_steps(rec: Recorder, c: Comparison) -> str:
    """Steps of the recall and the precision per type; returns the summary sentence."""
    parts = []
    for id, title, s in (
        ("ventouse", "ventouses", c.ventouse), ("vidange", "vidanges", c.vidange),
        ("total", "ventouses et vidanges", c.total),
    ):  # fmt: skip
        if s.n_real:
            rec(
                f"COMP.{id}.rappel", SECTION, f"Rappel, {title}", "rappel = n_retrouves / n_reels",
                {"n_retrouves": s.n_matched, "n_reels": s.n_real},
                lambda n_retrouves, n_reels: n_retrouves / n_reels, "-",
                note=f"Équipements du plan retrouvés à ± {c.tolerance_m:g} m",
            )  # fmt: skip
        if s.n_proposed:
            rec(
                f"COMP.{id}.precision", SECTION, f"Précision, {title}",
                "precision = n_retrouves / n_proposes",
                {"n_retrouves": s.n_matched, "n_proposes": s.n_proposed},
                lambda n_retrouves, n_proposes: n_retrouves / n_proposes, "-",
                note="Les autres propositions sont à examiner, pas des erreurs",
            )  # fmt: skip
        parts.append(
            f"{title} : {s.n_real} sur le plan, {s.n_matched} retrouvée(s), "
            f"{s.n_proposed - s.n_matched} proposition(s) à examiner"
        )
    text = " ; ".join(parts[:2])
    if not c.total.n_real:
        text = "Aucune ventouse ni vidange lue sur le plan : rappel non défini ; " + text
    rec.info("COMP", SECTION, "Comparaison avec les équipements réels", text)
    return text
