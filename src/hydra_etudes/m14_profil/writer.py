"""<name>.csv + <name>.meta.json exactly like `import-pl` (same columns, same meta keys), plus
`reading_report` (spec_M14 §2 step 7). M10 reads these files without change."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m10_reseau.profile import ProfileError, parse_profile
from hydra_etudes.m14_profil.model import REPAIRED, REVIEW, ReadPoint, ReadProfile

GENERATOR = "hydra_etudes profil"


def _note(p: ReadPoint) -> list[str]:
    notes = list(p.notes)
    for f, c in p.cells().items():
        if c.status == REPAIRED and f != "partial":
            notes.append(f"{f} déduit : {c.note}")
        elif c.status == REVIEW and f != "partial":
            notes.append(f"{f} à vérifier : {c.note}")
    return notes


def to_import_result(prof: ReadProfile, source: str | None = None) -> pi.ImportResult:
    """ImportResult (csv text + meta) of a read profile; same keys as pdf_import._result."""
    cfg = load_config("network_criteria")
    crit = cfg["pdf_import"]
    complete = [p for p in prof.points
                if all(getattr(p, f).value is not None for f in ("number", "pk", "tn", "projet", "depth"))]  # fmt: skip
    dropped = [f"{p.name} : valeur illisible, point laissé de côté" for p in prof.points
               if p not in complete]  # fmt: skip
    pts = [
        pi.Point(x=0.0, page=0, number=int(p.number.value), pk=p.pk.value, tn=p.tn.value,
                 projet=p.projet.value, depth=p.depth.value, notes=_note(p))
        for p in complete
    ]  # fmt: skip
    report = prof.reading_report
    flags = list(prof.flags) + dropped
    t = prof.title
    status = prof.status or (pi.TO_CHECK if flags or report[REVIEW] else pi.OK)
    text: str | None = None
    if not prof.status:
        if len(pts) < crit["min_points"] or len(pts) < crit["min_read_ratio"] * len(prof.points):
            status = pi.REJECTED
        else:
            text = pi.to_csv(pts)
            try:
                parse_profile(text, cfg["profile"])
            except ProfileError as exc:
                status, text = pi.REJECTED, None
                flags += exc.errors
    pk = [p.pk for p in pts]
    ex = prof.extra
    meta: dict[str, Any] = {
        "generator": GENERATOR,
        "disclaimer": pi.DISCLAIMER,
        "source_pdf": source or prof.source,
        "status": status,
        "flags": flags,
        "title": t.raw or ex.get("title", ""),
        "usage": t.usage or ex.get("usage", ""),
        "kind": t.usage or ex.get("kind", ""),
        "layout": ex.get("layout", prof.reader),
        "plan": ex.get("plan", f"PL {t.pl}" if t.pl else ""),
        "from": ex.get("from", "") or t.from_point,
        "to": ex.get("to", "") or t.to_point,
        "DE_mm": t.DE_mm,
        "PN_bar": t.PN_bar,
        "pipes": [{"DE_mm": t.DE_mm, "PN_bar": t.PN_bar, "pages": [s.page for s in prof.sheets]}]
        if t.DE_mm is not None else [],
        "sheets": len(prof.sheets) or 1,
        "sheets_announced": next((s.total for s in prof.sheets if s.total), None),
        "pages": [s.page for s in prof.sheets],
        "length_m": round(pk[-1] - pk[0], 2) if pk else None,
        "points_printed": len(prof.points),
        "counts": {"points": len(pts), "dropped": len(dropped)},
        "dropped": dropped,
        "equipment": prof.equipment,
        "structures": ex.get("structures", []),
        "reading_report": report,
        "type": t.type,
    }  # fmt: skip
    if "slope_rule_pct" in ex:
        meta["slope_rule_pct"] = ex["slope_rule_pct"]
    return pi.ImportResult(source or prof.source, prof.name, status, meta, text)


def write_profiles(
    profiles: list[ReadProfile], out: str | Path, source: str | None = None
) -> list[pi.ImportResult]:
    """Write every profile in `out` (a name already taken gets -2, -3...). Nothing is deleted."""
    results = [to_import_result(p, source) for p in profiles]
    pi.write_results(results, out, lambda m: False)
    return results
