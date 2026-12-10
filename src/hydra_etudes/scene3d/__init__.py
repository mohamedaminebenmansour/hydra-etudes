"""3D scene of every reservoir type, built from the calculation trace only (plan phase 6).

`build_scene(steps, title=..., kind=...)` picks the first builder of config/scene3d.yaml whose
`detect` step is in the trace (circular M2-M6, rectangular M12, brise-charge), lets it place the
parts, then adds what the viewer shows around them: numbered callouts and gauges (config), the
steps every part names (for the click panel), the ouvrage inputs with their origin and the
cartouche. `write_scene` writes scene.json (Studio viewer) and scene.glb (glTF, other software).
Returns None when no builder fits (a pipe, a network, a study without a tank).
PROTOTYPE – NOT FOR CONSTRUCTION.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.scene.model import Callout, Scene, Value
from hydra_etudes.trace import CalcStep, fmt_value

from . import brise_charge, circular, rect  # noqa: F401  (register the builders)
from .base import BUILDERS
from .geometry import extent, scene_bounds
from .index import MissingStep, StepIndex

__all__ = ["MissingStep", "StepIndex", "build_scene", "cfg", "write_scene"]


def cfg() -> dict[str, Any]:
    return load_config("scene3d")


def pick_builder(ix: StepIndex, c: Mapping[str, Any]) -> dict[str, Any] | None:
    return next((b for b in c["builders"] if b["detect"] in ix), None)


# --------------------------------------------------------------------------- value texts
def value_text(ix: StepIndex, spec: Mapping[str, Any]) -> Value | None:
    """Text of one callout / gauge value (None when its step is not in the trace)."""
    sid, label = spec["step"], spec["label"]
    if sid not in ix:
        return None
    s = ix.step(sid)
    kind = spec.get("kind", "value")
    if kind == "input":
        key = spec["key"]
        if key not in s.inputs:
            return None
        v, unit = float(s.inputs[key]), spec.get("unit", "m")
        return Value(label=label, text=f"{fmt_value(v, unit)} {unit}", step=sid, value=v, unit=unit)
    if kind == "bars":
        n, phi = round(float(s.inputs["n"])), float(s.inputs["phi"])
        ha = f"HA{round(phi * 1000)}"
        if s.unit.endswith("/m"):
            text = f"{ha} e = {fmt_value(100 / n, 'cm')} cm"
            layers = round(float(s.inputs.get("layers", 1)))
            text += f" ({layers} nappes)" if layers > 1 else ""
        else:
            text = f"{n} {ha}"
        return Value(label=label, text=text, step=sid, value=float(s.value), unit=s.unit)
    if kind == "check":
        ck = s.check
        if ck is None:
            return None
        verdict = "✓" if ck.ok else "✗"
        lhs = fmt_value(ck.lhs, ck.unit) if ck.lhs is not None else fmt_value(s.value, s.unit)
        rhs = f" / {fmt_value(ck.rhs, ck.unit)}" if ck.rhs is not None else ""
        margin = f", marge {ck.margin_pct:.0f} %" if ck.margin_pct is not None else ""
        text = f"{lhs}{rhs} {ck.unit or s.unit} {verdict}{margin}".replace("  ", " ")
        return Value(label=label, text=text, step=sid, value=float(s.value), unit=s.unit)
    v = s.value
    text = f"{fmt_value(v, s.unit)} {s.unit}".strip() if s.unit != "-" else fmt_value(v)
    return Value(label=label, text=text, step=sid, value=float(v), unit=s.unit)


def margin_gauge(ix: StepIndex, label: str) -> Value | None:
    """Smallest margin of all checks (the governing one) and how many checks fail."""
    rows = [
        (s.check.margin_pct, k)
        for k, s in ix.by_id.items()
        if s.check is not None and s.check.margin_pct is not None
    ]
    if not rows:
        return None
    m, sid = min(rows)
    failed = sum(1 for s in ix.by_id.values() if s.check is not None and not s.check.ok)
    extra = f" – {failed} vérification(s) non satisfaite(s)" if failed else ""
    return Value(label=label, text=f"{m:.0f} %{extra}", step=sid, value=m, unit="%")


def step_json(s: CalcStep) -> dict[str, Any]:
    ck = s.check
    return {
        "title": s.title,
        "section": s.section,
        "formula": s.formula,
        "substituted": s.substituted,
        "inputs": s.inputs,
        "value": fmt_value(s.value, s.unit) if not isinstance(s.value, str) else s.value,
        "unit": s.unit,
        "reference": s.reference,
        "note": s.note,
        "check": None
        if ck is None
        else {
            "criterion": ck.criterion,
            "ok": ck.ok,
            "margin_pct": ck.margin_pct,
            "lhs": ck.lhs,
            "rhs": ck.rhs,
            "unit": ck.unit,
        },
    }


# --------------------------------------------------------------------------- entry points
def build_scene(
    steps: Iterable[CalcStep | dict[str, Any]],
    *,
    title: str,
    kind: str = "",
    cartouche: Sequence[tuple[str, str]] = (),
    inputs: Sequence[Mapping[str, Any]] = (),
) -> Scene | None:
    c = cfg()
    ix = StepIndex(steps)
    b = pick_builder(ix, c)
    if b is None:
        return None
    parts, dims = BUILDERS[b["key"]](ix, c).run()
    by_id = {p.id: p for p in parts}
    callouts: list[Callout] = []
    for spec in c["callouts"].get(b["key"], []):
        part = by_id.get(spec["part"])
        vals = [v for v in (value_text(ix, x) for x in spec["values"]) if v is not None]
        if part is None or not vals:
            continue
        part.values += vals
        lo, hi = extent(part)
        at = (hi[0], (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2)  # right side, mid-height
        callouts.append(
            Callout(
                n=len(callouts) + 1,
                part=part.id,
                at=at,
                title=spec["title"],
                lines=[f"{v.label} : {v.text}" for v in vals],
            )
        )
    gauges = [v for v in (value_text(ix, x) for x in c["gauges"].get(b["key"], [])) if v]
    mg = margin_gauge(ix, c["margin_label"])
    if mg:
        gauges.append(mg)
    scene = Scene(
        title=title,
        kind=kind or b["key"],
        bounds=scene_bounds(parts),
        parts=parts,
        callouts=callouts,
        dims=dims,
        gauges=gauges,
        cartouche=list(cartouche),
        inputs=[dict(x) for x in inputs],
    )
    scene.steps = {k: step_json(ix.step(k)) for k in named_steps(scene, ix)}
    return scene


def named_steps(scene: Scene, ix: StepIndex) -> list[str]:
    """Every step the viewer may show: sources, values, quantities, gauges, dims, part checks."""
    ids: list[str] = []
    for p in scene.parts:
        ids += p.sources + [v.step for v in p.values + p.quantities if v.step]
        ids += ix.checks(p.checks) if p.checks else []
    ids += [g.step for g in scene.gauges if g.step]
    ids += [s for d in scene.dims for s in d.sources]
    return [k for k in dict.fromkeys(ids) if k in ix]


def write_scene(scene: Scene, out_dir: Path) -> dict[str, Path]:
    """scene.json (Studio) and scene.glb (glTF 2.0 binary) in `out_dir`."""
    from .gltf import write_glb

    files = cfg()["files"]
    out_dir.mkdir(parents=True, exist_ok=True)
    js = out_dir / files["json"]
    js.write_text(json.dumps(scene.model_dump(mode="json"), ensure_ascii=False), encoding="utf-8")
    glb = write_glb(scene, out_dir / files["glb"])
    return {"scene": js, "glb": glb}
