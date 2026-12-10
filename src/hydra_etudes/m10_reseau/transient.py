"""Pump trip of a rising main: stop time and surge envelope (review C1, C2). SCREENING ONLY.

A pump trip is first a pressure DROP at the pump, travelling to the reservoir; the overpressure
comes when the wave returns. The analytical formulas below (Mendiluce stop time, Joukowsky /
Michaud, linear envelope) are a first check used by M10 and M11: they never replace a transient
study (method of characteristics: Allievi, HAMMER ...), which stays required before execution.

Strategies, chosen by name in config (network_criteria.yaml water_hammer.pump_trip):
  stop time  `fixed` (a given T) | `mendiluce` (T = C + K L V / (g Hm))
  envelope   `uniform` (dH on the whole line, the former safe-side rule) |
             `pump_trip_linear` (full dH from the pump over L - a T / 2, then linear to 0 at the
             reservoir, a free surface where the head is held)
Pure functions; the callers record the CalcSteps.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

SCREENING = (
    "Disjonction de pompe : calcul de dépistage ; une étude transitoire (méthode des "
    "caractéristiques, Allievi / HAMMER) est requise avant exécution"
)


# --------------------------------------------------------------------------- #
# Stop time
# --------------------------------------------------------------------------- #


def mendiluce_C(slope: float, full_below: float, zero_above: float) -> float:
    """C of Mendiluce from Hm / L: 1 below `full_below`, 0 above `zero_above`, linear between."""
    if slope <= full_below:
        return 1.0
    if slope >= zero_above:
        return 0.0
    return 1.0 - (slope - full_below) / (zero_above - full_below)


def mendiluce_K(L: float, table: Sequence[Mapping[str, Any]]) -> float:
    """K of Mendiluce from the length: first row with L <= max_m (max_m null = no limit)."""
    for row in table:
        if row["max_m"] is None or L <= float(row["max_m"]):
            return float(row["K"])
    raise ValueError("Table K de Mendiluce sans dernière ligne ouverte (max_m: null)")


def mendiluce_time(L: float, V: float, Hm: float, g: float, C: float, K: float) -> float:
    """T = C + K L V / (g Hm) [s]: time for the flow to stop after a pump trip."""
    if Hm <= 0:
        raise ValueError(f"Hauteur manométrique nulle ou négative : {Hm:g} m")
    return C + K * L * V / (g * Hm)


class StopTime(Protocol):
    name: str

    def time(self, L: float, V: float, Hm: float, g: float) -> float: ...


class FixedStop:
    name = "fixed"

    def __init__(self, T: float) -> None:
        if T < 0:
            raise ValueError(f"Temps d'arrêt négatif : {T:g} s")
        self.T = T

    def time(self, L: float, V: float, Hm: float, g: float) -> float:
        return self.T


class MendiluceStop:
    name = "mendiluce"

    def __init__(self, cfg: Mapping[str, Any]) -> None:
        self.cfg = cfg

    def C(self, L: float, Hm: float) -> float:
        c = self.cfg["c_by_slope"]
        return mendiluce_C(Hm / L, float(c["full_below"]), float(c["zero_above"]))

    def K(self, L: float) -> float:
        return mendiluce_K(L, self.cfg["k_by_length"])

    def time(self, L: float, V: float, Hm: float, g: float) -> float:
        return mendiluce_time(L, V, Hm, g, self.C(L, Hm), self.K(L))


def stop_strategy(pump_trip: Mapping[str, Any], given_T: float | None = None) -> StopTime:
    """A user value always wins (`fixed`); else the method of the config."""
    if given_T is not None:
        return FixedStop(float(given_T))
    method = pump_trip["stop_time_method"]
    if method == "fixed":
        return FixedStop(float(pump_trip["fixed_s"]))
    if method == "mendiluce":
        return MendiluceStop(pump_trip["mendiluce"])
    raise ValueError(f"Méthode de temps d'arrêt inconnue {method!r} (fixed | mendiluce)")


# --------------------------------------------------------------------------- #
# Envelope along the line
# --------------------------------------------------------------------------- #


def plateau_length(L: float, a: float, T: float) -> float:
    """x0 = max(0, L - a T / 2): distance from the pump over which the full surge acts."""
    return max(0.0, L - a * T / 2.0)


def surge_linear(x: float, L: float, x0: float, dH: float) -> float:
    """dH(x) = dH for x <= x0, then linear to 0 at x = L (reservoir)."""
    if x <= x0:
        return dH
    if L <= x0:
        return dH
    return dH * max(0.0, L - x) / (L - x0)


Envelope = Callable[[float], float]


def envelope(kind: str, L: float, a: float, T: float, dH: float) -> Envelope:
    """dH at the distance x from the pump [m] for the envelope `kind`."""
    if kind == "uniform":
        return lambda x: dH
    if kind == "pump_trip_linear":
        x0 = plateau_length(L, a, T)
        return lambda x: surge_linear(x, L, x0, dH)
    raise ValueError(f"Enveloppe inconnue {kind!r} (uniform | pump_trip_linear)")


def local_high_points(z: Sequence[float]) -> list[int]:
    """Indices of the interior points higher than both neighbours, plus the ends if higher than
    their only neighbour (simple local maxima, flats counted once)."""
    n = len(z)
    out = []
    for i in range(n):
        left = z[i - 1] if i > 0 else float("-inf")
        right = z[i + 1] if i < n - 1 else float("-inf")
        if z[i] >= left and z[i] > right or (z[i] > left and z[i] >= right):
            out.append(i)
    return out


# --------------------------------------------------------------------------- #
# Closed-valve (shut-off) head of the pump (review C4)
# --------------------------------------------------------------------------- #


def shutoff_head(Hm: float, ratio: float) -> float:
    """H0 = r Hm: head of the pump at zero flow, from its duty head when no curve is given."""
    if ratio < 1.0:
        raise ValueError(f"Rapport hauteur à débit nul / HMT < 1 : {ratio:g}")
    return ratio * Hm
