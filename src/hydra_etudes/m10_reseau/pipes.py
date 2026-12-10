"""PE100 pressure pipes: PN, wall thickness and internal diameter (spec_M10 §2).

Catalogue and coefficients: config/pipes.yaml.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §2"
REF = "EN 12201-2 ; config/pipes.yaml"


class Pipe(BaseModel):
    """One pipe of the catalogue. mm and bar are the trade units of the designation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    material: str
    series: str  # "SDR11"
    sdr: float  # nominal
    DE_mm: float
    e_mm: float
    Di_mm: float
    sdr_real: float  # DE / e
    sigma_s_mpa: float
    PN_bar: float
    roughness_m: float
    hazen_williams_c: float

    @property
    def Di_m(self) -> float:
        return self.Di_mm / 1000.0

    @property
    def PN_kpa(self) -> float:
        return self.PN_bar * 100.0

    @property
    def designation(self) -> str:
        return f"PEHD {self.material} DE {self.DE_mm:g} PN {self.PN_bar:g} ({self.series})"


def design_stress(mrs_mpa: float, C: float) -> float:
    """sigma_s = MRS / C [MPa]."""
    return mrs_mpa / C


def nominal_pressure(sigma_s_mpa: float, sdr: float) -> float:
    """PN = 20 sigma_s / (SDR - 1) [bar] (thin wall formula, 1 MPa = 10 bar)."""
    return 20.0 * sigma_s_mpa / (sdr - 1.0)


def internal_diameter(DE: float, e: float) -> float:
    """Di = DE - 2 e (same unit as the inputs)."""
    return DE - 2.0 * e


def standard_dimension_ratio(DE: float, e: float) -> float:
    """SDR = DE / e."""
    return DE / e


def hydrostatic_pressure(sigma_mpa: float, d_mm: float, e_mm: float) -> float:
    """Hydrostatic test pressure p = 2 sigma e / (d - e) [bar] (ISO 1167-1)."""
    return 20.0 * sigma_mpa * e_mm / (d_mm - e_mm)


def derating_factor(T_c: float, table: Mapping[float, float]) -> float:
    """Pressure reduction factor f_T at the water temperature T [°C] (linear between rows).

    Below the first row: the first factor (no uprating). Above the last row: ValueError (French).
    """
    rows = sorted((float(t), float(f)) for t, f in table.items())
    if T_c > rows[-1][0]:
        raise ValueError(
            f"Température de l'eau {T_c:g} °C au-delà de la table de déclassement "
            f"({rows[-1][0]:g} °C) : tube non couvert, avis du fournisseur requis"
        )
    if T_c <= rows[0][0]:
        return rows[0][1]
    for (t0, f0), (t1, f1) in zip(rows, rows[1:], strict=False):
        if T_c <= t1:
            return f0 + (f1 - f0) * (T_c - t0) / (t1 - t0)
    return rows[-1][1]  # pragma: no cover


def temperature_factor(
    material: str, T_c: float, cfg: Mapping[str, Any] | None = None
) -> tuple[float, str]:
    """(f_T, source) of a material of config/pipes.yaml; 1.0 if it has no derating table."""
    cfg = cfg or load_config("pipes")
    der = _material(cfg, material).get("temperature_derating")
    if not der:
        return 1.0, f"pas de table de déclassement pour {material}"
    return derating_factor(T_c, der["table_c"]), str(der["source"])


def series_for_pn(
    PN_bar: float, material: str | None = None, cfg: Mapping[str, Any] | None = None
) -> str:
    """Name of the series whose calculated PN is the requested one, e.g. 16 -> 'SDR11'."""
    cfg = cfg or load_config("pipes")
    mat = _material(cfg, material or cfg["default_material"])
    sigma = design_stress(mat["mrs_mpa"], mat["design_coefficient"])
    pns = {name: nominal_pressure(sigma, s["sdr"]) for name, s in cfg["series"].items()}
    for name, pn in pns.items():
        if abs(pn - PN_bar) < 1e-6:
            return name
    known = ", ".join(f"PN {pn:g}" for pn in pns.values())
    raise ValueError(f"PN {PN_bar:g} absent du catalogue (disponibles : {known})")


def select(
    DE_mm: float,
    *,
    series: str | None = None,
    PN_bar: float | None = None,
    material: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[Pipe, list[CalcStep]]:
    """Pipe of the catalogue from its DE and either its series ('SDR11') or its PN (16)."""
    cfg = cfg or load_config("pipes")
    material = material or cfg["default_material"]
    mat = _material(cfg, material)
    if (series is None) == (PN_bar is None):
        raise ValueError("Donner soit la série (SDR), soit le PN du tube")
    if series is None:
        series = series_for_pn(PN_bar, material, cfg)  # type: ignore[arg-type]
    if series not in cfg["series"]:
        raise ValueError(f"Série {series} absente du catalogue ({', '.join(cfg['series'])})")
    sdr = cfg["series"][series]["sdr"]
    walls = cfg["series"][series]["wall_mm"]
    if DE_mm not in walls:
        known = ", ".join(f"{d:g}" for d in walls)
        raise ValueError(f"DE {DE_mm:g} {series} absent du catalogue (DE disponibles : {known})")

    rec = Recorder(f"M10.PIPE.DE{DE_mm:g}_{series}", REF)
    sigma = rec(
        "sigma_s", SECTION, f"Contrainte de calcul du {material}", "sigma_s = MRS / C",
        {"MRS": mat["mrs_mpa"], "C": mat["design_coefficient"]},
        lambda MRS, C: design_stress(MRS, C), "MPa",
    )  # fmt: skip
    pn = rec(
        "PN", SECTION, "Pression nominale", "PN = 20 * sigma_s / (SDR - 1)",
        {"sigma_s": sigma, "SDR": sdr}, lambda sigma_s, SDR: nominal_pressure(sigma_s, SDR), "bar",
    )  # fmt: skip
    dims = {"DE": DE_mm, "e": walls[DE_mm]}
    di = rec(
        "Di", SECTION, "Diamètre intérieur", "Di = DE - 2 * e", dims, internal_diameter, "mm",
        note="Épaisseur nominale (minimale) : à vérifier catalogue fournisseur",
    )  # fmt: skip
    ratio = rec(
        "SDR", SECTION, "Rapport dimensionnel réel", "SDR_reel = DE / e", dims,
        standard_dimension_ratio, "-",
    )  # fmt: skip
    pipe = Pipe(
        material=material,
        series=series,
        sdr=sdr,
        DE_mm=DE_mm,
        e_mm=dims["e"],
        Di_mm=di,
        sdr_real=ratio,
        sigma_s_mpa=sigma,
        PN_bar=pn,
        roughness_m=mat["roughness_m"],
        hazen_williams_c=mat["hazen_williams_c"],
    )
    return pipe, rec.steps


def catalogue(cfg: Mapping[str, Any] | None = None) -> list[Pipe]:
    """Every pipe of config/pipes.yaml (default material)."""
    cfg = cfg or load_config("pipes")
    return [
        select(de, series=name, cfg=cfg)[0]
        for name, s in cfg["series"].items()
        for de in s["wall_mm"]
    ]


def _material(cfg: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if name not in cfg["materials"]:
        raise ValueError(f"Matériau {name} absent de config/pipes.yaml")
    return cfg["materials"][name]
