"""Child process of the TSNet adapter: JSON on stdin -> JSON in the file given as argument.

A separate process because TSNet prints, writes files in the current folder and needs a patch:
its discretisation puts 1-element arrays where numbers are expected, refused by numpy >= 2.4.
`_cal_n` / `_adjust` are the same formulas (tsnet.network.discretize 0.3.1) with plain numbers,
`_plain` turns the 1-element results of its node functions into numbers.
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path
from typing import Any

import numpy as np

G = 9.81  # m/s2, only to turn the asked valve loss into a loss coefficient K
MIN_LOSS_M = 1.1e-3  # per reach: about 4 cm on a whole pipe, negligible against the surge
NODES = ("add_leakage", "valve_node", "valve_end", "dead_end", "rev_end")  # used by a single line


def _cal_n(tm: Any, dt: float) -> list[int]:
    return [round(int(p.length / (p.wavev * dt))) for _, p in tm.pipes()]


def _adjust(tm: Any) -> Any:
    pipes = [p for _, p in tm.pipes()]
    phi = np.array([float(p.length / p.wavev / p.number_of_segments) for p in pipes])
    theta = float(phi.sum() / (phi @ phi))
    tm.wavespeed_adj = float(phi @ phi)
    for p in pipes:
        p.wavev = float(p.wavev * phi[int(p.id) - 1] * theta)
    tm.time_step = 1.0 / theta
    return tm


def _plain(fn: Any) -> Any:
    def one(x: Any) -> Any:
        return x.item() if isinstance(x, np.ndarray) and x.size == 1 else x

    def wrapped(*args: Any, **kw: Any) -> Any:
        out = fn(*args, **kw)
        return tuple(one(x) for x in out) if isinstance(out, tuple) else one(out)

    return wrapped


def simulate(d: dict[str, Any]) -> dict[str, Any]:
    """d: L, D, Q, a, T, hf (total head loss), H_up (head at the start of the pipe), H_valve (head
    lost in the valve), n (reaches), tf, pump (bool: valve at the start instead of the end)."""
    import tsnet
    import wntr
    from tsnet.network import discretize
    from tsnet.simulation import single

    discretize.cal_N, discretize.adjust_wavev = _cal_n, _adjust
    for name in NODES:
        setattr(single, name, _plain(getattr(single, name)))
    n, area = int(d["n"]), np.pi * d["D"] ** 2 / 4
    # below 1 mm of loss per reach TSNet sets a zero roughness, refused by WNTR >= 1.5
    d = {**d, "hf": max(d["hf"], n * MIN_LOSS_M)}
    dl, v = d["L"] / n, d["Q"] / area
    # Hazen-Williams C that gives exactly hf at Q (EPANET formula, SI); TSNet then derives its own f
    c = (10.667 * d["Q"] ** 1.852 * d["L"] / (d["D"] ** 4.871 * d["hf"])) ** (1 / 1.852)
    wn = wntr.network.WaterNetworkModel()
    wn.options.hydraulic.headloss = "H-W"
    wn.options.hydraulic.accuracy = 1e-6
    wn.options.time.duration = 0
    pump = bool(d["pump"])
    wn.add_reservoir("AMONT", base_head=d["H_up"] + (d["H_valve"] if pump else 0.0))
    h_end = d["H_up"] - d["hf"]
    wn.add_reservoir("AVAL", base_head=h_end - (0.0 if pump else d["H_valve"]))
    first, last = ("N0", "AVAL") if pump else ("AMONT", f"N{n}")
    names = [first, *(f"N{i}" for i in range(1, n)), last]
    low = min(h_end, d["H_up"]) - d["H_valve"] - 10.0  # elevations: any level below the heads
    for name in names:
        if name.startswith("N"):
            wn.add_junction(name, elevation=low)
    for i in range(n):
        wn.add_pipe(f"C{i}", names[i], names[i + 1], length=dl, diameter=d["D"], roughness=c)
    k = d["H_valve"] * 2 * G / v**2
    ends = ("AMONT", "N0") if pump else (f"N{n}", "AVAL")
    wn.add_valve("V", *ends, diameter=d["D"], valve_type="TCV", initial_setting=k)
    wntr.network.write_inpfile(wn, "bief.inp")

    tm = tsnet.network.TransientModel("bief.inp")
    tm.set_wavespeed(float(d["a"]))
    dt = dl / (2.0 * d["a"]) * (1 - 1e-9)  # two segments per reach, just under the Courant limit
    tm.set_time(float(d["tf"]), dt)
    tm.valve_closure("V", [float(d["T"]), 0.0, 0.0, 1.0])
    tm = tsnet.simulation.Initializer(tm, 0, "DD")
    tm = tsnet.simulation.MOCSimulator(tm, "bief")
    heads = [np.asarray(tm.get_link("C0").start_node_head)]
    heads += [np.asarray(tm.get_link(f"C{i}").end_node_head) for i in range(n)]
    at = heads[0 if pump else -1]
    keep = max(1, len(at) // 600)
    return {
        "x": [i * dl for i in range(n + 1)], "H0": [float(h[0]) for h in heads],
        "Hmax": [float(h.max()) for h in heads], "Hmin": [float(h.min()) for h in heads],
        "V0": float(abs(tm.get_link("C0").initial_velocity[0])), "dt": float(tm.time_step),
        "t": [float(i * tm.time_step) for i in range(0, len(at), keep)],
        "H_t": [float(h) for h in at[::keep]],
    }  # fmt: skip


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    result = simulate(json.load(sys.stdin))
    Path(sys.argv[1]).write_text(json.dumps(result), encoding="utf-8")
