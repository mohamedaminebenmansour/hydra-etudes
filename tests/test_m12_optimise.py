"""Variants, optimiser and sensitivity of a new reservoir (spec_M12 §0 steps 5-9, §3, V7 step N6).
Demo intake data/demo/nouveau_reservoir.yaml (100 m3, shaft and columns feasible); the reduced set
of optimiser.yaml `validation` (shaft, 4 variants, one process, no disk cache): same code path as
the CLI. Hand cases for the pure helpers. No network, no AI."""

import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from hydra_etudes import __main__ as cli
from hydra_etudes.config import RESERVOIR_CONFIG_NAMES, config_dir, load_config
from hydra_etudes.m12_reservoir import optimise as op
from hydra_etudes.m12_reservoir import preliminary
from hydra_etudes.trace import Trace

COST = load_config("costs")


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

def test_pareto_hand_case():
    # (cost, margin): 0 (100, 5), 1 (120, 10), 2 (110, 3) dominated by 0, 3 (130, 10) dominated by
    # 1, 4 = 0 (equal points: neither dominates the other)
    front = op.pareto_front([100, 120, 110, 130, 100], [5, 10, 3, 10, 5])
    assert front == [0, 4, 1]
    assert op.pareto_front([1.0], [0.0]) == [0]
    assert op.pareto_front([], []) == []


def test_latin_hypercube_strata_and_seed():
    a = op.latin_hypercube([3, 2, 6], 6, np.random.default_rng(7))
    b = op.latin_hypercube([3, 2, 6], 6, np.random.default_rng(7))
    assert a == b
    # 6 samples: each of the 3 levels twice, each of the 2 levels three times, 6 levels once
    for axis, size in enumerate([3, 2, 6]):
        counts = np.bincount([s[axis] for s in a], minlength=size)
        assert counts.tolist() == [6 // size] * size


def test_neighbours():
    assert sorted(op.neighbours((0, 1), [2, 3])) == [(0, 0), (0, 2), (1, 1)]


def test_scale_prices():
    c = op.scale_prices(COST, ["unit_prices.steel_per_kg", "reservoir.pipe_per_m_per_DN"], 1.2)
    assert c["unit_prices"]["steel_per_kg"] == pytest.approx(4.5 * 1.2, rel=0.01)  # 5.40
    assert c["reservoir"]["pipe_per_m_per_DN"][100] == pytest.approx(75.0 * 1.2, rel=0.01)  # 90
    assert c["unit_prices"]["concrete_per_m3"] == COST["unit_prices"]["concrete_per_m3"]
    assert COST["unit_prices"]["steel_per_kg"] == 4.5  # the input is not changed


def test_rank_and_reason():
    v = op.Variant(type="shaft", params={})
    rows = [
        op.VariantResult(variant=v, key="b", label="", compliant=True, reason=None, failing=[],
                         metric=10.0, min_margin_pct=1.0),
        op.VariantResult(variant=v, key="a", label="", compliant=True, reason=None, failing=[],
                         metric=10.0, min_margin_pct=2.0),
        op.VariantResult(variant=v, key="c", label="", compliant=False, reason="X", failing=["X"],
                         metric=1.0),
    ]  # fmt: skip
    assert [r.key for r in op.rank(rows)] == ["a", "b"]
    assert op.first_reason(["M5.A", "M12.B"], True, None) == "M5.A"
    assert op.first_reason([], False, None) == "LOOP.not_converged"
    assert op.first_reason([], True, "boom") == "ERREUR"
    assert op.first_reason([], True, None) is None


def test_config_registered():
    assert "optimiser" in RESERVOIR_CONFIG_NAMES
    c = load_config("optimiser")
    assert c["rank_by"] in ("lifecycle_cost", "first_cost")
    assert c["workers"] >= 1 and isinstance(c["seed"], int)
    # the demo design is a point of the full variant space
    for t in ("shaft",):
        for name, levels in [*c["common_axes"].items(), *c["types"][t]["axes"].items()]:
            assert c["default"][name] in levels, name


# --------------------------------------------------------------------------- #
# Reduced run (validation set)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def prelim():
    return preliminary.run()[0]


@pytest.fixture(scope="module")
def run_a(prelim):
    return op.run(prelim, op.optimiser_config("validation"), sensitivity=False)


@pytest.mark.slow
def test_same_seed_same_ranking(prelim, run_a):
    a = run_a[0]
    b, _, _ = op.run(prelim, op.optimiser_config("validation"), use_cache=False,
                     sensitivity=False, demo=False)  # fmt: skip
    assert b.n_computed == b.n_variants  # computed again, not read from a cache
    assert a.ranking == b.ranking and a.finalists == b.finalists
    for k in a.ranking:
        assert a.by_key(k).metric == b.by_key(k).metric


def test_space_and_counts(run_a):
    a = run_a[0]
    assert a.types == ["shaft"]
    assert a.space["shaft"]["method"] == "grid" and a.space["shaft"]["size"] == 4
    assert a.n_variants == 4  # the demo design is one of the 4 grid points
    assert a.n_compliant + a.n_rejected == a.n_variants
    # rejected counted by their first failing check; every failing check counted too
    assert sum(a.rejected_by_reason.values()) == a.n_rejected >= 1
    rejected = [r for r in a.variants if not r.compliant]
    assert all(r.reason == r.failing[0] for r in rejected)
    for r in rejected:
        for sid in r.failing:
            assert a.failing_check_counts[sid] >= 1


def test_top3_pass_every_check(run_a):
    a, steps, chosen = run_a
    assert len(a.finalists) == 3
    for k in a.finalists:
        r = a.by_key(k)
        assert r.compliant and r.failing == [] and r.converged
        assert r.n_checks > 100  # engine + durability checks (114 for the demo shaft)
    # trace of the chosen variant: design, durability, cost, optimiser steps; no failing check
    Trace(steps=steps)  # unique ids
    assert not [s.id for s in steps if s.check is not None and not s.ok]
    assert any(s.id.startswith("M12.DUR.") for s in steps)
    assert any(s.id == "M12.LCC.total" for s in steps)
    assert chosen["cost"].lifecycle_cost == pytest.approx(a.by_key(a.finalists[0]).metric)


def test_best_le_demo_design(run_a):
    a = run_a[0]
    d = a.demo
    # demo design of `python -m hydra_etudes demo`, same prices (cost.run_project, N5 values)
    assert d.first_cost == pytest.approx(160628, rel=0.01)
    assert d.lifecycle_cost == pytest.approx(220600, rel=0.01)
    assert d.best_le_demo and d.best_metric <= d.metric
    # the demo point of the space fails the N3 cover check (HA25 bottom slab), not hidden
    assert d.demo_variant_compliant is False
    assert d.demo_variant_reason == "M12.DUR.COVER.check_water"
    best = a.by_key(a.ranking[0])
    assert best.variant.params["bottom_slab_thickness_m"] == 0.30
    assert best.variant.params["shaft_thickness_m"] == 0.20


def test_pareto_of_the_run(run_a):
    a = run_a[0]
    ranked = op.rank(a.variants)
    assert a.pareto[0] == ranked[0].key  # the cheapest is always on the front
    for k in a.pareto:
        p = a.by_key(k)
        assert not any(
            (r.metric <= p.metric and r.min_margin_pct >= p.min_margin_pct)
            and (r.metric < p.metric or r.min_margin_pct > p.min_margin_pct)
            for r in ranked
        )


def test_pool_gives_the_same_results(prelim, run_a):
    """Two spawned processes (Windows safe) give the results of the in-process run."""
    a = run_a[0]
    ocfg = op.optimiser_config("validation")
    ctx = op.context(prelim)
    vs = [a.by_key(k).variant for k in a.ranking[:2]]
    with op.Runner(ctx, ocfg, 2) as runner:
        assert runner.workers == 2
        out = op.run_variants(vs, runner, use_cache=False)
    assert [r.key for r in out] == [v.key for v in vs]
    for r in out:
        assert r.metric == a.by_key(r.key).metric and r.compliant


def test_sensitivity_case(prelim, run_a):
    """Finished design of the best variant under wind + 20 %: re-checked without resizing."""
    a = run_a[0]
    ocfg = op.optimiser_config("validation")
    best = a.by_key(a.ranking[0])
    d = op.check_case(best.variant, best.dims, "wind", op.context(prelim), ocfg)
    assert d["raft_built_m"] == pytest.approx(best.dims["raft_d_m"])
    assert isinstance(d["failing"], list)
    if not d["failing"] and d["raft_needed_m"] <= d["raft_built_m"] + 1e-6:
        assert d["redesign"] is None


# --------------------------------------------------------------------------- #
# CLI smoke test (small config: shaft only, 4 variants, 1 finalist, one process)
# --------------------------------------------------------------------------- #


@pytest.mark.slow
def test_cli_smoke(tmp_path, monkeypatch, capsys):
    from hydra_etudes import config

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    for f in config_dir().glob("*.yaml"):
        (cfg_dir / f.name).write_bytes(f.read_bytes())
    oc = load_config("optimiser")
    val = oc["validation"]
    oc.update(workers=1, cache={"disk": False}, finalists=1, common_axes=val["common_axes"])
    oc["types"]["shaft"]["axes"] = val["type_axes"]["shaft"]
    oc["types"] = {"shaft": oc["types"]["shaft"]}  # columns retained by M12.TYPE, not varied here
    (cfg_dir / "optimiser.yaml").write_text(yaml.safe_dump(oc, allow_unicode=True), "utf-8")
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(cfg_dir))
    config.clear_cache()
    try:
        src = Path(__file__).resolve().parents[1] / "data" / "demo" / "nouveau_reservoir.yaml"
        code = cli.main(["nouveau-reservoir", str(src), "--out", str(tmp_path / "out")])
    finally:
        monkeypatch.delenv("HYDRA_CONFIG_DIR")
        config.clear_cache()
    out = capsys.readouterr().out
    assert code == 0
    assert "PROTOTYPE" in out and "Finaliste 1" in out and "variantes/s" in out
    folder = tmp_path / "out" / "nouveau-reservoir-nouveau-reservoir"
    res = json.loads((folder / "results.json").read_text("utf-8"))
    assert res["notice"].startswith("PROTOTYPE")
    assert res["nombre"]["variantes"] == res["nombre"]["conformes"] + res["nombre"]["rejetees"]
    assert {v["type"] for v in res["variantes"]} == {"shaft"}
    assert len(res["finalistes"]) == 1
    assert res["comparaison_demo"]["best_le_demo"] is True
    # 3 physical cases + 2 price cases for the finalist
    assert len(res["sensibilite"]) == 5
    prices = [s for s in res["sensibilite"] if s["case"].startswith("price")]
    assert [round(s["change_pct"], 6) for s in prices] == [-20.0, 20.0]  # every price x 0.8 / 1.2
    trace = json.loads((folder / "trace.json").read_text("utf-8"))
    assert any(s["id"] == "M12.OPT.check_best_le_demo" for s in trace["steps"])
    rows = (folder / "ranking.csv").read_text("utf-8-sig").splitlines()
    assert rows[0].startswith("rang;type;variante") and len(rows) == 1 + res["nombre"]["conformes"]
    # justification file (step N8)
    for name in ("note_reservoir.docx", "annexes_reservoir.xlsx", "plan_variante.dxf",
                 "fiche_revue.docx"):  # fmt: skip
        assert (folder / name).stat().st_size > 0, name
    assert "Textes        : règles intégrées" in out


def test_cli_speed_when_every_variant_comes_from_the_cache():
    """Review N10: a run read entirely from the cache printed « 0.00 variantes/s »; it now says
    the speed was not measured and how many variants were read from the cache."""
    lab = {"shaft": "Fût", "columns": "Poteaux"}
    cached = {"workers": 10.0, "computed": 0.0, "cached": 256.0, "compute_s": 0.0,
              "variants_per_s": 0.0, "total_s": 50.0}  # fmt: skip
    text = "\n".join(cli._speed_lines(cached, ["shaft", "columns"], lab))
    assert "0.00 variantes/s" not in text and "256" in text and "cache" in text
    mixed = {"workers": 10.0, "computed": 40.0, "cached": 216.0, "compute_s": 20.0,
             "variants_per_s": 2.0, "total_s": 30.0, "variants_per_s_shaft": 2.0,
             "computed_shaft": 40.0}  # fmt: skip
    lines = cli._speed_lines(mixed, ["shaft", "columns"], lab)
    assert "2.00 variantes/s" in lines[0] and "216 en cache" in lines[0]
    assert len(lines) == 2 and "Fût : 2.00 variantes/s" in lines[1]


def test_cli_missing_file(tmp_path):
    assert cli.main(["nouveau-reservoir", str(tmp_path / "absent.yaml")]) == 2
