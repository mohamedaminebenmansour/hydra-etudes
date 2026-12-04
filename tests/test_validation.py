"""Validator logic on synthetic references (the real ones are in test_references.py)."""

import json

import pytest

from hydra_etudes import validation
from hydra_etudes.__main__ import main as cli_main
from hydra_etudes.validation import GREEN, GREY, INFO, ORANGE, RED

REF_A = """
id: ref_a
module: mod.ok
source: synthetic
cases:
  - name: c1
    inputs: {x: 2.0}
    expected:
      y:    {value: 4.0, tol: 0.01}          # computed 4.03 -> 0.75 % -> GREEN
      z:    {value: 10.0, tol: 0.01}         # computed 10.2 -> 2 %   -> RED
      w:    {max: 1.0}                       # computed 0.5  -> GREEN
      k:    {value: 3, status: inconsistent} # ORANGE, never red
      i:    {value: 7, status: info}         # INFO
      miss: {value: 1, tol: 0.01}            # not returned -> GREY
"""
REF_B = """
id: ref_b
source: synthetic
blk1: {module: mod.none, inputs: {}, expected: {a: {value: 1, tol: 0.1, status: exact}}}
blk2: {module: mod.todo, inputs: {}, expected: {b: {value: 1, tol: 0.1, status: approx}}}
blk3: {module: mod.err, inputs: {}, expected: {c: {value: 1, tol: 0.1, status: exact}}}
context_only: {D_m: 6.0}
"""
REF_C = """
id: ref_c
module: mod.ok
source: synthetic
inputs: {x: 1.0}
expected:
  runs: {value: true, status: exact}
  t:    {max: 0.1, status: exact}
"""


def _ok(inputs):
    return {"y": 4.03, "z": 10.2, "w": 0.5, "k": 3.5, "i": 7, "runs": True, "t": 0.5}


def _todo(inputs):
    raise NotImplementedError


def _err(inputs):
    raise ZeroDivisionError("boom")


ADAPTERS = {"mod.ok": _ok, "mod.todo": _todo, "mod.err": _err}


@pytest.fixture
def refs(tmp_path):
    for name, text in [("ref_a.yaml", REF_A), ("ref_b.yaml", REF_B), ("ref_c.yaml", REF_C)]:
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "SOURCES.md").write_text("not a reference", encoding="utf-8")
    return tmp_path


def _results(report):
    return {(i.ref_id, i.key): i for i in report.items}


def test_layouts_and_colours(refs):
    report = validation.run(refs, ADAPTERS.get)
    r = _results(report)
    assert r["ref_a", "y"].result == GREEN
    assert r["ref_a", "y"].diff_pct == pytest.approx(0.75)
    assert r["ref_a", "z"].result == RED
    assert r["ref_a", "w"].result == GREEN
    assert r["ref_a", "k"].result == ORANGE and r["ref_a", "k"].computed == 3.5
    assert r["ref_a", "i"].result == INFO
    assert r["ref_a", "miss"].result == GREY
    assert r["ref_b", "a"].result == GREY  # no adapter
    assert r["ref_b", "b"].result == GREY  # NotImplementedError
    assert r["ref_b", "c"].result == RED and "boom" in r["ref_b", "c"].note
    assert r["ref_c", "runs"].result == GREEN
    assert r["ref_c", "t"].result == RED  # 0.5 > max 0.1
    assert r["ref_a", "y"].block == "c1" and r["ref_c", "t"].block == "main"
    assert {i.block for i in report.items if i.ref_id == "ref_b"} == {"blk1", "blk2", "blk3"}


def test_summary_and_failure(refs):
    report = validation.run(refs, ADAPTERS.get)
    a = report.summary("ref_a")
    # testable (exact/approx) = y, z, w, miss = 4 ; green = y, w
    assert a.testable == 4 and a.pct_green == pytest.approx(50.0)
    assert a.counts == {GREEN: 2, RED: 1, ORANGE: 1, GREY: 1, INFO: 1}
    assert not report.ok
    assert {(i.ref_id, i.key) for i in report.exact_red} == {
        ("ref_a", "z"),
        ("ref_b", "c"),
        ("ref_c", "t"),
    }


def test_tolerance_boundary_is_inclusive():
    item = validation.Item("r", "b", "m", "k", "exact", expected=100.0, tol=0.01)
    assert validation.compare(item, 101.0).result == GREEN
    item = validation.Item("r", "b", "m", "k", "exact", expected=100.0, tol=0.01)
    assert validation.compare(item, 101.01).result == RED


def test_approx_red_does_not_fail(tmp_path):
    (tmp_path / "ref_x.yaml").write_text(
        "id: x\nmodule: m\nexpected: {v: {value: 1.0, tol: 0.01, status: approx}}\n",
        encoding="utf-8",
    )
    report = validation.run(tmp_path, {"m": lambda _: {"v": 2.0}}.get)
    assert report.items[0].result == RED and report.ok


def test_outputs_written(refs, tmp_path):
    out = tmp_path / "out"
    report = validation.run(refs, ADAPTERS.get)
    paths = validation.write_outputs(report, out)
    md = paths["md"].read_text(encoding="utf-8")
    page = paths["html"].read_text(encoding="utf-8")
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert "| ref_a | 50 % |" in md and "NOT IMPLEMENTED" in md
    assert page.startswith("<!doctype html>") and "<script" not in page and "http" not in page
    assert 'class="b RED"' in page and "ZeroDivisionError" in page
    assert data["ok"] is False and len(data["items"]) == len(report.items)


def test_cli_validate_on_real_references(tmp_path, capsys):
    code = cli_main(["validate", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "ref_01_bael_materials" in out and "100 % green" in out
    assert (tmp_path / "VALIDATION_REPORT.html").is_file()


def test_adapter_notes_and_alternatives(tmp_path):
    (tmp_path / "ref_n.yaml").write_text(
        "id: n\nmodule: m\nexpected: {T: {value: 471, tol: 0.05, status: approx, note: thesis}}\n",
        encoding="utf-8",
    )

    def adapter(_):
        return {
            "T": 488.65,
            "_notes": {"T": "computed with bottom_edge"},
            "_alternatives": {"T": {"bottom_edge": 488.65, "mid_band": 452.4}},
        }

    item = validation.run(tmp_path, {"m": adapter}.get).items[0]
    assert item.result == GREEN
    assert item.note.startswith("computed with bottom_edge | alternatives: ")
    assert "bottom_edge 488.65 (+3.75 %)" in item.note and "mid_band 452.4 (-3.95 %)" in item.note
    assert "closest to reference: bottom_edge" in item.note and item.note.endswith("| thesis")


REF_DATA = """
id: ref_d
source: synthetic
data_file: {path}
blk: {{module: m, inputs: {{x: 1}}, expected: {{v: {{value: 1.0, tol: 0.01, status: exact}}}}}}
"""


def test_reference_with_missing_data_file_is_skipped(tmp_path):
    from hydra_etudes.ui_data import validation_summary_rows

    path = (tmp_path / "private.csv").as_posix()
    (tmp_path / "ref_d.yaml").write_text(REF_DATA.format(path=path), encoding="utf-8")
    seen = []

    def adapter(inputs):
        seen.append(dict(inputs))
        return {"v": 1.0}

    report = validation.run(tmp_path, {"m": adapter}.get)
    s = report.summary("ref_d")
    assert s.skipped == "SKIPPED – données privées absentes"
    assert report.ok and not report.items and not seen and s.testable == 0
    for text in (validation.summary_text(report), validation.to_markdown(report),
                 validation.to_html(report)):  # fmt: skip
        assert s.skipped in text and "0 %" not in text.split("Overall")[0]
    row = validation_summary_rows(report.to_dict())[0]
    assert row["Conformes [%]"] is None and row["Source"] == s.skipped

    (tmp_path / "private.csv").write_text("x", encoding="utf-8")  # present: run as usual
    report = validation.run(tmp_path, {"m": adapter}.get)
    assert report.summary("ref_d").skipped == "" and report.summary("ref_d").pct_green == 100.0
    assert [i["x"] for i in seen] == [1]
    assert validation.Path(seen[0]["data_file"]) == tmp_path / "private.csv"
