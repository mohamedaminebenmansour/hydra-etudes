"""Longitudinal profile of a pipe: CSV loader, validation, geometry (spec_M10 §1, §4).

CSV columns: point, pk_m, tn_m_ngt, projet_m_ngt, profondeur_m, source_note (free text).
"projet" is the pipe level printed on the drawing; `level_reference` tells whether it is
the pipe axis or the invert (config/network_criteria.yaml).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §4"
REF = "spec_M10 §4 ; levé du profil en long"
NUMBER_COLUMNS = ("pk_m", "tn_m_ngt", "projet_m_ngt", "profondeur_m")
COLUMNS = ("point", *NUMBER_COLUMNS, "source_note")


class ProfileError(ValueError):
    """The file is not a valid profile. `errors` = French messages with the line number."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("Profil en long non valide : " + " ; ".join(errors))


class ProfilePoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    point: int
    pk_m: float
    tn_m: float  # ground level (terrain naturel), m NGT
    projet_m: float  # pipe level, m NGT
    depth_m: float  # printed depth
    note: str = ""


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    points: tuple[ProfilePoint, ...]
    level_reference: Literal["axis", "invert"]
    # How the level reference was chosen, in French (empty: the config value, not yet said)
    level_note: str = ""


class ProfileGeometry(BaseModel):
    n_points: int
    missing_points: list[int]  # numbers absent from the survey numbering
    total_length_m: float
    z_tn_min_m: float
    z_tn_max_m: float
    z_projet_min_m: float
    z_projet_max_m: float
    depth_min_m: float
    depth_max_m: float
    depth_consistency_max_m: float
    depth_consistency_ok: bool
    inconsistent_points: list[int]


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def load_profile(path: str | Path, cfg: Mapping[str, Any] | None = None) -> Profile:
    """Read a profile CSV (UTF-8, comma separated, decimal point)."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ProfileError(["le fichier n'est pas encodé en UTF-8"]) from exc
    return parse_profile(text, cfg)


def parse_profile(text: str, cfg: Mapping[str, Any] | None = None) -> Profile:
    """Profile from the CSV text. Raises ProfileError listing every problem found."""
    cfg = cfg or load_config("network_criteria")["profile"]
    reader = csv.DictReader(io.StringIO(text), strict=True)
    missing = [c for c in COLUMNS[:-1] if c not in (reader.fieldnames or ())]
    if missing:
        raise ProfileError([f"colonnes absentes : {', '.join(missing)}"])

    errors: list[str] = []
    points: list[ProfilePoint] = []
    try:
        for row in reader:
            point = _read_row(row, reader.line_num, errors)
            if point is None:
                continue
            if points and point.point <= points[-1].point:
                errors.append(
                    f"ligne {reader.line_num} : le numéro de point {point.point} "
                    f"ne suit pas {points[-1].point}"
                )
            if points and point.pk_m <= points[-1].pk_m:
                errors.append(
                    f"ligne {reader.line_num} : le PK {point.pk_m:.2f} "
                    f"n'est pas supérieur au précédent ({points[-1].pk_m:.2f})"
                )
            points.append(point)
    except csv.Error as exc:
        errors.append(f"ligne {reader.line_num} : CSV illisible ({exc})")
    if not errors and len(points) < 2:
        errors.append("au moins deux points sont nécessaires")
    if errors:
        raise ProfileError(errors)
    return Profile(points=tuple(points), level_reference=cfg["level_reference"])


def _read_row(row: Mapping[Any, Any], line: int, errors: list[str]) -> ProfilePoint | None:
    """One CSV row; None (and messages in `errors`) if a value is not valid."""
    bad = []
    if None in row:  # more cells than columns: often a decimal comma
        bad.append("trop de colonnes (virgule décimale ?)")
    number = (row["point"] or "").strip()
    if not number.isdecimal():
        bad.append(f"numéro de point non valide ({number!r})")
    values = {}
    for c in NUMBER_COLUMNS:
        raw = (row[c] or "").strip()
        try:
            values[c] = float(raw)
        except ValueError:
            values[c] = math.nan
        if not math.isfinite(values[c]):
            bad.append(f"{c} non numérique ({raw!r})")
    if bad:
        errors.extend(f"ligne {line} : {b}" for b in bad)
        return None
    return ProfilePoint(
        point=int(number),
        pk_m=values["pk_m"],
        tn_m=values["tn_m_ngt"],
        projet_m=values["projet_m_ngt"],
        depth_m=values["profondeur_m"],
        note=(row.get("source_note") or "").strip(),
    )


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #


def depth_gap(tn_m: float, projet_m: float, depth_m: float) -> float:
    """|TN - projet - profondeur| [m], without the floating point noise (1e-6 m)."""
    return round(abs(tn_m - projet_m - depth_m), 6)


def run(
    profile: Profile, cfg: Mapping[str, Any] | None = None
) -> tuple[ProfileGeometry, list[CalcStep]]:
    """Length, extreme levels and depths, consistency of the printed depths."""
    cfg = cfg or load_config("network_criteria")["profile"]
    pts = profile.points
    rec = Recorder("M10.PROF", REF)

    numbers = {p.point for p in pts}
    absent = [n for n in range(pts[0].point, pts[-1].point) if n not in numbers]
    n_points = rec(
        "n_points", SECTION, "Nombre de points du profil", "n = nombre de lignes du levé", {},
        lambda: len(pts), "-",
        note=f"Numéros absents du levé : {', '.join(map(str, absent))}" if absent else "",
    )  # fmt: skip
    length = rec(
        "L", SECTION, "Longueur totale du profil", "L = PK_fin - PK_debut",
        {"PK_fin": pts[-1].pk_m, "PK_debut": pts[0].pk_m},
        lambda PK_fin, PK_debut: PK_fin - PK_debut, "m",
    )  # fmt: skip

    def extreme(id: str, title: str, symbol: str, attr: str, pick: Any) -> float:
        p = pick(pts, key=lambda q: getattr(q, attr))
        value = getattr(p, attr)
        return rec(
            id, SECTION, title, f"{id} = {pick.__name__}({symbol})", {}, lambda: value, "m",
            note=f"{value:.2f} m au point {p.point} (PK {p.pk_m:.2f} m)",
        )  # fmt: skip

    z_tn_min = extreme("z_TN_min", "Altitude TN minimale", "z_TN", "tn_m", min)
    z_tn_max = extreme("z_TN_max", "Altitude TN maximale", "z_TN", "tn_m", max)
    z_min = extreme("z_projet_min", "Altitude projet minimale", "z_projet", "projet_m", min)
    z_max = extreme("z_projet_max", "Altitude projet maximale", "z_projet", "projet_m", max)
    h_min = extreme("h_min", "Profondeur minimale", "h", "depth_m", min)
    h_max = extreme("h_max", "Profondeur maximale", "h", "depth_m", max)

    limit = cfg["depth_consistency_max_m"]
    gaps = [depth_gap(p.tn_m, p.projet_m, p.depth_m) for p in pts]
    i = max(range(len(pts)), key=gaps.__getitem__)
    gap = rec(
        "ecart", SECTION, "Écart maximal entre profondeur imprimée et altitudes",
        "ecart = max |z_TN - z_projet - h|",
        {"z_TN": pts[i].tn_m, "z_projet": pts[i].projet_m, "h": pts[i].depth_m},
        lambda z_TN, z_projet, h: depth_gap(z_TN, z_projet, h), "m",
        note=f"Point {pts[i].point} (PK {pts[i].pk_m:.2f} m)",
    )  # fmt: skip
    wrong = [p.point for p, g in zip(pts, gaps, strict=True) if g > limit]
    ok = rec.check(
        "check_ecart", SECTION, "Cohérence des profondeurs du profil", "ecart <= ecart_max",
        gap, limit, "m", "ecart", "ecart_max",
        reference="config/network_criteria.yaml profile.depth_consistency_max_m",
        note=f"Points à vérifier : {', '.join(map(str, wrong))}" if wrong else "",
    )  # fmt: skip
    result = ProfileGeometry(
        n_points=n_points,
        missing_points=absent,
        total_length_m=length,
        z_tn_min_m=z_tn_min,
        z_tn_max_m=z_tn_max,
        z_projet_min_m=z_min,
        z_projet_max_m=z_max,
        depth_min_m=h_min,
        depth_max_m=h_max,
        depth_consistency_max_m=gap,
        depth_consistency_ok=ok,
        inconsistent_points=wrong,
    )
    return result, rec.steps


def deduce_level_reference(
    profile: Profile, DE_m: float, cfg: Mapping[str, Any] | None = None
) -> tuple[Profile, list[CalcStep]]:
    """Pipe level of the drawing: bottom of the pipe if TN - projet = cover + DE at most points.

    Otherwise the config value (pipe axis) is kept and said: it is never assumed silently.
    """
    cfg = cfg or load_config("network_criteria")["profile"]
    rule = cfg["invert_detection"]
    rec = Recorder("M10.PROF", REF)
    depths = [p.tn_m - p.projet_m for p in profile.points]
    target = rule["cover_m"] + DE_m
    n_ok = sum(abs(h - target) <= rule["tolerance_m"] + 1e-9 for h in depths)
    share = rec(
        "niveau.part", SECTION, "Part des points avec profondeur = couverture + DE",
        "part = n(|z_TN - z_projet - (c + DE)| <= tol) / n",
        {"c": rule["cover_m"], "DE": DE_m, "tol": rule["tolerance_m"], "n": len(depths)},
        lambda c, DE, tol, n: n_ok / n, "-",
        note=f"{n_ok} points sur {len(depths)} ; couverture type DEMO – à confirmer",
    )  # fmt: skip
    if share >= rule["share_min"] - 1e-9:
        level, note = "invert", (
            f"fil d'eau bas (déduit, à confirmer) : z_TN - z_projet = {target:.2f} m "
            f"(couverture {rule['cover_m']:.2f} m + DE) sur {100 * share:.0f} % des points"
        )
    else:
        level = cfg["level_reference"]
        name = "axe de la conduite" if level == "axis" else "fil d'eau bas"
        note = (f"{name} (hypothèse par défaut de la configuration, à confirmer) : profondeur "
                f"= couverture + DE sur {100 * share:.0f} % des points seulement")  # fmt: skip
    rec.info("niveau", SECTION, "Niveau projet du plan", note)
    return profile.model_copy(update={"level_reference": level, "level_note": note}), rec.steps
