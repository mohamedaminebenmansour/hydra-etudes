"""Every profile of a folder: outputs/reseau-<name>/ for each, and one synthesis (xlsx and JSON).

`run_batch` calls `outputs.run_outputs` for each CSV and reads its results: nothing is calculated
twice here. A profile that stops on an error gets a row with this error and the batch goes on. A
check that is not satisfied is a result, not an error. Labels: config/network_outputs.yaml batch.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import scenarios
from hydra_etudes.m10_reseau.bundle import NetworkBundle, failures, import_flags, verdict
from hydra_etudes.m10_reseau.equipment import KINDS, Kind
from hydra_etudes.m10_reseau.outputs import check_writable, folder_name, run_outputs
from hydra_etudes.m10_reseau.profile import ProfileError
from hydra_etudes.m10_reseau.scenarios import Sourced
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT

Interval = tuple[float, float, float]  # partial distance, ground level at its two ends


class EquipmentCount(BaseModel):
    """None = not available: no equipment of this type was read on the drawing."""

    n_real: int | None  # None: no reading of the drawing; 0: read, none printed
    n_proposed: int
    n_matched: int | None = None
    recall: float | None = None
    precision: float | None = None
    n_extras: int | None = None  # proposals to review


class Duplicate(BaseModel):
    name: str
    kind: Literal["ground", "route"]
    common_m: float  # length with the same ground survey
    text: str


class BatchData(BaseModel):
    """Results of one profile; worst values when there are several flow scenarios."""

    length_m: float
    n_points: int
    z_min_m: float  # pipe level of the drawing
    z_max_m: float
    inputs: dict[str, Sourced]  # DE_mm, PN_bar, Q_l_s, H0_m_ngt...
    H0_required_m: float
    P_stat_max_bar: float
    P_dyn_min_m: float
    T_closure_s: float
    T_closure_demo: bool
    P_max_bar: float  # water hammer, pipe of the study
    P_max_ratio: float  # P_max / PN
    P_min_m: float
    T_min_s: float | None  # shortest closure; 0 = no minimum; None = none is enough
    checks: dict[str, bool]  # key of batch.checks -> every check of this kind is satisfied
    n_checks: int
    failed: list[str]  # step ids
    failures: list[str]  # French sentences
    n_flat: int
    n_cover_low: int
    n_cover_high: int
    equipment: dict[Kind, EquipmentCount]


class BatchRow(BaseModel):
    name: str  # CSV file name without .csv
    state: Literal["done", "error", "unread"]
    summary: str  # verdict, or the error
    errors: list[str] = []
    folder: str | None = None
    plan: str = ""
    title: str = ""
    start: str = ""
    end: str = ""
    source_pdf: str = ""
    import_status: str = ""
    flags: list[str] = []  # reservations on the profile
    data: BatchData | None = None  # None unless state == "done"
    duplicates: list[Duplicate] = []
    group: str | None = None
    length_unique_m: float | None = None  # without the stretches of a previous row
    length_group_m: float | None = None  # 0 if a longer profile of the group is counted
    runtime_s: float = 0.0


class BatchResult(BaseModel):
    date: str
    rows: list[BatchRow]
    files: dict[str, Path]
    runtime_s: float

    def count(self, state: str) -> int:
        return sum(r.state == state for r in self.rows)

    @property
    def failed_checks(self) -> dict[str, list[str]]:
        """Key of batch.checks -> names of the profiles where it is not satisfied."""
        keys = [c["key"] for c in load_config("network_outputs")["batch"]["checks"]]
        return {
            k: [r.name for r in self.rows if r.data and r.data.checks.get(k) is False] for k in keys
        }

    @property
    def pairs(self) -> list[tuple[BatchRow, Duplicate]]:
        """Each pair of likely duplicates once."""
        order = {r.name: i for i, r in enumerate(self.rows)}
        return [(r, d) for r in self.rows for d in r.duplicates if order[r.name] < order[d.name]]


# --------------------------------------------------------------------------- #
# One row
# --------------------------------------------------------------------------- #


def _equipment(b: NetworkBundle, kind: Kind) -> EquipmentCount:
    eq = b.study.equipment
    n = sum(p.type == kind for p in eq.proposals)
    if eq.comparison is None:
        return EquipmentCount(n_real=None, n_proposed=n)
    s = getattr(eq.comparison, kind)
    if not s.n_real:  # nothing to compare: neither 0 % nor 100 %
        return EquipmentCount(n_real=0, n_proposed=n)
    return EquipmentCount(
        n_real=s.n_real, n_proposed=n, n_matched=s.n_matched, recall=s.recall,
        precision=s.precision, n_extras=n - s.n_matched,
    )  # fmt: skip


def check_key(step_id: str, checks: Sequence[Mapping[str, str]]) -> str:
    return next(c["key"] for c in checks if re.search(c["pattern"], step_id))


def extract(b: NetworkBundle) -> BatchData:
    st, checks = b.study, b.trace.checks()
    own = [next(c for c in w.classes if c.adopted) for w in st.water_hammer]
    closures = [w.T_min_s for w in st.water_hammer]
    given = st.resolved.values.get("T_ferm_s")
    verdicts: dict[str, bool] = {}
    for s in checks:
        key = check_key(s.id, b.cfg["batch"]["checks"])
        verdicts[key] = verdicts.get(key, True) and bool(s.check and s.check.ok)
    return BatchData(
        length_m=st.geometry.total_length_m, n_points=st.geometry.n_points,
        z_min_m=st.geometry.z_projet_min_m, z_max_m=st.geometry.z_projet_max_m,
        inputs=st.resolved.values,
        H0_required_m=max(r.H0_required_m for r in st.results),
        P_stat_max_bar=max(r.P_stat_max_bar for r in st.results),
        P_dyn_min_m=min(r.P_dyn_min_m for r in st.results),
        T_closure_s=st.water_hammer[0].closure_time_s,  # the same in every scenario
        T_closure_demo=given is None or given.to_confirm,
        P_max_bar=max(c.P_max_bar for c in own), P_max_ratio=max(c.ratio_PN for c in own),
        P_min_m=min(c.P_min_m for c in own),
        T_min_s=None if None in closures else max(t for t in closures if t is not None),
        checks=verdicts, n_checks=len(checks), failed=[s.id for s in b.failed],
        failures=failures(b),
        n_flat=sum(k.too_flat for k in st.slopes.blocks),
        n_cover_low=len(st.slopes.cover_low_points), n_cover_high=len(st.slopes.cover_high_points),
        equipment={k: _equipment(b, k) for k in KINDS},
    )  # fmt: skip


def error_texts(exc: Exception) -> list[str]:
    if isinstance(exc, ProfileError):
        return exc.errors
    from hydra_etudes.ui_data import run_error  # same sentences as the apps

    return run_error(exc)[1]


def _names(meta: Mapping[str, Any] | None) -> dict[str, str]:
    """What the import says of a profile, for the rows without result too."""
    m = meta or {}
    keys = {"plan": "plan", "title": "title", "start": "from", "end": "to",
            "source_pdf": "source_pdf", "import_status": "status"}  # fmt: skip
    return {k: str(m.get(v) or "") for k, v in keys.items()}


def _safe_meta(path: Path) -> dict[str, Any] | None:
    try:
        meta = scenarios.load_meta(path)
    except (OSError, ValueError):  # the run reports it
        return None
    return meta if isinstance(meta, dict) else None


# --------------------------------------------------------------------------- #
# Likely duplicates
# --------------------------------------------------------------------------- #


def intervals(points: Sequence[tuple[float, float]]) -> list[Interval]:
    """(PK, ground level) of the survey -> intervals, at the printed centimetre."""
    return [(round(b[0] - a[0], 2), round(a[1], 2), round(b[1], 2))
            for a, b in zip(points, points[1:], strict=False)]  # fmt: skip


def common(a: Sequence[Interval], b: Sequence[Interval], min_run: int) -> set[int]:
    """Indexes of the intervals of `a` that belong to a run of `min_run` or more consecutive
    intervals found in `b` too, read in one direction or in the other."""
    found: set[int] = set()
    for other in (list(b), [(d, z2, z1) for d, z1, z2 in reversed(b)]):
        where: dict[Interval, list[int]] = {}
        for j, s in enumerate(other):
            where.setdefault(s, []).append(j)
        for i, s in enumerate(a):
            for j in where.get(s, ()):
                if i and j and a[i - 1] == other[j - 1]:
                    continue  # inside a run already measured
                k = 0
                while i + k < len(a) and j + k < len(other) and a[i + k] == other[j + k]:
                    k += 1
                if k >= min_run:
                    found.update(range(i, i + k))
    return found


def same_route(a: BatchRow, b: BatchRow) -> bool:
    """Same plan name and same start or same end, in two different PDFs."""

    def same(x: str, y: str) -> bool:
        kx, ky = (re.sub(r"[\s_-]+", "", t).casefold() for t in (x, y))
        return bool(kx) and kx == ky

    return (
        bool(a.source_pdf and b.source_pdf) and a.source_pdf != b.source_pdf
        and same(a.plan, b.plan) and (same(a.start, b.start) or same(a.end, b.end))
    )  # fmt: skip


def mark_duplicates(
    rows: Sequence[BatchRow], surveys: Mapping[str, Sequence[Interval]], cfg: Mapping[str, Any]
) -> None:
    """Fill duplicates, group and the two lengths of the totals. Nothing is removed."""
    done = [r for r in rows if r.data]
    counted: dict[str, set[int]] = {r.name: set() for r in done}  # already on a previous row
    group = {r.name: r.name for r in done}
    for a, b in combinations(done, 2):
        in_b = common(surveys[b.name], surveys[a.name], cfg["min_intervals"])
        length = sum(surveys[b.name][i][0] for i in in_b)
        kind: Literal["ground", "route"]
        if length >= cfg["min_length_m"]:
            kind = "ground"
            counted[b.name] |= in_b
        elif same_route(a, b):
            kind = "route"
        else:
            continue
        text = cfg["kinds"][kind].format(common=length)
        for r, other in ((a, b), (b, a)):
            r.duplicates.append(Duplicate(name=other.name, kind=kind, common_m=length, text=text))
        old, new = group[b.name], group[a.name]
        group = {n: new if g == old else g for n, g in group.items()}
    numbers: dict[str, str] = {}
    for r in done:
        assert r.data is not None
        members = [m for m in done if group[m.name] == group[r.name]]
        longest = max(members, key=lambda m: m.data.length_m if m.data else 0.0)
        r.length_unique_m = r.data.length_m - sum(surveys[r.name][i][0] for i in counted[r.name])
        r.length_group_m = r.data.length_m if r is longest else 0.0
        if len(members) > 1:
            r.group = numbers.setdefault(group[r.name], cfg["group"].format(n=len(numbers) + 1))


# --------------------------------------------------------------------------- #
# Table
# --------------------------------------------------------------------------- #


def cells(r: BatchRow, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Key of batch.columns -> value shown (None = empty cell). Same table in Excel and in JSON."""
    na = cfg["not_available"]
    out: dict[str, Any] = {
        "name": r.name, "plan": r.plan, "start": r.start, "end": r.end,
        "state": cfg["states"][r.state], "summary": r.summary,
        "import_status": r.import_status or na, "flags": " ; ".join(r.flags), "group": r.group,
        "duplicates": " ; ".join(f"{d.name} ({d.text})" for d in r.duplicates),
        "length_unique_m": r.length_unique_m, "length_group_m": r.length_group_m,
        "runtime_s": r.runtime_s, "folder": r.folder,
    }  # fmt: skip
    d = r.data
    if d is None:
        return {key: out.get(key) for key, *_ in cfg["columns"]}

    def ok(*keys: str) -> str:
        found = [d.checks[k] for k in keys if k in d.checks]
        return na if not found else cfg["ok"] if all(found) else cfg["ko"]

    direct = ("length_m", "z_min_m", "z_max_m", "H0_required_m", "P_stat_max_bar", "P_dyn_min_m",
              "T_closure_s", "P_max_bar", "P_max_ratio", "P_min_m", "n_flat", "n_cover_low",
              "n_cover_high")  # fmt: skip
    DE, PN, Q, H0 = (d.inputs[k] for k in ("DE_mm", "PN_bar", "Q_l_s", "H0_m_ngt"))
    out |= {k: getattr(d, k) for k in direct} | {
        "DE_mm": DE.value, "PN_bar": PN.value, "Q_l_s": Q.value, "H0_m": H0.value,
        "pipe_origin": DE.text if DE.text == PN.text else f"DE : {DE.text} ; PN : {PN.text}",
        "Q_origin": Q.text, "H0_origin": H0.text,
        "PN_ok": ok("PN"), "P_dyn_ok": ok("P_air", "P_service"), "velocity_ok": ok("velocity"),
        "surge_ok": ok("surge"), "cavitation_ok": ok("cavitation"),
        "T_min_s": cfg["no_closure_time"] if d.T_min_s is None else d.T_min_s,
    }  # fmt: skip
    for kind, e in d.equipment.items():
        out[f"{kind}_real"] = na if e.n_real is None else e.n_real or cfg["none_read"]
        out[f"{kind}_proposed"] = e.n_proposed
        for key, v in (("recall", e.recall), ("precision", e.precision), ("extras", e.n_extras)):
            out[f"{kind}_{key}"] = na if v is None else v
    return {key: out[key] for key, *_ in cfg["columns"]}


def synthesis(res: BatchResult, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Content of reseau-synthese.json: `columns` + `rows[].cells` = the table of the workbook,
    `rows[]` = the same results with their raw values (null = not available)."""
    b = cfg["batch"]
    tables = [cells(r, b) for r in res.rows]
    failed = res.failed_checks
    return {
        "notice": f"{cfg['notice']} / {cfg['notice_en']}", "date": res.date,
        "counts": {"profiles": res.count("done") + res.count("error"), "done": res.count("done"),
                   "errors": res.count("error"), "unread": res.count("unread")},
        "totals": {k: sum(t[k] or 0.0 for t in tables) for k in b["totals"]},
        "runtime_s": res.runtime_s,
        "checks": [{"key": c["key"], "label": c["label"],
                    "n_profiles": sum(c["key"] in r.data.checks for r in res.rows if r.data),
                    "failed": failed[c["key"]]} for c in b["checks"]],
        "duplicates": [{"group": r.group, "a": r.name, "b": d.name, "kind": d.kind,
                        "common_m": d.common_m, "text": d.text} for r, d in res.pairs],
        "columns": [{"key": k, "label": label, "format": f} for k, label, _, f in b["columns"]],
        "rows": [{**r.model_dump(mode="json"), "cells": t}
                 for r, t in zip(res.rows, tables, strict=True)],
        "notes": [{"title": t, "text": x} for t, x in b["notes"]],
    }  # fmt: skip


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def _run_one(path: Path, out_root: Path, date: str) -> tuple[BatchRow, list[Interval]]:
    out = run_outputs(path, out_root, date=date)
    b = out.bundle
    names = _names(b.meta) | vars(b.labels)  # labels: plan, title, start, end as on the drawing
    row = BatchRow(
        name=path.stem, state="done", summary=verdict(b), folder=out.folder.name, **names,
        flags=import_flags(b), data=extract(b), runtime_s=out.runtime_s,
    )  # fmt: skip
    return row, intervals([(p.pk_m, p.tn_m) for p in b.study.profile.points])


def list_profiles(folder: str | Path) -> list[Path]:
    return sorted(Path(folder).glob("*.csv"))


def run_batch(
    folder: str | Path,
    out_root: str | Path = DEFAULT_OUT_ROOT,
    *,
    date: str | None = None,
    on_row: Callable[[BatchRow], None] | None = None,
) -> BatchResult:
    """Study of every <folder>/*.csv, then reseau-synthese.xlsx and .json in out_root.

    on_row is called after each profile. Raises PermissionError if the synthesis is open in
    another program (checked before the first profile); an error of a profile stops nothing.
    """
    from hydra_etudes.m10_reseau import batch_xlsx

    t0 = time.perf_counter()
    cfg, root = load_config("network_outputs"), Path(out_root)
    date = date or _dt.date.today().isoformat()
    bcfg = cfg["batch"]
    files = {kind: root / name for kind, name in bcfg["files"].items()}
    check_writable(files)
    rows: list[BatchRow] = []
    surveys: dict[str, list[Interval]] = {}
    used: dict[str, str] = {}  # output folder -> profile

    def add(row: BatchRow) -> None:
        rows.append(row)
        if on_row:
            on_row(row)

    for path in list_profiles(folder):
        t1, target = time.perf_counter(), folder_name(path.stem, cfg)
        row = None
        if target in used:
            errors = [bcfg["same_folder"].format(name=used[target], folder=target)]
        else:
            used[target] = path.stem
            try:
                row, surveys[path.stem] = _run_one(path, root, date)
            except Exception as exc:  # one profile never stops the batch
                errors = error_texts(exc)
                if (root / target).is_dir():
                    errors = [*errors, bcfg["stale"].format(folder=target)]
        add(row or BatchRow(
            name=path.stem, state="error", errors=errors, summary=" ; ".join(errors),
            **_names(_safe_meta(path)), runtime_s=time.perf_counter() - t1,
        ))  # fmt: skip
    # drawings without profile (scanned PDF): shown, so that no pipe is forgotten
    for meta_path in sorted(Path(folder).glob("*.meta.json")):
        csv_path = meta_path.with_name(meta_path.name.removesuffix(".meta.json") + ".csv")
        if not csv_path.exists():
            names = _names(_safe_meta(csv_path))
            add(BatchRow(
                name=csv_path.stem, state="unread", **names, summary=bcfg["unread"].format(
                    pdf=names["source_pdf"] or csv_path.stem,
                    status=names["import_status"] or bcfg["not_available"]),
            ))  # fmt: skip

    mark_duplicates(rows, surveys, bcfg["duplicates"])
    res = BatchResult(date=date, rows=rows, files=files, runtime_s=time.perf_counter() - t0)
    data = synthesis(res, cfg)
    root.mkdir(parents=True, exist_ok=True)
    # JSON first: the workbook may have been opened in Excel during the run
    files["results"].write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    batch_xlsx.write_xlsx(data, cfg, files["workbook"])
    return res
