"""3D schematic of the equipment of a bordereau (docs/spec_equipement.md §7). PROTOTYPE.

Built from the equipment trace only: every piece is drawn with the size of its step
« EQP.<ouvrage>.<ligne>.G<i> » (face-to-face length EN 558 / k x DN, flange diameter EN 1092-2)
and shows, on click, its article, designation, quantity, price and the calculated values of its
line (velocity at its DN, singular loss, thrust, joints and bolts) and the engineer's avis.

Positions are SCHEMATIC: the pieces of a line follow the order of the bordereau along x, the lines
of one ouvrage are side by side (y), the ouvrages one after the other. The real layout of a plan
(levels, axes) is a later step: nothing here pretends to be the plan.
Axes: x along a line, y across, z up; m.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from hydra_etudes.m12_reservoir.scene.model import Callout, Part, Scene, Value, Vec
from hydra_etudes.trace import CalcStep, fmt_value

from .geometry import scene_bounds
from .index import StepIndex

VALVES = {"robinet_vanne", "robinet_flotteur", "reducteur_pression", "limiteur_debit", "compteur",
          "ventouse", "filtre", "clapet"}  # fmt: skip


def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s).strip("_") or "x"


def _txt(ix: StepIndex, sid: str, label: str) -> Value | None:
    if sid not in ix:
        return None
    s = ix.step(sid)
    if s.check is not None:
        verdict = "✓" if s.check.ok else "✗ à valider"
        return Value(label=label, text=f"{fmt_value(s.check.lhs, s.check.unit)} / "
                     f"{fmt_value(s.check.rhs, s.check.unit)} {s.check.unit} {verdict}", step=sid)  # fmt: skip
    return Value(label=label, text=f"{fmt_value(s.value, s.unit)} {s.unit}".strip(), step=sid,
                 value=float(s.value) if not isinstance(s.value, str) else None, unit=s.unit)  # fmt: skip


def _cyl(pid: str, label: str, group: str, a: Vec, b: Vec, r: float, material: str, **kw: Any) -> Part:
    return Part(id=pid, label=label, group=group, shape="cylinder", start=a, end=b, radius=r,
                material=material, **kw)  # fmt: skip


def build_equipment_scene(
    nomenclature: Any,
    results: Sequence[Any],
    steps: Iterable[CalcStep],
    *,
    title: str,
    avis: Sequence[Any] = (),
    cartouche: Sequence[tuple[str, str]] = (),
    cfg: Mapping[str, Any],
) -> Scene | None:
    """Scene of every equipped line of the bordereau; None when no piece has a drawn size."""
    from . import named_steps, step_json

    ix = StepIndex(steps)
    d, kinds = cfg["dessin"], cfg["kinds"]
    groups = set(Part.model_fields["group"].annotation.__args__)  # type: ignore[union-attr]
    avis_by_line: dict[str, list[Any]] = {}
    for a in avis:
        avis_by_line.setdefault(a.id.rsplit(".", 1)[0], []).append(a)
    parts: list[Part] = []
    callouts: list[Callout] = []
    cols = int(d.get("colonnes", 3))
    x0 = y0 = 0.0  # origin of the current series block
    row_depth = 0.0
    col = 0
    for r in results:
        o = r.ouvrage
        base = _safe(o.id)
        drawn_any = False
        y = y0
        block_len = 0.0
        series_first = None
        series_avis: list[Any] = []
        for ln in o.lignes:
            tag = f"EQP.{base}.{_safe(ln.id)}"
            group = ln.role if ln.role in groups else "equipment"
            x, first = x0, None
            for i, p in enumerate(ln.pieces):
                gid = f"{tag}.G{i}"
                if gid not in ix:
                    continue
                g = ix.step(gid)
                L = float(g.value)
                dn = p.dn_mm or p.de_mm
                rad = dn / 2000
                Db = None
                if "D bride" in g.note:
                    Db = float(g.note.split("D bride ")[1].split(" ")[0]) / 1000
                mat = d["materiau"].get(p.kind, "fitting")
                pid = f"{base}-{_safe(ln.id)}-{i}"
                label = f"{kinds[p.kind]['label']} {'DN' if p.dn_mm else 'DE'} {dn} – art. {p.article}"
                vals = [Value(label="Article", text=p.article), Value(label="Désignation", text=p.designation[:160]),
                        Value(label="Quantité", text=f"{p.quantite:g} {p.unite}" + (f" × {ln.nombre:g} ouvrages" if ln.nombre != 1 else ""))]  # fmt: skip
                if p.pu_ht is not None:
                    vals.append(Value(label="PU HT", text=f"{p.pu_ht:,.3f} DT".replace(",", " ")))
                if p.pt_ht is not None:
                    vals.append(Value(label="PT HT", text=f"{p.pt_ht:,.3f} DT".replace(",", " ")))
                for sid, lab in ((f"{tag}.V_DN{p.dn_mm}", "Vitesse"), (f"{tag}.check_V_DN{p.dn_mm}", "Vitesse max"),
                                 (f"{tag}.dH_{_safe(p.article)}_{i}", "Perte singulière"),
                                 (f"{tag}.F_{_safe(p.article)}_{i}", "Poussée (butée)"),
                                 (f"{tag}.joints_DN{p.dn_mm}", "Joints de la ligne"),
                                 (f"{tag}.boulons_DN{p.dn_mm}", "Boulons de la ligne")):  # fmt: skip
                    v = _txt(ix, sid, lab)
                    if v:
                        vals.append(v)
                for a in avis_by_line.get(tag, []):
                    vals.append(Value(label=f"Avis – {a.sujet}", text=a.statut_label + (f" : {a.motif}" if a.motif else ""), step=a.id))
                a0: Vec = (x, y, 0.0)
                a1: Vec = (x + L, y, 0.0)
                common = dict(sources=[gid], checks=[tag + "."], values=vals,
                              note="Position schématique (ordre du bordereau), pas celle du plan.")  # fmt: skip
                if p.kind == "coude" and p.angle_deg:
                    t = math.radians(p.angle_deg)
                    mid: Vec = (x + L / 2, y, 0.0)
                    tip: Vec = (mid[0] + L / 2 * math.cos(t), y, L / 2 * math.sin(t))
                    parts.append(_cyl(pid, label, group, a0, mid, rad, mat, **common))
                    parts.append(_cyl(pid + "-b", label + " (sortie)", group, mid, tip, rad, mat, sources=[gid]))
                elif p.kind == "te":
                    parts.append(_cyl(pid, label, group, a0, a1, rad, mat, **common))
                    r2 = (p.dn2_mm or dn) / 2000
                    m: Vec = (x + L / 2, y, 0.0)
                    parts.append(_cyl(pid + "-b", label + " (dérivation)", group, m, (m[0], m[1], L / 2 + rad), r2, mat,
                                      sources=[gid]))  # fmt: skip
                elif p.kind == "cone" and p.dn2_mm:
                    parts.append(_cyl(pid, label, group, a0, a1, (p.dn_mm + p.dn2_mm) / 4000, mat, **common))
                elif p.kind in VALVES:
                    body = max(rad * 1.35, (Db or 0) * 0.42)
                    parts.append(_cyl(pid, label, group, a0, a1, body, mat, **common))
                    if p.kind == "robinet_vanne":
                        top: Vec = (x + L / 2, y, body + 2.2 * dn / 1000)
                        parts.append(_cyl(pid + "-tige", label + " (tige)", group, (x + L / 2, y, body), top,
                                          max(0.012, dn / 12000), "steel_light", sources=[gid]))  # fmt: skip
                        parts.append(Part(id=pid + "-volant", label=label + " (volant)", group=group, shape="tube",
                                          start=top, end=(top[0], top[1], top[2] + 0.02), radius=max(0.08, dn / 1000),
                                          inner_radius=max(0.06, dn / 1000 - 0.02), material="valve", sources=[gid]))  # fmt: skip
                else:
                    parts.append(_cyl(pid, label, group, a0, a1, rad, mat, **common))
                if Db:
                    e = float(d["bride_e_m"])
                    ends = [x, x + L - e] if p.brides >= 2 else [x]
                    for k, xe in enumerate(ends):
                        parts.append(Part(id=f"{pid}-bride{k}", label=label + " (bride)", group=group, shape="tube",
                                          start=(xe, y, 0.0), end=(xe + e, y, 0.0), radius=Db / 2,
                                          inner_radius=rad, material="steel_light", sources=[gid]))  # fmt: skip
                first = first or pid
                x += L + float(d["gap_m"])
                drawn_any = True
            if first is not None:
                series_first = series_first or first
                series_avis += avis_by_line.get(tag, [])
                block_len = max(block_len, x - x0)
                y += float(d["espace_lignes_m"])
        if drawn_any:
            n_av = sum(1 for a in series_avis if a.statut == "a_valider")
            callouts.append(Callout(n=len(callouts) + 1, part=series_first, at=(x0, y0, 0.6),
                                    title=f"Série {o.serie} – {o.nom[:45]}",
                                    lines=[f"{n_av} avis à valider"] if n_av else []))  # fmt: skip
            row_depth = max(row_depth, y - y0)
            col += 1
            if col >= cols:
                col, x0, y0, row_depth = 0, 0.0, y0 + row_depth + float(d["espace_ouvrages_m"]), 0.0
            else:
                x0 += block_len + float(d["espace_ouvrages_m"])
    if not parts:
        return None
    scene = Scene(title=title, kind="equipement", bounds=scene_bounds(parts), parts=parts, callouts=callouts,
                  cartouche=list(cartouche),
                  gauges=[Value(label="Avis à valider", text=str(sum(1 for a in avis if a.statut == "a_valider"))),
                          Value(label="Pièces dessinées", text=str(sum(1 for p in parts if p.values)))])  # fmt: skip
    scene.steps = {k: step_json(ix.step(k)) for k in named_steps(scene, ix)}
    return scene
