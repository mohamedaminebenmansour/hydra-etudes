"""IFC4 export of a tank scene (reservoir plan R7, ifcopenshell). PROTOTYPE, not for construction.

The IFC is a translation of the scene: no size is computed here. Each scene part becomes one IFC
element whose class comes from `ifc_export.yaml classes` (first id-prefix rule that matches), with
its material and a property set (`pset`, default Hydra_Calcul) holding the calculation step ids
of its sizes, its checks and its note, so a BIM viewer shows where each size comes from.

Geometry, one writer per scene shape (Strategy, `SHAPES`):
- box -> IfcExtrudedAreaSolid of a rectangle, extruded along z;
- cylinder -> IfcExtrudedAreaSolid of a circle along the axis start -> end;
- bars -> one extruded circle per bar (`Part.bar_starts`), all in one IfcReinforcingBar;
- polyline -> one extruded circle per segment (a swept disk along a sharp-cornered polyline
  fails in common IFC kernels).
Coordinates are the scene's (m, x along the tank, y across, z up), placed in one storey.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config

from .model import Part, Scene, Vec

Writer = Callable[[Any, Part], list[Any]]
SHAPES: dict[str, Writer] = {}


def shape(name: str) -> Callable[[Writer], Writer]:
    def deco(fn: Writer) -> Writer:
        SHAPES[name] = fn
        return fn

    return deco


def _ifc():
    try:
        import ifcopenshell  # noqa: PLC0415
        import ifcopenshell.api  # noqa: PLC0415,F401
        import ifcopenshell.api.aggregate  # noqa: PLC0415,F401
        import ifcopenshell.api.context  # noqa: PLC0415,F401
        import ifcopenshell.api.material  # noqa: PLC0415,F401
        import ifcopenshell.api.project  # noqa: PLC0415,F401
        import ifcopenshell.api.pset  # noqa: PLC0415,F401
        import ifcopenshell.api.root  # noqa: PLC0415,F401
        import ifcopenshell.api.spatial  # noqa: PLC0415,F401
        import ifcopenshell.api.unit  # noqa: PLC0415,F401
        import ifcopenshell.guid  # noqa: PLC0415,F401
    except ImportError as exc:  # optional dependency (pip install .[ifc])
        raise RuntimeError("IFC export needs ifcopenshell: pip install ifcopenshell") from exc
    return ifcopenshell


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm(v: Vec) -> float:
    return math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)


def _unit(v: Vec) -> Vec:
    n = _norm(v)
    return (v[0] / n, v[1] / n, v[2] / n)


def _perp(d: Vec) -> Vec:
    """A unit vector perpendicular to d (reference direction of the placement)."""
    ref = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
    x = (
        ref[1] * d[2] - ref[2] * d[1],
        ref[2] * d[0] - ref[0] * d[2],
        ref[0] * d[1] - ref[1] * d[0],
    )
    return _unit(x)


def _f(v: Vec) -> tuple[float, float, float]:
    return (float(v[0]), float(v[1]), float(v[2]))


def _axis(m: Any, at: Vec, z: Vec | None = None, x: Vec | None = None) -> Any:
    return m.createIfcAxis2Placement3D(
        m.createIfcCartesianPoint(_f(at)),
        m.createIfcDirection(_f(z)) if z else None,
        m.createIfcDirection(_f(x)) if x else None,
    )


def _rod(m: Any, start: Vec, end: Vec, r: float) -> Any:
    d = _sub(end, start)
    z = _unit(d)
    prof = m.createIfcCircleProfileDef("AREA", None, None, float(r))
    return m.createIfcExtrudedAreaSolid(
        prof, _axis(m, start, z, _perp(z)), m.createIfcDirection((0.0, 0.0, 1.0)), _norm(d)
    )


@shape("box")
def _box(m: Any, p: Part) -> list[Any]:
    assert p.min and p.size
    dx, dy, dz = p.size
    centre = m.createIfcAxis2Placement2D(m.createIfcCartesianPoint((dx / 2, dy / 2)), None)
    prof = m.createIfcRectangleProfileDef("AREA", None, centre, float(dx), float(dy))
    return [
        m.createIfcExtrudedAreaSolid(
            prof, _axis(m, p.min), m.createIfcDirection((0.0, 0.0, 1.0)), float(dz)
        )
    ]


@shape("cylinder")
def _cylinder(m: Any, p: Part) -> list[Any]:
    assert p.start and p.end and p.radius
    return [_rod(m, p.start, p.end, p.radius)]


@shape("bars")
def _bars(m: Any, p: Part) -> list[Any]:
    assert p.along and p.diameter
    r = p.diameter / 2
    return [
        _rod(m, s, (s[0] + p.along[0], s[1] + p.along[1], s[2] + p.along[2]), r)
        for s in p.bar_starts()
    ]


@shape("polyline")
def _polyline(m: Any, p: Part) -> list[Any]:
    assert p.points and p.radius
    pts = p.points
    return [
        _rod(m, a, b, p.radius)
        for a, b in zip(pts, pts[1:], strict=False)
        if _norm(_sub(b, a)) > 1e-9
    ]


def ifc_class(part_id: str, rules: list[Mapping[str, Any]]) -> tuple[str, str]:
    for r in rules:
        if part_id.startswith(r["prefix"]) and r.get("contains", "") in part_id:
            return r["ifc"], r["type"]
    raise ValueError(f"no IFC class rule for {part_id}")


def build(scene: Scene, cfg: Mapping[str, Any] | None = None) -> Any:
    """IFC model (ifcopenshell file) of the scene."""
    ifc = _ifc()
    api = ifc.api
    cfg = cfg or load_config("ifc_export")
    m = api.project.create_file(version=cfg["schema"])
    project = api.root.create_entity(m, ifc_class="IfcProject", name=cfg["project"])
    project.Description = f"{scene.title} – {scene.prototype}"
    api.unit.assign_unit(m, length={"is_metric": True, "raw": "METERS"})  # SI: m
    ctx = api.context.add_context(m, context_type="Model")
    body = api.context.add_context(
        m, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=ctx
    )
    site = api.root.create_entity(m, ifc_class="IfcSite", name=cfg["site"])
    bldg = api.root.create_entity(m, ifc_class="IfcBuilding", name=cfg["building"])
    storey = api.root.create_entity(m, ifc_class="IfcBuildingStorey", name=cfg["storey"])
    api.aggregate.assign_object(m, products=[site], relating_object=project)
    api.aggregate.assign_object(m, products=[bldg], relating_object=site)
    api.aggregate.assign_object(m, products=[storey], relating_object=bldg)
    origin = m.createIfcLocalPlacement(None, _axis(m, (0.0, 0.0, 0.0)))
    for obj in (site, bldg, storey):
        obj.ObjectPlacement = origin

    mats: dict[str, Any] = {}
    skip = set(cfg.get("skip_groups", []))
    products = []
    for p in scene.parts:
        if p.group in skip:
            continue
        cls, ptype = ifc_class(p.id, cfg["classes"])
        el = api.root.create_entity(m, ifc_class=cls, name=p.label, predefined_type=ptype)
        el.Tag = p.id
        if ptype == "USERDEFINED":
            el.ObjectType = p.label
        if cls == "IfcReinforcingBar":
            el.NominalDiameter = p.diameter
            el.BarLength = _norm(p.along) if p.along else None
        el.ObjectPlacement = m.createIfcLocalPlacement(origin, _axis(m, (0.0, 0.0, 0.0)))
        items = SHAPES[p.shape](m, p)
        rep = m.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
        el.Representation = m.createIfcProductDefinitionShape(None, None, [rep])
        name = cfg["materials"].get(p.material, p.material)
        if name not in mats:
            mats[name] = api.material.add_material(m, name=name)
        api.material.assign_material(m, products=[el], material=mats[name])
        pset = api.pset.add_pset(m, product=el, name=cfg["pset"])
        api.pset.edit_pset(
            m,
            pset=pset,
            properties={
                "SceneId": p.id,
                "Group": p.group,
                "Sources": ", ".join(p.sources),
                "Checks": ", ".join(p.checks),
                "Note": p.note or "-",
                "Status": scene.prototype,
            },
        )
        products.append(el)
    api.spatial.assign_container(m, products=products, relating_structure=storey)
    return m


def write(scene: Scene, path: Path, cfg: Mapping[str, Any] | None = None) -> Path:
    model = build(scene, cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(path))
    return path


def to_text(scene: Scene, cfg: Mapping[str, Any] | None = None) -> str:
    """IFC (STEP text) of the scene, for the Studio download."""
    return build(scene, cfg).to_string()


__all__ = ["SHAPES", "build", "ifc_class", "shape", "to_text", "write"]
