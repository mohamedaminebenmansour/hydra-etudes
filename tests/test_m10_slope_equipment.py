"""M10 slope blocks, cover (spec_M10 §4) and equipment (§5): synthetic profiles, hand values."""

import json

import pytest

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import equipment, scenarios, slope_blocks
from hydra_etudes.m10_reseau.equipment import RealEquipment
from hydra_etudes.m10_reseau.profile import load_profile, parse_profile
from hydra_etudes.trace import Trace

PROFILES_DIR = validation.ROOT / "data" / "real" / "profiles"
HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
private = pytest.mark.skipif(not any(PROFILES_DIR.glob("*.csv")), reason="données privées absentes")


def csv_text(points):
    """(pk, z pipe[, depth]) -> CSV; depth 1 m by default; point numbers 1, 2, ..."""
    rows = []
    for i, (pk, z, *d) in enumerate(points, 1):
        depth = d[0] if d else 1.0
        rows.append(f"{i},{pk},{z + depth:.2f},{z},{depth},")
    return HEADER + "\n".join(rows) + "\n"


@pytest.fixture
def slopes_cfg():
    """Values of the hand calculations, whatever the DEMO values of the config become."""
    return {"line_tolerance_m": 0.01, "min_rising_pct": 0.3, "min_falling_pct": 0.6}


@pytest.fixture
def cfg():
    return {
        "prominence_min_m": 0.5, "spacing_min_m": 150.0, "drain_length_min_m": 300.0,
        "sharp_break": {"slope_change_min_pct": 5.0, "base_m": 30.0, "prominence_min_m": 0.3},
        "flat_stretch": {"enabled": False, "max_slope_pct": 0.3, "spacing_m": 500.0},
        "match_tolerance_m": 60.0,
    }  # fmt: skip


# Slope blocks and cover --------------------------------------------------------


def test_slope_blocks_hand_values(slopes_cfg):
    prof = parse_profile(csv_text([
        (0, 100.0), (50, 101.01), (100, 102.0),  # 2/100 = +0.020; middle 1 cm off the line
        (200, 101.5),  # -0.5/100 = -0.5 %: below 0.6 % falling
        (300, 101.8),  # +0.3 %: at the limit, accepted
        (400, 101.8),  # level
        (450, 98.8, 1.6), (500, 95.8, 0.7),  # -6/100 = -0.060
    ]))  # fmt: skip
    cover = {"min_m": 0.8, "max_m": 1.5}
    res, steps = slope_blocks.run(prof, slopes_cfg, cover)
    assert [b.type for b in res.blocks] == ["RAMPE", "PENTE", "RAMPE", "PALIER", "PENTE"]
    assert [b.L_m for b in res.blocks] == [100, 100, 100, 100, 100]
    assert [b.P for b in res.blocks] == pytest.approx([0.020, -0.005, 0.003, 0.0, -0.060])
    assert [b.too_flat for b in res.blocks] == [False, True, False, True, False]
    assert res.blocks[0].text == "RAMPE L = 100.00 m P = 0.020 m/m"
    assert (res.blocks[0].point_start, res.blocks[0].point_end) == (1, 3)
    assert res.flat_length_m == 200
    assert (res.cover_low_points, res.cover_high_points) == ([8], [7])
    assert len(res.remarks) == 4 and "poche d'air" in res.remarks[0]
    assert "insuffisante (< 0.80 m) aux points : 8 (0.70 m)" in res.remarks[2]
    assert all(s.check is None for s in steps)  # remarks, not failures
    d = {s.id: s for s in Trace(steps=steps).steps}
    assert d["M10.PENTE.P.5"].substituted == "P = (95.8 - 102) / 100"
    assert d["M10.PENTE.n_h_min"].value == d["M10.PENTE.n_h_max"].value == 1


def test_cover_limits_are_accepted(slopes_cfg):
    prof = parse_profile(csv_text([(0, 100, 0.8), (100, 99, 1.5)]))
    res, _ = slope_blocks.run(prof, slopes_cfg, {"min_m": 0.8, "max_m": 1.5})
    assert res.remarks == []


@pytest.mark.parametrize(("z", "runs"), [(101.01, 1), (101.02, 2)])
def test_grouping_tolerance(z, runs):
    # line 100 -> 102 over 100 m: 101.00 at 50 m; levels printed to 1 cm
    assert len(slope_blocks.group([0, 50, 100], [100, z, 102], 0.01)) == runs


# Detection ------------------------------------------------------------------------

# Summits: 400 (103 - max(98, 100.9) = 2.1), 700 (101.6 - max(101, 100.9) = 0.6),
#          1000 (104 - max(98, 99) = 5.0)
# Lows:    200 (min(100, 104) - 98 = 2.0), 600 (min(103, 101.6) - 101 = 0.6),
#          800 (min(103, 104) - 100.9 = 2.1)
HILLS = csv_text([
    (0, 100.0), (200, 98.0), (400, 103.0), (600, 101.0), (700, 101.6), (800, 100.9),
    (1000, 104.0), (1400, 99.0),
])  # fmt: skip


def found(res, kind):
    return {p.pk_m: pytest.approx(p.prominence_m) for p in res.proposals if p.type == kind}


def test_high_and_low_points_hand_values(cfg):
    res, steps = equipment.run(parse_profile(HILLS), None, cfg)
    assert found(res, "ventouse") == {400: 2.1, 700: 0.6, 1000: 5.0}
    # section drained: 0-400 = 400 m; 400-700 = 300 m and 700-1000 = 300 m are not > 300 m
    assert found(res, "vidange") == {200: 2.0}
    assert [(p.type, p.pk_m) for p in res.discarded] == [("vidange", 600), ("vidange", 800)]
    assert "300 m seulement" in res.discarded[0].reason
    assert [p.pk_m for p in res.proposals] == [200, 400, 700, 1000]
    assert res.comparison is None and res.comparison_text.endswith("non disponible")
    assert len(res.remarks) == 1 and "point bas à l'extrémité (PK 1400.00 m)" in res.remarks[0]
    d = {s.id: s for s in Trace(steps=steps).steps}
    assert d["M10.EQP.VENT.1"].substituted == "p = 103 - max(98.0, 101)"  # 3 s.f.
    assert d["M10.EQP.VENT.1"].value == pytest.approx(2.1)
    assert d["M10.EQP.VID.1.L"].value == 400


@pytest.mark.parametrize(
    ("change", "vents", "drains"),
    [
        ({"prominence_min_m": 0.61}, [400, 1000], [200, 800]),  # 800 then drains 400-1000
        ({"spacing_min_m": 301}, [400, 1000], [200]),  # 700 is 300 m from 400 and 1000
        ({"drain_length_min_m": 299}, [400, 700, 1000], [200, 600, 800]),
        ({"drain_length_min_m": 299, "spacing_min_m": 201}, [400, 700, 1000], [200, 800]),
    ],
)
def test_thresholds(cfg, change, vents, drains):
    res, _ = equipment.run(parse_profile(HILLS), None, cfg | change)
    assert (list(found(res, "ventouse")), list(found(res, "vidange"))) == (vents, drains)


def test_plateau_equal_summits_and_ends():
    e = equipment.high_points([100, 101, 101, 101, 100])
    assert [(x.index, x.prominence) for x in e] == [(2, 1)]  # middle of the plateau
    e = equipment.high_points([100, 103, 101, 103, 100])  # only one is worth the whole hill
    assert [(x.index, x.prominence) for x in e] == [(1, 2), (3, 3)]
    assert equipment.high_points([100, 101, 102]) == []  # the ends are structures
    assert equipment.high_points([100, 101, 101]) == []


@pytest.mark.parametrize(("z160", "vents"), [(97.0, [130]), (97.6, [])])
def test_sharp_change_from_rising_to_falling(cfg, z160, vents):
    # p = 98.4 - 98 = 0.4 m. Slopes over 30 m: +0.4/30 = +1.33 % then -1.4/30 = -4.67 %: 6.0 %
    # (z160 = 97.6: -2.67 %, change 4.0 % < 5 %)
    text = csv_text([(0, 100.0), (100, 98.0), (130, 98.4), (160, z160), (400, 96.0)])
    res, steps = equipment.run(parse_profile(text), None, cfg)
    assert list(found(res, "ventouse")) == vents
    if vents:
        assert "brusque de rampe à pente (6.0 %)" in res.proposals[0].reason
        change = next(s for s in steps if s.id == "M10.EQP.VENT.1.di")
        assert change.value == pytest.approx(0.06)


def test_flat_stretch_is_optional(cfg):
    prof = parse_profile(csv_text([(100 * k, round(100 - 0.1 * k, 2)) for k in range(13)]))
    assert equipment.run(prof, None, cfg)[0].proposals == []
    cfg["flat_stretch"]["enabled"] = True  # 1200 m at -0.1 %: one every 500 m
    res, steps = equipment.run(prof, None, cfg)
    assert [p.pk_m for p in res.proposals] == [500, 1000]
    Trace(steps=steps)


# Comparison -------------------------------------------------------------------------


def test_comparison_hand_values(cfg):
    real = [RealEquipment(type="ventouse", pk_m=pk) for pk in (460, 690, 1300)]
    real.append(RealEquipment(type="vidange", pk_m=690))  # no drain there: types are not mixed
    res, steps = equipment.run(parse_profile(HILLS), real, cfg)
    c = res.comparison
    assert [(m.real_pk_m, m.gap_m) for m in c.matches] == [(460, -60), (690, 10)]
    assert [(m.type, m.pk_m) for m in c.missed] == [("vidange", 690), ("ventouse", 1300)]
    assert [(p.type, p.pk_m) for p in c.extras] == [("vidange", 200), ("ventouse", 1000)]
    assert (c.ventouse.recall, c.ventouse.precision) == pytest.approx((2 / 3, 2 / 3))
    assert (c.vidange.recall, c.vidange.precision) == (0, 0)
    assert (c.total.recall, c.total.precision) == pytest.approx((0.5, 0.5))
    assert sum("à examiner, absente du plan" in r for r in res.remarks) == 2
    assert all(s.check is None for s in steps)
    assert next(s for s in steps if s.id == "M10.EQP.COMP.total.rappel").value == 0.5


def test_each_proposal_is_used_once(cfg):
    def proposals(*pks):
        return [equipment.Proposal(type="ventouse", point=1, pk_m=x, z_m=0, prominence_m=1,
                                   reason="") for x in pks]  # fmt: skip

    def reals(*pks):
        return [RealEquipment(type="ventouse", pk_m=x) for x in pks]

    assert equipment.compare(proposals(400), reals(380, 420), 60).total.n_matched == 1
    assert equipment.compare(proposals(100, 40), reals(150, 90), 60).total.n_matched == 2
    assert equipment.compare(proposals(400), reals(461), 60).total.recall == 0
    empty = equipment.compare(proposals(400), [], 60)
    assert (empty.total.recall, empty.total.precision) == (None, 0)


def test_run_profile_compares_with_the_drawing(tmp_path):
    path = tmp_path / "essai.csv"
    path.write_text(HILLS, encoding="utf-8")
    st, _ = scenarios.run_profile(path, {"H0_m_ngt": 130}, epanet=False)
    assert st.equipment.comparison is None and len(st.slopes.blocks) == 7
    meta = {"equipment": [
        {"name": "Ventouse", "pk_approx_m": 1010.0, "nearest_point": 7},
        {"name": "OSS-1", "pk_approx_m": 500.0},
    ]}  # fmt: skip
    (tmp_path / "essai.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    st, steps = scenarios.run_profile(path, {"H0_m_ngt": 130}, epanet=False)
    Trace(steps=steps)
    assert (st.equipment.comparison.total.n_real, st.equipment.comparison.total.recall) == (1, 1)


# Validator: reference blocks without `expected` -----------------------------------------

REF = """
id: ref_x
source: synthetic
data_file: {path}
blocks:
  module: m10_reseau.slope_blocks
  status: approx
  expected_first_blocks:
    - {{type: PENTE, L_m: 200.0, P: -0.010}}
    - {{type: RAMPE, L_m: 200.0, P: 0.028}}
equip:
  module: m10_reseau.equipment
  match_tolerance_m: 60
  min_recall: 0.8
  status: approx
  vidanges: [{{pk_m: 210, point: 2}}]
  ventouses: [{{pk_m: 400, point: 3}}, {{pk_m: {pk}, point: 7}}]
"""


@pytest.mark.parametrize(("pk", "recall"), [(1000, 1.0), (1300, 2 / 3)])
def test_validator_reads_blocks_without_expected(tmp_path, pk, recall):
    (tmp_path / "p.csv").write_text(HILLS, encoding="utf-8")
    path = (tmp_path / "p.csv").as_posix()
    (tmp_path / "ref_x.yaml").write_text(REF.format(path=path, pk=pk), encoding="utf-8")
    report = validation.run(tmp_path)
    items = {i.key: i for i in report.items}
    assert items["block_1_P"].result == items["block_1_L_m"].result == validation.GREEN
    # 5 m over 200 m = 0.025 against 0.028 printed: more than 0.001 m/m away
    assert items["block_2_type"].result == validation.GREEN
    assert items["block_2_P"].result == validation.RED
    assert items["recall"].computed == pytest.approx(recall)
    assert items["recall"].result == (validation.GREEN if recall == 1 else validation.RED)
    assert "≥ 0.8" in validation.to_markdown(report)
    assert items["precision"].result == validation.INFO
    assert items["n_proposed"].computed == 4


def test_validator_never_ignores_a_block(tmp_path):
    (tmp_path / "ref_x.yaml").write_text("id: x\nb: {module: unknown}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no `expected` and no reader"):
        validation.run(tmp_path)


# Private drawings (skipped in a public clone) ---------------------------------------------


@private
def test_real_profiles_recall_and_number_of_proposals():
    """Config thresholds on every imported drawing: real ventouses found, without one everywhere."""
    crit = load_config("network_criteria")["equipment"]
    n_real = n_matched = n_proposed = 0
    for path in sorted(PROFILES_DIR.glob("*.csv")):
        meta = json.loads(path.with_name(f"{path.stem}.meta.json").read_text("utf-8"))
        res, _ = equipment.run(load_profile(path), equipment.real_from_meta(meta), crit)
        c = res.comparison
        n_real += c.ventouse.n_real
        n_matched += c.ventouse.n_matched
        n_proposed += c.ventouse.n_proposed
        if c.total.n_real >= 5:
            assert c.total.recall >= 0.8, path.stem
    if n_real:
        assert n_matched / n_real >= 0.8
        assert n_matched / n_proposed >= 0.5


# Threshold from DE, parasite high points, ends of the pipe ----------------------------------
# z: P1 100.00, P2 100.40 (high), P3 100.00, P4 100.08 (small hump), P5 99.90 (low), P6 101.00
# P2: 100.40 - max(100.00, 99.90) = 0.40 ; P4: 100.08 - max(100.00, 99.90) = 0.08
# P5: min(100.40, 101.00) - 99.90 = 0.50, drains PK 200 -> 1000 = 800 m (> 300 m)
ENDS = csv_text([(0, 100.0), (200, 100.4), (400, 100.0), (500, 100.08), (600, 99.9), (1000, 101.0)])


def by_type(res, kind):
    return [p.point for p in res.proposals if p.type == kind]


def test_threshold_is_one_de_and_small_high_points_are_warned(cfg):
    de = cfg | {"prominence_min": "DE", "prominence_factor_de": 1.0, "prominence_min_m": 0.10}
    res, steps = equipment.run(parse_profile(ENDS), None, de, DE_m=0.16)
    Trace().add(*steps)
    assert next(s for s in steps if s.id == "M10.EQP.seuil").value == pytest.approx(0.16)
    assert by_type(res, "ventouse") == [2, 6] and by_type(res, "vidange") == [5]
    assert "point haut parasite" in res.remarks[0] and "point 4" in res.remarks[0]
    assert "0.08 m < seuil 0.16 m" in res.remarks[0]
    end = next(p for p in res.proposals if p.point == 6)
    assert end.prominence_m == pytest.approx(1.10) and "extrémité haute" in end.reason
    # max(DE, floor): a small DE takes the floor
    small, _ = equipment.run(parse_profile(ENDS), None, de | {"prominence_min_m": 0.45}, DE_m=0.16)
    assert by_type(small, "ventouse") == [6]  # 0.40 < 0.45


def test_high_end_is_left_to_a_ventouse_or_a_free_surface(cfg):
    de = cfg | {"prominence_min": "DE", "prominence_factor_de": 1.0, "prominence_min_m": 0.10}
    prof = parse_profile(ENDS)
    for kw in ({"end_text": "Ouvrage de ventouse existante"}, {"end_open": True},
               {"high_end": False}):  # fmt: skip
        assert by_type(equipment.run(prof, None, de, DE_m=0.16, **kw)[0], "ventouse") == [2]


def test_low_point_drained_by_a_free_surface_at_the_start(cfg):
    # fixed 0.5 m: P2 (0.40) is no high point, so P5 is drained from the start of the pipe
    res, _ = equipment.run(parse_profile(ENDS), None, cfg, start_open=True)
    assert by_type(res, "vidange") == [] and by_type(res, "ventouse") == [6]
    assert res.discarded[0].point == 5 and "surface libre amont" in res.discarded[0].reason
    assert by_type(equipment.run(parse_profile(ENDS), None, cfg)[0], "vidange") == [5]


def test_slope_rule_of_the_config_and_of_the_drawing(slopes_cfg):
    prof = parse_profile(csv_text([(0, 100.0), (100, 101.0)]))
    res, _ = slope_blocks.run(prof, slopes_cfg)
    assert res.rule.startswith("Pentes minimales appliquées : rampe 0,30 % / pente 0,60 %")
    assert "le plan" not in res.rule and res.remarks == []
    res, _ = slope_blocks.run(prof, slopes_cfg, drawing_rule={"rising": 0.2, "falling": 0.4})
    assert res.rule.endswith("le plan applique 0,20 % / 0,40 % (plus petites pentes imprimées)")
