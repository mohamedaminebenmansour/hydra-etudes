"""Synthetic DEMO village of the `reseau-carte` command (spec_M13 §8, step R8). PROTOTYPE.

A fictitious Tunisian-like village: one borehole (source) and its pump, a rising main to one
elevated reservoir, a trunk main, a looped street grid, a hamlet branch and 6 standpipes (bornes
fontaines); 30 pipes. Coordinates EPSG:22391 (Nord Tunisie): plausible but fictitious place, no
real network, village or survey. Every elevation, level, demand and pump value is DEMO (source
« demo », note DEMO); the drawn sections are an initial guess for the automatic design.

`build()` is deterministic; `write(path)` writes the project JSON. data/demo/reseau_carte_demo.json
is this file (tests/test_m13_outputs.py regenerates it and compares the bytes):

    python -m hydra_etudes.m13_reseau.demo_village
"""

from __future__ import annotations

from pathlib import Path

from hydra_etudes.m13_reseau import model as m

NAME = "village_demo"
PATH = Path(__file__).resolve().parents[3] / "data" / "demo" / "reseau_carte_demo.json"
ORIGIN = (512000.0, 318000.0)  # EPSG:22391, fictitious place (about 10.03 E, 36.16 N)
NOTE = "DEMO – village synthétique, valeur fictive à remplacer par le levé / les données réelles"
BY = "demo_village"


def _demo(value: float | list[tuple[float, float]], unit: str) -> m.Sourced:
    return m.Sourced(value=value, unit=unit, source="demo", note=NOTE)


def _xy(dx: float, dy: float) -> tuple[float, float]:
    return (ORIGIN[0] + dx, ORIGIN[1] + dy)


def build() -> m.Project:
    """The DEMO village project (deterministic)."""
    p = m.new_project(NAME, 22391)
    ids: dict[str, str] = {}

    def node(name: str, kind: str, dx: float, dy: float, z: float, **props: object) -> None:
        nonlocal p
        units = m.NODE_PROPS[kind]
        values = {"elevation_m": _demo(z, "m")}
        values |= {k: _demo(v, units[k]) for k, v in props.items()}  # type: ignore[arg-type]
        p, nid, _ = m.add_node(p, kind, xy=_xy(dx, dy), props=values, source="demo",  # type: ignore[arg-type]
                               by=BY, name=name)  # fmt: skip
        ids[name] = nid

    # Resource: borehole with its surface collecting tank (bâche de reprise: water levels given as
    # absolute levels), the pumping station SP1, rising main (point RM1) to the reservoir R1.
    node("F1", "source", 0, 0, 175.0, static_level_m=178.5, dynamic_level_m=177.5,
         yield_m3_s=0.008)  # fmt: skip
    node("SP1", "pump", 8, 0, 175.0, head_curve=[(0.006, 90.0)])
    node("RM1", "junction", 700, 350, 205.0)
    node("R1", "tank", 1500, 700, 240.0, init_level_m=2.5, min_level_m=0.5, max_level_m=4.0,
         diameter_m=10.0)  # fmt: skip
    # Trunk main and street grid G<i><j> (4 columns x 3 rows), ground falling to the south-east.
    node("T1", "junction", 1900, 500, 222.0)
    for j in range(3):
        for i in range(4):
            node(f"G{i + 1}{j + 1}", "junction", 2300 + 200 * i, 300 - 180 * j,
                 212.0 - 6.0 * i - 5.0 * j - (1.5 if (i + j) % 2 else 0.0))  # fmt: skip
    # Hamlet down the valley: static pressure above p_max (pressure reducer proposal).
    node("H1", "junction", 3100, -250, 178.0, demand_m3_s=0.0003)
    node("H2", "junction", 3400, -330, 171.0, demand_m3_s=0.0003)
    # Standpipes (bornes fontaines): demand = DEMO point value of config (0.5 L/s).
    taps = {"BF1": ("G21", 0, 60), "BF2": ("G41", 50, 40), "BF3": ("G13", -50, -40),
            "BF4": ("G32", 60, -40), "BF5": ("G43", 40, -50), "BF6": ("H1", 0, 60)}  # fmt: skip
    for name, (at, dx, dy) in taps.items():
        base = p.nodes[ids[at]]
        z = float(base.props["elevation_m"].value) - 0.5  # type: ignore[arg-type]
        node(name, "standpipe", base.point.x - ORIGIN[0] + dx, base.point.y - ORIGIN[1] + dy, z)

    def pipe(a: str, b: str, de: float, pn: float, bends: list[tuple[float, float, float]] = (),  # type: ignore[assignment]
             ) -> None:  # fmt: skip
        nonlocal p
        p, pid, _ = m.add_pipe(p, ids[a], ids[b], vertices_xy=[_xy(x, y) for x, y, _ in bends],
                               material="PE100", de_mm=de, pn_bar=pn, source="user", by=BY)  # fmt: skip
        if bends:  # DEMO ground level of the bends (profile of the pipe: ventouses / vidanges)
            pp = p.pipes[pid]
            verts = list(pp.vertices)
            entries = []
            for k, (_, _, z) in enumerate(bends, start=1):
                verts[k] = verts[k].model_copy(update={"z": _demo(z, "m")})
                entries.append(m._entry(pid, "set", f"vertices[{k}].z", None, z, "demo", BY, None))
            p = p.model_copy(update={"pipes": {**p.pipes, pid: pp.model_copy(
                update={"vertices": verts})}, "history": m._log(p, entries)})  # fmt: skip

    pipe("F1", "SP1", 90, 16)
    pipe("SP1", "RM1", 90, 16, [(300, 150, 186.0), (500, 250, 196.0)])
    pipe("RM1", "R1", 90, 16, [(1000, 500, 232.0), (1200, 600, 222.0)])  # ventouse, vidange
    pipe("R1", "T1", 90, 10, [(1700, 620, 226.0)])
    pipe("T1", "G11", 90, 10, [(2100, 400, 219.0)])
    for j in range(1, 4):
        for i in range(1, 4):
            pipe(f"G{i}{j}", f"G{i + 1}{j}", 63, 10)
    for i in range(1, 5):
        for j in range(1, 3):
            pipe(f"G{i}{j}", f"G{i}{j + 1}", 63, 10)
    pipe("G43", "H1", 63, 10, [(2900, -150, 183.0)])
    pipe("H1", "H2", 63, 10)
    for name, (at, _, _) in taps.items():
        pipe(at, name, 63, 10)
    zone = [_xy(2230, 360), _xy(2960, 360), _xy(2960, -100), _xy(2230, -100)]
    p, _, _ = m.add_zone(p, polygon_xy=zone, name="Z1", population=1500, source="demo", by=BY)
    return p


def write(path: str | Path = PATH) -> Path:
    return m.save(build(), path)


if __name__ == "__main__":  # pragma: no cover
    print(write())
