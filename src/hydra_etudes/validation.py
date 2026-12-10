"""Validator: compares the engine against tests/reference/ref_*.yaml.

Reference file layouts supported:
  A) top-level `module` + `cases: [{name, inputs, expected}]`        (ref_01)
  B) top-level `module` + `inputs` + `expected`                       (ref_04)
  C) named blocks `<block>: {module, inputs, expected}`               (ref_02, ref_03)
     (top-level dicts without module, e.g. geometry_info, are context only). A block with a
     module but no `expected` is translated by `block_reader(module)` of the registry
     (ref_05 slope blocks and equipment); without reader it is an error, never ignored.

A top-level `data_file` (path from the repo root) is given to every adapter of the file as
inputs["data_file"]. If that file is absent (private client data, never on GitHub) the whole
reference is SKIPPED: shown in the summary, no item, never a failure.

Expected entry: {value, tol}, {value, tol_abs}, {max} or {min}, optional status (default "exact")
and note. tol is relative, tol_abs absolute (same unit as the value); tol_abs given = it is used.
{source: "<file> <column>", tol}: values in a data file, expanded into one item per row by the
registry's `source_reader(module)` (ref_07); not expanded = GREY, never compared with None.
Results: GREEN / RED (exact, approx), ORANGE (inconsistent), INFO (info),
GREY = NOT IMPLEMENTED (no adapter, adapter raises NotImplementedError, or key
not returned). Only an `exact` RED item is a failure.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from hydra_etudes.validation_registry import Adapter, block_reader, get_adapter, source_reader

ROOT = Path(__file__).resolve().parents[2]
REFERENCE_DIR = ROOT / "tests" / "reference"
OUTPUT_DIR = ROOT / "outputs" / "validation"

GREEN, RED, ORANGE, GREY, INFO = "GREEN", "RED", "ORANGE", "GREY", "INFO"
LABEL = {GREEN: "OK", RED: "FAIL", ORANGE: "INCONSISTENT", GREY: "NOT IMPLEMENTED", INFO: "INFO"}
# "shape" (ref_10): value format fixed, number not pinned; shown like "info"
STATUSES = ("exact", "approx", "inconsistent", "info", "shape")
SKIPPED = "SKIPPED – données privées absentes"
_EPS = 1e-12


@dataclass
class Block:
    ref_id: str
    name: str
    module: str
    inputs: dict[str, Any]
    expected: dict[str, Any]


@dataclass
class Item:
    ref_id: str
    block: str
    module: str
    key: str
    status: str
    expected: Any = None
    max: float | None = None
    tol: float | None = None
    computed: Any = None
    diff_pct: float | None = None
    result: str = GREY
    note: str = ""
    min: float | None = None
    tol_abs: float | None = None


@dataclass
class Summary:
    ref_id: str
    source: str
    counts: dict[str, int] = field(default_factory=dict)
    testable: int = 0  # exact + approx items (grey included)
    pct_green: float = 0.0
    exact_red: int = 0
    skipped: str = ""  # reason, if the reference was not run


@dataclass
class Report:
    summaries: list[Summary]
    items: list[Item]

    @property
    def exact_red(self) -> list[Item]:
        return [i for i in self.items if i.status == "exact" and i.result == RED]

    @property
    def ok(self) -> bool:
        return not self.exact_red

    def summary(self, ref_id: str) -> Summary:
        return next(s for s in self.summaries if s.ref_id == ref_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "summaries": [asdict(s) for s in self.summaries],
            "items": [asdict(i) for i in self.items],
        }


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def _is_block(v: Any) -> bool:
    return isinstance(v, dict) and "module" in v and "expected" in v


def _expand_sources(module: str, expected: dict[str, Any], inputs: dict[str, Any]) -> dict:
    """Entries `{source: ...}` without value -> one entry per row of the data file (registry)."""
    reader = source_reader(module)
    out: dict[str, Any] = {}
    for key, raw in expected.items():
        if reader is not None and isinstance(raw, dict) and "source" in raw and "value" not in raw:
            out |= reader(key, raw, inputs)
        else:
            out[key] = raw
    return out


def _read_block(ref_id: str, name: str, v: dict[str, Any]) -> Block:
    """Named block of layout C, with `expected` or with a reader of its own layout."""
    if "expected" in v:
        inputs = dict(v.get("inputs") or {})
        expected = _expand_sources(v["module"], dict(v["expected"]), inputs)
        return Block(ref_id, name, v["module"], inputs, expected)
    reader = block_reader(v["module"])
    if reader is None:
        raise ValueError(f"{ref_id} / {name}: no `expected` and no reader for {v['module']!r}")
    return Block(ref_id, name, v["module"], *reader(v))


def data_file(path: Path) -> Path | None:
    """Absolute path of the data file used by a reference, if it declares one."""
    name = yaml.safe_load(path.read_text(encoding="utf-8")).get("data_file")
    return ROOT / name if name else None


def load_reference(path: Path) -> tuple[str, str, list[Block]]:
    """Return (ref_id, source, blocks) for one reference file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    ref_id = str(data.get("id", path.stem))
    source = str(data.get("source", ""))
    blocks: list[Block] = []
    if "cases" in data:  # layout A
        for i, case in enumerate(data["cases"]):
            blocks.append(
                Block(
                    ref_id,
                    str(case.get("name", f"case {i + 1}")),
                    case.get("module", data["module"]),
                    dict(case.get("inputs") or {}),
                    dict(case["expected"]),
                )
            )
    elif _is_block(data):  # layout B
        blocks.append(
            Block(ref_id, "main", data["module"], dict(data.get("inputs") or {}), data["expected"])
        )
    else:  # layout C
        for name, v in data.items():
            if isinstance(v, dict) and "module" in v:
                blocks.append(_read_block(ref_id, name, v))
    needed = data_file(path)
    if needed is not None:
        for b in blocks:
            b.inputs["data_file"] = str(needed)
    return ref_id, source, blocks


def reference_files(ref_dir: Path = REFERENCE_DIR) -> list[Path]:
    return sorted(ref_dir.glob("ref_*.yaml"))


# --------------------------------------------------------------------------- #
# Comparison
# --------------------------------------------------------------------------- #


def _spec(raw: Any) -> dict[str, Any]:
    spec = dict(raw) if isinstance(raw, dict) else {"value": raw}
    status = spec.get("status", "exact")
    if status not in STATUSES:
        raise ValueError(f"Unknown status {status!r} (expected one of {STATUSES})")
    spec["status"] = status
    return spec


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def compare(item: Item, computed: Any) -> Item:
    """Fill computed / diff_pct / result of `item` (item.status already set)."""
    item.computed = computed
    if _is_number(computed) and _is_number(item.expected) and item.expected != 0:
        item.diff_pct = (computed - item.expected) / abs(item.expected) * 100.0
    if item.status in ("info", "shape"):
        item.result = INFO
        return item
    if item.status == "inconsistent":
        item.result = ORANGE
        return item
    # exact / approx
    if item.max is not None:
        ok = _is_number(computed) and computed <= item.max + _EPS
    elif item.min is not None:
        ok = _is_number(computed) and computed >= item.min - _EPS
    elif _is_number(item.expected) and _is_number(computed):
        if not math.isfinite(computed):
            ok = False
        elif item.tol_abs is not None:
            ok = abs(computed - item.expected) <= item.tol_abs + _EPS
        else:
            tol = item.tol or 0.0
            ref = abs(item.expected) if item.expected != 0 else 1.0
            ok = abs(computed - item.expected) / ref <= tol + _EPS
    else:
        ok = computed == item.expected
    item.result = GREEN if ok else RED
    return item


def _is_unread_source(raw: Any) -> bool:
    return isinstance(raw, dict) and "source" in raw and "value" not in raw


def evaluate_block(block: Block, adapter: Adapter | None) -> list[Item]:
    items: list[Item] = []
    for key, raw in block.expected.items():
        spec = _spec(raw)
        items.append(
            Item(
                ref_id=block.ref_id,
                block=block.name,
                module=block.module,
                key=key,
                status=spec["status"],
                expected=spec.get("value"),
                max=spec.get("max"),
                min=spec.get("min"),
                tol=spec.get("tol"),
                tol_abs=spec.get("tol_abs"),
                note=str(spec.get("note", "")),
            )
        )
    # values in a data file that was not read: GREY, never compared with None
    unread = {k for k, raw in block.expected.items() if _is_unread_source(raw)}
    for it in items:
        if it.key in unread:
            it.note = "source not read" + (f" | {it.note}" if it.note else "")
    items_out, items = items, [it for it in items if it.key not in unread]
    if adapter is None or not items:
        return items_out  # all GREY
    try:
        computed = adapter(block.inputs)
    except NotImplementedError:
        return items_out
    except Exception as exc:  # adapter bug: shown in the report, never silent
        error_result = {"exact": RED, "approx": RED, "inconsistent": ORANGE, "info": INFO, "shape": INFO}
        for it in items:
            it.note = f"ADAPTER ERROR: {exc!r}" + (f" | {it.note}" if it.note else "")
            it.result = error_result[it.status]
        return items_out
    notes = computed.get("_notes", {})
    alternatives = computed.get("_alternatives", {})
    for it in items:
        if it.key in computed:
            compare(it, computed[it.key])
        else:
            it.note = "key not returned by adapter" + (f" | {it.note}" if it.note else "")
        extra = [notes[it.key]] if it.key in notes else []
        if it.key in alternatives:
            extra.append(_alternatives_note(alternatives[it.key], it.expected))
        if extra:
            it.note = " | ".join([*extra, it.note] if it.note else extra)
    return items_out


def _alternatives_note(alts: dict[str, Any], expected: Any) -> str:
    """'alternatives: a 488.7 (+3.75 %), b 452.4 (-3.95 %); closest to reference: a'."""
    parts = []
    for label, value in alts.items():
        diff = ""
        if _is_number(value) and _is_number(expected) and expected != 0:
            diff = f" ({(value - expected) / abs(expected) * 100:+.2f} %)"
        parts.append(f"{label} {_fmt(value)}{diff}")
    text = "alternatives: " + ", ".join(parts)
    if _is_number(expected) and all(_is_number(v) for v in alts.values()) and alts:
        best = min(alts, key=lambda k: abs(alts[k] - expected))
        text += f"; closest to reference: {best}"
    return text


def run(
    ref_dir: Path = REFERENCE_DIR,
    get: Callable[[str], Adapter | None] = get_adapter,
) -> Report:
    summaries: list[Summary] = []
    all_items: list[Item] = []
    for path in reference_files(ref_dir):
        ref_id, source, blocks = load_reference(path)
        needed = data_file(path)
        skipped = SKIPPED if needed is not None and not needed.is_file() else ""
        if skipped:
            blocks = []
        items = [it for b in blocks for it in evaluate_block(b, get(b.module))]
        counts = {
            r: sum(1 for i in items if i.result == r) for r in (GREEN, RED, ORANGE, GREY, INFO)
        }
        testable = sum(1 for i in items if i.status in ("exact", "approx"))
        green = sum(1 for i in items if i.status in ("exact", "approx") and i.result == GREEN)
        summaries.append(
            Summary(
                ref_id=ref_id,
                source=source,
                counts=counts,
                testable=testable,
                pct_green=100.0 * green / testable if testable else 0.0,
                exact_red=sum(1 for i in items if i.status == "exact" and i.result == RED),
                skipped=skipped,
            )
        )
        all_items.extend(items)
    return Report(summaries, all_items)


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #


def _fmt(x: Any) -> str:
    if x is None:
        return ""
    if _is_number(x):
        return f"{x:.6g}"
    return str(x)


def _expected_text(i: Item) -> str:
    if i.min is not None:
        return f"≥ {_fmt(i.min)}"
    return f"≤ {_fmt(i.max)}" if i.max is not None else _fmt(i.expected)


def _diff_text(i: Item) -> str:
    return "" if i.diff_pct is None else f"{i.diff_pct:+.2f}"


def _tol_text(i: Item) -> str:
    if i.tol_abs is not None:
        return f"± {i.tol_abs:g}"
    return "" if i.tol is None else f"{i.tol * 100:g} %"


def _computed_text(i: Item) -> str:
    return "—" if i.result == GREY else _fmt(i.computed)


COLUMNS = ("Reference", "Block", "Key", "Expected", "Computed", "Diff %", "Tol", "Status", "Note")


def _row(i: Item) -> list[str]:
    return [
        i.ref_id,
        i.block,
        i.key,
        _expected_text(i),
        _computed_text(i),
        _diff_text(i),
        _tol_text(i),
        f"{LABEL[i.result]} ({i.status})",
        i.note,
    ]


def to_markdown(report: Report) -> str:
    out = [
        "# Validation report",
        "",
        f"**Overall: {'PASS' if report.ok else 'FAIL'}** — "
        f"{len(report.exact_red)} exact item(s) RED.",
        "",
        "| Reference | % green | OK | FAIL | INCONSISTENT | NOT IMPL. | INFO |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in report.summaries:
        if s.skipped:
            out.append(f"| {s.ref_id} | {s.skipped} | | | | | |")
            continue
        c = s.counts
        out.append(
            f"| {s.ref_id} | {s.pct_green:.0f} % | {c[GREEN]} | {c[RED]} | {c[ORANGE]} "
            f"| {c[GREY]} | {c[INFO]} |"
        )
    out += [
        "",
        "% green = green / (exact + approx items, not-implemented included).",
        "",
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    for i in report.items:
        out.append("| " + " | ".join(c.replace("|", "\\|") for c in _row(i)) + " |")
    return "\n".join(out) + "\n"


_CSS = """
:root{--bg:#fff;--fg:#1f2328;--muted:#656d76;--line:#d0d7de;--card:#f6f8fa;
--green:#1a7f37;--green-bg:#dafbe1;--red:#cf222e;--red-bg:#ffebe9;--orange:#9a6700;
--orange-bg:#fff1cc;--grey:#656d76;--grey-bg:#eaeef2;--info:#0969da;--info-bg:#ddf4ff}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--muted:#8d96a0;
--line:#30363d;--card:#161b22;--green:#3fb950;--green-bg:#12261e;--red:#f85149;
--red-bg:#2d1214;--orange:#d29922;--orange-bg:#2b2111;--grey:#8d96a0;--grey-bg:#21262d;
--info:#58a6ff;--info-bg:#121d2f}}
*{box-sizing:border-box}body{margin:0;padding:32px;font:14px/1.5 system-ui,-apple-system,
"Segoe UI",sans-serif;background:var(--bg);color:var(--fg)}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);margin:0 0 24px}
.overall{display:inline-block;padding:4px 12px;border-radius:6px;font-weight:600}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;
margin:16px 0 28px}.card{background:var(--card);border:1px solid var(--line);
border-radius:8px;padding:14px}.card h2{font-size:13px;margin:0 0 2px;word-break:break-all}
.card .src{color:var(--muted);font-size:12px;margin-bottom:8px}
.pct{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.bar{height:6px;border-radius:3px;background:var(--grey-bg);overflow:hidden;margin:6px 0 8px}
.bar>div{height:100%;background:var(--green)}.counts{display:flex;flex-wrap:wrap;gap:6px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{position:sticky;top:0;background:var(--card);font-weight:600}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.b{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600;
white-space:nowrap}
.GREEN{color:var(--green);background:var(--green-bg)}.RED{color:var(--red);background:var(--red-bg)}
.ORANGE{color:var(--orange);background:var(--orange-bg)}.GREY{color:var(--grey);background:var(--grey-bg)}
.INFO{color:var(--info);background:var(--info-bg)}
tr.r-RED td{background:var(--red-bg)}.note{color:var(--muted);max-width:420px}
.foot{color:var(--muted);font-size:12px;margin-top:16px}
"""


def to_html(report: Report) -> str:
    e = html.escape
    overall = GREEN if report.ok else RED
    cards = []
    for s in report.summaries:
        if s.skipped:
            cards.append(
                f'<div class="card"><h2>{e(s.ref_id)}</h2><div class="src">{e(s.source)}</div>'
                f'<span class="b {GREY}">{e(s.skipped)}</span></div>'
            )
            continue
        c = s.counts
        badges = "".join(
            f'<span class="b {r}">{LABEL[r]} {c[r]}</span>'
            for r in (GREEN, RED, ORANGE, GREY, INFO)
            if c[r]
        )
        cards.append(
            f'<div class="card"><h2>{e(s.ref_id)}</h2><div class="src">{e(s.source)}</div>'
            f'<div class="pct">{s.pct_green:.0f} %</div>'
            f'<div class="bar"><div style="width:{s.pct_green:.1f}%"></div></div>'
            f'<div class="counts">{badges}</div></div>'
        )
    rows = []
    for i in report.items:
        r = _row(i)
        rows.append(
            f'<tr class="r-{i.result}"><td>{e(r[0])}</td><td>{e(r[1])}</td><td><code>{e(r[2])}'
            f'</code></td><td class="num">{e(r[3])}</td><td class="num">{e(r[4])}</td>'
            f'<td class="num">{e(r[5])}</td><td class="num">{e(r[6])}</td>'
            f'<td><span class="b {i.result}">{e(LABEL[i.result])}</span> '
            f'<small>{e(i.status)}</small></td><td class="note">{e(r[8])}</td></tr>'
        )
    head = "".join(f"<th>{c}</th>" for c in COLUMNS)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Validation report</title><style>{_CSS}</style></head><body>"
        "<h1>Validation report</h1>"
        '<p class="sub">Engine vs. tests/reference — hydra-etudes (prototype, not for '
        "construction)</p>"
        f'<span class="overall {overall}">{"PASS" if report.ok else "FAIL"} — '
        f"{len(report.exact_red)} exact item(s) red</span>"
        f'<div class="cards">{"".join(cards)}</div>'
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        '<p class="foot">% green = green / (exact + approx items, not-implemented included). '
        "Only exact RED items fail the validation; inconsistent items are shown orange with "
        "both values; info items are shown only.</p></body></html>"
    )


def write_outputs(report: Report, out_dir: Path = OUTPUT_DIR) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "md": out_dir / "VALIDATION_REPORT.md",
        "html": out_dir / "VALIDATION_REPORT.html",
        "json": out_dir / "validation.json",
    }
    paths["md"].write_text(to_markdown(report), encoding="utf-8")
    paths["html"].write_text(to_html(report), encoding="utf-8")
    paths["json"].write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return paths


def summary_text(report: Report) -> str:
    lines = []
    for s in report.summaries:
        if s.skipped:
            lines.append(f"{s.ref_id:32s} {s.skipped}")
            continue
        c = s.counts
        lines.append(
            f"{s.ref_id:32s} {s.pct_green:5.0f} % green | OK {c[GREEN]:3d}  FAIL {c[RED]:3d}  "
            f"INCONS {c[ORANGE]:3d}  NOT-IMPL {c[GREY]:3d}  INFO {c[INFO]:3d}"
        )
    lines.append(f"Overall: {'PASS' if report.ok else 'FAIL'} ({len(report.exact_red)} exact RED)")
    for i in report.exact_red:
        lines.append(
            f"  RED {i.ref_id} / {i.block} / {i.key}: expected {_expected_text(i)}, "
            f"computed {_fmt(i.computed)} {i.note}"
        )
    return "\n".join(lines)


def main(ref_dir: Path = REFERENCE_DIR, out_dir: Path = OUTPUT_DIR) -> int:
    report = run(ref_dir)
    paths = write_outputs(report, out_dir)
    print(summary_text(report))
    for p in paths.values():
        print(f"wrote {p}")
    return 0 if report.ok else 1
